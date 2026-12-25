"""Operator settings for teammate sandboxes (#504) and worktrees (#507).

Kept apart from :mod:`CortexOS.crew.config`, which the FreeRoute lane owns
(#215; ``tests/test_crew/test_cot_climb.py`` refuses branch diffs to it).
Every default is the old behaviour: a shared space workspace, the laptop
provider, Docker off.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from CortexOS.crew.config import BACKEND_LAPTOP

#: Per-teammate sandbox exec plane. Not an operator shell backend: CrewShell
#: and parse_runtime_backend never select it, so CREW_RUNTIME_BACKEND=docker
#: stays laptop.
BACKEND_DOCKER = "docker"
SANDBOX_LAPTOP = BACKEND_LAPTOP
SANDBOX_DOCKER = BACKEND_DOCKER
SANDBOX_PROVIDERS = frozenset({SANDBOX_LAPTOP, SANDBOX_DOCKER})
#: Docker teammate sandboxes run nothing unless this is 1. Off by default.
FLAG_DOCKER_SANDBOX = "CREW_DOCKER_SANDBOX"
#: Where a teammate's ws_* tools write. ``shared``: the space workspace every
#: agent shares (default, unchanged). ``worktree``: each teammate its own git
#: worktree; the Manager compares and picks.
TEAMMATE_WS_SHARED = "shared"
TEAMMATE_WS_WORKTREE = "worktree"
TEAMMATE_WS_MODES = frozenset({TEAMMATE_WS_SHARED, TEAMMATE_WS_WORKTREE})

ENV_TEAMMATE_WORKSPACE = "CREW_TEAMMATE_WORKSPACE"
ENV_SANDBOX_PROVIDER = "CREW_SANDBOX_PROVIDER"
ENV_SANDBOX_IMAGE = "CREW_SANDBOX_IMAGE"


def parse_sandbox_provider(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    return value if value in SANDBOX_PROVIDERS else SANDBOX_LAPTOP


def parse_teammate_workspace(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    if value in {"worktrees", "git", "git-worktree", "isolated"}:
        value = TEAMMATE_WS_WORKTREE
    return value if value in TEAMMATE_WS_MODES else TEAMMATE_WS_SHARED


@dataclass
class SandboxSettings:
    teammate_workspace: str = TEAMMATE_WS_SHARED
    provider: str = SANDBOX_LAPTOP
    docker_enabled: bool = False
    image: str = ""

    @property
    def worktrees(self) -> bool:
        return self.teammate_workspace == TEAMMATE_WS_WORKTREE


def load_sandbox_settings(env: Mapping[str, str] | None = None) -> SandboxSettings:
    src = os.environ if env is None else env
    return SandboxSettings(
        teammate_workspace=parse_teammate_workspace(src.get(ENV_TEAMMATE_WORKSPACE)),
        provider=parse_sandbox_provider(src.get(ENV_SANDBOX_PROVIDER)),
        docker_enabled=(src.get(FLAG_DOCKER_SANDBOX) or "").strip().lower() in {"1", "true", "yes", "on"},
        image=(src.get(ENV_SANDBOX_IMAGE) or "").strip(),
    )


__all__ = [
    "BACKEND_DOCKER",
    "FLAG_DOCKER_SANDBOX",
    "SANDBOX_DOCKER",
    "SANDBOX_LAPTOP",
    "SANDBOX_PROVIDERS",
    "TEAMMATE_WS_SHARED",
    "TEAMMATE_WS_WORKTREE",
    "SandboxSettings",
    "load_sandbox_settings",
    "parse_sandbox_provider",
    "parse_teammate_workspace",
]
