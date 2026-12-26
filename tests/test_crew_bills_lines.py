"""What each file is and what its columns are, from files as customers send them: Excel, CSV, PDF, a photo; English, Malay, Chinese."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from CortexOS.crew import bills_lines as bl
from CortexOS.crew import file_scan
from tests import crew_files_make as make
from tests.crew_bills_make import check, docs, found, paper

needs_scan = pytest.mark.skipif(not file_scan.ready(), reason="RapidOCR is not installed here")


def one(name: str, data: str | bytes, fixes: Any = None) -> dict[str, Any]:
    got = docs({name: data}, fixes)
    assert len(got) == 1, [d["id"] for d in got]
    return got[0]


@pytest.mark.parametrize(("name", "head", "kind"), [
    ("PO list.csv", "PO No,Supplier,Item code,Qty ordered,Unit price", bl.ORDER), ("export.csv", "No. Pesanan,Pembekal,Kod Barang,Keterangan,Kuantiti,Harga Seunit", bl.ORDER), ("采购订单.csv", "采购单号,供应商,物料编码,数量,单价", bl.ORDER),
    ("GRN Nov.csv", "GRN No,PO No,Item code,Qty received", bl.DELIVERY), ("export.csv", "Tarikh terima,No. DO,Kod barang,Kuantiti diterima", bl.DELIVERY), ("export.csv", "送货单号,订单号,料号,实收数量", bl.DELIVERY),
    ("AP.csv", "Invoice No,Supplier,Item code,Qty,Unit price,Amount", bl.INVOICE), ("export.csv", "No. Invois,Pembekal,Kod Barang,Kuantiti,Harga,Jumlah", bl.INVOICE), ("export.csv", "发票号码,供应商,料号,数量,单价,金额", bl.INVOICE),
    ("BOM TB-1.csv", "Product code,Part no,Material,Qty per unit,Unit", bl.PARTS), ("Price list 2026.csv", "Item code,Description,Unit price", bl.PRICES),
])  # fmt: skip
def test_what_a_table_is(name: str, head: str, kind: str) -> None:
    cells = {"invoice": ["K-1", "K-2"], "po": ["PO-1", "PO-2"]}
    rows = [",".join((cells["po"][n] if "PO" in h or "Pesanan" in h or "单号" in h else f"X-{n + 1}" if any(w in h.lower() for w in ("no", "code", "kod", "编码", "料号", "号码", "supplier", "pembekal", "供应商", "material", "description", "keterangan")) else "12/11/2026" if "Tarikh" in h else "pc" if h == "Unit" else str(n + 3)) for h in head.split(",")) for n in range(2)]
    got = one(name, "\n".join([head, *rows]) + "\n")
    assert got["kind"] == kind and got["why"].endswith("."), (got["kind"], got["why"])


def test_what_is_no_bill_is_not_taken_for_one() -> None:
    for title in ("PROFORMA INVOICE", "QUOTATION", "SEBUT HARGA", "STATEMENT OF ACCOUNT"):
        got = one("a.pdf", paper(title, ["Klang Polymer Sdn Bhd", "No: Q-1"], ["ABS-W resin 900 kg 6.00 5,400.00"], ["Total RM 5,400.00"]))
        assert got["kind"] == bl.UNSURE and title in got["why"], title
    sales = one("orders.csv", "Order No,Customer,Item code,Qty,Unit price\nSO-1,Kedai A,X-1,1,5.00\nSO-2,Kedai B,X-1,1,5.00\n")
    assert sales["kind"] == bl.UNSURE and "sales to your customers" in sales["why"]


@pytest.mark.parametrize("data", ["Dear team, the canteen is closed on Friday.\n", "name,age\nAni,31\nBen,40\n", "a\n"])
def test_a_wrong_file_is_shown_as_not_used_and_breaks_nothing(data: str) -> None:
    got = docs({"note.txt" if "," not in data.split("\n")[0] or "Dear" in data else "people.csv": data})
    assert {d["kind"] for d in got} == {bl.UNSURE}
    assert found(check({"note.txt": data, "orders.csv": "PO No,Item code,Qty,Unit price\nPO-1,A-1,1,1.00\n"})) == []


def test_malay_headings_and_amounts_of_every_kind() -> None:
    text = "No. Pesanan;Pembekal;Kod Barang;Keterangan;Kuantiti;Unit;Harga Seunit (RM);Jumlah (RM)\nPO-1;Syarikat Satu;A-1;Skru;1.200;keping;0,50;600,00\nPO-1;Syarikat Satu;A-2;Paku;1.000;keping;1.234,56;1.234.560,00\n"
    got = one("pesanan.csv", text)
    assert got["kind"] == bl.ORDER and got["currency"] == "MYR"
    assert [(x["item"], x["price"], x["amount"]) for x in got["lines"]] == [("A-1", "0.5", "600"), ("A-2", "1234.56", "1234560")]


def test_an_excel_invoice_with_its_head_above_the_table() -> None:
    rows: list[list[Any]] = [["Perai Packaging Sdn Bhd"], ["Lot 1, Jalan Contoh"], ["TAX INVOICE"], ["Invoice No:", "PP-1", None, "Date:", date(2026, 11, 20)], ["Your PO:", "PO-2603"], [], ["Item", "Description", "Qty", "UOM", "Unit Price", "Amount"], ["CTN-F", "Carton fan", 500, "pcs", 3.2, 1600], [None, "Printing plate", 1, "lot", 180, 180], [], ["Total (RM)", None, None, None, None, 1780]]
    got = one("PP-1.xlsx", make.book(rows, "Inv"))
    assert (got["kind"], got["number"], got["po"], got["supplier"], got["total"], got["currency"], got["date"]) == (bl.INVOICE, "PP-1", "PO-2603", "Perai Packaging Sdn Bhd", "1780", "MYR", "2026-11-20")
    assert [(x.get("item"), x["what"], x["qty"], x["row"]) for x in got["lines"]] == [("CTN-F", "Carton fan", "500", 8), (None, "Printing plate", "1", 9)], "the row is the one of the sheet"


def test_a_number_written_once_for_its_group_goes_down_and_a_missing_one_does_not() -> None:
    head = "PO No,PO date,Supplier,Item code,Qty,Unit price\n"
    got = one("orders.csv", head + "PO-1,1/11/2026,S One,A-1,1,1.00\n,,,A-2,1,1.00\nPO-2,2/11/2026,S Two,B-1,1,1.00\n,,,B-2,1,1.00\n")
    assert [(x["po"], x["supplier"]) for x in got["lines"]] == [("PO-1", "S One"), ("PO-1", "S One"), ("PO-2", "S Two"), ("PO-2", "S Two")] and any("filled in" in p for p in got["problems"])
    gap = one("orders.csv", head + "PO-1,1/11/2026,S One,A-1,1,1.00\n,2/11/2026,S Two,B-1,1,1.00\n")
    assert "po" not in gap["lines"][1], "that number is missing, and nobody fills it in"


def test_a_missing_number_is_left_empty_and_said_and_only_a_group_is_filled() -> None:
    head = "Invoice No,PO No,Supplier,Item code,Qty,Unit price,Amount\n"
    mixed = one("invoices.csv", head + "K-1,PO-1,S One,A-1,1,1.00,1.00\nK-2,,S Two,B-1,1,1.00,1.00\n,,,B-2,1,1.00,1.00\nK-3,PO-3,S One,A-1,1,1.00,1.00\n")
    assert [(x["invoice"], x.get("po", ""), x["supplier"]) for x in mixed["lines"]] == [("K-1", "PO-1", "S One"), ("K-2", "", "S Two"), ("K-2", "", "S Two"), ("K-3", "PO-3", "S One")]
    assert any(p.startswith("Order number is empty on 1 row. It was left empty") for p in mixed["problems"])
    every_row = one("invoices.csv", head + "K-1,PO-1,S One,A-1,1,1.00,1.00\nK-1,PO-1,S One,A-2,1,1.00,1.00\n,,,A-3,1,1.00,1.00\n")
    assert "po" not in every_row["lines"][2], "this list writes its numbers on every row, so an empty one is missing"


def test_match_bills_keeps_equal_rows_and_set_up_goes_on_leaving_them_out() -> None:
    from CortexOS.crew import gather_clean

    grid = [["DO No", "Item code", "Qty received"], ["D1", "A-1", "100"], ["D1", "A-1", "100"], ["D2", "B-1", "5"], ["Total", "", "205"]]
    t = gather_clean.clean(grid, "deliveries")
    assert t.at == [2, 4] and sorted(s["reason"] for s in t.skipped) == ["repeated row", "total row"]
    assert any("1 repeated rows were left out" in p for p in t.problems)
    whole = gather_clean.with_repeats(t)
    assert whole.at == [2, 3, 4] and [r[2] for r in whole.rows] == ["100", "100", "5"] and whole.problems == [], "with both rows the total is right"
    assert t.at == [2, 4], "the table of Set up is as it was"


def test_three_invoices_in_one_pdf_are_three_and_a_long_one_is_one() -> None:
    def page(no: str, item: str) -> list[str]:
        return ["Klang Polymer Sdn Bhd", "TAX INVOICE", f"Invoice No: {no}", "Item code Description Qty Unit Unit price Amount", f"{item} Resin 10 kg 6.00 60.00", "Total RM 60.00"]

    got = docs({"all.pdf": make.pdf([page("K-1", "A-1"), page("K-2", "A-2"), page("K-2", "A-3")], size=11)})
    assert [(d["number"], d["pages"], len(d["lines"])) for d in got] == [("K-1", [1], 1), ("K-2", [2, 3], 2)]


def test_a_wrong_line_of_a_page_is_named_and_not_guessed() -> None:
    got = one("a.pdf", paper("INVOICE", ["Klang Polymer Sdn Bhd", "Invoice No: K-1"], ["A-1 Resin 10 kg 6.00 60.00", "A-2 Resin 10 kg 6.00 80.00"], ["Total RM 140.00"]))
    if got["columns"]:  # its table was read, so both lines are there and the sum of the second is a finding
        assert len(got["lines"]) == 2
    else:
        assert len(got["lines"]) == 1 and any("could not be read as an item" in p for p in got["problems"])


def test_a_person_puts_kind_columns_head_and_cells_right() -> None:
    text = "Ref,Thing,How many,Each\nPO-1,A-1,10,5.00\nPO-1,A-2,20,6.00\n"
    first = one("x.csv", text)
    assert first["kind"] == bl.UNSURE
    fixes = {first["id"]: {"kind": bl.ORDER, "columns": {"po": 0, "item": 1, "qty": 2, "price": 3}, "supplier": "S One", "cells": {"3": {"qty": "25"}}}}
    got = one("x.csv", text, fixes)
    assert got["kind"] == bl.ORDER and got["why"] == "You said so." and got["supplier"] == "S One"
    assert [(x["po"], x["item"], x["qty"], x["price"]) for x in got["lines"]] == [("PO-1", "A-1", "10", "5"), ("PO-1", "A-2", "25", "6")]


@pytest.mark.parametrize(("text", "want"), [("Unit price (RM)", "MYR"), ("单价(元)", "CNY"), ("Total US$", "USD"), ("S$ 5.00", "SGD"), ("RM or USD", ""), ("$ 5.00", ""), ("¥17,950.00", ""), ("FORM", ""), ("人民币 CNY", "CNY")])
def test_a_currency_is_only_said_when_it_is_one(text: str, want: str) -> None:
    assert bl.currency_in(text) == want


def test_a_scan_of_a_delivery_order() -> None:
    if not file_scan.ready():
        pytest.skip("RapidOCR is not installed here")
    lines = ["Klang Polymer Sdn Bhd", "DELIVERY ORDER", "DO No: DO-5567", "PO No: PO-1", "Date: 12/11/2026", "ABS-W   ABS resin white   900 kg", "PVC-B   PVC compound   300 kg"]
    got = one("do.pdf", make.scan([lines]))
    assert (got["kind"], got["number"], got["po"], got["how"]) == (bl.DELIVERY, "DO-5567", "PO-1", "scan")
    assert [(x.get("got"), x.get("unit")) for x in got["lines"]] == [("900", "kg"), ("300", "kg")]


@needs_scan
@pytest.mark.parametrize("turned", [-3.0, 3.0, 6.0])
def test_a_tilted_photo_of_an_invoice(turned: float) -> None:
    import io

    picture = make.drawn(["Butterworth Wire Sdn Bhd", "INVOICE", "Invoice No: BM-0912", "PO No: PO-2604", "GRL-16  Wire guard 16in   520 set   7.60   3,952.00", "Total   RM 3,952.00"], wide=1500, high=900)
    out = io.BytesIO()
    picture.rotate(turned, expand=True, fillcolor=(96, 84, 70)).save(out, "JPEG", quality=85)
    got = one("photo.jpg", out.getvalue())
    assert (got["kind"], got["number"], got["po"], got["total"], got["how"]) == (bl.INVOICE, "BM-0912", "PO-2604", "3952", "scan")
    assert [(x["item"], x["qty"], x["unit"], x["price"], x["amount"]) for x in got["lines"]] == [("GRL-16", "520", "set", "7.6", "3952")]


def test_what_a_scan_was_not_sure_of_stays_marked_to_the_end() -> None:
    from CortexOS.crew import bills_match, file_read

    page = file_read.Page(1, "Butterworth Wire Sdn Bhd\nINVOICE\nInvoice No: BM-1\nPO No: PO-1\nGRL-16 | Wire guard | 520 set | 7.60 | 3,952.00\nTotal | RM 3,952.00", "page 1", "scan", ["520 set", "520"])
    bill = bl.documents("p", "photo.jpg", file_read.FileText("photo.jpg", "picture", [page]))
    assert bill[0]["lines"][0]["unsure"] == ["qty"]
    orders = docs({"orders.csv": "PO No,Item code,Qty,Unit price\nPO-1,GRL-16,500,7.60\n"})
    f = bills_match.run([*bill, *orders])["findings"][0]
    assert f["check"] and f["sides"]["invoice"][0]["check"] == ["Quantity"]
