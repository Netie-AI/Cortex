"""The Flows pages on their own, with the real stores and a made-up company.

    python -m tests.crew_flow_dev --port 18821 [--empty] [--many 5000] [--model]

Until the pages are joined to the app, this puts Flows in the rail by itself. ``--model`` answers with the stand-in of
``tests/crew_flow_set.py``: it knows the sentences of the set and nothing else. Every name is invented.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests import crew_tables_dev
from tests.crew_docs_dev import CSP, TYPES, UI
from tests.crew_netie_fake import SGT, SPACE, Clock, Dms

ICON = "M3.5 5h6v5h-6zM14.500 14h6v5h-6zM9.500 7.500H13a2 2 0 0 1 2 2V14"
READY = ["Every Friday at 8:00, look at the late jobs, let me choose, write one line to each customer, and show me", "Every Monday at 9:00, list the customers who owe us money, biggest first", "Every weekday at 7:00, show me today's calendar and the tasks due today"]


def seed(many: int = 0) -> dict[str, Any]:
    """The company of the tables page, with work that is late and three drawings."""
    from CortexOS.crew import calendar_store, company, flow_make
    from CortexOS.crew.netie_brain import ALONE, Person

    out: dict[str, Any] = dict(crew_tables_dev.seed(many))
    book, today = company.default_store(), flow_make.current().today()
    ids = [i for i, _ in book._names()]
    for n, (title, away) in enumerate([("Deliver 40 pallets", -4), ("Repair the freezer door", -2), ("Label the new racks", -1), ("Call about the contract", 0), ("Count bay 3", 0), ("Send the price list", 6)]):
        book.create("tasks", {"title": title, "due_on": (today + timedelta(days=away)).isoformat(), "owner": ["Farid", "Mei", "Jonas"][n % 3], "account_id": ids[n % len(ids)]}, "person")
    book.create("projects", {"title": "Cold store in bay 3", "account_id": ids[0], "status": "active"}, "person")
    book.create("people", {"name": "Hana (made up)", "account_id": ids[0], "role": "Buyer"}, "person")
    book.create("deals", {"title": "Night shift, trial month", "account_id": ids[1], "stage": "talking", "amount": "9000", "currency": "MYR"}, "person")
    me = calendar_store.Person(ALONE, ALONE, "owner")
    for title, hour, day in (("Truck from the port", 9, 0), ("Walk through bay 3", 14, 0), ("Price talk with Northgate", 11, 1)):
        at = datetime.combine(today + timedelta(days=day), datetime.min.time()).replace(hour=hour)
        calendar_store.current().new({"title": title, "start": at.isoformat(timespec="minutes"), "end": (at + timedelta(hours=1)).isoformat(timespec="minutes"), "about": f"accounts/{ids[0]}" if day else ""}, me)
    flows, who = flow_make.current(), Person(ALONE, ALONE)
    for say in READY:
        got = flows.draw(say, who)
        flows.keep(got["id"], got["tick"], who)
        out.setdefault("flows", []).append(got["id"])
    if many:
        for n in range(min(many // 20, 250)):
            got = flows.draw(f"Every Monday at {n % 12 + 6}:00, list the late jobs", who)
            flows.keep(got["id"], got["tick"], who)
        with book._lock:
            book._db.execute("BEGIN")
            stamp = "2026-01-01T00:00:00+00:00"
            for n in range(many):
                book._db.execute("INSERT INTO accounts (id, num, name, status, version, created_at, created_by, updated_at, updated_by) VALUES (?, ?, ?, 'customer', 1, ?, 'person', ?, 'person')", (f"A-{9000 + n}", 9000 + n, f"Company {n} (made up)", stamp, stamp))
            book._db.execute("COMMIT")
    return out


def app(folder: Path, model: Callable[[str, str, int], str] | None = None, *, dms: bool = True) -> FastAPI:
    from CortexOS.crew import calendar_store, flow_make, netie_brain, netie_loop, outputs, past_work
    from CortexOS.crew.company_app import account_facts
    from CortexOS.crew.flow_routes import build_flow_router

    os.environ["CREW_AUDIENCE"] = "customer"
    if dms:
        world = Dms(Clock(datetime.now(SGT)))
        os.environ |= {"CREW_DMS_URL": world.base, "CREW_DMS_SPACE": SPACE, "CREW_DECK_URL": world.base}
    made = crew_tables_dev.app(folder)
    crew = made.state.crew
    netie_brain.configure(folder)
    calendar_store.configure(folder)
    past_work.configure(folder)
    outputs.configure(folder, account=account_facts)
    netie_loop.configure(None, None)
    crew.runtime = None
    made.include_router(build_flow_router(crew))
    if model is not None:
        flow_make.current().ask = lambda: model
    if dms:
        made.state.dms = world

    @made.middleware("http")
    async def with_flows(request: Any, go: Any) -> Any:
        if request.url.path != "/app":
            return await go(request)
        text = (UI / "app.html").read_text(encoding="utf-8")
        for name, icon in (("tables", crew_tables_dev.ICON), ("flows", ICON)):
            if f"/co-{name}.js" not in text:
                text = text.replace("</head>", f'<link rel="stylesheet" href="/co-{name}.css" /></head>')
                rail = f'<a href="#/{name}" data-page="{name}" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="{icon}" /></svg><span>{name.capitalize()}</span></a>'
                text = text.replace('<a href="#/trail"', rail + '<a href="#/trail"').replace("</body>", f'<script src="/co-{name}.js"></script></body>')
        return Response(text, media_type=TYPES[".html"], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def stand_in(system: str, user: str, most: int) -> str:
    """The model of the set, and plain words for a note or for lines."""
    from tests.crew_flow_set import SET

    body = json.loads(user)
    if "sentence" in body:
        case = next((c for c in SET if c.say == body["sentence"]), None)
        return json.dumps(case.model) if case else "I do not know that one."
    if system.startswith("You write one short note"):
        rows = body.get("rows") or []
        return f"There are {len(rows)} of them. The first is {next(iter(rows[0].values()))}." if rows else "There is nothing to report."
    if system.startswith("You write one short, friendly line"):
        return json.dumps({"lines": {n: f"Hello {r.get('customer') or 'there'}, a word about {r.get('what') or 'this'}. We are on it and will call you." for n, r in body["rows"].items()}})
    return "{}"


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18821)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    ask.add_argument("--model", action="store_true")
    got = ask.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder), stand_in if got.model else None, dms=not got.empty)
        at = {} if got.empty else seed(got.many)
        stop = threading.Event()

        def runner() -> None:
            from CortexOS.crew import flow_make

            while not stop.wait(5):
                flow_make.tick()

        threading.Thread(target=runner, daemon=True).start()
        print(json.dumps(at), flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")
        stop.set()


if __name__ == "__main__":
    main()
