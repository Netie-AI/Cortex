"""HTTP routes for part A of the company app: gather files, clean them, load them."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from CortexOS.crew import gather, gather_services
from CortexOS.crew.bots import customer_mode

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

T = TypeVar("T")


class StartIn(BaseModel):
    company: str = ""


class PageIn(BaseModel):
    url: str = ""


class AnswerIn(BaseModel):
    source_id: str
    table: str
    column: str
    day_first: bool


class LoadIn(BaseModel):
    accept_guesses: bool = False


class RefreshIn(BaseModel):
    accept_smaller: bool = False


def _customers_only() -> None:
    if not customer_mode():
        raise HTTPException(404, "Not Found")


async def _do(work: Callable[..., T], *args: Any) -> T:
    try:
        return await asyncio.to_thread(work, *args)
    except gather.GatherError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


def build_gather_router(
    crew: CrewApp, store: gather.GatherStore | None = None, audit: gather.Audit | None = None
) -> APIRouter:
    """Pass ``store`` to share it with the helpers' tools, ``audit`` to use part C's ``record``.

    ``store`` keeps the Crew root; ``gather.db`` is the open company's file on each request.
    """
    data = store or gather.GatherStore(crew.settings.data_dir, audit)
    router = APIRouter(prefix="/crew/gather", dependencies=[Depends(_customers_only)])

    @router.get("")
    async def setups() -> list[dict[str, str]]:
        return await _do(data.setups)

    @router.post("/start")
    async def start(body: StartIn) -> dict[str, str]:
        return await _do(data.start, body.company)

    @router.post("/{setup_id}/file")
    async def add_file(setup_id: str, request: Request, filename: str = "") -> dict[str, Any]:
        await _do(data._setup, setup_id)  # an unknown setup is refused before any upload is read
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > gather.MAX_UPLOAD:
                raise HTTPException(413, f"This file is too big. The limit is {gather.MAX_UPLOAD // (1024 * 1024)} MB.")
        return await _do(data.add_file, setup_id, filename, bytes(body))

    @router.post("/{setup_id}/page")
    async def add_page(setup_id: str, body: PageIn) -> dict[str, Any]:
        return await _do(data.add_page, setup_id, body.url)

    @router.get("/{setup_id}")
    async def status(setup_id: str) -> dict[str, Any]:
        return await _do(data.status, setup_id)

    @router.get("/{setup_id}/search")
    async def search(setup_id: str, q: str = "") -> list[dict[str, Any]]:
        return await _do(data.search, setup_id, q)

    @router.post("/{setup_id}/answer")
    async def answer(setup_id: str, body: AnswerIn) -> dict[str, Any]:
        return await _do(data.answer, setup_id, body.source_id, body.table, body.column, body.day_first)

    @router.delete("/{setup_id}/source/{source_id}")
    async def remove(setup_id: str, source_id: str) -> dict[str, Any]:
        return await _do(data.remove, setup_id, source_id)

    @router.post("/{setup_id}/load")
    async def load(setup_id: str, body: LoadIn | None = None) -> dict[str, Any]:
        return await _do(data.load, setup_id, bool(body and body.accept_guesses))

    @router.post("/{setup_id}/refresh")
    async def refresh(setup_id: str, body: RefreshIn | None = None) -> dict[str, Any]:
        """Read the kept online services again. ``status`` "ask" means nothing was changed yet."""
        return await _do(gather_services.refresh, data, setup_id, bool(body and body.accept_smaller))

    @router.delete("/{setup_id}/service/{service_id}")
    async def forget(setup_id: str, service_id: str) -> dict[str, Any]:
        return await _do(gather_services.forget, data, setup_id, service_id)

    return router
