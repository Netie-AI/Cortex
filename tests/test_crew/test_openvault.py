"""OpenVault ingest + routing. No live secrets, no live vault."""

from __future__ import annotations

import pytest

from CortexOS.crew import config, openvault
from CortexOS.crew.llm import LLMError


class _FakeResp:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self) -> dict:
        return self._payload


def test_upsert_skipped_when_openvault_disabled(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    called: list[str] = []

    class Boom:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            called.append("client")

        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def post(self, *a, **k):  # noqa: ANN002, ANN003
            raise AssertionError("must not hit the vault when CREW_OPENVAULT=0")

    monkeypatch.setattr(openvault.httpx, "Client", Boom)
    out = openvault.upsert_env_key("CURSOR_API_KEY", "sk-test-not-real")
    assert out["ok"] is False
    assert out["detail"] == "CREW_OPENVAULT=0"
    assert called == []


def test_upsert_uses_keyvault_endpoint(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    seen: list[tuple[str, dict]] = []

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def post(self, url: str, json: dict) -> _FakeResp:
            seen.append((url, json))
            return _FakeResp(
                200,
                {
                    "ok": True,
                    "results": [
                        {
                            "ok": True,
                            "action": "created",
                            "key": {"id": "k1", "provider": "custom", "label": "CURSOR_API_KEY"},
                        }
                    ],
                },
            )

    monkeypatch.setattr(openvault.httpx, "Client", Client)
    out = openvault.upsert_env_key("CURSOR_API_KEY", "sk-test-not-real")
    assert out["ok"] is True
    assert out["id"] == "k1"
    assert out["provider"] == "custom"
    assert seen[0][0].endswith("/api/keyvault/upsert")
    assert seen[0][1]["env_key"] == "CURSOR_API_KEY"
    assert "sk-test-not-real" not in str(out)


def test_ingest_cursor_from_keys_json(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    (tmp_path / "data" / "crew").mkdir(parents=True)
    (tmp_path / "data" / "crew" / "keys.json").write_text(
        '{"CURSOR_API_KEY": "sk-from-file"}', encoding="utf-8"
    )
    monkeypatch.setattr(
        openvault,
        "upsert_env_key",
        lambda key, secret: {"ok": True, "id": "k2", "label": key, "chars_in": len(secret)},
    )
    out = openvault.ingest_cursor_from_files(tmp_path)
    assert out["ok"] is True
    assert out["source"] == "keys.json"
    assert out["chars"] == len("sk-from-file")
    assert "sk-from-file" not in str(out)


def test_disable_seeded_cortex_primary(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    patched: list[dict] = []

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def get(self, url: str) -> _FakeResp:
            return _FakeResp(
                200,
                {
                    "keys": [
                        {
                            "id": "9d928cef3c024eed9b375a8686e4d4f8",
                            "label": "Netie Cortex (seeded)",
                            "enabled": True,
                            "provider": "cortex",
                        }
                    ]
                },
            )

        def patch(self, url: str, json: dict) -> _FakeResp:
            patched.append({"url": url, **json})
            return _FakeResp(200, {"id": "9d928cef3c024eed9b375a8686e4d4f8", "enabled": False})

    monkeypatch.setattr(openvault.httpx, "Client", Client)
    out = openvault.disable_seeded_cortex_primary()
    assert out["ok"] is True
    assert out["detail"] == "disabled"
    assert patched[0]["enabled"] is False


def test_disable_unusable_custom_keys_skips_healthy_hops(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    patched: list[str] = []

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def get(self, url: str) -> _FakeResp:
            return _FakeResp(
                200,
                {
                    "keys": [
                        {
                            "id": "sea",
                            "label": "SEA_LION_API_KEY",
                            "enabled": True,
                            "provider": "custom",
                            "last_error": "missing base_url for custom provider",
                        },
                        {
                            "id": "groq",
                            "label": "GROQ_API_KEY",
                            "enabled": True,
                            "provider": "groq",
                            "last_error": None,
                        },
                    ]
                },
            )

        def patch(self, url: str, json: dict) -> _FakeResp:
            patched.append(url)
            return _FakeResp(200, {"enabled": False})

    monkeypatch.setattr(openvault.httpx, "Client", Client)
    out = openvault.disable_unusable_custom_keys()
    assert out["ok"] is True
    assert out["disabled"] == ["SEA_LION_API_KEY"]
    assert patched == ["http://127.0.0.1:5000/api/keys/sea"]


def test_resolve_ov_model_prefers_grok_high_when_cursor_key(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    monkeypatch.setenv("CURSOR_API_KEY", "sk-test")
    monkeypatch.delenv("CREW_OPENVAULT_MODEL", raising=False)
    monkeypatch.delenv("CREW_CURSOR_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert openvault.resolve_ov_model("openvault/auto") == "grok-4.6"
    assert openvault.resolve_ov_model("grok-4.6-fast") == "grok-4.6"
    monkeypatch.setenv("CREW_OPENVAULT_MODEL", "groq/llama")
    assert openvault.resolve_ov_model("auto") == "groq/llama"


def test_resolve_ov_model_prefers_claude_when_no_cursor(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("CREW_OPENVAULT_MODEL", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test")
    monkeypatch.delenv("CREW_ANTHROPIC_MODEL", raising=False)
    assert openvault.resolve_ov_model("auto") == "claude-sonnet-5"


def test_register_wizard_never_auto_creates_accounts(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    rows = openvault.register_wizard()
    assert rows
    assert all(r["auto_register"] is False for r in rows)
    ids = {r["id"] for r in rows}
    assert {"cursor", "anthropic", "nvidia", "ollama"} <= ids
    assert all("signup" in r and r["signup"].startswith("http") for r in rows)


def test_register_wizard_skips_vault_when_asked(monkeypatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CREW_OPENVAULT_MODEL", raising=False)
    n = {"n": 0}

    def hang(timeout: float = 1.2) -> frozenset:
        n["n"] += 1
        raise AssertionError("first-paint providers must not list the vault")

    monkeypatch.setattr(openvault, "vaulted_provider_ids", hang)
    rows = openvault.register_wizard(probe_vault=False)
    prefer = openvault.preferred_ov_model(probe_vault=False)
    assert n["n"] == 0
    assert prefer == "auto"
    assert all(r["auto_register"] is False for r in rows)


# Deliberately not shaped like a real key. scripts/secrets_scan.py matches
# `sk-` followed by 20+ key characters, and a tracked file containing one is a
# CI failure whether or not the value is fake. The assertions below only need a
# distinctive string, so there is no reason to write a realistic secret here.
FAKE_CURSOR_KEY = "cursor-test-value-do-not-leak"


@pytest.mark.asyncio
async def test_openvault_chat_forwards_tools_for_any_model(monkeypatch) -> None:
    seen: dict[str, object] = {}

    class _Resp:
        status_code = 200

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {"content": "ok", "tool_calls": []},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {},
                "model": "grok-4.6",
            }

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):  # noqa: ANN002
            return False

        async def post(self, url: str, json: dict) -> _Resp:
            seen["url"] = url
            seen["payload"] = json
            return _Resp()

    monkeypatch.setattr(openvault.httpx, "AsyncClient", Client)
    tools = [
        {
            "type": "function",
            "function": {"name": "mcp_uacc_execute_actions", "parameters": {"type": "object"}},
        }
    ]
    result = await openvault.chat(
        [{"role": "user", "content": "hi"}],
        tools=tools,
        model="grok-4.6",
    )
    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["tools"] == tools
    assert payload["tool_choice"] == "auto"
    assert payload["model"] == "grok-4.6"
    assert result.text == "ok"


@pytest.mark.asyncio
async def test_chat_names_sealed_vault(monkeypatch) -> None:
    class _Resp:
        status_code = 403
        text = '{"error":{"type":"openvault_vault_sealed"}}'

        def json(self) -> dict:
            return {"error": {"message": "vault sealed", "type": "openvault_vault_sealed"}}

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):  # noqa: ANN002
            return False

        async def post(self, url: str, json: dict) -> _Resp:
            return _Resp()

    monkeypatch.setattr(openvault.httpx, "AsyncClient", Client)
    with pytest.raises(LLMError, match="sealed"):
        await openvault.chat([{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_chat_retries_after_missing_base_url(monkeypatch) -> None:
    n = {"n": 0, "disabled": 0}

    class _Resp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload
            self.text = str(payload)

        def json(self) -> dict:
            return self._payload

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):  # noqa: ANN002
            return False

        async def post(self, url: str, json: dict) -> _Resp:
            n["n"] += 1
            if n["n"] == 1:
                return _Resp(
                    400,
                    {
                        "error": {
                            "message": "request rejected by upstream (non-retryable)",
                            "type": "openvault_non_retryable",
                            "details": ["SEA_LION_API_KEY: missing base_url"],
                        }
                    },
                )
            return _Resp(
                200,
                {
                    "choices": [{"message": {"content": "ok", "tool_calls": []}, "finish_reason": "stop"}],
                    "usage": {},
                    "model": "openrouter/auto",
                },
            )

    monkeypatch.setattr(openvault.httpx, "AsyncClient", Client)

    def disable() -> dict:
        n["disabled"] += 1
        return {"ok": True, "disabled": ["SEA_LION_API_KEY"]}

    monkeypatch.setattr(openvault, "disable_unusable_custom_keys", disable)
    monkeypatch.setattr(openvault, "disable_hops_from_details", lambda details: {"ok": True})
    result = await openvault.chat([{"role": "user", "content": "hi"}])
    assert n["n"] == 2
    assert n["disabled"] == 1
    assert result.text == "ok"


@pytest.mark.asyncio
async def test_chat_retries_after_google_400(monkeypatch) -> None:
    n = {"n": 0, "hops": 0}

    class _Resp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload
            self.text = str(payload)

        def json(self) -> dict:
            return self._payload

    class Client:
        def __init__(self, *a, **k):  # noqa: ANN002, ANN003
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):  # noqa: ANN002
            return False

        async def post(self, url: str, json: dict) -> _Resp:
            n["n"] += 1
            if n["n"] == 1:
                return _Resp(
                    400,
                    {
                        "error": {
                            "message": "request rejected by upstream (non-retryable)",
                            "type": "openvault_non_retryable",
                            "details": ["Google AI Studio ····NmgQ: HTTP 400 (non_retryable)"],
                        }
                    },
                )
            return _Resp(
                200,
                {
                    "choices": [{"message": {"content": "ok", "tool_calls": []}, "finish_reason": "stop"}],
                    "usage": {},
                    "model": "openrouter/auto",
                },
            )

    monkeypatch.setattr(openvault.httpx, "AsyncClient", Client)
    monkeypatch.setattr(openvault, "disable_unusable_custom_keys", lambda: {"ok": True})

    def hops(details):  # noqa: ANN001
        n["hops"] += 1
        assert "NmgQ" in str(details)
        return {"ok": True, "disabled": ["Google AI Studio"]}

    monkeypatch.setattr(openvault, "disable_hops_from_details", hops)
    result = await openvault.chat([{"role": "user", "content": "hi"}])
    assert n["n"] == 2
    assert n["hops"] == 1
    assert result.text == "ok"


def test_cursor_key_status_never_returns_secret(monkeypatch) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", FAKE_CURSOR_KEY)
    st = openvault.cursor_key_status()
    assert st["configured"] is True
    assert st["chars"] == len(FAKE_CURSOR_KEY)
    assert st["model"] == "grok-4.6"
    assert FAKE_CURSOR_KEY not in str(st)



def test_load_settings_honors_computer_control_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("CORTEX_COMPUTER_CONTROL", "1")
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path / "crew"))
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    settings = config.load_settings()
    assert settings.master_computer_control is True
    monkeypatch.delenv("CORTEX_COMPUTER_CONTROL", raising=False)
    settings = config.load_settings()
    assert settings.master_computer_control is False


def test_ingest_csv_drop_refuses_when_vault_off(monkeypatch, tmp_path) -> None:
    from CortexOS.crew.openvault import ingest_csv_drop

    monkeypatch.setenv("CREW_OPENVAULT", "0")
    csv_path = tmp_path / "vault.csv"
    csv_path.write_text("env_key,secret\nCURSOR_API_KEY,super-secret\n", encoding="utf-8")
    result = ingest_csv_drop(csv_path)
    assert result["ok"] is False
    assert "CREW_OPENVAULT" in str(result.get("detail"))
    assert "super-secret" not in str(result)
