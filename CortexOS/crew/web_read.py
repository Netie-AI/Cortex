"""Read one public page and keep what it said.

``read(url, by)`` goes through ``gather_page.fetch`` with all its rules, turns the page into clean text and keeps that
text with its address, its time and a hash. So a claim can be looked up in the words as they were read, and a later
reading can say that they changed. A page that refuses (robots.txt, a sign-in, a human check, a code) is
:class:`Refused` with the reason, and nobody tries another way in.

``pace`` keeps requests to one site apart, whoever asks: a chat, research and collecting share it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from CortexOS.crew import gather_page, gather_pdf, web_find, web_store, web_text
from CortexOS.crew.web_store import By, WebError

GAP_S = 2.0
MAX_WORDS = web_text.MAX_TEXT


class Refused(WebError):
    """The page is there, and it is not for us. ``why`` is the reason in one sentence."""


class Pace:
    """When each site may be asked again."""

    def __init__(self) -> None:
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, gap: float, stop: threading.Event | None = None) -> float:
        with self._lock:
            now = time.monotonic()
            at = max(now, self._next.get(host, 0.0))
            self._next[host] = at + gap
            if len(self._next) > 2000:
                self._next = {h: t for h, t in self._next.items() if t > now}
        left = at - now
        if left > 0:
            (stop or threading.Event()).wait(left)
        return max(0.0, left)

    def hold(self, host: str, gap: float) -> None:
        """Nothing to this site for ``gap`` seconds from now: after a restart nobody knows when it was asked last."""
        with self._lock:
            self._next[host] = max(self._next.get(host, 0.0), time.monotonic() + gap)


pace = Pace()


def tour(*, stop: threading.Event | None = None, before: Callable[[str], None] | None = None) -> gather_page.Tour:
    """For pages of any site: 2 seconds between two pages of the same one. Its robots.txt comes with the first page."""

    def gate(url: str) -> float:
        parts = urlsplit(url)
        if before:
            before(url)
        return 0.0 if parts.path == "/robots.txt" else pace.wait(parts.hostname or "", GAP_S, stop)

    return gather_page.Tour(gate)


def words_of(page: gather_page.Page) -> tuple[str, str, dict[str, Any], web_text.Clean | None]:
    """(title, text, what else is known, the page as it was read) from the bytes."""
    kind = page.kind or {".pdf": "application/pdf", ".html": "text/html", ".htm": "text/html"}.get("." + page.name.rsplit(".", 1)[-1].lower(), "")
    if page.data[:5] == b"%PDF-" or kind == "application/pdf":
        try:
            text, problems = gather_pdf.words(page.data)
        except gather_pdf.PdfProblem as exc:
            raise WebError(str(exc)) from exc
        first = next((s.strip() for s in text.split("\n") if len(s.strip()) > 3), page.name)
        return first[:200], text[:MAX_WORDS].strip(), {"kind": "pdf", "notes": problems}, None
    if kind.endswith(".sheet") or page.data[:4] == b"PK\x03\x04":
        raise WebError("This is a workbook, not a page. Bring it in at Set up to use its figures.")
    if kind in {"text/html", "application/xhtml+xml"} or (not kind and b"<" in page.data[:2000]):
        got = web_text.clean(page.data, charset=page.charset, url=page.url)
        if got.refused:
            raise Refused(got.refused)
        about = {"kind": "page", "site": got.site, "date": got.date, "lang": got.lang, "notes": got.notes}
        return got.title or page.name, got.text, about, got
    text = web_text.letters(page.data, page.charset)
    if text.count("\x00") > 2:
        raise WebError("This is not a page with words in it.")
    return page.name, web_text._NOTHING.sub("", text)[:MAX_WORDS].strip(), {"kind": "text", "notes": []}, None


def refusal(exc: gather_page.PageError) -> WebError:
    """A page that says no, or one that is only not there."""
    text = str(exc)
    if "robots.txt" in text:
        return Refused(text)
    for code, why in {"401": "This page asks for a sign-in. Netie does not sign in anywhere.", "402": "This page is behind a payment, so it was not read.", "403": "This page refuses programs, so it was not read.", "429": "This site says it was asked too often, so it was left alone."}.items():
        if f"code {code}," in text:
            return Refused(why)
    return WebError(text)


def read(url: str, by: By, *, job: str = "", allowed: Iterable[str] = (), by_tour: gather_page.Tour | None = None, kind: str = "page") -> tuple[dict[str, Any], web_text.Clean | None]:
    """The page as it is kept, and how it was read. Raises ``NeedsYes``, ``Refused`` or ``WebError`` with one sentence."""
    store = web_store.current()
    url = str(url or "").strip()
    if "://" not in url and "." in url:
        url = "https://" + url
    url = web_find.tidy(url)
    gather_page._split(url)
    if not store.known(url, by.owner):
        web_find.may_go("page", url, by, allowed=allowed, job=job, made_up=by.who.startswith("helper:"))
    line = store.went(kind, url, web_find.host_of(url), by, job=job)
    try:
        page = gather_page.fetch(url, tour=by_tour or tour())
        title, text, about, clean = words_of(page)
        if not text:
            raise WebError((about.get("notes") or ["There are no words on this page."])[0])
    except gather_page.PageError as exc:
        no = refusal(exc)
        store.came(line, str(no))
        raise no from exc
    except WebError as exc:
        store.came(line, str(exc))
        raise
    kept = store.keep_page(url, page.url, title, text, about, by.owner)
    if clean:
        store.meet([u for u, _ in clean.links if web_find.may_open(u)], by.owner)
    store.came(line, "read", kept["id"])
    return kept, clean


def for_helper(url: str, by: By, start: int = 0) -> str:
    page, _ = read(url, by) if not start else (_again(url, by), None)
    web_find._tell(by, "web.read", web_find.host_of(page["url"]))
    text = page["text"][start:]
    cut = text[: web_find.OUT_CHARS - 1300]
    if len(cut) < len(text):
        cut = cut[: cut.rfind("\n", len(cut) // 2) + 1 or len(cut)]
    shown, gone = web_find.machine_free(cut)
    said: dict[str, Any] = {"address": page["url"], "title": "" if web_text.steers(page["title"]) else page["title"], "read_at": page["last_at"][:16], "text": shown}
    if page.get("date"):
        said["date"] = page["date"]
    if page.get("changed_since"):
        said["note"] = f"This page says something else than when it was read on {page['changed_since'][:10]}."
    if page.get("notes"):
        said["notes"] = page["notes"]
    if gone:
        said["left_out"] = f"{gone} lines that were written to steer a program, not for a reader."
    if len(cut) < len(text):
        said["read_on_from"] = start + len(cut)
    return web_find.marked(said)


def _again(url: str, by: By) -> dict[str, Any]:
    """The rest of a page that was read just now comes from what was kept. Nothing goes out for it."""
    url = web_find.tidy(url.strip() if "://" in url else "https://" + url.strip())
    with web_store.current().db() as db:
        row = db.execute("SELECT id FROM pages JOIN page_who ON page = id WHERE (url = ? OR asked = ?) AND owner IN ('', ?) ORDER BY last_at DESC LIMIT 1", (url, url, by.owner)).fetchone()
    return web_store.current().page(row["id"]) if row else read(url, by)[0]


def around(page: dict[str, Any], words: str, room: int = 420) -> dict[str, Any]:
    """The words where they stand, with what stands round them, for the person who pressed a claim."""
    at = web_text.find(page["text"], words)
    head = {k: page.get(k) or "" for k in ("id", "url", "title", "at", "last_at", "date", "site")}
    if at is None:
        return {**head, "found": False, "before": "", "words": words, "after": ""}
    a, b = at
    text = page["text"]
    left = max(0, a - room)
    left = text.find("\n", left, a) + 1 or left if left else 0
    right = min(len(text), b + room)
    end = text.rfind("\n", b, right)
    right = end if right < len(text) and end > b else right
    return {**head, "found": True, "before": ("... " if left else "") + text[left:a], "words": text[a:b], "after": text[b:right] + (" ..." if right < len(text) else "")}
