"""Online search, past work, the north star and skills in the whole app: what only shows when they are together."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from CortexOS.crew import helper_kinds, skill_try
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


# -- the switches of a helper


OLD = {  # what round five kept for a helper that may only use the record, the figures and its files
    "gathered_data", "search_gathered_text", "read_services_again", "make_deck", "make_workbook", "forecast", "draft_email", "plan_read", "plan_propose", "mail_find", "mail_read", "mail_draft",
    "docs_find", "docs_read", "docs_suggest", "start_campaign", "make_video", "where_is", "web_fetch", "pointer_status", "pointer_observe", "pointer_act", "desktop_see", "desktop_do", "spawn_agent",
}  # fmt: skip


def test_what_was_switched_off_stays_off_also_for_what_came_since() -> None:
    off = helper_kinds.whole(OLD)
    for key, (_label, tools) in helper_kinds.USES.items():
        assert (set(tools) <= off) is (key not in {"records", "figures"}), key
    assert helper_kinds.whole(()) == frozenset(), "a helper nobody touched has everything, as before"
    assert not helper_kinds.whole(["spawn_agent"]) - {"spawn_agent"}, "a helper of a helper brings in no others, and that is all"
    now = helper_kinds.denies(["records", "web"])
    assert "web_search" not in helper_kinds.whole(now) and {"doc_new", "make_film", "past_find", "calendar_read"} <= helper_kinds.whole(now)
    later = [k for k in now if k != "off:tables" and not k.startswith("table_")]  # as if tables came after these switches
    assert "table_suggest" in helper_kinds.whole(later)
    assert not helper_kinds.whole(helper_kinds.denies(list(helper_kinds.USES))) & {t for _l, ts in helper_kinds.USES.values() for t in ts}


def test_every_tool_is_behind_a_switch_or_said_to_have_none() -> None:
    grouped = {t for _label, tools in helper_kinds.USES.values() for t in tools}
    assert set(skill_try.WAYS) - grouped == set(helper_kinds.NO_SWITCH), "put a new tool in a group of helper_kinds.USES"


def test_an_old_helper_with_things_switched_off_cannot_reach_the_new_parts(app: Joined) -> None:
    made = app.owner.post("/crew/bots", json={"name": "Records only", "job": "Looks after the record."})
    assert made.status_code in (200, 201), made.text
    space = made.json()["id"]
    app.crew.runtime.ensure_manager(space)
    app.crew.store.upsert_agent(space, "Manager", deny_tools=sorted(OLD))
    uses = {u["id"]: u["on"] for u in app.owner.get(f"/crew/bots/{space}/about").json()["uses"]}
    assert uses["records"] and not any(uses.get(k) for k in ("web", "docs", "past", "calendar", "tables", "campaign", "mail", "plan"))
    for tool, args in (("web_read", {"url": "https://example.com"}), ("past_find", {"words": "x"}), ("doc_new", {"title": "x", "text": "y"}), ("table_list", {}), ("calendar_read", {"from": "2026-12-01", "to": "2026-12-02"}), ("make_film", {})):
        app.model.room = [call(tool, **args), "No."]
        assert app.owner.post(f"/crew/spaces/{space}/messages", json={"text": "do it"}).status_code in (200, 201, 202)
        app.idle(space)
        said = [m["content"] for m in app.model.calls[-1]["messages"] if m["role"] == "tool"]
        assert said and "denie" in said[-1].lower(), (tool, said[-1:])


def test_strange_input_gets_a_sentence_and_not_a_crash(app: Joined) -> None:
    parts = {"title": "T", "what": "w", "when": "w", "steps": ["a"], "result": ["b"]}
    film = app.ben.post("/crew/film", json={"story": "object", "title": "x"}).json()["id"]
    for odd in (None, -1, 1e308, 10**19, "1" * 5000, "\u0000", [], {}, [[]], True, "NaN"):
        for path, body in (("skills/new", {"parts": parts, "examples": odd}), ("skills/new", {"parts": {**parts, "words": odd}}), ("web/research", {"question": odd}), ("web/collect", {"start": odd, "what": odd})):
            assert app.ben.post(f"/crew/{path}", json=body).status_code < 500, (path, odd)
        assert app.ben.patch(f"/crew/film/{film}", json={"scenes": [{"kind": "slide", "slide": odd}]}).status_code < 500, odd
