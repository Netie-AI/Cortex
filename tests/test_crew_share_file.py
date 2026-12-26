"""A file of your own private thread can go to one person, and to nobody else with them."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import outputs
from tests.test_crew_signin import env, join, make, owner_of  # noqa: F401 - env is a fixture

FILE = "a" * 32
URL = f"/crew/outputs/files/{FILE}"


def private_file(tmp_path: Path, owner: str) -> None:
    (tmp_path / "outputs" / f"{FILE}.pptx").write_bytes(b"words")
    db = sqlite3.connect(tmp_path / "outputs" / "outputs.db")
    with db:
        db.execute(
            "INSERT INTO files (id, name, kind, size, who, space_id, created_at, private_to) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (FILE, "plan.pptx", "pptx", 5, "Netie", "t", "2026-12-25T00:00:00+00:00", owner),
        )
    db.close()


def listed(c: TestClient) -> list[tuple[str, str]]:
    return [(f["id"], f["note"]) for f in c.get("/crew/docs/files").json()["files"] if f["id"] == f"made-{FILE}"]


def number(c: TestClient) -> str:
    return str(c.get("/crew/signin/me").json()["person"]["id"])


def test_one_person_gets_it_and_nobody_else(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    app: Any = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        ali, ben = join(app, owner, "member", "Ali Tan"), join(app, owner, "member", "Ben Lim")
        assert ali.get("/crew/outputs/files").status_code == 200  # the store is made
        private_file(tmp_path, number(owner))
        assert listed(owner) == [(f"made-{FILE}", "Only you")] and listed(ali) == []
        assert ali.get(URL).status_code == 404
        assert ali.get(URL + "/share").status_code == 404
        assert ali.post(URL + "/share", json={"person": number(ali), "on": True}).status_code == 404
        assert [(p["name"], p["shared"]) for p in owner.get(URL + "/share").json()["people"]] == [("Ali Tan", False), ("Ben Lim", False)]

        assert owner.post(URL + "/share", json={"person": number(ali), "on": True}).status_code == 200
        assert ali.get(URL).content == b"words"
        assert listed(ali) == [(f"made-{FILE}", "From Jia Oh, for you")]
        assert [f["id"] for f in ali.get("/crew/outputs/files").json()] == [FILE]
        assert ben.get(URL).status_code == 404 and listed(ben) == [] and ben.get("/crew/outputs/files").json() == []
        # To read is all it gives: not to pass it on, and not to put it where the company sees it.
        assert ali.post(URL + "/share", json={"person": number(ben), "on": True}).status_code == 404
        assert not outputs.current().seen_by(FILE, number(ali))

        assert owner.post(URL + "/share", json={"person": number(ali), "on": False}).status_code == 200
        assert ali.get(URL).status_code == 404 and listed(ali) == []


def test_only_a_person_who_is_here_can_be_picked(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    app: Any = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        assert owner.get("/crew/outputs/files").status_code == 200
        private_file(tmp_path, number(owner))
        assert owner.post(URL + "/share", json={"person": "nobody", "on": True}).status_code == 404
        assert owner.post(URL + "/share", json={"person": number(owner), "on": True}).status_code == 404
