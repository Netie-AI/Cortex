"""Model calls for the insight roles, through OpenVault FreeRoute only.

Founder ruling, 2026-12-02: no Claude API (Anthropic) spend for DMS or Cortex
testing or use. Free models only. So every role needs an explicit pin
(``INSIGHT_PIN_<ROLE>``), and an Anthropic pin is refused before the call. If
OpenVault ever serves Anthropic anyway (a pin is a preference, not a promise),
the run stops instead of spending more.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

ROLES = ("lead", "analyst", "verifier", "writer")
_BLOCKED_PREFIXES = ("anthropic/", "claude")
#: A strict refusal that names a wait this short is a passing rate limit (parallel
#: units can park a free hop for seconds): wait, then send the same pin again. A
#: longer wait, or none named, still raises. A daily quota stops the run, and
#: ``resume`` picks it up from the journal. No other model is ever tried.
STRICT_WAIT_MAX_S = 30
STRICT_RETRIES = 3


class PaidModelRefused(RuntimeError):
    """A paid (Anthropic) model was pinned or served. The run stops."""


@dataclass(slots=True)
class Reply:
    ok: bool
    text: str = ""
    requested: str = ""
    served: str = ""
    reason: str = ""
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)


class ModelPort(Protocol):
    def call(self, role: str, messages: list[dict[str, str]], *, max_tokens: int) -> Reply:
        ...


def _blocked(model_id: str, provider: str = "") -> bool:
    mid = (model_id or "").strip().lower()
    return provider.strip().lower() == "anthropic" or mid.startswith(_BLOCKED_PREFIXES)


def model_name(model_id: str) -> str:
    """The last path segment, lowercased: ``groq/openai/gpt-oss-120b`` -> ``gpt-oss-120b``."""
    return (model_id or "").strip().lower().rsplit("/", 1)[-1]


def pins_from_env() -> dict[str, str]:
    return {
        role: os.environ.get(f"INSIGHT_PIN_{role.upper()}", "").strip() for role in ROLES
    }


class FreeRouteModels:
    """One FreeRoute call per step. The served model is what gets stamped."""

    def __init__(
        self,
        pins: dict[str, str] | None = None,
        *,
        timeout: float = 120.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.pins = {**pins_from_env(), **(pins or {})}
        self.timeout = timeout
        self._sleep = sleep
        if os.environ.get("CORTEX_FREEROUTE_ROLE", "").strip() == "1":
            # On OpenVault a role overrides the model, so a pin would not hold and
            # the verifier could be served by the writer's model (A2 probe, 2026-12-02).
            raise ValueError("unset CORTEX_FREEROUTE_ROLE: a role overrides the per-role pins")
        for role, pin in self.pins.items():
            if pin and _blocked(pin):
                raise PaidModelRefused(
                    f"INSIGHT_PIN_{role.upper()}={pin} is a paid Anthropic model; "
                    "pin a free model (founder ruling 2026-12-02)"
                )

    def call(self, role: str, messages: list[dict[str, str]], *, max_tokens: int) -> Reply:
        pin = self.pins.get(role, "")
        if not pin:
            return Reply(
                ok=False,
                reason=f"no pin for role {role}: set INSIGHT_PIN_{role.upper()} to a free model",
            )
        from CortexOS.integrations import freeroute

        for attempt in range(STRICT_RETRIES + 1):
            started = time.monotonic()
            try:
                out = freeroute.complete(
                    f"insight.{role}",
                    messages,
                    max_tokens=max_tokens,
                    timeout=self.timeout,
                    pin=pin,
                    pin_source="insight_agents",
                    egress="leave",
                )
                break
            except freeroute.FreeRouteStrictError as exc:
                wait = exc.retry_after_s
                if attempt >= STRICT_RETRIES or wait is None or wait > STRICT_WAIT_MAX_S:
                    raise
                self._sleep(float(max(1, wait)))
        latency = (time.monotonic() - started) * 1000.0
        stamp = out.stamp
        served = (stamp.served_model or stamp.served or "") if stamp else ""
        provider = (stamp.served_provider or "") if stamp else ""
        if _blocked(served, provider):
            raise PaidModelRefused(
                f"OpenVault served {provider or '?'}:{served} for role {role}; "
                "paid models are off for DMS and Cortex (founder ruling 2026-12-02)"
            )
        if not out.ok:
            return Reply(ok=False, requested=pin, served=served, reason=out.reason or "call failed")
        if model_name(served) != model_name(pin):
            # A pin is a preference on OpenVault; a fallback hop must not stand in
            # for the pinned model, or the verifier may be the writer's model.
            return Reply(
                ok=False, requested=pin, served=served, reason=f"served {served or '?'}, pinned {pin}"
            )
        if (out.finish_reason or "").lower() == "length":
            # A reply cut at max_tokens is a failure, not an answer.
            return Reply(ok=False, requested=pin, served=served, reason="reply cut at max_tokens")
        return Reply(
            ok=True,
            text=out.text,
            requested=pin,
            served=served,
            latency_ms=latency,
            usage=dict(out.usage or {}),
        )
