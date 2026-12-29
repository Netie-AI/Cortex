"""Named workers another test left behind must not write into this one.

World already stops mail before it builds (PR #605). Joined did not, so a mail
worker from an earlier app sent first. Two computers routers started two clocks.
A new page used to stay hidden until its fetch (mail /mail/state); WebKit then
never unhid #page. Coming back online used to refresh the whole page and wipe a
flow whose words were just refused. This file fails if those come back.
"""

from __future__ import annotations

import ast
import inspect
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from CortexOS.crew import computers, computers_routes, mail
from tests.crew_joined import Joined
from tests.crew_mail_fake import World


def test_world_and_joined_stop_mail_before_they_build() -> None:
    joined = inspect.getsource(Joined.__init__)
    assert "mail.stop()" in joined.split("create_app(")[0]
    world = inspect.getsource(World.__init__)
    assert "mail.stop()" in world.split("build_mail_router(")[0]


def test_the_computers_router_does_not_start_a_thread_by_itself() -> None:
    src = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "computers_routes.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "build_computers_router":
            text = ast.get_source_segment(src, node) or ""
            assert "Thread(" not in text
            assert "_ensure_clock(" in text
            return
    raise AssertionError("build_computers_router is gone")


def test_two_computers_routers_share_one_clock(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(computers, "_CURRENT", None)
    computers_routes._stop_clock()
    before = {id(t) for t in threading.enumerate() if t.name == "computers"}
    crew = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path), runtime=None)
    computers_routes.build_computers_router(crew)
    computers_routes.build_computers_router(crew)
    try:
        made = [t for t in threading.enumerate() if t.name == "computers" and id(t) not in before]
        assert len(made) == 1
    finally:
        computers_routes.stop_for(tmp_path)


def test_an_empty_forget_does_not_open_a_write(tmp_path: Path) -> None:
    book = computers.Computers(tmp_path)
    mtime = book.path.stat().st_mtime_ns
    book._forget(time.time())
    assert book.path.stat().st_mtime_ns == mtime


def test_a_new_page_is_shown_before_its_fetch_returns() -> None:
    """#page starts hidden. Mail waited on /mail/state; WebKit timed out on mail/{letter} (#648)."""
    ui = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
    show = (ui / "company.js").read_text(encoding="utf-8").split("async function show(")[1].split("function redraw(")[0]
    assert "box.hidden = false" in show.split("pages[r.page].render")[0].split("setTimeout")[0]
    paint = (ui / "co-mail.js").read_text(encoding="utf-8").split("async render(inner, r)")[1].split("async update")[0]
    assert paint.index("inner.append") < paint.index('await api("/mail/state")')
    go = (ui / "shell.js").read_text(encoding="utf-8").split("function go(change")[1].split("/* While a page moves")[0]
    assert "once(" in go.split("skipTransition")[-1]


def test_coming_back_online_does_not_draw_the_page_again() -> None:
    """online fired retry() -> refresh(), which remounted Flows and ate the retry (#631).
    A chat opened without a line still has to read in place (messages.update)."""
    src = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui" / "company.js").read_text(encoding="utf-8")
    retry = src.split("async function retry(")[1].split("setInterval")[0]
    assert "refresh()" not in retry and "show(true)" not in retry
    assert "def?.update" in retry


def test_a_mail_worker_left_by_an_earlier_app_is_gone_before_a_new_joined(tmp_path: Path, monkeypatch: Any) -> None:
    mail.start(9999)
    left = mail._worker
    app = Joined(tmp_path / "crew", monkeypatch, people=False)
    try:
        assert left is not None and not left.is_alive()
    finally:
        app.close()
