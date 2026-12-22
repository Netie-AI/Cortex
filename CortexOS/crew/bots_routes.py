"""HTTP routes for bots: profiles, workspace files, routines, status."""

from __future__ import annotations

import asyncio
import os
import socket
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from CortexOS.crew import bots, pointer_bridge, sheets, table_calc
from CortexOS.crew.config import active_provider
from CortexOS.crew.workspace import MAX_BYTES, SpaceWorkspace, WorkspaceError, workspace_for

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

MAX_UPLOAD = 10 * 1024 * 1024
MAX_FILES = 1000
PREVIEW_ROWS = 200
PREVIEW_CELL = 2000
TOO_BIG = (
    f"This file is too big. The limit is {MAX_UPLOAD // (1024 * 1024)} MB. Helpers can read text "
    f"files up to {MAX_BYTES // 1024} KB; larger CSV files can still be calculated."
)


class BotIn(BaseModel):
    name: str | None = None
    job: str | None = None
    template: str | None = None


class BotPatch(BaseModel):
    name: str | None = None
    job: str | None = None


class RoutineIn(BaseModel):
    name: str | None = None
    instruction: str | None = None
    at: str | None = None
    days: list[str] | None = None
    tz: str | None = None


class RoutinePatch(BaseModel):
    enabled: bool


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except bots.BotError as exc:
        raise HTTPException(422, str(exc)) from exc


def _inside(ws: SpaceWorkspace, rel: str) -> Path:
    """The jail in workspace.py, plus the shapes it would quietly rewrite."""
    raw = (rel or "").strip().replace("\\", "/")
    if not raw or raw.strip("./") == "" or raw.endswith("/"):
        raise HTTPException(400, "Please give a file name.")
    if raw.startswith("/") or ":" in raw or any(ord(c) < 32 for c in raw):
        raise HTTPException(400, "That file name is not allowed.")
    try:
        path = ws.resolve(raw)
    except (WorkspaceError, ValueError, OSError) as exc:
        raise HTTPException(400, "That file is outside this bot's files.") from exc
    if path == ws.root:
        raise HTTPException(400, "Please give a file name.")
    return path


def _existing(ws: SpaceWorkspace, rel: str) -> Path:
    path = _inside(ws, rel)
    try:
        found = path.is_file()
    except OSError:
        found = False
    if not found:
        raise HTTPException(404, "There is no file with that name.")
    return path


def _list_files(ws: SpaceWorkspace) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in ws.root.rglob("*"):
        try:
            rel = path.relative_to(ws.root).as_posix()
            ws.resolve(rel)
            if not path.is_file():
                continue
            stat = path.stat()
        except (WorkspaceError, OSError):
            continue  # a link out of the workspace, or a file that just went away
        when = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
        out.append({"path": rel, "size": stat.st_size, "modified": when})
    out.sort(key=lambda r: (r["modified"], r["path"]), reverse=True)
    return out[:MAX_FILES]


def _save(ws: SpaceWorkspace, path: Path, data: bytes) -> dict[str, Any]:
    if path.is_dir():
        raise HTTPException(400, "There is already a folder with that name.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside the workspace, then moved: a helper never reads half a file.
        handle, tmp = tempfile.mkstemp(dir=ws.root.parent, prefix="upload-")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(tmp, path)
        except OSError:
            os.unlink(tmp)
            raise
    except OSError as exc:
        raise HTTPException(400, "That file could not be saved under this name.") from exc
    return {"path": path.relative_to(ws.root).as_posix(), "size": len(data)}


def _save_readable(ws: SpaceWorkspace, path: Path, data: bytes) -> dict[str, Any]:
    """Save, and give an Excel workbook CSV copies that a helper can read."""
    saved = _save(ws, path, data)
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return saved
    try:
        copies = sheets.to_csv(path)
    except sheets.SheetError as exc:
        return {**saved, "made": [], "note": str(exc)}
    made = [_save(ws, path.with_name(n), t.encode("utf-8"))["path"] for n, t in copies.items()]
    return {**saved, "made": made, "note": ""}


def _preview(ws: SpaceWorkspace, path: Path) -> dict[str, Any]:
    rel = path.relative_to(ws.root).as_posix()
    suffix = path.suffix.lower()
    if suffix in table_calc.TABLE_SUFFIXES:
        with path.open("rb") as src:
            data = src.read(MAX_UPLOAD + 1)
        try:
            columns, rows = table_calc.read_csv(table_calc.decode(data), suffix)
        except table_calc.TableCalcError:
            return {"path": rel, "kind": "other", "truncated": False}
        shown = [[cell[:PREVIEW_CELL] for cell in row] for row in rows[:PREVIEW_ROWS]]
        cut = len(rows) > PREVIEW_ROWS or len(data) > MAX_UPLOAD or shown != rows[:PREVIEW_ROWS]
        return {"path": rel, "kind": "table", "columns": columns, "rows": shown, "truncated": cut}
    with path.open("rb") as src:
        data = src.read(MAX_BYTES + 1)
    cut = len(data) > MAX_BYTES
    try:
        # A cut can land inside a character; only then is a broken last one fine.
        text = data[:MAX_BYTES].decode("utf-8-sig", errors="ignore" if cut else "strict")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        return {"path": rel, "kind": "other", "truncated": False}
    return {"path": rel, "kind": "text", "text": text, "truncated": cut}


def _model_status() -> dict[str, Any]:
    provider = active_provider()
    if provider is None:
        return {
            "model": None,
            "model_ok": False,
            "model_detail": "No AI model is connected yet, so bots cannot answer.",
        }
    # A model id is a name, never an address. Show the label if someone set a URL.
    odd = "://" in provider.model or "@" in provider.model
    name = provider.label if odd else provider.model
    return {"model": name, "model_ok": True, "model_detail": f"Bots are set to use {name}."}


def _pointer_status(crew: CrewApp) -> dict[str, Any]:
    def no(detail: str) -> dict[str, Any]:
        return {"available": False, "detail": detail}

    client = crew.mcp.clients.get("pointer")
    if not crew.mcp.master_on:
        return no("Computer control is switched off on this server.")
    if client is None or not client.spec.armed:
        return no("Pointer is not switched on for bots yet.")
    try:
        parts = urlsplit(pointer_bridge.pointer_url())
        with socket.create_connection((parts.hostname or "", parts.port or 80), timeout=0.5):
            pass
    except (OSError, ValueError, pointer_bridge.BridgeError):
        return no("Pointer is not running on this computer.")
    return {"available": True, "detail": "Pointer is ready. It asks you before it clicks or types."}


def build_bots_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew")
    data = bots.BotStore(crew.store)

    def space(bot_id: str) -> dict[str, Any]:
        row = crew.store.get_space(bot_id)
        if row is None or row["archived"]:
            raise HTTPException(404, "There is no bot with that id.")
        return row

    def files(bot_id: str) -> SpaceWorkspace:
        return workspace_for(crew.settings.data_dir, space(bot_id)["id"])

    def listing() -> list[dict[str, Any]]:
        return [{**r, "busy": crew.routines._busy(r["id"])} for r in data.bots()]

    def one(bot_id: str) -> dict[str, Any]:
        return next(r for r in listing() if r["id"] == bot_id)

    def routine(bot_id: str, routine_id: str) -> dict[str, Any]:
        space(bot_id)
        row = data.routine(bot_id, routine_id)
        if row is None:
            raise HTTPException(404, "There is no routine with that id.")
        return row

    @router.get("/bots/templates")
    async def templates() -> list[dict[str, Any]]:
        return list(bots.TEMPLATES)

    @router.get("/bots/status")
    async def status() -> dict[str, Any]:
        model, pointer = await asyncio.gather(
            asyncio.to_thread(_model_status), asyncio.to_thread(_pointer_status, crew)
        )
        return {**model, "pointer": pointer, "routines_on": crew.routines.running}

    @router.get("/bots")
    async def list_bots() -> list[dict[str, Any]]:
        return listing()

    @router.post("/bots")
    async def create_bot(body: BotIn) -> dict[str, Any]:
        with _plain_errors():
            name = bots._clean(body.name, "a name for the bot", bots.NAME_CHARS)
            job = bots._clean(body.job, "the job", bots.JOB_CHARS, required=False)
            if body.template:
                match = next((t for t in bots.TEMPLATES if t["id"] == body.template), None)
                if match is None:
                    raise bots.BotError("There is no template with that name.")
                job = job or match["job"]
        row = crew.store.create_space(name)
        crew.runtime.ensure_manager(row["id"])
        data.set_job(row["id"], job)
        return one(row["id"])

    @router.patch("/bots/{bot_id}")
    async def patch_bot(bot_id: str, body: BotPatch) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            name = job = None
            if body.name is not None:
                name = bots._clean(body.name, "a name for the bot", bots.NAME_CHARS)
            if body.job is not None:
                job = bots._clean(body.job, "the job", bots.JOB_CHARS, required=False)
        if name is not None:
            crew.store.update_space(bot_id, title=name)
        if job is not None:
            data.set_job(bot_id, job)
        return one(bot_id)

    @router.delete("/bots/{bot_id}")
    async def delete_bot(bot_id: str) -> dict[str, Any]:
        space(bot_id)
        crew.store.archive_space(bot_id)
        run_id = crew.runtime._space_run.get(bot_id)
        if run_id:
            crew.runtime.cancel_run(run_id)
        return {"ok": True}

    @router.get("/bots/{bot_id}/files")
    async def list_files(bot_id: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(_list_files, files(bot_id))

    @router.get("/bots/{bot_id}/file")
    async def download(bot_id: str, path: str = "") -> FileResponse:
        found = _existing(files(bot_id), path)
        return FileResponse(
            found,
            media_type="application/octet-stream",
            filename=found.name,
            content_disposition_type="attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @router.get("/bots/{bot_id}/preview")
    async def preview(bot_id: str, path: str = "") -> dict[str, Any]:
        ws = files(bot_id)
        return await asyncio.to_thread(_preview, ws, _existing(ws, path))

    @router.post("/bots/{bot_id}/files")
    async def upload(bot_id: str, request: Request, name: str = "") -> dict[str, Any]:
        ws = files(bot_id)
        target = _inside(ws, name)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_UPLOAD:
                raise HTTPException(413, TOO_BIG)
        return await asyncio.to_thread(_save_readable, ws, target, bytes(body))

    @router.get("/bots/{bot_id}/routines")
    async def list_routines(bot_id: str) -> list[dict[str, Any]]:
        space(bot_id)
        return [crew.routines.public(r) for r in data.routines(bot_id)]

    @router.post("/bots/{bot_id}/routines")
    async def add_routine(bot_id: str, body: RoutineIn) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            return crew.routines.public(data.add_routine(bot_id, **body.model_dump()))

    @router.patch("/bots/{bot_id}/routines/{routine_id}")
    async def patch_routine(bot_id: str, routine_id: str, body: RoutinePatch) -> dict[str, Any]:
        data.enable_routine(routine(bot_id, routine_id), body.enabled)
        return crew.routines.public(routine(bot_id, routine_id))

    @router.delete("/bots/{bot_id}/routines/{routine_id}")
    async def delete_routine(bot_id: str, routine_id: str) -> dict[str, Any]:
        data.delete_routine(routine(bot_id, routine_id)["id"])
        return {"ok": True}

    @router.post("/bots/{bot_id}/routines/{routine_id}/run")
    async def run_routine(bot_id: str, routine_id: str) -> dict[str, Any]:
        await crew.routines.run_now(routine(bot_id, routine_id))
        return crew.routines.public(routine(bot_id, routine_id))

    return router
