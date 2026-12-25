"""The page tests of Crew in the engine of Safari: python -m pytest -p tests.crew_webkit tests/test_crew_users_ui.py ...

Many people open Crew on an iPhone, and every browser there is Safari inside. The tests start Chromium by name; with this plugin the
same tests get WebKit, so there is one set of tests and not two. A path to a Chrome and its switches mean nothing to WebKit and are left
out. A test that needs something only Chromium can do carries the mark ``only_chromium`` with the reason.
"""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import Playwright

NOT_FOR_IT = ("executable_path", "channel", "args", "chromium_sandbox")


class Webkit:
    """What a test sees as ``p.chromium``."""

    def __init__(self, kind: Any) -> None:
        self.kind, self.name = kind, kind.name

    def launch(self, **how: Any) -> Any:
        return self.kind.launch(**{k: v for k, v in how.items() if k not in NOT_FOR_IT})

    def __getattr__(self, name: str) -> Any:
        return getattr(self.kind, name)


Playwright.chromium = property(lambda self: Webkit(self.webkit))  # type: ignore[method-assign, assignment]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        mark = item.get_closest_marker("only_chromium")
        if mark:
            item.add_marker(pytest.mark.skip(reason="only Chromium: " + str((mark.args or ("",))[0])))
