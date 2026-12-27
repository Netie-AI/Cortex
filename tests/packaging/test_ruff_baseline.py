"""Ruff on tests/ may only shrink. A new finding is the old bad behaviour."""

from __future__ import annotations

from pathlib import Path

from scripts.check_ruff_baseline import ceiling_sha256, diff, findings, load_baseline, report

ROOT = Path(__file__).resolve().parents[2]
#: sha256 of tests/ruff_ceiling.txt finding lines (day-1 set). The live
#: baseline may shrink; it may not grow past this ceiling.
DAY1_SHA256 = "88e5059d66ee78078a9cb9a86c4fb1e043820c1348aa0e46a2b835160fb58e69"


def test_a_new_finding_fails_the_baseline() -> None:
    extra, gone = diff(["tests/x.py:F401"], [])
    assert extra == ["tests/x.py:F401"] and gone == []
    assert report(extra, gone, [], 1) == 1


def test_a_gone_finding_is_a_warning_not_a_fail() -> None:
    extra, gone = diff([], ["tests/x.py:F401"])
    assert extra == [] and gone == ["tests/x.py:F401"]
    assert report(extra, gone, [], 0) == 0


def test_a_line_move_of_the_same_path_and_code_is_not_new() -> None:
    extra, gone = diff(["tests/x.py:F401"], ["tests/x.py:F401"])
    assert extra == [] and gone == []


def test_growing_the_baseline_past_the_ceiling_fails() -> None:
    assert report([], [], ["tests/x.py:F401"], 0) == 1


def test_day1_ceiling_sha256() -> None:
    lines = load_baseline((ROOT / "tests" / "ruff_ceiling.txt").read_text(encoding="utf-8"))
    assert ceiling_sha256(lines) == DAY1_SHA256, "do not grow tests/ruff_ceiling.txt; fix the finding"


def test_live_baseline_is_within_the_ceiling() -> None:
    live = load_baseline((ROOT / "tests" / "ruff_baseline.txt").read_text(encoding="utf-8"))
    ceiling = load_baseline((ROOT / "tests" / "ruff_ceiling.txt").read_text(encoding="utf-8"))
    grown, _ = diff(live, ceiling)
    assert grown == [], (
        "tests/ruff_baseline.txt grew past the day-1 ceiling: "
        + ", ".join(grown)
        + ". Fix the finding. Do not add a line to tests/ruff_baseline.txt"
    )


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


def test_report_does_not_invite_adding_a_baseline_line() -> None:
    text = Path(__file__).resolve().parents[2].joinpath("scripts", "check_ruff_baseline.py").read_text(
        encoding="utf-8"
    )
    assert "add the exact line" not in text
    assert "Do not add a line to tests/ruff_baseline.txt" in text
