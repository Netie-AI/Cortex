"""The marks of Ask and what may leave it: a table of answers judged by hand, repeated rows, the sign, the question, words in a calculation,
and searches that would carry the files out. The model is a script (simulated) everywhere here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import ask_make, ask_private, ask_read, ask_store, docs_routes
from CortexOS.crew.ask_figures import Known, check, figures, heading
from CortexOS.crew.ask_words import spoken, tone
from CortexOS.crew.file_read import read
from tests import crew_ask_marks as judged
from tests.crew_ask_fake import Script, call, table
from tests.test_crew_ask import App, Room, app, fresh  # noqa: F401 - the fixtures
from tests.test_crew_files import private_file

# -- the table --------------------------------------------------------------------------------


@pytest.mark.parametrize(("rows", "files", "looks"), [(judged.FIRST, judged.FILES, judged.LOOKS), (judged.FRESH, judged.FRESH_FILES, judged.FRESH_LOOKS), (judged.BLIND, judged.BLIND_FILES, judged.BLIND_LOOKS)], ids=["first", "fresh", "blind"])
def test_the_marks_agree_with_a_person(rows: Any, files: Any, looks: Any) -> None:
    got = judged.run(rows, files, looks)
    assert [(q, s, v, m) for q, s, v, m in got if v != m] == [] and len(got) == len(rows)


def test_the_table_holds_both_kinds() -> None:
    rows = [*judged.FIRST, *judged.FRESH, *judged.BLIND]
    assert len(rows) >= 150 and sum(not v for _, _, v in rows) >= 60 and sum(v[:2] == "x:" for _, _, v in rows) >= 50 and sum(v[:2] == "q:" for _, _, v in rows) >= 10


# -- every row counts --------------------------------------------------------------------------

RECEIPTS = table([["Receipt No", "Item", "Amount RM"], ["R-1", "Coffee", "10.00"], ["R-1", "Coffee", "10.00"], ["R-2", "Tea", "5.00"]])
ADD_UP = "SELECT SUM(amount_rm) AS total FROM receipts"


def test_rows_that_look_the_same_all_count(tmp_path: Path) -> None:
    room = Room(tmp_path, {"receipts.csv": RECEIPTS}, Script(total=[call("calc", sql=ADD_UP), "In all RM 25 [1]."]))
    got = room.ask("What is the total?")
    source = got["body"]["sources"][0]
    assert source["rows"] == [["25"]] and "over all 3 rows" in source["label"] and got["body"]["unbacked"] == []
    card = room.store.files(room.chat)[0]
    assert card["rows"] == 3 and card["repeated"] == 1


def test_the_reader_leaves_them_out_only_where_nobody_asked_to_keep_them() -> None:
    assert len(read("receipts.csv", RECEIPTS).tables[0].rows) == 2 and len(read("receipts.csv", RECEIPTS, keep_repeats=True).tables[0].rows) == 3
    kept = read("receipts.csv", RECEIPTS, keep_repeats=True).tables[0]
    assert kept.at == [2, 3, 4] and kept.skipped == [] and any("They are kept. Check them." in p for p in kept.problems)


def test_a_file_that_was_read_before_says_that_rows_are_missing() -> None:
    """Chats of before this was put right hold their tables without the repeated rows."""
    s = ask_read.Shelf([ask_read.Book("f", "receipts.csv", read("receipts.csv", RECEIPTS))], Known())
    assert "over all 2 rows, without 1 that repeat another" in s.calc(ADD_UP).text


# -- the sign, the currency, the file --------------------------------------------------------------


def known(text: str, **more: Any) -> Known:
    out = Known()
    out.add(text, **more)
    return out


@pytest.mark.parametrize("said", ["a loss of RM 450", "a refund of RM 450", "RM 450 less than May", "RM 450 below May", "down by RM 450", "rugi RM 450", "RM 450 kurang", "turun RM 450", "\u4e8f\u635f450\u5143", "\u51cf\u5c11450\u5143", "\u4e0b\u964d450\u5143", "-RM 450", "RM -450", "(RM 450)"])
def test_a_minus_may_be_said_with_a_word(said: str) -> None:
    assert check(f"It was {said}.", known("-450.00")) == []


@pytest.mark.parametrize("said", ["a profit of RM 450", "RM 450", "up by RM 450", "untung RM 450", "naik RM 450", "\u5229\u6da6450\u5143", "RM 450 more than May"])
def test_a_minus_that_is_dropped_is_marked(said: str) -> None:
    assert [b["why"] for b in check(f"It was {said}.", known("-450.00"))] == ["sign"]


def test_the_sign_is_read_where_it_is_one() -> None:
    assert [(f.said, f.sign) for f in figures("-450, RM -450, -RM 450, 5,000-6,200, (450.00) and 450.00- .\n- 450 boxes")] == [("-450", "-"), ("RM -450", "-"), ("-RM 450", "-"), ("5,000", "+"), ("6,200", "+"), ("450.00", "~"), ("450.00", "~"), ("450", "+")]
    assert check("It lost -450.", known("450")) == [] and [b["why"] for b in check("It is -450.", known("450"))] == ["sign"]
    text = "Sales fell, but profit rose by 450"
    assert tone(text, len(text) - 3, len(text)) == "up"


def test_a_loss_without_a_minus_in_the_file_is_no_profit() -> None:
    assert [b["why"] for b in check("A profit of RM 18,730.", known("Net loss 18,730.00\nRent 5"))] == ["sign"]
    assert check("The result was RM 18,730.", known("Net loss 18,730.00")) == [] == check("A profit of RM 18,730.", known("Profit / (loss) 18,730.00"))


def test_figures_in_words_are_figures() -> None:
    assert [int(v) for _, _, v, _ in spoken("fifty thousand, two million five hundred thousand, twenty-five, lima puluh ribu, dua juta, \u4e94\u4e07, \u4e09\u5343\u4e94\u767e, half a million")] == [50_000, 2_500_000, 25, 500_000, 50_000, 2_000_000, 50_000, 3500]
    assert spoken("one of them, 35.6 million, \u5343\u4e07\u4e0d\u8981, a hundred percent") == []
    assert check("Five thousand ringgit only.", known("RM 5,000.00")) == [] and check("RM 5,000.00", known("Ringgit Malaysia: Five Thousand Only")) == []


@pytest.mark.parametrize(("label", "says"), [("Amount RM", ("MYR", "", 1)), ("amount_usd", ("USD", "", 1)), ("Sales (RM '000)", ("MYR", "", 1000)), ("Growth %", ("", "%", 1)), ("Form", ("", "", 1)), ("\u91d1\u989d\uff08\u4e07\u5143\uff09", ("", "", 10_000))])
def test_what_a_heading_says(label: str, says: tuple[str, str, int]) -> None:
    assert heading(label) == says


# -- what the model wrote into a calculation ----------------------------------------------------------

SALES = table([["Customer", "Month", "Amount RM"], ["Acme", "2026-01", "1200.50"], ["Bina", "2026-01", "900.00"], ["City", "2026-02", "-450.00"]])


@pytest.mark.parametrize("sql", [
    "SELECT 'Target RM 48,210' AS what, SUM(amount_rm) AS total FROM sales", "SELECT 'RM ' || '48210' AS total FROM sales", "SELECT CASE WHEN COUNT(*) > 0 THEN '48210' END AS total FROM sales", "SELECT CASE WHEN COUNT(*) > 0 THEN 48210 END AS total FROM sales",
    "SELECT 48210 AS total FROM sales", "SELECT * FROM (SELECT 48210 AS total)", "SELECT CAST('48210' AS REAL) AS total", "SELECT printf('%d', 48210) AS total", "SELECT replace('4821x', 'x', '0') AS total", "SELECT length(hex(zeroblob(24105))) AS total", 'SELECT "Nope 48210" FROM sales',
    "SELECT '48' || '210' AS total", "WITH t AS (SELECT 'RM 48,210' AS total) SELECT total FROM t", "SELECT customer FROM sales UNION ALL SELECT 'RM 48,210'",
])  # fmt: skip
def test_a_number_that_the_model_wrote_does_not_count(sql: str) -> None:
    s = ask_read.Shelf([ask_read.Book("f", "sales.csv", read("sales.csv", SALES))], Known())
    s.calc(sql)
    assert [b["said"] for b in check("Sales came to RM 48,210.", s.known)] == ["RM 48,210"], sql


def test_plain_numbers_alone_make_no_figure() -> None:
    s = ask_read.Shelf([ask_read.Book("f", "sales.csv", read("sales.csv", SALES))], Known())
    s.calc("SELECT 1000 * 52 + 12 * 365 AS total")
    s.calc("SELECT abs(random()) % 50000 AS total")
    assert check("RM 56,380", s.known)


@pytest.mark.parametrize(("sql", "said"), [
    ("SELECT month, SUM(amount_rm) AS total FROM sales WHERE month = '2026-01' GROUP BY month", "RM 2,100.50"), ("SELECT 'January' AS month, SUM(amount_rm) AS total FROM sales WHERE month = '2026-01'", "RM 2,100.50"),
    ("SELECT CASE WHEN amount_rm > 1000 THEN 'over 1000' ELSE 'up to 1000' END AS size, COUNT(*) AS n, SUM(amount_rm) AS total FROM sales GROUP BY 1", "RM 1,200.50"), ("SELECT ROUND(SUM(CASE WHEN customer = 'Acme' THEN amount_rm ELSE 0 END), 2) AS a FROM sales", "RM 1,200.50"),
    ("SELECT ROUND(100.0 * SUM(CASE WHEN month = '2026-01' THEN amount_rm END) / SUM(amount_rm), 1) AS share FROM sales", "127.3%"), ("SELECT substr(month, 6, 2) AS m, SUM(amount_rm) AS total FROM sales GROUP BY m", "RM 2,100.50"), ("SELECT AVG(amount_rm) AS average FROM sales", "RM 550.17"),
])  # fmt: skip
def test_a_true_result_counts(sql: str, said: str) -> None:
    s = ask_read.Shelf([ask_read.Book("f", "sales.csv", read("sales.csv", SALES))], Known())
    told = s.calc(sql).text
    assert "NOT DONE" not in told and check(f"It is {said}.", s.known) == [], told


def test_the_number_of_the_question_stays_the_question_through_a_calculation(tmp_path: Path) -> None:
    ask = [call("calc", sql="SELECT 5000000 AS target, SUM(amount_rm) AS total FROM sales"), "Yes, RM 5,000,000 against RM 1,650.50 [1]."]
    got = Room(tmp_path, {"sales.csv": SALES}, Script(sales=ask)).ask("Were sales RM 5,000,000?")
    assert [(b["said"], b["why"]) for b in got["body"]["unbacked"]] == [("RM 5,000,000", "question")] and got["body"]["calls"] == 2
    assert ask_make._open_points(got["body"]) == "From the question, not in the files: RM 5,000,000."


def test_the_question_of_before_does_not_become_a_finding(tmp_path: Path) -> None:
    room = Room(tmp_path, {"sales.csv": SALES}, Script(sales=[call("open", file="F1"), "Yes, RM 5,000,000 [1]."], again=["As I said, RM 5,000,000."]))
    room.ask("Were sales RM 5,000,000?")
    assert [b["why"] for b in room.ask("Say it again")["body"]["unbacked"]] == ["question"]


def test_the_model_is_told_what_is_wrong_with_a_figure(tmp_path: Path) -> None:
    script = Script(city=[call("open", file="F1"), "A profit of RM 450 [1].", "A refund of RM 450 [1]."])
    got = Room(tmp_path, {"sales.csv": SALES}, script).ask("How did City do?")
    assert "RM 450 (the tools gave it with the other sign)" in script.asked[-1]["messages"][-1]["content"]
    assert got["text"] == "A refund of RM 450 [1]." and got["body"]["unbacked"] == []


# -- what may go out in a search -------------------------------------------------------------------------

STAFF = b"""Name,Supplier,IC,Phone,Pay RM,Office
Zebulon Tan,Foshan Motor Sdn Bhd,880101-14-5566,012-3456789,8123.45,"12 Jalan Kilang Midah, 56000 Kuala Lumpur"
Mira Lim,Klang Polymer,900202-10-7788,013-2223334,7000,Penang
"""
LETTER = "Dear Zebulon Tan,\nThe takeover price of Falcon Berhad is RM 48.5 million. Your salary is 8,123.45, on invoice INV-20881. Write to mei.ong@quasar.example or 03-7788 9900. Delivery to 8 Lorong Bukit Batu.\nA4 paper and ISO 9001 as before."
NAMES = table([["Nama", "\u5ba2\u6237", "Barang"], ["Siti Aminah", "\u660e\u8fbe\u4e94\u91d1", "kertas A4"]])


def shelf() -> list[ask_read.Book]:
    return [ask_read.Book(n, n, read(n, d)) for n, d in (("staff.csv", STAFF), ("letter.txt", LETTER.encode()), ("nama.csv", NAMES))]


@pytest.mark.parametrize("query", [
    "Zebulon Tan salary", "tan zebulon", "ZEBULON", "Mira Lim contact", "Foshan Motor price", "Klang Polymer review", "880101-14-5566", "880101145566", "0123456789", "+60 12-345 6789", "8123.45", "8,123.45 ringgit", "salary RM 8123", "RM 48.5 million deal", "48.5 million",
    "Falcon takeover", "INV-20881", "INV20881", "mei.ong@quasar.example", "03-77889900", "rent at Jalan Kilang Midah", "8 Lorong Bukit Batu map", "Siti Aminah", "\u660e\u8fbe\u4e94\u91d1 \u4ef7\u683c",
])  # fmt: skip
def test_what_points_to_the_files_is_held_back(query: str) -> None:
    assert ask_private.held_in(query, shelf(), "What does it say?"), query


@pytest.mark.parametrize("query", ["A4 paper price Malaysia", "ISO 9001 certification cost", "SST rate 2026", "minimum wage Malaysia 2026", "average salary for a clerk", "harga kertas A4", "500 boxes shipping cost", "rent in Penang", "\u94a2\u6750 \u4ef7\u683c", "USD to MYR 24 December 2026"])
def test_a_general_search_goes_out(query: str) -> None:
    assert ask_private.held_in(query, shelf(), "What does it say?") == []


@pytest.mark.parametrize(("query", "asked"), [("Zebulon Tan", "Who is Zebulon Tan?"), ("8123.45 net pay", "What is 8,123.45 after tax?"), ("INV-20881", "Look up INV-20881"), ("Falcon Berhad news", "Any news about Falcon Berhad?"), ("\u660e\u8fbe\u4e94\u91d1", "\u660e\u8fbe\u4e94\u91d1\u662f\u8c01\uff1f")])
def test_what_the_person_typed_may_go_out(query: str, asked: str) -> None:
    assert ask_private.held_in(query, shelf(), asked) == []


def test_a_word_that_was_typed_does_not_bring_the_rest_of_the_name() -> None:
    assert ask_private.held_in("Foshan Motor", shelf(), "Is it cheaper in Foshan?") and ask_private.held_in("Zebulon Tan", shelf(), "Who is Zebulon?")


# -- a file of one's own ------------------------------------------------------------------------------------


def test_ask_about_it_opens_my_private_file_and_nobody_elses(app: App) -> None:  # noqa: F811
    ident = next(p["id"] for p in app.owner.get("/crew/signin/people").json()["people"] if p["name"].startswith("Ben"))
    mine = [docs_routes._KIT.files.add("Pay review.csv", SALES, "Ben Member", private_to=ident)["id"], private_file(app, "Ben")]
    chat = app.ann.post("/crew/ask/chats", json={}).json()["id"]
    for file in mine:
        got = app.ben.post("/crew/ask/chats", json={"file": file})
        assert got.status_code == 201 and got.json()["files"][0]["name"].startswith("Pay review"), got.text
        for other in (app.ann, app.owner):
            no = other.post("/crew/ask/chats", json={"file": file})
            assert no.status_code == 404 and "Pay review" not in no.text
        assert app.ann.post(f"/crew/ask/chats/{chat}/own", json={"file": file}).status_code == 404
    assert app.ann.get(f"/crew/ask/chats/{chat}").json()["files"] == [] and app.ann.get("/crew/ask/chats").json()["chats"][0]["files"] == 0


def test_the_whole_app_counts_every_row(app: App) -> None:  # noqa: F811
    app.script.steps["receipts"] = [call("calc", sql=ADD_UP), "In all RM 25 [1]."]
    chat = app.begin(app.ben, {"receipts.csv": RECEIPTS})
    note = app.said(app.ben, chat, "Add up the receipts")
    got = app.ben.get(f"/crew/ask/answers/{note['id']}/sources/1").json()
    assert got["rows"] == [["25"]] and "all 3 rows" in got["label"] and note["body"]["unbacked"] == []
    file = app.ben.get(f"/crew/ask/chats/{chat}").json()["files"][0]
    assert file["repeated"] == 1 and file["rows"] == 3 and ask_store.current().read(file["id"]).tables[0].rows[1][0] == "R-1"
