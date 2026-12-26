"""Today's three (``/crew/day``): the tasks each person picks for one day."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import companies, signin
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.meetings_routes import _me, _plain, _writer
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


def build_day_router(crew: CrewApp) -> APIRouter:
    """Today's three: at most three tasks a person picks for one day. Kept here so that phone and computer agree."""
    data_dir = Path(crew.settings.data_dir)
    router = APIRouter(prefix="/crew/day", dependencies=[Depends(customer_gate)])

    @contextmanager
    def db() -> Iterator[sqlite3.Connection]:
        path = companies.folder(data_dir, companies.current()) / "day.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        got = sqlite3.connect(path, timeout=20)
        try:
            with got:
                got.execute("CREATE TABLE IF NOT EXISTS three (person TEXT, day TEXT, task TEXT, at INTEGER, PRIMARY KEY (person, day, task))")
                yield got
        finally:
            got.close()

    def _day(value: Any) -> str:
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise HTTPException(422, "Send the day as YYYY-MM-DD.") from None

    def seen(who: Person, on: str) -> dict[str, Any]:
        with _plain(), db() as got:
            three = [r[0] for r in got.execute("SELECT task FROM three WHERE person = ? AND day = ? ORDER BY at", (who.id, on))]
        mine = ["", "me", *([who.name.casefold()] if signin.enabled() else [])]
        return {"day": on, "three": three, "mine": mine}

    @router.get("")
    def get(day: str, who: Person = Depends(_me)) -> dict[str, Any]:
        return seen(who, _day(day))

    @router.put("")
    def put(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        on, three = _day(body.get("day")), body.get("three")
        if not isinstance(three, list) or not all(isinstance(t, str) and len(t) < 20 for t in three):
            raise HTTPException(422, "Send 'three' as a list of task numbers.")
        three = list(dict.fromkeys(three))
        if len(three) > 3:
            raise HTTPException(422, "Three is the most for one day. Take one out first.")
        with _plain(), db() as got:
            got.execute("DELETE FROM three WHERE person = ? AND day = ?", (who.id, on))
            got.executemany("INSERT INTO three VALUES (?, ?, ?, ?)", [(who.id, on, t, i) for i, t in enumerate(three)])
        return seen(who, on)

    return router
