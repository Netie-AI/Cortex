"""C8: the suite never writes the runtime ``data/engine/query_run.db``.

Loaded for the whole suite as a pytest plugin through
``[tool.pytest.ini_options] addopts`` in ``pyproject.toml``. It is not in
``tests/conftest.py`` because
``tests/test_crew/test_cot_climb.py::test_branch_does_not_dual_write_freeroute_layer``
freezes that file.

That history feeds plausibility (C10): test rows in it would skew every
baseline, and ``clear_runs_for_tests`` would wipe it. Autouse fixtures run
before a test's own fixtures, so a test that repoints ``DB_PATH`` still wins.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_query_run_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("CortexOS.execution.telemetry.DB_PATH", tmp_path / "query_run.db")
