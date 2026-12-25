"""FreeRoute identity and budget helpers for workflow LLM spend.

Keys: provider keys stay in OpenVault. Cortex never copies a vault secret into
``os.environ`` (Cortex#357): an env provider key is a direct-call arm for any
LiteLLM path in the process. ``ensure_provider_keys`` is kept as an inert,
named refusal so old callers get a diagnostic, never a key.

Identity: ``wf:{run_id}:{node_id}`` so FreeRoute ratelimit/settle can attribute
massive multi-agent consumption to the right background run.

Uses ``CortexOS.integrations.openvault_client`` for resilient path selection
(canonical FreeRoute + legacy OpenFree alias).
"""

from __future__ import annotations

import os
from typing import Any

from CortexOS.integrations.openvault_client import (
    freeroute_ratelimit,
    openvault_base_url,
)
from CortexOS.integrations.openvault_client import (
    ping as _ping,
)

# Re-export for callers that read the module constant.
OPENVAULT_URL = os.environ.get("OPENVAULT_URL", openvault_base_url())


def workflow_identity(run_id: str, node_id: str = "") -> str:
    rid = (run_id or "anon").replace(" ", "")[:64]
    nid = (node_id or "").replace(" ", "")[:64]
    return f"wf:{rid}:{nid}" if nid else f"wf:{rid}"


def ping() -> bool:
    return _ping()


def ensure_provider_keys(*, force: bool = False) -> dict[str, Any]:
    """Refuse to hydrate provider env vars. Never reads the vault snapshot (#357).

    Every routed completion goes through OpenVault FreeRoute, so no Cortex code
    path needs a provider key in env. Returns a status dict (no secret material).
    """
    del force
    return {
        "ok": False,
        "source": "refused",
        "hydrated": [],
        "reason": "provider keys stay in OpenVault; Cortex routes through FreeRoute (#357)",
    }


def check_openfree_budget(
    identity: str,
    *,
    prompt_tokens: int = 0,
    max_tokens: int = 0,
    tier: str = "free",
) -> dict[str, Any]:
    """Soft pre-check against FreeRoute ratelimit. Never blocks when OV is down."""
    data = freeroute_ratelimit(identity, tier=tier)
    if not data:
        return {"ok": True, "skipped": True, "reason": "openvault_unreachable"}
    remaining = data.get("remaining_tokens")
    if remaining is None:
        remaining = data.get("remaining")
    projected = int(prompt_tokens or 0) + int(max_tokens or 0)
    if remaining is not None and projected > int(remaining):
        return {
            "ok": False,
            "skipped": False,
            "remaining": int(remaining),
            "projected": projected,
            "error": f"FreeRoute budget {remaining} tokens left; need ~{projected}",
        }
    return {"ok": True, "skipped": False, "remaining": remaining, "identity": identity}
