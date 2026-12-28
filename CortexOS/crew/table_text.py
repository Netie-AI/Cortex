"""Text in a table: what it holds, and how a number, a day, a month or a time is read out of it.

SQLite never complains about text. It puts 'RM 900' above 'RM 1,200' and '31/01/2026' above
'05/12/2026', takes '1,200' for 1 and 'USD 800' for 0 in a calculation, reads '1,200.00' as 1
in a CAST, and gives nothing for julianday('31/01/2026'). Each of these is a figure that looks
right. So for ``table_calc``:

- ``kind_of`` says what a column of text holds: words, codes, amounts or days (and months and times).
- ``table_check`` goes through a query with that, and stops what would become a wrong figure.
- ``casts`` and ``functions``: CAST, printf and the functions for days read a value or say that
  they cannot. ``dmy``, ``mdy`` and ``ymd`` make 2026-01-31 of a day as people write it, ``ym`` makes
  2026-01 of a month and ``hm`` 14:30 of a time. ``same`` makes one text of all ways to write a name.

A wrong total is not found by the one who gets it. A refusal costs one more try.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property, lru_cache
from typing import Any

import sqlglot

from CortexOS.crew.day import today

_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
# What is read as a number once somebody asks for one: also 007, and "- 80" when RM was taken out of "-RM 80".
_PLAIN = re.compile(r"[+-]?\s*(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_CODE = re.compile(r"\+?0\d+|\+\d{8,}|\d{16,}")  # 00123, a telephone number, a long id
# What people type when there is no number, or no day. Among words only the signs and N/A are none: "none" may be the answer.
MISSING = re.compile(r"[-\u2010-\u2015\u2212]+|\.+|\?+|#?n\.?/?a\.?|nil|null|none|tbc|tba", re.IGNORECASE)
NOTHING = re.compile(r"[-\u2010-\u2015\u2212]+|\.+|\?+|#?n(?:/a|\.a\.?)", re.IGNORECASE)
# A number with one short word or sign before or behind it: RM 1,200, S$5, (300), 12%, 80 kg, 1.234,50, 300-.
_AMOUNT = re.compile(r"\(? ?[+-]? ?([^\d\s()+-]{0,6}) ?[+-]? ?(\d[\d.,]*) ?([^\d\s()+-][^\d\s()]{0,7})? ?-?\)?")
_COMMA = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+")
_POINTS = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?(?![\d.,])")  # each point stands for thousands
_THREE = re.compile(r"[1-9]\d{0,2}\.\d{3}")  # 15.000: fifteen, or fifteen thousand
_TAGGED = re.compile(r"\d+[^\W\d_]")  # 3A, 12B, and 80g
_HOUSE = re.compile(r"(?:[A-Z]{1,4}[/-]?)?\d+(?:[/-]\d+)*[ -]?[^\W\d_]?")  # 3, 3A, B-12, 1100-01
READ = re.compile(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*")  # a text that SQLite takes for a number when it stands beside one
# Q4, KS-00011, Shop 12, and what is counted in steps: 9:30, 1.2.10.
_COUNTED = re.compile(r"([^\d\s()+-][^\d\s()]{0,5})[ ]?\d+|\d{1,3}(?::\d\d){1,2}|\d+(?:\.\d+){2,}")
_ITEM = re.compile(r"[1-9]\d*(?:\.(?:0|[1-9]\d*))*")
_LESS_OR_CODE = re.compile(r"[^\W\d_]+-\d+")  # RM-300: a code, or less than nothing
_VERSION = {"v", "ver", "rev"}  # v1.10 comes after v1.9 whatever else is there
_NO_CENTS = (".-", ",-", "/-")  # RM 50.- and Rp 50.000,- are not less than nothing
ISO = re.compile(r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z?)?")
# Texts that are in order by their letters, and what such a text may be compared with.
_IN_ORDER = [
    (ISO, r"\d{4}(?:-\d\d(?:-\d\d(?:[ T].*)?)?)?"),
    (re.compile(r"\d{4}-(?:\d\d|Q[1-4])"), r"\d{4}(?:-(?:\d\d|Q[1-4]))?"),
    (re.compile(r"\d\d:\d\d(?::\d\d)?"), r"\d\d(?::\d\d){0,2}"),
]
# The currencies of ISO 4217, and how people write some of them. Other letters before a whole number make a code: Q1, KS-00011.
_MONEY = frozenset(
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE "
    "CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS "
    "KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR "
    "PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD "
    "TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG RM RMB RP RS TK KR FR FT".split()
)
_THOUSANDTHS = frozenset("BHD IQD JOD KWD LYD OMR TND".split())  # these have three digits behind the point
_LETTERS_FOR_UNITS = frozenset("kmgltwvhsdyx")  # 5k, 3m, 80g. Any other letter behind a whole number makes a code: 3A, 12B
_ANOTHER = re.compile(r"[<>~*\u2248\u2264\u2265\u00b1].*|k|m|mil|mio|bn?|cr|dr|db|jt|rb")  # 1.5k is not 1.5, and 300 CR may be the other side of 300


def as_seen(text: str) -> str:
    """A text as people see it: without the signs that nobody sees, which come out of WhatsApp and web pages, and with blanks that are blanks."""
    return text if text.isascii() else text.translate(_UNSEEN)


_UNSEEN: dict[int, Any] = dict.fromkeys((0xAD, 0x61C, 0x180E, 0x200B, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2060, 0x2065), *range(0x2066, 0x206A), 0xFEFF))
_UNSEEN |= dict.fromkeys((0xA0, 0x202F, 0x3000, *range(0x2000, 0x200B)), " ") | {0x2212: "-"}
_LONG_MINUS = re.compile(r"(\(?\s?(?:[^\d\s()+-]{1,4}\s?)?)[\u2012-\u2015](\s?(?:[^\d\s()+-]{1,4}\s?)?\d[\d.,]*\s?[^\d\s()]{0,4}\)?)")


def with_minus(cell: str) -> str:
    """The long dash before a number in a bank's PDF is a minus. The one in 'KS \u2013 1' is none."""
    if cell.isascii() or len(cell) > 40 or not (hit := _LONG_MINUS.fullmatch(cell)) or _letters(hit[1]) and not _is_money(hit[1].strip("( ")):
        return cell
    return f"{hit[1]}-{hit[2]}"


def number(text: str) -> float | None:
    """A plain number, or None. Codes such as 00123, telephone numbers and 20-digit ids stay text."""
    raw = text.strip()
    if not _NUMBER.fullmatch(raw) or _CODE.fullmatch(raw) or len(re.sub(r"\D", "", raw.split(".")[0])) > 15:
        return None
    return float(raw.replace(",", ""))


def written(value: Any) -> str:
    """A number as text. A column holds 101 as 101.0, and that is no invoice number."""
    return f"{value:.15g}" if isinstance(value, float) else str(value)


def plain(text: str) -> float | int | None:
    """The number that a text is, for who asked for one: 007 is 7, what bookkeepers write as (300) or 300- is -300, and 50.- is 50. '1,5' and '80 kg' are none."""
    raw = text.strip()
    raw = raw[:-2] if raw.endswith(_NO_CENTS) else raw
    if less := raw[:1] == "(" and raw[-1:] == ")" or raw[-1:] == "-":
        raw = raw[raw[0] == "(" : -1].strip()
    if len(raw) > 300 or not _PLAIN.fullmatch(raw) or less and raw[0] in "+-":
        return None
    raw = re.sub(r"[\s,]", "", raw)
    found = int(raw) if raw.lstrip("+-").isdigit() else float(raw)
    return -found if less else found


# -- days, months and times ------------------------------------------------------------------

_DAY = re.compile(r"(\w+)[\s/.,-]+(\w+)[\s/.,-]+(\d+)(?:[\sT,]+(\d{1,2}):(\d\d)(?::(\d\d))?(?:\s*([AaPp])\.?[Mm]\.?)?)?")
_CLOCK = re.compile(r"(\d{1,2})(?:[:.](\d\d))?(?:[:.](\d\d))?\s?([ap])\.?\s?m\.?", re.IGNORECASE)
_HOURS = re.compile(r"(\d{1,2}):(\d\d)(?::(\d\d))?()")
_LONG, _YEAR = r"(?P<y>(?:19|20)\d\d)", r"(?P<y>(?:19|20)\d\d|\d\d)"
_MONTHLY = [
    re.compile(form, re.IGNORECASE)
    for form in (
        rf"(?P<m>[^\W\d_]{{3,9}})\.?[\s/.,'-]*{_YEAR}", rf"{_LONG}[\s/.,-]*(?P<m>[^\W\d_]{{3,9}})\.?",  # Jan-26, January 2026, 2026 Jan
        rf"(?P<m>\d{{1,2}})[\s/.-]{_LONG}", rf"{_LONG}[\s/.-](?P<m>\d{{1,2}})",  # 01/2026, 2026-1
        rf"(?P<m>Q[1-4])[\s/.,'-]*{_YEAR}", rf"{_LONG}[\s/.,-]*(?P<m>Q[1-4])", rf"(?P<m>[1-4]Q)[\s'-]*{_YEAR}",  # Q1 2026, 2026 Q1, 1Q26
    )
]  # fmt: skip
_NO_YEAR = re.compile(r"(?P<d>\d{1,2})[\s/.-]*(?P<m>[^\W\d_]{3,9})\.?")  # 26-Jan
_NO_YEAR_US = re.compile(r"(?P<m>[^\W\d_]{3,9})\.?[\s/.-]+(?P<d>\d{1,2})")  # Jan 3
LIKE_A_DAY = re.compile(r"\d{1,4}[/-]\d{1,2}[/-]\d{2,4}")  # 31/11/2026 was meant to be one
_SMALL_STEPS = re.compile(r"(?:[1-9]|1[0-2])\.(?:[1-9]|1[0-2])\.\d{1,2}")
_MONTHS = {name.lower(): n for names in (calendar.month_name, calendar.month_abbr) for n, name in enumerate(names) if n} | {"sept": 9}
for _names in (  # Malay and Indonesian
    "januari februari mac april mei jun julai ogos september oktober november disember", "jan feb maret apr mei juni juli agustus sep okt nov desember",
    "jan feb mac apr mei jun jul ogo sep okt nov dis", "jan feb mar apr mei jun jul agu sep okt nov des",
):  # fmt: skip
    _MONTHS |= {name: n for n, name in enumerate(_names.split(), 1)}
_CHINESE = {ord("\u5e74"): "-", ord("\u6708"): "-", ord("\u65e5"): " ", ord("\u53f7"): " "}
FIRST = {"dmy": "the day", "mdy": "the month", "ymd": "the year"}
_NOUN = {"dmy": "day", "mdy": "day", "ymd": "day", "ym": "month", "hm": "time"}


def iso(text: str, order: str) -> str | None:
    """2026-01-31 for 31/01/2026 or 31 Jan 26 read as ``dmy``, ``mdy`` or ``ymd``, 2026-01 for Jan-26 as ``ym``, 14:30 for 2.30 pm as ``hm``. None when it is none."""
    raw = text.strip() if text.isascii() else text.translate(_CHINESE).strip(" -")
    if len(raw) > 40:
        return None
    if order == "ym":
        return _month(raw)
    if order == "hm":
        return _time(raw)
    if ISO.fullmatch(raw):
        return raw
    if not (hit := _DAY.fullmatch(raw)):
        return None
    part = dict(zip(order, hit.groups()[:3], strict=True))
    month = _MONTHS.get(part["m"].lower(), int(part["m"]) if part["m"].isdecimal() else 0)
    if not part["d"].isdecimal() or not part["y"].isdecimal() or len(part["y"]) not in (2, 4):
        return None
    hour, minute, second, half = hit.groups()[3:]
    try:
        day = date(_year(part["y"]), month, int(part["d"])).isoformat()
    except ValueError:
        return None
    if hour is None:
        return day
    at = int(hour) % 12 + (12 if half in ("P", "p") else 0) if half else int(hour)
    return f"{day} {at:02}:{minute}" + (f":{second}" if second else "") if at < 24 else None


def _year(text: str) -> int:
    return int(text) if len(text) == 4 else 2000 + int(text) - (100 if int(text) > 69 else 0)


def _month(raw: str) -> str | None:
    if raw.lower() in _MONTHS:
        return f"{_MONTHS[raw.lower()]:02}"
    for form in _MONTHLY:
        if hit := form.fullmatch(raw):
            said = hit["m"].lower()
            if "q" in said and len(said) == 2:
                return f"{_year(hit['y'])}-Q{said.strip('q')}"
            if 1 <= (month := _MONTHS.get(said, int(said) if said.isdecimal() else 0)) <= 12:
                return f"{_year(hit['y'])}-{month:02}"
    return None


def _time(raw: str) -> str | None:
    if not (hit := _CLOCK.fullmatch(raw) or _HOURS.fullmatch(raw)):
        return None
    hour, half = int(hit[1]), hit[4].lower()
    if half and not 1 <= hour <= 12:
        return None
    hour = hour % 12 + 12 * (half == "p") if half else hour
    if hour > 24 or int(hit[2] or 0) > 59 or int(hit[3] or 0) > 59:
        return None
    return f"{hour:02}:{hit[2] or '00'}" + (f":{hit[3]}" if hit[3] else "")


# -- one name in two ways ------------------------------------------------------------------

_BENT = {ord(c): sign for signs, sign in (("\u2018\u2019\u201b\u2032`\u00b4", "'"), ("\u201c\u201d\u201e\u2033", '"'), ("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")) for c in signs}
_SMALL = bytes(n + 32 if 65 <= n <= 90 else n for n in range(256))
_LEFT_OUT = b" \t\n\r\x0b\x0c.,-_'\"()/0"


def _flat(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_BENT))
    return "".join(c for c in text if not 0x300 <= ord(c) < 0x370).casefold()  # Cafe with and without its accent


def _rough(text: str) -> bytes:
    """What looks the same is the same here, and more than that. This one is quick."""
    return (text if text.isascii() else _flat(text)).encode("utf-8", "replace").translate(_SMALL, _LEFT_OUT)


@lru_cache(maxsize=100_000)
def look(text: str) -> str:
    """The same for all that is most likely one name: Seri Melur Sdn Bhd and SERI MELUR SDN. BHD., KS-007 and ks 7, 012-345 6789 and 123456789,
    out of which Excel took the nought. A+ is not A, 1-12 is not 11-2, 6' is not 6", and of an address for mail each point counts."""
    text = (text.lower() if text.isascii() else _flat(text)).strip()
    if "@" in text:
        return text
    if re.fullmatch(r"\+?[\d\s()/-]{9,}", text) and len(digits := re.sub(r"\D", "", text)) > 8:
        return text[: text[0] == "+"] + (digits.lstrip("0") or "0")
    text = re.sub(r"(?<![\d.,])0+(?=\d)", "", text)
    text = re.sub(r"(?<=\d)[\s_-]+(?=\d)", "-", re.sub(r"(?<=\d)(['\"])(?!\w)", lambda m: "\u2032" if m[1] == "'" else "\u2033", text))
    return re.sub(r"[\s_'\"()]+|(?<!\d)[.,]|[.,](?!\d)|(?<=\w)-(?=[^\W\d])|(?<=[^\W\d])-(?=\w)", "", text)


# -- codes -----------------------------------------------------------------------------------


@lru_cache(maxsize=100_000)
def _steps(text: str) -> tuple[Any, ...]:
    return tuple(int(p) if i % 2 else p.casefold().strip(" -_./#") for i, p in enumerate(re.split(r"([0-9]{1,18})", text)))


def by_steps(a: str, b: str) -> int:
    """The order of codes: W9 comes before W10. Only the same text is equal."""
    x, y = _steps(a), _steps(b)
    return (a > b) - (a < b) if x == y else (x > y) - (x < y)


def _form(text: str) -> str:
    """A pattern for all texts that look like this one: the same words, and as many digits."""
    return re.sub(r"(\d+)|\D+", lambda m: rf"\d{{{len(m[1])}}}" if m[1] else re.escape(m[0]), text)


def numbered(words: Sequence[str]) -> bool:
    """Are these the numbers of items? 1.10 comes after 1.9 there and is not 1.1, and as a number it would be.

    They are when one of them has three parts, and when 1.1, 1.2 and 1.10 all stand there. With 1.7 and 1.10 nobody can know it: those are taken
    for items when there is nothing like 1.05 or 1.50, for a sum of items is refused, and that two of them became one number is seen by nobody."""
    if not any("." in w for w in words) or not all(map(_ITEM.fullmatch, words)):
        return False
    some: dict[str, set[str]] = {}
    for word in words:
        whole, point, rest = word.partition(".")
        some.setdefault(whole, set()).update([rest] if point else ())
    every = set().union(*some.values())
    if any("." in rest for rest in every) or any({"1", "2", "10"} <= rests for rests in some.values()):
        return True
    return bool(every & {"10", "20", "30"}) and any(len(rest) == 1 for rest in every) and all(int(rest) <= 30 for rest in every) and all(int(whole) < 100 for whole in some)


def _counted(words: Sequence[str], forms: Sequence[str]) -> set[str]:
    """What stands before the number when all of these are counted: W9, 9:30, 1.2.10, v1.10. No word at all is a blank here."""
    begin = re.split(r"\d", words[0], maxsplit=1)[0]
    if any("." in w for w in forms) and not _is_money(begin) and all(w.startswith(begin) for w in words):
        rest = [w[len(begin) :] for w in words]
        if numbered(rest) or begin.strip(" .").lower() in _VERSION and all(map(_ITEM.fullmatch, rest)):
            return {begin.strip() or " "}
    if not all(hits := [_COUNTED.fullmatch(w) for w in forms]):
        return set()
    signs = {hit[1] or " " for hit in hits if hit}
    noughts = any(re.match(r"\D+0\d", w) for w in forms)  # RM-001 is no money
    return signs if noughts or not any(map(_is_money, signs)) else set()


# -- amounts ---------------------------------------------------------------------------------


def _letters(text: str) -> bool:
    return text.isalpha() or any(map(str.isalpha, text))


@lru_cache(maxsize=1_000)
def _is_money(sign: str) -> bool:
    return sign.strip(" .-/").upper() in _MONEY or any(unicodedata.category(c) == "Sc" for c in sign)


_NINES = {n: "9" for n in range(ord("1"), ord("9"))}  # RM 1,200 and RM 5,900 are one form of text, and a nought stays a nought
_DIGIT = re.compile(r"\d")


def _form_of(text: str) -> str:
    return text.translate(_NINES)


@lru_cache(maxsize=10_000)
def _spans(form: str) -> tuple[str, int, int, str] | None:
    """What stands before the number, where that begins and ends, and what stands behind it."""
    if len(form) > 60 or not (hit := _AMOUNT.fullmatch(form)):
        return None
    before, digits, behind = hit[1], hit[2], hit[3] or ""
    if digits[-1] == "," and form[-2:] == ",-":  # Rp 50.000,-
        digits, behind = digits[:-1], ",-"
    return (before, hit.start(2), hit.start(2) + len(digits), behind) if _PLAIN.fullmatch(digits) or _COMMA.fullmatch(digits) else None


@lru_cache(maxsize=10_000)
def _is_amount(form: str) -> bool:
    """None are the codes: W9, W 1234 A, RM-001, 3A, 2nd, 201912345K."""
    if not (found := _spans(form)):
        return False
    before, digits, behind = found[0], form[found[1] : found[2]], found[3]
    if digits.isdigit():
        if (_letters(before) and not _is_money(before) or before == "#") and len(behind) < 2 or before and digits[0] == "0" and len(digits) > 1:
            return False
        if behind.lower() in {"st", "nd", "rd", "th"} or _TAGGED.fullmatch(form) and (behind.lower() not in _LETTERS_FOR_UNITS or len(digits) > 6):
            return False
    return True


def parts_of(text: str) -> tuple[str, str, str] | None:
    """What stands before the number, the number, and what stands behind it."""
    if not _DIGIT.search(text) or not (found := _spans(_form_of(text := " ".join(text.split())))):
        return None
    return found[0], text[found[1] : found[2]], found[3]


def _amount(text: str) -> tuple[str, str, str] | None:
    """The parts of an amount, or None for a code."""
    return parts_of(text) if _is_amount(_form_of(" ".join(text.split()))) else None


def _amounts(words: Iterable[str]) -> dict[str, tuple[str, str, str]]:
    """Those of these words that are amounts, in parts. Where 3A is a code, 4D is one too."""
    found: dict[str, tuple[str, str, str]] = {}
    others, tags, coded = [], [], False
    for word in words:
        parts = parts_of(word)
        if parts is None:
            continue
        tagged = len(parts[2]) == 1 and not parts[0] and _TAGGED.fullmatch(word)
        if tagged:
            tags.append(word)
        if _is_amount(_form_of(" ".join(word.split()))):
            found[word] = parts
        else:
            coded = coded or bool(tagged)
            others.append((word, parts))
    if coded:
        for word in tags:
            found.pop(word, None)
    if names := {a for a, _, _ in found.values() if _letters(a) and not _is_money(a)}:  # Size 4.5, and so is Size 10
        found |= {word: parts for word, parts in others if parts[0] in names}
    return found


@dataclass(frozen=True)
class _Worth:
    """An amount: 1,200.00 and 1.200,00 and 1200 are one number."""

    number: tuple[str, str, bool]
    unit: str

    def like(self, other: _Worth) -> bool:
        """The same unit, or one of them has none. But 1.5k is not 1.5."""
        return self.unit == other.unit or not (self.unit and other.unit) and not _ANOTHER.fullmatch(self.unit or other.unit)


def worth(text: str, parts: tuple[str, str, str] | None) -> _Worth | None:
    if parts is None:
        digits = "" if (value := number(text)) is None else f"{value:.15g}"  # 6e3
        return worth(digits, ("", digits, "")) if digits and "e" not in digits else None
    before, digits, behind = parts
    if digits.count(".") == 1 and "," not in digits and (digits[0] == "0" or not _is_money(before)):
        whole, _, less = digits.partition(".")  # 0.500 kg
    else:
        whole, less = re.fullmatch(r"(.*?)(?:[.,](\d{0,2}))?", digits).groups()  # type: ignore[union-attr]
    value = (re.sub(r"[.,]", "", whole).lstrip("0"), (less or "").rstrip("0"), any(c in (text[:-2] if text.endswith(_NO_CENTS) else text) for c in "(-"))
    return _Worth(value, (before + ("" if behind in _NO_CENTS else behind)).casefold().replace(".", ""))


# -- what a column holds ------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    """What stands in a column, or in what a query makes of one, for whoever puts it in order, compares it or calculates with it."""

    what: str  # number, words, codes (ranked by the number in them), amounts, days, both (a number here and text there)
    say: str = ""  # what it is, and what to write instead
    itself: bool = True  # the column as it stands, and nothing made from it: only then does SQLite know how its codes are ranked
    like: str = ""  # a pattern: compared as text, it is right only with a text of this form. '2026-7-1' comes after '2026-07-15'
    eg: str = ""
    sure: bool = False  # amounts, all of them in one unit. A text that is made from one is no better than the amount as it stands
    once: bool = False  # each of its amounts is another number, so none stands there in two ways
    mixed: bool = False  # two columns in one, that write an amount or a day each in its way
    steps: bool = False  # in the order of the numbers in it: Shop 9, and then Shop 10
    orders: tuple[str, ...] = ()  # how its days can be read
    sql: str = ""  # "who", or LOWER("who")
    table: str = ""
    blank: int = field(default=0, compare=False)  # cells without a value
    filled: int = field(default=0, compare=False)  # and with one
    texts: Sequence[str] = field(default=(), compare=False, repr=False)  # as they stand there. None of them: that is not known
    part: bool = False  # and there may be others

    @property
    def where(self) -> str:
        return f"{self.sql} in {self.table}" if self.table else self.sql

    def as_there(self, text: str) -> str:
        """This day, month or time as it would stand here, or ''."""
        there = {len(t) for t in self.cells}
        said = [day for order in (*FIRST, "ym", "hm") if (day := iso(text, order)) and re.fullmatch(self.like, day) and (order == "hm" or len(day) in there)]
        return " or ".join(map(repr, dict.fromkeys(said)))

    @property
    def in_steps(self) -> bool:
        """SQLite goes by the numbers in it, and not by its letters."""
        return self.steps and self.itself

    def fits(self, text: str, steps: bool) -> bool:
        """Is this column ranked right beside this text? By letters only when it has the same form, and by the numbers in it also with other numbers: KS-9, KS-1200."""
        like = re.sub(r"\\d\{\d+\}", r"\\d+", self.like) if steps else self.like
        return not like or re.fullmatch(like, text) is not None

    @cached_property
    def as_iso(self) -> bool:
        """Its days are all 2026-01-31, and only something else stands between them."""
        return self.what == "days" and all(ISO.fullmatch(t) or not any(iso(t, order) for order in self.orders) for t in self.cells)

    @property
    def wordy(self) -> bool:
        """No amounts, days or times. "none" and "TBC" may be the answer here, and stand for no value everywhere else."""
        return self.what in {"words", "codes"} and self.like not in {like for _, like in _IN_ORDER}

    @cached_property
    def cells(self) -> frozenset[str]:
        return frozenset(self.texts)

    @cached_property
    def items(self) -> bool:
        """The numbers of items or versions stand here, and 1.10 is not 1.1."""
        return self.what == "codes" and any("." in t for t in self.cells)

    @cached_property
    def rough(self) -> dict[Any, list[str]]:
        return _by(self.cells, lambda text: [_rough(text)])

    def looks_like(self, text: str) -> list[str]:
        """The texts in here that look like this one, itself included."""
        some = self.rough.get(_rough(text), [])
        return [t for t in some if look(t) == look(text)] if some and some != [text] else some

    @cached_property
    def names(self) -> list[list[str]]:
        """The names that stand there in two ways, or in more."""
        return [some for many in self.rough.values() if len(many) > 1 for some in _by(many, lambda text: [look(text)]).values() if len(some) > 1]

    @cached_property
    def amounts(self) -> dict[str, tuple[str, str, str]]:
        return _amounts(self.cells)

    @cached_property
    def worth(self) -> dict[Any, list[tuple[str, Any]]]:
        """The texts by the amount or the day in them, and what each of them is worth."""
        out: dict[Any, list[tuple[str, Any]]] = {}
        for text in self.cells:
            days = [(order, day) for order in self.orders if (day := iso(text, order))]
            for day in days:
                out.setdefault(day, []).append((text, None))
            if not days and (text in self.amounts or "e" in text.lower()) and (found := worth(text, self.amounts.get(text))):
                out.setdefault(found.number, []).append((text, found))
        return out

    def also(self, text: str) -> list[str]:
        """The texts in here that are one amount or one day with this one, and written in another way."""
        if self.items:
            return []
        found = [t for order in self.orders if (day := iso(text, order)) for t, _ in self.worth.get((order, day), [])]
        if not found:
            parts = parts_of(text)
            name = parts[0] if parts and _letters(parts[0]) and not _is_money(parts[0]) else ""
            if name and _amount(text) and name not in self.units:  # R1,200.00 is an amount, and so is R1200 beside it
                return sorted(t for t in self.cells if t != text and (p := parts_of(t)) and p[0] == name and worth(t, p) == worth(text, parts))
            mine = worth(text, parts if _amount(text) or name in self.units else None)
            found = [t for t, w in self.worth.get(mine.number, []) if mine.like(w)] if mine else []
        return sorted({t for t in found if t != text})

    @cached_property
    def units(self) -> set[str]:
        """What stands before the amounts here and is no money: with R 1,000.00 among them, R1000 is an amount too."""
        return {a for a, _, _ in self.amounts.values() if _letters(a) and not _is_money(a)}

    @cached_property
    def twice(self) -> bool:
        """One amount or day stands there in two ways, and is two for GROUP BY, DISTINCT and =."""
        return self.mixed or not self.once and self.what in {"amounts", "days"} and any(self.also(t) for some in self.worth.values() if len(some) > 1 for t, _ in some)


def _by(texts: Iterable[str], keys: Callable[[str], Iterable[Any]]) -> dict[Any, list[str]]:
    out: dict[Any, list[str]] = {}
    for text in texts:
        for key in keys(text):
            out.setdefault(key, []).append(text)
    return out


NUMBER = Kind("number")
MANY = 20_000  # texts in one column. So many are no names
ROWS_IN_STEPS = 50_000  # more rows than that take too long to be put in an order that is not SQLite's own


def quoted(text: str) -> str:
    """A text as SQL writes it."""
    return "'{}'".format(text.replace("'", "''"))


def alike(kind: Kind) -> str:
    """What to know about a column in which one name stands in two ways, or ''."""
    if kind.what == "days":  # what is a day has its own rules
        kind = replace(kind, texts=[t for t in kind.texts if not any(iso(t, order) for order in kind.orders)])
    if len(kind.texts) > MANY or not kind.names:
        return ""
    more = f", and {len(kind.names) - 1} more like them" if len(kind.names) > 1 else ""
    one, other = min(sorted(some)[:2] for some in kind.names)
    return f"{kind.where}: {quoted(one)} and {quoted(other)} look like one{more}, but are two for GROUP BY, DISTINCT and =. To take them as one, show MIN({kind.sql}) and GROUP BY same({kind.sql})"


def _dated(text: Kind, cells: list[str]) -> Kind | None:
    """Days, when a quarter of the cells hold one, and months or times, when half of them do. The others are COD, "closed", or a day that there is not."""
    words, here, sql = list(text.texts), text.where, text.sql
    for form, order in ((_NO_YEAR, "dmy"), (_NO_YEAR_US, "mdy")):
        hits = [form.fullmatch(w) for w in words] if form.fullmatch(words[0]) else [None]
        if all(hit and hit["m"].lower() in _MONTHS and 0 < int(hit["d"]) < 32 for hit in hits) and (order == "dmy" or any(len(hit["d"]) == 1 for hit in hits if hit)):
            year = today().year
            say = f"{here} holds days without a year, for example {words[0]!r}. To rank or compare them, put the year behind each: {order}({sql} || ' {year}') gives {iso(f'{words[0]} {year}', order)}"
            return replace(text, what="days", say=say)
    if all(map(_SMALL_STEPS.fullmatch, words)):
        return None  # 1.2.10 and 1.3.11 are items or versions. A day has a nought somewhere, or a number over 12
    some = words[:: len(words) // 60 + 1]
    for orders in (tuple(FIRST), ("hm",), ("ym",)):
        if 8 * sum(any(iso(w, order) for order in orders) for w in some) < len(some):
            continue
        read = {order: {w for w in words if iso(w, order)} for order in orders}
        found = set().union(*read.values())
        days = orders[0] == "dmy"
        if not found or (4 if days else 2) * sum(1 for c in cells if c in found or days and LIKE_A_DAY.fullmatch(c)) < len(cells):
            continue
        whole = len(found) == len(words)
        if whole and any(all(map(form.fullmatch, words)) for form, _ in _IN_ORDER):
            continue  # in order as they are
        if orders == ("hm",) and whole and all(map(_HOURS.fullmatch, words)) and len({iso(w, "hm") for w in words}) == len(words):
            continue  # 9:30 and 10:15 go by their steps
        if orders == ("ym",) and not any(any(map(str.isdigit, w)) for w in found) and not (whole and len(words) > 2):
            continue  # May and June may be two people
        if orders == ("ym",) and 4 * sum(1 for c in cells if c not in found and _HOUSE.fullmatch(c)) > len(cells):
            continue  # beside 1200-07 and 5-01 the code 2000-07 is no month
        most = max(map(len, read.values()))
        fits = [order for order in orders if len(read[order]) == most]
        if 5 * most < 4 * len(found):
            return replace(text, what="days", orders=orders, say=f"{here} holds days as text, for example {words[0]!r}. To rank, compare or calculate, make 2026-01-31 of each first: no one order reads them all")
        fits = ["ymd"] if all(map(ISO.fullmatch, found)) else fits
        odd = [w for w in words if w not in read[fits[0]]]
        eg = next((w for w in words if w in read[fits[0]] and not ISO.fullmatch(w)), "") or next(w for w in words if w in read[fits[0]])
        use = " or ".join(f"{order}({sql}{', NULL' if odd else ''})" + (f" if {FIRST[order]} comes first" if len(fits) > 1 else "") for order in fits)
        none = f", and {sum(1 for c in cells if c in set(odd))} of {len(cells)} cells hold none, for example {odd[0][:40]!r}" if odd else ""
        gives = (f", which gives {iso(eg, fits[0])}" + (" and nothing for those" if odd else "")) if len(fits) == 1 else ""
        return replace(text, what="days", orders=tuple(fits), say=f"{here} holds {_NOUN[fits[0]]}s as text, for example {eg!r}{none}. To rank, compare or calculate, use {use}{gives}")
    return None


def _number_of(sql: str, words: list[str], parts: Iterable[str], real: str = "REAL", points: bool = False) -> tuple[str, list[float | int]]:
    """The SQL that gets the number out of all of these texts, tried on one of each form, and these numbers. Or '' and none. ``points`` stand for thousands."""
    takes = [(part, "") for part in sorted({p for p in parts if p}, key=lambda p: (-len(p), p))]
    if len(takes) > 4:
        return "", []

    def without(word: str, some: list[tuple[str, str]]) -> str:
        for old, new in some:
            word = word.replace(old, new)
        return word.strip()

    forms = {_form_of(w): w for w in reversed(words)}.values()
    for more in ([], [(".", ""), (",", ".")])[points:]:  # 1,234.50, and then 1.234,50
        rest = [without(word, takes) for word in forms]
        if more and any(not _POINTS.search(word) or "," in word and plain(word) is not None for word in rest):  # 1,234 may be either
            continue
        if any(plain(without(word, more)) is None for word in rest):
            continue
        out = sql
        for old, new in (*takes, *more):
            out = "REPLACE({}, '{}', '{}')".format(out, old.replace("'", "''"), new)
        read = [without(word, [*takes, *more]) for word in words]
        return f"CAST({out} AS {real})", [float(w.replace(",", "")) if w[0].isdigit() and w[-1].isdigit() else plain(w) or 0 for w in read]
    return "", []


def thousands(digits: Iterable[str]) -> str:
    """"all" when each number is written like 15.000, which may be fifteen or fifteen thousand, "some" when 900 stands beside it, and ""."""
    digits = list(digits)
    pointed = [d for d in digits if "." in d]
    if not pointed or not all(map(_THREE.fullmatch, pointed)) or any("," in d for d in digits):
        return ""
    return "all" if len(pointed) == len(digits) else "some"


def _words(here: str, sql: str, words: Sequence[str]) -> str:
    if any(READ.fullmatch(w) for w in words[:MANY]):
        return f"{here} is text, for example {words[0][:40]!r}. It cannot be calculated with or compared with a number as it is. If it holds numbers, use CAST({sql} AS REAL)"
    some = f"There is {', '.join(repr(w[:40]) for w in sorted(words))}" if len(words) < 6 else f"There is, for example, {words[0][:40]!r}"
    return f"{here} is text and holds no numbers, so it cannot be calculated with or compared with one. {some}"


def kind_of(sql: str, table: str, cells: list[str], itself: bool = True, codes: bool = False) -> Kind | None:
    """What a column of text holds, or what a query makes of one. ``sql`` is how a query names it: "who". ``cells`` are those with something in them.
    ``codes``: whatever they look like, they are held beside codes."""
    if not (words := list(dict.fromkeys(cells))):
        return None
    text = Kind("words", itself=itself, sql=sql, table=table, texts=words, filled=len(cells))
    here = text.where
    text = replace(text, say=_words(here, sql, words), eg=f"{here} is compared as text, and right only with a text of the same form, such as {words[0][:40]!r}")
    if dated := _dated(text, cells):
        return dated
    forms = list({_form_of(w): w for w in reversed(words)}.values())  # one text of each form, and what holds for these holds for all
    for form, like in _IN_ORDER:
        if all(map(form.fullmatch, forms)):
            return replace(text, like=like)
    few = itself and len(cells) <= ROWS_IN_STEPS
    if all(map(str.isdecimal, forms)) and len(set(map(len, forms))) == 1:
        return replace(text, like=rf"\d{{{len(words[0])}}}", steps=few)
    amounts = _amounts(words)
    if any(map(_CODE.fullmatch, forms)) and not any(w in amounts and not w.isdigit() for w in forms if not _CODE.fullmatch(w)):
        return text  # 00123 and 900 are codes; 007 and 1,200.50 are not
    if signs := {" "} if codes else _counted(words, forms):
        alike: dict[str, set[str]] = {}
        for word in forms:
            alike.setdefault(re.sub(r"\d+", "0", re.sub(r"[ ._/#-]+", "", word.casefold())), set()).add(_form(word))
        times = all(map(_HOURS.fullmatch, forms))
        if not times and len(alike) < 20 and all(len(one) == 1 for one in alike.values()):
            return replace(text, like="|".join(sorted(form for one in alike.values() for form in one)), steps=few)
        points = any("." in w for w in forms)
        out, _ = _number_of(sql, words, list(signs), "INTEGER") if len(signs) == 1 and signs != {" "} and not points else ("", [])
        begins = "|".join(sorted({re.escape(re.split(r"\d", word, maxsplit=1)[0]) for word in forms}))  # 'R 85' is not 'R85'
        made = f"what is made from it, also its MAX under another name, goes by letters: use {out or (f'hm({sql})' if times else f'{sql} COLLATE by_steps')}"
        say = f"{here} holds codes, for example {words[0]!r}. ORDER BY, MIN, MAX and a comparison with another code go by the number in them when the column itself stands there. {made[0].upper()}{made[1:]}"
        if signs == {" "} and points and not any(w.count(".") > 1 or ":" in w for w in forms):
            eg = next((w for w in words if "." in w and w[-1] == "0"), words[0])
            say = f"{here} holds {eg!r}: the number of an item, or an amount? For amounts use CAST({sql} AS REAL). Items are put in order by the column itself, and {made}"
        return replace(
            text,
            what="codes",
            say=say,
            like=rf"(?:{begins})\d[\d:.]*",
        )
    amounts |= {w: ("", w, "") for w in words if w not in amounts and "e" in w.lower() and number(w) is not None}  # 6e3
    digits = [w for w in forms if _DIGIT.search(w)]
    steps = few and not any(re.search(r"\d[.,]\d", w) for w in digits)
    houses = steps and all(map(_HOUSE.fullmatch, forms)) and all(map(str.isdecimal, amounts)) and len(amounts) < len(words)  # 1, 2, 3, 3A
    if houses or 2 * sum(1 for c in cells if c in amounts) < len(cells):
        return replace(text, steps=steps and 2 * sum(1 for w in words if _DIGIT.search(w)) >= len(words))
    odd = next((w for w in words if number(w) is None), words[0])
    pairs = {(a, b) for a, _, b in amounts.values()}
    units, parts = {(a.casefold().strip(". "), b.casefold().strip(". ")) for a, b in pairs}, [p for pair in pairs for p in pair]
    money = all(not a or _is_money(a) for a, _ in pairs)
    doubt = thousands({_form_of(d) for _, d, _ in amounts.values()})
    points = bool(doubt) and any(a for a, _ in units) and money and not {a.upper() for a, _ in units} & _THOUSANDTHS  # Rp 15.000
    out, values = _number_of(sql, words, parts, points=points) if len(amounts) == len(words) else ("", [])
    if not out or len(units - {("", "")}) > 1 or ("", "") in units and any(_ANOTHER.fullmatch(a + b) for a, b in units):
        two = [next(w for w in amounts if tuple(p.casefold().strip(". ") for p in amounts[w][::2]) == u) for u in sorted(units)[-2:]]
        more = f" and {two[0] if two[0] != odd else two[1]!r}" if len(units) > 1 else ""
        return replace(
            text,
            what="amounts",
            say=f"{here} holds amounts as text that are not all written alike, for example {odd!r}{more}. Do not rank, compare or add up different "
            "units. Take one unit with WHERE, take its words out with REPLACE, and make a number of the rest with CAST(... AS REAL). "
            f"A list in the order of the texts as they stand: ORDER BY {sql} COLLATE by_steps",
        )
    if doubt == "some" and not points and (other := _number_of(sql, words, parts, points=True)[0]):
        eg = next(w for w in words if "." in amounts[w][1])
        whole = amounts[eg][1]
        return replace(text, what="amounts", sure=money, say=f"{here}: is {eg!r} {float(whole):.15g}, or {whole.replace('.', ',')}? For the first use {out}, and for the second {other}")
    some = ", when those without a unit have the same one" if len(units) > 1 else ""
    less = next((w for w in words if w.endswith(("-", ")")) and not w.endswith(_NO_CENTS)), "")
    less = f", where {less!r} is negative" if less else ""
    once = len(set(values)) == len(words)
    if not once:
        first = {value: word for word, value in zip(reversed(words), reversed(values), strict=True)}
        less += next(f". {first[v]!r} and {w!r} are one amount, but two texts for GROUP BY, DISTINCT and =" for w, v in zip(words, values, strict=True) if first[v] != w)
    if all(map(_LESS_OR_CODE.fullmatch, forms)):  # PEN-10
        less, money = f"{less}. If {words[0]!r} is a code and no amount, take {sql} COLLATE by_steps to rank it", False
    return replace(text, what="amounts", say=f"{here} holds amounts as text, for example {odd!r}. To rank, compare or calculate, use the number{some}: {out}{less}", sure=money, once=once)


# -- a value is read, or it is said that it cannot be -----------------------------------------


def clean_first(what: str, value: str) -> str:
    return (
        f"{what} met a value that is not a number: {value[:40]!r}. "
        "Take the text out first, for example CAST(REPLACE(x, 'RM', '') AS REAL), or leave those rows out with a condition in WHERE that stands before it"
    )


_CONVERSION = re.compile(r"%[-+ 0#,!]*(\*|\d+)?(?:\.(\*|\d+))?l{0,2}([a-zA-Z%])")


def functions(problems: list[str], longest: int) -> dict[str, Callable[..., Any]]:
    """The functions that take the place of SQLite's own, and those that it does not have. What they cannot read is written into ``problems``."""
    side = sqlite3.connect(":memory:")
    side.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, longest)

    def stop(why: str) -> ValueError:
        problems.append(why)
        return ValueError(why)

    def ask(name: str, values: Sequence[Any]) -> Any:
        return side.execute(f"SELECT {name}({', '.join('?' * len(values))})", values).fetchone()[0]

    def printf(*values: Any) -> Any:
        given, at = list(values), 1
        for wide, places, letter in _CONVERSION.findall(values[0]) if values and isinstance(values[0], str) else ():
            at += (wide == "*") + (places == "*")
            if letter == "%" or at >= len(given):
                continue
            if letter in "diufeEgGxXo" and isinstance(given[at], str) and plain(given[at]) is None:
                raise stop(clean_first("printf", given[at]))
            if letter in "sqQwz" and isinstance(given[at], float):
                given[at] = written(given[at])
            at += 1
        out = ask("printf", given)
        if out is None and values and values[0] is not None:
            raise stop("a text made by printf is too long")
        return out

    def day(name: str) -> Callable[..., Any]:
        at = 1 if name == "strftime" else 0

        def one(*values: Any) -> Any:
            out = ask(name, values)
            if out is None and len(values) > at and isinstance(values[at], str) and values[at].strip():
                raise stop(f"{name} cannot read {values[at][:40]!r}. dmy(x) gives 2026-01-31 for 31/01/2026, mdy(x) for 01/31/2026, and {name} reads that. dmy(x, NULL) gives nothing for what is no day")
            return out

        return one

    def ordered(order: str) -> Callable[..., Any]:
        def one(value: Any, *other: Any) -> Any:
            text = "" if value is None else str(value).strip()
            if not text or MISSING.fullmatch(text):
                return None
            if (out := iso(text, order)) is None:
                if other:
                    return other[0]
                others = "".join(f", but {way}(x) does" for way in FIRST if order in FIRST and iso(text, way))
                raise stop(f"{order}(x) cannot read {text[:40]!r}{others}. {order}(x, NULL) gives nothing for what it cannot read")
            return out

        return one

    def same(value: Any) -> Any:
        return None if value is None else look(written(value))

    def cast(value: Any, kind: str) -> Any:
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        if any(word in kind.upper() for word in ("CHAR", "CLOB", "TEXT")):
            return None if value is None else written(value)
        if isinstance(value, str):
            if not value.strip() or MISSING.fullmatch(value.strip()):
                return None
            if (found := plain(value)) is None:
                if ISO.fullmatch(value.strip()):
                    raise stop(f"a day is no number, and SQLite has no type for days: {value[:40]!r} is compared and sorted as the text that it is")
                raise stop(clean_first("CAST", value))
            value = found
        if value is None or not abs(value) < 2**63:
            return value
        kind = kind.upper()
        if "INT" in kind:
            return int(value)
        if any(word in kind for word in ("REAL", "FLOA", "DOUB")) or value != int(value):
            return float(value)
        return int(value)

    out: dict[str, Callable[..., Any]] = {name: day(name) for name in ("date", "time", "datetime", "julianday", "unixepoch", "strftime")}
    return out | {"printf": printf, "format": printf, "cast_": cast, "same": same} | {order: ordered(order) for order in _NOUN}


def casts(sql: str) -> str:
    """The same query with ``cast`` of ``functions`` in the place of each CAST. All other words stay as they are."""
    try:
        tokens = sqlglot.tokenize(sql, read="sqlite")
    except sqlglot.errors.SqlglotError:
        return sql  # SQLite says what is wrong with it
    kinds, depth = sqlglot.TokenType, 0
    begun: list[tuple[int, int]] = []  # (how deep, where CAST stands)
    types: dict[int, tuple[int, int]] = {}  # where CAST stands -> where its last AS stands
    edits: list[tuple[int, int, str]] = []
    for before, token in zip([None, *tokens], tokens, strict=False):
        if token.token_type == kinds.L_PAREN:
            depth += 1
            if before is not None and before.token_type not in (kinds.STRING, kinds.IDENTIFIER) and before.text.upper() == "CAST":
                begun.append((depth, before.start))
        elif token.token_type == kinds.ALIAS and begun and begun[-1][0] == depth:
            types[begun[-1][1]] = (token.start, token.end + 1)
        elif token.token_type == kinds.R_PAREN:
            if begun and begun[-1][0] == depth:
                at = begun.pop()[1]
                start, end = types.get(at, (token.start, token.start))
                kind = " ".join(sql[end : token.start].split())
                if kind and "'" not in kind and "BLOB" not in kind.upper():
                    edits += [(at, at + 4, "cast_"), (start, token.start, f",/*AS*/'{kind}'")]
            depth -= 1
    for start, end, new in sorted(edits, reverse=True):
        sql = sql[:start] + new + sql[end:]
    return sql


def as_written(name: str) -> str:
    """The name of a column that nobody gave one: the words of the query, as they were before ``casts``."""
    return re.sub(r"\bcast_\(", "CAST(", re.sub(r",/\*AS\*/'([^']*)'", r"AS \1", name))
