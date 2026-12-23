"""Names for the one search from the parts that did not have a place in it: tables, the warehouse, flows, apps, films, skills and helpers.

Only names and one line about the thing go in, never what is inside: these are here so that ``@``, a name in a text and "what links
here" find them. Each part has a mark that is cheap to read and changes when something did; only then its names are read, and
only what is different goes into the index. Whose it is goes in with it, and ``links.visible`` is asked again before it is shown.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from CortexOS.crew import (
    apps,
    bots,
    companies,
    film,
    find_index,
    flow_make,
    links,
    skills_store,
    stock,
    tables_store,
)
from CortexOS.crew.netie_brain import BrainError
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.store import CrewStore

BATCH = 500
Item = dict[str, Any]
#: (a mark of how things stand, a function that reads them all). None while the part belongs to another company, or is not there
Look = Callable[[], tuple[str, Callable[[], Iterable[Item]]] | None]


def _say(*parts: Any) -> str:
    return "|".join(str(p) for p in parts)


def _here(root: Path, folder: Path) -> bool:
    return Path(root) == Path(folder)


def _item(kind: str, rid: str, title: str, text: str, where: str, go: str, at: str, owner: str = "", of: Iterable[str] = (), said: Iterable[str] = ()) -> Item:
    return {"kind": kind, "id": rid, "title": title, "text": text, "where": where, "go": go, "at": at, "who_may_see": [owner] if owner else None, "of": list(of), "said": list(said)}


def tables(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        store = tables_store.current()
        if not _here(store.root, folder):
            return None
        row = store.one("SELECT (SELECT COALESCE(MAX(n), 0) FROM groups) AS g, COUNT(*) AS c, COUNT(gone_at) AS away FROM tables")
        return _say(*row) if row else "", lambda: [_item("table", t["id"], t["name"], t["note"], "Tables", f"tables/{t['id']}", t["made_at"]) for t in store.all("SELECT * FROM tables WHERE gone_at IS NULL")]

    return look


def items(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        store = stock.current()
        if not _here(store.root, folder):
            return None
        row = store.one("SELECT COUNT(*) AS c, SUM(version) AS v, COUNT(gone_at) AS away FROM items")
        return _say(store.made_up, *row) if row else "", lambda: [_item("item", i["id"], i["name"], "\n".join(filter(None, (i["code"], i["scan"], i["supplier"]))), "Warehouse", f"stock/items/{i['id']}", "1970-01-01T00:00:00+00:00") for i in store.all("SELECT * FROM items WHERE gone_at IS NULL")]

    return look


def orders(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        store = stock.current()
        if not _here(store.root, folder):
            return None
        row = store.one("SELECT COUNT(*) AS c, SUM(version) AS v, COUNT(closed_at) AS closed FROM orders")

        def read() -> list[Item]:
            lines: dict[str, list[str]] = {}
            for x in store.all("SELECT order_id, item FROM lines"):
                lines.setdefault(x["order_id"], []).append(f"items/{x['item']}")
            return [
                _item("order", o["id"], f"Order {o['n']}, {o['party']}", o["note"], "Warehouse, to a customer" if o["way"] == "out" else "Warehouse, from a supplier", f"thing/orders/{o['id']}", o["at"],
                      of=[r for r in (f"accounts/{o['account']}" if o["account"] else "", f"deals/{o['deal']}" if o["deal"] else "") if r], said=lines.get(o["id"], ()))
                for o in store.all("SELECT * FROM orders")
            ]  # fmt: skip

        return _say(store.made_up, *row) if row else "", read

    return look


def _names_in(value: Any) -> Iterable[str]:
    """Which things a flow reads: a table by its id. Nothing else in a step is one of our ids."""
    for v in value.values() if isinstance(value, Mapping) else value if isinstance(value, list) else ():
        if isinstance(v, str):
            yield v
        else:
            yield from _names_in(v)


def flows(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        try:
            store = flow_make.current()
        except BrainError:
            return None
        if not _here(store.root, folder):
            return None
        with store.db() as db:
            row = db.execute("SELECT COUNT(*), MAX(changed_at), SUM(tick), SUM(kept), COUNT(gone_at) FROM flows").fetchone()

        def read() -> list[Item]:
            with store.db() as db:
                rows = db.execute("SELECT f.*, v.body FROM flows f JOIN versions v ON v.flow_id = f.id AND v.n = f.version WHERE f.gone_at IS NULL").fetchall()
            known = {t["id"] for t in tables_store.current().all("SELECT id FROM tables")}
            out = []
            for r in rows:
                body = json.loads(r["body"])
                used = [f"tables/{t}" for t in dict.fromkeys(_names_in([s.get("with") for s in body["steps"]])) if t in known]
                out.append(_item("flow", r["id"], body["name"], r["say"], "Flows", f"flows/{r['id']}", r["changed_at"], "" if r["kept"] else r["owner"], said=used))
            return out

        return _say(*row), read

    return look


def pages(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        store = apps.current()
        if not _here(store.folder, folder):
            return None
        row = store._one("SELECT COUNT(*), MAX(changed_at), SUM(step), COUNT(gone_at), COUNT(live), SUM(audience = ?) FROM apps", (apps.COMPANY,))
        return _say(*row), lambda: [_item("app", r["id"], r["title"], "", "Apps", f"apps/{r['id']}", r["changed_at"], "" if r["audience"] == apps.COMPANY else r["owner"]) for r in store._all("SELECT * FROM apps WHERE gone_at IS NULL")]

    return look


def films(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        store = film.current()
        if store.service.root.parent != Path(folder):
            return None
        with store.db() as db:
            row = db.execute("SELECT COUNT(*), MAX(changed_at), SUM(version), SUM(private_to = '') FROM films").fetchone()

        def read() -> list[Item]:
            with store.db() as db:
                return [_item("film", r["id"], r["title"], "", "Films", f"films/{r['id']}", r["changed_at"], r["private_to"]) for r in db.execute("SELECT * FROM films")]

        return _say(*row), read

    return look


def skills(folder: Path) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        try:
            store = skills_store.current()
        except skills_store.SkillError:
            return None
        if not _here(store.folder, folder):
            return None
        row = store.rows("SELECT COUNT(*) AS c, SUM(version) AS v, COUNT(gone_at) AS away, SUM(owner = '') AS all_ FROM skills")[0]

        def read() -> list[Item]:
            out = []
            for r in store.rows("SELECT * FROM skills WHERE gone_at IS NULL"):
                parts = json.loads(r["parts"])
                out.append(_item("skill", r["id"], parts["title"], parts.get("what") or "", "Skills", f"skills/{r['id']}", r["changed_at"], r["owner"]))
            return out

        return _say(*row.values()), read

    return look


def helpers(folder: Path, store: CrewStore) -> Look:
    def look() -> tuple[str, Callable[[], Iterable[Item]]] | None:
        crew = links._crew
        if crew is None or not _here(companies.folder(crew.settings.data_dir, companies.current()), folder):
            return None
        rows = bots.BotStore(store).bots()
        # Newest first is how they come; that order changes with every message and says nothing about a name.
        mark = hashlib.sha256(json.dumps(sorted((b["id"], b["name"], b["job"]) for b in rows)).encode()).hexdigest()[:20]
        return mark, lambda: [_item("helper", b["id"], b["name"], b["job"], "Helpers", f"messages/{b['id']}", "1970-01-01T00:00:00+00:00") for b in rows]

    return look


def source(index: find_index.FindIndex, kind: str, look: Look) -> find_index.Source:
    def read(cursor: str) -> find_index.Batch:
        try:
            got = look()
        except OutputError:
            got = None
        if got is None or got[0] == cursor:
            return [], [], cursor, False
        mark, every = got
        had = {r["id"]: (r["title"], r["body"], r["at"], r["who"], r["place"], r["named"] or "") for r in index.rows(
            "SELECT i.id, i.title, i.body, i.at, i.place, m.who, (SELECT GROUP_CONCAT(ref, ' ') FROM (SELECT ref FROM named d WHERE d.n = i.n ORDER BY ref)) AS named FROM may m JOIN items i ON i.n = m.n WHERE m.kind = ?", (kind,)
        )}  # fmt: skip
        want = {i["id"]: i for i in every()}
        fresh = [i for rid, i in want.items() if had.get(rid) != (i["title"], i["text"], i["at"], f"|{i['who_may_see'][0]}|" if i["who_may_see"] else "", i["where"], " ".join(sorted({*i["of"], *i["said"]})))]
        gone = [(kind, rid) for rid in had if rid not in want]
        more = len(fresh) > BATCH
        return fresh[:BATCH], gone, cursor if more else mark, more

    return read


def connect(index: find_index.FindIndex, folder: Path, store: CrewStore | None) -> None:
    """For the index of one company. While another company is open, its parts are not the ones to ask, and nothing is read."""
    looks: list[tuple[str, Look]] = [("table", tables(folder)), ("item", items(folder)), ("order", orders(folder)), ("flow", flows(folder)), ("app", pages(folder)), ("film", films(folder)), ("skill", skills(folder))]
    if store is not None:
        looks.append(("helper", helpers(folder, store)))
    index.check("mail", lambda hit, person: links.visible(f"mail/{hit['id']}", person))  # a letter that was taken away a moment ago is not found either
    for kind, look in looks:
        ref = links.REF_KIND[kind]
        index.follow("names:" + kind, source(index, kind, look), kind, lambda hit, person, ref=ref: links.visible(f"{ref}/{hit['id']}", person))
