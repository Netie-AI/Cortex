"""#507 through the runtime: teammates edit the same file in their own worktrees,
the Manager compares and picks. Asserts on the transcript the operator sees and
on the files that result (CLAUDE.md section 8), with a scripted fake model."""

from __future__ import annotations

import re
import shutil
from typing import Any

import pytest

from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.sandbox_settings import TEAMMATE_WS_SHARED, TEAMMATE_WS_WORKTREE
from CortexOS.crew.workspace import workspace_for
from CortexOS.crew.worktrees import worktrees_for
from tests.test_crew.conftest import FakeLLM, wait_run_done

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(shutil.which("git") is None, reason="git not installed"),
]

_NAME_RE = re.compile(r"^You are (\S+), a teammate")


def _tc(tool: str, n: int = 0, **args: object) -> ToolCall:
    return ToolCall(id=f"c-{tool}-{n}", name=tool, args=dict(args))


class PerTeammateLLM(FakeLLM):
    """Teammate scripts keyed by the name in their charter, so concurrent loops are deterministic."""

    def __init__(self) -> None:
        super().__init__()
        self.by_name: dict[str, list[LLMResult]] = {}
        self.tools_seen: dict[str, list[str]] = {}

    async def __call__(self, model: str, messages: list[dict[str, Any]], **kw: Any) -> LLMResult:
        head = str(messages[0].get("content", "")) if messages else ""
        who = "Manager" if head.startswith("You are the Manager") else ""
        match = _NAME_RE.match(head)
        if match:
            who = match.group(1)
        names = [t["function"]["name"] for t in (kw.get("tools") or [])]
        self.tools_seen.setdefault(who, names)
        if who in self.by_name:
            self.calls.append({"model": model, "messages": messages, "tools": kw.get("tools")})
            queue = self.by_name[who]
            return queue.pop(0) if queue else LLMResult(text="(no script)", model=model)
        return await super().__call__(model, messages, **kw)


def _use(rig: Any, llm: PerTeammateLLM) -> None:
    rig.llm = llm
    rig.runtime._llm = llm


async def test_teammates_edit_same_file_in_worktrees_manager_compares_and_picks(rig) -> None:
    rig.runtime.sandbox_settings.teammate_workspace = TEAMMATE_WS_WORKTREE
    llm = PerTeammateLLM()
    _use(rig, llm)
    space = rig.store.create_space("Build")
    sid = space["id"]

    llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("ws_write", path="app/config.py", content="LIMIT = 10\nMODE = 'safe'\n")]),
            LLMResult(tool_calls=[_tc("spawn_agent", 1, name="alice", brief="raise LIMIT to 25")]),
            LLMResult(tool_calls=[_tc("spawn_agent", 2, name="bob", brief="raise LIMIT to 99")]),
            LLMResult(tool_calls=[_tc("wait_for_replies", 1, timeout_seconds=5)]),
            LLMResult(tool_calls=[_tc("wait_for_replies", 2, timeout_seconds=5)]),
            LLMResult(tool_calls=[_tc("ws_compare")]),
            LLMResult(tool_calls=[_tc("ws_pick", name="bob")]),
            LLMResult(text="Compared alice (25) and bob (99); picked bob. LIMIT is now 99."),
        ]
    )
    llm.by_name["alice"] = [
        LLMResult(tool_calls=[_tc("ws_edit", path="app/config.py", old="LIMIT = 10", new="LIMIT = 25")]),
        LLMResult(tool_calls=[_tc("ws_read", path="app/config.py")]),
        LLMResult(tool_calls=[_tc("finish", summary="alice set LIMIT = 25")]),
    ]
    llm.by_name["bob"] = [
        LLMResult(tool_calls=[_tc("ws_edit", path="app/config.py", old="LIMIT = 10", new="LIMIT = 99")]),
        LLMResult(tool_calls=[_tc("ws_read", path="app/config.py")]),
        LLMResult(tool_calls=[_tc("finish", summary="bob set LIMIT = 99")]),
    ]

    await rig.runtime.on_user_message(sid, "two takes on the limit, then pick one")
    await wait_run_done(rig.runtime, sid)

    agents = {a["name"]: a for a in rig.store.list_agents(sid)}
    msgs = rig.store.list_messages(sid)
    tool_msgs = [m for m in msgs if m["role"] == "tool"]

    def tool_text(tool: str, agent: str | None = None) -> list[str]:
        return [
            m["content"]
            for m in tool_msgs
            if (m["meta"] or {}).get("tool") == tool
            and (agent is None or m.get("agent_id") == agents[agent]["id"])
        ]

    # Each teammate edited the same file and read back only its own change.
    assert tool_text("ws_edit", "alice") == ["wrote app/config.py (25 bytes)"]
    assert tool_text("ws_edit", "bob") == ["wrote app/config.py (25 bytes)"]
    (alice_read,) = tool_text("ws_read", "alice")
    (bob_read,) = tool_text("ws_read", "bob")
    assert "LIMIT = 25" in alice_read and "99" not in alice_read
    assert "LIMIT = 99" in bob_read and "25" not in bob_read

    # The Manager saw both candidates side by side.
    (compare,) = tool_text("ws_compare")
    assert "## alice" in compare and "## bob" in compare
    assert "+LIMIT = 25" in compare and "+LIMIT = 99" in compare
    assert "M app/config.py +1 -1" in compare

    (pick,) = tool_text("ws_pick")
    assert pick.startswith("Picked bob (the whole branch) into the space workspace: app/config.py.")

    # What the operator reads, and the files that resulted.
    final = [m for m in msgs if m["role"] == "assistant"][-1]["content"]
    assert "picked bob" in final.lower()
    base = workspace_for(rig.settings.data_dir, sid).root
    assert (base / "app/config.py").read_text() == "LIMIT = 99\nMODE = 'safe'\n"
    trees = worktrees_for(rig.settings.data_dir, sid)
    assert (trees.path_for(agents["alice"]["id"]) / "app/config.py").read_text() == "LIMIT = 25\nMODE = 'safe'\n"

    # Tool offers: compare/pick are the Manager's; teammates are told about their worktree.
    assert {"ws_compare", "ws_pick"} <= set(llm.tools_seen["Manager"])
    assert "ws_compare" not in llm.tools_seen["alice"] and "ws_pick" not in llm.tools_seen["alice"]


async def test_shared_mode_is_the_default_and_offers_no_pick(rig) -> None:
    assert rig.runtime.sandbox_settings.teammate_workspace == TEAMMATE_WS_SHARED
    llm = PerTeammateLLM()
    _use(rig, llm)
    space = rig.store.create_space("Shared")
    sid = space["id"]
    llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("spawn_agent", 1, name="carol", brief="write a note")]),
            LLMResult(tool_calls=[_tc("wait_for_replies", 1, timeout_seconds=5)]),
            LLMResult(tool_calls=[_tc("ws_pick", name="carol")]),
            LLMResult(text="carol wrote the shared note."),
        ]
    )
    llm.by_name["carol"] = [
        LLMResult(tool_calls=[_tc("ws_write", path="note.md", content="shared\n")]),
        LLMResult(tool_calls=[_tc("finish", summary="done")]),
    ]
    await rig.runtime.on_user_message(sid, "note please")
    await wait_run_done(rig.runtime, sid)

    base = workspace_for(rig.settings.data_dir, sid).root
    assert (base / "note.md").read_text() == "shared\n"  # unchanged behaviour: straight to the space
    assert not (base / ".git").exists()
    assert "ws_pick" not in llm.tools_seen["Manager"]
    picks = [m["content"] for m in rig.store.list_messages(sid) if (m["meta"] or {}).get("tool") == "ws_pick"]
    assert picks and picks[0].startswith("DENIED: ws_pick is the Manager's tool and needs")


async def test_teammate_cannot_pick_its_own_work(rig) -> None:
    rig.runtime.sandbox_settings.teammate_workspace = TEAMMATE_WS_WORKTREE
    llm = PerTeammateLLM()
    _use(rig, llm)
    space = rig.store.create_space("Self")
    sid = space["id"]
    llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("spawn_agent", 1, name="dave", brief="edit then try to merge")]),
            LLMResult(tool_calls=[_tc("wait_for_replies", 1, timeout_seconds=5)]),
            LLMResult(text="dave's work is waiting for a pick."),
        ]
    )
    llm.by_name["dave"] = [
        LLMResult(tool_calls=[_tc("ws_write", path="x.md", content="dave\n")]),
        LLMResult(tool_calls=[_tc("ws_pick", name="dave")]),
        LLMResult(tool_calls=[_tc("finish", summary="tried")]),
    ]
    await rig.runtime.on_user_message(sid, "go")
    await wait_run_done(rig.runtime, sid)

    picks = [m["content"] for m in rig.store.list_messages(sid) if (m["meta"] or {}).get("tool") == "ws_pick"]
    assert picks and picks[0].startswith("DENIED")
    assert not (workspace_for(rig.settings.data_dir, sid).root / "x.md").exists()
