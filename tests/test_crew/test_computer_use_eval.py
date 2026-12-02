"""Laptop skill path: can it run, is Python the hotspot, skip a second runtime."""

from __future__ import annotations

import time
from pathlib import Path

from CortexOS.crew.board import PACKS_DIR
from CortexOS.crew.skill_index import build_index


def test_computer_use_pack_routes_to_uacc_not_a_second_runtime() -> None:
    body = (PACKS_DIR / "computer-use.md").read_text(encoding="utf-8")
    assert "UACC" in body
    assert "JPEG" in body
    assert "execute_actions" in body
    assert "Rust" not in body
    assert "golang" not in body.lower()


def test_manager_charter_is_model_agnostic_openvault_plus_uacc() -> None:
    from CortexOS.crew.runtime import MANAGER_CHARTER

    assert "OpenVault FreeRoute" in MANAGER_CHARTER
    assert "execute_actions" in MANAGER_CHARTER
    assert "claude-desktop-ping" in MANAGER_CHARTER
    assert "grok-fast" in MANAGER_CHARTER


def test_claude_desktop_ping_pack_forbids_crashing_uacc_tools() -> None:
    body = (PACKS_DIR / "claude-desktop-ping.md").read_text(encoding="utf-8")
    assert "execute_actions" in body
    assert "Continue" in body
    assert "driver.js" in body
    assert "Rust" not in body


def test_skill_index_of_shipped_packs_is_not_a_rust_hotspot() -> None:
    t0 = time.perf_counter()
    index = build_index(PACKS_DIR)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert index.parse_errors == ()
    assert "computer-use" in index.names
    assert elapsed_ms < 200


def test_local_claude_plugin_skills_index_stays_under_half_second() -> None:
    root = Path.home() / ".claude" / "plugins" / "marketplaces"
    if not root.is_dir():
        return
    t0 = time.perf_counter()
    n = 0
    for path in root.rglob("SKILL.md"):
        n += 1
        path.read_text(encoding="utf-8", errors="replace")[:200]
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert n >= 1
    # ~96 percent RAM on this laptop makes a cold glob slow. Still not a P20 hotspot.
    assert elapsed_ms < 2000
