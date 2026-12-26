"""The "Your data" page: /crew/data. An owner's alone, checked at the gate and again here."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from CortexOS.crew import day, signin, yourdata
from CortexOS.crew.netie_brain import ALONE


class Typed(BaseModel):
    name: str = ""


def _owner_only() -> None:
    here = signin.current()
    if signin.enabled() and (here is None or here.role != signin.OWNER):
        raise HTTPException(403, "Only an owner can see and take out the data.")


def build_data_router(data_dir: Path, audit: Callable[..., None]) -> APIRouter:
    """``data_dir`` is the Crew root (people, chats). Company stores such as billing are
    resolved on each request from the open company, not captured here."""
    router = APIRouter(prefix="/crew/data", dependencies=[Depends(_owner_only)])

    def everybody() -> list[dict[str, Any]]:
        return signin.SigninStore(data_dir).everybody() if signin.enabled() else []

    def me() -> str:
        here = signin.current()
        return here.id if signin.enabled() and here else ALONE

    def who() -> str:
        here = signin.current()
        return here.name if here else "person"

    def person(person_id: str) -> dict[str, Any]:
        for one in everybody():
            if one["id"] == person_id:
                return one
        raise HTTPException(404, "That person is not here any more.")

    def zipped(fill: Callable[[Any], Any], name: str) -> FileResponse:
        handle, path = tempfile.mkstemp(prefix="crew-export-", suffix=".zip")  # readable by us alone
        try:
            with os.fdopen(handle, "wb") as target:
                fill(target)
        except BaseException:
            os.unlink(path)
            raise
        return FileResponse(
            path, media_type="application/zip", filename=name,
            headers={"Cache-Control": "no-store"}, background=BackgroundTask(os.unlink, path),
        )

    @router.get("")
    def summary() -> dict[str, Any]:
        return yourdata.summary(data_dir, everybody())

    @router.get("/export")
    def export() -> FileResponse:
        audit(who(), "exported all data", "your data", "ok")
        return zipped(lambda t: yourdata.export_all(data_dir, me(), everybody(), t), f"your-data-{day.today().isoformat()}.zip")

    @router.get("/people/{person_id}")
    def preview(person_id: str) -> dict[str, Any]:
        return yourdata.preview(data_dir, person(person_id), everybody())

    @router.get("/people/{person_id}/export")
    def export_one(person_id: str) -> FileResponse:
        one = person(person_id)
        audit(who(), "exported a person's data", one["name"], "ok")
        return zipped(lambda t: yourdata.export_person(data_dir, one, me(), t), f"person-{person_id[:6]}-{day.today().isoformat()}.zip")

    @router.post("/people/{person_id}/delete")
    def delete(person_id: str, body: Typed) -> dict[str, Any]:
        one = person(person_id)
        if person_id == me():
            raise HTTPException(422, "You cannot delete yourself. Another owner can do it.")
        if body.name.strip() != str(one["name"]).strip():
            raise HTTPException(422, "Type the name exactly as it is shown, then press delete.")
        try:
            yourdata.erase(data_dir, signin.SigninStore(data_dir), person_id)
        except signin.SigninError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        # the old name is not written here: the log cannot be edited later
        audit(who(), "deleted a person", f"person {person_id[:4]}", "ok")
        return {"ok": True}

    return router
