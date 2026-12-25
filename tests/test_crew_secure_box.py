"""The secure box: a helper asks, the person answers in a card, the computer types it. The helper and the chat never hold the value.

The computer here is the stand-in of ``test_crew_computers`` with one change: what the box adds (``frame_host``, ``fill_secret``,
``/forget``) is answered by a recorder on the wire, so the test can read exactly what Crew sent.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from CortexOS.crew import (
    companies,
    computers,
    computers_routes,
    computers_tools,
    secure_box,
    secure_box_routes,
    secure_box_tools,
    trail,
)
from CortexOS.crew.netie_brain import ALONE, Person
from tests.crew_fake_vault import FakeVault, fake_vault
from tests.test_crew_computers import ANN, BEN, Stand, stands  # noqa: F401 - the fixture

PASSWORD = "fake-password-for-tests-only"
USER = "ann@shop.example"
CODE = "fake-code-8841"
KEY = "fake-api-key-for-tests-only"
SITE = "login.shop.example"
ME = Person(ALONE, ALONE)


class Wire:
    """Answers what the box adds, remembers every body, passes the rest to the stand-in."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.host, self.kind, self.scheme, self.did = SITE, "", "https", "filled"
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.down = False
        real = computers.Wire.json

        def json_(wire: computers.Wire, method: str, path: str, body: Any = None, *, wait: float = 75) -> dict[str, Any]:
            what = str((body or {}).get("do")) if path == "/do" else path
            if what in {"frame_host", "fill_secret", "/forget"}:
                self.sent.append((what, json.loads(json.dumps(body))))
                if self.down:
                    raise computers.ComputerError("Box 1 does not answer.", 502, "away")
                return {"frame_host": {"host": self.host, "scheme": self.scheme, "kind": self.kind}, "fill_secret": {"did": self.did}, "/forget": {"ok": True}}[what]
            return real(wire, method, path, body, wait=wait)

        monkeypatch.setattr(computers.Wire, "json", json_)

    def filled(self) -> list[dict[str, Any]]:
        return [b for w, b in self.sent if w == "fill_secret"]


class Box:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ov: FakeVault, wire: Wire) -> None:
        self.ov, self.wire, self.tmp, self.who = ov, wire, tmp_path, ME
        self.told: list[tuple[str, str]] = []
        self.crew = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path / "crew"), store=SimpleNamespace(get_space=lambda _s: None))

        async def tell(_crew: Any, space: str, text: str, own: str, who: Person) -> None:
            self.told.append((space, text))

        monkeypatch.setattr(secure_box_routes, "_tell", tell)
        app = FastAPI()
        app.include_router(secure_box_routes.build_secure_box_router(self.crew))
        monkeypatch.setattr(secure_box_routes, "person", lambda: self.who)
        self.app = app
        self.http = TestClient(app, headers={"origin": "http://testserver", "sec-fetch-site": "same-origin", companies.HEADER: companies.current()})

    def tool(self, name: str, /, **args: Any) -> str:
        with trail.in_room("chat1"):
            if name == "request_secret":
                return secure_box_tools.run_tool(name, args, "Stock Helper")
            return secure_box_tools.run_computer(name, args, "Stock Helper", computers_tools.run_tool)

    def ask(self, kind: str = "login", **more: Any) -> str:
        self.tool("computer_see")  # lends the computer
        got = self.tool("request_secret", kind=kind, site="shop.example", reason="to open your orders", ref="e12", **more)
        return str(json.loads(got)["request_id"])

    def answer(self, rid: str, action: str, fields: dict[str, str] | None = None) -> Any:
        return self.http.post(f"/crew/secure-box/requests/{rid}/answer", json={"action": action, "fields": fields or {}})

    def fill(self, rid: str, field: str = "", ref: str = "e12") -> str:
        step: dict[str, Any] = {"do": "fill", "ref": ref, "secret": rid if ":" in rid else f"req:{rid}", **({"field": field} if field else {})}
        return self.tool("computer_do", steps=[step])


@pytest.fixture
def box(stands: list[Stand], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Box]:  # noqa: F811
    monkeypatch.setattr(secure_box, "_BOOK", secure_box.Book())
    with fake_vault(monkeypatch, tmp_path) as ov:
        yield Box(tmp_path, monkeypatch, ov, Wire(monkeypatch))


def _everything(box: Box, value: str) -> list[str]:
    """Where a value could be found: the vault is the only allowed one."""
    hits = []
    for path in box.tmp.rglob("*"):
        if path.is_file() and value.encode() in path.read_bytes() and "openvault" not in path.name:
            hits.append(str(path.name))
    return hits


# -- section 1: request_secret


def test_the_helper_gets_a_request_id_and_the_card_shows_the_real_site(box: Box) -> None:
    box.tool("computer_see")
    got = box.tool("request_secret", kind="login", site="lookalike.example", reason="to open your orders", ref="e12")
    assert list(json.loads(got)) == ["request_id"] and json.loads(got)["request_id"].startswith("sb_")
    [one] = box.http.get("/crew/secure-box/requests?space=chat1").json()["requests"]
    assert one["site"] == SITE and one["site_url"] == f"https://{SITE}" and one["helper"] == "Stock Helper"
    assert one["fields"] == [{"name": "user", "label": "Username or email", "masked": False}, {"name": "password", "label": "Password", "masked": True}]
    assert one["buttons"] == ["save_and_fill", "use_once", "take_over", "cancel"] and one["vault"] == {"state": "ok", "text": ""}
    assert 250 < one["expires_at"] - time.time() <= 300
    assert box.http.get("/crew/secure-box/requests?space=elsewhere").json() == {"requests": []}


@pytest.mark.parametrize(("host", "kind"), [("accounts.google.com", ""), ("appleid.apple.com", ""), ("idmsa.apple.com", ""), ("sub.accounts.google.com", ""), ("login.shop.example", "passkey"), (SITE, "captcha")])
def test_apple_google_passkeys_and_captchas_go_to_take_over(box: Box, host: str, kind: str) -> None:
    box.wire.host, box.wire.kind = host, kind
    box.tool("computer_see")
    assert box.tool("request_secret", kind="login", site=host, reason="x", ref="e1") == secure_box.NEEDS_PERSON
    assert box.http.get("/crew/secure-box/requests").json() == {"requests": []}


def test_a_page_that_is_not_https_or_not_known_is_refused(box: Box) -> None:
    box.tool("computer_see")
    box.wire.scheme = "http"
    assert box.tool("request_secret", kind="login", site="x", reason="x", ref="e1").startswith("refused, because that box is not on an https")
    box.wire.scheme, box.wire.host = "https", "10.0.0.1"
    assert box.tool("request_secret", kind="login", site="x", reason="x", ref="e1").startswith("refused, because")
    box.wire.host, box.wire.down = SITE, True
    assert box.tool("request_secret", kind="login", site="x", reason="x", ref="e1") == "refused, because the computer could not say which site that box is on"
    box.wire.down = False
    assert box.tool("request_secret", kind="cvv", site="x", reason="x", ref="e1").startswith("refused, because the kind")
    assert box.tool("request_secret", kind="login", site="x", reason="x", ref="e1 e2").startswith("refused, because")


def test_idn_hosts_are_compared_as_punycode() -> None:
    assert secure_box.normal_host("https://Bücher.Example:443/x") == "xn--bcher-kva.example"
    assert secure_box.normal_host("shop.example.") == "shop.example"
    assert [secure_box.normal_host(x) for x in ("localhost", "1.2.3.4", "a b.example", "x.example/path", "user@x.example", "")] == [""] * 6


def test_the_reason_is_covered_and_short(box: Box) -> None:
    box.tool("computer_see")
    box.tool("request_secret", kind="login", site="x", ref="e1", reason="use sk-fake0123456789abcdefghijklmnop " + "x" * 400)
    [one] = box.http.get("/crew/secure-box/requests").json()["requests"]
    assert "sk-fake0123" not in one["reason"] and len(one["reason"]) <= 200


# -- section 2: the card


def test_the_card_says_when_openvault_is_locked_or_gone(box: Box) -> None:
    rid = box.ask()
    box.ov.sealed = True
    [one] = box.http.get("/crew/secure-box/requests").json()["requests"]
    assert one["vault"]["state"] == "locked" and "Unlock it on the Vault page" in one["vault"]["text"]
    assert one["disabled"] == ["save_and_fill", "use_once"] and "take_over" in one["buttons"] and "cancel" in one["buttons"]
    answered = box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD})
    assert answered.status_code == 423 and PASSWORD not in answered.text
    box.ov.sealed = False
    box.ov.stop()
    assert box.http.get("/crew/secure-box/requests").json()["requests"][0]["vault"]["state"] == "down"
    assert secure_box.current().seen(rid, ME).state == "open", "nothing was kept, so the person may try again"


def test_only_the_person_asked_sees_and_answers(box: Box) -> None:
    rid = box.ask()
    box.who = Person("p-ben", "Ben")
    assert box.http.get("/crew/secure-box/requests").json() == {"requests": []}
    assert box.answer(rid, "cancel").status_code == 404
    assert box.answer(rid, "use_once", {"user": USER, "password": PASSWORD}).status_code == 404
    box.who = ME
    assert box.answer(rid, "cancel").json() == {"state": "cancelled", "request_id": rid}


def test_a_private_thread_request_belongs_to_its_owner(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import shared

    monkeypatch.setattr(shared, "owner_here", lambda: ANN.id)
    rid = box.ask()
    box.who = BEN
    assert box.answer(rid, "cancel").status_code == 404
    box.who = ANN
    assert box.http.get("/crew/secure-box/requests").json()["requests"][0]["request_id"] == rid
    assert box.answer(rid, "use_once", {"user": USER, "password": PASSWORD}).json()["state"] == "filled"


# -- section 3: the answer


def test_save_and_fill_keeps_only_a_reference_and_types_it_once(box: Box, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    rid = box.ask()
    got = box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD})
    assert got.status_code == 200 and got.json() == {"state": "saved", "request_id": rid}
    assert PASSWORD not in got.text and USER not in got.text
    [(ov_id, held)] = box.ov.values.items()
    assert held["password"] == PASSWORD and held["site"] == SITE and box.ov.grants[ov_id][0]["helper"] == "Stock Helper:chat1"
    assert PASSWORD not in repr(secure_box.current().seen(rid, ME)) and not secure_box.current().seen(rid, ME).memory
    assert box.told == [("chat1", f"The person answered request {rid} in the secure box. Fill it in now with the fill step of computer_do for that request.")]
    assert box.http.get("/crew/secure-box/requests").json() == {"requests": []}, "answered, so the card is gone"

    assert box.fill(rid, "user") == "filled" and box.fill(rid, "password") == "filled"
    assert box.wire.filled() == [{"do": "fill_secret", "ref": "e12", "site": SITE, "value": USER}, {"do": "fill_secret", "ref": "e12", "site": SITE, "value": PASSWORD}]
    again = box.fill(rid, "password")
    assert again == "refused, because it was used already" and len(box.wire.filled()) == 2
    assert [u["result"] for u in box.ov.uses] == ["used", "used"]
    seen = " ".join([got.text, again, *map(str, box.told), caplog.text, json.dumps(computers.current().steps(1))])
    assert PASSWORD not in seen
    assert _everything(box, PASSWORD) == []


def test_use_once_stays_in_memory_and_is_wiped_after_the_fill(box: Box) -> None:
    rid = box.ask("password")
    assert box.answer(rid, "use_once", {"password": PASSWORD}).json()["state"] == "filled"
    assert not box.ov.items and secure_box.current().seen(rid, ME).memory == {"password": PASSWORD}
    assert box.fill(rid) == "filled" and box.wire.filled()[0]["value"] == PASSWORD
    assert secure_box.current().seen(rid, ME).memory == {} and not box.ov.items
    assert box.fill(rid) == "refused, because it was used already" and _everything(box, PASSWORD) == []


def test_a_code_is_never_saved_even_when_asked(box: Box) -> None:
    rid = box.ask("otp")
    assert box.http.get("/crew/secure-box/requests").json()["requests"][0]["buttons"] == ["use_once", "take_over", "cancel"]
    assert box.answer(rid, "save_and_fill", {"code": CODE}).status_code == 422
    assert box.answer(rid, "use_once", {"code": CODE}).json()["state"] == "filled"
    assert not box.ov.items and not [c for c in box.ov.calls if c[1].endswith("items/add")]
    assert box.fill(rid) == "filled" and box.wire.filled()[0]["value"] == CODE and _everything(box, CODE) == []


@pytest.mark.parametrize("name", ["cvv", "CVC", "csc", "card_code", "Card-Code", "cvv2"])
def test_a_card_security_code_is_refused_and_never_stored(box: Box, name: str) -> None:
    rid = box.ask("card")
    got = box.answer(rid, "use_once", {"number": "4111111111111111", name: "123"})
    assert got.status_code == 422 and got.json()["detail"] == "refused, because a card security code is never stored"
    assert "123" not in got.text and secure_box.current().seen(rid, ME).memory == {} and not box.ov.items
    assert box.answer(rid, "save_and_fill", {name: "123"}).status_code == 422


def test_a_card_is_used_once_never_saved_and_has_no_code_box(box: Box) -> None:
    rid = box.ask("card")
    [one] = box.http.get("/crew/secure-box/requests").json()["requests"]
    assert [f["name"] for f in one["fields"]] == ["number", "expiry", "name"] and "save_and_fill" not in one["buttons"]
    assert box.answer(rid, "save_and_fill", {"number": "4111111111111111"}).status_code == 422
    assert box.answer(rid, "use_once", {"number": "4111111111111111", "expiry": "12/30"}).status_code == 200
    assert box.fill(rid) == "filled" and box.fill(rid, "expiry") == "filled" and not box.ov.items


def test_an_api_key_is_saved_for_server_code_and_never_filled(box: Box) -> None:
    rid = box.ask("api_key")
    assert box.http.get("/crew/secure-box/requests").json()["requests"][0]["buttons"] == ["save_and_fill", "take_over", "cancel"]
    assert box.answer(rid, "use_once", {"key": KEY}).status_code == 422
    got = box.answer(rid, "save_and_fill", {"key": KEY})
    assert got.json() == {"state": "saved", "request_id": rid} and list(box.ov.values.values())[0]["key"] == KEY
    assert "never typed into a page" in box.told[0][1] and KEY not in box.told[0][1]
    assert box.fill(rid) == "refused, because an API key is for server code and is never typed into a page"
    [(ov_id, _)] = box.ov.values.items()
    assert box.fill("ov:" + ov_id) == "refused, because there is nothing saved like that for you" and not box.wire.filled()
    assert _everything(box, KEY) == []


def test_one_answer_only_and_five_minutes(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    rid = box.ask("password")
    assert box.answer(rid, "use_once", {"password": PASSWORD}).status_code == 200
    second = box.answer(rid, "use_once", {"password": "fake-other-password-0001"})
    assert second.status_code == 409 and "answered already" in second.json()["detail"]
    late = box.ask("password")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 301)
    assert box.answer(late, "use_once", {"password": PASSWORD}).status_code == 410
    assert box.http.get("/crew/secure-box/requests").json() == {"requests": []}
    assert box.fill(rid) == "refused, because the request ran out" and not box.wire.filled()
    assert secure_box.current().requests[rid].memory == {}, "it is wiped when it runs out"


def test_the_answer_needs_the_right_boxes_and_a_person_at_the_page(box: Box) -> None:
    rid = box.ask()
    for fields in ({}, {"user": USER}, {"user": USER, "password": PASSWORD, "extra": "x"}, {"user": 1, "password": 2}, {"user": USER, "password": ""}):
        got = box.answer(rid, "use_once", fields)  # type: ignore[arg-type]
        assert got.status_code == 422 and PASSWORD not in got.text, fields
    assert box.answer(rid, "dance").status_code == 422
    assert box.http.post(f"/crew/secure-box/requests/{rid}/answer", json={"action": "cancel"}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert box.http.post(f"/crew/secure-box/requests/{rid}/answer", json={"action": "cancel"}, headers={companies.HEADER: "another"}).status_code == 409
    assert box.http.post(f"/crew/secure-box/requests/{rid}/answer", content=b"not json", headers={"content-type": "application/json"}).status_code == 422
    assert secure_box.current().seen(rid, ME).state == "open"
    box.who = Person("p-vic", "Vic", "viewer")
    assert box.answer(rid, "cancel").status_code == 403 and box.http.get("/crew/secure-box/requests").json() == {"requests": []}


def test_cancel_tells_the_helper_and_closes_the_request(box: Box) -> None:
    rid = box.ask()
    assert box.answer(rid, "cancel").json() == {"state": "cancelled", "request_id": rid}
    assert box.told == [("chat1", "refused, because the person cancelled")]
    assert box.fill(rid) == "refused, because the person cancelled"


def test_take_over_is_the_same_as_the_take_button(box: Box) -> None:
    rid = box.ask()
    assert box.answer(rid, "take_over").json() == {"state": "taken_over", "request_id": rid}
    job = computers.current().job_on("box-1")
    assert job is not None and job["taken_by"] == ALONE and box.fill(rid).startswith("refused, because")
    assert not box.wire.filled()


def test_a_take_over_that_fails_leaves_the_request_open(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    rid = box.ask()
    book = computers.current()
    monkeypatch.setattr(book, "take", lambda *_a: (_ for _ in ()).throw(computers.ComputerError("Ben has it already.", 409)))
    assert box.answer(rid, "take_over").status_code == 409 and secure_box.current().seen(rid, ME).state == "open"


# -- section 4: fill


def test_a_fill_for_another_helper_chat_person_or_computer_is_refused(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import shared

    rid = box.ask("password")
    box.answer(rid, "use_once", {"password": PASSWORD})
    with trail.in_room("chat2"):
        assert secure_box_tools.run_computer("computer_do", {"steps": [{"do": "fill", "ref": "e1", "secret": f"req:{rid}"}]}, "Stock Helper", computers_tools.run_tool)== "refused, because you have no computer in this chat"
    with trail.in_room("chat1"):
        assert secure_box_tools.run_computer("computer_do", {"steps": [{"do": "fill", "ref": "e1", "secret": f"req:{rid}"}]}, "Other Helper", computers_tools.run_tool).startswith("refused, because there is no such request")
    monkeypatch.setattr(shared, "owner_here", lambda: "p-ben")
    assert box.fill(rid) == "refused, because this request was made for another person or computer"
    assert not box.wire.filled()
    monkeypatch.setattr(shared, "owner_here", lambda: "")
    assert box.fill("req:nonsense") == "refused, because there is no such request for you"
    assert box.fill(rid, "nosuchbox").startswith("refused, because there is no box called")


def test_a_fill_before_the_answer_is_refused_and_nothing_is_sent(box: Box) -> None:
    rid = box.ask()
    assert box.fill(rid) == "refused, because the person has not answered yet" and not box.wire.filled()


def test_the_computer_can_refuse_and_the_helper_only_hears_it(box: Box) -> None:
    rid = box.ask("password")
    box.answer(rid, "use_once", {"password": PASSWORD})
    box.wire.did = f"refused, because the field is on evil.example, not {SITE}"
    got = box.fill(rid)
    assert got == f"refused, because the field is on evil.example, not {SITE}" and PASSWORD not in got
    box.wire.did = "something else " + PASSWORD
    rid2 = box.ask("password")
    box.answer(rid2, "use_once", {"password": PASSWORD})
    assert box.fill(rid2) == "refused, because the computer did not fill it"


def test_the_value_goes_only_in_the_one_body_to_the_computer(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    rid = box.ask("password")
    box.answer(rid, "use_once", {"password": PASSWORD})
    steps: list[str] = []
    real = computers.Computers.step
    monkeypatch.setattr(computers.Computers, "step", lambda self, job, words, **kw: (steps.append(words), real(self, job, words, **kw))[1])
    out = box.tool("computer_do", steps=[{"do": "fill", "ref": "e12", "secret": f"req:{rid}"}])
    assert out == "filled" and PASSWORD not in "".join(steps) + out
    assert [(w, "value" in b) for w, b in box.wire.sent if w == "fill_secret"] == [("fill_secret", True)]
    assert box.wire.sent[-1][1]["site"] == SITE and set(box.wire.sent[-1][1]) == {"do", "ref", "site", "value"}


def test_fill_steps_run_in_order_with_the_others_and_stop_at_a_refusal(box: Box) -> None:
    rid = box.ask("password")
    box.answer(rid, "use_once", {"password": PASSWORD})
    out = box.tool("computer_do", steps=[{"do": "scroll", "to": "down"}, {"do": "fill", "ref": "e12", "secret": f"req:{rid}"}, {"do": "fill", "ref": "e13", "secret": f"req:{rid}"}, {"do": "scroll", "to": "up"}])
    lines = out.splitlines()
    assert "filled" in lines and "refused, because it was used already" in lines and lines[-1] == "The 1 step after it were not done."


def test_an_item_saved_before_is_filled_through_openvault_for_its_helper_only(box: Box) -> None:
    rid = box.ask()
    box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD})
    [ref] = secure_box.current().saved
    assert box.fill(ref, "password") == "filled" and box.wire.filled()[-1]["value"] == PASSWORD
    assert box.fill(ref, "password") == "filled", "a saved login may be used again, each use is a ticket"
    with trail.in_room("chat1"):
        other = secure_box_tools.run_computer("computer_do", {"steps": [{"do": "fill", "ref": "e1", "secret": ref}]}, "Other Helper", computers_tools.run_tool)
    assert other == "refused, because there is nothing saved like that for you"
    assert len(box.ov.uses) == 2


def test_a_saved_item_whose_site_does_not_match_is_not_filled(box: Box) -> None:
    rid = box.ask()
    box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD})
    [ov_id] = box.ov.values
    box.ov.values[ov_id]["site"] = "evil.example"
    got = box.fill(f"{next(iter(secure_box.current().saved))}", "password")
    assert got == "refused, because the saved item is not bound to this site" and PASSWORD not in got and len(box.wire.filled()) == 0


def test_the_saved_index_holds_references_never_values(box: Box) -> None:
    rid = box.ask()
    box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD})
    index = (box.tmp / "crew" / "secure-box-saved.json").read_text()
    assert next(iter(secure_box.current().saved)) in index and PASSWORD not in index and USER not in index
    assert ((box.tmp / "crew" / "secure-box-saved.json").stat().st_mode & 0o777) == 0o600


def test_the_tools_are_offered_with_fill_and_without_a_computer_nothing(box: Box) -> None:
    names = [s["function"]["name"] for s in secure_box_tools.offered(computers_tools.specs())]
    assert names[-1] == "request_secret" and "computer_do" in names
    do = next(s for s in secure_box_tools.offered(computers_tools.specs()) if s["function"]["name"] == "computer_do")
    assert "fill" in do["function"]["description"] and "secret" in do["function"]["parameters"]["properties"]["steps"]["items"]["properties"]
    assert "fill" not in next(s for s in computers_tools.TOOLS if s["function"]["name"] == "computer_do")["function"]["description"].split("{do: 'ask'")[0].split("drop {hold}")[-1]
    assert secure_box_tools.offered([]) == []
    schema = next(s for s in secure_box_tools.offered(computers_tools.specs()) if s["function"]["name"] == "request_secret")["function"]["parameters"]
    assert schema["properties"]["kind"]["enum"] == ["login", "password", "api_key", "otp", "card"]


# -- forget


def test_forget_is_forwarded_to_the_box_for_the_site(box: Box) -> None:
    box.tool("computer_see")
    got = box.http.post("/crew/secure-box/forget", json={"box": "box-1", "site": "https://Login.Shop.example:443/x"})
    assert got.json() == {"ok": True, "site": SITE} and ("/forget", {"site": SITE}) in box.wire.sent
    assert box.http.post("/crew/secure-box/forget", json={"box": "box-1", "site": "not a site"}).status_code == 422
    assert box.http.post("/crew/secure-box/forget", json={"box": "box-9", "site": SITE}).status_code in {404, 409}
    box.who = Person("p-vic", "Vic", "viewer")
    assert box.http.post("/crew/secure-box/forget", json={"box": "box-1", "site": SITE}).status_code == 403


# -- section 7: give back


def test_give_back_wakes_the_helper_with_exactly_these_words(stands: list[Stand], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    told: list[tuple[str, str]] = []

    async def tell(_crew: Any, space: str, text: str, own: str, who: Person) -> None:
        told.append((space, text))

    monkeypatch.setattr(computers_routes, "_tell", tell)
    with trail.in_room("chat1"):
        computers_tools.run_tool("computer_see", {}, "Stock Helper")
    book = computers.current()
    app = FastAPI()
    crew = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path / "crew"), store=SimpleNamespace(get_space=lambda _s: None))
    app.include_router(computers_routes.build_computers_router(crew, clock=False))
    app.dependency_overrides[computers_routes._me] = lambda: ME
    app.dependency_overrides[computers_routes._writer] = lambda: ME
    http = TestClient(app, headers={"origin": "http://testserver", "sec-fetch-site": "same-origin", companies.HEADER: companies.current()})
    assert http.post("/crew/computers/box-1/give", json={}).status_code == 409 and told == []
    book.take("box-1", ME)
    assert http.post("/crew/computers/box-1/give", json={}).status_code == 200
    assert told == [("chat1", "The person gave the computer back. Look at the page.")]
    assert computers_routes.GAVE_BACK == "The person gave the computer back. Look at the page."


# -- one request, one person; one kept profile per helper and person


def test_a_member_reaches_the_card_and_its_answer() -> None:
    from CortexOS.crew import signin

    assert signin.may("member", "GET", "/crew/secure-box/requests") and signin.may("member", "POST", "/crew/secure-box/requests/sb_x/answer")
    assert not signin.may("viewer", "POST", "/crew/secure-box/requests/sb_x/answer")


def test_a_job_that_no_person_started_asks_nobody(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import signin

    box.tool("computer_see")
    monkeypatch.setattr(signin, "enabled", lambda: True)
    got = box.tool("request_secret", kind="login", site=SITE, reason="x", ref="e12")
    assert got == "refused, because there is no person in this chat to ask; wait until somebody writes here"
    assert secure_box.current().requests == {}


def test_a_saved_sign_in_is_not_filled_for_somebody_else(box: Box) -> None:
    rid = box.ask()
    assert box.answer(rid, "save_and_fill", {"user": USER, "password": PASSWORD}).status_code == 200
    [ref] = secure_box.current().saved
    for owner in ("", BEN.id):
        with pytest.raises(secure_box.SecureError, match="nothing saved like that for you"):
            secure_box.current().redeem(ref, helper="Stock Helper:chat1", space="chat1", box="box-1", owner=owner)


@pytest.mark.parametrize("name", ["website", "other"])
def test_a_sign_in_and_a_single_password_are_filed_the_way_openvault_takes_them(box: Box, name: str) -> None:
    kind, fields, held = ("login", {"user": USER, "password": PASSWORD}, {"user", "password", "site"}) if name == "website" else ("password", {"password": PASSWORD}, {"key", "site"})
    rid = box.ask(kind)
    assert box.answer(rid, "save_and_fill", fields).status_code == 200
    [(ov_id, values)] = box.ov.values.items()
    assert set(values) == held and box.ov.items[ov_id]["service"] == name
    assert box.fill(rid, "password") == "filled" and box.wire.filled()[-1]["value"] == PASSWORD


def test_a_profile_belongs_to_one_helper_and_one_person(box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import signin

    sent: list[str] = []
    book = computers.current()
    monkeypatch.setattr(computers.Wire, "json", lambda _w, _m, path, body=None, **_k: sent.append(str((body or {}).get("key"))) or {})
    rows = {1: ("c1", "Stock", "p-ann"), 2: ("c1", "Stock", "p-ben"), 3: ("c1", "Sales", "p-ann"), 4: ("c2", "Stock", "p-ann"), 5: ("c1", "Stock", "p-ann"), 6: ("c1", "Stock", "")}
    monkeypatch.setattr(book, "_job", lambda n: dict(zip(("company", "who", "owner"), rows[n], strict=True)))
    monkeypatch.setattr(signin, "enabled", lambda: True)
    for n in rows:
        book._use_profile(n, "box-1")
    assert len(set(sent[:4])) == 4 and sent[4] == sent[0] and all(len(k) == 32 for k in sent[:5])
    assert sent[5] == "", "a room several people share keeps no sign-in"
