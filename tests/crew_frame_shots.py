"""Pictures of the frame of Crew, to be looked at one by one: Home (nothing, 6 things, 60 things, 2 jobs running), Search, the
menu wide and narrow, More, the first minute; at 390x844, 820x1180 and 1440x900; light and dark; business and personal.

    python -m tests.crew_frame_shots OUT_DIR [--only home_jobs]

Needs Playwright and a Chromium (CREW_TEST_CHROME, or Playwright's own). Everything shown is made up.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from tests.crew_frame_dev import READY, RUNNING, chrome, company, install

SIZES = [(390, 844), (820, 1180), (1440, 900)]
STATES = ["home_nothing", "home_6", "home_60", "home_jobs", "search", "menu_wide", "menu_narrow", "more", "first"]


def shoot(browser: Any, base: dict[str, str], out: Path, state: str, size: tuple[int, int], scheme: str, edition: str) -> Path:
    phone = size[0] < 800
    ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme, reduced_motion="reduce", has_touch=phone, is_mobile=size[0] < 500)
    routes: dict[str, Any] = {"jobs": [], "quiet": True, "edition": edition}
    at, wait, mode = "today", "#page .page__in", "full"
    if state == "home_nothing":
        routes["work"] = 0
    elif state in ("home_6", "search", "menu_wide", "menu_narrow", "more"):
        routes["work"] = 6
    elif state == "home_60":
        routes["work"] = 60
    elif state == "home_jobs":
        routes.update(work=6, jobs=[*RUNNING, READY])
    elif state == "first":
        mode, routes["ask"], wait = "empty", True, ".first1__ask"
    if state == "more":
        at = "tools"
    install(ctx, **routes)
    page = ctx.new_page()
    page.goto(f"{base[mode]}/app#/{at}")
    page.wait_for_selector(wait)
    page.wait_for_timeout(700)
    if state == "menu_narrow" and not phone:
        page.click("#railFold")
        page.wait_for_timeout(300)
    if state == "search":
        page.click("#barFind" if phone else "#railFind")
        page.keyboard.type("inv")
        page.wait_for_timeout(500)
    name = out / f"{state}-{size[0]}x{size[1]}-{scheme}-{edition}.png"
    page.screenshot(path=str(name))
    ctx.close()
    return name


def main() -> None:
    from playwright.sync_api import sync_playwright

    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with company() as full, company("empty") as empty, sync_playwright() as p:
        path = chrome()
        browser = p.chromium.launch(**({"executable_path": path} if path else {}))
        for state in [s for s in STATES if not args.only or s == args.only]:
            for size in SIZES:
                for scheme in ("light", "dark"):
                    for edition in ("business", "personal"):
                        print(shoot(browser, {"full": full, "empty": empty}, out, state, size, scheme, edition))
        browser.close()


if __name__ == "__main__":
    main()
