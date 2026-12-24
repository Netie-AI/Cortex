"""The page "Billing check" in a real browser, wide and on a phone. Skipped without Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import billing_sample
from tests import crew_billing_gen
from tests.crew_joined import Joined
from tests.test_crew_joined_ui import Seen, browser  # noqa: F401

#: nothing runs out of the page sideways, and on a phone every button, box and row of the page is 44 px or more
FITS = """([phone]) => { const page = document.getElementById('page'), out = [];
  if (page.scrollWidth > page.clientWidth + 1) out.push('wider than the page: ' + page.scrollWidth);
  for (const el of page.querySelectorAll('button, select, input.input, summary')) { const b = el.getBoundingClientRect(); if (!b.width) continue;
    if (b.right > innerWidth + 1) out.push('runs out: ' + el.textContent.slice(0, 40));
    if (phone && b.height < 44 && !el.matches('.plain, .more')) out.push(`low (${b.height}): ` + (el.textContent || el.id).slice(0, 40)); }
  return out; }"""


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    made.owner.put("/crew/company/workspace", json={"edition": "business"}).raise_for_status()  # a new company is asked who it is first
    yield made
    made.close()


def fits(page: Any, wide: int) -> None:
    assert page.evaluate(FITS, [wide < 760]) == []


@pytest.mark.parametrize("wide", [1280, 390])
def test_from_nothing_through_your_own_files_to_the_money(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    assert app.owner.put("/crew/company/workspace", json={"edition": "business"}).status_code == 200  # or the first-start question stands over the buttons
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    fits(page, wide)
    paths = []
    for name, data in billing_sample.make(1)["files"]:
        (tmp_path / name).write_bytes(data)
        paths.append(str(tmp_path / name))
    page.set_input_files("#bcPick", paths)
    page.wait_for_selector("text=Is this what your files mean?", timeout=60000)
    assert page.locator(".bc-name").count() >= 3 and page.locator("[data-headline]").count() == 0, "names are asked, and nothing is worked out yet"
    remove = page.locator(".bc-file__top .btn").first
    assert remove.bounding_box()["height"] <= 48, "the word Remove stays on one line"
    fits(page, wide)
    page.click("text=Check the month")
    page.wait_for_selector("[data-headline]", timeout=60000)
    assert "of work done in November 2026 has not been billed" in page.inner_text("[data-headline]")
    assert "hours at 1 site that has no agreed rate." in page.inner_text(".bc-unpriced")
    assert page.locator(".bc-item").count() <= 50 and page.locator(".bc-chip").count() > 5
    assert "10 hours" in page.inner_text(".bc-list") or "not paid" in page.inner_text(".bc-list")
    fits(page, wide)

    page.click(".bc-chip >> text=Worked, not billed")
    assert page.locator(".bc-item").count() == int(page.inner_text(".bc-chip[aria-pressed=true] b"))
    page.locator(".bc-row").first.click()
    page.wait_for_selector(".bc-rows li")
    assert {"Attendance", "Agreed rate"} <= {t.split("\n")[0].rsplit(" ", 2)[0] for t in page.locator(".bc-rows h3").all_inner_texts()}
    fits(page, wide)
    page.click("text=Not a problem >> nth=0") if not page.locator(".bc-in .btn >> text=Not a problem").count() else page.click(".bc-in .btn >> text=Not a problem")
    page.fill("#bcWhy", "Agreed with the client")
    before = page.inner_text(".bc-total.is-bill .bc-total__v")
    page.click(".bc-why .btn")
    page.wait_for_function("(b) => document.querySelector('.bc-total.is-bill .bc-total__v').textContent !== b", arg=before)

    page.click("text=Type the rate")
    page.fill("#bcRate0", "11")
    page.fill("#bcOt0", "1.5")
    fits(page, wide)
    page.click("text=Price these hours")
    page.wait_for_selector(".bc-typed")
    assert page.locator(".bc-unpriced").count() == 0 and "Rate typed by Olga Owner" in page.inner_text(".bc-typed")

    with page.expect_download() as down:
        page.click("text=Download Excel")
    assert down.value.suggested_filename == "billing check 2026-11.xlsx"
    page.click("text=Start again")
    page.wait_for_selector(".bc-drop")
    assert got.wrong == []


def test_the_made_up_company_many_findings_and_a_viewer(app: Joined, browser: Any) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner)
    page = got.go("#/billing", ".bc-drop")
    page.click("text=Try it with a made-up company")
    page.wait_for_selector(".bc-made", timeout=60000)
    assert "No name or figure here is real" in page.inner_text(".bc-made")
    many = """() => { const was = window.fetch; window.fetch = async (u, o) => { const r = await was(u, o); if (!String(u).startsWith('/crew/billing')) return r; const d = await r.json();
      if (d.result) d.result.findings = Array.from({ length: 300 }, (_, i) => ({ ...d.result.findings[i % d.result.findings.length], id: 'x' + i })); return new Response(JSON.stringify(d), { headers: { 'content-type': 'application/json' } }); }; }"""
    page.evaluate(many)
    page.evaluate("() => Co.refresh()")
    page.wait_for_selector(".bc-showmore")
    assert page.locator(".bc-item").count() == 50 and "250 left" in page.inner_text(".bc-showmore")
    page.click(".bc-showmore")
    assert page.locator(".bc-item").count() == 100
    seen = Seen(app, browser, app.vic)
    refused: list[str] = []
    seen.page.on("response", lambda r: refused.append(r.url) if r.status >= 400 else None)
    other = seen.go("#/billing", "[data-headline]")
    assert other.locator("text=Add files").count() == 0 and other.locator("text=Columns and names").count() == 0
    other.wait_for_timeout(500)
    print(refused)
    assert got.wrong == [] and not [u for u in refused if "billing" in u]


@pytest.mark.parametrize("wide", [1280, 390])
def test_the_guard_companies_and_the_question_instead_of_money(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    page.click("text=Try it with a made-up company")
    page.wait_for_selector(".bc-made", timeout=60000)
    assert page.locator(".bc-total.is-big").count() == 1 and "has not been billed" in page.inner_text("[data-headline]")
    fits(page, wide)
    page.click("text=Take the made-up company away")
    page.click("text=Try a building manager who pays them")
    page.wait_for_selector(".bc-made", timeout=60000)
    assert page.inner_text("[data-headline]").startswith("Do not pay RM ")
    fits(page, wide)
    page.click("text=Take the made-up company away")
    page.wait_for_selector(".bc-drop")
    company = crew_billing_gen.Company(3, [])
    company.site("HALL", "Acme", "head", "none")
    for name, data in company.files():
        (tmp_path / name).write_bytes(data)
    page.set_input_files("#bcPick", [str(tmp_path / name) for name, _ in company.files()])
    page.wait_for_selector("text=Do you send these bills, or pay them?", timeout=60000)
    page.click(".bc-basis summary")
    page.select_option("#bcBasis0", "hour")
    fits(page, wide)
    page.click("text=Check the month")
    page.wait_for_selector(".bc-stop", timeout=60000)
    assert "These numbers cannot both be right." in page.inner_text(".bc-stop")
    assert page.locator(".bc-total").count() == 0 and page.locator(".bc-item").count() == 0 and page.locator("text=Download Excel").count() == 0
    fits(page, wide)
    page.click(".bc-stop .btn >> text=Per person per month")
    page.wait_for_selector(".bc-hero")
    assert page.locator(".bc-stop").count() == 0
    page.goto(app.base + "/app#/today")
    page.wait_for_selector("#page .brief")
    assert page.locator(".home__bill a").count() == 0, "nothing unbilled, so Home says nothing"
    assert got.wrong == []
