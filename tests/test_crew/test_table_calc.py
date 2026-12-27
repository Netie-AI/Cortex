"""table_calc: right sums over workspace CSVs, and no way out of SELECT."""

from __future__ import annotations

import csv
import io
import json
import random
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import bots, business_ask, helper_chat, table_calc, team_room
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.workspace import SpaceWorkspace, workspace_for
from tests.test_crew.conftest import wait_run_done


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


def _csv(columns: list[str], rows: list[list[Any]]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([columns, *rows])
    return out.getvalue()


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


def test_figures_without_a_file_are_worked_out_too(tmp_path: Path) -> None:
    """On 27 Dec 2026 a helper put seven costs into the SELECT itself, was told "there are no CSV files", and did the sum in its head."""
    empty = workspace_for(tmp_path, "nothing here")
    lines = "SELECT 'Gloves' AS what, 80 AS n, 11.5 AS cost UNION ALL SELECT 'Epoxy', 68, 31"
    out = table_calc.run(empty, f"SELECT what, n * cost AS rm FROM ({lines}) ORDER BY rm DESC", save=lambda t: empty.write("order.csv", t))
    assert _body(out) == "what,rm\nEpoxy,2108\nGloves,920" and "(wrote order.csv" in out
    assert "no CSV files" in table_calc.run(workspace_for(tmp_path, "still nothing"), "")
    asked = table_calc.run(workspace_for(tmp_path, "still nothing"), "SELECT * FROM stock")
    assert asked.startswith("DENIED") and "no such table: stock" in asked and "no CSV files" in asked


def test_unknown_table_names_the_real_ones(ws: SpaceWorkspace) -> None:
    out = table_calc.run(ws, "SELECT * FROM orders")
    assert out.startswith("DENIED: no such table: orders") and "sales_2026" in out
    assert "no CSV files" in table_calc.run(workspace_for(ws.root, "empty"), "SELECT * FROM x")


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
        "SELECT item FROM m WHERE cost < 4 ORDER BY amount DESC LIMIT 1",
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
        ("SELECT item FROM m WHERE cost < 4 ORDER BY CAST(amount AS REAL) DESC LIMIT 1", "item\nGrout"),
        (
            "SELECT MAX(CAST(REPLACE(REPLACE(amount, 'RM', ''), ',', '') AS REAL)) t FROM m",
            "t\n1200",
        ),
    ],
)
def test_a_mixed_column_can_still_be_read_and_cleaned(ws: SpaceWorkspace, sql: str, body: str) -> None:
    ws.write("m.csv", MIXED)
    assert _body(table_calc.run(ws, sql)) == body


@pytest.mark.parametrize(
    "worth",
    [
        {"RM 900": 900, "RM 80": 80, "RM 1000": 1000}, {"S$900": 900, "S$80": 80, "S$1000": 1000}, {"USD900": 900, "usd 80": 80, "USD 1000.00": 1000},
        {"-RM 80": -80, "RM -900": -900, "RM 5": 5}, {"$-300": -300, "$5": 5, "$-20": -20}, {"9%": 9, "-3%": -3, "12.5%": 12.5},
        {"(900)": -900, "(1000)": -1000, "(80)": -80}, {"1,200.50-": -1200.5, "20.00": 20, "300.00-": -300}, {"(RM 300)": -300, "RM 20": 20},
        {"RM 1,200.00": 1200, "RM 900.00": 900, "RM 85.50": 85.5}, {"R1,200": 1200, "R900": 900, "R85": 85}, {"KSh 1200.5": 1200.5, "KSh 900.5": 900.5},
        {"1,200 kg": 1200, "300 kg": 300, "5 kg": 5}, {"BTC 0.25": 0.25, "BTC 0.5": 0.5}, {"900 \u20ac": 900, "1,200 \u20ac": 1200}, {"O'x 1.5": 1.5, "O'x 10.5": 10.5},
        {"Rp 1.500.000,50": 1500000.5, "Rp 900.000": 900000, "Rp 85": 85}, {"1,000": 1000, "900": 900, "80 pcs": 80}, {"007": 7, "1,200.50": 1200.5, "90": 90},
    ],
)  # fmt: skip
def test_amounts_are_never_ranked_as_words_and_what_is_said_holds_the_sql_that_does_it(ws: SpaceWorkspace, worth: dict[str, float]) -> None:
    three = list(worth)
    ws.write("rm.csv", _csv(["amount", "n"], [[c, i] for i, c in enumerate(three)]))
    for sql in ("SELECT amount FROM rm ORDER BY amount", "SELECT MAX(amount) FROM rm", "SELECT SUM(amount) FROM rm", "SELECT amount FROM rm WHERE amount > 5", "SELECT n * amount FROM rm"):
        said = table_calc.run(ws, sql)
        assert said.startswith("DENIED") and (use := re.search(r"CAST\(.*? AS REAL\)", said)), (sql, said)
    in_order = _csv(["amount"], [[c] for c in sorted(three, key=worth.__getitem__)]).strip()
    assert _body(table_calc.run(ws, f"SELECT amount FROM rm ORDER BY {use[0]}")) == in_order
    assert float(_body(table_calc.run(ws, f"SELECT SUM({use[0]}) FROM rm")).splitlines()[1]) == pytest.approx(sum(worth.values()))


@pytest.mark.parametrize("cells", ["RM 5,USD 3", "RM 5,3", "5 kg,300 g,7,8", "RM 5,TBC", "RM-300,RM-20", '"1.200,50","900,00"', "(5),3"])
def test_what_has_not_one_unit_is_not_ranked(ws: SpaceWorkspace, cells: str) -> None:
    ws.write("u.csv", "x,n\n" + "".join(f"{c},1\n" for c in re.findall(r'"[^"]*"|[^,]+', cells)))
    for sql in ("SELECT x FROM u ORDER BY x", "SELECT MAX(x) FROM u", "SELECT MIN(x, '4') FROM u", "SELECT a.x FROM u a JOIN u b ON a.x < b.x"):
        assert table_calc.run(ws, sql).startswith("DENIED"), sql


CODES = (
    "invoice,quarter,week,bin,due,owed\nKS-00039,Q4,W10,A10,2026-12-01,900\nKS-00011,Q2,W9,A2,2026-05-01,80\n"
    "INV-10,Q3,W1,B1,2026-08-01,70\nINV-9,Q1,W2,A2,2026-01-01,10\n"
)


@pytest.mark.parametrize(
    ("sql", "body"),
    [
        ("SELECT invoice FROM c ORDER BY invoice", "invoice\nINV-9\nINV-10\nKS-00011\nKS-00039"),
        ("SELECT week FROM c WHERE week > 'W2' ORDER BY 1", "week\nW9\nW10"),
        ("SELECT MAX(w) FROM (SELECT week AS w FROM c)", "MAX(w)\nW10"),
        ("SELECT quarter, SUM(owed) s FROM c GROUP BY quarter ORDER BY quarter", "quarter,s\nQ1,10\nQ2,80\nQ3,70\nQ4,900"),
        ("SELECT week FROM c ORDER BY week", "week\nW1\nW2\nW9\nW10"),
        ("SELECT DISTINCT bin FROM c ORDER BY bin DESC", "bin\nB1\nA10\nA2"),
        ("SELECT MAX(invoice) i, MIN(week) w FROM c", "i,w\nKS-00039,W1"),
        ("SELECT COUNT(*) n, COUNT(DISTINCT invoice) i, SUM(owed) s, MIN(due) a, MAX(due) b FROM c", "n,i,s,a,b\n4,4,1060,2026-01-01,2026-12-01"),
        ("SELECT quarter FROM c WHERE quarter > 'Q2' ORDER BY owed", "quarter\nQ3\nQ4"),
    ],
)
def test_a_code_is_no_amount(ws: SpaceWorkspace, sql: str, body: str) -> None:
    """On 27 Dec 2026 a checker asked for the count of the invoice numbers and the first due day, and was refused for 'KS-00011'."""
    ws.write("c.csv", CODES)
    assert _body(table_calc.run(ws, sql)) == body


DUE = 'item,amount,due\nTiles,900,2026-01-02\nGrout,"RM 1,200",2026-01-01\nTape,80,2026-01-03\nSand,80,2026-01-05\n'


@pytest.mark.parametrize(
    ("sql", "body"),
    [
        ("SELECT COUNT(DISTINCT amount) n, MIN(due) a FROM d", "n,a\n3,2026-01-01"),
        ("SELECT amount, COUNT(*) n FROM d GROUP BY amount ORDER BY MIN(due)", 'amount,n\n"RM 1,200",1\n900,1\n80,2'),
        ("SELECT DISTINCT amount AS worth FROM d WHERE due < '2026-01-03' ORDER BY due DESC", 'worth\n900\n"RM 1,200"'),
    ],
)
def test_only_the_column_that_is_ranked_has_to_be_clean(ws: SpaceWorkspace, sql: str, body: str) -> None:
    ws.write("d.csv", DUE)
    assert _body(table_calc.run(ws, sql)) == body


@pytest.mark.parametrize(
    "sql",
    [
        "WITH t(a, b) AS (SELECT amount, due FROM d) SELECT b FROM t ORDER BY a",
        "SELECT amount AS x FROM d UNION SELECT item FROM d ORDER BY x",
        "SELECT due, amount FROM d UNION ALL SELECT due, amount FROM d ORDER BY 2",
        "SELECT b FROM (SELECT a AS b FROM (SELECT amount AS a FROM d)) ORDER BY b",
        "SELECT MAX(amount, '5') FROM d",
        "SELECT due FROM d ORDER BY (SELECT amount FROM d LIMIT 1), amount",
    ],
)
def test_another_name_does_not_hide_what_is_ranked(ws: SpaceWorkspace, sql: str) -> None:
    ws.write("d.csv", DUE)
    out = table_calc.run(ws, sql)
    assert out.startswith("DENIED") and "RM 1,200" in out, out


def test_each_value_is_one_group(ws: SpaceWorkspace) -> None:
    """10 is more than 9, "9" is after "5x" and "5x" is after "10": in such a circle one value came back as two groups."""
    kinds = ["10", "9", "5x", "RM 7", "RM-7", "Q3", "later", "(4)", "100", "8%", "Q" + "9" * 5000]
    cells = random.Random(27).choices(kinds, k=2000)
    ws.write("g.csv", "x\n" + "\n".join(cells) + "\n", most=10_000_000)
    got = _body(table_calc.run(ws, "SELECT x, COUNT(*) n FROM g GROUP BY x")).splitlines()[1:]
    assert sorted(got) == sorted(f"{k},{n}" for k, n in Counter(cells).items())
    assert _body(table_calc.run(ws, "SELECT COUNT(DISTINCT x) n FROM g")) == f"n\n{len(kinds)}"


def test_codes_and_words_still_sort(ws: SpaceWorkspace) -> None:
    ws.write("c.csv", "code,town\n00123,Ipoh\n10045,Bidor\n900,Kampar\n")
    assert _body(table_calc.run(ws, "SELECT code FROM c ORDER BY code")) == "code\n00123\n10045\n900"
    assert _body(table_calc.run(ws, "SELECT MAX(town) t FROM c")) == "t\nKampar"


def test_every_row_is_saved_by_code(ws: SpaceWorkspace) -> None:
    """On 27 Dec 2026 a helper typed a table of 34 customers after it had worked it out, and put two of them in the wrong place."""
    ws.write("big.csv", "who,owed\n" + "".join(f'"Shop {n}, KL",{n * 1.1:.2f}\n' for n in range(1, 801)))
    out = table_calc.run(ws, "SELECT ROW_NUMBER() OVER (ORDER BY owed DESC) AS place, who, owed FROM big ORDER BY owed DESC", save=lambda t: ws.write("rank.csv", t))
    rows = ws.resolve("rank.csv").read_text("utf-8").splitlines()
    assert len(rows) == 801 and rows[:2] == ["place,who,owed", '1,"Shop 800, KL",880'] and rows[-1] == '800,"Shop 1, KL",1.1'
    assert f"\n(wrote rank.csv ({ws.resolve('rank.csv').stat().st_size} bytes): all 800 rows)\n" in out and "truncated: true" in out and "in the SELECT instead" not in out
    assert _body(table_calc.run(ws, "SELECT COUNT(*) n, MAX(place) m FROM rank")) == "n,m\n800,800"


def test_what_is_refused_or_too_long_leaves_no_file(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    ws.write("m.csv", MIXED)
    kept: list[str] = []
    save = lambda table: kept.append(table) or "wrote x"  # noqa: E731
    for sql in ("SELECT item FROM m ORDER BY amount", "SELECT SUM(amount) FROM m", "SELECT nothing FROM m", "DELETE FROM m", "SELECT amount + 0 FROM m"):
        assert table_calc.run(ws, sql, save=save).startswith("DENIED"), sql
    monkeypatch.setattr(table_calc, "SAVE_ROWS", 3)
    out = table_calc.run(ws, "SELECT item FROM m", save=save)
    assert out.startswith("DENIED") and "nothing was saved" in out and kept == []
    assert "all 3 rows" in table_calc.run(ws, "SELECT item FROM m LIMIT 3", save=save) and kept == ["item\nTiles\nGrout\nTape\n"]


@pytest.mark.asyncio
async def test_a_helper_saves_what_it_worked_out(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    folder = workspace_for(rig.settings.data_dir, space)
    folder.write("owed.csv", "who,owed\nSeri,10\nTembusu,59\n")
    calls = [
        {"sql": "SELECT who FROM owed ORDER BY owed DESC", "save_as": "first.csv"},
        {"sql": "SELECT who FROM owed", "save_as": "../out.csv"},
        {"sql": "SELECT who FROM owed", "save_as": "first.md"},
        {"sql": "SELECT who FROM owed"},
    ]
    rig.llm.manager += [LLMResult(tool_calls=[ToolCall(id=str(n), name="table_calc", args=a) for n, a in enumerate(calls)]), LLMResult(text="Saved.")]
    await rig.runtime.on_user_message(space, "who first?")
    await wait_run_done(rig.runtime, space)
    assert sorted(p.name for p in folder.root.rglob("*") if p.is_file()) == ["first.csv", "owed.csv"]
    assert (folder.root / "first.csv").read_text("utf-8") == "who\nTembusu\nSeri\n"
    told = [m["content"] for m in rig.llm.calls[-1]["messages"] if m["role"] == "tool"]
    assert "(wrote first.csv (17 bytes): all 2 rows)" in told[0] and "escapes" in told[1] and "ends in .csv" in told[2] and "wrote" not in told[3]
    assert [t.startswith("DENIED") for t in told] == [False, True, True, False]
    assert team_room.files_made(rig.store, space, 0) == ["first.csv"]
    row = next(m for m in rig.store.list_messages(space) if m["role"] == "tool")
    assert helper_chat.did("table_calc", row["meta"]["args"], row["content"]) == {"text": "Saved first.csv", "ok": True, "main": True, "why": ""}


def test_who_may_not_write_is_not_offered_to_save(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    write = {"type": "function", "function": {"name": "ws_write", "parameters": {"properties": {}}}}
    offered = [table_calc.SPEC, business_ask.SPEC]
    for specs in (bots.fit_saving(offered), bots.fit_saving([write, *offered], {"ws_write"})):
        assert "save_as" not in json.dumps(specs)
        assert bots.fit_args(specs, "table_calc", {"sql": "x", "save_as": "y.csv"}) == ({"sql": "x"}, ["save_as"])
    assert bots.fit_saving([write, *offered]) == [write, *offered]
    assert all("save_as" in s["function"]["parameters"]["properties"] for s in offered)
