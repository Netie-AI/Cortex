"""2-step sign-in: the codes of RFC 6238, a used code refused, guessing slowed, recovery codes once, and the owner's say."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import signin, totp
from tests.test_crew_signin import PASSWORD, app, env, join, me, owner_of, visitor  # noqa: F401  (fixtures)

#: RFC 6238 Appendix B, the SHA-1 rows: time in seconds and the 8-digit code.
RFC = [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130")]
RFC_KEY = b"12345678901234567890"


@pytest.mark.parametrize(("at", "expected"), RFC)
def test_the_rfc_6238_vectors(at: int, expected: str) -> None:
    assert totp.code(RFC_KEY, at // 30, 8) == expected
    secret = base64.b32encode(RFC_KEY).decode()
    assert totp.step_of(secret, expected[2:], at) == at // 30, "six digits are the last six"


def test_a_step_on_each_side_and_no_more_and_never_a_used_one() -> None:
    secret, now = totp.new_secret(), 1_000_000.0
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    here = int(now // 30)
    for off, good in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
        assert (totp.step_of(secret, totp.code(key, here + off), now) is not None) is good, off
    assert totp.step_of(secret, totp.code(key, here), now, after=here) is None
    assert totp.step_of(secret, "12345", now) is None and totp.step_of(secret, "abcdef", now) is None


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = 1_900_000_000.0
        monkeypatch.setattr(signin, "_now", lambda: self.at)

    def code(self, secret: str, later: int = 0) -> str:
        self.at += later
        return totp.code(base64.b32decode(secret + "=" * (-len(secret) % 8)), int(self.at // 30))


def ok(r: Any) -> Any:
    assert r.status_code == 200, r.text
    return r.json()


def switch_on(c: Any, clock: Clock) -> tuple[str, list[str]]:
    started = ok(c.post("/crew/signin/two-step/start", json={"password": PASSWORD}))
    assert started["address"].startswith("otpauth://totp/Netie%3A")
    codes = ok(c.post("/crew/signin/two-step/confirm", json={"code": clock.code(started["secret"])}))["codes"]
    clock.at += 30
    return started["secret"], codes


def enter(app_: Any, email: str = "jia@example.test", code: str = "") -> Any:
    c = visitor(app_)
    return c, c.post("/crew/signin/enter", json={"email": email, "password": PASSWORD, **({"code": code} if code else {})})


def test_sign_in_asks_for_the_code_and_a_used_one_is_refused(app: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    clock = Clock(monkeypatch)
    owner = owner_of(app)
    other = enter(app)[0]
    secret, codes = switch_on(owner, clock)
    assert len(codes) == 8 and len(set(codes)) == 8
    assert other.get("/crew/bots").status_code == 401, "other sessions end when it is switched on"
    c, r = enter(app)
    assert r.status_code == 401 and r.headers["x-crew-need"] == "code" and me(c) is None
    now = clock.code(secret)
    assert enter(app, code=now)[1].status_code == 200
    again = enter(app, code=now)[1]
    assert again.status_code == 401 and "used already" in again.json()["detail"]
    # Recovery codes: once each, stored only as hashes.
    assert enter(app, code=codes[0])[1].status_code == 200
    assert enter(app, code=codes[0])[1].status_code == 401
    kept = b"".join(p.read_bytes() for p in tmp_path.glob("signin.db*"))
    assert not any(x.encode() in kept or x.replace("-", "").encode() in kept for x in codes)
    assert me(owner)["recovery_left"] == 7 and me(owner)["two_step"] is True


def test_guessing_the_code_is_slowed(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    clock = Clock(monkeypatch)
    owner = owner_of(app)
    secret, _ = switch_on(owner, clock)
    results = [enter(app, code="000000")[1].status_code for _ in range(7)]
    assert results[:5] == [401] * 5 and 429 in results[5:], results
    assert enter(app, code=clock.code(secret))[1].status_code == 429, "the right code waits too"
    assert enter(app, code=clock.code(secret, later=600))[1].status_code == 200


def test_a_password_link_does_not_get_round_the_code(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    clock = Clock(monkeypatch)
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    switch_on(mei, clock)
    link = ok(owner.post(f"/crew/signin/people/{me(mei)['id']}/reset"))
    c = visitor(app)
    r = c.post("/crew/signin/join", json={"token": link["token"], "password": PASSWORD + " new"})
    assert ok(r)["sign_in"] is True and me(c) is None and "crew_session" not in r.headers.get("set-cookie", "")


def test_the_owner_can_require_it_and_reset_it(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    clock = Clock(monkeypatch)
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    refused = owner.put("/crew/signin/require-two-step", json={"on": True})
    assert refused.status_code == 409, "not before the owner has it"
    secret, _ = switch_on(owner, clock)
    ok(owner.put("/crew/signin/require-two-step", json={"on": True}))
    assert me(mei)["must_enrol"] is True
    for path in ("/crew/company/accounts", "/crew/bots", "/crew/pack?p=/company/accounts"):
        assert mei.get(path).status_code == 403, path
    assert mei.get("/app", headers={"accept": "text/html"}).headers["location"] == "/signin#two-step"
    switch_on(mei, clock)
    assert mei.get("/crew/company/accounts").status_code == 200
    off = mei.post("/crew/signin/two-step/off", json={"password": PASSWORD, "code": "x"})
    assert off.status_code == 409
    assert mei.put("/crew/signin/require-two-step", json={"on": False}).status_code == 403
    mei_id = me(mei)["id"]
    assert mei.post(f"/crew/signin/people/{mei_id}/two-step-reset").status_code == 403
    ok(owner.post(f"/crew/signin/people/{mei_id}/two-step-reset"))
    assert mei.get("/crew/company/accounts").status_code == 401, "signed out"
    c, r = enter(app, "mei@example.test")
    assert r.status_code == 200 and me(c)["must_enrol"] is True


def test_switching_it_off_needs_password_and_code(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    clock = Clock(monkeypatch)
    owner = owner_of(app)
    secret, codes = switch_on(owner, clock)
    assert owner.post("/crew/signin/two-step/off", json={"password": "wrong words here", "code": clock.code(secret)}).status_code == 403
    assert owner.post("/crew/signin/two-step/off", json={"password": PASSWORD, "code": "000000"}).status_code == 401
    ok(owner.post("/crew/signin/two-step/off", json={"password": PASSWORD, "code": codes[1]}))
    assert enter(app)[1].status_code == 200


def test_a_copy_from_before_gets_the_new_columns(tmp_path: Path) -> None:
    import sqlite3

    db = sqlite3.connect(tmp_path / "signin.db")
    db.executescript("CREATE TABLE people (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, role TEXT NOT NULL,"
                     " password TEXT NOT NULL, created REAL NOT NULL, removed REAL);"
                     " INSERT INTO people VALUES ('a', 'Ravi', 'r@x.test', 'viewer', 'x', 1, NULL);")
    db.commit()
    db.close()
    got = signin.SigninStore(tmp_path).people()[0]
    assert (got["money"], got["activity"], got["two_step"]) == (False, False, False)
