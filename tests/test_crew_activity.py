"""The activity list only grows, tells the Cortex ledger, and never claims more than it checked.

The ledger here is a small stand-in for the port (``LedgerWriter``), plus one test on the
real one from ``packs.dms``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.audit import ledger_registry
from CortexOS.crew import activity, company
from CortexOS.crew.activity_routes import build_activity_router
from CortexOS.crew.store import CrewStore


class Ledger:
    """What the port promises, kept in memory."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.sound = True
        self.down = False

    def append(self, actor: str, event_type: str, payload: dict[str, Any], **_k: Any) -> None:
        if self.down:
            raise RuntimeError("ledger is down")
        self.entries.append(
            {"seq": len(self.entries), "actor": actor, "event_type": event_type,
             "payload": json.loads(json.dumps(payload))}
        )  # fmt: skip

    def verify(self, **_k: Any) -> dict[str, Any]:
        if self.down:
            raise RuntimeError("ledger is down")
        return {"ok": self.sound}

    def list_entries(self, *, from_seq: int = 0, limit: int = 100, event_type: Any = None, **_k: Any):
        found = [e for e in self.entries if e["seq"] >= from_seq and e["event_type"] == event_type]
        return found[:limit]


@pytest.fixture(autouse=True)
def _no_ledger() -> Iterator[None]:
    before = ledger_registry.registered_ledger()
    ledger_registry.clear_ledger()
    yield
    ledger_registry.clear_ledger()
    if before is not None:
        ledger_registry.register_ledger(before)


@pytest.fixture()
def ledger() -> Ledger:
    made = Ledger()
    ledger_registry.register_ledger(made)
    return made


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
    for name in ("lines_no_update", "lines_no_delete", "lines_no_replace"):
        db.execute(f"DROP TRIGGER {name}")
    for sql in statements:
        db.execute(sql)
    db.commit()
    db.close()


# -- it only grows ---------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE lines SET who = 'x'",
        "UPDATE lines SET seq = 99 WHERE seq = 1",
        "DELETE FROM lines",
        "DELETE FROM lines WHERE seq = 5",
        "INSERT OR REPLACE INTO lines VALUES (2, '', 'x', 'x', 'x', 'x', '{}', '')",
        "INSERT OR REPLACE INTO lines VALUES (9, '', 'x', 'x', 'x', 'x', '{}', 'r1')",
    ],
)
def test_the_file_refuses_a_change_or_a_delete(log, sql: str) -> None:
    log.record("a", "b", "c", ref="r1")
    _fill(log)
    before = log.lines()
    db = sqlite3.connect(log.path)
    with pytest.raises(sqlite3.DatabaseError, match="append only"):
        db.execute(sql)
    db.close()
    assert log.lines() == before


def test_many_writers_lose_no_line(tmp_path: Path, ledger: Ledger) -> None:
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
    got = activity.ActivityLog(tmp_path)
    assert not failed and got.lines()["total"] == 60
    assert got.verify()["ok"] is True


def test_a_spoiled_file_is_said_plainly(log, ledger: Ledger) -> None:
    _fill(log)
    log.path.write_bytes(b"not a database" * 100)
    got = log.verify()
    assert got["ok"] is False and "could not be read" in got["note"]
    with pytest.raises(activity.ActivityError):
        _fill(log, 1)


# -- without a ledger ----------------------------------------------------------------


def test_without_a_ledger_nothing_is_claimed(log, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_import() -> None:
        raise AssertionError("a pack must not be loaded for this")

    monkeypatch.setattr(ledger_registry, "_load_active_pack", no_import)
    _fill(log)
    clean = log.verify()
    assert clean["checked"] is False and clean["ok"] is None
    assert "cannot be detected" in clean["note"]
    _tamper(log.path, "UPDATE lines SET who = 'mallory' WHERE seq = 3")
    assert log.verify() == clean  # it really cannot tell
    assert {r["ledger"] for r in log.lines()["items"]} == {"none"}
    assert log.lines()["ledger_failed"] == 0


# -- with a ledger ---------------------------------------------------------------------


def test_each_line_goes_to_the_ledger_as_names_and_counts(log, ledger: Ledger) -> None:
    row = log.record("helper:Ann", "read", "sales.csv", "ok", {"rows": 12, "tables": ["a"], "why": "a sentence"})
    assert row["ledger"] == "ok" and row["detail"]["why"] == "a sentence"
    entry = ledger.entries[0]
    assert (entry["actor"], entry["event_type"]) == ("helper:Ann", "crew.activity")
    assert entry["payload"]["detail"] == {"rows": 12, "tables": ["a"]}
    assert "a sentence" not in json.dumps(ledger.entries)
    got = log.verify()
    assert got["checked"] is True and got["ok"] is True and got["not_in_ledger"] == 0
    assert "could still hide a change" in got["note"]
    assert "proven" not in got["note"] and "proof" not in got["note"]


def test_a_ledger_failure_is_kept_marked_and_counted(log, ledger: Ledger) -> None:
    _fill(log, 2)
    ledger.down = True
    assert log.record("person", "add", "x")["ledger"] == "failed"
    got = log.lines(who="nobody")
    assert got["items"] == [] and got["ledger_failed"] == 1
    assert log.lines()["items"][0]["ledger"] == "failed"
    down = log.verify()
    assert down["checked"] is False and down["ok"] is None
    ledger.down = False
    back = log.verify()
    assert back["ok"] is True and back["not_in_ledger"] == 1 and "1 lines are not" in back["note"]


def test_a_stop_before_the_ledger_answered_shows_as_pending(log, ledger: Ledger, monkeypatch) -> None:
    def stopped(*_a: Any, **_k: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(ledger, "append", stopped)
    with pytest.raises(KeyboardInterrupt):
        log.record("person", "add", "x")
    got = log.lines()
    assert got["items"][0]["ledger"] == "pending" and got["ledger_pending"] == 1


@pytest.mark.parametrize("column", ["at", "who", "action", "subject", "result", "detail", "ref"])
def test_an_edit_in_any_column_is_found(log, ledger: Ledger, column: str) -> None:
    _fill(log)
    _tamper(log.path, f"UPDATE lines SET {column} = 'x' WHERE seq = 3")
    got = log.verify()
    assert got["ok"] is False and got["problems"] == ["Line 3 is not as the ledger has it."]


def test_removed_lines_are_found_also_at_the_end(log, ledger: Ledger) -> None:
    _fill(log)
    _tamper(log.path, "DELETE FROM lines WHERE seq IN (2, 5)", "DELETE FROM marks")
    _fill(log, 1)
    assert log.verify()["problems"] == [
        "Line 2 is in the ledger but not here.",
        "Line 5 is in the ledger but not here.",
    ]


def test_a_new_file_in_place_of_the_old_one_is_found(log, ledger: Ledger, tmp_path: Path) -> None:
    _fill(log)
    log.path.unlink()
    got = log.verify()
    assert got["ok"] is False and "5 lines of an earlier list" in got["problems"][0]
    # Another Crew folder on the same ledger is not a problem.
    other = activity.ActivityLog(tmp_path / "other")
    _fill(other, 1)
    assert other.verify()["ok"] is True


def test_a_line_the_ledger_lost_is_found(log, ledger: Ledger) -> None:
    _fill(log)
    ledger.entries.pop(2)
    assert log.verify()["problems"] == ["Line 3 was sent to the ledger but is not in it."]


def test_a_ledger_that_fails_its_own_check_is_not_ok(log, ledger: Ledger) -> None:
    _fill(log)
    ledger.sound = False
    assert log.verify()["problems"] == ["The ledger's own check did not pass."]


def test_every_page_of_the_ledger_is_read(log, ledger: Ledger, monkeypatch) -> None:
    monkeypatch.setattr(activity, "LEDGER_PAGE", 2)
    _fill(log, 7)
    assert log.verify()["ok"] is True
    _tamper(log.path, "UPDATE lines SET who = 'x' WHERE seq = 7")
    assert log.verify()["ok"] is False


def test_with_the_real_ledger(log, tmp_path: Path, monkeypatch) -> None:
    from packs.dms.audit import ledger as real

    monkeypatch.setenv("DMS_OPS_DB", str(tmp_path / "ops.db"))
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    ledger_registry.register_ledger(real)
    real.append("someone", "other.event", {"n": 1})
    _fill(log)
    assert log.verify()["ok"] is True
    db = sqlite3.connect(tmp_path / "ops.db")
    db.execute("UPDATE dms_audit_ledger SET payload = replace(payload, 'D-2', 'D-9')")
    db.commit()
    db.close()
    assert log.verify()["problems"] == ["The ledger's own check did not pass."]


def test_company_changes_reach_the_ledger_without_their_text(tmp_path: Path, ledger: Ledger) -> None:
    store = company.CompanyStore(tmp_path)
    store.create("notes", {"text": "SECRET salary talk"}, "person")
    assert ledger.entries[0]["payload"]["subject"] == "note N-1"
    assert "SECRET" not in json.dumps(ledger.entries)
    store.close()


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
    assert log.lines()["total"] == 1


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
    assert http.get("/crew/activity/verify").json()["checked"] is False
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
