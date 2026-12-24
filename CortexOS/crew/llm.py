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

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from CortexOS.crew import model_words

log = logging.getLogger(__name__)

DEMO_DIRECT_ENV = "CREW_DEMO_DIRECT"
PATH_FREEROUTE = "freeroute"
PATH_DIRECT = "direct"


class LLMError(RuntimeError):
    """The model did not answer. The first line is for the person, the rest for whoever looks into it.

    ``kind`` is one of ``model_words``' kinds, or '' for a refusal that names its own reason.
    ``wait_s`` is how long the service asked us to wait, when it said so.
    """

    def __init__(self, text: str = "", *, kind: str = "", wait_s: float | None = None) -> None:
        super().__init__(text)
        self.kind = kind
        self.wait_s = wait_s

    @property
    def plain(self) -> str:
        return str(self).split("\n", 1)[0]


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    #: What is wrong with the arguments the model wrote. A call with a problem is never run.
    problem: str = ""


@dataclass
class LLMResult:
    """One answer. A model's private reasoning is left out on purpose: see ``_without_thinking``."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    model: str = ""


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
        return "xai/grok-4.6"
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
    if raw.lower().startswith("grok"):
        return "xai"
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
    from CortexOS.crew.config import why_no_model

    if row.label == "openai-compatible" and (why := why_no_model()):
        raise LLMError(why)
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
        chosen = "openvault/" + chosen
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
    from CortexOS.crew.config import (
        CURSOR_IS_NO_MODEL,
        active_provider,
        resolve_providers,
        why_no_model,
    )

    pick = _norm_provider(provider or "")
    model_s = _rewrite_grok_fast(model or "")
    if pick == "cursor":
        raise LLMError(CURSOR_IS_NO_MODEL)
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
            why_no_model()
            or "no model provider configured (set CREW_PROVIDER / CREW_MODEL, an *_API_KEY,"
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
    import litellm

    if not _configured:
        litellm.telemetry = False
        litellm.drop_params = True  # tolerate provider-specific params quietly
        litellm.suppress_debug_info = True
        _configured = True
    return litellm


def _call(call_id: str, name: str, raw: Any, finish_reason: str) -> ToolCall:
    args, problem = model_words.tool_args(raw, finish_reason)
    return ToolCall(id=call_id, name=name, args=args, problem=problem)


def failed(kind: str, detail: str, *, model: str = "", api_base: str | None = None, wait_s: float | None = None) -> LLMError:
    """The sentence for the person, and under it the technical line, without a key in it."""
    said = model_words.sentence(kind, model=model, api_base=api_base, wait_s=wait_s)
    return LLMError(f"{said}\n{_redact(detail)}", kind=kind, wait_s=wait_s)


def checked(result: LLMResult, *, api_base: str | None = None) -> LLMResult:
    """An answer without a word and without a tool call is no answer."""
    if result.text.strip() or result.tool_calls:
        return result
    kind = model_words.empty_kind(result.finish_reason)
    detail = f"empty answer ({result.model or 'unknown model'}, finish_reason={result.finish_reason or 'none'})"
    raise failed(kind, detail, model=result.model, api_base=api_base)


def _without_thinking(model: str, api_base: str | None) -> dict[str, Any]:
    """Extra body fields that turn DeepSeek's thinking off.

    It is on by default there. With tools, every later request must then carry the
    ``reasoning_content`` of all earlier turns, or it is a 400
    (https://api-docs.deepseek.com/guides/thinking_mode/). Crew rebuilds earlier turns from the
    conversation the person sees, and that never holds a model's private reasoning. So keeping it
    would mean storing it. Thinking also spends the same ``max_tokens`` as the answer, and Crew's
    limits are made for answers.
    """
    return {"thinking": {"type": "disabled"}} if model_words.is_deepseek(model, api_base) else {}


async def chat(
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    api_base: str | None = None,
    max_tokens: int = 4096,
    timeout: int = 180,
    stream_cb: Callable[[str], Awaitable[None]] | None = None,
) -> LLMResult:
    """The one model call. FreeRoute unless ``CREW_DEMO_DIRECT=1`` (module doc).

    A service that is busy or broken for a moment, or sends back nothing at all, is asked once
    more: the same one, and only before a word was heard.
    """
    path = call_path(model)
    log.info(
        "crew llm call path=%s model=%s base=%s",
        path,
        model,
        _base_host(api_base) if path == PATH_DIRECT else "openvault",
    )
    spoke = False

    async def heard(text: str) -> None:
        nonlocal spoke
        spoke = True
        if stream_cb is not None:
            await stream_cb(text)

    async def once() -> LLMResult:
        if path == PATH_FREEROUTE:
            from CortexOS.crew import openvault as ov

            try:
                return await ov.chat(
                    messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    model=freeroute_model(model),
                )
            except LLMError:
                raise
            except Exception as exc:  # noqa: BLE001 - a transport must not end a run without words
                detail = f"model call failed ({model}, {path}): {type(exc).__name__}: {exc}"
                raise failed(
                    model_words.kind_of_exception(exc), detail, model=freeroute_model(model), wait_s=getattr(exc, "retry_after_s", None)
                ) from None
        return await _direct(
            model, messages, tools, api_base, max_tokens, timeout, heard if stream_cb is not None else None
        )

    try:
        return await once()
    except LLMError as exc:
        pause = _pause(exc, path)
        if spoke or pause is None:
            raise _clean(exc) from None
    # Nothing was said and no tool was asked for, so nothing can happen twice. The same model again.
    log.warning("crew llm: the same model once more in %.0fs (%s)", pause, path)
    await asyncio.sleep(pause)
    try:
        return await once()
    except LLMError as exc:
        raise _clean(exc) from None


AGAIN_AFTER_S = 2.0


def _pause(exc: LLMError, path: str) -> float | None:
    """How long to wait before the one more try, or None when there is none.

    OpenVault has already tried every key it may use, so there only a wait that it named counts.
    """
    if exc.kind == model_words.EMPTY:
        return 0.0
    if exc.kind not in model_words.AGAIN:
        return None
    if exc.wait_s is not None:
        return exc.wait_s if exc.wait_s <= model_words.LONGEST_WAIT_S else None
    return AGAIN_AFTER_S if path == PATH_DIRECT else None


def _clean(exc: LLMError) -> LLMError:
    return LLMError(_redact(exc), kind=exc.kind, wait_s=exc.wait_s)


async def _direct(
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    api_base: str | None,
    max_tokens: int,
    timeout: int,
    stream_cb: Callable[[str], Awaitable[None]] | None,
) -> LLMResult:
    """The test and demo path (``CREW_DEMO_DIRECT=1``): one call to one provider, through litellm."""
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "num_retries": 0,  # ``chat`` tries once more itself, so that a wait we were given is kept
        "max_retries": 0,
    }
    if tools:
        kwargs["tools"] = tools
    if api_base:
        kwargs["api_base"] = api_base
    if extra := _without_thinking(model, api_base):
        # litellm drops the field for a model it does not know to think, so each format needs its own way in.
        in_anthropics = {**extra, "allowed_openai_params": ["thinking"]}
        kwargs.update(in_anthropics if model.startswith("anthropic/") else {"extra_body": extra})
    try:
        litellm = _litellm()
        if stream_cb is None:
            result = _from_response(litellm, await litellm.acompletion(**kwargs), model)
        else:
            result = await _streamed(litellm, kwargs, model, stream_cb)
    except Exception as exc:  # noqa: BLE001 - every provider fails differently
        answered = getattr(getattr(exc, "response", None), "headers", None)
        wait_s = model_words.wait_from(getattr(exc, "litellm_response_headers", None) or answered)
        # ``from None``: a provider exception can carry the request headers.
        raise failed(
            model_words.kind_of_exception(exc),
            f"model call failed ({model}, {PATH_DIRECT}): {type(exc).__name__}: {exc}",
            model=model,
            api_base=api_base,
            wait_s=wait_s,
        ) from None
    return checked(result, api_base=api_base)


def _from_response(litellm: Any, response: Any, model: str) -> LLMResult:
    choice = response.choices[0]
    message = choice.message
    calls: list[ToolCall] = []
    for tc in getattr(message, "tool_calls", None) or []:
        calls.append(
            _call(
                tc.id or f"call_{len(calls)}",
                tc.function.name or "",
                tc.function.arguments,
                choice.finish_reason or "",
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
            fn = getattr(tc, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    slot["name"] += fn.name
                if getattr(fn, "arguments", None):
                    slot["args"] += fn.arguments

    calls = [
        _call(slot["id"] or f"call_{i}", slot["name"], slot["args"], finish)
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
