"""Stable Cortex Insights API for DMS generative-ask and AirGPT skin.

Sibling to ``/v1/contract/*``. ``schema_context`` and ``usage`` are pinned in
contract 1.6.0 (``InsightsSchemaContext``, ``InsightsUsage``). ``InsightsAskIn``
stays the frozen component. Same ``run_insights`` as Crew chrome. Callers
never send provider keys; OpenVault FreeRoute holds them. AirGPT uses this
path (plus ``/dms/sidecar/insights``); there is no parallel invent stack.

Lives outside ``CortexOS/api`` so the engine API tree does not import Crew
(AST pin in tests/test_freeroute_core.py).

No from __future__ import annotations (FastAPI route module rule).
"""

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from CortexOS.insights import caller_ontology as caller_onto
from CortexOS.insights import keys as insight_keys
from CortexOS.insights import schema_context as schema_mod

router = APIRouter(prefix="/v1/insights", tags=["insights"])

STATUSES = ("CERTIFIED", "ABSTAIN", "REFUSE")
STABLE_ASK = "POST /v1/insights"
AIRGPT_ALIAS = "POST /dms/sidecar/insights"
CREW_ALIAS = "POST /crew/insights"
# Ranking/certified with no freeroute.complete() call. Not SERVED_PENDING_272.
NO_MODEL_CALLED = "no model called"


# The declared request model stays exactly what it was before INSIGHTS-ONTO: its
# JSON Schema leaks into components.schemas of contract/openapi-1.2.0.json
# (see scripts/export_openapi.py; /v1/insights itself is not a contract route),
# so widening it would drift the frozen contract artifact. The fields DMS sends
# on top are modelled by ``InsightsWireIn`` below and read from the raw body.
# No docstring: it would become the schema's "description" and drift it too.
class InsightsAskIn(BaseModel):
    intent: str = ""
    question: str = ""
    ask: bool = True
    generate: bool = False
    session_id: str = "demo"
    space_id: str | None = None
    consumer: str = Field(default="dms")


class InsightsWireIn(InsightsAskIn):
    """Every field DMS ``compute_insights`` POSTs (``_insights_body`` + ranked retry).

    Not referenced by a route signature, so it never enters the OpenAPI
    components; ``execute_insights`` validates the raw request body into it.
    ``ontology`` / ``query_plan`` / ``intent_slots`` are ``Any`` on purpose: the
    caller catalog is a trust boundary validated by ``caller_ontology`` so a
    malformed one is a *named* 422 ABSTAIN body the DMS client reads, not a
    bare pydantic error. Unknown fields are kept (``extra="allow"``) only so
    the route can reject them by name instead of dropping them silently.
    """

    model_config = ConfigDict(extra="allow")

    #: Request plan mode (DMS sends ``ontology_plan``). Recorded, never a stamp:
    #: plan_source is decided from the SQL actually produced.
    mode: Any = None
    #: Advisory FreeRoute preference (DMS sends ``free+normal``); OpenVault picks.
    model_preference: Any = None
    #: The Space's retrieved catalog (DMS ``retrieve_short_context`` shape).
    ontology: Any = None
    intent_slots: Any = None
    #: Ranked-slot retry: typed plan folded into the SQL prompt, not a stamp.
    query_plan: Any = None
    ranked_metric: Any = None
    generate_retry: Any = None
    #: Granted-schema prompt (DMS ``schema_context``). Replaces the pack table
    #: list when present. Any so a non-string is a named 422, not a pydantic 422.
    schema_context: Any = None


#: Documented on the (non-contract) ``insights.ask`` operation only.
WIRE_FIELDS_DOC: dict[str, Any] = {
    "x-cortex-request-extension": {
        "model": "InsightsWireIn",
        "fields": sorted(set(InsightsWireIn.model_fields) - set(InsightsAskIn.model_fields)),
        "unknown_fields": "422 ABSTAIN refuse_reason=unknown_request_fields",
        "invalid_ontology": "422 ABSTAIN refuse_reason=caller_ontology_invalid:<code>",
        "empty_ontology": "200 ABSTAIN refuse_reason=caller_ontology_empty",
        "ontology_source": (
            "ontology.source = demo (default when absent): engine pack ranking, "
            "ontology body unused; space: caller catalog only, tables named "
            "table or schema.table"
        ),
    }
}


async def wire_body(body: InsightsAskIn, request: Request) -> InsightsWireIn:
    """The full caller body. FastAPI already parsed and cached it as JSON."""
    if isinstance(body, InsightsWireIn):
        return body
    raw: Any = None
    try:
        raw = await request.json()
    except Exception:  # noqa: BLE001 - no raw JSON body (in-process caller)
        raw = None
    if not isinstance(raw, dict):
        raw = body.model_dump()
    return InsightsWireIn.model_validate(raw)


class ClientWatch:
    """INSIGHTS-CANCEL-01 (F137): notice when the HTTP caller hangs up mid-ask.

    ``run_insights`` checks :meth:`gone` before every model call, so a caller
    that gave up (DMS at its deadline) stops the ladder before its next
    OpenVault call. A call already in flight is not aborted.

    ``request.is_disconnected()`` is not used: under a ``BaseHTTPMiddleware``
    (the dms pack's rate limiter) it always answers False, because its
    zero-wait receive is cancelled inside the middleware's task group. A
    background task blocked on ``receive()`` does see ``http.disconnect``.
    The body is already read, so the only message left is the disconnect.
    """

    def __init__(self, request: Request) -> None:
        self._receive = request.receive
        self._gone = False
        self._task: asyncio.Future[None] | None = None

    def gone(self) -> bool:
        return self._gone

    async def _watch(self) -> None:
        try:
            message = await self._receive()
        except Exception:  # noqa: BLE001 - no receive channel (in-process): never cancel
            return
        # Anything but a disconnect means this is not a finished HTTP body;
        # stop watching rather than read the channel again.
        if message.get("type") == "http.disconnect":
            self._gone = True

    async def __aenter__(self) -> "ClientWatch":
        self._task = asyncio.ensure_future(self._watch())
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()


def resolved_intent(body: InsightsAskIn) -> str:
    return (body.intent or body.question or "").strip()


def _peer_host(request: Request) -> str:
    return str(request.client.host if request.client else "")


def _caller_refused(purpose: str) -> JSONResponse:
    from CortexOS.integrations import freeroute as core

    body = {
        "ok": False,
        "status": "REFUSE",
        "purpose": purpose,
        "refused": insight_keys.CALLER_KEY_RULE,
        "values": [],
        "live_5000_ci": False,
    }
    # No model call has run, so there are no counts to report.
    schema_mod.reported_usage(None)
    core.stamp_router_fingerprint(body)
    return JSONResponse(body, status_code=401)


def _unserved_model_reason(gen: dict[str, Any]) -> str:
    """Name the complete() call whose SQL was not served. No provider guess."""
    stamp = gen.get("stamp") if isinstance(gen.get("stamp"), dict) else {}
    task = str(stamp.get("task") or "freeroute").strip() or "freeroute"
    call_id = str(stamp.get("call_id") or "unknown").strip() or "unknown"
    if gen.get("ok"):
        return f"model call rejected ({task} {call_id}): ranking or abstain answered"
    detail = str(gen.get("refuse_reason") or stamp.get("error") or "failed").strip() or "failed"
    return f"model call failed ({task} {call_id}): {detail}"


def _empty_served_stamp(reason: str) -> Any:
    from CortexOS.integrations import freeroute as core

    return core.RouteStamp(
        call_id="unserved",
        task="insights",
        requested="",
        served_provider=None,
        served_model=None,
        served_local=False,
        served_reason=reason,
    )


def _invalid_request(
    reason: str, detail: str, *, intent: str, status_code: int = 422
) -> JSONResponse:
    """Named ABSTAIN (422 by default) for a request Cortex refuses to use. Never a 500."""
    from CortexOS.integrations import freeroute as core

    body: dict[str, Any] = {
        "ok": False,
        "status": "ABSTAIN",
        "phase": "request",
        "intent": intent,
        "badge": "abstain",
        "answer": f"Abstained ({reason}): {detail}. No number invented.",
        "refuse_reason": reason,
        "detail": detail,
        "values": [],
        "sql_used": None,
        "audit_id": None,
        "live_5000_ci": False,
    }
    # A refused request did not report counts. Leave the key off.
    schema_mod.reported_usage(None)
    core.stamp_router_fingerprint(body)
    return JSONResponse(body, status_code=status_code)


def _received(body: InsightsWireIn, ontology_source: str) -> dict[str, Any]:
    wire_source = body.ontology.get("source") if isinstance(body.ontology, dict) else None
    return {
        "mode": body.mode,
        "wire_ontology_source": wire_source,
        "model_preference": body.model_preference,
        "model_preference_note": "advisory; OpenVault FreeRoute picks the model",
        "ontology": body.ontology is not None,
        "ontology_source": ontology_source,
        "query_plan": body.query_plan is not None,
        "intent_slots": body.intent_slots is not None,
        "ranked_metric": body.ranked_metric,
        "generate_retry": body.generate_retry,
    }


def stamp_api(
    envelope: dict[str, Any],
    *,
    consumer: str = "dms",
    alias: str | None = None,
) -> dict[str, Any]:
    """Stamp served_* from the call whose SQL was served, then the API block.

    model_called is true only when this ask invoked freeroute.complete().
    served_* copy that call's RouteStamp when its SQL was the answer.
    A ranking answer with no model call stays empty and says no model was called.
    A model call whose SQL was not served stays empty and names that call.
    Never filled from the requested model, the pin, or route.model.
    """
    from CortexOS.crew import insights as insights_mod
    from CortexOS.integrations import freeroute as core

    out = dict(envelope)
    model_called = out.get("model_called") is True
    sql_served = out.get("plan_source") == insights_mod.PLAN_SOURCE_ONTOLOGY
    gen = out.get("generative") if isinstance(out.get("generative"), dict) else {}
    served_stamp = None
    if model_called and sql_served:
        served_stamp = insights_mod._route_stamp_for_fingerprint(out, gen or None)
    if served_stamp is not None:
        core.stamp_router_fingerprint(out, served_stamp)
    elif model_called:
        core.stamp_router_fingerprint(out, _empty_served_stamp(_unserved_model_reason(gen)))
    elif str(out.get("status") or "") == "CERTIFIED":
        core.stamp_router_fingerprint(out, _empty_served_stamp(NO_MODEL_CALLED))
    elif str(gen.get("check") or "").startswith("certified_query:"):
        # GEN-CERTIFIED-MEASURE-01: the stored certified query was served and
        # no model was called; name that query instead of the pending text.
        stamp = gen.get("stamp") if isinstance(gen.get("stamp"), dict) else {}
        reason = str(stamp.get("served_reason") or "") or NO_MODEL_CALLED
        core.stamp_router_fingerprint(out, _empty_served_stamp(reason))
    else:
        core.stamp_router_fingerprint(out)
    out["model_called"] = model_called
    out["api"] = {
        "stable": STABLE_ASK,
        "alias": alias,
        "consumer": consumer,
        "live_5000_ci": False,
        "cot_climb_complete": False,
        "prompt_harness_complete": False,
        "issue_212_complete": False,
        "issue_213_complete": False,
    }
    return out


def public_law_body(*, shell_public: dict[str, Any] | None = None) -> dict[str, Any]:
    from CortexOS.crew import insights as insights_mod

    body = insights_mod.public_law(shell_public=shell_public)
    body["stable"] = STABLE_ASK
    body["stable_ontology"] = "GET /v1/insights/ontology?q="
    body["stable_identity"] = "GET /v1/insights/identity"
    body["keys"] = "GET /v1/insights/keys"
    body["airgpt"] = AIRGPT_ALIAS + " (same run_insights; no parallel invent stack)"
    body["consumers"] = {
        "dms": STABLE_ASK + " - Cortex is compute; DMS stays consumer",
        "airgpt": STABLE_ASK + " or " + AIRGPT_ALIAS + " - skin, same path",
        "crew": CREW_ALIAS + " - chrome alias of the same run_insights",
    }
    body["live_5000_ci"] = False
    return body


def public_keys_body() -> dict[str, Any]:
    return insight_keys.key_posture()


def public_identity_body() -> dict[str, Any]:
    from CortexOS.crew import freeroute as freeroute_mod

    body = dict(freeroute_mod.public_identity())
    body["http"] = {
        "stable": "GET /v1/insights/identity",
        "crew": "GET /crew/identity",
    }
    return body


def ontology_body(intent: str) -> dict[str, Any]:
    from CortexOS.crew import insights as insights_mod

    ranking = insights_mod.retrieve_ontology(intent)
    return {
        "ok": bool(ranking.get("ok")),
        "phase": "ontology",
        "intent": intent,
        "ontology": ranking,
        "law": insights_mod.LAW,
        "live_5000_ci": False,
    }


async def execute_insights(
    body: InsightsAskIn,
    request: Request,
    *,
    consumer: str,
    alias: str | None = None,
) -> Any:
    from CortexOS.crew import freeroute as freeroute_mod
    from CortexOS.crew import insights as insights_mod
    from CortexOS.crew.engine_bridge import LocalEngineBridge

    schema_mod.clear_usage()
    intent = resolved_intent(body)
    if not intent:
        raise HTTPException(status_code=400, detail="intent or question is required")
    wire = await wire_body(body, request)
    raw_schema = wire.schema_context
    if isinstance(raw_schema, str):
        schema_mod.log_schema_context(raw_schema)
    schema_problem = schema_mod.problem(raw_schema)
    if schema_problem is not None:
        code, detail = schema_problem
        return _invalid_request(
            code, detail, intent=intent, status_code=schema_mod.problem_status(code)
        )
    schema_text = schema_mod.accepted_text(raw_schema)
    extras = sorted((wire.model_extra or {}).keys())
    if extras:
        return _invalid_request(
            "unknown_request_fields",
            "not modelled by POST /v1/insights: " + ", ".join(extras)[:200],
            intent=intent,
        )
    caller: caller_onto.CallerCatalog | None = None
    query_plan: dict[str, Any] | None = None
    try:
        for name in ("mode", "model_preference", "ranked_metric", "generate_retry"):
            caller_onto.check_field(getattr(wire, name), name)
        wire_source = caller_onto.ontology_source(wire.ontology)
        if wire_source == caller_onto.WIRE_SOURCE_SPACE:
            caller = caller_onto.parse_caller_ontology(wire.ontology)
            query_plan = caller_onto.check_plan(wire.query_plan, "query_plan")
            caller_onto.check_plan(wire.intent_slots, "intent_slots")
        # source demo / absent: the engine pack ranks exactly as it did before
        # INSIGHTS-ONTO. The ontology body, query_plan and intent_slots are not
        # used on that path, so they are not read (a demo body that used to be
        # answered must not start failing a validator it never reached).
    except caller_onto.CallerOntologyError as exc:
        return _invalid_request(exc.reason, exc.detail, intent=intent)
    if caller is not None and caller.is_empty:
        # An ontology was sent but names no tables (DMS schema retrieval matched
        # nothing). Ranking the engine pack here is how a SQL-source Space got
        # demo metrics; abstain by name instead. Not malformed, so not a 422.
        return _invalid_request(
            caller_onto.EMPTY_REASON,
            "the ontology sent names no tables; nothing to rank or generate against",
            intent=intent,
            status_code=200,
        )
    bearer: str | None = None
    if wire.generate:
        armed = await freeroute_mod.run_core(freeroute_mod.arming)
        if armed.get("armed"):
            bearer = insight_keys.relay_bearer(
                request.headers.get("authorization") or "",
                _peer_host(request),
            )
            if bearer is None:
                return _caller_refused("generative_ask")
    from CortexOS.sql_attempts import recording

    # NAME-ECHO-INSIGHTS-01: the statements this ask tried are recorded so the
    # response scrub can withhold names outside the caller's grant.
    # INSIGHTS-CANCEL-01: a caller that hangs up stops the ladder before its
    # next model call. The response shape is unchanged.
    with recording() as attempts:
        async with ClientWatch(request) as watch:
            result = await insights_mod.run_insights(
                intent,
                bridge=LocalEngineBridge(session_id=wire.session_id, space_id=wire.space_id),
                ask=wire.ask,
                generate=wire.generate,
                bearer=bearer,
                query_plan=query_plan,
                caller=caller,
                schema_context=schema_text,
                cancelled=watch.gone,
            )
    # A plain demo body (no request-extension field) gets exactly the envelope
    # it got before INSIGHTS-ONTO; #287 pins that digest. The extension echo is
    # only for callers that sent an extension field.
    extended = bool(set(wire.model_fields_set) - set(InsightsAskIn.model_fields))
    ranking = result.get("ontology") if isinstance(result, dict) else None
    source = str((ranking or {}).get("source") or caller_onto.SOURCE_PACK)
    if extended:
        result["ontology_source"] = source
    out = stamp_api(result, consumer=consumer, alias=alias)
    if extended:
        out["api"]["received"] = _received(wire, source)
    usage = schema_mod.reported_usage(schema_text)
    if usage is not None:
        out["usage"] = usage
    return _scrub_names(
        out, attempts, wire=wire, intent=intent, caller=caller, schema_text=schema_text
    )


def _ranking_names(ranking: Any) -> set[str]:
    """Tables and columns the served ranking lists (it is returned as ``ontology``)."""
    names: set[str] = set()
    if not isinstance(ranking, dict):
        return names
    for key in ("locations", "metrics", "certified"):
        for row in ranking.get(key) or []:
            if not isinstance(row, dict):
                continue
            raw_where = row.get("where")
            where: dict[str, Any] = raw_where if isinstance(raw_where, dict) else {}
            for value in (where.get("table"), where.get("primary_key")):
                if isinstance(value, str):
                    names.add(value)
            for field in ("tables", "columns"):
                names.update(str(v) for v in where.get(field) or [] if isinstance(v, str))
            names.update(str(v) for v in row.get("exclude_columns") or [] if isinstance(v, str))
    return names


def _session_grant(wire: InsightsWireIn) -> Any:
    """The session grant this ask names, or None (then no name counts as granted)."""
    from CortexOS.execution.session_manifests import get_session_registry

    try:
        return get_session_registry().resolve(wire.session_id, space_id=wire.space_id)
    except Exception:  # noqa: BLE001 - unresolved grant: nothing is granted
        return None


def _scrub_names(
    out: dict[str, Any],
    attempts: Any,
    *,
    wire: InsightsWireIn,
    intent: str,
    caller: caller_onto.CallerCatalog | None,
    schema_text: str | None,
) -> Any:
    """NAME-ECHO-INSIGHTS-01: withhold names outside the grant from the free text.

    Kept: names in the caller's question and ids, the tables and columns of a
    caller schema_context or caller ontology (the caller's own), the ranking
    the response returns as ``ontology``, and the session grant. Rows, values
    and SQL are never changed (:func:`CortexOS.api.response_scrub.scrub_envelope`).
    """
    from CortexOS.api.response_scrub import scrub_envelope, split_names

    if not attempts.sql and not attempts.errors:
        return out
    declared: set[str] = set()
    if schema_text:
        for table, columns in schema_mod.parsed_catalog(schema_text).items():
            declared.add(table)
            declared.update(columns)
    if caller is not None:
        for table, columns in caller.tables.items():
            declared.add(table)
            declared.update(columns)
        declared.update(caller.measures)
    declared |= _ranking_names(out.get("ontology"))
    texts = [str(v) for v in (intent, wire.question, wire.session_id, wire.space_id) if v]
    return scrub_envelope(
        out,
        attempts,
        verified=_session_grant(wire),
        caller_texts=texts,
        caller_names=split_names(declared),
    )


@router.get("", operation_id="insights.law")
@router.get("/", include_in_schema=False)
async def insights_law() -> dict[str, Any]:
    """Ask+ontology map. No numbers. Consumers may GET-display."""
    return public_law_body()


@router.get("/ontology", operation_id="insights.ontology")
async def insights_ontology(q: str = "") -> dict[str, Any]:
    """Where + importance ranking only. Does not ask DMS and does not invent numbers."""
    intent = (q or "").strip()
    if not intent:
        raise HTTPException(status_code=400, detail="q is required")
    return ontology_body(intent)


@router.get("/identity", operation_id="insights.identity")
async def insights_identity() -> dict[str, Any]:
    """Stable Cortex API identity. Keys stay in OpenVault. Never returns a token."""
    return public_identity_body()


@router.get("/keys", operation_id="insights.keys")
async def insights_keys() -> dict[str, Any]:
    """Local vs cloud key posture. No secrets. live_5000_ci is always false."""
    return public_keys_body()


@router.post("", operation_id="insights.ask", openapi_extra=WIRE_FIELDS_DOC)
@router.post("/", include_in_schema=False)
async def insights_ask(body: InsightsAskIn, request: Request) -> Any:
    """NL then ontology then SQL then validate. CERTIFIED|ABSTAIN|REFUSE."""
    consumer = (body.consumer or "dms").strip().lower() or "dms"
    if consumer not in {"dms", "airgpt", "crew"}:
        consumer = "dms"
    return await execute_insights(body, request, consumer=consumer)


def register_insights_routes(app: Any) -> None:
    app.include_router(router)


__all__ = [
    "ClientWatch",
    "InsightsAskIn",
    "InsightsWireIn",
    "STATUSES",
    "execute_insights",
    "ontology_body",
    "public_identity_body",
    "public_keys_body",
    "public_law_body",
    "register_insights_routes",
    "resolved_intent",
    "router",
    "stamp_api",
    "wire_body",
]
