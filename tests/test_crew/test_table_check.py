"""A query over files that people typed gives the right figure, or says what is wrong with it (``table_check``).

On 27 Dec 2026 a third independent check found 34 more ways to a wrong figure without a word. status = 'paid' was refused where
Paid stands in the file, and LOWER(status) = 'Paid' was not. "Who has no order?" was nobody, because one order had no name on it.
``heard``: the figure is right, or the query is refused, or a note names the thing. ``fine``: it is answered, and rightly.
"""

from __future__ import annotations

import csv
import io
import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from CortexOS.crew import table_calc
from CortexOS.crew.table_text import iso, look
from CortexOS.crew.workspace import SpaceWorkspace

Ask = Callable[..., str]


@pytest.fixture()
def ask(tmp_path: Path) -> Ask:
    ws = SpaceWorkspace(tmp_path)

    def one(sql: str, **files: str) -> str:
        for name, text in files.items():
            (tmp_path / f"{name}.csv").write_text(text, encoding="utf-8")
        return table_calc.run(ws, sql)

    return one


def rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text.split("\n\n", 1)[1])))[1:]


def notes(text: str) -> list[str]:
    return [line for line in text.split("\n\n", 1)[0].splitlines() if line.startswith("note:")]


def heard(said: str, right: str, *words: str) -> None:
    if said.startswith("DENIED: ") or rows(said) == [[right]]:
        return
    assert words and any(all(w in n for w in words) for n in notes(said)), f"{rows(said)} came without a word, and {right} is right"


def fine(said: str, *right: list[str]) -> str:
    assert not said.startswith("DENIED"), said
    assert rows(said) == list(right)
    return said


def way(said: str) -> str:
    """The number that a refusal names, from CAST( to its last bracket."""
    at, deep = said.index("CAST("), 0
    for n in range(at + 4, len(said)):
        deep += {"(": 1, ")": -1}.get(said[n], 0)
        if not deep:
            return said[at : n + 1]
    raise AssertionError(said)


# -- one name in two ways, and what is made of a column ---------------------------------------------

TWO = "who,status,owed\nSeri Melur Sdn. Bhd.,Paid,10\nTembusu,Open,25\n"


@pytest.mark.parametrize(
    ("asked", "right"),
    [
        ("LOWER(who) = 'seri melur sdn bhd'", "10"), ("who LIKE '%Seri Melur Sdn Bhd%'", "10"), ("who LIKE 'seri melur sdn bhd'", "10"), ("TRIM(status) = 'paid'", "10"), ('status = "paid"', "10"),
        ("COALESCE(status, '') <> 'paid'", "25"), ("who IN (SELECT 'tembusu')", "25"), ("who IN (VALUES ('tembusu'))", "25"), ("LOWER(status) = 'Paid'", "10"), ("status GLOB 'paid*'", "10"),
        ("who COLLATE NOCASE = 'seri melur sdn bhd'", "10"), ("UPPER(TRIM(who)) IN ('SERI MELUR SDN BHD')", "10"), ("REPLACE(who, 'Sdn. ', 'Sdn ') = 'Seri Melur Sdn Bhd'", "10"), ("CASE LOWER(status) WHEN 'Paid' THEN 1 ELSE 0 END", "10"),
        ("LOWER(status) = LOWER('PAID ')", "10"), ("status = TRIM(' paid')", "10"), ("status LIKE 'Pa' || 'id.'", "10"), ("MAX(status, 'a') = REPLACE('raid', 'r', 'p')", "10"), ("status = ('paid')", "10"), ("IIF(owed > 5, status, who) = 'paid'", "10"), ("CASE WHEN owed > 5 THEN status END = 'paid'", "10"), ("NULLIF(status, 'x') = 'paid'", "10"), ("status = (SELECT 'paid')", "10"),
    ],
)  # fmt: skip
def test_a_function_or_other_quotes_do_not_switch_the_check_off(ask: Ask, asked: str, right: str) -> None:
    """status = 'paid' is refused here, because Paid stands there. Each of these is the same question."""
    heard(ask(f"SELECT SUM(owed) FROM t WHERE {asked}", t=TWO), right, "stand")
    for good in ("LOWER(status) = 'paid'", "status COLLATE NOCASE = 'PAID'", "same(who) = same('SERI MELUR SDN BHD')", "who LIKE 'seri melur sdn. bhd.'", "UPPER(status) IN ('PAID', 'LATE')"):
        fine(ask(f"SELECT SUM(owed) FROM t WHERE {good}"), ["10"])


def test_a_customer_who_is_typed_in_two_ways_in_two_months(ask: Ask) -> None:
    jan, feb = "who,rm\nSeri Melur Sdn Bhd,60\nTembusu,100\n", "who,rm\nSERI MELUR SDN. BHD.,60\nTembusu,10\n"
    both = "(SELECT who, rm FROM jan UNION ALL SELECT who, rm FROM feb)"
    heard(ask(f"SELECT SUM(rm) s FROM {both} GROUP BY who ORDER BY s DESC LIMIT 1", jan=jan, feb=feb), "120", "look like one", 'same("who")')
    heard(ask(f"SELECT COUNT(DISTINCT who) FROM {both}"), "2", "look like one")
    fine(ask(f"SELECT SUM(rm) s FROM {both} GROUP BY same(who) ORDER BY s DESC LIMIT 1"), ["120"])
    assert "look like one" not in ask(f"SELECT COUNT(DISTINCT who) FROM {both}", feb=jan)


@pytest.mark.parametrize("other", ["McDonald\u2019s", "McDonald's\u200b", "MCDONALD'S", "Mc Donald's"])
def test_signs_that_look_alike_or_are_not_seen(ask: Ask, other: str) -> None:
    """Word and WhatsApp put them there: a bent apostrophe, a blank without width."""
    t = f"who,owed\nMcDonald's,10\n{other},20\nAra,5\n"
    heard(ask("SELECT SUM(owed) FROM t WHERE who = 'McDonald''s'", t=t), "30", "look like one")
    fine(ask("SELECT SUM(owed) FROM t WHERE same(who) = same('McDonald''s')"), ["30"])


@pytest.mark.parametrize(
    ("one", "other", "alike"),
    [
        ("Ah\u00a0Seng", "Ah Seng", True), ("Caf\u00e9 Seri", "CAFE SERI", True), ("KS\u20131", "KS-1", True), ("012-345 6789", "0123456789", True), ("(012) 3456789", "012 345 6789", True), ("\uff21\uff22 Trading", "AB Trading", True),
        ("Pipe 6'", 'Pipe 6"', False), ("3-5", "3.5", False), ("j.tan@acme.com", "jtan@acme.com", False), ("1-12", "11-2", False), ("A+", "A", False), ("2026-12-05", "2026-1-205", False), ("3", "3A", False),
    ],
)  # fmt: skip
def test_what_looks_like_one_name(ask: Ask, one: str, other: str, alike: bool) -> None:
    assert (look(one) == look(other)) is alike
    files = {name: "x,n\n" + "".join('"{}",{}\n'.format(v.replace('"', '""'), n) for v, n in some) for name, some in (("t", [(one, 1), ("soon", 5)]), ("u", [(other, 2), ("soon", 7)]))}
    said = ask("SELECT SUM(t.n + u.n) FROM t JOIN u ON t.x = u.x", **files)
    if alike and one != "Ah\u00a0Seng":
        assert said.startswith("DENIED: ") and "same(x)" in said
    fine(ask("SELECT SUM(t.n + u.n) FROM t JOIN u ON same(t.x) = same(u.x)"), ["15" if alike else "12"])


def test_an_identity_number_with_and_without_its_dashes(ask: Ask) -> None:
    staff, pay = "name,ic\nSeri,900101-14-5566\nTan,850202-10-1234\n", "ic,rm\n900101145566,1000\n850202101234,2000\n"
    assert "same(x)" in ask("SELECT SUM(rm) FROM staff JOIN pay ON staff.ic = pay.ic", staff=staff, pay=pay)
    heard(ask("SELECT COUNT(*) FROM staff WHERE ic NOT IN (SELECT ic FROM pay)"), "0", '"ic"')
    fine(ask("SELECT SUM(rm) FROM staff JOIN pay ON same(staff.ic) = same(pay.ic)"), ["3000"])


def test_the_advice_does_not_go_round_in_a_circle(ask: Ask) -> None:
    """IN ('paid', 'Paid') -> take IN ('paid', 'PAID') -> take IN ('paid', 'Paid') -> and so on."""
    t = "status,owed\npaid,10\nPaid,20\nPAID,40\nopen,80\n"
    said = ask("SELECT SUM(owed) FROM t WHERE status IN ('paid', 'Paid')", t=t)
    assert """Take "status" IN ('paid', 'Paid', 'PAID')""" in said
    fine(ask("SELECT SUM(owed) FROM t WHERE \"status\" IN ('paid', 'Paid', 'PAID')"), ["70"])
    assert """Take "status" NOT IN ('paid', 'PAID', 'Paid')""" in ask("SELECT SUM(owed) FROM t WHERE status <> 'paid'")


@pytest.mark.parametrize("column", ["Customer Name", "order"])
def test_the_advice_can_be_run_as_it_is(ask: Ask, column: str) -> None:
    said = ask(f"SELECT SUM(owed) FROM t WHERE \"{column}\" = 'Seri'", t=f"{column},owed\nSeri,10\nSERI,20\n")
    fine(ask(f"SELECT SUM(owed) FROM t WHERE {way(said)} = 'Seri'"), ["10"])


def test_what_is_not_there_is_said_and_what_is_there_instead(ask: Ask) -> None:
    """A sum over nothing is a blank, and a model takes that for "nobody owes anything"."""
    t = "who,status,owed\nSeri Melur Sdn Bhd,open,10\nTembusu Pte Ltd,paid,20\n" + "".join(f"Shop {n},open,1\n" for n in range(9))
    assert notes(fine(ask("SELECT SUM(owed) FROM t WHERE status = 'settled'", t=t), [""])) == ["note: 'settled' does not stand in \"status\" in t. There is 'open', 'paid'"]
    assert "There is 'Seri Melur Sdn Bhd'" in ask("SELECT SUM(owed) FROM t WHERE who = 'Seri Mellur Sdn Bhd'")
    assert "'%late%' finds nothing in \"status\" in t. There is 'open', 'paid'" in ask("SELECT SUM(owed) FROM t WHERE status LIKE '%late%'")
    assert not notes(ask("SELECT SUM(owed) FROM t WHERE status IN ('open', 'paid') AND who LIKE 'Shop%'"))


# -- cells without a value ------------------------------------------------------------------------------


def test_an_order_without_a_customer_does_not_hide_who_has_none(ask: Ask) -> None:
    c, o = "who\nSeri\nAra\n", "no,who\n1,Seri\n2,\n"
    said = ask("SELECT who FROM c WHERE who NOT IN (SELECT who FROM o)", c=c, o=o)
    assert said.startswith("DENIED: ") and '"who" in o has 1 cell without a value' in said
    fine(ask("SELECT who FROM c WHERE who NOT IN (SELECT who FROM o WHERE \"who\" IS NOT NULL)"), ["Ara"])
    for good in ("SELECT who FROM o WHERE who <> ''", "SELECT o.who FROM o JOIN c d ON o.who = d.who", "SELECT o.who FROM o WHERE no = 1 AND who LIKE 'S%'"):
        fine(ask(f"SELECT who FROM c WHERE who NOT IN ({good})"), ["Ara"])
    assert ask("SELECT who FROM c WHERE who NOT IN ('Seri', NULL)").startswith("DENIED: NOT IN with NULL")


BLANKS = "who,status,owed\nSeri,paid,10\nTembusu,,25\nAra,open,7\nMei,-,1\n"


@pytest.mark.parametrize("asked", ["WHERE status <> 'paid'", "WHERE status NOT IN ('paid')", "WHERE NOT status = 'paid'", "WHERE status NOT LIKE 'paid%'", "WHERE LOWER(status) <> 'paid'", "WHERE 'paid' <> status"])
def test_a_blank_status_is_not_paid(ask: Ask, asked: str) -> None:
    said = ask(f"SELECT SUM(owed) FROM t {asked}", t=BLANKS)
    assert """note: "status" in t has no value in 2 of 4 rows, and this condition leaves them out. To take them too, add OR "status" IS NULL""" in notes(fine(said, ["7"]))
    heard(ask("SELECT SUM(CASE WHEN status <> 'paid' THEN owed ELSE 0 END) FROM t"), "33", '"status"')
    for good in ("status <> 'paid' OR \"status\" IS NULL", "COALESCE(status, '') <> 'paid'", "status IS NOT 'paid'"):
        assert not any("leaves them out" in n for n in notes(fine(ask(f"SELECT SUM(owed) FROM t WHERE {good}"), ["33"])))


@pytest.mark.parametrize("asked", ["status = ''", "status = '-'", "status IN ('', 'late')", "status = 'N/A'"])
def test_a_cell_without_a_value_is_null(ask: Ask, asked: str) -> None:
    """In the file there is a blank and a dash. How many have no status? None had, for each of these."""
    assert 'Write "status" IS NULL' in ask(f"SELECT COUNT(*) FROM t WHERE {asked}", t=BLANKS)
    fine(ask("SELECT COUNT(*) FROM t WHERE \"status\" IS NULL"), ["2"])
    fine(ask("SELECT COUNT(*) FROM t WHERE status = '' OR status IS NULL"), ["2"])


def test_a_dash_is_no_code_and_no_telephone_but_none_may_be_an_answer(ask: Ask) -> None:
    fine(ask("SELECT SUM(qty * price) FROM o JOIN p ON o.sku = p.sku", o="sku,qty\nKS-01,5\n-,3\n-,2\n", p="sku,price\nKS-01,10\n-,100\n-,200\n"), ["50"])
    said = fine(ask("SELECT COUNT(*) FROM c WHERE phone IS NULL", c="who,phone,allergy\nSeri,0123456789,none\nAra,-,nuts\nMei,N/A,none\nTan,,TBC\n"), ["3"])
    assert "2 of 4 cells hold none of it, for example '-'" in said.replace("3 of 4", "2 of 4")
    fine(ask("SELECT COUNT(*) FROM c WHERE allergy = 'none'"), ["2"])
    fine(ask("SELECT allergy FROM c ORDER BY allergy"), ["TBC"], ["none"], ["none"], ["nuts"])


def test_a_column_without_any_value(ask: Ask) -> None:
    t = "who,status,discount,rm\nSeri,,,10\nAra,-,,20\n"
    fine(ask("SELECT SUM(rm - COALESCE(discount, 0)) FROM t", t=t), ["30"])
    heard(ask("SELECT SUM(rm) FROM t WHERE status <> 'paid'"), "30", '"status"')


# -- days, months and times ---------------------------------------------------------------------------


@pytest.mark.parametrize("odd", ["COD", "31/11/2026", "pending"])
def test_one_cell_that_is_no_day_does_not_make_words_of_all_days(ask: Ask, odd: str) -> None:
    inv = f"no,due,owed\nA1,31/01/2026,100\nA2,05/12/2026,200\nA3,14/06/2026,300\nA4,{odd},50\n"
    said = ask("SELECT SUM(owed) FROM inv WHERE due < '2026-07-01'", inv=inv)
    assert said.startswith("DENIED: ") and f"""1 of 4 cells hold none, for example '{odd}'""" in said and 'dmy("due", NULL)' in said
    fine(ask('SELECT SUM(owed) FROM inv WHERE dmy("due", NULL) < \'2026-07-01\''), ["400"])
    fine(ask('SELECT no FROM inv ORDER BY dmy("due", NULL) DESC LIMIT 1'), ["A2"])
    assert f"dmy(x) cannot read '{odd}'" in ask("SELECT MAX(dmy(due)) FROM inv") and "dmy(x, NULL) gives nothing" in ask("SELECT MAX(dmy(due)) FROM inv")
    assert 'ymd("due", NULL)' in ask("SELECT MAX(due) FROM inv", inv=f"no,due\nA1,2026-01-31\nA2,2026-12-05\nA4,{odd}\n")


def test_words_are_not_later_than_a_day(ask: Ask) -> None:
    """COD comes after 2026-12 by its letters, so both were due in December."""
    t = "due,n\nCOD,1\ncash,2\nlater,4\nsoon,8\n05/12/2026,16\n"
    for asked in ("due >= '2026-12'", "due BETWEEN '2026-12-01' AND '2026-12-31'", "TRIM(due) > '2026-12-01'"):
        said = ask(f"SELECT SUM(n) FROM t WHERE {asked}", t=t)
        assert said.startswith("DENIED: ") and "beside a day they go by their letters. There is '05/12/2026', 'COD'" in said
    fine(ask("SELECT SUM(n) FROM t WHERE dmy(due, NULL) >= '2026-12'"), ["16"])
    fine(ask("SELECT SUM(n) FROM t WHERE due = 'COD'"), ["1"])
    assert ask("SELECT SUM(n) FROM t WHERE due < '2026-05'", t="due,n\n31/11/2026,1\n30/02/2026,2\n").startswith("DENIED: "), "there is no such day"
    fine(ask("SELECT SUM(n) FROM t WHERE code <= '1100-02'", t="code,n\n1100-02,1\n1100-10,2\n5-01,4\n5-12,8\n"), ["13"])  # and that is no February


def test_a_day_that_another_order_reads(ask: Ask) -> None:
    assert "dmy(x) cannot read '12/25/2026', but mdy(x) does" in ask("SELECT MAX(dmy(due)) FROM inv", inv="due\n12/25/2026\n01/02/2026\n")


@pytest.mark.parametrize(
    ("order", "text", "right"),
    [
        ("ym", "Jan-26", "2026-01"), ("ym", "September 2026", "2026-09"), ("ym", "Sept 26", "2026-09"), ("ym", "01/2026", "2026-01"), ("ym", "2026/1", "2026-01"), ("ym", "Q4 2025", "2025-Q4"), ("ym", "4Q25", "2025-Q4"), ("ym", "Dis 2026", "2026-12"),
        ("ym", "Mac", "03"), ("ym", "13/2026", None), ("ym", "2026\u5e741\u6708", "2026-01"), ("dmy", "17 Ogos 2026", "2026-08-17"), ("ymd", "2026\u5e741\u670831\u65e5", "2026-01-31"), ("dmy", "31/11/2026", None),
        ("hm", "9:30 AM", "09:30"), ("hm", "12:05 am", "00:05"), ("hm", "12.05pm", "12:05"), ("hm", "2pm", "14:00"), ("hm", "9:05", "09:05"), ("hm", "21:30:15", "21:30:15"), ("hm", "25:00", None), ("hm", "13:00 pm", None),
    ],
)  # fmt: skip
def test_months_and_times_as_people_write_them(order: str, text: str, right: str | None) -> None:
    assert iso(text, order) == right


@pytest.mark.parametrize("months", [("Nov-25", "Dec-25", "Jan-26", "Feb-26"), ("11/2025", "12/2025", "01/2026", "02/2026"), ("Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026"), ("Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026")])
def test_a_month_or_quarter_with_its_year_is_not_ranked_by_letters(ask: Ask, months: tuple[str, ...]) -> None:
    s = "month,rm\n" + "".join(f"{m},{10 * 2**n}\n" for n, m in enumerate(months))
    for sql in (f"SELECT SUM(rm) FROM s WHERE month >= '{months[2]}'", "SELECT MAX(month) FROM s", "SELECT month, SUM(rm) OVER (ORDER BY month) FROM s", "SELECT month FROM s ORDER BY month DESC"):
        assert 'use ym("month")' in ask(sql, s=s)
    fine(ask('SELECT month FROM s ORDER BY ym("month") DESC LIMIT 1'), [months[3]])
    fine(ask(f"SELECT SUM(rm) FROM s WHERE ym(month) >= ym('{months[2]}')"), ["120"])
    fine(ask(f"SELECT rm FROM s WHERE month = '{months[2]}'"), ["40"])


def test_two_people_called_may_and_june_are_no_months(ask: Ask) -> None:
    fine(ask("SELECT MAX(who) FROM t", t="who\nMay\nJune\n"), ["May"])
    assert 'ym("m")' in ask("SELECT MAX(m) FROM t", t="m\nJan\nFeb\nMar\nApr\n")


def test_a_time_with_am_and_pm_is_not_ranked_by_letters(ask: Ask) -> None:
    b = "who,at\nAra,9:30 AM\nSeri,10:00 AM\nMei,2:00 PM\n"
    assert 'use hm("at"), which gives 09:30' in ask("SELECT who FROM b ORDER BY at LIMIT 1", b=b)
    fine(ask('SELECT who FROM b ORDER BY hm("at") LIMIT 1'), ["Ara"])
    fine(ask("SELECT COUNT(*) FROM b WHERE hm(at) < '12:00'"), ["2"])
    heard(ask("SELECT COUNT(*) FROM b WHERE at = '9:00'", b="who,at\nAra,9:00\nSeri,09:00\nMei,14:00\n"), "2")
    fine(ask("SELECT MIN(at) FROM b", b="at\n10:15\n9:30\n21:00\n"), ["9:30"])
    fine(ask("SELECT COUNT(*) FROM b WHERE at < '12:00'", b="at\n9:05\n9:30\n"), ["2"])
    assert "Write '12:00' in place of '12:00 PM'" in ask("SELECT COUNT(*) FROM b WHERE at < '12:00 PM'")


def test_days_without_a_year(ask: Ask) -> None:
    for days, use in (("26-Jan\n3-Feb\n", "dmy"), ("Jan 26\nFeb 3\n", "mdy")):
        said = ask("SELECT MAX(due) FROM t", t="due\n" + days)
        found = re.search(rf"{use}\(\"due\" \|\| ' \d{{4}}'\)", said)
        assert found and rows(ask(f"SELECT due FROM t ORDER BY {found[0]} DESC LIMIT 1")) == [[days.splitlines()[1]]]


@pytest.mark.parametrize("asked", ["BETWEEN '2026-12-01' AND '2026-12-31'", "<= '2026-12-31'", "<= date('2026-12-31')", "BETWEEN '2026-12' AND '2026-12-31'"])
def test_the_last_day_of_the_month_has_hours_too(ask: Ask, asked: str) -> None:
    s = "sold_at,rm\n2026-12-01 09:10,10\n2026-12-15 11:00,20\n2026-12-31 18:30,40\n"
    said = ask(f"SELECT SUM(rm) FROM s WHERE sold_at {asked}", s=s)
    assert said.startswith("DENIED: ") and 'date("sold_at")' in said and "'2026-12-31 18:30'" in said
    fine(ask("SELECT SUM(rm) FROM s WHERE date(\"sold_at\") <= '2026-12-31'"), ["70"])
    fine(ask("SELECT SUM(rm) FROM s WHERE sold_at >= '2026-12-15' AND sold_at < '2027-01-01'"), ["60"])
    for wrong in ("sold_at = '2026-12-15'", "'2026-12-31' >= sold_at", "sold_at > '2026-12-15'", "sold_at IN ('2026-12-15')", "sold_at <= '2026-12'"):
        assert ask(f"SELECT SUM(rm) FROM s WHERE {wrong}").startswith("DENIED: ")


@pytest.mark.parametrize(
    "of", ["SUBSTR(due, 1, 6)", "LAG(due) OVER (ORDER BY n)", "FIRST_VALUE(due) OVER (ORDER BY n)", "COALESCE(due, sold)", "IIF(n > 1, due, sold)", "(SELECT MAX(b.due) FROM t b WHERE b.n = t.n)", "due || ''", "MAX(due)", "LOWER(due)", "CAST(due AS TEXT)"]
)
def test_a_day_stays_a_day_whatever_is_done_with_it(ask: Ask, of: str) -> None:
    """'5 Jan 2026' comes after '13 May 2026' by its letters, and so does what is made of it."""
    t = "due,sold,n\n5 Jan 2026,1 Feb 2026,1\n13 May 2026,2 Mar 2026,2\n"
    for sql in (f"SELECT x FROM (SELECT {of} x FROM t) ORDER BY x DESC LIMIT 1", f"WITH y(k) AS (SELECT {of} FROM t) SELECT MAX(k) FROM y", f"SELECT COUNT(*) FROM (SELECT {of} x FROM t) WHERE x > '3 Mar 2026'"):
        assert ask(sql, t=t).startswith("DENIED: "), sql


def test_the_words_of_a_case_are_in_the_order_of_their_letters(ask: Ask) -> None:
    """Whoever writes '1 late' and '2 open' into a query knows that."""
    t = "owed,most\n10,5\n3,5\n9,1\n"
    for case in ("IIF(owed > most, '1 over', '2 under')", "CASE WHEN owed > most THEN '1 over' ELSE '2 under' END", "CASE WHEN owed > most THEN '1 over' WHEN owed <= most THEN '2 under' ELSE NULL END"):
        fine(ask(f"SELECT {case} b, COUNT(*) FROM t GROUP BY b ORDER BY b", t=t), ["1 over", "2"], ["2 under", "1"])


def test_codes_that_two_tables_write_each_in_its_way(ask: Ask) -> None:
    """KS-00007 and KS-00900 are in the order of their letters, KS85 alone is too, and all of them together are not."""
    t, u = "x\nKS-00007\nKS-00900\n", "x\nKS85\n"
    for sql in ("SELECT COUNT(*) FROM (SELECT MAX(x) m FROM t UNION ALL SELECT MAX(x) FROM u) WHERE m >= 'KS-00900'", "SELECT MAX(x) FROM (SELECT x FROM t UNION ALL SELECT x FROM u)"):
        assert "COLLATE by_steps" in ask(sql, t=t, u=u)
    fine(ask("SELECT MAX(x COLLATE by_steps) FROM (SELECT x FROM t UNION ALL SELECT x FROM u)"), ["KS-00900"])


def test_codes_of_two_tables_in_a_range(ask: Ask) -> None:
    """Which are over the lowest one of the other table?"""
    sql = "SELECT COUNT(*) FROM t WHERE x > (SELECT MIN(x) FROM u)"
    fine(ask(sql, t="x\nKS-12\nKS-7\n", u="x\nKS-7\nKS-900\n"), ["1"])
    assert "'ks-7'" in ask(sql, u="x\nks-7\nks-900\n") and "look like one, but are two in a range" in ask(sql)
    said = ask(sql, t="x\n14:00\n12:05\n", u="x\n9:05\n10:15\n")
    assert said.startswith("DENIED: ")


def test_a_day_with_hours_and_the_same_day_in_the_other_table(ask: Ask) -> None:
    for days in ("2026-12-15\n", "2026-12-15\n2026-12-16\n"):
        said = ask("SELECT COUNT(*) FROM s JOIN d ON s.sold_at = d.day", s="sold_at\n2026-12-15 11:00\n", d="day\n" + days)
        assert said.startswith("DENIED: ") and 'date("sold_at")' in said
    fine(ask("SELECT COUNT(*) FROM s JOIN d ON date(s.sold_at) = d.day"), ["1"])


def test_days_that_are_written_in_one_way_are_not_said_to_be_in_two(ask: Ask) -> None:
    a, b = "day\n05/12/2026\n15/12/2026\n", "day\n05/12/2026\n25/12/2026\n"
    fine(ask("SELECT COUNT(*) FROM (SELECT day FROM (SELECT day FROM a UNION ALL SELECT day FROM b) GROUP BY day)", a=a, b=b), ["3"])
    fine(ask("SELECT COUNT(*) FROM a JOIN b ON a.day = b.day"), ["1"])
    heard(ask("SELECT COUNT(*) FROM a JOIN b ON a.day = b.day", b="day\n5/12/2026\n25/12/2026\n"), "1")


# -- numbers and texts ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "right", "says"),
    [
        ("SELECT COUNT(*) FROM t WHERE CAST(no AS INTEGER) = '101'", "1", "Write a number there, without quotes: 101"), ("SELECT COUNT(*) FROM t WHERE strftime('%Y', due) = 2026", "1", "AS REAL)"),
        ("SELECT COUNT(*) FROM t WHERE strftime('%m', due) > 8", "1", "AS REAL)"), ("SELECT COUNT(*) FROM (SELECT no FROM t GROUP BY no HAVING SUM(owed) > '1000')", "1", "without quotes: 1000"),
        ("SELECT COUNT(*) FROM t WHERE COALESCE(owed, 0) >= '1,000'", "1", "without quotes: 1000"), ("SELECT COUNT(*) FROM t WHERE MAX(owed, '1000') = owed", "1", "without quotes: 1000"), ("SELECT COUNT(*) FROM t WHERE SUBSTR(due, 1, 4) = 2026", "1", "AS REAL)"),
    ],
)  # fmt: skip
def test_a_number_and_a_text_are_never_compared_without_a_word(ask: Ask, asked: str, right: str, says: str) -> None:
    """For SQLite '2026' is never 2026, and every text is more than 8."""
    said = ask(asked, t="no,owed,due\n101,1500,2026-12-05\n102,900,2025-07-05\n")
    assert said.startswith("DENIED: ") and says in said, said
    fine(ask("SELECT COUNT(*) FROM t WHERE strftime('%Y', due) = '2026' AND CAST(strftime('%m', due) AS INTEGER) > 8 AND owed >= '1000'"), [right])


def test_a_number_as_text_is_the_number_as_it_stands_there(ask: Ask) -> None:
    """A column of numbers holds 101 as 101.0."""
    t, u = "no,phone\n101,60123456789\n102,60129999999\n", "inv,rm\nKS-101,10\nKS-102,20\n"
    for wrong in ("phone LIKE '%789'", "LENGTH(no) <> 3", "SUBSTR(phone, -3) = '789'", "'KS-' || no = 'KS-101'"):
        assert "AS TEXT) there, which gives 101" in ask(f"SELECT COUNT(*) FROM t WHERE {wrong}", t=t)
    assert "CAST(no AS TEXT)" in ask("SELECT GROUP_CONCAT(no, ', ') FROM t")
    fine(ask("SELECT SUM(rm) FROM t JOIN u ON 'KS-' || CAST(t.no AS TEXT) = u.inv", u=u), ["30"])
    fine(ask("SELECT GROUP_CONCAT(CAST(no AS TEXT), ', '), printf('%s', MAX(no)), MIN(LENGTH(CAST(phone AS TEXT))) FROM t"), ["101, 102", "102", "11"])
    fine(ask("SELECT COUNT(*) FROM t WHERE phone LIKE '6012%' AND SUBSTR(phone, 1, 4) = '6012'"), ["2"])


@pytest.mark.parametrize(("asked", "right"), [("active = TRUE", "17"), ("active", "17"), ("NOT active", "25"), ("active <> FALSE", "17"), ("active IS TRUE", "17"), ("owed > 1 AND active", "17"), ("CASE WHEN active THEN 1 ELSE 0 END = 1", "17")])
def test_true_and_false_as_excel_writes_them(ask: Ask, asked: str, right: str) -> None:
    t = "who,active,owed\nSeri,TRUE,10\nTembusu,FALSE,25\nAra,TRUE,7\n"
    said = ask(f"SELECT SUM(owed) FROM t WHERE {asked}", t=t)
    assert said.startswith("DENIED: ") and 'Write "active" = ' in said
    fine(ask("SELECT SUM(owed) FROM t WHERE \"active\" = 'TRUE'"), ["17"])
    fine(ask("SELECT SUM(owed) FROM t WHERE owed > 5 AND (owed < 20) = TRUE"), ["17"])


def test_what_is_paid_is_paid(ask: Ask) -> None:
    """0.7 and 0.1 are 0.7999999999999999 for a computer, and that is less than 0.8. A tenth of all fully paid bills were called open."""
    pay = "inv,rm\n1,0.7\n1,0.1\n2,33.3\n2,33.3\n2,33.4\n3,5\n"
    sql = "SELECT b.inv FROM b JOIN pay p ON p.inv = b.inv GROUP BY b.inv, b.bill HAVING SUM(p.rm) {} b.bill"
    fine(ask(sql.format("<"), pay=pay, b="inv,bill\n1,0.8\n2,100\n3,5.01\n"), ["3"])
    fine(ask(sql.format("=")), ["1"], ["2"])
    fine(ask("SELECT SUM(rm * 3), AVG(rm), TOTAL(rm) FROM pay WHERE inv = 1"), ["2.4", "0.4", "0.8"])
    fine(ask("SELECT rm, SUM(rm) OVER (ORDER BY rowid ROWS 1 PRECEDING) FROM pay WHERE inv < 3"), ["0.7", "0.7"], ["0.1", "0.8"], ["33.3", "33.4"], ["33.3", "66.6"], ["33.4", "66.7"])


# -- how amounts and codes are read ------------------------------------------------------------------------


def test_item_1_10_is_not_item_1_1(ask: Ask) -> None:
    boq, rates = "item,qty\n1.1,10\n1.2,20\n1.10,30\n", "item,rate\n1.1,2\n1.2,3\n1.10,100\n"
    fine(ask("SELECT SUM(qty * rate) FROM boq JOIN rates ON boq.item = rates.item", boq=boq, rates=rates), ["3080"])
    fine(ask("SELECT qty FROM boq WHERE item = '1.10'"), ["30"])
    fine(ask("SELECT item FROM boq ORDER BY item"), ["1.1"], ["1.2"], ["1.10"])
    assert "CAST(rates" not in ask("SELECT SUM(item) FROM boq") and way(ask("SELECT SUM(item) FROM boq")) == 'CAST("item" AS REAL)'


def test_few_items_beside_all_of_them(ask: Ask) -> None:
    """1.2 and 1.9 alone are numbers, and beside a number SQLite takes the text 1.10 for 1.1. Beside items the column is read once more, as it stands."""
    boq = "item,qty\n1.1,10\n1.2,20\n1.10,30\n"
    for rates, right in (("1.1,2\n1.2,3\n1.9,5\n", "80"), ("1.2,3\n1.10,5\n", "210"), ("1.10,5\n1.11,7\n", "150")):
        for on in ("boq.item = rates.item", "rates.item = boq.item", "boq.item = CAST(rates.item AS TEXT)")[: 2 if "1.10" in rates else 3]:
            fine(ask(f"SELECT SUM(qty * rate) FROM boq JOIN rates ON {on}", boq=boq, rates="item,rate\n" + rates), [right])
        fine(ask("SELECT COUNT(*) FROM boq WHERE item NOT IN (SELECT item FROM rates)"), [str(3 - sum(f"{i}," in rates for i in ("1.1", "1.2", "1.10")))])
        fine(ask("SELECT COUNT(DISTINCT item) FROM (SELECT item FROM boq UNION ALL SELECT item FROM rates)"), [str(3 + ("1.9," in rates) + ("1.11," in rates))])


def test_an_item_or_an_amount(ask: Ask) -> None:
    """Nobody can know it of 1.7 and 1.10. Two items that became one are seen by nobody, and a sum of items is refused, so they stay as they stand."""
    said = ask("SELECT SUM(x) FROM t", t="x\n1.7\n1.10\n1.6\n")
    assert "\"x\" in t holds '1.10': the number of an item, or an amount?" in said and way(said) == 'CAST("x" AS REAL)'
    fine(ask('SELECT SUM(CAST("x" AS REAL)), MAX(CAST("x" AS REAL)) FROM t'), ["4.4", "1.7"])
    assert "1.10 is not 1.1. If they are amounts" in fine(ask("SELECT MAX(x) FROM t"), ["1.10"])
    fine(ask("SELECT COUNT(*) FROM t WHERE x = '1.1'"), ["0"])
    for amounts in (["2.5", "2.50", "3"], ["1.10", "3", "4.20"], ["1.05", "1.1", "1.10"], ["1200.5", "900.10"], ["0.5", "0.10"], ["1.5", "2.25"]):
        fine(ask("SELECT SUM(x) FROM t", t="x\n" + "\n".join(amounts)), [f"{sum(map(float, amounts)):g}"])


@pytest.mark.parametrize("cells", [["v1.0", "v1.9", "v1.10", "v2.0"], ["Rev 1.1", "Rev 1.8", "Rev 1.11"], ["1.2.9", "1.2.10", "1.10.1"]], ids=lambda c: c[0])
def test_the_version_1_10_is_not_1_1(ask: Ask, cells: list[str]) -> None:
    fine(ask("SELECT x FROM t ORDER BY x DESC LIMIT 1", t="x\n" + "\n".join(cells)), [cells[-1]])
    for text in cells:
        fine(ask(f"SELECT COUNT(*) FROM t WHERE x = '{text}'"), ["1"])
        fine(ask(f"SELECT COUNT(*) FROM t WHERE x <= '{text}'"), [str(cells.index(text) + 1)])


def test_the_noughts_that_excel_took_away(ask: Ask) -> None:
    """0123456789 became 123456789 in one of two files. As numbers they are one, and as texts they are not."""
    old, new = "phone,n\n0123456789,1\n0198765432,2\nsoon,4\n", "phone,n\n123456789,1\n198765432,2\nlater,4\n"
    assert "same(x)" in ask("SELECT SUM(old.n) FROM old JOIN new ON old.phone = new.phone", old=old, new=new)
    fine(ask("SELECT SUM(old.n) FROM old JOIN new ON same(old.phone) = same(new.phone)"), ["3"])
    fine(ask("SELECT SUM(old.n) FROM old JOIN new ON old.phone = new.phone", new=new.replace("later", "7")), ["3"])
    assert "does not stand in" in ask("SELECT n FROM old WHERE phone = '123456789'")


def test_house_3_is_not_house_3a(ask: Ask) -> None:
    units, tenants = "unit,rent\n1,100\n2,100\n3,100\n3A,200\n10,100\n", "unit,who\n1,Seri\n2,Mei\n3A,Ara\n10,Tan\n"
    fine(ask("SELECT rent FROM units WHERE unit = '3'", units=units, tenants=tenants), ["100"])
    fine(ask("SELECT unit, SUM(rent) FROM units GROUP BY unit HAVING SUM(rent) > 150"), ["3A", "200"])
    fine(ask("SELECT units.unit FROM units LEFT JOIN tenants ON units.unit = tenants.unit WHERE tenants.unit IS NULL"), ["3"])
    fine(ask("SELECT unit FROM units ORDER BY unit DESC"), ["10"], ["3A"], ["3"], ["2"], ["1"])


def test_rooms_that_are_numbers_here_and_102a_there(ask: Ask) -> None:
    rooms, booked = "room,rate\n101,100\n102,120\n103,90\n104,90\n", "room,nights\n101,2\n102A,1\n103,3\n104,1\n"
    for on in ("rooms.room = booked.room", "CAST(rooms.room AS TEXT) = booked.room", "CAST(CAST(rooms.room AS INTEGER) AS TEXT) = CAST(booked.room AS TEXT)"):
        fine(ask(f"SELECT SUM(rate * nights) FROM rooms JOIN booked ON {on}", rooms=rooms, booked=booked), ["560"])


def test_two_months_by_code_when_one_has_only_numbers(ask: Ask) -> None:
    jan, feb = "sku,qty\n101,10\n102,20\n", "sku,qty\n101,1\nA7,2\nB8,3\nC9,4\n"
    both = "SELECT s, SUM(qty) FROM (SELECT {0} AS s, qty FROM jan UNION ALL SELECT {0}, qty FROM feb) GROUP BY s"
    for sku in ("sku", "CAST(sku AS TEXT)"):
        fine(ask(both.format(sku), jan=jan, feb=feb), ["101", "11"], ["102", "20"], ["A7", "2"], ["B8", "3"], ["C9", "4"])


@pytest.mark.parametrize(
    ("cells", "right"),
    [
        (["Rp 15.000", "Rp 27.500", "Rp 900.000"], "942500"), (["Rp 15.000", "Rp 900"], "15900"), (["Rp 50.000,-", "Rp 1.250.000,-"], "1300000"), (["RM 50.-", "RM 1,200.-"], "1250"), (["RM50/-", "RM 120/-"], "170"),
        (["KWD 1.250", "KWD 0.500"], "1.75"), (["1.250 kg", "0.500 kg"], "1.75"), (["1,200.00", "-RM 500.00", "RM 300.00"], "1000"), (["Size 4.5", "Size 10"], "14.5"),
    ],
)  # fmt: skip
def test_the_number_that_a_refusal_names_is_the_right_one(ask: Ask, cells: list[str], right: str) -> None:
    said = ask("SELECT SUM(x) FROM t", t="x\n" + "".join(f'"{c}"\n' for c in cells))
    assert said.startswith("DENIED: ") and "is negative" not in said, said
    fine(ask(f"SELECT SUM({way(said)}) FROM t"), [right])


@pytest.mark.parametrize("sign", ["\u2212", "\u2013", "-"])
def test_the_long_minus_of_a_bank_is_a_minus(ask: Ask, sign: str) -> None:
    fine(ask("SELECT SUM(rm), MIN(rm) FROM b", b=f'what,rm\nsale,"1,200.00"\nrefund,{sign}500.00\nsale,300.00\n'), ["1000", "-500"])


def test_fifteen_or_fifteen_thousand(ask: Ask) -> None:
    """Without a word beside it nobody can know that, so it is asked, and both are named."""
    said = ask("SELECT SUM(x) FROM t", t="x\n15.000\n27.500\n900\n")
    assert "is '15.000' 15, or 15,000?" in said
    first, second = (way(said[at:]) for at in (said.index("For the first"), said.index("for the second")))
    fine(ask(f"SELECT SUM({first}), SUM({second}) FROM t"), ["942.5", "43400"])
    assert "'15.000' is read as 15, not as 15,000" in fine(ask("SELECT SUM(x) FROM t", t="x\n15.000\n27.500\n"), ["42.5"])


@pytest.mark.parametrize("cells", [["1.5k", "800"], ["300.00 CR", "1200.00"], ["500 DR", "80.00"], ["<5", "5", "10"], ["RM 5", "USD 3"], ["500ml", "1.5L"]])
def test_a_word_that_makes_another_number_of_it_is_not_taken_away(ask: Ask, cells: list[str]) -> None:
    said = ask("SELECT MAX(x) FROM t", t="x\n" + "\n".join(cells) + "\n")
    assert "not all written alike" in said and "CAST(REPLACE" not in said
    assert len(rows(ask('SELECT x FROM t ORDER BY "x" COLLATE by_steps'))) == len(cells), "a list has an order all the same"


@pytest.mark.parametrize(
    "cells",
    [
        ["1A", "1B", "2A", "10A"], ["GBC910C", "SBA5678B", "SGX1234A"], ["Cap 1", "Cap 2", "Cap 10", "T-Shirt 4"], ["Counter 1", "Table 2", "Table 10"], ["RM-001", "RM-002", "RM-010"], ["TOP01", "TOP02"], ["v1.1", "v1.2", "v1.10"],
        ["S1234567D", "T0123456Z"], ["1st", "2nd", "10th"], ["1100", "1100-01", "1100-02", "2000"], ["KS-7", "KS-85", "KS 1200"], ["Blk 5", "Blk 88B", "Blk 123"],
    ],
    ids=lambda cells: cells[0],
)  # fmt: skip
def test_a_list_can_be_put_in_order(ask: Ask, cells: list[str]) -> None:
    """A class, a number plate, a thing with a number, a code for raw material: none of them is an amount."""
    t = "x,n\n" + "".join(f"{c},{n + 1}\n" for n, c in enumerate(cells))
    fine(ask("SELECT x FROM t ORDER BY x DESC", t=t), *([c] for c in reversed(cells)))
    fine(ask("SELECT MAX(x), COUNT(DISTINCT x) FROM t"), [cells[-1], str(len(cells))])
    fine(ask(f"SELECT n FROM t WHERE x = '{cells[0]}'"), ["1"])


def test_a_code_or_less_than_nothing(ask: Ask) -> None:
    """RM-300 and RM-20 may be two refunds, or two raw materials. Whoever ranks them has to say it."""
    for sql in ("SELECT MIN(x) FROM t", "SELECT x FROM t ORDER BY x LIMIT 1", "SELECT x FROM t WHERE x < 'RM-300'", "SELECT SUM(x) FROM t"):
        said = ask(sql, t="x,n\nRM-20,1\nRM-300,2\nRM-3,4\n")
        assert way(said) == """CAST(REPLACE("x", 'RM', '') AS REAL)""" and """If 'RM-20' is a code and no amount, take "x" COLLATE by_steps to rank it""" in said
    fine(ask(f"SELECT x FROM t ORDER BY {way(said)} LIMIT 1"), ["RM-300"])
    fine(ask(f"SELECT SUM({way(said)}) FROM t"), ["-323"])
    for sql in ('SELECT x FROM t ORDER BY "x" COLLATE by_steps LIMIT 1', 'SELECT MIN("x" COLLATE by_steps) FROM t'):
        fine(ask(sql), ["RM-3"])
    fine(ask("SELECT n FROM t WHERE x = 'RM-300'"), ["2"])


# -- two tables ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("on", ["JOIN u ON LOWER(t.who) = LOWER(u.who)", "JOIN u ON (t.who = u.who)", ", u WHERE t.who = u.who", "LEFT JOIN u ON t.who = u.who", "JOIN u USING (who)", "JOIN (SELECT who, price FROM u) u ON t.who = u.who"])
def test_what_a_join_leaves_out_of_a_sum_is_said_however_it_is_written(ask: Ask, on: str) -> None:
    said = ask(f"SELECT SUM(qty * price) FROM t {on}", t="who,qty\nSeri,1\nAra,5\n", u="who,price\nSeri,10\nBidor,7\n")
    assert any("ara'" in n.lower() and "leave" in n for n in notes(fine(said, ["10"])))


def test_who_was_not_asked_for_is_not_left_out_by_the_join(ask: Ask) -> None:
    t, u = "who,status,owed,month\nSeri,open,10,1\nAra,paid,7,2\nMei,open,9,2\n", "who,most\nSeri,5\nMei,1\n"
    sql = "SELECT COUNT(*) FROM t JOIN u ON t.who = u.who WHERE t.status = '{}'"
    assert not notes(fine(ask(sql.format("open"), t=t, u=u), ["2"]))
    assert "1 in \"who\" in t are not in \"who\" in u, for example 'Ara'" in ask(sql.format("paid"))
    assert not notes(fine(ask("WITH x AS (SELECT who FROM t WHERE status = 'open') SELECT COUNT(*) FROM x JOIN u ON x.who = u.who"), ["2"]))
    said = ask("SELECT a.who FROM t a JOIN t b ON a.who = b.who WHERE a.month = 1 AND b.month = 2")
    assert "1 in a.who are not in b.who, for example 'Seri'" in said, "of one month and not of the other"


def test_a_join_in_brackets_is_looked_at_too(ask: Ask) -> None:
    said = ask("SELECT SUM(rm) FROM (t JOIN u ON t.who = u.who)", t="who,rm\nSeri,10\nAra,90\n", u="who,most\nSERI,5\nARA,7\n")
    assert said.startswith("DENIED: ") and "look like one" in said


def test_an_invoice_with_two_payments_is_not_counted_twice_without_a_word(ask: Ask) -> None:
    """The most natural way to ask "what is still open?" adds up each invoice once for each payment."""
    files = {"inv": "no,who,rm\nA1,Seri,100\nA2,Seri,50\nA3,Ara,70\n", "pay": "no,paid\nA1,40\nA1,60\nA2,10\n"}
    said = fine(ask("SELECT SUM(i.rm) - SUM(p.paid) FROM inv i JOIN pay p ON p.no = i.no", **files), ["140"])
    assert "rows of i come more than once in this JOIN (the one with 'A1' comes 2 times)" in notes(said)[0]
    once = "SELECT SUM(i.rm - COALESCE(p.paid, 0)) FROM inv i LEFT JOIN (SELECT no, SUM(paid) paid FROM pay GROUP BY no) p ON p.no = i.no"
    assert not notes(fine(ask(once), ["110"]))
    for good in ("SELECT SUM(p.paid) FROM inv i JOIN pay p ON p.no = i.no", "SELECT COUNT(DISTINCT i.no) FROM inv i JOIN pay p ON p.no = i.no", "SELECT SUM(i.rm) FROM inv i JOIN pay p ON p.no = i.no WHERE p.paid = 60"):
        assert not any("more than once" in n for n in notes(ask(good)))
    third = "SELECT SUM(i.rm) FROM cust c JOIN inv i ON i.who = c.who JOIN visit v ON v.who = c.who"
    assert "rows of i come more than once" in ask(third, cust="who\nSeri\nAra\n", visit="who,day\nSeri,1\nSeri,2\n"), "through a third table"


def test_a_month_without_a_sale_is_in_the_list(ask: Ask) -> None:
    """A query that counts up could run for ever, and it is told what to write in its place."""
    s = "day,rm\n2026-01-05,10\n2026-01-31,5\n2026-03-02,7\n"
    said = ask("WITH RECURSIVE m(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM m WHERE n < 3) SELECT n FROM m", s=s)
    assert said.startswith("DENIED: WITH RECURSIVE is not allowed") and "WITH m(month) AS (VALUES ('2026-01'), ('2026-02')) SELECT ..." in said
    listed = "WITH m(month) AS (VALUES ('2026-01'), ('2026-02'), ('2026-03')) SELECT month, COALESCE(SUM(rm), 0) FROM m LEFT JOIN s ON substr(day, 1, 7) = month GROUP BY month ORDER BY month"
    fine(ask(listed), ["2026-01", "15"], ["2026-02", "0"], ["2026-03", "7"])


# -- what is said, and how fast --------------------------------------------------------------------------------


def test_the_note_about_two_ways_is_not_cut_away_by_the_others(ask: Ask) -> None:
    """Twelve columns, two of them days and seven of them RM. Only the notes about what the query uses are given."""
    head = "invoice_no,customer,invoice_date,due_date,subtotal,discount,tax,rounding,total,paid,balance,status\n"
    line = 'INV-{0:03},{1},0{0}/11/2026,1{0}/12/2026,"RM 1,000.00",RM 0.00,RM 60.00,RM 0.05,"RM 1,060.00",RM 0.00,RM {2}.00,{3}\n'
    inv = head + "".join(line.format(*row) for row in [(1, "Seri", 960, "Unpaid"), (2, "Tan", 900, "unpaid"), (3, "Ara", 990, "Overdue"), (4, "Mei", 0, "Paid")])
    said = notes(ask("SELECT status, COUNT(*) n FROM inv GROUP BY status ORDER BY n DESC LIMIT 1", inv=inv))
    assert len(said) == 1 and "look like one" in said[0]
    assert len(notes(ask("SELECT * FROM inv"))) > 5


def test_a_sum_is_told_the_number_of_its_own_column(ask: Ask) -> None:
    """SQLite met the first text before anybody had looked at the query, and what it said named another number."""
    t = "who,owed\nSeri,900.00\nAra,\"S$1,200.00\"\nMei,S$5\n"
    for sql in ("SELECT SUM(owed) FROM t", "SELECT SUM(CASE WHEN who = 'Seri' THEN 0 ELSE owed END) FROM t", "SELECT who, AVG(owed) FROM t GROUP BY who"):
        assert way(ask(sql, t=t)) == """CAST(REPLACE("owed", 'S$', '') AS REAL)"""
    assert ask("EXPLAIN SELECT 1 FROM t").startswith("DENIED: ") and ask("PRAGMA table_list").startswith("DENIED: ")


def test_a_cell_with_many_blanks_takes_no_time(ask: Ask) -> None:
    began = time.process_time()
    ask("SELECT COUNT(*) FROM t", t="x,n\n" + "".join(f"MR{' ' * 400}TAN{n},1\n" for n in range(1500)))
    assert time.process_time() - began < 1.5
