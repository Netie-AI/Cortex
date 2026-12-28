"""A query over tables with text in them. What SQLite would make a wrong figure of is stopped, and what one has to know is said.

``Check`` goes through a query scope by scope, with what each column holds (``table_text``). What a query makes
of a column is judged like a column: the function is tried on each text that stands there, so LOWER(status) = 'Paid'
is as wrong as status = 'paid' where Paid is written. Where two tables come together, the tables are asked.

``Stop`` is for what is wrong, and says how to write it. A note is for what may be right: a JOIN without the
customers who have no limit, or status <> 'paid' without the rows that have no status.
"""

from __future__ import annotations

import difflib
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import sqlglot
from sqlglot import exp

from CortexOS.crew.table_text import (
    FIRST,
    ISO,
    LIKE_A_DAY,
    MANY,
    MISSING,
    NOTHING,
    NUMBER,
    READ,
    Kind,
    alike,
    by_steps,
    casts,
    functions,
    iso,
    kind_of,
    look,
    number,
    numbered,
    parts_of,
    plain,
    quoted,
    worth,
    written,
)

Named = list[tuple[str, "Kind | None"]]
MADE = replace(NUMBER, itself=False)  # a number that is worked out. SQLite makes no number of a text that stands beside it
_ARITHMETIC = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg, exp.Round, exp.Abs)
_NUMBERS = (*_ARITHMETIC, exp.Sum, exp.Avg, exp.Count, exp.Length, exp.RowNumber, exp.StrPosition, exp.Boolean, exp.Predicate, exp.Not, exp.Connector)
_COMPARED = (exp.EQ, exp.NEQ, exp.In, exp.Is, exp.NullSafeEQ, exp.NullSafeNEQ, exp.Like, exp.Glob)
_ORDER = {exp.LT: False, exp.LTE: True, exp.GT: True, exp.GTE: False}  # does "up to this day" need the end of it, when the column stands on the left?
# Functions out of which the text of a column comes again: any of what they are given, or the first of it.
_ONE_OF = {"COALESCE", "IFNULL", "MAX", "MIN", "GREATEST", "LEAST"}
_FIRST = {"NULLIF", "FIRSTVALUE", "LASTVALUE", "NTHVALUE", "LAG", "LEAD", "IGNORENULLS", "RESPECTNULLS", "DISTINCT", "FIRST_VALUE", "LAST_VALUE", "NTH_VALUE"}
_CHANGED = {"REPLACE", "SUBSTRING", "SUBSTR", "TRIM", "LTRIM", "RTRIM", "LOWER", "UPPER", "COLLATE", "CONCAT", "CONCATWS", "DPIPE", "GROUPCONCAT", "STRING_AGG"}
_DAYS = {"DATE", "DATETIME", "TIME", "STRFTIME", "TIMETOSTR", "DMY", "MDY", "YMD", "YM", "HM"}
_OF_DAYS = {"DATE", "DATETIME", "TIME", "STRFTIME", "JULIANDAY", "UNIXEPOCH"}
_OF_TEXT = (exp.DPipe, exp.Concat, exp.ConcatWs, exp.Length, exp.Substring, exp.StrPosition, exp.Like, exp.Glob, exp.Hex, exp.Unicode)
_TRIED = {name.upper() for name in functions([], 1)} - {"SAME"} | {"QUOTE", "SAME"}
_PART_OF_A_DAY = re.compile(r"\d{4}(?:-\d\d(?:-\d\d(?:[ T]\d\d:\d\d)?)?)?")
_UNKNOWN = object()
TRIES = 200_000  # texts that are put through the functions of one query
QUESTIONS = 12  # that are put to the tables for one query


class Stop(Exception):
    """What is refused, with the words for the one who asked."""


class AsText(Exception):
    """This column was read as numbers, and codes are held beside it: 1.1 beside item 1.10, or 101 beside 102A. It has to be read once more, as it stands."""

    def __init__(self, kind: Kind) -> None:
        super().__init__(kind.where)
        self.kind = kind


@dataclass
class _Names:
    """What the names of one query stand for."""

    sources: list[tuple[str, Named]]
    given: Mapping[str, Named]  # WITH x AS (...)
    outer: _Names | None
    made: Named = field(default_factory=list)  # what this query gives itself
    items: dict[str, Any] = field(default_factory=dict)  # where each source comes from
    joins: list[Any] = field(default_factory=list)  # also those inside of brackets
    cared: set[str] = field(default_factory=set)  # columns of which it says itself what is to happen without a value

    def there(self, column: exp.Column) -> list[Kind | None]:
        """What this column holds, in a list. An empty one: there is no such column."""
        name, table = column.name.lower(), column.table.lower()
        for alias, columns in [*self.sources, ("", self.made if not table else [])]:
            for said, kind in columns if table in ("", alias) else ():
                if said == name:
                    return [kind]
        if self.outer is not None:
            return self.outer.there(column)
        return [NUMBER] if name in {"rowid", "_rowid_", "oid"} else []

    def source_of(self, column: exp.Column) -> str:
        """The name of the table here that this column is from, or ''."""
        name, table = column.name.lower(), column.table.lower()
        return next((alias for alias, columns in self.sources if table in ("", alias) and any(said == name for said, _ in columns)), "")

    def find(self, column: exp.Column) -> Kind | None:
        if found := self.there(column):
            return found[0]
        if column.table or not column.this.args.get("quoted"):
            raise LookupError(column.name)
        columns = ", ".join(f'"{said}"' for _, some in self.sources for said, _ in some[:30])
        raise Stop(
            f'there is no column "{column.name}" here, and SQLite would take that for a text without a word. '
            f"The columns are {columns or 'none'}. A text stands in single quotes: '{column.name}'"
        )


def _called(node: Any) -> str:
    return node.name.upper() if isinstance(node, exp.Anonymous) else type(node).__name__.upper()


def _made(kind: Kind | None) -> Kind | None:
    return replace(kind, itself=False) if kind else None


def _text(node: Any) -> str | None:
    """The text that is written here: 'paid', and date('2026-12-31') is a day too."""
    if isinstance(node, exp.Paren):
        return _text(node.this)
    if isinstance(node, exp.Date) and not node.expressions:
        return _text(node.this)
    return node.name if isinstance(node, exp.Literal) and node.is_string else None


def _labels(node: Any) -> list[str]:
    """The texts of a CASE that gives nothing but texts written in it, such as 'over 90' and '31-90'. Whoever wrote them knows their order."""
    given = [node.args.get("true"), node.args.get("false")] if isinstance(node, exp.If) else [*(i.args.get("true") for i in node.args["ifs"]), node.args.get("default")]
    texts = [_text(g) for g in given if g is not None and not isinstance(g, exp.Null)]
    return [t for t in texts if t] if texts and None not in texts else []


def _terms(node: Any) -> list[Any]:
    """What has to be true all together: the parts of a condition between its ANDs."""
    node = node.unnest() if isinstance(node, exp.Paren) else node
    return [] if node is None else _terms(node.this) + _terms(node.expression) if isinstance(node, exp.And) else [node]


def _here(node: Any) -> Iterator[Any]:
    """This query, part by part, and not what is in a query inside."""
    rest = [value for key, value in node.args.items() if key not in {"with", "with_"}]
    while rest:
        part = rest.pop()
        if isinstance(part, list):
            rest += part
        elif isinstance(part, exp.Expression) and not isinstance(part, exp.Query):
            yield part
            rest += part.args.values()


def _key(column: exp.Column) -> tuple[str, str]:
    return column.table.lower(), column.name.lower()


def _either(kinds: list[Kind | None]) -> Kind | None:
    """One of these values comes out: of COALESCE, CASE or a UNION. Two columns may write the same amount each in its way."""
    some = [k for k in kinds if k is not None]
    words = [k for k in some if k.what != NUMBER.what]
    if not words:
        return _made(some[0]) if some else None
    hit = min(words, key=lambda k: (("both", "amounts", "days", "codes", "words").index(k.what), not k.table))
    blank, filled = sum(k.blank for k in some), sum(k.filled for k in some)
    texts, part = [t for k in words for t in k.texts], len(some) < len(kinds) or any(k.part or not k.texts for k in words)
    if hit.what in {"both", "amounts", "days"}:
        other = [k for k in some if k.where != hit.where]
        mixed = any(k.mixed for k in some) or len(words) < len(some) or bool(other) and (part or hit.what == "days" and not set(hit.orders).intersection(*(k.orders for k in other if k.what == "days")))
        return replace(hit, itself=False, once=False, mixed=mixed, texts=texts, part=part, blank=blank, filled=filled)
    if len(words) < len(some):
        met = any(n.cells & k.cells or any(map(n.also, k.cells)) for n in some for k in words if n.what == NUMBER.what)
        eg = min((t for t in hit.cells if READ.fullmatch(t)), default=min(hit.cells, default="101"))
        return Kind("both", f"{hit.where} is text, for example {eg[:40]!r}, and here it stands in one column with numbers. For SQLite none of them is like a number. Put CAST(x AS TEXT) around the numbers where they come from", False, mixed=met)
    one = all(k.where == hit.where for k in some)
    like = hit.like if all(k.like == hit.like for k in some) else ""
    if hit.what == "words" and like != hit.like and not part and (all_of_them := kind_of(hit.sql, "both", texts, itself=False)):  # KS-007 in one and KS85 in the other
        return replace(all_of_them, blank=blank, filled=filled)
    return replace(hit, itself=False, steps=False, like=like, texts=texts, part=part, blank=blank, filled=filled, table=hit.table if one else "both", what=hit.what if one or hit.what == "codes" else "words")


class Check:
    """Raises ``Stop`` for a query out of which SQLite makes a wrong figure. ``tables``: each name in it, with the kinds of its columns.
    ``ask`` runs a SELECT over the tables and gives its rows, or None when that takes too long."""

    def __init__(self, tables: Mapping[str, Named], ask: Callable[[str], list[Any] | None] | None = None) -> None:
        self.tables, self.ask = tables, ask
        self.seen: dict[int, Named] = {}
        self.notes: list[str] = []
        self.shown: set[str] | None = set()  # the names of the columns that it uses. None: all of them
        self.ctes: dict[str, Any] = {}
        self.tried: dict[tuple[str, str], Any] = {}
        self.left = TRIES
        self.questions = 0
        self._side: sqlite3.Connection | None = None

    def note(self, text: str) -> None:
        if text and text not in self.notes:
            self.notes.append(text)

    # -- what comes out of an expression --------------------------------------------------------

    def side(self) -> sqlite3.Connection:
        """A place to try what a function makes of a text."""
        if self._side is None:
            self._side = sqlite3.connect(":memory:")
            self._side.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 100_000)
            for name, does in functions([], 100_000).items():
                self._side.create_function(name, -1, does)
            self._side.create_collation("by_steps", by_steps)
        return self._side

    def tries(self, node: Any, values: Iterable[Any]) -> list[Any]:
        """This expression over one column, for each of its values. What cannot be read is left out: that is said when it is met."""
        tree = node.copy()
        for column in list(tree.find_all(exp.Column)):
            column.replace(exp.column("x"))
        sql, out = f"SELECT {casts(tree.sql('sqlite'))} FROM (SELECT ? AS x)", []
        for value in values:
            self.left -= 1
            try:
                out.append(self.side().execute(sql, (value,)).fetchone()[0])
            except sqlite3.Error:
                continue
        return out

    def worked_out(self, tree: Any) -> Any:
        """The same query with 'paid' where LOWER('Paid') stood: what is made of nothing but words of the query itself is known.
        And IN ('paid', 'open') is as good as IN (VALUES ('paid'), ('open'))."""
        for part in tree.find_all(exp.In):
            part.set("expressions", [v for e in part.expressions for v in ([row.expressions[0] for row in e.expressions] if isinstance(e, exp.Values) and len(e.expressions[0].expressions) == 1 else [e])])
        for node in list(tree.find_all(exp.Func, exp.DPipe)):
            if node.find(exp.Literal) and not node.find(exp.Column, exp.Query, exp.AggFunc, exp.Window, exp.Star):
                found = self.tries(node, [None])
                if found and isinstance(found[0], str):
                    node.replace(exp.Literal.string(found[0]))
        return tree

    def over(self, node: Any, names: _Names) -> Kind | None:
        """The one column, with all its texts known, out of which this is made. None: it is not that simple."""
        columns = list(node.find_all(exp.Column))
        if not columns or len(set(map(_key, columns))) > 1 or node.find(exp.Query, exp.AggFunc, exp.Window):
            return None
        if any(f.name.upper() not in _TRIED for f in node.find_all(exp.Anonymous)):
            return None
        kind = names.find(columns[0])
        return kind if kind and 0 < len(kind.cells) <= min(MANY, self.left) else None

    def comes_out(self, node: Any, names: _Names) -> Any:
        """What is made from the texts of a column is seen by making it from each of them. ``_UNKNOWN``: that cannot be done here."""
        if (kind := self.over(node, names)) is None:
            return _UNKNOWN
        numbers = kind.what == NUMBER.what
        if not numbers and any(cast.to.this in exp.DataType.TEXT_TYPES for cast in node.find_all(exp.Cast)):
            return _UNKNOWN  # by its letters, and that is what was asked for
        key = (kind.where, node.sql("sqlite"))
        if key not in self.tried:
            values = [number(t) for t in kind.cells] if numbers else sorted(kind.cells)
            found = self.tries(node, [*values, None] if kind.blank else values)
            texts = [v for v in found if isinstance(v, str)]
            blank = kind.blank if None in found else 0
            if texts and len(texts) == len(found) - found.count(None):
                out = kind_of(key[1], kind.table, [t for t in texts if t.strip()] or texts, itself=False)
                if out and kind.what == "days" and not out.like and node.find(exp.Substring) and not any(_called(f) in _DAYS for f in node.find_all(exp.Func)):
                    out = replace(kind, itself=False, orders=out.orders)  # '13 May ' is no better than all of the day
                self.tried[key] = replace(out, blank=blank, texts=list(dict.fromkeys(texts))) if out else out
            else:
                self.tried[key] = _UNKNOWN if texts or not found else replace(MADE, blank=blank) if any(v is not None for v in found) else None
        return self.tried[key]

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
            return None if node.is_string else MADE
        if isinstance(node, _NUMBERS) or isinstance(node, exp.Cast) and node.to.this not in exp.DataType.TEXT_TYPES:
            return MADE
        if isinstance(node, exp.Collate) and node.expression.name.lower() == "by_steps":
            kind = self.kind(node.this, names)  # the order of codes, for what has no better one
            return replace(kind, what="words", itself=False, like="") if kind and not kind.sure and kind.what in {"codes", "words", "amounts"} else kind
        if isinstance(node, (exp.Case, exp.If)) and (labels := _labels(node)):
            return Kind("words", f"{labels[0]!r} is text", itself=False, sql=node.sql("sqlite")[:60], texts=labels, filled=1)
        if (found := self.comes_out(node, names)) is not _UNKNOWN:
            return found
        if isinstance(node, exp.Cast):
            kind = self.kind(node.this, names)
            return replace(kind, itself=False, sure=False, mixed=False, texts=(), what="words" if kind.what == NUMBER.what else kind.what) if kind else None
        if isinstance(node, exp.Case):
            return _made(_either([self.kind(v, names) for v in (*(i.args.get("true") for i in node.args["ifs"]), node.args.get("default")) if v is not None and not isinstance(v, exp.Null)]))
        if isinstance(node, exp.If):
            return _made(_either([self.kind(v, names) for v in (node.args.get("true"), node.args.get("false")) if v is not None and not isinstance(v, exp.Null)]))
        called = _called(node)
        values = node.expressions if isinstance(node, exp.Anonymous) else [node.args.get("this"), node.args.get("expression"), *node.expressions]
        if called in _DAYS:
            sql = node.sql("sqlite")
            return Kind("words", f"{sql} gives a text, such as '2026-01-31' or '08'. Compare it with a text of that form, or use CAST({sql} AS INTEGER)", itself=False, sql=sql)
        if called in _ONE_OF or called in _FIRST:
            return _made(_either([self.kind(v, names) for v in (values if called in _ONE_OF else values[:1]) if v is not None]))
        if called in _CHANGED:
            kind = _either([self.kind(v, names) for v in (values if called in {"CONCAT", "CONCATWS", "DPIPE"} else values[:1])])
            return replace(kind, itself=False, like="", texts=()) if kind and kind.what != NUMBER.what else None
        return None

    def gives(self, node: Any, names: _Names) -> Kind | None:
        """The same for what a query gives. There a text that is written in the query is a column with that text in it."""
        if (kind := self.kind(node, names)) is None and (text := _text(node.this if isinstance(node, exp.Alias) else node)):
            return Kind("words", f"{text!r} is text", itself=False, sql=repr(text), texts=[text], filled=1)
        return kind

    # -- the query, scope by scope ----------------------------------------------------------------

    def query(self, node: Any, given: Mapping[str, Named], outer: _Names | None) -> Named:
        """What each column of this query holds. What is wrong in it, or in a query inside, is found on the way."""
        if id(node) in self.seen:
            return self.seen[id(node)]
        given = dict(given)
        for cte in getattr(node, "ctes", ()):
            inside = self.query(cte.this, given, outer)
            called = [c.name.lower() for c in cte.args["alias"].columns]
            given[cte.alias.lower()] = [(name, kind) for name, (_, kind) in zip(called, inside, strict=True)] if called else inside
            self.ctes[cte.alias.lower()] = None if cte.alias.lower() in self.ctes else cte
        if isinstance(node, exp.Subquery):
            out = self.query(node.this, given, outer)
        elif isinstance(node, exp.SetOperation):
            left, right = self.query(node.this, given, outer), self.query(node.expression, given, outer)
            for (_, a), (_, b) in zip(left, right, strict=True):
                for one, other in ((a, b), (b, a)):
                    if one and other and one.itself and one.table and one.wordy and other.itself and other.what == NUMBER.what and other.cells and (one.items or all(map(str.isdecimal, other.cells))):
                        raise AsText(other)
            out = [(name, _either([a, b])) for (name, a), (_, b) in zip(left, right, strict=True)]
            if node.args.get("distinct"):
                self.apart(kind for _, kind in out)
                for (_, a), (_, b) in zip(left, right, strict=True):
                    self.beside_each_other(a, b)
            self.order(node, out, None)
        elif isinstance(node, exp.Values):
            rows = [row.expressions for row in node.expressions]
            names = _Names([], given, outer)
            out = [(f"column{i + 1}", _either([self.gives(row[i], names) for row in rows])) for i in range(len(rows[0]))]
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
        names.joins += joins
        if any(str(j.args.get("method") or "").upper() == "NATURAL" for j in joins):
            raise LookupError("natural")
        self.in_double_quotes(node, names)
        names.cared = {c.name.lower() for p in _here(node) if isinstance(p, (exp.Is, exp.Coalesce, exp.NullSafeEQ, exp.NullSafeNEQ)) for c in p.find_all(exp.Column)}
        twice = {i.name.lower() for j in joins for i in j.args.get("using") or []}
        for one in twice:
            some = [kind for _, columns in names.sources for name, kind in columns if name == one]
            for a, b in zip(some, some[1:], strict=False):
                try:
                    self.beside_each_other(a, b)
                except Stop as why:
                    raise Stop(f"{why}. For that write ON in place of USING") from None
        kept = self.kept(node, names)
        made: Named = []
        for part in node.expressions:
            if not part.is_star:
                kind = self.gives(part, names)
                full = kind and kind.blank and any((names.source_of(c), c.name.lower()) in kept for c in part.find_all(exp.Column))
                made.append((part.alias_or_name.lower(), replace(kind, blank=0) if kind and full else kind))
                continue
            self.shown = None
            for n, (alias, columns) in enumerate(names.sources):
                if not isinstance(part, exp.Column) or part.table.lower() == alias:
                    made += [c for c in columns if n == 0 or c[0] not in twice or isinstance(part, exp.Column)]
        rest = [value for key, value in node.args.items() if key not in {"with", "with_", "from", "from_", "joins", "order", "expressions"}]
        rest += [j.args.get("on") for j in names.joins] + [term.this for term in (node.args["order"].expressions if node.args.get("order") else [])]
        for join in names.joins:
            self.condition(join.args.get("on"), names)
        for parts in (node.expressions, rest):  # a name that the query gives itself is not known yet where it is given
            inside = list(self.own(parts, names))
            for part in inside:
                self.number_in_a_text(part, names)
            for part in inside:
                self.judge(part, names)
            names.made = made
        if node.args.get("distinct"):
            self.apart(kind for _, kind in made)
        self.order(node, names.made, names)
        self.blanks(node, names)
        self.pairs(node, names)
        return names.made

    def source(self, item: Any, names: _Names) -> list[tuple[str, Named]]:
        if isinstance(item, exp.Table):
            name = item.name.lower()
            out = [(item.alias_or_name.lower(), names.given[name] if name in names.given and not item.db else self.tables[name])]
            names.items[out[0][0]] = item
        elif isinstance(item, exp.Subquery) and not isinstance(item.this, exp.Query):  # brackets around a join
            out = self.source(item.this, names)
        elif isinstance(item, (exp.Subquery, exp.Values)):
            out = [(item.alias.lower(), self.query(item, names.given, names.outer))]
            names.items[out[0][0]] = item
        else:
            raise LookupError(type(item).__name__)
        for join in item.args.get("joins") or []:
            if join.args.get("using") or join.args.get("method"):
                raise LookupError("using")
            out += self.source(join.this, names)
            names.joins.append(join)
        return out

    def in_double_quotes(self, node: exp.Select, names: _Names) -> None:
        """status = "open" means the text, and SQLite takes it for that when there is no such column."""
        mine = {part.alias.lower() for part in node.expressions if part.alias}
        for part in list(_here(node)):
            if isinstance(part, exp.Column) and self.shown is not None:
                self.shown.add(part.name.lower())
            if not isinstance(part, exp.Column) or not part.this.args.get("quoted") or part.table or part.name.lower() in mine or names.there(part):
                continue
            at = part.parent
            if isinstance(at, _COMPARED):
                sides = [at.args.get("this"), at.args.get("expression"), *at.expressions]
                if any(isinstance(side, exp.Column) and side is not part and names.there(side) for side in sides):
                    part.replace(exp.Literal.string(part.name))

    def own(self, parts: list[Any], names: _Names) -> Iterator[Any]:
        """These parts of a query and what is in them. A query inside is checked by itself, and may use our names."""
        rest = list(parts)
        while rest:
            part = rest.pop()
            if isinstance(part, list):
                rest += part
            elif isinstance(part, exp.Query):
                self.query(part, names.given, names)
            elif isinstance(part, exp.Expression):
                yield part
                rest += part.args.values()

    # -- the parts of a query ----------------------------------------------------------------------

    def judge(self, part: Any, names: _Names) -> None:
        if isinstance(part, exp.Column) and not part.is_star and part.this.args.get("quoted"):
            names.find(part)
        elif isinstance(part, exp.Order):  # of a window or inside a function
            for term in part.expressions:
                self.ranked(self.kind(term, names))
        elif isinstance(part, (exp.Group, exp.Distinct)):
            for term in part.expressions:
                place = isinstance(term, exp.Literal) and not term.is_string and isinstance(part, exp.Group)
                self.apart([names.made[int(term.name) - 1][1] if place else self.kind(term, names)])
        elif isinstance(part, exp.Window):
            self.apart(self.kind(term, names) for term in part.args.get("partition_by") or [])
        elif isinstance(part, (exp.Min, exp.Max, exp.Least, exp.Greatest)):
            first, rest = part.this, part.expressions
            self.ranked(self.kind(first, names) if not rest else _made(self.kind(first, names)))
            for other in rest:
                self.compared(first, other, names)
                for one, side in ((first, other), (other, first)):  # here SQLite makes no number of a text, not even beside a column
                    self.beside(_made(self.kind(one, names)), side)
        elif type(part) in _ORDER:
            self.compared(part.this, part.expression, names, _ORDER[type(part)])
        elif isinstance(part, exp.Between):
            self.compared(part.this, part.args["low"], names, False)
            self.compared(part.this, part.args["high"], names, True)
        elif isinstance(part, _ARITHMETIC):
            for value in (part.args.get("this"), part.args.get("expression")):
                kind = self.kind(value, names)
                if kind and kind.what != NUMBER.what:
                    raise Stop(kind.say)
        elif isinstance(part, (exp.Sum, exp.Avg)) or isinstance(part, exp.Anonymous) and part.name.upper() == "TOTAL":
            total = isinstance(part, exp.Anonymous)
            kind = self.kind(part.expressions[0] if total else part.this, names)
            if kind and kind.what != NUMBER.what and (any(number(t) is None for t in kind.cells if t.strip()) or kind.itself and kind.what in {"amounts", "codes", "days"}):
                raise Stop(f"{'TOTAL' if total else type(part).__name__.upper()} met a value that is not a number as it stands: {kind.say}")
        elif isinstance(part, _COMPARED):
            self.same(part, [part.args.get("this"), part.args.get("expression"), part.args.get("query"), *part.expressions], names)
        elif isinstance(part, exp.Case) and part.this is not None:
            self.same(part, [part.this, None, *(i.this for i in part.args["ifs"])], names)
        elif isinstance(part, (exp.Where, exp.Having, exp.And, exp.Or, exp.Not)) or isinstance(part, exp.If) and not (isinstance(part.parent, exp.Case) and part.parent.this is not None):
            for side in (part.this, part.args.get("expression")):
                self.condition(side, names)
        elif isinstance(part, (exp.Date, exp.TimeToStr)) or isinstance(part, exp.Anonymous) and part.name.upper() in _OF_DAYS:
            for given in (part.args.get("this"), *part.expressions):
                given = given.this if isinstance(given, exp.TsOrDsToTimestamp) else given
                if isinstance(given, exp.Column) and (kind := self.kind(given, names)) and kind.what == "days":
                    raise Stop(kind.say)

    def condition(self, node: Any, names: _Names) -> None:
        """WHERE active: SQLite makes a number of 'TRUE', and that is 0."""
        if node is not None and (kind := self.kind(node, names)) and kind.what != NUMBER.what:
            raise Stop(f"{kind.where} holds text, and a text alone is no condition: for SQLite 'TRUE' is false. {_yes(kind, True)}")

    def number_in_a_text(self, part: Any, names: _Names) -> None:
        """A column holds 101 as 101.0, so 'KS-' || no is KS-101.0, and no telephone number ends in 789."""
        many = isinstance(part, exp.GroupConcat)
        if not many and not isinstance(part, _OF_TEXT):
            return
        first = part.args.get("this")
        sides = [first.expressions[0] if isinstance(first, exp.Distinct) else first] if many or isinstance(part, (exp.Like, exp.Glob)) else [first, part.args.get("expression"), *part.expressions]
        for column in sides:
            if not isinstance(column, exp.Column) or not (kind := self.kind(column, names)) or kind.what != NUMBER.what or not kind.itself:
                continue
            if not many and self.over(part, names):  # where it makes no difference, it does not matter
                values = [v for t in sorted(kind.cells) if (v := number(t)) is not None]
                if self.tries(part, values) == self.tries(part, [int(v) if v == int(v) else v for v in values]):
                    continue
            raise Stop(f"{column.sql('sqlite')} is a number, and SQLite puts 101 into a text as 101.0. Write CAST({column.sql('sqlite')} AS TEXT) there, which gives 101")

    def ranked(self, kind: Kind | None) -> None:
        if kind and (kind.what in {"amounts", "days", "both"} or kind.what == "codes" and not kind.itself):
            raise Stop(kind.say)

    def apart(self, kinds: Iterable[Kind | None]) -> None:
        """Each of these goes by its letters: what is one amount or one day must not stand there in two ways."""
        for kind in kinds:
            if kind and kind.what != NUMBER.what and kind.twice:
                raise Stop(kind.say if kind.what == "both" else f"one {'day' if kind.what == 'days' else 'amount'} is written in two ways here, and would count as two. {kind.say}")
            if kind and not kind.itself and kind.what in {"words", "codes", "days"}:  # of the columns themselves the notes of the table say it
                self.note(alike(kind))

    def compared(self, left: Any, right: Any, names: _Names, end: bool | None = None) -> None:
        a, b = self.kind(left, names), self.kind(right, names)
        for one, other in ((a, b), (b, a)):
            if one and one.what in {"amounts", "days", "both"} or one and one.what != NUMBER.what and other and other.what == NUMBER.what:
                raise Stop(one.say)
        for one, other, side in ((a, b, right), (b, a, left)):
            # SQLite asks the column on the left how it is ranked, and the one on the right only when the left is no column.
            if one and one.what == "codes" and not (a and a.what == "codes" and a.itself or a is None and one.itself):
                raise Stop(one.say)
            if one and (text := _text(side)) is not None and not one.fits(text, one.in_steps):
                there = one.as_there(text) or " or ".join(map(quoted, one.looks_like(text)[:1]))
                raise Stop(one.eg + (f". Write {there} in place of {quoted(text)}" if there else ""))
            if one and one.what == "words" and not one.like and (text := _text(side)) and len(text) > 4 and _PART_OF_A_DAY.fullmatch(text) and _no_days(one.cells):
                raise Stop(f"{one.where} holds words, and beside a day they go by their letters{_what_stands(one, text)}. If there are days among them, use dmy({one.sql}, NULL)")
            if one and one.wordy and (text := _text(side)) is not None and (like := [t for t in one.looks_like(text) if t != text]):
                self.note(f"{quoted(text)} and {quoted(min(like))} in {one.where} look like one, but are two in a range")
            self.beside(one, side)
            if end is not None and end == (one is a):
                self.whole_day(one, side, other)
        if a and b and {a.what, b.what} <= {"words", "codes"}:
            for one, other in ((a, b), (b, a)):
                if one.what == "words" and (odd := next((t for t in sorted(other.cells) if not one.fits(t, a.in_steps)), "")):
                    raise Stop(f"{one.eg}. In {other.where} stands {quoted(odd)}. Go by the numbers in them with COLLATE by_steps behind the left side")
            if two := next(((t, there[0]) for t in sorted(a.cells - b.cells) if (there := b.looks_like(t))), None):
                self.note(f"{quoted(two[0])} ({a.where}) and {quoted(two[1])} ({b.where}) look like one, but are two in a range")

    def beside(self, one: Kind | None, side: Any) -> None:
        """For SQLite every text is more than every number: 900 >= '1,200' is no, and so is 5000 >= '1,200'."""
        text = _text(side)
        if one is None or one.what != NUMBER.what or text is None:
            return
        if one.itself and READ.fullmatch(text):
            if numbered([text, *one.cells]):  # item 1.10 is looked for, and only 1.1 and 1.9 stand there
                raise AsText(one)
            return
        if READ.fullmatch(text) or plain(text) is not None or NUMBER_AND_WORD.fullmatch(text.strip()):
            value = plain(text)
            raise Stop(f"a number is compared with the text {text!r}. Write a number there, without quotes" + (f": {value:.15g}" if value is not None else ""))

    def whole_day(self, kind: Kind | None, side: Any, other: Kind | None) -> None:
        """2026-12-31 18:30 comes after 2026-12-31. Up to a day is without that day, as soon as there are times behind the days."""
        if not kind or kind.what != "words" or not kind.like:
            return
        text = _text(side)
        if text is None and other and len(other.cells) == 1:
            text = min(other.cells)
        if text is not None:
            longer = [t for t in kind.cells if t != text and t.startswith(text) and not t[len(text)].isdigit()] if _PART_OF_A_DAY.fullmatch(text) else []
        elif isinstance(side, (exp.Date, exp.CurrentDate)) or isinstance(side, exp.Anonymous) and side.name.upper() == "DATE":
            text, longer = "that day", [t for t in kind.cells if ISO.fullmatch(t) and len(t) > 10]
        else:
            return
        if longer:
            use = f"date({kind.sql})" if len(text) in (8, 10) else f"substr({kind.sql}, 1, {len(text)})"
            raise Stop(f"{kind.where} holds more than {text!r}, for example {min(longer)!r}, and that comes after it. For all of it use {use}")

    def same(self, part: Any, sides: list[Any], names: _Names) -> None:
        """No row is like an amount or a day that is written in another way, and no text is like a number."""
        if any(isinstance(side, exp.Tuple) for side in sides) or part.args.get("field") is not None:
            raise LookupError("tuple")
        pattern = isinstance(part, (exp.Like, exp.Glob))
        (one, first), *rest = [(side, self.kind(side, names)) for side in sides if side is not None]
        for other, second in rest:
            for kind, side in ((first, other), (second, one)):
                if not kind or isinstance(side, exp.Null):
                    continue
                text = _text(side)
                if isinstance(side, exp.Boolean) and kind.what != NUMBER.what:
                    raise Stop(f"{kind.where} holds text, and for SQLite {side.sql().upper()} is a number, so no text is like it. {_yes(kind, side.this)}")
                if not pattern:
                    self.beside(kind, side)
                    self.whole_day(kind, side, second if kind is first else first)
                if kind.what != NUMBER.what and (isinstance(side, exp.Literal) and not side.is_string or kind.what == "days" and not kind.as_iso and text is not None and re.match(r"\d{4}-\d\d", text)):
                    raise Stop(kind.say)
            if not pattern:
                self.beside_each_other(self.column(one, first, names), self.column(other, second, names))
        out = isinstance(part, (exp.NEQ, exp.NullSafeNEQ)) or isinstance(part.parent, exp.Not) or bool(part.args.get("negate"))
        if pattern:
            if (text := _text(rest[0][0])) is not None:
                self.like(first, text, isinstance(part, exp.Glob))
            return
        nocase = any(isinstance(side, exp.Collate) and side.expression.name.upper() == "NOCASE" for side in sides)
        cared = any(isinstance(side, exp.Expression) and c.name.lower() in names.cared for side in sides for c in (side.find_all(exp.Column) if side is not None else ()))
        self.looked_for(first, [text for side, _ in rest if (text := _text(side)) is not None], out, nocase, cared)
        if _text(one) is not None and len(rest) == 1:
            self.looked_for(rest[0][1], [_text(one) or ""], out, nocase, cared)

    def column(self, side: Any, kind: Kind | None, names: _Names) -> Kind | None:
        """A query beside a column gives the texts of a column as they stand there."""
        return self.query(side, names.given, names)[0][1] if isinstance(side, exp.Query) else kind

    def beside_each_other(self, a: Kind | None, b: Kind | None) -> None:
        """Two columns are held side by side, by their letters. What is one name, amount or day and written in two ways does not come together."""
        if not a or not b or a.what == b.what == NUMBER.what or any(k.blank and not k.filled for k in (a, b)):
            return
        for one, other in ((a, b), (b, a)):
            if one.what in {"amounts", "days"} and (one.where == other.where and one.twice or one.sure and not one.texts):
                raise Stop(one.say)
            if other.what == NUMBER.what:
                self.beside_numbers(one, other)
                return
            if one.what == "days" and one.where != other.where and (other.what == "days" and not set(one.orders) & set(other.orders) or other.cells and all(map(ISO.fullmatch, other.cells))):
                raise Stop(one.say)
            short = next((t for t in other.cells if _PART_OF_A_DAY.fullmatch(t)), "") if one.like and other.like else ""
            if short and (longer := next((t for t in one.cells if len(t) > len(short) and t[: len(short)] in other.cells and ISO.fullmatch(t)), "")):
                raise Stop(f"{longer!r} ({one.where}) and {longer[: len(short)]!r} ({other.where}) are one day, and would not come together here. Take {f'date({one.sql})' if len(short) == 10 else f'substr({one.sql}, 1, {len(short)})'}")
        if a.where == b.where or not a.texts or not b.texts:
            return
        for one, other in ((a, b), (b, a)):
            for text in sorted(one.cells) if {"amounts", "days"} & {a.what, b.what} and not one.items and not other.items else ():
                if (amount := other.also(text)) and (a.sure or b.sure or "days" in (a.what, b.what) or not other.looks_like(text)):
                    kind = one if one.what in {"amounts", "days"} else other
                    raise Stop(f"{text!r} ({one.where}) and {amount[0]!r} ({other.where}) are one {'day' if kind.what == 'days' else 'amount'}, and would not come together here. {kind.say}")
            for text in sorted(one.cells - other.cells) if a.sql[:5].lower() != "same(" or b.sql[:5].lower() != "same(" else ():
                if there := other.looks_like(text):
                    raise Stop(
                        f"{quoted(text)} ({one.where}) and {quoted(there[0])} ({other.where}) look like one, and would not come together here. "
                        "Put both sides through same(x) to take them as one, or one side through CAST(x AS TEXT) to keep them apart"
                    )

    def beside_numbers(self, one: Kind, other: Kind) -> None:
        """A text beside a column of numbers is read by SQLite, as far as it can: 00123 is 123, and 1,200 is nothing."""
        if one.what == "both":
            return
        if not other.itself:  # and beside a number that is worked out it is not read at all
            raise Stop(f"{one.where} is text, and a number is held beside it that is worked out: for SQLite they are never the same. Put CAST(x AS TEXT) around the number, or CAST(x AS REAL) around the text")
        if one.items:
            raise AsText(other)
        if one.what == "amounts" and not (one.texts and other.texts):
            raise Stop(one.say)
        for text in sorted(t for t in one.cells if not READ.fullmatch(t)):
            if text in other.cells or other.also(text):
                raise Stop(one.say)
            if there := other.looks_like(text):
                raise Stop(f"{quoted(text)} ({one.where}) and {quoted(there[0])} ({other.where}) look like one, and would not come together here. Put both sides through same(x) to take them as one")

    def looked_for(self, kind: Kind | None, asked: list[str], out: bool, nocase: bool, cared: bool) -> None:
        """These texts are looked for in a column. What is the same and written in another way would be left out."""
        if not kind or kind.what in {NUMBER.what, "both"} or not asked:
            return
        if nocase and kind.texts:
            kind, asked = replace(kind, texts=[t.lower() for t in kind.texts]), [t.lower() for t in asked]
        for text in asked:
            if kind.blank and text not in kind.cells and (not text.strip() or (NOTHING if kind.wordy else MISSING).fullmatch(text.strip())):
                if not out and not cared:
                    raise Stop(f"a cell without a value is NULL in {kind.where}, also where {quoted(text)} stands in the file. Write {kind.sql} IS NULL")
                continue
            if not kind.texts:
                if kind.sure and worth(text, parts_of(text)) is not None:
                    raise Stop(kind.say)
                continue
            names, amounts = sorted(kind.looks_like(text)), kind.also(text)
            if missed := [t for t in amounts if t not in asked and t not in names]:
                raise Stop(f"{quoted(text)} is found only where it is written just like that, and {quoted(missed[0])} is left out. {kind.say}")
            if missed := [t for t in names if t not in asked and t != text]:
                every = [quoted(t) for t in (*(t for t in dict.fromkeys(asked) if t in kind.cells), *missed[:20])]
                take = f"{'NOT ' if out else ''}IN ({', '.join(every)})" if len(every) > 1 else f"{'<>' if out else '='} {every[0]}"
                if text in kind.cells:
                    raise Stop(f"{quoted(text)} stands in {kind.where} also as {quoted(missed[0])}, and that would be left out. Take {kind.sql} {take}, or CAST({kind.sql} AS TEXT) for this one alone")
                raise Stop(f"{quoted(text)} does not stand in {kind.where}, but {quoted(missed[0])} does" + (f", and also {quoted(missed[1])}" if len(missed) > 1 else "") + f". Take {kind.sql} {take}")
            if kind.what == "words" and not ISO.fullmatch(text) and any(iso(text, order) in kind.cells for order in FIRST):
                raise Stop(f"{quoted(text)} does not stand in {kind.where}. Days are written like {min(filter(ISO.fullmatch, kind.cells))!r} there")
            if text not in kind.cells and text.strip() and kind.what != "days" and not kind.part:
                self.note(f"{quoted(text[:40])} does not stand in {kind.where}{_what_stands(kind, text)}")

    def like(self, kind: Kind | None, pattern: str, letters: bool) -> None:
        """LIKE '%Seri Melur Sdn Bhd%' goes by the points in 'Sdn. Bhd.' as well."""
        star, one = ("*", "?") if letters else ("%", "_")
        if not kind or kind.what == NUMBER.what or not kind.texts or letters and "[" in pattern:
            return
        form = re.compile("".join(".*" if c == star else "." if c == one else re.escape(c) for c in pattern), re.DOTALL | (0 if letters else re.IGNORECASE | re.ASCII))
        others = [text for text in sorted(kind.cells) if not form.fullmatch(text)]
        core, missed = pattern.strip(star), ""
        if star not in core and len(asked := look(core)) > 2:
            begins, ends = pattern[:1] != star, pattern[-1:] != star
            missed = next((text for text in others if _reads(text, asked, begins, ends)), "")
        if len(others) < len(kind.cells):
            if missed:
                self.note(f"{quoted(pattern)} does not find {quoted(missed)} in {kind.where}, which looks like it")
        elif missed:
            raise Stop(f"{quoted(pattern)} finds nothing in {kind.where}, but {quoted(missed)} stands there. Write it as it stands there")
        elif not kind.part:
            self.note(f"{quoted(pattern)} finds nothing in {kind.where}{_what_stands(kind, core)}")

    def order(self, node: Any, given: Named, names: _Names | None) -> None:
        """ORDER BY goes by the names and the places of what the query gives, and only then by the columns of its tables."""
        for term in node.args["order"].expressions if node.args.get("order") else []:
            what = term.this
            while isinstance(what, exp.Paren):
                what = what.this
            steps = isinstance(what, exp.Collate) and what.expression.name.lower() == "by_steps"
            name = what.this if steps else what
            if isinstance(what, exp.Literal) and not what.is_string:
                self.ranked(given[int(what.name) - 1][1])
            elif isinstance(name, exp.Column) and not name.table and name.name.lower() in dict(given):
                kind = next(kind for said, kind in given if said == name.name.lower())
                if not steps or kind and (kind.sure or kind.what in {"days", "both"}):
                    self.ranked(kind)
            elif names is None:
                raise LookupError("order")
            else:
                self.ranked(self.kind(what, names))

    # -- cells without a value -----------------------------------------------------------------------

    def kept(self, node: exp.Select, names: _Names) -> set[tuple[str, str]]:
        """The columns in which this query lets no blank through, with the tables they are from."""
        out: set[Any] = set()
        where = node.args.get("where")
        for term in [t for j in names.joins if not j.args.get("side") for t in _terms(j.args.get("on"))] + (_terms(where.this) if where else []):
            inside = term.this.unnest() if isinstance(term, exp.Not) else term
            if isinstance(inside, exp.Is) and isinstance(inside.expression, exp.Null):
                out |= set(inside.find_all(exp.Column)) if isinstance(term, exp.Not) else set()
            elif not term.find(exp.Coalesce, exp.Case, exp.If, exp.Is, exp.Or, exp.Query, exp.NullSafeEQ, exp.NullSafeNEQ):
                out |= set(term.find_all(exp.Column))
        return {(names.source_of(c), c.name.lower()) for c in out}

    def blanks(self, node: exp.Select, names: _Names) -> None:
        """status <> 'paid' is not true for a cell without a status, and x NOT IN (a list with a blank) is true for nothing."""
        for part in list(_here(node)):
            inside = part.this.unnest() if isinstance(part, exp.Not) else part
            if isinstance(part, exp.Not) and isinstance(inside, exp.In):
                query = inside.args.get("query")
                kind = self.query(query, names.given, names)[0][1] if query is not None else None
                if kind and kind.blank:
                    raise Stop(f"{kind.where} has {_count(kind.blank, 'cell')} without a value, and NOT IN finds nothing at all then. Add WHERE {kind.sql} IS NOT NULL to the SELECT inside")
                if any(isinstance(e, exp.Null) for e in inside.expressions):
                    raise Stop("NOT IN with NULL in the list finds nothing at all. Take NULL out of it")
            if not (isinstance(part, exp.NEQ) or isinstance(part, exp.Not) and isinstance(inside, (exp.EQ, exp.In, exp.Like, exp.Glob)) or isinstance(part, exp.Like) and part.args.get("negate")):
                continue
            side = inside.args.get("expression") if isinstance(inside.this, exp.Literal) else inside.this
            for column in side.find_all(exp.Column) if side is not None else ():
                kind = names.find(column) if column.name.lower() not in names.cared and names.source_of(column) else None
                if kind and kind.blank and (kind.what != NUMBER.what or not kind.filled):
                    self.note(f"{kind.where} has no value in {kind.blank} of {_count(kind.blank + kind.filled, 'row')}, and this condition leaves {'it' if kind.blank == 1 else 'them'} out. To take {'it' if kind.blank == 1 else 'them'} too, add OR {kind.sql} IS NULL")

    # -- two tables ----------------------------------------------------------------------------------

    def pairs(self, node: exp.Select, names: _Names) -> None:
        """Which columns of two tables are held together here, and who is left out or comes twice by that."""
        where = _terms(node.args["where"].this) if node.args.get("where") else []
        loose = [j for j in names.joins if j.args.get("side")]
        held = [(t, False) for j in names.joins if j not in loose for t in _terms(j.args.get("on"))] + [(t, False) for t in where]
        held += [(t, True) for j in loose if str(j.args["side"]).upper() == "LEFT" for t in _terms(j.args.get("on"))]
        for term, left in held:
            if isinstance(term, exp.EQ):
                self.pair(node, names, term.this, term.expression, left)
        for name, left in [(i.name, j in loose) for j in names.joins for i in j.args.get("using") or []]:
            some = [alias for alias, columns in names.sources if any(said == name.lower() for said, _ in columns)]
            for a, b in zip(some, some[1:], strict=False):
                self.pair(node, names, exp.column(name, table=a, quoted=True), exp.column(name, table=b, quoted=True), left)
        if len(names.items) > 1:
            for alias in sorted({min(some) for some in self.added(node, names) if len(some) == 1}):
                self.comes_twice(node, names, alias)

    def added(self, node: exp.Select, names: _Names, blanks: bool = True) -> list[set[str]]:
        """The tables that each sum and each count of this query goes over. Without ``blanks``: only where it does not say what a blank is."""
        counted = [f for f in _here(node) if isinstance(f, (exp.Sum, exp.Avg, exp.Count)) and not isinstance(f.this, exp.Distinct) or isinstance(f, exp.Anonymous) and f.name.upper() == "TOTAL"]
        return [some for f in counted if (some := {names.source_of(c) for c in f.find_all(exp.Column) if blanks or c.name.lower() not in names.cared})]

    def pair(self, node: exp.Select, names: _Names, one: Any, other: Any, left: bool) -> None:
        a, b = _Side(self, names, one), _Side(self, names, other)
        if not a.alias or not b.alias or a.alias == b.alias or not a.kind or not b.kind:
            return
        if left and list(names.items).index(a.alias) > list(names.items).index(b.alias):
            a, b = b, a
        if not left or any(b.alias in some for some in self.added(node, names, False)) or self.filters(node, names, b, False):
            for mine, his in [(a, b)] if left else [(a, b), (b, a)]:
                self.alone(node, names, mine, his, left)

    def filters(self, node: exp.Select, names: _Names, side: _Side, only: bool = True) -> list[Any]:
        """The conditions on this table alone, or all those that have one of its columns in them."""
        out = []
        for term in _terms(node.args["where"].this) if node.args.get("where") else []:
            tables = {names.source_of(c) for c in term.find_all(exp.Column)}
            if tables and not term.find(exp.Query) and (tables == {side.alias} if only else side.alias in tables and not term.find(exp.Is)):
                out.append(term)
        return out

    def rows(self, node: exp.Select, names: _Names, side: _Side, more: str = "") -> str:
        """FROM one of the tables of this query, WHERE what is asked of it alone."""
        item = names.items[side.alias].copy()
        item.set("joins", None)
        terms = [f"{side.sql} IS NOT NULL", *(f"({t.sql('sqlite')})" for t in self.filters(node, names, side)), *([more] if more else [])]
        return f"FROM {item.sql('sqlite')} WHERE {' AND '.join(terms)}"

    def asks(self, sql: str) -> list[Any] | None:
        self.questions += 1
        if self.ask is None or None in self.ctes.values() or self.questions > QUESTIONS:
            return None
        ctes = ", ".join(cte.sql("sqlite") for cte in self.ctes.values())
        return self.ask(f"{f'WITH RECURSIVE {ctes} ' if ctes else ''}{sql}")

    def alone(self, node: exp.Select, names: _Names, mine: _Side, his: _Side, left: bool) -> None:
        """A JOIN leaves out what stands in one of two columns only. That is no mistake, but somebody has to hear it."""
        kind, partner = mine.kind, his.kind
        if not kind or not partner or not kind.texts or not partner.texts:
            return
        some = NUMBER.what in (kind.what, partner.what)
        a, b = ({_as_number(t) if some else t for t in k.cells} for k in (kind, partner))
        lost, of = sorted(a - b, key=str), f" of {len(a)}"
        if not (mine.plain and his.plain) or self.filters(node, names, his) or lost and self.filters(node, names, mine):
            found = self.asks(f"SELECT DISTINCT {mine.sql} {self.rows(node, names, mine, f'{mine.sql} NOT IN (SELECT {his.sql} {self.rows(node, names, his)})')}")
            if found is None and not (mine.plain and his.plain):
                return
            lost, of = (sorted((row[0] for row in found), key=str), "") if found is not None else (lost, of)
        if lost:
            does = "The LEFT JOIN has blanks for them, and a sum or a condition leaves them out" if left else "The JOIN leaves them out"
            here, there = (kind.where, partner.where) if kind.table != partner.table else (mine.sql, his.sql)
            self.note(f"{len(lost)}{of} in {here} are not in {there}, for example {written(lost[0])[:40]!r}. {does}")
        if kind.blank and mine.plain and mine.column and not left and not self.filters(node, names, mine):
            self.note(f"{_count(kind.blank, 'row')} of {kind.table} without a value in {kind.sql}: the JOIN leaves {'it' if kind.blank == 1 else 'them'} out")

    def comes_twice(self, node: exp.Select, names: _Names, alias: str) -> None:
        """An invoice with two payments comes twice in their JOIN, and SUM(amount) counts it twice. So how often does each row of this table come?"""
        item = names.items.get(alias)
        if not isinstance(item, exp.Table) or item.name.lower() in names.given:
            return
        tree = node.copy()
        keys = [c for j in names.joins for c in (j.args["on"].find_all(exp.Column) if j.args.get("on") else ()) if names.source_of(c) == alias]
        shown = keys[0].sql("sqlite") if keys else "NULL"
        for part in ("with_", "with", "group", "having", "order", "limit", "offset", "distinct", "windows"):
            tree.set(part, None)
        mine = f"{exp.to_identifier(alias, quoted=True).sql('sqlite')}.rowid"
        tree.set("expressions", [sqlglot.parse_one(f"SELECT {shown}, COUNT(*)", read="sqlite").expressions[n] for n in (0, 1)])
        found = self.asks(f"{tree.sql('sqlite')} GROUP BY {mine} HAVING {mine} IS NOT NULL AND COUNT(*) > 1 ORDER BY 2 DESC LIMIT 1")
        if found is None:
            self.note(f"nobody could look whether rows of {alias} come more than once in this JOIN: it is too large for that. A sum or a count of {alias} would count them each time")
        elif found:
            eg = f" (the one with {written(found[0][0])[:40]!r} comes {found[0][1]} times)" if found[0][0] is not None else ""
            self.notes.insert(0, f"rows of {alias} come more than once in this JOIN{eg}, and a sum or a count of {alias} counts them each time. Add up the other table first, in a SELECT of its own")


class _Side:
    """One side of what is held together, such as t.who or LOWER(t.who): whose it is, and what stands there."""

    def __init__(self, check: Check, names: _Names, node: Any) -> None:
        some = {names.source_of(c) for c in node.find_all(exp.Column)}
        self.alias = some.pop() if len(some) == 1 and not node.find(exp.Query) else ""
        self.sql = node.sql("sqlite")
        self.kind = check.kind(node, names) if self.alias else None
        self.column = isinstance(node, exp.Column)
        item = names.items.get(self.alias)
        self.plain = isinstance(item, exp.Table) and item.name.lower() not in names.given


def _no_days(texts: frozenset[str]) -> bool:
    """COD and cash, or 31/11/2026 and not one day that there is. The codes 1100-02 and 5-01 are something else."""
    return 2 * sum(any(map(str.isdigit, t)) for t in texts) < len(texts) or any(map(LIKE_A_DAY.fullmatch, texts))


def _as_number(text: str) -> Any:
    return float(text) if READ.fullmatch(text) else text if (value := number(text)) is None else value


def _yes(kind: Kind, true: bool) -> str:
    """How true or false is written there."""
    words = ("true", "yes", "y") if true else ("false", "no", "n")
    if hit := next((t for t in sorted(kind.cells) if t.lower() in words), ""):
        return f"Write {kind.sql} = {quoted(hit)}"
    return f"Compare it with a text that stands there{_what_stands(kind, '')}"


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


NUMBER_AND_WORD = re.compile(r"\(?\s*[+-]?\s*[^\d\s()+-]{0,6}\s*[+-]?\s*\d[\d.,]*\s*(?:[^\d\s()+-][^\d\s()]{0,7})?\s*-?\)?")


def _reads(text: str, asked: str, begins: bool, ends: bool) -> bool:
    """Does this text have these words in it, whatever stands between them? Seri Melur Sdn. Bhd. has melursdnbhd, from the beginning of a word."""
    words = [look(w) for w in re.split(r"[\s.,_'\"()/-]+", text) if w]
    rests = ["".join(words[n:]) for n in range(1 if begins else len(words))]
    return any(rest == asked or not ends and rest.startswith(asked) for rest in rests)


def _what_stands(kind: Kind, text: str) -> str:
    """What does stand there: all of it when that is little, and what is most like it when it is more."""
    some = sorted(kind.cells)
    if len(some) <= 8:
        return f". There is {', '.join(quoted(t[:40]) for t in some if t)}"
    near = difflib.get_close_matches(text, some, 2, 0.75) if len(some) <= 2000 else []
    return f". There is {' and '.join(quoted(t[:40]) for t in near)}" if near else ""


def refused(sql: str, tables: Mapping[str, Named], notes: list[str] | None = None, ask: Callable[[str], list[Any] | None] | None = None, shown: list[set[str] | None] | None = None) -> str:
    """Why this query is not answered, or ''. ``tables``: each name that it uses, with the kinds of the columns. ``notes`` gets what to know with the
    answer, and ``shown`` the names of the columns that are used, or None for all of them."""
    if not tables:
        return ""
    check = Check(tables, ask)
    try:
        check.query(check.worked_out(sqlglot.parse_one(sql, read="sqlite")), {}, None)
        if notes is not None:
            notes += check.notes
        if shown is not None:
            shown.append(check.shown)
        return ""
    except Stop as why:
        return str(why)
    except (sqlglot.errors.SqlglotError, LookupError, ValueError, TypeError, AttributeError, RecursionError):
        # What cannot be followed is not answered where it matters.
        hard = next((k for columns in tables.values() for _, k in columns if k and k.what not in {"number", "words"}), None)
        return f"this SELECT is written in a way that cannot be checked, so write it in plainer steps. {hard.say}" if hard else ""
    finally:
        if check._side is not None:
            check._side.close()
