"""The two things the Tester found in Match bills on PR 600: a letter that put two invoices' goods on one of them, and no amount
to pay for each supplier."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from CortexOS.crew import bills_make
from tests.crew_bills_make import BILLS, CAME, ORDERS, check, docs

ORDER = ORDERS + "PO-1,Hock Seng,MNT-1,Engine mount,20000,pcs,0.45,RM\nPO-1,Hock Seng,BRK-2,Bracket,100,pcs,2.00,RM\n"
CAME_HALF = CAME + "DO-1,PO-1,MNT-1,10000,pcs\nDO-1,PO-1,BRK-2,100,pcs\n"
#: two invoices with 10,000 mounts each; the first also bills the brackets, so they are not a copy of each other
FIRST = "HS-0771,2/12/2026,PO-1,Hock Seng,MNT-1,Engine mount,10000,pcs,0.45,4500.00,RM\nHS-0771,2/12/2026,PO-1,Hock Seng,BRK-2,Bracket,100,pcs,2.00,200.00,RM\n"
SECOND = "HS-0790,9/12/2026,PO-1,Hock Seng,MNT-1,Engine mount,10000,pcs,0.45,4500.00,RM\n"
FILES = {"orders.csv": ORDER, "deliveries.csv": CAME_HALF, "invoices.csv": BILLS + FIRST + SECOND}
#: the same goods and money under two numbers, and only one lot came
COPY = {**FILES, "invoices.csv": BILLS + SECOND.replace("HS-0790", "HS-0771") + SECOND, "deliveries.csv": CAME + "DO-1,PO-1,MNT-1,10000,pcs\n"}


def pay(files: dict[str, str], ticks: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    got = check(files)
    return bills_make.to_pay(got["suppliers"], got["findings"], ticks or {})


def test_a_letter_names_every_invoice_behind_its_quantity() -> None:
    got = check(FILES)
    [m] = bills_make.messages(docs(FILES), got["findings"], {})
    assert "Invoices HS-0771 and HS-0790 together, order PO-1, MNT-1 (Engine mount): you billed 20,000 pcs and we received 10,000 pcs." in m["text"]
    assert m["subject"] == "Question about invoice HS-0790 and HS-0771"
    assert "Invoice HS-0790, order" not in m["text"]


def test_one_invoice_is_still_named_alone() -> None:
    files = {**FILES, "invoices.csv": BILLS + "HS-0771,2/12/2026,PO-1,Hock Seng,MNT-1,Engine mount,20000,pcs,0.45,9000.00,RM\n", "deliveries.csv": CAME + "DO-1,PO-1,MNT-1,10000,pcs\n"}
    [m] = bills_make.messages(docs(files), check(files)["findings"], {})
    assert "\n1. Invoice HS-0771, order PO-1," in m["text"] and "together, order" not in m["text"]


def test_what_is_to_pay_is_the_invoices_less_what_is_in_dispute() -> None:
    [row] = pay(FILES)
    assert (row["supplier"], row["currency"], row["billed"], row["disputed"], row["pay"], row["why"]) == ("Hock Seng", "MYR", "9200.00", "4500.00", "4700.00", "")


def test_a_finding_marked_as_fine_is_paid_again() -> None:
    got = check(FILES)
    ticks = {f["id"]: {"state": "ignore"} for f in got["findings"] if f["money"]}
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], ticks)
    assert (row["disputed"], row["pay"]) == ("0.00", "9200.00")


def test_a_credit_note_is_taken_off_once() -> None:
    files = {**FILES, "credit.csv": "Credit note,Date,Invoice,PO No,Supplier,Item code,Description,Qty,Unit,Unit price,Amount,Currency\nCN-9,10/12/2026,HS-0790,PO-1,Hock Seng,MNT-1,Engine mount,10000,pcs,0.45,4500.00,RM\n"}
    [row] = pay(files)
    assert (row["billed"], row["credits"], row["disputed"], row["pay"]) == ("9200.00", "4500.00", "0.00", "4700.00")


def test_the_same_lines_under_two_numbers_are_paid_once_until_a_person_says_both_are_right() -> None:
    got = check(COPY)
    assert [f["kind"] for f in got["findings"]] == ["twice"]
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {})
    assert (row["billed"], row["disputed"], row["pay"]) == ("9000.00", "4500.00", "4500.00")
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {got["findings"][0]["id"]: {"state": "ignore"}})
    assert (row["disputed"], row["pay"]) == ("0.00", "9000.00")


def test_one_number_that_came_twice_gets_no_figure_when_it_is_marked_as_fine() -> None:
    line = "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\n"
    got = check({"orders.csv": ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,RM\n", "invoices a.csv": BILLS + line, "invoices b.csv": BILLS + line})
    assert [f["kind"] for f in got["findings"]] == ["twice"]
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {})
    assert (row["billed"], row["disputed"], row["pay"]) == ("10800.00", "5400.00", "5400.00")
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {got["findings"][0]["id"]: {"state": "ignore"}})
    assert row["pay"] == "" and row["why"] == "An invoice may have come twice. Check it by hand."


def test_an_amount_that_cannot_be_read_gives_no_figure_and_says_why() -> None:
    files = {**FILES, "invoices.csv": FILES["invoices.csv"] + "HS-0800,9/12/2026,PO-1,Hock Seng,MNT-2,Bracket,5,pcs,,,RM\n"}
    [row] = pay(files)
    assert row["pay"] == "" and row["why"] == "An amount on their invoices could not be read."


def test_lines_held_against_nothing_are_said() -> None:
    files = {"invoices.csv": FILES["invoices.csv"]}
    [row] = pay(files)
    assert row["pay"] == "9200.00" and "3 lines were not held against any order or delivery." in row["notes"]


def test_currencies_are_never_added_together() -> None:
    files = {**FILES, "invoices usd.csv": BILLS + "HS-0900,9/12/2026,,Hock Seng,ZZ-9,Spare die,1,pc,100.00,100.00,USD\n"}
    rows = {r["currency"]: Decimal(r["billed"]) for r in pay(files)}
    assert rows == {"MYR": Decimal("9200.00"), "USD": Decimal("100.00")}


def test_it_says_which_invoices_to_hold_and_which_have_nothing_wrong() -> None:
    """The clerk pays invoices, not suppliers."""
    third = "HS-07,10/12/2026,PO-1,Hock Seng,BRK-2,Bracket,10,pcs,2.00,20.00,RM\n"
    files = {**FILES, "orders.csv": ORDER.replace("Bracket,100", "Bracket,110"), "deliveries.csv": CAME_HALF.replace("BRK-2,100", "BRK-2,110"), "invoices.csv": BILLS + FIRST + SECOND + third}
    got = check(files)
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {})
    assert (row["hold"], row["fine"]) == (["HS-0790"], ["HS-0771", "HS-07"]), "HS-07 is no part of HS-0771"
    ticks = {f["id"]: {"state": "ignore"} for f in got["findings"] if f["money"]}
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], ticks)
    assert row["hold"] == [] and "HS-0790" in row["fine"]


def test_an_invoice_with_something_to_look_at_is_not_called_fine() -> None:
    got = check({**FILES, "deliveries.csv": CAME + "DO-1,PO-9,BRK-2,1,pcs\n"})
    looks = [f for f in got["findings"] if f["look"]]
    [row] = bills_make.to_pay(got["suppliers"], got["findings"], {})
    assert looks and not any(n in f["invoice"] for f in looks for n in row["fine"])


FREIGHT = "PO-1,Hock Seng,TR-1,{name},1,trip,180.00,RM\n"
BILLED = "HS-0771,2/12/2026,PO-1,Hock Seng,BRK-2,Bracket,100,pcs,2.00,200.00,RM\nHS-0771,2/12/2026,PO-1,Hock Seng,TR-1,{name},{n},trip,180.00,{sum},RM\n"


def freight(name: str, n: int = 1, came: str = "DO-1,PO-1,BRK-2,100,pcs\n") -> dict[str, Any]:
    return check({"orders.csv": ORDER + FREIGHT.format(name=name), "deliveries.csv": CAME + came, "invoices.csv": BILLS + BILLED.format(name=name, n=n, sum=f"{180 * n}.00")})


def test_a_charge_that_was_ordered_needs_no_delivery_note() -> None:
    for name in ("Transport charge (agreed)", "Delivery to factory", "Lorry transport", "Freight"):
        assert freight(name)["findings"] == [], name


def test_goods_with_such_a_word_and_a_charge_for_nothing_are_still_asked_about() -> None:
    assert freight("Transport belt 3 m")["findings"], "a belt is goods"
    assert freight("Transport charge", came="DO-9,PO-9,XX-1,1,pcs\n")["findings"], "nothing of this order came at all"
    assert any(f["kind"] == "over_ordered" and f["money"] == "180.00" for f in freight("Transport charge", n=2)["findings"]), "two trips billed, one ordered"
