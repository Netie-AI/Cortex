"""Messages and Home in a real browser (playwright), against the real server with a scripted model."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_bots_fake import Office, busy_office, wire
from tests.crew_netie_fake import World, call, fill
from tests.test_crew_plan_ui import _until
from tests.test_crew_shell import browser  # noqa: F401  the same headless Chrome

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
HOSTILE = "<img src=x onerror=\"window.broken=1\"><script>window.broken=1</script>"
SLOW = "window.f0 = window.fetch; window.fetch = async (u, o) => { if (o && o.method === 'POST') await new Promise((k) => setTimeout(k, 1500)); return f0(u, o); }"


@pytest.fixture(scope="module")
def office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Office, str]]:
    httpx, uvicorn = pytest.importorskip("httpx"), pytest.importorskip("uvicorn")
    w = World(tmp_path_factory.mktemp("office") / "data", people=True, start="2026-11-27")
    wire(w.app)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
    run = threading.Thread(target=server.run, daemon=True)
    run.start()
    w.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False)
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    fill(w)
    o = busy_office(w)
    w.model.room = []
    yield o, f"http://127.0.0.1:{port}"
    server.should_exit = True
    run.join(10)
    w.close()


@pytest.fixture()
def tab(browser: Any, office: tuple[Office, str]) -> Iterator[Any]:  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, reduced_motion="reduce")
    page = ctx.new_page()
    page.faults = []
    page.on("pageerror", lambda e: page.faults.append(str(e)))
    yield page
    assert page.faults == []
    ctx.close()


def go(tab: Any, office: tuple[Office, str], to: str, wait: str) -> None:
    tab.goto(f"{office[1]}/app#/{to}")
    tab.reload()
    tab.wait_for_selector(wait)


def test_a_message_is_on_screen_before_the_server_has_it(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    go(tab, office, "messages/" + o.ids["Marketing"], ".ms-you")
    n = tab.locator(".ms-you").count()
    o.w.model.room, o.w.model.slow = ["Here it is."], 0.3
    tab.evaluate(SLOW)
    tab.fill(".ms-write textarea", "One more for Saturday")
    at = time.time()
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ms-you.is-sending >> text=One more for Saturday")
    assert time.time() - at < 1.2 and tab.input_value(".ms-write textarea") == ""
    assert "Reading it" in tab.inner_text(".ms-live") and tab.is_visible(".say-halt")  # and it can be stopped from the first moment
    tab.wait_for_selector(".ms-said >> text=Here it is.")
    assert tab.locator(".ms-you").count() == n + 1 and tab.locator(".is-sending, .is-sent").count() == 0  # once, not twice
    o.w.model.slow = 0


def test_a_message_that_did_not_go_says_so_and_can_be_tried_again(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    go(tab, office, "messages/" + o.ids["Marketing"], ".ms-you")
    n = tab.locator(".ms-you").count()
    tab.evaluate("window.f0 = window.fetch; window.fetch = async (u, o) => o && o.method === 'POST' && /messages$/.test(u) ? new Response('{\"detail\": \"The disk is full.\"}', { status: 507, headers: { 'content-type': 'application/json' } }) : f0(u, o)")
    tab.fill(".ms-write textarea", "And Sunday")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ms-you.is-failed >> text=Not sent. The disk is full.")
    tab.evaluate("window.fetch = f0")
    o.w.model.room = ["Sunday too."]
    tab.click(".is-failed >> text=Try again")
    tab.wait_for_selector(".ms-said >> text=Sunday too.")
    assert tab.locator(".ms-you").count() == n + 1 and tab.locator(".is-failed").count() == 0


def test_netie_is_working_at_once_and_its_steps_show_as_they_finish(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    go(tab, office, "messages/netie", ".nt-write textarea")
    o.w.model.room, o.w.model.slow = [call("netie_recall", about="bolts"), call("business_figures"), "Bolts first."], 0.7
    tab.evaluate(SLOW)
    tab.fill(".nt-write textarea", "Netie, what is short?")
    at = time.time()
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".nt-m.is-sending")
    assert time.time() - at < 1.2 and "Netie is reading it" in tab.inner_text(".nt-doing")
    tab.wait_for_selector(".nt-doing .say-now__n >> text=1 step")  # one line, with the steps behind it
    tab.click(".nt-doing .say-now")
    tab.wait_for_selector(".nt-doing .ms-did >> text=Looked in what it knows")
    tab.wait_for_selector(".nt-m--netie >> text=Bolts first.")
    assert tab.locator(".nt-doing").count() == 0 and tab.locator(".nt-m--me >> text=what is short?").count() == 1
    o.w.model.slow = 0


def test_a_draft_that_comes_while_home_is_drawn_is_not_lost(tab: Any, office: tuple[Office, str]) -> None:
    # The page goes in through Look.go, once it is put together. What Netie has ready comes in just then, and only then.
    tab.add_init_script("""addEventListener('DOMContentLoaded', () => { const real = Look.ready, go = Look.go; let cards = null, done = false; const late = (list) => { cards = list; };
      late.items = real.items; Look.ready = late; Look.go = (...x) => { if (done) return go(...x); done = true;
        return new Promise((k) => { const wait = () => cards ? k() : setTimeout(wait, 50); wait(); }).then(() => { real(cards); return go(...x); }); }; });""")
    go(tab, office, "today", ".home__q")
    tab.wait_for_selector(".q__g >> text=Ready to send", timeout=8000)


def test_the_number_beside_home_is_the_same_on_every_page(tab: Any, office: tuple[Office, str]) -> None:
    go(tab, office, "today", ".q__g >> text=Ready to send")
    here = tab.locator(".q__b").count()
    go(tab, office, "customers", "#page .page--customers")
    _until(tab, f"document.querySelector('#railToday').textContent === '{here}'")


def all_there(tab: Any) -> None:
    """What waits comes in from several parts, one after the other. A count means something when it has stood for a while."""
    tab.wait_for_selector(".q__g >> text=Ready to send")
    tab.wait_for_function("() => { const n = document.querySelectorAll('.q__b').length, t = performance.now(); if (window.qN !== n) { window.qN = n; window.qT = t; } return t - window.qT > 900; }")


def test_home_walks_does_and_takes_back(tab: Any, office: tuple[Office, str]) -> None:
    go(tab, office, "today", ".home__q")
    all_there(tab)
    rows = tab.locator(".q__b").count()
    names = tab.locator(".q__b b").all_inner_texts()
    at = names.index("Send Bayu Resort the revised quote")
    for _ in range(at):
        tab.keyboard.press("j")
    assert tab.inner_text(".pre h2") == "Send Bayu Resort the revised quote"
    tab.keyboard.press("e")
    tab.wait_for_function("n => document.querySelectorAll('.q__b').length === n", arg=rows - 1)
    assert office[0].w.ask("GET", "/company/tasks?q=Bayu")["items"][0]["status"] == "done"
    tab.keyboard.press("z")
    tab.wait_for_function("n => document.querySelectorAll('.q__b').length === n", arg=rows)
    assert office[0].w.ask("GET", "/company/tasks?q=Bayu")["items"][0]["status"] == "todo"
    # A deal is not finished by a key: it is put away for today, and says that it still waits.
    tab.click(".q__b >> text=Send three colour samples")
    tab.keyboard.press("e")
    tab.wait_for_selector("#said >> text=Hidden until tomorrow")
    tab.wait_for_function("n => document.querySelectorAll('.q__b').length === n", arg=rows - 1)
    tab.reload()
    all_there(tab)
    tab.wait_for_selector(".home__hid >> text=1 thing hidden until tomorrow")
    tab.wait_for_function("n => document.querySelectorAll('.q__b').length === n", arg=rows - 1)
    tab.click(".home__hid >> text=Show")
    tab.wait_for_function("n => document.querySelectorAll('.q__b').length === n", arg=rows)


def test_a_question_is_pressed_on_home_and_the_approval_stays(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    go(tab, office, "today", ".pre .choice")
    assert tab.locator(".pre .ask-y").count() == 0  # a question never looks like an approval
    tab.click(".q__b >> text=wants to do this on your computer")
    tab.wait_for_selector(".pre .ask-y >> text=Allow these 3 steps")
    assert tab.locator(".pre .choice").count() == 0 and "Follow up 23 December" in tab.inner_text(".pre .ask-y")
    tab.click(".q__b >> text=Sinar Jaya says")
    tab.wait_for_selector(".pre .choice")
    o.w.model.room = ["I left them out."]
    tab.keyboard.press("1")
    tab.wait_for_function("() => !document.querySelector('.q').innerText.includes('Sinar Jaya says')")
    assert len(o.w.crew.store.pending_confirms(o.ids["Sales"])) == 1
    go(tab, office, "messages/" + o.ids["Accounts"], ".ask-q[data-state=answered]")
    assert "chose Leave them out today" in tab.inner_text(".ask-q")
    tab.wait_for_selector(".ms-said >> text=I left them out.")


def test_a_new_helper_from_a_sentence_waits_for_a_yes(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    go(tab, office, "messages/netie", ".ms-list")
    before = len(o.w.ask("GET", "/bots"))
    tab.click('.ms-who [aria-label="New helper"]')
    tab.fill(".hire textarea", "Tell me every Monday at 8am which deliveries are late")
    tab.click("text=Show me who that would be")
    tab.wait_for_selector(".hire__two")
    assert tab.input_value(".hire__two input >> nth=0") == "Operations 2" and len(o.w.ask("GET", "/bots")) == before
    assert "Mondays at 08:00" in tab.inner_text(".hire")
    tab.click("text=Yes, add this helper")
    tab.wait_for_selector(".ms-hello h3 >> text=Operations 2")
    made = next(b for b in o.w.ask("GET", "/bots") if b["name"] == "Operations 2")
    routines = o.w.ask("GET", f"/bots/{made['id']}/routines")
    assert [r["enabled"] for r in routines] == [True, False]  # the person's own, and the ready-made one
    o.w.ask("DELETE", f"/bots/{made['id']}")


def test_what_to_ask_comes_from_the_company_s_own_figures(tab: Any, office: tuple[Office, str]) -> None:
    source = "".join((UI / n).read_text(encoding="utf-8") for n in ("co-netie.js", "co-bots.js"))
    assert "low in stock" not in source and "we close at 6" not in source
    go(tab, office, "messages/netie", ".ms-list")
    tiles = [{"id": "work", "kind": "series", "title": "Work finished by week", "status": "ok", "rows": [{}] * 9}, {"id": "stuck", "kind": "table", "title": "Stuck reviews", "status": "ok", "rows": [{}] * 5}, {"id": "low", "kind": "table", "title": "Reorder now", "status": "missing", "rows": []}]
    ask = "async (t) => { const f = window.fetch; window.fetch = async (u, o) => String(u).endsWith('/company/numbers') ? new Response(JSON.stringify({ tiles: t }), { headers: { 'content-type': 'application/json' } }) : f(u, o); return Co.starters(); }"
    assert tab.evaluate(ask, tiles) == ["How did work finished move over the last weeks?", 'Go through "stuck reviews" with me, the 5 rows of it']
    tab.reload()
    tab.wait_for_selector(".ms-list")
    assert tab.evaluate(ask, []) == []


def test_the_trail_of_a_job_stands_once_at_the_top_of_its_chat_and_hears_of_changes(tab: Any, office: tuple[Office, str]) -> None:
    space, netie = office[0].ids["Accounts"], office[0].w.ask("GET", "/netie/room")["space_id"]
    # the trail page is fetched when the chat is opened and sets these two again, so the stand-ins refuse to be replaced
    tab.add_init_script("""window.rung = 0; addEventListener('DOMContentLoaded', () => { const stand = { trail: (id) => { const p = document.createElement('p'); p.className = 'trail'; p.textContent = id; return p; }, trailRing: () => { window.rung += 1; } }; for (const [k, v] of Object.entries(stand)) Object.defineProperty(Co, k, { get: () => v, set: () => {} }); });""")
    for to, id in ((space, space), ("netie", netie)):
        go(tab, office, "messages/" + to, ".ms-trail .trail")
        assert tab.locator(".ms-trail .trail").all_inner_texts() == ["room:" + id]
        was = tab.evaluate("window.rung")
        for _ in range(200):  # the page listens a moment after it is drawn
            office[0].w.crew.bus.emit(id, "run", {})
            tab.wait_for_timeout(50)
            if tab.evaluate("window.rung") > was:
                break
        assert tab.evaluate("window.rung") > was
        assert tab.locator(".ms-trail .trail").count() == 1


def test_a_second_page_opens_beside_and_closes(tab: Any, office: tuple[Office, str]) -> None:
    go(tab, office, "today", ".home__q")
    tab.click(".q__b >> text=Confirm the 24 December")
    tab.focus(".q__b[aria-current]")
    tab.keyboard.press("Shift+Enter")
    frame = tab.frame_locator("#beside iframe")
    frame.locator("h1 >> text=Sinar Jaya").wait_for()
    assert not frame.locator("#rail").is_visible() and tab.inner_text(".pre h2").startswith("Confirm")
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#beside", state="detached")


def test_names_and_words_stay_text(tab: Any, office: tuple[Office, str]) -> None:
    o, _ = office
    o.helper(HOSTILE[:60], job=HOSTILE)
    o.ids["bad"] = o.ids[HOSTILE[:60]]
    o.file("bad", "x.csv", f"{HOSTILE},b\n{HOSTILE},2\n")
    o.say("bad", HOSTILE, call("ws_read", path="x.csv"), call("ask_person", question=HOSTILE, options=[{"label": "<b>1</b>", "hint": HOSTILE}, {"label": "2"}]), f"{HOSTILE} **{HOSTILE}**\n\n| {HOSTILE} | b |\n|---|---|\n| {HOSTILE} | 1 |")
    go(tab, office, "messages/" + o.ids["bad"], ".ask-q")
    tab.wait_for_selector(".leafy--table")
    tab.wait_for_selector('.ms-part[data-part="uses"]')
    assert tab.locator(".ms img, .ms script").count() == 0 and tab.evaluate("window.broken") is None and HOSTILE in tab.inner_text(".ms-log")
    go(tab, office, "today", ".q__b")  # the helpers are in Chat now; their questions are on Home
    tab.wait_for_timeout(300)
    assert tab.locator("#page img, #page script").count() == 0 and tab.evaluate("window.broken") is None
    o.w.ask("DELETE", f"/bots/{o.ids['bad']}")


EDGE = """() => { const page = document.getElementById('page'), box = page.getBoundingClientRect(); let right = 0;
  const walk = document.createTreeWalker(page, NodeFilter.SHOW_TEXT); while (walk.nextNode()) { const n = walk.currentNode; if (!n.data.trim() || n.parentElement.closest('header, .sr')) continue; const r = document.createRange(); r.selectNodeContents(n); const b = r.getBoundingClientRect(); if (b.width && b.top < innerHeight) right = Math.max(right, b.right); }
  return (right - box.left) / box.width; }"""


@pytest.mark.parametrize("to", ["today", "messages/netie", "customers", "deals", "tasks", "numbers", "care", "netie/known", "activity"])
def test_a_wide_window_is_used_and_no_third_of_it_is_empty(tab: Any, office: tuple[Office, str], to: str) -> None:
    go(tab, office, to, "#page .page__in > *")
    tab.wait_for_timeout(900)
    assert tab.evaluate(EDGE) > 0.78, to


@pytest.mark.parametrize("width", [1366, 1024, 390])
def test_nothing_runs_off_a_smaller_screen(browser: Any, office: tuple[Office, str], width: int) -> None:  # noqa: F811
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
    page = ctx.new_page()
    wide = []
    for to in ("today", "messages", "messages/netie", "messages/" + office[0].ids["Accounts"], "customers", "tasks", "netie/work"):
        go(page, office, to, "#page .page__in > *")
        page.wait_for_timeout(700)
        over = page.evaluate("[document.documentElement.scrollWidth - innerWidth, document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth]")
        if max(over) > 1:
            wide.append((to, over))
    if width == 390:  # each column is a page of its own
        go(page, office, "messages", ".ms-list a")
        assert not page.locator(".ms-chat").is_visible()
        page.click(".ms-list >> text=Accounts")
        page.wait_for_selector(".ms-write textarea")
        assert not page.locator(".ms-list").is_visible() and not page.locator("#rail").is_visible()
        page.click('[aria-label="Back to the chats"]')
        page.wait_for_selector(".ms-list a")
    ctx.close()
    assert wide == []


def test_less_motion_is_honoured_by_the_helpers_too(tab: Any, office: tuple[Office, str]) -> None:
    go(tab, office, "messages", ".ms-list .mate")  # the helpers stand in Chat, not on Home
    tab.evaluate("document.querySelectorAll('.mate').forEach((m) => m.set('working'))")
    tab.wait_for_timeout(200)
    # With less motion every change takes 1 ms. One of those can be caught while it runs; nobody sees it.
    assert tab.evaluate("document.getAnimations().filter((a) => a.playState === 'running' && a.effect.getComputedTiming().activeDuration > 5).length") == 0
