"""table_calc: right sums over workspace CSVs, and no way out of SELECT."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from CortexOS.crew import table_calc
from CortexOS.crew.workspace import SpaceWorkspace, workspace_for


@pytest.fixture()
def ws(tmp_path: Path) -> SpaceWorkspace:
    out = workspace_for(tmp_path, "s1")
    out.write(
        "Sales 2026.csv",
        "sku,customer,amount,qty\n"
        '00123,Ah Seng,"1,200.10",2\n'
        "00456,Mei Trading,0.20,3\n"
        "00123,Ah Seng,99.70,\n",
    )
    return out


def _body(text: str) -> str:
    return text.split("\n\n", 1)[1].strip()


def test_group_total_is_exact_and_codes_keep_their_zeros(ws: SpaceWorkspace) -> None:
    out = table_calc.run(
        ws, "SELECT sku, SUM(amount) AS total, COUNT(*) n FROM sales_2026 GROUP BY sku ORDER BY sku"
    )
    assert _body(out) == "sku,total,n\n00123,1299.8,2\n00456,0.2,1"
    assert out.startswith("rows: 2 truncated: false")
    assert '"sku" TEXT' in out and '"amount" REAL' in out


def test_empty_sql_lists_tables_and_mixed_columns(ws: SpaceWorkspace) -> None:
    ws.write("stock.csv", "item,count\na,5\nb,N/A\n")
    out = table_calc.run(ws, "")
    assert "sales_2026 [Sales 2026.csv]" in out
    assert "1 of 2 values are not plain numbers, for example 'N/A'" in out


@pytest.mark.parametrize("fn", ["SUM", "AVG", "TOTAL"])
def test_adding_up_text_is_refused_not_counted_as_zero(ws: SpaceWorkspace, fn: str) -> None:
    ws.write("prices.csv", "item,price\na,RM 1200\nb,RM 5\n")
    out = table_calc.run(ws, f"SELECT {fn}(price) FROM prices")
    assert out.startswith("DENIED") and "RM 1200" in out
    cleaned = "SELECT SUM(CAST(REPLACE(price, 'RM', '') AS REAL)) t FROM prices"
    assert _body(table_calc.run(ws, cleaned)) == "t\n1205"


def test_running_total_window_works(ws: SpaceWorkspace) -> None:
    ws.write("m.csv", "d,v\n1,10\n2,20\n3,30\n")
    out = table_calc.run(
        ws, "SELECT d, SUM(v) OVER (ORDER BY d ROWS 1 PRECEDING) AS s FROM m ORDER BY d"
    )
    assert _body(out) == "d,s\n1,10\n2,30\n3,50"


def test_row_cap_is_visible(ws: SpaceWorkspace) -> None:
    ws.write("big.csv", "n\n" + "\n".join(str(i) for i in range(900)))
    out = table_calc.run(ws, "SELECT CAST(n AS INTEGER) n FROM big")
    assert out.startswith("rows: 500 truncated: true")
    assert len(_body(out).splitlines()) == 501
    ws.write("wide.csv", "n\n" + "\n".join("x" * 300 for _ in range(100)))
    wide = table_calc.run(ws, "SELECT n FROM wide")
    assert "truncated: true" in wide.splitlines()[0]
    assert len(wide) < 8000  # the runtime would otherwise cut it without saying so


@pytest.mark.parametrize(
    "sql",
    [
        "ATTACH DATABASE '{db}' AS x",
        "SELECT load_extension('{db}')",
        "PRAGMA table_info(sales_2026)",
        "PRAGMA writable_schema = 1",
        "SELECT * FROM pragma_database_list",
        "INSERT INTO sales_2026 VALUES ('x','y',1,1)",
        "UPDATE sales_2026 SET amount = 0",
        "DELETE FROM sales_2026",
        "DROP TABLE sales_2026",
        "CREATE TABLE t (a)",
        "CREATE TEMP TABLE t AS SELECT * FROM sales_2026",
        "VACUUM INTO '{db}.copy'",
        "SELECT 1; DROP TABLE sales_2026",
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c",
    ],
)
def test_everything_but_select_is_refused(ws: SpaceWorkspace, tmp_path: Path, sql: str) -> None:
    db = tmp_path / "victim.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE secret (v)")
        conn.execute("INSERT INTO secret VALUES ('hunter2')")
    before = db.read_bytes()
    out = table_calc.run(ws, sql.format(db=db))
    assert out.startswith("DENIED: "), out
    assert "only a read-only SELECT" in out or "one SELECT statement" in out, out
    assert "hunter2" not in out
    assert db.read_bytes() == before
    assert not Path(f"{db}.copy").exists()
    assert "00123" in ws.read("Sales 2026.csv")


def test_slow_query_is_stopped(ws: SpaceWorkspace) -> None:
    ws.write("n.csv", "n\n" + "\n".join(str(i) for i in range(2000)))
    out = table_calc.run(ws, "SELECT COUNT(*) FROM n a, n b, n c, n d", time_limit_s=0.2)
    assert "longer than 0.2 seconds" in out


def test_link_out_of_the_workspace_is_not_a_table(ws: SpaceWorkspace, tmp_path: Path) -> None:
    outside = tmp_path / "private.csv"
    outside.write_text("v\nhunter2\n", encoding="utf-8")
    try:
        (ws.root / "private.csv").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available here")
    assert "hunter2" not in table_calc.run(ws, "SELECT * FROM private")


def test_unknown_table_names_the_real_ones(ws: SpaceWorkspace) -> None:
    out = table_calc.run(ws, "SELECT * FROM orders")
    assert out.startswith("DENIED: no such table: orders") and "sales_2026" in out
    assert "no CSV files" in table_calc.run(workspace_for(ws.root, "empty"), "SELECT 1")
