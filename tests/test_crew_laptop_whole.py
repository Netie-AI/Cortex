"""The whole way: a real server, the real link program in a second process, a stand-in for the hands host.

Nothing here ran on Windows. The stand-in speaks the lines of the real host; two tests at the end run the real rules of
Pointer's repository when it lies beside this one.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import laptop, laptop_link, pointer_hands
from CortexOS.crew.laptop import LaptopError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.pointer_hands import LookBook
from tests.crew_laptop_dev import Child, app, link

ME = Person("person", "person")


async def clear(_text: str) -> tuple[bool, str]:
    return True, ""


class Server:
    """A server that can be stopped and started again on the same port and folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.up()

    def up(self) -> None:
        laptop._current = None
        self.made = app(self.folder)
        laptop.current().gate = clear
        self.server = uvicorn.Server(uvicorn.Config(self.made, host="127.0.0.1", port=self.port, log_level="error", timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)

    def down(self) -> None:
        self.server.should_exit = True
        self.thread.join(8)


@pytest.fixture()
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.delenv("CREW_SIGNIN", raising=False)
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)
    made = Server(tmp_path / "crew")
    yield made
    made.down()
    laptop._current = None


@pytest.fixture()
def linked(server: Server, tmp_path: Path) -> Iterator[Callable[..., Child]]:
    children: list[Child] = []

    def start(*more: str, programs: tuple[str, ...] = ("excel", "notepad")) -> Child:
        children.append(link(server.made, server.base, tmp_path / f"laptop{len(children)}", *more, programs=programs))
        until(lambda: not why())
        return children[-1]

    yield start
    for child in children:
        child.end()


def until(true: Callable[[], Any], seconds: float = 40) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = true()
        if got:
            return got
        time.sleep(0.03)
    raise AssertionError("it did not happen in time")


def why() -> str:
    row = laptop.current()._mine(ME.id)
    return laptop.current().why_not(row) if row is not None else "no laptop"


def one() -> dict[str, Any]:
    got: dict[str, Any] = laptop.current().state(ME)["laptops"][0]
    return got


def see(**args: str) -> str:
    return asyncio.run(laptop.current().see(ME.id, args, "Stock helper"))


def card(steps: list[dict[str, Any]], window: str = "excel") -> dict[str, Any]:
    book = LookBook()
    if any("ref" in s for s in steps):
        seen = see(window=window)
        book.learn(seen)
        return book.card({"look": seen.split(" ")[1], "steps": steps})
    return book.card({"steps": steps})


def yes(args: dict[str, Any], ident: str = "") -> None:
    assert laptop.current().said_yes(ident or os.urandom(4).hex(), args, ME, "Stock helper")


def do(args: dict[str, Any]) -> tuple[str, bool]:
    return asyncio.run(laptop.current().do(ME.id, args))


TYPE = {"ref": "r12", "act": "type", "text": "20"}
SAVE = {"ref": "r13", "act": "press"}


def test_from_the_code_to_the_steps(linked: Any) -> None:
    child = linked()
    listed = see()
    assert "Stock count.xlsx" in listed and "notes.txt" in listed
    assert "Family photos" not in listed and "Chrome" not in listed and "(4 more open that helpers may not see)" in listed
    args = card([TYPE, SAVE])
    yes(args)
    text, bad = do(args)
    assert not bad and text.startswith("2 of 2 steps done") and '="20"' not in text.split("\n")[0]
    assert child.acts() == ["type B3 20", "press Save"]
    child.shows("Stock helper, with the yes of person")
    told = laptop.current().state(ME)["today"]
    assert told[0]["state"] == "done" and told[0]["ok"] and [s["text"] for s in told[0]["steps"]] == ['Replace what is in the control "B3" with "20"'.replace("control", "cell"), 'Press the button "Save"']
    assert told[1]["where"] == "Stock count.xlsx - Excel"


def test_no_yes_no_step_and_a_yes_counts_once(linked: Any) -> None:
    child = linked()
    args = card([SAVE])
    with pytest.raises(LaptopError, match="no yes for exactly these steps"):
        do(args)
    yes(args)
    other = card([TYPE])
    with pytest.raises(LaptopError, match="no yes for exactly these steps"):
        do(other)
    assert not do(args)[1]
    with pytest.raises(LaptopError, match="no yes for exactly these steps"):
        do(args)
    assert child.acts() == ["press Save"]


def test_two_at_once_with_one_yes(linked: Any) -> None:
    child = linked()
    args = card([SAVE])
    yes(args)

    async def both() -> list[Any]:
        return await asyncio.gather(*(laptop.current().do(ME.id, args) for _ in range(4)), return_exceptions=True)

    got = asyncio.run(both())
    assert sum(isinstance(g, tuple) for g in got) == 1 and child.acts() == ["press Save"]


def test_what_is_not_ticked_is_not_seen_and_not_said(linked: Any) -> None:
    child = linked()
    for name in ("w3", "chat", "Family", "chrome", "w4"):
        with pytest.raises(LaptopError) as no:
            see(window=name)
        assert "Family" not in str(no.value).replace("Family'", "") and "photos" not in str(no.value) and "Wholesale" not in str(no.value)
    # A step opened another window, and its title is not told.
    args = card([{"ref": "r3", "act": "press"}], "notepad")
    yes(args)
    text, bad = do(args)
    assert not bad and "opened another window" in text and "photos" not in text
    start = card([{"app": "calculator", "act": "start"}])
    yes(start)
    text, bad = do(start)
    assert bad and "Calculator is not ticked" in text
    assert child.acts() == ["press Open other"]
    listed = (child.folder / "acts.txt").read_text()
    assert "look w3" not in listed and "look w4" not in listed


def test_neties_own_page_stays_closed_when_the_browser_is_ticked(linked: Any) -> None:
    linked(programs=("chrome",))
    assert "Wholesale oil prices" in see() and "Netie Crew" not in see()
    with pytest.raises(LaptopError, match="matches that"):
        see(window="w5")
    with pytest.raises(LaptopError, match="Netie's own page"):  # its title says nothing, its address does
        see(window="w6")
    assert "prices.example/oil" in see(window="w4")


def test_pause_works_without_the_network_and_only_there(linked: Any, server: Server) -> None:
    child = linked()
    server.down()
    child.shows("No connection")
    child.type("pause")
    child.shows("Paused. Nobody sees")
    server.up()
    until(lambda: laptop.current().online(one()["id"]))
    until(lambda: one()["paused"])
    with pytest.raises(LaptopError, match="pressed Pause"):
        see()
    laptop.current().switch(one()["id"], ME, True)  # the page cannot lift it
    with pytest.raises(LaptopError, match="pressed Pause"):
        see()
    child.type("go")
    until(lambda: not why())
    assert "notes.txt" in see()


def test_a_word_on_the_command_line_counts_at_once(linked: Any, server: Server) -> None:
    child = linked("--pace", "0.4")
    args = card([SAVE] * 6)
    yes(args)
    box: list[Any] = []
    worker = threading.Thread(target=lambda: box.append(do(args)))
    worker.start()
    until(lambda: len(child.acts()) >= 1)
    done = subprocess.run([sys.executable, "-I", str(Path(laptop_link.__file__)), "pause", "--folder", str(child.folder)], capture_output=True, text=True, timeout=20)
    assert "Paused" in done.stdout, done
    worker.join(10)
    assert box[0][1] and "pressed Pause" in box[0][0] and len(child.acts()) < 6


@pytest.mark.parametrize("how", ["esc", "page", "typed", "locked", "off", "unpair"])
def test_every_way_to_stop(linked: Any, how: str) -> None:
    child = linked("--pace", "0.3")
    args = card([SAVE] * 8)
    yes(args)
    box: list[Any] = []

    def run() -> None:
        try:
            box.append(do(args))
        except LaptopError as exc:
            box.append((str(exc), True))

    worker = threading.Thread(target=run)
    worker.start()
    until(lambda: len(child.acts()) >= 1)
    ident = one()["id"]
    began = time.monotonic()
    if how in {"esc", "locked"}:
        (child.folder / how).write_text("")
    elif how == "page":
        assert laptop.current().stop(ident, ME)
    elif how == "off":
        laptop.current().switch(ident, ME, False)
    elif how == "unpair":
        laptop.current().forget(ident, ME)
    else:
        child.type("stop")
    worker.join(10)
    assert time.monotonic() - began < 3
    text, bad = box[0]
    assert bad, text
    time.sleep(0.8)
    count = len(child.acts())
    assert count < 8
    time.sleep(0.5)
    assert len(child.acts()) == count, "a step ran after the stop"
    words = {"esc": "Esc was pressed", "page": "pressed Stop on the page", "typed": "Stop was pressed on the laptop", "locked": "screen of the laptop is locked", "off": "", "unpair": "un-paired"}[how]
    assert words in text


def test_locked_and_hidden_note(linked: Any) -> None:
    child = linked()
    args = card([SAVE])
    (child.folder / "locked").write_text("")
    until(lambda: one()["locked"])
    with pytest.raises(LaptopError, match="locked"):
        see()
    (child.folder / "locked").unlink()
    until(lambda: not why())
    yes(args)
    assert not do(args)[1]


def test_unpair_from_the_page_and_from_the_laptop(linked: Any, server: Server) -> None:
    child = linked()
    laptop.current().forget(one()["id"], ME)
    child.shows("Not paired", 3)
    assert not (child.folder / "key.json").exists()
    assert laptop.current().state(ME)["laptops"] == []
    with pytest.raises(LaptopError, match="No laptop is linked"):
        see()
    child.type(laptop.current().code(ME)["code"])
    child.shows("Paired")
    ident = one()["id"]
    child.type("unpair")
    child.shows("Un-paired. The key is deleted.")
    until(lambda: laptop.current().state(ME)["laptops"] == [])
    # Without a network the key is gone at once, and Netie hears it later. What is kept for that cannot do more.
    child.type(laptop.current().code(ME)["code"])
    child.shows("Paired")
    ident = one()["id"]
    server.down()
    child.type("unpair")
    child.shows("Un-paired. The key is deleted.", 20)
    assert not (child.folder / "key.json").exists()
    word = json.loads((child.folder / "goodbye.json").read_text())["bye"]
    server.up()
    with pytest.raises(LaptopError, match="does not know"):
        laptop.current().knock(ident, word)
    until(lambda: laptop.current().state(ME)["laptops"] == [])
    until(lambda: not (child.folder / "goodbye.json").exists())


def test_both_sides_start_again(linked: Any, server: Server) -> None:
    child = linked("--pace", "0.5")
    args = card([SAVE] * 5)
    yes(args)
    box: list[Any] = []
    threading.Thread(target=lambda: box.append(do(args)), daemon=True).start()
    until(lambda: len(child.acts()) >= 1)
    server.down()  # Netie goes away in the middle; the laptop finishes and keeps the result
    server.up()
    assert laptop.current().state(ME)["today"][0]["state"] == "unknown"
    until(lambda: laptop.current().state(ME)["today"][0]["state"] == "done", 15)
    assert len(child.acts()) == 5 and laptop.current().state(ME)["today"][0]["ok"]
    # The program is killed and started again: same key, no code, and the ticks are still there.
    child.end()
    until(lambda: "off, asleep or without a network" in why(), 15)
    again = Child(child.folder, server.base)
    try:
        until(lambda: not why())
        assert "Stock count.xlsx" in see()
        old = dict(args)
        yes(old)
        text, bad = do(old)  # a look from before the restart
        assert bad and "look again" in text and len(again.acts()) == 5
    finally:
        again.end()


def test_the_program_dies_in_the_middle(linked: Any, server: Server) -> None:
    child = linked("--pace", "0.4")
    args = card([SAVE] * 6)
    yes(args)
    box: list[Any] = []
    worker = threading.Thread(target=lambda: box.append(do(args)))
    worker.start()
    until(lambda: len(child.acts()) >= 1)
    child.end()
    again = Child(child.folder, server.base)
    try:
        worker.join(20)
        assert box[0][1] and "started again in the middle" in box[0][0]
        time.sleep(1)
        assert len(again.acts()) < 6, "nothing goes on by itself"
    finally:
        again.end()


def test_ticks_are_only_made_at_the_laptop(linked: Any) -> None:
    child = linked()
    ident = one()["id"]
    laptop.current().allow(ident, ME, "chrome")
    child.shows("May helpers see and use Chrome?", 4)
    with pytest.raises(LaptopError):
        see(window="w4")
    child.type("no")
    until(lambda: next(p for p in one()["programs"] if p["id"] == "chrome")["refused"], 5)
    laptop.current().allow(ident, ME, "chrome")
    child.shows("May helpers see and use Chrome?", 4)
    child.type("yes")
    until(lambda: next(p for p in one()["programs"] if p["id"] == "chrome")["on"], 5)
    assert "Wholesale" in see()
    laptop.current().drop(ident, ME, "chrome")
    until(lambda: "Chrome" not in json.dumps(json.loads((child.folder / "rules.json").read_text())) and "chrome" not in json.loads((child.folder / "rules.json").read_text())["programs"], 5)
    assert "Wholesale" not in see()
    for never in ("1password", "powershell", "cmd.exe", "claude", "../x"):
        with pytest.raises(LaptopError):
            laptop.current().allow(ident, ME, never)


def test_ask_here_too(linked: Any) -> None:
    child = linked()
    child.type("ask on")
    child.shows("asks here too")
    args = card([SAVE])
    yes(args)
    box: list[Any] = []
    worker = threading.Thread(target=lambda: box.append(do(args)))
    worker.start()
    child.shows("QUESTION: Do this on this laptop?")
    until(lambda: (one()["job"] or {}).get("waits") == "It waits for a yes on the laptop.")
    assert child.acts() == []
    child.type("no")
    worker.join(10)
    assert box[0][1] and "did not say yes" in box[0][0] and child.acts() == []
    yes(args)
    worker = threading.Thread(target=lambda: box.append(do(args)))
    worker.start()
    child.shows("QUESTION: Do this on this laptop?")
    child.type("yes")
    worker.join(10)
    assert not box[1][1] and child.acts() == ["press Save"]


def test_without_cortex_or_without_hands_nothing_happens(linked: Any) -> None:
    child = linked()
    args = card([SAVE])
    laptop.current().gate = laptop._no_gate
    yes(args)
    with pytest.raises(LaptopError, match="The safety check is not connected"):
        do(args)
    laptop.current().gate = laptop.cortex_gate("http://127.0.0.1:9")
    yes(args)
    with pytest.raises(LaptopError, match="The safety check did not answer"):
        do(args)
    assert child.acts() == []


def test_a_laptop_that_cannot_look(linked: Any, server: Server, tmp_path: Path) -> None:
    child = Child(tmp_path / "mac", server.base, "--none")
    try:
        child.shows("Not paired")
        child.type(laptop.current().code(ME)["code"])
        child.shows("Paired")
        until(lambda: "nothing on the laptop" in why())
    finally:
        child.end()


def test_the_program_opens_no_port_and_keeps_its_key_to_itself(linked: Any) -> None:
    child = linked()
    tables = [Path(f"/proc/net/{name}") for name in ("tcp", "tcp6")]
    listens = {line.split()[9] for table in tables if table.exists() for line in table.read_text().splitlines()[1:] if line.split()[3] == "0A"}
    held = {os.readlink(f)[8:-1] for f in Path(f"/proc/{child.proc.pid}/fd").iterdir() if os.path.islink(f) and os.readlink(f).startswith("socket:")} if Path("/proc/self/fd").exists() else set()
    assert not listens & held
    assert (child.folder / "key.json").stat().st_mode & 0o077 == 0 and child.folder.stat().st_mode & 0o077 == 0
    key = json.loads((child.folder / "key.json").read_text())["key"]
    data = laptop.current().dir
    assert key not in "\n".join(child.lines) and key not in (child.folder / "history.txt").read_text()
    for path in data.rglob("*"):
        assert not path.is_file() or key.encode() not in path.read_bytes(), path
    second = Child(child.folder, "http://127.0.0.1:1")
    second.shows("It runs already")
    second.end()


# -- the real rules of Pointer's repository -----------------------------------


def _pointer() -> Path | None:
    for place in (os.environ.get("CREW_POINTER_REPO"), Path(__file__).resolve().parents[2] / "pointer"):
        if place and (Path(place) / "test/hands/runtime.js").is_file():
            return Path(place)
    return None


GATED = """
const path = require("path"); const repo = process.argv[1], ok = process.argv[2] === "yes";
const { createHands } = require(path.join(repo, "hands/client"));
const { observeHands } = require(path.join(repo, "hands/observe"));
const { runComputerAct } = require(path.join(repo, "electron/netie/computer-act"));
const { createMcpAbi } = require(path.join(repo, "electron/netie/mcp-abi"));
const { createCoordinator } = require(path.join(repo, "electron/netie/coordinator"));
const h = createHands(require(path.join(repo, "test/hands/runtime")).fakeHost());
const mcp = createMcpAbi({ observe: (p) => observeHands(p.hands, h),
  act: (p) => runComputerAct(p, { secure: async () => (ok ? { ok: true } : { ok: false, reason: "blocked by Cortex" }), hands: h }) });
createCoordinator({ mcp }).listen({ port: 0 }).then((r) => console.log(r.address.port));
"""


def _direct(tmp_path: Path, hands: Any) -> laptop_link.Link:
    """A link with real hands and no Netie: every answer it needs is given here."""
    made = laptop_link.Link(tmp_path / "l", "https://netie.example", hands=lambda: hands)
    laptop_link.keep(made.key_path, {"server": "https://netie.example", "laptop": "x", "key": "k" * 43})
    made.load()
    made.rules.set(programs=["notepad", "chrome"])
    made.ask = lambda *_a, **_k: {"go": True}  # type: ignore[method-assign]

    def draw() -> None:
        while not made.over.wait(0.05):
            made.showed(made.view())

    threading.Thread(target=draw, daemon=True).start()
    time.sleep(0.2)
    return made


def _job(made: laptop_link.Link, args: dict[str, Any], **more: Any) -> dict[str, Any]:
    job = {"id": os.urandom(4).hex(), "kind": "do", "args": args, "hash": laptop_link.fingerprint(args), "age": 1, "gate": "cortex", "who": "person", "helper": "Stock helper", **more}
    return made.handle(job, laptop_link.Moment())


@pytest.mark.skipif(_pointer() is None or not shutil.which("node"), reason="Pointer's repository is not here")
@pytest.mark.parametrize("through", ["pointer", "refused", "host"])
def test_with_the_real_rules_of_pointer(through: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _pointer()
    node = shutil.which("node")
    assert repo and node
    monkeypatch.setattr(laptop_link, "LEAD_S", 0.0)
    proc = None
    if through == "host":
        shown = subprocess.run([node, "-e", 'const r = require(process.argv[1]).fakeHost(); console.log(JSON.stringify([r.command, ...r.args]))', str(repo / "test/hands/runtime.js")], capture_output=True, text=True, timeout=120)
        assert shown.returncode == 0, shown.stderr
        hands: Any = laptop_link.HostHands(json.loads(shown.stdout), ["netie.example"])
        monkeypatch.setattr(laptop_link.PointerHands, "here", lambda _self: False)
    else:
        proc = subprocess.Popen([node, "-e", GATED, str(repo), "yes" if through == "pointer" else "no"], stdout=subprocess.PIPE, text=True)
        assert proc.stdout
        hands = laptop_link.PointerHands(laptop_link.Desk(), f"http://127.0.0.1:{proc.stdout.readline().strip()}")
        assert hands.here()
    made = _direct(tmp_path, hands)
    try:
        listed = made.handle({"id": "a", "kind": "see", "args": {}}, laptop_link.Moment())["hands"]["text"]
        assert "notes.txt" in listed and "Shop - Google Chrome" in listed and "excel" not in listed and "Drawing" not in listed
        seen = made.handle({"id": "b", "kind": "see", "args": {"window": "notepad"}}, laptop_link.Moment())["hands"]["text"]
        book = LookBook()
        book.learn(seen)
        ref = {json.loads(line.split(" ", 2)[2].split(" =")[0].split(" [")[0]): line.split(" ")[0] for line in seen.split("\n") if line.startswith("r") and '\\' not in line}
        args = book.card({"look": seen.split(" ")[1], "steps": [{"ref": ref["File name"], "act": "type", "text": "b.txt"}, {"ref": ref["Word wrap"], "act": "check"}]})
        if through == "refused":
            with pytest.raises(laptop_link.Refused, match="blocked by Cortex"):
                _job(made, args)
            return
        out = _job(made, args)
        assert out["ok"] and out["hands"]["done"] == 2 and '="b.txt"' in out["hands"]["text"]
        start = _job(made, LookBook().card({"steps": [{"app": "notepad", "act": "start", "text": "hello"}]}))
        assert start["ok"] and '="hello"' in start["hands"]["text"]
        if through == "host":  # without Pointer it is Netie that asks Cortex, and its word has to be there
            with pytest.raises(laptop_link.Refused, match="The safety check did not clear"):
                _job(made, args, gate="")
        bank = book.card({"look": seen.split(" ")[1], "steps": [{"ref": ref["Popup bank"], "act": "press"}]})
        assert "CIMB" not in json.dumps(_job(made, bank))
    finally:
        made.over.set()
        hands.close()
        if proc:
            proc.kill()
