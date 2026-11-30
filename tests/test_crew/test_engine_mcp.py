from __future__ import annotations

import json
from pathlib import Path

import pytest

from CortexOS.crew.engine_bridge import EngineBridge
from CortexOS.crew.mcp_client import DEFAULT_SPECS, MCPManager, load_specs
from CortexOS.crew.policy import ALLOW, CONFIRM, decide

httpx = pytest.importorskip("httpx")


@pytest.mark.asyncio
async def test_engine_health_401_is_alive() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/engine/activity"
        return httpx.Response(401, json={"detail": "viewer key required"})

    bridge = EngineBridge(
        "http://engine.test",
        "demo",
        transport=httpx.MockTransport(handler),
    )
    probe = await bridge.health()
    assert probe["ok"] is True
    assert probe["status"] == 401


@pytest.mark.asyncio
async def test_offline_engine_is_a_visible_envelope() -> None:
    bridge = EngineBridge("http://127.0.0.1:9", "demo", timeout=1.0)
    envelope = await bridge.ask("how many units?")
    assert envelope["ok"] is False
    assert envelope["badge"] == "engine_offline"
    assert "unreachable" in envelope["answer"].lower()


@pytest.mark.asyncio
async def test_engine_success_keeps_badge_and_audit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/dms/query"
        return httpx.Response(
            200,
            json={
                "answer": "42 units on hand",
                "badge": "governed",
                "audit_id": "audit-9",
                "route": "metric",
                "row_count": 1,
            },
        )

    bridge = EngineBridge(
        "http://engine.test",
        "demo",
        transport=httpx.MockTransport(handler),
    )
    envelope = await bridge.ask("units?")
    assert envelope["ok"] is True
    assert envelope["badge"] == "governed"
    assert envelope["audit_id"] == "audit-9"
    assert envelope["answer"] == "42 units on hand"


def test_default_mcp_catalog_includes_uacc_and_starts_disarmed(tmp_path: Path) -> None:
    path = tmp_path / "mcp_servers.json"
    specs = load_specs(path)
    names = [s.name for s in specs]
    assert names[:3] == ["uacc", "windows-mcp", "computer-control-mcp"]
    assert "netie-kb" in names
    assert all(s.armed is False for s in specs)
    assert {s["name"] for s in DEFAULT_SPECS} == set(names)
    win = next(s for s in DEFAULT_SPECS if s["name"] == "windows-mcp")
    assert "serve" in win["command"]
    uacc = next(s for s in DEFAULT_SPECS if s["name"] == "uacc")
    assert any("uacc-mcp" in str(c) for c in uacc["command"])
    from CortexOS.crew.mcp_client import is_uv_uacc_from_pypi, uacc_command

    assert uacc["command"] == uacc_command()
    if is_uv_uacc_from_pypi(uacc["command"]):
        assert any("mcp<2" in str(c) for c in uacc["command"])
    else:
        assert "--from" not in uacc["command"]
    kb = next(s for s in specs if s.name == "netie-kb")
    assert kb.url == "http://127.0.0.1:8030/mcp"
    assert kb.is_registry is True
    mgr = MCPManager(path, master_on=False)
    status = {row["name"]: row["status"] for row in mgr.status()}
    assert "CORTEX_COMPUTER_CONTROL" in status["uacc"]
    assert "CORTEX_COMPUTER_CONTROL" not in status["netie-kb"]


def test_load_specs_merges_netie_kb_into_old_catalog(tmp_path: Path) -> None:
    path = tmp_path / "mcp_servers.json"
    path.write_text(
        '[{"name":"uacc","command":["uacc-mcp"],"armed":false}]',
        encoding="utf-8",
    )
    names = [s.name for s in load_specs(path)]
    assert names[0] == "uacc"
    assert "netie-kb" in names


def test_load_specs_rewrites_uv_from_uacc_to_installed_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from CortexOS.crew.mcp_client import load_specs as reload_specs

    exe = tmp_path / "uacc-mcp.exe"
    exe.write_text("x", encoding="utf-8")
    monkeypatch.setattr(
        "CortexOS.crew.mcp_client.uacc_command", lambda: [str(exe)]
    )
    path = tmp_path / "mcp_servers.json"
    path.write_text(
        (
            '[{"name":"uacc","command":["uv","tool","run","--from","uacc",'
            '"--with","mcp<2","uacc-mcp"],"armed":true}]'
        ),
        encoding="utf-8",
    )
    specs = reload_specs(path)
    assert specs[0].command == [str(exe)]
    dumped = json.loads(path.read_text(encoding="utf-8"))
    assert dumped[0]["command"] == [str(exe)]


def test_uacc_screenshot_is_read_only_when_armed() -> None:
    decision, _ = decide("screenshot", server="uacc", armed=True, master_on=True)
    assert decision == ALLOW
    decision, _ = decide("click", server="uacc", armed=True, master_on=True)
    assert decision == CONFIRM
    decision, reason = decide("click", server="uacc", armed=True, master_on=False)
    assert decision != ALLOW
    assert "CORTEX_COMPUTER_CONTROL" in reason
