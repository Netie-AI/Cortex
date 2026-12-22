"""A made-up trading company with six helpers at work, to look at Home and Messages.

    python -m tests.crew_bots_fake --port 18797 [--state full|new|busy] [--one]

The server, the runtime, the store, the questions and the files are the real ones. Only the AI model is a
script. Every company, person and figure is invented.
"""

from __future__ import annotations

import io
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from importlib.machinery import ModuleSpec
from pathlib import Path
from typing import Any

from CortexOS.crew import bots
from CortexOS.crew.llm import LLMResult
from tests.crew_netie_fake import SGT, Model, World, call, fill

UI_NEW = {"co-bots.js": "text/javascript", "co-bots.css": "text/css"}


def wire(app: Any) -> None:
    """What the joiner adds to server.py, bots.py and policy.py, for as long as it is not there."""
    from fastapi.responses import FileResponse

    from CortexOS.crew import policy, questions

    if questions.ASK not in policy.INTERNAL_TOOLS:
        policy.INTERNAL_TOOLS = policy.INTERNAL_TOOLS | questions.TOOL_NAMES  # type: ignore[misc]
    if not getattr(bots.fit_specs, "asks", False):
        plain = bots.fit_specs

        def fit_specs(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = plain(specs)
            names = {s["function"]["name"] for s in out}
            leads = any(s["function"]["name"] == "spawn_agent" for s in specs)
            return [*out, questions.SPEC] if bots.customer_mode() and leads and questions.ASK not in names else out

        fit_specs.asks = True  # type: ignore[attr-defined]
        bots.fit_specs = fit_specs
    ui, here = app.state.crew.settings.ui_dir, {getattr(r, "path", "") for r in app.routes}
    for name, media in UI_NEW.items():
        if f"/{name}" not in here:
            app.get(f"/{name}")(lambda name=name, media=media: FileResponse(ui / name, media_type=media, headers={"Cache-Control": "no-cache"}))


def deck(lines: list[str], bars: list[float]) -> bytes:
    """A small file in the shape PowerPoint uses: enough for the first page to be read from it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as pack:
        paras = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in lines)
        for n in range(1, 7):
            pack.writestr(f"ppt/slides/slide{n}.xml", f"<p:sld>{paras if n == 1 else ''}</p:sld>")
        pack.writestr("ppt/charts/chart1.xml", "<c:val>" + "".join(f"<c:pt><c:v>{v}</c:v></c:pt>" for v in bars) + "</c:val>")
    return out.getvalue()


OWED = "customer,invoice,amount,days_late\nTembok Hardware,INV-2204,38200.00,52\nSinar Jaya,INV-2231,21648.26,41\nMutiara Homes,INV-2240,14900.00,33\nLim and Sons,INV-2257,9150.75,18\n"
QUOTES = "quote,customer,item,amount,sent\nQ-118,Bayu Resort,Pool deck timber,64200.00,2026-12-04\nQ-121,Sinar Jaya,M8 and M10 bolts,18450.00,2026-12-09\nQ-124,Harbour Lane Dental,Waiting room chairs,6200.00,2026-12-11\n"
PRICES = "supplier,item,price,read_on\nKencana Pack,Packing tape 48 mm,2.35,2026-12-21\nTriwira Supplies,Packing tape 48 mm,2.18,2026-12-21\nOne Box,Packing tape 48 mm,2.60,2026-12-15\n"
POSTS = "# Three posts for next week\n\nMonday: The bolts on row 4 are back, all sizes, collected from Klang the same day.\n\nWednesday: Fixing a deck before the holidays? Bring the plan, leave with the list.\n\nFriday: Closed 25 December. Orders before noon on the 24th still go out.\n"


class OfficeModel(Model):
    """The same script, and a line of their own for the helpers a lead brings in."""

    parts: dict[str, list[Any]] = {}

    async def __call__(self, model: str, messages: list[dict[str, Any]], **more: Any) -> LLMResult:
        head = str(messages[0]["content"])
        name = next((n for n in self.parts if f'"name": "{n}"' in head), "") if head.startswith("You are a helper") else ""
        if not name:
            return await super().__call__(model, messages, **more)
        self.calls.append({"system": head, "messages": [dict(m) for m in messages], "tools": []})
        step = self.parts[name].pop(0) if self.parts[name] else "That is all from me."
        used = {"prompt_tokens": 900, "completion_tokens": 60, "model": model}
        return LLMResult(text=step, **used) if isinstance(step, str) else LLMResult(tool_calls=[step], **used)


class Office:
    """The helpers and what they did, through the real runtime with a scripted model."""

    def __init__(self, w: World) -> None:
        self.w = w
        w.model.__class__ = OfficeModel
        bots._utc_now = lambda: w.clock.at.astimezone(timezone.utc)  # routines are made at the company's own time
        self.ids: dict[str, str] = {}

    def helper(self, name: str, kind: str = "", job: str = "", **more: Any) -> str:
        got = self.w.ask("POST", "/bots", {"name": name, "kind": kind, "job": job, **more})
        self.ids[name] = got["id"]
        return str(got["id"])

    def file(self, name: str, path: str, data: str | bytes) -> None:
        from CortexOS.crew.workspace import workspace_for

        root = workspace_for(self.w.crew.settings.data_dir, self.ids[name]).root
        (root / path).write_bytes(data.encode() if isinstance(data, str) else data)

    def at(self, hours_ago: float) -> None:
        self.w.clock.at = datetime.now(SGT) - timedelta(hours=hours_ago)

    def say(self, name: str, text: str, *steps: Any, wait: bool = True) -> None:
        space = self.ids[name]
        self.w.model.room = list(steps)
        self.w.ask("POST", f"/spaces/{space}/messages", {"text": text})
        for _ in range(600 if wait else 0):
            if not self.w.crew.runtime._space_run.get(space):
                return
            time.sleep(0.02)


def records(w: World) -> None:
    day = lambda n: (datetime.now(SGT) + timedelta(days=n)).date().isoformat()  # noqa: E731
    ids = {a["name"]: a["id"] for a in w.ask("GET", "/company/accounts")["items"]}
    for name, status, phone in [("Bayu Resort", "prospect", "+60 4-555 0918"), ("Mutiara Homes", "customer", "+60 3-5550 7745"), ("Lim and Sons", "customer", "+65 5550 3344"), ("Harbour Lane Dental", "customer", "+65 5550 2210"), ("Teratai Furnishings", "customer", "+60 3-5550 1201"), ("Little Oak Preschool", "past", None), ("Meridian Print Works", "customer", "+65 5550 0166")]:
        ids[name] = w.ask("POST", "/company/accounts", {"name": name, "status": status, "phone": phone, "email": f"hello@{name.split()[0].lower()}.example"})["id"]
    for title, who, stage, amount, cur, step, on in [
        ("Pool deck timber", "Bayu Resort", "quoted", "64200.00", "MYR", "Call Farid about the revised quote", 0), ("M8 and M10 bolts, yearly", "Sinar Jaya", "quoted", "18450.00", "MYR", "Agree the delivery days", 1),
        ("Waiting room chairs", "Harbour Lane Dental", "talking", "6200.00", "SGD", "Send three colour samples", -2), ("Shelving for the new store", "Mutiara Homes", "talking", "42100.50", "MYR", None, None),
        ("Show flat fit-out", "Mutiara Homes", "lead", None, None, None, None), ("Label printer", "Meridian Print Works", "lead", "3300.00", "SGD", "First visit", 3), ("Workshop benches", "Teratai Furnishings", "won", "27800.00", "MYR", None, None),
        ("Safety gloves, 40 boxes", "Tembok Hardware", "won", "5120.00", "MYR", None, None), ("Book corner", "Little Oak Preschool", "lost", "2150.00", "MYR", None, None)]:  # fmt: skip
        body = {"title": title, "account_id": ids[who], "stage": stage, "amount": amount, "currency": cur, "next_step": step, "next_on": None if on is None else day(on), "owner": "me"}
        w.ask("POST", "/company/deals", {k: v for k, v in body.items() if v is not None})
    for title, who, status, pr, on, owner in [
        ("Send Bayu Resort the revised quote", "Bayu Resort", "todo", 3, -1, "me"), ("Chase INV-2204 with Tembok Hardware", "Tembok Hardware", "doing", 2, -1, "helper:Accounts"), ("Sign the van insurance renewal", None, "todo", 1, 0, "me"),
        ("Confirm the 24 December delivery slots", "Sinar Jaya", "todo", 2, 0, "me"), ("Choose the photo for the price list cover", None, "waiting", 0, 2, "me"), ("Collect tape prices from three suppliers", None, "doing", 0, 1, "helper:Buying"),
        ("Update opening hours on the website", None, "todo", 0, 2, "Mei Tan"), ("Count the racking on row 4", None, "todo", 0, 6, "Ben Ooi")]:  # fmt: skip
        body = {"title": title, "account_id": ids.get(who or ""), "status": status, "priority": pr, "due_on": day(on), "owner": owner}
        w.ask("POST", "/company/tasks", {k: v for k, v in body.items() if v is not None})


def busy_office(w: World, state: str = "full") -> Office:
    """One believable day. Newest last, so the list is in order."""
    o = Office(w)
    who = lambda name: w.signin and w.signin.sign_in(name)  # noqa: E731
    if w.signin:
        w.signin.__spec__ = ModuleSpec(w.signin.__name__, None)  # Care looks for the part before it asks it
        w.signin.OWNER = "member"
    who("Aina Rahman")
    o.at(30)
    for name, kind in (("Chief of staff", "chief-of-staff"), ("Marketing", "marketing"), ("Operations", "operations"), ("Buying", "buying"), ("Sales", "sales"), ("Accounts", "accounts")):
        k = next(x for x in w.ask("GET", "/bots/kinds") if x["id"] == kind)
        o.helper(name, kind, uses=k["uses"], routines=[{**r, "enabled": kind in {"accounts", "chief-of-staff"}} for r in k["routines"]])
        w.clock.at += timedelta(minutes=3)
    records(w)
    o.at(27)
    o.say("Operations", "Can the 24 December runs still take one more drop in Klang?", call("my_tasks"), call("find_records", kind="tasks", q="delivery"), "Yes, one more. The morning van has room for four pallets after Sinar Jaya, and it is back before noon.\n\nThe afternoon run is full.")
    o.at(25)
    o.file("Marketing", "price-list.csv", PRICES)
    o.say("Marketing", "Write three short posts for next week. We close on the 25th.", call("ws_read", path="price-list.csv"), call("ws_write", path="posts-week-52.md", content=POSTS), "Three posts are ready, one for Monday, Wednesday and Friday. The Friday one says when you close.\n\nNothing is posted. You choose what goes out.")
    o.at(5)
    o.file("Buying", "tape-prices.csv", PRICES)
    o.say("Buying", "Compare tape prices from our three suppliers.", call("web_fetch", url="https://onebox.example/prices"), call("ws_write", path="tape-compared.csv", content=PRICES), "Triwira is cheapest: RM 2.18 a roll against RM 2.35 at Kencana Pack.\n\nThe One Box price is from 15 December, because I could not open their page. Send me their list if you want today's.")
    o.at(3.2)
    o.file("Accounts", "open-invoices.csv", OWED)
    o.say("Accounts", "Who owes us, and how late are they?", call("ws_read", path="open-invoices.csv"), call("table_calc", sql="SELECT SUM(amount) FROM open_invoices"), call("ws_write", path="who-owes-us.csv", content=OWED), "Four customers owe **RM 83,899.01** past the due date. Tembok Hardware is the oldest, 52 days.\n\n| Customer | Amount | Days late |\n|---|---|---|\n| Tembok Hardware | 38,200.00 | 52 |\n| Sinar Jaya | 21,648.26 | 41 |\n| Mutiara Homes | 14,900.00 | 33 |\n| Lim and Sons | 9,150.75 | 18 |")
    first = next(i for i in w.ask("GET", f"/bots/{o.ids['Accounts']}/chat")["items"] if i["kind"] == "said")
    w.ask("POST", f"/bots/{o.ids['Accounts']}/good", {"message_id": first["id"], "on": True})
    o.at(3)
    o.say("Accounts", "Draft the reminders. Keep them friendly.", call("find_records", kind="accounts", q="Tembok"), call("ws_write", path="reminders.md", content="# Reminders\n\nDear Tembok Hardware,\n\nInvoice INV-2204 for RM 38,200.00 was due on 31 October.\n"), call("ask_person", question="Sinar Jaya says one delivery was short. Should their reminder wait?", options=[{"label": "Leave them out today", "hint": "I check the delivery first and tell you what I find"}, {"label": "Send it to them too", "hint": "The full amount, as on the invoice"}, {"label": "Ask only for the part they agree with", "hint": "RM 17,900.00, without the short delivery"}], other=True), "Three reminders are drafted. For Sinar Jaya I need you to choose, because they say a delivery was short.")
    o.at(1.4)
    o.file("Chief of staff", "business-review.pptx", deck(["November was the best month this year", "Sales RM 465,520, up 8% on October", "Four customers owe RM 83,899.01"], [398200, 441600, 429450, 465520]))
    w.model.parts = {
        "Figures": [call("ws_write", path="figures.csv", content="figure,value,read_on\nSales November,465520.00,2026-12-21\nOwed,612480.55,2026-12-21\nOverdue,83899.01,2026-12-21\n"), "Sales, owed, overdue and stock are in figures.csv, all read yesterday."],
        "Open_deals": [call("ws_write", path="deals.csv", content="deal,customer,next_step\nPool deck timber,Bayu Resort,Call Farid\nShelving for the new store,Mutiara Homes,\nShow flat fit-out,Mutiara Homes,\n"), "Six open deals. Two have no next step: Shelving for the new store and Show flat fit-out."],
    }
    spawn = lambda name, brief, output: call("spawn_agent", name=name, role="", brief=brief, output=output)  # noqa: E731
    o.say("Chief of staff", "Get me ready for the Friday review.",
          [spawn("Figures", "Goal: the four figures for the review.\nSave: figures.csv\nDone when: each has its date.", "figures.csv"), spawn("Open_deals", "Goal: list the deals to talk about.\nSave: deals.csv\nDone when: each has a next step or says it has none.", "deals.csv")],
          call("wait_for_replies"), call("ws_write", path="review-notes.md", content="# Friday review\n\n- Sales\n- Who owes us\n- Two deals with no next step\n"),
          "The review is ready: six slides and one page of notes.\n\n- Lead with November, the best month this year.\n- Two deals have no next step. Decide them in the room.\n- Ben needs your word on the racking.")  # fmt: skip
    o.at(0.6)
    o.file("Sales", "quotes.csv", QUOTES)
    o.say("Sales", "Which quotes have gone quiet? Put the numbers in the quote program too.", call("ws_read", path="quotes.csv"), "Three quotes have no answer. Q-118 for Bayu Resort is the largest: RM 64,200.00, sent 18 days ago.\n\nI can put the new dates in the quote program. I need your yes for the steps on your computer.")
    lead = w.crew.runtime.ensure_manager(o.ids["Sales"])
    w.crew.store.create_confirm(o.ids["Sales"], run_id="made-up", agent_id=lead["id"], tool="pointer.pointer_act", args={"actions": [{"type": "open", "target": "Quote book.xlsx"}, {"type": "click", "x": 412, "y": 233}, {"type": "type", "value": "Follow up 23 December"}]})
    if state == "busy":
        o.at(0.05)
        w.model.slow = 600
        o.say("Operations", "Make the delivery list for tomorrow.", "later", wait=False)
        time.sleep(0.3)
        w.model.slow = 1.5
    o.at(0)
    from CortexOS.crew import company_app

    company_app._views.kept.clear()  # the figures are read again at today's date
    return o


def _wait(get: Any) -> Any:
    for _ in range(400):
        got = get()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("nothing came")


def main() -> None:
    import argparse
    import tempfile

    import httpx
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18797)
    ap.add_argument("--state", choices=("full", "busy", "new"), default="busy")
    ap.add_argument("--one", action="store_true", help="one person, no sign-in")
    got = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        w = World(Path(tmp) / "data", people=not got.one, start="2026-11-27")
        wire(w.app)
        served = threading.Thread(target=uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=got.port, log_level="warning", timeout_graceful_shutdown=1)).run)
        served.start()
        w.http = httpx.Client(base_url=f"http://127.0.0.1:{got.port}", timeout=60, trust_env=False)
        time.sleep(2)
        if got.state != "new":
            fill(w)
            busy_office(w, got.state)
        w.clock.at = datetime.now(SGT)
        w.model.room, w.model.slow = [], 1.5
        print(f"http://127.0.0.1:{got.port}/app#/today", flush=True)
        served.join()


if __name__ == "__main__":
    main()
