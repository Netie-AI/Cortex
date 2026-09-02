from __future__ import annotations

import subprocess
from pathlib import Path

from CortexOS.crew.worktree import attach_worktree


def test_worktree_skips_without_root(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CREW_WORKTREE_ROOT", raising=False)
    out = attach_worktree("Scout", tmp_path)
    assert out["ok"] is False
    assert "unset" in out["error"]


def test_worktree_adds_when_root_is_git(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "--allow-empty", "-m", "i"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("CREW_WORKTREE_ROOT", str(repo))
    out = attach_worktree("Scout", tmp_path / "data")
    assert out["ok"] is True
    assert Path(out["path"]).is_dir()
