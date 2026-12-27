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


# -- everything in flight -------------------------------------------------------------------

GROUPS = """xs => xs.filter((g) => !g.hidden && g.querySelector('h2')).map((g) => [g.querySelector('h2').firstChild.textContent, [...g.querySelectorAll('.jb-card__t')].map((a) => a.textContent)])"""


# -- a plan ----------------------------------------------------------------------------------

WAVES = "xs => xs.map((w) => [...w.querySelectorAll('.jb-st__t')].map((t) => t.textContent))"


HAND = """() => { window.hand = {}; for (const k of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'dragstart', 'selectstart', 'lostpointercapture'])
  addEventListener(k, (e) => { const x = window.hand[k] ||= [0]; x[0]++; x[1] = `${e.pointerType || ''} ${Math.round(e.clientX)},${Math.round(e.clientY)} on ${e.target.className || e.target.nodeName}`; }, true); }"""
HELD = """() => { const of = (q) => [...document.querySelectorAll(q)].map((x) => x.className + ' ' + Math.round(x.getBoundingClientRect().top)); return JSON.stringify({ hand: window.hand, held: of('.is-held'), aim: of('.is-aim'),
  waves: of('.jb-wave'), gaps: of('.jb-gap'), moving: !!document.querySelector('.is-moving') }); }"""


#: A browser that draws nothing for a while: no frame comes, and nothing that was observed is told. So it was in Safari's engine.
NO_FRAME = "window.requestAnimationFrame = () => 0; window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };"


# -- while it runs ---------------------------------------------------------------------------


LOW = {"viewport": {"width": 1200, "height": 420}}


# -- the checker is seen, and nobody has a tick that was not earned ---------------------------


# -- the result, and comments on it ------------------------------------------------------------


@pytest.mark.only_chromium("a phone in WebKit has no wheel")
@pytest.mark.parametrize("time_", range(12))
def test_the_page_stays_where_it_is_while_somebody_types_in_the_foot(world: World, open_: Any, time_: int) -> None:
    """A browser scrolls to where a sticky field would stand if it did not stick, which is the end of the page."""
    long = "Make it bigger, use the colours of the shop, and write the second line so that it can be read from the back of the room. "
    s = open_(size=SHORT)
    page = s.job("ready", ".jb-slides img")
    page.evaluate("""() => { const p = document.querySelector('#page'); window.LOG = []; const t0 = performance.now(), now = () => Math.round(performance.now() - t0), who = () => document.activeElement?.dataset?.k || document.activeElement?.tagName;
      window.MOVES = p; const spy = (o, k) => { const f = o[k]; o[k] = function (...a) { if (this === p || k === 'scrollIntoView' || k === 'focus') LOG.push([now(), k, this.dataset?.k || this.tagName, JSON.stringify(a).slice(0, 60), new Error().stack.split('\\n').slice(2, 5).map((x) => x.trim().slice(0, 90)).join(' < ')]); return f.apply(this, a); }; };
      for (const k of ['scrollTo', 'scrollBy', 'scroll', 'scrollIntoView']) spy(Element.prototype, k); spy(HTMLElement.prototype, 'focus');
      const d = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop'); Object.defineProperty(p, 'scrollTop', { configurable: true, get() { return d.get.call(this); }, set(v) { LOG.push([now(), 'set', v, 'was ' + Math.round(d.get.call(this))]); d.set.call(this, v); } });
      p.addEventListener('scroll', () => LOG.push([now(), 'scroll<', Math.round(p.scrollTop), who()]), true);
      p.addEventListener('scroll', () => LOG.push([now(), 'scroll>', Math.round(p.scrollTop), who()]));
      const loop = () => { const v = Math.round(p.scrollTop); LOG.push([now(), 'frame', v]); requestAnimationFrame(loop); }; loop();
      for (const k of ['focusin', 'focusout', 'pointerdown', 'pointerup', 'pointercancel', 'click', 'touchmove', 'wheel', 'keydown', 'scrollend']) document.addEventListener(k, (e) => { if (k !== 'keydown' || e.key === ' ') LOG.push([now(), k, e.target.dataset?.k || e.target.id || e.target.tagName, k === 'keydown' ? 'space' : '']); }, true);
      new MutationObserver((xs) => { for (const x of xs) if (x.target.id === 'page' || x.target.classList?.contains('jb-foot')) LOG.push([now(), 'nodes', x.target.id || x.target.className, x.addedNodes.length, x.removedNodes.length]); }).observe(document.body, { childList: true, subtree: true });
      p.scrollTop = 90; }""")
    s.finger('[data-k="jb-say"]')
    s.until("() => document.activeElement.dataset.k === 'jb-comment'")  # no finger types before there is a field, a script does, and then the space bar scrolls
    page.keyboard.type(long)
    s.drawn()
    if page.evaluate("document.querySelector('#page').scrollTop") != 90:
        lines = page.evaluate("LOG")
        print("\nBAD", page.evaluate("[document.querySelector('#page').scrollTop, document.querySelector('#page').scrollHeight, document.querySelector('#page').clientHeight, document.activeElement?.dataset?.k || document.activeElement?.tagName]"), "said", page.locator('[data-k="jb-comment"]').count() and len(page.locator('[data-k="jb-comment"]').input_value()), len(long))
        for x in [x for x in lines if x[1] != "keydown"][:70]: print("   ", x)
        print("   last"); [print("   ", x) for x in lines[-24:]]
        page.wait_for_timeout(400); print("   later", page.evaluate("document.querySelector('#page').scrollTop"), page.evaluate("LOG")[-6:])
    else: print("\nGOOD", page.evaluate("[document.querySelector('#page').scrollHeight, document.querySelector('#page').clientHeight, LOG.filter((x) => x[1] === 'scroll<' && x[2] > 100).length, LOG.length]"))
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


def words(texts: list[str]) -> list[str]:
    return [" ".join(x.split()) for x in texts]


# -- who, and how -----------------------------------------------------------------------------


HIDE = """(away) => { window.away = away; if (!window.mayHide) { window.mayHide = true; Object.defineProperty(document, 'hidden', { get: () => window.away, configurable: true }); }
  document.dispatchEvent(new Event('visibilitychange')); }"""


COMPARING = "() => document.querySelector('.jb-row[data-key=stock]').innerText.includes('Comparing')"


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


