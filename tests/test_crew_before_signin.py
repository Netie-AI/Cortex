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
