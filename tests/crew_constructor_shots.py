"""Pictures of the Constructor: ``python -m tests.crew_constructor_shots OUT [told|many|five|untold|down|nothing] [1366-light ...]``."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = {"390": (390, 844), "1366": (1366, 650), "1920": (1920, 1080)}
CHROME = Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome")
MORE = {"told": [], "many": ["--things", "400"], "five": ["--things", "5"], "untold": ["--state", "untold"], "down": ["--state", "down"], "nothing": ["--state", "nothing", "--empty"]}


def main() -> None:
    out, state, only = Path(sys.argv[1]), (sys.argv[2:] or ["told"])[0], sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    port = 18871 + list(MORE).index(state)
    server = subprocess.Popen([sys.executable, "-m", "tests.crew_constructor_dev", "--port", str(port), *MORE[state]], stdout=subprocess.PIPE, text=True)
    try:
        assert server.stdout is not None
        server.stdout.readline()
        time.sleep(1.5)  # it says so a moment before it listens
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=str(CHROME) if CHROME.exists() else None, args=["--no-sandbox"])
            for wide, (w, tall) in SIZES.items():
                for scheme in ("light", "dark"):
                    if only and f"{wide}-{scheme}" not in only:
                        continue
                    page = browser.new_context(viewport={"width": w, "height": tall}, color_scheme=scheme, reduced_motion="reduce", has_touch=w < 500).new_page()
                    page.on("pageerror", lambda e: print("ERROR", e))
                    page.on("console", lambda m: m.type == "error" and "404" not in m.text and print("console:", m.text[:200]))

                    def shot(name: str, page=page, wide=wide, scheme=scheme) -> None:
                        page.wait_for_timeout(450)
                        page.screenshot(path=str(out / f"{state}-{name}-{wide}-{scheme}.png"))

                    page.goto(f"http://127.0.0.1:{port}/app#/constructor")
                    page.wait_for_selector(".cr-card, .blank")
                    shot("map")
                    page.evaluate("document.getElementById('page').scrollTop = 520")
                    shot("map-low")
                    page.evaluate("document.getElementById('page').scrollTop = 0")
                    if state in {"told", "many"}:
                        page.locator(".cr-card").nth(2).click()
                        page.wait_for_selector(".cr-about h2")
                        shot("one")
                        page.locator(".cr-idea").first.click()
                        page.wait_for_selector(".fw-card")
                        shot("bench")
                        page.get_by_role("button", name="Try it").click()
                        page.wait_for_selector(".fw-out")
                        shot("tried")
                        page.locator(".fw-card").first.click()
                        page.wait_for_selector(".fw-step .fields")
                        shot("card")
            browser.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
