"""The page Files in a real browser, inside the whole app. Skipped without Chromium."""

from __future__ import annotations

import io
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests import crew_files_make as make
from tests.crew_joined import Joined

SIZES = [(390, 844), (768, 1024), (1280, 800), (1440, 900)]


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path(os.environ.get("CREW_TEST_CHROMIUM", "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"))
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox", "--no-proxy-server"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("files-ui"), patch, people=False)
    yield made
    made.close()
    patch.undo()


class Seen:
    def __init__(self, app: Joined, browser: Any, **more: Any) -> None:
        self.app, self.wrong = app, []
        self.window = browser.new_context(**{"viewport": {"width": 1440, "height": 900}, "accept_downloads": True, **more})
        self.page = self.window.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))

    def go(self, to: str, wait: str) -> Any:
        self.page.goto(f"{self.app.base}/app#/{to}")
        self.page.wait_for_selector(wait)
        return self.page

    def add(self, name: str, data: bytes) -> str:
        got = self.app.owner.post("/crew/docs/files", params={"filename": name}, content=data)
        assert got.status_code == 201, got.text
        return str(got.json()["id"])

    def bytes_of(self, file_id: str) -> bytes:
        return bytes(self.app.owner.get(f"/crew/docs/files/{file_id.removeprefix('own-')}").content)

    def here(self) -> str:
        return str(self.page.evaluate("Co.route().id")).split("/")[0]


@pytest.fixture
def seen(app: Joined, browser: Any) -> Iterator[Seen]:
    made = Seen(app, browser)
    yield made
    assert made.wrong == []
    made.window.close()


def words(data: bytes) -> list[str]:
    from pypdf import PdfReader

    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]


def test_a_file_is_dropped_opened_and_its_pages_stand_beside_its_words(seen: Seen) -> None:
    page = seen.go("files", ".fi-drop")
    page.evaluate(
        """async (raw) => { const t = new DataTransfer(); t.items.add(new File([Uint8Array.from(raw)], "form.pdf")); const el = document.querySelector(".page--files");
           for (const k of ["dragover", "drop"]) el.dispatchEvent(new DragEvent(k, { dataTransfer: t, bubbles: true, cancelable: true })); }""",
        list(make.pdf(make.FORM)),
    )
    page.wait_for_selector(".fi-words")
    assert page.inner_text("h1[data-record]") == "form.pdf" and page.locator(".fi-page").count() == 2
    first = page.locator(".fi-page").first
    assert "Seng Huat Hardware" in first.locator(".fi-read").inner_text() and "Maybank" not in first.inner_text()
    page.wait_for_function("[...document.querySelectorAll('.fi-pic img')][0].naturalWidth > 600")
    picture, read = first.locator(".fi-pic").bounding_box(), first.locator(".fi-read").bounding_box()
    assert picture["x"] + picture["width"] <= read["x"] and abs(picture["y"] - read["y"]) < 60, "side by side"


def test_a_stamp_makes_a_new_file_that_can_be_taken_away(seen: Seen) -> None:
    old = seen.add("bill.pdf", make.pdf([["Bill 88"]]))
    page = seen.go(f"files/{old}", ".fi-words")
    page.click(".fi-head button[aria-haspopup=menu]")
    page.click(".menu >> text=Stamp")
    page.fill("#coBox input[name=text]", "LUNAS")
    page.click("#coBox button[type=submit]")
    page.wait_for_selector("h1:has-text('bill LUNAS.pdf')")
    assert "LUNAS" in words(seen.bytes_of(seen.here()))[0] and "LUNAS" not in words(seen.bytes_of(old))[0]
    assert "from bill.pdf" in page.inner_text(".fi-head .lead")
    page.click("#said >> text=Delete it")
    page.wait_for_selector("#said >> text=deleted")
    assert "bill LUNAS.pdf" not in seen.app.owner.get("/crew/files").text


def test_pages_are_dragged_and_moved_with_the_keys(seen: Seen) -> None:
    letter, form = seen.add("letter.pdf", make.pdf([[f"Letter {n}"] for n in (1, 2, 3)])), seen.add("form.pdf", make.pdf(make.FORM))
    page = seen.go("files", ".fi-list")
    for one in (letter, form):
        page.click(f'.fi-list li[data-id="{one}"] .check')
    page.click("text=Join into one PDF")
    page.wait_for_selector(".fi-card >> nth=4")
    order = "[...document.querySelectorAll('.fi-card')].map((c) => c.dataset.m).join(' ')"
    ids = page.evaluate("Co.route().id.split('/')[0]") == letter
    a, b = (0, 1) if ids else (1, 0)
    page.drag_and_drop(f'[data-m="{b}.2"] .fi-card__b', ".fi-card:first-child .fi-card__b", target_position={"x": 6, "y": 50})
    page.wait_for_function(f"{order}.startsWith('{b}.2 ')")
    page.focus(f'[data-m="{a}.1"] .fi-card__b')
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("r")
    page.focus(f'[data-m="{a}.2"] .fi-card__b')
    page.keyboard.press("Delete")
    want = page.evaluate(order).split()
    assert f"{a}.2" not in want and len(want) == 4
    page.fill("input[aria-label='Name of the new PDF']", "Pack for Mei")
    page.click("text=Save as a new PDF")
    page.wait_for_selector("h1:has-text('Pack for Mei.pdf')")
    got = words(seen.bytes_of(seen.here()))
    said = {f"{a}.{n}": f"Letter {n}" for n in (1, 2, 3)} | {f"{b}.1": "Seng Huat", f"{b}.2": "Maybank"}
    assert len(got) == 4 and all(said[k] in t for k, t in zip(want, got, strict=True)), (want, got)
    assert page.locator(".fi-pic").nth(want.index(f"{a}.1")).evaluate("(e) => e.clientWidth > e.clientHeight"), "the turned page lies"


def test_what_is_ticked_is_covered_and_nothing_else(seen: Seen) -> None:
    form = seen.add("form.pdf", make.pdf(make.FORM))
    page = seen.go(f"files/{form}/cover", ".fi-finds")
    assert page.locator(".fi-finds li").count() == 5 and page.locator(".fi-finds li input:checked").count() == 4, "a name is only offered"
    page.click(".fi-finds li:has-text('senghuat') input")
    page.click("text=A text copy")
    page.fill(".fi-also textarea", "DF-2026-0117")
    page.click("text=Make the covered copy")
    page.wait_for_selector("h1:has-text('form covered.md')")
    text = seen.bytes_of(seen.here()).decode()
    assert "mei.lim@senghuat.example" in text and "[covered 1]" in text and "[phone 1]" in text and "Lim Mei Ling" in text and "345 6789" not in text and "900101" not in text


def test_a_locked_pdf_asks_and_says_when_the_password_is_wrong(seen: Seen) -> None:
    shut = seen.add("shut.pdf", make.locked(make.pdf(make.FORM), "gudang-7788"))
    page = seen.go(f"files/{shut}", ".fi-know")
    assert "locked with a password" in page.inner_text(".fi-know")
    page.click("text=Open with its password")
    page.fill("#coBox input[type=password]", "guess")
    page.click("#coBox button[type=submit]")
    page.wait_for_selector("#coBox .err:has-text('not the password')")
    page.fill("#coBox input[type=password]", "gudang-7788")
    page.click("#coBox button[type=submit]")
    page.wait_for_selector("h1:has-text('shut unlocked.pdf')")
    assert "Seng Huat" in words(seen.bytes_of(seen.here()))[0]


def test_uncertain_pieces_are_marked_and_nothing_of_a_file_is_run(seen: Seen) -> None:
    """What stands in a file, and its name, are words and never markup."""
    bad = '<img src=x onerror="window.hit=1">'
    one = seen.add(bad.replace("/", "") + ".csv", f'Code,Item,Qty\n007,"{bad.replace(chr(34), chr(34) * 2)}",3\n008,Bolt,4\n'.encode())
    page = seen.go(f"files/{one}", ".fi-table")
    assert bad in page.inner_text(".fi-table") and page.evaluate("window.hit") is None and page.locator(".fi-file img").count() == 0
    page.route(f"**/crew/files/{one}/read", lambda r: r.fulfill(json={"kind": "picture", "pages": [{"n": 1, "label": "", "text": "Total 1O8 pcs", "how": "scan", "unsure": ["1O8"], "cut": False}], "tables": [], "problems": [], "inside": [], "unsure": 1}))
    page.reload()
    page.wait_for_selector(".fi-solo mark")
    assert page.inner_text(".fi-solo mark") == "1O8"


def test_the_old_address_and_a_missing_file_are_no_dead_ends(seen: Seen) -> None:
    seen.add("quote.pdf", make.pdf([["Quote"]]))
    page = seen.go("docs/files?q=quote", ".fi-list")
    assert page.evaluate("location.hash").startswith("#/files?q=quote") and page.locator(".fi-list li").count() == 1
    page = seen.go("files/own-" + "0" * 32, ".blank")
    assert "Nothing at this address" in page.inner_text("#page") and page.locator("#page a:has-text('Back to Files')").count() == 1
    assert page.locator("text=Ask about it").count() == 0


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_nothing_runs_over_on_any_screen(app: Joined, browser: Any, dark: bool) -> None:
    seen = Seen(app, browser, color_scheme="dark" if dark else "light")
    long = seen.add("Quotation for the renovation of the second floor of the main warehouse, revision 12 (final) SIGNED.pdf", make.pdf([*make.FORM, *[["More"]] * 4]))
    sheet = seen.add("wide.csv", (",".join(f"Column {n}" for n in range(30)) + "\n" + "\n".join(",".join(str(n * m) for n in range(30)) for m in range(1, 40))).encode())
    for width, height in SIZES:
        seen.page.set_viewport_size({"width": width, "height": height})
        for to, wait in (("files", ".fi-list"), (f"files/{long}", ".fi-words"), (f"files/{sheet}", ".fi-table"), (f"files/{long}/pages", ".fi-card"), (f"files/{long}/cover", ".fi-cover")):
            page = seen.go(to, wait)
            page.wait_for_timeout(120)
            over = page.evaluate(
                """() => { const g = document.querySelector('#page'), out = [g.scrollWidth - g.clientWidth];
                   for (const e of g.querySelectorAll('button, a, h1, input, select, textarea, .fi-pic, p')) { const r = e.getBoundingClientRect(); if (r.width && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.scroll, .fi-kinds')) out.push(e.outerHTML.slice(0, 90)); } return out; }"""
            )
            assert over == [0], (width, to, over)
    assert seen.wrong == []
    seen.window.close()


def test_a_phone_may_take_a_photo(app: Joined, browser: Any) -> None:
    seen = Seen(app, browser, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    page = seen.go("files", ".fi-drop")
    with page.expect_file_chooser() as chooser:
        page.click("text=Take a photo")
    asked = chooser.value.element.evaluate("(e) => [e.accept, e.getAttribute('capture')]")
    assert asked == ["image/*", "environment"]
    chooser.value.set_files({"name": "IMG_1.jpg", "mimeType": "image/jpeg", "buffer": make.photo(["Gate 4"], place=True)})
    page.wait_for_selector("h1:has-text('IMG_1.jpg')")
    page.wait_for_selector("text=says where it was taken")
    assert re.search(r"Take out the location", page.inner_text(".fi-head .acts"))
    assert seen.wrong == []
    seen.window.close()
