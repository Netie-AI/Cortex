"""packages/netie_bar/netie-bar.js in a real browser: the switcher that every other Netie app shows (docs/SUITE.md).

A small server on this machine plays the app: it serves a page, the bar and a list. The lists are made to hurt.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from tests.crew_whole import chromium

ROOT = Path(__file__).resolve().parents[1]
BAR = ROOT / "packages" / "netie_bar"
JS = BAR / "netie-bar.js"
UI = ROOT / "CortexOS" / "crew" / "ui"
#: What a careful app sends: nothing from elsewhere, and no style or script written into the page.
POLICY = "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'"
PAGE = '<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>App</title><link rel="stylesheet" href="/page.css"><script src="/netie-bar.js" defer></script><script src="/page.js" defer></script></head><body>{body}</body></html>'
HEAD = '<header id="top"><netie-switch id="sw" {more}>{kids}</netie-switch><h1>App</h1></header><main><a id="under" href="#pressed">Under the menu</a><button id="own">Own</button><input id="field"></main>'
PAGE_CSS = "body { margin: 0; } header { display: flex; gap: 12px; align-items: center; height: 56px; padding: 0 16px; } h1 { margin: 0; font: 600 20px/1 sans-serif; } main { height: 1400px; } #under { display: block; height: 760px; }"
PAGE_JS = "window.keys = []; window.pwned = 0; document.addEventListener('keydown', (e) => keys.push(e.key)); window.bad = []; document.addEventListener('securitypolicyviolation', (e) => bad.push(e.violatedDirective + ' ' + e.blockedURI));"

FULL = [
    {"id": "crew", "name": "Crew", "url": "https://crew.example:8806/app", "about": "Helpers, jobs, mail, tasks", "up": True, "needs": 3},
    {"id": "dms", "name": "DMS", "url": "https://dms.example/", "about": "Ask your business data", "up": True, "needs": None},
    {"id": "airgpt", "name": "AirGPT", "url": "https://airgpt.example/", "about": "", "up": None, "needs": None},
    {"id": "deck", "name": "Deck Studio", "url": "https://deck.example/", "about": "", "up": False, "needs": None},
]


class App:
    """The app that takes the bar. ``put`` gives a path an answer; ``asked`` is what came in."""

    def __init__(self) -> None:
        self.paths: dict[str, tuple[int, dict[str, str], bytes, float]] = {}
        self.asked: list[tuple[str, dict[str, str]]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = self.path.split("?")[0]
                outer.asked.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                status, headers, body, wait = outer.paths.get(path, (404, {}, b"", 0.0))
                time.sleep(wait)
                self.send_response(status)
                for k, v in {"content-length": str(len(body)), "cache-control": "no-store", **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *a: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.put("/netie-bar.js", JS.read_bytes(), kind="text/javascript")
        self.put("/page.css", PAGE_CSS, kind="text/css")
        self.put("/page.js", PAGE_JS, kind="text/javascript")

    def put(self, path: str, body: Any, *, kind: str = "application/json", status: int = 200, wait: float = 0, **headers: str) -> None:
        raw = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.paths[path] = (status, {"content-type": kind, **{k.replace("_", "-"): v for k, v in headers.items()}}, raw, wait)

    def page(self, more: str = 'here="dms" src="/suite.json" name="DMS"', kids: str = "", body: str = HEAD, lang: str = "en") -> str:
        self.put("/", PAGE.format(lang=lang, body=body.replace("{more}", more).replace("{kids}", kids)), kind="text/html; charset=utf-8", content_security_policy=POLICY)
        return self.base + "/"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def app() -> Iterator[App]:
    made = App()
    made.put("/suite.json", {"here": "dms", "apps": FULL})
    yield made
    made.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with chromium() as made:
        yield made


@pytest.fixture
def open_(app: App, browser: Any) -> Iterator[Any]:
    made: list[Any] = []

    def go(url: str = "", *, phone: bool = False, wait: str | None = "button.open", **more: Any) -> Any:
        size = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True} if phone else {"viewport": {"width": 1280, "height": 800}}
        context = browser.new_context(**size, **more)
        made.append(context)
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.goto(url or app.page())
        if wait:
            page.wait_for_selector(f"#sw >> {wait}")
        else:
            page.wait_for_load_state("networkidle")
        return page

    yield go
    for context in made:
        context.close()


def show(page: Any, *, tap: bool = False) -> None:
    (page.tap if tap else page.click)("#sw >> button.open")
    page.wait_for_selector("#sw >> .is-open .row")
    page.wait_for_timeout(300)


def rows(page: Any) -> list[dict[str, Any]]:
    return page.evaluate("() => [...document.querySelector('#sw').shadowRoot.querySelectorAll('.row')].map((r) => ({ id: r.dataset.id, tag: r.tagName, href: r.getAttribute('href'), name: r.querySelector('.what').textContent, text: r.innerText.replace(/\\s+/g, ' ').trim(), cls: r.className }))")


def on(page: Any) -> str:
    """The row that has the keyboard, or the element of the page."""
    return page.evaluate("() => { const r = document.querySelector('#sw').shadowRoot.activeElement; return r ? r.dataset.id || r.className : document.activeElement.id || document.activeElement.tagName; }")


# -- the file itself ------------------------------------------------------------------------


def test_the_version_and_the_sum_beside_it_are_those_of_the_file() -> None:
    js = JS.read_text(encoding="utf-8")
    version = (BAR / "VERSION").read_text(encoding="utf-8").strip()
    assert re.search(r'const VERSION = "([\d.]+)"', js)[1] == version and f"Netie bar {version} " in js[:80]
    reader = ROOT / "CortexOS" / "crew" / "suite_list.py"
    want = "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in (JS, reader))
    assert (BAR / "netie-bar.js.sha256").read_text(encoding="utf-8") == want, "another app compares its copies with these two lines"


def test_it_needs_nothing_and_writes_no_markup() -> None:
    js = JS.read_text(encoding="utf-8")
    assert not re.search(r"\b(?:import\s*\(|import\s+[\w{*]|require\s*\(|eval\s*\(|new Function|innerHTML|outerHTML|insertAdjacentHTML|document\.write|cookie)", js)
    assert set(re.findall(r"https?://[\w./]+", js)) == {"http://www.w3.org/2000/svg"}, "it asks nobody for anything"
    assert js.isascii() and len(js) < 32_000


def test_its_colours_are_the_ones_of_crew() -> None:
    look = (UI / "look.css").read_text(encoding="utf-8")
    light = look[look.index(":root {") : look.index("@media (prefers-color-scheme: dark)")]
    dark = look[look.index("@media (prefers-color-scheme: dark)") : look.index("@media (prefers-reduced-transparency")]
    js = JS.read_text(encoding="utf-8")
    for name, sheet in (("LIGHT", light), ("DARK", dark)):
        told = dict(re.findall(r'"?([a-z0-9-]+)"?: "([^"]+)"', re.search(rf"const {name} = \{{(.*?)\}};", js)[1]))
        shade = told.pop("shade")
        assert len(told) > 8 and shade in sheet
        for token, value in told.items():
            assert re.search(rf"--{re.escape(token)}: {re.escape(value)};", sheet), f"{name} {token} {value}"


# -- what a person sees and does --------------------------------------------------------------


def test_the_apps_stand_behind_the_tile(open_: Any) -> None:
    page = open_()
    show(page)
    got = rows(page)
    assert [r["text"] for r in got] == ["Crew 3 3 need you", "DMS", "AirGPT", "Deck Studio Not answering"]
    assert [r["href"] for r in got] == ["https://crew.example:8806/app", None, "https://airgpt.example/", "https://deck.example/"]
    assert "is-here" in got[1]["cls"] and "is-down" in got[3]["cls"] and "is-down" not in got[2]["cls"], "one that nobody could ask is not called down"
    assert page.evaluate("document.querySelector('#sw').shadowRoot.querySelectorAll('.is-here .ico').length") == 2, "the mark for where you are"
    page.click("#sw >> .is-here")
    page.wait_for_selector("#sw >> .layer", state="hidden")
    assert page.url == page.evaluate("location.origin") + "/" and on(page) == "open"
    assert not page.errors and page.evaluate("bad") == []


def test_what_a_screen_reader_hears(open_: Any) -> None:
    page = open_()
    button = page.get_by_role("button", name="DMS, Netie apps, 3 need you")
    assert button.get_attribute("aria-expanded") == "false" and button.get_attribute("aria-haspopup") == "menu"
    show(page)
    assert button.get_attribute("aria-expanded") == "true"
    heard = page.locator("header").aria_snapshot()
    assert '- menu "Netie apps"' in heard
    assert page.evaluate("document.querySelector('#sw').shadowRoot.querySelector('.menu').firstElementChild.dataset.id") == "crew", "its name is heard, not written over it"
    assert '- menuitem "Crew 3 need you"' in heard and '- menuitem "AirGPT"' in heard and '- menuitem "Deck Studio Not answering"' in heard
    assert '- menuitemradio "DMS" [checked]' in heard


def test_the_keyboard_alone_is_enough(open_: Any) -> None:
    page = open_()
    page.keyboard.press("Tab")
    assert on(page) == "open" and page.evaluate("getComputedStyle(document.querySelector('#sw').shadowRoot.activeElement).outlineStyle") == "solid"
    page.keyboard.press("Enter")
    page.wait_for_selector("#sw >> .is-open .row")
    assert on(page) == "dms", "it starts where you are"
    page.evaluate("keys.length = 0")
    for key, there in (("ArrowDown", "airgpt"), ("ArrowDown", "deck"), ("ArrowDown", "crew"), ("ArrowUp", "deck"), ("Home", "crew"), ("End", "deck"), ("a", "airgpt"), ("c", "crew")):
        if key in "ac":
            page.wait_for_timeout(750)  # a new word begins
        page.keyboard.press(key)
        assert on(page) == there, key
    assert page.evaluate("keys") == [], "the page has keys of its own, and they stay asleep while the menu is open"
    page.keyboard.press("Escape")
    page.wait_for_selector("#sw >> .layer", state="hidden")
    assert on(page) == "open"
    page.keyboard.press("ArrowUp")
    page.wait_for_selector("#sw >> .is-open .row")
    assert on(page) == "deck", "up opens at the end"
    page.keyboard.press("Tab")
    page.wait_for_selector("#sw >> .layer", state="hidden")
    assert on(page) == "under"


def test_enter_goes_to_the_app_and_nothing_is_passed_on(app: App, open_: Any) -> None:
    other = App()
    try:
        other.put("/start", "<title>There</title>", kind="text/html")
        app.put("/suite.json", {"apps": [FULL[1], {"id": "crew", "name": "Crew", "url": other.base + "/start"}]})
        page = open_()
        page.evaluate("document.cookie = 'session=mine; path=/'")
        page.evaluate("history.replaceState(null, '', '/?key=mine')")
        page.focus("#sw >> button.open")
        page.keyboard.press("Enter")
        page.wait_for_selector("#sw >> .is-open .row")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        page.wait_for_function("document.title === 'There'")
        path, headers = other.asked[0]
        assert path == "/start" and "referer" not in headers and "mine" not in json.dumps(headers).replace("session=mine", "")
        page.go_back()
        page.wait_for_selector("#sw >> button.open")
        assert not page.is_visible("#sw >> .menu"), "going back does not find it open"
    finally:
        other.close()


@pytest.mark.parametrize("phone", [False, True])
def test_a_press_beside_the_menu_only_shuts_it(open_: Any, phone: bool) -> None:
    page = open_(phone=phone)
    show(page, tap=phone)
    if phone:
        page.touchscreen.tap(200, 200)
    else:
        page.mouse.click(800, 300)
    page.wait_for_selector("#sw >> .layer", state="hidden")
    assert page.evaluate("location.hash") == "", "the link under it was not pressed"
    if phone:
        page.touchscreen.tap(200, 200)
    else:
        page.mouse.click(800, 300)
    assert page.evaluate("location.hash") == "#pressed", "and now it is"


def test_a_phone_gets_a_sheet_from_below(open_: Any) -> None:
    page = open_(phone=True)
    assert page.evaluate("() => { const b = document.querySelector('#sw').shadowRoot.querySelector('.open'), a = getComputedStyle(b, '::after'); return parseFloat(a.width) >= 44 && parseFloat(a.height) >= 44; }")
    show(page, tap=True)
    box = page.locator("#sw >> .menu").bounding_box()
    assert box["x"] == 0 and box["width"] == 390 and round(box["y"] + box["height"]) == 844 and box["y"] > 300
    assert all(r.bounding_box()["height"] >= 44 for r in page.locator("#sw >> .row").all())
    page.set_viewport_size({"width": 390, "height": 600})  # the keyboard of the phone came or went
    assert page.is_visible("#sw >> .menu")
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_selector("#sw >> .layer", state="hidden")


def test_a_finger_leaves_no_row_filled(open_: Any) -> None:
    """As in Crew: under a finger the green tile and the tick say which app this is. A mouse and a key fill the row they are on."""
    look = "() => { const r = document.querySelector('#sw').shadowRoot, row = r.querySelector('.is-here'), box = row.querySelector('.box'), of = (e, k) => getComputedStyle(e)[k]; return [r.activeElement === row, of(row, 'backgroundColor'), of(row, 'color') === of(r.querySelector('.menu'), 'color'), of(box, 'backgroundColor'), of(box, 'color')]; }"
    green, white, nothing = "rgb(13, 107, 92)", "rgb(255, 255, 255)", "rgba(0, 0, 0, 0)"
    page = open_(phone=True)
    show(page, tap=True)
    assert page.evaluate(look) == [True, nothing, True, green, white]
    assert page.evaluate("() => { const row = document.querySelector('#sw').shadowRoot.querySelector('.is-here'); return getComputedStyle(row.lastElementChild).color === getComputedStyle(row).color; }"), "the tick has the colour of the words"
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    assert page.evaluate(look)[:3] == [True, green, False], "a keyboard beside a tablet"
    page = open_()
    show(page)
    assert page.evaluate(look)[:3] == [True, green, False]


def test_light_and_dark(open_: Any, app: App) -> None:
    def ground(page: Any) -> str:
        show(page)
        return page.evaluate("getComputedStyle(document.querySelector('#sw').shadowRoot.querySelector('.menu')).backgroundColor")

    assert ground(open_(color_scheme="light")) == "rgb(255, 255, 255)"
    assert ground(open_(color_scheme="dark")) == "rgb(28, 32, 31)"
    own = app.page('here="dms" src="/suite.json" look="dark"')
    assert ground(open_(own, color_scheme="light")) == "rgb(28, 32, 31)", "an app with a look of its own says which"
    own = app.page('here="dms" src="/suite.json" look="light"')
    assert ground(open_(own, color_scheme="dark")) == "rgb(255, 255, 255)"


def test_less_motion_means_none(open_: Any) -> None:
    page = open_(phone=True, reduced_motion="reduce")
    page.tap("#sw >> button.open")
    page.wait_for_selector("#sw >> .is-open .row")
    assert page.evaluate("getComputedStyle(document.querySelector('#sw').shadowRoot.querySelector('.menu')).transitionDuration") == "0s"


def test_chinese(app: App, open_: Any) -> None:
    app.put("/suite.json", {"apps": [{**FULL[0], "name": "\u4f19\u4f34"}, FULL[1], FULL[3]]})
    page = open_(app.page(lang="zh-CN"))
    show(page)
    assert [r["text"] for r in rows(page)] == ["\u4f19\u4f34 3 3 \u4ef6\u7b49\u4f60\u5904\u7406", "DMS", "Deck Studio \u6ca1\u6709\u56de\u5e94"]


# -- one app, no app, no list ------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        ({"apps": FULL[:1]}, {}),
        ({"apps": []}, {}),
        ({}, {}),
        ([], {}),
        ("null", {}),
        ('{"apps": [', {}),
        ("<html>sign in</html>", {"kind": "text/html"}),
        ({"apps": FULL}, {"status": 500}),
        ("", {"status": 302, "location": "/other.json"}),
        ({"apps": {"0": FULL[0], "1": FULL[1], "length": 2}}, {}),
        ({"apps": [None, 3, "crew", [FULL[0]], {"id": ["crew"]}, {"id": {"a": 1}, "url": "https://a.example"}, FULL[1]]}, {}),
        (json.dumps({"apps": FULL, "pad": "x" * 5_000_000}), {}),
    ],
    ids=["one", "none", "no key", "a list", "null", "cut", "a page", "error", "redirect", "not a list", "nonsense", "5 MB"],
)
def test_with_fewer_than_two_apps_nothing_is_drawn(app: App, open_: Any, answer: tuple[Any, dict[str, Any]]) -> None:
    app.put("/other.json", {"apps": FULL})
    app.put("/suite.json", answer[0], **answer[1])
    page = open_(app.page(kids='<b id="mark">my mark</b>'), wait=None)
    page.wait_for_timeout(200)
    assert page.locator("#sw >> button.open").count() == 0 or not page.is_visible("#sw >> button.open")
    assert page.is_visible("#mark"), "what the app put inside stands there"
    page = open_(app.page(), wait=None)
    page.wait_for_timeout(200)
    assert page.evaluate("document.querySelector('h1').getBoundingClientRect().left") == 16, "no box and no gap is left behind"
    assert not page.errors


def test_an_app_whose_session_is_not_a_cookie_reads_the_list_itself(app: App, open_: Any) -> None:
    own = "const sw = document.querySelector('#sw'); window.asks = 0; sw.read = async () => { asks++; const r = await fetch('/own.json', { headers: { 'x-session': 'mine' } }); if (!r.ok) throw new Error('no'); return r.json(); };"
    app.put("/own.json", {"apps": [*FULL, {"id": "vault", "url": "javascript:window.pwned=1"}, {"id": "bank", "url": "https://evil.example/"}]})
    app.put("/page.js", PAGE_JS + own + "sw.refresh();", kind="text/javascript")
    page = open_(app.page('here="airgpt"'))
    show(page)
    assert [r["id"] for r in rows(page)] == ["crew", "dms", "airgpt", "deck"], "what it hands over is checked like any list"
    assert app.asked[-1][1]["x-session"] == "mine" and not [a for a in app.asked if a[0] == "/suite.json"]
    asked = page.evaluate("asks")
    page.keyboard.press("Escape")
    show(page)
    assert page.evaluate("asks") == asked + 1, "and it is asked again when the menu opens"
    app.paths["/page.js"] = (200, {"content-type": "text/javascript"}, ("document.querySelector('#sw').read = () => fetch('/own.json').then((r) => r.json());" + PAGE_JS).encode(), 0.0)
    app.put("/", PAGE.format(lang="en", body=HEAD.replace("{more}", 'here="airgpt"').replace("{kids}", "")).replace('<script src="/netie-bar.js" defer></script><script src="/page.js" defer></script>', '<script src="/page.js" defer></script><script src="/netie-bar.js" defer></script>'), kind="text/html")
    early = open_(app.base + "/")
    show(early)
    assert len(rows(early)) == 4 and not early.errors, "told before the element was ready"


def test_a_list_from_somewhere_else_is_not_even_asked_for(open_: Any, app: App) -> None:
    other = App()
    try:
        other.put("/suite.json", {"apps": FULL}, access_control_allow_origin="*")
        page = open_(app.page(f'here="dms" src="{other.base}/suite.json"'), wait=None)
        page.wait_for_timeout(200)
        assert other.asked == [] and not page.is_visible("#sw >> button.open") and page.evaluate("bad") == []
    finally:
        other.close()


def test_the_tile_does_not_jump_in_on_the_next_page(app: App, open_: Any) -> None:
    page = open_()
    left = page.evaluate("document.querySelector('h1').getBoundingClientRect().left")
    assert left > 60
    app.put("/suite.json", {"apps": FULL}, wait=1.5)
    page.goto(app.base + "/", wait_until="domcontentloaded")
    assert page.evaluate("document.querySelector('h1').getBoundingClientRect().left") == left, "the tile stands there before the list has come"
    page.click("#sw >> button.open")
    page.wait_for_selector("#sw >> .bone")
    page.wait_for_selector("#sw >> .row")
    assert on(page) == "dms" and len(rows(page)) == 4
    app.put("/suite.json", {"apps": FULL[:1]})
    page.goto(app.base + "/")
    page.wait_for_selector("#sw >> button.open", state="hidden")
    page.goto(app.base + "/", wait_until="domcontentloaded")
    assert page.evaluate("localStorage.getItem('netie:switch')") is None


def test_the_list_is_asked_again_when_it_opens(app: App, open_: Any) -> None:
    page = open_()
    app.put("/suite.json", {"apps": [{**FULL[0], "needs": 0}, FULL[1], {**FULL[3], "up": True}]})
    show(page)
    page.wait_for_function("() => document.querySelector('#sw').shadowRoot.querySelectorAll('.row').length === 3")
    assert [r["text"] for r in rows(page)] == ["Crew", "DMS", "Deck Studio"] and on(page) == "dms", "the keyboard stays where it was"
    app.put("/suite.json", "", status=500)
    page.keyboard.press("Escape")
    show(page)
    page.wait_for_timeout(200)
    assert len(rows(page)) == 3, "an app that is starting again does not empty the menu"


def test_the_page_is_told_when_the_list_came_and_when_it_changed(app: App, open_: Any) -> None:
    """For a page that draws something of its own from ``el.apps`` or ``el.jobAddress``, like a button for Crew."""
    page = open_()
    page.evaluate("""() => { window.heard = []; const el = document.createElement('netie-switch'); el.id = 'late'; el.setAttribute('here', 'dms'); el.setAttribute('src', '/suite.json');
      for (const where of [el, document]) where.addEventListener('change', () => heard.push(where === el ? el.apps.length : 'the page')); document.body.append(el); }""")
    page.wait_for_function("() => heard.length === 1")
    again = "() => document.querySelector('#late').refresh()"
    page.evaluate(again)
    app.put("/suite.json", "", status=500)
    page.evaluate(again)
    assert page.evaluate("heard") == [4], "once for a list, not for each look, and only on the element itself"
    app.put("/suite.json", {"apps": FULL[1:]})
    page.evaluate(again)
    assert page.evaluate("heard") == [4, 3] and page.evaluate("document.querySelector('#late').jobAddress('Do it')") == ""


# -- a list that wants to hurt -------------------------------------------------------------------

MARKUP = '<img src=x onerror="window.pwned=1"><script>window.pwned=1</script>'


def test_a_hostile_list_shows_nothing_bad(app: App, open_: Any) -> None:
    app.put(
        "/suite.json",
        json.dumps(
            {
                "here": MARKUP,
                "apps": [
                    {"id": "crew", "name": MARKUP, "url": "https://good.example/app", "about": MARKUP, "needs": 1e99, "up": "no"},
                    {"id": "dms", "name": "D\u202eSM\u0000\n\n   " + "x" * 9000, "url": "https://dms.example/", "needs": -4},
                    {"id": "airgpt", "url": "javascript:window.pwned=1"},
                    {"id": "deck", "url": "https://owner:secret@deck.example/"},
                    {"id": "meet", "url": "https://meet.example/?token=abc"},
                    {"id": "track", "url": "https://track.example\\@evil.example/"},
                    {"id": "vault", "url": "//evil.example/"},
                    {"id": "__proto__", "url": "https://evil.example/"},
                    {"id": "constructor", "url": "https://evil.example/"},
                    {"id": "bank", "name": "Bank", "url": "https://evil.example/"},
                    {"id": "crew", "name": "Second", "url": "https://evil.example/"},
                    {"id": "airgpt", "url": " https://evil.example/"},
                    {"id": "airgpt", "url": "data:text/html,<script>top.pwned=1</script>"},
                    {"id": "airgpt", "url": "https://air.example/#token"},
                    {"id": "airgpt", "name": {"a": 1}, "about": ["x"], "url": "https://air.example:8765/", "needs": "7", "up": 0},
                ],
            }
        ),
    )
    page = open_()
    show(page)
    got = rows(page)
    assert [(r["id"], r["href"]) for r in got] == [("crew", "https://good.example/app"), ("dms", None), ("airgpt", "https://air.example:8765/")]
    assert got[0]["name"] == MARKUP[:40] and got[1]["name"] == "D SM " + "x" * 35 and got[2]["text"] == "AirGPT"
    assert page.evaluate("window.pwned") == 0 and page.evaluate("bad") == []
    assert page.evaluate("document.querySelector('#sw').shadowRoot.querySelectorAll('img, script, iframe').length") == 0
    box, widest = page.locator("#sw >> .menu").bounding_box(), page.evaluate("Math.max(...[...document.querySelector('#sw').shadowRoot.querySelectorAll('.what')].map((e) => e.getBoundingClientRect().right))")
    assert box["width"] <= 270 and widest <= box["x"] + box["width"], "a long name ends in dots"


def test_the_same_machine_by_another_name(app: App, open_: Any) -> None:
    """The list has the tailnet name. Somebody who came in by the number goes on by the number, on this machine only."""
    app.put("/suite.json", {"apps": [
        {"id": "dms", "url": "https://nas.example:8090/"}, {"id": "crew", "url": "https://nas.example:8806/app"},
        {"id": "deck", "url": "https://nas.example/deck/"}, {"id": "airgpt", "url": "https://other.example:8765/"},
    ]})
    page = open_()
    show(page)
    assert [r["href"] for r in rows(page)] == [None, "http://127.0.0.1:8806/app", "http://127.0.0.1/deck/", "https://other.example:8765/"]
    page = open_(app.page('here="airgpt" src="/suite.json"'))
    show(page)
    assert [r["href"] for r in rows(page)][:2] == ["https://nas.example:8090/", "https://nas.example:8806/app"], "this app is on another machine: nothing is guessed"


# -- work for Crew ----------------------------------------------------------------------------------


def test_the_address_that_gives_work_to_crew(app: App, open_: Any) -> None:
    """``jobAddress`` only makes an address. What it says back is what Crew accepts: the front of an app of the list."""
    app.put("/suite.json", {"apps": [{"id": "dms", "name": "DMS", "url": "http://nas.example:8090/"}, {"id": "crew", "url": "http://nas.example:8806/app"}]})
    page = open_()
    page.evaluate("history.replaceState(null, '', '/spaces/3?token=abc#row')")
    ask = "(a) => { const to = document.querySelector('#sw').jobAddress(...a); const at = to && new URL(to), q = at && new URLSearchParams(at.hash.split('?')[1]); return at && [at.origin + at.pathname + at.hash.split('?')[0], ...['new', 'from', 'ref'].map((k) => q.get(k))]; }"
    here = app.base
    crew = "http://127.0.0.1:8806/app#/jobs"
    assert page.evaluate(ask, ["Order 40 tins & \u6e05\u5355 + 100% #1?\nnow"]) == [crew, "Order 40 tins & \u6e05\u5355 + 100% #1?\nnow", "dms", "http://127.0.0.1:8090/spaces/3#row"], "without what stands behind ?: a session could be in it"
    assert page.evaluate(ask, ["x", "/spaces/3?answer=12"])[3] == "http://127.0.0.1:8090/spaces/3?answer=12", "unless the app gives it"
    assert page.evaluate(ask, ["\U0001f9f1" * 5000])[1] == "\U0001f9f1" * 4000, "cut at 4,000 signs, never through one"
    assert page.evaluate(ask, ["   \n "]) == "" and page.evaluate("document.querySelector('#sw').jobAddress()") == "", "nothing to give"
    app.put("/suite.json", {"apps": [{"id": "dms", "url": "http://nas.example:8090/"}, {"id": "crew", "url": "https://other.example:8806/app"}]})
    page.evaluate("document.querySelector('#sw').refresh()")
    assert page.evaluate(ask, ["x"]) == ["https://other.example:8806/app#/jobs", "x", "dms", "http://nas.example:8090/spaces/3#row"], "Crew on another machine knows this app by the name in the list"
    assert page.evaluate("document.querySelector('#sw').apps.map((a) => a.id + ' ' + a.url)") == ["dms http://127.0.0.1:8090/", "crew https://other.example:8806/app"]
    page.evaluate("document.querySelector('#sw').apps[1].url = 'javascript:1'")
    assert page.evaluate(ask, ["x"])[0] == "https://other.example:8806/app#/jobs", "what is handed out is a copy"
    app.put("/suite.json", {"apps": [{"id": "dms", "url": "http://nas.example:8090/"}, {"id": "meet", "url": "https://other.example:8806/"}]})
    page.evaluate("document.querySelector('#sw').refresh()")
    assert page.evaluate(ask, ["x"]) == "", "no Crew, no address"
    assert here and not page.errors


# -- it touches nothing, and nothing touches it ----------------------------------------------------

ROUGH = "* { letter-spacing: .3em !important; line-height: 3 !important; text-transform: uppercase; } :root { font-size: 40px; --nb-ink: red; } a, button, span, svg, p, div { display: block; padding: 20px; margin: 9px; border: 5px solid red; background: gold; color: red; fill: red; opacity: .4; } netie-switch { font: italic 30px serif; color: red; }"
LOOKS = """() => { const root = document.querySelector('#sw').shadowRoot, keys = ['color', 'backgroundColor', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'textTransform', 'padding', 'margin', 'border', 'opacity', 'height', 'width', 'fill', 'display'];
  return [...root.querySelectorAll('.root, .root *')].map((e) => { const c = getComputedStyle(e); return e.tagName + '.' + (e.getAttribute('class') || '') + ' ' + keys.map((k) => c[k]).join('|'); }); }"""


def test_a_rough_page_does_not_reach_it(app: App, open_: Any) -> None:
    plain = open_()
    show(plain)
    want = plain.evaluate(LOOKS)
    app.put("/page.css", PAGE_CSS + ROUGH, kind="text/css")
    rough = open_()
    show(rough)
    got = rough.evaluate(LOOKS)
    assert len(got) > 30
    assert [(a, b) for a, b in zip(want, got, strict=True) if a != b] == []


def test_it_changes_nothing_of_the_page(app: App, open_: Any) -> None:
    styles = "() => [...document.querySelectorAll('html, body, main, main *, h1')].map((e) => { const c = getComputedStyle(e); return [...c].map((k) => k + c.getPropertyValue(k)).join(); })"
    page = open_()
    show(page)
    with_it = page.evaluate(styles)
    app.put("/netie-bar.js", "", kind="text/javascript")
    without = open_(app.page('here="dms" src="/suite.json" hidden'), wait=None).evaluate(styles)
    assert with_it == without
    assert page.evaluate("Object.keys(window).filter((k) => /netie|nb_/i.test(k))") == [], "no name of its own on the window"


def test_in_a_tight_row_it_draws_nothing_outside_itself(app: App, open_: Any) -> None:
    """A phone's top bar with a lot in it: the tile stays whole, and no arrow lies on the field beside it."""
    row = '<header id="row"><netie-switch id="sw" here="dms" src="/suite.json" name="DMS"></netie-switch><p id="field">Space</p></header>'
    for wide in (126, 136, 150, 160):
        app.put("/page.css", PAGE_CSS + f"#row {{ display: flex; gap: 8px; width: {wide}px; }} #field {{ flex: none; width: 90px; height: 40px; margin: 0; }}", kind="text/css")
        page = open_(app.page(body=row))
        tile, field = page.locator("#sw >> .tile").bounding_box(), page.locator("#field").bounding_box()
        assert tile["width"] == 28 and tile["x"] + 28 <= field["x"], wide
        beside = {**field, "x": field["x"] - 4}
        with_it = page.screenshot(clip=beside)
        page.evaluate("document.querySelector('#sw').style.visibility = 'hidden'")
        assert page.screenshot(clip=beside) == with_it, f"something of it lies on the field at {wide}"
    app.put("/page.css", PAGE_CSS + "#sw::part(arrow), #sw::part(name) { display: none; }", kind="text/css")
    page = open_()
    assert round(page.locator("#sw >> button.open").bounding_box()["width"]) == 28, "an app may leave out the words and the arrow"
    assert page.locator("#sw >> button.open").get_attribute("aria-label") == "DMS, Netie apps, 3 need you"


def test_it_hides_with_what_it_stands_in(app: App, open_: Any) -> None:
    page = open_()
    page.evaluate("document.querySelector('#top').style.visibility = 'hidden'")
    assert not page.is_visible("#sw >> button.open")
    page.evaluate("document.querySelector('#top').style.visibility = ''")
    page.evaluate("document.querySelector('#sw').hidden = true")
    assert not page.is_visible("#sw >> button.open")
