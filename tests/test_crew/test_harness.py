"""Wave execution and gated tools (web_fetch, run_tests)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from CortexOS.crew import policy
from CortexOS.crew.approvals import MODE_STANDING, ApprovalBook
from CortexOS.crew.dispatch import (
    MAX_IN_FLIGHT,
    DispatchRefused,
    WorkItem,
    plan,
    plan_for_run,
)
from CortexOS.crew.harness import (
    pytest_argv,
    run_tests,
    run_waves,
    web_fetch,
)
from CortexOS.crew.llm import LLMResult, ToolCall
from tests.test_crew.conftest import wait_run_done


def _tc(tool: str, **args: object) -> ToolCall:
    return ToolCall(id=f"c-{tool}", name=tool, args=dict(args))


def _item(item_id: str, *deps: str) -> WorkItem:
    return WorkItem(id=item_id, description=item_id, depends_on=tuple(deps))


def test_plan_still_refuses_width_four() -> None:
    """Cap-2 on plan() is unchanged; execution uses plan_for_run."""
    with pytest.raises(DispatchRefused) as exc:
        plan([_item("a")], max_parallel=4)
    assert "ceiling of 2" in str(exc.value)
    assert MAX_IN_FLIGHT == 2


def test_plan_for_run_ten_at_four_is_three_waves() -> None:
    built = plan_for_run([_item(f"t{i}") for i in range(10)], max_parallel=4)
    assert [w.ids for w in built.waves] == [
        ("t0", "t1", "t2", "t3"),
        ("t4", "t5", "t6", "t7"),
        ("t8", "t9"),
    ]
    assert built.width == 4
    assert len(built.waves) == 3


def test_plan_for_run_refuses_over_the_seat_ceiling() -> None:
    with pytest.raises(DispatchRefused) as exc:
        plan_for_run([_item("a")], max_parallel=9)
    assert "9" in str(exc.value)
    assert "run ceiling of 8" in str(exc.value)


@pytest.mark.asyncio
async def test_ten_tasks_limit_four_run_in_three_real_waves() -> None:
    items = [_item(f"t{i}") for i in range(10)]
    current = 0
    peak = 0
    lock = asyncio.Lock()

    async def worker(item: WorkItem) -> str:
        nonlocal current, peak
        async with lock:
            current += 1
            peak = max(peak, current)
        await asyncio.sleep(0.03)
        async with lock:
            current -= 1
        return f"ok {item.id}"

    ran = await run_waves(items, max_parallel=4, worker=worker)
    assert ran.waves_run == 3
    assert ran.item_count == 10
    assert ran.max_parallel == 4
    assert peak == 4
    assert [t.ids for t in ran.timings] == [
        ("t0", "t1", "t2", "t3"),
        ("t4", "t5", "t6", "t7"),
        ("t8", "t9"),
    ]
    for later, earlier in zip(ran.timings[1:], ran.timings[:-1], strict=True):
        assert later.started >= earlier.ended
    for i in range(10):
        assert f"t{i}: ok t{i}" in ran.answer
    assert ran.answer.count("\n") == 9
    assert "ran 10 item(s) in 3 wave(s), cap 4" in ran.render()


@pytest.mark.asyncio
async def test_manager_run_waves_returns_one_merged_answer(rig) -> None:
    current = 0
    peak = 0
    lock = asyncio.Lock()

    async def worker(item: WorkItem) -> str:
        nonlocal current, peak
        async with lock:
            current += 1
            peak = max(peak, current)
        await asyncio.sleep(0.02)
        async with lock:
            current -= 1
        return f"ok {item.id}"

    rig.runtime.wave_worker = worker
    items = [{"id": f"t{i}", "description": f"task {i}"} for i in range(10)]
    space = rig.store.create_space("HQ")
    rig.llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("run_waves", items=items, max_parallel=4)]),
            LLMResult(text="Ten tasks finished as one merged answer."),
        ]
    )
    await rig.runtime.on_user_message(space["id"], "run ten tasks")
    await wait_run_done(rig.runtime, space["id"])
    tools = [
        m
        for m in rig.store.list_messages(space["id"])
        if m["role"] == "tool" and (m.get("meta") or {}).get("tool") == "run_waves"
    ]
    assert tools
    body = tools[0]["content"]
    assert "3 wave" in body
    assert "cap 4" in body
    for i in range(10):
        assert f"t{i}:" in body
    assert peak == 4
    answer = [m for m in rig.store.list_messages(space["id"]) if m["role"] == "assistant"][-1]
    assert "merged" in answer["content"].lower() or "ten tasks" in answer["content"].lower()


@pytest.mark.asyncio
async def test_deny_path_blocks_web_fetch_and_run_tests(rig, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    def boom_fetch(*_a: object, **_k: object) -> str:
        ran.append("web_fetch")
        raise AssertionError("web_fetch ran while denied")

    def boom_tests(*_a: object, **_k: object) -> str:
        ran.append("run_tests")
        raise AssertionError("run_tests ran while denied")

    monkeypatch.setattr("CortexOS.crew.harness.web_fetch", boom_fetch)
    monkeypatch.setattr("CortexOS.crew.harness.run_tests", boom_tests)

    space = rig.store.create_space("HQ")
    rig.llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("web_fetch", url="https://example.com/")]),
            LLMResult(tool_calls=[_tc("run_tests", path="tests/test_crew/test_dispatch.py")]),
            LLMResult(text="Both tools were denied."),
        ]
    )
    await rig.runtime.on_user_message(space["id"], "fetch and test")
    await wait_run_done(rig.runtime, space["id"])
    tools = [m for m in rig.store.list_messages(space["id"]) if m["role"] == "tool"]
    bodies = "\n".join(str(m["content"]) for m in tools)
    assert tools
    assert "DENIED" in bodies
    assert ran == []
    for tool in ("web_fetch", "run_tests"):
        decision, reason = policy.decide(tool, server=None, armed=False, master_on=False)
        assert decision != policy.ALLOW
        assert "gated tool" in reason
    answer = [m for m in rig.store.list_messages(space["id"]) if m["role"] == "assistant"][-1]
    assert "denied" in answer["content"].lower()


@pytest.mark.asyncio
async def test_standing_grant_allows_web_fetch(rig, monkeypatch: pytest.MonkeyPatch) -> None:
    book = ApprovalBook()
    book.set_mode(MODE_STANDING)
    book.record_approve("web_fetch")
    rig.runtime.approvals = book
    called: list[str] = []

    def fake_fetch(url: str, *, max_chars: int = 12000) -> str:  # noqa: ARG001
        called.append(url)
        return "example page body"

    monkeypatch.setattr("CortexOS.crew.harness.web_fetch", fake_fetch)
    space = rig.store.create_space("HQ")
    rig.llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("web_fetch", url="https://example.com/")]),
            LLMResult(text="Fetched example page body."),
        ]
    )
    await rig.runtime.on_user_message(space["id"], "fetch it")
    await wait_run_done(rig.runtime, space["id"])
    assert called == ["https://example.com/"]
    tools = [m for m in rig.store.list_messages(space["id"]) if m["role"] == "tool"]
    assert tools and "example page body" in tools[0]["content"]


def test_gated_tools_are_confirm_not_allow() -> None:
    for tool in ("web_fetch", "run_tests"):
        decision, reason = policy.decide(tool, server=None, armed=False, master_on=False)
        assert decision == policy.CONFIRM
        assert "gated tool" in reason
        assert tool not in policy.INTERNAL_TOOLS
        assert tool in policy.GATED_TOOLS


def test_pytest_argv_stays_under_tests() -> None:
    argv = pytest_argv("tests/test_crew/test_dispatch.py")
    assert argv[1:4] == ["-m", "pytest", "tests/test_crew/test_dispatch.py"]
    with pytest.raises(Exception, match="tests/"):
        pytest_argv("/etc/passwd")
    with pytest.raises(Exception, match="tests/"):
        pytest_argv("CortexOS/crew/runtime.py")
    with pytest.raises(Exception, match=r"\.\."):
        pytest_argv("tests/../secrets")
    with pytest.raises(Exception, match="refused character"):
        pytest_argv("tests/foo;rm")


def test_run_tests_uses_injected_runner_and_scrubs_nothing_into_stdout() -> None:
    seen: dict[str, object] = {}

    def fake_runner(argv: list[str], *, cwd: str, env: dict[str, str], timeout: float) -> object:
        seen["argv"] = argv
        seen["cwd"] = cwd
        seen["env"] = env
        seen["timeout"] = timeout
        return SimpleNamespace(returncode=0, stdout="1 passed", stderr="")

    text = run_tests("tests/test_crew/test_dispatch.py", runner=fake_runner)
    assert "exit 0" in text
    assert "1 passed" in text
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert argv[1:3] == ["-m", "pytest"]
    env = seen["env"]
    assert isinstance(env, dict)
    assert "OPENAI_API_KEY" not in env or not env.get("OPENAI_API_KEY")


def test_web_fetch_forces_public_only() -> None:
    seen: dict[str, object] = {}

    def fake_fetch(**kwargs: object) -> dict[str, object]:
        seen.update(kwargs)
        return {"ok": True, "title": "Hi", "text": "body", "url": kwargs.get("url")}

    text = web_fetch("https://example.com/", fetch_fn=fake_fetch)
    assert "Hi" in text and "body" in text
    assert seen["public_only"] is True
    assert seen["url"] == "https://example.com/"
