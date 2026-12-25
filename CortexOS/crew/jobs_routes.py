"""HTTP routes for jobs: a goal, its plan, the helpers that do it, the checker, and the person's yes. Customer mode only.

The contract is ``docs/JOBS.md``. Only a person starts, accepts, picks or passes: no helper tool reaches those routes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from CortexOS.crew.outputs_routes import _customer_only

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


def build_jobs_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/jobs", dependencies=[Depends(_customer_only)])

    @router.get("")
    def listing(state: str = "", q: str = "") -> dict[str, Any]:
        return {"jobs": [], "counts": {}, "read_at": datetime.now(timezone.utc).isoformat()}

    return router
