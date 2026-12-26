"""HTTP routes for meetings (``/crew/meetings``).

The browser talks to Crew only. Crew talks to the Meetings server, with a token the browser never sees."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import ask_model, meetings, signin
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.meetings import MeetingError
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except MeetingError as exc:
        raise HTTPException(exc.code, {"message": str(exc), **exc.more} if exc.more else str(exc)) from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "The disk is busy or full, so nothing was changed. Try again in a moment.") from exc


def _me() -> Person:
    from CortexOS.crew.netie_routes import person

    return person()


def _writer() -> Person:
    who = _me()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


async def _body(request: Request, most: int) -> bytes:
    raw = bytearray()
    async for piece in request.stream():
        raw += piece
        if len(raw) > most:
            raise HTTPException(413, "That is too much at once.")
    return bytes(raw)


def build_meetings_router(crew: CrewApp) -> APIRouter:
    meetings.configure(crew.settings.data_dir)
    meetings.register()
    loop = ask_model.Loop()
    router = APIRouter(prefix="/crew/meetings", dependencies=[Depends(customer_gate), Depends(loop)])
    now = meetings.current

    def model() -> ask_model.Model | None:
        return ask_model.model_of(crew, loop, 300)

    def one(mid: str, who: Person) -> dict[str, Any]:
        """One meeting as the page shows it. A finished transcript gets its minutes started here."""
        store = now()
        m = store.sync(store.get(mid, who.id))
        if m["state"] == "ready" and m["owner"] == who.id and m["turns"] and m["minutes_state"] in ("", "none", "writing"):
            m = store.write_minutes(mid, model())  # also one that a restart broke off
        tasks = store.tasks_of(mid)
        if m["minutes"]:
            todos = [{**t, "made": tasks[t["key"]]["id"] if t["key"] in tasks else ""} for t in m["minutes"]["todos"]]
            m = {**m, "minutes": {**m["minutes"], "todos": todos}}
        shown = {k: v for k, v in m.items() if k not in ("remote", "heard_at", "owner")}
        return {**shown, "mine": m["owner"] == who.id, "title": meetings.title_of(m)}

    @router.get("")
    def whole(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            store = now()
            rows = [store.sync(m) for m in store.list(who.id)]
            keep = ("id", "made_at", "day", "state", "shared", "owner_name", "duration", "error", "has_audio")
            return {"meetings": [{**{k: m[k] for k in keep}, "title": meetings.title_of(m), "mine": m["owner"] == who.id} for m in rows],
                    "server": meetings.server_state(), "model": model() is not None, "me": who.id, "can_change": who.role != "viewer"}  # fmt: skip

    @router.post("", status_code=201)
    def create(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            m = now().create(body, who.id, who.name if signin.enabled() else "You")
            return one(m["id"], who)

    @router.get("/{mid}")
    def get(mid: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return one(mid, who)

    @router.patch("/{mid}")
    def change(mid: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().update(mid, who.id, body)
            return one(mid, who)

    @router.delete("/{mid}", status_code=204)
    def delete(mid: str, who: Person = Depends(_writer)) -> None:
        with _plain():
            now().delete(mid, who.id)

    @router.post("/{mid}/chunk")
    async def chunk(mid: str, request: Request, seg: int = 0, n: int = -1, ext: str = "webm", who: Person = Depends(_writer)) -> Any:
        data = await _body(request, meetings.MAX_CHUNK)
        try:
            with _plain():
                return await run_in_threadpool(now().chunk, mid, who.id, seg, n, ext, data)
        except HTTPException as exc:
            if exc.status_code == 409:  # the device reads the number from here
                return JSONResponse(exc.detail, 409)
            raise

    @router.post("/{mid}/done")
    def done(mid: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().done(mid, who.id, body.get("parts"))
            return one(mid, who)

    @router.put("/{mid}/audio")
    async def upload(mid: str, request: Request, name: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().get(mid, who.id, change=True)  # before a long file is read
        with tempfile.TemporaryDirectory() as folder:
            file, size = Path(folder) / "upload", 0
            with file.open("wb") as out:
                async for piece in request.stream():
                    size += len(piece)
                    if size > meetings.MAX_UPLOAD:
                        raise HTTPException(413, "That recording is over 300 MB.")
                    out.write(piece)
            with _plain():
                await run_in_threadpool(now().upload, mid, who.id, name, file)
        return await run_in_threadpool(one, mid, who)

    @router.get("/{mid}/audio")
    def audio(mid: str, who: Person = Depends(_me)) -> FileResponse:
        with _plain():
            file, kind = now().audio_file(mid, who.id)
        return FileResponse(file, media_type=kind)

    @router.post("/{mid}/minutes")
    def minutes(mid: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().get(mid, who.id, change=True)
            now().write_minutes(mid, model(), again=True)
            return one(mid, who)

    @router.post("/{mid}/redo")
    def redo(mid: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().redo(mid, who.id)
            return one(mid, who)

    @router.post("/{mid}/tasks")
    def tasks(mid: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            keys = body.get("keys")
            if keys is not None and not isinstance(keys, list):
                raise MeetingError("Send 'keys' as a list, or leave it out for all.")
            got = now().make_tasks(mid, who.id, who.name if signin.enabled() else "You", keys)
            return {**one(mid, who), **got}

    @router.post("/{mid}/doc")
    def doc(mid: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return {"doc_id": now().make_doc(mid, who.id, who.name)}

    return router
