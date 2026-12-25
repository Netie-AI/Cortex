"""HTTP routes for the warehouse (``/crew/stock``)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from CortexOS.crew import outputs, stock, stock_ask, stock_files
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.ask_model import Loop, model_of
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.stock import Stock, StockError
from CortexOS.crew.tables_routes import _bytes, _json

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

MODEL_WAIT_S = 40.0


@contextmanager
def _plain() -> Iterator[None]:
    """Every refusal as one sentence, with what the page needs to show what is there now."""
    try:
        yield
    except StockError as exc:
        raise HTTPException(exc.code, {"message": str(exc), **exc.more} if exc.more else str(exc)) from exc


def _me() -> Person:
    from CortexOS.crew.netie_routes import person

    return person()


def _writer() -> Person:
    """Somebody who may change things. The door in front of the app says the same; this holds without it."""
    who = _me()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


def build_stock_router(crew: CrewApp, *, model: Callable[[], stock_ask.Model | None] | None = None) -> APIRouter:
    """``model`` gives the way to ask a model, or None. It is only used for a question our own code cannot answer."""
    stock.configure(crew.settings.data_dir)
    loop = Loop()
    ask_of = model or (lambda: model_of(crew, loop, MODEL_WAIT_S))
    router = APIRouter(prefix="/crew/stock", dependencies=[Depends(customer_gate)])

    def store() -> Stock:
        return stock.current()

    def small(body: Any) -> Response:
        return Response(json.dumps(body, ensure_ascii=False, separators=(",", ":")), media_type="application/json")

    # -- reading

    @router.get("")
    @router.get("/", include_in_schema=False)
    def whole(tick: int = -1, epoch: str = "", who: Person = Depends(_me)) -> Response:
        """All of it, or ``same`` when nothing changed since ``tick``. A page asks every few seconds."""
        with _plain():
            now = store()
            if epoch == now.epoch and now.read().tick == tick:
                return small({"same": True, "today": now.today().isoformat()})
            return small({**now.view(), "can_change": who.role != "viewer", "me": who.name, "try": stock_ask.examples(now.read())})

    @router.get("/ask", dependencies=[Depends(loop)])
    def ask(q: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        """The answer, its rows and what to light. It changes nothing, so a viewer may ask too."""
        with _plain():
            return stock_ask.answer(store(), q, ask_of())

    @router.get("/code")
    def code(c: str = "") -> dict[str, Any]:
        with _plain():
            return store().by_code(c)

    @router.get("/items/{item_id}")
    def item(item_id: str) -> dict[str, Any]:
        with _plain():
            return store().item_story(item_id)

    @router.get("/moves")
    def moves(item: str = "", place: str = "", before: int | None = None, limit: int = 60) -> dict[str, Any]:
        with _plain():
            return store().moves(item=item, place=place, before=before, limit=limit)

    @router.get("/buy")
    def buy() -> dict[str, Any]:
        with _plain():
            return {"items": store().buy(), "cover": stock.COVER_DAYS, "lead": stock.LEAD_DAYS}

    @router.get("/picture")
    def picture(colour: str = "runs", names: bool = True) -> dict[str, Any]:
        with _plain():
            if colour not in {"runs", "best", "full", "who"}:
                raise StockError("Choose runs, best, full or who.")
            return store().picture(colour=colour, names=names)

    @router.get("/out/{what}.csv")
    def out(what: str) -> Response:
        with _plain():
            name, data = stock_files.out(store(), what)
        return Response(data, media_type="text/csv; charset=utf-8", headers={"content-disposition": outputs.disposition(name), "x-content-type-options": "nosniff"})

    # -- moves

    @router.post("/moves", status_code=201)
    def write(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return store().write(body.get("moves"), who.name, body.get("key"))

    @router.post("/moves/{seq}/right", status_code=201)
    def right(seq: int, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return store().put_right(seq, who.name, body.get("key"), body.get("why"))

    # -- items, places, orders

    @router.post("/items", status_code=201)
    def new_item(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return {"id": store().keep_item(body, who.name)}

    @router.patch("/items/{item_id}")
    def change_item(item_id: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return {"id": store().keep_item(body, who.name, item_id)}

    @router.delete("/items/{item_id}")
    def item_away(item_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().item_away(item_id, who.name)
        return {"ok": True}

    @router.post("/items/{item_id}/back")
    def item_back(item_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().item_away(item_id, who.name, back=True)
        return {"ok": True}

    @router.post("/places", status_code=201)
    def places(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return store().add_places(body, who.name)

    @router.post("/places/away")
    def places_away(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return store().places_away(body.get("ids"), who.name)

    @router.post("/orders", status_code=201)
    def order(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return store().new_order({k: v for k, v in body.items() if k != "key"}, who.name, body.get("key"))

    @router.patch("/orders/{order_id}")
    def change_order(order_id: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().change_order(order_id, body, who.name)
        return {"ok": True}

    @router.patch("/settings")
    def settings(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().setting(body, who.name)
        return {"ok": True}

    @router.get("/suggestions")
    def waiting(who: Person = Depends(_me)) -> dict[str, Any]:
        """What waits for a yes, for the list on Home."""
        with _plain():
            return {"suggestions": store().suggestions(), "can_change": who.role != "viewer"}

    @router.post("/suggestions/{suggestion_id}")
    def answer(suggestion_id: int, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        """A person's yes or no to what a helper suggested. No tool reaches this."""
        with _plain():
            return store().answer(suggestion_id, body.get("yes"), who.name)

    # -- in from a file or a table

    @router.post("/look", status_code=201)
    async def look(request: Request, filename: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        data = await _bytes(request, stock_files.MAX_FILE, f"This file is too big. The limit is {stock_files.MAX_FILE // 1048576} MB.")
        with _plain():
            return await run_in_threadpool(stock_files.look, store(), filename or "file.csv", data)

    @router.get("/tables")
    def tables() -> dict[str, Any]:
        """The company's own tables, to bring stock in from one."""
        from CortexOS.crew import tables_store

        if tables_store._CURRENT is None:
            return {"tables": []}
        return {"tables": [{"id": t["id"], "name": t["name"], "rows": t["rows"]} for t in tables_store.current().listing() if t["rows"]]}

    @router.post("/look/table", status_code=201)
    def look_table(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return stock_files.look_table(store(), body.get("table"))

    @router.post("/look/{look_id}")
    def look_again(look_id: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return stock_files.again(store(), look_id, body.get("sheet", 0), body.get("columns"))

    @router.post("/bring", status_code=201)
    def bring(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return stock_files.bring(store(), body, who.name)

    # -- the made-up warehouse

    @router.post("/try", status_code=201)
    async def start_try(request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        """``world`` "factory" gives the factory demo's stores, anything else the food distributor's."""
        try:
            body = await request.json()
        except ValueError:
            body = {}
        world = "factory" if isinstance(body, dict) and body.get("world") == "factory" else ""

        def load() -> None:
            with _plain():
                stock.start_try(who.name, world)

        await run_in_threadpool(load)
        return {"ok": True}

    @router.delete("/try")
    def end_try(who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            stock.end_try(who.name)
        return {"ok": True}

    @router.post("/try/back", status_code=201)
    def try_back(who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            stock.end_try(who.name, back=True)
        return {"ok": True}

    return router


def prepare(folder: Path) -> Stock:
    """Another company's warehouse, ready to use. Nothing changes until ``put``."""
    return stock.prepare(folder)


def put(store: Stock) -> None:
    stock.put(store)
