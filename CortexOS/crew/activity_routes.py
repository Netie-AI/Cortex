"""HTTP routes for the activity list and what the AI calls used."""

from __future__ import annotations

import json
from collections.abc import Callable, Coroutine, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from CortexOS.crew import activity, bots

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

MAX_BODY = 256 * 1024
PERSON = "person"


def customer_gate(request: Request) -> None:
    """Customer mode only, and never on behalf of another website open in the browser."""
    if not bots.customer_mode():
        raise HTTPException(404, "Not Found")
    if request.headers.get("sec-fetch-site", "") == "cross-site":
        raise HTTPException(403, "Another website asked for this, so it was refused.")


async def json_object(request: Request) -> dict[str, Any]:
    """The request's JSON object. Its size is bounded, and it must say that it is JSON."""
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            raise HTTPException(413, "That is too much at once.")
    if not raw:
        return {}
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/json":
        raise HTTPException(415, "Please send JSON.")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "That is not JSON we can read.") from exc
    if not isinstance(body, dict):
        raise HTTPException(422, "Please send one JSON object.")
    return body


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except (activity.ActivityError, bots.BotError) as exc:
        raise HTTPException(422, str(exc)) from exc


def build_activity_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/activity", dependencies=[Depends(customer_gate)])
    activity.configure(crew.settings.data_dir)

    def log() -> activity.ActivityLog:
        return activity.default_log()

    @router.get("")
    @router.get("/", include_in_schema=False)
    def lines(
        who: str = "", since: str = "", before: int | None = None, limit: int = 100
    ) -> dict[str, Any]:
        with _plain_errors():
            return log().lines(who=who, since=since, before=before, limit=limit)

    @router.get("/verify")
    def verify() -> dict[str, Any]:
        return log().verify()

    @router.get("/cost")
    def cost(days: int = 30, tz: str = "") -> dict[str, Any]:
        with _plain_errors():
            return log().cost(crew.store, days=days, tz=tz)

    @router.get("/price")
    def price() -> dict[str, Any]:
        return log().prices()

    @router.put("/price")
    def set_price(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        known = {"currency", "in_per_million", "out_per_million", "model"}
        extra = sorted(set(body) - known)
        if extra:
            raise HTTPException(422, f"There is no field named {extra[0][:60]!r} here.")
        with _plain_errors():
            out = log().set_price(
                currency=body.get("currency"),
                in_per_million=body.get("in_per_million"),
                out_per_million=body.get("out_per_million"),
                model=body.get("model") or activity.ANY_MODEL,
            )
            log().record(PERSON, "set price", str(body.get("model") or "all models"))
        return out

    @router.delete("/price")
    def clear_price() -> dict[str, Any]:
        with _plain_errors():
            out = log().clear_prices()
            log().record(PERSON, "clear price", "all models")
        return out

    return router



def json_with_words(*names: str) -> Callable[[Request], Coroutine[Any, Any, dict[str, Any]]]:
    """``json_object``, where these say one word or number each. A list or an object in their place is the mistake of whoever sent it, not a crash here."""

    async def read(request: Request) -> dict[str, Any]:
        body = await json_object(request)
        for one in [body, *(x for v in body.values() if isinstance(v, list) for x in v[:200] if isinstance(x, Mapping))]:
            if odd := next((n for n in names if isinstance(one.get(n), list | dict)), ""):
                raise HTTPException(422, f"'{odd}' must be one word.")
        return body

    return read
