"""Clean one messy table by fixed rules. No model, and every rule used is listed.

A grid goes in as rows of cells (text, or the real numbers and dates of a
workbook). A table comes out as text cells: dates ``2026-03-05``, amounts
``1234.50``, blank where nothing could be read. ``rows_in`` counts every row
except the header, and always equals rows kept plus rows skipped.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

HEADER_SCAN = 30
MOSTLY = 0.8  # a column is a date or number column when this share of its cells is
MAX_COLUMNS = 500
SHOWN = 5  # examples in one message
SKIPPED_SHOWN = 50

_SPACES = re.compile(r"[\s\u00a0\u2000-\u200b\u202f\u3000\ufeff]+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_XL_ERRORS = {"#N/A", "#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"}
_NOTHING = {"", "-", "--", "n/a", "na", "nil", "null", "none", "nan", "tiada"}
_FORMULA = re.compile(r"[=@]|[+-]\s*[A-Za-z].*[(|!]")
_TOTAL = re.compile(
    r"(?:(?:grand|sub|net|overall|page|running)[\s-]*)?totals?\b|jumlah\b|(?:\u5408\u8ba1|\u603b\u8ba1|\u5c0f\u8ba1)", re.I
)
_PURE_TOTAL = re.compile(
    rf"(?:{_TOTAL.pattern})(?:\s+(?:amount|sales|besar|keseluruhan))?(?:\s*\(?(?:rm|myr)\)?)?\s*:?", re.I
)
_NOTE = re.compile(r"(?:\*|note\b|nota\b|remarks?\b|printed\b|generated\b|prepared\b|source\b|end of\b|page \d)", re.I)
_ID_WORDS = {"id", "code", "no", "num", "number", "ref", "sku", "kod", "barcode"}
_TEXT_WORDS = {"phone", "tel", "mobile", "fax", "hp", "postcode", "zip", "ic", "account", "acct", "reg", "ssm"}
_PARTY = {"customer", "client", "supplier", "vendor", "company", "buyer", "pelanggan", "pembekal"}


@dataclass
class Table:
    name: str
    columns: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)  # text, id, number, date
    rows: list[list[str]] = field(default_factory=list)
    rows_in: int = 0
    skipped: list[dict[str, Any]] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    derived: bool = False  # found in text; the same table from many files is joined
    at: list[int] = field(default_factory=list)  # the row of the sheet that each of ``rows`` stood on
    totals: list[tuple[int, list[str]]] = field(default_factory=list)  # the total rows as read, to add up again when the rows change

    @property
    def skip_counts(self) -> dict[str, int]:
        return dict(Counter(s["reason"] for s in self.skipped))


# -- one cell ---------------------------------------------------------------


def plain(cell: Any) -> str:
    """A cell as text, with the spaces and control characters tidied."""
    if cell is None:
        return ""
    if isinstance(cell, bool):
        return "true" if cell else "false"
    if isinstance(cell, datetime):
        return cell.date().isoformat() if cell.time() == time() else cell.isoformat(" ", "seconds")
    if isinstance(cell, date | time):
        return cell.isoformat()
    if isinstance(cell, float):
        if cell != cell or cell in (float("inf"), float("-inf")):
            return ""
        return _dec(Decimal(format(cell, ".15g")))
    if isinstance(cell, Decimal):
        return _dec(cell) if cell.is_finite() else ""
    return _SPACES.sub(" ", _CONTROL.sub("", str(cell))).strip()


def _dec(value: Decimal) -> str:
    text = format(value, "f")
    return "0" if value == 0 and "." not in text else text


def _currency(*names: str) -> str:
    return "|".join(re.escape(n) for n in names)


_CUR = _currency(
    "RM", "MYR", "US$", "USD", "S$", "SGD", "EUR", "GBP", "CNY", "RMB", "IDR", "THB", "AUD", "HKD", "$",
    "\u20ac", "\u00a3", "\u00a5",
)
CURRENCY = {"RM": "MYR", "US$": "USD", "S$": "SGD", "RMB": "CNY", "\u20ac": "EUR", "\u00a3": "GBP"}
_MONEY = re.compile(
    rf"(?P<p1>\()?(?P<s1>[+-])?(?P<c1>{_CUR})?(?P<p2>\()?(?P<s2>[+-])?"
    rf"(?P<num>[\d.,'_]*\d)(?P<s3>-)?(?P<pct>%)?(?P<c2>{_CUR})?(?P<close>\))?",
    re.I,
)


@dataclass(frozen=True)
class Money:
    """``style``: plain, us (1,234.50), eu (1.234,56), dot3 (1.234), comma3 (1,234)."""

    digits: str
    style: str
    negative: bool
    currency: str
    percent: bool

    def value(self, european: bool) -> Decimal:
        raw = self.digits
        eu = self.style == "eu" or (self.style in {"dot3", "comma3"} and european)
        raw = raw.replace(".", "").replace(",", ".") if eu else raw.replace(",", "")
        found = Decimal(raw)
        return -found if self.negative else found


def _style(num: str) -> str | None:
    def is_(pattern: str) -> bool:
        return re.fullmatch(pattern, num) is not None

    if is_(r"\d+"):
        return "plain"
    if is_(r"[1-9]\d{0,2}\.\d{3}"):
        return "dot3"
    if is_(r"[1-9]\d{0,2},\d{3}"):
        return "comma3"
    if is_(r"\d*\.\d+") or is_(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?") or is_(r"\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?"):
        return "us"
    if is_(r"\d{1,3}(?:\.\d{3})+,\d+") or is_(r"\d{1,3}(?:\.\d{3}){2,}") or is_(r"\d+,\d{1,2}"):
        return "eu"
    return None


@lru_cache(maxsize=50_000)
def money(text: str) -> Money | None:
    """RM 1,234.50, (120.00), 1.234,56, 85.00-, 12%. None when it is not one amount."""
    if len(text) > 40:
        return None
    raw = text.replace("\u2212", "-").replace("\u2019", "'")
    raw = re.sub(r"(?<=\d)[ '](?=\d{3}(?!\d))", "_", raw)  # 1 234 567 and 1'234'567
    if re.search(r"\d [\d.,]|[.,] \d", raw):
        return None
    m = _MONEY.fullmatch(raw.replace(" ", ""))
    if m is None:
        return None
    opened = bool(m["p1"]) + bool(m["p2"])
    signs = [s for s in (m["s1"], m["s2"], m["s3"]) if s]
    if opened != bool(m["close"]) or len(signs) + opened > 1 or (m["c1"] and m["c2"]):
        return None
    num = m["num"]
    if "_" in num:
        if not re.fullmatch(r"\d{1,3}(?:_\d{3})+(?:[.,]\d+)?", num):
            return None
        num = num.replace("_", "").replace(",", ".")
        style: str | None = "us" if "." in num else "plain"
    else:
        style = _style(num)
    if style is None:
        return None
    cur = (m["c1"] or m["c2"] or "").upper()
    return Money(num, style, opened == 1 or "-" in signs, CURRENCY.get(cur, cur), bool(m["pct"]))


_MONTHS = {
    name: n
    for n, names in enumerate(
        (
            "jan january januari", "feb february februari", "mar march mac", "apr april", "may mei", "jun june",
            "jul july julai", "aug august ogos", "sep sept september", "oct october okt oktober",
            "nov november", "dec december dis disember",
        ),
        start=1,
    )
    for name in names.split()
}
_TIME = r"(?:[T ,]\s*(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:\.\d+)?)?\s*(?P<ap>[AaPp][Mm])?\s*(?P<tz>Z|[+-]\d{2}:?\d{2})?)?"
_YMD = re.compile(rf"(?P<y>\d{{4}})[-/.](?P<m>\d{{1,2}})[-/.](?P<d>\d{{1,2}}){_TIME}")
_DMY = re.compile(rf"(?P<a>\d{{1,2}})(?P<sep>[-/.])(?P<b>\d{{1,2}})(?P=sep)(?P<y>\d{{4}}|\d{{2}}){_TIME}")
_NAMED = re.compile(rf"(?:[A-Za-z]{{3,9}},? )?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[- /]?(?P<mon>[A-Za-z]{{3,9}})\.?[-, /]*(?P<y>\d{{4}}|\d{{2}}){_TIME}")
_NAMED_US = re.compile(rf"(?P<mon>[A-Za-z]{{3,9}})\.? (?P<d>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<y>\d{{4}}){_TIME}")


@dataclass(frozen=True)
class Day:
    """A written date. ``a`` and ``b`` are set when only the order is unknown."""

    year: int
    month: int = 0
    day: int = 0
    a: int = 0
    b: int = 0
    clock: time | None = None

    def value(self, day_first: bool) -> datetime | None:
        month, day = self.month, self.day
        if self.a:
            day, month = (self.a, self.b) if day_first else (self.b, self.a)
        try:
            return datetime.combine(date(self.year, month, day), self.clock or time())
        except ValueError:
            return None


@lru_cache(maxsize=50_000)
def day(text: str) -> Day | None:
    """Anything written like a date, also an impossible one such as 31/02/2026."""
    if len(text) > 45:
        return None
    m = _YMD.fullmatch(text) or _DMY.fullmatch(text) or _NAMED.fullmatch(text) or _NAMED_US.fullmatch(text)
    if m is None:
        return None
    got = m.groupdict()
    year = int(got["y"])
    if len(got["y"]) == 2:
        year += 2000 if year < 70 else 1900
    clock = None
    if got["h"]:
        hour = int(got["h"])
        if got["ap"]:
            hour = hour % 12 + (12 if got["ap"].lower() == "pm" else 0)
        try:
            clock = time(hour, int(got["mi"]), int(got["s"] or 0))
        except ValueError:
            return None
    if "a" in got:
        return Day(year, a=int(got["a"]), b=int(got["b"]), clock=clock)
    if "mon" in got:
        month = _MONTHS.get(got["mon"].lower())
        return Day(year, month, int(got["d"]), clock=clock) if month else None
    return Day(year, int(got["m"]), int(got["d"]), clock=clock)


# -- rows -------------------------------------------------------------------


def slug(text: str, fallback: str) -> str:
    out = re.sub(r"[^\w]+", "_", unicodedata.normalize("NFKC", text)).strip("_").lower()[:60]
    if not out:
        return fallback
    return f"n_{out}" if out[0].isdigit() else out


def _words(label: str) -> set[str]:
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)
    words = [w for w in re.split(r"[\W_]+", spaced.lower()) if w]
    if len(words) > 1 and words[0] in {"no", "number", "num"} and words[1] in {"of", "units", "items"}:
        return set(words) - {words[0]}
    return set(words) | ({"no"} if "#" in label else set())


def is_id(label: str) -> bool:
    return bool(_words(label) & _ID_WORDS)


def is_party(label: str) -> bool:
    words = _words(label)
    return bool(words & _PARTY) and not words & (_ID_WORDS | _TEXT_WORDS)


def _value_like(text: str) -> bool:
    return day(text) is not None or money(text) is not None


def _year(text: str) -> bool:
    return re.fullmatch(r"(?:19|20)\d\d", text) is not None


def _header_like(row: list[str], below: list[str], width: int) -> bool:
    cells = [(i, c) for i, c in enumerate(row) if c]
    if len(cells) < min(2, width) or len(cells) < 0.6 * width:
        return False
    if len({c.lower() for _, c in cells}) < 0.9 * len(cells):
        return False
    labels = 0
    for i, cell in cells:
        if len(cell) > 80:
            return False
        if not _value_like(cell):
            labels += 1
        elif not (_year(cell) or day(cell)) or (i < len(below) and (_year(below[i]) or day(below[i]))):
            return False  # a value, not a label. A year or month over amounts is a label.
    return labels > 0


def find_header(rows: list[list[str]]) -> int | None:
    """Row number of the header under any title rows, or None when there is none."""
    filled = [sum(1 for c in r if c) for r in rows if any(r)]
    if not filled:
        return None
    width = sorted(filled[:200])[len(filled[:200]) // 2]
    for i, row in enumerate(rows[:HEADER_SCAN]):
        if any(row):
            below = next((r for r in rows[i + 1 :] if any(r)), [])
            if _header_like(row, below, width):
                return i
    return None


def split_blocks(rows: list[list[str]]) -> list[tuple[int, int]]:
    """Where one sheet holds two tables, one under the other with a blank row between."""
    starts = [0]
    for i in range(1, len(rows) - 1):
        if any(rows[i - 1]) or not any(rows[i]) or not any(rows[i + 1]):
            continue
        block = rows[i : i + 50]
        end = next((k for k, r in enumerate(block) if not any(r)), len(block))
        width = max(max((n for n, c in enumerate(r, 1) if c), default=0) for r in block[:end])
        head = rows[i][:width]
        if (
            width >= 2
            and all(head)
            and not any(re.search(r"\d", c) for c in head)
            and any(_value_like(c) for c in rows[i + 1])
            and any(sum(map(bool, r)) > 1 for r in rows[starts[-1] : i])  # not just title rows
            and find_header(rows[starts[-1] : i]) is not None
            and [c.lower() for c in head] not in [[c.lower() for c in r[:width]] for r in rows[starts[-1] : i]]
        ):
            starts.append(i)
    return list(zip(starts, [*starts[1:], len(rows)], strict=True))


def _is_total(row: list[str], width: int) -> bool:
    cells = [c for c in row if c]
    label = next((c for c in cells[:2] if not _value_like(c)), "")
    if not label or not _TOTAL.match(label):
        return False
    others = [c for c in cells if c is not label]
    if not others:
        return _PURE_TOTAL.fullmatch(label) is not None
    if not all(_value_like(c) or c.upper() in {"RM", "MYR"} for c in others):
        return False
    # "Total Hardware Sdn Bhd" in a full row is a customer, not a total.
    if _PURE_TOTAL.fullmatch(label):
        return label is cells[0] or len(cells) < width
    return len(cells) <= 0.6 * width


# -- columns ----------------------------------------------------------------


def _some(items: list[str]) -> str:
    seen = list(dict.fromkeys(items))
    more = f" and {len(seen) - SHOWN} more" if len(seen) > SHOWN else ""
    return ", ".join(repr(s[:40]) for s in seen[:SHOWN]) + more


def _share(cells: list[str], test: Callable[[str], Any]) -> float:
    # A dash or n/a says nothing about what the column holds.
    filled = [c for c in cells if c.lower() not in _NOTHING]
    return sum(1 for c in filled if test(c) is not None) / len(filled) if filled else 0.0


def _day_order(cells: list[str]) -> tuple[bool, bool]:
    """(some value proves day first, some value proves month first)"""
    found = [d for c in cells if (d := day(c)) is not None and d.a]
    return any(d.a > 12 >= d.b for d in found), any(d.b > 12 >= d.a for d in found)


def _serial(text: str) -> datetime | None:
    if not re.fullmatch(r"\d{5}(?:\.\d+)?", text) or not 30000 <= float(text) <= 60000:
        return None
    return datetime(1899, 12, 30) + timedelta(days=float(text))


def _clean_dates(t: Table, i: int, cells: list[str], day_first: bool) -> Callable[[str], str]:
    label = t.labels[i]

    def read(text: str) -> datetime | None:
        found = day(text)
        if found is None:
            return _serial(text)
        order = day_first
        if found.a > 12 >= found.b:
            order = True
        elif found.b > 12 >= found.a:
            order = False
        return found.value(order)

    clock = any((v := read(c)) is not None and v.time() != time() for c in cells)

    def write(text: str) -> str:
        found = read(text)
        if found is None:
            return ""
        return found.isoformat(" ", "seconds") if clock else found.date().isoformat()

    bad = [c for c in cells if c.lower() not in _NOTHING and read(c) is None]
    if bad:
        t.problems.append(f"{t.name}, {label}: {len(bad)} values are not real dates and are left blank: {_some(bad)}.")
    if any(re.search(r"\d(?:Z|[+-]\d{2}:?\d{2})$", c) for c in cells if ":" in c):
        t.rules.append(f"{label}: the time is kept as written, the time zone mark is dropped")
    t.rules.append(f"{label}: dates written as year-month-day")
    return write


def _order_for(t: Table, i: int, cells: list[str], table_proof: tuple[bool, bool], answer: bool | None) -> bool:
    """Day first or month first for one column. Asks when nothing proves it."""
    label, name = t.labels[i], t.columns[i]
    day_proof, month_proof = _day_order(cells)
    open_dates = [c for c in cells if (d := day(c)) is not None and d.a and d.a <= 12 and d.b <= 12 and d.a != d.b]
    if not open_dates:
        return True
    if answer is not None:
        t.rules.append(f"{label}: {'day' if answer else 'month'} first, as you answered")
        return answer
    if day_proof != month_proof:
        t.rules.append(f"{label}: {'day' if day_proof else 'month'} first, because other dates in the column show it")
        return day_proof
    if not day_proof and table_proof[0] != table_proof[1]:
        t.rules.append(f"{label}: {'day' if table_proof[0] else 'month'} first, like the other dates in this table")
        return table_proof[0]
    why = "the column mixes both orders" if day_proof else "every day and month is 12 or less"
    t.questions.append(
        {
            "table": t.name,
            "column": name,
            "ask": f"In {t.name}, {label}: is {open_dates[0]} day first or month first? "
            f"{len(open_dates)} dates can be read both ways, because {why}. Day first is used until you answer.",
            "options": ["day first", "month first"],
        }
    )
    t.rules.append(f"{label}: day first is assumed, not proven")
    return True


def _clean_numbers(t: Table, i: int, cells: list[str]) -> tuple[Callable[[str], str], bool]:
    label = t.labels[i]
    found = [m for c in cells if (m := money(c)) is not None]
    styles = {m.style for m in found}
    european = "eu" in styles and "us" not in styles
    clash = "eu" in styles and "us" in styles

    def write(text: str) -> str:
        m = money(text)
        if m is None or (clash and m.style in {"dot3", "comma3"}):
            return ""
        try:
            return _dec(m.value(european))
        except InvalidOperation:
            return ""

    bad = [c for c in cells if c.lower() not in _NOTHING and not write(c)]
    if bad:
        t.problems.append(
            f"{t.name}, {label}: {len(bad)} values could not be read as a number and are left blank, not 0: {_some(bad)}."
        )
    if european:
        t.rules.append(f"{label}: 1.234,56 read as 1234.56")
    if clash:
        t.problems.append(f"{t.name}, {label}: both 1,234.56 and 1.234,56 are used. Each was read by its own marks.")
    if "dot3" in styles and not styles & {"us", "eu", "comma3"}:
        example = next(m.digits for m in found if m.style == "dot3")
        t.problems.append(f"{t.name}, {label}: {example} was read as a decimal, not as thousands. Check this.")
    if any(m.negative for m in found) and any("(" in c for c in cells):
        t.rules.append(f"{label}: (120.00) read as -120.00")
    if any(m.percent for m in found):
        t.rules.append(f"{label}: 12% kept as 12")
        if not all(m.percent for m in found):
            t.problems.append(f"{t.name}, {label}: some values have a % sign and some do not.")
    money_marks = {m.currency for m in found if m.currency}
    if len(money_marks) == 1:
        t.rules.append(f"{label}: amounts in {next(iter(money_marks))}, the money sign is taken off")
    elif not european and any("," in m.digits for m in found):
        t.rules.append(f"{label}: thousands marks taken off")
    return write, len(money_marks) > 1


def _drop_repeats(t: Table, body: list[tuple[int, list[str]]], keep_repeats: bool = False) -> list[tuple[int, list[str]]]:
    first: dict[tuple[str, ...], int] = {}
    again: list[tuple[int, list[str]]] = []
    unique: list[tuple[int, list[str]]] = []
    for n, row in body:
        if tuple(row) in first:
            again.append((n, row))
        else:
            first[tuple(row)] = n
            unique.append((n, row))
    key = None
    for i, label in enumerate(t.labels):
        values = [r[i].lower() for _, r in unique if r[i]]
        if is_id(label) and values and len(values) >= 0.9 * len(unique) and len(set(values)) >= 0.9 * len(values):
            key = i
            counts = Counter(values)
            twice = [r[i] for _, r in unique if counts[r[i].lower()] > 1]
            if twice:
                t.problems.append(
                    f"{t.name}: {label} {_some(twice)} is on more than one row with different details. All rows are kept."
                )
            break
    if not again:
        return body
    if key is None or keep_repeats:
        rows = ", ".join(str(n) for n, _ in again[:SHOWN])
        t.problems.append(
            f"{t.name}: {len(again)} rows repeat another row exactly (row {rows}). They are kept"
            + (". Check them." if key is not None else ", because the table has no number that makes each row its own. Check them.")
        )
        return body
    for n, row in again:
        t.skipped.append({"row": n, "reason": "repeated row", "text": _sample(row), "same_as": first[tuple(row)]})
    t.rules.append(f"rows that repeat another row exactly are left out ({t.labels[key]} shows they are the same)")
    return unique


def with_repeats(t: Table) -> Table:
    """The table with the rows that repeat another one put back where they stood. ``clean`` leaves them out, which is right for a list
    that was joined twice. On an invoice, an order or a delivery two rows that look the same are two lines, so Match bills counts them."""
    row_of = dict(zip(t.at, t.rows, strict=False))
    back = [(s["row"], list(row_of[s["same_as"]])) for s in t.skipped if s["reason"] == "repeated row" and s.get("same_as") in row_of]
    if not back:
        return t
    body = sorted([*zip(t.at, t.rows, strict=True), *back], key=lambda x: x[0])
    mine = {n for n, _ in back}
    out = replace(t, rows=[r for _, r in body], at=[n for n, _ in body], skipped=[s for s in t.skipped if s["row"] not in mine])
    out.problems = [p for p in t.problems if not p.endswith("repeated rows were left out.")]
    out.rules = [r for r in t.rules if not r.startswith("rows that repeat another row exactly are left out")]
    _check_totals(out, [(n, r) for n, r in t.totals], body, 0)
    out.problems = list(dict.fromkeys(out.problems))
    return out


def _sample(row: list[str]) -> str:
    return " | ".join(c for c in row if c)[:160]


def _check_totals(t: Table, totals: list[tuple[int, list[str]]], body: list[tuple[int, list[str]]], cut: int) -> None:
    for i, kind in enumerate(t.types):
        if kind != "number":
            continue
        since = 0
        for n, row in totals:
            said = row[i]
            if not said:
                continue
            whole = sum((Decimal(r[i]) for k, r in body if k < n and r[i]), Decimal(0))
            part = sum((Decimal(r[i]) for k, r in body if since < k < n and r[i]), Decimal(0))
            since = n
            if min(abs(Decimal(said) - whole), abs(Decimal(said) - part)) > Decimal("0.01"):
                why = f" {cut} repeated rows were left out." if cut else ""
                t.problems.append(
                    f"{t.name}: the total on row {n} says {t.labels[i]} is {said}, but the rows above it add up to {whole}.{why}"
                )


def clean(
    grid: list[list[Any]],
    name: str,
    *,
    has_header: bool = False,
    answers: dict[tuple[str, str], bool] | None = None,
    first_row: int = 1,
    keep_repeats: bool = False,
) -> Table:
    """``answers`` maps (table, column) to True for day first, False for month first."""
    t = Table(name=name)
    rows = [[plain(c) for c in row] for row in grid]
    errors = sum(1 for r in rows for c in r if c.upper() in _XL_ERRORS)
    if errors:
        rows = [["" if c.upper() in _XL_ERRORS else c for c in r] for r in rows]
        t.problems.append(f"{name}: {errors} cells hold a spreadsheet error such as #REF! and are left blank.")
    width = max((n for r in rows for n, c in enumerate(r, 1) if c), default=0)
    if not width:
        t.rows_in = len(rows)
        t.skipped = [{"row": first_row + i, "reason": "blank row", "text": ""} for i in range(len(rows))]
        return t
    if width > MAX_COLUMNS:
        raise ValueError(f"{name} has {width} columns. The limit is {MAX_COLUMNS}.")
    rows = [r[:width] + [""] * (width - len(r)) for r in rows]

    at = 0 if has_header else find_header(rows)
    if at is None:
        header, start = [""] * width, 0
        t.problems.append(f"{name}: no header row was found, so the columns are called col_1, col_2 and so on.")
    else:
        header, start = rows[at], at + 1
        if at:
            t.rules.append(f"the header is on row {first_row + at}, the {at} rows above it are titles")
    t.rows_in = len(rows) - (0 if at is None else 1)
    for i in range(at or 0):
        t.skipped.append({"row": first_row + i, "reason": "title row" if any(rows[i]) else "blank row", "text": _sample(rows[i])})

    used = [i for i in range(width) if header[i] or any(r[i] for r in rows[start:])]
    t.labels = [header[i] or f"col_{i + 1}" for i in used]
    for i, label in enumerate(t.labels):
        base = slug(label, f"col_{i + 1}")
        column, k = base, 2
        while column in t.columns:
            column, k = f"{base}_{k}", k + 1
        t.columns.append(column)
    nameless = [t.labels[k] for k, i in enumerate(used) if at is not None and not header[i]]
    if nameless:
        t.problems.append(f"{name}: a column with values has no name in the header, so it is called {_some(nameless)}.")

    typical = sorted(sum(1 for c in r if c) for r in rows[start:] if any(r)) or [0]
    usual = typical[len(typical) // 2]
    heads = [header[i].lower() for i in used]
    body: list[tuple[int, list[str]]] = []
    totals: list[tuple[int, list[str]]] = []
    lonely: list[int] = []
    for k in range(start, len(rows)):
        n, row = first_row + k, [rows[k][i] for i in used]
        reason = ""
        filled = [c for c in row if c]
        if not filled:
            reason = "blank row"
        elif at is not None and [c.lower() for c in row] == heads:
            reason = "header repeated"
        elif _is_total(row, usual):
            reason = "total row"
            totals.append((n, row))
        elif len(filled) == 1 and usual >= 3 and not _value_like(filled[0]):
            if _NOTE.match(filled[0]) or len(filled[0]) > 60:
                reason = "note"
            else:
                lonely.append(n)
        if reason:
            t.skipped.append({"row": n, "reason": reason, "text": _sample(row)})
        else:
            body.append((n, row))
    if lonely:
        t.problems.append(f"{name}: {len(lonely)} rows have only one value (row {', '.join(map(str, lonely[:SHOWN]))}). They are kept.")
    for reason, count in t.skip_counts.items():
        if reason not in {"title row"}:
            t.rules.append(f"{reason}: {count} left out")
    before = len(body)
    body = _drop_repeats(t, body, keep_repeats)

    _convert(t, body, totals, answers or {})
    _check_totals(t, totals, body, before - len(body))
    t.rows, t.at, t.totals = [row for _, row in body], [n for n, _ in body], totals
    if t.rows_in != len(t.rows) + len(t.skipped):  # the promise of this module
        raise AssertionError(f"{name}: rows do not add up")
    return t


def _convert(
    t: Table,
    body: list[tuple[int, list[str]]],
    totals: list[tuple[int, list[str]]],
    answers: dict[tuple[str, str], bool],
) -> None:
    columns = [[r[i] for _, r in body] for i in range(len(t.columns))]
    dates = set()
    for i, cells in enumerate(columns):
        named = bool(_words(t.labels[i]) & {"date", "tarikh", "on"}) and not is_id(t.labels[i])
        if _share(cells, day) >= MOSTLY or (named and _share(cells, lambda c: day(c) or _serial(c)) >= MOSTLY):
            dates.add(i)
    proofs = [_day_order(columns[i]) for i in dates]
    proof = (any(p[0] for p in proofs), any(p[1] for p in proofs))
    marks: list[tuple[int, list[str]]] = []
    for i, cells in enumerate(columns):
        write: Callable[[str], str] | None = None
        kind, label = "text", t.labels[i]
        keep = (
            is_id(label)
            or bool(_words(label) & _TEXT_WORDS)
            or any(re.fullmatch(r"0\d+|\d{16,}", c) for c in cells)
        )
        numbers = 0.0 if keep else _share(cells, money)
        if i in dates:
            kind = "date"
            order = _order_for(t, i, cells, proof, answers.get((t.name, t.columns[i])))
            write = _clean_dates(t, i, cells, order)
        elif keep:
            kind = "id"
            blank = sum(1 for c in cells if not c)
            if blank and is_id(label) and blank < len(cells):
                t.problems.append(f"{t.name}: {label} is blank on {blank} rows.")
        elif numbers >= MOSTLY:
            kind = "number"
            write, mixed = _clean_numbers(t, i, cells)
            if mixed:
                marks.append((i, [(m.currency if (m := money(c)) else "") for c in cells]))
        elif numbers >= 0.2:
            t.problems.append(f"{t.name}, {label}: numbers and words are mixed, so it is kept as text.")
        t.types.append(kind)
        if write is not None:
            for _, row in [*body, *totals]:
                row[i] = write(row[i])
        else:
            risky = 0
            for _, row in body:
                if _FORMULA.match(row[i]):
                    row[i] = "'" + row[i]
                    risky += 1
            if risky:
                t.rules.append(f"{label}: {risky} values that look like a formula are kept as plain text with ' in front")
    for i, codes in marks:
        t.columns.append(f"{t.columns[i]}_currency")
        t.labels.append(f"{t.labels[i]} currency")
        t.types.append("text")
        for (_, row), code in zip(body, codes, strict=True):
            row.append(code)
        for _, row in totals:
            row.append("")
        t.problems.append(
            f"{t.name}, {t.labels[i]}: more than one currency is used. It is in the column {t.columns[-1]}. Do not add them together."
        )


# -- names that may be the same ----------------------------------------------

_FORMS = re.compile(r"\b(?:sdn|bhd|berhad|sendirian|plt|ltd|limited|pte|inc|co|company|enterprise|ent)\b\.?")


def _name_key(name: str) -> str:
    return re.sub(r"[\W_]+", "", _FORMS.sub(" ", name.lower().replace("&", " and ")))


def lookalikes(names: dict[str, str], limit: int = 250) -> list[dict[str, str]]:
    """Pairs of names that may be one company. Only a question: nothing is joined.

    ``names`` maps each spelling to the place it was seen.
    """
    items = [(n, _name_key(n)) for n in list(names)[:limit]]
    out = []
    for x, (a, key_a) in enumerate(items):
        for b, key_b in items[x + 1 :]:
            if not key_a or not key_b or a == b:
                continue
            if key_a != key_b:
                short, long = sorted((len(key_a), len(key_b)))
                if short < 6 or 2 * short < 0.9 * (short + long) or re.sub(r"\D", "", key_a) != re.sub(r"\D", "", key_b):
                    continue
                match = SequenceMatcher(None, key_a, key_b, autojunk=False)
                if match.quick_ratio() < 0.9 or match.ratio() < 0.9:
                    continue
            out.append({"a": a, "a_in": names[a], "b": b, "b_in": names[b]})
    return out
