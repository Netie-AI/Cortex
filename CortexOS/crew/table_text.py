"""Text in a table: what it holds, and no wrong figure out of it without a word.

SQLite never complains about text. It puts 'RM 900' above 'RM 1,200' and '31/01/2026' above
'05/12/2026', takes '1,200' for 1 and 'USD 800' for 0 in a calculation, reads '1,200.00' as 1
in a CAST, and gives nothing for julianday('31/01/2026'). Each of these is a figure that looks
right. So for ``table_calc``:

- ``kind_of`` says what a column of text holds: words, codes, amounts or days.
- ``Check`` goes through a query scope by scope and stops what would rank, compare or calculate
  with such a text. What is said then holds the SQL that does it right.
- ``casts`` and ``functions``: CAST, printf and the functions for days read a value or say that
  they cannot, and ``dmy``, ``mdy`` and ``ymd`` make 2026-01-31 of a day as people write it.

A wrong total is not found by the one who gets it. A refusal costs one more try.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from typing import Any

import sqlglot
from sqlglot import exp

_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
# What is read as a number once somebody asks for one: also 007, and "- 80" when RM was taken out of "-RM 80".
_PLAIN = re.compile(r"[+-]?\s*(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_CODE = re.compile(r"\+?0\d+|\+\d{8,}|\d{16,}")  # 00123, a telephone number, a long id
# What people type when there is no number, or no day.
MISSING = re.compile(r"[-\u2010-\u2015\u2212]+|\.+|\?+|#?n\.?/?a\.?|nil|null|none|tbc|tba", re.IGNORECASE)
# A number with one short word or sign before or behind it: RM 1,200, S$5, (300), 12%, 80 kg, 1.234,50, 300-.
_AMOUNT = re.compile(r"\(?\s*[+-]?\s*([^\d\s()+-]{0,6})\s*[+-]?\s*(\d[\d.,]*)\s*([^\d\s()+-][^\d\s()]{0,7})?\s*-?\)?")
_COMMA = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+")
_POINTS = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?(?![\d.,])")  # each point stands for thousands
_SQLITE = re.compile(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*")  # a text that SQLite takes for a number when it stands beside one
# Q4, KS-00011, Shop 12, and what is counted in steps: 9:30, 1.2.10.
_COUNTED = re.compile(r"([^\d\s()+-][^\d\s()]{0,5})[ ]?\d+|\d{1,3}(?::\d\d){1,2}|\d+(?:\.\d+){2,}")
ISO = re.compile(r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z?)?")
_DAY = re.compile(r"(\w+)[\s/.,-]+(\w+)[\s/.,-]+(\d+)(?:[\sT,]+(\d{1,2}):(\d\d)(?::(\d\d))?(?:\s*([AaPp])\.?[Mm]\.?)?)?")
_MONTHS = {name.lower(): n for names in (calendar.month_name, calendar.month_abbr) for n, name in enumerate(names) if n}
# The currencies of ISO 4217, and how people write some of them. Other letters before a whole number make a code: Q1, KS-00011.
_MONEY = frozenset(
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE "
    "CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS "
    "KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR "
    "PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD "
    "TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG RM RMB RP RS TK KR FR FT".split()
)


def number(text: str) -> float | None:
    """A plain number, or None. Codes such as 00123, telephone numbers and 20-digit ids stay text."""
    raw = text.strip()
    if not _NUMBER.fullmatch(raw) or _CODE.fullmatch(raw) or len(re.sub(r"\D", "", raw.split(".")[0])) > 15:
        return None
    return float(raw.replace(",", ""))


def plain(text: str) -> float | int | None:
    """The number that a text is, for who asked for one: 007 is 7, and what bookkeepers write as (300) or 300- is -300. '1,5' and '80 kg' are none."""
    raw = text.strip()
    if less := raw[:1] == "(" and raw[-1:] == ")" or raw[-1:] == "-":
        raw = raw[raw[0] == "(" : -1].strip()
    if not _PLAIN.fullmatch(raw) or less and raw[0] in "+-":
        return None
    raw = re.sub(r"[\s,]", "", raw)
    found = int(raw) if raw.lstrip("+-").isdigit() else float(raw)
    return -found if less else found


def iso(text: str, order: str) -> str | None:
    """2026-01-31 for 31/01/2026 or 31 Jan 26 read as ``dmy``, ``mdy`` or ``ymd``. None when that is no day."""
    raw = text.strip()
    if ISO.fullmatch(raw):
        return raw
    if not (hit := _DAY.fullmatch(raw)):
        return None
    part = dict(zip(order, hit.groups()[:3], strict=True))
    month = _MONTHS.get(part["m"].lower(), int(part["m"]) if part["m"].isdecimal() else 0)
    if not part["d"].isdecimal() or not part["y"].isdecimal() or len(part["y"]) not in (2, 4):
        return None
    year = int(part["y"]) if len(part["y"]) == 4 else 2000 + int(part["y"]) - (100 if int(part["y"]) > 69 else 0)
    hour, minute, second, half = hit.groups()[3:]
    try:
        day = date(year, month, int(part["d"])).isoformat()
    except ValueError:
        return None
    if hour is None:
        return day
    at = int(hour) % 12 + (12 if half in ("P", "p") else 0) if half else int(hour)
    return f"{day} {at:02}:{minute}" + (f":{second}" if second else "") if at < 24 else None


# -- what a column holds ------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    """What stands in a column, for whoever puts it in order, compares it or calculates with it."""

    what: str  # number, words, codes (ranked by the number in them), amounts, days, both (a number here and text there)
    say: str = ""  # what it is, and what to write instead
    itself: bool = True  # the column as it stands, and nothing made from it: only then does SQLite know how its codes are ranked
    like: str = ""  # a pattern: compared as text, it is right only with a text of this form. '2026-7-1' comes after '2026-07-15'
    eg: str = ""


NUMBER = Kind("number")


@lru_cache(maxsize=100_000)
def _steps(text: str) -> tuple[Any, ...]:
    return tuple(int(p) if i % 2 else p.casefold().strip() for i, p in enumerate(re.split(r"([0-9]{1,18})", text)))


def by_steps(a: str, b: str) -> int:
    """The order of codes: W9 comes before W10. Only the same text is equal."""
    x, y = _steps(a), _steps(b)
    return (a > b) - (a < b) if x == y else (x > y) - (x < y)


def _form(text: str) -> str:
    """A pattern for all texts that look like this one: the same words, and as many digits."""
    return re.sub(r"(\d+)|\D+", lambda m: rf"\d{{{len(m[1])}}}" if m[1] else re.escape(m[0]), text)


def _amount(text: str) -> tuple[str, str] | None:
    """What stands before and behind the number, or None when this is no amount."""
    hit = _AMOUNT.fullmatch(text)
    return (hit[1], hit[3] or "") if hit and (_PLAIN.fullmatch(hit[2]) or _COMMA.fullmatch(hit[2])) else None


def _is_money(sign: str) -> bool:
    return sign.strip(".-/").upper() in _MONEY or any(unicodedata.category(c) == "Sc" for c in sign)


def _number_of(column: str, words: list[str], parts: list[str], real: str = "REAL") -> tuple[str, list[float | int]]:
    """The SQL that gets the number out of all of these texts, tried on each of them, and these numbers. Or '' and none."""
    takes = [(part, "") for part in sorted({p for p in parts if p}, key=lambda p: (-len(p), p))]
    if len(takes) > 4:
        return "", []
    for more in ([], [(".", ""), (",", ".")]):  # 1,234.50, and then 1.234,50
        sql, found = f'"{column}"', []
        for old, new in (*takes, *more):
            sql = "REPLACE({}, '{}', '{}')".format(sql, old.replace("'", "''"), new)
        for word in words:
            for old, new in takes:
                word = word.replace(old, new)
            if more and (not _POINTS.search(word) or "," in word and plain(word) is not None):  # 1,234 may be either
                break
            for old, new in more:
                word = word.replace(old, new)
            if (value := plain(word)) is None:
                break
            found.append(value)
        else:
            return f"CAST({sql} AS {real})", found
    return "", []


def kind_of(column: str, table: str, cells: list[str]) -> Kind | None:
    """What a column of text holds. ``cells`` has neither blanks nor what stands for a missing number."""
    words = list(dict.fromkeys(cells))
    if not words:
        return None
    here = f'"{column}" in {table}'
    if all(iso(w, "dmy") or iso(w, "mdy") or iso(w, "ymd") for w in words) and not all(map(ISO.fullmatch, words)):
        fits = [order for order in ("dmy", "mdy", "ymd") if all(iso(w, order) for w in words)]
        ways = {"dmy": "the day", "mdy": "the month", "ymd": "the year"}
        use = " or ".join(f'{order}("{column}")' + (f" if {ways[order]} comes first" if len(fits) > 1 else "") for order in fits)
        odd = next(w for w in words if not ISO.fullmatch(w))
        to = f"use {use}, which gives {iso(odd, fits[0])}" if len(fits) == 1 else f"use {use}" if fits else "make 2026-01-31 of each first: no one order reads them all"
        return Kind("days", f"{here} holds days as text, for example {odd!r}. To rank, compare or calculate, {to}")
    text = Kind("words", _words(here, column, words), eg=f"{here} is compared as text, and right only with a text of the same form, such as {words[0][:40]!r}")
    if all(map(ISO.fullmatch, words)):
        return replace(text, like=r"\d{4}(?:-\d\d(?:-\d\d(?:[ T].*)?)?)?")
    if any(map(_CODE.fullmatch, words)) and not any(_amount(w) and not w.isdigit() for w in words if not _CODE.fullmatch(w)):
        return text  # 00123 and 900 are codes; 007 and 1,200.50 are not
    signs = {hit[1] or "" for w in words if (hit := _COUNTED.fullmatch(w))} if all(map(_COUNTED.fullmatch, words)) else None
    if signs is not None and not any(map(_is_money, signs)):
        forms: dict[str, set[str]] = {}
        for word in words:
            forms.setdefault(re.sub(r"\d+", "0", word.casefold().replace(" ", "")), set()).add(_form(word))
        if len(forms) < 20 and all(len(one) == 1 for one in forms.values()):
            return replace(text, like="|".join(sorted(form for one in forms.values() for form in one)))
        out, _ = _number_of(column, words, list(signs), "INTEGER") if len(signs) == 1 and signs != {""} else ("", [])
        return Kind(
            "codes",
            f"{here} holds codes, for example {words[0]!r}. ORDER BY, MIN, MAX and a comparison with another code go by the number in them when the "
            "column itself stands there. What is made from it, also its MAX under another name, goes by letters" + (f": use {out}" if out else ", so it is not ranked"),
            like=_COUNTED.pattern,
            eg=text.eg,
        )
    amounts = {w: pair for w in words if (pair := _amount(w)) is not None}
    if 2 * sum(1 for c in cells if c in amounts) < len(cells):
        return text
    odd = next((w for w in words if number(w) is None), words[0])
    units = {(a.casefold().strip(". "), b.casefold().strip(". ")) for a, b in amounts.values()}
    out, values = _number_of(column, words, [p for pair in amounts.values() for p in pair]) if len(amounts) == len(words) else ("", [])
    if not out or len(units - {("", "")}) > 1:
        two = [next(w for w in amounts if tuple(p.casefold().strip(". ") for p in amounts[w]) == u) for u in sorted(units)[-2:]]
        more = f" and {two[0] if two[0] != odd else two[1]!r}" if len(units) > 1 else ""
        return Kind(
            "amounts",
            f"{here} holds amounts as text that are not all written alike, for example {odd!r}{more}. Do not rank, compare or add up different "
            "units. Take one unit with WHERE, take its words out with REPLACE, and make a number of the rest with CAST(... AS REAL)",
        )
    some = ", when those without a unit have the same one" if len(units) > 1 else ""
    less = next((w for w in words if w.endswith(("-", ")"))), "")
    less = f", where {less!r} is negative" if less else ""
    if len(set(values)) < len(words):
        first = {value: word for word, value in zip(reversed(words), reversed(values), strict=True)}
        less += next(f". {first[v]!r} and {w!r} are one amount, but two texts for GROUP BY, DISTINCT and =" for w, v in zip(words, values, strict=True) if first[v] != w)
    return Kind("amounts", f"{here} holds amounts as text, for example {odd!r}. To rank, compare or calculate, use the number{some}: {out}{less}")


def _words(here: str, column: str, words: list[str]) -> str:
    return f'{here} is text, for example {words[0][:40]!r}. It cannot be calculated with or compared with a number as it is. If it holds numbers, use CAST("{column}" AS REAL)'


# -- a value is read, or it is said that it cannot be -----------------------------------------


def clean_first(what: str, value: str) -> str:
    return (
        f"{what} met a value that is not a number: {value[:40]!r}. "
        "Take the text out first, for example CAST(REPLACE(x, 'RM', '') AS REAL), or leave those rows out with WHERE"
    )


_CONVERSION = re.compile(r"%[-+ 0#,!]*(\*|\d+)?(?:\.(\*|\d+))?l{0,2}([a-zA-Z%])")
_ORDERS = {"dmy": "the day", "mdy": "the month", "ymd": "the year"}


def functions(problems: list[str], longest: int) -> dict[str, Callable[..., Any]]:
    """The functions that take the place of SQLite's own, and three more. What they cannot read is written into ``problems``."""
    side = sqlite3.connect(":memory:")
    side.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, longest)

    def stop(why: str) -> ValueError:
        problems.append(why)
        return ValueError(why)

    def ask(name: str, values: tuple[Any, ...]) -> Any:
        return side.execute(f"SELECT {name}({', '.join('?' * len(values))})", values).fetchone()[0]

    def printf(*values: Any) -> Any:
        rest = iter(values[1:])
        for wide, places, letter in _CONVERSION.findall(values[0]) if values and isinstance(values[0], str) else ():
            for _ in range((wide == "*") + (places == "*")):
                next(rest, None)
            value = next(rest, None) if letter != "%" else None
            if letter in "diufeEgGxXo" and isinstance(value, str) and plain(value) is None:
                raise stop(clean_first("printf", value))
        out = ask("printf", values)
        if out is None and values and values[0] is not None:
            raise stop("a text made by printf is too long")
        return out

    def day(name: str) -> Callable[..., Any]:
        at = 1 if name == "strftime" else 0

        def one(*values: Any) -> Any:
            out = ask(name, values)
            if out is None and len(values) > at and isinstance(values[at], str) and values[at].strip():
                raise stop(f"{name} cannot read {values[at][:40]!r}. dmy(x) gives 2026-01-31 for 31/01/2026, mdy(x) for 01/31/2026, and {name} reads that")
            return out

        return one

    def ordered(order: str) -> Callable[[Any], Any]:
        def one(value: Any) -> Any:
            text = "" if value is None else str(value).strip()
            if not text or MISSING.fullmatch(text):
                return None
            if (out := iso(text, order)) is None:
                raise stop(f"{order} cannot read {text[:40]!r} as a day with {_ORDERS[order]} first")
            return out

        return one

    def cast(value: Any, kind: str) -> Any:
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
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
    return out | {"printf": printf, "format": printf, "cast_": cast} | {order: ordered(order) for order in _ORDERS}


def casts(sql: str) -> str:
    """The same query with ``cast`` of ``functions`` in the place of each CAST to a number. All other words stay as they are."""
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
                if kind and "'" not in kind and ("INT" in kind.upper() or not any(word in kind.upper() for word in ("CHAR", "CLOB", "TEXT", "BLOB"))):
                    edits += [(at, at + 4, "cast_"), (start, token.start, f",/*AS*/'{kind}'")]
            depth -= 1
    for start, end, new in sorted(edits, reverse=True):
        sql = sql[:start] + new + sql[end:]
    return sql


def as_written(name: str) -> str:
    """The name of a column that nobody gave one: the words of the query, as they were before ``casts``."""
    return re.sub(r"\bcast_\(", "CAST(", re.sub(r",/\*AS\*/'([^']*)'", r"AS \1", name))


# -- the query -----------------------------------------------------------------------------

Named = list[tuple[str, "Kind | None"]]
_ARITHMETIC = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg, exp.Round, exp.Abs)
_NUMBERS = (*_ARITHMETIC, exp.Sum, exp.Avg, exp.Count, exp.Length, exp.RowNumber)
# Functions out of which the text of a column comes again: any of what they are given, or the first of it.
_ONE_OF = {"COALESCE", "IFNULL", "MAX", "MIN", "GREATEST", "LEAST"}
_FIRST = {"NULLIF", "FIRSTVALUE", "LASTVALUE", "NTHVALUE", "LAG", "LEAD", "IGNORENULLS", "RESPECTNULLS", "DISTINCT", "FIRST_VALUE", "LAST_VALUE", "NTH_VALUE"}
_CHANGED = {"REPLACE", "SUBSTRING", "SUBSTR", "TRIM", "LTRIM", "RTRIM", "LOWER", "UPPER", "COLLATE", "CONCAT", "DPIPE", "GROUPCONCAT", "GROUP_CONCAT", "STRING_AGG"}


class Stop(Exception):
    """What is refused, with the words for the one who asked."""


@dataclass
class _Names:
    """What the names of one query stand for."""

    sources: list[tuple[str, Named]]
    given: Mapping[str, Named]  # WITH x AS (...)
    outer: _Names | None
    made: Named = field(default_factory=list)  # what this query gives itself

    def find(self, column: exp.Column) -> Kind | None:
        name, table = column.name.lower(), column.table.lower()
        for alias, columns in self.sources:
            for said, kind in columns if table in ("", alias) else ():
                if said == name:
                    return kind
        for said, kind in self.made if not table else ():
            if said == name:
                return kind
        if self.outer is not None:
            return self.outer.find(column)
        if name in {"rowid", "_rowid_", "oid"}:
            return NUMBER
        if not table and column.this.args.get("quoted"):
            return None  # "a word" that is no column is a text for SQLite
        raise LookupError(name)


def _made(kind: Kind | None) -> Kind | None:
    return replace(kind, itself=False) if kind else None


def _either(kinds: list[Kind | None]) -> Kind | None:
    """One of these values comes out: of COALESCE, CASE or a UNION."""
    some = [k for k in kinds if k is not None]
    for what in ("both", "amounts", "days"):
        if hit := next((k for k in some if k.what == what), None):
            return _made(hit)
    text = next((k for k in some if k.what == "codes"), None) or next((k for k in some if k.what == "words"), None)
    if text and NUMBER.what in {k.what for k in some}:
        return Kind("both", f"{text.say}. Here it stands in one column with numbers", False)
    return _made(text) if text else some[0] if some else None


class Check:
    """Raises ``Stop`` for a query out of which SQLite makes a wrong figure. ``tables``: each name in it, with the kinds of its columns."""

    def __init__(self, tables: Mapping[str, Named]) -> None:
        self.tables = tables
        self.seen: dict[int, Named] = {}

    def query(self, node: Any, given: Mapping[str, Named], outer: _Names | None) -> Named:
        """What each column of this query holds. What is wrong in it, or in a query inside, is found on the way."""
        if id(node) in self.seen:
            return self.seen[id(node)]
        given = dict(given)
        for cte in getattr(node, "ctes", ()):
            inside = self.query(cte.this, given, outer)
            called = [c.name.lower() for c in cte.args["alias"].columns]
            given[cte.alias.lower()] = [(name, kind) for name, (_, kind) in zip(called, inside, strict=True)] if called else inside
        if isinstance(node, exp.Subquery):
            out = self.query(node.this, given, outer)
        elif isinstance(node, exp.SetOperation):
            left, right = self.query(node.this, given, outer), self.query(node.expression, given, outer)
            out = [(name, _either([a, b])) for (name, a), (_, b) in zip(left, right, strict=True)]
            self.order(node, out, None)
        elif isinstance(node, exp.Values):
            rows = [row.expressions for row in node.expressions]
            names = _Names([], given, outer)
            out = [(f"column{i + 1}", _either([self.kind(row[i], names) for row in rows])) for i in range(len(rows[0]))]
        elif isinstance(node, exp.Select):
            out = self.select(node, given, outer)
        else:
            raise LookupError(type(node).__name__)
        self.seen[id(node)] = out
        return out

    def select(self, node: exp.Select, given: Mapping[str, Named], outer: _Names | None) -> Named:
        first, joins = node.args.get("from_") or node.args.get("from"), node.args.get("joins") or []
        names = _Names([], given, outer)
        for item in ([first.this] if first else []) + [j.this for j in joins]:
            names.sources += self.source(item, names)
        twice = {i.name.lower() for j in joins for i in j.args.get("using") or []}
        if any(str(j.args.get("method") or "").upper() == "NATURAL" for j in joins):
            raise LookupError("natural")
        for part in node.expressions:
            if not part.is_star:
                names.made.append((part.alias_or_name.lower(), self.kind(part, names)))
                continue
            for n, (alias, columns) in enumerate(names.sources):
                if not isinstance(part, exp.Column) or part.table.lower() == alias:
                    names.made += [c for c in columns if n == 0 or c[0] not in twice or isinstance(part, exp.Column)]
        for part in self.own(node, joins, names):
            self.judge(part, names)
        self.order(node, names.made, names)
        return names.made

    def source(self, item: Any, names: _Names) -> list[tuple[str, Named]]:
        if isinstance(item, exp.Table):
            name = item.name.lower()
            out = [(item.alias_or_name.lower(), names.given[name] if name in names.given and not item.db else self.tables[name])]
        elif isinstance(item, exp.Subquery) and not isinstance(item.this, exp.Query):  # brackets around a join
            out = self.source(item.this, names)
        elif isinstance(item, (exp.Subquery, exp.Values)):
            out = [(item.alias.lower(), self.query(item, names.given, names.outer))]
        else:
            raise LookupError(type(item).__name__)
        for join in item.args.get("joins") or []:
            out += self.source(join.this, names)
        return out

    def own(self, node: exp.Select, joins: list[Any], names: _Names) -> Iterator[Any]:
        """The parts of this query alone. A query inside is checked by itself, and may use our names."""
        rest = [value for key, value in node.args.items() if key not in {"with", "with_", "from", "from_", "joins", "order"}]
        rest += [j.args.get("on") for j in joins] + [term.this for term in (node.args["order"].expressions if node.args.get("order") else [])]
        while rest:
            part = rest.pop()
            if isinstance(part, list):
                rest += part
            elif isinstance(part, exp.Query):
                self.query(part, names.given, names)
            elif isinstance(part, exp.Expression):
                yield part
                rest += part.args.values()

    def kind(self, node: Any, names: _Names) -> Kind | None:
        """What this value is, as far as it comes from a column."""
        if node is None:
            return None
        if isinstance(node, exp.Column):
            return names.find(node)
        if isinstance(node, (exp.Alias, exp.Paren, exp.Ordered, exp.Window, exp.Filter)):
            return self.kind(node.this, names)
        if isinstance(node, exp.Query):
            return _made(self.query(node, names.given, names)[0][1])
        if isinstance(node, exp.Literal):
            return None if node.is_string else NUMBER
        if isinstance(node, exp.Cast):
            return _made(self.kind(node.this, names)) if node.to.this in exp.DataType.TEXT_TYPES else NUMBER
        if isinstance(node, _NUMBERS):
            return NUMBER
        if isinstance(node, exp.Case):
            return _made(_either([self.kind(v, names) for v in (*(i.args.get("true") for i in node.args["ifs"]), node.args.get("default"))]))
        if isinstance(node, exp.If):
            return _made(_either([self.kind(node.args.get(v), names) for v in ("true", "false")]))
        strange = isinstance(node, exp.Anonymous)
        called = node.name.upper() if strange else type(node).__name__.upper()
        values = node.expressions if strange else [node.args.get("this"), node.args.get("expression"), *node.expressions]
        if called in _ONE_OF or called in _FIRST:
            return _made(_either([self.kind(v, names) for v in (values if called in _ONE_OF else values[:1])]))
        if called in _CHANGED:
            kind = _either([self.kind(v, names) for v in (values if called in {"CONCAT", "DPIPE"} else values[:1])])
            return replace(kind, itself=False, like="") if kind and kind.what != "number" else None
        return None

    def ranked(self, kind: Kind | None) -> None:
        if kind and (kind.what in {"amounts", "days", "both"} or kind.what == "codes" and not kind.itself):
            raise Stop(kind.say)

    def compared(self, left: Any, right: Any, names: _Names) -> None:
        a, b = self.kind(left, names), self.kind(right, names)
        for one, other in ((a, b), (b, a)):
            if one and one.what in {"amounts", "days", "both"} or one and one.what != "number" and other and other.what == "number":
                raise Stop(one.say)
        for one, other, side in ((a, b, right), (b, a, left)):
            # SQLite asks the column on the left how it is ranked, and the one on the right only when the left is no column.
            if one and one.what == "codes" and not (one.itself and (one is a or other is None or other.what == "codes")):
                raise Stop(one.say)
            if one and one.like and isinstance(side, exp.Literal) and not re.fullmatch(one.like, side.name):
                raise Stop(one.eg)
            self.beside(one, side)

    def beside(self, one: Kind | None, side: Any) -> None:
        """For SQLite every text is more than every number: 900 >= '1,200' is no, and so is 5000 >= '1,200'."""
        if one and one.what == "number" and isinstance(side, exp.Literal) and side.is_string and _amount(side.name.strip()) and not _SQLITE.fullmatch(side.name):
            value = plain(side.name)
            raise Stop(f"a number is compared with the text {side.name!r}. Write a number there, without quotes" + (f": {value:.15g}" if value is not None else ""))

    def order(self, node: Any, given: Named, names: _Names | None) -> None:
        """ORDER BY goes by the names and the places of what the query gives, and only then by the columns of its tables."""
        for term in node.args["order"].expressions if node.args.get("order") else []:
            what = term.this
            while isinstance(what, exp.Paren):
                what = what.this
            if isinstance(what, exp.Literal) and not what.is_string:
                self.ranked(given[int(what.name) - 1][1])
            elif isinstance(what, exp.Column) and not what.table and what.name.lower() in dict(given):
                self.ranked(next(kind for name, kind in given if name == what.name.lower()))
            elif names is None:
                raise LookupError("order")
            else:
                self.ranked(self.kind(what, names))

    def judge(self, part: Any, names: _Names) -> None:
        if isinstance(part, exp.Order):  # of a window or inside a function
            for term in part.expressions:
                self.ranked(self.kind(term, names))
        elif isinstance(part, (exp.Min, exp.Max, exp.Least, exp.Greatest)):
            first, rest = part.this, part.expressions
            self.ranked(self.kind(first, names) if not rest else _made(self.kind(first, names)))
            for other in rest:
                self.compared(first, other, names)
        elif isinstance(part, (exp.LT, exp.LTE, exp.GT, exp.GTE)):
            self.compared(part.this, part.expression, names)
        elif isinstance(part, exp.Between):
            self.compared(part.this, part.args["low"], names)
            self.compared(part.this, part.args["high"], names)
        elif isinstance(part, _ARITHMETIC):
            for value in (part.args.get("this"), part.args.get("expression")):
                kind = self.kind(value, names)
                if kind and kind.what != "number":
                    raise Stop(kind.say)
        elif isinstance(part, (exp.Sum, exp.Avg)) or isinstance(part, exp.Anonymous) and part.name.upper() == "TOTAL":
            total = isinstance(part, exp.Anonymous)
            kind = self.kind(part.expressions[0] if total else part.this, names)
            if kind and kind.itself and kind.what in {"amounts", "codes", "days"}:
                raise Stop(f"{'TOTAL' if total else type(part).__name__.upper()} met a value that is not a number as it stands: {kind.say}")
        elif isinstance(part, (exp.EQ, exp.NEQ, exp.In, exp.Like, exp.Glob)):
            self.same(part, names)

    def same(self, part: Any, names: _Names) -> None:
        """No row is like a day that is written in another way, and no text is like a number."""
        sides = [part.args.get("this"), part.args.get("expression"), *part.expressions]
        for one in sides[:2]:
            kind = self.kind(one, names)
            if kind is None:
                continue
            for other in sides:
                if not isinstance(part, (exp.Like, exp.Glob)):
                    self.beside(kind, other)
                if not isinstance(other, exp.Literal):
                    if kind.what == "amounts" and other is not one and (beside := self.kind(other, names)) and beside.what == "number":
                        raise Stop(kind.say)
                elif kind.what != "number" and not other.is_string or kind.what == "days" and re.match(r"\d{4}-\d\d", other.name):
                    raise Stop(kind.say)


def refused(sql: str, tables: Mapping[str, Named]) -> str:
    """Why this query is not answered, or ''. ``tables``: each name that it uses, with the kinds of the columns."""
    if not tables:
        return ""
    try:
        Check(tables).query(sqlglot.parse_one(sql, read="sqlite"), {}, None)
        return ""
    except Stop as why:
        return str(why)
    except (sqlglot.errors.SqlglotError, LookupError, ValueError, TypeError, AttributeError, RecursionError):
        # What cannot be followed is not answered where it matters.
        hard = next((k for columns in tables.values() for _, k in columns if k and k.what not in {"number", "words"}), None)
        return f"this SELECT is written in a way that cannot be checked, so write it in plainer steps. {hard.say}" if hard else ""
