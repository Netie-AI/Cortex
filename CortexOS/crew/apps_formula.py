"""The sums of a page that calculates. A formula is read here once, and the page gets a finished tree and never a text.

The signs and the way names are written are those of a table (``tables_formula.tokens``): ``[Pieces] * [Item].[Price]``,
``if([Pieces] >= 10, 0.95, 1)``, ``roundup([Boxes] / 40)``. There is no ``eval`` on either side: ``ui/app-run.js`` walks
the tree with the same few rules as ``work`` does here, and a test gives both the same formulas.

Numbers are whole numbers of a billionth of a thousandth (``ONE``), so the page and this file round alike to the last
place. What cannot be worked out is said, never shown as 0.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from CortexOS.crew.tables_formula import Token, Wrong, tokens

ONE = 10**12
MAX_TEXT = 600
MAX_PARTS = 120
MAX_DEPTH = 20
#: A page never shows a longer number than this. It is far past any price.
MOST = 10**24 * ONE
#: name: fewest parts, most parts, how it is written
FUNCTIONS: dict[str, tuple[int, int, str]] = {
    "if": (3, 3, 'if([Pieces] >= 10, "Bulk", "Single")'),
    "round": (1, 2, "round([Total], 2)"),
    "roundup": (1, 2, "roundup([Boxes] / 40)"),
    "rounddown": (1, 2, "rounddown([Metres] / 6)"),
    "min": (1, 12, "min([Offer], [Price])"),
    "max": (1, 12, "max([Days], 1)"),
    "sum": (1, 12, "sum([Line total])"),
    "average": (1, 12, "average([First], [Second])"),
    "and": (2, 12, "and([Pieces] > 1, [Member])"),
    "or": (2, 12, "or([Frozen], [Chilled])"),
    "not": (1, 1, "not([Member])"),
}
MANY = frozenset({"sum", "average", "min", "max"})
Tree = list[Any]


class Wait(Exception):
    """It cannot be worked out with what is filled in. The text is one plain sentence."""


@dataclass(frozen=True)
class Name:
    """One thing a formula can name. ``each``: it stands once in every line of the page."""

    key: str
    kind: str  # num, text, yes, row
    each: bool = False
    fields: Mapping[str, str] = field(default_factory=dict)  # of a row: the name of a column and its kind
    coins: Mapping[str, str] = field(default_factory=dict)  # which columns are money, and in what
    coin: str = ""


class _Reader:
    def __init__(self, text: str, names: Mapping[str, Name], each: bool) -> None:
        if len(text) > MAX_TEXT:
            raise Wrong(f"This sum is too long. Keep it under {MAX_TEXT} letters.")
        self.text, self.names, self.each = text, {k.casefold(): v for k, v in names.items()}, each
        self.said = list(names)
        self.all, self.i, self.parts, self.depth = tokens(text), 0, 0, 0
        self.coins: set[str] = set()
        self.uses: set[str] = set()
        self.inside = 0  # inside sum, average, min or max, where a line's own figure means all lines

    @property
    def now(self) -> Token:
        return self.all[self.i]

    def take(self, *ops: str) -> str:
        t = self.now
        if t.kind == "op" and t.text in ops:
            self.i += 1
            return t.text
        return ""

    def node(self, kind: str, *parts: Any) -> tuple[Tree, str]:
        self.parts += 1
        if self.parts > MAX_PARTS:
            raise Wrong("This sum has too many parts. Make two of it.")
        return [*parts], kind

    def whole(self) -> tuple[Tree, str]:
        if self.now.kind == "end":
            raise Wrong("There is no sum here.")
        got = self.compare()
        if self.now.kind != "end":
            t = self.now
            raise Wrong(f"{self.text[t.at : t.end]!r} is not expected here.", t.at)
        return got

    def compare(self) -> tuple[Tree, str]:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Wrong("There are too many brackets inside each other.", self.now.at)
        left, kind = self.added()
        if op := self.take("<=", ">=", "<>", "<", ">", "="):
            right, other = self.added()
            if kind != other or "many" in (kind, other) or (kind != "num" and op not in {"=", "<>"}):
                raise Wrong(f"{_a(kind)} and {_a(other).lower()} cannot be compared with {op}.")
            left, kind = self.node("yes", op, left, right)
        self.depth -= 1
        return left, kind

    def _chain(self, ops: tuple[str, ...], part: Callable[[], tuple[Tree, str]]) -> tuple[Tree, str]:
        left, kind = part()
        while op := self.take(*ops):
            right, other = part()
            for k in (kind, other):
                if k != "num":
                    raise Wrong(f"{_a(k)} cannot be used with {op}.")
            left, kind = self.node("num", op, left, right)
        return left, kind

    def added(self) -> tuple[Tree, str]:
        if self.now.kind == "op" and self.now.text == "&":
            raise Wrong("Words cannot be joined here.")
        return self._chain(("+", "-"), self.times)

    def times(self) -> tuple[Tree, str]:
        return self._chain(("*", "/"), self.signed)

    def signed(self) -> tuple[Tree, str]:
        flips = 0
        while op := self.take("-", "+"):
            flips += op == "-"
        got, kind = self.atom()
        while self.take("%"):
            if kind != "num":
                raise Wrong(f"{_a(kind)} cannot be a percentage.")
            got, kind = self.node("num", "/", got, ["n", "100"])
        if flips % 2:
            if kind != "num":
                raise Wrong(f"{_a(kind)} has no minus.")
            got, kind = self.node("num", "neg", got)
        return got, kind

    def atom(self) -> tuple[Tree, str]:
        t = self.now
        if t.kind == "end":
            raise Wrong("The sum stops too early. Something is missing at the end.", t.at)
        self.i += 1
        if t.kind == "num":
            return self.node("num", "n", format(Decimal(t.text), "f"))
        if t.kind == "text":
            return self.node("text", "t", t.text[:200])
        if t.kind == "name":
            return self.name(t)
        if t.kind == "op" and t.text == "(":
            self.depth += 1
            got = self.compare()
            self.depth -= 1
            if not self.take(")"):
                raise Wrong("A bracket ( is not closed.", self.now.at)
            return got
        if t.kind == "word":
            if t.text in {"yes", "true", "no", "false"}:
                return self.node("yes", "y", t.text in {"yes", "true"})
            return self.call(t)
        raise Wrong(f"{t.text!r} is not expected here.", t.at)

    def name(self, t: Token) -> tuple[Tree, str]:
        found = self.names.get(t.text.casefold())
        if found is None:
            raise Wrong(f"There is nothing called {t.text!r} on this page. There is: {', '.join(self.said) or 'nothing yet'}.", t.at)
        self.uses.add(found.key)
        if found.each and not self.each and not self.inside:
            raise Wrong(f"{t.text!r} stands in every line. Add them up with sum([{t.text}]).", t.at)
        over = found.each and not self.each
        if self.take("."):
            other = self.now
            if found.kind != "row" or other.kind != "name":
                raise Wrong(f"{t.text!r} has no parts. Only a line picked from a list has.", t.at)
            self.i += 1
            column = next((c for c in found.fields if c.casefold() == other.text.casefold()), None)
            if column is None:
                raise Wrong(f"{t.text!r} has no {other.text!r}. It has: {', '.join(found.fields)}.", other.at)
            if coin := found.coins.get(column):
                self.coins.add(coin)
            return self.node(self._many(found.fields[column], over, t), "f", found.key, column, over)
        if found.kind == "row":
            raise Wrong(f"Say which part of {t.text!r}, such as [{t.text}].[{next(iter(found.fields), 'Price')}].", t.at)
        if found.coin:
            self.coins.add(found.coin)
        return self.node(self._many(found.kind, over, t), "v", found.key, over)

    @staticmethod
    def _many(kind: str, over: bool, t: Token) -> str:
        if over and kind != "num":
            raise Wrong(f"{t.text!r} is no number, so all lines of it cannot be put together.", t.at)
        return "many" if over else kind

    def call(self, t: Token) -> tuple[Tree, str]:
        name = {"avg": "average", "ceil": "roundup", "ceiling": "roundup", "floor": "rounddown"}.get(t.text, t.text)
        if name not in FUNCTIONS:
            raise Wrong(f"There is nothing called {t.text!r}. You can use: {', '.join(FUNCTIONS)}. A name of the page stands in square brackets.", t.at)
        few, most, how = FUNCTIONS[name]
        if not self.take("("):
            raise Wrong(f"After {name} comes a bracket, such as {how}.", t.at)
        parts: list[Tree] = []
        kinds: list[str] = []
        self.inside += name in MANY
        while True:
            got, kind = self.compare()
            parts.append(got)
            kinds.append(kind)
            if self.take(")"):
                break
            if not self.take(","):
                raise Wrong(f"{name} needs a comma or a closing bracket here.", self.now.at)
        self.inside -= name in MANY
        if not few <= len(parts) <= most:
            raise Wrong(f"{name} is written like this: {how}.", t.at)
        want = {"and": "yes", "or": "yes", "not": "yes"}.get(name, "num")
        if name in MANY:
            kinds = ["num" if k == "many" else k for k in kinds]
        if name == "if":
            if kinds[0] != "yes" or kinds[1] != kinds[2]:
                raise Wrong(f"if asks a question and then gives two answers of one kind, such as {how}.", t.at)
            want = kinds[1]
        elif any(k != want for k in kinds):
            raise Wrong(f"{name} is written like this: {how}.", t.at)
        return self.node(want, "c", name, parts)


def _a(kind: str) -> str:
    return {"num": "A number", "text": "Words", "yes": "A yes or no", "many": "A figure of all lines"}.get(kind, "A line")


@dataclass(frozen=True)
class Read:
    tree: Tree
    kind: str
    coins: frozenset[str]
    uses: frozenset[str]


def read(text: str, names: Mapping[str, Name], *, each: bool = False) -> Read:
    """The tree of a formula, or ``Wrong`` with one plain sentence."""
    reader = _Reader(str(text or ""), names, each)
    tree, kind = reader.whole()
    return Read(tree, kind, frozenset(reader.coins), frozenset(reader.uses))


# -- working it out -------------------------------------------------------------------------------------------------------


def whole(value: Any) -> int:
    """A number of the page as a whole number of ``ONE``."""
    got = Decimal(str(value).replace(",", "")) * ONE
    return int(got.to_integral_value(rounding="ROUND_HALF_UP"))


def plain(value: int, places: int | None = None) -> str:
    """The number again, in digits. ``places`` None gives as many as it has."""
    if places is not None:
        value = _to(value, places, "round")
    sign, value = "-" if value < 0 else "", abs(value)
    rest = f"{value % ONE:012d}"
    rest = rest.rstrip("0") if places is None else rest[:places]
    return f"{sign if value else ''}{value // ONE}{'.' + rest if rest else ''}"


def _over(a: int, b: int) -> int:
    """a / b, rounded half away from nothing."""
    sign = -1 if (a < 0) != (b < 0) else 1
    a, b = abs(a), abs(b)
    return sign * ((2 * a + b) // (2 * b))


def _to(value: int, places: int, how: str) -> int:
    step = ONE // 10**places
    if how == "round":
        return _over(value, step) * step
    low = value // step
    return (low if how == "rounddown" or value % step == 0 else low + 1) * step


def _fits(value: int) -> int:
    if abs(value) > MOST:
        raise Wait("This number is too large.")
    return value


#: get(key, column, over) -> the value: a whole number of ONE, a text, a yes or no, a list of them for ``over``, or None
Get = Callable[[str, str, bool], Any]


def work(tree: Sequence[Any], get: Get) -> Any:
    kind = tree[0]
    if kind == "n":
        return whole(tree[1])
    if kind in {"t", "y"}:
        return tree[1]
    if kind in {"v", "f"}:
        got = get(tree[1], tree[2] if kind == "f" else "", bool(tree[-1]))
        if got is None:
            raise Wait("Fill in the rest.")
        return got
    if kind == "neg":
        return -work(tree[1], get)
    if kind == "c":
        return _call(tree[1], tree[2], get)
    a, b = work(tree[1], get), work(tree[2], get)
    if kind == "+":
        return _fits(a + b)
    if kind == "-":
        return _fits(a - b)
    if kind == "*":
        return _fits(_over(a * b, ONE))
    if kind == "/":
        if b == 0:
            raise Wait("This cannot be divided by 0.")
        return _fits(_over(a * ONE, b))
    if isinstance(a, str) and isinstance(b, str):
        a, b = a.casefold(), b.casefold()
    return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[kind]


def _call(name: str, parts: Sequence[Any], get: Get) -> Any:
    if name == "if":
        return work(parts[1 if work(parts[0], get) else 2], get)
    if name in {"and", "or"}:
        got = [work(p, get) for p in parts]
        return all(got) if name == "and" else any(got)
    if name == "not":
        return not work(parts[0], get)
    if name in {"round", "roundup", "rounddown"}:
        places = work(parts[1], get) if len(parts) > 1 else 0
        if places % ONE or not 0 <= places // ONE <= 9:
            raise Wait("A number is rounded to 0 to 9 places.")
        return _to(work(parts[0], get), places // ONE, name)
    values: list[int] = []
    for p in parts:
        one = work(p, get)
        values += one if isinstance(one, list) else [one]
    if not values:
        raise Wait("There is nothing filled in yet.")
    if name == "sum":
        return _fits(sum(values))
    return min(values) if name == "min" else max(values) if name == "max" else _over(sum(values), len(values))
