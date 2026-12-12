"""#504: laptop and Docker teammate sandboxes. Docker is exercised with fakes only."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import config, policy
from CortexOS.crew.config import BACKEND_LAPTOP, CrewSettings
from CortexOS.crew.sandbox import (
    CONTAINER_WORKDIR,
    ContainerSpec,
    DockerProvider,
    LaptopProvider,
    Mount,
    docker_cli_env,
    provider_for,
)
from CortexOS.crew.sandbox_settings import (
    BACKEND_DOCKER,
    FLAG_DOCKER_SANDBOX,
    SANDBOX_DOCKER,
    SANDBOX_LAPTOP,
    TEAMMATE_WS_SHARED,
    TEAMMATE_WS_WORKTREE,
    SandboxSettings,
    load_sandbox_settings,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

SPACE = "space-1"
IMAGE = "ghcr.io/example/crew-sandbox@sha256:" + "0" * 64
HOST_SECRETS = {
    # Fake values, deliberately not key-shaped so the repo secrets scan stays clean.
    "OPENAI_API_KEY": "fake-host-openai-value-1",
    "ANTHROPIC_API_KEY": "fake-host-anthropic-value-2",
    "CORTEX_FREEROUTE_TOKEN": "fake-host-freeroute-value-3",
    "GH_TOKEN": "fake-host-github-value-4",
    "AWS_SECRET_ACCESS_KEY": "aws-host-secret-abcdef",
    "DB_PASSWORD": "hunter2-host-password",
    "CREW_CF_COMPUTER_TOKEN": "cf-host-token-zzzzzz",
}


def _settings(tmp_path: Path, **kwargs: Any) -> CrewSettings:
    data = tmp_path / "crew"
    data.mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = {
        "port": 0,
        "engine_url": "http://127.0.0.1:9",
        "engine_session": "demo",
        "data_dir": data,
        "master_computer_control": False,
    }
    values.update(kwargs)
    return CrewSettings(**values)


def _opts(**kwargs: Any) -> SandboxSettings:
    values: dict[str, Any] = {"provider": SANDBOX_DOCKER, "docker_enabled": True, "image": IMAGE}
    values.update(kwargs)
    return SandboxSettings(**values)


class FakeDocker:
    """Records every docker CLI argv. Never runs anything."""

    def __init__(self, returncode: int = 0, stdout: str = "ok\n") -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode
        self.stdout = stdout

    def __call__(self, argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, self.returncode, stdout=self.stdout, stderr="")


@pytest.fixture
def host_secrets(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    for key, value in HOST_SECRETS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("HOME_MARKER_BENIGN", "plain-host-value")
    return HOST_SECRETS


def _flag_values(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, token in enumerate(argv[:-1]) if token == flag]


# -- the container spec carries no host env secrets ----------------------------


def test_container_spec_passes_no_host_env_secrets(tmp_path: Path, host_secrets: dict[str, str]) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    box = provider.provision(SPACE, "alice")
    result = provider.exec(
        box,
        ["gh", "pr", "list"],
        env={"LANG": "C.UTF-8", "MY_API_KEY": "explicit-but-secret-shaped", "GITHUB_TOKEN": "fake-explicit-gh"},
    )
    assert result.ok, result.reason
    assert result.backend == BACKEND_DOCKER
    run = fake.calls[-1]
    joined = "\0".join(run)

    # No host secret value and no secret-shaped name anywhere in the command line.
    for name, value in host_secrets.items():
        assert value not in joined, name
        assert name not in joined, name
    assert "MY_API_KEY" not in joined and "GITHUB_TOKEN" not in joined
    # The host env is never forwarded: a benign host var is absent too.
    assert "plain-host-value" not in joined and "HOME_MARKER_BENIGN" not in joined
    # Every --env is NAME=value (a bare NAME would copy the host's value); no env file.
    envs = _flag_values(run, "--env") + _flag_values(run, "-e")
    assert envs == ["LANG=C.UTF-8"]
    assert all("=" in e for e in envs)
    assert not any(t.startswith("--env-file") for t in run)
    assert result.isolate_env_keys == ("LANG",)


def test_secret_value_under_a_harmless_name_is_refused(tmp_path: Path, host_secrets: dict[str, str]) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    box = provider.provision(SPACE, "alice")
    result = provider.exec(box, ["gh", "pr", "list"], env={"NOTES": host_secrets["OPENAI_API_KEY"]})
    assert not result.ok and result.denied
    assert "carries a host secret value" in result.reason
    assert host_secrets["OPENAI_API_KEY"] not in result.reason
    assert fake.calls == []  # docker was never invoked


def test_docker_cli_process_env_is_scrubbed(host_secrets: dict[str, str]) -> None:
    env = docker_cli_env()
    for name in host_secrets:
        assert name not in env
    assert env.get("HOME_MARKER_BENIGN") == "plain-host-value"


# -- isolation shape -------------------------------------------------------------


def test_container_spec_isolation_flags_and_single_mount(tmp_path: Path) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    box = provider.provision(SPACE, "alice")
    assert provider.exec(box, ["gh", "pr", "list"]).ok
    run = fake.calls[-1]
    assert run[:3] == ["docker", "run", "--rm"]
    assert _flag_values(run, "--network") == ["none"]
    assert "--read-only" in run
    assert _flag_values(run, "--cap-drop") == ["ALL"]
    assert _flag_values(run, "--security-opt") == ["no-new-privileges"]
    assert _flag_values(run, "--user")[0].split(":")[0] not in {"0", "root"}
    assert _flag_values(run, "--workdir") == [CONTAINER_WORKDIR]
    assert "--privileged" not in run
    assert not any("docker.sock" in t for t in run)
    mounts = _flag_values(run, "--mount")
    assert mounts == [
        f"type=bind,source={box.workdir},target={CONTAINER_WORKDIR}",
        f"type=bind,source={box.workdir / '.git'},target={CONTAINER_WORKDIR}/.git,readonly",
    ]
    # Image then the gated argv, nothing after.
    assert run[-4:] == [IMAGE, "gh", "pr", "list"]


def test_two_docker_teammates_mount_different_worktrees(tmp_path: Path) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    alice, bob = provider.provision(SPACE, "alice"), provider.provision(SPACE, "bob")
    alice.workspace().write("same.txt", "alice\n")
    bob.workspace().write("same.txt", "bob\n")
    provider.exec(alice, ["gh", "pr", "list"])
    provider.exec(bob, ["gh", "pr", "list"])
    a_mount = _flag_values(fake.calls[0], "--mount")[0]
    b_mount = _flag_values(fake.calls[1], "--mount")[0]
    assert str(alice.workdir) in a_mount and str(bob.workdir) not in a_mount
    assert str(bob.workdir) in b_mount and str(alice.workdir) not in b_mount
    assert (alice.workdir / "same.txt").read_text() == "alice\n"
    assert (bob.workdir / "same.txt").read_text() == "bob\n"
    names = [_flag_values(c, "--name")[0] for c in fake.calls]
    assert len(set(names)) == 2


@pytest.mark.parametrize(
    ("change", "needle"),
    [
        ({"network": "host"}, "no network"),
        ({"network": "bridge"}, "no network"),
        ({"user": "0:0"}, "non-root"),
        ({"user": "root"}, "non-root"),
        ({"read_only_rootfs": False}, "read-only"),
        ({"image": ""}, "CREW_SANDBOX_IMAGE"),
        ({"image": "--privileged"}, "plain image"),
        ({"extra_mounts": (Mount("/var/run/docker.sock", "/var/run/docker.sock"),)}, "forbidden"),
        ({"extra_mounts": (Mount("/etc", "/host-etc", read_only=True),)}, "outside the teammate worktree"),
        ({"env": (("OPENAI_API_KEY", "x"),)}, "secret-shaped"),
        ({"env": (("BAD NAME", "x"),)}, "plain variable"),
    ],
)
def test_spec_violations_fail_closed(tmp_path: Path, change: dict[str, Any], needle: str) -> None:
    root = tmp_path / "wt"
    root.mkdir()
    spec = ContainerSpec(image=IMAGE, workdir_source=str(root))
    assert spec.violations(allowed_root=root) == []
    bad = ContainerSpec(**{"image": IMAGE, "workdir_source": str(root), **change})
    problems = bad.violations(allowed_root=root)
    assert any(needle in p for p in problems), problems


# -- gates: flag, image, shell gate, policy --------------------------------------


def test_docker_is_off_without_the_flag(tmp_path: Path) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts(docker_enabled=False))
    result = provider.exec(provider.provision(SPACE, "alice"), ["gh", "pr", "list"])
    assert result.denied and FLAG_DOCKER_SANDBOX in result.reason
    assert fake.calls == []


def test_docker_without_an_image_is_refused(tmp_path: Path) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts(image=""))
    result = provider.exec(provider.provision(SPACE, "alice"), ["gh", "pr", "list"])
    assert result.denied and "CREW_SANDBOX_IMAGE" in result.reason
    assert fake.calls == []


@pytest.mark.parametrize(
    "command",
    ["gh pr list; cat /etc/passwd", "python -c 1", "sh -c id", ["gh", "pr", "view", "../../x"], "/usr/bin/gh pr list"],
)
def test_docker_never_widens_the_shell_gate(tmp_path: Path, command: Any) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    result = provider.exec(provider.provision(SPACE, "alice"), command)
    assert result.denied and not result.ok
    assert fake.calls == []


def test_mutating_command_needs_approval_in_docker_too(tmp_path: Path) -> None:
    fake = FakeDocker()
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    box = provider.provision(SPACE, "alice")
    held = provider.exec(box, ["gh", "issue", "create", "--title", "x"])
    assert held.confirm and not held.ok and fake.calls == []
    assert provider.exec(box, ["gh", "issue", "create", "--title", "x"], approved=True).ok
    assert len(fake.calls) == 1


def test_laptop_sandbox_cannot_be_run_by_docker_provider(tmp_path: Path) -> None:
    fake = FakeDocker()
    settings = _settings(tmp_path)
    laptop_box = LaptopProvider(settings).provision(SPACE, "alice")
    result = DockerProvider(settings, runner=fake, options=_opts()).exec(laptop_box, ["gh", "pr", "list"])
    assert result.denied and "not provisioned by the docker provider" in result.reason
    assert fake.calls == []


def test_release_removes_leftover_containers_by_label(tmp_path: Path) -> None:
    fake = FakeDocker(stdout="abc123\ndef456\n")
    provider = DockerProvider(_settings(tmp_path), runner=fake, options=_opts())
    box = provider.provision(SPACE, "alice")
    provider.release(box)
    assert fake.calls[0][:3] == ["docker", "ps", "--all"]
    assert "label=ai.netie.crew.agent=alice" in fake.calls[0]
    assert fake.calls[1] == ["docker", "rm", "--force", "abc123", "def456"]


def test_timeout_force_removes_the_container(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def slow(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        if argv[1] == "run":
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    provider = DockerProvider(_settings(tmp_path), runner=slow, options=_opts())
    result = provider.exec(provider.provision(SPACE, "alice"), ["gh", "pr", "list"], timeout=1)
    assert not result.ok and "timed out" in result.reason
    name = _flag_values(calls[0], "--name")[0]
    assert calls[1] == ["docker", "rm", "--force", name]


# -- laptop provider ---------------------------------------------------------------


def test_laptop_provider_runs_in_the_teammate_worktree(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []

    def run(argv: list[str], timeout: float = 20.0, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
        seen.append({"argv": argv, "cwd": cwd})
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    settings = _settings(tmp_path)
    provider = provider_for(settings, _opts(provider=SANDBOX_LAPTOP), runner=run)
    assert isinstance(provider, LaptopProvider)
    alice, bob = provider.provision(SPACE, "alice"), provider.provision(SPACE, "bob")
    assert provider.exec(alice, ["gh", "pr", "list"]).backend == BACKEND_LAPTOP
    provider.exec(bob, ["gh", "pr", "list"])
    assert [s["cwd"] for s in seen] == [str(alice.workdir), str(bob.workdir)]
    assert provider.exec(alice, "gh pr list && rm -rf x").denied
    assert len(seen) == 2


def test_provider_for_selects_docker_only_when_configured(tmp_path: Path) -> None:
    assert isinstance(provider_for(_settings(tmp_path), _opts()), DockerProvider)
    assert isinstance(provider_for(_settings(tmp_path), _opts(provider=SANDBOX_LAPTOP)), LaptopProvider)
    assert isinstance(provider_for(_settings(tmp_path), SandboxSettings()), LaptopProvider)


# -- settings and policy -------------------------------------------------------------


def test_settings_default_to_shared_laptop_and_docker_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CREW_TEAMMATE_WORKSPACE", "CREW_SANDBOX_PROVIDER", FLAG_DOCKER_SANDBOX, "CREW_SANDBOX_IMAGE"):
        monkeypatch.delenv(name, raising=False)
    off = load_sandbox_settings()
    assert (off.teammate_workspace, off.provider, off.docker_enabled, off.image) == (
        TEAMMATE_WS_SHARED, SANDBOX_LAPTOP, False, "",
    )

    monkeypatch.setenv("CREW_TEAMMATE_WORKSPACE", "worktree")
    monkeypatch.setenv("CREW_SANDBOX_PROVIDER", "docker")
    monkeypatch.setenv(FLAG_DOCKER_SANDBOX, "1")
    monkeypatch.setenv("CREW_SANDBOX_IMAGE", IMAGE)
    on = load_sandbox_settings()
    assert (on.teammate_workspace, on.provider, on.docker_enabled, on.image) == (
        TEAMMATE_WS_WORKTREE, SANDBOX_DOCKER, True, IMAGE,
    )
    assert on.worktrees is True
    # Unknown values fall back to the safe defaults, never to docker.
    assert load_sandbox_settings({"CREW_SANDBOX_PROVIDER": "podman-host"}).provider == SANDBOX_LAPTOP
    assert load_sandbox_settings({"CREW_TEAMMATE_WORKSPACE": "yolo"}).teammate_workspace == TEAMMATE_WS_SHARED


def test_docker_is_never_an_operator_shell_backend(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # CrewShell would run an unknown backend on the laptop adapter; docker must not reach it.
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path / "crew"))
    monkeypatch.setenv("CREW_RUNTIME_BACKEND", "docker")
    assert config.load_settings().runtime_backend == BACKEND_LAPTOP


def test_decide_runtime_docker_needs_its_flag_and_keeps_the_allowlist() -> None:
    off, why = policy.decide_runtime(["gh", "pr", "list"], backend=BACKEND_DOCKER, isolate_enabled=False)
    assert off == policy.DENY and FLAG_DOCKER_SANDBOX in why
    on, _ = policy.decide_runtime(
        ["gh", "pr", "list"], backend=BACKEND_DOCKER, isolate_enabled=False, docker_enabled=True
    )
    assert on == policy.ALLOW
    other, _ = policy.decide_runtime(
        ["python", "-c", "1"], backend=BACKEND_DOCKER, isolate_enabled=False, docker_enabled=True
    )
    assert other == policy.DENY
