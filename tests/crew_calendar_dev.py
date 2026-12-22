"""The calendar on its own, with the real stores and a made-up company.

    python -m tests.crew_calendar_dev --port 18795 [--empty] [--many 5000] [--people] [--at 2027-01-06T11:20]

Until the pages are joined to the app, this puts Calendar in the rail by itself. ``--people`` signs in whoever the cookie
``who`` names: ann, ben or vic (a viewer). ``--at`` says what time it is
in Kuala Lumpur when it starts. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import random
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import Response

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'self'; base-uri 'none'"
PEOPLE = {"ann": ("p-ann", "Ann Lee", "owner"), "ben": ("p-ben", "Ben Tan", "member"), "vic": ("p-vic", "Vic Ong", "viewer")}
HOURS = {str(d): [["09:00", "12:30"], ["14:00", "17:30"]] for d in range(5)}


def set_clock(at: str) -> None:
    """From now on it is this time on the company's clock, and it goes on from there."""
    from CortexOS.crew import calendar_store

    away = calendar_store.to_utc(datetime.fromisoformat(at), calendar_store.zone(calendar_store.HOME)) - time.time()
    calendar_store.current().clock = lambda: time.time() + away


def monday() -> date:
    from CortexOS.crew import calendar_store

    now = calendar_store.to_wall(calendar_store.current().now(), calendar_store.zone(calendar_store.HOME)).date()
    return now - timedelta(days=now.weekday())


def seed(many: int = 0, *, people: bool = False) -> dict[str, Any]:
    from CortexOS.crew import calendar_store, company
    from CortexOS.crew.netie_brain import ALONE, Person

    store, book, me = calendar_store.current(), company.default_store(), Person(*PEOPLE["ann"]) if people else Person(ALONE, ALONE)
    week, today = monday(), calendar_store.to_wall(store.now(), calendar_store.zone(calendar_store.HOME)).date()

    def on(day: int, at: str) -> str:
        return f"{(week + timedelta(days=day)).isoformat()}T{at}"

    north = book.create("accounts", {"name": "Northgate Cold Storage (made up)", "status": "customer", "phone": "+60 3-5555 0101", "email": "hello@northgate.example"}, "person")["id"]
    book.create("accounts", {"name": "Kedai Maju (made up)", "status": "customer", "email": "maju@example.com"}, "person")
    book.create("tasks", {"title": "Send the invoice to Northgate", "due_on": (week + timedelta(days=2)).isoformat(), "account_id": north}, "person")
    book.create("tasks", {"title": "Renew the van insurance", "due_on": (today + timedelta(days=1)).isoformat()}, "person")
    ids = {"north": north}
    ids["visit"] = store.new({"title": "Site visit, cold room", "start": on(1, "10:00"), "end": on(1, "11:30"), "place": "Lot 12, Jalan Perusahaan", "about": f"accounts/{north}", "who": [{"id": me.id, "name": me.name}, {"name": "Farid"}], "note": "Bring the drawings of bay 3."}, me)["id"]
    ids["stand"] = store.new({"title": "Morning stock check", "start": on(-28, "08:30"), "end": on(-28, "09:00"), "repeat": {"every": "week", "days": [0, 2, 4]}}, me)["id"]
    store.new({"title": "Lunch with the bank", "start": on(3, "12:30"), "end": on(3, "14:00"), "place": "Kopitiam Selera"}, me)
    store.new({"title": "Dentist", "start": on(4, "16:00"), "end": on(4, "17:00"), "private": True}, me)
    store.new({"title": "Trade fair", "all_day": True, "start": (week + timedelta(days=8)).isoformat(), "end": (week + timedelta(days=10)).isoformat(), "place": "Hall 4"}, me)
    if people:
        ben, vic = Person(*PEOPLE["ben"]), Person(*PEOPLE["vic"])
        store.new({"title": "Deliver racks to Kedai Maju", "start": on(2, "09:00"), "end": on(2, "11:00"), "about": "accounts/A-2", "place": "Jalan Pasar 8"}, ben)
        store.new({"title": "Van service", "start": on(0, "14:00"), "end": on(0, "16:00"), "place": "Workshop"}, ben)
        store.new({"title": "Doctor", "start": on(4, "10:00"), "end": on(4, "11:30"), "private": True}, ben)
        store.new({"title": "Pack the winter order", "start": on(1, "13:00"), "end": on(1, "15:30")}, vic)
        store.new({"title": "Price talk", "start": on(2, "14:30"), "end": on(2, "15:30"), "who": [{"id": p, "name": n} for p, n, _ in PEOPLE.values()]}, me)
        store.new({"title": "Vic on leave", "all_day": True, "start": (week + timedelta(days=3)).isoformat(), "end": (week + timedelta(days=4)).isoformat()}, vic)
    page = store.keep_page({
        "title": "Site visit", "about": "We come to you, look at the place and measure. It costs nothing.", "place": "At your address", "contact": "+60 3-5555 0100", "minutes": 30, "hours": HOURS, "gap_after": 30, "ahead": 45, "most": 6,
        "questions": [{"label": "What do you want to store?", "type": "choice", "options": ["Dry goods", "Chilled", "Frozen"], "required": True}, {"label": "Your address", "type": "text"}],
    }, me)  # fmt: skip
    page = store.share(page["id"], True, me)
    ids |= {"page": page["id"], "link": page["link"]}
    q = [x["id"] for x in page["questions"]]
    free = store.free(page, today + timedelta(days=1), today + timedelta(days=20))
    starts = [t for day in list(free)[:4] for t in free[day]]
    if len(starts) > 9:
        store.book(page["link"], {"t": starts[3], "name": "Kedai Maju", "email": "maju@example.com", "phone": "+60 12-555 0199", q[0]: "Chilled", q[1]: "8 Jalan Pasar"}, "one", "10.0.0.1")
        store.book(page["link"], {"t": starts[9], "name": "Siti Aminah", "phone": "+60 12-555 0144", q[0]: "Frozen"}, "two", "10.0.0.2")
    store.suggest({"title": "Call Northgate about the opening date", "start": on(8, "10:00"), "end": on(8, "10:30"), "about": f"accounts/{north}", "why": "The visit was on Tuesday and nobody has called since."}, "helper:Sales Helper")
    if many:
        rng = random.Random(5)
        what = ("Deliver to", "Collect from", "Call", "Visit", "Count stock for", "Repair at", "Review with")
        whom = ("Northgate", "Kedai Maju", "Selat Foods", "Bay 3", "the office", "Farid", "the bank")
        with store.change() as db:
            for _ in range(many):
                day, hour = rng.randint(-200, 160), rng.choice((8, 9, 9, 10, 10, 11, 13, 14, 14, 15, 16, 17))
                start = datetime.combine(week + timedelta(days=day), datetime.min.time()) + timedelta(hours=hour, minutes=rng.choice((0, 0, 15, 30, 45)))
                body = {"title": f"{rng.choice(what)} {rng.choice(whom)}", "start": start.isoformat(timespec="minutes"), "end": (start + timedelta(minutes=rng.choice((30, 30, 45, 60, 90, 120)))).isoformat(timespec="minutes"), "about": f"accounts/{north}" if rng.random() < 0.25 else ""}
                store._put(db, store._fresh(calendar_store.check_event(body), me), me.name)
    return ids


def app(folder: Path, *, people: bool = False) -> FastAPI:
    from CortexOS.crew import outputs, signin
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.calendar_routes import build_calendar_router
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.docs_routes import build_docs_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI), store=CrewStore(folder / "crew.db"))
    made.state.crew = crew
    BotStore(crew.store)
    outputs.configure(folder)

    if people:

        @made.middleware("http")
        async def signed_in(request: Request, call_next: Any) -> Any:
            who = PEOPLE.get(request.cookies.get("who", ""))
            mark = signin._person.set(signin.Person(id=who[0], name=who[1], email="", role=who[2]) if who else None)
            try:
                return await call_next(request)
            finally:
                signin._person.reset(mark)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    @made.get("/crew/questions")
    @made.get("/crew/bots/kinds")
    @made.get("/crew/bots/templates")
    def none() -> list[Any]:
        return []

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    @made.get("/crew/outputs/files")
    def files() -> list[Any]:
        return outputs.current().files()

    calendar = build_calendar_router(crew, people=(lambda: [{"id": i, "name": n} for i, n, _ in PEOPLE.values()]) if people else None)
    for router in (build_activity_router(crew), build_company_router(crew), build_docs_router(crew), calendar):
        made.include_router(router)

    @made.get("/art/{name}")
    def art(name: str) -> Response:
        path = UI / "art" / name
        return Response(path.read_bytes(), media_type="image/png") if path.name == name and path.is_file() else Response(status_code=404)

    @made.get("/{name}")
    def file(name: str) -> Response:
        path = UI / ("app.html" if name == "app" else name)
        if path.name != (name if name != "app" else "app.html") or not path.is_file() or path.suffix not in TYPES:
            return Response(status_code=404)
        text = path.read_text(encoding="utf-8")
        if path.name == "app.html" and "/co-calendar.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-calendar.css" /></head>').replace("</body>", '<script src="/co-calendar.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18795)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    ask.add_argument("--people", action="store_true")
    ask.add_argument("--at", default="")
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder), people=got.people)
        if got.at:
            set_clock(got.at)
        at = {} if got.empty else seed(got.many, people=got.people)
        print(f"http://127.0.0.1:{got.port}/app#/calendar  booking page: http://127.0.0.1:{got.port}/book/{at.get('link', '')}", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
