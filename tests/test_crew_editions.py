"""An edition is a property of a workspace: a new one takes CREW_EDITION, an old one stays business, pins are a person's own."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.crew_joined import Joined


@pytest.fixture
def start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    made: list[Joined] = []

    def open_(edition: str | None, folder: str = "data") -> Joined:
        if edition is None:
            monkeypatch.delenv("CREW_EDITION", raising=False)
        else:
            monkeypatch.setenv("CREW_EDITION", edition)
        (tmp_path / folder).mkdir(exist_ok=True)
        made.append(Joined(tmp_path / folder, monkeypatch))
        return made[-1]

    yield open_
    for app in made:
        app.close()


def said(client: Any) -> dict[str, Any]:
    return client.get("/crew/company/workspace").json()


def test_a_new_workspace_takes_the_edition_of_the_install(start: Any) -> None:
    app = start("personal")
    assert said(app.owner)["edition"] == "personal"
    assert app.owner.put("/crew/company/workspace", json={"edition": "business"}).status_code == 200
    assert said(app.owner)["edition"] == "business"
    assert app.owner.put("/crew/company/workspace", json={"edition": "family"}).status_code == 422


def test_a_workspace_that_was_there_before_stays_business(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import edition

    folder = tmp_path / "old"
    edition.born(folder, False)
    monkeypatch.setenv("CREW_EDITION", "personal")
    edition.born(folder, False)
    assert not (folder / "workspace.json").exists()
    edition.born(folder, True)
    assert (folder / "workspace.json").exists()


def test_only_the_owner_changes_the_edition_and_pins_are_a_persons_own(start: Any) -> None:
    app = start(None)
    assert said(app.ben)["edition"] == "business"
    assert app.ben.put("/crew/company/workspace", json={"edition": "personal"}).status_code == 403
    assert app.ben.put("/crew/company/pins", json={"pins": ["stock", "stock", "../x"]}).json() == {"pins": ["stock"]}
    assert said(app.ben)["pins"] == ["stock"] and said(app.owner)["pins"] is None


def test_a_copy_in_use_is_not_asked_what_it_is_for(start: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live on 25 Dec 2026: a workspace with 47 files was asked "for yourself or for a company?"."""
    from CortexOS.crew import edition

    app = start(None)
    monkeypatch.setattr(edition.company.live, "find", lambda *_a, **_k: {"items": []})
    monkeypatch.setattr(edition.outputs, "current", lambda: type("Out", (), {"files": staticmethod(lambda *_a: [])})())
    assert said(app.owner)["ask"] is True
    monkeypatch.setattr(edition.outputs, "current", lambda: type("Out", (), {"files": staticmethod(lambda *_a: [{"id": "f1"}])})())
    assert said(app.owner)["ask"] is False
