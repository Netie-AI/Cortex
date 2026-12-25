"""Meetings and Today in a real browser with a made-up microphone, at a phone's width and a screen's. Skipped without Chrome.

``CREW_SHOTS=<folder>`` keeps a picture of each look."""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.crew_meetings_fake import FakeMeetings
from tests.test_crew_meetings import MADE

SIZES = {"phone": (390, 844), "screen": (1280, 800)}
SHOTS = os.environ.get("CREW_SHOTS", "")
#: Writes down every piece the browser's recorder gives, and survives a reload.
WATCH = """const begin = MediaRecorder.prototype.start; MediaRecorder.prototype.start = function (...a) {
  const seg = Number(localStorage.segs || 0); localStorage.segs = seg + 1;
  this.addEventListener("dataavailable", (e) => { if (e.data.size) localStorage.emitted = JSON.stringify([...JSON.parse(localStorage.emitted || "[]"), [seg, e.data.size]]); });
  return begin.apply(this, a); };"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            made = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--no-proxy-server", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
        except sync.Error as exc:
            pytest.skip(f"no Chrome here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture(params=list(SIZES))
def seen(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any) -> Iterator[Any]:
    fake = FakeMeetings(tmp_path)
    monkeypatch.setenv("CREW_MEETINGS_URL", fake.url)
    monkeypatch.setenv("CREW_MEETINGS_TOKEN_FILE", str(fake.token_file))
    app = Joined(tmp_path / "data", monkeypatch, people=False)
    app.model.other["You write the minutes"] = MADE
    width, height = SIZES[request.param]
    window = browser.new_context(viewport={"width": width, "height": height}, has_touch=width < 500, permissions=["microphone"], timezone_id="Asia/Singapore")
    window.add_init_script(WATCH)
    page = window.new_page()
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    page.app, page.fake, page.size = app, fake, request.param
    yield page
    assert wrong == []
    window.close()
    app.close()
    fake.close()


def go(page: Any, to: str, wait: str) -> None:
    page.goto(f"{page.app.base}/app#/{to}")
    page.wait_for_selector(wait)


def shot(page: Any, name: str) -> None:
    # nothing leans out of a phone, and what is touched is big enough
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.getElementById('page').scrollWidth <= document.getElementById('page').clientWidth + 1"), name
    if page.size == "phone":
        small = page.evaluate("""[...document.querySelectorAll('#page .btn, #page select, #page .mt-words, #page .mt-name, #coBox[open] .btn, #coBox[open] .mt-agree')]
            .filter((e) => e.offsetParent && e.getBoundingClientRect().height < 39.5).map((e) => e.textContent.slice(0, 30) + ' ' + e.getBoundingClientRect().height)""")
        assert small == [], name
    if SHOTS:
        for look in ("light", "dark"):
            page.emulate_media(color_scheme=look)
            page.wait_for_timeout(350)
            page.screenshot(path=f"{SHOTS}/{name}-{page.size}-{look}.png")
        page.emulate_media(color_scheme="light")


def record(page: Any) -> None:
    page.click(".mt-rec")
    start = page.locator("#coBox .btn--main")
    assert start.is_disabled()  # nothing starts before the tick
    shot(page, "2-agree")
    page.check("#coBox input[name=agreed]")
    start.click()
    page.wait_for_selector("#mtLive.is-on")


def test_a_slow_start_begins_one_recorder_and_not_two(seen: Any) -> None:
    """The page looks every second whether a recorder runs. On a slow phone it looked before the first one ran, and began another beside
    it: both wrote their pieces under the same numbers, and the recording could not be played."""
    page = seen
    page.context.add_init_script("Object.defineProperty(navigator, 'wakeLock', { value: { request: () => new Promise((ok) => setTimeout(() => ok({ release: async () => {} }), 3000)) } });")
    go(page, "meetings", ".mt-rec")
    page.click(".mt-rec")
    page.check("#coBox input[name=agreed]")
    page.click("#coBox .btn--main")
    page.wait_for_selector("#mtLive.is-on", timeout=20_000)
    page.wait_for_timeout(4500)
    page.click(".mt-stop")
    page.wait_for_selector("text=Saved. The server has the whole recording.", timeout=20_000)
    meeting = next(iter(page.fake.meetings.values()))
    got = [[seg, len(piece)] for seg, pieces in sorted(meeting["segs"].items()) for piece in pieces]
    assert page.evaluate("localStorage.segs") == "1" and got == json.loads(page.evaluate("localStorage.emitted")) and len(got) > 1


#: A microphone that goes away, and one that takes its time to come back.
MIC = """window.streams = []; window.waiting = []; window.slow = false; window.asked = 0;
const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices), real = (w) => get(w).then((s) => { streams.push(s); return s; });
navigator.mediaDevices.getUserMedia = (w) => { asked += 1; return slow ? new Promise((ok, no) => waiting.push(() => real(w).then(ok, no))) : real(w); };"""
OPEN = "streams.flatMap((s) => s.getTracks()).filter((t) => t.readyState === 'live').length"


def until(page: Any, test: str, seconds: float = 15) -> None:
    end = time.monotonic() + seconds
    while not page.evaluate(test):
        assert time.monotonic() < end, test
        page.wait_for_timeout(100)


def test_a_microphone_that_comes_back_late_is_asked_for_once_and_shut_after_stop(seen: Any) -> None:
    """A headset that was off for a while: until 25 Dec 2026 each second of waiting asked for one more microphone, and one that came after
    Stop stayed open."""
    page = seen
    page.context.add_init_script(MIC)
    go(page, "meetings", ".mt-rec")
    record(page)
    page.wait_for_timeout(2500)
    page.evaluate("() => { slow = true; streams.at(-1).getTracks().forEach((t) => t.stop()); }")
    until(page, "waiting.length === 1")
    page.wait_for_timeout(3500)
    assert page.evaluate("asked") == 2  # the first one, and one more
    page.evaluate("() => { waiting.splice(0).forEach((g) => g()); }")
    until(page, f"{OPEN} === 1 && localStorage.segs === '2'")
    page.wait_for_timeout(2500)
    assert page.evaluate(f"[asked, {OPEN}, localStorage.segs]") == [2, 1, "2"], "it goes on, with one microphone and one recorder"
    page.evaluate("() => { streams.at(-1).getTracks().forEach((t) => t.stop()); }")
    until(page, "waiting.length === 1")
    page.click(".mt-stop")
    page.wait_for_selector("text=Saved. The server has the whole recording.", timeout=20_000)
    page.evaluate("() => { waiting.splice(0).forEach((g) => g()); }")
    page.wait_for_timeout(1500)
    assert page.evaluate(OPEN) == 0 and "undefined" not in page.inner_text("body")
    meeting = next(iter(page.fake.meetings.values()))
    got = [[seg, len(piece)] for seg, pieces in sorted(meeting["segs"].items()) for piece in pieces]
    assert got == json.loads(page.evaluate("localStorage.emitted")) and meeting["status"] == "done"


def test_a_lost_network_and_a_reload_lose_nothing_and_send_nothing_twice(seen: Any) -> None:
    page = seen
    go(page, "meetings", ".mt-rec")
    shot(page, "1-empty")
    record(page)
    page.wait_for_timeout(4500)
    shot(page, "3-recording")
    page.context.set_offline(True)
    page.wait_for_timeout(5000)
    assert "No connection" in page.inner_text("#mtSays")
    page.context.set_offline(False)
    page.route("**/chunk?*", lambda route: route.abort())  # still no way through, and now the page is loaded again
    page.wait_for_timeout(4500)
    before = len(sum(next(iter(page.fake.meetings.values()))["segs"].values(), []))
    page.reload()
    page.wait_for_selector("text=A recording was interrupted")
    assert "Saved" not in page.inner_text("body") and next(iter(page.fake.meetings.values()))["status"] == "recording"
    shot(page, "4-interrupted")
    page.unroute("**/chunk?*")
    page.click("text=Go on recording")
    page.wait_for_selector("#mtLive.is-on")
    page.wait_for_timeout(4500)
    page.click(".mt-stop")
    page.wait_for_selector("text=Saved. The server has the whole recording.", timeout=20_000)
    emitted = json.loads(page.evaluate("localStorage.emitted"))
    meeting = next(iter(page.fake.meetings.values()))
    got = [[seg, len(piece)] for seg, pieces in sorted(meeting["segs"].items()) for piece in pieces]
    assert got == emitted and len(got) > before and meeting["status"] == "done"  # every piece, once, in order
    assert sorted(meeting["segs"]) == [0, 1]
    for seg, pieces in meeting["segs"].items():  # each segment is a recording of its own that plays through
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "16000", "-"], input=b"".join(pieces), capture_output=True)
        seconds = len(out.stdout) / 32000
        assert seconds > 2 * (len(pieces) - 1) - 1, (seg, seconds, len(pieces))
    assert page.evaluate("new Promise((ok) => { const r = indexedDB.open('netie-meetings'); r.onsuccess = () => { const q = r.result.transaction('chunks').objectStore('chunks').count(); q.onsuccess = () => ok(q.result); }; })") == 0


def test_minutes_tasks_and_hearing_a_line(seen: Any) -> None:
    page = seen
    go(page, "meetings", ".mt-rec")
    page.click("text=Paste a transcript")
    page.fill("#coBox input[name=title]", "Shop launch with Harbour Cafe")
    page.fill("#coBox textarea", "[00:00] Jian: We agreed to move the launch to the new shop.\n[00:03] Speaker 2: I will send the price list on Friday.\n[00:07] Jian: Mei, please call the printer.")
    page.click("#coBox .btn--main")
    page.wait_for_selector("text=Make them all tasks", timeout=20_000)
    shot(page, "5-minutes")
    page.click("text=Make it a task >> nth=0")
    page.wait_for_selector('#page [data-todo] a.ln')
    assert page.locator("text=Make it a task").count() == 2
    page.click("text=Make them all tasks")
    page.locator("#page [data-todo] a.ln").nth(2).wait_for()
    page.click("text=See the words >> nth=0")
    page.wait_for_selector(".mt-line.is-on")
    page.locator(".mt-lines").scroll_into_view_if_needed()
    shot(page, "6-transcript")
    go(page, "meetings", ".mt-list")
    page.wait_for_timeout(900)  # the change of page is animated; wait before the picture
    shot(page, "7-list")


def test_today_three_steps_and_the_look_back(seen: Any) -> None:
    page = seen
    make = lambda title, **more: page.app.owner.post("/crew/company/tasks", json={"title": title, "owner": "me", **more}).json()  # noqa: E731
    from CortexOS.crew import day

    on = day.today().isoformat()
    first = make("Send the price list", due_on=on)
    make("Call the printer", due_on="2020-01-06")
    make("Order the sign", due_on=on, blocked_by=[first["id"]])
    make("Plan the opening day with the whole team and agree who does what")
    go(page, "tasks?view=today", ".dy-list")
    for _ in range(2):
        n = page.locator(".dy-three .dy-row").count()
        page.click("text=Pick for today >> nth=0")
        page.locator(".dy-three .dy-row").nth(n).wait_for()
    page.wait_for_timeout(700)  # a menu closes when the page under it still moves
    page.click(".dy-three .more >> nth=0")
    page.click("text=Break into steps")
    for words in ("Find the list", "Check the prices"):
        page.fill("#coBox .input", words)
        page.press("#coBox .input", "Enter")
        page.wait_for_selector(f".dy-steps >> text={words}")
    page.check(".dy-steps input >> nth=0")
    page.wait_for_selector("text=1 of 2")
    shot(page, "8-steps")
    page.click("#coBox .btn--main")
    page.wait_for_selector("text=1 of 2 steps")
    shot(page, "9-today")
    page.click("text=Look back at today")
    page.click("text=Move the rest to tomorrow")
    page.wait_for_selector("text=moved to tomorrow")
    moved = lambda: [t["due_on"] for t in page.app.owner.get("/crew/company/tasks?limit=50").json()["items"] if t["title"] == "Call the printer"]  # noqa: E731
    assert moved() != ["2020-01-06"]
    page.wait_for_timeout(600)  # the page is drawn once more as the packed reads come in; this is only for the picture
    page.locator(".dy-review").scroll_into_view_if_needed()
    shot(page, "10-review")
    page.click("#said button")  # Undo
    page.wait_for_selector("text=Put back as it was")
    assert moved() == ["2020-01-06"]
