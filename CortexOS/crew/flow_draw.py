"""Where each card of a workflow stands and how the lines run: our own drawing, always tidy, the same for the same work.

Wide: layers from left to right. A card stands one layer after the last thing it needs, a line that passes a layer
gets a lane of its own there, and the order inside a layer is the one with the fewest crossings. Lines leave a card in
the middle of its right side and arrive in the middle of a left side, as one soft curve inside the gap between two
layers, so a line can never touch a card. When the page is too narrow the picture goes on in a second band, but only
where a single line crosses, and that line walks round the outside.

Down (a phone, a chat): one card under the other, in an order where what feeds a card stands close above it. Lines
that pass a card run in lanes on the left, outside every card.

Nothing here knows what a step does. It takes names and links and gives numbers.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise, permutations
from math import factorial
from typing import Any

CARD_W, CARD_H = 176, 134
GAP_X, GAP_Y = 48, 24
TIGHT_W, TIGHT_X = 156, 36  # a little closer, before a picture goes on in a second band
LANE = 14  # the height of a line's own way past a layer
BAND_GAP = 64
DOWN_H, DOWN_GAP, RAIL = 72, 28, 18
CURVE = 14

Links = Sequence[tuple[str, str]]


def _keys(names: Sequence[str], links: Links, about: Mapping[str, Any]) -> dict[str, tuple[Any, ...]]:
    """What a card is, whatever it is called: its own words, what feeds it and what it feeds. The same work sorts the same."""
    into: dict[str, list[str]] = {n: [] for n in names}
    outof: dict[str, list[str]] = {n: [] for n in names}
    for a, b in links:
        into[b].append(a)
        outof[a].append(b)
    key: dict[str, str] = {n: str(about.get(n, "")) for n in names}
    for _ in range(len(names)):  # a few rounds of telling the neighbours, then two cards with one key are the same card
        key = {n: _short(key[n] + "<" + ",".join(sorted(key[m] for m in into[n])) + ">" + ",".join(sorted(key[m] for m in outof[n]))) for n in names}
    return {n: (str(about.get(n, "")), key[n]) for n in names}


def _short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def layers(names: Sequence[str], links: Links) -> dict[str, int]:
    """The longest way to each card, and then what nothing waits for so early moves up to where it is used."""
    into: dict[str, list[str]] = {n: [] for n in names}
    outof: dict[str, list[str]] = {n: [] for n in names}
    for a, b in links:
        into[b].append(a)
        outof[a].append(b)
    at: dict[str, int] = {}

    def depth(n: str, seen: tuple[str, ...] = ()) -> int:
        if n in seen:
            raise ValueError("a circle cannot be drawn")
        if n not in at:
            at[n] = 1 + max((depth(m, (*seen, n)) for m in into[n]), default=-1)
        return at[n]

    for n in names:
        depth(n)
    for n in sorted(names, key=lambda n: -at[n]):
        if outof[n]:
            at[n] = min(at[m] for m in outof[n]) - 1
    return at


def crossings(rows: Sequence[Sequence[str]], hops: Iterable[tuple[str, str]]) -> int:
    """How many pairs of lines cross between neighbouring layers."""
    where = {n: (i, k) for i, row in enumerate(rows) for k, n in enumerate(row)}
    by: dict[int, list[tuple[int, int]]] = {}
    for a, b in hops:
        by.setdefault(where[a][0], []).append((where[a][1], where[b][1]))
    return sum((a[0] - b[0]) * (a[1] - b[1]) < 0 for pairs in by.values() for i, a in enumerate(pairs) for b in pairs[i + 1 :])


def _bends(rows: Sequence[Sequence[str]], hops: Sequence[tuple[str, str]]) -> float:
    """How far lines go up and down in all, with each layer in the middle. The tie-break between orders."""
    where = {n: k - (len(row) - 1) / 2 for row in rows for k, n in enumerate(row)}
    return sum(abs(where[a] - where[b]) for a, b in hops)


def _surely(rows: list[list[str]], hops: list[tuple[str, str]]) -> list[list[str]] | None:
    """The best orders there are, layer by layer. Lines only run between neighbours, so what came before is remembered once
    for each order of the last layer. None when a layer has too many orders to try them all."""
    many = [factorial(len(r)) for r in rows]
    if max(a * b for a, b in pairwise([*many, 1])) > 3000:
        return None
    layer = {n: i for i, r in enumerate(rows) for n in r}
    by: dict[int, list[tuple[str, str]]] = {}
    for a, b in hops:
        by.setdefault(layer[a], []).append((a, b))
    best: list[tuple[int, float, list[list[str]]]] = [(0, 0.0, [list(p)]) for p in permutations(rows[0])]
    for i in range(1, len(rows)):
        now = []
        for order in permutations(rows[i]):
            two = [(c + crossings([last[-1], order], by.get(i - 1, [])), round(b + _bends([last[-1], order], by.get(i - 1, [])), 3), last) for c, b, last in best]
            c, b, last = min(two, key=lambda x: x[:2])
            now.append((c, b, [*last, list(order)]))
        best = now
    return min(best, key=lambda x: x[:2])[2]


def _ordered(rows: list[list[str]], hops: list[tuple[str, str]]) -> list[list[str]]:
    """The order in each layer with the fewest crossings: the best there is when they are few, else by the middle of the neighbours."""
    if (sure := _surely(rows, hops)) is not None:
        return sure
    up: dict[str, list[str]] = {}
    down: dict[str, list[str]] = {}
    for a, b in hops:
        up.setdefault(b, []).append(a)
        down.setdefault(a, []).append(b)

    def worth(r: list[list[str]]) -> tuple[int, float]:
        return crossings(r, hops), round(_bends(r, hops), 3)

    def sweep(r: list[list[str]], forth: bool) -> list[list[str]]:
        r = [list(x) for x in r]
        for i in range(1, len(r)) if forth else range(len(r) - 2, -1, -1):
            near, side = up if forth else down, r[i - 1 if forth else i + 1]
            spot = {n: k for k, n in enumerate(side)}
            mid = {n: sum(spot[m] for m in near.get(n, [])) / len(near[n]) if near.get(n) else float(k) for k, n in enumerate(r[i])}
            r[i].sort(key=lambda n: mid[n])
        return r

    def polish(r: list[list[str]]) -> tuple[tuple[int, float], list[list[str]]]:
        best = worth(r)
        better = True
        while better and best != (0, 0.0):
            better = False
            for i, row in enumerate(r):
                tries = permutations(row) if len(row) <= 4 else ([*row[:a], row[b], *row[a + 1 : b], row[a], *row[b + 1 :]] for a in range(len(row)) for b in range(a + 1, len(row)))
                for order in tries:
                    one = [*r[:i], list(order), *r[i + 1 :]]
                    if (now := worth(one)) < best:
                        best, r, better = now, one, True
        return best, r

    found = polish(rows)
    for start in (rows, [list(reversed(x)) for x in rows]):
        r = start
        for turn in range(6):
            r = sweep(r, turn % 2 == 0)
            found = min(found, polish(r), key=lambda x: x[0])
            if found[0][0] == 0 and turn > 1:
                break
    return found[1]


def _spread(wish: Sequence[float], apart: Sequence[float]) -> list[float]:
    """Places as near as possible to the wishes, in this order, and at least ``apart`` from one to the next."""
    shift = [0.0]
    for gap in apart:
        shift.append(shift[-1] + gap)
    blocks: list[list[float]] = []  # [sum, count]
    for w, s in zip(wish, shift, strict=True):
        blocks.append([w - s, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            a, n = blocks.pop()
            blocks[-1][0] += a
            blocks[-1][1] += n
    out = [total / n for total, n in blocks for _ in range(int(n))]
    return [x + s for x, s in zip(out, shift, strict=True)]


def _heights(rows: Sequence[Sequence[str]], hops: Sequence[tuple[str, str]], lanes: set[str]) -> dict[str, float]:
    """The middle of each card or lane, up and down. Cards of one layer stand at even distances; lines are as straight as that allows."""

    def size(n: str) -> float:
        return LANE if n in lanes else CARD_H

    def apart(row: Sequence[str]) -> list[float]:
        return [(size(a) + size(b)) / 2 + GAP_Y for a, b in pairwise(row)]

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
    for turn in range(12):
        for row in rows if turn % 2 == 0 else list(reversed(rows)):
            wish = [sum(y[m] for m in near[n]) / len(near[n]) if near.get(n) else y[n] for n in row]
            for n, at in zip(row, _spread(wish, apart(row)), strict=True):
                y[n] = at
    # A small step in a line looks like a mistake: a card that is nearly level with its neighbour is put level, where there is room.
    row_of = {n: row for row in rows for n in row}

    def fits(n: str, at: float) -> bool:
        row = row_of[n]
        k = row.index(n)
        return len(row) < 3 and (k == 0 or at - y[row[k - 1]] >= apart(row)[k - 1] - 0.05) and (k + 1 == len(row) or y[row[k + 1]] - at >= apart(row)[k] - 0.05)

    for _ in range(len(rows)):
        for a, b in hops:
            if 0.05 < abs(y[a] - y[b]) < 18:
                for one, other in ((a, b), (b, a)):
                    level, look = {one}, [one]  # what is level with it already moves along
                    while look:
                        more = [m for m in near[look.pop()] if m not in level and abs(y[m] - y[one]) < 0.05]
                        level.update(more)
                        look += more
                    if all(fits(n, y[other]) for n in level):
                        to = y[other]
                        for n in level:
                            y[n] = to
                        break
    # The cards of a layer stay evenly spaced: when a layer was pulled apart, the free room is shared out.
    for row in rows:
        cards = [n for n in row if n not in lanes]
        if len(cards) > 2 and len(cards) == len(row):
            step = (y[row[-1]] - y[row[0]]) / (len(row) - 1)
            for k, n in enumerate(row):
                y[n] = y[row[0]] + k * step
    return y


def _n(value: float) -> float:
    out = round(value, 1)
    return int(out) if out == int(out) else out


def _walk(points: Sequence[tuple[float, float]], r: float = CURVE) -> str:
    """A way of straight pieces with round corners."""
    d = f"M{_n(points[0][0])} {_n(points[0][1])}"
    for (ax, ay), (bx, by), (cx, cy) in zip(points, points[1:], points[2:], strict=False):
        one, two = abs(bx - ax) + abs(by - ay), abs(cx - bx) + abs(cy - by)
        k = min(r, one / 2, two / 2)
        if not one or not two:
            continue
        sx, sy = bx - (bx - ax) / one * k, by - (by - ay) / one * k
        ex, ey = bx + (cx - bx) / two * k, by + (cy - by) / two * k
        d += f"L{_n(sx)} {_n(sy)}Q{_n(bx)} {_n(by)} {_n(ex)} {_n(ey)}"
    return d + f"L{_n(points[-1][0])} {_n(points[-1][1])}"


def _cuts(count: int, spans: Sequence[tuple[int, int]], most: int) -> list[int]:
    """Where the picture may go on in a new band: before layer k, only when a single line goes across. Even bands, as few as possible."""
    if count <= most:
        return []
    good = [k for k in range(1, count) if sum(a < k <= b for a, b in spans) == 1]
    best: tuple[int, int, list[int]] | None = None

    def look(start: int, cuts: list[int]) -> None:
        nonlocal best
        if count - start <= most:
            sizes = [b - a for a, b in pairwise([0, *cuts, count])]
            worth = (len(cuts), max(sizes) - min(sizes), cuts)
            if best is None or worth[:2] < best[:2] or (worth[:2] == best[:2] and cuts > best[2]):
                best = worth
            return
        for k in good:
            if start < k <= start + most:
                look(k, [*cuts, k])

    look(0, [])
    return best[2] if best else []


def wide(names: Sequence[str], links: Links, about: Mapping[str, Any] | None = None, most: int = 99, *, tight: bool = False) -> dict[str, Any]:
    """Left to right. ``most``: how many layers fit beside each other."""
    card, gap = (TIGHT_W, TIGHT_X) if tight else (CARD_W, GAP_X)
    links = list(dict.fromkeys(links))
    if not names:
        return {"w": 0, "h": 0, "cards": [], "lines": [], "layers": 0, "bands": 1, "gap": gap, "across": 0}
    key = _keys(names, links, about or {})
    names = sorted(names, key=lambda n: key[n])
    links = sorted(links, key=lambda e: (key[e[0]], key[e[1]]))
    layer = layers(names, links)
    count = max(layer.values()) + 1
    cuts = _cuts(count, [(layer[a], layer[b]) for a, b in links], most)
    lanes: set[str] = set()
    rows: list[list[str]] = [[n for n in names if layer[n] == k] for k in range(count)]
    ways: dict[tuple[str, str], list[str]] = {}
    hops: list[tuple[str, str]] = []
    for a, b in links:
        way = [a]
        for k in range(layer[a] + 1, layer[b]):
            lane = f"\0{a}\0{b}\0{k}"
            lanes.add(lane)
            rows[k].append(lane)
            way.append(lane)
        way.append(b)
        ways[a, b] = way
        hops += pairwise(way)
    side = [sum(k >= c for c in cuts) for k in range(count)]  # the band of each layer
    spot: dict[str, tuple[float, float]] = {}
    top, right = 0.0, 0.0
    tops: list[tuple[float, float]] = []
    where = {n: k for k, row in enumerate(rows) for n in row}
    for band in range(len(cuts) + 1):
        mine = [k for k in range(count) if side[k] == band]
        inside = [(a, b) for a, b in hops if where[a] in mine and where[b] in mine]
        part = _ordered([rows[k] for k in mine], inside)
        y = _heights(part, inside, lanes)
        low = min(y[n] - (LANE if n in lanes else CARD_H) / 2 for r in part for n in r)
        high = max(y[n] + (LANE if n in lanes else CARD_H) / 2 for r in part for n in r)
        for i, r in enumerate(part):
            for n in r:
                spot[n] = (i * (card + gap), round(top + y[n] - low, 1))
        tops.append((top, top + high - low))
        right = max(right, len(mine) * (card + gap) - gap)
        top += high - low + BAND_GAP
    pad = gap / 2 if cuts else 0
    lines = []
    for (a, b), way in ways.items():
        d = ""
        for one, two in pairwise(way):
            (x0, y0), (x1, y1) = spot[one], spot[two]
            x0, x1 = x0 + card + pad, x1 + pad
            if side[where[one]] == side[where[two]]:
                mid = gap / 2
                if not d:
                    d = f"M{_n(x0)} {_n(y0)}"
                d += f"H{_n(x1)}" if abs(y0 - y1) < 0.05 else f"C{_n(x0 + mid)} {_n(y0)} {_n(x1 - mid)} {_n(y1)} {_n(x1)} {_n(y1)}"
            else:  # round the outside: right, down between the bands, back to the left
                turn = tops[side[where[one]]][1] + BAND_GAP / 2
                walk = _walk([(x0, y0), (x0 + pad, y0), (x0 + pad, turn), (0, turn), (0, y1), (x1, y1)])
                d = d + walk.replace("M", "L", 1) if d else walk
            if two in lanes:
                d += f"H{_n(x1 + card)}"
        lines.append({"from": a, "to": b, "d": d})
    cards = [{"id": n, "x": _n(spot[n][0] + pad), "y": _n(spot[n][1] - CARD_H / 2), "w": card, "h": CARD_H, "layer": layer[n]} for n in names]
    return {
        "w": _n(right + 2 * pad), "h": _n(top - BAND_GAP), "cards": sorted(cards, key=lambda c: (side[c["layer"]], c["layer"], c["y"])), "lines": lines, "layers": count, "bands": len(cuts) + 1, "gap": gap,
        "across": max(sum(side[k] == b for k in range(count)) for b in range(len(cuts) + 1)),
    }  # fmt: skip


def _in_line(names: Sequence[str], links: Links) -> list[str]:
    """One order from top to bottom where what a card needs stands as close above it as it can."""
    into: dict[str, list[str]] = {n: [] for n in names}
    fed: set[str] = set()
    for a, b in links:
        into[b].append(a)
        fed.add(a)
    out: list[str] = []

    def weight(n: str) -> int:
        return 1 + sum(weight(m) for m in into[n])

    def put(n: str) -> None:
        if n in out:
            return
        for m in sorted(into[n], key=lambda m: (-weight(m), names.index(m))):  # the longer branch first, the short one lands right above
            put(m)
        out.append(n)

    for n in names:
        if n not in fed:
            put(n)
    return out


def down(names: Sequence[str], links: Links, about: Mapping[str, Any] | None = None, width: int = 340) -> dict[str, Any]:
    """From top to bottom, for a phone and for a chat. Cards take the whole width beside the lanes."""
    links = list(dict.fromkeys(links))
    if not names:
        return {"w": width, "h": 0, "cards": [], "lines": [], "lanes": 0}
    key = _keys(names, links, about or {})
    names = sorted(names, key=lambda n: key[n])
    links = sorted(links, key=lambda e: (key[e[0]], key[e[1]]))
    order = _in_line(names, links)
    at = {n: i for i, n in enumerate(order)}
    far = sorted(((at[a], at[b], a, b) for a, b in links if at[b] - at[a] > 1), key=lambda s: (s[1] - s[0], s[0]))
    lane: dict[tuple[str, str], int] = {}
    held: list[list[tuple[int, int, str]]] = []  # what runs in each lane, the nearest lane first
    for lo, hi, a, b in far:
        for k, runs in enumerate(held):
            if all(hi <= x or lo >= y or t == b for x, y, t in runs):  # lines into the same card may share a lane
                runs.append((lo, hi, b))
                lane[a, b] = k
                break
        else:
            held.append([(lo, hi, b)])
            lane[a, b] = len(held) - 1
    left = len(held) * RAIL + (6 if held else 0)
    pitch = DOWN_H + DOWN_GAP
    lines = []
    for a, b in links:
        ya, yb = at[a] * pitch, at[b] * pitch
        if (a, b) not in lane:
            x = left + 34
            d = f"M{_n(x)} {_n(ya + DOWN_H)}V{_n(yb)}"
        else:
            x = left - 6 - lane[a, b] * RAIL - RAIL / 2
            d = _walk([(left, ya + DOWN_H * 0.68), (x, ya + DOWN_H * 0.68), (x, yb + DOWN_H * 0.32), (left, yb + DOWN_H * 0.32)], 9)
        lines.append({"from": a, "to": b, "d": d})
    layer = layers(names, links)
    cards = [{"id": n, "x": left, "y": at[n] * pitch, "w": width - left, "h": DOWN_H, "layer": layer[n]} for n in order]
    return {"w": width, "h": len(order) * pitch - DOWN_GAP, "cards": cards, "lines": lines, "lanes": len(held)}


def both(names: Sequence[str], links: Links, about: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Every picture a page may need: down, and wide for each number of layers that can stand beside each other, the best first."""
    whole = wide(names, links, about)
    pictures, seen = [whole], {whole["across"]} if names else set()
    for most in range(whole["layers"] - 1, 1, -1):
        one = wide(names, links, about, most)
        if one["across"] <= most and one["across"] not in seen:
            seen.add(one["across"])
            pictures.append(one)
    pictures += [wide(names, links, about, p["across"], tight=True) for p in pictures if p["across"] > 3]
    return {"down": down(names, links, about), "wide": sorted(pictures, key=lambda p: (p["bands"], -p["w"]))}
