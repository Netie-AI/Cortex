"""The page Factory demo in a real browser, inside the whole app. Skipped without Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import machines, stock
from tests.crew_joined import Joined
from tests.test_crew_machines_ui import browser  # noqa: F401 - the fixture

SIZES = [(1366, 650), (390, 844)]


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch, people=False)
    yield made
    made.close()
    machines._CURRENT = None
    stock._CURRENT = None


def opened(app: Joined, browser: Any, size: tuple[int, int]) -> tuple[Any, list[str]]:  # noqa: F811
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id="Asia/Kuala_Lumpur")
    app.clients.append(context)
    page, wrong = context.new_page(), []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.goto(f"{app.base}/app#/demo")
    page.wait_for_selector(".demo")
    return page, wrong


@pytest.mark.parametrize("size", SIZES)
def test_one_press_sets_up_the_factory_and_the_script_reads_its_figures(app: Joined, browser: Any, size: tuple[int, int]) -> None:  # noqa: F811
    page, wrong = opened(app, browser, size)
    assert "Everything in this demo is made up." in page.inner_text(".mc-made") and page.locator(".demo__step").count() == 5
    page.click("text=Set up the made-up factory")
    page.wait_for_selector("text=Open Billing check")
    text = page.inner_text("#page")
    assert "Press 2 stopped 40 minutes ago." in text and "at RM 1,200 an hour" in text
    assert "Order 118 wants 600 of Wall bracket 250 mm. The shelf is 220 short." in text
    assert app.owner.get("/crew/billing").json()["result"]["headline"] in text
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.click("text=Open the orders")
    page.wait_for_selector("text=Harbour Fittings")
    page.goto(f"{app.base}/app#/demo")
    page.click("text=Take it away")
    page.wait_for_selector("text=Set up the made-up factory")
    assert app.owner.get("/crew/machines").json()["state"] == "none"
    assert not app.owner.get("/crew/stock").json()["made_up"] and not app.owner.get("/crew/billing").json()["made_up"]
    assert wrong == []


def test_what_you_added_yourself_is_neither_set_up_over_nor_taken_away(app: Joined, browser: Any) -> None:  # noqa: F811
    assert app.owner.post("/crew/stock/places", json={"aisle": "Z", "bays": 1, "levels": 1, "spots": 1}).status_code == 201
    mine = b"Date,Worker Name,Site,Position,Normal Hours\n1/11/2026,A Person,My Site,Security Guard,8\n"
    added = app.owner.post("/crew/billing/files?name=attendance.csv", content=mine)
    assert added.status_code == 201, added.text
    before = app.owner.get("/crew/stock").json()["places"], app.owner.get("/crew/billing").json()["files"]
    page, wrong = opened(app, browser, SIZES[0])
    page.click("text=Set up the made-up factory")
    page.wait_for_selector("text=Open Press 2")
    text = page.inner_text("#page")
    assert "You have a warehouse of your own here" in text and "You have bills of your own here" in text
    page.click("text=Take it away")
    page.wait_for_selector("text=Set up the made-up factory")
    assert (app.owner.get("/crew/stock").json()["places"], app.owner.get("/crew/billing").json()["files"]) == before
    assert wrong == []
