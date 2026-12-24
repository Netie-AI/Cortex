"""Jobs with files in a real browser, inside the whole app. Skipped without Chromium."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import file_scan
from tests.crew_bills_make import BILLS, ORDERS
from tests.crew_joined import Joined
from tests.test_crew_files_ui import (  # noqa: F401 - the same app, browser and page
    SIZES,
    Seen,
    app,
    browser,
    seen,
)

needs_scan = pytest.mark.skipif(not file_scan.ready(), reason="RapidOCR is not installed here")
ORDER = ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,RM\nPO-1,Klang Polymer,PVC-B,PVC compound,300,kg,5.50,RM\n"
BILL = BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.10,5490.00,RM\nK-1,1/12/2026,PO-1,Klang Polymer,PVCB,PVC comp.,300,kg,5.50,1650.00,RM\n"
#: Nothing stands over something else, nothing is wider than the page, no words under 12 pixels.
LOOKS = """() => { const out = [], pg = document.getElementById("page"), shown = (e) => e.offsetParent && (!e.closest("details:not([open])") || e.closest("summary")); if (pg.scrollWidth > pg.clientWidth + 1) out.push("wider than the page: " + pg.scrollWidth);
  for (const e of pg.querySelectorAll("*")) { if (!shown(e) || e.childElementCount || !e.textContent.trim() || e.closest(".fi-ext, .sr")) continue; if (parseFloat(getComputedStyle(e).fontSize) < 12) out.push("small: " + e.textContent.slice(0, 30)); }
  const bits = [...pg.querySelectorAll(".bi-open, .bi-row .check, .btn, .bi-say b, .bi-money, h1, h2, select")].filter((e) => shown(e) && !e.closest(".picked, .scroll, .switch")).map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width && r.height);
  for (let i = 0; i < bits.length; i++) for (let j = i + 1; j < bits.length; j++) { const [a, p] = bits[i], [b, q] = bits[j]; if (a.contains(b) || b.contains(a)) continue; const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top); if (w > 2 && h > 2) out.push(`over each other: ${a.textContent.slice(0, 20)} / ${b.textContent.slice(0, 20)}`); }
  return out.slice(0, 6); }"""


def check(seen: Seen, order: str = ORDER, bill: str = BILL, name: str = "x") -> str:  # noqa: F811
    ids = [seen.add(f"orders {name}.csv", order.encode()), seen.add(f"invoices {name}.csv", bill.encode())]
    got = seen.app.owner.post("/crew/bills", json={"files": ids, "title": f"Check {name}"})
    assert got.status_code == 201, got.text
    return str(got.json()["id"])


def test_from_choosing_files_to_the_answer(seen: Seen) -> None:  # noqa: F811
    seen.add("orders pick.csv", ORDER.encode())
    seen.add("invoices pick.csv", BILL.encode())
    page = seen.go("files", ".bi-card")
    page.locator(".fi-list li", has_text="orders pick.csv").locator(".check").check()
    assert page.locator(".fi-picked").get_by_role("button", name="Origin file").is_visible()
    page.locator(".fi-list li", has_text="invoices pick.csv").locator(".check").check()
    page.locator(".fi-picked").get_by_role("button", name="Match bills").click()
    page.wait_for_selector(".bi-docs")
    assert page.locator(".bi-docs > li").count() == 2 and page.locator(".bi-doc select").first.input_value() == "order"
    page.get_by_role("button", name="Show what is wrong").first.click()
    page.wait_for_selector(".bi-found")
    assert page.inner_text(".bi-sum__m") == "RM\u00a090.00 looks wrong"
    assert page.get_attribute('#rail a[data-page="files"]', "aria-current") == "page", "it belongs to Files and has no menu item"
    assert page.locator('#rail a[data-page="bills"]').count() == 0


def test_a_finding_opens_with_both_papers_and_is_answered(seen: Seen) -> None:  # noqa: F811
    c = check(seen, name="open")
    page = seen.go(f"bills/{c}", ".bi-found")
    row = page.locator(".bi-found > li").first
    row.locator(".bi-open").click()
    sides = page.locator(".bi-sides section")
    assert [sides.nth(i).locator("h3").inner_text() for i in range(sides.count())] == ["On the invoice", "On the order"]
    assert page.locator(".bi-paper .is-it").all_inner_texts() == ["Unit price\n6.10", "Unit price\n6.00"]
    page.get_by_role("button", name="Fine as it is").click()
    page.locator("#coBox").get_by_role("button", name="Save").click()
    assert page.locator("#coBox").is_visible(), "a reason is needed"
    page.fill('#coBox [name="reason"]', "Agreed on the phone")
    page.locator("#coBox").get_by_role("button", name="Save").click()
    page.wait_for_selector(".is-ignore")
    assert "Not everything could be checked" in page.inner_text(".bi-sum") and "Agreed on the phone" in page.inner_text(".bi-more")
    page.get_by_role("button", name="Take the answer back").click()
    page.wait_for_function('() => document.querySelector(".bi-sum__m").innerText.includes("90.00")')


def test_a_suggestion_is_taken_by_a_press_and_never_before(seen: Seen) -> None:  # noqa: F811
    c = check(seen, name="same")
    page = seen.go(f"bills/{c}", ".bi-found")
    page.locator(".bi-kinds").get_by_role("button", name="Could not be matched").click()
    assert page.locator(".bi-found > li").count() == 1
    page.locator(".bi-open").click()
    page.locator(".bi-may").get_by_role("button", name="PO-1: PVC-B (PVC compound)").click()
    page.wait_for_function('() => ![...document.querySelectorAll(".bi-kinds button")].some((b) => b.innerText.includes("Could not"))')
    assert "2 of 2 invoice lines found on an order" in page.inner_text(".bi-sum")


RENT = "R-1,1/12/2026,,Landlord Bhd,,Rent,1,lot,5000.00,5000.00,RM\n"


def test_what_is_not_proven_stands_apart_and_is_taken_in_by_a_press(seen: Seen) -> None:  # noqa: F811
    c = check(seen, bill=BILL + RENT, name="look")
    page = seen.go(f"bills/{c}", ".bi-look")
    assert page.inner_text(".bi-sum__m") == "RM\u00a090.00 looks wrong" and "1 more finding is to look at" in page.inner_text(".bi-sum")
    assert page.locator(".bi-found").first.locator("> li").count() == 1 and page.inner_text("#biLook") == "To look at"
    rent = page.locator(".bi-look .bi-found > li", has_text="Landlord Bhd")
    assert "RM\u00a05,000.00" in rent.inner_text() and "not in the total" in rent.inner_text() and "names no order, so the order for it may be missing" in rent.locator(".bi-why").inner_text()
    page.goto(page.url + "/messages")
    page.wait_for_selector(".bi-mails")
    assert page.locator(".bi-mails h2").all_inner_texts() == ["Klang Polymer"]
    page = seen.go(f"bills/{c}", ".bi-look")
    page.locator(".bi-look .bi-open", has_text="Landlord Bhd").click()
    page.get_by_role("button", name="It is wrong, take it in").click()
    page.wait_for_function('() => document.querySelector(".bi-sum__m").innerText.includes("5,090.00")')
    page.locator(".switch").get_by_role("link", name="Messages").click()
    page.wait_for_selector(".bi-mails")
    assert sorted(page.locator(".bi-mails h2").all_inner_texts()) == ["Klang Polymer", "Landlord Bhd"]


def test_a_long_check_comes_in_pieces(seen: Seen) -> None:  # noqa: F811
    """450 findings: 200 come at once, the rest and the messages when somebody asks."""
    order = ORDERS + "".join(f"PO-1,Firm {i % 3},I-{i},Part {i},10,pc,1.00,RM\n" for i in range(450))
    bill = BILLS + "".join(f"K-{i},1/12/2026,PO-1,Firm {i % 3},I-{i},Part {i},{'12,pc,1.00,12.00' if i % 9 == 0 else '10,pc,1.10,11.00'},RM\n" for i in range(450))
    c = check(seen, order, bill, name="long")
    page = seen.go(f"bills/{c}", ".bi-found")
    rows = page.locator(".bi-found > li")
    assert rows.count() == 60 and page.locator(".bi-kinds button").first.inner_text().replace("\n", "") == "All450"
    for n in (120, 180, 240, 300):  # the third press asks the server for the next 200
        page.locator(".bi-further .btn").click()
        page.wait_for_function("(n) => document.querySelectorAll('.bi-found > li').length === n", arg=n)
    assert len(set(page.eval_on_selector_all(".bi-found > li", "(all) => all.map((e) => e.dataset.m)"))) == rows.count()
    page.locator(".bi-kinds").get_by_role("button", name="Billed more than ordered").click()
    page.wait_for_function('() => { const all = [...document.querySelectorAll(".bi-found > li b")]; return all.length === 50 && all.every((b) => b.innerText.startsWith("Billed more")); }')
    page.locator(".switch").get_by_role("link", name="Messages").click()
    page.wait_for_selector(".bi-mails")
    assert page.locator(".bi-mails > li").count() == 3 and "are in the Excel. It holds your other suppliers too" in page.locator(".bi-mails > li").first.inner_text()


def test_a_wrong_kind_a_column_and_a_cell_are_put_right(seen: Seen) -> None:  # noqa: F811
    c = check(seen, order="Ref,Thing,How many,Each\nPO-1,ABS-W,900,6.00\n", name="fix")
    page = seen.go(f"bills/{c}/files", ".bi-docs")
    first = page.locator(".bi-docs > li").first
    assert "is-unsure" in (first.get_attribute("class") or "")
    first.locator(".bi-doc select").select_option("order")
    page.wait_for_function('() => document.querySelector(".bi-doc select").value === "order"')
    page.locator(".bi-docs summary").first.click()
    for n, field in enumerate(("po", "item", "qty", "price")):
        page.locator(".bi-docs > li").first.locator(".bi-cols select").nth(n).select_option(field)
        page.wait_for_function("([n, f]) => document.querySelectorAll('.bi-docs > li:first-child .bi-cols select')[n]?.value === f && !document.querySelector('.fi-busy')", arg=[n, field])
    page.wait_for_selector(".bi-docs > li:first-child .bi-lines tbody tr")
    page.locator(".bi-docs > li").first.get_by_role("button", name="Change ABS-W").click()
    page.fill('#coBox [name="price"]', "6.05")
    page.locator("#coBox").get_by_role("button", name="Save").click()
    page.wait_for_selector("#coBox", state="hidden")
    page.get_by_role("button", name="Show what is wrong").first.click()
    page.wait_for_selector(".bi-found")
    assert "6.10 on K-1, but 6.05 was ordered" in page.inner_text(".bi-found")


def test_the_excel_is_given_and_a_message_can_be_changed(seen: Seen) -> None:  # noqa: F811
    from openpyxl import load_workbook

    c = check(seen, name="mail")
    page = seen.go(f"bills/{c}", ".bi-found")
    with page.expect_download() as got:
        page.locator(".head").get_by_role("button", name="Excel").click()
    assert load_workbook(io.BytesIO(Path(got.value.path()).read_bytes())).sheetnames[0] == "Answer"
    page.locator(".switch").get_by_role("link", name="Messages").click()
    page.wait_for_selector(".bi-mails")
    text = page.locator(".bi-mails textarea").first
    assert "Dear Klang Polymer" in text.input_value() and "Nothing is sent from here" in page.inner_text(".bi-lead")
    text.fill("My own words")
    with page.expect_download() as mail:
        page.get_by_role("button", name="Open in my mail program").first.click()
    assert "My own words" in Path(mail.value.path()).read_text(encoding="utf-8")


def test_the_keyboard_is_enough(seen: Seen) -> None:  # noqa: F811
    c = check(seen, name="keys")
    page = seen.go(f"bills/{c}", ".bi-found")
    page.locator(".bi-open").first.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(".bi-more")
    assert page.evaluate("document.activeElement.getAttribute('aria-expanded')") == "true", "the focus stays where it was"
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement === document.querySelectorAll('.bi-open')[1]")
    page.locator(".bi-row .check").first.focus()
    page.keyboard.press("Space")
    page.wait_for_selector(".bi-picked")
    page.locator(".bi-picked").get_by_role("button", name="Agreed").press("Enter")
    page.wait_for_selector(".is-agreed")


@needs_scan
@pytest.mark.parametrize("job", ["Match bills", "Origin file"])
def test_the_example_in_two_presses(seen: Seen, job: str) -> None:  # noqa: F811
    page = seen.go("files", ".bi-card")
    page.locator(".bi-job", has_text=job).get_by_role("button", name="Try with an example").click()
    page.wait_for_selector(".bi-docs", timeout=90_000)
    assert "Invented example" in page.inner_text(".head .lead")
    page.locator(".bi-step .btn").first.click()
    page.wait_for_selector(".bi-found")
    shown = page.inner_text(".bi-sum__m")
    assert shown == ("RM\u00a02,892.00 and CNY\u00a0760.00 look wrong" if job == "Match bills" else "3 of 7 products are ready")
    page.locator(".bi-open").first.click()
    page.wait_for_selector(".bi-more")
    here = seen.here()
    page.locator(".head").get_by_role("button", name="More").click()
    page.get_by_role("menuitem", name="Delete the example and its files").click()
    page.wait_for_selector(".fi-drop")
    names = [f["name"] for f in seen.app.owner.get("/crew/files").json()["files"]]
    assert seen.app.owner.get(f"/crew/bills/{here}").status_code == 404 and "Parts list.xlsx" not in names and "Invoice KP-3301.pdf" not in names


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_it_fits_every_screen(app: Joined, browser: Any, size: tuple[int, int], scheme: str) -> None:  # noqa: F811
    look = Seen(app, browser, viewport={"width": size[0], "height": size[1]}, color_scheme=scheme)
    c = check(look, bill=BILL + RENT + BILL.splitlines()[1] + "\n", name=f"fit {size[0]} {scheme} with a rather long name to see what it does on a small screen")
    for to, wait in ((f"bills/{c}/files", ".bi-docs"), (f"bills/{c}", ".bi-found"), (f"bills/{c}/messages", ".bi-mails"), ("files", ".bi-saved")):
        page = look.go(to, wait)
        if wait == ".bi-found":
            page.locator(".bi-open").first.click()
            page.wait_for_selector(".bi-more")
        page.wait_for_timeout(350)
        assert page.evaluate(LOOKS) == [], (to, size, scheme)
    assert look.wrong == []
    look.window.close()


def test_somebody_who_only_reads_gets_no_buttons_that_change(browser: Any, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("bills-viewer"), patch)
    try:
        ids = [str(made.ben.post("/crew/docs/files", params={"filename": n}, content=d.encode()).json()["id"]) for n, d in (("orders.csv", ORDER), ("invoices.csv", BILL))]
        c = made.ben.post("/crew/bills", json={"files": ids}).json()["id"]
        look = Seen(made, browser)
        look.window.add_cookies([{"name": k, "value": v, "url": made.base} for k, v in made.vic.cookies.items()])
        page = look.go(f"bills/{c}", ".bi-found")
        page.locator(".bi-open").first.click()
        page.wait_for_selector(".bi-more")
        assert page.locator("#page .check, #page .bi-more .btn, #page .head .btn").count() == 0
        page = look.go(f"bills/{c}/files", ".bi-docs")
        assert page.locator("#page select:not([disabled])").count() == 0 and page.locator(".bi-doc b").first.inner_text() == "Orders"
        assert look.wrong == []
        look.window.close()
    finally:
        made.close()
        patch.undo()
