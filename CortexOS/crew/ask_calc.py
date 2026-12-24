"""What a calculation of Ask may prove: which of its numbers come from the files, and which the model wrote into it.

``weigh(sql, known, tables)`` reads the SELECT and says, for each column of its result, whether a figure of it counts as found.
A true sum over rows does. A number that the model put there does not: in a label ('Target RM 48,210'), as a constant, in a CASE,
in a function that makes numbers. Numbers in a condition (WHERE amount > 5000) only pick rows and are left alone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import sqlglot
from sqlglot import exp

from CortexOS.crew import ask_figures

#: Numbers that a calculation over the files may hold without a source: parts of a whole, a week, a year.
_PLAIN = frozenset(map(Decimal, (0, 1, 2, 7, 10, 12, 30, 31, 52, 60, 100, 360, 365, 366, 1000)))
_PICKS = (exp.Where, exp.Having, exp.Order, exp.Group, exp.Limit, exp.Offset, exp.Predicate, exp.Connector, exp.Not)
_SUMS = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod)
_WRAPS = (exp.Paren, exp.Neg, exp.Alias, exp.If, exp.Case, exp.Coalesce, exp.DPipe, exp.Concat, exp.Tuple, exp.Values, exp.Select, exp.Union, exp.Subquery, exp.Max, exp.Min)
_MAKES = {"random", "randomblob", "zeroblob", "hex", "unhex", "char", "unicode", "rand"}
_SHARE = re.compile(r"pct|percent|peratus|share|rate|ratio|margin|growth|change|%|\u7387|\u6bd4|\u5360", re.I)
_FORMAT = re.compile(r"%[-+ 0,#]*\d*(?:\.\d+)?[a-zA-Z%]")


@dataclass
class Column:
    """What the numbers of one column of the result are."""

    money: str = ""
    pct: str = "?"  # as in ``ask_figures.Seen``
    scale: int = 1
    rows: bool = False  # how many rows
    made: bool = False  # written by the model, so nothing of it counts
    text: bool = False  # it holds words of the model, so a bare number in it is one of them
    asked: bool = False  # worked out of nothing but the numbers of the question


@dataclass
class Weight:
    strange: list[str] = field(default_factory=list)  # numbers from nowhere: no column of the result counts
    columns: list[Column] | None = None  # None: which column is which is not known
    labels: list[str] = field(default_factory=list)  # words with figures that the model wrote; taken out of the cells
    values: set[Decimal] = field(default_factory=set)  # and numbers that it wrote as they are
    files: frozenset[str] = frozenset()  # where the numbers in it stood

    def cell(self, value: str, column: Column) -> str:
        """What is left of a cell when the model's own figures are out."""
        try:
            number = abs(Decimal(value.strip())).normalize()
        except InvalidOperation:
            for label in self.labels:
                value = value.replace(label, " ")
            return value
        return "" if column.made or column.text or number in self.values or value in self.labels else value


def _number(literal: exp.Expression) -> Decimal | None:
    try:
        return abs(Decimal(str(literal.this).replace(",", "").strip()))
    except InvalidOperation:
        return None


def _up(node: exp.Expression) -> list[exp.Expression]:
    """What stands around it, up to what only picks rows."""
    out = []
    while node.parent is not None:
        node, below = node.parent, node
        if isinstance(node, exp.If) and below is node.this:  # WHEN this THEN
            return [*out, node.this]
        out.append(node)
        if isinstance(node, _PICKS) or (isinstance(node, exp.Join) and below is node.args.get("on")):
            break
    return out


def _only_picks(node: exp.Expression, up: Sequence[exp.Expression]) -> bool:
    if up and (isinstance(up[-1], (*_PICKS, exp.Join)) or (isinstance(up[-1].parent, exp.If) and up[-1] is up[-1].parent.this)):
        return True
    first = up[0] if up else None
    if isinstance(first, exp.Round) and node is not first.this:
        return True
    return isinstance(first, exp.Substring) and node is not first.this  # letters 6 to 7 of a date


def weigh(sql: str, known: ask_figures.Known, headings: Mapping[str, tuple[str, str, int]]) -> Weight:
    """``headings``: (money, percent, times) for each column of the tables, by its name in small letters."""
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except (sqlglot.errors.SqlglotError, RecursionError):
        return Weight()
    out = Weight()
    rates = {v for v, seen in known.numbers.items() for s in seen if s.pct == "%"}
    rates = {Decimal(1) + s * v / 100 for v in rates for s in (1, -1, 0)} | {v / 100 for v in rates}
    files: set[str] = set()
    single: list[tuple[exp.Expression, Decimal]] = []

    def backed(value: Decimal) -> bool:
        seen = known.numbers.get(value.normalize(), ())
        files.update(name for s in seen if not s.asked for name in s.files)
        return bool(seen) or value in rates

    def strange(text: str) -> None:
        if (text := text.strip()) not in out.strange:
            out.strange.append(text)

    for literal in tree.find_all(exp.Literal):
        up = _up(literal)
        if _only_picks(literal, up):
            if (value := _number(literal)) is not None:
                backed(value)
            continue
        wraps = True
        for around in up:
            if isinstance(around, exp.Select | exp.Values):
                break
            wraps = wraps and isinstance(around, _WRAPS)
        value = _number(literal)
        if literal.is_string:
            text = _FORMAT.sub(" ", str(literal.this))
            if not re.search(r"\d", text):
                continue
            if wraps:  # a label, also one that is put together: 'RM ' || '48210'
                out.labels.append(str(literal.this))
            elif any(not known.has(f) and not (f.kind == "number" and f.values[0][0] in _PLAIN) for f in ask_figures.figures(text)) or (value is not None and not backed(value)):
                strange(str(literal.this))
            continue
        if value is None:
            continue
        ours = backed(value)
        if wraps and value not in {0, 1}:
            single.append((literal, value))
        if not ours and (value not in _PLAIN or (wraps and value not in {0, 1})):
            strange(str(literal.this))
    known_names = {*headings, *(a.alias.lower() for a in tree.find_all(exp.Alias))}
    for column in tree.find_all(exp.Column):  # SQLite reads "48210" as words when no column has that name
        if isinstance(column.this, exp.Identifier) and column.this.quoted and column.name.lower() not in known_names and re.search(r"\d", column.name):
            out.labels.append(column.name)
    for call in tree.find_all(exp.Func):
        name = (call.name if isinstance(call, exp.Anonymous) else call.sql_name()).lower()
        if name in _MAKES:
            strange(f"{name}()")
    for total in tree.find_all(*_SUMS):  # 1000 * 52 + 12 * 365: plain numbers and nothing of the files
        if isinstance(total.parent, (*_SUMS, exp.Paren)) or _only_picks(total, _up(total)) or total.find(exp.Column, exp.AggFunc, exp.Subquery):
            continue
        numbers = [v for x in total.find_all(exp.Literal) if (v := _number(x)) is not None]
        if not any(v not in _PLAIN and backed(v) for v in numbers):
            for v in numbers:
                strange(f"{v:f}")
    out.strange = out.strange[:5]
    out.files = frozenset(files)

    top = tree
    while isinstance(top, exp.Subquery | exp.Union):
        top = top.this
    shown = list(top.expressions) if isinstance(top, exp.Select) else []
    if shown and not any(isinstance(x, exp.Star) or (isinstance(x, exp.Column) and isinstance(x.this, exp.Star)) for x in shown):
        out.columns = [_column(x, known, headings) for x in shown]
    alone = {id(x) for x in shown for x in (x.this if isinstance(x, exp.Alias) else x,)}
    # A constant that is a column of its own is known by its place. One in a CASE or in a query inside is known by its value.
    out.values = {v.normalize() for x, v in single if out.columns is None or id(x) not in alone or isinstance(tree, exp.Union)}
    return out


def _column(node: exp.Expression, known: ask_figures.Known, headings: Mapping[str, tuple[str, str, int]]) -> Column:
    alias = node.alias if isinstance(node, exp.Alias) else ""
    body = node.this if isinstance(node, exp.Alias) else node
    names = [c.name.lower() for c in body.find_all(exp.Column)]
    sums = list(body.find_all(*_SUMS))
    words = any(x.is_string and re.search(r"\d", str(x.this)) and not _only_picks(x, _up(x)) for x in body.find_all(exp.Literal))
    if not names and body.find(exp.AggFunc, exp.Subquery) is None:
        if isinstance(body, exp.Literal) or not sums:
            return Column(made=True)
        numbers = [v for x in body.find_all(exp.Literal) if (v := _number(x)) is not None and v not in _PLAIN]
        asked = [v for v in numbers if (seen := known.numbers.get(v.normalize())) and all(s.asked for s in seen)]
        return Column(asked=bool(asked) and len(asked) == len(numbers))
    if words and isinstance(body, exp.Case | exp.DPipe | exp.Concat | exp.Coalesce):
        return Column(text=True)
    money, pct, times = ask_figures.heading(alias)
    if isinstance(body, exp.Count):
        return Column(rows=True, pct="")
    told = [headings[n] for n in names if n in headings]
    ratio = any(isinstance(x, exp.Div | exp.Mul) for x in sums)
    out = Column(money, pct or "?", times)
    if any(n not in headings for n in names) or body.find(exp.Subquery) and not ratio:  # a name of a query inside: not known what it is
        return out
    if not ratio:
        of = {m for m, _, _ in told if m}
        out.money = money or (next(iter(of)) if len(of) == 1 else "")
        out.pct = pct or next(("?" if p == "%" else p for _, p, _ in told if p), "?" if _SHARE.search(alias) else "")
        out.scale = max([times, *(n for _, _, n in told)])
    else:  # pieces times a price is money, an amount by another amount is not. A rate of exchange is not known here, so the money is left open
        paid = [m for m, _, _ in told if m]
        rate = any((v := _number(x)) is not None and v > 2 and v not in _PLAIN for x in body.find_all(exp.Literal))
        if not money and not rate and len(set(paid)) == 1 and (len(paid) == 1 or not any(isinstance(x, exp.Div) for x in sums)):
            out.money = paid[0]
    if ratio and not pct and any(isinstance(x, exp.Div) for x in sums):
        whole = any(isinstance(x, exp.Mul) and any(_number(y) == 100 for y in x.find_all(exp.Literal)) for x in sums)
        out.pct = "%" if whole else "f"
    return out


def headings_of(tables: Iterable[tuple[Any, Sequence[tuple[str, str, int]]]]) -> dict[str, tuple[str, str, int]]:
    """What is said of each column of these tables, by its name. A name that is in two tables with two meanings says nothing."""
    out: dict[str, tuple[str, str, int]] = {}
    clash: set[str] = set()
    for table, says in tables:
        for name, said in zip(table.columns, says, strict=False):
            name = name.lower()
            if out.setdefault(name, said) != said:
                clash.add(name)
    return {k: ("", "?", 1) if k in clash else v for k, v in out.items()}


_PART = re.compile(r"-?(?:0?\.\d+|0|1(?:\.0+)?)")


def of_table(table: Any) -> list[tuple[str, str, int]]:
    """(money, percent, times) for each column. The reader takes RM and % off the cells and writes down that it did."""
    out = []
    for i, label in enumerate(table.labels or table.columns):
        money, pct, times = ask_figures.heading(label)
        for rule in table.rules:
            if rule.startswith(label + ": "):
                if m := re.match(r"amounts in (\S+),", rule[len(label) + 2 :]):
                    money = ask_figures.sign_of(m[1]) or money
                if rule.endswith("12% kept as 12"):
                    pct = "%"
        if not pct:  # 0.35 in Excel is 35% as people see it: a column of nothing but parts of one
            cells = [c for r in table.rows if (c := r[i])]
            pct = "f" if any("." in c for c in cells) and all(_PART.fullmatch(c) for c in cells) else ""
        out.append((money, pct, times))
    return out
