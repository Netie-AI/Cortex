"""A send that takes a minute must not stop everybody else from saying yes.

While any tool of a connected server that was not a plain look ran, every approval press was refused
(409), for everybody, for as long as it took. The refusal is there because a helper's mouse could be
the one pressing. Now only a server that drives the shared screen holds every press. Any other one holds
the presses of its own room, and one declared to have no screen holds nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import pointer_hands, policy
from CortexOS.crew.llm import ToolCall
from CortexOS.crew.mcp_client import MCPServerSpec, load_specs, save_specs

#: server, what its entry says, its command, its tools, holds everyone, holds its own room
CASES = [
    ("post", False, "x", "send", False, False),
    ("post", None, "x", "send", False, True),
    ("post", True, "x", "send", True, False),
    ("pointer", False, "x", "send", True, False),
    ("uacc", None, "x", "send", True, False),
    ("windows-mcp", None, "x", "send", True, False),
    ("computer-control-mcp", False, "x", "send", True, False),
    ("mine", None, "uvx windows-mcp", "send", True, False),
    ("mine", None, "x", "Click-Tool", True, False),
    ("mine", None, "x", "mouseMove", True, False),
    ("mine", None, "x", "take_screenshot", True, False),
    ("mine", None, "npx @playwright/mcp", "navigate", True, False),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("server", "screen", "command", "tool", "everyone", "room"), CASES)
async def test_what_a_running_tool_holds(rig, monkeypatch: pytest.MonkeyPatch, server: str, screen: bool | None, command: str, tool: str, everyone: bool, room: bool) -> None:
    seen: list[tuple[bool, bool, bool]] = []
    space = rig.store.create_space("HQ")

    class Client:
        spec = MCPServerSpec(name=server, command=command.split(), armed=True, screen=screen)
        tools: list[dict[str, Any]] = [{"name": tool}]

        async def call(self, _tool: str, _args: dict[str, Any]) -> str:
            seen.append((pointer_hands.moving(), pointer_hands.busy(space["id"]), pointer_hands.busy("another room")))
            return "sent"

    async def ready(_name: str) -> None:
        return None

    monkeypatch.setattr(rig.runtime.mcp, "ensure_ready", ready)
    monkeypatch.setattr(policy, "decide_with_approvals", lambda *_a, **_k: (policy.ALLOW, "test"))
    rig.runtime.mcp.clients[server] = Client()
    rig.runtime._mcp_names["t"] = (server, tool)
    row = rig.runtime.ensure_manager(space["id"])
    from CortexOS.crew.runtime import RunContext

    out = await rig.runtime._run_tool(RunContext(id="r", space_id=space["id"]), row, ToolCall("1", "t", {}), is_manager=True)
    assert out == "sent" and seen == [(everyone, room, False)]
    assert not pointer_hands.busy(space["id"])


def test_a_yes_waits_only_in_the_room_that_is_working(crew_env: None, settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from CortexOS.crew.server import create_app
    from tests.test_crew.conftest import FakeBridge, FakeLLM

    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    app = create_app(settings, llm_chat=FakeLLM(), bridge=FakeBridge())
    with TestClient(app) as c:
        store = app.state.crew.store
        here, there = (store.create_space(n)["id"] for n in ("A", "B"))
        cards = {s: store.create_confirm(s, run_id=None, agent_id=None, tool="post.send", args={})["id"] for s in (here, there)}
        with pointer_hands.in_room(here):
            assert c.post(f"/crew/confirms/{cards[here]}", json={"approved": True}).status_code == 409
            assert c.post(f"/crew/confirms/{cards[there]}", json={"approved": True}).status_code == 200
        assert c.post(f"/crew/confirms/{cards[here]}", json={"approved": True}).status_code == 200


def test_the_setting_is_kept_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "mcp_servers.json"
    save_specs(path, [MCPServerSpec(name="post", command=["x"], screen=False), MCPServerSpec(name="other", command=["y"])])
    assert [(s.name, s.screen) for s in load_specs(path)] == [("post", False), ("other", None)]
