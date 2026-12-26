"""What simulated users tripped on, each as they did it: files from a chat, words for a day, a reminder, a short new task,
a personal workspace that does not talk business, menus and sheets on a small screen, ticking, contrast, motion, a task from a file."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.test_crew_editions_ui import app, browser, go, open_  # noqa: F401 - the same fixtures

sync_api = pytest.importorskip("playwright.sync_api")


def tasks(app: Joined) -> list[dict[str, Any]]:
    got = app.owner.get("/crew/company/tasks").json()
    return got if isinstance(got, list) else got.get("items", got.get("tasks"))


def make(app: Joined, **fields: Any) -> dict[str, Any]:
    res = app.owner.post("/crew/company/tasks", json={"owner": "me", **fields})
    assert res.status_code in {200, 201}, res.text
    return res.json()


def named(app: Joined, title: str) -> dict[str, Any]:
    return next(t for t in tasks(app) if t["title"] == title)


def until(page: Any, js: str, arg: Any = None) -> None:
    page.wait_for_function(js, arg=arg, timeout=8000)


# -- 1 ------------------------------------------------------------------------------------------------------------


def test_a_file_sent_in_a_chat_is_in_files_and_opens_from_the_chat(app: Joined, open_: Any) -> None:
    page = open_("personal", 390, "messages/netie")
    page.wait_for_selector("#page textarea, .chat textarea")
    page.locator("input[type=file]").first.set_input_files({"name": "from-phone.txt", "mimeType": "text/plain", "buffer": b"Total RM 96.80, due 24/12/2026"})
    box = page.locator("textarea:visible").first
    box.fill("Look at this")
    page.locator("#page .ms-send").click()
    chip = page.locator("a.nt-file", has_text="from-phone.txt").first
    chip.wait_for(timeout=15000)
    assert any(f["name"] == "from-phone.txt" for f in app.owner.get("/crew/docs/files").json()["files"])
    chip.click()
    page.wait_for_function("() => location.hash.startsWith('#/docs/file/own-')")


def test_a_message_sent_before_the_chat_was_read_goes_out(open_: Any) -> None:
    """On a slow line the box is there before what was said. What you write and attach in that moment is sent, not lost."""
    page = open_("personal", 390, "tasks")
    page.wait_for_selector("#page .page--tasks")
    held: list[Any] = []
    through: list[bool] = []
    # what a page asks for together goes in one request, /crew/pack
    page.route(re.compile(r"/crew/(netie/room$|pack\?.*netie%2Froom)"), lambda r: r.continue_() if through or r.request.method != "GET" else held.append(r))
    page.evaluate("location.hash = '#/messages/netie'")
    page.wait_for_selector("#page textarea")
    for _ in range(60):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the page did not ask for the room"
    page.locator("#page input[type=file]").first.set_input_files({"name": "early.txt", "mimeType": "text/plain", "buffer": b"Total RM 12.40"})
    page.locator("#page textarea").first.fill("Look at this early one")
    page.locator("#page .ms-send").click()
    page.wait_for_timeout(300)
    through.append(True)
    for r in list(held):
        r.continue_()
    page.locator("a.nt-file", has_text="early.txt").first.wait_for(timeout=10000)
    assert "Not sent" not in page.inner_text("#page")


def test_a_sheet_on_a_phone_is_solid_and_the_page_behind_steps_back(open_: Any) -> None:
    page = open_("business", 390, "jobs")
    page.tap("#barAdd")
    page.wait_for_selector(".menu.is-open")
    page.wait_for_timeout(300)
    ground, blur, shade = page.evaluate("""(() => { const m = document.querySelector('.menu'), s = getComputedStyle(m);
        return [s.backgroundColor, s.backdropFilter || 'none', getComputedStyle(m, '::backdrop').backgroundColor]; })()""")
    assert ground.startswith("rgb(") and blur == "none", (ground, blur)  # rgba: the words below shine through
    assert shade.startswith("rgba(") and not shade.endswith(", 0)"), shade


def test_a_page_drawn_again_while_it_comes_in_is_the_one_you_get(open_: Any) -> None:
    """A page change waits for the next frame. A page drawn again before that frame has to win, or the older one, which
    nobody fills any more, takes its place: an empty Chat."""
    page = open_("personal", 390, "tasks")
    page.wait_for_selector("#page .page--tasks")
    page.evaluate("""async () => {
        const wait = (ms) => new Promise((done) => setTimeout(done, ms));
        document.startViewTransition = (change) => {   // a slow frame
            const done = wait(400).then(change); return { ready: done, finished: done, updateCallbackDone: done, skipTransition() {} };
        };
        await Co.load("chat"); location.hash = "#/messages/netie"; await wait(150); Co.refresh(); await wait(600);
    }""")
    page.wait_for_selector("#page textarea", timeout=5000)
    assert page.evaluate("document.body.dataset.page") == "messages" and page.locator("#page > .page__in").count() == 1


# -- 2 ------------------------------------------------------------------------------------------------------------

# Friday 25 December 2026
WORDS = [
    ("Buy milk on Friday", "Buy milk", "2027-01-01", None),
    ("Friday 3pm", "Friday 3pm", "2027-01-01", "15:00"),
    ("Call mum tomorrow", "Call mum", "2026-12-26", None),
    ("Bayar sewa besok", "Bayar sewa", "2026-12-26", None),
    ("Jumpa doktor Jumaat", "Jumpa doktor", "2027-01-01", None),
    ("星期五交报告", "交报告", "2027-01-01", None),
    ("明天买牛奶", "买牛奶", "2026-12-26", None),
    ("Submit report today at 17:30", "Submit report", "2026-12-25", "17:30"),
    ("Read the Friday review notes", "Read the Friday review notes", None, None),
]


def test_one_parser_reads_a_day_in_the_words(open_: Any) -> None:
    page = open_("business", 1280, "tasks")
    got = page.evaluate("(words) => words.map((w) => { const r = Co.readWhen(w, new Date(2026, 11, 25, 10, 0)); return [w, r.title, r.due_on || null, r.due_time || null]; })", [w[0] for w in WORDS])
    assert got == [list(w) for w in WORDS]


@pytest.mark.parametrize("where", ["sheet", "quick"])
def test_the_day_is_shown_before_saving_and_can_be_taken_off(app: Joined, open_: Any, where: str) -> None:
    page = open_("business", 390 if where == "sheet" else 1280, "tasks")
    if where == "sheet":
        page.tap("#barAdd")
        field = page.locator("dialog[open] [name=title]")
    else:
        field = page.locator("#quick")
    field.fill(f"Water the plants {where} tomorrow")
    chip = page.locator(".when-chip:visible")
    chip.wait_for()
    chip.click()
    assert not page.locator(".when-chip:visible").count()
    field.press("Enter")
    page.wait_for_timeout(1200)
    assert not named(app, f"Water the plants {where} tomorrow")["due_on"]
    if where == "sheet":
        page.tap("#barAdd")
    field.fill(f"Feed the cat {where} tomorrow")
    page.locator(".when-chip:visible").wait_for()
    field.press("Enter")
    page.wait_for_timeout(1200)
    assert named(app, f"Feed the cat {where}")["due_on"]


# -- 3 ------------------------------------------------------------------------------------------------------------


def test_at_its_time_a_task_is_told_inside_the_app(app: Joined, open_: Any) -> None:
    now = datetime.now() - timedelta(minutes=2)
    t = make(app, title="Take the medicine", due_on=now.strftime("%Y-%m-%d"), due_time=now.strftime("%H:%M"))
    page = open_("personal", 390, "tasks")
    card = page.locator(".remind", has_text="Take the medicine")
    card.wait_for(timeout=8000)
    assert [b.strip() for b in card.locator("button").all_inner_texts()] == ["Done", "In an hour", "Tomorrow"]
    card.get_by_role("button", name="In an hour").click()
    until(page, "() => !document.querySelector('.remind')")
    page.wait_for_timeout(600)
    assert named(app, "Take the medicine")["due_time"] != t["due_time"]
    make(app, title="Renew the passport", due_on=(datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d"))
    go(page, "today")
    assert "Renew the passport" in page.inner_text("#page"), "Today shows what comes next, not only what is late"


# -- 4 ------------------------------------------------------------------------------------------------------------


def test_a_new_task_asks_for_title_and_day_and_steps_are_ticked_in_it(app: Joined, open_: Any) -> None:
    page = open_("business", 390, "tasks")
    page.tap("#barAdd")
    box = page.locator("dialog[open]")
    box.locator("[name=title]").wait_for()
    assert box.locator("input:visible, select:visible, textarea:visible").count() == 2
    box.locator("[name=title]").fill("Write the thesis")
    box.get_by_text("More", exact=True).click()
    assert box.locator("[name=owner]").is_visible()
    step = box.get_by_placeholder("Add a step")
    for s in ("Finish section 2", "Fix references"):
        step.fill(s)
        step.press("Enter")
    box.get_by_role("button", name="Add task").click()
    page.wait_for_timeout(1200)
    assert named(app, "Write the thesis")["steps"] == "[ ] Finish section 2\n[ ] Fix references"
    page.locator(".r--pick", has_text="Write the thesis").locator(".name").click()
    page.locator("dialog[open]").get_by_label("Fix references", exact=True).check()
    page.locator("dialog[open]").get_by_role("button", name="Save").click()
    page.wait_for_timeout(1200)
    assert named(app, "Write the thesis")["steps"] == "[ ] Finish section 2\n[x] Fix references"


# -- 5 ------------------------------------------------------------------------------------------------------------


def test_a_personal_workspace_does_not_talk_business(open_: Any) -> None:
    page = open_("personal", 390, "tools")
    text = page.inner_text("#page")
    assert "For a business" not in text and "Customers" not in text and "Deals" not in text
    page.locator("#barWs").wait_for()
    go(page, "tasks")
    page.tap("#barAdd")
    page.locator("dialog[open]").get_by_text("More", exact=True).click()
    said = page.inner_text("dialog[open]").lower()
    assert "customer" not in said and "deal" not in said and "company" not in said
    page.keyboard.press("Escape")
    go(page, "calendar")
    page.wait_for_timeout(500)
    assert "Let customers book" not in page.inner_text("body")
    go(page, "today")
    today = page.inner_text("#page")
    assert "Accounts" not in today and "Priya" not in today, "the mail of a business is not on a personal Today"
    page.keyboard.press("Control+j")
    page.wait_for_selector("#dock")
    assert "company" not in page.inner_text("#dock").lower()


# -- 6 ------------------------------------------------------------------------------------------------------------


def inside(page: Any, selector: str) -> bool:
    return page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.left >= 0 && r.top >= 0 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5; }", selector)


def test_a_menu_stays_while_something_else_moves(app: Joined, open_: Any) -> None:
    """Any movement on the page shut it: the words of an answer that came in beside it, and the last glide of the finger that had
    scrolled to the button. It looked as if the press did nothing."""
    for n in range(30):
        make(app, title=f"Task number {n}")
    page = open_("business", 1280, "tasks")
    page.evaluate("""() => { const log = document.createElement('div'); log.id = 'aside-log'; log.style.cssText = 'position:fixed;right:0;bottom:0;width:80px;height:60px;overflow:auto';
      log.innerHTML = '<p style="height:900px">Words that come in</p>'; document.body.append(log); }""")
    page.locator('#page [data-k^="u"]').nth(3).click()  # the date of a task
    page.wait_for_selector(".menu.is-open")
    page.evaluate("document.getElementById('aside-log').scrollTop = 300")
    page.wait_for_timeout(200)
    assert page.locator(".menu.is-open").count() == 1
    page.evaluate("document.getElementById('page').scrollTop += 120")  # its own row moves away from it
    until(page, "() => !document.querySelector('.menu.is-open')")


@pytest.mark.only_chromium("a finger that moves is sent through Chromium's own tools")
def test_menus_and_sheets_stay_on_the_screen(app: Joined, open_: Any) -> None:
    make(app, title="Collect medicine")
    page = open_("business", 390, "tasks")
    row = page.locator(".r--pick", has_text="Collect medicine")
    row.wait_for()
    row.evaluate("(li) => li.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(500)
    b = row.bounding_box()
    cdp = page.context.new_cdp_session(page)
    x, y = b["x"] + b["width"] * 0.55, b["y"] + b["height"] / 2
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for n in range(1, 9):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x - 160 * n / 8, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_selector("[role=menu]")
    page.wait_for_timeout(500)
    assert inside(page, "[role=menu]")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 420})  # the keyboard is up
    page.tap("#barAdd")
    page.wait_for_selector("dialog[open] [name=title]")
    page.locator("dialog[open]").get_by_text("More", exact=True).click()
    page.locator("dialog[open] [name=detail]").focus()
    page.wait_for_timeout(500)
    assert inside(page, "dialog[open] h2") and inside(page, "dialog[open] .box__do .btn--main")


# -- 7 ------------------------------------------------------------------------------------------------------------

BROKEN = """(root) => { const out = []; const walk = document.createTreeWalker(document.querySelector(root), NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) { if (!n.parentElement.checkVisibility() || n.parentElement.closest("input, .sr, a.ln, [title]:not(.name)") || n.parentElement.getBoundingClientRect().width <= 1) continue;
    for (const m of n.data.matchAll(/[A-Za-z0-9]{2,}/g)) { const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length); if (new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size > 1) out.push(m[0]); } }
  return out; }"""


def test_at_150_percent_no_word_breaks_and_the_date_goes_under(app: Joined, open_: Any) -> None:
    make(app, title="Submit literature review draft", due_on="2027-01-12")
    page = open_("business", 390, "tasks")
    page.set_viewport_size({"width": 260, "height": 563})
    page.wait_for_timeout(500)
    for at in ("tasks", "today", "tools", "numbers"):
        go(page, at)
        assert page.evaluate(BROKEN, "#page") == [], at
        assert page.evaluate("document.getElementById('page').scrollWidth <= document.getElementById('page').clientWidth + 1"), at
    go(page, "tasks")
    row = page.locator(".r--pick", has_text="Submit literature")
    title, date = row.locator(".name").bounding_box(), row.locator("[data-k^=u]").bounding_box()
    assert date["y"] >= title["y"] + title["height"] - 4
    go(page, "numbers")
    page.wait_for_selector(".fig__v")
    assert len(set(page.evaluate("[...document.querySelectorAll('#page .fig__v')].map((e) => Math.round(e.getBoundingClientRect().left))"))) == 1


# -- 8 ------------------------------------------------------------------------------------------------------------


def test_a_tick_is_seen_named_and_undone(app: Joined, open_: Any) -> None:
    t = make(app, title="Return library books")
    page = open_("business", 1280, "tasks")
    row = page.locator(f'.r--pick[data-id="{t["id"]}"]')
    # The row is struck through for a moment before it goes. The page itself keeps what it saw: a look from here comes too late on a busy machine.
    page.evaluate("""(id) => { window.struck = []; new MutationObserver(() => {
        const li = document.querySelector(`#page .r--pick[data-id="${id}"]`);
        if (li?.classList.contains("is-ticking")) window.struck.push(getComputedStyle(li.querySelector(".name")).textDecorationLine);
    }).observe(document.querySelector("#page"), { subtree: true, attributes: true, attributeFilter: ["class"] }); }""", t["id"])
    row.locator(".dotbtn").click()
    row.wait_for(state="detached")
    assert "line-through" in page.evaluate("window.struck")
    page.get_by_text("“Return library books” done").wait_for()
    page.keyboard.press("Control+z")
    row.wait_for()
    assert named(app, "Return library books")["status"] == "todo"
    page.keyboard.press("Control+k")
    for name in ("New task", "New note", "Record"):
        page.locator("dialog[open] input").first.fill(name)
        page.locator("dialog[open] [role=option]", has_text=name).first.wait_for()


# -- 9 ------------------------------------------------------------------------------------------------------------

CONTRAST = """() => {
  const c = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (s) => { c.clearRect(0, 0, 1, 1); c.fillStyle = "#000"; c.fillStyle = s; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const lum = (x) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(x[0]) + 0.7152 * f(x[1]) + 0.0722 * f(x[2]); };
  const behind = (e) => { const stack = []; for (let n = e; n; n = n.parentElement) stack.push(rgba(getComputedStyle(n).backgroundColor)); const dark = matchMedia("(prefers-color-scheme: dark)").matches; return stack.reverse().reduce((under, top) => over(top, under), dark ? [20, 22, 22, 1] : [255, 255, 255, 1]); };
  const out = [];
  for (const e of document.querySelectorAll(".nt-m__t, .nt-m__t a, .nt-m__s, .ms-you__b, .ms-chip, .say-foot time, a.nt-file, .msg, .mine, .mine *, .chip, .ln, .when-chip, .said, .said button")) {
    if (!e.checkVisibility() || !e.textContent.trim()) continue; const bg = behind(e), fg = over(rgba(getComputedStyle(e).color), bg), a = lum(fg), b = lum(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 4.5) out.push(`${e.className} ${ratio.toFixed(2)} "${e.textContent.trim().slice(0, 30)}"`);
  }
  return out; }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_bubble_and_chip_can_be_read(app: Joined, open_: Any, theme: str) -> None:
    for thread in ("me", ""):  # my own chat stands in the panel, the room of everyone in Chat
        app.owner.post("/crew/netie/room", json={"text": "Netie, please look at this.", "thread": thread})
    make(app, title="Waits on another", blocked_by=[app.made.call])
    page = open_("business", 1280, "tasks", color_scheme=theme)
    page.wait_for_selector(".r--pick")
    page.keyboard.press("Control+j")
    try:
        page.wait_for_selector("#dock .nt-m__t", timeout=15000)
    except Exception as exc:  # Safari's engine stops here in CI and nowhere else, so it says what it sees
        raise AssertionError(page.evaluate("[Look.dock.isOpen, document.getElementById('dock').hidden, document.getElementById('dock').innerText.slice(0, 300), Co.several, document.activeElement?.outerHTML.slice(0, 120)]")) from exc
    page.wait_for_timeout(600)
    assert page.evaluate(CONTRAST) == []
    go(page, "messages/netie")
    page.wait_for_selector(".nt-m__t")
    assert page.evaluate(CONTRAST) == []


# -- 10 -----------------------------------------------------------------------------------------------------------


def test_old_text_is_gone_before_new_and_no_hover_without_a_mouse(open_: Any) -> None:
    page = open_("business", 1280, "tasks")
    page.wait_for_selector(".r--pick")
    got = page.evaluate("""async () => { location.hash = "#/customers"; for (let i = 0; i < 60; i++) { const a = document.getAnimations().filter((x) => /view-transition-(old|new)\\(page\\)/.test(x.effect.pseudoElement || ""));
      if (a.length > 1) { const t = (k) => a.filter((x) => x.effect.pseudoElement.includes(k)).map((x) => x.effect.getTiming()); return { out: Math.max(...t("old").map((x) => x.delay + x.duration)), in: Math.min(...t("new").filter((x) => true).map((x) => x.delay)) }; }
      await new Promise(requestAnimationFrame); } return null; }""")
    assert got and got["in"] >= got["out"], got
    phone = open_("business", 390, "tasks")
    phone.wait_for_selector(".r--pick")
    phone.wait_for_timeout(500)
    left = phone.evaluate("""() => { const out = []; const walk = (rules) => { for (const r of rules) { if (r.selectorText?.includes(":hover")) out.push(r.selectorText); if (r.cssRules?.length && !(r.media && /hover: *hover/.test(r.media.mediaText))) walk(r.cssRules); } }; for (const s of document.styleSheets) walk(s.cssRules); return out; }""")
    assert left == [], left[:5]


# -- 11 -----------------------------------------------------------------------------------------------------------


def test_a_task_is_made_from_a_file_with_what_its_text_holds(app: Joined, open_: Any) -> None:
    res = app.owner.post("/crew/docs/files?filename=bayu.csv", content=b"invoice_no,total_amount,due_date\nINV-7,RM 96.80,2027-01-08\n")
    assert res.status_code == 201, res.text
    key = res.json()["id"]
    page = open_("business", 1280, "docs/file/" + key)
    page.get_by_role("button", name="Make a task").wait_for()
    page.wait_for_selector("#page table")
    head = page.inner_text("#page table thead")
    assert "invoice_no" not in head and "Invoice no" in head
    page.get_by_role("button", name="Make a task").click()
    box = page.locator("dialog[open]")
    box.locator(".found-chip", has_text="RM 96.80").click()
    box.locator(".found-chip", has_text="8 Jan").click()
    box.get_by_role("button", name="Add task").click()
    page.wait_for_timeout(1200)
    got = next(t for t in tasks(app) if "bayu" in t["title"])
    assert "RM 96.80" in got["title"] and got["due_on"] == "2027-01-08"
