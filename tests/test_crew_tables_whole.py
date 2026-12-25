"""Tables and automations against somebody who means harm, and beside others: what an attack on the whole app found."""

from __future__ import annotations

import json
import random
import threading
import time
from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import (
    company,
    day,
    netie_loop,
    signin,
    tables_files,
    tables_routes,
    tables_store,
    when,
)
from CortexOS.crew.mail_store import MailStore
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.tables_store import Sheets, Store, TableError
from tests.crew_whole import Whole
from tests.test_crew_tables import AINA, ME, T, store  # noqa: F401

LONG = "if([In] > 0, " + " + ".join(["[In] - [Out]"] * 30) + ", 0)"
SECRET = "Zx9!kLm2pQ"


# -- in the whole app, with people signed in


class People:
    """Olga owns it, Ben is a member, Vera may only read. Two mails came in before anybody looked."""

    def __init__(self, folder: Path, patch: pytest.MonkeyPatch) -> None:
        self.app = Whole(folder, patch, signed=True, CREW_ROUTINES="1")
        self.olga = self.app.owner()
        self.ben, self.vera = self.app.join(self.olga, "Ben"), self.app.join(self.olga, "Vera", "viewer")
        assert self.olga.patch(f"/crew/signin/people/{self.id_of('Vera')}", json={"money": True}).status_code == 200
        self.box = MailStore(tables_store.current().root)
        with self.box.change() as db:
            db.execute("INSERT INTO accounts (id, kind, address, made_at) VALUES (1, 'files', 'us@example.com', '2026')")
        patch.setattr(when.When, "_mail", staticmethod(lambda: self.box))
        self.north = company.default_store().create("accounts", {"name": "North Foods"}, "test")["id"]
        self.table = self.ben.post("/crew/tables", json={"name": "Stock"}).json()["table"]
        self.name = tables_store.current().columns(self.table)[0]["id"]

    def mail(self, n: int) -> None:
        with self.box.change() as db:
            db.execute("INSERT INTO threads (id, account_id, kind, sure, last_in, count, account) VALUES (?, 1, 'reply', 1, ?, 1, ?)", (n, n, self.north))
            db.execute(
                "INSERT INTO messages (id, account_id, thread_id, same, mid, subject, from_name, from_addr, reply_to, to_people, cc_people, at, mine, seen, text, new, html, bulk, auto, files, problems, raw, whole, size, look)"
                " VALUES (?, 1, ?, ?, ?, 'Zebra salary talk', 'Quentin', 'q@example.com', '', '[]', '[]', ?, 0, 0, '', '', 0, 0, 0, '[]', '[]', '', 1, 0, '')",
                (n, n, str(n), str(n), datetime.now(timezone.utc).isoformat()),
            )

    def make(self, who: Any, w: dict[str, Any], *dos: dict[str, Any], on: bool = True) -> Any:
        got = who.post("/crew/when", json={"name": "Rule", "when": w, "do": list(dos)})
        if got.status_code == 201 and on:
            assert who.post(f"/crew/when/{got.json()['id']}/switch", json={"on": True}).status_code == 200
        return got

    def added(self, text: str = "New: {Name}") -> dict[str, Any]:
        """Ben's automation: a row is added, so add a task."""
        return self.make(self.ben, {"kind": "added", "table": self.table}, {"kind": "task", "text": text}).json()

    def row(self, name: str) -> None:
        assert self.olga.post(f"/crew/tables/{self.table}/edit", json={"adds": [{"set": {self.name: name}}]}).status_code == 200

    def tasks(self) -> list[dict[str, Any]]:
        return self.olga.get("/crew/company/tasks").json()["items"]

    def id_of(self, name: str) -> str:
        return next(p["id"] for p in signin.SigninStore(self.app.folder).people() if p["name"] == name)

    def role(self, name: str, role: str) -> None:
        assert self.olga.patch(f"/crew/signin/people/{self.id_of(name)}", json={"role": role, "money": True}).status_code == 200  # a viewer starts without money (test_crew_trust)


@pytest.fixture()
def people(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[People]:
    made = People(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.box.close()
        made.app.close()


MAIL = {"kind": "mail", "mail": "reply"}


def test_nothing_of_a_mail_reaches_somebody_who_may_not_open_mail(people: People) -> None:
    p = people
    assert p.vera.get("/crew/mail/threads").status_code == 403
    made = p.make(p.ben, MAIL, {"kind": "tell", "person": "Ben", "text": "{From}: {Subject}"}, {"kind": "task", "text": "Answer the new mail"}, {"kind": "draft", "purpose": "follow_up"}).json()
    p.mail(1)
    for _ in range(2):
        netie_loop.tick()
    assert [n["text"] for n in p.ben.get("/crew/when/notes").json()["notes"]] == ["Quentin: Zebra salary talk"]
    assert [f["title"] for f in p.ben.get(f"/crew/when/{made['id']}").json()["fires"]] == ["Zebra salary talk"]
    [task] = p.tasks()
    assert task["title"] == "Answer the new mail" and not task["account_id"], "a task is seen by everybody, so it does not say which customer wrote"
    for path in ("when", f"when/{made['id']}", "when/notes", "when/options", "company/tasks", "netie/cards", "activity", f"tables/{p.table}"):
        got = p.vera.get(f"/crew/{path}")
        assert not [w for w in ("Quentin", "Zebra", "q@example.com") if w in got.text], path
    seen = p.vera.get(f"/crew/when/{made['id']}").json()
    assert seen["closed"] and seen["fires"] == [] and not seen["times"] and seen["last_at"] is None
    assert not [c for c in p.vera.get("/crew/netie/cards").json()["cards"] if c["kind"] == "when"], "the draft is for the one who asked"
    with pytest.raises(TableError, match="open Mail"):
        when.current().would({"when": MAIL, "do": [{"kind": "tell", "person": "Ben", "text": "{Subject}"}]})
    assert p.vera.post("/crew/when/would", json={"when": MAIL, "do": [{"kind": "tell", "person": "Ben", "text": "{Subject}"}]}).status_code == 403


def test_a_mail_is_only_told_to_people_who_may_open_it_now(people: People) -> None:
    p = people
    for step, says in (({"kind": "tell", "person": "Vera", "text": "A mail came"}, "Vera cannot open Mail"), ({"kind": "ask", "person": "Vera", "text": "{Subject}?"}, "Vera cannot open Mail"), ({"kind": "task", "text": "{From}: {Subject}"}, "Everybody here sees tasks")):
        got = p.make(p.ben, MAIL, step)
        assert got.status_code == 422 and says in got.text
    p.make(p.olga, MAIL, {"kind": "tell", "person": "Ben", "text": "{From}: {Subject}"})
    p.mail(1)
    netie_loop.tick()
    assert len(p.ben.get("/crew/when/notes").json()["notes"]) == 1
    p.role("Ben", "viewer")
    assert p.ben.get("/crew/when/notes").json()["notes"] == [], "what was told before goes too"
    p.mail(2)
    netie_loop.tick()
    assert p.ben.get("/crew/when/notes").json()["notes"] == [] and not when.current().store.all("SELECT 1 FROM notes WHERE id > 1")


@pytest.mark.parametrize("how", ["viewer", "removed"])
def test_an_automation_ends_with_the_rights_of_who_turned_it_on(people: People, how: str) -> None:
    p = people
    made = p.added()
    p.row("first")
    netie_loop.tick()
    assert [t["title"] for t in p.tasks()] == ["New: first"]
    p.row("second")
    if how == "viewer":
        p.role("Ben", "viewer")
    else:
        assert p.olga.delete(f"/crew/signin/people/{p.id_of('Ben')}").status_code == 200
        p.app.join(p.olga, "Ben")  # another Ben is not this Ben
    for _ in range(3):
        netie_loop.tick()
    assert [t["title"] for t in p.tasks()] == ["New: first"], "nothing more in Ben's name"
    now = p.olga.get(f"/crew/when/{made['id']}").json()
    assert not now["on"] and "Ben turned it on and" in now["stopped"] and now["held"] == 0, "it does not even look any more"
    [note] = p.olga.get("/crew/when/notes").json()["notes"]
    assert note["kind"] == "stop" and "You can take it over" in note["text"], "said once"
    assert p.olga.post(f"/crew/when/{made['id']}/switch", json={"on": True}).json()["on_by"] == "Olga Owner"
    p.row("third")
    netie_loop.tick()
    assert "New: third" in [t["title"] for t in p.tasks()] and p.olga.get(f"/crew/when/{made['id']}").json()["on"]


@pytest.mark.parametrize("on", [True, False])
def test_what_waited_is_held_for_the_one_who_takes_over(people: People, on: bool) -> None:
    p = people
    made = p.added()
    p.row("late")
    when.current().notice()  # seen, and cut off before it was done
    if not on:
        assert p.olga.post(f"/crew/when/{made['id']}/switch", json={"on": False}).status_code == 200
    p.role("Ben", "viewer")
    netie_loop.tick()
    assert p.tasks() == [] and p.olga.get(f"/crew/when/{made['id']}").json()["held"] == 1
    assert p.olga.post(f"/crew/when/{made['id']}/go-on", json={"do": True}).status_code == 200
    netie_loop.tick()
    assert [t["title"] for t in p.tasks()] == ["New: late"]


def test_passwords_are_covered_wherever_somebody_writes(people: People) -> None:
    p, pw = people, f"password: {SECRET}"
    t = p.ben.post("/crew/tables", json={"name": f"Wifi {pw}"}).json()["table"]
    assert p.ben.patch(f"/crew/tables/{t}", json={"note": f"The {pw}"}).status_code == 200
    kind = p.ben.post(f"/crew/tables/{t}/columns", json={"name": "Kind", "type": "choice", "options": [pw, "Fine"]}).json()["column"]
    many = p.ben.post(f"/crew/tables/{t}/columns", json={"name": "Doors", "type": "many", "options": []}).json()["column"]
    assert p.ben.post(f"/crew/tables/{t}/columns", json={"name": f"Col {pw}", "type": "text"}).status_code == 201
    first = tables_store.current().columns(t)[0]["id"]
    got = p.ben.post(f"/crew/tables/{t}/edit", json={"adds": [{"set": {first: "a", kind: f"New {pw}", many: [f"Old {pw}"]}}]}).json()
    assert not got["problems"] and got["now"]["rows"][0]["c"][many], "the choice is made and picked, with its name covered"
    assert p.ben.post(f"/crew/tables/{t}/views", json={"name": pw, "kind": "grid", "filter": [{"col": first, "op": "is", "value": pw}]}).status_code == 201
    made = p.ben.post("/crew/when", json={"name": pw, "when": {"kind": "added", "table": t}, "do": [{"kind": "task", "text": f"Use {pw}"}, {"kind": "tell", "person": "Ben", "text": pw}]})
    assert made.status_code == 201
    tables_store.current().suggest(t, f"The {pw} is new", [{"set": {"Name": "b"}}], "helper:Netie")
    look = p.ben.post("/crew/tables/look?filename=x.csv", content=("Shop,Door\n" + "\n".join(f"s{n},{pw if n % 2 else 'open'}" for n in range(8))).encode()).json()
    columns = look["sheets"][0]["columns"]
    assert columns[1]["type"] == "choice"
    assert p.ben.post("/crew/tables/bring", json={"look": look["look"], "columns": columns, "name": "Doors"}).status_code == 201
    for table in tables_store.current().listing():
        body = p.ben.get(f"/crew/tables/{table['id']}").text
        assert SECRET not in body, body[max(0, body.find(SECRET) - 90) :][:200]
    assert SECRET not in made.text + p.ben.get("/crew/tables").text + p.ben.get("/crew/when").text
    kept = tables_store.current()
    for name in ("tables", "cols", "views", "rows", "changes", "suggestions", "whens"):
        assert not [r for r in kept.all(f"SELECT * FROM {name}") if SECRET in " ".join(map(str, tuple(r)))], name


# -- one formula is one column's trouble


def _two(store: Store) -> T:  # noqa: F811
    t = T(store, "Flow", [{"name": "Name", "type": "text"}, {"name": "In", "type": "number"}, {"name": "Out", "type": "number"}])
    t.add(Name="a", In="5", Out="2")
    return t


@pytest.fixture()
def site(store: Store, monkeypatch: pytest.MonkeyPatch) -> TestClient:  # noqa: F811
    app = FastAPI()
    app.include_router(tables_routes.build_tables_router(SimpleNamespace(settings=SimpleNamespace(data_dir=store.root))))
    monkeypatch.setattr(tables_routes, "person", lambda: Person("p1", "Aina", "owner"))
    return TestClient(app)


def test_a_long_formula_is_tried_kept_opened_and_exported_the_same(store: Store, site: Any) -> None:  # noqa: F811
    t = _two(store)
    assert len(LONG) < 1000
    said = site.post(f"/crew/tables/{t.id}/try", json={"formula": LONG}).json()
    assert said["ok"] and said["sample"][0]["value"] == "90"
    got = site.post(f"/crew/tables/{t.id}/columns", json={"name": "Net", "type": "formula", "formula": LONG})
    assert got.status_code == 201
    assert len(store.columns(t.id)[-1]["formula"]) > 1000 and got.json()["now"]["rows"][0]["c"][got.json()["column"]] == {"n": "90"}
    assert site.get(f"/crew/tables/{t.id}").status_code == 200 and "90" in site.post(f"/crew/tables/{t.id}/export", json={"format": "csv"}).text
    column = store.columns(t.id)[-1]["id"]
    for old, new in (("In", "In" * 25), ("Out", "Out" * 18)):  # with longer names it could not be typed again, and is still the same formula
        store.change_column(t.id, t.cols[old], {"name": new}, ME)
    shown = site.get(f"/crew/tables/{t.id}").json()["meta"]["columns"][-1]["formula"]
    assert len(shown) > 1000
    renamed = site.patch(f"/crew/tables/{t.id}/columns/{column}", json={"name": "Left", "type": "formula", "formula": shown})
    assert renamed.status_code == 200, renamed.text
    assert store.columns(t.id)[-1]["name"] == "Left"
    before = len(store.columns(t.id))
    assert site.post(f"/crew/tables/{t.id}/columns", json={"name": "Bad", "type": "formula", "formula": "1" + " + 1" * 300}).status_code == 422
    assert len(store.columns(t.id)) == before


def test_a_kept_formula_that_cannot_be_read_says_so_in_its_own_cells(store: Store, site: Any) -> None:  # noqa: F811
    t = _two(store)
    t.formula("Net", "[In] - [Out]")
    t.formula("Twice", "[Net] * 2")
    body = {k: v for k, v in store.columns(t.id)[3].items() if k != "id"}
    for broken in ("[#", "1 +", "[Name] + 1", "nonsense(1)", None):
        store._db.execute("UPDATE cols SET body = ? WHERE id = ?", (json.dumps({**body, "formula": broken}), t.cols["Net"]))
        store.sheets.forget()
        got = site.get(f"/crew/tables/{t.id}")
        assert got.status_code == 200
        cells = got.json()["rows"][0]["c"]
        assert "cannot be read" in cells[t.cols["Net"]]["e"] and cells[t.cols["In"]] == "5" and "e" in cells[t.cols["Twice"]]
        assert site.post(f"/crew/tables/{t.id}/export", json={"format": "xlsx"}).status_code == 200
        row = got.json()["rows"][0]["i"]
        assert site.post(f"/crew/tables/{t.id}/edit", json={"changes": [{"row": row, "set": {t.cols["Name"]: "b"}, "was": {t.cols["Name"]: store.sheets.rows(t.id)[row]["cells"][t.cols["Name"]]}}]}).status_code == 200
    store.change_column(t.id, t.cols["Net"], {"formula": "[In] - [Out]"}, ME)
    assert t.cell(row, "Twice") == {"n": "6"}, "written again, it works again"


# -- counting beside others


def _linked(store: Store, rows: int, links: int) -> tuple[str, str, list[str]]:  # noqa: F811
    parts = store.new("Parts", ME, [{"name": "Name", "type": "text"}, {"name": "P", "type": "number"}], rows=[{"Name": f"p{n}", "P": str(n % 97)} for n in range(rows)])
    ids = [r["id"] for r in store.all("SELECT id FROM rows WHERE table_id = ? ORDER BY place", (parts,))]
    rng = random.Random(5)
    big = store.new("Big", ME, [{"name": "Name", "type": "text"}, {"name": "L", "type": "link", "to": parts}], rows=[{"Name": f"b{n}", "L": rng.sample(ids, links)} for n in range(rows)])
    return parts, big, ids


def test_after_one_cell_only_the_rows_that_read_it_are_counted(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    parts, big, ids = _linked(store, 300, 10)
    column = store.columns(parts)[1]["id"]
    for n in range(3):
        store.add_column(big, {"name": f"S{n}", "type": "formula", "formula": f"sum([L].[P]) + {n}"}, ME)
    page = store.sheets.delta(big)
    counted: list[str] = []
    was = Sheets.shown
    monkeypatch.setattr(Sheets, "shown", lambda self, table, row: counted.append(row) or was(self, table, row))
    store.edit(parts, ME, changes=[{"row": ids[7], "set": {column: "1000"}, "was": {column: "7"}}])
    now = store.sheets.delta(big, page["tick"], page["epoch"])
    link = store.columns(big)[1]["id"]
    want = {r["i"] for r in page["rows"] if ids[7] in r["c"][link]}
    assert {r["i"] for r in now["rows"]} == set(counted) == want and 0 < len(want) < 60 and len(counted) == len(want)
    old = {r["i"]: r["c"] for r in page["rows"]}
    s0 = store.columns(big)[2]["id"]
    assert all(int(r["c"][s0]["n"]) - int(old[r["i"]][s0]["n"]) == 993 for r in now["rows"])


def test_a_table_with_very_much_to_count_does_not_hold_up_another(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """5,000 rows with 200 links each and 18 formulas over them. One of these took 16 seconds before."""
    monkeypatch.setattr(store, "told", lambda *a, **k: None)
    _, big, _ = _linked(store, 5000, 200)
    small = store.new("Small", ME, rows=[{"Name": "a"}])
    for n in range(18):
        store.add_column(big, {"name": f"S{n}", "type": "formula", "formula": f"{('sum', 'max', 'average')[n % 3]}([L].[P]) + {n}"}, ME)
    store.sheets.rows(big)
    waits, done = [], threading.Event()

    def other() -> None:
        while not done.is_set():
            at = time.monotonic()
            store.sheets.delta(small)
            store.listing()
            waits.append(time.monotonic() - at)
            time.sleep(0.01)

    beside = threading.Thread(target=other)
    beside.start()
    at = time.monotonic()
    got = store.sheets.delta(big)
    took = time.monotonic() - at
    done.set()
    beside.join()
    assert len(got["rows"]) == 5000 and took < 40
    assert len(waits) >= 5 and max(waits) < took / 2 + 0.3, (took, max(waits))


def test_too_much_for_one_table_is_said_in_plain_words(store: Store, site: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    parts, big, ids = _linked(store, 50, 10)
    for name, text in (("One", "sum([L].[P])"), ("Two", "[One] + 1")):
        store.add_column(big, {"name": name, "type": "formula", "formula": text}, ME)
    monkeypatch.setattr(tables_store, "MOST_WORK", 50 * tables_store.A_STEP * 6 + 500)
    store.sheets.forget()
    cells = store.sheets.delta(big)["rows"][0]["c"]
    one, two = (c["id"] for c in store.columns(big)[2:])
    assert "n" in cells[one] and "n" in cells[two]
    for path, body in (("try", {"formula": "max([L].[P]) + min([L].[P]) + 5 * 5"}), ("columns", {"name": "Three", "type": "formula", "formula": "max([L].[P]) + min([L].[P]) + 5 * 5"})):
        got = site.post(f"/crew/tables/{big}/{path}", json=body)
        assert "too much to count" in got.text and (path == "try" or got.status_code == 422)
    monkeypatch.setattr(tables_store, "MOST_WORK", 1000)
    store.edit(big, ME, adds=[{"set": {store.columns(big)[1]["id"]: ids[:3]}}])
    cells = store.sheets.delta(big)["rows"][0]["c"]
    assert cells[one] == cells[two] == {"e": tables_store.TOO_MUCH}
    assert store.sheets.delta(parts)["rows"][0]["c"], "the other table is as it was"


@pytest.mark.parametrize("seed", range(8))
def test_what_is_kept_is_always_what_a_fresh_count_gives(store: Store, seed: int) -> None:  # noqa: F811
    """Random changes in three tables that read each other. A page that gets only the changes ends with the same cells."""
    rng = random.Random(seed)
    a = T(store, "A", [{"name": "N", "type": "text"}, {"name": "X", "type": "number"}, {"name": "D", "type": "date"}])
    store.add_column(a.id, {"name": "Up", "type": "link", "to": a.id}, ME)
    b = T(store, "B", [{"name": "N", "type": "text"}, {"name": "L", "type": "link", "to": a.id}, {"name": "Y", "type": "number"}])
    c = T(store, "C", [{"name": "N", "type": "text"}, {"name": "To", "type": "link", "to": b.id}])
    for t, name, text in (
        (a, "Tot", "sum([B].[Y]) + [X]"), (a, "Deep", "if([X] > 5, sum([Up].[Tot]), 0)"), (b, "V", "sum([L].[Tot])"), (a, "Names", "max([B].[N])"), (b, "Day", "min([L].[D])"), (b, "Said", "[L] & [N]"), (b, "Many", "count([C])"),
        (c, "All", "sum([To].[V])"), (c, "Far", "max([To].[L])"), (c, "Avg", "average([To].[Y])"),
    ):  # fmt: skip
        t.formula(name, text)
    rows: dict[str, list[str]] = {t.id: [] for t in (a, b, c)}
    pages: dict[str, dict[str, Any]] = {}
    for step in range(70):
        t, op = rng.choice((a, b, c)), rng.random()

        def some(column: dict[str, Any]) -> Any:
            pool = rows.get(column.get("to", ""), [])
            return {"text": rng.choice("abc"), "number": str(rng.randint(0, 30) / 4), "date": f"2026-12-{rng.randint(1, 28):02d}", "link": rng.sample(pool, min(len(pool), rng.randint(0, 3)))}[column["type"]] if rng.random() > 0.15 else None

        plain = [x for x in store.columns(t.id) if x["type"] != "formula"]
        if op < 0.35 or not rows[t.id]:
            rows[t.id].append(store.edit(t.id, ME, adds=[{"key": "k", "set": {x["id"]: some(x) for x in plain}}])["made"]["k"])
        elif op < 0.8:
            column, row = rng.choice(plain), rng.choice(rows[t.id])
            store.edit(t.id, ME, changes=[{"row": row, "set": {column["id"]: some(column)}}], sure=True)
        elif op < 0.93:
            try:
                store.away(t.id, [rng.choice(rows[t.id])], ME, back=op > 0.88)
            except TableError:
                pass
        else:
            column = rng.choice(store.columns(t.id)[1:])
            store.drop_column(t.id, column["id"], ME)
            store.sheets.delta(t.id)
            store.drop_column(t.id, column["id"], ME, back=True)
        see = rng.choice((a, b, c)).id
        page = pages.setdefault(see, {"tick": -1, "epoch": "", "rows": {}})
        got = store.sheets.delta(see, page["tick"], page["epoch"])
        page["rows"] = {**({} if got["whole"] else page["rows"]), **{r["i"]: r["c"] for r in got["rows"]}}
        for gone in got.get("gone", ()):
            page["rows"].pop(gone, None)
        page.update(tick=got["tick"], epoch=got["epoch"])
        assert page["rows"] == {r["i"]: r["c"] for r in Sheets(store).delta(see)["rows"]}, (seed, step)


def test_the_name_of_a_row_two_links_away_is_read_again(store: Store) -> None:  # noqa: F811
    a = T(store, "A", [{"name": "N", "type": "text"}])
    b = T(store, "B", [{"name": "N", "type": "text"}, {"name": "L", "type": "link", "to": a.id}])
    c = T(store, "C", [{"name": "N", "type": "text"}, {"name": "To", "type": "link", "to": b.id}])
    c.formula("Far", "max([To].[L])")
    one = a.add(N="old")
    row = c.add(N="c", To=[b.add(N="b", L=[one])])
    store.away(a.id, [one], ME)
    assert "nothing filled in" in c.cell(row, "Far")["w"]
    store.away(a.id, [one], ME, back=True)
    assert c.cell(row, "Far") == {"t": "old"}
    a.set(one, N="new")
    assert c.cell(row, "Far") == {"t": "new"}


def test_a_change_that_is_refused_does_not_count_all_again(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _, big, _ = _linked(store, 60, 5)
    store.add_column(big, {"name": "S", "type": "formula", "formula": "sum([L].[P])"}, ME)
    page = store.sheets.delta(big)
    with pytest.raises(TableError):
        store.add_column(big, {"name": "S", "type": "number"}, ME)
    monkeypatch.setattr(Sheets, "shown", lambda *_: pytest.fail("nothing changed"))
    assert store.sheets.delta(big, page["tick"], page["epoch"])["rows"] == []


# -- the rest


def test_a_change_that_does_not_say_what_it_saw_never_writes_over_somebody(store: Store, site: Any) -> None:  # noqa: F811
    t = T(store, "Vans", [{"name": "Name", "type": "text"}, {"name": "Paid", "type": "yes"}])
    r, c = t.add(Name="Van 1"), t.cols["Name"]
    store.edit(t.id, AINA, changes=[{"row": r, "set": {c: "Aina's"}, "was": {c: "Van 1"}}])
    for body in ({"row": r, "set": {c: "mine"}}, {"row": r, "set": {c: "mine"}, "was": {}}, {"row": r, "set": {c: "mine"}, "was": "x"}):
        got = site.post(f"/crew/tables/{t.id}/edit", json={"changes": [body], "sure": True}).json()
        assert got["clashes"][0]["now"] == "Aina's" and got["clashes"][0]["who"] == AINA and t.cell(r, "Name") == "Aina's"
    got = site.post(f"/crew/tables/{t.id}/edit", json={"changes": [{"row": r, "set": {t.cols["Paid"]: True}}]}).json()
    assert not got["clashes"] and t.cell(r, "Paid") is True, "an empty cell has nobody's words in it"


def test_today_is_the_day_of_the_company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(day, "today", lambda: date(2031, 1, 1))
    made = Store(tmp_path)
    try:
        assert made.today() == date(2031, 1, 1)
        column = {"id": "c1", "name": "Day", "type": "date"}
        assert tables_store.check_rules([{"col": "c1", "op": "on", "value": "today"}], {"c1": column}, "t")[0]["value"] == "2031-01-01"
        assert tables_files._read(column, "today") == "2031-01-01"
    finally:
        made.close()


@pytest.mark.parametrize("text", ["count([L])", "sum([L].[N])", "count([L].[N])"])
def test_a_count_of_links_follows_the_links(store: Store, text: str) -> None:  # noqa: F811
    b = T(store, "B", [{"name": "Name", "type": "text"}, {"name": "N", "type": "number"}])
    ones = [b.add(Name=f"b{i}", N="1") for i in range(3)]
    a = T(store, "A", [{"name": "Name", "type": "text"}, {"name": "L", "type": "link", "to": b.id}])
    a.formula("F", text)
    row = a.add(Name="a", L=ones[:1])
    assert a.cell(row, "F") == {"n": "1"}
    a.set(row, L=ones)
    assert a.cell(row, "F") == {"n": "3"}
    store.away(b.id, ones[:1], ME)
    assert a.cell(row, "F") == {"n": "2"}
    a.set(row, L=[])
    assert a.cell(row, "F").get("n", "0") == "0"


KEPT = {"text": "about ten", "long": "a\nb", "number": "4", "money": "4.00", "date": "2026-12-24", "yes": True, "person": "Aina", "many": ["o-x"], "choice": "o-x", "link": ["r-x"], "file": [{"id": "f1", "name": "a.pdf"}], "nan": "NaN", "odd": "Infinity"}


@pytest.mark.parametrize("kind", ["number", "money", "date", "yes", "text", "choice", "many", "link", "file"])
def test_a_value_of_another_kind_never_stops_the_table(store: Store, kind: str) -> None:  # noqa: F811
    """A row comes back, or a change is undone, after the kind of its column was changed."""
    other = T(store, "Other", [{"name": "Name", "type": "text"}])
    column = {"name": "V", "type": kind, **({"to": other.id} if kind == "link" else {"options": [{"name": "Red"}]} if kind in {"choice", "many"} else {})}
    t = T(store, "Row", [{"name": "Name", "type": "text"}, column])
    t.formula("Twice", "[V] * 2")
    t.formula("Said", '[V] & "x"')
    for n, raw in enumerate(KEPT.values()):
        row = t.add(Name=str(n))
        with store.change() as db:
            db.execute("UPDATE rows SET cells = ?, seq = ? WHERE id = ?", (json.dumps({t.cols["Name"]: str(n), t.cols["V"]: raw}), 10_000 + n, row))
    whole = Sheets(store).delta(t.id)
    assert len(whole["rows"]) == len(KEPT)
    columns = [c for c in store.columns(t.id)]
    fresh = Sheets(store)
    lines = [tables_files._line(fresh, t.id, r["i"], columns) for r in whole["rows"]]
    assert tables_files.to_csv(columns, lines) and tables_files.to_xlsx("Row", columns, lines)
    for r in whole["rows"]:
        value = r["c"].get(t.cols["V"])
        assert value is None or isinstance(value, {"yes": bool, "many": list, "link": list, "file": list}.get(kind, str)), (kind, value)
    if kind == "number":
        said = whole["rows"][0]["c"]
        assert said[t.cols["V"]] == "about ten" and "that is not a number" in said[t.cols["Twice"]]["e"]


def test_a_row_put_away_before_the_kind_was_changed_comes_back(store: Store, site: Any) -> None:  # noqa: F811
    t = T(store, "Row", [{"name": "Name", "type": "text"}, {"name": "Qty", "type": "text"}])
    row = t.add(Name="nail", Qty="about ten")
    store.away(t.id, [row], ME)
    store.change_column(t.id, t.cols["Qty"], {"type": "number"}, ME)
    t.formula("F", "[Qty] * 2")
    store.away(t.id, [row], ME, back=True)
    assert site.get(f"/crew/tables/{t.id}").status_code == 200
    assert site.post(f"/crew/tables/{t.id}/export", json={"format": "csv"}).status_code == 200
    t.set(row, Qty="10")
    assert t.cell(row, "F") == {"n": "20"}


def test_a_password_between_the_quotes_of_a_formula_is_not_kept(store: Store) -> None:  # noqa: F811
    t = T(store, "Row", [{"name": "Name", "type": "text"}])
    with pytest.raises(TableError, match="password"):
        t.formula("F", f'[Name] & if([Name] = "x", "password: {SECRET}", "")')
    assert SECRET not in json.dumps(store.columns(t.id))
    t.formula("F", '[Name] & " password"')


@pytest.mark.parametrize(("kind", "value"), [("yes", True), ("text", "word"), ("number", "0"), ("date", "2026-12-24"), ("choice", "Red"), ("many", ["Red", "Blue"]), ("person", "Aina")])
def test_a_plain_column_is_counted_as_one_cell(store: Store, kind: str, value: Any) -> None:  # noqa: F811
    """Also after a restart, when only the kept formula is there to say what it counts."""
    t = T(store, "Jobs", [{"name": "Name", "type": "text"}, {"name": "V", "type": kind, **({"options": [{"name": "Red"}, {"name": "Blue"}]} if kind in {"choice", "many"} else {})}])
    t.formula("N", "count([V])")
    row, empty = t.add(Name="a"), t.add(Name="b")
    if kind == "many":
        value = [o["id"] for o in store.columns(t.id)[1]["options"]]
    t.set(row, V=value)
    assert t.cell(row, "N") == {"n": "1"} and t.cell(empty, "N") == {"n": "0"}
    fresh = {r["i"]: r["c"] for r in Sheets(store).delta(t.id)["rows"]}
    assert fresh[row][t.cols["N"]] == {"n": "1"} and fresh[empty][t.cols["N"]] == {"n": "0"}
    t.set(row, V=False if kind == "yes" else None)
    assert t.cell(row, "N") == {"n": "0"}


def test_ticks_of_linked_rows_are_counted(store: Store) -> None:  # noqa: F811
    b = T(store, "B", [{"name": "Name", "type": "text"}, {"name": "Done", "type": "yes"}])
    ones = [b.add(Name="1", Done=True), b.add(Name="2")]
    a = T(store, "A", [{"name": "Name", "type": "text"}, {"name": "L", "type": "link", "to": b.id}])
    a.formula("F", "count([L].[Done])")
    row = a.add(Name="a", L=ones)
    assert a.cell(row, "F") == {"n": "1"}
    b.set(ones[1], Done=True)
    assert a.cell(row, "F") == {"n": "2"}
    b.set(ones[0], Done=False)
    b.set(ones[1], Done=False)
    assert a.cell(row, "F") == {"n": "0"}


def test_a_column_of_links_that_becomes_text_is_counted_as_text(store: Store) -> None:  # noqa: F811
    b = T(store, "B", [{"name": "Name", "type": "text"}])
    a = T(store, "A", [{"name": "Name", "type": "text"}, {"name": "L", "type": "link", "to": b.id}])
    a.formula("F", "count([L])")
    row = a.add(Name="a", L=[b.add(Name="1"), b.add(Name="2")])
    assert a.cell(row, "F") == {"n": "2"}
    store.change_column(a.id, a.cols["L"], {"type": "text"}, ME)
    assert a.cell(row, "L") == "1; 2" and a.cell(row, "F") == {"n": "1"}
    assert Sheets(store).delta(a.id)["rows"][0]["c"][a.cols["F"]] == {"n": "1"}


def test_words_that_were_left_out_are_there_again_with_their_kind(store: Store) -> None:  # noqa: F811
    b = T(store, "B", [{"name": "Name", "type": "text"}])
    t = T(store, "Row", [{"name": "Name", "type": "text"}, {"name": "Qty", "type": "text"}])
    row = t.add(Name="nail", Qty="about ten")
    store.away(t.id, [row], ME)
    store.change_column(t.id, t.cols["Qty"], {"type": "link", "to": b.id}, ME)
    store.away(t.id, [row], ME, back=True)
    assert t.cell(row, "Qty") is None
    store.change_column(t.id, t.cols["Qty"], {"type": "text"}, ME)
    assert t.cell(row, "Qty") == "about ten"


@pytest.mark.parametrize(("kind", "value"), [("yes", True), ("text", "word"), ("number", "3"), ("many", ["Red"]), ("choice", "Red"), ("date", "2026-12-24")])
def test_a_formula_through_a_column_that_is_no_link_any_more_stops_nothing(store: Store, kind: str, value: Any) -> None:  # noqa: F811
    trucks = T(store, "Trucks", [{"name": "Name", "type": "text"}, {"name": "N", "type": "number"}])
    one = trucks.add(Name="one", N="5")
    trips = T(store, "Trips", [{"name": "Name", "type": "text"}, {"name": "Km", "type": "number"}, {"name": "Trucks", "type": "link", "to": trucks.id}])
    row = trips.add(Name="a", Km="10", Trucks=[one])
    trips.formula("All", "sum([Trucks].[N])")
    trips.formula("One", "[Trucks].[N]")
    trucks.formula("Far", "sum([Trips].[Km])")
    assert trips.cell(row, "All") == {"n": "5"} and trucks.cell(one, "Far") == {"n": "10"}
    more = {"options": [{"name": "Red"}]} if kind in {"many", "choice"} else {}
    store.change_column(trips.id, trips.cols["Trucks"], {"type": kind, **more}, ME, accept=True)
    if kind == "many":
        value = [store.columns(trips.id)[2]["options"][0]["id"]]
    for shown in (value, None if kind != "yes" else False):
        trips.set(row, Trucks=shown)
        trips.set(row, Km="11")
        for t in (trips, trucks):
            running, fresh = ({r["i"]: r["c"] for r in s.delta(t.id)["rows"]} for s in (store.sheets, Sheets(store)))
            assert running == fresh, (kind, t.id)


def test_the_look_back_of_an_automation_reads_over_a_change_of_kind(store: Store, site: Any) -> None:  # noqa: F811
    b = T(store, "B", [{"name": "Name", "type": "text"}])
    t = T(store, "Jobs", [{"name": "Name", "type": "text"}, {"name": "V", "type": "yes"}])
    row = t.add(Name="a", V=True)
    for kind, more in (("date", {}), ("link", {"to": b.id}), ("number", {}), ("many", {"options": [{"name": "Red"}]})):
        store.change_column(t.id, t.cols["V"], {"type": kind, **more}, ME, accept=True)
        t.set(row, Name=kind)
        for rule in ({"col": t.cols["Name"], "op": "has", "value": "a"}, {"col": t.cols["V"], "op": "filled"}):
            got = site.post("/crew/when/would", json={"when": {"kind": "row", "table": t.id, "rules": [rule]}, "do": [{"kind": "task", "text": "x"}]})
            assert got.status_code in (200, 422), (kind, rule, got.text[:200])
