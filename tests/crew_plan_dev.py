"""The plan page on its own, with the real record and the real arithmetic, and a made-up company.

    python -m tests.crew_plan_dev --port 18793 [--size 500] [--look FOLDER]

Until the page is joined to the app, this puts it in the rail by itself. ``--look`` is a copy
of the ui folder from the branch that owns the look; its files are used before ours. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import random
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"
# key, name, days, what it waits for, then other fields. Days in the past are done or half done.
COLD_STORE: list[tuple[str, str, int, str, dict[str, Any]]] = [
    ("permit", "Building permit from the council", 6, "", {"progress": 100, "owner": "Aina"}),
    ("order", "Order the cold room panels", 2, "", {"progress": 100, "owner": "me"}),
    ("clear", "Clear bay 3 and move the racks", 4, "", {"progress": 100, "owner": "Farid"}),
    ("floor", "Cut and level the floor", 5, "permit clear", {"progress": 60, "owner": "Farid"}),
    ("panels", "Panels arrive", 0, "order:FS+13", {}),
    ("pour", "Pour the insulated floor", 3, "floor", {"owner": "Farid"}),
    ("cure", "Floor cures", 5, "pour", {}),
    ("power", "Run the new power line", 6, "permit:FS+2", {"progress": 30, "owner": "Jonas"}),
    ("drain", "Drains and floor heating", 3, "floor:SS+3", {"owner": "Farid"}),
    ("walls", "Put up walls and ceiling", 6, "cure panels", {"owner": "Farid"}),
    ("door", "Fit the sliding doors", 2, "walls:FS-1", {"owner": "Farid"}),
    ("cooler", "Install the cooling units", 4, "walls:SS+3 power", {"owner": "Jonas"}),
    ("racks", "Racks for the cold room", 5, "door", {"owner": "Farid"}),
    ("alarm", "Temperature alarm and loggers", 2, "cooler:SS+2 power", {"owner": "Jonas"}),
    ("train", "Train the forklift drivers", 3, "racks:FF+1", {"owner": "Aina"}),
    ("cool", "Cool down and hold at -20", 4, "cooler door", {}),
    ("check", "Fire and safety check", 1, "racks alarm cool:FS+1", {"owner": "Aina"}),
    ("wms", "Set up cold bins in the stock system", 4, "", {"owner": "helper:Stock Helper"}),
    ("count", "Label the racks and test scans", 2, "racks wms", {"owner": "helper:Stock Helper"}),
    ("open", "Cold store open", 0, "check count train", {}),
    ("press", "Tell customers the opening date", 1, "check:SF+2", {"owner": "Aina"}),
    ("photos", "Photos for the website", 1, "", {"owner": "Aina"}),
]


def seed(size: int = 0) -> str:
    from CortexOS.crew import company, plan_book

    store = company.default_store()
    book = plan_book.PlanBook(store)
    today = book.today()
    if size:
        job = store.create("projects", {"title": f"A plan with {size} tasks", "status": "active"}, "person")["id"]
        rng = random.Random(3)
        verbs, things = ("Check", "Fit", "Order", "Paint", "Move", "Test", "Wire", "Pack"), ("bay", "rack line", "dock door", "panel", "office", "conveyor", "scanner", "light row")
        adds: list[dict[str, Any]] = []
        for n in range(size):
            links = [{"task": f"k{m}", "type": rng.choices(("FS", "SS", "FF", "SF"), (8, 1, 1, 0.2))[0], "lag": rng.choice((0, 0, 0, 1, 2))} for m in {n - rng.randint(1, 24) for _ in range(rng.choice((1, 1, 2, 2, 3)))} if m >= 0]
            adds.append({"key": f"k{n}", "title": f"{rng.choice(verbs)} {rng.choice(things)} {n + 1}", "days": rng.randint(1, 6), "project_id": job, "links": links})
        book.keep("person", job, [], adds, (today - timedelta(days=20)).isoformat())
        return job
    account = store.create("accounts", {"name": "Northgate Cold Storage (made up)", "status": "customer"}, "person")["id"]
    job = store.create("projects", {"title": "Cold store in bay 3", "status": "active", "account_id": account}, "person")["id"]
    other = store.create("projects", {"title": "Opening week", "status": "planned"}, "person")["id"]
    adds = []
    for key, name, days, waits, more in COLD_STORE:
        links = []
        for one in waits.split():
            pred, _, kind = one.partition(":")
            links.append({"task": pred, "type": kind[:2] or "FS", "lag": int(kind[2:] or 0)})
        adds.append({"key": key, "title": name, "days": days, "links": links, "project_id": job, **({"milestone": True} if not days else {}), **more})
    done = book.keep("person", job, [], adds, (today - timedelta(days=16)).isoformat())
    ids = done["made"]
    book.keep_baseline(job, "Agreed with the customer", "person")

    def now(key: str) -> dict[str, Any]:
        return store.get("tasks", ids[key])

    book.keep("person", job, [{"id": ids["floor"], "version": now("floor")["version"], "days": 7}, {"id": ids["open"], "version": now("open")["version"], "due_on": (today + timedelta(days=36)).isoformat()}])
    book.keep("person", other, [], [
        {"key": "a", "title": "Move the frozen stock in", "days": 3, "project_id": other, "links": [{"task": ids["open"]}]},
        {"key": "b", "title": "First customer visit", "days": 1, "project_id": other, "links": [{"task": "a", "type": "FS", "lag": 2}]},
    ])  # fmt: skip
    store.create("tasks", {"title": "Order more packing tape", "owner": "me"}, "person")
    book.propose("helper:Planner", job, "Start the racks in the finished half", "The doors only close the far end, so the racks near the dock can start two days before the doors are done.",
                 [{"id": ids["racks"], "links": [{"task": ids["door"], "type": "SS", "lag": 0}]}], [])  # fmt: skip
    return job


def app(folder: Path, look: Path | None = None) -> FastAPI:
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.plan_routes import build_plan_router

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder), store=None)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    @made.get("/crew/questions")
    @made.get("/crew/bots/kinds")
    def none() -> list[Any]:
        return []

    @made.get("/crew/mail/threads")
    @made.get("/crew/mail/drafts")
    def mails() -> dict[str, Any]:
        return {"items": [], "total": 0}

    @made.post("/crew/links/page")
    def links(body: dict[str, Any]) -> dict[str, Any]:
        return {"faces": {}, "found": [[] for _ in body.get("texts") or []]}

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    @made.get("/crew/bots/templates")
    def templates() -> list[Any]:
        return []

    @made.get("/crew/netie/dock")
    def dock() -> dict[str, Any]:
        return {"space_id": "", "mine": "", "several": False, "chats": [], "state": "still", "doing": "", "cards": [], "more": 0, "suggestions": [], "proposal": False, "company": ""}

    #: What Home's list and the shell ask of the parts that are not here.
    others: dict[str, dict[str, Any] | list[Any]] = {
        "calendar/bookings": {"bookings": []}, "calendar/start": {}, "calendar/suggestions": {"suggestions": []}, "company/numbers": {"tiles": []}, "computers/asks": {"asks": [], "can_change": True}, "film": {"items": []}, "flows": {"items": [], "needs_you": [], "can_change": True}, "flows/waiting": {"needs_you": [], "can_change": True}, "jobs": {"jobs": [], "counts": {}}, "suite": {"apps": []}, "push": {"can": False},
        "check/more": {"items": [], "total": 0, "lost": []}, "company/workspace": {"space": "", "edition": "business", "ask": False, "pins": None, "others": []},
        "machines/needs": {"machines": []}, "signin/me": {"needs_setup": False, "person": None}, "outputs/brand": {"name": "", "colors": [], "logo": ""},
        "netie/room": {}, "past/stopped": [], "stock/suggestions": {"suggestions": [], "can_change": True}, "web/research": {"items": []}, "web/state": {}, "when/notes": {"notes": []},
    }  # fmt: skip
    for path, empty in others.items():
        made.get("/crew/" + path)(lambda empty=empty: JSONResponse(empty))

    @made.get("/art/{name}")
    def art(name: str) -> Response:
        path = UI / "art" / name
        return Response(path.read_bytes(), media_type="image/png") if path.name == name and path.is_file() else Response(status_code=404)

    @made.get("/fonts/{name}")
    def letters(name: str) -> Response:
        path = UI / "fonts" / name
        return Response(path.read_bytes(), media_type="font/woff2") if path.name == name and path.suffix == ".woff2" and path.is_file() else Response(status_code=404)

    for router in (build_activity_router(crew), build_company_router(crew), build_plan_router(crew)):
        made.include_router(router)

    @made.get("/{name}")
    def file(name: str) -> Response:
        name = "app.html" if name == "app" else name
        folders = (UI,) if look is None or name.startswith("co-schedule") else (look, UI)
        path = next((p for p in (f / name for f in folders) if p.name == name and p.is_file()), None)
        if path is None or path.suffix not in TYPES:
            return Response(status_code=404)
        text = path.read_text(encoding="utf-8")
        if path.name == "app.html" and "/co-schedule.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-schedule.css" /></head>')
            link = '<a href="#/plan" data-page="plan"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h7M8 12h8M13 18h7" /></svg><span>Plan</span></a>'
            if 'href="#/plan"' not in text:
                text = text.replace('<a href="#/tasks"', link + '<a href="#/tasks"')
            text = text.replace("</body>", '<script src="/co-schedule.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18793)
    ask.add_argument("--size", type=int, default=0)
    ask.add_argument("--look", type=Path)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder), got.look)
        print(f"http://127.0.0.1:{got.port}/app#/plan?project={seed(got.size)}", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
