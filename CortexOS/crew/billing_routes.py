"""HTTP routes for the billing check (``/crew/billing``). Files in, figures out, and no model anywhere.

The made-up company is kept in a file of its own, so trying it never touches what you added.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from CortexOS.crew import billing, billing_sample, companies, outputs, trail
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.billing import BillingError
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except BillingError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except outputs.OutputError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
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


def books(crew: CrewApp) -> tuple[billing.Book, billing.Book]:
    """Yours, and the made-up one to try, in this company's folder."""
    return billing.configure(companies.folder(crew.settings.data_dir, companies.current()))


def build_billing_router(crew: CrewApp, both: tuple[billing.Book, billing.Book] | None = None) -> APIRouter:
    """``both``: the two books, when another part has already prepared this company's pair."""
    if both is not None:
        billing.put(both)
    else:
        books(crew)
    router = APIRouter(prefix="/crew/billing", dependencies=[Depends(customer_gate)])

    def pair() -> tuple[billing.Book, billing.Book]:
        return billing.current()

    def book() -> billing.Book:
        yours, made = pair()
        return made if made.any else yours

    def page(month: str, who: Person) -> dict[str, Any]:
        yours, made = pair()
        b = made if made.any else yours
        return {**billing.view(b.state(), month), "made_up": b is made, "can_change": who.role != "viewer", "slides": bool(_deck_url())}

    @router.get("")
    def whole(month: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return page(month, who)

    @router.post("/files", status_code=201)
    async def add(request: Request, name: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > billing.billing_read.MOST_FILE:
                raise HTTPException(413, "This file is too large. Send one month at a time.")
        with _plain():
            yours, made = pair()
            got = await run_in_threadpool(yours.add_file, name, bytes(raw))
            if made.any:  # your own file ends the trial, and a file that is refused changes nothing
                made.clear()
            return got

    @router.delete("/files/{fid}")
    def remove(fid: int, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book().remove_file(fid)
            return page("", who)

    @router.delete("")
    def start_again(who: Person = Depends(_writer)) -> dict[str, Any]:
        """The files go. What was said about names and findings stays for next month."""
        with _plain():
            yours, made = pair()
            (made if made.any else yours).clear()
            return page("", who)

    @router.post("/rate")
    def rate(body: dict[str, Any] = Depends(json_object), month: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            if not all(isinstance(body.get(k, ""), str) for k in ("site", "role", "rate", "ot")):
                raise BillingError("That could not be read.")
            book().type_rate(body.get("site", ""), body.get("role", ""), body.get("rate", ""), body.get("ot", ""), who.name)
            return page(month, who)

    @router.delete("/names")
    def forget(who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            book().forget_names()
            return page("", who)

    @router.post("/confirm")
    def confirm(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            for k in ("sheets", "names"):
                if not isinstance(body.get(k, []), list) or not all(isinstance(x, dict) for x in body.get(k, [])):
                    raise BillingError("That could not be read.")
            book().confirm(body)
            return page("", who)

    @router.post("/try", status_code=201)
    async def start_try(request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        """The made-up guard and cleaning firm. ``kind``: "pay" for a building manager who pays such bills, "hour" for one charged by the hour."""
        try:
            body = await request.json()
        except ValueError:
            body = {}
        kind = str(body.get("kind", "")) if isinstance(body, dict) else ""

        def load() -> dict[str, Any]:
            _, made = pair()
            made.clear()
            for name, data in (billing_sample.make if kind == "hour" else billing_sample.make_payer if kind == "pay" else billing_sample.make_heads)(1)["files"]:
                made.add_file(name, data)
            state = made.state()
            made.confirm({"names": state["asks"], "side": "pay" if kind == "pay" else "send", "basis": {k: g["guess"] for g in state["basis"] for k in g["keys"]}})  # the made-up names are joined as offered, and the page says so
            return page("", who)

        with _plain():
            return await run_in_threadpool(load)

    @router.get("/short")
    def short(who: Person = Depends(_me)) -> dict[str, Any]:
        """One figure for the home page: what has not been billed in the month last checked. Nothing until a check has run."""
        with _plain():
            yours, made = pair()
            b = made if made.any else yours
            if not b.any:
                return {}
            state = b.state()
            if state["run"] is None:
                return {}
            got = billing.view(state)["result"]
            if got["side"] == "pay":  # Home says "has not been billed", and that is not for the one who pays
                return {}
            return {"money": got["totals"]["bill"], "month_name": got["month_name"], "made_up": b is made}

    @router.post("/setting")
    def setting(body: dict[str, Any] = Depends(json_object), month: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        """The answers asked on the result: how a site is charged, what a missed shift costs, whether leave counts."""
        with _plain():
            b = book()
            keys = body.get("keys", [])
            if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys) or not all(isinstance(body.get(k, ""), str) for k in ("basis", "deduct", "leave", "days", "side")):
                raise BillingError("That could not be read.")
            undated = body.get("undated", {})
            if not isinstance(undated, dict) or not all(isinstance(v, str) for v in undated.values()):
                raise BillingError("That could not be read.")
            if undated:
                b.set_undated(undated)
            if "basis" in body:
                b.set_basis(keys, body["basis"])
            if "side" in body:
                b.set_side(body["side"])
            if "deduct" in body:
                b.set_deduct(body["deduct"])
            if "days" in body:
                b.set_days(body["days"])
            if "leave" in body:
                b.set_leave(body["leave"])
            return page(month, who)

    @router.get("/finding")
    def one(id: str, who: Person = Depends(_me)) -> dict[str, Any]:  # noqa: A002
        with _plain():
            return billing.detail(book().state(), id)

    @router.post("/answer")
    def answer(body: dict[str, Any] = Depends(json_object), month: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            if not all(isinstance(body.get(k, ""), str) for k in ("id", "answer", "reason")):
                raise BillingError("That could not be read.")
            book().answer(body.get("id", ""), body.get("answer", ""), body.get("reason", ""), who.name)
            return page(month, who)

    @router.get("/excel")
    def excel(month: str = "", who: Person = Depends(_me)) -> Response:
        with _plain():
            yours, made = pair()
            b = made if made.any else yours
            state = b.state()
            data = billing.excel(state, month, b is made)
            name = f"billing check {month or state['run'].main}{' made up' if b is made else ''}.xlsx"
            return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"content-disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @router.post("/slides")
    def slides(month: str = "", who: Person = Depends(_writer)) -> Response:
        with _plain():
            yours, made = pair()
            b = made if made.any else yours
            state = b.state()
            if state["run"] is None:
                raise BillingError("Check the month first.", 409)
            spec = billing.deck(state, month, outputs.current().brand().get("name", ""), b is made)
            with trail.job("deck", spec["meta"]["title"], who.name, [("slides", "Make the slides", "deck-engine")]), trail.step("slides"):
                data, _ = outputs.render_deck(spec)
            return Response(data, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", headers={"content-disposition": f"attachment; filename*=UTF-8''{quote(spec['meta']['title'] + '.pptx')}"})

    return router


def _deck_url() -> str:
    import os

    return os.environ.get("CREW_DECK_URL", "").strip()
