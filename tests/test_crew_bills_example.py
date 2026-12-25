"""The invented example that anybody can try: eight files made wrong on purpose, one of them a photo and one in Chinese."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import bills_lines, bills_make, bills_match, bills_store, file_read, file_scan

needs_scan = pytest.mark.skipif(not file_scan.ready(), reason="RapidOCR is not installed here")

#: What was put into the files by scripts/make_bills_example.py, worked out by hand.
ANSWERS = [
    ("twice", "2260.00", "MYR", "PP-1198"),  # the same three lines as PP-1180, 1,600 + 480 + 180
    ("over_delivered", "560.00", "CNY", "XH-26118"),  # 500 motors billed, 300 + 180 came: 20 at 28.00
    ("price", "200.00", "CNY", "XH-26118"),  # fan blades 7.90, ordered at 7.50: 500 at 0.40
    ("sum", "200.00", "MYR", "KP-3301"),  # 5,400 + 1,650 is 7,050, the invoice says 7,250
    ("not_ordered", "180.00", "MYR", "PP-1180"),  # a printing plate
    ("over_delivered", "152.00", "MYR", "BM-0912"),  # from the photo: 520 sets billed, 500 came: 20 at 7.60
    ("price", "100.00", "MYR", "PP-1180"),  # cartons 3.20, ordered at 3.00: 500 at 0.20
    ("not_billed", "9000.00", "MYR", ""),  # 600 kg of steel at 15.00
    ("differs", "", "", "DG-4388"), ("differs", "", "", "DG-4388"),  # ordered in CNY, billed in USD
]  # fmt: skip


@pytest.fixture(scope="module")
def docs() -> list[dict[str, Any]]:
    if not file_scan.ready():
        pytest.skip("RapidOCR is not installed here")
    out = []
    for path in sorted(bills_store.EXAMPLES.iterdir()):
        if path.name not in bills_store.FOR_ORIGIN:
            out += bills_lines.documents(path.name, path.name, file_read.read(path.name, path.read_bytes()))
    return out


def test_everything_that_was_made_wrong_is_found_and_nothing_else(docs: list[dict[str, Any]]) -> None:
    got = bills_match.run(docs)
    assert [(f["kind"], f["money"], f["currency"], f["invoice"]) for f in got["findings"]] == ANSWERS
    assert bills_make.totals(got["findings"], {}) == [{"currency": "MYR", "money": "2892.00"}, {"currency": "CNY", "money": "760.00"}]


def test_the_messages_name_each_line_and_the_chinese_supplier_is_written_to_in_chinese(docs: list[dict[str, Any]]) -> None:
    got = bills_match.run(docs)
    mails = {m["supplier"]: m for m in bills_make.messages(docs, got["findings"], {})}
    assert {k: (m["language"], m["count"]) for k, m in mails.items()} == {"Perai Packaging (invented)": ("en", 3), "Foshan Xinhe Motor (invented)": ("zh", 2), "Klang Polymer (invented)": ("en", 1), "Butterworth Metal Wire (invented)": ("en", 1)}
    chinese = mails["Foshan Xinhe Motor (invented)"]["text"]
    assert "开票数量 500 个，我方实收 480 个，多开 20 个。（CNY 560.00）" in chinese and "发票单价 7.90，订单单价 7.50" in chinese and "涉及金额合计：CNY 760.00" in chinese
    assert "this repeats invoice PP-1180" in mails["Perai Packaging (invented)"]["text"] and "Together this is RM 2,540.00." in mails["Perai Packaging (invented)"]["text"]
    fine = {f["id"]: {"state": "ignore"} for f in got["findings"] if f["supplier"].startswith("Klang")}
    assert "Klang Polymer (invented)" not in {m["supplier"] for m in bills_make.messages(docs, got["findings"], fine)}, "what is fine is not written about"
    assert not any("\u2014" in m["text"] + m["subject"] for m in mails.values())


def test_the_excel_begins_with_the_answer_and_holds_every_line_with_its_place(docs: list[dict[str, Any]]) -> None:
    from openpyxl import load_workbook

    got = bills_match.run(docs)
    ignored = next(f for f in got["findings"] if f["kind"] == "not_ordered")
    data = bills_make.workbook({"title": "Bills of November", "tolerance": "0", "home": "MYR", "example": True}, docs, got, {ignored["id"]: {"state": "ignore", "reason": "Agreed by phone", "who": "Ani"}}, "2026-12-25")
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["Answer", "Findings", "All lines", "What was read"]
    front = [[c for c in row if c is not None] for row in book["Answer"].iter_rows(values_only=True)]
    assert ["Total", "RM", 2712] in front and ["Total", "CNY", 760] in front, "without the one that is fine"
    assert ["Invented example. No real company, price or invoice."] in front and any("never added together" in str(r) for r in front)
    findings = list(book["Findings"].iter_rows(values_only=True))
    assert len(findings) == 1 + len(ANSWERS) and any(r[16] == "Agreed by phone" and r[17] == "Ani" and r[5] == "no" for r in findings)
    lines = list(book["All lines"].iter_rows(values_only=True))
    assert len(lines) == 1 + sum(len(d["lines"]) for d in docs) and all(r[13] for r in lines[1:])
    assert any(r[13] == "Photo of invoice BM-0912.jpg" and r[16] == "Read from a picture" for r in lines)


def test_a_cell_of_a_file_never_becomes_a_formula() -> None:
    from openpyxl import load_workbook

    from tests.crew_bills_make import BILLS, ORDERS
    from tests.crew_bills_make import docs as read

    made = read({"orders.csv": ORDERS + "PO-1,\"=HYPERLINK(\"\"http://x.example\"\",\"\"a\"\")\",A-1,=1+1,1,pc,1.00,RM\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,=cmd|' /C calc'!A0,A-1,@SUM(1),1,pc,2.00,2.00,RM\n"})
    book = load_workbook(io.BytesIO(bills_make.workbook({"title": "=1+1", "tolerance": "0", "home": "MYR"}, made, bills_match.run(made), {}, "2026-12-25")))
    assert not [c.coordinate for sheet in book for row in sheet.iter_rows() for c in row if c.data_type == "f"]


def test_the_example_says_that_it_is_invented() -> None:
    for path in bills_store.EXAMPLES.iterdir():
        assert path.stat().st_size < 200_000, path.name
        if path.suffix == ".jpg" and not file_scan.ready():
            continue  # the photo needs the picture reader
        text = file_read.read(path.name, path.read_bytes())
        whole = text.text + " ".join(" ".join(r) for t in text.tables for r in [*t.rows, *([s["text"]] for s in t.skipped)])
        assert "invented" in whole.lower() or "虚构" in whole, path.name
    assert (Path(__file__).resolve().parents[1] / "scripts" / "make_bills_example.py").is_file()


@pytest.mark.parametrize(
    ("part", "lost"),
    [("_same_lines", {"twice"}), ("_weigh", {"over_delivered", "price"}), ("_prices", {"price"}), ("_add_up", {"sum"}), ("_not_billed", {"not_billed"}), ("_place", {"not_ordered", "over_delivered", "price"})],
)
def test_each_rule_carries_its_own_findings(docs: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, part: str, lost: set[str]) -> None:
    """The answers above are worth something only if they go wrong when a rule is taken out."""
    monkeypatch.setattr(bills_match.Match, part, lambda *_a, **_k: None)
    left = {f["kind"] for f in bills_match.run(docs)["findings"]}
    assert not lost & left
