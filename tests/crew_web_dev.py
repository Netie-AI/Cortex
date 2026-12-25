"""The Online page on its own, with a pretend internet and a made-up company. Nothing here goes out.

    python -m tests.crew_web_dev --port 18799 [--empty | --few | --many] [--no-search]

``--few`` has a handful of things, ``--many`` hundreds. The pretend pages answer slowly, so there is something to watch.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests import crew_web_fake as fake
from tests.crew_docs_dev import CSP, TYPES, UI

LINK = '<a href="#/web" data-page="web" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M4.5 12h15M12 4.5c2.4 2.2 3.4 4.7 3.4 7.5s-1 5.3-3.4 7.5c-2.4-2.2-3.4-4.7-3.4-7.5s1-5.3 3.4-7.5" /></svg><span>Online</span></a>'
QUESTION = "How busy is the ferry to North Isle, and what does it cost?"


def app(folder: Path, model: Any) -> FastAPI:
    from CortexOS.crew import companies, docs_routes, outputs, web_routes
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI, llm_timeout_s=30), store=CrewStore(folder / "crew.db"), runtime=None)
    made.state.crew = crew
    made.add_middleware(companies.Guard, store=crew.store)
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
        return []

    for router in (build_activity_router(crew), build_company_router(crew), docs_routes.build_docs_router(crew, figures=lambda: {"tiles": []}), web_routes.build_web_router(crew, model=model)):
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
        if path.name == "app.html" and "/co-web.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-web.css" /></head>').replace('<a href="#/trail"', LINK + '<a href="#/trail"').replace("</body>", '<script src="/co-web.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


SHELF = ["Oak desk", "Pine shelf", "Steel lamp", "Reading chair", "Folding table", "Coat stand", "Bench for two", "Bedside table", "Wall mirror", "Wool rug", "Tall stool", "Tea tray"]


def furniture(net: fake.Net, dear: bool = False) -> None:
    host = "chairs.example"
    net.page(f"{host}/all/", fake.article("Everything we make", "All of it is made in our own workshop, from wood that grew nearby.", more="<ul>" + "".join(f'<li><a href="/all/{n}"><h2>{s}</h2></a></li>' for n, s in enumerate(SHELF)) + '</ul><a href="/all/trade">For shops</a>'))
    net.page(f"{host}/all/trade", "", code=403)
    for n, s in enumerate(SHELF):
        if dear and n == 9:
            net.pages.pop(f"{host}/all/{n}", None)
            continue
        offer: dict[str, Any] = {"priceCurrency": "MYR", "availability": "https://schema.org/" + ("OutOfStock" if n % 5 == 3 else "InStock")}
        if n != 5:
            offer["price"] = f"{120 + n * 35 + (30 if dear and n in {1, 6} else 0)}.00"
        size = f"<dl><dt>Width</dt><dd>{60 + n * 7} cm</dd></dl>" if n % 4 else ""
        net.page(f"{host}/all/{n}", f'<script type="application/ld+json">{json.dumps({"@type": "Product", "name": s, "offers": offer})}</script>' + fake.article(s, "Made to last, and mended by us for ten years when it does not.", more=size))
    net.page(f"{host}/robots.txt", "User-agent: *\nDisallow: /admin\n", headers={"content-type": "text/plain"})


def careful(question: str, page: str) -> list[dict[str, str]]:
    """Notes as a good model gives them, and now and then one that the check has to take out."""
    good = fake.Model.copy(question, page)
    if "412,000 visitors in 2025, the most" in page:
        return [*good, {"claim": "The ferry carried 412,000 visitors in 2025, twice as many as in 2020.", "words": good[0]["words"]}, {"claim": "Most visitors are happy with the ferry.", "words": good[0]["words"]}]
    return good


ASKED = [
    QUESTION, "When does the last ferry leave in the wet season?", "How long is the crossing to North Isle?", "How many visitors reached the isles in 2025, and how many beds are there for them?", "May bicycles go on the ferry, and what do they cost?",
]


def report(notes: list[dict[str, Any]]) -> dict[str, Any]:
    """Written the way a good model writes: an answer first, then what is about the same thing together."""
    first = next((n for n in notes if "412,000" in n["claim"]), notes[0])
    fare = next((n for n in notes if "RM 18" in n["claim"]), None)
    answer = [{"text": first["claim"], "notes": [first["note"]]}, *([{"text": "An adult pays RM 18 and a child RM 9.", "notes": [fare["note"]]}] if fare else [])]
    names = {"How many visitors came by ferry?": "Visitors", "What does the ferry cost?": "Fares", "When does the ferry run?": "Times and the crossing"}
    about: dict[str, list[dict[str, Any]]] = {}
    for n in notes:
        if n not in (first, fare):
            about.setdefault(names.get(n["about"], n["about"]), []).append({"text": n["claim"], "notes": [n["note"]]})
    return {"title": "The ferry had its busiest year", "answer": answer, "sections": [{"title": k, "points": v} for k, v in about.items()]}


def fill(net: fake.Net, size: str) -> dict[str, str]:
    from CortexOS.crew import web_collect, web_find, web_read, web_research, web_store
    from CortexOS.crew.web_store import By

    if size == "empty":
        return {}
    fake.seed_record()
    gap, web_read.GAP_S = web_read.GAP_S, 0.0
    me, helper = By("person"), By("helper:Buying")
    ids: dict[str, str] = {}
    asked = ASKED[:]
    for q in asked[::-1]:
        ids["research"] = web_research.start(q, "quick", me if q == QUESTION or len(q) % 2 else helper)["id"]
    fake.until(lambda: not web_research._running, 200)
    with web_store.current().db() as db:  # not all at the same minute, as it is in life
        for n, r in enumerate(db.execute("SELECT id FROM jobs ORDER BY rowid DESC").fetchall()):
            db.execute("UPDATE jobs SET made_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', ?), ended_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', ?) WHERE id = ?", (f"-{n * n * 5} hours", f"-{n * n * 5} hours", r["id"]))
    one = web_store.current().jobs("research", None)[0][2]["id"]
    web_store.current().change(one, lambda b: b.update(why="You stopped it. What it found is kept.", report=None), state="stopped")
    if size == "many":  # a year of questions, copied from one
        with web_store.current().db() as db:
            for n in range(140):
                title = f"What is known about storage for product group {n} in the region, and who offers it at the moment?"
                db.execute("INSERT INTO jobs SELECT ?, kind, ?, who, owner, room, 'done', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', ?), changed_at, changed_at, 1, body FROM jobs WHERE id = ?", (f"{n:012x}", title, f"-{n + 6} days", ids["research"]))
    ids["table"] = web_collect.start("http://chairs.example/all/", "product, price, in stock, width", 40, me)["id"]
    fake.until(lambda: not web_collect._running, 60)
    furniture(net, dear=True)
    web_collect.again(ids["table"], "person")
    fake.until(lambda: not web_collect._running, 60)
    web_find.search("private thing", By("helper:Netie", owner="somebody-else"))
    try:
        web_find.search("Northgate Cold Storage new warehouse", helper)
    except web_find.NeedsYes:
        pass
    if size == "many":
        for n in range(400):
            web_store.current().went("search", f"pallet racking price {n}", "your own search server", helper)
        net.page("big.example/", "<title>Parts</title><main><h1>Parts</h1><p>Every part we have, with its price and its shelf.</p><table><tr><th>Product</th><th>Price</th><th>Shelf</th></tr>" + "".join(f"<tr><td>Part number {n} with a long name that goes on for a while</td><td>RM {n}.50</td><td>{n % 40}</td></tr>" for n in range(3000)) + "</table></main>")
        ids["big"] = web_collect.start("http://big.example/", "product, price, shelf, weight", 5, me)["id"]
        fake.until(lambda: not web_collect._running, 120)
    web_read.GAP_S = gap
    return ids


def ready(net: fake.Net, folder: Path) -> FastAPI:
    fake.ferry(net)
    furniture(net)
    net.model = fake.Model()
    net.model.notes, net.model.report = careful, report
    net.model.doubts = lambda n: "happy" in n["claim"]
    return app(folder, net.model)


def main() -> None:
    import uvicorn

    from CortexOS.crew import gather_page, web_find

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18799)
    ask.add_argument("--no-search", action="store_true")
    for name in ("empty", "few", "many"):
        ask.add_argument(f"--{name}", action="store_true")
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    os.environ.pop(web_find.URL_ENV, None)
    if not got.no_search:
        os.environ[web_find.URL_ENV] = fake.SEARCH
    with tempfile.TemporaryDirectory() as folder, fake.running() as net:
        gather_page._resolve, gather_page._dial = net.resolve, net.dial
        made = ready(net, Path(folder))
        ids = fill(net, "many" if got.many else "empty" if got.empty else "few")
        net.model.slow = 1.2
        net.slow |= {k: 1.0 + (len(k) % 4) for k in net.pages if not k.endswith("robots.txt")}
        print(json.dumps({"at": f"http://127.0.0.1:{got.port}/app#/web", **ids, "ready": time.strftime("%H:%M:%S")}), flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
