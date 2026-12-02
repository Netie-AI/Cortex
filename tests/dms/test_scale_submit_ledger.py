"""SCALE-08 ledger: schema once, WAL, short critical section, chain holds."""

from __future__ import annotations

import multiprocessing
import os
import sqlite3
import threading
from itertools import pairwise
from pathlib import Path
from queue import Empty
from typing import Any

import pytest

from packs.dms.audit import ledger

_OFF_VALUES = ("true", "yes", "on", " 1")


def _journal(path: Path) -> str:
    con = sqlite3.connect(path)
    try:
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        con.close()
    return str(mode).lower()


def test_schema_inits_once_and_wal_when_flag_is_one(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    calls = {"n": 0}
    real = ledger.init_ledger_schema

    def _wrap(con: sqlite3.Connection) -> None:
        calls["n"] += 1
        real(con)

    monkeypatch.setattr(ledger, "init_ledger_schema", _wrap)
    db = tmp_path / "once.db"
    ledger.append("a", "scale.append", {"n": 1}, db_path=db)
    ledger.append("a", "scale.append", {"n": 2}, db_path=db)
    assert calls["n"] == 1
    assert _journal(db) == "wal"
    verified = ledger.verify(db_path=db)
    assert verified.ok is True
    entries = ledger.list_entries(db_path=db, limit=10)
    assert [entry.seq for entry in entries] == [0, 1]
    assert entries[1].prev_hash == entries[0].entry_hash


@pytest.mark.parametrize("raw", _OFF_VALUES)
def test_other_flag_spellings_keep_per_call_init_and_no_wal(
    tmp_path: Path, monkeypatch, raw: str
) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", raw)
    calls = {"n": 0}
    real = ledger.init_ledger_schema

    def _wrap(con: sqlite3.Connection) -> None:
        calls["n"] += 1
        real(con)

    monkeypatch.setattr(ledger, "init_ledger_schema", _wrap)
    db = tmp_path / "off.db"
    ledger.append("a", "scale.append", {"n": 1}, db_path=db)
    ledger.append("a", "scale.append", {"n": 2}, db_path=db)
    assert calls["n"] == 2
    assert _journal(db) == "delete"


def test_connect_and_schema_init_stay_outside_the_append_lock(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    held = {"depth": 0, "connect_locked": None, "init_locked": None}
    real_lock = ledger._LOCK

    class _Watch:
        def __enter__(self):
            real_lock.acquire()
            held["depth"] += 1
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            held["depth"] -= 1
            real_lock.release()
            return False

    monkeypatch.setattr(ledger, "_LOCK", _Watch())
    real_connect = ledger._connect

    def _connect(path):
        if held["connect_locked"] is None:
            held["connect_locked"] = held["depth"] > 0
        return real_connect(path)

    real_init = ledger.init_ledger_schema

    def _init(con):
        held["init_locked"] = held["depth"] > 0
        return real_init(con)

    monkeypatch.setattr(ledger, "_connect", _connect)
    monkeypatch.setattr(ledger, "init_ledger_schema", _init)
    ledger.append("a", "scale.append", {"n": 1}, db_path=tmp_path / "short.db")
    assert held["connect_locked"] is False
    assert held["init_locked"] is False


def test_flag_off_still_inits_inside_the_append_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
    held = {"depth": 0, "connect_locked": None, "init_locked": None}
    real_lock = ledger._LOCK

    class _Watch:
        def __enter__(self):
            real_lock.acquire()
            held["depth"] += 1
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            held["depth"] -= 1
            real_lock.release()
            return False

    monkeypatch.setattr(ledger, "_LOCK", _Watch())
    real_connect = ledger._connect

    def _connect(path):
        held["connect_locked"] = held["depth"] > 0
        return real_connect(path)

    real_init = ledger.init_ledger_schema

    def _init(con):
        held["init_locked"] = held["depth"] > 0
        return real_init(con)

    monkeypatch.setattr(ledger, "_connect", _connect)
    monkeypatch.setattr(ledger, "init_ledger_schema", _init)
    ledger.append("a", "scale.append", {"n": 1}, db_path=tmp_path / "inside.db")
    assert held["connect_locked"] is True
    assert held["init_locked"] is True


def test_threaded_appends_keep_a_gap_free_chain(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    db = tmp_path / "threads.db"
    errors: list[BaseException] = []

    def _worker(worker_id: int) -> None:
        try:
            for item_id in range(10):
                ledger.append(
                    f"w{worker_id}",
                    "scale.append",
                    {"worker": worker_id, "item": item_id},
                    db_path=db,
                )
        except BaseException as exc:  # noqa: BLE001 - the assertion reports it
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert [thread.is_alive() for thread in threads] == [False] * 8
    assert errors == []
    verified = ledger.verify(db_path=db)
    assert verified.ok is True
    entries = ledger.list_entries(db_path=db, limit=100)
    assert [entry.seq for entry in entries] == list(range(80))
    assert entries[0].prev_hash == ledger.GENESIS_HASH
    assert all(cur.prev_hash == prev.entry_hash for prev, cur in pairwise(entries))


def _mp_append(db_path: str, worker_id: int, start: Any, result: Any) -> None:
    os.environ["CORTEX_SCALE_SUBMIT"] = "1"
    os.environ.pop("DMS_LEDGER_DSN", None)
    if not start.wait(timeout=30):
        raise RuntimeError("start timed out")
    try:
        for item_id in range(5):
            ledger.append(
                f"p{worker_id}",
                "scale.append",
                {"worker": worker_id, "item": item_id},
                db_path=db_path,
            )
    except BaseException as exc:  # noqa: BLE001 - the parent reports the text
        result.put((worker_id, f"{type(exc).__name__}: {exc}"))
        raise
    else:
        result.put((worker_id, None))


def test_two_processes_keep_the_chain_under_wal(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    db = tmp_path / "mp.db"
    context = multiprocessing.get_context("spawn")
    start = context.Event()
    result: Any = context.Queue()
    processes = [
        context.Process(target=_mp_append, args=(str(db), worker_id, start, result))
        for worker_id in range(2)
    ]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(timeout=60)
    stuck = [process for process in processes if process.is_alive()]
    for process in stuck:
        process.terminate()
        process.join()
    assert not stuck
    assert [process.exitcode for process in processes] == [0, 0]
    got = []
    try:
        for _ in range(2):
            got.append(result.get(timeout=5))
    except Empty:
        raise AssertionError("a ledger process returned no result") from None
    finally:
        result.close()
        result.join_thread()
    assert [error for _, error in got if error] == []
    verified = ledger.verify(db_path=db)
    assert verified.ok is True
    entries = ledger.list_entries(db_path=db, limit=20)
    assert [entry.seq for entry in entries] == list(range(10))
    assert all(cur.prev_hash == prev.entry_hash for prev, cur in pairwise(entries))
