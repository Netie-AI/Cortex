"""Agent lifecycle hooks (P16) — observers plus an explicit veto.

Register observers fired around ``call_action``: ``before_action``,
``after_action``, ``on_denied`` (the Cursor beforeSubmitPrompt/afterAgentResponse
pattern, engine-side). Observers are fire-and-forget: ``fire`` swallows every
exception, including ``HookVeto``, so a bad observer cannot break the write path.

Veto hooks are a separate registry. ``check_veto`` returns the reason from the
first ``HookVeto`` and swallows every other exception. No registered veto hook
means ``check_veto`` returns None. ``call_action`` consults
``check_veto("before_action", ctx)`` only after registry, RBAC, and confirm
denies, and before the tool runs. A reason is ledgered and raised as
``SdkDenied`` with that veto's verdict. The tool does not run.

A built-in ``before_action`` veto reads ``CORTEX_CONTEXT_PRESSURE_MAX``. When
that value is a positive base-10 integer, the veto fires with verdict
``context_pressure`` if ``len(json.dumps(ctx, default=str))`` exceeds the cap.
Unset, empty, zero, or non-integer leaves the write path unchanged.

A built-in ``after_action`` scanner flags any secret pattern that appears in a
returned result (output-secrets scanner, P16) on top of the runner's param
sanitize — belt and braces for tools that return fetched/derived content.

Permission pipeline order (distill Claude Code v2.1.212 — do not reorder):
  hooks → deny → ask(confirm) → mode → allow → callback
``PERMISSION_PIPELINE`` records that order. The SDK write path is:
registry deny → RBAC deny → confirm_required → veto → before_action observers
→ F8 allowlist/sanitize/compliance → after_action observers. Deny remains
un-bypassable.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

EVENTS = ("before_action", "after_action", "on_denied")
Hook = Callable[[dict], None]

# Documented evaluation order for hosts. Do not reorder; vetoes are not this tuple.
PERMISSION_PIPELINE = (
    "hooks",
    "deny",
    "ask",
    "mode",
    "allow",
    "callback",
)

_HOOKS: dict[str, list[Hook]] = {e: [] for e in EVENTS}
_VETO_HOOKS: dict[str, list[Hook]] = {e: [] for e in EVENTS}
_last_veto_verdict: ContextVar[str | None] = ContextVar(
    "cortex_agent_sdk_last_veto_verdict",
    default=None,
)


class HookVeto(Exception):
    """A veto hook refused the action. Only ``check_veto`` honors this.

    ``fire`` swallows it. An observer cannot block the write path by raising
    ``HookVeto``; register the callable with ``register_veto_hook`` instead.
    """

    def __init__(self, reason: str, verdict: str):
        self.reason = str(reason)
        self.verdict = str(verdict)
        super().__init__(self.reason)


def register_agent_hook(event: str, fn: Hook) -> None:
    if event not in _HOOKS:
        raise ValueError(f"unknown hook event {event!r}; choose from {EVENTS}")
    _HOOKS[event].append(fn)


def register_veto_hook(event: str, fn: Hook) -> None:
    """Register a veto hook. Separate from observers; only ``HookVeto`` blocks."""
    if event not in _VETO_HOOKS:
        raise ValueError(f"unknown hook event {event!r}; choose from {EVENTS}")
    _VETO_HOOKS[event].append(fn)


def clear_agent_hooks(event: str | None = None) -> None:
    """Drop user hooks (keeps built-ins). Test/host hygiene between runs."""
    for e in ([event] if event else EVENTS):
        _HOOKS[e] = [h for h in _HOOKS[e] if getattr(h, "_builtin", False)]
        _VETO_HOOKS[e] = [h for h in _VETO_HOOKS[e] if getattr(h, "_builtin", False)]


def fire(event: str, ctx: dict[str, Any]) -> None:
    for fn in _HOOKS.get(event, ()):
        try:
            fn(ctx)
        except Exception:  # observers must never break the write path
            pass


def last_veto_verdict() -> str | None:
    """Verdict of the ``HookVeto`` just returned by :func:`check_veto`, else None."""
    return _last_veto_verdict.get()


def check_veto(event: str, ctx: dict[str, Any]) -> str | None:
    """Return the first ``HookVeto`` reason, or None when nothing blocks.

    Only ``HookVeto`` blocks. Any other exception is swallowed and does not
    block. No registered veto hooks returns None. A returned reason's verdict
    is ``last_veto_verdict()``; a None return clears it.
    """
    _last_veto_verdict.set(None)
    for fn in tuple(_VETO_HOOKS.get(event, ())):
        try:
            fn(ctx)
        except HookVeto as veto:
            _last_veto_verdict.set(veto.verdict)
            return veto.reason
        except Exception:
            continue
    return None


def _pressure_cap() -> int | None:
    """Positive base-10 integer from ``CORTEX_CONTEXT_PRESSURE_MAX``, else None.

    Unset, empty, zero, or non-integer disables the pressure veto. A leading
    ``+`` is still that integer. A minus sign or a fraction is not.
    """
    raw = os.environ.get("CORTEX_CONTEXT_PRESSURE_MAX")
    if raw is None:
        return None
    text = raw.strip()
    if text.startswith("+"):
        text = text[1:]
    if not text.isdigit():
        return None
    value = int(text)
    if value <= 0:
        return None
    return value


def _veto_context_pressure(ctx: dict[str, Any]) -> None:
    cap = _pressure_cap()
    if cap is None:
        return
    size = len(json.dumps(ctx, default=str))
    if size > cap:
        raise HookVeto(
            f"context length {size} exceeds CORTEX_CONTEXT_PRESSURE_MAX {cap}",
            "context_pressure",
        )


def _scan_output_secrets(ctx: dict[str, Any]) -> None:
    result = ctx.get("result")
    if not isinstance(result, dict):
        return
    try:
        from scripts.secrets_scan import scan_text
    except Exception:
        return
    findings = scan_text(json.dumps(result, default=str))
    if findings:
        result["secrets_flagged"] = sorted({name for name, _ in findings})


_scan_output_secrets._builtin = True  # type: ignore[attr-defined]
register_agent_hook("after_action", _scan_output_secrets)

_veto_context_pressure._builtin = True  # type: ignore[attr-defined]
register_veto_hook("before_action", _veto_context_pressure)
