"""Ruff on tests/ may only shrink. A new finding is the old bad behaviour."""

from __future__ import annotations

from pathlib import Path

from scripts.check_ruff_baseline import diff, findings, load_baseline

ROOT = Path(__file__).resolve().parents[2]


def test_a_new_finding_fails_the_baseline() -> None:
    extra, gone = diff(["tests/x.py:F401"], [])
    assert extra == ["tests/x.py:F401"] and gone == []


def test_a_fixed_finding_must_leave_the_baseline() -> None:
    extra, gone = diff([], ["tests/x.py:F401"])
    assert extra == [] and gone == ["tests/x.py:F401"]


def test_ci_runs_the_baseline_script() -> None:
    yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python scripts/check_ruff_baseline.py" in yml


def test_baseline_header_says_it_may_only_shrink() -> None:
    text = (ROOT / "tests" / "ruff_baseline.txt").read_text(encoding="utf-8")
    assert "may only shrink" in text.splitlines()[0]
    assert load_baseline(text), "baseline is empty; keep the file as the shrink-only list"


def test_findings_are_path_and_code_without_a_line_number() -> None:
    blob = '[{"filename": "%s", "code": "F401"}]' % (ROOT / "tests" / "foo.py")
    assert findings(blob, ROOT) == ["tests/foo.py:F401"]
