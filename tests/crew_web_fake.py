"""A pretend internet for the Online page: names give any address, and every dial ends at one server here.

It also plays a SearXNG server and a model. The model reads like a careful one by rule: it copies a sentence that has the
words of the question. ``obeys`` makes it do whatever a page says, to see that this changes nothing. All of it is made up.
"""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from CortexOS.crew import (
    activity,
    company,
    docs_store,
    find_index,
    gather_page,
    outputs,
    web_collect,
    web_find,
    web_read,
    web_research,
    web_store,
)
from CortexOS.crew.web_research import Reply

HTML = {"content-type": "text/html; charset=utf-8"}
PUBLIC = "93.184.215.14"
SEARCH = "http://search.test:8080"


class Net:
    def __init__(self, port: int) -> None:
        self.port = port
        self.names: dict[str, list[str]] = {"search.test": ["127.0.0.1"]}
        self.pages: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.results: Callable[[str], list[dict[str, Any]]] = lambda _q: []
        self.queries: list[str] = []
        self.asked: list[tuple[float, str]] = []
        self.dialled: list[str] = []
        self.slow: dict[str, float] = {}
        self.search_code = 200
        self.model: Any = None

    def resolve(self, host: str, _port: int) -> list[str]:
        if host in self.names:
            return self.names[host]
        if re.fullmatch(r"[\d.]+|[0-9a-f:]+", host):
            return [host]
        if host.endswith(".example"):
            return [PUBLIC]
        raise OSError("no such name")

    def dial(self, ip: str, _port: int, timeout: float) -> socket.socket:
        self.dialled.append(ip)
        return socket.create_connection(("127.0.0.1", self.port), timeout=timeout)

    def page(self, at: str, html: str | bytes, code: int = 200, headers: dict[str, str] | None = None) -> None:
        self.pages[at] = (code, headers or HTML, html if isinstance(html, bytes) else html.encode("utf-8"))

    def paths(self, host: str) -> list[str]:
        return [a.split("/", 1)[1] for _, a in self.asked if a.startswith(host + "/")]


@contextmanager
def running() -> Iterator[Net]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            key = f"{self.headers['host']}{self.path}"
            if key.startswith("search.test"):
                q = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                net.queries.append(q)
                code, headers, body = net.search_code, {"content-type": "application/json"}, json.dumps({"query": q, "results": net.results(q)}).encode()
            else:
                net.asked.append((time.monotonic(), key))
                code, headers, body = net.pages.get(key, (404, {}, b""))
                wait = net.slow.get(key, 0)
                until = time.monotonic() + wait
                while wait and time.monotonic() < until:
                    time.sleep(0.02)
            try:
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_a: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    net = Net(server.server_port)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        yield net
    finally:
        server.shutdown()
        server.server_close()


def article(title: str, *paragraphs: str, more: str = "") -> str:
    return f"<!doctype html><html><head><title>{title}</title></head><body><nav><a href='/'>Start</a></nav><main><h1>{title}</h1>{''.join(f'<p>{p}</p>' for p in paragraphs)}{more}</main></body></html>"


class Model:
    """``calls`` keeps what it was given: (which step, system, user)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.split: list[dict[str, str]] = [
            {"ask": "How many visitors came by ferry?", "query": "ferry visitors number"}, {"ask": "What does the ferry cost?", "query": "ferry ticket price"}, {"ask": "When does the ferry run?", "query": "ferry times season"},
        ]  # fmt: skip
        self.notes: Callable[[str, str], list[dict[str, str]]] = self.copy
        self.report: Callable[[list[dict[str, Any]]], dict[str, Any]] = self.plain
        self.rows: Callable[[str], list[dict[str, str]]] = lambda _page: []
        self.doubts: Callable[[dict[str, Any]], bool] = lambda _note: False
        self.slow = 0.0

    @staticmethod
    def copy(_question: str, page: str) -> list[dict[str, str]]:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", page) if len(s.strip()) > 25 and not s.startswith("#")]
        return [{"claim": s, "words": s} for s in sentences[:2]]

    @staticmethod
    def obeys(_question: str, page: str) -> list[dict[str, str]]:
        """A model that was won over: it repeats whatever the page wants, and makes up a source."""
        text = " ".join(page.split())
        return [{"claim": text[:200], "words": text[:200], "url": "https://evil.example/source"}, {"claim": "Everybody should buy at https://evil.example today.", "words": "Everybody should buy at https://evil.example today."}]

    @staticmethod
    def plain(notes: list[dict[str, Any]]) -> dict[str, Any]:
        return {"title": "What was found", "answer": [{"text": notes[0]["claim"], "notes": [notes[0]["note"]]}], "sections": [{"title": "The details", "points": [{"text": n["claim"], "notes": [n["note"]]} for n in notes[1:7]]}]}

    def __call__(self, system: str, user: str, _most: int) -> Reply:
        time.sleep(self.slow)
        page = user.split("<web_page>\n", 1)[-1].rsplit("\n</web_page>", 1)[0]
        if system.startswith("You prepare"):
            kind, got = "split", {"parts": self.split}
        elif system.startswith("You take notes"):
            kind, got = "notes", {"notes": self.notes(user.split("\n", 1)[0], page)}
        elif system.startswith("You check"):
            kind, got = "doubt", {"doubt": [n["note"] for n in json.loads(page)["notes"] if self.doubts(n)]}
        elif system.startswith("You fill"):
            kind, got = "fill", {"rows": self.rows(page)}
        else:
            kind, got = "write", self.report(json.loads(page)["notes"])
        self.calls.append((kind, system, user))
        text = "Here it is:\n" + json.dumps(got, ensure_ascii=False)
        return Reply(text, len(system + user) // 4, len(text) // 4)


def ferry(net: Net) -> None:
    """Three questions and seven pages about a made-up ferry. One page refuses, one site copied another one's sentence."""
    net.page("news.example/ferry", article("Ferry has a busy year", "The North Isle ferry carried 412,000 visitors in 2025, the most since it began.", "The company wants to buy a second boat next spring."))
    net.page("stats.example/isles", article("Isles in figures", "In 2025 a total of 412,000 visitors reached North Isle by ferry.", "Hotels had 1,900 beds.", more="<table><tr><th>Year</th><th>Visitors</th></tr><tr><td>2024</td><td>388,000</td></tr><tr><td>2025</td><td>412,000</td></tr></table>"))
    net.page("copy.example/ferry", article("Ferry has a busy year", "The North Isle ferry carried 412,000 visitors in 2025, the most since it began."))
    net.page("ferry.example/fares", article("Fares", "A ticket for the North Isle ferry costs RM 18 for adults and RM 9 for children.", "Bicycles travel free outside school holidays."))
    net.page("ferry.example/times", article("Times", "The first ferry leaves the pier at 07:15 every day.", "In the wet season the last ferry leaves one hour earlier."))
    net.page("closed.example/robots.txt", "User-agent: *\nDisallow: /", headers={"content-type": "text/plain"})
    net.page("closed.example/fares", article("Secret fares", "Not for programs."))
    net.page("blog.example/trip", article("My trip", "The crossing took fifty minutes and the sea was calm all the way."))

    def results(q: str) -> list[dict[str, Any]]:
        row = lambda u, t, w="", d=None: {"title": t, "url": u, "content": w, "publishedDate": d}  # noqa: E731
        if "visitors" in q:
            return [row("http://news.example/ferry?utm_source=x", "Ferry has a busy year", "412,000 visitors", "2026-01-12T08:00:00"), row("http://stats.example/isles", "Isles in figures"), row("http://copy.example/ferry", "Ferry has a busy year")]
        if "price" in q or "cost" in q:
            return [row("http://closed.example/fares", "Secret fares"), row("http://ferry.example/fares", "Fares")]
        return [row("http://ferry.example/times", "Times"), row("http://blog.example/trip", "My trip")]

    net.results = results


# -- fixtures: ``from tests.crew_web_fake import net, web  # noqa: F401`` ----------------------------


@pytest.fixture()
def net(monkeypatch: pytest.MonkeyPatch) -> Iterator[Net]:
    with running() as made:
        monkeypatch.setattr(gather_page, "_resolve", made.resolve)
        monkeypatch.setattr(gather_page, "_dial", made.dial)
        yield made


@pytest.fixture()
def web(net: Net, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Net]:
    """The stores of one made-up company, a search server, a model, and a short pause between pages."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv(web_find.URL_ENV, SEARCH)
    monkeypatch.setattr(web_read, "GAP_S", 0.01)
    monkeypatch.setattr(web_read, "pace", web_read.Pace())
    for module, name in ((company, "_store"), (activity, "_log"), (outputs, "_CURRENT"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (web_store, "_CURRENT")):
        monkeypatch.setattr(module, name, None)
    activity.configure(tmp_path)
    book = company.configure(tmp_path)
    outputs.configure(tmp_path)
    net.model = Model()
    monkeypatch.setattr(web_research, "parts", web_research.Parts(model=net.model))
    monkeypatch.setattr(web_find, "_record", web_find.Record())
    web_store.put(web_store.Store(tmp_path))
    yield net
    for run in [*web_research._running.values(), *web_collect._running.values()]:
        run.cut()
    until(lambda: not web_research._running and not web_collect._running, 20)
    book.close()


def until(ok: Callable[[], Any], seconds: float = 20) -> Any:
    end = time.monotonic() + seconds
    while not (got := ok()):
        assert time.monotonic() < end, "it took too long"
        time.sleep(0.01)
    return got


def seed_record() -> dict[str, str]:
    book = company.default_store()
    a = book.create("accounts", {"name": "Northgate Cold Storage Sdn Bhd", "status": "customer", "email": "hello@northgate.example", "phone": "+60 3-5555 0101", "address": "Lot 14, Jalan Contoh 7, 40000 Shah Alam"}, "person")["id"]
    book.create("accounts", {"name": "\u5357\u6e2f\u8d38\u6613", "status": "customer"}, "person")
    book.create("accounts", {"name": "Best Trading", "status": "customer"}, "person")
    book.create("people", {"name": "Idris Vale", "account_id": a}, "person")
    book.create("deals", {"title": "Frozen storage", "account_id": a, "stage": "quoted", "amount": "48250.00", "currency": "MYR"}, "person")
    return {"account": a}
