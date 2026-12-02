"""Stable DMS↔engine contract HTTP surface.

Allowlisted contract operationIds — keep in lockstep with scripts/export_openapi.py.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, is_dataclass
from typing import Any

from cortex_contract.answer import (
    Answer,
    AskRequest,
    Badge,
    DrillthroughRequest,
    DrillthroughResponse,
    Provenance,
)
from cortex_contract.execution import QueryResult, SubmitRequest
from cortex_contract.ledger import ChainVerification, LedgerEntry
from cortex_contract.tools import ToolClass, ToolSpec
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

# Canonical contract route IDs — keep in lockstep with scripts/export_openapi.py.
CONTRACT_ROUTE_IDS: frozenset[str] = frozenset(
    {
        "ask",
        "submit",
        "ledger.append",
        "ledger.verify",
        "tool.registry",
        "drillthrough",
        "insights.ask",
    }
)

router = APIRouter(prefix="/v1/contract", tags=["contract"])


class LedgerAppendRequest(BaseModel):
    actor: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class LedgerVerifyRequest(BaseModel):
    start_seq: int = 0


class ToolRegistryResponse(BaseModel):
    tools: list[ToolSpec]


def _as_mapping(value: Any) -> dict[str, Any]:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return value
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    raise TypeError(f"cannot map {type(value)!r} to dict")


def _http_for_submit_status(status: str) -> int:
    if status in {"pool_saturated"}:
        return 429
    if status in {
        "session_unbound",
        "session_expired",
        "space_unbound",
        "drillthrough_session_mismatch",
    }:
        return 409
    # F-TBD-99: the SQL was understood and refused on its content (EXPLAIN gate)
    # or failed running. Neither is an auth failure; 403 read as one. DMS's
    # client raises UnexpectedStatus(422, body) for this shape (dms#802).
    if status in {"sql_gate_abstain", "sql_runtime_error"}:
        return 422
    if status in {
        "pool_mismatch",
        "pool_required",
        "manifest_signature_invalid",
        "manifest_unknown_issuer",
        "path_not_allowed",
        "statement_not_allowed",
        "sql_not_analyzable",
        "manifest_expired",
        "manifest_not_yet_valid",
    }:
        return 403
    if status in {
        "manifest_malformed",
        "sql_required",
        "drillthrough_token_invalid",
        "drillthrough_error",
    }:
        return 400
    return 403


_FLAT_BADGE: dict[str, Badge] = {
    "certified": Badge.CERTIFIED,
    "governed_metric": Badge.GOVERNED_METRIC,
    "query_skill": Badge.QUERY_SKILL,
    "session": Badge.SESSION,
    "generated": Badge.QUERY_SKILL,  # L2_VALIDATED on DMS side
    "l2_validated": Badge.QUERY_SKILL,
    "abstain": Badge.ABSTAIN,
    "refused": Badge.ABSTAIN,  # F40 — contract has no REFUSED badge; never SESSION
    "blocked": Badge.BLOCKED,
    "reconfirm": Badge.RECONFIRM,  # C-LOOP-A: asking, not an abstain and not SESSION
    "document": Badge.DOCUMENT,  # 1.7.0 RAG-01: cited from the documents, never SESSION
}


def _assumptions_str(data: dict[str, Any]) -> str | None:
    raw = data.get("assumptions")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, list) and raw:
        first = raw[0]
        return str(first).strip() if first else None
    return None


def _is_abstain_signal(data: dict[str, Any]) -> bool:
    route = str(data.get("route") or "").lower()
    badge = str(data.get("badge") or "").lower()
    layer = str(data.get("layer") or "").lower()
    # "refused" is an engine abstain (F40 / Cortex#11). It is none of the
    # older tokens, so omitting it stamped Badge.SESSION on a refusal.
    return route in {"needs_clarification", "abstain", "blocked", "refused"} or badge in {
        "abstain",
        "blocked",
        "refused",
    } or layer in {"abstain", "blocked", "refused"}


def _provenance_from_flat(data: dict[str, Any]) -> Provenance:
    """Build provenance from answer_engine flat fields — never invent SESSION on abstain."""
    route = str(data.get("route") or "").lower()
    badge_raw = str(data.get("badge") or "").lower()
    layer = str(data.get("layer") or "engine")
    assumptions = _assumptions_str(data)
    if route == "blocked" or badge_raw == "blocked" or layer == "blocked":
        return Provenance(
            layer="blocked",
            badge=Badge.BLOCKED,
            assumptions=assumptions,
            metric_id=data.get("metric_id") if isinstance(data.get("metric_id"), str) else None,
        )
    if _is_abstain_signal(data):
        return Provenance(
            layer="abstain" if layer in {"", "engine"} else layer,
            badge=Badge.ABSTAIN,
            assumptions=assumptions,
            metric_id=data.get("metric_id") if isinstance(data.get("metric_id"), str) else None,
        )
    # Fail closed: catalog / document / sql_not_analyzable / empty / unknown
    # must never invent SESSION (F40 class — dms#33). Only mapped tokens stay
    # confident; an unrecognised token is an abstain, not a green badge.
    badge = _FLAT_BADGE.get(badge_raw, Badge.ABSTAIN)
    return Provenance(
        layer=layer or "engine",
        badge=badge,
        assumptions=assumptions,
        metric_id=data.get("metric_id") if isinstance(data.get("metric_id"), str) else None,
    )


def _contributing_sources(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Sources panel cards from granted tables. Never invent on abstain."""
    if _is_abstain_signal(data):
        return []
    if str(data.get("badge") or "").lower() == Badge.DOCUMENT.value:
        # A document answer read no table: its cards are the documents it cites.
        docs = [str(s) for s in data.get("sources") or [] if s]
        return [
            {"ref_id": doc, "container": "documents", "member": doc, "kind": "document"}
            for doc in dict.fromkeys(docs)
        ]
    names: list[str] = []
    granted = data.get("granted_sources")
    if isinstance(granted, list):
        names.extend(str(x) for x in granted if x)
    table = data.get("source_table")
    if isinstance(table, str) and table.strip() and table.strip() not in names:
        names.append(table.strip())
    if not names:
        return []
    rows = data.get("rows") if isinstance(data.get("rows"), list) else []
    n_rows = len(rows) if rows else None
    share = round(1.0 / len(names), 4)
    return [
        {
            "ref_id": name,
            "container": "warehouse",
            "member": name,
            "kind": "table",
            "row_count": n_rows if len(names) == 1 else None,
            "contribution": share,
        }
        for name in names
    ]


def _badge_withheld(provenance: Any) -> bool:
    """True when the badge the caller receives is ABSTAIN or BLOCKED."""
    badge = provenance.get("badge") if isinstance(provenance, dict) else getattr(provenance, "badge", None)
    return str(getattr(badge, "value", badge) or "") in {Badge.ABSTAIN.value, Badge.BLOCKED.value}


def _enrich_answer(data: dict[str, Any], *, session_id: str, verified: Any) -> dict[str, Any]:
    """Attach T7 answer_id + drillthrough_token when SQL is present.

    Abstain/blocked flat answers must carry Provenance.badge=ABSTAIN|BLOCKED —
    never default to SESSION (that stamped L2_VALIDATED on DMS envelopes).
    """
    import uuid

    from CortexOS.execution.drillthrough import manifest_content_hash, mint_token

    if "provenance" not in data or data.get("provenance") is None:
        data["provenance"] = _provenance_from_flat(data)
    elif _is_abstain_signal(data):
        # Override a wrong SESSION default if callers pre-set provenance.
        data["provenance"] = _provenance_from_flat(data)

    answer_id = data.get("answer_id") or data.get("audit_id") or str(uuid.uuid4())
    data["answer_id"] = answer_id
    assumptions = data.get("assumptions")
    if isinstance(assumptions, str) and assumptions.strip():
        data["assumptions"] = [assumptions.strip()]
    elif not isinstance(assumptions, list):
        data["assumptions"] = []
    if (
        _is_abstain_signal(data)
        or str(data.get("badge") or "").lower() == "reconfirm"
        or _badge_withheld(data["provenance"])
    ):
        # A layer the contract has no badge for (document, catalog, unknown)
        # falls closed to ABSTAIN; no table card may then claim it was read.
        data["contributing_sources"] = []
    elif not data.get("contributing_sources"):
        data["contributing_sources"] = _contributing_sources(data)
    sql = data.get("sql_used")
    # Never mint drillthrough for abstain/blocked answers.
    if _is_abstain_signal(data):
        data["drillthrough_token"] = None
        data["sql_used"] = None
    elif isinstance(sql, str) and sql.strip() and not data.get("drillthrough_token"):
        try:
            data["drillthrough_token"] = mint_token(
                answer_id=str(answer_id),
                session_id=session_id,
                manifest_hash=manifest_content_hash(verified.manifest),
                sql=sql,
            )
        except Exception:  # noqa: BLE001 — token is additive; never break ask
            data["drillthrough_token"] = None
    return data


def _record_ask_run(answer: Answer, *, session_id: str, verified: Any) -> None:
    """C8: one durable ``query_run`` row per ask answer, keyed by ``audit_id``.

    Only when ``CORTEX_QUERY_RUN_PERSIST`` is on. Off, this returns before
    ``record_run``, so the ask does not enter the in-process ring. Called on
    the scrubbed answer, so a name the scrub withheld from the caller never
    reaches the run history either. An abstain records why in ``error``.
    """
    from CortexOS.execution.telemetry import new_run_id, persist_enabled, record_run

    if not persist_enabled():
        return
    provenance = answer.provenance
    badge = str(getattr(provenance.badge, "value", provenance.badge))
    abstained = _is_abstain_signal(
        {"route": answer.route, "badge": badge, "layer": provenance.layer}
    )
    reason = provenance.assumptions or next(iter(answer.assumptions), None)
    record_run(
        run_id=answer.audit_id or new_run_id(),
        kind="ask",
        status=badge,
        session_id=session_id,
        pool_id=getattr(getattr(verified, "manifest", None), "pool_id", None),
        row_count=answer.row_count,
        issuer_kid=getattr(verified, "issuer_kid", None),
        error=reason if abstained else None,
    )


@router.post("/ask", response_model=Answer, operation_id="ask")
async def contract_ask(body: AskRequest) -> Answer:
    """Answer a governed question (DMS ask plane). Requires a prior submit bind."""
    # NAME-ECHO-CX-01: every exit (the answer and each HTTP error) passes the
    # response scrub, which withholds names outside the session's grant.
    from CortexOS.api.response_scrub import ask_caller_context, scrub_answer, scrub_http_detail
    from CortexOS.sql_attempts import recording

    grant: list[Any] = []
    lane: list[Any] = []

    def _ask() -> Answer:
        from CortexOS.dms.answer_engine import answer as answer_engine
        from CortexOS.dms.plan_sql_ask import (
            READING_UNAVAILABLE,
            READING_UNAVAILABLE_MESSAGE,
            ReadingUnbound,
            granted_catalog_enabled,
            readings_on,
        )
        from CortexOS.execution.manifest import ManifestError
        from CortexOS.execution.session_manifests import (
            SessionExpired,
            SessionUnbound,
            SpaceUnbound,
            get_session_registry,
        )
        from CortexOS.insights import schema_context as schema_ctx

        # Contract 1.9.0 (GEN-GRANTED-CATALOG-01): the same rule and status as
        # POST /v1/insights, before any model call. A string that parses and
        # declares no table is not malformed (problem_status 200): it reaches
        # the plan+SQL path, which abstains by that name. With
        # CORTEX_GRANTED_CATALOG off (the default until dms#456) the field is
        # not read past its declared type: the answer is the one main gives.
        schema_problem = (
            schema_ctx.problem(body.schema_context) if granted_catalog_enabled() else None
        )
        if schema_problem is not None and schema_ctx.problem_status(schema_problem[0]) != 200:
            code, message = schema_problem
            raise HTTPException(
                status_code=schema_ctx.problem_status(code),
                detail={"code": code, "message": message},
            )

        try:
            verified = get_session_registry().resolve(
                body.session_id, space_id=body.space_id
            )
        except SpaceUnbound as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
        except SessionUnbound as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
        except SessionExpired as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
        grant.append(verified)

        # Contract 1.10.0 (PICK-READING-01): a pick runs one held reading of an
        # earlier split. It never reads per-Space memory and never falls
        # through to the answer engine.
        picking = body.plan_sql_reading_id is not None
        if picking and not readings_on():
            raise HTTPException(
                status_code=409,
                detail={"code": READING_UNAVAILABLE, "message": READING_UNAVAILABLE_MESSAGE},
            )

        from CortexOS.dms.space_memory_ask import memory_off, try_solution_reuse
        from CortexOS.dms.verified_query_ask import (
            bind_verified_examples,
            stamp_verified_examples,
            take_verified_examples,
        )
        from CortexOS.integrations.freeroute import (
            FreeRouteStrictError,
            strict_error_detail,
            strict_error_status,
        )

        reused, memory_fields = (
            (None, memory_off())
            if picking
            else try_solution_reuse(
                body.question,
                session_id=body.session_id,
                space_id=body.space_id,
                verified=verified,
                scored_pack_id=body.scored_pack_id,
            )
        )
        from CortexOS.dms.ask_scope import ask_scope
        from CortexOS.dms.metric_choice import is_no_closest

        manifest = getattr(verified, "manifest", None)
        space = str(getattr(manifest, "space_id", "") or body.space_id or "")
        # Yes on a reconfirm that offered no closest question has nothing to
        # run. It is answered as a No: not found, and a ticket.
        accepted_none = body.plan_sql_confirm == "yes" and is_no_closest(body.question)
        ask = body.model_copy(update={"plan_sql_confirm": "no"}) if accepted_none else body
        # The signed Space and scored pack reach the legacy query_skill store
        # through this scope, not through answer_engine (QUERY-SKILL #340).
        with ask_scope(
            space_id=verified.manifest.space_id, scored_pack_id=body.scored_pack_id
        ):
            served = reused
            from CortexOS.dms.lane_ask import lane_router_enabled

            if lane_router_enabled():
                from CortexOS.dms.lane_ask import LaneDecision, try_document_lane

                # LANE-ROUTER-01 (CLAUDE.md section 9): only a cited document
                # answer is served here; everything else falls through below.
                # A pick runs its held reading (contract 1.10.0), never a lane.
                if picking:
                    decision = LaneDecision("skipped", "skipped:pick", 0)
                elif served is None:
                    served, decision = try_document_lane(
                        body.question,
                        session_id=body.session_id,
                        space_id=body.space_id,
                        verified=verified,
                        confirm=ask.plan_sql_confirm,
                    )
                else:
                    decision = LaneDecision("skipped", "skipped:reuse", 0)
                lane.append(decision)
            if served is None and ask.dms_payload is not None:
                from CortexOS.dms.plan_sql_ask import try_plan_sql

                # None unless CORTEX_PLAN_SQL=1 (C-LOOP-A #303). The prompt is
                # the grant intersected with body.schema_context when sent and
                # CORTEX_GRANTED_CATALOG is on.
                # A strict pin refusal is not an answer and not a second model.
                try:
                    served = try_plan_sql(ask, verified=verified)
                except FreeRouteStrictError as exc:
                    raise HTTPException(
                        status_code=strict_error_status(exc),
                        detail=strict_error_detail(exc),
                    ) from exc
                except ReadingUnbound as exc:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": exc.code, "message": str(exc)},
                    ) from exc
            if picking and served is None:
                raise HTTPException(
                    status_code=409,
                    detail={"code": READING_UNAVAILABLE, "message": READING_UNAVAILABLE_MESSAGE},
                )
            # VERIFIED-QUERY (#309): examples are bound only for the generator the
            # answer engine runs, and only when the flag is on. A reused C-MEM
            # solution or a plan+SQL answer never carries them. Only examples
            # over tables this session's grant names are offered, and the
            # serve-time result comparison runs under this session's manifest.
            tokens = None
            if served is None:
                tokens = bind_verified_examples(
                    space_id=space,
                    scored_pack_id=body.scored_pack_id,
                    granted_tables=tuple(
                        getattr(manifest, "row_predicates", None) or {}
                    ),
                    verified=verified,
                )
            try:
                result = served if served is not None else answer_engine(
                    body.question,
                    session_id=body.session_id,
                    space_id=body.space_id,
                    verified=verified,
                    require_grounding=True,
                    stamp_l2_route=True,
                    confirm=ask.plan_sql_confirm,
                )
                if served is None and ask.plan_sql_confirm == "no":
                    from CortexOS.dms.plan_sql_ask import ticket_metric_decline

                    result = ticket_metric_decline(result, ask, accepted_none=accepted_none)
            except FreeRouteStrictError as exc:
                raise HTTPException(
                    status_code=strict_error_status(exc),
                    detail=strict_error_detail(exc),
                ) from exc
            except ManifestError as exc:
                code = getattr(exc, "code", "manifest_error")
                raise HTTPException(
                    status_code=_http_for_submit_status(code),
                    detail={"code": code, "message": str(exc)},
                ) from exc
            except Exception as exc:  # noqa: BLE001 - a failed model step is an answer, not a 500
                from CortexOS.dms.query_service import engine_failure_abstain

                # AI-ERROR-NO-500-01: the same named abstain as POST /dms/query.
                result = engine_failure_abstain(exc)
            finally:
                example_meta = take_verified_examples(tokens)

        if isinstance(result, Answer):
            data = result.model_dump()
        else:
            data = dict(result)
        # Examples land on a served L2 answer only. Empty C-MEM fields must not
        # wipe those reads. C-MEM still wins when it reused a solution.
        served_generated = (
            example_meta is not None
            and not _is_abstain_signal(data)
            and data.get("layer") == "generated"
            and data.get("badge") == "L2_VALIDATED"
            and isinstance(data.get("sql_used"), str)
            and bool(data["sql_used"].strip())
        )
        if served_generated and example_meta is not None:
            stamp_verified_examples(data, example_meta)
        if not data.get("verified_query_ids"):
            data.update(memory_fields)
        data = _enrich_answer(data, session_id=body.session_id, verified=verified)
        return Answer.model_validate(data)

    texts, names = ask_caller_context(body)
    with recording() as attempts:
        try:
            result = _ask()
        except HTTPException as exc:
            exc.detail = scrub_http_detail(
                exc.detail,
                attempts,
                verified=grant[0] if grant else None,
                caller_texts=texts,
                caller_names=names,
            )
            raise
        from CortexOS.dms.plan_sql_ask import grant_closest_question, reconfirm_answer

        scrubbed = scrub_answer(
            result,
            attempts,
            verified=grant[0],
            caller_texts=texts,
            caller_names=names,
            closest_fallback=lambda: grant_closest_question(body, verified=grant[0]),
            reconfirm_text=reconfirm_answer,
        )
        # Before the lane line is prepended, so an abstain's reason stays first.
        # Fail open on the record: a persistence error must not change the answer.
        try:
            _record_ask_run(scrubbed, session_id=body.session_id, verified=grant[0])
        except Exception as exc:  # noqa: BLE001 - telemetry must never break the ask
            logging.getLogger("cortex.api.contract").warning(
                "ask query_run record failed audit_id=%s err=%s",
                scrubbed.audit_id,
                type(exc).__name__,
            )
        if lane:
            scrubbed = scrubbed.model_copy(
                update={"assumptions": [lane[0].line, *scrubbed.assumptions]}
            )
        return scrubbed


@router.post("/drillthrough", response_model=DrillthroughResponse, operation_id="drillthrough")
async def contract_drillthrough(body: DrillthroughRequest) -> DrillthroughResponse:
    """Re-derive contributing rows under the same session manifest (T7)."""
    from CortexOS.api.response_scrub import scrub_http_detail
    from CortexOS.execution.drillthrough import (
        DrillthroughError,
        execute_drillthrough,
    )
    from CortexOS.sql_attempts import recording

    with recording() as attempts:
        try:
            result = execute_drillthrough(body.token)
        except DrillthroughError as exc:
            # NAME-ECHO-CX-01: the error detail passes the response scrub.
            code = getattr(exc, "code", "drillthrough_error")
            raise HTTPException(
                status_code=_http_for_submit_status(code),
                detail=scrub_http_detail(
                    {"code": code, "message": str(exc)},
                    attempts,
                    verified=_drill_grant(body.token),
                ),
            ) from exc
    # The drill response carries rows, SQL, ids and counts only: no free text to scrub.
    return DrillthroughResponse.model_validate(result)


def _drill_grant(token: str) -> Any:
    """The session grant a drill token names, or None when it cannot be resolved."""
    from CortexOS.execution.drillthrough import verify_token
    from CortexOS.execution.session_manifests import get_session_registry

    try:
        return get_session_registry().resolve(str(verify_token(token)["session_id"]))
    except Exception:  # noqa: BLE001 - no grant resolved: no name counts as granted
        return None


@router.post("/submit", response_model=QueryResult, operation_id="submit")
async def contract_submit(body: SubmitRequest) -> QueryResult:
    """Submit a plan under a signed session manifest (C4)."""
    from CortexOS.execution.submit import submit_request

    result = submit_request(body)
    if result.ok:
        return result
    raise HTTPException(
        status_code=_http_for_submit_status(result.status),
        detail={
            "code": result.status,
            "message": result.error or result.status,
            "run_id": result.run_id,
        },
    )


def _ledger() -> Any:
    """The ledger the active pack registered, or 501 if this install has none.

    Engine-owned seam (``CortexOS.audit``) rather than a direct ``packs.dms``
    import: CortexOS must not reach across the C2 boundary.
    """
    from CortexOS.audit import LedgerNotRegistered, resolve_ledger

    try:
        return resolve_ledger()
    except LedgerNotRegistered as exc:
        raise HTTPException(
            status_code=501,
            detail={
                "error": "FeatureNotInstalled",
                "feature": "contract.ledger",
                "message": str(exc),
            },
        ) from exc


@router.post("/ledger/append", response_model=LedgerEntry, operation_id="ledger.append")
async def contract_ledger_append(body: LedgerAppendRequest) -> LedgerEntry:
    # No docstring: FastAPI publishes it as the operation `description`, and the
    # released spec (contract/openapi-1.1.0.json) has none for this operation.
    ledger = _ledger()
    entry = LedgerEntry.model_validate(_as_mapping(ledger.append(body.actor, body.event_type, body.payload)))
    if not _entry_is_on_chain(ledger, entry):
        # Honesty: id+hash that never landed is indistinguishable from a write
        # to DMS, which then calls ledger.verify (whole-chain ok) and trusts it.
        # There is no get-entry in cortex-contract 1.2.0 — fail closed here.
        raise HTTPException(
            status_code=500,
            detail={
                "code": "ledger_append_not_on_chain",
                "message": "append returned id+hash that is not on the chain",
            },
        )
    return entry


def _entry_is_on_chain(ledger: Any, entry: LedgerEntry) -> bool:
    """True when list_entries can see this id+hash. Missing list_entries → fail closed."""
    if not hasattr(ledger, "list_entries"):
        return False
    try:
        rows = ledger.list_entries(from_seq=entry.seq, limit=1)
    except TypeError:
        rows = ledger.list_entries()
    except Exception:  # noqa: BLE001 — a chain we cannot read is not proven
        return False
    for row in rows or []:
        mapped = _as_mapping(row) if not isinstance(row, LedgerEntry) else {
            "id": row.id,
            "entry_hash": row.entry_hash,
            "seq": row.seq,
        }
        if mapped.get("id") == entry.id and mapped.get("entry_hash") == entry.entry_hash:
            return True
    return False


@router.post("/ledger/verify", response_model=ChainVerification, operation_id="ledger.verify")
async def contract_ledger_verify(body: LedgerVerifyRequest) -> ChainVerification:
    # No docstring — see contract_ledger_append.
    ledger = _ledger()
    if hasattr(ledger, "verify_chain"):
        result = ledger.verify_chain(start_seq=body.start_seq)
    else:
        result = ledger.verify(start_seq=body.start_seq)
    mapped = _as_mapping(result)
    # Fail closed: an implementation that cannot produce ok=True/False is a miss.
    if "ok" not in mapped:
        return ChainVerification(ok=False, broken_at=body.start_seq or 0)
    return ChainVerification.model_validate(mapped)


@router.get("/tools", response_model=ToolRegistryResponse, operation_id="tool.registry")
async def contract_tool_registry() -> ToolRegistryResponse:
    """List tools DMS may invoke through the contract runtime."""
    from CortexOS.execution.tool_runner import allowed_action_tools

    tools = [
        ToolSpec(id=tool_id, class_name=ToolClass.APPLY, description=tool_id)
        for tool_id in sorted(allowed_action_tools())
    ]
    return ToolRegistryResponse(tools=tools)


@router.post("/jwks/refresh")
def contract_jwks_refresh() -> dict[str, Any]:
    """Cold-path JWKS refresh after DMS mints a new OpenVault intermediate."""
    from CortexOS.execution.submit import refresh_jwks

    return refresh_jwks()


def register_contract_routes(app: Any) -> None:
    app.include_router(router)


__all__ = ["CONTRACT_ROUTE_IDS", "register_contract_routes", "router"]
