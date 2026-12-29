"""bug_log.py check: malformed lines fail; [fixed: path] and [fixed: path::node]."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "bug_log.py"

OPEN = "- [open] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it\n"
FIXED = "- [fixed: tests/test_export.py] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it\n"
FIXED_NODE = "- [fixed: tests/test_export.py::test_empty] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it\n"


def _run(text: str, tmp_path: Path, *, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    (tmp_path / "BUGS.md").write_text("# BUGS\n\n" + text, encoding="utf-8")
    if extra:
        for rel, body in extra.items():
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", str(tmp_path), "check"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_live_bugs_md_parses() -> None:
    got = subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert got.returncode == 0, got.stderr + got.stdout
    assert got.stdout.strip().startswith("ok ")


def test_ci_runs_bug_log_check() -> None:
    yml = (ROOT / ".github" / "workflows" / "pstack.yml").read_text(encoding="utf-8")
    assert "python scripts/bug_log.py check" in yml
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python scripts/bug_log.py check" in ci


def test_fenced_example_with_a_missing_file_is_ignored(tmp_path: Path) -> None:
    text = "```\n" + FIXED + "```\n"
    got = _run(text, tmp_path)
    assert got.returncode == 0, got.stderr + got.stdout


def test_malformed_line_fails(tmp_path: Path) -> None:
    got = _run("- [open] no date or slug here\n", tmp_path)
    assert got.returncode == 1
    said = got.stdout + got.stderr
    assert "is a list entry that is not" in said
    assert "Change it to that form, or write it as prose" in said


def test_fixed_path_must_exist(tmp_path: Path) -> None:
    got = _run(FIXED, tmp_path)
    assert got.returncode == 1
    assert "does not exist" in got.stdout or "does not exist" in got.stderr


def test_fixed_path_that_exists_passes(tmp_path: Path) -> None:
    got = _run(FIXED, tmp_path, extra={"tests/test_export.py": "def test_ok():\n    assert True\n"})
    assert got.returncode == 0, got.stderr + got.stdout


def test_fixed_node_must_exist(tmp_path: Path) -> None:
    got = _run(
        FIXED_NODE,
        tmp_path,
        extra={"tests/test_export.py": "def test_ok():\n    assert True\n"},
    )
    assert got.returncode == 1
    said = got.stdout + got.stderr
    assert "has no test_empty" in said


def test_fixed_node_that_exists_passes(tmp_path: Path) -> None:
    got = _run(
        FIXED_NODE,
        tmp_path,
        extra={"tests/test_export.py": "def test_empty():\n    assert True\n"},
    )
    assert got.returncode == 0, got.stderr + got.stdout


def test_three_open_lines_of_one_cause_warn_and_exit_zero(tmp_path: Path) -> None:
    lines = [f"- [open] 2026-12-27 src/a.py:{i} | empty-input | try {i}\n" for i in (1, 2, 3)]
    got = _run("".join(lines), tmp_path)
    assert got.returncode == 0, got.stderr + got.stdout
    said = got.stderr + got.stdout
    assert "empty-input" in said
    assert "FIX THE CAUSE NOW" in said or "::warning" in said
