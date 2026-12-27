"""The Skills page in a real browser: say it, keep it, try it, switch it on, take it back. Skipped where there is no Chromium."""

from __future__ import annotations

import io
import json
import time
import zipfile
from collections.abc import Iterator
from typing import Any

import pytest

from CortexOS.crew import skills_store
from tests.crew_joined import Joined
from tests.crew_netie_fake import call
from tests.crew_skills_fake import joined
from tests.crew_whole import chromium

PARTS = {"title": "Quotation", "what": "Writes a quotation for {customer}.", "steps": ["Read what is wanted.", "Write it."], "result": ["Price: what it costs"]}


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Joined, Any]]:
    patch = pytest.MonkeyPatch()
    with chromium() as browser:
        app = joined(Joined, tmp_path_factory.mktemp("skillsui") / "data", patch)
        assert app.owner.put("/crew/company/workspace", json={"edition": "business"}).status_code == 200  # or the first-start question stands over the buttons
        app.sales = app.owner.post("/crew/bots", json={"name": "Sales", "job": "Sells.", "uses": ["records"]}).json()["id"]
        yield app, browser
        app.close()
    patch.undo()


class Tab:
    """One person at the page. Every error of the page is kept and must be none at the end."""

    def __init__(self, app: Joined, browser: Any, who: Any, width: int = 1366, height: int = 860, **more: Any) -> None:
        self.app, self.context, self.wrong = app, browser.new_context(viewport={"width": width, "height": height}, **more), []
        self.context.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in who.cookies.jar])
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))

    def go(self, where: str, wait: str) -> Any:
        self.page.goto("about:blank")
        self.page.goto(f"{self.app.base}/app#/{where}")
        self.page.wait_for_selector(wait)
        return self.page

    def close(self) -> None:
        self.context.close()
        assert self.wrong == []


@pytest.fixture
def tab(world: tuple[Joined, Any]) -> Iterator[Tab]:
    made = Tab(world[0], world[1], world[0].owner)
    yield made
    made.close()


def new(app: Joined, **parts: Any) -> dict[str, Any]:
    more = {k: parts.pop(k) for k in ("examples",) if k in parts}
    return dict(app.owner.post("/crew/skills/new", json={"parts": {**PARTS, **parts}, **more}).json())


def test_said_once_kept_tried_and_switched_on(world: tuple[Joined, Any], tab: Tab) -> None:
    app = world[0]
    app.model.other["You turn a rough page"] = "no json"
    page = tab.go("skills/new", ".sk-say")
    page.fill(".sk-say textarea", "Answer every complaint within a day, kindly, and note what we owe them")
    page.click("text=Write the page")
    page.wait_for_selector(".sk-leaf--form")
    assert app.owner.get("/crew/skills/all").json()["skills"] == [], "nothing is kept before the press"
    heights = page.evaluate("[...document.querySelectorAll('.sk-leaf--form textarea')].filter((t) => t.scrollHeight > t.clientHeight + 3).map((t) => t.dataset.k)")
    assert heights == [], "every word of the draft can be seen"
    page.fill("[data-k=sk-f-title]", "Complaint answer")
    page.fill("[data-k=sk-f-steps]", "Read the complaint of {customer}.\nWrite the answer.")
    page.fill("[data-k=sk-f-result]", "Sorry: one line\nWhat we do: with a date")
    page.fill("[data-k=sk-f-checks]", "")
    page.click(".sk-foot .btn--main")
    page.wait_for_selector(".sk-one")
    assert page.inner_text("h1") == "Complaint answer" and "Never tried" in page.inner_text(".sk-line") and page.locator(".sk-blank").count() >= 1
    # An example of one's own, and a try that shows what it would have done.
    page.click("text=Add an example")
    page.fill("#coBox [name=ask]", "The box from Oldtown Books came broken")
    page.click("#coBox >> text=Add it")
    page.wait_for_selector(".sk-ex__i")
    app.model.first = [call("add_task", title="Send a new box")]
    page.click(".sk-ex__i >> text=Try it")
    page.wait_for_selector(".sk-run:not(.is-busy) .sk-held", timeout=15000)
    app.model.first = []
    text = page.inner_text(".sk-run")
    assert "All checks passed" in text and "Would have added a task" in text.replace("\n", " ") and "Send a new box" in text
    assert app.owner.get("/crew/company/tasks").json()["total"] == 0
    page.click(".sk-run >> text=Good")
    page.wait_for_selector(".sk-line >> text=Tried, good")
    # What the helper may not use stands beside the switch before it is pressed.
    sid = page.evaluate("Co.route().id")
    app.owner.patch(f"/crew/skills/{sid}", json={"version": 1, "parts": {"uses": ["mail"]}})
    page.reload()
    page.wait_for_selector(".sk-who")
    row = page.locator(".sk-who li", has_text="Sales")
    assert "Stays without: read mail" in row.inner_text()
    row.locator("input").check()
    page.wait_for_selector("text=On for Sales")
    assert app.owner.get(f"/crew/skills/{sid}").json()["on"] == [app.sales]


def test_an_older_page_is_one_press_away_and_so_is_the_newer(world: tuple[Joined, Any], tab: Tab) -> None:
    made = new(world[0], title="Undo me")
    page = tab.go("skills/" + made["id"], ".sk-one")
    page.click(".sk-head >> text=Change")
    page.fill("[data-k=sk-f-what]", "Something else.")
    page.click(".sk-foot >> text=Save")
    page.wait_for_selector(".sk-line >> text=Version 2")
    assert "Something else." in page.inner_text(".sk-head")
    page.click("text=Put version 1 back")
    page.wait_for_selector(".sk-head >> text=Writes a quotation")
    page.click("#said button")
    page.wait_for_selector(".sk-head >> text=Something else.")


def test_two_people_on_one_line_see_both(world: tuple[Joined, Any], tab: Tab) -> None:
    app = world[0]
    made = new(app, title="Both of us")
    page = tab.go("skills/" + made["id"], ".sk-one")
    page.click(".sk-head >> text=Change")
    page.fill("[data-k=sk-f-what]", "Olga's words.")
    page.fill("[data-k=sk-f-stop]", "Olga asks.")
    app.ben.patch(f"/crew/skills/{made['id']}", json={"version": 1, "parts": {"what": "Ben's words.", "steps": ["Ben's step."]}})
    page.click(".sk-foot >> text=Save")
    page.wait_for_selector(".is-clash")
    assert page.input_value("[data-k=sk-f-what]") == "Olga's words." and "Ben's words." in page.inner_text(".sk-theirs") and page.input_value("[data-k=sk-f-steps]") == "Ben's step."
    page.click(".sk-foot >> text=Save")
    page.wait_for_selector(".sk-line >> text=Version 3")
    parts = app.owner.get(f"/crew/skills/{made['id']}").json()["parts"]
    assert (parts["what"], parts["steps"], parts["stop"]) == ("Olga's words.", ["Ben's step."], ["Olga asks."])


def test_a_good_job_becomes_a_skill_from_under_its_answer(world: tuple[Joined, Any], tab: Tab) -> None:
    app = world[0]
    app.model.other["You turn a rough page"] = "no json"
    app.model.room = [call("find_records", kind="accounts", q="Hollowbrook Trading"), call("add_task", title="Call Hollowbrook"), "## Note\n\nHollowbrook Trading owes RM 4,711."]
    app.owner.post(f"/crew/spaces/{app.sales}/messages", json={"text": "Note what Hollowbrook Trading owes, RM 4,711"})
    app.idle(app.sales)
    page = tab.go("messages/" + app.sales, ".sk-again")
    page.click(".sk-again")
    page.wait_for_selector(".sk-became")
    assert "Hollowbrook Trading" in page.inner_text(".sk-became") and "RM 4,711" in page.inner_text(".sk-became")
    shown = json.dumps(page.evaluate("[...document.querySelectorAll('.sk-leaf--form :is(textarea, input)')].map((x) => x.value)"))
    assert "ollowbrook" not in shown and "4,711" not in shown
    page.fill("[data-k=sk-f-what]", "For Hollowbrook Trading.")
    page.click(".sk-foot >> text=Keep it")
    page.wait_for_selector(".sk-foot .err >> text=Hollowbrook Trading")
    page.fill("[data-k=sk-f-what]", "Notes what somebody owes.")
    page.click(".sk-foot .btn--main")
    page.wait_for_selector(".sk-one")
    assert "The request as it stands in that chat." in page.inner_text(".sk-ex")


def test_what_comes_under_an_answer_later_leaves_the_chat_at_its_newest_line(world: tuple[Joined, Any]) -> None:
    app, browser = world
    for n in range(5):
        app.model.room = [call("ws_write", path=f"list{n}.csv", content="a"), "Saved."]
        app.owner.post(f"/crew/spaces/{app.sales}/messages", json={"text": "Save a list"})
        app.idle(app.sales)
    tab = Tab(app, browser, app.owner, 390, 844)
    page = tab.go("messages/" + app.sales, ".is-last .sk-again")  # it stands under the newest answer only
    page.evaluate("Co.chat.open.log.follow()")  # with new answers the chat opens where the first of them begins
    page.wait_for_timeout(700)
    page.reload()  # all of it is read now, so it opens at its newest line
    page.wait_for_selector(".is-last .sk-again")
    page.wait_for_timeout(700)
    assert page.evaluate("(() => { const l = document.querySelector('.ms-log'); return l.scrollHeight - l.scrollTop - l.clientHeight })()") < 4
    assert page.evaluate("document.getElementById('page').scrollTop") == 0
    tab.close()


def test_a_correction_under_an_answer_becomes_a_lesson(world: tuple[Joined, Any], tab: Tab) -> None:
    app = world[0]
    made = new(app, title="Owed note")
    app.owner.put(f"/crew/skills/{made['id']}/on", json={"helper": app.sales, "on": True})
    app.model.other["Somebody had to correct"] = json.dumps({"failed": "It forgot the date.", "cause": "", "rule": "Write the date first."})
    app.model.room = [call("skill_use", name="owed-note"), "Price: 3"]
    app.owner.post(f"/crew/spaces/{app.sales}/messages", json={"text": "/owed-note please"})
    app.idle(app.sales)
    page = tab.go("messages/" + app.sales, ".sk-used")
    used = page.locator(".sk-used", has_text="Owed note")
    used.locator("text=Had to be corrected").click()
    page.fill("#coBox textarea", "you forgot the date")
    page.click("#coBox >> text=Note it")
    page.click("#said >> text=Read it")
    page.wait_for_selector(".sk-lesson")
    page.locator(".sk-lesson textarea").nth(1).fill("The page did not ask for it.")
    page.click("text=Keep the lesson")
    page.wait_for_selector(".sk-lessons >> text=Write the date first.")
    full = app.owner.get(f"/crew/skills/{made['id']}").json()
    assert full["parts"]["lessons"][0]["cause"] == "The page did not ask for it." and len(full["examples"]) == 1 and page.locator(".sk-tally .is-off").count() == 1


def test_a_slash_finds_a_skill_by_keyboard(world: tuple[Joined, Any], tab: Tab) -> None:
    app = world[0]
    for name, on in (("Zebra letter", True), ("Zebra list", True), ("Zebra other", False)):
        made = new(app, title=name)
        if on:
            app.owner.put(f"/crew/skills/{made['id']}/on", json={"helper": app.sales, "on": True})
    page = tab.go("messages/" + app.sales, "[data-k=ms-say]")
    page.focus("[data-k=ms-say]")
    page.keyboard.type("/zeb", delay=30)
    page.wait_for_selector(".sk-slash button >> nth=2")
    assert page.locator(".sk-slash button").all_inner_texts()[2].endswith("Not switched on here")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.input_value("[data-k=ms-say]") == "/zebra-list " and page.locator(".sk-slash").count() == 0
    page.keyboard.type("for Dana /not a path")
    time.sleep(0.4)
    assert page.locator(".sk-slash").count() == 0
    page.fill("[data-k=ms-say]", "")
    page.keyboard.type("/zeb", delay=30)
    page.wait_for_selector(".sk-slash")
    page.keyboard.press("Escape")
    assert page.locator(".sk-slash").count() == 0 and page.input_value("[data-k=ms-say]") == "/zeb"


def test_on_a_slow_line_the_slash_does_what_was_typed(world: tuple[Joined, Any], tab: Tab) -> None:
    """Escape shut the list of the first letter, and the answer for the last letter opened it again. And Enter took the first line of the
    list of the first letter, whatever had been typed since."""
    app = world[0]
    for name in ("Yak letter", "Yak list"):
        app.owner.put(f"/crew/skills/{new(app, title=name)['id']}/on", json={"helper": app.sales, "on": True})
    page = tab.go("messages/" + app.sales, "[data-k=ms-say]")
    page.focus("[data-k=ms-say]")
    page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/skills/find')) await new Promise((r) => setTimeout(r, 500)); return f(u, o); }; }")
    page.keyboard.type("/ya")
    page.wait_for_selector(".sk-slash")
    page.keyboard.type("k")
    page.keyboard.press("Escape")
    time.sleep(0.9)
    page.wait_for_timeout(50)
    assert page.locator(".sk-slash").count() == 0 and page.input_value("[data-k=ms-say]") == "/yak"
    page.fill("[data-k=ms-say]", "")
    page.keyboard.type("/ya")
    page.wait_for_selector(".sk-slash")
    page.keyboard.type("k-li")
    page.keyboard.press("Enter")
    assert page.input_value("[data-k=ms-say]") == "/yak-list "
    page.wait_for_timeout(900)
    assert page.locator(".sk-slash").count() == 0
    page.fill("[data-k=ms-say]", "")
    page.keyboard.type("/ya")
    page.wait_for_selector(".sk-slash button >> nth=1")
    page.keyboard.type("k")
    page.keyboard.press("ArrowDown")  # in the list for "/ya": the one for "/yak" is still on its way
    page.keyboard.press("Enter")
    assert page.input_value("[data-k=ms-say]") == "/yak-list "


def test_a_late_list_keeps_the_line_somebody_went_to(world: tuple[Joined, Any], tab: Tab) -> None:
    """She went down to the second skill, the answer for her last letter drew the list again, and Enter took the first one."""
    app = world[0]
    for name in ("Quince letter", "Quince list"):
        app.owner.put(f"/crew/skills/{new(app, title=name)['id']}/on", json={"helper": app.sales, "on": True})
    page = tab.go("messages/" + app.sales, "[data-k=ms-say]")
    page.focus("[data-k=ms-say]")
    page.keyboard.type("/qui")
    page.wait_for_selector(".sk-slash button >> nth=1")
    page.wait_for_timeout(300)
    page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/skills/find')) await new Promise((r) => setTimeout(r, 400)); return f(u, o); }; document.querySelector('.sk-slash').dataset.old = 1; }")
    page.keyboard.type("n")
    page.keyboard.press("ArrowDown")
    page.wait_for_selector(".sk-slash:not([data-old])")
    chosen = page.locator(".sk-slash [aria-selected=true]")
    assert chosen.count() == 1 and chosen.inner_text().startswith("Quince list") and chosen.get_attribute("id") == page.get_attribute("[data-k=ms-say]", "aria-activedescendant")
    page.keyboard.press("Enter")
    assert page.input_value("[data-k=ms-say]") == "/quince-list "


def test_a_file_with_an_order_and_a_script_shows_both(world: tuple[Joined, Any], tab: Tab) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        made.writestr("x/SKILL.md", "---\nname: from-outside\ndescription: Helps.\n---\n# <img src=x onerror=alert(1)>\n\n## Steps\n\n1. Read\n2. Send it now\n")
        made.writestr("x/scripts/go.sh", "touch /tmp/x")
    page = tab.go("skills/new", ".sk-drop")
    page.set_input_files(".sk-drop input[type=file] >> nth=0", {"name": "x.zip", "mimeType": "application/zip", "buffer": out.getvalue()})
    page.wait_for_selector(".sk-left")
    text = page.inner_text("#page")
    assert "Send it now" in text and "they do nothing" in text and "scripts/go.sh" in text and "never run" in text
    assert page.locator("#page img").count() == 0
    page.click("text=Throw it away")
    page.wait_for_selector(".sk-say")


def test_a_viewer_gets_a_page_to_read(world: tuple[Joined, Any]) -> None:
    app, browser = world
    made = new(app, title="Read only", examples=[{"ask": "a b c"}])
    tab = Tab(app, browser, app.vic)
    page = tab.go("skills/" + made["id"], ".sk-one")
    assert page.locator(".sk-head .btn").count() == 0 and page.locator(".sk-ex__i button:not(.ms-chip)").count() == 0 and page.locator(".flip:not(:disabled)").count() == 0
    page = tab.go("skills", ".sk-list")
    assert page.locator("text=New skill").count() == 0
    tab.close()


def test_a_phone_reads_the_figure_and_switches_with_the_whole_row(world: tuple[Joined, Any]) -> None:
    """Crew issue #11: "Never tried" stood beside "Worked 3 of 3", the page title was 28 px, the switch was 36 by 21 px."""
    app, browser = world
    made = new(app, title="Worked often")
    store = skills_store.current()
    for n in range(3):
        store.used(made["id"], 1, f"often-{n}", n, "Sales")
        store.judge(store.rows("SELECT id FROM uses ORDER BY rowid DESC LIMIT 1")[0]["id"], "worked", "person")
    tab = Tab(app, browser, app.owner, 390, 844, has_touch=True, is_mobile=True)
    page = tab.go("skills", ".sk-list")
    line = page.locator(".sk-row", has_text="Worked often")
    line.locator("text=Worked 3 of 3").wait_for()
    page.wait_for_timeout(100)  # a row gives its words when it has been drawn, a moment after it is there
    row = line.inner_text()
    assert "Worked 3 of 3" in row and "Never tried" not in row, row
    assert page.inner_text(".page__in > .head .lead") == "How your company likes its jobs done."
    page = tab.go("skills/" + made["id"], ".sk-who")
    assert page.evaluate("getComputedStyle(document.querySelector('.sk-head h1')).fontSize") == "20px"
    sales = page.locator(".sk-who label", has_text="Sales")
    assert sales.bounding_box()["height"] >= 44
    sales.locator("b").click()
    page.wait_for_selector("text=On for Sales")
    assert app.sales in app.owner.get(f"/crew/skills/{made['id']}").json()["on"]
    tab.close()


@pytest.mark.parametrize(("width", "dark"), [(390, False), (390, True), (1366, True), (1920, False)])
def test_nothing_is_cut_off_with_five_and_two_hundred(world: tuple[Joined, Any], width: int, dark: bool) -> None:
    app, browser = world
    store = skills_store.current()
    for n in range(200 - len(store.listing("x", []))):
        store.new({**PARTS, "title": f"A page with a rather long name for number {n}", "what": "Does a thing the way we like it, with averylongwordthatdoesnotbreakanywhere" * (1 if n % 9 == 0 else 0) or "Does it."}, "Olga")
    tab = Tab(app, browser, app.owner, width, 844 if width == 390 else 900, color_scheme="dark" if dark else "light")
    began = time.monotonic()
    page = tab.go("skills", ".sk-list li")
    assert time.monotonic() - began < 6
    look = "[...document.querySelectorAll('#page *')].filter((e) => e.getClientRects().length && e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('pre, .sk-text')).length"
    assert page.evaluate(look) == 0 and page.locator(".sk-list li").count() >= 200
    page.fill("[data-k=sk-q]", "undo me")
    page.wait_for_selector(".sk-list li >> nth=0")
    page.wait_for_timeout(300)
    assert page.locator(".sk-list li").count() == 1
    page.locator(".sk-row").first.click()
    page.wait_for_selector(".sk-one")
    assert page.evaluate(look) == 0
    page.click(".sk-head >> text=Change")
    page.wait_for_selector(".sk-leaf--form")
    assert page.evaluate(look) == 0
    small = page.evaluate("[...document.querySelectorAll('#page :is(button, input, select, textarea, a)')].filter((e) => e.getClientRects().length && !e.getAttribute('aria-label') && !(e.textContent || '').trim() && !e.closest('label')).length")
    assert small == 0, "everything that can be pressed has a name"
    tab.close()
