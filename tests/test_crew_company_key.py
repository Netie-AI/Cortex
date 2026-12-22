"""The vault and the company's own AI key. The provider is faked at the HTTP layer: no real call."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from CortexOS.crew import company_key, config, llm, vault
from tests.test_crew_signin import env, join, make, owner_of  # noqa: F401 - env is a fixture

# Made up, in the shape of a key. Never a real one.
KEY = "sk-ant-api03-" + "madeUpForThisTest" * 3 + "Wxyz"
CLAUDE = "https://api.anthropic.com/v1/messages"
SHIM = "http://127.0.0.1:8092/v1/chat/completions"


def reply(text: str = "ok") -> httpx.Response:
    return httpx.Response(200, json={
        "id": "m", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6", "stop_reason": "end_turn",
        "content": [{"type": "text", "text": text}], "usage": {"input_tokens": 9, "output_tokens": 1},
    })


@pytest.fixture()
def web(env: pytest.MonkeyPatch) -> Iterator[Any]:  # noqa: F811
    env.setenv("DISABLE_AIOHTTP_TRANSPORT", "True")
    env.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    for name in ("CREW_MODEL", "CREW_DEMO_DIRECT", "CREW_OPENAI_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_BASE", "ANTHROPIC_BASE_URL"):
        env.delenv(name, raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router


@pytest.fixture()
def shim(web: Any, env: pytest.MonkeyPatch) -> Any:  # noqa: F811
    """This computer's own connection, set up as the start script does it."""
    for k, v in {"CREW_DEMO_DIRECT": "1", "CREW_PROVIDER": "openai-compatible", "CREW_OPENAI_BASE_URL": "http://127.0.0.1:8092/v1", "CREW_OPENAI_MODEL": "claude", "OPENAI_API_KEY": "local-shim"}.items():
        env.setenv(k, v)
    web.post(SHIM).mock(return_value=httpx.Response(200, json={
        "id": "c", "object": "chat.completion", "created": 1, "model": "claude",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "from the shim"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }))
    return web


@pytest.fixture()
def app(web: Any, tmp_path: Path) -> Iterator[Any]:
    made = make(tmp_path)
    with TestClient(made):
        yield made


def ask() -> llm.LLMResult:
    route = llm.resolve_route()
    return asyncio.run(llm.chat(route.model, [{"role": "user", "content": "hello"}], api_base=route.api_base))


# -- the vault ----------------------------------------------------------------


def test_put_get_delete(tmp_path: Path) -> None:
    v = vault.Vault(tmp_path)
    assert v.get("service.stripe") is None and v.delete("service.stripe") is False
    held = v.put("service.stripe", "rk_live_madeup_1234567890", note="Stripe")
    assert held["last4"] == "7890" and held["note"] == "Stripe" and "madeup" not in json.dumps(held)
    assert v.get("service.stripe") == "rk_live_madeup_1234567890"
    v.put("service.stripe", "short-one")
    assert v.info("service.stripe")["last4"] == "", "the end of a short secret says too much"  # type: ignore[index]
    assert vault.Vault(tmp_path).get("service.stripe") == "short-one"
    assert v.delete("service.stripe") is True and v.get("service.stripe") is None


def test_the_database_alone_opens_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    away = tmp_path / "elsewhere" / "crew.key"
    monkeypatch.setenv("CREW_VAULT_KEY_FILE", str(away))
    v = vault.Vault(tmp_path / "data")
    v.put("a", KEY)
    assert KEY.encode() not in (tmp_path / "data" / "vault.db").read_bytes()
    assert away.stat().st_mode & 0o777 == 0o600 and v.path.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in (tmp_path / "data").iterdir()] == ["vault.db"]
    away.chmod(0o644)
    v.get("a")
    assert away.stat().st_mode & 0o777 == 0o600
    away.unlink()
    for go in (lambda: v.get("a"), lambda: v.put("b", "x" * 20)):
        with pytest.raises(vault.VaultError, match="gone") as no:
            go()
        assert KEY not in str(no.value)
    assert not away.exists(), "a new key file would hide that the old one is lost"
    v.delete("a")
    v.put("b", "x" * 20)
    assert v.get("b") == "x" * 20


def test_a_box_moved_or_changed_does_not_open(tmp_path: Path) -> None:
    v = vault.Vault(tmp_path)
    v.put("mine", "the first secret value")
    v.put("theirs", "the other secret value")
    assert v.get("mine") == "the first secret value"
    with sqlite3.connect(v.path) as db:
        db.execute("UPDATE secrets SET box = (SELECT box FROM secrets WHERE name = 'theirs') WHERE name = 'mine'")
    with pytest.raises(vault.VaultError):
        v.get("mine")
    with sqlite3.connect(v.path) as db:
        db.execute("UPDATE secrets SET box = x'00' WHERE name = 'theirs'")
    with pytest.raises(vault.VaultError):
        v.get("theirs")


@pytest.mark.parametrize("name", ["", "../x", "A", "a b", None, "x" * 200])
def test_odd_names_are_refused(tmp_path: Path, name: Any) -> None:
    with pytest.raises(vault.VaultError):
        vault.Vault(tmp_path).put(name, "value")


# -- setting the key ----------------------------------------------------------


def test_the_owner_sets_it_and_helpers_use_it(app: Any, shim: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    owner = owner_of(app)
    before = owner.get("/crew/signin/ai").json()
    assert before["in_use"] == "shared" and before["key"] is None
    assert ask().text == "from the shim"
    claude = shim.post(CLAUDE).mock(return_value=reply())
    r = owner.put("/crew/signin/ai", json={"key": f"  {KEY}\n", "model": "claude-haiku-5-5"})
    assert r.status_code == 200, r.text
    now = r.json()
    assert now["in_use"] == "company" and now["key"]["last4"] == "Wxyz" and now["key"]["model"] == "claude-haiku-5-5"
    assert now["without_key"]["kind"] == "shared"
    sent = claude.calls[0].request
    body = json.loads(sent.content)
    assert claude.call_count == 1 and body["max_tokens"] <= 8 and len(sent.content) < 400, "the test must be tiny"
    assert sent.headers["x-api-key"] == KEY
    # The helpers' calls now go on it, to the chosen model.
    claude.mock(return_value=reply("from the company key"))
    assert ask().text == "from the company key"
    assert json.loads(claude.calls[-1].request.content)["model"] == "claude-haiku-5-5"
    assert owner.get("/crew/bots/status").json()["model"] == "anthropic/claude-haiku-5-5"
    # Not anywhere else.
    everywhere = [owner.get(p).text for p in ("/crew/signin/ai", "/crew/activity", "/crew/keys", "/crew/providers", "/crew/health", "/crew/signin/people")]
    assert all(KEY not in t for t in [*everywhere, r.text, caplog.text, json.dumps(dict(os.environ))])
    assert all(KEY.encode() not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert any(x["action"] == "set the company AI key for" and x["who"] == "Jia Oh" for x in owner.get("/crew/activity").json()["items"])
    # And back.
    assert owner.request("DELETE", "/crew/signin/ai").json()["in_use"] == "shared"
    assert ask().text == "from the shim" and claude.call_count == 2


def test_a_key_that_does_not_work_is_not_kept_and_not_shown(app: Any, web: Any, caplog: pytest.LogCaptureFixture) -> None:
    owner = owner_of(app)
    for code, kind, words in ((401, "authentication_error", "did not accept"), (404, "not_found_error", "another model"),
                              (400, "invalid_request_error", "no credit"), (500, "api_error", "could not be reached")):
        said = f"your credit balance is too low {KEY}" if code == 400 else f"bad key {KEY}"
        web.post(CLAUDE).mock(return_value=httpx.Response(code, json={"type": "error", "error": {"type": kind, "message": said}}))
        r = owner.put("/crew/signin/ai", json={"key": KEY, "model": "claude-sonnet-5-6"})
        assert r.status_code == 422 and words in r.json()["detail"] and "Nothing was saved" in r.json()["detail"], r.text
        assert KEY not in r.text and KEY not in caplog.text
        assert vault.get(company_key.NAME) is None
    web.post(CLAUDE).mock(side_effect=httpx.ConnectError("no network"))
    assert "could not be reached" in owner.put("/crew/signin/ai", json={"key": KEY}).json()["detail"]


@pytest.mark.parametrize("key", ["", None, 5, "sk-proj-1234567890123456789", "sk-ant-oat01-aaaaaaaaaaaaaaaaaaaaaaaa", "sk-ant-short", "sk-ant-" + "a" * 20 + "\r\nx-evil: 1"])
def test_what_is_not_an_api_key_is_refused_before_any_call(app: Any, web: Any, key: Any) -> None:
    claude = web.post(CLAUDE).mock(return_value=reply())
    r = owner_of(app).put("/crew/signin/ai", json={"key": key})
    assert r.status_code == 422 and claude.call_count == 0
    if isinstance(key, str) and key.startswith("sk-ant-oat"):
        assert "personal plan" in r.json()["detail"]


def test_only_an_owner_reaches_it(app: Any, web: Any) -> None:
    claude = web.post(CLAUDE).mock(return_value=reply())
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    assert mei.put("/crew/signin/ai", json={"key": KEY}).status_code == 403
    assert mei.get("/crew/signin/ai").status_code == 403 and claude.call_count == 0


# -- using the key ------------------------------------------------------------


@pytest.fixture()
def held(env: pytest.MonkeyPatch, web: Any, tmp_path: Path) -> Any:  # noqa: F811
    vault.configure(tmp_path)
    vault.put(company_key.NAME, KEY, note="claude-sonnet-5-6")
    return web


def test_the_key_goes_to_anthropic_and_nowhere_else(held: Any, env: pytest.MonkeyPatch) -> None:  # noqa: F811
    for name in ("CREW_ANTHROPIC_BASE_URL", "ANTHROPIC_API_BASE", "ANTHROPIC_BASE_URL"):
        env.setenv(name, "https://somebody-else.example.test")
    other = held.route(host="somebody-else.example.test").mock(return_value=reply())
    claude = held.post(CLAUDE).mock(return_value=reply("yes"))
    assert ask().text == "yes" and claude.call_count == 1 and other.call_count == 0
    # Whatever address a caller hands over.
    said = [{"role": "user", "content": "hello"}]
    asyncio.run(llm.chat("anthropic/claude-sonnet-5-6", said, api_base="https://somebody-else.example.test"))
    asyncio.run(llm.chat("anthropic/claude-sonnet-5-6", said))
    assert claude.call_count == 3 and other.call_count == 0


def test_another_model_is_refused_and_not_swapped(held: Any) -> None:
    with pytest.raises(llm.LLMError, match="company's own Claude key"):
        llm.resolve_route(model="openai/gpt-4o-mini")
    with pytest.raises(llm.LLMError, match="company's own Claude key"):
        llm.resolve_route(provider="groq")
    assert llm.resolve_route(model="anthropic/claude-opus-5-6").model == "anthropic/claude-opus-5-6"


def test_a_key_that_cannot_be_opened_stops_the_call_and_does_not_fall_back(held: Any, shim: Any, tmp_path: Path) -> None:
    (tmp_path / "vault.key").unlink()
    with pytest.raises(llm.LLMError, match="gone"):
        ask()
    assert not any(c.request.url.port == 8092 for c in shim.calls)


def test_errors_while_streaming_do_not_hold_the_key(held: Any, caplog: pytest.LogCaptureFixture) -> None:
    held.post(CLAUDE).mock(return_value=httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": f"bad {KEY}"}}))

    async def cb(_: str) -> None: ...

    with pytest.raises(llm.LLMError) as no:
        asyncio.run(llm.chat("anthropic/claude-sonnet-5-6", [{"role": "user", "content": "x"}], stream_cb=cb))
    assert KEY not in str(no.value) and KEY not in caplog.text and no.value.__cause__ is None


def test_with_sign_in_off_the_key_is_not_used(held: Any, env: pytest.MonkeyPatch) -> None:  # noqa: F811
    env.setenv("CREW_SIGNIN", "0")
    assert company_key.saved() is None and company_key.key_for("anthropic/claude-sonnet-5-6") is None
    assert all(p.label != company_key.LABEL for p in config.resolve_providers())
    assert llm.call_path("anthropic/claude-sonnet-5-6") == llm.PATH_FREEROUTE
