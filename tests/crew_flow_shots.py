"""Pictures of the Flows pages: ``python -m tests.crew_flow_shots OUT [few|many|empty] [1366-light ...]``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = {"390": (390, 844), "1366": (1366, 650), "1920": (1920, 1080)}
CHROME = Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome")


def main() -> None:
    out, size, only = Path(sys.argv[1]), (sys.argv[2:] or ["few"])[0], sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    port = {"few": 18821, "many": 18822, "empty": 18823}[size]
    more = {"few": [], "many": ["--many", "5000"], "empty": ["--empty"]}[size]
    server = subprocess.Popen([sys.executable, "-m", "tests.crew_flow_dev", "--port", str(port), *more], stdout=subprocess.PIPE, text=True, env=os.environ)
    try:
        assert server.stdout is not None
        ids = json.loads(server.stdout.readline())
        base = f"http://127.0.0.1:{port}"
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
                        page.wait_for_timeout(350)
                        page.screenshot(path=str(out / f"{size}-{name}-{wide}-{scheme}.png"))
                        over = page.evaluate("[...document.querySelectorAll('.page--flows *')].filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.scroll, .fw-slides')).map((e) => e.className?.baseVal ?? e.className ?? e.tagName).slice(0, 4)")
                        small = page.evaluate("[...document.querySelectorAll('.page--flows *')].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12).map((e) => e.className || e.tagName).slice(0, 4)")
                        if over or small:
                            print(size, name, wide, scheme, "sticks out:", over, "too small:", small)

                    page.goto(f"{base}/app#/flows")
                    page.wait_for_selector(".fw-say--big, .blank")
                    shot("list")
                    page.goto(f"{base}/app#/flows/things")
                    page.wait_for_selector(".fw-map .fw-thing, .blank")
                    shot("things")
                    if ids:
                        if w > 1000:
                            page.locator(".fw-thing[data-id=customers]").click()
                            page.wait_for_selector(".fw-about header")
                            shot("things-one")
                        for n, flow in enumerate(ids["flows"]):
                            page.goto(f"{base}/app#/flows/{flow}")
                            page.wait_for_selector(".fw-card")
                            shot(f"flow{n}")
                            page.get_by_role("button", name="Try it").click()
                            page.wait_for_selector(".fw-out", timeout=20000)
                            shot(f"tried{n}")
                    page.context.close()
            browser.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
