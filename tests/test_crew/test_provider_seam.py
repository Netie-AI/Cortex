"""HARNESS-01 / #356: one provider seam in CortexOS/crew/llm.py.

``llm.chat`` is the only Crew model call. Default: FreeRoute for every model
string (AGENTS.md rule 5), so a provider key in the env never causes a direct
provider call. ``CREW_DEMO_DIRECT=1`` (founder ruling 2026-12-12 19:45,
test/demo only) calls the provider directly at its configured base.

Every case is mocked at the HTTP layer with respx: OpenVault through the
production httpx transport, providers through litellm's own HTTP client. No
test opens a socket, and the fake key below is checked to be absent from every
log line and error text.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest
import respx

from CortexOS.crew import llm
from CortexOS.integrations import freeroute as core
from CortexOS.integrations import openvault_client
from CortexOS.integrations.call_deadline_http import request_httpx

OV = "http://127.0.0.1:5000"
# A made-up value shaped like a key. Never a real credential.
FAKE_KEY = "sk-test-harness01-fake-0123456789abcdefghij"
ANTHROPIC_BASE = "https://anthropic-compat.example.test/anthropic"
OPENAI_BASE = "https://openai-compat.example.test/v1"
MESSAGES = [{"role": "user", "content": "How many SKUs are in stock?"}]

OV_STATUS = {
    "ok": True,
    "surface": "freeroute",
    "sealed": False,
    "pooled_key_count": 2,
    "hops": [
        {
            "key_id": "kid-deepseek-10",
            "label": "DEEPSEEK_API_KEY",
            "provider": "deepseek",
            "role": "free",
            "priority": 10,
            "precheck_status": "ok",
            "circuit": "closed",
            "failures": 0,
            "last_error": None,
            "last_latency_ms": 90.0,
            "park_until": None,
            "park_reason": None,
        }
    ],
    "spendable": [
        {
            "id": "deepseek",
            "chat_models": ["deepseek-flash", "claude-sonnet-5"],
            "openai_compatible": True,
        }
    ],
    "spendable_count": 1,
}


def _ov_reply(content: str, model: str) -> dict[str, Any]:
    return {
        "model": model,
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 4},
    }


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def seam_env(crew_env, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No demo flag, no bases, litellm on httpx with its bundled price sheet."""
    for name in (
        llm.DEMO_DIRECT_ENV,
        "CREW_ANTHROPIC_BASE_URL",
        "CREW_DEEPSEEK_BASE_URL",
        "CREW_OPENAI_BASE_URL",
        "OPENVAULT_BASE_URL",
        "OPENVAULT_URL",
        "CREW_OPENVAULT_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    # litellm defaults to an aiohttp transport for some hosts; respx patches httpx.
    monkeypatch.setenv("DISABLE_AIOHTTP_TRANSPORT", "True")
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    return monkeypatch


@pytest.fixture()
def ov_http(seam_env: pytest.MonkeyPatch):
    """FreeRoute on, every OpenVault call over the production httpx transport."""
    seam_env.delenv("CORTEX_FREEROUTE", raising=False)
    seam_env.setenv("CREW_OPENVAULT", "1")
    seam_env.setattr(openvault_client, "request_json", request_httpx)
    core.reset()
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{OV}/api/freeroute/status").mock(
            return_value=httpx.Response(200, json=OV_STATUS)
        )
        # Crew's vault-row listing: no row, so a provider is armed by env only.
        router.get(f"{OV}/api/keys").mock(return_value=httpx.Response(200, json={"keys": []}))
        yield router
    core.reset()


def _no_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> Any:
        raise AssertionError("direct provider path taken without CREW_DEMO_DIRECT=1")

    monkeypatch.setattr(llm, "_litellm", _boom)


def _assert_no_key(caplog: pytest.LogCaptureFixture, *texts: str) -> None:
    assert FAKE_KEY not in caplog.text
    for text in texts:
        assert FAKE_KEY not in text


# -- OpenVault base ------------------------------------------------------------------


def test_openvault_base_serves_the_answer_over_http(ov_http, seam_env, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    chat = ov_http.post(f"{OV}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_ov_reply("There are 42 SKUs.", "deepseek-flash"))
    )

    result = _run(llm.chat("openvault/deepseek-flash", MESSAGES, max_tokens=64))

    assert result.text == "There are 42 SKUs."
    assert result.model == "deepseek-flash"
    assert result.prompt_tokens == 11 and result.completion_tokens == 4
    assert chat.call_count == 1
    sent = json.loads(chat.calls[0].request.content)
    assert sent["model"] == "deepseek-flash"
    assert sent["messages"] == MESSAGES
    assert "crew llm call path=freeroute" in caplog.text


def test_openvault_model_stays_on_freeroute_even_in_demo_mode(ov_http, seam_env) -> None:
    seam_env.setenv(llm.DEMO_DIRECT_ENV, "1")
    _no_litellm(seam_env)
    chat = ov_http.post(f"{OV}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_ov_reply("ok", "deepseek-flash"))
    )

    result = _run(llm.chat("openvault/auto", MESSAGES))

    assert result.text == "ok"
    assert chat.call_count == 1


# -- #356: no direct provider call outside demo mode ----------------------------------


def test_issue_356_env_key_does_not_reach_the_provider_by_default(
    ov_http, seam_env, caplog
) -> None:
    """An armed env key plus a provider model string still goes through FreeRoute."""
    caplog.set_level(logging.DEBUG)
    seam_env.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    seam_env.setenv("CREW_ANTHROPIC_BASE_URL", ANTHROPIC_BASE)
    _no_litellm(seam_env)
    provider = ov_http.post(f"{ANTHROPIC_BASE}/v1/messages").mock(
        return_value=httpx.Response(500)
    )
    chat = ov_http.post(f"{OV}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_ov_reply("Served by FreeRoute.", "claude-sonnet-5"))
    )

    route = llm.resolve_route(provider="anthropic")
    assert route.as_public()["path"] == llm.PATH_FREEROUTE
    result = _run(llm.chat(route.model, MESSAGES, api_base=route.api_base))

    assert result.text == "Served by FreeRoute."
    assert provider.call_count == 0
    assert chat.call_count == 1
    sent = chat.calls[0].request
    assert json.loads(sent.content)["model"] == "claude-sonnet-5"
    # The provider key is never presented to OpenVault either.
    assert FAKE_KEY not in sent.headers.get("Authorization", "")
    assert FAKE_KEY not in sent.content.decode()
    _assert_no_key(caplog)


def test_issue_356_unarmed_freeroute_refuses_instead_of_calling_direct(
    seam_env, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    seam_env.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    seam_env.setenv("CREW_OPENVAULT", "0")
    _no_litellm(seam_env)
    with respx.mock(assert_all_called=False) as router:
        anything = router.route().mock(return_value=httpx.Response(200, json={}))
        with pytest.raises(llm.LLMError) as err:
            _run(llm.chat("anthropic/claude-sonnet-5", MESSAGES))
    assert "FreeRoute not armed" in str(err.value)
    assert anything.call_count == 0
    _assert_no_key(caplog, str(err.value))


# -- demo-direct: Anthropic-compatible and OpenAI-compatible bases --------------------


def test_demo_direct_anthropic_compatible_base(seam_env, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    seam_env.setenv(llm.DEMO_DIRECT_ENV, "1")
    seam_env.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    seam_env.setenv("CREW_ANTHROPIC_BASE_URL", ANTHROPIC_BASE)
    seam_env.setenv("CREW_ANTHROPIC_MODEL", "deepseek-flash")

    route = llm.resolve_route(provider="anthropic")
    assert route.api_base == ANTHROPIC_BASE
    assert route.as_public()["path"] == llm.PATH_DIRECT

    with respx.mock(assert_all_called=False) as router:
        ov = router.route(host="127.0.0.1").mock(return_value=httpx.Response(500))
        messages = router.post(f"{ANTHROPIC_BASE}/v1/messages").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "deepseek-flash",
                    "content": [{"type": "text", "text": "There are 42 SKUs."}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 9, "output_tokens": 5},
                },
            )
        )
        result = _run(llm.chat(route.model, MESSAGES, api_base=route.api_base, max_tokens=64))

    assert result.text == "There are 42 SKUs."
    assert result.prompt_tokens == 9 and result.completion_tokens == 5
    assert messages.call_count == 1
    assert ov.call_count == 0
    sent = messages.calls[0].request
    assert json.loads(sent.content)["model"] == "deepseek-flash"
    # The key goes to the provider it belongs to, and nowhere in our logs.
    assert sent.headers.get("x-api-key") == FAKE_KEY
    assert "path=direct" in caplog.text
    assert "anthropic-compat.example.test" in caplog.text
    _assert_no_key(caplog)


def test_demo_direct_openai_compatible_base_with_tool_call(seam_env, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    seam_env.setenv(llm.DEMO_DIRECT_ENV, "1")
    seam_env.setenv("OPENAI_API_KEY", FAKE_KEY)
    seam_env.setenv("CREW_OPENAI_BASE_URL", OPENAI_BASE)
    seam_env.setenv("CREW_OPENAI_MODEL", "deepseek-flash")

    route = llm.resolve_route(provider="openai-compatible")
    assert route.api_base == OPENAI_BASE

    with respx.mock(assert_all_called=False) as router:
        ov = router.route(host="127.0.0.1").mock(return_value=httpx.Response(500))
        completions = router.post(f"{OPENAI_BASE}/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": "chatcmpl-1",
                    "object": "chat.completion",
                    "created": 1765500000,
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "ask_engine",
                                            "arguments": '{"question": "sku count"}',
                                        },
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
                },
            )
        )
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "ask_engine",
                    "description": "Ask the engine",
                    "parameters": {
                        "type": "object",
                        "properties": {"question": {"type": "string"}},
                    },
                },
            }
        ]
        result = _run(llm.chat(route.model, MESSAGES, tools=tools, api_base=route.api_base))

    assert completions.call_count == 1
    assert ov.call_count == 0
    assert [(c.name, c.args) for c in result.tool_calls] == [
        ("ask_engine", {"question": "sku count"})
    ]
    assert result.finish_reason == "tool_calls"
    sent = completions.calls[0].request
    assert json.loads(sent.content)["model"] == "deepseek-flash"
    assert sent.headers.get("authorization") == f"Bearer {FAKE_KEY}"
    _assert_no_key(caplog)


def test_demo_direct_provider_error_never_carries_the_key(seam_env, caplog) -> None:
    """A provider that echoes the key back in its error body is redacted."""
    caplog.set_level(logging.DEBUG)
    seam_env.setenv(llm.DEMO_DIRECT_ENV, "1")
    seam_env.setenv("OPENAI_API_KEY", FAKE_KEY)

    with respx.mock(assert_all_called=False) as router:
        router.post(f"{OPENAI_BASE}/chat/completions").mock(
            return_value=httpx.Response(
                401,
                json={
                    "error": {
                        "message": f"Incorrect API key provided: {FAKE_KEY}",
                        "type": "invalid_request_error",
                        "code": "invalid_api_key",
                    }
                },
            )
        )
        with pytest.raises(llm.LLMError) as err:
            _run(llm.chat("openai/deepseek-flash", MESSAGES, api_base=OPENAI_BASE))

    text = str(err.value)
    assert "model call failed (openai/deepseek-flash, direct)" in text
    assert err.value.__cause__ is None
    _assert_no_key(caplog, text, repr(err.value))


# -- helpers and config ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "pinned"),
    [
        ("openvault/auto", "openvault/auto"),
        ("anthropic/claude-sonnet-5", "openvault/claude-sonnet-5"),
        ("deepseek/deepseek-flash", "openvault/deepseek-flash"),
        ("openrouter/vendor/some-model", "openvault/vendor/some-model"),
        ("test/fake-model", "openvault/test/fake-model"),
        ("", "openvault/auto"),
    ],
)
def test_freeroute_model_pins(model: str, pinned: str) -> None:
    assert llm.freeroute_model(model) == pinned


def test_demo_flag_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(llm.DEMO_DIRECT_ENV, raising=False)
    assert llm.call_path("anthropic/claude-sonnet-5") == llm.PATH_FREEROUTE
    for off in ("0", "", "no", "false"):
        monkeypatch.setenv(llm.DEMO_DIRECT_ENV, off)
        assert llm.call_path("anthropic/claude-sonnet-5") == llm.PATH_FREEROUTE
    for on in ("1", "true", "YES", "on"):
        monkeypatch.setenv(llm.DEMO_DIRECT_ENV, on)
        assert llm.call_path("anthropic/claude-sonnet-5") == llm.PATH_DIRECT
        assert llm.call_path("openvault/auto") == llm.PATH_FREEROUTE


def test_deepseek_default_is_current_and_configurable(seam_env) -> None:
    from CortexOS.crew import config

    seam_env.delenv("CREW_MODEL", raising=False)
    seam_env.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    seam_env.delenv("CREW_DEEPSEEK_MODEL", raising=False)
    row = next(p for p in config.resolve_providers() if p.label == "deepseek")
    assert row.model == "deepseek/deepseek-flash"
    assert "deepseek-chat" not in row.model
    assert FAKE_KEY not in json.dumps(row.public())

    seam_env.setenv("CREW_DEEPSEEK_MODEL", "deepseek-v4-pro")
    seam_env.setenv("CREW_DEEPSEEK_BASE_URL", "https://api.deepseek.test")
    row = next(p for p in config.resolve_providers() if p.label == "deepseek")
    assert row.model == "deepseek/deepseek-v4-pro"
    assert row.api_base == "https://api.deepseek.test"
