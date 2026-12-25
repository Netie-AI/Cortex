"""The tables pages on their own, with the real stores and a made-up company.

    python -m tests.crew_tables_dev --port 18795 [--empty] [--many 5000]

Until the pages are joined to the app, this puts Tables in the rail by itself. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import random
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests import crew_docs_dev
from tests.crew_docs_dev import CSP, TYPES, UI

ICON = "M4 5.5h16v13H4zM4 10h16M4 14.3h16M10 5.5v13"


def seed(many: int = 0) -> dict[str, str]:
    from CortexOS.crew import company, tables_store, when

    book, store = company.default_store(), tables_store.current()
    north = book.create("accounts", {"name": "Northgate Cold Storage (made up)", "status": "customer", "email": "hello@northgate.example"}, "person")["id"]
    south = book.create("accounts", {"name": "\u5357\u6e2f\u8d38\u6613 (made up)", "status": "customer"}, "person")["id"]
    book.create("accounts", {"name": "Kedai Maju (made up)", "status": "customer"}, "person")
    book.create("deals", {"title": "Frozen storage for a year", "account_id": north, "stage": "quoted", "amount": "48000.00", "currency": "MYR"}, "person")
    today = store.today()

    def on(n: int) -> str:
        return (today + timedelta(days=n)).isoformat()

    vans = store.new("Vehicles", "person", [
        {"name": "Vehicle", "type": "text"}, {"name": "Plate", "type": "text"}, {"name": "Driver", "type": "person"}, {"name": "State", "type": "choice", "options": ["In use", "In the workshop", "Not in use"]},
        {"name": "Permit runs out", "type": "date"}, {"name": "Days left", "type": "formula", "formula": "days([Permit runs out], today())"}, {"name": "Kilometres", "type": "number"}, {"name": "Costs this year", "type": "money", "currency": "MYR"},
        {"name": "Per 100 km", "type": "formula", "formula": "[Costs this year] / [Kilometres] * 100"}, {"name": "Works for", "type": "link", "to": "accounts"}, {"name": "Insured", "type": "yes"}, {"name": "Photo", "type": "file"}, {"name": "Notes", "type": "long"},
    ], note="Everything on wheels")  # fmt: skip
    c = {x["name"]: x["id"] for x in store.columns(vans)}
    rows = [
        ("Van 1", "WXY 1234", "Farid", "In use", on(12), "48210", "6420.50", [north], True, "New tyres in October"), ("Van 2", "WXY 1235", "Mei", "In use", on(140), "61030", "9120", [north, south], True, ""),
        ("Lorry", "JQK 88", "Jonas", "In the workshop", on(-3), "0", "15880", [south], True, "Gearbox. Ready on Friday, says the workshop"), ("Van 3", "VBN 4410", "Aina", "In use", on(27), "12004", "1180", [], False, ""),
        ("Forklift", "", "", "Not in use", None, None, "300", [], None, "\u5145\u7535\u5668\u574f\u4e86"),
    ]  # fmt: skip
    keys = ["Vehicle", "Plate", "Driver", "State", "Permit runs out", "Kilometres", "Costs this year", "Works for", "Insured", "Notes"]
    store.edit(vans, "person", adds=[{"key": str(n), "set": {c[k]: v for k, v in zip(keys, r, strict=True) if v not in (None, "", [])}} for n, r in enumerate(rows)])
    board = store.keep_view(vans, {"name": "By state", "kind": "board", "by": c["State"]}, "person")
    store.keep_view(vans, {"name": "Permits", "kind": "calendar", "by": c["Permit runs out"]}, "person")
    view = store.views(vans)[0]
    store.keep_view(vans, {**view, "totals": {c["Costs this year"]: "sum", c["Kilometres"]: "sum", c["Per 100 km"]: "average"}}, "person", view["id"])
    stock = store.new("Stock", "person", [{"name": "Item", "type": "text"}, {"name": "At the start", "type": "number"}, {"name": "Order again at", "type": "number"}, {"name": "Price", "type": "money", "currency": "MYR"}, {"name": "Kind", "type": "choice", "options": ["Tape", "Boxes", "Film", "Labels"]}])
    moves = store.new("In and out", "person", [{"name": "What", "type": "text"}, {"name": "Item", "type": "link", "to": stock, "single": True}, {"name": "Pieces", "type": "number"}, {"name": "Day", "type": "date"}])
    for name, text in (("Left", "[At the start] + sum([In and out].[Pieces])"), ("Order now", "[Left] <= [Order again at]"), ("Worth", "[Left] * [Price]")):
        store.add_column(stock, {"name": name, "type": "formula", "formula": text}, "person")
    s, m = ({x["name"]: x["id"] for x in store.columns(t)} for t in (stock, moves))
    made = store.edit(stock, "person", adds=[{"key": n, "set": {s["Item"]: n, s["At the start"]: str(a), s["Order again at"]: str(b), s["Price"]: p, s["Kind"]: k}} for n, a, b, p, k in [
        ("Packing tape 48 mm", 400, 100, "3.20", "Tape"), ("Box, small", 900, 300, "1.15", "Boxes"), ("Box, large", 260, 200, "2.90", "Boxes"), ("Stretch film", 75, 40, "18.50", "Film"), ("Labels A6", 5000, 1000, "0.04", "Labels")]])["made"]  # fmt: skip
    store.edit(moves, "person", adds=[{"set": {m["What"]: w, m["Item"]: [made[i]], m["Pieces"]: str(n), m["Day"]: on(d)}} for w, i, n, d in [
        ("Sent to Northgate", "Packing tape 48 mm", -310, -6), ("Used in bay 2", "Box, large", -90, -5), ("Delivery", "Box, small", 600, -3), ("Used in bay 1", "Stretch film", -20, -1)]])  # fmt: skip
    van = next(iter(store.sheets.rows(vans)))
    store.suggest(vans, "From the service book in the shared folder", [{"row": van, "set": {"Kilometres": "49120"}}, {"set": {"Vehicle": "Trailer", "Plate": "T 1102", "State": "In use"}}], "helper:Stock Helper")
    whens = when.current()
    keep = whens.keep({"when": {"kind": "date", "table": vans, "col": c["Permit runs out"], "days": 30, "side": "before", "rules": []}, "do": [{"kind": "task", "text": "Renew the permit of {Vehicle}, {Plate}", "person": "person", "days": 7}, {"kind": "tell", "text": "The permit of {Vehicle} runs out on {Permit runs out}", "person": "person"}]}, "person")
    whens.switch(keep["id"], True, "person", already=True)
    whens.keep({"when": {"kind": "row", "table": stock, "rules": [{"col": s["Order now"], "op": "yes"}]}, "do": [{"kind": "ask", "text": "Shall we order {Item}? {Left} left", "person": "person"}]}, "person")
    whens.turn()
    out = {"vans": vans, "stock": stock, "moves": moves, "board": board, "when": keep["id"]}
    if many:
        rng = random.Random(1)
        big = store.new("Delivery log", "person", [{"name": "Delivery", "type": "text"}, {"name": "Day", "type": "date"}, {"name": "State", "type": "choice", "options": ["Planned", "On the way", "Delivered", "Came back"]}, {"name": "Customer", "type": "link", "to": "accounts"}, {"name": "Boxes", "type": "number"}, {"name": "Price", "type": "money", "currency": "MYR"}, {"name": "Total", "type": "formula", "formula": "[Boxes] * [Price]"}, {"name": "Paid", "type": "yes"}, {"name": "Driver", "type": "person"}, {"name": "Remarks", "type": "text"}])
        b = {x["name"]: x for x in store.columns(big)}
        states = [o["id"] for o in b["State"]["options"]]
        for at in range(0, many, 5000):
            store.edit(big, "person", adds=[{"set": {b["Delivery"]["id"]: f"DO-{n + 1:05d}", b["Day"]["id"]: (date(2026, 1, 1) + timedelta(days=n % 350)).isoformat(), b["State"]["id"]: rng.choice(states), b["Customer"]["id"]: [rng.choice([north, south])], b["Boxes"]["id"]: str(rng.randint(1, 90)), b["Price"]["id"]: f"{rng.randint(100, 9000) / 100:.2f}", b["Paid"]["id"]: rng.random() < 0.6, b["Driver"]["id"]: rng.choice(["Farid", "Mei", "Jonas", "Aina"]), b["Remarks"]["id"]: rng.choice(["", "", "Leave at the gate", "Call first", "Two trips"])}} for n in range(at, min(many, at + 5000))])
        out["big"] = big
    return out


def app(folder: Path) -> FastAPI:
    from CortexOS.crew.tables_routes import build_tables_router

    made = crew_docs_dev.app(folder)
    router = build_tables_router(made.state.crew)
    made.include_router(router)

    @made.get("/pages/{name}")
    def page(name: str) -> Response:
        return Response(status_code=404)

    @made.middleware("http")
    async def with_tables(request: Any, go: Any) -> Any:
        path = request.url.path
        if path == "/app":
            text = (UI / "app.html").read_text(encoding="utf-8")
            if "/co-tables.js" not in text:
                text = text.replace("</head>", '<link rel="stylesheet" href="/co-tables.css" /></head>')
                rail = f'<a href="#/tables" data-page="tables" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="{ICON}" /></svg><span>Tables</span></a>'
                text = text.replace('<a href="#/trail"', rail + '<a href="#/trail"')
                text = text.replace("</body>", '<script src="/co-tables.js"></script><script src="/co-when.js"></script></body>')
            return Response(text, media_type=TYPES[".html"], headers={"content-security-policy": CSP, "cache-control": "no-store"})
        if path.startswith("/crew/tables") or path.startswith("/crew/when") or path.startswith("/crew"):
            return await go(request)
        return await go(request)

    return made


def runner(stop: threading.Event, every: float = 2.0) -> None:
    """What Netie's own runner does after the join: one turn every little while."""
    from CortexOS.crew import when

    while not stop.wait(every):
        when.tick()


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18795)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder))
        began = time.perf_counter()
        at = {} if got.empty else seed(got.many)
        stop = threading.Event()
        threading.Thread(target=runner, args=(stop,), daemon=True).start()
        print(f"http://127.0.0.1:{got.port}/app#/tables/{at.get('vans', '')}", {**at}, f"made in {time.perf_counter() - began:.1f} s", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")
        stop.set()


if __name__ == "__main__":
    main()
