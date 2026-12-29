"""Named workers another test left behind must not write into this one.

World already stops mail before it builds (PR #605). Joined did not, so a mail
worker from an earlier app sent first. Two computers routers started two clocks.
This file fails if those come back.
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


def test_a_mail_worker_left_by_an_earlier_app_is_gone_before_a_new_joined(tmp_path: Path, monkeypatch: Any) -> None:
    mail.start(9999)
    left = mail._worker
    app = Joined(tmp_path / "crew", monkeypatch, people=False)
    try:
        assert left is not None and not left.is_alive()
    finally:
        app.close()
