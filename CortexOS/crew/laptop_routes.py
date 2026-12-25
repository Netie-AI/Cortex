"""HTTP routes for a person's own laptop (``/crew/laptop``). Customer mode only.

Two kinds of callers. The page of a signed-in person, for their own laptops only. And ``/crew/laptop/link/...``, for the program on
a laptop: it has no session, its key is its proof, and every answer to it is sealed with that key and names the question.

With sign-in off nobody can tell who presses, so then a laptop can only be linked, and told anything, from the computer Netie
runs on. What takes something away (Stop, off, un-pair) is never held back.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from CortexOS.crew import laptop, laptop_link, pointer_hands, signin
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.care_routes import _here
from CortexOS.crew.laptop import LaptopError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

HANDS_ENV = "CREW_LAPTOP_HANDS_DIR"
HANDS = ("host.ps1", "core.cs", "uia.cs")
PAGE = "The page My laptop"  # who asked, when it was the person's own press there
ELSEWHERE = (
    "Nobody signs in to this Netie, so it cannot tell who is asking. That is why a laptop can only be linked at the computer Netie runs on. "
    "Ask whoever set up Netie to turn sign-in on."
)


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except LaptopError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except pointer_hands.HandsError as exc:
        raise HTTPException(422, str(exc)) from exc


def me(request: Request) -> Person:
    who = person()
    if not signin.enabled() and not _here(request):
        raise HTTPException(403, ELSEWHERE, {"x-crew-why": "elsewhere"})
    return who


def less(request: Request, who: Person = Depends(me)) -> Person:
    """A press that takes something away. Only another website is kept out."""
    where, origin = request.headers.get("sec-fetch-site", ""), request.headers.get("origin", "")
    if where not in {"", "same-origin", "none"} or (origin and urlsplit(origin).netloc != request.headers.get("host", "")):
        raise HTTPException(403, "Only a person can do this, with the button on the page.")
    return who


def hand(who: Person = Depends(less)) -> Person:
    """A press that gives something. Not from a viewer, and not from a helper's hands on some mouse."""
    if who.role == "viewer":
        raise HTTPException(403, "You can read here. Ask the owner if you should be able to change things.")
    wait = pointer_hands.seconds_left()
    if wait > 0:
        raise HTTPException(409, f"Nothing was done. A helper is using a mouse and keyboard, so this press may not be yours. Press again in {int(wait) + 1} seconds.")
    return who


_body = json_with_words("name", "code", "key", "bye", "nonce", "job", "hash", "run", "busy", "v")


def address(request: Request, at: str) -> str:
    """The address the laptop will call: the one the page is open at, and no other site's."""
    host = request.headers.get("host", "")
    if urlsplit(at).netloc.lower() != host.lower():
        raise HTTPException(422, "Open this page at the address that the laptop will use, then download again.")
    try:
        return laptop_link.good_server(at)
    except laptop_link.Refused as exc:
        raise HTTPException(422, str(exc)) from exc


def _hands_files() -> dict[str, str]:
    """Pointer's hands host, when whoever runs this Netie put a copy where the setting says. All of it or nothing."""
    place = os.environ.get(HANDS_ENV, "").strip()
    out: dict[str, str] = {}
    for name in HANDS if place else ():
        try:
            out[name] = (Path(place) / name).read_text(encoding="ascii")
        except (OSError, ValueError):
            return {}
    return out


HEAD = r'''@echo off
rem = r"""
rem  This links your laptop with your Netie at __SERVER__
rem  You can read all of it. It needs no administrator rights, opens no port and downloads nothing.
rem  It looks for Python, puts one file in  %LOCALAPPDATA%\Netie\laptop  and starts it. To undo all of
rem  it: press More and Un-pair in its small window, then delete that folder.
cd /d "%SystemRoot%"
setlocal
set "PY="
set "OLD=import sys; sys.exit(sys.version_info < (3, 10))"
py -3 -I -c "%OLD%" >nul 2>nul && set "PY=py -3"
if not defined PY python -I -c "%OLD%" >nul 2>nul && set "PY=python"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do "%%D\python.exe" -I -c "%OLD%" >nul 2>nul && set PY="%%D\python.exe"
if not defined PY echo Python 3.10 or newer is not on this laptop yet. It is free and needs no administrator:
if not defined PY echo open the Microsoft Store, search for Python 3.13, press Get, then double-click this file again.
if not defined PY pause
if not defined PY exit /b 1
%PY% -I -x "%~f0" start
if errorlevel 1 pause
rem  The program starts below this line.
exit /b
"""
'''


def connect_file(server: str) -> str:
    """One readable file: a few lines for Windows, then the whole program, then the hands host when there is a copy of it."""
    source = Path(laptop_link.__file__).read_text(encoding="ascii")
    filled, times = re.subn(r'(?m)^SERVER = ""', f"SERVER = {json.dumps(server)}", source)
    if times != 1:
        raise HTTPException(500, "The file could not be made.")
    hands = "".join(f"\n#: file {name}\n" + "".join(f"#| {line}\n" for line in text.splitlines()) for name, text in _hands_files().items())
    return (HEAD.replace("__SERVER__", server) + filled + hands).replace("\r\n", "\n").replace("\n", "\r\n")


def before_yes(crew: CrewApp, confirm_id: str) -> None:
    """For ``POST /crew/confirms/{id}`` when it is a yes, before the job goes on: whose yes it is, and to what."""
    confirm = crew.store.get_confirm(confirm_id)
    if confirm is None or confirm.get("status") != "pending" or confirm.get("tool") != f"pointer.{pointer_hands.DO}":
        return
    who = laptop.asker()
    if who is None:
        raise HTTPException(401, "Please sign in first.")
    space = crew.store.get_space(str(confirm.get("space_id") or "")) or {}
    writers = crew.runtime.run_writers.get(str(confirm.get("run_id") or ""))
    with _plain():
        laptop.current().said_yes(confirm_id, confirm.get("args") or {}, who, str(space.get("title") or ""), writers)


def build_laptop_router(crew: CrewApp) -> APIRouter:
    laptops = laptop.install(crew)
    router = APIRouter(prefix="/crew/laptop", dependencies=[Depends(customer_gate)])

    # -- the page

    @router.get("")
    def state(who: Person = Depends(me)) -> dict[str, Any]:
        mcp = getattr(crew, "mcp", None)
        with _plain():
            return {**laptops.state(who), "ready": bool(getattr(mcp, "master_on", False)), "may": who.role != "viewer", "hands": bool(_hands_files())}

    @router.get("/Connect-Netie.cmd")
    def connect(request: Request, at: str = "", _who: Person = Depends(me)) -> Response:
        text = connect_file(address(request, at))
        return Response(text.encode("ascii"), media_type="application/octet-stream", headers={"content-disposition": 'attachment; filename="Connect-Netie.cmd"', "cache-control": "no-store", "x-content-type-options": "nosniff"})

    @router.post("/code", status_code=201)
    def code(who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain():
            return laptops.code(who)

    @router.get("/trial")
    def trial(_who: Person = Depends(me)) -> dict[str, Any]:
        with _plain():
            card = laptops.trial()
        return {"plain": card["plain"], "hash": laptop_link.fingerprint(card)}

    @router.post("/{one}/trial")
    async def tried(one: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        """The press on this page is the yes, for exactly the steps that it showed."""
        with _plain():
            card = laptops.trial()
            if body.get("hash") != laptop_link.fingerprint(card):
                raise LaptopError("The steps changed. Load the page again.", 409)
            laptops.said_yes("page-" + secrets.token_hex(8), card, who, PAGE, laptop=one)
            with pointer_hands.at_work():
                text, bad = await laptops.do(who.id, card, laptop=one)
        return {"ok": not bad, "text": text}

    @router.post("/{one}/look")
    async def look(one: str, who: Person = Depends(less)) -> dict[str, Any]:
        """What a helper would see: the open windows of the ticked programs."""
        with _plain():
            return {"lines": (await laptops.see(who.id, {}, PAGE, laptop=one)).split("\n")}

    @router.post("/{one}/on")
    def on(one: str, who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain():
            laptops.switch(one, who, True)
            return laptops.state(who)

    @router.post("/{one}/off")
    def off(one: str, who: Person = Depends(less)) -> dict[str, Any]:
        with _plain():
            laptops.switch(one, who, False)
            return laptops.state(who)

    @router.post("/{one}/stop")
    def stop(one: str, who: Person = Depends(less)) -> dict[str, Any]:
        with _plain():
            return {"stopped": laptops.stop(one, who)}

    @router.post("/{one}/use")
    def use(one: str, who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain():
            laptops.choose(one, who)
            return laptops.state(who)

    @router.post("/{one}/name")
    def name(one: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        with _plain():
            laptops.rename(one, who, body.get("name"))
            return laptops.state(who)

    @router.post("/{one}/programs")
    def allow(one: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(hand)) -> dict[str, Any]:
        """Only a question. The yes to it is given at the laptop."""
        with _plain():
            return {"asked": laptops.allow(one, who, body.get("name"))}

    @router.delete("/{one}/programs/{name}")
    def drop(one: str, name: str, who: Person = Depends(less)) -> dict[str, Any]:
        with _plain():
            return {"dropped": laptops.drop(one, who, name)}

    @router.delete("/{one}", status_code=204)
    def forget(one: str, who: Person = Depends(less)) -> None:
        with _plain():
            laptops.forget(one, who)

    # -- the program on the laptop

    async def sealed(request: Request, body: dict[str, Any], run: Callable[[str, str], Any]) -> Response:
        """Run it for the laptop that holds this key, and seal the answer so that nobody on the way can change it."""
        if "cookie" in request.headers or request.headers.get("sec-fetch-site"):
            raise HTTPException(403, "This address is for the program on a laptop, not for a browser.")
        if not signin.enabled() and not _here(request):
            raise HTTPException(403, ELSEWHERE)
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        nonce = body.get("nonce")
        if kind != "Bearer" or not 40 <= len(key) <= 80 or not isinstance(nonce, str) or not 16 <= len(nonce) <= 80:
            raise HTTPException(401, "Netie does not know this laptop.")
        with _plain():
            got = run(request.headers.get("x-netie-laptop", ""), key)
            answer = await got if isinstance(got, Awaitable) else got
        text = json.dumps({**(answer or {}), "nonce": nonce}, ensure_ascii=True, separators=(",", ":"))
        return Response(json.dumps({"body": text, "mac": laptop_link.seal(key, text)}), media_type="application/json", headers={"cache-control": "no-store"})

    @router.post("/link/pair")
    async def pair(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        def run(_laptop: str, key: str) -> dict[str, Any]:
            if body.get("key") != key:
                raise LaptopError("Netie does not know this laptop.", 401)
            return laptops.pair(body)

        return await sealed(request, body, run)

    @router.post("/link/poll")
    async def poll(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        return await sealed(request, body, lambda one, key: laptops.poll(one, key, body, request.is_disconnected))

    @router.post("/link/tell")
    async def tell(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        return await sealed(request, body, lambda one, key: laptops.tell(one, key, body))

    @router.post("/link/take")
    async def take(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        return await sealed(request, body, lambda one, key: laptops.take(one, key, body))

    @router.post("/link/done")
    async def done(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        return await sealed(request, body, lambda one, key: laptops.done(one, key, body))

    @router.post("/link/bye")
    async def bye(request: Request, body: dict[str, Any] = Depends(_body)) -> Response:
        return await sealed(request, body, lambda one, key: laptops.bye(one, key))

    return router
