"""The warehouse on its own, with the real stores and made-up goods.

    python -m tests.crew_stock_dev --port 18797 [--empty] [--many 5000]

Until the page is joined to the app, this puts it in the rail by itself. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import random
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests.crew_docs_dev import CSP, TYPES, UI

ICON = "M4 19.500V9l8-4.500L20 9v10.500M7.500 19.500v-8h9v8M7.500 15.500h9"
RAIL = f'<a href="#/stock" data-page="stock" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="{ICON}" /></svg><span>Warehouse</span></a>'


def many(store: Any, spots: int = 5000, items: int = 800) -> None:
    """A large warehouse, straight into the file: ``spots`` spots, most of them with something in it, and some weeks of moves."""
    from CortexOS.crew import stock

    dice, today, zone = random.Random(7), store.today(), stock._zone()
    aisles, levels, wide = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", 5, 3
    bays = max(1, round(spots / (levels * wide * 12)))
    with store.change():
        store._say("name", "A large warehouse (made up)")
        places = []
        for aisle in aisles[:12]:
            for bay in range(1, bays + 1):
                for level in range(1, levels + 1):
                    for spot in range(1, wide + 1):
                        if len(places) < spots:
                            places.append(store.add_place({"aisle": aisle, "bay": bay, "level": level, "spot": spot}))
        ids = [store._insert_item({"name": f"{dice.choice(('Oil', 'Rice', 'Flour', 'Sugar', 'Beans', 'Tea', 'Sauce', 'Noodles'))} no {n} (made up)", "code": f"ITEM-{n:04d}", "unit": "box", "fills": 40, "supplier": f"Supplier {n % 20} (made up)"}) for n in range(items)]
        held = []
        for n, p in enumerate(places):
            if dice.random() < 0.82:
                i = ids[(n // 5 + dice.randrange(3)) % items]
                lot = store.lot_of(i, f"L{n % 7}", (today + timedelta(days=dice.randrange(-3, 500))).isoformat())
                q = dice.choice((40, 40, 40, 30, 22, 12, 5))
                at = datetime.combine(today - timedelta(days=60), datetime.min.time(), zone) + timedelta(hours=9)
                store._put(kind=stock.RECEIVED, who="Farid", job="many", item=i, lot=lot, qty=(q + 30) * 1000, src=None, dst=p, at=at)
                held.append([i, lot, p, 30])
        for d in range(55, 0, -1):
            for h in dice.sample(held, min(len(held), 180)):
                if h[3] > 0:
                    q = min(h[3], dice.randrange(1, 9))
                    store._put(kind=stock.PICKED, who="Mei", job="many", item=h[0], lot=h[1], qty=q * 1000, src=h[2], dst=None, at=datetime.combine(today - timedelta(days=d), datetime.min.time(), zone) + timedelta(hours=10))
                    h[3] -= q


def app(folder: Path, model: Any = None) -> FastAPI:
    from CortexOS.crew import outputs
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.stock_routes import build_stock_router
    from CortexOS.crew.tables_routes import build_tables_router

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI, llm_timeout_s=30), store=None)
    made.state.crew = crew
    outputs.configure(folder)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    @made.get("/crew/questions")
    @made.get("/crew/bots/templates")
    def none() -> list[Any]:
        return []

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    for router in (build_activity_router(crew), build_company_router(crew), build_tables_router(crew, keep=lambda *a: None), build_stock_router(crew, model=lambda: model)):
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
        if path.name == "app.html" and "/co-stock.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-stock.css" /></head>').replace('<a href="#/numbers"', RAIL + '<a href="#/numbers"')
            text = text.replace("</body>", '<script src="/co-stock3d.js"></script><script src="/co-stock.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def main() -> None:
    import uvicorn

    from CortexOS.crew import stock

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18797)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder))
        began = time.perf_counter()
        if got.many:
            many(stock.current(), got.many)
        elif not got.empty:
            stock.start_try("person")
        print(f"http://127.0.0.1:{got.port}/app#/stock", f"made in {time.perf_counter() - began:.1f} s", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
