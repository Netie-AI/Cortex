"""The page tests of Crew in the engine of Safari: python -m pytest -p tests.crew_webkit tests/test_crew_users_ui.py ...

Many people open Crew on an iPhone, and every browser there is Safari inside. The tests start Chromium by name; with this plugin the
same tests get WebKit, so there is one set of tests and not two. A test that needs something only Chromium can do in a test carries the
mark ``only_chromium`` with the reason. What differs, and is no fault of a page:

* A path to a Chrome and its switches mean nothing to WebKit and are left out.
* A test that answers for the server (``page.route``) is not asked in WebKit when the app's service worker fetches, so there is none.
  The worker has its tests in Chromium.
* Playwright's own questions with words of code are refused by the page's rules (no eval). They are let through, and where WebKit
  refuses them all the same (``wait_for_function``) the question is asked from here again and again. That the rules hold is tested in
  Chromium.
* WebKit writes two notes as errors: a word in the viewport line that only other browsers know, and a ResizeObserver that goes on in
  the next frame, which is how it is meant to work.
* A question that this engine never answers has no end in Playwright, and one such test held the whole job until its time was up, without
  a name. After ``LONGEST_S`` the engine is stopped: the test fails on the line it stands on, and its name is printed.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright
from playwright.sync_api import TimeoutError as TooLong

NOT_FOR_IT = ("executable_path", "channel", "args", "chromium_sandbox")
LONGEST_S = 240.0
NOTES = ('Viewport argument key "interactive-widget"', "ResizeObserver loop")


class Webkit:
    """What a test sees as ``p.chromium``."""

    def __init__(self, kind: Any) -> None:
        self.kind, self.name = kind, kind.name

    def launch(self, **how: Any) -> Any:
        return self.kind.launch(**{k: v for k, v in how.items() if k not in NOT_FOR_IT})

    def __getattr__(self, name: str) -> Any:
        return getattr(self.kind, name)


def _opened(was: Any) -> Any:
    def opened(self: Any, **how: Any) -> Any:
        return was(self, **{"service_workers": "block", "bypass_csp": True, **how})

    return opened


def _heard(was: Any) -> Any:
    def on(self: Any, event: str, hear: Any) -> Any:
        words = {"console": lambda m: m.text, "pageerror": str}.get(event)
        return was(self, event, hear if words is None else lambda x: None if words(x).startswith(NOTES) else hear(x))

    return on


def _waited(self: Page, expression: str, *, arg: Any = None, timeout: float = 30_000, polling: Any = None) -> None:
    end = time.monotonic() + timeout / 1000
    while not self.evaluate(expression, arg):
        if time.monotonic() > end:
            raise TooLong(f"Timeout {timeout:.0f}ms exceeded: {expression[:200]}")
        self.wait_for_timeout(50)


Page.wait_for_function = _waited  # type: ignore[method-assign, assignment]
Playwright.chromium = property(lambda self: Webkit(self.webkit))  # type: ignore[method-assign, assignment]
Browser.new_context = _opened(Browser.new_context)  # type: ignore[method-assign]
Browser.new_page = _opened(Browser.new_page)  # type: ignore[method-assign]
Page.on = _heard(Page.on)  # type: ignore[method-assign]
BrowserContext.on = _heard(BrowserContext.on)  # type: ignore[method-assign]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        mark = item.get_closest_marker("only_chromium")
        if mark:
            item.add_marker(pytest.mark.skip(reason="only Chromium: " + str((mark.args or ("",))[0])))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    def stop() -> None:
        with item.config.pluginmanager.getplugin("capturemanager").global_and_fixture_disabled():
            print(f"\n::error::{item.nodeid} had no answer from the engine for {LONGEST_S:.0f} s", flush=True)
        subprocess.run(["pkill", "-f", "MiniBrowser|WPEWebProcess"], check=False, timeout=10)

    watch = threading.Timer(LONGEST_S, stop)
    watch.daemon = True
    watch.start()
    yield
    watch.cancel()
