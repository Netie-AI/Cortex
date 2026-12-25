"""The page "Match bills" in a real browser, wide and on a phone. Skipped without Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.test_crew_billing_ui import fits
from tests.test_crew_bills import BILL, ORDER
from tests.test_crew_joined_ui import Seen, browser  # noqa: F401

DELIVERY = "DO No,PO No,Item code,Qty received,Unit\nDO-1,PO-1,ABS-W,900,kg\n"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    made.owner.put("/crew/company/workspace", json={"edition": "business"}).raise_for_status()
    yield made
    made.close()


@pytest.mark.parametrize("wide", [1280, 390])
def test_from_files_on_this_device_to_what_to_pay(app: Joined, browser: Any, tmp_path: Path, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/bills", ".page--bills h1")
    said = page.inner_text("#page")
    assert "No check yet" in said and "For goods from suppliers." in said and page.locator('#page a[href="#/billing"]').count() == 1
    fits(page, wide)
    got.shot(f"bills-1-empty-{wide}")

    paths = []
    for name, data in (("orders.csv", ORDER), ("deliveries.csv", DELIVERY), ("invoices.csv", BILL)):
        (tmp_path / name).write_text(data, encoding="utf-8")
        paths.append(str(tmp_path / name))
    page.click("text=Choose files")
    page.wait_for_selector(".bi-choose")
    page.set_input_files("#biPick", paths)
    page.wait_for_selector("button:has-text('Start with 3 files')")
    assert page.locator(".bi-choose input:checked").count() == 3, "what was just added is ticked"
    got.shot(f"bills-2-choose-{wide}")
    page.click("button:has-text('Start with 3 files')")
    page.wait_for_selector(".bi-docs")
    fits(page, wide)
    got.shot(f"bills-3-files-{wide}")

    page.click("text=Show what is wrong >> nth=0")
    page.wait_for_selector(".bi-pay")
    pay = page.inner_text(".bi-pay")
    assert "Klang Polymer" in pay and "RM\xa05,400.00" in pay and "in dispute RM\xa090.00" in pay and "Payments already made are not known" in pay, pay
    assert "90.00" in page.inner_text(".bi-sum")
    fits(page, wide)
    got.shot(f"bills-4-wrong-{wide}")
    page.locator(".bi-open").first.click()
    page.wait_for_selector(".bi-sides")
    assert "On the order" in page.inner_text(".bi-sides")
    fits(page, wide)
    got.shot(f"bills-5-one-{wide}")

    page.click(".switch >> text=Messages")
    page.wait_for_selector(".bi-mails textarea")
    assert "6.10" in page.input_value(".bi-mails textarea")
    fits(page, wide)
    got.shot(f"bills-6-messages-{wide}")

    page = got.go("#/bills", ".bi-saved")
    assert "RM\xa090.00 looks wrong" in page.inner_text(".bi-saved")
    page.click("text=Try the made-up example")
    page.wait_for_selector(".bi-docs", timeout=60000)
    assert "Made up. No real company, price or invoice." in page.inner_text(".head")
    page.click("text=Show what is wrong >> nth=0")
    page.wait_for_selector(".bi-pay")
    assert "Made up" in page.inner_text(".head") and page.locator(".bi-paper a").count() == 0
    page.locator(".bi-open").first.click()
    page.wait_for_selector(".bi-sides")
    assert page.locator(".bi-paper a").count() == 0, "a paper of the example is no file of the company, so nothing links to one"
    fits(page, wide)
    got.shot(f"bills-7-example-{wide}")
    assert got.wrong == []


@pytest.mark.parametrize("wide", [1280, 390])
def test_the_two_bill_checks_stand_side_by_side_and_say_which_is_for_what(app: Joined, browser: Any, wide: int) -> None:  # noqa: F811
    got = Seen(app, browser, app.owner, wide)
    page = got.go("#/tools", "#page h1")
    page.wait_for_selector("#page >> text=Goods from suppliers, against orders and deliveries")
    said = page.inner_text("#page")
    assert "Guards, cleaning and other work, against the attendance" in said
    assert 0 < said.index("Match bills") - said.index("Billing check") < 120, "one beside the other"
    fits(page, wide)
    page.locator("#page >> text=Match bills").first.scroll_into_view_if_needed()
    got.shot(f"bills-8-tools-{wide}")
    page = got.go("#/billing", ".bc-drop")
    assert page.locator('#page a[href="#/bills"]').count() == 1
    got.shot(f"bills-9-billing-{wide}")
    assert got.wrong == []


def test_the_page_is_not_offered_without_the_money_right(app: Joined, browser: Any) -> None:  # noqa: F811
    ann = app.ann.get("/crew/signin/me").json()["person"]["id"]
    assert app.owner.patch(f"/crew/signin/people/{ann}", json={"money": False}).status_code == 200
    page = Seen(app, browser, app.ann, 1280).go("#/today", "#rail")
    page.wait_for_selector("body.no-money")
    assert page.locator('#rail a[data-page="bills"]').is_hidden()
