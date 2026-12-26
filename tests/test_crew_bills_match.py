"""Match bills: what is wrong, and how much money it is. Every case goes through real files and the real reader."""

from __future__ import annotations

import io
import random
import time
from decimal import Decimal
from typing import Any

import pytest

from CortexOS.crew import bills_make, bills_match
from tests.crew_bills_make import BILLS, CAME, ORDERS, check, docs, found, paper, stake

ONE = ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,RM\n"


def test_all_right_says_nothing() -> None:
    got = check({"orders.csv": ONE, "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,900,kg\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\n"})
    assert got["findings"] == [] and got["not_checked"] == [] and got["counts"]["matched"] == 1


def test_a_price_is_compared_to_the_last_sen() -> None:
    got = check({"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,3,pc,0.10,RM\nPO-1,S One,A-2,Nut,1000000,pc,0.0701,RM\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,3,pc,0.10,0.30,RM\nK-1,1/12/2026,PO-1,S One,A-2,Nut,1000000,pc,0.0702,70200.00,RM\n"})
    assert found(got) == [("price", "100.00", "MYR")]  # 0.1 * 3 is 0.30 and not 0.30000000000000004, and a hundredth of a sen counts a million times
    assert "0.0702 on K-1, but 0.0701 was ordered" in got["findings"][0]["say"]


def test_partial_deliveries_and_several_invoices_are_added_up() -> None:
    came = CAME + "DO-1,PO-1,ABS-W,400,kg\nDO-2,PO-1,ABS-W,300,kg\n"
    bills = BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,400,kg,6.00,2400.00,RM\nK-2,8/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,350,kg,6.00,2100.00,RM\n"
    got = check({"orders.csv": ONE, "deliveries.csv": came, "invoices.csv": bills})
    assert found(got) == [("over_delivered", "300.00", "MYR")]
    f = got["findings"][0]
    assert "billed 750 kg, but only 700 kg came" in f["say"] and f["invoice"] == "K-2", "the newer invoice is the one that goes over"
    assert [len(f["sides"][s]) for s in ("invoice", "order", "delivery")] == [2, 1, 2]


def test_one_ringgit_is_counted_once_however_many_ways_it_is_wrong() -> None:
    """100 ordered at 10.00, 80 came, 120 billed at 11.00. 40 too many at 11.00, and 80 at 1.00 too much: 520.00, which is 1,320.00 less 800.00."""
    got = check({"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,10.00,RM\n", "deliveries.csv": CAME + "DO-1,PO-1,A-1,80,pc\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,120,pc,11.00,1320.00,RM\n"})
    assert sorted(found(got)) == [("over_delivered", "440.00", "MYR"), ("price", "80.00", "MYR")] and stake(got) == {"MYR": "520.00"}


def test_more_came_than_was_ordered_and_all_of_it_was_billed() -> None:
    got = check({"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,10.00,RM\n", "deliveries.csv": CAME + "DO-1,PO-1,A-1,110,pc\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,115,pc,10.00,1150.00,RM\n"})
    assert found(got) == [("over_ordered", "100.00", "MYR"), ("over_delivered", "50.00", "MYR")], "15 above the order: 5 of them did not even come"


def test_billed_and_never_ordered() -> None:
    got = check({"orders.csv": ONE, "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,PLT-9,Pallet deposit,2,pc,45.00,90.00,RM\n"})
    assert found(got) == [("not_ordered", "90.00", "MYR")] and "which is not on PO-1" in got["findings"][0]["say"]


def invoice(no: str, po: str = "PO-1", total: str = "RM 5,400.00", rows: list[str] | None = None, more: list[str] | None = None) -> bytes:
    return paper("TAX INVOICE", ["Klang Polymer Sdn Bhd", f"Invoice No: {no}", "Date: 14/11/2026", *([f"PO No: {po}"] if po else [])], rows or ["ABS-W ABS resin 900 kg 6.00 5,400.00"], [*(more or []), f"Total {total}"])


def test_the_same_invoice_number_in_two_files_is_billed_twice() -> None:
    got = check({"orders.csv": ONE, "a.pdf": invoice("K-1"), "b.pdf": invoice("K-1") + b"\n"})
    assert found(got) == [("twice", "5400.00", "MYR")] and "came twice: in a.pdf and in b.pdf" in got["findings"][0]["say"]


def test_the_same_lines_under_another_number_are_billed_twice_unless_both_came() -> None:
    files: dict[str, Any] = {"orders.csv": ONE, "a.pdf": invoice("K-1"), "b.pdf": invoice("K-9")}
    assert found(check(files)) == [("twice", "5400.00", "MYR")]
    twice_as_much = ORDERS + "PO-1,Klang Polymer Sdn Bhd,ABS-W,ABS resin,1800,kg,6.00,RM\n"
    assert found(check({**files, "orders.csv": twice_as_much, "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,900,kg\nDO-2,PO-1,ABS-W,900,kg\n"})) == [], "two deliveries of one order, each with its own invoice"
    assert found(check({**files, "orders.csv": twice_as_much, "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,900,kg\n"})) == [("twice", "5400.00", "MYR")]


def test_two_suppliers_may_use_one_number() -> None:
    orders = ORDERS + "PO-1,First Supplier,A-1,Bolt,1,pc,5.00,RM\nPO-2,Second Supplier,B-1,Nut,1,pc,5.00,RM\n"
    assert found(check({"orders.csv": orders, "invoices.csv": BILLS + "1001,1/12/2026,PO-1,First Supplier,A-1,Bolt,1,pc,5.00,5.00,RM\n1001,1/12/2026,PO-2,Second Supplier,B-1,Nut,1,pc,5.00,5.00,RM\n"})) == []


def test_an_invoice_and_the_list_of_invoices_are_one_invoice_seen_twice() -> None:
    register = BILLS + "K-1,14/11/2026,PO-1,Klang Polymer Sdn Bhd,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\nK-2,15/11/2026,PO-2,Other Firm,B-1,Nut,1,pc,5.00,5.00,RM\n"
    got = check({"orders.csv": ONE + "PO-2,Other Firm,B-1,Nut,1,pc,5.00,RM\n", "invoices.csv": register, "K-1.pdf": invoice("K-1")})
    assert found(got) == [] and any("counted once" in t for t in got["once"])


def test_the_sum_of_an_invoice() -> None:
    assert found(check({"orders.csv": ONE, "a.pdf": invoice("K-1", total="RM 5,600.00")})) == [("sum", "200.00", "MYR")]
    assert found(check({"orders.csv": ONE, "a.pdf": invoice("K-1", total="RM 5,832.00", more=["SST 8% 432.00"])})) == [], "with its tax it is right"
    low = check({"orders.csv": ONE, "a.pdf": invoice("K-1", total="RM 5,000.00")})
    assert found(low) == [("sum", "0.00", "MYR")] and stake(low) == {} and "in your favour" in low["findings"][0]["say"]


def test_a_total_rounded_to_five_sen_is_right() -> None:
    orders = ORDERS + "PO-1,Klang Polymer,A-1,Bolt,1,pc,10.02,RM\n"
    assert found(check({"orders.csv": orders, "a.pdf": invoice("K-1", total="RM 10.00", rows=["A-1 Bolt 1 pc 10.02 10.02"])})) == []
    assert found(check({"orders.csv": orders, "a.pdf": invoice("K-1", total="RM 10.05", rows=["A-1 Bolt 1 pc 10.02 10.02"])})) == [("sum", "0.03", "MYR")]


def test_a_line_whose_amount_is_not_quantity_times_price() -> None:
    got = check({"orders.csv": ONE, "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5900.00,RM\n"})
    assert found(got) == [("sum", "500.00", "MYR")]


def test_a_price_for_a_hundred_and_a_discount_are_no_mistakes() -> None:
    orders = ORDERS + "PO-1,S One,A-1,Screw,5000,pc,0.05,RM\nPO-1,S One,A-2,Washer,100,pc,1.80,RM\n"
    head = BILLS.replace("Amount", "Discount %,Amount")
    got = check({"orders.csv": orders, "invoices.csv": head + "K-1,1/12/2026,PO-1,S One,A-1,Screw,5000,pc,5.00,,250.00,RM\nK-1,1/12/2026,PO-1,S One,A-2,Washer,100,pc,2.00,10,180.00,RM\n"})
    assert found(got) == []


def test_what_came_and_is_not_billed_yet() -> None:
    got = check({"orders.csv": ONE + "PO-2,Steel Firm,SST-04,Sheet,600,kg,15.00,RM\n", "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,900,kg\nDO-2,PO-2,SST-04,600,kg\n", "a.pdf": invoice("K-1")})
    assert found(got) == [("not_billed", "9000.00", "MYR")] and stake(got) == {}, "nothing is lost yet, so it is not in the total"


def test_two_currencies_are_never_compared_and_never_added() -> None:
    orders = ORDERS + "PO-1,Foshan Motor,MOT-16,AC motor,500,pc,28.00,CNY\nPO-1,Foshan Motor,BLD-16,Fan blade,500,pc,7.50,CNY\n" + ONE.partition("\n")[2].replace("PO-1", "PO-2")
    bills = BILLS + "X-1,1/12/2026,PO-1,Foshan Motor,MOT-16,AC motor,500,pc,4.00,2000.00,USD\nX-2,1/12/2026,PO-1,Foshan Motor,BLD-16,Fan blade,500,pc,8.00,4000.00,CNY\nK-1,1/12/2026,PO-2,Klang Polymer,ABS-W,ABS resin,900,kg,6.10,5490.00,RM\n"
    got = check({"orders.csv": orders, "invoices.csv": bills})
    assert stake(got) == {"CNY": "250.00", "MYR": "90.00"}
    differs = next(f for f in got["findings"] if f["kind"] == "differs")
    assert "ordered in CNY and is billed in US$" in differs["say"] and differs["money"] == ""


def test_a_unit_that_differs_is_not_compared_and_two_words_for_one_unit_are() -> None:
    def bill(unit: str) -> list[tuple[str, str, str]]:
        return found(check({"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pcs,10.00,RM\n", "invoices.csv": BILLS + f"K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,{unit},10.00,1000.00,RM\n"}))

    assert bill("个") == [] and bill("keping") == [] and bill("EA") == []
    assert bill("box") == [("differs", "", "")]


def test_no_order_number_on_the_invoice() -> None:
    assert found(check({"orders.csv": ONE, "a.pdf": invoice("K-1", po="")})) == [], "only one order has this item from this supplier"
    two = ONE + "PO-7,Klang Polymer,ABS-W,ABS resin,900,kg,5.80,RM\n"
    got = check({"orders.csv": two, "a.pdf": invoice("K-1", po="")})
    assert found(got) == [("unmatched", "5400.00", "MYR")] and stake(got) == {}, "it could be either, so nobody guesses"
    f = got["findings"][0]
    assert [m["key"] for m in f["may"]] == ["1|abs-w", "7|abs-w"] and "is on PO-1 and PO-7" in f["say"]
    told = check({"orders.csv": two, "a.pdf": invoice("K-1", po="")}, same={f["line"]: "7|abs-w"})
    assert found(told) == [("price", "180.00", "MYR")], "a person said which one, and against that one it is too dear"


def test_the_delivery_order_on_the_invoice_leads_to_the_order() -> None:
    two = ONE + "PO-7,Klang Polymer,ABS-W,ABS resin,900,kg,5.80,RM\n"
    pdf = paper("INVOICE", ["Klang Polymer Sdn Bhd", "Invoice No: K-1", "DO No: DO-55"], ["ABS-W ABS resin 900 kg 6.00 5,400.00"], ["Total RM 5,400.00"])
    got = check({"orders.csv": two, "deliveries.csv": CAME + "DO-55,PO-7,ABS-W,900,kg\n", "a.pdf": pdf})
    assert found(got) == [("price", "180.00", "MYR")] and "names delivery DO-55, which was for PO-7" in " ".join(got["findings"][0]["notes"])


def test_likeness_is_a_suggestion_and_never_a_match() -> None:
    got = check({"orders.csv": ORDERS + "PO-1,S One,MOT-16,AC motor,10,pc,5.00,RM\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,MOT16,AC motor 16 inch,10,pc,9.00,90.00,RM\n"})
    assert found(got) == [("unmatched", "90.00", "MYR")] and got["findings"][0]["may"][0]["key"] == "1|mot-16" and got["counts"]["matched"] == 0


def test_without_a_code_it_is_the_order_and_exactly_the_same_words() -> None:
    orders = ORDERS + "PO-1,S One,CTN-F,\"Carton, fan\",10,pc,5.00,RM\n"
    line = BILLS + "K-1,1/12/2026,PO-1,S One,,{},10,pc,6.00,60.00,RM\n"
    same = check({"orders.csv": orders, "invoices.csv": line.format("CARTON  FAN")})
    assert found(same) == [("price", "10.00", "MYR")] and "same description" in " ".join(same["findings"][0]["notes"])
    assert found(check({"orders.csv": orders, "invoices.csv": line.format("Carton for fan")}))[0][0] == "unmatched"


def test_the_item_is_on_another_order() -> None:
    got = check({"orders.csv": ONE + "PO-2,Klang Polymer,PP-N,PP resin,10,kg,5.00,RM\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,PP-N,PP resin,10,kg,5.00,50.00,RM\n"})
    assert found(got) == [("unmatched", "50.00", "MYR")] and "not on PO-1, but it is on PO-2" in got["findings"][0]["say"]


def test_an_order_that_is_not_in_the_files_is_not_called_never_ordered() -> None:
    got = check({"orders.csv": ONE, "invoices.csv": BILLS + "K-1,1/12/2026,PO-99,Klang Polymer,ZZ-1,Something,10,kg,5.00,50.00,RM\n"})
    assert found(got) == [("unmatched", "50.00", "MYR")] and "Order PO-99 is not in these files" in got["findings"][0]["say"]


CREDIT = ["Klang Polymer Sdn Bhd", "Credit Note No: CN-7", "Invoice No: K-1", "Date: 20/11/2026"]


def test_a_credit_note_is_taken_off_what_it_belongs_to() -> None:
    dear = ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,5.50,RM\n"
    note = paper("CREDIT NOTE", CREDIT, ["ABS-W ABS resin 900 kg 0.50 450.00"], ["Total RM 450.00"])
    got = check({"orders.csv": dear, "a.pdf": invoice("K-1"), "cn.pdf": note})
    assert found(got) == [("price", "0.00", "MYR")] and stake(got) == {} and "CN-7 gives back RM 450.00" in " ".join(got["findings"][0]["notes"])
    half = paper("CREDIT NOTE", CREDIT, ["ABS-W ABS resin 900 kg 0.20 180.00"], ["Total RM 180.00"])
    assert stake(check({"orders.csv": dear, "a.pdf": invoice("K-1"), "cn.pdf": half})) == {"MYR": "270.00"}


def test_a_credit_note_for_nothing_found_is_still_shown() -> None:
    note = paper("CREDIT NOTE", CREDIT, ["ABS-W ABS resin 10 kg 6.00 60.00"], ["Total RM 60.00"])
    got = check({"orders.csv": ONE, "a.pdf": invoice("K-1"), "cn.pdf": note})
    assert found(got) == [("credit", "60.00", "MYR")] and stake(got) == {}


def test_a_negative_line_takes_its_quantity_back() -> None:
    bills = BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,950,kg,6.00,5700.00,RM\nK-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin returned,-50,kg,6.00,(300.00),RM\n"
    assert found(check({"orders.csv": ONE, "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,900,kg\n", "invoices.csv": bills})) == []


def test_a_row_that_stands_twice_is_counted_twice_and_named() -> None:
    """Two pallets on one delivery, or an item twice on one invoice, look like that. It was left out once, and the supplier was accused for it."""
    row = "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,400,kg,6.00,2400.00,RM\n"
    got = check({"orders.csv": ONE, "invoices.csv": BILLS + row + row + "K-2,2/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,1,kg,6.00,6.00,RM\n"})
    assert found(got) == [] and "rows 2 and 3 are exactly the same. Both were counted" in got["repeats"][0], "801 kg billed, 900 kg ordered"
    dear = check({"orders.csv": ONE.replace("6.00", "5.50"), "invoices.csv": BILLS + row + row})
    assert stake(dear) == {"MYR": "400.00"} and "exactly the same" in " ".join(dear["findings"][0]["notes"] + dear["findings"][1]["notes"])
    came = check({"orders.csv": ONE, "deliveries.csv": CAME + "DO-1,PO-1,ABS-W,450,kg\nDO-1,PO-1,ABS-W,450,kg\n", "a.pdf": invoice("K-1")})
    assert found(came) == [] and "rows 2 and 3" in came["repeats"][0]


def test_the_limit_is_seen_and_what_it_hides_is_counted() -> None:
    files = {"orders.csv": ONE, "a.pdf": invoice("K-1", total="RM 5,400.40")}
    assert found(check(files)) == [("sum", "0.40", "MYR")]
    got = check(files, tolerance="0.50")
    assert found(got) == [] and got["small"] == [{"currency": "MYR", "count": 1, "money": "0.40"}]


def test_nothing_to_hold_against() -> None:
    assert "no orders" in check({"a.pdf": invoice("K-1")})["not_checked"][0] and found(check({"a.pdf": invoice("K-1")})) == []
    assert any("no supplier invoice" in t for t in check({"orders.csv": ONE})["not_checked"])


def test_fifty_thousand_lines_of_orders() -> None:
    rows = "".join(f"PO-{n // 10},Supplier {n % 40},IT-{n % 7000}-{n},Part {n},{n % 90 + 1},pc,{n % 50 + 1}.25,RM\n" for n in range(50_000))
    bills = "".join(f"K-{n},1/12/2026,PO-{n // 10},Supplier {n % 40},IT-{n % 7000}-{n},Part {n},{n % 90 + 1},pc,{n % 50 + 2}.25,,RM\n" for n in range(0, 50_000, 500))
    start = time.monotonic()
    got = check({"orders 2026.csv": ORDERS + rows, "invoices.csv": BILLS + bills})
    took = time.monotonic() - start
    assert got["counts"]["order_lines"] == 50_000 and got["counts"]["matched"] == 100
    assert stake(got) == {"MYR": f"{sum(n % 90 + 1 for n in range(0, 50_000, 500))}.00"}
    print(f"50,000 order lines and 100 invoices: {took:.1f} s")
    assert took < 60


@pytest.mark.parametrize("seed", range(40))
def test_random_companies_agree_with_plain_adding(seed: int) -> None:
    """The money for one item is never more than was billed, and it is what is left when only what came, was ordered, and at the ordered price is paid."""
    r = random.Random(seed)
    orders, came, bills, want = ORDERS, CAME, BILLS, Decimal(0)
    for n in range(12):
        ordered, price = r.randint(1, 50), Decimal(r.randint(1, 900)) / 100
        orders += f"PO-{n // 3},Firm {n // 3},P-{n},Part {n},{ordered},pc,{price},RM\n"
        got = 0
        for k in range(r.randint(1, 3)):
            q = r.randint(1, 25)
            got += q
            came += f"DO-{n}-{k},PO-{n // 3},P-{n},{q},pc\n"
        dear, billed, last = price + r.choice([0, 0, Decimal("0.07"), Decimal("1.11")]), 0, 0
        for k in range(r.randint(1, 3)):
            q = r.randint(1, 25)
            billed += q
            bills += f"K-{n}-{k},{k + 1}/12/2026,PO-{n // 3},Firm {n // 3},P-{n},Part {n},{q},pc,{dear},{q * dear},RM\n"
        right = min(billed, got, ordered)
        want += billed * dear - right * price
        last = right
        assert last >= 0
    got_ = check({"orders.csv": orders, "deliveries.csv": came, "invoices.csv": bills})
    assert {f["kind"] for f in got_["findings"]} <= {"twice", "over_delivered", "over_ordered", "price", "not_billed"}
    assert Decimal(stake(got_).get("MYR", "0")) == want.quantize(Decimal("0.01"))


def test_every_kind_has_words_and_something_to_do() -> None:
    assert set(bills_match.KINDS) == set(bills_match.DO_THIS)


def test_the_excel_of_a_whole_order_export_lists_the_orders_that_were_billed_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from openpyxl import load_workbook

    order = ORDERS + "".join(f"PO-{n},Klang Polymer,ABS-W,ABS resin,{n},kg,6.00,RM\n" for n in range(1, 41))
    read = docs({"orders.csv": order, "bills.csv": BILLS + "K-1,1/12/2026,PO-7,Klang Polymer,ABS-W,ABS resin,9,kg,6.00,54.00,RM\n"})
    got = bills_match.run(read)
    for most, listed in ((5000, 41), (10, 2)):
        monkeypatch.setattr(bills_make, "MOST_LINES", most)
        book = load_workbook(io.BytesIO(bills_make.workbook({"title": "x", "tolerance": "0", "home": "MYR"}, read, got, {}, "2026-12-25")))
        assert book["All lines"].max_row == 1 + listed
        assert any("39 lines of it belong to orders that no invoice names" in str(r) for r in book["What was read"].iter_rows(values_only=True)) == (most == 10)
