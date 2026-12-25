"""The made-up factory: one press fills the machines, the warehouse and the billing check with one company, and the walk
through it says what those three then work out."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.crew_joined import Joined

WALK = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui" / "co-demo.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Any:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("factory"), patch)
    made.dms.plant = None  # this company has no machines of its own
    try:
        yield made
    finally:
        made.close()
        patch.undo()


def get(client: Any, path: str) -> Any:
    got = client.get(path)
    assert got.status_code == 200, (path, got.text)
    return got.json()


def test_one_press_is_one_factory_and_the_walk_says_what_it_shows(app: Joined) -> None:
    owner = app.owner
    assert get(owner, "/crew/factory")["open"] is False
    started = owner.post("/crew/factory", json={})
    assert started.status_code == 201, started.text
    assert started.json()["open"] and started.json()["until"]

    press = next(m for m in get(owner, "/crew/machines")["machines"] if m["id"] == "press-2")
    assert press["state"] == "stopped" and press["reason"] == "Guard open"
    assert "Order 118 for Harbour Fittings" in press["waits"][0]["said"]

    shelves = get(owner, "/crew/stock")
    assert shelves["made_up"] and shelves["name"] == "Tanjung Rubber Parts (made up)"
    order = next(o for o in shelves["orders"] if o["n"] == 118)
    items = shelves["items"]
    mount = next(line for line in order["lines"] if items[line["item"]]["code"] == "MNT-E22")
    assert order["party"] == "Harbour Fittings (made up)" and mount["qty"] == 1200 and mount["short"] == 800

    compound = next(i for i in items.values() if i["code"] == "RUB-NR60")
    in_two = (date.fromisoformat(shelves["today"]) + timedelta(days=2)).isoformat()
    assert (compound["there"], compound["coming"], compound["runs"]["on"]) == (160, 600, in_two)
    lorry = date.fromisoformat(next(o for o in shelves["orders"] if o["way"] == "in")["due"])
    assert lorry - date.fromisoformat(in_two) == timedelta(days=2)  # it comes two days after the last of it is used

    bills = get(owner, "/crew/billing")
    result = bills["result"]
    assert bills["made_up"] and result["side"] == "pay"
    assert [(f["check"], f["money"]) for f in result["findings"]] == [(13, "352.80")]  # one bill, one thing wrong with it
    assert "36 day guard-hours" in result["findings"][0]["text"]

    # what the walk tells a person to look for is what the pages above show
    for said in ("order 118 for Harbour Fittings", "Order 118", "1,200 engine mounts", "800 of them", "160 kg", "600 kg", "in 2 days", "RM 352.80", "36 guard-hours", "guard open"):
        assert said.lower() in WALK.lower(), said


def test_start_again_and_take_away(app: Joined) -> None:
    owner = app.owner
    for _ in range(2):
        assert owner.post("/crew/factory", json={}).status_code == 201
    assert len(get(owner, "/crew/billing")["result"]["findings"]) == 1
    gone = owner.delete("/crew/factory")
    assert gone.status_code == 200 and gone.json()["open"] is False
    assert get(owner, "/crew/machines")["made_up"] is False
    assert get(owner, "/crew/stock")["made_up"] is False
    assert get(owner, "/crew/billing")["files"] == []


def test_somebody_who_only_reads_cannot_start_it(app: Joined) -> None:
    assert app.vic.post("/crew/factory", json={}).status_code == 403
    assert get(app.owner, "/crew/factory")["open"] is False


def test_it_is_not_offered_beside_bills_of_your_own(app: Joined) -> None:
    from CortexOS.crew import billing_sample

    name, data = billing_sample.make_factory()["files"][0]
    added = app.owner.post(f"/crew/billing/files?name={name}", content=data, headers={"content-type": "application/octet-stream"})
    assert added.status_code == 201, added.text
    refused = app.owner.post("/crew/factory", json={})
    assert refused.status_code == 409 and "bills of your own" in refused.text
    assert get(app.owner, "/crew/stock")["made_up"] is False and get(app.owner, "/crew/machines")["made_up"] is False  # nothing was half started
    assert get(app.owner, "/crew/factory")["own"] == ["bills"]
    app.owner.delete("/crew/billing")


def test_a_bill_of_your_own_does_not_leave_the_made_up_part_stuck(app: Joined) -> None:
    from CortexOS.crew import billing_sample

    assert app.owner.post("/crew/factory", json={}).status_code == 201
    name, data = billing_sample.make_factory()["files"][0]
    assert app.owner.post(f"/crew/billing/files?name={name}", content=data, headers={"content-type": "application/octet-stream"}).status_code == 201
    now = get(app.owner, "/crew/factory")
    assert now["own"] == ["bills"] and "machines" in now["left"] and "the warehouse" in now["left"]
    after = app.owner.delete("/crew/factory").json()
    assert after["left"] == [] and get(app.owner, "/crew/machines")["made_up"] is False and get(app.owner, "/crew/stock")["made_up"] is False
    assert [f["name"] for f in get(app.owner, "/crew/billing")["files"]] == [name]  # yours is still there
    app.owner.delete("/crew/billing")


def test_an_item_of_your_own_is_a_warehouse_of_your_own(app: Joined) -> None:
    from CortexOS.crew import stock

    with stock.current().change():
        item = stock.current()._insert_item({"name": "Our own bolt", "code": "OB-1", "unit": "pcs"})
    assert app.owner.post("/crew/factory", json={}).status_code == 409
    with stock.current().change() as db:
        db.execute("DELETE FROM items WHERE id = ?", (item,))


def test_a_member_may_open_and_start_it(app: Joined) -> None:
    assert get(app.ben, "/crew/factory")["can_change"] is True
    assert app.ben.post("/crew/factory", json={}).status_code == 201
    assert app.ben.delete("/crew/factory").json()["left"] == []


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 850)])
def test_the_walk_in_a_browser(app: Joined, width: int, height: int) -> None:
    sync_api = pytest.importorskip("playwright.sync_api")
    assert app.owner.delete("/crew/factory").status_code == 200
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": width, "height": height}, has_touch=width == 390, is_mobile=width == 390)
            context.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in app.owner.cookies.jar])
            page, errors = context.new_page(), []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{app.base}/app#/demo")
            page.get_by_role("button", name="Start the made-up factory").click()
            page.get_by_role("button", name="Take it away").first.wait_for()
            assert "Nothing in it is real" in page.inner_text("#page")
            links = page.locator(".demo a.btn").evaluate_all("a => a.map(x => x.getAttribute('href'))")
            shows = {"#/machines/press-2": "Guard open", "#/stock/orders": "800 short", "#/stock/items": "Rubber compound NR 60", "#/billing": "RM 352.80"}
            assert links == list(shows)
            for href, words in shows.items():
                page.goto(f"{app.base}/app{href}")
                page.locator("#page").get_by_text(words).first.wait_for()
                assert page.evaluate("() => document.documentElement.scrollWidth") <= width, href
            page.goto(f"{app.base}/app#/demo")
            page.get_by_role("link", name="Show it").nth(2).click()
            page.get_by_text("Rubber compound NR 60").first.wait_for()
            page.go_back()
            page.locator('[data-step="3"]').wait_for()
            page.wait_for_timeout(300)
            top = page.locator('[data-step="3"]').bounding_box()
            assert top and 0 <= top["y"] < height  # back on the step that was shown, not at the top of the walk
            page.get_by_role("button", name="Take it away").click()
            page.get_by_role("button", name="Start the made-up factory").wait_for()
            assert errors == []
        finally:
            browser.close()
