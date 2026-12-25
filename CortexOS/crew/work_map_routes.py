"""HTTP routes for the work map, mounted under /crew. The rules live in work_map.py.

``viewer`` says who is looking. Crew has no sign-in of its own, so it is the
calling page's word, not a lock: anything but ``self`` sees only shared maps
and can change nothing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from CortexOS.crew.work_map import MAX_IMPORT, WorkMap, WorkMapError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


class ConsentIn(BaseModel):
    name: str | None = None
    seen_by: str | None = None
    purpose: str | None = None
    start: str | None = None
    end: str | None = None
    folders: list[str] | None = None
    excluded: list[str] | None = None
    work_apps: list[str] | None = None
    work_sites: list[str] | None = None
    tz: str | None = None
    agreed: bool = False


class PersonPatch(BaseModel):
    paused: bool | None = None
    share: bool | None = None
    excluded: list[str] | None = None
    work_apps: list[str] | None = None
    work_sites: list[str] | None = None


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except WorkMapError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _only_self(viewer: str) -> None:
    if viewer != "self":
        raise HTTPException(403, "Only the person themselves can do this.")


def build_work_map_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/work-map")
    book = WorkMap(crew.settings.data_dir / "work_map.db")

    @router.post("/people")
    def add_person(body: ConsentIn) -> dict[str, Any]:
        with _plain_errors():
            return book.add_person(body.model_dump())

    @router.get("/people")
    def people(viewer: str = "self") -> list[dict[str, Any]]:
        return book.people(viewer)

    @router.patch("/people/{person_id}")
    def patch_person(person_id: str, body: PersonPatch, viewer: str = "self") -> dict[str, Any]:
        _only_self(viewer)
        with _plain_errors():
            return book.update_person(person_id, body.model_dump())

    @router.delete("/people/{person_id}")
    def delete_person(person_id: str, viewer: str = "self") -> dict[str, Any]:
        _only_self(viewer)
        with _plain_errors():
            return book.delete_person(person_id)

    @router.post("/people/{person_id}/import")
    async def import_data(
        person_id: str, request: Request, kind: str = "", viewer: str = "self"
    ) -> dict[str, Any]:
        _only_self(viewer)
        with _plain_errors():
            await asyncio.to_thread(book.check_import, person_id, kind)
            body = bytearray()
            async for chunk in request.stream():
                body += chunk
                if len(body) > MAX_IMPORT:
                    raise WorkMapError("This file is too big. The limit is 50 MB.", 413)
            return await asyncio.to_thread(book.import_data, person_id, kind, bytes(body))

    @router.get("/people/{person_id}/rows")
    def rows(
        person_id: str, limit: int = 100, offset: int = 0, viewer: str = "self"
    ) -> dict[str, Any]:
        with _plain_errors():
            return book.rows(person_id, limit, offset, viewer)

    @router.get("/people/{person_id}/map")
    def work_map(person_id: str, viewer: str = "self") -> dict[str, Any]:
        with _plain_errors():
            return book.map(person_id, viewer)

    @router.get("/people/{person_id}/jobs")
    def jobs(person_id: str, viewer: str = "self") -> dict[str, Any]:
        with _plain_errors():
            return book.jobs(person_id, viewer)

    @router.post("/people/{person_id}/jobs/{job_id}/hand-over")
    def hand_over(person_id: str, job_id: str, viewer: str = "self") -> dict[str, Any]:
        """A draft helper for the caller to create or throw away. Creates nothing."""
        with _plain_errors():
            return book.hand_over(person_id, job_id, viewer)

    return router
