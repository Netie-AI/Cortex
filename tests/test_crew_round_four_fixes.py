"""What an independent look at round four found, one test for each finding."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    activity,
    bots,
    care_faults,
    company,
    docs_forms,
    docs_store,
    find_index,
    gather,
    netie_brain,
    netie_loop,
    questions,
    runtime,
    secret_mask,
    signin,
    vault_client,
    workspace,
)
from tests.crew_netie_fake import call
from tests.crew_whole import Whole, chromium


@pytest.fixture()
def whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Whole]]:
    made: list[Whole] = []

    def build(**more: Any) -> Whole:
        for one in made:
            one.close()
        made.append(Whole(tmp_path, monkeypatch, **more))
        return made[-1]

    yield build
    for one in made:
        one.close()
    netie_loop._loop = None


# -- a form by its link, in a real browser ---------------------------------------------


@pytest.mark.parametrize("signed", [False, True])
def test_a_form_is_sent_from_a_real_browser_on_a_lan_name_and_on_this_computer(whole: Any, signed: bool) -> None:
    app = whole(signed=signed)
    with app.serve() as base:
        owner = app.owner()
        form = owner.post("/crew/docs/forms", json={"title": "New customer", "target": "customers", "questions": [{"label": "Your company", "type": "line", "to": "name"}]}).json()
        link = owner.post(f"/crew/docs/forms/{form['id']}/link", json={"on": True}).json()["link"]
        port, seen = base.rsplit(":", 1)[1], []
        with chromium("--host-resolver-rules=MAP shop 127.0.0.1") as browser:
            for host in ("shop", "localhost", "127.0.0.1"):
                for width, height in ((1366, 768), (390, 844)):
                    page = browser.new_page(viewport={"width": width, "height": height})
                    page.on("request", lambda r: seen.append(r.all_headers().get("origin")) if r.method == "POST" else None)
                    page.goto(f"http://{host}:{port}/form/{link}")
                    page.locator("input.input").first.fill(f"Kedai {host} {width}")
                    page.click("button[type=submit]")
                    page.wait_for_url("**?sent=1", timeout=5000)
                    assert "Your answer was sent" in page.inner_text("body")
                    page.close()
        assert "null" not in seen and len(seen) == 6
        got = owner.get(f"/crew/docs/forms/{form['id']}").json()["answers"]
        assert len(got) == 6 and {a["state"] for a in got} == {"waiting"}
        # a page that hides where it comes from is still refused, whatever else the request says
        for more in ({}, {"sec-fetch-site": "same-origin"}):
            assert owner.post(f"/form/{link}", data={"x": "y"}, headers={"origin": "null", **more}).status_code == 403


# -- private threads when sign-in is turned off ----------------------------------------


def test_private_threads_stay_closed_when_sign_in_is_turned_off_and_open_again_with_it(whole: Any) -> None:
    app = whole(signed=True)
    owner = app.owner()
    ann = app.join(owner, "Ann Member")
    thread = ann.post("/crew/netie/threads", json={}).json()["id"]
    app.model.room = ["PRIVREPLY noted"]
    ann.post("/crew/netie/room", json={"text": "Netie, PRIVMSG my pay is wrong", "thread": thread})
    app.idle(thread)
    assert "PRIVREPLY" in ann.get(f"/crew/spaces/{thread}/messages").text

    app = whole(signed=False)
    one = app.owner()
    closed = [f"/crew/spaces/{thread}/{p}" for p in ("messages", "threads", "agents", "events", "memory/search?q=pay")]
    closed += [f"/crew/bots/{thread}/chat", f"/crew/team/{thread}", f"/crew/trail/room/{thread}", f"/crew/confirms?space_id={thread}", f"/crew/netie/room?thread={thread}", f"/crew/commands?space_id={thread}"]
    for path in closed:
        assert one.get(path).status_code == 404, path
    assert one.post(f"/crew/spaces/{thread}/messages", json={"text": "hello"}).status_code == 404
    assert one.get("/crew/search?q=PRIV").json() == []
    for path in ("/crew/search?q=Private", "/crew/spaces", "/crew/bots", "/crew/docs/find?q=PRIVMSG", "/crew/netie/room", "/crew/belt", "/v1/belt", "/crew/team", "/crew/trail", "/crew/activity", "/crew/company/today"):
        said = one.get(path).text
        assert thread not in said and "PRIVREPLY" not in said and "my pay" not in said, path
    care = next(c for c in one.get("/crew/care").json()["health"]["checks"] if c["id"] == "sign_in")
    assert care["state"] == "warn" and care["say"].startswith("1 private thread ") and "CREW_SIGNIN=1" in care["do"]
    # the one person's own thread is theirs, and is found
    mine = one.post("/crew/netie/threads", json={}).json()["id"]
    app.model.room = ["Yes."]
    one.post("/crew/netie/room", json={"text": "OWNWORDS here", "thread": mine})
    app.idle(mine)
    assert one.get(f"/crew/spaces/{mine}/messages").status_code == 200
    assert {h["space_id"] for h in one.get("/crew/search?q=OWNWORDS").json()} == {mine}

    app = whole(signed=True)
    ann = app.client()
    assert ann.post("/crew/signin/enter", json={"email": "ann@x.example", "password": "four plain words here"}).status_code == 200
    assert "PRIVREPLY" in ann.get(f"/crew/spaces/{thread}/messages").text
    assert ann.get(f"/crew/spaces/{mine}/messages").status_code == 404


# -- pasted secrets, by every way in ---------------------------------------------------


class Planted:
    """A made-up secret for each place, and where each one is found afterwards."""

    def __init__(self) -> None:
        self.by: dict[str, str] = {}

    def __call__(self, where: str) -> str:
        self.by[where] = f"Zq7!plant{len(self.by):02d}Kp"
        return self.by[where]

    def stored(self, folder: Path) -> list[str]:
        """Not in the files a person added: those stay as they are."""
        found = []
        for path in folder.rglob("*"):
            if not path.is_file() or path.parent.name == "docs_files" or path.name in {"price notes.txt", "gather.db", "gather.db-wal"}:
                continue
            raw = path.read_bytes()
            found += [f"{where} in {path.name}" for where, secret in self.by.items() if secret.encode() in raw]
        return found


def test_a_secret_is_covered_by_every_way_in_and_no_model_reads_one(whole: Any) -> None:
    app, secret = whole(signed=False), Planted()
    me = app.owner()
    told: dict[str, str] = {}

    def send(where: str, method: str, path: str, **more: Any) -> Any:
        res = me.request(method, path, **more)
        assert res.status_code < 300, (where, res.status_code, res.text)
        told[where] = res.headers.get("x-crew-covered", "")
        return res.json() if res.headers.get("content-type", "").startswith("application/json") else res

    helper = send("-", "POST", "/crew/bots", json={"name": "Sales", "kind": "sales", "job": "Help"})["id"]
    form = send("-", "POST", "/crew/docs/forms", json={"title": "Ask", "target": "customers", "questions": [
        {"label": "Your company", "type": "line", "to": "name"}, {"label": "Notes", "type": "text"}, {"label": "Wifi password?", "type": "line"}]})  # fmt: skip
    form = send("-", "POST", f"/crew/docs/forms/{form['id']}/link", json={"on": True})
    asked = [q["id"] for q in form["questions"]]
    page = send("-", "POST", f"/form/{form['link']}", data={asked[0]: "Evil Co", asked[1]: f"my password: {secret('form by link')}", asked[2]: secret("form, asked for")}, headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=True)
    assert "It was covered and not kept" in page.text
    waiting = me.get(f"/crew/docs/forms/{form['id']}").json()["answers"]
    assert waiting[0]["body"][asked[2]] == "[hidden: a password]" and waiting[0]["body"][asked[0]] == "Evil Co"
    send("-", "POST", f"/crew/docs/forms/{form['id']}/decide", json={"ids": [waiting[0]["id"]], "yes": True})
    send("form here", "POST", f"/crew/docs/forms/{form['id']}/answers", json={"answers": {asked[0]: "Lim and Sons", asked[1]: f"pw: {secret('form here')}"}})
    send("plan file", "POST", "/crew/schedule/import?filename=plan.csv", content=f"name,days,predecessors\nCall Ben password: {secret('plan file')},2,\n".encode())
    left = me.get(f"/crew/schedule/proposals/{me.get('/crew/schedule').json()['proposals'][0]['id']}").json()
    assert "Call Ben password: [hidden: a password]" in str(left)
    send("plan name", "POST", f"/crew/schedule/proposals/{left['id']}/accept", json={"seen": left["seen"]})
    send("plan name", "POST", "/crew/schedule/baselines", json={"project_id": "", "name": f"password: {secret('plan name')}"})
    send("brand", "PUT", "/crew/outputs/brand", json={"name": f"Kedai password: {secret('brand')}", "colors": ["#0D6B5B"]})
    notes = f"# Prices\nThe price list for Klang.\nwifi password: {secret('added file')}\n".encode()
    file = send("added file", "POST", "/crew/docs/files?filename=notes.md", content=notes)
    send("file to doc", "POST", f"/crew/docs/files/{file['own']}/doc")
    assert me.get(file["url"]).content == notes, "the file itself is not changed"
    send("helper's file", "POST", f"/crew/bots/{helper}/files?name=price notes.txt", content=f"Prices\npassword: {secret('helper file')}\n".encode())
    assert me.get(f"/crew/bots/{helper}/file?path=price notes.txt").content.endswith(b"Kp\n")

    # a helper reads the file, the search and the customer, and its model never sees one
    app.model.room = [call("ws_read", path="price notes.txt"), call("doc_find", query="price klang"), call("find_records", kind="accounts", q="Evil"), "Done."]
    send("-", "POST", f"/crew/spaces/{helper}/messages", json={"text": "Read the price notes and tell me about Evil Co"})
    app.idle(helper)
    heard = json.dumps([c["messages"] for c in app.model.calls], default=str)
    assert "price notes.txt" in heard and "Prices\\npassword: [hidden: a password]" in heard
    assert [w for w, s in secret.by.items() if s in heard] == []

    # whatever part of the app writes: the record and the chat keep none
    company.default_store().create("tasks", {"title": f"Router password: {secret('any task')}"}, "helper:Sales")
    app.crew.store.add_message(helper, "tool", f"page says password: {secret('any message')}")

    find_index.current().wait()
    assert secret.stored(app.folder) == []
    assert told["form here"] == told["plan file"] == told["brand"] == "password", told
    assert told["added file"] == told["helper's file"] == "password in a file", told
    assert me.get("/crew/activity?limit=200").text.count("Zq7!") == 0


def test_a_file_for_set_up_stays_whole_and_its_words_are_covered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gather, "_make_space", lambda _name: "space_1")
    store = gather.GatherStore(tmp_path)
    setup = store.start("Kedai")["setup_id"]
    for name, data in (("wifi.txt", b"Router notes\nwifi password: Zq7!noteKp\n"), ("shops.csv", b"shop,wifi password\nKlang,teh88tarik\nIpoh,kopi99o\n")):
        noted = secret_mask.noting()
        store.add_file(setup, name, data)
        assert noted == ["password in a file"], name
    with store._db() as db:
        rows = {r["name"]: r for r in db.execute("SELECT name, raw, text FROM sources")}
    assert b"Zq7!noteKp" in rows["wifi.txt"]["raw"] and rows["wifi.txt"]["text"].strip().endswith("wifi password: [hidden: a password]")
    assert "[hidden: a password]" in json.dumps(store.search(setup, "wifi"))
    noted = secret_mask.noting()
    store.add_file(setup, "prices.csv", b"item,price\nM8 bolt,4.80\n")
    assert noted == []


def test_the_name_of_a_saved_key_never_carries_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line = activity.ActivityLog(tmp_path).record("person", "saved in the vault", "Shop password: Zq7!labelKp", "ok", {"note": "pw: Zq7!noteKp"})
    assert "Zq7" not in json.dumps(line) and line["subject"] == "Shop password: [hidden: a password]"
    sent: list[Any] = []
    monkeypatch.setattr(vault_client, "_call", lambda path, body, **_k: sent.append(body) or {"item": {"id": "a1", "label": body["label"]}})
    key = "zz-made-up-0123456789"
    assert vault_client.add("stripe", f"Shop {key}", {"key": key})["label"] == "Shop"
    assert vault_client.add("stripe", "Shop password: Zq7!labelKp", {"key": key})["label"] == "Shop password: [hidden: a password]"
    assert vault_client.add("mail", "office@kedai.example", {"user": "office@kedai.example", "password": "x" * 9})["label"] == "office@kedai.example"
    assert sent[0]["fields"] == {"key": key}


def test_ordinary_business_lines_are_left_alone() -> None:
    """416 lines written after the rules, in English, Malay and Chinese. 6 were covered wrongly at first, all of them in "near",
    lines made to come close, such as "Token no: A-1089B". The rule for a thing with a number (``_THING``) came from those 6."""
    lines = json.loads((Path(__file__).parent / "crew_secret_mask_business.json").read_text(encoding="ascii"))
    assert {k: len(v) for k, v in lines.items()} == {"en": 153, "ms": 100, "zh": 100, "near": 63}
    assert [t for v in lines.values() for t in v if secret_mask.mask(t).text != t] == []
    for real in ("wifi pass: AB1234", "password: QC2026-11", "api token: k9Xq2LmZ", "pass: teh88tarik"):
        assert secret_mask.mask(real).found, real


def test_our_own_words_reach_a_model_unchanged() -> None:
    fixed = [netie_brain.charter(""), *(str(v) for m in (bots, runtime, netie_loop, questions) for v in vars(m).values() if isinstance(v, str) and len(v) > 80)]
    assert len(fixed) > 4 and [t[:60] for t in fixed if secret_mask.mask(t).found] == []


def test_a_very_long_text_is_covered_to_its_end() -> None:
    text = "a line of a report\n" * 60_000 + "password: Zq7!farKp"
    assert "Zq7" not in secret_mask.mask(text).text


# -- a full disk ----------------------------------------------------------------------


@pytest.fixture()
def small(tmp_path: Path) -> Iterator[Path]:
    """A disk of 24 MB, where this computer lets a test mount one."""
    at = tmp_path / "small"
    at.mkdir()
    for root in ([], ["sudo", "-n"]):  # a machine of CI is not root, but may become it
        try:
            made = subprocess.run([*root, "mount", "-t", "tmpfs", "-o", "size=24m,mode=0777", "tmpfs", str(at)], capture_output=True, check=False).returncode == 0
        except OSError:
            made = False
        if made:
            yield at
            subprocess.run([*root, "umount", "-l", str(at)], check=False)
            return
    pytest.skip("no small disk can be made here")


def fill(folder: Path) -> None:
    with (folder / "fill").open("ab", buffering=0) as out:
        for size in (1 << 20, 1 << 12, 1):
            try:
                while True:
                    out.write(b"x" * size)
            except OSError:
                pass


@pytest.mark.parametrize("ahead", [True, False])
def test_a_full_disk_is_one_plain_sentence_and_nothing_is_half_written(small: Path, monkeypatch: pytest.MonkeyPatch, ahead: bool) -> None:
    """``ahead`` False takes the look before a change away, so that the disk fills up in the middle of one."""
    app = Whole(small / "data", monkeypatch, signed=True)
    me = app.owner()
    helper = me.post("/crew/bots", json={"name": "Sales"}).json()["id"]
    doc = me.post("/crew/docs", json={"title": "Plan", "md": "start words"}).json()["id"]
    form = me.post("/crew/docs/forms", json={"title": "Ask", "target": "customers", "questions": [{"label": "Your company", "type": "line", "to": "name"}]}).json()
    assert "id" in form, form
    form = me.post(f"/crew/docs/forms/{form['id']}/link", json={"on": True}).json()
    ask = form["questions"][0]["id"]
    assert me.post(f"/form/{form['link']}", data={ask: "Kedai Baru"}).status_code == 200
    waiting = me.get(f"/crew/docs/forms/{form['id']}").json()["answers"][0]["id"]
    body = me.get(f"/crew/docs/{doc}").json()
    pages = ("/crew/company/today", "/crew/company/accounts", "/crew/bots", f"/crew/bots/{helper}/chat", "/crew/docs", f"/crew/docs/{doc}", "/crew/docs/files", f"/crew/docs/forms/{form['id']}", "/crew/schedule", "/crew/netie/room", "/crew/care", "/crew/activity", "/crew/outputs/files", "/app", f"/form/{form['link']}")
    for path in pages:
        assert me.get(path).status_code == 200, path
    before = {p: me.get(p).text for p in ("/crew/company/accounts", "/crew/company/tasks", "/crew/docs", "/crew/docs/files", f"/crew/docs/{doc}")}
    app.crew.store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    if not ahead:
        monkeypatch.setattr(care_faults, "ROOM", -(10**12))
    fill(small)
    monkeypatch.setattr(signin, "SEEN_EVERY_S", -1)  # each request would write when the person was last seen
    files = {p.name for p in (small / "data" / "docs_files").iterdir()}
    long = "NEWWORDS " * 3000
    asked = {
        "save a doc": ("POST", f"/crew/docs/{doc}/save", {"nonce": "a1b2c3d4e5f6", "blocks": [{**body["blocks"][0], "t": "start words " + long}], "title": "Plan", "base": body["blocks"], "base_title": "Plan", "sent": []}),
        "a new doc": ("POST", "/crew/docs", {"title": "New", "md": long}),
        "a task": ("POST", "/crew/company/tasks", {"title": "Ring", "detail": "z" * 3900}),
        "a form answer here": ("POST", f"/crew/docs/forms/{form['id']}/answers", {"answers": {ask: "Lim and Sons"}}),
        "take an answer in": ("POST", f"/crew/docs/forms/{form['id']}/decide", {"ids": [waiting], "yes": True}),
        "a message": ("POST", "/crew/netie/room", {"text": "hello " * 1200}),
        "a helper": ("POST", "/crew/bots", {"name": "Second", "job": "help " * 380}),
        "a plan": ("POST", "/crew/schedule/keep", {"project_id": "", "adds": [{"key": "n", "title": "x", "days": 2}]}),
    }
    for what, (method, path, given) in asked.items():
        res = me.request(method, path, json=given)
        if not ahead and res.status_code < 300:
            continue  # it fitted into room its own file still had
        assert res.status_code == 507 and res.json()["detail"] == care_faults.FULL, (what, res.status_code, res.text[:200])
    for path in ("/crew/docs/files?filename=a.txt", f"/crew/bots/{helper}/files?name=a.txt"):
        res = me.post(path, content=b"q" * 300_000)
        assert res.status_code == 507 and "disk" in res.json()["detail"], (path, res.text)
    res = me.post(f"/form/{form['link']}", data={ask: "Kedai " + "x" * 280})
    assert res.status_code in ({507} if ahead else {200, 507}) and res.headers["content-type"].startswith("text/html")
    if res.status_code == 507:
        assert "no room left" in res.text and "Kedai x" in res.text, "what they typed is still in the page"
    assert {p.name for p in (small / "data" / "docs_files").iterdir()} == files and not list(small.rglob("*.part"))
    for path in pages:
        assert me.get(path).status_code == 200, path
    if ahead:
        assert {p: me.get(p).text for p in before} == before
    (small / "fill").unlink()
    answers = {a["id"]: a for a in me.get(f"/crew/docs/forms/{form['id']}").json()["answers"]}
    names = [a["name"] for a in me.get("/crew/company/accounts").json()["items"]]
    assert (answers[waiting]["state"] == "accepted") == ("Kedai Baru" in names), "an answer is taken in with its customer or not at all"
    assert me.post("/crew/company/tasks", json={"title": "Ring"}).status_code in {200, 201}
    app.close()


def test_an_answer_and_its_customer_are_kept_together_or_not_at_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(activity, "_log", None)
    docs = docs_store.DocsStore(tmp_path)
    forms = docs_forms.Forms(docs)
    form = forms.keep({"title": "Ask", "target": "customers", "questions": [{"label": "Name", "type": "line", "to": "name"}]}, "ann")
    asked = form["questions"][0]["id"]
    forms.from_link(forms.share(form["id"], True, "ann")["link"], {asked: "Kedai Baru"}, "once", "127.0.0.1")
    waiting, real = forms.answers(form["id"])["answers"][0]["id"], docs.db

    def full(*_: Any) -> str:
        def none() -> Any:
            raise sqlite3.OperationalError("database or disk is full")

        monkeypatch.setattr(docs, "db", none)  # and from now on nothing more can be written, not even a step back
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(docs_forms.Forms, "_make", staticmethod(full))
    for act in (lambda: forms.answer(form["id"], [waiting], True, "ann"), lambda: forms.from_here(form["id"], {asked: "Lim"}, "ann")):
        with pytest.raises(sqlite3.OperationalError):
            act()
        monkeypatch.setattr(docs, "db", real)
        assert [(a["id"], a["state"]) for a in forms.answers(form["id"])["answers"]] == [(waiting, "waiting")]


def test_a_helpers_file_is_the_old_one_or_the_new_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    space = workspace.SpaceWorkspace(tmp_path / "ws")
    space.write("list.txt", "old words")

    def full(self: Path, data: str, **_: Any) -> int:
        with self.open("w") as out:
            out.write(data[:3])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(OSError):
        space.write("list.txt", "new words")
    assert space.read("list.txt").endswith("old words") and [p.name for p in space.root.iterdir()] == ["list.txt"]


# -- requests that no page of ours sends -----------------------------------------------


def test_a_malformed_form_is_refused_in_words(whole: Any) -> None:
    me = whole(signed=False).owner()
    good = {"title": "Ask", "target": "customers", "questions": [{"label": "Name", "type": "line", "to": "name"}, {"label": "Pick", "type": "many", "options": ["a", "b"]}]}
    form = me.post("/crew/docs/forms", json=good).json()
    odd: list[Any] = [{}, [], [{}], 1, True, None, 10**30, {"a": {"b": []}}, [None]]
    tried = [{**good, k: o} for k in good for o in odd]
    tried += [{**good, "questions": [good["questions"][0], {**good["questions"][1], k: o}]} for k in ("label", "type", "options", "to", "help") for o in odd]
    codes = {me.post("/crew/docs/forms", json=b).status_code for b in tried}
    assert codes == {201, 422}
    for path, body in (
        (f"/crew/docs/forms/{form['id']}/decide", {"ids": [10**30], "yes": True}), ("/crew/schedule/keep", {"project_id": "", "changes": 1}), ("/crew/netie/step", {"does": [], "what": "x"}),
    ):  # fmt: skip
        assert 400 <= me.post(path, json=body).status_code < 500, path
    link = me.post(f"/crew/docs/forms/{form['id']}/link", json={"on": True}).json()["link"]
    for raw, code in ((b"a=" * 70_000, 413), (b"&".join([b"a=1"] * 900), 413), (b"%ff=%fe&once=\xff", 422)):
        res = me.post(f"/form/{link}", content=raw, headers={"content-type": "application/x-www-form-urlencoded"})
        assert res.status_code == code and res.headers["content-type"].startswith("text/html"), raw[:9]


# -- the screens, in a real browser ----------------------------------------------------

BOX = "(s) => { const r = document.querySelector(s).getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, height: r.height } }"


def _step(key: str, state: str = "done", **more: Any) -> dict[str, Any]:
    return {"key": key, "title": f"Make the {key}", "engine": "", "engine_name": "", "who": "helper:Netie", "note": "", "tries": 1, "progress": None, "reached_at": None, "state": state,
            "started_at": "2026-12-22T10:00:00+00:00", "ended_at": "2026-12-22T10:00:09+00:00", "seconds": 9, "came": [{"kind": "fact", "text": "A line about what came out of this step."}] * 3, **more}  # fmt: skip


def _trail(**more: Any) -> dict[str, Any]:
    at = "2026-12-22T10:00:09+00:00"
    return {"id": "t1", "kind": "campaign", "title": "Year end offer", "who": "helper:Netie", "room": "r", "state": "done", "now": None, "made_at": at, "changed_at": at, "read_at": at, "moves": [],
            "steps": [_step(k) for k in ("figures", "message", "slides", "video", "email", "send")], "can_stop": False, "again": [], "ask": None, "draft": None, **more}  # fmt: skip


def _answers(page: Any, path: str, body: Any) -> None:
    """``body`` for what the page asks at ``path``. Reads asked for at the same moment go out as one, /crew/pack, and so past this: refused, each goes alone."""
    page.route("**/crew/pack?*", lambda r: r.fulfill(status=503))
    page.route(path, lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))


def test_the_job_of_a_chat_takes_half_of_it_at_most_and_scrolls_inside(whole: Any) -> None:
    app = whole()
    with app.serve() as base, chromium() as browser:
        helper = app.owner().post("/crew/bots", json={"name": "Sales"}).json()["id"]
        app.owner().put("/crew/company/workspace", json={"edition": "business"})  # or the first question of all stands over the top of the chat
        for width, height in ((1366, 773), (390, 844), (1366, 620)):
            page = browser.new_page(viewport={"width": width, "height": height})
            _answers(page, "**/crew/trail/room/*", {"trail": _trail(), "more": 0})
            page.goto(f"{base}/app#/messages/{helper}")
            page.click('.ms-trail [aria-label="Show each step"]')
            page.wait_for_selector(".trail__steps")
            chat, strip = page.evaluate(BOX, ".ms-chat"), page.evaluate(BOX, ".ms-trail")
            assert strip["height"] <= chat["height"] / 2 + 1, (width, height, strip, chat)
            assert page.evaluate("(() => { const e = document.querySelector('.trail__rest'); return e.scrollHeight > e.clientHeight + 20 && getComputedStyle(e).overflowY === 'auto' })()")
            page.evaluate("document.querySelector('.trail__step:last-child').scrollIntoView({ block: 'end' })")
            last, rest = page.evaluate(BOX, ".trail__step:last-child"), page.evaluate(BOX, ".trail__rest")
            assert last["bottom"] <= rest["bottom"] + 1
            page.close()


def test_the_vault_says_what_to_do_in_plain_words(whole: Any) -> None:
    app = whole()
    with app.serve() as base, chromium() as browser:
        for headers, title in (({}, "not switched on"), ({"x-forwarded-for": "192.168.1.9"}, "at the other computer")):
            page = browser.new_context(extra_http_headers=headers).new_page()
            page.goto(f"{base}/app#/vault")
            page.wait_for_selector(".vault-shut")
            said = page.inner_text(".vault-shut")
            assert title in said and page.locator(".vault-do li").count() == 2 and "Copy a note" in said, said
            assert "CREW_" not in page.inner_text("body") and "=0" not in said


def test_the_name_of_a_record_and_the_way_back_do_not_touch(whole: Any) -> None:
    app = whole()
    with app.serve() as base, chromium() as browser:
        me = app.owner()
        account = me.post("/crew/company/accounts", json={"name": "Meridian Print Works"}).json()["id"]
        for width in (1920, 1366, 1100, 390):
            page = browser.new_page(viewport={"width": width, "height": 768})
            page.goto(f"{base}/app#/customers/{account}")
            page.wait_for_selector(".page__in .head h1")
            back, name = page.evaluate(BOX, "#barBack svg"), page.evaluate(BOX, ".page__in .head h1")
            assert back["right"] <= name["left"] or back["bottom"] <= name["top"], (width, back, name)
            page.goto(f"{base}/app#/plan")
            page.wait_for_selector(".page--plan .blank h2")
            assert page.evaluate(BOX, ".page--plan .blank h2")["left"] >= 14 and page.evaluate(BOX, ".page--plan .blank .btn")["left"] >= 14
            page.close()


def test_a_job_says_what_it_was_for_and_the_same_job_is_one_line(whole: Any) -> None:
    app = whole()
    with app.serve() as base, chromium() as browser:
        file = {"id": "a" * 32, "name": "Reorder now 2026-12-18.xlsx", "kind": "xlsx", "size": 7000, "url": "/crew/outputs/files/" + "a" * 32, "picture": ""}
        made = [_step("figures", came=[]), _step("workbook", came=[{"kind": "file", "file": file}])]
        jobs = [_trail(id=f"t{n}", kind="workbook", title="Reorder now 2026-12-18.xlsx", steps=made) for n in range(3)]
        jobs += [_trail(id="t9", kind="deck", title="Business review", who="person", steps=[_step("figures", came=[]), _step("slides", "failed", came=[])], state="failed")]
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        _answers(page, "**/crew/trail?*", {"items": jobs})
        page.goto(f"{base}/app#/trail")
        page.wait_for_selector(".jobs__row")
        rows = page.locator(".jobs__row").all_inner_texts()
        assert len(rows) == 2 and ".xlsx" not in rows[0]
        assert "Reorder now, 18 Dec" in rows[0] and "Netie prepared a workbook from your figures" in rows[0] and "Download" in rows[0] and "2 earlier" in rows[0]
        assert "You asked for slides from your figures" in rows[1] and "did not work out" in rows[1]
        page.click("text=2 earlier")
        assert page.locator(".jobs__more li:visible").count() == 2


def test_the_team_room_shows_no_tokens_and_no_empty_time_line(whole: Any) -> None:
    app = whole()
    with app.serve() as base, chromium() as browser:
        helper = app.owner().post("/crew/bots", json={"name": "Sales"}).json()["id"]

        def view(end: str) -> dict[str, Any]:
            start = "2026-12-22T10:00:00+00:00"
            one = lambda i, name: {"id": i, "name": name, "state": "done", "now": "Finished", "tokens": 5555, "work": [{"from": start, "to": end}], "files": [{"name": "notes.md", "path": "notes.md"}], "steps": [], "steps_total": 0, "brief": ""}  # noqa: E731
            job = {"id": "j", "title": "Get me ready", "state": "done", "live": False, "started_at": start, "ended_at": end, "tokens": 9395, "token_limit": 0}
            return {"name": "Sales", "job": job, "jobs": [{"id": "j", "title": "Get me ready", "at": start}], "lead": one("a", "Sales"), "helpers": [one("b", "Figures")], "asks": [], "talk": [], "read_at": end, "most_at_once": 3}

        for end, short in (("2026-12-22T10:00:00+00:00", True), ("2026-12-22T10:07:00+00:00", False)):
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            _answers(page, f"**/crew/team/{helper}*", view(end))
            page.goto(f"{base}/app#/team/{helper}")
            page.wait_for_selector(".lane1")
            page.wait_for_timeout(300)
            said = page.inner_text(".team")
            assert "token" not in said and " 0 s" not in said and "notes.md" in said
            assert ("less than a minute" in said) == short and ("7 min" in said) != short
            assert page.locator(".lane__track:visible").count() == (0 if short else 2)
            page.close()
