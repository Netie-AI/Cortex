from netie.routing.adapters.base import AdapterRequest, AdapterResponse, LLMAdapter
from netie.routing.adapters.freeroute_adapter import (
    FREEROUTE,
    MODEL_PROVIDER_PIN_REFUSED,
    MODEL_ROUTE_UNAVAILABLE,
    FreeRouteAdapter,
    ModelProviderPinRefused,
    ModelRefusal,
    ModelRouteUnavailable,
)

__all__ = [
    "FREEROUTE",
    "MODEL_PROVIDER_PIN_REFUSED",
    "MODEL_ROUTE_UNAVAILABLE",
    "AdapterRequest",
    "AdapterResponse",
    "FreeRouteAdapter",
    "LLMAdapter",
    "ModelProviderPinRefused",
    "ModelRefusal",
    "ModelRouteUnavailable",
]


def default_adapter_registry() -> dict[str, LLMAdapter]:
    """The only registry Cortex ships: OpenVault FreeRoute (Cortex#357)."""
    return {FREEROUTE: FreeRouteAdapter()}
