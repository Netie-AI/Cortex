"""P16 veto hooks and the context-pressure cap.

Observers stay fire-and-forget. Only HookVeto blocks, and only from the veto
registry, after the existing deny gates and before the tool runs.
"""

from __future__ import annotations

import json

import pytest

from CortexOS.agent_sdk import (
    AgentActor,
    HookVeto,
    SdkDenied,
    call_action,
    check_veto,
    clear_agent_hooks,
    register_agent_hook,
    register_veto_hook,
)
from CortexOS.agent_sdk.hooks import last_veto_verdict

STEWARD = AgentActor(actor="agent_steward", role="steward")
VIEWER = AgentActor(actor="agent_viewer", role="viewer")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    clear_agent_hooks()
    monkeypatch.delenv("CORTEX_CONTEXT_PRESSURE_MAX", raising=False)
    yield
    clear_agent_hooks()


@pytest.fixture
def ledger_db(tmp_path, monkeypatch):
    db = tmp_path / "ops.db"
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    monkeypatch.setenv("DMS_OPS_DB", str(db))
    return db


def _patch_runner(monkeypatch):
    calls: list[tuple] = []

    def _run(*args, **kwargs):
        calls.append((args, kwargs))
        return {"ok": True, "verdict": "pass"}

    monkeypatch.setattr("netie.execution.tool_runner.run_tool_call", _run)
    return calls


def _denials(db):
    from packs.dms.audit.ledger import list_entries

    return list_entries(db_path=db, event_type="action.tool_call_denied")


def _act(ledger_db, params, *, confirmed=True, actor=STEWARD, run_id="hk"):
    return call_action(
        "export_pptx",
        params,
        actor=actor,
        confirmed=confirmed,
        run_id=run_id,
        db_path=ledger_db,
        pack="dms",
    )


def test_observer_exception_does_not_block(ledger_db, monkeypatch):
    calls = _patch_runner(monkeypatch)

    def boom(ctx):
        raise RuntimeError("bad observer")

    def veto_as_observer(ctx):
        raise HookVeto("observers cannot veto", "observer")

    seen: list[set[str]] = []
    register_agent_hook("before_action", lambda ctx: seen.append(set(ctx)))
    register_agent_hook("before_action", boom)
    register_agent_hook("after_action", veto_as_observer)
    res = _act(ledger_db, {"title": "Resilient"}, run_id="obs")
    assert res["ok"] is True
    assert len(calls) == 1
    assert seen == [{"action_id", "actor", "role", "confirmed"}]


def test_hook_veto_blocks_before_run_tool_call(ledger_db, monkeypatch):
    calls = _patch_runner(monkeypatch)
    seen_before: list[str] = []
    denied: list[str] = []
    register_agent_hook("before_action", lambda ctx: seen_before.append(ctx["action_id"]))
    register_agent_hook("on_denied", lambda ctx: denied.append(ctx["verdict"]))

    def veto(ctx):
        raise HookVeto("blocked by safety hook", "safety_block")

    register_veto_hook("before_action", veto)
    with pytest.raises(SdkDenied) as exc:
        _act(ledger_db, {"title": "nope"}, run_id="veto1")
    assert exc.value.verdict == "safety_block"
    assert str(exc.value) == "blocked by safety hook"
    assert calls == []
    assert seen_before == []
    assert denied == ["safety_block"]
    events = _denials(ledger_db)
    assert events[-1].payload["verdict"] == "safety_block"
    assert events[-1].payload["reason"] == "blocked by safety hook"
    assert events[-1].payload["tool"] == "export_pptx"


def test_pressure_unset_does_not_block(ledger_db, monkeypatch):
    calls = _patch_runner(monkeypatch)
    fat = {"title": "x" * 4000}
    assert check_veto("before_action", {"params": fat}) is None
    res = _act(ledger_db, fat, run_id="wide")
    assert res["ok"] is True
    assert len(calls) == 1


def test_pressure_set_blocks_oversized_ctx(ledger_db, monkeypatch):
    fat = {"blob": "y" * 500}
    size = len(json.dumps(fat, default=str))
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", str(size))
    assert check_veto("before_action", fat) is None
    assert last_veto_verdict() is None

    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", str(size - 1))
    reason = check_veto("before_action", fat)
    assert reason is not None and "exceeds" in reason
    assert last_veto_verdict() == "context_pressure"

    calls = _patch_runner(monkeypatch)
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", "1000000")
    assert _act(ledger_db, {"title": "ok"}, run_id="under")["ok"] is True
    assert len(calls) == 1

    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", str(size - 1))
    with pytest.raises(SdkDenied) as exc:
        _act(ledger_db, {"title": "z" * 500}, run_id="press")
    assert exc.value.verdict == "context_pressure"
    assert len(calls) == 1
    assert _denials(ledger_db)[-1].payload["verdict"] == "context_pressure"


@pytest.mark.parametrize("raw", ["", "0", "00", "+0", "-3", "nope", "1.5", "  "])
def test_pressure_blank_zero_or_non_integer_does_not_veto(monkeypatch, raw):
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", raw)
    assert check_veto("before_action", {"blob": "q" * 800}) is None
    assert last_veto_verdict() is None


def test_pressure_disabled_values_do_not_block_the_tool(ledger_db, monkeypatch):
    calls = _patch_runner(monkeypatch)
    for raw in ("", "0", "nope"):
        monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", raw)
        res = _act(ledger_db, {"title": "q" * 800}, run_id=f"off-{raw or 'empty'}")
        assert res["ok"] is True
    assert len(calls) == 3


def test_pressure_cap_strips_surrounding_whitespace(monkeypatch):
    fat = {"blob": "w" * 200}
    size = len(json.dumps(fat, default=str))
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", f"  {size - 1}\n")
    reason = check_veto("before_action", fat)
    assert reason is not None
    assert last_veto_verdict() == "context_pressure"


def test_pressure_leading_plus_is_a_positive_integer(monkeypatch):
    fat = {"blob": "p" * 50}
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", "+8")
    reason = check_veto("before_action", fat)
    assert reason is not None
    assert last_veto_verdict() == "context_pressure"


def test_veto_hook_non_hookveto_exception_does_not_block(ledger_db, monkeypatch):
    def boom(ctx):
        raise RuntimeError("veto bug")

    def later(ctx):
        raise HookVeto("still counts", "later_veto")

    register_veto_hook("before_action", boom)
    register_veto_hook("before_action", later)
    assert check_veto("before_action", {"a": 1}) == "still counts"
    assert last_veto_verdict() == "later_veto"

    clear_agent_hooks()
    register_veto_hook("before_action", boom)
    calls = _patch_runner(monkeypatch)
    res = _act(ledger_db, {"title": "goes"}, run_id="swallow")
    assert res["ok"] is True
    assert len(calls) == 1


def test_check_veto_none_when_no_veto_hooks_registered(monkeypatch):
    monkeypatch.setenv("CORTEX_CONTEXT_PRESSURE_MAX", "1")
    assert check_veto("after_action", {"blob": "x" * 2000}) is None
    assert check_veto("on_denied", {"blob": "x" * 2000}) is None
    assert last_veto_verdict() is None


def test_deny_gates_stay_ahead_of_veto(ledger_db):
    hit: list[str] = []

    def veto(ctx):
        hit.append("veto")
        raise HookVeto("should not run", "safety_block")

    register_veto_hook("before_action", veto)
    with pytest.raises(SdkDenied) as rbac:
        _act(ledger_db, {"title": "x"}, actor=VIEWER, confirmed=False, run_id="rbac")
    assert rbac.value.verdict == "rbac"
    with pytest.raises(SdkDenied) as confirm:
        _act(ledger_db, {"title": "x"}, actor=STEWARD, confirmed=False, run_id="confirm")
    assert confirm.value.verdict == "confirm_required"
    assert hit == []
