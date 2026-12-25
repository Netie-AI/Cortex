"""The Vault page's routes, what is covered in a chat, and a search for planted secrets everywhere."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from CortexOS.crew import llm, signin, signin_routes, vault_client, vault_routes
from CortexOS.crew.config import CrewSettings
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.server import create_app
from tests.crew_fake_vault import FakeVault, fake_vault
from tests.test_crew.conftest import FakeBridge, FakeLLM

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
MAIL_PW, SHOP_KEY, AI_KEY = "plnt-Mail-pw-77xQ", "shpat" + "_0f0f0f0f0f0f0f0f0f0f0f0f0f0fW4rt", "gsk" + "_PLANTEDaikey0123456789zzQ9"
CHAT_PW, DOC_PW, OLD_KEY = "Teh#Tarik2024x", "Nasi!Lemak77y", "gsk" + "_OLDfilekey0123456789abcd"
PLANTED = (MAIL_PW, SHOP_KEY, AI_KEY, CHAT_PW, DOC_PW, OLD_KEY)
MAIL = {"service": "mail", "label": "Office mail", "fields": {"user": "office@kedai.example", "password": MAIL_PW, "host": "imap.kedai.example"}}


class Page:
    """The app with a small OpenVault beside it. Every answer is kept, to be searched."""

    def __init__(self, app: Any, ov: FakeVault, data: Path, asked: FakeLLM) -> None:
        self.app, self.ov, self.data, self.asked = app, ov, data, asked
        self.http = TestClient(app, client=("127.0.0.1", 5555), headers={"sec-fetch-site": "same-origin"})
        self.seen: list[str] = []

    def __call__(self, method: str, path: str, body: Any = None, code: int = 200) -> Any:
        res = self.http.request(method, path, json=body)
        self.seen.append(f"{path} {res.text} {dict(res.headers)}")
        assert res.status_code == code, res.text
        return res.json()


def build(tmp_path: Path, asked: Any) -> Any:
    settings = CrewSettings(data_dir=tmp_path, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
    app = create_app(settings, llm_chat=asked, bridge=FakeBridge())
    if not any(m.cls is vault_routes.Covered for m in app.user_middleware):  # until create_app has the lines itself
        vault_routes.install(app, app.state.crew)
        signin_routes.install(app, app.state.crew)
    return app


@pytest.fixture()
def page(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> Iterator[Page]:
    for name in ("CREW_PROVIDER", "CREW_DMS_SPACE", "CREW_DMS_URL", "GROQ_API_KEY", "CREW_VAULT_LAST_ERROR"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_MODEL": "test/fake-model", "CREW_SIGNIN": "0", "CREW_LIVE_PROBES": "0", "CREW_DATA_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)
    caplog.set_level(logging.DEBUG)
    with fake_vault(monkeypatch, tmp_path) as ov:
        monkeypatch.delenv(vault_client.LINK_FILE_ENV)
        asked = FakeLLM()
        made = Page(build(tmp_path, asked), ov, tmp_path, asked)
        with made.http:
            yield made


def leaks(page: Page, caplog: pytest.LogCaptureFixture) -> list[str]:
    """Where a planted secret can be read: answers, logs, what a model was asked, and every file Crew keeps."""
    texts = [*page.seen, caplog.text, repr([c for c in getattr(page.asked, "calls", [])])]
    found = [f"text: {p[:9]}" for p in PLANTED for t in texts if p in t]
    for path in page.data.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            found += [f"{path.name}: {p[:9]}" for p in PLANTED if p.encode() in raw]
    return found


def test_the_page_from_empty_to_gone(page: Page, caplog: pytest.LogCaptureFixture) -> None:
    helper = page("POST", "/crew/bots", {"name": "Inbox helper"})["id"]
    first = page("GET", "/crew/vault")
    assert first["state"]["ready"] and first["items"] == [] and "Inbox helper" in {h["name"] for h in first["helpers"]}
    made = page("POST", "/crew/vault/add", {**MAIL, "helpers": ["mail"]})["item"]
    assert made["last4"] == MAIL_PW[-4:] and [h["name"] for h in made["helpers"]] == ["Mail page"]
    page("POST", "/crew/vault/add", {"service": "shopify", "label": "", "fields": {"shop": "kedai", "key": SHOP_KEY}})
    page("POST", "/crew/vault/add", {"service": "groq", "label": "AI", "fields": {"key": AI_KEY}})
    who = next(h["id"] for h in first["helpers"] if h["name"] == "Inbox helper")
    got = page("POST", f"/crew/vault/{made['id']}/allow", {"helper": who, "until": "2999-01-01"})["item"]
    grant = next(h for h in got["helpers"] if h["name"] == "Inbox helper")
    assert grant["until"] == "2999-01-01" and helper[:12] in grant["helper"]
    page("POST", f"/crew/vault/{made['id']}/allow", {"helper": "nobody"}, 422)
    page("DELETE", f"/crew/vault/{made['id']}/allow/{grant['id']}")
    assert page("POST", f"/crew/vault/{made['id']}/test", {})["ok"] is True
    page.ov.refuse = "Mailbox did not accept it."
    assert "did not accept" in page("POST", f"/crew/vault/{made['id']}/replace", {"fields": {"password": MAIL_PW + "2"}}, 422)["detail"]
    with vault_client.use("ov:" + made["id"], "mail") as fields:
        assert fields["password"] == MAIL_PW
    assert {u["result"] for u in page("GET", "/crew/vault")["uses"]} == {"used"}
    page("DELETE", f"/crew/vault/{made['id']}")
    page("DELETE", f"/crew/vault/{made['id']}", None, 404)
    said = [(x["action"], x["subject"]) for x in page("GET", "/crew/activity")["items"]]
    assert ("took away from the vault", "Office mail") in said and ("saved in the vault", "Office mail") in said
    assert leaks(page, caplog) == []


def test_locked_is_said_and_nothing_is_kept_elsewhere(page: Page, caplog: pytest.LogCaptureFixture) -> None:
    for turn in ("sealed", "away"):
        page.ov.sealed = True
        if turn == "away":
            page.ov.stop()
        state = page("GET", "/crew/vault")["state"]
        assert state["ready"] is False and "locked" in state["text"]
        assert "locked" in page("POST", "/crew/vault/add", MAIL, 423)["detail"]
        page("POST", "/crew/keys", {"keys": {"GROQ_API_KEY": AI_KEY}})
    assert os.environ.get("GROQ_API_KEY") is None
    assert leaks(page, caplog) == []


def test_old_keys_move_out_of_the_file(page: Page, caplog: pytest.LogCaptureFixture) -> None:
    path = page.data / "keys.json"
    path.write_text(json.dumps({"GROQ_API_KEY": OLD_KEY, "CREW_MODEL": "a/b"}), encoding="utf-8")
    assert page("GET", "/crew/vault")["old_keys"] == ["GROQ_API_KEY"]
    page.ov.refuse = "Groq did not accept this key."
    got = page("POST", "/crew/vault/old-keys/move")
    assert got["moved"] == [] and "did not accept" in got["refused"]["GROQ_API_KEY"]
    assert OLD_KEY in path.read_text(encoding="utf-8"), "a key that was not taken is not lost"
    assert page("POST", "/crew/vault/old-keys/move") == {"moved": ["GROQ_API_KEY"], "refused": {}}
    assert json.loads(path.read_text(encoding="utf-8")) == {"CREW_MODEL": "a/b"}
    assert page("GET", "/crew/keys")["status"]["GROQ_API_KEY"]["configured"] is True
    assert leaks(page, caplog) == []


def test_a_pasted_secret_is_covered_before_anything_keeps_it(page: Page, caplog: pytest.LogCaptureFixture) -> None:
    docs: list[Any] = []

    @page.app.post("/crew/docs/pages")
    async def save(request: Request) -> dict[str, bool]:  # a part that nobody told about secrets
        docs.append(await request.json())
        return {"ok": True}

    page.app.router.routes.insert(0, page.app.router.routes.pop())
    space = page("POST", "/crew/bots", {"name": "Sales"})["id"]
    text = f"the mail password is {CHAT_PW}, and invoice 4111111111111111 is due"
    res = page.http.post(f"/crew/spaces/{space}/messages", json={"text": text})
    assert res.status_code == 200 and res.headers["x-crew-covered"] == "password"
    page.seen.append(res.text)
    kept = page("GET", f"/crew/spaces/{space}/messages")
    assert kept[0]["content"] == "the mail password is [hidden: a password], and invoice 4111111111111111 is due"
    plain = page.http.post(f"/crew/spaces/{space}/messages", json={"text": "hello, call 012-3456789"})
    assert "x-crew-covered" not in plain.headers
    page("POST", "/crew/netie/room", {"text": f"Netie, remember the password: {CHAT_PW}"}, 201)
    page("POST", "/crew/docs/pages", {"blocks": [{"text": f"POS password: {DOC_PW}"}]})
    assert docs == [{"blocks": [{"text": "POS password: [hidden: a password]"}]}]
    asyncio.run(page.app.state.crew.runtime.on_user_message(space, f"password: {CHAT_PW}"))  # not through a page
    assert leaks(page, caplog) == []


def test_the_search_can_fail(page: Page, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import secret_mask

    monkeypatch.setattr(secret_mask, "mask", lambda text, label="": secret_mask.Masked(text, ()))
    space = page("POST", "/crew/bots", {"name": "Sales"})["id"]
    page("POST", f"/crew/spaces/{space}/messages", {"text": f"password: {CHAT_PW}"})
    logging.getLogger("x").info("key %s", AI_KEY)
    found = leaks(page, caplog)
    assert any(f.startswith("crew.db") for f in found) and f"text: {AI_KEY[:9]}" in found


def test_what_takes_a_secret_on_purpose_is_left_alone() -> None:
    for path in ("/crew/vault/add", "/crew/signin/enter", "/crew/keys", "/crew/gather/x/service", "/crew/mail/accounts", "/crew/mail/send", "/crew/company/import", "/crew/spacesuit"):
        assert not vault_routes.WRITTEN.fullmatch(path), path
    for path in ("/crew/spaces/x/messages", "/crew/netie/room", "/crew/netie/known", "/crew/docs/x/y", "/crew/company/notes", "/crew/team/x/y/say", "/crew/bots", "/crew/questions/1"):
        assert vault_routes.WRITTEN.fullmatch(path), path


def test_only_from_this_computer_and_only_this_site(page: Page) -> None:
    far = TestClient(page.app, client=("192.168.1.20", 5555))
    assert far.get("/crew/vault").status_code == 403 and "Sign-in is off" in far.get("/crew/vault").text
    for site in ("cross-site", "same-site"):
        assert page.http.post("/crew/vault/add", json=MAIL, headers={"sec-fetch-site": site}).status_code == 403
    assert page.http.get("/crew/vault", headers={"x-forwarded-for": "10.0.0.9"}).status_code == 403


def test_odd_bodies_do_not_come_back(page: Page) -> None:
    for body in ({"service": "mail"}, {"service": "mail", "fields": MAIL_PW}, {"service": "mail", "fields": [MAIL_PW]}):
        page("POST", "/crew/vault/add", body, 422)
    res = page.http.post("/crew/vault/add", content=f'{{"fields": "{MAIL_PW}'.encode(), headers={"content-type": "application/json"})
    page.seen.append(res.text)
    assert res.status_code == 422 and not any(MAIL_PW in s for s in page.seen)


def test_a_helpers_tool_uses_the_helpers_own_right(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    """Set up may read the shop. A helper that sets it off may not, until a person allows the helper."""
    from CortexOS.crew import company_app

    ref = vault_client.put("shopify", "Our shop", {"shop": "kedai", "key": SHOP_KEY})
    said: list[str] = []

    def tool(name: str, _args: Any, _who: str, _company: str) -> str:
        try:
            with vault_client.use(ref, "connections"):
                said.append("used")
        except vault_client.VaultProblem as exc:
            said.append(str(exc))
        return "done"

    monkeypatch.setattr(company_app, "run_tool", tool)
    space = page("POST", "/crew/bots", {"name": "Sales"})["id"]

    def go(want: int) -> None:
        for queue in (page.asked.manager, page.asked.teammate):
            queue[:] = [LLMResult(text="", tool_calls=[llm.ToolCall("1", "gathered_data", {})]), LLMResult(text="ok")]
        page("POST", f"/crew/spaces/{space}/messages", {"text": "look"})
        until = time.monotonic() + 20
        while len(said) < want and time.monotonic() < until:
            time.sleep(0.05)
        while page.app.state.crew.runtime._space_run.get(space) and time.monotonic() < until:
            time.sleep(0.05)

    go(1)
    assert said == ["Sales may not use this. Allow it on the Vault page."]
    vault_client.allow(ref, vault_client.helper_name("Sales", space), None)
    go(2)
    assert said[1:] == ["used"]
    assert [u["helper"].split(":")[0] for u in vault_client.uses(ref)] == ["Sales", "Sales"]


# -- with sign-in on ----------------------------------------------------------


def test_the_companys_own_ai_key_goes_to_openvault_and_is_spent_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_SIGNIN": "1", "CREW_LIVE_PROBES": "0", "CREW_DATA_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CREW_DEMO_DIRECT", raising=False)
    monkeypatch.setattr(signin, "SCRYPT_N", 2**10)
    with fake_vault(monkeypatch, tmp_path) as ov:
        app = build(tmp_path, FakeLLM())
        base = "http://testserver"
        c = TestClient(app, base_url=base, headers={"origin": base})
        assert c.get("/crew/vault").status_code == 401
        code = app.state.signin.setup_path.read_text(encoding="ascii").strip()
        c.post("/crew/signin/setup", json={"code": code, "name": "Jia Oh", "email": "jia@example.test", "password": "four plain words here"})
        token = c.post("/crew/signin/links", json={"role": "member"}).json()["token"]
        mei = TestClient(app, base_url=base, headers={"origin": base})
        mei.post("/crew/signin/join", json={"token": token, "name": "Mei Tan", "email": "mei@example.test", "password": "four plain words here"})
        for method, path in (("GET", "/crew/vault"), ("POST", "/crew/vault/add"), ("DELETE", "/crew/vault/x"), ("POST", "/crew/vault/join")):
            assert mei.request(method, path, json={}).status_code == 403
        with pytest.MonkeyPatch.context() as m:  # behind the gate the routes have a lock of their own
            m.setattr(signin, "may", lambda *_a: True)
            assert mei.get("/crew/vault").status_code == 403
        assert c.post("/crew/vault/add", json={"service": "groq", "label": "Company key", "fields": {"key": AI_KEY}}).status_code == 200
        shown = c.get("/crew/signin/ai").json()
        assert shown == {"ready": True, "text": "", "keys": [{"label": "Company key", "service_name": "Groq", "last4": AI_KEY[-4:]}]}
        assert [v["key"] for v in ov.values.values()] == [AI_KEY], "it is in OpenVault"
        for model in ("auto", "anthropic/claude-sonnet-5-6", "openvault/auto", "groq/x"):
            assert llm.call_path(model) == llm.PATH_FREEROUTE, "and every call goes to OpenVault to be paid"
        assert not any(AI_KEY in v for v in os.environ.values())
        for path in tmp_path.rglob("*"):
            assert not path.is_file() or AI_KEY.encode() not in path.read_bytes(), path
        assert AI_KEY not in caplog.text
    source = "".join((UI.parent / f).read_text(encoding="utf-8") for f in ("signin.py", "signin_routes.py"))
    assert "AESGCM" not in source and "api_key" not in source and not (UI.parent / "vault.py").exists()


# -- the page's own files -----------------------------------------------------


def test_the_page_is_ascii_and_writes_text_only() -> None:
    for name in ("co-vault.js", "co-vault.css"):
        (UI / name).read_text(encoding="ascii")
    js = (UI / "co-vault.js").read_text(encoding="ascii")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|localStorage|sessionStorage|console\.", js)
