"""Read-only registry HTTP surface. Off unless CREW_AGENT_REGISTRY is 1.

No from __future__ import annotations (FastAPI route module rule).
"""

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from CortexOS.crew.registry.errors import RegistryError, RegistryNotFound, RegistryValidationError
from CortexOS.crew.registry.flag import enabled
from CortexOS.crew.registry.graph import build_graph
from CortexOS.crew.registry.loader import get_agent, load_registry


def include_registry(router: APIRouter) -> None:
    """Mount GET /registry/agents and /registry/graph when the flag is 1."""
    if not enabled():
        return
    sub = APIRouter()

    @sub.get("/registry/agents")
    async def list_agents() -> Any:
        try:
            records = load_registry()
        except RegistryValidationError as exc:
            return JSONResponse(exc.public(), status_code=400)
        except RegistryError as exc:
            return JSONResponse(exc.public(), status_code=400)
        return {"ok": True, "agents": [record.public_summary() for record in records]}

    @sub.get("/registry/agents/{agent_id}")
    async def get_one_agent(agent_id: str) -> Any:
        try:
            record = get_agent(agent_id)
        except RegistryNotFound as exc:
            return JSONResponse(exc.public(), status_code=404)
        except RegistryValidationError as exc:
            return JSONResponse(exc.public(), status_code=400)
        except RegistryError as exc:
            return JSONResponse(exc.public(), status_code=400)
        return {"ok": True, "agent": record.public_detail()}

    @sub.get("/registry/graph")
    async def registry_graph() -> Any:
        try:
            graph = build_graph()
        except RegistryValidationError as exc:
            return JSONResponse(exc.public(), status_code=400)
        except RegistryError as exc:
            return JSONResponse(exc.public(), status_code=400)
        body = graph.public()
        body["ok"] = True
        return body

    router.include_router(sub)
