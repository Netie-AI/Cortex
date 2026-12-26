"""HTTP routes for skills. Prefix ``/crew/skills``, customer mode only.

A person reads, changes, tries and switches; nothing here is reachable for a helper. A viewer reads. A skill that is
somebody's own is a 404 for everybody else, and so is what was done with it. The bare ``/crew/skills`` is the desk's own
list, which is older and has nothing to do with this one; so the list here is ``/all`` and a new skill goes to ``/new``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from CortexOS.crew import (
    bots,
    characters,
    companies,
    netie_routes,
    skill_make,
    skill_try,
    skills_store,
)
from CortexOS.crew import llm as llm_mod
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.config import active_provider
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.netie_brain import COMPANY_ROOM, Person
from CortexOS.crew.skills_store import NETIE, SkillStore
from CortexOS.crew.skills_text import NEEDS, SkillError, blanks, needs_of, odd_lines, skill_md

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

MAX_BODY = 1024 * 1024
MODEL_WAIT_S = 120
AT_ONCE = 2


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except SkillError as exc:
        raise HTTPException(exc.code, {"message": str(exc), **exc.more} if exc.more else str(exc)) from exc


async def _bytes(request: Request, most: int) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, "That is too much at once.")
    return bytes(raw)


async def body_of(request: Request) -> dict[str, Any]:
    raw = await _bytes(request, MAX_BODY)
    if not raw:
        return {}
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Please send JSON.")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "That is not JSON we can read.") from exc
    if not isinstance(body, dict):
        raise HTTPException(422, "Please send one JSON object.")
    return body


def reader() -> Person:
    return netie_routes.person()


def writer() -> Person:
    """Whoever changes something. A viewer never does, whatever the gate in front says."""
    me = netie_routes.person()
    if me.role == "viewer":
        raise HTTPException(403, "You can read here. Ask the owner if you should be able to change skills.")
    return me


def build_skills_router(crew: CrewApp) -> APIRouter:
    skills_store.configure(crew)
    data, faces = bots.BotStore(crew.store), characters.Faces(crew.store)
    running: dict[str, tuple[skill_try.Run, asyncio.Task[None], str]] = {}

    async def ready() -> None:
        skill_try.on_loop()

    router = APIRouter(prefix="/crew/skills", dependencies=[Depends(customer_gate), Depends(ready)])

    # -- what the routes share

    def store() -> SkillStore:
        return skills_store.current()

    def model() -> skill_make.Model | None:
        """The model that puts a page in better words. Without one the page our rules wrote stands."""
        loop = skill_try._loop
        if active_provider() is None or loop is None:
            return None

        def ask(system: str, user: str, most: int) -> str:
            route = llm_mod.resolve_route()
            call: Any = crew.runtime._llm(route.model, [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=None, api_base=route.api_base, max_tokens=most, timeout=crew.settings.llm_timeout_s)
            got: LLMResult = asyncio.run_coroutine_threadsafe(call, loop).result(MODEL_WAIT_S)
            llm_mod.record_usage(got)
            return str(got.text)

        return ask

    def helpers() -> list[dict[str, Any]]:
        rows = data.bots()
        looks = faces.of(r["id"] for r in sorted(rows, key=lambda r: str(r["id"])))
        out = [{"id": NETIE, "name": "Netie", "job": "In all its chats"}]
        return out + [{"id": r["id"], "name": r["name"], "job": (r["job"] or "").split(". ")[0][:140], "face": looks[r["id"]]} for r in rows]

    def spaces() -> list[str]:
        return [str(r["id"]) for r in data.bots()]

    def room_of(helper: str) -> str:
        """The chat a helper works in. Netie has one for the whole company."""
        if helper == NETIE:
            return data.the_room(COMPANY_ROOM, "Netie")
        if helper not in spaces():
            raise SkillError("There is no helper with that address.", 404)
        return helper

    def known_job(me: Person, given: Any) -> tuple[skill_make.Job, str]:
        """``(the job, the person it belongs to)``. A chat this person may not know of has no jobs for them."""
        given = given if isinstance(given, Mapping) else {}
        space = str(given.get("space_id") or "")
        if space and not companies.is_open(crew.store, space):
            raise SkillError(companies.NOT_YOURS, 409)
        if not space or crew.store.get_space(space) is None or not netie_routes.may_know(crew.store, space):
            raise SkillError("That job is not in this chat any more.", 404)
        room = data.room_of(space)
        return skill_make.job_at(crew.store, space, str(given.get("message_id") or "")), me.id if room not in {"", COMPANY_ROOM} else ""

    def one(skill_id: str, me: Person) -> dict[str, Any]:
        got = store().full(skill_id, me.id, spaces())
        got["running"] = [{"id": t, "doing": r.doing, "steps": list(r.steps)} for t, (r, _task, s) in running.items() if s == got["id"]]
        got["may_change"] = me.role != "viewer"
        for e in got["examples"]:  # where the first job was is only for whoever may read that chat
            if e["job"] and not netie_routes.may_know(crew.store, str(e["job"].get("space_id") or "")):
                e["job"] = {"space_id": "", "message_id": ""}
        now = got["parts"]
        before = store().before(got["id"], got["version"], now)
        got["before"] = {"version": before, "parts": store().at_version(got["id"], before)} if before else None
        return got

    # -- the list, and our own ready-made ones

    @router.get("/all")
    def listing(me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            rows = store().listing(me.id, spaces())
        have = {r["title"].casefold() for r in rows}
        return {
            "skills": rows, "helpers": helpers(), "may_change": me.role != "viewer", "alone": me.id == netie_routes.ALONE,
            "ready": [{"name": r["name"], "title": r["title"], "what": r["what"], "have": r["title"].casefold() in have} for r in skill_make.ready()],
        }  # fmt: skip

    @router.get("/ready/{name}")
    def read_ready(name: str, me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            got = skill_make.find_ready(name)
            return {"name": name, "parts": got["parts"], "blanks": blanks(got["parts"]), "needs": [NEEDS[u][0] for u in got["parts"]["uses"]], "examples": [{"title": e["title"], "ask": e["ask"], "files": [f["name"] for f in e["files"]]} for e in got["examples"]]}

    @router.post("/ready/{name}", status_code=201)
    def take_ready(name: str, me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            got = skill_make.find_ready(name)
            made = store().new(got["parts"], me.name, made_from="ready", kind=name, examples=got["examples"])
            return one(made["id"], me)

    # -- drafts: nothing is kept here

    @router.post("/write")
    def write(body: dict[str, Any] = Depends(body_of), _me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            got = skill_make.from_sentence(body.get("sentence"), model())
            return {**got, "odd": odd_lines(got["parts"])}

    @router.post("/from-job")
    def from_job(body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            job, owner = known_job(me, body)
            got = skill_make.from_job(job, model())
            return {**got, "odd": odd_lines(got["parts"]), "mine": bool(owner), "job": {"space_id": job.space_id, "message_id": job.message_id}}

    @router.post("/read")
    async def read(request: Request, filename: str = "", _me: Person = Depends(writer)) -> list[dict[str, Any]]:
        """A file, an archive, or the text files of a chosen folder. Shown in full first; nothing of it is kept or run."""
        folder = None
        raw = b""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json":
            folder = (await body_of(request)).get("files")
            if not isinstance(folder, list):
                raise HTTPException(422, "Please send the files of the folder.")
        else:
            raw = await _bytes(request, skill_make.MOST_BYTES)
        with _plain_errors():
            return await asyncio.to_thread(skill_make.from_file, unquote(filename), raw, folder)

    @router.post("/new", status_code=201)
    def create(body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        """Keep a draft a person has read. A job from a private thread makes a skill of that person, whatever was asked for."""
        with _plain_errors():
            parts = _parts(body)
            owner, made_from, kind, examples = me.id if body.get("mine") is True else "", str(body.get("from") or "sentence"), "", body.get("examples") or []
            if not isinstance(examples, list):
                raise SkillError("Send the examples as a list.")
            if body.get("job"):
                job, private = known_job(me, body["job"])
                owner, made_from, kind = private or owner, "job", job.kind
                left = skill_make.blanks_of(job).still(json.dumps(parts, ensure_ascii=False))
                if left and body.get("anyway") is not True:
                    raise SkillError("This still stands in the skill, and it belongs to that one job: " + ", ".join(left[:5]), 409, {"left": left[:20]})
                examples = [{"job": {"space_id": job.space_id, "message_id": job.message_id}}, *examples]
                store().end_offer(job.space_id, job.kind)
            made = store().new(parts, me.name, owner=owner, made_from=made_from if made_from in {"job", "sentence", "file"} else "sentence", kind=kind, examples=examples)
            return one(made["id"], me)

    # -- in a chat: which skill was used, what a job can become, and the one line that offers it

    def here(space_id: str) -> None:
        if space_id and not companies.is_open(crew.store, space_id):
            raise SkillError(companies.NOT_YOURS, 409)
        if crew.store.get_space(space_id) is None or not netie_routes.may_know(crew.store, space_id):
            raise SkillError("There is no chat with that address.", 404)

    @router.get("/in/{space_id}")
    def in_chat(space_id: str, me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            here(space_id)
            jobs = skill_make.jobs_in(crew.store, space_id)
            good = _good(crew, space_id)
            uses: dict[str, list[dict[str, Any]]] = {}
            for u in store().uses_in(space_id):
                job = _job_at(jobs, u["after_seq"])
                if job is None or u["owner"] not in {"", me.id}:
                    continue
                needs = bool(u["parts"].get("checks") or u["parts"].get("second"))
                uses.setdefault(job.message_id, []).append({
                    "id": u["id"], "skill_id": u["skill_id"], "title": u["parts"]["title"], "there": not u["gone_at"], "version": u["version"], "helper": u["helper"],
                    "verdict": u["verdict"] or ("worked" if job.message_id in good else ""), "looked": u["looked"], "needs_look": needs,
                })  # fmt: skip
            makes = [j.message_id for j in jobs if j.kind and j.asks and j.message_id not in uses]
            offer = None
            if me.role != "viewer":
                offer = _offer(jobs, good, uses, space_id)
            return {"uses": uses, "makes": makes if me.role != "viewer" else [], "offer": offer, "may_change": me.role != "viewer"}

    def _offer(jobs: list[skill_make.Job], good: set[str], uses: Mapping[str, Any], space_id: str) -> dict[str, Any] | None:
        """The same kind of job marked as good twice, and no skill made from it yet: one line, once."""
        by: dict[str, list[skill_make.Job]] = {}
        for j in jobs:
            if j.kind and j.message_id in good and j.message_id not in uses:
                by.setdefault(j.kind, []).append(j)
        made = {r["kind"] for r in store().rows("SELECT DISTINCT kind FROM skills WHERE made_from = 'job'")}
        for kind, done in by.items():
            if len(done) >= 2 and kind not in made and store().offer(space_id, kind, done[1].message_id):
                return {"message_id": done[1].message_id, "kind": kind}
        return None

    @router.post("/offer")
    def no_offer(body: dict[str, Any] = Depends(body_of), _me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            here(str(body.get("space_id") or ""))
            store().end_offer(str(body["space_id"]), str(body.get("kind") or ""))
            return {"ok": True}

    @router.post("/used/{use_id}")
    def judge(use_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        """Worked, or had to be corrected. With words, those become a proposed lesson that waits for a yes."""
        with _plain_errors():
            use = store().use(use_id)
            here(use["space_id"])
            row = store().get(use["skill_id"], me.id)
            store().judge(use_id, str(body.get("verdict") or ""), me.name)
            words = " ".join(str(body.get("words") or "").split())[:600]
            if body.get("verdict") != "corrected" or not words:
                return {"ok": True, "proposal": None}
            job = _job_at(skill_make.jobs_in(crew.store, use["space_id"]), use["after_seq"])
            learn = skill_make.blanks_of(job) if job else skill_make.Blanks()
            private = data.room_of(use["space_id"]) not in {"", COMPANY_ROOM}
            made = skill_make.lesson(words, row["parts"], learn, model(), strict=private)
            case: dict[str, Any] | None = None
            if job and private and not row["owner"]:  # the company's skill learns from it, and is not told whose job it was
                case = {"title": "A lesson: " + made["rule"][:60], "ask": skill_make.made_up(learn.strict(learn.apply(" ".join(job.asks))))[:4000] if job.asks else ""}
            elif job:
                case = {"title": "A lesson: " + made["rule"][:60], "job": {"space_id": job.space_id, "message_id": job.message_id}}
            pid = store().propose(row["id"], {"lesson": made}, "It had to be corrected: " + made["failed"][:240], "Netie", me.id, only_for=me.id if private else "", example=case)
            return {"ok": True, "proposal": pid, "skill_id": row["id"], "lesson": made}

    @router.get("/find")
    def find(q: str = "", space: str = "", me: Person = Depends(reader)) -> dict[str, Any]:
        """For ``/`` in a message box: what is on for this helper first, then what is there but not on."""
        with _plain_errors():
            rows = store().listing(me.id, spaces())
            who, owner = (NETIE, "") if space == NETIE else skills_store.whose(space) if space and netie_routes.may_know(crew.store, space) else ("", "")
            want = q.casefold().strip()
            hits = [r for r in rows if not want or want in r["slug"] or want in r["title"].casefold() or want in r["what"].casefold()]
            hits = [r for r in hits if not r["mine"] or owner or not space]
            hits.sort(key=lambda r: (who not in r["on"], not r["slug"].startswith(want), r["title"].casefold()))
            return {"items": [{"id": r["id"], "slug": r["slug"], "title": r["title"], "what": r["what"], "on": who in r["on"], "blanks": blanks(store().get(r["id"], me.id)["parts"])} for r in hits[:8]], "total": len(hits)}

    # -- tries

    async def _go(tid: str, run: skill_try.Run, job: Callable[[], Any], kept: Any) -> None:
        # ``kept``: the skills of the company it was started in. Another one may be open when it ends.
        try:
            got = await job()
            await asyncio.to_thread(kept.end_try, tid, got.pop("ended"), got)
        except asyncio.CancelledError:
            await asyncio.to_thread(kept.end_try, tid, "stopped", {"problem": "Stopped. Nothing was changed.", "text": "", "files": [], "held": [], "steps": run.steps, "checks": [], "look": None})
        except Exception:  # noqa: BLE001 - the page must not wait for ever
            log.exception("a try broke off")
            await asyncio.to_thread(kept.end_try, tid, "failed", {"problem": "The try broke off. Nothing was changed.", "text": "", "files": [], "held": [], "steps": run.steps, "checks": [], "look": None})
        finally:
            running.pop(tid, None)

    @router.post("/{skill_id}/try", status_code=202)
    async def start(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        """The page as it is, a proposed one, or the one before beside the one now. One example at a time."""
        with _plain_errors():
            if len(running) >= AT_ONCE:
                raise SkillError("Two tries run already. Wait until one has ended.", 409)
            if active_provider() is None:
                raise SkillError("No AI model is connected, so nothing can be tried yet.", 409)
            here_ = store()
            row = here_.get(skill_id, me.id)
            example = next((e for e in here_.examples(row["id"]) if e["id"] == body.get("example_id")), None)
            if example is None:
                raise SkillError("There is no example with that address.", 404)
            if example["job"]:
                job, _owner = known_job(me, example["job"])
                example = {**example, "ask": "\n".join(job.asks) or job.answer[:400]}
            helper = str(body.get("helper") or NETIE)
            space = room_of(helper)
            sides: list[tuple[int, str, Mapping[str, Any]]] = []
            if body.get("proposal"):
                p = here_.proposal(skill_id, str(body["proposal"]), me.id)
                sides.append((p["base"], p["id"], p["parts"]))
            if body.get("beside") is True and not body.get("proposal"):
                before = here_.before(row["id"], row["version"], row["parts"])
                old = here_.at_version(row["id"], before) if before else None
                if old is None:
                    raise SkillError("There is no older version to try beside this one.", 409)
                sides.append((before, "", old))
            if not body.get("proposal") or body.get("beside") is True:
                sides.append((row["version"], "", row["parts"]))
            pair, out = uuid.uuid4().hex[:12], []
            for version, proposal, parts in sides:
                tid = here_.start_try(row["id"], version, example["id"], helper, me.name, pair=pair, proposal=proposal)
                run = skill_try.Run()
                running[tid] = (run, asyncio.create_task(_go(tid, run, skill_try.Try(crew, parts, row["slug"], example, space_id=space, run=run), here_)), row["id"])
                out.append(tid)
            here_.told(me.name, "tried a skill", row["parts"]["title"], row["owner"])
            return {"pair": pair, "tries": out}

    @router.get("/tries/{try_id}")
    def look(try_id: str, me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            got = store().one_try(try_id, me.id)
            if now := running.get(try_id):
                return {**got, "doing": now[0].doing, "steps": list(now[0].steps)}
            return got

    @router.post("/tries/{try_id}/stop")
    async def stop(try_id: str, me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().one_try(try_id, me.id)
        if now := running.get(try_id):
            now[0].stopped = True
            now[1].cancel()
        return {"ok": True}

    @router.post("/tries/{try_id}/thumb")
    def thumb(try_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            return store().thumb(try_id, body.get("good") if isinstance(body.get("good"), bool) else None, me.id)

    # -- one skill

    @router.get("/{skill_id}")
    def show(skill_id: str, me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            got = one(skill_id, me)
            tools = {}
            for h in helpers():
                has = skill_try.tools_of(crew, room_of(h["id"]) if h["id"] != NETIE or data.rooms(COMPANY_ROOM) or me.role != "viewer" else "")
                tools[h["id"]] = needs_of(got["parts"], has)
            return {**got, "helpers": [{**h, "on": h["id"] in got["on"], "missing": tools[h["id"]]} for h in helpers() if not got["mine"] or h["id"] == NETIE], "needs": [NEEDS[u][0] for u in got["parts"]["uses"]], "kinds": {k: v[0] for k, v in NEEDS.items()}}

    @router.patch("/{skill_id}")
    def change(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            _row, others = store().change(skill_id, body.get("version"), _parts(body), me.name, me.id)
            return {**one(skill_id, me), "others": others}

    @router.delete("/{skill_id}")
    def away(skill_id: str, me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().put_away(skill_id, me.name, me.id)
            return {"ok": True}

    @router.post("/{skill_id}/back")
    def bring_back(skill_id: str, me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().bring_back(skill_id, me.name, me.id)
            return one(skill_id, me)

    @router.post("/{skill_id}/undo")
    def undo(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().undo(skill_id, body.get("version"), me.name, me.id)
            return one(skill_id, me)

    @router.get("/{skill_id}/versions/{version}")
    def older(skill_id: str, version: int, me: Person = Depends(reader)) -> dict[str, Any]:
        with _plain_errors():
            row = store().get(skill_id, me.id)
            parts = store().at_version(row["id"], version)
            if parts is None:
                raise SkillError("That version is not kept any more.", 404)
            return {"version": version, "parts": parts}

    @router.post("/{skill_id}/versions/{version}")
    def put_back(skill_id: str, version: int, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().back(skill_id, version, body.get("version"), me.name, me.id)
            return one(skill_id, me)

    @router.get("/{skill_id}/file")
    def download(skill_id: str, me: Person = Depends(reader)) -> Response:
        """The page as a ``SKILL.md`` in the open format."""
        with _plain_errors():
            row = store().get(skill_id, me.id)
        text = skill_md(row["slug"], row["parts"], row["version"])
        return Response(text, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{re.sub(r"[^a-z0-9-]", "", row["slug"])}-SKILL.md"', "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})

    @router.put("/{skill_id}/on")
    def switch(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        """On or off for one helper. What the helper may not use is said first, and the person says that they know."""
        with _plain_errors():
            helper, on = str(body.get("helper") or ""), body.get("on")
            if not isinstance(on, bool):
                raise SkillError("Say on or off.")
            space = room_of(helper)
            row = store().get(skill_id, me.id)
            missing = needs_of(row["parts"], skill_try.tools_of(crew, space)) if on else []
            if missing and sorted(str(m) for m in body.get("knows_missing") or []) != sorted(missing):
                name = next(h["name"] for h in helpers() if h["id"] == helper)
                raise SkillError(f"{name} may not use everything this skill needs. It stays without: {'; '.join(missing)}.", 409, {"missing": missing})
            store().switch(skill_id, helper, on, me.name, me.id)
            return {"ok": True, "on": on, "missing": missing}

    @router.post("/{skill_id}/share", status_code=201)
    def share(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        """A person's own skill for the whole company. Names from the record in it are said first."""
        with _plain_errors():
            row = store().get(skill_id, me.id)
            text = json.dumps(row["parts"], ensure_ascii=False).casefold()
            names = [n for n, _what in skill_make.record_names() if len(n) > 3 and n.casefold() in text]
            if names and body.get("anyway") is not True:
                raise SkillError("These names from the company record stand in it: " + ", ".join(names[:6]), 409, {"left": names[:20]})
            made = store().share(skill_id, body.get("version"), me.name, me.id)
            return one(made["id"], me)

    @router.post("/{skill_id}/examples", status_code=201)
    def add_example(skill_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().add_example(skill_id, {k: body.get(k) for k in ("title", "ask", "files", "expect")}, me.name, me.id)
            return one(skill_id, me)

    @router.delete("/{skill_id}/examples/{example_id}")
    def drop_example(skill_id: str, example_id: str, me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            store().drop_example(skill_id, example_id, me.id)
            return one(skill_id, me)

    @router.post("/{skill_id}/proposals/{proposal_id}")
    def answer(skill_id: str, proposal_id: str, body: dict[str, Any] = Depends(body_of), me: Person = Depends(writer)) -> dict[str, Any]:
        with _plain_errors():
            if not isinstance(body.get("yes"), bool):
                raise SkillError("Say yes or no.")
            lesson = body.get("lesson") if isinstance(body.get("lesson"), Mapping) else None
            case = {k: v for k, v in (body.get("example") or {}).items() if k in {"title", "ask", "expect"}} if isinstance(body.get("example"), Mapping) else None
            store().answer(skill_id, proposal_id, body["yes"], me.name, me.id, lesson=lesson, example=case)
            return one(skill_id, me)

    return router


def _parts(body: Mapping[str, Any]) -> Mapping[str, Any]:
    given = body.get("parts")
    return given if isinstance(given, Mapping) else {}


def _job_at(jobs: list[skill_make.Job], seq: int) -> skill_make.Job | None:
    """The finished job this message of the person began or was part of."""
    return next((j for j in jobs if j.asks and j.first_seq <= seq < j.last_seq), None)


def _good(crew: CrewApp, space_id: str) -> set[str]:
    with crew.store._lock:
        try:
            return {str(r[0]) for r in crew.store._db.execute("SELECT message_id FROM bot_good WHERE space_id = ?", (space_id,))}
        except sqlite3.OperationalError:  # no answer was ever marked in this copy
            return set()
