"""HTTP routes for past work (``/crew/past``) and the north star (``/crew/north-star``). Customer mode only.

What the page sends for a look goes from the request to memory and from there sealed to the disk. The names of its files come
in the body and never in an address, because addresses end up in logs. A yes, a share and every change to the north star
belong to a person at the page: no tool, routine or helper has a way to these routes.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import llm as llm_mod
from CortexOS.crew import north_pick, north_star, past_archive, past_work, pointer_hands
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person
from CortexOS.crew.past_work import PastError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

KEY = "x-past-key"
MODEL_WAIT_S = 90


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except PastError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "The disk is busy or full, so nothing was changed. Try again in a moment.") from exc


def me() -> Person:
    return person()


def hand(request: Request, who: Person = Depends(me)) -> Person:
    """A person at the page who may change things. Not another website, not a viewer, and not a helper's hands on the mouse."""
    where, origin = request.headers.get("sec-fetch-site", ""), request.headers.get("origin", "")
    if where not in {"", "same-origin", "none"} or (origin and urlsplit(origin).netloc != request.headers.get("host", "")):
        raise HTTPException(403, "Only a person can do this, with the button on the page.")
    if who.role == "viewer":
        raise HTTPException(403, "You can read here. Ask the owner if you should be able to change things.")
    wait = pointer_hands.seconds_left()
    if wait > 0:
        raise HTTPException(409, f"Nothing was done. A helper is using the mouse and keyboard of this computer, so this press may not be yours. Press again in {int(wait) + 1} seconds.")
    return who


_body = json_with_words("whose", "kind", "do", "ref", "goal")


def build_past_router(crew: CrewApp, *, figures: Callable[[], Mapping[str, Any] | None] | None = None, model: north_pick.Model | None = None) -> APIRouter:
    """``figures`` gives the business view that the Numbers page shows. ``model`` is for tests."""
    past_work.configure(crew.settings.data_dir)
    north_star.put(north_star.NorthStar(crew.settings.data_dir, figures))
    whole = APIRouter()
    router = APIRouter(prefix="/crew/past", dependencies=[Depends(customer_gate)])

    def key(request: Request) -> str:
        return request.headers.get(KEY, "")

    # -- bringing it in

    @router.post("/looks", status_code=201)
    def start(who: Person = Depends(hand)) -> dict[str, str]:
        with _plain_errors():
            return past_work.current().start(who.id, who.name)

    @router.post("/looks/{look}/files")
    async def files(look: str, request: Request, who: Person = Depends(hand)) -> dict[str, Any]:
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > past_work.MAX_SEND:
                raise HTTPException(413, "That is too much in one go. The page sends it in smaller pieces.")
        with _plain_errors():
            return await run_in_threadpool(past_work.current().put, look, who.id, key(request), bytes(raw))

    @router.post("/looks/{look}/sent")
    def sent(look: str, request: Request, who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().sent(look, who.id, key(request))

    @router.get("/looks/{look}")
    def state(look: str, request: Request, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().state(look, who.id, key(request))

    @router.get("/looks/{look}/list")
    def pile(look: str, request: Request, what: str = "new", offset: int = 0, limit: int = 100, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().listing(look, who.id, key(request), what, offset, limit)

    @router.post("/looks/{look}/keep")
    def keep(look: str, request: Request, body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().keep(look, who.id, key(request), body.get("leave") or [])

    @router.delete("/looks/{look}", status_code=204)
    def drop(look: str, who: Person = Depends(hand)) -> None:
        with _plain_errors():
            past_work.current().drop(look, who.id)

    # -- what is kept

    @router.get("")
    def folders(who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().folders(who.id)

    @router.get("/documents")
    def documents(folder: str | None = None, mine: bool | None = None, kind: str = "", offset: int = 0, limit: int = 100, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().documents(who.id, folder=folder, mine=mine, kind=kind, offset=offset, limit=limit)

    @router.get("/documents/{doc}")
    def one(doc: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().one(doc, who.id)

    @router.get("/find")
    def find(q: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().find(q, who.id, 30)

    @router.get("/before")
    def before(about: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_work.current().before(about, who.id)

    @router.post("/share")
    def share(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        if not isinstance(body.get("on"), bool) or not isinstance(body.get("folder"), str):
            raise HTTPException(422, "Say which folder, and whether to share it.")
        with _plain_errors():
            return past_work.current().share(body["folder"], body["on"], who.id, who.name)

    @router.post("/take-out")
    def take_out(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        folder = body.get("folder") if isinstance(body.get("folder"), str) else None
        ids = body.get("ids") if isinstance(body.get("ids"), list) else []
        with _plain_errors():
            return {"documents": past_work.current().take_out(who.id, ids=ids, folder=folder, back=body.get("back") is True)}

    @router.get("/archive")
    def archive(who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return past_archive.archive(past_work.current(), who.id)

    @router.get("/stopped")
    def stopped(who: Person = Depends(me)) -> list[dict[str, Any]]:
        """Standing jobs that wait for a yes nobody gave. For Home."""
        with _plain_errors():
            return [{**row, "says": past_archive.say(row)} for row in past_archive.stopped(crew, who.id)]

    # -- the north star

    aio: list[asyncio.AbstractEventLoop] = []

    async def ready(_request: Request) -> None:
        aio[:] = [asyncio.get_running_loop()]

    star = APIRouter(prefix="/crew/north-star", dependencies=[Depends(customer_gate), Depends(ready)])

    def pointer() -> north_pick.Model | None:
        """The model that points at sentences in old work. Without one the lines our rules find stand alone."""
        from CortexOS.crew.config import active_provider

        if model is not None or getattr(crew, "runtime", None) is None or active_provider() is None:
            return model

        def ask(system: str, user: str, most: int) -> str:
            route = llm_mod.resolve_route()
            call: Any = crew.runtime._llm(route.model, [{"role": "system", "content": system}, {"role": "user", "content": user}], api_base=route.api_base, max_tokens=most, timeout=crew.settings.llm_timeout_s)
            got: Any = asyncio.run_coroutine_threadsafe(call, aio[0]).result(MODEL_WAIT_S)
            llm_mod.record_usage(got)
            return str(got.text)

        return ask

    @star.get("")
    def page(whose: str = "company", who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().page(whose, who)

    @star.post("/draft")
    def draft(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().draft(body.get("whose"), who, pointer())

    @star.post("/line")
    def line(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().change(body.get("whose"), who, body)

    @star.post("/yes")
    def yes(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().yes(body.get("whose"), who, body.get("seq"), body.get("reasons"))

    @star.post("/drop")
    def drop_draft(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().drop(body.get("whose"), who)

    @star.post("/back")
    def back(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        n = body.get("version")
        if n is not None and not isinstance(n, int):
            raise HTTPException(422, "Say which version, by its number.")
        with _plain_errors():
            return north_star.current().back(body.get("whose"), who, n)

    @star.get("/versions")
    def versions(whose: str = "company", who: Person = Depends(me)) -> list[dict[str, Any]]:
        with _plain_errors():
            return north_star.current().versions(whose, who)

    @star.get("/work")
    def work(whose: str = "company", who: Person = Depends(me)) -> list[dict[str, Any]]:
        with _plain_errors():
            stars = north_star.current()
            return stars.work(stars.star_of(whose, who))

    @star.put("/work")
    def set_work(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return north_star.current().set_serves(body.get("whose"), who, str(body.get("kind") or ""), str(body.get("ref") or ""), str(body.get("goal") or ""))

    @star.post("/week")
    def week(body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        """The weekly look, now. It is made by itself once a week; this only makes it fresh."""
        with _plain_errors():
            stars = north_star.current()
            got = stars.week(stars.star_of(body.get("whose"), who), now=True)
            if got is None:
                raise PastError("There is no goal on the page yet, so there is nothing to look at.", 409)
            return got

    whole.include_router(router)
    whole.include_router(star)
    return whole
