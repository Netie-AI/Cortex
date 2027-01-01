"""Talking to the helpers, on a phone and on a laptop, in a real browser (playwright) against the real server with a scripted model.

Each test talks to a helper of its own, so they do not meet. A helper with a gate works until the test lets it go on, so nothing here
depends on how fast this computer is. The jobs are the made-up ones of ``crew_jobs_fake``: a test moves their clock.
"""

from __future__ import annotations

import itertools
import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest

from tests import crew_jobs_fake
from tests.crew_chat_fake import Chats, call, fill
from tests.crew_netie_fake import SGT, World
from tests.test_crew_shell import browser  # noqa: F401  the same headless Chrome

SIZES = {"phone": (390, 844), "laptop": (1440, 900)}
BOX = ".ms-write textarea"
WORDS = "Klang sold **RM 30,000**, and Penang fell.\n\n| Branch | Sold |\n|---|---|\n| Klang | 30,000 |\n| Penang | 12,100 |\n\n" + "\n\n".join(f"Line {n} says what happened in week {n} of the month." for n in range(1, 9))


class Town(Chats):
    """The helpers of ``crew_chat_fake`` with one more for each test that needs its own."""

    base = ""
    jobs: Any = None
    free = True  # false: a test holds back what the page asks for
    count = itertools.count(1)

    def new(self, *said: Any, name: str = "", job: str = "Does what this test needs.") -> str:
        """A helper of its own. ``said``: pairs of what a person wrote and what came back."""
        name = name or f"Helper {next(self.count)}"
        self.helper(name, job)
        for text, answer in zip(said[::2], said[1::2], strict=True):
            self.say(name, text, *(answer if isinstance(answer, list) else [answer]))
        return name

    def shut(self, name: str) -> threading.Event:
        """From now on this helper waits before each step, until the gate is set."""
        gate = self.model.gate[name] = threading.Event()
        return gate

    def yours(self, name: str) -> list[str]:
        return [i["text"] for i in self.chat(name)["items"] if i["kind"] == "you"]


@pytest.fixture(scope="module")
def town(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Town]:
    httpx, uvicorn = pytest.importorskip("httpx"), pytest.importorskip("uvicorn")
    patch = pytest.MonkeyPatch()
    patch.setenv("CREW_SIGNIN", "0")
    w = World(tmp_path_factory.mktemp("town") / "data")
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
    w.clock.at = datetime.now(SGT)
    made = fill(Town(w), slow=0)
    made.base = f"http://127.0.0.1:{port}"
    made.jobs = crew_jobs_fake.mount(w.app, still=True, empty=True)
    on = threading.Event()

    def tick() -> None:  # the made-up world has its own time; here it is now
        while not on.wait(0.25):
            w.clock.at = datetime.now(SGT)

    threading.Thread(target=tick, daemon=True).start()
    yield made
    on.set()
    server.should_exit = True
    run.join(10)
    w.close()
    patch.undo()


@pytest.fixture()
def open_(browser: Any, town: Town) -> Iterator[Callable[..., Any]]:  # noqa: F811
    pages: list[Any] = []

    def go(name: str = "", size: str = "laptop", *, before: str = "", still: bool = True) -> Any:
        wide, high = SIZES[size]
        ctx = browser.new_context(viewport={"width": wide, "height": high}, is_mobile=size == "phone", has_touch=size == "phone", reduced_motion="reduce" if still else "no-preference", service_workers="block")
        if before:
            ctx.add_init_script(before)
        page = ctx.new_page()
        page.faults = []
        page.on("pageerror", lambda e: page.faults.append(str(e)))
        page.set_default_timeout(15000)
        pages.append(page)
        page.goto(f"{town.base}/app#/messages" + (f"/{town.ids.get(name, name)}" if name else ""))
        page.wait_for_selector(".ms-row[data-id]" if not name else f"{BOX}, .say-only, .nt-write textarea")
        return page

    yield go
    for page in pages:
        assert page.faults == []
        page.context.close()


def visit(page: Any, town: Town, name: str) -> None:
    page.evaluate("(to) => Co.go('messages/' + to)", town.ids.get(name, name))
    page.wait_for_function("(id) => Co.chat.open?.id === id && !!Co.chat.open.view", arg=town.ids.get(name, name))


def write(page: Any, text: str) -> None:
    page.fill(BOX, text)
    page.click(".ms-send")


def holds(page: Any, js: str) -> None:
    """Waits until it is true. As a function, because the page allows no text to be run as code."""
    page.wait_for_function(f"() => ({js})")


def rows(page: Any) -> list[list[str]]:
    """The list as it stands: the state and the name of each."""
    return page.evaluate("[...document.querySelectorAll('.ms-row[data-id]')].map((r) => [r.querySelector('.jb-state')?.dataset.st || '', r.querySelector('b').textContent])")


def names(page: Any) -> list[str]:
    return [name for _, name in rows(page)]


def row(town: Town, name: str) -> str:
    return f'.ms-row[data-id="{town.ids[name]}"]'


# ---- 1. the list ----------------------------------------------------------------------------------------------


def test_the_list_has_who_needs_you_first_then_who_works_then_the_rest_by_time(open_: Any, town: Town) -> None:
    works = town.new(name="Runner")
    gate = town.shut(works)
    town.say(works, "Count the pallets.", "Counted.", wait=False)
    page = open_()
    page.wait_for_selector(f"{row(town, works)} [data-st=working]")
    seen = rows(page)
    order = [{"needs_you": 0, "working": 1}.get(state, 2) for state, _ in seen]
    assert order == sorted(order) and order.count(0) >= 3 and seen[order.index(1)][1] == works
    known = {b["name"]: b["last_at"] or "" for b in town.w.ask("GET", "/bots")}
    rest = [known[name] for (_, name), n in zip(seen, order, strict=True) if n == 2]
    assert rest == sorted(rest, reverse=True)
    words = page.inner_text(".ms-list")
    assert "Needs you" in words and "Stopped" in words and "Not finished" in words and "not done anything" not in words
    assert "Closes the month" in page.inner_text(row(town, "New start"))  # nothing said yet: then it is what it is for
    gate.set()
    page.wait_for_function("(at) => /Counted/.test(document.querySelector(at).textContent)", arg=row(town, works))


def test_a_long_list_is_searched_by_name_and_by_words(open_: Any, town: Town) -> None:
    page = open_()
    assert len(names(page)) >= 8 and page.is_visible(".ms-find")
    page.fill(".ms-find .input", "tape prices")
    holds(page, "document.querySelectorAll('.ms-row[data-id]').length === 1")
    assert names(page) == ["Buying"] and "tape prices" in page.inner_text(row(town, "Buying"))
    page.fill(".ms-find .input", "nobody at all")
    page.wait_for_selector(".ms-none")
    page.evaluate("Co.chat.all().splice(5); Co.chat.here.news()")  # a short list needs no search
    page.fill(".ms-find .input", "")
    holds(page, "document.querySelector('.ms-find').hidden")


def finger(page: Any, at: str, by: int) -> None:
    b = page.locator(at).bounding_box()
    cdp, x, y = page.context.new_cdp_session(page), b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for n in range(1, 9):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + by * n / 8, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.only_chromium("a finger that pulls is made with the DevTools protocol")
def test_a_chat_is_pinned_and_hidden_with_a_finger_and_with_the_mouse(open_: Any, town: Town) -> None:
    one, two = town.new("Hello", "Good morning.", name="Pin me"), town.new("Hello", "Good morning.", name="Hide me")
    state = lambda name: next(b for b in town.w.ask("GET", "/bots") if b["name"] == name)  # noqa: E731
    page = open_(size="phone")
    page.locator(row(town, one)).scroll_into_view_if_needed()
    finger(page, row(town, one), 150)
    town.until(lambda: state(one)["pinned"])
    assert next(name for st, name in rows(page) if st not in ("needs_you", "working")) == one
    page.locator(row(town, two)).scroll_into_view_if_needed()
    finger(page, row(town, two), -150)
    town.until(lambda: state(two)["hidden"])
    assert two not in names(page) and "1 hidden" in page.inner_text(".ms-off")
    page.wait_for_timeout(1100)  # headless Chrome drops a tap made within a second of a made-up swipe
    page.tap(".said >> text=Undo")
    town.until(lambda: not state(two)["hidden"])
    page.wait_for_selector(row(town, two))
    laptop = open_()
    laptop.click(row(town, one), button="right")
    laptop.click("[role=menu] >> text=Unpin")
    town.until(lambda: not state(one)["pinned"])


# ---- 5. the box: a draft, files, "/", Enter, the keyboard -------------------------------------------------------


def test_what_you_began_to_write_is_kept_for_each_chat(open_: Any, town: Town) -> None:
    one, two = town.new("Hello", "Hi."), town.new("Hello", "Hi.")
    page = open_(one, "phone")
    page.fill(BOX, "Please call Penang about")
    page.tap(".ms-back")
    page.wait_for_selector(f"{row(town, one)} .ms-draft")
    visit(page, town, two)
    assert page.input_value(BOX) == ""
    page.wait_for_timeout(400)
    page.reload()
    page.wait_for_selector(BOX)
    visit(page, town, one)
    assert page.input_value(BOX) == "Please call Penang about"


def test_the_box_takes_files_and_says_what_this_chat_can_do(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    page = open_(name)
    drop = "([at, kind]) => { const d = new DataTransfer(); d.items.add(new File(['a,b\\n1,2'], kind + '.csv', { type: 'text/csv' })); const el = document.querySelector(at); for (const e of kind === 'pasted' ? ['paste'] : ['dragenter', 'dragover', 'drop']) el.dispatchEvent(e === 'paste' ? Object.defineProperty(new Event(e, { bubbles: true, cancelable: true }), 'clipboardData', { value: d }) : new DragEvent(e, { dataTransfer: d, bubbles: true, cancelable: true })); }"
    page.evaluate(drop, [".ms-log", "dropped"])
    page.evaluate(drop, [BOX, "pasted"])
    holds(page, "document.querySelectorAll('.say-with .ms-chip').length === 2")
    page.click(".say-with .ms-chip >> text=dropped.csv")  # one press takes it out again
    page.keyboard.press("Escape")
    page.fill(BOX, "")
    page.click(BOX)
    page.keyboard.type("/")
    page.wait_for_selector(".sk-slash >> text=Make a job")
    assert "New routine" in page.inner_text(".sk-slash")
    page.keyboard.press("Escape")
    page.fill(BOX, "")
    page.click(".say-plus")
    menu = page.inner_text("[role=menu]")
    assert "Add files" in menu and "Make a job" in menu and "New routine" in menu
    page.keyboard.press("Escape")
    town.model.scripts[name] = ["I have it."]
    page.fill(BOX, "Look at this")
    page.press(BOX, "Enter")  # on a laptop Enter sends
    page.wait_for_selector(".ms-said >> text=I have it.")
    assert town.chat(name)["items"][-2]["files"][0]["name"] == "pasted.csv"


def test_on_a_phone_enter_is_a_new_line(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    page = open_(name, "phone")
    page.tap(BOX)
    page.wait_for_function("(box) => document.activeElement === document.querySelector(box)", arg=BOX)  # a script types before the tap has opened the field
    page.keyboard.type("Two things:")
    page.keyboard.press("Enter")
    page.keyboard.type("tape and boxes")
    assert page.input_value(BOX) == "Two things:\ntape and boxes" and len(town.yours(name)) == 1
    assert page.locator(BOX).bounding_box()["height"] > 60  # it grows with what you write
    page.tap(".say-plus")
    assert "Take a photo" in page.inner_text("[role=menu]")


KEYS = "const v = new EventTarget(); Object.assign(v, { height: 844, width: 390, offsetTop: 0, offsetLeft: 0, scale: 1 }); Object.defineProperty(window, 'visualViewport', { value: v, configurable: true });"


def test_on_an_iphone_the_box_stands_on_the_keyboard(open_: Any, town: Town) -> None:
    name = town.new("Hello", WORDS)
    page = open_(name, "phone", before=KEYS)
    page.wait_for_selector(".ms-said")
    page.focus(BOX)
    page.evaluate("Object.assign(visualViewport, { height: 508, offsetTop: 40 }); visualViewport.dispatchEvent(new Event('resize'))")
    page.wait_for_selector(".ms.has-keys")
    # Between the top of what is seen and the keys.
    holds(page, "((foot, top) => foot <= 548 && foot > 520 && top >= 40 && top < 44)(document.querySelector('.ms-write').getBoundingClientRect().bottom, document.querySelector('.ms-top').getBoundingClientRect().top)")
    holds(page, "Co.chat.open.log.atEnd()")  # and the newest line is still the one in sight
    page.fill(BOX, "A long one.\n" * 14)  # the box grows, and stops before nothing is left for the talk
    page.evaluate("Object.assign(visualViewport, { height: 380 }); visualViewport.dispatchEvent(new Event('resize'))")
    holds(page, "document.querySelector('.ms-log').clientHeight > 90 && Co.chat.open.log.atEnd()")
    said = page.evaluate("(Co.said('Kept'), new Promise((k) => setTimeout(() => k(document.querySelector('.said').getBoundingClientRect().bottom), 400)))")
    assert said <= page.locator(".ms-foot").bounding_box()["y"]  # what the app says stands over the box, not under the keys
    page.evaluate("document.activeElement.blur()")
    holds(page, "!document.querySelector('.ms').classList.contains('has-keys') && Co.chat.open.log.atEnd()")


# ---- 2. while it works ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", ["phone", "laptop"])
def test_one_line_says_what_it_does_with_its_steps_behind_it_and_stop_beside_the_box(open_: Any, town: Town, size: str) -> None:
    name = town.new("Hello", "Hi.")
    gate = town.shut(name)
    town.model.scripts[name] = [call("ws_ls"), call("ws_write", path="count.md", content="# Count\n\n140 pallets"), "Counted."]
    page = open_(name, size)
    write(page, "Count the pallets.")
    page.wait_for_selector(".ms-live .say-now__t")
    assert page.is_visible(".say-halt") and page.locator(".ms-live").count() == 1
    stop, box = page.locator(".say-halt").bounding_box(), page.locator(".ms-write").bounding_box()
    assert box["y"] <= stop["y"] and stop["x"] + stop["width"] > box["x"] + box["width"] - 20  # where the thumb is, and where Send was
    holds(page, "/^0:0[1-9]/.test(document.querySelector('.say-now__s').textContent)")
    page.wait_for_timeout(650)  # the finger that sent it is still there: a second press does not stop it
    page.click(".say-halt")
    page.wait_for_selector(".ms-over.is-last >> text=Stopped")
    gate.set()
    page.click(".ms-over >> text=Go on")
    page.wait_for_selector(".ms-said >> text=Counted.")
    assert page.locator(".ms-live").count() == 0 and not page.is_visible(".say-halt")
    page.click(".ms-said.is-last .ms-steps")  # the steps stand behind their number
    page.wait_for_selector(".ms-said.is-last .ms-did li")
    assert town.yours(name) == ["Hello", "Count the pallets.", "Go on."]


def nexts(town: Town, name: str) -> list[str]:
    return [x["text"] for x in town.chat(name)["next"]]


def test_what_you_write_meanwhile_waits_and_can_be_changed_moved_and_taken_back(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    gate = town.shut(name)
    town.model.scripts[name] = [call("ws_ls"), "All read."]
    page = open_(name)
    write(page, "Count the pallets.")
    holds(page, "!!Co.chat.open.view.run_id")
    for n, text in enumerate(("Also the boxes", "Leave out Ipoh", "And the tape"), 1):
        write(page, text)
        page.wait_for_function("(n) => document.querySelectorAll('.say-next__i[data-k^=nx]:not([data-k^=nxown])').length === n", arg=n)
    assert page.locator(".ms-log >> text=Also the boxes").count() == 0  # it stands under the talk, not in it
    page.click(".say-next__t >> text=Also the boxes")
    page.keyboard.press("End")
    page.keyboard.type(" and the crates")
    page.keyboard.press("Enter")
    town.until(lambda: nexts(town, name) == ["Also the boxes and the crates", "Leave out Ipoh", "And the tape"])
    page.wait_for_selector(".say-next__i:nth-child(1) .say-next__t")  # the change is kept, and the field is gone
    grip = page.locator(".say-next__i:nth-child(3) .say-next__g")
    grip.focus()
    holds(page, "document.activeElement?.dataset?.do === 'grip' && document.activeElement.closest('.say-next__i') === document.querySelector('.say-next__i:nth-child(3)')")
    page.keyboard.press("Alt+ArrowUp")
    town.until(lambda: nexts(town, name) == ["Also the boxes and the crates", "And the tape", "Leave out Ipoh"])
    holds(page, "document.querySelector('.say-next__i:nth-child(2)').innerText.includes('tape')")
    grip, first = page.locator(".say-next__i:nth-child(2) .say-next__g").bounding_box(), page.locator(".say-next__i:nth-child(1)").bounding_box()
    page.mouse.move(grip["x"] + 8, grip["y"] + 8)
    page.mouse.down()
    page.mouse.move(grip["x"] + 8, first["y"] + 6, steps=6)
    page.mouse.up()
    town.until(lambda: nexts(town, name) == ["And the tape", "Also the boxes and the crates", "Leave out Ipoh"])
    page.click(".say-next__i:has-text('Leave out Ipoh') [data-do=drop]")
    town.until(lambda: len(nexts(town, name)) == 2)
    page.click(".said >> text=Undo")  # what was taken back comes into the box again
    assert page.input_value(BOX) == "Leave out Ipoh"
    page.fill(BOX, "")
    gate.set()
    page.wait_for_selector(".ms-said >> text=All read.")
    town.idle(name)
    assert town.yours(name)[1:] == ["Count the pallets.", "And the tape", "Also the boxes and the crates"]
    holds(page, "document.querySelector('.say-next').hidden")
    assert not any("Leave out Ipoh" in said for said in town.model.heard(name))


# ---- 3. approvals ---------------------------------------------------------------------------------------------


def test_an_approval_has_three_answers_and_always_is_taken_back_with_one_press(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    asks = f"/bots/{town.ids[name]}/asks"
    town.w.ask("PUT", asks, {"kind": "add_task", "first": True})
    town.say(name, "Put Penang on my list.", call("add_task", title="Call Penang", about="They promised Friday."), "It is on your list.", wait=False)
    page = open_(name)
    page.wait_for_selector(".ask-y")
    card = page.inner_text(".ask-y")
    assert [b.strip() for b in page.locator(".ask-y .acts button").all_inner_texts()] == ["Allow", "Always allow", "No"]
    assert "Always:" in card and "Call Penang" in card and "Waits for you" in page.inner_text(".ms-live")
    page.click(".ask-y >> text=Always allow")
    page.wait_for_selector(".ms-said >> text=It is on your list.")
    first = lambda: next(k["first"] for k in town.w.ask("GET", f"/bots/{town.ids[name]}/about")["asks"] if k["id"] == "add_task")  # noqa: E731
    assert first() is False
    page.click(".said >> text=Undo")
    town.until(lambda: first() is True)
    # a computer, a laptop and what goes out are asked about each time, and a question is another thing
    visit(page, town, "Sales")
    page.wait_for_selector(".ask-y")
    assert "Always allow" not in page.inner_text(".ask-y")
    visit(page, town, "Accounts")
    page.wait_for_selector(".ask-q[data-state=open]")
    assert page.locator(".ask-y").count() == 0 and "Allow" not in page.inner_text(".ask-q")


def test_behind_the_name_the_switch_of_always_is_the_same_one(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    page = open_(name, "phone")
    page.tap(".ms-name")
    page.wait_for_selector(".ms-part[data-part=asks] .flip")
    assert page.url.endswith("/about")
    parts = page.evaluate("[...document.querySelectorAll('.ms-part')].map((p) => p.dataset.part)")
    assert [p for p in parts if p in ("who", "routines", "uses", "asks", "remembers", "end")] == ["who", "routines", "uses", "asks", "remembers", "end"]
    asks = lambda: {k["label"]: k["first"] for k in town.w.ask("GET", f"/bots/{town.ids[name]}/about")["asks"]}  # noqa: E731
    before = asks()
    page.locator(".ms-part[data-part=asks] .flip").first.tap()
    label = page.locator(".ms-part[data-part=asks] .flip").first.get_attribute("aria-label").removesuffix(" without asking")
    town.until(lambda: asks()[label] is not before[label])
    page.fill(".ms-keep .input", "We never call before 10")
    page.tap(".ms-keep >> text=Add")
    page.wait_for_selector(".ms-mem >> text=We never call before 10")
    page.tap(".ms-mem [aria-label='Take this out']")
    holds(page, "!document.querySelector('.ms-mem')")
    page.go_back()  # a page over the chat, so Back closes it
    holds(page, "!document.querySelector('.ms-side') && location.hash.indexOf('/about') < 0")
    assert page.is_visible(BOX)


# ---- 4. a job in the chat -------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", ["phone", "laptop"])
def test_a_plan_is_started_in_the_chat_and_its_result_stands_in_the_same_place(open_: Any, town: Town, size: str) -> None:
    name = town.new("Hello", "Hi.")
    job = town.w.ask("POST", "/jobs", {"goal": "Price the tape for next year", "room": town.ids[name]})
    page = open_(name, size)
    page.wait_for_selector(".ms-job")
    town.until(lambda: town.jobs.bells)  # the card listens
    town.jobs.run(4)
    page.wait_for_selector(".ms-plan li")
    page.evaluate("document.querySelector('.ms-job').mine = 1")
    plan = page.inner_text(".ms-job")
    assert "Read what is there" in plan and page.locator(".ms-job .btn--main").all_inner_texts() == ["Start"] and page.locator(".ms-job >> text=Change").count() == 1
    page.click(".ms-job >> text=Change")
    page.fill(".ms-change .input", "Also the Penang branch")
    page.click(".ms-change >> text=Change the plan")
    town.until(lambda: town.w.ask("GET", f"/jobs/{job['id']}")["state"] == "planning")
    town.jobs.run(4)
    page.wait_for_selector(".ms-plan >> text=Also the Penang branch")
    page.click(".ms-job .btn--main")
    page.wait_for_selector(".ms-job [data-st=working]")
    assert page.locator(".ms-plan").count() == 0
    for _ in range(80):
        if town.w.ask("GET", f"/jobs/{job['id']}")["state"] == "ready":
            break
        town.jobs.run(5)
    page.wait_for_selector(".ms-job .fcard")
    assert page.evaluate("[document.querySelectorAll('.ms-job').length, document.querySelector('.ms-job').mine]") == [1, 1]  # one card, from the plan to what came out
    assert "Ready" in page.inner_text(".ms-job")


# ---- 6. reading -----------------------------------------------------------------------------------------------


def test_new_words_have_a_line_and_you_can_jump_and_come_back(open_: Any, town: Town) -> None:
    name = town.new(*itertools.chain.from_iterable((f"Question {n}", WORDS.replace("Klang", f"Shop {n}")) for n in range(3)))
    seq = town.chat(name)["items"][3]["seq"]  # read as far as the second answer
    town.w.ask("POST", f"/bots/{town.ids[name]}/seen", {"seq": seq})
    page = open_()
    page.wait_for_selector(f"{row(town, name)}.is-new")
    page.click(row(town, name))
    page.wait_for_selector(".ms-new")
    holds(page, "(() => { const n = document.querySelector('.ms-new').getBoundingClientRect(), l = document.querySelector('.ms-log').getBoundingClientRect(); return n.top >= l.top && n.bottom < l.bottom; })()")  # opened where the unread begins
    assert "Shop 2" in page.evaluate("document.querySelector('.ms-new').nextElementSibling.innerText")
    top = page.evaluate("(Co.chat.open.log.box.scrollTop = 200, 200)")
    holds(page, "!document.querySelector('.say-down').hidden")
    page.click(".say-down")
    holds(page, "Co.chat.open.log.pinned && /Back/.test(document.querySelector('.say-down').textContent)")
    page.click(".say-down")
    page.wait_for_function("(top) => Math.abs(Co.chat.open.log.box.scrollTop - top) < 3", arg=top)
    town.until(lambda: next(b for b in town.w.ask("GET", "/bots") if b["name"] == name)["unread"] is False)  # it was seen to its end


def test_a_message_is_copied_answered_and_made_a_job(open_: Any, town: Town) -> None:
    name = town.new("How was the month?", WORDS)
    page = open_(name)
    page.wait_for_selector(".ms-said.is-last")
    page.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { window.copied = t; } }, configurable: true })")
    page.click(".ms-said.is-last [aria-label=Copy]")
    holds(page, "(window.copied || '').includes('RM 30,000')")
    page.click(".ms-said.is-last [aria-label='Answer this']")
    page.wait_for_selector(".say-quote")
    town.model.scripts[name] = ["Because of the rain."]
    page.fill(BOX, "Why did it fall?")
    page.press(BOX, "Enter")
    page.wait_for_selector(".ms-said >> text=Because of the rain.")
    said = town.yours(name)[-1]
    assert said.startswith("> Klang sold RM 30,000") and said.endswith("\n\nWhy did it fall?")
    assert page.locator(".ms-you blockquote").count() == 1
    page.evaluate("Co.jobs.make = (text, more) => { window.made = [text, more]; }")
    page.hover(".ms-you >> nth=0")
    page.click(".ms-you >> nth=0 >> [aria-label='What you can do with this']")
    page.click("[role=menu] >> text=Make it a job")
    assert page.evaluate("window.made") == ["How was the month?", {"room": town.ids[name]}]


def test_a_table_can_be_read_on_a_phone(open_: Any, town: Town) -> None:
    page = open_("Reports", "phone")
    page.wait_for_selector(".ms-table")
    wide = page.evaluate("(() => { const t = document.querySelector('.ms-table'), log = document.querySelector('.ms-log'); t.scrollLeft = 200; const first = t.querySelector('tbody td').getBoundingClientRect(), box = t.getBoundingClientRect(); return [t.scrollWidth > t.clientWidth, Math.round(first.left - box.left), log.scrollWidth <= log.clientWidth, document.documentElement.scrollWidth <= innerWidth]; })()")
    assert wide == [True, 0, True, True]  # it scrolls in itself, and the first column stays


# ---- 8. nothing said yet --------------------------------------------------------------------------------------


def test_an_empty_chat_offers_three_things_about_this_company(open_: Any, town: Town) -> None:
    page = open_("New start", "phone")
    holds(page, "document.querySelectorAll('.ms-ideas button').length === 3")
    ideas = page.locator(".ms-ideas b").all_inner_texts()
    assert any("sales.csv" in i or "stock.csv" in i for i in ideas) and "not done anything" not in page.inner_text(".ms-hello")
    town.model.scripts["New start"] = ["Tiles are short."]
    page.locator(".ms-ideas button").first.tap()
    page.wait_for_selector(".ms-said >> text=Tiles are short.")
    assert town.yours("New start") == [ideas[0]] and page.locator(".ms-hello").count() == 0


# ---- 9. speed, and nothing jumps ------------------------------------------------------------------------------


COUNT = """window.took = []; const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o); if (/\\/chat\\?n=/.test(String(u))) { const j = r.json.bind(r); r.json = async () => { const v = await j(), t = performance.now(); requestAnimationFrame(() => setTimeout(() => window.took.push(performance.now() - t))); return v; }; } return r; };"""


def test_a_chat_of_fifteen_hundred_messages_opens_at_once_and_older_ones_come_without_a_jump(open_: Any, town: Town) -> None:
    page = open_("New start", before="addEventListener('DOMContentLoaded', () => { " + COUNT + " });")
    best = []
    for _ in range(3):  # the best of three: this computer has other things to do
        page.evaluate("window.took = []")
        visit(page, town, "Archive")
        holds(page, "window.took.length > 0")
        best.append(page.evaluate("window.took[0]"))
        if best[-1] < 300:
            break
        page.reload()
        page.wait_for_selector(".ms-row")
        visit(page, town, "New start")
    assert min(best) < 300, best
    holds(page, "Co.chat.open.few === 0")  # the last ones are drawn first, the others of the sixty a moment later
    assert page.evaluate("[Co.chat.open.all.length, Co.chat.open.log.atEnd()]") == [60, True]
    # Somebody reads further up. The line in sight is measured when the page knows of it, and again when the older ones stand over it.
    held = page.evaluate("""async () => { const { log } = Co.chat.open, frame = () => new Promise(requestAnimationFrame); let more = 600;
        while (log.pinned && more--) { log.box.scrollTop = 500; await frame(); } const { el } = log.mark, top = el.getBoundingClientRect().top, was = Co.chat.open.all.length;
        while (Co.chat.open.all.length === was && more-- > 0) await frame(); await frame(); await frame(); return [was, Co.chat.open.all.length, Math.abs(el.getBoundingClientRect().top - top)]; }""")
    assert held[:2] == [60, 120] and held[2] < 2, held


@pytest.mark.parametrize("when", ["while only the last lines are drawn", "when all sixty are drawn"])
def test_whoever_goes_to_the_very_top_keeps_the_line_and_gets_the_older_ones(open_: Any, town: Town, when: str) -> None:
    """At the top stands "Older messages", and over it nothing can be scrolled. The line under it stays where it is, and the older ones come over it."""
    page = open_("New start", before="const wait = window.setTimeout; window.rest = []; window.setTimeout = (f, t, ...a) => t === 40 ? (rest.push(f), 0) : wait(f, t, ...a);")
    visit(page, town, "Archive")
    holds(page, "Co.chat.open.few > 0 && window.rest.length > 0")
    if when.startswith("when"):
        page.evaluate("rest.splice(0).forEach((f) => f())")
    held = page.evaluate("""async () => { const c = Co.chat.open, frame = () => new Promise(requestAnimationFrame), first = () => [...c.log.in.querySelectorAll('[data-say]')].find((x) => x.getBoundingClientRect().bottom > c.log.box.getBoundingClientRect().top), many = () => c.log.in.querySelectorAll('[data-say]').length;
        while (c.log.pinned) { c.log.box.scrollTop = 0; await frame(); } const el = first(), top = el.getBoundingClientRect().top, was = many(); rest.splice(0).forEach((f) => f());
        for (let i = 0; i < 600 && many() === was; i++) await frame(); await frame(); await frame(); return [many() > was, Math.abs(el.getBoundingClientRect().top - top), c.log.box.scrollTop > 900]; }""")
    assert held[0] and held[1] < 2 and held[2], held
    page.wait_for_timeout(400)
    assert page.evaluate("Co.chat.open.all.length") <= 120  # and not all fifteen hundred, one page after the other


LOOK = """() => { window.tops = []; const wire = new MessageChannel();
    wire.port1.onmessage = () => { const you = [...document.querySelectorAll('.ms-you')].at(-1), live = document.querySelector('.ms-live .ms-said__t') || document.querySelector('.ms-said.is-last .ms-said__t'), box = live?.getBoundingClientRect();
      if (/Once more/.test(you.innerText)) window.tops.push([Math.round(you.getBoundingClientRect().top), box?.height && /Ipoh/.test(live.innerText) ? Math.round(box.top) : null, box ? Math.round(box.height) : 0]); };
    const look = () => { wire.port2.postMessage(1); requestAnimationFrame(look); }; look(); }"""  # after each frame, when it is as it was painted


def test_your_words_and_the_answer_stay_where_they_are_while_it_writes(open_: Any, town: Town) -> None:
    name = town.new("How was the month?", WORDS)
    town.model.slow[name] = 0.05  # it writes word by word
    town.model.scripts[name] = [WORDS.replace("Klang", "Ipoh")]
    page = open_(name, "phone")
    page.wait_for_selector(".ms-said")
    page.evaluate(LOOK)
    write(page, "Once more, for Ipoh.")
    holds(page, "!document.querySelector('.ms-live') && /Ipoh sold[^]*Line 8 says/.test(document.querySelector('.ms-said.is-last').innerText)")
    page.wait_for_timeout(300)
    tops = page.evaluate("window.tops")
    yours, theirs = {t[0] for t in tops}, [t for t in tops if t[1] is not None]
    assert max(yours) - min(yours) <= 2, sorted(yours)
    assert len(theirs) > 5 and max(t[1] for t in theirs) - min(t[1] for t in theirs) <= 2, sorted({t[1] for t in theirs})
    high = [t[2] for t in theirs]
    assert high == sorted(high), high  # it only grows


def test_a_table_that_comes_in_letter_by_letter_never_blinks(open_: Any, town: Town) -> None:
    page = open_("Reports")
    seen = page.evaluate("""(text) => { const el = document.createElement('div'); el.className = 'ms-said__t'; document.querySelector('.say-in').append(el); const out = [];
      for (let n = 1; n <= text.length; n++) { Co.say.write(el, text.slice(0, n), true); out.push([el.querySelectorAll('tr').length, el.offsetHeight]); } Co.say.write(el, text); out.push([el.querySelectorAll('tr').length, el.offsetHeight]); el.remove(); return out; }""", WORDS.split("\n\nLine")[0])
    lines, high = [s[0] for s in seen], [s[1] for s in seen]
    assert lines == sorted(lines) and lines[-1] == 3 and high == sorted(high)  # a row is there when it is whole, and stays


def test_bold_words_stay_bold_while_more_words_come_in(open_: Any, town: Town) -> None:
    """The mark that ends them was taken for one that is still open, and the first one stood there as two stars."""
    page = open_("Reports")
    seen = page.evaluate("""(text) => { const out = [], end = text.lastIndexOf('**') + 2; for (let n = end; n <= text.length; n++) { const el = document.createElement('div'); el.append(...Co.rich(text.slice(0, n), true)); out.push([el.textContent.includes('*'), el.querySelector('b')?.textContent]); } return out; }""", "Klang sold **RM 30,000**, and Penang fell.")
    assert len(seen) > 10 and {tuple(x) for x in seen} == {(False, "RM 30,000")}


def test_a_page_that_is_asked_for_twice_at_once_is_there(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Good morning.")
    page = open_(name)
    page.evaluate("(id) => { Co.refresh(); Co.refresh(); Co.go('messages'); Co.go('messages/' + id); }", town.ids[name])
    page.wait_for_selector(".ms-said >> text=Good morning.")
    assert page.locator(".ms").count() == 1 and page.locator(".ms-row").count() > 1


def test_a_chat_you_come_back_to_is_there_at_once_with_a_line_where_the_new_begins(open_: Any, town: Town) -> None:
    name, other = town.new("Hello", "Good morning."), town.new("Hello", "Good evening.")
    page = open_(name)
    page.wait_for_selector(".ms-said >> text=Good morning.")
    visit(page, town, other)
    town.say(name, "Anything new?", "The truck is late.")
    page.route("**/chat?n=*", lambda r: (time.sleep(0.6), r.continue_())[1])
    page.evaluate("(to) => Co.go('messages/' + to)", town.ids[name])
    page.wait_for_selector(".ms-said >> text=Good morning.", timeout=600)  # before the server has answered
    page.wait_for_selector(".ms-said >> text=The truck is late.")
    assert "The truck is late." in page.evaluate("document.querySelector('.ms-new').nextElementSibling.innerText")


# ---- the states: no line, something failed, somebody who only reads ---------------------------------------------


def test_without_a_line_a_message_waits_and_goes_by_itself_once_and_in_order(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    town.model.scripts[name] = ["Got the first.", "Got the second."]
    page = open_(name, "phone")
    page.context.set_offline(True)
    write(page, "First things first")
    page.wait_for_selector(".ms-you.is-lost >> text=Waits for the connection")
    write(page, "Then the second")
    holds(page, "document.querySelectorAll('.ms-you.is-lost').length === 2")
    assert page.is_visible(".say-cut") and not page.is_visible(".co-offline")  # said in a row of its own, so nothing is covered
    kept = json.loads(page.evaluate("new Promise((k) => setTimeout(() => k(localStorage.getItem('netie:drafts')), 400))"))
    assert "First things first\n\nThen the second" in kept["of"].values()  # closing the app does not lose them
    page.context.set_offline(False)
    holds(page, "!document.querySelector('.is-lost')")
    town.until(lambda: len(town.yours(name)) == 3)
    town.idle(name)
    assert town.yours(name) == ["Hello", "First things first", "Then the second"]
    holds(page, "!document.querySelector('.say-cut').offsetHeight && !/First things/.test(localStorage.getItem('netie:drafts') || '')")


def test_a_chat_opened_without_a_line_keeps_its_box_and_lives_when_the_line_is_back(open_: Any, town: Town) -> None:
    """It could not be read, and a page that said so took the place of the whole chat, with the box somebody was writing in. And a chat that had
    been read before stood there, but heard nothing new after the line was back."""
    read, new = town.new("Hello", "Good morning."), town.new("Hello", "Hi.")
    page = open_(read, "phone")
    page.wait_for_selector(".ms-said >> text=Good morning.")
    page.evaluate("() => Co.go('messages')")
    page.wait_for_selector(".ms-row[data-id] >> visible=true")
    page.context.set_offline(True)
    page.evaluate("(to) => Co.go('messages/' + to)", town.ids[new])
    town.model.scripts[new] = ["Got it."]
    page.fill(BOX, "Written without a line")
    page.wait_for_timeout(700)  # it has tried to read the chat by now
    page.click(".ms-send")
    page.wait_for_selector(".ms-you.is-lost >> text=Waits for the connection")
    page.context.set_offline(False)
    page.wait_for_selector(".ms-said >> text=Hi.")  # what was said before
    page.wait_for_selector(".ms-said >> text=Got it.")
    assert town.yours(new) == ["Hello", "Written without a line"]

    page.context.set_offline(True)
    page.evaluate("(to) => Co.go('messages/' + to)", town.ids[read])
    page.wait_for_selector(".ms-said >> text=Good morning.")
    page.wait_for_timeout(500)
    page.context.set_offline(False)
    page.wait_for_timeout(1500)
    town.say(read, "Anything new?", "The truck is late.")
    page.wait_for_selector(".ms-said >> text=The truck is late.")


def test_what_you_send_before_the_chat_was_read_goes_out_with_its_file(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    page, held = open_("New start"), []
    page.route(re.compile(r"/chat\?n=60&unread|/pack\?.*chat%3Fn%3D60%26unread"), lambda r: held.append(r) if not town.free else r.continue_())
    town.free = False
    page.evaluate("(to) => Co.go('messages/' + to)", town.ids[name])
    page.wait_for_function("(id) => Co.chat.open?.id === id", arg=town.ids[name])
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the chat was not asked for"
    town.model.scripts[name] = ["I see it."]
    page.locator(".ms-write input[type=file]").first.set_input_files({"name": "early.txt", "mimeType": "text/plain", "buffer": b"Total RM 12.40"})
    write(page, "Look at this early one")
    page.wait_for_selector(".ms-you >> text=Look at this early one")
    page.wait_for_timeout(300)
    town.free = True
    for r in held:
        r.continue_()
    page.wait_for_selector(".ms-said >> text=I see it.")
    assert page.locator(".ms-you >> text=Look at this early one").count() == 1 and page.locator(".ms-you .ms-chip >> text=early.txt").count() == 1
    assert "Not sent" not in page.inner_text(".ms-log")


def test_words_that_never_went_out_are_in_the_box_when_the_app_is_opened_again(open_: Any, town: Town) -> None:
    name = town.new("Hello", "Hi.")
    page = open_(name)
    page.route("**/messages", lambda r: r.abort())
    write(page, "Do not lose me")
    page.wait_for_selector(".ms-you.is-lost")
    page.wait_for_timeout(400)
    page.reload()
    page.wait_for_selector(BOX)
    holds(page, "document.querySelector('.ms-write textarea').value === 'Do not lose me'")
    assert town.yours(name) == ["Hello"]


def test_a_helper_that_failed_tries_again_without_a_new_message(open_: Any, town: Town) -> None:
    from CortexOS.crew.llm import LLMError

    name = town.new("Three posts for next week.", [LLMError("the provider said 500")])
    page = open_(name)
    page.wait_for_selector(".ms-over.is-last >> text=Not finished")
    assert "500" not in page.inner_text(".ms-log")  # in words for a person
    town.model.scripts[name] = ["Three posts, here they are."]
    page.click(".ms-over >> text=Try again")
    page.wait_for_selector(".ms-said >> text=Three posts, here they are.")
    assert town.yours(name) == ["Three posts for next week."]


def test_who_only_reads_sees_everything_and_presses_nothing(open_: Any, town: Town) -> None:
    page = open_("New start")
    page.evaluate("Co.access = { id: 'v1', name: 'Vera', role: 'viewer', money: true, activity: true }")
    for name in ("Office", "Accounts", "Reports"):
        visit(page, town, name)
        page.wait_for_selector(".say-only")
        assert page.locator(".ms-chat:not(.ms-chat--none) :is(.say-box, .say-halt, .ask-y button, .ask-q .choice, .ms-good)").count() == 0
    visit(page, town, "Accounts")
    page.wait_for_selector(".ask-q")
    assert "Leave them out today" in page.inner_text(".ask-q") and "Waits for an answer" in page.inner_text(".ask-q")
    assert "Needs you" not in page.inner_text(".ms-top")
