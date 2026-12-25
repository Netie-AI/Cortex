"""The compaction writer (#508): archive first, floor second, never a hole.

Asserts on the archive file's rows, the transcript the operator sees, and the
prompt the model is actually given (CLAUDE.md section 8).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from CortexOS.crew import compact
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.store import CrewStore
from tests.test_crew.conftest import wait_run_done


def _fill(store: CrewStore, space_id: str, n: int, size: int) -> list[dict]:
    rows = []
    for i in range(n):
        role = "user" if i % 2 == 0 else "assistant"
        rows.append(store.add_message(space_id, role, f"turn-{i:03d} " + "x" * size))
    return rows


def test_under_budget_writes_nothing(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    _fill(store, sid, 4, 10)
    done = compact.compact_space(store, tmp_path, sid, budget=10_000)
    assert not done.wrote
    assert store.compaction_floor(sid) == 0
    assert not compact.archive_root(tmp_path, sid).exists()


def test_over_budget_archives_whole_rows_then_sets_the_floor(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    # 300 KB rows: bigger than the workspace's 256 KB write cap on purpose
    rows = _fill(store, sid, 12, 300_000)
    done = compact.compact_space(store, tmp_path, sid, budget=600_000, keep_tail=4)
    assert done.wrote
    d = done.decision
    assert d.drop_count == len(done.archived_ids) > 0
    archived = compact.read_archive(tmp_path, sid, done.archive)
    assert [r["id"] for r in archived] == [r["id"] for r in rows[: d.drop_count]]
    # nothing truncated: every archived body is byte-identical to the store row
    assert [r["content"] for r in archived] == [r["content"] for r in rows[: d.drop_count]]
    assert store.compaction_floor(sid) == rows[d.drop_count - 1]["seq"] == done.floor
    # the tail survives above the floor
    above = store.list_messages(sid, after=done.floor)
    assert [r["id"] for r in above] == [r["id"] for r in rows[d.drop_count :]]
    assert len(above) >= 4


def test_a_second_pass_only_looks_above_the_floor(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    _fill(store, sid, 12, 4000)
    first = compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert first.wrote
    again = compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert not again.wrote  # already under budget above the floor
    _fill(store, sid, 12, 4000)
    second = compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert second.wrote
    a = compact.read_archive(tmp_path, sid, first.archive)
    b = compact.read_archive(tmp_path, sid, second.archive)
    assert a[-1]["seq"] < b[0]["seq"]  # contiguous, no overlap, no gap
    assert b[0]["seq"] == a[-1]["seq"] + 1


def test_crash_before_the_floor_leaves_a_duplicate_never_a_hole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    _fill(store, sid, 12, 4000)

    def boom(*_a: object, **_k: object) -> None:
        raise OSError("disk went away")

    monkeypatch.setattr(store, "add_compaction", boom)
    with pytest.raises(OSError):
        compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert store.compaction_floor(sid) == 0  # no floor: nothing hidden
    files = list(compact.archive_root(tmp_path, sid).glob("*.jsonl"))
    assert len(files) == 1
    monkeypatch.undo()
    done = compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert done.wrote and store.compaction_floor(sid) == done.floor
    assert len(list(compact.archive_root(tmp_path, sid).glob("*.jsonl"))) == 2


def test_rows_gone_underneath_refuses_without_a_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    _fill(store, sid, 12, 4000)
    monkeypatch.setattr(store, "messages_by_ids", lambda _sid, ids: [])
    with pytest.raises(compact.CompactionError) as exc:
        compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4)
    assert "nothing archived" in str(exc.value)
    assert store.compaction_floor(sid) == 0
    assert not list(compact.archive_root(tmp_path, sid).glob("*.jsonl"))


def test_clear_drops_the_floor_because_seq_restarts(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    sid = store.create_space("S")["id"]
    _fill(store, sid, 12, 4000)
    assert compact.compact_space(store, tmp_path, sid, budget=8000, keep_tail=4).wrote
    store.clear_messages(sid)
    assert store.compaction_floor(sid) == 0
    fresh = store.add_message(sid, "user", "after clear")
    assert fresh["seq"] == 1
    assert [m["content"] for m in store.list_messages(sid, after=store.compaction_floor(sid))] == [
        "after clear"
    ]


def test_budget_env_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CONTEXT_BUDGET_TOKENS", "5")
    assert compact.budget_tokens() == compact.MIN_BUDGET_TOKENS
    monkeypatch.setenv("CREW_CONTEXT_BUDGET_TOKENS", "not-a-number")
    assert compact.budget_tokens() == compact.DEFAULT_BUDGET_TOKENS
    monkeypatch.setenv("CREW_CONTEXT_BUDGET_TOKENS", "120000")
    assert compact.budget_tokens() == 120_000


@pytest.mark.asyncio
async def test_a_run_over_budget_compacts_and_the_model_sees_the_pointer(
    rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CREW_CONTEXT_BUDGET_TOKENS", "2000")
    space = rig.store.create_space("Long")
    sid = space["id"]
    for i in range(20):
        rig.store.add_message(sid, "user", f"OLD-{i:02d} " + "y" * 800)
        rig.store.add_message(sid, "assistant", f"ack {i}")
    rig.llm.manager.append(LLMResult(text="Answered from recent context."))
    await rig.runtime.on_user_message(sid, "what now?")
    await wait_run_done(rig.runtime, sid)

    msgs = rig.store.list_messages(sid, limit=10_000)
    notes = [m["content"] for m in msgs if m["role"] == "system" and "Compacted" in m["content"]]
    assert len(notes) == 1
    assert "archive/compaction-" in notes[0]
    assert msgs[-1]["content"] == "Answered from recent context."

    prompt = rig.llm.calls[0]["messages"]
    text = json.dumps(prompt)
    assert "[compacted]" in text
    assert "OLD-00" not in text  # archived turns are out of the prompt
    assert "what now?" in text  # the live question is in

    comp = rig.store.list_compactions(sid)
    archived = compact.read_archive(rig.settings.data_dir, sid, comp[-1]["archive"])
    assert archived[0]["content"].startswith("OLD-00 ")
