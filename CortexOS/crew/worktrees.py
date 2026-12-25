"""One git worktree per teammate (#507). Original Cortex code.

The space workspace (``data/crew/spaces/<id>/ws``, see :mod:`workspace`) is the
*base*: a git repository on branch ``main``. Each teammate gets its own branch
``crew/<agent>`` checked out in its own worktree at
``data/crew/spaces/<id>/teammates/<agent>``. That directory sits outside the
base, so two teammates can edit the same file at the same time and neither
write lands on the other or on the base.

Nothing reaches the base until the Manager picks it. :meth:`compare` lists
every teammate's change against the commit it branched from (the full diff;
callers preview it for display, the stored diff is never cut). :meth:`pick`
merges one teammate's branch, or only the named paths from it, into the base.
A merge that conflicts is aborted and refused with the conflicting paths; it
is never half-applied.

Git runs with a scrubbed environment (no provider keys, see
:mod:`CortexOS.integrations.harness.secrets`), no system or global config, no
hooks, no fsmonitor and no signing, so a file a teammate writes can never make
git execute anything. The workspace jail refuses any path through ``.git``.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from CortexOS.crew.workspace import SpaceWorkspace, WorkspaceError
from CortexOS.integrations.harness import secrets as harness_secrets

BASE_BRANCH = "main"
BRANCH_PREFIX = "crew/"
TEAMMATES_DIR = "teammates"
GIT_TIMEOUT_S = 30.0
COMMIT_NAME = "Cortex Crew"
COMMIT_EMAIL = "crew@localhost"

_AGENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: Config passed on every git call. Each one closes a way for a file inside the
#: workspace, or the operator's own git setup, to run code or change behaviour.
SAFE_GIT_CONFIG: tuple[str, ...] = (
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "core.fsmonitor=false",
    "-c", "core.autocrlf=false",
    "-c", "commit.gpgsign=false",
    "-c", "tag.gpgsign=false",
    "-c", "merge.ff=false",
    "-c", f"init.defaultBranch={BASE_BRANCH}",
    "-c", f"user.name={COMMIT_NAME}",
    "-c", f"user.email={COMMIT_EMAIL}",
)

# Inherited git variables that would point a call at some other repository.
_GIT_REDIRECT_ENVS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_CEILING_DIRECTORIES",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_EXEC_PATH",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
        "GIT_ASKPASS",
        "GIT_EDITOR",
        "GIT_PAGER",
    }
)

GitRun = Callable[..., subprocess.CompletedProcess[str]]


class WorktreeError(ValueError):
    """Worktree refused or git failed. The text is safe to show an agent."""


def git_env() -> dict[str, str]:
    """Env for a git child: scrubbed of secrets, cut off from host git config."""
    env = {
        k: v
        for k, v in harness_secrets.scrub(os.environ).items()
        if k not in _GIT_REDIRECT_ENVS and not k.startswith("GIT_CONFIG_KEY_")
        and not k.startswith("GIT_CONFIG_VALUE_")
    }
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = COMMIT_NAME
    env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = COMMIT_EMAIL
    env["LC_ALL"] = "C"
    return env


def _run_git(argv: list[str], *, cwd: str, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, cwd=cwd, env=git_env(), capture_output=True, text=True, timeout=timeout
    )


def check_agent(agent: str) -> str:
    """Return ``agent`` if it is safe as a directory and branch name, else refuse."""
    value = (agent or "").strip()
    if not _AGENT_RE.match(value):
        raise WorktreeError(
            f"teammate id {agent!r} is not a safe worktree name "
            "(letters, digits, '-' and '_', at most 64)"
        )
    return value


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str  # A added, M modified, D deleted, R renamed
    added: int
    removed: int

    def public(self) -> dict[str, Any]:
        return {"path": self.path, "status": self.status, "added": self.added, "removed": self.removed}


@dataclass(frozen=True)
class Candidate:
    """One teammate's work against the base commit it branched from."""

    agent: str
    branch: str
    head: str
    fork_point: str
    files: tuple[FileChange, ...]
    diff: str

    @property
    def changed(self) -> bool:
        return bool(self.files)

    def public(self, *, diff_preview_chars: int | None = None) -> dict[str, Any]:
        diff = self.diff
        truncated = False
        if diff_preview_chars is not None and len(diff) > diff_preview_chars:
            diff, truncated = diff[:diff_preview_chars], True
        return {
            "agent": self.agent,
            "branch": self.branch,
            "head": self.head,
            "fork_point": self.fork_point,
            "files": [f.public() for f in self.files],
            "diff": diff,
            "diff_chars": len(self.diff),
            "diff_preview_truncated": truncated,
        }


@dataclass(frozen=True)
class PickResult:
    agent: str
    paths: tuple[str, ...]
    base_head: str
    applied: tuple[str, ...]


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(root: Path) -> threading.Lock:
    key = str(root)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


@dataclass
class TeammateWorktrees:
    """Git worktrees for the teammates of one space."""

    space_root: Path
    run: GitRun = field(default=_run_git)
    timeout: float = GIT_TIMEOUT_S

    def __post_init__(self) -> None:
        self.space_root = Path(self.space_root).resolve()
        self.base = self.space_root / "ws"
        self.trees = self.space_root / TEAMMATES_DIR
        self._lock = _lock_for(self.space_root)

    # -- git plumbing -----------------------------------------------------------

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        argv = ["git", *SAFE_GIT_CONFIG, *args]
        try:
            result = self.run(argv, cwd=str(cwd or self.base), timeout=self.timeout)
        except FileNotFoundError as exc:
            raise WorktreeError("git is not installed; teammate worktrees need git") from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WorktreeError(f"git {args[0]} failed: {type(exc).__name__}") from exc
        if check and result.returncode != 0:
            detail = harness_secrets.redact_secrets((result.stderr or result.stdout or "").strip(), limit=400)
            raise WorktreeError(f"git {args[0]} failed: {detail or 'exit ' + str(result.returncode)}")
        return result

    def _rev(self, ref: str, cwd: Path | None = None) -> str:
        return self._git("rev-parse", "--verify", ref + "^{commit}", cwd=cwd).stdout.strip()

    def _commit_all(self, cwd: Path, message: str) -> str | None:
        """Stage everything in ``cwd`` and commit. None when nothing changed."""
        self._git("add", "-A", "--", ".", cwd=cwd)
        staged = self._git("diff", "--cached", "--quiet", cwd=cwd, check=False)
        if staged.returncode == 0:
            return None
        self._git("commit", "-q", "--no-verify", "-m", message, cwd=cwd)
        return self._rev("HEAD", cwd=cwd)

    # -- base -------------------------------------------------------------------

    def _ensure_base(self) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        git_marker = self.base / ".git"
        if not git_marker.exists():
            self._git("init", "-q", "-b", BASE_BRANCH)
            self._git("commit", "-q", "--allow-empty", "--no-verify", "-m", "crew: space base")
        elif not git_marker.is_dir():
            raise WorktreeError("space workspace .git is not a directory; refusing to use it")
        current = self._git("symbolic-ref", "--short", "HEAD").stdout.strip()
        if current != BASE_BRANCH:
            raise WorktreeError(f"space base is on {current!r}, expected {BASE_BRANCH!r}")
        # Whatever the Manager wrote straight into the space is what teammates fork from.
        self._commit_all(self.base, "crew: snapshot space workspace")

    def base_workspace(self) -> SpaceWorkspace:
        return SpaceWorkspace(self.base)

    # -- teammates --------------------------------------------------------------

    def path_for(self, agent: str) -> Path:
        return self.trees / check_agent(agent)

    def branch_for(self, agent: str) -> str:
        return BRANCH_PREFIX + check_agent(agent)

    def provisioned(self) -> list[str]:
        if not self.trees.is_dir():
            return []
        return sorted(p.name for p in self.trees.iterdir() if p.is_dir() and _AGENT_RE.match(p.name))

    def provision(self, agent: str) -> Path:
        """Create (or reuse) the teammate's worktree. Returns its path."""
        path = self.path_for(agent)
        branch = self.branch_for(agent)
        with self._lock:
            self._ensure_base()
            if (path / ".git").is_file():
                return path
            if path.exists() and any(path.iterdir()):
                raise WorktreeError(f"{path.name}: directory exists and is not a worktree")
            self.trees.mkdir(parents=True, exist_ok=True)
            self._git("worktree", "prune")
            exists = self._git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, check=False)
            if exists.returncode == 0:
                self._git("worktree", "add", "-q", str(path), branch)
            else:
                self._git("worktree", "add", "-q", "-b", branch, str(path), BASE_BRANCH)
        return path

    def workspace(self, agent: str) -> SpaceWorkspace:
        """The teammate's jailed workspace, rooted at its own worktree."""
        return SpaceWorkspace(self.provision(agent))

    def commit(self, agent: str, message: str = "") -> str | None:
        path = self.path_for(agent)
        if not (path / ".git").is_file():
            raise WorktreeError(f"no worktree for teammate {agent}")
        return self._commit_all(path, message or f"crew: work by {agent}")

    # -- compare and pick -------------------------------------------------------

    def candidate(self, agent: str) -> Candidate:
        path = self.path_for(agent)
        branch = self.branch_for(agent)
        if not (path / ".git").is_file():
            raise WorktreeError(f"no worktree for teammate {agent}")
        self.commit(agent)
        head = self._rev(branch)
        fork = self._git("merge-base", BASE_BRANCH, branch).stdout.strip()
        statuses: dict[str, str] = {}
        raw =self._git("diff", "--name-status", "--no-renames", "-z", fork, head).stdout
        tokens = [t for t in raw.split("\0") if t]
        for status, name in zip(tokens[0::2], tokens[1::2], strict=False):
            statuses[name] = status[:1]
        counts: dict[str, tuple[int, int]] = {}
        numstat = self._git("diff", "--numstat", "--no-renames", "-z", fork, head).stdout
        for entry in (e for e in numstat.split("\0") if e):
            plus, minus, name = entry.split("\t", 2)
            counts[name] = (
                int(plus) if plus.isdigit() else 0,
                int(minus) if minus.isdigit() else 0,
            )
        files = tuple(
            FileChange(name, statuses[name], *counts.get(name, (0, 0))) for name in sorted(statuses)
        )
        diff = self._git("diff", "--no-renames", "--no-color", fork, head).stdout
        return Candidate(agent, branch, head, fork, files, diff)

    def compare(self, agents: list[str] | None = None) -> list[Candidate]:
        """Every named (default: every provisioned) teammate's candidate, in name order."""
        chosen = sorted(dict.fromkeys(agents)) if agents else self.provisioned()
        with self._lock:
            self._ensure_base()
            return [self.candidate(agent) for agent in chosen]

    def _check_paths(self, paths: list[str]) -> list[str]:
        clean: list[str] = []
        jail = self.base_workspace()
        for raw in paths:
            try:
                target = jail.resolve(raw)
            except WorkspaceError as exc:
                raise WorktreeError(f"{raw!r}: {exc}") from exc
            rel = target.relative_to(jail.root).as_posix()
            if rel in {"", "."}:
                raise WorktreeError("name the files to pick, or pick the whole branch")
            clean.append(rel)
        return list(dict.fromkeys(clean))

    def pick(self, agent: str, paths: list[str] | None = None) -> PickResult:
        """Bring one teammate's work into the base. Other teammates are untouched.

        With ``paths`` only those files are taken from the teammate's branch
        (a file the teammate deleted is deleted). Without, the whole branch is
        merged; a conflict aborts the merge and is refused, never half-applied.
        """
        branch = self.branch_for(agent)
        with self._lock:
            self._ensure_base()
            cand = self.candidate(agent)
            if not cand.changed:
                raise WorktreeError(f"teammate {agent} has no changes to pick")
            changed = {f.path: f for f in cand.files}
            if paths:
                wanted = self._check_paths(paths)
                missing = [p for p in wanted if p not in changed]
                if missing:
                    raise WorktreeError(f"teammate {agent} did not change: {', '.join(missing)}")
                for rel in wanted:
                    if changed[rel].status == "D":
                        self._git("rm", "-q", "--ignore-unmatch", "--", rel)
                    else:
                        self._git("checkout", cand.head, "--", rel)
                self._git("commit", "-q", "--no-verify", "-m", f"crew: pick {', '.join(wanted)} from {agent}")
                applied = tuple(wanted)
            else:
                merged = self._git("merge", "--no-ff", "--no-edit", "-m", f"crew: pick {agent}", branch, check=False)
                if merged.returncode != 0:
                    conflicts = self._git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
                    self._git("merge", "--abort", check=False)
                    if conflicts:
                        raise WorktreeError(
                            f"picking {agent} conflicts with the base in: {', '.join(conflicts)}; "
                            "base left unchanged - pick named paths instead"
                        )
                    detail = harness_secrets.redact_secrets((merged.stderr or merged.stdout).strip(), limit=400)
                    raise WorktreeError(f"merge of {agent} failed: {detail}")
                applied = tuple(sorted(changed))
            return PickResult(agent, tuple(paths or ()), self._rev("HEAD"), applied)

    def discard(self, agent: str) -> None:
        """Remove a teammate's worktree and branch. The base is not touched."""
        path = self.path_for(agent)
        branch = self.branch_for(agent)
        with self._lock:
            if (path / ".git").is_file():
                self._git("worktree", "remove", "--force", str(path))
            self._git("worktree", "prune", check=False)
            self._git("branch", "-D", branch, check=False)


def worktrees_for(data_dir: Path, space_id: str, *, run: GitRun | None = None) -> TeammateWorktrees:
    if not _AGENT_RE.match(space_id or ""):
        raise WorktreeError(f"space id {space_id!r} is not a safe directory name")
    return TeammateWorktrees(Path(data_dir) / "spaces" / space_id, run=run or _run_git)


__all__ = [
    "BASE_BRANCH",
    "BRANCH_PREFIX",
    "Candidate",
    "FileChange",
    "PickResult",
    "SAFE_GIT_CONFIG",
    "TeammateWorktrees",
    "WorktreeError",
    "check_agent",
    "git_env",
    "worktrees_for",
]
