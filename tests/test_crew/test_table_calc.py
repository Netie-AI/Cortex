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


# -- which file a name means -----------------------------------------------


def test_names_in_folders_never_take_another_files_name(ws: SpaceWorkspace) -> None:
    for rel, n in {
        "sales.csv": 1, "old/sales.csv": 2, "new/sales.csv": 3, "old_sales.csv": 4,
        "2025/a/stock.csv": 5, "x/only.csv": 6,
    }.items():
        ws.write(rel, f"n\n{n}\n")
    names = {t.path: t.name for t in table_calc._tables(ws)}
    assert names["sales.csv"] == "sales" and names["old_sales.csv"] == "old_sales"
    assert names["new/sales.csv"] == "new_sales" and names["old/sales.csv"] == "old_sales_2"
    assert names["x/only.csv"] == "only" and names["2025/a/stock.csv"] == "stock"
    for path, name in names.items():
        if path != "Sales 2026.csv":
            assert _body(table_calc.run(ws, f"SELECT n FROM {name}")) == f"n\n{ws.read(path)[-1]}"


def test_two_folders_with_one_name_have_no_plain_name(ws: SpaceWorkspace) -> None:
    ws.write("jan/till.csv", "n\n1\n")
    ws.write("feb/till.csv", "n\n2\n")
    out = table_calc.run(ws, "SELECT n FROM till")
    assert out.startswith("DENIED: no such table: till") and "jan_till" in out and "feb_till" in out


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'broken' AS w, SUM(v) AS s FROM good",
        "SELECT SUM(v) AS broken FROM good -- broken",
        "WITH broken AS (SELECT v FROM good) SELECT SUM(v) FROM broken",
        'SELECT SUM(v) FROM main."GOOD"',
    ],
)
def test_only_a_table_that_is_read_is_loaded(ws: SpaceWorkspace, sql: str) -> None:
    ws.write("broken.csv", "")
    ws.write("good.csv", "v\n5\n6\n")
    out = table_calc.run(ws, sql)
    assert out.splitlines()[-1].endswith("11"), out
    assert "[broken.csv]" not in out


def test_one_empty_file_does_not_hide_the_list(ws: SpaceWorkspace) -> None:
    ws.write("broken.csv", "")
    out = table_calc.run(ws, "")
    assert "sales_2026 [Sales 2026.csv]" in out and "broken.csv is empty" in out


# -- numbers with odd cells ------------------------------------------------


@pytest.mark.parametrize("odd", ["-", "--", "\u2013", "N/A", "nil", "?"])
def test_a_few_odd_cells_are_missing_and_said(ws: SpaceWorkspace, odd: str) -> None:
    ws.write("p.csv", f"item,amount\nTiles,900\nGrout,1000\nTape,80\nGlue,{odd}\nSand,\n")
    out = table_calc.run(ws, "SELECT item FROM p ORDER BY amount DESC LIMIT 2")
    assert _body(out) == "item\nGrout\nTiles"
    assert f"2 of 5 cells hold no number, for example {odd!r}" in out
    sums = "SELECT MAX(amount) a, MIN(amount) b, SUM(amount) c, COUNT(amount) d, AVG(amount) e FROM p"
    assert _body(table_calc.run(ws, sums)) == "a,b,c,d,e\n1000,80,1980,3,660"
    assert _body(table_calc.run(ws, "SELECT item FROM p WHERE amount > 500 ORDER BY item")) == "item\nGrout\nTiles"


MIXED = "item,amount,cost\nTiles,900,1\nGrout,1000,2\nTape,80,3\nGlue,\"RM 1,200\",4\n"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT item FROM m ORDER BY amount DESC LIMIT 1",
        "SELECT item, amount FROM m ORDER BY 2",
        "SELECT MAX(amount) FROM m",
        "SELECT MIN(amount) FROM m",
        "SELECT item FROM m WHERE amount > 500",
        "SELECT item FROM m WHERE amount BETWEEN 1 AND 5",
        "SELECT item FROM m WHERE amount > cost",
        "SELECT a FROM (SELECT amount AS a FROM m) ORDER BY a DESC",
        "WITH t AS (SELECT amount AS a FROM m) SELECT MAX(a) FROM t",
        "SELECT item, RANK() OVER (ORDER BY amount DESC) FROM m",
        "SELECT SUM(amount * cost) FROM m",
        "SELECT amount + 0 FROM m",
        "SELECT SUM(CAST(amount AS REAL)) FROM m",
    ],
)
def test_a_really_mixed_column_is_refused_not_ranked_as_words(ws: SpaceWorkspace, sql: str) -> None:
    ws.write("m.csv", MIXED)
    out = table_calc.run(ws, sql)
    assert out.startswith("DENIED") and "RM" in out, out


@pytest.mark.parametrize(
    ("sql", "body"),
    [
        ("SELECT cost FROM m WHERE amount = 'RM 1,200'", "cost\n4"),
        ("SELECT COUNT(DISTINCT amount) n FROM m", "n\n4"),
        ("SELECT amount FROM m WHERE cost = 4", 'amount\n"RM 1,200"'),
        ("SELECT item FROM m WHERE cost < 4 ORDER BY amount DESC LIMIT 1", "item\nGrout"),
        (
            "SELECT MAX(CAST(REPLACE(REPLACE(amount, 'RM', ''), ',', '') AS REAL)) t FROM m",
            "t\n1200",
        ),
    ],
)
def test_a_mixed_column_can_still_be_read_and_cleaned(ws: SpaceWorkspace, sql: str, body: str) -> None:
    ws.write("m.csv", MIXED)
    assert _body(table_calc.run(ws, sql)) == body


def test_amounts_with_a_unit_are_not_ranked_as_words(ws: SpaceWorkspace) -> None:
    ws.write("rm.csv", "item,amount\na,RM 900\nb,RM 1000\n")
    assert table_calc.run(ws, "SELECT item FROM rm ORDER BY amount DESC").startswith("DENIED")


def test_codes_and_words_still_sort(ws: SpaceWorkspace) -> None:
    ws.write("c.csv", "code,town\n00123,Ipoh\n10045,Bidor\n900,Kampar\n")
    assert _body(table_calc.run(ws, "SELECT code FROM c ORDER BY code")) == "code\n00123\n10045\n900"
    assert _body(table_calc.run(ws, "SELECT MAX(town) t FROM c")) == "t\nKampar"
