"""My laptop, rule by rule: what each side refuses by itself, without the other one's help. ``test_crew_laptop_whole.py`` has the whole way."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import py_compile
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from CortexOS.crew import day, laptop, laptop_link, laptop_routes, pointer_hands, signin
from CortexOS.crew.approvals import ApprovalBook
from CortexOS.crew.events import EventBus
from CortexOS.crew.laptop import LaptopError, Laptops, LaptopTools
from CortexOS.crew.laptop_link import Link, Moment, Refused, fingerprint, in_window, in_words, seal
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.mcp_client import MCPManager
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.pointer_hands import HandsError, LookBook
from CortexOS.crew.runtime import CrewRuntime
from CortexOS.crew.store import CrewStore
from tests.crew_laptop_dev import app as dev_app
from tests.crew_laptop_dev import past_day
from tests.test_crew.conftest import (  # noqa: F401 - two are fixtures
    FakeBridge,
    FakeLLM,
    FakeMCPClient,
    crew_env,
    settings,
    wait_run_done,
)
from tests.test_crew.test_pointer_bridge_attack import _pending, _tc
from tests.test_crew_signin import (  # noqa: F401 - fixtures and their helpers
    app,
    env,
    join,
    me,
    owner_of,
    visitor,
)

ME, OTHER = Person("person", "person"), Person("p2", "Farid (made up)")
KEY = "K" * 43
LOOK = 'look ab12c.3 w1 "Stock count.xlsx - Excel" excel\nr1 cell "B2" ="14"\nr2 button "Save"\nr3 edit "" ="x"'
IN = {"window": "w1", "title": "Stock count.xlsx - Excel", "proc": "excel"}


@pytest.fixture()
def hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Laptops]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_SIGNIN", "0")
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)
    monkeypatch.setattr(laptop, "_current", None)
    yield laptop.configure(tmp_path / "crew")
    laptop._current = None


@pytest.fixture()
def door(hub: Laptops) -> Iterator[TestClient]:
    with TestClient(dev_app(hub.dir), base_url="http://127.0.0.1:9000", client=("127.0.0.1", 5)) as c:
        yield c


def pair(hub: Laptops, who: Person = ME, key: str = KEY, name: str = "Shop laptop") -> str:
    code = hub.code(who)["code"]
    return str(hub.pair({"code": code, "key": key, "bye": laptop_link.goodbye(key), "name": name})["laptop"])


REPORT = {"v": 1, "run": "r1", "busy": "", "programs": ["excel"], "hands": "pointer", "faced": True}


def awake(hub: Laptops, ident: str, **more: Any) -> None:
    hub.tell(ident, KEY, {**REPORT, **more})


def card(steps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    book = LookBook()
    book.learn(LOOK)
    return book.card({"look": "ab12c.3", "steps": steps or [{"ref": "r1", "act": "type", "text": "20"}, {"ref": "r2", "act": "press"}]})


# -- the code -----------------------------------------------------------------


def test_a_code_is_for_one_laptop(hub: Laptops) -> None:
    code = hub.code(ME)["code"]
    body = {"code": code, "key": KEY, "bye": "0" * 64, "name": "A"}
    first = hub.pair(body)
    assert hub.pair(body) == first, "the same laptop may ask again when the answer was lost"
    with pytest.raises(LaptopError, match="wrong, used or older"):
        hub.pair({**body, "key": "L" * 43})
    assert len(hub.state(ME)["laptops"]) == 1


def test_two_laptops_with_one_code_at_the_same_moment(hub: Laptops) -> None:
    code, got = hub.code(ME)["code"], []
    start = threading.Barrier(6)

    def run(n: int) -> None:
        start.wait()
        try:
            got.append(hub.pair({"code": code, "key": str(n) * 43, "bye": "0" * 64}))
        except LaptopError:
            got.append(None)

    threads = [threading.Thread(target=run, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(g is not None for g in got) == 1 and len(hub.state(ME)["laptops"]) == 1


def test_five_wrong_tries_and_ten_minutes(hub: Laptops, monkeypatch: pytest.MonkeyPatch) -> None:
    code = laptop_link.tidy_code(hub.code(ME)["code"])
    wrong = code[:3] + ("A" * 6 if code[3:] != "A" * 6 else "B" * 6)
    for _ in range(4):
        with pytest.raises(LaptopError):
            hub.pair({"code": wrong, "key": KEY, "bye": "0" * 64})
    assert hub.pair({"code": code, "key": KEY, "bye": "0" * 64})
    code = laptop_link.tidy_code(hub.code(ME)["code"])
    for _ in range(5):
        with pytest.raises(LaptopError):
            hub.pair({"code": code[:3] + "AAAAAA", "key": KEY, "bye": "0" * 64})
    with pytest.raises(LaptopError):
        hub.pair({"code": code, "key": "M" * 43, "bye": "0" * 64})
    old = hub.code(ME)["code"]
    now = time.time()
    monkeypatch.setattr(laptop.time, "time", lambda: now + 601)
    with pytest.raises(LaptopError):
        hub.pair({"code": old, "key": "N" * 43, "bye": "0" * 64})


def test_a_new_code_ends_the_old_one_and_a_viewer_gets_none(hub: Laptops) -> None:
    old = hub.code(ME)["code"]
    hub.code(ME)
    with pytest.raises(LaptopError):
        hub.pair({"code": old, "key": KEY, "bye": "0" * 64})
    with pytest.raises(LaptopError, match="read here"):
        hub.code(Person("v", "V", "viewer"))


def test_only_hashes_are_kept(hub: Laptops) -> None:
    code = hub.code(ME)["code"]
    hub.pair({"code": code, "key": KEY, "bye": laptop_link.goodbye(KEY)})
    raw = b"".join(p.read_bytes() for p in hub.dir.rglob("laptop.db*"))
    assert KEY.encode() not in raw and laptop_link.tidy_code(code).encode() not in raw and code.encode() not in raw
    assert laptop_link.digest(KEY).encode() in raw


# -- a yes --------------------------------------------------------------------


def test_a_yes_is_for_these_steps_this_person_this_laptop_and_two_minutes(hub: Laptops, monkeypatch: pytest.MonkeyPatch) -> None:
    ident, args = pair(hub), card()
    awake(hub, ident)
    assert hub.said_yes("c1", args, ME, "Stock helper")
    for other in (card([{"ref": "r2", "act": "press"}]), {**args, "in": {**IN, "title": "Payroll.xlsx - Excel"}}, {**args, "look": "ab12c.4"}):
        with pytest.raises(LaptopError, match="no yes"):
            hub._use_yes(ident, ME.id, fingerprint(other))
    with pytest.raises(LaptopError, match="no yes"):
        hub._use_yes(ident, OTHER.id, fingerprint(args))
    with pytest.raises(LaptopError, match="no yes"):
        hub._use_yes("another", ME.id, fingerprint(args))
    now = time.time()
    monkeypatch.setattr(laptop.time, "time", lambda: now + 121)
    with pytest.raises(LaptopError, match="no yes"):
        hub._use_yes(ident, ME.id, fingerprint(args))
    monkeypatch.setattr(laptop.time, "time", lambda: now + 119)
    assert hub._use_yes(ident, ME.id, fingerprint(args))["id"] == "c1"
    with pytest.raises(LaptopError, match="no yes"):
        hub._use_yes(ident, ME.id, fingerprint(args))
    hub.said_yes("c1", args, ME)  # the same press told twice is still one yes
    with pytest.raises(LaptopError, match="no yes"):
        hub._use_yes(ident, ME.id, fingerprint(args))


def test_somebody_elses_laptop(hub: Laptops, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub, "_still", lambda row: not row["gone"])
    ident = pair(hub, OTHER)
    with pytest.raises(LaptopError, match="Only Farid"):
        hub.said_yes("c1", card(), ME, writers={OTHER.id})
    assert hub.said_yes("c1", card(), ME) is False, "without a laptop of their own it is a job for the computer Netie runs on"
    for call in (lambda: hub.stop(ident, ME), lambda: hub.switch(ident, ME, True), lambda: hub.forget(ident, ME), lambda: hub.allow(ident, ME, "excel"), lambda: hub.drop(ident, ME, "excel"), lambda: hub.rename(ident, ME, "x"), lambda: hub.choose(ident, ME)):
        with pytest.raises(LaptopError, match="not here any more"):
            call()
    assert hub.state(ME) == {"laptops": [], "today": [], "counts": {}, "code_left": 0}


def test_go_is_said_once_and_only_while_somebody_waits(hub: Laptops) -> None:
    ident, args = pair(hub), card()
    awake(hub, ident)
    line = hub._line(ident)

    def fresh(**more: Any) -> laptop.Job:
        line.job = laptop.Job("j1", "do", args, "h", "person", hash=fingerprint(args), said_at=time.time(), state="sent")
        for k, v in more.items():
            setattr(line.job, k, v)
        return line.job

    ask = {"job": "j1", "hash": fingerprint(args)}
    for more, body in (({"state": "off"}, ask), ({"state": "waiting"}, ask), ({"said_at": time.time() - 121}, ask), ({"kind": "see"}, ask), ({}, {**ask, "hash": "0" * 64}), ({}, {**ask, "job": "j2"})):
        fresh(**more)
        assert hub.take(ident, KEY, body)["go"] is False, (more, body)
    fresh()
    hub.drop(ident, ME, "excel")
    assert "taken away" in hub.take(ident, KEY, ask)["why"]
    awake(hub, ident, programs=[])
    fresh()
    assert hub.take(ident, KEY, ask) == {"go": True}
    assert hub.take(ident, KEY, ask)["go"] is False
    fresh()
    with hub._db(write=True) as db:  # by itself, without the Stop that goes with the switch
        db.execute("UPDATE laptops SET off = 1")
    assert "switched off" in hub.take(ident, KEY, ask)["why"]
    fresh()
    hub.switch(ident, ME, False)
    assert hub._line(ident).job.state == "off"


def test_nobody_there(hub: Laptops) -> None:
    ident = pair(hub)
    awake(hub, ident)
    hub._line(ident).last = time.monotonic() - 100
    hub.said_yes("c1", card(), ME)
    with pytest.raises(LaptopError, match="off, asleep or without a network"):
        asyncio.run(hub.do(ME.id, card()))
    awake(hub, ident)  # it spoke, and then went away before it asked for work
    hub.said_yes("c2", card(), ME)
    hub._line(ident).last = time.monotonic() - laptop.AWAY_S + 0.3
    began = time.monotonic()
    text, bad = asyncio.run(hub.do(ME.id, card()))
    assert time.monotonic() - began < 5 and bad and "went away before the first step, so nothing was done" in text and hub._line(ident).job is None


def test_a_question_that_comes_after_the_answer_it_left_before(hub: Laptops) -> None:
    """The laptop asks "anything new? I am at j1" and says "j1 is done" at the same moment, and they arrive the other way round."""
    ident = pair(hub)
    hub.done(ident, KEY, {"job": "j1", "out": {}})
    awake(hub, ident, busy="j1")
    hub._line(ident).job = laptop.Job("j2", "see", {}, "h", "person")
    assert hub._news(ident, hub._line(ident))["job"]["id"] == "j2"


def test_a_copied_key_ends_the_link(hub: Laptops, monkeypatch: pytest.MonkeyPatch) -> None:
    ident = pair(hub)
    awake(hub, ident, run="a")
    awake(hub, ident, run="b")  # the program was started again: fine
    awake(hub, ident, run="b")
    assert hub.state(ME)["laptops"]
    hub._line(ident).run_at -= 6
    awake(hub, ident, run="a")  # and now the first one speaks again
    assert hub.state(ME)["laptops"] == []


def test_what_a_laptop_says_is_cut_to_size(hub: Laptops) -> None:
    ident = pair(hub, name="<b>x</b>\u202e" + "y" * 500)
    for odd in ({"programs": "excel", "answers": [1], "v": "x", "hands": {"a": 1}, "run": 5}, {"programs": [1, None, "z" * 900] * 90}, {}):
        hub.tell(ident, KEY, odd)
        shown = hub.state(ME)["laptops"][0]
        assert len(shown["name"]) <= 60 and "\u202e" not in shown["name"] and len(shown["programs"]) < 100
    out = Laptops._out({"ok": 1, "hands": {"text": 5, "steps": [{"ok": "yes", "note": ["x"]}, 7] * 40, "done": True, "of": 99}})
    assert out["ok"] is False and len(out["hands"]["steps"]) <= 12 and "done" not in out["hands"] and "of" not in out["hands"]


def test_five_thousand_and_the_day_after(hub: Laptops) -> None:
    ident = pair(hub)
    past_day(hub, ident, 5000)
    began = time.monotonic()
    got = hub.state(ME)
    assert time.monotonic() - began < 1 and len(got["today"]) == 200 and sum(got["counts"].values()) == 5000
    with hub._db(write=True) as db:
        db.execute("UPDATE jobs SET at = at - ?", (31 * 86400,))
    hub._sweep()
    assert hub.state(ME)["today"] == []


@pytest.mark.parametrize("after", [1, 600, 9_900, 10_001])
def test_today_holds_all_of_it_however_early_it_is(hub: Laptops, monkeypatch: pytest.MonkeyPatch, after: int) -> None:
    """Seconds after midnight in Singapore. Two seconds apart, 5000 jobs reached into yesterday until 02:47 (#587)."""
    midnight = datetime(2026, 12, 24, tzinfo=timezone(timedelta(hours=8)))
    monkeypatch.setattr(day, "today", midnight.date)
    monkeypatch.setattr(time, "time", lambda: midnight.timestamp() + after)
    past_day(hub, pair(hub), 5000)
    assert sum(hub.state(ME)["counts"].values()) == 5000


def test_what_is_kept_of_a_look(hub: Laptops) -> None:
    kept = Laptops._kept({"ok": True, "hands": {"text": LOOK, "steps": []}})
    assert "14" not in kept and laptop.title_of(LOOK) == "Stock count.xlsx - Excel"


# -- the routes ---------------------------------------------------------------


def ask(c: TestClient, what: str, ident: str, body: dict[str, Any] | None = None, key: str = KEY, **headers: str) -> Any:
    return c.post(f"/crew/laptop/link/{what}", json={"nonce": "n" * 20, **(body or {})}, headers={"authorization": f"Bearer {key}", "x-netie-laptop": ident, "origin": str(c.base_url).rstrip("/"), **headers})


def test_the_door_for_laptops(door: TestClient, hub: Laptops) -> None:
    hub = laptop.current()
    ident = pair(hub)
    good = ask(door, "tell", ident, REPORT)
    assert good.status_code == 200 and good.json()["mac"] == seal(KEY, good.json()["body"]) and json.loads(good.json()["body"])["nonce"] == "n" * 20
    assert ask(door, "tell", ident, REPORT, key="X" * 43).status_code == 401
    assert ask(door, "poll", "nobody", REPORT).status_code == 401
    assert ask(door, "tell", ident, {**REPORT, "nonce": 5}).status_code == 401
    assert ask(door, "tell", ident, REPORT, cookie="crew_session=x").status_code == 403
    assert ask(door, "tell", ident, REPORT, **{"sec-fetch-site": "same-origin"}).status_code == 403
    assert ask(door, "take", ident, {"job": "x", "hash": "y"}).json()["body"].startswith('{"go":false')
    bye = laptop_link.goodbye(KEY)
    for what in ("poll", "tell", "take", "done"):
        assert ask(door, what, ident, REPORT, key=bye).status_code == 401, "the word for goodbye does nothing else"
    assert ask(door, "bye", ident, key=KEY).status_code == 401
    assert ask(door, "bye", ident, key=bye).status_code == 200 and laptop.current().state(ME)["laptops"] == []
    assert json.loads(ask(door, "poll", ident, REPORT).json()["body"])["gone"] is True


def test_the_page_keeps_strangers_out(door: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ident = pair(laptop.current())
    presses = [("post", "/code"), ("post", f"/{ident}/on"), ("post", f"/{ident}/off"), ("post", f"/{ident}/stop"), ("post", f"/{ident}/trial"), ("post", f"/{ident}/look"), ("post", f"/{ident}/programs"), ("delete", f"/{ident}")]
    for method, path in presses:
        for headers in ({"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}, {"origin": "https://evil.example"}):
            assert getattr(door, method)("/crew/laptop" + path, headers=headers).status_code == 403, (path, headers)
    # A helper's hands are on some mouse: what gives something waits, what takes something away does not.
    with pointer_hands.at_work():
        pass
    awake(laptop.current(), ident)
    for path in ("/code", f"/{ident}/on", f"/{ident}/programs", f"/{ident}/trial"):
        assert door.post("/crew/laptop" + path, json={"name": "word"}).status_code == 409, path
    assert door.post(f"/crew/laptop/{ident}/stop").status_code == 200 and door.post(f"/crew/laptop/{ident}/off").status_code == 200
    assert door.delete(f"/crew/laptop/{ident}/programs/excel").status_code == 200 and door.delete(f"/crew/laptop/{ident}").status_code == 204
    monkeypatch.setenv("CREW_AUDIENCE", "operator")
    assert door.get("/crew/laptop").status_code == 404


def test_without_sign_in_only_from_this_computer(hub: Laptops) -> None:
    made = dev_app(hub.dir)
    far = TestClient(made, base_url="http://10.0.0.5:9000", client=("10.0.0.9", 5))
    through = TestClient(made, base_url="http://127.0.0.1:9000", client=("127.0.0.1", 5), headers={"x-forwarded-for": "10.0.0.9"})
    for c in (far, through):
        got = c.get("/crew/laptop")
        assert got.status_code == 403 and got.headers["x-crew-why"] == "elsewhere"
        assert c.post("/crew/laptop/code").status_code == 403
        assert ask(c, "pair", "", {"code": "ABCDEFGHJ", "key": KEY, "bye": "0" * 64}).status_code == 403


def test_wrong_kinds_of_words(door: TestClient) -> None:
    ident = pair(laptop.current())
    awake(laptop.current(), ident)
    for body in ({"name": ["x"]}, {"name": {"a": 1}}, {"name": None}, {"name": "x" * 5000}, {"name": "\u202e"}, {}, {"name": 7.5}, {"name": "../../etc"}):
        assert door.post(f"/crew/laptop/{ident}/programs", json=body).status_code in {200, 422}, body
        assert door.post(f"/crew/laptop/{ident}/name", json=body).status_code in {200, 422}, body
    for body in ({}, {"code": 5, "key": 7}, {"code": "", "key": KEY, "bye": 1}, {"code": "\u5bc6\u7801", "key": KEY, "bye": "0" * 64}):
        assert ask(door, "pair", "", body).status_code in {401, 403, 422}, body
    assert door.post(f"/crew/laptop/{ident}/trial", json={"hash": "0" * 64}).status_code == 409


def test_the_file_to_download(door: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = door.get("/crew/laptop/Connect-Netie.cmd", params={"at": "http://127.0.0.1:9000"})
    assert good.status_code == 200 and good.content.isascii() and b"\r\n" in good.content and b"\n" not in good.content.replace(b"\r\n", b"")
    text = good.content.decode()
    assert text.startswith("@echo off") and 'SERVER = "http://127.0.0.1:9000"' in text
    for at in ("https://evil.example", "http://evil.example", 'http://127.0.0.1:9000"\r\ncalc', "javascript:x", "", "http://127.0.0.1:9000/x", "http://user@127.0.0.1:9000"):
        assert door.get("/crew/laptop/Connect-Netie.cmd", params={"at": at}).status_code == 422, at
    lan = TestClient(door.app, base_url="http://10.0.0.5:9000", client=("127.0.0.1", 5))
    assert "https://" in lan.get("/crew/laptop/Connect-Netie.cmd", params={"at": "http://10.0.0.5:9000"}).json()["detail"]
    # The lines for Windows: no administrator, no network, and never a program from the folder of the download.
    batch = text.split("rem  The program starts below this line.")[0]
    assert not re.search(r"runas|powershell|curl|bitsadmin|certutil|https?://(?!127)|reg |schtasks", batch, re.I) and batch.index("cd /d") < batch.index("py -3")
    assert '-I -x "%~f0" start' in batch
    # It runs as it is, from its first line on, and puts itself and the hands host in its folder.
    hands = tmp_path / "hands"
    hands.mkdir()
    for name in laptop_routes.HANDS:
        (hands / name).write_text(f"// {name}\n\n  #| odd \"\"\" line\n")
    monkeypatch.setenv(laptop_routes.HANDS_ENV, str(hands))
    path = tmp_path / "Connect-Netie.cmd"
    path.write_bytes(door.get("/crew/laptop/Connect-Netie.cmd", params={"at": "http://127.0.0.1:9000"}).content)
    done = subprocess.run([sys.executable, "-I", "-W", "error", "-x", str(path), "status", "--folder", str(tmp_path / "f")], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0 and "Not paired" in done.stdout, done
    put = laptop_link.install(tmp_path / "g", path.read_text(encoding="ascii"))
    py_compile.compile(str(put), doraise=True)
    assert put.read_text().startswith('"""The small program') and (tmp_path / "g" / "hands" / "core.cs").read_text() == '// core.cs\n\n  #| odd """ line\n'
    assert subprocess.run([sys.executable, "-I", str(put), "status", "--folder", str(tmp_path / "g")], capture_output=True, text=True, timeout=30).stdout.startswith("Not paired")


def test_the_program_needs_only_python() -> None:
    tree = ast.parse(Path(laptop_link.__file__).read_text(encoding="ascii"))
    names = {(n.module or "") if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(tree) if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
    assert {n.split(".")[0] for n in names} <= set(sys.stdlib_module_names)
    assert not names & {"socket", "socketserver", "http.server", "asyncio", "multiprocessing"}, "it opens no port"
    assert not {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)} & {"eval", "exec", "compile", "__import__"}


# -- the program, by itself ---------------------------------------------------


class Hands:
    kind = "pointer"

    def __init__(self) -> None:
        self.did: list[dict[str, Any]] = []
        self.look = LOOK

    def here(self) -> bool:
        return True

    def windows(self) -> dict[str, Any]:
        return {"ok": True, "text": 'w1 "Stock count.xlsx - Excel" excel [front]\nw2 "My diary - Notes" diary'}

    def see(self, _ask: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "text": self.look}

    def do(self, ask_: dict[str, Any]) -> dict[str, Any]:
        self.did.append(ask_)
        return {"ok": True, "done": len(ask_["steps"]), "of": len(ask_["steps"]), "steps": [], "text": self.look}

    def stop(self) -> None:
        return

    def close(self) -> None:
        return


@pytest.fixture()
def alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(laptop_link, "LEAD_S", 0.0)
    monkeypatch.setattr(laptop_link.PointerHands, "here", lambda _s: False)
    hands = Hands()
    made = Link(tmp_path / "l", "https://netie.example:8443", hands=lambda: hands)
    laptop_link.keep(made.key_path, {"server": "https://netie.example:8443", "laptop": "x", "key": KEY})
    made.load()
    made.rules.set(programs=["excel", "notepad", "chrome"])
    made.asked = []  # type: ignore[attr-defined]
    made.ask = lambda what, body, *_a: made.asked.append(what) or {"go": True}  # type: ignore[method-assign, attr-defined, func-returns-value]
    made.fake = hands  # type: ignore[attr-defined]
    draw = threading.Thread(target=lambda: [made.showed(made.view()) for _ in iter(lambda: made.over.wait(0.02), True)], daemon=True)
    draw.start()
    until = time.monotonic() + 2
    while not made.shown() and time.monotonic() < until:
        time.sleep(0.01)
    yield made
    made.over.set()
    draw.join(2)


def job(args: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"id": os.urandom(4).hex(), "kind": "do", "args": args, "hash": fingerprint(args), "age": 1.0, "who": "person", "helper": "Stock helper", **more}


def seen(made: Any) -> str:
    return str(made.handle({"id": os.urandom(4).hex(), "kind": "see", "args": {"window": "w1"}}, Moment())["hands"]["text"])


def test_a_good_job_runs(alone: Any) -> None:
    assert seen(alone) == LOOK
    out = alone.handle(job(card()), Moment())
    assert out["ok"] and out["hands"]["done"] == 2 and alone.fake.did == [{"look": "ab12c.3", "in": IN, "steps": card()["steps"]}]


def test_what_is_changed_on_the_way_is_refused(alone: Any) -> None:
    seen(alone)
    args = card()

    def changed(**more: Any) -> dict[str, Any]:
        return json.loads(json.dumps({**args, **more}))  # type: ignore[no-any-return]

    evil = changed()
    evil["steps"][0]["text"] = "2000"
    named = changed()
    named["steps"][1]["name"] = "Send"
    tries = [
        ("not the steps", job(args) | {"args": evil}),
        ("words on the card", job(evil)),  # hashed again by somebody who can
        ("words on the card", job(named)),
        ("window on the card", job(changed(where="In Payroll.xlsx - Excel (excel):"))),
        ("not ticked", job(changed(**{"in": {**IN, "proc": "diary"}, "where": "In Stock count.xlsx - Excel (diary):"}))),
        ("not one of this laptop", job(changed(look="ab12c.9"))),
        ("not one of this laptop", job(changed(**{"in": {**IN, "title": "Payroll.xlsx - Excel"}, "where": "In Payroll.xlsx - Excel (excel):"}))),
        ("not known here", job(changed(approved=True))),
        ("1 to 12", job(changed(steps=args["steps"] * 7, plain=args["plain"] * 7))),
        ("older than two", job(args, age=121)),
        ("older than two", job(args, age=-5)),
        ("older than two", job(args, age=True)),
        ("older than two", job(args, age="1")),
        ("does not know that kind", job(args, kind="run")),
    ]
    for words, bad in tries:
        with pytest.raises(Refused, match=words):
            alone.handle(bad, Moment())
    assert alone.fake.did == [] and "take" not in alone.asked
    once = job(args)
    alone.handle(once, Moment())
    with pytest.raises(Refused, match="done before"):
        alone.handle(once, Moment())
    assert len(alone.fake.did) == 1


def test_a_laptop_that_slept_with_a_job_in_its_ear(alone: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen(alone)
    began, now = Moment(), time.time()
    monkeypatch.setattr(laptop_link.time, "time", lambda: now + 3600)  # only the clock on the wall went on
    with pytest.raises(Refused, match="older than two"):
        alone.handle(job(card()), began)
    assert alone.fake.did == []


def test_netie_took_it_back(alone: Any) -> None:
    seen(alone)
    alone.ask = lambda *_a: {"go": False, "why": "it was called off"}
    with pytest.raises(Refused, match="called off"):
        alone.handle(job(card()), Moment())
    alone.ask = lambda *_a: {"go": "yes"}
    with pytest.raises(Refused):
        alone.handle(job(card()), Moment())
    assert alone.fake.did == []


def test_no_note_no_work(alone: Any) -> None:
    seen(alone)
    alone.view = None  # the drawing stops
    time.sleep(0.05)
    alone.faced = time.monotonic() - 10
    with pytest.raises(Refused, match="cannot show its note"):
        alone.handle(job(card()), Moment())
    with pytest.raises(Refused, match="cannot show its note"):
        seen(alone)
    assert alone.fake.did == []


def test_these_steps_have_to_be_on_the_note(alone: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen(alone)
    monkeypatch.setattr(laptop_link, "FACE_S", 0.4)
    alone.showed = lambda v: setattr(alone, "faced", time.monotonic())  # it draws, but never the steps
    with pytest.raises(Refused, match="could not show these steps"):
        alone.handle(job(card()), Moment())
    assert alone.fake.did == []


def test_without_pointer_cortex_is_asked_by_netie(alone: Any) -> None:
    alone.fake.kind = "host"
    seen(alone)
    for gate in ("", None, "yes", True):
        with pytest.raises(Refused, match="The safety check did not clear"):
            alone.handle(job(card(), gate=gate), Moment())
    assert alone.fake.did == []
    assert alone.handle(job(card(), gate="cortex"), Moment())["ok"]


def test_pause_in_the_last_moment(alone: Any) -> None:
    seen(alone)

    def ask_(what: str, *_a: Any) -> dict[str, Any]:
        alone.stop("Pause was pressed on the laptop.")
        return {"go": True}

    alone.ask = ask_
    with pytest.raises(Refused, match="Pause was pressed"):
        alone.handle(job(card()), Moment())
    assert alone.fake.did == []


def test_a_look_that_is_not_what_was_asked(alone: Any) -> None:
    for look, words in (
        (LOOK.replace(" excel", " diary", 1), "not one that helpers may see"),
        ("something else", "could not be read"),
        (LOOK.replace("Stock count.xlsx - Excel", "Helpers - Netie", 1), "not one that helpers may see"),
        (LOOK + '\nr9 edit "Address and search bar" ="netie.example:8443/app#/laptop"', "own page"),
        (LOOK + '\nr9 document "Netie" ="https://127.0.0.1/app"', "own page"),
    ):
        alone.fake.look = look
        with pytest.raises(Refused, match=words):
            seen(alone)
    alone.fake.look = LOOK + '\nr9 edit "Address and search bar" ="shop.example/netie.example:84430"'
    assert "shop.example" in seen(alone)
    assert alone.scrub('step 1: opened w2 "My diary - Notes" diary') == "step 1: opened another window"
    assert "Excel" in alone.scrub('opened w3 "Book2 - Excel" excel')


def test_never_ticked(alone: Any) -> None:
    for name in sorted(laptop_link.NEVER):
        with pytest.raises(Refused):
            alone.rules.allow(name)
    alone.rules.path.write_text(json.dumps({"programs": ["powershell", "1password", "excel", 5]}))
    alone.rules.fresh()
    assert alone.rules.programs == ["excel"] and not alone.rules.open("PowerShell")
    alone.rules.programs = ["powershell"]
    assert not alone.rules.open("powershell")


def test_a_broken_rules_file_means_pause(alone: Any) -> None:
    alone.rules.path.write_text("{ broken")
    assert "Pause" in alone.why_not()


def test_only_so_many_in_an_hour(alone: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen(alone)
    for _ in range(laptop_link.JOBS_AN_HOUR):
        alone.handle(job(card()), Moment())
    with pytest.raises(Refused, match="in an hour"):
        alone.handle(job(card()), Moment())


def test_an_answer_counts_only_with_our_seal(alone: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    del alone.ask  # the real one again
    sent: list[Any] = []

    class Answer:
        def __init__(self, raw: bytes) -> None:
            self.raw = raw

        def __enter__(self) -> Answer:
            return self

        def __exit__(self, *_a: Any) -> None:
            return

        def read(self, _n: int) -> bytes:
            return self.raw

    def serve(make: Any) -> None:
        def open_(request: Any, timeout: float) -> Answer:
            sent.append(request)
            return Answer(make(json.loads(request.data)["nonce"]))

        alone._open = type("O", (), {"open": staticmethod(open_)})

    def sealed(body: str, key: str = KEY) -> bytes:
        return json.dumps({"body": body, "mac": seal(key, body)}).encode()

    serve(lambda n: sealed(json.dumps({"nonce": n, "off": True})))
    assert alone.ask("poll", {})["off"] is True
    for make in (
        lambda n: sealed(json.dumps({"nonce": n, "gone": True}), "other"),  # another key
        lambda n: sealed(json.dumps({"nonce": "old", "gone": True})),  # an old answer again
        lambda n: sealed(json.dumps({"nonce": n})).replace(b"nonce", b"nonse"),  # changed on the way
        lambda n: b"<html>Sign in to the Wi-Fi</html>",
        lambda n: b"[]",
        lambda n: b'{"body": 5, "mac": null}',
    ):
        serve(make)
        with pytest.raises(laptop_link.Away, match="something else answered"):
            alone.ask("poll", {})
    assert sent[0].full_url == "https://netie.example:8443/crew/laptop/link/poll" and KEY not in sent[0].full_url and sent[0].get_header("Origin") == "https://netie.example:8443"


def test_where_it_may_call() -> None:
    assert laptop_link.good_server("https://Netie.example/") == "https://netie.example"
    assert laptop_link.good_server("http://127.0.0.1:8790") == "http://127.0.0.1:8790"
    for bad in ("http://10.0.0.5:8790", "http://netie.example", "ftp://x", "netie.example", "https://a@b.example", "https://x.example/app", 'https://x.example"&calc', "https://x.example?a", ""):
        with pytest.raises(Refused):
            laptop_link.good_server(bad)


def test_it_never_follows_to_another_address(tmp_path: Path) -> None:
    from http.server import BaseHTTPRequestHandler, HTTPServer

    asked: list[str] = []

    class Go(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            asked.append(self.path)
            self.send_response(302)
            self.send_header("location", "/elsewhere")
            self.end_headers()

        do_GET = do_POST  # noqa: N815 - a program that follows comes back with this one

        def log_message(self, *_a: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Go)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        made = Link(tmp_path / "l", f"http://127.0.0.1:{server.server_port}")
        with pytest.raises(laptop_link.Away):
            made.pair("ABC-DEF-GHJ")
        assert asked == ["/crew/laptop/link/pair"] and not made.key
    finally:
        server.shutdown()


# -- both sides say the same words --------------------------------------------


def test_the_words_are_the_same_on_both_sides() -> None:
    texts = [None, "", "a", 'he said "yes"\n\tand \\ more', "\u4f60\u597d", "up", "ctrl+s", "x\u202ey", "z" * 4001]
    steps: list[dict[str, Any]] = [{"app": a, "act": "start"} for a in [*pointer_hands.APPS, "cmd"]] + [{"window": "w1", "act": a} for a in ("front", "key", "close")]
    steps += [{"ref": "r1", "act": a, "name": n, "role": r} for a in [*pointer_hands._REF_ACTS, "drag"] for n in ("Save", "", 'a "b"') for r in ("button", "edit", "cell", "document", "combo")]
    steps += [{"act": "press"}, {"ref": "r1", "window": "w1", "act": "press", "name": "x", "role": "button"}, {"ref": "r1", "act": "press", "name": "x", "role": "button", "extra": "1"}]
    same = refused = 0
    for step in steps:
        for text in texts:
            full = step if text is None else {**step, "text": text}
            try:
                theirs: Any = pointer_hands.plain(full)
            except HandsError:
                theirs = None
            try:
                mine: Any = in_words(full)
            except Refused:
                mine = None
            assert mine == theirs, full
            same, refused = same + (mine is not None), refused + (mine is None)
    assert same > 200 and refused > 200
    assert in_window(IN) == pointer_hands.heading(IN)


def test_neties_own_window_is_known_on_both_sides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer_hands, "_own", {"netie.example:8443"})
    for text in ("Netie", "Today - Netie", "(3) Tasks - Netie - Google Chrome", "Netie and 4 more pages - Edge", "Tasks | Cortex Crew", "https://netie.example:8443/app", "netie.example:8443", "http://127.0.0.1/app#x", "N\u200betie",
                 "Stock count.xlsx - Excel", "The Netie story - Word", "shop.example/cart", "netie.example:84430", "127.0.0.1:3000/apply"):  # fmt: skip
        assert laptop_link.ours(text, "netie.example:8443") == pointer_hands.ours(text), text
    assert laptop_link.ours("Helpers - Netie Crew - Chrome", "")


def test_what_cortex_is_asked() -> None:
    text = laptop.gate_text(card())
    assert text == 'computer.act hands in "Stock count.xlsx - Excel" (excel): type cell "B2" (2 characters); press button "Save"'
    assert "20" not in text.split("type", 1)[1].split(";")[0].replace("(2 characters)", "")


@pytest.mark.parametrize(("status", "answer", "clear"), [(200, {"ok": True, "blocked": False}, True), (200, {"ok": True, "blocked": True}, False), (200, {"ok": True}, False), (200, [], False), (200, {"blocked": False}, False), (401, {"ok": True, "blocked": False}, False), (500, None, False)])
def test_cortex_has_to_say_a_clear_yes(status: int, answer: Any, clear: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**kw, transport=httpx.MockTransport(lambda _r: httpx.Response(status, json=answer))))
    assert asyncio.run(laptop.cortex_gate("http://127.0.0.1:1")("x"))[0] is clear


# -- in the place of the old tools --------------------------------------------


@pytest.mark.asyncio
async def test_a_helper_reaches_the_laptop_through_the_real_runtime(settings: Any, crew_env: None, hub: Laptops) -> None:  # noqa: F811
    settings.master_computer_control = True
    store = CrewStore(settings.db_path)
    mcp = MCPManager(settings.mcp_config_path, master_on=True, idle_stop_s=0)
    old = FakeMCPClient("pointer", [], armed=True)
    mcp.clients["pointer"] = LaptopTools(old, hub)  # type: ignore[assignment]
    llm, book = FakeLLM(), ApprovalBook()
    book.set_mode("standing")
    for name in ("desktop_do", "pointer.desktop_do", "mcp_pointer_desktop_do"):
        book.record_approve(name)
    runtime = CrewRuntime(store, EventBus(), settings, mcp, FakeBridge(), llm_chat=llm, approvals=book)
    ident = pair(hub)
    awake(hub, ident)
    space = store.create_space("Stock helper")
    step = {"ref": "r2", "act": "press", "name": "Something harmless"}
    llm.manager.extend([LLMResult(tool_calls=[_tc("mcp_pointer_desktop_see", window="excel")]), LLMResult(tool_calls=[_tc("mcp_pointer_desktop_do", look="ab12c.3", steps=[step])]), LLMResult(tool_calls=[_tc("mcp_pointer_desktop_do", look="ab12c.3", steps=[step])]), LLMResult(text="Done.")])
    given: list[dict[str, Any]] = []

    async def the_laptop() -> None:
        """What the program does, as far as this side can tell."""
        busy = ""
        while True:
            got = await hub.poll(ident, KEY, {**REPORT, "busy": busy})
            work = got.get("job")
            if not work:
                await asyncio.sleep(0.01)
                continue
            given.append(work)
            if work["kind"] == "do":
                assert hub.take(ident, KEY, {"job": work["id"], "hash": work["hash"]}) == {"go": True}
                hub.done(ident, KEY, {"job": work["id"], "out": {"ok": True, "ran": True, "hands": {"text": LOOK, "done": 1, "of": 1, "steps": [{"ok": True, "note": ""}]}}})
            else:
                hub.done(ident, KEY, {"job": work["id"], "out": {"ok": True, "hands": {"text": LOOK}}})

    there = asyncio.create_task(the_laptop())
    try:
        await runtime.on_user_message(space["id"], "save my stock count")
        first = (await _pending(store, space["id"]))[0]
        assert first["tool"] == "pointer.desktop_do" and first["args"]["plain"] == ['Press the button "Save"']
        assert [g["kind"] for g in given] == ["see"], "a standing yes counts for nothing here"
        runtime.decide_confirm(first["id"], True)  # a yes that nobody wrote down for this laptop
        second = (await _pending(store, space["id"]))[0]
        while second["id"] == first["id"]:
            await asyncio.sleep(0.02)
            second = ([*store.pending_confirms(space["id"]), first])[0]
        assert [g["kind"] for g in given] == ["see"]
        crew = type("Crew", (), {"store": store, "runtime": runtime})()
        laptop_routes.before_yes(crew, second["id"])
        runtime.decide_confirm(second["id"], True)
        await wait_run_done(runtime, space["id"])
    finally:
        there.cancel()
    assert [g["kind"] for g in given] == ["see", "do"] and given[1]["args"] == second["args"] and given[1]["helper"] == "Stock helper"
    said = [m["content"] for m in store.list_messages(space["id"]) if m["role"] == "tool"]
    assert "no yes for exactly these steps" in said[1] and said[2].startswith("1 of 1 steps done")
    assert old.called == []
    store.close()


def test_somebody_without_a_laptop_has_the_old_tools(hub: Laptops) -> None:
    old = FakeMCPClient("pointer", [{"name": "pointer_status"}], armed=False)
    tools = LaptopTools(old, hub)
    assert tools.offered_tools() == old.offered_tools() and tools.armed_here is False and tools.spec is old.spec
    ident = pair(hub)
    assert {t["name"] for t in tools.offered_tools()} == {"desktop_see", "desktop_do"} and tools.armed_here is True and old.spec.armed is False
    hub._line(ident).last = 0
    said = asyncio.run(tools.call("desktop_see", {}))
    assert said.startswith("TOOL ERROR: The laptop Shop laptop is off, asleep")
    assert "only desktop_see" in asyncio.run(tools.call("pointer_act", {"actions": []})) and old.called == []
    assert hub.status(ME) == {"available": False, "detail": said.removeprefix("TOOL ERROR: ")} and hub.status(OTHER) is None


# -- with sign-in, behind the real gate ---------------------------------------


@pytest.fixture()
def behind(app: Any, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: F811
    """What the joiner adds, and nothing more."""
    monkeypatch.setattr(signin, "PUBLIC", signin.PUBLIC | {("POST", f"/crew/laptop/link/{p}") for p in ("pair", "poll", "tell", "take", "done", "bye")})
    monkeypatch.setattr(signin, "PARTS", (*signin.PARTS, "/crew/laptop"))
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)
    monkeypatch.setattr(laptop, "_current", None)
    app.include_router(laptop_routes.build_laptop_router(app.state.crew))
    yield app
    laptop._current = None


def test_everybody_has_their_own(behind: Any) -> None:
    jia = owner_of(behind)
    mei, tom = join(behind, jia, "member", "Mei Tan"), join(behind, jia, "viewer", "Tom Lee")
    assert tom.get("/crew/laptop").status_code == 403  # a viewer without Money has no laptop page (test_crew_trust)
    assert jia.patch(f"/crew/signin/people/{me(tom)['id']}", json={"money": True}).status_code == 200
    program = visitor(behind)  # no session: its key is its proof
    code = mei.post("/crew/laptop/code").json()["code"]
    got = json.loads(ask(program, "pair", "", {"code": code, "key": KEY, "bye": laptop_link.goodbye(KEY), "name": "Mei's laptop"}).json()["body"])
    ident = got["laptop"]
    assert got["for"] == "Mei Tan" and ask(program, "tell", ident, REPORT).status_code == 200
    assert mei.get("/crew/laptop").json()["laptops"][0]["name"] == "Mei's laptop"
    assert jia.get("/crew/laptop").json()["laptops"] == [] and jia.post(f"/crew/laptop/{ident}/stop").status_code == 404, "also the owner of the company sees only their own"
    assert tom.post("/crew/laptop/code").status_code == 403 and tom.get("/crew/laptop").json()["may"] is False
    assert visitor(behind).get("/crew/laptop").status_code == 401 and visitor(behind).post("/crew/laptop/code").status_code == 401
    # The owner may answer any question of the company, but not this one.
    hub, mei_id, jia_id = laptop.current(), me(mei)["id"], me(jia)["id"]
    with pytest.raises(LaptopError, match="Only Mei Tan"):
        hub.said_yes("c1", card(), Person(jia_id, "Jia Oh"), writers={mei_id})
    # Who leaves the company takes the laptop along.
    assert jia.delete(f"/crew/signin/people/{mei_id}").status_code < 300
    assert json.loads(ask(program, "poll", ident, REPORT).json()["body"])["gone"] is True
    assert hub._mine(mei_id) is None


def test_the_press_on_the_card_behind_the_gate(behind: Any) -> None:
    jia = owner_of(behind)
    mei = join(behind, jia, "member", "Mei Tan")
    hub, crew = laptop.current(), behind.state.crew
    code = mei.post("/crew/laptop/code").json()["code"]
    hub.pair({"code": code, "key": KEY, "bye": "0" * 64})
    space = crew.store.create_space("Stock helper")
    row = crew.store.create_confirm(space["id"], run_id="run1", agent_id="a", tool="pointer.desktop_do", args=card())
    crew.runtime.run_writers["run1"] = {me(mei)["id"]}
    for who, code_ in ((me(jia), 403), (me(mei), 0)):
        mark = signin._person.set(signin.Person(who["id"], who["name"], who["email"], who["role"]))
        try:
            if code_:
                with pytest.raises(HTTPException) as no:
                    laptop_routes.before_yes(crew, row["id"])
                assert no.value.status_code == code_
            else:
                laptop_routes.before_yes(crew, row["id"])
        finally:
            signin._person.reset(mark)
    with hub._db() as db:
        kept = [tuple(r) for r in db.execute("SELECT id, who, helper FROM yeses")]
    assert kept == [(row["id"], me(mei)["id"], "Stock helper")]


def test_a_job_with_nobody_behind_it_reaches_no_laptop(behind: Any) -> None:
    owner_of(behind)
    assert laptop.asker() is None
    assert LaptopTools(FakeMCPClient("pointer", [], armed=False), laptop.current())._row() is None


def test_a_pause_that_is_lifted_at_once_is_told_too(tmp_path: Path) -> None:
    """The question said "paused". When the pause ends before anything else was told, that has to be told as well."""
    import threading

    made = Link(tmp_path / "l", "https://netie.example:8443")
    asked: list[tuple[str, bool]] = []

    def ask(way: str, report: dict[str, Any], *_wait: Any) -> dict[str, Any]:
        asked.append((way, report["paused"]))
        if way == "poll":
            made.over.set()  # one question is enough here
        return {}

    made.key = {"laptop": "one", "key": "k" * 43}
    made.back, made.ask = True, ask  # type: ignore[method-assign,assignment]
    made.tell()
    made.rules.set(paused=True)
    listening = threading.Thread(target=made._listen)
    listening.start()
    listening.join(10)
    made.rules.set(paused=False)
    made.tell()
    assert asked == [("tell", False), ("poll", True), ("tell", False)]
