"""``/crew/factory``: one press puts the same made-up factory into the machines, the warehouse and the billing check.

It is offered only where none of the three holds anything of your own, so a made-up figure never stands beside a real one.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import billing, billing_sample, factory_sample, machines, stock
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

#: The made-up plant mends its press this long after it was opened, so the walk through has to start before that.
STOPPED_FOR = timedelta(minutes=50)
MARK = "Tanjung "


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except (billing.BillingError, machines.MachineError, stock.StockError) as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "The disk is busy or full. Try again in a moment.") from exc


def _me() -> Person:
    from CortexOS.crew.netie_routes import person

    return person()


def _writer() -> Person:
    who = _me()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


_turn = threading.Lock()


def pair() -> tuple[billing.Book, billing.Book]:
    return billing.current()


def shelves() -> str:
    store = stock.current()
    if store.made_up:
        return "factory" if store.about("name") == factory_sample.NAME else "other"
    return "own" if any(store.one(f"SELECT 1 FROM {t} LIMIT 1") for t in ("moves", "places", "items", "orders")) else ""


def bills() -> bool:
    _, made = pair()
    return made.any and any(str(f["name"]).startswith(MARK) for f in made.state()["files"])


def _begin(who: str) -> None:
    yours, made = pair()
    if shelves() == "own":
        raise HTTPException(409, "You have a warehouse of your own here, so the made-up factory is not offered.")
    if yours.any:
        raise HTTPException(409, "You have bills of your own in the billing check, so the made-up factory is not offered.")
    plant = machines.current()
    if plant.setting("try"):
        plant.end_try(who)
    plant.start_try(who)  # first: it refuses where the company has machines of its own
    if stock.current().made_up:
        stock.end_try(who)
    stock.start_try(who, factory_sample.fill)
    made.clear()
    for name, data in billing_sample.make_factory()["files"]:
        made.add_file(MARK + name, data)
    state = made.state()
    made.confirm({"names": state["asks"], "side": "pay", "basis": {k: g["guess"] for g in state["basis"] for k in g["keys"]}})


def again(who: str) -> bool:
    """Start the open made-up factory again, for the next guest of a demo. Does nothing where it is not open."""
    with _turn, _plain():
        if shelves() != "factory":
            return False
        _begin(who)
        return True


def build_factory_router(crew: CrewApp) -> APIRouter:
    """The billing check's two books are the open company's, so another firm's files never show here."""
    router = APIRouter(prefix="/crew/factory", dependencies=[Depends(customer_gate)])

    def view(who: Person) -> dict[str, Any]:
        plant = machines.current()
        began, held = plant.setting("try"), shelves()
        yours, _made = pair()
        own = [word for word, has in (("machines", not began and plant.view()["state"] == "ready"), ("a warehouse", held == "own"), ("bills", yours.any)) if has]
        whole = bool(began) and held == "factory" and bills()
        until = (datetime.fromisoformat(began) + STOPPED_FOR).isoformat() if whole else ""
        left = [word for word, has in (("machines", began), ("the warehouse", held == "factory"), ("the billing check", bills())) if has]
        return {"name": factory_sample.NAME, "open": whole, "left": left, "own": own, "until": until, "can_change": who.role != "viewer"}

    @router.get("")
    def show(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return view(who)

    @router.post("", status_code=201)
    def start(who: Person = Depends(_writer)) -> dict[str, Any]:
        """Start, or start again: the press stands again and the warehouse and the bill are as at first."""
        with _turn, _plain():
            _begin(who.name)
            return view(who)

    @router.delete("")
    def end(who: Person = Depends(_writer)) -> dict[str, Any]:
        """Takes away only what is made up. Something of your own is never touched."""
        with _turn, _plain():
            plant = machines.current()
            if plant.setting("try"):
                plant.end_try(who.name)
            if shelves() == "factory":
                stock.end_try(who.name)
            if bills():
                pair()[1].clear()
            return view(who)

    return router
