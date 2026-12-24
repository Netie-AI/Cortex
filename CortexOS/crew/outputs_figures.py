"""Read DMS tiles into figures the outputs can use: numbers, months, money, names.

DMS sends some values as text. A value that is not clearly a number stays text, and a figure
that cannot be read is left out with its reason. Nothing here turns a gap into 0.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MONTHS = (
    "January February March April May June July August September October November December"
).split()
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14}|[1-9]\d{0,2}(?:,\d{3}){1,4})(?:\.\d{1,10})?")
_MONTH = re.compile(r"(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?:[T ]00:00(?::00(?:\.0+)?)?(?:Z|\+00:00)?)?")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069]+")
_CURRENCY = re.compile(r"[A-Z]{3}")
_SIGNS = {"MYR": "RM", "SGD": "S$", "USD": "US$"}
_CODES = {"RM": "MYR", "S$": "SGD", "US$": "USD"}
_COLUMN_CODES = {"rm": "MYR", "myr": "MYR", "sgd": "SGD", "usd": "USD", "eur": "EUR", "gbp": "GBP", "cny": "CNY"}
_COUNTS = {"count", "number", "num", "qty", "quantity", "invoices", "orders", "deals", "days", "units", "n", "no"}
_MONEY = {"amount", "sales", "revenue", "value", "overdue", "owed", "outstanding", "profit", "balance", "total"}
_AMOUNT = {"amount", "sales", "revenue", "value", "profit", "balance"}
_COUNTING = {"count", "number", "num", "qty", "quantity", "no"}
_LABELS = {"id", "code", "sku", "phone", "mobile", "tel", "fax", "postcode", "zip", "ref", "reference"}


class OutputError(ValueError):
    """One plain sentence for the person, with the reasons when there are several."""

    def __init__(self, text: str, *, status: int = 422, reasons: Iterable[str] = ()) -> None:
        super().__init__(text)
        self.status = status
        self.reasons = list(reasons)


def words(name: str) -> set[str]:
    return set(re.findall(r"[a-z]+", str(name).lower()))


def is_label(name: str) -> bool:
    """A column of codes. Its digits are a name: ``invoice_no`` is one, ``no_of_invoices`` is not."""
    return bool(words(name) & _LABELS) or bool(re.search(r"[ _.-]no\.?$", str(name).strip().lower()))


def clean(value: Any, limit: int = 200) -> str:
    """One line of text with no control characters, cut at ``limit``."""
    text = " ".join(_CONTROL.sub(" ", "" if value is None else str(value)).split())
    text = re.sub("[\ud800-\udfff]", "", text)  # half of an emoji: it can be kept and never be written out again
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def number(value: Any) -> Decimal | None:
    """The number ``value`` clearly is, or None. ``00123`` and ``12-3`` are not numbers."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int | float):
        return Decimal(str(value)) if math.isfinite(value) else None
    text = str(value).strip()
    return Decimal(text.replace(",", "")) if _NUMBER.fullmatch(text) else None


def month(value: Any) -> str | None:
    """``YYYY-MM`` for a month, or for a date on its first or any other day."""
    if isinstance(value, datetime | date):
        return f"{value.year:04d}-{value.month:02d}"
    found = _MONTH.fullmatch(str(value or "").strip())
    if not found or not 1 <= int(found[2]) <= 12 or not 1900 <= int(found[1]) <= 2200:
        return None
    return f"{found[1]}-{int(found[2]):02d}"


def week(value: Any) -> str | None:
    """``YYYY-MM-DD`` of the Monday a week starts on. Another day of the week is not one."""
    at = value.date() if isinstance(value, datetime) else value if isinstance(value, date) else None
    if at is None:
        found = _MONTH.fullmatch(str(value or "").strip())
        at = day(value) if found and found[3] else None
    return at.isoformat() if at and at.weekday() == 0 else None


def step(when: str, by: int) -> str:
    """The month, or the week when ``when`` is a Monday, ``by`` steps on."""
    if len(when) == 10:
        return (date.fromisoformat(when) + timedelta(days=7 * by)).isoformat()
    at = int(when[:4]) * 12 + int(when[5:]) - 1 + by
    return f"{at // 12:04d}-{at % 12 + 1:02d}"


def month_name(when: str) -> str:
    """``November 2026``, or ``the week of 7 December 2026``."""
    if len(when) == 10:
        return f"the week of {day_name(date.fromisoformat(when))}"
    return f"{MONTHS[int(when[5:]) - 1]} {when[:4]}"


def day(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def day_name(value: date, *, short: bool = False) -> str:
    name = MONTHS[value.month - 1]
    return f"{value.day} {name[:3] if short else name} {value.year}"


def currency_code(value: Any) -> str:
    text = str(value or "").strip().upper()
    text = _CODES.get(text, text)
    return text if _CURRENCY.fullmatch(text) else ""


@dataclass(frozen=True)
class Scale:
    """How one figure's money is written, so a title and its chart round the same way."""

    currency: str = ""
    divide: int = 1
    places: int = 0

    @classmethod
    def of(cls, values: Iterable[Decimal], currency: str) -> Scale:
        found = [abs(v) for v in values]
        top = max(found, default=Decimal(0))
        if top >= 10_000_000:
            return cls(currency, 1_000_000, 2)
        whole = top >= 1000 or all(v == v.to_integral_value() for v in found)
        return cls(currency, 1, 0 if whole else 2)

    @property
    def unit(self) -> str:
        sign = _SIGNS.get(self.currency, self.currency)
        return " ".join(p for p in (sign, "million" if self.divide > 1 else "") if p)

    def _cut(self, value: Decimal) -> Decimal:
        """A half goes up, as people and Excel round: 8,950.50 is 8,951. Python alone would say 8,950."""
        return (value / self.divide).quantize(Decimal(1).scaleb(-self.places), ROUND_HALF_UP)

    def plot(self, value: Decimal) -> float:
        return float(self._cut(value))

    def text(self, value: Decimal) -> str:
        shown = self._cut(value)
        sign = _SIGNS.get(self.currency, self.currency)
        body = f"{abs(shown):,.{self.places}f}" + (" million" if self.divide > 1 else "")
        return ("-" if shown < 0 else "") + (f"{sign} " if sign else "") + body

    def tile(self, value: Decimal) -> dict[str, str]:
        """The same words as ``text``, with the long unit apart so a KPI tile can shrink it."""
        shown = self.text(value)
        return {"value": shown.removesuffix(" million"), "unit": "million"} if self.divide > 1 else {"value": shown}


@dataclass
class Figure:
    """One DMS tile."""

    id: str
    title: str
    kind: str
    status: str
    question: str = ""
    needs: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    currency: str = ""
    as_of: date | None = None
    mixed: bool = False
    #: "count" when the first figure counts things, whatever its column is called.
    unit: str = ""
    #: "week" or "month": the step of a series.
    every: str = "month"

    @property
    def ok(self) -> bool:
        return self.status == "ok" and bool(self.rows)

    def figures(self) -> list[str]:
        """Columns that hold a number in every row that has a value."""
        out = []
        for name in self.columns:
            seen = [r.get(name) for r in self.rows if r.get(name) not in (None, "")]
            if seen and not is_label(name) and all(number(v) is not None for v in seen):
                out.append(name)
        return out

    def money(self) -> str | None:
        """The column that holds the amount."""
        figures = self.figures()
        if self.unit == "count":
            return next((c for c in figures if self._names_money(c)), None)
        plain = [c for c in figures if not words(c) & _COUNTS]
        named = [c for c in plain if words(c) & _MONEY]
        # "value_of_deals" is money although it names deals; "number_of_deals" is not.
        loose = [c for c in figures if words(c) & _AMOUNT and not words(c) & _COUNTING]
        return next(iter(named or plain or loose), None)

    @staticmethod
    def _names_money(column: str) -> bool:
        return bool(words(column) & (_AMOUNT | _COLUMN_CODES.keys())) and not words(column) & _COUNTING

    def main(self) -> tuple[str | None, str]:
        """(the column this figure is about, its currency). A count has no currency."""
        if self.unit != "count":
            return self.money(), self.currency
        return next((c for c in self.figures() if not self._names_money(c)), None), ""

    def scale(self) -> Scale:
        """How this figure's own amounts are written."""
        column = self.money()
        found = [number(r.get(column)) for r in self.rows] if column else []
        return Scale.of([v for v in found if v is not None], self.currency)

    def names(self) -> list[str]:
        figures = set(self.figures())
        return [c for c in self.columns if c not in figures and "currency" not in words(c)]

    def column(self, *any_of: str, among: Iterable[str] | None = None) -> str | None:
        wanted = set(any_of)
        return next((c for c in (self.columns if among is None else among) if words(c) & wanted), None)


def _currency(tile: Mapping[str, Any], columns: list[str], rows: list[dict[str, Any]], fallback: Any) -> tuple[str, bool]:
    """(currency, whether the rows mix currencies). Empty when the data does not say."""
    for name in columns:
        if "currency" in words(name):
            seen = {str(r.get(name) or "").strip().upper() for r in rows}
            if len(seen) > 1:
                return "", True
            return currency_code(next(iter(seen), "")), False
    said = currency_code(tile.get("currency"))
    if said:
        return said, False
    found = {_COLUMN_CODES[w] for c in columns for w in words(c) if w in _COLUMN_CODES}
    if len(found) > 1:
        return "", True
    return (next(iter(found)) if found else currency_code(fallback)), False


def read(view: Mapping[str, Any]) -> dict[str, Figure]:
    """Every tile of a DMS business view, by id, in the order DMS sent them."""
    out: dict[str, Figure] = {}
    tiles = view.get("tiles")
    for tile in tiles if isinstance(tiles, list) else []:
        if not isinstance(tile, Mapping) or not str(tile.get("id") or "").strip():
            continue
        raw = tile.get("rows")
        rows = [dict(r) for r in raw if isinstance(r, Mapping)] if isinstance(raw, list) else []
        named = [str(c.get("name") if isinstance(c, Mapping) else c) for c in tile.get("columns") or []]
        columns = named or list(dict.fromkeys(str(k) for r in rows for k in r))
        code, mixed = _currency(tile, columns, rows, view.get("currency"))
        count = tile.get("row_count")
        found = out[str(tile["id"])] = Figure(
            id=str(tile["id"]),
            title=clean(tile.get("title") or tile["id"], 80),
            kind=str(tile.get("kind") or "table"),
            status=str(tile.get("status") or "missing"),
            question=clean(tile.get("question"), 500),
            needs=clean(tile.get("needs"), 200),
            columns=columns,
            rows=rows,
            row_count=count if isinstance(count, int) else len(rows),
            currency=code,
            as_of=day(tile.get("as_of")) or day(view.get("as_of")),
            mixed=mixed,
            unit="count" if tile.get("unit") == "count" else "",
            every="week" if tile.get("every") == "week" else "month",
        )
        if found.unit and found.money() is None:
            found.currency, found.mixed = "", False
    return out


def why_missing(figure: Figure) -> str:
    """Why a figure is not shown, in words for the owner."""
    if figure.status == "empty" or (figure.status == "ok" and not figure.rows):
        return "The data has no rows for this now."
    if figure.status == "unfitted":
        return "Not set up yet on the business page."
    if figure.status in {"refit", "misfit"}:
        return "The answer no longer fits the data. Set it up again on the business page."
    if figure.status == "model_unavailable":
        return "The model did not answer when this was set up. Try again."
    return f"Connect {figure.needs}." if figure.needs else "The data does not hold this."


def series(figure: Figure) -> tuple[list[tuple[str, Decimal]], str]:
    """Months (or weeks) and amounts in time order. One with no amount is left out, never 0."""
    if figure.mixed:
        raise OutputError(f"'{figure.title}' mixes currencies, so its {figure.every}s cannot be compared.")
    column, _ = figure.main()
    period = week if figure.every == "week" else month
    what = "count" if figure.unit else "amount"
    when = next((c for c in figure.columns if c != column and all(period(r.get(c)) for r in figure.rows)), None)
    if not figure.rows or column is None or when is None:
        raise OutputError(f"'{figure.title}' does not hold one {what} for each {figure.every}.")
    found: dict[str, Decimal] = {}
    for row in figure.rows:
        at, value = period(row.get(when)), number(row.get(column))
        if at is None or value is None:
            continue
        if at in found:
            raise OutputError(f"'{figure.title}' has more than one {what} for {month_name(at)}.")
        found[at] = value
    return sorted(found.items()), column


def unfinished(last: str, as_of: date | None, today: date) -> bool:
    """Whether ``last`` is a month or week the data does not cover to its end."""
    seen = min(as_of, today) if as_of else today
    if len(last) == 10:
        end = date.fromisoformat(last) + timedelta(days=6)
        return end > seen or (end == seen and as_of is None)
    upto = f"{seen.year:04d}-{seen.month:02d}"
    if last != upto:
        return last > upto
    # The month closes with its last day, and only a stated data date can show that day is in.
    following = date(seen.year + seen.month // 12, seen.month % 12 + 1, 1)
    return as_of is None or (following - seen).days != 1
