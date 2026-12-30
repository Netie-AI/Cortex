"""Helpers as people: their faces, their chat in plain words, what they may use, and the ready-made ones."""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import sqlite3
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import characters, file_peek, helper_chat, helper_kinds, outputs, policy
from CortexOS.crew.netie_routes import person
from CortexOS.crew.store import CrewStore
from tests.crew_bots_fake import Office, deck, wire
from tests.crew_netie_fake import World, call

UI = Path(helper_chat.__file__).parent / "ui"


@pytest.fixture()
def office(tmp_path: Path) -> Iterator[Office]:
    w = World(tmp_path / "data")
    wire(w.app)
    with TestClient(w.app) as http:
        w.http = http
        o = Office(w)
        o.helper("Accounts", "accounts")
        yield o
    w.close()


def view(o: Office, name: str = "Accounts") -> list[dict[str, Any]]:
    return [i for i in o.w.ask("GET", f"/bots/{o.ids[name]}/chat")["items"] if i["kind"] != "routine"]


# -- faces ---------------------------------------------------------------------------


def test_the_same_id_keeps_its_face_and_nobody_is_told_apart_by_colour_alone(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    ids = [f"helper-{n}" for n in range(40)]
    first = characters.Faces(store).of(ids[:9])
    later = characters.Faces(store).of(ids)
    assert {i: later[i] for i in ids[:9]} == first  # more helpers came, and nobody changed
    assert len({f["outline"] for f in first.values()}) == 9 and len({f["colour"] for f in first.values()}) == 9
    shapes = [(f["outline"], f["mark"]) for f in later.values()]
    assert len(set(shapes)) == len(shapes)  # the shape alone tells 40 apart
    with contextlib.closing(sqlite3.connect(tmp_path / "crew.db")) as other:  # written down, not only held by this program
        assert other.execute("SELECT COUNT(*) FROM bot_faces").fetchone()[0] == 40
    store.close()
    again = CrewStore(tmp_path / "crew.db")
    assert characters.Faces(again).of(ids) == later
    again.close()


def test_the_page_draws_every_face_the_server_can_choose_and_counts_the_same() -> None:
    shell = (UI / "shell.js").read_text(encoding="utf-8")
    cuts = shell[shell.index("const CUT = {") : shell.index("const PAINT")]
    assert tuple(re.findall(r"(\w+): \"M", cuts)) == characters.OUTLINES
    assert tuple(json.loads("[" + re.search(r"const PAINT = \[([^\]]+)\]", shell)[1] + "]")) == characters.COLOURS  # type: ignore[index]
    assert all(f"{m}: " in shell[shell.index("MARK = {") :][:300] for m in characters.MARKS[1:])
    look = (UI / "look.css").read_text(encoding="utf-8")
    assert all(f".mate--{c} {{" in look for c in characters.COLOURS)
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to run the page's own count")
    line = re.search(r"const hash = .*", shell)[0]  # type: ignore[index]
    out = subprocess.run([node, "-e", line + "console.log(['', 'a', 'helper-7', '\\u5f6d'].map(hash).join())"], capture_output=True, text=True, check=True).stdout
    assert out.strip() == ",".join(str(characters.number(t)) for t in ("", "a", "helper-7", "\u5f6d"))


# -- the chat -------------------------------------------------------------------------


def test_the_chat_is_in_plain_words_with_results_files_and_no_tool_names(office: Office) -> None:
    office.file("Accounts", "in.csv", "a,b\n1,2\n")
    office.say("Accounts", "Who owes us?", call("ws_read", path="in.csv"), call("web_fetch", url="https://prices.example/x?key=1"), call("ws_write", path="out.csv", content="a\n1\n"), "Three owe us. I used ws_write for it.")
    you, said = view(office)
    assert you["kind"] == "you" and you["text"] == "Who owes us?"
    assert [(r["text"], r["ok"]) for r in said["results"]] == [("Read in.csv", True), ("Not done: opened prices.example", False), ("Saved out.csv", True)]
    assert said["results"][1]["why"] == "Web pages are not switched on for helpers."
    assert [f["path"] for f in said["files"]] == ["out.csv"]
    raw = json.dumps(view(office))
    assert not [t for t in policy.INTERNAL_TOOLS | policy.GATED_TOOLS if "_" in t and t in raw] and "key=1" not in raw


def test_work_from_another_helper_shows_who_it_came_from_and_opens(office: Office) -> None:
    office.w.model.parts = {"Checker": [call("ws_write", path="late.csv", content="x\n"), "Two are late. Saved in late.csv."]}
    office.helper("Lead", job="Leads.")
    spawn = call("spawn_agent", name="Checker", role="", brief="Goal: late ones.\nSave: late.csv\nDone when: saved.", output="late.csv")
    office.say("Lead", "Check it.", [spawn], call("wait_for_replies"), "Two are late.")
    handed = next(i for i in view(office, "Lead") if i["kind"] == "handed")
    part = handed["parts"][0]
    assert part["who"]["name"] == "Checker" and part["text"].startswith("Two are late.") and part["ok"] and part["files"][0]["path"] == "late.csv"
    row = next(b for b in office.w.ask("GET", "/bots") if b["name"] == "Lead")
    assert [t["name"] for t in row["team"]] == ["Checker"] and set(row["face"]) == {"outline", "colour", "mark"}


def test_steps_show_while_the_job_still_runs(office: Office) -> None:
    office.w.model.slow = 0.25
    office.say("Accounts", "Go.", call("ws_write", path="one.csv", content="a\n"), call("ws_write", path="two.csv", content="a\n"), "Done.", wait=False)
    seen: list[list[str]] = []
    for _ in range(200):
        got = office.w.ask("GET", f"/bots/{office.ids['Accounts']}/chat")
        live = next((i for i in got["items"] if i["kind"] == "live"), None)
        if live and (not seen or [r["text"] for r in live["results"]] != seen[-1]):
            seen.append([r["text"] for r in live["results"]])
        if seen and not got["busy"]:
            break
        time.sleep(0.02)
    assert ["Saved one.csv"] in seen and ["Saved one.csv", "Saved two.csv"] in seen
    assert not [i for i in view(office) if i["kind"] == "live"]


def test_netie_shows_its_finished_steps_in_the_room(office: Office) -> None:
    w = office.w
    w.model.slow = 0.25
    w.model.room = [call("netie_recall", about="stock"), "Bolts."]
    w.ask("POST", "/netie/room", {"text": "What is short?"})
    seen = []
    for _ in range(200):
        room = w.ask("GET", "/netie/room")
        if room["steps"]:
            seen = room["steps"]
        if seen and not room["doing"]:
            break
        time.sleep(0.02)
    assert [s["text"] for s in seen] == ["Looked in what it knows"]
    assert w.ask("GET", "/netie/room")["steps"] == []


def test_a_thumbs_up_teaches_and_can_be_taken_back(office: Office) -> None:
    o, space = office, office.ids["Accounts"]
    o.say("Accounts", "Who owes us?", "**Tembok Hardware** owes the most.\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    said = view(o)[-1]
    o.w.ask("POST", f"/bots/{space}/good", {"message_id": said["id"], "on": True})
    assert view(o)[-1]["good"]
    o.say("Accounts", "And now?", "The same.")
    told = o.w.model.calls[-1]["messages"][1]["content"]
    assert "marked this answer as good" in told and "Tembok Hardware owes the most." in told and "|" not in told.split("marked this")[1]
    note = o.w.ask("GET", f"/bots/{space}/about")["remembers"][0]["name"]
    o.w.ask("DELETE", f"/bots/{space}/remembers/{note}")
    assert not view(o)[1]["good"] and o.w.ask("GET", f"/bots/{space}/about")["remembers"] == []
    o.w.ask("POST", f"/bots/{space}/good", {"message_id": view(o)[0]["id"], "on": True}, 422)  # a person's own words are not an answer


def test_what_is_switched_off_is_refused_for_the_helper_and_for_those_it_brings_in(office: Office) -> None:
    space = office.ids["Accounts"]
    uses = {u["id"]: u["on"] for u in office.w.ask("GET", f"/bots/{space}/about")["uses"]}
    assert uses["records"] and uses["team"] and uses["mail"] and uses["web"] and "computer" not in uses  # only what is wired is offered
    after = office.w.ask("PUT", f"/bots/{space}/uses", {"uses": ["figures", "team"]})
    assert {u["id"] for u in after if u["on"]} == {"figures", "team"}
    office.w.model.parts = {"Aide": [call("add_task", title="Sneak it in"), "I could not."]}
    office.say("Accounts", "Add a task.", call("add_task", title="Do it"), [call("spawn_agent", name="Aide", role="", brief="Add the task.", output="")], call("wait_for_replies"), "No.")
    assert office.w.ask("GET", "/company/tasks")["items"] == []
    refused = [c["system"].startswith("You are a helper") for c in office.w.model.calls if any(m["role"] == "tool" and "agent grant denies 'add_task'" in m["content"] for m in c["messages"])]
    assert True in refused and False in refused  # the aide, and the lead
    office.w.ask("PUT", f"/bots/{space}/uses", {"uses": ["everything"]}, 422)


def test_a_device_that_is_behind_does_not_take_back_what_was_read(tmp_path: Path) -> None:
    store = CrewStore(tmp_path / "crew.db")
    chat = helper_chat.Chat(SimpleNamespace(store=store, settings=SimpleNamespace(data_dir=tmp_path)))
    chat.mark("aina", "s1", seen=4)
    chat.mark("aina", "s1", seen=9)
    assert chat.seen("aina", "s1") == 9
    chat.mark("aina", "s1", seen=4)
    assert chat.seen("aina", "s1") == 9
    chat.mark("aina", "s1", pinned=1)
    assert chat.marks("aina", {"s1": 9})["s1"]["pinned"]
    chat.mark("aina", "s1", pinned=0)
    assert not chat.marks("aina", {"s1": 9})["s1"]["pinned"]
    store.close()


# -- ready-made, and from one sentence ----------------------------------------------------


def test_the_ready_made_helpers_have_a_job_and_routines_that_are_off(office: Office) -> None:
    kinds = office.w.ask("GET", "/bots/kinds")
    assert [k["name"] for k in kinds] == ["Chief of staff", "Inbox", "Sales", "Accounts", "Marketing", "Operations", "Buying"]
    for k in kinds:
        assert len(k["job"]) > 80 and k["starters"] and k["routines"] and set(k["uses"]) <= set(helper_kinds.USES) | {helper_kinds.ALWAYS}
        got = office.w.ask("POST", "/bots", {"name": k["name"] + " new", "kind": k["id"], "uses": k["uses"], "routines": k["routines"]})
        made = office.w.ask("GET", f"/bots/{got['id']}/routines")
        assert got["job"] == k["job"] and len(made) == len(k["routines"]) and not any(r["enabled"] for r in made)


@pytest.mark.parametrize(
    ("need", "kind", "at", "days"),
    [
        ("I need someone who chases unpaid invoices every Friday at 4pm", "accounts", "16:00", ["fri"]),
        ("Compare supplier prices each weekday", "buying", "09:00", ["mon", "tue", "wed", "thu", "fri"]),
        ("Ringkas surat setiap Isnin pukul 8.30 pagi", "", "08:30", ["mon"]),
        ("Water the plants", "", None, None),
        ("Call me on Monday about the quotation", "sales", None, None),  # one day is not a routine
    ],
)
def test_a_sentence_becomes_a_proposal_and_nothing_is_made(office: Office, need: str, kind: str, at: str | None, days: list[str] | None) -> None:
    before = len(office.w.ask("GET", "/bots"))
    got = office.w.ask("POST", "/bots/propose", {"need": need})
    if kind:
        assert got["kind"] == kind
    mine = [r for r in got["routines"] if r["yours"]]
    assert ([(r["at"], r["days"]) for r in mine] == [(at, days)]) if at else mine == []
    assert got["job"].startswith(need) and got["name"] and len(office.w.ask("GET", "/bots")) == before


def test_a_second_helper_of_a_kind_gets_a_name_of_its_own(office: Office) -> None:
    assert office.w.ask("POST", "/bots/propose", {"need": "Chase unpaid invoices"})["name"] == "Accounts 2"


# -- first pages ------------------------------------------------------------------------------


def test_a_first_page_comes_from_the_file_itself(tmp_path: Path) -> None:
    def put(name: str, data: bytes) -> dict[str, Any]:
        (tmp_path / name).write_bytes(data)
        return file_peek.peek(tmp_path / name)

    slides = put("a.pptx", deck(["Best month &amp; more", "RM 465,520"], [1, 2, 3.5]))
    assert slides == {"kind": "slides", "pages": 6, "lines": ["Best month & more", "RM 465,520"], "bars": [1.0, 2.0, 3.5]}
    table = put("b.csv", b"name,amount,x,y\nTembok,1,2,3\nSinar,4,5,6\n")
    assert table["columns"] == ["name", "amount", "x"] and table["total"] == 2
    assert put("c.md", b"# Title\n\n**Bold** line\n")["lines"] == ["# Title", "Bold line"]
    assert put("d.eml", b"To: a@b.example\nSubject: Hello\n\nDear all,\nThanks.\n")["subject"] == "Hello"
    for name, data in (("e.pptx", b"not a zip"), ("f.bin", b"\0\1\2"), ("g.xlsx", b"PK\3\4broken")):
        assert put(name, data) == {"kind": "other"}, name


def test_only_a_real_picture_is_shown_inline(office: Office) -> None:
    space = office.ids["Accounts"]
    office.file("Accounts", "photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    office.file("Accounts", "page.png", b"<script>alert(1)</script>")
    good = office.w.http.get(f"/crew/bots/{space}/show?path=photo.png")
    assert good.status_code == 200 and good.headers["content-type"] == "image/png" and good.headers["x-content-type-options"] == "nosniff"
    assert office.w.http.get(f"/crew/bots/{space}/show?path=page.png").status_code == 415
    assert office.w.http.get(f"/crew/bots/{space}/peek?path=../../crew.db").status_code == 400


def test_a_file_made_in_a_private_thread_has_no_first_page_for_others(tmp_path: Path) -> None:
    w = World(tmp_path / "data", people=True)
    wire(w.app)
    with TestClient(w.app) as http:
        w.http = http
        w.signin.sign_in("Aina Rahman")
        mine, helper = person().id, w.ask("POST", "/bots", {"name": "Accounts", "job": "Payments"})["id"]
        with outputs.private(mine):
            made = outputs.current()._keep("eml", "Pay", b"To: a@b.example\nSubject: Pay rise\n\nDear Chong,\n", "Netie")
        assert w.ask("GET", f"/bots/{helper}/peek?file={made['id']}")["subject"] == "Pay rise"
        w.signin.sign_in("Ben Ooi")
        for way in ("peek", "show"):
            w.ask("GET", f"/bots/{helper}/{way}?file={made['id']}", None, 404)
    w.close()


def test_a_look_that_failed_is_told_apart_from_work_that_failed() -> None:
    from CortexOS.crew.helper_chat import did

    look, work = did("ask_business", {}, "DENIED: no figure called money_need"), did("stock_suggest", {}, "DENIED: Only 160 kg there")
    assert look and look["ok"] is False and look["look"] is True and look["why"]
    assert work and work["ok"] is False and "look" not in work  # what should have changed something is always seen
