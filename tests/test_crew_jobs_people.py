"""Who may see and do what with a job: private threads, a viewer, money, a deleted chat, somebody who leaves, and two companies in one copy.
Everything goes over the real server with people who are signed in. Only the model is a script."""

from __future__ import annotations

import io
import json
import sqlite3
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.crew_jobs_model import Hold, JobsModel, step, text_of
from tests.crew_joined import Joined
from tests.crew_netie_fake import SPACE
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
SECRET = "Zanzibar"  # stands in a private job, and nowhere else


class People:
    """The whole company app, with the script that plays everybody in a job in place of its model."""

    def __init__(self, folder: Path, patch: Any) -> None:
        from CortexOS.crew import bots, secret_mask

        for name in ("CREW_JOB_TOKENS", "CREW_MANY_COMPANIES", "CREW_RESUME_RUNS"):
            patch.delenv(name, raising=False)
        self.app, self.model = Joined(folder, patch), JobsModel()
        self.crew = self.app.crew
        self.crew.runtime._llm = secret_mask.covered_calls(self.model, bots.customer_mode)
        self.owner, self.ben, self.ann, self.vic = self.app.owner, self.app.ben, self.app.ann, self.app.vic

    @property
    def jobs(self) -> Any:
        from CortexOS.crew import jobs

        return jobs.current()

    def id(self, who: httpx.Client) -> str:
        return str(who.get("/crew/signin/me").json()["person"]["id"])

    def until(self, who: httpx.Client, job: str, ok: str | Callable[[dict[str, Any]], bool], seconds: float = 30) -> dict[str, Any]:
        true, end = (ok if callable(ok) else lambda j: j["state"] == ok), time.monotonic() + seconds
        while True:
            got = who.get(f"/crew/jobs/{job}")
            assert got.status_code == 200, got.text
            if true(got.json()):
                return dict(got.json())
            assert time.monotonic() < end, json.dumps({k: got.json()[k] for k in ("state", "why", "now")} | {"steps": [(s["key"], s["state"], s["why"]) for s in got.json()["steps"]]})
            time.sleep(0.02)

    def make(self, who: httpx.Client, goal: str, **more: Any) -> dict[str, Any]:
        got = who.post("/crew/jobs", json={"goal": goal, "room": "", **more})
        assert got.status_code == 200, got.text
        return self.until(who, got.json()["id"], "plan")

    def start(self, who: httpx.Client, job: dict[str, Any], ok: Any = "ready") -> dict[str, Any]:
        got = who.post(f"/crew/jobs/{job['id']}/start", json={"seal": job["seal"]})
        assert got.status_code == 200, got.text
        return self.until(who, job["id"], ok) if ok else dict(got.json())

    def small(self, who: httpx.Client, goal: str, brief: str = "Write it.", **more: Any) -> dict[str, Any]:
        """A job of one step, by Ann, who saves a.md."""
        self.model.plans = [{"title": goal, "steps": [step("a", goal, "Ann", "a.md", brief)]}]
        return self.make(who, goal, **more)

    @staticmethod
    def titles(who: httpx.Client, **q: Any) -> list[str]:
        return [j["title"] for j in who.get("/crew/jobs", params=q).json()["jobs"]]


class Bell:
    """The stream of the page. It reads in a thread until it is closed."""

    def __init__(self, base: str, who: httpx.Client) -> None:
        self.rang: list[dict[str, Any]] = []
        self.http = httpx.Client(base_url=base, timeout=None, trust_env=False, headers=who.headers, cookies=who.cookies)
        self.open = threading.Event()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        assert self.open.wait(10)

    def _read(self) -> None:
        try:
            with self.http.stream("GET", "/crew/jobs/events") as got:
                assert got.status_code == 200
                self.open.set()
                for line in got.iter_lines():
                    if line.startswith("data:") and line[5:].strip() not in {"", "{}"}:
                        self.rang.append(json.loads(line[5:]))
        except (httpx.HTTPError, httpx.StreamError, OSError):
            pass

    def close(self) -> None:
        self.http.close()


@pytest.fixture(scope="module")
def here(tmp_path_factory: pytest.TempPathFactory) -> Iterator[People]:
    """One company for the tests that leave it as it was."""
    patch = pytest.MonkeyPatch()
    people = People(tmp_path_factory.mktemp("people"), patch)
    yield people
    people.app.close()
    patch.undo()


@pytest.fixture()
def alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[People]:
    """One of its own, for a test that takes something away."""
    people = People(tmp_path / "alone", monkeypatch)
    yield people
    people.app.close()


# -- a private thread ---------------------------------------------------------------------------------


def test_a_private_job_is_nowhere_for_anybody_else(here: People) -> None:
    bells = {name: Bell(here.app.base, who) for name, who in (("ben", here.ben), ("owner", here.owner), ("ann", here.ann))}
    thread = here.app.private(here.ben)
    here.model.turns = {"Ann": [[call("ws_write", path="a.md", content=f"# {SECRET}\n\nAll of it.\n"), "It is written."]]}
    job = here.start(here.ben, here.small(here.ben, f"The {SECRET} letter", room=thread))
    assert job["private"] is True and job["title"] == f"The {SECRET} letter" and here.titles(here.ben, q=SECRET) == [job["title"]]
    room, path = job["room"], job["result"]["files"][0]["path"]
    assert here.ben.get(f"/crew/bots/{room}/file", params={"path": path}).text.startswith(f"# {SECRET}")

    looks = [
        f"/crew/jobs/{job['id']}", f"/crew/team/{room}", f"/crew/spaces/{room}/messages", f"/crew/bots/{room}/files", f"/crew/bots/{room}/chat",
        *(f"/crew/bots/{room}/{what}?path={path}" for what in ("peek", "preview", "file", "show")),
    ]  # fmt: skip
    for who in (here.owner, here.ann, here.vic):
        for url in looks:
            got = who.get(url)
            assert got.status_code == 404 and SECRET not in got.text, (url, got.status_code, got.text[:200])
        listing = who.get("/crew/jobs").json()
        assert SECRET not in json.dumps(listing) and sum(listing["counts"].values()) == len(listing["jobs"])
        for url in (f"/crew/jobs?q={SECRET}", f"/crew/jobs?chat={thread}", "/crew/jobs/next", f"/crew/find?q={SECRET}", "/crew/spaces", "/crew/bots", "/crew/questions", "/crew/activity"):
            assert SECRET not in who.get(url).text, url
    for who in (here.owner, here.ann):
        for url, body in (("start", {"seal": job["seal"]}), ("stop", {}), ("accept", {}), ("notes", {"notes": [{"step": "a", "text": "x"}]}), ("change", {"text": "x"}), *((f"steps/a/{what}", {"text": "x", "n": 1}) for what in ("stop", "again", "pass", "tell", "pick"))):
            got = who.post(f"/crew/jobs/{job['id']}/{url}", json=body)
            assert got.status_code == 404 and got.json()["detail"] == "There is no job with that address.", (url, got.text)
        assert who.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": []}).status_code == 404
    assert "a private job" in here.owner.get("/crew/activity").text  # that somebody did something is no secret, what it is about is
    assert here.until(here.ben, job["id"], "ready")["seal"] == job["seal"]

    time.sleep(0.3)
    for bell in bells.values():
        bell.close()
    mine = [b for b in bells["ben"].rang if b["id"] == job["id"]]
    assert {b["state"] for b in mine} >= {"plan", "working", "ready"} and all(set(b) == {"id", "state"} for b in mine)
    assert not [b for name in ("owner", "ann") for b in bells[name].rang if b["id"] == job["id"]]


def test_what_somebody_else_takes_home_has_no_word_of_it(here: People) -> None:
    thread = here.app.private(here.ben)
    here.model.turns = {"Ann": [[call("ws_write", path="a.md", content=f"# {SECRET}\n\nAll of it.\n"), f"The letter to {SECRET} is written."]]}
    here.start(here.ben, here.small(here.ben, f"The {SECRET} letter", room=thread))
    here.start(here.ann, here.small(here.ann, "The price list for everybody"))
    whole = zipfile.ZipFile(io.BytesIO(here.owner.get("/crew/data/export").content))
    names = whole.namelist()
    assert any("job" in n for n in names), names
    all_of_it = b"".join(whole.read(n) for n in names)
    assert b"The price list for everybody" in all_of_it and SECRET.encode() not in all_of_it and not [n for n in names if SECRET in n]


def test_a_private_job_asks_before_something_of_it_goes_to_everybody(here: People) -> None:
    thread = here.app.private(here.ben)
    here.model.turns = {"Ann": [[call("add_task", title="Call the bank about the loan"), SAVED, "It is written."]]}
    job = here.start(here.ben, here.small(here.ben, "The loan", room=thread), None)
    asked = here.until(here.ben, job["id"], lambda j: bool(j["asks"]))["asks"][0]
    assert asked["kind"] == "question" and "Call the bank about the loan" in json.dumps(asked["card"])
    assert "bank" not in here.owner.get("/crew/questions").text and "bank" not in here.owner.get("/crew/jobs").text
    number = asked["card"]["id"]
    assert here.ann.post(f"/crew/questions/{number}/answer", json={"picks": [asked["card"]["options"][0]["id"]]}).status_code == 404
    got = here.ben.post(f"/crew/questions/{number}/answer", json={"picks": [asked["card"]["options"][0]["id"]]})
    assert got.status_code == 200, got.text
    here.until(here.ben, job["id"], "ready")


# -- everybody's jobs -------------------------------------------------------------------------------------


def test_a_job_of_the_company_is_seen_by_all_and_a_viewer_only_looks(here: People) -> None:
    job = here.start(here.ben, here.small(here.ben, "The opening hours"))
    seen = here.vic.get(f"/crew/jobs/{job['id']}").json()
    assert seen["state"] == "ready" and not any(seen["can"].values()) and "The opening hours" in here.titles(here.vic)
    path = job["result"]["files"][0]["path"]
    assert here.vic.get(f"/crew/bots/{job['room']}/preview", params={"path": path}).status_code == 200
    for url, body in (("", {"goal": "x"}), *((f"/{job['id']}/{w}", {"seal": job["seal"], "text": "x", "notes": [{"text": "x"}]}) for w in ("start", "stop", "change", "accept", "notes")), *((f"/{job['id']}/steps/a/{w}", {"text": "x", "n": 1}) for w in ("stop", "again", "pass", "tell", "pick"))):
        got = here.vic.post(f"/crew/jobs{url}", json=body)
        assert got.status_code == 403, (url, got.status_code, got.text)
    assert here.vic.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": []}).status_code == 403
    # Somebody else than who asked may say something, and it carries their name.
    assert (here.ann.get("/crew/jobs/next").json() or {}).get("ref") != f"job/{job['id']}" and here.ben.get("/crew/jobs/next").json() is not None
    here.model.turns = {"Ann": [[SAVED, "It is written again."]]}
    assert here.ann.post(f"/crew/jobs/{job['id']}/notes", json={"notes": [{"step": "a", "text": "Sundays too"}]}).status_code == 200
    again = here.until(here.ann, job["id"], "ready")
    assert [(n["text"], n["by"]["name"], n["done"]) for n in again["steps"][0]["notes"]] == [("Sundays too", "Ann Member", True)]
    assert here.ann.post(f"/crew/jobs/{job['id']}/accept").json()["state"] == "done"


def test_only_who_asked_or_the_owner_says_yes_to_an_action(here: People) -> None:
    from tests.crew_jobs_model import asks_first

    asks_first(here.crew)
    for who, code in ((here.owner, 200), (here.ben, 200)):
        here.model.turns = {"Ann": [[call("web_fetch", url="https://port.example/tariff"), SAVED, "It is written."]]}
        job = here.start(here.ben, here.small(here.ben, "What the port charges"), None)
        card = here.until(here.ben, job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
        for other in (here.ann, here.vic):
            got = other.post(f"/crew/confirms/{card['id']}", json={"approved": True})
            assert got.status_code == 403, got.text
        assert who.post(f"/crew/confirms/{card['id']}", json={"approved": True}).status_code == code
        here.until(here.ben, job["id"], "ready")


def test_a_workbook_made_by_one_step_is_the_companys_file_and_the_next_step_reads_it(here: People) -> None:
    """A tool of the company makes it. The job shows that file, and whoever works from it gets its sheets as words to read."""
    here.model.plans = [{"title": "The figures", "steps": [step("a", "Make the workbook", "Ann", "figures.xlsx", "Make a workbook of the business figures."), step("b", "Sum them up", "Bea", "b.md", "Read figures.xlsx and sum it up.", ["a"])]}]
    here.model.turns = {"Ann": [[call("make_workbook"), "The workbook is made."]], "Bea": [[call("ws_write", path="b.md", content="# In short\n\nIt is all there.\n"), "It is summed up."]]}
    job = here.make(here.ben, "The figures in one workbook")
    assert job["why"] == "" and [s["out"] for s in job["steps"]] == ["figures.xlsx", "b.md"]
    got = here.start(here.ben, job, lambda j: j["state"] in {"ready", "needs_you", "failed"})
    book = got["steps"][0]["files"][0]
    assert got["state"] == "ready" and book["kind"] == "xlsx" and book["url"].startswith("/crew/outputs/files/"), got["steps"][0]
    assert here.vic.get(book["url"]).content[:2] == b"PK"
    told = text_of(here.model.said_to("Bea")[0])
    assert "Read: " in told and "_Reorder now.csv" in told  # copies of its sheets that a helper can open
    # In a private thread the same file is nobody else's.
    here.model.plans = [{"title": "Mine", "steps": [step("a", "Make the workbook", "Ann", "figures.xlsx", "Make a workbook of the business figures.")]}]
    here.model.turns = {"Ann": [[call("make_workbook"), "The workbook is made."]]}
    own = here.start(here.ben, here.make(here.ben, "Only for me", room=here.app.private(here.ben)))["steps"][0]["files"][0]
    assert here.ben.get(own["url"]).status_code == 200 and here.ann.get(own["url"]).status_code == 404 and here.owner.get(own["url"]).status_code == 404


def test_without_money_there_are_no_jobs(alone: People) -> None:
    """What stands in a job can be a figure, and nothing tells which. So the whole part is closed, like the other parts with figures."""
    job = alone.small(alone.ben, "What Axis owes")
    ann = alone.id(alone.ann)
    assert alone.titles(alone.ann) == ["What Axis owes"]
    assert alone.owner.patch(f"/crew/signin/people/{ann}", json={"money": False}).status_code == 200
    got = alone.ann.get("/crew/jobs")
    assert got.status_code == 200 and (got.json()["jobs"], got.json()["counts"]) == ([], {})  # an empty board, and not a broken page
    assert alone.ann.get("/crew/jobs/next").json() is None and alone.ann.get(f"/crew/jobs/{job['id']}").status_code == 403
    assert alone.ann.post("/crew/jobs", json={"goal": "x"}).status_code == 403
    assert alone.ann.get("/crew/jobs/events").status_code == 403


# -- when a chat or a person goes ------------------------------------------------------------------------------


def test_a_deleted_chat_takes_its_private_jobs_along_and_leaves_those_of_the_company(alone: People) -> None:
    thread, hold = alone.app.private(alone.ben), Hold(SAVED)
    done = alone.start(alone.ben, alone.small(alone.ben, "The finished one", room=thread))
    alone.model.turns = {"Ann": [[hold, "It is written."]]}
    going = alone.start(alone.ben, alone.small(alone.ben, "The one at work", room=thread), None)
    assert hold.reached.wait(15)
    # The room of a job is no chat: nobody clears it or deletes it by itself.
    for got in (alone.ben.delete(f"/crew/bots/{going['room']}"), alone.ben.delete(f"/crew/spaces/{going['room']}"), alone.ben.post(f"/crew/spaces/{going['room']}/clear")):
        assert got.status_code in {404, 405, 409}, got.text
    assert alone.ben.delete(f"/crew/bots/{thread}").status_code == 200
    for job in (done, going):
        assert alone.ben.get(f"/crew/jobs/{job['id']}").status_code == 404
        assert alone.ben.get(f"/crew/bots/{job['room']}/files").status_code == 404
    assert alone.titles(alone.ben) == []
    Joined.until(lambda: not alone.crew.runtime._space_run.get(going["room"]))
    hold.go()

    helper = alone.owner.post("/crew/bots", json={"name": "Office Manager", "job": "Looks after the office."}).json()["id"]
    company = alone.start(alone.ben, alone.small(alone.ben, "For everybody", room=helper))
    assert company["chat"] == helper
    assert alone.owner.delete(f"/crew/bots/{helper}").status_code == 200
    left = alone.ben.get(f"/crew/jobs/{company['id']}").json()
    assert (left["state"], left["chat"]) == ("ready", "") and alone.ben.post(f"/crew/jobs/{company['id']}/accept").json()["state"] == "done"


def test_who_leaves_takes_the_private_jobs_along(alone: People) -> None:
    thread, hold = alone.app.private(alone.ben), Hold(SAVED)
    alone.start(alone.ben, alone.small(alone.ben, f"The {SECRET} letter", room=thread))
    alone.model.turns = {"Ann": [[hold, "It is written."]]}
    going = alone.start(alone.ben, alone.small(alone.ben, f"The {SECRET} plan", room=thread), None)
    assert hold.reached.wait(15)
    everybody = alone.start(alone.ann, alone.small(alone.ann, "For everybody"))
    ben = alone.id(alone.ben)
    shown = alone.owner.get(f"/crew/data/people/{ben}")
    assert shown.status_code == 200, shown.text
    got = alone.owner.post(f"/crew/data/people/{ben}/delete", json={"name": "Ben Member"})
    assert got.status_code == 200, got.text
    hold.go()
    Joined.until(lambda: not alone.crew.runtime._space_run.get(going["room"]))
    time.sleep(0.5)
    folder = alone.app.folder
    with sqlite3.connect(folder / "jobs.db") as db:
        for table in ("jobs", "steps", "tries"):
            rows = str(db.execute(f"SELECT * FROM {table}").fetchall())  # noqa: S608 - the names stand above
            assert SECRET not in rows and going["id"] not in rows, table
    assert not (folder / "spaces" / going["room"]).exists() or not [p for p in (folder / "spaces" / going["room"]).rglob("*") if p.is_file()]
    assert alone.ann.get(f"/crew/jobs/{everybody['id']}").json()["state"] == "ready"


# -- two companies in one copy --------------------------------------------------------------------------------------


def test_two_companies_do_not_see_each_others_jobs_and_a_job_waits_for_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    people = People(tmp_path / "two", monkeypatch)
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    try:
        def go_to(space: str) -> None:
            got = people.owner.put("/crew/company/space", json={"space_id": space})
            assert got.status_code == 200, got.text
            for who in people.app.clients:
                who.headers["x-netie-company"] = space

        go_to(SPACE)
        hold = Hold(SAVED)
        people.model.plans = [{"title": "First of all", "steps": [step("a", "Write A", "Ann", "a.md", "Write it."), step("b", "Write B", "Ben", "b.md", "Read a.md and write B.", ["a"])]}]
        people.model.turns = {"Ann": [[hold, "It is written."]], "Ben": [[call("ws_write", path="b.md", content="# B\n\nAll of it.\n"), "B is written."]]}
        job = people.start(people.owner, people.make(people.owner, "First of all"), None)
        assert hold.reached.wait(15)
        go_to("another-company")
        assert people.titles(people.owner) == [] and people.owner.get(f"/crew/jobs/{job['id']}").status_code == 404
        assert people.owner.get(f"/crew/bots/{job['room']}/files").status_code == 409  # "open that company first", as for every room
        hold.go()  # what is being done is finished, and nothing new is begun while another company is open
        Joined.until(lambda: people.jobs.db.step(job["id"], "a")["state"] in {"done", "needs_you", "checking"})
        time.sleep(2.5)
        assert people.jobs.db.step(job["id"], "b")["state"] == "waiting" and people.jobs.db.job(job["id"])["stage"] == "going"
        other = people.start(people.owner, people.small(people.owner, "In the other one"))
        go_to(SPACE)
        assert people.titles(people.owner) == ["First of all"] and people.owner.get(f"/crew/jobs/{other['id']}").status_code == 404
        assert people.until(people.owner, job["id"], "ready")["progress"] == {"done": 2, "all": 2}
    finally:
        people.app.close()
