"""HTTP routes for the company outputs. Offered in customer mode only."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import activity, outputs, pointer_hands, signin
from CortexOS.crew.bots import customer_mode
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


class DeckIn(BaseModel):
    space_id: str
    title: str = Field(default="", max_length=200)
    theme: str | None = None


class WorkbookIn(BaseModel):
    space_id: str


class ForecastIn(BaseModel):
    space_id: str
    tile_id: str
    periods: int = 3
    #: The date the data runs to, when DMS does not say. It settles whether the last month is finished.
    as_of: str | None = None


class EmailIn(BaseModel):
    purpose: str
    account_id: str = ""
    facts: dict[str, Any] | None = None


class BrandIn(BaseModel):
    name: str = ""
    colors: list[str] = []
    logo: str | None = None


class ShareIn(BaseModel):
    person: str
    on: bool


def _customer_only() -> None:
    if not customer_mode():
        raise HTTPException(404, "Not found")


def _viewer() -> str:
    """Who asks. A file made in a private thread is only for the person whose thread it is."""
    from CortexOS.crew.netie_routes import person

    return person().id


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except OutputError as exc:
        raise HTTPException(exc.status, {"message": str(exc), "reasons": exc.reasons}) from exc


def build_outputs_router(crew: CrewApp, *, audit: outputs.Audit | None = None, account: outputs.Account | None = None) -> APIRouter:
    """The routes and the helper tools share the one store this makes."""
    outputs.configure(crew.settings.data_dir, audit=audit, account=account)
    service = outputs.live
    router = APIRouter(prefix="/crew/outputs", dependencies=[Depends(_customer_only)])

    # Plain functions: FastAPI runs them in threads, so a slow render does not hold the server.
    @router.post("/deck")
    def deck(body: DeckIn) -> dict[str, Any]:
        with _plain_errors():
            return service.deck(body.space_id, body.title, body.theme)

    @router.post("/workbook")
    def workbook(body: WorkbookIn) -> dict[str, Any]:
        with _plain_errors():
            return service.workbook(body.space_id)

    @router.post("/forecast")
    def forecast(body: ForecastIn) -> dict[str, Any]:
        with _plain_errors():
            return service.forecast(body.space_id, body.tile_id, body.periods, body.as_of)

    @router.post("/email-draft")
    def email_draft(body: EmailIn) -> dict[str, Any]:
        with _plain_errors():
            return service.email_draft(body.purpose, account_id=body.account_id, facts=body.facts)

    @router.get("/brand")
    def brand() -> dict[str, Any]:
        return service.brand()

    @router.put("/brand")
    def set_brand(body: BrandIn) -> dict[str, Any]:
        with _plain_errors():
            return service.set_brand(body.name, body.colors, body.logo)

    def _may_see(file_id: str) -> None:
        if not service.may_read(file_id, _viewer()):
            raise OutputError("There is no file with that id.", status=404)

    @router.get("/files")
    def files(limit: int = 200) -> list[dict[str, Any]]:
        who = _viewer()
        return service.files(limit, who) + [{k: v for k, v in f.items() if k != "owner"} for f in service.shared_to(who)]

    def _sharing(request: Request, file_id: str) -> tuple[str, list[dict[str, Any]]]:
        """The owner of a private file, and who else is here. Anyone else is told there is no such file."""
        store = getattr(request.app.state, "signin", None)
        if store is None:
            raise HTTPException(409, "Sharing with one person needs sign-in.")
        me = _viewer()
        if not service.owned_by(file_id, me):
            raise HTTPException(404, "There is no file with that id.")
        return me, [p for p in store.people() if p["id"] != me]

    @router.get("/files/{file_id}/share")
    def sharing(file_id: str, request: Request) -> dict[str, Any]:
        _, others = _sharing(request, file_id)
        given = service.shared_of(file_id)
        return {"people": [{"id": p["id"], "name": p["name"], "shared": p["id"] in given} for p in others]}

    @router.post("/files/{file_id}/share")
    def share(file_id: str, body: ShareIn, request: Request) -> dict[str, Any]:
        _, others = _sharing(request, file_id)
        if pointer_hands.seconds_left() > 0:
            raise HTTPException(409, "A helper is using a mouse and keyboard, so this press may not be yours. Press again in a moment.")
        picked = next((p for p in others if p["id"] == body.person), None)
        if picked is None:
            raise HTTPException(404, "There is nobody with that name here.")
        service.share(file_id, picked["id"], body.on)
        activity.record(signin.current().name, "share a file with" if body.on else "take a file back from", picked["name"], "ok", {"file": file_id})
        return {"ok": True}

    @router.get("/files/{file_id}")
    def file(file_id: str, show: bool = False) -> FileResponse:
        """``show`` plays a video or a sound in the page. Every other kind is always a download."""
        with _plain_errors():
            _may_see(file_id)
            found, path = service.file(file_id), service.path(file_id)
        play = show and found["kind"] in {"mp4", *outputs.SOUNDS}
        return FileResponse(
            path,
            media_type=outputs.MEDIA[found["kind"]],
            headers={"content-disposition": outputs.disposition(found["name"], show=play), "X-Content-Type-Options": "nosniff"},
        )

    @router.get("/files/{file_id}/picture")
    def picture(file_id: str, n: int = 0) -> FileResponse:
        """A slide of a deck, or a still of a video."""
        with _plain_errors():
            _may_see(file_id)
            path = service.picture(file_id, n)
        return FileResponse(path, media_type="image/jpeg", headers={"cache-control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})

    @router.get("/files/{file_id}/slides")
    def slides(file_id: str) -> dict[str, Any]:
        with _plain_errors():
            _may_see(file_id)
            return {"count": service.slide_count(file_id)}

    @router.post("/sound")
    async def sound(request: Request, filename: str = "") -> dict[str, Any]:
        """Your own music or voice for a video, as the raw body."""
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > outputs.MAX_SOUND:
                raise HTTPException(413, {"message": "Give one MP3, M4A or WAV file of at most 20 MB.", "reasons": []})
        with _plain_errors():
            return await run_in_threadpool(service.keep_sound, filename, bytes(data))

    return router
