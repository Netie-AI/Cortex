"""What was written before sign-in was on comes to the first owner, with one press, and nobody else."""

from __future__ import annotations

import sqlite3
from pathlib import Path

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
        assert second.get("/crew/signin/before").json() == {"chats": 0, "files": 0}
        assert second.post("/crew/signin/before").status_code == 403
        assert owner.get("/crew/signin/before").json() == {"chats": 1, "files": 1}
        assert owner.post("/crew/signin/before").json() == {"chats": 1, "files": 1}
        seen = owner.get(room).json()
        said = next(m for m in seen["messages"] if m["kind"] == "person")
        assert (said["text"], said["me"], said["who"]) == ("my old note", True, "Jia Oh")
        assert thread in [t["id"] for t in seen["threads"]]
        assert [f["id"] for f in owner.get("/crew/outputs/files").json()] == ["oldfile"]
        assert owner.get("/crew/signin/before").json() == {"chats": 0, "files": 0}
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
