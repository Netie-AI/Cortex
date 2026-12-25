"""My laptop on its own: the real routes and store, and, when asked, the real link program with a pretend desk.

    python -m tests.crew_laptop_dev --port 18841 [--linked] [--many 5000]

Until the page is joined to the app, this puts it in the rail by itself. Every name is invented.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests.crew_docs_dev import CSP, TYPES, UI

HERE = Path(__file__).resolve().parent
RAIL = (
    '<a href="#/laptop" data-page="laptop" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M6 5.500h12v9H6zM3.500 18.500h17l-1.500-2.500H5z" /></svg><span>My laptop</span></a>'
)


class Inner:
    """The tool server that was there before: Pointer on the computer Crew runs on, switched off."""

    def __init__(self) -> None:
        self.spec = SimpleNamespace(name="pointer", armed=False)
        self.called: list[tuple[str, dict[str, Any]]] = []

    def offered_tools(self) -> list[dict[str, Any]]:
        return []

    async def call(self, tool: str, args: dict[str, Any], timeout: int = 90) -> str:
        self.called.append((tool, args))
        return "from the old server"


class Child:
    """The link program in a process of its own, spoken to as a person would: words typed into its window."""

    def __init__(self, folder: Path, server: str, *more: str) -> None:
        self.folder, self.lines = folder, []
        self.new: queue.Queue[str] = queue.Queue()
        folder.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        self.proc = subprocess.Popen([sys.executable, "-u", str(HERE / "laptop_link_child.py"), str(folder), server, *more], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout
        for line in self.proc.stdout:
            self.lines.append(line.rstrip("\n"))
            self.new.put(line)

    def type(self, words: str) -> None:
        assert self.proc.stdin
        self.proc.stdin.write(words + "\n")
        self.proc.stdin.flush()

    def shows(self, words: str, seconds: float = 10) -> str:
        """Wait for a new line with these words in it."""
        end, seen = time.monotonic() + seconds, []
        while time.monotonic() < end:
            try:
                line = self.new.get(timeout=0.1)
            except queue.Empty:
                continue
            seen.append(line)
            if words in line:
                return line
        raise AssertionError(f"{words!r} did not show. Since the last look: {''.join(seen)[-3000:]}")

    def acts(self) -> list[str]:
        path = self.folder / "acts.txt"
        return [x for x in path.read_text(encoding="utf-8").splitlines() if not x.startswith("look ")] if path.is_file() else []

    def end(self) -> None:
        self.proc.kill()
        self.proc.wait(10)


def app(folder: Path) -> FastAPI:
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.laptop_routes import build_laptop_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    mcp = SimpleNamespace(clients={"pointer": Inner()}, master_on=True)
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI, confirm_timeout_s=300, engine_url=""), store=CrewStore(folder / "crew.db"), mcp=mcp, runtime=SimpleNamespace(run_writers={}))
    made.state.crew = crew
    BotStore(crew.store)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    @made.get("/crew/questions")
    @made.get("/crew/bots/templates")
    @made.get("/crew/outputs/files")
    def none() -> list[Any]:
        return []

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    for router in (build_activity_router(crew), build_company_router(crew), build_laptop_router(crew)):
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
        if path.name == "app.html" and "/co-laptop.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-laptop.css" /></head>').replace('<a href="#/numbers"', RAIL + '<a href="#/numbers"')
            text = text.replace("</body>", '<script src="/co-laptop.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def past_day(laptops: Any, laptop: str, n: int) -> None:
    """``n`` things a laptop did today: two seconds apart, or closer when today is too young for that."""
    from CortexOS.crew import bots, day

    steps = [["Replace what is in the list item \"B2\" with \"14\"", "Press the button \"Save\""], ["Open Notepad and type \"Call the oil supplier before noon\""]]
    now = time.time()
    midnight = datetime.combine(day.today(), datetime.min.time(), bots.zone(bots.DEFAULT_TZ)).timestamp()
    apart = min(2.0, (now - midnight) / max(n, 1))
    with laptops._db(write=True) as db:
        for k in range(n):
            do = k % 3 == 1
            said = steps[k // 3 % 2] if do else []
            bad = do and k % 5 == 1
            result = {"ok": not bad, "reason": "step 1: the control is disabled" if bad else "", "done": 0 if bad else len(said), "steps": [{"ok": not bad, "note": "the window changed" if not bad else "the control is disabled"}] * (1 if bad else len(said))}
            db.execute("INSERT INTO jobs VALUES (?, ?, 'person', ?, ?, ?, ?, ?, 'done', ?, ?)", (secrets.token_hex(8), laptop, "do" if do else "see", now - k * apart, ["Stock helper", "Price watch"][k % 2], "In Stock count.xlsx - Excel (excel):" if do and k // 3 % 2 == 0 else "" if do else "Stock count.xlsx - Excel", json.dumps(said), json.dumps(result), now))


def link(made: FastAPI, base: str, folder: Path, *more: str, programs: tuple[str, ...] = ("excel", "notepad")) -> Child:
    """Everything a person does: the code from the page, typed in the window of the program, and the ticks."""
    from CortexOS.crew import laptop
    from CortexOS.crew.netie_brain import Person

    async def yes(_text: str) -> tuple[bool, str]:
        return True, ""

    laptops = laptop.current()
    laptops.gate = yes
    child = Child(folder, base, *more)
    child.shows("Not paired")
    child.type(laptops.code(Person("person", "person"))["code"])
    child.shows("Paired")
    for name in programs:
        child.type(f"allow {name}")
        child.shows(f"Helpers may see {re.sub('^.', lambda m: m[0].upper(), name)}")
    return child


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18841)
    ask.add_argument("--linked", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    base = f"http://127.0.0.1:{got.port}"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder) / "crew")
        child: list[Child] = []

        def later() -> None:
            from CortexOS.crew import laptop
            from CortexOS.crew.netie_brain import Person

            time.sleep(1.5)
            child.append(link(made, base, Path(folder) / "laptop", "--pace", "1.5", "--lead", "2"))
            laptops, me = laptop.current(), Person("person", "person")
            one = laptops.state(me)["laptops"][0]["id"]
            laptops.rename(one, me, "Shop laptop")
            past_day(laptops, one, got.many or 7)
            print("linked", flush=True)

        if got.linked:
            threading.Thread(target=later, daemon=True).start()
        print(f"{base}/app#/laptop", flush=True)
        try:
            uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")
        finally:
            for c in child:
                c.end()


if __name__ == "__main__":
    main()
