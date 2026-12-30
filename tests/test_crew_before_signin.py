"""What was written before sign-in was on comes to the first owner, with one press, and nobody else."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_crew_signin import env, join, make, owner_of  # noqa: F401 - env is a fixture


def written_before(tmp_path: Path, env: pytest.MonkeyPatch) -> str:  # noqa: F811
    """A private thread and a file of a copy that had no sign-in."""
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        thread = c.post("/crew/netie/threads").json()["id"]
        assert c.post("/crew/netie/room", json={"text": "my old note", "thread": thread}).status_code == 201
        assert c.get("/crew/outputs/files").json() == []
    db = sqlite3.connect(tmp_path / "outputs" / "outputs.db")
    with db:
        db.execute(
            "INSERT INTO files (id, name, kind, size, who, space_id, created_at, private_to) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("oldfile", "old.docx", "docx", 1, "Netie", thread, "2026-12-01T00:00:00+00:00", "person"),
        )
    db.close()
    env.setenv("CREW_SIGNIN", "1")
    return thread


def test_the_first_owner_takes_them_with_one_press(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    thread = written_before(tmp_path, env)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        member = join(app, owner, "member", "Ali Tan")
        room = f"/crew/netie/room?thread={thread}"
        assert owner.get(room).status_code == 404
        assert member.get("/crew/signin/before").status_code == 403
        assert member.post("/crew/signin/before").status_code == 403
        second = join(app, owner, "owner", "Ben Lim")  # an owner, but not the first
        assert second.get("/crew/signin/before").json() == {"chats": 0, "files": 0, "more": 0}
        assert second.post("/crew/signin/before").status_code == 403
        assert owner.get("/crew/signin/before").json() == {"chats": 1, "files": 1, "more": 0}
        assert owner.post("/crew/signin/before").json() == {"chats": 1, "files": 1, "more": 0}
        seen = owner.get(room).json()
        said = next(m for m in seen["messages"] if m["kind"] == "person")
        assert (said["text"], said["me"], said["who"]) == ("my old note", True, "Jia Oh")
        assert thread in [t["id"] for t in seen["threads"]]
        assert [f["id"] for f in owner.get("/crew/outputs/files").json()] == ["oldfile"]
        assert owner.get("/crew/signin/before").json() == {"chats": 0, "files": 0, "more": 0}
        assert member.get(room).status_code == 404 and member.get("/crew/outputs/files").json() == []


def test_the_claim_can_be_undone_for_a_return_to_the_old_release(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    from CortexOS.crew import before_signin

    thread = written_before(tmp_path, env)
    app = make(tmp_path)
    with TestClient(app):
        assert owner_of(app).post("/crew/signin/before").status_code == 200
    assert before_signin.unclaim(tmp_path) > 0
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        said = [m for m in c.get(f"/crew/netie/room?thread={thread}").json()["messages"] if m["kind"] == "person"]
        assert [(m["text"], m["me"]) for m in said] == [("my old note", True)]
        assert [f["id"] for f in c.get("/crew/outputs/files").json()] == ["oldfile"]


def test_whatever_was_kept_for_one_person_comes_along(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    """On the copy that is in use 90 old documents and two drawings would have been out of everyone's reach: they came after the list
    of tables was written."""
    from CortexOS.crew import before_signin
    from tests.crew_past_dev import bring

    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        flow = c.post("/crew/flows", json={"say": "Every Friday, look at late jobs, and show me"}).json()["id"]
        assert c.post("/crew/company/tasks", json={"title": "Call the bank", "owner": "me"}).status_code == 201
        bring([("offers/Quote for Mei.txt", b"Forty oak chairs for the front room, 18 ringgit each, for Mei Lin.", "")])
        assert c.get("/crew/past/documents").json()["total"] == 1
    env.setenv("CREW_SIGNIN", "1")
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        member = join(app, owner, "member", "Ali Tan")

        def seen(who: TestClient) -> tuple[int, int, int]:
            return len(who.get("/crew/flows").json()["items"]), who.get("/crew/past/documents").json()["total"], len(who.get("/crew/docs/find", params={"q": "oak chairs"}).json()["items"])

        assert seen(owner) == (0, 0, 0) and owner.get("/crew/signin/before").json()["more"] >= 2
        assert owner.post("/crew/signin/before").status_code == 200
        assert seen(owner) == (1, 1, 1) and seen(member) == (0, 0, 0)
        assert owner.get(f"/crew/flows/{flow}").status_code == 200 and member.get(f"/crew/flows/{flow}").status_code == 404
        assert [t["owner"] for t in member.get("/crew/company/tasks").json()["items"]] == ["Jia Oh"], "me would be somebody else to the next person"
        assert owner.get("/crew/signin/before").json() == {"chats": 0, "files": 0, "more": 0}
    assert before_signin.unclaim(tmp_path) > 0
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        assert (len(c.get("/crew/flows").json()["items"]), c.get("/crew/past/documents").json()["total"], len(c.get("/crew/docs/find", params={"q": "oak chairs"}).json()["items"])) == (1, 1, 1)
        assert [t["owner"] for t in c.get("/crew/company/tasks").json()["items"]] == ["me"]


def test_a_name_becomes_a_name_and_an_id_an_id(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    """A job said it was asked for by "person", and a draft was for sixteen letters and digits."""
    from CortexOS.crew import before_signin

    with sqlite3.connect(tmp_path / "jobs.db") as db:
        db.execute("CREATE TABLE jobs (id TEXT, by_id TEXT, by_name TEXT)")
        db.execute("INSERT INTO jobs VALUES ('j', 'person', 'person')")
    with sqlite3.connect(tmp_path / "netie.db") as db:
        db.execute("CREATE TABLE cards (id TEXT, for_person TEXT, private_to TEXT)")
        db.execute("INSERT INTO cards VALUES ('c', 'person', 'person')")
    before_signin.claim(tmp_path, "0123456789abcdef", "Jia Oh")
    with sqlite3.connect(tmp_path / "jobs.db") as db:
        assert db.execute("SELECT * FROM jobs").fetchall() == [("j", "0123456789abcdef", "Jia Oh")]
    with sqlite3.connect(tmp_path / "netie.db") as db:
        assert db.execute("SELECT * FROM cards").fetchall() == [("c", "Jia Oh", "0123456789abcdef")]


def test_the_way_back_leaves_alone_what_others_wrote_meanwhile(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    """SQLite gives the number of a row that was taken out to the next one that comes. That one was Ben's."""
    from CortexOS.crew import before_signin

    with sqlite3.connect(tmp_path / "netie.db") as db:
        db.execute("CREATE TABLE said (message_id TEXT, room TEXT, person_id TEXT, name TEXT)")
        db.executemany("INSERT INTO said VALUES (?, 'person', 'person', 'person')", [("m1",), ("m2",)])
    before_signin.claim(tmp_path, "owner1", "Jia Oh")
    with sqlite3.connect(tmp_path / "netie.db") as db:
        db.execute("DELETE FROM said WHERE message_id = 'm2'")
        db.execute("INSERT INTO said VALUES ('m3', 'ben1', 'ben1', 'Ben Lim')")
        assert [r for r, in db.execute("SELECT rowid FROM said")] == [1, 2]
    before_signin.unclaim(tmp_path)
    with sqlite3.connect(tmp_path / "netie.db") as db:
        assert db.execute("SELECT * FROM said").fetchall() == [("m1", "person", "person", "person"), ("m3", "ben1", "ben1", "Ben Lim")]


def test_every_column_that_keeps_things_apart_is_known_to_the_claim() -> None:
    """The export knows for each store who may take a row. Whatever it asks for that names a person must be claimed too."""
    from CortexOS.crew import before_signin, yourdata

    asked: set[tuple[str, str, str]] = set()

    class Row(dict[str, Any]):
        def __init__(self, file: str, table: str) -> None:
            self.at = (file, table)

        def get(self, key: str, default: Any = None) -> Any:
            asked.add((*self.at, key))
            return default

    who = yourdata.Who.__new__(yourdata.Who)
    object.__setattr__(who, "me", "p1")
    object.__setattr__(who, "hidden", frozenset())
    for path, tables in yourdata.STORES.items():
        for name, table in tables.items():
            if table.keep is not None:
                table.keep(Row(path.rsplit("/", 1)[-1], name), who)
    not_a_person = {"shared", "kept", "audience", "private", "space_id", "space", "id"}
    rooms = {("trail.db", "trails", "room")}  # the id of a chat
    left = {a for a in asked if a[2] not in not_a_person and a not in rooms and not before_signin._what(*a)}
    assert asked and left == set()


def said(c: TestClient, record: str) -> dict[str, Any]:
    """Every "who" and "by" that four parts show."""
    return {
        "files": {f["who"] for f in c.get("/crew/docs/files").json()["files"]},
        "flows": {f["by"] for f in c.get("/crew/flows").json()["items"]},
        "record": c.get(f"/crew/company/accounts/{record}").json()["updated_by"],
        "history": {h["who"] for h in c.get("/crew/company/history").json()["items"]},
    }


def test_who_and_by_become_the_owners_everywhere_and_go_back(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    from CortexOS.crew import before_signin

    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        assert c.post("/crew/docs/files?filename=price.txt", content=b"one two").status_code == 201
        assert c.post("/crew/flows", json={"say": "every morning at 8 tell me what is due today"}).status_code == 201
        customer = c.post("/crew/company/accounts", json={"name": "Teoh"}).json()["id"]
        assert c.patch(f"/crew/company/accounts/{customer}", json={"version": 1, "about": "old"}).status_code == 200
        assert c.post("/crew/calendar/events", json={"title": "Call", "start": "2027-03-01T09:00", "end": "2027-03-01T10:00"}).status_code == 201
        old = said(c, customer)
    env.setenv("CREW_SIGNIN", "1")
    with TestClient(make(tmp_path)) as c:
        owner = owner_of(c.app)
        assert owner.get("/crew/signin/before").json()["more"] > 0
        assert owner.post("/crew/signin/before").status_code == 200
        name = owner.get("/crew/signin/me").json()["person"]["name"]
        assert said(owner, customer) == {"files": {name}, "flows": {name}, "record": name, "history": {name}}
        assert owner.get("/crew/signin/before").json() == {"chats": 0, "files": 0, "more": 0}
    # nothing that a person is shown, and no file of the folder, still says "person" made it
    for path, table, column, what in before_signin._places(tmp_path):
        left = before_signin._theirs(path, table, column, what)
        left = [w for _, w in left if what != "inside" or before_signin._rewritten(w, "x", "x", frozenset(), path, column) != w]
        assert not left, (path.name, table, column)
    assert before_signin.unclaim(tmp_path) > 0
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        assert said(c, customer) == old


def cells(folder: Path) -> dict[tuple[str, str, str, int], object]:
    """Every value of every database, but for the sign-ins and the notes of the press."""
    out = {}
    for path in sorted(folder.rglob("*.db")):
        if path.name in {"signin.db", "before_signin.db", "search.db", "trail.db"}:
            continue
        with sqlite3.connect(path) as db:
            for (table, sql) in db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
                if sql.upper().startswith("CREATE VIRTUAL") or "WITHOUT ROWID" in sql.upper():
                    continue
                names = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
                for row in db.execute(f'SELECT rowid, * FROM "{table}"'):
                    out |= {(path.name, table, n, row[0]): v for n, v in zip(names, row[1:], strict=True)}
    return out


def test_the_press_changes_whose_things_are_and_no_word_and_goes_back_whole(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    from CortexOS.crew import before_signin

    typed = '{"who": "person", "owner": "me"}'
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        mine = c.post("/crew/company/accounts", json={"name": "person", "owner": "me", "about": typed}).json()["id"]
        assert c.patch(f"/crew/company/accounts/{mine}", json={"version": 1, "about": "second"}).status_code == 200
        event = c.post("/crew/calendar/events", json={"title": typed, "note": typed, "start": "2027-03-01T09:00", "end": "2027-03-01T10:00"})
        assert event.status_code == 201, event.text
        c.post("/crew/flows", json={"say": "every morning at 8 tell me what is due today"}).raise_for_status()
    env.setenv("CREW_SIGNIN", "1")
    with TestClient(make(tmp_path)) as c:
        owner = owner_of(c.app)
        assert owner.post("/crew/signin/before").status_code == 200
        name = owner.get("/crew/signin/me").json()["person"]["name"]
        got = owner.get(f"/crew/company/accounts/{mine}").json()
        assert (got["name"], got["owner"]) == ("person", name), "a customer may be called person"
        with sqlite3.connect(tmp_path / "calendar.db") as db:
            assert db.execute("SELECT title, note FROM events").fetchall() == [(typed, typed)], "what somebody typed stays as they typed it"
        with sqlite3.connect(tmp_path / "company.db") as db:
            last = db.execute("SELECT max(id) FROM history WHERE record_id = ?", (mine,)).fetchone()[0]
        undone = owner.post(f"/crew/company/history/{last}/undo")
        assert undone.status_code == 200, undone.text
        assert owner.get(f"/crew/company/accounts/{mine}").json()["about"] == typed
    # a folder of its own for the way back: pressed, and nothing done since
    again = tmp_path / "again"
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(again)) as c:
        mine = c.post("/crew/company/accounts", json={"name": "Teoh", "owner": "me"}).json()["id"]
        c.patch(f"/crew/company/accounts/{mine}", json={"version": 1, "about": "second"}).raise_for_status()
        c.post("/crew/calendar/events", json={"title": typed, "start": "2027-03-01T09:00", "end": "2027-03-01T10:00"}).raise_for_status()
    old = cells(again)
    before_signin.claim(again, "p-1", "Olga Owner")
    pressed = cells(again)
    assert pressed != old and not any(isinstance(v, str) and '"owner": "me"' in v and k[2] in {"before", "after"} for k, v in pressed.items())
    before_signin.unclaim(again)
    assert {k: (v, cells(again).get(k)) for k, v in old.items() if cells(again).get(k) != v} == {}
