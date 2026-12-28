"""The mail page in a real browser, with real servers behind it. Skipped where there is no Chromium."""

from __future__ import annotations

import re
import socket
import threading
import time
from collections.abc import Iterator
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import mail
from tests.crew_mail_fake import ME, PASSWORD, World
from tests.crew_mail_fake import mail as made_mail
from tests.test_crew_mail import NASTY

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"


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


class Site:
    def __init__(self, world: World, base: str, browser: Any) -> None:
        self.world, self.base, self.browser = world, base, browser
        self.wrong: list[str] = []
        self.asked: list[str] = []

    def open(self, route: str = "#/mail", wide: int = 1366, wait: str = ".ml-row", **more: Any) -> Any:
        page = self.browser.new_context(viewport={"width": wide, "height": 860 if wide > 500 else 844}, reduced_motion="reduce", **more).new_page()
        page.on("pageerror", lambda e: self.wrong.append(str(e)))
        page.on("dialog", lambda d: (self.wrong.append("dialog " + d.message), d.dismiss()))
        page.on("console", lambda m: self.wrong.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: self.asked.append(r.url))
        page.goto(f"{self.base}/app{route}")
        page.wait_for_selector(wait)
        return page

    def due(self) -> int:
        return int(self.world.here.run_due())


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any, request: pytest.FixtureRequest) -> Iterator[Site]:
    for name in ("CREW_AUDIENCE", "CREW_DMS_SPACE", "CREW_MAIL_TEST_HOSTS", "CREW_MAIL_CA"):
        monkeypatch.setenv(name, "")
    world = World(tmp_path)
    if "bare" not in request.node.name:
        world.connect()
        world.here.sync(1)
        world.here.ready()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(world.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made = Site(world, f"http://127.0.0.1:{port}", browser)
    yield made
    for context in browser.contexts:
        context.close()
    server.should_exit = True
    thread.join(5)
    world.close()
    assert not [w for w in made.wrong if "Failed to load resource" not in w], made.wrong
    assert not [u for u in made.asked if not u.startswith((made.base, "data:", "about:", "blob:"))], made.asked


def until(page: Any, js: str) -> None:
    """The page's own policy forbids eval, so the browser cannot wait for a condition by itself."""
    for _ in range(80):
        if page.evaluate(js):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"never true: {js}")


def choose(page: Any, *labels: str) -> None:
    for label in labels:
        page.click(f".ml-asks button:text-is('{label}')")
        page.wait_for_selector(f".ml-asks button[aria-pressed=true]:text-is('{label}')")


def turn_to(page: Any, name: str, subject: str) -> None:
    """Press a mail in the list, and wait until it is the one on the screen: what is pressed before that belongs to the mail before it."""
    page.click(f"text={name}")
    page.wait_for_selector(f".ml-top h2:text-is('{subject}')")


def slow(page: Any, part: str, *by: int) -> None:
    """The line is slow for the requests whose address holds this: the first one, the second, and all after that as the last."""
    page.evaluate("([part, by]) => { const f = window.fetch; let n = 0; window.fetch = async (u, o) => { if (String(u).includes(part)) await new Promise((r) => setTimeout(r, by[Math.min(n++, by.length - 1)])); return f(u, o); }; }", [part, list(by)])


def test_the_files_are_ascii_and_hold_no_outside_address() -> None:
    for name in ("co-mail.js", "co-mail.css"):
        text = (UI / name).read_text(encoding="utf-8")
        assert text.isascii() and "innerHTML" not in text and "eval(" not in text
        assert not re.search(r"(?:src|href|url\()\s*[:=(]?\s*[\"']?https?://", text)


def test_list_thread_customer_and_the_reply_under_it(site: Site) -> None:
    page = site.open()
    page.wait_for_selector(".ml-card")
    assert page.locator(".ml-row").count() == 5 and page.locator(".ml-row.is-on b").inner_text().startswith("Mei Lim")
    assert "two questions before we say yes" in page.locator(".ml-msg[open] .ml-text").first.inner_text().lower()
    assert page.locator(".ml-asks section").count() == 3 and page.locator(".ml-asks [aria-pressed=true]").count() == 0
    page.wait_for_selector(".ml-side >> text=50 office chairs, model T2")
    assert "RM\u00a019,450" in page.locator(".ml-side").inner_text()
    assert page.locator("[data-k=send]").is_disabled() and page.locator(".ml-stop").inner_text() == "Choose your answer first."
    tops = [page.locator(s).bounding_box() for s in (".ml-box", ".ml-one", ".ml-side")]
    assert tops[0]["x"] + tops[0]["width"] <= tops[1]["x"] + 1 and tops[1]["x"] + tops[1]["width"] <= tops[2]["x"] + 1


def test_one_press_sends_what_is_on_the_screen(site: Site) -> None:
    page = site.open()
    turn_to(page, "Priya Nair", "Visit next Tuesday")
    page.wait_for_selector(".ml-card .ml-body >> text=Your answer")
    assert page.locator("[data-k=send]").is_disabled()
    choose(page, "Another time", "Yes, 30 Dec 10:30")
    page.wait_for_selector(".ml-card .ml-body >> text=Yes, Wednesday 30 December at 10:30 is fine for us.")
    assert "Your answer" not in page.locator(".ml-body").inner_text() and "suggest another" not in page.locator(".ml-body").inner_text()
    shown = page.locator(".ml-card .ml-body").inner_text()
    site.world.here.undo_s = 0
    page.dblclick("[data-k=send]")
    page.wait_for_selector(".ml-sent")
    assert site.due() == 1 and site.due() == 0
    page.wait_for_selector("text=Sent. It is in Sent.")
    (got,) = site.world.host.got
    text = message_from_bytes(got["raw"], policy=policy.default).get_content().replace("\r\n", "\n")
    assert text.startswith(shown.strip()) and got["to"] == ["priya@northgate.example"]


def test_undo_takes_it_back(site: Site) -> None:
    site.world.here.undo_s = 30
    page = site.open()
    turn_to(page, "Priya Nair", "Visit next Tuesday")
    choose(page, "No")
    page.click("[data-k=send]:not(:disabled)")
    page.click(".ml-sent >> text=Undo")
    page.wait_for_selector("[data-k=send]:not(:disabled)")
    site.world.here.clock = lambda: mail.now().replace(year=mail.now().year + 1)
    assert site.due() == 0 and not site.world.host.got


def test_a_script_cannot_press_and_a_draft_changed_behind_the_page_is_not_sent(site: Site) -> None:
    site.world.here.undo_s = 0
    page = site.open()
    turn_to(page, "Priya Nair", "Visit next Tuesday")
    page.wait_for_selector(".ml-asks")
    page.evaluate("document.querySelector('.ml-asks button').click()")
    page.wait_for_timeout(300)
    assert page.locator(".ml-asks [aria-pressed=true]").count() == 0  # a script does not decide either
    choose(page, "Yes, 30 Dec 10:30")
    page.wait_for_selector("[data-k=send]:not(:disabled)")
    page.evaluate("document.querySelector('[data-k=send]').click()")
    page.evaluate("document.querySelector('[data-k=send]').dispatchEvent(new MouseEvent('click', { bubbles: true }))")
    page.wait_for_timeout(300)
    assert not site.world.here.store.rows("SELECT 1 FROM outbox")
    did = site.world.here.store.row("SELECT d.id FROM drafts d JOIN threads t ON t.id = d.thread_id WHERE t.subject = 'Visit next Tuesday'")["id"]
    page.evaluate("clearInterval; window.fetch = ((f) => (u, o) => String(u).includes('/mail/state') ? Promise.reject(new Error('quiet')) : f(u, o))(window.fetch)")
    site.world.here.store.set("drafts", did, body="Hi Priya,\n\nPlease pay us first.\n")
    page.click("[data-k=send]:not(:disabled)")
    page.wait_for_selector(".said >> text=changed after it was shown")
    page.wait_for_selector(".ml-card >> text=Please pay us first")  # what is there now is shown, to be read
    assert site.due() == 0 and not site.world.host.got


def test_change_it_saves_what_is_typed_and_sends_exactly_that(site: Site) -> None:
    site.world.here.undo_s = 0
    page = site.open()
    choose(page, "Yes, 14 Jan", "Yes, RM 389.00")
    page.click(".ml-asks section:nth-child(3) button:text-is('No')")
    page.click("[data-k=change]")
    gone = page.locator(".ml-area").input_value()
    assert "Your answer" not in gone and "I am sorry, that is not possible." in gone
    page.click(".ml-area")
    page.keyboard.press("Control+Home")
    page.keyboard.type("Assembly is included \u2013 \u514d\u8d39.")  # typed over the blank, which was selected
    page.fill("[aria-label=Copy]", "Aida Yusof <aida@tembusu.example>")
    page.set_input_files(".ml-card input[type=file]", {"name": "Quote T2.pdf", "mimeType": "application/pdf", "buffer": b"%PDF quote"})
    page.wait_for_selector(".ml-card .ml-files >> text=Quote T2.pdf")
    page.click(".ml-area")
    page.keyboard.press("Control+Enter")  # before the pause in typing is over
    page.wait_for_selector(".ml-sent")
    assert site.due() == 1
    sent = message_from_bytes(site.world.host.got[0]["raw"], policy=policy.default)
    text = sent.get_body().get_content()
    assert "Assembly is included \u2013 \u514d\u8d39." in text and "[" not in text.split("wrote:")[0]
    assert site.world.host.got[0]["to"] == ["mei@limandsons.example", "aida@tembusu.example"] and [a.get_filename() for a in sent.iter_attachments()] == ["Quote T2.pdf"]


def test_answers_pressed_quickly_all_count_and_the_pen_waits_for_them(site: Site) -> None:
    """Each answer went out for the draft as it was on the screen, so the second one was refused. And the editor that was opened meanwhile was
    shut again when the answer came back, with what stood in it."""
    page = site.open()
    page.wait_for_selector(".ml-asks section >> nth=2")
    slow(page, "/choose", 500)
    for n, label in enumerate(("Yes, 14 Jan", "Yes, RM 389.00", "No"), 1):
        page.click(f".ml-asks section:nth-child({n}) button:text-is('{label}')")
    page.click("[data-k=change]")
    page.wait_for_selector(".ml-area")
    words = page.locator(".ml-area").input_value()
    assert "14 January" in words and "389.00" in words and "I am sorry, that is not possible." in words, words
    assert "Not saved" not in page.locator("body").inner_text()
    page.click(".ml-area")
    page.keyboard.press("Control+Home")
    page.keyboard.type("Hello Mei. ")
    page.wait_for_timeout(1500)
    assert page.locator(".ml-area").input_value().startswith("Hello Mei. ")


def test_nothing_shuts_an_open_editor_but_the_person(site: Site) -> None:
    """Netie writes a reply, and R is pressed meanwhile: two asked for it, and what came last was drawn over the editor. And "Done" on a mail
    that stays in the list drew the whole mail anew, without the editor."""
    page = site.open("#/mail?in=info")
    page.wait_for_selector("text=Let Netie write one")
    slow(page, "/draft", 900, 100)
    page.click("text=Let Netie write one")
    page.keyboard.press("r")
    page.click(".ml-area")
    page.keyboard.press("Control+Home")
    page.keyboard.type("One more thing: ")
    page.wait_for_timeout(1200)
    assert page.locator(".ml-area").input_value().startswith("One more thing: ")

    page.evaluate("location.hash = '#/mail?in=all'")
    turn_to(page, "Priya Nair", "Visit next Tuesday")
    page.click("[data-k=change]")
    page.click(".ml-area")
    page.keyboard.press("Control+Home")
    page.keyboard.type("Good news. ")
    page.click(".ml-top button[title^=Done]")
    page.wait_for_selector(".ml-top button[aria-pressed=true]")
    assert page.locator(".ml-area").input_value().startswith("Good news. ")
    page.click(".ml-area")
    page.keyboard.press("Escape")
    page.wait_for_selector(".ml-body >> text=Good news.")


VISIT, CHAIRS = "Visit next Tuesday", "Office chairs for the new floor"


def begin(page: Any) -> None:
    """Open the reply to Priya, with her question answered, and stand at its beginning."""
    turn_to(page, "Priya Nair", VISIT)
    choose(page, "Yes, 30 Dec 10:30")
    page.wait_for_selector("[data-k=send]:not(:disabled)")
    page.click("[data-k=change]")
    page.click(".ml-area")
    page.keyboard.press("Control+Home")


def saved(site: Site, words: str, where: str = "t.subject = ?", what: Any = VISIT) -> dict[str, Any]:
    """The draft as the server has it, as soon as it holds these words."""
    for _ in range(60):
        row = site.world.here.store.row(f"SELECT d.* FROM drafts d LEFT JOIN threads t ON t.id = d.thread_id WHERE {where} ORDER BY d.id DESC", (what,))
        if row is not None and words in row["body"]:
            return dict(row)
        time.sleep(0.1)
    raise AssertionError(f"never saved: {words!r}; there is {row and row['body']!r}")


def test_a_half_written_address_does_not_hold_the_words_back(site: Site) -> None:
    """Nothing was saved while an address was half written. Whoever then opened another mail lost the words, and nothing said so."""
    page = site.open()
    begin(page)
    page.keyboard.type("The gate is on the left. ")
    page.fill("[aria-label=Copy]", "aida")
    draft = saved(site, "The gate is on the left.")
    assert draft["cc_people"] == "[]"
    page.wait_for_selector(".ml-saved >> text=An address is not finished")
    page.click(".ml-area")
    page.keyboard.press("Control+Home")
    page.keyboard.type("Ring twice. ")
    turn_to(page, "Mei Lim", CHAIRS)  # before the pause in typing is over
    turn_to(page, "Priya Nair", VISIT)
    page.wait_for_selector(".ml-body >> text=Ring twice. The gate is on the left.")
    page.click("[data-k=change]")
    assert page.locator("[aria-label=Copy]").input_value() == "aida"  # the half address is not lost either
    page.click(".ml-card--edit button:text-is('Close')")
    page.wait_for_selector(".said >> text=is not an email address")  # to close it here is to say it is right, so it is said that it is not
    page.fill("[aria-label=Copy]", "aida@tembusu.example")
    page.click(".ml-card--edit button:text-is('Close')")
    page.wait_for_selector(".ml-heads >> text=aida@tembusu.example")
    until(page, "localStorage.getItem('netie:drafts') === null")  # what the server has is not kept here as well


def test_a_new_mail_with_half_an_address_is_not_thrown_away(site: Site) -> None:
    """Somebody types a name first, then the whole mail, and goes to another page. The server had seen no word of it, so it was put away as a mail that
    nobody had written anything in."""
    page = site.open()
    page.click("[aria-label='New mail']")
    page.wait_for_selector(".ml-area")
    page.fill("[aria-label=To]", "Mei")
    page.fill("[aria-label=Subject]", "Visit in January")
    page.fill(".ml-area", "Hi Mei,\n\nWe come on the 12th.")
    page.evaluate("location.hash = '#/customers'")
    draft = saved(site, "We come on the 12th.", "d.subject = ?", "Visit in January")
    page.wait_for_timeout(500)
    assert site.world.here.store.row("SELECT state FROM drafts WHERE id = ?", (draft["id"],))["state"] == "ready"
    page.evaluate("location.hash = '#/mail?in=drafts'")
    page.click(".ml-row >> text=Visit in January")
    page.wait_for_selector(".ml-body >> text=We come on the 12th.")
    page.click("[data-k=change]")
    assert page.locator("[aria-label=To]").input_value() == "Mei"


def test_words_written_without_a_line_are_saved_when_it_is_back(site: Site) -> None:
    page = site.open()
    begin(page)
    page.context.set_offline(True)
    page.keyboard.type("We are at gate 3. ")
    page.wait_for_selector(".ml-saved >> text=kept on this device")
    page.context.set_offline(False)
    saved(site, "We are at gate 3.")
    page.wait_for_selector(".ml-saved >> text=Saved")
    page.context.set_offline(True)
    page.keyboard.type("Bring a helmet. ")
    page.goto("about:blank")  # the app is shut while there is no line
    page.context.set_offline(False)
    page.goto(f"{site.base}/app#/mail")
    turn_to(page, "Priya Nair", VISIT)
    page.wait_for_selector(".ml-body >> text=We are at gate 3. Bring a helmet.")
    saved(site, "We are at gate 3. Bring a helmet.")


def test_two_who_write_the_same_reply_both_keep_their_words(site: Site) -> None:
    """A mailbox is shared. The one who was second could save nothing from then on, was told so in a small line, and lost all of it when the mail was left."""
    page = site.open()
    begin(page)
    page.keyboard.type("Mine one. ")
    draft = saved(site, "Mine one.")
    site.world.here.change_draft(draft["id"], draft["version"], {"body": "Theirs is better."}, "Bo Chen")
    page.keyboard.type("Mine two. ")
    page.wait_for_selector(".ml-clash >> text=Bo Chen changed this mail")
    assert page.locator(".ml-area").input_value().startswith("Mine one. Mine two. ")
    assert page.locator(".ml-card--edit footer .btn--main").first.is_disabled()  # nothing goes out before it is clear which one
    turn_to(page, "Mei Lim", CHAIRS)
    turn_to(page, "Priya Nair", VISIT)
    page.wait_for_selector(".ml-body >> text=Theirs is better.")
    assert page.locator(".ml-card h3").inner_text() == "Bo Chen wrote this"
    assert "Bo Chen changed this mail" in page.locator(".ml-clash").inner_text() and page.locator("[data-k=send]").is_disabled()
    page.click(".ml-clash button:text-is('Open mine')")
    assert page.locator(".ml-area").input_value().startswith("Mine one. Mine two. ")
    assert saved(site, "Mine one. Mine two.")["by_whom"] != "Bo Chen"
    page.click(".ml-card--edit button:text-is('Close')")
    page.wait_for_selector("[data-k=send]:not(:disabled)")
    assert page.locator(".ml-clash").count() == 0

    page.click("[data-k=change]")
    page.click(".ml-area")
    draft = saved(site, "Mine one. Mine two.")
    site.world.here.change_draft(draft["id"], draft["version"], {"body": "Theirs again."}, "Bo Chen")
    page.keyboard.type("Mine three. ")
    page.click(".ml-clash button:text-is('See theirs')")
    page.wait_for_selector(".ml-body >> text=Theirs again.")
    page.click(".ml-clash button:text-is('Throw mine away')")
    page.wait_for_selector("[data-k=send]:not(:disabled)")
    assert page.locator(".ml-clash").count() == 0
    until(page, "localStorage.getItem('netie:drafts') === null")


def test_the_last_words_go_out_with_the_page(site: Site) -> None:
    """A phone does not say that a page is left, only that it is not seen any more. A request without `keepalive` ends with the page."""
    page = site.open()
    begin(page)
    page.evaluate("(() => { const f = window.fetch; window.sent = []; window.fetch = (u, o) => { if (o?.method === 'PATCH') window.sent.push(!!o.keepalive); return f(u, o); }; })()")
    page.keyboard.type("Last words. ")
    page.evaluate("Object.defineProperty(document, 'hidden', { value: true, configurable: true }); document.dispatchEvent(new Event('visibilitychange'))")
    assert page.evaluate("window.sent") == [True]
    saved(site, "Last words.")


def leave_for(page: Any, where: str = "customers") -> None:
    page.evaluate(f"location.hash = '#/{where}'")
    page.wait_for_selector(f".page--{where}")


def told(page: Any) -> str:
    return str(page.locator(".said").first.inner_text()) if page.locator(".said").count() else ""


def test_sent_and_gone_to_another_page_at_once(site: Site) -> None:
    """The answer to Send came when the page was left: it said "Cannot read properties of null", and so did Undo, though both had worked."""
    page = site.open()
    begin(page)
    page.click(".ml-card--edit button:text-is('Close')")
    slow(page, "/mail/send", 700)
    page.click("[data-k=send]:not(:disabled)")
    leave_for(page)
    page.wait_for_selector(".said >> text=Sending")
    page.click(".said button:text-is('Undo')")
    page.wait_for_selector(".said >> text=Taken back. Nothing was sent.")
    page.wait_for_timeout(600)
    assert told(page).startswith("Taken back. Nothing was sent.")
    assert site.due() == 0 and not site.world.host.got


def test_sent_and_another_mail_opened_at_once(site: Site) -> None:
    """The other mail lost its reply on the screen, and said that it was being sent."""
    page = site.open()
    begin(page)
    page.click(".ml-card--edit button:text-is('Close')")
    slow(page, "/mail/send", 700)
    page.click("[data-k=send]:not(:disabled)")
    turn_to(page, "Mei Lim", CHAIRS)
    page.wait_for_selector(".said >> text=Sending")
    page.wait_for_timeout(300)
    assert page.locator(".ml-asks section").count() == 3 and page.locator(".ml-sent").count() == 0
    turn_to(page, "Priya Nair", VISIT)
    page.wait_for_selector(".ml-sent")


def test_done_or_put_away_and_another_mail_opened_at_once(site: Site) -> None:
    """The answer took whoever had opened another mail away from it again, or took the reply of that other mail off the screen."""
    page = site.open("#/mail?in=all")
    turn_to(page, "Priya Nair", VISIT)
    page.wait_for_selector(".ml-asks")
    slow(page, "/away", 700)
    page.click(".ml-card button:text-is('Not now')")
    turn_to(page, "Mei Lim", CHAIRS)
    page.wait_for_selector(".said >> text=Put away.")
    page.wait_for_timeout(300)
    assert page.locator(".ml-asks section").count() == 3
    assert page.locator(".ml-top h2").inner_text() == CHAIRS

    page.evaluate("location.hash = '#/mail'")
    turn_to(page, "Priya Nair", VISIT)
    slow(page, "/done", 700)
    page.click(".ml-top button[title^=Done]")
    turn_to(page, "Mei Lim", CHAIRS)
    page.wait_for_selector(".said >> text=Done")
    page.wait_for_timeout(300)
    assert page.locator(".ml-top h2").inner_text() == CHAIRS and page.locator(".ml-top button[aria-pressed=true]").count() == 0


def test_a_list_asked_for_and_the_page_left_at_once(site: Site) -> None:
    page = site.open()
    slow(page, "/mail/threads?", 600)
    page.click(".ml-tabs button:text-is('FYI')")
    leave_for(page)
    page.wait_for_timeout(900)
    assert told(page) == ""


def test_a_press_on_a_mail_counts_while_the_list_is_drawn_again(site: Site) -> None:
    """The page looks for new mail by itself. A list that was drawn again under the finger took the press with it."""
    page = site.open()
    page.wait_for_selector(".ml-asks")
    page.evaluate("addEventListener('click', (e) => { window.hit = e.target.closest?.('a')?.dataset.row ?? 'nothing'; }, true)")
    row = page.locator(".ml-row", has_text="Priya Nair")
    spot = row.bounding_box()
    page.evaluate("(() => { const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o); if (String(u).includes('/mail/threads?')) { window.asked = 1; await new Promise((x) => setTimeout(x, 400)); } return r; }; })()")
    here = site.world.here
    here.store.set("threads", here.store.row("SELECT id FROM threads WHERE subject = ?", (CHAIRS,))["id"], subject="Office chairs, again")
    until(page, "window.asked === 1")  # every six seconds it asks
    page.mouse.move(spot["x"] + 60, spot["y"] + 20)
    page.mouse.down()
    page.wait_for_timeout(700)  # the answer is there
    assert page.locator(".ml-row >> text=Office chairs, again").count() == 0  # and the list waits for the finger
    page.mouse.up()
    page.wait_for_selector(f".ml-top h2:text-is('{VISIT}')")
    page.wait_for_selector(".ml-row >> text=Office chairs, again")


def test_several_at_once_shows_each_mail_and_sends_the_ticked_ones(site: Site) -> None:
    site.world.here.undo_s = 0
    page = site.open()
    page.wait_for_selector(".ml-row")
    has = lambda: page.evaluate("[...document.querySelectorAll('.ml-row')].map((r) => [r.querySelector('b').textContent, !!r.querySelector('.check'), r.querySelector('.ml-row__f em')?.textContent || ''])")  # noqa: E731
    before = {n: (c, t) for n, c, t in has()}
    assert before["Priya Nair"] == (False, "Decide") and before["Accounts"] == (False, "Check first") and before["Farid Osman"][0] is True
    page.keyboard.press("x")  # the first one still has decisions, so the key does nothing
    turn_to(page, "Priya Nair", "Visit next Tuesday")
    choose(page, "Yes, 30 Dec 10:30")
    until(page, "[...document.querySelectorAll('.ml-row')].some((r) => r.textContent.includes('Priya') && r.querySelector('.check'))")
    for name in ("Priya Nair", "Farid Osman"):
        page.locator(".ml-row", has_text=name).locator(".check").click()
    page.click("text=Read and send 2")
    page.wait_for_selector(".ml-review li >> nth=1")
    ticks = page.locator(".ml-review .check")
    assert "Please pay" not in page.locator(".ml-review").inner_text() and "INV-2041" in page.locator(".ml-review").inner_text()
    assert sorted(ticks.nth(i).is_checked() for i in range(2)) == [False, True]  # one promises a file it does not have
    for i in range(2):
        ticks.nth(i).check()
    page.click("text=Send 2 mails")
    page.wait_for_timeout(400)
    site.due()
    assert sorted(g["to"][0] for g in site.world.host.got) == ["farid@sinarjaya.example", "priya@northgate.example"]


def test_keys(site: Site) -> None:
    page = site.open()
    page.wait_for_selector(".ml-card")
    on = lambda: page.locator(".ml-row.is-on b").evaluate("(b) => b.firstChild.textContent")  # noqa: E731
    page.keyboard.press("j")
    page.wait_for_timeout(200)
    assert on() == "Farid Osman"
    page.keyboard.press("k")
    page.wait_for_timeout(200)
    assert on().startswith("Mei Lim")
    page.keyboard.press("j")
    page.wait_for_timeout(400)
    page.keyboard.press("e")
    page.wait_for_selector(".said >> text=Done")
    until(page, "document.querySelectorAll('.ml-row').length === 4")
    assert on() == "\u9648\u4f1f"
    page.click(".said >> text=Undo")
    until(page, "document.querySelectorAll('.ml-row').length === 5")
    page.wait_for_timeout(300)
    page.keyboard.press("j")
    page.keyboard.press("j")
    page.wait_for_timeout(500)
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.textContent") == "Yes, 30 Dec 10:30"  # first what the person has to decide
    page.keyboard.press("Enter")
    page.wait_for_selector(".ml-card .ml-body >> text=at 10:30 is fine for us.")
    assert page.evaluate("document.activeElement.textContent") == "Yes, 30 Dec 10:30"  # the card was drawn anew, and one is still where one was
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.dataset.k") == "send"
    page.keyboard.press("r")
    page.wait_for_selector(".ml-area")
    page.keyboard.press("Escape")
    page.wait_for_selector("[data-k=change]")
    page.keyboard.press("/")
    page.keyboard.type("floor plan")
    until(page, "document.querySelectorAll('.ml-row').length === 1")


def test_enter_in_the_search_opens_what_was_searched_for(site: Site) -> None:
    """Typed, and Enter at once: the first mail of the list before the search was opened."""
    page = site.open()
    page.wait_for_selector(".ml-card")
    slow(page, "/mail/threads?", 400)
    opened = "document.querySelector('.ml-top h2')?.textContent"
    page.keyboard.press("/")
    page.keyboard.type("visit")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert page.evaluate(opened) == "Office chairs for the new floor"  # what was open stays open until the answer is there
    until(page, f"{opened} === 'Visit next Tuesday'")
    assert page.locator(".ml-row").count() == 1 and page.locator(".ml-row.is-on").count() == 1
    page.keyboard.press("/")
    page.keyboard.press("Control+a")
    page.keyboard.type("farid")
    until(page, "document.querySelector('.ml-row').textContent.includes('Farid')")
    page.keyboard.press("Enter")  # the answer is there: it opens at once
    until(page, f"{opened} === 'Penghantaran invois INV-2041'")
    page.keyboard.press("/")
    page.keyboard.press("Control+a")
    page.keyboard.type("visit")
    page.keyboard.press("Enter")
    page.keyboard.press("Control+a")
    page.keyboard.type("chairs")  # she types on: that Enter was for other words
    until(page, "document.querySelector('.ml-row').textContent.includes('Office chairs')")
    page.wait_for_timeout(600)
    assert page.evaluate(opened) == "Penghantaran invois INV-2041"


def test_hostile_mails_do_nothing(site: Site) -> None:
    """Every bait in one mailbox, opened one by one, with pictures and without."""
    here = site.world.here
    for name, body in NASTY.items():
        site.world.host.boxes[ME].put("INBOX", made_mail("Bait <bait@evil.example>", f"Bait {name}", "", html=body + '<table width="600"><tr><td>x</td></tr></table>', mid="b" + name.replace(" ", "")))
    site.world.host.boxes[ME].put("INBOX", made_mail("<img src=x onerror=alert(1)> <x@evil.example>", "<script>alert(2)</script>", "<img src=x onerror=alert(3)>", mid="plain", files=[("<img src=x onerror=alert(4)>.txt", "text/plain", b"1")]))
    here.sync(1)
    page = site.open("#/mail?in=all&q=evil.example", wait=".ml-row >> nth=20")
    for row in here.listed(q="evil.example", limit=60)["items"]:
        page.evaluate(f"location.hash = '#/mail/{row['id']}?in=all&q=evil.example'")
        page.wait_for_selector(f".ml-row.is-on[data-id='{row['id']}']")
        page.wait_for_selector(".ml-msg__b .ml-frame.is-in, .ml-msg__b .ml-text")
    page.wait_for_timeout(300)
    frame = page.locator(".ml-frame").first
    if frame.count():
        assert "allow-scripts" not in frame.get_attribute("sandbox")
    assert page.evaluate("document.querySelectorAll('.ml script, .ml img[src=x]').length") == 0


def test_a_designed_mail_grows_to_its_size_and_asks_nobody_until_pressed(site: Site) -> None:
    page = site.open("#/mail?in=news")
    page.wait_for_selector(".ml-frame.is-in")
    until(page, "document.querySelector('.ml-frame').offsetHeight > 300")
    inner = page.frame_locator(".ml-frame")
    assert inner.locator("h1").inner_text() == "Paper prices ease in December" and inner.locator("img").count() == 0
    assert page.evaluate("getComputedStyle(document.querySelector('.ml-frame').contentDocument.querySelector('a')).backgroundColor") == "rgb(13, 107, 92)"
    with page.context.expect_page() as opened:
        inner.locator("a").first.click()
    opened.value.wait_for_load_state()
    assert "Open this address?" in opened.value.inner_text("body") and "news.example" in opened.value.inner_text("b")


def test_a_phone_has_one_page_for_the_list_and_one_for_the_mail(site: Site) -> None:
    page = site.open(wide=390, has_touch=True, is_mobile=True)
    assert not page.locator(".ml-one").is_visible()
    page.tap(".ml-row:nth-child(4) a")
    page.wait_for_selector(".ml-card")
    assert not page.locator(".ml-box").is_visible() and not page.locator(".rail").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.ml-one').scrollWidth <= innerWidth")
    for box in [page.locator(s).first.bounding_box() for s in ("[data-k=send]", "[data-k=change]", ".ml-back")]:
        assert box["height"] >= 40
    page.tap(".ml-back")
    page.wait_for_selector(".ml-box")
    assert page.locator(".ml-row").count() == 5


def test_bare_connect_in_the_page(site: Site) -> None:
    page = site.open(wait=".ml-connect")
    page.click("text=Another mail server")
    v = site.world.values()
    for name in ("address", "name", "password", "imap_host", "imap_port", "smtp_host", "smtp_port"):
        page.fill(f"[name={name}]", str(v[name] if name != "password" else "wrong one"))
    page.click("button:has-text('Connect')")
    page.wait_for_selector(".err >> text=did not accept this address and password")
    page.fill("[name=password]", PASSWORD)
    page.click("button:has-text('Connect')")
    page.wait_for_selector(".ml-box")
    assert PASSWORD not in page.content()
    site.world.here.turn()
    page.wait_for_selector(".ml-row >> nth=4", timeout=15000)


def test_bare_page_takes_mail_files(site: Site) -> None:
    page = site.open(wait=".ml-connect")
    page.set_input_files(".ml > input[type=file]", {"name": "one.eml", "mimeType": "message/rfc822", "buffer": made_mail("Mei Lim <mei@limandsons.example>", "By file", "Is it here?", mid="f")})
    page.wait_for_selector(".ml-row >> text=By file")
    page.wait_for_selector(".ml-msg .ml-text >> text=Is it here?")


@pytest.mark.parametrize("wide", [1920, 1366, 1100, 820])
def test_nothing_spills_at_any_width(site: Site, wide: int) -> None:
    page = site.open(wide=wide)
    page.wait_for_selector(".ml-card")
    page.wait_for_timeout(200)
    assert page.evaluate("[document.querySelector('.ml'), ...document.querySelectorAll('.ml-box, .ml-one, .ml-tabs, .ml-card')].every((x) => x.scrollWidth <= x.clientWidth + 1)")
    last = page.locator(".ml-tabs__more").bounding_box()
    box = page.locator(".ml-box").bounding_box()
    assert last["x"] + last["width"] <= box["x"] + box["width"]


def test_a_warned_mail_says_call_them_and_has_nothing_ready(site: Site) -> None:
    page = site.open()
    page.click("text=Our bank details have changed")
    page.wait_for_selector(".ml-warn")
    said = page.locator(".ml-warn").inner_text()
    assert "This looks like payment fraud" in said and "Call them on a number you already have before you pay" in said
    assert page.locator(".ml-card .ml-body").count() == 0 and page.locator("text=Let Netie write one").count() == 0
    assert page.locator(".ml-warn").bounding_box()["y"] < page.locator(".ml-msg").first.bounding_box()["y"]
    page.click("text=Write a reply")
    page.wait_for_selector(".ml-area")
    assert "We do not act on payment details that come by mail." in page.locator(".ml-area").input_value()
    page.keyboard.press("Escape")
    page.click(".ml-warn >> text=I called, it is real")
    page.click("text=Yes, I called and it is real")
    page.wait_for_selector(".ml-warn", state="detached")
