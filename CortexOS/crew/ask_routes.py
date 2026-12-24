"""HTTP routes for Ask, a private question about files. Prefix ``/crew/ask``, customer mode only.

Every route asks whose it is, and gives one answer for what is not there and for what is somebody else's. The door in
front of the app lets members and owners in; a viewer reads the company's pages and has nothing here.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from CortexOS.crew import (
    ask_make,
    ask_picture,
    ask_read,
    ask_run,
    ask_store,
    bots,
    file_read,
    gather_read,
    outputs,
    web_find,
)
from CortexOS.crew import llm as llm_mod
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.ask_store import AskError, Store
from CortexOS.crew.company import CompanyError
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

NO_VIEWER = "Ask is for members and owners. You can read the company's pages here. Ask the owner if you need this too."
_reading = threading.BoundedSemaphore(2)
_SAFE = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except AskError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except (DocError, CompanyError) as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except outputs.OutputError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def prepare(folder: Path) -> Store:
    return ask_store.prepare(folder)


def put(store: Store) -> None:
    """Another company is opened. What was still being read for this one goes on."""
    ask_store.put(store)
    if bots.customer_mode():
        for file, owner in store.unread():
            read_soon(store, file, owner)
        threading.Thread(target=store.tidy, daemon=True, name="ask-tidy").start()


# -- reading a file, behind the page ----------------------------------------------------------

_busy: set[str] = set()
_busy_lock = threading.Lock()


def read_soon(store: Store, file: str, owner: str) -> None:
    with _busy_lock:
        if file in _busy:
            return
        _busy.add(file)
    threading.Thread(target=_read, args=(store, file, owner), daemon=True, name="ask-read").start()


def _read(store: Store, file: str, owner: str) -> None:
    try:
        with _reading:
            row = store.file(file, owner)
            if row["state"] != ask_store.READING:
                return
            try:
                got = file_read.read(row["name"], store.data(file))
            except (gather_read.ReadError, AskError) as exc:
                store.was_read(file, None, {}, str(exc))
                return
            except Exception:
                log.exception("ask: a file could not be read")
                store.was_read(file, None, {}, "This file could not be read. Save it again, or as a PDF, and add that.")
                return
            inside = _inside(store, row, owner, got.children)
            if not (got.pages or got.tables or inside):
                store.was_read(file, None, {}, "Nothing could be read in this file.")
                return
            store.was_read(file, got, {**ask_read.about(got), "holds": inside})
            book = ask_read.BOOKS.get(file, row["name"], lambda: got)
            for n in ask_read.real(got) if book else ():
                book.typed(n)
    except AskError:
        pass  # deleted while it was read
    finally:
        with _busy_lock:
            _busy.discard(file)


def _inside(store: Store, row: Mapping[str, Any], owner: str, children: Sequence[tuple[str, bytes]]) -> int:
    """What was packed in the file becomes files of the chat: the parts of a zip, what hangs on a mail."""
    kept = 0
    for name, data in children:
        if str(row["inside"]).count(" / ") >= 1:  # a zip in a zip in a zip
            break
        try:
            one = store.add_file(row["chat"], owner, name, data, inside=(f"{row['inside']} / " if row["inside"] else "") + row["name"])
        except AskError:
            continue
        kept += 1
        read_soon(store, one["id"], owner)
    return kept


# -- the routes ------------------------------------------------------------------------------


def build_ask_router(crew: CrewApp) -> APIRouter:
    aio: list[asyncio.AbstractEventLoop] = []

    async def ready(_request: Request) -> None:
        aio[:] = [asyncio.get_running_loop()]

    router = APIRouter(prefix="/crew/ask", dependencies=[Depends(customer_gate), Depends(ready)])
    put(prepare(crew.settings.data_dir))
    here = ask_store.current

    def me() -> Person:
        who = person()
        if who.role == "viewer":
            raise HTTPException(403, NO_VIEWER)
        return who

    def model() -> tuple[ask_run.Call | None, str]:
        """The way to ask, and the name the page shows. None: no model is connected."""
        from CortexOS.crew.config import active_provider

        if getattr(crew, "runtime", None) is None or active_provider() is None:
            return None, ""
        try:
            route = llm_mod.resolve_route()
        except llm_mod.LLMError:
            return None, ""

        def call(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, seconds: float) -> Any:
            wait = min(seconds, crew.settings.llm_timeout_s)
            asked: Any = crew.runtime._llm(route.model, messages, tools=tools, api_base=route.api_base, max_tokens=ask_run.ANSWER_TOKENS, timeout=int(max(5, wait)))
            going = asyncio.run_coroutine_threadsafe(asked, aio[0])
            end = time.monotonic() + wait
            while True:  # looked at every moment, so that Stop does not wait for a slow model
                try:
                    got = going.result(0.2)
                    break
                except TimeoutError:
                    if going.done():
                        raise
                    if stopped() or time.monotonic() > end:
                        going.cancel()
                        if stopped():
                            raise ask_run.Stopped from None
                        raise
            llm_mod.record_usage(got)
            return got

        def stopped() -> bool:
            return any(r.stop.is_set() and r.call is call for r in list(ask_run._RUNS.values()))

        return call, route.model.rsplit("/", 1)[-1]

    # Plain functions from here: FastAPI runs them in threads.

    @router.get("/state")
    def state() -> dict[str, Any]:
        me()
        online = web_find.service()
        call, name = model()
        return {
            "model": {"ready": call is not None, "name": name}, "web": {"ready": online is not None, "name": online.name if online else ""},
            "limits": {"file": ask_store.MAX_FILE, "files": ask_store.MAX_FILES, "chat": ask_store.MAX_CHAT, "question": ask_store.MAX_QUESTION},
        }  # fmt: skip

    # -- chats

    @router.get("/chats")
    def chats(q: str = "") -> dict[str, Any]:
        with _plain_errors():
            return {"chats": here().chats(me().id, q)}

    @router.post("/chats", status_code=201)
    def new_chat(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """``file`` is the id of a file in Files, for "Ask about it"."""
        with _plain_errors():
            who = me()
            name, data = _own_file(body["file"]) if body.get("file") else ("", b"")
            chat = here().new_chat(who.id, body.get("title"))
            if data:
                _add(chat, who, name, data)
            return whole(chat, who)

    def whole(chat: str, who: Person) -> dict[str, Any]:
        store = here()
        head = store.chat(chat, who.id)
        return {**head, "files": store.files(chat), "notes": store.line(chat, head["leaf"]), "now": _now(chat)}

    def _now(chat: str) -> dict[str, Any] | None:
        run = ask_run.now(chat)
        return {"answer": run.answer, "steps": list(run.steps), "seconds": int(time.monotonic() - run.began)} if run else None

    @router.get("/chats/{chat}")
    def one_chat(chat: str) -> dict[str, Any]:
        with _plain_errors():
            return whole(chat, me())

    @router.get("/chats/{chat}/now")
    def going_on(chat: str) -> dict[str, Any]:
        """Small, for a page that looks every moment: which files are still read, and what the answer is at."""
        with _plain_errors():
            store = here()
            head = store.chat(chat, me().id)
            return {"leaf": head["leaf"], "title": head["title"], "files": store.files(chat), "now": _now(chat)}

    @router.patch("/chats/{chat}")
    def change_chat(chat: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().change_chat(chat, who.id, title=body.get("title"), web=body.get("web"))
            return here().chat(chat, who.id)

    @router.delete("/chats/{chat}")
    def drop_chat(chat: str) -> dict[str, Any]:
        with _plain_errors():
            here().drop_chat(chat, me().id)
            ask_run.stop(chat)
        return {"gone": True}

    @router.post("/chats/{chat}/back")
    def chat_back(chat: str) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().drop_chat(chat, who.id, back=True)
            return here().chat(chat, who.id)

    # -- files

    def _own_file(file: Any) -> tuple[str, bytes]:
        """One of the company's own files, by its id on the Files page."""
        from CortexOS.crew import docs_routes

        kit = docs_routes._KIT
        given = str(file or "")
        if given.startswith("made-"):
            if not outputs.current().seen_by(given[5:], me().id):
                raise AskError(ask_store.NOT_HERE, 404)
            path = outputs.current().path(given[5:])
            return outputs.current().file(given[5:])["name"], path.read_bytes()
        if kit is None or not given.startswith("own-"):
            raise AskError(ask_store.NOT_HERE, 404)
        path, name = kit.files.path(given[4:])
        return name, path.read_bytes()

    def _add(chat: str, who: Person, name: Any, data: bytes) -> dict[str, Any]:
        store = here()
        file = store.add_file(chat, who.id, name, data)
        if file["state"] == ask_store.READING:
            read_soon(store, file["id"], who.id)
        return file

    @router.post("/chats/{chat}/files", status_code=201)
    async def add_file(chat: str, request: Request, name: str = "") -> dict[str, Any]:
        """The bytes as they are. It answers at once and reads the file behind the page."""
        from starlette.concurrency import run_in_threadpool

        with _plain_errors():
            who = me()
            await run_in_threadpool(here().chat, chat, who.id)  # whose it is, before a byte is taken
            raw = bytearray()
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > ask_store.MAX_FILE:
                    raise AskError(f"{ask_store.clean_name(name)} is too big. The limit is {ask_store.MAX_FILE // 1048576} MB for one file.", 413)
            return await run_in_threadpool(_add, chat, who, name, bytes(raw))

    @router.post("/chats/{chat}/own", status_code=201)
    def add_own(chat: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().chat(chat, who.id)
            return _add(chat, who, *_own_file(body.get("file")))

    @router.get("/files/{file}")
    def one_file(file: str) -> dict[str, Any]:
        with _plain_errors():
            return {**here().file(file, me().id), "inside_it": ask_read.contents(_book(file))}

    def _book(file: str) -> ask_read.Book:
        row = here().file(file, me().id)
        book = ask_read.BOOKS.get(file, row["name"], lambda: here().read(file)) if row["state"] == ask_store.READY else None
        if book is None:
            raise AskError(row["say"] or "This file is still being read.", 409)
        return book

    @router.delete("/files/{file}")
    def drop_file(file: str) -> dict[str, Any]:
        with _plain_errors():
            here().drop_file(file, me().id)
        return {"gone": True}

    @router.post("/files/{file}/back")
    def file_back(file: str) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().drop_file(file, who.id, back=True)
            return here().file(file, who.id)

    @router.get("/files/{file}/place")
    def look(file: str, page: int = -1, table: int = -1, row: int = 1, many: int = 60) -> dict[str, Any]:
        """A page of a file, or rows of a table from ``row`` on, for reading on from a source."""
        with _plain_errors():
            book = _book(file)
            many = max(1, min(many, 200))
            source = {"kind": "page", "page": page} if table < 0 else {"kind": "rows", "table": table, "rows": []}
            try:
                got = ask_read.place(book, source)
            except (IndexError, KeyError) as exc:
                raise AskError(ask_store.NOT_HERE, 404) from exc
            if table >= 0:
                rows = book.read.tables[table].rows
                start = max(0, min(row - 1, max(0, len(rows) - 1)))
                got["rows"] = [{"n": start + i + 1, "cells": r, "hit": False} for i, r in enumerate(rows[start : start + many])]
            return got

    @router.get("/files/{file}/picture")
    def picture(file: str, page: int = 1) -> Response:
        """The paper itself, so that what was read from it can be compared."""
        with _plain_errors():
            row = here().file(file, me().id)
            if row.get("kind") not in {"pdf", "picture"}:
                raise AskError("This file has no picture of a page.", 404)
            got = ask_picture.draw(file, row["kind"], here().data(file), max(1, page))
            if not got:
                raise AskError("This page could not be drawn.", 422)
        return Response(got, media_type="image/jpeg", headers={**_SAFE, "Content-Security-Policy": "default-src 'none'"})

    @router.get("/files/{file}/original")
    def original(file: str) -> Response:
        with _plain_errors():
            row = here().file(file, me().id)
            data = here().data(file)
        return Response(data, media_type="application/octet-stream", headers={**_SAFE, "Content-Disposition": outputs.disposition(row["name"])})

    # -- questions

    @router.post("/chats/{chat}/ask", status_code=201)
    def ask(chat: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """A new question, or with ``instead`` an earlier one said in another way: both stay."""
        with _plain_errors():
            who, store = me(), here()
            question, answer = store.ask(chat, who.id, body.get("text"), body.get("instead") or "")
            head = store.chat(chat, who.id)
            text = next(n["text"] for n in store.notes(chat) if n["id"] == question)
            call, name = model()
            ask_run.start(ask_run.Run(store, chat, question, answer, who.id, who.name, text, head["web"] and web_find.ready(), call, name))
            return whole(chat, who)

    @router.post("/chats/{chat}/stop")
    def stop(chat: str) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().chat(chat, who.id)
            ask_run.stop(chat)
            end = time.monotonic() + 3
            while ask_run.now(chat) and time.monotonic() < end:
                time.sleep(0.05)
            return whole(chat, who)

    @router.post("/chats/{chat}/show")
    def show(chat: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            here().show(chat, who.id, body.get("note"))
            return whole(chat, who)

    @router.get("/answers/{answer}/sources/{n}")
    def source(answer: str, n: int) -> dict[str, Any]:
        """What stands behind a number of an answer. Read from the file as it was then, also when it was taken out since."""
        with _plain_errors():
            who = me()
            note = here().note(answer, who.id, "answer")
            got = next((s for s in note["body"].get("sources") or [] if s["n"] == n), None)
            if got is None:
                raise AskError(ask_store.NOT_HERE, 404)
            if got["kind"] in {"calc", "web"}:
                return got
            book = ask_read.BOOKS.get(got["file"], got["name"], lambda: here().read(got["file"]))
            if book is None:
                raise AskError("That file was deleted, so the place cannot be opened.", 404)
            return {**ask_read.place(book, got), "at": got["label"], "seen": got.get("text", "")}

    # -- what an answer can become

    def helpers() -> list[dict[str, Any]]:
        return bots.BotStore(crew.store).bots()

    def give(helper: str, words: str, files: Sequence[tuple[str, bytes]]) -> str:
        from CortexOS.crew import bots_routes
        from CortexOS.crew.workspace import workspace_for

        ws = workspace_for(crew.settings.data_dir, helper)
        names = []
        for name, data in files:
            path = bots_routes._free_name(bots_routes._inside(ws, name.replace(":", " ").lstrip(".") or "file"))
            bots_routes._added(ws, path, data)
            names.append(path.name)
        text = words + (f"\n\nThe files are with you: {', '.join(names)}" if names else "")
        got = asyncio.run_coroutine_threadsafe(crew.runtime.on_user_message(helper, text), aio[0]).result(30)
        return str(got.get("error") or "")

    hands = ask_make.Hands(helpers, give)

    def made_from(answer: str, who: Person) -> tuple[str, dict[str, Any]]:
        note = here().note(answer, who.id, "answer")
        return here().note(note["parent"], who.id, "question")["text"], note

    @router.get("/answers/{answer}/make/{kind}")
    def preview(answer: str, kind: str) -> dict[str, Any]:
        """What a press would make. Nothing is made yet."""
        with _plain_errors():
            who = me()
            return ask_make.preview(here(), kind, *made_from(answer, who), hands)

    @router.post("/answers/{answer}/make/{kind}")
    def make(answer: str, kind: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = me()
            question, note = made_from(answer, who)
            return ask_make.make(here(), kind, question, note, who, body, hands)

    @router.get("/made/{made}")
    def made_file(made: str) -> Response:
        with _plain_errors():
            name, data = here().made_file(made, me().id)
        kind = {"docx": "word", "xlsx": "excel", "eml": "mail"}.get(name.rsplit(".", 1)[-1], "")
        return Response(data, media_type=ask_make.MEDIA.get(kind, "application/octet-stream"), headers={**_SAFE, "Content-Disposition": outputs.disposition(name)})

    return router
