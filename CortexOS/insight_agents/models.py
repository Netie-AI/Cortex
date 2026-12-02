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
from dataclasses import dataclass, field
from typing import Any, Protocol

ROLES = ("lead", "analyst", "verifier", "writer")
_BLOCKED_PREFIXES = ("anthropic/", "claude")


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


def pins_from_env() -> dict[str, str]:
    return {
        role: os.environ.get(f"INSIGHT_PIN_{role.upper()}", "").strip() for role in ROLES
    }


class FreeRouteModels:
    """One FreeRoute call per step. The served model is what gets stamped."""

    def __init__(self, pins: dict[str, str] | None = None, *, timeout: float = 120.0) -> None:
        self.pins = {**pins_from_env(), **(pins or {})}
        self.timeout = timeout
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

        started = time.monotonic()
        out = freeroute.complete(
            f"insight.{role}",
            messages,
            max_tokens=max_tokens,
            timeout=self.timeout,
            pin=pin,
            pin_source="insight_agents",
            egress="leave",
        )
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
