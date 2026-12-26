"""The frame of Crew (Home, Search, Next, the menu, a phone) against the made-up company, with jobs put in by the browser.

The jobs engine (docs/JOBS.md) is built by another part at the same time, so the shapes of the contract are given here, in the
test, through Playwright routes: ``GET /crew/jobs``, ``GET /crew/jobs/next`` and ``GET /crew/company/workspace``. Every name is
made up. Used by ``tests/test_crew_frame_ui.py`` and ``tests/crew_frame_shots.py``.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tests.crew_company_fake import serve


def chrome() -> str | None:
    found = [os.environ.get("CREW_TEST_CHROME", ""), "/usr/bin/google-chrome", *map(str, Path("/opt/pw-browsers").glob("chromium-*/chrome-linux64/chrome"))]
    return next((p for p in found if p and Path(p).is_file()), None)


@contextmanager
def company(mode: str = "full") -> Iterator[str]:
    server = serve(mode=mode)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def step(key: str, title: str, state: str, who: str) -> dict[str, Any]:
    return {"key": key, "title": title, "brief": "", "out": "", "needs": [], "wave": 1, "who": {"id": who.lower(), "name": who}, "state": state, "now": "", "why": "", "files": [], "picked": None}


def job(jid: str, title: str, state: str, now: str = "", minutes: float = 12, steps: list[dict[str, Any]] | None = None, why: str = "") -> dict[str, Any]:
    steps = steps or []
    done = sum(1 for s in steps if s["state"] in ("done", "ready"))
    return {
        "id": jid, "title": title, "goal": title, "mode": "team", "state": state, "room": "", "private": False, "seal": "s-" + jid, "now": now, "why": why,
        "by": {"id": "me", "name": "Mei Lin"}, "lead": {"id": "netie", "name": "Netie"}, "made_at": ago(minutes + 1), "started_at": ago(minutes), "ended_at": ago(1) if state == "ready" else None, "changed_at": ago(1),
        "steps": steps, "progress": {"done": done, "all": len(steps)}, "asks": [], "result": {"words": "Three customers owe RM 41,200 together.", "files": [], "check": {"state": "passed", "looked": "12 figures, 2 files"}} if state == "ready" else None,
        "can": {"edit": state == "plan", "start": state == "plan", "stop": state in ("working", "checking"), "notes": False, "accept": state == "ready"}, "cost": {"tokens": 0, "seconds": 0}, "kind": "job", "open": "jobs/" + jid,
    }


RUNNING = [
    job("j1", "Chase the overdue invoices", "working", "Stock checker is reading stock.csv", 14, [step("a", "Read invoices", "done", "Ledger"), step("b", "Find who owes", "working", "Stock checker"), step("c", "Write the letters", "waiting", "Writer")]),
    job("j2", "Price list for Penang", "checking", "The checker reads the price list", 63, [step("a", "Gather prices", "done", "Buyer"), step("b", "Make the sheet", "checking", "Maker")]),
]
READY = job("j3", "Who to call this week", "ready", "", 40, [step("a", "Rank customers", "done", "Seller")])
DONE = job("j4", "Old report", "done", "", 300)


def jobs_body(jobs: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for j in jobs:
        counts[j["state"]] = counts.get(j["state"], 0) + 1
    return json.dumps({"jobs": jobs, "counts": counts, "read_at": ago(0)})


def tasks(n: int) -> list[dict[str, Any]]:
    late = (date.today() - timedelta(days=2)).isoformat()
    return [{"id": f"T-{900 + i}", "kind": "tasks", "title": f"Call back customer {i + 1}", "status": "todo", "priority": 0, "due_on": late, "owner": "me", "account_id": None, "blocked_by": [], "version": 1} for i in range(n)]


def at(path: str) -> Any:
    """A route for exactly this path, whatever the query."""
    return lambda url: urlsplit(url).path == path


def install(ctx: Any, *, jobs: list[dict[str, Any]] | None = None, nxt: Any = "absent", work: int | None = None, ask: bool = False, edition: str | None = None, quiet: bool = False, fresh: bool = False) -> None:
    """Routes for one browser context. work: so many late tasks and nothing else waits (0: nothing at all). quiet: no questions,
    no helpers asking and no drafts from Netie, so that Home holds only what the test put there. fresh: a new copy, with no
    customer and nothing that waits (use with the "empty" company, which has no figures)."""
    if fresh:
        work = 0
        ctx.route(at("/crew/company/accounts"), lambda r: r.fulfill(body=json.dumps({"items": [], "total": 0, "limit": 200, "offset": 0}), content_type="application/json") if r.request.method == "GET" else r.fallback())
    ctx.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    if jobs is not None:
        ctx.route(at("/crew/jobs"), lambda r: r.fulfill(body=jobs_body(jobs), content_type="application/json") if r.request.method == "GET" else r.fallback())
    if nxt != "absent":
        ctx.route(at("/crew/jobs/next"), lambda r: r.fulfill(body=json.dumps(nxt), content_type="application/json"))
    if work is not None:
        body = json.dumps({"date": date.today().isoformat(), "counts": {"overdue": work, "due_today": 0, "waiting_on_me": 0, "deals_no_next_step": 0}, "overdue": tasks(work), "due_today": [], "waiting_on_me": [], "deals_no_next_step": []})
        ctx.route(at("/crew/company/today"), lambda r: r.fulfill(body=body, content_type="application/json"))
    if quiet:
        ctx.route(at("/crew/questions"), lambda r: r.fulfill(body="[]", content_type="application/json"))
        ctx.route("**/ready-sample.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
        ctx.route(at("/crew/bots"), lambda r: r.fulfill(body="[]", content_type="application/json"))
        # the web part is not in the made-up company: closed, as for a person who may not use it
        ctx.route(at("/crew/web/state"), lambda r: r.fulfill(status=403, body=json.dumps({"detail": "closed"}), content_type="application/json"))
    if ask or edition:
        ws = json.dumps({"edition": edition or "business", "pins": [], "others": [], "space": "made_up", "ask": ask})
        ctx.route(at("/crew/company/workspace"), lambda r: r.fulfill(body=ws, content_type="application/json") if r.request.method == "GET" else r.fulfill(body=ws, content_type="application/json"))
