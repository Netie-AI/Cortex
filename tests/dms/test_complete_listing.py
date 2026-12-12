"""Complete listings: compute SQL is uncapped; preview LIMIT is display-only."""

from __future__ import annotations

from pathlib import Path

from CortexOS.dms.sql_guardrail import MAX_LIMIT, PREVIEW_LIMIT, validate_sql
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
