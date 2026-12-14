"""Complete listings: compute SQL is uncapped; preview LIMIT is display-only.

A listing above COMPUTE_CEILING asks back; it is never truncated and scored.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from CortexOS.dms import sql_guardrail as guardrail
from CortexOS.dms.sql_guardrail import (
    COMPUTE_CEILING,
    MAX_LIMIT,
    PREVIEW_LIMIT,
    is_compute_ceiling_violation,
    validate_sql,
)
from CortexOS.execution.result_store import write_listing


def _semantic() -> dict:
    return {
        "tables": {
            "inventory": {"columns": ["sku", "expiry_date"]},
        }
    }


def test_preview_limit_is_the_display_cap() -> None:
    assert PREVIEW_LIMIT == MAX_LIMIT == 1000


def test_validate_sql_compute_has_no_injected_limit() -> None:
    sql = "SELECT sku FROM inventory WHERE expiry_date IS NOT NULL"
    result = validate_sql(sql, _semantic())
    assert result.passed
    assert result.safe_sql is not None and result.safe_sql.endswith(f"LIMIT {MAX_LIMIT}")
    assert result.compute_sql is not None
    assert "LIMIT" not in result.compute_sql.upper()


def test_compile_metric_returns_compute_sql_not_the_preview_page() -> None:
    from packs.dms.semantic.loader import compile_metric, load_all

    sql = compile_metric(load_all(), "shipments_by_status", {"status": "DELAYED"})
    assert "LIMIT" not in sql.upper()


def test_validate_sql_keeps_a_caller_limit_on_compute() -> None:
    sql = "SELECT sku FROM inventory LIMIT 5"
    result = validate_sql(sql, _semantic())
    assert result.passed
    assert result.safe_sql is not None and result.safe_sql.endswith("LIMIT 5")
    assert result.compute_sql is not None and result.compute_sql.endswith("LIMIT 5")


def test_validate_sql_refuses_caller_limit_above_ceiling() -> None:
    result = validate_sql(
        f"SELECT sku FROM inventory LIMIT {COMPUTE_CEILING + 1}", _semantic()
    )
    assert not result.passed
    assert is_compute_ceiling_violation(result.violations)
    assert result.safe_sql is None
    assert result.compute_sql is None


def test_validate_sql_keeps_caller_limit_between_preview_and_ceiling() -> None:
    mid = MAX_LIMIT + 1
    result = validate_sql(f"SELECT sku FROM inventory LIMIT {mid}", _semantic())
    assert result.passed
    assert result.compute_sql is not None and result.compute_sql.endswith(f"LIMIT {mid}")
    assert result.safe_sql is not None and result.safe_sql.endswith(f"LIMIT {MAX_LIMIT}")


def test_guard_and_execute_asks_back_above_ceiling(monkeypatch) -> None:
    monkeypatch.setattr(guardrail, "COMPUTE_CEILING", 10)
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE inventory AS SELECT i AS sku FROM range(12) t(i)")
        result, rows, _entry = guardrail.guard_and_execute(
            "SELECT sku FROM inventory", _semantic(), con
        )
    finally:
        con.close()
    assert not result.passed
    assert is_compute_ceiling_violation(result.violations)
    assert rows == []


def test_guard_and_execute_caller_limit_is_complete_on_a_large_table(
    monkeypatch,
) -> None:
    monkeypatch.setattr(guardrail, "COMPUTE_CEILING", 10)
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE inventory AS SELECT i AS sku FROM range(12) t(i)")
        result, rows, _entry = guardrail.guard_and_execute(
            "SELECT sku FROM inventory LIMIT 5", _semantic(), con
        )
    finally:
        con.close()
    assert result.passed
    assert len(rows) == 5


def test_ceiling_reconfirm_asks_back_with_no_rows() -> None:
    from CortexOS.dms.answer_engine import _ceiling_reconfirm
    from CortexOS.dms.sql_guardrail import CEILING_CLOSEST

    out = _ceiling_reconfirm(
        "list everything",
        "audit-ceiling",
        violations=["COMPUTE_CEILING_EXCEEDED:640000"],
    )
    assert out["route"] == "reconfirm"
    assert out["badge"] == "reconfirm"
    assert out["rows"] == []
    assert out["sql_used"] is None
    assert "640000" in out["reconfirm"]["why"]
    assert "truncated page is not an answer" in out["reconfirm"]["why"].lower()
    assert out["reconfirm"]["closest_question"] == CEILING_CLOSEST


def test_write_listing_parquet_has_every_row(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CORTEX_RESULT_DIR", str(tmp_path))
    rows = [{"sku": f"SKU-{i:04d}"} for i in range(MAX_LIMIT + 19)]
    path = write_listing("audit-complete", rows)
    assert path
    artifact = Path(path)
    assert artifact.is_file()
    import duckdb

    con = duckdb.connect()
    try:
        n = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{artifact}')").fetchone()[0])
    finally:
        con.close()
    assert n == len(rows)
