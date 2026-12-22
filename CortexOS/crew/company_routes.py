"""HTTP routes for the company record."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import bots, company
from CortexOS.crew.activity_routes import PERSON, customer_gate, json_object

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except company.CompanyError as exc:
        detail: Any = str(exc)
        if exc.current is not None:
            detail = {"message": str(exc), "current": exc.current}
        raise HTTPException(exc.code, detail) from exc
    except bots.BotError as exc:
        raise HTTPException(422, str(exc)) from exc


def build_company_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/company", dependencies=[Depends(customer_gate)])
    company.configure(crew.settings.data_dir)
    store = company.live

    # Fixed paths first: "/{kind}" would take them.

    @router.get("/today")
    def today(tz: str = "", me: str = "") -> dict[str, Any]:
        with _plain_errors():
            return store.today(tz=tz, me=me)

    @router.get("/history")
    def history(
        kind: str = "", record_id: str = "", before: int | None = None, limit: int = 50
    ) -> dict[str, Any]:
        with _plain_errors():
            return store.history(kind=kind, record_id=record_id, before=before, limit=limit)

    @router.post("/history/{history_id}/undo")
    def undo(history_id: int) -> dict[str, Any]:
        with _plain_errors():
            return store.undo(history_id, PERSON)

    @router.post("/import")
    def propose(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return store.propose_import(body.get("space_id"), PERSON)

    @router.get("/import/{import_id}")
    def proposal(import_id: str) -> dict[str, Any]:
        with _plain_errors():
            return store.get_import(import_id)

    @router.post("/import/{import_id}/confirm")
    def confirm(import_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return store.confirm_import(import_id, body.get("accept"), PERSON)

    @router.get("/accounts/{record_id}/story")
    def story(record_id: str) -> dict[str, Any]:
        with _plain_errors():
            return store.story(record_id)

    @router.get("/{kind}")
    def rows(
        kind: str,
        q: str = "",
        status: str = "",
        owner: str = "",
        account_id: str = "",
        deleted: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        with _plain_errors():
            return store.find(
                kind,
                q=q,
                status=status,
                owner=owner,
                account_id=account_id,
                deleted=deleted,
                limit=limit,
                offset=offset,
            )

    @router.post("/{kind}", status_code=201)
    def create(kind: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return store.create(kind, body, PERSON)

    @router.get("/{kind}/{record_id}")
    def one(kind: str, record_id: str) -> dict[str, Any]:
        with _plain_errors():
            return store.get(kind, record_id)

    @router.patch("/{kind}/{record_id}")
    def change(
        kind: str, record_id: str, body: dict[str, Any] = Depends(json_object)
    ) -> dict[str, Any]:
        fields = {k: v for k, v in body.items() if k != "version"}
        with _plain_errors():
            return store.update(kind, record_id, fields, body.get("version"), PERSON)

    @router.delete("/{kind}/{record_id}")
    def remove(kind: str, record_id: str, version: int | None = None) -> dict[str, Any]:
        with _plain_errors():
            return store.delete(kind, record_id, PERSON, version)

    return router
