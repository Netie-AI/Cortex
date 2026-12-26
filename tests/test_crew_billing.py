"""Billing check: the planted mistakes of a made-up company, the hard cases, and the file a person takes away.

What must come out is worked out here from the clean truth, in SQL (DuckDB) and plain loops, never with the functions under test.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
from openpyxl import Workbook, load_workbook

from CortexOS.crew import billing, billing_sample

D = Decimal
SEEDS = range(1, 41)


# -- helpers ----------------------------------------------------------------------


def loaded(folder: Path, files: list[tuple[str, bytes]], *, join: bool = True) -> billing.Book:
    book = billing.Book(folder)
    for name, data in files:
        book.add_file(name, data)
    book.confirm({"names": book.state()["asks"] if join else []})
    return book


def run_of(book: billing.Book) -> Any:
    return book.state()["run"]


def csv_(name: str, head: str, *lines: str) -> tuple[str, bytes]:
    return name, ("\r\n".join([head, *lines]) + "\r\n").encode("utf-8")


ATT = "Date,Worker,Site,Role,Normal Hours,OT Hours,Approved,Employer"
INV = "Invoice No,Period,Client,Site,Role,Hours,OT Hours,Rate,Amount"
RATES = "Client,Site,Role,Bill Rate,OT Rate,From,To"
SUBS = "Vendor,Bill No,Period,Site,Role,Hours,Rate,Amount,Agreed Rate"
ONE_RATE = csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,1/1/2026,31/12/2026")


def days(n: int, *, ot: int = 0, approved: str = "Yes", employer: str = "", month: int = 11, worker: str = "Ana", site: str = "Hall", start: int = 1) -> list[str]:
    return [f"{d}/{month}/2026,{worker},{site},Guard,8,{ot},{approved},{employer}" for d in range(start, start + n)]


def small(tmp_path: Path, att: list[str], inv: list[str], rates: tuple[str, bytes] | None = ONE_RATE, *more: tuple[str, bytes]) -> Any:
    files = [csv_("att.csv", ATT, *att), csv_("inv.csv", INV, *inv), *more]
    return run_of(loaded(tmp_path, files + ([rates] if rates else [])))


def found(run: Any) -> list[tuple[int, str, Decimal, str]]:
    return sorted((f["check"], f["bucket"], f["money"], f["status"]) for f in run.findings)


def sums(run: Any, month: str = "2026-11") -> dict[str, Decimal]:
    return billing.totals(run.findings, {}, month)


# -- the made-up company, over many seeds ------------------------------------------


def table(db: Any, name: str, columns: str, rows: list[tuple[Any, ...]], folder: Path) -> None:
    """Rows into DuckDB through one file: row by row it takes a minute for a month of attendance."""
    path = folder / f"{name}.csv"
    path.write_text("".join(",".join(str(v) for v in r) + "\n" for r in rows), encoding="utf-8")
    db.execute(f"CREATE TABLE {name} ({columns})")
    db.execute(f"COPY {name} FROM '{path}' (HEADER false)")


def truth_says(sample: dict[str, Any], folder: Path) -> tuple[Decimal, Decimal]:
    """(should have been billed, was billed) for November, over the posts that have an agreed rate, in SQL over the clean truth."""
    t = sample["truth"]
    index = {id(g): i for i, g in enumerate(t["groups"])}
    db = duckdb.connect()
    table(db, "g", "id INT, rate DECIMAL(12,2), new DECIMAL(12,2), priced BOOL", [(i, g["rate"], g["new"], not g.get("no_rate")) for i, g in enumerate(t["groups"])], folder)
    table(db, "att", "g INT, day INT, n DECIMAL(12,2), o DECIMAL(12,2), ok BOOL", [(index[id(a["g"])], a["date"].day, a["n"], a["o"], a["ok"]) for a in t["att"]], folder)
    table(db, "inv", "g INT, amount DECIMAL(14,2)", [(index[id(x["g"])], x["amount"]) for x in t["lines"]], folder)
    should = db.execute("SELECT SUM((n + o * 1.5) * CASE WHEN day >= 16 THEN new ELSE rate END) FROM att JOIN g ON g.id = att.g WHERE ok AND priced").fetchone()[0]
    billed = db.execute("SELECT SUM(amount) FROM inv JOIN g ON g.id = inv.g WHERE priced").fetchone()[0]
    return D(str(should)), D(str(billed))


def shape(check: int, bucket: str, site: str, role: str, who: str, money: Decimal) -> tuple[Any, ...]:
    return (check, bucket, site, "", who, D(0)) if check in (9, 11) else (check, bucket, site, role, "", money)


@pytest.mark.parametrize("seed", SEEDS)
def test_every_planted_mistake_is_found_none_is_invented_and_the_sums_are_the_answer_keys(tmp_path: Path, seed: int) -> None:
    sample = billing_sample.make(seed)
    run = run_of(loaded(tmp_path, sample["files"]))
    want = Counter(shape(k["check"], k["bucket"], k["site"], k["role"], k["who"], k["amount"]) for k in sample["key"])
    got = Counter(shape(f["check"], f["bucket"], f["site"], f["role"], f["who"], f["money"]) for f in run.findings)
    assert got - want == Counter(), "found what was not planted"
    assert want - got == Counter(), "missed what was planted"
    for f in run.findings:  # not approved is a matter of getting a signature; a pair with equal hours may be one invoice gone astray
        assert f["status"] == ("look" if f["check"] == 10 or f["pair"] else "sure"), f["text"]
    t = sums(run)
    for bucket in billing.BUCKETS:
        assert t[bucket] == sum((k["amount"] for k in sample["key"] if k["bucket"] == bucket), D(0)), bucket
    should, billed = truth_says(sample, tmp_path)
    assert t["bill"] - t["back"] == should - billed, "a ringgit was counted twice or lost"


def test_a_company_with_nothing_wrong_is_told_that_nothing_is_wrong(tmp_path: Path) -> None:
    for seed in (1, 2, 3):
        book = loaded(tmp_path / str(seed), billing_sample.make(seed, faults=False)["files"])
        assert run_of(book).findings == []
        got = billing.view(book.state())["result"]
        assert got["headline"] == "Nothing is wrong in November 2026: what was worked matches what was billed"
        assert set(got["totals"].values()) == {"0"}


# -- the hard cases ------------------------------------------------------------------


def test_a_rate_that_changes_in_the_middle_of_the_month(tmp_path: Path) -> None:
    rates = csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,1/1/2026,15/11/2026", "Acme,Hall,Guard,12,18,16/11/2026,")
    right = small(tmp_path / "a", days(30), ["I1,Nov 2026,Acme,Hall,Guard,240,0,,2640"], rates)  # 120 h at 10 and 120 h at 12
    assert found(right) == []
    old = small(tmp_path / "b", days(30), ["I1,Nov 2026,Acme,Hall,Guard,240,0,10,2400"], rates)
    assert found(old) == [(3, "bill", D("240.00"), "sure")]


def test_one_line_covering_the_wrong_hours_the_wrong_rate_and_overtime_as_normal_counts_each_ringgit_once(tmp_path: Path) -> None:
    # 80 normal and 20 overtime worked: should be 800 + 300 = 1100. Billed 95 "normal" at 9 = 855.
    run = small(tmp_path, days(10, ot=2), ["I1,Nov 2026,Acme,Hall,Guard,95,0,9,855"])
    assert found(run) == [(1, "bill", D("75.00"), "sure"), (3, "bill", D("95.00"), "sure"), (4, "bill", D("75.00"), "sure")]
    assert sums(run)["bill"] == D("1100") - D("855")
    lines = [x for f in run.findings if f["bucket"] == "bill" for x in f["lines"]]
    assert sum(x["amount"] for x in lines) == D("245.00")


def test_billed_too_much_and_too_little_elsewhere_are_never_set_against_each_other(tmp_path: Path) -> None:
    rates = csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,,", "Acme,Yard,Guard,10,15,,")
    run = small(tmp_path, days(10) + days(10, site="Yard", worker="Bo"), ["I1,Nov 2026,Acme,Hall,Guard,100,0,10,1000", "I2,Nov 2026,Acme,Yard,Guard,60,0,10,600"], rates)
    assert sums(run) == {"bill": D("200.00"), "back": D("200.00"), "hold": D(0)}


def two_sites(tmp_path: Path, hall: int, yard: int) -> Any:
    rates = csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,,", "Zeta,Yard,Guard,12,18,,")
    return small(tmp_path, days(10) + days(10, site="Yard", worker="Bo"), [f"I1,Nov 2026,Acme,Hall,Guard,{hall},0,10,{hall * 10}", f"I2,Nov 2026,Zeta,Yard,Guard,{yard},0,12,{yard * 12}"], rates)


def test_exactly_as_many_hours_missing_here_as_too_many_there_may_be_the_wrong_client(tmp_path: Path) -> None:
    run = two_sites(tmp_path / "a", 45, 115)  # Hall 35 short, Yard 35 over
    assert found(run) == [(1, "bill", D("350.00"), "look"), (2, "back", D("420.00"), "look")]
    short, over = sorted(run.findings, key=lambda f: f["check"])
    assert short["pair"] == over["id"] and over["pair"] == short["id"] and "wrong client" in short["why"][0] and "Yard" in short["why"][0]
    assert sums(run) == {"bill": D("350.00"), "back": D("420.00"), "hold": D(0)}, "the link changes no total"
    close = two_sites(tmp_path / "b", 45, 114)  # 35 short and 34 over is only close
    assert [f["status"] for f in close.findings] == ["sure", "sure"] and not any(f["pair"] for f in close.findings)


def test_a_credit_note_takes_its_hours_back(tmp_path: Path) -> None:
    run = small(tmp_path, days(10), ["I1,Nov 2026,Acme,Hall,Guard,96,0,10,960", "CN1,Nov 2026,Acme,Hall,Guard,-16,0,10,-160"])
    assert found(run) == []
    minus_on_the_amount_only = small(tmp_path / "b", days(10), ["I1,Nov 2026,Acme,Hall,Guard,96,0,10,960", "CN1,Nov 2026,Acme,Hall,Guard,16,0,10,(160.00)"])
    assert found(minus_on_the_amount_only) == []


def test_an_invoice_that_covers_two_months_is_compared_only_when_both_are_there(tmp_path: Path) -> None:
    line = "I1,15/10/2026 - 14/11/2026,Acme,Hall,Guard,160,0,10,1600"
    one = small(tmp_path / "one", days(14), [line])
    assert found(one) == [(1, "", D("0.00"), "look")] and "not compared" in one.findings[0]["text"]
    assert sums(one) == {"bill": D(0), "back": D(0), "hold": D(0)}
    both = small(tmp_path / "both", days(6, month=10, start=20) + days(14), [line])
    assert found(both) == [] and both.months == ["2026-10", "2026-11"]


def test_a_bill_sent_late_for_an_older_month_is_not_set_against_this_month(tmp_path: Path) -> None:
    run = small(tmp_path, days(10), ["I1,Nov 2026,Acme,Hall,Guard,80,0,10,800", "I2,Oct 2026,Acme,Hall,Guard,8,0,10,80"])
    assert found(run) == [] and len(run.outside) == 1 and "October 2026" in run.outside[0]["why"]


def test_hours_that_are_not_approved_are_never_in_what_can_be_billed(tmp_path: Path) -> None:
    run = small(tmp_path, days(10) + days(3, approved="No", start=20), ["I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"])
    assert found(run) == [(10, "", D("240.00"), "look")]
    assert sums(run)["bill"] == 0
    early = small(tmp_path / "b", days(10) + days(3, approved="No", start=20), ["I1,Nov 2026,Acme,Hall,Guard,104,0,10,1040"])
    assert found(early) == [(10, "", D("240.00"), "look")] and sums(early)["back"] == 0 and "already billed" in early.findings[0]["text"]


def test_an_invoice_line_twice_is_counted_once_and_two_equal_lines_that_were_both_worked_are_left_alone(tmp_path: Path) -> None:
    line = "I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"
    twice = small(tmp_path / "a", days(10), [line, line])
    assert found(twice) == [(7, "back", D("800.00"), "sure")]
    two_people = small(tmp_path / "b", days(10) + days(10, worker="Bo"), [line, line])
    assert found(two_people) == []


def test_a_site_that_is_on_an_invoice_and_in_no_attendance(tmp_path: Path) -> None:
    run = small(tmp_path, days(10), ["I1,Nov 2026,Acme,Hall,Guard,80,0,10,800", "I2,Nov 2026,Acme,Ghost Tower,Guard,8,0,11,88"])
    assert found(run) == [(2, "back", D("88.00"), "look")] and "no attendance at all" in run.findings[0]["text"]


def test_the_subcontractor_is_checked_and_each_ringgit_is_held_once(tmp_path: Path) -> None:
    att = days(10, employer="Gemilang")
    inv = ["I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"]
    bill = "Gemilang,B1,Nov 2026,Hall,Guard,100,8,800,7"
    run = small(tmp_path, att, inv, ONE_RATE, csv_("subs.csv", SUBS, bill, bill))
    # sent twice: 800. Of the other 100 hours, 20 have no attendance: 160. The 80 that were worked cost 1 too much each: 80.
    assert found(run) == [(6, "hold", D("160.00"), "sure"), (7, "hold", D("800.00"), "sure"), (8, "hold", D("80.00"), "sure")]
    assert sums(run)["hold"] == D("1600") - 80 * D(7)


def test_a_worker_over_24_hours_and_a_copied_attendance_row(tmp_path: Path) -> None:
    att = days(10) + ["3/11/2026,Ana,Yard,Guard,8,10,Yes,", days(1)[0]]
    run = small(tmp_path, att, ["I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"])
    said = " ".join(f["text"] for f in run.findings if f["check"] == 9)
    assert "26 hours on 3 November at Hall and Yard" in said and "Counted once" in said
    assert not [f for f in run.findings if f["check"] == 1 and f["site"] == "Hall"]  # the copy did not become missing money


def test_without_a_rate_file_the_checks_that_need_it_are_off_and_said(tmp_path: Path) -> None:
    run = small(tmp_path, days(10), ["I1,Nov 2026,Acme,Hall,Guard,72,0,10,720"], None)
    assert found(run) == [(1, "bill", D("80.00"), "look")]
    assert any("No rate file" in n for n in run.not_done) and any("No pay list" in n for n in run.not_done) and any("No subcontractor" in n for n in run.not_done)


def test_a_rate_typed_by_a_person_prices_the_hours_and_is_marked_as_typed(tmp_path: Path) -> None:
    rates = csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,,")
    files = [csv_("att.csv", ATT, *days(10), *days(10, site="Yard", worker="Bo", ot=2)), csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"), rates]
    book = loaded(tmp_path, files)
    got = billing.view(book.state())["result"]
    assert got["unpriced"] == [{"site": "Yard", "role": "Guard", "client": "", "hours": "100"}] and got["totals"]["bill"] == "0"
    for wrong in ("", "x", "-3", "0"):
        if wrong:
            with pytest.raises(billing.BillingError):
                book.type_rate("Yard", "Guard", wrong, "", "Olga")
    with pytest.raises(billing.BillingError, match="no unpriced hours"):
        book.type_rate("Hall", "Guard", "99", "", "Olga")
    book.type_rate("Yard", "Guard", "RM 12.00", "1.5", "Olga")
    got = billing.view(book.state())["result"]
    assert got["totals"]["bill"] == "1320.00" and got["unpriced"] == []  # 80 h at 12 and 20 h at 18
    (f,) = got["findings"]
    assert f["typed"] and f["status"] == "look" and "typed here by Olga" in f["why"][-1]
    made = load_workbook(io.BytesIO(billing.excel(book.state())))
    assert "Rate typed by a person" in made["Lines to invoice"]["H2"].value and any("Rate typed by Olga" in str(c.value) for c in made["Summary"]["A"])
    book.type_rate("Yard", "Guard", "", "", "Olga")
    assert billing.view(book.state())["result"]["totals"]["bill"] == "0"


# -- names ---------------------------------------------------------------------------


def names_files() -> list[tuple[str, bytes]]:
    return [
        csv_("att.csv", ATT, *days(5, site="Menara Sinar"), *days(5, site="MENARA SINAR ", start=6)),
        csv_("inv.csv", INV, "I1,Nov 2026,Acme,Menara Sinar Sdn Bhd,Guard,80,0,10,800"),
        csv_("rates.csv", RATES, "Acme,Menara Sinar,Guard,10,15,,"),
    ]


def test_names_that_differ_are_asked_and_never_joined_silently_and_the_answer_is_remembered(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    for name, data in names_files():
        book.add_file(name, data)
    state = book.state()
    assert state["run"] is None and not state["confirmed"], "nothing is worked out before the person has looked"
    (ask,) = [a for a in state["asks"] if a["kind"] == "site"]
    assert sorted(ask["names"]) == ["MENARA SINAR ", "Menara Sinar", "Menara Sinar Sdn Bhd"] and ask["to"] == "Menara Sinar"
    book.confirm({"names": state["asks"]})
    assert run_of(book).findings == []
    book.clear()
    for name, data in names_files():  # next month: the same spellings
        book.add_file(name, data)
    assert book.state()["asks"] == []
    book.confirm({})
    assert run_of(book).findings == []


def test_names_the_person_keeps_apart_stay_apart(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    for name, data in names_files():
        book.add_file(name, data)
    book.confirm({"names": [{**a, "join": False} for a in book.state()["asks"]]})
    assert len({f["site"] for f in run_of(book).findings}) > 1 and book.state()["asks"] == []


def test_a_typing_mistake_is_offered_without_a_tick_and_two_towers_are_not_offered(tmp_path: Path) -> None:
    data = {"rates": [{"site": "Harbourlight Tower A"}, {"site": "Harbourlight Tower B"}], "attendance": [{"site": "Harbourlite Tower A"}]}
    asks = billing.proposals(data, {})
    assert [(sorted(a["names"]), a["join"]) for a in asks] == [(["Harbourlight Tower A", "Harbourlite Tower A"], False)]


# -- files -----------------------------------------------------------------------------


def book_of(*rows: list[Any]) -> bytes:
    book = Workbook()
    for r in rows:
        book.active.append(r)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_a_wrong_file_is_refused_and_a_password_is_named(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    with pytest.raises(billing.BillingError, match="does not look like"):
        book.add_file("menu.csv", b"Name,Price,Site\r\nTea,2,Hall\r\n")
    with pytest.raises(billing.BillingError, match="No row of headings"):
        book.add_file("letter.csv", b"Dear sir,\r\nthank you\r\n")
    with pytest.raises(billing.BillingError, match="password"):
        book.add_file("locked.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 200 + "EncryptedPackage".encode("utf-16-le") + b"\0" * 200)
    with pytest.raises(billing.BillingError, match="Add an Excel file"):
        book.add_file("scan.pdf", b"%PDF-1.4 ...")
    assert not book.any


def test_two_halves_of_a_month_the_same_file_twice_and_a_corrected_copy(tmp_path: Path) -> None:
    first, second = csv_("first half.csv", ATT, *days(5)), csv_("second half.csv", ATT, *days(5, start=16))
    book = billing.Book(tmp_path)
    for name, data in (first, second, csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,80,0,10,800"), ONE_RATE):
        book.add_file(name, data)
    book.confirm({})
    assert run_of(book).findings == []
    for name in ("first half.csv", "copy of first.csv"):
        with pytest.raises(billing.BillingError, match="not added twice"):
            book.add_file(name, first[1])
    assert len(book.state()["files"]) == 4
    note = book.add_file("second half.csv", csv_("x", ATT, *days(6, start=16))[1])["note"]
    assert "took the place" in note and len(book.state()["files"]) == 4
    book.confirm({})
    assert found(run_of(book)) == [(1, "bill", D("80.00"), "sure")]


def test_headings_in_malay_and_in_chinese(tmp_path: Path) -> None:
    malay = [
        csv_("kehadiran.csv", "Tarikh,Nama Pekerja,Tapak,Jawatan,Syif,Jam,Kerja Lebih Masa,Lulus", "1/11/2026,Ana,Hall,Guard,Malam,8,2,Ya", "2/11/2026,Ana,Hall,Guard,Pagi,8,0,Ya"),
        csv_("invois.csv", "No Invois,Bulan,Pelanggan,Tapak,Jawatan,Jam,Jam OT,Kadar,Jumlah", "I1,Nov 2026,Acme,Hall,Guard,8,2,10,110"),
        csv_("kadar.csv", "Pelanggan,Tapak,Jawatan,Kadar,Kadar OT,Dari,Hingga", "Acme,Hall,Guard,10,15,1/1/2026,31/12/2026"),
    ]
    chinese = [
        csv_("考勤.csv", "日期,姓名,地点,岗位,工时,加班工时,批准", "2026年11月1日,Ana,Hall,Guard,8,2,是", "2026年11月2日,Ana,Hall,Guard,8,0,是"),
        csv_("发票.csv", "发票号,月份,客户,地点,岗位,工时,加班工时,单价,金额", "I1,2026年11月,Acme,Hall,Guard,8,2,10,110"),
        csv_("价目.csv", "客户,地点,岗位,单价,加班单价,开始日期,结束日期", "Acme,Hall,Guard,10,15,2026-01-01,2026-12-31"),
    ]
    for i, files in enumerate((malay, chinese)):
        book = loaded(tmp_path / str(i), files)
        assert book.state()["not_read"] == [] and found(run_of(book)) == [(1, "bill", D("80.00"), "sure")], book.state()["not_read"]


def test_a_row_that_cannot_be_read_is_listed_with_its_number_and_makes_the_finding_please_look(tmp_path: Path) -> None:
    att = book_of(
        ["Attendance"], ATT.split(","), ["1/11/2026", "Ana", "Hall", "Guard", 8, 0, "Yes"], ["2/11/2026", "Ana", "Hall", "Guard", "=4+4", 0, "Yes"],
        ["31/11/2026", "Ana", "Hall", "Guard", 8, 0, "Yes"], ["3/11/2026", "Ana", "Hall", "Guard", "eight", 0, "Yes"], ["4/11/2026", "Ana", "Hall", "Guard", 8, 0, "maybe"],
    )  # fmt: skip
    book = loaded(tmp_path, [("att.xlsx", att), csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,40,0,10,400"), ONE_RATE])
    bad = {b["row"]: b["why"] for b in book.state()["not_read"]}
    assert set(bad) == {4, 5, 6, 7} and "never calculated" in bad[4] and "not a date" in bad[5] and "not a number" in bad[6] and "neither yes nor no" in bad[7]
    (f,) = run_of(book).findings
    assert (f["check"], f["status"]) == (2, "look") and any("could not be read" in w for w in f["why"])


def test_messy_cells_title_rows_totals_and_merged_cells_are_read(tmp_path: Path) -> None:
    rates = Workbook()
    ws = rates.active
    for r in (["SERIMAS (made up)"], [], ["Client", "Site", "Role", "Bill Rate (RM)", "OT Multiplier"], ["Acme", "Hall", "Guard", "RM 1,000.50", "1.5x"], [None, None, "Cleaner", 8, 1.5]):
        ws.append(r)
    ws.merge_cells("A4:A5")
    ws.merge_cells("B4:B5")
    out = io.BytesIO()
    rates.save(out)
    att = csv_("att.csv", ATT, *days(2), "1/11/2026,Bo,Hall,Cleaner,8.0,,Yes,", "", "TOTAL,,,,24,,,")
    inv = csv_("inv.csv", INV, 'I1,November 2026,Acme,Hall,Guard,16,0,,"RM 16,008.00"', "I1,11/2026,Acme,Hall,Cleaner,8,0,8,64", "Grand Total,,,,,,,,16072")
    book = loaded(tmp_path, [att, inv, ("rates.xlsx", out.getvalue())])
    assert book.state()["not_read"] == [] and run_of(book).findings == []
    assert sum("totals were left out" in s for s in book.state()["skipped"]) == 2


def test_columns_that_cannot_be_told_apart_are_asked(tmp_path: Path) -> None:
    att = csv_("att.csv", "Date,Worker,Site,Role,Hours,Normal Hours,Approved", "1/11/2026,Ana,Hall,Guard,9,8,Yes")
    book = billing.Book(tmp_path)
    book.add_file(*att)
    book.add_file(*csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,8,0,10,80"))
    state = book.state()
    sheet = state["files"][0]["sheets"][0]
    assert sheet["unsure"] == ["hours"] and "hours" not in sheet["map"] and not state["ready"]
    with pytest.raises(billing.BillingError, match="still open"):
        book.confirm({})
    book.confirm({"sheets": [{"file": state["files"][0]["id"], "sheet": sheet["sheet"], "kind": "attendance", "map": {**sheet["map"], "hours": 5}}]})
    assert run_of(book).findings == []


# -- what is kept and what is taken away -----------------------------------------------------


def test_what_the_person_says_is_kept_and_not_a_problem_leaves_the_totals(tmp_path: Path) -> None:
    files = [csv_("att.csv", ATT, *days(10)), csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,72,0,10,720"), ONE_RATE]
    book = loaded(tmp_path, files)
    (f,) = run_of(book).findings
    with pytest.raises(billing.BillingError, match="few words"):
        book.answer(f["id"], "no", " ", "Olga")
    book.answer(f["id"], "no", "Free day agreed with the client", "Olga")
    got = billing.view(book.state())["result"]
    assert got["totals"]["bill"] == "0" and got["findings"][0]["reason"] == "Free day agreed with the client"
    sheet = load_workbook(io.BytesIO(billing.excel(book.state())))["1 Not billed"]
    assert sheet["G3"].value is None and "Not a problem: Free day" in sheet["K3"].value
    book.clear()  # December: the same thing again is shown, with what was said
    for name, data in [csv_("att.csv", ATT, *days(10, month=12)), csv_("inv.csv", INV, "I9,Dec 2026,Acme,Hall,Guard,72,0,10,720"), ONE_RATE]:
        book.add_file(name, data)
    book.confirm({})
    got = billing.view(book.state())["result"]
    assert got["findings"][0]["before"].startswith("For November 2026 you said this is not a problem") and got["totals"]["bill"] == "80.00"
    assert got["last"]["month_name"] == "November 2026"


def test_the_first_sheet_is_ready_to_paste_and_says_which_rows(tmp_path: Path) -> None:
    files = [csv_("att.csv", ATT, *days(10)), csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,72,0,10,720"), ONE_RATE]
    made = load_workbook(io.BytesIO(billing.excel(loaded(tmp_path, files).state())))
    assert made.sheetnames[0] == "Lines to invoice"
    rows = [[c.value for c in r] for r in made.active.iter_rows()]
    assert rows[0] == ["Client", "Site", "Role", "Period", "Hours", "Rate (RM)", "Amount (RM)", "Reason", "Source rows"]
    assert rows[1] == ["Acme", "Hall", "Guard", "November 2026", 8, 10, "=ROUND(E2*F2,2)", "Worked, not billed, normal", "att.csv rows 2 to 11; inv.csv row 2; rates.csv row 2"]
    assert len(rows) == 2, "nothing under the lines, so a paste takes only lines"


def test_words_from_a_file_never_become_a_formula(tmp_path: Path) -> None:
    att = csv_("att.csv", ATT, *[d.replace("Ana", '"=HYPERLINK(""http://x"")"') for d in days(10)])
    book = loaded(tmp_path, [att, csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,72,0,10,720"), ONE_RATE])
    made = load_workbook(io.BytesIO(billing.excel(book.state())))
    for ws in made:
        for row in ws.iter_rows():
            for c in row:
                assert not (c.data_type == "f" and "HYPERLINK" in str(c.value))


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice")
def test_the_excel_file_calculates_to_the_same_sums_as_the_page(tmp_path: Path) -> None:
    book = loaded(tmp_path / "b", billing_sample.make(5)["files"])
    (tmp_path / "check.xlsx").write_bytes(billing.excel(book.state()))
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{tmp_path}/lo", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(tmp_path / "out"), str(tmp_path / "check.xlsx")], check=True, capture_output=True, timeout=180)  # noqa: S603, S607
    made = load_workbook(tmp_path / "out" / "check.xlsx", data_only=True)
    page = {k: D(v) for k, v in billing.view(book.state())["result"]["totals"].items()}
    summary = made["Summary"]
    assert [D(str(summary[c].value)).quantize(D("0.01")) for c in ("B4", "C4", "D4")] == [page["bill"], page["back"], page["hold"]]
    lines = sum((D(str(r[0].value)).quantize(D("0.01")) for r in made["Lines to invoice"].iter_rows(min_row=2, min_col=7, max_col=7)), D(0))
    assert lines == page["bill"]
    errors = [c.coordinate for ws in made for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]
    assert errors == []


def test_a_hundred_thousand_attendance_rows(tmp_path: Path) -> None:
    sites = [f"Site {i}" for i in range(200)]
    att = [f"{1 + d}/11/2026,W{w},{sites[w % 200]},Guard,8,0,Yes," for w in range(3400) for d in range(30)][:100_000]
    hours = Counter()
    for line in att:
        hours[line.split(",")[2]] += 8
    rates = csv_("rates.csv", RATES, *[f"Acme,{s},Guard,10,15,," for s in sites])
    billed = {s: hours[s] - (8 if i == 7 else 0) for i, s in enumerate(sites)}
    inv = csv_("inv.csv", INV, *[f"I{i},Nov 2026,Acme,{s},Guard,{billed[s]},0,10,{billed[s] * 10}" for i, s in enumerate(sites)])
    began = time.monotonic()
    book = loaded(tmp_path, [csv_("att.csv", ATT, *att), inv, rates])
    run = run_of(book)
    took = time.monotonic() - began
    print(f"\n100,000 rows: {took:.1f} s")
    assert found(run) == [(1, "bill", D("80.00"), "sure")] and took < 90


# -- over HTTP ------------------------------------------------------------------------


def test_over_http_with_people_and_what_a_viewer_may_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.crew_joined import Joined

    app = Joined(tmp_path, monkeypatch)
    try:
        up = {"content-type": "application/octet-stream"}
        assert app.vic.post("/crew/billing/try", json={}).status_code == 403
        assert app.vic.post("/crew/billing/files?name=a.csv", content=b"x", headers=up).status_code == 403
        got = app.ben.post("/crew/billing/try", json={"kind": "hour"}).json()
        assert got["made_up"] and got["result"]["findings"] and app.vic.get("/crew/billing").json()["can_change"] is False
        one = got["result"]["findings"][0]
        rows = app.vic.get("/crew/billing/finding", params={"id": one["id"]}).json()["rows"]
        assert rows[0]["rows"][0]["row"] > 1 and rows[0]["rows"][0]["cells"]
        assert app.vic.post("/crew/billing/answer", json={"id": one["id"], "answer": "agree"}).status_code == 403
        gap = got["result"]["unpriced"][0]
        typed = {"site": gap["site"], "role": gap["role"], "rate": "11", "ot": "1.5"}
        assert app.vic.post("/crew/billing/rate", json=typed).status_code == 403
        assert app.ben.post("/crew/billing/rate", json=typed).json()["typed"][0]["by"] == "Ben Member"
        said = app.ben.post("/crew/billing/answer", json={"id": one["id"], "answer": "agree"}).json()
        assert next(f for f in said["result"]["findings"] if f["id"] == one["id"])["answer"] == "agree"
        excel = app.ben.get("/crew/billing/excel")
        assert excel.status_code == 200 and load_workbook(io.BytesIO(excel.content))["Summary"]["A1"].value.startswith("Billing check")
        slides = app.ben.post("/crew/billing/slides")
        assert slides.status_code in (200, 422, 502), slides.text
        assert app.ben.post("/crew/billing/confirm", json={"sheets": "x"}).status_code == 422
        assert app.ben.post("/crew/billing/confirm", json={"sheets": [{"file": 999, "sheet": "x", "kind": "", "map": {}}]}).status_code == 409
        # your own first file takes the made-up company away, and nothing of it mixes in
        assert app.ben.post("/crew/billing/files?name=att.csv", content=csv_("att.csv", ATT, *days(3))[1], headers=up).status_code == 201
        now = app.ben.get("/crew/billing").json()
        assert not now["made_up"] and [f["name"] for f in now["files"]] == ["att.csv"] and "result" not in now
        assert app.ben.delete("/crew/billing").json()["files"] == []
    finally:
        app.close()
