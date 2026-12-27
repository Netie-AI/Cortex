"""Text in a table never becomes a wrong figure without a word (``table_text``).

An independent check on 27 Dec 2026 put 53,812 random queries to ``table_calc`` and found 2,413
answers that were wrong and looked right: 'RM 900' above 'RM 1,200' as soon as the largest amount
of each customer was ranked, and '1,200.00' taken for 1 in the very CAST that a refusal had named.
"""

from __future__ import annotations

import csv
import io
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import sqlglot

from CortexOS.crew import table_calc, table_text
from CortexOS.crew.workspace import SpaceWorkspace, workspace_for

Ask = Callable[..., str]


@pytest.fixture()
def ask(tmp_path: Path) -> Ask:
    ws = workspace_for(tmp_path, "s1")

    def one(sql: str, **files: str | list[list[Any]]) -> str:
        for name, what in files.items():
            out = io.StringIO()
            csv.writer(out, lineterminator="\n").writerows([line.split(";") for line in what.splitlines()] if isinstance(what, str) else what)
            ws.write(f"{name}.csv", out.getvalue(), most=20_000_000)
        return table_calc.run(ws, sql)

    one.ws = ws  # type: ignore[attr-defined]
    return one


def rows(text: str) -> list[list[str]]:
    assert not text.startswith("DENIED"), text
    return list(csv.reader(io.StringIO(text.split("\n\n", 1)[1])))[1:]


PAID = "who;paid;qty\nSeri;RM 900.00;1\nSeri;RM 85.00;2\nTembusu;RM 1,200.00;1\nTembusu;RM 40.00;3\nAra;RM 500.00;1\nAra;RM 20.00;1\n"
NUM = "CAST(REPLACE(\"paid\", 'RM', '') AS REAL)"


@pytest.mark.parametrize(
    ("sql", "right"),
    [
        ("SELECT who, MAX({}) AS top FROM p GROUP BY who ORDER BY top DESC LIMIT 1", [["Tembusu", "1200"]]),
        ("SELECT who, MAX({}) AS paid FROM p GROUP BY who ORDER BY paid DESC LIMIT 1", [["Tembusu", "1200"]]),
        ("SELECT who FROM p GROUP BY who HAVING MAX({}) > 600 ORDER BY who", [["Seri"], ["Tembusu"]]),
        ("WITH g AS (SELECT who, MAX({}) m FROM p GROUP BY who) SELECT MAX(m) FROM g", [["1200"]]),
        ("SELECT MAX(m) FROM (SELECT MAX({}) m FROM p GROUP BY qty)", [["1200"]]),
        ("SELECT who FROM p ORDER BY COALESCE({}, 0) DESC LIMIT 1", [["Tembusu"]]),
        ("SELECT MAX(CASE WHEN qty = 1 THEN {} END) FROM p", [["1200"]]),
        ("SELECT who FROM p WHERE {} >= 1200", [["Tembusu"]]),
        ("SELECT who, RANK() OVER (ORDER BY {} DESC) r FROM p ORDER BY r LIMIT 1", [["Tembusu", "1"]]),
        ("SELECT who, FIRST_VALUE({0}) OVER (PARTITION BY who ORDER BY {0} DESC) f FROM p ORDER BY f DESC LIMIT 1", [["Tembusu", "1200"]]),
        ("SELECT SUM({} * qty) FROM p", [["2910"]]),
        ("SELECT SUM(a * q) FROM (SELECT {} AS a, qty AS q FROM p)", [["2910"]]),
        ("SELECT SUM(COALESCE({}, 0) * qty) FROM p", [["2910"]]),
        ("SELECT ROUND({}, 0) FROM p WHERE qty = 3", [["40"]]),
        ("SELECT a FROM (SELECT {} AS a FROM p UNION ALL SELECT qty FROM p) ORDER BY a DESC LIMIT 1", [["1200"]]),
        ("SELECT who FROM p x WHERE {} = (SELECT MAX({}) FROM p y WHERE y.qty = x.qty) AND qty = 1", [["Tembusu"]]),
        ("SELECT CASE WHEN {} > 499 THEN 'big' ELSE 'small' END c, COUNT(*) FROM p GROUP BY c ORDER BY c", [["big", "3"], ["small", "3"]]),
    ],
)
def test_the_text_is_refused_and_its_number_is_right(ask: Ask, sql: str, right: list[list[str]]) -> None:
    said = ask(sql.format(*["paid"] * 2), p=PAID)
    assert said.startswith("DENIED") and NUM in said, said
    assert rows(ask(sql.format(*[NUM] * 2))) == right


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT who, MAX(paid) AS top FROM p GROUP BY who ORDER BY top DESC LIMIT 1",
        "SELECT MAX(paid) FROM p",
        "SELECT SUM(CAST(REPLACE(paid, 'RM', '') AS REAL)) FROM p",
        "SELECT CAST(paid AS INTEGER) FROM p",
        "SELECT paid + 0 FROM p",
    ],
)
def test_two_units_are_never_put_together(ask: Ask, sql: str) -> None:
    said = ask(sql, p="who;paid\nSeri;RM 900\nSeri;RM 85\nTembusu;USD 800\nTembusu;USD 40\n")
    assert said.startswith("DENIED") and ("USD 800" in said or "'RM 900'" in said), said
    assert rows(ask("SELECT SUM(CAST(REPLACE(paid, 'RM', '') AS REAL)) FROM p WHERE paid LIKE 'RM%'")) == [["985"]]


def test_a_cast_reads_the_number_or_says_that_there_is_none(ask: Ask) -> None:
    """SQLite's own makes 1 of '1,200', 0 of 'USD 5', 2026 of 2026-01-05 and says nothing."""
    files = {"t": "k;x\n1;1,200.50\n2;7\n3;USD 5\n4;2026-01-05\n5;12 kg\n6;-\n7;(300.00)\n8;007\n9;1,5\n"}
    good = "SELECT k, CAST(x AS REAL) r, cast ( x as integer ) i, CAST(x AS DECIMAL(10, 2)) d FROM t WHERE k IN (1, 2, 6, 7, 8)"
    assert rows(ask(good, **files)) == [["1", "1200.5", "1200", "1200.5"], ["2", "7", "7", "7"], ["6", "", "", ""], ["7", "-300", "-300", "-300"], ["8", "7", "7", "7"]]
    for k, said in {3: "USD 5", 4: "no type for days", 5: "12 kg", 9: "1,5"}.items():
        for kind in ("REAL", "INT", "NUMERIC", "DATE", "FLOAT"):
            out = ask(f"SELECT SUM(CAST(REPLACE(x, '#', '') AS {kind})) FROM t WHERE k = {k}")
            assert out.startswith("DENIED") and said in out, out
    assert rows(ask("SELECT CAST(CAST(k AS INTEGER) AS TEXT) || '.' || 'CAST(x AS REAL)' FROM t LIMIT 1")) == [["1.CAST(x AS REAL)"]]
    head = ask("SELECT CAST(k AS INTEGER), SUM(CAST(k AS REAL)) FROM t").split("\n\n", 1)[1].splitlines()[0]
    assert head == "CAST(k AS INTEGER),SUM(CAST(k AS REAL))", "a column that got no name is called as it was written"


@pytest.mark.parametrize("sql", ["owed >= '1,200'", "owed = '1,200.00'", "'RM 900' < owed", "owed IN ('900', '1,200')", "owed BETWEEN '85' AND '1,200'", "SUM(owed) OVER () > '1.234,50'"])
def test_a_number_is_not_compared_with_a_text(ask: Ask, sql: str) -> None:
    """For SQLite every text is more than every number, so none of the customers owed '1,200' or more."""
    said = ask(f"SELECT no, {sql} AS x FROM t", t="no;owed\n1;1,200.00\n2;5,000\n")
    assert said.startswith("DENIED") and "a number is compared with the text" in said, said
    assert rows(ask("SELECT no FROM t WHERE owed >= '1200' AND owed <> '' AND owed <> 'none' AND owed LIKE '%00%' AND no LIKE '1%' ORDER BY no")) == [["1"]]


def test_a_text_that_is_put_into_a_form_for_numbers_is_said_too(ask: Ask) -> None:
    assert rows(ask("SELECT printf('RM %,.2f of %d%% %s', SUM(qty) * 1000.5, 9, 'x') FROM p", p=PAID)) == [["RM 9,004.50 of 9% x"]]
    assert "'RM 900.00'" in ask("SELECT printf('%.2f', paid) FROM p")
    assert "'RM 900.00'" in ask("SELECT format('%*d', 5, paid) FROM p")


@pytest.mark.parametrize(
    ("days", "use"),
    [
        (["31/01/2026", "05/12/2026", "14/06/2026"], "dmy"),
        (["1/31/2026", "12/5/2026", "6/14/2026"], "mdy"),
        (["31-Jan-26", "5-Dec-26", "14-Jun-26"], "dmy"),
        (["2026/1/31", "2026/12/5", "2026/6/14"], "ymd"),
        (["31.01.2026 09:05", "05.12.2026 21:30", "14.06.2026 00:00"], "dmy"),
        (["January 31, 2026", "Dec 5, 2026", "June 14, 2026"], "mdy"),
        (["2026-01-31", "05/12/2026", "14/06/2026"], "dmy"),
    ],
)
def test_days_as_people_write_them(ask: Ask, days: list[str], use: str) -> None:
    table = [["who", "due"], ["Seri", days[0]], ["Tembusu", days[1]], ["Ara", days[2]], ["Mei", "N/A"]]
    for sql in (
        "SELECT who FROM inv ORDER BY due DESC LIMIT 1", "SELECT MAX(due) FROM inv", "SELECT who FROM inv WHERE due < '2026-07-01'", "SELECT who FROM inv WHERE due = '2026-01-31'",
        "SELECT MIN(d) FROM (SELECT who, MAX(due) d FROM inv GROUP BY who)", "SELECT julianday('2026-12-27') - due FROM inv",
    ):  # fmt: skip
        said = ask(sql, inv=table)
        assert said.startswith("DENIED") and f'{use}("due")' in said, said
    day = f'{use}("due")'
    assert rows(ask(f"SELECT who FROM inv WHERE due IS NOT NULL ORDER BY {day}")) == [["Seri"], ["Ara"], ["Tembusu"]]
    assert rows(ask(f"SELECT who FROM inv WHERE {day} < '2026-07-01' ORDER BY 1")) == [["Ara"], ["Seri"]]
    assert rows(ask(f"SELECT CAST(julianday('2026-12-27') - julianday(date({day})) AS INTEGER) FROM inv WHERE who = 'Tembusu'")) == [["22"]]


def test_a_day_that_cannot_be_read_is_said_and_never_left_out(ask: Ask) -> None:
    table = {"inv": "who;due\nSeri;05/12/2026\nTembusu;31/01/2026\n"}
    for sql in ("SELECT who FROM inv WHERE julianday(due) < 9e9", "SELECT date(due) FROM inv", "SELECT strftime('%Y', due) FROM inv"):
        assert "cannot read '05/12/2026'" in ask(sql, **table)
    assert "31/01/2026" in ask('SELECT mdy("due") FROM inv')
    both = ask("SELECT MAX(due) FROM inv", inv="who;due\nSeri;05/12/2026\nTembusu;01/06/2026\n")
    assert 'dmy("due") if the day comes first or mdy("due") if the month comes first' in both
    missing = ask("SELECT COUNT(due), MAX(due), SUM(due >= '2026-07-01') FROM inv", inv="who;due\nSeri;2026-07-15\nAra;N/A\nMei;TBC\nTembusu;2026-03-01\n")
    assert rows(missing) == [["2", "2026-07-15", "1"]] and "2 of 4 cells hold none of it, for example 'N/A'" in missing


CODES = "who;week;invoice;qty\nSeri;W9;KS-00039;1\nSeri;W1;KS-00011;2\nTembusu;W10;KS-00140;3\nAra;W2;KS-00012;4\n"


def test_codes_go_by_their_number_or_are_refused(ask: Ask) -> None:
    assert rows(ask("SELECT week, SUM(qty) FROM c GROUP BY week ORDER BY week", c=CODES)) == [["W1", "2"], ["W2", "4"], ["W9", "1"], ["W10", "3"]]
    assert rows(ask("SELECT MAX(week), MIN(invoice), MAX(invoice) FROM c")) == [["W10", "KS-00011", "KS-00140"]]
    assert rows(ask("SELECT who FROM c WHERE week BETWEEN 'W9' AND 'W12' ORDER BY who")) == [["Seri"], ["Tembusu"]]
    assert rows(ask("WITH t AS (SELECT DISTINCT week AS w FROM c) SELECT w FROM t WHERE 'W8' < w ORDER BY w DESC")) == [["W10"], ["W9"]]
    assert rows(ask("SELECT who, MAX(invoice) i FROM c GROUP BY who ORDER BY i DESC LIMIT 1")) == [["Tembusu", "KS-00140"]], "as long as they are, letters are right"
    use = "CAST(REPLACE(\"week\", 'W', '') AS INTEGER)"
    for sql in (
        "SELECT who, MAX(week) AS w FROM c GROUP BY who ORDER BY w DESC", "SELECT who FROM c GROUP BY who HAVING MAX(week) > 'W5'", "SELECT who FROM c ORDER BY COALESCE(week, 'W0')",
        "SELECT week FROM c UNION ALL SELECT who FROM c ORDER BY 1", "SELECT who FROM c WHERE week > 9", "SELECT who FROM c WHERE who < week", "SELECT week * 2 FROM c",
        "SELECT MAX(week, 'W3') FROM c", "SELECT week FROM c ORDER BY week COLLATE NOCASE",
    ):  # fmt: skip
        said = ask(sql)
        assert said.startswith("DENIED") and use in said, (sql, said)
    assert rows(ask(f"SELECT who, MAX({use}) AS week FROM c GROUP BY who ORDER BY week DESC")) == [["Tembusu", "10"], ["Seri", "9"], ["Ara", "2"]]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT who FROM c WHERE invoice > 'KS-9'", "SELECT who FROM c WHERE invoice >= 'KS-012'", "SELECT who FROM c GROUP BY who HAVING MIN(invoice) < 'KS-1000'",
        "SELECT who FROM d WHERE due >= '2026-7-1'", "SELECT who FROM d WHERE due < '01/07/2026'", "SELECT who FROM d WHERE due BETWEEN '2026-01-01' AND '2026-9-30'",
        "SELECT who FROM c WHERE week = 9", "SELECT who FROM c WHERE invoice IN (11, 12)", "SELECT who FROM d WHERE due <> 2026", "SELECT who FROM c WHERE 9 = week",
        "SELECT invoice + 0 FROM c", "SELECT who FROM c WHERE invoice > 100", "SELECT due - 1 FROM d", "SELECT c.who FROM c, d WHERE c.qty > d.due", "SELECT AVG(who * 1.0) FROM c",
    ],
)  # fmt: skip
def test_text_is_compared_with_a_text_of_its_form_and_never_with_a_number(ask: Ask, sql: str) -> None:
    said = ask(sql, c=CODES, d="who;due\nSeri;2026-07-15\nAra;2026-03-01\n")
    assert said.startswith("DENIED") and ("is text" in said or "compared as text" in said or "holds codes" in said), said


CLEAN = """SELECT customer, COUNT(*) n, ROUND(SUM(balance), 2) owed, MAX(days_late) worst, MIN(due_on) first_due FROM inv WHERE status <> 'paid' GROUP BY customer ORDER BY owed DESC
SELECT customer, SUM(balance) AS balance FROM inv GROUP BY customer ORDER BY balance DESC LIMIT 5
SELECT CASE WHEN days_late > 90 THEN 'over 90' WHEN days_late > 30 THEN '31-90' ELSE '0-30' END AS bucket, COUNT(*) n, SUM(balance) total FROM inv GROUP BY bucket ORDER BY bucket
SELECT invoice_no, customer FROM inv WHERE due_on < '2026-07-01' AND status = 'open' ORDER BY due_on, invoice_no
SELECT invoice_no FROM inv WHERE due_on BETWEEN '2026-01-01' AND '2026-03-31' ORDER BY customer, due_on DESC
SELECT SUBSTR(due_on, 1, 7) AS month, SUM(balance) total FROM inv GROUP BY month HAVING month >= '2026-02' ORDER BY month
SELECT strftime('%Y-%m', due_on) m, COUNT(*) FROM inv GROUP BY 1 ORDER BY 1
SELECT invoice_no, CAST(julianday('2026-12-27') - julianday(due_on) AS INTEGER) AS late FROM inv ORDER BY late DESC LIMIT 3
SELECT i.customer, SUM(i.balance) AS owed, l.limit_rm, ROUND(100.0 * SUM(i.balance) / l.limit_rm, 1) AS pct FROM inv i JOIN limits l ON l.customer = i.customer GROUP BY i.customer, l.limit_rm HAVING SUM(i.balance) > l.limit_rm ORDER BY pct DESC
WITH t AS (SELECT customer, SUM(balance) s FROM inv GROUP BY customer), r AS (SELECT customer, s, RANK() OVER (ORDER BY s DESC) AS place FROM t) SELECT place, customer, ROUND(100.0 * s / (SELECT SUM(s) FROM t), 1) share FROM r WHERE place <= 3 ORDER BY place
SELECT customer, COALESCE(NULLIF(note, ''), 'none') note, COUNT(*) n FROM inv GROUP BY customer, note ORDER BY customer, note
SELECT customer, GROUP_CONCAT(invoice_no, '; ') list FROM (SELECT * FROM inv ORDER BY due_on) GROUP BY customer ORDER BY customer
SELECT customer, balance, SUM(balance) OVER (PARTITION BY customer ORDER BY due_on, invoice_no) run FROM inv ORDER BY customer, due_on, invoice_no
SELECT customer, 'Total' AS what, SUM(balance) v FROM inv GROUP BY customer UNION ALL SELECT 'All', 'Total', SUM(balance) FROM inv ORDER BY v DESC
SELECT l.customer FROM limits l LEFT JOIN inv i ON i.customer = l.customer AND i.status = 'open' WHERE i.customer IS NULL ORDER BY l.customer
SELECT customer, SUM(CASE WHEN status = 'open' THEN balance ELSE 0 END) open_rm, SUM(CASE WHEN status = 'part' THEN balance ELSE 0 END) part_rm FROM inv GROUP BY customer ORDER BY open_rm + part_rm DESC
SELECT week, SUM(balance) s FROM inv WHERE week >= 'W10' GROUP BY week ORDER BY week
SELECT due_on, date(due_on, '+30 days') AS new_due FROM inv WHERE date(due_on, '+30 days') > '2026-12-27' ORDER BY new_due
SELECT customer FROM limits WHERE customer IN (SELECT customer FROM inv GROUP BY customer HAVING SUM(balance) > 5000) ORDER BY limit_rm DESC, customer
SELECT a.customer, a.balance - b.balance AS diff FROM inv a JOIN inv b ON a.customer = b.customer AND a.invoice_no < b.invoice_no ORDER BY diff DESC LIMIT 5
SELECT x.customer FROM (SELECT customer, SUM(balance) s FROM inv GROUP BY customer) x WHERE x.s = (SELECT MAX(s) FROM (SELECT SUM(balance) s FROM inv GROUP BY customer))
SELECT "customer", "balance" FROM "inv.csv" WHERE "status" = "open" ORDER BY "balance" DESC LIMIT 2
SELECT (days_late > 90) * balance AS old FROM inv ORDER BY old DESC LIMIT 1
SELECT customer, COUNT(*) FILTER (WHERE status = 'open') AS n FROM inv GROUP BY customer ORDER BY n DESC, customer
SELECT invoice_no, balance - LAG(balance) OVER (ORDER BY due_on, invoice_no) step FROM inv ORDER BY due_on, invoice_no LIMIT 4
SELECT 80 * 11.5 AS a, 80 * 11.5 + 68 * 31 AS total
SELECT customer FROM limits ORDER BY LENGTH(customer) DESC, customer COLLATE NOCASE
SELECT * FROM (VALUES (1, 'a'), (2, 'b')) ORDER BY column1 DESC
SELECT i.*, l.limit_rm FROM inv AS i INNER JOIN limits AS l USING (customer) ORDER BY i.balance DESC LIMIT 2
SELECT ROUND(AVG(balance), 2) AS "Average (RM)", MAX(balance) - MIN(balance) AS "Range" FROM inv""".splitlines()


def test_what_is_asked_of_clean_tables_is_never_refused(ask: Ask) -> None:
    """A brake that stops good work is a fault of its own. Each query is followed to its end too, and not only let through."""
    dice = random.Random(4)
    names = ["Seri Maju", "Tembusu", "\u5409\u9686\u8d38\u6613", "Shop 9, KL", "Shop 10, KL", "Ah Seng & Sons", "3M", "7-Eleven", "O'Brien"]
    inv: list[list[Any]] = [["invoice_no", "customer", "due_on", "balance", "days_late", "status", "phone", "note", "week"]]
    for n in range(1, 200):
        inv.append([f"KS-{n:05}", dice.choice(names), f"2026-{dice.randint(1, 12):02}-{dice.randint(1, 28):02}", f"{dice.uniform(10, 9000):,.2f}", dice.randint(-20, 200), dice.choice(["paid", "open", "part"]), "+60123456789", dice.choice(["", "called", "-", "N/A"]), f"W{dice.randint(1, 52):02}"])
    limits = [["customer", "limit_rm", "since"], *([name, dice.randint(1, 9) * 1000, "2020-01-01"] for name in names)]
    assert ask("SELECT phone FROM inv LIMIT 1", inv=inv, limits=limits).endswith("+60123456789\n"), "a telephone number is no number"
    named: dict[str, table_text.Named] = {}
    ws: SpaceWorkspace = ask.ws  # type: ignore[attr-defined]
    for table in table_calc._tables(ws):
        table_calc._read(ws, table)
        named[table.name] = named[table.path] = list(zip(table.columns, table.kinds, strict=True))
    for sql in CLEAN:
        assert not ask(sql).startswith("DENIED"), (sql, ask(sql))
        table_text.Check(named).query(sqlglot.parse_one(sql, read="sqlite"), {}, None)


def test_what_cannot_be_followed_is_refused_only_where_it_matters(ask: Ask) -> None:
    sql = "SELECT * FROM p NATURAL JOIN q"
    assert rows(ask(sql, p="who;n\nSeri;5\n", q="who;m\nSeri;6\n")) == [["Seri", "5", "6"]]
    said = ask(sql, q="who;m\nSeri;RM 1,200\n")
    assert said.startswith("DENIED") and "cannot be checked" in said and "RM 1,200" in said


FORMS: dict[str, Callable[[float], str]] = {
    "plain": lambda v: f"{v:,.2f}",
    "rm": lambda v: ("-" if v < 0 else "") + f"RM {abs(v):,.2f}",
    "short": lambda v: f"R{v:g}",
    "behind": lambda v: f"{v:g} kg",
    "books": lambda v: f"({-v:.2f})" if v < 0 else f"{v:.2f}",
    "percent": lambda v: f"{v:g}%",
    "code": lambda v: f"W{abs(int(v))}",
}


def _asked(form: str, table: list[tuple[str, float, int]], line: float) -> dict[str, Callable[[list[list[str]]], bool]]:
    """Each query with what is right for its answer, worked out here from the numbers themselves."""
    top = {who: max(v for w, v, _ in table if w == who) for who, _, _ in table}
    low = {who: min(v for w, v, _ in table if w == who) for who, _, _ in table}
    return {
        "SELECT who, MAX(amt) t FROM t GROUP BY who ORDER BY t DESC LIMIT 1": lambda got: top[got[0][0]] == max(top.values()),
        f"SELECT who FROM t GROUP BY who HAVING MAX(amt) > {line:g}": lambda got: {g[0] for g in got} == {w for w, v in top.items() if v > line},
        f"SELECT COUNT(*) FROM t WHERE amt >= '{FORMS[form](line)}'": lambda got: int(got[0][0]) == sum(v >= line for _, v, _ in table),
        "SELECT SUM(amt * qty) FROM t": lambda got: float(got[0][0]) == pytest.approx(sum(v * q for _, v, q in table)),
        "SELECT SUM(a) FROM (SELECT amt AS a FROM t UNION ALL SELECT qty FROM t)": lambda got: float(got[0][0]) == pytest.approx(sum(v + q for _, v, q in table)),
        "SELECT qty FROM t ORDER BY amt DESC, qty DESC": lambda got: [int(g[0]) for g in got] == [q for _, _, q in sorted(table, key=lambda r: (r[1], r[2]), reverse=True)],
        "WITH g AS (SELECT who, MIN(amt) m FROM t GROUP BY who) SELECT COUNT(*) FROM g a JOIN g b ON a.m < b.m": lambda got: int(got[0][0]) == sum(x < y for x in low.values() for y in low.values()),
    }


def test_random_tables_get_the_right_figure_or_none(ask: Ask) -> None:
    """Refused is fine, but a table of clean numbers is refused only where a number is put beside a text."""
    dice, answered, refused = random.Random(2712), 0, 0
    for turn in range(280):
        form = list(FORMS)[turn % len(FORMS)]
        table = []
        for _ in range(dice.randint(2, 9)):
            value = dice.choice([5, 9, 10, 85, 90, 900, 1000, 1200, 0.5, 250.5, 12000]) * (-1 if form in ("plain", "rm", "books") and dice.random() < 0.2 else 1)
            table.append((dice.choice("ABC"), float(abs(int(value))) if form == "code" else value, dice.randint(1, 9)))
        for sql, right in _asked(form, table, dice.choice(table)[1]).items():
            out = ask(sql, t=[["who", "amt", "qty"], *([who, FORMS[form](v), q] for who, v, q in table)])
            if out.startswith("DENIED"):
                assert form != "plain" or "'" in sql, (sql, table, out)
                refused += 1
            else:
                assert right(rows(out)), (form, sql, table, out)
                answered += 1
    assert answered > 400 and refused > 400, (answered, refused)
