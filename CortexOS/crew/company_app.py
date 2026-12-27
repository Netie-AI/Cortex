"""Joins the parts of the company app (docs/COMPANY_APP.md) to one Crew.

It owns three things the parts leave open: which DMS space this company uses, the
business figures passed through from DMS, and online services fed into ``gather``.
Everything here answers in customer mode only.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from CortexOS.crew import (
    access,
    activity,
    apps,
    apps_routes,
    billing,
    bots,
    business_ask,
    calendar_store,
    companies,
    company,
    computers_tools,
    connections,
    docs_routes,
    docs_store,
    edition,
    film,
    flow_make,
    gather,
    gather_services,
    jobs,
    machines,
    mail,
    netie_loop,
    north_star,
    outputs,
    past_work,
    plan_book,
    shared,
    signin,
    skills_routes,
    skills_store,
    stock,
    tables_store,
    web_find,
    web_routes,
    when,
)
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

SPACE_ENV = companies.SPACE_ENV
GATHER_NAMES = frozenset(t["function"]["name"] for t in gather.SPECS)
FIGURES = "business_figures"
FIGURES_SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": FIGURES,
        "description": (
            "The company's ready figures, already worked out and shown on its Numbers page: sales and "
            "gross profit by month, money owed, who is overdue, best and quiet customers, open deals, "
            "stock to reorder, late suppliers. For a service or software company: work finished by week, open "
            "work, stuck reviews, checks, work by person, leads, money in and spending. Instant and exact, so look here before ask_business. "
            "Leave figure empty for the list with its state and the newest rows of each: that is enough for most questions. Give one id, or a few with commas, for all rows."
        ),
        "parameters": {"type": "object", "properties": {"figure": {"type": "string"}}, "required": []},
    },
}
TOOL_NAMES = frozenset({FIGURES}) | stock.TOOL_NAMES | apps.TOOL_NAMES | computers_tools.TOOL_NAMES | flow_make.TOOL_NAMES | machines.TOOL_NAMES | frozenset(company.TOOL_NAMES) | frozenset(outputs.TOOL_NAMES) | GATHER_NAMES | plan_book.TOOL_NAMES | netie_loop.TOOL_NAMES | docs_store.TOOL_NAMES | mail.TOOL_NAMES | calendar_store.TOOL_NAMES | tables_store.TOOL_NAMES | web_find.TOOL_NAMES | skills_store.TOOL_NAMES | past_work.TOOL_NAMES | film.TOOL_NAMES | jobs.TOOL_NAMES
_gather: gather.GatherStore | None = None


def _say_figures(wanted: str) -> str:
    space = os.environ.get(SPACE_ENV, "").strip()
    if not space or not business_ask.configured():
        return "DENIED: no company data is loaded yet"
    try:
        view = _views.get(space)
    except OutputError as exc:
        return f"DENIED: {exc}"
    tiles = {t["id"]: t for t in view.get("tiles") or [] if isinstance(t.get("id"), str)}
    if not wanted:
        lines = [
            f"{i}: {t['title']} ({'ready' if t['status'] == 'ok' else 'not ready, needs ' + str(t.get('needs') or '')})"
            for i, t in tiles.items()
        ]
        return "Figures, read " + view["read_at"][:10] + ":\n" + "\n".join(lines) + _at_a_glance(tiles.values())
    several = [w for w in re.split(r"[,\s]+", wanted) if w]
    if len(several) > 1 and len(several) <= 6 and all(w in tiles for w in several):
        share = business_ask.OUT_CHARS // len(several) - 60
        said = {w: _say_one(w, tiles, view) for w in several}
        return "\n\n".join(t if len(t) <= share else f"{t[:share]}\n(cut here: ask for {w} alone)" for w, t in said.items())
    return _say_one(wanted, tiles, view)


#: Rows of each figure that come with the list, so that most questions need one look and not one for each figure.
GLANCE_ROWS, GLANCE_CHARS = 8, 5000


def _at_a_glance(tiles: Iterable[dict[str, Any]]) -> str:
    out, left = "", GLANCE_CHARS
    for tile in tiles:
        rows = tile.get("rows") or []
        if tile.get("status") != "ok" or not rows:
            continue
        some = rows[-GLANCE_ROWS:] if tile.get("kind") == "series" else rows[:GLANCE_ROWS]
        cut = f" ({'the last' if tile.get('kind') == 'series' else 'the first'} {len(some)} of {tile.get('row_count') or len(rows)} rows, ask for {tile['id']} to see all)" if len(some) < int(tile.get("row_count") or len(rows)) else ""
        currency = f", in {tile['currency']}" if tile.get("currency") else ""
        notes = "".join(f"\nNote: {w}" for w in tile.get("left_out") or [])
        text = f"\n\n{tile['id']}: {tile['title']}{currency}{cut}. What it counts: {tile.get('question')}{notes}{business_ask._table(some)}"
        if len(text) <= left:  # a figure is given whole or not at all: half a table reads like a whole one
            out, left = out + text, left - len(text)
    return out


def _say_one(wanted: str, tiles: dict[str, dict[str, Any]], view: dict[str, Any]) -> str:
    tile = tiles.get(wanted)
    if tile is None:
        return f"DENIED: no figure called {wanted[:60]}. Leave figure empty for the list."
    if tile["status"] != "ok":
        return f"NO ANSWER: {tile['title']} is not ready. It needs {tile.get('needs') or 'more data'}."
    notes = "".join(f"\nNote: {w}" for w in tile.get("left_out") or [])
    money = f" Amounts are in {tile['currency']}." if tile.get("currency") else ""
    return (
        f"{tile['title']}, read {view['read_at'][:10]}.{money}\nWhat it counts: {tile.get('question')}{notes}"
        + business_ask._table(tile["rows"])
    )[: business_ask.OUT_CHARS]


def specs() -> list[dict[str, Any]]:
    """Tools a customer's helper is offered. Figures need a connected space."""
    if _gather is None:
        return []
    figures = [FIGURES_SPEC, *outputs.TOOLS, *film.TOOLS] if business_ask.configured() else []
    return [*company.TOOLS, *plan_book.TOOLS, *docs_store.TOOLS, *mail.TOOLS, *calendar_store.TOOLS, *tables_store.TOOLS, *stock.TOOLS, *apps.TOOLS, *computers_tools.specs(), *flow_make.TOOLS, *machines.offered(), *web_find.specs(), *past_work.TOOLS, *gather.SPECS, *figures]


def run_tool(name: str, args: dict[str, Any], who: str, company_id: str | None = None) -> str:
    """``company_id`` is the company the helper works for. Its work never lands in another one."""
    with companies.SWITCH:
        if company_id and company_id != companies.current():
            return f"DENIED: {companies.NOT_YOURS}"
    if (person := signin.current()) is not None and not person.money:
        return f"DENIED: {access.NO_MONEY}"
    if name in TOOL_NAMES and shared.seen_by(name, args) == shared.COMPANY and shared.owner_here():
        return shared.hold(name, args, who)
    return _do(name, args, who)


def _with_offer(done: str, line: str) -> str:
    """ "You made something like this before", once, beside what the tool says."""
    return f"{done}\nTell the person this one line too: {line}" if line and not done.startswith("DENIED") else done


def _do(name: str, args: dict[str, Any], who: str) -> str:
    """Run it, with no question before it: in a private thread only ``shared.act`` comes here for what the company sees."""
    if name == FIGURES:
        return _say_figures(str(args.get("figure") or "").strip())
    if name in outputs.TOOL_NAMES:
        line = past_work.offer(name, args)
        with outputs.private("" if outputs.giver() else netie_loop.owner_here()):
            return _with_offer(outputs.run_tool(name, args, who), line)
    if name in mail.TOOL_NAMES:
        return mail.run_tool(name, args, who)
    if name in jobs.TOOL_NAMES:
        return jobs.run_tool(name, args, who)
    if name in film.TOOL_NAMES:
        with outputs.private("" if outputs.giver() else netie_loop.owner_here()):
            return film.run_tool(name, args, who)
    if name in past_work.TOOL_NAMES:
        return past_work.run_tool(name, args, who)
    if name in skills_store.TOOL_NAMES:
        return skills_store.run_tool(name, args, who)
    if name in web_find.TOOL_NAMES:
        return web_find.run_tool(name, args, who)
    if name in flow_make.TOOL_NAMES:
        return flow_make.run_tool(name, args, who)
    if name in machines.TOOL_NAMES:
        return machines.run_tool(name, args, who)
    if name in computers_tools.TOOL_NAMES:
        return computers_tools.run_tool(name, args, who)
    if name in apps.TOOL_NAMES:
        with outputs.private("" if outputs.giver() else netie_loop.owner_here()):
            return apps.run_tool(name, args, who)
    if name in stock.TOOL_NAMES:
        return stock.run_tool(name, args, who)
    if name in tables_store.TOOL_NAMES:
        return tables_store.run_tool(name, args, who)
    if name in calendar_store.TOOL_NAMES:
        return calendar_store.run_tool(name, args, who)
    if name in docs_store.TOOL_NAMES:
        line = past_work.offer(name, args)  # looked up before the new one is there
        return _with_offer(docs_store.run_tool(name, args, who), line)
    if name in netie_loop.TOOL_NAMES:
        return netie_loop.run_tool(name, args, who)
    if name in plan_book.TOOL_NAMES:
        return plan_book.run_tool(name, args, who)
    if name in GATHER_NAMES:
        return gather.run_tool(_gather, name, args, company_id=companies.current()) if _gather else "DENIED: nothing is set up yet"
    return company.run_tool(name, args, who)


def _give_to(crew: CrewApp) -> Callable[[str, str], str]:
    """A job for a helper from an automation, the same way a routine gives one. What went wrong, or nothing."""

    def give(space_id: str, words: str) -> str:
        loop = netie_loop.event_loop()
        if loop is None:
            return "Netie is just starting"
        if not companies.is_open(crew.store, space_id):
            return "its company is not the open one"
        if crew.runtime._space_run.get(space_id):
            raise RuntimeError("busy")  # tried again at the next turns
        got = asyncio.run_coroutine_threadsafe(crew.runtime.on_user_message(space_id, words), loop).result(30)
        return str(got.get("error") or "")

    return give


def account_facts(account_id: str) -> dict[str, Any] | None:
    """What an email draft may use about one customer. Amounts are not in this record."""
    store = company.default_store()
    try:
        told = store.story(account_id)
    except company.CompanyError:
        return None
    person = next((p for p in told["people"] if p.get("email")), next(iter(told["people"]), {}))
    deal = next((d for d in told["deals"] if d.get("stage") not in {"won", "lost"}), {})
    facts = {
        "name": told["account"].get("name"),
        "contact": person.get("name"),
        "email": person.get("email") or told["account"].get("email"),
        "topic": deal.get("title"),
        "next_step": deal.get("next_step"),
    }
    return {k: v for k, v in facts.items() if v}


def _audit(who: str, action: str, subject: str, result: str, detail: Any = None) -> None:
    activity.record(who, action, subject, result, detail if isinstance(detail, dict) else {"note": detail or ""})


# -- which company is open ---------------------------------------------------


def open_company(crew: CrewApp, space_id: str, *, chosen: bool = False) -> None:
    """Everything is made ready first and changed together, so a failure leaves the old company open."""
    data_dir = crew.settings.data_dir
    with companies.SWITCH:
        known = companies.first(data_dir)
        folder = companies.folder(data_dir, space_id)
        new = not (folder / "company.db").exists()
        record, files, docs = company.prepare(folder), outputs.prepare(folder), docs_routes.prepare(folder)
        calendar = calendar_store.prepare(folder)
        tables = tables_store.prepare(folder)
        goods = stock.prepare(folder)
        bills = billing.prepare(folder)
        pages = apps_routes.prepare(folder)
        flows = flow_make.prepare(folder)
        plant = machines.prepare(folder)
        online = web_routes.prepare(folder)
        past, star = past_work.prepare(folder), north_star.prepare(folder)
        edition.born(folder, new)
        flow_make.put(flows)  # first: a step that runs is let to its end while everything it reads and writes is still its own company's
        if not known:  # once: later chats say themselves which company they are for
            companies.stamp_chats(crew.store, companies.first(data_dir))
        if space_id and chosen:  # the one in the settings is only a start, not this copy's company
            companies.write_json(companies.space_file(data_dir), {"space_id": space_id})
        if space_id:
            os.environ[SPACE_ENV] = space_id
        company.put(record)
        outputs.put(files)
        docs_routes.put(docs)
        web_routes.put(online)
        past_work.put(past)
        north_star.put(star)
        tables_store.put(tables)
        stock.put(goods)
        billing.put(bills)
        machines.put(plant)
        apps_routes.put(pages)
        calendar_store.put(calendar)  # after the docs: the search it is found by belongs to them


def restore_space(data_dir: Path) -> None:
    """After a restart, the space the person loaded wins over the one in the settings."""
    kept = companies.saved_space(data_dir)
    if kept:
        os.environ[SPACE_ENV] = kept
    elif companies.space_file(data_dir).exists():
        log.warning("company_space.json cannot be read; using %s", SPACE_ENV)


# -- the business figures ---------------------------------------------------


class _Views:
    """The last figures read for a space. Reading them all again takes about ten seconds.

    A page gets the kept copy at once, with ``read_at`` so its age shows. A copy older than
    ``FRESH_S`` is renewed behind the page; one older than ``OLD_S`` is never shown.
    """

    FRESH_S = 60
    OLD_S = 900

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.kept: dict[str, tuple[float, dict[str, Any]]] = {}
        self.renewing: set[str] = set()

    def get(self, space_id: str, *, now: bool = False) -> dict[str, Any]:
        with self.lock:
            at, view = self.kept.get(space_id, (0.0, {}))
            age = time.time() - at
            if view and age < self.OLD_S and not now:
                if age > self.FRESH_S and space_id not in self.renewing:
                    self.renewing.add(space_id)
                    threading.Thread(target=self._renew, args=(space_id,), daemon=True).start()
                return view
        return self._read(space_id)

    def peek(self, space_id: str) -> dict[str, Any] | None:
        """The kept copy, or None at once while a new one is read behind the page. For a line of text that may not wait ten seconds."""
        with self.lock:
            at, view = self.kept.get(space_id, (0.0, {}))
            age = time.time() - at
            if age > self.FRESH_S and space_id and space_id not in self.renewing:
                self.renewing.add(space_id)
                threading.Thread(target=self._renew, args=(space_id,), daemon=True).start()
        return view if view and age < self.OLD_S else None

    def held(self, space_id: str) -> dict[str, Any]:
        """The last copy, however old, and nothing is read for it: enough for what stays the same, such as what a figure asks."""
        with self.lock:
            return self.kept.get(space_id, (0.0, {}))[1]

    def _read(self, space_id: str) -> dict[str, Any]:
        at = time.time()
        view = {**outputs.fetch_view(space_id), "read_at": datetime.fromtimestamp(at, timezone.utc).isoformat()}
        with self.lock:
            if self.kept.get(space_id, (0.0, {}))[0] <= at:
                self.kept[space_id] = (at, view)
        return view

    def _renew(self, space_id: str) -> None:
        try:
            self._read(space_id)
        except OutputError as exc:
            log.warning("figures were not renewed: %s", exc)
        finally:
            with self.lock:
                self.renewing.discard(space_id)


_views = _Views()


def held(space_id: str) -> dict[str, Any]:
    """The figures as they were read last. Never waits and never asks DMS."""
    return _views.held(space_id)


class _Build:
    """Works each figure out once, a few at a time. One build runs at a time."""

    def __init__(self, views: _Views) -> None:
        self.views = views
        self.lock = threading.Lock()
        self.state: dict[str, Any] = {"running": False, "done": 0, "total": 0, "problems": 0, "space_id": ""}

    def start(self, space_id: str, tiles: list[str]) -> dict[str, Any]:
        with self.lock:
            if self.state["running"]:
                return dict(self.state)
            self.state = {"running": True, "done": 0, "total": len(tiles), "problems": 0, "space_id": space_id}
        threading.Thread(target=self._run, args=(space_id, tiles), daemon=True).start()
        return self.now()

    def now(self) -> dict[str, Any]:
        with self.lock:
            return dict(self.state)

    def _one(self, space_id: str, tile_id: str) -> None:
        ok = False
        for _ in range(2):  # the model can slip once on a question it can answer
            try:
                code, data, _kind = outputs._call(
                    "CREW_DMS_URL", f"/v1/business/{space_id}/tiles/{tile_id}/fit", "The business data", {}, 240
                )
            except OutputError as exc:
                log.warning("figure %s: %s", tile_id, exc)
                continue
            ok = code < 300
            if ok and (outputs._json(data) or {}).get("status") not in {"misfit", "model_unavailable"}:
                break
        with self.lock:
            self.state["done"] += 1
            self.state["problems"] += not ok

    def _run(self, space_id: str, tiles: list[str]) -> None:
        try:
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(lambda t: self._one(space_id, t), tiles))
            outputs._call("CREW_DMS_URL", f"/v1/business/{space_id}/insights", "The business data", {}, 240)
            self.views.get(space_id, now=True)
        except Exception as exc:  # the page shows the count; a dead thread must not leave it "running"
            log.warning("figures: %s", exc)
        finally:
            with self.lock:
                self.state["running"] = False


class ServiceIn(BaseModel):
    service: str = Field(max_length=40)
    values: dict[str, str]
    keep: bool = False


class TemplateIn(BaseModel):
    template: str = Field(max_length=40)


class SpaceIn(BaseModel):
    space_id: str = Field(max_length=128)


def _customer_only() -> None:
    from CortexOS.crew.bots import customer_mode

    if not customer_mode():
        raise HTTPException(404, "Not found")


def _space() -> str:
    space = os.environ.get(SPACE_ENV, "").strip()
    if not space or not business_ask.configured():
        raise HTTPException(409, "No company data is loaded yet. Open Set up first.")
    return space


def build_company_app(crew: CrewApp, vault: gather_services.Vault | None = None) -> APIRouter:
    """``vault`` keeps the keys of online services that stay connected. Without it they are read once."""
    from CortexOS.crew import one_inbox_routes
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.billing_routes import build_billing_router
    from CortexOS.crew.bills_routes import build_bills_router
    from CortexOS.crew.calendar_routes import build_calendar_router
    from CortexOS.crew.care_routes import build_care_router
    from CortexOS.crew.check_routes import build_check_router
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.computers_routes import build_computers_router
    from CortexOS.crew.day_routes import build_day_router
    from CortexOS.crew.factory_routes import build_factory_router
    from CortexOS.crew.film_routes import build_film_router
    from CortexOS.crew.flow_routes import build_flow_router
    from CortexOS.crew.gather_routes import build_gather_router
    from CortexOS.crew.jobs_routes import build_jobs_router
    from CortexOS.crew.links_routes import build_links_router
    from CortexOS.crew.machines_routes import build_machines_router
    from CortexOS.crew.mail_routes import build_mail_router
    from CortexOS.crew.meetings_routes import build_meetings_router
    from CortexOS.crew.netie_routes import build_netie_router
    from CortexOS.crew.outputs_routes import build_outputs_router
    from CortexOS.crew.past_routes import build_past_router
    from CortexOS.crew.phone_push_routes import build_push_router
    from CortexOS.crew.plan_routes import build_plan_router
    from CortexOS.crew.stock_routes import build_stock_router
    from CortexOS.crew.suite import build_suite_router
    from CortexOS.crew.tables_routes import build_tables_router
    from CortexOS.crew.team_room import build_team_router
    from CortexOS.crew.trail_routes import build_trail_router

    global _gather, _views
    shared.configure(crew)
    from CortexOS.crew import yourdata_routes

    data_dir = crew.settings.data_dir
    edition.born(data_dir, not (data_dir / "company.db").exists())  # asked before anything makes the record
    store = _gather = gather.GatherStore(data_dir, _audit, vault)
    views = _views = _Views()
    build = _Build(views)
    whole = APIRouter()
    own = APIRouter(prefix="/crew", dependencies=[Depends(_customer_only)])

    from CortexOS.crew.bots import customer_mode

    if customer_mode():
        restore_space(data_dir)
        if business_ask.configured():  # so the first visit after a restart does not wait
            threading.Thread(target=views._renew, args=(os.environ[SPACE_ENV].strip(),), daemon=True).start()

    # Added before the company routes: those also answer /crew/company/{kind}.
    @own.get("/company/numbers")
    def numbers() -> dict[str, Any]:
        space = _space()
        try:
            view = views.get(space)
        except OutputError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        return {**view, "space_id": space, "building": build.now()}

    @own.post("/company/numbers/build")
    def build_numbers() -> dict[str, Any]:
        view = numbers()
        todo = [t["id"] for t in view["tiles"] if t.get("status") != "ok" and isinstance(t.get("id"), str)]
        started = build.start(view["space_id"], todo)
        _audit("person", "worked out figures", "business figures", "started", {"figures": len(todo)})
        return started

    @own.post("/company/numbers/template")
    def choose_template(body: TemplateIn) -> dict[str, Any]:
        """Which page of figures this company uses. What was worked out for the other one is kept."""
        space = _space()
        try:
            code, data, _kind = outputs._call(
                "CREW_DMS_URL", f"/v1/business/{space}/template", "The business data", {"template": body.template}
            )
            if code >= 300:
                raise OutputError("That page could not be chosen.", status=422 if code < 500 else 502)
            views.get(space, now=True)
        except OutputError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        _audit("person", "chose the figures page", body.template, "ok")
        return outputs._json(data) or {}

    @own.put("/company/space")
    def choose_space(body: SpaceIn) -> dict[str, Any]:
        if companies.refuses(data_dir, body.space_id):
            raise HTTPException(409, companies.ONE_ONLY)
        try:
            views.get(body.space_id, now=True)  # it must exist before we point everything at it
            open_company(crew, body.space_id, chosen=True)
        except (OutputError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, sqlite3.Error):
            log.exception("company %s could not be opened", body.space_id)
            raise HTTPException(500, "That company's record could not be opened. You are still in the one before.") from None
        _audit("person", "chose the company data", body.space_id, "ok")
        return {"space_id": body.space_id}

    activity_router = build_activity_router(crew)
    company_router = build_company_router(crew)
    gather_router = build_gather_router(crew, store)

    @own.get("/gather/services")
    def services() -> list[dict[str, Any]]:
        return connections.catalogue()

    @own.post("/gather/{setup_id}/service")
    def service(setup_id: str, body: ServiceIn) -> dict[str, Any]:
        try:
            got = gather_services.connect(store, setup_id, body.service, body.values, body.keep)
        except connections.ConnectionProblem as exc:
            _audit("person", "connected a service", body.service[:40], "failed")
            raise HTTPException(422, str(exc)) from None
        except gather.GatherError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        _audit("person", "connected a service", body.service, "ok", got["rows"])
        return got

    whole.include_router(own)
    whole.include_router(edition.build_edition_router(data_dir))
    whole.include_router(yourdata_routes.build_data_router(data_dir, _audit))
    whole.include_router(build_care_router(crew))
    whole.include_router(build_team_router(crew))
    whole.include_router(activity_router)
    whole.include_router(company_router)
    whole.include_router(build_plan_router(crew))
    whole.include_router(build_netie_router(crew))
    def figures() -> dict[str, Any] | None:
        return views.get(os.environ[SPACE_ENV].strip()) if business_ask.configured() else None

    whole.include_router(build_links_router(crew, figures=lambda: views.peek(os.environ.get(SPACE_ENV, "").strip()) if business_ask.configured() else None, gathered=lambda: store))
    whole.include_router(build_check_router(crew, figures=figures))
    whole.include_router(docs_routes.build_docs_router(crew, figures=figures, gathered=lambda: store))
    whole.include_router(build_calendar_router(crew))
    whole.include_router(build_tables_router(crew))
    whole.include_router(build_stock_router(crew))
    whole.include_router(build_machines_router(crew))
    whole.include_router(build_billing_router(crew))
    whole.include_router(build_bills_router())
    whole.include_router(build_factory_router(crew))  # after the three it fills: each has its folder by now
    whole.include_router(build_meetings_router(crew))
    whole.include_router(build_day_router(crew))
    whole.include_router(build_flow_router(crew))
    when.hands(lambda: [{"id": b["id"], "name": b["name"]} for b in bots.BotStore(crew.store).bots()], _give_to(crew))
    whole.include_router(build_computers_router(crew, clock=customer_mode()))
    whole.include_router(web_routes.build_web_router(crew))
    whole.include_router(skills_routes.build_skills_router(crew))
    whole.include_router(build_past_router(crew, figures=figures))
    whole.include_router(gather_router)
    whole.include_router(build_outputs_router(crew, audit=_audit, account=account_facts))
    whole.include_router(apps_routes.build_apps_router(crew, view=figures))
    whole.include_router(build_trail_router(crew))
    whole.include_router(build_jobs_router(crew))
    whole.include_router(build_suite_router(crew))
    whole.include_router(build_push_router(crew))
    whole.include_router(build_film_router(crew, daily=customer_mode()))
    whole.include_router(build_mail_router(crew, view=lambda: views.get(_space()), gather=lambda: store, docs=docs_routes.keep_file))
    one_inbox_routes.mount(whole, crew)  # WhatsApp in and the one inbox, behind CREW_CHANNELS=1
    if customer_mode():
        bots.BotStore(crew.store)  # its table must be there before chats are given to a company
        open_company(crew, companies.current())
    return whole
