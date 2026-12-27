"""An OpenVault that does not answer in time is busy, and not gone.

On 28 Dec 2026 the AI had planned a job, and the press on Start gave "No AI is connected yet, so nobody can work on this." The machine
was recording a film meanwhile, and OpenVault did not say within a second and a half that it is there.
"""

from __future__ import annotations

from typing import Any

import pytest

from CortexOS.crew import config, llm, openvault
from CortexOS.integrations import freeroute, openvault_client


@pytest.fixture()
def vault(crew_env: None, armed_openvault: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("CREW_MODEL")
    monkeypatch.setattr(openvault, "list_vault_keys", lambda **_k: [])
    openvault.reset_vault_cache()
    return armed_openvault


def _silent(monkeypatch: pytest.MonkeyPatch) -> None:
    """It gives no answer at all, and what it said before is not asked for again."""
    monkeypatch.setattr(openvault_client, "request_json", lambda *_a, **_k: (0, None))
    freeroute.arming(fresh=True)


def _label() -> str:
    found = config.active_provider()
    return found.label if found else ""


def test_who_was_there_a_moment_ago_is_still_there(vault: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _label() == "openvault"
    _silent(monkeypatch)
    assert _label() == "openvault" and llm.resolve_route().connector == "openvault"
    monkeypatch.setattr(openvault, "STILL_THERE_S", 0.0)
    assert _label() == ""
    with pytest.raises(llm.LLMError, match="no model provider configured"):
        llm.resolve_route()


def test_who_was_never_there_is_not(vault: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _silent(monkeypatch)
    assert _label() == ""


@pytest.mark.parametrize("says", [{"sealed": True}, {"pooled": 0, "hops": []}, {"status_code": 401}])
def test_what_it_says_is_believed_at_once_and_silence_after_it_is_no_yes(vault: Any, monkeypatch: pytest.MonkeyPatch, says: dict[str, Any]) -> None:
    assert _label() == "openvault"
    for name, value in says.items():
        setattr(vault, name, value)
    freeroute.arming(fresh=True)
    assert _label() == ""
    _silent(monkeypatch)
    assert _label() == ""


@pytest.mark.asyncio
async def test_the_call_itself_is_not_made_until_openvault_says_that_it_is_there(vault: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """So nothing goes out on a memory. The runtime waits for this refusal and asks again (``_BUSY``)."""
    assert _label() == "openvault"
    _silent(monkeypatch)
    with pytest.raises(llm.LLMError, match="FreeRoute not armed: OpenVault unreachable"):
        await llm.chat(llm.resolve_route().model, [{"role": "user", "content": "hi"}])
    assert not vault.chat_calls
