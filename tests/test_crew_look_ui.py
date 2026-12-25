"""Crew look 2 in a real browser (crew issue #9): the self-hosted Inter is the font of the page, the More page is one
line a tool, the helpers are not on Home, and every phone page has its title at one size and one left edge.

The made-up company server (tests.crew_company_fake) serves the same ui/ files; the real server is asked for the font
without a session.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import signin
from tests.crew_company_fake import UI
from tests.test_crew_shell import base, browser  # noqa: F401 - fixtures

FONT = "/fonts/inter-latin-wght-normal.woff2"


def test_the_real_server_sends_the_font_without_a_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew.config import load_settings
    from CortexOS.crew.server import create_app

    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CREW_SIGNIN", "1")
    monkeypatch.setenv("CREW_LIVE_PROBES", "0")
    monkeypatch.setenv("CREW_ROUTINES", "0")
    with TestClient(create_app(load_settings())) as c:
        assert c.get("/crew/company/tasks").status_code == 401, "the gate is on"
        for font in signin.FONTS:
            got = c.get(font)
            assert got.status_code == 200 and got.headers["content-type"] == "font/woff2", font
            assert got.content[:4] == b"wOF2" and got.content == (UI / font.lstrip("/")).read_bytes()
        assert c.get("/fonts/other.woff2").status_code == 401, "only the two files are public"
    assert (UI / "fonts" / "OFL.txt").read_text(encoding="utf-8").count("SIL Open Font License") >= 1
    assert f'<link rel="preload" href="{FONT}" as="font" type="font/woff2" crossorigin />' in (UI / "app.html").read_text(encoding="utf-8")


def open_(browser: Any, base: str, width: int, at: str, wait: str, **more: Any) -> Any:  # noqa: F811
    ctx = browser.new_context(viewport={"width": width, "height": 844 if width < 761 else 900}, reduced_motion="reduce", **more)
    ctx.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    page = ctx.new_page()
    page.fonts = []
    page.on("response", lambda r: page.fonts.append((r.status, r.url.split("/fonts/")[-1], r.headers.get("content-type"))) if "/fonts/" in r.url else None)
    page.goto(f"{base}/app#/{at}")
    page.wait_for_selector(wait)
    return page


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_page_is_set_in_the_inter_of_this_server(browser: Any, base: str, scheme: str) -> None:  # noqa: F811
    page = open_(browser, base, 1440, "today", ".brief h1", color_scheme=scheme)
    page.evaluate("document.fonts.ready")
    page.wait_for_function("() => [...document.fonts].some((f) => f.family.includes('Inter Crew') && f.status === 'loaded')")
    assert page.evaluate("getComputedStyle(document.body).fontFamily").startswith('"Inter Crew"')
    assert page.evaluate("document.fonts.check('14px \"Inter Crew\"')")
    assert (200, "inter-latin-wght-normal.woff2", "font/woff2") in page.fonts, page.fonts
    page.context.close()


def test_home_is_the_list_and_more_is_one_line_a_tool(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 390, "today", ".q__b", has_touch=True, is_mobile=True)
    assert page.locator(".counter").count() == 0, "the helpers are in Chat, Home is the list"
    title = page.inner_text(".brief h1")
    assert title.endswith(" to review") and title.split()[0].isdigit(), title
    # Before: about 360 px of greeting, a button and the helpers above it. The made-up server leaves one part out and
    # says so in a line of its own (.home__lost), which is not counted. Since the frame of Jobs that line stands under the list.
    first = page.evaluate("(() => { const top = (s) => document.querySelector(s)?.getBoundingClientRect().top, lost = top('.home__lost'); return top('.q__b') - (lost === undefined || lost > top('.home') ? 0 : top('.home') - lost); })()")
    assert first < 190, f"the first item on a phone is {first} px down"
    page.evaluate("location.hash = '#/tools'")
    page.wait_for_selector(".tool a")
    rows = page.evaluate("[...document.querySelectorAll('.tool')].filter((li) => li.checkVisibility()).map((li) => [li.getBoundingClientRect().height, li.querySelector('a').title, !!li.querySelector('small')])")
    assert rows and all(44 <= h < 46 for h, _, _ in rows), rows
    assert all(t for _, t, _ in rows) and not any(s for _, _, s in rows), "what a tool does is its tooltip, not a second line"
    pin = page.locator(".tool__pin").first
    assert pin.get_attribute("aria-label").startswith("Pin ") and pin.inner_text().strip() == ""
    assert page.evaluate("[...document.querySelectorAll('.tool__pin')].every((b) => b.getBoundingClientRect().width >= 44 && b.getBoundingClientRect().height >= 44)")
    page.fill(".tools__find", "changed")  # only in what Activity does: "Who changed what, and when"
    page.wait_for_function("() => { const shown = [...document.querySelectorAll('.tool')].filter((li) => !li.hidden); return shown.length === 1 && shown[0].dataset.tool === 'activity'; }")
    assert page.inner_text("#page h1") == "More"
    page.context.close()


def test_every_phone_page_has_one_title_size_and_one_left_edge(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 390, "today", ".brief h1", has_touch=True, is_mobile=True)
    seen = {}
    for at, wait, title in (("today", ".brief h1", ".brief h1"), ("tasks", ".r--pick, .r", "#barName"), ("customers", ".page--customers", "#barName"), ("messages", ".ms-who h1", ".ms-who h1")):
        page.evaluate("(h) => { location.hash = '#/' + h; }", at)
        page.wait_for_selector(wait)
        page.wait_for_timeout(300)
        seen[at] = page.evaluate("(s) => { const e = [...document.querySelectorAll(s)].find((x) => x.checkVisibility()), c = getComputedStyle(e), r = document.createRange(); r.selectNodeContents(e); return [Math.round(r.getBoundingClientRect().left), c.fontSize, c.fontWeight]; }", title)
    assert set(map(tuple, seen.values())) == {(52, "20px", "600")}, seen  # beside the tile that opens the other Netie apps, which stands at 16
    page.context.close()
