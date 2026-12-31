"""The ``Asker`` port: the only way a figure enters an insight run.

Slice 1 asks the governed single-question loop (F-TBD-104 N3): DMS
``POST /v1/chat/ask`` on an origin running ``DMS_AI_FLOOR=1``. Cortex
``/dms/query`` is not used here: its answer engine replays certified queries
and rule metrics, so on a new company's schema it abstains.

The adapter follows the EngineBridge pattern: a configured URL, a bearer from
the environment, and an unreachable origin is a named refusal, never an
invented answer. Cortex calling DMS reverses the usual direction; that is a
measurement-only arrangement (no customer route). The serve-time contract is a
PRD item (AGENT_SYSTEM section 4).
"""

from __future__ import annotations

import os
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from CortexOS.insight_agents.types import Fact, rows_hash

FACT_ROWS_KEEP = 50


class Asker(Protocol):
    def tables(self, space_id: str) -> list[dict[str, Any]]:
        """``[{name, row_count, columns}]`` for the tables this Space may read."""

    def ask(self, question: str, space_id: str, tables: list[str]) -> dict[str, Any]:
        """One governed single-question ask. Returns the envelope as served."""


def _refusal(badge: str, why: str) -> dict[str, Any]:
    return {"abstained": True, "badge": badge, "answer": why, "rows": []}


class DmsAsker:
    """HTTP adapter for a DMS measurement origin. Never reads the warehouse itself."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        url = (base_url or os.environ.get("INSIGHT_DMS_URL") or "").strip()
        if not url:
            raise ValueError("no DMS origin: pass --dms-url or set INSIGHT_DMS_URL")
        self.base_url = url.rstrip("/")
        key = api_key if api_key is not None else os.environ.get("INSIGHT_DMS_KEY", "")
        self._headers = {"Authorization": f"Bearer {key.strip()}"} if key.strip() else {}
        self._timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=self._timeout, transport=self._transport, headers=self._headers
        )

    def tables(self, space_id: str) -> list[dict[str, Any]]:
        """The Space's own uploaded (bronze) tables, from ``/v1/library/data-map``.

        Not ``/v1/library/warehouse/tables``: for a Space that lists only the shared
        demo lake (``locations``, ``inventory``), so a run would plan its review on
        seven demo rows instead of the company's data (F-TBD-106 class).
        """
        params = {"space_id": space_id}
        with self._client() as client:
            resp = client.get(f"{self.base_url}/v1/library/data-map", params=params)
            resp.raise_for_status()
            body = resp.json()
            listed = body.get("bronze_tables") if isinstance(body, dict) else None
            out: list[dict[str, Any]] = []
            for item in listed if isinstance(listed, list) else []:
                name = str(item.get("table") or item.get("name") or "").strip()
                if not name:
                    continue
                prev = client.get(
                    f"{self.base_url}/v1/library/bronze/{quote(name, safe='')}/preview",
                    params={"space_id": space_id, "limit": 1},
                )
                cols: list[str] = []
                if prev.status_code == 200:
                    body = prev.json()
                    cols = [str(c.get("name", c)) if isinstance(c, dict) else str(c)
                            for c in body.get("columns") or []]
                out.append(
                    {"name": name, "row_count": int(item.get("row_count") or 0), "columns": cols}
                )
        return out

    def ask(self, question: str, space_id: str, tables: list[str]) -> dict[str, Any]:
        body: dict[str, Any] = {"question": question, "space_id": space_id}
        if tables:
            body["grounded_tables"] = tables[:32]
        try:
            with self._client() as client:
                resp = client.post(f"{self.base_url}/v1/chat/ask", json=body)
        except httpx.HTTPError as exc:
            return _refusal(
                "engine_offline", f"DMS origin unreachable at {self.base_url} ({type(exc).__name__})"
            )
        if resp.status_code != 200:
            return _refusal("engine_error", f"DMS returned {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        return data if isinstance(data, dict) else _refusal("engine_error", "non-object envelope")


def _as_dict_rows(rows: Any, columns: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            out.append(row)
        elif isinstance(row, (list, tuple)) and columns:
            out.append(dict(zip(columns, row, strict=False)))
    return out


def fact_from_envelope(
    envelope: dict[str, Any], *, fact_id: str, unit_id: str, question: str
) -> tuple[Fact | None, str]:
    """An executed, governed result is a fact. Anything else is a stated gap.

    E9: no executed query means no authority to state a figure. An abstained
    envelope, one with no rows, or one with no audit id (not governed) is not a
    fact, and its reason is kept.
    """
    if envelope.get("abstained"):
        why = envelope.get("abstain_reason") or envelope.get("answer") or "abstained"
        return None, f"abstained: {str(why)[:200]}"
    columns = [str(c) for c in envelope.get("columns") or []]
    rows = _as_dict_rows(envelope.get("rows"), columns)
    if not rows:
        return None, "no rows returned"
    audit_id = str(envelope.get("audit_id") or "").strip()
    if not audit_id:
        return None, "no audit id: not a governed result"
    if not columns:
        columns = list(rows[0].keys())
    kept = rows[:FACT_ROWS_KEEP]
    total = envelope.get("total_count") or envelope.get("row_count") or len(rows)
    fact = Fact(
        fact_id=fact_id,
        unit_id=unit_id,
        question=question,
        columns=columns,
        rows=kept,
        row_count=int(total),
        audit_id=audit_id,
        sql_used=str(envelope.get("sql_used") or ""),
        badge=str(envelope.get("badge") or ""),
        rows_hash=rows_hash(kept),
    )
    return fact, ""
