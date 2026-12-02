"""CREW-INSIGHTS: intent -> ontology (where + importance) -> constrained DMS ask.

Crew never executes SQL and never opens DuckDB. Ranked ontology locations
and metrics pick governed trial questions; ``EngineBridge`` runs them on
``POST /dms/query``. Generative-ask (when a model is needed) routes through
OpenVault FreeRoute: NL then ontology then SQL then validate. Envelopes are
CERTIFIED, ABSTAIN, or REFUSE. Every emitted number carries include /
exclude / unsure provenance. Missing provenance is fail-closed REFUSE.
Numbers are never invented or padded.

Excel/PPT/Copilot stay downstream (#197-#199). Heavy export should use the
existing Cloudflare Computer isolate hook (CREW-RUNTIME), not laptop Act.
1GB -> 10TB is a design target only -- not COMPLETE.

Keys stay on the OpenVault-armed Crew engine bridge. No second vault.
"""

from __future__ import annotations

import contextvars
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from CortexOS.crew.config import BACKEND_CF_COMPUTER
from CortexOS.crew.engine_bridge import EngineBridge
from CortexOS.crew.shell import CF_COMPUTER_SOURCE
from CortexOS.insights.caller_ontology import SOURCE_CALLER, CallerCatalog
from CortexOS.ontology.registry import load_link_types, load_object_types, pack_dir_for
from CortexOS.ontology.value_domain import LAKE_STALE

# Calls to freeroute.complete() during run_insights. None outside that call.
_model_calls: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar(
    "insights_model_calls", default=None
)
_log = logging.getLogger(__name__)

LAW = (
    "Intent then ontology (where to get data + which data is more important) "
    "then constrained DMS ask. CERTIFIED | ABSTAIN | REFUSE. Never invent "
    "numbers. Excel/PPT deferred to #197-#199. 1GB to 10TB is a design target "
    "only, not COMPLETE. Keys via the existing OpenVault-armed Crew engine "
    "bridge. No second vault. When a model is needed (generative-ask), route "
    "via OpenVault FreeRoute (local or cloud keys) and fail-closed when "
    "unarmed. Prefer Cloudflare Computer isolate for later heavy export; "
    "L0/L1 ask stays ontology then EngineBridge."
)

STATUSES = ("CERTIFIED", "ABSTAIN", "REFUSE")
MAX_TRIALS = 3
# INSIGHTS-CANCEL-01 (F137): the HTTP caller hung up, so the next model call is
# not sent. The ladder reads it as a refused call and stops where it is.
CLIENT_GONE = "client_disconnected: the caller closed the request; no further model call sent"
# Producer stamp for DMS Studio (plan_source_from_payload). Missing -> other.
PLAN_SOURCE_ONTOLOGY = "ontology_plan"
PLAN_SOURCE_BIND = "bind_plan"
PLAN_SOURCE_OTHER = "other"
PLAN_SOURCES = frozenset(
    {PLAN_SOURCE_ONTOLOGY, PLAN_SOURCE_BIND, PLAN_SOURCE_OTHER}
)
_SELECT_SQL = re.compile(r"(?is)^\s*(with|select)\b")
_ENGINE_LAYERS = frozenset(
    {"certified", "governed_metric", "query_skill", "l0", "l1", "governed"}
)
_ENGINE_BADGES = frozenset(
    {"certified", "governed_metric", "query_skill", "l0", "l1", "governed"}
)
# The phase/layer CortexOS.crew.l2_serve sets on the answer it serves. Its SQL
# is the model's generate SQL that l2_serve executed after its gates; it is not
# an EngineBridge answer even though its status is CERTIFIED.
_L2_SERVE_PHASE = "l2_serve"
_L2_SERVE_LAYER = "generated"

# Engine badges this spine will certify. L2/generated is free-form: refuse.
_CERTIFY_BADGES = frozenset(
    {
        "certified",
        "governed",
        "governed_metric",
        "query_skill",
        "l0",
        "l1",
    }
)
_ABSTAIN_BADGES = frozenset(
    {"abstain", "needs_clarification", "l3", "abstained", "reconfirm"}
)

_STOP = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "for",
        "and",
        "or",
        "to",
        "is",
        "are",
        "how",
        "many",
        "what",
        "which",
        "show",
        "list",
        "me",
        "please",
        "our",
        "do",
        "does",
        "can",
        "i",
        "we",
        "you",
        "with",
        "from",
        "by",
        "at",
        "be",
        "this",
        "that",
        "have",
        "has",
        "was",
        "were",
        "it",
        "as",
        "if",
        "not",
        "all",
        "any",
        "per",
    }
)
_FROM_RE = re.compile(r"\b(?:FROM|JOIN)\s+(?:[\w]+\.)?([A-Za-z_][\w]*)", re.I)
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _cot_public_map() -> dict[str, Any]:
    """GET stamp for #212. Consumes cot_climb.public_map; never claims COMPLETE."""
    from CortexOS.crew import cot_climb

    body = cot_climb.public_map()
    return {
        "execute": body["execute"],
        "complete": False,
        "status": "INCOMPLETE",
        "measured_baseline": body["measured_baseline"],
        "replaces_baseline": False,
        "invented_better": False,
        "like_with_like": False,
        "like_with_like_corpus": body.get("like_with_like_corpus"),
        "leftover": body.get("leftover") or "",
        "prompt_harness": body.get("prompt_harness") or "POST /crew/prompt-harness",
        "issue_211_complete": False,
        "issue_212_complete": False,
        "issue_227_complete": False,
        "jepa": body["jepa"],
    }


def _prompt_harness_public_map() -> dict[str, Any]:
    """GET stamp for #227. Consumes prompt_harness_climb; never closes #212."""
    from CortexOS.crew import prompt_harness_climb as harness

    body = harness.public_map()
    return {
        "execute": body["execute"],
        "complete": False,
        "status": "INCOMPLETE",
        "measured_baseline": body["measured_baseline"],
        "replaces_baseline": False,
        "invented_better": False,
        "like_with_like": False,
        "issue_212_complete": False,
        "issue_227_complete": False,
        "closes_212": False,
        "gpu_finetune": False,
        "distill": body["distill"],
    }


def public_law(*, shell_public: dict[str, Any] | None = None) -> dict[str, Any]:
    """GET map. No ask. No numbers. Control may display."""
    return {
        "ok": True,
        "law": LAW,
        "execute": "POST /crew/insights",
        "stable": "POST /v1/insights",
        "ontology": "GET /crew/insights/ontology?q=",
        "stable_ontology": "GET /v1/insights/ontology?q=",
        "statuses": list(STATUSES),
        "excel_ppt": "deferred #197 #198 #199",
        "scale": "1GB to 10TB is a design target only; not COMPLETE",
        "vault": "OpenVault-armed Crew engine bridge only. No second vault.",
        "freeroute": "GET /crew/freeroute ; POST /crew/freeroute purpose=prompt|think|act",
        "generate": (
            "POST /crew/insights {generate:true} CoT/route/improve via cot_climb "
            "then FreeRoute validate; complete=False. Consumers: POST /v1/insights "
            "{generate:true} (same run_insights)."
        ),
        "plan_source": (
            "ontology_plan only when this answer's SQL is NL then ontology "
            "plan then FreeRoute SQL then validate (a model wrote it), "
            "including that SQL as l2_serve executed and served it; "
            "served_* then name the model. A certified query that ontology "
            "resolved, served as stored with no model called, is other; "
            "served_reason and generative.check name it. Else other. Request "
            "mode=ontology_plan is not a stamp. Never bind_plan here."
        ),
        "cot_climb": _cot_public_map(),
        "prompt_harness": _prompt_harness_public_map(),
        "identity": "GET /crew/identity (keys stay in OpenVault custody)",
        "stable_identity": "GET /v1/insights/identity",
        "keys": "GET /v1/insights/keys (local vs cloud posture; no secrets)",
        "airgpt": "POST /dms/sidecar/insights (same run_insights; no parallel invent stack)",
        "consumers": {
            "dms": "POST /v1/insights - Cortex is compute; DMS stays consumer",
            "airgpt": "POST /v1/insights or POST /dms/sidecar/insights - skin, same path",
            "crew": "POST /crew/insights - chrome alias",
        },
        "export_runtime": export_runtime_hint(shell_public),
        "agents": (
            "Retrieve ontology first: locations are where to read; ranked "
            "metrics are which data is more important. Then ask. Generative-ask "
            "needs a model: OpenVault FreeRoute only, fail-closed if unarmed. "
            "generate=true runs CoT/route/improve via cot_climb; not COMPLETE. "
            "plan_source=ontology_plan only when generate SQL came from that "
            "ontology plan. Do not skip to SQL or export."
        ),
        "measured_baseline": {
            "cite": "DMS #180 Formal GREEN @ d2f116a6",
            "gen": "57.69%",
            "exact": "38.46%",
            "wrong": 0,
        },
    }


def export_runtime_hint(shell_public: dict[str, Any] | None = None) -> dict[str, Any]:
    """Reuse CREW-RUNTIME isolate. Do not run Excel/PPT here."""
    snap = dict(shell_public or {})
    backend = str(snap.get("backend") or "laptop")
    return {
        "prefer": BACKEND_CF_COMPUTER,
        "backend": backend,
        "source": CF_COMPUTER_SOURCE,
        "this_slice": "ask+ontology spine",
        "heavy_export": False,
        "excel_ppt": "deferred #197 #198 #199",
        "production": False,
        "preview": True,
    }


def _fold(token: str) -> str:
    t = token.lower()
    if len(t) > 3 and t.endswith("s"):
        return t[:-1]
    return t


def tokens(text: str) -> frozenset[str]:
    raw = _WORD_RE.findall((text or "").lower())
    out: set[str] = set()
    for word in raw:
        if word in _STOP or len(word) < 2:
            continue
        out.add(word)
        out.add(_fold(word))
    return frozenset(out)


def _norm(text: str) -> str:
    return " ".join(_WORD_RE.findall((text or "").lower()))


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _tables_in_sql(sql: str) -> tuple[str, ...]:
    found: list[str] = []
    for match in _FROM_RE.finditer(sql or ""):
        name = match.group(1).lower()
        if name not in found:
            found.append(name)
    return tuple(found)


def _numbers_from_text(text: str) -> set[str]:
    found: set[str] = set()
    for raw in _NUM_RE.findall(text or ""):
        found.add(_num_key(raw))
    return found


def _num_key(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        text = f"{value:.12g}"
        return text
    text = str(value).strip()
    if re.fullmatch(r"-?\d+\.0+", text):
        return text.split(".", 1)[0]
    return text


def _numbers_from_rows(rows: Any) -> set[str]:
    found: set[str] = set()
    if not isinstance(rows, list):
        return found
    for row in rows:
        if not isinstance(row, dict):
            continue
        for val in row.values():
            if isinstance(val, bool):
                continue
            if isinstance(val, (int, float)):
                found.add(_num_key(val))
            elif isinstance(val, str):
                found.update(_numbers_from_text(val))
    return found


def _score_overlap(intent: frozenset[str], hay: frozenset[str]) -> int:
    return len(intent & hay)


def _synonym_hit(intent_norm: str, phrases: list[str]) -> tuple[int, str]:
    """Longest phrase contained in the intent wins."""
    best_score = 0
    best = ""
    for raw in phrases:
        phrase = _norm(raw)
        if not phrase:
            continue
        words = [w for w in phrase.split() if w not in _STOP]
        if phrase == intent_norm:
            score = 50 + 10 * max(1, len(words))
        elif phrase and phrase in intent_norm:
            score = 20 + 8 * max(1, len(words))
        else:
            overlap = _score_overlap(tokens(phrase), tokens(intent_norm))
            score = overlap * 2 if overlap else 0
        if score > best_score:
            best_score = score
            best = raw.strip()
    return best_score, best


def _pack_dir(pack_dir: Path | str | None = None) -> Path:
    """DMS ask spine. Do not follow PACK=ruma; that pack has no ontology YAML."""
    if pack_dir is not None:
        return Path(pack_dir)
    return pack_dir_for("dms")


def retrieve_ontology(intent: str, *, pack_dir: Path | str | None = None) -> dict[str, Any]:
    """Where + importance ranking. No engine ask. No numbers."""
    text = (intent or "").strip()
    intent_norm = _norm(text)
    intent_tok = tokens(text)
    base = _pack_dir(pack_dir)
    try:
        objects = load_object_types(base)
        links = load_link_types(base)
    except (OSError, ValueError) as exc:
        return {
            "ok": False,
            "phase": "ontology",
            "intent": text,
            "locations": [],
            "metrics": [],
            "certified": [],
            "joins": [],
            "law": "Ontology first.",
            "refuse_reason": f"ontology yaml unreadable: {exc}",
        }
    layer = _read_yaml(base / "semantic_layer.yaml")
    metrics_doc = _read_yaml(base / "semantic" / "metrics.yaml")
    certified_doc = _read_yaml(base / "semantic" / "certified_queries.yaml")
    glossary = list(layer.get("glossary") or [])
    sensitive = {str(c).lower() for c in (layer.get("sensitive_columns") or [])}

    why_glossary: dict[str, list[str]] = {}
    for row in glossary:
        if not isinstance(row, dict):
            continue
        term = str(row.get("term") or "")
        table = str(row.get("table") or "")
        if not term:
            continue
        term_norm = _norm(term)
        if term_norm and term_norm in intent_norm:
            if table:
                why_glossary.setdefault(table, []).append(term)
            else:
                # definition-only terms still boost matching object tokens
                for obj in objects:
                    if _fold(obj.id) in tokens(term) or obj.id in tokens(term):
                        why_glossary.setdefault(obj.id, []).append(term)

    locations: list[dict[str, Any]] = []
    for obj in objects:
        hay = tokens(obj.id + " " + obj.description)
        visible: list[str] = []
        hidden: list[str] = []
        for prop in obj.properties:
            name = prop.name.lower()
            hay = hay | tokens(prop.name)
            if (not prop.agent_visible) or name in sensitive:
                hidden.append(prop.name)
            else:
                visible.append(prop.name)
                hay = hay | tokens(prop.name)
        score = _score_overlap(intent_tok, hay)
        reasons: list[str] = []
        if obj.id in intent_tok or _fold(obj.id) in intent_tok:
            score += 5
            reasons.append(f"object id {obj.id}")
        for term in why_glossary.get(obj.id, []):
            score += 8
            reasons.append(f"glossary '{term}'")
        if score <= 0:
            continue
        if not reasons:
            overlap = sorted(intent_tok & hay)
            reasons.append("token overlap: " + ", ".join(overlap[:8]))
        locations.append(
            {
                "id": obj.id,
                "kind": "object",
                "where": {
                    "table": obj.id,
                    "primary_key": obj.primary_key,
                    "columns": visible,
                },
                "importance": {
                    "score": score,
                    "why": "; ".join(reasons),
                },
                "exclude_columns": hidden,
            }
        )

    metrics: list[dict[str, Any]] = []
    for row in metrics_doc.get("metrics") or []:
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or "")
        synonyms = [str(s) for s in (row.get("synonyms") or []) if str(s).strip()]
        sql = str(row.get("sql") or "")
        tables = _tables_in_sql(sql)
        score, matched = _synonym_hit(intent_norm, synonyms + [mid.replace("_", " ")])
        if mid and _fold(mid.replace("_", " ")) in intent_tok:
            score = max(score, 6)
        if score <= 0:
            continue
        trial = matched or (synonyms[0] if synonyms else mid.replace("_", " "))
        if matched and _norm(matched) in intent_norm and len(intent_norm) > len(_norm(matched)):
            # Two-way: keep operator slots (warehouse, SKU) on the constrained synonym.
            trial = text
        why = f"synonym '{matched}'" if matched else f"metric id {mid}"
        metrics.append(
            {
                "id": mid,
                "kind": "metric",
                "where": {"tables": list(tables), "synonym": matched or trial},
                "importance": {"score": score, "why": why},
                "trial_question": trial,
            }
        )

    certified: list[dict[str, Any]] = []
    for row in certified_doc.get("certified") or []:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("id") or "")
        question = str(row.get("question") or "")
        synonyms = [str(s) for s in (row.get("synonyms") or []) if str(s).strip()]
        phrases = [p for p in [question, *synonyms] if p]
        score, matched = _synonym_hit(intent_norm, phrases)
        if score <= 0:
            continue
        sql = str(row.get("sql") or "")
        certified.append(
            {
                "id": cid,
                "kind": "certified",
                "where": {"tables": list(_tables_in_sql(sql)), "question": question},
                "importance": {
                    "score": score + 5,  # L0 wording outranks a loose metric paraphrase
                    "why": f"certified '{matched or question}'",
                },
                "trial_question": question or matched,
            }
        )

    locations.sort(key=lambda r: (-int(r["importance"]["score"]), r["id"]))
    metrics.sort(key=lambda r: (-int(r["importance"]["score"]), r["id"]))
    certified.sort(key=lambda r: (-int(r["importance"]["score"]), r["id"]))
    for idx, row in enumerate(locations, start=1):
        row["importance"]["rank"] = idx
    for idx, row in enumerate(metrics, start=1):
        row["importance"]["rank"] = idx
    for idx, row in enumerate(certified, start=1):
        row["importance"]["rank"] = idx

    ranked_ids = {row["id"] for row in locations}
    joins: list[dict[str, str]] = []
    for link in links:
        if link.from_object in ranked_ids or link.to_object in ranked_ids:
            joins.append(
                {
                    "id": link.id,
                    "from": link.from_object,
                    "to": link.to_object,
                    "from_property": link.from_property,
                    "to_property": link.to_property,
                }
            )

    has_path = bool(locations or metrics or certified)
    return {
        "ok": has_path,
        "phase": "ontology",
        "intent": text,
        "locations": locations,
        "metrics": metrics,
        "certified": certified,
        "joins": joins,
        "law": (
            "Ontology first: locations = where to get data; rank = which data "
            "is more important. Insights ask only after this ranking."
        ),
        "refuse_reason": "" if has_path else "no ontology path or metric for intent",
    }


def ranking_from_caller(intent: str, caller: CallerCatalog) -> dict[str, Any]:
    """Where + importance over the caller's tables only. Never reads the pack."""
    text = (intent or "").strip()
    intent_tok = tokens(text)
    locations: list[dict[str, Any]] = []
    for table, cols in caller.tables.items():
        hay = tokens(table.replace(".", " ").replace("_", " ") + " " + table)
        for col in cols:
            hay = hay | tokens(col.replace("_", " ") + " " + col)
        overlap = _score_overlap(intent_tok, hay)
        score = int(caller.scores.get(table, 0)) + overlap
        why = f"caller ontology (schema score {int(caller.scores.get(table, 0))}"
        why += f", token overlap {overlap})"
        locations.append(
            {
                "id": table,
                "kind": "object",
                "where": {"table": table, "primary_key": "", "columns": list(cols)},
                "importance": {"score": score, "why": why},
                "exclude_columns": [],
            }
        )
    metrics: list[dict[str, Any]] = []
    for name, grain in caller.measures.items():
        if grain is None:
            continue
        score = _score_overlap(intent_tok, tokens(name.replace("_", " ") + " " + name))
        if score <= 0:
            continue
        # No trial_question: a caller measure is never replayed on the engine
        # pack's /dms/query bridge.
        metrics.append(
            {
                "id": name,
                "kind": "metric",
                "where": {"tables": [grain], "synonym": name},
                "importance": {"score": score, "why": f"caller measure {name}"},
            }
        )
    locations.sort(key=lambda r: (-int(r["importance"]["score"]), r["id"]))
    metrics.sort(key=lambda r: (-int(r["importance"]["score"]), r["id"]))
    metrics = metrics[:12]
    for idx, row in enumerate(locations, start=1):
        row["importance"]["rank"] = idx
    for idx, row in enumerate(metrics, start=1):
        row["importance"]["rank"] = idx
    joins = [
        {"id": lid, "from": src, "to": dst, "from_property": "", "to_property": ""}
        for lid, src, dst in caller.links
    ]
    ok = bool(locations)
    return {
        "ok": ok,
        "phase": "ontology",
        "source": SOURCE_CALLER,
        "intent": text,
        "locations": locations,
        "metrics": metrics,
        "certified": [],
        "joins": joins,
        "law": (
            "Ontology first: ranked over the caller's own catalog; the engine "
            "pack is not consulted. Generated SQL may read only these tables."
        ),
        "refuse_reason": "" if ok else "caller ontology names no tables",
    }


def select_ranking(
    intent: str,
    *,
    pack_dir: Path | str | None = None,
    caller: CallerCatalog | None = None,
) -> dict[str, Any]:
    """Which catalog ranks this ask. Decided by the wire, never guessed.

    * ``caller`` is None (no ontology, or ``ontology.source`` demo/absent): the
      engine pack, exactly as before INSIGHTS-ONTO;
    * a caller catalog (``ontology.source == "space"``): the caller's tables
      only; the pack, its metrics and its certified formulas are never read.
    """
    if caller is not None:
        return ranking_from_caller(intent, caller)
    # No "source" key on the engine-pack path: the demo envelope stays
    # byte-identical to its parent (#287 pins its digest).
    return retrieve_ontology(intent, pack_dir=pack_dir)


def constrain_trials(ranking: dict[str, Any]) -> list[dict[str, Any]]:
    """Governed trial questions from ranked certified + metrics. Not SQL."""
    ranked = list(ranking.get("certified") or []) + list(ranking.get("metrics") or [])
    ranked.sort(key=lambda r: (-int((r.get("importance") or {}).get("score") or 0), r["id"]))
    seen: set[str] = set()
    trials: list[dict[str, Any]] = []
    for row in ranked:
        question = str(row.get("trial_question") or "").strip()
        if not question:
            continue
        key = _norm(question)
        if key in seen:
            continue
        seen.add(key)
        trials.append(
            {
                "id": row["id"],
                "kind": row.get("kind") or "metric",
                "question": question,
                "where": row.get("where") or {},
                "importance": row.get("importance") or {},
            }
        )
        if len(trials) >= MAX_TRIALS:
            break
    return trials


def _ranked_tables(ranking: dict[str, Any]) -> set[str]:
    tables: set[str] = set()
    for row in ranking.get("locations") or []:
        table = ((row.get("where") or {}).get("table") or row.get("id") or "")
        if table:
            tables.add(str(table).lower())
    for row in list(ranking.get("metrics") or []) + list(ranking.get("certified") or []):
        for table in (row.get("where") or {}).get("tables") or []:
            tables.add(str(table).lower())
    return tables


def _ranked_metric_ids(ranking: dict[str, Any]) -> set[str]:
    ids = {str(row.get("id") or "") for row in ranking.get("metrics") or []}
    ids |= {str(row.get("id") or "") for row in ranking.get("certified") or []}
    ids.discard("")
    return ids


def _engine_tables(envelope: dict[str, Any]) -> set[str]:
    tables: set[str] = set()
    sources = envelope.get("sources") or []
    if isinstance(sources, list):
        for item in sources:
            if isinstance(item, str) and item.strip():
                tables.add(item.strip().lower())
    sql = str(envelope.get("sql_used") or "")
    tables.update(_tables_in_sql(sql))
    source_table = str(envelope.get("source_table") or "").strip().lower()
    if source_table:
        tables.add(source_table)
    return tables


def _badge_status(envelope: dict[str, Any]) -> str:
    if not envelope.get("ok"):
        return "REFUSE"
    badge = str(envelope.get("badge") or "").strip().lower()
    layer = str(envelope.get("layer") or "").strip().lower()
    if badge in {"engine_offline", "engine_error", "refused"}:
        return "REFUSE"
    if badge in _ABSTAIN_BADGES or layer in _ABSTAIN_BADGES:
        return "ABSTAIN"
    if badge in {"l2_validated", "generated"} or layer in {"generated", "l2"}:
        return "REFUSE"
    if badge in _CERTIFY_BADGES or layer in {"certified", "governed_metric", "query_skill"}:
        return "CERTIFIED"
    if badge in {"session"}:
        return "REFUSE"
    return "REFUSE"


def _validation(
    *,
    status: str,
    ranking: dict[str, Any],
    trial: dict[str, Any] | None,
    envelope: dict[str, Any],
    unused_trials: list[dict[str, Any]],
    extra_unsure: list[dict[str, str]],
) -> dict[str, Any]:
    include: list[dict[str, str]] = []
    exclude: list[dict[str, str]] = []
    unsure: list[dict[str, str]] = list(extra_unsure)

    if trial is not None:
        include.append(
            {
                "id": str(trial.get("id") or ""),
                "kind": str(trial.get("kind") or "metric"),
                "why": (
                    f"ontology rank used trial '{trial.get('question')}' "
                    f"({(trial.get('importance') or {}).get('why') or 'ranked'})"
                ),
            }
        )
        tables = (trial.get("where") or {}).get("tables") or []
        for table in tables:
            include.append(
                {
                    "id": str(table),
                    "kind": "table",
                    "why": f"metric/certified trial reads {table}",
                }
            )

    used_ids = {str(trial.get("id") or "")} if trial else set()
    used_tables = set()
    if trial:
        used_tables = {str(t).lower() for t in ((trial.get("where") or {}).get("tables") or [])}
    used_tables |= _engine_tables(envelope)

    for row in ranking.get("locations") or []:
        table = str((row.get("where") or {}).get("table") or row.get("id") or "")
        if table.lower() in used_tables:
            include.append(
                {
                    "id": table,
                    "kind": "object",
                    "why": str((row.get("importance") or {}).get("why") or "ranked location"),
                }
            )
        else:
            exclude.append(
                {
                    "id": table,
                    "kind": "object",
                    "why": (
                        "ranked location not selected for this trial "
                        f"(importance {(row.get('importance') or {}).get('rank')})"
                    ),
                }
            )
        for col in row.get("exclude_columns") or []:
            exclude.append(
                {
                    "id": f"{table}.{col}",
                    "kind": "column",
                    "why": "sensitive or not agent-visible",
                }
            )

    for row in list(ranking.get("metrics") or []) + list(ranking.get("certified") or []):
        rid = str(row.get("id") or "")
        if rid in used_ids:
            continue
        exclude.append(
            {
                "id": rid,
                "kind": str(row.get("kind") or "metric"),
                "why": (
                    "lower importance than the selected trial "
                    f"({(row.get('importance') or {}).get('why') or 'ranked'})"
                ),
            }
        )

    for skipped in unused_trials:
        exclude.append(
            {
                "id": str(skipped.get("id") or ""),
                "kind": "trial",
                "why": f"not attempted after {status} on an earlier trial",
            }
        )

    if envelope.get("truncated"):
        unsure.append(
            {
                "id": "truncated",
                "kind": "rows",
                "why": "engine marked truncated; extra rows were not shown",
            }
        )
    if status == "CERTIFIED" and envelope.get("rows") in (None, []):
        unsure.append(
            {
                "id": "rows",
                "kind": "rows",
                "why": "engine omitted row payload; numbers taken from answer + audit_id",
            }
        )
    suggestions = envelope.get("suggestions") or []
    if suggestions:
        unsure.append(
            {
                "id": "suggestions",
                "kind": "engine",
                "why": "engine returned suggestions; not used as numbers",
            }
        )
    assumptions = str(envelope.get("assumptions") or "").strip()
    if assumptions:
        unsure.append(
            {
                "id": "assumptions",
                "kind": "engine",
                "why": assumptions[:300],
            }
        )
    if not envelope.get("audit_id") and status == "CERTIFIED":
        unsure.append(
            {
                "id": "audit_id",
                "kind": "audit",
                "why": "missing audit_id",
            }
        )

    # Dedup while keeping order.
    def _dedup(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        seen: set[tuple[str, str]] = set()
        out: list[dict[str, str]] = []
        for row in rows:
            key = (row.get("kind", ""), row.get("id", ""))
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    return {
        "include": _dedup(include),
        "exclude": _dedup(exclude),
        "unsure": _dedup(unsure),
    }


def _invented_adds(envelope: dict[str, Any], answer: str) -> list[str]:
    """Numbers in the crew answer that the engine did not return."""
    engine_nums = _numbers_from_text(str(envelope.get("answer") or ""))
    engine_nums |= _numbers_from_rows(envelope.get("rows"))
    for key in ("row_count", "total_count"):
        val = envelope.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            engine_nums.add(_num_key(val))
    crew_nums = _numbers_from_text(answer)
    extra = sorted(crew_nums - engine_nums)
    rows = envelope.get("rows")
    if isinstance(rows, list) and rows:
        answer_only = _numbers_from_text(str(envelope.get("answer") or "")) - _numbers_from_rows(
            rows
        )
        # Row payload present: a number in the answer that is not in rows is an add.
        extra = sorted(set(extra) | answer_only)
    return extra


def _certify_trial(
    *,
    ranking: dict[str, Any],
    trial: dict[str, Any],
    envelope: dict[str, Any],
    unused_trials: list[dict[str, Any]],
) -> dict[str, Any]:
    status = _badge_status(envelope)
    extra_unsure: list[dict[str, str]] = []
    answer = str(envelope.get("answer") or "")
    badge = str(envelope.get("badge") or "")

    if status == "CERTIFIED":
        metric_id = str(envelope.get("metric_id") or "").strip()
        ranked_metrics = _ranked_metric_ids(ranking)
        engine_tables = _engine_tables(envelope)
        ranked_tables = _ranked_tables(ranking)
        if metric_id and ranked_metrics and metric_id not in ranked_metrics:
            if engine_tables and not engine_tables <= ranked_tables:
                status = "REFUSE"
                extra_unsure.append(
                    {
                        "id": metric_id,
                        "kind": "metric",
                        "why": "engine metric was not in the ontology ranking",
                    }
                )
            elif not engine_tables:
                extra_unsure.append(
                    {
                        "id": metric_id,
                        "kind": "metric",
                        "why": "engine metric_id not pre-ranked; tables not returned",
                    }
                )
                status = "REFUSE"
        if engine_tables and ranked_tables and not engine_tables <= ranked_tables:
            status = "REFUSE"
            extra_unsure.append(
                {
                    "id": ",".join(sorted(engine_tables - ranked_tables)),
                    "kind": "table",
                    "why": "engine read a table the ontology ranking did not select",
                }
            )
        if not envelope.get("audit_id"):
            status = "REFUSE"
            extra_unsure.append(
                {
                    "id": "audit_id",
                    "kind": "audit",
                    "why": "certified numbers require audit_id; refused instead of padding",
                }
            )
        row_count = envelope.get("row_count")
        rows = envelope.get("rows")
        has_number = bool(
            _numbers_from_text(answer) or _numbers_from_rows(rows) or row_count not in (None, 0)
        )
        if row_count == 0 and not _numbers_from_text(answer) and not _numbers_from_rows(rows):
            status = "ABSTAIN"
            extra_unsure.append(
                {
                    "id": "empty",
                    "kind": "rows",
                    "why": "empty success; refused to certify a padded zero",
                }
            )
        invented = _invented_adds(envelope, answer)
        if invented:
            status = "REFUSE"
            extra_unsure.append(
                {
                    "id": ",".join(invented),
                    "kind": "number",
                    "why": "answer contains numbers not in engine rows; never invent adds",
                }
            )
        if status == "CERTIFIED" and not has_number:
            extra_unsure.append(
                {
                    "id": "values",
                    "kind": "number",
                    "why": "no numeric values on a success badge",
                }
            )

    if status == "ABSTAIN":
        answer = answer or "Engine abstained. No number invented."
    if status == "REFUSE":
        why = extra_unsure[-1]["why"] if extra_unsure else "Refused. No ontology-certified number."
        answer = why

    validation = _validation(
        status=status,
        ranking=ranking,
        trial=trial,
        envelope=envelope,
        unused_trials=unused_trials,
        extra_unsure=extra_unsure,
    )
    if status == "CERTIFIED" and not validation["unsure"]:
        validation["unsure"].append(
            {
                "id": "none",
                "kind": "unsure",
                "why": "no unmarked remainder on this trial",
            }
        )
    if status == "CERTIFIED" and not validation["exclude"]:
        validation["exclude"].append(
            {
                "id": "none",
                "kind": "exclude",
                "why": "no lower-ranked ontology hit left unused",
            }
        )
    if status == "CERTIFIED" and not (validation["include"] and validation["exclude"] is not None):
        status = "REFUSE"
        answer = "Refused. Validation metadata missing; no padded number."

    values: list[Any] = []
    if status == "CERTIFIED":
        rows = envelope.get("rows")
        if isinstance(rows, list):
            values = rows
        elif envelope.get("row_count") not in (None,):
            values = [{"row_count": envelope.get("row_count")}]

    return {
        "ok": status != "REFUSE",
        "status": status,
        "phase": "ask",
        "answer": answer if status != "REFUSE" or envelope.get("answer") else answer,
        "badge": badge,
        "layer": envelope.get("layer"),
        "metric_id": envelope.get("metric_id") or trial.get("id"),
        "audit_id": envelope.get("audit_id"),
        "row_count": envelope.get("row_count"),
        "values": values if status == "CERTIFIED" else [],
        "sources": envelope.get("sources"),
        "sql_used": envelope.get("sql_used") if status != "REFUSE" else None,
        "trial": {
            "id": trial.get("id"),
            "kind": trial.get("kind"),
            "question": trial.get("question"),
        },
        "validation": validation,
        "engine_ok": bool(envelope.get("ok")),
    }


def _refuse(
    *,
    intent: str,
    ranking: dict[str, Any],
    reason: str,
    envelope: dict[str, Any] | None = None,
    shell_public: dict[str, Any] | None = None,
    trials: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    env = envelope or {}
    validation = _validation(
        status="REFUSE",
        ranking=ranking,
        trial=None,
        envelope=env,
        unused_trials=list(trials or []),
        extra_unsure=[{"id": "refuse", "kind": "gate", "why": reason}],
    )
    return stamp_plan_source(
        {
            "ok": False,
            "status": "REFUSE",
            "phase": "ask" if trials is not None else ranking.get("phase") or "ontology",
            "intent": intent,
            "answer": reason,
            "badge": env.get("badge") or "refused",
            "audit_id": env.get("audit_id"),
            "values": [],
            "ontology": ranking,
            "trials": trials or [],
            "validation": validation,
            "law": LAW,
            "export_runtime": export_runtime_hint(shell_public),
            "scale": "1GB to 10TB is a design target only; not COMPLETE",
        }
    )


def _abstain(
    *,
    intent: str,
    ranking: dict[str, Any],
    trial: dict[str, Any],
    envelope: dict[str, Any],
    unused_trials: list[dict[str, Any]],
    shell_public: dict[str, Any] | None,
    attempted: list[dict[str, Any]],
) -> dict[str, Any]:
    body = _certify_trial(
        ranking=ranking,
        trial=trial,
        envelope=envelope,
        unused_trials=unused_trials,
    )
    body.update(
        {
            "ok": True,
            "status": "ABSTAIN",
            "intent": intent,
            "ontology": ranking,
            "trials": attempted,
            "values": [],
            "law": LAW,
            "export_runtime": export_runtime_hint(shell_public),
            "scale": "1GB to 10TB is a design target only; not COMPLETE",
        }
    )
    if not body.get("answer"):
        body["answer"] = "Engine abstained. No number invented."
    return body


def _generative_abstain(
    *,
    intent: str,
    ranking: dict[str, Any],
    reason: str,
    shell_public: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Named ABSTAIN for a generate-path gate miss. No SQL, no figure."""
    validation = _validation(
        status="ABSTAIN",
        ranking=ranking,
        trial=None,
        envelope={},
        unused_trials=[],
        extra_unsure=[{"id": "generative_sql", "kind": "sql", "why": reason}],
    )
    return {
        "ok": True,
        "status": "ABSTAIN",
        "phase": "generate",
        "intent": intent,
        "answer": f"Abstained ({reason}). No number invented.",
        "badge": "abstain",
        "audit_id": None,
        "values": [],
        "sql_used": None,
        "refuse_reason": reason,
        "ontology": ranking,
        "trials": [],
        "validation": validation,
        "law": LAW,
        "export_runtime": export_runtime_hint(shell_public),
        "scale": "1GB to 10TB is a design target only; not COMPLETE",
    }


def _sql_schema_prompt(intent: str, ranking: dict[str, Any]) -> str:
    lines = [
        "ONTOLOGY (use only these tables and columns):",
    ]
    for row in ranking.get("locations") or []:
        where = row.get("where") or {}
        table = where.get("table") or row.get("id")
        cols = where.get("columns") or []
        lines.append(f"- {table}: {', '.join(str(c) for c in cols[:24])}")
    joins = ranking.get("joins") or []
    if joins:
        lines.append("JOINS:")
        for link in joins[:12]:
            lines.append(
                f"- {link.get('from')}.{link.get('from_property')} -> "
                f"{link.get('to')}.{link.get('to_property')}"
            )
    lines.append("")
    lines.append(f"INTENT: {intent}")
    lines.append("Emit one DuckDB SELECT. SQL only. No invented numeric answers.")
    return "\n".join(lines)


VALIDATOR = "static sqlglot guardrail: not EXPLAINed, not manifest-enforced, not executed"


def _generative_unsure_why(gen: dict[str, Any] | None = None) -> str:
    check = str((gen or {}).get("check") or "table scope")
    if check.startswith("certified_query:"):
        return f"served {check} as stored (no model called); not executed in crew"
    return f"FreeRoute SQL passed the {VALIDATOR} ({check}); not executed in crew"


def _ranked_columns(ranking: dict[str, Any]) -> dict[str, list[str]]:
    """table -> columns the ranking exposed. Missing columns mean table-level only."""
    out: dict[str, list[str]] = {}
    for row in ranking.get("locations") or []:
        where = row.get("where") or {}
        table = str(where.get("table") or row.get("id") or "").lower()
        if not table:
            continue
        cols = [str(c) for c in (where.get("columns") or []) if str(c).strip()]
        if cols:
            out.setdefault(table, []).extend(c for c in cols if c not in out.get(table, []))
    return out


def normalize_plan_source(raw: Any) -> str:
    """Unknown or missing is other. Request mode is not an input."""
    val = str(raw or "").strip().lower()
    return val if val in PLAN_SOURCES else PLAN_SOURCE_OTHER


def certified_query_served(gen: dict[str, Any] | None) -> bool:
    """True when generate returned a stored certified query and called no model.

    Read from the markers ``certified_serve.served_envelope`` sets (its
    ``check`` and ``identity``), which ``_attach_generative`` carries onto the
    attached ``generative`` block.
    """
    from CortexOS.crew import certified_serve

    if not isinstance(gen, dict):
        return False
    check = str(gen.get("check") or "")
    return (
        check.startswith(f"{certified_serve.CHECK}:")
        or gen.get("identity") == certified_serve.IDENTITY
    )


def generated_ontology_sql(gen: dict[str, Any] | None) -> str | None:
    """SELECT from NL -> ontology ranking -> FreeRoute -> validate. Else None.

    A certified query served as stored is not model SQL: None.
    """
    if not isinstance(gen, dict):
        return None
    if not gen.get("ok") or not gen.get("valid"):
        return None
    if certified_query_served(gen):
        return None
    sql = str(gen.get("sql") or "").strip()
    if not sql or not _SELECT_SQL.match(sql):
        return None
    return sql


def l2_served_sql(envelope: dict[str, Any], gen: dict[str, Any] | None = None) -> str | None:
    """The model-written SQL ``l2_serve`` executed and served on this answer. Else None."""
    if envelope.get("phase") != _L2_SERVE_PHASE:
        return None
    if str(envelope.get("status") or "") != "CERTIFIED":
        return None
    if str(envelope.get("layer") or "").strip().lower() != _L2_SERVE_LAYER:
        return None
    if envelope.get("model_called") is not True:
        return None
    attached = envelope.get("generative")
    if certified_query_served(gen) or certified_query_served(
        attached if isinstance(attached, dict) else None
    ):
        return None
    sql = str(envelope.get("sql_used") or "").strip()
    if not sql or not _SELECT_SQL.match(sql):
        return None
    return sql


def engine_answered(envelope: dict[str, Any]) -> bool:
    """True when the customer answer came from EngineBridge L0/L1, not generate SQL."""
    if l2_served_sql(envelope) is not None:
        return False
    if str(envelope.get("status") or "") == "CERTIFIED":
        return True
    if envelope.get("phase") == "ask":
        return True
    layer = str(envelope.get("layer") or "").strip().lower()
    badge = str(envelope.get("badge") or "").strip().lower()
    return layer in _ENGINE_LAYERS or badge in _ENGINE_BADGES


def decide_plan_source(*, generated_sql: str | None, engine_answer: bool) -> str:
    """ontology_plan only when this answer's SQL is the validated ontology generate.

    A caller ``mode=ontology_plan`` is not read here. Always returning
    ``ontology_plan`` is the relabel-everything shortcut the non-plan test kills.
    Cortex never emits bind_plan (that is a DMS offline slot binder).
    """
    if generated_sql and not engine_answer:
        return PLAN_SOURCE_ONTOLOGY
    return PLAN_SOURCE_OTHER


def _route_stamp_for_fingerprint(
    envelope: dict[str, Any],
    gen: dict[str, Any] | None = None,
) -> Any:
    """RouteStamp for Insights served_* copy. Never uses requested / served / route.model."""
    from CortexOS.integrations import freeroute as core

    raw = None
    if isinstance(gen, dict):
        raw = gen.get("stamp")
    if raw is None:
        attached = envelope.get("generative")
        if isinstance(attached, dict):
            raw = attached.get("stamp")
    if isinstance(raw, core.RouteStamp):
        return raw
    if not isinstance(raw, dict):
        return None
    if not any(
        key in raw
        for key in ("served_provider", "served_model", "served_local", "served_reason")
    ):
        return None
    provider = raw.get("served_provider")
    model = raw.get("served_model")
    return core.RouteStamp(
        call_id=str(raw.get("call_id") or ""),
        task=str(raw.get("task") or "insights"),
        requested="",
        served_provider=(
            provider.strip() if isinstance(provider, str) and provider.strip() else None
        ),
        served_model=model.strip() if isinstance(model, str) and model.strip() else None,
        served_local=raw.get("served_local") is True,
        served_reason=str(raw.get("served_reason") or ""),
    )


def stamp_plan_source(
    envelope: dict[str, Any],
    gen: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Producer stamp. query_sql is set only alongside honest ontology_plan.

    ontology_plan means a model wrote the SQL this answer carries: the validated
    generate SQL, or the SQL ``l2_serve`` executed from it (query_sql is then the
    SQL that ran). A certified query served as stored stays other.
    """
    attached = envelope.get("generative")
    sql = l2_served_sql(envelope, gen) or generated_ontology_sql(gen)
    if sql is None and isinstance(attached, dict):
        sql = generated_ontology_sql(attached)
    source = decide_plan_source(
        generated_sql=sql,
        engine_answer=engine_answered(envelope),
    )
    envelope["plan_source"] = source
    if source == PLAN_SOURCE_ONTOLOGY and sql:
        envelope["query_sql"] = sql
    else:
        envelope.pop("query_sql", None)
    if isinstance(attached, dict):
        attached["plan_source"] = source
    calls = _model_calls.get()
    if calls is not None:
        # True exactly when this ask invoked freeroute.complete(), even if the
        # SQL was not the answer. Direct stamp_plan_source callers leave it unset.
        envelope["model_called"] = bool(calls)
    from CortexOS.integrations import freeroute as core

    return core.stamp_router_fingerprint(envelope, _route_stamp_for_fingerprint(envelope, gen))


async def generative_ask(
    intent: str,
    ranking: dict[str, Any],
    *,
    complete: Any | None = None,
    bearer: str | None = None,
    query_plan: dict[str, Any] | None = None,
    pack_dir: Path | str | None = None,
    schema_context: str | None = None,
) -> dict[str, Any]:
    """NL then ontology then CoT/route/improve through FreeRoute. No numbers. No DuckDB.

    ``bearer`` is the HTTP caller's own OpenVault key (or ``""`` for the
    loopback tier); ``None`` spends Cortex's credential for in-process callers.
    Arming/pick/identity stay on the #215 FreeRoute adapter; this consumes
    ``complete`` and ``validate_sql`` only. ``query_plan`` is a caller-typed
    ontology plan (measure/group_by) folded into the SQL prompt -- not a stamp.
    """
    from CortexOS.crew import certified_serve, cot_climb, l2_serve
    from CortexOS.insights import schema_context as schema_mod

    supplied = schema_mod.supplied_schema(schema_context)
    # GEN-CERTIFIED-MEASURE-01: a certified measure that resolves the ask is
    # served as stored (or the ask abstains by name); the model is not asked to
    # re-derive a formula that is already law.
    # A caller-ontology ranking never consults the engine pack's certified
    # queries: they are another Space's law.
    # While the round-2 L2 cutover is switched on (DMS_L2_ENABLED, run-time
    # only, off by default), #287's l2_serve owns the miss path and checks the
    # model's SQL against the stored plan itself; certified serve steps aside
    # so that path stays as #287 measured it.
    hit = None
    # A caller schema is another Space. Pack certified SQL is not its law.
    if ranking.get("source") != SOURCE_CALLER and not l2_serve.enabled() and not supplied:
        hit = certified_serve.resolve(
            intent, ranking, query_plan=query_plan, pack_dir=pack_dir
        )
    if hit is not None:
        if hit["action"] == "serve":
            return certified_serve.served_envelope(hit)
        return certified_serve.abstain_envelope(hit)

    out = await cot_climb.climb(
        intent,
        ranking,
        complete=complete,
        bearer=bearer,
        query_plan=query_plan,
        schema_context=supplied,
    )
    if out.get("ok"):
        check = str(out.get("check") or "")
        out["validator"] = VALIDATOR
        out["note"] = (
            f"Validated SQL via FreeRoute ({check}). Numbers not certified: {VALIDATOR}."
        )
    return out


def _attach_generative(envelope: dict[str, Any], gen: dict[str, Any] | None) -> dict[str, Any]:
    if not gen:
        return stamp_plan_source(envelope, None)
    envelope["generative"] = {
        "ok": bool(gen.get("ok")),
        "sql": gen.get("sql"),
        "valid": bool(gen.get("valid")),
        "identity": gen.get("identity"),
        "route": gen.get("route"),
        "stamp": gen.get("stamp"),
        "check": gen.get("check") or "",
        "validator": gen.get("validator") or "",
        "refuse_reason": gen.get("refuse_reason") or "",
        "values": [],
        "note": gen.get("note") or "",
        "climb": gen.get("climb") or {},
    }
    if gen.get("sql") and envelope.get("sql_used") is None and envelope.get("status") != "CERTIFIED":
        envelope["sql_used"] = gen.get("sql")
    val = envelope.setdefault("validation", {"include": [], "exclude": [], "unsure": []})
    if gen.get("ok") and gen.get("sql"):
        val.setdefault("unsure", []).append(
            {
                "id": "generative_sql",
                "kind": "sql",
                "why": _generative_unsure_why(gen),
            }
        )
    elif gen.get("refuse_reason"):
        val.setdefault("unsure", []).append(
            {
                "id": "generative_sql",
                "kind": "sql",
                "why": str(gen.get("refuse_reason")),
            }
        )
    return stamp_plan_source(envelope, gen)


async def run_insights(
    intent: str,
    *,
    bridge: EngineBridge,
    ask: bool = True,
    generate: bool = False,
    complete: Any | None = None,
    shell_public: dict[str, Any] | None = None,
    pack_dir: Path | str | None = None,
    bearer: str | None = None,
    query_plan: dict[str, Any] | None = None,
    caller: CallerCatalog | None = None,
    schema_context: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Count freeroute.complete() calls, then run the ontology / ask / generate spine.

    ``cancelled`` is checked before every model call. Once it returns true no
    further call is sent (INSIGHTS-CANCEL-01). ``None`` never cancels.
    """
    from CortexOS.insights import schema_context as schema_mod

    token = _model_calls.set([])
    try:
        out = await _run_insights(
            intent,
            bridge=bridge,
            ask=ask,
            generate=generate,
            complete=complete,
            shell_public=shell_public,
            pack_dir=pack_dir,
            bearer=bearer,
            query_plan=query_plan,
            caller=caller,
            schema_context=schema_context,
            cancelled=cancelled,
        )
        # Row cap is part of the schema_context result only. The pack path
        # does not gain row_cap or truncated, so its envelope stays put.
        if generate and schema_mod.supplied_schema(schema_context):
            out = schema_mod.stamp_row_cap(out)
        schema_mod.publish_usage(schema_mod.usage_from_calls(_model_calls.get() or []))
        return out
    finally:
        _model_calls.reset(token)


async def _run_insights(
    intent: str,
    *,
    bridge: EngineBridge,
    ask: bool = True,
    generate: bool = False,
    complete: Any | None = None,
    shell_public: dict[str, Any] | None = None,
    pack_dir: Path | str | None = None,
    bearer: str | None = None,
    query_plan: dict[str, Any] | None = None,
    caller: CallerCatalog | None = None,
    schema_context: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Ontology first. Optional DMS ask and/or FreeRoute generative-ask.

    ``caller`` is the validated catalog of a ``source=space`` caller. Ranking,
    generation and the SQL validator then only ever use the caller's tables;
    the pack is not read at all and its /dms/query trials are not run (they
    answer a different Space). ``None`` is the demo / in-process path and is
    unchanged.

    ``bearer`` only matters with ``generate``: an HTTP caller's own OpenVault
    key (or ``""`` for the loopback tier); in-process callers leave ``None``.
    """
    text = (intent or "").strip()
    if not text:
        empty = {
            "ok": False,
            "phase": "ontology",
            "locations": [],
            "metrics": [],
            "certified": [],
            "joins": [],
            "refuse_reason": "empty intent",
            "intent": "",
            "law": "Ontology first.",
        }
        return stamp_plan_source(
            _refuse(
                intent="",
                ranking=empty,
                reason="empty intent",
                shell_public=shell_public,
            )
        )

    from CortexOS.insights import schema_context as schema_mod

    ranking = select_ranking(text, pack_dir=pack_dir, caller=caller)
    caller_mode = ranking.get("source") == SOURCE_CALLER
    supplied = schema_mod.supplied_schema(schema_context)
    gen: dict[str, Any] | None = None
    if generate:
        # Pack ranking is the fallback only when no caller schema was sent.
        # A supplied schema is the ontology the model writes against, including
        # a Space whose question shares no tokens with the engine pack.
        if not ranking.get("ok") and not supplied:
            return _refuse(
                intent=text,
                ranking=ranking,
                reason="no ontology path or metric for intent",
                shell_public=shell_public,
            )

        async def _tracked_complete(
            messages: list[dict[str, Any]] | None = None,
            *,
            purpose: str = "",
            prompt: str = "",
            **kwargs: Any,
        ) -> Any:
            from CortexOS.crew import freeroute as fr

            if cancelled is not None and cancelled():
                # The caller is gone: nothing reads this answer, so do not spend
                # a model call on it. Not counted, because nothing was sent.
                return {
                    "ok": False,
                    "status": "REFUSE",
                    "purpose": purpose,
                    "refused": CLIENT_GONE,
                    "values": [],
                }
            fn = complete or fr.complete
            out = await fn(messages, purpose=purpose, prompt=prompt, **kwargs)
            bucket = _model_calls.get()
            if bucket is not None and isinstance(out, dict):
                bucket.append(out)
            return out

        try:
            gen = await generative_ask(
                text,
                ranking,
                complete=_tracked_complete,
                bearer=bearer,
                query_plan=query_plan,
                pack_dir=pack_dir,
                schema_context=supplied,
            )
        except Exception as exc:  # noqa: BLE001 - a generate miss abstains, never a 5xx
            from CortexOS.integrations.freeroute import FreeRouteStrictError

            if isinstance(exc, FreeRouteStrictError):
                # The pin was refused. Do not relabel it and do not try another model.
                reason = (
                    f"FreeRouteStrictError: HTTP {exc.status} {exc.error_type} "
                    f"retry_after_s={exc.retry_after_s}"
                )
                gen = {
                    "ok": False,
                    "status": "ABSTAIN",
                    "refuse_reason": reason,
                    "retry_after_s": exc.retry_after_s,
                    "model_requested": exc.model_requested,
                    "model_served": exc.model_served,
                }
                if exc.stamp is not None:
                    gen["stamp"] = exc.stamp.public()
            else:
                # The caller sees a named abstain; operators still see the bug.
                _log.exception("generative_ask raised; answering a named ABSTAIN")
                reason = f"generative_error:{type(exc).__name__}"
                gen = {"ok": False, "status": "ABSTAIN", "refuse_reason": reason}
        if not gen.get("ok") and gen.get("status") == "ABSTAIN":
            return _attach_generative(
                _generative_abstain(
                    intent=text,
                    ranking=ranking,
                    reason=str(gen.get("refuse_reason") or "generative_abstain"),
                    shell_public=shell_public,
                ),
                gen,
            )
        if not gen.get("ok"):
            return _attach_generative(
                _refuse(
                    intent=text,
                    ranking=ranking,
                    reason=str(gen.get("refuse_reason") or "FreeRoute generative-ask refused"),
                    shell_public=shell_public,
                ),
                gen,
            )
        if not ask or caller_mode or bool(supplied):
            validation = _validation(
                status="ABSTAIN",
                ranking=ranking,
                trial=None,
                envelope={},
                unused_trials=[],
                extra_unsure=[
                    {
                        "id": "generative_sql",
                        "kind": "sql",
                        "why": _generative_unsure_why(gen),
                    }
                ],
            )
            return _attach_generative(
                {
                    "ok": True,
                    "status": "ABSTAIN",
                    "phase": "generate",
                    "intent": text,
                    "answer": gen.get("note")
                    or f"Validated SQL via FreeRoute. Numbers not certified: {VALIDATOR}.",
                    "badge": "abstain",
                    "audit_id": None,
                    "values": [],
                    "sql_used": gen.get("sql"),
                    "ontology": ranking,
                    "trials": [],
                    "validation": validation,
                    "law": LAW,
                    "export_runtime": export_runtime_hint(shell_public),
                    "scale": "1GB to 10TB is a design target only; not COMPLETE",
                },
                gen,
            )

    if not ask:
            return stamp_plan_source(
                {
                    "ok": bool(ranking.get("ok")),
                    "status": None,
                    "phase": "ontology",
                    "intent": text,
                    "ontology": ranking,
                    "answer": ranking.get("law"),
                    "values": [],
                    "validation": None,
                    "law": LAW,
                    "export_runtime": export_runtime_hint(shell_public),
                    "scale": "1GB to 10TB is a design target only; not COMPLETE",
                    "refuse_reason": ranking.get("refuse_reason") or "",
                }
            )

    if caller_mode:
        return _attach_generative(
            _refuse(
                intent=text,
                ranking=ranking,
                reason=(
                    "caller_ontology_ask_unsupported: engine /dms/query trials "
                    "serve only the engine pack; send generate=true"
                ),
                shell_public=shell_public,
            ),
            gen,
        )

    if supplied:
        # The caller sent its own schema. Engine-pack trials answer the pack's
        # data, not the caller's, so none is run.
        return _attach_generative(
            _refuse(
                intent=text,
                ranking=ranking,
                reason=(
                    schema_mod.SCHEMA_CONTEXT_ASK_UNSUPPORTED
                    + ": engine /dms/query trials serve only the engine pack; "
                    "send generate=true"
                ),
                shell_public=shell_public,
            ),
            gen,
        )

    if not ranking.get("ok"):
        return _attach_generative(
            _refuse(
                intent=text,
                ranking=ranking,
                reason="no ontology path or metric for intent",
                shell_public=shell_public,
            ),
            gen,
        )

    trials = constrain_trials(ranking)
    if not trials:
        return _attach_generative(
            _refuse(
                intent=text,
                ranking=ranking,
                reason="ontology ranked locations but no constrained metric/certified trial",
                shell_public=shell_public,
            ),
            gen,
        )

    last_abstain: dict[str, Any] | None = None
    attempted: list[dict[str, Any]] = []
    for idx, trial in enumerate(trials):
        envelope = await bridge.ask(str(trial["question"]))
        attempted.append(
            {
                "id": trial["id"],
                "question": trial["question"],
                "badge": envelope.get("badge"),
                "ok": envelope.get("ok"),
            }
        )
        unused = trials[idx + 1 :]
        status = _badge_status(envelope)
        if status == "CERTIFIED":
            body = _certify_trial(
                ranking=ranking,
                trial=trial,
                envelope=envelope,
                unused_trials=unused,
            )
            if body["status"] == "CERTIFIED":
                body.update(
                    {
                        "intent": text,
                        "ontology": ranking,
                        "trials": attempted,
                        "law": LAW,
                        "export_runtime": export_runtime_hint(shell_public),
                        "scale": "1GB to 10TB is a design target only; not COMPLETE",
                    }
                )
                return _attach_generative(body, gen)
            if body["status"] == "ABSTAIN":
                last_abstain = _abstain(
                    intent=text,
                    ranking=ranking,
                    trial=trial,
                    envelope=envelope,
                    unused_trials=unused,
                    shell_public=shell_public,
                    attempted=attempted,
                )
                continue
            body.update(
                {
                    "ok": False,
                    "intent": text,
                    "ontology": ranking,
                    "trials": attempted,
                    "values": [],
                    "law": LAW,
                    "export_runtime": export_runtime_hint(shell_public),
                    "scale": "1GB to 10TB is a design target only; not COMPLETE",
                }
            )
            return _attach_generative(body, gen)
        if status == "ABSTAIN":
            last_abstain = _abstain(
                intent=text,
                ranking=ranking,
                trial=trial,
                envelope=envelope,
                unused_trials=unused,
                shell_public=shell_public,
                attempted=attempted,
            )
            if f"{LAKE_STALE}:" in str(envelope.get("assumptions") or ""):
                # #402: the lake does not hold the declared values the ranked
                # trial filters on. That is the answer; a lower-ranked trial
                # would answer a different question on the same lake.
                return _attach_generative(last_abstain, gen)
            continue
        # REFUSE this trial; try the next constrained question unless the engine is gone.
        badge = str(envelope.get("badge") or "")
        if badge in {"engine_offline", "engine_error"}:
            return _attach_generative(
                _refuse(
                    intent=text,
                    ranking=ranking,
                    reason=str(envelope.get("answer") or "engine unreachable"),
                    envelope=envelope,
                    shell_public=shell_public,
                    trials=attempted,
                ),
                gen,
            )

    from CortexOS.crew import l2_serve

    l2 = l2_serve.serve_on_miss(
        intent=text, generated=gen, ranking=ranking, bridge=bridge,
        query_plan=query_plan, pack_dir=_pack_dir(pack_dir),
    )
    if l2 is not None:
        return _attach_generative(l2, gen)
    if last_abstain is not None:
        return _attach_generative(last_abstain, gen)
    return _attach_generative(
        _refuse(
            intent=text,
            ranking=ranking,
            reason="constrained trials did not certify; refused instead of padding",
            shell_public=shell_public,
            trials=attempted,
        ),
        gen,
    )


def render_tool_text(envelope: dict[str, Any]) -> str:
    """Operator-visible tool payload. Assert tests on this text, not SQL only."""
    ontology = envelope.get("ontology") or {}
    locations = ontology.get("locations") or []
    metrics = ontology.get("metrics") or []
    certified = ontology.get("certified") or []
    top_where = ", ".join(
        f"{row.get('id')}#{(row.get('importance') or {}).get('rank')}"
        for row in locations[:5]
    ) or "none"
    top_imp = ", ".join(
        f"{row.get('id')}#{(row.get('importance') or {}).get('rank')}"
        for row in (certified + metrics)[:5]
    ) or "none"
    validation = envelope.get("validation") or {}
    include = "; ".join(
        f"{r.get('id')}: {r.get('why')}" for r in (validation.get("include") or [])[:6]
    ) or "none"
    exclude = "; ".join(
        f"{r.get('id')}: {r.get('why')}" for r in (validation.get("exclude") or [])[:6]
    ) or "none"
    unsure = "; ".join(
        f"{r.get('id')}: {r.get('why')}" for r in (validation.get("unsure") or [])[:6]
    ) or "none"
    status = envelope.get("status") or "ONTOLOGY"
    source = envelope.get("plan_source") or PLAN_SOURCE_OTHER
    gen = envelope.get("generative") or {}
    gen_line = ""
    if gen:
        # The stamp line says what was asked and what OpenVault served; the
        # identity label is only attribution and stands in when nothing was sent.
        stamp_raw = gen.get("stamp")
        stamp: dict[str, Any] = stamp_raw if isinstance(stamp_raw, dict) else {}
        route = str(stamp.get("line") or gen.get("identity") or "none")
        validator = f"\nvalidator: {gen.get('validator')}" if gen.get("validator") else ""
        gen_line = (
            f"\nfreeroute: {route}{validator}\n"
            f"sql_valid: {gen.get('valid')}\n"
            f"sql: {(gen.get('sql') or gen.get('refuse_reason') or '')[:240]}"
        )
        climb_raw = gen.get("climb")
        climb: dict[str, Any] = climb_raw if isinstance(climb_raw, dict) else {}
        if climb:
            gen_line += f"\nclimb: {climb.get('final') or 'none'} complete=False"
    fp_line = (
        f"\nserved_provider: {envelope.get('served_provider')}\n"
        f"served_model: {envelope.get('served_model')}\n"
        f"served_local: {envelope.get('served_local')}\n"
        f"served_reason: {envelope.get('served_reason') or ''}\n"
        f"learn_enabled: {envelope.get('learn_enabled')}\n"
        f"learn_source: {envelope.get('learn_source') or ''}\n"
        f"route_store_id: {envelope.get('route_store_id') or ''}"
    )
    return (
        f"status: {status}\n"
        f"phase: {envelope.get('phase')}\n"
        f"plan_source: {source}\n"
        f"where: {top_where}\n"
        f"importance: {top_imp}\n"
        f"answer: {envelope.get('answer') or ''}\n"
        f"audit_id: {envelope.get('audit_id')}\n"
        f"include: {include}\n"
        f"exclude: {exclude}\n"
        f"unsure: {unsure}\n"
        f"export: prefer {BACKEND_CF_COMPUTER} (Excel/PPT deferred)\n"
        f"scale: 1GB to 10TB is a design target only; not COMPLETE"
        f"{gen_line}"
        f"{fp_line}"
    )
