"""Five holes a customer's IT person found, each through the real routes."""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import care_backup, care_faults, github
from tests.test_crew_calendar import HOURS
from tests.test_crew_signin import (  # noqa: F401 - env is a fixture
    env,
    join,
    make,
    me,
    owner_of,
    visitor,
)


@pytest.fixture()
def app(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Any]:  # noqa: F811
    env.setenv("CREW_DATA_DIR", str(tmp_path / "data"))
    made = make(tmp_path / "data")
    with TestClient(made):
        yield made
    care_faults._store = None


def open_door(c: TestClient, profile: str = "data") -> str:
    got = c.post(f"/crew/care/doors/{profile}", json={"understood": True})
    assert got.status_code == 200, got.text
    return got.json()["code"]


def knock(app: Any, code: str, profile: str = "data") -> int:
    return visitor(app).post(f"/crew/care/door/{profile}", json={"list": True}, headers={"authorization": f"Bearer {code}"}).status_code


def door(c: TestClient, profile: str = "data") -> dict[str, Any]:
    return next(d for d in c.get("/crew/care").json()["doors"] if d["profile"] == profile)


def two_owners(app: Any) -> tuple[TestClient, TestClient]:
    first = owner_of(app)
    return first, join(app, first, "owner", "Ben Tan")


# -- 1: a door belongs to the person who opened it -----------------------------


@pytest.mark.parametrize("how", ["removed", "member", "viewer"])
def test_a_door_shuts_with_the_person_who_opened_it(app: Any, how: str) -> None:
    first, second = two_owners(app)
    codes = {p: open_door(second, p) for p in ("data", "support")}
    shown = door(first)
    assert shown["opened_by"] == "Ben Tan" and shown["opened_at"]
    assert knock(app, codes["data"]) == 200
    who = me(second)["id"]
    if how == "removed":
        assert first.delete(f"/crew/signin/people/{who}").status_code == 200
    else:
        assert first.patch(f"/crew/signin/people/{who}", json={"role": how}).status_code == 200
    for profile, code in codes.items():
        assert knock(app, code, profile) == 403
    assert "Ben Tan" in door(first)["why"] and not door(first)["open"]
    if how != "removed":  # an owner again does not bring the old code back
        assert first.patch(f"/crew/signin/people/{who}", json={"role": "owner"}).status_code == 200
        assert knock(app, codes["data"]) == 403


def test_the_person_is_asked_again_on_every_use(app: Any, tmp_path: Path) -> None:
    """A door file put back from before the removal must not bring the code back."""
    first, second = two_owners(app)
    code = open_door(second)
    kept = tmp_path / "care.db.before"
    shutil.copy(tmp_path / "data" / "care.db", kept)
    assert first.delete(f"/crew/signin/people/{me(second)['id']}").status_code == 200
    shutil.copy(kept, tmp_path / "data" / "care.db")
    assert knock(app, code) == 403


def test_a_restored_copy_has_every_door_shut(app: Any, tmp_path: Path) -> None:
    first = owner_of(app)
    open_door(first)
    care_backup.make(tmp_path / "data", tmp_path / "copy.zip")
    care_backup.restore(tmp_path / "copy.zip", tmp_path / "back")
    from CortexOS.crew import care

    assert [d["open"] for d in care.CareStore(tmp_path / "back").doors()] == [False, False]


def test_a_door_from_before_has_nobody_and_is_shut(app: Any) -> None:
    first = owner_of(app)
    code = open_door(first)
    store = __import__("CortexOS.crew.care", fromlist=["x"]).CareStore(app.state.crew.settings.data_dir)
    with store._open() as db:
        db.execute("UPDATE doors SET person_id = '', opened_by = 'person'")
    assert knock(app, code) == 403
    assert "before" in door(first)["why"]


def test_invitations_booking_links_form_links_and_laptops_end_with_their_maker(app: Any) -> None:
    first, second = two_owners(app)
    token = second.post("/crew/signin/links", json={"role": "member"}).json()["token"]
    form = second.post("/crew/docs/forms", json={"title": "New customer", "target": "customers", "questions": [{"label": "Your company", "type": "line", "to": "name"}]}).json()
    link = second.post(f"/crew/docs/forms/{form['id']}/link", json={"on": True}).json()["link"]
    page = second.post("/crew/calendar/pages", json={"title": "Visit us", "hours": HOURS}).json()
    book = second.post(f"/crew/calendar/pages/{page['id']}/link", json={"on": True}).json()["link"]
    code = second.post("/crew/laptop/code").json()["code"]
    outside = visitor(app, client=("192.168.1.9", 5000))  # a form opens only from the own network
    assert outside.get(f"/form/{link}").status_code == 200 and outside.get(f"/book/{book}").status_code == 200
    assert first.delete(f"/crew/signin/people/{me(second)['id']}").status_code == 200
    assert visitor(app).post("/crew/signin/link", json={"token": token}).status_code == 404
    assert outside.get(f"/form/{link}").status_code == 404
    assert outside.get(f"/book/{book}").status_code == 404
    from CortexOS.crew import laptop

    with laptop.current()._db() as db:
        assert db.execute("SELECT COUNT(*) FROM codes").fetchone()[0] == 0, code


# -- 2: sign-in is on in customer mode -----------------------------------------


def test_customer_mode_asks_to_sign_in_when_nothing_is_set(env: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:  # noqa: F811
    env.delenv("CREW_SIGNIN")
    with caplog.at_level(logging.WARNING):
        app = make(tmp_path)
    with TestClient(app):
        assert visitor(app).get("/crew/company/accounts").status_code == 401
        assert "setup code" in caplog.text and (tmp_path / "signin-setup-code.txt").is_file()


def test_sign_in_switched_off_is_said_in_the_log_and_to_the_screen(env: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:  # noqa: F811
    env.setenv("CREW_SIGNIN", "0")
    with caplog.at_level(logging.WARNING):
        app = make(tmp_path)
    with TestClient(app):
        assert visitor(app).get("/crew/signin/me").json()["off"] is True
    assert "SIGN-IN IS OFF" in caplog.text


def test_the_install_guide_says_how_to_make_the_first_owner() -> None:
    from CortexOS.crew import care

    said = care.guide("server")
    assert "signin-setup-code.txt" in said and "/signin" in said and "when this version has it" not in said


# -- 3: a file hides what the screen hides -------------------------------------


def test_a_calendar_file_hides_amounts_from_who_has_no_money(app: Any) -> None:
    owner = owner_of(app)
    viewer = join(app, owner, "viewer", "Vi Wer")
    event = {"title": "Golden Crest owes 17,013.19", "start": "2027-01-05T09:00", "end": "2027-01-05T10:00",
             "note": "Ask for it:\nRM 88,888.88 and USD 1,200; also " + "a long line so that it is folded " * 3 + "S$ 4,500,000.50"}
    made = owner.post("/crew/calendar/events", json=event)
    assert made.status_code == 201 or made.status_code == 200, made.text
    for address in (f"/crew/calendar/events/{made.json()['id']}/file.ics", "/crew/calendar/all.ics"):
        got = viewer.get(address)
        assert got.status_code == 200
        text = got.text.replace("\r\n ", "")
        for amount in ("17", "013.19", "88", "888", "1\\,200", "500"):
            assert amount not in "".join(line for line in text.splitlines() if line.startswith(("SUMMARY", "DESCRIPTION"))), (amount, text)
        assert "Golden Crest owes [amount hidden]" in text and "BEGIN:VEVENT" in text and "DTSTART" in text
        assert all(len(line.encode()) <= 75 for line in got.text.split("\r\n"))
        assert "013" not in got.headers["content-disposition"]
        assert "17\\,013.19" in owner.get(address).text


# -- 4: nothing outside runs with the machine's account -------------------------


def test_a_customers_copy_never_runs_gh(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    env.setenv("CREW_LIVE_PROBES", "1")
    ran: list[Any] = []
    real = subprocess.run
    env.setattr(subprocess, "run", lambda argv, *a, **k: ran.append(argv) or real(["true"], *a, **k))
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app).get("/crew/belt")
    assert github.available() is False and github.list_open_issues()["ok"] is False
    assert [a for a in ran if a and Path(str(a[0])).name == "gh"] == []


# -- 5: the data folder is its owner's only ------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="Windows keeps its own rights")
def test_the_data_folder_and_its_files_are_closed_to_other_users(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    folder = tmp_path / "data"
    folder.mkdir()
    folder.chmod(0o755)
    (folder / "company.db").write_bytes(b"")
    (folder / "company.db").chmod(0o644)
    old = os.umask(0o022)
    try:
        app = make(folder)
        with TestClient(app):
            owner = owner_of(app)
            assert owner.post("/crew/calendar/events", json={"title": "x", "start": "2027-01-05T09:00", "end": "2027-01-05T10:00"}).status_code < 300
            assert owner.get("/crew/company/accounts").status_code == 200
            open_to_others = {str(p.relative_to(folder)): oct(stat.S_IMODE(p.stat().st_mode)) for p in [folder, *folder.rglob("*")]
                              if not p.is_symlink() and p.stat().st_mode & 0o077}
            assert open_to_others == {}
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    finally:
        os.umask(old)
