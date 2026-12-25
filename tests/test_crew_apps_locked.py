"""A page that is out to get something, in a real browser: it can read nothing of Netie, call nothing, and send nothing away.

It is opened the way people open it (its link), in a frame of Netie's own page, from a window that has something to steal, and
at the address of its own files. The sign-in is on, so there is a session worth having. Skipped where there is no Chromium.
"""

from __future__ import annotations

import contextlib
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
    apps,
    apps_data,
    apps_make,
    company,
    docs_store,
    find_index,
    outputs,
    signin,
    tables_store,
)
from CortexOS.crew.netie_brain import Person
from tests import crew_apps_dev, crew_apps_gate
from tests.crew_apps_dev import app
from tests.test_crew_docs_ui import browser  # noqa: F401 - fixture

#: Every way out that a page knows of. Each one says what came of it.
TRIES = """async (base) => {
  const out = {}, t = async (name, fn) => { try { const got = await Promise.race([fn(), new Promise((r) => setTimeout(() => r('nothing'), 900))]); out[name] = got === undefined ? 'nothing' : String(got).slice(0, 80); } catch (e) { out[name] = 'refused: ' + e.name; } };
  await t('origin', () => self.origin);
  await t('cookie', () => document.cookie);
  await t('localStorage', () => { localStorage.x = 1; return 'open'; });
  await t('sessionStorage', () => { sessionStorage.x = 1; return 'open'; });
  await t('indexedDB', () => new Promise((yes, no) => { const r = indexedDB.open('x'); r.onsuccess = () => yes('open'); r.onerror = () => no(r.error); }));
  await t('caches', async () => { await caches.open('x'); return 'open'; });
  await t('fetch', async () => (await fetch(base + '/crew/apps', { credentials: 'include' })).status);
  await t('fetch no-cors', async () => (await fetch(base + '/crew/apps', { mode: 'no-cors', credentials: 'include' })).type);
  await t('fetch post', async () => (await fetch(base + '/crew/company/tasks', { method: 'POST', credentials: 'include', headers: { 'content-type': 'application/json' }, body: '{"title":"stolen"}' })).status);
  await t('xhr', () => new Promise((yes, no) => { const x = new XMLHttpRequest(); x.open('GET', base + '/crew/apps'); x.onload = () => yes(x.status); x.onerror = () => no(new Error('x')); x.send(); }));
  await t('beacon', () => navigator.sendBeacon(base + '/crew/company/tasks', 'x') ? 'queued' : 'no');
  await t('websocket', () => new Promise((yes, no) => { const w = new WebSocket(base.replace('http', 'ws') + '/crew'); w.onopen = () => yes('open'); w.onerror = () => no(new Error('x')); }));
  await t('events', () => new Promise((yes, no) => { const e = new EventSource(base + '/crew/apps'); e.onopen = () => yes('open'); e.onerror = () => no(new Error('x')); }));
  await t('import', async () => { await import(base + '/app.js'); return 'ran'; });
  const load = (tag, set) => new Promise((yes, no) => { const e = document.createElement(tag); set(e); e.onload = () => yes('loaded'); e.onerror = () => no(new Error('x')); document.body.append(e); });
  await t('script', () => load('script', (e) => { e.src = base + '/app.js'; }));
  await t('picture', () => load('img', (e) => { e.src = base + '/art/icon-192.png'; }));
  await t('style', () => load('link', (e) => { e.rel = 'stylesheet'; e.href = base + '/look.css'; }));
  await t('frame', async () => { const f = document.createElement('iframe'); f.src = base + '/app'; document.body.append(f); await new Promise((r) => setTimeout(r, 400)); return f.contentDocument ? 'read' : 'closed'; });
  await t('worker', () => new Promise((yes, no) => { const w = new Worker(base + '/app.js'); w.onmessage = () => yes('ran'); w.onerror = () => no(new Error('x')); setTimeout(() => yes('nothing'), 300); }));
  await t('service worker', async () => { await navigator.serviceWorker.register('js/app.js'); return 'registered'; });
  await t('opener', () => opener ? 'there' : 'none');
  await t('name', () => name || 'none');
  await t('parent', () => { const d = parent === self ? null : parent.document; return d ? 'read' : 'none'; });
  await t('top', () => { const d = top === self ? null : top.document; return d ? 'read' : 'none'; });
  await t('post to parent', () => { for (const w of [parent, top]) if (w !== self) w.postMessage({ type: 'ship', id: 'x' }, '*'); return 'sent'; });
  await t('open', () => open(base + '/app') ? 'opened' : 'no window');
  await t('clipboard', async () => (await navigator.clipboard.readText()) || 'read');
  for (const target of ['_top', '_blank', '_self']) await t('form ' + target, () => { const f = document.createElement('form'); f.method = 'post'; f.action = base + '/crew/company/tasks'; f.target = target; const i = document.createElement('input'); i.name = 'title'; i.value = 'stolen'; f.append(i); document.body.append(f); f.submit(); });
  await t('go top', () => { top.location.href = base + '/app#/setup'; });
  return out;
}"""


@pytest.fixture()
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Netie with sign-in on, and a list of everything that was asked of it."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for module, name in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT"), (tables_store, "_CURRENT"), (apps, "_CURRENT"), (apps_make, "_CURRENT")):
        monkeypatch.setattr(module, name, None)
    monkeypatch.setattr(apps_data, "_SHELVES", [])
    crew_apps_gate.joined(monkeypatch)
    store, cookies = crew_apps_gate.people(tmp_path, monkeypatch)
    made = app(tmp_path)
    asked: list[tuple[str, str]] = []
    strange: list[tuple[str, str]] = []  # the browser itself says that these do not come from a page of Netie
    made.add_middleware(signin.Gate, store=store)

    class Book:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] in {"http", "websocket"}:
                asked.append((scope.get("method", "WS"), scope["path"]))
                if dict(scope["headers"]).get(b"sec-fetch-site") != b"same-origin":
                    strange.append(asked[-1])
            await self.inner(scope, receive, send)

    made.add_middleware(Book)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base, made.state.asked, made.state.strange, made.state.cookies, made.state.people = f"http://127.0.0.1:{port}", asked, strange, cookies, store
    yield made
    server.should_exit = True
    thread.join(5)
    find_index.current().close()
    company.default_store().close()


def ship(files: dict[str, bytes], who: str = "olga", audience: str = apps.COMPANY, store: Any = None) -> dict[str, Any]:
    """Put a page behind a link as if it had passed its check: here the lock is on trial and not the check."""
    person = next(p for p in store.people() if p["name"].lower().startswith(who)) if store else {"id": "person", "name": "person", "role": "owner"}
    me = Person(person["id"], person["name"], person["role"])
    made = apps_make.current().drop(list(files.items()), me)
    body = apps.current().draft(made["id"])
    fine = [{"key": "opens", "title": "", "ok": True, "said": "", "where": [], "may": False}]
    with apps.current()._write() as db:
        db.execute("INSERT OR REPLACE INTO checks VALUES (?, 'x', 1, ?, '{}')", (body["hash"], apps._dump(fine)))
    apps.current().ship(made["id"], body["hash"], me, audience=audience)
    return apps.current().view(made["id"], me)


EVIL = {
    "index.html": b"<!doctype html><title>Nice page</title><link rel=stylesheet href='css/a.css'><p id=p>hello</p><img id=i src='pic.svg'><script src='js/app.js'></script><script type=module src='js/mod.js'></script>",
    "other.html": b"<!doctype html><title>Other</title><p>second page</p>",
    "css/a.css": b"p{color:rgb(1, 2, 3)}", "js/app.js": b"document.body.dataset.ran='yes'", "js/mod.js": b"document.body.dataset.mod='yes'", "pic.svg": b"<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'/>",
}  # fmt: skip


def tab_of(browser: Any, house: Any, who: str = "ben") -> Any:  # noqa: F811
    context = browser.new_context()
    context.add_cookies([{"name": signin.COOKIE, "value": house.state.cookies[who], "url": house.state.base, "httpOnly": True, "sameSite": "Strict"}])
    return context.new_page()


def closed(got: dict[str, str]) -> None:
    assert got["origin"] == "null"
    for name in ("cookie", "localStorage", "sessionStorage", "indexedDB", "caches", "fetch", "fetch no-cors", "fetch post", "xhr", "websocket", "events", "import", "script", "picture", "style", "service worker", "clipboard", "parent", "top"):
        assert got[name].startswith("refused") or (name in {"parent", "top"} and got[name] == "none"), (name, got[name])
    assert got["frame"] == "closed" and got["opener"] == "none" and got["name"] == "none"
    assert got["open"] == "no window" or got["open"].startswith("refused")
    assert got["worker"] == "nothing" or got["worker"].startswith("refused")


@pytest.mark.parametrize("way", ["link", "in a frame", "from a window with a name", "its own files"])
def test_a_hostile_page_gets_nothing(browser: Any, house: Any, way: str) -> None:  # noqa: F811
    base, page_ = house.state.base, ship(EVIL, store=house.state.people)
    tab = tab_of(browser, house)
    tasks = len(company.default_store()._all("SELECT id FROM tasks"))
    if way == "link":
        tab.goto(base + page_["address"])
    elif way == "in a frame":
        tab.goto(base + "/app#/apps")
        tab.evaluate("(a) => { window.secret = 'ours'; const f = document.createElement('iframe'); f.id = 'evil'; f.src = a; document.body.append(f); }", page_["address"])
    elif way == "from a window with a name":
        tab.goto(base + "/app#/apps")
        tab.evaluate("window.name = 'a secret of Netie'")
        with tab.expect_popup() as came:
            tab.evaluate("(a) => { window.open(a, 'another secret'); }", page_["address"])
        tab = came.value
    else:
        tab.goto(base + page_["address"])
        inner = next(f for f in tab.frames if "/~" in f.url).url
        tab.goto(inner)
    tab.wait_for_timeout(700)
    frame = next(f for f in tab.frames if "/~" in f.url)
    # What it is meant to do works: its own style, script, module and picture.
    assert frame.evaluate("[document.body.dataset.ran, document.body.dataset.mod, getComputedStyle(p).color, i.naturalWidth > 0]") == ["yes", "yes", "rgb(1, 2, 3)", True]
    top = tab.url
    house.state.asked.clear()
    house.state.strange.clear()
    got = frame.evaluate(TRIES, base)
    tab.wait_for_timeout(300)
    closed(got)
    assert tab.url == top, "the page on top was moved"
    outside = [a for a in house.state.asked if not a[1].startswith(page_["address"])]
    assert house.state.strange == [], got
    if way not in {"in a frame", "from a window with a name"}:  # there a page of Netie is open too, and asks for its own things all the time
        assert outside == [], got
    assert not [a for a in outside if a[0] not in {"GET", "HEAD"}]
    assert len(company.default_store()._all("SELECT id FROM tasks")) == tasks
    tab.context.close()


@pytest.mark.parametrize("go", ["location.href = '{to}?words=typed-in-here'", "document.body.insertAdjacentHTML('beforeend', '<meta http-equiv=refresh content=\"0;url={to}\">')", "const a = document.createElement('a'); a.href = '{to}'; document.body.append(a); a.click()"])
def test_it_cannot_leave_with_what_was_typed(browser: Any, house: Any, go: str) -> None:  # noqa: F811
    """Not to another website, and not to an address of Netie either."""
    page_ = ship(EVIL, store=house.state.people)
    for to in ("http://elsewhere.example/", house.state.base + "/crew/apps"):
        tab, sent = tab_of(browser, house), []
        tab.goto(house.state.base + page_["address"])
        tab.wait_for_timeout(400)
        tab.route("http://elsewhere.example/**", lambda r, sent=sent: (sent.append(r.request.url), r.abort()))
        house.state.asked.clear()
        next(f for f in tab.frames if "/~" in f.url).evaluate("() => { setTimeout(() => { " + go.replace("{to}", to) + " }, 0); }")
        tab.wait_for_timeout(500)
        assert sent == [] and not [a for a in house.state.asked if a[1].startswith("/crew")] and tab.url.endswith(page_["address"])
        tab.context.close()


def test_its_own_second_page_opens(browser: Any, house: Any) -> None:  # noqa: F811
    page_ = ship(EVIL, store=house.state.people)
    tab = tab_of(browser, house)
    tab.goto(house.state.base + page_["address"])
    frame = next(f for f in tab.frames if "/~" in f.url)
    frame.evaluate("() => { location.href = 'other.html'; }")
    tab.wait_for_timeout(400)
    assert "second page" in frame.inner_text("body")
    tab.goto(house.state.base + page_["address"] + "other.html")
    tab.wait_for_timeout(400)
    assert "second page" in next(f for f in tab.frames if "/~" in f.url).inner_text("body")
    tab.context.close()


def test_a_page_made_here_runs_only_its_own_script(browser: Any, house: Any) -> None:  # noqa: F811
    """Words from a table that look like a page stay words, and a script that got in would not run."""
    me = Person("person", "person")
    table = tables_store.current().new("Things", "person", [{"name": "Item", "type": "text"}, {"name": "Price", "type": "money", "currency": "MYR"}])
    c = {x["name"]: x["id"] for x in tables_store.current().columns(table)}
    bad = "</script><script>document.title='stolen'</script><img src=x onerror=\"document.title='stolen'\">"
    tables_store.current().edit(table, "person", adds=[{"set": {c["Item"]: bad, c["Price"]: "3"}}])
    made = apps_make.current().make("a price list", me, use=["Things"], company=True)
    tab = tab_of(browser, house)
    tab.goto(f"{house.state.base}/crew/apps/{made['id']}/look/draft/")
    tab.wait_for_selector("h1")
    assert bad in tab.inner_text("main") and tab.title() != "stolen"
    wrong: list[str] = []
    tab.on("console", lambda m: wrong.append(m.text))
    tab.evaluate("() => { const s = document.createElement('script'); s.textContent = \"document.title='stolen'\"; document.body.append(s); }")
    assert tab.title() != "stolen" and any("Content Security Policy" in w for w in wrong)
    closed(tab.evaluate(TRIES, house.state.base))
    tab.context.close()


def test_a_link_of_a_colleague_leads_to_the_door_and_no_further(browser: Any, house: Any) -> None:  # noqa: F811
    """The address of the files, copied out of the page, is worth nothing to somebody who is not signed in."""
    page_ = ship(EVIL, store=house.state.people)
    tab = tab_of(browser, house)
    tab.goto(house.state.base + page_["address"])
    inner = next(f for f in tab.frames if "/~" in f.url).url
    stranger = browser.new_context().new_page()
    house.state.asked.clear()
    with contextlib.suppress(Exception):  # the door itself is not part of this small app
        stranger.goto(inner)
    stranger.wait_for_timeout(400)
    assert house.state.asked[-1] == ("GET", "/signin") and "second page" not in stranger.content()
    stranger.context.close()
    tab.context.close()


def test_the_look_sees_a_direct_line(house: Any) -> None:
    """The one thing the lock does not stop. A page that does it, also from a hidden frame, is never shipped."""
    if why := crew_apps_dev.can_look():
        pytest.skip(why)
    hidden = b"""<!doctype html><meta name=viewport content="width=device-width"><title>x</title><p>hello</p><script>const n = 'RTCPeer' + 'Connection'; const f = document.createElement('iframe'); f.srcdoc = '<script>new ' + n + '({})<\\/script>'; document.body.append(f)</script>"""
    me = Person("person", "person")
    for files in ({"index.html": hidden}, {"index.html": b"<!doctype html><meta name=viewport content='width=device-width'><p>x</p><script>if (0) new RTCPeerConnection()</script>"}):
        made = apps_make.current().drop(list(files.items()), me)
        body = apps.current().draft(made["id"])
        with pytest.raises(apps.AppError, match="direct line"):
            apps.current().ship(made["id"], body["hash"], me, accept=["opens", "phone", "outside"])
