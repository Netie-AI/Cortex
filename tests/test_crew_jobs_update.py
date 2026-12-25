"""An update never stops the app. A ``jobs.db`` from an earlier version gets what it lacks and its jobs go on, and one that cannot be opened
closes Jobs and nothing else."""

from __future__ import annotations

import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from CortexOS.crew import jobs_store, sqlite_columns
from tests.crew_jobs_model import Hold, Shop, one, step
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")

#: What the very first version made, word for word (cba8ff8, and with it f4de447). It is out there, so nobody changes it here.
FIRST = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, company TEXT NOT NULL, private_to TEXT NOT NULL, room TEXT NOT NULL, chat TEXT NOT NULL,
  title TEXT NOT NULL, goal TEXT NOT NULL, about TEXT NOT NULL, mode TEXT NOT NULL, given TEXT NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, lead TEXT NOT NULL,
  stage TEXT NOT NULL, seal TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', wish TEXT NOT NULL DEFAULT '',
  part TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '', checked TEXT NOT NULL DEFAULT 'null',
  run TEXT NOT NULL DEFAULT '', started_by TEXT NOT NULL DEFAULT '', tokens INTEGER NOT NULL DEFAULT 0, busy REAL NOT NULL DEFAULT 0,
  made_at TEXT NOT NULL, started_at TEXT, ended_at TEXT, changed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_by_time ON jobs (company, changed_at);
CREATE INDEX IF NOT EXISTS jobs_by_chat ON jobs (chat);
CREATE TABLE IF NOT EXISTS steps (
  job TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, title TEXT NOT NULL, brief TEXT NOT NULL, out TEXT NOT NULL,
  needs TEXT NOT NULL, wave INTEGER NOT NULL, who TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', why TEXT NOT NULL DEFAULT '',
  picked INTEGER, files TEXT NOT NULL DEFAULT '[]', fresh INTEGER NOT NULL DEFAULT 1, agent TEXT NOT NULL DEFAULT '', changed INTEGER NOT NULL DEFAULT 0,
  chose TEXT NOT NULL DEFAULT '', restarts INTEGER NOT NULL DEFAULT 0, started_at TEXT, ended_at TEXT, PRIMARY KEY (job, key));
CREATE TABLE IF NOT EXISTS tries (
  job TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, who TEXT NOT NULL, agent TEXT NOT NULL, state TEXT NOT NULL, way TEXT NOT NULL DEFAULT '',
  words TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]', checked TEXT NOT NULL DEFAULT 'null', started_at TEXT, ended_at TEXT,
  PRIMARY KEY (job, key, n));
CREATE TABLE IF NOT EXISTS notes (
  id TEXT PRIMARY KEY, job TEXT NOT NULL, step TEXT NOT NULL, file TEXT NOT NULL, place TEXT NOT NULL, text TEXT NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, at TEXT NOT NULL, told INTEGER NOT NULL DEFAULT 0, done INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS notes_by_job ON notes (job, at);
"""


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES", "CREW_RESUME_RUNS"):
        monkeypatch.delenv(name, raising=False)
    here = Shop(tmp_path / "shop")
    yield here
    here.close()


def columns(path: Path) -> dict[str, set[str]]:
    with sqlite3.connect(path) as db:
        return {t: {r[1] for r in db.execute(f"PRAGMA table_info({t})")} for t in ("jobs", "steps", "tries", "notes")}


def as_the_first_version_had_it(path: Path) -> None:
    """The same rows in a file of the first version."""
    new = path.with_name("newer.db")
    for end in ("", "-wal", "-shm"):
        if (old := Path(f"{path}{end}")).exists():
            old.rename(f"{new}{end}")
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(FIRST)
        had = columns(path)
        db.execute("ATTACH DATABASE ? AS newer", (str(new),))
        for table in ("jobs", "steps", "tries", "notes"):
            both = ", ".join(sorted(had[table]))
            db.execute(f"INSERT INTO {table} ({both}) SELECT {both} FROM newer.{table}")  # noqa: S608 - names of our own columns


def test_the_jobs_of_the_first_version_go_on_after_an_update(shop: Shop) -> None:
    small = lambda: {"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}  # noqa: E731
    shop.model.turns = {"Ann": [[SAVED, "It is written."], [SAVED, "It is written."]]}
    shop.model.plans = [small(), small(), small()]
    done, ready, plan = shop.run("The first"), shop.run("The second"), shop.make("The third")
    shop.post(f"/{done['id']}/accept")
    hold = Hold(SAVED)
    shop.model.plans, shop.model.turns = [small()], {"Ann": [[hold], [SAVED, "It is written after the update."], [SAVED, "It is written."]]}
    going = shop.start(shop.make("The fourth"))
    assert hold.reached.wait(10)
    shop.close()
    path = shop.folder / "jobs.db"
    as_the_first_version_had_it(path)
    assert "gone" not in columns(path)["jobs"]

    shop.open()
    assert columns(path)["jobs"] >= {"gone"} and shop.http.get("/app").status_code == 200
    assert {j["id"]: j["state"] for j in shop.get()["jobs"] if j["id"] != going["id"]} == {done["id"]: "done", ready["id"]: "ready", plan["id"]: "plan"}
    assert one(shop.until(going["id"], "ready"), "a")["tries"][0]["words"] == "It is written after the update."  # it went on by itself
    assert shop.post(f"/{ready['id']}/accept")["state"] == "done"
    assert shop.start(shop.get(plan["id"]), "ready")["progress"] == {"done": 1, "all": 1}


def test_a_run_that_never_ended_in_the_old_version_is_counted_and_closed(shop: Shop) -> None:
    """The mail of that version could miss its stop. The job was ready, and its run stood there as running, with all that it had used."""
    from CortexOS.crew import bots

    job = shop.run()
    runs = shop.crew.store.list_runs(job["room"])
    whole, last = job["cost"]["tokens"], max(runs, key=lambda r: bots.tokens_used(r["stats"]))
    shop.crew.store.update_run(last["id"], status="running", stats=last["stats"])
    shop.jobs.db.set(job["id"], run=last["id"], tokens=whole - bots.tokens_used(last["stats"]), changed_at=job["changed_at"])
    for _ in range(2):  # and not a second time at the next start
        shop.restart()
        got = shop.get(job["id"])
        assert (got["state"], got["cost"]["tokens"], got["changed_at"]) == ("ready", whole, job["changed_at"])
        assert "running" not in {r["status"] for r in shop.crew.store.list_runs(job["room"])} and shop.jobs.db.job(job["id"])["run"] == ""


def test_every_column_that_may_ever_be_missing_is_added_with_its_value(tmp_path: Path) -> None:
    """Not a list that somebody forgets: what an older file lacks is found out by comparing it with what is made today."""
    now_ = tmp_path / "now.db"
    jobs_store.JobStore(now_).at()
    today = columns(now_)
    with sqlite3.connect(now_) as db:
        later = [(t, r[1]) for t in today for r in db.execute(f"PRAGMA table_info({t})") if not r[5] and (not r[3] or r[4] is not None)]
    assert len(later) > 25
    for n, (table, column) in enumerate(later):
        old = tmp_path / f"old-{n}.db"
        shutil.copy(now_, old)
        with sqlite3.connect(old) as db:
            db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        assert columns(old) != today
        jobs_store.JobStore(old).at()
        assert columns(old) == today, (table, column)


def test_two_that_open_an_old_file_at_once_both_get_it(tmp_path: Path) -> None:
    for n in range(12):
        path, wrong = tmp_path / f"{n}.db", []
        with sqlite3.connect(path) as db:
            db.executescript(FIRST)
        gate = threading.Barrier(4)

        def open_(path: Path = path, wrong: list[Exception] = wrong, gate: threading.Barrier = gate) -> None:
            gate.wait()
            try:
                jobs_store.JobStore(path).at("going")
            except Exception as exc:  # noqa: BLE001 - it is what the test asks
                wrong.append(exc)

        threads = [threading.Thread(target=open_) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not wrong


def test_a_column_that_needs_a_value_and_has_none_gets_an_empty_one() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE a (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO a VALUES ('x')")
    assert sqlite_columns.grow(db, "CREATE TABLE a (id TEXT PRIMARY KEY, words TEXT NOT NULL, n INTEGER NOT NULL, at TEXT, kind TEXT NOT NULL DEFAULT 'it''s')") == ["a.words", "a.n", "a.at", "a.kind"]
    assert db.execute("SELECT * FROM a").fetchall() == [("x", "", 0, None, "it's")]
    assert sqlite_columns.grow(db, "CREATE TABLE a (id TEXT PRIMARY KEY, words TEXT NOT NULL)") == []


# -- a file that cannot be opened -----------------------------------------------------------------------------------


def garbage(path: Path) -> Callable[[], None]:
    path.write_bytes(b"this is no database at all, " * 400)
    return path.unlink


def folder(path: Path) -> Callable[[], None]:
    path.mkdir()
    return path.rmdir


def half_of_it(path: Path) -> Callable[[], None]:
    """The first page is whole and the rest is zeros, as after a disk that broke."""
    jobs_store.JobStore(path).at()
    raw = path.read_bytes()
    path.write_bytes(raw[:4096] + b"\0" * (len(raw) - 4096))
    return path.unlink


def of_a_later_version(path: Path) -> Callable[[], None]:
    """A table of the same name whose key is another one. No column can be added that would make it ours."""
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE jobs (number INTEGER PRIMARY KEY, words TEXT)")
    return path.unlink


@pytest.mark.parametrize("hurt", [garbage, folder, half_of_it, of_a_later_version])
def test_when_its_file_cannot_be_opened_jobs_says_so_and_everything_else_works(shop: Shop, hurt: Callable[[Path], Callable[[], None]]) -> None:
    from CortexOS.crew import jobs_routes

    shop.close()
    path = shop.folder / "jobs.db"
    for end in ("", "-wal", "-shm"):
        Path(f"{path}{end}").unlink(missing_ok=True)
    mend = hurt(path)
    shop.open()  # the app starts
    assert shop.http.get("/app").status_code == 200 and shop.http.get("/crew/bots").status_code == 200
    for got in (
        shop.http.get("/crew/jobs"), shop.http.get("/crew/jobs/next"), shop.http.get("/crew/jobs/abc"), shop.http.post("/crew/jobs", json={"goal": "x"}), shop.http.post("/crew/jobs/abc/start", json={"seal": "x"}),
    ):  # fmt: skip
        assert (got.status_code, got.json()) == (503, {"detail": jobs_routes.CANNOT_OPEN})
    # A chat goes on, its helper is not offered what cannot work, and a chat can be deleted.
    shop.model.lead = ["Good morning."]
    assert shop.http.post(f"/crew/spaces/{shop.chat}/messages", json={"text": "Hello"}).status_code == 200
    end = time.monotonic() + 15
    while not [m for m in shop.crew.store.list_messages(shop.chat) if m["content"] == "Good morning."]:
        assert time.monotonic() < end
        time.sleep(0.02)
    offered = {t["function"]["name"] for t in shop.model.calls[-1][2].get("tools") or []}
    assert offered and not offered & {"plan_job", "job_state"}
    other = shop.http.post("/crew/bots", json={"name": "For a moment", "job": "Nothing."}).json()["id"]
    assert shop.http.delete(f"/crew/bots/{other}").status_code == 200
    # It may only have been in use for a moment, or somebody puts a good one back. Nobody has to start the app again.
    mend()
    for end_ in ("-wal", "-shm"):
        Path(f"{path}{end_}").unlink(missing_ok=True)
    assert shop.get()["jobs"] == []
    shop.model.plans, shop.model.turns = [{"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}], {"Ann": [[SAVED, "It is written."]]}
    assert shop.run("Write A.")["progress"] == {"done": 1, "all": 1}


def test_what_goes_on_after_a_start_cannot_stop_the_start(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever breaks in one part when the app comes up is logged, and the app comes up."""
    from CortexOS.crew import jobs

    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setattr(jobs.Jobs, "after_restart", lambda self: 1 / 0)
    here = Shop(tmp_path / "shop")
    try:
        assert here.http.get("/app").status_code == 200 and here.get()["jobs"] == []
    finally:
        here.close()
