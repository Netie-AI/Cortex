"""The Files page in a real browser: a phone sends a photo, a computer sees it, looks at it, reads it and uses it.

Skipped where there is no Chromium. DropConvert is the small stand-in of ``test_crew_files_convert``.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import (
    activity,
    company,
    docs_read,
    docs_routes,
    docs_store,
    find_index,
    outputs,
    tables_store,
)
from tests.test_crew_files_convert import PNG, _docx, _pdf, stand  # noqa: F401
from tests.test_crew_signin import make

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True, "device_scale_factor": 2}
DESK = {"viewport": {"width": 1280, "height": 860}}
#: Things a thumb presses on the two Files pages that are lower than 44 px.
SMALL = """[...document.querySelectorAll('#page .btn, #page .ds-switch button, #page .ds-back a, #page .ds-files a, #page .switch a')]
  .filter((e) => e.offsetParent && e.getBoundingClientRect().height < 39.5).map((e) => e.textContent.trim().slice(0, 30) + ' ' + Math.round(e.getBoundingClientRect().height))"""
WIDE = "(() => { const p = document.getElementById('page'); return Math.max(document.documentElement.scrollWidth - innerWidth, p.scrollWidth - p.clientWidth) })()"


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        own = next((p for p in ("/usr/bin/google-chrome", "/opt/pw-browsers/chromium") if Path(p).exists()), None)
        try:
            made = pw.chromium.launch(executable_path=own, args=["--no-sandbox"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture()
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stand: Any) -> Iterator[str]:  # noqa: F811
    for name in ("ANTHROPIC_API_KEY", "CREW_PROVIDER", "CREW_DMS_SPACE", "CREW_DMS_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CREW_SIGNIN", "0")
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_MODEL": "test/fake-model", "CREW_ALLOW_OLLAMA": "0", "CREW_OPENVAULT": "0", "CREW_LIVE_PROBES": "0", "CREW_DATA_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)
    for module, attr in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT"), (tables_store, "_CURRENT"), (docs_routes, "_KIT")):
        monkeypatch.setattr(module, attr, None)
    monkeypatch.setattr(docs_read, "_health", (0.0, "", ""))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(make(tmp_path), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    end = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < end and thread.is_alive()
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


class Page:
    def __init__(self, browser: Any, base: str, path: str = "docs/files", **more: Any) -> None:
        self.context = browser.new_context(**more)
        self.page = self.context.new_page()
        self.wrong: list[str] = []
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.page.goto(f"{base}/app#/{path}")
        self.page.wait_for_selector(".page--docs")

    def ask(self, js: str) -> Any:
        return self.page.evaluate(js)

    def until(self, js: str, seconds: float = 15) -> Any:
        """Asked from here: the page's own rules refuse the evaluation Playwright would wait with."""
        end = time.monotonic() + seconds
        while not (got := self.ask(js)):
            assert time.monotonic() < end, (js, self.wrong, self.ask("document.getElementById('page').innerText.slice(0, 600)"))
            time.sleep(0.05)
        return got

    def send(self, files: list[dict[str, Any]], button: str) -> None:
        with self.page.expect_file_chooser() as chooser:
            self.page.get_by_role("button", name=button).first.click()
        chooser.value.set_files(files)

    def press(self, name: str) -> None:
        self.page.get_by_role("button", name=name, exact=True).first.click()

    def shot(self, name: str) -> None:
        if out := os.environ.get("CREW_SHOTS"):
            self.page.screenshot(path=f"{out}/{name}.png")


def _file(name: str, data: bytes) -> dict[str, Any]:
    return {"name": name, "mimeType": "application/octet-stream", "buffer": data}


def test_a_photo_from_a_phone_shows_on_the_computer_then_becomes_text_table_doc_and_question(browser: Any, base: str) -> None:
    desk, phone = Page(browser, base, **DESK), Page(browser, base, **PHONE)
    button = phone.page.get_by_role("button", name="Send a file or photo")
    assert button.bounding_box()["height"] >= 44 and button.bounding_box()["width"] > 300
    assert not desk.page.locator(".ds-send").is_visible()
    began = time.monotonic()
    phone.send([_file("receipt.png", PNG)], "Send a file or photo")
    desk.until("!!document.querySelector('.ds-files li')", 6)
    took = time.monotonic() - began
    assert took < 4, took
    desk.page.locator(".ds-files a").first.click()
    desk.until("document.querySelector('.ds-pic')?.naturalWidth === 1")
    desk.press("Make it readable")
    desk.until("!!document.querySelector('.ds-read')")
    assert "Receipt 7781" in desk.ask("document.querySelector('.ds-read').innerText")
    desk.press("Make a table")
    desk.until("document.querySelector('dialog[open]')?.innerText.includes('152.30') || document.querySelector('dialog[open] .tb-look')")
    desk.press("Cancel")
    desk.until("!document.querySelector('dialog[open]')")
    desk.press("Ask about it")
    desk.until("document.querySelector('.dock .say-with .ms-chip')?.textContent.includes('clean text')")
    assert desk.ask("document.querySelector('.dock textarea').value").startswith("About the file receipt.png")
    desk.page.locator(".dock .ms-send").click()
    desk.until("document.querySelector('.dock .nt-log').innerText.includes('receipt (clean text).md')")
    desk.page.get_by_role("button", name="Close Netie").click()
    desk.press("Make a doc")
    desk.until("location.hash.startsWith('#/docs/') && !!document.querySelector('.dx-b')")
    assert "Receipt 7781" in desk.ask("document.querySelector('.dx').innerText")
    assert desk.wrong == [] and phone.wrong == []


@pytest.mark.parametrize("size", [PHONE, DESK], ids=["390", "1280"])
def test_pdf_word_and_text_are_looked_at_and_nothing_runs_or_spills(browser: Any, base: str, size: dict[str, Any]) -> None:
    pytest.importorskip("pypdfium2")
    one = Page(browser, base, **size)
    nasty = "<img src=x onerror=window.hit=1> " + "a_very_long_name_with_no_spaces_" * 4 + ".html"
    one.send([_file("order.pdf", _pdf()), _file("quote.docx", _docx()), _file(nasty, b"<script>window.hit=1</script><p>only words</p>")], "Send a file or photo" if size is PHONE else "Add files")
    one.until("document.querySelectorAll('.ds-files li').length === 3")
    assert one.ask(WIDE) <= 0 and (size is DESK or one.ask(SMALL) == [])
    for name, there in (("order.pdf", "document.querySelector('.ds-pages img')?.naturalWidth > 500"), ("quote.docx", "!!document.querySelector('.ds-read table')"), (".html", "document.querySelector('.ds-read')?.innerText.includes('only words')")):
        one.page.locator(".ds-files a", has_text=name).click()
        one.until(there)
        assert one.ask(WIDE) <= 0, name
        assert size is DESK or one.ask(SMALL) == [], name
        assert one.ask("window.hit") is None
        assert one.ask("document.getElementById('barBack').hash") == "#/docs/files"
        one.page.locator("#barBack").click()
        one.until("!!document.querySelector('.ds-files')")
    assert one.wrong == []


def test_a_hundred_files_and_one_too_big_leave_the_page_working_and_can_be_stopped(browser: Any, base: str) -> None:
    one = Page(browser, base, **PHONE)
    many = [_file(f"note {n}.txt", f"note number {n}".encode()) for n in range(100)]
    one.send([*many, _file("film.bin", b"0" * (30 * 1024 * 1024 + 1))], "Send a file or photo")
    one.until("!!document.querySelector('.ds-now:not([hidden])')")
    began = time.monotonic()
    one.ask("1")
    assert time.monotonic() - began < 1  # the page still answers while it sends
    assert "larger than 30 MB" in one.ask("document.querySelector('.ds-failed').innerText")
    one.until("/Sending ([3-9]|\\d\\d) of/.test(document.querySelector('.ds-now').textContent)", 60)  # some are in before Stop
    stop = one.page.locator(".ds-now button")
    assert stop.bounding_box()["height"] >= 44
    stop.click()
    one.until("!document.querySelector('.ds-now:not([hidden])')")
    one.until("document.querySelectorAll('.ds-files li').length > 0")
    sent = one.ask("document.querySelectorAll('.ds-files li').length")
    assert 0 < sent < 100
    assert one.wrong == []


def test_a_failed_reading_says_so_and_offers_another_try(browser: Any, base: str, stand: Any) -> None:  # noqa: F811
    stand.answer = {"ok": False, "warnings": ["OCR failed: broken"], "markdown": "# NAME\n\n_No text could be extracted from this file._\n"}
    one = Page(browser, base, **PHONE)
    one.send([_file("receipt.png", PNG)], "Send a file or photo")
    one.until("!!document.querySelector('.ds-files li')")
    one.page.locator(".ds-files a").first.click()
    one.page.get_by_role("button", name="Make it readable").click()
    one.until("document.querySelector('.ds-bad')?.innerText.includes('No words')")
    assert one.page.get_by_role("button", name="Try again").is_visible()
    assert one.page.get_by_role("button", name="Make a doc").count() == 0
    assert one.ask(SMALL) == []
    assert one.wrong == []
