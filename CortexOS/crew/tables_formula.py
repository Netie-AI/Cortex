"""A formula in a column of a table: a small parser, and one function that works it out.

No ``eval`` and no Python names: what is not in this file cannot be written in a formula. The words are
those of a sheet: ``[Price] * [Pieces]``, ``if([In stock] <= [Order again at], "Order", "")``,
``days([Runs out], today())``, ``sum([Movements].[Pieces])``.

What cannot be worked out is said, never shown as 0. ``Bad`` is a mistake ("Cannot divide by 0"),
``Blank`` is a formula that waits for an empty cell. Numbers are ``Decimal`` from end to end, and an
amount keeps its currency: two currencies are never added.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
)
from typing import Any, Protocol

MAX_TEXT = 1000  # as a person writes it. With ids in place of names it is longer, and that is never refused
MAX_PARTS = 300
MAX_DEPTH = 40
MAX_WORDS = 2000  # letters in one worked-out text
_MATH = Context(prec=28, rounding=ROUND_HALF_UP, Emax=60, Emin=-60, traps=[DivisionByZero, InvalidOperation, Overflow])


class Wrong(ValueError):
    """The formula itself cannot be read. ``at`` is the place in it, for the page."""

    def __init__(self, text: str, at: int = 0) -> None:
        super().__init__(text)
        self.at = at


class Bad(Exception):
    """This cell cannot be worked out. The text is one plain sentence."""


class Blank(Exception):
    """This cell waits for another one that is empty."""


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str


@dataclass(frozen=True)
class Token:
    kind: str  # num, text, name, word, op, end
    text: str
    at: int
    end: int


Node = tuple[Any, ...]
#: What a column holds: number, money, date, yes, text
Kind = str

FUNCTIONS: dict[str, tuple[int, int, str, str]] = {
    # name: fewest parts, most parts, how it is written, what it does
    "if": (2, 3, 'if([Stock] < 5, "Order", "")', "One answer when it is so, another when not"),
    "days": (2, 2, "days([Runs out], today())", "Days from the second date to the first"),
    "sum": (1, 20, "sum([Movements].[Pieces])", "Adds up linked rows, or several columns. Empty ones are left out"),
    "count": (1, 20, "count([Movements])", "How many linked rows, or how many cells are filled or ticked"),
    "average": (1, 20, "average([Visits].[Minutes])", "The filled ones added up and divided by how many there are"),
    "min": (1, 20, "min([Price], [Offer])", "The smallest, or the earliest date"),
    "max": (1, 20, "max([Visits].[Date])", "The largest, or the latest date"),
    "round": (1, 2, "round([Price] / 3, 2)", "Rounded to so many places"),
    "today": (0, 0, "today()", "The date of today"),
    "empty": (1, 1, "empty([Phone])", "Yes when nothing is in it"),
    "and": (1, 20, "and([Paid], [Sent])", "Yes when all are so"),
    "or": (1, 20, "or([Late], [Lost])", "Yes when one of them is so"),
    "not": (1, 1, "not([Paid])", "The other way round"),
}
ALIASES = {"avg": "average", "mean": "average", "smallest": "min", "largest": "max", "isblank": "empty", "iferror": ""}
MANY = frozenset({"sum", "count", "average", "min", "max"})  # these take all linked rows at once

_SPACE = re.compile(r"[\s\u00a0\u3000]+")
_NUM = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)")
_WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_OPS = ("<=", ">=", "<>", "!=", "==", "<", ">", "=", "+", "-", "*", "/", "&", "%", "(", ")", ",", ";", ".")
_SAME = {"\u00d7": "*", "\u00f7": "/", "\u2212": "-", "\u2264": "<=", "\u2265": ">=", "\u2260": "<>", "\uff08": "(", "\uff09": ")", "\uff0c": ",", "\uff1b": ";"}
_QUOTES = {'"': '"', "\u201c": "\u201d", "\u201d": "\u201d"}


def tokens(text: str) -> list[Token]:
    """The parts of a formula. A leading ``=`` is what people type in a sheet, and is let go."""
    out: list[Token] = []
    at = 0
    begun = False
    while at < len(text):
        if m := _SPACE.match(text, at):
            at = m.end()
            continue
        c = text[at]
        if not begun:
            begun = True
            if c == "=":
                at += 1
                continue
        if c == "[":
            end = text.find("]", at)
            if end < 0:
                raise Wrong("A name is opened with [ and never closed with ].", at)
            out.append(Token("name", text[at + 1 : end].strip(), at, end + 1))
            at = end + 1
        elif c in _QUOTES:
            end = at + 1
            said = ""
            while end < len(text) and text[end] not in {_QUOTES[c], '"'}:
                said += text[end]
                end += 1
            if end >= len(text):
                raise Wrong("Some words are opened with a quote mark and never closed.", at)
            out.append(Token("text", said, at, end + 1))
            at = end + 1
        elif c in _SAME:
            out.append(Token("op", _SAME[c], at, at + 1))
            at += 1
        elif m := _NUM.match(text, at):
            out.append(Token("num", m[0], at, m.end()))
            at = m.end()
        elif m := _WORD.match(text, at):
            out.append(Token("word", m[0].lower(), at, m.end()))
            at = m.end()
        else:
            op = next((o for o in _OPS if text.startswith(o, at)), "")
            if not op:
                raise Wrong(f"{c!r} cannot be used in a formula.", at)
            out.append(Token("op", {"!=": "<>", "==": "=", ";": ","}.get(op, op), at, at + len(op)))
            at += len(op)
    out.append(Token("end", "", len(text), len(text)))
    return out


class Names(Protocol):
    """Turns what stands between [ ] into ids. ``tables_store`` knows the columns."""

    def column(self, name: str) -> str: ...
    def far(self, name: str) -> str: ...
    def far_column(self, link: str, name: str) -> str: ...
    def whole(self, name: str) -> str:
        """The id of a column of links, for ``count([Movements])``, or ``Wrong``: a plain column is counted as one cell."""
        ...


class _Parser:
    def __init__(self, text: str, names: Names) -> None:
        self.text, self.names = text, names
        self.all, self.i, self.parts, self.depth = tokens(text), 0, 0, 0
        self.swaps: list[tuple[int, int, str]] = []  # where a name stood, and its id

    @property
    def now(self) -> Token:
        return self.all[self.i]

    def take(self, *ops: str) -> str:
        t = self.now
        if t.kind == "op" and t.text in ops:
            self.i += 1
            return t.text
        return ""

    def need(self, op: str, why: str) -> None:
        if not self.take(op):
            raise Wrong(why, self.now.at)

    def node(self, *parts: Any) -> Node:
        self.parts += 1
        if self.parts > MAX_PARTS:
            raise Wrong("This formula has too many parts. Split it over two columns.")
        return parts

    def whole(self) -> Node:
        if self.now.kind == "end":
            raise Wrong("Write a formula, such as [Price] * [Pieces].")
        got = self.compare()
        if self.now.kind != "end":
            t = self.now
            raise Wrong(f"{self.text[t.at : t.end]!r} is not expected here. Is a sign such as + or a comma missing before it?", t.at)
        return got

    def compare(self) -> Node:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Wrong("There are too many brackets inside each other.", self.now.at)
        left = self.joined()
        if op := self.take("<=", ">=", "<>", "<", ">", "="):
            left = self.node("op", op, left, self.joined())
            if self.now.kind == "op" and self.now.text in {"<=", ">=", "<>", "<", ">", "="}:
                raise Wrong("Compare two things at a time. For between, write and([A] > 1, [A] < 9).", self.now.at)
        self.depth -= 1
        return left

    def _chain(self, ops: tuple[str, ...], part: Callable[[], Node]) -> Node:
        left = part()
        while op := self.take(*ops):
            left = self.node("op", op, left, part())
        return left

    def joined(self) -> Node:
        return self._chain(("&",), self.added)

    def added(self) -> Node:
        return self._chain(("+", "-"), self.times)

    def times(self) -> Node:
        return self._chain(("*", "/"), self.signed)

    def signed(self) -> Node:
        flips = 0
        while op := self.take("-", "+"):
            flips += op == "-"
        got = self.atom()
        while self.take("%"):
            got = self.node("op", "/", got, ("num", Decimal(100)))
        return self.node("neg", got) if flips % 2 else got

    def atom(self) -> Node:
        t = self.now
        if t.kind == "end":
            raise Wrong("The formula stops too early. Something is missing at the end.", t.at)
        self.i += 1
        if t.kind == "num":
            return self.node("num", Decimal(t.text))
        if t.kind == "text":
            return self.node("text", t.text)
        if t.kind == "name":
            return self.name(t)
        if t.kind == "op" and t.text == "(":
            got = self.compare()
            self.need(")", "A bracket ( is not closed.")
            return got
        if t.kind == "word":
            if t.text in {"yes", "true", "no", "false"} and not (self.now.kind == "op" and self.now.text == "("):
                return self.node("yes", t.text in {"yes", "true"})
            return self.call(t)
        self.i -= 1
        raise Wrong(f"{t.text!r} is not expected here. Something is missing before it.", t.at)

    def _id(self, t: Token, given: str) -> str:
        self.swaps.append((t.at, t.end, f"[#{given}]"))
        return given

    def _find(self, t: Token, look: Callable[[str], str]) -> str:
        try:
            return self._id(t, look(t.text))
        except Wrong as exc:
            raise Wrong(str(exc), t.at) from None

    def name(self, t: Token) -> Node:
        if self.take("."):
            other = self.now
            if other.kind != "name":
                raise Wrong("After the point comes a column of the linked rows, such as [Movements].[Pieces].", other.at)
            self.i += 1
            link = self._find(t, self.names.far)
            return self.node("far", link, self._find(other, lambda n: self.names.far_column(link, n)))
        return self.node("col", self._find(t, self.names.column))

    def call(self, t: Token) -> Node:
        name = ALIASES.get(t.text, t.text)
        if name not in FUNCTIONS:
            if self.now.kind == "op" and self.now.text == "(":
                raise Wrong(f"There is nothing called {t.text!r}. You can use: {', '.join(FUNCTIONS)}.", t.at)
            raise Wrong(f"What is {t.text!r}? A column stands in square brackets, such as [Price], and words stand in quote marks.", t.at)
        self.need("(", f"After {name} comes a bracket, such as {FUNCTIONS[name][2]}.")
        parts: list[Node] = []
        if not self.take(")"):
            while True:
                # A whole set of linked rows: count([Movements])
                here, after = self.now, self.all[min(self.i + 1, len(self.all) - 1)]
                if name == "count" and here.kind == "name" and after.kind == "op" and after.text in {",", ")"} and (link := self._link(here)):
                    self.i += 1
                    parts.append(self.node("rows", link))
                else:
                    parts.append(self.compare())
                if self.take(")"):
                    break
                self.need(",", f"{name} needs a comma or a closing bracket here.")
        few, most, how, _ = FUNCTIONS[name]
        if not few <= len(parts) <= most:
            raise Wrong(f"{name} is written like this: {how}.", t.at)
        return self.node("call", name, tuple(parts))

    def _link(self, t: Token) -> str:
        try:
            link = self.names.whole(t.text)
        except Wrong:
            return ""
        return self._id(t, link)


def parse(text: str, names: Names) -> tuple[Node, str]:
    """What a person wrote: (the formula as a tree, the same text with ids where names stood, so a new name changes nothing)"""
    if len(text) > MAX_TEXT:
        raise Wrong(f"This formula is too long. Keep it under {MAX_TEXT:,} letters.")
    return parse_kept(text, names)


def parse_kept(text: str, names: Names) -> tuple[Node, str]:
    """The same for a formula that is kept already. Its ids are longer than the names were, so its length says nothing."""
    p = _Parser(text, names)
    tree = p.whole()
    kept = text
    for at, end, given in sorted(p.swaps, reverse=True):
        kept = kept[:at] + given + kept[end:]
    return tree, kept.strip().removeprefix("=").strip()


def parts(tree: Node) -> int:
    """How many small steps it takes to work this out once."""
    kind = tree[0]
    if kind == "op":
        return 1 + parts(tree[2]) + parts(tree[3])
    if kind == "neg":
        return 1 + parts(tree[1])
    return 1 + sum(map(parts, tree[2])) if kind == "call" else 1


def uses(tree: Node) -> set[tuple[str, str]]:
    """(link, column) for everything it reads. A column of its own row has an empty link."""
    kind = tree[0]
    if kind == "col":
        return {("", tree[1])}
    if kind == "far":
        return {(tree[1], tree[2]), ("", tree[1])} if ":" not in tree[1] else {(tree[1], tree[2])}
    if kind == "rows":  # how many are linked: the link cell of its own row counts, unless the link stands in the other table
        return {(tree[1], ""), ("", tree[1])} if ":" not in tree[1] else {(tree[1], "")}
    if kind == "op":
        return uses(tree[2]) | uses(tree[3])
    if kind == "neg":
        return uses(tree[1])
    if kind == "call":
        return set().union(*map(uses, tree[2])) | ({("", "today")} if tree[1] == "today" else set())
    return set()


def texts(tree: Node) -> list[str]:
    """The words between quotes."""
    if tree[0] == "text":
        return [str(tree[1])]
    below = tree[2:] if tree[0] == "op" else tree[1:] if tree[0] == "neg" else tree[2] if tree[0] == "call" else ()
    return [t for part in below if isinstance(part, tuple) for t in texts(part)]


def gives(tree: Node, kind_of: Callable[[str, str], Kind]) -> Kind:
    """What kind of answer this makes, for the page and for rules. ``kind_of(link, column)``."""
    kind = tree[0]
    if kind == "num":
        return "number"
    if kind in {"text", "yes"}:
        return str(kind)
    if kind == "wrong":
        return "text"
    if kind == "col":
        return kind_of("", tree[1])
    if kind == "far":
        return kind_of(tree[1], tree[2])
    if kind == "rows":
        return "number"
    if kind == "neg":
        return gives(tree[1], kind_of)
    if kind == "op":
        op, a, b = tree[1], gives(tree[2], kind_of), gives(tree[3], kind_of)
        if op == "&":
            return "text"
        if op in {"<", ">", "<=", ">=", "=", "<>"}:
            return "yes"
        if "date" in (a, b):
            return "number" if a == b else "date"
        if a == b == "money":
            return "number" if op == "/" else "money"
        return "money" if "money" in (a, b) else "number"
    name, parts = tree[1], tree[2]
    if name == "if":
        kinds = {gives(p, kind_of) for p in parts[1:] if p != ("text", "")}
        return kinds.pop() if len(kinds) == 1 else "text"
    if name in {"sum", "average", "min", "max", "round"}:
        return gives(parts[0], kind_of)
    return {"days": "number", "count": "number", "today": "date"}.get(name, "yes")


# -- working it out ------------------------------------------------------------


class Row(Protocol):
    """The row a formula is worked out for."""

    today: date

    def column(self, column: str) -> Any: ...
    def far(self, link: str, column: str) -> list[Any]: ...
    def over(self, name: str, link: str, column: str) -> Any: ...
    def rows(self, link: str) -> list[str]: ...
    def called(self, link: str, column: str) -> str: ...


_WHAT = {"+": "added", "-": "taken away", "*": "multiplied", "/": "divided"}


def _said(value: Any) -> str:
    if isinstance(value, bool):
        return "a yes or no"
    if isinstance(value, date):
        return "a date"
    if isinstance(value, Money):
        return "an amount"
    if isinstance(value, str):
        return f"the words {value[:30]!r}" if value else "nothing"
    return "a number" if isinstance(value, Decimal) else "several rows"


def shown(value: Any) -> str:
    """A value as words, for joining with & and for a text column."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Money):
        return f"{value.currency} {value.amount:,.2f}".strip()
    if isinstance(value, Decimal):
        return format(value.normalize() if value == value.to_integral_value() and value.adjusted() < 28 else value, "f")
    if isinstance(value, list):
        return ", ".join(map(shown, value))
    return value.isoformat() if isinstance(value, date) else str(value)


def _label(node: Node, row: Row) -> str:
    if node[0] == "col":
        return row.called("", node[1])
    if node[0] == "far":
        return row.called(node[1], node[2])
    return "what stands under the line" if node[0] != "call" else node[1]


def _math(op: str, a: Any, b: Any, what: str = "") -> Any:
    if isinstance(a, bool) or isinstance(b, bool) or isinstance(a, str) or isinstance(b, str) or isinstance(a, list) or isinstance(b, list):
        odd = a if isinstance(a, bool | str | list) else b
        raise Bad(f"{_said(odd)[:1].upper()}{_said(odd)[1:]} cannot be {_WHAT[op]}.")
    if isinstance(a, date) or isinstance(b, date):
        return _dates(op, a, b)
    x, y = (v.amount if isinstance(v, Money) else v for v in (a, b))
    coins = {v.currency for v in (a, b) if isinstance(v, Money)}
    if len(coins) > 1:
        raise Bad(f"These are in {' and '.join(sorted(c or 'no currency' for c in coins))}, so they cannot be put together.")
    if op == "/" and y == 0:
        raise Bad(f"Cannot divide by 0: {what} is 0." if what else "Cannot divide by 0.")
    both = isinstance(a, Money) and isinstance(b, Money)
    if op == "*" and both:
        raise Bad("Two amounts of money cannot be multiplied.")
    if op == "/" and isinstance(b, Money) and not both:
        raise Bad("A number cannot be divided by an amount of money.")
    try:
        got = {"+": _MATH.add, "-": _MATH.subtract, "*": _MATH.multiply, "/": _MATH.divide}[op](x, y)
    except DecimalException as exc:
        raise Bad("This number is too large to work out.") from exc
    return Money(got, coins.pop()) if coins and not (op == "/" and both) else got


def _dates(op: str, a: Any, b: Any) -> Any:
    if isinstance(a, date) and isinstance(b, date):
        if op == "-":
            return Decimal((a - b).days)
        raise Bad(f"Two dates cannot be {_WHAT[op]}. To get the days between them, use days([Later], [Earlier]).")
    day, n = (a, b) if isinstance(a, date) else (b, a)
    if op not in "+-" or not isinstance(n, Decimal) or (op == "-" and day is b):
        raise Bad("With a date you can add days, take days away, or count the days to another date.")
    if n != n.to_integral_value():
        raise Bad("Only whole days can be added to a date.")
    try:
        return day + timedelta(days=int(n if op == "+" else -n))
    except (OverflowError, ValueError) as exc:
        raise Bad("That date is too far away.") from exc


def compare(op: str, a: Any, b: Any) -> bool:
    """Same kinds only. Empty is the same as no words, and is never smaller or larger than something."""
    if op in {"=", "<>"}:
        a, b = (None if v == "" or v == [] else v for v in (a, b))
        if a is None or b is None:
            return (a is b) is (op == "=")
    if isinstance(a, list) or isinstance(b, list):
        a, b = shown(a), shown(b)
    coins = {v.currency for v in (a, b) if isinstance(v, Money)}
    if len(coins) > 1:
        raise Bad(f"These are in {' and '.join(sorted(coins))}, so they cannot be compared.")
    a, b = (v.amount if isinstance(v, Money) else v.casefold() if isinstance(v, str) else v for v in (a, b))
    if type(a) is not type(b):
        if op in {"=", "<>"}:
            return op == "<>"
        raise Bad(f"{_said(a)[:1].upper()}{_said(a)[1:]} and {_said(b)} cannot be compared.")
    return bool({"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op])


def filled(value: Any) -> bool:
    """Whether a cell counts. A box without its tick does not."""
    return value not in (None, "", []) and value is not False


def _yes(value: Any) -> bool:
    if value is None:
        raise Blank("What it asks about is empty.")
    if isinstance(value, bool):
        return value
    raise Bad(f"This needs a yes or no, such as [Stock] < 5, and got {_said(value)}.")


def over(name: str, values: Iterable[Any]) -> Any:
    """sum, count, average, min or max of these values. Empty ones are left out."""
    values = [v for v in values if filled(v)]
    if name == "count":
        return Decimal(len(values))
    if name in {"min", "max"}:
        if not values:
            raise Blank("There is nothing filled in to compare.")
        best = values[0]
        for v in values[1:]:
            if compare("<" if name == "min" else ">", v, best):
                best = v
        return best
    if any(isinstance(v, date) for v in values):
        raise Bad("Dates cannot be added up.")
    total: Any = Decimal(0)
    for n, v in enumerate(values):
        total = _math("+", total, v) if n or isinstance(v, bool | str | list) else v
    if name == "average":
        if not values:
            raise Blank("There is nothing filled in to take the average of.")
        return _math("/", total, Decimal(len(values)))
    return total


def _many(name: str, parts: tuple[Node, ...], row: Row) -> Any:
    """The same over the parts of a formula. A set of linked rows is asked for as one answer, which the row may know already."""
    if name == "average":
        n = _many("count", parts, row)
        if not n:
            raise Blank("There is nothing filled in to take the average of.")
        return _math("/", _many("sum", parts, row), n)
    got = []
    for p in parts:
        if p[0] == "rows":
            got.append(Decimal(len(row.rows(p[1]))))
        elif p[0] == "far":
            try:
                got.append(row.over(name, p[1], p[2]))
            except Blank:
                if name not in {"min", "max"} or row.over("count", p[1], p[2]):
                    raise
        else:
            value = work(p, row)
            got.append(Decimal(filled(value)) if name == "count" else value)
    return over("sum" if name == "count" else name, got)


def work(node: Node, row: Row) -> Any:
    """The answer for one row. Raises ``Bad`` or ``Blank``."""
    kind = node[0]
    if kind == "wrong":  # what is kept cannot be read: said in its own cells, and nowhere else
        raise Bad(node[1])
    if kind in {"num", "text", "yes"}:
        return node[1]
    if kind == "col":
        return row.column(node[1])
    if kind == "far":
        if (n := len(row.rows(node[1]))) > 1:
            raise Bad(f"{row.called(node[1], node[2])} stands in {n} linked rows. Use sum, count, min or max round it.")
        found = row.far(node[1], node[2])
        return found[0] if found else None
    if kind == "neg":
        return _math("*", _filled(node[1], row), Decimal(-1))
    if kind == "op":
        op = node[1]
        if op == "&":
            text = shown(work(node[2], row)) + shown(work(node[3], row))
            if len(text) > MAX_WORDS:
                raise Bad("This makes a text that is too long.")
            return text
        if op in _WHAT:
            a, b = _filled(node[2], row), _filled(node[3], row)
            return _math(op, a, b, _label(node[3], row) if op == "/" else "")
        a, b = work(node[2], row), work(node[3], row)
        if op not in {"=", "<>"}:
            for part, value in ((node[2], a), (node[3], b)):
                if value is None:
                    raise Blank(f"{_label(part, row)} is empty.")
        return compare(op, a, b)
    return _call(node[1], node[2], row)


def _filled(node: Node, row: Row) -> Any:
    value = work(node, row)
    if value is None or value == "":
        raise Blank(f"{_label(node, row)} is empty.")
    return value


def _call(name: str, parts: tuple[Node, ...], row: Row) -> Any:
    if name == "today":
        return row.today
    if name == "if":
        if _yes(work(parts[0], row)):
            return work(parts[1], row)
        return work(parts[2], row) if len(parts) > 2 else None
    if name == "empty":
        return work(parts[0], row) in (None, "", [])
    if name == "not":
        return not _yes(work(parts[0], row))
    if name in {"and", "or"}:
        got = [_yes(work(p, row)) for p in parts]
        return all(got) if name == "and" else any(got)
    if name == "days":
        a, b = _filled(parts[0], row), _filled(parts[1], row)
        if not (isinstance(a, date) and isinstance(b, date)):
            raise Bad("days needs two dates, the later one first.")
        return Decimal((a - b).days)
    if name == "round":
        value = _filled(parts[0], row)
        places = _filled(parts[1], row) if len(parts) > 1 else Decimal(0)
        if not isinstance(places, Decimal) or places not in range(0, 11) or not isinstance(value, Decimal | Money):
            raise Bad("round needs a number, and 0 to 10 places.")
        amount = value.amount if isinstance(value, Money) else value
        try:
            done = amount.quantize(Decimal(1).scaleb(-int(places)), context=_MATH)
        except DecimalException as exc:
            raise Bad("This number is too large to work out.") from exc
        return Money(done, value.currency) if isinstance(value, Money) else done
    return _many(name, parts, row)
