"""The page "Billing check" in a real browser, wide and on a phone. Skipped without Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import billing_sample
from tests import crew_billing_gen, crew_billing_manager
from tests import test_crew_billing_one_place as one_place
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


#: the page's own title (h1 in the first .head), whether it is seen, how far down it stands, and the green buttons seen
LOOK = """() => { const h1 = document.querySelector('#page .page__in > .head:first-child h1'), r = h1?.getBoundingClientRect();
  return { title: h1?.textContent, seen: !!r && r.width > 1, top: r && Math.round(r.top), bar: document.getElementById('barName').checkVisibility() ? document.getElementById('barName').textContent : '',
    green: [...document.querySelectorAll('#page .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.textContent) }; }"""


@pytest.mark.parametrize("wide", [1280, 390])
def test_one_title_at_the_edge_of_every_page_and_one_green_button(app: Joined, browser: Any, wide: int) -> None:  # noqa: F811
    """Crew issue #11: the title is the first thing on the page, as on Customers: on a phone it is the bar and once only,
    on a laptop it stands level with the bar. The made-up company is taken away with Start again, and the result has one
    green button."""
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    page.wait_for_timeout(300)
    seen = page.evaluate(LOOK)
    assert seen["title"] == "Billing check" and seen["green"] == ["Choose files"], seen
    if wide < 760:
        assert not seen["seen"] and seen["bar"] == "Billing check", seen
    else:
        assert seen["seen"] and seen["top"] < 60, seen
    page.click("text=Try it with a made-up company")
    page.wait_for_selector(".bc-made", timeout=60000)
    seen = page.evaluate(LOOK)
    assert seen["green"] == ["Download Excel"], seen
    assert page.locator("text=Take the made-up company away").count() == 0
    page.click("text=Start again")
    page.wait_for_selector(".bc-drop")
    assert got.wrong == []


@pytest.mark.parametrize("wide", [1280, 390])
def test_the_guard_companies_and_the_question_instead_of_money(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    page.click("text=Try it with a made-up company")
    page.wait_for_selector(".bc-made", timeout=60000)
    assert page.locator(".bc-total.is-big").count() == 1 and "has not been billed" in page.inner_text("[data-headline]")
    fits(page, wide)
    page.click("text=Start again")
    page.click("text=Try a building manager who pays them")
    page.wait_for_selector(".bc-made", timeout=60000)
    assert page.inner_text("[data-headline]").startswith("Do not pay RM ")
    fits(page, wide)
    page.click("text=Start again")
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


@pytest.mark.parametrize("wide", [1280, 390])
def test_a_manager_who_pays_with_headings_the_app_does_not_know(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    assert page.locator(".bc-side .btn[aria-pressed=true]").count() == 0, "nobody is taken for the one who sends the bills"
    page.click(".bc-side .btn >> text=I pay them")
    page.wait_for_selector(".bc-side .btn[aria-pressed=true]")
    fits(page, wide)

    def add(papers: Any) -> None:
        paths = []
        for name, data in papers.files():
            (tmp_path / name).write_bytes(data)
            paths.append(str(tmp_path / name))
        page.set_input_files("#bcPick", paths)
        page.wait_for_selector("text=Is this what your files mean?", timeout=60000)

    hers = crew_billing_manager.her_own()
    hers.head = ["Estate", "Firm A", "Who", "Turn", "How many", "Money", "Each", "Off"]
    add(hers)
    assert page.input_value("#bcSide") == "pay"
    page.click("text=Check the month")
    page.wait_for_selector(".bc-problems >> text=Say what price list.xlsx is")
    strange = page.locator(".bc-sheet.bc-question")
    strange.locator("select").first.select_option("rates")
    fits(page, wide)
    for label, column in (("Site", 0), ("Price or rate", 5), ("Guard or cleaning firm", 1), ("Role", 2), ("Shift (day or night)", 3), ("People in the contract", 4), ("Charged per (hour, shift or month)", 6), ("Taken off for one missed shift", 7)):
        strange.get_by_label(label, exact=True).select_option(str(column))
    page.locator(".bc-file", has_text="duty roster").get_by_label("Site", exact=True).select_option("1")
    page.click("text=Check the month")
    page.wait_for_selector("text=Look at the names and at how each service is charged", timeout=60000)
    assert page.locator(".bc-basis summary").count() >= 2, "guards by the shift and cleaners by the month, read from the price list"
    page.click("text=Check the month")
    page.wait_for_selector("[data-headline]", timeout=60000)
    assert page.inner_text("[data-headline]") == "Do not pay RM 3,485 of the November 2026 bills yet"
    assert "To invoice" not in page.inner_text("#page")
    fits(page, wide)
    page.click("text=Start again")
    page.wait_for_selector(".bc-drop")

    add(crew_billing_manager.her_own(contract=False, faults=False, stray=True))
    page.click("text=Check the month")
    page.wait_for_selector("[data-headline]", timeout=60000)
    assert "could not be checked" in page.inner_text("[data-headline]") and page.locator(".bc-total").count() == 0, "RM 0 is not shown for what was not compared"
    assert "Additional manpower as requested" in page.inner_text(".bc-cannot")
    fits(page, wide)
    assert len(got.wrong) == 2 and all("422" in w for w in got.wrong), "the two questions above, and nothing else"


@pytest.mark.parametrize("wide", [1280, 390])
def test_a_bill_without_a_date_is_a_question_and_rows_that_cannot_be_read_are_shown(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    days = [f"{d}/11/2026,Ali,Main Gate,Day Guard," + ("07:00,19:00" if d > 2 else "soon,19:00") for d in range(1, 31)]
    papers = {
        "roster.csv": ["Work date,Staff name,Premises,Role,Time in,Time out", *days],
        "prices.csv": ["Site,Role,Price RM,Unit", "Main Gate,Day Guard,118,per shift"],
        "bill.csv": ["Invoice No,Site,Role,Qty,Rate,Amount", "G-1,Main Gate,Day Guard,28,125,3500"],
    }
    for name, lines in papers.items():
        (tmp_path / name).write_text("\n".join(lines), encoding="utf-8")
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    page.set_input_files("#bcPick", [str(tmp_path / name) for name in papers])
    page.wait_for_selector("text=Is this what your files mean?", timeout=60000)
    assert "2 of 30 rows could not be read." in page.inner_text("[data-unread]") and "Time in is not a time" in page.inner_text("[data-unread]")
    fits(page, wide)
    page.screenshot(path=str(tmp_path / f"ask{wide}.png"), full_page=True)
    page.select_option("#bcSide", "pay")
    page.click("text=Check the month")
    page.wait_for_selector("[data-no-date]", timeout=60000)
    asked = page.locator("[data-no-date]")
    assert "1 bill line in bill.csv" in asked.inner_text() and "We took it as November 2026" in asked.inner_text()
    assert "billed at RM 125" in page.inner_text(".bc-list")
    fits(page, wide)
    page.screenshot(path=str(tmp_path / f"answer{wide}.png"), full_page=True)
    asked.get_by_text("Another month").click()
    page.wait_for_selector("[data-no-date] >> text=were not compared")
    assert "Nothing is wrong" not in page.inner_text("[data-headline]") and "billed at RM 125" not in page.inner_text("#page")
    assert page.locator("[data-no-date] [aria-pressed=true]").inner_text() == "Another month"
    assert got.wrong == []


@pytest.mark.parametrize("wide", [1280, 390])
def test_the_week_of_one_factory_and_the_button_for_one_place(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/billing", ".bc-drop")
    gates = [line.replace("Main gate", "North gate") if n % 2 else line for n, line in enumerate(one_place.gate())]
    gates[0] = gates[0].replace("Post", "Gate name")  # nobody knows this heading, and it has two names in it
    paths = []
    for name, data in one_place.papers(gate=gates):
        (tmp_path / name).write_bytes(data)
        paths.append(str(tmp_path / name))
    page.set_input_files("#bcPick", paths)
    page.wait_for_selector("[data-one-place]", timeout=60000)
    page.select_option("#bcSide", "pay")
    fits(page, wide)
    page.click("text=It is all one place")
    page.wait_for_selector("[data-headline]", timeout=60000)
    assert page.inner_text("[data-headline]") == "Do not pay RM 410 of the December 2026 bills yet"
    fits(page, wide)
