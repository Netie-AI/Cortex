"""A made-up company behind the company pages, to look at them without the real parts.

    python -m tests.crew_company_fake --port 18791 [--mode full|empty|off]

Standard library only, this computer only, everything in memory. The shapes follow
docs/COMPANY_APP.md and the first drafts of parts A to D; every name and figure is invented.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
PREFIX = {"accounts": "A", "people": "P", "deals": "D", "tasks": "T", "projects": "J", "notes": "N"}
SINGULAR = {"accounts": "customer", "people": "person", "deals": "deal", "tasks": "task", "projects": "project", "notes": "note"}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".webmanifest": "application/manifest+json", ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2"}
CSP = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; frame-ancestors 'self'; base-uri 'none'"
)


class Refused(Exception):
    def __init__(self, code: int, detail: Any) -> None:
        super().__init__(str(detail))
        self.code, self.detail = code, detail


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def stamp(hours: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")


def months(n: int) -> list[str]:
    at = date.today().year * 12 + date.today().month - 1
    return [f"{k // 12:04d}-{k % 12 + 1:02d}" for k in range(at - n, at)]


class Company:
    def __init__(self, mode: str = "full") -> None:
        self.lock = threading.RLock()
        self.mode = mode
        self.rows: dict[str, dict[str, dict[str, Any]]] = {k: {} for k in PREFIX}
        self.history: list[dict[str, Any]] = []
        self.log: list[dict[str, Any]] = []
        self.price: dict[str, Any] = {"currency": None, "prices": []}
        self.setups: dict[str, dict[str, Any]] = {}
        self.files: list[dict[str, Any]] = []
        self.brand: dict[str, Any] = {"name": "", "colors": [], "logo": ""}
        self.space = "" if mode == "empty" else "made_up"
        self.built = 0 if mode == "empty" else 7  # figures worked out so far
        self.building = False
        self.bots: list[dict[str, Any]] = []
        self.confirms: list[dict[str, Any]] = []
        if mode != "empty":
            self._seed()

    # -- the made-up company -------------------------------------------------
    def _seed(self) -> None:
        def bot(bid: str, name: str, job: str, last: str, **more: Any) -> None:
            self.bots.append({"id": bid, "name": name, "job": job, "color": "", "last_message": last, "last_at": stamp(3), "busy": False, "needs_you": False, "routines": 0, **more})

        bot("b1", "Sales Analyst", "Answers questions about sales every morning", "November was the best month this year.")
        bot("b2", "Customer Follow-up", "Reminds customers about open quotes", "I need your yes to open a web page.", needs_you=True)
        bot("b3", "Data Collector", "Collects price lists from suppliers", "3 price lists saved.")
        self.confirms = [{"id": "c1", "space_id": "b2", "tool": "web_fetch", "args": {"url": "https://supplier.example/prices"}, "status": "pending", "created_at": stamp(0.6)}]
        add = self.create
        a = [add("accounts", {"name": n, "status": s, "phone": p, "email": e, "address": w, "about": t}, who, ago)["id"] for n, s, p, e, w, t, who, ago in [
            ("Kedai Kopi Seri Pagi", "customer", "+60 3-5550 1201", "orders@seripagi.example", "12 Jalan Teratai\n47000 Sungai Buloh", "Pays on time. Wants delivery before 8 am.", "person", 900),
            ("Harbour Lane Dental", "customer", "+65 5550 2210", "desk@harbourlane.example", "", None, "person", 800),
            ("Bright Fern Interiors", "prospect", "+60 4-555 0918", "hello@brightfern.example", "", None, "helper:Customer Follow-up", 300),
            ("Northgate Cold Storage and Logistics (Selangor) Sdn Bhd", "customer", None, "accounts@northgate.example", "", None, "person", 700),
            ("Little Oak Preschool", "past", "+60 3-5550 7745", None, "", None, "person", 1200),
            ("Meridian Print Works", "customer", "+65 5550 3344", "meridian@print.example", "", None, "person", 500)]]
        for name, role, acc in [("Mei Ling Tan", "Owner", 0), ("Farid Osman", "Buyer", 0), ("Dr Priya Nair", "Practice manager", 1), ("Jonas Lim", "Operations", 3)]:
            add("people", {"name": name, "role": role, "account_id": a[acc], "phone": "+60 12-555 0" + str(100 + acc)}, "person", 480)
        for t, acc, stage, amt, cur, step, on, owner in [
            ("Espresso machine and grinder", 0, "quoted", "18450.00", "MYR", "Call Mei Ling to agree the date", 0, "me"), ("Waiting room chairs", 1, "talking", "6200.00", "SGD", "Send three colour samples", -2, "Aina"),
            ("Office fit-out, two floors", 2, "lead", None, None, None, None, "me"), ("Shelving for cold room 4", 3, "talking", "42100.50", "MYR", None, None, "helper:Customer Follow-up"),
            ("Yearly service contract", 3, "quoted", "9600.00", "USD", "Jonas checks with finance", 6, "me"), ("Reception desk", 5, "lead", "3300.00", "SGD", "First visit", 3, "Aina"),
            ("Outdoor tables", 0, "won", "7800.00", "MYR", None, None, "me"), ("Book corner", 4, "lost", "2150.00", "MYR", None, None, "me"), ("Label printer", 5, "won", "1480.00", "SGD", None, None, "Aina")]:
            add("deals", {"title": t, "account_id": a[acc], "stage": stage, "amount": amt, "currency": cur, "next_step": step, "next_on": None if on is None else day(on), "owner": owner}, "person", 200)
        for t, st, pr, on, owner, acc in [
            ("Send the revised quote", "todo", 3, -3, "me", 0), ("Chase the unpaid invoice from October", "doing", 2, -1, "helper:Customer Follow-up", 3), ("Order more packing tape", "todo", 0, 0, "me", None),
            ("Confirm delivery slot", "todo", 1, 0, "Aina", 0), ("Approve the chair colours", "waiting", 1, 2, "me", 1), ("Collect supplier price lists", "doing", 0, 1, "helper:Data Collector", None),
            ("Update the price list on the website before the school holidays start", "todo", 0, 5, "Aina", None), ("Photograph the finished shop", "todo", 0, None, None, 0), ("Pay the van insurance", "done", 1, -6, "me", None), ("Write November sales summary", "done", 0, -4, "helper:Sales Analyst", None)]:
            add("tasks", {"title": t, "status": st, "priority": pr, "due_on": None if on is None else day(on), "owner": owner, "account_id": None if acc is None else a[acc], "blocked_by": []}, "person", 90)
        self.rows["tasks"]["T-4"]["blocked_by"] = ["T-1"]
        add("notes", {"text": "Mei Ling called. She likes the machine but wants the grinder in black. Needs it before the new shop opens.", "account_id": a[0]}, "person", 26)
        deal = self.rows["deals"]["D-1"]
        self.update("deals", "D-1", {"stage": "talking"}, deal["version"], "person", 60)
        self.update("deals", "D-1", {"stage": "quoted"}, 2, "helper:Customer Follow-up", 5)
        for who, action, subject, result, ago in [("helper:Sales Analyst", "ask", "business data", "ok", 4), ("helper:Data Collector", "load", "3 price lists", "ok", 7), ("helper:Data Collector", "read", "supplier.example", "failed", 7.2), ("helper:Customer Follow-up", "outputs.email_draft", "f9", "ok", 5)]:
            self.note(who, action, subject, result, ago)
        self.log.sort(key=lambda r: r["at"])
        for n, r in enumerate(self.log, 1):
            r["seq"] = n
        self.setups["s1"] = self._setup("s1", "Teratai Furnishings", loaded=True)
        self.files = [{"id": "f1", "name": "Business review October.pptx", "at": stamp(700)}]

    # -- records -------------------------------------------------------------
    def note(self, who: str, action: str, subject: str, result: str = "ok", ago: float = 0) -> None:
        self.log.append({"seq": len(self.log) + 1, "at": stamp(ago), "who": who, "action": action, "subject": subject, "result": result, "detail": {}})

    def _keep(self, action: str, who: str, before: Any, after: dict[str, Any], ago: float, undoes: int | None = None) -> int:
        self.history.append({"id": len(self.history) + 1, "at": stamp(ago), "who": who, "action": action, "kind": after["kind"], "record_id": after["id"], "before": copy.deepcopy(before), "after": copy.deepcopy(after), "undoes": undoes, "undone_by": None})
        self.note(who, action, f"{SINGULAR[after['kind']]} {after['id']}", ago=ago)
        return len(self.history)

    def get(self, kind: str, rid: str) -> dict[str, Any]:
        row = self.rows.get(kind, {}).get(rid)
        if row is None or row["deleted_at"]:
            raise Refused(404, f"There is no {SINGULAR.get(kind, 'list')} {rid}.")
        return row

    def create(self, kind: str, fields: dict[str, Any], who: str = "person", ago: float = 0) -> dict[str, Any]:
        rid = f"{PREFIX[kind]}-{len(self.rows[kind]) + 1}"
        base: dict[str, Any] = {"accounts": {"name": "", "status": "prospect"}, "deals": {"title": "", "stage": "lead", "amount": None, "currency": None, "next_step": None, "next_on": None}, "tasks": {"title": "", "status": "todo", "priority": 0, "due_on": None, "blocked_by": []}}.get(kind, {})
        if fields.get("amount") and not fields.get("currency"):
            raise Refused(422, "Please give the 'currency' of the amount, such as MYR or SGD.")
        row = {"kind": kind, "id": rid, "owner": None, "account_id": None, **base, **fields, "version": 1, "created_at": stamp(ago), "created_by": who, "updated_at": stamp(ago), "updated_by": who, "deleted_at": None}
        self.rows[kind][rid] = row
        self._keep("create", who, None, row, ago)
        return row

    def update(self, kind: str, rid: str, fields: dict[str, Any], version: Any, who: str = "person", ago: float = 0) -> dict[str, Any]:
        row = self.get(kind, rid)
        if not isinstance(version, int):
            raise Refused(422, "Please send 'version', the number on the row you are changing.")
        if version != row["version"]:
            raise Refused(409, {"message": f"{rid} was changed by {row['updated_by']} after you opened it.", "current": row})
        if {**row, **fields}.get("amount") and not {**row, **fields}.get("currency"):
            raise Refused(422, "Please give the 'currency' of the amount, such as MYR or SGD.")
        before = copy.deepcopy(row)
        row.update(fields, version=row["version"] + 1, updated_at=stamp(ago), updated_by=who)
        self._keep("update", who, before, row, ago)
        return row

    def undo(self, hid: int) -> dict[str, Any]:
        entry = next((h for h in self.history if h["id"] == hid), None)
        if entry is None:
            raise Refused(404, "There is no change with that number.")
        if not self._can_undo(entry):
            raise Refused(409, {"message": "A later change was made after this. Undo that one first."})
        row = self.rows[entry["kind"]][entry["record_id"]]
        before = copy.deepcopy(row)
        row.update(entry["before"] or {"deleted_at": stamp()}, version=row["version"] + 1, updated_at=stamp())
        entry["undone_by"] = self._keep("undo", "person", before, row, 0, undoes=hid)
        return {"ok": True, "history_id": entry["undone_by"], "record": row}

    def _can_undo(self, e: dict[str, Any]) -> bool:
        later = [h for h in self.history if h["record_id"] == e["record_id"] and h["id"] > e["id"] and not h["undone_by"] and not h["undoes"]]
        return not (e["undone_by"] or e["undoes"] or later)

    def entry(self, e: dict[str, Any]) -> dict[str, Any]:
        skip = {"kind", "id", "version", "created_at", "updated_at", "updated_by"}
        old, new = e["before"] or {}, e["after"]
        changes = [{"field": k, "before": old.get(k), "after": new.get(k)} for k in new if k not in skip and (old.get(k) or None) != (new.get(k) or None)]
        title = new.get("title") or new.get("name") or (new.get("text") or "")[:60]
        return {k: e[k] for k in ("id", "at", "who", "action", "kind", "record_id", "undoes", "undone_by")} | {"title": title, "changes": changes, "can_undo": self._can_undo(e), "why_not": ""}

    def live(self, kind: str) -> list[dict[str, Any]]:
        return [r for r in self.rows[kind].values() if not r["deleted_at"]]

    def find(self, kind: str, q: dict[str, str]) -> dict[str, Any]:
        if kind not in PREFIX:
            raise Refused(404, "There is no such list.")
        text, found = q.get("q", "").lower(), self.live(kind)
        found = [r for r in found if (not text or any(text in str(r.get(k) or "").lower() for k in ("id", "name", "title", "phone", "email", "text"))) and (not q.get("account_id") or r.get("account_id") == q["account_id"])]
        limit, offset = min(int(q.get("limit") or 50), 200), int(q.get("offset") or 0)
        return {"items": found[offset : offset + limit], "total": len(found), "limit": limit, "offset": offset}

    def today(self) -> dict[str, Any]:
        tasks = [t for t in self.live("tasks") if t["status"] != "done"]
        deals = [d for d in self.live("deals") if d["stage"] in {"lead", "talking", "quoted"}]
        dated = sorted([(t["due_on"], t) for t in tasks if t["due_on"]] + [(d["next_on"], d) for d in deals if d["next_on"]], key=lambda p: p[0])
        now = day(0)
        lists = {"overdue": [r for on, r in dated if on < now], "due_today": [r for on, r in dated if on == now], "waiting_on_me": [t for t in tasks if t["status"] == "waiting" and t["owner"] in {None, "me"}], "deals_no_next_step": [d for d in deals if not d["next_step"]]}
        return {"date": now, "counts": {k: len(v) for k, v in lists.items()}, **lists}

    def story(self, rid: str) -> dict[str, Any]:
        account = self.get("accounts", rid)
        linked = {k: [r for r in self.live(k) if r.get("account_id") == rid] for k in PREFIX if k != "accounts"}
        ids = {(k, r["id"]) for k, rs in linked.items() for r in rs} | {("accounts", rid)}
        events = [self.entry(h) for h in sorted(self.history, key=lambda h: h["at"]) if (h["kind"], h["record_id"]) in ids]
        return {"account": account, **linked, "deal_totals": [], "events": [{**e, "id": e["record_id"], "history_id": e["id"]} for e in events], "events_left_out": 0}

    # -- figures ---------------------------------------------------------------
    def numbers(self) -> dict[str, Any]:
        if not self.space:
            raise Refused(409, "No business data is loaded yet. Start on the Set up page.")
        out = self._figures()
        if self.building:
            self.built = min(self.built + 3, len(out["tiles"]))
            self.building = self.built < len(out["tiles"])
        for t in out["tiles"][self.built :]:
            t.update(status="unfitted", columns=[], rows=[], needs="invoices or orders with a date and an amount")
        if self.built < len(out["tiles"]):
            out["insights"] = {"points": []}
        out["building"] = {"running": self.building, "done": self.built, "total": len(out["tiles"]), "problems": []}
        return out

    def _figures(self) -> dict[str, Any]:
        shape = [61.2, 58.4, 66.1, 70.3, 64.9, 72.8, 75.5, 71.0, 79.4, 83.2, 88.6, 97.1, 69.8, 66.0, 74.2, 78.9, 73.1, 81.6, 84.9, 80.2, 88.8, 93.5, 99.4, 108.7]
        sales = [{"month": m, "sales_rm": f"{Decimal(str(v)) * 1000:.2f}"} for m, v in zip(months(24), shape, strict=True)]
        new = [{"month": m, "orders": 14 + (k * 7) % 11} for k, m in enumerate(months(8))]

        def tile(tid: str, group: str, kind: str, title: str, columns: list[str], rows: list[Any], **more: Any) -> dict[str, Any]:
            return {"id": tid, "group": group, "kind": kind, "title": title, "status": "ok" if rows else "missing", "columns": columns, "rows": rows, "question": title, "needs": "", "row_count": len(rows), "sql": "", **more}

        def rank(names: dict[str, str], a: str, b: str) -> list[dict[str, str]]:
            return [{a: n, b: v} for n, v in names.items()]

        return {"space_id": "made_up", "as_of": day(-2), "source": "invoices.xlsx", "tables": 6, "tiles": [
            tile("sales_by_month", "sales", "series", "Sales by month", ["month", "sales_rm"], sales, currency="MYR"),
            tile("owed", "money", "totals", "Money owed to you", ["outstanding_amount", "overdue_amount"], [{"outstanding_amount": "48210.40", "overdue_amount": "12905.00"}], currency="MYR"),
            tile("orders_by_month", "sales", "series", "Orders by month", ["month", "orders"], new),
            tile("top_customers", "customers", "rank", "Best customers, last 12 months", ["customer", "sales"], rank({"Northgate Cold Storage and Logistics (Selangor) Sdn Bhd": "214300.50", "Kedai Kopi Seri Pagi": "168900.00", "Harbour Lane Dental": "97450.00", "Meridian Print Works": "61200.00", "Little Oak Preschool": "18750.00"}, "customer", "sales"), currency="MYR"),
            tile("sales_by_category", "sales", "rank", "What sells, last 12 months", ["category", "sales"], rank({"Seating": "281400.00", "Kitchen": "199820.00", "Shelving": "142600.00", "Desks": "88100.00"}, "category", "sales"), currency="MYR"),
            tile("overdue_customers", "money", "table", "Who to chase", ["customer", "overdue_amount", "overdue_invoices", "earliest_due_date"], [{"customer": "Northgate Cold Storage and Logistics (Selangor) Sdn Bhd", "overdue_amount": "8400.00", "overdue_invoices": 2, "earliest_due_date": day(-41)}, {"customer": "Little Oak Preschool", "overdue_amount": "4505.00", "overdue_invoices": 1, "earliest_due_date": day(-19)}], currency="MYR"),
            tile("late_suppliers", "operations", "table", "Late suppliers", [], [], needs="purchase orders with promised and received dates")],
            "insights": {"points": [{"headline": "Northgate owes the most past its due date", "because": "Two invoices, RM 8,400 together, the oldest 41 days late.", "do_next": "Call Northgate about the two late invoices", "tile": "overdue_customers", "tone": "risk", "subject": "Northgate"}, {"headline": "Seating brings in the most", "because": "RM 281,400 in the last 12 months, ahead of kitchen at RM 199,820.", "do_next": "Put seating first on the website", "tile": "sales_by_category", "tone": "chance", "subject": "Seating"}], "dropped": 0, "failed": ""}}

    def forecast(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("tile_id") != "sales_by_month":
            return {"ok": False, "reason": "too_short", "message": "No forecast: it needs 12 complete months in a row and there are 8.", "notes": []}
        at = date.today().year * 12 + date.today().month - 1
        ahead = [{"month": f"{(at + k) // 12:04d}-{(at + k) % 12 + 1:02d}", "estimate": v, "low": v - 6100 - 900 * k, "high": v + 6100 + 900 * k} for k, v in enumerate([79200.0, 75400.0, 84100.0])]
        return {"ok": True, "tile_id": "sales_by_month", "column": "sales_rm", "months": ahead, "method": {"id": "seasonal", "name": "Straight line with a monthly pattern"}, "past_error": {"average_miss": 4310.0, "pct": 5.4}, "test": {"held_back_months": 12, "months_ahead": 3}, "notes": [], "message": "An estimate."}

    def cost(self, days: int) -> dict[str, Any]:
        def use(t: int) -> dict[str, Any]:
            money: dict[str, Any] = {"amount": None, "currency": None, "complete": False, "note": "no price set"}
            if self.price["prices"]:
                p = self.price["prices"][0]
                money = {"amount": f"{Decimal(p['in_per_million']) * t / 1000000:.4f}", "currency": p["currency"], "complete": True, "note": ""}
            return {"calls": t // 2100, "tokens_in": t, "tokens_out": 0, "tokens": t, "money": money}

        by_day = [{"day": day(k - days + 1), **use((k * 7919 + 4000) % 61000 if self.bots else 0)} for k in range(days)]
        return {"days": days, "total": use(sum(d["tokens"] for d in by_day)), "by_helper": [{"helper_id": b["id"], "name": b["name"], **use(n)} for b, n in zip(self.bots, (184200, 96400, 41800), strict=False)], "by_day": by_day, "price": self.price}

    # -- gather ----------------------------------------------------------------
    def _setup(self, sid: str, company: str, loaded: bool = False) -> dict[str, Any]:
        s = {"setup_id": sid, "company": company, "space_id": "made_up", "sources": [], "answered": False, "loaded": False}
        if loaded:
            s["sources"], s["answered"], s["loaded"] = [self._source("customers.csv", 1)], True, True
        return s

    @staticmethod
    def _source(name: str, n: int, ask: bool = False) -> dict[str, Any]:
        table = re.sub(r"\W+", "_", name.rsplit(".", 1)[0]).strip("_").lower() or "table"
        if name.lower().endswith((".pdf", ".docx", ".txt", ".eml")) or name.startswith("http"):
            return {"id": f"src{n}", "name": name, "kind": "text", "rows_in": 0, "rows_kept": 0, "rows_skipped": 0, "tables": [], "problems": [], "state": "ready"}
        if name.lower().endswith(".zip"):
            return {"id": f"src{n}", "name": name, "kind": "zip", "rows_in": 0, "rows_kept": 0, "rows_skipped": 0, "tables": [], "problems": ["This zip has a password. Take the files out and add them one by one."], "state": "not_read"}
        q = [{"table": table, "column": "invoice_date", "ask": f"In {table}, Invoice date: is 03/04/2026 day first or month first? 212 dates can be read both ways.", "options": ["day first", "month first"]}] if ask else []
        t = {"name": table, "columns": ["invoice_no", "customer", "invoice_date", "amount"], "types": ["id", "text", "date", "number"], "rows": 1204, "sample": [["INV-1001", "Kedai Kopi Seri Pagi", "2026-04-03", "1840.00"], ["INV-1002", "Harbour Lane Dental", "2026-04-05", "620.50"], ["INV-1003", "Meridian Print Works", "2026-04-05", "99.00"]], "rows_in": 1217, "rows_kept": 1204, "rows_skipped": 13, "skip_counts": {"repeated row": 8, "blank row": 4, "total row": 1}, "skipped": [{"row": 88, "reason": "repeated row", "text": "INV-1086, Harbour Lane Dental, 620.50"}, {"row": 1219, "reason": "total row", "text": "Grand total, 402118.20"}], "rules": ["Row 3 was used as the header", "Amount: RM signs and commas taken out"], "questions": q}
        return {"id": f"src{n}", "name": name, "kind": "xlsx", "rows_in": 1217, "rows_kept": 1204, "rows_skipped": 13, "tables": [t], "problems": [x["ask"] for x in q] + ["The total row says 402,118.20 but the rows add up to 401,498.20."], "state": "needs_answer" if ask else "ready"}

    def setup_view(self, sid: str) -> dict[str, Any]:
        s = self.setups.get(sid)
        if s is None:
            raise Refused(404, "There is no set up with that id.")
        n = sum(len(x["tables"]) for x in s["sources"])
        links = [{"from": "invoices.customer", "to": "customers.name", "match_pct": 96.4, "missing": []}] if n > 1 else []
        asking = any(t["questions"] for x in s["sources"] for t in x["tables"])
        status = "empty" if not s["sources"] else "loaded" if s["loaded"] else "needs_answer" if asking else "ready" if n else "nothing_to_load"
        receipt = {"ok": True, "tables": [{"name": t["name"], "rows_sent": t["rows"], "taken": True, "reason": ""} for x in s["sources"] for t in x["tables"]], "not_sent": []} if s["loaded"] else None
        return {k: s[k] for k in ("setup_id", "company", "space_id", "sources")} | {"status": status, "links": links, "same_name": [{"a": "Kedai Kopi Seri Pagi", "a_in": "x", "b": "KEDAI KOPI SERI PAGI (HQ)", "b_in": "y"}] if n > 1 else [], "notes": [], "receipt": receipt, "next_step": "", "services": s.get("services", []), "can_keep": True}


class Handler(BaseHTTPRequestHandler):
    company: Company
    protocol_version = "HTTP/1.1"

    def log_message(self, *_a: Any) -> None:
        return

    def _send(self, code: int, body: bytes, kind: str, **headers: str) -> None:
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-cache", "Content-Security-Policy": CSP, **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value: Any, code: int = 200) -> None:
        self._send(code, json.dumps(value).encode(), "application/json")

    def _any(self) -> None:
        url = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        parts = [unquote(p) for p in url.path.strip("/").split("/")]
        if parts[0] != "crew":
            name = "app.html" if parts[0] in {"", "app"} else "/".join(parts)
            path = Path(__file__).with_name("crew_ready_sample.js") if name == "ready-sample.js" else UI / name
            if (len(parts) == 1 or parts[0] in ("art", "fonts")) and ".." not in parts and path.suffix in TYPES and path.is_file():
                body = path.read_bytes()
                if name == "app.html" and self.company.mode == "full":  # made-up drafts for the first piece on Today
                    body = body.replace(b"</body>", b'  <script src="/ready-sample.js"></script>\n</body>')
                return self._send(200, body, TYPES[path.suffix] + ("" if path.suffix == ".woff2" else "; charset=utf-8"))
            return self._json({"detail": "Not Found"}, 404)
        if parts[1] == "spaces" and parts[-1] == "events":
            return self._stream()
        try:
            if raw and parts[1] == "company" and "json" not in (self.headers.get("Content-Type") or ""):
                raise Refused(415, "Please send JSON.")
            body = json.loads(raw) if raw and "json" in (self.headers.get("Content-Type") or "") else {}
            with self.company.lock:
                out = self._route(self.command, parts[1:], q, body)
            if isinstance(out, bytes):
                return self._send(200, out, "application/octet-stream", **{"Content-Disposition": 'attachment; filename="made-up.bin"'})
            self._json(out, 201 if self.command == "POST" and parts[1] == "company" and len(parts) == 3 else 200)
        except Refused as exc:
            self._json({"detail": exc.detail}, exc.code)

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _any

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                self.wfile.write(b": here\n\n")
                self.wfile.flush()
                time.sleep(2)
        except OSError:
            return

    def _route(self, verb: str, p: list[str], q: dict[str, str], body: dict[str, Any]) -> Any:
        c, head, n = self.company, p[0], len(p)
        if head == "fake" and verb == "POST":
            Handler.company = Company(body.get("mode", "full"))
            return {"ok": True}
        if head == "bots":
            if n == 1:
                return c.bots
            return {"templates": [{"id": "blank", "name": "Blank", "job": "", "starters": []}], "status": {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": "Not set up."}, "routines_on": True}}.get(p[1], [])
        if head == "spaces":
            return [{"id": "m1", "seq": 1, "role": "user", "content": "How was November?", "created_at": stamp(3.1), "meta": {}}, {"id": "m2", "seq": 2, "role": "assistant", "content": "November was the best month this year: **RM 108,700**.", "created_at": stamp(3), "meta": {}}] if p[-1] == "messages" and p[1] == "b1" else []
        if head == "confirms":
            return [x for x in c.confirms if x["space_id"] == q.get("space_id")]
        if c.mode == "off":
            raise Refused(404, "Not Found")
        if head == "company":
            return self._company(verb, p[1:], q, body)
        if head == "activity":
            return self._activity(verb, p[1:], q, body)
        if head == "outputs":
            return self._outputs(verb, p[1:], body)
        if head == "gather":
            return self._gather(verb, p[1:], q, body)
        raise Refused(404, "Not Found")

    def _company(self, verb: str, p: list[str], q: dict[str, str], body: dict[str, Any]) -> Any:
        c, n = self.company, len(p)
        if p[0] == "today":
            return c.today()
        if p[0] == "space":
            c.space = body["space_id"]
            return {"space_id": c.space}
        if p[0] == "numbers" and n == 2:
            c.built, c.building = 0, True
            return {"running": True, "done": 0, "total": 7, "problems": []}
        if p[0] == "numbers":
            return c.numbers()
        if p[0] == "history":
            if n == 3:
                return c.undo(int(p[1]))
            rows = [h for h in reversed(c.history) if (not q.get("kind") or h["kind"] == q["kind"]) and (not q.get("record_id") or h["record_id"] == q["record_id"])]
            return {"items": [c.entry(h) for h in rows[: int(q.get("limit") or 50)]]}
        if p[0] == "import":
            if n == 1:
                return {"import_id": "i1", "proposals": [{"key": "c1", "name": "Sunrise Pharmacy", "action": "add", "matches": [], "seen_in": [{"title": "Best customers, last 12 months"}]}, {"key": "c2", "name": "Harbour Lane", "action": "add", "matches": [{"id": "A-2", "name": "Harbour Lane Dental"}], "seen_in": [{"title": "Who to chase"}]}], "skipped": [], "problems": [], "note": "Only the customers named on the numbers page are listed."}
            return {"added": [c.create("accounts", {"name": k, "status": "customer"}) for k in body["accept"]], "not_added": []}
        if n == 3 and p[2] == "story":
            return c.story(p[1])
        if n == 1:
            return c.find(p[0], q) if verb == "GET" else c.create(p[0], body)
        if verb == "GET":
            return c.get(p[0], p[1])
        if verb == "PATCH":
            return c.update(p[0], p[1], {k: v for k, v in body.items() if k != "version"}, body.get("version"))
        row = c.get(p[0], p[1])
        c.update(p[0], p[1], {"deleted_at": stamp()}, int(q.get("version") or 0))
        c.history[-1]["action"] = "delete"
        return {"ok": True, "id": row["id"], "undo_history_id": len(c.history), "still_linked": {}}

    def _activity(self, verb: str, p: list[str], q: dict[str, str], body: dict[str, Any]) -> Any:
        c = self.company
        if not p:
            since = datetime.fromisoformat(q["since"].replace("Z", "+00:00")) if q.get("since") else None
            rows = [r for r in reversed(c.log) if (not q.get("who") or r["who"] == q["who"]) and (since is None or datetime.fromisoformat(r["at"]) >= since)]
            return {"items": rows[: int(q.get("limit") or 100)], "total": len(rows), "limit": 200}
        if p[0] == "verify":
            return {"checked": True, "ok": True, "note": "", "lines": len(c.log), "problems": [], "problem_count": 0} if c.bots else {"checked": False, "ok": False, "note": "There is nothing in the log to check yet."}
        if p[0] == "price":
            if verb == "PUT":
                c.price = {"currency": body["currency"], "prices": [{"model": "*", **body}]}
            return c.price
        return c.cost(int(q.get("days") or 30))

    def _outputs(self, verb: str, p: list[str], body: dict[str, Any]) -> Any:
        c = self.company
        if p[0] == "brand":
            if verb == "PUT":
                c.brand.update(body)
            return c.brand
        if p[0] == "files":
            return c.files if len(p) == 1 else b"made up"
        if p[0] == "forecast":
            return c.forecast(body)
        if p[0] == "email-draft":
            name = c.get("accounts", body["account_id"])["name"]
            return {"file": {"id": "e1", "name": "draft.eml"}, "to": "", "notes": [], "draft": True, "subject": f"Your quote, {name}", "body": f"Hello,\n\nI am writing about the quote we sent last week. ({body['purpose'].replace('_', ' ')})\n\nThank you."}
        made = {"id": f"f{len(c.files) + 1}", "name": (body.get("title") or "Figures") + (".pptx" if p[0] == "deck" else ".xlsx"), "at": stamp()}
        c.files.insert(0, made)
        return {"file": made, "left_out": [{"figure": "Late suppliers", "why": "Connect purchase orders with promised and received dates."}], "notes": []}

    def _gather(self, verb: str, p: list[str], q: dict[str, str], body: dict[str, Any]) -> Any:
        c = self.company
        if not p:
            return [{"setup_id": k, "company": s["company"], "space_id": "made_up", "created": stamp()} for k, s in c.setups.items()]
        if p[0] == "services":
            key = {"id": "key", "label": "Key", "secret": "yes"}
            return [
                {"id": "stripe", "title": "Stripe", "gives": "customers and invoices", "fields": [key], "steps": ["In Stripe open Developers, then API keys.", "Make a restricted key with Read for customers and invoices only.", "Copy the key and paste it here."]},
                {"id": "shopify", "title": "Shopify", "gives": "customers, orders and products", "fields": [{"id": "shop", "label": "Shop name", "secret": "", "hint": "the part before .myshopify.com"}, key], "steps": ["In Shopify admin open Settings, then Apps, then Develop apps.", "Copy its Admin API access token and paste it here."]}]
        if p[0] == "start":
            sid = f"s{len(c.setups) + 1}"
            c.setups[sid] = c._setup(sid, body["company"])
            return {"setup_id": sid, "space_id": "made_up"}
        s = c.setups.get(p[0])
        if s is None:
            raise Refused(404, "There is no set up with that id.")
        if len(p) == 1:
            return c.setup_view(p[0])
        if p[1] in {"file", "page"}:
            name = q.get("filename") or body.get("url") or "file"
            if "private" in name:
                raise Refused(422, "That page is not public, so it was not opened.")
            s["sources"].append(c._source(name, len(s["sources"]) + 1, ask="invoice" in name.lower() and not s["answered"]))
            s["loaded"] = False
            return {"sources": s["sources"][-1:], "note": ""}
        if p[1] == "service":
            if body["values"].get("key") != "made-up":
                raise Refused(422, "Stripe did not accept that key.")
            s["sources"].append(c._source(body["service"] + ".json", len(s["sources"]) + 1))
            s["loaded"] = False
            if body.get("keep"):
                s["services"] = [{"id": "k1", "service": body["service"], "fields": {}, "rows": {"customers": 120}, "last_read": stamp(), "problem": ""}]
            return {"sources": s["sources"][-1:], "note": ""}
        if p[1] == "refresh":
            few = [{"service": "Stripe", "table": "stripe_customers", "before": 120, "after": 30}]
            if not body.get("accept_smaller"):
                return {"status": "ask", "ask": "Stripe: stripe_customers had 120 rows and now has 30. Use the new, smaller data?", "changes": few, "problems": [], "notes": []}
            return {"status": "loaded", "ask": "", "changes": few, "problems": [], "notes": []}
        if p[1] == "source" and verb == "DELETE":
            s["sources"] = [x for x in s["sources"] if x["id"] != p[2]]
        if p[1] == "answer":
            assert isinstance(body["day_first"], bool)
            s["answered"] = True
            for x in s["sources"]:
                for t in x["tables"]:
                    x["problems"] = [w for w in x["problems"] if w not in [k["ask"] for k in t["questions"]]]
                    t["questions"] = []
        if p[1] == "load":
            s["loaded"] = True
            c.note("person", "gather.load", p[0])
            return {"setup_id": p[0], "space_id": s["space_id"], **c.setup_view(p[0])["receipt"]}
        return c.setup_view(p[0])


def serve(port: int = 0, mode: str = "full") -> ThreadingHTTPServer:
    Handler.company = Company(mode)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18791)
    ask.add_argument("--mode", default="full", choices=["full", "empty", "off"])
    got = ask.parse_args()
    print(f"http://127.0.0.1:{got.port}/app", flush=True)
    serve(got.port, got.mode).serve_forever()
