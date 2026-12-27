"""The pages of Jobs in a real browser: the list and the board, a plan, a job that runs, its result, and what a phone does.

The jobs are made up (``tests/crew_jobs_fake.py``), the rest is the real app with sign-in. The first tests hold the made-up
server to ``docs/JOBS.md``, so that a page that works here works with the engine. The clock of the jobs stands still and is
moved by the test, so nothing here waits for time to pass. CI fails when a test of this file is skipped.
"""

from __future__ import annotations

import copy
import json
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

import pytest

from tests.crew_jobs_fake import (
    CAN,
    CHECK,
    FILE,
    JOB,
    LONG,
    NOT_ON_A_CARD,
    NOTE,
    STATES,
    STEP,
    TRY,
    Jobs,
    crowd,
    mount,
    wrong,
)
from tests.crew_whole import Whole

DOC = Path(__file__).parent.parent / "docs" / "JOBS.md"
SHOTS = os.environ.get("CREW_TEST_SHOTS", "")
PHONE: dict[str, Any] = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
SHORT: dict[str, Any] = {**PHONE, "viewport": {"width": 390, "height": 640}}
TABLET: dict[str, Any] = {"viewport": {"width": 820, "height": 1180}, "has_touch": True}
LAPTOP: dict[str, Any] = {"viewport": {"width": 1440, "height": 900}}


class World:
    """One company with an owner and a viewer, and one job in each state. ``fresh`` puts the jobs back for the next test."""

    def __init__(self, folder: Path, patch: pytest.MonkeyPatch, **env: str) -> None:
        self.whole = Whole(folder, patch, signed=True, **env)
        self.jobs: Jobs = mount(self.whole.app, still=True, personal=env.get("CREW_EDITION") == "personal")
        self.made = self.jobs.made
        self._first = copy.deepcopy(self.jobs.rows)
        self._served = self.whole.serve()
        self.base = self._served.__enter__()
        self.owner = self.whole.owner()
        assert self.owner.post("/crew/signin/before").status_code == 200  # what was private before sign-in, so that no bar offers it
        self.viewer = self.whole.join(self.owner, "Vic Viewer", "viewer")
        who = self.viewer.get("/crew/signin/me").json()["person"]["id"]  # jobs have amounts in them: closed until an owner opens them
        assert self.owner.patch(f"/crew/signin/people/{who}", json={"money": True}).status_code == 200

    def fresh(self) -> None:
        with self.jobs.lock:
            self.jobs.rows = copy.deepcopy(self._first)
            self.jobs.calls.clear()
            self.jobs.shift = 0.0

    def row(self, job_id: str) -> dict[str, Any]:
        return self.jobs.rows[job_id]

    def sent(self, name: str) -> list[Any]:
        """What the pages sent under this name, in order."""
        return [sent for what, _id, sent in list(self.jobs.calls) if what == name]

    def close(self) -> None:
        self.jobs.over.set()
        self._served.__exit__(None, None, None)
        self.whole.close()


class Screen:
    """A browser window of one person."""

    def __init__(self, world: World, browser: Any, who: Any = None, size: dict[str, Any] | None = None, **more: Any) -> None:
        self.world, self.jobs, self.wrong, self.may_fail = world, world.jobs, [], False
        self.asked: list[str] = []  # everything the page asked the server for, in order
        self.window = browser.new_context(**{**(size or LAPTOP), "reduced_motion": "reduce", **more})
        self.window.set_default_timeout(8000)
        self.window.add_cookies([{"name": c.name, "value": c.value, "url": world.base} for c in (who or world.owner).cookies.jar])
        self.page = self.window.new_page()
        self.page.on("request", lambda r: self.asked.append(r.url.split("/crew", 1)[1]) if "/crew/" in r.url else None)
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.page.on("console", lambda m: self.wrong.append(m.text) if m.type == "error" else None)

    def go(self, route: str, wait: str = ".jb-card") -> Any:
        self.page.goto(f"{self.world.base}/app#/{route}")
        if route.startswith("jobs/"):  # a slow machine still shows the job before
            self.until("(id) => typeof Co === 'undefined' || !Co.jobs?.kit?.here || (Co.jobs.kit.here.id === id && Co.jobs.kit.here.head.isConnected)", route.split("/")[1])
        self.page.wait_for_selector(wait)
        return self.page

    def job(self, name: str, wait: str = ".page--job .jb-title", step: str = "") -> Any:
        return self.go(f"jobs/{getattr(self.world.made, name)}{'/' + step if step else ''}", wait)

    def until(self, js: str, arg: Any = None) -> None:
        self.page.wait_for_function(js, arg=arg, polling=60)  # by the clock: a test can take the frames away

    def texts(self, selector: str) -> list[str]:
        return self.page.eval_on_selector_all(selector, "xs => xs.filter((x) => x.offsetParent).map((x) => (x.innerText || x.textContent).trim())")  # Safari has no innerText for a card that it has not drawn yet

    def quiet(self) -> None:
        """Until the page has asked for nothing for a while: the start, or what a bell began, is over. On a busy machine that takes long."""
        had, still = -1, 0
        while still < 6:
            self.page.wait_for_timeout(100)
            now = len(self.asked)
            had, still = now, still + 1 if now == had else 0

    def slow_line(self, job: str) -> list[Any]:
        """From now on what the page asks about this job waits here, until the test lets it go or answers it. It is asked alone or, when
        something else is asked at the same moment, in one packet with that: on a slow machine nobody knows which."""
        held: list[Any] = []
        self.page.route(re.compile(rf"/crew/(jobs/{job}$|pack\?.*{job})"), lambda r: held.append(r) if r.request.method == "GET" else r.continue_())
        return held

    def together(self, job: str) -> None:
        """From now on the page asks about this job never alone, always in one packet with something else."""
        self.page.evaluate(
            "(job) => { const ask = window.fetch; window.fetch = (to, how) => {"
            " if (to === `/crew/jobs/${job}` && (how?.method || 'GET') === 'GET') ask('/crew/jobs/next', how).catch(() => {}); return ask(to, how); }; }",
            job,
        )

    def held(self, held: list[Any], n: int) -> Any:
        """The n-th question that waits."""
        for _ in range(300):
            if len(held) >= n:
                return held[n - 1]
            self.page.wait_for_timeout(30)
        raise AssertionError(f"the page asked {len(held)} times, not {n}")

    @staticmethod
    def answer(question: Any, job: str, body: dict[str, Any], status: int = 200) -> None:
        """Answers what was asked about this job, the way it was asked. What came in the same packet is asked again alone."""
        asked = urlsplit(question.request.url)
        if not asked.path.endswith("/crew/pack"):
            question.fulfill(status=status, json=body)
            return
        mine = {"status": status, "body": json.dumps(body), "headers": {"content-type": "application/json"}}
        lines = [json.dumps([n, mine if path.endswith(f"/jobs/{job}") else {"alone": True}]) for n, (_p, path) in enumerate(parse_qsl(asked.query))]
        question.fulfill(status=200, content_type="application/x-ndjson", body="\n".join(lines) + "\n")

    def drawn(self) -> None:
        """Until what was done is on the screen. The browser moves a page while somebody types, and the page is put back before the next
        frame. A busy machine draws none for a while, so a look before it says where nobody has seen the page."""
        self.page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))")

    def box(self, selector: str) -> dict[str, float]:
        """Where a thing stands. What is drawn again at this very moment stands nowhere, so it is asked again."""
        for _ in range(100):
            if found := self.page.locator(selector).bounding_box():
                return dict(found)
            self.page.wait_for_timeout(50)
        raise AssertionError(f"{selector} is nowhere on the page")

    def finger(self, selector: str) -> None:
        """A touch where the thing stands now. ``page.tap`` scrolls the page before it touches, which no finger does."""
        box = self.page.locator(selector).bounding_box()
        self.page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def shot(self, name: str) -> None:
        if SHOTS:
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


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


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    with pytest.MonkeyPatch.context() as patch:
        made = World(tmp_path_factory.mktemp("jobs"), patch)
        yield made
        made.close()


@pytest.fixture
def world(shared: World) -> World:
    shared.fresh()
    return shared


@pytest.fixture
def open_(world: World, browser: Any) -> Iterator[Callable[..., Screen]]:
    """Opens windows, closes them after the test, and says so when a page had an error."""
    made: list[Screen] = []

    def one(**more: Any) -> Screen:
        made.append(Screen(world, browser, **more))
        return made[-1]

    yield one
    for s in made:
        s.window.close()
    assert not [w for s in made if not s.may_fail for w in s.wrong]


# -- the made-up server is the contract ---------------------------------------------------


def shape(name: str) -> set[str]:
    """The names a thing has in the contract, read from the block of ``docs/JOBS.md`` that draws it."""
    text = DOC.read_text(encoding="utf-8")
    block = text[text.index("\nJob = {") + 1 :].split("```")[0]
    lines = [re.split(r"\s{4,}", line.strip())[0] for line in block.splitlines() if not line.startswith("     ")]  # the rest of a line explains
    body = re.sub(r'"[^"]*"', "", " ".join(lines)).split(f"{name} = {{", 1)[1]
    depth, item, out = 0, "", set()
    for c in body:
        if depth == 0 and c in ",}":
            out |= set(item.split(":")[0].strip().split("|"))
            item = ""
            if c == "}":
                break
            continue
        depth += {"{": 1, "[": 1, "}": -1, "]": -1}.get(c, 0)
        item += c
    return out - {""}


def test_the_names_of_the_contract_are_the_names_of_the_fake() -> None:
    assert shape("Job") == JOB
    assert shape("Step") == STEP
    assert shape("Check") == CHECK
    assert shape("File") == FILE | {"path", "url"}
    text = DOC.read_text(encoding="utf-8")
    for inner, have in ((r"can: \{([^}]*)\}", CAN), (r"notes: \[\{([^}]*)\}\]\n", NOTE), (r"tries: \[\{(.*?)\}\],\n", TRY)):
        got = re.search(inner, text)
        assert got and {x.split(":")[0].strip() for x in got[1].split(",")} == have, inner
    assert "without `did`, `brief`, `tries` and `notes`" in text and NOT_ON_A_CARD == {"did", "brief", "tries", "notes"}
    assert [s for s in STATES if f"| `{s}` |" not in text] == []


def test_every_answer_of_the_fake_fits_the_contract(world: World) -> None:
    jobs = world.owner.get("/crew/jobs").json()
    assert set(jobs) == {"jobs", "counts", "read_at"} and sum(jobs["counts"].values()) == len(jobs["jobs"]) == len(world.jobs.rows) - 1  # one is private
    for card in jobs["jobs"]:
        assert wrong(card, card=True) == [], card["title"]
        assert wrong(world.owner.get(f"/crew/jobs/{card['id']}").json()) == [], card["title"]
    assert set(world.owner.get("/crew/jobs/next").json()) == {"ref", "title", "kind", "open"}
    private = world.made.own
    assert world.owner.get(f"/crew/jobs/{private}").status_code == 404
    # and it says so when something is missing or too much
    one = world.owner.get(f"/crew/jobs/{world.made.month}").json()
    del one["steps"][0]["picked"]
    one["cost"]["money"] = 3
    assert len(wrong(one)) == 2


# -- everything in flight -------------------------------------------------------------------

GROUPS = """xs => xs.filter((g) => !g.hidden && g.querySelector('h2')).map((g) => [g.querySelector('h2').firstChild.textContent, [...g.querySelectorAll('.jb-card__t')].map((a) => a.textContent)])"""


def test_the_list_begins_with_what_needs_this_person(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    assert page.eval_on_selector_all(".jb-group", GROUPS) == [
        ["Needs you", ["Price list for 2027", "Reply to the open customer questions", "What the port charges in 2027", "Read the old invoices", "Compare tile prices with three suppliers"]],
        ["Working", ["Close November for the shop", LONG[:80]]],
        ["Ready", ["Slides for Monday's sales meeting", "A line for the new shop window"]],
        ["Done", ["A list of all suppliers", "The safety sheet in Malay"]],
    ]  # the longest wait first, what is over the other way round, and the private job of somebody else is not here
    # one line each, and the one thing to press in that state
    lines = dict(zip(s.texts(".jb-card__t"), page.eval_on_selector_all(".jb-card", "xs => xs.map((x) => [x.querySelector('.jb-card__now').textContent, x.querySelector('.jb-card__d').textContent])"), strict=True))
    assert lines["Price list for 2027"] == ["Seven tiles have no supplier price, so their new price is a guess.", "Answer"]
    assert lines["Reply to the open customer questions"] == ["Which price list counts for Harbour Lane?", "Answer"]
    assert lines["Compare tile prices with three suppliers"] == ["Our own prices and prices of the three, then one table, side by side, then a letter to our supplier", "Start"]
    assert lines["Close November for the shop"] == ["Stock Checker is comparing each product with its level", ""]
    assert lines["Slides for Monday's sales meeting"] == ["Checked, 12 figures, 2 files", "Look"]
    assert lines["Read the old invoices"] == ["scan-04.pdf could not be read. It is a picture without words.", "Try again"]
    assert lines["The safety sheet in Malay"] == ["keselamatan.md", ""] and lines["A list of all suppliers"] == ["What was made is kept", "Go on"]
    # the steps as marks: a ground under what runs at the same time, and words for who listens
    month = page.locator(".jb-card", has_text="Close November for the shop")
    assert month.locator(".jb-line__w").evaluate_all("xs => xs.map((w) => [w.className.includes('is-many'), [...w.children].map((m) => m.dataset.st)])") == [[True, ["done", "working", "checking"]], [False, ["waiting"]]]
    assert month.locator(".jb-line").get_attribute("aria-label") == "4 steps: 1 done, 1 working, 1 checking, 1 waiting"
    assert month.locator(".jb-faces").get_attribute("aria-label") == "Sales Reader, Stock Checker, Writer and Office Manager"
    assert {name for name, _id, _sent in world.jobs.calls} == {"list"}, "looking changed something"


def test_the_box_plans_and_never_starts(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    page.fill('[data-k="jb-goal"]', "Close December for me")
    page.set_input_files('.jb-box input[type="file"]', [{"name": "sales.csv", "mimeType": "text/csv", "buffer": b"month,total\nDec,1\n"}, {"name": "wrong.csv", "mimeType": "text/csv", "buffer": b"x\n"}])
    page.click('.jb-box__f button:has-text("wrong.csv")')
    page.click('.jb-seg button[value="race"]')
    assert page.inner_text(".jb-box__h") == "Two or three try. The best is picked."
    page.click('.jb-seg button[value="team"]')
    page.click(".jb-box .btn--main")
    page.wait_for_selector(".page--job .is-coming")
    [sent] = world.sent("make")
    assert {k: sent[k] for k in ("goal", "mode", "start", "room", "about")} == {"goal": "Close December for me", "mode": "team", "start": False, "room": "", "about": ""}
    assert [f["name"] for f in sent["files"]] == ["sales.csv"] and sent["files"][0]["url"].startswith("/crew/")
    assert "Netie writes the plan. Nothing has started." in page.inner_text(".jb-lead")
    world.jobs.run(4)
    page.wait_for_selector(".jb-st__t")
    assert s.texts(".jb-st__t") == ["Read what is there", "Work out the numbers", "Write it on one page"] and page.inner_text(".jb-start") == "Start"
    assert not world.sent("start") and "sales.csv" in page.inner_text(".jb-about")
    page.go_back()
    page.wait_for_selector(".jb-card")
    assert page.input_value('[data-k="jb-goal"]') == "", "what was sent is still in the box"
    page.press('[data-k="jb-goal"]', "Enter")  # nothing in it: nothing is sent
    assert len(world.sent("make")) == 1


def test_words_stay_in_the_box_until_they_are_sent(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    page.fill('[data-k="jb-goal"]', "Something long that I am in the middle of")
    page.click(".jb-card__t >> nth=0")
    page.wait_for_selector(".page--job")
    page.go_back()
    page.wait_for_selector(".jb-card")
    assert page.input_value('[data-k="jb-goal"]') == "Something long that I am in the middle of"
    s.may_fail = True
    page.route("**/crew/jobs", lambda r: r.fulfill(status=422, json={"detail": "Say what needs doing."}) if r.request.method == "POST" else r.continue_())
    page.click(".jb-box .btn--main")
    page.wait_for_selector("#said:has-text('Say what needs doing.')")
    assert page.input_value('[data-k="jb-goal"]') == "Something long that I am in the middle of" and page.locator(".jb-box .btn--main").is_enabled()


def test_the_starters_fill_the_box_and_start_nothing(world: World, open_: Any) -> None:
    world.jobs.rows.clear()
    s = open_()
    page = s.go("jobs", ".ms-ideas")
    ideas = s.texts(".ms-ideas button")
    assert len(ideas) == 4 and "Close the month: sales, stock, late payers" in ideas
    assert page.locator(".jb-find").is_hidden() and page.locator(".jb-seg.only-wide").is_hidden()
    page.click(".ms-ideas button >> nth=1")
    s.until("() => document.activeElement.dataset.k === 'jb-goal'")
    assert page.input_value('[data-k="jb-goal"]') == ideas[1] and not world.sent("make")
    viewer = open_(who=world.viewer)
    page = viewer.go("jobs", ".blank")
    assert "No jobs yet" in page.inner_text(".page__in") and page.locator(".jb-box, .ms-ideas").count() == 0


@pytest.mark.parametrize("size", [PHONE, LAPTOP], ids=["phone", "laptop"])
def test_a_starter_is_a_line_and_not_a_column_of_words(world: World, open_: Any, size: dict[str, Any]) -> None:
    """The class is shared with the chat, where a picture stands in front. Laid out for that, the words had the room of the picture."""
    world.jobs.rows.clear()
    s = open_(size=size)
    page = s.go("jobs", ".ms-ideas button")
    lines = page.eval_on_selector_all(".ms-ideas button", """xs => xs.map((b) => { const r = document.createRange(), box = b.getBoundingClientRect(), style = getComputedStyle(b); r.selectNodeContents(b.firstChild);
      const rows = new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size, room = box.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - 18 - 14;
      return { words: b.innerText.trim(), rows, wide: Math.round(r.getBoundingClientRect().width), room: Math.round(room), high: Math.round(box.height) }; })""")
    assert len(lines) == 4
    for x in lines:
        assert x["rows"] == 1 or x["wide"] > x["room"] * 0.6, x  # one line, or it really needs two
        assert x["high"] < 70, x


def test_an_address_from_another_app_fills_the_box_only(world: World, open_: Any) -> None:
    s = open_()
    ref = "https://netie.example:8090/spaces/shop?a=1"
    page = s.go(f"jobs?new=Look%20at%20this%20%3Cb%3Efigure%3C/b%3E&from=dms&ref={ref.replace('?', '%3F').replace('=', '%3D')}", ".jb-box__w a")
    assert page.input_value('[data-k="jb-goal"]') == "Look at this <b>figure</b>"
    assert page.inner_text(".jb-box__w").startswith("From DMS")
    back = page.locator(".jb-box__w a")
    assert back.get_attribute("href") == ref and back.get_attribute("rel") == "noreferrer" and back.get_attribute("target") is None, "back in the same tab, and the other app is not told from where"
    assert page.evaluate("location.hash") == "#/jobs" and not world.sent("make")

    def ways(words: str, rest: str) -> int:
        """How many ways back stand there, once the page has heard which apps there are."""
        page.evaluate("(h) => { location.hash = h; }", f"#/jobs?new={words}&{rest}")
        s.until("(w) => document.querySelector('[data-k=jb-goal]').value === w && location.hash === '#/jobs'", words)
        page.evaluate("async () => { await Co.api('/suite'); await new Promise((done) => setTimeout(done, 80)); }")
        return int(page.locator(".jb-box__w a").count())

    good = "from=dms&ref=https://netie.example:8090/x"
    assert ways("Good", good) == 1, "the wait is too short to see a way back at all"
    for n, bad in enumerate(("from=dms&ref=https://evil.example/x", "from=nobody&ref=https://netie.example:8090/", "from=dms&ref=javascript:alert(1)", "from=dms&ref=https://a:b@netie.example:8090/", "from=crew&ref=https://netie.example:8806/app")):
        assert ways(f"Bad{n}", bad) == 0, bad
    page.evaluate("(h) => { location.hash = h; }", f"#/jobs?new=First&{good}")
    s.until("() => document.querySelector('[data-k=jb-goal]').value === 'First'")
    assert ways("Second", "from=dms&ref=https://evil.example/x") == 0, "a late answer put the way back of one on the next"
    assert not world.sent("make")


def test_the_view_is_remembered_and_the_board_has_a_column_for_each_state(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    page.keyboard.press("b")
    page.wait_for_selector(".jb-lane")
    lanes = page.eval_on_selector_all(".jb-lane", "xs => xs.map((g) => [g.getAttribute('aria-label'), g.querySelectorAll('.jb-card').length])")
    assert lanes == [["Plan ready", 1], ["Working", 1], ["Checking", 1], ["Needs you", 4], ["Ready", 2]]
    assert s.texts(".jb-over button") == ["Stopped 1", "Done 1"]
    page.reload()
    page.wait_for_selector(".jb-lane .jb-card")
    page.click(".jb-over button:has-text('Done')")  # what is over is a list
    page.wait_for_selector(".jb-group .jb-card")
    assert s.texts(".jb-card__t") == ["The safety sheet in Malay"] and page.evaluate("location.hash") == "#/jobs?state=done"


def test_search_and_the_filter_come_with_the_eighth_job(world: World, open_: Any) -> None:
    keep = [world.made.month, world.made.plan, world.made.ready, world.made.done, world.made.race, world.made.long, world.made.ask]
    world.jobs.rows = {k: v for k, v in world.jobs.rows.items() if k in keep}
    s = open_()
    page = s.go("jobs")
    assert page.locator(".jb-find").is_hidden()
    world.fresh()
    page.reload()
    page.wait_for_selector(".jb-find:not([hidden])")
    page.fill('[data-k="jb-q"]', "november")
    s.until("() => document.querySelectorAll('.jb-card').length === 1")
    assert page.evaluate("location.hash") == "#/jobs?q=november" and s.texts(".jb-card__t") == ["Close November for the shop"]
    page.reload()  # an address that can be sent to somebody
    s.until("() => document.querySelectorAll('.jb-card').length === 1")
    assert page.input_value('[data-k="jb-q"]') == "november"
    page.fill('[data-k="jb-q"]', "zebra")
    page.wait_for_selector(".blank:has-text('No match')")
    page.click(".blank button:has-text('Clear')")
    s.until("() => document.querySelectorAll('.jb-card').length > 8")
    page.select_option('[data-k="jb-state"]', "ready")
    s.until("() => document.querySelectorAll('.jb-card').length === 2")
    assert world.sent("list")[-1]["state"] == "ready"


def test_a_card_starts_the_plan_it_showed(world: World, open_: Any) -> None:
    s = open_()
    page, plan = s.go("jobs"), world.row(world.made.plan)
    page.click(f'[data-k="do{world.made.plan}"]')
    s.until("() => [...document.querySelectorAll('.jb-group')][1].textContent.includes('Compare tile prices')")
    assert world.sent("start") == [{"seal": plan["seal"]}] and page.evaluate("location.hash") == "#/jobs"
    # somebody changed the plan after it was shown: it opens, and says so in one line
    world.fresh()
    page.reload()
    page.wait_for_selector(".jb-card")
    with world.jobs.lock:
        world.row(world.made.plan).update(seal="another")
    s.may_fail = True
    page.click(f'[data-k="do{world.made.plan}"]')
    page.wait_for_selector(".jb-told:not([hidden])")
    assert page.inner_text(".jb-told") == "The plan changed. This is the new one." and world.row(world.made.plan)["state"] == "plan"


# -- a plan ----------------------------------------------------------------------------------

WAVES = "xs => xs.map((w) => [...w.querySelectorAll('.jb-st__t')].map((t) => t.textContent))"


def test_a_plan_shows_what_runs_side_by_side_and_what_waits(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("plan", ".jb-st")
    assert page.eval_on_selector_all(".jb-wave", WAVES) == [["Our own prices", "Prices of the three"], ["One table, side by side"], ["A letter to our supplier"]]
    first, second, third = (page.locator(".jb-st").nth(n).bounding_box() for n in range(3))
    assert first["y"] == second["y"] and first["x"] + first["width"] < second["x"] and third["y"] > first["y"] + first["height"], "side by side means at the same time"
    s.until("() => document.querySelectorAll('.jb-wires path').length === 3")
    assert "Nothing has started yet." in page.inner_text(".jb-lead") and page.locator(".btn--main:visible").all_inner_texts() == ["Start"]
    assert page.get_attribute(".jb-st >> nth=2", "aria-label") == "Step 3: One table, side by side. After our own prices and prices of the three"
    card = page.locator(".jb-st").nth(1)
    assert "Stock Checker" in card.inner_text() and "their-prices.csv" in card.inner_text() and "Look up the same ten tiles" in card.inner_text()
    phone = open_(size=PHONE)
    page = phone.job("plan", ".jb-st")
    assert page.inner_text(".jb-wave__h >> nth=0") == "2 at the same time" and page.locator(".jb-then span:visible").all_inner_texts() == ["then", "then"]
    assert page.locator(".jb-wires path").count() == 0 and page.locator("#rail").is_hidden()


def test_a_step_is_edited_where_it_stands(world: World, open_: Any) -> None:
    s = open_()
    page, seal = s.job("plan", ".jb-st"), world.row(world.made.plan)["seal"]
    page.click("text=A letter to our supplier")
    assert page.evaluate("[document.activeElement.dataset.k, document.activeElement.value]") == ["ed-title", "A letter to our supplier"]
    page.fill('[data-k="ed-title"]', "Two letters")
    page.fill('[data-k="ed-brief"]', "Write one to each of the two worst.")
    page.fill('[data-k="ed-out"]', "letters.md")
    page.click('[data-k="ed-who"]')
    page.click('.menu__i:has-text("Designer")')
    page.click('[data-k="need-ours"]')
    page.keyboard.press("Tab")
    page.click('[data-k="ed-done"]')
    page.wait_for_selector(".jb-st__t:has-text('Two letters')")
    [sent] = world.sent("plan")
    assert sent["seal"] == seal and [x["key"] for x in sent["steps"]] == ["ours", "web", "table", "letter"]
    last = sent["steps"][-1]
    assert (last["title"], last["brief"], last["out"], last["who"]["name"], last["needs"]) == ("Two letters", "Write one to each of the two worst.", "letters.md", "Designer", ["table", "ours"])
    assert "After one table, side by side and our own prices" in page.get_attribute('.jb-st[data-key="letter"]', "aria-label") and page.locator(".jb-wires path").count() == 4
    page.set_viewport_size({"width": 700, "height": 900})  # where there are no threads its numbers say what it waits for, when that is not simply all above it
    page.wait_for_selector(".jb-after:visible")
    assert s.texts(".jb-after") == ["After 1 and 3"]
    page.set_viewport_size({"width": 1440, "height": 900})
    # who, without opening the step
    page.click('[data-k="who-ours"]')
    page.click('.menu__i:has-text("Somebody new")')
    page.fill('#coBox input[name="name"]', "Price Hunter")
    page.keyboard.press("Enter")
    page.wait_for_selector('.jb-st[data-key="ours"]:has-text("Price Hunter")')
    assert world.row(world.made.plan)["steps"][0]["who"]["name"] == "Price Hunter"
    # nothing changed: nothing is sent. Escape leaves it as it was
    page.click("text=Prices of the three")
    page.click('[data-k="ed-done"]')
    page.click("text=Prices of the three")
    page.fill('[data-k="ed-title"]', "Never")
    page.keyboard.press("Escape")
    assert len(world.sent("plan")) == 2 and page.evaluate("document.activeElement.dataset.k") == "st-web" and page.locator("text=Never").count() == 0


def test_a_step_is_added_taken_out_and_brought_back(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("plan", ".jb-st")
    page.click(".jb-add")
    page.click('[data-k="ed-done"]')
    assert page.evaluate("document.activeElement.dataset.k") == "ed-title" and not world.sent("plan")
    page.keyboard.type("Ask Mei to read it")
    page.click('[data-k="ed-done"]')
    assert page.inner_text(".jb-st--open .err") == "Say what to do."
    page.fill('[data-k="ed-brief"]', "Send the table to Mei and note what she says.")
    page.click('[data-k="ed-done"]')
    page.wait_for_selector(".jb-st__t:has-text('Ask Mei to read it')")
    new = world.sent("plan")[0]["steps"][-1]
    assert new == {"title": "Ask Mei to read it", "brief": "Send the table to Mei and note what she says.", "needs": ["letter"]}, "it comes last, and what was left open is made up by the server"
    assert page.locator(".jb-st").count() == 5
    page.click('[data-k="more-table"]')
    page.click('.menu__i:has-text("Take out")')
    page.wait_for_selector("#said:has-text('Taken out')")
    assert page.eval_on_selector_all(".jb-wave", WAVES) == [["Our own prices", "Prices of the three"], ["A letter to our supplier"], ["Ask Mei to read it"]]  # what rested on it rests on what it rested on
    assert world.sent("plan")[1]["steps"][2]["needs"] == ["ours", "web"]
    page.click("#said button:has-text('Undo')")
    page.wait_for_selector(".jb-st__t:has-text('One table, side by side')")
    assert page.locator(".jb-st").count() == 5
    page.click(".jb-add")
    page.fill('[data-k="ed-title"]', "The sixth")
    page.fill('[data-k="ed-brief"]', "x")
    page.click('[data-k="ed-done"]')
    page.wait_for_selector(".jb-st__t:has-text('The sixth')")
    assert page.locator(".jb-add").count() == 0, "a plan has six steps at most"


HAND = """() => { window.hand = {}; for (const k of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'dragstart', 'selectstart', 'lostpointercapture'])
  addEventListener(k, (e) => { const x = window.hand[k] ||= [0]; x[0]++; x[1] = `${e.pointerType || ''} ${Math.round(e.clientX)},${Math.round(e.clientY)} on ${e.target.className || e.target.nodeName}`; }, true); }"""
HELD = """() => { const of = (q) => [...document.querySelectorAll(q)].map((x) => x.className + ' ' + Math.round(x.getBoundingClientRect().top)); return JSON.stringify({ hand: window.hand, held: of('.is-held'), aim: of('.is-aim'),
  waves: of('.jb-wave'), gaps: of('.jb-gap'), moving: !!document.querySelector('.is-moving') }); }"""


def test_a_step_is_moved_by_keys_and_by_hand(world: World, open_: Any) -> None:
    """HELD says what the hand did when a browser that is not here holds nothing."""
    s = open_()
    page = s.job("plan", ".jb-st")
    page.evaluate(HAND)
    page.focus('[data-k="num-web"]')
    page.keyboard.press("ArrowDown")  # beside the table: at the same time
    s.until("() => document.querySelectorAll('.jb-wave')[1]?.querySelectorAll('.jb-st').length === 2")
    assert page.eval_on_selector_all(".jb-wave", WAVES) == [["Our own prices"], ["One table, side by side", "Prices of the three"], ["A letter to our supplier"]]
    page.wait_for_selector("#said:has-text('Moved')")
    needs = {x["key"]: x["needs"] for x in world.sent("plan")[0]["steps"]}
    assert needs == {"ours": [], "table": ["ours"], "web": ["ours"], "letter": ["table"]} and page.evaluate("document.activeElement.dataset.k") == "num-web"
    page.click("#said button:has-text('Undo')")
    s.until("() => document.querySelectorAll('.jb-wave')[0].querySelectorAll('.jb-st').length === 2")
    # by hand, with the mouse: the letter goes before all
    s.quiet()
    grip, top = s.box('[data-key="letter"] .jb-num'), s.box('.jb-wave[data-wave="0"]')
    page.mouse.move(grip["x"] + 12, grip["y"] + 12)
    page.mouse.down()
    page.mouse.move(grip["x"] + 40, grip["y"] - 60, steps=4)
    page.mouse.move(top["x"] + 40, top["y"] - 6, steps=8)
    page.wait_for_timeout(100)
    assert page.locator(".jb-gap.is-aim").count() == 1 and page.locator(".jb-st.is-held").count() == 1, page.evaluate(HELD)
    page.mouse.up()
    s.until("() => document.querySelectorAll('.jb-wave').length === 3 && document.querySelector('.jb-st__t').textContent === 'A letter to our supplier'")
    # as quickly as a hand can, and in a browser that has drawn nothing meanwhile: what counts is where the hand let go
    s.quiet()  # it is saved, and drawn as the server gave it back
    page.evaluate("() => { " + NO_FRAME + " }")
    grip, low = s.box('[data-key="letter"] .jb-num'), s.box('.jb-wave[data-wave="2"]')
    page.mouse.move(grip["x"] + 12, grip["y"] + 12)
    page.mouse.down()
    page.mouse.move(grip["x"] + 30, grip["y"] + 30)
    page.mouse.move(low["x"] + 40, low["y"] + low["height"] + 9)
    page.wait_for_timeout(100)
    assert page.locator('.jb-gap.is-aim[data-gap="3"]').count() == 1, page.evaluate(HELD)
    page.mouse.up()
    s.until("() => [...document.querySelectorAll('.jb-st__t')].at(-1).textContent === 'A letter to our supplier'")
    # and Escape puts it back
    s.quiet()
    grip = s.box('[data-key="table"] .jb-num')
    sent = len(world.sent("plan"))
    page.mouse.move(grip["x"] + 12, grip["y"] + 12)
    page.mouse.down()
    page.mouse.move(grip["x"] + 12, grip["y"] - 200, steps=6)
    page.keyboard.press("Escape")
    page.mouse.up()
    page.wait_for_timeout(150)
    assert len(world.sent("plan")) == sent and page.locator(".is-moving, .is-held, .is-aim").count() == 0


def test_quick_hands_are_kept_in_order(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("plan", ".jb-st")
    page.focus('[data-k="num-web"]')
    for key in ("ArrowDown", "ArrowDown", "ArrowUp"):  # each before the one in front of it was saved
        page.keyboard.press(key)
    page.locator('[data-k="num-web"]').blur()
    page.keyboard.press("s")  # and Start at once
    page.wait_for_selector(".jb-row")
    needs = [{x["key"]: x["needs"] for x in sent["steps"]}["web"] for sent in world.sent("plan")]
    assert needs == [["ours"], ["ours", "table"], ["ours"]] and world.row(world.made.plan)["state"] == "working"
    assert page.locator(".jb-told").is_hidden(), "her own change was called somebody else's"


def test_a_plan_that_changed_meanwhile_is_shown_and_typed_words_stay(world: World, open_: Any) -> None:
    s = open_()
    page, row = s.job("plan", ".jb-st"), world.row(world.made.plan)
    s.may_fail = True
    page.click("text=A letter to our supplier")
    page.fill('[data-k="ed-title"]', "My own words")
    with world.jobs.lock:
        row["steps"][0]["title"] = "Our prices of today"
        row["seal"] = "changed"
    page.click('[data-k="ed-done"]')
    page.wait_for_selector(".jb-told:not([hidden])")
    assert page.inner_text(".jb-told") == "The plan changed. This is the new one."
    assert "Our prices of today" in s.texts(".jb-st__t") and page.input_value('[data-k="ed-title"]') == "My own words"
    page.click('[data-k="ed-done"]')  # now it fits
    page.wait_for_selector(".jb-st__t:has-text('My own words')")
    assert page.locator(".jb-told").is_hidden(), "it has said what it had to say"
    s.quiet()  # after a save it looks once more by itself
    with world.jobs.lock:
        row["seal"] = "changed again"
    page.click(".jb-start")
    page.wait_for_selector(".jb-told:not([hidden])")
    s.until("() => !document.querySelector('.jb-start').disabled")
    assert row["state"] == "plan"
    page.click(".jb-start")
    page.wait_for_selector(".jb-row")
    assert row["state"] == "working" and page.locator(".jb-told").is_hidden()


def test_her_own_start_is_never_called_somebody_elses(world: World, open_: Any) -> None:
    """The plan changed, she starts the new one, and only then the last answer of a slow line comes in."""
    s = open_()
    s.may_fail = True
    page, row = s.job("plan", ".jb-st"), world.row(world.made.plan)
    with world.jobs.lock:
        row.update(seal="new", title="Compare five suppliers")
    held = s.slow_line(row["id"])
    page.click(".jb-start")
    first = s.held(held, 1)
    world.jobs.ring(row)
    page.wait_for_timeout(400)
    first.continue_()
    page.wait_for_selector(".jb-title:has-text('Compare five suppliers')")
    second = s.held(held, 2)
    assert page.inner_text(".jb-told") == "The plan changed. This is the new one.", "it is said when the new one is shown, not when the line is quiet"
    page.click(".jb-start")
    page.wait_for_selector(".jb-row")
    second.continue_()
    page.wait_for_timeout(500)
    assert row["state"] == "working" and page.locator(".jb-told").is_hidden(), page.inner_text(".jb-told")


@pytest.mark.parametrize("way", ["alone", "together"])
def test_an_old_answer_never_takes_a_press_back(world: World, open_: Any, way: str) -> None:
    """The page asks about a job alone or in one packet with other questions, as it happens. Both are held here on purpose."""
    s, plan = open_(), world.made.plan
    page, row = s.job("plan", ".jb-st"), world.row(plan)
    s.quiet()
    old, held = world.owner.get(f"/crew/jobs/{plan}").json(), s.slow_line(plan)
    if way == "together":
        s.together(plan)
    world.jobs.ring(row)
    question = s.held(held, 1)  # asked before the press, answered after it
    assert way == "alone" or "/crew/pack?" in question.request.url
    page.click(".jb-start")
    page.wait_for_selector(".jb-row")
    page.evaluate("() => { window.back = 0; new MutationObserver(() => { back += document.querySelectorAll('.jb-steps .jb-st').length; }).observe(document.querySelector('.jb-steps'), { childList: true, subtree: true }); }")
    s.answer(question, plan, old)
    page.wait_for_timeout(400)
    assert page.evaluate("window.back") == 0, "the plan came back after it was started"
    s.held(held, 2)  # and it asks again, so nothing new is missed
    # the same from the list
    world.fresh()
    other = open_()
    page, row = other.go("jobs"), world.row(plan)
    other.quiet()
    old, held = world.owner.get(f"/crew/jobs/{plan}").json(), other.slow_line(plan)
    if way == "together":
        other.together(plan)
    world.jobs.ring(row)
    question = other.held(held, 1)
    page.click(f'[data-k="do{plan}"]')
    running = "() => [...document.querySelectorAll('.jb-group[data-lane=run] .jb-card__t')].some((a) => a.textContent.startsWith('Compare tile'))"
    other.until(running)
    s.answer(question, plan, old)
    page.wait_for_timeout(500)
    assert page.evaluate(running), "the card went back to the plans"


#: A browser that draws nothing for a while: no frame comes, and nothing that was observed is told. So it was in Safari's engine.
NO_FRAME = "window.requestAnimationFrame = () => 0; window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };"


def test_an_older_answer_for_the_same_page_leaves_the_page_on_screen_alive(world: World, open_: Any) -> None:
    """The shell can ask for a page twice while it opens, and the answers can come the other way round. The page that nobody sees
    took the place of the one on screen, which heard no bell any more and was never fitted to its room."""
    s, job = open_(), world.made.month
    page = s.go("today", ".page--today")
    s.quiet()
    held = s.slow_line(job)
    page.evaluate("(to) => { location.hash = to; }", f"#/jobs/{job}")
    first = s.held(held, 1)
    page.evaluate("() => { Co.refresh(); }")
    second = s.held(held, 2)
    second.continue_()
    page.wait_for_selector(".jb-row")
    first.continue_()
    page.wait_for_timeout(300)
    assert page.evaluate("Co.jobs.kit.here.head.isConnected"), "the one that is asked and told is not the one on screen"
    page.unroute_all()
    world.jobs.run(8)
    s.until("() => !document.querySelector('.jb-row[data-key=stock]').innerText.includes('Comparing')")


def test_a_job_that_is_gone_leads_nobody_away_from_the_one_they_opened_since(world: World, open_: Any) -> None:
    s, gone = open_(), world.made.unsure
    s.may_fail = True  # the browser writes a line for what is not there
    page = s.job("unsure", ".jb-odd")
    s.quiet()
    held = s.slow_line(gone)
    world.jobs.ring(world.row(gone))
    question = s.held(held, 1)
    s.job("race", '[data-k="jb-yes"]')
    s.answer(question, gone, {"detail": "There is no job with that address."}, 404)
    page.wait_for_timeout(500)
    assert page.evaluate("location.hash") == f"#/jobs/{world.made.race}" and page.locator('[data-k="jb-yes"]').is_visible()


def test_the_answer_for_the_job_before_comes_last_and_takes_nothing(world: World, open_: Any) -> None:
    """N, and at once another job by its address. The answer for the first one came last, and the page on the screen heard no bell."""
    s, first = open_(), world.made.unsure
    s.go("jobs")
    s.quiet()
    held = s.slow_line(first)
    s.page.evaluate("(id) => { location.hash = '#/jobs/' + id; }", first)
    question = s.held(held, 1)
    page = s.job("month", ".jb-row")
    question.continue_()
    page.wait_for_timeout(500)
    assert page.evaluate("[Co.jobs.kit.here.id, Co.jobs.kit.here.head.isConnected]") == [world.made.month, True] and page.inner_text(".jb-title") == "Close November for the shop"
    world.jobs.run(8)
    s.until("() => !document.querySelector('.jb-row[data-key=\"stock\"]').innerText.includes('Comparing each product')")


@pytest.mark.parametrize("stays", [True, False], ids=["who is still there", "who went elsewhere"])
def test_next_moves_only_who_is_still_there_when_the_answer_comes(world: World, open_: Any, stays: bool) -> None:
    s = open_()
    page = s.job("month", ".jb-row")
    s.quiet()
    held = s.slow_line("next")
    page.keyboard.press("n")
    question = s.held(held, 1)
    if not stays:
        s.job("race", '[data-k="jb-yes"]')
        s.quiet()
    question.continue_()
    if stays:
        s.until("(id) => location.hash === '#/jobs/' + id", world.made.unsure)
        return
    page.wait_for_selector("#said:has-text('Next: Price list for 2027')")  # it is told, with a way there
    assert page.evaluate("location.hash") == f"#/jobs/{world.made.race}" and page.inner_text(".jb-title") == "A line for the new shop window"


def test_a_job_that_is_made_takes_nobody_along_who_went_elsewhere(world: World, open_: Any) -> None:
    """Its plan is on its way and one press away, on the page where the person is now."""
    s, held = open_(), []
    page = s.go("jobs")
    page.evaluate("Co.jobs.make('Order the grout')")
    page.route(re.compile(r"/crew/jobs$"), lambda r: held.append(r) if r.request.method == "POST" else r.continue_())
    page.click('.jb-box button:has-text("Plan")')
    question = s.held(held, 1)
    s.go("tasks", ".page--tasks")
    question.continue_()
    page.wait_for_selector("#said:has-text('Netie writes the plan')")
    assert page.evaluate("location.hash") == "#/tasks"
    page.click("#said button")
    s.until("() => /^#.jobs.[0-9a-f]+$/.test(location.hash)")
    assert page.input_value('[data-k="jb-goal"]') == "" if page.locator('[data-k="jb-goal"]').count() else True


def test_a_start_that_came_too_late_takes_nobody_along_who_went_elsewhere(world: World, open_: Any) -> None:
    s, held = open_(), []
    s.may_fail = True  # the browser writes a line for a 409
    page = s.go("jobs")
    page.route("**/crew/jobs/*/start", lambda r: held.append(r))
    page.click(f'li[data-id="{world.made.plan}"] .btn:has-text("Start")')
    question = s.held(held, 1)
    s.go("tasks", ".page--tasks")
    question.fulfill(status=409, json={"detail": "The plan was changed meanwhile."})
    page.wait_for_selector("#said:has-text('The plan changed')")
    assert page.evaluate("location.hash") == "#/tasks"
    page.click("#said button")
    page.wait_for_selector(".jb-told:has-text('The plan changed')")
    assert page.evaluate("location.hash") == f"#/jobs/{world.made.plan}"


@pytest.mark.parametrize("size", [LAPTOP, TABLET, PHONE], ids=["laptop", "tablet", "phone"])
@pytest.mark.parametrize("name", ["unsure", "ready"])
def test_a_file_that_comes_late_moves_nothing_that_can_be_seen(world: World, open_: Any, size: dict[str, Any], name: str) -> None:
    """Under the result stand the steps, on a phone and on a tablet. They went down by the height of the table when it came."""
    s, held, free = open_(size=size), [], []
    s.may_fail = True  # a packet that asks for the job as well is refused: then each is asked by itself, and only the file waits

    def hold(r: Any) -> None:
        if free:
            r.continue_()
        elif "/crew/pack" in r.request.url:
            r.fulfill(status=503, body="")
        else:
            held.append(r)

    s.page.route(re.compile(r"/crew/.*(/|%2F)(preview|slides|view)(\?|%3F|&|%26|$)"), hold)
    page = s.job(name, ".jb-paper__h")
    s.held(held, 1)
    page.wait_for_timeout(400)
    tops = """() => [...document.querySelectorAll('.jb-title, .jb-odd, .jb-paper__h, .jb-steps, .jb-about, .jb-foot')].map((x) => [x.className, x.offsetParent && Math.round(x.getBoundingClientRect().top)])
      .filter(([_, top]) => top !== null && top < innerHeight)"""
    before = page.evaluate(tops)
    free.append(True)
    for r in held:
        r.continue_()
    page.wait_for_selector(".jb-paper .grid, .jb-paper .jb-slides img")
    page.wait_for_timeout(200)
    after = page.evaluate(tops)
    assert len(before) >= 3 and all(x in after for x in before), (before, after)


def test_a_yes_never_waits_for_a_movement(world: World, open_: Any) -> None:
    """A browser that draws nothing just now, such as a phone that went dark, does not end an animation either."""
    s = open_(reduced_motion="no-preference")
    s.page.add_init_script("Element.prototype.animate = () => ({ finished: new Promise(() => {}), cancel() {}, addEventListener() {} });")
    page = s.job("ready", '[data-k="jb-yes"]')
    page.click('[data-k="jb-yes"]')
    page.wait_for_selector('.jb-foot[data-mode="then"]', timeout=5000)


def test_a_plan_is_changed_in_words(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("plan", ".jb-st")
    page.fill('[data-k="jb-change"]', "also the Penang branch")
    page.press('[data-k="jb-change"]', "Enter")
    s.until("() => document.querySelector('.jb-start').disabled")
    assert world.sent("change") == [{"text": "also the Penang branch"}] and page.locator(".jb-plan.is-late").count() == 1
    world.jobs.run(4)
    page.wait_for_selector(".jb-st__t:has-text('also the Penang branch')")
    assert page.locator(".jb-st.is-fresh").count() == 1 and page.input_value('[data-k="jb-change"]') == "" and not world.sent("start")


# -- while it runs ---------------------------------------------------------------------------


def test_a_running_job_moves_without_a_flicker_and_leaves_the_scroll_alone(world: World, open_: Any) -> None:
    s = open_(size={"viewport": {"width": 1440, "height": 560}})
    page = s.job("month", ".jb-row")
    assert s.texts(".jb-row__t") == ["Sales by month", "What to order", "Who pays late", "One page for the owner"]
    row = page.locator('.jb-row[data-key="stock"]')
    assert "Comparing each product with its level" in row.inner_text() and "Sent back once: Grout was under its level and was not listed" in row.inner_text()
    assert "Waits for what to order and who pays late" in page.inner_text('.jb-row[data-key="page"]')
    page.evaluate("() => { for (const r of document.querySelectorAll('.jb-row')) r.mine = r.dataset.key; }")
    page.focus('[data-k="row-late"]')
    for _ in range(12):
        world.jobs.run(3)
    page.wait_for_selector('.jb-row[data-key="page"][data-st="done"]')
    assert page.eval_on_selector_all(".jb-row", "xs => xs.map((r) => r.mine)") == ["sales", "stock", "late", "page"], "a row was drawn again"
    assert page.evaluate("document.activeElement.dataset.k") == "row-late"
    s.until("() => document.querySelector('.jb-foot').dataset.mode === 'accept'")
    assert page.inner_text(".jb-lead").startswith("Ready") and page.locator(".jb-res").is_visible()


LOW = {"viewport": {"width": 1200, "height": 420}}


@pytest.mark.parametrize(("size", "pane", "far"), [(SHORT, "#page", 200), (LOW, ".jb-one", 90)], ids=["phone", "laptop"])
def test_scrolling_stays_where_the_person_left_it(world: World, open_: Any, size: dict[str, Any], pane: str, far: int) -> None:
    """A phone scrolls the page. On a laptop the title and the foot stand, and what is between them scrolls."""
    s = open_(size=size)
    page = s.job("month", ".jb-row")
    s.quiet()  # what happens before the line stands is seen at the next look, up to 25 s later
    page.evaluate("([pane, far]) => { document.querySelector(pane).scrollTop = far; }", [pane, far])
    assert page.evaluate("(pane) => document.querySelector(pane).scrollTop", pane) == far
    for _ in range(5):
        world.jobs.run(3)
    page.wait_for_selector('.jb-row[data-key="stock"][data-st="done"], .jb-row[data-key="stock"][data-st="checking"]')
    assert page.evaluate("(pane) => document.querySelector(pane).scrollTop", pane) == far


def test_the_keys_that_scroll_a_page_scroll_a_job_on_a_laptop(world: World, open_: Any) -> None:
    """A browser gives them to the page that has the focus after a change of address, and that page stands still."""
    s = open_(size=LOW)
    s.go("jobs")
    page = s.job("month", ".jb-row")
    top = "document.querySelector('.jb-one').scrollTop"
    s.until("() => document.activeElement.id === 'page'")
    end = page.evaluate("(() => { const m = document.querySelector('.jb-one'); return m.scrollHeight - m.clientHeight; })()")
    assert end > 100
    for key, there in (("PageDown", f"{top} > 60"), ("PageUp", f"{top} === 0"), ("End", f"{top} > {end - 2}"), ("Home", f"{top} === 0"), (" ", f"{top} > 60"), ("Shift+ ", f"{top} === 0")):
        page.keyboard.press(key.replace(" ", "Space"))
        s.until(f"() => {there}")
    page.focus('.jb-head button:has-text("Stop")')  # a button that has the focus keeps its keys
    page.keyboard.press("Space")
    page.wait_for_selector('.jb-row[data-key="stock"][data-st="stopped"]')
    assert page.evaluate(top) == 0


def test_a_press_beside_the_words_opens_the_card_and_the_row(world: World, open_: Any) -> None:
    """The link of a card is stretched over all of it. On 2026-12-25 the press itself made it small again (`scale` on every link that is
    held down), so a press anywhere but on the title did nothing, on a phone and with a mouse."""
    s = open_()
    page = s.go("jobs")
    box = page.locator(f'.jb-card:has(.jb-card__t[href$="{world.made.month}"])').bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] - 6)
    page.mouse.down()
    page.wait_for_timeout(120)
    page.mouse.up()
    page.wait_for_function(f"location.hash === '#/jobs/{world.made.month}'", timeout=4000)
    page.wait_for_selector(".jb-row")
    box = page.locator('.jb-row[data-key="stock"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] - 14, box["y"] + box["height"] - 5)
    page.mouse.down()
    page.wait_for_timeout(120)
    page.mouse.up()
    page.wait_for_selector(".jb-panel:not([hidden])", timeout=4000)


def test_words_half_written_stay_with_their_own_step_and_plan(world: World, open_: Any) -> None:
    """Somebody looks something up on another page before the words are sent. They were gone, and what was begun for one step was thrown away by a look at another."""
    s = open_()
    page = s.job("month", ".jb-row")
    say = '[data-k="p-say"]'

    def step(key: str) -> None:
        page.click(f'.jb-row[data-key="{key}"] .jb-row__t')
        s.until("(key) => document.querySelector('.page--job')?.dataset.step === key", key)  # set together with the panel: the address changes before

    other = next(x["key"] for x in world.row(world.made.month)["steps"] if x["key"] != "stock" and x["state"] in ("done", "working"))
    step("stock")
    page.fill(say, "Leave out the grout")
    step(other)
    assert page.input_value(say) == ""
    page.fill(say, "Shorter please")
    page.evaluate("location.hash = '#/customers'")
    page.wait_for_selector(".page--customers")
    s.job("month", ".jb-row", "stock")
    s.until("() => document.querySelector('[data-k=\"p-say\"]')?.value === 'Leave out the grout'")
    step(other)
    assert page.input_value(say) == "Shorter please"
    step("stock")
    page.press(say, "Enter")
    page.wait_for_selector(".jb-did:has-text('You said: Leave out the grout')")
    step(other)
    step("stock")
    assert page.input_value(say) == "" and world.sent("tell") == [{"step": "stock", "text": "Leave out the grout"}]

    change = '[data-k="jb-change"]'
    page = s.job("plan", change)
    page.fill(change, "also the Penang branch")
    page.evaluate("location.hash = '#/customers'")
    page.wait_for_selector(".page--customers")
    s.job("plan", change)
    assert page.input_value(change) == "also the Penang branch"
    page.press(change, "Enter")
    s.until("() => document.querySelector('[data-k=\"jb-change\"]').value === ''")
    page.evaluate("location.hash = '#/customers'")
    page.wait_for_selector(".page--customers")
    s.job("plan", change)
    assert page.input_value(change) == ""


def test_a_step_opens_beside_the_job_and_can_be_told_something(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("month", ".jb-row")
    page.click('.jb-row[data-key="stock"] .jb-row__t')
    page.wait_for_selector(".jb-panel:not([hidden])")
    text = page.inner_text(".jb-panel")
    assert page.evaluate("location.hash").endswith("/stock") and all(x in text for x in ("What to order", "Stock Checker", "Working", "Comparing each product with its level", "Reading stock.csv", "List every product under its reorder level", "Version 1", "to-order.csv"))
    assert page.locator(".jb-rows").is_visible()  # the job stays beside it
    page.fill('[data-k="p-say"]', "Leave out the grout")
    page.press('[data-k="p-say"]', "Enter")
    page.wait_for_selector(".jb-did:has-text('You said: Leave out the grout')")
    assert world.sent("tell") == [{"step": "stock", "text": "Leave out the grout"}] and page.input_value('[data-k="p-say"]') == ""
    page.click('[data-k="p-stop"]')
    page.wait_for_selector('.jb-row[data-key="stock"][data-st="stopped"]')
    assert "You stopped it" in page.inner_text(".jb-did") and page.locator('[data-k="p-stop"]').count() == 0 or page.locator('[data-k="p-stop"]').is_hidden()
    page.click('[data-k="p-go"]:has-text("Do it again")')
    page.wait_for_selector('.jb-row[data-key="stock"][data-st="working"]')
    page.keyboard.press("Escape")
    s.until("() => document.querySelector('.jb-panel').hidden")
    assert page.evaluate("document.activeElement.dataset.k") == "row-stock" and page.evaluate("location.hash") == f"#/jobs/{world.made.month}"


@pytest.mark.parametrize("drawn", [True, False], ids=["drawn", "nothing drawn yet"])
@pytest.mark.parametrize("high", [900, 700])
def test_the_drawer_of_a_step_ends_above_the_foot(world: World, open_: Any, high: int, drawn: bool) -> None:
    """Also under a title of several lines, and before the page could measure anything. The box to write in is at its end, and has to be seen."""
    world.row(world.made.ready)["title"] = "Slides for the sales meeting on Monday, with the figures of all three shops, what we have to order this week, who pays late, and what we do about it until the end of the month"
    s = open_(size={"viewport": {"width": 1200, "height": high}})
    if not drawn:
        s.page.add_init_script(NO_FRAME)
    for name, step in (("ready", "deck"), ("month", "stock")):
        page = s.job(name, ".jb-panel:not([hidden])", step=step)
        page.wait_for_timeout(200)
        ends = page.evaluate("() => { const of = (s) => document.querySelector(s).getBoundingClientRect(), foot = of('.jb-foot'); return [of('.jb-panel').bottom, foot.height ? foot.top : of('#page').bottom, of('[data-k=p-say]').bottom]; }")
        assert ends[0] < ends[1] and ends[2] < ends[0], (name, ends)
        say = page.locator('[data-k="p-say"]')
        assert say.evaluate("(x) => x.scrollHeight <= x.clientHeight + 1"), "the words in the field are cut"


def test_on_a_phone_a_step_is_a_page_with_a_way_back(world: World, open_: Any) -> None:
    s = open_(size=SHORT)
    page = s.job("month", ".jb-row")
    page.evaluate("() => { document.querySelector('#page').scrollTop = 120; }")
    page.tap('.jb-row[data-key="late"] .jb-row__t')
    page.wait_for_selector(".jb-panel:not([hidden])")
    assert page.locator(".jb-title, .jb-rows, .jb-foot").evaluate_all("xs => xs.every((x) => !x.offsetParent)") and page.evaluate("document.querySelector('#page').scrollTop") == 0
    say = page.locator(".jb-p__say").bounding_box()
    assert abs(say["y"] + say["height"] - 640) < 2, "the box to write in is at the foot of the screen"
    assert page.get_attribute("#barBack", "aria-label") == "Back to the job"
    page.tap("#barBack")
    page.wait_for_selector(".jb-rows")
    assert page.evaluate("[location.hash.split('/').length, document.querySelector('#page').scrollTop]") == [3, 120]
    deep = open_(size=PHONE)  # the address of a step opens it at once
    page = deep.job("month", ".jb-panel:not([hidden])", step="late")
    deep.until("() => document.querySelector('#barBack').getAttribute('aria-label') === 'Back to the job'")
    assert page.locator(".jb-rows").is_hidden()


def test_a_question_and_an_approval_are_answered_on_the_job(world: World, open_: Any) -> None:
    jobs = world.jobs
    job = jobs.add("Letters for the port", "working", [
        jobs.step("a", "Ask around", "Writer", "a.md", "Ask.", state="working", did=1, beats=("Reading",), at=(3, None)),
        jobs.step("b", "Open the page", "Stock Checker", "b.md", "Open it.", state="working", did=1, beats=("Looking",), at=(3, None)),
    ])  # fmt: skip
    jobs.ask(job, "a", "Which date counts?", [("The first", "1 January"), ("The last", "31 January")])
    jobs.approve(job, "b", "web_fetch", {"url": "https://port.example/x"})
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-ask")
    assert page.locator(".jb-ask").count() == 2 and page.inner_text(".jb-lead").startswith("Needs you") and "Which date counts?" not in page.inner_text(".jb-lead")
    assert words(s.texts(".jb-ask__w")) == ["Writer Ask around", "Stock Checker Open the page"]
    page.keyboard.press("2")  # the second choice of the one on top
    s.until("() => document.querySelectorAll('.jb-ask').length === 1")
    page.click(".jb-ask .btn--main:has-text('Allow')")
    s.until("() => document.querySelectorAll('.jb-ask').length === 0")
    page.wait_for_selector('.jb-row[data-key="a"][data-st="working"]')
    page.wait_for_selector('.jb-row[data-key="b"][data-st="working"]')


# -- the checker is seen, and nobody has a tick that was not earned ---------------------------


def test_what_the_checker_is_not_sure_about_is_settled_by_the_person(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("unsure", ".jb-odd")
    odd = page.inner_text(".jb-odd")
    assert "Not sure after 2 tries" in odd and "1,060 figures, 1 file" in odd and "Seven tiles have no supplier price" in odd and "Mosaic C4 went up by 61%" in odd
    assert page.locator('.page--job .jb-m[data-st="done"]').count() == 0, "a tick stands somewhere"
    page.wait_for_selector(".jb-paper .grid")
    assert page.locator(".btn--main:visible").all_inner_texts() == ["It is fine"]
    page.click(".jb-odd button:has-text('Send back')")
    page.wait_for_selector('.jb-row[data-st="working"]')
    assert world.sent("again") == [{"step": "list"}] and not world.sent("tell")
    world.fresh()
    page.reload()
    page.fill('.jb-odd [data-k="odd-say"]', "Leave those seven out.")
    page.press('.jb-odd [data-k="odd-say"]', "Enter")
    page.wait_for_selector('.jb-row[data-st="working"]')
    assert world.sent("tell") == [{"step": "list", "text": "Leave those seven out."}] and not world.sent("again"), "who did it goes on with it"
    world.fresh()
    page.reload()
    page.click(".jb-odd button:has-text('It is fine')")
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    assert world.sent("pass") == [{"step": "list"}] and page.locator(".jb-odd").count() == 0
    assert page.locator('.jb-lead .jb-m').get_attribute("data-st") == "ready"


def test_a_whole_result_the_checker_doubts_can_be_accepted_or_sent_back(world: World, open_: Any) -> None:
    job = world.row(world.made.ready)
    world.jobs.result(job, "Five slides.", job["result"]["files"], "12 figures", "unsure", ["Slide 4 names a customer who is not in the table."])
    job["state"] = "needs_you"
    s = open_()
    page = s.job("ready", ".jb-odd")
    assert "Slide 4 names a customer" in page.inner_text(".jb-odd") and page.locator(".jb-foot").is_hidden() and page.locator(".btn--main:visible").count() == 1
    page.click(".jb-odd button:has-text('Send back')")
    page.wait_for_selector('.jb-row[data-key="deck"][data-st="working"]')
    found = {"step": "", "file": "", "where": "", "text": "Slide 4 names a customer who is not in the table."}
    assert world.sent("notes") == [{"notes": [found]}]
    world.jobs.result(job, "Five slides.", job["result"]["files"], "12 figures", "unsure", [found["text"]])
    job.update(state="needs_you", steps=[{**x, "state": "done"} for x in job["steps"]])
    page.reload()
    page.wait_for_selector(".jb-odd")
    assert "after" not in page.inner_text(".jb-odd h3"), "the whole was looked at once"
    page.fill('.jb-odd [data-k="odd-say"]', "Take her out.")
    page.click(".jb-odd button:has-text('Send back')")
    page.wait_for_selector('.jb-row[data-key="deck"][data-st="working"]')
    assert world.sent("notes")[1] == {"notes": [found, {**found, "text": "Take her out."}]}


@pytest.mark.parametrize("size", [LAPTOP, TABLET, PHONE], ids=["laptop", "tablet", "phone"])
def test_a_doubt_stands_once_beside_its_step_and_one_button_is_green(world: World, open_: Any, size: dict[str, Any]) -> None:
    """With the drawer of its step open it stood on the screen twice, with two green buttons, and a third press at the foot did the same."""
    s = open_(size=size)
    page = s.job("unsure", ".jb-panel:not([hidden])", step="list")
    s.until("() => document.querySelector('[data-k=p-go]').textContent === 'Send back'")
    assert page.locator(".btn--main:visible").all_inner_texts() == ["It is fine"]
    assert page.locator(".jb-panel .jb-odd:visible").count() == (size is not LAPTOP), "beside the page the one on the page is enough"
    assert page.locator(".jb-panel button:visible:has-text('Send back')").count() == 1 and page.get_attribute('[data-k="p-say"]', "placeholder") == "What should it do?"
    if size is not LAPTOP:
        small = page.eval_on_selector_all(".jb-p__say :is(.btn, textarea), .jb-panel .jb-odd .btn", "xs => xs.filter((x) => x.offsetParent && x.getBoundingClientRect().height < 44).map((x) => x.outerHTML.slice(0, 90))")
        assert small == [], "a finger needs 44 px"
    page.fill('[data-k="p-say"]', "Leave those seven out.")
    page.click('[data-k="p-go"]')
    page.wait_for_selector('.jb-row[data-st="working"]', state="attached")
    assert world.sent("tell") == [{"step": "list", "text": "Leave those seven out."}] and not world.sent("again") and page.input_value('[data-k="p-say"]') == ""
    s.until("() => document.querySelector('[data-k=p-go]').textContent === 'Tell'")


def test_a_tick_is_earned(world: World, open_: Any) -> None:
    job = world.row(world.made.ready)
    job["steps"][0]["tries"][-1]["check"] = None  # nobody checked it
    job["result"]["check"] = None
    s = open_()
    page = s.job("ready", ".jb-row")
    marks = page.locator(".jb-headline .jb-m").evaluate_all("xs => xs.map((m) => m.dataset.st)")
    assert marks == ["ready", "done", "done"] and "Not checked" in page.inner_text('.jb-row[data-key="sales"]')
    assert page.locator(".jb-seen li.is-passed").count() == 0 and page.locator(".jb-lead .jb-m").get_attribute("data-st") == "ready"  # the tick of the job is the person's to give
    checked = open_()
    page = checked.job("month", ".jb-row")
    assert "Checked, 12 figures, 1 file" in page.inner_text('.jb-row[data-key="sales"]')


# -- the result, and comments on it ------------------------------------------------------------


def test_comments_are_put_on_places_and_sent_together(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("ready", ".jb-slides img")
    assert "Five slides, in the order you talk through them." in page.inner_text(".jb-words") and "Checked 12 figures, 2 files" in page.inner_text(".jb-seen")
    # a slide
    page.click('.jb-slides__n button[aria-label="The next slide"]')
    page.click('[data-k="jb-say"]:has-text("Comment on slide 2")')
    page.keyboard.type("Make the bars bigger")
    page.keyboard.press("Enter")
    page.wait_for_selector(".jb-count:has-text('1 comment')")
    # words in a text, marked with the mouse
    page.click('.jb-paper__t button:has-text("one-page.md")')
    page.wait_for_selector(".jb-text p")
    page.evaluate("() => { const w = document.createTreeWalker(document.querySelector('.jb-text'), 4); while (w.nextNode().length < 40); const r = document.createRange(); r.setStart(w.currentNode, 0); r.setEnd(w.currentNode, 25); getSelection().removeAllRanges(); getSelection().addRange(r); }")
    page.click(".jb-pill:not([hidden])")
    said = page.inner_text(".jb-write p span")
    page.keyboard.type("Say it shorter")
    page.click(".jb-write button:has-text('Add')")
    assert page.evaluate("[...CSS.highlights.get('jb-note')].map(String)") == [said], "the words that have a comment are not marked"
    # a row of a table
    page.click('.jb-paper__t button:has-text("sales-by-month.csv")')
    page.click(".jb-table tbody tr >> nth=1")
    page.click('[data-k="jb-say"]:has-text("Comment on row 2")')
    page.keyboard.type("Is this with tax?")
    page.keyboard.press("Enter")
    page.wait_for_selector(".jb-count:has-text('3 comments')")
    assert page.locator(".jb-table tr.has-note").count() == 1 and page.locator(".btn--main:visible").all_inner_texts() == ["Send"]
    page.reload()  # nothing that was written is lost
    page.wait_for_selector(".jb-count:has-text('3 comments')")
    page.click(".jb-count")
    assert page.locator(".jb-tray li").count() == 3 and "Make the bars bigger" in page.inner_text(".jb-tray")
    page.click('[data-k="jb-send"]')
    page.wait_for_selector(".jb-told:has-text('Sent.')")
    [sent] = world.sent("notes")
    slide, words, row = sent["notes"]
    assert slide == {"step": "deck", "file": slide["file"], "where": "Slide 2", "text": "Make the bars bigger"} and slide["file"].endswith(".pptx")
    assert (words["step"], words["file"], words["where"], words["text"]) == ("deck", "one-page.md", f'"{said}"', "Say it shorter") and len(said) > 10
    assert row["step"] == "sales" and row["where"].startswith("Row 2: ") and row["text"] == "Is this with tax?"
    assert "2 steps run again, the rest stays." in page.inner_text(".jb-told")
    assert {k: page.get_attribute(f'.jb-row[data-key="{k}"]', "data-st") for k in ("sales", "stock", "deck")} == {"sales": "working", "stock": "done", "deck": "waiting"}
    assert page.locator(".jb-foot").is_hidden()


@pytest.mark.only_chromium("a phone in WebKit has no wheel")
@pytest.mark.parametrize("young", [False, True])
def test_the_page_stays_where_it_is_while_somebody_types_in_the_foot(world: World, open_: Any, young: bool) -> None:
    """A browser scrolls to where a sticky field would stand if it did not stick, which is the end of the page.

    ``young``: a page that was opened 100 ms ago, which on a quick machine it is. Its clock began at nought, and nought was also
    the word for "no hand has moved it yet", so what the browser moved in the first quarter of a second passed for her own hand."""
    long = "Make it bigger, use the colours of the shop, and write the second line so that it can be read from the back of the room. "
    s = open_(size=SHORT)
    if young:
        s.page.add_init_script("performance.now = () => 100;")
    page = s.job("ready", ".jb-slides img")
    page.evaluate("() => { document.querySelector('#page').scrollTop = 90; }")
    s.finger('[data-k="jb-say"]')
    s.until("() => document.activeElement.dataset.k === 'jb-comment'")  # no finger types before there is a field, a script does, and then the space bar scrolls
    page.keyboard.type(long)
    s.drawn()
    assert page.evaluate("document.querySelector('#page').scrollTop") == 90 and page.locator('[data-k="jb-comment"]').bounding_box()["height"] > 60
    page.mouse.move(190, 200)
    page.mouse.wheel(0, 60)  # her own hand still moves it
    s.until("() => document.querySelector('#page').scrollTop > 100")
    page = s.job("month", ".jb-panel:not([hidden])", step="stock")
    s.finger('[data-k="p-say"]')
    s.until("() => document.activeElement.dataset.k === 'p-say'")
    page.keyboard.type(long)
    s.drawn()
    assert page.evaluate("document.querySelector('#page').scrollTop") == 0


def test_the_job_stays_where_it_is_while_somebody_types_beside_it(world: World, open_: Any) -> None:
    """The same on a laptop, where the drawer of a step sticks to the top of what scrolls."""
    s = open_(size={"viewport": {"width": 1200, "height": 560}})
    top = "document.querySelector('.jb-one').scrollTop"
    page = s.job("ready", ".jb-slides img", step="deck")
    page.wait_for_selector(".jb-panel:not([hidden])")
    for field in ('[data-k="p-say"]', '[data-k="jb-comment"]'):
        if field == '[data-k="jb-comment"]':
            page.click('[data-k="jb-say"]')
            page.wait_for_selector(field)
        stands = page.locator(".jb-panel").bounding_box()["y"]
        page.evaluate("() => { document.querySelector('.jb-one').scrollTop = 90; }")
        page.wait_for_selector(".jb-one.is-over")  # the page has heard of it: a hand is never quicker, a script is
        page.focus(field)
        page.keyboard.type("Make it bigger, use the colours of the shop, and write the second line so that it can be read from the back of the room. ")
        s.drawn()
        assert page.evaluate(top) == 90 and page.locator(".jb-panel").bounding_box()["y"] == stands, field
        ends = page.evaluate("(x) => { const of = (s) => document.querySelector(s).getBoundingClientRect(); return [of(x).bottom, of('#page').bottom, of('.jb-panel').bottom, of('.jb-foot').top]; }", field)
        assert ends[0] <= ends[1] and ends[2] <= ends[3], (field, ends)


def test_a_comment_on_all_of_it_and_one_taken_back(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("race", ".jb-text")
    page.keyboard.press("c")
    assert page.inner_text(".jb-write p") == "On line-2.md" and page.evaluate("document.activeElement.dataset.k") == "jb-comment"
    page.keyboard.press("Escape")
    assert page.locator(".jb-write").count() == 0 and page.locator('.jb-foot[data-mode="accept"]').is_visible()
    page.keyboard.press("c")
    page.click(".jb-write button:has-text('Add')")
    assert page.locator(".jb-write").count() == 1, "an empty comment was kept"
    page.keyboard.type("Warmer, please")
    page.keyboard.press("Enter")
    page.click(".jb-count")
    page.click(".jb-tray button[aria-label='Take this comment out']")
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    assert not world.sent("notes")


def test_a_race_shows_every_try_and_another_one_can_be_used(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("race", ".jb-try")
    assert page.locator(".jb-try").evaluate_all("xs => xs.map((x) => [x.querySelector('header b').textContent, x.classList.contains('is-picked')])") == [["Writer", False], ["Designer", True], ["Sales Reader", False]]
    assert page.inner_text(".jb-race__w") == "Designer was picked. It says what happens in the shop, and it works in three languages." and page.inner_text(".jb-try.is-picked .jb-try__y") == "Picked"
    page.click('[data-k="use1"]')
    page.wait_for_selector(".jb-try:first-child.is-picked")
    assert world.sent("pick") == [{"step": "race", "n": 1}]
    page.wait_for_selector(".jb-text:has-text('Floors that stay')")  # the file of that try stands in the result
    phone = open_(size=PHONE)
    page = phone.job("race", ".jb-try")
    strip = page.locator(".jb-race").evaluate("(x) => [x.scrollWidth > x.clientWidth, getComputedStyle(x).scrollSnapType]")
    assert strip[0] and strip[1].startswith("x")


def test_accepting_ends_in_the_next_thing_or_in_all_clear(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("ready", '[data-k="jb-yes"]')
    page.click('[data-k="jb-yes"]')
    page.wait_for_selector('.jb-foot[data-mode="then"]')
    assert world.row(world.made.ready)["state"] == "done" and page.inner_text(".jb-lead").startswith("Done")
    assert page.locator('.jb-lead .jb-m').get_attribute("data-st") == "done"
    assert words(s.texts('[data-k="jb-next"]')) == ["Next Price list for 2027"] and page.get_attribute('[data-k="jb-next"]', "href") == f"#/jobs/{world.made.unsure}"
    page.keyboard.press("n")
    page.wait_for_selector(".jb-odd")
    assert page.inner_text(".jb-title") == "Price list for 2027"
    s.may_fail = True  # the job on the screen is gone from here on, and the page may ask for it once more
    world.jobs.rows = {k: v for k, v in world.jobs.rows.items() if k in {world.made.race, world.made.month}}
    page = s.job("race", '[data-k="jb-yes"]')
    page.click('[data-k="jb-yes"]')
    page.wait_for_selector(".jb-clear:has-text('All clear')")
    assert page.locator('[data-k="jb-next"]').count() == 0


def test_next_is_never_the_job_that_is_open(world: World, open_: Any) -> None:
    """The server names what waits longest. When that is on the screen already, Next goes to the one after it."""
    first = world.made.unsure
    assert world.owner.get("/crew/jobs/next").json()["open"] == f"jobs/{first}"
    away = "(id) => location.hash.startsWith('#/') && !location.hash.includes(id)"
    s = open_()
    page = s.job("unsure", ".jb-odd")
    page.keyboard.press("n")
    s.until(away, first)
    page = s.job("unsure", ".jb-panel:not([hidden])", step="list")  # one step of it is that job too
    page.keyboard.press("n")
    s.until(away, first)
    page = s.job("unsure", ".jb-odd")
    page.click("#barNext")
    s.until(away, first)


def test_next_knows_more_than_jobs(world: World, open_: Any) -> None:
    """Home said "1 to review" and its Next said "Nothing needs you", because the server was asked for jobs only."""
    with world.jobs.lock:
        world.jobs.rows = {k: v for k, v in world.jobs.rows.items() if k == world.made.done}
    task = world.owner.post("/crew/company/tasks", json={"title": "Call the bank", "due_on": "2020-01-01"}).json()["id"]
    try:
        assert world.owner.get("/crew/jobs/next").json() is None
        s = open_()
        page = s.go("today", ".page--today .q li[data-id]")
        page.click(".brief__next")
        s.until("() => location.hash !== '#/today'")
        assert "Nothing needs you" not in s.page.inner_text("body")
    finally:
        assert world.owner.delete(f"/crew/company/tasks/{task}").status_code == 200


def test_what_broke_off_waits_for_a_look_once_and_can_run_again(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    page.click(".jb-card__t:has-text('Read the old invoices')")
    page.wait_for_selector(".jb-foot:not([hidden])")
    assert page.inner_text(".jb-lead").count("scan-04.pdf could not be read.") == 1 and "Broke off" in page.inner_text(".jb-row") and "scan-04" not in page.inner_text(".jb-row")
    assert page.locator(".btn--main:visible").all_inner_texts() == ["Try again"]
    page.go_back()
    page.wait_for_selector(".jb-card")
    over = page.eval_on_selector_all(".jb-group", GROUPS)
    assert "Read the old invoices" not in over[0][1] and "Read the old invoices" in over[-1][1], "it was looked at and still asks"
    page.click(f'[data-k="do{world.made.failed}"]')  # from the list too
    s.until("() => [...document.querySelectorAll('.jb-group[data-lane=run] .jb-card__t')].some((a) => a.textContent === 'Read the old invoices')")
    assert len(world.sent("retry")) == 1 and page.evaluate("location.hash") == "#/jobs"


def test_a_stopped_job_goes_on_from_where_it_was(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("month", ".jb-row")
    page.click(".jb-head .btn:has-text('Stop')")
    page.wait_for_selector('.jb-foot[data-mode="again"]')
    assert len(world.sent("stop")) == 1 and page.inner_text(".jb-lead").startswith("Stopped") and page.get_attribute('.jb-row[data-key="sales"]', "data-st") == "done"
    assert page.locator(".btn--main:visible").all_inner_texts() == ["Go on"]
    page.click('[data-k="jb-again"]')
    page.wait_for_selector('.jb-row[data-key="stock"][data-st="working"]')
    assert world.sent("start") == [{"seal": world.row(world.made.month)["seal"]}] and page.get_attribute('.jb-row[data-key="sales"]', "data-st") == "done" and page.locator(".jb-foot").is_hidden()


def words(texts: list[str]) -> list[str]:
    return [" ".join(x.split()) for x in texts]


def test_two_steps_that_broke_off_for_one_reason_say_it_once(world: World, open_: Any) -> None:
    jobs, gone = world.jobs, "The AI model or a tool stopped answering."
    job = jobs.add("The old invoices", "failed", [jobs.step("a", "Read them", "Writer", "a.md", "Read.", state="failed", why=gone, at=(4, 3)), jobs.step("b", "Add them up", "Stock Checker", "b.csv", "Add.", state="failed", why=gone, at=(4, 3))])
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-row")
    assert page.inner_text(".page--job").count(gone) == 1 and words(s.texts(".jb-row__n")) == ["Writer Broke off", "Stock Checker Broke off"]
    page.click('[data-k="jb-again"]')
    page.wait_for_selector('.jb-row[data-key="b"][data-st="working"]')
    assert len(world.sent("retry")) == 1 and world.sent("again") == [], "one press for both of them"
    with jobs.lock:
        for one, why in zip(job["steps"], ("The first reason.", "The second reason."), strict=True):
            one.update(state="failed", why=why)
        job.update(state="failed")
    page.reload()
    page.wait_for_selector(".jb-row")
    assert "2 steps broke off" in page.inner_text(".jb-lead") and "The first reason." in page.inner_text('.jb-row[data-key="a"]') and "The second reason." in page.inner_text('.jb-row[data-key="b"]')


def test_two_doubts_say_which_step_they_are_about(world: World, open_: Any) -> None:
    jobs = world.jobs
    shelf = jobs.shelf("Two doubts")
    job = jobs.add("New prices", "working", [
        jobs.step("a", "Read what is there", "Writer", "there.md", "Read.", state="needs_you", files=[shelf.text("there.md", "# What is there\n\nSeven rows.\n")], unsure=("Seven rows have no source.",), at=(4, 3)),
        jobs.step("b", "Work it out", "Stock Checker", "prices.csv", "Work.", state="needs_you", files=[shelf.text("prices.csv", "code,price\nA,1.50\nB,2.50\n")], unsure=("Seven rows have no source.",), at=(4, 3)),
    ], shelf.room)  # fmt: skip
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-odd")
    assert words(s.texts(".jb-odd__s")) == ["Read what is there there.md", "Work it out prices.csv"]
    assert page.locator(".btn--main:visible").all_inner_texts() == ["It is fine"], "one of them is green"
    page.wait_for_selector(".jb-text h3:has-text('What is there')")  # a heading of the file looks like one
    page.click('.jb-odd >> nth=0 >> [data-k="odd-say"]')
    page.keyboard.type("Ask Mei")
    with jobs.lock:  # somebody else answers a question of this job, or another doubt comes in
        job["steps"][1]["tries"][-1]["check"]["reasons"] = ["Two rows have no source."]
    jobs.ring(job)
    page.wait_for_selector(".jb-odd li:has-text('Two rows have no source.')")
    page.keyboard.type(" for them")
    assert page.input_value('.jb-odd >> nth=0 >> [data-k="odd-say"]') == "Ask Mei for them", "what somebody writes stays, and so does the place in it"
    page.click(".jb-odd__s button:has-text('prices.csv')")
    page.wait_for_selector(".jb-table td:has-text('2.50')")
    page.click(".jb-odd >> nth=1 >> button:has-text('It is fine')")
    s.until("() => document.querySelectorAll('.jb-odd').length === 1")
    assert world.sent("pass") == [{"step": "b"}] and page.locator(".btn--main:visible").all_inner_texts() == ["It is fine"]


# -- who, and how -----------------------------------------------------------------------------


def test_a_viewer_sees_everything_and_presses_nothing(world: World, open_: Any) -> None:
    s = open_(who=world.viewer)
    page = s.go("jobs")
    assert page.locator(".jb-box, .jb-card__d .btn").count() == 0 and page.locator(".jb-card").count() == 11
    for name in ("plan", "month", "ask", "unsure", "ready", "race", "failed"):
        page = s.job(name)
        page.wait_for_selector(".jb-st, .jb-row")
        assert page.locator(".jb-foot").is_hidden(), name
        assert not [x for x in s.texts(".page--job button") if x in {"Start", "Stop", "Accept", "Comment", "It is fine", "Send back", "Use this one", "Try again", "Go on", "Add a step", "Allow", "Send answer"}], name
    page = s.job("plan", ".jb-st")
    assert page.locator("button.jb-num, button.jb-who, button.jb-st__t").count() == 0
    page = s.job("month", ".jb-panel:not([hidden])", step="stock")
    assert page.locator(".jb-p__say").is_hidden() and "Reading stock.csv" in page.inner_text(".jb-panel")
    page = s.job("ready", ".jb-slides img")
    page.keyboard.press("c")
    page.keyboard.press("s")
    assert page.locator(".jb-write").count() == 0
    assert {name for name, _id, _sent in world.jobs.calls} <= {"list", "read"}


HIDE = """(away) => { window.away = away; if (!window.mayHide) { window.mayHide = true; Object.defineProperty(document, 'hidden', { get: () => window.away, configurable: true }); }
  document.dispatchEvent(new Event('visibilitychange')); }"""


@pytest.mark.parametrize("way", ["straight", "through Home"])
def test_nothing_is_asked_while_the_page_is_hidden(world: World, open_: Any, way: str) -> None:
    """Home listens too. With a line of its own to the server it went on asking behind every other page, seen or not."""
    s = open_()
    if way == "through Home":
        page = s.go("today", ".page--today")
        page.evaluate("(id) => { location.hash = '#/jobs/' + id; }", world.made.month)
        page.wait_for_selector(".jb-row")
    else:
        page = s.job("month", ".jb-row")
    s.quiet()
    assert len(world.jobs.bells) == 1, "one bell for the whole app"
    page.evaluate(HIDE, True)
    s.quiet()
    s.asked.clear()
    world.jobs.run(12)
    page.wait_for_timeout(700)
    assert s.asked == [] and not world.jobs.bells, "a page that nobody sees asked for something"
    page.evaluate(HIDE, False)
    s.until("() => document.querySelector('.jb-row[data-key=stock]').dataset.st !== 'working' || !document.querySelector('.jb-row[data-key=stock]').innerText.includes('Comparing')")


def test_who_may_not_hear_jobs_does_not_knock_again_and_again(world: World, open_: Any) -> None:
    """Without Money the server gives an empty list and refuses the bell. The line of the tab stays, without that bell on it."""
    who = world.viewer.get("/crew/signin/me").json()["person"]["id"]
    assert world.owner.patch(f"/crew/signin/people/{who}", json={"money": False}).status_code == 200
    try:
        s = open_(who=world.viewer)
        s.may_fail = True  # the browser writes a line for what was refused
        knocks: list[str] = []
        s.page.on("request", lambda r: knocks.append(r.url) if "/crew/bells" in r.url and "/crew/jobs/events" in unquote(r.url) + (r.post_data or "") else None)
        s.go("today", ".page--today")
        s.page.wait_for_timeout(5000)
        assert 1 <= len(knocks) <= 2, knocks
    finally:
        world.owner.patch(f"/crew/signin/people/{who}", json={"money": True})


COMPARING = "() => document.querySelector('.jb-row[data-key=stock]').innerText.includes('Comparing')"


def test_what_changes_while_the_bell_still_connects_is_not_missed(world: World, open_: Any) -> None:
    """The page reads the job, then the line for the bell opens. On a slow line much can happen in between."""
    s = open_()
    line: list[Any] = []
    s.page.route("**/crew/bells?*", lambda r: line.append(r))
    page = s.job("month", ".jb-row")
    route = s.held(line, 1)
    page.wait_for_timeout(500)
    world.jobs.run(8)
    page.wait_for_timeout(300)
    assert page.evaluate(COMPARING), "nobody told the page yet"
    route.continue_()
    s.until(COMPARING.replace("=> ", "=> !"))  # at once, and not with the slow look after 25 seconds


def test_a_bell_that_broke_is_heard_again_with_what_happened_meanwhile(world: World, open_: Any) -> None:
    s = open_()
    s.may_fail = True
    broken: list[str] = []
    s.page.route("**/crew/bells?*", lambda r: (broken.append(r.request.url), r.fulfill(status=502, body="starting"))[1] if len(broken) < 2 else r.continue_())
    page = s.job("month", ".jb-row")
    for _ in range(100):
        if broken:
            break
        page.wait_for_timeout(20)
    world.jobs.run(8)  # nobody hears it: the line is down
    s.until(COMPARING.replace("=> ", "=> !"))
    assert len(broken) == 2 and len(world.jobs.bells) == 1, "it gave up when the server was only starting"


def test_the_menu_counts_again_when_a_job_changes_its_state_and_not_at_every_beat(world: World, open_: Any) -> None:
    for other in (world.made.long, world.made.own):  # only one is at work, so that only one comes to its end
        del world.jobs.rows[other]
    s = open_()
    s.go("today", ".page--today")
    s.quiet()
    s.page.evaluate("() => { location.hash = '#/tasks'; }")
    s.page.wait_for_selector(".page--tasks")
    s.quiet()
    had, job = int(s.page.inner_text("#railToday")), world.row(world.made.month)
    world.jobs.ring(job)  # the first time it hears of this job
    s.quiet()
    s.asked.clear()
    for _ in range(4):  # a helper that works rings at each thing it does
        world.jobs.ring(job)
        s.page.wait_for_timeout(120)
    s.page.wait_for_timeout(2000)  # longer than beats are gathered on Home (1.5 s)
    assert s.asked == [], "each beat of a helper asked every part of the app"
    for _ in range(12):
        world.jobs.run(3)
    assert job["state"] == "ready"
    s.until("(n) => Number(document.querySelector('#railToday').textContent) === n", had + 1)


def test_without_a_connection_what_is_there_stays_and_words_are_kept(world: World, open_: Any) -> None:
    s = open_()
    s.may_fail = True
    page = s.job("ready", ".jb-slides img")
    s.window.set_offline(True)
    page.keyboard.press("c")
    page.keyboard.type("Written on the train")
    page.keyboard.press("Enter")
    page.click('[data-k="jb-send"]')
    page.wait_for_selector("#said:not([hidden]), #coOffline")
    assert page.locator(".jb-count:has-text('1 comment')").is_visible() and page.locator(".jb-slides img").count() == 5
    s.window.set_offline(False)
    s.until("() => !document.querySelector('#coOffline')")
    page.click('[data-k="jb-send"]')
    page.wait_for_selector(".jb-told:has-text('Sent.')")
    assert world.sent("notes")[0]["notes"][0]["text"] == "Written on the train"


def test_an_answer_between_an_address_and_its_event_leaves_no_empty_page(world: World, open_: Any) -> None:
    """The address changes at once, and the browser says so a moment later. A job whose answer came just between the two saw that nobody
    wanted it any more and drew nothing. That nothing was put on the screen and stayed: once in 25 times on a quick machine."""
    s = open_()
    page = s.job("unsure")
    name = page.inner_text(".jb-title")
    page.evaluate(
        """(x) => { const ask = window.fetch; window.fetch = async (to, how) => { const got = await ask(to, how); if (!String(to).endsWith('/jobs/' + x)) return got;
          const words = await got.json(); return { ok: true, status: 200, headers: got.headers, json: () => new Promise((ok) => { window.free = () => ok(words); }) }; }; location.hash = '#/jobs/' + x; }""",
        world.made.ready,
    )
    s.until("() => !!window.free")
    page.evaluate("(id) => { location.hash = '#/jobs/' + id; free(); }", world.made.unsure)
    s.until("(name) => document.querySelector('#page .jb-title')?.textContent === name", name)


def test_a_job_that_could_not_be_opened_leaves_the_way_back(world: World, open_: Any) -> None:
    """The note "No connection" stood where the second job should have been, and was taken for the first one when the person went back: it
    stayed for ever. Meanwhile the keys still went to the first job, which nobody saw any more, and S would have started it."""
    s = open_()
    s.may_fail = True
    page = s.job("plan")
    name, other = page.inner_text(".jb-title"), world.made.ready
    page.route(re.compile(rf"/crew/(jobs/{other}$|pack\?.*{other})"), lambda r: r.abort())
    page.evaluate("(id) => { location.hash = '#/jobs/' + id; }", other)
    page.get_by_role("button", name="Try again").first.wait_for()
    page.keyboard.press("s")
    page.go_back()
    s.until("(name) => document.querySelector('.page--job .jb-title')?.textContent === name", name)
    assert not page.locator("#page").get_by_role("button", name="Try again").count()
    assert world.sent("start") == []


def test_two_hundred_jobs_are_a_page_and_not_a_wall(world: World, open_: Any) -> None:
    crowd(world.jobs, 200)
    s = open_(size=PHONE)
    page = s.go("jobs")
    counts = dict(page.eval_on_selector_all(".jb-group", "xs => xs.map((g) => [g.querySelector('h2').firstChild.textContent, Number(g.querySelector('small').textContent)])"))
    assert sum(counts.values()) == 211 and page.locator(".jb-card").count() <= 30 * 3 + 10
    more = page.locator('.jb-group[data-lane="over"] .jb-more')
    assert more.inner_text() == "Show 30 more"
    tops = page.evaluate("""async () => { const m = document.querySelector('.jb-group[data-lane="over"] .jb-more'), out = []; m.scrollIntoView({ block: 'center' });
      for (let i = 0; i < 15; i++) { out.push(Math.round(m.getBoundingClientRect().top)); await new Promise((r) => setTimeout(r, 40)); } return out; }""")
    assert max(tops) - min(tops) < 20, f"after a jump to the end the cards on the way got another height, and the button went away under the finger: {tops}"
    more.click()
    s.until("() => document.querySelectorAll('.jb-group[data-lane=over] .jb-card').length === 40")
    page.fill('[data-k="jb-q"]', "row 137")
    s.until("() => document.querySelectorAll('.jb-card').length === 1")
    page.fill('[data-k="jb-q"]', "")
    s.until("() => document.querySelectorAll('.jb-card').length > 20")
    page.tap(".jb-flip >> visible=true")
    page.wait_for_selector(".jb-lane .jb-card")
    assert page.locator(".jb-card").count() <= 30 * 5 and page.evaluate("document.documentElement.scrollWidth") <= 390


def test_the_keys(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("jobs")
    page.keyboard.press("j")
    page.keyboard.press("j")
    assert page.evaluate("document.activeElement.textContent") == "Reply to the open customer questions"
    page.keyboard.press("k")
    page.keyboard.press("Enter")
    page.wait_for_selector(".jb-odd")
    assert page.inner_text(".jb-title") == "Price list for 2027"
    page = s.go("jobs")
    page.keyboard.press("a")  # the first that asks
    page.wait_for_selector(".page--job")
    page = s.go("jobs")
    page.keyboard.press("n")
    page.wait_for_selector(".page--job")
    page = s.job("plan", ".jb-st")
    page.keyboard.press("j")
    assert page.evaluate("document.activeElement.dataset.k") == "st-ours"
    page.keyboard.press("Shift+ArrowDown")
    s.until("() => document.querySelectorAll('.jb-wave')[1].textContent.includes('Our own prices')")
    page.keyboard.press("s")
    page.wait_for_selector(".jb-row")
    assert len(world.sent("start")) == 1
    page.keyboard.press("?")
    page.wait_for_selector("dialog[open]:has-text('Next that needs you')")


def test_what_others_wrote_stays_words(world: World, open_: Any) -> None:
    bad = '<img src=x onerror="window.hit=1"><b>x</b>'
    job = world.row(world.made.ready)
    job["title"], job["goal"], job["result"]["words"] = bad, bad, f"{bad}\n\n- {bad}\n\n[go](javascript:window.hit=1)"
    for x in job["steps"]:
        x["title"], x["brief"], x["out"], x["who"] = bad, bad, bad, {"id": "", "name": bad, "face": None}
        for t in x["tries"]:
            t["words"] = bad
            if t["check"]:
                t["check"]["reasons"] = [bad]
        x["did"] = [{"at": job["made_at"], "text": bad, "bad": True}]
        x["notes"] = [{"id": "1", "file": bad, "where": bad, "text": bad, "by": {"id": "1", "name": bad}, "at": job["made_at"], "done": False}]
    s = open_()
    page = s.go("jobs")
    assert page.locator(".jb-card b b, .jb-card img").count() == 0
    page = s.job("ready", ".jb-panel:not([hidden])", step="deck")
    assert "<b>x</b>" in page.inner_text(".jb-panel") and "<b>x</b>" in page.inner_text(".jb-words") and page.locator('.page--job a[href^="javascript"]').count() == 0
    with world.jobs.lock:
        job["state"] = "plan"
        for x in job["steps"]:
            x["state"] = "waiting"
    page.reload()
    page.wait_for_selector(".jb-st")
    assert page.evaluate("window.hit") is None and page.locator(".page--job img[src='x']").count() == 0


# -- a phone, and every size ------------------------------------------------------------------

SMALL = """() => {
  const out = [], page = document.querySelector('.page__in');
  for (const el of page.querySelectorAll('button, a, input, select, textarea')) {
    if (!el.offsetParent || el.disabled || el.type === 'file' || el.closest('.jb-table, .jb-text, .peek')) continue;
    const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue;
    el.scrollIntoView({ block: 'center' }); const b = el.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
    const own = (dx, dy) => { const at = document.elementFromPoint(Math.min(innerWidth - 1, Math.max(0, x + dx)), y + dy); return !!at && (at === el || el.contains(at) || at.contains(el) || at.closest('label')?.contains(el)); };
    if (b.height < 43 && !(own(0, 20) && own(0, -20))) out.push([el.className || el.tagName, el.innerText.slice(0, 30), Math.round(b.width), Math.round(b.height)]);
    else if (b.width < 43 && !(own(20, 0) || own(-20, 0))) out.push([el.className || el.tagName, el.innerText.slice(0, 30), Math.round(b.width), Math.round(b.height)]);
  }
  return out;
}"""
OUT = """() => [...document.querySelectorAll('.page__in, .page__in *')].filter((el) => { const r = el.getBoundingClientRect(); return el.offsetParent && r.width && r.right > innerWidth + 1 && !el.closest('.jb-race, .jb-lanes, .jb-tabs, .jb-paper__t, .jb-slides, .jb-table, .peek, svg'); }).map((el) => [el.className || el.tagName, Math.round(el.getBoundingClientRect().right)]).slice(0, 5)"""
COVERED = """() => [...document.querySelectorAll('.page__in :is(button, a, input, textarea, select)')].flatMap((el) => {   /* what another thing lies on, at either end or in the middle. A step may lie over its job */
  if (!el.offsetParent || el.disabled || el.closest('.jb-race, .jb-lanes, .jb-tabs, .jb-paper__t, .jb-table')) return []; const r = el.getBoundingClientRect(); if (r.width < 12 || r.top < 0 || r.bottom > innerHeight) return [];
  const over = [r.left + 5, r.left + r.width / 2, r.right - 5].map((x) => document.elementFromPoint(x, r.top + r.height / 2)).find((at) => at && !el.contains(at) && !at.contains(el) && !at.closest('.jb-foot, .rail, .jb-panel'));
  return over ? [[(el.getAttribute('aria-label') || el.innerText).slice(0, 40), 'under', over.id || over.className || over.tagName]] : []; })"""
PAGES = ("list", "board", "plan", "edit", "month", "step", "ask", "allow", "unsure", "ready", "race", "done", "failed", "stopped", "long")


def visit(s: Screen, name: str) -> Any:
    """The page called ``name``, as a person has it in front of them."""
    if name in {"list", "board"}:
        page = s.go("jobs")
        if name == "board":
            page.keyboard.press("b")
            page.wait_for_selector(".jb-lane .jb-card")
        return page
    if name == "step":
        return s.job("month", ".jb-panel:not([hidden])", step="stock")
    page = s.job("plan" if name == "edit" else name, ".jb-st, .jb-row")
    if name == "edit":
        page.click(".jb-st__t >> nth=2")
    return page


@pytest.mark.parametrize("size", [PHONE, TABLET, LAPTOP], ids=["phone", "tablet", "laptop"])
def test_nothing_sticks_out_and_one_button_is_green(world: World, open_: Any, size: dict[str, Any]) -> None:
    s = open_(size=size)
    for name in PAGES:
        page = visit(s, name)
        page.wait_for_timeout(60)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('#page').scrollWidth <= document.querySelector('#page').clientWidth"), name
        assert page.evaluate(OUT) == [], name
        assert page.evaluate(COVERED) == [], name
        green = page.locator(".btn--main:visible").all_inner_texts()
        assert len(green) <= 1, (name, green)
        assert page.evaluate("[...document.querySelectorAll('.page__in button, .page__in a')].filter((b) => b.offsetParent && !(b.getAttribute('aria-label') || b.textContent.trim())).length") == 0, name
        s.shot(f"{name}-{size['viewport']['width']}")


def test_with_netie_open_beside_a_job_nothing_lies_on_its_buttons(world: World, open_: Any) -> None:
    s = open_()
    page = s.job("month", ".jb-row")
    page.keyboard.press("Control+j")
    page.wait_for_selector("body.has-dock")
    page.wait_for_timeout(300)
    assert page.evaluate(COVERED) == [] and page.locator(".jb-head .acts .btn").inner_text() == "Stop"


def test_every_press_on_a_phone_has_room_for_a_thumb(world: World, open_: Any) -> None:
    s = open_(size=PHONE)
    for name in PAGES:
        page = visit(s, name)
        page.wait_for_timeout(60)
        assert page.evaluate(SMALL) == [], name


def test_the_shared_pieces_stand_on_any_page(world: World, open_: Any) -> None:
    s = open_()
    page = s.go("tasks", ".page__in")
    page.evaluate("""(id) => { const box = document.createElement('div'); box.id = 'mine'; box.style.width = '320px'; document.querySelector('.page__in').prepend(box);
      box.append(Co.jobCard(id, { small: true }), Co.jobs.state('ready')); window.got = [Co.jobs.state('failed').word, Co.jobs.state('ready').icon.dataset.st]; }""", world.made.month)
    page.wait_for_selector("#mine .jb-card__t:has-text('Close November for the shop')")
    assert page.evaluate("window.got") == ["Not finished", "ready"]
    assert "Stock Checker is comparing each product with its level" in page.text_content("#mine")  # a small card shows one line of it, and Safari's innerText is only what is shown
    world.jobs.run(8)
    s.until("() => !document.querySelector('#mine .jb-card__now').textContent.includes('comparing')")  # it keeps itself up to date
    page.evaluate("Co.jobs.make('Order the grout', { mode: 'race' })")
    page.wait_for_selector(".jb-box")
    assert page.input_value('[data-k="jb-goal"]') == "Order the grout" and page.get_attribute('.jb-seg button[value="race"]', "aria-pressed") == "true" and not world.sent("make")
    page.evaluate("() => { document.activeElement.blur(); Co.jobs.make(); }")  # a plus: what is in the box stays
    s.until("() => document.activeElement.dataset.k === 'jb-goal'")
    assert page.input_value('[data-k="jb-goal"]') == "Order the grout"
    page.evaluate("Co.jobs.next()")
    page.wait_for_selector(".page--job")


@pytest.mark.parametrize("line", ["quick", "slow"])
def test_the_starters_of_the_personal_edition(browser: Any, tmp_path: Path, line: str) -> None:
    """slow: who is there was known first, and drew the page again. What kind of workspace it is came later, and the lines of a business stayed."""
    with pytest.MonkeyPatch.context() as patch:
        own = World(tmp_path, patch, CREW_EDITION="personal")
        try:
            own.jobs.rows.clear()
            s = Screen(own, browser, size=PHONE)
            if line == "slow":
                s.page.add_init_script("""const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('workspace')) await new Promise((r) => setTimeout(r, 900)); return f(u, o); };
                    addEventListener('DOMContentLoaded', () => setTimeout(() => Co.refresh(), 60));""")
            s.go("jobs", ".ms-ideas")
            assert s.texts(".ms-ideas button")[0] == "Plan a weekend in Penang for four" and not [x for x in s.texts(".ms-ideas button") if "sales" in x.lower()]
            s.window.close()
            assert s.wrong == []
        finally:
            own.close()
