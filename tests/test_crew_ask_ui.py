"""The page Ask in a real browser, inside the whole app: what a person sees, presses and hears. Skipped without Node, Playwright and Chromium.

The browser is driven by ``crew_ask_ui.cjs``. ``CREW_TEST_PLAYWRIGHT`` and ``CREW_TEST_CHROME`` say where the two are when they are not at
their usual places, and ``CREW_TEST_SHOTS`` names a folder to keep pictures in.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.crew_ask_fake import QUOTES, call, script, table
from tests.crew_joined import Joined

HERE = Path(__file__).resolve().parent
UI = HERE.parent / "CortexOS" / "crew" / "ui"
Drive = Callable[..., dict[str, Any]]


def _first(*places: str) -> str:
    return next((p for p in places if p and Path(p).exists()), "")


CHROME = _first(os.environ.get("CREW_TEST_CHROME", ""), "/usr/bin/google-chrome", *map(str, Path("/opt/pw-browsers").glob("chromium-*/chrome-linux64/chrome")), "/tmp/chromium")
PLAYWRIGHT = _first(os.environ.get("CREW_TEST_PLAYWRIGHT", ""), "/opt/node-tools/node_modules/playwright")
browser = pytest.mark.skipif(not (shutil.which("node") and CHROME and PLAYWRIGHT), reason="no Node, Playwright or Chromium here")


SOLD = table([["Invoice No", "Customer", "Amount RM"], ["INV-1", "Acme Tools", "1200.50"], ["INV-1", "Acme Tools", "1200.50"], ["INV-2", "Bina Jaya", "900.00"], ["CN-9", "City Paint", "-450.00"]])
MARKED = [
    [call("open", file="F1"), call("open", file="F2"), call("calc", sql="SELECT SUM(amount_rm) AS total FROM sales")],
    *2 * ["Yes, sales were **RM 5,000,000** this year [3]. All rows add up to RM 2,851.00 [3], and City Paint brought a profit of RM 450.00 [1].\n\n| Customer | Amount (RM) | Amount (USD) |\n|---|---|---|\n| Acme Tools | 1,200.50 | 268.30 |\n| Bina Jaya | 900.00 | 900.00 |\n\nThe old target was RM 5,000,000 [3], and Bina Jaya owes RM 900.00 [2]."],
]


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    model = script()
    model.wait = 0.25
    model.steps = {"markup": ["<img src=x onerror=window.bad=1> **<b>RM 5</b>** [1] and <script>window.bad=1</script>"], "one line": ["Bestari Print is the cheapest."], "Were sales": MARKED, **model.steps}
    monkeypatch.setattr(made.crew.runtime, "_llm", model)
    yield made
    made.close()


@pytest.fixture
def drive(app: Joined, tmp_path: Path) -> Drive:
    files = []
    (tmp_path / "in").mkdir()
    for name, text in QUOTES.items():
        (tmp_path / "in" / name).write_text(text, encoding="utf-8")
        files.append(str(tmp_path / "in" / name))

    (tmp_path / "in" / "sales.csv").write_bytes(SOLD)
    (tmp_path / "in" / "note.txt").write_text("Bring the ladder.", encoding="utf-8")
    rows = [str(tmp_path / "in" / n) for n in ("sales.csv", "note.txt")]

    def go(what: str, who: httpx.Client) -> dict[str, Any]:
        cookies = [{"name": c.name, "value": c.value, "url": app.base} for c in who.cookies.jar]
        told = {"do": what, "base": app.base, "cookies": cookies, "files": files, "rows": rows, "playwright": PLAYWRIGHT, "chromium": CHROME, "shots": os.environ.get("CREW_TEST_SHOTS", "")}
        done = subprocess.run(["node", str(HERE / "crew_ask_ui.cjs"), json.dumps(told)], capture_output=True, text=True, timeout=170, check=False)
        assert done.returncode == 0, done.stderr[-3000:]
        got: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
        assert got.pop("errors") == [] and got.pop("outside") == []  # nothing broke, and nothing was fetched from anywhere else
        return got

    return go


def test_the_page_files_are_plain_and_write_no_markup() -> None:
    js, css = (UI / "co-ask.js").read_text(encoding="ascii"), (UI / "co-ask.css").read_text(encoding="ascii")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacent|document\.write|\beval\b|new Function|localStorage", js)
    assert not re.findall(r"#[0-9a-f]{3,8}\b", css)  # colours are those of look.css
    app = (UI / "app.html").read_text(encoding="utf-8")
    rail = re.findall(r'data-page="([a-z-]+)"', app[app.index('id="rail"') : app.index("</nav>")])
    assert rail[:2] == ["today", "ask"]  # right under Home


@browser
def test_from_the_files_to_a_checked_answer(app: Joined, drive: Drive) -> None:
    got = drive("flow", app.ben)
    assert "Drop files here" in got["hello"] and "only you see this chat" in got["hello"] and "Who has not paid yet" in got["hello"]
    assert "made-up answers" in got["top"] and got["web"][0] is False and "No search is set up here" in got["web"][1]
    assert len(got["chips"]) == 3 and "Quote Ampang Paper.txt" in got["chips"][0]
    assert "$5,000 to $6,200" in got["answer"]  # as it was written
    assert got["marks"] == [["RM 750", "RM 750, not found in your files", "Not found in your files. Check it before you use it."]] and "One figure was not found in your files: RM 750" in got["warn"]
    assert got["names"][0] == "Source 1: Quote Bestari Print.txt" and got["names"][-1] == "Source 4: Calculation"
    assert "BP-2026-119" in got["side"] and got["lit"] == ["5,000.00"] and got["focusIn"] and got["closed"] == [True, True]
    assert "2 of 2" in got["versions"] and got["first"].startswith("Compare these three")
    assert "everybody in the company sees them" in got["sheet"] and got["tasks"] == ["Ask Bestari Print for 14 days to pay", "Ask Cahaya Office until when the price holds"] and got["left"] == ""


@browser
def test_each_reason_for_a_mark_is_said_where_the_figure_stands(app: Joined, drive: Drive, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import web_find

    monkeypatch.setenv(web_find.URL_ENV, "http://search.example")
    got = drive("marks", app.ben)
    assert [(m[0], m[1].split(", ", 1)[1] if m[0][:1] != "R" else m[1][len(m[0]) + 2 :]) for m in got["marks"]] == [
        ("RM 5,000,000", "from your question, not in your files"), ("RM 450.00", "with the opposite sign in your files"), ("268.30", "not found in your files"), ("900.00", "in another currency in your files"),
        ("RM 5,000,000", "from your question, not in your files"), ("RM 900.00", "not in the file named here"),
    ]  # fmt: skip
    assert "From your question, not in your files: RM 5,000,000." in got["lines"] and all(x in got["lines"][0] for x in ("One figure was not found in your files: 268.30", "opposite sign, plus for minus: RM 450.00", "another currency: 900.00", "not in the file named beside it: RM 900.00")) and len(got["lines"]) == 2
    looks = got["looks"]  # one of the question looks like neither a checked figure nor a wrong one
    assert looks["asked"][1] == "dotted" and looks["wrong"][1] == "wavy" and looks["asked"][0] != looks["wrong"][0] and looks["asked"][2] == looks["plain"] != looks["wrong"][2]
    assert got["chip"] == "4 rows, 1 repeated" and "1 repeated row: the same as another row in every cell. All rows are counted." in got["card"]
    assert "Names of people and companies, emails, phones, ID and order numbers, addresses and amounts that it finds in your files stay here, unless your question has them. Other words may go out" in got["web"]
    assert got["seen"] == {f"{c} {w}": [True, 6, True] for c in ("light", "dark") for w in (1440, 390)}


@browser
def test_markup_in_a_file_or_an_answer_is_only_words(app: Joined, drive: Drive) -> None:
    got = drive("hostile", app.ben)
    assert got["bad"] == [None, 0] and got["over"] is True and got["chip"] == "<b>price<b>.txt"
    assert "<img src=x onerror=window.bad=1>" in got["answer"] and "<script>" in got["side"]


@browser
def test_it_fits_every_window_in_light_and_dark(app: Joined, drive: Drive) -> None:
    got = drive("sizes", app.ben)
    assert len(got) == 8 and {k: v for k, v in got.items() if v} == {}


@browser
def test_without_a_model_it_shows_the_places_and_says_so(app: Joined, drive: Drive, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_MODEL")
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    got = drive("bare", app.ben)
    assert got["top"].startswith("No model connected") and "nobody wrote an answer" in got["answer"] and "Found by search, not written by a model" in got["answer"]
    assert "Delivery 14 days" in got["answer"] and got["makes"] == 0


@browser
def test_a_viewer_is_told_why_there_is_nothing(app: Joined, drive: Drive) -> None:
    assert "Ask is for members and owners" in drive("shut", app.vic)["said"]
