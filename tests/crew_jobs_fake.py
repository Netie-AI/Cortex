"""The real Crew server with made-up jobs that move by themselves: to look at the Jobs pages, and to test them, without the engine.

    python -m tests.crew_jobs_fake --port 18960 [--speed 2] [--many 200] [--empty] [--personal] [--people] [--still]

Only ``/crew/jobs`` is made up, and ``/crew/suite`` so that a way back can be shown. Sign-in, helpers, files, previews, questions and
approvals are the server's own: a question here is a real one, answered by the route that is always there. The shapes are those of
docs/JOBS.md, field for field. ``wrong(job)`` says what does not fit, and a test holds the names against the contract itself.

``still`` stops the clock: a test then moves it with ``jobs.run(seconds)``, so nothing depends on how fast this computer is.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import io
import json
import os
import re
import tempfile
import threading
import time
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse

STATES = ("planning", "plan", "waiting", "working", "checking", "needs_you", "ready", "done", "stopped", "failed")
JOB = {"id", "title", "goal", "mode", "state", "room", "chat", "private", "seal", "now", "why", "by", "lead", "made_at", "started_at", "ended_at", "changed_at", "steps", "progress", "asks", "given", "result", "can", "cost", "kind", "open"}
STEP = {"key", "title", "brief", "out", "needs", "wave", "who", "state", "now", "why", "started_at", "ended_at", "files", "picked", "tries", "did", "did_total", "notes"}
NOT_ON_A_CARD = {"did", "brief", "tries", "notes"}
TRY = {"n", "who", "state", "words", "files", "check", "started_at", "ended_at"}
CHECK = {"state", "by", "looked", "reasons", "at"}
FILE = {"name", "kind", "size", "picture"}  # and one of path, url
NOTE = {"id", "file", "where", "text", "by", "at", "done"}
CAN = {"edit", "start", "stop", "notes", "accept"}
MOST_STEPS, AT_ONCE = 6, 5
Who = dict[str, Any]
Row = dict[str, Any]


def iso(ago: float = 0) -> str:
    """``ago`` in minutes."""
    return (datetime.now(timezone.utc) - timedelta(minutes=ago)).isoformat(timespec="seconds")


def wrong(job: Row, *, card: bool = False) -> list[str]:
    """What does not fit the contract, in words. Empty when it does."""
    out: list[str] = []

    def names(where: str, got: Any, want: set[str], maybe: Iterable[str] = ()) -> bool:
        if not isinstance(got, dict):
            out.append(f"{where} is {got!r}")
            return False
        if (have := set(got) - set(maybe)) != want:
            out.append(f"{where}: missing {sorted(want - have)}, not in the contract {sorted(have - want)}")
        return True

    def files(where: str, got: list[Any]) -> None:
        for f in got:
            if names(where, f, FILE, ("path", "url")) and ("path" in f) == ("url" in f):
                out.append(f"{where} {f['name']}: one of path and url")

    def check(where: str, got: Any) -> None:
        if got is not None and names(where, got, CHECK) and (got["state"] not in {"passed", "sent_back", "unsure"} or not isinstance(got["reasons"], list)):
            out.append(f"{where}: {got}")

    names("job", job, JOB)
    names("can", job["can"], CAN)
    names("progress", job["progress"], {"done", "all"})
    names("lead", job["lead"], {"id", "name", "face"})
    names("by", job["by"], {"id", "name"})
    names("cost", job["cost"], {"tokens", "seconds"})
    files("a file that came with it", job["given"])
    if job["state"] not in STATES or job["mode"] not in {"team", "race"} or job["kind"] not in {"job", "campaign", "video", "team"}:
        out.append(f"{job['state']}, {job['mode']}, {job['kind']}")
    for s in job["steps"]:
        names(f"step {s.get('key')}", s, STEP - NOT_ON_A_CARD if card else STEP)
        names("who", s["who"], {"id", "name", "face"})
        files("a file of a step", s["files"])
        if s["state"] not in STATES or not set(s["needs"]) <= {x["key"] for x in job["steps"]}:
            out.append(f"step {s['key']}: {s['state']}, needs {s['needs']}")
        for t in s.get("tries", []):
            names("a try", t, TRY)
            files("a file of a try", t["files"])
            check("a check of a try", t["check"])
        for d in s.get("did", []):
            names("did", d, {"at", "text", "bad"})
        for n in s.get("notes", []):
            names("a note", n, NOTE)
    for a in job["asks"]:
        if names("an ask", a, {"kind", "step", "card"}) and a["kind"] not in {"question", "approval"}:
            out.append(a["kind"])
    if job["result"] is not None and names("result", job["result"], {"words", "files", "check"}):
        files("a file of the result", job["result"]["files"])
        check("the check of the result", job["result"]["check"])
    return out


def _refused(*reasons: str) -> HTTPException:
    """A plan that breaks a rule, as the engine says it: all in one, and one by one."""
    return HTTPException(422, {"message": " ".join(reasons), "reasons": list(reasons)})


def waves(steps: list[Row]) -> None:
    """The wave of each step from what it needs, 0 for those that begin at once. A loop is refused."""
    left: dict[str, set[str]] = {s["key"]: set(s["needs"]) for s in steps}
    done: set[str] = set()
    n = 0
    while left:
        now = [k for k, needs in left.items() if needs <= done]
        if not now:
            raise _refused(f"These steps wait for each other in a circle: {', '.join(s['title'] for s in steps if s['key'] in left)}.")
        for s in steps:
            if s["key"] in now:
                s["wave"] = n
        done |= set(now)
        n += 1
        for k in now:
            del left[k]
    steps.sort(key=lambda s: s["wave"])


# -- real files behind the made-up jobs ---------------------------------------------------


class Shelf:
    """The room of one job: files a person can open, and those the company made."""

    def __init__(self, crew: Any, room: str) -> None:
        from CortexOS.crew.workspace import workspace_for

        self.room, self.ws = room, workspace_for(crew.settings.data_dir, room)

    def text(self, path: str, words: str) -> Row:
        return self.raw(path, words.encode())

    def raw(self, path: str, data: bytes) -> Row:
        at = self.ws.resolve(path)
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(data)
        return {"name": path.rsplit("/", 1)[-1], "kind": path.rsplit(".", 1)[-1], "size": len(data), "path": path, "picture": ""}

    def chart(self, path: str) -> Row:
        return self.raw(path, _picture("Sales by month", [], [18.2, 21.4, 30.0], "PNG"))

    def slides(self, title: str, pages: list[tuple[str, list[str], list[float]]]) -> Row:
        """A deck in the company's files. Its pictures are drawn here, where the deck maker would draw them."""
        from CortexOS.crew import outputs

        pack = io.BytesIO()
        with zipfile.ZipFile(pack, "w") as z:
            for n, (head, lines, _) in enumerate(pages, 1):
                z.writestr(f"ppt/slides/slide{n}.xml", "".join(f"<a:p><a:r><a:t>{escape(t)}</a:t></a:r></a:p>" for t in (head, *lines)))
        service = outputs.current()
        got = service._keep("pptx", title, pack.getvalue(), "helper:Designer", self.room)
        service._put(service.root / f"{got['id']}.spec.json", json.dumps({"slides": [{"title": p[0]} for p in pages]}).encode())
        for n, (head, lines, bars) in enumerate(pages):
            service._put(service.root / (f"{got['id']}.jpg" if n == 0 else f"{got['id']}-{n}.jpg"), _picture(head, lines, bars, "JPEG"))
        return {"name": got["name"], "kind": "pptx", "size": got["size"], "url": got["url"], "picture": f"{got['url']}/picture"}


def _picture(title: str, lines: list[str], bars: list[float], kind: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("RGB", (1280, 720), "#ffffff")
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, 14, 720), fill="#0d6b5c")
    draw.text((84, 74), title, font=ImageFont.load_default(54), fill="#10201c")
    for n, line in enumerate(lines):
        draw.text((84, 190 + n * 62), line, font=ImageFont.load_default(32), fill="#3c4a46")
    if bars:
        top, wide = max(bars), min(180, 1080 // len(bars) - 40)
        for n, v in enumerate(bars):
            x, tall = 84 + n * (wide + 40), int(v / top * (300 if lines else 420))
            draw.rectangle((x, 640 - tall, x + wide, 640), fill="#0d6b5c" if n == len(bars) - 1 else "#a9c9c0")
            draw.text((x, 652), f"{v:g}", font=ImageFont.load_default(26), fill="#3c4a46")
    out = io.BytesIO()
    page.save(out, kind)
    return out.getvalue()


SALES = "month,tiles,grout,total\nSeptember,17100,1100,18200\nOctober,19600,1800,21400\nNovember,26900,3100,30000\n"
SHORT = "product,on hand,reorder at,short\nTiles 60x60,140,200,60\nSpacers 3 mm,12,50,38\nGrout grey,31,40,9\n"
LATE = "customer,invoice,amount,days late\nHarbour Lane,INV-204,4200.00,31\nSunrise Clinic,INV-198,1850.50,12\n"
SUMMARY = """# November on one page

Sales reached **RM 30,000**, the best month this year. That is 40% more than October.

## What to do now

- Order 60 tiles, 38 bags of spacers and 9 bags of grout. All three are under their level.
- Harbour Lane and Sunrise Clinic pay late, RM 6,050.50 together. Two polite reminders are ready in reminders.md.
- Keep the Saturday opening. A third of the new sales came on that day.

| Month | Total | Change |
|---|---|---|
| September | 18,200 | |
| October | 21,400 | 17.6% |
| November | 30,000 | 40.2% |

Nothing was sent and nothing was ordered.
"""
REMINDERS = "# Reminders\n\nHello Mei Ling,\n\nInvoice INV-204 over RM 4,200.00 was due on 24 November. Could you tell us when to expect it?\n\nHello Dr Tan,\n\nInvoice INV-198 over RM 1,850.50 was due on 13 December. Could you look at it this week?\n"
SLOGANS = (
    "Floors that stay. Prices that do too.\n\nShort, and it says what people ask first: will it last, and what does it cost.",
    "Walk in with a room. Walk out with a floor.\n\nIt names what happens in the shop, and it works in Malay and in Chinese too.",
    "Tiles by people who lay them.\n\nTrue, and nobody else in the street can say it.",
)


def price_list(n: int = 212) -> str:
    kinds = ("Floor tile", "Wall tile", "Mosaic", "Skirting", "Grout", "Spacer", "Sealer")
    rows = (f"T-{i:03d},{kinds[i % 7]} {chr(65 + i % 26)}{i % 9},{30 + i % 4 * 15}x{30 + i % 3 * 15},{12 + i * 7 % 90}.50,{13 + i * 7 % 90}.20" for i in range(1, n + 1))
    return "\n".join(["code,product,size,price 2026,price 2027", *rows, ""])


# -- the jobs ---------------------------------------------------------------------------


class Jobs:
    """What the engine keeps in jobs.db, kept in memory, with a clock that moves it."""

    def __init__(self, crew: Any, *, speed: float = 1.0, still: bool = False) -> None:
        self.crew, self.speed, self.lock = crew, speed, threading.RLock()
        self.rows: dict[str, Row] = {}
        self.bells: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, str]], str]] = set()
        self.shift, self.over, self.asked = 0.0, threading.Event(), 0
        self.people: dict[str, Who] = {}
        self.calls: list[tuple[str, str, Any]] = []  # what the page sent, for the tests
        self.suite: list[Row] = [dict(a) for a in SUITE]
        self.made = SimpleNamespace()
        self.thread = None if still else threading.Thread(target=self._go, daemon=True)

    # -- helpers

    def hire(self, names: Iterable[tuple[str, str]]) -> None:
        """Real helpers of this server, so that a name here is a name everywhere."""
        from CortexOS.crew.bots import BotStore
        from CortexOS.crew.characters import Faces

        self.book = BotStore(self.crew.store)
        if not self.book.rooms("company"):
            self.book.make_room("Netie", "company")  # the first one is where Netie talks: before the rooms of the jobs
        for name, job in names:
            one = self.crew.store.create_space(name)
            self.crew.runtime.ensure_manager(one["id"])
            self.book.set_job(one["id"], job)
            self.people[name] = {"id": one["id"], "name": name, "face": None}
        faces = Faces(self.crew.store).of(w["id"] for w in self.people.values())
        for w in self.people.values():
            w["face"] = faces[w["id"]]

    def shelf(self, title: str, whose: str = "company") -> Shelf:
        """A room of its own for one job. It is no helper, so it stands in no list of helpers, and ``PrivateGuard`` lets
        only those in who may see the job: everybody for "company", else the one person."""
        return Shelf(self.crew, self.book.make_room(title[:60], whose))

    def who(self, said: Any) -> Who:
        """A helper by its id, its name, or the whole shape sent back. A new name is a helper made for this job."""
        name = said.get("name") if isinstance(said, dict) else said
        key = said.get("id") if isinstance(said, dict) else said
        found = next((w for w in self.people.values() if key and w["id"] == key), None) or self.people.get(str(name or ""))
        return dict(found) if found else {"id": "", "name": str(name or "Helper")[:40], "face": None}

    # -- making one

    def add(self, title: str, state: str, steps: list[Row], room: str = "", *, ago: float = 10, goal: str = "", **more: Any) -> Row:
        """A job as it stands ``ago`` minutes after it was made. ``steps`` from ``step()``, ``room`` from ``shelf()``."""
        job_id = more.pop("id", "") or uuid.uuid4().hex[:12]
        waves(steps)
        started = state not in {"planning", "plan"}
        over = state in {"ready", "done", "stopped", "failed"}
        job = {
            "id": job_id, "title": title, "goal": goal or title, "mode": "team", "state": state, "room": room or self.shelf(title, more.get("_mine") or "company").room, "chat": "", "private": False, "seal": uuid.uuid4().hex[:8], "now": "", "why": "",
            "by": {"id": "person", "name": "person"}, "lead": {"id": "netie", "name": "Netie", "face": None}, "made_at": iso(ago), "started_at": iso(ago - 1) if started else None, "ended_at": iso(ago * .1) if over else None, "changed_at": iso(ago * .1),
            "steps": steps, "progress": {}, "asks": [], "given": [], "result": None, "can": {}, "cost": {"tokens": 0, "seconds": 0}, "kind": "job", "open": f"jobs/{job_id}",
            "_words": "", "_at": None, "_mine": "", "_ask": None, "_planned": None, **more,
        }  # fmt: skip
        self.rows[job_id] = job
        for s in steps:
            for f in ("started_at", "ended_at"):
                if isinstance(s[f], (int, float)):
                    s[f] = iso(s[f])
        self._settle(job, quiet=True)
        return job

    def step(self, key: str, title: str, who: str, out: str, brief: str, *, needs: Iterable[str] = (), state: str = "waiting", beats: Iterable[Any] = (), files: Iterable[Row] = (), words: str = "",
             looked: str = "", back: str = "", unsure: Iterable[str] = (), at: tuple[float | None, float | None] = (None, None), did: int | None = None, race: Iterable[tuple[str, Row, str]] = (), why: str = "", **more: Any) -> Row:  # fmt: skip
        """``back``: why the checker sent the first try back. ``unsure``: why it cannot say. ``race``: who, file and words of each try."""
        made, said, odd, tries = list(files), list(beats), list(unsure), list(race)
        s: Row = {
            "key": key, "title": title, "brief": brief, "out": out, "needs": list(needs), "wave": 0, "who": self.who(who), "state": state, "now": "", "why": why, "started_at": at[0], "ended_at": at[1],
            "files": [], "picked": None, "tries": [], "did": [], "did_total": 0, "notes": [],
            "_beats": said, "_beat": 0, "_files": made, "_words": words, "_looked": looked or f"{len(made) or 1} {'file' if len(made) < 2 else 'files'}", "_back": back, "_unsure": odd, "_race": tries, "_ask": None, "_at": None, **more,
        }  # fmt: skip
        begun = at[0] if isinstance(at[0], (int, float)) else 5.0
        if state not in {"working", "checking", "done", "needs_you", "failed", "stopped"}:
            return s
        n = len(said) if did is None else did
        s["did"] = [{"at": iso(max(0, begun - i * .6)), "text": b, "bad": False} for i, b in enumerate(said[:n])]
        s["did_total"], s["_beat"] = len(s["did"]), n
        s["now"] = said[min(n, len(said) - 1)] if state == "working" and said else ""
        if tries:
            s["tries"] = [self._try(i, w, [f], t, "passed" if state != "working" else "", begun) for i, (w, f, t) in enumerate(tries, 1)]
            if state == "done":
                s.update(picked=2, files=s["tries"][1]["files"], who=s["tries"][1]["who"], why=PICKED)
            return s
        if back:
            s["tries"].append(self._try(1, who, made[:1], words, "sent_back", begun, [back]))
            s["_back"] = ""  # it was sent back already
        last = {"done": "passed", "needs_you": "unsure" if odd else ""}.get(state, "")
        s["tries"].append(self._try(len(s["tries"]) + 1, who, made if last or state == "checking" else [], words if last else "", last, begun * .5, odd, s["_looked"]))
        if state in {"done", "checking"} or odd:
            s["files"] = made
        s["picked"] = len(s["tries"]) if state == "done" else None
        return s

    def _try(self, n: int, who: Any, files: Iterable[Row], words: str, check: str, ago: float, reasons: Iterable[str] = (), looked: str = "1 file") -> Row:
        return {
            "n": n, "who": self.who(who), "state": "done" if check else "working", "words": words, "files": list(files), "started_at": iso(ago), "ended_at": iso(ago * .4) if check else None,
            "check": {"state": check, "by": self.who("Checker"), "looked": looked, "reasons": list(reasons), "at": iso(ago * .3)} if check else None,
        }  # fmt: skip

    def result(self, job: Row, words: str, files: list[Row], looked: str = "", state: str = "passed", reasons: Iterable[str] = ()) -> None:
        job["result"] = {"words": words, "files": files, "check": {"state": state, "by": self.who("Checker"), "looked": looked, "reasons": list(reasons), "at": iso(1)} if looked else None}

    def ask(self, job: Row, key: str, question: str, options: list[tuple[str, str]], other: bool = True) -> None:
        """A real question of a real helper."""
        from CortexOS.crew import questions

        s = self._step(job, key)
        room = s["who"]["id"]
        row = questions.store_for(self.crew.settings.data_dir).ask(room, s["who"]["name"], {"question": question, "options": [{"label": a, "hint": b} for a, b in options], "other": other})
        s.update(state="needs_you", _ask=("question", row["id"]))

    def approve(self, job: Row, key: str, tool: str, args: Row) -> None:
        """A real approval. ``key`` "" is about the whole job, such as the token limit."""
        at = self._step(job, key) if key else job
        room = at["who"]["id"] if key else self.people["Office Manager"]["id"]
        lead = self.crew.runtime.ensure_manager(room)
        at["_ask"] = ("approval", self.crew.store.create_confirm(room, run_id=None, agent_id=lead["id"], tool=tool, args=args)["id"])
        if key:
            at["state"] = "needs_you"

    # -- how it stands

    @staticmethod
    def _step(job: Row, key: str) -> Row:
        found = next((s for s in job["steps"] if s["key"] == key), None)
        if found is None:
            raise HTTPException(404, "There is no step with that name.")
        return found

    def _open(self, ask: tuple[str, str], who: str) -> Row | None:
        """The card of a question or an approval that still waits. Nothing once it was answered."""
        from CortexOS.crew import questions, team_room

        kind, row_id = ask
        if kind == "question":
            row = questions.store_for(self.crew.settings.data_dir).get(row_id)
            return row if row["state"] == "open" else None
        got = self.crew.store.get_confirm(row_id)
        return team_room.ask_view(got, who) if got and got["status"] == "pending" else None

    def _asks(self, job: Row) -> list[Row]:
        """What is still open. A step whose question was answered goes on."""
        out = []
        if job["_ask"]:
            if card := self._open(job["_ask"], job["lead"]["name"]):
                out.append({"kind": job["_ask"][0], "step": "", "card": card})
            else:
                job["_ask"] = None
        for s in job["steps"]:
            if not s["_ask"]:
                continue
            if card := self._open(s["_ask"], s["who"]["name"]):
                out.append({"kind": s["_ask"][0], "step": s["key"], "card": card})
                continue
            s.update(_ask=None, state="working", _at=self.clock() + self.wait(2))
            s["now"] = s["_beats"][min(s["_beat"], len(s["_beats"]) - 1)] if s["_beats"] else "Goes on with your answer"
        return out

    def _settle(self, job: Row, *, quiet: bool = False) -> None:
        """The state of the job from the state of its steps, as the engine would say it."""

        def face() -> str:
            return json.dumps({k: v for k, v in job.items() if k != "changed_at"}, default=str)

        steps, was = job["steps"], face()
        job["asks"] = self._asks(job)
        if job["state"] in {"waiting", "working", "checking", "needs_you"}:
            have = {s["state"] for s in steps}
            unsure = job["result"] and job["result"]["check"] and job["result"]["check"]["state"] == "unsure"
            job["state"] = "needs_you" if job["_ask"] or unsure else next((x for x in ("needs_you", "failed", "working", "checking") if x in have), "ready" if have == {"done"} else "working")
            if job["state"] in {"ready", "failed"}:
                job["ended_at"] = iso()
            if job["state"] == "ready":
                last = [s for s in steps if s["wave"] == max(x["wave"] for x in steps)]
                self.result(job, job["_words"] or last[-1]["tries"][-1]["words"], [f for s in last for f in s["files"]], last[-1]["_looked"])
        live = next((s for s in steps if s["state"] == "working"), None) or next((s for s in steps if s["state"] == "checking"), None)
        if live is None or job["state"] not in {"working", "checking", "needs_you"}:
            job["now"] = ""
        elif live["state"] == "working":
            job["now"] = f"{live['who']['name']} is {live['now'][:1].lower()}{live['now'][1:]}" if live["now"] else f"{live['who']['name']} begins"
        else:
            job["now"] = f"Checker reads {live['title']}"
        stuck = next((s for s in steps if s["state"] in {"needs_you", "failed"}), None)
        if job["state"] in {"needs_you", "failed"}:
            said = (stuck["why"] or (stuck["_unsure"] or [""])[0]) if stuck else (job["result"]["check"]["reasons"] or [""])[0] if job["result"] else ""
            job["why"] = f"{stuck['title']}: {said}" if stuck and said and len(steps) > 1 else said
        job["progress"] = {"done": sum(s["state"] == "done" for s in steps), "all": len(steps)}
        if face() != was and not quiet:
            job["changed_at"] = iso()
            self.ring(job)

    def ring(self, job: Row) -> None:
        for one in list(self.bells):
            loop, bell, person = one
            if job["private"] and person != job["_mine"]:
                continue
            try:
                loop.call_soon_threadsafe(bell.put_nowait, {"id": job["id"], "state": job["state"]})
            except RuntimeError:
                self.bells.discard(one)

    def view(self, job: Row, me: Any, *, card: bool = False) -> Row:
        may, state, result = me.role != "viewer", job["state"], job["result"]
        busy = state in {"planning", "plan", "working", "checking", "needs_you"}
        rest = state in {"ready", "done", "stopped", "failed"} or (state == "needs_you" and not any(s["state"] in {"working", "checking"} for s in job["steps"]) and not job["asks"])
        can = {"edit": state == "plan", "start": state in {"plan", "stopped"}, "stop": busy, "notes": rest and any(s["files"] for s in job["steps"]), "accept": state == "ready" or (state == "needs_you" and bool(result))}
        out = {k: copy.deepcopy(v) for k, v in job.items() if not k.startswith("_")}
        out["can"] = {k: bool(may and v and job["kind"] == "job") for k, v in can.items()}
        out["steps"] = [{k: v for k, v in s.items() if not k.startswith("_") and not (card and k in NOT_ON_A_CARD)} for s in out["steps"]]
        begun = [s for s in job["steps"] if s["started_at"]]
        out["cost"] = {"tokens": 1800 * sum(s["did_total"] for s in job["steps"]), "seconds": sum(int((_when(s["ended_at"]) - _when(s["started_at"])).total_seconds()) for s in begun)}
        return out

    # -- the clock

    def clock(self) -> float:
        return time.monotonic() + self.shift

    def wait(self, seconds: float) -> float:
        return seconds / self.speed

    def _go(self) -> None:
        while not self.over.wait(.2):
            self.turn()

    def run(self, seconds: float) -> None:
        """With a clock that stands still: let this much time pass."""
        for _ in range(int(seconds * 2)):
            self.shift += .5
            self.turn()

    def turn(self) -> None:
        with self.lock:
            now = self.clock()
            for job in list(self.rows.values()):
                if job["state"] == "planning" and job["_at"] and now >= job["_at"]:
                    job["_planned"](job)
                    waves(job["steps"])
                    job.update(state="plan", seal=uuid.uuid4().hex[:8], _at=None, changed_at=iso())
                    self._settle(job, quiet=True)
                    self.ring(job)
                elif job["state"] in {"working", "checking", "needs_you"} and job["kind"] == "job" and not job["_ask"]:
                    self._work(job, now)
                    self._settle(job)

    def _work(self, job: Row, now: float) -> None:
        steps = {s["key"]: s for s in job["steps"]}
        for s in job["steps"]:
            if s["state"] == "waiting" and all(steps[k]["state"] == "done" for k in s["needs"]) and sum(x["state"] == "working" for x in job["steps"]) < AT_ONCE:
                s.update(state="working", started_at=iso(), ended_at=None, _beat=0, _at=now)
                if s["_race"]:
                    s["tries"] = [self._try(i, w, [], "", "", 0) for i, (w, _f, _t) in enumerate(s["_race"], 1)]
                else:
                    s["tries"].append(self._try(len(s["tries"]) + 1, s["who"], [], "", "", 0))
            if s["_at"] is None or now < s["_at"]:
                continue
            if s["state"] == "working":
                self._beat(job, s, now)
            elif s["state"] == "checking":
                self._check(s, now)

    def _beat(self, job: Row, s: Row, now: float) -> None:
        beats = s["_beats"] or ["Reading what it was given", "Writing it down"]
        if s["_beat"] < len(beats):
            said = beats[s["_beat"]]
            if isinstance(said, tuple):  # a question on the way
                s["_beats"] = [b for b in beats if b is not said]
                self.ask(job, s["key"], *said)
                return
            s.update(now=said, _beat=s["_beat"] + 1, _at=now + self.wait(3), did_total=s["did_total"] + 1)
            s["did"].append({"at": iso(), "text": said, "bad": False})
            return
        made = s["_files"]
        if not made:
            name = re.sub(r"[^\w.-]+", "-", s["out"])[:60] or "result"
            made = [Shelf(self.crew, job["room"]).text(name if "." in name else name + ".md", f"# {s['title']}\n\n{s['brief']}\n\nMade up, by the jobs that stand in for the engine.\n")]
        if s["_race"]:
            for t, (_w, f, words) in zip(s["tries"], s["_race"], strict=True):
                t.update(state="checking", files=[f], words=words)
        else:
            s["tries"][-1].update(state="checking", files=made, words=s["_words"] or f"{s['title']} is ready.")
        s.update(state="checking", now="", files=made, _at=now + self.wait(5))

    def _check(self, s: Row, now: float) -> None:
        by, tries = self.who("Checker"), s["tries"]

        def said(state: str, reasons: list[str]) -> Row:
            return {"state": state, "by": by, "looked": s["_looked"], "reasons": reasons, "at": iso()}

        if s["_race"]:
            for t in tries:
                t.update(state="done", ended_at=iso(), check=said("passed", []))
            s.update(picked=2, files=tries[1]["files"], who=tries[1]["who"], why=PICKED)
        elif s["_back"]:
            tries[-1].update(state="done", ended_at=iso(), check=said("sent_back", [s["_back"]]))
            tries.append(self._try(len(tries) + 1, s["who"], [], "", "", 0))
            s.update(state="working", now="Putting it right", files=[], _back="", _beat=len(s["_beats"]), _at=now + self.wait(5))
            s["did"].append({"at": iso(), "text": "Putting it right", "bad": False})
            s["did_total"] += 1
            return
        elif s["_unsure"]:
            tries[-1].update(state="done", ended_at=iso(), check=said("unsure", s["_unsure"]))
            s.update(state="needs_you", _at=None)
            return
        else:
            tries[-1].update(state="done", ended_at=iso(), check=said("passed", []))
            s["picked"] = tries[-1]["n"]
        for n in s["notes"]:
            n["done"] = True
        s.update(state="done", ended_at=iso(), _at=None)

    # -- what a person does

    def one(self, job_id: str, me: Any) -> Row:
        job = self.rows.get(job_id)
        if job is None or (job["private"] and me.id != job["_mine"]):
            raise HTTPException(404, "There is no job with that address.")
        self._settle(job, quiet=True)
        return job

    @staticmethod
    def _may(me: Any, job: Row, *states: str) -> None:
        if me.role == "viewer":
            raise HTTPException(403, "You can look at this. Ask an owner if you need to change it.")
        if states and job["state"] not in states:
            raise HTTPException(409, "The job has moved on meanwhile.")

    def make(self, body: Row, me: Any) -> Row:
        goal = " ".join(str(body.get("goal") or "").split())
        if me.role == "viewer":
            raise HTTPException(403, "You can look at this. Ask an owner if you need to change it.")
        if not goal:
            raise HTTPException(422, "Say what needs doing.")
        if body.get("start"):
            raise HTTPException(422, "The plan is shown first.")
        given = [{"name": f["name"], "kind": f["name"].rsplit(".", 1)[-1].lower(), "size": None, "picture": "", **({"url": f["url"]} if f.get("url") else {"path": f["path"]})} for f in body.get("files") or []]
        mode = "race" if body.get("mode") == "race" else "team"
        title = goal if len(goal) <= 70 else goal[:67].rstrip() + "..."
        job = self.add(title, "planning", [], ago=0, goal=goal, mode=mode, given=given, chat=str(body.get("room") or ""), by={"id": me.id, "name": me.name}, _at=self.clock() + self.wait(3), _planned=self._race_plan if mode == "race" else self._team_plan)
        self.ring(job)
        return job

    def _team_plan(self, job: Row) -> None:
        room = Shelf(self.crew, job["room"])
        came = f" It came with {', '.join(f['name'] for f in job['given'])}." if job["given"] else ""
        job["steps"] = [
            self.step("read", "Read what is there", "Sales Reader", "what-is-there.md", f"Read everything about: {job['goal']}.{came} Note what is missing.", beats=("Reading the company files", "Noting what is missing")),
            self.step("numbers", "Work out the numbers", "Stock Checker", "numbers.csv", "Work out each figure from the files. Say where each one comes from.", beats=("Opening the tables", "Adding up each row"), files=[room.text("numbers.csv", SALES)], looked="12 figures, 1 file"),
            self.step("write", "Write it on one page", "Writer", "one-page.md", "Put both together on one page an owner can read in a minute.", needs=("read", "numbers"), beats=("Reading both results", "Writing the page"), files=[room.text("one-page.md", SUMMARY)], back="The total did not match the table", looked="9 figures, 1 file", words="It is all on one page. Nothing was sent."),
        ]  # fmt: skip

    def _race_plan(self, job: Row) -> None:
        room = Shelf(self.crew, job["room"])
        files = [room.text(f"try-{n}.md", t) for n, t in enumerate(SLOGANS, 1)]
        job["steps"] = [self.step("race", job["title"], "Writer", "try.md", job["goal"], beats=("Thinking of a few ways", "Writing the best one"), race=[(w, f, t.split("\n")[0]) for w, f, t in zip(("Writer", "Designer", "Sales Reader"), files, SLOGANS, strict=True)])]

    def keep_plan(self, job: Row, body: Row, me: Any) -> Row:
        self._may(me, job)
        if job["state"] != "plan" or body.get("seal") != job["seal"]:
            raise HTTPException(409, "The plan was changed meanwhile.")
        given = [dict(s) for s in body.get("steps") or []]
        if not 1 <= len(given) <= MOST_STEPS:
            raise _refused(f"A plan has at most {MOST_STEPS} steps. This one has {len(given)}.")
        for s in given:
            if not str(s.get("title") or "").strip() or not str(s.get("brief") or "").strip():
                raise _refused(f"Step {len([x for x in given if x.get('key')]) or 1} needs a title and a brief.")
            if not s.get("key"):
                self.asked += 1
                s["key"] = f"own{self.asked}"
            s["who"] = s.get("who") or "Writer"
            s["out"] = str(s.get("out") or "").strip() or f"{s['key']}.md"
        keys = [str(s["key"]) for s in given]
        if len(set(keys)) != len(keys) or len({s["out"].lower() for s in given}) != len(given):
            twice = next((s["out"] for s in given if [x["out"].lower() for x in given].count(s["out"].lower()) > 1), "")
            raise _refused(f'Two steps make "{twice}". Each step makes a file of its own.')
        had, new = {s["key"]: s for s in job["steps"]}, []
        for s in given:
            one = had.get(s["key"]) or self.step(s["key"], "", "", "", "")
            new.append({**one, "title": s["title"].strip(), "brief": s["brief"].strip(), "out": s["out"], "who": self.who(s["who"]), "needs": [k for k in s.get("needs") or [] if k in keys]})
        waves(new)
        job.update(steps=new, seal=uuid.uuid4().hex[:8], changed_at=iso())
        self._settle(job, quiet=True)
        self.ring(job)
        return job

    def change(self, job: Row, text: str, me: Any) -> Row:
        self._may(me, job, "plan")
        if not text.strip():
            raise HTTPException(422, "Say what to change.")

        def planned(j: Row) -> None:
            if len(j["steps"]) >= MOST_STEPS:
                return
            self.asked += 1
            key, last = f"more{self.asked}", max(s["wave"] for s in j["steps"])
            j["steps"].append(self.step(key, text.strip()[:60], "Sales Reader", f"more-{self.asked}.md", text.strip(), beats=("Reading what you added", "Writing it down")))
            for s in j["steps"]:
                if s["needs"] and s["wave"] == last:
                    s["needs"].append(key)

        job.update(state="planning", _at=self.clock() + self.wait(2.5), _planned=planned, changed_at=iso())
        self.ring(job)
        return job

    def start(self, job: Row, seal: str, me: Any) -> Row:
        self._may(me, job)
        if job["state"] not in {"plan", "stopped"} or seal != job["seal"]:
            raise HTTPException(409, "The plan was changed meanwhile.")
        for s in job["steps"]:  # one that was stopped goes on from where it was
            if s["state"] == "stopped":
                s.update(state="waiting", why="", ended_at=None, _beat=0)
        job.update(state="working", started_at=job["started_at"] or iso(), ended_at=None, changed_at=iso())
        self._work(job, self.clock())
        self._settle(job, quiet=True)
        self.ring(job)
        return job

    def stop(self, job: Row, me: Any) -> Row:
        self._may(me, job)
        for s in job["steps"]:
            if s["state"] in {"working", "checking", "needs_you"}:
                s.update(state="stopped", now="", _at=None, _ask=None, ended_at=iso())
        job.update(state="stopped", ended_at=iso(), changed_at=iso(), _ask=None, why="")
        self._settle(job, quiet=True)
        self.ring(job)
        return job

    def _again(self, job: Row, keys: set[str]) -> None:
        """These steps, and what rests on them."""
        while more := {s["key"] for s in job["steps"] if set(s["needs"]) & keys} - keys:
            keys |= more
        for s in job["steps"]:
            if s["key"] in keys:
                s.update(state="waiting", now="", why="", started_at=None, ended_at=None, _beat=0, _at=None, _ask=None, _back="", _unsure=[], picked=None)
        if job["result"] and job["result"]["check"]:
            job["result"]["check"] = None
        job.update(state="working", ended_at=None, why="", changed_at=iso())
        self._work(job, self.clock())
        self._settle(job, quiet=True)
        self.ring(job)

    def notes(self, job: Row, notes: list[Row], me: Any) -> Row:
        self._may(me, job, "ready", "done", "needs_you", "stopped", "failed")
        if not notes:
            raise HTTPException(422, "There is no comment to send.")
        last = max(job["steps"], key=lambda s: s["wave"])["key"]
        for n in notes:
            if not str(n.get("text") or "").strip():
                raise HTTPException(422, "A comment needs words.")
            self._step(job, str(n.get("step") or last))["notes"].append({"id": uuid.uuid4().hex[:8], "file": n.get("file") or "", "where": n.get("where") or "", "text": n["text"].strip(), "by": {"id": me.id, "name": me.name}, "at": iso(), "done": False})
        self._again(job, {str(n.get("step") or last) for n in notes})
        return job

    def accept(self, job: Row, me: Any) -> Row:
        self._may(me, job)
        if not self.view(job, me)["can"]["accept"]:
            raise HTTPException(409, "The job has moved on meanwhile.")
        for s in job["steps"]:
            s.update(state="done", _unsure=[], _at=None)
        job.update(state="done", why="", changed_at=iso(), ended_at=job["ended_at"] or iso())
        self._settle(job, quiet=True)
        self.ring(job)
        return job

    def retry(self, job: Row, me: Any) -> Row:
        self._may(me, job, "failed", "stopped")
        self._again(job, {s["key"] for s in job["steps"] if s["state"] == "failed"})
        return job

    def act(self, job: Row, key: str, what: str, body: Row, me: Any) -> Row:
        self._may(me, job)
        s = self._step(job, key)
        if what == "again":
            self._again(job, {key})
        elif what == "stop":
            s.update(state="stopped", now="", ended_at=iso(), _at=None, _ask=None)
            s["did"].append({"at": iso(), "text": "You stopped it", "bad": True})
            s["did_total"] += 1
        elif what == "pass":
            if s["state"] != "needs_you" or not s["_unsure"]:
                raise HTTPException(409, "The checker has nothing open here.")
            s.update(state="done", why="", _unsure=[], picked=s["tries"][-1]["n"], ended_at=iso())
        elif what == "tell":
            if not str(body.get("text") or "").strip():
                raise HTTPException(422, "Write something first.")
            s["did"].append({"at": iso(), "text": f"You said: {body['text'].strip()}", "bad": False})
            s["did_total"] += 1
            if s["state"] == "needs_you" and s["_unsure"]:  # it goes on with that
                self._again(job, {key})
        elif what == "pick":
            t = next((t for t in s["tries"] if t["n"] == body.get("n")), None)
            if t is None or not t["files"]:
                raise HTTPException(422, "There is no such version.")
            s.update(picked=t["n"], files=t["files"], who=t["who"], why="You picked it")
            if job["result"]:
                job["result"].update(files=t["files"], words=t["words"], check=t["check"])
        job["changed_at"] = iso()
        self._settle(job, quiet=True)
        self.ring(job)
        return job

    def seen(self, me: Any) -> list[Row]:
        for job in list(self.rows.values()):
            self._settle(job, quiet=True)
        return sorted((j for j in self.rows.values() if not j["private"] or j["_mine"] == me.id), key=lambda j: j["changed_at"], reverse=True)

    def next(self, me: Any) -> Row | None:
        order = ("needs_you", "ready", "plan")
        waits = sorted((j for j in self.seen(me) if j["state"] in order and j["kind"] == "job"), key=lambda j: (order.index(j["state"]), j["changed_at"]))
        if not waits or me.role == "viewer":
            return None
        j = waits[0]
        ask = j["asks"][0] if j["asks"] else None
        return {"ref": f"job/{j['id']}", "title": j["title"], "kind": ask["kind"] if ask else "unsure" if j["state"] == "needs_you" else j["state"], "open": j["open"]}

    # -- the routes

    def router(self) -> APIRouter:
        from CortexOS.crew.netie_routes import person

        r = APIRouter(prefix="/crew/jobs")

        def run(name: str, job_id: str, fn: Callable[[Row, Any], Row], sent: Any = None) -> Row:
            me = person()
            with self.lock:
                self.calls.append((name, job_id, sent))
                return self.view(fn(self.one(job_id, me), me), me)

        @r.get("")
        def listing(state: str = "", q: str = "", chat: str = "") -> Row:
            me, low = person(), q.lower()
            with self.lock:
                self.calls.append(("list", "", {"state": state, "q": q, "chat": chat}))
                mine = [j for j in self.seen(me) if not chat or j["chat"] == chat]
                shown = [j for j in mine if (not state or j["state"] == state) and (not q or low in f"{j['title']} {j['goal']} {' '.join(s['title'] for s in j['steps'])}".lower())]
                return {"jobs": [self.view(j, me, card=True) for j in shown], "counts": {s: n for s in STATES if (n := sum(j["state"] == s for j in mine))}, "read_at": iso()}

        @r.post("")
        def make(body: Row = Body(...)) -> Row:
            me = person()
            with self.lock:
                self.calls.append(("make", "", body))
                return self.view(self.make(body, me), me)

        @r.get("/next")
        def following() -> Row | None:
            with self.lock:
                return self.next(person())

        @r.get("/events")
        async def events() -> StreamingResponse:
            bell: asyncio.Queue[dict[str, str]] = asyncio.Queue()
            mine = (asyncio.get_running_loop(), bell, person().id)
            self.bells.add(mine)

            async def lines() -> AsyncIterator[str]:
                try:
                    yield ": here\n\n"
                    while not self.over.is_set():
                        try:
                            yield f"event: job\ndata: {json.dumps(await asyncio.wait_for(bell.get(), 2))}\n\n"
                        except asyncio.TimeoutError:  # noqa: UP041 - Python 3.10 has another one
                            yield ": here\n\n"
                finally:
                    self.bells.discard(mine)

            return StreamingResponse(lines(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

        @r.get("/{job_id}")
        def one(job_id: str) -> Row:
            return run("read", job_id, lambda j, _me: j)

        @r.put("/{job_id}/steps")
        def steps(job_id: str, body: Row = Body(...)) -> Row:
            return run("plan", job_id, lambda j, me: self.keep_plan(j, body, me), body)

        @r.post("/{job_id}/change")
        def change(job_id: str, body: Row = Body(...)) -> Row:
            return run("change", job_id, lambda j, me: self.change(j, str(body.get("text") or ""), me), body)

        @r.post("/{job_id}/start")
        def start(job_id: str, body: Row = Body(...)) -> Row:
            return run("start", job_id, lambda j, me: self.start(j, str(body.get("seal") or ""), me), body)

        @r.post("/{job_id}/stop")
        def stop(job_id: str) -> Row:
            return run("stop", job_id, self.stop)

        @r.post("/{job_id}/notes")
        def notes(job_id: str, body: Row = Body(...)) -> Row:
            return run("notes", job_id, lambda j, me: self.notes(j, body.get("notes") or [], me), body)

        @r.post("/{job_id}/accept")
        def accept(job_id: str) -> Row:
            return run("accept", job_id, self.accept)

        @r.post("/{job_id}/again")
        def retry(job_id: str) -> Row:
            return run("retry", job_id, self.retry)

        @r.post("/{job_id}/steps/{key}/{what}")
        def act(job_id: str, key: str, what: str, body: Row = Body(default={})) -> Row:
            if what not in {"stop", "again", "pass", "tell", "pick"}:
                raise HTTPException(404, "Not Found")
            return run(what, job_id, lambda j, me: self.act(j, key, what, body, me), {"step": key, **body})

        return r


PICKED = "It says what happens in the shop, and it works in three languages."


def _when(at: str | None) -> datetime:
    return datetime.fromisoformat(at) if at else datetime.now(timezone.utc)


# -- a small company with something of every kind -----------------------------------------

STAFF = (
    ("Office Manager", "Keeps the month together"), ("Sales Reader", "Reads the sales every morning"), ("Stock Checker", "Watches the stock and says what runs out"),
    ("Writer", "Writes letters, pages and price lists"), ("Designer", "Makes slides and pictures"), ("Checker", "Tries to prove a result wrong"),
)  # fmt: skip
LONG = "十一月门店结算：把三家分店的销售、库存和欠款核对清楚，列出必须马上补的货，给拖欠的客户各写一封客气的提醒信，最后整理成老板一分钟能看完的一页纸，并附上每个数字的来源"
SUITE = (
    {"id": "crew", "name": "Crew", "url": "https://netie.example:8806/app", "about": "Helpers, jobs, mail, tasks", "up": True, "needs": 3},
    {"id": "dms", "name": "DMS", "url": "https://netie.example:8090", "about": "Ask your business data", "up": True, "needs": None},
    {"id": "airgpt", "name": "AirGPT", "url": "https://netie.example:8765", "about": "Chat on your own computer", "up": True, "needs": None},
)
DECK: list[tuple[str, list[str], list[float]]] = [
    ("Monday sales meeting", ["Week 51, for the shop team"], []), ("November was the best month", ["RM 30,000, up 40% from October"], [18.2, 21.4, 30.0]), ("Order these three now", ["Tiles 60x60: 60 short", "Spacers 3 mm: 38 short", "Grout grey: 9 short"], []),
    ("Two customers pay late", ["Harbour Lane, RM 4,200.00", "Sunrise Clinic, RM 1,850.50"], []), ("This week", ["Mei calls Harbour Lane", "Farid orders the tiles", "Saturday stays open"], []),
]  # fmt: skip


def month_end(jobs: Jobs, room: Shelf, over: bool) -> list[Row]:
    """Three side by side, then one that rests on them."""
    s = jobs.step
    return [
        s("sales", "Sales by month", "Sales Reader", "sales-by-month.csv", "Read sales.csv. Add up each month and say how much it moved.", state="done", beats=("Reading sales.csv", "Adding up each month"), files=[room.text("sales-by-month.csv", SALES)], looked="12 figures, 1 file", words="November was the best month, RM 30,000.", at=(9, 6)),
        s("stock", "What to order", "Stock Checker", "to-order.csv", "Read stock.csv. List every product under its reorder level and how many are short.", state="done" if over else "working", did=None if over else 1, beats=("Reading stock.csv", "Comparing each product with its level", "Writing the list"), files=[room.text("to-order.csv", SHORT)], back="Grout was under its level and was not listed", looked="9 figures, 1 file", words="Three products are under their level.", at=(9, 4 if over else None)),
        s("late", "Who pays late", "Writer", "reminders.md", "Read late.csv. Write one short and polite reminder for each customer. Do not send anything.", state="done" if over else "checking", beats=("Reading late.csv", "Writing two reminders"), files=[room.text("reminders.md", REMINDERS), room.text("late-payers.csv", LATE)], looked="4 figures, 2 files", words="Two reminders are written. Nothing was sent.", at=(9, 5 if over else None)),
        s("page", "One page for the owner", "Office Manager", "one-page.md", "Put the three together on one page that can be read in a minute.", needs=("sales", "stock", "late"), state="done" if over else "waiting", beats=("Reading the three results", "Writing the page"), files=[room.text("one-page.md", SUMMARY)], looked="12 figures, 2 files", words="November is on one page.", at=(4, 2) if over else (None, None)),
    ]  # fmt: skip


def fill(jobs: Jobs) -> SimpleNamespace:
    """One job in each state, with files that open."""
    s, add, made = jobs.step, jobs.add, SimpleNamespace()
    room = jobs.shelf("Close November")
    made.month = add("Close November for the shop", "working", month_end(jobs, room, False), room.room, ago=11, goal="Close November for me: sales, stock, and who pays late. One page I can read in a minute.", given=[room.text("sales.csv", SALES), room.text("stock.csv", SHORT), room.text("late.csv", LATE)],
                     _words="November is on one page. Sales reached RM 30,000, three products must be ordered, and two reminders wait for you. Nothing was sent.")["id"]  # fmt: skip

    room = jobs.shelf("Compare tile prices")
    made.plan = add("Compare tile prices with three suppliers", "plan", [
        s("ours", "Our own prices", "Sales Reader", "our-prices.csv", "Take the ten tiles we sell most and what we pay for each now.", beats=("Reading the price list", "Picking the ten that sell most"), files=[room.text("our-prices.csv", price_list(10))]),
        s("web", "Prices of the three", "Stock Checker", "their-prices.csv", "Look up the same ten tiles at Niro, White Horse and Guocera. Note the date and the page of each price.", beats=("Opening the first supplier", "Opening the second supplier", "Writing the prices down"), files=[room.text("their-prices.csv", price_list(10))]),
        s("table", "One table, side by side", "Office Manager", "compared.csv", "Put them side by side with the difference in RM and in percent. Mark where we pay too much.", needs=("ours", "web"), beats=("Putting them side by side",), files=[room.text("compared.csv", price_list(20))], looked="54 figures, 1 file"),
        s("letter", "A letter to our supplier", "Writer", "letter.md", "Write a short letter that asks for a better price on the three worst ones. Do not send it.", needs=("table",), beats=("Writing the letter",), files=[room.text("letter.md", REMINDERS)]),
    ], room.room, ago=6, goal="Find out if we pay too much for tiles. Compare with three suppliers and write to ours if we do.")["id"]  # fmt: skip

    room = jobs.shelf("Replies")
    ask = add("Reply to the open customer questions", "working", [
        s("read", "Sort the questions", "Office Manager", "questions.csv", "Read the open questions and sort them by what they need.", state="done", beats=("Reading 9 questions", "Sorting them"), files=[room.text("questions.csv", "customer,asks about,since\nHarbour Lane,delivery date,3 days\nBright Fern,sample tiles,2 days\n")], at=(22, 19)),
        s("reply", "Write the replies", "Writer", "replies.md", "One short reply for each. Use our price list.", needs=("read",), state="working", did=1, beats=("Reading the price list", "Writing the replies"), files=[room.text("replies.md", REMINDERS)], at=(19, None)),
    ], room.room, ago=24, goal="Nine customers wait for an answer. Write the replies, I send them.")  # fmt: skip
    jobs.ask(ask, "reply", "Which price list counts for Harbour Lane?", [("The one from January", "RM 14.50 for a 60x60 tile"), ("The new one", "RM 15.20, valid from 1 December"), ("Leave their price out", "I say that you will call them")])
    made.ask = ask["id"]

    allow = add("What the port charges in 2027", "working", [s("look", "Find the new tariff", "Stock Checker", "tariff.md", "Find the 2027 port tariff and note what changes for us.", state="working", did=1, beats=("Looking for the page", "Reading the tariff"), at=(8, None))], ago=9)
    jobs.approve(allow, "look", "web_fetch", {"url": "https://port.example/tariff-2027"})
    made.allow = allow["id"]

    room = jobs.shelf("Price list")
    odd = ("Seven tiles have no supplier price, so their new price is a guess.", "Mosaic C4 went up by 61%. That may be right, but nothing in the files says why.")
    unsure = add("Price list for 2027", "working", [s("list", "New price for each tile", "Writer", "price-list-2027.csv", "Raise each price by the supplier's increase and round to 10 sen.", state="needs_you", beats=("Reading 212 products", "Working out each price"), files=[room.text("price-list-2027.csv", price_list())], words="212 products have a new price.", looked="1,060 figures, 1 file", back=odd[0], unsure=odd, at=(40, 31))], room.room, ago=42)  # fmt: skip
    made.unsure = unsure["id"]

    room = jobs.shelf("Slides")
    deck, page = room.slides("Monday sales meeting", DECK), room.text("one-page.md", SUMMARY)
    ready = add("Slides for Monday's sales meeting", "ready", [
        *month_end(jobs, room, True)[:2],
        s("deck", "Five slides", "Designer", "monday-sales-meeting.pptx", "Make five slides: the month, what to order, who pays late, this week.", needs=("sales", "stock"), state="done", beats=("Choosing what to show", "Drawing five slides"), files=[deck, page], back="Slide 2 said RM 31,000, the table says RM 30,000", looked="12 figures, 2 files", words="Five slides, and the same on one page.", at=(6, 3)),
    ], room.room, ago=16, goal="Slides for the sales meeting on Monday, five at most. Also one page to print.")  # fmt: skip
    jobs.result(ready, "Five slides, in the order you talk through them. The same is on one page to print.\n\nI left out the grout supplier: its invoice is not in yet.", [deck, page, ready["steps"][0]["files"][0]], "12 figures, 2 files")
    made.ready = ready["id"]

    room = jobs.shelf("Window")
    race = add("A line for the new shop window", "ready", [s("race", "A line for the new shop window", "Writer", "line.md", "One line for the shop window. It must work in Malay and in Chinese too.", state="done", beats=("Thinking of a few ways", "Writing the best one"), race=[(w, room.text(f"line-{n}.md", t), t.split("\n")[0]) for n, (w, t) in enumerate(zip(("Writer", "Designer", "Sales Reader"), SLOGANS, strict=True), 1)], at=(7, 4))], room.room, ago=8, mode="race")  # fmt: skip
    jobs.result(race, SLOGANS[1].split("\n")[0], race["steps"][0]["files"], "1 file")
    made.race = race["id"]

    room = jobs.shelf("Safety")
    done = add("The safety sheet in Malay", "done", [s("tr", "Put it in Malay", "Writer", "keselamatan.md", "Put the safety sheet in plain Malay.", state="done", beats=("Reading the sheet", "Writing it in Malay"), files=[room.text("keselamatan.md", "# Keselamatan di kedai\n\nPakai kasut keselamatan. Angkat jubin berdua.\n")], words="One page, in plain Malay.", at=(1500, 1490))], room.room, ago=1502)
    jobs.result(done, "One page, in plain Malay.", done["steps"][0]["files"], "1 file")
    made.done = done["id"]
    made.stopped = add("A list of all suppliers", "stopped", [s("a", "Collect them", "Stock Checker", "suppliers.csv", "Collect every supplier from the invoices.", state="stopped", did=1, beats=("Reading 40 invoices", "Writing the list"), at=(300, 295)), s("b", "Add who to call", "Writer", "who-to-call.csv", "Add a name and a number for each.", needs=("a",))], ago=302)["id"]
    made.failed = add("Read the old invoices", "failed", [s("scan", "Read the scans", "Sales Reader", "invoices.csv", "Read the scanned invoices and put them in one table.", state="failed", did=1, beats=("Opening scan-04.pdf",), why="scan-04.pdf could not be read. It is a picture without words.", at=(70, 66))], ago=72)["id"]

    room = jobs.shelf("November, in Chinese")
    made.long = add(LONG[:80], "working", [
        s("a", "三家分店的销售", "Sales Reader", "销售.csv", "核对三家分店十一月的销售。", state="done", beats=("读取销售表",), files=[room.text("销售.csv", SALES)], at=(30, 26)), s("b", "库存和补货", "Stock Checker", "补货.csv", "列出低于安全库存的货。", state="done", beats=("读取库存表",), files=[room.text("补货.csv", SHORT)], at=(30, 25)),
        s("c", "欠款提醒信", "Writer", "提醒.md", "给每位拖欠的客户写一封客气的提醒信。", needs=("a",), state="checking", beats=("写两封提醒信",), files=[room.text("提醒.md", REMINDERS)], at=(26, None)), s("d", "一页纸", "Office Manager", "一页纸.md", "整理成一页纸。", needs=("b", "c")),
    ], room.room, ago=33, goal=LONG)["id"]  # fmt: skip
    made.own = add("A present for Mei's birthday", "working", [s("think", "Three ideas under RM 150", "Writer", "ideas.md", "Three ideas she would like, with where to buy each.", state="working", did=1, beats=("Reading what you wrote about Mei", "Looking for three ideas"), at=(3, None))], ago=4, private=True, _mine="person")["id"]
    _wind_up(jobs)
    return made


def fill_personal(jobs: Jobs) -> SimpleNamespace:
    s, made = jobs.step, SimpleNamespace()
    made.plan = jobs.add("A weekend in Penang for four", "plan", [
        s("stay", "Three places to stay", "Stock Checker", "places.md", "Three places in George Town for four people, 16 to 18 January, under RM 400 a night.", beats=("Looking at places",)), s("eat", "Where to eat", "Sales Reader", "food.md", "Six places locals go to, with opening days.", beats=("Looking for places",)),
        s("days", "A plan for each day", "Writer", "weekend.md", "Two days on one page. Not more than three things a day.", needs=("stay", "eat"), beats=("Writing the days",)),
    ], ago=3)["id"]  # fmt: skip
    made.month = jobs.add("Compare three phone plans", "working", [s("look", "What each one costs", "Stock Checker", "plans.csv", "Price, data and what happens after a year.", state="working", did=1, beats=("Reading the first plan", "Reading the second plan"), at=(2, None))], ago=3)["id"]
    room = jobs.shelf("Receipts")
    got = room.text("by-month.csv", "month,food,car,house\nOctober,612.40,380.00,1240.00\nNovember,701.15,95.50,1240.00\n")
    ready = jobs.add("My receipts by month", "ready", [s("sort", "Sort and add up", "Sales Reader", "by-month.csv", "Sort the receipts and add them up by month.", state="done", beats=("Reading 64 receipts",), files=[got], looked="6 figures, 1 file", at=(50, 44))], room.room, ago=52)
    jobs.result(ready, "64 receipts, sorted into three kinds.", [got], "6 figures, 1 file")
    made.ready = ready["id"]
    _wind_up(jobs)
    return made


def _wind_up(jobs: Jobs) -> None:
    """Those that run go on by themselves."""
    for job in jobs.rows.values():
        for s in job["steps"]:
            if job["state"] in {"working", "checking"} and s["state"] in {"working", "checking"}:
                s["_at"] = jobs.clock() + jobs.wait(6 if s["state"] == "working" else 9)


def crowd(jobs: Jobs, many: int) -> None:
    """So many jobs that a list, a board and a search have something to do."""
    if not many:
        return
    states, things = ("done",) * 12 + ("working", "working", "ready", "plan", "stopped", "checking", "failed", "ready"), ("prices", "invoices", "letters", "stock", "photos", "minutes", "orders", "offers")
    second = {"done": "done", "ready": "done", "working": "working", "checking": "checking", "stopped": "stopped", "failed": "failed", "plan": "waiting"}
    room, names = jobs.shelf("Many").room, list(jobs.people)
    for n in range(many):
        state = states[n % len(states)]
        new, now = state == "plan", second[state]
        jobs.add(f"{things[n % 8].capitalize()} of row {n}, for the {('front', 'back', 'new')[n % 3]} shop", state, [
            jobs.step("a", "Read them", names[n % 6], f"a-{n}.csv", "Read them all.", state="waiting" if new else "done", beats=("Reading them",), at=(None, None) if new else (60 + n, 50 + n)),
            jobs.step("b", "Write it down", names[(n + 2) % 6], f"b-{n}.md", "Write it down.", needs=("a",), state=now, beats=("Writing it down",), why="A file could not be read." if state == "failed" else "", at=(None, None) if new else (50 + n, 40 + n if now == "done" else None)),
        ], room, ago=70 + n * 9)  # fmt: skip


def mount(app: Any, *, speed: float = 1.0, still: bool = False, empty: bool = False, personal: bool = False, many: int = 0) -> Jobs:
    """Puts the made-up jobs before the server's own routes: the first route that matches answers."""
    jobs = Jobs(app.state.crew, speed=speed, still=still)
    jobs.hire(STAFF)
    if not empty:
        jobs.made = fill_personal(jobs) if personal else fill(jobs)
    crowd(jobs, many)
    suite = APIRouter(prefix="/crew/suite")
    suite.add_api_route("", lambda: {"here": "crew", "apps": jobs.suite}, methods=["GET"])
    had = len(app.router.routes)
    app.include_router(jobs.router())
    app.include_router(suite)
    mine = app.router.routes[had:]
    del app.router.routes[had:]
    app.router.routes[:0] = mine
    if jobs.thread:
        jobs.thread.start()
    return jobs


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18960)
    ask.add_argument("--speed", type=float, default=1.0)
    ask.add_argument("--many", type=int, default=0, help="so many jobs beside")
    for flag in ("--empty", "--personal", "--people", "--still"):
        ask.add_argument(flag, action="store_true")
    got = ask.parse_args()
    os.environ.update(CREW_AUDIENCE="customer", CREW_MODEL="test/made-up", CREW_OPENVAULT="0", CREW_LIVE_PROBES="0", CREW_ALLOW_OLLAMA="0", CREW_ROUTINES="0", CREW_SIGNIN="1" if got.people else "0", CREW_EDITION="personal" if got.personal else "business")
    with tempfile.TemporaryDirectory() as folder:
        from CortexOS.crew.config import CrewSettings
        from CortexOS.crew.server import create_app
        from tests.crew_netie_fake import Model
        from tests.test_crew.conftest import FakeBridge

        app = create_app(CrewSettings(data_dir=Path(folder), port=got.port, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False), llm_chat=Model(), bridge=FakeBridge())
        jobs = mount(app, speed=got.speed, still=got.still, empty=got.empty, personal=got.personal, many=got.many)
        print(f"http://127.0.0.1:{got.port}/app#/jobs", vars(jobs.made), flush=True)
        if got.people:
            print("setup code", (Path(folder) / "signin-setup-code.txt").read_text(encoding="utf-8").strip(), flush=True)
        uvicorn.run(app, host="127.0.0.1", port=got.port, log_level="warning", timeout_graceful_shutdown=1)


if __name__ == "__main__":
    main()
