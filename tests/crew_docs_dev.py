"""The docs pages on their own, with the real stores and a made-up company.

    python -m tests.crew_docs_dev --port 18794 [--empty] [--many 5000]

Until the pages are joined to the app, this puts Docs in the rail by itself. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'self'; base-uri 'none'"
FIGURES = {
    "read_at": "2026-12-21T08:00:00+00:00", "currency": "MYR",
    "tiles": [
        {"id": "sales_by_month", "title": "Sales by month", "kind": "series", "status": "ok", "columns": ["month", "sales_rm"], "row_count": 3, "as_of": "2026-12-21",
         "rows": [{"month": "2026-10", "sales_rm": "184200.00"}, {"month": "2026-11", "sales_rm": "203950.40"}, {"month": "2026-12", "sales_rm": "91000.00"}]},
        {"id": "money_in_by_month", "title": "Money in by month", "kind": "series", "status": "ok", "columns": ["month", "amount_rm"], "row_count": 2, "as_of": "2026-12-21",
         "rows": [{"month": "2026-10", "amount_rm": "150000"}, {"month": "2026-11", "amount_rm": "171300"}]},
        {"id": "overdue_customers", "title": "Who is overdue", "kind": "table", "status": "ok", "columns": ["customer", "overdue_rm"], "row_count": 2,
         "rows": [{"customer": "Northgate", "overdue_rm": "1200"}, {"customer": "Selat", "overdue_rm": "800"}]},
    ],
}  # fmt: skip
PLAN = """The cold store in bay 3 opens in January. This page says what is left, who does it and what we tell customers. [Sales by month](netie:figures/sales_by_month) is the last full month.

## What is left

- [x] Building permit from the council
- [x] Order the cold room panels
- [ ] Run the new power line before the walls go up
- [ ] Fire and safety check, with the report sent to [Northgate Cold Storage (made up)](netie:accounts/A-1)

## Who does what

| Work | Who | Days | Cost |
| --- | --- | ---: | ---: |
| Pour the insulated floor | Farid | 3 | RM 18,400 |
| Install the cooling units | Jonas | 4 | RM 62,000 |
| Label the racks and test scans | Stock Helper | 2 | RM 900 |

## What we tell customers

> Frozen goods can move in from the second week. Until then your stock stays where it is, at no extra cost.

1. Call the five customers with frozen stock
2. Send the new address and the opening hours
3. Ask each one for a first delivery date

Chinese New Year falls in February, so the first big deliveries should be done before it. \u6625\u8282\u524d\u628a\u5ba2\u6237\u7684\u8d27\u5168\u90e8\u642c\u8fdb\u65b0\u4ed3\u5e93\u3002
"""


def seed(crew: Any, many: int = 0) -> dict[str, str]:
    from CortexOS.crew import company, docs_forms, docs_store, find_index
    from CortexOS.crew.bots import BotStore

    book, store = company.default_store(), docs_store.current()
    north = book.create("accounts", {"name": "Northgate Cold Storage (made up)", "status": "customer", "phone": "+60 3-5555 0101", "email": "hello@northgate.example"}, "person")["id"]
    book.create("accounts", {"name": "\u5357\u6e2f\u8d38\u6613 (made up)", "status": "customer", "about": "\u6bcf\u5468\u4e94\u9001\u8d27"}, "person")
    book.create("deals", {"title": "Frozen storage for a year", "account_id": north, "stage": "quoted", "amount": "48000.00", "currency": "MYR"}, "person")
    book.create("tasks", {"title": "Hantar invois kepada pelanggan", "account_id": north}, "person")
    plan = store.new("Opening the cold store", "person", md=PLAN)
    lines = {b["t"][:12]: b["id"] for b in plan["blocks"] if b.get("t")}
    store.suggest(plan["id"], "Shorter, and it says the date", [
        {"line": lines["Frozen goods"], "text": "Frozen goods can move in from Monday 12 January. Until then your stock stays where it is, at no extra cost."},
        {"after": lines["Ask each one"], "text": "4. Put the dates in the calendar"},
    ], "helper:Sales Helper")  # fmt: skip
    store.new("How we answer a late delivery", "person", md="Say sorry once. Say what happened in one sentence. Give the new date.\n\n- Never blame the driver\n- Offer to call\n")
    store.new("\u4f1a\u8bae\u8bb0\u5f55 12 \u6708", "Aina", md="## \u4ed3\u5e93\n\n\u6625\u8282\u524d\u5b8c\u6210\u76d8\u70b9\u3002\n\n- [ ] \u6253\u7535\u8bdd\u7ed9\u4f9b\u5e94\u5546\n")
    store.new("Price list for 2027", "helper:Sales Helper", md="Prices from January.\n\n| Service | Price |\n| --- | --- |\n| Dry, per pallet | RM 42 |\n| Frozen, per pallet | RM 88 |\n", unread=True)
    store.keep_snippet({"name": "thanks", "text": "Thank you for your order, {name}. We deliver on {day}."}, "person")
    store.keep_snippet({"name": "bank", "text": "Please pay into the account on your invoice and send us the slip."}, "person")
    forms = docs_forms.Forms(store)
    form = forms.keep({"title": "Ask us for storage", "intro": "Tell us what you want to store. We answer within one working day.", "target": "customers", "questions": [
        {"label": "Company name", "type": "line", "to": "name"}, {"label": "Phone", "type": "phone", "to": "phone", "required": True}, {"label": "Email", "type": "email", "to": "email"},
        {"label": "What do you want to store?", "type": "many", "options": ["Dry goods", "Chilled", "Frozen"], "to": "about"}, {"label": "From when?", "type": "date", "to": "about"}, {"label": "Anything else?", "type": "text", "to": "about"},
    ]}, "person")  # fmt: skip
    form = forms.share(form["id"], True, "person")
    q = [x["id"] for x in form["questions"]]
    forms.from_link(form["link"], {q[0]: "Kedai Maju (made up)", q[1]: "+60 12-555 0199", q[2]: "maju@example.com", q[3]: ["Chilled", "Frozen"], q[4]: "2027-01-18", q[5]: "Boleh hantar hari Sabtu?"}, "one", "127.0.0.1")
    forms.from_link(form["link"], {q[0]: "Northgate Cold Storage (made up)", q[1]: "+60 3-5555 0101", q[3]: ["Frozen"]}, "two", "127.0.0.1")
    forms.keep({"title": "Van check before leaving", "intro": "", "target": "table", "questions": [{"label": "Van", "type": "choice", "options": ["Van 1", "Van 2"], "required": True}, {"label": "Tyres are fine", "type": "yes", "required": True}, {"label": "Kilometres", "type": "number"}]}, "person")
    if crew.store is not None:
        chat = crew.store.create_space("Stock Helper")["id"]
        crew.store.add_message(chat, "user", "Which racks are free for the frozen goods?")
        crew.store.add_message(chat, "assistant", "Racks 12 to 18 are free from Friday.")
        mine = BotStore(crew.store).make_room("Private", "person")
        crew.store.add_message(mine, "user", "Remind me about the salary letter")
    for n in range(many):
        find_index.add("doc", f"x{n}", f"Note {n} about the warehouse", "Stock count and delivery times " * 5, "Docs")
    return {"plan": plan["id"], "form": form["id"], "link": form["link"]}


def app(folder: Path) -> FastAPI:
    from CortexOS.crew import outputs
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.docs_routes import build_docs_router
    from CortexOS.crew.files_routes import build_files_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI), store=CrewStore(folder / "crew.db"))
    made.state.crew = crew
    BotStore(crew.store)
    outputs.configure(folder)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    def none() -> list[Any]:
        return []

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    @made.get("/crew/bots/templates")
    def templates() -> list[Any]:
        return []

    @made.get("/crew/outputs/files")
    def files() -> list[Any]:
        return outputs.current().files()

    for router in (build_activity_router(crew), build_company_router(crew), build_docs_router(crew, figures=lambda: FIGURES), build_files_router(crew)):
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
        if path.name == "app.html" and "/co-docs.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-docs.css" /></head>')
            link = '<a href="#/docs" data-page="docs"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4h7l4 4v12H7zM14 4v4h4M9.5 12.5h6M9.5 16h6" /></svg><span>Docs</span></a>'
            text = text.replace('<a href="#/numbers"', link + '<a href="#/numbers"')
            text = text.replace("</body>", '<script src="/co-docs-edit.js"></script><script src="/co-docs.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18794)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder))
        at = {} if got.empty else seed(made.state.crew, got.many)
        print(f"http://127.0.0.1:{got.port}/app#/docs/{at.get('plan', '')}  form: /form/{at.get('link', '')}", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
