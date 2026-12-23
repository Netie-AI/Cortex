"""The north star: every line rests on words that are really there, goals keep their history, and nobody but a person says yes."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import company, north_star, past_work
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.past_work import PastError
from tests.crew_past_dev import FIGURES, bring, sample, word
from tests.test_crew_past import http, made, people  # noqa: F401 - fixtures

ME = Person("person", "person")
OLGA, BEN = Person("olga", "Olga", "owner"), Person("ben", "Ben", "member")
YEAR = date.today().year + 1


@pytest.fixture()
def star(made: Any) -> north_star.NorthStar:  # noqa: F811
    return north_star.current()


def share_all(owner: str = "person") -> None:
    for f in past_work.current().folders(owner)["folders"]:
        if f["mine"] and not f["shared"]:
            past_work.current().share(f["folder"], True, owner, owner)


def write(star: north_star.NorthStar, kind: str, words: str, who: Person = ME, whose: str = "company", **more: Any) -> dict[str, Any]:
    return star.change(whose, who, {"do": "write", "kind": kind, "words": words, **more})


def yes(star: north_star.NorthStar, who: Person = ME, whose: str = "company", **reasons: str) -> dict[str, Any]:
    return star.yes(whose, who, star.page(whose, who)["draft"]["seq"], reasons)


def goals(page: dict[str, Any], part: str = "live") -> list[dict[str, Any]]:
    return [x for x in page[part]["lines"] if x["kind"] == "goal"]


# -- a line and its source ------------------------------------------------------------------------------------------------


def test_every_line_of_a_draft_has_a_source_that_holds_it(star: north_star.NorthStar) -> None:
    bring(sample())
    share_all()
    page = star.draft("company", ME)["draft"]
    assert {x["kind"] for x in page["lines"]} >= {"where", "goal", "delivery", "not", "how", "who"}
    for line in [*page["lines"], *page["ideas"], *(o for c in page["clashes"] for o in c["options"])]:
        assert line["sources"] and line["checked"], line
        for s in line["sources"]:  # looked up here by hand, not by the code under test
            assert " ".join(s["quote"].split()) in " ".join(past_work.current().parts(s["ref"], "person")[s["part"]]["text"].split())
        assert north_star.faithful(line["text"], [s["quote"] for s in line["sources"]])
    # What an AI answered in an old chat is nobody's goal, and neither is what a person only asked it to do.
    assert "biggest store in Asia" not in json.dumps(page) and "Write a short letter" not in json.dumps(page)


def test_what_an_ai_answered_or_a_file_in_a_chat_says_is_never_a_line(star: north_star.NorthStar) -> None:
    goal = f"Our goal is to reach 900 storage customers by December {YEAR}."
    chat = [{"name": "Goals", "updated_at": "2026-10-01T00:00:00Z", "chat_messages": [
        {"sender": "human", "text": f"We want to sell 70 tents by December {YEAR}.", "attachments": [{"file_name": "x.txt", "extracted_content": goal.replace("900", "800")}]}, {"sender": "assistant", "text": goal}]}]  # fmt: skip
    bring([("c/conversations.json", json.dumps(chat).encode(), "")])
    share_all()
    found = north_star.candidates(past_work.current(), past_work.COMPANY, star.today())
    assert [r["number"]["value"] for r in found["goal"]] == ["70"] and found["goal"][0]["sources"][0]["own"]
    [doc] = past_work.current().documents("person")["items"]
    parts = past_work.current().parts(doc["id"], "person")
    n = next(n for n, p in enumerate(parts) if p["by"] == "ai")
    assert not star.holds("", {"kind": "past", "ref": doc["id"], "part": n, "quote": goal})  # and nobody can hand it in as a source


def test_two_sources_that_disagree_are_shown_side_by_side_and_neither_is_chosen(star: north_star.NorthStar) -> None:
    bring(sample())
    share_all()
    page = star.draft("company", ME)["draft"]
    [clash] = page["clashes"]
    assert sorted(o["number"]["value"] for o in clash["options"]) == ["40", "55"] and len({o["sources"][0]["title"] for o in clash["options"]}) == 2
    assert not [x for x in page["lines"] if x.get("number", {}).get("value") in {"40", "55"}]
    with pytest.raises(PastError, match="do not agree"):
        yes(star)
    pick = next(o for o in clash["options"] if o["number"]["value"] == "55")
    page = star.change("company", ME, {"do": "take", "id": pick["id"], "seq": page["seq"]})["draft"]
    assert page["clashes"] == [] and [x["number"]["value"] for x in page["lines"] if x["kind"] == "goal"] == ["250000", "55"]


def test_a_line_whose_words_are_not_there_becomes_a_question(star: north_star.NorthStar) -> None:
    bring(sample())
    share_all()
    star.draft("company", ME)
    page = star.change("company", ME, {"do": "not", "id": star.page("company", ME)["draft"]["clashes"][0]["id"]})
    doc = next(x for x in page["draft"]["lines"] if x["kind"] == "where")["sources"][0]["ref"]
    past_work.current().take_out("person", ids=[doc])
    with pytest.raises(PastError, match="Nothing was put in use"):
        yes(star)
    page = star.page("company", ME)
    assert page["live"] is None and not [x for x in page["draft"]["lines"] if x["kind"] == "where"]
    asked = [a for a in page["draft"]["asks"] if a["kind"] == "where"]
    assert asked and "does not hold these words" in asked[-1]["ask"]


@pytest.mark.parametrize("change", [
    {"quote": "We want to be the biggest store of all."}, {"ref": "0" * 12}, {"part": 0}, {"part": 99}, {"kind": "figure"}, {"kind": "said", "ref": "1"}, {"quote": ""},
])  # fmt: skip
def test_a_made_up_source_is_found_out(star: north_star.NorthStar, change: dict[str, Any]) -> None:
    bring([("a/v.docx", word(["Some words before it", "# Our vision", "We want to be the store that people trust."]), "2026-05-01")])
    share_all()
    [line] = [x for x in star.draft("company", ME)["draft"]["lines"] if x["kind"] == "where"]
    assert star.holds("", line["sources"][0]) and not star._check("", line)
    bad = {**line, "sources": [{**line["sources"][0], **change}]}
    assert not star.holds("", bad["sources"][0]) and star._check("", bad)


def test_a_reading_may_not_say_more_than_its_words() -> None:
    words = [f"Reach 40 storage customers by December {YEAR}."]
    assert north_star.faithful(f"40 storage customers, by 31 December {YEAR}", words)
    for more in ("400 storage customers", f"40 storage customers in Singapore, Penang and Klang by {YEAR}", f"40 storage customers by December {YEAR + 1}", "Growth"):
        assert not north_star.faithful(more, words), more


@pytest.mark.parametrize(("words", "value", "unit", "by"), [
    ("Grow sales from RM 180,000 to RM 250,000 a month by the end of 2027.", "250000", "MYR", "2027-12-31"), ("Reach 40 storage customers by December 2027", "40", "", "2027-12-31"), ("Cut late deliveries to 2% by 31 March 2027", "2", "%", "2027-03-31"),
    ("Sell S$1.5 million in 2028", "1500000", "SGD", "2028-12-31"), ("Buka 3 cawangan menjelang Jun 2027", "3", "", "2027-06-30"), ("Open 12 shops in Q3 2027", "12", "", "2027-09-30"), ("We will be nice", "", "", ""),
])  # fmt: skip
def test_a_goal_is_read_by_rule(words: str, value: str, unit: str, by: str) -> None:
    n = north_star.number_in(words)
    assert (n.get("value", ""), n.get("unit", ""), north_star.day_in(words)[0]) == (value, unit, by)
    if n:
        assert north_star.faithful(north_star.reading_of(words), [words])


# -- goals: exact words, ids, history ----------------------------------------------------------------------------------------------


def test_exact_words_and_reading_are_two_things_and_never_mixed(star: north_star.NorthStar) -> None:
    said = f"Honestly, I want us to have 40 storage customers by December {YEAR}, no more excuses!"
    write(star, "goal", said)
    [goal] = goals(yes(star))
    assert goal["goal"] == "G1" and goal["text"] == f"40 storage customers, by 31 December {YEAR}"
    [source] = goal["sources"]
    assert source["quote"] == said and source["kind"] == "said" and source["title"] == "You" and source["at"][:10] == star.at()[:10]
    assert star.restate("") == f'G1: "{said}"'


def test_a_replaced_goal_stays_with_its_day_its_reason_and_what_came_instead(star: north_star.NorthStar) -> None:
    write(star, "where", "We want to be the store that people trust.")
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    write(star, "goal", f"Sell RM 250,000 a month by December {YEAR}")
    page = yes(star)
    assert [g["goal"] for g in goals(page)] == ["G1", "G2"] and page["history"] == []
    first = goals(page)[0]
    star.change("company", ME, {"do": "write", "id": first["id"], "words": f"Reach 60 storage customers by December {YEAR}"})
    assert star.page("company", ME)["draft"]["gone"] == [{"goal": "G1", "text": first["text"], "reason": ""}]
    with pytest.raises(PastError, match="why G1"):  # without a reason it does not go
        yes(star)
    page = yes(star, G1="The second room gives us more space")
    assert sorted(g["goal"] for g in goals(page)) == ["G2", "G3"]
    [old] = page["history"]
    assert (old["goal"], old["what"], old["instead"], old["reason"], old["by"]) == ("G1", "replaced", "G3", "The second room gives us more space", "person")
    assert old["at"][:10] == star.at()[:10] and old["line"]["sources"][0]["quote"].startswith("Reach 40")
    # Taken out with nothing in its place it has ended, and an id is never used twice.
    g2 = next(g for g in goals(page) if g["goal"] == "G2")
    star.change("company", ME, {"do": "out", "id": g2["id"], "reason": "We stopped selling"})
    page = yes(star)
    assert page["history"][0]["goal"] == "G2" and page["history"][0]["what"] == "ended"
    write(star, "goal", f"Open 2 rooms by December {YEAR}")
    assert "G4" in [g["goal"] for g in goals(yes(star))]
    # What happened cannot be rubbed out, not even by our own code.
    with pytest.raises(Exception, match="is kept"), star.db() as db:
        db.execute("DELETE FROM goal_log")
    with pytest.raises(Exception, match="is kept"), star.db() as db:
        db.execute("UPDATE goal_log SET reason = 'x'")


def test_the_same_goal_with_another_figure_is_the_same_goal(star: north_star.NorthStar) -> None:
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    [goal] = goals(yes(star))
    star.change("company", ME, {"do": "figure", "id": goal["id"], "figure": ""})
    page = yes(star)
    assert goals(page)[0]["goal"] == "G1" and page["history"] == []


def test_a_goal_needs_a_number_and_a_day_and_there_are_three_at_most(star: north_star.NorthStar) -> None:
    for words, why in ((f"Grow a lot by December {YEAR}", "How much"), ("Reach 40 customers", "By what day"), ("Reach 40 customers by December 2020", "has passed"), ("My password: Tembusu#2026x by 2030", "password")):
        with pytest.raises(PastError, match=why):
            write(star, "goal", words)
    page = write(star, "goal", "Reach 40 customers", by=f"{YEAR}-06-30")  # the day chosen beside the words
    assert page["draft"]["lines"][0]["by"] == f"{YEAR}-06-30" and page["draft"]["lines"][0]["sources"][0]["quote"] == "Reach 40 customers"
    for n in (2, 3):
        write(star, "goal", f"Open {n} shops by December {YEAR}")
    with pytest.raises(PastError, match="Three goals are the most"):
        write(star, "goal", f"Hire 9 people by December {YEAR}")


def test_the_delivery_goal_stands_apart_with_its_day(star: north_star.NorthStar) -> None:
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    write(star, "delivery", f"Finish the power line of the cold room by 30 June {YEAR}")
    yes(star)
    assert star.restate("") == f'Now: "Finish the power line of the cold room by 30 June {YEAR}"'
    assert star.restate("", "G1").startswith('G1: "Reach 40')
    with pytest.raises(PastError, match="room for 1 line"):
        write(star, "delivery", f"Something else by 1 May {YEAR}")


def test_the_day_from_the_record_can_be_what_is_being_finished(star: north_star.NorthStar) -> None:
    due = (star.today() + timedelta(days=30)).isoformat()
    task = company.default_store().create("tasks", {"title": "Power line passes its test", "due_on": due, "milestone": True}, "person")
    [line] = [x for x in star.draft("company", ME)["draft"]["lines"] if x["kind"] == "delivery"]
    assert line["by"] == due and line["sources"][0]["ref"] == f"tasks/{task['id']}" and line["checked"]
    company.default_store().update("tasks", task["id"], {"title": "Something else"}, task["version"], "person")
    assert not star.page("company", ME)["draft"]["lines"][0]["checked"]


# -- versions and undo ------------------------------------------------------------------------------------------------------------------


def test_undo_and_old_versions_come_back_and_nothing_is_lost(star: north_star.NorthStar) -> None:
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    yes(star)
    star.change("company", ME, {"do": "write", "id": "L1", "words": f"Reach 60 storage customers by December {YEAR}"})
    yes(star, G1="More space")
    page = star.back("company", ME)
    assert goals(page)[0]["goal"] == "G1" and goals(page)[0]["number"]["value"] == "40"
    assert [h["goal"] for h in page["history"]] == ["G2"] and "brought back" in page["history"][0]["reason"]
    assert [(v["n"], v["live"]) for v in star.versions("company", ME)] == [(3, True), (2, False), (1, False)]
    page = star.back("company", ME, 2)
    assert goals(page)[0]["goal"] == "G2" and [h["goal"] for h in page["history"]] == ["G1"] and page["versions"] == 4


def test_a_change_made_meanwhile_is_not_written_over(star: north_star.NorthStar) -> None:
    seen = write(star, "how", "We answer within one working day.")["draft"]["seq"]
    write(star, "not", "We do not store medicine.")
    with pytest.raises(PastError, match="meanwhile"):
        star.yes("company", ME, seen)
    with pytest.raises(PastError, match="meanwhile"):
        star.change("company", ME, {"do": "out", "id": "L1", "seq": seen})


# -- who may do what -----------------------------------------------------------------------------------------------------------------------


def test_only_an_owner_changes_the_companys_and_everybody_may_have_their_own(people: Any) -> None:  # noqa: F811
    line = {"kind": "how", "words": "We answer within one working day.", "do": "write"}
    for who in (people.ann, people.ben):
        for path, body in (("draft", {}), ("line", line), ("yes", {"seq": 1}), ("back", {}), ("drop", {})):
            assert who.post(f"/crew/north-star/{path}", json={"whose": "company", **body}).status_code == 403, path
    assert people.owner.post("/crew/north-star/line", json={"whose": "company", **line}).status_code == 200
    assert people.ann.get("/crew/north-star").json()["draft"] is None  # a draft is the owner's
    page = people.owner.post("/crew/north-star/yes", json={"whose": "company", "seq": 1})
    assert page.status_code == 200 and people.vic.get("/crew/north-star").json()["live"]["lines"][0]["text"] == line["words"]
    own = {**line, "kind": "where", "words": "I want to be the best narwhal keeper."}
    assert people.ann.post("/crew/north-star/line", json={"whose": "mine", **own}).status_code == 200
    assert people.ann.post("/crew/north-star/yes", json={"whose": "mine", "seq": 1}).status_code == 200
    for who in (people.owner, people.ben, people.vic):
        assert "narwhal" not in who.get("/crew/north-star?whose=mine").text + who.get("/crew/north-star").text + who.get("/crew/activity").text
    with pytest.raises(PastError):
        north_star.current().yes("company", Person("helper:Netie", "Netie"), 1)


def test_the_companys_page_rests_only_on_what_everybody_may_see(star: north_star.NorthStar) -> None:
    bring([("Private/v.md", b"# Our vision\nWe want to be the store that people trust.\n", "2026-05-01")], "olga", "Olga")
    assert star.draft("company", OLGA)["draft"]["lines"] == []
    assert [x["text"] for x in star.draft("mine", OLGA)["draft"]["lines"]] == ["We want to be the store that people trust."]
    past_work.current().share("Private", True, "olga", "Olga")
    star.draft("company", OLGA)
    yes(star, OLGA)
    assert star.page("company", BEN)["live"]["lines"][0]["checked"]
    past_work.current().share("Private", False, "olga", "Olga")  # taken back: its words go, the line says so
    [line] = star.page("company", BEN)["live"]["lines"]
    assert not line["checked"] and line["sources"][0]["quote"] == "" and "not here for everybody" in line["sources"][0]["title"]


def test_no_tool_reaches_the_page() -> None:
    from CortexOS.crew import company_app, past_routes

    names = set(company_app.TOOL_NAMES) | past_work.TOOL_NAMES
    assert {n for n in names if "star" in n or "share" in n or "north" in n} == {"start_campaign"}  # slides and a mail draft, no goal
    source = Path(past_routes.__file__).read_text(encoding="utf-8")
    writes = re.findall(r"@(?:router|star)\.(?:post|put|delete)\([^\n]*\n    (?:async )?def \w+\(([^\n]*)", source)
    assert len(writes) >= 12 and all("Depends(hand)" in w for w in writes)


# -- what goes to a helper ---------------------------------------------------------------------------------------------------------------------


def test_a_helper_gets_at_most_600_characters_and_the_goal_word_for_word(star: north_star.NorthStar) -> None:
    assert north_star.for_helper() == "" and north_star.with_goal("Do this") == "Do this"
    said = (f"Reach 40 storage customers by December {YEAR}, " + "and every one of them has to be glad that they came to us because we answer fast and keep the cold " * 3)[:295].strip()
    write(star, "where", "We want to be the store " + "that people trust " * 8)
    write(star, "goal", said)
    write(star, "goal", f"Sell RM 250,000 a month by December {YEAR}")
    for n in range(6):
        write(star, "how", f"We answer rule number {n} " + "with many words " * 9)
        write(star, "not", f"We do not do thing {n} " + "with many words " * 9)
    yes(star)
    for goal in ("", "G1", "G2"):
        text = star.for_helper("", goal)
        assert 0 < len(text) <= 600 and star.restate("", goal) in text and text.count("...") == 0
        assert "gives no permission" in text
    assert said in star.for_helper()
    handed = north_star.with_goal("Call the supplier.\nThen write it down.")
    assert handed.startswith(f'G1: "{said}"') and handed.endswith("Then write it down.") and north_star.with_goal(handed) == handed


def test_a_helper_in_a_private_thread_gets_that_persons_page_and_nobody_elses(star: north_star.NorthStar, monkeypatch: pytest.MonkeyPatch) -> None:
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    yes(star)
    write(star, "goal", f"Read 12 narwhal books by December {YEAR}", BEN, "mine")
    yes(star, BEN, "mine")
    for who, own in (("ben", True), ("ann", False), ("", False)):
        monkeypatch.setattr(past_work, "asker", lambda who=who: who)
        assert ("narwhal" in north_star.for_helper()) is own and ("storage customers" in north_star.for_helper()) is not own


# -- once a week ------------------------------------------------------------------------------------------------------------------------------------


@pytest.fixture()
def weekly(tmp_path: Path, made: Any) -> Iterator[Any]:  # noqa: F811
    clock = [datetime(2026, 12, 7, 9, tzinfo=timezone.utc)]
    figures = [json.loads(json.dumps(FIGURES))]
    star = north_star.NorthStar(tmp_path / "w", lambda: figures[0], lambda: clock[0])
    north_star.put(star)
    yield star, clock, figures


def test_the_weekly_look_never_says_on_track_without_a_figure(weekly: Any) -> None:
    star, clock, _figures = weekly
    write(star, "goal", "Hire 9 packers by December 2027")
    write(star, "goal", "Bring sales to RM 250,000 a month by December 2027")
    yes(star)
    clock[0] += timedelta(days=200)
    look = star.week("", now=True)
    a, b = look["goals"]
    assert a["figure"] is None and a["verdict"] == "" and "No figure is tied to this goal" in a["says"] and "track" not in json.dumps(a)
    assert b["figure"]["id"] == "sales_by_month" and b["verdict"] == "behind" and "RM 203,950" in b["says"] and "RM 250,000" in b["says"]
    assert look["current"] == 'G1: "Hire 9 packers by December 2027"' and a["words"] == "Hire 9 packers by December 2027"


def test_on_track_is_said_with_the_figure_beside_it(weekly: Any) -> None:
    star, clock, figures = weekly
    write(star, "goal", "Bring sales to RM 250,000 a month by December 2027")
    yes(star)
    early = star.week("", now=True)["goals"][0]
    assert early["verdict"] == "" and "too early" in early["says"]
    clock[0] = datetime(2027, 5, 5, 9, tzinfo=timezone.utc)
    figures[0]["tiles"][0] |= {"rows": [{"month": "2027-03", "sales_rm": "236000"}, {"month": "2027-04", "sales_rm": "239000"}], "as_of": "2027-05-04"}
    [goal] = star.week("", now=True)["goals"]
    assert goal["verdict"] == "on track" and "RM 239,000 in April 2027" in goal["says"] and goal["moved"][0]["text"] == "Sales by month: RM 239,000 in April 2027, from RM 236,000 in March 2027"
    figures[0]["tiles"][0]["status"] = "misfit"  # the figure is gone: so is the word
    [goal] = star.week("", now=True)["goals"]
    assert goal["verdict"] == "" and goal["figure"] is None


def test_what_moved_what_did_not_and_one_thing_to_do_come_from_the_record(weekly: Any) -> None:
    star, clock, _figures = weekly
    clock[0] = datetime.now(timezone.utc)
    book, today = company.default_store(), star.today()
    write(star, "goal", f"Reach 40 storage customers by December {YEAR}")
    yes(star)
    book.create("tasks", {"title": "Call storage customers of last year", "due_on": (today - timedelta(days=6)).isoformat()}, "person")
    done = book.create("tasks", {"title": "Price list for storage customers"}, "person")
    book.update("tasks", done["id"], {"status": "done"}, done["version"], "person")
    other = book.create("tasks", {"title": "Paint the gate"}, "person")
    [goal] = star.week("", now=True)["goals"]
    assert [m["text"] for m in goal["moved"]] == ["Price list for storage customers is done"]
    assert "was due on" in goal["still"][0]["text"] and goal["next"] == 'Finish "Call storage customers of last year" or give it a new day.'
    # Netie only proposes which goal a task serves; the person's word holds.
    rows = {w["id"]: w["serves"] for w in star.work("")}
    assert rows[other["id"]] is None and [r["state"] for r in rows.values() if r] == ["proposed"]
    star.set_serves("company", ME, "task", other["id"], "G1")
    assert {w["id"]: w["serves"] for w in star.work("")}[other["id"]] == {"goal": "G1", "state": "set", "by": "person"}
    with pytest.raises(PastError):
        star.set_serves("company", ME, "task", other["id"], "G9")


def test_the_look_is_made_once_a_week_by_itself(weekly: Any) -> None:
    star, clock, _figures = weekly
    north_star.tick()
    assert star.page("company", ME)["week"] is None  # no goal, nothing to look at
    write(star, "goal", "Hire 9 packers by December 2027")
    yes(star)
    for _ in range(3):
        north_star.tick()
        clock[0] += timedelta(hours=5)
    with star.db() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM weeks").fetchone()["n"] == 1
    clock[0] += timedelta(days=7)
    north_star.tick()
    with star.db() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM weeks").fetchone()["n"] == 2


def test_route_names_and_documents(http: TestClient) -> None:  # noqa: F811
    from CortexOS.crew import past_routes

    for name in ("past_routes.py", "past_work.py", "past_read.py", "past_archive.py", "north_star.py"):
        assert (Path(past_routes.__file__).with_name(name)).read_text(encoding="utf-8").isascii(), name
    paths = [p for p in http.app.openapi()["paths"] if p.startswith(("/crew/past", "/crew/north-star"))]  # type: ignore[attr-defined]
    assert len(paths) >= 20 and not [p for p in paths if "plan" in p or "workflows" in p]
