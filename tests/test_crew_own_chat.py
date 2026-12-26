"""Each person's own chat with Netie, and the room of everyone beside it. Everything goes over the real server with people who are
signed in. Only the model is a script."""

from __future__ import annotations

import io
import json
import re
import threading
import time
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from CortexOS.crew import bots
from CortexOS.crew.netie_brain import COMPANY_ROOM
from CortexOS.crew.store import CrewStore
from tests.crew_joined import Joined
from tests.crew_netie_fake import call
from tests.test_crew_signin import walk

pytest_plugins = ["tests.test_crew.conftest"]


def ok(got: httpx.Response, code: int = 200) -> Any:
    assert got.status_code == code, (got.request.url, got.status_code, got.text[:300])
    return got.json()


def room(who: httpx.Client, thread: str = "") -> dict[str, Any]:
    return dict(ok(who.get("/crew/netie/room", params={"thread": thread} if thread else {})))


def write(app: Joined, who: httpx.Client, text: str, *steps: Any, thread: str = "") -> dict[str, Any]:
    """Write a line and wait until Netie has done ``steps``."""
    app.model.room = list(steps)
    got = ok(who.post("/crew/netie/room", json={"text": text, "thread": thread}), 201)
    app.idle(room(who, thread)["space_id"])
    return dict(got)


def said(view: dict[str, Any]) -> list[str]:
    return [m["text"] for m in view["messages"]]


def person_id(who: httpx.Client) -> str:
    return str(ok(who.get("/crew/signin/me"))["person"]["id"])


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    """Olga, Ben and Ann write here, Vic only reads. Its tests stand first: a second company takes over what the parts keep."""
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("own"), patch)
    yield made
    made.close()
    patch.undo()


@pytest.fixture()
def fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path / "fresh", monkeypatch)
    yield made
    made.close()


# -- my own chat --------------------------------------------------------------------------------------


def inside(data: bytes) -> str:
    """Everything readable in an answer, also in a zip and in the workbooks inside it."""
    if data[:2] != b"PK":
        return data.decode("utf-8", "replace")
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        return "\n".join([n + "\n" + inside(pack.read(n)) for n in pack.namelist()])


def looks(app: Joined, ids: dict[str, str]) -> Iterator[tuple[str, dict[str, str]]]:
    """Every address that can be read, with each id in the place of its names, and the id of the chat said beside it."""
    pages = sorted({p for p, method in walk(app.app.routes) if method == "GET" and p.startswith("/crew/") and not re.search(r"/(events|bells|pack)\b", p)})
    beside: list[dict[str, str]] = [{"thread": ids["chat"], "chat": ids["chat"], "ref": f"chats/{ids['chat']}"}, {"space_id": ids["chat"]}, {"room": ids["chat"]}, {}]
    for page in pages:
        if "{" in page:
            yield from ((re.sub(r"\{[^}]+\}", one, page), {}) for one in ids.values())
        else:
            yield from ((page, more) for more in beside)


def test_what_i_ask_in_my_own_chat_is_nowhere_for_anybody_else(app: Joined) -> None:
    question, answer = "How much do we pay the new driver from Zanzibar?", "Quokka, 4,200 a month."
    assert write(app, app.ben, question, answer, thread="me")["answering"] is True
    mine = room(app.ben, "me")
    assert (mine["own"], mine["private"], said(mine)) == (True, True, [question, answer])
    ok(app.ben.post(f"/crew/bots/{mine['space_id']}/files", params={"name": "Zanzibar pay.txt"}, content=b"Quokka, 4,200 a month"))
    write(app, app.ben, "Please read this.\n\nFiles: Zanzibar pay.txt", "I read it.", thread="me")
    job = ok(app.ben.post("/crew/jobs", json={"goal": "The Quokka letter", "room": mine["space_id"]}))["id"]
    ids = {"chat": mine["space_id"], "question": mine["messages"][0]["id"], "answer": mine["messages"][1]["id"], "job": job, "person": person_id(app.ben)}
    assert "Quokka" in app.ben.get("/crew/docs/find", params={"q": "Quokka"}).text and "Quokka" in app.ben.get("/crew/jobs").text  # it is there to be found
    for who, name in ((app.owner, "the owner"), (app.vic, "a viewer")):
        seen, looked = "", 0
        for url, more in looks(app, ids):
            got = who.get(url, params={"q": "Quokka", **more})
            words, looked = inside(got.content), looked + 1
            assert got.status_code < 500 and not re.search(r"Quokka (?!\")|Quokka,|Zanzibar", words), (name, url, more, got.status_code, words[:400])
            seen += words
        assert looked > 900 and "Ben Member" in seen, name  # it did look, and found what everybody may know
        faces = ok(who.post("/crew/links/page", json={"refs": [f"chats/{ids['chat']}", f"jobs/{job}"], "texts": []}))["faces"]
        assert len(faces) == 2 and all(f.get("hidden") for f in faces.values())
        with who.stream("GET", "/crew/bells", params=[("p", f"/crew/spaces/{ids['chat']}/events")]) as bell:
            assert next(line for line in bell.iter_lines() if ids["chat"] in line).endswith("404]"), "the bell of somebody else's chat"
        for path, body in (("/crew/netie/room", {"text": "hello", "thread": ids["chat"]}), (f"/crew/spaces/{ids['chat']}/messages", {"text": "hello"}), ("/crew/netie/room/ask", {"id": ids["question"]})):
            assert who.post(path, json=body).status_code in {403, 404}, path


def test_everyone_has_one_lasting_chat(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    make = CrewStore.create_space
    monkeypatch.setattr(CrewStore, "create_space", lambda *a: (time.sleep(0.05), make(*a))[1])  # so that all of them are there while it is made
    got: list[str] = []
    windows = [threading.Thread(target=lambda: got.append(room(app.ann, "me")["space_id"])) for _ in range(8)]  # eight windows open it at the same moment
    for w in windows:
        w.start()
    for w in windows:
        w.join()
    assert len(got) == 8 and len(set(got)) == 1, got
    data = bots.BotStore(app.crew.store)
    assert [r["id"] for r in data.rooms(person_id(app.ann))] == got[:1]
    thread = app.private(app.ann)
    assert thread != got[0] and app.private(app.ann) == thread  # a private thread is something else, also while the chat is empty
    view = room(app.ann, "me")
    assert view["space_id"] == got[0] and [t["id"] for t in view["threads"]] == [thread]
    assert room(app.owner, "me")["space_id"] not in {got[0], room(app.ben, "me")["space_id"]}
    assert not {got[0], thread} & {b["id"] for b in ok(app.ann.get("/crew/bots"))}


def test_what_is_told_in_my_own_chat_stays_mine(app: Joined) -> None:
    got = write(app, app.ben, "Remember that our margin on bolts is thin. From now on I want shorter answers.", "Noted.", thread="me")
    assert [k["text"] for k in got["kept"]] == ["Our margin on bolts is thin", "From now on I want shorter answers"] and got["refused"] == []
    assert all(k["private"] for k in got["kept"])
    app.model.calls.clear()
    write(app, app.ben, "And the margin?", "Thin.", thread="me")
    assert "margin on bolts is thin" in app.model.calls[-1]["messages"][1]["content"]
    app.model.calls.clear()
    write(app, app.ben, "@Netie what do you know?", "Little.")
    assert "margin" not in json.dumps(app.model.calls[-1]["messages"])
    for who in (app.owner, app.ann, app.vic):
        assert "margin" not in who.get("/crew/netie/known").text
    assert "margin" not in app.owner.get("/crew/netie/instructions").text


# -- links ----------------------------------------------------------------------------------------------


def test_every_link_opens_the_chat_where_the_thing_stands(app: Joined) -> None:
    thread = app.private(app.ben)
    faces, names = {}, []
    for at, go in {"me": "netie/me", "": "netie", thread: f"netie/t/{thread}"}.items():
        ask = f"Which branch, {go}?"
        write(app, app.ben, f"Netie, look at the branch for {go}", [call("ask_person", question=ask, options=["Klang", "Ipoh"])], "I wait.", thread=at)
        space = room(app.ben, at)["space_id"]
        [question] = [q for q in ok(app.ben.get("/crew/questions")) if q["question"] == ask]
        assert question["go"] == go and question["space_id"] == space
        assert ok(app.ben.get("/crew/check/one", params={"ref": f"question/{question['id']}"}))["open"] == go
        assert go in {x["go"] for x in ok(app.ben.get("/crew/docs/find", params={"q": "branch", "kinds": "message"}))["items"]}
        approval = app.crew.store.create_confirm(space, run_id=None, agent_id=None, tool="ws_write", args={"path": "a.md"})
        assert ok(app.ben.get("/crew/check/one", params={"ref": f"approval/{approval['id']}"}))["open"] == go
        faces = ok(app.ben.post("/crew/links/page", json={"refs": [f"chats/{space}"], "texts": []}))["faces"]
        assert faces[f"chats/{space}"]["go"] == f"messages/{go}"
        names.append(faces[f"chats/{space}"]["name"])
    assert names == ["Netie", "Everyone", "Private thread"]
    found = {x["go"]: x["place"] for x in ok(app.ben.get("/crew/docs/find", params={"q": "branch", "kinds": "message"}))["items"]}
    assert (found["netie/me"], found["netie"], found[f"netie/t/{thread}"]) == ("Message to Netie", "Message in Everyone", "Private thread with Netie")


def test_a_draft_of_my_own_opens_in_my_own_chat(app: Joined) -> None:
    for at, go in {"me": "messages/netie/me", "": "messages/netie"}.items():
        write(app, app.ben, "Netie, prepare the low stock", [call("prepare_draft", what="list", figure="low_stock", title=f"Low stock for {at or 'all'}")], "Ready.", thread=at)
        [card] = [c for c in room(app.ben, at)["cards"] if c["title"].endswith(at or "all")]
        assert ok(app.ben.get("/crew/check/one", params={"ref": f"card/{card['id']}"}))["open"] == go
    assert not [c for c in room(app.ben)["cards"] if c["title"].endswith("me")] and "Low stock for me" not in app.ann.get("/crew/netie/dock").text


def test_the_panel_and_the_list_know_both_chats(app: Joined) -> None:
    write(app, app.ben, "And then?", "That is all.", thread="me")
    write(app, app.ann, "Ben, good evening")
    mine, all_ = ok(app.ben.get("/crew/netie/dock"))["chats"]
    assert (mine["thread"], all_["thread"]) == ("me", "") and mine["space_id"] == room(app.ben, "me")["space_id"]
    assert [(c["last"]["who"], c["last"]["text"], c["new"]) for c in (mine, all_)] == [("Netie", "That is all.", True), ("Ann Member", "Ben, good evening", True)]
    ok(app.ben.post(f"/crew/bots/{all_['space_id']}/seen", json={"seq": 10_000}))
    assert [c["new"] for c in ok(app.ben.get("/crew/netie/dock"))["chats"] if c["thread"] == ""] == [False]
    only = ok(app.vic.get("/crew/netie/dock"))["chats"]
    assert [c["thread"] for c in only] == [""]  # who only reads has the one room


# -- everyone -----------------------------------------------------------------------------------------


def test_the_room_of_everyone_says_who_reads_it(app: Joined) -> None:
    for who in (app.owner, app.ben, app.vic):
        view = room(who)
        assert view["several"] and not view["private"] and not view["own"]
        assert view["people"] == ["Olga Owner", "Ben Member", "Ann Member", "Vic Viewer"]
    assert room(app.vic, "me")["space_id"] == room(app.vic)["space_id"]  # who only reads has nobody to ask, so nothing is made for them
    assert bots.BotStore(app.crew.store).rooms(person_id(app.vic)) == []
    ann = f"/crew/signin/people/{person_id(app.ann)}"
    ok(app.owner.patch(ann, json={"money": False}))
    assert app.ann.get("/crew/netie/room").status_code == 403 and "Ann Member" not in room(app.owner)["people"]  # all of Chat is closed to her
    ok(app.owner.patch(ann, json={"money": True}))


def test_netie_answers_everyone_when_it_is_named_or_just_answered(fresh: Joined) -> None:
    app = fresh
    assert write(app, app.ben, "Good morning all")["answering"] is False  # also when nobody else has written yet
    assert write(app, app.ben, "Which customers pay late?")["answering"] is False
    assert write(app, app.ben, "@Netie which customers pay late?", "Kasturi does.")["answering"] is True
    assert write(app, app.ann, "Since when", "Since May.")["answering"] is True  # right after its own answer
    assert write(app, app.ann, "Ben, can you call them?")["answering"] is False
    assert write(app, app.ben, "Yes, today")["answering"] is False
    assert write(app, app.ben, "Netie, who else?", "Nobody.")["answering"] is True
    assert write(app, app.ben, "Annual list next please", "Here it is.")["answering"] is True  # Ann is not the beginning of it
    view = room(app.ben)
    assert [m["text"] for m in view["messages"] if m.get("quiet")] == ["Good morning all", "Which customers pay late?", "Ben, can you call them?", "Yes, today"]


def test_a_line_that_netie_stayed_out_of_is_asked_with_one_press(fresh: Joined) -> None:
    app = fresh
    line = write(app, app.ben, "Which customers pay late?")["id"]
    write(app, app.ann, "No idea, sorry")
    for who, code in ((app.ann, 404), (app.vic, 403)):
        assert who.post("/crew/netie/room/ask", json={"id": line}).status_code == code
    app.model.room, had = ["Ben, Kasturi does, since May."], len(app.model.calls)
    assert ok(app.ben.post("/crew/netie/room/ask", json={"id": line}), 201)["answering"] is True
    app.idle(room(app.ben)["space_id"])
    view = room(app.ann)
    assert said(view) == ["Which customers pay late?", "No idea, sorry", "Ben, Kasturi does, since May."]  # nothing is said twice
    assert not view["messages"][0].get("quiet") and view["messages"][1]["quiet"]
    sent = json.dumps(app.model.calls[had]["messages"])
    assert '\\"answer this line now\\": {\\"who\\": \\"Ben Member\\", \\"said\\": \\"Which customers pay late?\\"}' in sent  # Ann's line came after it
    assert app.ben.post("/crew/netie/room/ask", json={"id": line}).status_code == 409
    write(app, app.ben, "Thanks!", "Any time.")
    assert "answer this line now" not in json.dumps(app.model.calls[-1]["messages"])


def test_a_line_asked_while_netie_works_waits_in_its_place(fresh: Joined) -> None:
    app = fresh
    line = write(app, app.ben, "Which customers pay late?")["id"]
    app.model.slow, app.model.room = 0.6, ["Good morning.", "Kasturi does."]
    ok(app.ann.post("/crew/netie/room", json={"text": "Netie, good morning"}), 201)
    ok(app.ben.post("/crew/netie/room/ask", json={"id": line}), 201)
    view = room(app.ben)
    assert said(view)[0] == "Which customers pay late?" and view["messages"][0]["waits"] and view["next"] == []  # it stands where it was said
    app.until(lambda: "Kasturi does." in said(room(app.ben)))
    view = room(app.ben)
    assert said(view)[1:] == ["Netie, good morning", "Good morning.", "Kasturi does."] and not any(m.get("waits") for m in view["messages"])


def test_two_people_who_ask_at_once_both_get_their_answer(fresh: Joined) -> None:
    app = fresh
    app.model.slow, app.model.room = 0.6, ["Kasturi pays late.", "Bolts are low."]
    ok(app.ann.post("/crew/netie/room", json={"text": "Netie, who pays late?"}), 201)
    ok(app.ben.post("/crew/netie/room", json={"text": "@Netie what is low?"}), 201)  # it writes the first answer just now
    app.until(lambda: "Bolts are low." in said(room(app.ben)))
    assert said(room(app.ann)) == ["Netie, who pays late?", "Kasturi pays late.", "@Netie what is low?", "Bolts are low."]


def test_a_password_in_a_line_to_everyone_is_covered_too(fresh: Joined) -> None:
    write(fresh, fresh.ben, "Ann, the wifi password is Tembusu#2026")
    assert "wifi password" in said(room(fresh.ann))[-1] and "Tembusu#2026" not in json.dumps(room(fresh.ann))
    kept = [f for f in Path(fresh.crew.settings.data_dir).rglob("*") if f.is_file()]
    assert any(b"wifi password" in f.read_bytes() for f in kept), "the line is kept"
    assert not [f.name for f in kept if b"Tembusu#2026" in f.read_bytes()], "and the password is in no file"


# -- one person ----------------------------------------------------------------------------------------


def test_one_person_alone_has_the_one_chat_as_before(fresh: Joined) -> None:
    app = fresh
    write(app, app.ben, "Good morning all")
    write(app, app.owner, "How much do we pay Ben?", "4,200.", thread="me")
    own = room(app.owner, "me")["space_id"]
    assert ok(app.owner.get("/crew/company/workspace"))["several"] is True
    for who in (app.ben, app.ann, app.vic):
        assert app.owner.delete(f"/crew/signin/people/{person_id(who)}").status_code == 200
    assert ok(app.owner.get("/crew/company/workspace"))["several"] is False
    view = room(app.owner, "me")
    assert view["space_id"] == room(app.owner)["space_id"] and not view["several"] and said(view) == ["Good morning all"]
    assert [t["id"] for t in view["threads"]] == [own] and said(room(app.owner, own)) == ["How much do we pay Ben?", "4,200."]  # nothing is lost
    assert write(app, app.owner, "What is low in stock?", "Bolts.")["answering"] is True  # nobody has to name it
    app.ben = app.join("member", "Ben Again")
    assert room(app.owner, "me")["space_id"] == own and [m["text"] for m in room(app.ben)["messages"]] == ["Good morning all", "What is low in stock?", "Bolts."]
    assert said(room(app.ben, "me")) == []


def test_who_can_read_decides_and_not_how_the_space_looks(fresh: Joined) -> None:
    """Personal and Business are words and a menu. One press changes them while three people are in it, and everybody goes on opening it."""
    app = fresh
    space = "/crew/company/workspace"
    write(app, app.owner, "What do we pay the driver, Quokka?", "4,200.", thread="me")
    own = room(app.owner, "me")["space_id"]
    ok(app.owner.put(space, json={"edition": "personal"}))
    assert ok(app.ben.get(space))["several"] is True
    for who, name in ((app.owner, "Olga"), (app.ben, "Ben")):
        write(app, who, f"Quokka, only for {name}", "Yes.", thread="me")
        view = room(who, "me")
        assert view["own"] and view["private"] and said(view)[-2:] == [f"Quokka, only for {name}", "Yes."]
        assert [c["thread"] for c in ok(who.get("/crew/netie/dock"))["chats"]] == ["me", ""]
    assert room(app.owner, "me")["space_id"] == own and room(app.ben)["people"] == ["Olga Owner", "Ben Member", "Ann Member", "Vic Viewer"]
    assert write(app, app.ben, "Dinner at eight")["answering"] is False  # people talk to each other there, in a family too
    for edition in ("personal", "business"):
        ok(app.owner.put(space, json={"edition": edition}))
        assert said(room(app.ann)) == ["Dinner at eight"] and "Quokka" not in app.ann.get("/crew/docs/find", params={"q": "Quokka"}).text, edition


@pytest.mark.parametrize("edition", ["business", "personal"])
def test_one_person_is_alone_with_netie_in_both(fresh: Joined, edition: str) -> None:
    app = fresh
    ok(app.owner.put("/crew/company/workspace", json={"edition": edition}))
    for who in (app.ben, app.ann, app.vic):
        app.owner.delete(f"/crew/signin/people/{person_id(who)}")
    assert write(app, app.owner, "Plan my week", "Here it is.", thread="me")["answering"] is True
    view = room(app.owner, "me")
    assert not view["several"] and not view["private"] and said(view) == ["Plan my week", "Here it is."]
    assert [(c["thread"], c["last"]["text"]) for c in ok(app.owner.get("/crew/netie/dock"))["chats"]] == [("me", "Here it is.")]
    # Ben comes, and her page does not know it yet: the words and the file go where only she reads, whatever the page still shows.
    app.ben = app.join("member", "Ben Again")
    got = app.owner.post(f"/crew/bots/{view['space_id']}/files", params={"name": "pay.txt", "alone": "true"}, content=b"Quokka 4,200")
    assert got.status_code == 409 and "pay.txt" not in app.ben.get("/crew/docs/files").text
    write(app, app.owner, "What do we pay Ben?", "4,200.", thread="me")
    assert said(room(app.owner, "me")) == ["What do we pay Ben?", "4,200."] and said(room(app.ben)) == ["Plan my week", "Here it is."]


def test_the_first_look_makes_one_room_however_many_ask_at_once(fresh: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    """The page asks for the panel and for the chat in one packet. On a new copy each of the two made a room of its own: the page stood in
    the one, and what was said went into the other."""
    slowly = bots.BotStore._new_room
    monkeypatch.setattr(bots.BotStore, "_new_room", lambda self, *a, **k: (time.sleep(0.3), slowly(self, *a, **k))[1])
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(lambda i: ok(fresh.owner.get("/crew/netie/dock" if i % 2 else "/crew/netie/room")), range(6)))
    assert len({g["space_id"] for g in got}) == 1 and len(bots.BotStore(fresh.crew.store).rooms(COMPANY_ROOM)) == 1
