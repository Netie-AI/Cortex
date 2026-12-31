"""Step-journal row cap. Off unless CORTEX_STEP_JOURNAL_MAX is a positive integer."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from CortexOS.execution import step_journal
from CortexOS.execution.step_journal import get_cached, put_cached, step_key

_ENV = "CORTEX_STEP_JOURNAL_MAX"


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    unused = tmp_path / "unused-default.db"
    monkeypatch.setattr(step_journal, "DEFAULT_DB", unused)
    monkeypatch.delenv(_ENV, raising=False)
    path = tmp_path / "journal.db"
    yield path
    assert not unused.exists()


def _count(db: Path) -> int:
    conn = sqlite3.connect(db)
    try:
        row = conn.execute("SELECT COUNT(*) FROM step_journal").fetchone()
        assert row is not None
        return int(row[0])
    finally:
        conn.close()


def _clock(monkeypatch: pytest.MonkeyPatch, times: list[float]) -> None:
    pending = iter(times)
    monkeypatch.setattr(step_journal.time, "time", lambda: next(pending))


def _put(db: Path, run_id: str, name: str, content: str) -> str:
    key = step_key(name, {"name": name})
    put_cached(run_id, key, {"content": content}, node_id=name, db_path=db)
    return key


def test_unset_keeps_every_row(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)
    keys = [_put(db_path, "run", f"p{i}", f"v{i}") for i in range(4)]
    assert _count(db_path) == 4
    for i, key in enumerate(keys):
        assert get_cached("run", key, db_path=db_path) == {"content": f"v{i}"}


def test_cap_leaves_two_newest(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Newest is created_at, not insert order, and the cap is the whole file."""
    monkeypatch.setenv(_ENV, "2")
    _clock(monkeypatch, [10.0, 30.0, 20.0, 40.0])
    old = _put(db_path, "run-a", "a-old", "a-old")
    kept_early = _put(db_path, "run-b", "b-kept", "b-kept")
    mid = _put(db_path, "run-a", "a-mid", "a-mid")
    newest = _put(db_path, "run-b", "b-newest", "b-newest")

    assert _count(db_path) == 2
    assert get_cached("run-b", kept_early, db_path=db_path) == {"content": "b-kept"}
    assert get_cached("run-b", newest, db_path=db_path) == {"content": "b-newest"}
    assert get_cached("run-a", old, db_path=db_path) is None
    assert get_cached("run-a", mid, db_path=db_path) is None


def test_get_cached_returns_row_that_was_not_pruned(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "2")
    _clock(monkeypatch, [1.0, 2.0, 3.0])
    older = step_key("older", {"node": "a"})
    kept = step_key("kept", {"node": "b"})
    newest = step_key("newest", {"node": "c"})
    assert older.startswith("v2:") and kept.startswith("v2:") and newest.startswith("v2:")

    put_cached("run", older, {"content": "gone"}, node_id="a", db_path=db_path)
    put_cached("run", kept, {"content": "stay"}, node_id="b", db_path=db_path)
    assert get_cached("run", kept, db_path=db_path) == {"content": "stay"}

    put_cached("run", newest, {"content": "fresh"}, node_id="c", db_path=db_path)
    assert get_cached("run", kept, db_path=db_path) == {"content": "stay"}
    assert get_cached("run", newest, db_path=db_path) == {"content": "fresh"}
    assert get_cached("run", older, db_path=db_path) is None


def test_same_created_at_drops_smaller_rowid(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "1")
    monkeypatch.setattr(step_journal.time, "time", lambda: 5.0)
    first = _put(db_path, "run", "first", "first")
    second = _put(db_path, "run", "second", "second")
    assert get_cached("run", second, db_path=db_path) == {"content": "second"}
    assert get_cached("run", first, db_path=db_path) is None


@pytest.mark.parametrize(
    "raw",
    ["", "0", "00", "-3", "no", "1.5", "2.0", "abc", "  ", "+0", "0.0"],
)
def test_bad_env_values_do_not_delete(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    keys = [_put(db_path, "run", f"p{i}", f"v{i}") for i in range(3)]
    monkeypatch.setenv(_ENV, raw)
    keys.append(_put(db_path, "run", "p3", "v3"))
    assert _count(db_path) == 4
    for i, key in enumerate(keys):
        assert get_cached("run", key, db_path=db_path) == {"content": f"v{i}"}
