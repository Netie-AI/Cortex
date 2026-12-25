"""Better words for a film's first text: a sentence of the model stands only when the slides say all of it."""

from __future__ import annotations

import json
from typing import Any

import pytest

from CortexOS.crew import film_words, film_write
from tests.test_crew_film import world  # noqa: F401 - a fixture

DECK = {
    "meta": {"title": "We finished 383 pieces of work in the last 4 weeks"},
    "slides": [
        {"title": "383 pieces of work, week by week", "blocks": [
            {"type": "kpis", "items": [{"label": "Last 4 weeks", "value": "383"}, {"label": "Week of 14 December 2026", "value": "25"}]},
            {"type": "chart", "chart": "bar", "title": "Finished work, each week", "categories": ["30 Nov", "7 Dec", "14 Dec"], "series": [{"values": [110, 239, 25]}]}]},
        {"title": "Three customers owe us RM 8,400", "blocks": []},
    ],
}  # fmt: skip


def scenes() -> list[dict[str, Any]]:
    return film_words.draft("number", DECK, [0], [], "Netie")


def answer(*lines: Any) -> Any:
    return lambda system, user, most: "Sure:\n" + json.dumps({"lines": list(lines)})


def test_sentences_that_hold_take_the_place_of_the_dry_ones() -> None:
    made = scenes()
    dry = [s["line"] for s in made]
    assert dry[0] == "Last 4 weeks: 383."
    assert film_write.better(made, DECK, "number", answer("We finished 383 pieces of work in the last 4 weeks.", "In the week of 14 December it was 25.", "See our finished work")) == 3
    assert [s["line"] for s in made] == ["We finished 383 pieces of work in the last 4 weeks.", "In the week of 14 December it was 25.", "See our finished work."]


@pytest.mark.parametrize(
    "line",
    [
        "We finished 384 pieces of work in the last 4 weeks.", "We won 383 customers in the last 4 weeks.", "383 happy people trust us.", "Our best week ever: 239 pieces of work.", "383 pieces of work, faster than before.",
        "Over 383 pieces of work in 4 weeks.", "Work doubled to 239 in one week.", "The team got 239 pieces done because we hired.", "We guarantee 383 pieces of work.", "383 pieces of work, thanks to artificial intelligence.",
        "Three customers owe us RM 8,400.", "Write to aina.tan@gmail.com now.", "See https://netie.example for more.", "383 pieces of work!", "383 pieces \u2014 of work.", "Almost 383 pieces of work.", "", None, 383, ["383 pieces of work"],
        "In the last 4 weeks we finished 383 pieces of work and then we went on and on and on and on and on and on and on.",
    ],
)  # fmt: skip
def test_a_sentence_that_says_more_than_its_slides_is_not_taken(line: Any) -> None:
    made = scenes()
    dry = made[0]["line"]
    film_write.better(made, DECK, "number", answer(line, "", ""))
    assert made[0]["line"] == dry


@pytest.mark.parametrize("line", ["What do your customers ask you most often about your work?", "Pick one question your customer asks and answer it with one figure.", "Say the answer first.", "Our lawyers are friendly."])
def test_our_own_note_is_not_said_to_the_viewer(line: str) -> None:
    made = film_words.draft("question", DECK, [0], [], "Netie")
    film_write.better(made, DECK, "question", answer(line, "", line))
    assert made[0]["line"] == "" and made[-1]["line"] == ""
    film_write.better(made, DECK, "question", answer("How much work did we finish in the last weeks?", "", ""))
    assert made[0]["line"] == "How much work did we finish in the last weeks?"


def test_a_scene_with_a_figure_keeps_one_and_no_sentence_comes_twice() -> None:
    made = scenes()
    film_write.better(made, DECK, "number", answer("A look at our work.", "383 pieces of work in 4 weeks.", "383 pieces of work in 4 weeks."))
    assert made[0]["line"] == "Last 4 weeks: 383." and [s["line"] for s in made].count("383 pieces of work in 4 weeks.") == 1


@pytest.mark.parametrize("bad", ["", "no", "{", '{"lines": "a"}', '{"lines": ["only one"]}', '{"other": []}', RuntimeError("away")])
def test_without_a_usable_answer_the_plain_text_stands(bad: Any) -> None:
    def model(system: str, user: str, most: int) -> str:
        if isinstance(bad, Exception):
            raise bad
        return str(bad)

    made, dry = scenes(), scenes()
    assert film_write.better(made, DECK, "number", model) == 0 and made == dry
    assert film_write.better(made, None, "number", model) == 0 and film_write.better(made, DECK, "number", None) == 0


def test_the_model_sees_only_the_slides_of_this_film() -> None:
    saw: list[str] = []
    film_write.better(scenes(), DECK, "number", lambda system, user, most: saw.append(user) or "{}")
    assert "383" in saw[0] and "8,400" not in saw[0] and "owe" not in saw[0]


def test_the_page_is_told_how_many_sentences_are_not_our_own(world: Any) -> None:  # noqa: F811
    spec = world.service.spec(world.sales["id"])
    plain = world.films.view(world.films.new({"deck": world.sales["id"], "story": "number"}, "person", ""), "")
    title = spec["meta"]["title"]
    lines = [s["line"] for s in plain["scene"]]
    made = world.films.view(world.films.new({"deck": world.sales["id"], "story": "number"}, "person", "", model=answer(*[title if i == len(lines) - 1 else x for i, x in enumerate(lines)])), "")
    assert plain["better"] == 0 and made["better"] == 1 and made["can_make"]
    # Lines that a helper or a person gives are not written over.
    own = world.films.view(world.films.new({"deck": world.sales["id"], "lines": ["Mine."]}, "person", "", model=answer(*["Not mine."] * 9)), "")
    assert own["scene"][0]["line"] == "Mine." and own["better"] == 0
