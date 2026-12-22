"""What only shows once docs, jobs and private threads are in one app."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import company_app, hosts, mail, netie_loop, outputs, outputs_routes, pointer_hands, policy
from CortexOS.crew.config import load_settings
from CortexOS.crew.server import create_app


@pytest.fixture(autouse=True)
def _customer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_DMS_SPACE", "space-1")


@pytest.mark.parametrize("name", ["doc_new", "doc_suggest", "start_campaign", "make_video"])
def test_a_private_thread_puts_nothing_where_the_company_reads(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("CREW_SIGNIN", "1")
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
    assert {"doc_find", "doc_read", "doc_new", "doc_suggest", "start_campaign", "make_video", "where_is", "mail_find", "mail_read", "mail_draft"} <= set(company_app.TOOL_NAMES)
    assert company_app.TOOL_NAMES <= set(policy.INTERNAL_TOOLS) | {company_app.FIGURES}


def test_a_private_file_cannot_ride_in_the_companys_mail(tmp_path: Path) -> None:
    files = outputs.prepare(tmp_path)
    outputs.put(files)
    with outputs.private("ann"):
        kept = files._keep("pptx", "Pay review", b"PK", "Netie", "space-1")
    with pytest.raises(mail.MailError, match="private thread"):
        mail.made_file(kept["id"])


def _asks(**headers: str) -> int:
    app = FastAPI()
    app.add_middleware(hosts.Hosts)
    app.post("/x")(lambda: {"ok": True})
    return TestClient(app, base_url="http://192.168.1.5:8806").post("/x", headers={k.replace("_", "-"): v for k, v in headers.items()}).status_code


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({}, 200),  # a program, no browser
        ({"sec_fetch_site": "same-origin", "origin": "http://192.168.1.5:8806"}, 200),
        ({"origin": "http://192.168.1.5:8806"}, 200),  # plain http on the LAN: browsers leave sec-fetch out
        ({"sec_fetch_site": "cross-site", "origin": "https://evil.example"}, 403),
        ({"sec_fetch_site": "same-site"}, 403),
        ({"origin": "https://evil.example"}, 403),
        ({"origin": "null"}, 403),
        ({"sec_fetch_site": "same-origin", "origin": "null"}, 403),
    ],
)
def test_another_sites_page_can_change_nothing(headers: dict[str, str], code: int) -> None:
    assert _asks(**headers) == code


def test_a_yes_is_not_taken_while_a_helper_moves_the_mouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    monkeypatch.setenv("CREW_DMS_SPACE", "")
    monkeypatch.setattr(mail, "start", lambda *_a: None)  # no worker that outlives this test and sends for the next one
    client = TestClient(create_app(load_settings()), base_url="http://127.0.0.1")
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)  # put back after: a press in the next test is the person's again
    with pointer_hands.at_work():
        assert client.post("/crew/confirms/x", json={"approved": True}).status_code == 409
        assert client.post("/crew/confirms/x", json={"approved": False}).status_code == 404  # a no always counts
    assert client.post("/crew/confirms/x", json={"approved": True}).status_code == 404


def test_an_old_slide_maker_is_named_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    said = b'{"error": "spec", "errors": ["slides[0].layout: \'canvas\' not in (\'auto\', \'dashboard\')"]}'
    monkeypatch.setattr(outputs, "_call", lambda *_a, **_k: (422, said, {}))
    with pytest.raises(outputs.OutputError, match="too old to make videos") as caught:
        outputs.slide_pictures({"slides": [{}]})
    assert not caught.value.reasons
