"""Standing / session / one-off approval ladder. Server source of truth.

Chrome Settings used to keep this in localStorage, so a mutating tool could
skip the operator while the process itself still treated every call as
one-off. The book is the crew-wide floor: per-agent grants may only tighten
it (see ``policy.decide``). Standing and tripped circuits persist under
``data/crew/approvals.json``; session grants die with the process.

Per-agent approval policy (ported from the C2 crew-harness-gap-wave branch):
``ApprovalPolicy`` and ``decide_with_approvals`` fold one agent's approve /
auto / reject lists into ``policy.decide``'s verdict. The security property:
an agent's approval policy may only make a decision stricter, never looser.
If a per-agent ``auto_tools`` list could turn CONFIRM or DENY into ALLOW, any
model that can call ``spawn_agent`` could mint itself an unattended
computer-control agent. So ``auto_tools`` is read only where the base
decision was already ALLOW. Refusals name the layer that produced them, so a
transcript says which gate fired (KB R-0011). Not wired into a caller yet.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from CortexOS.crew.policy import ALLOW, CONFIRM, DENY, TAKEOVER

MODE_ONE_OFF = "one-off"
MODE_SESSION = "session"
MODE_STANDING = "standing"
MODES = frozenset({MODE_ONE_OFF, MODE_SESSION, MODE_STANDING})
CIRCUIT_TRIPS = 3
LAW = (
    "Ladder: one-off, then session, then standing allowlist. Revocable. "
    "Repeated deny trips the circuit-breaker. Per-agent grants only tighten "
    "crew policy."
)


def parse_mode(raw: str | None) -> str:
    value = (raw or "").strip().lower().replace("_", "-")
    if value in MODES:
        return value
    raise ValueError(f"unknown ladder mode '{raw}'")


def tool_names(*parts: str) -> frozenset[str]:
    out: set[str] = set()
    for raw in parts:
        text = str(raw or "").strip()
        if not text:
            continue
        out.add(text)
        if "." in text:
            out.add(text.split(".", 1)[-1])
    return frozenset(out)


class ApprovalBook:
    """Crew-wide ladder. Empty path keeps the book in memory (tests)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._mode = MODE_ONE_OFF
        self._allow: dict[str, str] = {}
        self._session: dict[str, str] = {}
        self._circuit: dict[str, int] = {}
        self._streak: dict[str, int] = {}
        self._load()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": self._mode,
                "allow": dict(self._allow),
                "session": dict(self._session),
                "circuit": dict(self._circuit),
                "law": LAW,
            }

    def set_mode(self, mode: str) -> dict[str, Any]:
        parsed = parse_mode(mode)
        with self._lock:
            self._mode = parsed
            self._persist()
        return self.snapshot()

    def revoke(self, tool: str | None = None) -> dict[str, Any]:
        with self._lock:
            if tool:
                keys = tool_names(tool)
                for key in keys:
                    self._allow.pop(key, None)
                    self._session.pop(key, None)
                    self._circuit.pop(key, None)
                    self._streak.pop(key, None)
            else:
                self._allow.clear()
                self._session.clear()
                self._circuit.clear()
                self._streak.clear()
                self._mode = MODE_ONE_OFF
            self._persist()
        return self.snapshot()

    def record_approve(self, tool: str) -> dict[str, Any]:
        key = str(tool or "").strip()
        if not key:
            return self.snapshot()
        with self._lock:
            for name in tool_names(key):
                self._streak.pop(name, None)
                self._circuit.pop(name, None)
            if self._mode == MODE_SESSION:
                self._session[key] = MODE_SESSION
            elif self._mode == MODE_STANDING:
                self._allow[key] = MODE_STANDING
            self._persist()
        return self.snapshot()

    def record_deny(self, tool: str) -> dict[str, Any]:
        key = str(tool or "").strip()
        if not key:
            return self.snapshot()
        with self._lock:
            n = int(self._streak.get(key) or 0) + 1
            self._streak[key] = n
            if n >= CIRCUIT_TRIPS:
                self._circuit[key] = n
                for name in tool_names(key):
                    self._allow.pop(name, None)
                    self._session.pop(name, None)
                self._allow.pop(key, None)
                self._session.pop(key, None)
                self._mode = MODE_ONE_OFF
                self._persist()
        return self.snapshot()

    def broken(self, tool: str) -> bool:
        keys = tool_names(tool)
        with self._lock:
            return any(name in self._circuit for name in keys)

    def covers(self, *parts: str) -> str | None:
        keys = tool_names(*parts)
        with self._lock:
            if any(name in self._circuit for name in keys):
                return None
            if any(name in self._allow for name in keys):
                return MODE_STANDING
            if any(name in self._session for name in keys):
                return MODE_SESSION
        return None

    def _load(self) -> None:
        path = self.path
        if path is None or not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        try:
            self._mode = parse_mode(str(raw.get("mode") or MODE_ONE_OFF))
        except ValueError:
            self._mode = MODE_ONE_OFF
        self._allow = _str_map(raw.get("allow"), MODE_STANDING)
        self._circuit = _int_map(raw.get("circuit"))

    def _persist(self) -> None:
        path = self.path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mode": self._mode,
            "allow": dict(self._allow),
            "circuit": dict(self._circuit),
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _str_map(raw: Any, default: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        name = str(key).strip()
        if not name:
            continue
        text = str(value or "").strip() or default
        out[name] = text
    return out


def _int_map(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in raw.items():
        name = str(key).strip()
        if not name:
            continue
        try:
            out[name] = int(value)
        except (TypeError, ValueError):
            continue
    return out


# --- Per-agent approval policy: may only tighten ``policy.decide`` ---------

# How much friction each decision carries. The final decision must never rank
# below the base one; ``_strictest`` is the only place that comparison lives.
_RANK: dict[str, int] = {ALLOW: 0, CONFIRM: 1, TAKEOVER: 2, DENY: 3}

LAYER_POLICY = "crew policy"
LAYER_AGENT = "agent approvals"


def _names(tool: str, server: str | None) -> set[str]:
    """Every spelling of one tool call.

    The operator writes ``Type`` or ``windows-mcp.Type`` in a grant; the model
    sees the sanitized ``mcp_windows-mcp_Type``. All three must hit the same
    rule or a reject list would be silently bypassed by whichever spelling the
    caller happened to use.
    """
    names = {tool}
    if server:
        names.add(f"{server}.{tool}")
        names.add(f"mcp_{server}_{tool}")
    return names


def _tool_list(val: Any) -> tuple[str, ...]:
    """Parse a tool-name list off spawn args: list, JSON array, or CSV string.

    Tool lists arrive from an LLM tool call, so they are as likely to be the
    string ``"Type, Click"`` as a real list. Dropping an unparsed list silently
    would turn a reject list into no protection at all.
    """
    if isinstance(val, str):
        text = val.strip()
        if not text:
            return ()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                return tuple(str(x).strip() for x in parsed if str(x).strip())
        return tuple(p.strip() for p in text.split(",") if p.strip())
    if isinstance(val, Iterable):
        return tuple(str(x).strip() for x in val if str(x).strip())
    return ()


@dataclass(frozen=True)
class ApprovalPolicy:
    """One agent's human-in-the-loop arms. Every field can only add friction.

    ``approve_tools`` - always take the per-call operator confirm, even where
    ``policy.decide`` said ALLOW (a read-only tool the operator still wants to
    watch land).
    ``auto_tools`` - skip the confirm, but *only* where the base decision was
    already ALLOW. Never an upgrade path out of CONFIRM, TAKEOVER or DENY.
    ``reject_tools`` - always DENY, with ``reject_reason`` in the refusal.
    """

    approve_tools: frozenset[str] = field(default_factory=frozenset)
    auto_tools: frozenset[str] = field(default_factory=frozenset)
    reject_tools: frozenset[str] = field(default_factory=frozenset)
    reject_reason: str = "on the agent's reject list"

    @classmethod
    def from_spawn_args(cls, args: Mapping[str, Any] | None) -> ApprovalPolicy:
        """Build from a ``spawn_agent`` tool call's raw arguments."""
        args = args or {}
        return cls(
            approve_tools=frozenset(_tool_list(args.get("approve_tools"))),
            auto_tools=frozenset(_tool_list(args.get("auto_tools"))),
            reject_tools=frozenset(_tool_list(args.get("reject_tools"))),
            reject_reason=str(args.get("reject_reason") or "on the agent's reject list"),
        )

    def is_empty(self) -> bool:
        """True when this policy has nothing to say - the base decision stands."""
        return not (self.approve_tools or self.auto_tools or self.reject_tools)

    def as_dict(self) -> dict[str, list[str]]:
        """Sorted plain data, for persisting on an agent row or a transcript."""
        return {
            "approve_tools": sorted(self.approve_tools),
            "auto_tools": sorted(self.auto_tools),
            "reject_tools": sorted(self.reject_tools),
        }


EMPTY = ApprovalPolicy()


def _strictest(base: str, candidate: str) -> str:
    """Whichever of the two carries more friction. Unknown names read as DENY."""
    return candidate if _RANK.get(candidate, 3) > _RANK.get(base, 3) else base


def decide_with_approvals(
    base: tuple[str, str],
    tool: str,
    *,
    server: str | None = None,
    approvals: ApprovalPolicy | None = None,
) -> tuple[str, str]:
    """Fold an agent's :class:`ApprovalPolicy` into ``policy.decide``'s verdict.

    ``base`` is the ``(decision, reason)`` pair straight from ``policy.decide``.
    The result is never less strict than ``base``: ``auto_tools`` is consulted
    only on the ALLOW arm, so master-switch, arming and mutating-tool confirms
    survive any per-agent configuration. The returned reason names the layer
    that decided so the transcript can show why nothing happened.

    Not the same function as ``policy.decide_with_approvals``, which applies
    the crew-wide :class:`ApprovalBook` ladder inside ``policy.decide``.
    """
    decision, reason = base
    pol = approvals or EMPTY

    if decision not in _RANK:
        # An unrecognised verdict is not something to interpret optimistically.
        return DENY, f"{LAYER_POLICY}: unknown decision {decision!r} for '{tool}'"

    names = _names(tool, server)

    if names & pol.reject_tools:
        return DENY, f"{LAYER_AGENT}: '{tool}' is {pol.reject_reason}"

    if decision == DENY:
        return DENY, f"{LAYER_POLICY}: {reason}"

    if decision in (CONFIRM, TAKEOVER):
        if names & pol.auto_tools:
            # Named and refused on purpose: silence here would let an operator
            # believe a tool was auto-approved when every call still stops.
            return decision, (
                f"{LAYER_POLICY}: {reason} "
                f"(agent auto_tools cannot loosen a {decision} decision)"
            )
        return decision, f"{LAYER_POLICY}: {reason}"

    # decision == ALLOW: the only arm where the agent layer may act.
    if names & pol.approve_tools:
        return _strictest(decision, CONFIRM), (
            f"{LAYER_AGENT}: '{tool}' is on the agent's approve list, "
            "operator confirm required"
        )
    if names & pol.auto_tools:
        return ALLOW, f"{LAYER_AGENT}: '{tool}' auto-approved within a policy ALLOW"
    return ALLOW, f"{LAYER_POLICY}: {reason}"
