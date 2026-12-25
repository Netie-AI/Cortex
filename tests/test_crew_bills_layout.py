"""Match bills on papers that are laid out unlike its own example, worked out by hand first. Every name is made up.

Sungai Rubber: two invoices bill 3,000 and 2,000 grommets and 4,600 came, so 400 too many at 0.20 is 80.00.
Its seals are billed at 1.25 and ordered at 1.10, 2,000 of them, so 300.00. Billed 3,500.00, pay 3,120.00.
Kinta Fasteners: a delivery charge of 80.00 that nobody ordered. Billed 2,080.00, pay 2,000.00.
Muar Label Works: one order billed twice (600.00) and a line that says 540.00 for 4,000 at 0.12 (60.00 too
much). Billed 1,740.00, pay 1,080.00.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import crew_files_make as make
from tests.crew_joined import Joined
from tests.test_crew_bills import add

REGISTER = make.book(
    [
        ["Syarikat Contoh (made up)"],
        ["Purchase register, November 2026"],
        [],
        ["Pembekal", "No Pesanan", "Kod Barang", "Keterangan", "Kuantiti Dipesan", "Unit Ukuran", "Harga Seunit", "Mata Wang"],
        ["Sungai Rubber", "PO-7001", "RB-10", "Grommet", 5000, "pcs", 0.20, "RM"],
        ["Sungai Rubber", "PO-7001", "RB-11", "Seal", 2000, "pcs", 1.10, "RM"],
        ["Kinta Fasteners", "PO-7002", "SC-4", "Screw", 10000, "pcs", 0.05, "RM"],
        ["Kinta Fasteners", "PO-7002", "BR-9", "Bracket", 500, "pcs", 3.00, "RM"],
        ["Muar Label Works", "PO-7003", "LB-1", "Label", 20000, "pcs", 0.03, "RM"],
        ["Muar Label Works", "PO-7004", "LB-2", "Carton label", 4000, "pcs", 0.12, "RM"],
    ]
)
STORE = (
    "Tarikh Terima,No Penghantaran,No Pesanan,Kod Barang,Kuantiti Diterima,Unit\n"
    "05/11/2026,DO-91,PO-7001,RB-10,3000,pcs\n05/11/2026,DO-91,PO-7001,RB-11,2000,pcs\n12/11/2026,DO-95,PO-7001,RB-10,1600,pcs\n"
    "06/11/2026,DO-22,PO-7002,SC-4,10000,pcs\n06/11/2026,DO-22,PO-7002,BR-9,500,pcs\n"
    "07/11/2026,DO-7,PO-7003,LB-1,20000,pcs\n09/11/2026,DO-8,PO-7004,LB-2,4000,pcs\n"
)


def printed(number: str, date: str, rows: list[str], total: str) -> bytes:
    """A small supplier's PDF: its name first, "Bill No", "Your order", and columns in its own words."""
    return make.pdf([["Sungai Rubber", "BILL", f"Bill No: {number}", f"Date: {date}", "Your order: PO-7001", "Code Description Quantity UOM Price Amount", *rows, f"Total RM {total}"]], size=11)


KINTA = make.book(
    [
        ["Kinta Fasteners"],
        ["Tax Invoice"],
        ["Invoice No", "KF/2201"],
        ["Invoice Date", "08/11/2026"],
        ["PO No", "PO-7002"],
        [],
        ["Description", "Part No", "Qty", "Unit Price (RM)", "Amount (RM)"],
        ["Screw", "SC-4", 10000, 0.05, 500.00],
        ["Bracket", "BR-9", 500, 3.00, 1500.00],
        ["Delivery charge", "", 1, 80.00, 80.00],
        ["", "", "", "Total", 2080.00],
    ]
)
MUAR = (
    "No Invois,Tarikh Invois,No Pesanan,Pembekal,Kod,Butiran,Bilangan,Harga,Jumlah,Mata Wang\n"
    "ML-90,10/11/2026,PO-7003,Muar Label Works,LB-1,Label,20000,0.03,600.00,RM\n"
    "ML-97,17/11/2026,PO-7003,Muar Label Works,LB-1,Label,20000,0.03,600.00,RM\n"
    "ML-101,18/11/2026,PO-7004,Muar Label Works,LB-2,Carton label,4000,0.12,540.00,RM\n"
)
PAPERS = (
    ("PO register Nov.xlsx", REGISTER),
    ("goods received store sheet Nov.csv", STORE),
    ("SR-51.pdf", printed("SR-51", "06/11/2026", ["RB-10 Grommet 3,000 pcs 0.20 600.00", "RB-11 Seal 2,000 pcs 1.25 2,500.00"], "3,100.00")),
    ("SR-58.pdf", printed("SR-58", "13/11/2026", ["RB-10 Grommet 2,000 pcs 0.20 400.00"], "400.00")),
    ("Kinta KF2201.xlsx", KINTA),
    ("Muar invois November.csv", MUAR),
)


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    folder: Path = tmp_path_factory.mktemp("layout")
    made = Joined(folder, patch)
    yield made
    made.close()
    patch.undo()


def test_papers_in_another_layout_give_the_answer_worked_out_by_hand(app: Joined) -> None:
    got = app.ben.post("/crew/bills", json={"files": [add(app.ben, n, d) for n, d in PAPERS]})
    assert got.status_code == 201, got.text
    c = got.json()
    orders = {d["number"]: d["po"] for d in c["docs"] if d["name"].endswith(".pdf")}
    assert orders == {"SR-51": "PO-7001", "SR-58": "PO-7001"}, '"Your order: PO-7001" is the order number'
    assert [f["say"] for f in c["findings"] if f["group"]] == [], "all of them are proven, none is only to look at"
    pay = {r["supplier"]: (r["billed"], r["disputed"], r["pay"]) for r in c["to_pay"]}
    assert pay == {"Sungai Rubber": ("3500.00", "380.00", "3120.00"), "Kinta Fasteners": ("2080.00", "80.00", "2000.00"), "Muar Label Works": ("1740.00", "660.00", "1080.00")}
    assert c["totals"] == [{"currency": "MYR", "money": "1120.00"}]
    letter = next(m["text"] for m in c["messages"] if m["supplier"] == "Sungai Rubber")
    assert "SR-51" in letter and "SR-58" in letter, letter
