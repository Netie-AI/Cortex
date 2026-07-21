"""Tests for the Netie Memory Protocol v1 layer added to memory_index.py.

Run from the AirGPT directory with the project's myenv interpreter:
    python -m pytest test_memory_protocol.py

Every test isolates memory_index's SQLite store under pytest's tmp_path (see
the `store` fixture) and stubs out `vault` so nothing here ever touches the
real data/ directory.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import memory_index as mi  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """Point memory_index at a throwaway SQLite DB and stub `vault` so no test
    ever writes into the real repo's data/ directory."""
    mem_dir = tmp_path / "memory"
    monkeypatch.setattr(mi, "MEM_DIR", mem_dir)
    monkeypatch.setattr(mi, "DB_PATH", mem_dir / "index.db")
    monkeypatch.setattr(mi, "CHROMA_DIR", mem_dir / "chroma")

    fake_vault = types.ModuleType("vault")
    fake_vault.write_drawer = lambda **kwargs: "stub/drawer.md"
    fake_vault.search_wings = lambda *a, **kw: []
    fake_vault.get_goals = lambda *a, **kw: {}
    fake_vault.list_project_folders = lambda *a, **kw: []
    fake_vault.wing_room_dir = lambda *a, **kw: tmp_path
    monkeypatch.setitem(sys.modules, "vault", fake_vault)

    mi.init()
    return mi


# ---- schema / migration ----


def test_init_creates_protocol_columns(store):
    import sqlite3

    with sqlite3.connect(str(store.DB_PATH)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(memories)").fetchall()}
    for col in ("proto_kind", "confidence", "source_chat_id", "source_turn", "links"):
        assert col in cols


def test_init_is_idempotent(store):
    # calling init() repeatedly (as add_memory/list_memories/etc all do) must
    # not raise even though the protocol columns already exist
    store.init()
    store.init()


def test_add_memory_without_protocol_fields_still_works(store):
    """Existing callers (ai_engine.py, agent_tools.py, db.py, ...) call
    add_memory() without any of the new keyword args — that must keep working
    exactly as before."""
    out = store.add_memory(kind="memory", title="hello", body="world", source="chat_turn")
    assert out["ok"] is True
    item = out["item"]
    assert item["title"] == "hello"
    assert item["body"] == "world"
    # protocol columns present but empty/NULL for a legacy-style write
    assert (item.get("proto_kind") or "") == ""


# ---- to_protocol_entry: protocol-native + legacy migration-on-read ----


def test_protocol_entry_shape(store):
    added = store.add_protocol_memory(kind="preference", text="I always drink coffee first", chat_id="c1", turn=3)
    assert added["ok"] is True
    entry = added["entry"]
    assert entry["v"] == 1
    assert set(entry.keys()) == {"v", "id", "kind", "text", "source", "confidence", "created_at", "updated_at", "tags", "links"}
    assert entry["kind"] == "preference"
    assert entry["text"] == "I always drink coffee first"
    assert entry["source"] == {"chat_id": "c1", "turn": "3"}
    assert 0.0 <= entry["confidence"] <= 1.0
    assert isinstance(entry["tags"], list)
    assert isinstance(entry["links"], list)
    assert isinstance(entry["id"], str) and entry["id"]


def test_invalid_proto_kind_falls_back_to_fact(store):
    added = store.add_protocol_memory(kind="not-a-real-kind", text="whatever")
    assert added["ok"] is True
    assert added["entry"]["kind"] == "fact"


@pytest.mark.parametrize(
    "kind,source,expected",
    [
        ("global_goal", "user", "project"),
        ("next_action", "user", "episode"),
        ("memory", "chat_turn", "episode"),
        ("note", "user", "fact"),
        ("memory", "user", "fact"),
    ],
)
def test_legacy_rows_migrate_on_read(store, kind, source, expected):
    out = store.add_memory(kind=kind, title="t", body="some legacy content here", source=source, session_id=0, project="p")
    item = out["item"]
    entry = store.to_protocol_entry(item)
    assert entry["kind"] == expected
    # legacy rows have no confidence/links written -> tolerant defaults
    assert entry["confidence"] == 0.6
    assert entry["links"] == []


def test_to_protocol_entry_tolerates_missing_row():
    assert mi.to_protocol_entry(None) == {}
    assert mi.to_protocol_entry({}) == {}


# ---- list_protocol_memories ----


def test_list_protocol_memories_filters_by_kind(store):
    store.add_protocol_memory(kind="fact", text="my editor is vim")
    store.add_protocol_memory(kind="skill", text="I know how to write Rust")
    facts = store.list_protocol_memories(proto_kind="fact")
    skills = store.list_protocol_memories(proto_kind="skill")
    assert len(facts) == 1 and facts[0]["kind"] == "fact"
    assert len(skills) == 1 and skills[0]["kind"] == "skill"


# ---- auto_update_from_chat: heuristic extraction ----


def test_auto_update_extracts_preference_fact_project_skill(store):
    chat = (
        "I always drink coffee in the morning. "
        "My favorite editor is vim. "
        "I'm working on a rocket engine simulator. "
        "I know how to write Rust."
    )
    reply = "Got it, noted!"
    results = store.auto_update_from_chat(chat, reply, chat_id="chat-1", turn=1)
    kinds = {r["kind"] for r in results}
    assert "preference" in kinds
    assert "fact" in kinds
    assert "project" in kinds or "skill" in kinds
    for r in results:
        assert r["source"]["chat_id"] == "chat-1"


def test_auto_update_no_matches_returns_empty(store):
    results = store.auto_update_from_chat("hello there, how are you today", "I'm doing fine, thanks", chat_id="c")
    assert results == []


def test_auto_update_dedupes_repeated_turn(store):
    chat = "I always drink coffee in the morning."
    before = len(store.list_memories(limit=200))
    r1 = store.auto_update_from_chat(chat, "", chat_id="c1", turn=1)
    mid = len(store.list_memories(limit=200))
    assert mid == before + len(r1)
    assert len(r1) == 1

    r2 = store.auto_update_from_chat(chat, "", chat_id="c1", turn=2)
    after = len(store.list_memories(limit=200))
    # exact repeat must not create a second row -> matched+bumped instead
    assert after == mid
    assert len(r2) == 1
    assert r2[0]["confidence"] >= r1[0]["confidence"]


def test_auto_update_respects_max_new_cap(store):
    subjects = ["pizza", "hiking", "jazz music", "rainy days", "old books", "long walks", "spicy food", "cold coffee"]
    chat = ". ".join(f"I like {s}" for s in subjects) + "."
    before = len(store.list_memories(limit=200))
    results = store.auto_update_from_chat(chat, "", chat_id="c1", max_new=3)
    after = len(store.list_memories(limit=200))
    assert after - before == 3
    assert len(results) == 3


def test_auto_update_empty_inputs(store):
    assert store.auto_update_from_chat("", "", chat_id="c") == []


# ---- export_markdown ----


def test_export_markdown_has_foldable_sections_per_kind(store):
    store.add_protocol_memory(kind="fact", text="my editor is vim", confidence=0.9, tags=["setup"])
    store.add_protocol_memory(kind="preference", text="I always drink coffee first", confidence=0.7)
    md = store.export_markdown()
    for label in ("Facts", "Preferences", "Projects", "Skills", "Episodes"):
        assert f"## {label}" in md
    assert md.count("<details>") == 5
    assert md.count("</details>") == 5
    assert "my editor is vim" in md
    assert "confidence: 0.90" in md
    assert "setup" in md


def test_export_markdown_empty_store_has_none_placeholders(store):
    md = store.export_markdown()
    assert md.count("_none_") == 5


def test_export_markdown_scope_line(store):
    store.add_protocol_memory(kind="fact", text="scoped fact", project="proj-x")
    md = store.export_markdown(project="proj-x")
    assert "project: `proj-x`" in md


# ---- update_memory: new protocol fields ----


def test_update_memory_confidence_and_links(store):
    added = store.add_protocol_memory(kind="fact", text="my os is windows")
    mid = int(added["entry"]["id"])
    upd = store.update_memory(mid, confidence=1.5, links=["mem-9"])
    assert upd["ok"] is True
    entry = store.to_protocol_entry(upd["item"])
    assert entry["confidence"] == 1.0  # clamped
    assert entry["links"] == ["mem-9"]
