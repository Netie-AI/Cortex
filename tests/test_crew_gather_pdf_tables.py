"""Tables in PDFs and Word files become rows, or stay text and say so. A wrong row is worse than none."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from bench.pdf_tables import score
from CortexOS.crew import gather_clean, gather_pdf, gather_pdf_tables, gather_read
from tests.test_crew_gather import FakeDms, dms, one, setup_id, store  # noqa: F401 - fixtures

HERE = score.HERE
SEEN = [p for name in ("tuned", "round1", "round2") for p in sorted((HERE / name).glob("*.pdf"))]
READER = gather_pdf_tables.Reader(gather_clean.money, gather_clean.day)


def sheets(name: str) -> tuple[list[gather_read.Sheet], gather_read.Read]:
    pdf = HERE / f"{name}.pdf"
    got = gather_read.read(pdf.name, pdf.read_bytes())
    return [s for s in got.sheets if not s.derived], got


# -- scores ---------------------------------------------------------------------


@pytest.mark.parametrize("pdf", SEEN, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_every_cell_of_the_layouts_we_worked_on_is_right(pdf: Path) -> None:
    got = score.score(pdf)
    assert got["right"] == got["read"] == got["true"], {k: got[k] for k in ("right", "read", "true", "problems")}
    assert got["tables"] == got["true_tables"]


def test_the_layouts_we_did_not_work_on_do_not_get_worse(capsys: pytest.CaptureFixture[str]) -> None:
    """The score of the held-out set as first measured, 0.9494 and 0.8741. It is a floor, not a goal to tune for."""
    precision, recall = score.total(score.run("heldout"))
    with capsys.disabled():
        print(f"\nheld-out PDF layouts: precision {precision:.4f}, recall {recall:.4f}")
    assert precision >= 0.949 and recall >= 0.874


def test_the_score_sees_a_wrong_cell_a_lost_row_and_a_wrong_page() -> None:
    real: list[score.Row] = [(1, {"a": "1", "b": "2"}), (2, {"a": "3", "b": "4"})]
    assert score.pair(real, real) == 4
    assert score.pair([(1, {"a": "1", "b": "9"}), real[1]], real) == 3
    assert score.pair(real[1:], real) == 2
    assert score.pair([(2, {"a": "1", "b": "2"})], real) == 0


# -- pages, totals, what is said ---------------------------------------------------


def test_a_table_over_three_pages_is_one_table_with_the_page_of_each_row() -> None:
    (main, ageing), got = sheets("tuned/statement")
    assert main.rows[0] == ["Date", "Reference", "Description", "Debit", "Credit", "Balance", "pdf_page"]
    assert len(main.rows) == 96 and sorted({r[-1] for r in main.rows[1:]}) == [1, 2, 3]
    assert not any("Reference" in r for r in main.rows[1:]), "the repeated heading is not a row"
    assert len(ageing.rows) == 2 and not got.problems
    assert any("Debit: the rows add up to the printed Total" in g for g in main.good)
    assert any("running balance follows from every row (94 checked)" in g for g in main.good)


def test_a_total_that_does_not_match_is_a_problem_and_no_total_is_said_too() -> None:
    t = gather_pdf_tables.Found(["Item", "Amount"], [100], [["A", "10.00"], ["B", "5.00"]], [1, 1], [(2, 1, ["Total", "15.00"])])
    assert READER.check(t) == (["Amount: the rows add up to the printed Total 15.00 on page 1"], [])
    t.rows[1][1] = "6.00"
    good, bad = READER.check(t)
    assert not good and "says Amount is 15.00, but the rows read add up to 16.00" in bad[0]
    t.foot = []
    assert "no printed total" in READER.check(t)[0][0]


def test_tax_under_the_table_is_used_to_reach_the_grand_total() -> None:
    (sheet,), _ = sheets("tuned/invoice_boxed")
    assert any("Grand Total (RM)" in g and "with the tax" in g for g in sheet.good) and not sheet.bad


def test_a_balance_that_does_not_follow_is_said() -> None:
    rows = [["1.00", "", "9.00"], ["", "5.00", "14.00"], ["2.00", "", "11.00"]]
    t = gather_pdf_tables.Found(["Debit", "Credit", "Balance"], [1, 2], rows, [1, 1, 4])
    assert "does not follow from 1 of 2 rows (first on page 4)" in READER.check(t)[1][0]


def test_unclear_columns_stay_text_and_are_named_and_a_letter_is_left_alone() -> None:
    found, got = sheets("tuned/unclear")
    assert not found and "Page 1: there may be a table whose columns are not clear" in got.problems[0]
    assert "please" in got.text
    found, got = sheets("tuned/letter")
    assert not found and not got.problems


def test_rows_reach_the_store_and_the_business_data(store: Any, setup_id: str, dms: FakeDms) -> None:  # noqa: F811
    got = one(store, setup_id, "statement.pdf", (HERE / "tuned/statement.pdf").read_bytes())
    table = got["tables"][0]
    assert table["columns"][-1] == "pdf_page" and table["types"][0] == "date" and table["types"][3] == "number"
    assert table["rows"] == 95 and table["rows_in"] == table["rows_kept"] + table["rows_skipped"]
    assert table["skip_counts"] == {"total row": 1} and "page 3: Total" in table["skipped"][0]["text"]
    assert any("add up to the printed Total" in r for r in table["rules"])
    store.load(setup_id)
    sent = dms.batches[-1][1]["statement.csv"].splitlines()
    assert sent[0] == "date,reference,description,debit,credit,balance,pdf_page" and len(sent) == 96
    assert sent[1] == "2026-01-06,IV-0000,Invoice,3065.24,,3065.24,1"


def test_a_page_too_heavy_for_tables_still_gives_its_words(monkeypatch: pytest.MonkeyPatch) -> None:
    data = (HERE / "tuned/one_item.pdf").read_bytes()
    with pytest.raises(gather_pdf.PdfProblem, match="too long"):
        gather_pdf.tables(data, time_s=0.001)

    def slow(_data: bytes) -> dict[str, Any]:
        raise gather_pdf.PdfProblem("too long")

    monkeypatch.setattr(gather_pdf, "tables", slow)
    got = gather_read.read("one_item.pdf", data)
    assert "ZT-9001" in got.text and "could not be read as rows" in got.problems[-1]


@pytest.mark.parametrize("damage", [b"%PDF-1.4 junk", b"%PDF-1.7\n" + b"[" * 200_000])
def test_a_damaged_pdf_ends_in_the_child(damage: bytes) -> None:
    try:
        assert gather_pdf.tables(damage)["tables"] == []
    except gather_pdf.PdfProblem as exc:
        assert "damaged" in str(exc)


def test_when_the_time_is_up_the_pages_read_are_said() -> None:
    pages = gather_pdf_tables.pages_of((HERE / "tuned/statement.pdf").read_bytes(), 300)
    got = gather_pdf_tables.tables(READER, pages, lambda: False)
    assert got["stopped"] and got["pages"] == 1 and set(got["tables"][0]["pages"]) == {1}


# -- single cases, drawn by hand -----------------------------------------------------


def page(number: int, lines: list[tuple[float, list[tuple[float, str]]]], bold: int = 1, across: list[Any] | None = None) -> gather_pdf_tables.Page:
    """Words at (left, text) on lines at y. Each letter is 5 wide and 10 high; the first ``bold`` lines are bold."""
    words = []
    for n, (y, cells) in enumerate(lines):
        for x, text in cells:
            for w in text.split():
                words.append(gather_pdf_tables.Word(x, x + 5 * len(w), y, 10, w, "B" if n < bold else "R"))
                x += 5 * len(w) + 3
    return gather_pdf_tables.Page(number, words, across or [], [])


def read(*pages: gather_pdf_tables.Page) -> dict[str, Any]:
    return gather_pdf_tables.tables(READER, pages, lambda: True)


def test_page_totals_do_not_split_the_table_or_blame_the_grand_total() -> None:
    """A page-break total is not the end of the table. The grand total is the sum of every page."""
    head = (50.0, [(40, "Item"), (200, "Amount")])
    first = page(1, [
        head,
        (65.0, [(40, "Hinge"), (200, "10.00")]),
        (80.0, [(40, "Latch"), (200, "20.00")]),
        (95.0, [(40, "Bolt"), (200, "30.00")]),
        (110.0, [(40, "Page total"), (200, "60.00")]),
    ])
    second = page(2, [
        head,
        (65.0, [(40, "Screw"), (200, "40.00")]),
        (80.0, [(40, "Nut"), (200, "50.00")]),
        (95.0, [(40, "Washer"), (200, "10.00")]),
        (110.0, [(40, "Grand total"), (200, "160.00")]),
    ])
    got = read(first, second)
    assert len(got["tables"]) == 1
    (table,) = got["tables"]
    assert table["pages"] == [1, 1, 1, 2, 2, 2]
    assert table["rows"] == [
        ["Hinge", "10.00"], ["Latch", "20.00"], ["Bolt", "30.00"],
        ["Screw", "40.00"], ["Nut", "50.00"], ["Washer", "10.00"],
    ]
    assert not table["bad"]
    assert any("Grand total" in g and "160.00" in g for g in table["good"])
    assert any("Page total" in g and "60.00" in g for g in table["good"])


def test_a_table_goes_on_over_the_page_without_a_heading() -> None:
    head = (50.0, [(40, "Code"), (120, "Item"), (300, "Amount")])
    first = page(1, [head, *((65.0 + 15 * k, [(40, f"A{k}"), (120, "Hinge"), (300, f"{k}.50")]) for k in range(4))])
    second = page(2, [(40.0 + 15 * k, [(40, f"B{k}"), (120, "Latch"), (300, f"{k}.75")]) for k in range(3)], bold=0)
    (table,) = read(first, second)["tables"]
    assert table["pages"] == [1] * 4 + [2] * 3 and table["rows"][-1] == ["B2", "Latch", "2.75"]


def test_two_different_tables_side_by_side_without_lines_are_not_mixed() -> None:
    lines = [(50.0, [(40, "Name"), (120, "Amount"), (220, "Branch"), (320, "Amount")])]
    lines += [(65.0 + 15 * k, [(40, "Aina"), (120, f"{k}.50"), (220, "Ipoh"), (320, f"{k}.75")]) for k in range(5)]
    got = read(page(1, lines))
    assert got["tables"] == [] and got["unclear"] == [1]


def middle(last: str) -> dict[str, Any]:
    lines = [(50.0, [(40, "Item"), (200, "Amount")]), (65.0, [(40, "Long name that goes on")]), (77.0, [(40, "and then goes on more"), (200, "1.50")]),
             (89.0, [(40, last)]), (101.0, [(40, "Hinge"), (200, "2.50")]), (113.0, [(40, "Latch"), (200, "3.50")])]
    return read(page(1, lines))


def test_wrapped_cells_with_the_values_in_the_middle() -> None:
    """No room between rows. "Hinge" would have fitted after "to the end", so it starts a row of its own."""
    (table,) = middle("to the end")["tables"]
    assert table["rows"] == [["Long name that goes on and then goes on more to the end", "1.50"], ["Hinge", "2.50"], ["Latch", "3.50"]]


def test_a_line_that_could_belong_to_either_row_is_not_guessed() -> None:
    got = middle("until the third line")
    assert got["tables"] == [] and got["unclear"] == [1]


def test_a_heading_over_a_group_is_left_out_and_said() -> None:
    lines = [(50.0, [(40, "Item"), (120, "Size"), (200, "Amount")]), (65.0, [(40, "Hinge"), (120, "Small"), (200, "1.50")]), (80.0, [(40, "DOORS")]),
             (95.0, [(40, "Latch"), (120, "Large"), (200, "2.50")])]
    p = page(1, lines)
    for w in p.words:
        w.font = "B" if w.text == "DOORS" else w.font
    (table,) = read(p)["tables"]
    assert [r[0] for r in table["rows"]] == ["Hinge", "Latch"] and table["loose"] == [[1, "DOORS"]]


# -- Word files ------------------------------------------------------------------------

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def p(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def tc(text: str, how: str = "", inner: str = "") -> str:
    return f"<w:tc><w:tcPr>{how}</w:tcPr>{inner}{p(text)}</w:tc>"


def word(body: str, **parts: str) -> gather_read.Read:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        for name, text in parts.items():
            z.writestr(f"word/{name}.xml", text)
    return gather_read.read("order.docx", out.getvalue())


def test_merged_cells_in_word_do_not_move_the_columns() -> None:
    rows = [
        tc("Region") + tc("Shop") + tc("Sales"),
        tc("North", '<w:vMerge w:val="restart"/>') + tc("Ipoh") + tc("10"),
        tc("", "<w:vMerge/>") + tc("Taiping") + tc("20"),
        tc("Closed for the year", '<w:gridSpan w:val="2"/>') + tc("0"),
        '<w:trPr><w:gridBefore w:val="1"/></w:trPr>' + tc("Melaka") + tc("30"),
    ]
    got = word(f"<w:tbl>{''.join(f'<w:tr>{r}</w:tr>' for r in rows)}</w:tbl>")
    assert got.sheets[0].rows == [["Region", "Shop", "Sales"], ["North", "Ipoh", "10"], ["North", "Taiping", "20"], ["Closed for the year", "", "0"], ["", "Melaka", "30"]]
    assert "Ipoh\t10" in got.text


def test_deleted_rows_and_words_are_gone_and_form_rows_are_kept() -> None:
    body = (
        "<w:p><w:r><w:t>Pay </w:t></w:r><w:del><w:r><w:delText>RM 5</w:delText><w:t>old</w:t></w:r></w:del><w:ins><w:r><w:t>RM 9</w:t></w:r></w:ins>"
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t>secret</w:t></w:r></w:p>"
        f"<w:tbl><w:tr>{tc('Item')}{tc('Qty')}</w:tr><w:tr><w:trPr><w:del/></w:trPr>{tc('Gone')}{tc('1')}</w:tr>"
        f"<w:sdt><w:sdtContent><w:tr>{tc('Kept')}{tc('2')}</w:tr></w:sdtContent></w:sdt></w:tbl>"
    )
    got = word(body)
    assert got.text.splitlines()[0] == "Pay RM 9" and "secret" not in got.text
    assert got.sheets[0].rows == [["Item", "Qty"], ["Kept", "2"]]


def test_a_table_in_a_cell_and_a_text_box_are_read_once() -> None:
    inner = f"<w:tbl><w:tr>{tc('Size')}{tc('Price')}</w:tr><w:tr>{tc('Small')}{tc('4.00')}</w:tr></w:tbl>"
    box = f"<w:txbxContent>{p('Boxed words')}</w:txbxContent>"
    body = f"<w:p><w:r><mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent><w:t>Outside</w:t></w:r></w:p>"
    body += f"<w:tbl><w:tr>{tc('Item')}{tc('Detail')}</w:tr><w:tr>{tc('Hinge')}{tc('See inside', inner=inner)}</w:tr></w:tbl>"
    got = word(body)
    assert got.text.count("Boxed words") == 1 and got.text.count("Small") == 1
    assert got.sheets[1].rows == [["Size", "Price"], ["Small", "4.00"]] and [s.name for s in got.sheets] == ["order", "order_2"]


def test_the_strict_way_to_save_and_the_page_heading_are_read() -> None:
    strict = '<w:hdr xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main">' + p("Invoice QX-777 for RM 12.00") + "</w:hdr>"
    got = word(p("Body"), header1=strict)
    assert "QX-777" in got.text and got.sheets[0].rows[1][0] == "QX-777"
    with pytest.raises(gather_read.ReadError, match="XML instructions"):
        word(p("Body"), header1='<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')


def test_the_truth_files_hold_only_invented_names() -> None:
    names = " ".join(json.dumps(json.loads(f.read_text(encoding="utf-8"))) for f in HERE.glob("*/*.json"))
    assert "Bhd" not in names and "@" not in names
