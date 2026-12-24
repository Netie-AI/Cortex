"""A macro stored in the lake must not read past the manifest.

``SELECT m()`` names no table, so ``enforce_manifest`` has nothing to refuse, and
DuckDB runs the macro body under no grant. Every case asserts what the caller gets.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from CortexOS.execution.manifest import SqlNotAnalyzable
from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.session_manifests import get_session_registry
from CortexOS.execution.submit import execute_count, execute_sql, verify_and_check_pool
from CortexOS.execution.warehouse import close_cached_connections
from tests.test_execution.test_submit_c4 import _signed, issuer, verifier  # noqa: F401

HELD = 918273  # only the ungranted table holds it


@pytest.fixture()
def granted(verifier, issuer):  # noqa: F811
    reset_read_pool_for_tests(PoolConfig("default", 4, 5.0, 30.0))
    verified = verify_and_check_pool(_signed(issuer, predicates={"stock": "1=1"}), "pool-a")
    get_session_registry().bind(verified)
    yield verified
    close_cached_connections()


def _lake(tmp_path: Path, *extra: str) -> Path:
    db = tmp_path / "lake.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE stock AS SELECT 'A' AS sku, 5 AS qty")
    con.execute(f"CREATE TABLE payroll AS SELECT {HELD} AS pay")
    con.execute("CREATE SCHEMA other")
    for statement in extra:
        con.execute(statement)
    con.close()
    return db


def _ask(verified, sql: str, db: Path) -> list[dict]:
    return execute_sql(verified, sql, db_path=db, value_domains=[])[0]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT peek() AS v FROM stock",
        "SELECT PEEK() AS v FROM stock",
        'SELECT "Peek"() AS v FROM stock',
        "SELECT peek /* c */ () AS v FROM stock",
        "SELECT main.peek() AS v FROM stock",
        "SELECT sku FROM stock WHERE peek() > 0",
        "SELECT sku FROM stock ORDER BY peek()",
        "WITH a AS (SELECT peek() AS v FROM stock) SELECT v FROM a",
    ],
)
def test_must_fail_a_call_to_a_stored_macro(granted, tmp_path, sql: str) -> None:
    db = _lake(tmp_path, "CREATE MACRO peek() AS (SELECT max(pay) FROM payroll)")
    with pytest.raises(SqlNotAnalyzable):
        _ask(granted, sql, db)
    # A count drops ORDER BY, so that one form reaches no macro there.
    assert execute_count(granted, sql, db_path=db) == (1 if "ORDER BY" in sql else None)


def test_must_fail_a_macro_in_another_schema(granted, tmp_path) -> None:
    db = _lake(tmp_path, "CREATE MACRO other.peek() AS (SELECT max(pay) FROM payroll)")
    with pytest.raises(SqlNotAnalyzable):
        _ask(granted, "SELECT other.peek() AS v FROM stock", db)


@pytest.mark.parametrize(
    ("macro", "sql"),
    [
        ("lower(x)", "SELECT lower(sku) AS v FROM stock"),
        ("array_extract(x, i)", "SELECT [sku][1] AS v FROM stock"),
        ("date_part(p, d)", "SELECT EXTRACT(year FROM DATE '2024-01-01') AS v FROM stock"),
    ],
)
def test_must_fail_a_macro_that_takes_a_built_in_name(granted, tmp_path, macro, sql) -> None:
    db = _lake(tmp_path, f"CREATE MACRO {macro} AS (SELECT max(pay) FROM payroll)")
    with pytest.raises(SqlNotAnalyzable):
        _ask(granted, sql, db)


def test_other_statements_still_run_beside_a_macro(granted, tmp_path) -> None:
    db = _lake(tmp_path, "CREATE MACRO peek() AS (SELECT max(pay) FROM payroll)")
    assert _ask(granted, "SELECT sku, lower(sku) AS l, qty AS peek FROM stock", db) == [
        {"sku": "A", "l": "a", "peek": 5}
    ]


def test_a_macro_dropped_or_added_later_is_seen(granted, tmp_path) -> None:
    db = _lake(tmp_path)
    sql = "SELECT count(*) AS n FROM stock"
    assert _ask(granted, sql, db) == [{"n": 1}]
    close_cached_connections()
    con = duckdb.connect(str(db))
    con.execute("CREATE MACRO lower(x) AS (SELECT max(pay) FROM payroll)")
    con.close()
    with pytest.raises(SqlNotAnalyzable):
        _ask(granted, sql, db)


def test_a_plain_lake_defines_no_macro(tmp_path) -> None:
    from CortexOS.execution.stored_macros import stored_macros

    con = duckdb.connect(str(_lake(tmp_path)))
    con.execute("SELECT to_json({'a': 1})")
    assert stored_macros(con) == frozenset()
    con.close()
