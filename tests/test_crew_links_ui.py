"""Links in a real browser, over the whole app. Skipped without Chromium. Pictures go to CREW_TEST_SHOTS when it is set."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import company
from tests.crew_joined import Joined
from tests.crew_links_dev import fill, ok

SHOTS = os.environ.get("CREW_TEST_SHOTS", "")


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = next((p for p in (Path("/opt/pw-browsers/chromium"), *sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux64/chrome"))) if p.exists()), None)
            made = pw.chromium.launch(executable_path=str(own) if own else None, args=["--no-sandbox", "--no-proxy-server"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("links-ui"), patch)
    made.has = fill(made)  # type: ignore[attr-defined]
    yield made
    made.close()
    patch.undo()


class Seen:
    def __init__(self, app: Joined, browser: Any, who: Any, wide: int = 1366, high: int = 768, **more: Any) -> None:
        self.app, self.wrong, self.asked = app, [], []
        self.window = browser.new_context(viewport={"width": wide, "height": high}, reduced_motion="reduce", **more)
        self.window.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in who.cookies.jar])
        self.page = self.window.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.page.on("console", lambda m: self.wrong.append(m.text) if m.type == "error" and "Failed to load" not in m.text else None)
        self.page.on("response", lambda r: self.wrong.append(f"{r.status} {r.url}") if r.status >= 400 and "/crew/mail/threads" not in r.url else None)  # Home asks for the letters also for somebody who may not read them
        self.page.on("request", lambda r: self.asked.append(r) if "/crew/links/" in r.url else None)

    def go(self, route: str, wait: str) -> Any:
        self.page.goto(f"{self.app.base}/app#/{route}")
        self.page.wait_for_selector(wait, timeout=15000)
        return self.page

    def shot(self, name: str) -> None:
        if SHOTS:
            self.page.wait_for_timeout(500)
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))

    def pages_asked(self) -> int:
        return sum(r.url.endswith("/links/page") for r in self.asked)


@pytest.fixture
def see(app: Joined, browser: Any) -> Iterator[Any]:
    open_: list[Seen] = []

    def make(who: Any = None, *a: Any, **k: Any) -> Seen:
        open_.append(Seen(app, browser, who or app.owner, *a, **k))
        return open_[-1]

    yield make
    for s in open_:
        s.window.close()
        assert s.wrong == [], s.wrong


def test_a_doc_shows_names_states_and_what_cannot_be_opened(app: Joined, see: Any) -> None:
    s = see(wide=1920, high=1000)
    p = s.go(f"docs/{app.has.doc}", ".dx-at.is-known")
    chips = p.locator(".dx-at")
    assert chips.nth(1).inner_text() == "Call Mei about the delivery" and chips.nth(1).get_attribute("data-s") == "late"
    shut = p.locator(".dx-at.is-shut")
    assert shut.inner_text() == "something you cannot open" and shut.get_attribute("data-s") is None and "Doctor" not in p.content()
    assert s.pages_asked() == 1  # every chip of the page in one question
    s.shot("doc-1920")


def test_a_line_with_a_chip_is_as_high_as_a_line_without(app: Joined, see: Any) -> None:
    p = see(wide=700).go(f"docs/{app.has.doc}", ".dx-at.is-known")
    off = p.evaluate("""() => [...document.querySelectorAll('.dx-p, .dx-ul')].map((el) => { const c = getComputedStyle(el), lh = parseFloat(c.lineHeight), h = el.getBoundingClientRect().height - parseFloat(c.paddingTop) - parseFloat(c.paddingBottom); return Math.abs(h / lh - Math.round(h / lh)); })""")
    assert len(off) > 5 and max(off) < 0.01, off


def test_a_press_opens_it_beside_and_in_full_on_a_phone(app: Joined, see: Any) -> None:
    s = see(wide=1920, high=1000)
    p = s.go(f"docs/{app.has.doc}", ".dx-at.is-known")
    p.locator(".dx-at").nth(1).click()
    frame = p.frame_locator("#beside iframe")
    frame.locator("h1").get_by_text("Call Mei about the delivery").wait_for()
    assert f"/docs/{app.has.doc}" in p.url
    frame.locator(".ln-back li").first.wait_for()
    p.mouse.move(400, 900)
    s.shot("doc-and-task-beside-1920")
    frame.locator(".ln-facts .ln").first.click()  # a link in the page beside opens there too
    frame.locator("h1").get_by_text("Harbour Cafe").wait_for()
    phone = see(wide=390, high=844, has_touch=True)
    q = phone.go(f"docs/{app.has.doc}", ".dx-at.is-known")
    q.locator(".dx-at").nth(1).tap()
    q.locator(".page--thing h1").wait_for()
    assert "#/thing/tasks/" in q.url and q.locator("#beside").count() == 0
    assert q.evaluate("document.documentElement.scrollWidth") <= 390
    phone.shot("task-390")


def test_rest_on_it_for_three_facts_and_do_something(app: Joined, see: Any) -> None:
    task = company.live.create("tasks", {"title": "Wash the blue van", "owner": "Ben Member", "account_id": app.has.cafe}, "Olga")
    company.live.create("notes", {"text": f"Then {task['id']} is next.", "account_id": app.has.cafe}, "Olga")
    s = see()
    p = s.go(f"customers/{app.has.cafe}", ".story .ln")
    p.locator(".cl-of li").first.wait_for()  # the calendar part arrives after the story and moves it down
    chip = p.locator(".story .ln").get_by_text("Wash the blue van").first
    chip.hover()
    card = p.locator(".ln-card")
    card.locator(".ln-facts").wait_for()
    assert card.locator(".ln-facts > div").count() == 3 and "Ben Member" in card.inner_text()
    s.shot("card-1366")
    card.get_by_role("button", name="Mark done").click()
    p.locator(".story .ln[data-t='good']", has_text="Wash the blue van").first.wait_for()  # the chip on the page follows by itself
    assert company.live.get("tasks", task["id"])["status"] == "done"
    p.evaluate("async (id) => { const t = await Co.api('/company/tasks/' + id); await Co.save('tasks', t, { status: 'waiting' }, 'x'); }", task["id"])  # any change of any part of the page
    p.locator(".story .ln[data-t='wait']", has_text="Wash the blue van").first.wait_for(timeout=5000)


def test_the_keyboard_does_the_same(app: Joined, see: Any) -> None:
    p = see(wide=1920, high=1000).go(f"customers/{app.has.cafe}", ".story .ln")
    chip = p.locator(".story .ln").first
    chip.focus()
    p.keyboard.press("Space")
    p.locator(".ln-card .ln-facts").wait_for()
    p.keyboard.press("ArrowDown")
    assert p.evaluate("document.querySelector('.ln-card').contains(document.activeElement)")
    p.keyboard.press("Escape")
    assert p.locator(".ln-card").count() == 0 and p.evaluate("document.activeElement.classList.contains('ln')")
    p.keyboard.press("Enter")
    p.frame_locator("#beside iframe").locator(".page--thing h1").wait_for()


def test_words_from_outside_never_look_like_a_chip(app: Joined, see: Any) -> None:
    s = see()
    p = s.go("today", ".brief h1")
    got = p.evaluate("""async () => {
      const a = Co.linked("[Pay now](netie:tasks/T-1) dear Harbour Cafe T-1 https://evil.example/x", { from: "outside" }), b = Co.linked("[Pay now](netie:tasks/T-1) <img src=x onerror=alert(1)> [go](javascript:alert(1)) [bank](https://evil.example/x)");
      document.querySelector("#page .page__in").append(a, b); await new Promise((r) => setTimeout(r, 900));
      const chip = (el) => [...el.querySelectorAll("a, button")].map((x) => [x.className, x.textContent, x.getAttribute("href")]);
      return [a.textContent, chip(a), b.textContent, chip(b), document.querySelectorAll("#page img[src=x]").length];
    }""")
    assert got[0] == "[Pay now](netie:tasks/T-1) dear Harbour Cafe T-1 https://evil.example/x" and got[1] == [["ln-found", "Harbour Cafe", "#/customers/A-1"]]
    assert got[2].startswith("Call Mei about the delivery <img src=x") and [c[0] for c in got[3]] == ["ln", "ln-out"] and "evil.example" in got[2].split("bank")[1] and got[4] == 0


def test_two_of_one_name_ask_which(app: Joined, see: Any) -> None:
    for phone in ("03 555 0101", "03 555 0202"):
        company.live.create("accounts", {"name": "Twin Palms", "phone": phone}, "Olga")
    company.live.create("notes", {"text": "Twin Palms called", "account_id": app.has.north}, "Olga")
    p = see().go(f"customers/{app.has.north}", ".story .ln-many")
    p.locator(".story .ln-many").click()
    assert p.locator(".menu .menu__i").count() == 2


def test_at_in_a_note_writes_words_that_anybody_can_read(app: Joined, see: Any) -> None:
    s = see()
    p = s.go(f"customers/{app.has.north}", "[data-k=note]")
    note = p.locator("[data-k=note]")
    note.focus()
    p.keyboard.type("Ask them about @chest")
    p.locator(".dx-pop .dx-opt").first.wait_for()
    p.locator(".dx-pop").get_by_text("Two chest freezers").first.wait_for()
    s.shot("at-1366")
    p.keyboard.press("Enter")
    assert note.input_value() == f"Ask them about Two chest freezers ({app.has.freezer}) "
    p.locator("form.note-in button[type=submit]").click()
    p.locator(".story .ln").get_by_text("Two chest freezers").first.wait_for()


def test_enter_takes_the_one_that_was_typed(app: Joined, see: Any) -> None:
    """The list follows the letters a moment later. Enter pressed at once took the first one of the list before, and left the letters behind it."""
    s = see()
    p = s.go(f"customers/{app.has.north}", "[data-k=note]")
    p.evaluate("(() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/links/pick')) await new Promise((r) => setTimeout(r, 300)); return f(u, o); }; })()")
    note = p.locator("[data-k=note]")
    note.focus()
    p.keyboard.type("Ask them about @")
    p.locator(".dx-pop .dx-opt").first.wait_for()
    assert "chest" not in p.locator(".dx-pop .dx-opt").first.inner_text(), "the first one is the right one already, so this shows nothing"
    p.keyboard.type("chest")
    p.keyboard.press("Enter")
    app.until(lambda: note.input_value().endswith(") "))
    assert note.input_value() == f"Ask them about Two chest freezers ({app.has.freezer}) "


def test_the_at_list_comes_also_when_its_code_arrives_after_the_words(app: Joined, see: Any) -> None:
    """The list is fetched when a note is first pressed. Somebody quick, or on a slow line, has typed the name before it is there."""
    s, held = see(), []
    s.page.route(re.compile(r"/b-docs-[0-9a-f]+\.js"), lambda r: held.append(r))
    p = s.go(f"customers/{app.has.north}", "[data-k=note]")
    note = p.locator("[data-k=note]")
    note.focus()
    p.keyboard.type("Ask them about @chest")
    p.wait_for_timeout(400)
    assert held, "the list's code was not asked for, so this test shows nothing"
    assert not p.locator(".dx-pop").count()
    for r in held:
        r.continue_()
    p.locator(".dx-pop").get_by_text("Two chest freezers").first.wait_for(timeout=8000)
    p.keyboard.press("Enter")
    assert note.input_value() == f"Ask them about Two chest freezers ({app.has.freezer}) "


def test_a_snippet_goes_into_a_message_and_a_mail(app: Joined, see: Any) -> None:
    """The page of the snippets says "in a doc or a message". No message and no mail took one."""
    for name, text in (("opening", "We open at 8."), ("thanks", "Thank you, {name}.")):
        ok(app.owner.post("/crew/docs/snippets", json={"name": name, "text": text}))
    s = see()
    p = s.go("messages/netie", ".ms-chat .nt-write textarea")
    box = p.locator(".ms-chat .nt-write textarea")
    box.click()
    p.keyboard.type("Hello. ;tha")
    p.locator(".dx-pop").get_by_text(";thanks").wait_for()
    p.keyboard.press("Enter")
    p.get_by_role("textbox", name="Name").fill("Aina")
    p.get_by_role("button", name="Put it in").click()
    app.until(lambda: box.input_value() == "Hello. Thank you, Aina.")
    p.keyboard.type(" ;open")
    p.locator(".dx-pop").get_by_text(";opening").wait_for()
    p.keyboard.press("Enter")
    app.until(lambda: box.input_value() == "Hello. Thank you, Aina. We open at 8.")
    box.fill("")
    s.go("mail/draft-" + str(ok(app.owner.post("/crew/mail/drafts", json={}))["id"]), "[data-k=change], .ml-area")
    if not p.locator(".ml-area").count():
        p.locator("[data-k=change]").click()
    mail = p.locator(".ml-area")
    mail.click()
    p.keyboard.type("Good morning. ;open")
    p.locator(".dx-pop").get_by_text(";opening").wait_for()
    p.keyboard.press("Enter")
    app.until(lambda: mail.input_value() == "Good morning. We open at 8.")
    assert s.wrong == []


def test_a_rename_and_a_change_come_to_a_page_that_is_open(app: Joined, see: Any) -> None:
    live = company.live
    row = live.create("accounts", {"name": "Lantern Books"}, "Olga")
    doc = ok(app.owner.post("/crew/docs", json={"title": "Shop", "md": f"They are [Lantern Books](netie:accounts/{row['id']})."}))["id"]
    s = see()
    p = s.go(f"docs/{doc}", ".dx-at.is-known")
    live.update("accounts", row["id"], {"name": "Lamplight Books"}, row["version"], "Olga")
    p.evaluate("Co.links.stale()")
    p.locator(".dx-at").get_by_text("Lamplight Books").wait_for()
    p.wait_for_timeout(1200)
    assert ok(app.owner.get(f"/crew/docs/{doc}"))["version"] == 1  # seeing a new name writes nothing


def test_300_chips_come_in_one_question_and_stay_quick(app: Joined, see: Any) -> None:
    ids = [company.live.create("tasks", {"title": f"Check pallet {n}"}, "Olga")["id"] for n in range(300)]
    doc = ok(app.owner.post("/crew/docs", json={"title": "Many", "md": "\n\n".join(" ".join(f"[t](netie:tasks/{i})" for i in ids[k : k + 6]) for k in range(0, 300, 6))}))["id"]
    s = see()
    p = s.go(f"docs/{doc}", ".dx-at.is-known")
    p.locator(".dx-at.is-known").nth(299).wait_for(state="attached")
    assert s.pages_asked() == 1
    assert p.evaluate("() => { const t = performance.now(); Co.links.dress(document.querySelector('.dx')); return performance.now() - t; }") < 60


@pytest.mark.parametrize(("route", "wait"), [("activity", ".book .ln"), ("today", ".q"), ("stock/items/{item}", ".ln-back li"), ("thing/deals/{freezer}", ".ln-back li"), ("mail/{letter}?in=all", ".ln-back li"), ("messages/netie", "[data-k=room-say]"), ("stock/orders", ".ln")])
@pytest.mark.parametrize("dark", [False, True])
def test_every_page_with_links_stands_on_a_phone_and_in_the_dark(app: Joined, see: Any, route: str, wait: str, dark: bool) -> None:
    s = see(wide=390, high=844, color_scheme="dark" if dark else "light")
    p = s.go(route.format(**vars(app.has)), "#page:not([hidden])")
    p.locator(wait).first.wait_for(state="attached", timeout=15000)
    p.wait_for_timeout(300)
    assert p.evaluate("document.documentElement.scrollWidth") <= 390
    s.shot(f"{route.split('/')[0].split('?')[0]}-390-{'dark' if dark else 'light'}")


def test_a_viewer_reads_and_changes_nothing(app: Joined, see: Any) -> None:
    p = see(app.vic).go(f"thing/tasks/{app.has.call}", ".ln-facts")
    assert [b.inner_text() for b in p.locator(".ln-head .acts button").all()] == ["Ask Netie"]
    q = see(app.vic).go(f"docs/{app.has.doc}", ".dx-at.is-known")
    assert q.locator(".dx-at.is-shut").count() == 2  # Ben's event, and the letter


def test_without_the_server_the_words_stay(app: Joined, see: Any) -> None:
    s = see()
    p = s.go("today", ".brief h1")
    p.route("**/crew/links/page", lambda r: r.abort())
    text = p.evaluate("""async () => { const el = Co.linked("Ask [Harbour Cafe](netie:accounts/A-1) and T-77 today"); document.querySelector("#page .page__in").append(el); await new Promise((r) => setTimeout(r, 600)); return [el.textContent, el.querySelector("a").className]; }""")
    assert text == ["Ask Harbour Cafe and T-77 today", "ln-w"]
    s.wrong.clear()


def test_an_address_of_this_app_that_is_pasted_in_a_doc_becomes_the_thing(app: Joined, see: Any) -> None:
    doc = ok(app.owner.post("/crew/docs", json={"title": "Paste here", "md": "Start"}))["id"]
    s = see()
    p = s.go(f"docs/{doc}", ".dx-p")
    p.locator(".dx-p").first.click()
    p.keyboard.press("End")
    paste = "(t) => { const d = new DataTransfer(); d.setData('text/plain', t); document.querySelector('.dx').dispatchEvent(new ClipboardEvent('paste', { clipboardData: d, bubbles: true, cancelable: true })); }"
    p.evaluate(paste, f"{app.base}/app#/customers/{app.has.cafe}")
    p.locator(".dx-at").get_by_text("Harbour Cafe").wait_for()
    p.evaluate(paste, "https://elsewhere.example/app#/customers/A-1")
    p.locator(".dx-a").wait_for()
    app.until(lambda: f"[Harbour Cafe](netie:accounts/{app.has.cafe})" in str(ok(app.owner.get(f"/crew/docs/{doc}"))["blocks"]))
    assert p.locator(".dx-at").count() == 1


def test_a_private_thing_put_in_a_doc_keeps_its_name_from_the_others(app: Joined, see: Any) -> None:
    doc = ok(app.owner.post("/crew/docs", json={"title": "With a secret", "md": "Start"}))["id"]
    s = see(app.ben)
    p = s.go(f"docs/{doc}", ".dx-p")
    p.locator(".dx-p").first.click()
    p.keyboard.press("End")
    p.keyboard.type(" @Doctor")
    p.locator(".dx-pop").get_by_text("Doctor in Klang").wait_for()
    p.keyboard.press("Enter")
    app.until(lambda: "netie:events/" in str(ok(app.ben.get(f"/crew/docs/{doc}"))["blocks"]))
    assert "Doctor" in app.ben.get(f"/crew/docs/{doc}").text and "Doctor" not in app.owner.get(f"/crew/docs/{doc}").text
    p.wait_for_timeout(1500)
    assert p.locator(".dx-at").inner_text() == "Doctor in Klang"
