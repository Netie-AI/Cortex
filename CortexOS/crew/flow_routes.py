"""HTTP routes for work as a picture and for the map of what the company has. Prefix ``/crew/flows``, customer mode only."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import ask_model, flow_make, flow_things
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.flow_words import NotDrawn
from CortexOS.crew.netie_brain import BrainError, Person
from CortexOS.crew.netie_routes import person
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

MODEL_WAIT_S = 90


@contextmanager
def _plain() -> Iterator[None]:
    """Every refusal as one sentence. ``offer``: sentences that would work."""
    try:
        yield
    except NotDrawn as exc:
        raise HTTPException(422, {"message": str(exc), "offer": exc.offer}) from exc
    except BrainError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except OutputError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _writer() -> Person:
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can look here but not change anything. Ask an owner if you need to.")
    return who


def build_flow_router(crew: CrewApp) -> APIRouter:
    """The flows, and the map they can rest on: both ask the same model, so they are built together."""
    from CortexOS.crew.constructor_routes import build_constructor_router

    loop = ask_model.Loop()
    router = APIRouter(prefix="/crew/flows", dependencies=[Depends(customer_gate), Depends(loop)])
    flow_make.configure(crew.settings.data_dir).ask = lambda: ask_model.model_of(crew, loop, MODEL_WAIT_S)
    now = flow_make.current

    def words(body: dict[str, Any], key: str) -> str:
        value = body.get(key)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(422, "Write a sentence first.")
        return value

    @router.get("")
    def listing(q: str = "", offset: int = 0, limit: int = 60) -> dict[str, Any]:
        with _plain():
            me = person()
            flows = now()
            flows.tick_waits()  # here and not in the list itself: a helper that only looks sets nothing off
            return {**flows.listing(me, q=q[:200], offset=offset, limit=limit), "needs_you": flows.needs_you(me), "can_change": me.role != "viewer", "model": flows.ask() is not None}

    @router.get("/waiting")
    def waiting() -> dict[str, Any]:
        """Only the runs that wait for an answer, for Home. The list itself reads the business data, which can take seconds."""
        with _plain():
            me, flows = person(), now()
            flows.tick_waits()
            return {"needs_you": flows.needs_you(me), "can_change": me.role != "viewer"}

    @router.get("/ready")
    def ready() -> dict[str, Any]:
        with _plain():
            return {"items": now().ready(person())}

    @router.get("/things")
    def things() -> dict[str, Any]:
        with _plain():
            return flow_things.Map(now(), person()).draw()

    @router.get("/things/{thing}")
    def thing(thing: str) -> dict[str, Any]:
        with _plain():
            return flow_things.Map(now(), person()).one(thing[:80])

    @router.get("/in/{room}")
    def in_chat(room: str) -> dict[str, Any]:
        """What was drawn in one chat, the newest last."""
        with _plain():
            return {"items": now().of_room(room[:80], person())}

    @router.post("", status_code=201)
    def draw(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain():
            me = _writer()
            return now().draw(words(body, "say"), me, name=str(body.get("name") or ""))

    @router.get("/runs/{run_id}")
    def run(run_id: str, since: int = -1) -> dict[str, Any]:
        with _plain():
            return now().run(run_id, person(), since)

    @router.post("/runs/{run_id}/{what}")
    def of_run(run_id: str, what: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain():
            me, flows = _writer(), now()
            if what == "answer":
                return flows.answer(run_id, body.get("yes"), body.get("rows"), me, body.get("seen"))
            if what == "go-on":
                return flows.go_on(run_id, me)
            if what == "stop":
                return flows.stop(run_id, me)
            raise HTTPException(404, "There is nothing to do with that name.")

    @router.get("/{flow_id}")
    def one(flow_id: str) -> dict[str, Any]:
        with _plain():
            me = person()
            return {**now().one(flow_id, me), "can_change": me.role != "viewer", "model": now().ask() is not None}

    @router.get("/{flow_id}/steps/{step}")
    def fitting(flow_id: str, step: str) -> dict[str, Any]:
        with _plain():
            return now().fitting(flow_id, step, person())

    @router.post("/{flow_id}/{what}")
    def change(flow_id: str, what: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain():
            me, flows, tick = _writer(), now(), body.get("tick")
            if what == "say":
                return flows.say(flow_id, tick, words(body, "say"), me)
            if what == "press":
                return flows.change_card(flow_id, tick, body, me)
            if what == "clock":
                return flows.plan(flow_id, tick, body, me)
            if what == "version":
                return flows.go_to(flow_id, tick, body.get("to"), me)
            if what == "keep":
                return flows.keep(flow_id, tick, me)
            if what == "switch":
                if not isinstance(body.get("on"), bool):
                    raise HTTPException(422, "Send on: true or false.")
                return flows.switch(flow_id, body["on"], me)
            if what in {"away", "back"}:
                flows.away(flow_id, me, back=what == "back")
                return {"ok": True}
            if what in {"run", "try"}:
                return flows.start(flow_id, me, trying=what == "try")
            raise HTTPException(404, "There is nothing to do with that name.")

    whole = APIRouter()
    whole.include_router(router)
    whole.include_router(build_constructor_router(loop))
    return whole
