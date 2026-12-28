"""Provider-agnostic chat completion over litellm (already a base dependency).

One entry point, :func:`chat`, used by every agent. The model string decides
the host (``anthropic/claude-sonnet-5``, ``openrouter/...``, ``deepseek/...``,
``openai/...`` with an optional base URL, ``ollama/...``) so the crew runs on
a Claude API key, a cheap API, any OpenAI-compatible gateway, or a local
model without code changes. litellm is imported lazily - tests fake this
module and never pay its import, and the server only pays it on first use.

Failures raise :class:`LLMError` with a human-readable reason; the runtime
persists that reason into the transcript instead of retrying another provider
behind the operator's back (KB R-0011: a silent fallback is a lie).

:func:`resolve_route` is the operator-visible router: a per-turn provider/model
pick wins, then a pinned ``CREW_PROVIDER``, then the configured chain. A miss
or a dead connector refuses with a reason. There is no walk to the next host.

Provider seam (HARNESS-01, #356). :func:`chat` is the only place a model call
leaves the crew, and it picks one of two paths:

* ``freeroute`` (default): every model string, ``openvault/...`` or a litellm
  string such as ``anthropic/claude-sonnet-5``, is sent through OpenVault
  FreeRoute with the model id as the pin (AGENTS.md rule 5). Unarmed FreeRoute
  refuses with its named reason; nothing calls the provider instead.
* ``direct``: only when ``CREW_DEMO_DIRECT=1`` (founder ruling 2026-12-12
  19:45, test/demo only). A non-``openvault/`` model string goes to the
  provider through litellm, against the route's base URL, so an
  Anthropic-compatible base (``CREW_ANTHROPIC_BASE_URL``) or an
  OpenAI-compatible base (``CREW_OPENAI_BASE_URL``) both work. litellm reads
  the provider key from the environment itself; this module never reads,
  logs or returns a key value, and every error text is redacted.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

DEMO_DIRECT_ENV = "CREW_DEMO_DIRECT"
PATH_FREEROUTE = "freeroute"
PATH_DIRECT = "direct"


#: The longest answer that is asked for, in tokens: about 6,000 words or a table of 300 rows. At a usual speed that takes 100 of
#: the 180 seconds that one call has. What is longer is cut off there, and the runtime goes on from that place.
OUT_TOKENS = 8192
#: What every model can give. Some of them refuse a call that asks for more than they can.
SHORT_TOKENS = 4096


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    #: What the provider sent beside the call and wants back with it. Gemini signs its calls there.
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResult:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    model: str = ""


#: What Gemini takes where a signature is missing, in its own words: https://ai.google.dev/gemini-api/docs/thought-signatures
UNSIGNED = {"google": {"thought_signature": "skip_thought_signature_validator"}}


def said(result: LLMResult) -> dict[str, Any]:
    """An answer with calls for tools in it, the way it goes back to a model."""
    return {
        "role": "assistant",
        "content": result.text or "",
        "tool_calls": [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": json.dumps(tc.args)},
                **({"extra_content": tc.extra} if tc.extra else {}),
            }
            for tc in result.tool_calls
        ],
    }


def signed(messages: list[dict[str, Any]], *, any_model: bool) -> list[dict[str, Any]]:
    """The same messages, with a signature on every answer that called tools.

    Gemini 3 signs the first call of an answer and refuses the whole conversation (HTTP 400) when that signature does not come
    back, also when another model made the call. ``any_model``: a gateway picks the model for each turn, so the next one can be
    Gemini. Otherwise only a conversation that has a signature in it already is completed.
    """
    if not any_model and not any(c.get("extra_content") for m in messages for c in m.get("tool_calls") or ()):
        return messages
    return [
        {**m, "tool_calls": [{"extra_content": UNSIGNED, **m["tool_calls"][0]}, *m["tool_calls"][1:]]} if m.get("tool_calls") else m
        for m in messages
    ]


def unsigned(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same messages without what one provider wants back. Some others refuse a word they do not know."""
    return [
        {**m, "tool_calls": [{k: v for k, v in c.items() if k != "extra_content"} for c in m["tool_calls"]]} if m.get("tool_calls") else m
        for m in messages
    ]


def forms(messages: list[dict[str, Any]], *, goes_on: bool) -> list[list[dict[str, Any]]]:
    """One conversation in each form that a model may want, the one that most of them take first.

    What one model needs another refuses (HTTP 400), and OpenVault picks the model for each turn and stops at a 400:
    signatures and the marks for what is to be kept, signatures alone (Google refuses the mark), and neither (Cerebras).
    ``goes_on``: a next step may come, so all of it is marked to be kept. Anthropic asks a tenth for that in the next step.
    """

    def unmarked(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: v for k, v in m.items() if k != "cache_control"} for m in rows]

    full = signed(messages, any_model=True)
    out = [
        [*full[:-1], {**full[-1], "cache_control": {"type": "ephemeral"}}] if goes_on and full else full,
        unmarked(full),
        unmarked(unsigned(messages)),
    ]
    return [form for n, form in enumerate(out) if form not in out[:n]]


@dataclass(frozen=True)
class Route:
    """One turn's host. ``connector`` is openvault or litellm; never both."""

    label: str
    model: str
    api_base: str | None
    source: str
    connector: str
    armed_via: str = ""

    def as_public(self) -> dict[str, object]:
        return {
            "label": self.label,
            "model": self.model,
            "source": self.source,
            "connector": self.connector,
            "armed_via": self.armed_via,
            "path": call_path(self.model),
        }


def demo_direct() -> bool:
    """True only when the operator set ``CREW_DEMO_DIRECT`` to a truthy value."""
    raw = os.environ.get(DEMO_DIRECT_ENV, "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def call_path(model: str) -> str:
    """Which path :func:`chat` takes for ``model`` right now."""
    if str(model or "").startswith("openvault/") or not demo_direct():
        return PATH_FREEROUTE
    return PATH_DIRECT


def freeroute_model(model: str) -> str:
    """Map any crew model string onto a FreeRoute ``openvault/<id>`` pin.

    A known litellm provider prefix is dropped (``anthropic/claude-x`` pins
    ``claude-x``; ``openrouter/vendor/m`` pins ``vendor/m``). Anything else is
    pinned as written, so OpenVault decides and the stamp records what served.
    """
    raw = str(model or "").strip()
    if raw.startswith("openvault/"):
        return raw
    prefix, sep, rest = raw.partition("/")
    if sep and rest and prefix.lower() in _DIRECT_PREFIXES:
        raw = rest
    return "openvault/" + (raw or "auto")


def _redact(text: object) -> str:
    from CortexOS.integrations.harness import secrets as harness_secrets

    return harness_secrets.redact_secrets(text)


def _base_host(api_base: str | None) -> str:
    """Host of a base URL for logs. Never the path, query or userinfo."""
    if not api_base:
        return "default"
    try:
        return urlsplit(api_base).hostname or "unparsed"
    except ValueError:
        return "unparsed"


_PROVIDER_ALIASES = {
    "openai": "openai-compatible",
    "ov": "openvault",
    "vault": "openvault",
    "google": "google",
    "gemini": "google",
}

_MODEL_PREFIX_TO_LABEL = {
    "openvault": "openvault",
    "anthropic": "anthropic",
    "openrouter": "openrouter",
    "deepseek": "deepseek",
    "openai": "openai-compatible",
    "xai": "xai",
    "groq": "groq",
    "gemini": "google",
    "google": "google",
    "cerebras": "cerebras",
    "mistral": "mistral",
    "ollama": "ollama",
}

# litellm provider prefixes dropped when a model string is pinned on FreeRoute.
_DIRECT_PREFIXES = frozenset(set(_MODEL_PREFIX_TO_LABEL) - {"openvault"})


def _empty_usage() -> dict[str, Any]:
    return {
        "llm_calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cost_usd": 0.0,
        "by_route": {},
    }


_USAGE: dict[str, Any] = _empty_usage()


def reset_usage() -> None:
    """Test hook. Production HUD reads the live process totals."""
    global _USAGE
    _USAGE = _empty_usage()


def usage_snapshot() -> dict[str, Any]:
    routes = {
        name: dict(slot) for name, slot in (_USAGE.get("by_route") or {}).items()
    }
    return {
        "llm_calls": int(_USAGE.get("llm_calls") or 0),
        "prompt_tokens": int(_USAGE.get("prompt_tokens") or 0),
        "completion_tokens": int(_USAGE.get("completion_tokens") or 0),
        "cost_usd": float(_USAGE.get("cost_usd") or 0.0),
        "by_route": routes,
    }


def usage_view(stored: dict[str, Any] | None = None) -> dict[str, Any]:
    """HUD payload: durable store totals win; session fills a fresh process."""
    session = usage_snapshot()
    stored = dict(stored or {})
    calls = int(stored.get("llm_calls") or 0) or session["llm_calls"]
    prompt = int(stored.get("prompt_tokens") or 0) or session["prompt_tokens"]
    completion = int(stored.get("completion_tokens") or 0) or session["completion_tokens"]
    cost = float(stored.get("cost_usd") or 0.0) or session["cost_usd"]
    by_route = stored.get("by_route") or session["by_route"]
    return {
        "llm_calls": calls,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cost_usd": cost,
        "tokens": prompt + completion,
        "by_route": by_route,
        "session": session,
        "stored": stored,
    }


def record_usage(result: LLMResult, *, route: str = "") -> dict[str, Any]:
    name = (route or result.model or "unknown").strip() or "unknown"
    _USAGE["llm_calls"] = int(_USAGE.get("llm_calls") or 0) + 1
    _USAGE["prompt_tokens"] = int(_USAGE.get("prompt_tokens") or 0) + int(result.prompt_tokens or 0)
    _USAGE["completion_tokens"] = int(_USAGE.get("completion_tokens") or 0) + int(
        result.completion_tokens or 0
    )
    _USAGE["cost_usd"] = round(
        float(_USAGE.get("cost_usd") or 0.0) + float(result.cost_usd or 0.0), 6
    )
    slots: dict[str, Any] = _USAGE.setdefault("by_route", {})
    slot = slots.setdefault(
        name,
        {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0},
    )
    slot["llm_calls"] += 1
    slot["prompt_tokens"] += int(result.prompt_tokens or 0)
    slot["completion_tokens"] += int(result.completion_tokens or 0)
    slot["cost_usd"] = round(float(slot["cost_usd"] or 0.0) + float(result.cost_usd or 0.0), 6)
    return usage_snapshot()


def _rewrite_grok_fast(model: str) -> str:
    raw = (model or "").strip()
    if "grok" in raw.lower() and "fast" in raw.lower():
        return "openai/grok-4.6"
    return raw


def _norm_provider(label: str) -> str:
    raw = (label or "").strip().lower()
    return _PROVIDER_ALIASES.get(raw, raw)


def _label_for_model(model: str) -> str:
    raw = (model or "").strip()
    if not raw:
        return ""
    if raw.startswith("openvault/"):
        return "openvault"
    if "grok" in raw.lower():
        return "cursor"
    prefix = raw.split("/", 1)[0].lower()
    return _MODEL_PREFIX_TO_LABEL.get(prefix, "")


def _connector_for(row: Any) -> str:
    conn = getattr(row, "connector", None)
    if conn:
        return str(conn)
    return "openvault" if row.label == "openvault" else "litellm"


def _refuse_unconfigured(row: Any, pick: str) -> None:
    if row.configured:
        return
    if row.label == "openvault":
        from CortexOS.crew.freeroute import arming as freeroute_arming

        detail = str(freeroute_arming().get("detail") or "not armed")
        raise LLMError(f"OpenVault connector refused: {detail} (no silent fallback)")
    raise LLMError(
        f"provider '{pick}' is not configured ({row.source or 'unarmed'}); no silent fallback"
    )


def _assert_connector(row: Any) -> None:
    connector = _connector_for(row)
    if connector == "openvault" or row.label == "openvault":
        from CortexOS.crew.openvault import require_live

        require_live()
        return
    from CortexOS.crew.connectors import ConnectorError
    from CortexOS.crew.connectors import require as require_connector

    slug = "openai" if row.label == "openai-compatible" else row.label
    if slug in {"explicit", "ollama"}:
        return
    try:
        require_connector(slug)
    except ConnectorError as exc:
        raise LLMError(str(exc)) from exc


def _route_from_row(row: Any, model_s: str) -> Route:
    connector = _connector_for(row)
    chosen = model_s or row.model
    if connector == "openvault" and not chosen.startswith("openvault/"):
        if row.label == "cursor" and not model_s:
            from CortexOS.crew.openvault import cursor_model

            chosen = "openvault/" + cursor_model()
        else:
            chosen = "openvault/" + chosen.removeprefix("openvault/")
    return Route(
        label=row.label,
        model=chosen,
        api_base=None if connector == "openvault" else row.api_base,
        source=row.source,
        connector=connector,
        armed_via=str(getattr(row, "armed_via", "") or ""),
    )


def resolve_route(*, provider: str | None = None, model: str | None = None) -> Route:
    """Pick the host for this turn. Operator input wins. Never falls through.

    ``provider`` is a chain label (anthropic, openvault, groq, ...). ``model`` is
    an optional litellm / OpenVault model string. A selected host that is unset
    or whose connector is down raises :class:`LLMError` with the reason.
    """
    from CortexOS.crew.config import active_provider, resolve_providers

    pick = _norm_provider(provider or "")
    model_s = _rewrite_grok_fast(model or "")
    chain = resolve_providers()

    if not pick and model_s:
        inferred = _label_for_model(model_s)
        if inferred:
            pick = inferred
        else:
            explicit = next((p for p in chain if p.label == "explicit" and p.configured), None)
            if explicit is not None and model_s == explicit.model:
                pick = "explicit"
            else:
                raise LLMError(f"unarmed model '{model_s}' (no silent fallback)")

    if pick:
        row = next((p for p in chain if p.label.lower() == pick), None)
        if row is None:
            known = ", ".join(p.label for p in chain)
            raise LLMError(f"unknown provider '{provider}' (known: {known}); no silent fallback")
        _refuse_unconfigured(row, pick)
        _assert_connector(row)
        return _route_from_row(row, model_s)

    active = active_provider(chain)
    if active is None:
        raise LLMError(
            "no model provider configured (set CREW_PROVIDER / CREW_MODEL, an *_API_KEY,"
            " start OpenVault on :5000, or run Ollama); no silent fallback"
        )
    _assert_connector(active)
    return _route_from_row(active, "")


def chosen_public(
    *, provider: str | None = None, model: str | None = None
) -> dict[str, object]:
    """HUD/API snapshot of the host this turn would use. Null chosen if unarmed."""
    try:
        route = resolve_route(provider=provider, model=model)
        return {"chosen": route.as_public(), "refused": None}
    except LLMError as exc:
        return {"chosen": None, "refused": str(exc)}


_configured = False


def _litellm() -> Any:
    global _configured
    # Its price list ships with it. Without this the import asks GitHub for a newer one and waits.
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm

    if not _configured:
        litellm.telemetry = False
        litellm.drop_params = True  # tolerate provider-specific params quietly
        litellm.suppress_debug_info = True
        _configured = True
    return litellm


def warm() -> None:
    """Load the model library now. A first call did this on the serving loop, and nothing answered meanwhile."""
    try:
        # A made-up reply: it loads what a real call loads, and sends nothing.
        _litellm().completion(model="openai/warm", messages=[{"role": "user", "content": "warm"}], mock_response="ok")
    except Exception as exc:  # noqa: BLE001 - a slow first chat is better than no start
        log.warning("The model library was not loaded in advance: %s", type(exc).__name__)


def _parse_args(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


async def chat(
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    api_base: str | None = None,
    max_tokens: int = OUT_TOKENS,
    timeout: int = 180,
    stream_cb: Callable[[str], Awaitable[None]] | None = None,
    tool: str = "",
) -> LLMResult:
    """The one model call. FreeRoute unless ``CREW_DEMO_DIRECT=1`` (module doc).

    ``tool``: the one tool the model has to call now. Only a direct provider can be told so, and one that cannot do it refuses the
    call. Whoever asks for it says it in words too, and asks again without this when it is refused.
    """
    path = call_path(model)
    log.info(
        "crew llm call path=%s model=%s base=%s",
        path,
        model,
        _base_host(api_base) if path == PATH_DIRECT else "openvault",
    )
    try:
        if path == PATH_FREEROUTE:
            from CortexOS.crew import openvault as ov

            return await ov.chat(
                messages,
                tools=tools,
                max_tokens=max_tokens,
                timeout=timeout,
                model=freeroute_model(model),
            )
        litellm = _litellm()
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": signed(messages, any_model=False),
            "max_tokens": _most(litellm, model, max_tokens),
            "timeout": timeout,
            "num_retries": 1,
        }
        if tools:
            kwargs["tools"] = tools
        if tool:
            kwargs["tool_choice"] = {"type": "function", "function": {"name": tool}}
        if api_base:
            kwargs["api_base"] = api_base
        if stream_cb is None:
            response = await litellm.acompletion(**kwargs)
            return _from_response(litellm, response, model)
        return await _streamed(litellm, kwargs, model, stream_cb)
    except LLMError as exc:
        raise LLMError(_redact(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - every provider fails differently
        # ``from None``: a provider exception can carry the request headers.
        raise LLMError(
            _redact(f"model call failed ({model}, {path}): {type(exc).__name__}: {exc}")
        ) from None


def _most(litellm: Any, model: str, wanted: int) -> int:
    """No more than this model can give, when litellm knows it: some refuse a call that asks for more."""
    known = getattr(litellm, "model_cost", {})
    row = known.get(model) or known.get(model.split("/", 1)[-1]) or {}
    return min(wanted, int(row.get("max_output_tokens") or wanted))


def _from_response(litellm: Any, response: Any, model: str) -> LLMResult:
    choice = response.choices[0]
    message = choice.message
    calls: list[ToolCall] = []
    for tc in getattr(message, "tool_calls", None) or []:
        calls.append(
            ToolCall(
                id=tc.id or f"call_{len(calls)}",
                name=tc.function.name or "",
                args=_parse_args(tc.function.arguments),
                extra=dict(getattr(tc, "extra_content", None) or {}),
            )
        )
    usage = getattr(response, "usage", None)
    cost: float | None = None
    try:
        cost = litellm.completion_cost(completion_response=response)
    except Exception:  # noqa: BLE001 - unknown local models have no price sheet
        cost = None
    return LLMResult(
        text=message.content or "",
        tool_calls=calls,
        finish_reason=choice.finish_reason or "",
        prompt_tokens=getattr(usage, "prompt_tokens", None),
        completion_tokens=getattr(usage, "completion_tokens", None),
        cost_usd=cost,
        model=model,
    )


async def _streamed(
    litellm: Any,
    kwargs: dict[str, Any],
    model: str,
    stream_cb: Callable[[str], Awaitable[None]],
) -> LLMResult:
    text_parts: list[str] = []
    # tool-call fragments arrive keyed by index; args come as string shards
    pending: dict[int, dict[str, str]] = {}
    extra: dict[int, dict[str, Any]] = {}
    finish = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    stream = await litellm.acompletion(
        **kwargs, stream=True, stream_options={"include_usage": True}
    )
    async for chunk in stream:
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            prompt_tokens = getattr(usage, "prompt_tokens", prompt_tokens)
            completion_tokens = getattr(usage, "completion_tokens", completion_tokens)
        if not getattr(chunk, "choices", None):
            continue
        choice = chunk.choices[0]
        finish = choice.finish_reason or finish
        delta = choice.delta
        if getattr(delta, "content", None):
            text_parts.append(delta.content)
            await stream_cb(delta.content)
        for tc in getattr(delta, "tool_calls", None) or []:
            slot = pending.setdefault(tc.index or 0, {"id": "", "name": "", "args": ""})
            if getattr(tc, "id", None):
                slot["id"] = tc.id
            if getattr(tc, "extra_content", None):
                extra[tc.index or 0] = dict(tc.extra_content)
            fn = getattr(tc, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    slot["name"] += fn.name
                if getattr(fn, "arguments", None):
                    slot["args"] += fn.arguments

    calls = [
        ToolCall(id=slot["id"] or f"call_{i}", name=slot["name"], args=_parse_args(slot["args"]), extra=extra.get(i, {}))
        for i, slot in sorted(pending.items())
    ]
    return LLMResult(
        text="".join(text_parts),
        tool_calls=calls,
        finish_reason=finish,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=None,
        model=model,
    )
