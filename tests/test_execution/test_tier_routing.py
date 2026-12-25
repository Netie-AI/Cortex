from netie.execution.model_router import BIG_API_PLACEHOLDER, ModelRequest, ModelRouter
from netie.routing.tiers import Tier


def test_router_respects_max_tier():
    router = ModelRouter()
    req = ModelRequest(
        request_type="birthday_rapport",
        prompt="Send a birthday message",
        default_tier=Tier.T1,
        max_tier=Tier.T2,
        provider=BIG_API_PLACEHOLDER,
    )
    res = router.route(req)
    assert res.tier == Tier.T2
    assert res.adapter is not None


def test_router_routes_intent_classify_to_t0():
    router = ModelRouter()
    req = ModelRequest(
        request_type="intent_classify",
        prompt="how many items",
        default_tier=Tier.T0,
        max_tier=Tier.T2,
        provider=BIG_API_PLACEHOLDER,
    )
    res = router.route(req)
    assert res.tier == Tier.T0


def test_router_sends_t3_to_freeroute_and_names_no_provider():
    """Cortex#357: the big tier is OpenVault's choice, never a Cortex alias."""
    router = ModelRouter()
    req = ModelRequest(
        request_type="birthday_rapport",
        prompt="Birthday for VIP user",
        default_tier=Tier.T1,
        max_tier=Tier.T3,
        provider=BIG_API_PLACEHOLDER,
    )
    res = router.route(req)
    assert res.tier == Tier.T3
    assert res.provider == "freeroute"
    assert type(res.adapter).__name__ == "FreeRouteAdapter"
    assert res.model == "openvault:auto"
