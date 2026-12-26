"""Check one by one: what waits for a person, each with its result, what it rests on, and what a yes will do.

There is no list of its own here. Home's list is the list (``Look.needs``); a thing on it has a ``ref`` such as ``card/ab12``
and ``one`` gives everything about it. ``more`` adds to that same list what waited on its own page only: suggestions in tables
and docs, changes to skills and to the plan, new instructions, a message to choose, a page to ship.

There is no way to approve here either. A look names the call that the thing has had all along (``yes``, ``no``), and the page
makes that call. It sends along which look it was (``SHOWN``: the ref and the seal), and ``refused`` stops the call when the
thing is not any more what was shown. So a yes can only be refused by this file, never given by it.

The seal is a hash of what the person saw: the sentence, the result, and what a yes and a no do. Details that only explain
(figures read again, steps) are not in it, or every reading of DMS would put the thing in front of the person again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from CortexOS.crew import check_proof, signin
from CortexOS.crew.netie_brain import Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

#: The header that says which look a press belongs to: ``<yes|no> <ref> <seal>``.
SHOWN = "x-crew-shown"
REF = re.compile(r"([a-z]{3,12})/([A-Za-z0-9_-]{1,64}(?:/[A-Za-z0-9_-]{1,64})?)")
CHANGED = "This changed while you looked at it, so nothing was done. Here is how it is now."
NOT_HERE = "This is not here any more."
MOST_TOGETHER = 50
WAITING, OVER = "waiting", "over"

Seen = dict[str, Any]


class Over(Exception):
    """It does not wait any more, with one sentence that says why."""

    def __init__(self, text: str = NOT_HERE) -> None:
        super().__init__(text)


@dataclass
class At:
    """Who looks, and what is read only when a look asks for it."""

    crew: CrewApp
    me: Person
    figures: Callable[[], Mapping[str, Any] | None] = lambda: None
    #: A person looks at it now, so what a press needs may be made (the key of a mail). Not when only the seal is asked for.
    looks: bool = False
    #: Whether the details are wanted. The seal does not need them.
    deep: bool = False
    _view: list[Any] = field(default_factory=list)

    def view(self) -> Mapping[str, Any] | None:
        """The figures of DMS, once for each look. None when they cannot be read, and that is then said."""
        if not self._view:
            try:
                self._view.append(self.figures())
            except Exception as exc:  # noqa: BLE001 - a look without figures is still a look
                log.info("check: no figures: %s", type(exc).__name__)
                self._view.append(None)
        got: Mapping[str, Any] | None = self._view[0]
        return got

    def job(self, space_id: str, **which: Any) -> dict[str, Any] | None:
        return check_proof.job(self.crew, space_id, self.me, self.view(), **which) if self.deep and space_id else None


@dataclass(frozen=True)
class Kind:
    look: Callable[[At, str], Seen]
    #: The route whose rights count: who may not read there gets nothing here.
    reads: str


KINDS: dict[str, Kind] = {}


def call(path: str, body: Mapping[str, Any] | None = None, method: str = "POST") -> dict[str, Any]:
    return {"method": method, "path": path, "body": dict(body or {})}


def name(who: Any) -> str:
    """A person or a helper, as somebody would say it."""
    said = str(who or "").removeprefix("helper:")
    return "You" if said in {"person", "me"} else said or "Somebody"


def some(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def clock(at: Any) -> str:
    """When it was, short and in the company's own time: ``14:02``, or ``22 December, 14:02``."""
    from CortexOS.crew import bots, day

    try:
        when = datetime.fromisoformat(str(at)).astimezone(bots.zone(bots.DEFAULT_TZ))
    except ValueError:
        return ""
    return f"{when:%H:%M}" if when.date() == day.today() else f"{when.day} {when:%B}, {when:%H:%M}"


def ended(by: Any, at: Any, what: str) -> Over:
    """``Ben said yes to this at 14:02.`` What is not known is left out."""
    when = clock(at)
    return Over(f"{name(by)} {what}{(' at ' if ',' not in when else ' on ') + when if when else ''}." if by else f"This was answered already{', ' + when if when else ''}.")


def seal(look: Mapping[str, Any]) -> str:
    """Stands for what was on the screen: the result and what each press does."""
    yes = look["yes"]
    if look["key"] and yes:  # the key of a mail is new for each look; what is sent has a seal of its own, and that counts
        yes = {**yes, "call": look["key"]}
    shown = [look["ref"], look["say"], look["result"], yes, look["no"], look["choices"], look["stop"], look["cannot"]]
    return hashlib.sha256(json.dumps(shown, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8", "replace")).hexdigest()[:32]


def made(say: str, result: list[dict[str, Any]], **more: Any) -> Seen:
    """One look. ``yes`` and ``no``: {text, will, call}, and a ``no`` may have a ``line``: the call when the person writes one with it, which goes
    where its body has an empty ``text``. ``alone``: why it never goes together with others. ``twice``: the key Y must be pressed twice.
    ``page``: the words of the press that opens its own page, when that is the other thing to do with it. ``team``: who did it, when it was not one."""
    out: Seen = {
        "say": say, "result": [r for r in result if r], "who": "", "at": "", "open": "", "yes": None, "no": None, "change": None, "choices": None, "alone": "", "stop": "", "cannot": "", "brief": "",
        "asked": None, "why": "", "beside": [], "numbers": [], "steps": [], "left": 0, "model": None, "changed": [], "files": [], "links": [], "unknown": [], "rests": True, "key": "", "twice": False, "step": None, "asks": [],
        "page": "", "team": [], "job": "",
    }  # fmt: skip
    unknown = set(more) - set(out)
    assert not unknown, unknown
    return {**out, **more}


def from_job(look: Seen, job: Mapping[str, Any] | None, *, missing: str = "Which job made this is not written down, so its steps are not here.") -> Seen:
    """What the job behind it wrote down, put beside what the thing itself knows."""
    if job is None:
        look["unknown"] = [*look["unknown"], missing]
        return look
    for key in ("asked", "steps", "left", "model", "files"):
        look[key] = look[key] or job[key]
    look["numbers"] = [*look["numbers"], *job["numbers"]]
    look["unknown"] = [*look["unknown"], *job["unknown"]]
    return look


def split(ref: Any) -> tuple[Kind, str, str]:
    found = REF.fullmatch(str(ref or ""))
    if not found or found[1] not in KINDS:
        raise Over
    return KINDS[found[1]], found[1], found[2]


def one(at: At, ref: str) -> Seen:
    """Everything about one thing for this person, or that it does not wait any more. Never whether somebody else has it."""
    try:
        kind, word, rest = split(ref)
        if not check_proof.may_read(at.me, kind.reads):
            raise Over
        look = {"ref": ref, "kind": word, **kind.look(at, rest)}
    except Over as over:
        return {"ref": str(ref)[:200], "state": OVER, "over": str(over)}
    except sqlite3.Error:
        log.exception("check: %s could not be read", str(ref)[:80])
        return {"ref": str(ref)[:200], "state": OVER, "over": "This could not be read just now. Open its own page.", "broke": True}
    if at.me.role == "viewer":
        look.update(cannot=look["cannot"] or "You can look here but not answer. Ask an owner if you need to.")
    if look["cannot"]:
        look.update(yes=None, no=None, change=None, choices=None)
    look["state"], look["seal"] = WAITING, seal(look)
    return look


def paths(look: Mapping[str, Any], answer: str) -> set[str]:
    """The calls that this look offers for a yes, or for a no."""
    if answer == "no":
        return {x["path"] for one in (look["no"], look["choices"]) if one for x in (one.get("call"), one.get("line")) if x}
    return {x["call"]["path"] for x in (look["yes"], look["choices"], look["change"]) if x and x.get("call")}


def refused(at: At, header: str, path: str) -> str:
    """Why a press may not go on, or nothing. ``path`` is the route it was sent to, without ``/crew``."""
    parts = header.split(" ")
    if len(parts) != 3 or parts[0] not in {"yes", "no"}:
        return "It is not clear what was shown, so nothing was done. Load the page again."
    look = one(at, parts[1])
    if look["state"] != WAITING:
        return look["over"]
    if look["cannot"]:
        return look["cannot"]
    if look["seal"] != parts[2]:
        return CHANGED
    return "" if path in paths(look, parts[0]) else "This press belongs to something else, so nothing was done. Load the page again."


def may(at: At, look: Mapping[str, Any]) -> bool:
    """Whether the role of this person lets the call through at all."""
    yes = look.get("yes")
    return not signin.enabled() or not yes or not yes.get("call") or signin.may(at.me.role, yes["call"]["method"], "/crew" + yes["call"]["path"])
