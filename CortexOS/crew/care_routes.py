"""HTTP routes for Care: the owner's page, and the two doors behind it.

``/crew/care/door/support`` and ``/crew/care/door/data`` are for a program that holds a code. Everything else here is the owner's.
With sign-in off there is no way to tell who asks from another computer, so then the doors answer
only on the computer Netie runs on.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from CortexOS.crew import activity, care, care_faults
from CortexOS.crew.activity_routes import PERSON, customer_gate, json_object

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

SENT_ON = ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded", "tailscale-user-login")
THIS_COMPUTER = "Sign-in is off, so this works only on the computer Netie runs on. Turn sign-in on first."
SENDS_AWAY = (
    "Opening this door sends the company's records and figures that are asked for to the AI company behind "
    "your own assistant, such as Anthropic, OpenAI or xAI. Say that you understand this first."
)


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except care.CareError as exc:
        raise HTTPException(exc.code, str(exc), {"Retry-After": str(exc.wait)} if exc.wait else None) from None


def _here(request: Request) -> bool:
    """The caller is on this computer, and no program in front passed it on."""
    if any(name in request.headers for name in SENT_ON):
        return False
    host = str(request.client.host if request.client else "")
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _owner() -> str:
    """Who presses. With sign-in on, only an owner may use this page."""
    if not care.signin_on():
        return PERSON
    from CortexOS.crew import signin  # type: ignore[attr-defined,unused-ignore]

    person = signin.current()
    if person is None or person.role != signin.OWNER:
        raise HTTPException(403, "Only an owner can use this page.")
    return PERSON


def _code(request: Request) -> str:
    said = request.headers.get("authorization", "")
    return said[7:].strip()[:200] if said[:7].lower() == "bearer " else ""


def _place(request: Request) -> str:
    return str(request.client.host if request.client else "unknown")[:80]


def build_care_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/care", dependencies=[Depends(customer_gate)])
    store = care.CareStore(crew.settings.data_dir)
    care_faults.install(store)
    care.versions(store)  # read the version now: a later update on disk is not what runs
    doors = care.Doors(store)

    def note(who: str, action: str, subject: str, result: str = "ok", detail: Any = None) -> None:
        try:
            activity.ActivityLog(crew.settings.data_dir).record(who, action, subject, result, detail)
        except activity.ActivityError as exc:
            raise HTTPException(503, "The activity list cannot be written, so nothing was done.") from exc

    @router.get("")
    def page(who: str = Depends(_owner), health: bool = True) -> dict[str, Any]:
        """``health``: false for the page itself, which stands at once and asks for the checks after."""
        return {
            "health": care.health(store) if health else None,
            "versions": {**care.versions(store), "new": (store.kept("available") or {}).get("new") or []},
            "doors": store.doors(),
            "sends_away": SENDS_AWAY,
            "faults": store.faults(20),
            "proposals": store.proposals(),
            "topics": care.topics(),
            "signin": care.signin_on(),
        }

    @router.get("/health")
    def well(who: str = Depends(_owner)) -> dict[str, Any]:
        return care.health(store)

    @router.post("/versions/look")
    def look(who: str = Depends(_owner)) -> dict[str, Any]:
        with _plain_errors():
            return care.look_for_update(store)

    @router.post("/checks/{name}")
    def check(name: str, who: str = Depends(_owner)) -> dict[str, Any]:
        with _plain_errors():
            return care.run_check(store, name)

    @router.get("/guide/{topic}")
    def guide(topic: str, who: str = Depends(_owner)) -> dict[str, str]:
        with _plain_errors():
            return {"topic": topic, "text": care.guide(topic)}

    @router.post("/doors/{profile}")
    def open_door(
        profile: str, response: Response, who: str = Depends(_owner), body: dict[str, Any] = Depends(json_object)
    ) -> dict[str, Any]:
        """The code is in this one answer and nowhere else. Only its hash is kept."""
        if profile == care.DATA and body.get("understood") is not True:
            raise HTTPException(422, SENDS_AWAY)
        holder = None
        if care.signin_on():
            from CortexOS.crew import signin  # type: ignore[attr-defined,unused-ignore]

            holder = signin.current()  # _owner has seen that there is one
        with _plain_errors():
            made = store.open_door(profile, body.get("hours"), holder.name if holder else who, holder.id if holder else care.AT_THIS_COMPUTER)
        try:
            note(who, "care.open door", f"{profile} door", "ok", {"until": made["ends_at"]})
        except HTTPException:
            store.shut_door(profile)
            raise
        response.headers["Cache-Control"] = "no-store"
        return made

    @router.delete("/doors/{profile}")
    def shut_door(profile: str, who: str = Depends(_owner)) -> dict[str, Any]:
        with _plain_errors():
            was_open = store.shut_door(profile)  # first, and whatever the activity list says
        if was_open:
            note(who, "care.shut door", f"{profile} door")
        return {"profile": profile, "was_open": was_open}

    @router.post("/proposals/{number}")
    def answer(
        number: int, who: str = Depends(_owner), body: dict[str, Any] = Depends(json_object)
    ) -> dict[str, Any]:
        with _plain_errors():
            row = store.decide(number, body.get("answer"), who)
        note(who, "care.answer proposal", f"proposal {number}", row["state"])
        return row

    def answer_door(profile: str, request: Request, response: Response, body: dict[str, Any]) -> dict[str, Any]:
        """What ``care_mcp`` calls: ``{"list": true}`` or ``{"tool": name, "args": {...}}``."""
        response.headers["Cache-Control"] = "no-store"
        if not care.signin_on() and not _here(request):
            raise HTTPException(403, THIS_COMPUTER)
        with _plain_errors():
            if body.get("list") is True:
                return {"tools": doors.list(profile, _code(request), _place(request))}
            ok, text = doors.call(profile, _code(request), _place(request), str(body.get("tool") or ""), body.get("args"))
            return {"ok": ok, "text": text}

    # Two whole addresses, not a pattern: sign-in lets exactly these two past, and nothing that looks like them.
    @router.post("/door/support")
    def support_door(request: Request, response: Response, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        return answer_door(care.SUPPORT, request, response, body)

    @router.post("/door/data")
    def data_door(request: Request, response: Response, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        return answer_door(care.DATA, request, response, body)

    return router
