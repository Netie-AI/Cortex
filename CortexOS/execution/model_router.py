from dataclasses import dataclass, field
from typing import Any

from netie.routing.adapters import (
    FREEROUTE,
    LLMAdapter,
    ModelProviderPinRefused,
    default_adapter_registry,
)
from netie.routing.judgment_model import JudgmentModel, JudgmentRequest
from netie.routing.tiers import Tier, bounded_tier

#: Legacy DAG value meaning "route by tier". It names no provider.
BIG_API_PLACEHOLDER = "BIG_API_PLACEHOLDER"
#: The model string the ledger records for a routed tier. OpenVault picks the
#: real model; the adapter's response carries ``served_provider``/``served_model``.
ROUTED_MODEL = "openvault:auto"


@dataclass(slots=True)
class ModelRequest:
    request_type: str
    prompt: str
    default_tier: Tier
    max_tier: Tier
    cost_ceiling_myr: float = 0.5
    provider: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RoutedModelCall:
    """Output of routing: tier + resolved provider/model + callable adapter."""

    tier: Tier
    provider: str
    model: str
    reason: str
    adapter: LLMAdapter


# Alias for legacy naming
ModelResponse = RoutedModelCall


class ModelRouter:
    """Tier routing. Every routed completion goes to OpenVault FreeRoute (Cortex#357).

    Cortex names no provider and no model. A node that pins a provider is
    refused by name (``model_provider_pin_refused``); it is never re-routed.
    """

    def __init__(
        self,
        tier_models: dict[Tier, str] | None = None,
        judgment_model: JudgmentModel | None = None,
        adapter_registry: dict[str, LLMAdapter] | None = None,
    ) -> None:
        self.tier_models = tier_models or {
            Tier.T0: "fasttext+bge-m3",
            Tier.T1: ROUTED_MODEL,
            Tier.T2: ROUTED_MODEL,
            Tier.T3: ROUTED_MODEL,
        }
        self.judgment_model = judgment_model or JudgmentModel()
        self.adapter_registry = adapter_registry or default_adapter_registry()

    def route(self, req: ModelRequest) -> RoutedModelCall:
        decision = self.judgment_model.decide(
            JudgmentRequest(
                request_type=req.request_type,
                content=req.prompt,
                context_size=len(req.prompt),
                prior_tier_failures=int(req.metadata.get("prior_tier_failures", 0)),
                user_tier_budget=Tier(req.metadata.get("user_tier_budget", req.max_tier.value)),
                is_vip=bool(req.metadata.get("is_vip", False)),
            )
        )
        chosen_tier = bounded_tier(decision.tier, req.default_tier, req.max_tier)
        provider = self._resolve_provider(req.provider, chosen_tier)
        model = self.tier_models[chosen_tier]
        adapter = self._adapter_for(provider)
        return RoutedModelCall(
            tier=chosen_tier,
            provider=provider,
            model=model,
            reason=decision.reason,
            adapter=adapter,
        )

    def _resolve_provider(self, provider: str | None, tier: Tier) -> str:
        if provider is None or provider in (BIG_API_PLACEHOLDER, FREEROUTE):
            return FREEROUTE
        raise ModelProviderPinRefused(provider)

    def _adapter_for(self, provider: str) -> LLMAdapter:
        adapter = self.adapter_registry.get(provider)
        if adapter is None:
            raise KeyError(f"No LLM adapter registered for provider {provider!r}")
        return adapter
