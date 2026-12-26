"""``/crew/push``: messages to a phone while the app is closed. Each person sets this for themselves (``phone_push.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import phone_push
from CortexOS.crew.activity_routes import json_object
from CortexOS.crew.netie_routes import person
from CortexOS.crew.outputs_routes import _customer_only

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp


def build_push_router(crew: CrewApp) -> APIRouter:
    phones = phone_push.Phones(crew)
    router = APIRouter(prefix="/crew/push", dependencies=[Depends(_customer_only)])

    @router.get("")
    def show() -> dict[str, Any]:
        return phones.shown(person().id)

    @router.put("")
    def change(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """``on`` with the ``subscription`` of this browser: it rings from now on, and once at once so the person sees that it works."""
        if not phone_push.enabled():
            raise HTTPException(404, "Phone messages are switched off in this copy.")
        me, sub = person(), body.get("subscription")
        endpoint = sub.get("endpoint") if isinstance(sub, dict) else None
        reached: bool | None = None
        try:
            phones.set_ways(me.id, body.get("kinds"), body.get("quiet"), body.get("tz"))
            if body.get("on") is not True:
                phones.drop(me.id, endpoint)
            elif endpoint is not None:
                phones.add(me, endpoint)
                reached = phones.ring(me.id, only=endpoint) > 0
        except phone_push.PushError as exc:
            raise HTTPException(422, str(exc)) from None
        return {**phones.shown(me.id), "reached": reached}

    phones.start()
    return router
