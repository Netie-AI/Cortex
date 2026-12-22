"""The company's own Claude API key, used for this Crew's model calls (contract part F).

Only with sign-in on, and only for ``anthropic/`` models at Anthropic's own address. A saved
key never goes into the environment, where a child process or another provider could pick it
up. A key that is saved but cannot be opened stops the call with the reason: Crew does not
quietly go back to another provider.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from CortexOS.crew import signin, vault

if TYPE_CHECKING:
    from CortexOS.crew.config import Provider
    from CortexOS.crew.llm import Route

NAME = "ai.claude"
LABEL = "company-key"
# Set on every call, so CREW_ANTHROPIC_BASE_URL or litellm's own setting cannot send the key elsewhere.
BASE = "https://api.anthropic.com"
MODELS = {
    "claude-sonnet-5-6": "Claude Sonnet 5.6",
    "claude-opus-5-6": "Claude Opus 5.6",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}
DEFAULT_MODEL = "claude-sonnet-5-6"
_KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]{16,300}")


class KeyProblem(ValueError):
    """One plain sentence for the owner, never with the key in it."""


def saved() -> dict[str, Any] | None:
    """``{last4, note (the model), at}`` when a company key is in use, else None."""
    return vault.info(NAME) if signin.enabled() else None


def check(key: Any, model: Any) -> tuple[str, str]:
    key = "".join(str(key or "").split()) if isinstance(key, str) else ""
    if key.startswith("sk-ant-oat"):
        raise KeyProblem("That is somebody's personal plan sign-in. Make an API key for the company at console.anthropic.com.")
    if not _KEY.fullmatch(key):
        raise KeyProblem("That does not look like a Claude API key. It starts with sk-ant-.")
    if model not in MODELS:
        raise KeyProblem("Please choose one of the models in the list.")
    return key, str(model)


async def try_key(key: str, model: str) -> None:
    """One very small real call. Raises with what to do when Claude does not answer."""
    from CortexOS.crew import llm

    try:
        await llm.chat(
            f"anthropic/{model}",
            [{"role": "user", "content": "Reply with the word ok."}],
            max_tokens=8,
            timeout=30,
            api_key=key,
        )
    except llm.LLMError as exc:
        said = str(exc)
        if "AuthenticationError" in said or "PermissionDenied" in said:
            why = "Claude did not accept this key. Copy it again, or make a new one."
        elif "NotFoundError" in said:
            why = "This key cannot use that model. Choose another model."
        elif "RateLimitError" in said:
            why = "Claude says this key is over its limit just now. Wait a minute, then try again."
        elif "credit balance" in said:
            why = "This key has no credit left. Add credit at console.anthropic.com, then try again."
        else:
            why = "Claude could not be reached with this key. Check the internet connection, then try again."
        raise KeyProblem(why + " Nothing was saved.") from None


def provider() -> Provider | None:
    from CortexOS.crew.config import Provider

    held = saved()
    if held is None:
        return None
    return Provider(
        label=LABEL,
        model=f"anthropic/{held['note']}",
        source="The company's own Claude API key",
        configured=True,
        active=True,
        api_base=BASE,
        armed_via="vault",
    )


def route(provider_name: str | None, model: str | None) -> Route | None:
    """Every call of this Crew goes on the company's key while one is saved."""
    from CortexOS.crew.llm import LLMError, Route

    held = saved()
    if held is None:
        return None
    wanted = (model or "").strip() or f"anthropic/{held['note']}"
    if (provider_name or "").strip().lower() not in {"", LABEL, "anthropic"} or not wanted.startswith("anthropic/"):
        raise LLMError(
            f"This Crew uses the company's own Claude key, which cannot run '{wanted}'. "
            "Take that model off this helper, or remove the company key."
        )
    return Route(LABEL, wanted, BASE, "The company's own Claude API key", "litellm", "vault")


def key_for(model: str) -> str | None:
    """The key ``llm.chat`` spends on ``model``, or None when no company key is in use."""
    from CortexOS.crew.llm import LLMError

    if not str(model or "").startswith("anthropic/") or saved() is None:
        return None
    try:
        return vault.get(NAME)
    except vault.VaultError as exc:
        raise LLMError(str(exc)) from None
