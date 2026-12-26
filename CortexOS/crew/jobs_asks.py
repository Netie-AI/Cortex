"""What the helpers of a job ask a person, wherever it is kept.

A helper can ask in many places, and each part of the app keeps its own list: a question, an approval, whether something may go out to the
internet, what a page on a computer wants to send, a yes for steps on a laptop, the message of a campaign. Whoever is let go, with the
whole job or with one step, takes all of it along: nobody is left who could use the answer, and a yes that comes in the same moment finds
nothing to begin. One part that cannot be reached does not keep the others open.

What may go out to the internet, and what a page on a computer wants to send, is asked on the job itself. In a chat these stand on pages
of their own, and the answer comes as the next message. In a job nobody would be there to get it, so the helper stands and waits, as for
every other approval, and the call that asked says what came of it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from CortexOS.crew import (
    campaign,
    computers,
    laptop,
    pointer_hands,
    questions,
    team_room,
    trail,
    web_collect,
    web_find,
    web_research,
    web_store,
)
from CortexOS.crew.netie_brain import ALONE, Person

if TYPE_CHECKING:
    from CortexOS.crew.jobs_run import Run
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
Whose = Callable[[str], bool]
Do = Callable[[dict[str, Any]], Awaitable[str]]

WEB_OUT, COMPUTER_OUT = "web_out", "computer_out"
#: What runs by itself for minutes after it was asked for.
LONG: Mapping[str, Any] = {"research": web_research, "web_collect": web_collect}
LOOK_S = 1.0
LET_GO = "The helper it was for was stopped."
#: Steps on the person's own screen, each with a yes.
ON_SCREEN = frozenset({"pointer_act", pointer_hands.DO})
SAID_NO = "DENIED: the person said no, so nothing went out. Do not try other words for the same thing. Go on without it, and say what is missing because of it."


# -- taking it back ----------------------------------------------------------------------------------------------


def take_back(crew: CrewApp, room: str, names: Iterable[str] | None = None, *, standing: bool = False, since: str = "") -> None:
    """All that waits for a person in this room. ``names``: only what these helpers asked. ``standing``: only where a helper stood and
    waited. After a restart nobody hears an answer to that, and a question that was asked for later still counts. ``since``: a time. Of
    what runs by itself only what was begun after it, because a person may have let the rest go on."""
    only = None if names is None else {_shown(n) for n in names}

    def whose(name: str) -> bool:
        return only is None or _shown(name) in only

    for part in (_approvals, _laptop, _online, _computers) if standing else (_questions, _approvals, _laptop, _online, _computers, _campaigns):
        try:
            part(crew, room, whose, since)
        except Exception as exc:
            if getattr(exc, "code", 0) != 503:  # a part that this copy does not have was asked nothing either
                log.exception("jobs: what a helper asked could not be taken back everywhere (%s)", part.__name__.strip("_"))


def _shown(name: Any) -> str:
    return team_room.shown_name(str(name or "").removeprefix("helper:"))


def _questions(crew: CrewApp, room: str, whose: Whose, _since: str) -> None:
    kept = questions.store_for(crew.settings.data_dir)
    for q in kept.of(room):
        if q["state"] == "open" and whose(q["who"]):
            kept.answer(q["id"], [], "", "", skip=True)
            kept.told(q["id"], "stopped")


def _approvals(crew: CrewApp, room: str, whose: Whose, _since: str) -> None:
    for card in crew.store.pending_confirms(room):
        if whose(_asker(crew, card)):
            crew.bus.emit(room, "confirm", {"confirm": crew.store.decide_confirm(card["id"], False)})


def _laptop(crew: CrewApp, room: str, whose: Whose, _since: str) -> None:
    """A yes for steps on a laptop counts for two minutes, also when whoever asked is gone."""

    def this(card_id: str) -> bool:
        card = crew.store.get_confirm(card_id)
        return card is not None and card["space_id"] == room and whose(_asker(crew, card))

    laptop.current().take_back(this)


def _asker(crew: CrewApp, card: Mapping[str, Any]) -> str:
    return str((crew.store.get_agent(str(card.get("agent_id") or "")) or {}).get("name") or "")


def _online(_crew: CrewApp, room: str, whose: Whose, since: str) -> None:
    """Research and tables too: in a job whoever began one stands and waits for it."""
    for job in web_store.current().take_back(room, whose, since):
        (web_research if job["kind"] == "research" else web_collect).stop(job["id"], None, LET_GO)


def _computers(_crew: CrewApp, room: str, whose: Whose, _since: str) -> None:
    if computers.ready():
        computers.current().leave(room, whose, LET_GO)


def _campaigns(_crew: CrewApp, room: str, whose: Whose, since: str) -> None:
    """A campaign or a film that is being made. One that only waits for its mail to be sent is finished work, and stays."""
    trails = trail.current()
    for one in trails.find(room=room, only_open=True):
        if not whose(one["who"]) or str(one["made_at"]) < since or (one["state"] == trail.NEEDS_YOU and (one["now"] or {}).get("key") == campaign.SEND):
            continue
        if one["kind"] in {"campaign", "video"}:
            campaign.stop(one["id"])
        elif one["kind"] == "film":
            trails.stop(one["id"])


# -- asking on the job --------------------------------------------------------------------------------------------


async def online(run: Run, row: Mapping[str, Any], name: str, args: dict[str, Any], do: Do) -> str:
    """One call of a tool that reaches the internet. It comes back with what the page or the search says, or with the person's no."""
    while True:
        with web_store.held() as left:
            text = await do(args)
        ask = left.asks[-1] if left.asks else None
        job = left.jobs[-1] if left.jobs else str(args.get("id") or "").strip() if name in LONG else ""
        if job:
            return await _to_the_end(run, row, name, job, ask, do, text)
        if ask is None:
            return text
        if await _may(run, row, ask) is None:
            return SAID_NO


async def _may(run: Run, row: Mapping[str, Any], ask: Mapping[str, Any]) -> dict[str, Any] | None:
    """The question with its yes, or None. One whose helper is let go meanwhile ends as a no, whatever was pressed."""
    assert run.ctx is not None
    store, said = web_store.current(), ""  # the one it is kept in, also when another company is opened meanwhile
    try:
        said = await run.rt._await_confirm(run.ctx, dict(row), WEB_OUT, {"kind": ask["kind"], "text": ask["text"], "holds": web_find.holds(ask["hits"])})
    finally:
        got = store.settle(ask["id"], said == "approved", "person")
    return got if got and got["state"] == "yes" else None


async def _to_the_end(run: Run, row: Mapping[str, Any], name: str, job: str, ask: Mapping[str, Any] | None, do: Do, text: str) -> str:
    """Research and collecting run by themselves for minutes. In a chat somebody asks for the result later. In a job nobody does, so the
    call ends when they do, and what they want to know on the way is asked on the job too."""
    part, store = LONG[name], web_store.current()
    while True:
        try:
            one = store.job(job)
        except web_store.WebError:
            return text  # there is no such job, and the tool has said so
        state = one["state"]
        if one["room"] != run.room:
            return text  # somebody else began it, and is asked about it
        if state == web_store.NEEDS_YOU:
            ask = ask or store.take_over(job)
            if ask is not None:
                got = await _may(run, row, ask)
                await asyncio.to_thread(part.answered, got or {**ask, "state": "no"})
                ask = None
        elif state != web_store.RUNNING:
            return (await do({"id": job})).replace("NOT YET: ", "NOT DONE: ", 1)
        run.sign = time.monotonic()
        await asyncio.sleep(LOOK_S)


async def on_computer(run: Run, row: Mapping[str, Any], _name: str, args: dict[str, Any], do: Do) -> str:
    """One call of a tool for a computer. What a page wants to send is put to the person with every field, and goes with the yes, once."""
    text, book = await do(args), computers.current()
    while (ask := await asyncio.to_thread(book.hold, run.room)) is not None:
        assert run.ctx is not None
        with book.standing(run.room):
            said = await run.rt._await_confirm(run.ctx, dict(row), COMPUTER_OUT, {"ask": ask["id"], "press": ask["button"], "page": ask["page_host"]})
            yes = said == "approved"
            try:
                came = (await asyncio.to_thread(book.answer, ask["id"], yes, Person(ask["owner"] or ALONE, ALONE), held=True))["text"]
            except computers.ComputerError as exc:
                came = str(exc)
        text += f"\n{ask['hold']}: {'The person said yes.' if yes else 'There was no yes, so do not try it another way.'} {came}"
    return text


# -- what came of it ------------------------------------------------------------------------------------------------


def with_a_yes(crew: CrewApp, room: str, names: Iterable[str]) -> list[str]:
    """What these helpers sent from a computer or did on a laptop, each with the yes of a person. From what is written down there and not
    from their words: nothing else of a job goes out, so without this the end of it would say that nothing did."""
    only = {_shown(n) for n in names}
    out = [f"{_shown(s['helper'])} pressed {s['what']}. {s['result']}" for s in (computers.current().sent(room) if computers.ready() else []) if _shown(s["helper"]) in only]
    for m in crew.store.list_messages(room, limit=100_000):
        name, args = team_room._tool(m) if m["role"] == "tool" else ("", {})
        if name not in ON_SCREEN or team_room._FAILED.match(str(m["content"] or "")) or _shown((crew.store.get_agent(m.get("agent_id") or "") or {}).get("name")) not in only:
            continue
        if steps := args.get("plain") or [team_room._step(s) for s in args.get("actions") or [] if isinstance(s, dict)]:
            out.append(f"On the laptop: {'; '.join(str(x) for x in steps)}.")
    return out


__all__ = ["COMPUTER_OUT", "ON_SCREEN", "WEB_OUT", "on_computer", "online", "take_back", "with_a_yes"]
