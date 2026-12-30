"""The true state of a job: who has it, each step, and what came out.

A trail is written only by the code that does the step, at the moment it does it. No model writes
here and no text from a model is kept here. So "has it reached the slides?" is answered from what ran.

    with trail.job("deck", "Board pack", who, [("figures", "Read the figures", "DMS"), ...]):
        with trail.step("figures"):
            ...

A step that raises is "failed". A step whose process is gone is "unknown": nobody can say how far it
got, so nobody does. It never stays "working": a running step leaves a sign of life every few seconds.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import signin
from CortexOS.crew.outputs_figures import OutputError, clean

log = logging.getLogger(__name__)

WAITING, WORKING, CHECKING, DONE, FAILED = "waiting", "working", "checking", "done", "failed"
NEEDS_YOU, STOPPED, UNKNOWN = "needs_you", "stopped", "unknown"
RUNNING = frozenset({WORKING, CHECKING})
OPEN = RUNNING | {WAITING, NEEDS_YOU}
STATES = OPEN | {DONE, FAILED, STOPPED, UNKNOWN}
#: What the person is told about each engine. A step names the one that really did it.
ENGINES = {
    "DMS": "your company data",
    "deck-engine": "the slide maker",
    "video": "the video maker",
    "web": "the internet",
    "mail draft": "the email draft",
    "workbook": "the workbook maker",
    "forecast": "the forecast",
    "you": "you",
}
BEAT_S = 4.0
#: A running step with no sign of life for this long has lost its process.
GONE_S = 20.0
LOST = "Netie stopped while this was running, so it is not known how far it got. Try it again."
BROKE = "It broke off. Try it again."
#: This running program. A new one gets a new name, so it never takes an old step for its own.
ME = uuid.uuid4().hex

Heard = Callable[[dict[str, Any]], None]
_heard: list[Heard] = []
_live: dict[tuple[str, str, str], Path] = {}
_live_lock = threading.Lock()
_beating = False

_job: ContextVar[Job | None] = ContextVar("trail_job", default=None)
_step: ContextVar[Step | None] = ContextVar("trail_step", default=None)
_room: ContextVar[str] = ContextVar("trail_room", default="")

_TABLES = """
CREATE TABLE IF NOT EXISTS trails (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL, room TEXT NOT NULL,
  made_at REAL NOT NULL, changed_at REAL NOT NULL, stopped INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, body TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS trails_by_time ON trails (changed_at);
CREATE INDEX IF NOT EXISTS trails_by_room ON trails (room, changed_at);
CREATE TABLE IF NOT EXISTS steps (
  trail TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, title TEXT NOT NULL, engine TEXT NOT NULL, who TEXT NOT NULL,
  state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', started_at REAL, ended_at REAL, reached_at REAL, tries INTEGER NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0, whole INTEGER NOT NULL DEFAULT 0, came TEXT NOT NULL DEFAULT '[]', owner TEXT NOT NULL DEFAULT '', beat REAL,
  PRIMARY KEY (trail, key));
CREATE TABLE IF NOT EXISTS moves (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, trail TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, who TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS moves_by_trail ON moves (trail, seq);
"""


def doer(who: str) -> str:
    """Who has a step. What a person asks for by a button is done by Netie, not by the person."""
    return "Netie" if who in {"", "person"} else who


def _iso(at: float | None) -> str | None:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds") if at else None


def on_change(heard: Heard) -> Callable[[], None]:
    """``heard`` is told ``{id, room, state}`` after each write. Gives back how to stop."""
    _heard.append(heard)
    return lambda: _heard.remove(heard) if heard in _heard else None


@contextmanager
def in_room(room: str) -> Iterator[None]:
    """Jobs started inside belong to this chat, so the chat can show them."""
    token = _room.set(str(room or ""))
    try:
        yield
    finally:
        _room.reset(token)


class Trails:
    """The trails of one company, in its own folder."""

    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / "trail.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(_TABLES)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # -- writing ---------------------------------------------------------------
    def open(self, kind: str, title: str, who: str, steps: Iterable[tuple[str, str, str]], *, room: str | None = None, body: Mapping[str, Any] | None = None) -> str:
        trail, now = uuid.uuid4().hex, time.time()
        with self.db() as db:
            db.execute(
                "INSERT INTO trails (id, kind, title, who, room, made_at, changed_at, state, body) VALUES (?,?,?,?,?,?,?,?,?)",
                (trail, kind, clean(title, 120) or "A job", signin.named(who), _room.get() if room is None else room, now, now, WAITING, json.dumps(body or {})),
            )
            for n, (key, name, engine) in enumerate(steps):
                db.execute("INSERT INTO steps (trail, key, n, title, engine, who, state) VALUES (?,?,?,?,?,?,?)", (trail, key, n, name, engine, "you" if engine == "you" else doer(who), WAITING))
        self._tell(trail)
        return trail

    def _tell(self, trail: str) -> None:
        with self.db() as db:
            row = db.execute("SELECT room, stopped FROM trails WHERE id = ?", (trail,)).fetchone()
            if row is None:
                return
            states = [r["state"] for r in db.execute("SELECT state FROM steps WHERE trail = ? ORDER BY n", (trail,))]
            state = whole_state(states, bool(row["stopped"]))
            db.execute("UPDATE trails SET state = ?, changed_at = ? WHERE id = ?", (state, time.time(), trail))
        for heard in list(_heard):
            try:
                heard({"id": trail, "room": row["room"], "state": state})
            except Exception:  # noqa: BLE001 - a page that cannot be told reads again by itself
                log.exception("trail: a listener failed")

    def move(self, trail: str, key: str, state: str, *, note: str = "", who: str | None = None, **more: Any) -> None:
        """Write what just happened to a step."""
        assert state in STATES
        now = time.time()
        sets: dict[str, Any] = {"state": state, "note": clean(note, 400), **more}
        if who is not None:
            sets["who"] = who
        with self.db() as db:
            names = ", ".join(f"{k} = ?" for k in sets)
            done = db.execute(f"UPDATE steps SET {names} WHERE trail = ? AND key = ?", (*sets.values(), trail, key))  # noqa: S608 - our own column names
            if done.rowcount:
                has = db.execute("SELECT who FROM steps WHERE trail = ? AND key = ?", (trail, key)).fetchone()["who"]
                db.execute("INSERT INTO moves (trail, key, at, who, state, note) VALUES (?,?,?,?,?,?)", (trail, key, now, has, state, clean(note, 400)))
        self._tell(trail)

    def add_step(self, trail: str, key: str, title: str, engine: str, who: str) -> None:
        with self.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO steps (trail, key, n, title, engine, who, state) VALUES (?,?,(SELECT COALESCE(MAX(n), -1) + 1 FROM steps WHERE trail = ?),?,?,?,?)",
                (trail, key, trail, title, engine, who, WAITING),
            )

    def body(self, trail: str) -> dict[str, Any]:
        with self.db() as db:
            row = db.execute("SELECT body FROM trails WHERE id = ?", (trail,)).fetchone()
        return json.loads(row["body"]) if row else {}

    def keep(self, trail: str, **what: Any) -> None:
        """Put facts of the job beside it. One writer at a time, so two never lose each other's."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM trails WHERE id = ?", (trail,)).fetchone()
            if row:
                db.execute("UPDATE trails SET body = ? WHERE id = ?", (json.dumps({**json.loads(row["body"]), **what}), trail))

    def rename(self, trail: str, title: str) -> None:
        with self.db() as db:
            db.execute("UPDATE trails SET title = ? WHERE id = ?", (clean(title, 120), trail))

    def stop(self, trail: str, stopped: bool = True) -> None:
        with self.db() as db:
            db.execute("UPDATE trails SET stopped = ? WHERE id = ?", (int(stopped), trail))
        self._tell(trail)

    def is_stopped(self, trail: str) -> bool:
        with self.db() as db:
            row = db.execute("SELECT stopped FROM trails WHERE id = ?", (trail,)).fetchone()
        return bool(row and row["stopped"])

    # -- reading ---------------------------------------------------------------
    def settle(self) -> None:
        """Say "not known" for each running step whose program is gone."""
        with self.db() as db:
            rows = db.execute("SELECT trail, key, owner, beat FROM steps WHERE state IN ('working', 'checking')").fetchall()
        with _live_lock:
            mine = set(_live)
        now = time.time()
        for r in rows:
            if r["owner"] == ME and any(k[0] == r["trail"] and k[1] == r["key"] for k in mine):
                continue
            if r["owner"] == ME or now - (r["beat"] or 0) > GONE_S:
                self.move(r["trail"], r["key"], UNKNOWN, note=LOST, ended_at=r["beat"], owner="")

    def get(self, trail: str) -> dict[str, Any] | None:
        self.settle()
        with self.db() as db:
            row = db.execute("SELECT * FROM trails WHERE id = ?", (str(trail),)).fetchone()
            return self._view(db, row) if row else None

    def find(self, *, only_open: bool = False, room: str = "", kind: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """The newest first."""
        self.settle()
        where, args = ["1 = 1"], []
        if only_open:
            where.append("state IN ('waiting', 'working', 'checking', 'needs_you')")
        for name, value in (("room", room), ("kind", kind)):
            if value:
                where.append(f"{name} = ?")
                args.append(value)
        with self.db() as db:
            sql = f"SELECT * FROM trails WHERE {' AND '.join(where)} ORDER BY changed_at DESC, rowid DESC LIMIT ?"  # noqa: S608 - fixed words only
            return [self._view(db, r) for r in db.execute(sql, (*args, max(1, min(limit, 200)))).fetchall()]

    def _view(self, db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        now = time.time()
        steps = [self._step(dict(s), now) for s in db.execute("SELECT * FROM steps WHERE trail = ? ORDER BY n", (row["id"],))]
        moves = db.execute("SELECT key, at, who, state, note FROM moves WHERE trail = ? ORDER BY seq DESC LIMIT 60", (row["id"],)).fetchall()
        state = whole_state([s["state"] for s in steps], bool(row["stopped"]))
        has = next((s for s in steps if s["state"] in RUNNING), None) or next((s for s in steps if s["state"] == NEEDS_YOU), None)
        return {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "who": row["who"],
            "room": row["room"],
            "state": state,
            "now": {"key": has["key"], "who": "you" if has["state"] == NEEDS_YOU else has["who"], "title": has["title"]} if has else None,
            "made_at": _iso(row["made_at"]),
            "changed_at": _iso(row["changed_at"]),
            "steps": steps,
            "moves": [{**dict(m), "at": _iso(m["at"])} for m in reversed(moves)],
            "read_at": _iso(now),
        }

    @staticmethod
    def _step(s: dict[str, Any], now: float) -> dict[str, Any]:
        end = s["ended_at"] or (now if s["state"] in RUNNING else None)
        return {
            "key": s["key"],
            "title": s["title"],
            "engine": s["engine"],
            "who": s["who"],
            "state": s["state"],
            "note": s["note"],
            "started_at": _iso(s["started_at"]),
            "ended_at": _iso(s["ended_at"]),
            "seconds": round(max(0.0, end - s["started_at"]), 1) if s["started_at"] and end else None,
            "reached_at": _iso(s["reached_at"]),
            "progress": {"done": s["done"], "whole": s["whole"]} if s["whole"] and s["state"] in RUNNING else None,
            "tries": s["tries"],
            "came": json.loads(s["came"]),
        }


def whole_state(states: list[str], stopped: bool = False) -> str:
    """One word for the job, from its steps."""
    if any(s in RUNNING for s in states):
        return WORKING
    if states and all(s == DONE for s in states):
        return DONE
    if stopped:
        return STOPPED
    for bad in (FAILED, UNKNOWN, NEEDS_YOU, STOPPED):
        if bad in states:
            return bad
    return WAITING


# -- doing a step ----------------------------------------------------------------


class Step:
    """The step that is running now. Only the code inside it may write to it."""

    def __init__(self, job: Job, key: str) -> None:
        self.job, self.key, self.trails, self.trail = job, key, job.trails, job.id
        self.came: list[dict[str, Any]] = []
        self._said = 0.0

    def checking(self, note: str = "") -> None:
        self.trails.move(self.trail, self.key, CHECKING, note=note)

    def reached(self) -> None:
        """The engine of this step has answered."""
        self._set(reached_at=time.time())
        self.trails._tell(self.trail)

    def progress(self, done: int, whole: int) -> None:
        if time.time() - self._said < 1 and done < whole:
            return
        self._said = time.time()
        self._set(done=int(done), whole=int(whole))
        self.trails._tell(self.trail)

    def file(self, file: Mapping[str, Any]) -> None:
        self.came.append({"kind": "file", "id": file["id"]})
        self._set(came=json.dumps(self.came))

    def fact(self, text: str) -> None:
        self.came.append({"kind": "fact", "text": clean(text, 300)})
        self._set(came=json.dumps(self.came))

    def _set(self, **what: Any) -> None:
        with self.trails.db() as db:
            names = ", ".join(f"{k} = ?" for k in what)
            db.execute(f"UPDATE steps SET {names} WHERE trail = ? AND key = ?", (*what.values(), self.trail, self.key))  # noqa: S608 - our own column names


class _Nothing(Step):
    """Work done outside any job leaves no trail, and the code that does it need not care."""

    def __init__(self) -> None:
        self.came = []

    def checking(self, note: str = "") -> None: ...
    def reached(self) -> None: ...
    def progress(self, done: int, whole: int) -> None: ...
    def file(self, file: Mapping[str, Any]) -> None: ...
    def fact(self, text: str) -> None: ...


class Job:
    def __init__(self, trails: Trails, trail: str, who: str) -> None:
        self.trails, self.id, self.who = trails, trail, who


def _beat() -> None:
    global _beating
    while True:
        time.sleep(BEAT_S)
        with _live_lock:
            running = dict(_live)
            if not running:
                _beating = False
                return
        for (trail, key, _), path in running.items():
            try:
                db = sqlite3.connect(path, timeout=5)
                try:
                    with db:
                        db.execute("UPDATE steps SET beat = ? WHERE trail = ? AND key = ? AND owner = ?", (time.time(), trail, key, ME))
                finally:
                    db.close()
            except sqlite3.Error:
                log.warning("trail: a sign of life could not be written")


@contextmanager
def _alive(trails: Trails, trail: str, key: str) -> Iterator[None]:
    global _beating
    mine = (trail, key, uuid.uuid4().hex)
    with _live_lock:
        _live[mine] = trails.path
        start, _beating = not _beating, True
    if start:
        threading.Thread(target=_beat, daemon=True, name="trail-beat").start()
    try:
        yield
    finally:
        with _live_lock:
            _live.pop(mine, None)


@contextmanager
def job(kind: str, title: str, who: str, steps: Iterable[tuple[str, str, str]], *, trails: Trails | None = None) -> Iterator[Job]:
    """A new job, or the one already running around this code: a video inside a campaign is a step of it."""
    around = _job.get()
    if around is not None:
        yield around
        return
    store = trails or current()
    if _private():  # the list of jobs is read by everybody: work in somebody's own thread is not on it, not even its name
        yield Job(store, "", who)
        return
    made = Job(store, store.open(kind, title, who, steps), who)
    with within(made):
        yield made


@contextmanager
def within(made: Job) -> Iterator[Job]:
    token = _job.set(made)
    try:
        yield made
    finally:
        _job.reset(token)


@contextmanager
def step(key: str, title: str = "", engine: str = "", who: str | None = None) -> Iterator[Step]:
    """Run one step of the job around this code. What happens inside is what the trail says."""
    here = _job.get()
    if here is None:
        yield _Nothing()
        return
    outer = _step.get()
    if outer is not None and outer.key == key and outer.trail == here.id:  # the same step, seen from inside
        yield outer
        return
    trails, trail, now = here.trails, here.id, time.time()
    if title:
        trails.add_step(trail, key, title, engine, who or doer(here.who))
    with _alive(trails, trail, key):
        with trails.db() as db:
            db.execute(
                "UPDATE steps SET tries = tries + 1, started_at = ?, ended_at = NULL, reached_at = NULL, came = '[]', done = 0, whole = 0, owner = ?, beat = ? "
                "WHERE trail = ? AND key = ?",
                (now, ME, now, trail, key),
            )
        trails.move(trail, key, WORKING, who=who or doer(here.who))
        me = Step(here, key)
        token = _step.set(me)
        try:
            yield me
        except BaseException as exc:
            state, note = FAILED, str(exc) if isinstance(exc, OutputError) else BROKE
            if type(exc).__name__ == "Stopped":
                state, note = STOPPED, "You stopped it."
            if isinstance(exc, OutputError) and exc.reasons:
                note += " " + " ".join(clean(r, 200) for r in exc.reasons[:3])
            _end(trails, trail, key, state, note)
            raise
        else:
            _end(trails, trail, key, DONE, "")
        finally:
            _step.reset(token)


def _end(trails: Trails, trail: str, key: str, state: str, note: str) -> None:
    trails.move(trail, key, state, note=note, ended_at=time.time(), owner="")


def here() -> Step:
    """The step running now, or one that writes nowhere."""
    return _step.get() or _Nothing()


def in_job() -> bool:
    return _job.get() is not None


def _private() -> bool:
    from CortexOS.crew import outputs

    return bool(outputs.PRIVATE_TO.get())


def finished(kind: str, title: str, who: str, engine: str, file: Mapping[str, Any]) -> None:
    """A file made outside a job: one step that is over. Nothing is said about how it went on the way."""
    if _private():
        return
    store = current()
    trail = store.open(kind, title, who, [("file", "Make the file", engine)])
    now = time.time()
    store.move(trail, "file", DONE, started_at=now, ended_at=now, tries=1, came=json.dumps([{"kind": "file", "id": file["id"]}]))


def current() -> Trails:
    """The trails of whichever company is open now, beside its files."""
    from CortexOS.crew import outputs

    folder = outputs.current().root
    made = _open.get(str(folder))
    if made is None or not made.path.exists():
        made = _open[str(folder)] = Trails(folder)
    return made


_open: dict[str, Trails] = {}
