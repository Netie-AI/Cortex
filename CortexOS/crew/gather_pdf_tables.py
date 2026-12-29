"""Rows from the tables drawn on PDF pages, by the places of the words and lines.

Loaded only inside the limited child process of ``gather_pdf``. No model and no guess:
a table is taken when a heading is found and an empty strip runs down between every two
columns, or when drawn lines say where the cells are. When the columns are not clear
the table is left as text and the page is named, because a wrong row is worse than none.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from statistics import median
from typing import Any

MAX_RULES = 4000  # drawn lines on one page; a drawing has more, a table never does
MAX_LETTERS_ON_PAGE = 60_000
SEG = 0.75  # a gap this wide, in letter heights, starts a new cell
NAME = 0.5  # and this wide in a heading
STRIP = 0.45  # the empty strip between two columns must be at least this wide

WIDE_STRIP = 0.9  # in letters of one width, where a space alone is 0.6
TOUCH = 0.1

_FOOT = re.compile(
    r"(?:(?:grand|sub|net|overall|page|gross)[\s-]*)?totals?\b|jumlah\b|amount due|balance due|balance payable|"
    r"(?:less\b.*)?discount|diskaun|(?:add\b.*)?(?:service tax|sales tax|sst|gst|vat|tax)\b|cukai|rounding|pelarasan|"
    r"deposit\b|less\b|net\b|delivery charge|shipping|carried forward|brought forward|c/f\b|b/f\b|dibawa ke|"
    "\u5408\u8ba1|\u603b\u8ba1|\u5c0f\u8ba1", re.I)
_TOTAL = re.compile(r"(?:(?:grand|sub|net|overall|page|gross)[\s-]*)?totals?\b|jumlah\b|amount due|\u5408\u8ba1|\u603b\u8ba1|\u5c0f\u8ba1", re.I)
_CARRY = re.compile(r"carried forward|brought forward|c/f\b|b/f\b|dibawa ke", re.I)
_PAGE_TOTAL = re.compile(r"page[\s-]*totals?\b", re.I)
_NOT_SUMMED = re.compile(r"price|rate|harga|kadar|balance|baki|unit|cost|date|no\b|code|%", re.I)
_SIGNED = re.compile(r"\s*\b(CR|DR)\.?$", re.I)
_MARK = re.compile(r"(?:RM|MYR|USD|US\$|SGD|S\$|EUR|GBP|\$)", re.I)
_RANGE = re.compile(r"(?:\d{1,3}\s?-\s?\d{1,3}|[<>]\s?\d{1,3}|\d{1,3}\s?\+)(?: ?days| ?hari)?", re.I)  # 31-60, over a column of debts
_YEAR = re.compile(r"(?:19|20)\d\d")
_CURRENCY = re.compile(r"curr|ccy|mata wang", re.I)


@dataclass
class Word:
    x0: float
    x1: float
    y: float  # the line the letters stand on, from the top of the page
    size: float
    text: str
    font: str


@dataclass
class Line:
    y: float
    size: float
    words: list[Word]

    @property
    def segs(self) -> list[list[Word]]:
        return self.cut(SEG)

    @property
    def names(self) -> list[list[Word]]:
        """Pieces of a heading. Columns can stand close there, so a smaller gap parts them."""
        return self.cut(SEG if self.even else NAME)

    @property
    def even(self) -> bool:
        """Every letter is as wide as every other, so one space is wide too."""
        wide = [(w.x1 - w.x0) / len(w.text) for w in self.words if len(w.text) > 1]
        return len(wide) > 1 and min(wide) > 0.55 * self.size and max(wide) - min(wide) < 0.03 * self.size

    def cut(self, gap: float) -> list[list[Word]]:
        out: list[list[Word]] = []
        for w in self.words:
            if out and w.x0 - out[-1][-1].x1 <= gap * self.size:
                out[-1].append(w)
            else:
                out.append([w])
        return out


@dataclass
class Page:
    number: int
    words: list[Word]
    across: list[tuple[float, float, float]]  # y, x0, x1
    down: list[tuple[float, float, float]]  # x, y0, y1


@dataclass
class Found:
    """A table on one page, or on several once joined."""

    labels: list[str]
    edges: list[float]  # between the columns, so one less than there are columns
    rows: list[list[str]]
    pages: list[int]
    foot: list[tuple[int, int, list[str]]] = field(default_factory=list)  # after row n, page, cells
    loose: list[tuple[int, str]] = field(default_factory=list)
    y0: float = 0
    y1: float = 0
    x0: float = 0
    x1: float = 0
    ruled: bool = False


class Unclear(Exception):
    """It looks like a table, but which column a word is in cannot be said."""


class Reader:
    """``money`` and ``day`` are the ones ``gather_clean`` uses, so both sides agree on what a value is."""

    def __init__(self, money: Callable[[str], Any], day: Callable[[str], Any]) -> None:
        self.money, self.day = money, day

    # -- what a piece of text is ------------------------------------------------

    def value(self, text: str) -> bool:
        text = _SIGNED.sub("", text)
        return self.day(text) is not None or self.money(text) is not None or text in {"-", "0"}

    def label(self, text: str) -> bool:
        if _RANGE.fullmatch(text):
            return True
        if self.value(text) or len(text) > 45 or not any(c.isalpha() for c in text):
            return False
        return not re.search(r":|\d{3}", re.sub(r"\b(?:19|20)\d\d\b", "", text))

    def heading(self, line: Line) -> bool:
        said = [_say(s) for s in line.names]
        return all(map(self.label, said)) and any(not _RANGE.fullmatch(t) for t in said)

    def has_value(self, line: Line) -> bool:
        return any(self.value(_say(s)) for s in line.segs)

    def amount(self, text: str, european: bool = False) -> Decimal | None:
        found = self.money(_SIGNED.sub("", text))
        if found is None:
            return None
        value: Decimal = found.value(european)
        return -value if re.search(r"\bDR\.?$", text, re.I) else value

    def bound(self, line: Line) -> Line:
        """``RM`` at the left of a cell and its number at the right are one amount. Nothing goes before ``RM`` in it."""
        out: list[Word] = []
        for w in line.words:
            if out and _MARK.fullmatch(out[-1].text) and self.money(w.text) is not None and w.x0 - out[-1].x1 < 9 * w.size:
                mark = out.pop()
                out.append(Word(mark.x0 + 0.3 * mark.size, w.x1, w.y, w.size, f"{mark.text} {w.text}", w.font))
            else:
                out.append(w)
        return Line(line.y, line.size, out)

    # -- one page ---------------------------------------------------------------

    def page(self, page: Page, before: Found | None) -> tuple[list[Found], bool]:
        """The tables on this page from the top, and whether another one could not be read."""
        unclear = False
        found: list[Found] = []
        lines = lines_of(page.words)
        for grid in grids(page):
            inside = [w for w in page.words if grid.x0 - 1 <= (w.x0 + w.x1) / 2 <= grid.x1 + 1 and grid.ys[0] - 1 < w.y <= grid.ys[-1] + 1]
            try:
                got = self.grid(page, grid, inside, before)
            except Unclear:
                unclear = True
                got = None
            if got is None:
                continue
            taken = {id(w) for w in inside}
            lines = lines_of([w for ln in lines for w in ln.words if id(w) not in taken])
            self.under(got, [ln for ln in lines if ln.y > got.y1], page.number)
            used = {id(w) for w in self._under}
            lines = lines_of([w for ln in lines for w in ln.words if id(w) not in used])
            found.append(got)
        i, left = 0, []
        doubts: list[float] = []
        while i < len(lines):
            try:
                got, end = self.open(page, lines, i)
            except Unclear:
                got, end = None, i + 1
                doubts.append(lines[i].y)
            if got is None:
                left.append(lines[i])
                i += 1
                continue
            found.append(got)
            i = end
        unclear = unclear or any(not any(f.y0 - 40 < y < f.y1 for f in found) for y in doubts)  # tried one line too early
        found.sort(key=lambda f: (f.y0, f.x0))
        if before is not None and not before.ruled:
            first = found[0].y0 if found else float("inf")
            if not found or not same_labels(found[0].labels, before.labels):
                on = self.carry(page, [ln for ln in left if ln.y < first], before)
                if on:
                    found.insert(0, on)
                    left = [ln for ln in left if not on.y0 <= ln.y <= on.y1]
        runs = [len(ln.segs) >= 3 and self.has_value(ln) for ln in left]
        near = [a and b and q.y - p.y < 4 * p.size for a, b, p, q in zip(runs, runs[1:], left, left[1:], strict=False)]
        return found, unclear or any(near)

    # -- rows out of lines, once every word has a column -------------------------

    def rows(self, lines: list[Line], columns: int, col_of: Callable[[Word], int], one: bool = False, rules: list[float] | None = None) -> tuple[list[list[str]], list[float], list[str]]:
        """(rows, where each stands, lines that belong to no row). ``one``: a drawn cell, so at most one row per value."""
        cells = [self._cells(ln, columns, col_of) for ln in lines]
        values = self.value_columns([[_say(c) for c in row] for row in cells])
        said = [[_say(c) for c in row] for row in cells]
        anchor = [any(self.value(r[c]) for c in values) for r in said]
        if not values:
            anchor = [bool(r[0]) and sum(map(bool, r)) > 1 for r in said]
        heads = any(len(ln.segs) == 1 and _style_of(ln.words) not in {_style_of(o[c]) for o in cells for c in range(columns) if o is not row}
                    for ln, row in zip(lines, cells, strict=True)) if len(lines) > 1 else False
        if one and not (heads and any(anchor)) and all(sum(self.value(r[c]) for r in said) < 2 for c in values):
            return [[_join([r[c] for r in said if r[c]]) for c in range(columns)]] if said else [], [lines[0].y] if lines else [], []
        at = [n for n, a in enumerate(anchor) if a]
        if not at:
            raise Unclear
        full = median(sum(bool(r[c]) for c in values) for r, a in zip(said, anchor, strict=True) if a) if values else 0
        for a, b in itertools.pairwise(at):
            mine, theirs = ({c for c in values if said[n][c]} for n in (a, b))
            if values and not mine & theirs and len(mine | theirs) == full and full > 1:
                raise Unclear  # one row printed at two heights
        owner = self._owners(lines, cells, at, columns, rules or [])
        out, where, loose = [], [], [_say(ln.words) for n, ln in enumerate(lines) if owner[n] is None]
        for n in at:
            mine_ = [said[k] for k in range(len(lines)) if owner[k] == n]
            out.append([_join([r[c] for r in mine_ if r[c]]) for c in range(columns)])
            where.append(lines[n].y)
        if len(loose) > max(2, len(out) // 2):
            raise Unclear
        return out, where, loose

    def _cells(self, line: Line, columns: int, col_of: Callable[[Word], int]) -> list[list[Word]]:
        out: list[list[Word]] = [[] for _ in range(columns)]
        for w in line.words:
            out[col_of(w)].append(w)
        return out

    def value_columns(self, rows: list[list[str]]) -> list[int]:
        out = []
        for c in range(len(rows[0]) if rows else 0):
            filled = [r[c] for r in rows if r[c]]
            if filled and sum(map(self.value, filled)) >= 0.6 * len(filled):
                out.append(c)
        return out

    def _owners(self, lines: list[Line], cells: list[list[list[Word]]], at: list[int], columns: int, rules: list[float]) -> list[int | None]:
        """Which row each line belongs to, given by the number of the line that holds the row's values.

        Drawn lines between rows settle it, then a clear step in the spacing, then whether the words
        could have been wrapped that way at all. When none of these settles it the table is unclear.
        """
        owner: list[int | None] = [n if n in at else None for n in range(len(lines))]
        if len(at) == len(lines):
            return owner
        styles = {c: _style_of([w for n in at for w in cells[n][c]]) for c in range(columns)}
        parts: list[list[int]] = [[]]
        for n, ln in enumerate(lines):
            if parts[-1] and any(lines[n - 1].y - 0.5 < y < ln.y - 0.3 * ln.size for y in rules):
                parts.append([])
            has = [c for c in range(columns) if cells[n][c]]
            if n not in at and len(ln.segs) == 1 and any(_style_of(cells[n][c]) != styles[c] and styles[c] != ("", 0) for c in has):
                parts.append([])  # a heading over a group of rows
                continue
            parts[-1].append(n)
        right = [max((w.x1 for row in cells for w in row[c]), default=0.0) for c in range(columns)]
        for part in parts:
            here = [n for n in part if n in at]
            if len(here) == len(part) or not here:
                continue
            if len(here) == 1 and len(parts) > 1 and len(parts) > len(at) // 2:
                for n in part:
                    owner[n] = here[0]
                continue
            for n, own in (self._by_space(lines, part, here) or self._by_wrap(lines, cells, part, here, right)).items():
                owner[n] = own
        return owner

    @staticmethod
    def _by_space(lines: list[Line], part: list[int], at: list[int]) -> dict[int, int | None] | None:
        """Rows set apart by more room than the lines inside them."""
        gaps = [lines[q].y - lines[p].y for p, q in itertools.pairwise(part)]
        for small, big in itertools.pairwise(sorted(gaps)):
            if big < 1.2 * small:
                continue
            groups = [[part[0]]]
            for n, g in zip(part[1:], gaps, strict=True):
                if g > small:
                    groups.append([])
                groups[-1].append(n)
            held = [[n for n in g if n in at] for g in groups]
            if all(len(h) == 1 for h in held):
                return {n: h[0] for g, h in zip(groups, held, strict=True) for n in g}
        return None

    @staticmethod
    def _by_wrap(
        lines: list[Line], cells: list[list[list[Word]]], part: list[int], at: list[int], right: list[float]
    ) -> dict[int, int | None]:
        """Rows with no room between them: try values at the top, middle and foot of a row."""

        def fails(owner: dict[int, int | None]) -> list[int]:
            """Lines whose first word would have fitted on the line above it, so it was not wrapped."""
            out: list[int] = []
            last: dict[int, int] = {}
            for n in part:
                bad = False
                for c, words in enumerate(cells[n]):
                    if not words:
                        continue
                    prior = last.get(c)
                    if prior is not None and owner[prior] == owner[n]:
                        need = words[0].x1 - words[0].x0 + 0.2 * lines[n].size
                        bad = bad or cells[prior][c][-1].x1 + need < right[c] - 0.5
                    elif n not in at and owner[n] is not None and owner[n] < n:  # type: ignore[operator]
                        bad = True  # goes on from nothing
                    last[c] = n
                if bad:
                    out.append(n)
            return out

        first, final = part.index(at[0]), len(part) - 1 - part.index(at[-1])
        runs = [part.index(b) - part.index(a) - 1 for a, b in itertools.pairwise(at)]
        ways: dict[str, dict[int, int | None]] = {}
        if first == 0:
            ways["top"] = {n: max(a for a in at if a <= n) for n in part}
        if final == 0:
            ways["foot"] = {n: min(a for a in at if a >= n) for n in part}
        middle: dict[int, int | None] = {n: at[0] for n in part[:first]}
        above = first
        for k, a in enumerate(at):  # as many lines under the values as over them
            spot = part.index(a)
            after = runs[k] if k < len(runs) else final
            if after < above:
                break
            middle |= {n: a for n in part[spot : spot + above + 1]}
            if k == len(at) - 1:
                if after == above:
                    ways["middle"] = middle
                break
            middle |= {n: at[k + 1] for n in part[spot + above + 1 : spot + after + 1]}
            above = after - above
        if not ways:
            raise Unclear
        cost = {w: fails(o) for w, o in ways.items()}
        low = min(map(len, cost.values()))
        best = [w for w in ways if len(cost[w]) == low]
        if len(best) > 1 or (low and best != ["top"]):
            raise Unclear
        owner = ways[best[0]]
        for n in cost[best[0]]:
            if cells[n][0] or n in at:
                owner[n] = n if n in at else None  # a heading or a note, not more of the row above
        return owner

    # -- a table without drawn columns ---------------------------------------------

    def open(self, page: Page, lines: list[Line], i: int) -> tuple[Found | None, int]:
        head = lines[i]
        if len(head.names) < 2 or not self.heading(head) or i + 1 >= len(lines):
            return None, i + 1
        heads, j = self._heading_lines(page, lines, i)
        labels = _stack(heads)
        n = len(labels)
        size = head.size
        lines = [*lines[:j], *(self.bound(ln) for ln in lines[j:])] if not any(_CURRENCY.search(t) for _, _, t in labels) else lines
        pairs = list(itertools.pairwise([(x0, x1) for x0, x1, _ in labels]))
        gaps = [[(a[0], b[1])] for a, b in pairs]  # where the values leave room
        room = [(a[1], b[0]) for a, b in pairs]  # where the headings do
        if any(b - a < TOUCH * size for a, b in room):
            return None, i + 1
        body: list[Line] = []
        ends: list[tuple[int, Line]] = []
        style, last, widest, k = _style_of([w for ln in heads for w in ln.words]), heads[-1].y, 0.0, j
        notes: list[tuple[int, str]] = []
        clash = 0
        while k < len(lines):
            line = lines[k]
            gap = line.y - last
            if gap > max(3.2 * size, 1.8 * widest) and not (not body and gap < 4.5 * size):
                break
            if body and len(line.segs) >= 2 and self.heading(line) and (
                [_say(s).lower() for s in line.names] == [t.lower() for _, _, t in labels]
                or (_style_of(line.words) == style != _style_of(body[0].words))
            ):
                break
            if self.is_foot(line, body):
                ends.append((len(body), line))
                last, k = line.y, k + 1
                continue
            cut = _narrow(gaps, line.words, room, size, WIDE_STRIP if head.even else STRIP)
            if ends and ends[-1][0] == len(body) and (len(line.segs) < 2 or not self.has_value(line) or cut is None):
                break
            if cut is None:
                goes_on = any(len(o.segs) > 1 and self.has_value(o) and not self.is_foot(o, body) and o.y - line.y < 4 * size for o in lines[k + 1 : k + 3])
                if len(line.segs) == 1 and goes_on:
                    notes.append((page.number, _say(line.words)))
                    last, k = line.y, k + 1
                    continue
                if len(line.segs) == 1 or not self.has_value(line):
                    break
                clash += 1
                last, k = line.y, k + 1
                if clash > 0 and body:
                    raise Unclear
                continue
            gaps = cut
            widest = max(widest, gap) if body else widest
            body.append(line)
            last, k = line.y, k + 1
        if not body or clash:
            if clash and n >= 3:
                raise Unclear
            return None, i + 1
        while body and len(body[-1].segs) == 1 and not self.has_value(body[-1]) and body[-1].y - (body[-2].y if len(body) > 1 else 0) > 1.7 * size:
            k = min(k, lines.index(body.pop()))  # a line of words under the table is not a row of it
        texts = [t for _, _, t in labels]
        edges, texts = self._hidden(*self._edges(gaps, room, texts, body), body, heads)
        got = self._finish(page, texts, edges, body, ends, notes, heads, style)
        return (got, max(k, i + 1)) if got else (None, i + 1)

    def _heading_lines(self, page: Page, lines: list[Line], i: int) -> tuple[list[Line], int]:
        heads, j = [lines[i]], i + 1
        style = _style_of(lines[i].words)
        while j + 1 < len(lines) and len(heads) < 3:
            here, prev = lines[j], heads[-1]
            if here.y - prev.y > 1.7 * prev.size or not self.heading(here) or _ruled(page, prev, here):
                break
            under = _ruled(page, here, lines[j + 1])
            fits = _stack([*heads, here]) is not None
            other = _style_of(lines[j + 1].words) != style
            short = len(here.segs) < len(lines[i].segs) and here.segs[0][0].x0 > lines[i].segs[0][-1].x1
            if not fits or _style_of(here.words) != style or not (under or other or short):
                break
            heads.append(here)
            j += 1
        k = i - 1
        while k >= 0 and len(heads) < 3:
            up = lines[k]
            joined = _stack([up, *heads])
            if (
                heads[0].y - up.y > 1.5 * up.size or not self.heading(up) or _style_of(up.words) != style
                or _ruled(page, up, heads[0]) or joined is None or len(joined) != len(_stack(heads) or []) or up.size > 1.15 * heads[0].size
            ):
                break
            heads.insert(0, up)
            k -= 1
        return heads, j

    def is_foot(self, line: Line, body: list[Any]) -> bool:
        segs = [_say(s) for s in line.segs]
        if not body or len(segs) < 2:
            return False
        words = [s for s in segs if not self.value(s) and not _MARK.fullmatch(s)]
        amounts = [s for s in segs if self.value(s)]
        if not words or not amounts or len(words) > 2 or not self.value(segs[-1]):
            return False
        usual = median(len(b.segs) if isinstance(b, Line) else sum(map(bool, b)) for b in body)
        return bool(_FOOT.match(words[0])) and (segs[0] == words[0]) and (len(segs) < usual or bool(_TOTAL.fullmatch(words[0])))

    def _edges(
        self, gaps: list[list[tuple[float, float]]], room: list[tuple[float, float]], texts: list[str], body: list[Line]
    ) -> tuple[list[float], list[str]]:
        """The middle of the empty strip between every two headings. A column with no heading gets a blank one."""
        edges: list[float] = []
        names = [texts[0]]
        words = [w for ln in body for w in ln.words]
        for n, whole in enumerate(gaps):
            low, high = room[n]
            strips = [(max(a, low), min(b, high)) for a, b in whole]
            pick = 0
            if len(strips) > 1:
                # Values stand between the two headings. They go to the one that has none, and when
                # both have values of their own this is a column with no heading.
                past = edges[-1] if edges else float("-inf")
                stop = room[n + 1][1] if n + 1 < len(room) else float("inf")
                mine = any(past < w.x0 and w.x1 <= whole[0][0] + 0.1 for w in words)
                theirs = any(whole[-1][1] - 0.1 <= w.x0 < stop for w in words)
                between = [w for w in words if w.x0 >= whole[0][1] - 0.1 and w.x1 <= whole[-1][0] + 0.1]
                if mine and theirs:
                    if len(strips) > 2 or len({w.y for w in between}) < 2:
                        raise Unclear
                    edges.append(sum(strips[0]) / 2)
                    names.append("")
                    pick = -1
                elif len(strips) > 2 or not (mine or theirs):
                    raise Unclear
                elif theirs:
                    pick = -1
            edges.append(sum(strips[pick]) / 2)
            names.append(texts[n + 1])
        return edges, names

    def _hidden(self, edges: list[float], names: list[str], body: list[Line], heads: list[Line]) -> tuple[list[float], list[str]]:
        """Two columns whose headings touch, as in ``Net Paid By``. Values on one side and words on the other show it."""
        for c in reversed(range(len(names))):
            low, high = edges[c - 1] if c else float("-inf"), edges[c] if c < len(edges) else float("inf")
            mine = [ws for ln in body if (ws := [w for w in ln.words if low < (w.x0 + w.x1) / 2 <= high])]
            two = [ws for ws in mine if len(ws) > 1]
            if len(two) < 3 or len(two) < 0.8 * len(mine):
                continue
            strips = [(a.x1, b.x0) for a, b in itertools.pairwise(two[0])]
            for ws in mine:
                strips = [p for a, b in strips for p in _outside(a, b, ws) if p[1] - p[0] >= STRIP * body[0].size]
            for a, b in strips:
                left, right = ([_say(w for w in ws if side(w)) for ws in two] for side in (lambda w, a=a: w.x1 <= a + 0.1, lambda w, b=b: w.x0 >= b - 0.1))  # type: ignore[misc]
                if sum(self.value(x) != self.value(y) for x, y in zip(left, right, strict=True)) < 0.8 * len(two):
                    continue
                over = sorted((w for ln in heads for w in ln.words if low < (w.x0 + w.x1) / 2 <= high), key=lambda w: w.x0)
                cuts = [n for n in range(1, len(over)) if over[n - 1].x1 <= b + 0.1 and over[n].x0 >= a - 0.1]
                if len(cuts) != 1 or len(heads) > 1 or heads[0].even:
                    raise Unclear
                edges = [*edges[:c], (a + b) / 2, *edges[c:]]
                names = [*names[:c], _say(over[: cuts[0]]), _say(over[cuts[0] :]), *names[c + 1 :]]
                break
        return edges, names

    def _finish(
        self, page: Page, texts: list[str], edges: list[float], body: list[Line], ends: list[tuple[int, Line]],
        notes: list[tuple[int, str]], heads: list[Line], style: tuple[str, int],
    ) -> Found | None:
        lower = [t.lower() for t in texts]
        parts = next((p for p in (2, 3, 4) if len(texts) % p == 0 and len(texts) // p > 1 and lower == lower[: len(texts) // p] * p), 1)
        if parts == 1 and len({t for t in lower if t}) < sum(map(bool, lower)):
            raise Unclear  # two different tables side by side
        width = len(texts) // parts

        def col(w: Word) -> int:
            return sum((w.x0 + w.x1) / 2 > e for e in edges)

        rules = _between(page, body)
        rows: list[list[str]] = []
        after = {n: 0 for n, _ in ends}
        loose: list[str] = []
        for part in range(parts):
            mine = []
            for ln in body:
                words = [w for w in ln.words if col(w) // width == part]
                if words:
                    mine.append(Line(ln.y, ln.size, words))
            if not mine:
                continue
            made, where, extra = self.rows(mine, width, lambda w, part=part: col(w) - part * width, rules=rules)  # type: ignore[misc]
            rows += made
            loose += extra
            if parts == 1:
                for n in after:
                    stop = body[n].y if n < len(body) else float("inf")
                    after[n] = sum(y < stop for y in where)
        self._split_cells(body, col, len(texts))
        values = self.value_columns(rows)
        tail: list[list[str]] = []
        while len(rows) > 1 and not rows[-1][0] and sum(map(bool, rows[-1])) == 2 and width > 3 and any(rows[-1][c] and not self.value(rows[-1][c]) for c in values):
            tail.insert(0, rows.pop())  # words where the other rows have values: a line of the sums below
        values = self.value_columns(rows)
        distinct = _style_of(body[0].words) != style or _ruled(page, heads[-1], body[0])
        used = sum(any(r[c] for r in rows) for c in range(width))
        if not rows or used < 2 or 2 * used < width:
            return None
        money = any(self.money(r[c]) is not None for r in rows for c in values)
        if not values or not money:
            if width < 3 or len(rows) < 3 or not distinct or sum(bool(c) for r in rows for c in r) < 0.8 * width * len(rows):
                return None
        if width == 2 and (len(rows) < 3 or values != [1]):
            return None
        if len(rows) == 1 and (width < 3 or not distinct or sum(map(bool, rows[0])) < 3):
            return None
        if len(texts) >= 3 and len(rows) >= 2 and sum(sum(map(bool, r)) > 1 for r in rows) < 0.7 * len(rows):
            raise Unclear
        words = [w for ln in [*heads, *body] for w in ln.words]
        return Found(
            texts[:width], edges[: width - 1], rows, [page.number] * len(rows),
            [(len(rows), page.number, r) for r in tail] + [(min(after[n], len(rows)), page.number, self._foot_cells(ln, width, col)) for n, ln in ends],
            [*notes, *((page.number, t) for t in loose)], heads[0].y, (ends[-1][1] if ends else body[-1]).y,
            min(w.x0 for w in words), max(w.x1 for w in words),
        )

    def _split_cells(self, body: list[Line], col: Callable[[Word], int], columns: int) -> None:
        """Two far apart pieces in one cell, again and again, are two columns and only one has a heading."""
        for c in range(columns):
            torn = 0
            for ln in body:
                words = [w for w in ln.words if col(w) == c and not _MARK.fullmatch(w.text)]
                torn += any(b.x0 - a.x1 > 1.3 * ln.size for a, b in itertools.pairwise(words))
            if torn >= 2 or (torn and len(body) < 4):
                raise Unclear

    def _foot_cells(self, line: Line, columns: int, col: Callable[[Word], int]) -> list[str]:
        """The words first, then each amount in its own column."""
        out = [""] * columns
        words: list[str] = []
        for seg in line.segs:
            text = _say(seg)
            if self.value(text):
                out[min(col(seg[-1]), columns - 1)] = text
            else:
                words.append(text)
        spot = next((c for c in range(columns) if not out[c]), None)
        if spot is None:
            return [*out[:-1], f"{' '.join(words)} {out[-1]}"]
        out[spot] = " ".join(words)
        return out

    def carry(self, page: Page, lines: list[Line], before: Found) -> Found | None:
        """The rest of a table on the next page when its heading is not printed again."""
        edges, columns, number = before.edges, len(before.labels), page.number
        if not any(map(_CURRENCY.search, before.labels)):
            lines = [self.bound(ln) for ln in lines]

        def fits(line: Line) -> bool:
            return not any(w.x0 < e - 0.5 and w.x1 > e + 0.5 for w in line.words for e in edges)

        def col(w: Word) -> int:
            return sum((w.x0 + w.x1) / 2 > e for e in edges)

        values = self.value_columns(before.rows)
        usual = median(sum(map(bool, r)) for r in before.rows)
        body: list[Line] = []
        over: list[Line] = []
        ends: list[tuple[int, Line]] = []
        for line in lines:
            if body and line.y - body[-1].y > 4 * line.size:
                break
            if body and self.is_foot(line, body):
                ends.append((0, line))
                continue
            cells = [_say(c) for c in self._cells(line, columns, col)] if fits(line) else []
            good = sum(map(bool, cells)) >= max(2, 0.6 * usual) and sum(self.value(cells[c]) for c in values) >= max(1, len(values) // 2)
            if ends:
                break
            if not body and not good:  # the first lines of a wrapped cell stand above its values
                over = [ln for ln in [*over, line] if cells and line.y - ln.y < 6 * line.size]
                continue
            if not cells:
                break
            if not body:
                while over and (body[0] if body else line).y - over[-1].y < 1.6 * line.size:
                    body.insert(0, over.pop())
            body.append(line)
        if len(body) < 2 or min(w.x0 for ln in body for w in ln.words) < before.x0 - 6:
            return None
        try:
            rows, _where, loose = self.rows(body, columns, col, rules=_between(page, body))
        except Unclear:
            return None
        return Found(
            before.labels, edges, rows, [number] * len(rows), [(len(rows), number, self._foot_cells(ln, columns, col)) for _, ln in ends],
            [(number, t) for t in loose], body[0].y, (ends[-1][1] if ends else body[-1]).y, before.x0, before.x1,
        )

    # -- a table with drawn columns ---------------------------------------------------

    def grid(self, page: Page, g: Grid, words: list[Word], before: Found | None) -> Found | None:
        columns = len(g.xs) - 1
        bands: list[list[Line]] = [lines_of([w for w in words if a < w.y - 0.2 * w.size <= b]) for a, b in itertools.pairwise(g.ys)]
        spans = [g.spans(k) for k in range(len(bands))]

        def col(w: Word, k: int) -> int:
            c = min(max(sum((w.x0 + w.x1) / 2 > x for x in g.xs) - 1, 0), columns - 1)
            return next(a for a, b in spans[k] if a <= c < b)

        def said(k: int) -> list[str]:
            out: list[list[str]] = [[] for _ in range(columns)]
            for ln in bands[k]:
                for c, ws in enumerate(self._cells(ln, columns, lambda w: col(w, k))):
                    if ws:
                        out[c].append(_say(ws))
            return [_join(c) for c in out]

        texts = [said(k) for k in range(len(bands))]

        def under(k: int) -> bool:
            """A second line of headings. ``2025`` is one there, below ``Sales``."""
            return all(self.label(t) or _YEAR.fullmatch(t) for t in texts[k] if t)

        top = next((k for k, t in enumerate(texts) if sum(map(bool, t)) > 1), None)
        if top is None:
            return None
        if top and any(1 < b - a < columns and texts[top - 1][a] for a, b in spans[top - 1]):
            top -= 1  # one heading over several columns
        labels, start = texts[top], top + 1
        on = before is not None and before.ruled and len(before.edges) == columns - 1 and all(abs(a - b) < 4 for a, b in zip(before.edges, g.xs[1:-1], strict=True))
        if not all(self.label(t) for t in labels if t) or sum(map(bool, labels)) < max(2, 0.6 * columns):
            if any(self.label(t) for t in labels) and any(b - a > 1 for a, b in spans[top]) and start < len(texts) and under(start):
                pass
            elif on and before is not None and any(map(self.value, labels)):
                labels, start = before.labels, top
            else:
                return None
        wide = [(a, b) for a, b in spans[top] if b - a > 1]
        if start > top and wide and start < len(texts) and under(start):
            for a, b in wide:
                for c in range(a + 1, b):
                    labels[c] = labels[a]
            labels = [_join([x for x in pair if x]) for pair in zip(labels, texts[start], strict=True)]
            start += 1
        if any(_far(ln) for ln in bands[top]) and columns < 4 and any(len(ln.segs) > columns for ln in bands[top]):
            return None  # the lines are a frame, and the columns inside are not drawn
        rows: list[list[str]] = []
        foot: list[tuple[int, int, list[str]]] = []
        loose: list[tuple[int, str]] = []
        numbers: list[tuple[int, int]] = []  # (band, row) for cells that run over several bands
        for k in range(start, len(bands)):
            if not bands[k]:
                continue
            text = texts[k]
            if [t.lower() for t in text] == [t.lower() for t in labels]:
                continue
            filled = [t for t in text if t]
            if len(filled) == 1 and not self.value(filled[0]):
                loose.append((page.number, filled[0]))
                continue
            made, _w, extra = self.rows(bands[k], columns, lambda w, k=k: col(w, k), one=True)  # type: ignore[misc]
            loose += [(page.number, t) for t in extra]
            if len(made) == 1:
                words_, amounts = [t for t in filled if not self.value(t)], [t for t in filled if self.value(t)]
                usual = median(sum(map(bool, r)) for r in rows) if rows else columns
                if rows and words_ and amounts and len(words_) <= 2 and _FOOT.match(words_[0]) and filled[0] == words_[0] and len(filled) < usual:
                    foot.append((len(rows), page.number, text))
                    continue
                numbers.append((k, len(rows)))
            rows += made
        for c in range(columns):  # one cell beside several rows is true for each of them
            near = list(itertools.pairwise(numbers))
            for (k, r), (k2, r2) in [*near, *((q, p) for p, q in reversed(near))]:
                if abs(k2 - k) == 1 and rows[r][c] and not rows[r2][c] and not g.crossed(max(k, k2), c):
                    rows[r2][c] = rows[r][c]
        values = self.value_columns(rows)
        if not rows or (columns == 2 and (len(rows) < 2 or 1 not in values or 0 in values)):
            return None
        if not values and len(rows) < 2:
            return None
        return Found(
            labels, list(g.xs[1:-1]), rows, [page.number] * len(rows), foot, loose, g.ys[0], g.ys[-1], g.x0, g.x1, ruled=True
        )

    def under(self, table: Found, lines: list[Line], number: int) -> None:
        """Totals printed just below the drawn box."""
        self._under: list[Word] = []
        last = table.y1
        for line in lines:
            if line.y - last > 3.2 * line.size:
                return
            words = [w for w in line.words if table.x0 - 2 <= w.x0 and w.x1 <= table.x1 + 2]
            here = Line(line.y, line.size, words)
            if not words or not self.is_foot(here, table.rows):
                continue
            cells = self._foot_cells(here, len(table.labels), lambda w: sum((w.x0 + w.x1) / 2 > e for e in table.edges))
            table.foot.append((len(table.rows), number, cells))
            self._under += words
            last = line.y

    # -- do the sums match ----------------------------------------------------------------

    def _last_row_sums(self, t: Found) -> str:
        """A last row such as "All lines" can be a total nobody marked as one. Counting it doubles every sum."""
        if len(t.rows) < 3:
            return ""
        same = off = 0
        for c in self.value_columns(t.rows):
            if _NOT_SUMMED.search(t.labels[c]):
                continue
            euro = any((m := self.money(r[c])) is not None and m.style == "eu" for r in t.rows)
            got = [self.amount(r[c], euro) for r in t.rows]
            last = got[-1]
            if not last:
                continue
            # Printed amounts are rounded, so each row may be half of its last digit off.
            digits = max((max(0, -int(g.as_tuple().exponent)) for g in got if g is not None), default=0)
            slack = Decimal(1).scaleb(-digits) / 2 * len(got)
            if abs(sum((g or Decimal(0) for g in got[:-1]), Decimal(0)) - last) <= max(slack, Decimal("0.01")) and abs(last) > 10 * slack:
                same += 1
            else:
                off += 1
        name = next((x for x in t.rows[-1] if x and not self.value(x)), "")
        if same <= off or (same < 2 and not re.match(r"(?:all|sum|overall|semua|keseluruhan)\b", name, re.I)):
            return ""
        return f"The last row ({name or 'no name'}, page {t.pages[-1]}) is the sum of the rows above it. If it is a total, take it out, or every sum is counted twice."

    def check(self, t: Found) -> tuple[list[str], list[str]]:
        """(what matches, what does not) between the rows read and what the page itself prints."""
        good, bad = [], []
        sums = self._last_row_sums(t)
        if sums:
            bad.append(sums)
        european = [any((m := self.money(r[c])) is not None and m.style == "eu" for r in t.rows) for c in range(len(t.labels))]
        compared = 0
        for c in self.value_columns(t.rows):
            if _NOT_SUMMED.search(t.labels[c]):
                continue
            since, extras = 0, []
            for after, page, cells in t.foot:
                said = self.amount(cells[c], european[c]) if cells[c] else None
                name = next((x for x in cells if x and not self.value(x)), "Total")
                if said is None or _CARRY.match(name):
                    continue
                if not _TOTAL.match(name):
                    extras.append(said)
                    continue
                amounts = [self.amount(r[c], european[c]) or Decimal(0) for r in t.rows[:after]]
                whole, part = sum(amounts, Decimal(0)), sum(amounts[since:], Decimal(0))
                since = after
                ways = {whole, part}
                for signs in itertools.product((1, -1, 0), repeat=min(len(extras), 4)):
                    ways.add(whole + sum((s * e for s, e in zip(signs, extras, strict=False)), Decimal(0)))
                compared += 1
                label = t.labels[c] or f"column {c + 1}"
                if any(abs(said - w) <= Decimal("0.01") for w in ways):
                    extra = " with the tax and other lines under the table" if min(abs(said - whole), abs(said - part)) > Decimal("0.01") else ""
                    good.append(f"{label}: the rows add up to the printed {name} {cells[c]} on page {page}{extra}")
                else:
                    bad.append(f"The printed {name} on page {page} says {label} is {cells[c]}, but the rows read add up to {whole:,.2f}. Check the rows.")
        ran = self._running(t)
        if ran:
            ok, wrong, where = ran
            if wrong:
                bad.append(f"The running balance does not follow from {wrong} of {ok + wrong} rows (first on page {where}). Check those rows.")
            else:
                good.append(f"the running balance follows from every row ({ok} checked)")
        if not compared and not ran:
            good.append("there is no printed total for these rows, so the sum could not be checked")
        return good, bad

    def _running(self, t: Found) -> tuple[int, int, int] | None:
        names = [x.lower() for x in t.labels]

        def one(pattern: str) -> int | None:
            hits = [n for n, x in enumerate(names) if re.search(pattern, x)]
            return hits[0] if len(hits) == 1 else None

        out, in_, left = one(r"debit|withdraw|keluar|payment out"), one(r"credit|deposit|masuk|payment in"), one(r"balance|baki")
        if out is None or in_ is None or left is None:
            return None
        best: tuple[int, int, int] | None = None
        for sign in (1, -1):
            ok = wrong = where = 0
            before: Decimal | None = None
            for row, page in zip(t.rows, t.pages, strict=True):
                now = self.amount(row[left])
                move = (self.amount(row[in_]) or Decimal(0)) - (self.amount(row[out]) or Decimal(0))
                if now is not None and before is not None:
                    if abs(before + sign * move - now) <= Decimal("0.01"):
                        ok += 1
                    else:
                        wrong, where = wrong + 1, where or page
                before = now if now is not None else (before + sign * move if before is not None else None)
            if ok + wrong and (best is None or wrong < best[1]):
                best = (ok, wrong, where)
        return best


# -- small helpers ---------------------------------------------------------------


def _say(words: Iterable[Word]) -> str:
    return " ".join(w.text for w in words)


def _join(parts: list[str]) -> str:
    """Pieces of one wrapped cell. A code cut at its dash has no space there."""
    out = ""
    for p in parts:
        tight = re.search(r"\w[-/]$", out) and re.search(r"\d", out.split(" ")[-1])
        out = f"{out}{'' if tight or not out else ' '}{p}"
    return out


def _style_of(words: list[Word]) -> tuple[str, int]:
    if not words:
        return ("", 0)
    fonts = [(w.font, round(w.size)) for w in words]
    return max(set(fonts), key=fonts.count)


def _far(line: Line) -> bool:
    return any(b.x0 - a.x1 > 2.5 * line.size for a, b in itertools.pairwise(line.words))


def _stack(heads: list[Line]) -> list[tuple[float, float, str]]:
    """Headings of one to three lines as (left, right, text). [] when a piece sits under two of them."""
    out: list[tuple[float, float, str]] = []
    for line in heads:
        for seg in line.names:
            x0, x1 = seg[0].x0, seg[-1].x1
            hits = [n for n, (a, b, _) in enumerate(out) if a < x1 and x0 < b]
            if len(hits) > 1:
                return []
            if hits:
                a, b, text = out[hits[0]]
                out[hits[0]] = (min(a, x0), max(b, x1), f"{text} {_say(seg)}")
            else:
                out.append((x0, x1, _say(seg)))
    return sorted(out)


def _outside(a: float, b: float, words: Iterable[Word]) -> list[tuple[float, float]]:
    """What is left of the strip from a to b beside these words."""
    left = [(a, b)]
    for w in words:
        left = [p for x, y in left for p in (((x, y),) if w.x1 <= x or w.x0 >= y else ((x, w.x0), (w.x1, y)))]
    return left


def _narrow(
    gaps: list[list[tuple[float, float]]], words: list[Word], room: list[tuple[float, float]], size: float, strip: float
) -> list[list[tuple[float, float]]] | None:
    """The empty strips that are left once these words are on the page too. None when one is gone.

    Values must stand well apart from values. A heading may come close to the value of the next
    column, as it does on a printed spreadsheet, but the strip still has to pass between the headings.
    """
    out = []
    for strips, (low, high) in zip(gaps, room, strict=True):
        left = strips
        for w in words:
            left = [p for a, b in left for p in _outside(a, b, [w])]
            left = [(a, b) for a, b in left if b - a >= strip * size and min(b, high) - max(a, low) >= TOUCH * size]
        if not left:
            return None
        out.append(left)
    return out


def _ruled(page: Page, above: Line, below: Line) -> bool:
    x0, x1 = above.words[0].x0, above.words[-1].x1
    return any(above.y - 1 < y < below.y - 0.5 * below.size and min(b, x1) - max(a, x0) > 0.6 * (x1 - x0) for y, a, b in page.across)


def _between(page: Page, body: list[Line]) -> list[float]:
    """Lines drawn right across the table."""
    x0, x1 = min(ln.words[0].x0 for ln in body), max(ln.words[-1].x1 for ln in body)
    return [y for y, a, b in merged(page.across) if min(b, x1) - max(a, x0) > 0.8 * (x1 - x0)]


def same_labels(a: list[str], b: list[str]) -> bool:
    return [x.lower() for x in a] == [x.lower() for x in b]


def lines_of(words: list[Word]) -> list[Line]:
    out: list[Line] = []
    for w in sorted(words, key=lambda w: w.y):
        if out and w.y - out[-1].y <= max(1.2, 0.18 * min(w.size, out[-1].size)):
            out[-1].words.append(w)
        else:
            out.append(Line(w.y, w.size, [w]))
    for ln in out:
        ln.words.sort(key=lambda w: w.x0)
        ln.size = median(w.size for w in ln.words)
    return out


@dataclass
class Grid:
    xs: list[float]
    ys: list[float]
    across: list[tuple[float, float, float]]
    down: list[tuple[float, float, float]]

    @property
    def x0(self) -> float:
        return self.xs[0]

    @property
    def x1(self) -> float:
        return self.xs[-1]

    def spans(self, band: int) -> list[tuple[int, int]]:
        """Columns in this band, joined where no line is drawn between them."""
        mid, out, start = (self.ys[band] + self.ys[band + 1]) / 2, [], 0
        for c in range(1, len(self.xs)):
            if c == len(self.xs) - 1 or any(abs(x - self.xs[c]) < 3 and a - 1 <= mid <= b + 1 for x, a, b in self.down):
                out.append((start, c))
                start = c
        return out

    def crossed(self, band: int, column: int) -> bool:
        """Is there a line above this cell?"""
        mid = (self.xs[column] + self.xs[column + 1]) / 2
        return any(abs(y - self.ys[band]) < 3 and a <= mid <= b for y, a, b in self.across)


def _spots(values: Iterable[float], near: float = 3) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] < near:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def merged(rules: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Pieces of one line, drawn cell by cell, as one line."""
    out: list[tuple[float, float, float]] = []
    for at in _spots((r[0] for r in rules), 1.5):
        last: list[float] = []
        for a, b in sorted((a, b) for p, a, b in rules if abs(p - at) < 1.6):
            if last and a <= last[1] + 3:
                last[1] = max(last[1], b)
            else:
                if last:
                    out.append((at, last[0], last[1]))
                last = [a, b]
        if last:
            out.append((at, last[0], last[1]))
    return out


def grids(page: Page) -> list[Grid]:
    """Boxes of lines that touch, with at least two columns drawn."""
    across, down = merged(page.across), merged(page.down)
    if len(across) + len(down) > MAX_RULES // 4:
        return []
    group = list(range(len(across) + len(down)))

    def root(n: int) -> int:
        while group[n] != n:
            group[n] = group[group[n]]
            n = group[n]
        return n

    for i, (y, x0, x1) in enumerate(across):
        for k, (x, y0, y1) in enumerate(down):
            if x0 - 3 <= x <= x1 + 3 and y0 - 3 <= y <= y1 + 3:
                group[root(i)] = root(len(across) + k)
    out = []
    for r in {root(n) for n in range(len(group))}:
        hs = [h for i, h in enumerate(across) if root(i) == r]
        vs = [v for k, v in enumerate(down) if root(len(across) + k) == r]
        if not hs or not vs:
            continue
        xs, ys = _spots(v[0] for v in vs), _spots([h[0] for h in hs])
        left, right = min(h[1] for h in hs), max(h[2] for h in hs)
        xs = ([left] if left < xs[0] - 6 else []) + xs + ([right] if right > xs[-1] + 6 else [])
        low, high = min(v[1] for v in vs), max(v[2] for v in vs)
        ys = ([low] if low < ys[0] - 6 else []) + ys + ([high] if high > ys[-1] + 6 else [])
        if len(xs) >= 3 and len(ys) >= 2:
            out.append(Grid(xs, ys, hs, vs))
    return sorted(out, key=lambda g: (g.ys[0], g.x0))


# -- pages out of the file ------------------------------------------------------------


def pages_of(data: bytes, limit: int) -> Iterable[Page]:
    """Words and drawn lines of each page. pdfminer.six (MIT) reads the file; nothing in it is run."""
    import io

    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LTChar, LTCurve, LTFigure, LTLine, LTRect
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    manager = PDFResourceManager()
    device = PDFPageAggregator(manager, laparams=None)
    interpreter = PDFPageInterpreter(manager, device)
    for number, raw in enumerate(PDFPage.get_pages(io.BytesIO(data), maxpages=limit, check_extractable=False), 1):
        interpreter.process_page(raw)
        layout = device.get_result()
        height = layout.height
        page = Page(number, [], [], [])
        letters: list[Any] = []

        def walk(items: Iterable[Any]) -> None:
            for item in items:
                if isinstance(item, LTChar):
                    a, b, c, d, _e, _f = item.matrix
                    if abs(b) < 0.01 * abs(a) and abs(c) < 0.01 * abs(d) and a > 0 and d > 0 and len(letters) <= MAX_LETTERS_ON_PAGE:  # noqa: B023
                        letters.append(item)  # noqa: B023
                elif isinstance(item, LTFigure):
                    walk(item)
                elif isinstance(item, LTLine | LTRect | LTCurve):
                    rule(item)

        def rule(item: Any) -> None:
            x0, x1, top, low = item.x0, item.x1, height - item.y1, height - item.y0  # noqa: B023
            thin = 2.6
            if len(page.across) + len(page.down) > MAX_RULES:  # noqa: B023
                return
            if low - top <= thin and x1 - x0 > 8:
                page.across.append(((top + low) / 2, x0, x1))  # noqa: B023
            elif x1 - x0 <= thin and low - top > 4:
                page.down.append(((x0 + x1) / 2, top, low))  # noqa: B023
            elif isinstance(item, LTRect) and item.stroke and item.linewidth is not None and low - top > thin:
                page.across.extend([(top, x0, x1), (low, x0, x1)])  # noqa: B023
                page.down.extend([(x0, top, low), (x1, top, low)])  # noqa: B023

        walk(layout)
        if len(letters) <= MAX_LETTERS_ON_PAGE:
            page.words = _words(letters, height)
        yield page


def _words(letters: list[Any], height: float) -> list[Word]:
    spots: list[tuple[float, float, float, float, str, str]] = []
    for c in letters:
        text = c.get_text()
        size = max(c.size / 1.15, 1.0)
        spots.append((height - c.matrix[5], c.x0, c.x1, size, "" if text.isspace() or "(cid:" in text else text, str(c.fontname).split("+")[-1]))
    lines: list[list[tuple[float, float, float, float, str, str]]] = []
    for s in sorted(spots):
        if lines and s[0] - lines[-1][0][0] <= max(0.8, 0.1 * s[3]):
            lines[-1].append(s)
        else:
            lines.append([s])
    out: list[Word] = []
    for line in lines:
        now: Word | None = None
        for y, x0, x1, size, text, font in sorted(line, key=lambda s: s[1]):
            if not text:
                now = None if now is None or x0 >= now.x1 - 0.3 * size else now
                continue
            if now is not None and x0 - now.x1 < 0.15 * size and now.font == font:
                if text == now.text[-1:] and x0 < now.x1 - 0.7 * (x1 - x0):
                    continue  # the same letter drawn twice to look bold
                now.text += text
                now.x1 = max(now.x1, x1)
            else:
                now = Word(x0, x1, y, size, text, font)
                out.append(now)
    return [w for w in out if not re.fullmatch(r"[-_=.*|+]{4,}", w.text)]


# -- the whole file ----------------------------------------------------------------------


def tables(reader: Reader, pages: Iterable[Page], more: Callable[[], bool]) -> dict[str, Any]:
    """Every table, joined over its pages. ``more()`` turns False when the time is up."""
    done: list[Found] = []
    unclear: list[int] = []
    last: Found | None = None
    seen, stopped = 0, False
    for page in pages:
        found, bad = reader.page(page, last)
        seen = page.number
        if bad:
            unclear.append(page.number)
        for n, t in enumerate(found):
            name = next((c for c in last.foot[-1][2] if c), "") if last is not None and last.foot else ""
            closed = last is not None and bool(last.foot) and not _CARRY.match(name) and not _PAGE_TOTAL.match(name)
            if n == 0 and last is not None and not closed and same_labels(t.labels, last.labels) and last.pages[-1] == page.number - 1:
                base = len(last.rows)
                last.rows += t.rows
                last.pages += t.pages
                last.foot += [(a + base, p, c) for a, p, c in t.foot]
                last.loose += t.loose
                last.edges, last.x0, last.x1 = t.edges, t.x0, t.x1
            else:
                done.append(t)
                last = t
        if not found:
            last = None
        if not more():
            stopped = True
            break
    out = []
    for t in done:
        good, bad_ = reader.check(t)
        out.append({
            "columns": t.labels, "rows": t.rows, "pages": t.pages, "good": good, "bad": bad_,
            "foot": [[p, " | ".join(c for c in cells if c)] for _, p, cells in t.foot], "loose": [[p, x] for p, x in t.loose],
        })
    return {"tables": out, "unclear": unclear, "pages": seen, "stopped": stopped}
