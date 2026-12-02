"""The one model adapter Cortex has: OpenVault FreeRoute (Cortex#357).

Cortex keeps no provider adapters. Every routed completion goes through
``CortexOS.integrations.freeroute.complete``, so OpenVault's route policy,
caps and provider access decide the model. No route, unarmed, or a refused
call is the named refusal ``model_route_unavailable``, never a fallback.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from CortexOS.integrations import freeroute
from CortexOS.routing.adapters.base import AdapterRequest, AdapterResponse, LLMAdapter

FREEROUTE = "freeroute"
MODEL_ROUTE_UNAVAILABLE = "model_route_unavailable"
MODEL_PROVIDER_PIN_REFUSED = "model_provider_pin_refused"
#: The FreeRoute task name for routed DAG and workflow completions.
ROUTER_TASK = "cortex-router"


class ModelRefusal(RuntimeError):
    """A routed completion that did not run. ``refusal`` is the stable name."""

    refusal = MODEL_ROUTE_UNAVAILABLE
    status_code = 503

    def body(self) -> dict[str, Any]:
        """The response detail a route returns: the name first, never model text."""
        return {"refusal": self.refusal, "error": str(self)}

    def headers(self) -> dict[str, str] | None:
        """``Retry-After`` when OpenVault named a wait; else None."""
        wait = getattr(self, "retry_after_s", None)
        return {"Retry-After": str(int(wait))} if wait is not None else None


class ModelRouteUnavailable(ModelRefusal):
    """No OpenVault route served this completion. The message names the refusal.

    When OpenVault answered with a refusal, its HTTP status, error type and
    retry-after are kept so a caller can back off instead of guessing.
    """

    def __init__(
        self,
        reason: str,
        *,
        upstream_status: int | None = None,
        error_type: str | None = None,
        retry_after_s: int | None = None,
    ) -> None:
        self.reason = reason
        self.upstream_status = upstream_status
        self.error_type = error_type
        self.retry_after_s = retry_after_s
        super().__init__(f"{MODEL_ROUTE_UNAVAILABLE}: {reason}")

    def body(self) -> dict[str, Any]:
        out = super().body()
        for key in ("upstream_status", "error_type", "retry_after_s"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        return out


class ModelProviderPinRefused(ModelRefusal):
    """A node named a provider. Cortex does not pick providers; OpenVault does."""

    refusal = MODEL_PROVIDER_PIN_REFUSED
    status_code = 422

    def __init__(self, provider: str) -> None:
        self.provider = provider
        super().__init__(
            f"{MODEL_PROVIDER_PIN_REFUSED}: provider {provider!r} is not routable from "
            "Cortex; drop the pin and OpenVault picks the model"
        )


class FreeRouteAdapter(LLMAdapter):
    """Sends the completion to OpenVault FreeRoute. Cost is OpenVault's to cap."""

    def __init__(self, *, task: str = ROUTER_TASK) -> None:
        self._task = task

    async def complete(self, req: AdapterRequest) -> AdapterResponse:
        messages: list[dict[str, Any]] = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        messages.append({"role": "user", "content": req.prompt})
        started = time.perf_counter()
        try:
            result = await asyncio.to_thread(
                freeroute.complete, self._task, messages, max_tokens=req.max_tokens
            )
        except freeroute.FreeRouteStrictError as exc:  # OpenVault refused: keep its terms
            raise ModelRouteUnavailable(
                str(exc),
                upstream_status=exc.status,
                error_type=exc.error_type,
                retry_after_s=exc.retry_after_s,
            ) from exc
        except Exception as exc:  # transport, spend or grant failure: still no route
            raise ModelRouteUnavailable(type(exc).__name__) from exc
        if not result.ok:
            raise ModelRouteUnavailable(result.reason or "OpenVault served nothing")
        usage = result.usage if isinstance(result.usage, dict) else {}
        stamp = result.stamp
        return AdapterResponse(
            content=result.text,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=int((time.perf_counter() - started) * 1000),
            raw={
                "served_provider": stamp.served_provider if stamp else None,
                "served_model": stamp.served_model if stamp else None,
                "finish_reason": result.finish_reason,
            },
        )

    def cost_myr(self, prompt_tokens: int, completion_tokens: int) -> float:
        # OpenVault holds the USD caps and the prices. Cortex's MYR ledger does
        # not guess a price for a model it did not choose.
        return 0.0
