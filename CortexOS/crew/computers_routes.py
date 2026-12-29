"""HTTP routes for the computers of the helpers, prefix ``/crew/computers``. Customer mode only.

The live picture and the person's keys go through here and are kept nowhere. Every press that lets something out goes
through ``hand``: it is this person, on this page, and no helper moves the mouse.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import bots, companies, computers, outputs
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.computers import ComputerError, Computers
from CortexOS.crew.mail_routes import hand, hand_to_stop
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
_PLAIN = {"cache-control": "private, no-store", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox"}
TICK_S = 5.0
_CLOCK: threading.Thread | None = None
_CLOCK_BOOK: Computers | None = None
_CLOCK_STOP = threading.Event()
_CLOCK_LOCK = threading.Lock()

_GET = "curl -fsSL https://codeload.github.com/Netie-AI/Cortex/tar.gz/refs/heads/main | tar xz --strip-components=1 --wildcards '*/computer_box/*'"
#: What the "Rent one" page says. Prices are what a page said on the day beside them. Nothing here orders anything.
RENT: dict[str, Any] = {
    "needs": {"memory": "2 GB of memory for each computer", "disk": "10 GB of disk", "system": "any Linux with Docker"},
    "own": {
        "text": "The server Netie runs on can do it too. That costs nothing more. One computer takes 200 to 430 MB of memory when it stands still, and at most 1.8 GB when it works.",
        "line": f"mkdir -p netie-box && cd netie-box && {_GET} && BIND=house ./computer_box/run.sh up",
    },
    "rented": {"line": f"curl -fsSL https://get.docker.com | sh && mkdir -p netie-box && cd netie-box && {_GET} && PUBLIC=1 ./computer_box/run.sh up"},
    "offers": [
        {"name": "IP ServerOne NovaCloud C1", "where": "Malaysia", "size": "1 processor, 3.75 GB", "price": "MYR 43.92", "source": "https://www.ipserverone.com/cloud-hosting-services/", "said_by": "ipserverone.com", "looked": "2026-12-23", "fits": 1},
        {"name": "IP ServerOne NovaCloud C2", "where": "Malaysia", "size": "2 processors, 7.5 GB", "price": "MYR 80.52", "source": "https://www.ipserverone.com/novacloud/", "said_by": "ipserverone.com", "looked": "2026-12-23", "fits": 3},
        {"name": "Vultr", "where": "Singapore", "size": "2 processors, 4 GB", "price": "USD 20", "source": "https://vpsfit.com/vps/4gb/", "said_by": "vpsfit.com, checked by them on 28 October 2026", "looked": "2026-12-23", "fits": 1},
    ],
}  # fmt: skip

_body = json_with_words("do", "x", "y", "w", "h", "dx", "dy", "times", "text", "key", "url", "n", "yes")


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except ComputerError as exc:
        raise HTTPException(exc.code, str(exc), headers={"x-crew-why": exc.why} if exc.why else None) from exc


def _me() -> Person:
    return person()


def _writer() -> Person:
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can look here but not change anything. Ask an owner if you need to.")
    return who


def build_computers_router(crew: CrewApp, *, clock: bool = True) -> APIRouter:
    """``clock`` gives back by itself what nobody uses. Tests turn it off and call ``tick``."""
    book = computers.configure(crew.settings.data_dir)
    runtime = getattr(crew, "runtime", None)
    if runtime is not None and hasattr(runtime, "_space_run"):
        book.busy = lambda space: bool(runtime._space_run.get(space))
    if clock:
        _ensure_clock(book)
    router = APIRouter(prefix="/crew/computers", dependencies=[Depends(customer_gate)])

    @router.get("")
    @router.get("/", include_in_schema=False)
    def everything(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            good, wrong = computers.places(os.environ.get(computers.LIST_ENV, ""))
            token = ""
            if good:
                try:
                    computers._token()
                except ComputerError as exc:
                    token = str(exc)
            company = companies.current()
            return {
                "computers": book.views(who) if good and not token else [], "wrong": [*wrong, *([token] if token else [])], "before": book.before(who), "can_change": who.role != "viewer", "steps": computers.MOST_STEPS,
                "line": [{"who": r["who"] if not r["owner"] or r["owner"] == who.id else "", "asked": r["asked"]} for r in book.rows("SELECT * FROM line WHERE company = ? AND seen > ? ORDER BY asked", company, time.time() - computers.LINE_S)],
                "stopped": [{"space": r["space"], "who": r["who"], "at": r["at"]} for r in book.rows(
                    "SELECT s.space, s.at, j.who, j.owner FROM stops s JOIN jobs j ON j.id = (SELECT MAX(id) FROM jobs WHERE company = s.company AND space = s.space) WHERE s.company = ? AND s.at > ?", company, time.time() - computers.STOPPED_S)
                    if not r["owner"] or r["owner"] == who.id],
            }  # fmt: skip

    @router.get("/rent")
    def rent() -> dict[str, Any]:
        return RENT

    @router.get("/asks")
    def asks(who: Person = Depends(_me)) -> dict[str, Any]:
        """What waits for a yes, for the list on Home."""
        with _plain():
            names = {p.id: p.name for p in book.places()}
            return {"asks": [{**{k: v for k, v in a.items() if k not in {"owner", "company"}}, "name": names.get(a["box"], a["box"])} for a in book.asks() if book.sees(a, who)], "can_change": who.role != "viewer"}

    @router.post("/asks/{ask_id}")
    async def answer(ask_id: str, request: Request, body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        if not isinstance(body.get("yes"), bool):
            raise HTTPException(422, "Say yes or no.")
        by = hand(request) if body["yes"] else hand_to_stop(request)
        who = Person(by.id, by.name)
        with _plain():
            got = await run_in_threadpool(book.answer, ask_id, body["yes"], who)
        if not got["waiting"]:  # the helper is not standing there, so it is told as the person's next message
            await _tell(crew, got["space"], got["words"], "Yes." if body["yes"] else "No.", who)
        return {"ok": got["ok"], "text": got["text"]}

    @router.get("/chat/{space}")
    def strip(space: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {"now": book.strip(space, who), "can_change": who.role != "viewer"}

    @router.post("/chat/{space}/again")
    def again(space: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book.again(space, who)
        return {"ok": True}

    @router.get("/kept/{job}/{name}")
    def kept(job: int, name: str, who: Person = Depends(_me)) -> Response:
        with _plain():
            data = book.file(job, name, who).read_bytes()
        return Response(data, media_type="application/octet-stream", headers={**_PLAIN, "content-disposition": outputs.disposition(name)})

    @router.get("/before/{job}")
    def one_before(job: int, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            row = book._job(job)
            if not book.sees(row, who):
                raise ComputerError("There is no such job.", 404)
            return {"steps": book.steps(job, limit=200), "files": book.files_of(job)}

    # -- one computer

    @router.get("/{box}/picture")
    def picture(box: str, request: Request, who: Person = Depends(_me)) -> Response:
        with _plain():
            code, data, mark = book.picture(box, who, request.headers.get("if-none-match", ""))
        return Response(data, status_code=code, media_type="image/jpeg" if data else None, headers={**_PLAIN, **({"etag": mark} if mark else {})})

    @router.get("/{box}")
    def one(box: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            place = book.place(box)
            book.state_of(box, fresh=0.8)
            known = book.rows("SELECT * FROM boxes WHERE id = ?", box)
            return book.view(place, who, known[0] if known else {})

    @router.post("/{box}/take")
    def take(box: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        hand(request)
        with _plain():
            book.take(box, who)
        return one(box, who)

    @router.post("/{box}/use")
    def use(box: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        """A free computer for the person who asks, with no helper in it."""
        hand(request)
        with _plain():
            book.use(box, who)
        return one(box, who)

    @router.post("/{box}/pass")
    def pass_on(box: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        """Netie goes on where the person is. It happens in a fresh private thread, which only that person reads."""
        hand(request)
        with _plain():
            book.holder(box, who)
            thread = bots.BotStore(crew.store).make_room("Private thread", who.id)
            book.pass_on(box, who, thread, "Netie")
        return {"thread": thread}

    @router.post("/{box}/give")
    def give(box: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book.give(box, who)
        return one(box, who)

    @router.post("/{box}/input")
    def hands(box: str, request: Request, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        hand(request)
        with _plain():
            return book.hands(box, who, {k: body[k] for k in ("do", "x", "y", "w", "h", "dx", "dy", "times", "text", "key", "shift", "ctrl", "held", "url", "n", "yes") if k in body})

    @router.post("/{box}/wipe")
    def wipe(box: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        hand(request)
        with _plain():
            book.wipe(box, who)
        return one(box, who)

    @router.post("/{box}/shut")
    def shut(box: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book.shut(box, body.get("on") is True, who)
        return one(box, who)

    @router.put("/{box}/files/{name}")
    async def put_file(box: str, name: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        raw = bytearray()
        async for piece in request.stream():
            raw += piece
            if len(raw) > computers.MOST_FILE:
                raise HTTPException(413, f"This file is too big. The limit is {computers.MOST_FILE // 1048576} MB.")
        with _plain():
            return await run_in_threadpool(book.put_file, box, name, bytes(raw), who)

    @router.post("/{box}/fetch")
    def fetch(box: str, who: Person = Depends(_me)) -> dict[str, Any]:
        """The files of the running job as they are now."""
        with _plain():
            job = book.seen_job(box, who)
            book.fetch_files(job["id"], box)
            return {"job": job["id"], "files": book.files_of(job["id"])}

    @router.post("/{box}/{what}")
    def press(box: str, what: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book.button(box, what, who)
        return one(box, who)

    return router


async def _tell(crew: Any, space: str, text: str, own: str, who: Person) -> None:
    """The answer as the person's own message, so that the helper goes on from there."""
    runtime = getattr(crew, "runtime", None)
    if runtime is None or not hasattr(runtime, "on_user_message") or crew.store.get_space(space) is None:
        return
    try:
        before = crew.store.max_seq(space)
        await runtime.on_user_message(space, text, to_agent=runtime.ensure_manager(space))
        message = next((m for m in crew.store.list_messages(space, after=before) if m["role"] == "user"), None)
        from CortexOS.crew import netie_loop

        if message and (room := bots.BotStore(crew.store).room_of(space)):
            # A press is not something the person wrote, so nothing in it teaches Netie anything.
            netie_loop.current().brain.heard(message["id"], who, own, room="company" if room == "company" else "private", space_id=space)
    except Exception:  # noqa: BLE001 - the yes was done; that the chat could not be told must not look like a failed yes
        log.exception("a helper could not be told the answer")


def _ensure_clock(book: Computers) -> None:
    """One ticker for the book that is open. A second router for the same folder must not start another."""
    global _CLOCK, _CLOCK_BOOK
    with _CLOCK_LOCK:
        if _CLOCK is not None and _CLOCK.is_alive() and _CLOCK_BOOK is book:
            return
        _stop_clock_locked()
        _CLOCK_STOP.clear()
        _CLOCK_BOOK = book
        _CLOCK = threading.Thread(target=_clock, args=(book,), daemon=True, name="computers")
        _CLOCK.start()


def _stop_clock() -> None:
    with _CLOCK_LOCK:
        _stop_clock_locked()


def stop_for(folder: Any) -> None:
    """The app in this folder is gone. Its ticker must not write into a file that the next test has already cut."""
    from pathlib import Path

    here = Path(folder)
    with _CLOCK_LOCK:
        if _CLOCK_BOOK is not None and _CLOCK_BOOK.root == here:
            _stop_clock_locked()
    with computers._guard:
        if computers._CURRENT is not None and computers._CURRENT.root == here:
            computers._CURRENT = None


def _stop_clock_locked() -> None:
    global _CLOCK, _CLOCK_BOOK
    _CLOCK_STOP.set()
    if _CLOCK is not None:
        _CLOCK.join(2)
    _CLOCK, _CLOCK_BOOK = None, None


def _clock(book: Computers) -> None:
    while computers._CURRENT is book and not _CLOCK_STOP.is_set():
        if _CLOCK_STOP.wait(TICK_S):
            break
        if computers._CURRENT is not book:
            break
        try:
            book.tick()
        except Exception:  # noqa: BLE001 - tried again in a few seconds
            log.exception("the clock of the computers")
