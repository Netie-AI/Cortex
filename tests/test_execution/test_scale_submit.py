"""SCALE-08: page stream, semantic mtime cache, flag is the digit 1 only.

Rows, row_count, and the truncation flag (len >= MAX_LIMIT and the true
total is larger) match with CORTEX_SCALE_SUBMIT off and on. The warehouse
is a scratch DuckDB, not the demo lake.
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

from CortexOS.dms.sql_guardrail import MAX_LIMIT
from CortexOS.dms.warehouse_db import load_semantic_layer
from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.scale_submit import enabled
from CortexOS.execution.session_manifests import get_session_registry
from CortexOS.execution.submit import execute_count, execute_sql, verify_and_check_pool
from CortexOS.execution.warehouse import close_cached_connections
from tests.test_execution.test_submit_c4 import _signed, issuer, verifier  # noqa: F401

_TABLE_ROWS = 1200
_FITS_SQL = (
    "SELECT supplier_id, risk_score FROM suppliers "
    "WHERE supplier_id < 40 ORDER BY supplier_id LIMIT 1000"
)
_EXACT_SQL = (
    "SELECT supplier_id, risk_score FROM suppliers "
    "WHERE supplier_id < 1000 ORDER BY supplier_id LIMIT 1000"
)
_CUT_SQL = (
    "SELECT supplier_id, risk_score FROM suppliers ORDER BY risk_score DESC LIMIT 1000"
)


@pytest.fixture()
def lake(tmp_path: Path, verifier, issuer):  # noqa: F811
    db = tmp_path / "suppliers.duckdb"
    con = duckdb.connect(str(db))
    con.execute(
        "CREATE TABLE suppliers AS "
        "SELECT i AS supplier_id, (i % 4) AS risk_score "
        f"FROM range({_TABLE_ROWS}) t(i)"
    )
    con.close()
    reset_read_pool_for_tests(PoolConfig("default", 8, 30.0, 30.0))
    verified = verify_and_check_pool(_signed(issuer, predicates={"suppliers": "1=1"}), "pool-a")
    get_session_registry().bind(verified)
    yield db, verified
    close_cached_connections()
    reset_read_pool_for_tests()


def _page(verified, db: Path, sql: str) -> list[dict]:
    rows, _, _ = execute_sql(verified, sql, db_path=db, value_domains=[], explain_gate=False)
    return rows


def _independent_total(db: Path, where: str | None) -> int:
    con = duckdb.connect(str(db), read_only=True)
    try:
        sql = "SELECT COUNT(*) FROM suppliers"
        if where:
            sql += " WHERE " + where
        return int(con.execute(sql).fetchone()[0])
    finally:
        con.close()


def _truncated(rows: list[dict], total: int) -> bool:
    """Same rule as the answer engine: the 1000 cap hid further rows."""
    return len(rows) >= MAX_LIMIT and total > len(rows)


def _tiebreak_page(db: Path) -> list[dict]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        raw = con.execute("SELECT supplier_id, risk_score FROM suppliers").fetchall()
    finally:
        con.close()
    ordered = sorted(raw, key=lambda r: (-r[1], r[0]))[:MAX_LIMIT]
    return [{"supplier_id": r[0], "risk_score": r[1]} for r in ordered]


@pytest.mark.parametrize("raw", ["true", "yes", "on", " 1", "1 ", "0", "", "2"])
def test_scale_submit_off_unless_exact_digit_one(monkeypatch, raw: str) -> None:
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", raw)
    assert enabled() is False


def test_scale_submit_on_for_digit_one(monkeypatch) -> None:
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    assert enabled() is True


def test_scale_submit_off_when_unset(monkeypatch) -> None:
    monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
    assert enabled() is False


def test_semantic_layer_is_reread_unless_the_flag_is_one(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "sem.yaml"
    path.write_text("k: 1\n", encoding="utf-8")
    parses = {"n": 0}
    reads = {"n": 0}
    import CortexOS.dms.warehouse_db as warehouse_db

    real_load = warehouse_db.yaml.safe_load

    def _load(text):
        parses["n"] += 1
        return real_load(text)

    real_read = Path.read_text
    real_bytes = Path.read_bytes

    def _read(self, *args, **kwargs):
        if self == path:
            reads["n"] += 1
        return real_read(self, *args, **kwargs)

    def _bytes(self, *args, **kwargs):
        if self == path:
            reads["n"] += 1
        return real_bytes(self, *args, **kwargs)

    monkeypatch.setattr(warehouse_db.yaml, "safe_load", _load)
    monkeypatch.setattr(Path, "read_text", _read)
    monkeypatch.setattr(Path, "read_bytes", _bytes)

    monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
    assert load_semantic_layer(path) == {"k": 1}
    assert load_semantic_layer(path) == {"k": 1}
    assert parses["n"] == 2
    assert reads["n"] == 2

    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    parses["n"] = 0
    reads["n"] = 0
    assert load_semantic_layer(path) == {"k": 1}
    assert load_semantic_layer(path) == {"k": 1}
    # Bytes are hashed on every call. The YAML parse is skipped when the hash hits.
    assert parses["n"] == 1
    assert reads["n"] == 2

    path.write_text("k: 2\n", encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert load_semantic_layer(path) == {"k": 2}
    assert parses["n"] == 2
    assert reads["n"] == 3

    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", " 1")
    parses["n"] = 0
    reads["n"] = 0
    assert load_semantic_layer(path) == {"k": 2}
    assert load_semantic_layer(path) == {"k": 2}
    assert parses["n"] == 2
    assert reads["n"] == 2


def test_must_fail_same_size_same_mtime_rewrite_serves_new_sensitive_columns(
    tmp_path: Path, monkeypatch
) -> None:
    """A same-size rewrite that keeps the old mtime must not keep the old columns."""
    old = b"sensitive_columns: [email]\n"
    new = b"sensitive_columns: [phone]\n"
    assert len(old) == len(new)
    path = tmp_path / "sem.yaml"
    path.write_bytes(old)
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    first = load_semantic_layer(path)
    assert first["sensitive_columns"] == ["email"]

    stamp = path.stat()
    path.write_bytes(new)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert path.stat().st_mtime_ns == stamp.st_mtime_ns
    assert path.stat().st_size == stamp.st_size

    served = load_semantic_layer(path)
    assert served["sensitive_columns"] == ["phone"]
    served["sensitive_columns"].append("leak")
    assert load_semantic_layer(path)["sensitive_columns"] == ["phone"]
    assert load_semantic_layer(path) is not served


def test_same_rows_and_truncation_flag_on_and_off(lake, monkeypatch) -> None:
    db, verified = lake
    cases = (
        (_FITS_SQL, "supplier_id < 40", False),
        (_EXACT_SQL, "supplier_id < 1000", False),
        (_CUT_SQL, None, True),
    )
    oracle = _tiebreak_page(db)
    for sql, where, expect_truncated in cases:
        total = _independent_total(db, where)
        monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
        off = _page(verified, db, sql)
        off_count = execute_count(verified, sql, db_path=db)
        monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
        on = _page(verified, db, sql)
        on_count = execute_count(verified, sql, db_path=db)

        assert on == off
        assert len(on) == len(off)
        assert _truncated(on, total) is expect_truncated
        assert _truncated(off, total) is expect_truncated
        assert on_count == off_count == total
        if expect_truncated:
            assert on == oracle
            assert len(on) == MAX_LIMIT
        else:
            assert [row["supplier_id"] for row in on] == sorted(row["supplier_id"] for row in on)


def test_scale_on_streams_the_page_without_count_star(lake, monkeypatch) -> None:
    db, verified = lake
    monkeypatch.setenv("CORTEX_SCALE_SUBMIT", "1")
    import CortexOS.dms.sql_guardrail as guardrail

    def _boom(sql: str) -> str:
        raise AssertionError(sql)

    monkeypatch.setattr(guardrail, "_unlimited", _boom)
    rows = _page(verified, db, _CUT_SQL)
    assert len(rows) == MAX_LIMIT
    assert rows == _tiebreak_page(db)
    assert execute_count(verified, _CUT_SQL, db_path=db) == _TABLE_ROWS


def test_scale_off_still_counts_the_page(lake, monkeypatch) -> None:
    db, verified = lake
    monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
    import CortexOS.dms.sql_guardrail as guardrail

    calls = {"n": 0}
    real = guardrail._unlimited

    def _wrap(sql: str) -> str:
        calls["n"] += 1
        return real(sql)

    monkeypatch.setattr(guardrail, "_unlimited", _wrap)
    rows = _page(verified, db, _FITS_SQL)
    assert len(rows) == 40
    assert calls["n"] >= 1


@pytest.mark.parametrize("flag", [None, "1"])
def test_unlimited_listing_above_ceiling_does_not_materialize(
    lake, monkeypatch, flag: str | None
) -> None:
    db, verified = lake
    import CortexOS.dms.sql_guardrail as guardrail
    from CortexOS.dms.sql_validate_gate import SqlGateAbstain

    if flag is None:
        monkeypatch.delenv("CORTEX_SCALE_SUBMIT", raising=False)
    else:
        monkeypatch.setenv("CORTEX_SCALE_SUBMIT", flag)
    monkeypatch.setattr(guardrail, "COMPUTE_CEILING", 10)
    with pytest.raises(SqlGateAbstain) as exc:
        execute_sql(
            verified,
            "SELECT supplier_id, risk_score FROM suppliers",
            db_path=db,
            value_domains=[],
            explain_gate=False,
        )
    assert guardrail.is_compute_ceiling_violation(exc.value.violations)
