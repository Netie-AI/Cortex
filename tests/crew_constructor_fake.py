"""The part of DMS that knows what the data means, for tests: the same shapes as DMS's own review page and its answers.

Read off a running DMS (branch claude/dms-ontology-ask, 2026-12-23) with a made-up trading company. Every name is invented.
``ways`` says which routes this DMS has: ``review`` as on that branch, ``names`` for one before it, ``confirmed`` for the small
list it does not have yet.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlsplit


def now() -> str:
    """DMS reads the rows when it is asked. With the day of the recording in it, a flow found them too old four days later."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

OK, ASKED, NO = "approved", "proposed", "revoked"


class Company:
    """What one Space holds: things, links, figures, and rows for each thing."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def thing(self, ident: str, title: str, key: str, rows: int = 12, status: str = OK, **more: Any) -> str:
        self.items.append({
            "item_id": ident, "kind": "object", "status": status, "title": title, "description": "", "from_model": False, "fits": True, "says": f"Each row of {title}s is one {title}, told apart by {key}.",
            "evidence": [f"{rows:,} rows, each with its own {key}. None blank, none twice."], "example": f"{title} 1", "warning": "", "key": [key], "own_properties": [], "rules": [], **more,
        })  # fmt: skip
        self.rows[ident] = [{key: n + 1, "name": f"{title} {n + 1}", "day": f"2026-12-{n % 28 + 1:02d}"} for n in range(min(rows, 60))]
        return ident

    def link(self, ident: str, a: str, b: str, on: str, title: str = "", status: str = OK, **more: Any) -> str:
        self.items.append({"item_id": ident, "kind": "link", "status": status, "title": title, "description": "", "from_model": False, "fits": True, "says": f"Each {a} has one {b}, found by {on}.", "evidence": [f"60 of 60 {on} values lead to a {b} that exists."], "example": "", "warning": "", "from": a, "to": b, "on": on, **more})
        return ident

    def figure(self, ident: str, title: str, on: str, now: str = "7,738 RM", unit: str = "RM", status: str = OK, **more: Any) -> str:
        self.items.append({
            "item_id": ident, "kind": "measure", "status": status, "title": title, "description": "", "from_model": False, "fits": True, "says": f"{title} as the steward wrote it", "evidence": [f"Counted on 152 rows of {on}."], "example": f"Right now this is {now}.", "warning": "",
            "formula": "SUM(amount)", "counted_on": on, "as_of": "", "unit": unit, "synonyms": [], "date_columns": [], **more,
        })  # fmt: skip
        return ident

    def one(self, ident: str) -> dict[str, Any]:
        return next(i for i in self.items if i["item_id"] == ident)

    def titled(self, kind: str, title: str) -> dict[str, Any] | None:
        return next((i for i in self.items if i["kind"] == kind and i["status"] == OK and i["title"].casefold() == title.casefold()), None)


def trading() -> Company:
    c = Company()
    c.thing("t-customer", "Customer", "customer_id", 12)
    c.thing("t-item", "Item", "item_id", 9)
    c.thing("t-order", "Order", "order_no", 60)
    c.thing("t-line", "Order line", "line_id", 152)
    c.thing("t-count", "Stock count", "count_id", 54)
    c.thing("t-warehouse", "Warehouse", "wh_code", 2)
    c.thing("t-supplier", "Supplier", "supplier_id", 7, ASKED)
    c.thing("t-return", "Return note", "return_id", 3, NO)
    c.link("l-placed", "Order", "Customer", "customer_id", "placed by")
    c.link("l-ship", "Order", "Warehouse", "ship_from", "shipped from")
    c.link("l-bill", "Order", "Warehouse", "bill_from", "billed from")
    c.link("l-part", "Order line", "Order", "order_no", "part of")
    c.link("l-item", "Order line", "Item", "item_id", "of item")
    c.link("l-counted", "Stock count", "Item", "item_id", "of item")
    c.link("l-in", "Stock count", "Warehouse", "wh_code", "counted in", ASKED)
    c.figure("m-sales", "sales", "Order line")
    c.figure("m-late", "late orders", "Order", "20", "")
    c.figure("m-stock", "stock on hand", "Stock count", "624", "")
    c.figure("m-average", "average order value", "Order line", "152.38", "", ASKED)
    c.figure("m-booked", "booked", "Order line", "9,143", "RM", NO)
    return c


def many(things: int = 400) -> Company:
    """A big one: some things that everything hangs on, long names, and many that nobody has linked."""
    c = Company()
    for n in range(things):
        c.thing(f"t{n}", f"Part {n} of the works" if n % 7 else f"A rather long name for the thing number {n}", "id", 100 * n + 1, ASKED if n % 11 == 10 else OK)
    names = [i["title"] for i in c.items]
    for n in range(1, things):
        if n % 3:
            c.link(f"l{n}", names[n], names[n % 9 if n % 9 != n else 0], "id", "", c.items[n]["status"])
    for n in range(min(40, things)):
        c.figure(f"m{n}", f"Figure {n}", names[n], f"{n * 31:,}", "")
    return c


class Knows:
    """Answers for the ontology routes and for questions. Put it on a ``Dms`` as ``more``."""

    def __init__(self, companies: dict[str, Company], ways: tuple[str, ...] = ("review", "names")) -> None:
        self.companies, self.ways = companies, set(ways)
        self.asked: list[tuple[str, str]] = []
        self.reads: list[str] = []
        self.steward = True
        self.as_space = ""  # the Space it says it answers for, when that is another one
        self.used = True  # whether an answer says what it rests on
        self.twist: Callable[[dict[str, Any]], dict[str, Any]] = lambda env: env

    def __call__(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any] | None:
        at = urlsplit(path)
        if at.path == "/v1/chat/ask" and body is not None:
            return 200, self.twist(self.answer(str(body["question"]), str(body["space_id"])))
        if body is not None or not at.path.startswith("/v1/ontology"):
            return None
        space = parse_qs(at.query).get("space_id", [""])[0]
        self.reads.append(at.path)
        c = self.companies.get(space, Company())
        said = self.as_space or space
        if at.path == "/v1/ontology/confirmed" and "confirmed" in self.ways:
            return 200, self.small(c, said)
        if at.path == "/v1/ontology/review" and "review" in self.ways:
            if not self.steward:
                return 403, {"detail": "steward_grant_required"}
            return 200, {"space_id": said, "waiting": sum(i["status"] == ASKED for i in c.items), "confirmed": sum(i["status"] == OK for i in c.items), "items": c.items, "tables_without_object": [], "actions": False}
        if at.path == "/v1/ontology" and "names" in self.ways:
            seen = [i for i in c.items if i["status"] != NO]
            rel = {i["title"]: "bronze.main_" + i["title"].lower().replace(" ", "_") for i in seen if i["kind"] == "object"}
            return 200, {
                "ok": bool(seen), "section": "summary", "space_id": said, "source": "store" if seen else "none", "reason": "" if seen else "empty_store", "hint": "", "counts": {}, "action_types": [], "functions": [], "nodes": [], "edges": [],
                "object_types": [{"id": r, "description": "", "primary_key": "id", "properties": [], "property_count": 0, "sensitive_count": 0, "metric_ids": []} for r in rel.values()],
                "link_types": [{"id": i["item_id"], "from_object": rel.get(i["from"], ""), "from_property": i["on"], "to_object": rel.get(i["to"], ""), "to_property": i["on"], "cardinality": ""} for i in seen if i["kind"] == "link"],
                "metrics": [{"id": i["title"].replace(" ", "_"), "kind": "measure", "synonyms": [], "result_columns": [], "params": [], "object_types": [], "sql": ""} for i in seen if i["kind"] == "measure"],
            }  # fmt: skip
        return 404, {"detail": f"unknown ontology section: {at.path.rsplit('/', 1)[-1]}"}

    @staticmethod
    def small(c: Company, space: str) -> dict[str, Any]:
        """The list DMS does not have yet, in the shape asked for in docs/COMPANY_APP_8.md."""
        ids = {i["title"]: i["item_id"] for i in c.items if i["kind"] == "object" and i["status"] == OK}
        ok = [i for i in c.items if i["status"] == OK]
        return {
            "space_id": space, "as_of": now(),
            "things": [{"id": i["item_id"], "name": i["title"], "says": i["says"], "key": i["key"], "rows": len(c.rows[i["item_id"]]), "fields": [{"name": k, "type": "text"} for k in c.rows[i["item_id"]][0]], "usable": "not_used" not in i, "why": i.get("not_used", "")} for i in ok if i["kind"] == "object"],
            "links": [{"id": i["item_id"], "name": i["title"], "from": ids.get(i["from"], ""), "to": ids.get(i["to"], ""), "on": i["on"], "usable": "not_used" not in i, "why": i.get("not_used", "")} for i in ok if i["kind"] == "link"],
            "figures": [{"id": i["item_id"], "name": i["title"], "says": i["says"], "counted_on": ids.get(i["counted_on"], ""), "unit": i["unit"], "formula": i["formula"], "as_of": i["as_of"], "now": i["example"].removeprefix("Right now this is ").rstrip("."), "usable": "not_used" not in i, "why": i.get("not_used", "")} for i in ok if i["kind"] == "measure"],
        }  # fmt: skip

    def answer(self, question: str, space: str) -> dict[str, Any]:
        """Like DMS with a model that reads our own sentences: a list of a confirmed thing, a figure, or why not."""
        self.asked.append((space, question))
        c = self.companies.get(space, Company())
        no = {"text": f'"{question}" is not a confirmed thing here, so I did not answer.', "badge": "ABSTAIN", "abstained": True, "abstain_reason": "no_declared_object", "rows": [], "space_id": space, "ontology_used": None, "as_of": now()}
        rows: list[dict[str, Any]]
        if m := re.fullmatch(r"List every (.+?) and show its details(?: beside its (.+?))?(?:, only (.+))?\.", question):
            row, other = c.titled("object", m[1]), c.titled("object", m[2] or "")
            if row is None or (m[2] and other is None):
                return no
            rows = [{**r, **({f"{m[2].lower()}_name": f"{m[2]} {n % 3 + 1}"} if other else {})} for n, r in enumerate(c.rows[row["item_id"]])]
            used = {"objects": [{"title": x["title"]} for x in (row, other) if x], "links": [], "measures": []}
        elif m := re.fullmatch(r"(.+?)(?: for each (.+?))?(?:, only (.+))?\?", question):
            fig, by = c.titled("measure", m[1]), c.titled("object", m[2] or "")
            if fig is None or (m[2] and by is None):
                return no
            column = fig["title"].replace(" ", "_")
            rows = [{"name": r["name"], column: (n * 37) % 100 + 5} for n, r in enumerate(c.rows[by["item_id"]])] if by else [{column: 7738}]
            used = {"objects": [{"title": x} for x in dict.fromkeys([fig["counted_on"], *([by["title"]] if by else [])])], "links": [], "measures": [{"title": fig["title"], "description": "", "formula": fig["formula"], "counted_on": fig["counted_on"], "latest": ""}]}
        else:
            return no
        if m[3] == "nothing":
            return {**no, "text": "I looked and found nothing that matches.", "abstain_reason": "empty_result"}
        return {"text": f"Here they are.\n\nUsed: {m[1]}.", "badge": "AI_SQL_RAN", "abstained": False, "abstain_reason": None, "rows": rows, "space_id": space, "as_of": now(), "demo_fallback_used": False, "result": {"row_count": len(rows)}, **({"ontology_used": used} if self.used else {})}
