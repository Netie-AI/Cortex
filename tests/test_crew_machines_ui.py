"""The page Machines in a real browser, inside the whole app. Skipped without Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import machines
from tests.crew_joined import Joined
from tests.crew_machines_dev import many
from tests.crew_machines_fake import Plant

SIZES = [(1366, 650), (390, 844), (1920, 1080)]


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome")
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox", "--no-proxy-server"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


class Window:
    def __init__(self, app: Joined, browser: Any) -> None:
        self.app, self.wrong = app, []
        self.window = browser.new_context(viewport={"width": 1366, "height": 650}, timezone_id="Asia/Kuala_Lumpur")
        app.clients.append(self.window)
        self.page = self.window.new_page()
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))

    def go(self, to: str, wait: str = ".mc-said") -> Any:
        machines.current().forget()
        self.page.goto(f"{self.app.base}/app#/{to}")
        self.page.reload()
        self.page.wait_for_selector(wait)
        return self.page


@pytest.fixture
def seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any) -> Iterator[Window]:
    app = Joined(tmp_path, monkeypatch, people=False)
    app.plant = Plant()  # type: ignore[attr-defined]
    app.dms.plant = app.plant.answer  # type: ignore[attr-defined]
    made = Window(app, browser)
    yield made
    assert made.wrong == []
    app.close()
    machines._CURRENT = None


def test_first_what_stands_still_and_then_the_readings(seen: Window) -> None:
    page = seen.go("machines")
    assert page.inner_text(".mc-said").startswith("Press 2 stopped 40 minutes ago.")
    assert page.locator(".mc-tile").count() == 6 and page.locator('.mc-tile[data-machine="press-2"]').get_attribute("data-tone") == "bad"
    assert "Nothing here can start, stop or set one" in page.inner_text(".mc-foot")
    page.click('.mc-tile[data-machine="press-2"]')
    page.wait_for_selector(".mc-chart svg")
    text = page.inner_text("#page")
    assert text.index("The machine says: Guard open") < text.index("The last 24 hours") < text.index("Oil temperature") < text.index("Stops")
    page.click("text=How it is read")
    assert "Modbus 192.168.1.10:502, unit 2, holding 10" in page.inner_text(".mc-tech")
    page.focus(".mc-chart svg")
    page.keyboard.press("ArrowLeft")
    assert "\u00b0C" in page.inner_text(".mc-chart .tip")


def test_nothing_on_the_page_goes_to_a_machine(seen: Window) -> None:
    page = seen.go("machines/press-2", ".mc-chart svg")
    asked: list[tuple[str, str]] = []
    page.on("request", lambda r: asked.append((r.method, r.url)))
    said = [b.inner_text().strip() for b in page.locator("#page button").all()]
    assert set(said) == {"Make a task", "When it stops", "Change", "Add what waits"}
    page.wait_for_timeout(1500)
    assert all(m == "GET" for m, _ in asked)


def test_a_page_that_hears_nothing_stops_looking_alive(seen: Window) -> None:
    """The server hangs or the laptop slept: the ages go on, and what was running is drawn hollow by itself."""
    page = seen.go("machines")
    assert page.locator('.mc-tile[data-machine="press-1"]').get_attribute("data-tone") == "good"
    page.route("**/crew/machines", lambda route: route.abort())
    page.evaluate("const real = performance.now.bind(performance); performance.now = () => real() + 70000")
    page.wait_for_timeout(1300)
    tile = page.locator('.mc-tile[data-machine="press-1"]')
    assert tile.get_attribute("data-tone") == "old" and tile.get_attribute("data-state") == "quiet" and "No news" in tile.inner_text()
    assert page.locator(".mc-gone").is_visible() and "no answer for" in page.inner_text(".mc-gone")
    assert page.locator('.mc-tile[data-tone="good"], .mc-tile[data-tone="bad"]').count() == 0


def test_a_dead_line_is_said_once_and_everything_is_hollow(seen: Window) -> None:
    seen.app.plant.older(timedelta(minutes=22))  # type: ignore[attr-defined]
    page = seen.go("machines")
    assert page.inner_text(".mc-said") == "Nobody knows how the machines stand now."
    assert page.locator('.mc-tile[data-tone="old"]').count() == 6
    page = seen.go("machines/press-1", ".mc-chart .dot--old")
    assert page.locator('.mc-band i[data-s="unknown"]').count() >= 1 and page.locator(".dot--old").count() == 2


def test_the_made_up_ones_come_with_one_press_and_go_with_one(seen: Window) -> None:
    seen.app.plant.none = True  # type: ignore[attr-defined]
    page = seen.go("machines", ".mc-hello")
    page.click("text=Look at made-up machines")
    page.wait_for_selector(".mc-made")
    assert "These machines are made up." in page.inner_text(".mc-made") and "Order 118 for Harbour Fittings (made up) is due tomorrow" in page.inner_text("#page")
    page.click('.mc-tile[data-machine="press-2"]')
    page.wait_for_selector(".mc-chart svg")
    assert page.locator(".mc-made").count() == 1 and page.locator("text=When it stops").count() == 0
    page.click("text=Take them away")
    page.wait_for_selector(".mc-hello")


def test_a_hostile_name_draws_nothing(seen: Window) -> None:
    bad = '"><img src=x onerror="window.hit=1"><script>window.hit=1</script>' + "W" * 200
    seen.app.plant.change = lambda view, rows: [{**r, **{k: bad for k in ("machine", "line", "area", "stop_reason", "label", "unit", "source") if k in r}} for r in rows]  # type: ignore[attr-defined]
    for to, wait in (("machines", ".mc-said"), ("machines/press-2", ".mc-chart svg")):
        page = seen.go(to, wait)
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(150)
            assert page.evaluate("document.querySelector('#page').scrollWidth - document.querySelector('#page').clientWidth") <= 0, (to, width)
        assert page.evaluate("window.hit") is None and page.locator("#page img").count() == 0


def test_five_hundred_machines_stay_quick_and_can_be_found(seen: Window) -> None:
    many(seen.app.plant, 500)  # type: ignore[attr-defined]
    page = seen.go("machines")
    assert page.locator(".mc-tile").count() == 500 and page.locator(".mc-need > li").count() == 7
    took = page.evaluate("() => { const f = document.querySelector('#mcFind'), t = performance.now(); f.value = 'Press 1 7'; f.dispatchEvent(new Event('input')); return performance.now() - t; }")
    assert took < 400
    assert 1 <= page.locator(".mc-tile").count() < 20
    page.fill("#mcFind", "no such thing")
    assert "Nothing here is called no such thing." in page.inner_text("#page")


def test_the_box_for_a_stop_keeps_one_automation_that_is_on(seen: Window) -> None:
    page = seen.go("machines/press-2", ".mc-chart svg")
    page.click("text=When it stops")
    page.fill('[aria-label="Minutes"]', "20")
    page.click("text=Turn it on")
    page.wait_for_selector("#said:not([hidden])")
    [kept] = seen.app.owner.get("/crew/when").json()["whens"]
    assert kept["on"] and kept["machine"] == "press-2" and kept["sentence"].startswith("When Press 2 stops for 20 minutes, tell you:")
    page.goto(f"{seen.app.base}/app#/tables/when/{kept['id']}")
    page.wait_for_selector('[aria-label="Machine"]')
    assert page.input_value('[aria-label="Minutes"]') == "20" and page.input_value('[aria-label="Machine"]') == "press-2"


def test_what_a_person_says_about_it_shows_at_once(seen: Window) -> None:
    page = seen.go("machines/press-2", ".mc-chart svg")
    page.click('#page button:has-text("Change")')
    page.fill("input[name=cost]", "1200")
    page.select_option("select[name=currency]", "MYR")
    page.click('dialog button:has-text("Save")')
    page.wait_for_selector("text=About RM 80")
    assert "RM\u00a01,200" in page.inner_text(".mc-cols aside")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_nothing_is_too_small_or_runs_out_of_the_page(seen: Window, scheme: str) -> None:
    seen.page.emulate_media(color_scheme=scheme)
    for to, wait in (("machines", ".mc-said"), ("machines/press-2", ".mc-chart svg")):
        page = seen.go(to, wait)
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(200)
            small = page.evaluate("[...document.querySelectorAll('#page *')].filter((e) => e.childNodes.length && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && e.getClientRects().length && parseFloat(getComputedStyle(e).fontSize) < 12).map((e) => e.className + ':' + e.textContent.slice(0, 20))")
            assert small == [], (to, width)
            assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0


@pytest.mark.parametrize("size", SIZES)
def test_a_new_sensor_from_its_part_number(seen: Window, size: tuple[int, int]) -> None:
    page = seen.go("machines")
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.click("text=Add a sensor")
    page.fill("[name=part]", "XJ-900")
    page.fill("[name=name]", "Cold room 1")
    page.fill("[name=address]", "192.168.1.50")
    page.click("text=Show me how")
    page.wait_for_selector("#coBox .err:not(:empty)")
    assert "no wiring here for XJ-900" in page.inner_text("#coBox .err")
    page.fill("[name=part]", "dht-22")
    page.click("text=Show me how")
    page.wait_for_selector(".mc-kit")
    text = page.inner_text(".mc-kit")
    assert "10 kOhm" in text and "Save netie_cold_room_1.ino" in text and "cold-room-1,Cold room 1,sensor,temperature" in text
    with page.expect_download() as got:
        page.click("text=Save netie_cold_room_1.ino")
    assert "DHT dht(4, DHT22);" in Path(got.value.path()).read_text()
    assert page.evaluate("document.querySelector('dialog[open]').scrollWidth <= innerWidth && document.documentElement.scrollWidth <= innerWidth")
