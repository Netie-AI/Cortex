"""Through the door, as the owner will: set up, take over the old chats with the one button, sign in again from the LAN.

The two addresses are mapped to the rehearsal's own containers. Passwords are made here for the copy only and never printed.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from playwright.sync_api import sync_playwright

NAME, LAN = "https://netie.tailc6ff2e.ts.net:8806", "http://192.168.137.65:8806"
MAP = "--host-resolver-rules=MAP netie.tailc6ff2e.ts.net:8806 team-crew-tls:8806, MAP 192.168.137.65:8806 team-crew-door:8098"
EMAIL = "trial-owner@example.test"


def count(page, path: str, key: str = "items") -> int:
    body = page.evaluate("async (p) => (await (await fetch(p)).json())", path)
    return len(body if isinstance(body, list) else body[key])


def post(page, path: str, data: dict) -> int:
    return page.evaluate("async ([p, d]) => (await fetch(p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(d)})).status", [path, data])


def main() -> None:
    password = secrets.token_urlsafe(18)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[MAP])
        page = browser.new_context(ignore_https_errors=True).new_page()
        page.set_default_timeout(90000)
        page.goto(f"{NAME}/signin")
        code = Path("/data/signin-setup-code.txt").read_text().strip()
        print("SETUP by name", post(page, "/crew/signin/setup", {"code": code, "name": "Trial Owner", "email": EMAIL, "password": password}), flush=True)
        page.goto(f"{NAME}/app")
        before = count(page, "/crew/spaces"), count(page, "/crew/outputs/files")
        button = page.get_by_role("button", name="Make them mine")
        button.wait_for()
        print("BEFORE chats, files", before, "offer:", button.locator("..").inner_text().replace("\n", " "), flush=True)
        with page.expect_navigation():
            button.click()
        page.wait_for_timeout(3000)
        print("AFTER chats, files", (count(page, "/crew/spaces"), count(page, "/crew/outputs/files")), "offer left", page.get_by_role("button", name="Make them mine").count(), flush=True)
        other = browser.new_context().new_page()
        other.set_default_timeout(90000)
        other.goto(f"{LAN}/signin")
        print("SIGN IN from the LAN address", post(other, "/crew/signin/enter", {"email": EMAIL, "password": password}), flush=True)
        other.goto(f"{LAN}/app")
        print("LAN chats, files", (count(other, "/crew/spaces"), count(other, "/crew/outputs/files")), "| a write", post(other, "/crew/company/tasks", {"title": "through the door"}), flush=True)


if __name__ == "__main__":
    main()
