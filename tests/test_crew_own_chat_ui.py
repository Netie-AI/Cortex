"""My own chat with Netie and the room of everyone, in a real browser (playwright): two people beside each other, each signed in to the
whole app. Skipped without Chromium. Pictures go to CREW_TEST_SHOTS when it is set."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from CortexOS.crew import edition
from tests.crew_joined import Joined
from tests.crew_netie_fake import call
from tests.test_crew_links_ui import browser  # noqa: F401
from tests.test_crew_own_chat import ok, person_id, room, said, write

pytest_plugins = ["tests.test_crew.conftest"]
SHOTS = os.environ.get("CREW_TEST_SHOTS", "")
PHONE = {"wide": 390, "high": 844, "has_touch": True, "is_mobile": True}
BOX = ".ms-chat .nt-write textarea"
PAYROLL = {"name": "payroll.txt", "mimeType": "text/plain", "buffer": b"Ben Member RM 4,000"}


class Window:
    def __init__(self, app: Joined, browser: Any, who: Any, wide: int = 1440, high: int = 900, **more: Any) -> None:  # noqa: F811
        self.app, self.wrong = app, []
        self.context = browser.new_context(viewport={"width": wide, "height": high}, reduced_motion="reduce", **more)
        self.context.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in who.cookies.jar])
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))

    def go(self, route: str, wait: str = BOX) -> Any:
        self.page.goto(f"{self.app.base}/app#/{route}")
        self.page.wait_for_selector(wait, timeout=20000)
        return self.page

    def write(self, text: str) -> None:
        self.page.fill(BOX, text)
        self.page.locator(".ms-chat .ms-send").click()

    def rows(self) -> list[tuple[str, str]]:
        return [(r["b"], r["l"]) for r in self.page.evaluate("[...document.querySelectorAll('.ms-list a')].map((a) => ({ b: a.querySelector('b').textContent, l: a.querySelector('.ms-row__l').textContent.trim() }))")]

    def head(self) -> tuple[str, str]:
        return self.page.inner_text(".ms-chat .ms-name h2"), self.page.inner_text(".ms-chat .ms-name__s")

    def until(self, true: str) -> None:
        self.page.wait_for_function(f"() => ({true})", timeout=20000)

    def talk(self) -> str:
        return str(self.page.inner_text(".ms-chat .say-in"))

    def shot(self, name: str) -> None:
        if SHOTS:
            self.page.wait_for_timeout(400)
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path / "own", monkeypatch)
    yield made
    made.close()


@pytest.fixture()
def win(app: Joined, browser: Any) -> Iterator[Callable[..., Window]]:  # noqa: F811
    open_: list[Window] = []

    def make(who: Any, **more: Any) -> Window:
        open_.append(Window(app, browser, who, **more))
        return open_[-1]

    yield make
    for w in open_:
        w.context.close()
        assert w.wrong == [], w.wrong


def test_two_people_beside_each_other(app: Joined, win: Any) -> None:
    app.model.room = ["Kasturi pays 41 days late, Quokka."]
    olga, ben = win(app.owner), win(app.ben, **PHONE)
    olga.go("messages")
    assert [n for n, _ in olga.rows()][:2] == ["Netie", "Everyone"] and olga.head() == ("Netie", "Only you see this")
    assert olga.page.get_attribute(BOX, "placeholder") == "Write to Netie"
    olga.write("Which customers pay late, and how much, Zanzibar?")
    olga.until("document.querySelector('.ms-chat .say-in').innerText.includes('Quokka')")
    olga.shot("own-olga-1440")

    ben.go("messages", ".ms-list a")
    assert ben.rows()[:2] == [("Netie", "Only you see this"), ("Everyone", "Write to all who work here")]
    ben.page.locator('.ms-list a:has-text("Everyone")').tap()
    ben.until("document.querySelector('.ms-chat .ms-name__s')?.textContent.includes('Olga')")
    assert ben.head() == ("Everyone", "You, Olga, Ann and Vic") and ben.page.get_attribute(BOX, "placeholder").endswith("everyone, @Netie to ask")
    ben.write("Good morning")
    ben.until("document.querySelector('.ms-chat .nt-m--me .nt-m__s .plain')")
    ben.shot("own-ben-390")
    olga.until("[...document.querySelectorAll('.ms-list a')].some((a) => a.classList.contains('is-new') && a.textContent.includes('Ben: Good morning'))")  # it is there without a press
    assert olga.page.inner_text("#railMessages") == "1"
    olga.page.click('.ms-list a:has-text("Everyone")')
    olga.until("document.querySelector('.ms-chat .say-in')?.innerText.includes('Good morning')")
    assert "Quokka" not in olga.talk() and olga.head() == ("Everyone", "You, Ben, Ann and Vic")
    olga.until("document.getElementById('railMessages').hidden")

    own = room(app.owner, "me")["space_id"]
    for to in ("messages/netie/me", "messages/netie", f"messages/netie/t/{own}", f"messages/{own}", "jobs", "today"):
        ben.page.goto(f"{app.base}/app#/{to}")
        ben.page.wait_for_timeout(700)
        assert not {"Quokka", "Zanzibar"} & set(ben.page.inner_text("body").replace(",", " ").replace("?", " ").replace(".", " ").split()), to


def test_every_door_to_ask_netie_leads_to_my_own_chat(app: Joined, win: Any) -> None:
    cafe = ok(app.owner.post("/crew/company/accounts", json={"name": "Harbour Cafe"}), 201)["id"]
    ok(app.owner.post("/crew/company/deals", json={"title": "Two chest freezers", "stage": "quoted", "account_id": cafe}), 201)
    app.model.room = ["Send the quote again.", "Nothing is low."]
    olga = win(app.owner)
    olga.go("today", ".q__b")
    olga.page.locator(".pre button", has_text="Ask Netie").click()  # what stands on Home
    olga.until("document.querySelector('#dock textarea')?.value.startsWith('About the deal')")
    assert olga.page.inner_text("#dock .dock__top h2").split("\n") == ["Netie", "Only you see this"]
    olga.page.keyboard.type("what next?")
    olga.page.keyboard.press("Enter")
    olga.until("document.querySelector('#dock .say-in').innerText.includes('Send the quote again')")
    olga.shot("own-panel-1440")
    assert olga.page.get_attribute("#dock .dock__top a", "href") == "#/messages/netie/me"
    olga.page.keyboard.press("Escape")
    olga.page.keyboard.press("Control+k")  # search
    olga.page.locator("#finder input").type("ask what is low?")
    olga.until("document.querySelector('#finder [aria-selected=true]')?.textContent.startsWith('Ask Netie')")
    olga.page.keyboard.press("Enter")
    olga.until("document.querySelector('#dock textarea')?.value === 'what is low?'")
    olga.page.keyboard.press("Enter")
    olga.until("document.querySelector('#dock .say-in').innerText.includes('Nothing is low')")
    assert said(room(app.owner, "me"))[1::2] == ["Send the quote again.", "Nothing is low."] and said(room(app.ben)) == []

    olga.page.keyboard.press("Escape")
    olga.page.locator("#page").focus()
    for key in "gn":  # the keys of the menu
        olga.page.keyboard.press(key)
    olga.until("location.hash === '#/messages/netie/me' && document.querySelector('.ms-chat .ms-name h2')?.textContent.trim() === 'Netie'")
    olga.page.evaluate("Co.askHelper('Handed over')")  # what another app hands over, and the first question of Set up
    olga.until("document.querySelector('#dock textarea')?.value === 'Handed over'")
    phone = win(app.owner, **PHONE)
    phone.go("customers", "#page h1")
    phone.page.evaluate("Co.askAbout('Harbour Cafe')")
    phone.until("document.querySelector('#dock textarea')?.value.startsWith('About Harbour Cafe')")
    assert "Only you see this" in phone.page.inner_text("#dock .dock__top")


def test_ask_netie_stands_under_my_newest_line_and_one_press_asks_it(app: Joined, win: Any) -> None:
    ben = win(app.ben, **PHONE)
    ben.go("messages/netie")
    ben.write("Good morning")
    ben.until("document.querySelectorAll('.ms-chat .nt-m__s .plain').length === 1")
    ben.write("Which customers pay late?")
    ben.until("[...document.querySelectorAll('.ms-chat .nt-m--me')].at(-1).innerText.includes('Ask Netie') && document.querySelectorAll('.ms-chat .nt-m__s .plain').length === 1")
    size = ben.page.evaluate("(() => { const r = document.querySelector('.ms-chat .nt-m__s .plain').getBoundingClientRect(); return [r.width, r.height]; })()")
    assert size[0] >= 44 and size[1] >= 44, size
    write(app, app.ann, "No idea")
    app.model.room = ["Kasturi does, since May."]
    ben.page.locator(".ms-chat .nt-m__s .plain").tap()
    ben.until("document.querySelector('.ms-chat .say-in').innerText.includes('Kasturi does')")
    assert ben.page.locator(".ms-chat .nt-m__s .plain").count() == 0
    assert [t for t in ben.talk().split("\n") if t in {"Which customers pay late?", "No idea", "Kasturi does, since May."}] == ["Which customers pay late?", "No idea", "Kasturi does, since May."]
    vic = win(app.vic)
    vic.go("messages", ".ms-list a")
    vic.until("document.querySelector('.ms-chat .say-in')?.innerText.includes('Kasturi does')")
    assert [n for n, _ in vic.rows()][:1] == ["Everyone"] and vic.page.locator(".ms-chat .nt-m__s .plain").count() == 0  # who only reads has the one room


def test_one_person_alone_sees_one_row_until_a_second_one_comes(app: Joined, win: Any) -> None:
    write(app, app.ben, "Something of my own", "Yes.", thread="me")
    for who in (app.ben, app.ann, app.vic):
        app.owner.delete(f"/crew/signin/people/{person_id(who)}")
    app.model.room = ["Bolts are low."]
    olga = win(app.owner)
    olga.go("messages", ".ms-hello h3")
    assert olga.rows() == [("Netie", "Only you and Netie")] and olga.head() == ("Netie", "Asks before anything leaves the company")
    assert olga.page.inner_text(".ms-hello h3") == "What should we start with?" and olga.page.get_attribute(BOX, "placeholder") == "Write to Netie"
    olga.page.click(".ms-chat .ms-name")
    olga.until("document.querySelector('.ms-side [data-part=private] h3')?.textContent === 'Private threads'")
    words = olga.page.inner_text("body")
    assert [w for w in ("Everyone", "Everybody", "Ben") if w in words] == [], "nobody else is here, also nobody who was"
    olga.write("What is low?")
    olga.until("document.querySelector('.ms-chat .say-in').innerText.includes('Bolts are low')")
    olga.shot("own-alone-1440")
    account = win(app.owner)
    account.page.goto(f"{app.base}/signin#account")  # what was written alone stands in the room, so whoever lets somebody in is told
    account.page.get_by_text("Whoever joins can read what you and Netie wrote in Chat until now.").wait_for()
    olga.page.keyboard.press("Control+j")
    olga.until("document.querySelector('#dock .say-in')?.innerText.includes('Bolts are low')")
    assert olga.page.inner_text("#dock .dock__top h2").split("\n") == ["Netie", "Only you and Netie"]

    app.ben = app.join("member", "Ben Member")
    olga.page.locator(".ms-chat input[type=file]").first.set_input_files(PAYROLL)
    olga.write("How much do we pay Ben?")  # the page does not know of Ben yet, and he would read it
    olga.until("document.querySelector('.ms-chat .nt-m--me.is-failed')?.innerText.includes('Others can read this chat now')")
    assert "How much" not in str(said(room(app.ben))) and "payroll" not in app.ben.get("/crew/docs/files").text
    olga.page.fill("#dock textarea", "Half written")
    olga.page.evaluate("Co.netie.pulse()")  # it asks each minute, and whenever something happens
    olga.until("[...document.querySelectorAll('.ms-list a b')].map((b) => b.textContent).join() === 'Netie,Everyone'")
    olga.until("document.querySelector('#dock .dock__top h2').textContent.includes('Only you see this')")
    account.page.reload()
    account.page.get_by_role("button", name="Make an invitation link").wait_for()
    assert "until now" not in account.page.inner_text("body")
    olga.until("document.querySelector('.ms-chat .ms-name h2').textContent.trim() === 'Everyone' && document.querySelector('.ms-chat .ms-name__s').textContent === 'You and Ben'")  # the room that is open says who reads it now
    olga.until("document.querySelector('.ms-chat .nt-write textarea').placeholder.endsWith('everyone, @Netie to ask')")  # also while nobody writes
    write(app, app.ben, "Good morning all")
    olga.until("document.querySelector('.ms-chat .say-in').innerText.includes('Good morning all')")
    assert "Bolts are low" not in olga.page.inner_text("#dock .say-in")
    assert olga.page.input_value("#dock textarea") == "Half written"  # it goes with Netie, and not into the room that others read
    olga.page.reload()
    olga.go("messages/netie")
    olga.until("document.querySelector('.ms-chat .ms-name h2').textContent.trim() === 'Everyone'")
    assert olga.page.input_value(BOX) == ""


def test_what_goes_into_the_panel_is_never_for_everyone(app: Joined, win: Any) -> None:
    """Ben comes while Olga writes to Netie in the panel, and her page does not know of him yet."""
    for who in (app.ben, app.ann, app.vic):
        app.owner.delete(f"/crew/signin/people/{person_id(who)}")
    olga = win(app.owner)
    olga.go("tasks", ".page--tasks")
    olga.page.keyboard.press("Control+j")
    olga.page.wait_for_selector("#dock .ms-hello")
    app.ben = app.join("member", "Ben Member")
    app.model.room = ["I read it."]
    olga.page.locator("#dock input[type=file]").first.set_input_files(PAYROLL)
    olga.page.fill("#dock textarea", "What do we pay Ben?")
    olga.page.locator("#dock .ms-send").click()
    olga.until("document.querySelector('#dock .say-in').innerText.includes('I read it') && document.querySelector('#dock .dock__top h2').textContent.includes('Only you see this')")
    assert "pay Ben" in str(said(room(app.owner, "me")))
    assert said(room(app.ben)) == [] and "payroll" not in app.ben.get("/crew/docs/files").text
    olga.shot("own-file-1440")
    olga.page.locator("#dock button.nt-file", has_text="payroll.txt").click()  # it stands in this chat only, and opens from it
    olga.page.wait_for_selector("dialog >> text=RM 4,000")


def test_half_a_sentence_and_its_file_do_not_go_to_everyone_when_somebody_comes(app: Joined, win: Any) -> None:
    for who in (app.ann, app.vic):
        app.owner.delete(f"/crew/signin/people/{person_id(who)}")
    write(app, app.ben, "Good morning all")
    olga = win(app.owner)
    olga.go("messages")
    olga.until("document.querySelector('.ms-chat .ms-name__s').textContent === 'Only you see this'")
    assert app.vic.get("/crew/netie/room").status_code == 401
    app.owner.delete(f"/crew/signin/people/{person_id(app.ben)}")
    olga.page.evaluate("Co.netie.pulse()")
    olga.until("document.querySelectorAll('.ms-list a').length === 1 && document.querySelector('.ms-list a').getAttribute('aria-current') === 'true'")
    olga.until("document.querySelector('.ms-chat .ms-name__s').textContent === 'Asks before anything leaves the company' && document.querySelector('.ms-chat .say-in').innerText.includes('Good morning all')")
    olga.go("messages/netie")
    olga.page.locator(".ms-chat input[type=file]").first.set_input_files(PAYROLL)
    olga.page.fill(BOX, "What do we pay")
    app.ben = app.join("member", "Ben Again")
    olga.page.evaluate("Co.netie.pulse()")
    olga.until("document.querySelector('.ms-chat .ms-name h2').textContent.trim() === 'Everyone' && !document.querySelector('.ms-chat .nt-write textarea').value && !document.querySelector('.ms-chat .say-with .ms-chip')")
    olga.page.click('.ms-list a:has-text("Netie")')
    olga.until("document.querySelector('.ms-chat .ms-name__s').textContent === 'Only you see this'")
    assert olga.page.input_value(BOX) == "What do we pay"
    olga.page.keyboard.press("Control+j")  # the panel is the same chat, so it has the same words, and none when they are sent
    assert olga.page.input_value("#dock textarea") == "What do we pay"
    olga.write("What do we pay Ben?")
    assert olga.page.input_value("#dock textarea") == ""


def test_what_waits_opens_the_chat_where_it_stands(app: Joined, win: Any) -> None:
    for at, words in (("me", "Which branch, for me?"), ("", "Which branch, for all?")):
        write(app, app.ben, "Netie, look", [call("ask_person", question=words, options=["Klang", "Ipoh"])], "I wait.", thread=at)
    ben = win(app.ben)
    ben.go("today", ".q__b")
    for words, title, address in (("Which branch, for me?", "Netie", "#/messages/netie/me"), ("Which branch, for all?", "Everyone", "#/netie")):
        ben.go("today", ".q__b")
        ben.page.locator(".q__b", has_text=words).click()
        ben.page.locator(".pre header a.icon").click()
        ben.until(f"document.querySelector('.ms-chat .ms-name h2')?.textContent.trim() === '{title}' && document.querySelector('.ms-chat .say-in')?.innerText.includes('{words}')")
        assert ben.page.evaluate("location.hash") in {address, address.replace("messages/", "")}
    own = room(app.ben, "me")["space_id"]
    ben.go(f"messages/{own}")  # an address with the number of the chat, as a job and an approval have it
    ben.until("location.hash === '#/messages/netie/me' && document.querySelector('.ms-chat .say-in')?.innerText.includes('for me')")
    job = ok(app.ben.post("/crew/jobs", json={"goal": "The letter", "room": own}))
    ben.page.goto(f"{app.base}/app#/messages/{job['room']}")
    ben.until(f"location.hash === '#/jobs/{job['id']}' && document.querySelector('#page h1')?.textContent.includes('The letter')")
    ben.page.goto(f"{app.base}/app#/messages/not-here")
    ben.until("document.querySelector('.ms-hello h3')?.textContent === 'Not found'")


def test_old_private_threads_are_behind_the_name(app: Joined, win: Any) -> None:
    thread = app.private(app.ben)
    write(app, app.ben, "The old one", "Yes.", thread=thread)
    ben = win(app.ben)
    ben.go("messages/netie/me")
    ben.page.click(".ms-chat .ms-name")
    ben.until("document.querySelector('.ms-side [data-part=private] a')")
    links = ben.page.eval_on_selector_all(".ms-side [data-part=private] a", "(xs) => xs.map((x) => x.getAttribute('href'))")
    assert links == [f"#/messages/netie/t/{thread}"]
    ben.page.click(".ms-side [data-part=private] a")
    ben.until("document.querySelector('.ms-chat .say-in')?.innerText.includes('The old one')")
    assert ben.head() == ("Netie, private", "Only you see this")
    ben.page.locator(".ms-side a", has_text="Back to Netie").click()
    ben.until("location.hash === '#/messages/netie/me'")
    ben.page.click('.ms-list a:has-text("Everyone")')
    ben.until("document.querySelector('.ms-side h2')?.textContent === 'Everyone'")
    assert ben.page.eval_on_selector_all(".ms-side .ms-all__who li > :first-child", "(xs) => xs.map((x) => x.textContent)") == ["Olga Owner", "Ben Member", "Ann Member", "Vic Viewer"]
    assert ben.page.locator(".ms-side [data-part=private]").count() == 0


# -- the page learns who is here a moment after it begins ------------------------------------------------


SEEN = """(() => { window.panelSaid = []; new MutationObserver(() => { const t = document.querySelector('#dock .say-in')?.innerText || ''; if (t && window.panelSaid.at(-1) !== t) window.panelSaid.push(t); })
    .observe(document, { subtree: true, childList: true, characterData: true }); })()"""


def late(page: Any, *words: str) -> tuple[list[Any], Callable[[], None]]:
    """Holds the answers to these questions until the second thing it gives is called."""
    held: list[Any] = []
    free: list[bool] = []
    page.route(lambda url: any(w in unquote(url) for w in words), lambda r: r.continue_() if free else held.append(r))

    def go() -> None:
        free.append(True)
        for r in held:
            r.continue_()

    return held, go


def test_the_panel_waits_until_it_is_known_who_is_here(app: Joined, win: Any) -> None:
    """On a computer it stands open when the page begins. It is my own chat from its first word, and half a sentence is still in it."""
    write(app, app.owner, "For me alone", "Quokka.", thread="me")
    write(app, app.ben, "Ann, this is for all of us")
    olga = win(app.owner)
    olga.go("tasks", ".page--tasks")
    olga.page.keyboard.press("Control+j")
    olga.until("document.querySelector('#dock .say-in')?.innerText.includes('Quokka')")
    olga.page.fill("#dock textarea", "Half a sentence")
    olga.page.wait_for_timeout(500)
    olga.page.add_init_script(SEEN)
    held, go = late(olga.page, "/company/workspace", "/signin/me")
    olga.page.reload()
    olga.page.wait_for_selector("#dock .dock__top")
    olga.page.wait_for_timeout(1500)
    assert held and olga.page.locator("#dock textarea").count() == 0, "nobody writes before it is known who reads it"
    go()
    olga.until("document.querySelector('#dock .say-in')?.innerText.includes('Quokka')")
    assert olga.page.input_value("#dock textarea") == "Half a sentence"
    olga.page.wait_for_timeout(900)
    assert not [t for t in olga.page.evaluate("window.panelSaid") if "for all of us" in t]
    assert "Only you see this" in olga.page.inner_text("#dock .dock__top h2")


def test_a_start_that_was_not_told_who_is_here_promises_nothing(app: Joined, win: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    write(app, app.owner, "For me alone", "Quokka.", thread="me")
    write(app, app.ben, "Ann, this is for all of us")
    olga = win(app.owner)
    asked: list[Path] = []
    monkeypatch.setattr(edition, "several", lambda folder: asked.append(folder) or 1 / 0)  # only the first question of the page fails
    olga.page.add_init_script("new MutationObserver(() => { if (/Only you and Netie/.test([...document.querySelectorAll('.ms-list, .ms-top, #dock')].map((e) => e.innerText).join())) window.promised = true; }).observe(document, { subtree: true, childList: true })")
    olga.page.add_init_script("localStorage.setItem('netie:dock', '1')")  # the panel stands open
    olga.go("messages")
    olga.until("[...document.querySelectorAll('.ms-list a b')].map((b) => b.textContent).join() === 'Netie,Everyone'")
    olga.until("document.querySelector('.ms-chat .say-in').innerText.includes('Quokka') && document.querySelector('#dock .say-in')?.innerText.includes('Quokka')")
    assert asked and olga.head() == ("Netie", "Only you see this") and not olga.page.evaluate("window.promised")
