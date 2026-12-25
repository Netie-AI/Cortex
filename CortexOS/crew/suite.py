"""The other Netie apps of this install, for the one switcher that all of them show. Contract: ``docs/SUITE.md``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from CortexOS.crew.outputs_routes import _customer_only

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


def build_suite_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/suite", dependencies=[Depends(_customer_only)])

    @router.get("")
    def listing() -> dict[str, Any]:
        return {"here": "crew", "apps": []}

    return router
