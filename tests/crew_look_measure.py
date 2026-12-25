"""How fast the screens are, on the machine this runs on.

    python -m tests.crew_look_measure [--rows 500] [--size 1440x900]

Uses the made-up company and a headless Chrome. It prints what it measured and nothing else: first paint,
how far things jumped while loading, the time to change page, and the longest frame while a long list scrolls.
"""

from __future__ import annotations

import argparse
import threading
from typing import Any

from tests.crew_company_fake import serve
from tests.test_crew_shell import chrome

WATCH = """() => { window.jump = 0; window.jumped = []; new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.jump += e.value; window.jumped.push(e.sources.map((s) => (s.node?.className || s.node?.nodeName || "?") + "").slice(0, 3)); } }).observe({ type: "layout-shift", buffered: true }); }"""
SCROLL = """async () => { const box = document.getElementById("page"), end = box.scrollHeight - box.clientHeight, gaps = []; let was = performance.now(), n = 0;
  while (n < 180) { await new Promise(requestAnimationFrame); const t = performance.now(); gaps.push(t - was); was = t; box.scrollTop = end * (++n / 180); }
  gaps.shift(); gaps.sort((a, b) => a - b); return { frames: gaps.length, middle: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * .95)], longest: gaps.at(-1), height: end }; }"""


def measure(rows: int, size: tuple[int, int]) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    server = serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    company = server.RequestHandlerClass.company  # type: ignore[attr-defined]
    for n in range(rows - len(company.rows["tasks"])):
        company.create("tasks", {"title": f"Call customer number {n} about the open order", "status": "todo", "priority": n % 4, "due_on": None, "owner": "me", "account_id": f"A-{n % 6 + 1}"}, "person", 500)
    out: dict[str, Any] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome(), args=["--no-proxy-server"])
        for name in ("today", "tasks", "customers/A-1", "numbers"):
            ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
            page = ctx.new_page()
            page.add_init_script(f"({WATCH})()")
            page.goto(f"{base}/app#/{name}")
            page.wait_for_selector("#page h1")
            page.wait_for_timeout(1500)
            paint = page.evaluate("performance.getEntriesByName('first-contentful-paint')[0]?.startTime")
            out[name] = {"first paint ms": round(paint), "jump": round(page.evaluate("window.jump"), 4), "what jumped": page.evaluate("window.jumped")}
            if name == "tasks":
                out["scroll"] = page.evaluate(SCROLL)
                out["change page ms"] = round(page.evaluate("async () => { const t = performance.now(); location.hash = '#/customers'; while (!document.querySelector('.people')) await new Promise(requestAnimationFrame); return performance.now() - t; }"))
            ctx.close()
        browser.close()
    server.shutdown()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=500)
    ap.add_argument("--size", default="1440x900")
    got = ap.parse_args()
    wide, high = (int(x) for x in got.size.split("x"))
    for name, value in measure(got.rows, (wide, high)).items():
        print(name, value)


if __name__ == "__main__":
    main()
