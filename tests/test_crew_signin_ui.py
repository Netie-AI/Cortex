"""A copy that was used by one person gets the sign-in, in a real browser: the link with the code, the account, and what was made before.
Skipped without Chromium."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from tests.test_crew_joined_ui import browser  # noqa: F401
from tests.test_crew_signin import env, make  # noqa: F401 - env is a fixture


def test_the_link_brings_the_code_and_one_press_brings_what_was_made_before(browser: Any, env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    env.setenv("CREW_SIGNIN", "0")
    with TestClient(make(tmp_path)) as c:
        c.post("/crew/netie/threads", json={})
        assert c.post("/crew/flows", json={"say": "Every Friday, look at late jobs, and show me"}).status_code == 201
    env.setenv("CREW_SIGNIN", "1")
    server = uvicorn.Server(uvicorn.Config(make(tmp_path), host="127.0.0.1", port=0, log_config=None, timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    window = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, reduced_motion="reduce")
    try:
        page = window.new_page()
        code = (tmp_path / "signin-setup-code.txt").read_text(encoding="ascii").strip()
        page.goto(f"{base}/signin#setup={code}")
        page.get_by_role("heading", name="Set up this Crew").wait_for()
        assert page.input_value("input[name=code]") == code and code not in page.url
        assert page.evaluate("document.activeElement.name") == "name", "the first thing that is left to write"
        page.fill("input[name=name]", "Jia Oh")
        page.fill("input[name=email]", "jia@x.example")
        page.fill("input[name=password]", "four plain words here")
        page.click("text=Become the owner")
        page.get_by_role("link", name="Back to Crew").click()
        page.get_by_text("Made before sign-in: 1 private chat and 1 other thing.").wait_for(timeout=15000)
        page.get_by_role("button", name="Make them mine").click()
        page.get_by_text("Made before sign-in").wait_for(state="detached")
        page.wait_for_selector("#page")
        page.goto(f"{base}/app#/flows")
        page.locator(".fw-row", has_text="late").first.wait_for()
        # the link is of no use any more
        other = browser.new_context()
        try:
            late = other.new_page()
            late.goto(f"{base}/signin#setup={code}")
            late.get_by_role("heading", name="Sign in").wait_for()
        finally:
            other.close()
    finally:
        window.close()
        server.should_exit = True
        thread.join(20)
