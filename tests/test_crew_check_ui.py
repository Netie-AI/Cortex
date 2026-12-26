"""The page that checks, in a real browser: keys, one thumb, what is shown again, and the end. Skipped without Chromium."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import company, pointer_hands, tables_store
from tests import crew_check_dev as dev
from tests.crew_joined import Joined
from tests.test_crew_joined_ui import Seen, browser  # noqa: F401


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    pointer_hands._moved = 0.0
    yield made
    made.close()


def opened(app: Joined, browser: Any, who: Any = None, wide: int = 1366, to: str = "#/check") -> Seen:  # noqa: F811
    got = Seen(app, browser, who or app.owner, wide)
    got.go(to, ".ck-in h1, .ck-all, .page--check .blank")
    return got


def title(page: Any) -> str:
    return str(page.inner_text(".ck-in h1"))


def settle(page: Any) -> None:
    page.wait_for_timeout(420)  # a press before somebody could have read it does not count


def wait_title(page: Any, words: str) -> None:
    page.wait_for_function("(w) => document.querySelector('.ck-in h1')?.textContent.includes(w)", arg=words, timeout=10000)
    settle(page)


def test_from_home_through_everything_with_the_keyboard_and_what_became_of_it(app: Joined, browser: Any) -> None:  # noqa: F811
    ids = dev.fill(app, mail=False)
    got = Seen(app, browser, app.owner)
    page = got.go("#/today", ".q li[data-id]")
    page.wait_for_selector(".q li[data-id^=n]")
    n = page.locator(".q li[data-id]").count()
    page.click(".brief__check >> text=Review")
    page.wait_for_selector(".ck-in h1")
    assert page.inner_text(".ck-count b") == f"1 of {n}"
    keys = {"question": "1", "stock": "n", "approval": "n", "run": "y", "card": "y", "event": "y", "table": "y", "doc": "y", "task": "y", "deal": "e"}
    seen: list[str] = []
    for _ in range(n):
        settle(page)
        kind, was = str(page.get_attribute(".ck", "data-kind")), title(page)
        seen.append(kind)
        page.keyboard.press(keys[kind])
        if keys[kind] == "n":
            page.wait_for_selector(".ck-ask textarea")
            page.keyboard.type("Not now")
            page.keyboard.press("Enter")
        page.wait_for_function("(t) => document.querySelector('.ck-in--end') || document.querySelector('.ck-in h1').textContent !== t", arg=was, timeout=15000)
    assert sorted(seen) == sorted(keys)
    page.wait_for_selector(".ck-in--end")
    text = page.inner_text(".ck-main")
    assert "That was everything." in text and "You said yes to" in text and "You said no to" in text and "You answered" in text and "For later" in text and "Not now" in text
    from CortexOS.crew import calendar_store, docs_store

    assert company.live.get("tasks", ids["task"])["status"] == "done" and "4 degrees" in json.dumps(docs_store.current().get(ids["doc"])["blocks"]) and not calendar_store.current().suggestions("")
    assert app.owner.get("/crew/stock/suggestions").json()["suggestions"] == [] and app.crew.store.get_confirm(ids["confirm"])["status"] == "denied"
    page.reload()  # a reload in the middle or at the end loses nothing of what was said
    page.wait_for_selector(".ck-in--end")
    assert "Nothing waits for you." in title(page) and "Earlier today" in page.inner_text(".ck-main")
    assert got.wrong == []


def test_a_change_meanwhile_is_shown_again_and_a_second_quick_press_says_yes_to_nothing_unseen(app: Joined, browser: Any) -> None:  # noqa: F811
    table = dev.supplier_table(app)
    dev.table_change(app, table)
    company.live.create("tasks", {"title": "Call Mei", "due_on": "2020-01-01"}, "Olga")
    got = opened(app, browser)
    page = got.page
    wait_title(page, "Stock clerk wants to change 1 row")
    tables_store.current().edit(table["id"], "Ben Member", changes=[{"row": table["rows"]["Tan Fasteners"], "set": {table["cols"]["Phone"]: "03-555 0999"}}], sure=True)
    page.keyboard.press("y")
    page.wait_for_selector(".ck-say >> text=This changed while you looked at it, so nothing was done")
    assert "It is 03-555 0999 now, so it stays" in page.inner_text(".ck-main") and "What a yes does" in page.inner_text(".ck-side")
    settle(page)
    page.keyboard.press("y")
    page.keyboard.press("y")  # twice, as an impatient hand does
    wait_title(page, "Call Mei")
    assert [t["status"] for t in company.live.find("tasks", limit=5)["items"]] == ["todo"]
    page.keyboard.press("z")
    wait_title(page, "Stock clerk") if page.locator(".ck[data-kind=table]").count() else page.wait_for_timeout(300)
    assert page.locator(".ck-last").inner_text().find("Stock clerk") >= 0 or page.locator("#said").is_visible()
    assert not [w for w in got.wrong if "409" not in w]


def test_a_press_in_the_moment_the_next_thing_comes_is_not_for_it(app: Joined, browser: Any) -> None:  # noqa: F811
    for n in ("One", "Two", "Three"):
        company.live.create("tasks", {"title": f"Call {n}", "due_on": "2020-01-01"}, "Olga")
    got = opened(app, browser)
    page = got.page
    settle(page)
    was = title(page)
    page.evaluate("""() => { const at = () => document.querySelector('.ck-in h1')?.textContent, first = at();
      const eye = new MutationObserver(() => { if (at() && at() !== first) { eye.disconnect(); requestAnimationFrame(() => { window.pressed = 1; document.dispatchEvent(new KeyboardEvent('keydown', { key: 'y', bubbles: true })); document.querySelector('[data-k=ck-yes]').click(); }); } });
      eye.observe(document.querySelector('.ck'), { childList: true, subtree: true }); }""")
    page.keyboard.press("y")
    page.wait_for_function("() => window.pressed === 1")
    page.wait_for_timeout(900)
    left = [t["title"] for t in company.live.find("tasks", limit=5)["items"] if t["status"] == "todo"]
    assert len(left) == 2 and title(page) in left and title(page) != was
    settle(page)
    page.keyboard.press("y")  # and once it can have been read, it counts
    page.wait_for_function("(t) => document.querySelector('.ck-in h1').textContent !== t", arg=title(page))
    assert got.wrong == []


def test_what_netie_has_ready_is_counted_from_the_start_however_slowly_it_says_so(app: Joined, browser: Any) -> None:  # noqa: F811
    dev.fill(app, mail=False)
    got = Seen(app, browser, app.owner)
    page = got.page
    page.add_init_script("const real = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/netie/dock')) await new Promise((r) => setTimeout(r, 600)); return real(u, o); };")
    page.goto(app.base + "/app#/check")
    page.wait_for_selector(".ck-in h1")
    assert page.inner_text(".ck-count b") == "1 of 10"


def test_a_page_asked_for_twice_while_it_is_made_is_not_left_empty(app: Joined, browser: Any) -> None:  # noqa: F811
    dev.fill(app, mail=False)
    got = Seen(app, browser, app.owner)
    page = got.page
    page.goto(app.base + "/app#/today")
    page.wait_for_selector(".q li[data-id^=n]")
    page.evaluate("""() => { const real = Co.home.list; let n = 0; Co.home.list = async () => { const first = !n++, got = await real(); if (first) await new Promise((r) => setTimeout(r, 900)); return got; };
      const one = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/check/one')) await new Promise((r) => setTimeout(r, 900)); return one(u, o); };
      location.hash = '#/check'; setTimeout(() => dispatchEvent(new HashChangeEvent('hashchange')), 200); }""")
    page.wait_for_selector(".ck-in h1", timeout=8000)
    assert page.locator(".page--check").count() == 1 and page.inner_text(".ck-count b") == "1 of 10"
    assert got.wrong == []


def test_somebody_else_answers_while_it_is_open(app: Joined, browser: Any) -> None:  # noqa: F811
    table = dev.supplier_table(app)
    dev.table_change(app, table)
    ref = app.owner.get("/crew/check/more").json()["items"][0]["ref"]
    got = opened(app, browser, app.ann)
    page = got.page
    settle(page)
    assert dev.press(app.ben, dev.look(app.ben, ref)).status_code == 200
    page.wait_for_selector(".ck-over >> text=Ben Member answered this", timeout=9000)  # without a press: the page asks by itself
    assert page.locator("[data-k=ck-yes]").count() == 0
    settle(page)
    page.keyboard.press("Enter")
    page.wait_for_selector(".ck-in--end >> text=Settled without you")
    assert got.wrong == []


def test_what_goes_out_needs_the_key_twice_and_the_hand_once(app: Joined, browser: Any) -> None:  # noqa: F811
    app.connect()
    from CortexOS.crew import mail

    mail.current().undo_s = 30
    made = app.owner.post("/crew/mail/drafts", json={"to": [["Mei", "mei@limandsons.example"]], "subject": "Chairs", "body": "Hello Mei."}).json()
    got = opened(app, browser, to=f"#/check?at=draft/{made['id']}")
    page = got.page
    wait_title(page, "A mail to Mei is ready")
    page.keyboard.press("y")
    page.wait_for_selector(".ck-yes.is-armed")
    assert mail.current().own_drafts()["sends"] == []
    settle(page)
    page.keyboard.press("y")
    app.until(lambda: mail.current().own_drafts()["sends"])
    page.wait_for_selector(".ck-last >> text=Take back")
    page.click(".ck-last button")
    app.until(lambda: mail.current().own_drafts()["sends"] == [])
    assert got.wrong == []


def test_some_rows_and_a_no_with_words_for_the_helper(app: Joined, browser: Any) -> None:  # noqa: F811
    table = dev.supplier_table(app)
    dev.table_change(app, table)
    got = opened(app, browser)
    page = got.page
    wait_title(page, "Stock clerk")
    page.locator(".ck-item .check").first.uncheck()
    assert "Only 1 of 2" in page.inner_text(".ck-will")
    page.click("[data-k=ck-yes]")
    page.wait_for_selector(".ck-say >> text=The ones you left out still wait")
    assert len(tables_store.current().all("SELECT id FROM rows WHERE table_id = ? AND gone_at IS NULL", (table["id"],))) == 4
    settle(page)
    app.model.room = ["I will ask Tan."]
    page.keyboard.press("n")
    assert "Stock clerk gets this line as your next message." in page.inner_text(".ck-ask")
    page.keyboard.type("Ask Tan for it in writing")
    page.keyboard.press("Enter")
    page.wait_for_selector(".ck-in--end")
    space = dev.helper(app, "Stock clerk")
    app.idle(space)
    assert any("Ask Tan for it in writing" in m["content"] for m in app.crew.store.list_messages(space, limit=100) if m["role"] == "user")
    assert got.wrong == []


def test_several_at_once_only_where_it_may_and_with_all_of_them_in_view(app: Joined, browser: Any) -> None:  # noqa: F811
    dev.fill(app, mail=False)
    got = opened(app, browser, to="#/check/all")
    page = got.page
    page.click("text=Say yes to several")
    page.wait_for_selector(".ck-pickme")
    lines = page.locator(".ck-pickme li").all_inner_texts()
    assert len(lines) == 5 and any("03-555 0101 to 03-555 0177" in x for x in lines) and not any("Which supplier" in x or "web page" in x or "Northgate" in x for x in lines)
    page.click("text=Only one by one")
    assert "Which supplier first?" in page.inner_text(".ck-many .ck-part") and page.locator(".box__do .btn--main").is_disabled()
    boxes = page.locator(".ck-pickme .check")
    boxes.nth(1).check()
    boxes.nth(2).check()
    page.click("text=Yes to these 2")
    page.wait_for_function("() => document.querySelectorAll('.ck-pickme .is-ok').length === 2")
    page.click(".box__do >> text=Close")
    page.wait_for_function("() => document.querySelector('.lead')?.textContent.startsWith('8 ')")
    assert got.wrong == []


def test_nothing_one_and_two_thousand(app: Joined, browser: Any) -> None:  # noqa: F811
    got = opened(app, browser)
    page = got.page
    page.wait_for_selector(".ck-in--end")
    assert title(page) == "Nothing waits for you." and page.locator(".ck-do .btn").count() == 0
    company.live.create("tasks", {"title": "Call Mei", "due_on": "2020-01-01"}, "Olga")
    page = got.go("#/today", ".brief__check >> text=Review")
    page.click(".brief__check")
    wait_title(page, "Call Mei")
    assert page.inner_text(".ck-count b") == "1 of 1"
    dev.many(app, 1999)
    page.reload()
    page.wait_for_selector(".ck-in h1")
    assert page.inner_text(".ck-count b") == "1 of 2,000"
    settle(page)
    took = page.evaluate("async () => { const t = performance.now(), was = document.querySelector('.ck-in h1').textContent; document.querySelector('[data-k=ck-yes]').click(); while (document.querySelector('.ck-in h1').textContent === was) await new Promise((r) => setTimeout(r, 10)); return performance.now() - t; }")
    assert took < 2500, took
    page = got.go("#/check/all", ".ck-all")
    assert page.locator(".ck-all li button").count() == 100 and "1,999 things wait for you." in page.inner_text(".head")
    assert got.wrong == []


def test_a_campaign_that_waits_is_one_thing_on_the_list_and_never_a_dead_end(app: Joined, browser: Any) -> None:  # noqa: F811
    """It stands on the board of Jobs too. Its question has a place of its own on the list; what else it waits for is shown as its card."""
    from CortexOS.crew import trail

    app.owner.post("/crew/trail/campaign", json={"offer": "Free delivery until the end of the month"})
    one = app.until(lambda: next((t for t in app.owner.get("/crew/trail?kind=campaign").json()["items"] if t["ask"]), None))
    assert [(j["kind"], j["state"]) for j in app.owner.get("/crew/jobs").json()["jobs"]] == [("campaign", "needs_you")]
    got = opened(app, browser)
    page = got.page
    waits = "async () => (await Co.home.list()).map((x) => [x.ref, x.open])"
    assert page.evaluate(waits) == [[f"trail/{one['id']}", f"trail/{one['id']}"]] and page.inner_text(".ck-count b") == "1 of 1"
    trail.current().move(one["id"], "message", trail.DONE)
    trail.current().move(one["id"], "send", trail.NEEDS_YOU, note="The draft is ready.")
    assert page.evaluate(waits) == [["", f"trail/{one['id']}"]]
    page.goto("about:blank")
    got.go("#/check", ".ck-plain .jb-card")
    assert title(page) == one["title"] and "not here any more" not in page.inner_text(".ck") and page.get_attribute(".ck-do a", "href") == f"#/trail/{one['id']}"
    assert got.wrong == []


def test_one_thumb_on_a_phone(app: Joined, browser: Any) -> None:  # noqa: F811
    dev.fill(app, mail=False)
    got = opened(app, browser, wide=390)
    page = got.page
    for _ in range(10):
        settle(page)
        if page.locator(".ck-in--end").count():
            break
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.ck-body').scrollWidth <= innerWidth"), title(page)
        small = page.evaluate("[...document.querySelectorAll('.ck button, .ck a, .ck summary')].filter((b) => b.offsetParent && !b.matches('.ln') && !b.closest('.ck-table, .ck-text, .ck-side p, .ck-file, .ck-links, .ck-did, h4') && b.getBoundingClientRect().height < 36).map((b) => b.textContent)")
        assert small == [], (title(page), small)
        assert page.evaluate("getComputedStyle(document.getElementById('bar')).backgroundColor") == "rgba(0, 0, 0, 0)", "the strip at the top lies over where one is, and over the way home"
        yes = page.locator("[data-k=ck-yes]")
        if yes.count():
            box = yes.bounding_box()
            assert box["y"] + box["height"] <= page.evaluate("innerHeight") and box["y"] > page.evaluate("innerHeight") * 0.7 and box["width"] > 300
        page.click("[data-k=ck-later]")
    page.wait_for_selector(".ck-in--end")
    assert "The rest waits until tomorrow." in title(page)
    assert got.wrong == []


def test_a_reader_sees_and_presses_nothing_and_hostile_words_stay_words(app: Joined, browser: Any) -> None:  # noqa: F811
    table = dev.supplier_table(app)
    bad = "<img src=x onerror=\"window.hacked=1\">" + "W" * 400
    tables_store.current().suggest(table["id"], bad[:250], [{"row": table["rows"]["Lee Packaging"], "set": {"Name": bad}}], "helper:Stock clerk")
    vic = app.vic.get("/crew/signin/me").json()["person"]["id"]
    assert app.owner.patch(f"/crew/signin/people/{vic}", json={"activity": False}).status_code == 200  # crew_joined gives Vic both
    assert app.vic.get("/crew/check").status_code == 403  # Check reads out what was done, so it goes with the activity log
    assert app.owner.patch(f"/crew/signin/people/{vic}", json={"activity": True}).status_code == 200
    got = opened(app, browser, app.vic)
    page = got.page
    wait_title(page, "Stock clerk")
    assert page.locator("[data-k=ck-yes], [data-k=ck-no], [data-k=ck-change]").count() == 0 and "You can look here but not answer" in page.inner_text(".ck-side")
    assert page.evaluate("window.hacked") is None and page.locator(".ck img").count() == 0 and "<img src=x" in page.inner_text(".ck-main")
    assert page.evaluate("document.querySelector('.ck-main').scrollWidth <= document.querySelector('.ck-main').clientWidth")
    for k in ("y", "n", "c"):
        page.keyboard.press(k)
    assert page.locator(".ck-ask").count() == 0
    assert not [w for w in got.wrong if "403" not in w]  # the mailbox says no to a reader, as it does on Home


def test_without_a_connection_nothing_is_said_to_be_done(app: Joined, browser: Any) -> None:  # noqa: F811
    task = company.live.create("tasks", {"title": "Call Mei", "due_on": "2020-01-01"}, "Olga")["id"]
    got = opened(app, browser)
    page = got.page
    settle(page)
    got.window.set_offline(True)
    page.keyboard.press("y")
    page.wait_for_selector(".ck-say >> text=Not done.")
    assert title(page) == "Call Mei" and company.live.get("tasks", task)["status"] == "todo"
    got.window.set_offline(False)
    page.wait_for_timeout(1500)  # the page reads its list again now; what is on the screen stays, and so does the line that says it was not done
    assert "Not done." in page.inner_text(".ck-say")
    page.keyboard.press("y")
    page.wait_for_selector(".ck-in--end")
    assert company.live.get("tasks", task)["status"] == "done"
