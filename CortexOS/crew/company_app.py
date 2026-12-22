"""Joins the parts of the company app (docs/COMPANY_APP.md) to one Crew.

It owns three things the parts leave open: which DMS space this company uses, the
business figures passed through from DMS, and online services fed into ``gather``.
Everything here answers in customer mode only.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from CortexOS.crew import (
    activity,
    business_ask,
    company,
    connections,
    gather,
    gather_services,
    outputs,
)
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

_SPACE = re.compile(r"[A-Za-z0-9_-]{1,128}")
SPACE_ENV = "CREW_DMS_SPACE"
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
            "Leave figure empty for the list with its state, or give one id for its rows."
        ),
        "parameters": {"type": "object", "properties": {"figure": {"type": "string"}}, "required": []},
    },
}
TOOL_NAMES = frozenset({FIGURES}) | frozenset(company.TOOL_NAMES) | frozenset(outputs.TOOL_NAMES) | GATHER_NAMES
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
        return "Figures, read " + view["read_at"][:10] + ":\n" + "\n".join(lines)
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
    figures = [FIGURES_SPEC, *outputs.TOOLS] if business_ask.configured() else []
    return [*company.TOOLS, *gather.SPECS, *figures]


def run_tool(name: str, args: dict[str, Any], who: str) -> str:
    if name == FIGURES:
        return _say_figures(str(args.get("figure") or "").strip())
    if name in GATHER_NAMES:
        return gather.run_tool(_gather, name, args) if _gather else "DENIED: nothing is set up yet"
    return (company if name in company.TOOL_NAMES else outputs).run_tool(name, args, who)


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


# -- which space this company uses -----------------------------------------


def _space_file(data_dir: Path) -> Path:
    return data_dir / "company_space.json"


def use_space(data_dir: Path, space_id: str) -> None:
    """Remember it, and tell every part: they all read ``CREW_DMS_SPACE``."""
    if not _SPACE.fullmatch(space_id):
        raise ValueError("That is not a data space.")
    fd, temp = tempfile.mkstemp(dir=data_dir, prefix="space-")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump({"space_id": space_id}, out)
    os.replace(temp, _space_file(data_dir))
    os.environ[SPACE_ENV] = space_id


def restore_space(data_dir: Path) -> None:
    """After a restart, the space the person loaded wins over the one in the settings."""
    try:
        kept = str(json.loads(_space_file(data_dir).read_text(encoding="utf-8"))["space_id"])
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("company_space.json cannot be read; using %s", SPACE_ENV)
        return
    if _SPACE.fullmatch(kept):
        os.environ[SPACE_ENV] = kept


# -- each company's own record ----------------------------------------------


def company_folder(data_dir: Path, space_id: str) -> Path:
    """Where one company's customers, deals, tasks, files and brand live. Never shared with another.

    The first company of an install made before this keeps the folder it already had.
    """
    home = data_dir / "companies"
    first = home / "first.json"
    if not first.is_file():
        home.mkdir(parents=True, exist_ok=True)
        owner = _read_into(data_dir / "company.db") or space_id if (data_dir / "company.db").is_file() else ""
        if not owner and not space_id:
            return data_dir
        first.write_text(json.dumps({"space_id": owner or space_id}), encoding="utf-8")
    if not space_id or json.loads(first.read_text(encoding="utf-8")).get("space_id") == space_id:
        return data_dir
    if not _SPACE.fullmatch(space_id):
        raise ValueError("That is not a data space.")
    folder = home / space_id
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _read_into(record: Path) -> str:
    """The data space an older record was filled from, or nothing."""
    try:
        with closing(sqlite3.connect(f"{record.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
            row = db.execute("SELECT space_id FROM imports ORDER BY made_at DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0]) if row else ""


def open_company(data_dir: Path, space_id: str) -> None:
    folder = company_folder(data_dir, space_id)
    company.open_company(folder)
    outputs.open_company(folder)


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
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.gather_routes import build_gather_router
    from CortexOS.crew.outputs_routes import build_outputs_router
    from CortexOS.crew.team_room import build_team_router

    global _gather, _views
    data_dir = crew.settings.data_dir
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
        try:
            views.get(body.space_id, now=True)  # it must exist before we point everything at it
            use_space(data_dir, body.space_id)
            open_company(data_dir, body.space_id)
        except (OutputError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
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
    whole.include_router(build_team_router(crew))
    whole.include_router(activity_router)
    whole.include_router(company_router)
    whole.include_router(gather_router)
    whole.include_router(build_outputs_router(crew, audit=_audit, account=account_facts))
    if customer_mode():
        open_company(data_dir, os.environ.get(SPACE_ENV, "").strip())
    return whole
