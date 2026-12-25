"""Which files of Crew's tests open a browser, so that CI runs each of them where a browser is.

Until 2026-12-25 the job with the browser took the files that have the word "playwright" in them. 18 files get their browser from
another test file and do not have that word: the job without a browser skipped them, the job with one never saw them, and both were
green. Three uses, all in ``.github/workflows/ci.yml``:

- ``python -m tests.crew_pages 0 6`` prints the files of part 0 of 6, one in a line.
- ``pytest -p tests.crew_pages`` in the job without a browser: a test that is skipped there because there is no browser, in a file
  that is not in the list, fails the run.
- ``pytest -p tests.crew_pages --part 0/3``: every third test, for files that are too long for one machine.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OPENS = re.compile(r"playwright|chromium|^from tests\.\w+ import (?:\([^)]*\bbrowser\b|.*\bbrowser\b)", re.M | re.I)
NO_BROWSER = re.compile(r"playwright|chromium|no browser", re.I)
_missed: dict[str, str] = {}


def files() -> list[str]:
    return [f"tests/{p.name}" for p in sorted(HERE.glob("test_crew*.py")) if OPENS.search(p.read_text(encoding="utf-8"))]


def pytest_addoption(parser: Any) -> None:
    parser.addoption("--part", default="", help="0/3: the first, fourth, seventh test and so on")


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    if config.getoption("--part"):
        part, parts = map(int, config.getoption("--part").split("/"))
        config.hook.pytest_deselected(items=[x for i, x in enumerate(items) if i % parts != part])
        items[:] = items[part::parts]


def pytest_runtest_logreport(report: Any) -> None:
    why = str(report.longrepr[2]) if report.skipped and isinstance(report.longrepr, tuple) else ""
    if NO_BROWSER.search(why) and (name := report.nodeid.split("::")[0]) not in files():
        _missed.setdefault(name, why)


def pytest_sessionfinish(session: Any) -> None:
    if _missed:
        session.exitstatus = 1


def pytest_terminal_summary(terminalreporter: Any) -> None:
    for name, why in sorted(_missed.items()):
        terminalreporter.write_line(f"::error::{name} was skipped here ({why}) and is not run with a browser either. See tests/crew_pages.py")


if __name__ == "__main__":
    part, parts = int(sys.argv[1]), int(sys.argv[2])
    print("\n".join(files()[part::parts]))
