"""CORTEX-COT-CLIMB: CoT / route / improve above FreeRoute (Cortex #212).

Consumes the public Crew FreeRoute adapter (``arming``, ``complete``,
``extract_sql``, ``validate_sql``). Does not own arming, measured pick,
identity, or engine generative-ask wiring. Those are PR #215 / #211.

Think-path loop:
  think (FreeRoute purpose=think) -> generate SQL (purpose=generative_ask)
  -> ontology validate -> gen_cfsm.route_step -> improve or stop.

Reuses G1 already on tip: ``generate_ir`` / ``compile_ir`` / ``execute_cfsm``
(``dag_runner``) / ``route_step`` / ``collapse_score``. The compiled G1 node
plan is consumed in think/SQL prompts (not a sidecar stamp only). Improve
re-thinks with prior SQL + route_step. JEPA stays the cosine proxy
(PARKING_LOT P21). Unarmed is fail-closed REFUSE: no invented CoT, no SQL, no
values. Validated SQL is ABSTAIN (not executed). Never CERTIFIED. Never
COMPLETE. DMS #180 gen 57.69% / exact 38.46% WRONG=0 @ d2f116a6 is the frozen
baseline; this module does not replace it with a better %. Like-with-like is
the pinned 26 ids from that covering SHA -- not a 5-item fixture, not a
label-only n==26. this_run.exact scores against oracle gold SQL
(``bench/oracle``, never the L0 serve set; #343) when the case id /
expected_sql is present; missing gold is not invented 38.46%. A case whose id
or question text is in the serve set is excluded from the score and named. The
oracle never copies frozen held-out; a run with no gold stamps ``NO_GOLD``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from CortexOS.execution.gen_cfsm import (
    ALLOWED_HORIZONS,
    DECISION_AUDIT_FAIL,
    DECISION_CONTINUE,
    DECISION_FORCE_AUDIT,
    DECISION_REGENERATE,
    DECISION_TERMINATE,
    collapse_score,
    compile_ir,
    execute_cfsm,
    generate_ir,
    route_step,
)
from CortexOS.execution.scoreboard import embed_goal
from CortexOS.identifier_fold import fold_identifier
from CortexOS.insights import schema_context as schema_mod
from CortexOS.ontology import measures, value_domain
from CortexOS.ontology.registry import pack_dir_for

HORIZON = 3
JEPA_PATH = "proxy"
SLICE = "CORTEX-COT-CLIMB"
LIKE_WITH_LIKE_CORPUS = "dms-180-curated-26"
DMS_180_N = 26
# Frozen DMS #180 curated 26 ids+questions @ d2f116a6 (questions.yaml).
# Pin is identity only -- no scores. Measured gen is this-run, never invented.
DMS_180_CURATED: tuple[tuple[str, str], ...] = (
    ("cq_spend_by_country", "What is our total spend by supplier country?"),
    ("cq_stock_value_by_category", "What is total stock value by category?"),
    ("cq_sales_top5_value", "Top 5 selling SKUs by revenue"),
    ("cq_sku_count", "How many SKUs do we have in inventory?"),
    ("cq_capacity_utilisation", "Show warehouse capacity utilisation"),
    ("cq_sales_top3_volume", "Top 3 SKUs by quantity sold"),
    ("cq_sku_count_by_category", "Show SKU count by category"),
    ("cq_low_stock_wh_a", "Which SKUs are below reorder level in warehouse A?"),
    ("ops_stock_value", "What is total stock value by category?"),
    ("ops_shipment_cost", "Show shipment cost by destination"),
    ("ops_spend_boundary", "What is our total spend by supplier country?"),
    ("trap_categoty", "Show top 3 categoty sales"),
    ("trap_last_month", "Just give me last month's number"),
    ("trap_short_paraphrase", "Are we short on anything the warehouse should worry about?"),
    ("cq_cold_storage", "Which locations are cold storage?"),
    ("cq_capacity_above_90", "Which locations are above 90 percent capacity?"),
    ("cq_expired_items", "Which items are expired?"),
    ("cq_chemicals_list", "List chemicals in inventory"),
    ("cq_supplier_ranking", "Rank suppliers by combined risk and lead time score"),
    ("cq_cctv_wh_a", "Show the CCTV camera for warehouse A"),
    ("trap_alerts_ungranted", "List active alerts across the warehouse network"),
    ("trap_high_risk_pending", "Which high-risk suppliers have pending shipments?"),
    ("ops_supplier_rank_boundary", "Rank suppliers by combined risk and lead time score"),
    ("trap_delayed_count", "How many delayed incoming shipments per warehouse?"),
    ("trap_stock_by_bin", "Show stock by storage bin"),
    ("trap_how_full_synonym", "how full is each warehouse"),
)
DMS_180_IDS: frozenset[str] = frozenset(row[0] for row in DMS_180_CURATED)
_BANNED_IDEA = ("langgraph", "langchain", "n8n", "langflow", "mybot")


def _baseline() -> dict[str, Any]:
    from CortexOS.crew import freeroute as fr

    body = dict(fr.DMS_180_BASELINE)
    body.setdefault("cite", "DMS #180 Formal GREEN @ d2f116a6")
    body.setdefault("gen", "57.69%")
    body.setdefault("exact", "38.46%")
    body.setdefault("wrong", 0)
    return body


def public_map() -> dict[str, Any]:
    """GET-shaped law. No model call. No numbers invented."""
    return {
        "ok": True,
        "slice": SLICE,
        "issue": 212,
        "execute": "POST /crew/insights {generate:true} -> cot_climb.climb",
        "insights_wire": (
            "generate=true runs CoT/route/improve via climb; FreeRoute G1-G6 stay on #215 @ 50267289"
        ),
        "complete": False,
        "status": "INCOMPLETE",
        "measured_baseline": _baseline(),
        "replaces_baseline": False,
        "invented_better": False,
        "like_with_like": False,
        "like_with_like_corpus": LIKE_WITH_LIKE_CORPUS,
        "like_with_like_n": DMS_180_N,
        "leftover": (
            "covering: exact vs oracle gold + G1 plan consumed in think; "
            "like-with-like only when pinned 26 ids @ d2f116a6; still INCOMPLETE"
        ),
        "jepa": "proxy cosine via gen_cfsm.collapse_score; no trained path named",
        "gencfsm": (
            "reuse generate_ir, compile_ir, execute_cfsm/dag_runner, route_step; "
            "G1 plan consumed in think/SQL"
        ),
        "exact": (
            "this_run.exact vs oracle gold (bench/oracle) when id/expected_sql present; "
            "serve-set cases excluded by name; no gold stamps NO_GOLD; never invent 38.46%"
        ),
        "freeroute": "consume crew.freeroute public API only; unarmed fail-closed",
        "prompt_harness": (
            "POST /crew/prompt-harness consumes measure_climb; leftover #212 OPEN"
        ),
        "excel_ppt": "deferred #197 #198 #199",
        "live_5000_ci": False,
        "dms_sot": False,
        "issue_211_complete": False,
        "issue_212_complete": False,
        "issue_227_complete": False,
    }


def _ranked_columns(ranking: Mapping[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in ranking.get("locations") or []:
        where = row.get("where") or {}
        table = fold_identifier(str(where.get("table") or row.get("id") or ""))
        if not table:
            continue
        cols = [str(c) for c in (where.get("columns") or []) if str(c).strip()]
        if cols:
            seen = out.setdefault(table, [])
            seen.extend(c for c in cols if c not in seen)
    return out


async def _call_runner(
    runner: Any,
    *,
    purpose: str,
    prompt: str,
    bearer: str | None,
) -> dict[str, Any]:
    try:
        out = await runner(None, purpose=purpose, prompt=prompt, bearer=bearer)
    except TypeError as exc:
        # Never re-send without the caller's bearer: that would spend Cortex's
        # own credential on a relayed call (PRD R3.4, C4). One attempt, refused.
        return {"ok": False, "reason": f"runner refused the call ({type(exc).__name__}); not retried without the caller's credential"}
    return out if isinstance(out, dict) else {}


def _cross_catalog_table(sql: str, outside: Any) -> bool:
    """True when a parsed table names a catalog the caller does not hold."""
    import sqlglot
    from sqlglot import exp

    try:
        trees = sqlglot.parse(sql or "", read="duckdb")
    except Exception:  # noqa: BLE001 - the validator names a parse failure
        return False
    for tree in trees or []:
        if tree is None:
            continue
        for node in tree.find_all(exp.Table):
            if outside(node):
                return True
    return False


def _check_sql(
    fr: Any,
    sql: str,
    ranking: Mapping[str, Any],
    allowed: set[str],
    columns: dict[str, list[str]],
) -> dict[str, Any]:
    """Static SQL check for this ranking's catalog.

    A caller catalog (``source=space``) is checked by the shared naming rule:
    qualified names exactly as declared, a bare name only when it resolves to
    one declared table, columns only where the caller declared them. The pack
    path refuses a catalog qualifier before the FreeRoute table check.
    """
    from CortexOS.insights.caller_ontology import SOURCE_CALLER

    if ranking.get("source") == SOURCE_CALLER:
        from CortexOS.insights.caller_sql import validate_caller_sql

        declared = {t: list(columns.get(t) or []) for t in allowed}
        return validate_caller_sql(sql, declared)
    # JOIN-GRANT-ZW: a character sqlglot keeps in a name and DuckDB reads as
    # whitespace hides a table from every check. Refused here, before the frozen
    # FreeRoute validator, for the same reason as the catalog check below.
    from CortexOS.sql_codepoints import hidden_codepoint_reason

    hidden = hidden_codepoint_reason(sql or "")
    if hidden:
        return {"ok": False, "sql": None, "tables": [], "reason": hidden, "check": "refused"}
    # The pack session names no catalog. A three-part name is another database.
    # Checked here so the frozen FreeRoute validator is not the allowlist for it.
    from CortexOS.dms.sql_guardrail import catalog_outside_caller

    outside = _cross_catalog_table(sql, catalog_outside_caller)
    if outside:
        return {
            "ok": False,
            "sql": None,
            "tables": [],
            "reason": "cross-catalog table reference refused",
            "check": "refused",
        }
    return fr.validate_sql(sql, allowed, columns=columns)


def _allowed_tables(ranking: Mapping[str, Any]) -> set[str]:
    """Ranked table names folded as DuckDB compares them (ASCII case only).

    A Unicode ``lower()`` here would hand the caller-catalog check ``äpfel`` for
    a declared ``"Äpfel"``, which DuckDB resolves to a different table.
    """
    tables: set[str] = set()
    for row in ranking.get("locations") or []:
        table = ((row.get("where") or {}).get("table") or row.get("id") or "")
        if table:
            tables.add(fold_identifier(str(table)))
    for row in list(ranking.get("metrics") or []) + list(ranking.get("certified") or []):
        for table in (row.get("where") or {}).get("tables") or []:
            tables.add(fold_identifier(str(table)))
    return tables


def like_with_like(corpus: str, ids: Sequence[str]) -> bool:
    """True only on the frozen 26 ids. n==26 with a label is not enough."""
    got = [str(x).strip() for x in ids if str(x).strip()]
    return (
        (corpus or "").strip() == LIKE_WITH_LIKE_CORPUS
        and len(got) == DMS_180_N
        and set(got) == DMS_180_IDS
    )


def normalize_sql(sql: str) -> str:
    """Stdlib fold for exact compare. Not a second SQL engine.

    Keywords, identifiers, and whitespace outside quotes are folded.
    Quoted string literal case is preserved: DuckDB compares text
    values case-sensitively, so ``'Chemicals'`` is not ``'chemicals'``.
    """
    raw = sql or ""
    out: list[str] = []
    i = 0
    n = len(raw)
    pending_space = False
    while i < n:
        ch = raw[i]
        if ch == "'":
            start = i
            i += 1
            while i < n:
                if raw[i] == "'":
                    i += 1
                    if i < n and raw[i] == "'":
                        i += 1
                        continue
                    break
                i += 1
            if pending_space and out:
                out.append(" ")
            pending_space = False
            out.append(raw[start:i])
            continue
        if ch == ";" or ch.isspace():
            if out:
                pending_space = True
            i += 1
            continue
        if pending_space and out:
            out.append(" ")
        pending_space = False
        out.append(ch.lower())
        i += 1
    return "".join(out)


def sql_exact(got: str, gold: str) -> bool:
    """Exact only when both sides exist. Empty SQL is never an exact hit."""
    if not (got or "").strip() or not (gold or "").strip():
        return False
    return normalize_sql(got) == normalize_sql(gold)


_GOLD: dict[str, str] | None = None


def oracle_gold_sql() -> dict[str, str]:
    """Gold from bench/oracle only. Never the L0 serve set (certified_queries.yaml, #343)."""
    global _GOLD
    if _GOLD is None:
        from CortexOS.crew import score_oracle

        _GOLD = score_oracle.oracle_gold_sql()
    return _GOLD


def gold_sql_for(case_id: str, expected_sql: str = "") -> str:
    """Case expected_sql wins. Else the oracle by id. Never invent gold."""
    pinned = (expected_sql or "").strip()
    if pinned:
        return pinned
    return oracle_gold_sql().get(str(case_id or "").strip(), "")


def curated_intents() -> list[dict[str, str]]:
    """Pinned #180 intents. No scores. Ranking filled at measure time."""
    return [{"id": i, "intent": q} for i, q in DMS_180_CURATED]


def _idea_lines(ideas: Sequence[str] | None) -> list[str]:
    out: list[str] = []
    for raw in ideas or []:
        text = str(raw).strip()
        if not text:
            continue
        low = text.lower()
        if any(mark in low for mark in _BANNED_IDEA):
            continue
        out.append(text[:240])
        if len(out) >= 8:
            break
    return out


def _declared_values(ranking: Mapping[str, Any]) -> dict[str, dict[str, list[str]]]:
    """#387: canonical values the engine pack's ontology declares, for the prompt only.

    Read here, not put on the ranking: the ranking is echoed on the wire. A caller
    catalog (``source`` set) is the caller's own schema; the pack is not consulted.
    """
    if ranking.get("source"):
        return {}
    # Same pack as insights._pack_dir: the DMS ask spine.
    return value_domain.prompt_values(value_domain.load_value_domains(pack_dir_for("dms")))


def _declared_measures(ranking: Mapping[str, Any]) -> tuple[measures.Measure, ...]:
    """METRIC-SEMANTICS-01: measures the engine pack's ontology declares.

    Same scope as ``_declared_values``: a caller catalog is the caller's own
    schema, so the pack's measures neither reach its prompt nor check its SQL.
    """
    if ranking.get("source"):
        return ()
    return measures.load_measures(pack_dir_for("dms"))


def _measure_lines(ranking: Mapping[str, Any]) -> list[str]:
    """Declared measure definitions for the tables in play (never chosen by question words)."""
    found = measures.prompt_lines(_declared_measures(ranking), _allowed_tables(ranking))
    if not found:
        return []
    return [
        "- declared measures (compute these exactly as defined, filter included):",
        *("  " + line for line in found),
    ]


def _measure_violation(ranking: Mapping[str, Any], sql: str) -> str:
    """Named reason when ``sql`` aggregates a declared measure without its filter; else ''."""
    declared = _declared_measures(ranking)
    if not declared or not sql:
        return ""
    found = measures.check_sql(sql, declared, measures.ontology_schema(pack_dir_for("dms")))
    return "; ".join(dict.fromkeys(v.reason() for v in found))


def _ontology_lines(ranking: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    declared = _declared_values(ranking)
    for row in ranking.get("locations") or []:
        where = row.get("where") or {}
        table = where.get("table") or row.get("id")
        cols = where.get("columns") or []
        # Every allowed column must reach the model. The prompt says
        # "use only these tables and columns"; a silent 24-cap hid the rest.
        lines.append(f"- {table}: {', '.join(str(c) for c in cols)}")
        for col, vals in (declared.get(str(table)) or {}).items():
            if col in cols:
                lines.append("  " + value_domain.prompt_line(str(table), col, vals))
    lines.extend(_measure_lines(ranking))
    for row in list(ranking.get("metrics") or [])[:12]:
        mid = row.get("id") or ""
        tables = (row.get("where") or {}).get("tables") or []
        if mid:
            lines.append(
                "- metric "
                + str(mid)
                + " tables="
                + ",".join(str(t) for t in tables[:8])
            )
    for row in list(ranking.get("certified") or [])[:8]:
        where = row.get("where") or {}
        q = where.get("question") or row.get("id")
        if q:
            lines.append(f"- certified question: {q}")
    for row in list(ranking.get("joins") or [])[:12]:
        src = row.get("from") or ""
        dst = row.get("to") or ""
        if src and dst:
            lines.append(f"- join {src} -> {dst}")
    return lines


def _g1_plan_lines(g1: Mapping[str, Any] | None) -> list[str]:
    plan = list((g1 or {}).get("plan") or [])
    if not plan:
        return []
    lines = [
        "G1 cFSM PLAN (reuse generate_ir/compile_ir/dag_runner; not a second engine):"
    ]
    for row in plan:
        if not isinstance(row, Mapping):
            continue
        nid = str(row.get("id") or "")
        kind = str(row.get("kind") or "")
        if nid:
            lines.append(f"- {nid}: {kind}")
    return lines


def _prompt_ontology_lines(
    ranking: Mapping[str, Any], schema_context: str | None
) -> list[str]:
    """Pack table lines, or the caller schema when one was sent.

    The caller schema replaces the pack list. It is not appended to it.
    """
    text = schema_mod.supplied_schema(schema_context)
    if text:
        return [schema_mod.untrusted_schema_block(text)]
    return _ontology_lines(ranking)


def _think_prompt(
    intent: str,
    ranking: Mapping[str, Any],
    *,
    critique: str = "",
    ideas: Sequence[str] | None = None,
    g1: Mapping[str, Any] | None = None,
    prior_sql: str = "",
    decision: str = "",
    schema_context: str | None = None,
) -> str:
    lines = [
        "Think which ontology tables and metrics answer the intent.",
        "Do not emit SQL. Do not invent warehouse numbers, keys, or live CI.",
        "ONTOLOGY:",
        *_prompt_ontology_lines(ranking, schema_context),
        *_g1_plan_lines(g1),
        f"INTENT: {intent}",
    ]
    idea_lines = _idea_lines(ideas)
    if idea_lines:
        lines.extend(["", "DISTILL IDEAS (Netie-native; not a second engine):", *idea_lines])
    if prior_sql.strip():
        lines.extend(
            ["", "PRIOR SQL (improve this; do not copy numbers):", prior_sql.strip()[:1500]]
        )
    if decision.strip():
        lines.append("G1 route_step: " + decision.strip())
    if critique.strip():
        lines.extend(
            ["", "PRIOR REFUSAL (improve the plan, do not emit SQL):", critique.strip()]
        )
    return "\n".join(lines)


def _sql_prompt(
    intent: str,
    ranking: Mapping[str, Any],
    *,
    critique: str = "",
    think: str = "",
    ideas: Sequence[str] | None = None,
    g1: Mapping[str, Any] | None = None,
    query_plan: Mapping[str, Any] | None = None,
    schema_context: str | None = None,
) -> str:
    lines = [
        "ONTOLOGY (use only these tables and columns):",
        *_prompt_ontology_lines(ranking, schema_context),
        *_g1_plan_lines(g1),
        "",
        f"INTENT: {intent}",
    ]
    if isinstance(query_plan, Mapping):
        measure = str(query_plan.get("measure") or "").strip()
        if measure:
            lines.append(f"ONTOLOGY PLAN measure={measure}")
            group_by = query_plan.get("group_by")
            if group_by:
                lines.append("group_by=" + str(group_by)[:240])
            filters = query_plan.get("filters")
            if filters:
                lines.append("filters=" + str(filters)[:240])
    if think.strip():
        lines.extend(["", "THINK (use this plan; do not copy numbers):", think.strip()[:2000]])
    idea_lines = _idea_lines(ideas)
    if idea_lines:
        lines.extend(["", "DISTILL IDEAS (Netie-native; not a second engine):", *idea_lines])
    lines.append("Emit one DuckDB SELECT. SQL only. No invented numeric answers.")
    if critique.strip():
        lines.extend(["", "PRIOR REFUSAL (improve, do not repeat):", critique.strip()])
    return "\n".join(lines)


def _pct(num: int, den: int) -> str:
    if den <= 0:
        return "0.00%"
    return f"{(100.0 * num / den):.2f}%"


def coverage_report(
    outcomes: Sequence[Mapping[str, Any]],
    *,
    corpus: str = "",
    excluded: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Report this-run coverage vs frozen #180 baseline. Never replaces it.

    ``excluded`` cases (serve-set id or question, #343) are not in any number
    here; they are listed by id with their named reason.
    """
    n = len(outcomes)
    validated = sum(1 for row in outcomes if row.get("valid"))
    wrong = sum(1 for row in outcomes if row.get("wrong"))
    exact_hit = sum(1 for row in outcomes if row.get("exact"))
    gold_n = sum(1 for row in outcomes if row.get("gold"))
    gen_label = _pct(validated, n)
    exact_label = _pct(exact_hit, n)
    ids = [str(row.get("id") or "") for row in outcomes]
    like = like_with_like(corpus, ids)
    gen_improved = False
    exact_improved = False
    if like and wrong == 0:
        try:
            gen_improved = float(gen_label.rstrip("%")) > 57.69
        except ValueError:
            gen_improved = False
        try:
            exact_improved = float(exact_label.rstrip("%")) > 38.46
        except ValueError:
            exact_improved = False
    improved = gen_improved or exact_improved
    this_corpus = (
        LIKE_WITH_LIKE_CORPUS
        if like
        else (corpus.strip() or "cortex-cot-climb fixture, not DMS #180 curated 26")
    )
    if like:
        note = "like-with-like vs DMS #180 curated 26 @ d2f116a6; baseline not replaced"
    elif excluded:
        note = "serve-set cases excluded (#343); not like-with-like vs DMS #180"
    else:
        note = "different corpus; do not replace DMS #180 numbers"
    from CortexOS.crew import score_oracle

    gold = score_oracle.gold_stamp(n, gold_n)
    if n and gold["status"] == score_oracle.NO_GOLD:
        note = f"{score_oracle.NO_GOLD}: exact is not a score; {note}"
    report: dict[str, Any] = {
        "ok": True,
        "complete": False,
        "status": "INCOMPLETE",
        "slice": SLICE,
        "measured_baseline": _baseline(),
        "replaces_baseline": False,
        "invented_better": False,
        "like_with_like": like,
        "this_run": {
            "n": n,
            "validated": validated,
            "wrong": wrong,
            "gen": gen_label,
            "exact": exact_label,
            "exact_matched": exact_hit,
            "gold_n": gold_n,
            "gold": gold["status"],
            "corpus": this_corpus,
            "like_with_like": like,
        },
        "vs_baseline": {
            "baseline_gen": "57.69%",
            "baseline_exact": "38.46%",
            "baseline_wrong": 0,
            "this_run_gen": gen_label,
            "this_run_exact": exact_label,
            "like_with_like": like,
            "improved": improved,
            "note": note,
        },
        "jepa": JEPA_PATH,
        "issue_211_complete": False,
        "issue_212_complete": False,
        "issue_227_complete": False,
        "outcomes": [dict(row) for row in outcomes],
        "gold": gold,
    }
    reasons = sorted({str(row.get("reason") or "") for row in excluded})
    score_oracle.stamp(
        report,
        excluded,
        counts_toward_score=score_oracle.GOLDEN_NOT_RESPLIT not in reasons,
    )
    if excluded and n == 0:
        report["ok"] = False
        report["status"] = "REFUSE"
        report["refuse_reason"] = f"{score_oracle.ALL_EXCLUDED}:" + ",".join(reasons)
    return report


def _envelope(
    *,
    ok: bool,
    status: str,
    arm: Mapping[str, Any],
    identity: str,
    climb: Mapping[str, Any],
    sql: str | None = None,
    valid: bool = False,
    route: Any = None,
    refuse_reason: str = "",
    tables: list[str] | None = None,
    note: str = "",
    stamp: Any = None,
    check: str = "",
    validator: str = "",
    extracted_sql: str = "",
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ok": ok,
        "status": status,
        "phase": "generate",
        "sql": sql,
        "extracted_sql": extracted_sql or None,
        "valid": valid,
        "values": [],
        "identity": identity,
        "route": route,
        "stamp": stamp if isinstance(stamp, dict) else None,
        "check": check,
        "validator": validator,
        "refuse_reason": refuse_reason,
        "arming": dict(arm),
        "text": "",
        "tables": tables or [],
        "note": note,
        "climb": dict(climb),
        "measured_baseline": _baseline(),
        "complete": False,
    }
    return body


def _climb_meta(**extra: Any) -> dict[str, Any]:
    body = {
        "slice": SLICE,
        "horizon": HORIZON,
        "jepa": JEPA_PATH,
        "gencfsm": "reused",
        "complete": False,
        "status": "INCOMPLETE",
        "measured_baseline": _baseline(),
        "replaces_baseline": False,
        "invented_better": False,
        "think_consumed": False,
        "g1_consumed": False,
        "prior_sql_consumed": False,
        "steps": [],
        "final": None,
        "g1": None,
    }
    body.update(extra)
    return body


def _ir_plan(ir: Mapping[str, Any]) -> list[dict[str, str]]:
    plan: list[dict[str, str]] = []
    for node in ir.get("nodes") or []:
        if not isinstance(node, Mapping):
            continue
        nid = str(node.get("id") or "")
        if not nid:
            continue
        plan.append({"id": nid, "kind": str(node.get("kind") or "")})
    return plan


async def _g1_skeleton(intent: str, run_id: str) -> dict[str, Any]:
    """Reuse G1 GENERATE -> COMPILE -> dag_runner execute. Not a model call."""
    ir = generate_ir(intent, HORIZON)
    plan = _ir_plan(ir)
    compiled = compile_ir(ir)
    if not compiled["ok"]:
        return {
            "ok": False,
            "stage": "compile",
            "errors": compiled.get("errors") or [],
            "horizon": HORIZON,
            "node_count": len(ir.get("nodes") or []),
            "plan": plan,
        }
    try:
        report = await execute_cfsm(
            ir,
            {"prompt": intent, "session_id": run_id},
            predicates=[{"type": "nonempty"}],
        )
    except Exception as exc:  # noqa: BLE001 - skeleton must not invent-green
        return {
            "ok": False,
            "stage": "execute",
            "errors": [f"execute:{exc}"],
            "horizon": HORIZON,
            "plan": plan,
        }
    return {
        "ok": bool(report.get("ok")),
        "stage": report.get("stage"),
        "verdict": report.get("verdict"),
        "horizon": report.get("horizon") or HORIZON,
        "node_count": report.get("node_count"),
        "errors": report.get("errors") or [],
        "plan": plan,
    }


async def climb(
    intent: str,
    ranking: Mapping[str, Any],
    *,
    complete: Any | None = None,
    bearer: str | None = None,
    ideas: Sequence[str] | None = None,
    query_plan: Mapping[str, Any] | None = None,
    schema_context: str | None = None,
) -> dict[str, Any]:
    """CoT/route/improve through FreeRoute. Fail-closed when unarmed."""
    from CortexOS.crew import freeroute as fr

    text = (intent or "").strip()
    identity = fr.identity_for("generative_ask")
    arm = fr.arming()
    if not arm.get("armed"):
        return _envelope(
            ok=False,
            status="REFUSE",
            arm=arm,
            identity=identity,
            climb=_climb_meta(final="UNARMED", reason="FreeRoute unarmed"),
            refuse_reason=(
                "OpenVault FreeRoute unarmed: "
                + str(arm.get("detail") or "unreachable")
                + " (no invent-green keys; no invent-green CoT)"
            ),
        )

    run_id = "cot-" + uuid.uuid4().hex[:8]
    g1 = await _g1_skeleton(text or "empty", run_id)
    if not g1.get("ok") and g1.get("stage") == "compile":
        return _envelope(
            ok=False,
            status="REFUSE",
            arm=arm,
            identity=identity,
            climb=_climb_meta(final="G1_COMPILE_FAIL", g1=g1),
            refuse_reason="gen_cfsm compile refused the think-path IR",
        )

    supplied = schema_mod.supplied_schema(schema_context)
    declared: dict[str, list[str]] | None = None
    if supplied:
        # The string never becomes the allowlist. Parse declared tables and
        # columns, then narrow the caller grant when one exists.
        from CortexOS.insights.caller_ontology import SOURCE_CALLER

        parsed = schema_mod.parsed_catalog(supplied)
        if ranking.get("source") == SOURCE_CALLER:
            declared = schema_mod.narrow_catalog(schema_mod.grant_catalog(ranking), parsed)
        else:
            declared = parsed
        allowed = set(declared)
    else:
        allowed = _allowed_tables(ranking)
    if not allowed:
        return _envelope(
            ok=False,
            status="REFUSE",
            arm=arm,
            identity=identity,
            climb=_climb_meta(final="NO_ONTOLOGY", g1=g1),
            refuse_reason=(
                "no ranked ontology tables; cannot prove SQL stays in scope "
                "(no invent-green CoT)"
            ),
        )
    runner = complete or fr.complete
    columns = _ranked_columns(ranking)
    idea_list = _idea_lines(ideas)
    g1_consumed = bool(_g1_plan_lines(g1))
    prior_sql_consumed = False
    last_sql = ""
    steps: list[dict[str, Any]] = []
    think_text = ""
    think = await _call_runner(
        runner,
        purpose="think",
        prompt=_think_prompt(
            text, ranking, ideas=idea_list, g1=g1, schema_context=supplied
        ),
        bearer=bearer,
    )
    if not think.get("ok"):
        return _envelope(
            ok=False,
            status="REFUSE",
            arm=arm,
            identity=think.get("identity") or identity,
            route=think.get("route"),
            stamp=think.get("stamp"),
            climb=_climb_meta(
                final="THINK_REFUSE",
                g1=g1,
                steps=steps,
                g1_consumed=g1_consumed,
            ),
            refuse_reason=str(think.get("refused") or "FreeRoute think refused"),
        )
    think_text = str(think.get("text") or "")
    steps.append(
        {
            "step": 0,
            "kind": "think",
            "purpose": "think",
            "ok": True,
            "decision": DECISION_CONTINUE,
            "g1_consumed": g1_consumed,
        }
    )

    critique = ""
    prev_collapse = 0.0
    stall = 0
    last_reason = "no sql"
    last_fed = ""
    goal_blob = text + " " + " ".join(sorted(allowed))
    goal_vec = embed_goal(goal_blob)

    for step in range(1, HORIZON + 1):
        stamps: list[Any] = []
        try:
            from CortexOS.integrations import freeroute as core

            journal = core.journal()
        except Exception:  # noqa: BLE001 - journal is optional on this consumer
            journal = None
        sql_prompt = _sql_prompt(
            text,
            ranking,
            critique=critique,
            think=think_text,
            ideas=idea_list,
            g1=g1,
            query_plan=query_plan,
            schema_context=supplied,
        )
        if journal is not None:
            with journal as stamps:
                gen = await _call_runner(
                    runner,
                    purpose="generative_ask",
                    prompt=sql_prompt,
                    bearer=bearer,
                )
        else:
            gen = await _call_runner(
                runner,
                purpose="generative_ask",
                prompt=sql_prompt,
                bearer=bearer,
            )
        if not gen.get("ok"):
            return _envelope(
                ok=False,
                status="REFUSE",
                arm=arm,
                identity=gen.get("identity") or identity,
                route=gen.get("route"),
                stamp=gen.get("stamp"),
                climb=_climb_meta(
                    final="GENERATE_REFUSE",
                    g1=g1,
                    steps=steps,
                    think_consumed=bool(think_text),
                    g1_consumed=g1_consumed,
                    prior_sql_consumed=prior_sql_consumed,
                ),
                refuse_reason=str(gen.get("refused") or "FreeRoute generative_ask refused"),
            )

        from CortexOS.dms.sql_extract import extract_statement
        from CortexOS.sql_attempts import note_sql

        pulled = extract_statement(str(gen.get("text") or ""))
        sql = pulled.sql
        extracted = str(sql or "").strip()
        # NAME-ECHO-INSIGHTS-01: this path checks SQL without the SQL gate, so
        # the statement is noted here for the response scrub at the route.
        note_sql(extracted)
        if supplied and extracted:
            # An ungranted table or join is refused before any retry. A retry
            # would put this SQL back in the next prompt. The reason names the
            # gate and does not include SQL.
            stop = schema_mod.ungranted_reason(extracted, supplied)
            if stop == schema_mod.UNANALYSABLE_JOIN:
                # The SQL gate names what it refuses (a table function,
                # LATERAL). Its name is the one served. With no such name
                # the join refusal stands: the statement is refused either way.
                from CortexOS.insights import caller_sql

                named = caller_sql.validate_caller_sql(extracted, declared or {})
                if not named.get("ok") and named.get("code") != caller_sql.UNDECLARED_COLUMN:
                    stop = schema_mod.public_sql_reason(str(named.get("reason") or stop))
            if stop:
                return _envelope(
                    ok=False,
                    status="REFUSE",
                    arm=arm,
                    identity=gen.get("identity") or identity,
                    route=gen.get("route"),
                    stamp=gen.get("stamp"),
                    sql=None,
                    climb=_climb_meta(
                        final="SCHEMA_REFUSE",
                        g1=g1,
                        steps=steps,
                        think_consumed=bool(think_text),
                        g1_consumed=g1_consumed,
                        prior_sql_consumed=prior_sql_consumed,
                    ),
                    refuse_reason=stop,
                )
        if sql is None:
            # Name why nothing was extracted (a second statement, no FROM)
            # instead of validating "" and reporting "empty sql".
            checked = {"ok": False, "sql": None, "tables": [], "reason": pulled.reason}
        elif supplied:
            from CortexOS.insights.caller_sql import UNDECLARED_COLUMN, validate_caller_sql

            checked = validate_caller_sql(sql, declared or {})
            column_miss = checked.get("code") == UNDECLARED_COLUMN
            if not checked.get("ok") and not column_miss:
                # Same refusal as the caller-catalog gate. sql stays unset so
                # a refused statement is never copied into sql_used.
                return _envelope(
                    ok=False,
                    status="REFUSE",
                    arm=arm,
                    identity=gen.get("identity") or identity,
                    route=gen.get("route"),
                    stamp=gen.get("stamp"),
                    sql=None,
                    climb=_climb_meta(
                        final="SCHEMA_REFUSE",
                        g1=g1,
                        steps=steps,
                        think_consumed=bool(think_text),
                        g1_consumed=g1_consumed,
                        prior_sql_consumed=prior_sql_consumed,
                    ),
                    refuse_reason=schema_mod.public_sql_reason(
                        str(checked.get("reason") or "refused")
                    ),
                )
            # Retryable on this path: an unbounded listing, and a column the
            # schema did not declare. Only the named reason goes back to the
            # model ("fed"), never the SQL or the undeclared name.
            fed = schema_mod.brute_force_reason(extracted) or (
                schema_mod.UNDECLARED_COLUMN if column_miss else ""
            )
            if fed:
                # The caller-facing reason stays what the gate said, for a
                # refusal once the horizon is spent.
                public = fed
                if fed == schema_mod.UNDECLARED_COLUMN:
                    public = schema_mod.public_sql_reason(str(checked.get("reason") or fed))
                checked = {"ok": False, "sql": None, "tables": [], "reason": public, "fed": fed}
        else:
            checked = _check_sql(fr, sql, ranking, allowed, columns)
            reason = str(checked.get("reason") or "")
            if not checked.get("ok") and reason.startswith(
                "cross-catalog table reference refused"
            ):
                # Same named refusal as the schema_context gate. sql stays
                # unset, so a refused statement is not copied into a later
                # prompt or into sql_used.
                return _envelope(
                    ok=False,
                    status="REFUSE",
                    arm=arm,
                    identity=gen.get("identity") or identity,
                    route=gen.get("route"),
                    stamp=gen.get("stamp"),
                    sql=None,
                    climb=_climb_meta(
                        final="CROSS_CATALOG",
                        g1=g1,
                        steps=steps,
                        think_consumed=bool(think_text),
                        g1_consumed=g1_consumed,
                        prior_sql_consumed=prior_sql_consumed,
                    ),
                    refuse_reason=schema_mod.public_sql_reason(reason),
                )
            if checked.get("ok"):
                # METRIC-SEMANTICS-01: a declared measure without its filter is a
                # named retry inside this horizon, never a served answer.
                broken = _measure_violation(ranking, str(checked.get("sql") or ""))
                if broken:
                    checked = {**checked, "ok": False, "reason": broken}
        if checked.get("ok"):
            last_sql = str(checked.get("sql") or "")
        elif not supplied:
            # Pack path: the improve step still sees the prior statement.
            # The schema_context path returns above, with sql left unset.
            last_sql = str(checked.get("sql") or sql or last_sql)
        try:
            from CortexOS.integrations import freeroute as core

            core.note_verdict(stamps, "static_valid" if checked.get("ok") else "static_fail")
        except Exception:  # noqa: BLE001 - scoring miss is not invent-green SQL
            pass
        predicates_pass = bool(checked.get("ok"))
        state_blob = think_text + " " + str(checked.get("sql") or sql or "")
        collapse = collapse_score(embed_goal(state_blob), goal_vec)
        routed = route_step(
            collapse=collapse,
            prev_collapse=prev_collapse,
            predicates_pass=predicates_pass,
            step_count=step,
            horizon=HORIZON,
            stall_count=stall,
        )
        stall = int(routed.get("stall_count") or 0)
        prev_collapse = collapse
        last_reason = str(checked.get("reason") or last_reason)
        last_fed = str(checked.get("fed") or "")
        granted = DECISION_TERMINATE if predicates_pass else routed["decision"]
        steps.append(
            {
                "step": step,
                "kind": "generate",
                "purpose": "generative_ask",
                "ok": predicates_pass,
                "collapse": round(collapse, 6),
                "decision": routed["decision"],
                "granted": granted,
                "reason": last_reason,
                "think_consumed": bool(think_text),
            }
        )
        if predicates_pass:
            return _envelope(
                ok=True,
                status="ABSTAIN",
                arm=arm,
                identity=gen.get("identity") or identity,
                route=gen.get("route"),
                stamp=gen.get("stamp"),
                sql=str(checked.get("sql") or ""),
                extracted_sql=extracted,
                valid=True,
                tables=list(checked.get("tables") or []),
                check=str(checked.get("check") or ""),
                note=(
                    "Validated SQL via FreeRoute CoT/route/improve. "
                    "Numbers not certified (not executed). not COMPLETE."
                ),
                climb=_climb_meta(
                    final=DECISION_TERMINATE,
                    g1=g1,
                    steps=steps,
                    attempts=step,
                    think_consumed=True,
                    g1_consumed=g1_consumed,
                    prior_sql_consumed=prior_sql_consumed,
                ),
            )
        if granted in (DECISION_FORCE_AUDIT,) or step >= HORIZON:
            break
        if granted in (
            DECISION_CONTINUE,
            DECISION_REGENERATE,
            DECISION_AUDIT_FAIL,
        ):
            critique = last_fed or last_reason
            from CortexOS.integrations.call_deadline import EXPLICIT_TASKS, count_as

            # Same purpose and the same pick task. The health count uses a
            # separate name so an improve call is not hidden inside crew-think.
            with count_as(EXPLICIT_TASKS["improve"]):
                think = await _call_runner(
                    runner,
                    purpose="think",
                    prompt=_think_prompt(
                        text,
                        ranking,
                        critique=critique,
                        ideas=idea_list,
                        g1=g1,
                        prior_sql=last_sql,
                        decision=str(granted),
                        schema_context=supplied,
                    ),
                    bearer=bearer,
                )
            if not think.get("ok"):
                return _envelope(
                    ok=False,
                    status="REFUSE",
                    arm=arm,
                    identity=think.get("identity") or identity,
                    route=think.get("route"),
                    stamp=think.get("stamp"),
                    climb=_climb_meta(
                        final="THINK_REFUSE",
                        g1=g1,
                        steps=steps,
                        think_consumed=bool(think_text),
                        g1_consumed=g1_consumed,
                        prior_sql_consumed=prior_sql_consumed,
                    ),
                    refuse_reason=str(think.get("refused") or "FreeRoute think refused"),
                )
            think_text = str(think.get("text") or think_text)
            prior_sql_consumed = prior_sql_consumed or bool(last_sql)
            steps.append(
                {
                    "step": step,
                    "kind": "think",
                    "purpose": "think",
                    "ok": True,
                    "decision": DECISION_CONTINUE,
                    "prior_sql_consumed": bool(last_sql),
                }
            )
            continue
        break

    if supplied and last_fed:
        # The schema_context gate still refuses by name once the horizon is
        # spent on a retryable reason. sql stays unset.
        return _envelope(
            ok=False,
            status="REFUSE",
            arm=arm,
            identity=identity,
            sql=None,
            climb=_climb_meta(
                final="SCHEMA_REFUSE",
                g1=g1,
                steps=steps,
                attempts=HORIZON,
                think_consumed=bool(think_text),
                g1_consumed=g1_consumed,
                prior_sql_consumed=prior_sql_consumed,
            ),
            refuse_reason=last_reason,
        )
    return _envelope(
        ok=False,
        status="REFUSE",
        arm=arm,
        identity=identity,
        climb=_climb_meta(
            final=DECISION_FORCE_AUDIT,
            g1=g1,
            steps=steps,
            attempts=HORIZON,
            think_consumed=bool(think_text),
            g1_consumed=g1_consumed,
            prior_sql_consumed=prior_sql_consumed,
        ),
        refuse_reason=(
            "CoT/route/improve exhausted horizon without ontology-valid SQL: "
            + last_reason
            + " (no invent-green SQL; not COMPLETE)"
        ),
    )


async def measure_climb(
    cases: Sequence[Mapping[str, Any]] | None = None,
    *,
    corpus: str = "",
    ideas: Sequence[str] | None = None,
    complete: Any | None = None,
) -> dict[str, Any]:
    """Coverage vs frozen #180 baseline. Not a live :5000 CI claim."""
    from CortexOS.crew import score_oracle

    rows: list[Mapping[str, Any]] = [c for c in (cases or []) if isinstance(c, Mapping)]
    if not rows and (corpus or "").strip() == LIKE_WITH_LIKE_CORPUS:
        rows = curated_intents()
    rows, excluded = score_oracle.split_scored(
        rows,
        lambda c: (str(c.get("id") or ""), str(c.get("intent") or "")),
        corpus=corpus,
    )
    idea_list = _idea_lines(ideas)
    outcomes: list[dict[str, Any]] = []
    ranking_fn: Any = None
    for case in rows:
        ranking = case.get("ranking") or {}
        if not ranking:
            if ranking_fn is None:
                from CortexOS.crew import insights as insights_mod

                ranking_fn = insights_mod.retrieve_ontology
            ranking = ranking_fn(str(case.get("intent") or ""))
        out = await climb(
            str(case.get("intent") or ""),
            ranking,
            complete=case.get("complete") or complete,
            ideas=idea_list,
        )
        wrong = bool(out.get("values")) or out.get("status") == "CERTIFIED"
        gold = gold_sql_for(
            str(case.get("id") or ""),
            str(case.get("expected_sql") or ""),
        )
        got = str(out.get("extracted_sql") or out.get("sql") or "")
        exact = sql_exact(got, gold)
        outcomes.append(
            {
                "id": case.get("id") or "",
                "ok": bool(out.get("ok")),
                "valid": bool(out.get("valid")),
                "wrong": wrong,
                "exact": exact,
                "gold": bool(gold),
                "status": out.get("status"),
                "final": (out.get("climb") or {}).get("final"),
            }
        )
    return coverage_report(outcomes, corpus=corpus, excluded=excluded)


assert HORIZON in ALLOWED_HORIZONS
assert len(DMS_180_CURATED) == DMS_180_N
assert len(DMS_180_IDS) == DMS_180_N
