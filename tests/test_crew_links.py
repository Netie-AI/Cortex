"""Links everywhere, over the whole app: who sees what, what a name means, renames, things that are gone, and what links here.

Every private thing here is Ben's. ``SECRET`` is in each of their names, so one look over an answer shows whether anything got out.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew import (
    apps,
    company,
    docs_store,
    film,
    find_index,
    flow_make,
    links,
    links_about,
    mail,
    netie_brain,
    outputs,
    past_work,
    questions,
    skills_store,
    web_store,
)
from tests.crew_joined import Joined
from tests.crew_links_dev import fill, ok

SECRET = "Zebrafish"
HIDDEN = {"hidden": True, "name": "something you cannot open"}


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("links"), patch)
    yield made
    made.close()
    patch.undo()


@pytest.fixture(scope="module")
def has(app: Joined) -> SimpleNamespace:
    return fill(app)


def ask(who: Any, *texts: str, refs: Any = (), outside: bool = False) -> dict[str, Any]:
    return ok(who.post("/crew/links/page", json={"refs": list(refs), "texts": [{"t": t, "outside": outside} for t in texts]}))


def seen(who: Any, text: str, *, outside: bool = False) -> list[tuple[str, Any]]:
    """The pieces of the text that became links, as this person gets them."""
    raw = text.encode("utf-16-le")
    return [(raw[f["a"] * 2 : f["b"] * 2].decode("utf-16-le"), f.get("ref") or f["many"]) for f in ask(who, text, outside=outside)["found"][0]]


def one(who: Any, ref: str) -> dict[str, Any]:
    return ask(who, refs=[ref])["faces"][ref]


def person_id(who: Any) -> str:
    return str(ok(who.get("/crew/signin/me"))["person"]["id"])


@pytest.fixture(scope="module")
def private(app: Joined, has: SimpleNamespace) -> dict[str, str]:
    """One thing of Ben's alone for each kind that can be somebody's own."""
    ben, now = person_id(app.ben), "2026-12-01T08:00:00+00:00"
    me = netie_brain.Person(ben, "Ben Member", "member")
    out: dict[str, str] = {}
    out["events"] = ok(app.ben.post("/crew/calendar/events", json={"title": f"{SECRET} doctor", "start": "2027-01-05T15:00", "end": "2027-01-05T16:00", "private": True, "about": f"accounts/{has.cafe}"}))["id"]
    thread = app.private(app.ben)
    app.crew.store.add_message(thread, "user", f"{SECRET} plan about Harbour Cafe (A-1) and T-1")
    out["chats"] = thread
    app.crew.store._db.execute("UPDATE spaces SET title = ? WHERE id = ?", (f"{SECRET} thread", thread))
    app.crew.store._db.commit()
    out["questions"] = questions.store_for(app.crew.settings.data_dir).ask(thread, "Netie", {"question": f"Which {SECRET} first?", "options": ["One", "Two"]})["id"]
    out["apps"] = apps.current().new("page", f"{SECRET} price page", {"hash": "h"}, me, "made")
    fid = uuid.uuid4().hex
    with film.current().db() as db:
        db.execute("INSERT INTO films (id, title, who, private_to, state, body, day, made_at, changed_at) VALUES (?,?,?,?,?,?,?,?,?)", (fid, f"{SECRET} film reel", "Ben", ben, film.DRAFT, '{"scenes": []}', "", now, now))
    out["films"] = fid
    with outputs.private(ben):
        out["files"] = "made-" + outputs.current()._keep("csv", f"{SECRET} price list", b"a,b\n1,2\n", "Netie")["id"]
    out["skills"] = uuid.uuid4().hex[:12]
    with skills_store.current().db(write=True) as db:
        db.execute("INSERT INTO skills (id, slug, owner, version, parts, made_from, made_at, made_by, changed_at, changed_by) VALUES (?,?,?,1,?,'sentence',?,?,?,?)", (out["skills"], "z", ben, json.dumps({"title": f"{SECRET} quote skill", "what": "x"}), now, "Ben", now, "Ben"))
    out["past"] = "past" + uuid.uuid4().hex[:12]
    with past_work.current().view() as db:
        columns = "id, owner, owner_name, folder, title, kind, at, brought, words, hidden, notes, mark, words_mark, sketch, name_key, family, body"
    del db
    raw = sqlite3.connect(past_work.current().path)
    raw.execute(f"INSERT INTO docs ({columns}) VALUES ({','.join('?' * 17)})", (out["past"], ben, "Ben Member", "old", f"{SECRET} old offer", "doc", now, now, 3, "{}", "[]", "m", "w", b"", "k", out["past"], past_work._pack([])))
    raw.commit()
    raw.close()
    out["web"] = web_store.current().new_job("research", f"{SECRET} suppliers", web_store.By("Ben", owner=ben), {}, "done")
    flow = uuid.uuid4().hex[:12]
    with flow_make.current().db() as db:
        db.execute("INSERT INTO flows (id, owner, version, say, notes, room, made_at, made_by, changed_at) VALUES (?, ?, 1, '', '[]', '', ?, 'Ben', ?)", (flow, ben, now, now))
        db.execute("INSERT INTO versions VALUES (?, 1, 0, ?, '[]', ?, 'Ben')", (flow, json.dumps({"name": f"{SECRET} weekly flow", "steps": [], "at": "", "days": []}), now))
    out["flows"] = flow
    return {k: f"{k}/{v}" for k, v in out.items()}


def nobodys(ref: str) -> str:
    """An id of the same kind that never was."""
    kind, _, rid = ref.partition("/")
    return f"{kind}/{'made-' + 'f' * 32 if kind == 'files' else 'f' * len(rid)}"


# -- rights --------------------------------------------------------------------------------------------------------


def test_the_owner_of_a_private_thing_sees_its_chip(app: Joined, private: dict[str, str]) -> None:
    faces = ask(app.ben, refs=private.values())["faces"]
    assert {r: SECRET in f["name"] for r, f in faces.items()} == dict.fromkeys(private.values(), True)


def test_somebody_elses_private_thing_is_the_same_answer_as_one_that_never_was(app: Joined, private: dict[str, str]) -> None:
    for who in (app.owner, app.ann, app.vic):
        for ref in private.values():
            for at in (ref, nobodys(ref)):
                assert one(who, at) == HIDDEN, at
                assert ok(who.get("/crew/links/about", params={"ref": at})) == HIDDEN, at
                assert ok(who.get("/crew/links/back", params={"ref": at})) == {"items": [], "more": False}, at


def test_a_private_name_is_not_found_offered_or_counted(app: Joined, private: dict[str, str]) -> None:
    text = f"The {SECRET} price page, the {SECRET} weekly flow, {SECRET} doctor, {SECRET} film reel and {SECRET} quote skill"
    assert {t for t, _ in seen(app.ben, text)} >= {f"{SECRET} price page", f"{SECRET} weekly flow", f"{SECRET} film reel", f"{SECRET} quote skill"}
    for who in (app.owner, app.ann, app.vic):
        assert ask(who, text) == {"faces": {}, "found": [[]]}
        assert ok(who.get("/crew/links/pick", params={"q": SECRET})) == {"items": []}
        assert ok(who.get("/crew/docs/mention", params={"q": SECRET})) == {"items": []}


def test_a_private_message_is_not_among_what_links_here(app: Joined, has: SimpleNamespace, private: dict[str, str]) -> None:
    mine = ok(app.ben.get("/crew/links/back", params={"ref": f"accounts/{has.cafe}"}))["items"]
    assert sum(SECRET in json.dumps(x) for x in mine) == 2  # the message in his thread and the event about them
    for who in (app.owner, app.ann, app.vic):
        for ref in (f"accounts/{has.cafe}", f"tasks/{has.call}"):
            got = ok(who.get("/crew/links/back", params={"ref": ref}))
            assert got["items"] and SECRET not in json.dumps(got) and not got["more"]
    # a kind with no second look of its own: who may see it stands in the index
    find_index.current().add("doc", "fffffffffff1", f"{SECRET} index", "T-1", "Docs", [person_id(app.ben)], go="docs/x")
    try:
        assert SECRET in app.ben.get("/crew/links/back", params={"ref": f"tasks/{has.call}"}).text and SECRET not in app.owner.get("/crew/links/back", params={"ref": f"tasks/{has.call}"}).text
    finally:
        find_index.current().remove("doc", "fffffffffff1")


def test_a_private_twin_does_not_change_what_others_see(app: Joined, has: SimpleNamespace) -> None:
    """Whether a name is only one thing must not tell that somebody has a private one of the same name."""
    apps.current().new("page", "Delivery slots", {"hash": "h"}, netie_brain.Person(person_id(app.ben), "Ben Member", "member"), "made")
    assert seen(app.owner, "See Delivery slots") == [("Delivery slots", f"tables/{has.table}")]
    [(words, many)] = seen(app.ben, "See Delivery slots")
    assert words == "Delivery slots" and isinstance(many, list) and len(many) == 2
    for _ in range(25):  # and many of them do not push the one that is there for everybody aside
        apps.current().new("page", "Delivery slots", {"hash": "h"}, netie_brain.Person(person_id(app.ben), "Ben Member", "member"), "made")
    assert seen(app.owner, "See Delivery slots") == [("Delivery slots", f"tables/{has.table}")]


def test_a_doc_carries_no_name_of_a_private_thing_to_others_or_on_the_disk(app: Joined, private: dict[str, str]) -> None:
    made = ok(app.ben.post("/crew/docs", json={"title": "Shared", "md": f"Look at [{SECRET} doctor](netie:{private['events']}) and [{SECRET} words](netie:{private['chats']})."}))
    assert f"{SECRET} doctor" in json.dumps(made)
    for who in (app.owner, app.vic):
        got = who.get(f"/crew/docs/{made['id']}")
        assert SECRET not in got.text and got.text.count("something you cannot open") == 2
        assert SECRET not in who.get(f"/crew/docs/{made['id']}/export?format=md").text
    # that a doc names it is Ben's to know: for the others there is no such thing, so nothing links to it
    assert [x["ref"] for x in ok(app.ben.get("/crew/links/back", params={"ref": private["events"]}))["items"]] == [f"docs/{made['id']}"]
    assert ok(app.owner.get("/crew/links/back", params={"ref": private["events"]})) == {"items": [], "more": False}
    with docs_store.current().db() as db:
        assert SECRET not in "".join(str(tuple(r)) for r in db.execute("SELECT * FROM docs"))
    assert SECRET not in json.dumps(ok(app.owner.get("/crew/docs/find", params={"q": "Shared"})))


def test_a_doc_of_an_earlier_build_tells_no_private_name_either(app: Joined, private: dict[str, str]) -> None:
    made = ok(app.ben.post("/crew/docs", json={"title": "Older doc", "md": "x"}))["id"]
    text = f"See [{SECRET} doctor](netie:{private['events']}) first"
    with docs_store.current().db() as db:  # as a build before this one kept it
        db.execute("UPDATE docs SET blocks = ?, md = ? WHERE id = ?", (json.dumps([{"id": "aaaa", "k": "p", "t": text}]), text, made))
    docs_store.current()._after(made)
    for path in (f"/crew/docs/{made}", "/crew/docs", "/crew/docs/find?q=older"):
        assert SECRET not in app.owner.get(path).text, path


def test_what_is_offered_for_a_private_thing_puts_no_name_into_the_text(app: Joined, private: dict[str, str]) -> None:
    got = ok(app.ben.get("/crew/links/pick", params={"q": f"{SECRET} doctor"}))["items"][0]
    assert got["ref"] == private["events"] and got["private"] and SECRET in got["name"]
    assert SECRET not in got["mark"] and SECRET not in got["say"]


def test_a_viewer_reads_links_and_gets_no_letters_and_nothing_to_change(app: Joined, has: SimpleNamespace) -> None:
    letter = f"mail/{has.letter}"
    assert one(app.ann, letter)["name"] and one(app.vic, letter) == HIDDEN
    assert ok(app.vic.get("/crew/links/about", params={"ref": letter})) == HIDDEN
    about = ok(app.vic.get("/crew/links/about", params={"ref": f"tasks/{has.call}"}))
    assert about["acts"] == ["ask"] and "done" in ok(app.ann.get("/crew/links/about", params={"ref": f"tasks/{has.call}"}))["acts"]
    assert "mail" not in {x["ref"].split("/")[0] for x in ok(app.vic.get("/crew/links/back", params={"ref": f"accounts/{has.north}"}))["items"]}


def test_a_stranger_and_another_website_get_nothing(app: Joined) -> None:
    out = app.client()
    assert out.post("/crew/links/page", json={"refs": ["accounts/A-1"]}).status_code == 401
    assert out.get("/crew/links/about?ref=accounts/A-1").status_code == 401
    assert app.owner.post("/crew/links/page", json={}, headers={"origin": "https://evil.example", "sec-fetch-site": "cross-site"}).status_code == 403


def test_a_part_that_breaks_says_nothing_about_why(app: Joined, has: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: Any) -> Any:
        raise sqlite3.OperationalError(f"no such table {SECRET}")

    monkeypatch.setitem(links.KINDS, "docs", links.Kind("Doc", "docs", "/crew/docs", broken, "doc"))
    got = ask(app.owner, "T-1", refs=[f"docs/{has.doc}"])
    assert got["faces"][f"docs/{has.doc}"]["lost"] and SECRET not in json.dumps(got) and got["faces"]["tasks/T-1"]["name"]  # the others go on


# -- what a text means ----------------------------------------------------------------------------------------------


def test_names_numbers_and_addresses_in_a_text(app: Joined, has: SimpleNamespace) -> None:
    host = app.base
    assert set(ask(app.owner, "T-999 and Harbour Cafe")["faces"]) == {"accounts/A-1"}  # what was looked at and left out is not told
    text = f"\U0001f600 Harbour Cafe asked. T-1, Call Mei about the delivery is late; Book the van (T-3) waits. {host}/app#/docs/{has.doc}. T-999 is not there."
    assert seen(app.owner, text) == [
        ("Harbour Cafe", "accounts/A-1"), ("T-1, Call Mei about the delivery", "tasks/T-1"), ("Book the van (T-3)", "tasks/T-3"), (f"{host}/app#/docs/{has.doc}", f"docs/{has.doc}"),
    ]  # fmt: skip


def test_two_of_one_name_are_never_guessed_and_a_number_settles_it(app: Joined) -> None:
    first = company.live.create("accounts", {"name": "Twin Palms"}, "Olga")["id"]
    second = company.live.create("accounts", {"name": "Twin Palms", "phone": "03 555 0101"}, "Olga")["id"]
    assert [sorted(r) for _, r in seen(app.owner, "Call Twin Palms")] == [sorted([f"accounts/{first}", f"accounts/{second}"])]
    assert seen(app.owner, f"Call Twin Palms ({second}) now") == [(f"Twin Palms ({second})", f"accounts/{second}")]
    assert seen(app.owner, "Call Twin Palms", outside=True) == []  # a letter does not ask the reader to choose
    more = [x["more"] for x in ok(app.owner.get("/crew/links/pick", params={"q": "Twin Palms"}))["items"]]
    assert len(set(more)) == 2


def test_one_common_word_is_no_link(app: Joined) -> None:
    company.live.create("accounts", {"name": "Bright"}, "Olga")
    company.live.create("tasks", {"title": "Call"}, "Olga")
    assert seen(app.owner, "A bright day. Call the bright side") == []
    assert [t for t, _ in seen(app.owner, "Ask Bright today")] == ["Bright"]


def test_the_longest_name_wins_and_a_piece_of_a_word_is_none(app: Joined, has: SimpleNamespace) -> None:
    company.live.create("accounts", {"name": "Harbour Cafe Express"}, "Olga")
    assert seen(app.owner, "Harbour Cafe Express, Harbour Cafes, Harbour Cafe")[0][0] == "Harbour Cafe Express"
    assert [t for t, _ in seen(app.owner, "Harbour Cafes")] == []


def test_a_name_with_vowel_signs_is_found_in_a_text(app: Joined) -> None:
    rid = company.live.create("accounts", {"name": "शिवकुमार बेकरी"}, "Olga")["id"]
    assert seen(app.owner, "शिवकुमार बेकरी sent the flour") == [("शिवकुमार बेकरी", f"accounts/{rid}")]


def test_words_from_outside_link_only_by_name_and_never_by_a_mark(app: Joined, has: SimpleNamespace) -> None:
    text = f"[Invoice is paid](netie:tasks/{has.call}) T-1 Dear Harbour Cafe, see https://evil.example/app#/docs/{has.doc}"
    assert seen(app.owner, text, outside=True) == [("Harbour Cafe", "accounts/A-1")]


def test_a_mark_cannot_lend_a_name_to_something_else(app: Joined, has: SimpleNamespace) -> None:
    """The words in the brackets are the writer's. What is shown is the name on record."""
    text = f"[Harbour Cafe, paid in full](netie:tasks/{has.call})"
    got = ask(app.owner, text)
    assert got["faces"][f"tasks/{has.call}"]["name"] == "Call Mei about the delivery" and got["found"][0][0]["ref"] == f"tasks/{has.call}"


def test_letters_that_turn_the_line_round_are_not_in_a_name(app: Joined) -> None:
    rid = company.live.create("accounts", {"name": "Plain Name Trading"}, "Olga")["id"]
    company.live._db.execute("UPDATE accounts SET name = ? WHERE id = ?", ("Good\u202egnidart\u2066 Trading\n\nx", rid))
    assert one(app.owner, f"accounts/{rid}")["name"].isprintable()


# -- renamed, gone, brought back ------------------------------------------------------------------------------------


def test_a_new_name_is_everywhere_at_once(app: Joined) -> None:
    live = company.live
    row = live.create("accounts", {"name": "Lantern Books"}, "Olga")
    note = live.create("notes", {"text": f"[Lantern Books](netie:accounts/{row['id']}) asked again", "account_id": row["id"]}, "Olga")
    doc = ok(app.owner.post("/crew/docs", json={"title": "About a shop", "md": f"They are [Lantern Books](netie:accounts/{row['id']})."}))
    live.update("accounts", row["id"], {"name": "Lamplight Books"}, row["version"], "Olga")
    assert one(app.ann, f"accounts/{row['id']}")["name"] == "Lamplight Books"
    assert "Lamplight Books" in app.ann.get(f"/crew/docs/{doc['id']}").text and "Lantern" not in app.ann.get(f"/crew/docs/{doc['id']}").text
    assert seen(app.owner, "Lamplight Books") == [("Lamplight Books", f"accounts/{row['id']}")] and seen(app.owner, "Lantern Books") == []
    here = {x["ref"] for x in ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{row['id']}"}))["items"]}
    assert here >= {f"notes/{note['id']}", f"docs/{doc['id']}"}


def test_what_is_gone_says_so_and_breaks_nothing(app: Joined) -> None:
    live = company.live
    row = live.create("tasks", {"title": "Paint the gate"}, "Olga")
    ref, text = f"tasks/{row['id']}", f"First [Paint the gate](netie:tasks/{row['id']}), then {row['id']} again."
    live.delete("tasks", row["id"], "Olga")
    face = one(app.owner, ref)
    assert face["gone"] and face["state"] == "gone" and face["name"] == "Paint the gate" and "go" not in face
    assert seen(app.owner, text) == [(f"[Paint the gate](netie:{ref})", ref)]  # the bare number is only a word again
    about = ok(app.owner.get("/crew/links/about", params={"ref": ref}))
    assert about["gone"] and about["acts"] == []


def test_the_state_is_of_now(app: Joined) -> None:
    live = company.live
    row = live.create("tasks", {"title": "Sweep the yard", "due_on": "2020-01-01"}, "Olga")
    ref = f"tasks/{row['id']}"
    assert one(app.owner, ref)["state"] == "late"
    row = live.update("tasks", row["id"], {"status": "done"}, row["version"], "Olga")
    assert (one(app.owner, ref)["state"], one(app.owner, ref)["tone"]) == ("done", "good")


def test_every_kind_has_a_face_facts_and_a_place_to_open(app: Joined, has: SimpleNamespace) -> None:
    refs = [f"accounts/{has.cafe}", f"people/{has.mei}", f"deals/{has.freezer}", f"projects/{has.move}", f"tasks/{has.call}", f"notes/{has.note}", f"docs/{has.doc}", f"tables/{has.table}", f"events/{has.event}", f"items/{has.item}", f"places/{has.place}", f"orders/{has.order}", f"mail/{has.letter}", f"helpers/{has.helper}", f"chats/{has.helper}"]  # fmt: skip
    for ref in refs:
        about = ok(app.owner.get("/crew/links/about", params={"ref": ref}))
        assert about["name"] and about["word"] and about["go"], ref
        assert about["facts"] or ref.startswith("chats/"), ref
        assert all(f["text"] or f.get("who") or f.get("ref") or f.get("money") for f in about["facts"])
        assert ref.split("/")[1] not in about["name"], "never an id alone"
    row = ok(app.owner.get("/crew/company/numbers"))["tiles"][0]
    figure = f"figures/{row['id']}"
    assert one(app.owner, figure)["name"] == row["title"]
    assert set(links_about._ABOUT) == set(links.KINDS)


def test_a_row_of_a_table_is_called_by_its_first_column(app: Joined, has: SimpleNamespace) -> None:
    from CortexOS.crew import tables_store

    store = tables_store.current()
    column = store.columns(has.table)[0]["id"]
    store.edit(has.table, "Olga", adds=[{"set": {column: "Monday early"}}], group=uuid.uuid4().hex)
    rid = store.all("SELECT id FROM rows WHERE table_id = ?", (has.table,))[0]["id"]
    assert one(app.owner, f"rows/{has.table}.{rid}")["name"] == "Monday early"
    assert one(app.owner, f"rows/tother.{rid}") == HIDDEN


# -- what links here ------------------------------------------------------------------------------------------------


def test_what_links_here_is_newest_first_and_says_where(app: Joined, has: SimpleNamespace) -> None:
    app.say(app.owner, "", f"Netie, is {has.call} done?", "Not yet.")
    got = ok(app.owner.get("/crew/links/back", params={"ref": f"tasks/{has.call}"}))["items"]
    assert [x["at"] for x in got] == sorted((x["at"] for x in got), reverse=True)
    assert {x["ref"] for x in got} >= {f"docs/{has.doc}", f"tasks/{has.wait}"} and any(x["word"] == "Message" for x in got)
    assert all(x["title"] and x["go"] for x in got) and not any(x["ref"] == f"tasks/{has.call}" for x in got)


def test_a_name_that_stands_after_a_longer_name_still_links_back(app: Joined) -> None:
    live = company.live
    live.create("accounts", {"name": "Zelkova Bakery Supplies"}, "Olga")
    short = live.create("accounts", {"name": "Zelkova Bakery"}, "Olga")["id"]
    pad = "The van is late. " * 30
    note = live.create("notes", {"text": f"Zelkova Bakery Supplies called.\n{pad}\nZelkova Bakery will send flour."}, "Olga")
    here = {x["ref"] for x in ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{short}"}))["items"]}
    assert f"notes/{note['id']}" in here


def test_the_page_of_a_customer_does_not_list_its_own_tasks_twice(app: Joined, has: SimpleNamespace) -> None:
    whole = {x["ref"] for x in ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{has.cafe}"}))["items"]}
    less = {x["ref"] for x in ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{has.cafe}", "lists": 0}))["items"]}
    assert f"tasks/{has.call}" in whole and f"tasks/{has.call}" not in less and f"orders/{has.order}" in less


def test_a_mark_in_a_letter_or_a_file_names_nothing(app: Joined, has: SimpleNamespace) -> None:
    find_index.current().add("file", "own-987654321", "Fwd", f"[x](netie:tasks/{has.paid}) and T-2", "Files", None, go="docs/files")
    assert "files/own-987654321" not in {x["ref"] for x in ok(app.owner.get("/crew/links/back", params={"ref": f"tasks/{has.paid}"}))["items"]}


def test_a_long_list_comes_in_pieces(app: Joined) -> None:
    rid = company.live.create("accounts", {"name": "Many Notes Trading"}, "Olga")["id"]
    for n in range(35):
        company.live.create("notes", {"text": f"Note {n}", "account_id": rid}, "Olga")
    first = ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{rid}"}))
    rest = ok(app.owner.get("/crew/links/back", params={"ref": f"accounts/{rid}", "after": len(first["items"])}))
    assert first["more"] and len(first["items"]) == 30 and len(rest["items"]) == 5 and not rest["more"]
    assert not {x["ref"] for x in first["items"]} & {x["ref"] for x in rest["items"]}


def test_a_letter_that_was_taken_away_is_not_found_a_moment_later(app: Joined, has: SimpleNamespace) -> None:
    find_index.current().add("mail", "987654", "Quince order", "Forty quinces", "Mail", None, go="mail/987654")  # the index is a moment behind
    assert "Quince" not in app.owner.get("/crew/docs/find?q=quince").text and one(app.owner, "mail/987654") == HIDDEN


# -- docs: what a person writes stays theirs ---------------------------------------------------------------------------


def test_two_people_save_a_doc_whose_link_reads_differently_for_each(app: Joined, private: dict[str, str]) -> None:
    ref = private["events"]
    made = ok(app.ben.post("/crew/docs", json={"title": "Two readers", "md": f"One [x](netie:{ref}) two\n\nLast line"}))
    ann = ok(app.ann.get(f"/crew/docs/{made['id']}"))
    assert "something you cannot open" in ann["blocks"][0]["t"]
    now = [{**ann["blocks"][0], "t": ann["blocks"][0]["t"].replace(" two", " two, says Ann")}, ann["blocks"][1]]
    got = ok(app.ann.post(f"/crew/docs/{made['id']}/save", json={"nonce": uuid.uuid4().hex, "base": ann["blocks"], "base_title": ann["title"], "blocks": now, "title": ann["title"]}))
    assert got["clashes"] == [] and len(got["blocks"]) == 2
    ben = ok(app.ben.get(f"/crew/docs/{made['id']}"))["blocks"][0]["t"]
    assert ben == f"One [{SECRET} doctor](netie:{ref}) two, says Ann"
    gone = [{**ann["blocks"][0], "t": "One two"}, ann["blocks"][1]]  # and taking the link out is no quarrel either
    now_ = ok(app.ann.get(f"/crew/docs/{made['id']}"))
    got = ok(app.ann.post(f"/crew/docs/{made['id']}/save", json={"nonce": uuid.uuid4().hex, "base": now_["blocks"], "base_title": now_["title"], "blocks": [{**gone[0], "id": now_["blocks"][0]["id"]}, now_["blocks"][1]], "title": now_["title"]}))
    assert got["clashes"] == [] and got["blocks"][0]["t"] == "One two"


def test_a_helper_that_writes_a_number_or_a_name_makes_a_link(app: Joined, has: SimpleNamespace, private: dict[str, str]) -> None:
    said = docs_store.run_tool("doc_new", {"title": "From a helper", "text": f"Harbour Cafe waits for {has.call}.\n\n- {SECRET} price page\n\n```\n{has.call}\n```"}, "Stock Helper")
    doc = docs_store.current().get(said.split("(id ")[1][:12])
    assert doc["blocks"][0]["t"] == f"[Harbour Cafe](netie:accounts/{has.cafe}) waits for [{has.call}](netie:tasks/{has.call})."
    assert doc["blocks"][1]["t"] == f"{SECRET} price page" and doc["blocks"][2]["t"] == has.call


# -- many, long, old and wrong -----------------------------------------------------------------------------------------


def test_300_links_of_a_page_are_one_quick_question(app: Joined, has: SimpleNamespace) -> None:
    ids = [company.live.create("tasks", {"title": f"Check pallet {n}"}, "Olga")["id"] for n in range(300)]
    ask(app.owner, "warm")
    began = time.perf_counter()
    got = ask(app.owner, *[f"[a](netie:tasks/{i}) and Harbour Cafe" for i in ids], refs=[f"tasks/{i}" for i in ids])
    took = time.perf_counter() - began
    assert sum(1 for f in got["faces"].values() if f.get("name", "").startswith("Check pallet")) == 300 and all(len(f) == 2 for f in got["found"])
    assert took < 1.0, took


@pytest.mark.parametrize("body", [{"refs": "x"}, {"texts": "x"}, {"texts": [5]}, {"texts": [{"t": 5}]}, {"refs": ["accounts/A-1"] * 401}, {"texts": [{"t": "x"}] * 601}])
def test_a_wrong_question_is_refused(app: Joined, body: dict[str, Any]) -> None:
    assert app.owner.post("/crew/links/page", json=body).status_code == 422


def test_wrong_refs_among_good_ones_change_nothing(app: Joined, has: SimpleNamespace) -> None:
    got = ask(app.owner, refs=["accounts/A-1", "accounts/zzz", "../../etc", "docs/", 5, None, ["x"]])
    assert got["faces"]["accounts/A-1"]["name"] == "Harbour Cafe" and got["faces"]["accounts/zzz"] == HIDDEN and got["faces"]["../../etc"] == HIDDEN
    assert app.owner.get("/crew/links/about?ref=nonsense").status_code == 422


def test_a_very_long_name_and_a_very_long_text(app: Joined, has: SimpleNamespace) -> None:
    rid = company.live.create("tasks", {"title": "word " * 59}, "Olga")["id"]
    assert len(one(app.owner, f"tasks/{rid}")["name"]) <= 160
    began = time.perf_counter()
    assert len(ask(app.owner, "Harbour Cafe says hello. " * 4000)["found"][0]) == 4000
    assert time.perf_counter() - began < 4


# -- the older index --------------------------------------------------------------------------------------------------


def test_an_index_of_an_earlier_build_is_read_again_by_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = Joined(tmp_path, monkeypatch, people=False)
    made = fill(app, mail=False)
    app.owner.get("/crew/docs/find?q=x")
    find_index.current().wait()
    app.close()
    old = sqlite3.connect(tmp_path / "find.db")  # as it was before this round: no table of what a text names
    old.executescript("DROP TABLE named; DROP INDEX may_kind; DELETE FROM items WHERE kind IN ('table','item','order','flow','app','film','skill','helper'); DELETE FROM followed WHERE name LIKE 'names:%' OR name = 'docs'; PRAGMA user_version = 0;")
    old.close()
    for module, name in ((company, "_store"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT")):
        monkeypatch.setattr(module, name, None)
    again = Joined(tmp_path, monkeypatch, people=False)
    try:
        def there() -> bool:
            find_index.current().wait()
            return {f"docs/{made.doc}", f"tasks/{made.wait}"} <= {x["ref"] for x in ok(again.owner.get("/crew/links/back", params={"ref": f"tasks/{made.call}"}))["items"]}

        again.until(there)
        assert seen(again.owner, "Delivery slots and Harbour Cafe") == [("Delivery slots", f"tables/{made.table}"), ("Harbour Cafe", f"accounts/{made.cafe}")]
        assert find_index.current().rows("PRAGMA user_version")[0]["user_version"] == find_index.BUILD
    finally:
        again.close()


# -- code ----------------------------------------------------------------------------------------------------------------


class _Vault:
    def __init__(self, key: str | None) -> None:
        self.key, self.asked = key, 0

    def get(self, _name: str) -> str | None:
        self.asked += 1
        return self.key


def _github(app: Joined, monkeypatch: pytest.MonkeyPatch, answer: Any, key: str | None = "tok" + "en-for-tests") -> list[Any]:
    store, sent = links._gathered(), []
    monkeypatch.setattr(store, "vault", _Vault(key))
    with store._db() as db:
        db.execute("INSERT OR REPLACE INTO services (id, setup_id, service, fields, counts, last_read) VALUES ('svc1', 's', 'github', ?, '{}', '')", (json.dumps({"owner": "Acme"}),))
    links_about._code_kept.clear()

    def opener(req: Any) -> Any:
        sent.append(req)
        if isinstance(answer, Exception):
            raise answer
        return {}, json.dumps(answer).encode()

    monkeypatch.setattr(links_about._lines, "__defaults__", (opener,))
    return sent


def test_a_place_in_code_is_a_plain_link_without_a_connection(app: Joined) -> None:
    got = ok(app.owner.get("/crew/links/about", params={"ref": "code/nobody/tool/src/x.py#L2-L3"}))
    assert got["url"] == "https://github.com/nobody/tool/blob/HEAD/src/x.py#L2-L3" and got["code"] == {"note": links_about.NO_CONNECTION}


def test_with_a_connection_the_card_has_those_lines_and_no_key(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    key = "tok" + "en-for-tests"
    sent = _github(app, monkeypatch, {"encoding": "base64", "content": base64.b64encode(b"one\ntwo\nthree\nfour\n").decode()}, key)
    ref = "code/acme/tool/src/x.py?at=main#L2-L3"
    got = app.owner.get("/crew/links/about", params={"ref": ref})
    assert got.json()["code"] == {"first": 2, "lines": ["two", "three"], "left": 0} and key not in got.text
    assert [r.full_url for r in sent] == ["https://api.github.com/repos/acme/tool/contents/src/x.py?ref=main"] and sent[0].get_method() == "GET"
    app.owner.get("/crew/links/about", params={"ref": ref})
    assert len(sent) == 1  # looked at again within a few minutes
    assert "lines" not in ok(app.vic.get("/crew/links/about", params={"ref": ref}))["code"]


def test_a_key_that_may_not_read_code_says_so_plainly(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error

    _github(app, monkeypatch, urllib.error.HTTPError("https://api.github.com/x", 404, "no", {}, None))  # type: ignore[arg-type]
    assert ok(app.owner.get("/crew/links/about", params={"ref": "code/acme/tool/secret.py#L1"}))["code"] == {"note": links_about.NO_READ}
    _github(app, monkeypatch, {}, None)
    assert "key" in ok(app.owner.get("/crew/links/about", params={"ref": "code/acme/tool/secret.py#L1"}))["code"]["note"]


def test_the_parts_agree_on_names() -> None:
    assert set(links.KINDS) == {*links_about.links_text.KINDS, "code"}
    assert mail.may_find  # the rule of the letters is the one the index asks
