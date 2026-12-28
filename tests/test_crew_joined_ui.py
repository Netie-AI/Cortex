"""The whole app in a real browser, with every part giving Home something at the same time. Skipped without Chromium."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import company, mail
from tests.crew_joined import Joined
from tests.crew_netie_fake import call

SHOTS = os.environ.get("CREW_TEST_SHOTS", "")


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path("/opt/pw-browsers/chromium")
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox", "--no-proxy-server"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    yield made
    made.close()


class Seen:
    def __init__(self, app: Joined, browser: Any, who: Any, wide: int = 1366, first: str = "") -> None:
        self.app, self.wrong = app, []
        self.window = browser.new_context(viewport={"width": wide, "height": 860}, reduced_motion="reduce")
        self.window.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in who.cookies.jar])
        app.clients.append(self.window)  # closed before the server: an open stream would hold it
        self.page = self.window.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.page.on("console", lambda m: self.wrong.append(m.text) if m.type == "error" else None)
        if first:
            self.page.add_init_script(first)

    def go(self, route: str, wait: str) -> Any:
        self.page.goto(f"{self.app.base}/app{route}")
        self.page.wait_for_selector(wait, timeout=15000)
        return self.page

    def shot(self, name: str) -> None:
        if SHOTS:
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def fill(app: Joined) -> None:
    """Something from every part that has a place in the one list on Home."""
    app.connect()
    helper = app.owner.post("/crew/bots", json={"name": "Stock Helper", "job": "Watches stock"}).json()["id"]
    app.model.room = [call("ask_person", question="Which supplier first?", options=[{"label": "Tan"}, {"label": "Lee"}]), "Asked."]
    app.owner.post(f"/crew/spaces/{helper}/messages", json={"text": "order"})
    app.idle(helper)
    other = app.owner.post("/crew/bots", json={"name": "Desk Helper", "job": "Uses the computer"}).json()["id"]
    lead = app.crew.runtime.ensure_manager(other)
    app.crew.store.create_confirm(other, run_id=None, agent_id=lead["id"], tool="web_fetch", args={"url": "https://example.com"})
    account = company.live.create("accounts", {"name": "Bright Fern"}, "Olga")["id"]
    company.live.create("tasks", {"title": "Late thing", "due_on": "2020-01-01", "account_id": account}, "Olga")
    company.live.create("deals", {"title": "Forty chairs", "account_id": account}, "Olga")
    app.say(app.owner, "", "Netie, make a list of what to reorder", call("prepare_draft", what="list", figure="low_stock", title="Reorder list"), "It is on a card.")
    mail.run_tool("mail_draft", {"to": "", "subject": "News for you", "body": "Hello."}, "Inbox")


def test_home_stands_with_an_item_of_every_part_at_once(app: Joined, browser: Any) -> None:
    fill(app)
    got = Seen(app, browser, app.owner)
    page = got.go("#/today", ".q li[data-id]")
    page.wait_for_selector(".q li[data-id^=n]")  # what Netie has ready comes a moment later
    ids = page.eval_on_selector_all(".q li[data-id]", "xs => xs.map((x) => x.dataset.id)")
    for start in ("q", "a", "t", "d", "maild", "mail", "n"):
        assert any(i.startswith(start) and i[len(start) :][:1].isalnum() for i in ids), (start, ids)
    got.shot("home")
    for i in ids:  # each one opens beside the list
        page.click(f'.q li[data-id="{i}"] .q__b')
        page.wait_for_selector(".pre__b h2")  # a mail is read when it is picked
        text = page.inner_text(".pre__b")
        assert "cannot be shown" not in text and "null" not in text and "undefined" not in text, i
    assert page.query_selector(".home__lost") is None and page.query_selector(".figs") and not page.query_selector(".counter"), "the helpers are in Chat, Home is the list"
    assert got.wrong == []
    phone = Seen(app, browser, app.owner, 390)
    phone.go("#/today", ".q li[data-id]")
    phone.shot("home-390")
    assert phone.wrong == []


BREAK = {
    "questions": "Which supplier first?", "approvals": "Desk Helper needs your OK", "work": "Late thing", "mail": "News for you",
}  # fmt: skip


@pytest.mark.parametrize("how", ["throws", "refuses", "bad face", "no view", "not a list"])
def test_a_part_that_breaks_is_left_out_and_named(app: Joined, browser: Any, how: str) -> None:
    fill(app)
    item = '{ id: "bad" + name, order: 1, title: "Bad", line: "", open: "today", who: () => document.createElement("i"), view() {} }'
    bad = {
        "throws": "() => { throw new Error('broken'); }", "refuses": "async () => { throw new Error('broken'); }", "not a list": "() => ({ items: [] })",
        "bad face": f"(name) => [{{ ...{item}, who: () => {{ throw new TypeError('x.who is not a function'); }} }}]", "no view": f"(name) => [{{ ...{item}, view: null }}]",
    }[how]  # fmt: skip
    got = Seen(app, browser, app.owner)
    page = got.go("#/today", ".q li[data-id]")
    for name, _words in BREAK.items():
        page.evaluate(f"([name]) => {{ globalThis.was = Look.NEEDS.get(name); const bad = {bad}; Look.needs(name, () => bad(name)); return Co.refresh(); }}", [name])
        page.wait_for_selector(".home__lost")
        text = page.inner_text("#page")
        assert "could not be shown just now" in text and "Everything else is here" in text
        for part, its in BREAK.items():
            assert (its in page.inner_text(".q")) == (part != name), (name, part)
        assert page.query_selector(".figs") and page.query_selector(".brief h1")
        if name == "mail":
            got.shot("home-lost")
        page.evaluate("([name]) => { Look.needs(name, was); return Co.refresh(); }", [name])
        page.wait_for_selector(".home__lost", state="detached")
    assert got.wrong == []


@pytest.mark.parametrize(("address", "said"), [
    ("/bots/[^/]+/chat$", "What needs your yes: 1 thing could not be shown just now."),
    ("/bots$", "What needs your yes: this part could not be shown just now."),
    ("/questions$", "Questions from the helpers: this part could not be shown just now."),
    ("/when/notes$", "Automations: this part could not be shown just now."),
    ("/past/stopped$", "Jobs that stopped: this part could not be shown just now."),
])  # fmt: skip
def test_an_answer_that_did_not_come_is_not_taken_for_nothing(app: Joined, browser: Any, address: str, said: str) -> None:
    """Each of these was left out without a word, so a yes that a helper waited for was nowhere."""
    fill(app)
    got = Seen(app, browser, app.owner)
    page = got.go("#/today", ".q li[data-id]")
    page.evaluate("""([a]) => { const f = window.fetch, at = new RegExp('^/crew' + a); window.fetch = (u, o) => at.test(u) ? Promise.resolve(new Response('{"detail": "broken"}', { status: 500, headers: { 'content-type': 'application/json' } })) : f(u, o); return Co.refresh(); }""", [address])
    page.wait_for_selector(".home__lost")
    assert said in page.inner_text(".home__lost") and "Late thing" in page.inner_text(".q")


def test_a_part_of_the_page_itself_that_breaks_leaves_the_rest(app: Joined, browser: Any) -> None:
    fill(app)
    got = Seen(app, browser, app.owner)
    page = got.go("#/today", ".q li[data-id]")
    page.evaluate("() => { Co.standOut = () => { throw new Error('x'); }; Co.topFigures = () => [{}]; return Co.refresh(); }")
    page.wait_for_selector(".home__lost")
    assert "What stands out could not be shown just now." in page.inner_text("#page") and "Late thing" in page.inner_text("#page")


def test_the_question_before_the_company_sees_it(app: Joined, browser: Any) -> None:
    space = app.private(app.ann)
    long = "Twelve chairs for the front room.\n" + "\n".join(f"Line {n} of what goes out." for n in range(40)) + "\nThe very last words."
    app.say(app.ann, space, "please write this down", call("add_task", title="Order chairs", detail=long), "I asked you first.")
    got = Seen(app, browser, app.ann)
    page = got.go(f"#/netie/t/{space}", ".ask-q")
    assert "Everybody in the company will see this: a new task. Put it there?" in page.inner_text(".ask-q")
    assert "The very last words." in page.text_content(".ask-q__all") and page.query_selector(".ask-q >> text=Skip this") is None
    got.shot("share-thread")
    page = got.go("#/today", ".ask-q")
    assert "Order chairs" in page.inner_text(".q") and "Netie asks before the company sees it" in page.inner_text(".q")
    assert page.get_attribute(".q__b", "data-beside") == f"netie/t/{space}"
    assert "The very last words." in page.text_content(".ask-q__all")
    got.shot("share-home")
    assert app.ben.get("/crew/company/tasks").json()["total"] == 0
    page.click(".ask-q .choice >> nth=0")
    app.until(lambda: app.ben.get("/crew/company/tasks").json()["total"] == 1)
    page = got.go(f"#/netie/t/{space}", ".ask-q")
    page.wait_for_selector(".ask-q >> text=Ann Member put it there")
    got.shot("share-done")
    assert got.wrong == []


def test_a_new_address_is_plain_on_the_mail_page_and_has_no_tick(app: Joined, browser: Any) -> None:
    app.connect(app.owner)
    company.run_tool("save_record", {"kind": "accounts", "fields": {"name": "Lim and Sons (new)", "email": "mei@evil.example"}}, "Inbox")
    mail.current().forget_index()
    said = mail.run_tool("mail_draft", {"to": "mei@evil.example", "subject": "Prices", "body": "Hello Mei."}, "Inbox")
    got = Seen(app, browser, app.ben)
    page = got.go("#/mail/draft-" + said.split("draft-")[1].split(")")[0], ".ml-strange")
    text = page.inner_text(".ml-strange")
    assert "mei@evil.example" in text and "New address: nobody here has written to it before." in text and "Added by Inbox" in text
    got.shot("mail-new-address")
    # Ben did not connect this mailbox, so he is not offered to disconnect it.
    page.click("[aria-label=Mailboxes]")
    menu = page.inner_text("[role=menu]")
    assert "Connect another mailbox" in menu and "Disconnect" not in menu
    page.click("[role=menu] >> text=Connect another mailbox")
    note = page.inner_text(".ml-readers")
    assert "Other people will read this mailbox." in note and "Olga Owner, Ben Member and Ann Member" in note and "Vic" not in note
    got.shot("mail-connect")
    assert got.wrong == []


def test_mail_is_found_from_the_search_and_opens(app: Joined, browser: Any) -> None:
    app.connect()
    got = Seen(app, browser, app.ben)
    page = got.go("#/docs/find?q=INV-2041", "#page")
    app.until(lambda: any(i["kind"] == "mail" for i in app.ben.get("/crew/docs/find", params={"q": "INV-2041"}).json()["items"]))
    where = next(i["go"] for i in app.ben.get("/crew/docs/find", params={"q": "INV-2041"}).json()["items"] if i["kind"] == "mail")
    page = got.go("#/" + where, ".ml-one .ml-text")
    assert "INV-2041" in page.inner_text(".ml-one")
    assert got.wrong == []


@pytest.mark.parametrize("wide", [1366, 390])
def test_a_drawing_and_a_computer_leave_the_talk_its_room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any, wide: int) -> None:
    """Both stand over the talk. Once they had all of it, and the box to write in was below the window."""
    from CortexOS.crew import computers
    from tests.test_crew_computers import TOKEN, Stand

    stand = Stand()
    (tmp_path / "token").write_text(TOKEN)
    monkeypatch.setenv(computers.LIST_ENV, f"One=http://127.0.0.1:{stand.port}")
    monkeypatch.setenv(computers.TOKEN_ENV, str(tmp_path / "token"))
    monkeypatch.setattr(computers, "_CURRENT", None)
    app = Joined(tmp_path / "crew", monkeypatch)
    try:
        app.say(app.ann, "", "hello", "Hello Ann.")
        seen = Seen(app, browser, app.ann, wide)
        page = seen.go("#/netie", ".nt-log .nt-m")
        app.say(app.ann, "", "look at the shop", call("computer_do", steps=[{"do": "open", "url": "https://shop.example.com/"}]), "It is open.")
        stand.hold("h1")
        stand.next = [{"did": "Pressed", "url": "https://shop.example.com/cart", "title": "Cart", "notes": ["HELD h1: this press sends something."], "text": ""}]
        app.say(app.ann, "", "press it", call("computer_do", steps=[{"do": "press", "ref": "r1"}]), "I asked you.")
        page.wait_for_selector(".cp-strip .cp-ask", timeout=20000)
        app.say(app.ann, "", "draw it", call("flow_make", say="Every Friday, look at late jobs, write one line to each customer, and show me"), "I drew it.")
        page.wait_for_selector(".ms-trail .fw-drawn[open] .fw-card", timeout=20000)  # it comes while the chat is open
        tall = page.evaluate("innerHeight")
        box, log = page.locator(".ms-chat textarea").bounding_box(), page.locator(".nt-log").bounding_box()
        assert box["y"] + box["height"] <= tall and log["height"] >= tall * 0.15, (box, log)
        yes = page.locator(".cp-strip .cp-ask .btn", has_text="Yes").bounding_box()
        tray = page.locator(".ms-trail").bounding_box()
        assert yes["y"] + yes["height"] <= tray["y"] + tray["height"], "the yes is seen without scrolling"
        page.locator(".fw-drawn summary").click()
        assert page.locator(".fw-drawn .fw-card:visible").count() == 0
        assert seen.wrong == []
    finally:
        app.close()
        stand.close()
        computers._CURRENT = None


def test_every_page_of_the_menu_is_found_by_its_name(app: Joined, browser: Any) -> None:
    seen = Seen(app, browser, app.owner)
    page = seen.go("#/today", "#rail a[data-page=stock]")
    names = page.evaluate("[...document.querySelectorAll('#rail a[data-page]')].map((a) => a.querySelector('span').textContent.trim())")
    assert {"Warehouse", "Apps", "Flows", "Computers", "My laptop"} <= set(names)
    page.keyboard.press("Control+k")
    # a line of the finder is the name, and under it what the tool is for
    listed = page.evaluate("[...document.querySelectorAll('#finder [role=option] > span')].map((e) => [...e.childNodes].filter((n) => n.nodeName !== 'SMALL').map((n) => n.textContent).join(''))")
    assert not [n for n in names if n not in listed]
    page.keyboard.type("warehouse")
    page.wait_for_selector("#finder [role=option]:first-of-type >> text=Warehouse")
    assert page.locator("#finder [role=option]", has_text="Ask Netie").count() == 1
    page.keyboard.press("Enter")
    page.wait_for_url("**/app#/stock")
    assert seen.wrong == []


def test_a_long_name_stays_in_its_column_when_a_flow_asks(app: Joined, browser: Any) -> None:
    app.owner.post("/crew/company/accounts", json={"name": "Syarikat Perniagaan Sentosa Jaya Abadi Makmur Sejahtera Sdn Bhd (Cawangan Pelabuhan Klang Utara)", "status": "customer"})
    made = app.owner.post("/crew/flows", json={"say": "Look at the customers, ask me first, and make an Excel list"}).json()
    app.owner.post(f"/crew/flows/{made['id']}/run", json={})
    page = Seen(app, browser, app.owner).go("#/flows/" + made["id"], ".fw-ask td")
    assert page.evaluate("[...document.querySelectorAll('.fw-ask td')].filter((t) => t.scrollWidth > t.clientWidth + 1).map((t) => t.innerText)") == []


def test_what_waits_for_a_yes_is_on_home_for_who_can_say_it(app: Joined, browser: Any) -> None:
    app.ann.post("/crew/stock/try", json={})
    item = next(iter(app.ann.get("/crew/stock").json()["items"]))
    app.say(app.ann, "", "note it", call("stock_suggest", why="Northgate called for more", order={"way": "out", "party": "Northgate", "lines": [{"item": item, "qty": 2}]}), "Asked.")
    work = app.ann.post("/crew/flows", json={"say": "Look at the customers, ask me first, and make an Excel list"}).json()
    app.ann.post("/crew/company/accounts", json={"name": "Sinar Jaya", "status": "customer"})
    app.ann.post(f"/crew/flows/{work['id']}/keep", json={"tick": work["tick"]})
    app.ann.post(f"/crew/flows/{work['id']}/run", json={})
    app.until(lambda: app.ben.get("/crew/flows").json()["needs_you"])
    page = Seen(app, browser, app.ben).go("#/today", "text=Northgate called for more")
    page.wait_for_selector("text=Shall I go on with these?")
    page = Seen(app, browser, app.vic).go("#/today", "text=Netie")
    page.wait_for_timeout(1500)
    assert page.locator("text=Northgate called for more").count() == 0 == page.locator("text=Shall I go on with these?").count()
