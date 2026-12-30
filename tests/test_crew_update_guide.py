"""The written update and the way back: what they ask for is there, and the way back really opens."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import care
from tests.test_crew_signin import env, make, owner_of  # noqa: F401 - env is a fixture


def part(text: str, head: str) -> str:
    return text.split(f"## {head}", 1)[-1].split("\n## ", 1)[0]


def test_update_says_that_sign_in_turns_on_where_the_code_is_and_what_to_press() -> None:
    said = care.guide("update")
    update = said.split("Roll back")[0]
    for words in ("Sign-in turns on", "signin-setup-code.txt", "docker logs", "Make them mine"):
        assert words in update, words


def test_roll_back_keeps_the_door_shut() -> None:
    back = part(care.guide("update"), "Roll back")
    for words in ("CREW_SIGNIN=1", "before_signin older", "Make them mine", "401"):
        assert words in back, words
    assert "before_signin unclaim" not in back  # it would hand the private things to nobody who can sign in


def test_an_older_program_can_sign_somebody_in_after_the_step(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    from CortexOS.crew import before_signin

    env.setenv("CREW_SIGNIN", "1")
    with TestClient(make(tmp_path)) as c:
        owner_of(c.app)
    before_signin.older(tmp_path)
    db = sqlite3.connect(tmp_path / "signin.db")
    with db:  # word for word what the release before the update writes
        db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", ("h", "p", 1, 1))
        db.execute("DELETE FROM sessions")
    db.close()
    with TestClient(make(tmp_path)) as c:  # and this program takes the folder back
        assert c.get("/crew/signin/me").status_code == 200
        db = sqlite3.connect(tmp_path / "signin.db")
        assert "guest_demo" in {r[1] for r in db.execute("PRAGMA table_info(sessions)")}
        db.close()
