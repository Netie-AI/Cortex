"""The plan in the record: old files, one truth for links, trying and keeping, files, and helper tools."""

from __future__ import annotations

import io
import json
import re
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import activity, company, plan, plan_book, plan_files
from CortexOS.crew.activity_routes import build_activity_router
from CortexOS.crew.company_routes import build_company_router
from CortexOS.crew.plan_routes import build_plan_router

MON = "2027-01-04"


@pytest.fixture(autouse=True)
def _customer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.delenv(company.DEMO_FLAG, raising=False)
    monkeypatch.setattr(company, "_store", None)
    monkeypatch.setattr(activity, "_log", None)
    monkeypatch.setattr(plan_book, "_today", lambda: date(2027, 1, 6))
    monkeypatch.setattr(plan_book.PlanBook.__init__, "__defaults__", (lambda: date(2027, 1, 6),))


@pytest.fixture()
def http(tmp_path: Path) -> Iterator[TestClient]:
    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path), store=None)
    app.include_router(build_activity_router(crew))
    app.include_router(build_company_router(crew))
    app.include_router(build_plan_router(crew))
    yield TestClient(app)
    company.default_store().close()


def _add(http: TestClient, kind: str, **fields: Any) -> dict[str, Any]:
    res = http.post(f"/crew/company/{kind}", json=fields)
    assert res.status_code == 201, res.text
    return res.json()


def _refit(http: TestClient) -> str:
    """Strip 3 days, then Paint 5 and Wire 2, then Move in."""
    job = _add(http, "projects", title="Shop refit")["id"]
    _add(http, "tasks", title="Strip", project_id=job, days=3, start_on=MON)
    _add(http, "tasks", title="Paint", project_id=job, days=5, blocked_by=["T-1"])
    _add(http, "tasks", title="Wire", project_id=job, days=2, blocked_by=["T-1"])
    _add(http, "tasks", title="Move in", project_id=job, days=1, blocked_by=["T-2", "T-3"])
    return job


def _plan(http: TestClient, query: str = "") -> dict[str, Any]:
    res = http.get("/crew/schedule" + query)
    assert res.status_code == 200, res.text
    return res.json()


def _by_id(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["id"]: t for t in page["tasks"]}


def _task(http: TestClient, rid: str) -> dict[str, Any]:
    return http.get(f"/crew/company/tasks/{rid}").json()


# -- old records -------------------------------------------------------------------


def _old_file(folder: Path) -> None:
    """A company.db as the version before the plan wrote it."""
    db = sqlite3.connect(folder / "company.db")
    db.executescript("""
        CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE counters (kind TEXT PRIMARY KEY, last INTEGER NOT NULL);
        CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, who TEXT NOT NULL, action TEXT NOT NULL,
            kind TEXT NOT NULL, record_id TEXT NOT NULL, before TEXT, after TEXT NOT NULL, undoes INTEGER, undone_by INTEGER,
            logged INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE tasks (id TEXT PRIMARY KEY, num INTEGER NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
            created_by TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NOT NULL, deleted_at TEXT, title TEXT, detail TEXT,
            status TEXT, priority INTEGER NOT NULL, due_on TEXT, owner TEXT, account_id TEXT, deal_id TEXT, project_id TEXT,
            blocked_by TEXT, source TEXT);
        INSERT INTO counters VALUES ('tasks', 2);
    """)
    at = "2026-12-01T00:00:00+00:00"
    for n, title, blocked in ((1, "Old one", "[]"), (2, "Old two", '["T-1"]')):
        db.execute(
            "INSERT INTO tasks VALUES (?, ?, 1, ?, 'person', ?, 'person', NULL, ?, NULL, 'todo', 0, NULL, NULL, NULL, NULL, NULL, ?, NULL)",
            (f"T-{n}", n, at, at, title, blocked),
        )
        row = {"kind": "tasks", "id": f"T-{n}", "version": 1, "created_at": at, "created_by": "person", "updated_at": at, "updated_by": "person",
               "deleted_at": None, "title": title, "detail": None, "status": "todo", "priority": 0, "due_on": None, "owner": None,
               "account_id": None, "deal_id": None, "project_id": None, "blocked_by": json.loads(blocked), "source": None}  # fmt: skip
        db.execute(
            "INSERT INTO history (at, who, action, kind, record_id, before, after, logged) VALUES (?, 'person', 'create', 'tasks', ?, NULL, ?, 1)",
            (at, f"T-{n}", json.dumps(row)),
        )
    db.commit()
    db.close()


def test_an_old_record_opens_keeps_its_rows_and_can_still_be_undone(tmp_path: Path) -> None:
    _old_file(tmp_path)
    store = company.CompanyStore(tmp_path)
    two = store.get("tasks", "T-2")
    assert two["title"] == "Old two" and two["version"] == 1 and two["blocked_by"] == ["T-1"]
    assert two["links"] == [{"task": "T-1", "type": "FS", "lag": 0}] and two["days"] is None and two["milestone"] is False
    assert [h["can_undo"] for h in store.history(kind="tasks")["items"]] == [True, True]
    changed = store.update("tasks", "T-2", {"days": 4}, 1, "person")
    assert changed["days"] == 4
    store.close()
    again = company.CompanyStore(tmp_path)  # a second opening changes nothing
    assert again.get("tasks", "T-2") == changed
    assert again.undo(3, "person")["record"]["days"] is None
    assert again.undo(2, "person")["record"]["deleted_at"], "the change from before the plan"
    again.close()


def test_a_list_changed_by_an_older_program_wins_and_kept_links_keep_their_kind(tmp_path: Path) -> None:
    store = company.CompanyStore(tmp_path)
    for n in range(4):
        store.create("tasks", {"title": f"t{n}"}, "person")
    store.update("tasks", "T-4", {"links": [{"task": "T-1", "type": "SS", "lag": 2}, {"task": "T-2"}]}, 1, "person")
    store.close()
    db = sqlite3.connect(tmp_path / "company.db")
    db.execute("UPDATE tasks SET blocked_by = '[\"T-1\", \"T-3\"]' WHERE id = 'T-4'")
    db.commit()
    db.close()
    store = company.CompanyStore(tmp_path)
    assert store.get("tasks", "T-4")["links"] == [{"task": "T-1", "type": "SS", "lag": 2}, {"task": "T-3", "type": "FS", "lag": 0}]
    store.close()


# -- the list, blocked_by and the plan say the same -----------------------------------


def _agree(http: TestClient) -> None:
    """Every place that tells what waits for what, compared."""
    rows = {t["id"]: t for t in http.get("/crew/company/tasks?limit=200").json()["items"]}
    page = _plan(http)
    drawn: dict[str, set[tuple[str, str, int]]] = {i: set() for i in rows}
    for k in page["links"]:
        drawn[k["succ"]].add((k["pred"], k["type"], k["lag"]))
    db = company.default_store()._db
    for rid, row in rows.items():
        kept = {(r[0], r[1], r[2]) for r in db.execute("SELECT pred, type, lag FROM plan_links WHERE succ = ?", (rid,))}
        assert set(row["blocked_by"]) == {k["task"] for k in row["links"]} == {p for p, _, _ in kept}
        assert kept == {(k["task"], k["type"], k["lag"]) for k in row["links"]}
        assert drawn[rid] == {k for k in kept if k[0] in rows}
        if rid in _by_id(page):
            seen = _by_id(page)[rid]
            assert (seen["progress"] == 100) == (row["status"] == "done"), rid
            assert (seen["name"], seen["due_on"], seen["version"]) == (row["title"], row["due_on"], row["version"])


def test_edits_from_the_list_and_from_the_plan_always_agree(http) -> None:
    _refit(http)
    _agree(http)

    def patch(rid: str, **fields: Any) -> dict[str, Any]:
        res = http.patch(f"/crew/company/tasks/{rid}", json={"version": _task(http, rid)["version"], **fields})
        assert res.status_code == 200, res.text
        _agree(http)
        return res.json()

    def keep(rid: str, **fields: Any) -> list[int]:
        res = http.post("/crew/schedule/keep", json={"changes": [{"id": rid, "version": _task(http, rid)["version"], **fields}]})
        assert res.status_code == 200, res.text
        _agree(http)
        return res.json()["history_ids"]

    done = keep("T-4", links=[{"task": "T-2", "type": "FF", "lag": 3}, {"task": "T-3"}, {"task": "T-1", "type": "SS"}])
    assert _task(http, "T-4")["blocked_by"] == ["T-2", "T-3", "T-1"]
    # The list takes one away: the others keep their kind and lag.
    assert patch("T-4", blocked_by=["T-2", "T-1"])["links"] == [{"task": "T-2", "type": "FF", "lag": 3}, {"task": "T-1", "type": "SS", "lag": 0}]
    assert patch("T-4", blocked_by=[])["links"] == []
    patch("T-4", blocked_by=["T-3"])
    assert patch("T-2", status="done")["status"] == "done"
    keep("T-2", progress=40)
    assert _task(http, "T-2")["status"] == "doing"
    keep("T-2", progress=100)
    assert _task(http, "T-2")["status"] == "done"
    assert patch("T-2", status="todo")["progress"] is None
    keep("T-3", milestone=True)
    assert _task(http, "T-3")["days"] == 0
    keep("T-3", days=3)
    assert _task(http, "T-3")["milestone"] is False
    # Undo, from the history the list uses.
    for entry in http.get("/crew/company/history?kind=tasks&record_id=T-4&limit=3").json()["items"]:
        if entry["can_undo"]:
            assert http.post(f"/crew/company/history/{entry['id']}/undo").status_code == 200
            _agree(http)
    assert http.delete("/crew/company/tasks/T-1").status_code == 200
    page = _plan(http)
    assert "T-1" not in _by_id(page) and any("waits for T-1, which was deleted" in p for p in page["problems"])
    assert done


def test_a_loop_is_refused_by_name_from_both_sides_and_nothing_is_kept(http) -> None:
    _refit(http)
    one = _task(http, "T-1")
    res = http.patch("/crew/company/tasks/T-1", json={"version": one["version"], "blocked_by": ["T-4"]})
    assert res.status_code == 422 and all(n in res.json()["detail"] for n in ("Strip (T-1)", "Move in (T-4)"))
    for path in ("what-if", "keep"):
        res = http.post(f"/crew/schedule/{path}", json={"changes": [{"id": "T-1", "version": one["version"], "links": [{"task": "T-4", "type": "SS"}]}]})
        assert res.status_code == 422
        said = res.json()["detail"]
        assert set(said["loop"]) >= {"T-1", "T-4"} and "Strip (T-1)" in said["message"]
    assert _task(http, "T-1") == one


# -- trying, keeping, taking back --------------------------------------------------------


def test_a_try_tells_what_moves_and_writes_nothing_until_kept(http) -> None:
    job = _refit(http)
    page = _plan(http, f"?project_id={job}")
    assert (page["start"], page["finish"], page["path"]) == (MON, "2027-01-14", ["T-1", "T-2", "T-4"])
    assert _by_id(page)["T-3"]["total_float"] == 3 and _by_id(page)["T-4"]["why"] == "Starts when Paint is finished."
    paint = _task(http, "T-2")
    change = {"project_id": job, "changes": [{"id": "T-2", "version": paint["version"], "days": 8}]}
    tried = http.post("/crew/schedule/what-if", json=change).json()
    assert tried["diff"]["sentence"] == "This moves the finish from 14 Jan to 19 Jan."
    assert [m["id"] for m in tried["diff"]["moved"]] == ["T-2", "T-4"]
    assert _by_id(tried["plan"])["T-3"]["total_float"] == 6
    assert _plan(http, f"?project_id={job}")["finish"] == "2027-01-14" and _task(http, "T-2") == paint
    kept = http.post("/crew/schedule/keep", json=change).json()
    assert kept["diff"]["sentence"] == tried["diff"]["sentence"]
    assert _plan(http, f"?project_id={job}")["finish"] == "2027-01-19"
    assert http.post("/crew/schedule/keep", json=change).status_code == 409, "the same change against an old row"
    assert http.post("/crew/schedule/undo", json={"history_ids": kept["history_ids"]}).json()["ok"]
    assert _plan(http, f"?project_id={job}")["finish"] == "2027-01-14"


def test_many_changes_are_kept_all_or_none_and_a_link_can_be_turned_round(http) -> None:
    job = _refit(http)
    one, two, three = (_task(http, f"T-{n}") for n in (1, 2, 3))
    turned = [
        {"id": "T-1", "version": one["version"], "links": [{"task": "T-2"}]},
        {"id": "T-2", "version": two["version"], "links": []},
    ]
    stale = [*turned, {"id": "T-3", "version": three["version"] + 5, "days": 9}]
    assert http.post("/crew/schedule/keep", json={"project_id": job, "changes": stale}).status_code == 409
    assert _task(http, "T-1") == one
    res = http.post("/crew/schedule/keep", json={"project_id": job, "changes": turned})
    assert res.status_code == 200 and _task(http, "T-1")["blocked_by"] == ["T-2"]
    assert http.post("/crew/schedule/undo", json={"history_ids": res.json()["history_ids"]}).status_code == 200
    assert _task(http, "T-1")["blocked_by"] == [] and _task(http, "T-2")["blocked_by"] == ["T-1"]
    _agree(http)


def test_two_projects_have_the_same_dates_on_every_page(http) -> None:
    job = _refit(http)
    other = _add(http, "projects", title="Opening")["id"]
    _add(http, "tasks", title="Invite", project_id=other, days=2, links=[{"task": "T-2", "type": "FS", "lag": 1}])
    _add(http, "tasks", title="Loose, not planned")
    whole, first, second = _by_id(_plan(http)), _by_id(_plan(http, f"?project_id={job}")), _by_id(_plan(http, f"?project_id={other}"))
    assert set(whole) == {"T-1", "T-2", "T-3", "T-4", "T-5"} and _plan(http)["not_planned"] == 1
    assert second["T-2"]["outside"] is True and first["T-5"]["outside"] is True
    for page in (first, second):
        for rid, t in page.items():
            assert {k: v for k, v in t.items() if k != "outside"} == {k: v for k, v in whole[rid].items() if k != "outside"}


def test_holidays_and_start_move_the_plan_and_the_start_does_not_drift(http, monkeypatch) -> None:
    job = _add(http, "projects", title="Drift")["id"]
    _add(http, "tasks", title="A", project_id=job, days=2)
    assert _plan(http, f"?project_id={job}")["start"] == "2027-01-06", "today, until somebody keeps something"
    row = _task(http, "T-1")
    http.post("/crew/schedule/keep", json={"project_id": job, "changes": [{"id": "T-1", "version": row["version"], "days": 3}]})
    page = _plan(http, f"?project_id={job}")
    assert page["start_chosen"] and page["finish"] == "2027-01-08"
    tried = http.post("/crew/schedule/what-if", json={"project_id": job, "calendar": {"holidays": [{"on": "2027-01-07", "name": "Closed"}]}}).json()
    assert tried["diff"]["sentence"] == "This moves the finish from 8 Jan to 11 Jan."
    assert http.put("/crew/schedule/calendar", json={"holidays": [{"on": "2027-01-07", "name": "Closed"}]}).status_code == 200
    assert _plan(http, f"?project_id={job}")["finish"] == "2027-01-11"
    assert http.post("/crew/schedule/keep", json={"project_id": job, "start": "2027-02-01"}).status_code == 200
    assert _plan(http, f"?project_id={job}")["finish"] == "2027-02-03"
    for bad in ({"workdays": []}, {"workdays": [9]}, {"holidays": [{"on": "7 Jan"}]}, {"x": 1}):
        assert http.put("/crew/schedule/calendar", json=bad).status_code == 422, bad


def test_a_kept_plan_is_there_to_compare_with(http) -> None:
    job = _refit(http)
    kept = http.post("/crew/schedule/baselines", json={"project_id": job, "name": "As agreed"})
    assert kept.status_code == 201
    row = _task(http, "T-2")
    http.post("/crew/schedule/keep", json={"project_id": job, "changes": [{"id": "T-2", "version": row["version"], "days": 9}]})
    page = _plan(http, f"?project_id={job}&baseline={kept.json()['id']}")
    assert page["baseline"]["finish"] == "2027-01-14" and page["finish"] == "2027-01-20"
    assert page["baseline"]["tasks"]["T-2"] == ["2027-01-07", "2027-01-13"]
    assert http.delete(f"/crew/schedule/baselines/{kept.json()['id']}").json()["ok"]
    assert http.get(f"/crew/schedule?project_id={job}&baseline={kept.json()['id']}").status_code == 404


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"days": 1.5}, "whole number"), ({"days": -1}, "whole number"), ({"days": True}, "whole number"), ({"progress": 101}, "whole number"),
        ({"milestone": "yes"}, "true or false"), ({"milestone": True, "days": 2}, "takes no days"), ({"links": [{"task": "T-1"}]}, "wait"),
        ({"links": [{"task": "T-99"}]}, "no task T-99"), ({"links": [{"task": "T-2", "type": "XX"}]}, "one of"), ({"links": [{"task": "T-2", "lag": 1.5}]}, "whole days"),
        ({"links": "T-2"}, "list"), ({"start_on": "4/1/2027"}, "real date"), ({"start_on": "1066-01-01"}, "1990"), ({"status": "done"}, "cannot be changed here"),
    ],
)  # fmt: skip
def test_a_wrong_change_is_refused_in_plain_words(http, change: dict[str, Any], says: str) -> None:
    _refit(http)
    before = _task(http, "T-1")
    for path in ("what-if", "keep"):
        res = http.post(f"/crew/schedule/{path}", json={"changes": [{"id": "T-1", "version": before["version"], **change}]})
        assert res.status_code == 422 and says in str(res.json()["detail"]), res.text
    assert _task(http, "T-1") == before


def test_nothing_is_offered_outside_customer_mode_or_to_another_site(http, monkeypatch) -> None:
    assert http.get("/crew/schedule", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    monkeypatch.setenv("CREW_AUDIENCE", "")
    assert http.get("/crew/schedule").status_code == 404
    assert plan_book.run_tool("plan_read", {}, "Planner").startswith("DENIED")


# -- files --------------------------------------------------------------------------------


def _import(http: TestClient, name: str, data: bytes, job: str = "") -> Any:
    return http.post(f"/crew/schedule/import?filename={name}&project_id={job}", content=data)


def test_a_csv_is_shown_first_then_added_when_accepted(http) -> None:
    job = _add(http, "projects", title="From Excel")["id"]
    text = "ID,Task name,Duration,Predecessors,Colour\n1,Dig,3 days,,red\n2,Pour,2.5,1FS+2,\n3,Cure,1w,2SS,\n4,Handover,0,\"3FF+1, 2FS-1d, 9\",\n5,,4,,\n"
    res = _import(http, "plan.csv", text.encode(), job).json()
    told = " ".join(res["problems"])
    assert "rounded up to 3" in told and "waits for 9" in told and "Colour" in told and res["left_out"] == 1
    assert res["proposal"]["new"] == 4 and http.get("/crew/company/tasks").json()["total"] == 0
    assert res["proposal"]["plan"]["finish"] and _plan(http)["proposals"][0]["title"] == "plan.csv"
    assert _yes(http, res['proposal']['id']).status_code == 200
    assert _yes(http, res['proposal']['id']).status_code == 409, "once only"
    last = next(t for t in http.get("/crew/company/tasks").json()["items"] if t["title"] == "Handover")
    assert last["milestone"] and last["links"] == [{"task": "T-3", "type": "FF", "lag": 1}, {"task": "T-2", "type": "FS", "lag": -1}]
    _agree(http)


@pytest.mark.parametrize("form", ["csv", "xlsx", "xml"])
def test_a_plan_saved_and_read_back_is_the_same_plan(http, form: str) -> None:
    job = _refit(http)
    _add(http, "tasks", title="=Open, \"day\" <1>", project_id=job, milestone=True, due_on="2027-02-01", start_on="2027-01-20",
         links=[{"task": "T-4", "type": "FF", "lag": 2}, {"task": "T-3", "type": "SF", "lag": -1}, {"task": "T-2", "type": "SS", "lag": 4}])  # fmt: skip
    before = _plan(http, f"?project_id={job}")
    res = http.get(f"/crew/schedule/export?project_id={job}&format={form}")
    assert res.status_code == 200 and f'filename="Shop refit.{form}"' in res.headers["content-disposition"]
    same = _import(http, f"x.{form}", res.content, job).json()
    assert same["proposal"] is None and same["same"] == 5, same
    empty = _add(http, "projects", title="Copy")["id"]
    copy = _import(http, f"x.{form}", res.content, empty).json()
    assert copy["proposal"]["new"] == 5, copy
    assert _yes(http, copy['proposal']['id']).status_code == 200
    http.post("/crew/schedule/keep", json={"project_id": empty, "start": before["start"]})
    after = _plan(http, f"?project_id={empty}")

    def told(page: dict[str, Any]) -> list[tuple[Any, ...]]:
        name = {t["id"]: t["name"] for t in page["tasks"]}
        return sorted(
            (t["name"], t["days"], t["start"], t["finish"], t["total_float"], t["free_float"], t["milestone"], t["start_on"], t["due_on"],
             sorted((name[k["task"]], k["type"], k["lag"]) for k in t["links"]))
            for t in page["tasks"]
        )  # fmt: skip

    assert told(after) == told(before)


def test_project_xml_lag_units_and_what_it_cannot_keep_are_said(http) -> None:
    xml = """<?xml version="1.0"?><Project xmlns="http://schemas.microsoft.com/project"><StartDate>2027-01-04T08:00:00</StartDate><MinutesPerDay>480</MinutesPerDay><Tasks>
    <Task><UID>0</UID><ID>0</ID><Name>All</Name><Summary>1</Summary></Task>
    <Task><UID>1</UID><ID>1</ID><Name>Phase</Name><Summary>1</Summary></Task>
    <Task><UID>2</UID><ID>2</ID><Name>Dig</Name><Duration>PT32H0M0S</Duration></Task>
    <Task><UID>3</UID><ID>3</ID><Name>Pour</Name><Duration>PT12H0M0S</Duration><ConstraintType>3</ConstraintType><ConstraintDate>2027-01-20T17:00:00</ConstraintDate>
      <PredecessorLink><PredecessorUID>2</PredecessorUID><Type>3</Type><LinkLag>9600</LinkLag><LagFormat>7</LagFormat></PredecessorLink></Task>
    <Task><UID>4</UID><ID>4</ID><Name>Frame</Name><Duration>PT8H0M0S</Duration><Deadline>2027-01-29T17:00:00</Deadline>
      <PredecessorLink><PredecessorUID>2</PredecessorUID><Type>1</Type><LinkLag>50</LinkLag><LagFormat>19</LagFormat></PredecessorLink>
      <PredecessorLink><PredecessorUID>3</PredecessorUID><Type>0</Type><LinkLag>14400</LinkLag><LagFormat>8</LagFormat></PredecessorLink></Task>
    </Tasks></Project>"""
    job = _add(http, "projects", title="From Project")["id"]
    res = _import(http, "p.xml", xml.encode(), job).json()
    adds = {a["title"]: a for a in res["proposal"]["adds"]}
    assert adds["Pour"]["days"] == 2 and adds["Pour"]["links"] == [{"task": "row2", "type": "SS", "lag": 2}]
    assert adds["Frame"]["links"] == [{"task": "row2", "type": "FS", "lag": 2}, {"task": "row3", "type": "FF", "lag": 1}]
    assert adds["Frame"]["due_on"] == "2027-01-29" and res["proposal"]["plan"]["start"] == MON
    told = " ".join(res["problems"])
    assert all(w in told for w in ("Must finish on", "1 heading was", "rounded up", "every day of the week"))


def test_the_xml_we_write_has_the_codes_project_uses(http) -> None:
    job = _refit(http)
    row = _task(http, "T-4")
    links = [{"task": "T-1", "type": "SS", "lag": 2}, {"task": "T-2", "type": "FF"}, {"task": "T-3", "type": "SF", "lag": -1}]
    http.post("/crew/schedule/keep", json={"project_id": job, "changes": [{"id": "T-4", "version": row["version"], "links": links}]})
    text = http.get(f"/crew/schedule/export?project_id={job}&format=xml").text
    last = text[text.index("<Name>Move in</Name>") :]
    pairs = re.findall(r"<PredecessorUID>(\d)</PredecessorUID>\s*<Type>(\d)</Type>\s*<CrossProject>0</CrossProject>\s*<LinkLag>(-?\d+)</LinkLag>", last)
    assert pairs == [("1", "3", "9600"), ("2", "0", "0"), ("3", "2", "-4800")]


@pytest.mark.parametrize(
    ("name", "data", "says"),
    [
        ("x.xml", b'<!DOCTYPE a [<!ENTITY b "c">]><Project>&b;</Project>', "not a Microsoft Project"), ("x.xml", b"<a/>", "not from Microsoft Project"),
        ("x.mpp", b"\xd0\xcf", "Save As"), ("x.csv", b"a,b\n1,2\n", "heading row"), ("x.csv", b"No,Task,Days\n1,a,1\n1,b,1\n", "used by two rows"),
        ("x.csv", b"No,Task,Days,Predecessors\n1,Dig,1,2\n2,Pour,1,1\n", "Dig"), ("x.csv", b"", "empty"), ("x.exe", b"MZ", "Excel, CSV"),
    ],
)  # fmt: skip
def test_a_file_that_is_no_plan_is_refused_in_plain_words(http, name: str, data: bytes, says: str) -> None:
    res = _import(http, name, data)
    assert res.status_code == 422 and says in str(res.json()["detail"]), res.text
    assert http.get("/crew/company/tasks").json()["total"] == 0


def test_a_name_that_looks_like_a_formula_stays_text(http) -> None:
    from openpyxl import load_workbook

    _add(http, "tasks", title="=HYPERLINK(1)", days=1)
    assert "'=HYPERLINK" in http.get("/crew/schedule/export?format=csv").text
    sheet = load_workbook(io.BytesIO(http.get("/crew/schedule/export?format=xlsx").content)).active
    assert sheet["B2"].value == "=HYPERLINK(1)" and sheet["B2"].data_type == "s"


@pytest.mark.parametrize("text", ["3FS+2, 5SS", "3", "1FF-4;2SF", "T-7ss + 3 days", "12fs-1d"])
def test_links_read_and_say_the_same(text: str) -> None:
    links = plan_files.read_links(text)
    assert links and plan_files.read_links(", ".join(plan_files.say_link(*k) for k in links)) == links


# -- helpers ---------------------------------------------------------------------------------


def _yes(http: Any, number: int) -> Any:
    """What the page does: read the proposal, show it, and send back the mark of what was shown."""
    return http.post(f"/crew/schedule/proposals/{number}/accept", json={"seen": http.get(f"/crew/schedule/proposals/{number}").json()["seen"]})


def _inside(text: str) -> dict[str, Any]:
    return json.loads(text.split("<record_data>")[1].split("</record_data>")[0])


def test_a_helper_reads_the_plan_and_can_only_propose(http) -> None:
    job = _refit(http)
    told = _inside(plan_book.run_tool("plan_read", {"project": "shop refit"}, "Planner"))
    assert told["finishes"] == "2027-01-14" and told["critical_path"] == ["T-1", "T-2", "T-4"]
    assert next(t for t in told["tasks"] if t["id"] == "T-3")["can_slip_days"] == 3
    before = [_task(http, f"T-{n}") for n in range(1, 5)]
    ask = {"project": job, "why": "The painter can start with one room.", "changes": [{"id": "T-2", "links": [{"task": "T-1", "type": "SS", "lag": 1}]}],
           "adds": [{"key": "clean", "title": "Clean", "days": 1, "links": [{"task": "T-2"}]}]}  # fmt: skip
    got = _inside(plan_book.run_tool("plan_propose", ask, "Planner"))
    assert got["what_it_would_do"].startswith("This moves the finish from 14 Jan to 12 Jan.")
    assert [_task(http, f"T-{n}") for n in range(1, 5)] == before
    shown = http.get(f"/crew/schedule/proposals/{got['proposal_id']}").json()
    assert shown["made_by"] == "helper:Planner" and shown["diff"]["finish_after"] == "2027-01-12"
    assert _yes(http, got['proposal_id']).status_code == 200
    assert _task(http, "T-5")["blocked_by"] == ["T-2"] and _plan(http, f"?project_id={job}")["finish"] == "2027-01-12"
    lines = http.get("/crew/activity").json()
    assert "plan.proposed" in json.dumps(lines) and "plan.accepted" in json.dumps(lines)


def test_a_proposal_made_before_a_person_changed_the_task_is_not_applied(http) -> None:
    _refit(http)
    got = _inside(plan_book.run_tool("plan_propose", {"why": "x", "changes": [{"id": "T-2", "days": 1}]}, "Planner"))
    row = _task(http, "T-2")
    http.patch("/crew/company/tasks/T-2", json={"version": row["version"], "title": "Paint twice"})
    assert "changed by" in http.get(f"/crew/schedule/proposals/{got['proposal_id']}").json()["refused"]
    assert _yes(http, got['proposal_id']).status_code == 409
    assert _task(http, "T-2")["days"] == 5
    assert http.post(f"/crew/schedule/proposals/{got['proposal_id']}/refuse").status_code == 200, "it is still there to answer"


def test_no_tool_changes_the_plan_in_silence(http) -> None:
    _refit(http)
    for fields in ({"days": 9}, {"start_on": MON}, {"links": []}, {"milestone": True}):
        said = company.run_tool("save_record", {"kind": "tasks", "id": "T-2", "version": 1, "fields": fields}, "Planner")
        assert said.startswith("DENIED") and "plan_propose" in said, fields
    for bad in ({"why": "x"}, {"why": "x", "changes": [{"id": "T-1", "links": [{"task": "T-4"}]}]}, {"why": "x", "changes": [{"id": "T-1", "status": "done"}]}):
        assert plan_book.run_tool("plan_propose", bad, "Planner").startswith("DENIED"), bad
    assert _plan(http)["proposals"] == []


@pytest.mark.parametrize(
    "ask",
    [
        {"changes": [{"id": "T-1", "title": "Cancel the panel order"}]},
        {"changes": [{"id": "T-1", "owner": "helper:Planner"}]},
        {"changes": [{"id": "T-1", "progress": 100}]},
        {"changes": [{"id": "T-1", "project_id": "J-1"}]},
        {"adds": [{"key": "z", "title": "Pay the supplier", "owner": "Farid"}]},
        {"adds": [{"key": "z", "title": "Pay the supplier", "progress": 100}]},
        {"adds": [{"key": "z", "title": "Pay the supplier", "detail": "9,000 today"}]},
    ],
)
def test_a_helper_proposes_plan_fields_and_nothing_else(http, ask) -> None:
    _refit(http)
    said = plan_book.run_tool("plan_propose", {"why": "Tidies the plan.", **ask}, "Planner")
    assert said.startswith("DENIED") and "cannot be proposed" in said
    assert _plan(http)["proposals"] == []


def test_a_proposal_lists_every_change_from_the_record(http) -> None:
    """The helper's note says nothing changes. The list says what does."""
    job = _refit(http)
    http.patch("/crew/company/tasks/T-3", json={"version": _task(http, "T-3")["version"], "due_on": "2027-01-20"})
    ask = {"project": job, "title": "tidy", "why": "Nothing important changes.",
           "changes": [{"id": "T-2", "days": 9, "links": [{"task": "T-1", "type": "SS", "lag": 2}]}, {"id": "T-3", "due_on": "2027-01-06", "milestone": True}],
           "adds": [{"key": "z", "title": "Pay supplier 9,000 today", "days": 2, "links": [{"task": "T-2"}]}]}  # fmt: skip
    shown = http.get(f"/crew/schedule/proposals/{_inside(plan_book.run_tool('plan_propose', ask, 'Planner'))['proposal_id']}").json()
    name = {f"T-{n}": _task(http, f"T-{n}")["title"] for n in (1, 2, 3)}
    got = {(line["name"], f["label"]): (f["from"], f["to"]) for line in shown["lines"] for f in line["fields"]}
    assert got[name["T-2"], "Days"] == ("5", "9")
    assert got[name["T-2"], "Waits for"] == (f"{name['T-1']} (T-1), its finish", f"{name['T-1']} (T-1), its start plus 2 days")
    assert got[name["T-3"], "Must finish by"][0].startswith("20 Jan") and got[name["T-3"], "Must finish by"][1].startswith("6 Jan")
    assert got[name["T-3"], "Milestone"] == ("nothing", "yes") and got[name["T-3"], "Days"][1] == "0"
    new = next(line for line in shown["lines"] if line["new"])
    assert new["name"] == "Pay supplier 9,000 today" and {f["label"]: f["to"] for f in new["fields"]}["Waits for"] == f"{name['T-2']} (T-2), its finish"
    # What is written is what was listed: each field that differs afterwards is on the list, and no other.
    before = {i: _task(http, i) for i in name}
    assert _yes(http, shown["id"]).status_code == 200
    stamps = {"version", "updated_at", "updated_by", "blocked_by"}  # blocked_by is the same thing as the links
    labels = {"days": "Days", "links": "Waits for", "due_on": "Must finish by", "milestone": "Milestone"}
    for i, was in before.items():
        now = _task(http, i)
        assert {labels[k] for k in was if k not in stamps and was[k] != now[k]} == {label for (n, label) in got if n == name[i]}


def test_a_yes_is_only_for_what_was_shown(http) -> None:
    job = _refit(http)
    got = _inside(plan_book.run_tool("plan_propose", {"project": job, "why": "x", "adds": [{"key": "z", "title": "New", "days": 2, "links": [{"task": "T-2"}]}]}, "Planner"))
    place = f"/crew/schedule/proposals/{got['proposal_id']}"
    assert http.post(place + "/accept", json={}).status_code == 422, "a yes to nothing in particular"
    shown = http.get(place).json()
    row = _task(http, "T-2")
    assert http.post("/crew/schedule/keep", json={"project_id": job, "changes": [{"id": "T-2", "version": row["version"], "days": 40}]}).status_code == 200
    res = http.post(place + "/accept", json={"seen": shown["seen"]})
    assert res.status_code == 409 and "changed after this was shown" in res.text
    assert len(_plan(http, f"?project_id={job}")["tasks"]) == 4 and len(_plan(http)["proposals"]) == 1, "nothing was added and it still waits"
    again = http.get(place).json()
    assert again["diff"]["sentence"] != shown["diff"]["sentence"] and http.post(place + "/accept", json={"seen": again["seen"]}).status_code == 200


def test_a_helpers_edit_that_moves_the_plan_waits_for_a_yes(http) -> None:
    job = _refit(http)
    other = http.post("/crew/company/projects", json={"title": "Other"}).json()["id"]
    http.post("/crew/company/tasks", json={"title": "Guess", "project_id": job})  # T-5, no length given

    def edit(rid: str, **fields: Any) -> str:
        return company.run_tool("save_record", {"kind": "tasks", "id": rid, "version": _task(http, rid)["version"], "fields": fields}, "Planner")

    def asked() -> int:
        return len(_plan(http)["proposals"])

    def still() -> Any:
        return [(t["id"], t["start"], t["finish"], t["due_on"], t["project_id"]) for t in _plan(http)["tasks"]]

    before = still()
    for n, (rid, fields) in enumerate((("T-5", {"blocked_by": ["T-4"]}), ("T-2", {"blocked_by": []}), ("T-1", {"project_id": other}), ("T-1", {"project_id": None}), ("T-3", {"due_on": MON})), 1):
        said = _inside(edit(rid, **fields))
        assert said["proposal_id"] and "waits for the person" in said["state"], fields
        assert still() == before and asked() == n, fields
    said = _inside(company.run_tool("add_task", {"title": "Extra", "detail": "Ring them twice", "project_id": job, "blocked_by": ["T-4"]}, "Planner"))
    assert still() == before and asked() == 6
    shown = http.get(f"/crew/schedule/proposals/{said['proposal_id']}").json()
    assert {f["label"]: f["to"] for f in shown["lines"][-1]["fields"]}.items() >= {"Who": "Planner (helper)", "Detail": "Ring them twice", "Written by": "Planner (helper)"}.items()
    assert _yes(http, said["proposal_id"]).status_code == 200 and _task(http, "T-6")["source"] == "helper:Planner"
    # The rest of the same edit is saved, and what leaves the plan alone goes straight in.
    said = _inside(edit("T-3", due_on=MON, detail="Two coats"))
    assert said["saved"]["detail"] == "Two coats" and _task(http, "T-3")["due_on"] is None
    assert _inside(company.run_tool("add_task", {"title": "Call them", "due_on": MON}, "Planner"))["saved"]["id"] == "T-7"
    assert _inside(edit("T-7", due_on="2027-01-12", status="doing"))["saved"]["due_on"] == "2027-01-12"
    assert edit("T-1", blocked_by=["T-4"]).startswith("DENIED"), "a loop is refused, not proposed"
    # A person's own edit is direct.
    assert http.patch("/crew/company/tasks/T-3", json={"version": _task(http, "T-3")["version"], "due_on": MON}).json()["due_on"] == MON


def test_a_helper_does_not_move_the_date_of_a_project(http) -> None:
    job = _refit(http)
    row = http.get(f"/crew/company/projects/{job}").json()
    said = company.run_tool("save_record", {"kind": "projects", "id": job, "version": row["version"], "fields": {"due_on": MON}}, "Planner")
    assert said.startswith("DENIED") and http.get(f"/crew/company/projects/{job}").json()["due_on"] is None


def test_500_tasks_are_worked_out_in_time(http) -> None:
    import time

    store = company.default_store()
    adds = [{"key": f"k{n}", "title": f"Task {n}", "days": n % 6 + 1, "links": [{"task": f"k{m}", "type": plan.LINK_TYPES[m % 4]} for m in {n // 2, n - 3} if 0 <= m < n]} for n in range(500)]
    plan_book.PlanBook(store).keep("person", "", [], adds)
    start = time.perf_counter()
    page = _plan(http)
    took = time.perf_counter() - start
    assert len(page["tasks"]) == 500 and took < 2, took
