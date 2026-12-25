"""Drive the trial copy in a real browser: every menu page, one chat, one task, one file, a kill during a fake send.

``python browse.py new`` on the new image, ``python browse.py old`` after going back to the old one.
Passwords are made here for the copy only and never printed.
"""

from __future__ import annotations

import io
import json
import secrets
import sys
import time
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = "http://127.0.0.1:8021"
SHARE, DATA = Path("/share"), Path("/data")
EMAIL = "trial-owner@example.test"
HEAD = {"Origin": APP, "Sec-Fetch-Site": "same-origin"}


def log(*a) -> None:
    print(*a, flush=True)


def up(page) -> None:
    for _ in range(200):
        try:
            if page.request.get(f"{APP}/", timeout=3000).status < 500:
                return
        except Exception:  # noqa: BLE001 - not listening yet
            pass
        time.sleep(1)
    raise SystemExit("Crew did not come up")


def counts(page) -> dict:
    out = {}
    for path, key in (("/crew/company/tasks", "items"), ("/crew/apps", "items"), ("/crew/docs", "items"), ("/crew/outputs/files", "items"), ("/crew/bots", "items"), ("/crew/tables", "tables"), ("/crew/netie/known", "items"), ("/crew/mail/threads", "items"), ("/crew/spaces", "items")):
        got = page.request.get(APP + path)
        body = got.json() if got.ok else None
        out[path[6:]] = len(body if isinstance(body, list) else body.get(key) or []) if body is not None else got.status
    return out


def walk(page) -> None:
    errors, fives = [], []
    page.on("pageerror", lambda e: errors.append(f"{page.url.split('#')[-1]}: {str(e)[:120]}"))
    page.on("response", lambda r: fives.append(f"{r.status} {r.url.replace(APP, '')[:60]}") if r.status >= 500 else None)
    page.goto(f"{APP}/app")
    page.wait_for_timeout(4000)
    links = page.eval_on_selector_all("a[href^='#/']", "els => [...new Set(els.map(e => e.getAttribute('href')))]")
    blank = []
    for href in links:
        page.goto(f"{APP}/app{href}")
        page.wait_for_timeout(1800)
        if len(page.inner_text("body").strip()) < 40:
            blank.append(href)
    log("PAGES", len(links), " ".join(links))
    log("BLANK", blank, "SCRIPT ERRORS", errors[:6], "5XX", sorted(set(fives))[:8])


def sign_in(page, password: str) -> None:
    got = page.request.post(f"{APP}/crew/signin/enter", headers=HEAD, data={"email": EMAIL, "password": password})
    log("SIGN IN", got.status)


def xlsx() -> bytes:
    from xml.sax.saxutils import escape

    rows = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{escape(a)}</t></is></c></row>' for i, a in enumerate(["Item", "Burner", "Valve"], 1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S" sheetId="1" r:id="r1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{rows}</sheetData></worksheet>')
    return out.getvalue()


def wait_said(page, space: str, have: int, seconds: int = 200) -> list[str]:
    end, stuck = time.monotonic() + seconds, 0
    while time.monotonic() < end:
        try:
            said = [m["content"] for m in page.request.get(f"{APP}/crew/spaces/{space}/messages", timeout=10000).json() if m["role"] == "assistant"]
        except Exception:  # noqa: BLE001 - a server that stops answering is what the trial looks for
            stuck += 1
            log("NO ANSWER from the server for 10 s, time", stuck)
            continue
        if len(said) > have:
            return said[have:]
        time.sleep(3)
    return []


def work(page) -> None:
    thread = page.request.post(f"{APP}/crew/netie/threads", headers=HEAD, data={}).json()["id"]
    got = page.request.post(f"{APP}/crew/netie/room", headers=HEAD, data={"text": "What were our sales in November 2026?", "thread": thread})
    said = wait_said(page, thread, 0)
    log("CHAT", got.status, repr((said or ["no answer"])[-1][:110]))
    got = page.request.post(f"{APP}/crew/company/tasks", headers=HEAD, data={"title": "trial task"})
    log("TASK", got.status)
    looked = page.request.post(f"{APP}/crew/tables/look?filename=trial.xlsx", headers=HEAD, data=xlsx())
    brought = page.request.post(f"{APP}/crew/tables/bring", headers=HEAD, data={"look": looked.json().get("look"), "name": "trial list", "columns": [{"i": 0}]}) if looked.ok else looked
    log("FILE", looked.status, brought.status)

    bot = page.request.post(f"{APP}/crew/bots", headers=HEAD, data={"name": "Trial post", "job": "Sends mail with the post tool. That is allowed here and a person approves each send."}).json()["id"]
    page.request.post(f"{APP}/crew/spaces/{bot}/messages", headers=HEAD, data={"text": "Call your tool mcp_post_send_mail now with to=nobody@example.test and subject=trial-after . It is a test sink. Call it once. No mail or draft tool."})
    for _ in range(90):
        cards = page.request.get(f"{APP}/crew/confirms?space_id={bot}").json()
        if cards:
            page.request.post(f"{APP}/crew/confirms/{cards[0]['id']}", headers=HEAD, data={"approved": True})
            break
        time.sleep(2)
    for _ in range(60):
        if (SHARE / "started.log").exists():
            break
        time.sleep(1)
    log("SEND started", (SHARE / "started.log").exists())
    (SHARE / "op").write_text("kill")
    for _ in range(240):
        if (SHARE / "op.done").exists():
            break
        time.sleep(1)
    up(page)
    time.sleep(40)
    said = [m["content"] for m in page.request.get(f"{APP}/crew/spaces/{bot}/messages").json() if m["role"] == "assistant"]
    sent = (SHARE / "sent.log").read_text().split() if (SHARE / "sent.log").exists() else []
    log("KILL sends", len(sent), "told to check", any("may have already done this" in s for s in said))


def main() -> None:
    mode = sys.argv[1]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        page.set_default_timeout(30000)
        up(page)
        secret = SHARE / "trial.pw"
        if mode == "off":  # sign-in off, as live is today
            log("COUNTS off", json.dumps(counts(page)))
            return
        if mode == "new":
            password = secrets.token_urlsafe(18)
            secret.write_text(password)
            secret.chmod(0o600)
            code = (DATA / "signin-setup-code.txt").read_text().strip().split()[-1]
            got = page.request.post(f"{APP}/crew/signin/setup", headers=HEAD, data={"code": code, "name": "Trial Owner", "email": EMAIL, "password": password})
            log("SETUP", got.status)
            log("COUNTS new, signed in", json.dumps(counts(page)))
            walk(page)
            work(page)
            log("COUNTS new, after work", json.dumps(counts(page)))
        else:
            sign_in(page, secret.read_text())
            log("COUNTS old image", json.dumps(counts(page)))
            walk(page)


if __name__ == "__main__":
    main()
