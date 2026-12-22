"""HTTP routes for trails, videos and campaigns. Customer mode only.

The two routes that say yes for a person (``/answer``) and that say a mail is out (``/sent``) are here
and in no helper tool. Nothing here sends.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from CortexOS.crew import campaign, outputs, trail
from CortexOS.crew.events import EventBus
from CortexOS.crew.outputs_figures import OutputError
from CortexOS.crew.outputs_routes import _customer_only, _plain_errors

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

#: The channel of the page of all jobs. A chat's own channel is its id.
CHANNEL = "trail:all"
KEEPALIVE_S = 20
Shape = Literal["16:9", "9:16", "1:1"]


class CampaignIn(BaseModel):
    offer: str = Field(default="", max_length=200)
    account_id: str = Field(default="", max_length=40)
    shape: Shape = "16:9"
    sound_id: str = Field(default="", max_length=32)
    title: str = Field(default="", max_length=120)
    room: str = Field(default="", max_length=128)


class VideoIn(BaseModel):
    file_id: str = Field(default="", max_length=32)
    shape: Shape = "16:9"
    sound_id: str = Field(default="", max_length=32)
    room: str = Field(default="", max_length=128)


class AnswerIn(BaseModel):
    claim: str = Field(default="", max_length=40)
    words: str = Field(default="", max_length=300)


class StepIn(BaseModel):
    step: str = Field(max_length=20)


def team_trail(crew: CrewApp, space_id: str) -> dict[str, Any] | None:
    """A job done by several helpers, in the same shape. The team room reads it from what each of them did."""
    from CortexOS.crew.team_room import Room

    row = crew.store.get_space(space_id)
    if row is None or row["archived"]:
        return None
    room = Room(crew, row).view()
    job = room["job"]
    if not job or not room["helpers"]:
        return None
    state = {"paused": trail.NEEDS_YOU, "none": trail.WAITING}.get(job["state"], job["state"])
    steps = []
    for p in room["helpers"]:
        times = p["work"]
        steps.append({
            "key": p["id"], "title": p["name"], "engine": "", "engine_name": "", "who": p["name"], "note": p["now"], "tries": 1, "progress": None, "reached_at": None,
            "state": {"paused": trail.NEEDS_YOU}.get(p["state"], p["state"]) if p["state"] != "waiting" else trail.WORKING,
            "started_at": times[0]["from"] if times else None, "ended_at": times[-1]["to"] if times else None, "seconds": None,
            "came": [{"kind": "file", "file": _made(f)} for f in p["files"]],
        })  # fmt: skip
    has = next((s for s in steps if s["state"] == trail.NEEDS_YOU), None) or next((s for s in steps if s["state"] in trail.RUNNING), None)
    return {
        "id": job["id"], "kind": "team", "title": job["title"][:120], "who": room["name"], "room": space_id, "state": state,
        "now": {"key": has["key"], "who": has["who"], "title": has["note"]} if has else {"key": "", "who": room["name"], "title": "Leading the job"} if job["live"] else None,
        "made_at": job["started_at"], "changed_at": job["ended_at"] or room["read_at"], "steps": steps, "moves": [], "read_at": room["read_at"],
        "can_stop": False, "again": [], "ask": None, "draft": None, "team": f"#/team/{space_id}",
    }  # fmt: skip


def _made(found: dict[str, str]) -> dict[str, Any]:
    """A file of a helper: one of the company's files, or a page in the helper's own folder."""
    hit = re.fullmatch(r"/crew/outputs/files/([0-9a-f]{32})", found.get("url") or "")
    if hit:
        try:
            if outputs.live.seen_by(hit[1], ""):  # a private draft is named nowhere else
                return dict(outputs.live.file(hit[1]))
        except OutputError:
            pass
    return {"id": "", "name": found["name"], "kind": found["name"].rsplit(".", 1)[-1].lower(), "size": None, "url": found.get("url") or "", "picture": ""}


def _may_know(crew: CrewApp, room: str) -> bool:
    from CortexOS.crew.netie_routes import may_know

    return may_know(crew.store, room)


def _seen(crew: CrewApp, view: dict[str, Any]) -> dict[str, Any]:
    """A job is the company's. The private thread it was asked for in is not, so that is not named to others."""
    out = campaign.shown(view)
    return out if _may_know(crew, str(out.get("room") or "")) else {**out, "room": ""}


def build_trail_router(crew: CrewApp) -> APIRouter:
    """Include it after the outputs router: the trails lie beside the company's files."""
    loops: list[asyncio.AbstractEventLoop] = []

    async def here() -> None:
        loops[:] = [asyncio.get_running_loop()]

    router = APIRouter(prefix="/crew/trail", dependencies=[Depends(_customer_only), Depends(here)])

    def tell(event: dict[str, Any]) -> None:
        """From any thread. The event says only that something changed, and the page reads it again."""
        if not loops or loops[-1].is_closed():
            return
        for channel in filter(None, (CHANNEL, event["room"])):
            loops[-1].call_soon_threadsafe(crew.bus.emit, channel, "trail", {"id": event["id"], "state": event["state"]})

    trail._heard[:] = [h for h in trail._heard if getattr(h, "__name__", "") != "tell"]  # one app, one listener
    trail.on_change(tell)

    def one(trail_id: str) -> dict[str, Any]:
        found = trail.current().get(trail_id)
        if found is None:
            raise HTTPException(404, "There is no job with that id.")
        return _seen(crew, found)

    def room_for(asked: str) -> str:
        """Somebody else's private thread is no place for a job of mine."""
        if not _may_know(crew, asked):
            raise HTTPException(404, "There is no chat with that id.")
        return asked

    @router.get("")
    @router.get("/", include_in_schema=False)
    def listed(open: bool = False, room: str = "", kind: str = "", limit: int = 50) -> dict[str, Any]:  # noqa: A002 - the name in the address
        return {"items": [_seen(crew, v) for v in trail.current().find(only_open=open, room=room, kind=kind, limit=limit)]}

    @router.get("/events")
    async def events() -> StreamingResponse:
        async def stream() -> AsyncIterator[str]:
            sub = crew.bus.subscribe(CHANNEL)
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        event, data = await asyncio.wait_for(sub.queue.get(), timeout=KEEPALIVE_S)
                    except TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if sub.take_loss():
                        yield EventBus.sse("resync", {})
                    yield EventBus.sse(event, data)
            finally:
                crew.bus.unsubscribe(CHANNEL, sub)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.get("/room/{space_id}")
    def room(space_id: str) -> dict[str, Any]:
        """What the strip at the top of a chat shows: the job that is open there, else the last one."""
        mine = trail.current().find(room=space_id, limit=12)
        open_ones = [v for v in mine if v["state"] in trail.OPEN]
        team = team_trail(crew, space_id)
        if team and team["state"] in trail.OPEN and not open_ones:
            return {"trail": team, "more": 0}
        best = next(iter(open_ones or mine), None)
        if best is None:
            return {"trail": team, "more": 0}
        return {"trail": campaign.shown(best), "more": max(0, len(open_ones) - 1)}

    # Plain functions from here: FastAPI runs them in threads.
    @router.post("/campaign")
    def start_campaign(body: CampaignIn) -> dict[str, Any]:
        space = os.environ.get("CREW_DMS_SPACE", "").strip()
        if not space:
            raise HTTPException(409, "No company data is loaded yet. Open Set up first.")
        with _plain_errors():
            made = campaign.start(space, offer=body.offer, account_id=body.account_id, shape=body.shape, sound_id=body.sound_id, title=body.title, room=room_for(body.room))
        return one(made)

    @router.post("/video")
    def start_video(body: VideoIn) -> dict[str, Any]:
        with _plain_errors():
            return one(campaign.start_video(body.file_id, body.shape, sound_id=body.sound_id, room=room_for(body.room)))

    @router.get("/{trail_id}")
    def read(trail_id: str) -> dict[str, Any]:
        return one(trail_id)

    @router.post("/{trail_id}/answer")
    def answer(trail_id: str, body: AnswerIn) -> dict[str, Any]:
        """The person's yes to the message."""
        with _plain_errors():
            campaign.answer(trail_id, claim_id=body.claim, words=body.words)
        return one(trail_id)

    @router.post("/{trail_id}/again")
    def again(trail_id: str, body: StepIn) -> dict[str, Any]:
        with _plain_errors():
            campaign.again(trail_id, body.step)
        return one(trail_id)

    @router.post("/{trail_id}/stop")
    def stop(trail_id: str) -> dict[str, Any]:
        with _plain_errors():
            campaign.stop(trail_id)
        return one(trail_id)

    @router.post("/{trail_id}/sent")
    def sent(trail_id: str) -> dict[str, Any]:
        """The person sent the draft from another mail program and says so."""
        with _plain_errors():
            campaign.sent(trail_id, "You said that you sent it. Netie has not seen it go out.")
        return one(trail_id)

    return router
