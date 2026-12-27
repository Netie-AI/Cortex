"""HTTP routes for bots: profiles, workspace files, routines, status."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import socket
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from CortexOS.crew import (
    approvals,
    bots,
    care_faults,
    chat_next,
    docs_find,
    file_peek,
    helper_chat,
    helper_kinds,
    jobs,
    laptop,
    netie_routes,
    outputs,
    pointer_bridge,
    questions,
    secret_mask,
    sheets,
    table_calc,
)
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.config import active_provider
from CortexOS.crew.workspace import MAX_BYTES, SpaceWorkspace, WorkspaceError, workspace_for

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

MAX_UPLOAD = 10 * 1024 * 1024
MAX_FILES = 1000
_COPIES_LOCK = threading.Lock()
PREVIEW_ROWS = 200
PREVIEW_CELL = 2000
TOO_BIG = (
    f"This file is too big. The limit is {MAX_UPLOAD // (1024 * 1024)} MB. Helpers can read text "
    f"files up to {MAX_BYTES // 1024} KB; larger CSV files can still be calculated."
)


class RoutineIn(BaseModel):
    name: str | None = None
    instruction: str | None = None
    at: str | None = None
    days: list[str] | None = None
    tz: str | None = None


class FirstRoutine(RoutineIn):
    enabled: bool = False


class BotIn(BaseModel):
    name: str | None = None
    job: str | None = None
    template: str | None = None
    kind: str | None = None
    uses: list[str] | None = None
    routines: list[FirstRoutine] = []


class NeedIn(BaseModel):
    need: str = ""


class UsesIn(BaseModel):
    uses: list[str]


class GoodIn(BaseModel):
    message_id: str
    on: bool = True


class TextIn(BaseModel):
    text: str = ""


class OrderIn(BaseModel):
    ids: list[str]


class MarkIn(BaseModel):
    pinned: bool | None = None
    hidden: bool | None = None


class SeenIn(BaseModel):
    seq: int = 0


class AsksIn(BaseModel):
    kind: str
    first: bool


class BotPatch(BaseModel):
    name: str | None = None
    job: str | None = None


class RoutinePatch(BaseModel):
    enabled: bool


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except (bots.BotError, approvals.RuleError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except chat_next.NextError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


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
        if care_faults.disk_full(exc):
            raise
        raise HTTPException(400, "That file could not be saved under this name.") from exc
    return {"path": path.relative_to(ws.root).as_posix(), "size": len(data)}


def _read_copies(record: Path) -> dict[str, dict[str, str]]:
    """``{copy: {"book": workbook, "sha": what we wrote}}``. Unreadable means we own nothing."""
    try:
        kept = json.loads(record.read_text(encoding="utf-8"))
        return {str(k): {"book": str(v["book"]), "sha": str(v["sha"])} for k, v in kept.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _free_name(path: Path) -> Path:
    out, k = path, 2
    while os.path.lexists(out):
        out, k = path.with_name(f"{path.stem} {k}{path.suffix}"), k + 1
    return out


def _save_readable(ws: SpaceWorkspace, path: Path, data: bytes) -> dict[str, Any]:
    """Save, and give an Excel workbook CSV copies that a helper can read.

    Which files are copies is written down beside the workspace. A new copy of the workbook
    takes its old sheet copies away first, whether or not it can be read. A file that a
    person or a helper made or changed is not a copy: it is never removed or written over.
    """
    with _COPIES_LOCK:
        saved = _save(ws, path, data)
        record = ws.root.parent / "sheet_copies.json"
        copies = _read_copies(record)
        before = dict(copies)
        copies.pop(saved["path"], None)  # uploaded under a copy's name: now the person's own
        out = saved
        try:
            if path.suffix.lower() in {".xlsx", ".xlsm"}:
                out = {**saved, **_make_copies(ws, path, saved["path"], copies)}
        finally:
            if copies != before:
                handle, tmp = tempfile.mkstemp(dir=record.parent, prefix="copies-")
                with os.fdopen(handle, "w", encoding="utf-8") as put:
                    json.dump(copies, put)
                os.replace(tmp, record)
        return out


def _added(ws: SpaceWorkspace, path: Path, data: bytes) -> dict[str, Any]:
    """A file a person gives a helper. It stays as it is; when it holds a password the person is told."""
    out = _save_readable(ws, path, data)
    if bots.customer_mode():
        secret_mask.in_file(docs_find.words_in(path.name, data)[0])
    return out


def _make_copies(
    ws: SpaceWorkspace, path: Path, book: str, copies: dict[str, dict[str, str]]
) -> dict[str, Any]:
    old = [rel for rel, c in copies.items() if c["book"] == book]
    gone, notes = [], []
    for rel in old:
        sha = copies.pop(rel)["sha"]
        try:
            was = ws.resolve(rel)
            if hashlib.sha256(was.read_bytes()).hexdigest() == sha:
                was.unlink()
                gone.append(rel)
            else:
                notes.append(f"{rel} was changed after it was made, so it was kept. It has the old figures.")
        except FileNotFoundError:
            continue
        except (WorkspaceError, OSError):
            notes.append(f"The old sheet copy {rel} could not be removed. Do not use it.")
    made: list[str] = []
    try:
        texts = sheets.to_csv(path)
    except sheets.SheetError as exc:
        texts = {}
        notes.insert(0, str(exc))
    for name, text in texts.items():
        want = path.with_name(name)
        target = _free_name(want)
        raw = text.encode("utf-8")
        rel = _save(ws, target, raw)["path"]
        copies[rel] = {"book": book, "sha": hashlib.sha256(raw).hexdigest()}
        made.append(rel)
        if target != want:
            notes.append(f"There is already another file called {name}, so this sheet was saved as {target.name}.")
    if left := [rel for rel in gone if rel not in made]:
        notes.append(f"Old sheet copies removed: {', '.join(left)}.")
    return {"made": made, "note": " ".join(notes)}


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
    mine = laptop.current().status(laptop.asker())
    if mine is not None:
        return mine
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
    chat = helper_chat.Chat(crew)

    def space(bot_id: str) -> dict[str, Any]:
        row = crew.store.get_space(bot_id)
        if row is None or row["archived"]:
            raise HTTPException(404, "There is no bot with that id.")
        return row

    def files(bot_id: str) -> SpaceWorkspace:
        return workspace_for(crew.settings.data_dir, space(bot_id)["id"])

    def listing() -> list[dict[str, Any]]:
        rows = [{**r, "busy": crew.routines._busy(r["id"])} for r in data.bots()]
        return chat.listing(rows) if bots.customer_mode() else rows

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

    @router.get("/bots/kinds")
    async def kinds() -> list[dict[str, Any]]:
        return [{k: v for k, v in kind.items() if k != "words"} for kind in helper_kinds.kinds()]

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
            if body.kind:
                kind = helper_kinds.find(body.kind)
                if kind is None:
                    raise bots.BotError("There is no ready-made helper with that name.")
                job = job or kind["job"]
            denied = helper_kinds.denies(body.uses) if body.uses is not None else None
        row = crew.store.create_space(name)
        crew.runtime.ensure_manager(row["id"])
        data.set_job(row["id"], job)
        if denied:
            chat.set_uses(row["id"], body.uses or [])
        with _plain_errors():
            for r in body.routines:
                made = data.add_routine(row["id"], **r.model_dump(exclude={"enabled"}))
                if not r.enabled:
                    data.enable_routine(made, False)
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
        netie_routes.keep_the_room(crew.store, bot_id)
        crew.store.archive_space(bot_id)
        run_id = crew.runtime._space_run.get(bot_id)
        if run_id:
            crew.runtime.cancel_run(run_id)
        if (work := jobs.current()) is not None:
            work.chat_gone(bot_id)
        return {"ok": True}

    # -- the chat as a person reads it, and what stands beside it. Customer mode only.

    gate = [Depends(customer_gate)]

    @router.post("/bots/propose", dependencies=gate)
    def propose(body: NeedIn) -> dict[str, Any]:
        with _plain_errors():
            return helper_kinds.propose(body.need, [b["name"] for b in data.bots()])

    @router.get("/bots/{bot_id}/chat", dependencies=gate)
    async def read_chat(bot_id: str, n: int = 0, before: int = 0, unread: bool = False) -> dict[str, Any]:
        """The whole chat, or with ``n`` its newest page of about so many things. ``before``: the page that ends there.
        ``unread``: at least back to where the unread part begins."""
        return chat.view(space(bot_id), netie_routes.person(), most=max(0, min(n, 400)), before=max(0, before), back_to=unread)

    @router.get("/bots/{bot_id}/about", dependencies=gate)
    async def about(bot_id: str) -> dict[str, Any]:
        row = space(bot_id)
        found = await asyncio.to_thread(_list_files, files(bot_id))
        return {**chat.about(row, found), "routines": [crew.routines.public(r) for r in data.routines(bot_id)], "routines_on": crew.routines.running}

    @router.get("/bots/{bot_id}/ideas", dependencies=gate)
    async def ideas(bot_id: str) -> dict[str, Any]:
        """What to ask it first. Only what it can do with what is there now."""
        ws = files(bot_id)
        found = await asyncio.to_thread(_list_files, ws)
        return await asyncio.to_thread(chat.ideas, bot_id, [ws.root / f["path"] for f in found[:12]])

    @router.get("/bots/{bot_id}/can", dependencies=gate)
    async def can(bot_id: str) -> list[dict[str, str]]:
        space(bot_id)
        return chat.can()

    # What one person did with a chat in the list: pinned, hidden, read up to here.

    @router.put("/bots/{bot_id}/mark", dependencies=gate)
    async def mark(bot_id: str, body: MarkIn) -> dict[str, Any]:
        space(bot_id)
        chat.mark(netie_routes.person().id, bot_id, **{k: int(v) for k, v in body.model_dump().items() if v is not None})
        return {"ok": True}

    @router.post("/bots/{bot_id}/seen", dependencies=gate)
    async def seen(bot_id: str, body: SeenIn) -> dict[str, Any]:
        space(bot_id)
        chat.mark(netie_routes.person().id, bot_id, seen=max(0, min(body.seq, crew.store.max_seq(bot_id))))
        return {"ok": True}

    # What was written while the helper works, until it has read it (chat_next.py). These run in the event loop, where the
    # helper reads too, so none of them may become a plain ``def``: that would run beside it.

    @router.put("/bots/{bot_id}/next", dependencies=gate)
    async def order_next(bot_id: str, body: OrderIn) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            chat.next.order(bot_id, body.ids)
        return {"ok": True}

    @router.patch("/bots/{bot_id}/next/{message_id}", dependencies=gate)
    async def change_next(bot_id: str, message_id: str, body: TextIn) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            return chat.next.change(bot_id, message_id, body.text, netie_routes.person())

    @router.delete("/bots/{bot_id}/next/{message_id}", dependencies=gate)
    async def take_back(bot_id: str, message_id: str) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            chat.next.take_back(bot_id, message_id, netie_routes.person())
        return {"ok": True}

    @router.post("/bots/{bot_id}/next/go", dependencies=gate)
    async def read_next(bot_id: str) -> dict[str, Any]:
        space(bot_id)
        return {"run_id": chat.next.go(bot_id)}

    @router.put("/bots/{bot_id}/asks", dependencies=gate)
    async def ask_first(bot_id: str, body: AsksIn) -> list[dict[str, Any]]:
        """Behind the name: ask me before you do this, or do it without asking. Only a person at a page comes here."""
        space(bot_id)
        with _plain_errors():
            crew.runtime.ask_first.put(bot_id, body.kind, body.first, netie_routes.person())
        return chat.asks(bot_id)

    @router.post("/bots/{bot_id}/remembers", dependencies=gate)
    async def remember(bot_id: str, body: TextIn) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            chat.remember(bot_id, body.text)
        return {"ok": True}

    @router.put("/bots/{bot_id}/uses", dependencies=gate)
    async def set_uses(bot_id: str, body: UsesIn) -> list[dict[str, Any]]:
        space(bot_id)
        with _plain_errors():
            chat.set_uses(bot_id, body.uses)
        return chat.uses(bot_id)

    @router.post("/bots/{bot_id}/good", dependencies=gate)
    async def good(bot_id: str, body: GoodIn) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            chat.good(bot_id, body.message_id, body.on)
        return {"ok": True, "on": body.on}

    @router.delete("/bots/{bot_id}/remembers/{name}", dependencies=gate)
    async def forget(bot_id: str, name: str) -> dict[str, Any]:
        space(bot_id)
        with _plain_errors():
            chat.forget(bot_id, name)
        return {"ok": True}

    def pointed(bot_id: str, path: str, file: str) -> Path:
        if not file:
            return _existing(files(bot_id), path)
        try:
            made = outputs.current()
            if not made.seen_by(file, netie_routes.person().id):  # made in a private thread of somebody else
                raise outputs.OutputError("There is no file with that id.", status=404)
            return made.path(file)
        except outputs.OutputError as exc:
            raise HTTPException(exc.status, str(exc)) from None

    @router.get("/bots/{bot_id}/peek", dependencies=gate)
    async def peek(bot_id: str, path: str = "", file: str = "") -> dict[str, Any]:
        space(bot_id)
        found = pointed(bot_id, path, file)
        return {"name": found.name, **await asyncio.to_thread(file_peek.peek, found)}

    @router.get("/bots/{bot_id}/show", dependencies=gate)
    async def show(bot_id: str, path: str = "", file: str = "") -> FileResponse:
        """A picture or a video, inline. What the file holds decides, never its name."""
        space(bot_id)
        found = pointed(bot_id, path, file)
        kind = file_peek.media(found)
        if not kind:
            raise HTTPException(415, "Only a picture or a video can be shown here.")
        return FileResponse(found, media_type=kind, headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'"})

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
    async def upload(bot_id: str, request: Request, name: str = "", alone: bool = False) -> dict[str, Any]:
        """``alone``: whoever sends it was the only one who read this chat when their page asked last. Others may have come since."""
        ws = files(bot_id)
        if alone and data.room_of(bot_id) == "company" and netie_routes.several(crew.settings.data_dir):
            raise HTTPException(409, "Others can read this chat now, so the file was not put here.")
        target = _inside(ws, name)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_UPLOAD:
                raise HTTPException(413, TOO_BIG)
        made = await asyncio.to_thread(_added, ws, target, bytes(body))
        for path in [made["path"], *made.get("made", [])]:
            crew.runtime.brought(bot_id, path)
        if data.room_of(bot_id) not in docs_find.OPEN_ROOMS:  # everybody finds what is in Files, and only one person reads this chat
            return made
        from CortexOS.crew import (
            docs_routes,  # it asks who is at the door, which needs this module first
        )

        try:  # what was sent in a chat is in Files too; the chat keeps working when Files cannot take it
            await asyncio.to_thread(docs_routes.keep_file, target.name, "", bytes(body), netie_routes.person().name)
        except (ValueError, OSError, sqlite3.Error) as exc:  # DocError is a ValueError
            logging.getLogger(__name__).warning("chat file not kept in Files: %s", type(exc).__name__)
        return made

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

    whole = APIRouter()
    whole.include_router(router)
    whole.include_router(questions.build_questions_router(crew))
    return whole
