"""Meetings over the whole app with three people, a stand-in Meetings server and a scripted model."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import meetings
from tests.crew_joined import Joined
from tests.crew_meetings_fake import TOKEN, FakeMeetings

MADE = {
    "title": "Shop launch",
    "summary": "The launch moves to the new shop. A budget of 5000 was approved.",
    "decisions": [
        {"text": "Move the launch to the new shop", "quote": "move the launch to the new shop"},
        {"text": "Hire a second driver", "quote": "we will hire a second driver"},
    ],
    "todos": [
        {"task": "Send the price list", "owner": "Speaker 2", "due": "2030-03-01", "quote": "I will send the price list on Friday."},
        {"task": "Call the printer", "owner": "Mei", "due": "", "quote": "Mei, please call the printer."},
        {"task": "Book the hall", "owner": "Ravi", "due": "", "quote": "We agreed to move the launch to the new shop."},
    ],
}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    fake = FakeMeetings(tmp_path)
    monkeypatch.setenv("CREW_MEETINGS_URL", fake.url)
    monkeypatch.setenv("CREW_MEETINGS_TOKEN_FILE", str(fake.token_file))
    made = Joined(tmp_path / "data", monkeypatch)
    made.fake = fake  # type: ignore[attr-defined]
    made.model.other["You write the minutes"] = MADE
    yield made
    made.close()
    fake.close()


def ok(res: Any, code: int = 200) -> Any:
    assert res.status_code == code, res.text
    return res.json() if res.content else None


def pasted(app: Joined, who: Any) -> str:
    text = "[00:00] Jian: We agreed to move the launch to the new shop.\n[00:03] Speaker 2: I will send the price list on Friday.\n[00:07] Jian: Mei, please call the printer."
    return str(ok(who.post("/crew/meetings", json={"source": "paste", "text": text}), 201)["id"])


def written(app: Joined, who: Any, mid: str) -> dict[str, Any]:
    return app.until(lambda: (got := ok(who.get(f"/crew/meetings/{mid}")))["minutes_state"] in ("done", "failed", "none") and got)


def chunk(who: Any, mid: str, seg: int, n: int, data: bytes) -> Any:
    return who.post(f"/crew/meetings/{mid}/chunk?seg={seg}&n={n}&ext=webm", content=data, headers={"content-type": "application/octet-stream"})


def test_recording_needs_the_tick_and_the_browser_never_gets_the_token(app: Joined) -> None:
    refused = app.ben.post("/crew/meetings", json={"source": "record"})
    assert refused.status_code == 422 and "agreed" in refused.text
    assert app.fake.meetings == {}  # nothing was started
    got = ok(app.ben.post("/crew/meetings", json={"source": "record", "agreed": True}), 201)
    assert got["agreed_by"] == "Ben Member" and got["agreed_at"] and got["state"] == "recording" and "remote" not in got
    assert next(iter(app.fake.meetings.values()))["body"]["local_only"] is True  # the server asks no model
    for path in ("/crew/meetings", f"/crew/meetings/{got['id']}", "/app", "/co-meetings.js"):
        assert TOKEN not in app.ben.get(path).text


def test_pieces_arrive_once_each_and_it_is_not_saved_before_all_are_there(app: Joined) -> None:
    mid = ok(app.ben.post("/crew/meetings", json={"source": "record", "agreed": True}), 201)["id"]
    ok(chunk(app.ben, mid, 0, 0, b"a0"))
    again = chunk(app.ben, mid, 0, 0, b"a0")  # the answer got lost, so it is sent twice
    assert again.status_code == 409 and again.json()["next"] == 1
    skipped = chunk(app.ben, mid, 0, 2, b"a2")
    assert skipped.status_code == 409 and skipped.json()["next"] == 1
    early = app.ben.post(f"/crew/meetings/{mid}/done", json={"parts": {"0": 2}})
    assert early.status_code == 409 and early.json()["detail"]["have"] == {"0": 1}
    assert ok(app.ben.get(f"/crew/meetings/{mid}"))["state"] == "recording"
    ok(chunk(app.ben, mid, 0, 1, b"a1"))
    ok(chunk(app.ben, mid, 1, 0, b"b0"))
    ok(app.ben.post(f"/crew/meetings/{mid}/done", json={"parts": {"0": 2, "1": 1}}))
    remote = next(iter(app.fake.meetings.values()))
    assert remote["audio"] == b"a0a1b0"
    late = chunk(app.ben, mid, 1, 1, b"b1")  # a closed recording takes nothing, and says so
    assert late.status_code == 409 and late.json()["closed"] is True
    got = written(app, app.ben, mid)
    assert got["state"] == "ready" and [t["who"] for t in got["turns"]] == ["Jian", "Speaker 2", "Jian"]
    heard = app.ben.get(f"/crew/meetings/{mid}/audio", headers={"range": "bytes=2-3"})
    assert heard.status_code == 206 and heard.content == b"a1"


def test_what_is_not_in_the_transcript_is_refused(app: Joined) -> None:
    mid = pasted(app, app.ben)
    got = written(app, app.ben, mid)["minutes"]
    assert [d["text"] for d in got["decisions"]] == ["Move the launch to the new shop"]
    assert got["summary"] == "The launch moves to the new shop."  # nobody said 5000
    price, printer, hall = got["todos"]
    assert price["due"] == "" and price["owner"] == "Speaker 2"  # the model made up 2030-03-01
    assert printer["owner"] == "Mei" and hall["owner"] == ""  # Mei is named in the line, Ravi is nowhere
    left = " ".join(got["left_out"])
    assert "date that nobody said" in left and "not in the transcript" in left and "Ravi" in left and "number or a day" in left


def test_a_date_stands_only_on_words_that_mean_it() -> None:
    day = date(2026, 12, 23)  # a Wednesday
    said = meetings.dates_said
    assert date(2026, 12, 25) in said("I will send it on Friday", day)
    assert date(2027, 1, 1) in said("next Friday then", day)
    assert said("by 5 January", day) == {date(2027, 1, 5)}
    assert date(2026, 12, 24) in said("明天给你", day) and date(2026, 12, 31) in said("下周四交", day)
    assert said("I may send it some time", day) == set()
    turns = [{"who": "Ani", "text": "I will send it on Friday"}]
    one = {"todos": [{"task": "Send it", "due": "2026-12-25", "owner": "Ani", "quote": "send it on Friday"}]}
    assert meetings.check_minutes(one, turns, day)["todos"][0]["due"] == "2026-12-25"
    one["todos"][0]["due"] = "2026-12-28"
    assert meetings.check_minutes(one, turns, day)["todos"][0]["due"] == ""


def test_private_stays_private_until_it_is_shared(app: Joined) -> None:
    mid = pasted(app, app.ben)
    written(app, app.ben, mid)
    found = lambda who: [h for h in ok(who.get("/crew/docs/find?q=price+list"))["items"] if h["kind"] == "Meeting"]  # noqa: E731
    chip = lambda who: ok(who.post("/crew/links/page", json={"refs": [f"meetings/{mid}"], "texts": []}))["faces"][f"meetings/{mid}"]  # noqa: E731
    assert len(found(app.ben)) == 1
    for other in (app.owner, app.ann, app.vic):  # the owner of the copy too
        assert other.get(f"/crew/meetings/{mid}").status_code == 404
        assert other.get(f"/crew/meetings/{mid}/audio").status_code == 404
        assert ok(other.get("/crew/meetings"))["meetings"] == []
        assert found(other) == [] and chip(other).get("hidden")
    assert app.ann.delete(f"/crew/meetings/{mid}").status_code == 404
    ok(app.ben.patch(f"/crew/meetings/{mid}", json={"shared": True}))
    assert ok(app.ann.get(f"/crew/meetings/{mid}"))["mine"] is False and len(found(app.ann)) == 1 and chip(app.ann)["name"] == "Shop launch"
    for res in (app.ann.patch(f"/crew/meetings/{mid}", json={"title": "x"}), app.ann.post(f"/crew/meetings/{mid}/tasks", json={}), app.ann.delete(f"/crew/meetings/{mid}")):
        assert res.status_code == 403
    assert app.vic.post("/crew/meetings", json={"source": "notes", "text": "x"}).status_code == 403
    ok(app.ben.patch(f"/crew/meetings/{mid}", json={"shared": False}))
    assert app.ann.get(f"/crew/meetings/{mid}").status_code == 404 and found(app.ann) == []


def test_a_to_do_is_made_a_task_once(app: Joined) -> None:
    mid = pasted(app, app.ben)
    todos = written(app, app.ben, mid)["minutes"]["todos"]
    tasks = lambda: ok(app.ben.get("/crew/company/tasks?limit=200"))["items"]  # noqa: E731
    before = len(tasks())
    ok(app.ben.patch(f"/crew/meetings/{mid}", json={"account_id": ok(app.ben.post("/crew/company/accounts", json={"name": "Harbour Cafe"}), 201)["id"]}))
    one = ok(app.ben.post(f"/crew/meetings/{mid}/tasks", json={"keys": [todos[1]["key"]]}))
    assert len(one["made"]) == 1 and len(ok(app.ben.post(f"/crew/meetings/{mid}/tasks", json={"keys": [todos[1]["key"]]}))["made"]) == 0
    assert len(ok(app.ben.post(f"/crew/meetings/{mid}/tasks", json={}))["made"]) == 2
    got = ok(app.ben.post(f"/crew/meetings/{mid}/tasks", json={}))
    assert got["made"] == [] and len(tasks()) == before + 3
    task = next(t for t in tasks() if t["title"] == "Call the printer")
    assert task["owner"] == "Mei" and task["account_id"] and task["detail"] == f"From a meeting: #/meetings/{mid}"
    assert "printer." not in task["detail"]  # nothing said in the meeting goes along
    ok(app.ben.post(f"/crew/company/history/{one['history_ids'][0]}/undo", json={}))
    assert len(ok(app.ben.post(f"/crew/meetings/{mid}/tasks", json={}))["made"]) == 1  # undone, so it can be made again


def test_minutes_become_one_doc_without_the_transcript(app: Joined) -> None:
    mid = pasted(app, app.ben)
    written(app, app.ben, mid)
    doc = ok(app.ben.post(f"/crew/meetings/{mid}/doc", json={}))["doc_id"]
    assert ok(app.ben.post(f"/crew/meetings/{mid}/doc", json={}))["doc_id"] == doc
    text = str(ok(app.ann.get(f"/crew/docs/{doc}"))["blocks"])
    assert "Send the price list" in text and "I will send" not in text


def test_not_set_or_down_says_so_and_typing_still_works(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ok(app.ben.get("/crew/meetings"))["server"] == "ok"
    app.fake.down = True
    assert ok(app.ben.get("/crew/meetings"))["server"] == "down"
    res = app.ben.post("/crew/meetings", json={"source": "record", "agreed": True})
    assert res.status_code in (502, 503) and ok(app.ben.get("/crew/meetings"))["meetings"] == []
    monkeypatch.delenv("CREW_MEETINGS_URL")
    assert ok(app.ben.get("/crew/meetings"))["server"] == "off"
    assert app.ben.post("/crew/meetings", json={"source": "upload", "agreed": True}).status_code == 503
    notes = ok(app.ben.post("/crew/meetings", json={"source": "notes", "text": "Ani: call the printer"}), 201)
    assert notes["notes"] and written(app, app.ben, pasted(app, app.ben))["minutes"]


def test_without_a_model_the_transcript_stays_and_it_says_so(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import ask_model

    monkeypatch.setattr(ask_model, "model_of", lambda *a: None)
    got = ok(app.ben.get(f"/crew/meetings/{pasted(app, app.ben)}"))
    assert got["minutes"] is None and got["minutes_why"] == "No AI model is set, so no minutes were written." and len(got["turns"]) == 3


def test_an_upload_is_read_and_deleting_takes_the_recording_along(app: Joined) -> None:
    mid = ok(app.ben.post("/crew/meetings", json={"source": "upload", "agreed": True, "title": "Old call"}), 201)["id"]
    assert app.ben.put(f"/crew/meetings/{mid}/audio?name=a.exe", content=b"x").status_code == 422
    got = ok(app.ben.put(f"/crew/meetings/{mid}/audio?name=call.m4a", content=b"sound" * 100))
    assert got["state"] in ("working", "ready")
    assert written(app, app.ben, mid)["turns"]
    assert next(iter(app.fake.meetings.values()))["body"]["local"] == "1"
    ok(app.ben.delete(f"/crew/meetings/{mid}"), 204)
    assert app.fake.meetings == {} and app.ben.get(f"/crew/meetings/{mid}").status_code == 404


def test_todays_three_is_three_and_each_persons_own(app: Joined) -> None:
    put = lambda who, three: who.put("/crew/day", json={"day": "2026-12-25", "three": three})  # noqa: E731
    assert ok(put(app.ben, ["T-1", "T-2", "T-3"]))["three"] == ["T-1", "T-2", "T-3"]
    assert put(app.ben, ["T-1", "T-2", "T-3", "T-4"]).status_code == 422
    assert ok(app.ann.get("/crew/day?day=2026-12-25"))["three"] == []
    assert ok(app.ben.get("/crew/day?day=2026-12-25"))["three"] == ["T-1", "T-2", "T-3"]
    task = ok(app.ben.post("/crew/company/tasks", json={"title": "Open the shop", "steps": "[ ] keys\n[x] sign"}), 201)
    assert task["steps"] == "[ ] keys\n[x] sign"
