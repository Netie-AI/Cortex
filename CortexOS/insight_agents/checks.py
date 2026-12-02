"""Code checks on claims. No model decides whether a figure is right.

A figure in a claim is supported when one of these holds:
- a numeric cell of a cited fact equals it within half a unit of its last
  shown digit, so the claim may round but not compute. "12.3%" may also match
  a ratio cell of 0.123;
- it is the row count of a cited fact;
- it appears as text inside a cited cell, for example the year in "2026-03";
- it was in the question the user asked.

The sign is compared by absolute value, because "fell 5%" is prose over -5. The
verifier checks direction.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from CortexOS.insight_agents.types import Fact

# Letters before a figure do not hide it: "RM1.25M" and "FY2026" are figures
# too. Extracting more can only drop a claim, never pass a wrong one.
_NUM_RE = re.compile(
    r"(?<![\d.])"
    r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
    r"(?:\s?(%|percent\b|k\b|K\b|mn\b|million\b|m\b|M\b|bn\b|billion\b|b\b|B\b))?"
)
_MULT = {
    "k": 1e3, "K": 1e3,
    "m": 1e6, "M": 1e6, "mn": 1e6, "million": 1e6,
    "b": 1e9, "B": 1e9, "bn": 1e9, "billion": 1e9,
}


def figures(text: str) -> list[tuple[str, float, int, str]]:
    """``(raw, value, decimals, suffix)`` for every figure in ``text``."""
    out = []
    for m in _NUM_RE.finditer(text or ""):
        whole, frac, suffix = m.group(1), m.group(2) or "", m.group(3) or ""
        raw = whole.replace(",", "") + (f".{frac}" if frac else "")
        out.append((raw, float(raw), len(frac), suffix))
    return out


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    try:  # Decimal and friends
        return float(value)
    except (TypeError, ValueError):
        return None


def _cells(facts: Iterable[Fact]) -> tuple[list[float], list[str]]:
    nums: list[float] = []
    texts: list[str] = []
    for fact in facts:
        nums.append(float(fact.row_count))
        for row in fact.rows:
            for cell in row.values():
                n = _numeric(cell)
                if n is not None:
                    nums.append(abs(n))
                elif cell is not None:
                    texts.append(str(cell))
    return nums, texts


def _supported(fig: tuple[str, float, int, str], nums: list[float], texts: list[str]) -> bool:
    raw, value, decimals, suffix = fig
    half = 0.5 * 10 ** (-decimals)
    mult = _MULT.get(suffix, 1.0)
    target, tol = value * mult, half * mult
    for n in nums:
        if abs(n - target) <= tol + 1e-9 * max(1.0, target):
            return True
        if suffix in ("%", "percent") and abs(n * 100.0 - value) <= half + 1e-9:
            return True
    token = re.compile(rf"(?<!\d){re.escape(raw)}(?!\d)")
    return any(token.search(t) for t in texts)


def unsupported_figures(text: str, facts: list[Fact], context: str = "") -> list[str]:
    """Figures in ``text`` that no cited fact (or the user's question) supports."""
    nums, texts = _cells(facts)
    ctx = {raw for raw, *_ in figures(context)}
    return [
        fig[0] for fig in figures(text) if fig[0] not in ctx and not _supported(fig, nums, texts)
    ]


def check_claim(
    text: str, fact_ids: list[str], facts_by_id: dict[str, Fact], *, context: str = ""
) -> str:
    """Empty string when the claim may go to the verifier; else why it was dropped."""
    if not fact_ids:
        return "uncited: no fact id"
    unknown = [f for f in fact_ids if f not in facts_by_id]
    if unknown:
        return f"cites a fact that did not execute: {', '.join(unknown)}"
    bad = unsupported_figures(text, [facts_by_id[f] for f in fact_ids], context)
    if bad:
        return f"figure not in cited rows: {', '.join(bad)}"
    return ""
