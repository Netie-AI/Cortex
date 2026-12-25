"""An old file is brought up to date once, also when several come at the same moment."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from CortexOS.crew import sqlite_columns
from CortexOS.crew.outputs import Outputs


def test_a_column_that_came_in_between_is_no_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = sqlite3.connect(tmp_path / "a.db")
    db.execute("CREATE TABLE files (id TEXT)")
    assert sqlite_columns.add(db, "files", "who", "TEXT NOT NULL DEFAULT ''") is True
    assert sqlite_columns.add(db, "files", "who", "TEXT NOT NULL DEFAULT ''") is False
    # The other one adds it after we looked: the first look says no, the second one yes.
    real, looks = sqlite_columns.has, []
    monkeypatch.setattr(sqlite_columns, "has", lambda *a: looks.append(1) or (len(looks) > 1 and real(*a)))
    assert sqlite_columns.add(db, "files", "who", "TEXT NOT NULL DEFAULT ''") is False and len(looks) == 2


def test_any_other_trouble_is_still_told(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "a.db")
    with pytest.raises(sqlite3.OperationalError):
        sqlite_columns.add(db, "nothing", "who", "TEXT")


def test_many_starts_at_once_on_an_old_folder(tmp_path: Path) -> None:
    for n in range(12):
        folder = tmp_path / str(n)
        (folder / "outputs").mkdir(parents=True)
        with sqlite3.connect(folder / "outputs" / "outputs.db") as db:
            db.execute("CREATE TABLE files (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, who TEXT NOT NULL, space_id TEXT NOT NULL, created_at TEXT NOT NULL)")
        db.close()
        wrong: list[Exception] = []
        ready = threading.Barrier(6)

        def start(folder: Path = folder, ready: threading.Barrier = ready, wrong: list[Exception] = wrong) -> None:
            ready.wait()
            try:
                Outputs(folder)
            except Exception as exc:  # noqa: BLE001 - told below
                wrong.append(exc)

        many = [threading.Thread(target=start) for _ in range(6)]
        for t in many:
            t.start()
        for t in many:
            t.join()
        assert not wrong
