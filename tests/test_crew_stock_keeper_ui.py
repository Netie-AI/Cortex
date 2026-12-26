"""The store keeper's faults, on a phone and on a desk: the words before saving, and links a finger can hit. Skipped without Chromium."""

from __future__ import annotations

import time
from typing import Any

import pytest

from CortexOS.crew import stock
from tests.test_crew_docs_ui import browser  # noqa: F401
from tests.test_crew_stock_ui import Page, serve  # noqa: F401

WIDE = "(() => { const e = document.getElementById('page'); return e.scrollWidth - e.clientWidth; })()"
SHEET = "(() => { const d = document.querySelector('dialog[open]'); return [...d.querySelectorAll('*')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1); }).map((e) => e.className); })()"
HIGH = "(s) => [...document.querySelectorAll(s)].filter((e) => e.offsetParent).map((e) => Math.round(e.getBoundingClientRect().height))"


@pytest.mark.parametrize("size", [(390, 844), (1280, 800)])
def test_short_is_said_before_saving(browser: Any, serve: Any, size: tuple[int, int]) -> None:  # noqa: F811
    store = stock.start_try("person")
    p = Page(browser, serve.state.base, "stock/orders", viewport={"width": size[0], "height": size[1]}, has_touch=size[0] < 500)
    p.until("document.querySelectorAll('.stk-order').length === 5")
    p.page.click(".stk-order:has-text('Selat Kitchen') >> text=Pick it")  # 90 coconut milk, 24 chilli, 18 tofu, 12 pineapple rings and there are none
    assert p.page.inner_text("dialog[open] .btn--main") != "All of it is picked"
    assert "Still short: " in p.page.inner_text(".stk-will") and "Pineapple rings" in p.page.inner_text(".stk-will")
    assert p.ask(SHEET) == []
    p.shot(f"keeper-pick-{size[0]}")
    p.page.click("dialog[open] >> text=Cancel")
    p.page.click(".stk-order:has-text('Straits Dairy') >> text=It came")  # 180 trays of eggs
    p.page.fill("dialog[open] .stk-came input >> nth=0", "177")
    assert p.page.inner_text("dialog[open] .stk-came + .stk-short") == "3 trays short"
    assert p.page.inner_text("dialog[open] .btn--main") == "Save, 3 trays short"
    p.page.get_by_label("Note about what is short").fill("Three broken")
    assert p.ask(SHEET) == []
    p.shot(f"keeper-came-{size[0]}")
    p.page.click("dialog[open] .btn--main")
    p.until("!!document.querySelector('.stk-shorts')")
    assert "3 trays short: 180 trays ordered, 177 came" in p.page.inner_text(".stk-shorts") and "Three broken" in p.page.inner_text(".stk-shorts")
    assert store.shorts()[0]["short"] == 3 and p.ask(WIDE) <= 1
    p.page.locator(".stk-shorts").scroll_into_view_if_needed()
    p.shot(f"keeper-shorts-{size[0]}")
    p.page.click(".stk-shorts >> text=Text to send")
    assert "came 177, 3 trays short" in p.page.input_value(".stk-send") and p.ask(SHEET) == []
    assert not p.wrong
    p.close()


def test_a_finger_can_hit_the_links_and_damaged_is_kept_aside(browser: Any, serve: Any) -> None:  # noqa: F811
    store = stock.start_try("person")
    now = store.read()
    place, lot, item, qty = next(h for h in now.held if now.places[h[0]]["kind"] == "rack" and h[3] >= 3000)
    p = Page(browser, serve.state.base, f"stock?at={place}", viewport={"width": 390, "height": 844}, has_touch=True).shelves()
    p.until("!!document.querySelector('.stk-story p a')")
    for what in (".stk-lot h3 a", ".stk-story p a"):
        assert min(p.page.evaluate(HIGH, what)) >= 44, what
    p.page.locator(".stk-lot").scroll_into_view_if_needed()
    p.shot("keeper-shelf-390")
    p.page.click(".stk-do >> text=Damaged")
    assert min(p.page.evaluate(HIGH, ".stk-chosen .plain")) >= 44
    p.page.fill(".stk-qty", "2")
    p.page.get_by_label("What is damaged").fill("Dented")
    assert p.page.inner_text("dialog[open] .btn--main").startswith("Keep 2 ") and p.ask(SHEET) == []
    p.shot("keeper-damaged-390")
    p.page.click("dialog[open] .btn--main")
    p.until("!document.querySelector('dialog[open]')")
    time.sleep(0.5)
    assert store.read().damaged == {item: 2000} and store.read().on_hand.get(item, 0) == now.on_hand[item] - 2000 and p.ask(WIDE) <= 1
    p.ask("location.hash = '#/stock'")
    p.page.fill(".stk-ask__in", "can I ship order 2")
    p.page.keyboard.press("Enter")
    p.until("document.querySelector('.stk-say h2')?.textContent.startsWith('No, not all of order 2 for Selat')")
    assert p.ask(WIDE) <= 1 and not p.wrong
    p.shot("keeper-ask-390")
    p.close()
