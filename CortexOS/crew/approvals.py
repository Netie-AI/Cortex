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
transcript says which gate fired (KB R-0011).

``AskFirst`` is where a customer's helper gets its policy from: what a person
wants to be asked about before this helper does it. A person makes such a rule
behind the helper's name, and "Always allow" on a card takes it away again for
this helper and this kind of action. So "Always" can only ever lift a question
that a person asked for: a computer, a laptop, a new website, sending, paying
and deleting have their question from ``policy.decide``, and no rule here is
read before that one has said ALLOW.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from CortexOS.crew.policy import ALLOW, CONFIRM, DENY, TAKEOVER

if TYPE_CHECKING:
    from CortexOS.crew.netie_brain import Person
    from CortexOS.crew.store import CrewStore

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


# --- What one helper asks about first, as a person set it -----------------


@dataclass(frozen=True)
class Kind:
    """One kind of action that a person can take back."""

    label: str  # on the page, behind the helper's name
    does: str  # in a sentence: "Accounts may add tasks without asking"
    back: str  # how it is taken back


#: Only what is taken back with one press. The key is the tool's own name, whole: a tool of a connected server is called
#: "server.name" and never matches. Something that sends, pays, deletes, moves a computer or opens a new website has no
#: place here, so its card has no "Always", and asking for one is refused.
UNDOABLE: dict[str, Kind] = {
    "save_record": Kind("Save to your company record", "save to your company record", "Each change can be undone in Activity."),
    "add_task": Kind("Add tasks", "add tasks", "A task can be undone or deleted."),
    "doc_new": Kind("Write new docs", "write new docs", "A doc can be deleted and brought back."),
}
ONCE_ONLY = "This can only be allowed each time. It cannot be taken back afterwards."


class RuleError(ValueError):
    """Refused, in one plain sentence."""


def always_for(tool: Any, helper: str) -> dict[str, str] | None:
    """What "Always allow" on this card would cover, in words. Nothing when it may not be offered.

    ``helper`` is whose chat it is, also when somebody it brought in asks: the rule holds for all of them.
    """
    kind = UNDOABLE.get(str(tool or ""))
    return {"kind": str(tool), "words": f"{helper} may {kind.does} without asking. {kind.back}"} if kind else None


_RULES = """
CREATE TABLE IF NOT EXISTS ask_first (
    space_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    first INTEGER NOT NULL,
    by_id TEXT NOT NULL,
    by_name TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (space_id, kind)
);
"""


class AskFirst:
    """What a person wants to be asked about, for each helper. In the chat's own database, so a restart keeps it.

    Only ``put`` writes, only a page calls it, and it wants the person. No tool, no argument of a tool and no message
    leads there. Whoever a helper brings in asks about the same things: the rule belongs to the chat they work in.
    """

    def __init__(self, store: CrewStore) -> None:
        self.store = store
        with store._lock:
            store._db.executescript(_RULES)

    def _rows(self, space_id: str) -> dict[str, dict[str, Any]]:
        with self.store._lock:
            return {r["kind"]: dict(r) for r in self.store._db.execute("SELECT * FROM ask_first WHERE space_id = ?", (space_id,))}

    def policy(self, space_id: str) -> ApprovalPolicy:
        """A row that nobody could have pressed, for a kind that is not on the list, says nothing."""
        return ApprovalPolicy(approve_tools=frozenset(k for k, r in self._rows(space_id).items() if r["first"] and k in UNDOABLE))

    def same_as(self, space_id: str, chats: Iterable[str]) -> None:
        """The room of a job asks about what the helpers in it are asked about in their own chats. What a person allowed in
        this room for good stays allowed there."""
        with self.store._lock:
            for chat in dict.fromkeys(chats):
                self.store._db.execute("INSERT OR IGNORE INTO ask_first SELECT ?, kind, first, by_id, by_name, at FROM ask_first WHERE space_id = ? AND first = 1", (space_id, chat))
            self.store._db.commit()

    def listing(self, space_id: str, offered: Iterable[str]) -> list[dict[str, Any]]:
        """For the page behind the name: each kind this helper has a tool for, and whether it asks first."""
        rows, has = self._rows(space_id), set(offered)
        return [
            {"id": k, "label": kind.label, "back": kind.back, "first": bool(rows.get(k, {}).get("first")), "by": rows.get(k, {}).get("by_name", ""), "at": rows.get(k, {}).get("at")}
            for k, kind in UNDOABLE.items()
            if k in has
        ]

    def put(self, space_id: str, kind: Any, first: bool, by: Person) -> None:
        """``first`` True: ask from now on. False: "Always allow", for this helper and this kind of action only.

        Each one stands in the activity log, with who did it.
        """
        from CortexOS.crew import activity, bots
        from CortexOS.crew.netie_brain import Brain, BrainError

        if str(kind or "") not in UNDOABLE:
            raise RuleError(ONCE_ONLY)
        try:
            Brain._real(by)  # Netie, a helper and nobody are not a person
        except BrainError as exc:
            raise RuleError(str(exc)) from exc
        with self.store._lock:
            self.store._db.execute(
                "INSERT INTO ask_first (space_id, kind, first, by_id, by_name, at) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (space_id, kind) DO UPDATE SET first = excluded.first, by_id = excluded.by_id, by_name = excluded.by_name, at = excluded.at",
                (space_id, str(kind), int(first), by.id, by.name, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
            self.store._db.commit()
        hidden = bots.BotStore(self.store).room_of(space_id) not in {"", "company"}
        whose = "a private thread" if hidden else str((self.store.get_space(space_id) or {}).get("title") or "a helper")
        activity.record("person", "switched on asking for" if first else "switched off asking for", f"{whose}: {UNDOABLE[str(kind)].label}", "ok", {})
