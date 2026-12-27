"""A failure is shown as a failure, never as an empty list or All clear.

Production fix is Cortex#622. Strict xfail until that PR lands.
"""

from __future__ import annotations

from pathlib import Path

import pytest

NEED_622 = pytest.mark.xfail(strict=True, reason="Cortex#622")
ROOT = Path(__file__).resolve().parents[1]
TODAY = ROOT / "CortexOS" / "crew" / "ui" / "co-today.js"
FIND = ROOT / "CortexOS" / "crew" / "ui" / "co-find.js"


def _empty_home_branch(src: str) -> str:
    draw = src.split("function draw(el)", 1)[1].split("Co.page(", 1)[0]
    return draw.split("if (!n)", 1)[1].split("const ready", 1)[0]


def test_empty_home_gate_fails_when_lost_is_skipped() -> None:
    bad = 'function draw(el) { if (!n) { el.append(needsBox()); return; } const ready = 1; d.lost.length'
    assert "lost" not in _empty_home_branch(bad)


@NEED_622
def test_home_does_not_say_all_clear_without_showing_a_lost_part() -> None:
    assert "lost" in _empty_home_branch(TODAY.read_text(encoding="utf-8"))


@NEED_622
def test_search_does_not_turn_a_failed_fetch_into_an_empty_list() -> None:
    src = FIND.read_text(encoding="utf-8")
    assert ", () => [])" not in src
