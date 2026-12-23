"""The whole app with something of every kind in it, and texts that name them, to look at links in a browser.

    python -m tests.crew_links_dev [--many 300] [--records 5000] [--empty]

It is the real server of ``crew_joined`` with sign-in on. It prints the address and who may sign in. Every name is made up.
"""

from __future__ import annotations

import argparse
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.crew_joined import WORDS, Joined

SOON, PAST = 3, -4


def ok(res: Any) -> Any:
    assert res.status_code in {200, 201}, f"{res.request.url} {res.status_code} {res.text[:300]}"
    return res.json()


def fill(app: Joined, *, mail: bool = True) -> SimpleNamespace:
    """One of each kind, made by the routes a page uses, and a doc, a chat, notes and a letter that name them."""
    from CortexOS.crew import company, day, stock, tables_store

    o, ben, live, today = app.owner, getattr(app, "ben", app.owner), company.live, day.today()
    on = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    made = SimpleNamespace(cafe=live.create("accounts", {"name": "Harbour Cafe", "phone": "012 345 6789", "status": "customer"}, "Olga Owner")["id"])
    made.north = live.create("accounts", {"name": "Northgate", "status": "customer", "email": "hello@northgate.example"}, "Olga Owner")["id"]
    made.mei = live.create("people", {"name": "Mei Tan", "account_id": made.cafe, "role": "Buyer"}, "Olga Owner")["id"]
    made.freezer = live.create("deals", {"title": "Two chest freezers", "account_id": made.cafe, "stage": "quoted", "amount": "18400", "currency": "MYR", "next_step": "Send the revised quote", "next_on": on(SOON)}, "Olga Owner")["id"]
    made.move = live.create("projects", {"title": "Move to the new unit", "status": "active"}, "Olga Owner")["id"]
    made.call = live.create("tasks", {"title": "Call Mei about the delivery", "due_on": on(PAST), "owner": "Ben Member", "account_id": made.cafe, "deal_id": made.freezer}, "Olga Owner")["id"]
    made.paid = live.create("tasks", {"title": "Send the deposit invoice", "status": "done", "owner": "helper:Stock Helper", "account_id": made.cafe}, "Olga Owner")["id"]
    made.wait = live.create("tasks", {"title": "Book the van", "due_on": on(SOON), "project_id": made.move, "blocked_by": [made.call], "detail": f"After T-1. Ask [Northgate](netie:accounts/{made.north}) for their ramp."}, "Olga Owner")["id"]
    made.note = live.create("notes", {"text": f"Mei wants the freezers before Friday. See Two chest freezers ({made.freezer}) and Book the van.", "account_id": made.cafe}, "Olga Owner")["id"]
    made.event = ok(o.post("/crew/calendar/events", json={"title": "Site visit at Harbour Cafe", "start": f"{on(1)}T10:00", "end": f"{on(1)}T11:00", "about": f"accounts/{made.cafe}", "note": "Bring the drawing. Mei Tan opens the door."}))["id"]
    made.hidden = ok(ben.post("/crew/calendar/events", json={"title": "Doctor in Klang", "start": f"{on(1)}T15:00", "end": f"{on(1)}T16:00", "private": True}))["id"]
    made.helper = ok(o.post("/crew/bots", json={"name": "Stock Helper", "job": "Watches the stock and says what runs out"}))["id"]
    made.table = tables_store.current().new("Delivery slots", "Olga Owner", [{"name": "Slot", "type": "text"}, {"name": "Driver", "type": "text"}])
    goods = stock.current()
    made.item = goods.keep_item({"name": "Sunflower oil 5 L", "unit": "tin", "low": 200}, "Olga Owner")
    with goods.change():
        made.place = goods.add_place({"building": "", "aisle": "A", "bay": 3, "level": 1, "spot": 2})
    goods.write([{"kind": "received", "item": made.item, "to": made.place, "qty": 142}], "Olga Owner", "seed-000000001")
    made.order = goods.new_order({"way": "out", "party": "Harbour Cafe", "account": made.cafe, "due": on(SOON), "lines": [{"item": made.item, "qty": 40}]}, "Olga Owner", "seed-000000002")["order"]
    if mail:
        app.connect()
        thread = next(t for t in ok(o.get("/crew/mail/threads?in=all"))["items"])
        made.letter = str(thread["id"])
    words = [
        f"# Harbour Cafe, the week ahead\n\nMei asked for the freezers before Friday. The quote is [Two chest freezers](netie:deals/{made.freezer}) and it waits for one answer.",
        f"[Ben](netie:tasks/{made.call}) has [the call](netie:tasks/{made.call}), and the deposit is out: [Deposit](netie:tasks/{made.paid}). We go there together: [the visit](netie:events/{made.event}).",
        f"- Oil for them: [oil](netie:items/{made.item})\n- Their order: [order](netie:orders/{made.order})\n- Slots: [slots](netie:tables/{made.table})\n- Something of Ben: [private](netie:events/{made.hidden})",
        f"The letter about it is [their letter](netie:mail/{made.letter})." if mail else "",
        f"The person there is [Mei](netie:people/{made.mei}). The whole move is in [the project](netie:projects/{made.move}). [Stock Helper](netie:helpers/{made.helper}) watches the oil.",
    ]
    made.doc = ok(o.post("/crew/docs", json={"title": "The week with Harbour Cafe", "md": "\n\n".join(words)}))["id"]
    return made


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--many", type=int, default=0, help="a doc with this many links")
    ask.add_argument("--records", type=int, default=0, help="so many tasks beside")
    ask.add_argument("--empty", action="store_true")
    got = ask.parse_args()
    patch = pytest.MonkeyPatch()
    with tempfile.TemporaryDirectory() as folder:
        app = Joined(Path(folder), patch)
        try:
            made = SimpleNamespace() if got.empty else fill(app)
            from CortexOS.crew import company

            for n in range(got.records):
                company.live.create("tasks", {"title": f"Check pallet {n} in row {n % 40}"}, "Olga Owner")
            if got.many:
                marks = [f"[t](netie:tasks/T-{1 + n % max(3, got.records)})" for n in range(got.many)]
                made.many = ok(app.owner.post("/crew/docs", json={"title": "Many links", "md": "\n\n".join(" and ".join(marks[i : i + 6]) for i in range(0, len(marks), 6))}))["id"]
            print(f"{app.base}/app  (olga@x.example, ben@x.example, vic@x.example, the password is: {WORDS})\n{made}", flush=True)
            for name in ("owner", "ben", "vic"):
                print(name, "; ".join(f"{c.name}={c.value}" for c in getattr(app, name).cookies.jar), flush=True)
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
        finally:
            app.close()
            patch.undo()


if __name__ == "__main__":
    main()
