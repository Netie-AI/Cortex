"""Does every figure in an answer stand in what was read? Code decides it, never the model.

``figures(text)`` finds the numbers, amounts, percentages, dates, times and codes of a text with their places, also "fifty thousand".
``Known`` holds those of everything that may back an answer: what the tools gave back, the list of the files, the
question, and what was checked before in the same chat. ``check(answer, known)`` gives the ones that need a mark, each with a reason:

``missing``   it stands nowhere
``question``  only the question holds it
``sign``      the files hold it only with a minus, and the words beside it do not say a loss, a credit, less, down (or the other way round)
``money``     the files hold it in another currency
``source``    it is in the files, but not in the one that is named after it

A figure counts as found when it is equal, or when a finer one rounds to it at the precision shown: "1.2k" stands on
1,234.50, "1,200" does not, "about 1,200" does. 12% is not 12 boxes, and RM 500 is not US$ 500. What is not looked at is short: source
marks, the numbers of a list, "step 2", web addresses, and codes with fewer than three digits, such as A4.

It knows figures and not what a sentence claims about them: a right figure under a wrong name is not seen.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from calendar import monthrange
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, NamedTuple

from CortexOS.crew import ask_words
from CortexOS.crew.mail_draft import _DATE_RES, _MON, _MONEY_SIGNS, _MONTHS, _SIGN, _date

#: Wide digits and signs of Chinese typing, one letter for one letter, so that a place in the text stays the same.
_WIDE = str.maketrans("\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff0c\uff0e\uff05\uff0f\uffe5\u2212\u2013\uff08\uff09", "0123456789,.%/\u00a5--()")
MARK = re.compile(r"\[\d{1,3}\]")
_SKIP = [
    MARK,
    re.compile(r"https?://\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    re.compile(r"\b(?:step|option|point|langkah|pilihan)\s(?:1?\d|20)\b(?!\.\d|\s*(?:%|percent|per cent|peratus))", re.I),
    re.compile("\u7b2c\\d{1,2}(?=[\u6b65\u70b9\u9ede\u9879\u9805\u6761\u689d])"),
    re.compile(r"\b(?:Q[1-4]|H[12])\b|(?<![\d/])(?:24/7|50/50)(?![\d/])"),
]
_LISTED = re.compile(r"(?m)^[ \t]*(?:[-*][ \t]+)?\*{0,2}(\d{1,2})[.)](?=\s|\*)")  # the numbers of a list
_NTH = re.compile(r"\b(?:1st|2nd|3rd|[4-9]th|10th)\b", re.I)
_FISCAL = re.compile(r"\bFY\s?'?(20\d\d|\d\d)\b|\b(20\d\d)[ -]?[QH][1-4]\b", re.I)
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
_UNITS = r"(?:kg|g|mg|t|km|m|cm|mm|ml|l|gb|mb|tb|pcs?|units?|hrs?|h|mins?|s|days?|pax|x|st|nd|rd|th|hb|k|mil|bn|b|nos?|ctns?|cartons?|rolls?|sets?|pairs?|pieces?|box(?:es)?|items?|orders?|invoices?|people|years?|months?|weeks?|minutes?|hours?|percent|thousand|million|billion|juta|ribu)"
_COUNTED = re.compile(rf"\d[\d,]*(?:\.\d+)?{_UNITS}", re.I)
_PRICED = re.compile(r"(?:rm|myr|sgd|usd|eur|gbp|rmb|cny|rp|idr|hkd|thb)\d[\d,.]*(?:k|m|mil|bn)?", re.I)
_TIMES = {
    "k": 10**3, "thousand": 10**3, "ribu": 10**3, "\u5343": 10**3, "m": 10**6, "mil": 10**6, "mln": 10**6, "million": 10**6, "juta": 10**6, "bn": 10**9, "billion": 10**9,
    "\u4e07": 10**4, "\u842c": 10**4, "\u767e\u4e07": 10**6, "\u5343\u4e07": 10**7, "\u4ebf": 10**8, "\u5104": 10**8,
}  # fmt: skip
#: \u5143 alone is what any money is counted in, so it names none.
_SHORT_CODE = re.compile(r"(?:INV|PO|SO|DO|QT|CN|DN|PV|PR|WO|GRN|RFQ|JOB)[-/]\d{1,2}", re.I)
_ZH_MONEY = {"ringgit": "MYR", "\u4eba\u6c11\u5e01": "CNY", "\u4ee4\u5409": "MYR", "\u9a6c\u5e01": "MYR", "\u65b0\u5e01": "SGD", "\u7f8e\u5143": "USD"}
_NUM = re.compile(
    rf"(?:(?<![\w)\]%])(?P<minus>-)(?=[\d.RSUMEGCIHT$\u20ac\u00a3\u00a5]))?(?P<cur>{_SIGN})?(?P<gap>\s?\*{{0,2}}-?)(?<!\d)(?<!\d[.,])(?P<n>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?(?!\d)|\d{{1,3}}(?:\.\d{{3}})+,\d{{1,2}}(?!\d)|\d{{1,3}}(?:\.\d{{3}}){{2,}}(?!\d)|\d+(?:\.\d+)?)"
    r"(?:\*{0,2}\s?(?P<k>(?:k|m|mil|mln|million|juta|thousand|ribu|bn|billion)(?![A-Za-z])|[\u767e\u5343]?\u4e07|\u842c|[\u4ebf\u5104]|\u5343(?!\u514b)))?"
    r"(?:\*{0,2}\s?(?P<pct>%|percent\b|per cent\b|peratus\b))?(?:\s?(?P<cur2>(?:MYR|SGD|USD|EUR|GBP|CNY|RMB|IDR|HKD|THB|ringgit)\b|\u4eba\u6c11\u5e01|\u4ee4\u5409|\u9a6c\u5e01|\u65b0\u5e01|\u7f8e\u5143|\u5143))?",
    re.I,
)
_PERCENT_ZH = re.compile("\u767e\u5206\u4e4b(?P<n>\\d+(?:\\.\\d+)?)")
_MONEY_AFTER = re.compile("\\s*(ringgit|\u5143|\u4ee4\u5409|\u9a6c\u5e01|\u7f8e\u5143|\u4eba\u6c11\u5e01|\u65b0\u5e01)", re.I)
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
    sign: str = "+"  # "-" with a minus, "~" in brackets or with a minus behind it, which may mean both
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
    last = 0

    def put_list(m: re.Match[str]) -> Figure | bool:  # 1, 2, 3 in order. "48. That is how many are late" is a figure
        nonlocal last
        if int(m[1]) not in {1, last + 1}:
            return False
        last = int(m[1])
        return True

    for pattern in _SKIP[:2]:
        blank(pattern, lambda m: True)
    blank(_LISTED, put_list)
    for pattern in _SKIP[2:]:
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
    blank(_NTH, lambda m: True)

    def put_fiscal(m: re.Match[str]) -> Figure | bool:
        return Figure(*said(m), "year", ((Decimal(m[2] or (m[1] if len(m[1]) == 4 else "20" + m[1])), _ONE),))

    blank(_FISCAL, put_fiscal)

    def put_code(m: re.Match[str]) -> Figure | bool:
        word = m[0]
        if not re.search(r"[A-Za-z]", word) or not re.search(r"\d", word) or _COUNTED.fullmatch(word) or _PRICED.fullmatch(word):
            return False
        return Figure(*said(m), "code") if len(re.findall(r"\d", word)) >= 3 or _SHORT_CODE.fullmatch(word) else True

    blank(_TOKEN, put_code)

    def put_spoken(a: int, z: int, value: Decimal, step: Decimal) -> None:
        nonlocal left
        after = _MONEY_AFTER.match(left, z)
        z = after.end() if after and not after[1].isascii() else z
        out.append(Figure(a, z, text[a:z], "number", ((value, step),), money=_ZH_MONEY.get(after[1].lower(), "") if after else ""))
        left = left[:a] + " " * (z - a) + left[z:]

    for spoken in ask_words.spoken(left):
        put_spoken(*spoken)

    def put_percent(m: re.Match[str]) -> Figure | bool:
        value, places = _value(m["n"])
        return Figure(*said(m), "number", ((value, _ONE.scaleb(-places)),), True)

    blank(_PERCENT_ZH, put_percent)
    for m in _NUM.finditer(left):
        try:
            value, places = _value(m["n"])
        except InvalidOperation:
            continue
        times = _TIMES.get((m["k"] or "").lower().strip(), 1)
        step = _ONE.scaleb(-places)
        money = _MONEY_SIGNS.get((m["cur"] or m["cur2"] or "").lower(), "") or _ZH_MONEY.get((m["cur2"] or "").lower(), "")
        values = [(value * times, step * times)] + ([(value, step)] if (m["k"] or "").lower() == "m" and not money else [])
        minus = bool(m["minus"]) or m["gap"].endswith("-") and (bool(m["cur"]) or not re.match(r"[\w)\]%]", left[max(0, m.end("gap") - 2) : max(0, m.end("gap") - 1)]))
        start = m.start("minus") if m["minus"] else m.start("cur") if m["cur"] and "*" not in m["gap"] else m.start("n") - (minus and "*" not in m["gap"])
        # bold that ends inside of it: only the number is marked, so that the page still sees the bold
        end = m.end("n") if "*" in left[m.end("n") : m.end()] else m.end()
        after = left[m.end() : m.end() + 2]
        loose = (after[:1] == ")" and left[max(0, (at := m.start("cur") if m["cur"] else m.start("n")) - 3) : at].rstrip().endswith("(")) or re.match(r"-(?:\s|\||$)", after) is not None
        plain = not (m["k"] or m["pct"] or money or minus) and re.fullmatch(r"\d{4}", m["n"]) and 1900 <= value <= 2100
        out.append(Figure(start, end, text[start:end], "year" if plain else "number", tuple(values), bool(m["pct"]), money, "~" if loose else "-" if minus else "+"))
    return sorted(out, key=lambda f: f.start)


def _number_column(text: str, found: Callable[[int, int], None]) -> None:
    row = 0
    for m in re.finditer(r"(?m)^[ \t]*\|[ \t]*(?:(\d{1,3})[ \t]*\|)?.*$", text):
        row = row + 1 if m[1] and int(m[1]) == row + 1 else row
        if m[1] and int(m[1]) == row:
            found(m.start(1), m.end(1))


class Seen(NamedTuple):
    """One place where a number stood."""

    money: str = ""
    pct: str = ""  # "%" a percentage as it stands, "f" a part of one (0.12), "?" a result that may be either
    sign: str = "+"  # "-", "~" may be both, "l" written bare in a line that says loss
    files: frozenset[str] = frozenset()  # empty: the list of the files, today, or an earlier answer
    asked: bool = False  # it stood in the question
    bare: bool = False  # no amount: how many rows there are, or 1,250 under a heading that says thousands


NOWHERE: frozenset[str] = frozenset()
_PLACE = re.compile(r"\b(?:pages?|rows?|slides?|part|halaman|baris|muka surat)\s(?:\d+\s?(?:to|and|hingga|-|,)\s?)*$|\u7b2c$", re.I)
_TOP = re.compile(r"\b(?:top|first|last|next|past|previous|latest|best|biggest|largest|highest|lowest|teratas|pertama|terakhir|terbesar)\s$|(?:\u524d|\u6700\u8fd1|\u8fc7\u53bb|\u6700\u5927\u7684?)$", re.I)
_FROM_TO = re.compile(r"\b(?:from|between|to|until|and|through|dari|hingga|sampai|antara)\s$|[\u4ece\u5f9e\u81f3\u5230-]\s?$", re.I)


class Known:
    """Everything a figure may stand on."""

    def __init__(self) -> None:
        self.numbers: dict[Decimal, set[Seen]] = {}  # without their signs
        self.dates: dict[tuple[int, int, int], set[Seen]] = {}
        self.times: dict[int, set[Seen]] = {}
        self.words: list[tuple[str, Seen]] = []
        self.places: set[int] = set()  # the numbers of pages and rows that were shown
        self._sorted: list[Decimal] = []

    def add(self, text: str, *, counted: bool = False, asked: bool = False, files: Iterable[str] = (), pct: str | None = None, money: str = "", scale: int = 1, bare: bool = False, words: bool = True) -> None:
        """``counted``: cells the calculation gave back, where 0.125 may be said as 12.5%. ``pct``, ``money`` and ``scale`` are what the heading of a column says."""
        where = Seen(files=frozenset(files), asked=asked, bare=bare)
        if words:
            self.say(text, files, asked)
        self._sorted = []
        for f in figures(text):
            for day in f.dates[:1]:  # 03/10/2026 in a file is the 3rd of October here, and not also the 10th of March
                self.dates.setdefault(day, set()).add(where)
            if f.kind == "time":
                self.times.setdefault(f.minutes, set()).add(where)
            sign = f.sign
            if sign == "+" and f.kind == "number" and not (counted or asked):
                a, z = text.rfind("\n", 0, f.start) + 1, text.find("\n", f.end)
                sign = "l" if ask_words.a_loss(text[a : z if z >= 0 else len(text)]) else "+"
            for value, _ in f.values:
                one = where._replace(money=f.money or money, pct="%" if f.percent else pct if pct is not None else "?" if counted else "", sign=sign)
                self.numbers.setdefault(value.normalize(), set()).add(one if scale == 1 else one._replace(bare=True))
                if scale != 1:
                    self.numbers.setdefault((value * scale).normalize(), set()).add(one)

    def say(self, text: str, files: Iterable[str] = (), asked: bool = False) -> None:
        """The words themselves, for the codes in them."""
        self.words.append((text.translate(_WIDE).casefold(), Seen(files=frozenset(files), asked=asked)))

    def _near(self, value: Decimal, step: Decimal) -> Iterable[tuple[Decimal, set[Seen]]]:
        """The numbers that are this one, or that round to it at the precision it was said with."""
        if (same := self.numbers.get(value.normalize())) is not None:
            yield value, same
        if step == _ONE and value < 10:  # a small whole number is a count, and 4.60 does not back it
            return
        half = step / 2 if step < 1000 else min(step / 2, value / 10)  # "1 million" is not 1,250,000
        for known, seen in self._between(value - half, value + half):
            if known % step and any((known / step).quantize(_ONE, how) * step == value for how in (ROUND_HALF_UP, ROUND_HALF_EVEN)):
                yield known, seen

    def _between(self, low: Decimal, high: Decimal) -> Iterable[tuple[Decimal, set[Seen]]]:
        if not self._sorted:
            self._sorted = sorted(self.numbers)
        for known in self._sorted[bisect_left(self._sorted, low) :]:
            if known > high:
                return
            yield known, self.numbers[known]

    def _about(self, value: Decimal, step: Decimal, how: str) -> Iterable[tuple[Decimal, set[Seen]]]:
        """"About 2,100" for 2,098.40, "over 2,000", "nearly 2,100": as coarse as its last figure that is no 0, and never off by more than a tenth, or a twentieth for "about" and "nearly"."""
        if value <= 0:
            return
        while value % (step * 10) == 0:
            step *= 10
        room = min(step / 2 if how == "both" else step, value / (10 if how == "up" else 20))
        yield from self._between(value - (room if how != "up" else 0), value + (room if how != "down" else 0))

    def found(self, f: Figure, how: str = "") -> list[Seen]:
        """Every place that this figure may stand on, whatever its sign, its money and its file."""
        if f.kind == "code":
            word = re.compile(rf"(?<![a-z0-9]){re.escape(f.said.translate(_WIDE).casefold())}(?![a-z0-9])")
            return [seen for text, seen in self.words if word.search(text)]
        if f.kind == "time":
            return list(self.times.get(f.minutes, ()))
        out = [s for y, m, d in f.dates for (yy, mo, dd), seen in self.dates.items() if m == mo and (d == dd or not d) and (not y or not yy or y == yy) for s in seen]
        if f.kind == "date":  # 3/4 may also be three of four
            pair = [self.numbers.get(value.normalize()) for value, _ in f.values]
            return out or ([s for seen in pair for s in seen or ()] if len(pair) > 1 and all(pair) else [])
        if f.kind == "year":
            out += [s for (y, _, _), seen in self.dates.items() if y == f.values[0][0] for s in seen]
        for value, step in f.values:
            out += self._fits(f, value, step, how)
        return out

    def _fits(self, f: Figure, value: Decimal, step: Decimal, how: str) -> Iterable[Seen]:
        near = [*self._near(value, step), *(self._about(value, step, how) if how else ())]
        for _, seen in near:
            for s in seen:
                if s.bare and (f.money or f.percent):
                    continue
                if s.pct in {"%", "?"} if f.percent else s.pct != "%":
                    yield s
        if f.percent:  # 0.125 that was calculated, or that stands in a column of rates, said as 12.5%
            yield from (s for known, seen in self._near(value / 100, step / 100) if known <= 10 for s in seen if s.pct in {"f", "?"})
        elif value < 1 and not f.money and step < _ONE:  # 12% said as 0.12
            yield from (s for _, seen in self._near(value * 100, step * 100) for s in seen if s.pct == "%")

    def has(self, f: Figure) -> bool:
        return bool(self.found(f))

    def why(self, f: Figure, text: str = "", cited: Collection[str] = NOWHERE) -> str:
        """"" when it may stand unmarked, else the reason. ``cited``: the files that are named after it."""
        before = text[max(0, f.start - 40) : f.start]
        if _PLACE.search(before) and f.kind == "number" and int(f.values[0][0]) in self.places:
            return ""
        hits = self.found(f, ask_words.about(text, f.start, f.end) if f.kind == "number" and text else "")
        if not hits and f.kind == "date" and self._first_or_last(f, before):
            return ""
        asked = any(s.asked and _same_money(f, s) for s in hits)
        if asked and f.kind == "number" and not (f.money or f.percent) and _TOP.search(before):  # "the top 3 customers", as it was asked
            return ""
        own = [s for s in hits if not s.asked]
        if not own:
            return "question" if asked else "missing"
        reason = ""
        if not (rest := [s for s in own if _same_money(f, s)]):
            reason = "money"
        elif not (rest := [s for s in rest if _same_sign(f, s, text)]):
            reason = "sign"
        elif cited and f.kind != "year" and all(s.files and not s.files & set(cited) for s in rest):
            reason = "source"
        return "question" if reason and asked else reason

    def _first_or_last(self, f: Figure, before: str) -> bool:
        """"From 1 January to 31 December 2026" names a time and says nothing that is not known when the files hold something of it."""
        if not _FROM_TO.search(before):
            return False
        return any(d and (d == 1 or d == monthrange(y or 2024, m)[1]) and any((not y or y == yy) and (m == mo or (m, d) in {(1, 1), (12, 31)}) for yy, mo, _ in self.dates) for y, m, d in f.dates)


def _same_money(f: Figure, s: Seen) -> bool:
    return not f.money or not s.money or f.money == s.money or "$" in {f.money, s.money}


def _same_sign(f: Figure, s: Seen, text: str) -> bool:
    if f.kind != "number" or "~" in {f.sign, s.sign} or f.sign == s.sign:
        return True
    said = ask_words.tone(text, f.start, f.end) if text else ""
    if s.sign == "l":  # the file says "Net loss 450.00"
        return f.sign == "-" or said != "up"
    return said == "down"


_HEAD_SCALE = [(re.compile(r"'000\b|\b000s?\b|\bthousands?\b|\bribu\b|\u5343(?!\u514b)"), 10**3), (re.compile(r"\bmillions?\b|\bjuta\b|\bmil\b|\u767e\u4e07"), 10**6), (re.compile("\u4e07"), 10**4)]
_HEAD_SIGN = re.compile(rf"(?<![A-Za-z]){_SIGN}(?![A-Za-z])", re.I)


def sign_of(money: str) -> str:
    """RM, MYR and rm are one."""
    return _MONEY_SIGNS.get(money.lower(), "")


def heading(label: str) -> tuple[str, str, int]:
    """(money, "%" or "", how many times) that the heading of a column says of its cells: Amount (RM '000), Share %."""
    said = label.replace("_", " ")
    signs = {_MONEY_SIGNS[m[0].lower()] for m in _HEAD_SIGN.finditer(said)} | {code for word, code in _ZH_MONEY.items() if word in said.lower()}
    return next(iter(signs)) if len(signs) == 1 else "", "%" if re.search(r"%|\b(?:percent|per cent|peratus|pct)\b|\u767e\u5206", said, re.I) else "", next((n for rule, n in _HEAD_SCALE if rule.search(said.lower())), 1)


def _in_table(f: Figure, answer: str) -> list[Figure]:
    """A figure of a table with what its heading says: "Owed (USD)" makes 1,200 to US$ 1,200. More than one reading: any may be right."""
    if f.kind not in {"number", "year"} or not (at := ask_words.cell(answer, f.start, f.end)):
        return [f]
    money, pct, times = heading(at[2])
    one = replace(f, money=f.money or money) if f.kind == "number" and not f.percent else f
    out = [one]
    if pct and not f.percent:
        out.append(replace(f, percent=True))
    if times != 1:
        out.append(replace(one, kind="number", values=tuple((v * times, s * times) for v, s in f.values)))
    return out


def check(answer: str, known: Known, files: Mapping[int, Collection[str]] | None = None) -> list[dict[str, Any]]:
    """The figures that need a mark, with their places in ``answer`` and why. ``files``: the files behind each source number."""
    out = []
    for f in figures(answer):
        cited = {name for n in ask_words.cited(answer, f.start, f.end) for name in (files or {}).get(n, ())} if files else NOWHERE
        reasons = [known.why(one, answer, cited) for one in _in_table(f, answer)]
        if all(reasons):
            out.append({"start": f.start, "end": f.end, "said": f.said, "why": next((r for r in reasons if r != "missing"), "missing")})
    return out
