"""Where each thing of the map stands and how the lines run. Our own drawing: tidy without dragging, the same for the same map.

Things stand in columns. Two that are linked never share one, a line that has to pass a column gets a lane of its own
between the cards there, and it bends only in the gap between two columns. So a line cannot touch a card, and with that
no word. What nobody has linked stands by itself below. The page decides how wide a gap is; here a place is a column and
a height.

A map of hundreds is not drawn whole: ``part`` takes what hangs together most, or one thing and what it is linked to.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
from typing import Any

from CortexOS.crew.flow_draw import _spread

LANE = 10
GAP = 18
BETWEEN = 46  # from one group to the next below it
LEVEL = 16  # a step in a line that is smaller than this looks like a mistake
WHOLE, PART, NEAR, MOST_LINES = 32, 24, 24, 40

Links = Sequence[tuple[str, str]]


def part(names: Sequence[str], links: Links, focus: str = "") -> list[str]:
    """What is drawn of a big map. ``focus``: that one and what it is linked to."""
    near: dict[str, list[str]] = {n: [] for n in names}
    for a, b in links:
        if a != b and a in near and b in near:
            near[a].append(b)
            near[b].append(a)
    rank = {n: i for i, n in enumerate(names)}
    if focus in near:
        some = sorted(dict.fromkeys(near[focus]), key=lambda n: (-len(near[n]), rank[n]))[: NEAR - 1]
        return [n for n in names if n == focus or n in set(some)]
    if len(names) <= WHOLE:
        return list(names)
    out: list[str] = []
    lines = 0
    left = [n for n in names if near[n]] or list(names)
    while left and len(out) < PART:
        have = set(out)
        best = max(left, key=lambda n: (sum(m in have for m in near[n]) > 0, len(near[n]), -rank[n]))
        more = sum(m in have for m in set(near[best]))
        left.remove(best)
        if lines + more <= MOST_LINES:
            out.append(best)
            lines += more
    return [n for n in names if n in set(out)]


def _groups(names: Sequence[str], near: Mapping[str, set[str]]) -> list[list[str]]:
    seen: set[str] = set()
    out = []
    for n in names:
        if n in seen:
            continue
        group, look = [], [n]
        seen.add(n)
        while look:
            at = look.pop(0)
            group.append(at)
            for m in sorted(near[at] - seen, key=names.index):
                seen.add(m)
                look.append(m)
        out.append(group)
    return out


def _columns(group: Sequence[str], links: Links, near: Mapping[str, set[str]], size: Mapping[str, float], across: int) -> dict[str, int]:
    """A column for each: neighbours in different ones and close together, the one side of a link to the right, no column much higher than the others."""
    hub = max(group, key=lambda n: (len(near[n]), -group.index(n)))
    order, look = [hub], [hub]
    while look:
        for m in sorted(near[look.pop(0)], key=lambda n: (-len(near[n]), group.index(n))):
            if m not in order:
                order.append(m)
                look.append(m)
    out = {hub: 0}
    high: dict[int, float] = {0: size[hub]}
    right = {(a, b) for a, b in links}

    def cost(n: str, c: int, at: Mapping[str, int], tall: Mapping[int, float]) -> float:
        total = 0.0
        for m in near[n]:
            if m in at and m != n:
                far = abs(at[m] - c)
                total += 400 if far == 0 else (far - 1) * 5
                if (n, m) in right and c > at[m] or (m, n) in right and c < at[m]:
                    total += 2.2
        return total + ((tall.get(c, 0) + size[n]) / 130) ** 2 * 0.35

    def span(c: int, at: Mapping[str, int], without: str = "") -> int:
        used = [v for k, v in at.items() if k != without] + [c]
        return max(used) - min(used) + 1

    for n in order[1:]:
        reach = [c for c in range(min(out.values()) - 1, max(out.values()) + 2) if span(c, out) <= across]
        out[n] = min(reach, key=lambda c: (cost(n, c, out, high), abs(c), c))
        high[out[n]] = high.get(out[n], 0) + size[n]
    for _ in range(6):
        moved = False
        for n in order:
            was = out[n]
            high[was] -= size[n]
            reach = [c for c in range(min(out.values()) - 1, max(out.values()) + 2) if span(c, out, n) <= across]
            best = min(reach, key=lambda c: (round(cost(n, c, out, high), 6), c != was, c))
            out[n] = best
            high[best] = high.get(best, 0) + size[n]
            moved = moved or best != was
        if not moved:
            break
    while clash := next(((a, b) for a, b in links if a != b and a in out and b in out and out[a] == out[b]), None):  # more that hang together than columns: one more
        out[clash[1]] = max(out.values()) + 1
    used = {c: k for k, c in enumerate(sorted(set(out.values())))}
    return {n: used[c] for n, c in out.items()}


def _crossed(u: str, v: str, near: Mapping[str, list[str]], spot: Mapping[str, int]) -> int:
    """How many pairs of lines cross when u stands above v, less when v stands above u."""
    a, b = [spot[m] for m in near.get(u, ()) if m in spot], [spot[m] for m in near.get(v, ()) if m in spot]
    return sum((x > y) - (x < y) for x in a for y in b)


def _order(rows: list[list[str]], hops: Links) -> list[list[str]]:
    """The order in each column with few crossings: by the middle of the neighbours, then neighbours changing places as long as it helps."""
    left: dict[str, list[str]] = {}
    right: dict[str, list[str]] = {}
    for a, b in hops:
        right.setdefault(a, []).append(b)
        left.setdefault(b, []).append(a)

    def crossings(r: Sequence[Sequence[str]]) -> int:
        total = 0
        for one, two in pairwise(r):
            spot = {n: i for i, n in enumerate(two)}
            ends = [spot[m] for n in one for m in sorted(right.get(n, ()), key=lambda m: spot[m])]
            total += sum(x > y for i, x in enumerate(ends) for y in ends[i + 1 :])
        return total

    best, least = [list(r) for r in rows], crossings(rows)
    now = [list(r) for r in rows]
    for turn in range(10):
        forth = turn % 2 == 0
        for i in range(1, len(now)) if forth else range(len(now) - 2, -1, -1):
            spot, near = {n: k for k, n in enumerate(now[i - 1 if forth else i + 1])}, left if forth else right
            mid = {n: sum(spot[m] for m in near[n]) / len(near[n]) if near.get(n) else k * len(spot) / max(1, len(now[i])) for k, n in enumerate(now[i])}
            now[i].sort(key=lambda n: mid[n])
        for _ in range(4):
            better = False
            for i, row in enumerate(now):
                before = {n: k for k, n in enumerate(now[i - 1])} if i else {}
                after = {n: k for k, n in enumerate(now[i + 1])} if i + 1 < len(now) else {}
                for k in range(len(row) - 1):
                    if _crossed(row[k], row[k + 1], left, before) + _crossed(row[k], row[k + 1], right, after) > 0:
                        row[k], row[k + 1] = row[k + 1], row[k]
                        better = True
            if not better:
                break
        if (n := crossings(now)) < least:
            best, least = [list(r) for r in now], n
        if not least:
            break
    return best


def _heights(rows: Sequence[Sequence[str]], hops: Links, size: Mapping[str, float]) -> dict[str, float]:
    """The middle of each card and lane. Lines as straight as the room between the cards allows."""

    def apart(row: Sequence[str]) -> list[float]:
        return [(size[a] + size[b]) / 2 + GAP for a, b in pairwise(row)]

    y: dict[str, float] = {}
    for row in rows:
        gaps, at = apart(row), 0.0
        whole = sum(gaps)
        for n, gap in zip(row, [*gaps, 0.0], strict=True):
            y[n] = at - whole / 2
            at += gap
    near: dict[str, list[str]] = {}
    for a, b in hops:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    for turn in range(14):
        for row in rows if turn % 2 == 0 else list(reversed(rows)):
            wish = [sum(y[m] for m in near[n]) / len(near[n]) if near.get(n) else y[n] for n in row]
            for n, at in zip(row, _spread(wish, apart(row)), strict=True):
                y[n] = at
    # A line that is nearly level is made level, where the cards beside it leave room.
    place = {n: (row, k) for row in rows for k, n in enumerate(row)}

    def fits(n: str, at: float) -> bool:
        row, k = place[n]
        gaps = apart(row)
        return (k == 0 or at - y[row[k - 1]] >= gaps[k - 1] - 0.05) and (k + 1 == len(row) or y[row[k + 1]] - at >= gaps[k] - 0.05)

    for _ in range(3):
        for a, b in sorted(hops, key=lambda h: abs(y[h[0]] - y[h[1]])):
            if 0.05 < abs(y[a] - y[b]) < LEVEL:
                one, other = (a, b) if len(near[a]) <= len(near[b]) else (b, a)
                for n, to in ((one, y[other]), (other, y[one])):
                    if fits(n, to):
                        y[n] = to
                        break
    return y


def _group(group: Sequence[str], links: Links, near: Mapping[str, set[str]], size: Mapping[str, float], across: int) -> dict[str, Any]:
    column = _columns(group, links, near, size, across)
    count = max(column.values()) + 1
    rows: list[list[str]] = [[n for n in group if column[n] == c] for c in range(count)]
    size = dict(size)
    hops: list[tuple[str, str]] = []
    ways: list[tuple[str, str, list[str]]] = []
    for a, b in links:
        one, two = (a, b) if column[a] < column[b] else (b, a)
        way = [one]
        for c in range(column[one] + 1, column[two]):
            lane = f"\0{a}\0{b}\0{c}"
            size[lane] = LANE
            rows[c].append(lane)
            way.append(lane)
        way.append(two)
        hops += pairwise(way)
        ways.append((a, b, way))
    rows = _order(rows, hops)
    y = _heights(rows, hops, size)
    top = min(y[n] - size[n] / 2 for n in y)
    where = {n: c for c, row in enumerate(rows) for n in row}
    return {
        "cols": count, "h": max(y[n] + size[n] / 2 for n in y) - top,
        "cards": [(n, column[n], y[n] - size[n] / 2 - top, size[n]) for n in group],
        "lines": [(a, b, [(where[n], y[n] - top) for n in way]) for a, b, way in ways],
    }  # fmt: skip


def lay(cards: Sequence[tuple[str, float]], links: Iterable[tuple[str, str]], across: int = 4) -> dict[str, Any]:
    """``cards``: (name, height). ``across``: how many stand beside each other. Gives columns, cards and lines by column and height."""
    across = max(2, min(int(across), 8))
    size = dict(cards)
    names = list(size)
    seen: set[frozenset[str]] = set()
    pairs = []
    for a, b in links:  # one line for two that are linked twice or both ways
        if a != b and a in size and b in size and frozenset((a, b)) not in seen:
            seen.add(frozenset((a, b)))
            pairs.append((a, b))
    near: dict[str, set[str]] = {n: set() for n in names}
    for a, b in pairs:
        near[a].add(b)
        near[b].add(a)
    groups = _groups(names, near)
    tied = sorted((g for g in groups if len(g) > 1), key=lambda g: -len(g))
    drawn = [_group(g, [p for p in pairs if p[0] in g], near, size, across) for g in tied]
    wide = max([across if len(drawn) > 1 or any(len(g) == 1 for g in groups) else 1, *(d["cols"] for d in drawn)], default=1)
    out: dict[str, Any] = {"cols": 1, "h": 0.0, "cards": [], "lines": [], "alone": None}
    top, shelf, at = 0.0, 0.0, 0
    used = 1
    for d in drawn:
        if at and at + d["cols"] > wide:
            top, shelf, at = top + shelf + BETWEEN, 0.0, 0
        out["cards"] += [{"id": n, "col": at + c, "y": round(top + y, 1), "h": h} for n, c, y, h in d["cards"]]
        out["lines"] += [{"from": a, "to": b, "way": [[at + c, round(top + y, 1)] for c, y in way]} for a, b, way in d["lines"]]
        at += d["cols"]
        used, shelf = max(used, at), max(shelf, d["h"])
    top += shelf
    alone = [g[0] for g in groups if len(g) == 1]
    if alone:
        if drawn:
            top += BETWEEN
            out["alone"] = round(top, 1)
            top += 34  # a line of words stands there
        wide = min(wide, max(used, len(alone)))
        used = max(used, wide)
        ends = [top] * wide
        for n in alone:
            c = min(range(wide), key=lambda k: (ends[k], k))
            out["cards"].append({"id": n, "col": c, "y": round(ends[c], 1), "h": size[n]})
            ends[c] += size[n] + GAP
        top = max(ends) - GAP
    out["cards"].sort(key=lambda c: (c["col"], c["y"]))
    return {**out, "cols": used, "h": round(top, 1)}
