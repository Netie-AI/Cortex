"""Export a finished run in the shape lane A2's scorer reads (dms#849, #653).

Only what was served is scored: the headline and the findings that passed the
final check. Each becomes a claim with the facts it rests on. A recommendation
is judgment and is not exported as a claim (code already refused any figure in
it that its claims do not hold).
"""

from __future__ import annotations

import os
from typing import Any


def _served_models(record: dict[str, Any], step: str) -> str:
    seen = sorted(
        {
            (u.get("stamps", {}).get(step) or {}).get("served", "")
            for u in record.get("units", {}).values()
        }
        - {""}
    )
    return ",".join(seen)


def scorer_report(
    record: dict[str, Any], *, company: str, dms_sha: str = "", claim_id: str = ""
) -> dict[str, Any]:
    """``claim_id`` set: a one-claim report (the headline) for a single-figure question."""
    claims_by_id: dict[str, dict[str, Any]] = {}
    facts_by_id: dict[str, dict[str, Any]] = {}
    for unit in record.get("units", {}).values():
        for claim in unit.get("verified", []):
            claims_by_id[claim["claim_id"]] = {**claim, "department": unit["department"]}
        for fact in unit.get("facts", []):
            facts_by_id[fact["fact_id"]] = fact

    report = record.get("report") or {}
    items = ([("headline", report["headline"])] if report.get("headline") else []) + [
        (f"finding_{i}", item) for i, item in enumerate(report.get("findings", []))
    ]
    claims: list[dict[str, Any]] = []
    cited_facts: list[str] = []
    for item_id, item in items:
        cited = [claims_by_id[c] for c in item["claim_ids"] if c in claims_by_id]
        departments = list(dict.fromkeys(c["department"] for c in cited))
        kind = "problem" if any(c.get("kind", "problem") == "problem" for c in cited) else (
            "observation"
        )
        claims.append(
            {
                "claim_id": item_id,
                "department": ", ".join(departments),
                "kind": kind,
                "text": item["text"],
                "fact_ids": list(item.get("fact_ids") or []),
            }
        )
        cited_facts.extend(item.get("fact_ids") or [])

    facts = [
        {
            "fact_id": f,
            "sql": facts_by_id[f].get("sql_used", ""),
            "columns": facts_by_id[f].get("columns", []),
            "rows": facts_by_id[f].get("rows", []),
        }
        for f in dict.fromkeys(cited_facts)
        if f in facts_by_id
    ]
    if claim_id:
        claims = [{**claims[0], "claim_id": claim_id}] if claims else []
        keep = set(claims[0]["fact_ids"]) if claims else set()
        facts = [f for f in facts if f["fact_id"] in keep]
    writer = ((report.get("stamp") or {}).get("served")) or _served_models(record, "claims")
    return {
        "company": company,
        "run_id": record.get("run_id", ""),
        "cortex_sha": record.get("cortex_sha", ""),
        "dms_sha": dms_sha or os.environ.get("INSIGHT_DMS_SHA", "") or "unknown",
        "models": {
            "writer": writer,
            "verifier": _served_models(record, "verify"),
            "analyst": _served_models(record, "claims"),
        },
        "claims": claims,
        "facts": facts,
    }
