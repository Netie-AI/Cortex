"""GitHub, read only: the reader, the first-client script and the made-up service company."""

from __future__ import annotations

import csv
import email.message
import io
import json
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from bench.service_company import make, run
from CortexOS.crew import connections as c
from CortexOS.crew import connections_github as g
from scripts import netie_first_client as first

KEY = "made-up-value-for-tests"
NEXT = {"link": '<https://evil.example/steal?page=2>; rel="next"'}
WHO = {"owner": "quellmont-byte", "key": KEY}


@pytest.fixture(scope="module")
def company(tmp_path_factory):
    folder = tmp_path_factory.mktemp("service")
    return folder, make.make(folder)


def refusal(code: int, body: str = "", **headers: str) -> urllib.error.HTTPError:
    said = email.message.Message()
    for name, value in headers.items():
        said[name.replace("_", "-")] = value
    return urllib.error.HTTPError("https://api.github.com/x", code, KEY, said, io.BytesIO(f"{body} {KEY}".encode()))


class Fake:
    """Answers by path. A path that is not listed is an empty list."""

    def __init__(self, **answers):
        self.answers = {"/users/quellmont-byte": {"type": "Organization"}, "/orgs/quellmont-byte/repos": [{"name": "one", "default_branch": "main"}], **answers.pop("paths", {})}
        self.seen = []

    def __call__(self, req):
        self.seen.append(req)
        where = urlsplit(req.full_url)
        answer = self.answers.get(where.path, {"check_runs": []} if where.path.endswith("check-runs") else [])
        if callable(answer):
            answer = answer(int(parse_qs(where.query).get("page", ["1"])[0]))
        if isinstance(answer, Exception):
            raise answer
        headers, body = answer if isinstance(answer, tuple) else ({}, answer)
        return headers, json.dumps(body).encode()


ONE = "/repos/quellmont-byte/one"


def test_the_tables_are_the_ones_written_by_hand(company):
    folder, truth = company
    got = c.pull("github", WHO, first.from_folder(folder / "raw"))
    today = time.strftime("%Y-%m-%d", time.gmtime())
    for table, rows in got["tables"].items():
        wanted = json.loads((folder / f"github_{table}.json").read_text())
        assert rows == [{**w, "read_on": today} if "read_on" in w else w for w in wanted], table
        assert len(rows) == truth["tables"][f"github_{table}"]
    assert "SECRET TEXT" not in json.dumps(got)
    assert got["notes"] == []


def test_every_page_is_read_and_the_next_address_is_never_taken_from_the_reply():
    pulls = {1: (NEXT, [{"number": 1, "state": "closed"}]), 2: [{"number": 2, "state": "closed"}]}
    fake = Fake(paths={f"{ONE}/pulls": lambda page: pulls[page]})
    assert [r["number"] for r in c.pull("github", WHO, fake)["tables"]["pull_requests"]] == [1, 2]
    assert all(r.full_url.startswith("https://api.github.com/") and r.get_method() == "GET" for r in fake.seen)
    assert all(KEY not in r.full_url for r in fake.seen)
    assert all(r.get_header("User-agent") for r in fake.seen)


@pytest.mark.parametrize("owner", ["a/b", "../x", "a b", "", "-a", "a" * 60, "a?x", "a.b"])
def test_an_owner_cannot_become_another_address(owner):
    fake = Fake()
    with pytest.raises(c.ConnectionProblem):
        c.pull("github", {"owner": owner, "key": KEY}, fake)
    assert fake.seen == []


@pytest.mark.parametrize("name", ["..", "a/b", "x?y", ""])
def test_a_repository_name_from_the_reply_cannot_become_another_address(name):
    fake = Fake(paths={"/orgs/quellmont-byte/repos": [{"name": name}]})
    assert c.pull("github", WHO, fake)["tables"]["repositories"] == []
    assert len(fake.seen) == 2


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (refusal(403, x_ratelimit_remaining="0", x_ratelimit_reset="1800000900"), "Try again in 15 minutes, at 08:15 UTC."),
        (refusal(429, retry_after="61"), "Try again in 2 minutes, at 08:02 UTC."),
        (refusal(403, "You have exceeded a secondary rate limit"), "Try again in a few minutes."),
        (refusal(429, retry_after="junk"), "Try again in a few minutes."),
        (refusal(403, "Resource not accessible"), "may not read this"),
        (refusal(401), "did not accept this key"),
        (refusal(500), "error 500"),
    ],
)
def test_a_refusal_says_when_to_try_again_and_never_the_key(monkeypatch, answer, says):
    monkeypatch.setattr(c.time, "time", lambda: 1_800_000_000.0)
    with pytest.raises(c.ConnectionProblem) as err:
        c.pull("github", WHO, Fake(paths={f"{ONE}/issues": answer}))
    assert says in str(err.value) and "GitHub" in str(err.value) and KEY not in str(err.value)
    assert err.value.__cause__ is None


def test_a_switched_off_part_is_a_note_and_the_rest_is_read():
    fake = Fake(paths={f"{ONE}/issues": refusal(410), f"{ONE}/pulls": [{"number": 5, "state": "closed"}]})
    got = c.pull("github", WHO, fake)
    assert got["tables"]["pull_requests"][0]["number"] == 5
    assert got["notes"] == ["issues: nothing could be read for one. It has none, or they are switched off."]


def test_checks_come_from_actions_when_the_key_may_not_read_them():
    runs = [
        {"workflow_id": 1, "head_sha": "new", "status": "completed", "conclusion": "failure", "created_at": "2026-12-02"},
        {"workflow_id": 1, "head_sha": "new", "status": "completed", "conclusion": "success", "created_at": "2026-12-03"},
        {"workflow_id": 2, "head_sha": "old", "status": "completed", "conclusion": "failure", "created_at": "2026-12-01"},
    ]
    no = f"{ONE}/commits/main/check-runs"
    got = c.pull("github", WHO, Fake(paths={no: refusal(403), f"{ONE}/actions/runs": {"workflow_runs": runs}}))
    row = got["tables"]["checks"][0]
    assert (row["state"], row["checks"], row["commit"]) == ("passing", 1, "new")
    got = c.pull("github", WHO, Fake(paths={no: refusal(403), f"{ONE}/actions/runs": refusal(403)}))
    assert got["tables"]["checks"][0]["state"] == "not read" and "Actions" in got["notes"][0]


def test_a_persons_private_repositories_and_nobody_elses():
    mine = {"name": "mine", "owner": {"login": "Quellmont-Byte"}}
    fake = Fake(paths={"/users/quellmont-byte": {"type": "User"}, "/user/repos": [mine, {"name": "other", "owner": {"login": "someone"}}], "/users/quellmont-byte/repos": [mine]})
    assert [r["repository"] for r in c.pull("github", WHO, fake)["tables"]["repositories"]] == ["mine"]


def test_too_much_to_read_stops_and_says_where(monkeypatch):
    monkeypatch.setattr(g, "MAX_CALLS", 3)
    got = c.pull("github", WHO, Fake())
    assert got["notes"] == ["Stopped in one after 0 of 1 repositories, because there is too much to read at once."]


@pytest.mark.parametrize(
    ("reviews", "state"),
    [
        ([], "no review yet"),
        ([("a", "COMMENTED")], "commented"),
        ([("me", "COMMENTED")], "no review yet"),
        ([("a", "CHANGES_REQUESTED"), ("a", "APPROVED")], "approved"),
        ([("a", "APPROVED"), ("b", "CHANGES_REQUESTED")], "changes requested"),
        ([("a", "APPROVED"), ("a", "COMMENTED")], "approved"),
        ([("a", "APPROVED"), ("a", "DISMISSED")], "no review yet"),
    ],
)
def test_review_state(reviews, state):
    raw = [{"user": {"login": who}, "state": said, "submitted_at": f"2026-01-0{n + 1}"} for n, (who, said) in enumerate(reviews)]
    assert g.review_state(raw, "me") == state


def test_bots_and_people():
    assert g.author({"login": "x[bot]", "type": "User"}) == ("x[bot]", "bot")
    assert g.author({"login": "helper", "type": "Bot"})[1] == "bot"
    assert g.author({"login": "robot-fan", "type": "User"})[1] == "person"
    assert g.author(None) == ("(deleted account)", "unknown")


# -- the script ----------------------------------------------------------------


def go(folder: Path, out: Path, *more: str) -> int:
    return first.main(["--owner", "quellmont-byte", "--downloaded", str(folder / "raw"), "--out", str(out), "--read-on", "2026-12-18", *more])


def test_the_script_writes_the_files_and_tells_bots_apart(company, tmp_path, capsys):
    folder, _ = company
    spend = tmp_path / "s.csv"
    spend.write_text("paid_on,supplier,amount,currency\n2026-11-03,Hostbarrow,12.50,myr\n")
    assert go(folder, tmp_path / "out", "--spending", str(spend)) == 0
    for table in g.TABLES:
        name = f"github_{table}.json"
        assert (tmp_path / "out" / name).read_bytes() == (folder / name).read_bytes()
    assert (tmp_path / "out" / "spending.csv").read_text() == "paid_on,supplier,amount_myr\n2026-11-03,Hostbarrow,12.50\n"
    assert "bot: 8, person: 56" in capsys.readouterr().out


def test_the_script_never_writes_inside_a_git_checkout(company, tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    assert go(company[0], tmp_path / "deep" / "out") == 1
    assert not (tmp_path / "deep").exists() and "git checkout" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("lead\nA\n", "needs stage"),
        ("lead,stage,mood\nA,new,ok\n", "does not know mood"),
        ("lead,stage,value\nA,new,5\n", "a value and no currency"),
        ("lead,stage,value,currency\nA,new,1.2.3,MYR\n", "not like 1234.50"),
        ("lead,stage,created_on\nA,new,31/12/2026\n", "not like 2026-12-31"),
        ("lead,stage\nA\n", "row 2 has 1 cells"),
        ("lead,stage\n,new\n", "row 2 has no lead"),
    ],
)
def test_a_wrong_csv_stops_before_anything_is_written(company, tmp_path, capsys, text, says):
    leads = tmp_path / "leads.csv"
    leads.write_text(text)
    assert go(company[0], tmp_path / "out", "--leads", str(leads)) == 1
    assert says in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_two_currencies_stay_in_their_own_column(tmp_path):
    path = tmp_path / "payments.csv"
    path.write_text("received_on,customer,amount,currency\n2026-01-01,A,1,MYR\n2026-01-02,B,2,SGD\n")
    assert first.read_csv("payments", path)[0] == ["received_on", "customer", "amount", "currency"]


def test_the_token_comes_from_the_environment_and_is_not_shown(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    args = ["--owner", "quellmont-byte", "--out", str(tmp_path / "out")]
    assert first.main(args) == 1
    monkeypatch.setenv("GITHUB_TOKEN", KEY)
    fake = Fake(paths={f"{ONE}/issues": refusal(401)})
    assert first.main(args, fake) == 1
    assert fake.seen[0].get_header("Authorization") == f"Bearer {KEY}"
    said = capsys.readouterr()
    assert KEY not in said.out + said.err


def test_pages_written_one_after_the_other_are_one_reply():
    assert first.documents('[{"a":1}]\n[{"a":2}]') == first.documents('[[{"a":1}],[{"a":2}]]') == [{"a": 1}, {"a": 2}]
    assert first.documents('{"check_runs":[1]}{"check_runs":[2]}') == {"check_runs": [1, 2]}


def test_the_script_needs_only_the_standard_library():
    code = "import sys; sys.path.insert(0, '.'); import scripts.netie_first_client"
    done = subprocess.run([sys.executable, "-S", "-c", code], cwd=Path(first.__file__).parents[1], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# -- the made-up company -------------------------------------------------------


def test_the_same_bytes_every_time_and_answers_that_the_files_hold(company, tmp_path):
    folder, truth = company
    make.make(tmp_path)
    names = [p.relative_to(folder) for p in folder.rglob("*") if p.is_file()]
    assert all((folder / n).read_bytes() == (tmp_path / n).read_bytes() for n in names)
    answers = {q["id"]: q["expect"] for q in truth["questions"]}
    pulls = json.loads((folder / "github_pull_requests.json").read_text())
    assert answers["merged_all"] == str(sum(p["state"] == "merged" for p in pulls)) == "64"
    assert answers["merged_by_bots"] == str(sum(p["state"] == "merged" and p["author_kind"] == "bot" for p in pulls)) == "8"
    paid = [r for r in csv.DictReader((folder / "payments.csv").open())]
    assert answers["money_in_all"] == str(sum(int(r["amount_myr"]) for r in paid)) == "325500"


def test_the_judge_can_say_no(company):
    want = company[1]["tiles"]["leads_by_stage"]
    rows = [{"stage": "new", "n": 4}, {"stage": "talking", "n": "3.0"}, {"stage": "proposal", "n": 2}]
    good = {"status": "ok", "rows": rows}
    assert run.judge_tile(want, good)[0]
    for bad in (
        None, {**good, "status": "refit"}, {**good, "rows": rows[:2]}, {**good, "rows": [*rows[:2], {"stage": "won", "n": 2}]},
        {**good, "rows": [{"stage": "new", "n": 3}, {"stage": "talking", "n": 4}, rows[2]]},
    ):  # fmt: skip
        assert not run.judge_tile(want, bad)[0]
