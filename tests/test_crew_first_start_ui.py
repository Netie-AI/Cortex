"""The first question of a new Netie. In a file of its own: it starts a second Netie, and the stores of a process are those of the
one that was started last, so tests after it in the same file would write into the wrong one."""

from __future__ import annotations

from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.test_crew_editions_ui import browser  # noqa: F401 - the same browser


def test_first_start_asks_for_yourself_or_a_company(browser: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    fresh = Joined(tmp_path, monkeypatch)
    try:
        context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        context.add_cookies([{"name": c.name, "value": c.value, "url": fresh.base} for c in fresh.owner.cookies.jar])
        page = context.new_page()
        page.goto(fresh.base + "/app")
        page.get_by_text("For yourself or a company?").wait_for(timeout=10000)
        page.get_by_role("button", name="Use for myself").click()
        page.wait_for_function("() => document.body.dataset.edition === 'personal'")
        page.reload()
        page.wait_for_selector("body[data-edition=personal]")
        page.wait_for_timeout(600)
        assert not page.get_by_text("For yourself or a company?").count()
        context.close()
    finally:
        fresh.close()
