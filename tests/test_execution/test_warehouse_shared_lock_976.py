"""SHARED-WH-LOCK-01 (dms#976): a second process can write the file between asks.

DMS and Cortex are separate processes on one warehouse file. Cortex serves reads
from a read-only DuckDB instance; DuckDB lets no other process take the file
read-write while that instance is open. The instance used to live for the whole
process, so the first ask made every later DMS upload fail with "Could not set
lock on file". The writer here is a real second process.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import duckdb
import pytest

from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.session_manifests import get_session_registry
from CortexOS.execution.submit import execute_sql, verify_and_check_pool
from CortexOS.execution.warehouse import (
    close_cached_connections,
    connection_instance,
    get_connection,
)
from tests.test_execution.test_submit_c4 import _signed, issuer, verifier  # noqa: F401

_WRITER = """
import sys, duckdb
con = duckdb.connect(sys.argv[1])
con.execute(sys.argv[2])
con.close()
"""


def _write_from_other_process(db: Path, sql: str) -> subprocess.CompletedProcess[str]:
    """What DMS ingest does: open the file read-write in its own process."""
    return subprocess.run(
        [sys.executable, "-I", "-c", _WRITER, str(db), sql],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture()
def lake(tmp_path: Path, verifier, issuer):  # noqa: F811
    db = tmp_path / "shared.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE sales AS SELECT i AS id FROM range(5) t(i)")
    con.close()
    reset_read_pool_for_tests(PoolConfig("default", 8, 30.0, 30.0))
    close_cached_connections()
    predicates = {"sales": "1=1", "uploaded": "1=1"}
    verified = verify_and_check_pool(_signed(issuer, predicates=predicates), "pool-a")
    get_session_registry().bind(verified)
    yield db, verified
    close_cached_connections()
    reset_read_pool_for_tests()


def _ask(verified, db: Path, table: str) -> int:
    rows, _, _ = execute_sql(
        verified, f"SELECT id FROM {table} ORDER BY id", db_path=db, value_domains=[], explain_gate=False
    )
    return len(rows)


def test_upload_from_another_process_after_asks_then_next_ask_sees_it(lake) -> None:
    db, verified = lake
    for _ in range(3):  # any number of asks
        assert _ask(verified, db, "sales") == 5

    done = _write_from_other_process(
        db, "CREATE TABLE uploaded AS SELECT i AS id FROM range(7) t(i)"
    )
    assert done.returncode == 0, done.stderr  # was: IOException Could not set lock on file

    assert _ask(verified, db, "uploaded") == 7  # the next ask sees the uploaded table
    assert _ask(verified, db, "sales") == 5

    # And again: ask, upload, ask.
    done = _write_from_other_process(db, "INSERT INTO uploaded SELECT 100")
    assert done.returncode == 0, done.stderr
    assert _ask(verified, db, "uploaded") == 8


def test_an_ask_in_flight_keeps_the_file_and_the_last_cursor_frees_it(lake) -> None:
    db, _ = lake
    first = get_connection(db, read_only=True)
    second = get_connection(db, read_only=True)
    instance = connection_instance(first)
    assert instance is not None and connection_instance(second) == instance

    first.execute("SELECT 1").fetchall()
    first.close()
    del first
    held = _write_from_other_process(db, "CREATE TABLE t1 AS SELECT 1 AS x")
    assert held.returncode != 0  # one cursor still reads: the writer is refused, not corrupted
    assert "lock" in held.stderr.lower()

    second.close()
    del second
    freed = _write_from_other_process(db, "CREATE TABLE t2 AS SELECT 1 AS x")
    assert freed.returncode == 0, freed.stderr

    again = get_connection(db, read_only=True)
    try:
        assert connection_instance(again) not in (None, instance)  # a new instance, never reused
        names = {r[0] for r in again.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        assert "t1" not in names and "t2" in names  # the refused write left nothing
    finally:
        again.close()


def test_a_read_waits_out_a_writer_that_holds_the_file_briefly(lake) -> None:
    db, _ = lake
    holder = subprocess.Popen(  # another process holds the file read-write for 0.8s
        [
            sys.executable,
            "-I",
            "-c",
            "import sys, time, duckdb\n"
            "c = duckdb.connect(sys.argv[1])\n"
            "print('held', flush=True)\n"
            "time.sleep(0.8)\n"
            "c.close()\n",
            str(db),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        started = time.monotonic()
        con = get_connection(db, read_only=True)
        try:
            assert con.execute("SELECT count(*) FROM sales").fetchone()[0] == 5
            assert time.monotonic() - started >= 0.4  # it waited for the writer, it did not fail
            assert connection_instance(con) is not None  # and it is the read-only instance
        finally:
            con.close()
    finally:
        holder.wait(timeout=30)
