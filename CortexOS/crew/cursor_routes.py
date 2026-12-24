"""Cursor coding jobs, for an owner. Prefix ``/crew/cursor``, customer mode only.

A path that ``signin`` does not name is an owner's. A job is started by nobody here: a helper asks,
and a person says yes in the chat (``POST /crew/confirms/{id}``).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import connections_cursor, vault_client
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.connections import ConnectionProblem
from CortexOS.crew.vault_routes import _note, _owner

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except vault_client.VaultProblem as exc:
        raise HTTPException(exc.code, str(exc)) from None
    except ConnectionProblem as exc:
        raise HTTPException(exc.code if exc.code in {403, 404, 409, 422, 429} else 502, str(exc)) from None


def build_cursor_router(crew: CrewApp) -> APIRouter:
    connections_cursor.configure(crew.settings.data_dir)
    router = APIRouter(prefix="/crew/cursor", dependencies=[Depends(customer_gate), Depends(_owner)])

    @router.get("")
    def page() -> dict[str, Any]:
        return connections_cursor.state()

    @router.post("/connect")
    def connect(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            made = connections_cursor.connect(str(body.get("key") or ""), body.get("repositories") or [])
        _note("connected", "Cursor coding jobs")
        return made

    @router.post("/forget")
    def forget() -> dict[str, Any]:
        with _plain_errors():
            made = connections_cursor.forget()
        _note("disconnected", "Cursor coding jobs")
        return made

    @router.post("/jobs/{job_id}/look")
    def look(job_id: str) -> dict[str, Any]:
        with _plain_errors():
            return connections_cursor.look(job_id)

    return router
