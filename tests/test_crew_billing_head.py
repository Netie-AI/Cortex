"""Billing by the head, by guard post, by shift and by the hour: hundreds of made-up companies with planted mistakes, and the guards.

The answer key comes from ``crew_billing_gen``, which never looks at the code under test.
"""

from __future__ import annotations

import io
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from CortexOS.crew import billing, billing_read, billing_sample
from tests import crew_billing_gen as gen
from tests.test_crew_billing import csv_

D = Decimal


def load(folder: Path, files: list[tuple[str, bytes]], side: str = "send", basis: str = "", **more: Any) -> billing.Book:
    book = billing.Book(folder)
    for name, data in files:
        book.add_file(name, data)
    with book.db() as db:
        book._set(db, "side", side)
    state = book.state()
    book.confirm({"names": state["asks"], "side": side, "basis": {k: basis or g["guess"] for g in state["basis"] for k in g["keys"]}, **more})
    return book


def result(book: billing.Book) -> dict[str, Any]:
    return billing.view(book.state())["result"]


def seen(book: billing.Book) -> Counter[tuple[int, str, str, Decimal]]:
    return Counter((f["check"], f["bucket"], f["site"], f["money"]) for f in book.state()["run"].findings if f["check"] not in (18, 20))


@pytest.mark.parametrize("group", [*gen.BASES, "mixed"])
def test_every_planted_mistake_is_found_and_nothing_is_invented(tmp_path: Path, group: str) -> None:
    planted = found = missed = alarms = sites = count = 0
    wrong: list[str] = []
    for name, seed, bases, side in gen.companies():
        if name != group:
            continue
        company = gen.Company(seed, bases)
        files = company.files()
        if not company.invoices:  # nothing billed at all: the page asks for the invoice file, which is its own test
            continue
        book = load(tmp_path / str(seed), files, side)
        want, got = Counter(company.key), seen(book)
        count += 1
        sites += len(bases)
        planted += sum(want.values())
        found += sum((want & got).values())
        missed += sum((want - got).values())
        alarms += sum((got - want).values())
        if want != got and len(wrong) < 3:
            wrong.append(f"seed {seed} {company.planted}: missed {dict(want - got)} invented {dict(got - want)}")
        run = book.state()["run"]
        assert not run.stops, (seed, company.planted)
        for bucket in ("bill", "back"):
            assert billing.totals(run.findings, {}, "2026-11")[bucket] == sum((m for _, b, _, m in company.key if b == bucket), D(0)) or want != got
    print(f"\n{group}: {count} companies, {sites} sites, planted {planted}, found {found}, missed {missed}, false alarms {alarms}")
    assert not wrong, "\n".join(wrong)
    assert count >= (40 if group == "mixed" else 55) and planted > 50


# -- the guards: each of these fails when its rule is taken out ----------------------------------

HEAD_RATES = ["NAMA PELANGGAN", "LOKASI", "BIL. PEKERJA (KONTRAK)", "KADAR SEORANG / SEBULAN (RM)", "POTONGAN TIDAK HADIR SEHARI (RM)"]


def firm(seed: int = 1, fault: str = "none", basis: str = "head") -> gen.Company:
    company = gen.Company(seed, [])
    company.site("HALL", "Acme", basis, fault)
    return company


def test_far_apart_figures_are_a_question_and_never_money(tmp_path: Path) -> None:
    company = firm(3)
    book = load(tmp_path, company.files(), basis="hour")  # a price a month read as a price an hour
    got = result(book)
    assert got["findings"] == [] and set(got["totals"].values()) == {"0"}
    assert got["headline"] == "The figures for November 2026 need one answer first"
    (stop,) = got["stops"]
    assert stop["client"] == "Acme" and stop["keys"] == ["hall"]
    book.set_basis(stop["keys"], "head")
    assert result(book)["stops"] == [] and result(book)["findings"] == []


def test_a_total_that_is_far_apart_stops_too(tmp_path: Path) -> None:
    files = [
        csv_("att.csv", "Date,Worker,Site,Role,Hours", *[f"{d}/11/2026,W{w},Hall,Guard,8" for w in range(6) for d in range(1, 31)]),
        csv_("inv.csv", "Invoice No,Period,Client,Site,Role,Hours,Rate,Amount", "I1,Nov 2026,Acme,Hall,Guard,100,10,1000"),
    ]
    got = result(load(tmp_path, files))
    assert got["stops"] and got["findings"] == []


def test_a_price_without_its_unit_is_shown_as_a_guess_and_asked_before_any_figure(tmp_path: Path) -> None:
    files = [("rates.csv", b"Client,Site,Heads,Rate\r\nAcme,HALL,4,2600\r\n"), firm().files()[1]]
    files.append(csv_("inv.csv", "Invoice No,Date,Client,Site,Qty,Unit Price,Amount", "I1,30/11/2026,Acme,HALL,4,2600,10400"))
    book = billing.Book(tmp_path)
    for name, data in files:
        book.add_file(name, data)
    state = book.state()
    (ask,) = state["basis"]
    assert ask["guess"] == "head" and not ask["sure"]
    book.confirm({})
    assert book.state()["run"] is None and not book.state()["confirmed"]
    book.confirm({"basis": {"hall": "head"}})
    assert book.state()["run"] is not None


@pytest.mark.parametrize(("dated", "text", "month"), [("15/11/2026", "Services", "2026-10"), ("16/11/2026", "Services", "2026-11"), ("30/11/2026", "Services", "2026-11"), ("5/11/2026", "Services - Nov 2026", "2026-11")])
def test_the_month_before_is_only_for_a_paper_of_the_first_half_and_a_named_month_wins(tmp_path: Path, dated: str, text: str, month: str) -> None:
    files = [
        csv_("att.csv", "Date,Worker,Site,Hours", *[f"{d}/{m}/2026,Ana,Hall,8" for m in (10, 11) for d in range(1, 11)]),
        csv_("inv.csv", "Invoice No,Date,Client,Site,Description,Hours,Rate,Amount", f"I1,{dated},Acme,Hall,{text},80,10,800"),
    ]
    run = load(tmp_path, files, date_rule="before").state()["run"]
    assert [f["month"] for f in run.findings] == [{"2026-10": "2026-11", "2026-11": "2026-10"}[month]], "only the other month is unbilled"


def test_somebody_standing_in_is_not_a_deduction_and_not_an_extra_person(tmp_path: Path) -> None:
    for seed in range(8):
        company = firm(seed, "replaced")
        assert result(load(tmp_path / str(seed), company.files()))["findings"] == []


def test_a_mark_nobody_explained_is_asked_once_and_never_guessed(tmp_path: Path) -> None:
    company = firm()
    company.grids[0][1][5][2 + 2] = "K"
    book = billing.Book(tmp_path)
    for name, data in company.files():
        book.add_file(name, data)
    (ask,) = book.state()["codes"]
    assert ask["code"] == "K" and "HALL" in ask["example"]
    with pytest.raises(billing.BillingError, match="what these attendance marks mean: K"):
        book.confirm({})
    book.confirm({"codes": {"K": "absent"}})
    assert [f["check"] for f in book.state()["run"].findings] == [13]
    book.clear()
    for name, data in company.files():
        book.add_file(name, data)
    assert book.state()["codes"] == [], "it is remembered"
    assert billing_read.mark_of("X", {})[1] == "", "X means present to some and absent to others"


def test_the_deduction_nobody_wrote_down_is_asked_and_called_an_assumption(tmp_path: Path) -> None:
    company = firm(5, "absent")
    company.rates["head"][0][4] = None
    book = load(tmp_path, company.files())
    got = result(book)
    (f,) = got["findings"]
    assert f["status"] == "look" and any("our assumption" in w for w in f["why"])
    price = D(str(company.rates["head"][0][3]))
    assert got["ask_deduct"] == [{"site": "HALL", "value": str((price / 30).quantize(D("0.01")))}]
    book.set_deduct("100")
    missed = company.key[0][3] / D(str(firm(5, "absent").rates["head"][0][4]))
    assert D(result(book)["totals"]["back"]) == missed * 100 and result(book)["ask_deduct"] == []


def test_sst_is_said_on_its_own_and_is_in_no_figure(tmp_path: Path) -> None:
    for fault, inside in (("sst", False), ("sst_inside", True)):
        company = firm(2, fault, "post")
        got = result(load(tmp_path / fault, company.files()))
        assert got["findings"] == [] and [x["inside"] for x in got["sst"]] == [inside] and D(got["sst"][0]["amount"]) > 0


def test_days_of_the_month_are_read_from_the_files_or_asked(tmp_path: Path) -> None:
    company = firm(2, "none", "post")
    for row in company.rates["post"]:
        row[5] = None
    book = load(tmp_path, company.files())
    got = result(book)
    assert got["ask_days"] and [f["check"] for f in got["findings"]] == [3], "30 days of November against an invoice for 30.5"
    assert any("assumption" in w for w in got["findings"][0]["why"])
    book.set_days("30.5")
    assert result(book)["findings"] == [] and not result(book)["ask_days"]


def test_the_one_who_pays_reads_it_in_their_words_and_the_guard_bill_needs_no_second_engine(tmp_path: Path) -> None:
    sample = billing_sample.make_payer(1)
    book = load(tmp_path, sample["files"], "pay")
    got = result(book)
    assert got["headline"].startswith("Do not pay RM ") and got["side"] == "pay"
    titles = {f["title"] for f in got["findings"]}
    assert {"Billed for people who were not there", "Attendance missing or not signed"} <= titles
    assert any(f["rows"] for f in book.state()["run"].findings)
    made = load_workbook(io.BytesIO(billing.excel(book.state(), made_up=True)))
    assert made["Summary"]["C3"].value == "Do not pay, or ask back" and "MADE-UP" in made["Summary"]["A1"].value


@pytest.mark.parametrize(("make", "side"), [(billing_sample.make_heads, "send"), (billing_sample.make_payer, "pay")])
def test_the_made_up_companies_of_the_page_match_their_keys(tmp_path: Path, make: Any, side: str) -> None:
    for seed in range(1, 6):
        for faults in (True, False):
            sample = make(seed, faults=faults)
            got = seen(load(tmp_path / f"{seed}{faults}", sample["files"], side))
            assert got == Counter((k["check"], k["bucket"], k["site"], k["amount"]) for k in sample["key"]), (seed, faults)


def test_proof_names_the_site_and_the_missing_file_is_named(tmp_path: Path) -> None:
    company = firm(5, "absent")
    files = company.files()[:2]  # an invoice with no site column: the site is read from its words, and the proof still names it
    price = company.rates["head"][0][3]
    heads = company.rates["head"][0][2]
    files.append(csv_("inv.csv", "Invoice No,Date,Client,Description,Qty,UOM,Unit Price,Amount", f"I1,30/11/2026,Acme,Cleaning at HALL - Nov 2026,{heads},PAX,{price},{heads * price}"))
    book = load(tmp_path / "a", files)
    (f,) = book.state()["run"].findings
    for group in billing.detail(book.state(), f["id"])["rows"]:
        assert all(["Site", "HALL"] in r["cells"] or any(v == "HALL" for _, v in r["cells"]) for r in group["rows"]), group["title"]
    half = billing.Book(tmp_path / "b")
    half.add_file(*company.files()[1])
    with pytest.raises(billing.BillingError, match="The invoices file is missing"):
        half.confirm({"basis": {"hall": "head"}})


@pytest.mark.parametrize("basis", gen.BASES)
def test_the_lines_of_the_excel_file_add_up_to_the_page(tmp_path: Path, basis: str) -> None:
    import shutil
    import subprocess

    if not shutil.which("soffice"):
        pytest.skip("no LibreOffice")
    company = gen.Company(31, [basis] * 4)
    company.site("NOBILL", "Zed", basis, "no_invoice")
    company.site("CHEAP", "Yan", basis, "cheap")
    book = load(tmp_path / "b", company.files())
    (tmp_path / "check.xlsx").write_bytes(billing.excel(book.state()))
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{tmp_path}/lo", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(tmp_path / "out"), str(tmp_path / "check.xlsx")], check=True, capture_output=True, timeout=180)  # noqa: S603, S607
    made = load_workbook(tmp_path / "out" / "check.xlsx", data_only=True)
    page = {k: D(v) for k, v in result(book)["totals"].items()}
    assert page["bill"] > 0
    assert [D(str(made["Summary"][c].value or 0)).quantize(D("0.01")) for c in ("B4", "C4", "D4")] == [page["bill"], page["back"], page["hold"]]
    lines = sum((D(str(r[0].value or 0)).quantize(D("0.01")) for r in made["Lines to invoice"].iter_rows(min_row=2, min_col=7, max_col=7)), D(0))
    assert lines == page["bill"]
