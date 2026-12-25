"""The picture of a workflow is always tidy: thousands of random ones, looked at point by point."""

from __future__ import annotations

import random
import re
from itertools import pairwise, permutations, product
from typing import Any

import pytest

from CortexOS.crew import flow_draw as draw


def some_graph(rng: random.Random, most: int = 9) -> tuple[list[str], list[tuple[str, str]], dict[str, str]]:
    """What a workflow can look like: everything leads to one end, a card needs one to three others."""
    count = rng.randint(1, most)
    names = [f"s{i}" for i in range(count)]
    links: set[tuple[str, str]] = set()
    for i in range(1, count):
        for _ in range(rng.choice([0, 1, 1, 1, 2, 2, 3]) if i < count - 1 else 1):
            links.add((names[rng.randrange(max(0, i - rng.choice([1, 2, 4, 8])), i)], names[i]))
    fed = {a for a, _ in links}
    links |= {(n, names[-1]) for n in names[:-1] if n not in fed}
    return names, sorted(links), {n: rng.choice(["read", "keep", "sort", "write"]) for n in names}


def points(d: str) -> list[tuple[float, float]]:
    """A line as many points, close enough to each other that nothing fits between them."""
    out: list[tuple[float, float]] = []
    x = y = 0.0
    for c, rest in re.findall(r"([MLHVCQ])([^MLHVCQ]*)", d):
        v = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", rest)]
        if c == "M":
            x, y = v
            out.append((x, y))
            continue
        if c in "LHV":
            ways = [(x, y), (v[0] if c != "V" else x, v[-1] if c != "H" else y)]
        else:
            ways = [(x, y), *zip(v[::2], v[1::2], strict=True)]
        far = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in pairwise(ways))
        steps = max(1, int(far / 3))
        for k in range(1, steps + 1):
            t, row = k / steps, ways
            while len(row) > 1:
                row = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in pairwise(row)]
            out.append(row[0])
        x, y = ways[-1]
    return out


def look(p: dict[str, Any], links: list[tuple[str, str]]) -> None:
    cards = {c["id"]: c for c in p["cards"]}
    boxes = list(p["cards"])
    for i, a in enumerate(boxes):
        assert a["x"] >= 0 and a["y"] >= 0 and a["x"] + a["w"] <= p["w"] and a["y"] + a["h"] <= p["h"] + 0.11, "outside the picture"
        for b in boxes[i + 1 :]:
            apart_x = max(a["x"], b["x"]) - min(a["x"] + a["w"], b["x"] + b["w"])
            apart_y = max(a["y"], b["y"]) - min(a["y"] + a["h"], b["y"] + b["h"])
            assert max(apart_x, apart_y) >= 23.5, "two cards touch"
    assert sorted((x["from"], x["to"]) for x in p["lines"]) == sorted(links)
    for line in p["lines"]:
        way = points(line["d"])
        for x, y in way:
            assert -0.1 <= x <= p["w"] + 0.1 and -0.1 <= y <= p["h"] + draw.BAND_GAP, "a line leaves the picture"
            for c in boxes:
                assert not (c["x"] + 0.6 < x < c["x"] + c["w"] - 0.6 and c["y"] + 0.6 < y < c["y"] + c["h"] - 0.6), "a line runs through a card"
        for end, (x, y) in ((line["from"], way[0]), (line["to"], way[-1])):
            c = cards[end]
            assert c["x"] - 0.6 <= x <= c["x"] + c["w"] + 0.6 and c["y"] - 0.6 <= y <= c["y"] + c["h"] + 0.6, "a line ends in the air"


def test_three_thousand_workflows_are_tidy() -> None:
    rng = random.Random(7)
    for _ in range(3000):
        names, links, about = some_graph(rng, rng.choice([3, 6, 9, 9, 12]))
        got = draw.both(names, links, about)
        look(got["down"], links)
        for p in got["wide"]:
            look(p, links)
            lefts = sorted({c["x"] for c in p["cards"]})
            assert {round(b - a, 1) for a, b in pairwise(lefts)} <= {p["cards"][0]["w"] + p["gap"]}, "layers at uneven distances"
            for a, b in links:
                at = {c["id"]: c["layer"] for c in p["cards"]}
                assert at[a] < at[b], "a line that runs back"
        down = [c["y"] for c in got["down"]["cards"]]
        assert {b - a for a, b in pairwise(down)} <= {draw.DOWN_H + draw.DOWN_GAP}
        order = [c["id"] for c in got["down"]["cards"]]
        assert all(order.index(a) < order.index(b) for a, b in links)


def test_cards_of_one_layer_stand_evenly() -> None:
    rng = random.Random(3)
    seen = 0
    for _ in range(1500):
        names, links, about = some_graph(rng)
        p = draw.wide(names, links, about)
        by: dict[int, list[float]] = {}
        for c in p["cards"]:
            by.setdefault(c["layer"], []).append(c["y"])
        long = {k for a, b in links for k in range(1, 99) if (at := {c["id"]: c["layer"] for c in p["cards"]})[a] < k < at[b]}
        for k, ys in by.items():
            if len(ys) > 2 and k not in long:
                seen += 1
                steps = [round(b - a) for a, b in pairwise(sorted(ys))]
                assert max(steps) - min(steps) <= 1
    assert seen > 50


def fewest(rows: list[list[str]], hops: list[tuple[str, str]]) -> int:
    return min(draw.crossings(r, hops) for r in product(*[[list(p) for p in permutations(row)] for row in rows]))


def test_no_crossing_that_could_be_avoided() -> None:
    """Against every order there is, for graphs where that can be tried out."""
    rng = random.Random(11)
    tried = worse = 0
    while tried < 400:
        names, links, about = some_graph(rng, 8)
        layer = draw.layers(names, links)
        rows: list[list[str]] = [[n for n in names if layer[n] == k] for k in range(max(layer.values()) + 1)]
        hops: list[tuple[str, str]] = []
        for a, b in links:
            way = [a]
            for k in range(layer[a] + 1, layer[b]):
                way.append(f"{a}{b}{k}")
                rows[k].append(way[-1])
            hops += pairwise([*way, b])
        size = 1
        for row in rows:
            for k in range(2, len(row) + 1):
                size *= k
        if size > 3000:
            continue
        tried += 1
        worse += draw.crossings(draw._ordered(rows, hops), hops) > fewest(rows, hops)
    assert worse == 0


def test_the_same_work_is_the_same_picture() -> None:
    rng = random.Random(5)
    for _ in range(400):
        names, links, _about = some_graph(rng)
        about = {n: f"step {i}" for i, n in enumerate(names)}
        first = draw.both(names, links, about)
        new = dict(zip(names, rng.sample([f"n{i}" for i in range(20)], len(names)), strict=True))
        order = rng.sample(names, len(names))
        again = draw.both([new[n] for n in order], rng.sample([(new[a], new[b]) for a, b in links], len(links)), {new[n]: about[n] for n in names})

        def shape(p: dict[str, Any], said: dict[str, str]) -> Any:
            return sorted((said[c["id"]], c["x"], c["y"]) for c in p["cards"]), sorted((said[x["from"]], said[x["to"]], x["d"]) for x in p["lines"])

        assert shape(first["down"], about) == shape(again["down"], {new[n]: about[n] for n in names})
        assert [shape(p, about) for p in first["wide"]] == [shape(p, {new[n]: about[n] for n in names}) for p in again["wide"]]


def test_a_chain_is_one_straight_line_and_goes_on_in_a_second_band() -> None:
    names = [f"s{i}" for i in range(9)]
    links = list(pairwise(names))
    got = draw.both(names, links)
    whole = got["wide"][0]
    assert whole["w"] == 9 * draw.CARD_W + 8 * draw.GAP_X
    assert whole["bands"] == 1 and len({c["y"] for c in whole["cards"]}) == 1
    assert all("C" not in x["d"] for x in whole["lines"])
    assert [(p["across"], p["bands"], p["gap"] == draw.TIGHT_X) for p in got["wide"]] == [(9, 1, False), (9, 1, True), (5, 2, False), (5, 2, True), (3, 3, False), (2, 5, False)]
    assert got["down"]["lanes"] == 0


def test_a_circle_and_nothing() -> None:
    with pytest.raises(ValueError, match="circle"):
        draw.wide(["a", "b"], [("a", "b"), ("b", "a")])
    assert draw.both([], [])["down"]["cards"] == []
