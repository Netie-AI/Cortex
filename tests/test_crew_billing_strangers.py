"""Files of firms nobody has seen: other headings, other places for the date, a roster with times instead of hours.

Every mistake is planted, so the answer is known. What counts: what was planted is found, nobody is accused of anything else,
and what cannot be checked is said.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import billing, billing_read
from tests import crew_billing_manager as papers
from tests.crew_joined import Joined
from tests.test_crew_billing import csv_
from tests.test_crew_billing_payer import load, result, said

D = Decimal
DAYS = range(1, 31)


def test_many_firms_with_other_headings_dates_and_rosters(tmp_path: Path) -> None:
    n: Counter[str] = Counter()
    words: list[str] = []
    drawn: Counter[str] = Counter()
    for seed in range(150):
        hers, look = papers.looks(seed)
        files, key = papers.other_firm(hers, look)
        got, bad = papers.tally(key, result(load(tmp_path / str(seed), files)))
        n += got
        drawn += Counter([look.dated, look.kind])
        words += [f"seed {seed}, {look.dated}, {look.kind}: {w}" for w in bad]
    assert set(drawn) == {*papers.DATED, *papers.ROSTERS}, "every way of writing was drawn"
    assert n["planted"] > 500 and n["wrong"] == 0 and n["silent"] == 0, "\n".join(words[:6])
    assert n["found"] == n["planted"], n


def test_a_suggestion_that_was_not_touched_is_no_answer(tmp_path: Path) -> None:
    """The page suggested "per hour" before it knew the price column, and sent that back. RM 1,600 went missing without a word."""
    hers = papers.two_buildings()
    look = papers.Look(price=("Building", "Service", "", "Price RM", "Unit", "Less per missed day RM"))
    files, key = papers.other_firm(hers, look)
    assert sum(money for *_, money in key) == D(4560)
    book = billing.Book(tmp_path)
    for name, data in files:
        book.add_file(name, data)
    first = book.state()
    sheets = [
        {"file": f["id"], "sheet": s["sheet"], "kind": s["kind"], "map": {k: v for k, v in s["map"].items() if not (s["kind"] == "rates" and k in ("rate", "per"))}}
        for f in first["files"]
        for s in f["sheets"]
    ]
    with pytest.raises(billing.BillingError):  # the price column is not chosen yet
        book.confirm({"side": "pay", "names": first["asks"], "sheets": sheets, "basis": {k: g["guess"] for g in book.state()["basis"] for k in g["keys"]}})
    body = book.state()
    sheets = [{**s, "map": next(x["map"] for f in first["files"] for x in f["sheets"] if (f["id"], x["sheet"]) == (s["file"], s["sheet"]))} for s in sheets]
    stale = {k: g["guess"] for g in body["basis"] for k in g["keys"]}  # what stood in the boxes of the old page
    for _ in range(2):  # the second press is the one after "look at how it is charged"
        try:
            book.confirm({"side": "pay", "names": body["asks"], "sheets": sheets, "basis": stale})
        except billing.BillingError:
            stale = {k: g["guess"] for g in book.state()["basis"] for k in g["keys"]}
    assert D(result(book)["totals"]["back"]) == D(4560)


def bursar(head: str, line: Any, top: tuple[str, ...] = (), roster: str = "hours") -> list[tuple[str, bytes]]:
    """A guard by day at RM 118 a shift, billed at RM 125 for 30 shifts and RM 118 for 2 more."""
    people = [f"{d}/11/2026,Ali,Main Gate,Day Guard," + ("12" if roster == "hours" else "07:00,19:00") for d in DAYS]
    people += [f"{d}/11/2026,Omar,Main Gate,Day Guard," + ("12" if roster == "hours" else "07:00,19:00") for d in (7, 8)]
    return [
        csv_("roster.csv", "Work date,Staff name,Premises,Role," + ("Hours" if roster == "hours" else "Time in,Time out"), *people),
        csv_("prices.csv", "Site,Role,Price RM,Unit", "Main Gate,Day Guard,118,per shift"),
        csv_("bill.csv", *top, head, line(30, 125, 3750), line(2, 118, 236)),
    ]


@pytest.mark.parametrize("roster", ["hours", "times"])
@pytest.mark.parametrize("top", [(), ("Invoice date: 30/11/2026",)])
def test_a_bill_with_no_date_on_its_lines_is_read_and_the_guess_is_said(tmp_path: Path, top: tuple[str, ...], roster: str) -> None:
    files = bursar("Invoice No,Site,Role,Qty,Rate,Amount", lambda n, r, a: f"G-1,Main Gate,Day Guard,{n},{r},{a}", top, roster)
    book = load(tmp_path, files)
    got = result(book)
    assert D(got["totals"]["back"]) == 210, said(got)
    if top:
        assert got["no_date"] == []
        return
    (one,) = got["no_date"]
    assert (one["lines"], one["month_name"]) == (2, "November 2026")
    assert any("There is no date on this bill" in w for f in got["findings"] for w in f["why"])
    book.set_undated({one["place"]: "none"})  # "that is another month": then nothing is claimed about it, and that is said
    after = result(book)
    assert after["findings"] == [] or not any(D(f["money"]) for f in after["findings"])
    assert "Nothing is wrong" not in after["headline"] and after["checked"] != "all"
    with pytest.raises(billing.BillingError):
        book.set_undated({one["place"]: "2026-13"})


def test_the_wrong_price_is_said_so_that_it_can_be_sent_on(tmp_path: Path) -> None:
    got = result(load(tmp_path, bursar("Invoice No,Period,Site,Role,Qty,Rate,Amount", lambda n, r, a: f"G-1,Nov 2026,Main Gate,Day Guard,{n},{r},{a}")))
    (f,) = [f for f in got["findings"] if f["check"] == 3]
    assert "billed at RM 125.00 a shift, agreed RM 118.00" in f["text"].replace("RM 125 ", "RM 125.00 ").replace("RM 118.", "RM 118.00.").replace("RM 118.00.00", "RM 118.00"), f["text"]


def test_one_column_for_two_things_names_the_column(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    for name, data in bursar("Invoice No,Period,Site,Role,Qty,Rate,Amount", lambda n, r, a: f"G-1,Nov 2026,Main Gate,Day Guard,{n},{r},{a}"):
        book.add_file(name, data)
    f = next(f for f in book.state()["files"] if f["name"] == "bill.csv")
    s = f["sheets"][0]
    with pytest.raises(billing.BillingError, match='bill.csv, the column "Rate"'):
        book.confirm({"side": "pay", "sheets": [{"file": f["id"], "sheet": s["sheet"], "kind": "invoices", "map": {**s["map"], "amount": s["map"]["rate"]}}]})


@pytest.mark.parametrize(
    ("said_", "minutes"),
    [("07:00", 420), ("7.00 am", 420), ("0700", 420), ("7pm", 1140), ("12 am", 0), ("12:30 pm", 750), ("7 malam", 1140), (0.5, 720), ("24:00", 0), ("", None), ("-", None)],
)  # fmt: skip
def test_a_time_as_people_write_it(said_: Any, minutes: int | None) -> None:
    assert billing_read.clock(said_, "Time in") == minutes


@pytest.mark.parametrize("wrong", ["25:00", "soon", "7:75", "13 14 15"])
def test_a_time_that_is_none_is_refused(wrong: str) -> None:
    with pytest.raises(billing_read.Bad):
        billing_read.clock(wrong, "Time in")


def test_a_night_ends_on_the_next_day_and_the_same_time_twice_is_asked() -> None:
    assert billing_read.between(1140, 420) == 12
    with pytest.raises(billing_read.Bad):
        billing_read.between(420, 420)


def test_a_refused_file_leaves_the_made_up_company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = Joined(tmp_path, monkeypatch)
    try:
        app.owner.put("/crew/company/workspace", json={"edition": "business"}).raise_for_status()
        app.owner.post("/crew/billing/try", json={"kind": "pay"}).raise_for_status()
        before = app.owner.get("/crew/billing").json()
        no = app.owner.post("/crew/billing/files?name=things.csv", content=b"Item,Price\nSoap,3\n", headers={"content-type": "application/octet-stream"})
        assert no.status_code >= 400, no.text
        after = app.owner.get("/crew/billing").json()
        assert after["made_up"] and [f["name"] for f in after["files"]] == [f["name"] for f in before["files"]]
        assert after["result"]["totals"] == before["result"]["totals"]
    finally:
        app.close()


def test_a_line_of_values_is_never_taken_for_the_headings(tmp_path: Path) -> None:
    """ "Cleaner" and "month" are headings in one file and values in another: the first price was dropped without a word."""
    book = billing.Book(tmp_path)
    book.add_file(*csv_("prices.csv", "Estate,Firm A,Who,Turn,How many,Money,Each,Off", "Hall,Kilat,Cleaner,Day,4,1800,month,300", "Hall,Kilat,Guard,Night,1,115,shift,345"))
    (sheet,) = book.state()["files"][0]["sheets"]
    assert (sheet["header_row"], sheet["rows"], sheet["columns"][0]) == (1, 2, "Estate")
