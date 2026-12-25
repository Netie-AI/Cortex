"""One line for all that a tab listens to: who hears what on it, and that three tabs over plain http live side by side.

The rights are tried over the real server with people who are signed in. The tabs are real ones in one browser (playwright), which keeps six
connections to one address, and a wire of our own between them and the server that can be cut.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.crew_chat_fake import Chats
from tests.crew_joined import Joined
from tests.crew_netie_fake import SGT, World
from tests.test_crew_shell import browser  # noqa: F401  the same headless Chrome

JOBS, TRAIL = "/crew/jobs/events", "/crew/trail/events"


class Ear:
    """The line of one tab, read in a thread until it ends."""

    def __init__(self, base: str, who: httpx.Client, *streams: str) -> None:
        self.said: list[list[Any]] = []
        self.id, self.beats, self.status = "", 0, 0
        self.wire: Any = None
        self.over = threading.Event()
        self.http = httpx.Client(base_url=base, timeout=None, trust_env=False, headers=who.headers, cookies=who.cookies)
        threading.Thread(target=self._read, args=(streams,), daemon=True).start()
        self.until(lambda: self.id or self.over.is_set())

    def _read(self, streams: tuple[str, ...]) -> None:
        name = ""
        try:
            with self.http.stream("GET", "/crew/bells", params=[("p", s) for s in streams]) as got:
                self.status, self.wire = got.status_code, got.extensions["network_stream"].get_extra_info("socket")
                for line in got.iter_lines():
                    if line.startswith("event: "):
                        name = line[7:]
                    elif line.startswith("data: "):
                        if name == "hello":
                            self.id = line[6:]
                        elif name == "beat":
                            self.beats += 1
                        else:
                            self.said.append(json.loads(line[6:]))
                    elif not line:
                        name = ""
        except (httpx.HTTPError, httpx.StreamError, OSError):
            pass
        self.over.set()

    @staticmethod
    def until(true: Callable[[], Any], seconds: float = 10) -> Any:
        end = time.monotonic() + seconds
        while not (got := true()):
            assert time.monotonic() < end, "it did not come"
            time.sleep(0.01)
        return got

    def state(self, stream: str) -> int | None:
        """200: it is there. Any other number: refused, or 0 for ended. None: nothing was said of it yet."""
        return next((s[1] for s in reversed(self.said) if s[0] == stream and len(s) == 2), None)

    def heard(self, stream: str) -> list[tuple[str, Any]]:
        return [(s[1], json.loads(s[2])) for s in self.said if s[0] == stream and len(s) == 3]

    def close(self) -> None:
        """As a tab that is shut: the server sees the end of the connection."""
        if self.wire and not self.over.is_set():
            self.wire.shutdown(socket.SHUT_RDWR)
        self.http.close()


class Town:
    def __init__(self, folder: Path, patch: Any) -> None:
        self.app = Joined(folder, patch)
        self.base, self.crew = self.app.base, self.app.crew
        self.owner, self.ben, self.ann, self.vic = self.app.owner, self.app.ben, self.app.ann, self.app.vic
        self.bot = str(self.owner.post("/crew/bots", json={"name": "Sales", "job": "Sells."}).json()["id"])
        self.chat = f"/crew/spaces/{self.bot}/events"
        self.ears: list[Ear] = []

    def ear(self, who: httpx.Client, *streams: str) -> Ear:
        made = Ear(self.base, who, *streams)
        self.ears.append(made)
        Ear.until(lambda: made.over.is_set() or all(made.state(s) is not None for s in streams))
        return made

    def tell(self, space: str, name: str, data: dict[str, Any]) -> None:
        """What a helper at work does: it says it on the bus, in the loop of the server."""
        self.app.server.servers[0].get_loop().call_soon_threadsafe(self.crew.bus.emit, space, name, data)

    def put(self, who: httpx.Client, line: str, streams: Any, **more: Any) -> int:
        return int(who.put(f"/crew/bells/{line}", json={"p": streams}, **more).status_code)


@pytest.fixture(scope="module")
def town(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Town]:
    patch = pytest.MonkeyPatch()
    made = Town(tmp_path_factory.mktemp("bells"), patch)
    yield made
    for ear in made.ears:
        ear.close()
    made.app.close()
    patch.undo()


# -- what comes down the line, and for whom -------------------------------------------------------------------------


def test_one_line_carries_the_streams_of_a_page_word_for_word(town: Town) -> None:
    ear = town.ear(town.ben, town.chat, JOBS, TRAIL)
    assert [ear.state(s) for s in (town.chat, JOBS, TRAIL)] == [200, 200, 200]
    words = {"message": {"id": "m1", "content": "Two lines\n\nand \u91c7\u8d2d \"quotes\""}}
    town.tell(town.bot, "message", words)
    town.tell(town.bot, "delta", {"text": "one "})
    town.tell(town.bot, "delta", {"text": "two"})
    ear.until(lambda: len(ear.heard(town.chat)) == 3)
    assert ear.heard(town.chat) == [("message", words), ("delta", {"text": "one "}), ("delta", {"text": "two"})]
    assert ear.heard(JOBS) == []


def test_what_is_wanted_anew_comes_in_and_what_is_not_is_let_go(town: Town) -> None:
    other = str(town.owner.post("/crew/bots", json={"name": "Stock", "job": "Counts."}).json()["id"])
    ear, count = town.ear(town.ben, town.chat, JOBS), town.crew.bus.subscriber_count
    had = count(town.bot)
    assert town.put(town.ben, ear.id, [f"/crew/spaces/{other}/events", JOBS]) == 204
    ear.until(lambda: ear.state(f"/crew/spaces/{other}/events") == 200)
    ear.until(lambda: count(town.bot) == had - 1)  # the server does not go on writing for nobody
    town.tell(town.bot, "message", {"message": {"id": "old"}})
    town.tell(other, "message", {"message": {"id": "new"}})
    ear.until(lambda: ear.heard(f"/crew/spaces/{other}/events"))
    assert ear.heard(town.chat) == [] and len([s for s in ear.said if s[0] == JOBS]) == 1  # and what stays was not asked for again
    ear.close()
    ear.until(lambda: count(other) == 0)


def test_who_read_the_chat_before_the_line_stood_is_told_that_something_is_newer(town: Town) -> None:
    seq = town.crew.store.max_seq(town.bot)
    quiet = town.ear(town.ben, f"{town.chat}?since={seq}")
    town.crew.store.add_message(town.bot, "assistant", "It came while the page was reading.")
    late = town.ear(town.ben, f"{town.chat}?since={seq}")
    late.until(lambda: late.heard(f"{town.chat}?since={seq}"))
    assert late.heard(f"{town.chat}?since={seq}") == [("resync", {})] and quiet.heard(f"{town.chat}?since={seq}") == []


def test_the_bell_of_everything_is_not_a_chat(town: Town) -> None:
    """Jobs and the trail ring for whoever may hear it, on addresses of their own. As the id of a chat both were open to everybody who
    signed in: whose job it is, where it stands and when, also of a private one."""
    names = [f"/crew/spaces/{n}/events" for n in ("jobs:all", "trail:all", "jobs%3Aall", "nobody")]
    ear = town.ear(town.vic, *names, town.chat)
    assert [ear.state(n) for n in (*names, town.chat)] == [404, 404, 404, 404, 200]


def test_a_stream_that_is_refused_says_so_for_itself_and_the_others_go_on(town: Town) -> None:
    thread = town.app.private(town.ben)
    private = f"/crew/spaces/{thread}/events"
    assert town.ann.get(f"/crew/spaces/{thread}/messages").status_code == 404
    ear, own = town.ear(town.ann, private, "/crew/nothing/events", "/crew/calendar/events", town.chat), town.ear(town.ben, private)
    assert [ear.state(s) for s in (private, "/crew/nothing/events", "/crew/calendar/events", town.chat)] == [404, 403, 405, 200]
    assert own.state(private) == 200
    town.tell(thread, "message", {"message": {"content": "Only for Netie"}})
    town.tell(town.bot, "message", {"message": {"content": "For all"}})
    own.until(lambda: own.heard(private))
    ear.until(lambda: ear.heard(town.chat))
    assert "Only for Netie" not in json.dumps(ear.said) and not ear.over.is_set()
    # and it is not let in by asking for it later
    assert town.put(town.ann, ear.id, [private, town.chat]) == 204
    ear.until(lambda: len([s for s in ear.said if s[0] == private]) == 2)
    assert ear.state(private) == 404


def test_a_job_that_is_somebody_elses_does_not_ring(town: Town) -> None:
    from CortexOS.crew import jobs

    ben = str(town.ben.get("/crew/signin/me").json()["person"]["id"])
    hers, his = town.ear(town.ann, JOBS), town.ear(town.ben, JOBS)
    town.tell(jobs.CHANNEL, "job", {"id": "private1", "state": "plan", "to": ben, "company": ""})
    town.tell(jobs.CHANNEL, "job", {"id": "common1", "state": "plan", "to": "", "company": ""})
    his.until(lambda: len(his.heard(JOBS)) == 2)
    hers.until(lambda: hers.heard(JOBS))
    assert [d["id"] for _, d in his.heard(JOBS)] == ["private1", "common1"] and [d["id"] for _, d in hers.heard(JOBS)] == ["common1"]


def test_who_only_reads_listens_too_and_may_say_to_what(town: Town) -> None:
    ear = town.ear(town.vic, town.chat)
    assert ear.state(town.chat) == 200 and town.put(town.vic, ear.id, [town.chat, JOBS]) == 204
    ear.until(lambda: ear.state(JOBS) == 200)
    assert town.vic.put(f"/crew/bots/{town.bot}/mark", json={"pinned": True}).status_code == 403  # and nothing else


def test_nobody_hangs_a_stream_on_the_line_of_somebody_else(town: Town) -> None:
    ear, stranger = town.ear(town.ben, town.chat), town.app.client()
    assert town.put(town.ann, ear.id, [JOBS]) == 404 and town.put(town.owner, ear.id, [JOBS]) == 404 and town.put(town.ben, "x" * 24, [JOBS]) == 404
    assert town.put(stranger, ear.id, [JOBS]) == 401 and stranger.get("/crew/bells", params={"p": JOBS}).status_code == 401
    evil = {"origin": "https://evil.example", "sec-fetch-site": "cross-site"}
    assert town.put(town.ben, ear.id, [JOBS], headers=evil) == 403
    town.tell(town.bot, "message", {"message": {"id": "still"}})
    ear.until(lambda: ear.heard(town.chat))
    assert ear.state(JOBS) is None


def test_one_call_names_at_most_twelve_and_only_streams_of_this_app(town: Town) -> None:
    from CortexOS.crew import bells

    many = [f"/crew/spaces/{n}/events" for n in range(bells.MOST + 1)]
    ear = town.ear(town.ben, town.chat)
    got = town.ben.get("/crew/bells", params=[("p", s) for s in many])
    assert got.status_code == 422 and "at most 12" in got.json()["detail"] and town.put(town.ben, ear.id, many) == 422
    for bad in ("https://evil.example/crew/x/events", "//evil.example/events", "/crew/bots", "/crew/bells", "/apps/x/events", "/crew/x/events#y", "/crew/x/events\nx: y"):
        assert town.ben.get("/crew/bells", params={"p": bad}).status_code == 422, bad
        assert town.put(town.ben, ear.id, [bad]) == 422, bad
    assert town.put(town.ben, ear.id, "no list") == 422 and town.put(town.ben, ear.id, [1, None]) == 422 and town.put(town.ben, ear.id, []) == 422
    assert town.ben.get("/crew/bells").status_code == 422
    assert town.ben.put(f"/crew/bells/{ear.id}", content=b"not json").status_code == 422
    assert ear.state(town.chat) == 200 and not ear.over.is_set()


@pytest.mark.parametrize("way", ["signed out", "taken off"])
def test_a_line_ends_within_one_beat_when_its_person_is_gone(town: Town, monkeypatch: pytest.MonkeyPatch, way: str) -> None:
    from CortexOS.crew import bells

    assert bells.BEAT_S == 20
    monkeypatch.setattr(bells, "BEAT_S", 0.4)
    cal = town.app.join("member", "Cal Member" if way == "signed out" else "Dan Member")
    ear = town.ear(cal, town.chat, JOBS)
    ear.until(lambda: ear.beats >= 2)
    if way == "signed out":
        assert cal.post("/crew/signin/out").status_code < 300
    else:
        who = cal.get("/crew/signin/me").json()["person"]["id"]
        assert town.owner.delete(f"/crew/signin/people/{who}").status_code < 300
    town.tell(town.bot, "message", {"message": {"content": "after they left"}})
    assert ear.over.wait(3), "the line went on"
    assert "after they left" not in json.dumps(ear.said)
    town.app.until(lambda: town.put(cal, ear.id, [JOBS]) == 401, 3)


def test_without_money_the_line_is_there_and_what_is_closed_stays_closed(town: Town) -> None:
    dee = town.app.join("member", "Dee Nomoney")
    who = dee.get("/crew/signin/me").json()["person"]["id"]
    assert town.owner.patch(f"/crew/signin/people/{who}", json={"money": False}).status_code == 200
    ear = town.ear(dee, town.chat, JOBS)
    assert ear.id and [ear.state(town.chat), ear.state(JOBS)] == [403, 403]
    town.tell(town.bot, "message", {"message": {"content": "RM 38,200 is late"}})
    assert town.put(dee, ear.id, [town.chat]) == 204
    time.sleep(0.3)
    assert "38,200" not in json.dumps(ear.said)


# -- in the browser ----------------------------------------------------------------------------------------------------


class Wire:
    """Between the browser and the server: it carries bytes, and it can be cut."""

    def __init__(self, to: int) -> None:
        self.to, self.on, self.knocks, self.open = to, True, 0, set[socket.socket]()
        self.door = socket.create_server(("127.0.0.1", 0))
        self.port = int(self.door.getsockname()[1])
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                near, _ = self.door.accept()
            except OSError:
                return
            self.knocks += 1
            if not self.on:
                near.close()
                continue
            far = socket.create_connection(("127.0.0.1", self.to))
            self.open |= {near, far}
            for a, b in ((near, far), (far, near)):
                threading.Thread(target=self._carry, args=(a, b), daemon=True).start()

    def _carry(self, a: socket.socket, b: socket.socket) -> None:
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            self._drop(s)

    def _drop(self, s: socket.socket) -> None:
        self.open.discard(s)
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        s.close()

    def cut(self) -> None:
        self.on = False
        for s in list(self.open):
            self._drop(s)


class Office(Chats):
    wire: Any = None
    base = ""


@pytest.fixture(scope="module")
def office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Office]:
    uvicorn = pytest.importorskip("uvicorn")
    patch = pytest.MonkeyPatch()
    patch.setenv("CREW_SIGNIN", "0")
    w = World(tmp_path_factory.mktemp("tabs") / "data")
    server = uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=0, log_level="error", timeout_graceful_shutdown=1))
    run = threading.Thread(target=server.run, daemon=True)
    run.start()
    while not server.started:
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    w.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False)
    w.clock.at = datetime.now(SGT)
    made = Office(w)
    made.wire = Wire(port)
    made.base = f"http://127.0.0.1:{made.wire.port}"
    for name in ("Sales", "Stock"):
        made.helper(name, "Answers.")
        made.say(name, "Good morning", "Good morning to you.")
    yield made
    server.should_exit = True
    run.join(10)
    made.wire.door.close()
    w.close()
    patch.undo()


@pytest.fixture()
def tabs(browser: Any, office: Office) -> Iterator[Callable[..., Any]]:  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion="reduce", service_workers="block")
    faults: list[str] = []

    def tab(name: str) -> Any:
        page = ctx.new_page()
        page.on("pageerror", lambda e: faults.append(str(e)))
        page.asked = []
        page.on("request", lambda r: page.asked.append(f"{r.method} {r.url.partition('/crew')[2]}") if "/crew/" in r.url else None)
        page.set_default_timeout(20000)
        page.goto(f"{office.base}/app#/today")  # through Home, as a person comes in
        page.wait_for_selector("#page .page--today")
        page.evaluate("(id) => Co.go('messages/' + id)", office.ids[name])
        page.wait_for_selector(".ms-said")
        return page

    yield tab
    ctx.close()
    assert faults == []


READ = "async () => { const t = performance.now(); return await Promise.race([fetch('/crew/bots/status', { cache: 'no-store' }).then((r) => r.ok && performance.now() - t), new Promise((k) => setTimeout(() => k(9999), 9000))]); }"
HIDE = "(on) => { Object.defineProperty(document, 'hidden', { value: on, configurable: true }); Object.defineProperty(document, 'visibilityState', { value: on ? 'hidden' : 'visible', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"


def test_three_tabs_over_plain_http_live_side_by_side(tabs: Any, office: Office) -> None:
    three = [tabs("Sales"), tabs("Sales"), tabs("Sales")]
    for page in three:
        took = min(page.evaluate(READ) for _ in range(3))
        assert took < 2000, f"a read waited {took:.0f} ms"
    office.model.scripts["Sales"] = ["Heard you."]
    three[0].fill(".ms-write textarea", "Is anybody there?")
    three[0].press(".ms-write textarea", "Enter")
    for page in three:
        page.wait_for_selector(".ms-you >> text=Is anybody there?")
        page.wait_for_selector(".ms-said >> text=Heard you.")
    for page in three:
        lines = [a for a in page.asked if a.startswith("GET /bells?")]
        assert len(lines) == 1 and not [a for a in page.asked if a.startswith("GET") and "/events" in a and "/bells?" not in a], page.asked


def test_a_tab_that_nobody_sees_has_no_line_and_reads_once_when_it_is_seen_again(tabs: Any, office: Office) -> None:
    page, count = tabs("Stock"), office.w.crew.bus.subscriber_count
    space = office.ids["Stock"]
    office.until(lambda: count(space) == 1)
    page.wait_for_timeout(800)
    page.evaluate(HIDE, True)
    office.until(lambda: count(space) == 0)
    page.asked.clear()
    office.say("Stock", "While you were away", "The truck came.")
    page.wait_for_timeout(700)
    assert not [a for a in page.asked if "/bells" in a or "chat" in a or "/netie" in a or "/jobs" in a], page.asked
    assert page.locator("text=The truck came.").count() == 0
    page.evaluate(HIDE, False)
    page.wait_for_selector(".ms-said >> text=The truck came.")
    page.wait_for_timeout(1200)
    reads = [a for a in page.asked if f"/bots/{space}/chat" in a or ("/pack?" in a and f"{space}%2Fchat" in a)]
    assert len(reads) == 1, page.asked
    assert "The truck came." in page.evaluate("document.querySelector('.ms-new').nextElementSibling.innerText")  # and a line where the new begins


def test_a_line_that_broke_comes_back_later_and_later_and_every_part_reads_again(tabs: Any, office: Office) -> None:
    page = tabs("Sales")
    page.wait_for_timeout(500)
    office.wire.cut()
    page.wait_for_function("() => document.body.classList.contains('no-line')")
    assert page.is_visible(".say-cut")
    page.asked.clear()
    page.wait_for_timeout(5000)
    tries = [a for a in page.asked if a.startswith("GET /bells?")]
    assert 1 <= len(tries) <= 3, tries  # after 1, 2 and 4 seconds, not again and again
    office.say("Sales", "Said while the line was gone", "And answered.")
    office.wire.on = True
    page.wait_for_selector(".ms-said >> text=And answered.")
    page.wait_for_function("() => !document.body.classList.contains('no-line')")
    assert not page.is_visible(".say-cut")
