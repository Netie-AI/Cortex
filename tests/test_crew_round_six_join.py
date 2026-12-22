"""Online search, past work, the north star and skills in the whole app: what only shows when they are together."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from CortexOS.crew import skill_try
from tests.crew_joined import Joined
from tests.crew_netie_fake import call
from tests.crew_past_dev import bring


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.close()


def _me(who: object) -> str:
    return str(who.get("/crew/signin/me").json()["person"]["id"])  # type: ignore[attr-defined]


def test_past_work_is_its_owners_until_it_is_shared(app: Joined) -> None:
    bring([("Pay/x.txt", b"the pangolin salary letter for the canteen", "2026-01-01"), ("Open/Canteen proposal.txt", b"Proposal for a school canteen with halal kitchen", "2026-01-02")], _me(app.ann), "Ann")
    assert app.ann.get("/crew/past").json()["documents"] == 2 and app.ben.get("/crew/past").json()["documents"] == 0
    assert app.vic.get("/crew/past").status_code == 200 and app.vic.post("/crew/past/looks").status_code == 403
    mine, his = app.private(app.ann), app.private(app.ben)
    app.say(app.ann, mine, "find it", call("past_find", words="pangolin salary"), "Here.")
    assert "pangolin salary" in app.told(mine)[-1]
    app.say(app.ben, his, "find it", call("past_find", words="pangolin salary"), "No.")
    assert "pangolin" not in app.told(his)[-1]
    room = app.ben.get("/crew/netie/room").json()["space_id"]
    app.say(app.ann, "", "Netie, find it", call("past_find", words="pangolin salary"), "No.")
    assert "pangolin" not in app.told(room)[-1], "her own is not brought into the company room either"
    app.ann.post("/crew/past/share", json={"folder": "Open", "on": True})
    app.say(app.ben, "", "Netie, make a doc", call("doc_new", title="Proposal: a school canteen", text="x"), "Done.")
    assert "You made something like this before" in app.told(room)[-1]


def test_the_north_star_goes_to_every_helper_word_for_word_after_a_yes(app: Joined) -> None:
    words = "Reach 40 customers by December 2027"
    app.say(app.ben, "", "Netie, hello", "Hello.")
    assert all(words not in str(c["messages"]) for c in app.model.calls)
    assert app.owner.post("/crew/north-star/line", json={"whose": "company", "do": "write", "kind": "goal", "words": words}).status_code == 200
    app.say(app.ben, "", "Netie, hello", "Hello.")
    assert all(words not in str(c["messages"]) for c in app.model.calls), "not before the yes"
    assert app.owner.post("/crew/north-star/yes", json={"whose": "company", "seq": 1}).status_code == 200
    app.model.calls.clear()
    app.say(app.ben, "", "Netie, hello", call("spawn_agent", name="Runner", role="", brief="Goal: say hello.\nDone when: said.", output=""), call("wait_for_replies"), "Hello.")
    app.until(lambda: any(str(c["system"]).startswith("You are a helper") for c in app.model.calls))
    seen = {str(c["system"])[:16]: str(c["messages"]) for c in app.model.calls}
    assert len(seen) == 2 and all(words in text for text in seen.values()), "Netie and the helper it started"
    assert app.ben.post("/crew/north-star/line", json={"whose": "company", "do": "write", "kind": "goal", "words": "Mine"}).status_code == 403


def test_past_work_and_searches_are_held_when_a_skill_is_tried(app: Joined) -> None:
    for name in ("past_find", "past_read", "web_search", "web_read", "web_collect", "research", "table_suggest", "calendar_suggest"):
        assert skill_try.WAYS[name] == skill_try.HOLD, name


def test_every_new_page_is_there_and_a_viewer_changes_nothing(app: Joined) -> None:
    page = app.owner.get("/app").text
    for name in ("web", "skills", "past", "north-star", "tables", "calendar"):
        assert f'data-page="{name}"' in page
    for path in ("/co-web.js", "/co-web.css", "/co-skills.js", "/co-skills.css", "/co-past.js", "/co-past.css"):
        assert app.owner.get(path).status_code == 200, path
    for path in ("web/research", "skills", "skills/new", "past/looks", "north-star/line", "north-star/yes"):
        assert app.vic.post(f"/crew/{path}", json={}).status_code in (403, 404, 405), path
        assert app.vic.post(f"/crew/{path}", json={}).status_code != 200
