"""The computers of the helpers on their own, with a real browser and made-up websites.

    python -m tests.crew_computers_dev --port 18831 [--boxes 1] [--none] [--act] [--many 5000]

``--act`` lets a made-up helper work on the first computer, step by step, so that there is something to watch.
Until the page is joined to the app, this puts it in the rail by itself.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests.crew_box_site import SHOP, TestBox
from tests.crew_docs_dev import CSP, TYPES, UI

RAIL = '<a href="#/computers" data-page="computers" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.500h16V16H4zM9 19.500h6M12 16v3.500" /></svg><span>Computers</span></a>'


def joined(text: str, name: str) -> str:
    """What the joiner does to the two files of the frame."""
    if name == "app.html" and "/co-computers.js" not in text:
        text = text.replace("</head>", '<link rel="stylesheet" href="/co-computers.css" /></head>').replace('<a href="#/web"', RAIL + '<a href="#/web"').replace("</body>", '<script src="/co-computers.js"></script></body>')
    if name == "co-bots.js" and "Co.computers" not in text:
        text = text.replace('const trailOf = (id) => [Co.trail', 'const trailOf = (id) => [Co.computers?.strip(id), Co.trail')
    return text


def app(folder: Path) -> FastAPI:
    from CortexOS.crew import companies, outputs
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.computers_routes import build_computers_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI, confirm_timeout_s=300), store=CrewStore(folder / "crew.db"))
    made.state.crew = crew
    made.add_middleware(companies.Guard, store=crew.store)
    BotStore(crew.store)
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

    for router in (build_activity_router(crew), build_company_router(crew), build_computers_router(crew)):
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
        return Response(joined(path.read_text(encoding="utf-8"), path.name), media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def settings(boxes: list[TestBox], folder: Path) -> None:
    """What whoever runs Crew writes into its settings."""
    from CortexOS.crew import computers

    token = folder / "computers-token"
    token.write_text(TestBox.TOKEN)
    os.environ[computers.LIST_ENV] = ";".join(f"Computer {n}={b.url}" for n, b in enumerate(boxes, 1))
    os.environ[computers.TOKEN_ENV] = str(token)


def helper(space: str, who: str, name: str, **args: Any) -> str:
    """What the runtime does when a helper calls one of the tools."""
    from CortexOS.crew import computers_tools, trail

    with trail.in_room(space):
        return computers_tools.run_tool(name, args, who)


def work(space: str = "chat1", who: str = "Purchasing Helper", *, slow: float = 0.0) -> str:
    """A made-up job: look for shelf bins, write the prices down, and ask the shop."""
    from CortexOS.crew import computers

    def ref(words: str) -> str:
        import re

        text = helper(space, who, "computer_see", again=True)
        found = re.search(rf'\b(r\d+) [a-z ]+ "{words}|\[(r\d+) {words}', text)
        assert found, text
        return found[1] or found[2]

    said = helper(space, who, "computer_do", steps=[{"do": "open", "url": SHOP + "/"}])
    time.sleep(slow)
    said = helper(space, who, "computer_do", steps=[{"do": "type", "ref": ref("Search the shop"), "text": "shelf bin", "enter": True}])
    time.sleep(slow)
    helper(space, who, "computer_run", code="open('prices.csv', 'w').write('item,price\\nbin 1,3.50\\nbin 2,6.50\\n')\nprint('2 prices written')")
    time.sleep(slow)
    helper(space, who, "computer_do", steps=[{"do": "open", "url": SHOP + "/contact"}])
    helper(space, who, "computer_do", steps=[{"do": "type", "ref": ref("Your name"), "text": "Aina, Tembusu Cold (made up)"}, {"do": "type", "ref": ref("Message"), "text": "Good morning. We need 40 shelf bins of size 2 before the end of January. What is your price for that many, and what does delivery to Klang cost?"}])
    time.sleep(slow)
    said = helper(space, who, "computer_do", steps=[{"do": "press", "ref": ref("Next")}])
    assert computers.current().asks() or slow
    return said


def before(n: int) -> None:
    """Jobs that are over, as many as somebody who has used it for years."""
    from CortexOS.crew import computers

    book, now = computers.current(), time.time()
    what = ["Opened shop.test", 'Pressed link "Prices"', 'Wrote in "Search the shop"', "Ran a program that made prices.csv"]
    with book.db() as db:
        for k in range(n):
            job = db.execute("INSERT INTO jobs (box, company, space, who, owner, began, seen, ended, state, why, used) VALUES ('computer-1', '', ?, ?, '', ?, ?, ?, ?, ?, 4)", (f"old{k}", ["Purchasing Helper", "Stock Helper", "Report Helper"][k % 3], now - k * 5000 - 900, now - k * 5000, now - k * 5000, "stopped" if k % 9 == 4 else "done", "Olga stopped it." if k % 9 == 4 else "The helper finished.")).lastrowid
            db.executemany("INSERT INTO steps (job, at, by, words, host) VALUES (?, ?, 'helper', ?, 'shop.test')", [(job, now - k * 5000, w) for w in what])


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18831)
    ask.add_argument("--boxes", type=int, default=1)
    ask.add_argument("--none", action="store_true")
    ask.add_argument("--act", action="store_true")
    ask.add_argument("--slow", type=float, default=2.0)
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        boxes = [] if got.none else [TestBox(Path(folder) / f"b{n}") for n in range(got.boxes)]
        if boxes:
            settings(boxes, Path(folder))
        made = app(Path(folder) / "crew")
        before(got.many)
        if got.act:
            threading.Thread(target=work, kwargs={"slow": got.slow}, daemon=True).start()
        print(f"http://127.0.0.1:{got.port}/app#/computers", flush=True)
        try:
            uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")
        finally:
            for b in boxes:
                b.close()


if __name__ == "__main__":
    main()
