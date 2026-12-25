"""Messages to a phone: what leaves is empty and signed, it goes to a push service and nowhere else, and it rings once for the right person."""

from __future__ import annotations

import base64
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

from CortexOS.crew import care, jobs, phone_push, questions, yourdata
from CortexOS.crew.netie_brain import Person
from tests.test_crew_signin import (  # noqa: F401 - app and env are fixtures
    app,
    env,
    join,
    make,
    me,
    owner_of,
)

APPLE = "https://web.push.apple.com/QGuQyavXutnMXxPmqIBcAE"
GOOGLE = "https://fcm.googleapis.com/fcm/send/abc:APA91"
DAY = datetime(2026, 12, 25, 4, 0, tzinfo=timezone.utc)  # noon in Singapore
NIGHT = datetime(2026, 12, 25, 16, 30, tzinfo=timezone.utc)  # half past midnight there


class Service:
    """The push services, as far as this machine can see them."""

    def __init__(self) -> None:
        self.got: list[tuple[str, dict[str, Any]]] = []
        self.code: int | Exception = 201

    def __call__(self, url: str, **how: Any) -> httpx.Response:
        self.got.append((url, how))
        if isinstance(self.code, Exception):
            raise self.code
        return httpx.Response(self.code)


@pytest.fixture()
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    one = Service()
    monkeypatch.setattr(phone_push.httpx, "post", one)
    monkeypatch.setattr(phone_push.Phones, "start", lambda self: None)  # every test looks round by itself
    return one


@pytest.fixture()
def board(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    monkeypatch.setattr(jobs, "current", lambda: SimpleNamespace(board=SimpleNamespace(listing=lambda _me: {"jobs": cards, "counts": {}})))
    return cards


def on(c: TestClient, endpoint: str = APPLE, **more: Any) -> httpx.Response:
    return c.put("/crew/push", json={"on": True, "subscription": {"endpoint": endpoint, "keys": {"p256dh": "x", "auth": "y"}}, "tz": "Asia/Singapore", **more})


def looks(app: Any, service: Service) -> Any:  # noqa: F811
    """The part that looks round, at two moments: something was seen, and it still waits."""
    phones = phone_push.Phones(app.state.crew, send=service)

    def look(clock: datetime = DAY) -> int:
        before = len(service.got)
        phones.look(1000.0 + look.n, clock)
        phones.look(1000.0 + look.n + phone_push.GRACE_S, clock)
        look.n += 10_000
        return len(service.got) - before

    look.n = 0.0  # type: ignore[attr-defined]
    look.phones = phones  # type: ignore[attr-defined]
    return look


def ask(app: Any, words: str = "Which price list counts?") -> tuple[str, dict[str, Any]]:  # noqa: F811
    crew = app.state.crew
    space = crew.store.create_space("Office")["id"]
    row = questions.store_for(crew.settings.data_dir).ask(space, "Office", {"question": words, "options": [{"label": "Old"}, {"label": "New"}]})
    return space, row


def test_what_leaves_is_empty_and_signed_for_that_service_only(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    shown = owner.get("/crew/push").json()
    assert shown["can"] is True and shown["on"] is False and shown["kinds"] == {"question": True, "approval": True, "ready": True}
    got = on(owner)
    assert got.status_code == 200 and got.json()["on"] is True and got.json()["reached"] is True
    (url, how), = service.got
    assert url == APPLE and how["content"] == b"" and how["follow_redirects"] is False
    assert set(how["headers"]) == {"Authorization", "TTL", "Urgency", "Topic"}, "nothing else goes along"
    scheme, _, rest = how["headers"]["Authorization"].partition(" ")
    parts = dict(p.strip().split("=", 1) for p in rest.split(","))
    head, body, mark = parts["t"].split(".")

    def raw(text: str) -> bytes:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

    claims = json.loads(raw(body))
    assert scheme == "vapid" and json.loads(raw(head)) == {"typ": "JWT", "alg": "ES256"}
    assert claims["aud"] == "https://web.push.apple.com" and claims["sub"] == "https://netie.ai" and set(claims) == {"aud", "exp", "sub"}
    assert parts["k"] == shown["key"] and len(raw(parts["k"])) == 65
    signed = raw(mark)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw(parts["k"]))
    key.verify(encode_dss_signature(int.from_bytes(signed[:32], "big"), int.from_bytes(signed[32:], "big")), f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/x1", "https://127.0.0.1/x1", "https://169.254.169.254/latest", "https://evil.example/x1", "https://web.push.apple.com.evil.example/x1",
    "https://web.push.apple.com@evil.example/x1", "https://user:pw@web.push.apple.com/x1", "https://web.push.apple.com:8443/x1", "https://push.apple.com/", "https://evilpush.apple.com.example/x",
    "https://xpush.apple.com/x1", "https://fcm.googleapis.com.evil.example/x1", "https://notfcm.googleapis.com/x1", "file:///etc/passwd", "//web.push.apple.com/x1", "https://web.push.apple.com\\@evil.example/x1",
    "https://web.push.apple.com/x\n1", "https://web.push.apple.com/ x", "https://\u0461eb.push.apple.com/x1", "https://[::1]/x1", "", None, 7, ["https://web.push.apple.com/x1"], "https://web.push.apple.com/" + "x" * 3000,
])  # fmt: skip
def test_an_address_that_is_no_push_service_is_never_asked(app: Any, service: Service, endpoint: Any) -> None:  # noqa: F811
    owner = owner_of(app)
    got = owner.put("/crew/push", json={"on": True, "subscription": {"endpoint": endpoint}})
    assert service.got == [] and owner.get("/crew/push").json()["on"] is False
    assert got.status_code == (200 if endpoint is None else 422)
    phones = phone_push.Phones(app.state.crew, send=service)
    if isinstance(endpoint, str):  # also when it stands in the file already
        phones._rows("INSERT INTO phones (endpoint, person, at) VALUES (?, ?, '')", (endpoint, me(owner)["id"]))
        assert phones.ring(me(owner)["id"]) == 0 and service.got == []


@pytest.mark.parametrize("endpoint", [APPLE, GOOGLE, "https://updates.push.services.mozilla.com/wpush/v2/gAAA", "https://wns2-sg2p.notify.windows.com/w/?token=BQY", "https://web.push.apple.com:443/x1"])
def test_the_four_services_are_known(endpoint: str) -> None:
    assert phone_push.service(endpoint)


def test_it_rings_once_for_each_thing_and_only_when_it_still_waits(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    space, first = ask(app, "The first?")
    on(owner)
    look = looks(app, service)
    assert look() == 0, "what waited when the phone was switched on is on the screen already"
    kept = questions.store_for(app.state.crew.settings.data_dir)
    second = kept.ask(space, "Office", {"question": "The second?", "options": [{"label": "A"}, {"label": "B"}]})
    look.phones.look(5000.0, DAY)
    assert len(service.got) == 1, "somebody in front of the app has a moment to answer"
    assert look() == 1 and look() == 0 and look() == 0
    kept.skip(second["id"]) if hasattr(kept, "skip") else kept._write("UPDATE questions SET state = 'skipped' WHERE id = ?", (second["id"],))
    ask(app, "One")
    ask(app, "Two")
    assert look() == 1, "two things at once ring once"
    assert phone_push.Phones(app.state.crew, send=service).look(9.9e6, DAY) is None and len(service.got) == 3, "and a restart does not ring for them again"


def test_answered_in_time_does_not_ring(app: Any, service: Service, board: list[dict[str, Any]]) -> None:  # noqa: F811
    owner = owner_of(app)
    on(owner)
    look = looks(app, service)
    board.append({"id": "j1", "state": "needs_you", "asks": [{"kind": "question", "step": "a", "card": {"id": "q1"}}], "by": {"id": me(owner)["id"]}})
    look.phones.look(0.0, DAY)
    board.clear()
    look.phones.look(phone_push.GRACE_S + 5, DAY)
    assert len(service.got) == 1


def test_a_job_rings_for_whoever_asked_for_it(app: Any, service: Service, board: list[dict[str, Any]]) -> None:  # noqa: F811
    owner = owner_of(app)
    ben = join(app, owner, "member", "Ben Lim")
    on(owner, APPLE)
    on(ben, GOOGLE)
    service.got.clear()
    look, mine = looks(app, service), {"by": {"id": me(ben)["id"]}, "asks": []}
    for state, rings in (("planning", 0), ("plan", 1), ("working", 0), ("needs_you", 1), ("checking", 0), ("ready", 1), ("done", 0), ("stopped", 0)):
        board[:] = [{"id": "j1", "state": state, "ended_at": "2026-12-25T04:00:00+00:00", "changed_at": "1", **mine}]
        assert look() == rings, state
    assert {url for url, _ in service.got} == {GOOGLE}
    board[:] = [{"id": "j1", "state": "ready", "ended_at": "2026-12-25T05:00:00+00:00", **mine}]
    assert look() == 1, "made again after a comment, it is ready again"


def test_quiet_hours_wait_and_kinds_that_are_off_do_not_ring(app: Any, service: Service, board: list[dict[str, Any]]) -> None:  # noqa: F811
    owner = owner_of(app)
    on(owner, kinds={"question": True, "approval": True, "ready": False}, quiet={"from": "22:00", "to": "07:00"})
    look, mine = looks(app, service), {"by": {"id": me(owner)["id"]}}
    board[:] = [{"id": "j1", "state": "ready", "ended_at": "1", **mine}]
    assert look() == 0, "ready jobs are off"
    board[:] = [{"id": "j2", "state": "needs_you", "asks": [{"kind": "approval", "step": "", "card": {"id": "c1"}}], **mine}]
    assert look(NIGHT) == 0 and look(NIGHT) == 0
    assert look(DAY) == 1, "it still waits in the morning"
    assert owner.get("/crew/push").json()["kinds"] == {"question": True, "approval": True, "ready": False}


@pytest.mark.parametrize(("at", "begins", "ends", "is_quiet"), [("23:10", "22:00", "07:00", True), ("06:59", "22:00", "07:00", True), ("07:00", "22:00", "07:00", False), ("12:00", "22:00", "07:00", False), ("13:30", "13:00", "14:00", True), ("14:00", "13:00", "14:00", False), ("03:00", "00:00", "00:00", False)])
def test_quiet_hours_go_over_midnight(at: str, begins: str, ends: str, is_quiet: bool) -> None:
    assert phone_push.quiet(datetime.strptime(at, "%H:%M"), begins, ends) is is_quiet


@pytest.mark.parametrize("hours", [{"from": "25:00", "to": "07:00"}, {"from": "9", "to": "07:00"}, {"from": "22:00", "to": "7:00 am"}])
def test_hours_that_are_none_are_refused(app: Any, service: Service, hours: dict[str, str]) -> None:  # noqa: F811
    assert on(owner_of(app), quiet=hours).status_code == 422 and service.got == []


def test_who_may_not_read_it_is_not_told_that_there_is_something(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    viewer, ben = join(app, owner, "viewer", "Vic Tan"), join(app, owner, "member", "Ben Lim")
    assert on(viewer).status_code == 403
    assert on(ben, GOOGLE).status_code == 200
    service.got.clear()
    assert owner.patch(f"/crew/signin/people/{me(ben)['id']}", json={"money": False}).status_code == 200
    assert ben.get("/crew/push").json() == {"can": False}
    ask(app)
    look = looks(app, service)
    assert look() == 0 and look.phones._rows("SELECT * FROM phones") == [], "without the right the phone is forgotten"


def test_a_person_sets_only_their_own(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    ben = join(app, owner, "member", "Ben Lim")
    on(owner)
    assert ben.get("/crew/push").json()["on"] is False
    ben.put("/crew/push", json={"on": False, "subscription": {"endpoint": APPLE}})
    assert owner.get("/crew/push").json()["on"] is True
    on(ben, APPLE)  # the same phone, handed over: it rings for whoever switched it on last
    assert owner.get("/crew/push").json()["on"] is False and ben.get("/crew/push").json()["on"] is True


def test_a_phone_that_is_gone_is_taken_off_and_a_service_that_is_down_is_asked_again_later(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    on(owner, APPLE)
    on(owner, GOOGLE)
    service.got.clear()
    look = looks(app, service)
    ask(app)
    service.code = httpx.ConnectError("no route")
    phones = look.phones
    phones.look(0.0, DAY)
    phones.look(20.0, DAY)
    assert len(service.got) == 2
    phones.look(40.0, DAY)
    assert len(service.got) == 2, "not asked every ten seconds while nobody answers"
    service.code = 201
    phones.look(90.0, DAY)
    assert len(service.got) == 4, "and it still rings once somebody does"
    ask(app, "Another?")
    service.code = 410
    phones.look(200.0, DAY)
    phones.look(230.0, DAY)
    assert owner.get("/crew/push").json()["on"] is False, "the service does not know these phones any more"


def test_the_key_is_made_once_and_nobody_else_can_read_it(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    folder = Path(app.state.crew.settings.data_dir)
    first = owner.get("/crew/push").json()["key"]
    assert phone_push.Phones(app.state.crew).public() == first
    on(owner)
    if os.name == "posix":
        assert all(stat.S_IMODE((folder / n).stat().st_mode) == 0o600 for n in ("push-key.pem", "push.db"))
    text = json.dumps(owner.get("/crew/push").json())
    assert "PRIVATE" not in text and APPLE not in text


def test_the_other_pages_know_of_it(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    ben = join(app, owner, "member", "Ben Lim")
    assert not any("Phone messages" in s["name"] for s in owner.get("/crew/data").json()["services"])
    on(ben)
    said = next(s for s in owner.get("/crew/data").json()["services"] if "Phone messages" in s["name"])
    assert said["name"] == "Phone messages, through Apple" and "No words" in said["what"]
    assert "push.db" in care.DATABASES and "push.db" in yourdata.LEFT_OUT
    who = me(ben)
    assert owner.post(f"/crew/data/people/{who['id']}/delete", json={"name": who["name"]}).status_code == 200
    assert phone_push.Phones(app.state.crew)._rows("SELECT * FROM phones") == []


def test_switched_off_for_a_copy_it_offers_and_does_nothing(app: Any, service: Service, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    owner = owner_of(app)
    monkeypatch.setenv("CREW_PUSH", "0")
    assert owner.get("/crew/push").json() == {"can": False} and on(owner).status_code == 404 and service.got == []


def test_without_sign_in_there_is_one_person(env: pytest.MonkeyPatch, tmp_path: Path, service: Service) -> None:  # noqa: F811
    env.setenv("CREW_SIGNIN", "0")
    made = make(tmp_path)
    with TestClient(made) as c:
        assert on(c).json()["on"] is True
        ask(made)
        assert looks(made, service)() == 1


def test_a_private_thread_rings_only_for_its_person(app: Any, service: Service) -> None:  # noqa: F811
    owner = owner_of(app)
    ben = join(app, owner, "member", "Ben Lim")
    thread = ben.post("/crew/netie/threads").json()["id"]
    on(owner, APPLE)
    on(ben, GOOGLE)
    service.got.clear()
    questions.store_for(app.state.crew.settings.data_dir).ask(thread, "Netie", {"question": "Which one?", "options": [{"label": "A"}, {"label": "B"}]})
    look = looks(app, service)
    assert look() == 1 and service.got[0][0] == GOOGLE
    assert look.phones.waits(Person(me(owner)["id"], "Jia Oh", "owner")) == {}
