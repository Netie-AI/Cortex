"""The joined company app: one Crew, four parts, a stub DMS on this computer."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import (
    bots,
    companies,
    company_app,
    computers,
    connections,
    jobs,
    machines,
    netie_loop,
    policy,
    skills_store,
)


class Dms(BaseHTTPRequestHandler):
    fits: list[str] = []
    reads: list[str] = []
    templates: list[str] = []

    def log_message(self, *_a):
        pass

    def _say(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        Dms.reads.append(self.path)
        space = self.path.rsplit("/", 1)[-1]
        if space == "gone":
            return self._say({"detail": "no"}, 404)
        ids = ["sales_by_month", "owed"]
        self._say({"space_id": space, "tables": 1, "insights": None, "actions": [], "tiles": [
            {"id": i, "group": "sales", "kind": "number", "title": i, "question": "q", "status": "unfitted",
             "columns": [], "rows": []} for i in ids]})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.path.endswith("/template"):
            wanted = json.loads(body)["template"]
            if wanted != "service":
                return self._say({"detail": "template_not_found"}, 404)
            Dms.templates.append(wanted)
        if self.path.endswith("/fit"):
            Dms.fits.append(self.path)
        if self.path == "/v1/spaces":
            return self._say({"space": {"id": "space-new", "name": "x"}}, 201)
        self._say({"status": "ok"})


@pytest.fixture
def client(tmp_path, monkeypatch):
    from CortexOS.crew.server import create_app

    srv = HTTPServer(("127.0.0.1", 0), Dms)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    Dms.fits, Dms.reads, Dms.templates = [], [], []
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CREW_DMS_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("CREW_DMS_SPACE", "space-old")
    with TestClient(create_app()) as c:
        yield c
    srv.shutdown()


def _activity(client):
    return [i["action"] for i in client.get("/crew/activity").json()["items"]]


def test_every_part_answers(client):
    for path in ("company/numbers", "company/today", "company/tasks", "activity", "activity/cost", "gather",
                 "gather/services", "outputs/files", "outputs/brand"):
        assert client.get(f"/crew/{path}").status_code == 200, path


def test_nothing_is_offered_outside_customer_mode(client, monkeypatch):
    monkeypatch.delenv("CREW_AUDIENCE")
    for path in ("company/numbers", "company/tasks", "activity", "gather/services", "outputs/files"):
        assert client.get(f"/crew/{path}").status_code == 404, path
    assert client.put("/crew/company/space", json={"space_id": "s"}).status_code == 404
    names = {s["function"]["name"] for s in bots.fit_specs([])}
    assert not names & company_app.TOOL_NAMES


def test_helpers_get_the_tools_and_the_gate_knows_every_one(client, monkeypatch):
    monkeypatch.setenv("CREW_SEARCH_URL", "http://127.0.0.1:9")  # search is offered only where there is a service
    monkeypatch.setenv(computers.LIST_ENV, "One=http://computer-1:8700")  # and a computer only where there is one
    monkeypatch.setenv(computers.TOKEN_ENV, "/a/file")
    names = {s["function"]["name"] for s in bots.fit_specs([])}
    assert company_app.TOOL_NAMES - netie_loop.TOOL_NAMES - skills_store.TOOL_NAMES - machines.TOOL_NAMES - jobs.TOOL_NAMES <= names  # Netie's own, in the room; a skill's only when one is on; the machines only when there are some; a plan only in a chat whose helper may bring in others
    for name in company_app.TOOL_NAMES:
        assert policy.decide(name, server=None, armed=False, master_on=False)[0] == policy.ALLOW, name


def test_a_helper_adds_a_task_and_it_shows_with_its_name(client):
    text = company_app.run_tool("add_task", {"title": "Call Bayu about the late invoice"}, "Ledger")
    assert not text.startswith("DENIED"), text
    task = client.get("/crew/company/tasks").json()["items"][0]
    assert task["title"] == "Call Bayu about the late invoice" and task["created_by"] == "helper:Ledger"
    assert client.get("/crew/activity").json()["items"][0]["who"] == "helper:Ledger"


def test_figures_are_worked_out_once_each_and_the_page_can_follow(client):
    assert client.post("/crew/company/numbers/build").status_code == 200
    for _ in range(50):
        state = client.get("/crew/company/numbers").json()["building"]
        if not state["running"]:
            break
        time.sleep(0.05)
    assert (state["done"], state["total"], state["problems"]) == (2, 2, 0)
    assert len(Dms.fits) == len(set(Dms.fits)) == 2


def test_the_person_can_change_the_page_of_figures(client):
    assert client.post("/crew/company/numbers/template", json={"template": "service"}).status_code == 200
    assert Dms.templates == ["service"]
    assert client.post("/crew/company/numbers/template", json={"template": "nope"}).status_code == 422
    assert "chose the figures page" in _activity(client)


def test_the_chosen_company_survives_a_restart(client, tmp_path, monkeypatch):
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert client.get("/crew/company/numbers").json()["space_id"] == "space-new"
    monkeypatch.setenv("CREW_DMS_SPACE", "space-old")
    company_app.restore_space(next(tmp_path.rglob("company_space.json")).parent)
    assert client.get("/crew/company/numbers").json()["space_id"] == "space-new"


@pytest.mark.parametrize("space", ["gone", "../admin", "a b", ""])
def test_a_space_that_is_not_there_changes_nothing(client, space):
    assert client.put("/crew/company/space", json={"space_id": space}).status_code == 422
    assert client.get("/crew/company/numbers").json()["space_id"] == "space-old"


def test_a_service_lands_in_set_up_and_its_key_is_kept_nowhere(client, tmp_path, monkeypatch):
    key = "made-up-value-for-tests"
    monkeypatch.setattr(connections, "pull", lambda _s, _v: {
        "tables": {"customers": [{"id": "c1", "name": "Bayu"}, {"id": "c2", "name": "Rimba"}], "invoices": []},
        "notes": []})
    sid = client.post("/crew/gather/start", json={"company": "Bayu Trading"}).json()["setup_id"]
    got = client.post(f"/crew/gather/{sid}/service", json={"service": "stripe", "values": {"key": key}})
    assert got.status_code == 200, got.text
    assert got.json()["rows"] == {"customers": 2, "invoices": 0}
    found = client.get(f"/crew/gather/{sid}").json()["sources"]
    assert [s["rows_kept"] for s in found] == [2]
    assert "connected a service" in _activity(client)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and key.encode() in p.read_bytes()]


def test_an_unknown_set_up_is_refused_before_the_key_is_used(client, monkeypatch):
    monkeypatch.setattr(connections, "pull", lambda *_a: pytest.fail("the key was used"))
    got = client.post("/crew/gather/nope/service", json={"service": "stripe", "values": {"key": "x" * 20}})
    assert got.status_code == 404


def test_an_email_draft_uses_the_customer_record(client):
    acc = client.post("/crew/company/accounts", json={"name": "Bayu Trading"}).json()
    client.post("/crew/company/people", json={"name": "Aina", "email": "aina@bayu.example", "account_id": acc["id"]})
    got = client.post("/crew/outputs/email-draft", json={"purpose": "follow_up", "account_id": acc["id"]})
    assert got.status_code == 200, got.text
    assert got.json()["to"] == "aina@bayu.example" and got.json()["draft"] is True


def test_a_second_visit_does_not_read_everything_again_and_says_when_it_was_read(client):
    first = client.get("/crew/company/numbers").json()
    second = client.get("/crew/company/numbers").json()
    assert len(Dms.reads) <= 2 and first["read_at"] == second["read_at"]
    client.post("/crew/company/numbers/build")
    for _ in range(50):
        got = client.get("/crew/company/numbers").json()
        if not got["building"]["running"]:
            break
        time.sleep(0.05)
    assert got["read_at"] > first["read_at"], "new figures must replace the kept copy"


def test_an_old_copy_is_never_shown(client, monkeypatch):
    client.get("/crew/company/numbers")
    monkeypatch.setattr(company_app._Views, "OLD_S", 0)
    before = len(Dms.reads)
    client.get("/crew/company/numbers")
    assert len(Dms.reads) > before


def test_a_helper_reads_the_ready_figures_without_a_model(client, monkeypatch):
    rows = [{"customer": "Quillam", "overdue_amount": "16863.60"}, {"customer": "Binturu", "overdue_amount": "8436.40"}]
    view = {"insights": None, "tiles": [
        {"id": "overdue_customers", "title": "Who to chase", "status": "ok", "question": "Which 10?", "rows": rows,
         "currency": "MYR", "left_out": ["2 of 9 rows in sales have no match in customers."]},
        {"id": "pipeline", "title": "Open deals", "status": "missing", "needs": "a deals table", "rows": []}]}
    monkeypatch.setattr(company_app.outputs, "fetch_view", lambda _s: view)
    client.put("/crew/company/space", json={"space_id": "space-new"})
    said = company_app.run_tool("business_figures", {}, "Ledger")
    assert "overdue_customers: Who to chase (ready)" in said and "not ready, needs a deals table" in said
    said = company_app.run_tool("business_figures", {"figure": "overdue_customers"}, "Ledger")
    assert "Quillam,16863.60" in said and "MYR" in said and "2 of 9 rows" in said
    assert company_app.run_tool("business_figures", {"figure": "pipeline"}, "Ledger").startswith("NO ANSWER")
    assert company_app.run_tool("business_figures", {"figure": "secret"}, "Ledger").startswith("DENIED")


def test_the_list_brings_the_newest_rows_so_that_one_look_is_enough(client, monkeypatch):
    weeks = [{"week": f"2026-{m:02d}-01", "done": str(100 + m)} for m in range(1, 13)]
    wide = [{"customer": f"Made Up Customer Number {n} Of A Long List", "owed": str(n)} for n in range(8)]
    tiles = [
        {"id": "done_by_week", "title": "Work finished", "status": "ok", "kind": "series", "question": "How much?", "rows": weeks, "row_count": 12, "left_out": ["1 row has no day."]},
        {"id": "top", "title": "Best customers", "status": "ok", "kind": "table", "question": "Who?", "rows": wide, "row_count": 8, "currency": "MYR"},
        {"id": "gone", "title": "Late suppliers", "status": "missing", "kind": "table", "needs": "suppliers", "rows": []}]
    monkeypatch.setattr(company_app.outputs, "fetch_view", lambda _s: {"insights": None, "tiles": tiles})
    client.put("/crew/company/space", json={"space_id": "space-new"})
    said = company_app.run_tool("business_figures", {}, "Ledger")
    assert "2026-12-01,112" in said and "2026-04-01" not in said and "the last 8 of 12 rows, ask for done_by_week" in said
    assert "in MYR" in said and "1 row has no day" in said and "Number 7 Of" in said and "rows, ask for top" not in said
    both = company_app.run_tool("business_figures", {"figure": "done_by_week, top"}, "Ledger")
    assert "2026-01-01,101" in both and "Number 0 Of" in both
    assert company_app.run_tool("business_figures", {"figure": "top, nothing"}, "Ledger").startswith("DENIED")
    # A figure that does not fit is left out whole: half a table reads like a whole one.
    monkeypatch.setattr(company_app, "GLANCE_CHARS", 450)
    small = company_app.run_tool("business_figures", {}, "Ledger")
    assert "2026-12-01,112" in small and "Made Up Customer" not in small and "top: Best customers (ready)" in small


@pytest.fixture
def several(monkeypatch):
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")


def test_a_copy_holds_one_company_and_refuses_a_second(client):
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    for other in ("space-old", "third-co"):
        said = client.put("/crew/company/space", json={"space_id": other})
        assert said.status_code == 409 and "copy of its own" in said.json()["detail"]
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert client.post("/crew/gather/start", json={"company": "Somebody Else"}).status_code == 409


def test_the_same_company_goes_on_with_its_own_set_up(client):
    made = client.post("/crew/gather/start", json={"company": "Old Co"}).json()
    assert client.put("/crew/company/space", json={"space_id": made["space_id"]}).status_code == 200
    assert client.post("/crew/gather/start", json={"company": "OLD CO"}).json() == made


def _guarded(store, chunks: list[bytes], *, whole: bool = True) -> tuple[list[dict], int, list[dict]]:
    """A POST of JSON through the guard, from somebody who hangs up after it.
    What the app hears, how much was read before the app heard anything, and what the page is told by the guard."""
    line = [{"type": "http.request", "body": c, "more_body": not whole or i + 1 < len(chunks)} for i, c in enumerate(chunks)] + [{"type": "http.disconnect"}]
    sent, heard, told = len(line), [], []
    ahead = []

    async def receive():
        return line.pop(0) if line else {"type": "http.disconnect"}

    async def send(message):
        told.append(message)

    async def app(_scope, receive, _send):
        while len(heard) <= sent:
            ahead.append(sent - len(line))
            heard.append(await receive())
            if heard[-1]["type"] == "http.disconnect":
                return

    scope = {"type": "http", "method": "POST", "path": "/crew/laptop/link/poll", "query_string": b"", "headers": [(b"content-type", b"application/json")]}
    asyncio.run(companies.Guard(app, store)(scope, receive, send))
    return heard, ahead[0] if ahead else sent - len(line), told


def test_a_hang_up_is_still_heard_behind_the_guard(client, monkeypatch):
    """The guard reads what a page sends, to see which chat it names. Afterwards it said "nothing more" for ever, so whoever waited for the
    hang-up never heard it: a laptop that was shut stood there as connected, and a stream after a POST would have held up everybody."""
    store = client.app.state.crew.store
    for several_ in ("", "1"):
        monkeypatch.setenv("CREW_MANY_COMPANIES", several_)
        heard, ahead, told = _guarded(store, [b'{"nonce"', b': "x"}'])
        assert [m["type"] for m in heard] == ["http.request", "http.request", "http.disconnect"] and not told, several_
        assert b"".join(m.get("body", b"") for m in heard) == b'{"nonce": "x"}'
        assert ahead == (2 if several_ else 0), "a copy with one company has nothing to look for, so it holds nothing back"
        # Somebody who goes in the middle of it has not sent all of it, and the app hears that too.
        heard, _, _ = _guarded(store, [b'{"nonce"'], whole=False)
        assert [m["type"] for m in heard] == ["http.request", "http.disconnect"] and heard[0]["more_body"], several_


def test_the_guard_never_looks_through_more_than_a_page_sends(client, monkeypatch):
    """With room to hide in, a page could name another company's chat behind it. So more than the most is refused, not let through unread."""
    store = client.app.state.crew.store
    monkeypatch.setattr(companies, "MOST_JSON", 1000)
    heard, ahead, _ = _guarded(store, [b" " * 400] * 9)
    assert ahead == 0 and len(heard) == 10, "one company: the pages keep their own measure"
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    heard, ahead, told = _guarded(store, [b" " * 400] * 9)
    assert not heard and ahead == 3 and told[0]["status"] == 413 and companies.TOO_MUCH.encode() in told[1]["body"]


def test_the_guard_reads_all_that_a_page_may_send():
    from CortexOS.crew import (
        ask_store,
        billing_read,
        computers,
        docs_files,
        skills_routes,
        tables_files,
        tables_routes,
    )

    for most in (tables_routes.MAX_BODY, skills_routes.MAX_BODY, ask_store.MAX_FILE, billing_read.MOST_FILE, computers.MOST_FILE, docs_files.MAX_FILE, tables_files.MAX_FILE):
        assert most <= companies.MOST_JSON


def _billing_csv(name: str, worker: str) -> tuple[str, bytes]:
    from tests.test_crew_billing import ATT, csv_, days

    return csv_(name, ATT, *days(3, worker=worker))


def _add_billing(client, name: str, data: bytes) -> None:
    got = client.post(f"/crew/billing/files?name={name}", content=data, headers={"content-type": "application/octet-stream"})
    assert got.status_code == 201, got.text


def _billing_names(client) -> list[str]:
    return [f["name"] for f in client.get("/crew/billing").json()["files"]]


def test_one_company_never_sees_another_companys_billing_files(client, several, tmp_path):
    """Firm A cannot read or expose firm B's billing files, and the other way round."""
    from CortexOS.crew import billing, companies

    name_a, data_a = _billing_csv("secret-a.csv", "OnlyFirmA-Ana")
    name_b, data_b = _billing_csv("secret-b.csv", "OnlyFirmB-Ben")
    _add_billing(client, name_a, data_a)
    assert _billing_names(client) == [name_a]
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    page = client.get("/crew/billing").json()
    assert page["files"] == [] and "result" not in page
    other = companies.folder(tmp_path, "space-new") / billing.FILE
    assert not other.exists() or b"OnlyFirmA-Ana" not in other.read_bytes()
    finding = client.get("/crew/billing/finding", params={"id": "anything-from-a"})
    assert finding.status_code in {404, 409}
    _add_billing(client, name_b, data_b)
    assert _billing_names(client) == [name_b]
    assert b"OnlyFirmA-Ana" not in (companies.folder(tmp_path, "space-new") / billing.FILE).read_bytes()
    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    assert _billing_names(client) == [name_a]
    assert name_b not in _billing_names(client)
    assert b"OnlyFirmB-Ben" not in (tmp_path / billing.FILE).read_bytes()


def test_data_export_is_only_the_open_companys_billing_files(client, several):
    """GET /crew/data/export after a company switch must not carry the other firm's billing files."""
    import io
    import zipfile

    def exported() -> tuple[list[str], bytes]:
        got = client.get("/crew/data/export")
        assert got.status_code == 200, got.text[:300]
        with zipfile.ZipFile(io.BytesIO(got.content)) as z:
            names = z.namelist()
            blob = b"\n".join(z.read(n) for n in names)
        return names, blob

    name_a, data_a = _billing_csv("secret-a.csv", "OnlyFirmA-Ana")
    name_b, data_b = _billing_csv("secret-b.csv", "OnlyFirmB-Ben")
    _add_billing(client, name_a, data_a)
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    _add_billing(client, name_b, data_b)
    names, blob = exported()
    assert any("secret-b.csv" in n for n in names) and b"OnlyFirmB-Ben" in blob
    assert not any("secret-a.csv" in n for n in names) and b"OnlyFirmA-Ana" not in blob
    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    names, blob = exported()
    assert any("secret-a.csv" in n for n in names) and b"OnlyFirmA-Ana" in blob
    assert not any("secret-b.csv" in n for n in names) and b"OnlyFirmB-Ben" not in blob


def test_one_company_never_sees_another_companys_gather_activity_or_helpers(client, several):
    """Gather, activity, and the data zip stay with the open company through A -> B -> A."""
    import io
    import json
    import zipfile

    def exported() -> tuple[list[str], bytes, dict[str, bytes]]:
        got = client.get("/crew/data/export")
        assert got.status_code == 200, got.text[:300]
        with zipfile.ZipFile(io.BytesIO(got.content)) as z:
            files = {n: z.read(n) for n in z.namelist()}
        return list(files), b"\n".join(files.values()), files

    def gather_ids() -> list[str]:
        return [s["setup_id"] for s in client.get("/crew/gather").json()]

    def activity_blob() -> str:
        return json.dumps(client.get("/crew/activity").json()["items"])

    setup_a = client.post("/crew/gather/start", json={"company": "FirmA-GatherCo"}).json()
    added = client.post(
        f"/crew/gather/{setup_a['setup_id']}/file?filename=secret-a.txt", content=b"OnlyFirmA-Gather"
    )
    assert added.status_code < 300, added.text[:300]
    assert client.post("/crew/bots", json={"name": "OnlyFirmA-Helper", "job": "x"}).status_code < 300
    assert setup_a["setup_id"] in gather_ids()
    assert client.get(f"/crew/gather/{setup_a['setup_id']}").status_code == 200
    assert "FirmA-GatherCo" in activity_blob()

    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert gather_ids() == []
    assert client.get(f"/crew/gather/{setup_a['setup_id']}").status_code == 404
    assert "FirmA-GatherCo" not in activity_blob() and "OnlyFirmA-Gather" not in activity_blob()
    setup_b = client.post("/crew/gather/start", json={"company": "FirmB-GatherCo"}).json()
    added = client.post(
        f"/crew/gather/{setup_b['setup_id']}/file?filename=secret-b.txt", content=b"OnlyFirmB-Gather"
    )
    assert added.status_code < 300, added.text[:300]
    assert client.post("/crew/bots", json={"name": "OnlyFirmB-Helper", "job": "x"}).status_code < 300
    names, blob, files = exported()
    assert any(n.startswith("files/gather/") and b"OnlyFirmB-Gather" in files[n] for n in names)
    assert not any("secret-a" in n for n in names) and b"OnlyFirmA-Gather" not in blob
    spaces = files.get("tables/crew/spaces.csv", b"")
    assert b"OnlyFirmB-Helper" in spaces and b"OnlyFirmA-Helper" not in spaces
    lines = files.get("tables/activity/lines.csv", b"")
    assert b"FirmB-GatherCo" in lines and b"FirmA-GatherCo" not in lines
    assert "FirmB-GatherCo" in activity_blob() and "FirmA-GatherCo" not in activity_blob()

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    assert setup_a["setup_id"] in gather_ids() and setup_b["setup_id"] not in gather_ids()
    assert client.get(f"/crew/gather/{setup_a['setup_id']}").status_code == 200
    assert client.get(f"/crew/gather/{setup_b['setup_id']}").status_code == 404
    names, blob, files = exported()
    assert any(n.startswith("files/gather/") and b"OnlyFirmA-Gather" in files[n] for n in names)
    assert not any("secret-b" in n for n in names) and b"OnlyFirmB-Gather" not in blob
    spaces = files.get("tables/crew/spaces.csv", b"")
    assert b"OnlyFirmA-Helper" in spaces and b"OnlyFirmB-Helper" not in spaces
    lines = files.get("tables/activity/lines.csv", b"")
    assert b"FirmA-GatherCo" in lines and b"FirmB-GatherCo" not in lines
    assert "FirmA-GatherCo" in activity_blob() and "FirmB-GatherCo" not in activity_blob()


def test_data_export_jobs_are_only_the_open_companys(client, several):
    """GET /crew/data/export must not carry another firm's jobs.db rows."""
    import io
    import zipfile

    from CortexOS.crew import companies, jobs
    from CortexOS.crew.jobs_store import new_id

    def exported() -> dict[str, bytes]:
        got = client.get("/crew/data/export")
        assert got.status_code == 200, got.text[:300]
        with zipfile.ZipFile(io.BytesIO(got.content)) as z:
            return {n: z.read(n) for n in z.namelist()}

    def plant(goal: str) -> None:
        engine = jobs.current()
        assert engine is not None
        engine.db.add(
            id=new_id(), company=companies.current(), private_to="", room="", chat="",
            title=goal, goal=goal, about="", mode="team", given=[], by_id="person",
            by_name="person", lead=[], stage="planning",
        )

    plant("OnlyFirmA-JobGoal")
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    plant("OnlyFirmB-JobGoal")
    files = exported()
    jobs_json, jobs_csv = files.get("tables/jobs/jobs.json", b""), files.get("tables/jobs/jobs.csv", b"")
    assert b"OnlyFirmB-JobGoal" in jobs_json and b"OnlyFirmB-JobGoal" in jobs_csv
    assert b"OnlyFirmA-JobGoal" not in jobs_json and b"OnlyFirmA-JobGoal" not in jobs_csv
    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    files = exported()
    jobs_json, jobs_csv = files.get("tables/jobs/jobs.json", b""), files.get("tables/jobs/jobs.csv", b"")
    assert b"OnlyFirmA-JobGoal" in jobs_json and b"OnlyFirmA-JobGoal" in jobs_csv
    assert b"OnlyFirmB-JobGoal" not in jobs_json and b"OnlyFirmB-JobGoal" not in jobs_csv


def test_one_company_never_sees_another_companys_meetings_day_imports_or_laptop(client, several, tmp_path):
    """Meetings, day, imports/drops, and laptop.db stay with the open company through A -> B -> A."""
    import io
    import zipfile

    from CortexOS.crew import companies, laptop, meetings

    def exported() -> dict[str, bytes]:
        got = client.get("/crew/data/export")
        assert got.status_code == 200, got.text[:300]
        with zipfile.ZipFile(io.BytesIO(got.content)) as z:
            return {n: z.read(n) for n in z.namelist()}

    def meeting_titles() -> list[str]:
        return [m["title"] for m in client.get("/crew/meetings").json()["meetings"]]

    def plant_sidecars(mark: str) -> None:
        own = companies.folder(tmp_path, companies.current())
        (own / "imports").mkdir(exist_ok=True)
        (own / "imports" / f"{mark}.txt").write_text(f"{mark}-Import", encoding="utf-8")
        (own / "drops").mkdir(exist_ok=True)
        (own / "drops" / f"{mark}.txt").write_text(f"{mark}-Drop", encoding="utf-8")

    def plant_audio(mid: str, mark: str) -> None:
        store = meetings.current()
        store.audio.mkdir(exist_ok=True)
        (store.audio / f"{mid}.wav").write_bytes(f"{mark}-Audio".encode())

    def plant_laptop(mark: str) -> None:
        with laptop.current()._db(write=True) as db:
            db.execute(
                "INSERT INTO jobs (id, laptop, owner, kind, at, helper, place, steps, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (mark[:12], "lap", "person", "see", time.time(), mark, "desk", "[]", "off"),
            )

    made_a = client.post("/crew/meetings", json={"source": "notes", "text": "OnlyFirmA-Meet", "title": "OnlyFirmA-Meet"})
    assert made_a.status_code == 201, made_a.text[:300]
    mid_a = made_a.json()["id"]
    plant_audio(mid_a, "OnlyFirmA")
    put_a = client.put("/crew/day", json={"day": "2026-12-26", "three": ["OnlyFirmA-Day"]})
    assert put_a.status_code == 200, put_a.text[:300]
    plant_sidecars("OnlyFirmA")
    plant_laptop("OnlyFirmA-Lap")
    assert "OnlyFirmA-Meet" in meeting_titles()
    assert client.get(f"/crew/meetings/{mid_a}").status_code == 200
    assert "OnlyFirmA-Day" in client.get("/crew/day", params={"day": "2026-12-26"}).json()["three"]

    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert "OnlyFirmA-Meet" not in meeting_titles()
    assert client.get(f"/crew/meetings/{mid_a}").status_code == 404
    assert client.get("/crew/day", params={"day": "2026-12-26"}).json()["three"] == []
    made_b = client.post("/crew/meetings", json={"source": "notes", "text": "OnlyFirmB-Meet", "title": "OnlyFirmB-Meet"})
    assert made_b.status_code == 201, made_b.text[:300]
    mid_b = made_b.json()["id"]
    plant_audio(mid_b, "OnlyFirmB")
    put_b = client.put("/crew/day", json={"day": "2026-12-26", "three": ["OnlyFirmB-Day"]})
    assert put_b.status_code == 200, put_b.text[:300]
    plant_sidecars("OnlyFirmB")
    plant_laptop("OnlyFirmB-Lap")
    files = exported()
    blob = b"\n".join(files.values())
    assert b"OnlyFirmB-Meet" in files.get("tables/meetings/meetings.json", b"")
    assert b"OnlyFirmA-Meet" not in files.get("tables/meetings/meetings.json", b"")
    assert any(n.startswith("files/meetings/") and b"OnlyFirmB-Audio" in files[n] for n in files)
    assert not any(b"OnlyFirmA-Audio" in files[n] for n in files if n.startswith("files/meetings/"))
    day_json = files.get("tables/day/three.json", b"")
    assert b"OnlyFirmB-Day" in day_json and b"OnlyFirmA-Day" not in day_json
    assert any(n.startswith("files/imports/") and b"OnlyFirmB-Import" in files[n] for n in files)
    assert any(n.startswith("files/drops/") and b"OnlyFirmB-Drop" in files[n] for n in files)
    assert b"OnlyFirmA-Import" not in blob and b"OnlyFirmA-Drop" not in blob
    laptop_json = files.get("tables/laptop/jobs.json", b"")
    assert b"OnlyFirmB-Lap" in laptop_json and b"OnlyFirmA-Lap" not in laptop_json
    assert "OnlyFirmB-Meet" in meeting_titles() and "OnlyFirmA-Meet" not in meeting_titles()
    assert "OnlyFirmB-Day" in client.get("/crew/day", params={"day": "2026-12-26"}).json()["three"]

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    assert "OnlyFirmA-Meet" in meeting_titles() and "OnlyFirmB-Meet" not in meeting_titles()
    assert client.get(f"/crew/meetings/{mid_a}").status_code == 200
    assert client.get(f"/crew/meetings/{mid_b}").status_code == 404
    assert "OnlyFirmA-Day" in client.get("/crew/day", params={"day": "2026-12-26"}).json()["three"]
    assert "OnlyFirmB-Day" not in client.get("/crew/day", params={"day": "2026-12-26"}).json()["three"]
    files = exported()
    blob = b"\n".join(files.values())
    assert b"OnlyFirmA-Meet" in files.get("tables/meetings/meetings.json", b"")
    assert b"OnlyFirmB-Meet" not in files.get("tables/meetings/meetings.json", b"")
    assert any(n.startswith("files/meetings/") and b"OnlyFirmA-Audio" in files[n] for n in files)
    assert not any(b"OnlyFirmB-Audio" in files[n] for n in files if n.startswith("files/meetings/"))
    day_json = files.get("tables/day/three.json", b"")
    assert b"OnlyFirmA-Day" in day_json and b"OnlyFirmB-Day" not in day_json
    assert any(n.startswith("files/imports/") and b"OnlyFirmA-Import" in files[n] for n in files)
    assert any(n.startswith("files/drops/") and b"OnlyFirmA-Drop" in files[n] for n in files)
    assert b"OnlyFirmB-Import" not in blob and b"OnlyFirmB-Drop" not in blob
    laptop_json = files.get("tables/laptop/jobs.json", b"")
    assert b"OnlyFirmA-Lap" in laptop_json and b"OnlyFirmB-Lap" not in laptop_json


def test_one_company_never_sees_another_companys_spaces_search_or_ingest(client, several, tmp_path):
    """GET /crew/spaces, GET /crew/search, and POST /crew/imports/ingest stay with the open company."""
    from CortexOS.crew import companies

    def titles() -> list[str]:
        return [s["title"] for s in client.get("/crew/spaces").json()]

    def search(q: str) -> str:
        got = client.get("/crew/search", params={"q": q})
        assert got.status_code == 200, got.text[:300]
        return json.dumps(got.json())

    def plant(folder, mark: str) -> None:
        for part in ("imports", "drops"):
            (folder / part).mkdir(exist_ok=True)
        (folder / "imports" / f"{mark}.md").write_text(
            f"# user\n{mark}-Snippet\n# assistant\nkept\n", encoding="utf-8"
        )
        (folder / "drops" / f"{mark}-Drop.md").write_text(
            f"# user\n{mark}-Drop\n# assistant\nkept\n", encoding="utf-8"
        )

    space_a = client.post("/crew/spaces", json={"title": "OnlyFirmA-Space"})
    assert space_a.status_code < 300, space_a.text[:300]
    chat_a = client.post(
        "/crew/import",
        json={"title": "OnlyFirmA-Chat", "text": "# user\nOnlyFirmA-Snippet\n# assistant\nok\n"},
    )
    assert chat_a.status_code < 300, chat_a.text[:300]
    plant(tmp_path, "OnlyFirmA-Ingest")
    assert "OnlyFirmA-Space" in titles()
    assert "OnlyFirmA-Space" in search("OnlyFirmA-Space")
    assert "OnlyFirmA-Snippet" in search("OnlyFirmA-Snippet")

    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert "OnlyFirmA-Space" not in titles() and "OnlyFirmA-Chat" not in titles()
    assert "OnlyFirmA-Space" not in search("OnlyFirmA-Space")
    assert "OnlyFirmA-Snippet" not in search("OnlyFirmA-Snippet")
    plant(companies.folder(tmp_path, "space-new"), "OnlyFirmB-Ingest")
    ingested = client.post("/crew/imports/ingest")
    assert ingested.status_code == 200, ingested.text[:300]
    names = [s["title"] for s in ingested.json()["spaces"]]
    assert any("OnlyFirmB-Ingest" in n for n in names) and any("OnlyFirmB-Ingest-Drop" in n for n in names)
    assert not any("OnlyFirmA-Ingest" in n for n in names)
    space_b = client.post("/crew/spaces", json={"title": "OnlyFirmB-Space"})
    assert space_b.status_code < 300, space_b.text[:300]
    chat_b = client.post(
        "/crew/import",
        json={"title": "OnlyFirmB-Chat", "text": "# user\nOnlyFirmB-Snippet\n# assistant\nok\n"},
    )
    assert chat_b.status_code < 300, chat_b.text[:300]
    assert "OnlyFirmB-Space" in titles() and "OnlyFirmA-Space" not in titles()
    assert "OnlyFirmB-Space" in search("OnlyFirmB-Space")
    assert "OnlyFirmB-Snippet" in search("OnlyFirmB-Snippet")
    assert "OnlyFirmB-Ingest" in search("OnlyFirmB-Ingest")
    assert "OnlyFirmA-Space" not in search("OnlyFirmA-Space")
    assert "OnlyFirmA-Snippet" not in search("OnlyFirmA-Snippet")
    assert "OnlyFirmA-Ingest" not in search("OnlyFirmA-Ingest")

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    assert "OnlyFirmA-Space" in titles() and "OnlyFirmB-Space" not in titles()
    assert "OnlyFirmA-Space" in search("OnlyFirmA-Space")
    assert "OnlyFirmA-Snippet" in search("OnlyFirmA-Snippet")
    assert "OnlyFirmB-Space" not in search("OnlyFirmB-Space")
    assert "OnlyFirmB-Snippet" not in search("OnlyFirmB-Snippet")
    back = client.post("/crew/imports/ingest")
    assert back.status_code == 200, back.text[:300]
    names = [s["title"] for s in back.json()["spaces"]]
    assert any("OnlyFirmA-Ingest" in n for n in names) and any("OnlyFirmA-Ingest-Drop" in n for n in names)
    assert not any("OnlyFirmB-Ingest" in n for n in names)
    assert "OnlyFirmA-Ingest" in titles() and "OnlyFirmB-Ingest" not in titles()
    assert "OnlyFirmA-Ingest" in search("OnlyFirmA-Ingest")
    assert "OnlyFirmB-Ingest" not in search("OnlyFirmB-Ingest")


def test_one_company_never_sees_or_decides_another_companys_belt_or_confirms(client, several):
    """GET /crew/belt and GET/POST /crew/confirms stay with the open company through A -> B -> A."""
    crew = client.app.state.crew
    space = client.post("/crew/spaces", json={"title": "OnlyFirmA-Space"})
    assert space.status_code < 300, space.text[:300]
    sid_a = space.json()["id"]
    cfm_a = crew.store.create_confirm(
        sid_a, run_id=None, agent_id=None, tool="web_fetch",
        args={"url": "https://only-firm-a.example", "secret": "OnlyFirmA-Confirm"},
    )
    cid = cfm_a["id"]

    def belt() -> dict:
        got = client.get("/crew/belt")
        assert got.status_code == 200, got.text[:300]
        return got.json()

    def confirm_ids(body) -> list[str]:
        return [c["id"] for c in body]

    page = belt()
    assert sid_a in {s["id"] for s in page["spaces"]}
    assert cid in {c["id"] for c in page["confirms"]}
    listed = client.get("/crew/confirms")
    assert listed.status_code == 200, listed.text[:300]
    assert cid in confirm_ids(listed.json())
    mine = client.get("/crew/confirms", params={"space_id": sid_a})
    assert mine.status_code == 200, mine.text[:300]
    assert "OnlyFirmA-Confirm" in json.dumps(mine.json())

    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    page = belt()
    assert sid_a not in {s["id"] for s in page["spaces"]}
    assert cid not in {c["id"] for c in page["confirms"]}
    assert "OnlyFirmA-Confirm" not in json.dumps(page)
    listed = client.get("/crew/confirms")
    assert listed.status_code == 200, listed.text[:300]
    assert cid not in confirm_ids(listed.json())
    assert "OnlyFirmA-Confirm" not in json.dumps(listed.json())
    other = client.get("/crew/confirms", params={"space_id": sid_a})
    assert other.status_code == 409
    denied = client.post(f"/crew/confirms/{cid}", json={"approved": False})
    assert denied.status_code == 409, denied.text[:300]
    taken = client.post(f"/crew/confirms/{cid}", json={"approved": True})
    assert taken.status_code == 409, taken.text[:300]

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    page = belt()
    assert sid_a in {s["id"] for s in page["spaces"]}
    assert cid in {c["id"] for c in page["confirms"]}
    back = client.get("/crew/confirms", params={"space_id": sid_a})
    assert back.status_code == 200, back.text[:300]
    row = next(c for c in back.json() if c["id"] == cid)
    assert row["status"] == "pending"
    assert (row.get("args") or {}).get("secret") == "OnlyFirmA-Confirm"


def test_one_company_cannot_use_another_companys_space_id_in_json(client, several):
    """POST skills/assign JSON space_id stays with the open company through A -> B -> A."""
    space = client.post("/crew/spaces", json={"title": "OnlyFirmA-Space"})
    assert space.status_code < 300, space.text[:300]
    sid_a = space.json()["id"]
    job = {"space_id": sid_a, "message_id": "OnlyFirmA-Msg"}
    parts = {
        "title": "OnlyFirmA-Skill", "what": "Writes a note.", "steps": ["Read it.", "Write it."],
        "result": ["Text"],
    }
    assign = {"destination": "crew", "space_id": sid_a, "brief": "OnlyFirmA-Assign", "name": "Scout"}

    def refuse(got) -> None:
        assert got.status_code == 409, got.text[:400]
        assert got.json()["detail"] == companies.NOT_YOURS
        assert "no-model" not in got.text.lower()
        assert "no model" not in got.text.lower()

    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    refuse(client.post("/crew/skills/from-job", json=job))
    refuse(client.post("/crew/skills/new", json={"job": job, "parts": parts}))
    refuse(client.post("/crew/skills/offer", json={"space_id": sid_a, "kind": "ws_write"}))
    refuse(client.post("/crew/assign", json=assign))

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    from_job = client.post("/crew/skills/from-job", json=job)
    assert from_job.status_code != 409, from_job.text[:300]
    made = client.post("/crew/skills/new", json={"job": job, "parts": parts})
    assert made.status_code != 409, made.text[:300]
    offer = client.post("/crew/skills/offer", json={"space_id": sid_a, "kind": "ws_write"})
    assert offer.status_code == 200, offer.text[:300]
    assigned = client.post("/crew/assign", json=assign)
    assert assigned.json().get("detail") != companies.NOT_YOURS


def test_one_company_cannot_open_a_job_on_another_companys_helper(client, several):
    """POST /crew/jobs with another firm's room must 409 and must not copy that helper's files."""
    from CortexOS.crew import jobs
    from CortexOS.crew.workspace import workspace_for

    bot = client.post("/crew/bots", json={"name": "OnlyFirmA-Helper", "job": "x"})
    assert bot.status_code < 300, bot.text[:300]
    hid = bot.json()["id"]
    data_dir = client.app.state.crew.settings.data_dir
    workspace_for(data_dir, hid).write("OnlyFirmA-File.txt", "OnlyFirmA-Secret")

    def steal():
        return client.post(
            "/crew/jobs",
            json={"goal": "OnlyFirmB-Steal", "room": hid, "files": [{"path": "OnlyFirmA-File.txt"}]},
        )

    def secrets() -> list[str]:
        found: list[str] = []
        for path in data_dir.rglob("*"):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if "OnlyFirmA-Secret" in text:
                found.append(str(path.relative_to(data_dir)))
        return found

    def goals() -> str:
        got = client.get("/crew/jobs")
        assert got.status_code == 200, got.text[:300]
        return json.dumps(got.json())

    assert steal().status_code != 409  # its own company may. When a model is connected that is a job, with a copy of the file
    before = sorted(secrets())
    assert str(workspace_for(data_dir, hid).resolve("OnlyFirmA-File.txt").relative_to(data_dir)) in before
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    taken = steal()
    assert taken.status_code == 409, taken.text[:400]
    assert taken.json()["detail"] == companies.NOT_YOURS
    assert "OnlyFirmB-Steal" not in goals()
    assert "OnlyFirmA-Secret" not in goals()
    engine = jobs.current()
    assert engine is not None
    planted = [r for r in engine.db.jobs(companies.current(), "person") if "OnlyFirmB-Steal" in r.get("goal", "")]
    assert planted == []
    assert sorted(secrets()) == before, "what was refused copied nothing"

    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    back = steal()
    assert back.json().get("detail") != companies.NOT_YOURS
    assert "OnlyFirmA-Secret" in (workspace_for(data_dir, hid).resolve("OnlyFirmA-File.txt").read_text(encoding="utf-8"))


def test_a_companys_own_billing_check_still_runs(client, several):
    """Same firm: files stay, confirm still works, switching away and back keeps them."""
    from tests.test_crew_billing import ATT, INV, RATES, csv_, days

    files = [
        csv_("att.csv", ATT, *days(3, worker="SameFirm-Ana")),
        csv_("inv.csv", INV, "I1,Nov 2026,Acme,Hall,Guard,16,0,10,160"),
        csv_("rates.csv", RATES, "Acme,Hall,Guard,10,15,,"),
    ]
    for name, data in files:
        _add_billing(client, name, data)
    page = client.get("/crew/billing").json()
    assert {f["name"] for f in page["files"]} == {"att.csv", "inv.csv", "rates.csv"}
    said = client.post("/crew/billing/confirm", json={"names": page.get("asks") or []})
    assert said.status_code == 200, said.text
    got = said.json()
    assert got["confirmed"] and got.get("result")
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert client.get("/crew/billing").json()["files"] == []
    assert client.put("/crew/company/space", json={"space_id": "space-old"}).status_code == 200
    back = client.get("/crew/billing").json()
    assert {f["name"] for f in back["files"]} == {"att.csv", "inv.csv", "rates.csv"}
    assert back["confirmed"] and back.get("result")


def test_one_company_never_sees_the_records_of_another(client, several, tmp_path):
    from CortexOS.crew import outputs

    def names():
        return [r["name"] for r in client.get("/crew/company/accounts").json()["items"]]

    assert client.post("/crew/company/accounts", json={"name": "Only In Old"}).status_code in {200, 201}
    outputs.current()._keep("xlsx", "old figures", b"x", "person", "space-old")
    client.put("/crew/outputs/brand", json={"name": "Old Co", "colors": {}})
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 200
    assert names() == [] and client.get("/crew/outputs/files").json() == []
    assert (client.get("/crew/outputs/brand").json() or {}).get("name") != "Old Co"
    client.post("/crew/company/accounts", json={"name": "Only In New"})
    assert names() == ["Only In New"]
    client.put("/crew/company/space", json={"space_id": "space-old"})
    assert names() == ["Only In Old"] and len(client.get("/crew/outputs/files").json()) == 1


def test_what_was_typed_in_before_the_data_was_loaded_stays(client):
    client.post("/crew/company/accounts", json={"name": "Typed First"})
    chat = client.post("/crew/bots", json={"name": "First helper", "job": "x"}).json()["id"]
    client.put("/crew/company/space", json={"space_id": "space-new"})
    assert [r["name"] for r in client.get("/crew/company/accounts").json()["items"]] == ["Typed First"]
    assert [b["id"] for b in client.get("/crew/bots").json()] == [chat]


def test_a_record_made_before_companies_stays_with_the_company_it_was_filled_from(several, tmp_path):
    import sqlite3

    from CortexOS.crew.companies import folder as company_folder

    with sqlite3.connect(tmp_path / "company.db") as db:
        db.execute("CREATE TABLE imports (id TEXT, space_id TEXT, made_at TEXT, status TEXT)")
        db.execute("INSERT INTO imports VALUES ('1', 'first-co', '2026-12-01', 'confirmed')")
        db.execute("INSERT INTO imports VALUES ('2', 'second-co', '2026-12-02', 'proposed')")
    assert company_folder(tmp_path, "second-co") == tmp_path / "companies" / "second-co"
    assert company_folder(tmp_path, "first-co") == tmp_path
    with pytest.raises(ValueError):
        company_folder(tmp_path, "../x")


def test_a_quiet_week_is_a_zero_not_a_gap():
    from CortexOS.crew.outputs import with_quiet_weeks

    tile = {"every": "week", "unit": "count", "columns": ["week", "done"], "rows": [{"week": "2026-11-02", "done": 12}, {"week": "2026-11-23", "done": 110}]}
    assert [r["done"] for r in with_quiet_weeks(tile)["rows"]] == [12, 0, 0, 110]
    assert with_quiet_weeks({**tile, "unit": "money"})["rows"] == tile["rows"]


def test_a_page_or_a_helper_of_one_company_cannot_write_into_the_next(client, several):
    from CortexOS.crew import company_app

    first = client.get("/crew/company/accounts").headers["x-netie-company"]
    made = client.post("/crew/company/accounts", json={"name": "Old Customer"}, headers={"x-netie-company": first}).json()
    chat = client.post("/crew/bots", json={"name": "Old helper", "job": "x"}).json()["id"]
    client.put("/crew/company/space", json={"space_id": "space-new"})
    client.post("/crew/company/accounts", json={"name": "New Customer"})
    late = client.patch(f"/crew/company/accounts/{made['id']}", json={"version": 1, "name": "Taken"}, headers={"x-netie-company": first})
    assert late.status_code == 409 and "Another company" in late.json()["detail"]
    for path in (f"spaces/{chat}/messages", f"bots/{chat}/files", f"team/{chat}"):
        assert client.get(f"/crew/{path}").status_code == 409, path
    assert client.post(f"/crew/spaces/{chat}/messages", json={"text": "hi"}).status_code == 409
    assert client.get("/crew/bots").json() == []
    mine = client.post("/crew/spaces", json={"title": "New plan"}).json()["id"]
    client.put("/crew/company/space", json={"space_id": "third-co"})
    assert client.get(f"/crew/spaces/{mine}/messages").status_code == 409
    client.put("/crew/company/space", json={"space_id": "space-new"})
    assert client.get(f"/crew/spaces/{mine}/messages").status_code == 200
    assert company_app.run_tool("company_find", {}, "Old helper", first).startswith("DENIED")
    assert [r["name"] for r in client.get("/crew/company/accounts").json()["items"]] == ["New Customer"]


def test_a_switch_that_fails_changes_nothing(client, several, tmp_path):
    broken = tmp_path / "companies" / "space-new"
    client.post("/crew/company/accounts", json={"name": "Still Here"})
    broken.mkdir(parents=True)
    (broken / "company.db").write_bytes(b"this is not a database" * 50)
    assert client.put("/crew/company/space", json={"space_id": "space-new"}).status_code == 500
    assert client.get("/crew/company/accounts").headers["x-netie-company"] == "space-old"
    assert [r["name"] for r in client.get("/crew/company/accounts").json()["items"]] == ["Still Here"]


def test_two_switches_at_once_end_on_one_company(client, several):
    from concurrent.futures import ThreadPoolExecutor

    from CortexOS.crew import companies, company, outputs

    names = ["co-a", "co-b"] * 6
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda n: client.put("/crew/company/space", json={"space_id": n}), names))
    now = companies.current()
    assert company.default_store().path.parent.name == now == outputs.current().root.parent.name


def test_gathered_files_of_another_company_are_not_shown_to_a_helper(client):
    from CortexOS.crew import company_app

    setup = client.post("/crew/gather/start", json={"company": "Old Co"}).json()
    client.post(f"/crew/gather/{setup['setup_id']}/file?filename=n.txt", content=b"Old Co confidential margin note")
    said = company_app.run_tool("search_gathered_text", {"query": "confidential"}, "helper", "space-old")
    assert "margin" not in said


def test_quiet_weeks_are_not_invented_over_dropped_rows_and_reach_the_last_full_week():
    from CortexOS.crew.outputs import with_quiet_weeks

    tile = {"every": "week", "unit": "count", "columns": ["week", "done"], "as_of": "2026-12-22",
            "rows": [{"week": "2026-11-23", "done": 5}, {"week": "2026-11-30", "done": 7}]}
    assert [r["done"] for r in with_quiet_weeks(tile)["rows"]] == [5, 7, 0, 0]
    assert with_quiet_weeks({**tile, "left_out": ["3 of 9 rows"]})["rows"] == tile["rows"]
