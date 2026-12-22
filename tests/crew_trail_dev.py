"""The trail, a campaign and a video on a made-up company, to look at them without the other parts.

    python -m tests.crew_trail_dev --port 18797 --deck http://127.0.0.1:8790 [--data DIR] [--run]

DMS is played by this file. deck-engine is the real one. ``--run`` does the whole chain once in the
terminal, says how long each step took, and ends. Every name and figure is invented.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
SALES = [286400, 271900, 312300, 305800, 318200, 299700, 331400, 344900, 329600, 352300, 361800, 372450,
         331200, 312800, 378600, 369900, 391500, 366100, 402300, 425700, 398200, 441600, 429450, 465520]  # fmt: skip
BRAND = {"name": "Harbour Lane Hardware", "colors": ["#0F766E", "#F2A900"]}


def tile(tile_id: str, title: str, kind: str, rows: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    return {"id": tile_id, "kind": kind, "title": title, "question": f"What is {title.lower()}?", "needs": "", "status": "ok", "columns": list(rows[0]) if rows else [], "rows": rows, "row_count": len(rows), **more}


def company_view(today: date | None = None) -> dict[str, Any]:
    """Two years of a made-up hardware shop, up to the end of last month."""
    today = today or date.today()
    last = today.year * 12 + today.month - 2
    months = [f"{k // 12:04d}-{k % 12 + 1:02d}" for k in range(last - len(SALES) + 1, last + 1)]
    names = ["Tembusu Hardware", "Sinar Jaya", "Lim and Sons", "Mutiara", "Cahaya"]
    return {
        "space_id": "made_up", "as_of": today.isoformat(), "currency": "MYR", "insights": None,
        "tiles": [
            tile("sales_by_month", "Sales by month", "series", [{"month": m, "sales": f"{v}.00"} for m, v in zip(months, SALES, strict=True)]),
            tile("sales_by_category", "What sells, last 12 months", "rank", [{"category": c, "sales": v} for c, v in (("Power tools", "1612400.00"), ("Fasteners", "1104800.00"), ("Paint", "918350.00"), ("Plumbing", "655020.00"), ("Garden", "422300.00"))]),
            tile("owed", "Money owed to you", "totals", [{"outstanding_amount": "612480.55", "overdue_amount": "214905.10"}]),
            tile("overdue_customers", "Who to chase", "table", [{"customer": n, "overdue_amount": a, "overdue_invoices": 2, "earliest_due_date": "2026-08-14"} for n, a in zip(names, ["59848.26", "41200.00", "33150.75", "22400.10", "17980.00"], strict=True)]),
            tile("top_customers", "Best customers, last 12 months", "rank", [{"customer": n, "sales": a} for n, a in zip(names, ["612300", "548120", "497400", "402250", "366900"], strict=True)]),
        ],
    }  # fmt: skip


def fake_dms(view: dict[str, Any]) -> str:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            data = json.dumps(view).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_a: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


CUSTOMERS = {"A-3": {"name": "Bright Fern Interiors", "contact": "Aina", "email": "hello@brightfern.example"}}
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trail</title><link rel="stylesheet" href="/look.css"><link rel="stylesheet" href="/company.css"><link rel="stylesheet" href="/co-trail.css"></head>
<body style="overflow:auto"><main id="page" style="max-width:760px;margin:0 auto;padding:20px 16px"></main><dialog class="box" id="coBox"></dialog><div class="said" id="said" hidden></div>
<script src="/dev-co.js"></script><script src="/co-trail.js"></script>
<script>
const at = () => location.hash.slice(2).split("/");
async function draw() { const p = document.getElementById("page"), [a, b] = at(); p.replaceChildren(a === "trail" && b ? Co.trail(b) : a === "room" ? Co.trail("room:" + b) : await Co.trailPage()); }
addEventListener("hashchange", draw); draw();
</script></body></html>"""


def build_app(data: Path) -> Any:
    from fastapi import FastAPI
    from fastapi.responses import FileResponse, HTMLResponse, Response

    from CortexOS.crew import outputs
    from CortexOS.crew.events import EventBus
    from CortexOS.crew.outputs_routes import build_outputs_router
    from CortexOS.crew.trail_routes import build_trail_router

    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=data), bus=EventBus(), store=SimpleNamespace(get_space=lambda _i: None))
    app.include_router(build_outputs_router(crew, account=CUSTOMERS.get))
    app.include_router(build_trail_router(crew))
    outputs.current().set_brand(**BRAND)

    @app.get("/")
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE, headers={"content-security-policy": "default-src 'self' 'unsafe-inline'; img-src 'self' blob: data:"})

    @app.get("/dev-co.js")
    def co() -> Response:
        """The shared helpers of the company pages, without the shell around them."""
        shell = "const NetieCompany = { head: () => ({}), seen: () => {} };"
        return Response(shell + (UI / "company.js").read_text(encoding="utf-8").split("/* ---- the shell")[0], media_type="text/javascript")

    @app.get("/{name}")
    def static(name: str) -> FileResponse:
        assert re.fullmatch(r"[a-z-]+\.(css|js)", name)
        return FileResponse(UI / name)

    return app


def run_once(data: Path, shape: str, out: Path | None) -> None:
    from CortexOS.crew import campaign, outputs, trail

    outputs.configure(data, account=CUSTOMERS.get).set_brand(**BRAND)
    began = time.time()
    made = campaign.start("made_up", offer="Order before 15 January and delivery in Klang Valley is free", account_id="A-3", shape=shape, who="Netie")
    said = ""
    while True:
        view = campaign.shown(trail.current().get(made) or {})
        if view["ask"]:
            print(view["ask"]["question"], *(f"\n  - {o['label']}\n      {o['hint']}" for o in view["ask"]["options"]))
            campaign.answer(made, claim_id=view["ask"]["options"][0]["id"])
        now = f"{view['state']} {view['now']}"
        if now != said:
            print(f"{time.time() - began:6.1f}s", now)
            said = now
        if view["state"] in {"failed", "stopped", "unknown", "done"} or (view["state"] == "needs_you" and view["now"]["key"] == "send"):
            break
        time.sleep(0.2)
    print(campaign.where())
    print("whole chain:", round(time.time() - began, 1), "s")
    for s in view["steps"]:
        print(f"  {s['title']}: {s['seconds']} s")
        for c in s["came"]:
            if out and c["kind"] == "file":
                out.mkdir(parents=True, exist_ok=True)
                (out / c["file"]["name"]).write_bytes(outputs.current().path(c["file"]["id"]).read_bytes())


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18797)
    ask.add_argument("--deck", default="http://127.0.0.1:8790")
    ask.add_argument("--data", default="")
    ask.add_argument("--run", action="store_true")
    ask.add_argument("--shape", default="16:9")
    ask.add_argument("--out", default="")
    given = ask.parse_args()
    data = Path(given.data or tempfile.mkdtemp(prefix="crew-trail-"))
    os.environ.update(CREW_AUDIENCE="customer", CREW_DMS_SPACE="made_up", CREW_DMS_URL=fake_dms(company_view()), CREW_DECK_URL=given.deck)
    if given.run:
        run_once(data, given.shape, Path(given.out) if given.out else None)
        return
    import uvicorn

    uvicorn.run(build_app(data), host="127.0.0.1", port=given.port, log_level="warning")


if __name__ == "__main__":
    main()
