"""The other Netie apps of this install, for the one switcher that all of them show. Contract: ``docs/SUITE.md``.

``suite_list.py`` reads and checks the list and asks who answers. Here is what is Crew's own: the answer for the person who
asks, how many things wait for them here, the owner's page that writes the list, its line on Care, and what an answer of Netie asked DMS.

Who writes the file takes nothing away that this copy does not know: a line of a newer app stays as it was.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import re
import stat
import tempfile
import threading
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from CortexOS.crew import activity, bots, guest_demo, jobs, questions, signin, suite_list
from CortexOS.crew.jobs_board import NEEDS_YOU
from CortexOS.crew.netie_brain import ALONE, Person
from CortexOS.crew.outputs_routes import _customer_only
from CortexOS.crew.suite_list import App, Listed, ListError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

FILE_ENV = "CREW_SUITE_FILE"
HERE = "crew"
CHANGED = "The list was changed meanwhile."
CLOSED = "This list is kept by whoever set Netie up. It cannot be changed here."
SAYS = {
    "broken": "The list cannot be read, so only Crew is in the menu.",
    "big": "The list is too long to read, so only Crew is in the menu.",
    "closed": "The list may not be read here, so only Crew is in the menu.",
}
health = suite_list.Health()
_writing = threading.Lock()


def file_of(data_dir: Path) -> Path:
    """The one list of this machine. Other Netie apps read the same file, so it may stand outside the data folder."""
    named = os.environ.get(FILE_ENV, "").strip()
    return Path(named) if named else data_dir / "suite.json"


# -- what waits here for this person ------------------------------------------------------


def _questions(crew: CrewApp, who: Person) -> int:
    rooms = bots.BotStore(crew.store)

    def mine(row: dict[str, Any]) -> bool:
        space = crew.store.get_space(row["space_id"])
        return space is not None and not space["archived"] and rooms.room_of(row["space_id"]) in {"", "company", who.id} and not rooms.page_of(row["space_id"])

    return sum(mine(row) for row in questions.store_for(crew.settings.data_dir).waiting())


def _approvals(crew: CrewApp, who: Person) -> int:
    return sum(int(b["needs_you"]) for b in bots.BotStore(crew.store).bots())


def _jobs(crew: CrewApp, who: Person) -> int:
    """A job counts once, however many things in it wait. What its helpers ask is not counted again above."""
    engine = jobs.current()
    return int(engine.board.listing(who)["counts"].get(NEEDS_YOU, 0)) if engine else 0


#: What stands still until this person answers. Tasks and mail are on Home and not in here: a number in the switcher means that
#: somebody waits. Another part adds its own by name.
NEEDS: dict[str, Callable[[CrewApp, Person], int]] = {"questions": _questions, "approvals": _approvals, "jobs": _jobs}


def needs(crew: CrewApp) -> int | None:
    """None for somebody who could not answer: a viewer, or a person for whom the chats are closed."""
    here = signin.current()
    if here is not None and (here.role == signin.VIEWER or not here.money):
        return None
    who = Person(here.id, here.name, here.role) if here else Person(ALONE, ALONE)
    try:
        return sum(count(crew, who) for count in NEEDS.values())
    except Exception:  # noqa: BLE001 - a count that breaks leaves the menu as it is, without a number
        log.exception("what waits could not be counted")
        return None


# -- the way to DMS --------------------------------------------------------------------------

MOST_ASKED = 6


def asked(steps: Iterable[tuple[str, Mapping[str, Any]]], text: str) -> list[dict[str, str]]:
    """The questions behind the figures of one answer, for "Open in DMS" under it: what a step asked DMS in words, and what DMS
    asks itself for a figure that a step read by its id or that the words name with a mark.

    Only what was really asked. The list of all figures does not say which of them the answer used, so it gives none, and a
    figure whose question is not at hand is left out."""
    from CortexOS.crew import company_app, links_text

    space = os.environ.get(company_app.SPACE_ENV, "").strip()
    own, wanted = [], []
    for tool, args in steps:
        if tool == "ask_business":
            own.append(str(args.get("question") or "").strip())
        elif tool == company_app.FIGURES:
            wanted += re.split(r"[,\s]+", str(args.get("figure") or "").strip())
    if "figure" in text:  # most answers name none, and a long chat is read again and again
        wanted += [ref.partition("/")[2] for ref in links_text.refs_in(text) if ref.startswith("figures/")]
    tiles = {t.get("id"): t for t in company_app.held(space).get("tiles") or []} if any(wanted) else {}
    named = [(str(t.get("title") or ""), str(t.get("question") or "").strip()) for w in wanted if (t := tiles.get(w))]
    found = {q: name for name, q in [*named, *((q, q) for q in own)] if q}
    return [{"name": name, "question": q, "space": space} for q, name in list(found.items())[:MOST_ASKED]]


# -- the list ------------------------------------------------------------------------------


def _own(request: Request) -> App:
    """Crew itself, when the list does not name it: where this person sees it now."""
    name, about = suite_list.IDS[HERE]
    return App(HERE, name, f"{request.base_url}app", about, viewers=True)


def _with_here(got: Listed, request: Request) -> list[App]:
    apps = list(got.apps)
    return apps if any(a.id == HERE for a in apps) else [_own(request), *apps]


def _look(apps: Iterable[App]) -> dict[str, bool | None]:
    """Who of the others answers."""
    apps = list(apps)
    return health.look([a for a in apps if a.id != HERE], here=next((a for a in apps if a.id == HERE), None))


def _may_change(path: Path) -> bool:
    real = Path(os.path.realpath(path))
    return os.access(real, os.W_OK) if real.exists() else os.access(real.parent, os.W_OK)


def _write(path: Path, whole: dict[str, Any]) -> None:
    """All of it or nothing. A file that is mounted by itself cannot be replaced, so that one is written in place."""
    real = Path(os.path.realpath(path))  # a link stays a link
    text = json.dumps(whole, indent=2) + "\n"
    try:
        mode = stat.S_IMODE(real.stat().st_mode)
    except FileNotFoundError:
        mode = 0o644 if os.environ.get(FILE_ENV, "").strip() else 0o600  # set, it is there for the other apps too
    temp = ""
    try:
        fd, temp = tempfile.mkstemp(dir=real.parent, prefix="suite-")
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(temp, mode)
        os.replace(temp, real)
    except OSError as exc:
        if temp:
            Path(temp).unlink(missing_ok=True)
        if exc.errno not in {errno.EBUSY, errno.EACCES, errno.EPERM, errno.EXDEV, errno.EROFS}:
            raise
        with open(real, "r+" if real.exists() else "w", encoding="utf-8") as out:
            out.write(text)
            out.truncate()


def change(path: Path, seen: str, lines: list[dict[str, Any]], drop: list[int]) -> Listed:
    """The lines an owner wants, checked, in the file. What this copy does not know stays, unless it is in ``drop``."""
    with _writing:
        now = suite_list.read(path)
        if now.seen != seen:
            raise HTTPException(409, CHANGED)
        if now.state == "closed" or not _may_change(path):
            raise HTTPException(403, CLOSED)
        wanted: list[dict[str, Any]] = []
        for line in lines:
            app = suite_list.clean_app(line)
            if any(w["id"] == app.id for w in wanted):
                raise ListError(f"{suite_list.IDS[app.id][0]} is in the list already.")
            was = next((dict(raw) for raw in now.lines if isinstance(raw, dict) and raw.get("id") == app.id), {})
            checked = {"id": app.id, "name": app.name, "url": app.url, "about": app.about, "viewers": app.viewers}
            there = suite_list.clean_health(line.get("health"))
            was.pop("health", None)
            wanted.append({**was, **checked, **({"health": there} if there else {})})
        wrong = {x.line for x in now.left_out if not x.kept}
        kept = [raw for n, raw in enumerate(now.lines, 1) if n in wrong and n not in drop and not (isinstance(raw, dict) and raw.get("id") in [w["id"] for w in wanted])]
        rest = [raw for n, raw in enumerate(now.lines, 1) if n > suite_list.MOST_LINES]
        real = Path(os.path.realpath(path))
        if now.state in {"broken", "big"} and os.access(real.parent, os.W_OK):  # nobody knows what was in it, so it is not thrown away
            os.replace(real, real.with_name(real.name + ".before"))
        _write(path, {**now.whole, "apps": [*wanted, *kept, *rest]})
        return suite_list.read(path)


def care_line(data_dir: Path) -> dict[str, str]:
    """For Care. Every word is from here or from ``suite_list``: nothing that stands in the file."""

    def said(state: str, say: str, do: str = "") -> dict[str, str]:
        return {"state": state, "say": say, "do": do}

    got, page = suite_list.read(file_of(data_dir)), "Open Netie apps in the menu at the top left."
    if got.state in SAYS:
        return said("warn", SAYS[got.state], page)
    if got.left_out:
        first, more = got.left_out[0], len(got.left_out) - 1
        name = suite_list.IDS[first.id][0] if first.id else f"Line {first.line}"
        return said("warn", f"{name}: {first.why}{f' And {more} more.' if more else ''}", page)
    others = [a for a in got.apps if a.id != HERE]
    if not others:
        return said("off", "No other Netie app is in the menu.", page)
    up = _look(got.apps)
    if down := [a for a in others if up[a.id] is False]:
        names = ", ".join(suite_list.IDS[a.id][0] for a in down)
        return said("warn", f"{names} {'does' if len(down) == 1 else 'do'} not answer.", "Ask whoever looks after it to start it.")
    return said("ok", f"{len(others)} other Netie app{'s' if len(others) > 1 else ''} in the menu.")


# -- routes --------------------------------------------------------------------------------


class LineIn(BaseModel):
    id: str = Field(max_length=20)
    url: str = Field(default="", max_length=2000)
    name: str = Field(default="", max_length=400)
    about: str = Field(default="", max_length=400)
    health: str = Field(default="", max_length=2000)
    viewers: bool = False


class ListIn(BaseModel):
    seen: str = Field(default="", max_length=64)
    apps: list[LineIn] = Field(max_length=suite_list.MOST_LINES)
    drop: list[int] = Field(default_factory=list, max_length=suite_list.MOST_LINES)


class TryIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    health: str = Field(default="", max_length=2000)


def _role() -> str:
    here = signin.current()
    return here.role if here else "" if signin.enabled() else signin.OWNER


def _owner_only() -> None:
    if _role() != signin.OWNER:
        raise HTTPException(403, "Only an owner can do this.")


def build_suite_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/suite", dependencies=[Depends(_customer_only)])
    path = file_of(crew.settings.data_dir)

    @router.get("")
    def listing(request: Request) -> dict[str, Any]:
        role = _role()
        got = Listed() if guest_demo.is_guest(signin.current()) else suite_list.read(path)  # no address of this company is for a guest of the public demo
        apps = [a for a in _with_here(got, request) if a.id == HERE or a.viewers or role != signin.VIEWER]
        up = _look(apps)
        return {
            "here": HERE,
            "apps": suite_list.public(apps, up, here=HERE, needs={HERE: needs(crew)}, viewer=role == signin.VIEWER),
            "can": {"change": role == signin.OWNER},
        }

    def page(request: Request, got: Listed) -> dict[str, Any]:
        apps = _with_here(got, request)
        up = _look(apps)
        return {
            "here": HERE,
            "state": got.state,
            "say": SAYS.get(got.state, ""),
            "seen": got.seen,
            "can": {"change": got.state != "closed" and _may_change(path)},
            # The browser knows better than this server how Crew is reached, so an address that nobody wrote is left to it.
            "apps": [{"id": a.id, "name": a.name, "url": a.url if a in got.apps else "", "about": a.about, "health": a.health, "viewers": a.viewers, "up": True if a.id == HERE else up[a.id]} for a in apps],
            "left_out": [{"line": x.line, "id": x.id, "name": suite_list.IDS[x.id][0] if x.id else f"Line {x.line}", "why": x.why, "kept": x.kept} for x in got.left_out],
            "free": [{"id": key, "name": name, "about": about} for key, (name, about) in suite_list.IDS.items() if not any(a.id == key for a in apps)],
        }

    @router.get("/setup", dependencies=[Depends(_owner_only)])
    def setup(request: Request) -> dict[str, Any]:
        return page(request, suite_list.read(path))

    @router.put("/setup", dependencies=[Depends(_owner_only)])
    def keep(body: ListIn, request: Request) -> dict[str, Any]:
        try:
            got = change(path, body.seen, [line.model_dump() for line in body.apps], body.drop)
        except ListError as exc:
            raise HTTPException(422, str(exc)) from None
        except OSError:
            log.exception("the list of Netie apps could not be written")
            raise HTTPException(503, "The list could not be written. Nothing was changed.") from None
        activity.record("person", "changed the Netie apps", ", ".join(suite_list.IDS[a.id][0] for a in got.apps) or "none", "ok", {"apps": len(got.apps)})
        return page(request, got)

    @router.post("/try", dependencies=[Depends(_owner_only)])
    def try_it(body: TryIn, request: Request) -> dict[str, Any]:
        """Asked now, because a person pressed. What comes back is one word of ours, never one of the answer."""
        try:
            url, there = suite_list.clean_url(body.url), suite_list.clean_health(body.health)
        except ListError as exc:
            raise HTTPException(422, str(exc)) from None
        mine = next(a for a in _with_here(suite_list.read(path), request) if a.id == HERE)
        if not suite_list.asked_at(App("", "", url, "", there), mine):
            return {"up": None, "say": "It is on the computer of whoever opens it, so it was not asked."}
        opens, runs = health.now(url), health.now(there) if there else None
        if opens is None and runs is None:
            say = "It is not on this machine or a private network, so it was not asked."
        elif opens is False and runs:
            say = "It runs, but nothing answers at its address."
        elif opens is False and suite_list.by_own_name(App("", "", url, "", there), mine):
            return {"up": None, "say": "The server gets no answer at this name. That can be so for the server only: open it to see, or give a health address."}
        elif opens is False or runs is False:
            say = "It does not answer."
        else:
            say = "It answers."
        return {"up": False if opens is False or runs is False else True if opens or runs else None, "say": say}

    return router
