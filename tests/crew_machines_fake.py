"""A plant behind a stand-in for DMS: its six views, held in a list that a test can change, or read from a real plant database.

``Plant.answer`` takes the SQL that Crew sends and gives what DMS gives: rows, or its refusals. It knows only the shape of question
that Crew asks, so a question of another shape fails a test here before it fails at a customer.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from CortexOS.crew.machines_sample import MadeUp

UTC = timezone.utc
VIEWS = ("machines_now", "machine_signals", "machine_stops", "machine_states", "machine_days", "machine_today")
_SQL = re.compile(r"SELECT \* FROM (?:(\w+)\.)?(\w+)(?: WHERE machine_id = '([a-z0-9_-]+)')?(?: ORDER BY \w+(?: DESC)?)? LIMIT \d+")


class Plant:
    """Machines that are the company's own, as far as Crew can tell. ``change`` may alter the rows of a view on the way out."""

    def __init__(self, clock: Callable[[], datetime] | None = None, dsn: str = "") -> None:
        self.clock, self.dsn = clock or (lambda: datetime.now(UTC)), dsn
        self.world = MadeUp(self.clock())
        self.change: Callable[[str, list[dict[str, Any]]], list[dict[str, Any]]] = lambda _view, rows: rows
        self.asked: list[str] = []
        self.down = self.none = False
        self.frozen: datetime | None = None  # a copy: everything is as it was then

    def answer(self, sql: str) -> tuple[int, dict[str, Any]]:
        self.asked.append(sql)
        m = _SQL.fullmatch(sql)
        assert m, f"Crew asked DMS something new: {sql}"
        if self.none:
            return 400, {"detail": f"ungranted: {m[2]}"}
        if self.down:
            return 400, {"detail": "source_unreachable: network"}
        assert m[2] in VIEWS
        if self.dsn:
            return 200, {"rows": self._real(sql), "truncated": False}
        rows = [{**r, "made_up": False} if m[2] == "machines_now" else r for r in self.world.rows(m[2], self.frozen or self.clock(), m[3] or "")]
        for r in rows:
            if m[2] == "machines_now":
                r["site"] = "Mill"
        return 200, {"rows": self.change(m[2], rows), "truncated": False}

    def _real(self, sql: str) -> list[dict[str, Any]]:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(self.dsn, row_factory=dict_row) as db:
            rows = db.execute(re.sub(r"FROM (?:\w+\.)?(\w+)", r"FROM plant.\1", sql, count=1)).fetchall()
        return [{k: v.isoformat() if hasattr(v, "isoformat") else float(v) if type(v).__name__ == "Decimal" else v for k, v in r.items()} for r in rows]

    def older(self, by: timedelta, only: str = "") -> None:
        """Every reading of a machine, or of all, is this much older than it should be: the line is dead."""

        def change(view: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for r in rows:
                if view in {"machines_now", "machine_signals"} and (not only or r["machine_id"] == only):
                    for k in ("last_reading_at", "read_at", *(("site_reading_at", "site_arrived_at") if not only else ())):
                        if r.get(k):
                            r[k] = (datetime.fromisoformat(r[k]) - by).isoformat()
                elif view == "machine_states" and r["still"] and (not only or r["machine_id"] == only):
                    r["to_at"] = (datetime.fromisoformat(r["to_at"]) - by).isoformat()
            return rows

        self.change = change
