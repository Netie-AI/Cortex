"""Writing a doc in a real browser: input methods, paste, undo, tables, a cut connection, and two people at once.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import json
import random
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import activity, company, docs_store, docs_text, find_index, outputs
from tests.crew_docs_dev import app, seed
from tests.test_crew_docs_text import ODD, _runs

NI, HAO = "\u4f60", "\u597d"


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path("/opt/pw-browsers/chromium")
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for module, name in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT")):
        monkeypatch.setattr(module, name, None)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    made = app(tmp_path)
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base = f"http://127.0.0.1:{port}"
    yield made
    server.should_exit = True
    thread.join(5)
    find_index.current().close()
    company.default_store().close()


class Page:
    """One person's browser with a doc open."""

    def __init__(self, browser: Any, base: str, doc_id: str, **more: Any) -> None:
        self.context = browser.new_context(**{"viewport": {"width": 1366, "height": 860}, **more})
        self.page = self.context.new_page()
        self.wrong: list[str] = []
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.keys, self.doc_id = self.page.keyboard, doc_id
        self.page.goto(f"{base}/app#/docs/{doc_id}")
        self.page.wait_for_selector(".dx-b")

    def ask(self, js: str) -> Any:
        return self.page.evaluate(js)

    def until(self, js: str, seconds: float = 12) -> None:
        """Asked from here: the page's own rules refuse the evaluation Playwright would wait with."""
        end = time.monotonic() + seconds
        while not self.ask(js):
            assert time.monotonic() < end, (js, self.ask("Co.docs.open()?.state"), self.lines(), self.wrong)
            time.sleep(0.03)

    def saved(self) -> None:
        self.until("(() => { const d = Co.docs.open(); d.ed.read(); return !d.dirty && !d.saving && !d.sent.length && d.state === 'saved' })()")

    def lines(self) -> list[Any]:
        return self.ask("Co.docs.open().ed.blocks.map((b) => b.t ?? b.rows ?? '---')")

    def kinds(self) -> list[str]:
        return self.ask("Co.docs.open().ed.blocks.map((b) => b.k)")

    def shown(self) -> list[str]:
        """What stands on the page itself, not what the script believes."""
        return self.ask("[...document.querySelectorAll('.dx > .dx-b')].map((e) => e.textContent)")

    def caret(self, n: int, at: int | None = None) -> None:
        self.ask(f"(() => {{ const e = Co.docs.open().ed, b = e.blocks[{n}]; e.set({{ id: b.id, o: {at if at is not None else 'DocText.textOf(b).length'} }}); }})()")

    def compose(self, *steps: str, end: str | None = None) -> None:
        """An input method: each step is what it shows while composing, ``end`` what it leaves."""
        cdp = self.context.new_cdp_session(self.page)
        for text in steps:
            cdp.send("Input.imeSetComposition", {"text": text, "selectionStart": len(text), "selectionEnd": len(text)})
        if end is not None:
            cdp.send("Input.insertText", {"text": end})
        cdp.detach()

    def paste(self, html: str, text: str) -> None:
        self.ask(f"(() => {{ const d = new DataTransfer(), [h, t] = {json.dumps([html, text])}; if (h) d.setData('text/html', h); d.setData('text/plain', t); document.activeElement.dispatchEvent(new ClipboardEvent('paste', {{ clipboardData: d, bubbles: true, cancelable: true }})); }})()")

    def close(self) -> None:
        self.context.close()


def _new(md: str = "", title: str = "Plan") -> str:
    return docs_store.current().new(title, "person", md=md)["id"]


def _kept(doc_id: str) -> list[Any]:
    return [b.get("t", b.get("rows")) for b in docs_store.current().get(doc_id)["blocks"]]


# -- the two copies of the rules for inline words


def test_the_page_and_the_server_read_and_write_words_the_same_way(browser: Any, serve: Any) -> None:
    rng = random.Random(9)
    odd = [docs_text._JUNK.sub("", "".join(rng.choice(["*", "**", "`", "[", "]", "](x)", "](https://a.b/c)", "~", "~~", "\\", " ", "a", NI, "\n", "_"]) for _ in range(rng.randint(1, 14)))) for _ in range(1500)]
    texts = [docs_text.write_inline(_runs(rng)) for _ in range(1500)] + odd + ODD
    p = Page(browser, serve.state.base, _new())
    got = p.ask(f"{json.dumps(texts)}.map((t) => {{ const r = DocText.parse(t); return [r.map((x) => [x.t, x.m, x.to]), DocText.write(r)]; }})")
    for text, (runs, said) in zip(texts, got, strict=True):
        mine = docs_text.parse_inline(text)
        assert runs == [[t, "".join(m for m in "bisc" if m in marks), to] for t, marks, to in mine], text
        assert said == docs_text.write_inline(mine), text
    p.close()


# -- writing


def test_signs_become_headings_lists_and_ticks_and_undo_takes_all_of_it_back(browser: Any, serve: Any) -> None:
    doc_id = _new()
    p = Page(browser, serve.state.base, doc_id)
    p.caret(0)
    p.keys.type("Some **bold** and `code` words")
    p.keys.press("Enter")
    p.keys.type("## Left")
    p.keys.press("Enter")
    p.keys.type("- one")
    p.keys.press("Enter")
    p.keys.press("Tab")
    p.keys.type("deep")
    p.keys.press("Enter")
    p.keys.press("Enter")
    p.keys.press("Enter")
    p.keys.type("[] call them")
    p.keys.press("Control+Enter")
    assert p.kinds() == ["p", "h2", "ul", "ul", "check"]
    assert p.lines() == ["Some **bold** and `code` words", "Left", "one", "deep", "call them"]
    assert p.page.locator(".dx-b strong").inner_text() == "bold" and p.ask("Co.docs.open().ed.blocks[4].on") is True
    p.saved()
    assert _kept(doc_id) == p.lines()
    for _ in range(60):
        p.keys.press("Control+z")
    assert p.lines() == [""]
    for _ in range(60):
        p.keys.press("Control+Shift+z")
    assert p.lines()[-1] == "call them" and p.shown() == ["Some bold and code words", "Left", "one", "deep", "call them"]
    assert p.wrong == []
    p.close()


def test_chinese_through_an_input_method(browser: Any, serve: Any) -> None:
    doc_id = _new("start end\n\nlast")
    p = Page(browser, serve.state.base, doc_id)
    p.caret(0, 6)
    p.compose("n", "ni", "ni h", "ni hao")
    assert "ni hao" in p.shown()[0]
    p.page.wait_for_timeout(1200)  # longer than the pause before a save: half a word must not be sent
    assert _kept(doc_id)[0] == "start end"
    # somebody else changes this very line while the word is being made
    store = docs_store.current()
    kept = store.get(doc_id)
    blocks = [{**b, "t": b["t"] + " more"} for b in kept["blocks"]]
    store.save(doc_id, {"nonce": "aaaaaa", "title": "Plan", "base_title": "Plan", "base": kept["blocks"], "blocks": blocks}, "Aina")
    p.page.wait_for_timeout(3800)
    assert "ni hao" in p.shown()[0]  # the page did not touch it
    p.compose(end=NI + HAO)
    p.saved()
    p.until("Co.docs.open().ed.blocks[1].t === 'last more'")
    assert p.lines() == [f"start {NI}{HAO}end more", "last more"] == _kept(doc_id)
    p.compose("m", end="\uff0c")
    p.keys.type("ok")
    assert p.lines()[0] == f"start {NI}{HAO}\uff0cokend more"
    # and with a stretch over two lines selected
    p.ask("(() => { const e = Co.docs.open().ed; e.set({ id: e.blocks[0].id, o: 5 }, { id: e.blocks[1].id, o: 4 }); })()")
    p.compose("h", "ha", end=HAO)
    p.saved()
    assert p.lines() == [f"start{HAO} more"] == _kept(doc_id) and p.wrong == []
    p.close()


WORD = """<html xmlns:o="urn:schemas-microsoft-com:office:office"><head><style>p.MsoNormal {margin:0cm; color:red}</style><!--[if gte mso 9]><xml>secret settings</xml><![endif]--></head><body lang=EN-GB>
<!--StartFragment--><h1>Quote <span style='mso-spacerun:yes'>  </span>for Northgate</h1>
<p class=MsoNormal><b>Price</b> is <i>RM&nbsp;1,250</i> &amp; free
delivery<o:p></o:p></p>
<p class=MsoListParagraphCxSpFirst style='text-indent:-18.0pt;mso-list:l0 level1 lfo1'><![if !supportLists]><span style='mso-list:Ignore'>1.<span style='font:7.0pt "Times New Roman"'>&nbsp;&nbsp; </span></span><![endif]>first thing</p>
<p class=MsoListParagraph style='mso-list:l1 level2 lfo2'><![if !supportLists]><span style='mso-list:Ignore'>&middot;<span>&nbsp;</span></span><![endif]>a point below</p>
<table class=MsoTableGrid><tr><td><p>Item</p></td><td><p>Qty</p></td></tr><tr><td><p>Tape<br>wide</p></td><td><p>5</p></td></tr></table>
<p class=MsoNormal>\u6625\u8282\u5feb\u4e50</p><!--EndFragment--></body></html>"""
WEB = """<meta charset='utf-8'><b style="font-weight:normal;" id="docs-internal-guid-1"><p dir="ltr"><span style="font-size:11pt;font-weight:700">Heavy</span><span style="font-weight:400"> light </span><a href="https://example.com/a?b=1&amp;c=2" onclick="x()">site</a> <a href="javascript:alert(1)">trap</a></p>
<ul><li aria-level="1"><p>outer</p><ul><li>inner</li></ul></li><li><input type="checkbox" checked> done thing</li></ul><script>var x = "never"</script><pre><code>if a &lt; b:
    go()</code></pre><blockquote>said <del>old</del></blockquote><img src="https://example.com/spy.png" alt="x"></b>"""


def test_paste_from_word_and_from_a_web_page(browser: Any, serve: Any) -> None:
    doc_id = _new("before after")
    p = Page(browser, serve.state.base, doc_id)
    loads: list[str] = []
    p.page.on("request", lambda r: loads.append(r.url))
    p.caret(0, 7)
    p.paste(WORD, "Quote for Northgate\nPrice is RM\u00a01,250 & free delivery\n1. first thing\n\u00b7 a point below\nItem\tQty\nTape\nwide\t5\n\u6625\u8282\u5feb\u4e50")
    assert p.kinds() == ["p", "h1", "p", "ol", "ul", "table", "p"]
    assert p.lines() == ["before ", "Quote for Northgate", "**Price** is *RM 1,250* & free delivery", "first thing", "a point below", [["Item", "Qty"], ["Tape\nwide", "5"]], "\u6625\u8282\u5feb\u4e50after"]
    p.keys.press("Control+z")
    assert p.lines() == ["before after"]
    p.caret(0)
    p.keys.press("Enter")
    p.paste(WEB, "Heavy light site trap\nouter\ninner\ndone thing\nif a < b:\n    go()\nsaid old")
    assert p.kinds() == ["p", "p", "ul", "ul", "check", "code", "quote"]
    assert p.lines()[1:] == ["**Heavy** light [site](https://example.com/a?b=1&c=2) trap", "outer", "inner", "done thing", "if a < b:\n    go()", "said ~~old~~"]
    p.saved()
    assert _kept(doc_id) == p.lines() and not [u for u in loads if "example.com" in u] and p.wrong == []
    p.close()


def test_a_paste_that_would_lose_a_word_is_taken_as_plain_text(browser: Any, serve: Any) -> None:
    p = Page(browser, serve.state.base, _new())
    p.caret(0)
    p.paste("<p>only this<span style='display:none'>hidden</span></p>", "only this\nand that hidden line")
    assert p.lines() == ["only this", "and that hidden line"]
    p.close()


def test_backspace_delete_and_enter_across_lines(browser: Any, serve: Any) -> None:
    p = Page(browser, serve.state.base, _new("one **two** three\n\n- four\n- five\n\nsix"))
    p.caret(1, 0)
    p.keys.press("Backspace")  # a list line becomes a plain one first, then joins
    assert p.kinds()[1] == "p"
    p.keys.press("Backspace")
    p.keys.type("+")
    assert p.lines() == ["one **two** three+four", "five", "six"]
    p.caret(1)
    p.keys.press("Delete")
    assert p.lines() == ["one **two** three+four", "fivesix"]
    p.caret(0, 5)
    p.keys.press("Enter")
    assert p.lines() == ["one **t**", "**wo** three+four", "fivesix"]
    p.ask("(() => { const e = Co.docs.open().ed; e.set({ id: e.blocks[0].id, o: 2 }, { id: e.blocks[2].id, o: 4 }); })()")
    p.keys.type("X")
    assert p.lines() == ["onXsix"] and p.shown() == ["onXsix"]
    p.keys.press("Control+z")
    p.keys.press("Control+a")
    p.keys.press("Backspace")
    assert p.lines() == [""] and p.kinds() == ["p"]
    p.keys.type("again")
    assert p.lines() == ["again"] and p.wrong == []
    p.close()


def test_a_table_by_keyboard_and_buttons(browser: Any, serve: Any) -> None:
    doc_id = _new()
    p = Page(browser, serve.state.base, doc_id)
    p.caret(0)
    p.keys.type("/table")
    p.page.wait_for_selector(".dx-pop")
    p.keys.press("Enter")
    for word in ("Item", "Qty", "Price", "Tape", "5"):
        p.keys.type(word)
        p.keys.press("Tab")
    p.keys.type("12.50")
    p.page.get_by_role("button", name="Add row").click()
    p.keys.type("Box")
    p.page.get_by_role("button", name="Add column").click()
    p.keys.type("Note")
    p.saved()
    rows = _kept(doc_id)[0]
    assert rows == [["Item", "Qty", "Price", ""], ["Tape", "5", "12.50", ""], ["", "", "Box", "Note"], ["", "", "", ""]] and p.wrong == []
    p.close()


def test_bold_link_and_a_mention(browser: Any, serve: Any) -> None:
    seed(serve.state.crew)
    doc_id = _new("make this strong")
    p = Page(browser, serve.state.base, doc_id)
    p.ask("(() => { const e = Co.docs.open().ed; e.set({ id: e.blocks[0].id, o: 10 }, { id: e.blocks[0].id, o: 16 }); })()")
    p.page.get_by_role("button", name="Bold (Ctrl B)").click()
    assert p.lines() == ["make this **strong**"]
    p.keys.press("Control+b")
    assert p.lines() == ["make this strong"]
    p.caret(0)
    p.keys.type(" @north")
    p.page.wait_for_selector(".dx-opt")
    p.until("document.querySelector('.dx-opt').textContent.includes('Northgate')")
    p.keys.press("Enter")
    p.keys.type("sales @sales by")
    p.until("[...document.querySelectorAll('.dx-opt')].some((o) => o.textContent.includes('RM 203,950'))")
    p.page.locator(".dx-opt", has_text="RM 203,950").click()
    p.saved()
    assert _kept(doc_id) == ["make this strong [Northgate Cold Storage (made up)](netie:accounts/A-1) sales [Sales by month](netie:figures/sales_by_month) "]
    p.until("document.querySelector('.dx-at[data-v]')?.dataset.v === 'RM 203,950'")
    assert p.page.locator(".dx-at[data-v]").get_attribute("data-w") == "November 2026"
    assert [d["id"] for d in docs_store.current().listing(about="accounts/A-1")["items"]][0] == doc_id
    p.close()


def test_enter_links_to_who_was_typed(browser: Any, serve: Any) -> None:
    """The list behind "@" follows what is typed, a moment later. Whoever typed a name and pressed Enter at once linked the first one of the
    list before, and the letters stayed behind it."""
    for name in ("Alpha Foods", "Beta Tools", "Northgate"):
        company.default_store().create("accounts", {"name": name}, "person")
    doc_id = _new("Call")
    p = Page(browser, serve.state.base, doc_id)
    p.ask("(() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/docs/mention')) await new Promise((r) => setTimeout(r, 300)); return f(u, o); }; })()")
    p.caret(0)
    for name in ("Northgate", "Alpha Foods"):
        p.keys.type(" @")
        p.page.wait_for_selector(f".dx-opt >> text={name}")
        p.keys.type(name[:5].lower())
        p.keys.press("Enter")
        p.until(f"document.querySelector('.dx').textContent.includes({json.dumps(name)})")
    p.saved()
    (line,) = _kept(doc_id)
    assert [m for m in re.findall(r"\[([^\]]+)\]\(netie:accounts/", line)] == ["Northgate", "Alpha Foods"] and "north" not in line and "alpha" not in line, line
    p.close()


def test_a_snippet_with_blanks(browser: Any, serve: Any) -> None:
    docs_store.current().keep_snippet({"name": "thanks", "text": "Thank you, {name}.\nSee you {day}."}, "person")
    p = Page(browser, serve.state.base, _new("Dear all"))
    p.caret(0)
    p.keys.press("Enter")
    p.keys.type(";tha")
    p.page.wait_for_selector(".dx-opt")
    p.keys.press("Enter")
    p.page.get_by_role("textbox", name="Name").fill("Aina")
    p.page.get_by_role("textbox", name="Day").fill("Monday")
    p.page.get_by_role("button", name="Put it in").click()
    p.until("Co.docs.open().ed.blocks.length === 3")
    assert p.lines() == ["Dear all", "Thank you, Aina.", "See you Monday."]
    p.close()


# -- a cut connection


def test_offline_for_a_while_and_back(browser: Any, serve: Any) -> None:
    doc_id = _new("shared line")
    p = Page(browser, serve.state.base, doc_id)
    p.context.set_offline(True)
    p.caret(0)
    p.keys.type(" mine")
    p.until("document.querySelector('.dx-state').textContent.startsWith('Offline. Kept on this computer')")
    store = docs_store.current()
    kept = store.get(doc_id)
    store.save(doc_id, {"nonce": "bbbbbb", "title": "Plan", "base_title": "Plan", "base": kept["blocks"], "blocks": [{**kept["blocks"][0], "t": "their shared line"}]}, "Aina")
    p.keys.type(" too")
    p.context.set_offline(False)
    p.saved()
    assert p.lines() == ["their shared line mine too"] == _kept(doc_id)
    p.close()


def test_a_page_closed_while_offline_gives_its_words_back(browser: Any, serve: Any) -> None:
    doc_id = _new("first")
    p = Page(browser, serve.state.base, doc_id)
    p.context.set_offline(True)
    p.caret(0)
    p.keys.type(" and what I wrote offline")
    p.until("document.querySelector('.dx-state').dataset.s === 'offline'")
    p.ask("void (window.fetch = () => Promise.reject(new TypeError('no line')))")  # the switch for "offline" ends with the page, so what it says last could still go out
    p.page.close()
    time.sleep(1)
    assert _kept(doc_id) == ["first"]
    p.context.set_offline(False)
    p.page = p.context.new_page()
    p.page.goto(f"{serve.state.base}/app#/docs/{doc_id}")
    p.page.wait_for_selector(".dx-b")
    p.page.evaluate("1")
    end = time.monotonic() + 25
    while _kept(doc_id) != ["first and what I wrote offline"]:
        assert time.monotonic() < end, _kept(doc_id)
        time.sleep(0.1)
        if not p.ask("Co.docs.open()?.dirty"):  # a draft younger than 15 seconds may belong to a page that is still open
            p.page.wait_for_timeout(1000)
            p.page.reload()
            p.page.wait_for_selector(".dx-b")
    p.close()


def test_a_refused_save_says_so_and_keeps_the_words(browser: Any, serve: Any) -> None:
    doc_id = _new("first")
    p = Page(browser, serve.state.base, doc_id)
    p.context.route("**/save", lambda r: r.fulfill(status=422, content_type="application/json", body='{"detail": "This doc is too long."}'))
    p.caret(0)
    p.keys.type(" word")
    p.until("document.querySelector('.dx-state').textContent.includes('Not saved. This doc is too long.')")
    assert "first word" in p.ask("JSON.stringify(localStorage)") and p.lines() == ["first word"]
    p.context.unroute("**/save")
    p.page.get_by_role("button", name="Try again").click()
    p.saved()
    assert _kept(doc_id) == ["first word"]
    p.close()


# -- two people


def test_two_people_in_one_line_see_each_other(browser: Any, serve: Any) -> None:
    doc_id = _new("the van leaves at nine\n\nsecond")
    a, b = Page(browser, serve.state.base, doc_id), Page(browser, serve.state.base, doc_id)
    a.caret(0, 0)
    b.caret(0)
    for n in range(12):
        a.keys.type(f"a{n} ")
        b.keys.type(f" b{n}")
    a.saved()
    b.saved()
    want = "".join(f"a{n} " for n in range(12)) + "the van leaves at nine" + "".join(f" b{n}" for n in range(12))
    a.until(f"Co.docs.open().ed.blocks[0].t === {json.dumps(want)}")
    b.until(f"Co.docs.open().ed.blocks[0].t === {json.dumps(want)}")
    a.keys.type("|")  # each caret stayed where its person was
    b.keys.type("|")
    a.until("Co.docs.open().ed.blocks[0].t.includes('a11 |the') && Co.docs.open().ed.blocks[0].t.endsWith('b11|')")
    a.until("document.querySelectorAll('.dx-face').length === 1")
    assert a.wrong == b.wrong == []
    a.close()
    b.close()


def test_undo_never_takes_out_somebody_elses_words(browser: Any, serve: Any) -> None:
    doc_id = _new("middle")
    a, b = Page(browser, serve.state.base, doc_id), Page(browser, serve.state.base, doc_id)
    a.caret(0)
    a.keys.type(" mine")
    a.saved()
    b.until("Co.docs.open().ed.blocks[0].t === 'middle mine'")
    b.caret(0, 0)
    b.keys.type("theirs ")
    b.saved()
    a.until("Co.docs.open().ed.blocks[0].t === 'theirs middle mine'")
    for _ in range(4):
        a.keys.press("Control+z")
    assert a.lines() == ["theirs middle"]
    a.close()
    b.close()


def test_the_shell_drawing_its_page_again_loses_no_letter(browser: Any, serve: Any) -> None:
    """It does so after a change anywhere and when a connection comes back. The random test found this one."""
    p = Page(browser, serve.state.base, _new("start"))
    p.ask("void (window.again = setInterval(() => Co.refresh(), 12))")
    p.caret(0)
    p.keys.type(" abcdefghijklmnopqrstuvwxyz", delay=8)
    p.ask("clearInterval(window.again)")
    assert p.lines() == ["start abcdefghijklmnopqrstuvwxyz"] and p.wrong == []
    p.close()


def test_a_clash_is_shown_and_settled_by_a_person(browser: Any, serve: Any) -> None:
    doc_id = _new("Pay RM 500 on Friday")
    p = Page(browser, serve.state.base, doc_id)
    p.context.set_offline(True)
    p.ask("(() => { const e = Co.docs.open().ed, id = e.blocks[0].id; e.set({ id, o: 7 }, { id, o: 10 }); })()")
    p.keys.type("700")
    store = docs_store.current()
    kept = store.get(doc_id)
    store.save(doc_id, {"nonce": "cccccc", "title": "Plan", "base_title": "Plan", "base": kept["blocks"], "blocks": [{**kept["blocks"][0], "t": "Pay RM 900 on Friday"}]}, "Aina")
    p.context.set_offline(False)
    p.page.wait_for_selector(".dx-both")
    assert p.lines() == ["Pay RM 900 on Friday", "Pay RM 700 on Friday"]
    p.keys.type("!")  # the caret went with my own words
    assert p.lines()[1] == "Pay RM 700! on Friday"
    p.page.get_by_role("button", name="Keep this one").click()
    p.saved()
    assert _kept(doc_id) == ["Pay RM 700! on Friday"] and "also" not in store.get(doc_id)["blocks"][0]
    p.close()


@pytest.mark.parametrize("seed_", [1, 2, 3])
def test_two_browsers_at_random_keep_every_word(browser: Any, serve: Any, seed_: int) -> None:
    """Real typing in two real pages, with the connection going and coming. Nobody deletes, so every word must be there."""
    rng = random.Random(seed_)
    first = [f"w{n}" for n in range(18)]
    doc_id = _new("\n\n".join(" ".join(first[n : n + 6]) for n in range(0, 18, 6)))
    pages = [Page(browser, serve.state.base, doc_id), Page(browser, serve.state.base, doc_id)]
    wrote = list(first)
    for step in range(45):
        who = rng.randrange(2)
        p = pages[who]
        if rng.random() < 0.12:
            p.context.set_offline(rng.random() < 0.5)
        # in one go: words that arrive between looking and pressing must not put the caret inside a word
        p.ask(f"""(() => {{ const e = Co.docs.open().ed, b = e.blocks[Math.floor({rng.random()} * e.blocks.length)], t = DocText.textOf(b);
            const spots = [0, t.length, ...[...t.matchAll(/ /g)].map((m) => m.index + 1)]; e.set({{ id: b.id, o: spots[Math.floor({rng.random()} * spots.length)] }}); }})()""")
        what = rng.random()
        if what < 0.2:
            p.keys.press("Enter")
        elif what < 0.3:
            p.compose("x", end=f" {NI}{who}n{step} ")
            wrote.append(f"{NI}{who}n{step}")
        else:
            words = [f"{'ab'[who]}{step}x{k}" for k in range(rng.randint(1, 3))]
            wrote += words
            p.keys.type(" " + " ".join(words) + " ")
        if rng.random() < 0.3:
            p.page.wait_for_timeout(rng.choice([30, 300, 900]))
    for p in pages:
        p.context.set_offline(False)
    for _ in range(3):
        for p in pages:
            p.saved()
    for p in pages:
        p.until(f"Co.docs.open().version === {docs_store.current().version(doc_id)[0]}")
    kept = "\n".join(_kept(doc_id))
    assert [w for w in wrote if w not in kept] == [], kept
    assert pages[0].lines() == pages[1].lines() == _kept(doc_id)
    for p in pages:
        assert p.shown() == [docs_text.plain(t) for t in _kept(doc_id)] and p.wrong == []
        p.close()


# -- suggestions, versions, the other pages


def test_a_suggestion_is_taken_change_by_change(browser: Any, serve: Any) -> None:
    ids = seed(serve.state.crew)
    p = Page(browser, serve.state.base, ids["plan"], viewport={"width": 1500, "height": 900})
    assert p.page.locator(".dx-card").count() == 2
    assert p.page.locator(".dx-card del").first.inner_text().strip() == "the second week" and "Monday 12 January" in p.page.locator(".dx-card ins").first.inner_text()
    p.page.locator(".dx-card").first.get_by_role("button", name="Accept").click()
    p.until("document.querySelectorAll('.dx-side .dx-card').length === 1")
    assert any("Monday 12 January" in str(t) for t in p.lines()) and not any("Put the dates" in str(t) for t in p.lines())
    p.page.locator(".dx-side .dx-card").get_by_role("button", name="Leave it").click()
    p.until("document.querySelectorAll('.dx-side .dx-card').length === 0")
    assert not any("Put the dates" in str(t) for t in p.lines()) and p.wrong == []
    p.close()


def test_an_old_version_is_looked_at_and_brought_back(browser: Any, serve: Any) -> None:
    doc_id = _new("the old words")
    store = docs_store.current()
    kept = store.get(doc_id)
    store.save(doc_id, {"nonce": "dddddd", "title": "Plan", "base_title": "Plan", "base": kept["blocks"], "blocks": [{**kept["blocks"][0], "t": "new words"}]}, "Aina")
    p = Page(browser, serve.state.base, doc_id)
    p.page.get_by_role("button", name="Versions").click()
    p.page.locator(".dx-vers button").nth(1).click()
    p.until("document.querySelector('.dx-old .dx-b')?.textContent === 'the old words'")
    p.page.get_by_role("button", name="Bring this version back").click()
    p.until("Co.docs.open().ed.blocks[0].t === 'the old words'")
    assert _kept(doc_id) == ["the old words"] and store.versions(doc_id)[0]["why"] == "restored"
    p.close()


def test_the_lists_the_search_and_the_forms(browser: Any, serve: Any) -> None:
    ids = seed(serve.state.crew)
    p = Page(browser, serve.state.base, ids["plan"])
    page = p.page
    page.goto(f"{serve.state.base}/app#/docs")
    page.wait_for_selector(".ds-docs")
    assert "New from Sales Helper" in page.locator(".ds-docs").text_content() and "2 suggestions" in page.locator(".ds-docs").text_content()
    page.locator(".ds-find input").fill("\u6625\u8282")
    page.keyboard.press("Enter")
    page.wait_for_selector(".ds-hits")
    assert page.locator(".ds-hits li").count() == 2 and page.locator(".ds-hits mark").first.inner_text() == "\u6625\u8282"
    page.goto(f"{serve.state.base}/app#/docs/form/{ids['form']}")
    page.wait_for_selector(".ds-answer")
    assert "already have a customer with this name" in page.locator(".ds-answer").first.text_content()
    page.locator(".ds-answer").nth(1).get_by_role("button", name="Accept").click()
    p.until("document.querySelectorAll('.ds-answer').length === 1")
    assert company.default_store().find("accounts", q="Kedai Maju")["total"] == 1
    page.goto(f"{serve.state.base}/app#/docs/form/new")
    page.get_by_label("Title").fill("Repair")
    page.get_by_label("Each answer becomes").select_option("tasks")
    page.get_by_role("button", name="Save the form").click()
    page.wait_for_selector("h1:text('Repair')")
    page.goto(f"{serve.state.base}/form/{ids['link']}")
    page.get_by_label("Company name").fill("Toko Baru (made up)")
    page.get_by_label("Phone").fill("not a phone")
    page.get_by_role("button", name="Send").click()
    assert page.locator(".err").inner_text() == "This does not look like a phone number." and page.get_by_label("Company name").input_value() == "Toko Baru (made up)"
    page.get_by_label("Phone").fill("+60 12-555 0100")
    page.get_by_role("button", name="Send").click()
    page.wait_for_selector("h1:text('Thank you')")
    assert p.wrong == []
    p.close()


@pytest.mark.parametrize(("wide", "scheme"), [(1366, "light"), (390, "dark")])
def test_nothing_sticks_out(browser: Any, serve: Any, wide: int, scheme: str) -> None:
    ids = seed(serve.state.crew)
    p = Page(browser, serve.state.base, ids["plan"], viewport={"width": wide, "height": 844}, color_scheme=scheme)
    for path in (f"docs/{ids['plan']}", "docs", "docs/files", "docs/snippets", "docs/forms", f"docs/form/{ids['form']}", "docs/form/new", "docs/find?q=cold"):
        p.page.goto(f"{serve.state.base}/app#/{path}")
        p.page.wait_for_timeout(500)
        assert p.ask("document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth") <= 0, path
    assert p.wrong == []
    p.close()
