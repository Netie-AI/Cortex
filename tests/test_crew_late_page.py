"""Late answers stay on the page they were asked from. Slash highlight and still().

Slash and still() are fixed here (same cause as Cortex#622, local to the two
files). The other late-nav cases wait on #622.
"""

from __future__ import annotations

from pathlib import Path

import pytest

NEED_622 = pytest.mark.xfail(strict=True, reason="Cortex#622")
ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "CortexOS" / "crew" / "ui" / "co-skills.js"
JOBS = ROOT / "CortexOS" / "crew" / "ui" / "co-jobs-page.js"
TABLES = ROOT / "CortexOS" / "crew" / "ui" / "co-tables.js"


def _slash_offer(src: str) -> str:
    return src.split("async function offerSlash", 1)[1].split("document.addEventListener", 1)[0]


def _still(src: str) -> str:
    return src.split("function still(page, feet)", 1)[1].split("/* ---- one job", 1)[0]


def test_slash_gate_fails_when_rebuild_resets_n_to_nought() -> None:
    bad = "async function offerSlash(t) { slash = { el, at: t, items, n: 0, pick, word }; } document.addEventListener"
    assert "n: 0" in _slash_offer(bad)


def test_slash_rebuild_keeps_the_highlighted_skill() -> None:
    chunk = _slash_offer(SKILLS.read_text(encoding="utf-8"))
    assert "n: 0" not in chunk
    assert "findIndex" in chunk or "stays(" in chunk


def test_still_gate_fails_when_hand_is_the_page_clock() -> None:
    bad = "function still(page, feet) { let top = page.scrollTop, hand = 0; } /* ---- one job"
    assert "hand = 0" in _still(bad)


def test_still_does_not_treat_the_page_clock_as_a_hand() -> None:
    chunk = _still(JOBS.read_text(encoding="utf-8"))
    assert "hand = 0" not in chunk
    assert "hand = -Infinity" in chunk


@NEED_622
def test_new_table_uses_from_not_go() -> None:
    line = next(row for row in TABLES.read_text(encoding="utf-8").splitlines() if "const start = (body)" in row)
    assert "Co.go" not in line
