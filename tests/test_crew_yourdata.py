"""Your data: an owner takes everything out, one person out, and deletes one person. Nobody else can."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import yourdata
from tests.test_crew_signin import PASSWORD, env, join, make, me, owner_of  # noqa: F401  (env is a fixture)

PRIVATE_WORDS = "zz-ravi-private-thread-words"
PRIVATE_EVENT = "zz-ravi-private-appointment"
SHARED = "zz-shared-company-account"
UPLOAD = b"zz-the-original-file-bytes"
CARD = "4111 1111 1111 1111"
STORED_KEY = "sk-" "zz-stored-provider-key-000000000000"


class World:
    app: Any
    owner: TestClient
    member: TestClient
    viewer: TestClient
    member_id: str
    thread: str
    root: Path


def ok(r: Any) -> Any:
    assert r.status_code < 300, f"{r.request.url}: {r.status_code} {r.text[:300]}"
    return r.json()


@pytest.fixture()
def world(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[World]:  # noqa: F811
    w = World()
    w.root = tmp_path
    w.app = make(tmp_path)
    with TestClient(w.app):
        w.owner = owner_of(w.app)
        w.member = join(w.app, w.owner, "member", "Ravi Nair")
        w.viewer = join(w.app, w.owner, "viewer", "Mei Tan")
        w.member_id = me(w.member)["id"]
        ok(w.owner.post("/crew/company/accounts", json={"name": SHARED, "about": "card " + CARD}))
        ok(w.member.post("/crew/company/accounts", json={"name": "Made by Ravi"}))
        ok(w.owner.post("/crew/docs/files?filename=paper.txt", content=UPLOAD))
        w.thread = ok(w.member.post("/crew/netie/threads"))["id"]
        w.member.post(f"/crew/spaces/{w.thread}/messages", json={"text": PRIVATE_WORDS})
        ok(w.member.post("/crew/calendar/events", json={"title": PRIVATE_EVENT, "start": "2027-01-02T10:00", "end": "2027-01-02T11:00", "private": True}))
        (tmp_path / "keys.json").write_text('{"openai": "%s"}' % STORED_KEY)
        yield w


def unzip(r: Any) -> dict[str, bytes]:
    assert r.status_code == 200, r.text[:300]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return {n: z.read(n) for n in z.namelist()}


def everything(files: dict[str, bytes]) -> bytes:
    return b"\n".join(files.values())


def stored(root: Path, words: str) -> list[str]:
    """Which files of the copy still hold these words, journals included."""
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and words.encode() in p.read_bytes())


def secrets_of(root: Path) -> list[str]:
    db = sqlite3.connect(root / "signin.db")
    try:
        found = [r[0] for r in db.execute("SELECT password FROM people")]
        found += [r[0] for r in db.execute("SELECT hash FROM sessions")]
        found += [r[0] for r in db.execute("SELECT hash FROM links")]
    finally:
        db.close()
    return [f for f in found if f]


def test_only_an_owner_reaches_any_of_it(world: World) -> None:
    for c in (world.member, world.viewer):
        for path in ("/crew/data", "/crew/data/export", f"/crew/data/people/{world.member_id}", f"/crew/data/people/{world.member_id}/export"):
            assert c.get(path).status_code == 403, path
        assert c.post(f"/crew/data/people/{world.member_id}/delete", json={"name": "Ravi Nair"}).status_code == 403


def test_the_page_says_where_it_is_and_what_the_model_is_sent(world: World) -> None:
    got = ok(world.owner.get("/crew/data"))
    assert got["where"]["folder"] == str(world.root.resolve()) and got["where"]["bytes"] > 1000
    assert got["ai"]["provider"] and got["ai"]["covered"] is True and len(got["ai"]["sent"]) >= 5
    assert any("SSO" in line for line in got["not_there"])
    by_name = {p["name"]: p for p in got["who"]["people"]}
    assert by_name["Mei Tan"]["money"] is False and by_name["Ravi Nair"]["money"] is True


def test_the_zip_has_the_records_and_the_original_files_and_no_secrets(world: World) -> None:
    secrets = secrets_of(world.root)
    assert len(secrets) >= 4
    db = sqlite3.connect(world.root / "company.db")  # written past the pages, as an old record would be
    with db:
        assert db.execute("UPDATE accounts SET about = ? WHERE name = ?", ("card " + CARD, SHARED)).rowcount == 1
    db.close()
    files = unzip(world.owner.get("/crew/data/export"))
    whole = everything(files)
    assert SHARED.encode() in files["tables/company/accounts.json"] and SHARED.encode() in files["tables/company/accounts.csv"]
    assert any(n.startswith("files/docs/") and data == UPLOAD for n, data in files.items())
    assert b"Ravi Nair" in files["people.csv"] and "README.txt" in files
    for secret in [*secrets, STORED_KEY, PASSWORD, "scrypt$"]:
        assert secret.encode() not in whole, secret[:12]
    assert CARD.encode() not in whole
    assert not any(n.endswith((".db", "keys.json")) for n in files)


def test_the_zip_leaves_out_what_another_person_keeps_to_themself(world: World) -> None:
    assert stored(world.root, PRIVATE_WORDS), "the private words were not planted"
    whole = everything(unzip(world.owner.get("/crew/data/export")))
    assert PRIVATE_WORDS.encode() not in whole and PRIVATE_EVENT.encode() not in whole
    whole = everything(unzip(world.owner.get(f"/crew/data/people/{world.member_id}/export")))
    assert b"Made by Ravi" in whole and PRIVATE_WORDS.encode() not in whole and PRIVATE_EVENT.encode() not in whole


def test_one_person_first_shows_what_goes_and_what_stays(world: World) -> None:
    got = ok(world.owner.get(f"/crew/data/people/{world.member_id}"))
    goes = {g["what"]: g for g in got["goes"]}
    assert goes["their private chat threads, with every message in them"]["messages"] >= 1
    assert goes["private calendar entries"]["count"] == 1
    stays = {s["what"]: s for s in got["stays"]}
    assert stays["accounts they own or made"]["count"] == 1
    assert "cannot be edited" in stays["lines in the activity log under their name"]["why"]


def test_delete_needs_the_name_typed(world: World) -> None:
    for wrong in ("", "Ravi", "ravi nair"):
        assert world.owner.post(f"/crew/data/people/{world.member_id}/delete", json={"name": wrong}).status_code == 422
    assert me(world.member)["name"] == "Ravi Nair"
    mine = me(world.owner)
    r = world.owner.post(f"/crew/data/people/{mine['id']}/delete", json={"name": mine["name"]})
    assert r.status_code == 422 and "yourself" in r.json()["detail"]


def test_delete_takes_theirs_and_keeps_the_company_record(world: World) -> None:
    def log_lines() -> list[tuple[Any, ...]]:
        db = sqlite3.connect(world.root / "activity.db")
        try:
            return db.execute("SELECT * FROM lines ORDER BY seq").fetchall()
        finally:
            db.close()

    before = log_lines()
    ok(world.owner.post(f"/crew/data/people/{world.member_id}/delete", json={"name": "Ravi Nair"}))
    assert log_lines()[: len(before)] == before, "a line of the log was changed"
    assert world.member.get("/crew/company/accounts").status_code == 401
    assert stored(world.root, PRIVATE_WORDS) == []
    assert stored(world.root, PRIVATE_EVENT) == []
    assert stored(world.root, "ravi@example.test") == []
    names = [a["name"] for a in ok(world.owner.get("/crew/company/accounts"))["items"]]
    assert "Made by Ravi" in names and SHARED in names
    people = [p["name"] for p in ok(world.owner.get("/crew/data"))["people"]]
    assert "Ravi Nair" not in people


def test_every_store_the_care_page_knows_is_exported_or_named_as_left_out() -> None:
    from CortexOS.crew import care

    named = {Path(n).name for n in (*yourdata.STORES, *yourdata.LEFT_OUT)}
    assert {Path(n).name for n in care.DATABASES if n.endswith(".db")} - named == set()
