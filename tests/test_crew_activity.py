"""The activity log finds edits, gaps and a cut end, and says what it cannot find."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import activity
from CortexOS.crew.activity_routes import build_activity_router
from CortexOS.crew.store import CrewStore


@pytest.fixture()
def log(tmp_path: Path) -> activity.ActivityLog:
    return activity.ActivityLog(tmp_path)


@pytest.fixture()
def store(tmp_path: Path):
    made = CrewStore(tmp_path / "crew.db")
    yield made
    made.close()


@pytest.fixture()
def http(tmp_path: Path, store: CrewStore, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path), store=store)
    app.include_router(build_activity_router(crew))
    return TestClient(app)


def _fill(log: activity.ActivityLog, n: int = 5) -> None:
    for i in range(n):
        log.record("person", "change", f"deal D-{i + 1}", "ok", {"changed": ["stage"]})


def _tamper(path: Path, *statements: str) -> None:
    """What somebody with the file and a SQLite tool can do."""
    db = sqlite3.connect(path)
    db.execute("DROP TRIGGER IF EXISTS lines_no_update")
    db.execute("DROP TRIGGER IF EXISTS lines_no_delete")
    for sql in statements:
        db.execute(sql)
    db.commit()
    db.close()


def _said(result: dict[str, Any]) -> str:
    return " ".join(p["what"] for p in result["problems"])


# -- the chain -----------------------------------------------------------------


def test_a_clean_log_is_ok_and_names_its_limits(log) -> None:
    assert log.verify()["ok"] is True
    _fill(log)
    got = log.verify()
    assert got["ok"] is True and got["lines"] == 5 and got["head"]["seq"] == 5
    assert any("both log files" in line for line in got["cannot_detect"])


@pytest.mark.parametrize("column", ["at", "who", "action", "subject", "result", "detail", "ref"])
def test_an_edit_in_any_column_is_found(log, column: str) -> None:
    _fill(log)
    _tamper(log.path, f"UPDATE lines SET {column} = 'x' WHERE seq = 3")
    got = log.verify()
    assert got["ok"] is False
    assert got["problems"] == [
        {"seq": 3, "what": "This line was changed after it was written."}
    ]


def test_an_edit_with_its_own_hash_redone_is_still_found(log) -> None:
    _fill(log)
    db = sqlite3.connect(log.path)
    db.row_factory = sqlite3.Row
    row = {**dict(db.execute("SELECT * FROM lines WHERE seq = 3").fetchone()), "who": "mallory"}
    db.close()
    _tamper(log.path, f"UPDATE lines SET who = 'mallory', hash = '{activity._hash(row)}' WHERE seq = 3")
    got = log.verify()
    assert got["ok"] is False and got["problems"][0]["seq"] == 4


def test_a_line_taken_from_the_middle_is_found(log) -> None:
    _fill(log)
    _tamper(log.path, "DELETE FROM lines WHERE seq = 3")
    assert "missing between 2 and 4" in _said(log.verify())


def test_a_line_taken_from_the_middle_and_renumbered_is_found(log) -> None:
    _fill(log)
    _tamper(
        log.path,
        "DELETE FROM lines WHERE seq = 3",
        "UPDATE lines SET seq = 3 WHERE seq = 4",
        "UPDATE lines SET seq = 4 WHERE seq = 5",
    )
    assert log.verify()["ok"] is False


def test_a_cut_end_is_found_and_a_new_line_does_not_hide_it(log) -> None:
    _fill(log)
    _tamper(log.path, "DELETE FROM lines WHERE seq > 3")
    assert "Lines 4 to 5 were removed from the end" in _said(log.verify())
    _fill(log, 4)
    got = log.verify()
    assert got["ok"] is False and got["head"]["seq"] == 7
    assert "Lines 4 to 5 were removed from the end" in _said(got)


def test_a_line_added_by_hand_is_found(log) -> None:
    _fill(log, 2)
    db = sqlite3.connect(log.path)
    db.row_factory = sqlite3.Row
    last = dict(db.execute("SELECT * FROM lines WHERE seq = 2").fetchone())
    row = {**last, "seq": 3, "prev": last["hash"], "who": "mallory"}
    row["hash"] = activity._hash(row)
    marks = ", ".join("?" * len(row))
    db.execute(f"INSERT INTO lines ({', '.join(row)}) VALUES ({marks})", list(row.values()))
    db.commit()
    db.close()
    assert "Lines after 2 were not added by this app" in _said(log.verify())


@pytest.mark.parametrize("which", ["path", "head_path"])
def test_losing_one_file_is_found(log, which: str) -> None:
    _fill(log)
    getattr(log, which).unlink()
    assert log.verify()["ok"] is False
    _fill(log, 1)
    assert log.verify()["ok"] is False


def test_the_stated_blind_spots_are_real(log) -> None:
    """If this fails, the log finds more than it says: change LIMITS."""
    _fill(log)
    log.path.unlink()
    log.head_path.unlink()
    assert log.verify()["ok"] is True


def test_a_spoiled_file_is_a_problem_not_a_crash(log) -> None:
    _fill(log)
    log.path.write_bytes(b"not a database" * 100)
    got = log.verify()
    assert got["ok"] is False and "could not be read" in _said(got)
    with pytest.raises(activity.ActivityError):
        _fill(log, 1)


def test_the_app_itself_cannot_change_or_delete_a_line(log) -> None:
    _fill(log)
    db = sqlite3.connect(log.path)
    for sql in ("UPDATE lines SET who = 'x'", "DELETE FROM lines"):
        with pytest.raises(sqlite3.DatabaseError, match="append only"):
            db.execute(sql)
    db.close()


def test_many_writers_make_one_unbroken_chain(tmp_path: Path) -> None:
    failed: list[Exception] = []

    def work(n: int) -> None:
        own = activity.ActivityLog(tmp_path)  # as a second process would
        try:
            for i in range(10):
                own.record(f"w{n}", "add", str(i))
        except Exception as exc:  # noqa: BLE001 - shown by the assert below
            failed.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = activity.ActivityLog(tmp_path).verify()
    assert not failed and got["ok"] is True and got["lines"] == 60


# -- what a line holds -----------------------------------------------------------


def test_private_text_is_left_out_and_counted(log) -> None:
    row = log.record(
        "helper:Ann",
        "read\nfile",
        "sales.csv",
        detail={"rows": 12, "body": "Dear Bob", "api_key": "k-1", "messageText": "hi", "why": "x" * 999},
    )
    assert row["action"] == "read file"
    assert row["detail"]["rows"] == 12 and row["detail"]["left_out"] == 3
    assert len(row["detail"]["why"]) == activity.LABEL_CHARS
    raw = log.path.read_bytes()
    assert b"Dear Bob" not in raw and b"k-1" not in raw


def test_the_same_ref_is_written_once(log) -> None:
    first = log.record("a", "b", "c", ref="r1")
    assert log.record("a", "b", "other", ref="r1") == first
    assert log.verify()["lines"] == 1


def test_a_line_needs_somebody(log) -> None:
    with pytest.raises(activity.ActivityError):
        log.record(" ", "add", "x")


def test_filters_pages_and_hostile_text(log) -> None:
    evil = "x' OR 1=1; DROP TABLE lines; --"
    _fill(log, 3)
    log.record(evil, "add", "\ud800 <script>")
    assert [r["who"] for r in log.lines(who=evil)["items"]] == [evil]
    assert log.lines(who="' OR '1'='1")["total"] == 0
    page = log.lines(limit=2)
    assert [r["seq"] for r in page["items"]] == [4, 3] and page["total"] == 4
    assert [r["seq"] for r in log.lines(limit=2, before=3)["items"]] == [2, 1]
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    assert log.lines(since=tomorrow)["total"] == 0
    with pytest.raises(activity.ActivityError):
        log.lines(since="yesterday")
    assert log.verify()["ok"] is True


# -- cost --------------------------------------------------------------------------


def _run(store: CrewStore, space: str, days_ago: int, **by_route: tuple[int, int, int]) -> None:
    slots = {
        m: {"llm_calls": c, "prompt_tokens": i, "completion_tokens": o, "cost_usd": 9.9}
        for m, (c, i, o) in by_route.items()
    }
    stats = {
        "llm_calls": sum(s["llm_calls"] for s in slots.values()),
        "prompt_tokens": sum(s["prompt_tokens"] for s in slots.values()),
        "completion_tokens": sum(s["completion_tokens"] for s in slots.values()),
        "by_route": slots,
    }
    run = store.create_run(space)
    store.update_run(run["id"], status="done", stats=stats)
    when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    store._db.execute("UPDATE runs SET started_at = ? WHERE id = ?", (when, run["id"]))
    store._db.commit()


def test_cost_by_helper_and_day_without_a_price(log, store) -> None:
    ann, bob = store.create_space("Ann")["id"], store.create_space("Bob")["id"]
    _run(store, ann, 0, m1=(2, 1000, 200))
    _run(store, bob, 1, m1=(1, 50, 5))
    _run(store, bob, 40, m1=(9, 9999, 9999))
    got = log.cost(store, days=7, tz="UTC")
    assert [(h["name"], h["calls"], h["tokens"]) for h in got["by_helper"]] == [
        ("Ann", 2, 1200),
        ("Bob", 1, 55),
    ]
    assert len(got["by_day"]) == 7
    assert [d["tokens"] for d in got["by_day"]][-2:] == [55, 1200]
    assert got["total"]["tokens"] == 1255
    assert got["total"]["money"] == {
        "amount": None, "currency": None, "complete": False, "note": "no price set",
    }  # fmt: skip


def test_money_is_exact_and_says_when_it_is_not_whole(log, store) -> None:
    ann = store.create_space("Ann")["id"]
    _run(store, ann, 0, m1=(1, 1_000_000, 500_000), m2=(1, 300, 0), quiet=(4, 0, 0))
    log.set_price(currency="usd", in_per_million="0.10", out_per_million="0.20", model="m1")
    money = log.cost(store, days=1, tz="UTC")["total"]["money"]
    assert money["amount"] == "0.2000" and money["currency"] == "USD"
    assert money["complete"] is False
    assert "300 tokens" in money["note"] and "4 calls" in money["note"]


def test_only_unpriced_use_is_missing_not_zero(log, store) -> None:
    _run(store, store.create_space("Ann")["id"], 0, m2=(1, 300, 0))
    log.set_price(currency="USD", in_per_million="1", out_per_million="1", model="m1")
    assert log.cost(store, days=1, tz="UTC")["total"]["money"]["amount"] is None


def test_a_damaged_usage_row_is_counted(log, store) -> None:
    run = store.create_run(store.create_space("Ann")["id"])
    store._db.execute("UPDATE runs SET stats = '[1]' WHERE id = ?", (run["id"],))
    assert log.cost(store, days=1)["unread_runs"] == 1


@pytest.mark.parametrize("bad", [0.1, "1e3", "-1", "", None, True, "NaN"])
def test_a_price_is_decimal_text(log, bad: Any) -> None:
    with pytest.raises(activity.ActivityError):
        log.set_price(currency="USD", in_per_million=bad, out_per_million="1")
    assert log.prices()["prices"] == []


def test_prices_share_one_currency(log) -> None:
    log.set_price(currency="USD", in_per_million="1", out_per_million="1")
    with pytest.raises(activity.ActivityError, match="USD"):
        log.set_price(currency="SGD", in_per_million="1", out_per_million="1", model="m1")
    log.clear_prices()
    log.set_price(currency="SGD", in_per_million="1", out_per_million="1", model="m1")


# -- over HTTP -----------------------------------------------------------------------


def test_routes(http: TestClient) -> None:
    body = {"currency": "USD", "in_per_million": "2.50", "out_per_million": "10"}
    assert http.put("/crew/activity/price", json=body).json()["prices"][0]["model"] == "*"
    got = http.get("/crew/activity").json()
    assert got["items"][0]["action"] == "set price"
    assert http.get("/crew/activity/").json() == got
    assert http.get("/crew/activity/verify").json()["ok"] is True
    assert http.get("/crew/activity/cost?days=3").json()["total"]["money"]["amount"] == "0.0000"
    assert http.get("/crew/activity/cost?tz=Mars/Base").status_code == 422
    assert http.get("/crew/activity?since=nope").status_code == 422
    assert http.put("/crew/activity/price", json={**body, "in_per_million": 2.5}).status_code == 422
    assert http.put("/crew/activity/price", json={**body, "x": 1}).status_code == 422
    assert http.delete("/crew/activity/price").json()["prices"] == []


def test_there_is_no_route_that_writes_a_line(http: TestClient) -> None:
    for method in ("post", "patch", "delete"):
        assert getattr(http, method)("/crew/activity").status_code == 405


def test_customer_mode_only(http: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "")
    assert http.get("/crew/activity").status_code == 404


def test_record_uses_the_configured_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(activity, "_log", None)
    activity.configure(tmp_path / "here")
    activity.record("person", "make deck", "deck.pptx", "ok", {"slides": 6})
    row = activity.default_log().lines()["items"][0]
    assert json.dumps(row["detail"]) == '{"slides": 6}'
    assert (tmp_path / "here" / "activity.db").is_file()
