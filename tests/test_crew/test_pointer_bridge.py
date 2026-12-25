"""Crew reaches Pointer, and an agent cannot approve its own click."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from CortexOS.crew import appshell, pointer_bridge, policy
from CortexOS.crew.approvals import ApprovalBook
from CortexOS.crew.mcp_client import MCPClient, MCPServerSpec, load_specs

CLICK = {"type": "click", "x": 10, "y": 20}


class _Pointer:
    """Pointer's documented contract: a click needs approved true, or it only plans."""

    def __init__(self) -> None:
        self.seen: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.seen.append(body)
                raw = json.dumps(outer.reply(body)).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_a: object) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, body: dict) -> dict:
        params = body["params"]
        if body["method"] != "computer.act":
            return {"jsonrpc": "2.0", "id": 1, "result": {"ok": True, "method": body["method"]}}
        if params.get("instruction") == "blocked":
            error = {"code": -32003, "message": "no Cortex /dms/secure gate"}
            return {"jsonrpc": "2.0", "id": 1, "error": error}
        if params.get("approved") is not True:
            result = {"ok": True, "ran": False, "needsApproval": True, "actions": [CLICK]}
        else:
            ok = params["actions"][0].get("x") != 666
            result = {"ok": True, "ran": True, "results": [{"ok": ok}]}
        return {"jsonrpc": "2.0", "id": 1, "result": result}


@pytest.fixture()
def pointer(monkeypatch: pytest.MonkeyPatch):
    fake = _Pointer()
    monkeypatch.setenv("CREW_POINTER_URL", fake.url)
    yield fake
    fake.server.shutdown()


def test_crew_looks_where_pointer_listens() -> None:
    # Pointer electron/main.js listens on 18010. Crew probed 8030, so it always read down.
    assert appshell.POINTER_DEFAULT == "http://127.0.0.1:18010"


def test_agent_cannot_approve_itself(pointer: _Pointer) -> None:
    out = pointer_bridge.run_tool(
        "pointer_act", {"instruction": "click: Send", "approved": True, "mode": "agent"}
    )
    assert pointer.seen[-1]["params"] == {"instruction": "click: Send"}
    assert out["isError"] is True  # nothing ran, so it must not read as done
    assert json.loads(out["content"][0]["text"])["actions"] == [CLICK]


def test_listed_actions_run(pointer: _Pointer) -> None:
    out = pointer_bridge.run_tool("pointer_act", {"instruction": "ignored", "actions": [CLICK]})
    assert pointer.seen[-1]["params"] == {"actions": [CLICK], "approved": True}
    assert out["isError"] is False


def test_failed_step_is_an_error(pointer: _Pointer) -> None:
    out = pointer_bridge.run_tool("pointer_act", {"actions": [{**CLICK, "x": 666}]})
    assert out["isError"] is True


def test_refusal_reason_is_kept(pointer: _Pointer) -> None:
    out = pointer_bridge.run_tool("pointer_act", {"instruction": "blocked"})
    assert out["isError"] is True
    assert "no Cortex /dms/secure gate" in out["content"][0]["text"]


def test_observe_never_asks_for_clipboard_or_screenshot(pointer: _Pointer) -> None:
    pointer_bridge.run_tool(
        "pointer_observe", {"elements": True, "clipboard": True, "screenshot": True}
    )
    assert pointer.seen[-1]["params"] == {"elements": True}


@pytest.mark.parametrize(
    "url", ["http://10.0.0.5:18010", "https://example.com", "http://127.0.0.1@evil.test", "file:///x"]
)
def test_only_this_computer(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("CREW_POINTER_URL", url)
    out = pointer_bridge.run_tool("pointer_status", {})
    assert out["isError"] is True
    assert "loopback" in out["content"][0]["text"]


def test_pointer_down_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_POINTER_URL", "http://127.0.0.1:1")
    out = pointer_bridge.run_tool("pointer_status", {})
    assert out["isError"] is True
    assert "did not answer" in out["content"][0]["text"]


def _decide(tool: str, **kw: object) -> str:
    base = {"server": "pointer", "armed": True, "master_on": True}
    return policy.decide(tool, **{**base, **kw})[0]  # type: ignore[arg-type]


def test_standing_grant_never_covers_the_desktop() -> None:
    book = ApprovalBook()
    book.set_mode("standing")
    book.record_approve("pointer.pointer_act")
    book.record_approve("uacc.click")
    # Control: the same grant does cover an ordinary tool, so the book is live.
    assert _decide("click", server="uacc", approvals=book) == policy.ALLOW
    assert _decide("pointer_act", approvals=book, args={"actions": [CLICK]}) == policy.CONFIRM


def test_pointer_is_off_until_switched_on() -> None:
    assert _decide("pointer_observe") == policy.ALLOW
    assert _decide("pointer_observe", armed=False) == policy.DENY
    assert _decide("pointer_observe", master_on=False) == policy.DENY


def test_saved_setup_gains_pointer_disarmed(tmp_path: Path) -> None:
    saved = tmp_path / "mcp_servers.json"
    saved.write_text(json.dumps([{"name": "uacc", "command": ["x"], "armed": True}]))
    pointer_bridge.register(saved)
    first = saved.read_text()
    pointer_bridge.register(saved)
    assert saved.read_text() == first  # a second start changes nothing
    specs = {s.name: s for s in load_specs(saved)}
    assert specs["uacc"].armed is True
    assert specs["pointer"].armed is False
    assert specs["pointer"].command[1:] == ["-m", "CortexOS.crew.pointer_bridge"]


def test_too_many_steps_for_one_card(pointer: _Pointer) -> None:
    out = pointer_bridge.run_tool("pointer_act", {"actions": [CLICK] * 13})
    assert out["isError"] is True
    assert pointer.seen == []


def test_card_lists_every_step() -> None:
    page = (Path(appshell.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
    names = ("redactArgs", "toolTail", "clampPreview", "desktopSteps", "previewBlock")
    parts = [re.search(r"^    const AUTH_KEYS = .*$", page, re.M)]
    parts += [re.search(rf"^    function {n}\(.*?^    }}$", page, re.M | re.S) for n in names]
    source = "\n".join(part.group(0) for part in parts if part)
    card = {
        "tool": "pointer.pointer_act",
        "args": {"actions": [{"type": "type", "value": "a" * 200}, {"type": "click", "x": 987}]},
    }
    script = f"{source}\nconst esc = (s) => s;\nconsole.log(previewBlock({json.dumps(card)}));"
    node = shutil.which("node")
    assert node, "node is needed to run the approval card"
    shown = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    assert shown.returncode == 0, shown.stderr
    assert "a" * 200 in shown.stdout
    assert '2. click {"x":987}' in shown.stdout


@pytest.mark.asyncio
async def test_real_crew_client_talks_to_the_bridge(pointer: _Pointer) -> None:
    client = MCPClient(
        MCPServerSpec(
            name="pointer",
            command=[sys.executable, "-m", "CortexOS.crew.pointer_bridge"],
            env={"CREW_POINTER_URL": pointer.url},
            armed=True,
        )
    )
    await client.start()
    try:
        assert client.status.startswith("ready"), client.status
        names = [t["name"] for t in client.tools]
        assert names == ["pointer_status", "pointer_observe", "pointer_act", "desktop_see", "desktop_do"]
        planned = await client.call("pointer_act", {"instruction": "click: Send"})
        assert planned.startswith("TOOL ERROR")
        ran = await client.call("pointer_act", {"actions": [CLICK]})
        assert '"ran": true' in ran
    finally:
        await client.stop()


@pytest.mark.parametrize(
    "step",
    [
        {"type": "click", "launch": "cmd.exe"},
        {"type": "Click me", "x": 1},
        {"type": "open", "target": {"launch": "cmd.exe"}},
        {"type": "type", "value": "gnp\u202eexe"},
        {"type": "type", "value": "a\x1bb"},
    ],
)
def test_a_step_with_more_than_the_card_shows_is_refused(pointer: _Pointer, step: dict) -> None:
    out = pointer_bridge.run_tool("pointer_act", {"actions": [CLICK, step]})
    assert out["isError"] is True
    assert pointer.seen == []  # one bad step stops the whole list
