"""HTTP routes for the company's own map and the work that begins on it. Prefix ``/crew/constructor``, customer mode only.

Work drawn here is a flow like any other: it is kept, tried, run and approved by the routes of ``/crew/flows``.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import APIRouter, Depends

from CortexOS.crew import (
    ask_model,
    constructor,
    constructor_draw,
    flow_make,
    flow_steps,
    flow_things,
)
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.constructor import CONFIRMED, Onto
from CortexOS.crew.flow_routes import _plain, _writer
from CortexOS.crew.flow_words import MAX_WORDS
from CortexOS.crew.netie_brain import BrainError, Person, clean
from CortexOS.crew.netie_routes import person
from CortexOS.crew.netie_work import ACTIONS, ADDED

FIGURES = 3  # that stand on a card; the rest is one press away


def _wide(text: str) -> float:
    """About how wide a few letters are on a card, a little more than less."""
    return sum(15.6 if unicodedata.east_asian_width(c) in "WF" or c in "WM" else 5.0 if c in "iljtfr.,:;'!| " else 11.5 if c.isupper() or c in "mw@%" else 8.4 for c in text)


def _tall(name: str, count: str, lines: int) -> int:
    """The height of a card in the picture: its whole name, however long, then a line for each figure. The page draws it at 184 wide."""
    room = 158 - (len(count) * 8 + 10 if count else 0)
    rows, at = 1, 0.0
    for word in name.split():
        w = _wide(word)
        if at and at + 5 + w > room:
            rows, at = rows + 1, 0.0
        if w > room:  # one word that is wider than the card is broken, and a letter that does not fit goes down whole
            rows += int(w // (room - 15))
            w %= room - 15
        at += (5 if at else 0) + w
    return 21 * rows + 23 + (lines * 20 + 9 if lines else 0)


def _picture(cards: Iterable[tuple[str, int]], links: Iterable[Mapping[str, Any]], across: int, focus: str = "") -> dict[str, Any]:
    sizes = dict(cards)
    pairs = [(str(x["from"]), str(x["to"])) for x in links if x["from"] in sizes and x["to"] in sizes]
    some = constructor_draw.part(list(sizes), pairs, focus)
    return {**constructor_draw.lay([(n, sizes[n]) for n in some], pairs, across), "shown": len(some), "total": len(sizes), "focus": focus if focus in sizes else ""}


def seen(onto: Onto, across: int, focus: str) -> dict[str, Any]:
    """The map for the page. Drawn is only what DMS calls confirmed; the rest is a list beside it."""
    on: dict[str, list[str]] = {}
    for f in sorted(onto.figures.values(), key=lambda f: str(f["name"]).casefold()):
        if f["use"]:
            on.setdefault(f["on"], []).append(f["id"])
    things = sorted(onto.things.values(), key=lambda t: str(t["name"]).casefold())
    sure = [t for t in things if t["state"] == CONFIRMED]
    cards = [(t["id"], _tall(t["name"], f"{t['rows']:,}" if t["rows"] is not None else "", min(len(on.get(t["id"], [])), FIGURES + 1) or (0 if t["use"] else 1))) for t in sure]

    def bare(row: Mapping[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k != "ask"}

    return {
        "state": onto.state, "say": onto.say, "at": onto.at, "old": onto.old, "later": onto.later, "left_out": onto.left_out,
        "things": [{**bare(t), "figures": on.get(t["id"], []), "reach": onto.reach(t["id"])[:12] if t["use"] else []} for t in things],
        "figures": [bare(f) for f in sorted(onto.figures.values(), key=lambda f: str(f["name"]).casefold())], "links": [bare(x) for x in onto.links.values()],
        "map": _picture(cards, [x for x in onto.links.values() if x["use"]], across, focus),
    }  # fmt: skip


def kept_here(me: Person, across: int) -> dict[str, Any]:
    """What Netie itself keeps for this company, with real counts: the same map goes on with it, and it is there without DMS."""
    got = flow_things.Map(flow_make.current(), me).draw()
    cards = [(t["id"], _tall(t["name"], f"{t['count']:,}", 1 if t["line"] else 0)) for t in got["things"]]
    return {**got, "map": _picture(cards, got["links"], across)}


def sources() -> list[dict[str, str]]:
    """What else can be read with one press: Netie's own records, each step that needs nothing before it."""
    out = []
    for does, (says, given, gives) in ACTIONS.items():
        if gives == "table" and does not in constructor.STEPS and all(k.endswith("?") for k in given) and not flow_steps.missing(does):
            out.append({"does": does, "says": says, "picture": ADDED[does].picture if does in ADDED else "tasks"})
    return out


def build_constructor_router(loop: ask_model.Loop) -> APIRouter:
    """``loop``: the one of the flows, so that a sentence said here finds the model too."""
    router = APIRouter(prefix="/crew/constructor", dependencies=[Depends(customer_gate), Depends(loop)])

    @router.get("")
    def whole(across: int = 3, focus: str = "", now: bool = False, quick: bool = False) -> dict[str, Any]:
        """The map. ``focus``: one thing and what it is linked to. ``now``: ask DMS again. ``quick``: what is here already, without a wait."""
        with _plain():
            me, wide = person(), max(1, min(across, 8))
            onto = constructor.glance() if quick and not now else constructor.page(now)
            return {**seen(onto, wide, focus[:200]), "here": kept_here(me, wide), "sources": sources(), "can_change": me.role != "viewer"}

    @router.post("/say", status_code=201)
    def say(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """A sentence becomes a flow. Here a word means a thing of the company's map before anything else."""
        with _plain():
            me, words = _writer(), body.get("say")
            if not isinstance(words, str) or not words.strip():
                raise BrainError("Write a sentence first.", 422)
            return flow_make.current().draw(clean(words, MAX_WORDS), me, things_first=True)

    @router.post("/start", status_code=201)
    def start(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """A thing or a figure that was pressed becomes the smallest flow that shows it. Nothing runs."""
        with _plain():
            me = _writer()
            return flow_make.current().new(constructor.body_for(body, constructor.page()), me)

    return router


__all__ = ["build_constructor_router", "kept_here", "seen"]
