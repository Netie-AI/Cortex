"""HTTP surface: health, spaces, roles, a scripted turn. No live model."""

from __future__ import annotations

import os
import asyncio
import time
from collections.abc import Iterator
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.llm import LLMResult
from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeLLM


@pytest.fixture()
def client(settings, crew_env) -> Iterator[SimpleNamespace]:
    fake = FakeLLM()
    app = create_app(settings, llm_chat=fake)
    with TestClient(app) as tc:
        yield SimpleNamespace(http=tc, llm=fake, app=app, crew=app.state.crew)


def test_health_and_roles_and_spaces(client) -> None:
    health = client.http.get("/crew/health").json()
    assert health["ok"] is True
    assert health["provider"]["label"] == "explicit"
    assert health["chosen"]["label"] == "explicit"
    assert health["chosen"]["connector"]
    assert health["refused"] is None
    assert health["computer_control"] is False
    assert health["grok_offloaded"] is True
    assert health["grok_autostart"] is False
    assert health["openvault"]["ok"] is False
    roles = client.http.get("/crew/roles").json()
    names = {r["name"] for r in roles}
    assert {"Ticket", "PRD", "Epic", "Gate", "Watchdog"} <= names
    assert all(r.get("kind") == "capability" for r in roles)
    detected = client.http.get("/crew/detect", params={"q": "write a PRD"}).json()
    assert detected["spawn"] is True
    assert any(c["name"] == "PRD" for c in detected["capabilities"])
    pong = client.http.get(
        "/crew/detect",
        params={"q": "Reply with exactly the word pong and do not spawn agents."},
    ).json()
    assert pong["spawn"] is False
    assert pong["pattern"] == "single_agent"
    plugs = client.http.get("/crew/connectors").json()
    assert any(p["slug"] == "openvault" for p in plugs)
    imported = client.http.post(
        "/crew/import", json={"title": "Dump", "text": "# user\nhi\n# assistant\nhey"}
    ).json()
    assert imported["count"] == 2
    msgs = client.http.get(f"/crew/spaces/{imported['space']['id']}/messages").json()
    assert msgs[-1]["content"] == "hey"
    created = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    assert created["title"] == "HQ"
    listed = client.http.get("/crew/spaces").json()
    assert created["id"] in {s["id"] for s in listed}
    assert imported["space"]["id"] in {s["id"] for s in listed}


def test_post_message_returns_run_and_writes_assistant(client) -> None:
    client.llm.manager.append(LLMResult(text="Ready."))
    space = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    posted = client.http.post(
        f"/crew/spaces/{space['id']}/messages", json={"text": "hello"}
    ).json()
    assert "run_id" in posted
    deadline = time.time() + 5
    while client.crew.runtime._space_run.get(space["id"]):
        if time.time() > deadline:
            raise AssertionError("run did not finish")
        time.sleep(0.02)
    msgs = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[-1]["content"] == "Ready."


def test_ui_index_is_served(client) -> None:
    page = client.http.get("/")
    assert page.status_code == 200
    assert "Cortex Crew" in page.text
    assert "Providers / API keys" in page.text
    assert "/crew.css" in page.text
    assert "/tokens.css" in page.text
    assert 'href="/stolen.css"' not in page.text
    assert "Hide spaces" in page.text
    assert "Hide work panel" in page.text
    assert "Plugins" in page.text
    assert "Drop chats" in page.text
    assert "drop-veil" in page.text
    assert "Import chats" not in page.text
    assert "Import mail" not in page.text
    assert "Ctrl K" in page.text
    assert "Where should bots run?" in page.text
    assert "This computer" in page.text
    assert "Teach" in page.text
    assert "Collections" in page.text
    assert "Waiting on you" in page.text
    assert "HITL" not in page.text
    assert "Heartbeat / wakes" in page.text
    assert "Needs you" in page.text
    assert "Crew owns leases" in page.text
    assert "Control display-only" in page.text
    assert "Recall payloads are untrusted" in page.text
    assert "Close GitHub issue" in page.text
    assert "Keep open" in page.text
    assert "Crew does not merge PRs" in page.text
    assert "facts.md" in page.text
    assert 'id="memSave"' in page.text
    assert 'id="memExport"' in page.text
    assert "/crew/spaces/" in page.text
    assert 'base + "/search?"' in page.text
    assert "memoryQuery" in page.text
    assert 'filter((m) => m.role === "user")' not in page.text
    assert "No facts in this collection." in page.text
    assert "data-mem-file" in page.text
    assert "facts_survived" in page.text
    assert "cleared.facts_survived" in page.text
    assert "(f.body" in page.text
    assert "data.file" in page.text
    assert "Standing approvals" in page.text
    assert "one-off" in page.text
    assert "circuit-breaker" in page.text
    assert "/crew/approvals" in page.text
    assert "Does not kill Manager" in page.text
    assert "Claim" in page.text
    assert "Release" in page.text
    assert 'encodeURI(ticket)' in page.text
    # A claim/release conflict maps through the reason table and offers no retry.
    assert '"409:/crew/tickets/{id}/claim"' in page.text
    assert 'toast(sayHttpError(resp.status, data, "/crew/tickets/{id}/" + act), "bad");' in page.text
    assert "No silent retry." in page.text
    assert '/crew/tickets/" + encodeURI(ticket) + "/" + act' in page.text
    assert "Control does not assign" in page.text
    assert "Control does not POST assign" in page.text
    assert 'id="assignGo"' in page.text
    assert 'id="assignDest"' in page.text
    assert "/crew/assign" in page.text
    assert "HUMAN_STOP" in page.text
    assert "open GitHub" in page.text
    assert 'id="tabWork"' in page.text
    assert 'data-scope="space"' in page.text
    assert 'data-scope="user"' in page.text
    assert 'data-scope="agent"' in page.text
    assert 'data-scope="run"' in page.text
    assert "class=\"orb\"" in page.text or "class='orb'" in page.text or "class=\"orb " in page.text or "empty--orb" in page.text
    assert "Tickets" in page.text
    assert "Auto-detect" in page.text
    assert "Spawn the " not in page.text
    assert "Spawn teammate" in page.text
    assert "Clear chat" in page.text
    assert "active / idle / waiting / goal" in page.text
    assert "Ask the Manager. Type / for commands, @ for a teammate." in page.text
    assert 'id="suggest"' in page.text
    assert "/crew/commands" in page.text
    assert "crew-draft-menu" in page.text
    assert "Login or 2FA. Take over this computer." in page.text
    assert "Done, I logged in" in page.text
    assert "class=\"takeover\"" in page.text or 'class="takeover"' in page.text
    assert "role-chip--hit" in page.text or "Templates, not a roster" in page.text
    assert "Draft skill" in page.text
    assert "Tickets" in page.text
    assert "Voice" in page.text
    assert "matchMedia" in page.text
    assert "/v1/belt" in page.text
    assert "/crew/spaces/" in page.text
    assert "/threads" in page.text
    assert "switchboard" in page.text
    assert "thread--dead" in page.text
    assert "thread--waiting" in page.text
    assert 'id="a2aPending"' in page.text
    assert "ask-card" in page.text
    assert "ask-card--waiting" in page.text
    assert "hop--pending" in page.text
    assert 'id="spawnGoal"' in page.text
    assert 'data-act="wait"' in page.text
    assert 'data-act="idle"' in page.text
    assert 'kind: "waiting", busy: false' in page.text
    assert "life-wait" in page.text
    assert "function lifeChip" in page.text
    assert "Cancel never kills Manager" in page.text
    stolen = client.http.get("/stolen.css")
    assert stolen.status_code == 410
    tokens = client.http.get("/tokens.css")
    assert tokens.status_code == 200
    assert b"--crew-control-h-default" in tokens.content
    css = client.http.get("/crew.css")
    assert css.status_code == 200
    assert b"--spaces-w" in css.content
    assert b"agent-progress" in css.content
    assert b"belt--shut" in css.content
    assert b"needs-you" in css.content
    assert b"role-chip--hit" in css.content
    assert b"pointer-events: none" in css.content
    assert b"drop-veil" in css.content
    assert b".orb" in css.content
    assert b"scope-chip" in css.content
    assert b"crew-draft-menu" in css.content
    assert b".thread" in css.content
    assert b"thread--dead" in css.content
    assert b"thread--waiting" in css.content
    assert b"ask-card" in css.content
    assert b"dest-chip" in css.content
    assert b"msg--ask" in css.content
    assert b"hop--pending" in css.content
    assert b"claim.life-stopped" in css.content
    assert b"claim.life-waiting" in css.content
    assert b"claim.life-active" in css.content
    assert b"--rail-ground" not in css.content
    assert b"--rk-page" not in css.content
    desk = client.http.get("/crew/desk").json()
    assert desk["ok"] is True
    assert "auto-merge" in desk["law"]
    assert desk["cursor"]["model"] == "grok-4.6"
    assert desk["prs"]["prs"] == []
    assert "usage" in desk
    assert desk["usage"]["llm_calls"] == 0
    assert "id=\"usageChip\"" in page.text
    assert "id=\"routePick\"" in page.text
    assert "data-arm-slug" in page.text
    assert "vault-armed" in page.text
    assert "/crew/connectors/" in page.text
    assert "unarmed" in page.text
    assert "via " in page.text
    usage = client.http.get("/crew/usage").json()
    assert usage["llm_calls"] == 0
    assert "tokens" in usage


def test_keys_get_never_returns_secrets(client) -> None:
    body = client.http.get("/crew/keys").json()
    assert "ANTHROPIC_API_KEY" in {f["key"] for f in body["fields"]}
    for field in body["fields"]:
        assert set(field) <= {"key", "label", "hint"}
    for flag in body["status"].values():
        assert set(flag) == {"configured"}
    assert body["status"]["CREW_MODEL"]["configured"] is True


def test_keys_post_without_the_vault_keeps_no_key(client) -> None:
    """Round four: OpenVault is the one vault. Before, the key fell back to this process and a file."""
    from CortexOS.crew.keys import KNOWN, save, status

    saved = client.http.post(
        "/crew/keys",
        json={"keys": {"CREW_MODEL": "x/y", "OPENROUTER_API_KEY": "sk-or-test-not-real"}},
    ).json()
    assert saved["status"]["OPENROUTER_API_KEY"]["configured"] is False
    assert saved["status"]["CREW_MODEL"]["configured"] is True, "a setting is not a secret"
    assert "sk-or-test-not-real" not in str(saved)
    assert status()["fields"]["OPENROUTER_API_KEY"]["configured"] is False
    assert os.environ.get("OPENROUTER_API_KEY") is None
    kept = [p for p in client.crew.settings.data_dir.rglob("*") if p.is_file() and b"sk-or-test" in p.read_bytes()]
    assert kept == []
    save(client.crew.settings.data_dir, {k: "" for k in KNOWN})


def test_pin_and_per_turn_refuse_without_fallback(client) -> None:
    pinned = client.http.post("/crew/providers", json={"provider": "anthropic"}).json()
    assert pinned["ok"] is False
    assert pinned["refused"]
    assert "no silent fallback" in pinned["refused"]
    space = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    posted = client.http.post(
        f"/crew/spaces/{space['id']}/messages",
        json={"text": "hello", "provider": "anthropic"},
    ).json()
    assert "error" in posted
    assert "no silent fallback" in posted["error"]
    msgs = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    assert msgs[-1]["role"] == "system"
    assert "anthropic" in msgs[-1]["content"]
    client.http.post("/crew/providers", json={"provider": ""})


def test_arm_api_connector_fail_closed_when_vault_off(client) -> None:
    resp = client.http.post("/crew/connectors/groq/arm", json={"armed": True})
    assert resp.status_code == 409
    assert "no silent fallback" in resp.json()["detail"]
    grok = client.http.post("/crew/connectors/grok/arm", json={"armed": True})
    assert grok.status_code == 409
    assert "OFFLOADED" in grok.json()["detail"]
    unknown = client.http.post("/crew/connectors/not-a-plug/arm", json={"armed": True})
    assert unknown.status_code == 409


def test_providers_surface_chosen_route(client) -> None:
    body = client.http.get("/crew/providers").json()
    assert body["chosen"]["label"] == "explicit"
    assert body["chosen"]["model"] == "test/fake-model"
    assert body["refused"] is None
    assert body["chain"][0]["armed"] is True


def test_computer_control_arm_is_refused(client) -> None:
    resp = client.http.post("/crew/mcp/uacc/arm", json={"armed": True})
    assert resp.status_code == 403
    assert "computer control is off" in resp.json()["detail"] or "CORTEX_COMPUTER_CONTROL" in resp.json()["detail"]
    host = client.http.post("/crew/computer", json={"host": "this-pc"})
    assert host.status_code == 403
    mail = client.http.post(
        "/crew/import/mail",
        json={"title": "x.eml", "text": "From: a@b\nSubject: Gate fail\n\nCI red on main."},
    ).json()
    assert mail["ok"] is True
    assert "Gate fail" in mail["subject"]
    hits = client.http.get("/crew/search?q=Gate").json()
    assert any(h["kind"] in {"space", "message"} for h in hits)


def test_belt_and_wakes_are_get_only_and_skip_cortex_ping(client) -> None:
    """Control probes these. POST stays 405. Belt does not ping Cortex."""
    wakes = client.http.get("/crew/wakes").json()
    assert wakes["ok"] is True
    assert wakes["wakes"] == []
    belt = client.http.get("/v1/belt").json()
    alt = client.http.get("/crew/belt").json()
    assert belt == alt
    assert belt["bus"] == "github-issues"
    assert belt["converse"] is True
    assert belt["cortex"] == {"ok": False, "detail": "not probed"}
    assert belt["plan_for_next"]["decides_work_shape"] is False
    assert belt["wakes"] == []
    assert belt["queue"] == {"pending": 0, "leased": 0, "done": 0, "dead": 0}
    assert "tickets" in belt and "items" in belt["tickets"]
    assert belt["assignments"] == []
    assert belt["leases"] == []
    assert "Control does not assign" in belt["assign_owner"]
    assert belt["assign_map"]["control"] == "display-only"
    assert belt["assign_map"]["execute"] == "POST /crew/assign"
    assert {d["id"] for d in belt["assign_map"]["destinations"]} >= {
        "crew",
        "claude_code",
        "claude_app",
        "cursor_cloud",
        "local_model",
        "airgpt",
    }
    assert "Control does not lease" in belt["lease_owner"]
    assert client.http.post("/crew/wakes", json={"kind": "timer"}).status_code == 405
    assert client.http.post("/v1/belt", json={"wake": "x"}).status_code == 405
    assert client.http.post("/crew/belt", json={"ticket": "x"}).status_code == 405
    client.crew.wakes.arm("timer", "morning brief")
    client.crew.queue.enqueue("ticket", {"ticket": "Cortex#97"})
    armed = client.http.get("/crew/wakes").json()
    assert armed["wakes"][0]["note"] == "morning brief"
    live = client.http.get("/v1/belt").json()
    assert live["wakes"][0]["note"] == "morning brief"
    assert live["queue"]["pending"] == 1


def test_assign_http_crew_live_unarmed_refuse_no_second_vault(client) -> None:
    listed = client.http.get("/crew/assign").json()
    assert listed["ok"] is True
    assert listed["control"] == "display-only"
    assert listed["execute"] == "POST /crew/assign"
    assert "OpenVault" in listed["vault"]
    ids = [d["id"] for d in listed["destinations"]]
    assert ids == [
        "crew",
        "claude_code",
        "claude_app",
        "cursor_cloud",
        "local_model",
        "airgpt",
    ]
    space = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    live = client.http.post(
        "/crew/assign",
        json={
            "destination": "crew",
            "space_id": space["id"],
            "brief": "hold the line",
            "name": "Scout",
        },
    )
    assert live.status_code == 200
    body = live.json()
    assert body["ok"] is True
    assert body["destination"] == "crew"
    assert body["executed"] is True
    assert body["agent"]["name"] == "Scout"
    agents = client.http.get(f"/crew/spaces/{space['id']}/agents").json()
    assert any(a["name"] == "Scout" and a["goal_text"] == "hold the line" for a in agents)
    unarmed = client.http.post(
        "/crew/assign", json={"destination": "local_model", "brief": "run locally"}
    )
    assert unarmed.status_code == 409
    detail = unarmed.json()["detail"]
    assert "no silent fallback" in detail
    missing = client.http.post(
        "/crew/assign",
        json={"destination": "crew", "space_id": space["id"], "name": "Scout"},
    )
    assert missing.status_code == 400
    assert "brief" in missing.json()["detail"].lower()
    data_dir = client.crew.settings.data_dir
    assert not (data_dir / "keys.json").is_file()
    assert not (data_dir / "vault.json").is_file()
    assert not (data_dir / "openvault.json").is_file()
    assert client.http.post("/v1/belt", json={"destination": "crew"}).status_code == 405


def test_tickets_skills_and_voice(client, tmp_path, monkeypatch) -> None:
    claims = tmp_path / "CLAIMS.json"
    claims.write_text(
        '{"tickets":[{"ticket":"FF-03","role":"UNSEATED","may_write":false,"owner_pr":"x#41"}]}',
        encoding="utf-8",
    )
    monkeypatch.setenv("CREW_CLAIMS", str(claims))
    monkeypatch.setenv("CREW_RUNTIME", str(tmp_path / "RUNTIME.md"))
    board = client.http.get("/crew/tickets").json()
    assert board["ok"] is True
    assert board["unseated"] == 1
    assert board["tickets"][0]["ticket"] == "FF-03"
    assert board["assignments"] == []
    assert board["issues"] == []
    assert board["issues_ok"] is False
    assert "cloud agent" in board["law"]
    saved = client.http.post(
        "/crew/skills", json={"title": "monday-briefing", "body": "Goal:\nDo not spawn a cloud swarm.\n"}
    ).json()
    assert saved["ok"] is True
    skills = client.http.get("/crew/skills").json()
    assert any(s["title"] == "monday-briefing" for s in skills)
    voice = client.http.get("/crew/voice").json()
    assert voice["available"] is False
    assert "fake speech" in voice["reason"]


def test_ticket_claim_is_local_assign_and_refuses_seated(
    client, tmp_path, monkeypatch
) -> None:
    claims = tmp_path / "CLAIMS.json"
    claims.write_text(
        '{"tickets":[{"ticket":"Netie-AI/Cortex#128","owner_pr":"Netie-AI/Cortex#128","role":"SEATED"}]}',
        encoding="utf-8",
    )
    monkeypatch.setenv("CREW_CLAIMS", str(claims))
    space = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    seated = client.http.post(
        "/crew/tickets/claim",
        json={
            "spec": "Netie-AI/Cortex#128",
            "space_id": space["id"],
            "name": "Scout",
        },
    )
    assert seated.status_code == 409
    assert "SEATED" in seated.json()["detail"]
    blocked = client.http.post(
        "/crew/tickets/release",
        json={
            "spec": "Netie-AI/Cortex#128",
            "space_id": space["id"],
            "name": "Scout",
        },
    )
    assert blocked.status_code == 409
    claims.write_text('{"tickets":[]}', encoding="utf-8")
    client.llm.manager.append(LLMResult(text="Scout is on the ticket."))
    client.llm.teammate.append(LLMResult(text="Working Netie-AI/Cortex#162."))
    ok = client.http.post(
        "/crew/tickets/claim",
        json={
            "spec": "Netie-AI/Cortex#162",
            "space_id": space["id"],
            "name": "Scout",
        },
    ).json()
    assert ok["ok"] is True
    assert ok.get("run_id")
    assert "CLAIMS" in ok["law"]
    deadline = time.time() + 20
    while client.crew.runtime._space_run.get(space["id"]):
        if time.time() > deadline:
            raise AssertionError("assign run did not finish")
        time.sleep(0.05)
    painted = " ".join(
        str(m.get("content") or "")
        for m in client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    )
    assert "Working Netie-AI/Cortex#162." in painted
    board = client.http.get("/crew/tickets").json()
    assert board["assignments"][0]["spec"] == "Netie-AI/Cortex#162"
    assert board["assignments"][0]["agent"] == "Scout"
    belt = client.http.get("/v1/belt").json()
    assert belt["assignments"][0]["agent"] == "Scout"
    dropped = client.http.post(
        "/crew/tickets/release",
        json={
            "spec": "Netie-AI/Cortex#162",
            "space_id": space["id"],
            "name": "Scout",
        },
    ).json()
    assert dropped["ok"] is True
    assert client.http.get("/crew/tickets").json()["assignments"] == []


def test_ticket_lease_claim_release_ttl_and_conflicts(
    client, tmp_path, monkeypatch
) -> None:
    claims = tmp_path / "CLAIMS.json"
    claims.write_text(
        '{"tickets":['
        '{"ticket":"Netie-AI/Cortex#128","owner_pr":"Netie-AI/Cortex#128","role":"SEATED"},'
        '{"ticket":"Netie-AI/Cortex#199","role":"UNSEATED","repo":"Netie-AI/Cortex"}'
        "]}",
        encoding="utf-8",
    )
    monkeypatch.setenv("CREW_CLAIMS", str(claims))
    seated_path = "/crew/tickets/" + quote("Netie-AI/Cortex#128", safe="/") + "/claim"
    seated = client.http.post(seated_path, json={"worker": "Scout"})
    assert seated.status_code == 409
    assert "SEATED" in seated.json()["detail"]

    spec = "Netie-AI/Cortex#199"
    path = "/crew/tickets/" + quote(spec, safe="/") + "/claim"
    rel = "/crew/tickets/" + quote(spec, safe="/") + "/release"
    missing_worker = client.http.post(path, json={"worker": ""})
    assert missing_worker.status_code == 400
    claimed = client.http.post(path, json={"worker": "Scout", "ttl_s": 120})
    assert claimed.status_code == 200
    body = claimed.json()
    assert body["ok"] is True
    assert body["id"] == spec
    assert body["worker"] == "Scout"
    assert body["ttl_s"] == 120
    assert body["until"] > 0
    assert "CLAIMS" in body["law"]
    belt = client.http.get("/v1/belt").json()
    alt = client.http.get("/crew/belt").json()
    assert belt == alt
    assert belt["queue"]["leased"] == 1
    assert belt["leases"][0]["worker"] == "Scout"
    assert belt["leases"][0]["id"] == spec
    assert "Control does not lease" in belt["lease_owner"]
    assert any(row.get("lease", {}).get("worker") == "Scout" for row in belt["tickets"]["items"])
    board = client.http.get("/crew/tickets").json()
    assert board["leases"][0]["worker"] == "Scout"
    clash = client.http.post(path, json={"worker": "Gate"})
    assert clash.status_code == 409
    assert "held by Scout" in clash.json()["detail"]
    forbidden = client.http.post(rel, json={"worker": "Gate"})
    assert forbidden.status_code == 403
    dropped_lease = client.http.post(rel, json={"worker": "Scout"})
    assert dropped_lease.status_code == 200
    assert dropped_lease.json()["ok"] is True
    empty = client.http.post(rel, json={"worker": "Scout"})
    assert empty.status_code == 409
    simple = client.http.post(
        "/crew/tickets/FF-03/claim", json={"name": "Watchdog", "ttl_s": 30}
    )
    assert simple.status_code == 200
    assert simple.json()["worker"] == "Watchdog"
    assert client.http.get("/v1/belt").json()["queue"]["leased"] == 1


def test_tickets_lists_fetched_github_issues_minus_claims(
    client, tmp_path, monkeypatch
) -> None:
    from CortexOS.crew import github as github_mod

    claims = tmp_path / "CLAIMS.json"
    claims.write_text(
        '{"tickets":[{"ticket":"Netie-AI/Cortex#128","owner_pr":"Netie-AI/Cortex#128","role":"SEATED"}]}',
        encoding="utf-8",
    )
    monkeypatch.setenv("CREW_CLAIMS", str(claims))
    monkeypatch.setattr(
        github_mod,
        "list_open_issues",
        lambda **_k: {
            "ok": True,
            "detail": "",
            "issues": [
                {
                    "spec": "Netie-AI/Cortex#128",
                    "title": "seated",
                    "seated": True,
                    "ready": False,
                },
                {
                    "spec": "Netie-AI/Cortex#164",
                    "repo": "Netie-AI/Cortex",
                    "number": 164,
                    "title": "fetch hud",
                    "seated": False,
                    "ready": True,
                },
            ],
        },
    )
    board = client.http.get("/crew/tickets").json()
    specs = [row["spec"] for row in board["issues"]]
    assert "Netie-AI/Cortex#128" not in specs
    assert board["issues"][0]["spec"] == "Netie-AI/Cortex#164"
    assert board["issues"][0]["ready"] is True
    assert board["issues_ok"] is True
    belt = client.http.get("/v1/belt").json()
    ready = [row for row in belt["tickets"]["items"] if row.get("ready")]
    assert any(
        row.get("spec") == "Netie-AI/Cortex#164" or row.get("title") == "fetch hud"
        for row in ready
    )
    assert not any(row.get("ready") and row.get("number") == 128 for row in belt["tickets"]["items"])


def test_operator_can_choose_runtime_backend(client) -> None:
    health = client.http.get("/crew/health").json()
    runtime = health["runtime"]
    assert runtime["backend"] == "laptop"
    assert runtime["flag"] == "CREW_CF_COMPUTER"
    assert runtime["cf_computer"] is False
    assert runtime["production"] is False
    assert runtime["preview"] is True
    assert "token" not in runtime
    listed = client.http.get("/crew/runtime").json()
    assert listed == runtime
    switched = client.http.post("/crew/runtime", json={"backend": "cloudflare-computer"}).json()
    assert switched["ok"] is True
    assert switched["backend"] == "cloudflare-computer"
    assert switched["production"] is False
    assert client.http.get("/crew/runtime").json()["backend"] == "cloudflare-computer"
    back = client.http.post("/crew/runtime", json={"backend": "laptop"}).json()
    assert back["backend"] == "laptop"
    bad = client.http.post("/crew/runtime", json={"backend": "firecracker"})
    assert bad.status_code == 400


def test_commands_autocomplete_and_mention_targets(client) -> None:
    body = client.http.get("/crew/commands").json()
    slashes = {c["slash"] for c in body["commands"]}
    assert {"desk", "board", "estate", "ship_gate", "spawn", "kill", "done"} <= slashes
    # /build is a desk bind now (skill build + named verify); bare /build still
    # loads the pack. Shipped packs stay listed as skills under their own slug.
    build = next(c for c in body["commands"] if c["slash"] == "build")
    assert build["kind"] == "desk" and build["action"] == "build_issue"
    assert any(c["kind"] == "skill" and c["slash"] == "ship" for c in body["commands"])
    assert any(c["kind"] == "desk" and c["slash"] == "scale" for c in body["commands"])
    assert any(c["kind"] == "routine" for c in body["commands"])
    names = {m["name"] for m in body["mentions"]}
    assert "Manager" in names
    assert "PRD" in names
    desk = client.http.get("/crew/commands", params={"q": "/desk"}).json()
    assert desk["commands"][0]["action"] == "desk_status"
    space = client.http.post("/crew/spaces", json={"title": "Mentions"}).json()
    posted = client.http.post(
        f"/crew/spaces/{space['id']}/messages", json={"text": "/desk"}
    ).json()
    assert posted.get("run_id") is None
    assert posted.get("command") == "desk"
    msgs = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    assert [m["role"] for m in msgs] == ["user", "tool"]
    assert msgs[0]["meta"]["a2a"]["from"] == "operator"
    assert msgs[0]["meta"]["a2a"]["to"] == "Manager"
    assert msgs[1]["meta"]["tool"] == "desk_status"
    role_hit = client.http.post(
        f"/crew/spaces/{space['id']}/messages", json={"text": "@PRD draft it"}
    ).json()
    assert "run_id" in role_hit
    lined = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    users = [m for m in lined if m["role"] == "user"]
    assert users[-1]["meta"]["a2a"]["to"] == "PRD"
    assert users[-1]["meta"]["mentions"][0]["kind"] == "role"


def test_operator_life_routes_spawn_kill_clear(client) -> None:
    space = client.http.post("/crew/spaces", json={"title": "Life"}).json()
    spawned = client.http.post(
        f"/crew/spaces/{space['id']}/agents",
        json={"name": "Scout", "brief": "hold the line", "mode": "goal", "goal": "hold the line"},
    ).json()
    assert spawned["ok"] is True
    scout = spawned["agent"]
    assert scout["mode"] == "goal"
    assert scout["status"] == "goal"
    assert scout["goal_text"] == "hold the line"
    listed = client.http.get(f"/crew/spaces/{space['id']}/agents").json()
    assert any(a["name"] == "Scout" and a["status"] == "goal" for a in listed)

    client.http.post(
        f"/crew/spaces/{space['id']}/messages",
        json={"text": "throw away"},
    )
    # The scripted model is empty; wait until the space is idle so clear
    # does not race a finishing run.
    deadline = time.time() + 5
    while client.crew.runtime._space_run.get(space["id"]):
        if time.time() > deadline:
            break
        time.sleep(0.02)
    cleared = client.http.post(f"/crew/spaces/{space['id']}/clear").json()
    assert cleared["ok"] is True
    msgs = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    assert not any(m["role"] == "user" for m in msgs)
    after = client.http.get(f"/crew/spaces/{space['id']}/agents").json()
    keeper = next(a for a in after if a["name"] == "Scout")
    assert keeper["mode"] == "goal"
    assert keeper["goal_text"] == "hold the line"
    assert keeper["status"] == "goal"

    saved = client.http.post(
        f"/crew/spaces/{space['id']}/memory",
        json={
            "name": "crew-port",
            "description": "which port crew listens on",
            "body": "8020",
        },
    ).json()
    assert saved["ok"] is True
    listed_mem = client.http.get(f"/crew/spaces/{space['id']}/memory").json()
    assert listed_mem["file"] == "facts.md"
    assert listed_mem["facts"][0]["name"] == "crew-port"
    client.http.post(
        f"/crew/spaces/{space['id']}/messages",
        json={"text": "throw away"},
    )
    deadline = time.time() + 5
    while client.crew.runtime._space_run.get(space["id"]):
        if time.time() > deadline:
            break
        time.sleep(0.02)
    client.http.post(f"/crew/spaces/{space['id']}/clear")
    after_clear = client.http.get(f"/crew/spaces/{space['id']}/memory").json()
    assert after_clear["facts"][0]["body"] == "8020"
    exported = client.http.get(f"/crew/spaces/{space['id']}/memory/export").json()
    assert exported["filename"] == "facts.md"
    assert "# Crew facts" in exported["markdown"]
    assert "8020" in exported["markdown"]
    page = client.http.get("/")
    assert "facts.md" in page.text
    assert 'id="memory"' in page.text

    killed = client.http.post(
        f"/crew/spaces/{space['id']}/agents/{scout['id']}/kill",
        json={"reason": "operator killed"},
    ).json()
    assert killed["ok"] is True
    assert killed["agent"]["status"] == "stopped"
    assert "operator killed" in killed["agent"]["stop_reason"]
    refuse = client.http.post(
        f"/crew/spaces/{space['id']}/agents/{scout['id']}/accept",
        json={"brief": "nope"},
    )
    assert refuse.status_code == 400
    assert "DENIED" in refuse.json()["detail"]


def test_operator_life_spawn_wait_stop_idle(client) -> None:
    space = client.http.post("/crew/spaces", json={"title": "LifePath"}).json()
    sid = space["id"]
    spawned = client.http.post(
        f"/crew/spaces/{sid}/agents",
        json={"name": "Scout", "brief": "watch", "mode": "active"},
    ).json()
    assert spawned["ok"] is True
    scout = spawned["agent"]
    waiting = client.http.post(f"/crew/spaces/{sid}/agents/{scout['id']}/wait")
    assert waiting.status_code == 200
    body = waiting.json()
    assert body["agent"]["status"] == "waiting"
    listed = client.http.get(f"/crew/spaces/{sid}/agents").json()
    row = next(a for a in listed if a["name"] == "Scout")
    assert row["status"] == "waiting"

    stopped = client.http.post(f"/crew/spaces/{sid}/agents/{scout['id']}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["agent"]["status"] == "idle"

    idled = client.http.post(f"/crew/spaces/{sid}/agents/{scout['id']}/idle")
    assert idled.status_code == 200
    assert idled.json()["agent"]["status"] == "idle"

    keeper = client.http.post(
        f"/crew/spaces/{sid}/agents",
        json={
            "name": "Keeper",
            "brief": "hold",
            "mode": "goal",
            "goal": "hold the line",
        },
    ).json()["agent"]
    assert keeper["status"] == "goal"
    keep_idle = client.http.post(f"/crew/spaces/{sid}/agents/{keeper['id']}/idle")
    assert keep_idle.status_code == 200
    parked = keep_idle.json()["agent"]
    assert parked["status"] == "idle"
    assert parked["mode"] == "goal"
    assert parked["goal_text"] == "hold the line"

    toggled = client.http.post(
        f"/crew/spaces/{sid}/agents/{keeper['id']}/mode",
        json={"mode": "goal"},
    )
    assert toggled.status_code == 200
    assert toggled.json()["agent"]["goal_text"] == "hold the line"

    mgr = next(a for a in client.http.get(f"/crew/spaces/{sid}/agents").json() if a["name"] == "Manager")
    refuse_wait = client.http.post(f"/crew/spaces/{sid}/agents/{mgr['id']}/wait")
    assert refuse_wait.status_code == 400
    assert "DENIED" in refuse_wait.json()["detail"]
    refuse_idle = client.http.post(f"/crew/spaces/{sid}/agents/{mgr['id']}/idle")
    assert refuse_idle.status_code == 400
    assert "DENIED" in refuse_idle.json()["detail"]
    refuse_stop = client.http.post(f"/crew/spaces/{sid}/agents/{mgr['id']}/stop")
    assert refuse_stop.status_code == 400
    assert "DENIED" in refuse_stop.json()["detail"]


def test_collection_memory_api_survives_clear_and_does_not_dual_write(client) -> None:
    space = client.http.post("/crew/spaces", json={"title": "Collections"}).json()
    sid = space["id"]
    saved = client.http.post(
        f"/crew/spaces/{sid}/memory",
        json={
            "name": "tz",
            "description": "founder timezone",
            "body": "MYT",
            "scope": "user",
        },
    ).json()
    assert saved["ok"] is True
    assert saved["scope"] == "user"
    assert saved["owner"] == "operator"

    listed = client.http.get(f"/crew/spaces/{sid}/memory", params={"scope": "user"}).json()
    assert listed["scope"] == "user"
    assert listed["owner"] == "operator"
    assert listed["file"] == "facts.md"
    assert listed["facts"][0]["name"] == "tz"
    assert listed["facts"][0]["body"] == "MYT"

    space_listed = client.http.get(f"/crew/spaces/{sid}/memory").json()
    assert space_listed["scope"] == "space"
    assert space_listed["facts"] == []

    searched = client.http.get(
        f"/crew/spaces/{sid}/memory/search",
        params={"scope": "user", "q": "timezone"},
    ).json()
    assert searched["query"] == "timezone"
    assert searched["facts"][0]["name"] == "tz"

    for scope, body in (
        ("agent", "keep answers short"),
        ("run", "CREW-MEMORY-API"),
    ):
        row = client.http.post(
            f"/crew/spaces/{sid}/memory",
            json={
                "name": "note",
                "description": f"{scope} notebook",
                "body": body,
                "scope": scope,
            },
        ).json()
        assert row["ok"] is True
        assert row["scope"] == scope

    client.http.post(
        f"/crew/spaces/{sid}/messages",
        json={"text": "throw away"},
    )
    deadline = time.time() + 5
    while client.crew.runtime._space_run.get(sid):
        if time.time() > deadline:
            break
        time.sleep(0.02)
    cleared = client.http.post(f"/crew/spaces/{sid}/clear").json()
    assert cleared["ok"] is True

    for scope, expected in (
        ("user", "MYT"),
        ("agent", "keep answers short"),
        ("run", "CREW-MEMORY-API"),
    ):
        after = client.http.get(
            f"/crew/spaces/{sid}/memory", params={"scope": scope}
        ).json()
        assert after["facts"][0]["body"] == expected

    exported = client.http.get(
        f"/crew/spaces/{sid}/memory/export", params={"scope": "user"}
    ).json()
    assert exported["filename"] == "user-operator.md"
    assert exported["scope"] == "user"
    assert "# Crew facts" in exported["markdown"]
    assert "scope: user" in exported["markdown"]
    assert "MYT" in exported["markdown"]

    forgotten = client.http.delete(
        f"/crew/spaces/{sid}/memory/tz", params={"scope": "user"}
    ).json()
    assert forgotten["ok"] is True
    empty = client.http.get(f"/crew/spaces/{sid}/memory", params={"scope": "user"}).json()
    assert empty["facts"] == []

    bad = client.http.post(
        f"/crew/spaces/{sid}/memory",
        json={"name": "x", "description": "nope", "body": "x", "scope": "global"},
    )
    assert bad.status_code == 400
    assert "space, user, agent or run" in bad.json()["detail"]

    missing = client.http.get("/crew/spaces/no-such-space/memory/search", params={"q": "x"})
    assert missing.status_code == 404

    page = client.http.get("/")
    assert 'base + "/search?"' in page.text
    assert "memoryQuery" in page.text
    assert 'filter((m) => m.role === "user")' not in page.text
    claims = list(client.crew.settings.data_dir.rglob("CLAIMS.json"))
    assert claims == []


def _wait_space_idle(client, space_id: str, seconds: float = 5.0) -> None:
    deadline = time.time() + seconds
    while client.crew.runtime._space_run.get(space_id):
        if time.time() > deadline:
            break
        time.sleep(0.02)


def test_clear_does_not_wipe_facts(client) -> None:
    """R-0001: Clear drops transcript only. facts.md stays on disk and in the clear envelope."""
    space = client.http.post("/crew/spaces", json={"title": "Facts survive"}).json()
    sid = space["id"]
    saved = client.http.post(
        f"/crew/spaces/{sid}/memory",
        json={
            "name": "crew-port",
            "description": "which port crew listens on",
            "body": "8020",
        },
    ).json()
    assert saved["ok"] is True
    assert saved["file"] == "facts.md"
    user_saved = client.http.post(
        f"/crew/spaces/{sid}/memory",
        json={
            "name": "tz",
            "description": "founder timezone",
            "body": "MYT",
            "scope": "user",
        },
    ).json()
    assert user_saved["ok"] is True

    client.http.post(f"/crew/spaces/{sid}/messages", json={"text": "throw away"})
    _wait_space_idle(client, sid)
    cleared = client.http.post(f"/crew/spaces/{sid}/clear").json()
    assert cleared["ok"] is True
    assert cleared["transcript_cleared"] is True
    assert cleared["facts_survived"] is True
    assert cleared["memory"]["file"] == "facts.md"
    assert cleared["memory"]["facts"][0]["name"] == "crew-port"
    assert cleared["memory"]["facts"][0]["body"] == "8020"
    user_row = next(row for row in cleared["collections"] if row["scope"] == "user")
    assert user_row["facts"][0]["body"] == "MYT"

    msgs = client.http.get(f"/crew/spaces/{sid}/messages").json()
    assert not any(m["role"] == "user" for m in msgs)
    assert any("facts.md stayed" in (m.get("content") or "") for m in msgs)

    listed = client.http.get(f"/crew/spaces/{sid}/memory").json()
    assert listed["facts"][0]["body"] == "8020"
    user_listed = client.http.get(
        f"/crew/spaces/{sid}/memory", params={"scope": "user"}
    ).json()
    assert user_listed["facts"][0]["body"] == "MYT"

    facts_path = (
        client.crew.settings.data_dir / "spaces" / sid / "memory" / "facts.md"
    )
    assert facts_path.is_file()
    assert "8020" in facts_path.read_text(encoding="utf-8")
    # user scope lives outside the space since HARNESS-02, so clear cannot reach it
    user_facts = (
        client.crew.settings.data_dir / "users" / "operator" / "memory" / "facts.md"
    )
    assert "MYT" in user_facts.read_text(encoding="utf-8")
    assert list(client.crew.settings.data_dir.rglob("CLAIMS.json")) == []


def test_user_memory_saved_in_one_space_is_searched_from_another(client) -> None:
    """HARNESS-02 accept over HTTP: scope=user is the same collection in every space."""
    a = client.http.post("/crew/spaces", json={"title": "Space A"}).json()["id"]
    b = client.http.post("/crew/spaces", json={"title": "Space B"}).json()["id"]
    saved = client.http.post(
        f"/crew/spaces/{a}/memory",
        json={
            "name": "report-currency",
            "description": "currency the founder reads reports in",
            "body": "MYR, not USD",
            "scope": "user",
            "owner": "jian",
        },
    ).json()
    assert saved["ok"] is True

    found = client.http.get(
        f"/crew/spaces/{b}/memory/search",
        params={"q": "currency reports", "scope": "user", "owner": "jian"},
    ).json()
    assert [f["body"] for f in found["facts"]] == ["MYR, not USD"]
    assert found["scope"] == "user"
    assert found["owner"] == "jian"
    # space scope in B does not see it
    space_b = client.http.get(f"/crew/spaces/{b}/memory/search", params={"q": "currency"}).json()
    assert space_b["facts"] == []


def test_export_markdown(client) -> None:
    """GET /memory/export is the operator facts.md download after list/save/search."""
    space = client.http.post("/crew/spaces", json={"title": "Export md"}).json()
    sid = space["id"]
    client.http.post(
        f"/crew/spaces/{sid}/memory",
        json={
            "name": "crew-port",
            "description": "which port crew listens on",
            "body": "8020",
        },
    )
    searched = client.http.get(
        f"/crew/spaces/{sid}/memory/search", params={"q": "port"}
    ).json()
    assert searched["facts"][0]["name"] == "crew-port"
    exported = client.http.get(f"/crew/spaces/{sid}/memory/export").json()
    assert exported["filename"] == "facts.md"
    assert exported["scope"] == "space"
    assert exported["markdown"].startswith("# Crew facts")
    assert "## crew-port" in exported["markdown"]
    assert "8020" in exported["markdown"]

    client.http.post(f"/crew/spaces/{sid}/messages", json={"text": "throw away"})
    _wait_space_idle(client, sid)
    client.http.post(f"/crew/spaces/{sid}/clear")
    after = client.http.get(f"/crew/spaces/{sid}/memory/export").json()
    assert after["filename"] == "facts.md"
    assert "8020" in after["markdown"]

    page = client.http.get("/")
    assert 'id="memory"' in page.text
    assert 'id="memExport"' in page.text
    assert "data-mem-file" in page.text
    assert "facts_survived" in page.text
    assert "/memory/export" in page.text
    assert "(f.body" in page.text


def test_threads_hud_paints_pending_and_dead_on_switchboard(client) -> None:
    """GET /spaces/{id}/threads is a view over messages + live asks, not a second bus."""
    from CortexOS.crew import a2a

    space = client.http.post("/crew/spaces", json={"title": "Wire"}).json()
    missing = client.http.get("/crew/spaces/no-such-space/threads")
    assert missing.status_code == 404
    crew = client.crew
    mgr = crew.runtime.ensure_manager(space["id"])
    scout = crew.store.upsert_agent(space["id"], "Scout", role_prompt="scout the brief.")
    ask = crew.store.add_message(
        space["id"],
        "agent",
        "what did you find?",
        agent_id=mgr["id"],
        to_agent_id=scout["id"],
        meta={"a2a": {"kind": a2a.ASK, "from": "Manager", "to": "Scout", "reply_to": None}},
    )

    async def _arm() -> None:
        crew.runtime.switch.open_ask(mgr["id"], scout["id"], ask["id"])

    asyncio.run(_arm())
    body = client.http.get(f"/crew/spaces/{space['id']}/threads").json()
    assert body["bus"] == "switchboard"
    assert body["pending"] == 1
    assert body["waiting"] == 1
    assert body["threads"][0]["id"] == ask["id"]
    assert body["threads"][0]["status"] == a2a.WAITING
    assert body["threads"][0]["hops"] == []
    assert body["asks"][0]["from"] == "Manager"
    assert body["asks"][0]["to"] == "Scout"
    assert body["asks"][0]["kind"] == a2a.ASK

    crew.store.add_message(
        space["id"],
        "system",
        "Manager was waiting on Scout, which stopped running.",
        agent_id=scout["id"],
        to_agent_id=mgr["id"],
        meta={
            "a2a": {
                "kind": a2a.NO_ANSWER,
                "from": "Scout",
                "to": "Manager",
                "reply_to": ask["id"],
                "status": a2a.DEAD,
            }
        },
    )
    crew.runtime.switch.abandon(scout["id"], "Scout stopped running")
    dead = client.http.get(f"/crew/spaces/{space['id']}/threads").json()
    assert dead["pending"] == 0
    assert dead["waiting"] == 0
    assert dead["dead"] == 1
    assert dead["threads"][0]["status"] == a2a.DEAD
    tape = client.http.get(f"/crew/spaces/{space['id']}/messages").json()
    assert tape[0]["meta"]["a2a"]["kind"] == a2a.ASK
    assert tape[-1]["meta"]["a2a"]["status"] == a2a.DEAD


def test_approvals_ladder_is_server_sot(client) -> None:
    snap = client.http.get("/crew/approvals").json()
    assert snap["mode"] == "one-off"
    assert snap["allow"] == {}
    assert "circuit-breaker" in snap["law"]
    standing = client.http.put("/crew/approvals", json={"mode": "standing"}).json()
    assert standing["mode"] == "standing"
    bad = client.http.put("/crew/approvals", json={"mode": "always"})
    assert bad.status_code == 400

    space = client.http.post("/crew/spaces", json={"title": "HQ"}).json()
    pending = client.crew.store.create_confirm(
        space["id"], run_id=None, agent_id=None, tool="uacc.click", args={"x": 1}
    )
    decided = client.http.post(
        f"/crew/confirms/{pending['id']}", json={"approved": True}
    ).json()
    assert decided["approvals"]["allow"]["uacc.click"] == "standing"

    for _ in range(3):
        row = client.crew.store.create_confirm(
            space["id"], run_id=None, agent_id=None, tool="uacc.click", args={}
        )
        client.http.post(f"/crew/confirms/{row['id']}", json={"approved": False})
    tripped = client.http.get("/crew/approvals").json()
    assert tripped["mode"] == "one-off"
    assert "uacc.click" in tripped["circuit"]
    assert "uacc.click" not in tripped["allow"]

    revoked = client.http.post("/crew/approvals/revoke", json={}).json()
    assert revoked["allow"] == {}
    assert revoked["circuit"] == {}
    assert revoked["mode"] == "one-off"

