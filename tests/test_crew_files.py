"""The tools of the page Files on real bytes. What is looked at is the file that came out, opened again."""

from __future__ import annotations

import hashlib
import io
import re
import sqlite3
import zipfile
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import file_private, file_read, file_scan, file_tools, gather_read, workspace
from CortexOS.crew.file_tools import ToolError
from tests import crew_files_make as make
from tests import crew_files_private as told
from tests.crew_joined import Joined

FORM = make.pdf(make.FORM)
needs_scan = pytest.mark.skipif(not file_scan.ready(), reason="RapidOCR is not installed here")


def pages(data: bytes) -> list[str]:
    from pypdf import PdfReader

    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]


def sizes(data: bytes) -> list[tuple[int, int]]:
    """As a person sees the pages, turned pages too."""
    return [(round(w), round(h)) for w, h in file_tools.about(data)["sizes"]]


def dark(data: bytes, page: int = 1) -> float:
    """How much of a page is black."""
    from PIL import Image

    got = Image.open(io.BytesIO(file_tools.render(data, [page], 700)[0])).convert("L")
    return sum(got.histogram()[:40]) / (got.width * got.height)


def words(name: str, data: bytes) -> file_read.FileText:
    return file_read.read(name, data)


# -- what points to one person: measured ------------------------------------------------


def score(rows: list[told.Row]) -> dict[str, tuple[int, int, int]]:
    """(right, too many, missed) for the details and for the names."""
    got = {"detail": [0, 0, 0], "name": [0, 0, 0]}
    for text, label, want in rows:
        left = list(want)
        for f in file_private.find(text, label):
            said, kind = f"{f.kind}:{f.text}", "name" if f.kind == "name" else "detail"
            right = said in left
            if right:
                left.remove(said)
            got[kind][0 if right else 1] += 1
        for miss in left:
            got["name" if miss.startswith("name:") else "detail"][2] += 1
    return {k: (v[0], v[1], v[2]) for k, v in got.items()}


def test_details_are_found_and_the_numbers_of_the_business_stay() -> None:
    rows = told.SEEN + told.UNSEEN
    assert len(rows) >= 180 and sum(1 for r in rows if not r[2]) >= 80
    for name, some in (("seen", told.SEEN), ("unseen", told.UNSEEN)):
        for kind, (right, extra, missed) in score(some).items():
            precision, recall = right / (right + extra), right / (right + missed)
            print(f"{name}, {kind}: precision {precision:.3f}, recall {recall:.3f} ({right} right, {extra} too many, {missed} missed)")
            assert precision >= 0.97 and recall >= 0.97, (name, kind, right, extra, missed)


@pytest.mark.parametrize("name", ["SENG HUAT HARDWARE", "LIM TRADING ENTERPRISE", "TAN BROTHERS ENGINEERING", "KEDAI RUNCIT MEI MEI"])
@pytest.mark.parametrize("label", ["", "Customer", "Contact", "Name"])
def test_a_business_in_capitals_is_nobody(name: str, label: str) -> None:
    assert file_private.find(name, label) == []
    assert not [f for f in file_private.find(f"Bill to: {name}, 12 Jalan Besar") if f.kind == "name"]


def test_one_thing_written_in_three_ways_is_covered_in_all_three() -> None:
    cover = file_private.Cover([("phone", "+60 12-345 6789"), ("name", "Tan Wei Ming"), ("name", "Tan")])
    assert cover.text("0123456789, 012-345 6789, 60 12 345 6789; TAN  WEI MING; Tan; Tanjung") == "[phone 1], [phone 1], [phone 1]; [name 1]; [name 2]; Tanjung"
    assert cover.text("INV-0123456789 and RM 12,345,678.90 stay") == "INV-0123456789 and RM 12,345,678.90 stay"


# -- the covered copy ------------------------------------------------------------------------


SECRETS = [b"mei.lim", b"345 6789", b"900101-14-5678", b"Lim Mei Ling", b"2345 6789"]


def ticked(data: bytes, name: str = "form.pdf", also_names: bool = True) -> tuple[file_read.FileText, list[dict[str, Any]]]:
    read = words(name, data)
    found, _ = file_tools.private_in(read, data)
    return read, [f for f in found if f["tick"] or (also_names and f["kind"] == "name")]


def nothing_left(made: bytes) -> None:
    whole = make.everything_in(made)
    assert not [s for s in SECRETS if s in whole]
    assert "".join(pages(made)).strip() == "", "a page of a covered copy holds no words at all"


@needs_scan
def test_a_covered_pdf_holds_nothing_under_the_black() -> None:
    before = hashlib.sha256(FORM).hexdigest()
    read, picks = ticked(FORM)
    assert {(p["kind"], p["text"]) for p in picks} == {("email", "mei.lim@senghuat.example"), ("phone", "012-345 6789"), ("id", "900101-14-5678"), ("bank", "5141 2345 6789"), ("name", "Lim Mei Ling")}
    assert [p["where"] for p in picks if p["kind"] == "phone"] == [["page 1", "page 2"]]
    made = file_tools.covered(read, FORM, {"picks": picks})
    nothing_left(made.data)
    assert made.name == "form covered.pdf" and "read again, and nothing you chose was found" in made.note
    assert sizes(made.data) == sizes(FORM) and dark(made.data) > 3 * dark(FORM)
    seen = " ".join(p["text"] for p in file_scan.pdf(made.data, [1, 2])["pages"])
    assert "Seng Huat Hardware Sdn Bhd" in seen and "1,234.50" in seen and "24/12/2026" in seen, "what is not personal can still be read"
    assert not re.search(r"345\D?6789|senghuat|900101|Mei", seen)
    assert hashlib.sha256(FORM).hexdigest() == before


def test_the_test_above_can_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    """A copy that only lays boxes over the words, as many programs do, is caught by it."""
    laid = file_tools._work("stamp", [FORM], text="XXXXXXXXXXXXXXXX", colour="gray", pages="all", place="middle")[1][0]
    with pytest.raises(AssertionError):
        nothing_left(laid)


@needs_scan
def test_a_copy_in_which_it_can_still_be_read_is_thrown_away(monkeypatch: pytest.MonkeyPatch) -> None:
    """The boxes are painted in the wrong place: the reading afterwards sees it, and nothing is given out."""
    read, picks = ticked(FORM)
    real = file_tools._work
    monkeypatch.setattr(file_tools, "_work", lambda do, files, *a, **o: real(do, files, *a, **({**o, "boxes": [[[0, 0.97, 0.1, 0.99]] for _ in o["boxes"]]} if do == "black" else o)))
    with pytest.raises(ToolError, match="thrown away"):
        file_tools.covered(read, FORM, {"picks": picks})


@needs_scan
def test_a_scan_and_a_photo_are_covered_too() -> None:
    lines = ["Delivery note 4471", "Phone 012-345 6789", "Attn: Ms Lim Mei Ling", "Total RM 1,515.60"]
    for name, data in (("note.pdf", make.scan([lines])), ("note.jpg", make.photo(lines, place=True, turn=6))):
        read, picks = ticked(data, name)
        assert {p["kind"] for p in picks} == {"phone", "name"}
        made = file_tools.covered(read, data, {"picks": picks, "also": "4471"})
        again = file_scan.pdf(made.data, [1]) if name.endswith("pdf") else file_scan.image(made.data)
        seen = again["pages"][0]["text"]
        assert "1,515.60" in seen and not re.search(r"345\D?6789|Mei|4471", seen), seen
        assert b"warehouse gate" not in made.data and b"PhoneMaker" not in made.data


@needs_scan
def test_words_that_only_a_picture_or_a_form_shows_are_found(tmp_path: Path) -> None:
    """A phone number inside a picture on a page that also has words."""
    mixed = file_tools.arrange([FORM, make.photo(["Call 019-876 5432"])], [(0, 2, 0), (1, 1, 0)])
    read = words("mixed.pdf", mixed)
    found, _ = file_tools.private_in(read, mixed)
    assert "019-876 5432" in {f["text"] for f in found}


def test_a_covered_workbook_and_a_covered_text_say_what_was_there() -> None:
    rows = [["CUSTOMERS OCTOBER"], ["Customer", "Phone", "Email", "Order no", "Owing"], ["SENG HUAT HARDWARE", 60123456789, "a@senghuat.example", "0123456780", 120.5], ["LIM TRADING", "012-777 8888", "b@lim.example", "0127778889", 80]]
    data = make.book(rows, "October")
    read = words("customers.xlsx", data)
    found, _ = file_tools.private_in(read, data)
    assert {f["text"] for f in found} == {"60123456789", "012-777 8888", "a@senghuat.example", "b@lim.example"}
    made = file_tools.covered(read, data, {"picks": found})
    from openpyxl import load_workbook

    got = [list(r) for r in load_workbook(io.BytesIO(made.data))["October"].iter_rows(values_only=True)]
    assert got[0][0] == "CUSTOMERS OCTOBER" and got[2] == ["SENG HUAT HARDWARE", "[phone 1]", "[email 1]", "0123456780", 120.5]
    assert got[3][0] == "LIM TRADING" and got[3][3:] == ["0127778889", 80] and got[3][1].startswith("[phone")
    raw = b"".join(zipfile.ZipFile(io.BytesIO(made.data)).read(n) for n in zipfile.ZipFile(io.BytesIO(made.data)).namelist())
    assert b"60123456789" not in raw and b"777 8888" not in raw and b"@" not in raw
    text = file_tools.covered(read, data, {"picks": found, "to": "text"})
    assert text.name.endswith(".md") and b"[phone 2]" in text.data and b"@" not in text.data


def test_the_name_of_the_file_is_covered_as_well() -> None:
    data = b"Attn: Ms Lim Mei Ling\nPhone 012-345 6789\n"
    made = file_tools.covered(words("Lim Mei Ling IC.txt", data), data, {"picks": [{"kind": "name", "text": "Lim Mei Ling"}]})
    assert "Mei" not in made.name and b"Mei" not in made.data and b"012-345 6789" in made.data


def test_nothing_chosen_and_nothing_there_are_said() -> None:
    data = b"Total RM 12.00\n"
    with pytest.raises(ToolError, match="at least one"):
        file_tools.covered(words("a.txt", data), data, {"picks": []})
    with pytest.raises(ToolError, match="None of what you chose"):
        file_tools.covered(words("a.txt", data), data, {"also": "Farid"})


# -- the text copy and the tables -----------------------------------------------------------------


TABLE = [["Stock list"], [None], ["Code", "Item", "Qty", "Price", "Received"], ["007", "Bolt M8", 1200, 0.35, datetime(2026, 3, 5)], ["012", '=HYPERLINK("http://x.example","a")', 40, 12.5, datetime(2026, 10, 18)], ["Total", None, 1240, None, None]]


def test_tables_keep_numbers_codes_and_words_what_they_are() -> None:
    from openpyxl import load_workbook

    csv = b'Code,Item,Qty,Price\n007,Bolt M8,"1,200",0.35\n012,"=HYPERLINK(""http://x.example"",""a"")",40,12.50\n+60,@SUM(1),1,2.00\nTotal,,"1,241",\n'
    read = words("stock.csv", csv)
    made = file_tools.tables_book(read)
    book = load_workbook(io.BytesIO(made))
    assert book.sheetnames == ["From", "stock"]
    cells = {c.coordinate: c for r in book["stock"].iter_rows() for c in r if c.value is not None}
    assert (cells["A2"].value, cells["A2"].data_type) == ("007", "s") and cells["C2"].value == 1200 and cells["D3"].value == 12.5
    assert (cells["B3"].data_type, cells["B3"].value) == ("s", '=HYPERLINK("http://x.example","a")') and cells["B4"].data_type == "s"
    raw = b"".join(zipfile.ZipFile(io.BytesIO(made)).read(n) for n in zipfile.ZipFile(io.BytesIO(made)).namelist())
    assert b"<f>" not in raw
    said = [[c for c in r if c is not None] for r in book["From"].iter_rows(values_only=True)]
    assert ["File", "stock.csv"] in said and any("Left out" in r and "total row" in " ".join(map(str, r)) for r in said) and any("Done to it" in r for r in said)


def test_the_text_copy_marks_the_pages_and_what_was_not_read() -> None:
    text = file_tools.text_copy(words("form.pdf", FORM)).decode()
    assert text.startswith("# form.pdf\n") and text.index("## Page 1") < text.index("Delivery form DF-2026-0117") < text.index("## Page 2") < text.index("Maybank account")
    half = file_read.FileText("half.pdf", "pdf", [file_read.Page(1, "Words", "page 1"), file_read.Page(2, "", "page 2")], [], ["1 of 2 pages are pictures."])
    text = file_tools.text_copy(half).decode()
    assert "- 1 of 2 pages are pictures." in text and "(No words were read on this page.)" in text.split("## Page 2")[1]


@needs_scan
def test_a_scan_becomes_searchable_in_place() -> None:
    lines = ["Delivery order DO-5567", "Stretch film 14 rolls"]
    data = make.scan([lines])
    assert "".join(pages(data)).strip() == ""
    made = file_tools.searchable("scan.pdf", data).data
    assert "DO-5567" in pages(made)[0] and "Stretch film" in pages(made)[0].replace("\n", " ") and sizes(made) == sizes(data)
    assert abs(dark(made) - dark(data)) < 0.001, "nothing of it is seen"
    letters = file_tools._work("letters", [made])[0]["pages"][0]
    at = letters["places"][letters["text"].index("DO-5567")]
    seen = file_scan.pdf(data, [1])["pages"][0]
    first = next(w for w in seen["words"] if "DO-5567" in w["text"])
    assert first["y0"] / seen["height"] - 0.01 < (at[1] + at[3]) / 2 < first["y1"] / seen["height"] + 0.01 and first["x0"] / seen["width"] < at[0] < first["x1"] / seen["width"]
    with pytest.raises(ToolError, match="already"):
        file_tools.searchable("form.pdf", FORM)


def test_the_unseen_words_may_be_chinese() -> None:
    said = "\u53d1\u7968\u53f7\u7801\uff1a20263017 \u94dc\u7aef\u5b50"
    made = file_tools._work("search", [make.scan([["x"]])], words={"1": [[0.1, 0.1, 0.6, 0.13, said]]})[1][0]
    import pypdfium2

    assert said in pages(made)[0] and said in pypdfium2.PdfDocument(made)[0].get_textpage().get_text_bounded()


# -- PDF: join, split, arrange, numbers, stamp, smaller, pictures, password ---------------------------


ABC = make.pdf([[f"Page {n} of the letter", f"secret-{n}"] for n in range(1, 6)])


def test_pages_are_joined_reordered_turned_and_taken_out() -> None:
    sha = hashlib.sha256(ABC).hexdigest()
    photo = make.photo(["Photo of the gate"], turn=6, place=True)
    made = file_tools.arrange([ABC, photo], [(0, 4, 0), (1, 1, 0), (0, 2, 90)])
    assert [("Page 4" in t, "Page 2" in t) for t in pages(made)] == [(True, False), (False, False), (False, True)]
    assert sizes(made) == [(595, 842), (842, 595), (842, 595)]
    whole = make.everything_in(made)
    assert b"secret-4" in whole and not [n for n in (1, 3, 5) if f"secret-{n}".encode() in whole], "a page that was taken out is not in the file"
    assert b"warehouse gate" not in whole and b"PhoneMaker" not in whole, "where a photo was taken does not go into the PDF"
    assert hashlib.sha256(ABC).hexdigest() == sha
    assert len(pages(file_tools.join([ABC, photo, FORM]))) == 8


def test_a_link_does_not_carry_a_page_along() -> None:
    from pypdf import PdfReader, PdfWriter
    from pypdf.annotations import Link

    writer, out = PdfWriter(clone_from=io.BytesIO(ABC)), io.BytesIO()
    writer.add_annotation(0, Link(rect=(50, 50, 200, 80), target_page_index=4))
    writer.write(out)
    made = file_tools.arrange([out.getvalue()], [(0, 1, 0), (0, 2, 0)])
    assert len(PdfReader(io.BytesIO(made)).pages) == 2 and b"secret-5" not in make.everything_in(made)


def test_split_by_ranges_and_every_page() -> None:
    made = file_tools.split("letter.pdf", ABC, {"pages": "1-2, 4, 5-"})
    assert [m.name for m in made] == ["letter, pages 1-2.pdf", "letter, page 4.pdf", "letter, page 5.pdf"]
    assert [len(pages(m.data)) for m in made] == [2, 1, 1] and "Page 4" in pages(made[1].data)[0]
    assert b"secret-3" not in b"".join(make.everything_in(m.data) for m in made)
    many = file_tools.split("long.pdf", make.pdf([[f"P{n}"] for n in range(25)]), {"every": True})
    assert [m.name for m in many] == ["long, 25 parts.zip"]
    pack = zipfile.ZipFile(io.BytesIO(many[0].data))
    assert len(pack.namelist()) == 25 and "P24" in pages(pack.read("long, page 25.pdf"))[0]


@pytest.mark.parametrize(("text", "says"), [("", "Write which pages"), ("2-9", "There is no page 9"), ("3-1", "not clear"), ("a", "not clear"), ("0", "not clear")])
def test_a_range_that_makes_no_sense_is_said(text: str, says: str) -> None:
    with pytest.raises(ToolError, match=says):
        file_tools.split("letter.pdf", ABC, {"pages": text})


def test_numbers_and_stamps_stand_where_a_person_sees_them() -> None:
    for turn in (0, 90, 180, 270):
        data = make.pdf([["One"], ["Two"], ["Three"]], turn=turn)
        made = file_tools.numbers("a.pdf", data, {"of": True, "skip": True, "first": 5}).data
        assert ["5 / 6" in t for t in pages(made)] == [False, True, False] and "6 / 6" in pages(made)[2]
        page = file_tools._work("letters", [made])[0]["pages"][1]
        at = page["places"][page["text"].index("5 / 6")]
        assert at[1] > 0.93 and 0.4 < at[0] < 0.6, (turn, at)
        made = file_tools.stamp("a.pdf", data, {"text": "PAID", "pages": "first"}).data
        assert ["PAID" in t for t in pages(made)] == [True, False, False]
        page = file_tools._work("letters", [made])[0]["pages"][0]
        at = page["places"][page["text"].index("PAID")]
        assert at[1] < 0.1 and at[0] > 0.6, (turn, at)
    assert file_tools.stamp("bill.pdf", ABC, {"text": "PAID"}).name == "bill PAID.pdf"
    with pytest.raises(ToolError):
        file_tools.stamp("bill.pdf", ABC, {"text": " "})


def test_a_pdf_with_large_pictures_gets_smaller_and_keeps_its_words() -> None:
    from PIL import Image

    noise = Image.effect_noise((2600, 2000), 60).convert("RGB")
    out = io.BytesIO()
    noise.save(out, "JPEG", quality=95)
    data = file_tools.join([FORM, out.getvalue()])
    made = file_tools.smaller("big.pdf", data, {"size": "mail"})
    assert len(made.data) < 0.5 * len(data) and "Seng Huat" in pages(made.data)[0] and sizes(made.data) == sizes(data) and "now" in made.note
    with pytest.raises(ToolError, match="as small as it gets"):
        file_tools.smaller("big.pdf", made.data, {"size": "print"})


def test_pages_become_pictures() -> None:
    from PIL import Image

    made = file_tools.pictures("letter.pdf", ABC, {"pages": "2, 4", "to": "png", "dpi": 110})
    assert [m.name for m in made] == ["letter, page 2.png", "letter, page 4.png"]
    assert [Image.open(io.BytesIO(m.data)).format for m in made] == ["PNG", "PNG"] and Image.open(io.BytesIO(made[0].data)).size == (910, 1287)


def test_a_password_opens_a_copy_and_is_kept_nowhere(caplog: pytest.LogCaptureFixture) -> None:
    from pypdf import PdfReader

    data = make.locked(FORM, "gudang-7788")
    for tool in (lambda: file_tools.numbers("a.pdf", data, {}), lambda: file_tools.arrange([data], [(0, 1, 0)]), lambda: file_tools.about(data)):
        with pytest.raises(ToolError, match="locked with a password"):
            tool()
    with pytest.raises(ToolError, match="not the password"):
        file_tools.unlock("a.pdf", data, {"password": "guess"})
    made = file_tools.unlock("a.pdf", data, {"password": "gudang-7788"})
    assert not PdfReader(io.BytesIO(made.data)).is_encrypted and "Seng Huat" in pages(made.data)[0]
    assert b"gudang" not in make.everything_in(made.data) and "gudang" not in caplog.text and "gudang" not in made.note
    with pytest.raises(ToolError, match="not locked"):
        file_tools.unlock("a.pdf", FORM, {"password": "x"})


def test_a_pdf_that_its_maker_shut_for_changes_stays_shut() -> None:
    data = make.locked(FORM, "", "owner-word")
    with pytest.raises(ToolError, match="read but not changed"):
        file_tools.arrange([data], [(0, 1, 0)])
    assert file_tools.about(data)["pages"] == 2
    assert "Seng Huat" in pages(file_tools.unlock("a.pdf", data, {"password": "owner-word"}).data)[0]


# -- pictures ---------------------------------------------------------------------------------------------


def test_the_place_is_taken_out_and_the_picture_stays_point_for_point() -> None:
    from PIL import Image, ImageOps

    data = make.photo(["Gate 4"], place=True, turn=6)
    before, was = Image.open(io.BytesIO(data)), ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    assert before.getexif().get_ifd(0x8825) and b"PhoneMaker" in data and file_tools.about(data)["place"]
    made = file_tools.bare("gate.jpg", data).data
    after = Image.open(io.BytesIO(made))
    assert not after.getexif().get_ifd(0x8825) and b"PhoneMaker" not in made and b"warehouse gate" not in made and not file_tools.about(made)["place"]
    assert ImageOps.exif_transpose(after).tobytes() == was.tobytes()
    png = make.png(text=b"by Farid at the gate")
    made = file_tools.bare("a.png", png).data
    assert b"Farid" in png and b"Farid" not in made and Image.open(io.BytesIO(made)).tobytes() == Image.open(io.BytesIO(png)).tobytes()


def test_a_picture_is_turned_made_smaller_and_changed_in_kind() -> None:
    from PIL import Image

    data = make.photo(["Gate 4"], place=True, turn=6)
    turned = Image.open(io.BytesIO(file_tools.picture("g.jpg", data, {"do": "turn", "turn": 90}).data))
    assert turned.size == (1000, 1240) and not turned.getexif().get_ifd(0x8825)
    small = file_tools.picture("g.jpg", data, {"do": "smaller", "side": 800})
    assert max(Image.open(io.BytesIO(small.data)).size) == 800 and len(small.data) < len(data) and small.name == "g smaller.jpg"
    for to, kind in (("png", "PNG"), ("webp", "WEBP")):
        made = file_tools.picture("g.jpg", data, {"do": "convert", "to": to})
        assert Image.open(io.BytesIO(made.data)).format == kind and made.name == f"g.{to}" and b"PhoneMaker" not in made.data
    see_through = io.BytesIO()
    Image.new("RGBA", (60, 60), (255, 0, 0, 0)).save(see_through, "PNG")
    assert Image.open(io.BytesIO(file_tools.picture("l.png", see_through.getvalue(), {"do": "convert", "to": "jpg"}).data)).getpixel((30, 30)) == (255, 255, 255)


# -- files that are not what they should be -------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["numbers", "stamp", "split", "pictures", "unlock"])
@pytest.mark.parametrize(("data", "says"), [(b"", "empty"), (b"hello", "for PDF files"), (make.png(), "PNG picture and not a PDF"), (b"%PDF-1.7\nnot at all", "damaged"), (FORM[:700], "damaged|too heavy|no pages")])
def test_a_wrong_file_gets_one_plain_sentence(tool: str, data: bytes, says: str) -> None:
    with pytest.raises(ToolError, match=says) as caught:
        getattr(file_tools, tool)("a.pdf", data, {"text": "PAID", "every": True, "password": "x"})
    assert "Traceback" not in str(caught.value) and str(caught.value).endswith(".")


def test_a_picture_that_would_fill_the_memory_is_refused() -> None:
    huge = make.png((4, 4)).replace(b"\0\0\0\x04\0\0\0\x04", b"\0\0\xff\xff\0\0\xff\xff", 1)
    with pytest.raises(ToolError, match="too large|damaged"):
        file_tools.picture("a.png", huge, {"do": "turn"})
    with pytest.raises(ToolError, match="HEIC"):
        file_tools.picture("a.heic", b"\0\0\0\x18ftypheic" + b"\0" * 40, {"do": "turn"})
    with pytest.raises(ToolError, match="too big together"):
        file_tools.arrange([b"%PDF-" + b"0" * (file_tools.MAX_IN + 1)], [(0, 1, 0)])


def test_work_that_does_not_end_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ToolError, match="took too long"):
        file_tools._work("pictures", [ABC], 0.05, pages=[1], to="jpg", dpi=200)


# -- the routes: who made it, out of what, and who may see it ----------------------------------------------------


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("files"), patch)
    yield made
    made.close()
    patch.undo()


def add(who: Any, name: str, data: bytes) -> dict[str, Any]:
    got = who.post("/crew/docs/files", params={"filename": name}, content=data)
    assert got.status_code == 201, got.text
    return dict(got.json())


def use(who: Any, tool: str, *ids: str, **options: Any) -> list[dict[str, Any]]:
    got = who.post(f"/crew/files/{tool}", json={"files": list(ids), **options})
    assert got.status_code == 201, got.text
    return list(got.json()["files"])


def bytes_of(who: Any, file: dict[str, Any]) -> bytes:
    return bytes(who.get(file["url"]).content)


def test_a_result_stands_beside_the_file_it_came_from(app: Joined) -> None:
    form = add(app.ben, "form.pdf", FORM)
    [made] = use(app.ben, "stamp", form["id"], text="PAID")
    assert made["who"] == "Ben Member" and made["from"] == [{"id": form["id"], "name": "form.pdf"}] and "PAID" in pages(bytes_of(app.ann, made))[0]
    assert bytes_of(app.ben, form) == FORM
    listed = {f["id"]: f for f in app.ann.get("/crew/files").json()["files"]}
    assert listed[made["id"]]["kind"] == "pdf" and listed[made["id"]]["name"] == "form PAID.pdf"
    assert {made["id"], form["id"]} <= {f["id"] for f in app.ann.get("/crew/docs/files").json()["files"]}, "one list, not two"
    assert app.ben.delete(f"/crew/files/{made['id']}").status_code == 200
    assert made["id"] not in {f["id"] for f in app.ben.get("/crew/files").json()["files"]} and app.ben.get(f"/crew/files/{made['id']}").status_code == 404
    assert app.ben.post(f"/crew/files/{made['id']}/back").status_code == 200 and app.ben.get(f"/crew/files/{made['id']}").json()["name"] == "form PAID.pdf"


def test_what_was_read_and_a_picture_of_a_page(app: Joined) -> None:
    form = add(app.ben, "form.pdf", FORM)
    one = app.vic.get(f"/crew/files/{form['id']}").json()
    assert (one["kind"], one["count"], one["locked"], one["can_change"]) == ("pdf", 2, False, False)
    read = app.vic.get(f"/crew/files/{form['id']}/read").json()
    assert "Seng Huat Hardware" in read["pages"][0]["text"] and read["pages"][1]["label"] == "page 2"
    picture = app.vic.get(f"/crew/files/{form['id']}/page/2?side=260")
    assert picture.content[:3] == b"\xff\xd8\xff" and picture.headers["content-type"] == "image/jpeg"
    assert app.vic.get(f"/crew/files/{form['id']}/page/3").status_code == 404 and app.vic.get(f"/crew/files/{form['id']}/page/1?side=9999").status_code == 422
    found = {f["text"] for f in app.vic.get(f"/crew/files/{form['id']}/private").json()["found"]}
    assert {"012-345 6789", "mei.lim@senghuat.example"} <= found
    csv = add(app.ben, "stock.csv", b"Code,Qty\n007,12\n012,40\n")
    table = app.ben.get(f"/crew/files/{csv['id']}/read").json()["tables"][0]
    assert table["rows"] == [["007", "12"], ["012", "40"]] and table["columns"] == ["Code", "Qty"]


def test_a_viewer_reads_and_changes_nothing(app: Joined) -> None:
    form = add(app.ben, "form.pdf", FORM)
    before = len(app.vic.get("/crew/files").json()["files"])
    assert app.vic.post("/crew/files/stamp", json={"files": [form["id"]], "text": "PAID"}).status_code == 403
    assert app.vic.delete(f"/crew/files/{form['id']}").status_code == 403
    assert len(app.vic.get("/crew/files").json()["files"]) == before
    stranger = app.client()
    assert stranger.get("/crew/files").status_code == 401 and stranger.get(f"/crew/files/{form['id']}/page/1").status_code == 401


def private_file(app: Joined, who: str) -> str:
    """A file that a helper made in somebody's private thread."""
    from CortexOS.crew import outputs

    ident = next(p["id"] for p in app.owner.get("/crew/signin/people").json()["people"] if p["name"].startswith(who))
    with outputs.private(ident):
        return "made-" + str(outputs.current()._keep("pdf", "Pay review", make.pdf([["Pay review of Farid", "Phone 012-345 6789"]]), "Netie")["id"])


def nobody_else_sees(app: Joined, file: dict[str, Any]) -> None:
    for other in (app.ann, app.owner, app.vic):
        assert file["id"] not in {f["id"] for f in other.get("/crew/files").json()["files"]}
        assert file["name"] not in other.get("/crew/docs/files").text and file["name"] not in other.get("/crew/activity").text
        for path in (f"/crew/files/{file['id']}", f"/crew/files/{file['id']}/read", f"/crew/files/{file['id']}/page/1", f"/crew/files/{file['id']}/private", file["url"]):
            assert other.get(path).status_code == 404, path
        assert file["id"] not in other.get("/crew/docs/find", params={"q": "Pay review Farid"}).text
        assert other.get("/crew/links/about", params={"ref": f"files/{file['id']}"}).json().get("name", "") != file["name"]
    assert app.ann.post("/crew/files/stamp", json={"files": [file["id"]], "text": "PAID"}).status_code == 404
    assert app.ann.delete(f"/crew/files/{file['id']}").status_code in {404, 422}


def test_what_is_made_from_a_private_file_is_private(app: Joined) -> None:
    kept = private_file(app, "Ben")
    mine = {f["id"]: f for f in app.ben.get("/crew/files").json()["files"]}
    assert mine[kept]["private"]
    nobody_else_sees(app, mine[kept])
    company = add(app.ben, "form.pdf", FORM)
    [made] = use(app.ben, "stamp", kept, text="DRAFT")
    [joined] = use(app.ben, "join", company["id"], kept)
    for one in (made, joined):
        assert one["private"] and app.ben.get(one["url"]).status_code == 200
        nobody_else_sees(app, one)
    assert app.ben.delete(f"/crew/files/{made['id']}").status_code == 200 and app.ben.post(f"/crew/files/{made['id']}/back").status_code == 200
    assert made["id"] in app.ben.get("/crew/docs/find", params={"q": "Pay review"}).text, "its owner finds it"


def test_the_privacy_test_can_fail(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the owner forgotten when the result is kept, the test above is red."""
    from CortexOS.crew import docs_routes

    kept = private_file(app, "Ben")
    files = docs_routes._KIT.files
    real = type(files).add
    monkeypatch.setattr(type(files), "add", lambda self, *a, **k: real(self, *a, **{**k, "private_to": ""}))
    [made] = use(app.ben, "stamp", kept, text="LEAK")
    with pytest.raises(AssertionError):
        nobody_else_sees(app, made)
    app.ben.delete(f"/crew/files/{made['id']}")


def test_a_password_reaches_the_tool_and_no_log(app: Joined, caplog: pytest.LogCaptureFixture) -> None:
    shut = add(app.ben, "shut.pdf", make.locked(FORM, "gudang-7788"))
    one = app.ben.get(f"/crew/files/{shut['id']}").json()
    assert one["locked"] and "password" in one["why"]
    wrong = app.ben.post("/crew/files/unlock", json={"files": [shut["id"]], "password": "guess"})
    assert (wrong.status_code, wrong.json()["detail"]) == (422, "That is not the password of this PDF.")
    [made] = use(app.ben, "unlock", shut["id"], password="gudang-7788")
    assert "Seng Huat" in pages(bytes_of(app.ben, made))[0] and "gudang" not in caplog.text and "gudang" not in app.owner.get("/crew/activity").text
    for path in app.folder.rglob("*.db"):
        with sqlite3.connect(path) as db:
            assert "gudang" not in "\n".join(db.iterdump()), path.name


def test_files_inside_a_zip_come_out(app: Joined) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as pack:
        pack.writestr("a/form.pdf", FORM)
        pack.writestr("notes.txt", "Kunci di pejabat")
    packed = add(app.ben, "bundle.zip", out.getvalue())
    made = use(app.ben, "take-out", packed["id"])
    assert {m["name"] for m in made} == {"form.pdf", "notes.txt"} and bytes_of(app.ben, next(m for m in made if m["name"] == "form.pdf")) == FORM


def test_odd_asks_are_answered_plainly(app: Joined) -> None:
    form = add(app.ben, "form.pdf", FORM)
    for tool, body, code in (
        ("nothing", {"files": [form["id"]]}, 404), ("stamp", {}, 422), ("stamp", {"files": ["own-" + "0" * 32], "text": "x"}, 404), ("split", {"files": [form["id"], form["id"]]}, 422),
        ("arrange", {"files": [form["id"]], "plan": [[0, 9, 0]]}, 422), ("arrange", {"files": [form["id"]], "plan": [[5, 1, 0]]}, 422), ("arrange", {"files": [form["id"]], "plan": "x"}, 422), ("numbers", {"files": [form["id"]], "first": "x"}, 422),
    ):  # fmt: skip
        got = app.ben.post(f"/crew/files/{tool}", json=body)
        assert got.status_code == code and isinstance(got.json()["detail"], str), (tool, body, got.text)
    assert app.ben.get("/crew/files/own-../../x").status_code == 404 and app.ben.get("/crew/files/zzz").status_code == 404


@needs_scan
def test_a_scan_that_was_opened_is_found_by_its_words(app: Joined) -> None:
    scan = add(app.ben, "IMG_0001.pdf", make.scan([["Delivery order DO-5567", "Marmalade jars 14 boxes"]]))
    assert scan["note"] == "Found by its name only." and scan["id"] not in app.ben.get("/crew/docs/find", params={"q": "marmalade"}).text
    assert "Marmalade" in app.ben.get(f"/crew/files/{scan['id']}/read").json()["pages"][0]["text"]
    assert scan["id"] in app.ann.get("/crew/docs/find", params={"q": "marmalade"}).text


# -- a file given to a helper ----------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def helper(app: Joined) -> str:
    got = app.ben.post("/crew/bots", json={"name": "Lina", "job": "Reads delivery notes"})
    assert got.status_code in {200, 201}, got.text
    return str(got.json()["id"])


def give(app: Joined, helper: str, name: str, data: bytes) -> dict[str, Any]:
    got = app.ben.post(f"/crew/bots/{helper}/files", params={"name": name}, content=data)
    assert got.status_code == 200, got.text
    return dict(got.json())


def ws(app: Joined, helper: str) -> workspace.SpaceWorkspace:
    return workspace.workspace_for(app.crew.settings.data_dir, helper)


@needs_scan
def test_a_scan_given_to_a_helper_can_be_read(app: Joined, helper: str) -> None:
    got = give(app, helper, "delivery.pdf", make.scan([["Delivery order DO-5567", "Carton box 30x20 250 pcs"]]))
    assert got["path"] == "delivery.pdf" and got["made"][0] == "delivery_text.md" and "delivery_text.md" in got["tell"]
    text = ws(app, helper).read("delivery_text.md")
    assert "DO-5567" in text and "## Page 1" in text
    said = ws(app, helper).read("delivery.pdf")
    assert "is a PDF, not text" in said and "delivery_text.md" in said and "%PDF" not in said


def test_word_mail_and_a_pdf_with_a_table_get_copies(app: Joined, helper: str) -> None:
    mail = b"From: a@x.example\r\nTo: b@x.example\r\nSubject: PO 7781\r\nMIME-Version: 1.0\r\nContent-Type: text/plain\r\n\r\nPlease send 200 boxes.\r\n"
    got = give(app, helper, "po.eml", mail)
    assert got["made"] == ["po_text.md"] and "200 boxes" in ws(app, helper).read("po_text.md")
    fixture = Path("/home/claude/run/fixtures/invoice.pdf")
    if fixture.exists():
        got = give(app, helper, "invoice.pdf", fixture.read_bytes())
        assert "invoice_table.csv" in got["made"] and "Description" in ws(app, helper).read("invoice_table.csv")
    again = give(app, helper, "po.eml", mail.replace(b"200", b"350"))
    assert again["made"] == ["po_text.md"] and "350 boxes" in ws(app, helper).read("po_text.md"), "a new version takes its old copy away"


def test_a_file_that_cannot_be_read_is_kept_and_says_why(app: Joined, helper: str) -> None:
    data = make.locked(FORM, "gudang-7788")
    got = give(app, helper, "shut.pdf", data)
    assert got["made"] == [] and "locked with a password" in got["note"] and "locked with a password" in got["tell"]
    assert (ws(app, helper).root / "shut.pdf").read_bytes() == data
    said = ws(app, helper).read("shut.pdf")
    assert "a PDF, not text" in said and "no text copy" in said
    for name, junk, what in (("a.bin", b"\x00\x01\x02" * 40, "no text in it"), ("b.png", make.png(), "PNG picture"), ("c.zip", b"PK\x03\x04" + b"\0" * 50, "zip")):
        (ws(app, helper).root / name).write_bytes(junk)
        assert what in ws(app, helper).read(name) and "\0" not in ws(app, helper).read(name) and "\ufffd" not in ws(app, helper).read(name)
        with pytest.raises(workspace.WorkspaceError, match="cannot be changed"):
            ws(app, helper).edit(name, "a", "b")


def test_a_long_text_comes_in_parts_a_helper_can_open() -> None:
    data = ("\n\n".join(f"Paragraph {n} " + "about the warehouse " * 30 for n in range(900))).encode()
    copies, _ = file_tools.for_helper("long.txt", data, 200 * 1024)
    assert len(copies) > 1 and all(len(c) <= workspace.MAX_BYTES for c in copies.values()) and "Paragraph 899" in b"".join(copies.values()).decode()


def test_the_helper_is_told_that_it_can_read_them() -> None:
    from CortexOS.crew import bots

    assert "cannot be read" not in bots._RULES and "name_text.md" in bots._RULES


def test_without_the_reader_of_pictures_it_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_scan, "ready", lambda: False)
    with pytest.raises(gather_read.ReadError, match="cannot be read on this computer"):
        words("photo.png", make.png())
    file_tools._scans.clear()
    made = file_tools.covered(words("form.pdf", FORM), FORM, {"picks": [{"kind": "phone", "text": "012-345 6789"}]})
    assert "not read again" in made.note and "".join(pages(made.data)).strip() == ""
