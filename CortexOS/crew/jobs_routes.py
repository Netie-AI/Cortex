"""HTTP routes for jobs: a goal, its plan, the helpers that do it, the checker, and the person's yes. Customer mode only.

The contract is ``docs/JOBS.md``. Only a person starts, accepts, picks or passes: no helper tool reaches those routes, and while a
helper has its hands on a mouse they do not count a press (``companies.py``).
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from CortexOS.crew import companies, jobs, jobs_plan
from CortexOS.crew.activity_routes import json_object
from CortexOS.crew.events import EventBus
from CortexOS.crew.outputs_routes import _customer_only

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

KEEPALIVE_S = 20
NO_AI = "No AI is connected yet, so nobody can work on this."
LOOKS_ONLY = "You can look at this. Ask an owner if you need to change it."
CANNOT_OPEN = "Jobs cannot be opened. Its file on this computer is damaged or in use. Everything else works."


class _Route(APIRoute):
    """When the file of the jobs cannot be read, whoever asks gets one plain sentence, on every route here."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def careful(request: Request) -> Response:
            try:
                return await handle(request)
            except sqlite3.Error as exc:
                log.exception("jobs: the file cannot be used")
                raise HTTPException(503, CANNOT_OPEN) from exc

        return careful


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except jobs_plan.PlanError as exc:
        raise HTTPException(422, {"message": str(exc), "reasons": exc.reasons}) from exc
    except jobs.JobError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


def build_jobs_router(crew: CrewApp) -> APIRouter:
    from CortexOS.crew.netie_brain import Person
    from CortexOS.crew.netie_routes import person

    engine = jobs.configure(crew)

    async def here() -> None:
        engine.here()

    router = APIRouter(prefix="/crew/jobs", dependencies=[Depends(_customer_only), Depends(here)], route_class=_Route)

    def writer() -> Person:
        me = person()
        if me.role == "viewer":
            raise HTTPException(403, LOOKS_ONLY)
        return me

    def model_ready(job: dict[str, Any]) -> None:
        from CortexOS.crew.config import active_provider

        if active_provider() is None and not str((crew.store.get_space(job["room"] or job["chat"]) or {}).get("model") or "").strip():
            raise HTTPException(503, NO_AI)

    def seen(job_id: str, me: Person) -> dict[str, Any]:
        return engine.board.view(engine.one(job_id, me), me)

    @router.get("")
    def listing(state: str = "", q: str = "", chat: str = "") -> JSONResponse:
        return JSONResponse(engine.board.listing(person(), state=state, q=q, chat=chat))  # plain already, and it can be long

    @router.post("")
    async def make(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        if body.get("start"):
            raise HTTPException(422, "The plan is shown first. Press Start when it is right.")
        model_ready({"room": "", "chat": str(body.get("room") or "")})
        with _plain_errors():
            job = await asyncio.to_thread(engine.make, me, goal=body.get("goal"), mode=body.get("mode"), files=body.get("files"), chat=body.get("room"), about=body.get("about"))
            return seen(job["id"], me)

    @router.get("/next")
    def following() -> dict[str, Any] | None:
        return engine.board.next(person())

    @router.get("/events")
    async def events() -> StreamingResponse:
        me, company = person(), companies.current()

        async def stream() -> AsyncIterator[str]:
            sub = crew.bus.subscribe(jobs.CHANNEL)
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        async with asyncio.timeout(KEEPALIVE_S):
                            _event, data = await sub.queue.get()
                    except TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if sub.take_loss():
                        yield EventBus.sse("resync", {})
                    if data["to"] in {"", me.id} and data["company"] in {"", company}:
                        yield EventBus.sse("job", {"id": data["id"], "state": data["state"]})
            finally:
                crew.bus.unsubscribe(jobs.CHANNEL, sub)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.get("/{job_id}")
    def one(job_id: str) -> dict[str, Any]:
        with _plain_errors():
            return seen(job_id, person())

    @router.put("/{job_id}/steps")
    async def steps(job_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.edit(engine.one(job_id, me), me, body.get("seal"), body.get("steps"))
            return seen(job_id, me)

    @router.post("/{job_id}/change")
    async def change(job_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            engine.change(job, me, body.get("text"))
            return seen(job_id, me)

    @router.post("/{job_id}/start")
    async def start(job_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            engine.start(job, me, body.get("seal"))
            return seen(job_id, me)

    @router.post("/{job_id}/stop")
    async def stop(job_id: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.stop(engine.one(job_id, me), me)
            return seen(job_id, me)

    @router.post("/{job_id}/notes")
    async def notes(job_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            engine.notes(job, me, body.get("notes"))
            return seen(job_id, me)

    @router.post("/{job_id}/accept")
    async def accept(job_id: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.accept(engine.one(job_id, me), me)
            return seen(job_id, me)

    @router.post("/{job_id}/again")
    async def all_again(job_id: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            engine.all_again(job, me)
            return seen(job_id, me)

    @router.post("/{job_id}/steps/{key}/stop")
    async def stop_step(job_id: str, key: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.stop_step(engine.one(job_id, me), me, key)
            return seen(job_id, me)

    @router.post("/{job_id}/steps/{key}/again")
    async def again(job_id: str, key: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            engine.again(job, me, key)
            return seen(job_id, me)

    @router.post("/{job_id}/steps/{key}/pass")
    async def passed(job_id: str, key: str) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.passed(engine.one(job_id, me), me, key)
            return seen(job_id, me)

    @router.post("/{job_id}/steps/{key}/tell")
    async def tell(job_id: str, key: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            job = engine.one(job_id, me)
            model_ready(job)
            await engine.tell(job, me, key, body.get("text"))
            return seen(job_id, me)

    @router.post("/{job_id}/steps/{key}/pick")
    async def pick(job_id: str, key: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        me = writer()
        with _plain_errors():
            engine.pick(engine.one(job_id, me), me, key, body.get("n"))
            return seen(job_id, me)

    return router
