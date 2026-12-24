"""Does every figure in an answer stand in what was read? Code decides it, never the model.

``figures(text)`` finds the numbers, amounts, percentages, dates, times and codes of a text with their places.
``Known`` holds those of everything that may back an answer: what the tools gave back, the list of the files, the
question, and what was checked before in the same chat. ``check(answer, known)`` gives the ones that are nowhere.

A figure counts as found when it is equal, or when a finer one rounds to it at the precision shown: "1.2k" stands on
1,234.50, "1,200" does not. 12% is not 12 boxes, and RM 500 is not US$ 500. What is not looked at is short: source
marks, the numbers of a list, "step 2", web addresses, and codes with fewer than three digits, such as A4.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from CortexOS.crew.mail_draft import _DATE_RES, _MON, _MONEY_SIGNS, _MONTHS, _SIGN, _date

#: Wide digits and signs of Chinese typing, one letter for one letter, so that a place in the text stays the same.
_WIDE = str.maketrans("\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff0c\uff0e\uff05\uff0f\uffe5\u2212\u2013\uff08\uff09", "0123456789,.%/\u00a5--()")
MARK = re.compile(r"\[\d{1,3}\]")
_SKIP = [
    MARK,
    re.compile(r"https?://\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    re.compile(r"(?m)^[ \t]*(?:[-*][ \t]+)?\*{0,2}\d{1,2}[.)](?=\s|\*)"),  # the numbers of a list
    re.compile(r"\b(?:step|option|point|langkah|pilihan)\s\d{1,2}\b", re.I),
    re.compile("\u7b2c\\d{1,2}(?=[\u6b65\u70b9\u9ede\u9879\u9805\u6761\u689d])"),
    re.compile(r"\b(?:Q[1-4]|H[12])\b"),
]
_MORE_DATES: list[tuple[re.Pattern[str], str]] = [
    (re.compile("(\\d{4})\u5e74(\\d{1,2})\u6708(?!\\d)"), "ym"),
    (re.compile(r"(?<![\d./-])(\d{4})-(\d{2})(?![\d-])"), "ym"),
    (re.compile(r"(?<![\d./-])(\d{1,2})/(\d{4})(?![\d/])"), "my"),
    (re.compile(r"(?<![\d./-])(\d{1,2})/(\d{1,2})(?![\d/])"), "dm"),
    (re.compile("(?<!\\d)(\\d{1,2})\u6708(?!\\d)"), "m"),
]
_SPAN = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|hb)?\s?(?:-|to|and|hingga)\s?(?=(\d{{1,2}})(?:st|nd|rd|th|hb)?\s+({_MON})\b\.?(?:,?\s+(\d{{4}})\b)?)", re.I)
_TIME = re.compile(r"(?<![\d:.])(\d{1,2}):([0-5]\d)(?::[0-5]\d)?(?:\s?(am|pm)\b)?(?![\d:])|\b(\d{1,2})(?:\.([0-5]\d))?\s?(am|pm)\b", re.I)
_TOKEN = re.compile("(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[./_\u00d7*-][A-Za-z0-9]+)*(?![A-Za-z0-9])")
_UNITS = r"(?:kg|g|mg|t|km|m|cm|mm|ml|l|gb|mb|tb|pcs?|units?|hrs?|h|mins?|s|days?|pax|x|st|nd|rd|th|hb|k|mil|bn|b|nos?|ctns?|rolls?|sets?|pairs?|boxes)"
_COUNTED = re.compile(rf"\d[\d,]*(?:\.\d+)?{_UNITS}", re.I)
_PRICED = re.compile(r"(?:rm|myr|sgd|usd|eur|gbp|rmb|cny|rp|idr|hkd|thb)\d[\d,.]*(?:k|m|mil|bn)?", re.I)
_TIMES = {
    "k": 10**3, "thousand": 10**3, "ribu": 10**3, "\u5343": 10**3, "m": 10**6, "mil": 10**6, "mln": 10**6, "million": 10**6, "juta": 10**6, "bn": 10**9, "billion": 10**9,
    "\u4e07": 10**4, "\u842c": 10**4, "\u767e\u4e07": 10**6, "\u5343\u4e07": 10**7, "\u4ebf": 10**8, "\u5104": 10**8,
}  # fmt: skip
#: \u5143 alone is what any money is counted in, so it names none.
_ZH_MONEY = {"\u4eba\u6c11\u5e01": "CNY", "\u4ee4\u5409": "MYR", "\u9a6c\u5e01": "MYR", "\u65b0\u5e01": "SGD", "\u7f8e\u5143": "USD"}
_NUM = re.compile(
    rf"(?P<cur>{_SIGN})?\s?-?(?<!\d)(?<!\d[.,])(?P<n>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?(?!\d)|\d{{1,3}}(?:\.\d{{3}})+,\d{{1,2}}(?!\d)|\d{{1,3}}(?:\.\d{{3}}){{2,}}(?!\d)|\d+(?:\.\d+)?)"
    r"(?:\s?(?P<k>(?:k|m|mil|mln|million|juta|thousand|ribu|bn|billion)(?![A-Za-z])|[\u767e\u5343]?\u4e07|\u842c|[\u4ebf\u5104]|\u5343(?!\u514b)))?"
    r"(?:\s?(?P<pct>%|percent\b|per cent\b|peratus\b))?(?:\s?(?P<cur2>(?:MYR|SGD|USD|EUR|GBP|CNY|RMB|IDR|HKD|THB)\b|\u4eba\u6c11\u5e01|\u4ee4\u5409|\u9a6c\u5e01|\u65b0\u5e01|\u7f8e\u5143|\u5143))?",
    re.I,
)
_ONE = Decimal(1)


@dataclass(frozen=True)
class Figure:
    start: int
    end: int
    said: str
    kind: str  # number, year, date, time, code
    #: What a number may mean, each with the smallest step it shows: "5m" is five metres or five million.
    values: tuple[tuple[Decimal, Decimal], ...] = ()
    percent: bool = False
    money: str = ""
    dates: tuple[tuple[int, int, int], ...] = ()  # year, month, day; 0 is not said
    minutes: int = 0


def _days(kind: str, m: re.Match[str]) -> list[tuple[int, int, int]]:
    if kind in {"ymd", "dmy", "dMy", "Mdy", "zh", "My"}:
        return _date(kind, m)
    g = [int(x) for x in m.groups()]
    got = {"ym": [(g[0], g[1 % len(g)], 0)], "my": [(g[1 % len(g)], g[0], 0)], "dm": [(0, g[1 % len(g)], g[0]), (0, g[0], g[1 % len(g)])], "m": [(0, g[0], 0)]}[kind]
    return [(y, mo, d) for y, mo, d in got if 1 <= mo <= 12 and 0 <= d <= 31 and (not y or 1900 <= y <= 2100)]


def _value(text: str) -> tuple[Decimal, int]:
    """The number, and how many digits stand after its point."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}|\d{1,3}(?:\.\d{3}){2,}", text):  # 1.234,56 and 1.500.000
        text = text.replace(".", "").replace(",", ".")
    text = text.replace(",", "")
    return Decimal(text), len(text.partition(".")[2])


def figures(text: str) -> list[Figure]:
    """Every figure of the text in order. ``start`` and ``end`` are places in ``text`` as it was given."""
    left, out = text.translate(_WIDE), []

    def blank(pattern: re.Pattern[str], put: Callable[[re.Match[str]], Figure | bool]) -> None:
        nonlocal left

        def one(m: re.Match[str]) -> str:
            got = put(m)
            if isinstance(got, Figure):
                out.append(got)
            return " " * len(m[0]) if got else m[0]

        left = pattern.sub(one, left)

    def said(m: re.Match[str]) -> tuple[int, int, str]:
        inside = m[0].strip(" \t.,*")
        at = m.start() + m[0].index(inside) if inside else m.start()
        return at, at + len(inside), text[at : at + len(inside)]

    _number_column(left, lambda a, b: out.append(Figure(a, b, "", "")))
    for f in out:  # the 1, 2, 3 in front of the rows of a table
        left = left[: f.start] + " " * (f.end - f.start) + left[f.end :]
    out.clear()
    for pattern in _SKIP:
        blank(pattern, lambda m: True)

    def put_span(m: re.Match[str]) -> Figure | bool:
        return Figure(m.start(1), m.end(1), text[m.start(1) : m.end(1)], "date", dates=((int(m[4] or 0), _MONTHS[m[3].lower()], int(m[1])),))

    blank(_SPAN, put_span)
    for pattern, kind in [*_DATE_RES, *_MORE_DATES]:

        def put_date(m: re.Match[str], kind: str = kind) -> Figure | bool:
            got = _days(kind, m)
            pair = tuple((Decimal(x), _ONE) for x in m.groups()) if kind == "dm" else ()
            return Figure(*said(m), "date", values=pair, dates=tuple(got)) if got else False

        blank(pattern, put_date)

    def put_time(m: re.Match[str]) -> Figure | bool:
        hour, minute, half = int(m[1] or m[4]), int(m[2] or m[5] or 0), (m[3] or m[6] or "").lower()
        if hour > (12 if half else 24):
            return False
        return Figure(*said(m), "time", minutes=(hour % 12 + (12 if half == "pm" else 0) if half else hour) * 60 + minute)

    blank(_TIME, put_time)

    def put_code(m: re.Match[str]) -> Figure | bool:
        word = m[0]
        if not re.search(r"[A-Za-z]", word) or not re.search(r"\d", word) or _COUNTED.fullmatch(word) or _PRICED.fullmatch(word):
            return False
        return Figure(*said(m), "code") if len(re.findall(r"\d", word)) >= 3 else True

    blank(_TOKEN, put_code)
    for m in _NUM.finditer(left):
        try:
            value, places = _value(m["n"])
        except InvalidOperation:
            continue
        times = _TIMES.get((m["k"] or "").lower().strip(), 1)
        step = _ONE.scaleb(-places)
        values = [(value * times, step * times)] + ([(value, step)] if (m["k"] or "").lower() == "m" else [])
        money = _MONEY_SIGNS.get((m["cur"] or m["cur2"] or "").lower(), "") or _ZH_MONEY.get(m["cur2"] or "", "")
        plain = not (m["k"] or m["pct"] or money) and re.fullmatch(r"\d{4}", m["n"]) and 1900 <= value <= 2100
        out.append(Figure(*said(m), "year" if plain else "number", tuple(values), bool(m["pct"]), money))
    return sorted(out, key=lambda f: f.start)


def _number_column(text: str, found: Callable[[int, int], None]) -> None:
    row = 0
    for m in re.finditer(r"(?m)^[ \t]*\|[ \t]*(?:(\d{1,3})[ \t]*\|)?.*$", text):
        row = row + 1 if m[1] and int(m[1]) == row + 1 else row
        if m[1] and int(m[1]) == row:
            found(m.start(1), m.end(1))


class Known:
    """Everything a figure may stand on."""

    def __init__(self) -> None:
        self.numbers: dict[Decimal, set[str]] = {}
        self.dates: set[tuple[int, int, int]] = set()
        self.times: set[int] = set()
        self.words: list[str] = []
        self._sorted: list[Decimal] = []

    def add(self, text: str, *, counted: bool = False) -> None:
        """``counted``: cells the calculation gave back, where 0.125 may be said as 12.5%."""
        self.words.append(text.translate(_WIDE).casefold())
        self._sorted = []
        for f in figures(text):
            self.dates.update(f.dates[:1])  # 03/10/2026 in a file is the 3rd of October here, and not also the 10th of March
            if f.kind == "time":
                self.times.add(f.minutes)
            marks = ({"%"} if f.percent else set()) | ({f.money} if f.money else set()) | ({"counted"} if counted else set())
            for value, _ in f.values:
                self.numbers.setdefault(value.normalize(), set()).update(marks or {""})

    def _near(self, value: Decimal, step: Decimal) -> Iterable[tuple[Decimal, set[str]]]:
        """The numbers that are this one, or that round to it at the precision it was said with."""
        if (same := self.numbers.get(value.normalize())) is not None:
            yield value, same
        if step == _ONE and value < 10:  # a small whole number is a count, and 4.60 does not back it
            return
        if not self._sorted:
            self._sorted = sorted(self.numbers)
        half = step / 2
        for known in self._sorted[bisect_left(self._sorted, value - half) :]:
            if known > value + half:
                return
            if known % step and any((known / step).quantize(_ONE, how) * step == value for how in (ROUND_HALF_UP, ROUND_HALF_EVEN)):
                yield known, self.numbers[known]

    def has(self, f: Figure) -> bool:
        if f.kind == "code":
            word = re.compile(rf"(?<![a-z0-9]){re.escape(f.said.translate(_WIDE).casefold())}(?![a-z0-9])")
            return any(word.search(w) for w in self.words)
        if f.kind == "time":
            return f.minutes in self.times
        if f.dates and any(m == mo and (d == dd or not d) and (not y or not yy or y == yy) for y, m, d in f.dates for yy, mo, dd in self.dates):
            return True
        if f.kind == "date":  # 3/4 may also be three of four
            return len(f.values) > 1 and all(value.normalize() in self.numbers for value, _ in f.values)
        if f.kind == "year" and any(f.values[0][0] == y for y, _, _ in self.dates):
            return True
        return any(self._fits(f, value, step) for value, step in f.values)

    def _fits(self, f: Figure, value: Decimal, step: Decimal) -> bool:
        for _, seen in self._near(value, step):
            if f.percent:
                if seen & {"%", "counted"}:
                    return True
                continue
            money = seen - {"%", "", "counted"}
            if seen != {"%"} and (not f.money or not money or f.money in money or "$" in money | {f.money}):
                return True
        # 0.125 that was calculated, said as 12.5%
        return f.percent and any("counted" in seen and known <= 10 for known, seen in self._near(value / 100, step / 100))


def check(answer: str, known: Known) -> list[dict[str, Any]]:
    """The figures that stand nowhere, with their places in ``answer``."""
    return [{"start": f.start, "end": f.end, "said": f.said} for f in figures(answer) if not known.has(f)]
