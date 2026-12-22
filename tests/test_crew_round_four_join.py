"""What only shows once docs, jobs and private threads are in one app."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import company_app, netie_loop, outputs, outputs_routes, policy


@pytest.fixture(autouse=True)
def _customer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_DMS_SPACE", "space-1")


@pytest.mark.parametrize("name", ["doc_new", "doc_suggest", "start_campaign", "make_video"])
def test_a_private_thread_puts_nothing_where_the_company_reads(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(netie_loop, "owner_here", lambda: "ann")
    said = company_app.run_tool(name, {"title": "Pay", "text": "secret", "doc": "x", "file_id": "0" * 32}, "Netie")
    assert said.startswith("DENIED") and "private thread" in said


def test_a_private_file_and_its_picture_are_its_owners_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(outputs_routes.build_outputs_router(SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))))
    files = outputs.prepare(tmp_path)
    outputs.put(files)
    with outputs.private("ann"):
        kept = files._keep("pptx", "Pay review", b"PK", "Netie", "space-1")
    (files.root / f"{kept['id']}.jpg").write_bytes(b"jpg")
    (files.root / f"{kept['id']}.spec.json").write_text('{"slides": [{}]}')
    client = TestClient(app)
    for who, code in (("ben", 404), ("", 404), ("ann", 200)):
        monkeypatch.setattr(outputs_routes, "_viewer", lambda who=who: who)
        got = [client.get(f"{kept['url']}{part}").status_code for part in ("", "/picture", "/slides")]
        assert got == [code] * 3, (who, got)


def test_every_new_tool_is_known_to_the_policy() -> None:
    assert {"doc_find", "doc_read", "doc_new", "doc_suggest", "start_campaign", "make_video", "where_is"} <= set(company_app.TOOL_NAMES)
    assert company_app.TOOL_NAMES <= set(policy.INTERNAL_TOOLS) | {company_app.FIGURES}
