"""The customer screen under node: a number from the server is escaped like any other text."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from CortexOS.crew import bots
from tests.test_crew.test_crew_for_customers_attack import HARNESS, _Html, _replies

H = "<img src=x onerror=alert(1)>"


def test_work_map_day_count_is_escaped(tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to run app.js")
    replies = _replies()
    replies["/work-map/people/p1/jobs"]["days_observed"] = H
    (tmp_path / "r.json").write_text(json.dumps(replies), encoding="utf-8")
    (tmp_path / "s.js").write_text('await mapPerson("p1");', encoding="utf-8")
    app = Path(bots.__file__).parent / "ui" / "app.js"
    shown = subprocess.run(
        [node, str(HARNESS), str(app), str(tmp_path / "r.json"), str(tmp_path / "s.js")],
        capture_output=True, text=True, timeout=60,
    )
    assert shown.returncode == 0, shown.stderr
    page = _Html()
    page.feed(json.loads(shown.stdout)["mapBox"][-1])
    page.close()
    assert page.bad == [] and f"{H} days seen" in "".join(page.text)
