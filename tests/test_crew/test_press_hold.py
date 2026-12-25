"""A send that takes a minute must not stop everybody else from saying yes.

While any tool of a connected server that was not a plain look ran, every approval press was refused
(409), for everybody, for as long as it took. The refusal is there because a helper's mouse could be
the one pressing. A server that says it has no screen, mouse or keyboard cannot, so it holds nothing.
A server that says nothing still holds every press, and one that drives the desktop cannot say it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import pointer_hands, policy
from CortexOS.crew.llm import ToolCall
from CortexOS.crew.mcp_client import MCPServerSpec, load_specs, save_specs

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("server", "screen", "held"),
    [("post", False, False), ("post", True, True), ("pointer", False, True), ("uacc", False, True)],
)
async def test_only_a_tool_that_could_press_holds_the_presses(rig, monkeypatch: pytest.MonkeyPatch, server: str, screen: bool, held: bool) -> None:
    seen: list[bool] = []

    class Client:
        spec = MCPServerSpec(name=server, command=["x"], armed=True, screen=screen)
        tools: list[dict[str, Any]] = [{"name": "send"}]

        async def call(self, _tool: str, _args: dict[str, Any]) -> str:
            seen.append(pointer_hands.moving())
            return "sent"

    async def ready(_name: str) -> None:
        return None

    monkeypatch.setattr(rig.runtime.mcp, "ensure_ready", ready)
    monkeypatch.setattr(policy, "decide_with_approvals", lambda *_a, **_k: (policy.ALLOW, "test"))
    rig.runtime.mcp.clients[server] = Client()
    rig.runtime._mcp_names["t"] = (server, "send")
    space = rig.store.create_space("HQ")
    row = rig.runtime.ensure_manager(space["id"])
    from CortexOS.crew.runtime import RunContext

    out = await rig.runtime._run_tool(RunContext(id="r", space_id=space["id"]), row, ToolCall("1", "t", {}), is_manager=True)
    assert out == "sent" and seen == [held]


async def test_the_setting_is_kept_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "mcp_servers.json"
    save_specs(path, [MCPServerSpec(name="post", command=["x"], screen=False), MCPServerSpec(name="other", command=["y"])])
    assert [(s.name, s.screen) for s in load_specs(path)] == [("post", False), ("other", True)]
