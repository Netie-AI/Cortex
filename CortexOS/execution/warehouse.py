"""Serving-warehouse DuckDB connections — the only production DuckDB open site.

C4: every warehouse connection in CortexOS goes through this module so
``enforce_manifest`` / ``submit`` can sit in front of reads. Callers outside
``CortexOS.execution`` must not ``import duckdb``.
"""

from __future__ import annotations

import itertools
import os
import re
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = Path(os.environ.get("DMS_WAREHOUSE_DB") or ROOT / "data" / "dms_demo.duckdb")

# Pin CURRENT_DATE / NOW() at execute time so tests do not depend on the wall
# clock. sql_used stays the original text; only the statement DuckDB runs is
# rewritten. None means the engine's own date.
_AS_OF: ContextVar[date | None] = ContextVar("warehouse_as_of", default=None)
_CLOCK_TOKEN = re.compile(
    r"\bCURRENT_DATE\b|\bCURRENT_TIMESTAMP\b|\bNOW\s*\(\s*\)|\bTODAY\s*\(\s*\)",
    re.IGNORECASE,
)

# Re-entrant: a cursor can be garbage-collected, and its release callback run,
# on a thread that already holds the lock.
_RO_LOCK = threading.RLock()


class _RoInstance:
    """One cached read-only parent, the cursors still alive on it, its number.

    A number is never reused. The parent holds the file's lock for as long as it
    is open, so it is closed when the last cursor handed out from it is gone.
    """

    __slots__ = ("key", "parent", "number", "cursors", "closed")

    def __init__(self, key: str, parent: Any, number: int) -> None:
        self.key = key
        self.parent = parent
        self.number = number
        self.cursors = 0
        self.closed = False


_RO_CONNECTIONS: dict[str, _RoInstance] = {}
_RO_NUMBERS = itertools.count(1)
# A writer in another process (DMS ingest) holds the file's lock for a moment.
# A read waits this long for it, in these steps, before it gives up on the open.
_LOCK_WAIT_S = 2.0
_LOCK_STEP_S = 0.05
# Each cursor handed out from a cached parent -> that parent's (path, number).
_CURSOR_INSTANCE: weakref.WeakKeyDictionary[Any, tuple[str, int]] = weakref.WeakKeyDictionary()


@contextmanager
def pinned_date(day: date | None) -> Iterator[None]:
    """Pin warehouse CURRENT_DATE / NOW() to ``day``. ``None`` is the wall clock."""
    if day is None:
        yield
        return
    token = _AS_OF.set(day)
    try:
        yield
    finally:
        _AS_OF.reset(token)


def as_of_date() -> date | None:
    return _AS_OF.get()


def bind_clock(sql: str) -> str:
    """Rewrite clock calls in ``sql`` when a date is pinned. Identity otherwise."""
    day = _AS_OF.get()
    if day is None or not sql or _CLOCK_TOKEN.search(sql) is None:
        return sql
    return _rewrite_clock(sql, day)


def _rewrite_clock(sql: str, day: date) -> str:
    date_lit = f"DATE '{day.isoformat()}'"
    ts_lit = f"TIMESTAMP '{day.isoformat()} 12:00:00'"

    def repl(match: re.Match[str]) -> str:
        token = re.sub(r"\s+", "", match.group(0)).upper()
        if token in {"CURRENT_DATE", "TODAY()"}:
            return date_lit
        return ts_lit

    return _CLOCK_TOKEN.sub(repl, sql)


def warehouse_path(db_path: Path | str | None = None) -> Path:
    """Resolve the serving warehouse. Re-reads ``DMS_WAREHOUSE_DB`` each call.

    ``DEFAULT_DB`` stays an import-time snapshot for callers that monkeypatch
    the constant. Loaders go through this function so a later env change
    (tests, a second process) is not stuck on the import-time path.
    """
    if db_path is not None:
        return Path(db_path)
    env = os.environ.get("DMS_WAREHOUSE_DB")
    if env:
        return Path(env)
    return Path(DEFAULT_DB)


def read_only_queries_enabled() -> bool:
    """Whether query paths should open read-only (opt-in; see warehouse_db docs)."""
    return os.environ.get("DMS_READ_ONLY_QUERIES", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def get_connection(db_path: Path | str | None = None, *, read_only: bool = False) -> Any:
    """Open the warehouse DuckDB.

    Pass ``read_only=True`` from every governed query path. Read-only connections
    share the file; read-write takes an exclusive lock.
    """
    import duckdb

    path = warehouse_path(db_path)
    if read_only and path.exists():
        cursor = _read_only_cursor(path)
        if cursor is not None:
            return cursor
    else:
        _evict_read_only(path)
    return duckdb.connect(str(path))


def _is_lock_conflict(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "could not set lock" in text or "conflicting lock" in text


def _open_read_only(key: str) -> Any | None:
    """Open the read-only parent. A lock another process holds is waited out, bounded."""
    import duckdb

    deadline = time.monotonic() + _LOCK_WAIT_S
    while True:
        try:
            return duckdb.connect(key, read_only=True)
        except Exception as exc:  # noqa: BLE001
            if not _is_lock_conflict(exc) or time.monotonic() >= deadline:
                return None
        time.sleep(_LOCK_STEP_S)


def _release_cursor(entry: _RoInstance) -> None:
    """A cursor of ``entry`` is gone. The last one closes the parent, freeing the file."""
    with _RO_LOCK:
        entry.cursors -= 1
        if entry.cursors > 0 or entry.closed:
            return
        entry.closed = True
        if _RO_CONNECTIONS.get(entry.key) is entry:
            _RO_CONNECTIONS.pop(entry.key, None)
    try:
        entry.parent.close()
    except Exception:  # noqa: BLE001
        pass


def _read_only_cursor(path: Path) -> Any | None:
    key = str(path)
    for _ in range(2):
        with _RO_LOCK:
            entry = _RO_CONNECTIONS.get(key)
            if entry is not None:
                # Counted before the cursor exists, so a release on this thread
                # cannot close the parent between here and ``parent.cursor()``.
                entry.cursors += 1
        if entry is None:
            parent = _open_read_only(key)  # waits on a foreign lock outside _RO_LOCK
            if parent is None:
                return None
            with _RO_LOCK:
                entry = _RO_CONNECTIONS.get(key)
                if entry is None:
                    entry = _RoInstance(key, parent, next(_RO_NUMBERS))
                    _RO_CONNECTIONS[key] = entry
                    parent = None
                entry.cursors += 1
            if parent is not None:  # another thread opened it first
                parent.close()
        try:
            cursor = entry.parent.cursor()
        except Exception:  # noqa: BLE001
            with _RO_LOCK:
                if _RO_CONNECTIONS.get(key) is entry:
                    _RO_CONNECTIONS.pop(key, None)
            _release_cursor(entry)
            continue  # a parent closed under us (evicted): open a fresh one once
        with _RO_LOCK:
            _CURSOR_INSTANCE[cursor] = (key, entry.number)
        weakref.finalize(cursor, _release_cursor, entry)
        return cursor
    return None


def connection_instance(con: Any) -> tuple[str, int] | None:
    """The read-only database instance ``con`` reads, as ``(path, number)``, or None.

    Named only for a cursor this module handed out from its cached read-only
    instance. That instance reads the file it opened for as long as it lives:
    no writer can take the file while it is open, a rebuild in this process
    (``connect_write``, a read-write ``get_connection``) evicts it first, and a
    file renamed over the path is read only by a later instance. The instance
    lives until its last cursor is gone, then closes so a writer in another
    process (DMS ingest) can take the file; the next read opens a new one. So what a
    check finds on that instance stays true for every cursor of it. The number
    is never reused; a later instance on the same path is a different name even
    though the path, and the file's stamp, may say nothing changed.

    None for anything else (a read-write or in-memory connection, one opened
    elsewhere): its data can change under it, so a caller must not reuse a
    verdict about it.
    """
    try:
        with _RO_LOCK:
            return _CURSOR_INSTANCE.get(con)
    except TypeError:  # not weak-referenceable or not hashable: not one of ours
        return None


def _evict_read_only(path: Path) -> None:
    key = str(path)
    with _RO_LOCK:
        cached = _RO_CONNECTIONS.pop(key, None)
        if cached is not None:
            cached.closed = True
    if cached is not None:
        try:
            cached.parent.close()
        except Exception:  # noqa: BLE001
            pass


def close_cached_connections() -> None:
    """Release cached read-only instances (tests, and before a reload)."""
    with _RO_LOCK:
        for cached in _RO_CONNECTIONS.values():
            cached.closed = True
            try:
                cached.parent.close()
            except Exception:  # noqa: BLE001
                pass
        _RO_CONNECTIONS.clear()


def connect_write(db_path: Path | str | None = None) -> Any:
    """Open a read-write connection (loaders / seeders only). Evicts RO cache."""
    import duckdb

    path = warehouse_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _evict_read_only(path)
    return duckdb.connect(str(path))


__all__ = [
    "DEFAULT_DB",
    "as_of_date",
    "bind_clock",
    "close_cached_connections",
    "connect_write",
    "connection_instance",
    "get_connection",
    "pinned_date",
    "read_only_queries_enabled",
    "warehouse_path",
]
