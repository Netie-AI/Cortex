"""Ticket 1.3a: CREW_SERVICE_MODE keeps keys and routing in OpenVault only.

Flag on: keys.json is not read, provider env keys arm nothing and are named as
refused (never their values), every litellm route is refused with a reason,
and the Ollama probe is skipped. Flag off: routes are what main resolves.

Every key here is a fake set through monkeypatch. The real environment's keys
are never read or printed.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from CortexOS.crew import config, keys, llm

FAKE = "fake-not-a-key"
FAKE_FILE = "fake-file-not-a-key"

_CLEARED = (
    "CREW_MODEL",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "CREW_OPENAI_BASE_URL",
    "CURSOR_API_KEY",
    "XAI_API_KEY",
    "GROQ_API_KEY",
    "GOOGLE_API_KEY",
    "CEREBRAS_API_KEY",
    "MISTRAL_API_KEY",
    "CREW_PROVIDER",
    "CREW_SERVICE_MODE",
)


@pytest.fixture()
def rigged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A fake env key plus a keys.json holding a different fake key."""
    for var in _CLEARED:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CREW_ALLOW_OLLAMA", "1")  # the flag alone must skip the probe
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    monkeypatch.setenv("CREW_LIVE_PROBES", "0")
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE)
    (tmp_path / "keys.json").write_text(
        json.dumps({"DEEPSEEK_API_KEY": FAKE_FILE}), encoding="utf-8"
    )
    from CortexOS.crew.openvault import reset_vault_cache

    reset_vault_cache()
    return tmp_path


def _no_probe(*_a: object, **_k: object) -> str:
    raise AssertionError("Ollama probe ran in service mode")


def _assert_no_value(text: str) -> None:
    assert FAKE not in text
    assert FAKE_FILE not in text


def test_service_mode_refuses_env_and_file_keys(
    rigged: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("CREW_SERVICE_MODE", "1")
    monkeypatch.setattr(config, "_ollama_first_model", _no_probe)
    caplog.set_level(logging.DEBUG)

    def _no_read(*_a: object, **_k: object) -> dict[str, str]:
        raise AssertionError("keys.json was read in service mode")

    monkeypatch.setattr(keys, "load_saved", _no_read)
    keys.apply_saved(rigged)
    # the file key never reached the process env
    assert not os.environ.get("DEEPSEEK_API_KEY")

    chain = config.resolve_providers()
    armed_litellm = [p for p in chain if p.configured and p.connector == "litellm"]
    assert armed_litellm == []
    assert config.active_provider(chain) is None
    anthropic = next(p for p in chain if p.label == "anthropic")
    assert "refused" in anthropic.source and "CREW_SERVICE_MODE" in anthropic.source

    outputs: list[str] = [json.dumps([p.public() for p in chain])]

    # default chain, a provider pick, and a model pick all refuse with a reason
    for kwargs in ({}, {"provider": "anthropic"}, {"model": "anthropic/claude-sonnet-5"}):
        with pytest.raises(llm.LLMError) as exc:
            llm.resolve_route(**kwargs)  # type: ignore[arg-type]
        reason = str(exc.value)
        outputs.append(reason)
        assert "CREW_SERVICE_MODE=1" in reason
        assert "env ANTHROPIC_API_KEY" in reason
        assert "keys.json" in reason

    snap = llm.chosen_public()
    assert snap["chosen"] is None
    outputs.append(json.dumps(snap))

    # litellm direct is refused even when a caller bypasses resolve_route
    import asyncio

    with pytest.raises(llm.LLMError) as exc:
        asyncio.run(llm.chat("anthropic/claude-sonnet-5", [{"role": "user", "content": "hi"}]))
    assert "litellm direct refused" in str(exc.value)
    outputs.append(str(exc.value))

    outputs.append(caplog.text)
    assert "env ANTHROPIC_API_KEY" in caplog.text and "keys.json" in caplog.text
    for text in outputs:
        _assert_no_value(text)


def test_service_mode_needs_exact_one(rigged: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "_ollama_first_model", lambda *_a, **_k: None)
    for value in ("", "0", "true", "yes"):
        monkeypatch.setenv("CREW_SERVICE_MODE", value)
        assert config.service_mode() is False
    monkeypatch.setenv("CREW_SERVICE_MODE", "1")
    assert config.service_mode() is True


def test_service_mode_keeps_openvault_explicit_model(
    rigged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CREW_SERVICE_MODE", "1")
    monkeypatch.setattr(config, "_ollama_first_model", _no_probe)
    monkeypatch.setenv("CREW_MODEL", "openvault/auto")
    chain = config.resolve_providers()
    active = config.active_provider(chain)
    assert active is not None
    assert active.label == "explicit" and active.connector == "openvault"
    # a non-openvault CREW_MODEL arms nothing
    monkeypatch.setenv("CREW_MODEL", "openrouter/some/model")
    assert config.active_provider() is None


def test_flag_off_routes_equal_main(rigged: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "_ollama_first_model", lambda *_a, **_k: None)
    # off: keys.json fills the empty slot exactly as main does
    keys.apply_saved(rigged)
    assert os.environ.get("DEEPSEEK_API_KEY") == FAKE_FILE
    monkeypatch.delenv("DEEPSEEK_API_KEY")

    route = llm.resolve_route()
    assert route.label == "anthropic"
    assert route.connector == "litellm"
    assert route.model == "anthropic/claude-sonnet-5"
    assert route.source == "ANTHROPIC_API_KEY"

    chain = config.resolve_providers()
    anthropic = next(p for p in chain if p.label == "anthropic")
    assert anthropic.configured and anthropic.active
    assert "refused" not in anthropic.source

    pinned = llm.resolve_route(provider="anthropic")
    assert pinned == route
