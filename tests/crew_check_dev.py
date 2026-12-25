"""The whole app with something of every kind that waits, all of it made by the real tools and routes. Everything is made up.

    python -m tests.crew_check_dev [--many 2000] [--one] [--none] [--people]
"""

from __future__ import annotations

import argparse
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from tests.crew_joined import Joined
from tests.crew_netie_fake import call

SQL = "SELECT p.name AS product, b.name AS branch, s.on_hand AS quantity_on_hand, p.reorder_level\nFROM stock s\nJOIN products p ON p.id = s.product_id\nJOIN branches b ON b.id = s.branch_id\nWHERE s.on_hand < p.reorder_level\nORDER BY s.on_hand * 1.0 / p.reorder_level"
ASKED = {
    "text": "Klang used 412 M8 bolts in the last four weeks.", "badge": "l2_validated", "as_of": "2026-12-22", "sql_used": "SELECT SUM(qty) AS used FROM picks WHERE product = 'M8 bolt' AND branch = 'Klang' AND picked_on >= DATE '2026-11-25'",
    "rows": [{"used": 412}], "row_count": 1,
}  # fmt: skip

LETTER = "Good morning,\n\nthe new price list is ready. The chairs stay at the price we agreed on.\n\nShall we hold them for you, or would you like to see the other colours first?\n\nRegards\nOlga"


def helper(app: Joined, name: str, job: str = "") -> str:
    found = next((b for b in app.owner.get("/crew/bots").json() if b["name"] == name), None)
    return str(found["id"] if found else app.owner.post("/crew/bots", json={"name": name, "job": job or "Made up"}).json()["id"])


def does(app: Joined, name: str, words: str, *steps: Any, by: Any = None) -> str:
    """Somebody writes to a helper, and the helper does ``steps``."""
    space = helper(app, name)
    app.model.room = list(steps)
    got = (by or app.owner).post(f"/crew/spaces/{space}/messages", json={"text": words})
    assert got.status_code == 200, got.text
    app.idle(space)
    return space


def look(who: Any, ref: str) -> dict[str, Any]:
    got = who.get("/crew/check/one", params={"ref": ref})
    assert got.status_code == 200, got.text
    return dict(got.json())


def press(who: Any, seen: dict[str, Any], answer: str = "yes", *, headers: dict[str, str] | None = None, **more: Any) -> Any:
    """What the page does when somebody presses: the call that the look names, and which look it was."""
    c = seen["no" if answer == "no" else "yes"]["call"]
    return who.request(c["method"], "/crew" + c["path"], json={**c["body"], **more}, headers={"x-crew-shown": f"{answer} {seen['ref']} {seen['seal']}", **(headers or {})})


def said(who: Any, seen: dict[str, Any], answer: str, got: Any = None, **more: Any) -> Any:
    came = {k: v for k, v in (got.json() if got is not None else {}).items() if k in {"group", "change", "version", "history_ids", "moves"}}
    return who.post("/crew/check/said", json={"ref": seen["ref"], "answer": answer, "say": seen["say"], "who": seen["who"], "next": "", "came": {**came, "path": seen["no" if answer == "no" else "yes"]["call"]["path"]}, **more})


def refs(who: Any) -> dict[str, str]:
    """The names Home's list gives to what waits, by kind: the same routes the page reads."""

    def of(path: str, *keys: str) -> list[dict[str, Any]]:
        got = who.get("/crew" + path)
        body = got.json() if got.status_code == 200 else {}
        return body if isinstance(body, list) else next((body[k] for k in keys if k in body), [])

    out = [x["ref"] for x in of("/check/more", "items")]
    out += [f"question/{x['id']}" for x in of("/questions")] + [f"card/{x['id']}" for x in of("/netie/cards?state=ready", "cards")]
    out += [f"event/{x['id']}" for x in of("/calendar/suggestions", "suggestions")] + [f"booking/{x['id']}" for x in of("/calendar/bookings", "bookings")] + [f"stock/{x['id']}" for x in of("/stock/suggestions", "suggestions")]
    out += [f"run/{x['run']}" for x in of("/flows", "needs_you")] + [f"draft/{x['id']}" for x in of("/mail/drafts", "drafts")] + [f"mail/{x['id']}" for x in of("/mail/threads?kind=reply&done=false", "items")]
    out += [f"web/{x['id']}" for x in of("/web/asks")] + [f"computer/{x['id']}" for x in of("/computers/asks", "asks")] + [f"note/{x['id']}" for x in of("/when/notes", "notes")]
    today = who.get("/crew/company/today").json()
    out += [f"{'deal' if x['kind'] == 'deals' else 'task'}/{x['id']}" for k in ("overdue", "due_today", "waiting_on_me", "deals_no_next_step") for x in today.get(k, [])]
    for b in of("/bots"):
        out += [f"approval/{a['id']}" for a in who.get(f"/crew/bots/{b['id']}/chat").json().get("asks", [])]
    return {r.split("/")[0]: r for r in reversed(out)}


def supplier_table(app: Joined) -> dict[str, Any]:
    from CortexOS.crew import tables_store

    store = tables_store.current()
    made = store.new("Suppliers", "Olga Owner", [{"name": "Name", "type": "text"}, {"name": "Phone", "type": "text"}, {"name": "Days to deliver", "type": "number"}])
    cols = {c["name"]: c["id"] for c in store.columns(made)}
    store.edit(made, "Olga Owner", adds=[{"key": n, "set": {cols["Name"]: n, cols["Phone"]: p, cols["Days to deliver"]: d}} for n, p, d in (("Tan Fasteners", "03-555 0101", "7"), ("Lee Packaging", "03-555 0144", "3"), ("Klang Gloves", "03-555 0190", "10"))])
    rows = {store.sheets.title(made, r["id"]): r["id"] for r in store.all("SELECT id FROM rows WHERE table_id = ?", (made,))}
    return {"id": made, "cols": cols, "rows": rows}


def table_change(app: Joined, table: dict[str, Any]) -> None:
    app.dms.says = ASKED
    does(app, "Stock clerk", "The bolts came late again. Please put the suppliers right.", call("ask_business", question="How many M8 bolts did Klang use in the last four weeks?"), call("table_read", table=table["id"]),
         call("table_suggest", table=table["id"], why="Tan told us the new number and that it takes nine days now", changes=[{"row": table["rows"]["Tan Fasteners"], "set": {"Phone": "03-555 0177", "Days to deliver": 9}}, {"set": {"Name": "Perak Bolts", "Phone": "05-555 0160", "Days to deliver": 4}}]), "I suggested two changes in the list.")  # fmt: skip


def doc_change(app: Joined) -> str:
    from CortexOS.crew import docs_store, docs_text

    text = "# Opening the warehouse\n\nThe first one in switches on the lights and the fan.\n\nCheck the cold room. It must be below 6 degrees.\n\nPut the goods of yesterday on the shelves before the first truck comes at nine."
    made = app.owner.post("/crew/docs", json={"title": "Opening the warehouse", "md": text.split("\n\n", 1)[1]})
    assert made.status_code == 201, made.text
    doc, store = made.json()["id"], docs_store.current()
    line = next(b["id"] for b in store.get(doc)["blocks"] if "cold room" in docs_text.text_of(b))
    does(app, "Desk helper", "The cold room rule changed. Fix the page.", call("doc_read", doc=doc), call("doc_suggest", doc=doc, why="The rule is 4 degrees since Monday", changes=[{"line": line, "text": "Check the cold room. It must be below 4 degrees. Write the number on the sheet at the door."}, {"after": line, "text": "Call Mei when it is warmer than that."}]), "Two changes wait for you in the page.")
    return str(doc)


def fill(app: Joined, *, mail: bool = True) -> dict[str, Any]:
    """One of nearly every kind. Gives the ids the tests need."""
    from CortexOS.crew import company, company_app

    app.dms.sql["low_stock"] = SQL
    company_app._views.kept.clear()  # read before the query was there
    out: dict[str, Any] = {}
    if mail:
        app.connect()
    account = company.live.create("accounts", {"name": "Sinar Jaya", "status": "customer", "email": "orders@sinar.example"}, "Olga Owner")["id"]
    out["account"] = account
    out["task"] = company.live.create("tasks", {"title": "Send Sinar Jaya the new price list", "due_on": (date.today() - timedelta(days=2)).isoformat(), "account_id": account, "detail": "They asked twice."}, "helper:Desk helper")["id"]
    out["deal"] = company.live.create("deals", {"title": "Forty office chairs", "account_id": account, "amount": "48250.00", "currency": "MYR", "stage": "quoted"}, "Olga Owner")["id"]
    out["table"] = supplier_table(app)
    table_change(app, out["table"])
    out["doc"] = doc_change(app)
    does(app, "Stock clerk", "Order the bolts", call("ask_person", question="Which supplier first?", options=[{"label": "Tan Fasteners", "hint": "Nine days, cheaper"}, {"label": "Perak Bolts", "hint": "Four days"}], other=True), "I asked you which supplier to take.")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    does(app, "Desk helper", "Mei wants to count the cold room", call("calendar_suggest", title="Count the cold room with Mei", start=f"{tomorrow}T10:00", end=f"{tomorrow}T11:00", place="Klang", why="Mei asked for it in the room"), "It waits for you.")
    app.owner.post("/crew/stock/try", json={})
    item = next(iter(app.owner.get("/crew/stock").json()["items"]))
    does(app, "Stock clerk", "Northgate called", call("stock_suggest", why="Northgate called for more", order={"way": "out", "party": "Northgate Cold Storage (made up)", "lines": [{"item": item, "qty": 2}]}), "It waits for you.")
    app.say(app.owner, "", "Netie, make a list of what to reorder", call("prepare_draft", what="list", figure="low_stock", title="Reorder list"), "It is on a card.")
    work = app.owner.post("/crew/flows", json={"say": "Look at the customers, ask me first, and make an Excel list"}).json()
    app.owner.post(f"/crew/flows/{work['id']}/keep", json={"tick": work["tick"]})
    app.owner.post(f"/crew/flows/{work['id']}/run", json={})
    out["flow"] = work["id"]
    app.until(lambda: app.owner.get("/crew/flows").json()["needs_you"])
    out["run"] = app.owner.get("/crew/flows").json()["needs_you"][0]["run"]
    space = helper(app, "Desk helper")
    out["confirm"] = app.crew.store.create_confirm(space, run_id=None, agent_id=app.crew.runtime.ensure_manager(space)["id"], tool="web_fetch", args={"url": "https://supplier.example/prices"})["id"]
    if mail:
        from CortexOS.crew import mail as mail_mod

        does(app, "Desk helper", "Tell Sinar Jaya about the new prices", call("mail_draft", to="orders@sinar.example", subject="The new price list", body=LETTER), "The draft is ready.")
        out["draft"] = next(d["id"] for d in mail_mod.current().own_drafts()["drafts"] if d["subject"] == "The new price list")
    return out


def fill_more(app: Joined, stand: Any = None) -> dict[str, str]:
    """The kinds that need more to be there: the name of one of each. ``stand`` is a stand-in for a helper's computer."""
    from CortexOS.crew import company, netie_loop, plan_book, skills_store, tables_store, web_store
    from CortexOS.crew.web_store import By

    out: dict[str, str] = {}
    space = app.private(app.owner)
    app.say(app.owner, space, "please write this down", call("add_task", title="Order chairs", detail="Twelve"), "I asked you first.")
    out["question"] = f"question/{app.owner.get('/crew/questions').json()[-1]['id']}"
    store = skills_store.current()
    sid = store.new({"title": "Monthly count", "what": "Counts the shelves", "when": "At the end of a month", "steps": ["Print the list", "Count"]}, "Olga Owner")["id"]
    out["skill"] = f"skill/{sid}/{store.propose(sid, {'lesson': {'failed': 'The cold room was left out', 'cause': 'It is not on the list', 'rule': 'Count the cold room too'}}, 'The cold room was missing', 'helper:Stock clerk', '')}"
    job = company.live.create("projects", {"title": "Shop refit"}, "Olga")["id"]
    for t in ("Paint", "Lights"):
        company.live.create("tasks", {"title": t, "project_id": job}, "Olga")
    last = company.live.find("tasks", q="Lights", limit=1)["items"][0]["id"]
    plan_book.run_tool("plan_propose", {"project": job, "why": "It takes longer", "changes": [{"id": last, "days": 4}]}, "Planner")
    out["plan"] = f"plan/{app.owner.get('/crew/schedule/proposals').json()['items'][0]['id']}"
    app.say(app.owner, "", "Remember that our warehouse is in Klang", "Noted.")
    netie_loop.current().brain.propose_instructions()
    out["orders"] = f"orders/{app.owner.get('/crew/netie/instructions').json()['proposal']['version']}"
    out["web"] = f"web/{web_store.current().ask('search', 'Sinar Jaya chairs price', [{'kind': 'customer', 'text': 'Sinar Jaya'}], By('helper:Desk helper', '', helper(app, 'Desk helper')))['id']}"
    page = app.owner.post("/crew/calendar/pages", json={"title": "Visit the showroom", "hours": {str(d): [["00:00", "23:30"]] for d in range(7)}}).json()
    link = app.owner.post(f"/crew/calendar/pages/{page['id']}/link", json={"on": True}).json()["link"]
    from CortexOS.crew import calendar_store

    cal = calendar_store.current()
    slot = next(v for v in cal.free(cal.page(page["id"]), date.today() + timedelta(days=2), date.today() + timedelta(days=9)).values() if v)[0]
    app.owner.post(f"/book/{link}", data={"t": str(slot), "once": "a", "name": "Visitor One", "email": "one@example.com"}, follow_redirects=False)
    out["booking"] = f"booking/{app.owner.get('/crew/calendar/bookings').json()['bookings'][0]['id']}"
    made = app.owner.post("/crew/apps", json={"ask": "a price calculator"}).json()
    out["app"] = f"app/{made['id']}"
    tables_store.current()
    app.owner.post("/crew/trail/campaign", json={"offer": "Free delivery until the end of the month"})
    out["trail"] = "trail/" + app.until(lambda: next((t["id"] for t in app.owner.get("/crew/trail?kind=campaign").json()["items"] if t["ask"]), None))
    if stand is not None:
        app.say(app.owner, "", "look at the shop", call("computer_do", steps=[{"do": "open", "url": "https://shop.example.com/"}]), "It is open.")
        stand.hold("h1")
        stand.next = [{"did": "Pressed", "url": "https://shop.example.com/cart", "title": "Cart", "notes": ["HELD h1: this press sends something."], "text": ""}]
        app.say(app.owner, "", "press it", call("computer_do", steps=[{"do": "press", "ref": "r1"}]), "I asked you.")
        out["computer"] = f"computer/{app.owner.get('/crew/computers/asks').json()['asks'][0]['id']}"
    return out


def many(app: Joined, n: int) -> None:
    from CortexOS.crew import company

    for k in range(n):
        company.live.create("tasks", {"title": f"Call customer number {k + 1} about the delivery", "due_on": (date.today() - timedelta(days=1 + k % 30)).isoformat()}, "Olga Owner")


def main() -> None:
    import pytest

    ask = argparse.ArgumentParser()
    ask.add_argument("--many", type=int, default=0)
    ask.add_argument("--none", action="store_true")
    ask.add_argument("--one", action="store_true")
    ask.add_argument("--people", action="store_true")
    got = ask.parse_args()
    with tempfile.TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patch:
        app = Joined(Path(folder), patch, people=got.people)
        if got.one:
            table_change(app, supplier_table(app))
        elif not got.none:
            fill(app)
        many(app, got.many)
        print(f"{app.base}/app#/today", flush=True)
        for c in app.owner.cookies.jar:
            print(f"{c.name}={c.value}", flush=True)
        try:
            while True:
                time.sleep(1)
        finally:
            app.close()


if __name__ == "__main__":
    main()
