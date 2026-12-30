"""One factory, three firms, one week: papers that name no building, with a holiday, somebody away and somebody covering.

The papers were written by hand for a test by somebody who had not seen the code. What is billed wrongly is known: a night guard who
was absent (RM 120), a day at RM 125 for RM 110 (RM 15), a cleaner too many (RM 85), 3 x 85 written as 340 (RM 85) and a second
warehouse guard who never came (RM 105). One guard left after 6 of 12 hours.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import billing, billing_lines
from tests.test_crew_billing import csv_
from tests.test_crew_billing_payer import load, result, said

D = Decimal
FIRMS = ("Perisai Teguh Security", "Bersih Sentosa Services", "Kawalan Warisan Enterprise")
RATES = (
    "Vendor,Service,Unit,Rate (RM),Public Holiday Rate (RM)",
    f"{FIRMS[0]},Guard day shift (12h),shift,110,220",
    f"{FIRMS[0]},Guard night shift (12h),shift,120,240",
    f"{FIRMS[1]},Cleaner,day,85,170",
    f"{FIRMS[1]},Cleaning supervisor,day,110,220",
    f"{FIRMS[2]},Warehouse guard (12h),shift,105,210",
)


def gate(away: str = "Absent, no replacement") -> list[str]:
    out = ["Date,Guard Name,Company,Post,Shift,Time In,Time Out,Remarks"]
    for d in range(21, 28):
        note = "Public holiday" if d == 25 else ""
        who = ("Rahim", "MC", "", "") if d == 24 else ("Rahim", note, "07:00", "19:00")
        out.append(f"{d}/12/2026,{who[0]},{FIRMS[0]},Main gate,Day,{who[2]},{who[3]},{who[1]}")
        if d == 24:
            out.append(f"{d}/12/2026,Faizal,{FIRMS[0]},Main gate,Day,07:00,19:00,Cover for Rahim")
        times = ",".join(("", "", f'"{away}"')) if d == 22 else "19:00,01:00,Left early" if d == 27 else f"19:00,07:00,{note}"
        out.append(f"{d}/12/2026,Siva,{FIRMS[0]},Main gate,Night,{times}")
        if d == 23:
            out.append(f"{d}/12/2026,Faizal,{FIRMS[0]},Main gate,Night,19:00,07:00,Extra guard approved for stock take")
    return out


def cleaners() -> list[str]:
    out = [f"{FIRMS[1]},,,,", "December 2026 (week 4),,,,", "Date,Worker Name,Position,Attendance,Remarks"]
    for d in range(21, 27):
        for who, what in (("Nurul", "Cleaner"), ("Kavitha", "Cleaner"), ("Mei Ling", "Cleaner"), ("Hamid", "Cleaning supervisor")):
            mark = "Off,Public holiday" if d == 25 else "Absent,No replacement" if (d, who) == (22, "Kavitha") else "Present,"
            out.append(f"{d}/12/2026,{who},{what},{mark}")
    return out


def bill(firm: str, number: str, lines: list[str]) -> list[str]:
    return [f"{firm},,,,", f"INVOICE,{number},,,", "Invoice date,28/12/2026,,,", "Date,Description,Qty,Rate (RM),Amount (RM)", *lines]


def papers(**other: Callable[[], list[str]] | list[str]) -> list[tuple[str, bytes]]:
    guard = []
    for d in range(21, 28):
        day, night = (220, 240) if d == 25 else (125 if d == 26 else 110, 120)
        n = 2 if d == 23 else 1
        guard += [f"{d}/12/2026,Guard day shift (12h),1,{day},{day}", f",Guard night shift (12h),{n},{night},{n * night}"]
    clean = [x for d in (21, 22, 23, 24, 26) for x in (f"{d}/12/2026,Cleaner,3,85,{340 if d == 24 else 255}", ",Cleaning supervisor,1,110,110")]
    store = [f"{d}/12/2026,Warehouse guard (12h),{2 if d == 26 else 1},{210 if d == 25 else 105},{210 if d in (25, 26) else 105}" for d in range(21, 28)]
    files: dict[str, Any] = {
        "rates": list(RATES), "gate": gate(), "cleaners": cleaners(),
        "gudang": ["Tarikh,Nama Pengawal,Syarikat,Syif,Waktu Masuk,Waktu Keluar,Catatan", *[f"{d}/12/2026,Zul,{FIRMS[2]},Malam,19:00,07:00,{'Cuti umum' if d == 25 else ''}" for d in range(21, 28)]],
        "bill_guard": bill(FIRMS[0], "PT-1226", guard), "bill_clean": bill(FIRMS[1], "BS-0391", clean), "bill_store": bill(FIRMS[2], "KW-88", store),
    }  # fmt: skip
    files |= other
    return [csv_(f"{name}.csv", *lines) for name, lines in files.items() if lines]


def money(got: dict[str, Any]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for f in got["findings"]:
        if D(f["money"]):
            out[f["role"]] = out.get(f["role"], D(0)) + D(f["money"])
    return out


def test_one_week_at_one_factory_as_the_firms_sent_it(tmp_path: Path) -> None:
    got = result(load(tmp_path, papers()))
    assert money(got) == {"Cleaner": D(170), "Guard night shift (12h)": D(120), "Warehouse guard (12h)": D(105), "Guard day shift (12h)": D(15)}, said(got)
    assert got["checked"] == "all" and not got["unplaced"] and not got["unchecked"]
    assert "No file names a building" in said(got)
    (short,) = [f for f in got["findings"] if f["check"] == 23]
    assert "27 Dec, Siva, 6 hours" in short["text"] and not D(short["money"])
    assert "22 Dec, 1 too many" in said(got) and "26 Dec, 1 too many" in said(got), "a clerk needs the day to ask about"


def test_the_holiday_is_no_overcharge_and_without_a_price_for_it_it_is_asked(tmp_path: Path) -> None:
    without = [",".join(line.split(",")[:4]) for line in RATES]
    got = result(load(tmp_path, papers(rates=without)))
    assert sum(money(got).values()) == 410, said(got)
    named = [f for f in got["findings"] if f["check"] == 22]
    assert not named or all(not D(f["money"]) for f in named)


@pytest.mark.parametrize("note", ["", "Extra duty"])
def test_twice_the_price_with_no_word_of_a_holiday_hides_nothing(tmp_path: Path, note: str) -> None:
    """31 shifts worked, 31 billed, and one more line at twice the price. It used to be set aside, and nothing was said to be wrong."""
    files = [
        csv_("rates.csv", "Vendor,Site,Service,Unit,Rate (RM)", "Test Guard Co,Store,Guard shift (12h),shift,105"),
        csv_("att.csv", "Date,Guard Name,Site,Service,Time In,Time Out,Remarks", *[f"{d}/12/2026,Ali,Store,Guard shift (12h),19:00,07:00,{note}" for d in range(1, 32)]),
        csv_("bill.csv", "Description,Qty,Rate (RM),Amount (RM),Site", "Guard shift (12h),31,105,3255,Store", "Guard shift (12h),1,210,210,Store"),
    ]
    got = result(load(tmp_path, files))
    assert D(got["totals"]["back"]) == 105 and any(f["check"] == 22 and "Ask what the other RM 105 is for" in f["text"] for f in got["findings"]), said(got)


def test_two_shifts_in_one_line_at_the_double_sum_are_two_shifts(tmp_path: Path) -> None:
    files = [
        csv_("rates.csv", "Site,Service,Unit,Rate (RM)", "Store,Guard,shift,105"),
        csv_("att.csv", "Date,Guard Name,Site,Service,Hours", *[f"{d}/12/2026,Ali,Store,Guard,12" for d in range(1, 32)]),
        csv_("bill.csv", "Period,Site,Service,Qty,Rate (RM),Amount (RM)", "Dec 2026,Store,Guard,29,105,3045", "Dec 2026,Store,Guard,1,210,210"),
    ]
    got = result(load(tmp_path, files))
    assert set(got["totals"].values()) == {"0"} or all(D(v) == 0 for v in got["totals"].values()), said(got)


def test_files_of_two_buildings_are_never_taken_as_one_unless_the_person_says_so(tmp_path: Path) -> None:
    files = [
        csv_("rates.csv", "Site,Service,Unit,Rate (RM)", "Hall,Guard,shift,105", "Store,Guard,shift,90"),
        csv_("att.csv", "Date,Guard Name,Service,Hours", *[f"{d}/12/2026,Ali,Guard,12" for d in range(1, 32)]),
        csv_("bill.csv", "Period,Site,Service,Qty,Rate (RM),Amount (RM)", "Dec 2026,Hall,Guard,31,105,3255"),
    ]
    book = billing.Book(tmp_path)
    for name, data in files:
        book.add_file(name, data)
    state = book.state()
    assert not state["ready"] and [s["missing"] for f in state["files"] for s in f["sheets"] if s["missing"]] == [["site"]]


def test_a_column_that_may_be_the_building_is_asked_about(tmp_path: Path) -> None:
    files = [
        csv_("rates.csv", "Vendor,Service,Unit,Rate (RM)", "Kilat,Guard,shift,105"),
        csv_("att.csv", "Date,Guard Name,Service,Kompleks,Hours", *[f"{d}/12/2026,{w},Guard,{k},12" for d in range(1, 32) for w, k in (("Ali", "Mawar"), ("Abu", "Melati"))]),
        csv_("bill.csv", "Period,Service,Qty,Rate (RM),Amount (RM)", "Dec 2026,Guard,62,105,6510"),
    ]
    book = billing.Book(tmp_path)
    for name, data in files:
        book.add_file(name, data)
    assert not book.state()["ready"]
    body = {"side": "pay", "names": book.state()["asks"], "basis": {k: g["guess"] for g in book.state()["basis"] for k in g["keys"]}, "one_place": True}
    for _ in range(2):
        try:
            book.confirm(body)
        except billing.BillingError:
            body["basis"] = {k: g["guess"] for g in book.state()["basis"] for k in g["keys"]}
    got = result(book)
    assert got["checked"] == "all" and all(D(v) == 0 for v in got["totals"].values()) and "You said that all of it is one place" in said(got)


@pytest.mark.parametrize(
    ("line", "roles", "site", "want"),
    [
        ("Warehouse guard (12h)", ["Warehouse guard (12h)"], "Warehouse", "Warehouse guard (12h)"),
        ("Warehouse guard, December", ["Warehouse guard", "Cleaner"], "Warehouse", "Warehouse guard"),
        ("Taman Pengawal, cleaning", ["Guard", "Cleaner"], "Taman Pengawal", "Cleaner"),
        ("Garden works", ["Guard", "Cleaner"], "Hall", ""),
    ],
)
def test_the_name_of_the_place_inside_the_name_of_the_service(line: str, roles: list[str], site: str, want: str) -> None:
    assert billing_lines.find_role(line, roles, site)[0] == want


def test_a_word_in_the_remarks_counts_only_when_there_is_no_time(tmp_path: Path) -> None:
    """"MC" beside a full shift is about somebody else, and "Absent" beside empty times is about this person."""
    lines = gate()
    lines[1] = lines[1].replace(",07:00,19:00,", ",07:00,19:00,MC cover")
    got = result(load(tmp_path, papers(gate=lines)))
    assert money(got)["Guard day shift (12h)"] == 15 and money(got)["Guard night shift (12h)"] == 120, said(got)


# -- what the same tester found when he checked the first repair ---------------------------------------------

SHIFT = "Date,Guard Name,{at}Service,Time In,Time Out,Remarks"
PRICES = "Vendor,Service,Unit,Rate (RM),Public Holiday Rate (RM)"
BILL = "Date,Description,Qty,Rate (RM),Amount (RM)"


def month(note: dict[int, str] | None = None, *, site: str = "Factory,", away: tuple[int, ...] = (), blank: tuple[int, ...] = (), service: str = "Guard", more: tuple[str, ...] = ()) -> list[str]:
    head = SHIFT.format(at="Site," if site else "")
    return [head, *[f"{d}/12/2026,Amir,{site}{service},{',' if d in blank else '19:00,07:00'},{(note or {}).get(d, '')}" for d in range(1, 32) if d not in away], *more]


def billed(price: dict[int, int] | None = None, words: dict[int, str] | None = None, days: Any = range(1, 32)) -> list[str]:
    return [BILL, *[f"{d}/12/2026,\"Guard{(words or {}).get(d, '')}\",1,{(price or {}).get(d, 100)},{(price or {}).get(d, 100)}" for d in days]]


def run(folder: Path, **files: list[str]) -> dict[str, Any]:
    return result(load(folder, [csv_(f"{n}.csv", *lines) for n, lines in files.items()]))


ONE_PRICE = [PRICES, "Test Guard Co,Guard,shift,100,200"]


def test_a_roster_that_names_no_place_beside_one_that_does_is_asked_about(tmp_path: Path) -> None:
    """The guard too many at the Store covered the one who was missing at the Factory, and nothing was said to be wrong."""
    book = billing.Book(tmp_path)
    for name, lines in {"rates": ONE_PRICE, "factory": month(away=(22,)), "store": month(site="", more=("22/12/2026,Bala,Guard,19:00,07:00,",)), "bill": billed()}.items():
        book.add_file(*csv_(f"{name}.csv", *lines))
    assert not book.state()["ready"], "the store may be another place"


def test_a_price_list_without_a_place_is_for_the_only_place_there_is(tmp_path: Path) -> None:
    got = run(tmp_path, rates=ONE_PRICE, att=month(), bill=billed())
    assert got["checked"] == "all" and money(got) == {} and "taken for Factory" in said(got)


def test_other_work_of_the_same_firm_is_not_the_service_that_has_a_price(tmp_path: Path) -> None:
    rows = month(away=(22,), more=("22/12/2026,Muthu,Factory,Gardener,08:00,17:00,",))
    rows = [rows[0].replace("Guard Name", "Guard Name,Company"), *[x.replace(",Amir,", ",Amir,Test Guard Co,").replace(",Muthu,", ",Muthu,Test Guard Co,") for x in rows[1:]]]
    got = run(tmp_path, rates=ONE_PRICE, att=rows, bill=billed())
    assert money(got) == {"Guard": D(100)} and "Gardener" in said(got), said(got)


@pytest.mark.parametrize(("note", "silent"), [("Amir on holiday, Bala covered", False), ("On leave", False), ("Public holiday", True), ("PH", True), ("Cuti umum", True)])
def test_leave_of_one_person_makes_no_public_holiday(tmp_path: Path, note: str, silent: bool) -> None:
    got = run(tmp_path, rates=ONE_PRICE, att=month({22: note}), bill=billed({22: 200}))
    assert money(got) == {}
    assert ("Ask what the other RM 100 is for" in said(got)) is not silent, said(got)


@pytest.mark.parametrize("price", [150, 200, 300])
@pytest.mark.parametrize("words", [" - PH", " (public holiday)", ", P.H."])
def test_a_dearer_holiday_is_a_question_and_never_an_accusation(tmp_path: Path, words: str, price: int) -> None:
    got = run(tmp_path, rates=["Vendor,Service,Unit,Rate (RM)", "Test Guard Co,Guard,shift,100"], att=month(), bill=billed({25: price}, {25: words}))
    assert money(got) == {} and f"Ask what the other RM {price - 100} is for" in said(got), said(got)


@pytest.mark.parametrize("note", ["Rest day - worked, swapped with Monday", "Off day, came for stock take", "Cuti, tukar dengan Isnin"])
def test_a_remark_that_says_he_came_is_no_absence(tmp_path: Path, note: str) -> None:
    got = run(tmp_path, rates=ONE_PRICE, att=month({22: f'"{note}"'}, blank=(22,)), bill=billed())
    assert money(got) == {} and got["checked"] != "all", "it is not known, so nobody is accused and it is said"


def test_nights_dated_by_the_morning_they_end(tmp_path: Path) -> None:
    lines = [BILL, *[f"{d}/12/2026,Guard,1,100,100" for d in range(2, 32)], "1/1/2027,Guard,1,100,100"]
    got = run(tmp_path, rates=ONE_PRICE, att=month(), bill=lines)
    assert money(got) == {} and not got["outside"], said(got)


def test_a_post_of_a_firm_with_two_services_and_no_shift_is_said_and_not_guessed(tmp_path: Path) -> None:
    rows = month(service="Main gate")
    rows = [rows[0].replace("Guard Name", "Guard Name,Company").replace(",Time In,Time Out", ",Hours"), *[x.replace(",Amir,", ",Amir,Test Guard Co,").replace("19:00,07:00", "12") for x in rows[1:]]]
    got = run(tmp_path, rates=[PRICES, "Test Guard Co,Guard day,shift,100,200", "Test Guard Co,Guard night,shift,120,240"], att=rows, bill=[BILL, *[f"{d}/12/2026,Guard night,1,120,120" for d in range(1, 32)]])
    assert money(got) == {} and got["checked"] != "all" and "worked and not billed" not in said(got), said(got)
