"""Crew-owned wake ticks. Control GET-displays them; Control never POSTs.

This is not a second A2A mailbox. Mailbox cursors stay on
:class:`CortexOS.crew.a2a.Mailbox` (``drain(after_seq=...)``). A wake is a
named tick the operator can see on the belt: timer, confirm, mailbox-nonempty
as a *derived* flag, never a parallel inbox.

Crew owns the tick. Engine Crew serves ``GET /crew/wakes`` and the belt
snapshot. Hung converse on :8020 is not restarted from here (R-0015). Belt
does not HTTP-ping Cortex; ``cortex.detail`` is ``not probed``.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from CortexOS.crew.belt import TicketLeaseLedger, stamp_items
from CortexOS.crew.queue import JobQueue
from CortexOS.crew.store import CrewStore


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class WakeBoard:
    """In-process tick list for one CrewApp. Not durable across process death.

    Persistence of work is the transcript and the job queue. A wake is a
    signal that something is waiting *now*. Restarting Crew rebuilds derived
    ticks from store/mailbox rather than replaying a lost in-memory list.
    """

    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []

    def arm(self, kind: str, note: str, *, state: str = "pending") -> dict[str, Any]:
        kind_s = (kind or "timer").strip() or "timer"
        note_s = (note or "").strip()
        row = {
            "id": _new_id(),
            "kind": kind_s,
            "state": (state or "pending").strip() or "pending",
            "note": note_s,
        }
        self._items.append(row)
        return dict(row)

    def list(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._items]

    def public(self) -> list[dict[str, Any]]:
        return [
            {"kind": row["kind"], "state": row["state"], "note": row["note"]}
            for row in self._items
        ]

    def snapshot(self) -> dict[str, Any]:
        """JSON for ``GET /crew/wakes``. Talk liveness is 200 + this body."""
        return {"ok": True, "wakes": self.public()}

    def clear(self) -> None:
        self._items.clear()


def _ticket_item(row: dict[str, Any]) -> dict[str, Any]:
    ticket = str(row.get("ticket") or "").strip()
    repo = str(row.get("repo") or "").strip()
    number: int | None = None
    if "#" in ticket:
        _left, right = ticket.rsplit("#", 1)
        if right.isdigit():
            number = int(right)
    return {
        "repo": repo,
        "number": number,
        "title": ticket or str(row.get("owner_pr") or ""),
        "ready": str(row.get("role") or "") != "SEATED",
    }


def _fetched_item(row: dict[str, Any]) -> dict[str, Any]:
    spec = str(row.get("spec") or "").strip()
    repo = str(row.get("repo") or "").strip()
    number: int | None = None
    raw = row.get("number")
    if isinstance(raw, int):
        number = raw
    elif isinstance(raw, str) and raw.isdigit():
        number = int(raw)
    elif "#" in spec:
        right = spec.rsplit("#", 1)[-1]
        if right.isdigit():
            number = int(right)
    return {
        "repo": repo or (spec.rsplit("#", 1)[0] if "#" in spec else ""),
        "number": number,
        "title": str(row.get("title") or spec),
        "ready": True,
        "url": str(row.get("url") or ""),
        "spec": spec,
    }


def conveyor(
    store: CrewStore,
    wakes: WakeBoard,
    queue: JobQueue,
    *,
    mailbox_nonempty: bool = False,
    assignments: list[dict[str, Any]] | None = None,
    data_dir: Path | None = None,
    leases: TicketLeaseLedger | list[dict[str, Any]] | None = None,
    hidden: Callable[[str], bool] = lambda _space_id: False,
) -> dict[str, Any]:
    """Display JSON for ``GET /v1/belt`` and ``GET /crew/belt``.

    Control proxies this as display-only. Crew owns leases and the tick.
    ``plan_for_next.decides_work_shape`` stays false: this snapshot does not
    pick the next writer. Cortex is not probed from the belt.
    Fetched GitHub issues come from the last /fetch cache on disk, not a live
    gh call (Control belt GET is 1.5s).
    """
    from CortexOS.crew import github as github_mod
    from CortexOS.crew.assign_router import map_public
    from CortexOS.crew.board import snapshot as board_snapshot

    board = board_snapshot()
    items = [_ticket_item(t) for t in board.get("tickets") or [] if isinstance(t, dict)]
    claimed = {
        str(row.get("ticket") or "")
        for row in (board.get("tickets") or [])
        if isinstance(row, dict)
    }
    claimed.update(
        str(row.get("owner_pr") or "")
        for row in (board.get("tickets") or [])
        if isinstance(row, dict)
    )
    if data_dir is not None:
        for row in github_mod.remembered_issues(data_dir):
            spec = str(row.get("spec") or "")
            if not spec or spec in claimed or row.get("seated"):
                continue
            items.append(_fetched_item(row))
    from CortexOS.crew import companies

    spaces = [s for s in store.list_spaces() if not hidden(s["id"])]  # a private thread is nobody else's to count
    spaces = companies.of_open(store, spaces)
    confirms: list[dict[str, Any]] = []
    agents: list[dict[str, Any]] = []
    for space in spaces:
        confirms.extend(store.pending_confirms(space["id"]))
        agents.extend(store.list_agents(space["id"]))
    public_wakes = wakes.public()
    if mailbox_nonempty and not any(w.get("kind") == "mailbox" for w in public_wakes):
        public_wakes = [
            *public_wakes,
            {"kind": "mailbox", "state": "pending", "note": "mailbox nonempty"},
        ]
    if isinstance(leases, TicketLeaseLedger):
        live_leases = leases.public()
    else:
        live_leases = list(leases or [])
    counts = dict(queue.counts())
    counts["leased"] = int(counts.get("leased") or 0) + len(live_leases)
    return {
        "bus": "github-issues",
        "tickets": {"items": stamp_items(items, live_leases), "unreachable": []},
        "handoffs": [],
        "cortex": {"ok": False, "detail": "not probed"},
        "plan_for_next": {"decides_work_shape": False, "needs_human": True},
        "wakes": public_wakes,
        "queue": counts,
        "confirms": [{"id": c["id"]} for c in confirms],
        "spaces": [{"id": s["id"]} for s in spaces],
        "agents": [{"id": a["id"], "name": a["name"]} for a in agents],
        "assignments": list(assignments or []),
        "assign_owner": (
            "Crew /assign (local bind). CLAIMS seating is Ticket Runner. "
            "Control does not assign."
        ),
        "assign_map": map_public(),
        "leases": live_leases,
        "lease_owner": (
            "Crew POST /crew/tickets/{id}/claim. Control does not lease."
        ),
        "converse": True,
    }
