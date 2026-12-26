"""A property manager with her own papers, in a layout the app was not made for. Every test reads what the page is given.

Two things matter most: nobody is accused wrongly, and "nothing is wrong" is never said about something that was not compared.
"""

from __future__ import annotations

import io
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from CortexOS.crew import billing
from tests import crew_billing_manager as papers
from tests.test_crew_billing import csv_

D = Decimal


def load(
    folder: Path,
    files: list[tuple[str, bytes]],
    side: str = "pay",
    basis: dict[str, str] | None = None,
) -> billing.Book:
    """As a person who takes what the page offers: the ticks as they stand and the ways of charging as suggested."""
    book = billing.Book(folder)
    for name, data in files:
        book.add_file(name, data)
    state = book.state()
    book.confirm(
        {
            "names": state["asks"],
            "side": side,
            "basis": {
                k: (basis or {}).get(k) or g["guess"] for g in state["basis"] for k in g["keys"]
            },
        }
    )
    return book


def result(book: billing.Book) -> dict[str, Any]:
    return billing.view(book.state())["result"]


def said(got: dict[str, Any]) -> str:
    """Every word of the result."""
    return " ".join(
        [
            got["headline"],
            *got["not_done"],
            *[f["text"] + " " + " ".join(f["why"]) for f in got["findings"]],
            *[u["what"] + " " + u["why"] for u in got["unchecked"]],
            *[u["text"] + " " + u["why"] for u in got["unplaced"]],
        ]
    )


def accused(got: dict[str, Any]) -> Counter[tuple[int, str, str, Decimal]]:
    def family(role: str) -> str:
        said = role.lower()
        return "guard" if "guard" in said or "pengawal" in said else "clean" if "clean" in said or "pembersih" in said else role

    return Counter(
        (
            f["check"],
            f["site"].removeprefix("Pangsapuri ").removeprefix("Residensi "),
            family(f["role"]),
            D(f["money"]),
        )
        for f in got["findings"]
        if D(f["money"])
    )


# -- her own papers ----------------------------------------------------------------------


@pytest.mark.parametrize("roster", ["status", "hours", "grid"])
def test_the_six_mistakes_in_her_own_papers_are_found_and_nothing_else(
    tmp_path: Path, roster: str
) -> None:
    hers = papers.her_own(roster=roster)
    assert sum(k[3] for k in hers.key) == D("3485.00")
    got = result(load(tmp_path, hers.files()))
    assert accused(got) == Counter(hers.key)
    assert got["totals"] == {"bill": "0", "back": "3485.00", "hold": "0"}
    assert got["headline"] == "Do not pay RM 3,485 of the November 2026 bills yet"
    assert got["unplaced"] == [] and got["unchecked"] == [] and got["checked"] == "all"
    assert not [
        x
        for x in ("invoice them", "To invoice", "you can bill", "has not been billed")
        if x in said(got)
    ]
    absent = next(f for f in got["findings"] if f["check"] == 13 and "Guard" in f["role"])
    assert absent["money"] == "345.00" and "RM 345" in absent["text"], (
        "the contract's own deduction, not a figure worked out from the price"
    )
    state = load(tmp_path / "again", hers.files()).state()
    assert state["not_read"] == [], "the SST lines are read"
    assert sum(D(x["amount"]) for x in got["sst"]) > 0


def test_the_same_papers_without_a_mistake(tmp_path: Path) -> None:
    got = result(load(tmp_path, papers.her_own(faults=False).files()))
    assert got["findings"] == [] and got["checked"] == "all"
    assert (
        got["headline"]
        == "Nothing is wrong in November 2026: what was worked matches what was billed"
    )


def test_one_building_with_two_names_is_offered_as_one(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    for name, data in papers.her_own().files():
        book.add_file(name, data)
    asks = [a for a in book.state()["asks"] if a["kind"] == "site"]
    assert sorted(sorted(a["names"]) for a in asks) == [
        ["Cempaka Indah", "Pangsapuri Cempaka Indah"],
        ["Pangsapuri Teratai Emas", "Teratai Emas"],
    ]
    two = billing.proposals(
        {"rates": [{"site": "Cempaka Indah"}, {"site": "Pangsapuri Cempaka Indah"}]}, {}
    )
    assert [a["join"] for a in two] == [False], "one list that has both means two buildings"
    assert (
        billing.proposals(
            {"rates": [{"site": "Menara Cempaka"}], "attendance": [{"site": "Pangsapuri Cempaka"}]},
            {},
        )
        == []
    )


def test_two_names_the_person_does_not_join_never_become_an_accusation(tmp_path: Path) -> None:
    book = billing.Book(tmp_path)
    for name, data in papers.her_own().files():
        book.add_file(name, data)
    state = book.state()
    book.confirm(
        {
            "names": [{**a, "join": False} for a in state["asks"]],
            "side": "pay",
            "basis": {k: g["guess"] for g in state["basis"] for k in g["keys"]},
        }
    )
    got = result(book)
    assert set(accused(got)) <= {
        (3, "Cempaka Indah", "guard", D("540.00")),
        (21, "Teratai Emas", "clean", D("270.00")),
        (7, "Cempaka Indah", "guard", D("230.00")),
    }, "a price and a sum need no roster"
    assert got["unchecked"] and "Pangsapuri Cempaka Indah" in said(got)


# -- 1: no price list ----------------------------------------------------------------------


def test_without_a_price_list_it_never_says_that_no_money_is_missing(tmp_path: Path) -> None:
    clean = result(load(tmp_path / "clean", papers.her_own(contract=False, faults=False).files()))
    assert clean["findings"] == [] and clean["checked"] == "part"
    assert (
        "No money is missing" not in clean["headline"]
        and "Nothing is wrong" not in clean["headline"]
    )
    assert (
        "prices" in clean["headline"]
        and "could not be checked" in clean["headline"]
        and "no contract price list" in clean["headline"]
    )

    hers = papers.her_own(contract=False)
    got = result(load(tmp_path / "hers", hers.files()))
    found = accused(got)
    assert found[21, "Teratai Emas", "clean", D("270.00")] == 1, "5 x 1,850.00 written as 9,520.00"
    assert found[7, "Cempaka Indah", "guard", D("230.00")] == 1, "the line that stands twice"
    assert found[14, "Cempaka Indah", "clean", D("1800.00")] == 1, (
        "4 cleaners billed and 3 on the roster"
    )
    assert found - Counter(k for k in hers.key if k[0] != 3) == Counter(), "nothing is made up"
    assert any("no contract price list" in n for n in got["not_done"])


def test_when_nothing_could_be_compared_it_says_so(tmp_path: Path) -> None:
    files = [
        csv_(
            "roster.csv",
            "Date,Building,Name,Position,Hours",
            *[f"{d}/11/2026,Cempaka Indah,Ana,Guard,12" for d in range(1, 31)],
        ),
        csv_(
            "bills.csv",
            "Invoice No,Invoice Date,Contractor,Description,Qty,Rate,Amount",
            "A1,30/11/2026,Perisai,Monthly service as agreed,2,3000,6000",
        ),
        csv_(
            "prices.csv",
            "Property,Contractor,Position,Strength,Rate (RM),Charged per",
            "Cempaka Indah,Perisai,Guard,1,115,shift",
            "Melur Heights,Perisai,Guard,1,115,shift",
        ),
    ]
    got = result(load(tmp_path, files))
    assert (
        got["findings"] == [] and got["checked"] == "none" and set(got["totals"].values()) == {"0"}
    )
    assert got["headline"].startswith("November 2026 could not be checked")
    (line,) = got["unplaced"]
    assert (
        line["amount"] == "6000"
        and "Monthly service as agreed" in line["text"]
        and "building" in line["why"]
    )


# -- 2: the building only in the description ---------------------------------------------------


def test_a_line_that_cannot_be_placed_is_shown_and_no_service_is_called_unbilled(
    tmp_path: Path,
) -> None:
    hers = papers.her_own(faults=False)
    row = next(r for r in hers.bill if r[3].startswith("Cleaners"))
    row[3] = "Cleaners, monthly service - Nov 2026"  # which building?
    got = result(load(tmp_path, hers.files()))
    assert accused(got) == Counter() and set(got["totals"].values()) == {"0"}
    assert [u["text"] for u in got["unplaced"]] == ["Cleaners, monthly service - Nov 2026"]
    assert any("Cempaka Indah" in u["what"] and "Cleaner" in u["what"] for u in got["unchecked"])
    assert "no invoice" not in said(got).lower() and "Nothing is wrong" not in got["headline"]
    assert "could not be" in got["headline"]


def test_the_page_never_tells_a_payer_to_invoice() -> None:
    page = (Path(billing.__file__).parent / "ui" / "co-billing.js").read_text(encoding="utf-8")
    assert (
        page.count("To invoice: ") == 1
        and 'side === "pay" ? "Below the contract: " : "To invoice: "' in page
    )


def test_no_sentence_for_a_payer_speaks_of_a_client_or_of_billing_them(tmp_path: Path) -> None:
    for seed in range(12):
        got = result(load(tmp_path / str(seed), papers.drawn(seed).files()))
        text = said(got)
        assert not [
            w
            for w in (
                "The client",
                "the client",
                "your invoice",
                "your own invoice",
                "has not been billed",
                "before you bill",
                "To invoice",
            )
            if w in text
        ], text


# -- 3: day and night ---------------------------------------------------------------------------


def test_a_day_line_and_a_night_line_with_the_same_figures_are_not_one_line_twice(
    tmp_path: Path,
) -> None:
    def month(guards: int, *more: str) -> dict[str, Any]:
        files = [
            csv_(
                "roster.csv",
                "Date,Site,Name,Role,Hours",
                *[f"{d}/11/2026,Hall,W{w},Guard,12" for w in range(guards) for d in range(1, 31)],
            ),
            csv_(
                "bills.csv",
                "Invoice No,Date,Contractor,Site,Role,Description,Qty,Unit,Rate,Amount",
                "A1,30/11/2026,Perisai,Hall,Guard,Guards day shift,60,shift,115,6900",
                "A1,30/11/2026,Perisai,Hall,Guard,Guards night shift,60,shift,115,6900",
                *more,
            ),
            csv_("prices.csv", "Client,Site,Role,Rate per shift", "Perisai,Hall,Guard,115"),
        ]
        return result(load(tmp_path / f"{guards}{len(more)}", files))

    assert month(4)["findings"] == []
    few = month(
        2
    )  # 60 shifts more than on the roster: said as that, never as a line that stands twice
    assert [f["check"] for f in few["findings"]] == [2] and "twice" not in said(few)
    copied = month(4, "A1,30/11/2026,Perisai,Hall,Guard,Guards night shift,60,shift,115,6900")
    assert [(f["check"], f["money"]) for f in copied["findings"]] == [(7, "6900.00")]


# -- 4: two ways of charging in one building ------------------------------------------------------


def test_how_it_is_charged_is_per_building_and_position_and_read_from_the_price_list(
    tmp_path: Path,
) -> None:
    book = billing.Book(tmp_path)
    for name, data in papers.her_own().files():
        book.add_file(name, data)
    ways = {
        line["name"]: (g["guess"], g["sure"]) for g in book.state()["basis"] for line in g["lines"]
    }
    assert ways == {
        f"{b}, {role}": way
        for b in ("Cempaka Indah", "Teratai Emas")
        for role, way in (("Security Guard", ("shift", True)), ("Cleaner", ("head", True)))
    }


def test_one_line_can_be_charged_another_way_without_touching_the_rest(tmp_path: Path) -> None:
    hers = papers.her_own(faults=False)
    for row in hers.price:
        row[6] = None  # the column is empty: guessed for each line, and asked
    book = billing.Book(tmp_path)
    for name, data in hers.files():
        book.add_file(name, data)
    ways = {
        line["name"]: (line["key"], g["guess"], g["sure"])
        for g in book.state()["basis"]
        for line in g["lines"]
    }
    assert {n: w[1] for n, w in ways.items()} == {
        "Cempaka Indah, Security Guard": "shift",
        "Cempaka Indah, Cleaner": "head",
        "Teratai Emas, Security Guard": "shift",
        "Teratai Emas, Cleaner": "head",
    }
    book.confirm({"names": book.state()["asks"], "side": "pay"})
    assert book.state()["run"] is None, "a guess is asked before any figure"
    book.confirm({"basis": {key: guess for key, guess, _ in ways.values()}})
    assert result(book)["findings"] == []
    book.set_basis([ways["Cempaka Indah, Cleaner"][0]], "shift")  # wrong on purpose
    got = result(book)
    assert got["findings"] == [] and [s["sites"] for s in got["stops"]] == [
        ["Cempaka Indah, Cleaner"]
    ], "a question, and no money"
    book.set_basis(got["stops"][0]["keys"], "head")
    assert result(book)["findings"] == [] and result(book)["stops"] == []


# -- 5: other headings ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "word",
    [
        "Property",
        "Building",
        "Premises",
        "Tower",
        "Block",
        "Location",
        "Project",
        "Bangunan",
        "Lokasi",
        "Nama Bangunan",
        "Premis",
        "Projek",
    ],
)
def test_the_building_column_under_any_common_heading(tmp_path: Path, word: str) -> None:
    hers = papers.her_own()
    hers.head[0] = word
    assert accused(result(load(tmp_path, hers.files()))) == Counter(hers.key)


def test_a_column_nobody_knows_is_asked_on_the_page_and_the_file_is_not_refused(
    tmp_path: Path,
) -> None:
    hers = papers.her_own()
    hers.head = ["Estate", "Firm", "Who", "Turn", "How many", "Money", "Each", "Off"]
    book = billing.Book(tmp_path)
    notes = [book.add_file(name, data)["note"] for name, data in hers.files()]
    assert "Say on the page what it is" in notes[0]
    state = book.state()
    sheet = next(s for f in state["files"] for s in f["sheets"] if f["name"] == "price list.xlsx")
    assert sheet["ask"] and not state["ready"]
    with pytest.raises(billing.BillingError, match="price list.xlsx"):
        book.confirm({"side": "pay"})
    fid = next(f["id"] for f in state["files"] if f["name"] == "price list.xlsx")
    mapping = {
        "site": 0,
        "client": 1,
        "role": 2,
        "shift": 3,
        "heads": 4,
        "rate": 5,
        "per": 6,
        "deduct": 7,
    }
    roster = next(f for f in state["files"] if f["name"] == "duty roster.xlsx")
    assert roster["sheets"][0]["missing"] == ["site"], (
        "the roster has the same strange word, and only that column is asked"
    )
    site = {
        "file": roster["id"],
        "sheet": "Roster",
        "kind": "attendance",
        "map": {**roster["sheets"][0]["map"], "site": 1},
    }
    with pytest.raises(billing.BillingError, match="Price or rate in price list.xlsx"):
        book.confirm(
            {"sheets": [{"file": fid, "sheet": "Prices", "kind": "rates", "map": {"site": 0}}]}
        )
    book.confirm(
        {"sheets": [{"file": fid, "sheet": "Prices", "kind": "rates", "map": mapping}, site]}
    )
    state = book.state()
    book.confirm(
        {
            "names": state["asks"],
            "basis": {k: g["guess"] for g in state["basis"] for k in g["keys"]},
        }
    )
    assert accused(result(book)) == Counter(hers.key)


# -- what else can go wrong --------------------------------------------------------------------------


def test_consumables_on_a_cleaning_bill_are_not_a_cleaner(tmp_path: Path) -> None:
    hers = papers.her_own(faults=False)
    hers.bill.append(
        [
            "KB-1",
            "30/11/2026",
            "Kilat Bersih",
            "Cleaning chemicals, Cempaka Indah - Nov 2026",
            1,
            "lot",
            230,
            230,
        ]
    )
    got = result(load(tmp_path, hers.files()))
    assert accused(got) == Counter() and [u["amount"] for u in got["unplaced"]] == ["230"]


def test_a_sum_that_is_a_round_percentage_more_is_a_question_and_no_money(tmp_path: Path) -> None:
    hers = papers.her_own(faults=False)
    row = next(r for r in hers.bill if r[3].startswith("Cleaners") and "Teratai" in r[3])
    row[-1] = float(D(str(row[-1])) * D("1.1"))  # 10 % on top may be a charge both sides know
    got = result(load(tmp_path, hers.files()))
    assert set(got["totals"].values()) == {"0"} and [
        (f["check"], f["money"], f["status"]) for f in got["findings"]
    ] == [(21, "0", "look")]


def test_a_wrong_sum_with_the_tax_inside_is_the_wrong_part_only(tmp_path: Path) -> None:
    hers = papers.her_own()
    odd_layouts()["tax_inside_every_line"](hers)
    assert accused(result(load(tmp_path, hers.files())))[21, "Teratai Emas", "clean", D("270.00")] == 1


def test_a_price_list_without_a_deduction_is_asked_and_no_figure_is_made_up(tmp_path: Path) -> None:
    hers = papers.her_own()
    for row in hers.price:
        row[7] = None
    book = load(tmp_path, hers.files())
    got = result(book)
    assert not any(f["check"] == 13 and D(f["money"]) for f in got["findings"]) and got["ask_deduct"]
    book.set_deduct("300")
    assert accused(result(book))[13, "Teratai Emas", "clean", D("300.00")] == 1


def test_absent_written_where_the_hours_stand_is_read(tmp_path: Path) -> None:
    hers = papers.her_own(roster="hours")
    away = next(f"{d}/11/2026" for d in range(1, 31) if not any(r[2] == "Person 001" and r[0] == f"{d}/11/2026" for r in hers.list))
    hers.list.append([away, "Pangsapuri Cempaka Indah", "Person 001", "Guard", "Day", "Absent"])
    book = load(tmp_path, hers.files())
    assert book.state()["not_read"] == [] and accused(result(book)) == Counter(hers.key)


def test_rows_of_the_roster_that_cannot_be_read_accuse_nobody(tmp_path: Path) -> None:
    hers = papers.her_own(faults=False, roster="hours")
    hers.list[4][5] = "twelve"
    got = result(load(tmp_path, hers.files()))
    assert accused(got) == Counter() and "could not be read" in said(got) and got["checked"] == "part"


def test_a_guard_the_firm_took_off_itself_is_not_charged_again(tmp_path: Path) -> None:
    assert (
        result(load(tmp_path, papers.her_own(faults=False, rebate=True).files()))["findings"] == []
    )


def test_a_roster_that_does_not_say_who_is_a_guard_is_said_and_the_prices_are_still_checked(
    tmp_path: Path,
) -> None:
    hers = papers.her_own()
    for row in hers.list:
        row[3] = None
    got = result(load(tmp_path, hers.files()))
    assert set(accused(got)) <= {
        (3, "Cempaka Indah", "guard", D("540.00")),
        (21, "Teratai Emas", "clean", D("270.00")),
        (7, "Cempaka Indah", "guard", D("230.00")),
    }
    assert accused(got)[3, "Cempaka Indah", "guard", D("540.00")] == 1 and got["unchecked"]


def test_the_excel_file_says_what_was_not_placed_and_not_checked(tmp_path: Path) -> None:
    hers = papers.her_own(stray=True)
    book = load(tmp_path, hers.files())
    made = load_workbook(io.BytesIO(billing.excel(book.state())))
    words = " ".join(str(c.value) for row in made["Summary"].iter_rows() for c in row if c.value)
    assert "Could not place" in words and "Additional manpower as requested" in words
    assert made.sheetnames[0] == "Below contract"


def lump(row: list[Any], words: str, amount: Any) -> list[Any]:
    return [*row[:3], words, 1, "month", amount, amount]


def odd_layouts() -> dict[str, Any]:
    """Clean papers, each written in a way that could look like a mistake."""

    def day_and_night_price(p: papers.Papers) -> None:
        for r in p.price:
            if r[3] == "Night":
                r[5] += 10
        for r in p.bill:
            if "night" in r[3]:
                r[6], r[7] = r[6] + 10, r[7] + 10 * r[4]

    def two_prices_and_no_shift_on_the_bill(p: papers.Papers) -> None:
        day_and_night_price(p)
        for r in p.bill:
            r[3] = r[3].replace("day shift, ", "").replace("night shift, ", "")

    def guards_in_one_line(p: papers.Papers) -> None:
        for r in [r for r in p.bill if "night" in r[3]]:
            p.bill.remove(r)
        for r in p.bill:
            if "day shift" in r[3]:
                r[3], r[4], r[7] = r[3].replace("day shift", "all shifts"), r[4] * 2, r[7] * 2

    def one_sum_for_the_cleaners(p: papers.Papers) -> None:
        p.bill = [lump(r, r[3], r[7]) if r[3].startswith("Cleaners") else r for r in p.bill]

    def one_sum_for_the_guards(p: papers.Papers) -> None:
        guards_in_one_line(p)
        p.bill = [lump(r, r[3], r[7]) if r[3].startswith("Security") else r for r in p.bill]

    def half_a_roster(p: papers.Papers) -> None:
        p.list = [r for r in p.list if int(r[0].split("/")[0]) <= 15]

    def a_hole_in_the_roster(p: papers.Papers) -> None:
        p.list = [r for r in p.list if not 8 <= int(r[0].split("/")[0]) <= 14]

    def cleaners_not_on_the_roster(p: papers.Papers) -> None:
        p.list = [r for r in p.list if r[3] != "Cleaner"]

    def a_relief_guard_stood_in(p: papers.Papers) -> None:
        for r in p.list:
            if r[2] == "Person 001" and r[0].startswith(("3/", "4/")):
                r[5] = "Absent"
                p.list.append([r[0], r[1], "Rahim", "Relief Guard", "Day", "Present"])

    def tax_inside_every_line(p: papers.Papers) -> None:
        p.bill = [[*r[:7], round(r[7] * 1.08, 2)] for r in p.bill if "SST" not in r[3]]

    def the_firm_only(p: papers.Papers) -> None:
        for r in p.bill:
            r[3] = "Services rendered, Nov 2026"

    def no_position_in_the_price_list(p: papers.Papers) -> None:
        for r in p.price:
            r[2] = None

    def double_shift(p: papers.Papers) -> None:
        for r in p.list:  # one guard stands a day and a night for another, with the same words
            if r[2] == "Person 003" and r[0].startswith("5/"):
                r[2] = "Person 001"

    def a_second_building_name(p: papers.Papers) -> None:
        for r in p.bill:
            r[3] = r[3].replace("Cempaka Indah", "Cempaka Indah and Teratai Emas")

    def amounts_as_text(p: papers.Papers) -> None:
        for r in p.bill:
            r[7] = f"RM {r[7]:,.2f}"

    return {k: v for k, v in locals().items()}


@pytest.mark.parametrize("name", sorted(odd_layouts()))
@pytest.mark.parametrize("contract", [True, False])
def test_clean_papers_in_an_odd_layout_accuse_nobody(tmp_path: Path, name: str, contract: bool) -> None:
    clean = papers.her_own(faults=False, contract=contract)
    odd_layouts()[name](clean)
    got = result(load(tmp_path, clean.files()))
    print(got["headline"], [(f["check"], f["money"], f["text"]) for f in got["findings"]], got["unplaced"], got["unchecked"], got["stops"])
    assert accused(got) == Counter() and set(got["totals"].values()) == {"0"}
    if contract and name in {"day_and_night_price", "guards_in_one_line", "one_sum_for_the_cleaners", "tax_inside_every_line", "double_shift", "amounts_as_text"}:
        assert got["checked"] == "all" and got["findings"] == [], "these can all be read"
    elif contract:
        assert got["checked"] != "all" and "Nothing is wrong" not in got["headline"]


# -- many managers -----------------------------------------------------------------------------------


@pytest.mark.parametrize("contract", [True, False])
def test_many_managers_with_other_headings_layouts_and_mistakes(
    tmp_path: Path, contract: bool
) -> None:
    planted = found = missed = alarms = 0
    wrong: list[str] = []
    seeds = range(120 if contract else 60)
    for seed in seeds:
        hers = papers.drawn(seed, contract)
        got = result(load(tmp_path / str(seed), hers.files()))
        want = (
            Counter(hers.key) if contract else Counter(k for k in hers.key if k[0] != 3)
        )  # no price list: another price cannot be seen
        have = accused(got)
        planted += sum(want.values())
        found += sum((want & have).values())
        missed += sum((want - have).values())
        alarms += sum((have - want).values())
        assert not got["stops"], seed
        if have != want and len(wrong) < 4:
            wrong.append(
                f"seed {seed} {hers.head[0]} {hers.roster}: missed {dict(want - have)} invented {dict(have - want)}"
            )
        if not have and (hers.stray or not contract):
            assert (
                "Nothing is wrong" not in got["headline"]
                and "No money is missing" not in got["headline"]
            ), seed
        if hers.stray:
            assert any("Additional manpower" in u["text"] for u in got["unplaced"]), seed
    print(
        f"\n{'with' if contract else 'without'} a price list: {len(seeds)} managers, planted {planted}, found {found}, missed {missed}, false accusations {alarms}"
    )
    assert alarms == 0, "\n".join(wrong)
    assert missed == 0, "\n".join(wrong)
