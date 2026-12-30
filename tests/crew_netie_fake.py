"""An invented warehouse company around the real Netie: made-up DMS, deck maker, clock, people and model.

    python -m tests.crew_netie_fake --port 18796 [--state ready|empty]

The server, the store, the outputs, the activity list and the loop are the real ones. The clock is
ours, so a week passes in a second. Every name and figure is invented.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import threading
import types
import zipfile
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from CortexOS.crew import outputs
from CortexOS.crew.llm import LLMResult, ToolCall

SGT = timezone(timedelta(hours=8))
SPACE = "tembusu_warehouse"
STOCK = [("M8 bolt", "Klang", 12, 80), ("Drill bit set", "Ipoh", 3, 20), ("Packing tape", "Klang", 40, 120), ("Safety gloves", "Johor", 25, 60), ("Pallet wrap", "Ipoh", 9, 30)]
SALES = [331200, 312800, 378600, 369900, 391500, 366100, 402300, 425700, 398200, 441600, 429450, 465520]
ENV = {"CREW_AUDIENCE": "customer", "CREW_MODEL": "test/made-up", "CREW_OPENVAULT": "0", "CREW_LIVE_PROBES": "0", "CREW_ALLOW_OLLAMA": "0", "CREW_DMS_SPACE": SPACE}


def call(name: str, /, **args: Any) -> ToolCall:
    return ToolCall(id=f"{name}-{len(json.dumps(args, default=str))}", name=name, args=args)


class Clock:
    """The company's own time. Everything that asks for the time in this world asks here."""

    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at

    def to(self, day: str, clock: str) -> None:
        outputs.recent.forget()  # later than a minute, so a copy of the figures is too old
        self.at = datetime.fromisoformat(f"{day}T{clock}:00").replace(tzinfo=SGT)


class Dms:
    """The figures, as DMS sends them, and a deck maker that takes any slides."""

    def __init__(self, clock: Clock) -> None:
        self.clock, self.stock, self.owed, self.specs, self.down = clock, list(STOCK), ["612480.55", "214905.10"], [], False
        self.as_of: str | None = None
        self.more: Callable[[str, dict[str, Any] | None], tuple[int, Any] | None] = lambda _path, _body: None  # another part of DMS, for the tests that need it
        self.sql: dict[str, str] = {}  # the query behind a figure, by its id
        self.says: dict[str, Any] | None = None  # what DMS answers to any question
        self.plant: Callable[[str], tuple[int, dict[str, Any]]] | None = None  # the machines behind DMS: see crew_machines_fake.py
        pack = io.BytesIO()
        with zipfile.ZipFile(pack, "w") as made:
            made.writestr("ppt/presentation.xml", "<p/>")
        world = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, data: bytes, **headers: str) -> None:
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key.replace("_", "-"), value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if not world.down and (got := world.more(self.path, None)) is not None:
                    self._send(got[0], json.dumps(got[1]).encode())
                    return
                self._send(503 if world.down else 200, json.dumps(world.view()).encode())

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                if not world.down and (got := world.more(self.path, body)) is not None:
                    self._send(got[0], json.dumps(got[1]).encode())
                elif self.path == "/render":
                    world.specs.append(body["spec"])
                    self._send(200, pack.getvalue(), X_Deck_Score="97.0", X_Deck_Warns="0")
                elif self.path == "/v1/chat/ask" and world.says is not None:
                    self._send(200, json.dumps(world.says).encode())
                elif self.path.endswith("/inplace-query") and world.plant is not None:
                    code, said = world.plant(body["sql"])
                    self._send(503 if world.down else code, json.dumps(said, default=str).encode())
                else:
                    self._send(404, b"{}")

            def log_message(self, *_a: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def view(self) -> dict[str, Any]:
        def tile(tid: str, title: str, kind: str, rows: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
            return {"id": tid, "group": "g", "kind": kind, "title": title, "question": f"What is {title.lower()}?", "needs": "", "status": "ok" if rows else "missing", "columns": list(rows[0]) if rows else [], "rows": rows, "row_count": len(rows), **({"sql": self.sql[tid]} if tid in self.sql else {}), **more}

        month = self.clock.at.year * 12 + self.clock.at.month - 1
        names = ["Tembok Hardware", "Sinar Jaya", "Lim and Sons", "Mutiara Homes"]
        return {
            "space_id": SPACE, "as_of": self.as_of or self.clock.at.date().isoformat(), "currency": "MYR",
            "tiles": [
                tile("sales_by_month", "Sales by month", "series", [{"month": f"{(month - 12 + i) // 12:04d}-{(month - 12 + i) % 12 + 1:02d}", "sales": f"{v}.00"} for i, v in enumerate(SALES)]),
                tile("owed", "Money owed to you", "totals", [{"outstanding_amount": self.owed[0], "overdue_amount": self.owed[1]}]),
                tile("overdue_customers", "Who to chase", "table", [{"customer": n, "overdue_amount": a, "overdue_invoices": 2, "earliest_due_date": "2026-10-14"} for n, a in zip(names, ["59848.26", "41200.00", "33150.75", "22400.10"], strict=True)]),
                tile("low_stock", "Reorder now", "table", [{"product": p, "branch": b, "quantity_on_hand": q, "reorder_level": r} for p, b, q, r in self.stock], currency=""),
                tile("quiet_customers", "Quiet customers", "table", []),
            ],
            "insights": {"points": []},
        }  # fmt: skip


class Model:
    """The model is a script. Room jobs take the next step of ``room``; the loop's own questions go by their rules."""

    def __init__(self) -> None:
        self.room: list[Any] = []
        self.helper: list[Any] | None = None  # steps only a helper takes; None: whoever is asked first takes the next of ``room``
        self.talk: Callable[[dict[str, Any]], Any] = lambda body: {"points": [{"text": f"{m['who']}: {m['said'][:80].rstrip('.')}.", "from": [m["id"]]} for m in body["chat"] if not any(c.isdigit() for c in m["said"])][:4]}
        self.other: dict[str, Any] = {}
        self.calls: list[dict[str, Any]] = []
        self.slow = 0.0

    async def __call__(self, model: str, messages: list[dict[str, Any]], *, tools: Any = None, **_: Any) -> LLMResult:
        system = str(messages[0]["content"])
        self.calls.append({"system": system, "messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools or []]})
        await asyncio.sleep(self.slow)
        used = {"prompt_tokens": len(json.dumps(messages, default=str)) // 4, "completion_tokens": 60, "model": model}
        if system.startswith("You pick what matters"):
            return LLMResult(text=json.dumps(self.talk(json.loads(messages[1]["content"]))), **used)
        for start, answer in self.other.items():
            if system.startswith(start):
                got = answer(json.loads(messages[1]["content"])) if callable(answer) else answer
                return LLMResult(text=got if isinstance(got, str) else json.dumps(got), **used)
        steps = self.room if self.helper is None else self.helper if system.startswith("You are a helper") else []
        step = steps.pop(0) if steps else "Done."
        if isinstance(step, str):
            return LLMResult(text=step, **used)
        return LLMResult(tool_calls=step if isinstance(step, list) else [step], **used)


def fake_signin() -> Any:
    """Stands in for ``CortexOS.crew.signin``: who is asking is whoever ``sign_in`` named last."""
    mod = types.ModuleType("CortexOS.crew.signin")
    who: ContextVar[Any] = ContextVar("fake_signed_in", default=None)
    state = {"now": None}
    names = ["Aina Rahman", "Ben Ooi"]  # both can sign in from the start
    row = lambda name: {"id": f"p-{name.lower().replace(' ', '-')}", "name": name, "role": "member", "money": True}  # noqa: E731
    mod.SigninStore = lambda _dir: SimpleNamespace(people=lambda: [row(n) for n in dict.fromkeys([*names, *([state["now"].name] if state["now"] else [])])])  # type: ignore[attr-defined]
    mod.enabled = lambda: True  # type: ignore[attr-defined]
    mod.current = lambda: who.get() or state["now"]  # type: ignore[attr-defined]
    mod.named = lambda w: mod.current().name if w in {"person", "me"} and mod.current() else w  # type: ignore[attr-defined]
    mod.sign_in = lambda name: state.update(now=SimpleNamespace(**row(name)))  # type: ignore[attr-defined]
    return mod


def wire(app: Any) -> None:
    """What the joiner adds to company_app.py, for as long as it is not there."""
    from CortexOS.crew import company_app, netie_loop, netie_routes

    if "prepare_draft" not in company_app.TOOL_NAMES:
        plain = company_app.run_tool
        company_app.TOOL_NAMES = company_app.TOOL_NAMES | netie_loop.TOOL_NAMES  # type: ignore[misc]
        company_app.run_tool = lambda name, args, who, company_id=None: netie_loop.run_tool(name, args, who) if name in netie_loop.TOOL_NAMES else plain(name, args, who, company_id)  # type: ignore[assignment]
    if not any(getattr(r, "path", "") == "/crew/netie/room" for r in app.routes):
        app.include_router(netie_routes.build_netie_router(app.state.crew))


class World:
    """One running company. ``http`` is any client with get, post, patch, put and delete."""

    def __init__(self, folder: Path, *, people: bool = False, start: str = "2026-12-14") -> None:
        from CortexOS.crew import activity, store
        from CortexOS.crew.config import CrewSettings
        from CortexOS.crew.server import create_app
        from tests.test_crew.conftest import FakeBridge

        self.clock = Clock(datetime.now(SGT))
        self.clock.to(start, "09:00")
        self.dms, self.model = Dms(self.clock), Model()
        mine = {**ENV, "CREW_DMS_URL": self.dms.base, "CREW_DECK_URL": self.dms.base}
        self._env = {k: os.environ.get(k) for k in mine}
        os.environ.update(mine)
        self._now = activity.now, store._now
        activity.now = lambda: self.clock.at.astimezone(timezone.utc).isoformat(timespec="seconds")
        store._now = lambda: self.clock.at.astimezone(timezone.utc).isoformat()
        self.signin = None
        if people:
            self.real_signin = sys.modules.get("CortexOS.crew.signin")
            self.signin = sys.modules["CortexOS.crew.signin"] = fake_signin()
            self.signin.sign_in("Aina Rahman")
        settings = CrewSettings(data_dir=folder, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
        self.app = create_app(settings, llm_chat=self.model, bridge=FakeBridge())
        from CortexOS.crew import company_app

        self._tools = company_app.TOOL_NAMES, company_app.run_tool
        wire(self.app)
        self.crew = self.app.state.crew
        self.http: Any = None
        self.loop.brain.clock = self.clock

    @property
    def loop(self) -> Any:
        from CortexOS.crew import netie_loop

        return netie_loop.current()

    def close(self) -> None:
        from CortexOS.crew import activity, company_app, netie_brain, store

        for k, was in self._env.items():  # left behind, they tell the next test's app that it has a model
            os.environ.pop(k, None) if was is None else os.environ.update({k: was})
        activity.now, store._now = self._now
        company_app.TOOL_NAMES, company_app.run_tool = self._tools  # type: ignore[misc,assignment]
        if self.signin is not None:
            sys.modules.pop("CortexOS.crew.signin", None)
            if self.real_signin is not None:  # the same one again: a second copy would not know who is asking
                sys.modules["CortexOS.crew.signin"] = self.real_signin
        netie_brain._open.clear()
        self.dms.server.shutdown()
        self.dms.server.server_close()

    # -- what a person does by hand

    def ask(self, verb: str, path: str, body: Any = None, code: int | None = None) -> Any:
        res = self.http.request(verb, f"/crew{path}", **({"json": body} if body is not None else {}))
        if code is not None:
            assert res.status_code == code, res.text
        else:
            assert res.status_code < 300, res.text
        return res.json()

    def say(self, text: str, who: str = "", thread: str = "", code: int | None = None) -> Any:
        import time

        if who and self.signin:
            self.signin.sign_in(who)
        got = self.ask("POST", "/netie/room", {"text": text, "thread": thread}, code)
        space = self.ask("GET", f"/netie/room?thread={thread}")["space_id"]
        for _ in range(600):
            if not self.crew.runtime._space_run.get(space):
                break
            time.sleep(0.02)
        return got

    def morning_by_hand(self, day: str, clock: str = "08:30") -> None:
        """Look at the reorder list, make a workbook, add a task: what the warehouse does each morning."""
        self.clock.to(day, clock)
        self.ask("POST", "/netie/step", {"does": "figure", "what": "low_stock", "columns": ["product", "branch", "quantity_on_hand", "reorder_level"]})
        self.clock.at += timedelta(minutes=4)
        self.ask("POST", "/outputs/workbook", {"space_id": SPACE})
        self.clock.at += timedelta(minutes=3)
        self.ask("POST", "/company/tasks", {"title": f"Order what is short, {day}"})

    def friday_by_hand(self, day: str, clock: str = "15:00") -> None:
        self.clock.to(day, clock)
        self.ask("POST", "/outputs/deck", {"space_id": SPACE, "title": "Business review"})

    def turn(self, day: str = "", clock: str = "") -> Any:
        """The routine loop comes round once."""
        if day:
            self.clock.to(day, clock)
        return self.loop.turn()

    def answer(self, card: Any, answer: str, words: str = "", who: str = "", **more: Any) -> Any:
        if who and self.signin:
            self.signin.sign_in(who)
        return self.ask("POST", f"/netie/cards/{card['id']}/answer", {"answer": answer, "words": words, **more})


def fill(w: World) -> None:
    """Four weeks in the life of this company, so that every page has something true on it."""
    people = w.signin is not None

    def who(name: str) -> None:
        if people:
            w.signin.sign_in(name)

    who("Aina Rahman")
    for name in ("Sinar Jaya", "Tembok Hardware"):
        w.ask("POST", "/company/accounts", {"name": name, "status": "customer", "email": f"orders@{name.split()[0].lower()}.example"})
    for day in ("2026-11-27", "2026-12-04", "2026-12-11"):
        w.friday_by_hand(day)
    w.answer(w.turn("2026-12-11", "16:00"), "good")
    who("Ben Ooi")
    for day in ("2026-12-14", "2026-12-15", "2026-12-16"):
        w.morning_by_hand(day)
    w.answer(w.turn("2026-12-16", "09:30"), "good")
    w.clock.to("2026-12-16", "10:02")
    w.model.room = ["Good to know."]
    w.say("Klang got the new racking, so the bolts are on row 4 now", "Ben Ooi")
    w.say("Sinar Jaya wants deliveries before noon from now on", "Mei Tan")
    w.model.room = [[call("netie_remember", kind="fact", text="We deliver to Sinar Jaya before noon", quote="Sinar Jaya wants deliveries before noon")], "Noted. I will put it on Friday's slides too."]
    w.say("Netie, please keep that about Sinar Jaya in mind", "Mei Tan")
    w.say("Remember that our warehouse is in Klang", "Aina Rahman")
    w.say("Aina Rahman looks after the stock", "Aina Rahman")
    w.model.room = ["Noted, PO is a purchase order here."]
    w.say("Netie, when I say PO I mean purchase order", "Ben Ooi")
    w.answer(w.turn("2026-12-17", "08:16"), "change", "Reorder level first, then branch", who="Ben Ooi")
    w.answer(w.ask("GET", "/netie/cards?state=ready")["cards"][0], "good", who="Ben Ooi")
    page = w.ask("GET", "/netie/instructions")["proposal"]
    w.ask("POST", f"/netie/instructions/{page['version']}", {"yes": True})
    w.clock.to("2026-12-17", "14:20")
    w.say("Ben Ooi looks after the stock", "Aina Rahman")
    w.dms.stock[0] = ("M8 bolt", "Klang", 5, 80)
    w.model.room = ["Five products are below their level. **M8 bolt** in Klang is the shortest: 5 left of 80.\n\n- Drill bit set, Ipoh: 3 of 20\n- Pallet wrap, Ipoh: 9 of 30\n\nI would order the bolts today, because Klang uses them every day."]
    w.say("Netie, what should we order first?", "Mei Tan")
    w.turn("2026-12-18", "08:16")
    w.clock.to("2026-12-18", "08:40")
    w.say("@Ben can you call the bolt supplier?", "Aina Rahman")
    w.say("Yes, right after the truck is out", "Ben Ooi")
    card = w.turn("2026-12-18", "14:46")
    w.answer(card, "change", "Shorter titles", who="Aina Rahman")
    flow = next(f for f in w.ask("GET", "/netie/routines")["workflows"] if "Reorder" in f["name"])
    w.ask("PATCH", f"/netie/routines/{flow['id']}", {"words": "at 7:45"})


def mixed_ui(target: Path, look: Path) -> Path:
    """The new look from its own branch with our two files in it, for looking before the joiner has joined them."""
    import shutil

    shutil.copytree(look, target, dirs_exist_ok=True)
    ours = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
    for name in ("co-netie.js", "co-netie.css"):
        shutil.copy(ours / name, target / name)
    page = (target / "app.html").read_text(encoding="utf-8")
    if "co-netie.js" not in page:
        page = page.replace("</head>", '  <link rel="stylesheet" href="/co-netie.css" />\n</head>').replace("</body>", '  <script src="/co-netie.js"></script>\n</body>')
        (target / "app.html").write_text(page, encoding="utf-8")
    return target


def main() -> None:
    import argparse
    import tempfile
    import time

    import httpx
    import uvicorn
    from fastapi.responses import FileResponse

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18796)
    ap.add_argument("--state", choices=("ready", "empty"), default="ready")
    ap.add_argument("--one", action="store_true", help="one person, no sign-in")
    ap.add_argument("--look", default="", help="the ui folder of the branch with the new look")
    got = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        w = World(Path(tmp) / "data", people=not got.one, start="2026-11-27")
        if got.look:
            ui = mixed_ui(Path(tmp) / "ui", Path(got.look))
            w.app.router.routes[:] = [r for r in w.app.router.routes if not (getattr(r, "path", "") in {"/", "/app"} or getattr(r, "path", "").lstrip("/") in {p.name for p in ui.iterdir()})]
            for path in [p for p in ui.rglob("*") if p.is_file()]:
                w.app.get("/app" if path.name == "app.html" else "/" + path.relative_to(ui).as_posix())(lambda path=path: FileResponse(path))
        served = threading.Thread(target=uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=got.port, log_level="warning")).run)
        served.start()
        w.http = httpx.Client(base_url=f"http://127.0.0.1:{got.port}", timeout=60, trust_env=False)
        time.sleep(2)
        if got.state == "ready":
            fill(w)
        w.model.room, w.model.slow = [], 1.5
        print(f"http://127.0.0.1:{got.port}/app#/netie", flush=True)
        served.join()


if __name__ == "__main__":
    main()
