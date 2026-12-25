"""What this company has, as one map: customers, deals, tasks, items, documents, tables, figures, with real counts and how they hang together.

Everything is counted where it is kept, at the moment somebody looks. Nothing is copied. A part that is not in this
copy, or cannot be read just now, is not on the map, and the map says so when it is the second.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Mapping
from typing import Any

from CortexOS.crew import (
    calendar_store,
    companies,
    company,
    docs_store,
    flow_steps,
    machines,
    netie_work,
    outputs,
    past_work,
    tables_store,
)
from CortexOS.crew.flow_make import Flows
from CortexOS.crew.netie_brain import BrainError, Person, clean
from CortexOS.crew.outputs_figures import OutputError

log = logging.getLogger(__name__)

NEWEST = 5
OWN_TABLES = 5  # more tables than this stand together as one thing
_BROKEN = (company.CompanyError, machines.MachineError, tables_store.TableError, docs_store.DocError, calendar_store.CalendarError, past_work.PastError, OutputError, BrainError, sqlite3.Error, OSError)

#: name, one of them, its small drawing, where its page is
KINDS: dict[str, tuple[str, str, str, str]] = {
    "customers": ("Customers", "customer", "customers", "customers"), "people": ("Contacts", "contact", "people", "customers"), "deals": ("Deals", "deal", "deals", "deals"), "tasks": ("Tasks", "task", "tasks", "tasks"), "projects": ("Projects", "project", "projects", "plan"),
    "notes": ("Notes", "note", "note", "customers"), "events": ("Calendar", "event", "calendar", "calendar"), "docs": ("Docs", "doc", "doc", "docs"), "papers": ("Past work", "document", "papers", "past"), "figures": ("Figures", "figure", "figure", "numbers"), "files": ("Files made", "file", "files", "numbers"),
    "tables": ("Tables", "table", "table", "tables"), "items": ("Items", "item", "stock", "stock"), "places": ("Places", "place", "places", "stock"), "orders": ("Orders", "order", "orders", "stock"), "work": ("Flows", "flow", "work", "flows"), "machines": ("Machines", "machine", "stock", "machines"),
}  # fmt: skip
_RECORD = {"customers": "accounts", "people": "people", "deals": "deals", "tasks": "tasks", "projects": "projects", "notes": "notes"}
#: from, to, the column that points there, and what it says
_POINTS = [
    ("people", "customers", "account_id", "at a customer"), ("deals", "customers", "account_id", "with a customer"), ("tasks", "customers", "account_id", "for a customer"), ("projects", "customers", "account_id", "for a customer"), ("notes", "customers", "account_id", "about a customer"),
    ("tasks", "deals", "deal_id", "that belong to a deal"), ("tasks", "projects", "project_id", "that belong to a project"), ("notes", "deals", "deal_id", "about a deal"), ("notes", "projects", "project_id", "about a project"),
]  # fmt: skip
_KIND_OF = {"accounts": "customers", "people": "people", "deals": "deals", "tasks": "tasks", "projects": "projects", "docs": "docs", "notes": "notes", "figures": "figures"}


def said(a: Mapping[str, Any], x: Mapping[str, Any]) -> str:
    """One line of the map in words: 8 of 9 tasks for a customer."""
    noun = f"rows in {a['name']}" if a["id"].startswith("table:") else KINDS[a["kind"]][1] + "s"
    part = "All" if x["n"] == a["count"] > 1 else f"{x['n']:,} of"
    return f"{part} {a['count']:,} {noun} {x['words']}"


class Map:
    def __init__(self, flows: Flows, me: Person) -> None:
        self.flows, self.me = flows, me
        self.things: dict[str, dict[str, Any]] = {}
        self.links: list[dict[str, Any]] = []
        self.missing: list[str] = []

    def part(self, name: str, read: Callable[[], None]) -> None:
        try:
            read()
        except _BROKEN as exc:
            log.info("the map leaves out %s: %s", name, type(exc).__name__)
            if getattr(exc, "code", 0) not in {409, 503} and getattr(exc, "status", 0) not in {409, 503}:
                self.missing.append(name)

    def put(self, kind: str, count: int, line: str = "", *, key: str = "", name: str = "", go: str = "") -> None:
        words = KINDS[kind]
        self.things[key or kind] = {"id": key or kind, "kind": kind, "name": name or words[0], "count": count, "line": line, "picture": words[2], "go": go or words[3]}

    def link(self, a: str, b: str, n: int, words: str) -> None:
        if n and a in self.things and b in self.things:
            self.links.append({"from": a, "to": b, "n": n, "words": words})

    def draw(self) -> dict[str, Any]:
        for name, read in (("customers and work", self._record), ("the calendar", self._calendar), ("docs", self._docs), ("tables", self._tables), ("the warehouse", self._stock), ("machines", self._machines), ("past work", self._papers), ("figures", self._figures), ("files", self._files), ("drawn work", self._work)):
            self.part(name, read)
        things = list(self.things.values())
        for x in self.links:
            x["text"] = said(self.things[x["from"]], x)
        return {"things": things, "links": self.links, "missing": self.missing, "empty": not any(t["count"] for t in things)}

    # -- each part, counted where it lives

    def _record(self) -> None:
        store = company.default_store()

        def count(kind: str, more: str = "") -> int:
            return int(store._all(f"SELECT COUNT(*) AS n FROM {_RECORD[kind]} WHERE deleted_at IS NULL {more}")[0]["n"])

        whole, real = count("customers"), count("customers", "AND status = 'customer'")
        self.put("customers", whole, f"{real:,} buy from you now" if whole and real != whole else "")
        late = len([t for t in store.open_tasks() if t["due_on"] and t["due_on"] < self.flows.today().isoformat()])
        deals, going = count("deals"), count("deals", "AND stage NOT IN ('won', 'lost')")
        tasks, todo = count("tasks"), count("tasks", "AND status != 'done'")
        self.put("deals", deals, f"{going:,} open" if deals else "")
        self.put("tasks", tasks, f"{late:,} late" if late else f"{todo:,} open" if tasks else "")
        for kind in ("people", "projects", "notes"):
            if n := count(kind):
                self.put(kind, n)
        for a, b, column, words in _POINTS:
            if a in self.things and b in self.things:
                n = int(store._all(f"SELECT COUNT(*) AS n FROM {_RECORD[a]} x JOIN {_RECORD[b]} y ON y.id = x.{column} AND y.deleted_at IS NULL WHERE x.deleted_at IS NULL")[0]["n"])
                self.link(a, b, n, words)

    def _calendar(self) -> None:
        store = calendar_store.current()
        seen = "gone_at IS NULL AND (private = 0 OR owner = ?)"
        with store._open() as db:
            n = db.execute(f"SELECT COUNT(*) AS n FROM events WHERE {seen}", (self.me.id,)).fetchone()["n"]
            about = db.execute(f"SELECT substr(about, 1, instr(about, '/') - 1) AS k, COUNT(*) AS n FROM events WHERE {seen} AND about != '' GROUP BY k", (self.me.id,)).fetchall()
        today = self.flows.today()
        self.put("events", n, f"{len(store.between(today, today, store.home, self.me.id)['items']):,} today" if n else "")
        for r in about:
            self.link("events", _KIND_OF.get(r["k"], ""), r["n"], f"about a {KINDS[_KIND_OF[r['k']]][1]}" if r["k"] in _KIND_OF else "")

    def _docs(self) -> None:
        store = docs_store.current()
        self.put("docs", store.listing(limit=1)["total"])
        with store.db() as db:
            rows = db.execute("SELECT l.kind, COUNT(DISTINCT l.doc_id) AS n FROM doc_links l JOIN docs d ON d.id = l.doc_id AND d.gone_at IS NULL GROUP BY l.kind").fetchall()
        self._later = [(r["kind"], r["n"]) for r in rows]
        for r in rows:
            self.link("docs", _KIND_OF.get(r["kind"], ""), r["n"], f"that speak of a {KINDS[_KIND_OF[r['kind']]][1]}" if r["kind"] in _KIND_OF else "")

    _later: list[tuple[str, int]] = []

    def _tables(self) -> None:
        store = tables_store.current()
        with store.lock:
            store.sheets.look()
            rows = store.listing()
            ties = {t["id"]: [c for c in store.columns(t["id"]) if c["type"] == "link"] for t in rows}
            # Those that hang together with something, then the big ones, stand by their own names.
            own = sorted(rows, key=lambda t: (-bool(ties[t["id"]]), -t["rows"], t["name"].casefold()))[:OWN_TABLES]
            for t in own:
                self.put("tables", t["rows"], clean(t["note"], 60), key=f"table:{t['id']}", name=t["name"], go=f"tables/{t['id']}")
            if rest := len(rows) - len(own):
                self.put("tables", rest, "more tables", name="More tables")
            for t in own:
                cells = [r["cells"] for r in store.sheets.rows(t["id"]).values()]
                for c in ties[t["id"]]:
                    n = sum(1 for x in cells if x.get(c["id"]))
                    to = _KIND_OF.get(c["to"], "") or f"table:{c['to']}"
                    words = f'that name {"a " + KINDS[to][1] if to in KINDS else "a row"} under "{clean(c["name"], 40)}"'
                    self.link(f"table:{t['id']}", to, n, words)
        if not rows:
            self.put("tables", 0)

    def _stock(self) -> None:
        store = flow_steps._stock()
        if store is None:
            return
        seen = store.view()
        out = [i for i in seen["items"].values() if i["runs"]["state"] in {"out", "soon"}]
        self.put("items", len(seen["items"]), f"{len(out):,} {'runs' if len(out) == 1 else 'run'} out soon" if out else "")
        self.put("places", len(seen["places"]))
        self.link("items", "places", len({b[2] for b in seen["boxes"]}), "that lie in a place")
        if seen["orders"]:
            self.put("orders", len(seen["orders"]), "open")
            self.link("orders", "items", sum(1 for o in seen["orders"] if o["lines"]), "that say what they want")
            self.link("orders", "customers", sum(1 for o in seen["orders"] if o.get("account")), "for a customer")

    def _machines(self) -> None:
        store = machines.current()
        if not store.any:
            return
        whole = store.view()
        if whole["state"] == "ready":
            still = sum(1 for c in whole["machines"] if c["order"] == 0)
            self.put("machines", len(whole["machines"]), ("made up" if whole["made_up"] else "") or (f"{still:,} stand{'s' if still == 1 else ''} still" if still else ""))

    def _papers(self) -> None:
        if n := past_work.current().documents(self.me.id, limit=1)["total"]:
            self.put("papers", n)

    def _figures(self) -> None:
        if companies.current():
            view = self.flows._figures()
            ready = [t for t in view.get("tiles") or [] if isinstance(t, Mapping) and t.get("status") == "ok"]
            self.put("figures", len(ready), "from your business data" if ready else "")
            docs = dict(self._later).get("figures", 0)
            self.link("docs", "figures", docs, "with a figure in them")

    def _files(self) -> None:
        with outputs.current()._db() as db:
            if n := db.execute("SELECT COUNT(*) AS n FROM files WHERE private_to IN ('', ?)", (self.me.id,)).fetchone()["n"]:
                self.put("files", n)

    def _work(self) -> None:
        with self.flows.db() as db:
            n = db.execute("SELECT COUNT(*) AS n FROM flows WHERE gone_at IS NULL AND kept = 1").fetchone()["n"]
        if n:
            self.put("work", n)

    # -- one of them, looked at more closely

    def one(self, thing: str) -> dict[str, Any]:
        whole = self.draw()
        t = self.things.get(thing)
        if t is None:
            raise BrainError("That is not on the map any more.", 404)
        newest: list[dict[str, Any]] = []
        try:
            newest = self._newest(t)
        except _BROKEN as exc:
            log.info("no newest for %s: %s", thing, type(exc).__name__)
        ties = []
        for x in whole["links"]:
            if thing not in {x["from"], x["to"]}:
                continue
            a, b = self.things[x["from"]], self.things[x["to"]]
            other = b if x["from"] == thing else a
            ties.append({"id": other["id"], "name": other["name"], "text": said(a, x)})
        return {**t, "newest": newest, "links": ties, "do": self._do(t), "ask": self._ask(t)}

    def _newest(self, t: Mapping[str, Any]) -> list[dict[str, Any]]:
        kind = t["kind"]
        if kind in _RECORD:
            store = company.default_store()
            rows = store._all(f"SELECT id FROM {_RECORD[kind]} WHERE deleted_at IS NULL ORDER BY created_at DESC, num DESC LIMIT {NEWEST}")
            names = dict(store._names())
            got = [store.get(_RECORD[kind], r["id"]) for r in rows]
            return [
                {"title": clean(r.get("title") or r.get("name") or r.get("text"), 90), "line": names.get(r.get("account_id"), "") or {"accounts": r.get("status", "")}.get(_RECORD[kind], ""), "at": r["created_at"], "go": f"customers/{r['id']}" if kind == "customers" else f"customers/{r['account_id']}" if r.get("account_id") and kind != "tasks" else t["go"]}
                for r in got
            ]  # fmt: skip
        if kind == "events":
            store_, today = calendar_store.current(), self.flows.today()
            rows_ = store_.between(today, netie_work.date.fromordinal(today.toordinal() + 60), store_.home, self.me.id)["items"]
            return [{"title": e["title"], "line": e.get("place") or "", "at": e["start"], "go": f"calendar/{e['id']}"} for e in rows_ if not e["hidden"]][:NEWEST]
        if kind == "docs":
            return [{"title": d["title"] or "No title", "line": d["start"][:90], "at": d["changed_at"], "go": f"docs/{d['id']}"} for d in docs_store.current().listing(limit=NEWEST)["items"]]
        if kind == "papers":
            return [{"title": d["title"], "line": str(d.get("folder") or ""), "at": d["at"], "go": f"past/{d['id']}"} for d in past_work.current().documents(self.me.id, limit=NEWEST)["items"]]
        if kind == "figures":
            return [{"title": f["title"], "line": f"{f['row_count'] or 0:,} rows" if f.get("row_count") else "", "at": "", "go": "numbers"} for f in self.flows._figures().get("tiles") or [] if f.get("status") == "ok"][:NEWEST]
        if kind == "files":
            return [{"title": f["name"], "line": "", "at": f["created_at"], "go": "", "file": f["url"]} for f in outputs.current().files(NEWEST, self.me.id)]
        if kind == "work":
            return [{"title": r["name"], "line": r["when"], "at": r["changed_at"], "go": f"flows/{r['id']}"} for r in self.flows.listing(self.me, limit=NEWEST)["items"] if r["kept"]]
        if kind == "tables":
            store_t = tables_store.current()
            if t["id"] == "tables":
                shown = {x.removeprefix("table:") for x in self.things if x.startswith("table:")}
                return [{"title": x["name"], "line": f"{x['rows']:,} rows", "at": x["changed_at"] if "changed_at" in x else "", "go": f"tables/{x['id']}"} for x in store_t.listing() if x["id"] not in shown][:NEWEST]
            tid = t["id"].removeprefix("table:")
            with store_t.lock:
                store_t.sheets.look()
                rows_t = sorted(store_t.sheets.rows(tid).items(), key=lambda x: str(x[1]["at"]), reverse=True)[:NEWEST]
                return [{"title": clean(store_t.sheets.title(tid, rid), 90) or "No name", "line": "", "at": r["at"], "go": t["go"]} for rid, r in rows_t]
        if kind == "machines":
            return [{"title": c["name"], "line": c["headline"], "at": c["news_at"], "go": f"machines/{c['id']}"} for c in machines.current().view()["machines"][:NEWEST]]
        seen = flow_steps._stock().view()
        if kind == "items":
            rows_s = sorted(seen["items"].values(), key=lambda i: str(i["runs"]["on"] or "9999"))[:NEWEST]
            return [{"title": i["name"], "line": f"{i['there']:,} {i['units'] if 'units' in i else i['unit']}" + (f", runs out about {i['runs']['on']}" if i["runs"]["on"] else ""), "at": "", "go": "stock"} for i in rows_s]
        if kind == "orders":
            return [{"title": o["party"], "line": f"{len(o['lines'])} line{'' if len(o['lines']) == 1 else 's'}, due {o['due'] or 'no day'}", "at": o["at"], "go": "stock"} for o in seen["orders"][:NEWEST]]
        return [{"title": p[1], "line": p[2], "at": "", "go": "stock"} for p in seen["places"][:NEWEST]]

    def _do(self, t: Mapping[str, Any]) -> list[dict[str, str]]:
        """What can be done with it: each opens a page or draws a piece of work. Nothing happens by itself."""
        draw = {
            "customers": "Find customers who have gone quiet and write one line to each", "deals": "Show me the deals without a next step", "tasks": "Look at the late jobs, let me choose, write one line to each customer", "events": "Every weekday at 7:00, show me today's calendar",
            "figures": "Make the business slides", "items": "Show me what runs out this week in the stock", "orders": "Show me who is waiting for stock", "machines": "Every weekday at 7:30, show me the machines that stand still",
        }.get(t["kind"])  # fmt: skip
        if t["id"].startswith("table:"):
            draw = f"List the table {t['name']}"
        return [{"text": f"Open {t['name']}" if t["id"] != "tables" else "Open Tables", "go": t["go"]}, *([{"text": draw, "draw": draw}] if draw and t["count"] else [])]

    @staticmethod
    def _ask(t: Mapping[str, Any]) -> str:
        """The first words of a chat about it."""
        return f'the table "{t["name"]}"' if t["id"].startswith("table:") else {"customers": "our customers", "people": "the people we know at customers", "events": "our calendar", "papers": "our past work", "files": "the files we made", "work": "the work that is drawn under Flows", "items": "what is in stock", "figures": "our figures"}.get(t["kind"], f"our {t['name'].lower()}")
