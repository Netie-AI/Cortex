"""What is kept of a job: the goal, the plan, each step with its tries, the comments, and what a check said.

One file, ``jobs.db``, beside the chats. A job has a ``stage``, and every move names the stage it comes from. So of two presses
at the same moment one gets through and the other is told, whoever pressed and in whichever window. What a person reads is
worked out from this in ``jobs.py``; nothing in here decides anything.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import sqlite_columns

log = logging.getLogger(__name__)

#: Where a job is. The states of the page (``jobs.STATES``) come from this and from its steps.
PLANNING, PLAN, GOING, READY, DONE, STOPPED = "planning", "plan", "going", "ready", "done", "stopped"
#: Where a step or a try is, in the words of the page.
WAITING, WORKING, CHECKING, NEEDS_YOU, FAILED = "waiting", "working", "checking", "needs_you", "failed"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, company TEXT NOT NULL, private_to TEXT NOT NULL, room TEXT NOT NULL, chat TEXT NOT NULL,
  title TEXT NOT NULL, goal TEXT NOT NULL, about TEXT NOT NULL, mode TEXT NOT NULL, given TEXT NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, lead TEXT NOT NULL,
  stage TEXT NOT NULL, seal TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', wish TEXT NOT NULL DEFAULT '',
  part TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '', checked TEXT NOT NULL DEFAULT 'null',
  run TEXT NOT NULL DEFAULT '', started_by TEXT NOT NULL DEFAULT '', tokens INTEGER NOT NULL DEFAULT 0, busy REAL NOT NULL DEFAULT 0,
  gone INTEGER NOT NULL DEFAULT 0, made_at TEXT NOT NULL, started_at TEXT, ended_at TEXT, changed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_by_time ON jobs (company, changed_at);
CREATE INDEX IF NOT EXISTS jobs_by_chat ON jobs (chat);
CREATE TABLE IF NOT EXISTS steps (
  job TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, title TEXT NOT NULL, brief TEXT NOT NULL, out TEXT NOT NULL,
  needs TEXT NOT NULL, wave INTEGER NOT NULL, who TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', why TEXT NOT NULL DEFAULT '',
  picked INTEGER, files TEXT NOT NULL DEFAULT '[]', fresh INTEGER NOT NULL DEFAULT 1, agent TEXT NOT NULL DEFAULT '', changed INTEGER NOT NULL DEFAULT 0,
  chose TEXT NOT NULL DEFAULT '', restarts INTEGER NOT NULL DEFAULT 0, started_at TEXT, ended_at TEXT, PRIMARY KEY (job, key));
CREATE TABLE IF NOT EXISTS tries (
  job TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, who TEXT NOT NULL, agent TEXT NOT NULL, state TEXT NOT NULL, way TEXT NOT NULL DEFAULT '',
  words TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]', checked TEXT NOT NULL DEFAULT 'null', started_at TEXT, ended_at TEXT,
  PRIMARY KEY (job, key, n));
CREATE TABLE IF NOT EXISTS notes (
  id TEXT PRIMARY KEY, job TEXT NOT NULL, step TEXT NOT NULL, file TEXT NOT NULL, place TEXT NOT NULL, text TEXT NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, at TEXT NOT NULL, told INTEGER NOT NULL DEFAULT 0, done INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS notes_by_job ON notes (job, at);
"""
#: So long may somebody else hold the file while it is opened.
OPEN_S = 3.0
#: Columns that hold JSON.
_JSON = frozenset({"given", "lead", "checked", "needs", "who", "files"})


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _read(raw: str) -> Any:
    """Most of what is kept is empty, and a board of many jobs reads it thousands of times."""
    return [] if raw == "[]" else None if raw == "null" else json.loads(raw)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {k: _read(row[k]) if k in _JSON else row[k] for k in row.keys()}  # noqa: SIM118 - a Row is no mapping


def _sets(what: Mapping[str, Any]) -> tuple[str, list[Any]]:
    values = [json.dumps(v, ensure_ascii=False) if k in _JSON else v for k, v in what.items()]
    return ", ".join(f"{k} = ?" for k in what), values


class JobStore:
    """The file is opened when somebody first needs it, not when the app starts, so one that is damaged or in use closes Jobs and nothing
    else. Whoever comes next tries again. A file of an earlier version gets what it lacks."""

    def __init__(self, path: Path) -> None:
        self.path, self._ready, self._first = path, False, threading.Lock()

    def usable(self) -> bool:
        """Whether there is a file to work with."""
        try:
            self._prepare()
        except sqlite3.Error:
            return False
        return True

    def _prepare(self) -> None:
        with self._first:
            if self._ready:
                return
            until = time.monotonic() + OPEN_S
            while not self._ready:
                try:
                    self._open()
                    self._ready = True
                except sqlite3.OperationalError as exc:
                    busy = (getattr(exc, "sqlite_errorcode", 0) or 0) & 0xFF in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
                    if not busy or time.monotonic() > until:
                        raise
                    time.sleep(0.03)

    def _open(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise sqlite3.OperationalError(str(exc)) from exc
        db = sqlite3.connect(self.path, timeout=OPEN_S, isolation_level=None)
        try:
            # Reading the mode needs no lock. Changing it does, and says "locked" at once when somebody else is opening the file too.
            if str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                db.execute("PRAGMA journal_mode = WAL")
            if added := sqlite_columns.grow(db, _SCHEMA):
                log.info("jobs: a file of an earlier version now has %s", ", ".join(added))
            db.executescript(_SCHEMA)
            for table in ("jobs", "steps", "tries", "notes"):  # a file can open and still be broken further in
                db.execute(f"SELECT * FROM {table} LIMIT 1").fetchone()  # noqa: S608 - the names stand above
        finally:
            db.close()

    @contextmanager
    def db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """One connection for each use. ``write`` holds the file from the first look to the last word."""
        self._prepare()
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous = NORMAL")
            if write:
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if write:
                    db.execute("ROLLBACK")
                raise
            if write:
                db.execute("COMMIT")
        except sqlite3.DatabaseError:
            self._ready = False  # somebody may have put another file there. It is looked at anew before the next use
            raise
        finally:
            db.close()

    # -- a job -------------------------------------------------------------------------------

    def add(self, **job: Any) -> None:
        job = {"made_at": now(), "changed_at": now(), **job}
        names, values = _sets(job)
        with self.db(write=True) as db:
            db.execute(f"INSERT INTO jobs ({', '.join(job)}) VALUES ({', '.join('?' * len(job))})", values)  # noqa: S608 - our own column names

    def job(self, job_id: str) -> dict[str, Any] | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (str(job_id),)).fetchone()
        return _row(row) if row else None

    def jobs(self, company: str, me: str, *, chat: str = "", limit: int = 500) -> list[dict[str, Any]]:
        """The newest first: the company's, and those of ``me``'s own private threads."""
        where, args = "gone = 0 AND company IN ('', ?) AND private_to IN ('', ?)", [company, me]
        if chat:
            where, args = where + " AND chat = ?", [*args, chat]
        with self.db() as db:
            return [_row(r) for r in db.execute(f"SELECT * FROM jobs WHERE {where} ORDER BY changed_at DESC, rowid DESC LIMIT ?", (*args, limit))]  # noqa: S608 - fixed words only

    def at(self, *stages: str) -> list[dict[str, Any]]:
        """Every job in one of these stages, whoever it belongs to: for the code that leads them, never for a page."""
        with self.db() as db:
            return [_row(r) for r in db.execute(f"SELECT * FROM jobs WHERE gone = 0 AND stage IN ({', '.join('?' * len(stages))}) ORDER BY made_at, rowid", stages)]  # noqa: S608 - only question marks

    def in_room(self, room: str) -> dict[str, Any] | None:
        """The job that this room belongs to."""
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE room = ?", (room,)).fetchone()
        return _row(row) if row else None

    def set(self, job_id: str, **what: Any) -> None:
        names, values = _sets({"changed_at": now(), **what})
        with self.db(write=True) as db:
            db.execute(f"UPDATE jobs SET {names} WHERE id = ?", (*values, job_id))  # noqa: S608 - our own column names

    def move(self, job_id: str, frm: Iterable[str], to: str, *, seal: str | None = None, at: str | None = None, **what: Any) -> bool:
        """From one of the stages ``frm`` to ``to``. False when it is in none of them any more, when ``seal`` is not the plan it has,
        or when its work is not ``at`` this part. A job that goes on begins with its steps."""
        stages = list(frm)
        names, values = _sets({"changed_at": now(), "stage": to, "part": "steps" if to == GOING else "", **what})
        where, args = f"id = ? AND stage IN ({', '.join('?' * len(stages))})", [job_id, *stages]
        if seal is not None:
            where, args = where + " AND seal = ?", [*args, seal]
        if at is not None:
            where, args = where + " AND part = ?", [*args, at]
        with self.db(write=True) as db:
            return db.execute(f"UPDATE jobs SET {names} WHERE {where}", (*values, *args)).rowcount == 1  # noqa: S608 - our own column names

    def add_up(self, job_id: str, *, tokens: int = 0, busy: float = 0.0) -> None:
        with self.db(write=True) as db:
            db.execute("UPDATE jobs SET tokens = tokens + ?, busy = busy + ? WHERE id = ?", (int(tokens), float(busy), job_id))

    # -- its plan --------------------------------------------------------------------------------

    def plan(self, job_id: str, steps: list[dict[str, Any]], *, frm: str, seen: str | None = None, **what: Any) -> bool:
        """Put this plan in the place of the one that is there. ``seen``: the seal of the plan that was on the screen."""
        names, values = _sets({"changed_at": now(), "stage": PLAN, **what})
        with self.db(write=True) as db:
            row = db.execute("SELECT stage, seal FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None or row["stage"] != frm or (seen is not None and row["seal"] != seen):
                return False
            db.execute(f"UPDATE jobs SET {names} WHERE id = ?", (*values, job_id))  # noqa: S608 - our own column names
            db.execute("DELETE FROM steps WHERE job = ?", (job_id,))
            for n, step in enumerate(steps):
                one = {"job": job_id, "n": n, **{k: step[k] for k in ("key", "title", "brief", "out", "needs", "wave", "who")}}
                _names, vals = _sets(one)
                db.execute(f"INSERT INTO steps ({', '.join(one)}) VALUES ({', '.join('?' * len(one))})", vals)  # noqa: S608 - our own column names
        return True

    # -- its steps and tries ------------------------------------------------------------------------

    def steps(self, job_id: str) -> list[dict[str, Any]]:
        return self.steps_of([job_id]).get(job_id, [])

    def _of_many(self, sql: str, ids: list[str]) -> list[sqlite3.Row]:
        """``sql`` with its one ``{}`` standing for the ids of many jobs, in as few looks as the database allows."""
        with self.db() as db:
            return [r for n in range(0, len(ids), 400) for r in db.execute(sql.format(", ".join("?" * len(ids[n : n + 400]))), ids[n : n + 400])]

    def steps_of(self, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """The steps of many jobs in one look."""
        out: dict[str, list[dict[str, Any]]] = {i: [] for i in ids}
        for r in self._of_many("SELECT * FROM steps WHERE job IN ({}) ORDER BY job, n", ids):
            out[r["job"]].append(_row(r))
        return out

    def hands(self, ids: list[str]) -> list[tuple[str, str, str]]:
        """(job, step, helper) of every try of many jobs."""
        return [(r["job"], r["key"], r["agent"]) for r in self._of_many("SELECT DISTINCT job, key, agent FROM tries WHERE job IN ({}) AND agent != ''", ids)]

    def step(self, job_id: str, key: str) -> dict[str, Any] | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM steps WHERE job = ? AND key = ?", (job_id, str(key))).fetchone()
        return _row(row) if row else None

    def set_step(self, job_id: str, key: str, *, frm: Iterable[str] | None = None, **what: Any) -> bool:
        """``frm``: only while the step is in one of these states. False when it was not."""
        names, values = _sets(what)
        where, args = "job = ? AND key = ?", [job_id, key]
        if frm is not None:
            states = list(frm)
            where, args = where + f" AND state IN ({', '.join('?' * len(states))})", [*args, *states]
        with self.db(write=True) as db:
            hit = db.execute(f"UPDATE steps SET {names} WHERE {where}", (*values, *args)).rowcount == 1  # noqa: S608 - our own column names
            if hit:
                db.execute("UPDATE jobs SET changed_at = ? WHERE id = ?", (now(), job_id))
        return hit

    def tries(self, job_id: str) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        with self.db() as db:
            for r in db.execute("SELECT * FROM tries WHERE job = ? ORDER BY key, n", (job_id,)):
                out.setdefault(r["key"], []).append(_row(r))
        return out

    def open_try(self, job_id: str, key: str, who: Mapping[str, Any], agent: str, way: str = "") -> int:
        with self.db(write=True) as db:
            n = int(db.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM tries WHERE job = ? AND key = ?", (job_id, key)).fetchone()[0])
            db.execute(
                "INSERT INTO tries (job, key, n, who, agent, state, way, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, key, n, json.dumps(dict(who), ensure_ascii=False), agent, WORKING, way, now()),
            )
        return n

    def set_try(self, job_id: str, key: str, n: int, **what: Any) -> None:
        names, values = _sets(what)
        with self.db(write=True) as db:
            db.execute(f"UPDATE tries SET {names} WHERE job = ? AND key = ? AND n = ?", (*values, job_id, key, n))  # noqa: S608 - our own column names

    # -- comments ------------------------------------------------------------------------------------

    def notes(self, job_id: str) -> list[dict[str, Any]]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM notes WHERE job = ? ORDER BY at, rowid", (job_id,))]

    def add_notes(self, job_id: str, notes: list[dict[str, str]], by_id: str, by_name: str) -> None:
        with self.db(write=True) as db:
            for one in notes:
                db.execute(
                    "INSERT INTO notes (id, job, step, file, place, text, by_id, by_name, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_id(), job_id, one["step"], one["file"], one["where"], one["text"], by_id, by_name, now()),
                )

    def open_notes(self, job_id: str, step: str) -> list[dict[str, Any]]:
        return [n for n in self.notes(job_id) if n["step"] == step and not n["done"]]

    def mark_notes(self, ids: Iterable[str], column: str) -> None:
        """``told``: a helper has them. ``done``: what came of them was checked."""
        with self.db(write=True) as db:
            db.executemany(f"UPDATE notes SET {'done' if column == 'done' else 'told'} = 1 WHERE id = ?", [(i,) for i in ids])  # noqa: S608 - one of two fixed words
