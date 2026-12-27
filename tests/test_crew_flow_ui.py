"""The Flows pages in a real browser: say it, see it, change it, run it, answer it, walk along the lines, and the map.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import json
import os
import random
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import flow_make, flow_words, netie_work
from CortexOS.crew.netie_brain import ALONE, BrainError, Person
from tests import crew_flow_dev as dev
from tests.test_crew_docs_ui import browser  # noqa: F401  the one Chromium of these tests

ME = Person(ALONE, ALONE)
SIZES = {"phone": (390, 844), "laptop": (1366, 650), "wide": (1920, 1080)}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    was = dict(os.environ)
    made = dev.app(tmp_path_factory.mktemp("flows-ui"))
    ids = dev.seed()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base, made.state.ids = f"http://127.0.0.1:{port}/app#/", ids
    yield made
    server.should_exit = True
    thread.join(5)
    os.environ.clear()
    os.environ.update(was)


@pytest.fixture
def page(site: Any, browser: Any, request: pytest.FixtureRequest) -> Iterator[Any]:  # noqa: F811
    size, scheme = getattr(request, "param", ("laptop", "light"))
    w, h = SIZES[size]
    context = browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, reduced_motion="reduce", has_touch=size == "phone")
    made = context.new_page()
    wrong: list[str] = []
    made.on("pageerror", lambda e: wrong.append(str(e)))
    made.go = lambda to: made.goto(site.state.base + to)

    def until(js: str) -> None:
        end = time.monotonic() + 15
        while not made.evaluate(js):
            assert time.monotonic() < end, (js, wrong, made.inner_text("#page")[:600])
            time.sleep(0.04)

    made.until = until
    yield made
    context.close()
    assert wrong == []


def draw(say: str) -> str:
    return str(flow_make.current().draw(say, ME)["id"])


#: Cards that touch, lines through a card, words that are cut upwards, and what sticks out. Everything measured on the page.
MEASURE = """() => {
  const out = [], cards = [...document.querySelectorAll('.fw-card')].map((c) => [c, c.getBoundingClientRect()]);
  for (const [i, [a, r]] of cards.entries()) for (const [b, q] of cards.slice(i + 1)) if (r.left < q.right + 12 && q.left < r.right + 12 && r.top < q.bottom + 12 && q.top < r.bottom + 12) out.push('touch ' + a.dataset.id + ' ' + b.dataset.id);
  const box = document.querySelector('.fw-lines').getBoundingClientRect();
  for (const p of document.querySelectorAll('.fw-line')) for (let k = 0, n = p.getTotalLength(); k <= n; k += 3) { const q = p.getPointAtLength(k), x = q.x + box.left, y = q.y + box.top; for (const [c, r] of cards) if (x > r.left + 1.5 && x < r.right - 1.5 && y > r.top + 1.5 && y < r.bottom - 1.5) { out.push('a line through ' + c.dataset.id); break; } }
  for (const [c, r] of cards) { if (r.left < 0 || r.right > innerWidth + .5) out.push('sticks out ' + c.dataset.id); for (const t of c.querySelectorAll('b, small, .fw-peek')) { const q = t.getBoundingClientRect(); if (q.height && (q.top < r.top - .5 || q.bottom > r.bottom + .5)) out.push('words leave ' + c.dataset.id); } }
  const you = document.querySelector('.fw-you').getBoundingClientRect(); if (you.right > innerWidth + .5) out.push('you sticks out');
  return [...new Set(out)];
}"""

#: Every word on the page: its size, and how it stands out from what is behind it.
READ = """() => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true }), rgb = (s) => { c.clearRect(0, 0, 1, 1); c.fillStyle = '#000'; c.fillStyle = s; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
  const light = (v) => { const l = v.slice(0, 3).map((x) => x / 255).map((x) => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * l[0] + .7152 * l[1] + .0722 * l[2]; }, out = [];
  for (const e of document.querySelectorAll('.page--flows *')) {
    if (![...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) || !e.getClientRects().length || e.closest('.sr, option, :disabled, .is-far, svg')) continue;
    const s = getComputedStyle(e); if (parseFloat(s.fontSize) < 12) out.push('small: ' + e.className + ' ' + e.textContent.slice(0, 30));
    let b = e, back = [0, 0, 0, 0]; while (b && back[3] < 250) { back = rgb(getComputedStyle(b).backgroundColor); b = b.parentElement; } const a = light(rgb(s.color)), z = light(back), r = (Math.max(a, z) + .05) / (Math.min(a, z) + .05); if (r < 4.5) out.push('faint ' + r.toFixed(1) + ': ' + e.className + ' ' + e.textContent.slice(0, 30));
  }
  return [...new Set(out)];
}"""


def test_say_it_see_it_change_it_run_it(page: Any) -> None:
    page.go("flows")
    page.fill(".fw-say textarea", "Every Friday, look at late jobs, write one line to each customer, and show me")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-card")
    assert page.locator(".fw-card b").all_text_contents() == ["Read late jobs", "Write to each"] and "Every Friday at 08:00" in page.inner_text(".fw-when")
    page.fill(".fw-below textarea", "ask me first")
    page.keyboard.press("Enter")
    page.until("document.querySelectorAll('.fw-card').length === 3")
    page.get_by_role("button", name="Undo", exact=True).first.click()
    page.until("document.querySelectorAll('.fw-card').length === 2")
    page.get_by_role("button", name="Redo", exact=True).click()
    page.until("document.querySelectorAll('.fw-card').length === 3")
    page.get_by_role("button", name="Run it now").click()
    page.wait_for_selector(".fw-ask")
    assert page.locator(".fw-card[data-state=you]").count() == 1 and page.locator(".fw-card[data-state=done]").count() == 1
    page.locator(".fw-ask tbody .check").first.click()
    assert "Go on with 2" in page.inner_text(".fw-ask .btn--main")
    page.locator(".fw-ask .btn--main").click()
    page.wait_for_selector(".fw-out .fw-msgs li")
    assert page.locator(".fw-out .fw-msgs li").count() == 2 and page.locator(".fw-you.is-done").count() == 1
    page.get_by_role("button", name="Keep it").click()
    page.until("!document.querySelector('.fw-top').textContent.includes('Keep it')")
    assert "Next on" in page.inner_text(".fw-notes")


def test_a_try_says_that_it_was_one(page: Any) -> None:
    page.go("flows/" + draw("make an excel of who owes us money"))
    page.wait_for_selector(".fw-card")
    page.get_by_role("button", name="Try it").click()
    page.wait_for_selector(".fw-try")
    assert "Nothing was kept" in page.inner_text(".fw-try") and page.locator(".fw-out a[download]").count() == 0
    page.get_by_role("button", name="Run it now").click()
    page.wait_for_selector(".fw-out a[download]")
    assert page.locator(".fw-try").count() == 0


def test_a_refusal_offers_what_works(page: Any) -> None:
    page.go("flows")
    page.fill(".fw-say textarea", "delete old customers")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-offer button")
    assert "does not delete" in page.inner_text(".fw-wrong") and page.input_value(".fw-say textarea") == "delete old customers"
    page.locator(".fw-offer button").first.click()
    page.wait_for_selector(".fw-card")
    assert page.locator(".fw-card b").first.inner_text() == "Find quiet customers"


def test_pressing_a_card_offers_only_what_fits(page: Any) -> None:
    flow = draw("Show me the late tasks")
    page.go("flows/" + flow)
    page.locator(".fw-card").nth(0).click()
    page.wait_for_selector(".fw-step .fields select")
    page.get_by_role("button", name="Use another step here").click()
    names = page.locator(".menu__i span").all_text_contents()
    page.keyboard.press("Escape")
    assert "Read the deals" in names and "Read the business figures" not in names and "Show you the list" not in names
    page.get_by_role("button", name="Add a step after it").click()
    page.locator(".menu__i", has_text="Keep some rows").click()
    page.wait_for_selector("dialog[open] form")
    page.select_option("dialog[open] select[name=column]", "owner")
    page.fill("dialog[open] input[name=is]", "Mei")
    page.locator("dialog[open] button[type=submit]").click()
    page.until("document.querySelectorAll('.fw-card').length === 3")
    assert "Owner: Mei" in page.inner_text(".fw-field")
    page.locator(".fw-card").nth(0).click()
    page.select_option(".fw-step select[name=which]", "today")
    page.until("document.querySelector('.fw-card b').textContent === \"Read today's tasks\"")
    assert flow_make.current().body(flow, ME)["steps"][0]["with"] == {"which": "today"}


def test_the_arrow_keys_go_along_the_lines(page: Any) -> None:
    flow = flow_make.current().new(flow_words.draw("late jobs in excel and also a short summary", flow_make.current().world(ME), None)[0], ME)
    page.go("flows/" + flow["id"])
    page.wait_for_selector(".fw-card")
    links = {(x["from"], x["to"]) for x in flow["picture"]["wide"][0]["lines"]}
    page.locator(".fw-card").first.focus()
    here = page.evaluate("document.activeElement.dataset.id")
    for _ in range(2):
        page.keyboard.press("ArrowRight")
        now = page.evaluate("document.activeElement.dataset.id")
        assert (here, now) in links
        here = now
    page.keyboard.press("ArrowLeft")
    assert (page.evaluate("document.activeElement.dataset.id"), here) in links
    beside = page.evaluate("document.activeElement.dataset.id")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp") if page.evaluate("document.activeElement.dataset.id") == beside else None
    other = page.evaluate("document.activeElement.dataset.id")
    assert other != beside and (other, here) in links
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-step")
    page.keyboard.press("Escape")
    page.until("!document.querySelector('.fw-step')")
    assert page.evaluate("document.activeElement.dataset.id") == other
    assert page.evaluate("document.querySelectorAll('.fw-card[tabindex=\"0\"]').length") == 1


def grown(rng: random.Random, world: Any) -> dict[str, Any]:
    """A workflow of up to nine steps, made by pressing at random."""
    body = flow_words.draw(rng.choice(["Show me the late tasks", "make slides and a short film for customers", "late jobs in excel and also a short summary", "show me the calendar and the tasks due today"]), world, None)[0]
    for _ in range(rng.randint(1, 7)):
        step = rng.choice(body["steps"])["id"]
        got = flow_words.fitting(body, step, world)
        pool = [("after", x) for x in got["after"] if not x["needs"]] + [("also", x) for x in got["also"] if not x["needs"]] * 2
        if pool:
            how, x = rng.choice(pool)
            try:
                body = flow_words.finished({"after": flow_words.put_after, "also": flow_words.also_make}[how](body, step, x["does"], x["with"]), world)
            except BrainError:
                continue
    return body


@pytest.mark.parametrize("page", [("phone", "light"), ("laptop", "light"), ("wide", "dark")], indirect=True)
def test_the_picture_is_tidy_on_every_screen(page: Any) -> None:
    rng, flows = random.Random(9), flow_make.current()
    world, most = flows.world(ME), 0
    for n in range(12):
        body = grown(rng, world)
        most = max(most, len(body["steps"]))
        flow = flows.new({**body, "name": f"Grown {n}. " + "with a very long name " * (n % 3)}, ME)
        page.go("flows/" + flow["id"])
        page.until(f"document.querySelectorAll('.fw-card').length === {len(body['steps'])} && document.querySelector('.fw-top h1').textContent.includes('Grown {n}.')")
        assert page.evaluate(MEASURE) == [], [s["does"] for s in body["steps"]]
        if n % 4 == 0:
            page.get_by_role("button", name="Try it").click()
            page.wait_for_selector(".fw-out, .fw-stop", timeout=30000)
            assert page.evaluate(MEASURE) == []
    assert most >= 8


def test_nine_steps_in_a_row_go_on_in_a_second_band(page: Any) -> None:
    flows = flow_make.current()
    body = flow_words.draw("Show me the late tasks", flows.world(ME), None)[0]
    for _ in range(7):
        body = flow_words.put_after(body, "s1", "top_rows", {"how_many": 9})
    page.go("flows/" + flows.new(body, ME)["id"])
    page.until("document.querySelectorAll('.fw-card').length === 9")
    assert len(page.evaluate("[...new Set([...document.querySelectorAll('.fw-card')].map((c) => c.offsetTop))]")) == 3 or page.locator(".is-down").count() == 0
    assert page.evaluate(MEASURE) == [] and page.evaluate("document.querySelector('.fw-tray').scrollWidth <= document.querySelector('.fw-tray').clientWidth")


@pytest.mark.parametrize("page", [("phone", "light"), ("phone", "dark"), ("laptop", "light"), ("laptop", "dark")], indirect=True)
def test_every_word_can_be_read(page: Any, site: Any) -> None:
    flow = site.state.ids["flows"][0]
    page.go("flows")
    page.wait_for_selector(".fw-row")
    assert page.evaluate(READ) == []
    page.go("flows/" + flow)
    page.wait_for_selector(".fw-card")
    assert page.evaluate(READ) == []
    page.get_by_role("button", name="Run it now").click()
    page.wait_for_selector(".fw-ask")
    assert page.evaluate(READ) == []
    page.locator(".fw-ask .btn--main").click()
    page.wait_for_selector(".fw-out")
    assert page.evaluate(READ) == []
    page.go("constructor")
    page.wait_for_selector(".cr-card")
    assert page.evaluate(READ) == []


@pytest.mark.parametrize("page", [("phone", "light"), ("laptop", "dark")], indirect=True)
def test_one_green_button_a_page_and_no_sentence_under_the_title(page: Any, site: Any) -> None:
    """Crew issue #11: the list has Draw it as its one green button and no line under its title; one piece of work has
    Run it now, and Change beside the picture is a plain button. On a phone what is pressed is 44 px."""
    green = "[...document.querySelectorAll('#page .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.textContent)"
    page.go("flows")
    page.wait_for_selector(".fw-row")
    assert page.evaluate(green) == ["Draw it"]
    assert page.locator("#page .head .lead").count() == 0 and page.locator("#page .head a.btn").inner_text() == "Company map"
    assert page.get_attribute(".fw-say textarea", "placeholder").startswith("Every Friday")
    page.go("flows/" + site.state.ids["flows"][0])
    page.wait_for_selector(".fw-card")
    assert page.evaluate(green) == ["Run it now"]
    if page.viewport_size["width"] < 760:
        low = page.evaluate("[...document.querySelectorAll('.fw-when, .fw-say .btn')].map((b) => Math.round(b.getBoundingClientRect().height)).filter((x) => x < 44)")
        assert low == [], low


def test_words_from_people_stay_words(page: Any) -> None:
    flows = flow_make.current()
    f = flows.draw("Show me the late tasks", ME)
    flows.plan(f["id"], f["tick"], {"name": "<img src=x onerror=document.title='owned'><b>x"}, ME)
    from CortexOS.crew import company

    company.default_store().create("tasks", {"title": "<svg onload=document.title='owned'> late", "due_on": "2020-01-01"}, "person")
    for to in ("flows", "flows/" + f["id"], "constructor"):
        page.go(to)
        page.wait_for_selector(".fw-row, .fw-card, .cr-card")
        page.wait_for_timeout(200)
        assert page.title() != "owned" and page.locator("#page img").count() == 0
    page.go("flows/" + f["id"])
    page.get_by_role("button", name="Try it").click()
    page.wait_for_selector(".fw-out td")
    assert "<svg onload" in page.inner_text(".fw-out") and page.title() != "owned"


def test_somebody_who_may_only_read(page: Any, monkeypatch: pytest.MonkeyPatch, site: Any) -> None:
    from CortexOS.crew import flow_routes

    monkeypatch.setattr(flow_routes, "person", lambda: Person("v", "Vic", "viewer"))
    page.go("flows/" + site.state.ids["flows"][1])
    page.wait_for_selector(".fw-card")
    assert page.locator(".fw-top .btn, .fw-say, .fw-top .icon").count() == 0
    page.locator(".fw-card").first.click()
    page.wait_for_selector(".fw-step h2")
    assert page.locator(".fw-step .btn, .fw-step select").count() == 0
    page.go("flows")
    page.wait_for_selector(".fw-row")
    assert page.locator(".fw-say").count() == 0


def test_when_the_line_is_cut(page: Any) -> None:
    page.go("flows/" + draw("Show me the late tasks"))
    page.wait_for_selector(".fw-card")
    page.context.set_offline(True)
    page.fill(".fw-below textarea", "ask me first")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-wrong p")
    assert "did not answer" in page.inner_text(".fw-wrong") and page.input_value(".fw-below textarea") == "ask me first"
    page.context.set_offline(False)
    page.keyboard.press("Enter")
    page.until("document.querySelectorAll('.fw-card').length === 3")


def test_words_stay_when_the_line_comes_back(page: Any) -> None:
    """The page is drawn again when there is a connection again. What somebody was writing went with the old one, and Enter did nothing."""
    page.go("flows/" + draw("Show me the late tasks"))
    page.wait_for_selector(".fw-card")
    page.context.set_offline(True)
    page.fill(".fw-below textarea", "ask me")
    page.evaluate("() => { window.before = document.querySelector('#page .page__in'); }")
    page.context.set_offline(False)
    page.until("!window.before.isConnected")
    assert page.input_value(".fw-below textarea") == "ask me" and page.evaluate("document.activeElement.matches('.fw-below textarea')")
    page.keyboard.press("End")
    page.keyboard.type(" first")
    page.keyboard.press("Enter")
    page.until("document.querySelectorAll('.fw-card').length === 3")
    assert page.input_value(".fw-below textarea") == ""


def test_somebody_changed_it_first(page: Any) -> None:
    flow = draw("Show me the late tasks")
    page.go("flows/" + flow)
    page.wait_for_selector(".fw-card")
    flow_make.current().say(flow, 1, "only the first 5", ME)
    page.fill(".fw-below textarea", "ask me first")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-wrong p")
    assert "Somebody changed this first" in page.inner_text(".fw-wrong")
    assert page.locator(".fw-card b").all_text_contents() == ["Read late jobs", "Keep the first 5", "Show you the list"]


def test_the_picture_in_a_chat(page: Any) -> None:
    flows = flow_make.current()
    f = flows.draw("Look at the late jobs, let me choose, then write one line to each customer", ME, room="room-1")
    page.go("flows")
    page.wait_for_selector(".fw-say")
    page.evaluate("document.querySelector('.page--flows').replaceChildren(Co.flows.inChat('room-1'))")
    page.wait_for_selector(".fw-chat .fw-card")
    assert page.evaluate(MEASURE) == [] and page.locator(".fw-chat .fw-card").count() == 3
    page.locator(".fw-chat .btn", has_text="Try it").click()
    page.wait_for_selector(".fw-chat .fw-card[data-state=done]")
    assert json.loads(json.dumps(flows.one(f["id"], ME)))["run"]["trying"] and netie_work.ACTIONS
