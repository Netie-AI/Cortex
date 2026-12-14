"""Declarative agent registry: one record per Crew capability and insight agent.

Records are YAML, validated by pydantic. OpenVault is named by role only.
No model and no provider belongs in a record. Routes sit behind
``CREW_AGENT_REGISTRY=1``.
"""

from CortexOS.crew.registry.dry_run import DryRunResult, dry_run
from CortexOS.crew.registry.errors import RegistryError, RegistryValidationError
from CortexOS.crew.registry.flag import ENV as FLAG_ENV
from CortexOS.crew.registry.flag import enabled as registry_enabled
from CortexOS.crew.registry.graph import RegistryGraph, build_graph
from CortexOS.crew.registry.loader import load_registry
from CortexOS.crew.registry.models import AgentRecord

__all__ = [
    "AgentRecord",
    "DryRunResult",
    "FLAG_ENV",
    "RegistryError",
    "RegistryGraph",
    "RegistryValidationError",
    "build_graph",
    "dry_run",
    "load_registry",
    "registry_enabled",
]
