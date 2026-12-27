"""Sign-in: who gets in, what each role may do, and attempts to get round both.

The routes are walked, not listed, so a new one is tested without anyone adding it here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from CortexOS.crew import activity, hosts, signin, signin_routes
from CortexOS.crew.config import CrewSettings
from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeBridge, FakeLLM

BASE = "http://testserver"
SAME = {"origin": BASE}
PASSWORD = "four plain words here"
UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"


@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    for name in ("ANTHROPIC_API_KEY", "CREW_PROVIDER", "CREW_TRUSTED_PROXY", "CREW_DMS_SPACE", "CREW_DMS_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CREW_SIGNIN", "1")
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_MODEL", "test/fake-model")
    monkeypatch.setenv("CREW_ALLOW_OLLAMA", "0")
    monkeypatch.setenv("CREW_OPENVAULT", "0")
    monkeypatch.setenv("CREW_LIVE_PROBES", "0")
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    # Real scrypt, small numbers: the real cost is measured in its own test.
    monkeypatch.setattr(signin, "SCRYPT_N", 2**10)
    monkeypatch.setattr(signin, "SCRYPT_P", 1)
    return monkeypatch


def make(tmp_path: Path, llm: Any = None) -> Any:
    settings = CrewSettings(
        data_dir=tmp_path, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False
    )
    app = create_app(settings, llm_chat=llm or FakeLLM(), bridge=FakeBridge())
    if getattr(app.state, "signin", None) is None:  # until create_app has the one line itself
        signin_routes.install(app, app.state.crew)
    return app


@pytest.fixture()
def app(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Any]:
    made = make(tmp_path)
    with TestClient(made):  # keeps the lifespan open for every client below
        yield made


def visitor(app: Any, base: str = BASE, **more: Any) -> TestClient:
    """A browser of its own: no cookies yet, and it names its page as browsers do."""
    return TestClient(app, base_url=base, headers={"origin": base}, follow_redirects=False, **more)


def code_of(app: Any) -> str:
    return app.state.signin.setup_path.read_text(encoding="ascii").strip()


def owner_of(app: Any, name: str = "Jia Oh") -> TestClient:
    c = visitor(app)
    r = c.post("/crew/signin/setup", json={"code": code_of(app), "name": name, "email": "jia@example.test", "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def join(app: Any, owner: TestClient, role: str, name: str) -> TestClient:
    token = owner.post("/crew/signin/links", json={"role": role}).json()["token"]
    c = visitor(app)
    mail = name.split()[0].lower() + "@example.test"
    r = c.post("/crew/signin/join", json={"token": token, "name": name, "email": mail, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def me(c: TestClient) -> Any:
    return c.get("/crew/signin/me").json()["person"]


# -- off ----------------------------------------------------------------------


def _paths(app: Any) -> set[str]:
    return {p for p, _ in walk(app.routes)}


def test_off_is_as_before(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env.setenv("CREW_SIGNIN", "0")
    env.setenv("CREW_UI_PLAIN", "1")  # the files as written; the packed page has its own tests
    app = make(tmp_path)
    # only the line that says nobody is signed in, so the page need not ask twice
    assert [p for p in _paths(app) if "signin" in p or p == "/healthz"] == ["/crew/signin/me"]
    assert all(m.cls is not signin.Gate for m in app.user_middleware)
    with TestClient(app) as c:
        assert c.get("/app").text == (UI / "app.html").read_text(encoding="utf-8")
        assert c.get("/crew/bots").status_code == 200
        made = c.post("/crew/company/accounts", json={"name": "Teratai", "owner": "me"}).json()
        assert made["owner"] == "me" and made["created_by"] == "person"
    assert not (tmp_path / "signin.db").exists()


@pytest.mark.parametrize(("value", "on"), [("", False), ("0", False), ("off", False), ("No", False), ("1", True), ("ture", True)])
def test_a_slip_in_the_setting_closes_the_door(env: pytest.MonkeyPatch, value: str, on: bool) -> None:
    env.delenv("CREW_AUDIENCE")  # not set and a customer's copy is on: tests/test_crew_access_holes.py
    env.setenv("CREW_SIGNIN", value)
    assert signin.enabled() is on


# -- every route --------------------------------------------------------------


def walk(routes: Any, prefix: str = "") -> Iterator[tuple[str, str]]:
    """(address, method) for every route there is, with mounted and included ones."""
    for r in routes:
        path = prefix + getattr(r, "path", "")
        if isinstance(r, WebSocketRoute) or type(r).__name__ == "APIWebSocketRoute":
            yield path, "WEBSOCKET"
        elif isinstance(r, Mount):
            yield path + "/file.txt", "GET"
            yield from walk(r.routes or [], path)
        elif isinstance(r, Route):
            for m in sorted(r.methods or {"GET"}):
                yield path, m
        elif hasattr(r, "original_router"):  # newer FastAPI keeps an included router whole
            yield from walk(r.original_router.routes, prefix + r.include_context.prefix)
        else:
            raise AssertionError(f"a kind of route this test does not know: {type(r).__name__}")


def open_doors(app: Any) -> set[tuple[str, str]]:
    """Every address that answers somebody with no session, and does not send them away."""
    c, found = visitor(app), set()
    for path, method in set(walk(app.routes)):
        address = re.sub(r"\{[^}]+\}", "x", path)
        if method == "WEBSOCKET":
            try:
                with c.websocket_connect(address):
                    found.add((path, method))
            except WebSocketDisconnect as exc:
                assert exc.code == 1008
            continue
        for m in {method, "HEAD", "OPTIONS"}:
            if c.request(m, address).status_code != 401:
                found.add((path, m))
    return found


ALLOWED = {(p, m) for m, p in signin.PUBLIC if not p.startswith("/crew/laptop/link/")} | {(p, m) for m, p in signin.HOOKS}  # Meta's webhook: its own lock


def test_reading_who_works_here_costs_no_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ten parts open the store only to read a name, and each time a whole password was worked out: two seconds on a small server."""
    signin.SigninStore(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(signin.hashlib, "scrypt", lambda *_a, **_k: pytest.fail("a password was worked out"))
        assert signin.SigninStore(tmp_path).people() == []
    monkeypatch.setattr(signin, "SCRYPT_N", signin.SCRYPT_N * 2)  # a dearer password: the stand-in costs as much, or a miss would be told by its time
    assert signin.SigninStore(tmp_path)._nobody.split("$")[1] == str(signin.SCRYPT_N)


def test_every_route_asks_for_a_session(app: Any) -> None:
    everything = set(walk(app.routes))
    assert len(everything) > 120 and ("/crew/spaces/{space_id}/events", "GET") in everything
    assert ("/openapi.json", "GET") in everything
    assert open_doors(app) == ALLOWED
    assert app.user_middleware[0].cls is signin.Gate, "another layer stands in front of the gate"


def test_a_route_added_later_is_covered_without_anyone_remembering(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def build() -> Any:
        app = make(tmp_path)
        folder = tmp_path / "static"
        folder.mkdir(exist_ok=True)
        (folder / "file.txt").write_text("private")

        @app.get("/crew/brand-new")
        async def brand_new() -> dict[str, str]:
            return {"private": "yes"}

        @app.websocket("/crew/live")
        async def live(ws: WebSocket) -> None:
            await ws.accept()
            await ws.send_text("private")

        app.mount("/shared", StaticFiles(directory=folder))
        return app

    app = build()
    with TestClient(app):
        assert open_doors(app) == ALLOWED
    # And the walk can fail: the same routes with no gate in front are all found.
    bare = build()
    bare.user_middleware = [m for m in bare.user_middleware if m.cls is not signin.Gate]
    c = visitor(bare)
    assert c.get("/crew/brand-new").json() == {"private": "yes"}
    assert c.get("/shared/file.txt").text == "private"
    with c.websocket_connect("/crew/live") as ws:
        assert ws.receive_text() == "private"


TRICKS = [
    "//crew/bots", "/crew//bots", "/signin/../crew/bots", "/signin/%2e%2e/crew/bots", "/%63rew/bots", "/crew/bots/",
    "/crew%2fbots", "/signin%2f..%2fcrew%2fbots", "/signin/", "//signin", "/signin.css/../crew/keys", "/SIGNIN",
    "/crew/signin/me/../../bots", "/crew/signin/me/", "/signin;/crew/bots", "/signin%00", "/healthz/../crew/keys",
    "/crew/bots?x=/signin", "/crew/bots#/signin", "/signin\\..\\crew\\bots",
]


async def raw(app: Any, path: str, method: str = "GET", headers: dict[str, str] | None = None, **scope: Any) -> tuple[int, bytes]:
    """One request straight into the app, with the path exactly as given: no client tidies it."""
    from urllib.parse import unquote

    bare, _, query = path.partition("?")
    sent: list[Any] = []
    full = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1", "method": method, "scheme": "http",
        "path": unquote(bare), "raw_path": bare.encode(), "query_string": query.encode(), "root_path": "",
        "headers": [(k.encode(), v.encode()) for k, v in {"host": "testserver", **(headers or {})}.items()],
        "client": ("10.0.0.9", 1), "server": ("testserver", 80), "state": {}, **scope,
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        sent.append(message)

    await app(full, receive, send)
    return sent[0]["status"], b"".join(m.get("body", b"") for m in sent)


def test_no_spelling_of_a_path_gets_past(app: Any) -> None:
    for path in TRICKS:
        for method in ("GET", "HEAD", "OPTIONS", "get", "TRACE", "BREW"):
            status, body = asyncio.run(raw(app, path, method))
            assert status in {401, 403}, (path, method, status, body[:200])


def test_a_public_page_under_another_root_is_not_public(app: Any) -> None:
    """With a root path the router strips a part, so "/signin" could mean another page."""
    assert asyncio.run(raw(app, "/signin"))[0] == 200
    assert asyncio.run(raw(app, "/signin", root_path="/signin"))[0] == 401


def test_an_unknown_kind_of_connection_is_refused(app: Any) -> None:
    async def go() -> None:
        await signin.Gate(app, app.state.signin)({"type": "webtransport"}, None, None)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="refuses"):
        asyncio.run(go())


def test_a_person_opening_a_page_is_shown_the_door_and_a_script_gets_a_code(app: Any) -> None:
    c = visitor(app)
    page = c.get("/app", headers={"accept": "text/html"})
    assert page.status_code == 303 and page.headers["location"] == "/signin"
    assert c.get("/", headers={"accept": "text/html"}).headers["location"] == "/signin"  # a customer's plain address is the app
    assert c.get("/desk", headers={"accept": "text/html"}).headers["location"] == "/signin?to=owner"
    assert c.get("/crew/bots").json() == {"detail": "Please sign in."}
    assert c.get("/healthz").json() == {"ok": True}


# -- the first owner ----------------------------------------------------------


def test_a_stranger_cannot_claim_a_new_crew(app: Any, caplog: pytest.LogCaptureFixture) -> None:
    c = visitor(app)
    who = {"name": "Eve", "email": "eve@example.test", "password": PASSWORD}
    for code in ("", "aaaaa-aaaaa-aaaaa", None, ["x"], "\u00e9"):
        assert c.post("/crew/signin/setup", json={"code": code, **who}).status_code in {403, 422}
    assert me(c) is None and c.get("/crew/signin/me").json()["needs_setup"] is True
    assert app.state.signin.setup_path.stat().st_mode & 0o777 == 0o600
    real = code_of(app)
    owner = owner_of(app)
    assert me(owner)["role"] == "owner"
    assert not app.state.signin.setup_path.exists()
    late = c.post("/crew/signin/setup", json={"code": real, **who})
    assert late.status_code == 409 and me(c) is None


def test_the_code_is_in_the_log_once_and_changes_at_each_start(env: pytest.MonkeyPatch, tmp_path: Path, caplog: Any) -> None:
    first = make(tmp_path)
    old = code_of(first)
    assert old in caplog.text and len(old.replace("-", "")) == 15
    second = make(tmp_path)
    assert code_of(second) != old
    c = visitor(second)
    r = c.post("/crew/signin/setup", json={"code": old, "name": "Eve", "email": "e@example.test", "password": PASSWORD})
    assert r.status_code == 403
    owner_of(second)
    caplog.clear()
    make(tmp_path)
    assert "setup code" not in caplog.text and not (tmp_path / signin.SETUP_FILE).exists()


def test_two_at_the_same_moment_make_one_owner(app: Any) -> None:
    store, code, won, lost = app.state.signin, code_of(app), [], []
    gate = threading.Barrier(6)

    def go(i: int) -> None:
        gate.wait()
        try:
            won.append(store.setup(code, f"Person {'abcdef'[i]}", f"p{i}@example.test", PASSWORD, f"10.0.0.{i}"))
        except signin.SigninError as exc:
            lost.append(exc.code)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(won) == 1 and len(lost) == 5 and len(store.people()) == 1


# -- sessions -----------------------------------------------------------------


def _set_cookies(r: Any) -> dict[str, str]:
    return {line.split("=", 1)[0]: line for line in r.headers.get_list("set-cookie")}


def test_cookie_flags_and_the_name_over_https(app: Any) -> None:
    owner_of(app)
    body = {"email": "jia@example.test", "password": PASSWORD}
    plain = _set_cookies(visitor(app).post("/crew/signin/enter", json=body))["crew_session"]
    assert "HttpOnly" in plain and "SameSite=strict" in plain and "Path=/" in plain and "Domain" not in plain
    assert "Secure" not in plain
    tls = _set_cookies(visitor(app, "https://testserver").post("/crew/signin/enter", json=body))
    assert "Secure" in tls["__Host-crew_session"] and "crew_session" not in tls


def test_a_forwarded_header_counts_only_from_the_named_proxy(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    claims = {"x-forwarded-proto": "https", "x-forwarded-for": "203.0.113.7"}
    body = {"email": "jia@example.test", "password": PASSWORD}
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        cookies = _set_cookies(visitor(app, client=("10.0.0.2", 1)).post("/crew/signin/enter", json=body, headers=claims))
        assert "crew_session" in cookies and "Secure" not in cookies["crew_session"]
    env.setenv("CREW_TRUSTED_PROXY", "10.0.0.2, not-an-address")
    app = make(tmp_path)
    with TestClient(app):
        cookies = _set_cookies(visitor(app, client=("10.0.0.2", 1)).post("/crew/signin/enter", json=body, headers=claims))
        assert "Secure" in cookies["__Host-crew_session"]
        cookies = _set_cookies(visitor(app, client=("10.0.0.3", 1)).post("/crew/signin/enter", json=body, headers=claims))
        assert "crew_session" in cookies
        # The place that tries is counted by the address the proxy saw, not by what the sender wrote.
        gate = signin.Gate(app, app.state.signin)
        headers = signin.Headers({"host": "h", "x-forwarded-for": "1.1.1.1, 203.0.113.7, 10.0.0.2"})
        scope, _ = gate._behind_proxy({"type": "http", "client": ("10.0.0.2", 1), "scheme": "http"}, headers)
        assert signin.place_of(scope) == "203.0.113.7"


def test_a_session_planted_before_sign_in_is_worth_nothing_after(app: Any) -> None:
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    planted = mei.cookies["crew_session"]
    victim = visitor(app, cookies={"crew_session": planted})
    r = victim.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD})
    fresh = _set_cookies(r)["crew_session"].split("=", 1)[1].split(";")[0]
    assert fresh != planted
    assert me(visitor(app, cookies={"crew_session": planted})) is None  # the planted one is ended, not raised
    made_up = visitor(app, cookies={"crew_session": "A" * 43})
    made_up.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD})
    assert me(visitor(app, cookies={"crew_session": "A" * 43})) is None


def test_sign_out_ends_it_on_the_server(app: Any) -> None:
    owner = owner_of(app)
    held = owner.cookies["crew_session"]
    second = visitor(app)
    second.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD})
    assert owner.post("/crew/signin/out", json={}).status_code == 200
    assert me(visitor(app, cookies={"crew_session": held})) is None and me(second) is not None
    second.post("/crew/signin/out-everywhere", json={})
    assert me(second) is None


def test_sessions_run_out(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = owner_of(app)
    start = time.time()
    monkeypatch.setattr(signin, "_now", lambda: start + 6 * 86400)
    assert me(owner) is not None
    monkeypatch.setattr(signin, "_now", lambda: start + 6 * 86400 + signin.IDLE_S + 1)
    assert me(owner) is None
    monkeypatch.setattr(signin, "_now", lambda: start + 1)
    assert me(owner) is not None
    monkeypatch.setattr(signin, "IDLE_S", 10**9)
    monkeypatch.setattr(signin, "_now", lambda: start + signin.SESSION_S + 1)
    assert me(owner) is None


def test_changing_the_password_ends_the_other_sessions(app: Any) -> None:
    owner = owner_of(app)
    thief = visitor(app, cookies={"crew_session": owner.cookies["crew_session"]})
    assert owner.post("/crew/signin/password", json={"old": "wrong words here", "new": "a new long password"}).status_code == 403
    assert owner.post("/crew/signin/password", json={"old": PASSWORD, "new": "short"}).status_code == 422
    assert me(thief) is not None
    assert owner.post("/crew/signin/password", json={"old": PASSWORD, "new": "a new long password"}).status_code == 200
    assert me(owner) is not None and me(thief) is None
    c = visitor(app)
    assert c.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD}).status_code == 401
    assert c.post("/crew/signin/enter", json={"email": "jia@example.test", "password": "a new long password"}).status_code == 200


# -- another website, and other tricks in the browser -------------------------


def test_another_website_cannot_write_or_read(app: Any) -> None:
    owner = owner_of(app)
    write = lambda **h: owner.post("/crew/company/accounts", json={"name": "Planted"}, headers=h).status_code  # noqa: E731
    assert write(origin="https://evil.example") == 403
    assert write(origin="null") == 403
    assert write(origin="http://testserver.evil.example") == 403
    assert write(origin="http://testserver:9999") == 403, "another program on the same machine"
    assert write(origin="http://evil.example/testserver") == 403
    del owner.headers["origin"]
    assert write() == 403, "a write that does not say where it comes from"
    assert write(**{"sec-fetch-site": "cross-site"}) == 403
    assert write(**{"sec-fetch-site": "same-origin"}) == 201
    assert owner.get("/crew/bots", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert owner.get("/crew/bots", headers={"sec-fetch-site": "same-site", "sec-fetch-mode": "no-cors"}).status_code == 403
    names = [r["name"] for r in owner.get("/crew/company/accounts").json()["items"]]
    assert names == ["Planted"]


def test_another_website_cannot_sign_a_browser_in_as_itself(app: Any) -> None:
    owner_of(app)
    c = visitor(app)
    r = c.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403 and "set-cookie" not in r.headers


def test_the_origin_check_can_fail(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = owner_of(app)
    monkeypatch.setattr(signin, "SAFE", frozenset({"GET", "HEAD", "POST"}))
    monkeypatch.setattr(hosts, "from_elsewhere", lambda _headers: False)  # the second lock, for sign-in off
    r = owner.post("/crew/company/accounts", json={"name": "Planted"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 201


def test_answers_with_company_data_are_not_kept_by_the_browser(app: Any) -> None:
    owner = owner_of(app)
    assert owner.get("/crew/bots").headers["cache-control"] == "no-store"
    page = visitor(app).get("/signin")
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["referrer-policy"] == "no-referrer"


# -- guessing -----------------------------------------------------------------


def test_every_miss_gets_the_same_answer(app: Any) -> None:
    owner = owner_of(app)
    join(app, owner, "member", "Mei Tan")
    mei = next(p for p in app.state.signin.people() if p["name"] == "Mei Tan")
    owner.delete(f"/crew/signin/people/{mei['id']}")
    answers = {
        (r.status_code, r.text)
        for mail in ("jia@example.test", "nobody@example.test", "mei@example.test")
        for r in [visitor(app).post("/crew/signin/enter", json={"email": mail, "password": "not the password"})]
    }
    assert len(answers) == 1


def test_the_wait_is_the_same_for_a_name_that_does_not_exist(app: Any) -> None:
    owner_of(app)
    seen = {}
    for i, mail in enumerate(("jia@example.test", "nobody@example.test")):
        c = visitor(app, client=(f"10.0.1.{i}", 1))
        seen[mail] = [c.post("/crew/signin/enter", json={"email": mail, "password": "not the password"}).status_code for _ in range(8)]
    assert seen["jia@example.test"] == seen["nobody@example.test"] and 429 in seen["jia@example.test"]


def test_a_miss_takes_as_long_whether_or_not_the_person_exists(tmp_path: Path) -> None:
    """At the real cost. Without the stand-in check, an unknown name is about 50 times quicker."""
    store = signin.SigninStore(tmp_path)
    store.setup(store.new_setup_code(), "Jia Oh", "jia@example.test", PASSWORD, "x")

    def took(mail: str, n: int) -> float:
        times = []
        for i in range(n):
            start = time.perf_counter()
            with pytest.raises(signin.SigninError):
                store.enter(mail, "not the password", f"{mail}{i}")
            times.append(time.perf_counter() - start)
        return statistics.median(times)

    here, not_here = took("jia@example.test", 5), took("nobody@example.test", 5)
    assert here > 0.02, "the password check is too cheap to slow anybody down"
    assert 0.4 < not_here / here < 2.5


def test_guessing_slows_down_but_the_owner_still_gets_in(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [time.time()]
    monkeypatch.setattr(signin, "_now", lambda: clock[0])
    owner = owner_of(app)
    right = {"email": "jia@example.test", "password": PASSWORD}
    guess = {**right, "password": "not the password"}
    attacker = visitor(app, client=("10.0.0.66", 1))
    through = 0
    for _ in range(24 * 60):  # one try a minute, for a day
        through += attacker.post("/crew/signin/enter", json=guess).status_code == 401
        clock[0] += 60
    assert through < 400
    stopped = attacker.post("/crew/signin/enter", json=guess)
    stopped = stopped if stopped.status_code == 429 else attacker.post("/crew/signin/enter", json=guess)
    assert stopped.status_code == 429 and 0 < int(stopped.headers["retry-after"]) <= signin.Slowdown.CAP_S + 1
    # Even the right password waits at the attacker's place, so the wait is no hint.
    assert attacker.post("/crew/signin/enter", json=right).status_code == 429
    # The owner, from anywhere else, is not held up.
    assert visitor(app, client=("10.0.0.5", 1)).post("/crew/signin/enter", json=right).status_code == 200
    # Behind the same address as the attacker, a browser that signed in before is not held up either.
    known = visitor(app, client=("10.0.0.66", 1), cookies={"crew_browser": owner.cookies["crew_browser"]})
    assert known.post("/crew/signin/enter", json=right).status_code == 200
    # A new browser at that very address waits minutes, not for ever.
    clock[0] += signin.Slowdown.CAP_S + 1
    assert visitor(app, client=("10.0.0.66", 1)).post("/crew/signin/enter", json=right).status_code == 200


def test_many_guesses_at_once_do_not_get_in_for_free(app: Any) -> None:
    owner_of(app)
    store, codes = app.state.signin, []

    def go() -> None:
        try:
            store.enter("jia@example.test", "not the password", "10.0.0.66")
        except signin.SigninError as exc:
            codes.append(exc.code)

    threads = [threading.Thread(target=go) for _ in range(30)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(401) <= 6 and codes.count(429) >= 24


def test_trying_many_names_from_one_place_slows_down_too(app: Any) -> None:
    owner_of(app)
    c = visitor(app, client=("10.0.0.66", 1))
    codes = [c.post("/crew/signin/enter", json={"email": f"p{i}@example.test", "password": "not the password"}).status_code for i in range(40)]
    assert 429 in codes and codes[:20] == [401] * 20


def test_one_ipv6_customer_is_one_place() -> None:
    place = lambda host: signin.place_of({"client": (host, 1)})  # noqa: E731
    assert place("2001:db8:1:2::1") == place("2001:db8:1:2:ffff::9") != place("2001:db8:1:3::1")
    assert place("::ffff:10.0.0.1") == "10.0.0.1"


def test_a_locked_out_owner_makes_a_link_at_the_computer(app: Any, capsys: pytest.CaptureFixture[str]) -> None:
    owner = owner_of(app)
    assert signin.main(["owner-link", "--address", "https://crew.example.test/"]) == 0
    shown = capsys.readouterr().out
    token = re.search(r"https://crew\.example\.test/signin#join=(\S+)", shown).group(1)  # type: ignore[union-attr]
    c = visitor(app)
    assert c.post("/crew/signin/link", json={"token": token}).json()["reset"] is True
    assert c.post("/crew/signin/join", json={"token": token, "password": "a new long password"}).status_code == 200
    assert me(c)["role"] == "owner" and me(owner) is None
    assert signin.main(["owner-link", "--email", "nobody@example.test"]) == 1


# -- invitations --------------------------------------------------------------


def _used(app: Any, token: str, n: int = 0) -> Any:
    return visitor(app).post("/crew/signin/join", json={"token": token, "name": f"Person {'abc'[n]}", "email": f"p{n}@example.test", "password": PASSWORD})


def test_an_invitation_works_once(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = owner_of(app)
    made = owner.post("/crew/signin/links", json={"role": "viewer", "note": "Mei"}).json()
    # A mistake does not use it up.
    assert visitor(app).post("/crew/signin/join", json={"token": made["token"], "name": "Mei", "email": "m@example.test", "password": "short"}).status_code == 422
    assert _used(app, made["token"]).status_code == 200
    assert _used(app, made["token"], 1).status_code == 404
    assert visitor(app).post("/crew/signin/link", json={"token": made["token"]}).status_code == 404
    late = owner.post("/crew/signin/links", json={"role": "viewer"}).json()["token"]
    gone = owner.post("/crew/signin/links", json={"role": "viewer"}).json()
    owner.delete(f"/crew/signin/links/{gone['id']}")
    assert _used(app, gone["token"], 1).status_code == 404
    now = time.time()
    monkeypatch.setattr(signin, "_now", lambda: now + signin.LINK_S + 1)
    assert _used(app, late, 1).status_code == 404


def test_an_invitation_used_twice_at_once_lets_one_in(app: Any) -> None:
    owner = owner_of(app)
    token, store, won, lost = owner.post("/crew/signin/links", json={"role": "member"}).json()["token"], app.state.signin, [], []
    gate = threading.Barrier(5)

    def go(i: int) -> None:
        gate.wait()
        try:
            won.append(store.join(token, f"Person {'abcde'[i]}", f"p{i}@example.test", PASSWORD))
        except signin.SigninError:
            lost.append(i)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(won) == 1 and len(lost) == 4


def test_the_role_comes_from_the_link_not_from_the_guest(app: Any) -> None:
    owner = owner_of(app)
    token = owner.post("/crew/signin/links", json={"role": "viewer"}).json()["token"]
    c = visitor(app)
    c.post("/crew/signin/join", json={"token": token, "name": "Eve", "email": "e@example.test", "password": PASSWORD, "role": "owner"})
    assert me(c)["role"] == "viewer"


@pytest.mark.parametrize("name", ["helper:Sales", "Person", "me", "S\u200bystem", "\u202eevE", "jia  oh", "\uff2aia Oh", "12345", ""])
def test_a_name_cannot_pass_for_somebody_else(app: Any, name: str) -> None:
    owner = owner_of(app)
    token = owner.post("/crew/signin/links", json={"role": "member"}).json()["token"]
    c = visitor(app)
    r = c.post("/crew/signin/join", json={"token": token, "name": name, "email": "e@example.test", "password": PASSWORD})
    if r.status_code == 200:  # hidden characters are taken out, and what is left is an honest name
        assert me(c)["name"].isascii() and me(c)["name"].casefold() not in signin.RESERVED | {"jia oh"}
    else:
        assert r.status_code in {409, 422}


# -- what each role may do ----------------------------------------------------


def test_roles_on_every_route(app: Any) -> None:
    """Each route there is, sorted by who may use it. A route nobody sorted is an owner's."""
    viewer, member = set(), set()
    for path, method in set(walk(app.routes)):
        real = re.sub(r"\{[^}]+\}", "x", path)
        if method not in {"GET", "HEAD"}:
            assert signin.may("viewer", method, real) is (real in signin.OWN or (method, real) == ("POST", "/crew/links/page")), path  # that one only asks: the words of a page do not belong in an address
        elif real.startswith("/crew/") and signin.may("viewer", method, real):
            viewer.add("/".join(real.split("/")[:3]))
        if method not in {"GET", "HEAD"} and signin.may("member", method, real):
            member.add("/".join(real.split("/")[:3]))
    parts = {"/crew/bots", "/crew/spaces", "/crew/confirms", "/crew/company", "/crew/gather", "/crew/outputs", "/crew/team",
             "/crew/schedule", "/crew/netie"}
    assert parts <= viewer and viewer <= {*signin.PARTS, "/crew/activity", "/crew/health", "/crew/signin", "/crew/pack", "/crew/bells"}  # pack and bells ask each address in them through this same gate
    line = f"/crew/bells/{'a' * 24}"  # what a tab listens to is said anew with a PUT, and changes nothing
    assert signin.may("viewer", "PUT", line) and not signin.may("viewer", "POST", line) and not signin.may("viewer", "PUT", line + "/x")
    assert parts <= member and member <= {*signin.PARTS, *signin.MEMBER_PARTS, "/crew/signin"}


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE", "WEBSOCKET", "PROPFIND"])
def test_what_nobody_thought_of_is_an_owners(method: str) -> None:
    for path in ("/crew/vault", "/crew/vault/uses", "/crew/keys", "/crew/providers", "/crew/mcp/x/arm", "/crew/approvals", "/crew/computer",
                 "/crew/care", "/crew/care/doors/data", "/crew/care/proposals/1", "/crew/signin/people/x", "/crew/signin/links",
                 "/crew/signin/ai", "/crew/work-map/people", "/crew/connectors/x/arm", "/crew/botsy", "/crew/never-heard-of-it",
                 "/crew/search", "/docs", "/openapi.json", "/v1/belt", "/", "/crew", "/crew/", "/app/x", "/x/app.js", "/art/../x"):
        assert signin.may("owner", method, path)
        assert not signin.may("member", method, path), path
        assert not signin.may("viewer", method, path), path


def test_what_each_role_may_do_in_the_parts() -> None:
    for path in ("/crew/bots", "/crew/spaces/x/messages", "/crew/confirms/x", "/crew/company/tasks", "/crew/outputs/deck", "/crew/schedule/keep",
                 "/crew/netie/room", "/crew/mail/drafts/1/send", "/crew/docs/x", "/crew/trail/x/again", "/crew/gather/x/answer"):
        assert signin.may("member", "POST", path), path
    for path in ("/crew/company/space", "/crew/company/numbers/template", "/crew/netie/limits", "/crew/activity/price", "/crew/gather/x/service",
                 "/crew/gather/x/service/y"):
        assert not signin.may("member", "PUT", path) and not signin.may("member", "DELETE", path), path
    for path in ("/crew/netie/limits", "/crew/schedule", "/crew/trail", "/crew/docs/x", "/app", "/co-plan.js", "/art/icon-192.png"):
        assert signin.may("viewer", "GET", path), path
    assert signin.may("member", "GET", "/crew/mail") and not signin.may("viewer", "GET", "/crew/mail")


def test_every_page_of_the_app_opens_for_a_member_and_a_viewer(app: Any) -> None:
    """The addresses that the app's own files ask for when a page opens."""
    owner = owner_of(app)
    member, viewer = join(app, owner, "member", "Mei Tan"), join(app, owner, "viewer", "Ravi Nair")
    # A viewer starts without Money and Activity log (test_crew_trust.py); with both on, every page opens.
    assert owner.patch(f"/crew/signin/people/{me(viewer)['id']}", json={"money": True, "activity": True}).status_code == 200
    for who in (member, viewer):
        for path in ("/app", "/app.js", "/shell.js", "/look.css", "/co-netie.js", "/signin-app.js", "/art/icon-192.png", "/crew/bots", "/crew/bots/status",
                     "/crew/bots/templates", "/crew/company/today", "/crew/company/accounts", "/crew/company/history", "/crew/schedule", "/crew/gather",
                     "/crew/gather/services", "/crew/netie/cards", "/crew/netie/known", "/crew/netie/limits", "/crew/netie/routines",
                     "/crew/outputs/files", "/crew/activity"):
            assert who.get(path).status_code == 200, path
        assert who.get("/", headers={"accept": "text/html"}).headers["location"] == "/app"
    assert "signin-app.js" in owner.get("/desk").text and "frame-ancestors" in owner.get("/app").headers["content-security-policy"]


def test_a_care_door_is_reached_with_its_code_and_no_session(app: Any) -> None:
    c = visitor(app)
    for profile in ("support", "data"):
        said = c.post(f"/crew/care/door/{profile}", json={"list": True})
        assert said.status_code == 403 and "sign in" not in said.text.lower(), "care answers, not the gate"
    code = owner_of(app).post("/crew/care/doors/support", json={"hours": 4}).json()["code"]
    here = {"authorization": f"Bearer {code}"}
    assert c.post("/crew/care/door/support", json={"list": True}, headers=here).json()["tools"]
    assert c.get("/crew/care", headers=here).status_code == 401
    assert c.post("/crew/care/door/other", json={"list": True}, headers=here).status_code == 401


def test_a_viewer_reads_and_a_member_does_not_manage(app: Any) -> None:
    owner = owner_of(app)
    mei, ravi = join(app, owner, "member", "Mei Tan"), join(app, owner, "viewer", "Ravi Nair")
    assert ravi.get("/crew/company/accounts").status_code == 200
    no = ravi.post("/crew/company/accounts", json={"name": "X"})
    assert no.status_code == 403 and "read here" in no.json()["detail"]
    assert mei.post("/crew/company/accounts", json={"name": "X"}).status_code == 201
    my_id = me(mei)["id"]
    for c in (mei, ravi):
        for method, path, body in (
            ("GET", "/crew/signin/people", None), ("PATCH", f"/crew/signin/people/{my_id}", {"role": "owner"}),
            ("POST", "/crew/signin/links", {"role": "owner"}), ("GET", "/crew/signin/ai", None), ("GET", "/crew/vault", None), ("POST", "/crew/vault/add", {}),
            ("GET", "/crew/keys", None), ("POST", "/crew/keys", {"keys": {}}), ("GET", "/crew/work-map/people?viewer=self", None),
        ):
            assert c.request(method, path, json=body).status_code == 403, path
    # Behind the gate's list the routes hold a lock of their own.
    with pytest.MonkeyPatch.context() as m:
        m.setattr(signin, "PARTS", (*signin.PARTS, "/crew/signin"))
        assert mei.get("/crew/signin/people").status_code == 403


def test_a_new_role_and_a_removal_count_at_once(app: Any) -> None:
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    mei_id = me(mei)["id"]
    owner.patch(f"/crew/signin/people/{mei_id}", json={"role": "viewer"})
    assert mei.post("/crew/company/accounts", json={"name": "X"}).status_code == 403
    owner.patch(f"/crew/signin/people/{mei_id}", json={"role": "owner"})
    link = mei.post("/crew/signin/links", json={"role": "owner"}).json()["token"]
    owner.delete(f"/crew/signin/people/{mei_id}")
    assert mei.get("/crew/bots").status_code == 401
    assert _used(app, link).status_code == 404, "a removed owner must not come back by their own link"
    assert visitor(app).post("/crew/signin/enter", json={"email": "mei@example.test", "password": PASSWORD}).status_code == 401


def test_the_last_owner_stays(app: Any) -> None:
    owner = owner_of(app)
    my_id = me(owner)["id"]
    assert owner.patch(f"/crew/signin/people/{my_id}", json={"role": "viewer"}).status_code == 409
    assert owner.delete(f"/crew/signin/people/{my_id}").status_code == 409
    assert me(owner)["role"] == "owner"


# -- who did it ---------------------------------------------------------------


def test_the_name_is_on_the_record_the_history_and_the_activity(app: Any) -> None:
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    made = mei.post("/crew/company/tasks", json={"title": "Call", "owner": "me"}).json()
    assert made["created_by"] == "Mei Tan" and made["owner"] == "Mei Tan"
    assert mei.get("/crew/company/tasks?owner=me").json()["total"] == 1
    assert owner.get("/crew/company/tasks?owner=me").json()["total"] == 0
    history = owner.get("/crew/company/history").json()["items"][0]
    assert history["who"] == "Mei Tan"
    lines = owner.get("/crew/activity").json()["items"]
    assert "person" not in {x["who"] for x in lines}
    did = {(x["who"], x["action"]) for x in lines}
    assert {("Jia Oh", "became the owner of"), ("Jia Oh", "invited a new member"), ("Mei Tan", "joined as")} <= did
    assert signin.named("person") == "person", "the name must not stay behind after the request"


class _Run:
    """A pending question in a job, with the people who wrote into that job."""

    def __init__(self, app: Any) -> None:
        self.crew = app.state.crew
        self.space = self.crew.store.create_space("Sales")["id"]

    def ask(self, *writers: str) -> str:
        run = self.crew.store.create_run(self.space)
        self.crew.runtime.run_writers[run["id"]] = set(writers)
        return self.crew.store.create_confirm(self.space, run_id=run["id"], agent_id=None, tool="pointer.click", args={})["id"]


def test_a_member_answers_only_their_own_questions(app: Any) -> None:
    owner = owner_of(app)
    mei, ravi = join(app, owner, "member", "Mei Tan"), join(app, owner, "viewer", "Ravi Nair")
    a, b, run = me(mei)["id"], me(owner)["id"], _Run(app)
    yes = lambda c, q: c.post(f"/crew/confirms/{q}", json={"approved": True}).status_code  # noqa: E731
    for writers in ((b,), (a, b), ("",), (a, ""), ()):
        q = run.ask(*writers)
        assert yes(mei, q) == 403, writers
        assert run.crew.store.get_confirm(q)["status"] == "pending"
    old = run.ask(a)
    run.crew.runtime.run_writers.clear()  # a restart
    assert yes(mei, old) == 403
    mine = run.ask(a)
    assert yes(ravi, mine) == 403
    assert yes(mei, mine) == 200
    assert yes(owner, old) == 200
    assert yes(owner, mine) == 200, "answering twice changes nothing"
    said = [(x["who"], x["subject"]) for x in activity.default_log().lines()["items"] if x["action"] == "said yes to"]
    assert said == [("Jia Oh", "pointer.click"), ("Mei Tan", "pointer.click")]


def test_the_runtime_knows_who_wrote_into_a_job(app: Any) -> None:
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    space = mei.post("/crew/bots", json={"name": "Sales"}).json()["id"]
    run_id = mei.post(f"/crew/spaces/{space}/messages", json={"text": "hello"}).json()["run_id"]
    assert app.state.crew.runtime.run_writers[run_id] == {me(mei)["id"]}
    said = next(m for m in mei.get(f"/crew/spaces/{space}/messages").json() if m["role"] == "user")
    assert said["meta"]["by_name"] == "Mei Tan"

    async def routine() -> str:
        made = app.state.crew.store.create_space("Quiet")["id"]
        return (await app.state.crew.runtime.on_user_message(made, "go"))["run_id"]

    assert app.state.crew.runtime.run_writers[asyncio.run(routine())] == {""}


# -- open streams -------------------------------------------------------------


def _stream(gate: Any, cookie: str, between: Any) -> list[bytes]:
    """Read a slow stream through the gate, with something happening after the first part."""

    async def app(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        for i in range(4):
            await send({"type": "http.response.body", "body": b"part%d" % i, "more_body": True})
            if i == 0:
                between()
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    gate.app = app
    got: list[Any] = []

    async def send(message: Any) -> None:
        got.append(message)

    async def receive() -> Any:
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/crew/spaces/x/events", "scheme": "http", "client": ("10.0.0.1", 1),
             "headers": [(b"host", b"testserver"), (b"cookie", f"crew_session={cookie}".encode())]}
    asyncio.run(gate(scope, receive, send))
    assert got[-1].get("more_body") is False
    return [m["body"] for m in got[1:] if m["body"]]


def test_an_open_stream_ends_with_the_session(app: Any) -> None:
    owner = owner_of(app)
    mei = join(app, owner, "member", "Mei Tan")
    gate, token, mei_id = signin.Gate(None, app.state.signin), mei.cookies["crew_session"], me(mei)["id"]
    assert len(_stream(gate, token, lambda: None)) == 4
    assert _stream(gate, token, lambda: owner.delete(f"/crew/signin/people/{mei_id}")) == [b"part0"]


def test_the_real_event_stream_ends_with_the_session(app: Any) -> None:
    import socket

    import httpx
    import uvicorn

    owner = owner_of(app)
    space = owner.post("/crew/bots", json={"name": "Sales"}).json()["id"]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    jar = {"crew_session": owner.cookies["crew_session"]}
    got: list[str] = []
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", cookies=jar, trust_env=False, timeout=10) as c:
            with c.stream("GET", f"/crew/spaces/{space}/events") as r:
                assert r.status_code == 200
                lines = r.iter_lines()
                assert next(lines) == ": connected"
                server_loop = server.servers[0].get_loop()
                emit = lambda t: server_loop.call_soon_threadsafe(app.state.crew.bus.emit, space, "message", {"message": t})  # noqa: E731
                emit("before")
                for line in lines:
                    got.append(line)
                    if "before" in line:
                        app.state.signin.sign_out_everywhere(me(owner)["id"])
                        emit("after")
    finally:
        server.should_exit = True
        thread.join(5)
    assert any("before" in x for x in got) and not any("after" in x for x in got)


def test_a_socket_needs_a_session_a_role_and_the_same_site(app: Any) -> None:
    @app.websocket("/crew/spaces/live")
    async def live(ws: WebSocket) -> None:
        await ws.accept()
        while True:
            await ws.send_text(await ws.receive_text())

    owner = owner_of(app)
    mei, ravi = join(app, owner, "member", "Mei Tan"), join(app, owner, "viewer", "Ravi Nair")
    for c, headers in ((visitor(app), {}), (ravi, {}), (owner, {"origin": "https://evil.example"})):
        with pytest.raises(WebSocketDisconnect) as no, c.websocket_connect("/crew/spaces/live", headers=headers):
            pass
        assert no.value.code == 1008
    with mei.websocket_connect("/crew/spaces/live") as ws:
        ws.send_text("hi")
        assert ws.receive_text() == "hi"
        owner.patch(f"/crew/signin/people/{me(mei)['id']}", json={"role": "viewer"})
        ws.send_text("still here?")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


# -- nothing private left lying about -----------------------------------------


def test_nothing_secret_in_logs_files_errors_or_activity(app: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    owner = owner_of(app)
    token = owner.post("/crew/signin/links", json={"role": "member"}).json()["token"]
    c = visitor(app)
    # A person can type the password in the wrong box, so what was typed is never written down.
    replies = [c.post("/crew/signin/enter", json={"email": PASSWORD, "password": PASSWORD}).text for _ in range(7)]
    replies += [c.post("/crew/signin/enter", json={"email": "jia@example.test", "password": [PASSWORD]}).text]
    replies += [c.post("/crew/signin/join", json={"token": token, "name": "Mei", "email": "bad", "password": PASSWORD}).text]
    replies += [c.post("/crew/signin/join", content=json.dumps({"token": token, "password": "\ud800" * 14, "name": "Mei Tan", "email": "m@example.test"}), headers={"content-type": "application/json"}).text]
    replies += [owner.get("/crew/signin/people").text, owner.get("/crew/activity").text]
    kept = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for secret in (PASSWORD, token, owner.cookies["crew_session"], owner.cookies["crew_browser"]):
        assert secret not in caplog.text and secret.encode() not in kept
        assert all(secret not in r for r in replies)
    assert (tmp_path / "signin.db").stat().st_mode & 0o777 == 0o600


def test_odd_bodies_are_refused_in_words(app: Any) -> None:
    c = visitor(app)
    for content, kind in ((b"[1]", "application/json"), (b"{", "application/json"), (b'{"email":"a@b"}', "text/plain"), (b"[" * 100_000, "application/json")):
        r = c.post("/crew/signin/enter", content=content, headers={"content-type": kind})
        assert r.status_code in {415, 422} and isinstance(r.json()["detail"], str)
    for value in (None, 5, {"a": 1}, "\x00", "x" * 5000):
        r = c.post("/crew/signin/enter", json={"email": value, "password": value})
        assert r.status_code in {401, 422}, value


# -- the pages ----------------------------------------------------------------


def test_the_pages_are_ascii_and_never_write_markup() -> None:
    for name in ("signin.html", "signin.css", "signin.js", "signin-app.js"):
        text = (UI / name).read_text(encoding="utf-8")
        assert text.isascii(), name
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "localStorage", "sessionStorage", "https://", " style="):
            assert bad not in text, f"{name} uses {bad}"


def test_the_app_pages_learn_who_is_signed_in_only_when_it_is_on(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env.setenv("CREW_UI_PLAIN", "1")  # the files as written; the packed page has its own tests
    app = make(tmp_path)
    owner = owner_of(app)
    for path in ("/app", "/desk"):
        assert '<script src="/signin-app.js"></script>' in owner.get(path).text
    assert owner.get("/signin-app.js").status_code == 200
    for asset in re.findall(r'(?:src|href)="(/[^"]+)"', visitor(app).get("/signin").text):
        assert visitor(app).get(asset).status_code == 200, asset


def test_a_phone_can_put_the_app_on_its_home_screen_before_anybody_signed_in(app: Any) -> None:
    """The phone asks for the name and the pictures without the session. With a 401 there, an iPhone keeps a bare bookmark: no screen
    of its own and no messages. There is nothing of the company in them."""
    door = visitor(app)
    got = door.get("/app.webmanifest")
    assert got.status_code == 200 and got.json()["display"] == "standalone" and got.json()["name"] == "Netie"
    for icon in {i["src"] for i in got.json()["icons"]} | {"/art/icon-180.png"}:
        assert door.get(icon).status_code == 200 and door.get(icon).headers["content-type"] == "image/png", icon
    page = door.get("/signin").text
    assert 'rel="manifest" href="/app.webmanifest"' in page and 'rel="apple-touch-icon"' in page
    assert door.get("/app").status_code in {302, 303, 307, 401} and door.get("/art/../app.js").status_code in {302, 303, 307, 401, 404}


def test_install_is_what_covers_the_app(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env.setattr(signin_routes, "install", lambda app, crew: None)
    open_ = TestClient(make(tmp_path))
    assert open_.get("/crew/spaces").status_code == 200
    # a page that shows each person their own things asks for the person itself, so it stays shut even then
    assert open_.get("/crew/bots").status_code == 401
