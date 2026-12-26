"""The warehouse in a real browser: ask, press a box, walk, write a move, two people at one spot, a phone, a viewer, and 5,000 spots.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import activity, company, outputs, stock, tables_store
from CortexOS.crew.netie_brain import Person
from tests.crew_stock_dev import app, many
from tests.test_crew_docs_ui import browser  # noqa: F401  the one Chromium of these tests

SHOTS = os.environ.get("CREW_STOCK_SHOTS", "")


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_SIGNIN", "0")
    for module, name in ((company, "_store"), (activity, "_log"), (outputs, "_CURRENT"), (tables_store, "_CURRENT"), (stock, "_CURRENT")):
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
    stock.current().close()
    tables_store.current().close()
    company.default_store().close()


class Page:
    def __init__(self, browser: Any, base: str, path: str = "stock", **more: Any) -> None:  # noqa: F811
        self.context = browser.new_context(**{"viewport": {"width": 1366, "height": 650}, "reduced_motion": "reduce", **more})
        self.page = self.context.new_page()
        self.wrong: list[str] = []
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.page.goto(f"{base}/app#/{path}")

    def ask(self, js: str) -> Any:
        return self.page.evaluate(js)

    def until(self, js: str, seconds: float = 30) -> Any:
        end = time.monotonic() + seconds
        while not (got := self.ask(js)):
            assert time.monotonic() < end, (js, self.wrong)
            time.sleep(0.04)
        return got

    def shelves(self) -> Page:
        self.until("!!Co.stock?.open()?.view?.count.frames")
        return self

    def shot(self, name: str) -> None:
        if SHOTS:
            time.sleep(0.6)
            self.page.screenshot(path=f"{SHOTS}/{name}.png")

    def close(self) -> None:
        assert not self.wrong, self.wrong
        self.context.close()


VIEW = "Co.stock.open().view"


def test_ask_light_press_and_pick(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.start_try("person")
    p = Page(browser, serve.state.base).shelves()
    assert p.ask(f"{VIEW}.kind") == "solid"
    assert p.ask("document.querySelector('.stk-made').textContent").startswith("A made-up warehouse")
    p.page.fill(".stk-ask__in", "what is Northgate waiting for")
    p.page.keyboard.press("Enter")
    p.until("document.querySelector('.stk-say h2')?.textContent.startsWith('Northgate')")
    want = {f"{pl}|{lot}" for n in store.read().needs if store.read().party(n.order).startswith("Northgate") for pl, lot, _ in n.takes}
    lit = p.ask(f"[...{VIEW}.lit].map((i) => Co.stock.data().boxes[i].key)")
    assert set(lit) == want and p.ask(f"{VIEW}.quietTo") == 1
    assert "q=what" in p.ask("location.hash")
    p.shot("ask")
    # names on the picture never lie on one another
    p.until("[...document.querySelectorAll('.stk-canvas span')].some((e) => e.style.display === 'block')")
    boxes = p.ask("[...document.querySelectorAll('.stk-canvas span')].filter((e) => e.style.display === 'block').map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })")
    assert boxes and not [1 for i, a in enumerate(boxes) for b in boxes[:i] if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]]
    # a press on a row opens the place; from there one box is taken. What lies in two places is shown in both, and which that is changes with the weekday
    now = store.read()
    one = next(n for n in now.needs if now.party(n.order).startswith("Northgate") and len(n.takes) == 1)
    p.page.click(f".stk-row:has-text('{now.items[one.item]['name']}')")
    p.until("!!document.querySelector('.stk-lot')")
    key = p.ask("(() => { const s = Co.stock.open(); const b = Co.stock.data().spots.get(s.at).on[0]; return [b.place, b.lot, b.qty]; })()")
    p.page.click(".stk-do button >> nth=0")
    p.page.fill(".stk-qty", "2")
    assert p.ask("document.querySelector('dialog[open] .btn--main').textContent").startswith("Take 2 ")
    p.page.keyboard.press("Enter")
    p.until("!document.querySelector('dialog[open]')")
    assert store.at(key[0], key[1]) == stock.milli(key[2]) - 2000
    p.until(f"Co.stock.data().spots.get('{key[0]}').on[0].qty === {key[2]} - 2")
    p.page.click(".said button")
    p.until(f"Co.stock.data().spots.get('{key[0]}').on[0].qty === {key[2]}")
    assert store.kept() == store.summed() and store.moves()["moves"][0]["kind"] == "put right"
    p.close()


def test_a_press_finds_the_box_that_is_drawn_there(browser: Any, serve: Any) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base).shelves()
    # for boxes in view, the number picture says the box, or one that stands in front of it
    got = p.ask(f"""(() => {{ const v = {VIEW}, m = v.see(); let hit = 0, seen = 0; for (let i = 0; i < v.D.boxes.length; i++) {{ const b = v.L.blocks.find((x) => x[0] === i), s = v.spot(m, b[1], b[2], b[3]); if (!s) continue; const h = v.pick(s); seen++; if (h?.box === i) hit++;
      else if (h) {{ const o = h.box >= 0 ? v.L.blocks.find((x) => x[0] === h.box) : null, t = o ? v.spot(m, o[1], o[2], o[3]) : null; if (t && t[2] > s[2] + 3) return ["behind", i, h.box]; }} }} return [seen, hit]; }})()""")
    assert got[0] == p.ask("Co.stock.data().boxes.length") and got[1] > got[0] / 5, got
    spot = p.ask(f"(() => {{ const v = {VIEW}, m = v.see(), r = v.canvas.getBoundingClientRect(); for (let i = 0; i < v.D.boxes.length; i++) {{ const b = v.L.blocks.find((x) => x[0] === i), s = v.spot(m, b[1], b[2], b[3]); if (s[1] > 90 && s[1] < v.h - 90 && v.pick(s)?.box === i) return [r.left + s[0], r.top + s[1], Co.stock.data().boxes[i].place]; }} }})()")
    p.page.mouse.click(spot[0], spot[1])
    p.until(f"Co.stock.open().at === '{spot[2]}'")
    assert p.ask("document.querySelector('.stk-at h2').textContent") == p.ask(f"Co.stock.data().spots.get('{spot[2]}').code")
    p.close()


def test_colours_say_the_same_as_the_server(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.start_try("person")
    now, by_box = store.read(), store.read().by_box()
    p = Page(browser, serve.state.base).shelves()
    for mode in ("runs", "best", "full", "who"):
        page = p.ask(f"Object.fromEntries(Co.stock.data().boxes.map((b) => [b.key, Co.stock.tone('{mode}', b)]))")
        assert page == {f"{pl}|{lot}": store.tone(now, mode, pl, lot, i, q, by_box)[0] for pl, lot, i, q in now.held}, mode
        p.page.click(f".stk-modes [value={mode}]")
        assert p.ask(f"new Set({VIEW}.tones).size") > 1
    p.close()


def test_a_finger_walks_the_aisle(browser: Any, serve: Any) -> None:  # noqa: F811
    """On a phone there are no arrow keys: a finger up or down walks, and + keeps walking while it is held."""
    stock.start_try("person")
    p = Page(browser, serve.state.base, reduced_motion="no-preference").shelves()
    cam = lambda: p.ask(f"({{...{VIEW}.goal}})")  # noqa: E731
    p.page.click("text=Walk")
    p.page.click(".menu >> text=Aisle B")
    p.until(f"!!{VIEW}.walkIn && !{VIEW}.tween && !{VIEW}.waiting")
    was = cam()
    p.ask(f"""(() => {{ const c = {VIEW}.canvas, b = c.getBoundingClientRect(); c.setPointerCapture = () => {{}};
      const send = (type, y) => c.dispatchEvent(new PointerEvent(type, {{ pointerId: 7, pointerType: "touch", clientX: b.left + 200, clientY: b.top + y, bubbles: true }}));
      send("pointerdown", 100); for (let y = 110; y <= 200; y += 10) send("pointermove", y); send("pointerup", 200); return 1; }})()""")
    walked = cam()
    assert walked["z"] < was["z"] - 1 and walked["yaw"] == pytest.approx(was["yaw"])
    box = p.page.locator(".stk-tools [aria-label^=Nearer]").bounding_box()
    p.page.mouse.move(box["x"] + 12, box["y"] + 12)
    p.page.mouse.down()
    time.sleep(0.6)
    p.page.mouse.up()
    assert cam()["z"] < walked["z"] - 1


def test_hands_and_keys_move_the_eye(browser: Any, serve: Any) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base, reduced_motion="no-preference").shelves()
    cam = lambda: p.ask(f"({{...{VIEW}.goal}})")  # noqa: E731
    p.page.focus(".stk-canvas canvas")
    was = cam()
    p.page.keyboard.press("ArrowRight")
    p.page.keyboard.press("+")
    now = cam()
    assert now["yaw"] > was["yaw"] and now["dist"] < was["dist"]
    box = p.page.locator(".stk-canvas canvas").bounding_box()
    x, y = box["x"] + 300, box["y"] + 220
    p.page.mouse.move(x, y)
    p.page.mouse.down()
    p.page.mouse.move(x + 60, y + 10, steps=6)
    p.page.mouse.move(x + 120, y + 10, steps=4)
    p.page.mouse.up()
    let_go = cam()["yaw"]
    assert let_go < now["yaw"]
    p.until(f"Math.abs({VIEW}.cam.yaw - {VIEW}.goal.yaw) < .002 && !{VIEW}.waiting")  # it comes to rest, and then nothing is drawn
    frames = p.ask(f"{VIEW}.count.frames")
    time.sleep(0.6)
    assert p.ask(f"{VIEW}.count.frames") == frames
    p.page.mouse.wheel(0, 300)
    assert cam()["dist"] > now["dist"]
    p.page.click("text=Walk")
    p.page.click(".menu >> text=Aisle B")
    p.until(f"!!{VIEW}.walkIn && !{VIEW}.tween && !{VIEW}.waiting")
    z = cam()["z"]
    p.page.keyboard.press("ArrowUp")
    assert cam()["z"] < z and cam()["y"] == pytest.approx(1.65)
    for _ in range(40):
        p.page.keyboard.press("ArrowUp")
    a = p.ask(f"({{...{VIEW}.walkIn}})")
    assert a["z1"] - 0.5 <= cam()["z"] <= a["z0"]  # the wall is the end
    p.shot("walk")
    p.close()


def test_less_motion_jumps(browser: Any, serve: Any) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base).shelves()
    assert p.ask(f"(() => {{ const v = {VIEW}; v.fly('above'); return !v.tween && v.cam.pitch === v.goal.pitch; }})()")
    p.close()


def test_the_second_person_is_told_in_the_sheet(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.start_try("person")
    p = Page(browser, serve.state.base).shelves()
    place, lot, qty = p.ask("(() => { const b = Co.stock.data().boxes.find((b) => b.qty > 20); return [b.place, b.lot, b.qty]; })()")
    p.ask(f"Co.stock.write({{ kind: 'counted', place: '{place}', lot: '{lot}' }})")
    p.page.fill(".stk-qty", str(qty - 1))
    store.write([{"kind": "picked", "lot": lot, "from": place, "qty": 5}], "Ben", "ben-was-here")
    p.page.click("dialog[open] .btn--main")
    p.until("/Ben took 5 .* Nothing was written: count again/.test(document.querySelector('dialog[open] .err').textContent)")
    assert store.at(place, lot) == stock.milli(qty) - 5000
    p.shot("told")
    p.page.fill(".stk-qty", str(qty - 6))
    p.page.click("dialog[open] .btn--main")
    p.until("!document.querySelector('dialog[open]')")
    assert store.at(place, lot) == stock.milli(qty) - 6000
    p.close()


def test_nothing_here_then_a_made_up_one_and_away(browser: Any, serve: Any) -> None:  # noqa: F811
    p = Page(browser, serve.state.base)
    p.until("!!document.querySelector('.stk-way')")
    p.shot("empty")
    p.page.click("text=A made-up warehouse to try")
    p.until("Co.stock.data().boxes.length > 100 && !!Co.stock.open().view?.fed")
    p.page.click("text=Take it away")
    p.until("!!document.querySelector('.stk-way')")
    p.page.click(".said button")
    p.until("Co.stock.data().boxes.length > 100")
    p.close()


def test_an_order_is_picked_with_one_press(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.start_try("person")
    p = Page(browser, serve.state.base, "stock/orders")
    p.until("document.querySelectorAll('.stk-order').length === 5")
    was = store.read()
    short = {n.item: n.short for n in was.needs if was.party(n.order).startswith("Hillside") and n.short}
    p.page.click(".stk-order >> nth=2 >> text=Pick it")
    p.page.click("dialog[open] .btn--main")
    p.until("!document.querySelector('dialog[open]')")
    now = store.read()
    # What was there is picked. The made-up warehouse is counted from today, so on some days a line of this order is short, and that stays open.
    assert {n.item: n.left for n in now.needs if now.party(n.order).startswith("Hillside")} == short and store.kept() == store.summed()
    p.close()


def test_every_page_with_hostile_words(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.current()
    evil = '<img src=x onerror="window.pwned=1">' + "W" * 80
    item = store.keep_item({"name": evil, "unit": "<b>box</b>", "supplier": evil[:100], "low": 5}, "person")
    store.add_places({"aisle": "<i>A</i>", "bays": 2, "levels": 2}, "person")
    place = (store.one("SELECT id FROM places") or {})["id"]
    store.write([{"kind": "received", "item": item, "to": place, "qty": 3, "lot_code": evil[:60], "best": "2026-01-01", "why": evil}], "person", "evil-one-1")
    store.new_order({"way": "out", "party": evil[:110], "note": evil, "lines": [{"item": item, "qty": 9}]}, "person", "evil-order")
    store.suggest("moves", [{"kind": "picked", "lot": store.lot_of(item, evil[:60], "2026-01-01"), "from": place, "qty": 1}], evil, "helper:" + evil[:40])
    p = Page(browser, serve.state.base, viewport={"width": 390, "height": 844}).shelves()
    for path in ("stock", f"stock?at={place}", "stock/items", f"stock/items/{item}", "stock/orders", "stock/buy", "stock/moves", "stock?q=who is waiting"):
        p.ask(f"location.hash = '#/{path}'")
        time.sleep(0.5)
        assert not p.ask("window.pwned") and not p.ask("document.querySelectorAll('.stk img, .stk i > i, .stk b > b').length")
        wide = p.ask("(() => { const e = document.getElementById('page'); return e.scrollWidth - e.clientWidth; })()")
        assert wide <= 1, (path, wide)
    p.close()


GREEN = "[...document.querySelectorAll('.stk .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.textContent)"
TITLE = "(() => { const t = [...document.querySelectorAll('.stk-top h1')].find((e) => e.checkVisibility() && e.getBoundingClientRect().width > 1), bar = document.getElementById('barName'); return t ? t.textContent : document.body.classList.contains('has-title') && bar.checkVisibility() && getComputedStyle(bar).opacity === '1' ? bar.textContent : null; })()"


def test_one_green_button_and_the_title_on_every_part(browser: Any, serve: Any) -> None:  # noqa: F811
    """Crew issue #11: Ask, Pick it and Write to them were green beside Write a move; Items, Orders, To buy and Moves had no title."""
    stock.start_try("person")
    p = Page(browser, serve.state.base, viewport={"width": 1440, "height": 900}).shelves()
    for path in ("stock", "stock/items", "stock/orders", "stock/buy", "stock/moves"):
        p.ask(f"location.hash = '#/{path}'")
        time.sleep(0.6)
        assert p.ask(GREEN) == ["Write a move"], path
        assert p.ask(TITLE) == "Warehouse", path
    p.close()
    p = Page(browser, serve.state.base, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True).shelves()
    small = p.ask("[...document.querySelectorAll('.stk-modes button, .stk-legend button, .stk-tools button')].filter((b) => b.checkVisibility()).map((b) => b.getBoundingClientRect()).filter((r) => r.width < 44 || r.height < 44).length")
    assert small == 0
    for path in ("stock/items", "stock/orders"):
        p.ask(f"location.hash = '#/{path}'")
        time.sleep(0.6)
        assert p.ask(TITLE) == "Warehouse", path
    p.close()
    p = Page(browser, serve.state.base, "stock/items", viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    p.until("!!document.querySelector('.stk-grid')")
    assert p.ask(TITLE) == "Warehouse", "opened straight on Items the bar is a way back, so the page says where it is"
    p.close()


@pytest.mark.parametrize("size", [(390, 844), (1366, 650), (1920, 1080)])
def test_nothing_is_small_or_cut(browser: Any, serve: Any, size: tuple[int, int]) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base, viewport={"width": size[0], "height": size[1]}).shelves()
    for path in ("stock", "stock/items", "stock/orders", "stock/buy", "stock/moves"):
        p.ask(f"location.hash = '#/{path}'")
        time.sleep(0.6)
        small = p.ask("[...document.querySelectorAll('.stk *')].filter((e) => e.childNodes.length && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && e.offsetParent && parseFloat(getComputedStyle(e).fontSize) < 12).map((e) => e.className + e.textContent.slice(0, 20))")
        assert small == [], path
        assert p.ask("(() => { const e = document.getElementById('page'); return e.scrollWidth - e.clientWidth; })()") <= 1, path
        p.shot(f"{path.replace('/', '-')}-{size[0]}")
    p.close()


def test_the_list_says_all_that_the_picture_shows(browser: Any, serve: Any) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base).shelves()
    p.ask("document.querySelectorAll('.stk-side details').forEach((d) => { d.open = true; })")
    n = p.ask("Co.stock.data().boxes.length")
    p.until(f"document.querySelectorAll('.stk-side details .stk-row').length === {n}")
    assert p.ask("[...document.querySelectorAll('.stk-side button, .stk-stage button')].every((b) => (b.getAttribute('aria-label') || b.textContent).trim())")
    p.page.focus(".stk-side details .stk-row")
    p.page.keyboard.press("Enter")
    p.until("!!Co.stock.open().at")
    p.close()


def test_without_webgl_it_is_drawn_flat(browser: Any, serve: Any) -> None:  # noqa: F811
    stock.start_try("person")
    p = Page(browser, serve.state.base, "tables")
    p.ask("(() => { const g = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (k, o) { return k === 'webgl2' ? null : g.call(this, k, o); }; location.hash = '#/stock'; })()")
    p.shelves()
    assert p.ask(f"{VIEW}.kind") == "flat" and p.ask(f"{VIEW}.cells.length") == 401
    c = p.ask(f"(() => {{ const v = {VIEW}, c = v.cells.find((c) => v.on[c[0]].length && c[2] > 60), r = v.canvas.getBoundingClientRect(); return [r.left + c[1] + 5, r.top + c[2] + c[4] - 4, Co.stock.data().places[c[0]][0]]; }})()")
    p.page.mouse.click(c[0], c[1])
    p.until(f"Co.stock.open().at === '{c[2]}'")
    p.shot("flat")
    p.close()


def test_somebody_who_may_only_read_sees_no_button_that_writes(browser: Any, serve: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    stock.start_try("person")
    monkeypatch.setattr("CortexOS.crew.netie_routes.person", lambda: Person("v", "Vic Viewer", "viewer"))
    p = Page(browser, serve.state.base).shelves()
    p.page.click(".stk-row")
    for path in ("stock", "stock/items", "stock/orders", "stock/moves"):
        p.ask(f"location.hash = '#/{path}'")
        time.sleep(0.4)
        said = p.ask("[...document.querySelectorAll('.stk button')].filter((b) => b.offsetParent).map((b) => b.textContent.trim()).join('|')")
        assert not re.search(r"Write a move|New|Pick it|It came|Count|Put right|Take it away", said), (path, said)
    p.close()


def test_the_picture_alone_on_a_page_that_allows_nothing(browser: Any, serve: Any) -> None:  # noqa: F811
    """As an app made here gets it: one script and one piece of JSON, no style sheet, no network, no style in the markup."""
    stock.start_try("person")
    script = (Path(stock.__file__).parent / "ui" / "co-stock3d.js").read_text(encoding="utf-8")
    page = f"<!doctype html><meta http-equiv='content-security-policy' content=\"default-src 'none'; script-src 'nonce-a'\"><div id='here'></div><script nonce='a'>{script}</script><script nonce='a'>here.style.cssText = 'width:600px;height:400px'; window.v = Shelves.picture(here, {json.dumps(stock.picture()).replace('<', chr(92) + 'u003c')});</script>"
    context = browser.new_context(viewport={"width": 620, "height": 420})
    p = context.new_page()
    wrong: list[str] = []
    p.on("pageerror", lambda e: wrong.append(str(e)))
    p.on("console", lambda m: m.type == "error" and wrong.append(m.text))
    p.route("**/alone", lambda r: r.fulfill(body=page, content_type="text/html"))
    p.goto(serve.state.base + "/alone")
    end = time.monotonic() + 20
    while not p.evaluate("window.v?.count.frames > 0"):
        assert time.monotonic() < end, wrong
        time.sleep(0.05)
    assert p.evaluate("[v.kind, v.canvas.getAttribute('aria-label')]") == ["solid", "Tembusu Food Supply (made up): 401 spots, " + str(len({h[0] for h in stock.current().read().held})) + " with something in them."]
    assert wrong == []
    context.close()


def test_five_thousand_spots(browser: Any, serve: Any) -> None:  # noqa: F811
    """This computer has no graphics card, so frames a second say nothing here. What the page itself does in a frame does."""
    many(stock.current(), 5000)
    p = Page(browser, serve.state.base, "tables")
    p.ask("localStorage.setItem('netie-stock-flat', '0')")
    p.ask("location.hash = '#/stock'")
    p.until("!!Co.stock?.open()?.view?.count.frames", 90)
    got = p.ask(f"(() => {{ const v = {VIEW}, t = []; for (let i = 0; i < 12; i++) {{ v.cam.yaw += .02; const a = performance.now(); v.draw(300, 200); v.over_(); t.push(performance.now() - a); }} return [v.stats(), t.sort((a, b) => a - b)[5]]; }})()")
    stats, ms = got
    print("5,000 spots:", stats, "own work in a frame", round(ms, 1), "ms")
    assert stats["spots"] == 5000 and stats["draws"] <= 8 and stats["triangles"] < 700_000 and ms < 16
    p.page.fill(".stk-ask__in", "what expires in 14 days")
    p.page.keyboard.press("Enter")
    p.until("/lots reach their date/.test(document.querySelector('.stk-say h2')?.textContent)", 60)
    p.close()


def test_a_slow_computer_with_many_spots_starts_flat(browser: Any, serve: Any) -> None:  # noqa: F811
    many(stock.current(), 1600)
    p = Page(browser, serve.state.base, "tables")
    p.ask("Shelves.slow()")
    slow = p.ask("Shelves.slow()")
    p.ask("location.hash = '#/stock'")
    p.shelves()
    assert p.ask(f"{VIEW}.kind") == ("flat" if slow else "solid")
    p.page.click(".stk-tools button >> nth=-1")
    p.until(f"{VIEW}.kind === '{'solid' if slow else 'flat'}'")
    p.close()
