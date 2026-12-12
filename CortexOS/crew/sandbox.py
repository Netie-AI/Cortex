"""Isolated teammate sandboxes (#504): laptop and Docker providers. Original Cortex code.

A sandbox is where one teammate's files live and its commands run. Both
providers give every teammate its own git worktree (#507, :mod:`worktrees`),
so teammates never write over each other or over the space base.

* :class:`LaptopProvider` runs a command on the host through the existing
  :class:`~CortexOS.crew.shell.CrewShell` (fail-closed gate, then
  ``policy.decide_runtime``, then the scrubbed-env laptop adapter), with the
  teammate's worktree as the working directory.
* :class:`DockerProvider` runs the same gated command in a throwaway
  container (``docker run --rm``) built from a :class:`ContainerSpec`: only the
  teammate's worktree is mounted, no network, read-only root, all
  capabilities dropped, no new privileges, a non-root user, memory, CPU and
  PID limits. The container env starts empty and never forwards the host env;
  a secret-shaped name, or any value equal to a live host secret, is refused
  before ``docker`` is invoked. The ``docker`` CLI itself gets the scrubbed env.

Neither provider widens what may run: the allowlist and the confirm rule are
``policy.decide_runtime``'s, the same as the operator shell. Docker is off
unless ``CREW_DOCKER_SANDBOX=1`` and an image is named in
``CREW_SANDBOX_IMAGE``; nothing here pulls or builds an image.
"""

from __future__ import annotations

import os
import re
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from CortexOS.crew import policy
from CortexOS.crew.config import BACKEND_LAPTOP, CrewSettings
from CortexOS.crew.sandbox_settings import (
    BACKEND_DOCKER,
    FLAG_DOCKER_SANDBOX,
    SANDBOX_DOCKER,
    SANDBOX_LAPTOP,
    SandboxSettings,
    load_sandbox_settings,
)
from CortexOS.crew.shell import (
    CrewShell,
    ExecResult,
    RunFn,
    gate_command,
    is_secret_key,
    isolate_env,
)
from CortexOS.crew.workspace import SpaceWorkspace
from CortexOS.crew.worktrees import TeammateWorktrees, worktrees_for
from CortexOS.integrations.harness import secrets as harness_secrets

CONTAINER_WORKDIR = "/workspace"
DEFAULT_USER = "1200:1200"  # matches the published Cortex image uid (#503)
DEFAULT_MEMORY = "1g"
DEFAULT_CPUS = "1.0"
DEFAULT_PIDS = 256
DEFAULT_TMPFS = "/tmp:rw,noexec,nosuid,nodev,size=64m"
LABEL_SPACE = "ai.netie.crew.space"
LABEL_AGENT = "ai.netie.crew.agent"
_DOCKER_GRACE_S = 10.0
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_FORBIDDEN_MOUNT_SOURCES = ("/var/run/docker.sock", "/run/docker.sock", "/proc", "/sys", "/dev")
_MIN_SECRET_VALUE = 6

DockerRun = Callable[[list[str], float], subprocess.CompletedProcess[str]]


def docker_cli_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Env for the ``docker`` CLI process: scrubbed, and no secret-shaped name.

    The CLI's own env never enters a container (every ``--env`` is an explicit
    ``NAME=value``), so this is defence in depth, not the guarantee.
    """
    src = os.environ if env is None else env
    return {k: v for k, v in harness_secrets.scrub(src).items() if not is_secret_key(k)}


def _run_docker(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=docker_cli_env())


def _host_secret_values(env: dict[str, str] | None = None) -> frozenset[str]:
    src = os.environ if env is None else env
    return frozenset(
        v.strip()
        for k, v in src.items()
        if (is_secret_key(k) or k in harness_secrets.secret_env_names() or k in harness_secrets.NOT_SCRUBBED)
        and len((v or "").strip()) >= _MIN_SECRET_VALUE
    )


def _is_forbidden_source(src: Path) -> bool:
    for raw in (src, src.resolve()):
        for bad in _FORBIDDEN_MOUNT_SOURCES:
            if raw == Path(bad) or Path(bad) in raw.parents:
                return True
    return False


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    read_only: bool = False

    def arg(self) -> str:
        parts = [f"type=bind,source={self.source},target={self.target}"]
        if self.read_only:
            parts.append("readonly")
        return ",".join(parts)


@dataclass(frozen=True)
class ContainerSpec:
    """Everything ``docker run`` is told. Inspectable and validated before use."""

    image: str
    workdir_source: str
    labels: tuple[tuple[str, str], ...] = ()
    env: tuple[tuple[str, str], ...] = ()
    network: str = "none"
    user: str = DEFAULT_USER
    memory: str = DEFAULT_MEMORY
    cpus: str = DEFAULT_CPUS
    pids_limit: int = DEFAULT_PIDS
    tmpfs: tuple[str, ...] = (DEFAULT_TMPFS,)
    read_only_rootfs: bool = True
    extra_mounts: tuple[Mount, ...] = ()

    @property
    def mounts(self) -> tuple[Mount, ...]:
        src = self.workdir_source
        base = (
            Mount(src, CONTAINER_WORKDIR),
            # The worktree's .git file points at the space base on the host;
            # pinned read-only so the container cannot repoint host git.
            Mount(str(Path(src) / ".git"), CONTAINER_WORKDIR + "/.git", read_only=True),
        )
        return base + self.extra_mounts

    def with_env(self, env: dict[str, str]) -> ContainerSpec:
        return replace(self, env=tuple(sorted(env.items())))

    def violations(self, *, allowed_root: Path, host_env: dict[str, str] | None = None) -> list[str]:
        """Every reason this spec must not run. Empty means it may."""
        out: list[str] = []
        if not self.image.strip():
            out.append("no image: set CREW_SANDBOX_IMAGE (nothing is pulled or guessed)")
        elif self.image.startswith("-") or any(c.isspace() for c in self.image):
            out.append(f"image {self.image!r} is not a plain image reference")
        if self.network != "none":
            out.append(f"network {self.network!r}: teammate containers get no network")
        uid = self.user.split(":", 1)[0].strip()
        if uid in {"", "0", "root"}:
            out.append("container user must be a non-root uid")
        if not self.read_only_rootfs:
            out.append("root filesystem must be read-only")
        root = allowed_root.resolve()
        for mount in self.mounts:
            src = Path(mount.source)
            if _is_forbidden_source(src) or "," in mount.source or "=" in mount.source:
                out.append(f"mount source {mount.source!r} is forbidden")
                continue
            try:
                src.resolve().relative_to(root)
            except ValueError:
                out.append(f"mount source {mount.source!r} is outside the teammate worktree")
        secrets = _host_secret_values(host_env)
        for name, value in self.env:
            if not _ENV_NAME_RE.match(name):
                out.append(f"env name {name!r} is not a plain variable name")
            elif is_secret_key(name):
                out.append(f"env {name} is secret-shaped; secrets never enter a teammate container")
            elif value.strip() in secrets:
                out.append(f"env {name} carries a host secret value")
            elif "\n" in value or "\x00" in value:
                out.append(f"env {name} has a newline or NUL")
        return out

    def run_argv(self, command: list[str], *, name: str) -> list[str]:
        argv = [
            "docker", "run", "--rm", "--init",
            "--name", name,
            "--network", self.network,
            "--user", self.user,
            "--workdir", CONTAINER_WORKDIR,
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", str(self.pids_limit),
            "--memory", self.memory,
            "--memory-swap", self.memory,
            "--cpus", self.cpus,
        ]
        if self.read_only_rootfs:
            argv.append("--read-only")
        for spec in self.tmpfs:
            argv += ["--tmpfs", spec]
        for mount in self.mounts:
            argv += ["--mount", mount.arg()]
        for key, value in self.labels:
            argv += ["--label", f"{key}={value}"]
        for key, value in self.env:
            # Always NAME=value: a bare --env NAME would copy the host's value.
            argv += ["--env", f"{key}={value}"]
        argv.append(self.image)
        argv += command
        return argv

    def public(self) -> dict[str, Any]:
        return {
            "image": self.image,
            "network": self.network,
            "user": self.user,
            "memory": self.memory,
            "cpus": self.cpus,
            "pids_limit": self.pids_limit,
            "read_only_rootfs": self.read_only_rootfs,
            "mounts": [m.arg() for m in self.mounts],
            "env_keys": [k for k, _ in self.env],
        }


@dataclass(frozen=True)
class TeammateSandbox:
    provider: str
    space_id: str
    agent: str
    workdir: Path
    branch: str
    container: ContainerSpec | None = None

    def workspace(self) -> SpaceWorkspace:
        return SpaceWorkspace(self.workdir)

    def public(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "space_id": self.space_id,
            "agent": self.agent,
            "workdir": str(self.workdir),
            "branch": self.branch,
            "container": self.container.public() if self.container else None,
        }


class SandboxProvider(Protocol):
    """One isolation plane for teammates. Tests inject fakes for the runners."""

    name: str

    def provision(self, space_id: str, agent: str) -> TeammateSandbox: ...

    def exec(
        self,
        sandbox: TeammateSandbox,
        command: list[str] | str,
        *,
        approved: bool = False,
        env: dict[str, str] | None = None,
        timeout: float = 20.0,
    ) -> ExecResult: ...

    def release(self, sandbox: TeammateSandbox) -> None: ...


def _trees(settings: CrewSettings, space_id: str) -> TeammateWorktrees:
    return worktrees_for(settings.data_dir, space_id)


@dataclass
class LaptopProvider:
    """Host exec in the teammate's own worktree. Same gate and scrubbed env as CrewShell."""

    settings: CrewSettings
    runner: RunFn | None = None
    options: SandboxSettings = field(default_factory=load_sandbox_settings)
    name: str = SANDBOX_LAPTOP

    def provision(self, space_id: str, agent: str) -> TeammateSandbox:
        trees = _trees(self.settings, space_id)
        path = trees.provision(agent)
        return TeammateSandbox(self.name, space_id, agent, path, trees.branch_for(agent))

    def exec(
        self,
        sandbox: TeammateSandbox,
        command: list[str] | str,
        *,
        approved: bool = False,
        env: dict[str, str] | None = None,
        timeout: float = 20.0,
    ) -> ExecResult:
        shell = CrewShell(self.settings, runner=self.runner)
        return shell.exec(
            command,
            approved=approved,
            cwd=str(sandbox.workdir),
            env=env,
            timeout=timeout,
            backend=BACKEND_LAPTOP,
        )

    def release(self, sandbox: TeammateSandbox) -> None:
        # Nothing runs between calls on the laptop. The worktree (the work)
        # stays until the Manager picks or discards it.
        return None


@dataclass
class DockerProvider:
    """Throwaway container per command, mounting only the teammate's worktree."""

    settings: CrewSettings
    runner: DockerRun = field(default=_run_docker)
    options: SandboxSettings = field(default_factory=load_sandbox_settings)
    name: str = SANDBOX_DOCKER

    def _spec(self, space_id: str, agent: str, workdir: Path) -> ContainerSpec:
        return ContainerSpec(
            image=self.options.image,
            workdir_source=str(workdir),
            labels=((LABEL_AGENT, agent), (LABEL_SPACE, space_id)),
        )

    def provision(self, space_id: str, agent: str) -> TeammateSandbox:
        trees = _trees(self.settings, space_id)
        path = trees.provision(agent)
        return TeammateSandbox(
            self.name, space_id, agent, path, trees.branch_for(agent), self._spec(space_id, agent, path)
        )

    def _refuse(self, argv: tuple[str, ...], reason: str, *, confirm: bool = False) -> ExecResult:
        return ExecResult(
            ok=False, backend=self.name, argv=argv, denied=not confirm, confirm=confirm, reason=reason
        )

    def exec(
        self,
        sandbox: TeammateSandbox,
        command: list[str] | str,
        *,
        approved: bool = False,
        env: dict[str, str] | None = None,
        timeout: float = 20.0,
    ) -> ExecResult:
        shown = (command,) if isinstance(command, str) else tuple(str(p) for p in command or [])
        if sandbox.provider != self.name or sandbox.container is None:
            return self._refuse(shown, "sandbox was not provisioned by the docker provider")
        argv, gate_reason = gate_command(command)
        if argv is None:
            return self._refuse(shown, "shell gate: " + gate_reason)
        decision, reason = policy.decide_runtime(
            argv,
            backend=BACKEND_DOCKER,
            isolate_enabled=self.settings.cf_computer_enabled,
            approved=approved,
            docker_enabled=self.options.docker_enabled,
        )
        if decision == policy.DENY:
            return self._refuse(tuple(argv), reason)
        if decision == policy.CONFIRM:
            return self._refuse(tuple(argv), reason, confirm=True)
        # Container env: explicit only, host env never forwarded, secrets stripped.
        spec = sandbox.container.with_env(isolate_env(env, forward_host=False))
        problems = spec.violations(allowed_root=sandbox.workdir)
        if problems:
            return self._refuse(tuple(argv), "container spec refused: " + "; ".join(problems))
        name = f"crew-{sandbox.space_id}-{sandbox.agent}-{uuid.uuid4().hex[:8]}"
        run_argv = spec.run_argv(list(argv), name=name)
        env_keys = tuple(k for k, _ in spec.env)
        try:
            result = self.runner(run_argv, timeout + _DOCKER_GRACE_S)
        except FileNotFoundError:
            return self._refuse(tuple(argv), "docker is not installed")
        except subprocess.TimeoutExpired:
            self._remove([name])
            return ExecResult(
                ok=False, backend=self.name, argv=tuple(argv), reason=f"timed out after {timeout:.0f}s",
                isolate_env_keys=env_keys,
            )
        except OSError as exc:
            return ExecResult(
                ok=False, backend=self.name, argv=tuple(argv), reason=f"{type(exc).__name__}: {exc}",
                isolate_env_keys=env_keys,
            )
        stdout, stderr = result.stdout or "", result.stderr or ""
        return ExecResult(
            ok=result.returncode == 0,
            backend=self.name,
            argv=tuple(argv),
            stdout=stdout,
            stderr=stderr,
            exit_code=int(result.returncode),
            reason="" if result.returncode == 0 else harness_secrets.redact_secrets(
                stderr or stdout or "nonzero exit", limit=400
            ),
            isolate_env_keys=env_keys,
        )

    def _remove(self, names: list[str]) -> None:
        if not names:
            return
        try:
            self.runner(["docker", "rm", "--force", *names], _DOCKER_GRACE_S)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def release(self, sandbox: TeammateSandbox) -> None:
        """Force-remove any container left for this teammate (each run is --rm)."""
        try:
            listed = self.runner(
                [
                    "docker", "ps", "--all", "--quiet",
                    "--filter", f"label={LABEL_SPACE}={sandbox.space_id}",
                    "--filter", f"label={LABEL_AGENT}={sandbox.agent}",
                ],
                _DOCKER_GRACE_S,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        self._remove([line.strip() for line in (listed.stdout or "").splitlines() if line.strip()])


def provider_for(
    settings: CrewSettings,
    options: SandboxSettings | None = None,
    *,
    runner: RunFn | None = None,
    docker_runner: DockerRun | None = None,
) -> SandboxProvider:
    opts = options or load_sandbox_settings()
    if opts.provider == SANDBOX_DOCKER:
        return DockerProvider(settings, runner=docker_runner or _run_docker, options=opts)
    return LaptopProvider(settings, runner=runner, options=opts)


def public_status(options: SandboxSettings | None = None) -> dict[str, Any]:
    opts = options or load_sandbox_settings()
    return {
        "provider": opts.provider,
        "providers": sorted({SANDBOX_LAPTOP, SANDBOX_DOCKER}),
        "teammate_workspace": opts.teammate_workspace,
        "docker_flag": FLAG_DOCKER_SANDBOX,
        "docker_enabled": opts.docker_enabled,
        "image_configured": bool(opts.image),
        "network": "none",
    }


__all__ = [
    "CONTAINER_WORKDIR",
    "ContainerSpec",
    "DockerProvider",
    "LaptopProvider",
    "Mount",
    "SandboxProvider",
    "TeammateSandbox",
    "docker_cli_env",
    "provider_for",
    "public_status",
]
