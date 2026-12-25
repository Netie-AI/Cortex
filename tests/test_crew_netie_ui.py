"""The joined app in a real browser (playwright), on the real server and an invented company. Skipped where there is no Chromium."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from CortexOS.crew import company, company_app
from tests.crew_netie_fake import World
from tests.test_crew_plan_ui import _until, browser  # noqa: F401 - the same browser fixture

pytest_plugins = ["tests.test_crew.conftest"]


@pytest.fixture()
def live(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[World, str]]:
    for name in ("CREW_DMS_SPACE", "CREW_DMS_URL", "CREW_DECK_URL", "CREW_ROUTINES", "CREW_MANY_COMPANIES"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("CREW_SIGNIN", "0")
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    w = World(tmp_path / "c")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    w.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False)
    yield w, f"http://127.0.0.1:{port}/app"
    server.should_exit = True
    thread.join(8)
    w.http.close()
    w.close()


def _page(browser: Any, address: str, wide: int = 1100) -> tuple[Any, list[str]]:  # noqa: F811
    page = browser.new_context(viewport={"width": wide, "height": 844}).new_page()
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.goto(address)
    return page, wrong


def test_today_says_how_many_there_are_and_a_missing_figure_is_called_missing(browser: Any, live: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    w, app = live
    for n in range(230):
        company.default_store().create("tasks", {"title": f"Late {n}", "due_on": "2026-12-01"}, "person")
    view = w.dms.view()
    next(t for t in view["tiles"] if t["id"] == "sales_by_month")["rows"][-1]["sales"] = None
    monkeypatch.setattr(w.dms, "view", lambda: view)
    company_app._views.kept.clear()
    page, wrong = _page(browser, app + "#/today")
    page.wait_for_selector(".q__b")
    assert "230 to review" in page.locator(".brief").inner_text() and page.locator(".q__b").count() == 200
    assert "The first 200 of 230 late. See all" in page.locator(".q__cut").inner_text()
    _until(page, "document.querySelector('#railToday').textContent === '99+' && document.querySelector('#railToday').getAttribute('aria-label') === '230 need you'")
    page.wait_for_selector(".fig__v")
    _until(page, "document.querySelector('.figs').innerText.includes('Missing')")
    figures = page.locator(".figs").inner_text()
    assert "None" not in figures and "The last one we have is" in figures and wrong == []
    page.evaluate("location.hash = '#/numbers'")
    _until(page, "document.querySelector('#page').innerText.includes('Sales by month')")
    assert "None" not in page.locator("#page").inner_text()


def test_ctrl_j_goes_into_the_dock_and_escape_shuts_it(browser: Any, live: Any) -> None:  # noqa: F811
    w, app = live
    for n in range(3):
        company.default_store().create("tasks", {"title": f"Late {n}", "due_on": "2026-12-01"}, "person")
    assert w.turn("2026-12-14", "10:00")["state"] == "ready", "a card in the dock holds a field of its own, which is hidden"
    page, wrong = _page(browser, app + "#/tasks")
    page.wait_for_selector("[data-row]")
    for _ in range(2):  # the second time the card is there already
        page.keyboard.press("Control+j")
        _until(page, "Look.dock.isOpen")
        assert page.evaluate("document.getElementById('dock').contains(document.activeElement) && document.activeElement.tagName") == "TEXTAREA"
        page.wait_for_selector("#dock .nt-draft, #dock [id^=card-]", state="attached")
        page.keyboard.press("Escape")
        _until(page, "!Look.dock.isOpen")
    page.keyboard.press("Control+j")
    _until(page, "Look.dock.isOpen")
    page.evaluate("document.activeElement.blur()")  # a redraw can take the keyboard out of it
    page.keyboard.press("Escape")
    _until(page, "!Look.dock.isOpen")
    assert wrong == []


def test_a_long_project_name_fits_a_phone(browser: Any, live: Any) -> None:  # noqa: F811
    _w, app = live
    name = "Cold store in bay 3 and the new loading dock at Klang warehouse"
    job = company.default_store().create("projects", {"title": name}, "person")["id"]
    company.default_store().create("tasks", {"title": "One", "days": 2, "project_id": job}, "person")
    page, wrong = _page(browser, f"{app}#/plan?project={job}", 390)
    page.wait_for_selector(".pl-p li")
    assert len(name) == 63 and page.evaluate("document.documentElement.scrollWidth") <= 390
    box = page.locator(".pl-project").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and wrong == []
