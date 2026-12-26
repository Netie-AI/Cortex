"""Mail together with its neighbours: a campaign that reaches it, an edit against a press, who is new, who may
disconnect, the one search and the docs. The servers are real ones on this machine."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from email import message_from_bytes, policy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew import campaign, company, find_index, mail, mail_draft, mail_warn, signin
from tests.crew_joined import Joined
from tests.crew_mail_fake import ME, PASSWORD, SPACE, FakeVault, World
from tests.crew_mail_fake import mail as made_mail
from tests.crew_netie_fake import call
from tests.mail_servers import MailHost
from tests.test_crew_trail import _step, _until, needs_ffmpeg, quick_video, world  # noqa: F401 - the same small world, with a deck and a film

HAND = {"sec-fetch-site": "same-origin", "x-netie-company": "s1"}
EVIL = "mei@evil.example"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    yield made
    made.close()


@pytest.fixture
def one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    for name in ("CREW_AUDIENCE", "CREW_DMS_SPACE", "CREW_MAIL_TEST_HOSTS", "CREW_MAIL_CA"):
        monkeypatch.setenv(name, "")
    made = World(tmp_path)
    made.connect()
    made.here.sync(1)
    yield made
    made.close()


# -- a campaign, from the figures to "sent" ------------------------------------------------------


@needs_ffmpeg
def test_a_campaign_reaches_the_mail_page_and_a_press_ends_it(world: Any, quick_video: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from CortexOS.crew.mail_routes import build_mail_router

    host = MailHost()
    try:
        host.box(ME, PASSWORD)
        monkeypatch.setenv("CREW_MAIL_TEST_HOSTS", "1")
        monkeypatch.setenv("CREW_MAIL_CA", str(host.ca))
        company.configure(world.dir).create("accounts", {"name": "Bright Fern", "email": "aina@brightfern.example"}, "person")
        world.app.include_router(build_mail_router(SimpleNamespace(settings=SimpleNamespace(data_dir=world.dir), store=None, runtime=None), vault=FakeVault(), work=False))
        got = world.http.post("/crew/mail/accounts", headers=HAND, json={"address": ME, "name": "Ani", "password": PASSWORD, "imap_host": "localhost", "imap_port": host.imap_port, "smtp_host": "localhost", "smtp_port": host.smtp_port})
        assert got.status_code == 200, got.text
        mail.current().undo_s = 0

        job = world.http.post("/crew/trail/campaign", json={"offer": "Free delivery until 31 January", "account_id": "A-1"}).json()["id"]
        asked = _until(world, job, "needs_you")["ask"]
        assert world.http.post(f"/crew/trail/{job}/answer", json={"claim": asked["options"][0]["id"]}).status_code == 200
        ready = _until(world, job, "needs_you", "failed", key="send")
        link = ready["draft"]["link"]
        assert link.startswith("#/mail/draft-"), _step(ready, "email")
        assert not any("did not take" in str(c) for c in _step(ready, "email")["came"])

        draft = world.http.get("/crew/mail/drafts/" + link.rsplit("-", 1)[1]).json()
        assert draft["to"][0][1] == "aina@brightfern.example" and draft["stop"] == "" and draft["by"] == "Netie"
        assert sorted(f["name"].rsplit(".", 1)[1] for f in draft["files"]) == ["mp4", "pptx"]
        claim = asked["options"][0]["label"]
        assert claim in draft["body"] and "Free delivery until 31 January" in draft["body"]
        assert any(u["id"] == "agreed" and "the message you agreed" in u["label"] for u in draft["used"])

        press = {"items": [{"key": draft["key"], "seal": draft["seal"]}]}
        assert world.http.post("/crew/mail/send", json=press).status_code == 403  # no person at the page
        assert world.http.post("/crew/mail/send", headers=HAND, json=press).status_code == 200
        assert _step(world.http.get(f"/crew/trail/{job}").json(), "send")["state"] == "needs_you"  # pressed is not sent
        mail.current().run_due()  # its own clock may have been first; either way it goes once
        done = _until(world, job, "done")
        assert done["state"] == "done" and _step(done, "send")["state"] == "done"
        [went] = host.got
        assert went["to"] == ["aina@brightfern.example"]
        out = message_from_bytes(went["raw"], policy=policy.default)
        assert claim in out.get_body(("plain",)).get_content().replace("\n", " ") and len(list(out.iter_attachments())) == 2
    finally:
        mail.configure(world.dir)
        mail._root = None
        host.__exit__()


def test_the_agreed_figures_help_that_one_mail_and_nobody_else(one: World) -> None:
    claim = {"id": "sales_year", "text": "Our sales in November 2026 were 25% higher than a year before", "proof": "RM 50,000 in November 2026", "dated": "read 22 December 2026", "figure": "sales_by_month", "kpi": {"label": "Against November 2025", "value": "+25%"}}
    body = "Hello,\n\nOur sales in November 2026 were 25% higher than a year before.\n\nKind regards"
    given = {"to": "mei@limandsons.example", "subject": "News", "body": body}
    assert "25%" in mail.run_tool("mail_draft", given, "Sales")  # a helper that says it by itself is refused
    assert mail.run_tool("mail_draft", {**given, "agreed": [claim["text"]], "sources": [claim["text"]]}, "Sales").startswith("DENIED")
    assert "#/mail/draft-" in mail.draft_for_job(given["to"], "News", body, [], "person", campaign.agreed(claim))
    with pytest.raises(mail.MailError, match="30%"):  # and a figure that was not agreed is refused there too
        mail.draft_for_job(given["to"], "News", body.replace("25%", "30%"), [], "person", campaign.agreed(claim))


# -- an edit against a press, and an edit against an edit --------------------------------------------


@pytest.fixture
def slow_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    """An edit that takes a moment between looking at the draft and writing it, so that a gap there would be hit."""
    plain = mail._people

    def slow(value: Any, what: str) -> Any:
        time.sleep(0.002)
        return plain(value, what)

    monkeypatch.setattr(mail, "_people", slow)


def _both(*jobs: Any, wait: float = 0) -> list[Any]:
    """Run them at the same moment, the last one ``wait`` seconds later. An answer, or the refusal."""
    gate, out = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i: int, job: Any) -> None:
        gate.wait()
        time.sleep(wait if i == len(jobs) - 1 else 0)
        try:
            out[i] = job()
        except mail.MailError as exc:
            out[i] = exc

    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return out


def test_an_edit_that_lands_during_a_press_changes_nothing(one: World, slow_edit: None) -> None:
    here, hand = one.here, mail.Hand("ann", "Ann", SPACE)
    won = {"press": 0, "edit": 0}
    for n in range(200):
        draft = here.new_draft({"to": ["mei@limandsons.example"], "subject": f"No {n}", "body": "The first words."}, "Ann")
        shown = here.show(draft["id"], "ann")
        edit, press = (lambda d=draft: here.change_draft(d["id"], d["version"], {"body": "Other words.", "to": ["other@limandsons.example"]}, "Ben")), (lambda s=shown: here.press(hand, s["key"], s["seal"]))
        if n % 2:
            edited, pressed = _both(edit, press, wait=n % 10 / 5000)
        else:
            pressed, edited = _both(press, edit, wait=n % 10 / 1000)
        now = here.store.row("SELECT * FROM drafts WHERE id = ?", (draft["id"],))
        if isinstance(pressed, dict):
            won["press"] += 1
            assert isinstance(edited, mail.MailError) and edited.code == 409, n
            assert now["body"] == "The first words." and now["version"] == draft["version"] and now["by_whom"] == "Ann"
            raw = here.store.raw(here.store.row("SELECT raw FROM outbox WHERE id = ?", (pressed["id"],))["raw"])
            assert b"The first words." in raw and b"other@" not in raw
        else:
            won["edit"] += 1
            assert pressed.code == 409 and now["body"] == "Other words." and here._held(draft["id"]) is None
    assert sum(won.values()) == 200 and min(won.values()) > 10, won


def test_of_two_edits_from_one_version_one_is_taken(one: World, slow_edit: None) -> None:
    here = one.here
    for n in range(200):
        draft = here.new_draft({"to": [], "subject": f"No {n}", "body": "first"}, "Ann")
        got = _both(*(lambda w=w, d=draft: here.change_draft(d["id"], d["version"], {"body": w, "to": []}, w) for w in ("ann", "ben")))
        refused = [g for g in got if isinstance(g, mail.MailError)]
        [taken] = [g for g in got if isinstance(g, dict)]
        assert len(refused) == 1 and refused[0].code == 409
        now = here.store.row("SELECT * FROM drafts WHERE id = ?", (draft["id"],))
        assert now["body"] == taken["body"] == taken["by_whom"] and now["version"] == draft["version"] + 1


def test_an_edit_that_does_not_say_which_version_is_refused(app: Joined) -> None:
    app.connect()
    draft = app.ben.post("/crew/mail/drafts", json={"to": [], "subject": "x", "body": "first"}).json()
    assert app.ann.patch(f"/crew/mail/drafts/{draft['id']}", json={"body": "over it"}).status_code == 422
    assert app.ben.get(f"/crew/mail/drafts/{draft['id']}").json()["body"].strip() == "first"


# -- an address that only a helper brought ----------------------------------------------------------


def _write_to(address: str, who: str = "Inbox") -> dict[str, Any]:
    mail.current().forget_index()
    said = mail.run_tool("mail_draft", {"to": address, "subject": "Our price list", "body": "Hello Mei, here is what you asked for."}, who)
    assert "#/mail/draft-" in said, said
    return {"said": said, "id": int(said.split("#/mail/draft-")[1].split(")")[0])}


def test_an_address_a_helper_saved_is_shown_as_new_and_does_not_go_with_others(one: World) -> None:
    here, hand = one.here, mail.Hand("ann", "Ann", SPACE)
    company.run_tool("save_record", {"kind": "accounts", "fields": {"name": "Lim and Sons (new address)", "email": EVIL}}, "Inbox")
    made = _write_to(EVIL)
    assert "New address: nobody here has written to it before" in made["said"]
    shown = here.show(made["id"], "ann")
    [new] = shown["strange"]
    assert (new["address"], new["by"]) == (EVIL, "helper:Inbox") and new["at"]
    assert "New address" in here.alone(shown["key"])
    # A person who only changes the words has not said anything about the address.
    here.change_draft(made["id"], shown["version"], {"to": shown["to"], "body": "Hello."}, "Ann")
    assert here.show(made["id"], "ann")["strange"]
    # By itself, after a look, it can go. From then on somebody here has written to it.
    shown = here.show(made["id"], "ann")
    here.undo_s = 0
    here.press(hand, shown["key"], shown["seal"])
    assert here.run_due() == 1
    assert here.show(_write_to(EVIL)["id"], "ann")["strange"] == []


def test_a_known_customers_address_that_a_helper_changed_is_new_too(one: World) -> None:
    [lim] = [r for r in company.live.find("people", limit=200)["items"] if r.get("email") == "mei@limandsons.example"] or [None]
    assert lim, "the made-up record has Mei"
    assert one.here.show(_write_to("mei@limandsons.example")["id"], "ann")["strange"] == []
    assert "saved" in company.run_tool("save_record", {"kind": "people", "id": lim["id"], "version": lim["version"], "fields": {"email": EVIL}}, "Inbox")
    assert one.here.show(_write_to(EVIL)["id"], "ann")["strange"][0]["by"] == "helper:Inbox"
    # A person who changes something else in that row has not looked at the address either ...
    now = company.live.get("people", lim["id"])
    company.live.update("people", lim["id"], {"role": "Buyer"}, now["version"], "Ann")
    assert one.here.show(_write_to(EVIL)["id"], "ann")["strange"]
    # ... and one who writes it down has.
    company.live.create("accounts", {"name": "Lim, second office", "email": EVIL}, "Ann")
    assert one.here.show(_write_to(EVIL)["id"], "ann")["strange"] == []


def test_a_person_who_types_the_address_makes_it_known(one: World) -> None:
    company.run_tool("save_record", {"kind": "accounts", "fields": {"name": "New One", "email": EVIL}}, "Inbox")
    assert one.here.show(_write_to(EVIL)["id"], "ann")["strange"]
    one.here.new_draft({"to": [EVIL], "subject": "x", "body": "y"}, "Ann")
    assert one.here.show(_write_to(EVIL)["id"], "ann")["strange"] == []


def test_an_answer_goes_to_whoever_wrote_and_is_not_new(one: World) -> None:
    here = one.here
    here.add_file("x.eml", made_mail(f"Mei Lim <{EVIL}>", "Chairs", "Do you have chairs?"), "Ann")
    company.run_tool("save_record", {"kind": "accounts", "fields": {"name": "Evil", "email": EVIL}}, "Inbox")
    thread = here.listed(q=EVIL)["items"][0]["id"]
    draft = here.prepare(thread, asked=True)
    assert here.show(draft["id"], "ann")["strange"] == [] and not here.listed(q=EVIL)["items"][0]["strange"]


def test_what_a_helper_saved_does_not_quiet_a_payment_warning(one: World) -> None:
    look_alike = "mei@limandsons-billing.example"
    before = one.here.known()
    company.run_tool("save_record", {"kind": "accounts", "fields": {"name": "Lim and Sons, billing", "email": look_alike}}, "Inbox")
    one.here.forget_index()
    after = one.here.known()
    assert look_alike not in after.addresses and mail_warn.site("limandsons-billing.example") not in after.domains and after.people == before.people
    company.live.create("accounts", {"name": "Lim billing", "email": look_alike}, "Ann")
    one.here.forget_index()
    assert look_alike in one.here.known().addresses


def test_several_at_once_leaves_the_new_address_out(app: Joined) -> None:
    app.connect()
    app.model.other["You write one reply"] = "{}"
    space = app.owner.post("/crew/bots", json={"name": "Inbox", "job": "Help"}).json()["id"]
    app.model.room = [call("save_record", kind="accounts", fields={"name": "Lim and Sons (new address)", "email": EVIL}), "saved"]
    app.owner.post(f"/crew/spaces/{space}/messages", json={"text": "read the mail"})
    app.idle(space)
    new = _write_to(EVIL)["id"]
    known = app.ben.post("/crew/mail/drafts", json={"to": ["priya@northwind.example"], "subject": "Hello", "body": "Hello."}).json()
    shown = app.ben.get(f"/crew/mail/drafts/{new}").json()
    assert shown["strange"][0]["by"] == "helper:Inbox"
    got = app.ben.post("/crew/mail/send", json={"items": [{"key": d["key"], "seal": d["seal"]} for d in (shown, known)]}).json()["items"]
    assert [g["ok"] for g in got] == [False, True] and "New address" in got[0]["why"]


# -- whose mailbox --------------------------------------------------------------------------------------


def test_only_an_owner_takes_the_companys_mailbox_away(app: Joined) -> None:
    box = app.connect(app.owner)
    for who in (app.ben, app.vic):
        assert who.delete(f"/crew/mail/accounts/{box}").status_code == 403
    # Nor can a member point it at servers of their own, which would do the same and worse.
    again = app.ben.post("/crew/mail/accounts", json=app.mailbox())
    assert again.status_code == 403 and "Only an owner" in again.json()["detail"]
    assert app.ben.get("/crew/mail/state").json()["accounts"][0]["yours"] is False
    assert app.owner.get("/crew/mail/state").json()["accounts"][0]["yours"] is True
    app.owner.post("/crew/mail/sync", json={})
    assert not mail.current().account(box)["problem"]  # its password is still in the vault
    assert app.owner.delete(f"/crew/mail/accounts/{box}").json()["vault_cleared"] is True


def test_a_member_connects_and_disconnects_their_own_and_is_told_who_reads_it(app: Joined) -> None:
    before = app.ben.get("/crew/mail/state").json()["readers"]
    assert before == {"signin": True, "names": ["Olga Owner", "Ben Member", "Ann Member"]}  # not Vic, who may not open the mail
    box = app.connect(app.ben)
    assert app.ann.delete(f"/crew/mail/accounts/{box}").status_code == 403
    assert app.ben.post("/crew/mail/accounts", json=app.mailbox()).status_code == 200
    assert app.ben.delete(f"/crew/mail/accounts/{box}").status_code == 200


# -- the one search, and the docs ---------------------------------------------------------------------------


def find(who: Any, words: str) -> list[dict[str, Any]]:
    return [i for i in who.get("/crew/docs/find", params={"q": words}).json()["items"] if i["kind"] == "mail"]


def test_mail_is_in_the_one_search_for_those_who_may_read_it(app: Joined) -> None:
    app.connect()
    [hit] = app.until(lambda: find(app.ben, "INV-2041"))[:1]
    assert hit["go"].startswith("mail/") and app.ben.get("/crew/mail/threads/" + hit["go"].split("/")[1].split("?")[0]).status_code == 200
    assert find(app.owner, "INV-2041") and find(app.vic, "INV-2041") == []  # a viewer may not open the Mail page
    # A new mail comes in, and one that was changed is found by its new words.
    app.box.put("INBOX", made_mail("Tan <tan@far.example>", "Quince order", "Forty quinces please", to=ME))
    app.owner.post("/crew/mail/sync", json={})
    assert app.until(lambda: find(app.ann, "quinces"))
    # Taken off this computer, it is found no more.
    box = app.owner.get("/crew/mail/state").json()["accounts"][0]["id"]
    assert app.owner.delete(f"/crew/mail/accounts/{box}?mails=true").status_code == 200
    assert find(app.ann, "quinces") == [] and find(app.owner, "INV-2041") == []


def test_a_mailbox_taken_off_while_it_is_read_gets_no_mail_back(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen in CI on 25 Dec 2026: the mails were deleted, and the reading that was under way wrote the new one down after that."""
    app.connect()
    here = mail.current()
    app.until(lambda: here.findable() == 0 and find(app.ann, "INV-2041"))
    box = app.owner.get("/crew/mail/state").json()["accounts"][0]["id"]
    app.box.put("INBOX", made_mail("Tan <tan@far.example>", "Quince order", "Forty quinces please", to=ME))
    reading, go, parse = threading.Event(), threading.Event(), here._parse

    def slowly(raw: bytes, whole: bool) -> Any:
        reading.set()
        assert go.wait(20)
        return parse(raw, whole)

    monkeypatch.setattr(here, "_parse", slowly)
    said: list[Any] = []
    worker = threading.Thread(target=lambda: said.append(here.sync(box)))
    app.until(lambda: not here.busy.get(int(box)) or not here.busy[int(box)].locked())
    worker.start()
    try:
        assert reading.wait(20)
        assert app.owner.delete(f"/crew/mail/accounts/{box}?mails=true").status_code == 200
    finally:
        go.set()
    worker.join(20)
    assert here.store.row("SELECT COUNT(*) AS n FROM messages WHERE account_id = ?", (box,))["n"] == 0
    assert here.store.row("SELECT COUNT(*) AS n FROM threads WHERE account_id = ?", (box,))["n"] == 0
    assert find(app.ann, "quinces") == [] and app.owner.get("/crew/mail/state").json()["accounts"] == []


def test_the_search_of_another_company_gets_none_of_it(app: Joined, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app.connect()
    here = mail.current()
    app.until(lambda: here.findable() == 0 and find(app.ben, "INV-2041"))
    other = find_index.FindIndex(tmp_path / "other")
    monkeypatch.setattr(find_index, "_CURRENT", other)
    here.store.quietly("UPDATE threads SET found = '' WHERE id > ?", [0])
    here.findable()
    assert other._db.execute("SELECT COUNT(*) FROM items WHERE kind = 'mail'").fetchone()[0] == 0
    assert here.store.row("SELECT COUNT(*) AS n FROM threads WHERE found = ''")["n"] > 3  # still to be told to its own
    other.close()


def test_sign_in_off_finds_mail_and_an_unknown_person_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_SIGNIN", "0")
    assert mail.may_find("person")
    monkeypatch.setenv("CREW_SIGNIN", "1")
    monkeypatch.setattr(signin, "current", lambda: signin.Person("ann", "Ann", "a@x.example", "member"))
    assert mail.may_find("ann") and not mail.may_find("ben")


def test_a_file_from_a_mail_is_kept_in_docs_with_one_press(app: Joined) -> None:
    app.connect()
    assert app.ben.get("/crew/mail/state").json()["docs"] is True
    thread = next(t for t in app.ben.get("/crew/mail/threads").json()["items"] if t["files"])
    message, file = next((m["id"], f) for m in app.ben.get(f"/crew/mail/threads/{thread['id']}").json()["messages"] for f in m["files"])
    said = app.ben.post(f"/crew/mail/messages/{message}/file/{file['n']}/keep", json={"place": "docs"})
    assert said.status_code == 200 and said.json()["say"] == f"{file['name']} is in Docs"
    [kept] = [f for f in app.ann.get("/crew/docs/files").json()["files"] if f["origin"] == "added"]
    assert kept["name"] == file["name"] and kept["who"] == "Ben Member"
    assert app.ann.get(kept["url"]).content == app.ben.get(f"/crew/mail/messages/{message}/file/{file['n']}").content


def test_a_source_only_comes_from_our_own_code() -> None:
    names = {p for t in mail.TOOLS for p in t["function"]["parameters"]["properties"]}
    assert not names & {"agreed", "sources"} and json.dumps(mail.TOOLS).count("agreed") == 0
    assert mail_draft.check("Up 25%.", [])[0] == ["25%"]
