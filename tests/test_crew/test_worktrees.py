"""#507: one git worktree per teammate. Real git, temp dirs, no network."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from CortexOS.crew import worktrees as wt_mod
from CortexOS.crew.workspace import WorkspaceError, workspace_for
from CortexOS.crew.worktrees import WorktreeError, worktrees_for

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

SPACE = "space-1"


def _seed(tmp_path: Path) -> Path:
    data = tmp_path / "crew"
    base = workspace_for(data, SPACE)
    base.write("app/config.py", "LIMIT = 10\nMODE = 'safe'\n")
    base.write("README.md", "shared readme\n")
    return data


def _git_log(repo: Path) -> str:
    return subprocess.run(
        ["git", "log", "--format=%s", "main"], cwd=repo, capture_output=True, text=True,
        env=wt_mod.git_env(), check=True,
    ).stdout


def test_two_teammates_edit_the_same_file_with_no_clobber(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    alice = trees.workspace("alice")
    bob = trees.workspace("bob")

    # Separate directories, separate branches, both forked from the seeded base.
    assert alice.root != bob.root
    assert alice.root.parent == bob.root.parent == (data / "spaces" / SPACE / "teammates").resolve()
    assert "LIMIT = 10" in alice.read("app/config.py")
    assert "LIMIT = 10" in bob.read("app/config.py")

    # Both edit the same line of the same file, interleaved.
    alice.edit("app/config.py", "LIMIT = 10", "LIMIT = 25")
    bob.edit("app/config.py", "LIMIT = 10", "LIMIT = 99")
    alice.write("app/config.py", (alice.root / "app/config.py").read_text() + "# alice\n")
    bob.write("notes.md", "bob was here\n")

    # Each teammate reads back exactly its own edit, never the other's.
    a_text = (alice.root / "app/config.py").read_text()
    b_text = (bob.root / "app/config.py").read_text()
    assert "LIMIT = 25" in a_text and "# alice" in a_text and "99" not in a_text
    assert "LIMIT = 99" in b_text and "25" not in b_text and "# alice" not in b_text
    assert not (alice.root / "notes.md").exists()

    # The base the Manager sees is untouched until something is picked.
    base = trees.base_workspace()
    assert (base.root / "app/config.py").read_text() == "LIMIT = 10\nMODE = 'safe'\n"
    assert not (base.root / "notes.md").exists()
    assert trees.provisioned() == ["alice", "bob"]


def test_compare_lists_each_teammate_against_the_base_and_pick_takes_one(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    alice = trees.workspace("alice")
    bob = trees.workspace("bob")
    alice.edit("app/config.py", "LIMIT = 10", "LIMIT = 25")
    bob.edit("app/config.py", "LIMIT = 10", "LIMIT = 99")
    bob.write("notes.md", "bob was here\n")

    cands = {c.agent: c for c in trees.compare()}
    assert sorted(cands) == ["alice", "bob"]
    a, b = cands["alice"], cands["bob"]
    assert a.fork_point == b.fork_point  # same base commit
    assert [(f.path, f.status, f.added, f.removed) for f in a.files] == [("app/config.py", "M", 1, 1)]
    assert [(f.path, f.status) for f in b.files] == [("app/config.py", "M"), ("notes.md", "A")]
    assert "-LIMIT = 10" in a.diff and "+LIMIT = 25" in a.diff and "99" not in a.diff
    assert "+LIMIT = 99" in b.diff and "+bob was here" in b.diff
    shown = b.public(diff_preview_chars=20)
    assert shown["diff_preview_truncated"] is True and shown["diff_chars"] == len(b.diff)

    # Pick bob's whole branch: the base now has bob's edit and file, not alice's.
    result = trees.pick("bob")
    assert result.applied == ("app/config.py", "notes.md")
    base = trees.base_workspace().root
    assert (base / "app/config.py").read_text() == "LIMIT = 99\nMODE = 'safe'\n"
    assert (base / "notes.md").read_text() == "bob was here\n"
    assert "crew: pick bob" in _git_log(base)

    # Alice's worktree still holds her own candidate, unchanged by the pick.
    assert "LIMIT = 25" in (alice.root / "app/config.py").read_text()
    # Picking alice now conflicts on the same line: refused, base left as it was.
    with pytest.raises(WorktreeError, match=r"conflicts with the base in: app/config.py"):
        trees.pick("alice")
    assert (base / "app/config.py").read_text() == "LIMIT = 99\nMODE = 'safe'\n"
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=base, capture_output=True, text=True, env=wt_mod.git_env()
    ).stdout
    assert status == ""  # merge aborted cleanly, nothing half-applied


def test_pick_named_paths_only(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    bob = trees.workspace("bob")
    bob.edit("app/config.py", "LIMIT = 10", "LIMIT = 99")
    bob.write("notes.md", "bob was here\n")
    (bob.root / "README.md").unlink()

    res = trees.pick("bob", ["notes.md", "README.md"])
    base = trees.base_workspace().root
    assert res.applied == ("notes.md", "README.md")
    assert (base / "notes.md").read_text() == "bob was here\n"
    assert not (base / "README.md").exists()  # the teammate's delete is applied
    assert "LIMIT = 10" in (base / "app/config.py").read_text()  # not picked, not applied

    with pytest.raises(WorktreeError, match="did not change"):
        trees.pick("bob", ["never.txt"])
    with pytest.raises(WorktreeError, match="escape"):
        trees.pick("bob", ["../ws/notes.md"])


def test_teammate_forks_from_what_the_manager_wrote_last(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    trees.workspace("alice")
    trees.base_workspace().write("brief.md", "brief v2\n")  # Manager writes after alice forked
    carol = trees.workspace("carol")
    assert (carol.root / "brief.md").read_text() == "brief v2\n"
    assert not (trees.path_for("alice") / "brief.md").exists()
    # A provisioned teammate keeps its worktree and uncommitted work on re-provision.
    trees.workspace("alice").write("draft.md", "wip\n")
    assert (trees.workspace("alice").root / "draft.md").read_text() == "wip\n"


def test_discard_removes_one_teammate_only(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    trees.workspace("alice").write("a.md", "a\n")
    trees.workspace("bob").write("b.md", "b\n")
    trees.discard("alice")
    assert trees.provisioned() == ["bob"]
    assert [c.agent for c in trees.compare()] == ["bob"]
    # Re-provisioning gives alice a fresh worktree off the base.
    assert not (trees.workspace("alice").root / "a.md").exists()


def test_git_dir_is_outside_the_jail_and_hooks_never_run(tmp_path: Path) -> None:
    data = _seed(tmp_path)
    trees = worktrees_for(data, SPACE)
    alice = trees.workspace("alice")
    for bad in (".git/hooks/pre-commit", ".GIT/config", "sub/.git/config", ".git./x"):
        with pytest.raises(WorkspaceError, match=".git"):
            alice.write(bad, "#!/bin/sh\ntouch pwned\n")
        with pytest.raises(WorkspaceError, match=".git"):
            trees.base_workspace().write(bad, "x")
    assert ".git" not in trees.base_workspace().ls(".")
    assert ".git" not in trees.base_workspace().glob("*")

    # Even hooks planted on disk out of band never run: hooksPath is null.
    # These are hooks --no-verify does NOT skip, so only hooksPath stops them.
    pwned = tmp_path / "pwned"
    hooks = trees.base / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for name in ("post-commit", "post-merge", "pre-merge-commit", "reference-transaction", "post-checkout"):
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\necho {name} >> {pwned}\n")
        hook.chmod(0o755)
    alice.write("x.md", "x\n")
    trees.pick("alice")
    trees.workspace("dave").write("d.md", "d\n")
    trees.pick("dave", ["d.md"])
    assert not pwned.exists()

    # Control: the same repo without the safe config does run them, so the
    # assertion above can fail.
    base = trees.base
    (base / "control.md").write_text("c\n")
    env = wt_mod.git_env()
    subprocess.run(["git", "add", "control.md"], cwd=base, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "control"], cwd=base, env=env, check=True)
    assert pwned.exists()


@pytest.mark.parametrize("agent", ["", "../x", "a/b", "-rf", "a b", "x" * 65, ".git"])
def test_unsafe_teammate_ids_are_refused(tmp_path: Path, agent: str) -> None:
    trees = worktrees_for(tmp_path / "crew", SPACE)
    with pytest.raises(WorktreeError, match="not a safe"):
        trees.provision(agent)


def test_git_child_env_has_no_provider_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "fake-host-openai-value")
    monkeypatch.setenv("CORTEX_FREEROUTE_TOKEN", "fake-host-freeroute-value")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    seen: list[dict[str, str]] = []

    def spy(argv: list[str], *, cwd: str, timeout: float) -> subprocess.CompletedProcess[str]:
        env = wt_mod.git_env()
        seen.append(env)
        return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)

    data = _seed(tmp_path)
    worktrees_for(data, SPACE, run=spy).workspace("alice").write("a.md", "a\n")
    assert seen
    for env in seen:
        assert "OPENAI_API_KEY" not in env and "CORTEX_FREEROUTE_TOKEN" not in env
        assert "GIT_DIR" not in env
        assert env["GIT_CONFIG_NOSYSTEM"] == "1"
