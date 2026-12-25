"""HTTP routes for machines (``/crew/machines``). Every one of them reads, or writes into our own small book.

There is no route that goes to a machine. A press on this page changes what we say about a machine and never the machine.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import machines, sensors
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.machines import MachineError
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except MachineError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "The disk is busy or full, so nothing was changed. Try again in a moment.") from exc


def _me() -> Person:
    from CortexOS.crew.netie_routes import person

    return person()


def _can(who: Person) -> bool:
    """A change needs a role that writes, and Money: the gate refuses a write without it, so the page offers none."""
    from CortexOS.crew import signin

    person = signin.current()
    return who.role != "viewer" and (person is None or person.money)


def _writer() -> Person:
    who = _me()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


_body = json_with_words("kind", "ref", "cost", "currency", "from_at", "to_at", "place", "version", "on")


def build_machines_router(crew: CrewApp) -> APIRouter:
    machines.configure(crew.settings.data_dir)
    machines.register()
    router = APIRouter(prefix="/crew/machines", dependencies=[Depends(customer_gate)])
    now = machines.current

    @router.get("")
    def whole(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {**now().view(), "can_change": _can(who)}

    @router.get("/choices")
    def choices(who: Person = Depends(_writer)) -> dict[str, Any]:
        """What the box offers in which a person says what waits for a machine, and where it stands."""
        with _plain():
            return {"waits": now().could_wait(), "places": machines.places()}

    @router.get("/needs")
    def needs(who: Person = Depends(_me)) -> dict[str, Any]:
        """What Home shows: machines of your own that stand still when they should not. Never the made-up ones."""
        with _plain():
            store = now()
            if not store.any or store.setting("try"):
                return {"machines": []}
            look, fresh = store.last()  # the business data can take seconds: Home does not wait, and asks again
            if look is None:
                return {"machines": []} if fresh else {"machines": [], "looking": True}
            whole_ = store.view(last=look)
            return {"machines": [c for c in whole_["machines"] if c["order"] == 0][:5], **({} if fresh else {"looking": True})}

    @router.get("/places")
    def on_places(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {"places": now().on_places()}

    @router.get("/sensors")
    def parts(who: Person = Depends(_me)) -> dict[str, Any]:
        """The sensors whose wiring is known here."""
        return {"parts": sensors.offered()}

    @router.get("/sensors/kit")
    def sensor(part: str = "", name: str = "", address: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        """The wiring, the program and the lines of the sheet for one new sensor. Nothing is kept and nothing is sent anywhere."""
        with _plain():
            return sensors.kit(part, name, address)

    @router.post("/try", status_code=201)
    def start_try(who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().start_try(who.name)
            return now().view()

    @router.delete("/try", status_code=204)
    def end_try(who: Person = Depends(_writer)) -> None:
        with _plain():
            now().end_try(who.name)

    @router.get("/{machine}")
    def one(machine: str, stops: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        """``stops=all``: every stop that is kept, not only the newest."""
        with _plain():
            return {**now().one(machine, all_stops=stops == "all"), "can_change": _can(who)}

    @router.put("/{machine}")
    def keep(machine: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            now().keep(machine, body, who.name)
            return now().one(machine)

    @router.post("/{machine}/waits")
    def waits(machine: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            if not isinstance(body.get("on"), bool):
                raise MachineError("Send on: true or false.")
            now().wait(machine, body.get("kind"), body.get("ref"), who.name, on=body["on"])
            return now().one(machine)

    return router
