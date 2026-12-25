"""Pictures of the Online page: ``python -m tests.crew_web_shots OUT [few|many|empty]``, light and dark, at 390, 1366 and 1920 px."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = {"390": (390, 844), "1366": (1366, 860), "1920": (1920, 1080)}


def main() -> None:
    out, size = Path(sys.argv[1]), (sys.argv[2:] or ["few"])[0]
    only = sys.argv[3:]  # such as 1366-light
    out.mkdir(parents=True, exist_ok=True)
    port = {"few": 18799, "many": 18798, "empty": 18796, "none": 18795}[size]
    args = ["--empty", "--no-search"] if size == "none" else [f"--{size}"]
    server = subprocess.Popen([sys.executable, "-m", "tests.crew_web_dev", "--port", str(port), *args], stdout=subprocess.PIPE, text=True)  # noqa: S603
    try:
        assert server.stdout is not None
        ids = json.loads(server.stdout.readline())
        pages = {"list": "web", "collect": "web?tab=collect", "out": "web?tab=out"}
        if "research" in ids:
            pages |= {"report": "web/" + ids["research"], "words": "web/" + ids["research"], "table": "web/collect/" + ids.get("big", ids["table"])}
        with sync_playwright() as pw:
            own = Path("/opt/pw-browsers/chromium")
            browser = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox"])
            for wide, (w, tall) in SIZES.items():
                for scheme in ("light", "dark"):
                    if only and f"{wide}-{scheme}" not in only:
                        continue
                    page = browser.new_context(viewport={"width": w, "height": tall}, color_scheme=scheme, reduced_motion="reduce").new_page()
                    page.on("pageerror", lambda e: print("ERROR", e))
                    page.on("console", lambda m: m.type == "error" and print("console:", m.text[:200]))
                    page.goto(f"http://127.0.0.1:{port}/app#/today")
                    page.wait_for_timeout(500)
                    for name, at in pages.items():
                        page.goto(f"http://127.0.0.1:{port}/app#/{at}")
                        page.wait_for_timeout(700)
                        if name == "words":
                            page.locator(".wb-c").nth(1).click()
                            page.wait_for_timeout(500)
                        page.screenshot(path=str(out / f"{size}-{name}-{wide}-{scheme}.png"))
                        over = page.evaluate("[...document.querySelectorAll('.page--web *')].filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.scroll, .wb-tab')).map((e) => e.className || e.tagName).slice(0, 4)")
                        if over:
                            print(size, name, wide, "sticks out:", over)
                        page.keyboard.press("Escape")
                    if size == "few":
                        page.goto(f"http://127.0.0.1:{port}/app#/web")
                        page.wait_for_selector(".wb-q")
                        page.fill(".wb-q", "How many people take the ferry, and what do they pay for it?")
                        page.keyboard.press("Enter")
                        page.wait_for_timeout(6500)
                        page.screenshot(path=str(out / f"{size}-working-{wide}-{scheme}.png"))
                        page.locator("[data-k=stop]").click()
                        page.wait_for_timeout(400)
                    page.context.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(10)


if __name__ == "__main__":
    main()
