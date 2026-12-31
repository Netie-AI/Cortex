"""Run records for insight runs. SQLite for the measured slice.

Before any customer serving this moves to Postgres in the ``cortex`` schema
(DMS hard rule 4). Step outputs live in ``execution.step_journal`` in the same
file; this table holds one row per run and its final record.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from CortexOS.paths import data_path, repo_root

_lock = threading.Lock()


def default_db() -> Path:
    return data_path("engine", "insight_runs.db")


def cortex_sha() -> str:
    env = os.environ.get("CORTEX_SHA", "").strip()
    if env:
        return env
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root()),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


class RunStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or default_db()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS insight_runs (
                  run_id TEXT PRIMARY KEY,
                  question TEXT NOT NULL,
                  space_id TEXT NOT NULL,
                  status TEXT NOT NULL,
                  cortex_sha TEXT NOT NULL,
                  spawned_units TEXT NOT NULL DEFAULT '[]',
                  record_json TEXT,
                  created_at REAL NOT NULL,
                  finished_at REAL
                )
                """
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, run_id: str, question: str, space_id: str) -> None:
        with _lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO insight_runs(run_id, question, space_id, status, cortex_sha,"
                " created_at) VALUES (?, ?, ?, 'running', ?, ?)",
                (run_id, question, space_id, cortex_sha(), time.time()),
            )

    def get(self, run_id: str) -> dict[str, Any] | None:
        with _lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM insight_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["spawned_units"] = json.loads(out["spawned_units"] or "[]")
        out["record"] = json.loads(out.pop("record_json") or "null")
        return out

    def set_status(self, run_id: str, status: str) -> None:
        with _lock, self._conn() as conn:
            conn.execute("UPDATE insight_runs SET status=? WHERE run_id=?", (status, run_id))

    def set_spawned(self, run_id: str, units: list[str]) -> None:
        with _lock, self._conn() as conn:
            conn.execute(
                "UPDATE insight_runs SET spawned_units=? WHERE run_id=?",
                (json.dumps(units), run_id),
            )

    def finish(self, run_id: str, status: str, record: dict[str, Any]) -> None:
        with _lock, self._conn() as conn:
            conn.execute(
                "UPDATE insight_runs SET status=?, record_json=?, finished_at=? WHERE run_id=?",
                (status, json.dumps(record, default=str), time.time(), run_id),
            )
