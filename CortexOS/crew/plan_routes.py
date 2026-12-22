"""HTTP routes for the plan. Customer mode only, like the rest of the company app."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from CortexOS.crew import company, plan, plan_files
from CortexOS.crew.activity_routes import PERSON, customer_gate, json_object
from CortexOS.crew.company_routes import _plain_errors as _company_errors
from CortexOS.crew.plan_book import PlanBook

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain_errors() -> Iterator[None]:
    with _company_errors():
        try:
            yield
        except plan.PlanLoop as exc:
            raise HTTPException(422, {"message": str(exc), "loop": exc.ids}) from exc
        except plan.PlanError as exc:
            raise HTTPException(422, str(exc)) from exc


def _only(body: dict[str, Any], *known: str) -> None:
    extra = sorted(set(body) - set(known))
    if extra:
        raise HTTPException(422, f"There is no field named {extra[0][:60]!r} here.")


def build_plan_router(crew: CrewApp) -> APIRouter:
    """Include it after the company router, which opens the record in ``crew.settings.data_dir``."""
    router = APIRouter(prefix="/crew/schedule", dependencies=[Depends(customer_gate)])
    book = PlanBook(company.live)

    @router.get("")
    @router.get("/", include_in_schema=False)
    def view(project_id: str = "", baseline: int | None = None) -> dict[str, Any]:
        with _plain_errors():
            return book.view(project_id, baseline)

    @router.post("/what-if")
    def what_if(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        _only(body, "project_id", "changes", "adds", "start", "calendar")
        with _plain_errors():
            return book.what_if(body.get("project_id"), body.get("changes"), body.get("adds"), body.get("start"), body.get("calendar"))

    @router.post("/keep")
    def keep(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        _only(body, "project_id", "changes", "adds", "start")
        with _plain_errors():
            return book.keep(PERSON, body.get("project_id"), body.get("changes"), body.get("adds"), body.get("start"))

    @router.post("/undo")
    def undo(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return company.live.undo_many(body.get("history_ids"), PERSON)

    @router.put("/calendar")
    def calendar(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return book.set_calendar(body, PERSON)

    @router.post("/baselines", status_code=201)
    def keep_baseline(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        _only(body, "project_id", "name")
        with _plain_errors():
            return book.keep_baseline(body.get("project_id"), body.get("name"), PERSON)

    @router.delete("/baselines/{baseline_id}")
    def drop_baseline(baseline_id: int) -> dict[str, Any]:
        with _plain_errors():
            return book.drop_baseline(baseline_id, PERSON)

    @router.post("/import")
    async def bring_in(request: Request, filename: str = "", project_id: str = "") -> dict[str, Any]:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > plan_files.MAX_BYTES:
                raise HTTPException(413, f"This file is too big. The limit is {plan_files.MAX_BYTES // (1024 * 1024)} MB.")
        with _plain_errors():
            return await run_in_threadpool(book.propose_file, filename, bytes(body), project_id, PERSON)

    @router.get("/export")
    def export(project_id: str = "", format: str = "xlsx") -> Response:
        with _plain_errors():
            data, name, kind = book.export(project_id, format)
        return Response(data, media_type=kind, headers={"content-disposition": f'attachment; filename="{name}"', "x-content-type-options": "nosniff"})

    @router.get("/proposals")
    def proposals(status: str = "waiting") -> dict[str, Any]:
        return {"items": book.proposals(status)}

    @router.get("/proposals/{number}")
    def proposal(number: int) -> dict[str, Any]:
        with _plain_errors():
            return book.proposal(number)

    @router.post("/proposals/{number}/accept")
    def accept(number: int, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """``seen`` is the one that came with the proposal: the yes is for what that page showed."""
        _only(body, "seen")
        with _plain_errors():
            return book.answer(number, True, PERSON, body.get("seen"))

    @router.post("/proposals/{number}/refuse")
    def refuse(number: int) -> dict[str, Any]:
        with _plain_errors():
            return book.answer(number, False, PERSON)

    return router
