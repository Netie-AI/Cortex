"""The parts of round eight together, in the whole app: a machine is a link like any other thing."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.crew_joined import Joined


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    mp = pytest.MonkeyPatch()
    joined = Joined(tmp_path_factory.mktemp("eight"), mp)
    assert joined.owner.post("/crew/machines/try").status_code == 201
    yield joined
    joined.close()
    mp.undo()


def _page(app: Joined, text: str) -> dict:
    got = app.owner.post("/crew/links/page", json={"refs": [], "texts": [{"t": text}]})
    assert got.status_code == 200, got.text
    return got.json()


def test_a_machine_that_a_text_names_by_its_address_is_a_live_link(app: Joined) -> None:
    got = _page(app, "Look at #/machines/press-2 before noon.")
    face = got["faces"]["machines/press-2"]
    assert (face["name"], face["state"], face["tone"], face["go"]) == ("Press 2", "stopped", "late", "machines/press-2")
    about = app.owner.get("/crew/links/about", params={"ref": "machines/press-2"}).json()
    assert "Press 2 stopped" in about["facts"][0]["text"] and about["facts"][0]["label"] == "Made up"


def test_a_machine_that_is_not_there_says_nothing_about_itself(app: Joined) -> None:
    face = _page(app, "#/machines/press-99")["faces"]["machines/press-99"]
    assert face == {"hidden": True, "name": "something you cannot open"}
