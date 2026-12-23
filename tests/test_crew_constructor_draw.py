"""The drawing of the map: no line through a card, no card on another, whatever hangs together."""

from __future__ import annotations

import random
import time
from typing import Any

import pytest

from CortexOS.crew import constructor_draw as draw


def look(got: dict[str, Any], links: list[tuple[str, str]]) -> None:
    """In every column: cards and the lanes of the lines that pass there never share a height."""
    held: dict[int, list[tuple[float, float]]] = {}
    where = {c["id"]: c for c in got["cards"]}
    for c in got["cards"]:
        assert 0 <= c["col"] < got["cols"] and c["y"] >= -0.1 and c["y"] + c["h"] <= got["h"] + 0.1
        held.setdefault(c["col"], []).append((c["y"], c["y"] + c["h"]))
    for x in got["lines"]:
        way = x["way"]
        assert [c for c, _ in way] == list(range(way[0][0], way[0][0] + len(way))) and len(way) > 1  # always to the next column
        ends = {way[0][0], way[-1][0]}
        assert ends == {where[x["from"]]["col"], where[x["to"]]["col"]}
        for c, y in way[1:-1]:
            held[c].append((y - 4, y + 4))
        for c, y in (way[0], way[-1]):
            card = next(k for k in (where[x["from"]], where[x["to"]]) if k["col"] == c)
            assert card["y"] < y < card["y"] + card["h"]
    for spans in held.values():
        spans.sort()
        for (_, low), (high, _) in zip(spans, spans[1:], strict=False):
            assert high >= low + 5, "two touch"
    assert {frozenset((x["from"], x["to"])) for x in got["lines"]} == {frozenset(p) for p in links if p[0] != p[1]}


def test_nothing_touches_in_a_thousand_maps() -> None:
    rng = random.Random(8)
    for _ in range(1000):
        n = rng.randint(1, 32)
        names = [f"t{i}" for i in range(n)]
        links = [(rng.choice(names), rng.choice(names)) for _ in range(rng.randint(0, min(40, n * 2)))]
        got = draw.lay([(k, rng.choice([44, 62, 90, 131])) for k in names], links, rng.randint(2, 6))
        assert {c["id"] for c in got["cards"]} == set(names)
        look(got, links)


def test_the_same_map_is_the_same_picture() -> None:
    cards, links = [(k, 44.0) for k in "abcdef"], [("a", "b"), ("c", "b"), ("d", "b"), ("e", "f")]
    assert draw.lay(cards, links, 4) == draw.lay(cards, links, 4)


def test_nothing_one_and_a_ring() -> None:
    assert draw.lay([], [])["h"] == 0
    assert draw.lay([("a", 44)], [("a", "a")])["lines"] == []
    ring = [("a", "b"), ("b", "c"), ("c", "a"), ("b", "a")]
    look(draw.lay([(k, 44) for k in "abc"], ring, 2), ring)  # three that all hang together need three columns, also where two were wished for


def test_a_star_stands_on_both_sides_and_is_not_a_tower() -> None:
    names = ["hub", *(f"t{i}" for i in range(20))]
    links = [(n, "hub") for n in names[1:]]
    got = draw.lay([(n, 44) for n in names], links, 4)
    look(got, links)
    assert got["cols"] >= 3 and got["h"] < 12 * 62


def test_a_common_shape_has_no_crossing_and_reads_to_the_right() -> None:
    links = [("line", "order"), ("line", "item"), ("order", "customer"), ("order", "warehouse"), ("count", "item"), ("order", "warehouse")]
    got = draw.lay([(k, 60) for k in ("customer", "item", "order", "line", "count", "warehouse")], links, 3)
    look(got, links)
    col = {c["id"]: c["col"] for c in got["cards"]}
    assert col["line"] < col["order"] < col["customer"]


@pytest.mark.parametrize("focus", ["", "t3"])
def test_four_hundred_things_are_a_readable_part(focus: str) -> None:
    names = [f"t{i}" for i in range(400)]
    links = [(f"t{i}", f"t{i % 9}") for i in range(9, 400) if i % 3]
    began = time.monotonic()
    some = draw.part(names, links, focus)
    drawn = [x for x in links if x[0] in some and x[1] in some]
    look(draw.lay([(n, 62) for n in some], drawn, 4), drawn)
    assert len(some) <= 24 and len(drawn) <= 40 and (not focus or focus in some) and time.monotonic() - began < 2


def test_the_worst_that_is_drawn_whole_is_quick() -> None:
    rng = random.Random(3)
    names = [f"t{i}" for i in range(32)]
    links = [(rng.choice(names), rng.choice(names)) for _ in range(200)]
    began = time.monotonic()
    look(draw.lay([(n, 62) for n in names], links, 5), links)
    assert time.monotonic() - began < 6
