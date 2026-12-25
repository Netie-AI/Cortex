"""A forecast from the company's own months (or weeks), or a plain statement that there is none.

Five simple methods are tried on months held back from them. The one with the smallest error is
used only when it beats "same as last month"; otherwise nothing is forecast. The range comes from
how far that method missed on the held-back months.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from CortexOS.crew import day as company_day
from CortexOS.crew.outputs_figures import (
    Figure,
    OutputError,
    Scale,
    day_name,
    month_name,
    series,
    step,
    unfinished,
    why_missing,
)

MIN_PERIODS = 12
MAX_PERIODS = 12
#: A method must cut the error of "same as last month" by this share to be used.
BETTER_BY = 0.05
BASE = "last_value"
NAMES = {
    BASE: "Same as last month",
    "same_month_last_year": "Same month last year",
    "moving_average": "Average of the last 3 months",
    "trend": "Straight line through the last 12 months",
    "seasonal": "Straight line with a monthly pattern",
}
Method = Callable[[Sequence[float], int], list[float] | None]


def _line(values: Sequence[float]) -> tuple[float, float]:
    """(level at the first value, change for each step), by least squares."""
    n = len(values)
    mid, mean = (n - 1) / 2, sum(values) / n
    spread = sum((i - mid) ** 2 for i in range(n))
    slope = sum((i - mid) * (v - mean) for i, v in enumerate(values)) / spread if spread else 0.0
    return mean - slope * mid, slope


def _last(past: Sequence[float], ahead: int) -> list[float]:
    return [past[-1]] * ahead


def _year_ago(past: Sequence[float], ahead: int) -> list[float] | None:
    return [past[len(past) - 12 + i % 12] for i in range(ahead)] if len(past) >= 12 else None


def _average(past: Sequence[float], ahead: int) -> list[float]:
    return [sum(past[-3:]) / 3] * ahead


def _trend(past: Sequence[float], ahead: int) -> list[float]:
    used = past[-12:]
    start, slope = _line(used)
    return [start + slope * (len(used) + i) for i in range(ahead)]


def _seasonal(past: Sequence[float], ahead: int) -> list[float] | None:
    if len(past) < 12 or min(past) <= 0:
        return None
    pattern = [1.0] * 12
    start = slope = 0.0
    # The line and the monthly pattern each hide part of the other, so they are fitted in turns.
    for _ in range(20):
        start, slope = _line([v / pattern[i % 12] for i, v in enumerate(past)])
        fitted = [start + slope * i for i in range(len(past))]
        if min(fitted) <= 0:
            return None
        shares: list[list[float]] = [[] for _ in range(12)]
        for i, (seen, level) in enumerate(zip(past, fitted, strict=True)):
            shares[i % 12].append(seen / level)
        pattern = [sum(s) / len(s) for s in shares]
        even = sum(pattern) / 12
        pattern = [p / even for p in pattern]
    return [(start + slope * i) * pattern[i % 12] for i in range(len(past), len(past) + ahead)]


METHODS: dict[str, Method] = {
    BASE: _last,
    "same_month_last_year": _year_ago,
    "moving_average": _average,
    "trend": _trend,
    "seasonal": _seasonal,
}


def _held_back(values: Sequence[float], method: Method, first: int, ahead: int) -> list[list[float]] | None:
    """The misses at each step ahead, from every start in the held-back months."""
    misses: list[list[float]] = [[] for _ in range(ahead)]
    for at in range(first, len(values)):
        made = method(values[:at], min(ahead, len(values) - at))
        if made is None:
            return None
        for i, guess in enumerate(made):
            misses[i].append(values[at + i] - guess)
    return misses


def _width(misses: Sequence[float]) -> float:
    """The size that about 8 in 10 past misses stay inside; the largest one when there are few."""
    size = sorted(abs(m) for m in misses)
    return size[min(len(size), math.ceil(0.8 * (len(size) + 1))) - 1]


def _in_weeks(made: dict[str, Any]) -> dict[str, Any]:
    """The same words for a figure that is by week. The names of the fields stay."""
    said = {**made, "notes": [n[:1].upper() + n[1:].replace("month", "week") for n in made["notes"]]}
    for key in ("message", "method", "methods"):
        if key in said:
            said[key] = json.loads(json.dumps(said[key]).replace("month", "week"))
    return said


def forecast(figure: Figure, periods: int = 3, *, today: date | None = None, as_of: date | None = None) -> dict[str, Any]:
    """``ok`` true with the months (or weeks: ``every`` says) ahead, or false with ``reason`` and ``message``."""
    made = _forecast(figure, periods, today=today, as_of=as_of)
    made["every"] = figure.every
    return _in_weeks(made) if figure.every == "week" else made


def _forecast(figure: Figure, periods: int = 3, *, today: date | None = None, as_of: date | None = None) -> dict[str, Any]:
    today = today or company_day.today()
    if isinstance(periods, bool) or not isinstance(periods, int) or not 1 <= periods <= MAX_PERIODS:
        raise OutputError(f"Ask for 1 to {MAX_PERIODS} months.")
    known = as_of or figure.as_of
    out: dict[str, Any] = {
        "ok": False,
        "tile_id": figure.id,
        "title": figure.title,
        "currency": figure.main()[1],
        "question": figure.question,
        "as_of": known.isoformat() if known else None,
        "read_on": today.isoformat(),
        "notes": [],
    }

    def no(reason: str, message: str) -> dict[str, Any]:
        return {**out, "reason": reason, "message": message}

    if not figure.ok:
        return no("no_figure", f"No forecast: '{figure.title}' is not available. {why_missing(figure)}")
    try:
        points, column = series(figure)
    except OutputError as exc:
        return no("not_by_month", f"No forecast: {exc}")
    notes: list[str] = out["notes"]
    out["column"] = column
    while points and unfinished(points[-1][0], known, today):
        notes.append(f"{month_name(points[-1][0])} is not finished, so it was left out.")
        points.pop()
    for i in range(len(points) - 1, 0, -1):
        if step(points[i - 1][0], 1) != points[i][0]:
            notes.append(
                f"There is no figure for {month_name(step(points[i - 1][0], 1))}, "
                f"so only the months from {month_name(points[i][0])} were used."
            )
            points = points[i:]
            break
    n = len(points)
    out["used"] = {"months": n, "from": points[0][0] if points else None, "to": points[-1][0] if points else None}
    if n < MIN_PERIODS:
        return no(
            "too_short",
            f"No forecast: it needs {MIN_PERIODS} complete months in a row and there are {n}.",
        )
    values = [float(v) for _, v in points]
    recent = sorted(values[-4:-1])[1]
    if known is None and recent > 0 and values[-1] < recent / 2:
        notes.append(
            f"{month_name(points[-1][0])} is less than half of the months before it. If it is not finished, "
            "give the date the data runs to and ask again."
        )
    held = max(4, min(12, n - 12))
    # Three tries or more at every step, or its range would rest on one lucky month.
    ahead = min(periods, held - 2)
    if ahead < periods:
        notes.append(f"{n} months of history can only test {ahead} months ahead, so {ahead} are given.")
    tested: dict[str, list[list[float]]] = {}
    table = []
    actual = sum(abs(values[at + i]) for at in range(n - held, n) for i in range(min(ahead, n - at)))
    for key, method in METHODS.items():
        long_enough = key != "seasonal" or n >= 24
        if figure.every == "week" and key in {"seasonal", "same_month_last_year"}:
            continue  # both look back 12 steps, which is a year only in months
        misses = _held_back(values, method, n - held, ahead) if long_enough else None
        row: dict[str, Any] = {"id": key, "name": NAMES[key], "error": None, "error_pct": None}
        if misses is None:
            row["why_not"] = "Not enough history, or a month at or below zero."
        else:
            flat = [abs(m) for s in misses for m in s]
            tested[key] = misses
            row["error"] = round(sum(flat) / len(flat), 2)
            row["error_pct"] = round(100 * sum(flat) / actual, 1) if actual else None
        table.append(row)
    out["methods"] = table
    out["test"] = {"held_back_months": held, "months_ahead": ahead}

    def miss(key: str) -> float:
        flat = [abs(m) for s in tested[key] for m in s]
        return sum(flat) / len(flat)

    best = min(tested, key=miss)
    if best == BASE or miss(best) > miss(BASE) * (1 - BETTER_BY):
        return no(
            "nothing_beats_last_month",
            f"No forecast: on the last {held} months, no method was clearly better than 'same as last month'. "
            "A forecast would look more exact than it is.",
        )
    made = METHODS[best](values, ahead)
    if made is None:  # pragma: no cover - it was just tested on less history
        return no("too_short", "No forecast: there is not enough history.")
    floor = 0.0 if min(values) >= 0 else -math.inf
    months, width = [], 0.0
    for i, value in enumerate(made):
        width = max(width, _width(tested[best][i]))
        months.append(
            {
                "month": step(points[-1][0], i + 1),
                "estimate": round(max(floor, value), 2),
                "low": round(max(floor, value - width), 2),
                "high": round(max(floor, value + width), 2),
            }
        )
        if figure.unit:  # there is no half a thing: the range is whole numbers, and no narrower
            months[-1]["low"], months[-1]["high"] = math.floor(months[-1]["low"]), math.ceil(months[-1]["high"])
    won = next(r for r in table if r["id"] == best)
    scale = Scale.of([v for _, v in points], figure.main()[1])
    about = f" ({won['error_pct']}% of the actual figures)" if won["error_pct"] is not None else ""
    size = f"{won['error']:.1f}" if figure.unit else scale.text(Decimal(str(won["error"])))
    dated = f" Data as of {day_name(known)}." if known else ""
    return {
        **out,
        "ok": True,
        "method": {"id": best, "name": NAMES[best]},
        "past_error": {"average_miss": won["error"], "pct": won["error_pct"]},
        "history": [{"month": m, "value": float(v)} for m, v in points],
        "months": months,
        "message": (
            f"This is an estimate, not a promise. '{NAMES[best]}' was the closest of {len(tested)} methods on the last "
            f"{held} months, and still missed by {size} on average{about}. The range is as wide as its past misses. "
            f"A new event, such as a lost customer, is not in it.{dated}"
        ),
    }
