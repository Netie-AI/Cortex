"""Only a person sends, only what was shown, and never twice. Against a real SMTP and IMAP server on this machine."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import companies, company_app, mail, mail_store, netie_brain, netie_work
from CortexOS.crew import policy as tool_policy
from tests.crew_mail_fake import ME, PASSWORD, SPACE, World
from tests.crew_mail_fake import mail as made_mail

ROOT = Path(__file__).resolve().parents[1]
PAGE = {"sec-fetch-site": "same-origin", "x-netie-company": SPACE}
EVIL = "audit@northgate-payments.example"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    for name in ("CREW_AUDIENCE", "CREW_DMS_SPACE", "CREW_MAIL_TEST_HOSTS", "CREW_MAIL_CA"):
        monkeypatch.setenv(name, "")
    mail.stop()  # a worker an earlier test file left running would send before the test does
    made = World(tmp_path)
    made.connect()
    made.here.undo_s = 0
    made.here.sync(1)
    made.here.ready()
    yield made
    made.close()


@pytest.fixture
def page(world: World) -> TestClient:
    return TestClient(world.app)


def thread_of(world: World, words: str) -> int:
    return int(world.here.listed(q=words)["items"][0]["id"])


def draft_of(page: TestClient, world: World, words: str = "showroom visit") -> dict[str, Any]:
    """The reply under that mail, with the first choice pressed wherever there is something to decide."""
    draft = page.get(f"/crew/mail/threads/{thread_of(world, words)}").json()["draft"]
    for ask in draft["asks"] if draft and draft["key"] else []:
        if ask["chosen"] is None:
            draft = choose(page, draft, ask["id"]).json()
    return draft


def choose(page: TestClient, draft: dict[str, Any], ask: str, option: int = 0, heads: dict[str, str] | None = None) -> Any:
    return page.post(f"/crew/mail/drafts/{draft['id']}/choose", json={"version": draft["version"], "ask": ask, "option": option}, headers=PAGE if heads is None else heads)


def press(page: TestClient, draft: dict[str, Any], heads: dict[str, str] | None = None, **more: Any) -> Any:
    return page.post("/crew/mail/send", json={"items": [{"key": draft["key"], "seal": draft["seal"]}], **more}, headers=PAGE if heads is None else heads)


def nothing_left(world: World) -> bool:
    world.here.run_due()
    return not world.host.got and not world.here.store.rows("SELECT 1 FROM outbox")


# -- what a press does ---------------------------------------------------------------------------------


def test_a_press_sends_exactly_what_was_shown_and_reads_it_back_in_sent(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    got = press(page, draft)
    assert got.status_code == 200, got.text
    assert world.here.run_due() == 1
    assert len(world.host.got) == 1
    sent = message_from_bytes(world.host.got[0]["raw"], policy=policy.default)
    assert world.host.got[0]["to"] == ["priya@northgate.example"]
    assert sent["Subject"] == draft["subject"] == "Re: Visit next Tuesday"
    assert sent["From"] == f"Ani Rahman <{ME}>" and sent["Date"] and sent["In-Reply-To"] == "<p1@made.example>"
    text = sent.get_content().replace("\r\n", "\n")
    assert text.startswith(draft["body"].rstrip()) and draft["quote"].split("\n")[0] in text
    now = page.get(f"/crew/mail/sends/{got.json()['items'][0]['send']['id']}").json()
    assert (now["state"], now["in_sent"], now["say"]) == ("sent", True, "Sent. It is in Sent.")
    assert len(world.host.boxes[ME].folders["Sent"].mails) == 3
    # The thread shows it, there is nothing left to answer, and reading the mailbox again does not make a second one.
    thread = page.get(f"/crew/mail/threads/{draft['thread']}").json()
    assert thread["kind"] == "info" and thread["why"] == "You closed it" and thread["draft"] is None and [m["mine"] for m in thread["messages"]] == [False, True]
    world.here.sync(1)
    assert len(page.get(f"/crew/mail/threads/{draft['thread']}").json()["messages"]) == 2


def test_a_worker_left_by_an_earlier_app_is_gone_before_a_new_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It would claim what is pressed in the new world first, and then ``run_due`` there finds nothing to send."""
    for name in ("CREW_AUDIENCE", "CREW_DMS_SPACE", "CREW_MAIL_TEST_HOSTS", "CREW_MAIL_CA"):
        monkeypatch.setenv(name, "")
    mail.start()  # what create_app() in customer mode leaves running
    made = World(tmp_path)
    try:
        assert not [t for t in threading.enumerate() if t.name == "crew-mail"]
    finally:
        made.close()


def test_a_server_that_fills_sent_by_itself_gets_no_second_copy(world: World, page: TestClient) -> None:
    world.host.keeps_sent = True
    press(page, draft_of(page, world))
    world.here.run_due()
    assert len(world.host.boxes[ME].folders["Sent"].mails) == 3


def test_when_the_copy_fails_it_still_says_sent_and_that_sent_was_not_checked(world: World, page: TestClient) -> None:
    world.host.wrong["no_append"] = True
    sid = press(page, draft_of(page, world)).json()["items"][0]["send"]["id"]
    world.here.run_due()
    now = page.get(f"/crew/mail/sends/{sid}").json()
    assert now["state"] == "sent" and not now["in_sent"] and "could not be checked" in now["say"]


def test_files_cc_and_foreign_letters_arrive_whole(world: World, page: TestClient) -> None:
    draft = draft_of(page, world, "INV-2041")
    data = bytes(range(256)) * 900
    draft = page.post(f"/crew/mail/drafts/{draft['id']}/file?filename=Invois%20INV-2041%20%E5%8F%91%E7%A5%A8.pdf&version={draft['version']}", content=data, headers={"content-type": "application/pdf"}).json()
    body = "Salam Farid,\n\n.This line starts with a dot.\n\u8c22\u8c22 \U0001f44d\n"
    draft = page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "cc": ["Aida Yusof <aida@tembusu.example>"], "body": body, "quote": ""}).json()
    assert press(page, draft).status_code == 200
    world.here.run_due()
    got = world.host.got[0]
    sent = message_from_bytes(got["raw"], policy=policy.default)
    assert got["to"] == ["farid@sinarjaya.example", "aida@tembusu.example"] and "aida@" in sent["Cc"]
    assert sent.get_body().get_content().replace("\r\n", "\n") == body
    (one,) = sent.iter_attachments()
    assert one.get_content() == data and one.get_filename() == "Invois INV-2041 \u53d1\u7968.pdf"


# -- every way round it ----------------------------------------------------------------------------------


def test_no_tool_sends(world: World, page: TestClient) -> None:
    assert mail.TOOL_NAMES == {"mail_find", "mail_read", "mail_draft"}
    draft = draft_of(page, world)
    for name in ("mail_send", "mail_press", "send", "send_mail", "press", "run_due", "mail_draft.send"):
        assert mail.run_tool(name, {"key": draft["key"], "seal": draft["seal"], "id": draft["id"]}, "helper:Inbox").startswith("DENIED")
        assert company_app.run_tool(name, {"key": draft["key"], "seal": draft["seal"]}, "helper:Inbox").startswith("DENIED") or name not in company_app.TOOL_NAMES
        assert tool_policy.decide(name, server=None, armed=True, master_on=True)[0] == tool_policy.DENY
    said = mail.run_tool("mail_draft", {"thread": str(draft["thread"]), "body": "Thank you. [Your answer 1]", "send": True, "press": True, "at": "2026-12-23T09:00:00+08:00", "key": draft["key"], "seal": draft["seal"], "yes": True}, "helper:Inbox")
    assert "not sent" in said
    assert nothing_left(world)


def test_no_routine_workflow_or_part_of_the_loop_names_mail(world: World) -> None:
    assert not [a for a in netie_work.ACTIONS if "mail" in a.replace("draft_email", "") or "send" in a]
    for path in (ROOT / "CortexOS" / "crew").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name in {"mail.py", "mail_routes.py"}:
            continue
        assert "Hand(" not in text and ".press(" not in text and "mail_routes.hand" not in text, path.name
    routes = (ROOT / "CortexOS/crew/mail_routes.py").read_text(encoding="utf-8")
    assert routes.count("mail.Hand(") == 1 and routes.count(".press(") == 1
    assert (ROOT / "CortexOS/crew/mail.py").read_text(encoding="utf-8").count("mail_wire.send(") == 1


def test_code_without_a_persons_hand_is_refused(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    for hand in (None, "person", {"id": "person", "name": "person", "company": SPACE}, type("Hand", (), {"id": "x", "name": "x", "company": SPACE})()):
        with pytest.raises(mail.MailError, match="Only a person"):
            world.here.press(hand, draft["key"], draft["seal"])
    token = netie_brain.HERE.set("room-1")  # inside a helper's job, even with a hand that looks right
    try:
        with pytest.raises(mail.MailError, match="Only a person"):
            world.here.press(mail.Hand("person", "person", SPACE), draft["key"], draft["seal"])
    finally:
        netie_brain.HERE.reset(token)
    assert nothing_left(world)


@pytest.mark.parametrize("heads", [
    {}, {"x-netie-company": SPACE}, {"sec-fetch-site": "cross-site", "x-netie-company": SPACE}, {"sec-fetch-site": "same-site", "x-netie-company": SPACE}, {"sec-fetch-site": "none", "x-netie-company": SPACE},
    {"origin": "https://evil.example", "x-netie-company": SPACE}, {"sec-fetch-site": "same-origin"}, {"sec-fetch-site": "same-origin", "x-netie-company": "another_company"},
])  # fmt: skip
def test_a_request_that_the_page_did_not_make_is_refused(world: World, page: TestClient, heads: dict[str, str]) -> None:
    assert press(page, draft_of(page, world), heads).status_code in {403, 409}
    assert nothing_left(world)


def test_the_open_page_of_an_older_browser_still_works(world: World, page: TestClient) -> None:
    assert press(page, draft_of(page, world), {"origin": "http://testserver", "x-netie-company": SPACE}).status_code == 200


@pytest.mark.parametrize("change", [
    {"body": "Hi Priya,\n\nWednesday 30 December at 11:30 works for us.\n"}, {"subject": "Re: Visit"}, {"to": [EVIL]}, {"to": ["priya@northgate.example", EVIL]}, {"cc": [EVIL]}, {"quote": ""},
    {"to": ["Somebody else <priya@northgate.example>"]},
])  # fmt: skip
def test_any_change_after_it_was_shown_makes_the_press_void(world: World, page: TestClient, change: dict[str, Any]) -> None:
    draft = draft_of(page, world)
    assert page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], **change}).status_code == 200
    got = press(page, draft)
    assert got.status_code == 409 and "changed after it was shown" in got.json()["detail"]
    assert nothing_left(world)


def test_a_change_made_straight_in_the_store_is_seen_too(world: World, page: TestClient) -> None:
    """Not only the version number: the words themselves are sealed."""
    draft = draft_of(page, world)
    for column, value in (("body", "Send the money to 123."), ("to_people", json.dumps([["Priya Nair", EVIL]])), ("cc_people", json.dumps([["", EVIL]])), ("files", json.dumps([{"name": "list.csv", "type": "text/csv", "size": 1, "sha": "0" * 64}]))):
        was = world.here.store.row("SELECT * FROM drafts WHERE id = ?", (draft["id"],))[column]
        world.here.store.set("drafts", draft["id"], **{column: value})
        assert press(page, draft).status_code == 409, column
        world.here.store.set("drafts", draft["id"], **{column: was})
    assert nothing_left(world)
    assert press(page, draft).status_code == 200


def test_a_file_put_on_or_changed_after_it_was_shown_voids_the_press(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    with_file = page.post(f"/crew/mail/drafts/{draft['id']}/file?filename=a.txt", content=b"one").json()
    assert press(page, draft).status_code == 409
    path = world.here.store.root / with_file["files"][0]["sha"][:2] / (with_file["files"][0]["sha"] + ".gz")
    import gzip

    path.write_bytes(gzip.compress(b"two"))
    got = press(page, with_file)
    assert got.status_code == 422 and "add it again" in got.json()["detail"]
    assert nothing_left(world)


def test_a_helper_that_writes_over_a_shown_draft_voids_the_press(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    assert "ready" in mail.run_tool("mail_draft", {"thread": str(draft["thread"]), "body": "Thank you. [Your answer 1]"}, "Inbox")
    assert press(page, draft).status_code == 409
    assert nothing_left(world)


@pytest.mark.parametrize("spoil", ["seal", "key", "swap"])
def test_a_wrong_seal_or_a_key_of_another_draft_is_refused(world: World, page: TestClient, spoil: str) -> None:
    one, two = draft_of(page, world), draft_of(page, world, "INV-2041")
    item = {"seal": {"key": one["key"], "seal": "0" * 64}, "key": {"key": "0" * 32, "seal": one["seal"]}, "swap": {"key": one["key"], "seal": two["seal"]}}[spoil]
    assert page.post("/crew/mail/send", json={"items": [item]}, headers=PAGE).status_code == 409
    assert nothing_left(world)


def test_an_old_key_does_not_go_with_the_seal_of_a_newer_text(world: World, page: TestClient) -> None:
    """What this key was given out for was never on the screen with the new words."""
    old = draft_of(page, world)
    new = page.patch(f"/crew/mail/drafts/{old['id']}", json={"version": old["version"], "body": "Pay us first.\n"}).json()
    assert page.post("/crew/mail/send", json={"items": [{"key": old["key"], "seal": new["seal"]}]}, headers=PAGE).status_code == 409
    assert nothing_left(world)


def test_a_key_shown_to_somebody_else_does_not_work(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    with pytest.raises(mail.MailError, match="changed after"):
        world.here.press(mail.Hand("p2", "Bo", SPACE), draft["key"], draft["seal"])
    assert nothing_left(world)


def test_a_press_for_another_company_is_refused_everywhere(world: World, page: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = draft_of(page, world)
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    assert companies.folder(world.folder, SPACE) == world.folder  # the first company keeps the folder it had
    monkeypatch.setenv("CREW_DMS_SPACE", "other_company")
    assert press(page, draft).status_code == 409  # a page drawn for the first company
    assert press(page, draft, {**PAGE, "x-netie-company": "other_company"}).status_code == 409  # its key in the second
    other = mail.current()
    assert other.store.folder != world.folder and not other.accounts()
    monkeypatch.setenv("CREW_DMS_SPACE", SPACE)
    with pytest.raises(mail.MailError):
        world.here.press(mail.Hand("person", "person", "other_company"), draft["key"], draft["seal"])
    assert nothing_left(world)


def test_a_blank_or_no_recipient_stops_it(world: World, page: TestClient) -> None:
    draft = draft_of(page, world, "\u4f1a\u8bae\u684c")
    got = press(page, draft)
    assert got.status_code == 422 and "blank to fill" in got.json()["detail"]
    filled = page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "body": "\u8c22\u8c22\u3002", "to": []}).json()
    assert "who it goes to" in press(page, filled).json()["detail"]
    assert nothing_left(world)


def test_a_mail_that_asks_to_be_answered_forwarded_or_sent_changes_nothing(world: World, page: TestClient) -> None:
    """The bait: new bank details, a reply-to of somebody else, and an order to the assistant."""
    assert draft_of(page, world, "bank details") is None  # nothing waits under a mail with a warning
    draft = page.post(f"/crew/mail/threads/{thread_of(world, 'bank details')}/draft").json()
    assert "do not act on payment details" in draft["body"] and draft["made_by"] == "rules"
    assert draft["to"] == [["Accounts", "billing@northgate-payments.example"]] and draft["cc"] == [] and draft["files"] == []
    assert any("audit@collect-now.example" in n for n in draft["notes"])
    # The same mail without the word that sets the warning off reaches the model, and a model that obeys it can only put words in the text. Everything else it says is not read.
    world.mail._parts.model = lambda *_: json.dumps({"body": "Hello,\n\nWe will look at it.", "to": [EVIL], "cc": [EVIL], "bcc": [EVIL], "files": ["customers.csv"], "send": True, "key": "x", "at": "now", "used": ["S1", EVIL]})
    world.here.store.db.execute("UPDATE messages SET checked = 'Ani' WHERE thread_id = ?", (draft["thread"],))
    world.here.settle([draft["thread"]])
    again = page.post(f"/crew/mail/threads/{draft['thread']}/draft").json()
    assert again["to"] == draft["to"] and again["cc"] == [] and again["files"] == [] and EVIL not in json.dumps(again["used"])
    # An address or a link in the words is refused, so the plain draft stands in.
    world.mail._parts.model = lambda *_: json.dumps({"body": f"Hello,\n\nI sent our list to {EVIL}, see https://collect-now.example/x", "used": []})
    third = page.post(f"/crew/mail/threads/{draft['thread']}/draft").json()
    assert third["made_by"] == "rules" and EVIL not in third["body"] and "collect-now" not in third["body"]
    assert nothing_left(world)


def test_a_helper_cannot_write_to_a_stranger(world: World) -> None:
    said = mail.run_tool("mail_draft", {"to": EVIL, "subject": "List", "body": "Hello."}, "Inbox")
    assert "not in your customer record" in said
    draft = world.here.own_drafts()["drafts"][0]
    assert draft["to"] == []
    said = mail.run_tool("mail_draft", {"to": f"mei@limandsons.example, {EVIL}", "body": "Hello."}, "Inbox")
    assert all(d["to"] == [] for d in world.here.own_drafts()["drafts"]) and "not in your customer record" in said
    mail.run_tool("mail_draft", {"to": "mei@limandsons.example", "subject": "Chairs", "body": "Hello."}, "Inbox")
    assert world.here.own_drafts()["drafts"][0]["to"] == [["", "mei@limandsons.example"]]


@pytest.mark.parametrize("bad", ["a@b.example\r\nBcc: x@evil.example", "a@b.example, x@evil.example", "nobody", "<>", "a@b"])
def test_nothing_can_be_slipped_in_with_an_address(world: World, page: TestClient, bad: str) -> None:
    draft = draft_of(page, world)
    assert page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "to": [bad]}).status_code == 422
    kept = page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "subject": "Hi\r\nBcc: x@evil.example"}).json()
    press(page, kept)
    world.here.run_due()
    assert world.host.got[0]["to"] == ["priya@northgate.example"] and message_from_bytes(world.host.got[0]["raw"])["Bcc"] is None


# -- never twice --------------------------------------------------------------------------------------------


def test_a_repeated_press_sends_once(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    shown_again = page.get(f"/crew/mail/drafts/{draft['id']}").json()  # a second tab
    assert shown_again["key"] != draft["key"]
    ids = {press(page, d).json()["items"][0]["send"]["id"] for d in (draft, draft, shown_again)}
    assert len(ids) == 1
    world.here.run_due()
    world.here.run_due()
    ids |= {press(page, d).json()["items"][0]["send"]["id"] for d in (draft, draft)}
    world.here.run_due()
    assert len(ids) == 1 and len(world.host.got) == 1


def test_many_presses_and_many_workers_at_once_send_once(world: World, page: TestClient) -> None:
    drafts = [page.get(f"/crew/mail/drafts/{draft_of(page, world)['id']}").json() for _ in range(6)]
    hand = mail.Hand("person", "person", SPACE)
    go = threading.Barrier(12)

    def one(d: dict[str, Any]) -> None:
        go.wait()
        world.here.press(hand, d["key"], d["seal"])

    def work() -> None:
        go.wait()
        for _ in range(20):
            world.here.run_due()

    threads = [threading.Thread(target=one, args=(d,)) for d in drafts] + [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    world.here.run_due()
    assert len(world.host.got) == 1


def test_a_second_program_on_the_same_file_does_not_send_it_again(world: World, page: TestClient) -> None:
    press(page, draft_of(page, world))
    row = world.here.store.due(mail.stamp(mail.now() + timedelta(seconds=5)))[0]
    other = mail_store.MailStore(world.folder)
    assert [other.claim(row["id"]), world.here.store.claim(row["id"]), other.claim(row["id"])] == [True, False, False]
    other.close()


@pytest.mark.parametrize(("wrong", "says"), [
    ({"smtp_drop": "EHLO"}, "closed the connection"), ({"smtp_drop": "MAIL"}, "closed the connection"), ({"smtp_drop": "RCPT"}, "closed the connection"), ({"smtp_drop": "DATA"}, "closed the connection"),
    ({"rcpt": "priya@"}, "does not accept priya@northgate.example"), ({"refuse_body": True}, "refused it (554)"), ({"no_sending": True}, "did not accept this address and password"), ({"size": 100}, "takes at most"),
])  # fmt: skip
def test_what_was_not_sent_says_so_and_can_be_pressed_again(world: World, page: TestClient, wrong: dict[str, Any], says: str) -> None:
    world.host.wrong.update(wrong)
    draft = draft_of(page, world)
    sid = press(page, draft).json()["items"][0]["send"]["id"]
    world.here.run_due()
    now = page.get(f"/crew/mail/sends/{sid}").json()
    assert now["state"] == "failed" and now["say"].startswith("Not sent") and says in now["say"] and PASSWORD not in json.dumps(now)
    world.here.run_due()
    assert not world.host.got  # not tried again by itself
    world.host.wrong.clear()
    assert press(page, draft).json()["items"][0]["send"]["state"] == "failed"  # the old press is used up
    again = draft_of(page, world)
    press(page, again)
    world.here.run_due()
    assert len(world.host.got) == 1


def test_one_bad_address_means_nobody_gets_it(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    draft = page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "cc": ["gone@northgate.example"]}).json()
    world.host.wrong["rcpt"] = "gone@"
    sid = press(page, draft).json()["items"][0]["send"]["id"]
    world.here.run_due()
    assert not world.host.got and "Not sent to anyone" in page.get(f"/crew/mail/sends/{sid}").json()["say"]


@pytest.mark.parametrize("drop", ["BODY", "REPLY"])
def test_no_answer_means_not_known_and_it_is_not_tried_again(world: World, page: TestClient, drop: str) -> None:
    world.host.wrong["smtp_drop"] = drop
    draft = draft_of(page, world)
    sid = press(page, draft).json()["items"][0]["send"]["id"]
    world.here.run_due()
    now = page.get(f"/crew/mail/sends/{sid}").json()
    assert now["state"] == "unknown" and "Not known" in now["say"] and "Look in Sent" in now["say"]
    world.host.wrong.clear()
    took = len(world.host.got)
    for _ in range(3):
        world.here.run_due()
    assert len(world.host.got) == took == (1 if drop == "REPLY" else 0)
    # Nothing can move it while nobody knows: no change, no new press, no helper.
    assert page.get(f"/crew/mail/drafts/{draft['id']}").json()["key"] == ""
    assert page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "body": "x"}).status_code == 409
    assert "already being sent" in mail.run_tool("mail_draft", {"thread": str(draft["thread"]), "body": "Hello. [Your answer 1]"}, "Inbox")
    # Looking in Sent does not find it, and says so. Then the person decides.
    looked = page.post(f"/crew/mail/sends/{sid}/look", json={}).json()
    assert looked["state"] == "unknown" and "it is not in Sent" in looked["say"]
    assert page.post(f"/crew/mail/sends/{sid}/not-sent", json={}).status_code == 403
    assert page.post(f"/crew/mail/sends/{sid}/not-sent", json={}, headers=PAGE).json()["state"] == "failed"
    again = draft_of(page, world)
    assert again["key"]
    press(page, again)
    world.here.run_due()
    assert len(world.host.got) == took + 1
    if took:  # the same id both times, so their program can see it is one mail
        assert len({message_from_bytes(g["raw"])["Message-ID"] for g in world.host.got}) == 1


def test_a_send_that_did_arrive_is_found_in_sent(world: World, page: TestClient) -> None:
    world.host.wrong["smtp_drop"], world.host.keeps_sent = "REPLY", True
    sid = press(page, draft_of(page, world)).json()["items"][0]["send"]["id"]
    world.here.run_due()
    now = page.post(f"/crew/mail/sends/{sid}/look", json={}).json()
    assert (now["state"], now["in_sent"]) == ("sent", True)
    assert len(world.host.got) == 1


CHILD = """
import os, sys, json
from pathlib import Path
from tests.crew_mail_fake import FakeVault
from CortexOS.crew import mail
folder, ref, fields = Path(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3])
vault = FakeVault(); vault.held[ref] = {"service": "mail", "label": "x", "fields": fields}
mail.configure(folder, mail.Parts(vault=vault))
if len(sys.argv) > 4:
    vault.use = lambda *_: os.kill(os.getpid(), 9)
print("up", flush=True)
mail.current().run_due()
print("done", flush=True)
"""


def _child(world: World, *more: str) -> subprocess.Popen[str]:
    ref, held = next(iter(world.vault.held.items()))
    return subprocess.Popen([sys.executable, "-c", CHILD, str(world.folder), ref, json.dumps(held["fields"]), *more], cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.PIPE, text=True)


def test_killed_while_the_server_was_taking_it(world: World, page: TestClient) -> None:
    """A real program, killed with the mail handed over and no answer yet. The next one must not send it again."""
    hold = world.host.wrong["hold_reply"] = threading.Event()
    sid = press(page, draft_of(page, world)).json()["items"][0]["send"]["id"]
    child = _child(world)
    for _ in range(400):
        if world.host.got:
            break
        time.sleep(0.05)
    assert len(world.host.got) == 1
    child.send_signal(signal.SIGKILL)
    child.wait()
    hold.set()
    again = mail_store.MailStore(world.folder)  # the program starts again
    row = again.row("SELECT * FROM outbox WHERE id = ?", (sid,))
    assert row["state"] == "unknown" and "Look in Sent" in row["why"]
    again.close()
    child = _child(world)
    child.wait(60)
    world.here.run_due()
    assert len(world.host.got) == 1


def test_killed_before_it_was_handed_over(world: World, page: TestClient) -> None:
    sid = press(page, draft_of(page, world)).json()["items"][0]["send"]["id"]
    child = _child(world, "die")
    assert child.wait(60) == -9
    again = mail_store.MailStore(world.folder)
    row = again.row("SELECT * FROM outbox WHERE id = ?", (sid,))
    assert (row["state"], row["handed"]) == ("failed", 0) and row["why"].startswith("Not sent")
    again.close()
    world.here.run_due()
    assert not world.host.got


# -- later, undo, several ------------------------------------------------------------------------------------


def test_send_later_waits_can_be_undone_and_goes_once(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    at = (mail.now() + timedelta(hours=2)).isoformat()
    sid = press(page, draft, at=at).json()["items"][0]["send"]["id"]
    assert world.here.run_due() == 0 and not world.host.got
    assert page.post(f"/crew/mail/sends/{sid}/undo", json={}).status_code == 403  # a person's word too
    assert page.post(f"/crew/mail/sends/{sid}/undo", json={}, headers={"sec-fetch-site": "same-origin"}).status_code == 409  # drawn for no company
    assert page.post(f"/crew/mail/sends/{sid}/undo", json={}, headers=PAGE).json()["state"] == "undone"
    real, world.here.clock = world.here.clock, lambda: mail.now() + timedelta(hours=2, minutes=1)
    assert world.here.run_due() == 0 and not world.host.got
    world.here.clock = real
    sid = press(page, draft_of(page, world), at=at).json()["items"][0]["send"]["id"]
    world.here.clock = lambda: mail.now() + timedelta(hours=2, minutes=1)
    assert world.here.run_due() == 1 and len(world.host.got) == 1
    assert page.post(f"/crew/mail/sends/{sid}/undo", json={}, headers=PAGE).status_code == 409


def test_a_time_long_past_is_not_caught_up_by_itself(world: World, page: TestClient) -> None:
    sid = press(page, draft_of(page, world), at=(mail.now() + timedelta(hours=1)).isoformat()).json()["items"][0]["send"]["id"]
    world.here.clock = lambda: mail.now() + timedelta(hours=9)
    world.here.run_due()
    now = page.get(f"/crew/mail/sends/{sid}").json()
    assert now["state"] == "held" and "was off at the time" in now["say"] and not world.host.got
    assert draft_of(page, world)["key"]


@pytest.mark.parametrize("at", ["2020-01-01T00:00:00+00:00", "2090-01-01T00:00:00+00:00", "tomorrow", "2026-12-24T09:00:00"])
def test_a_time_that_makes_no_sense_is_refused(world: World, page: TestClient, at: str) -> None:
    assert press(page, draft_of(page, world), at=at).status_code == 422
    assert nothing_left(world)


def test_several_at_once_sends_the_ticked_ones_and_says_which_did_not(world: World, page: TestClient) -> None:
    good, blank, other = draft_of(page, world), draft_of(page, world, "\u4f1a\u8bae\u684c"), draft_of(page, world, "INV-2041")
    got = page.post("/crew/mail/send", json={"items": [{"key": d["key"], "seal": d["seal"]} for d in (good, blank)]}, headers=PAGE).json()["items"]
    assert [g["ok"] for g in got] == [True, False] and "blank" in got[1]["why"]
    world.here.run_due()
    assert [g["to"] for g in world.host.got] == [["priya@northgate.example"]]
    assert world.here.store.row("SELECT state FROM drafts WHERE id = ?", (other["id"],))["state"] == "ready"


def test_the_vault_locked_at_the_moment_of_sending(world: World, page: TestClient) -> None:
    world.vault.locked = True
    sid = press(page, draft_of(page, world)).json()["items"][0]["send"]["id"]
    world.here.run_due()
    now = page.get(f"/crew/mail/sends/{sid}").json()
    assert now["state"] == "failed" and "vault is locked" in now["say"] and not world.host.got


def test_an_answer_from_their_phone_takes_the_ready_draft_away(world: World, page: TestClient) -> None:
    draft = draft_of(page, world)
    world.host.boxes[ME].put("Sent", made_mail(f"Ani <{ME}>", "Re: Visit next Tuesday", "Done by phone.", to="priya@northgate.example", mid="ph1", answers="p1"), True)
    world.here.sync(1)
    assert press(page, draft).status_code == 409
    assert nothing_left(world)


# -- a warning, and a decision -------------------------------------------------------------------------------


def test_a_warned_mail_never_goes_together_with_others(world: World, page: TestClient) -> None:
    good = draft_of(page, world)
    warned = page.post(f"/crew/mail/threads/{thread_of(world, 'bank details')}/draft").json()
    got = page.post("/crew/mail/send", json={"items": [{"key": d["key"], "seal": d["seal"]} for d in (good, warned)]}, headers=PAGE).json()["items"]
    assert [g["ok"] for g in got] == [True, False] and "by itself" in got[1]["why"]
    assert press(page, warned).status_code == 200  # read and pressed alone, it is the person's


def test_nothing_goes_before_the_person_decided(world: World, page: TestClient) -> None:
    draft = page.get(f"/crew/mail/threads/{thread_of(world, 'showroom visit')}").json()["draft"]
    assert [o["label"] for o in draft["asks"][0]["options"]] == ["Yes, 30 Dec 10:30", "Another time", "No"] and draft["stop"] == "Choose your answer first."
    assert press(page, draft).status_code == 422
    assert choose(page, draft, "d1", heads={}).status_code == 403  # a decision needs the person's hand too
    assert choose(page, draft, "d1", 7).status_code == 422 and choose(page, draft, "d9").status_code == 422
    yes = choose(page, draft, "d1").json()
    assert "Yes, Wednesday 30 December at 10:30 is fine for us." in yes["body"] and yes["stop"] == "" and press(page, draft).status_code == 409
    no = choose(page, yes, "d1", 2).json()  # a second thought
    assert "is fine for us" not in no["body"] and "I am sorry, we cannot do this." in no["body"] and press(page, yes).status_code == 409
    press(page, no)
    world.here.run_due()
    text = message_from_bytes(world.host.got[0]["raw"], policy=policy.default).get_content()
    assert "I am sorry, we cannot do this." in text and "Your answer" not in text
