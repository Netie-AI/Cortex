"""The list of Netie apps on the server: what is let through, who is asked whether it runs, and who may change it (docs/SUITE.md)."""

from __future__ import annotations

import ast
import ipaddress
import json
import logging
import os
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import care, questions, suite, suite_list
from tests.crew_whole import Whole

SECRET = "hunter2-very-secret"
GOOD = [
    {"id": "crew", "name": "Crew", "url": "https://nas.example:8806/app"},
    {"id": "dms", "name": "DMS", "url": "https://nas.example:8090", "about": "Ask your business data", "viewers": True},
    {"id": "airgpt", "name": "AirGPT", "url": "http://nas.example:8765/"},
]


class Page:
    """Another app on this machine. ``answer`` is a number, or a function that writes on the line by itself."""

    def __init__(self, answer: int | Callable[[BaseHTTPRequestHandler], None] = 200, **headers: str) -> None:
        self.asked: list[tuple[str, dict[str, str]]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.asked.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                if callable(outer.answer):
                    return outer.answer(self)
                self.send_response(outer.answer, SECRET)
                for k, v in {"x-secret": SECRET, **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(SECRET.encode())

            def log_message(self, *a: Any) -> None:
                pass

        self.answer = answer
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_port
        self.base = f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def page() -> Iterator[Callable[..., Page]]:
    made: list[Page] = []

    def new(*a: Any, **k: Any) -> Page:
        made.append(Page(*a, **k))
        return made[-1]

    yield new
    for one in made:
        one.close()


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(suite, "health", suite_list.Health())
    monkeypatch.delenv(suite.FILE_ENV, raising=False)


@pytest.fixture
def quiet(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Nobody is asked anything; what would have been asked is written down."""
    asked: list[str] = []

    def ask(address: str) -> bool:
        asked.append(address)
        return True

    monkeypatch.setattr(suite, "health", suite_list.Health(ask))
    return asked


def put(folder: Path, value: Any) -> Path:
    path = folder / "suite.json"
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
    return path


# -- reading the file ------------------------------------------------------------------------


def test_a_good_list(tmp_path: Path) -> None:
    got = suite_list.read(put(tmp_path, {"apps": [*GOOD, {"id": "vault", "url": "HTTPS://Vault.Example:5000/x/"}]}))
    assert got.state == "ok" and got.left_out == ()
    assert [(a.id, a.name, a.url, a.viewers) for a in got.apps] == [
        ("crew", "Crew", "https://nas.example:8806/app", False),
        ("dms", "DMS", "https://nas.example:8090", True),
        ("airgpt", "AirGPT", "http://nas.example:8765/", False),
        ("vault", "OpenVault", "https://vault.example:5000/x/", False),
    ]
    assert got.apps[3].about == "Keys and passwords", "a list may leave the words out"


BAD_URLS = [
    None, 7, "", "   ", ["https://a.example"], {"href": "https://a.example"},
    "javascript:alert(1)", " javascript:alert(1)", "JaVaScRiPt://a.example/%0aalert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://a.example", "//a.example/", "a.example:8090", "https:a.example", "https:/a.example", "https://", "https:///a.example",
    f"https://owner:{SECRET}@a.example/", "https://owner@a.example/", "https://@a.example/", "https://a.example@evil.example/", "https://a.example\\@evil.example/", "https://a.example%40evil.example/",
    f"https://a.example/?token={SECRET}", f"https://a.example/#{SECRET}", "https://a.example/?", "https://a.example/s/Zx81kd92LLpq04mzTT17vbQ2", "https://a.example/app/9ae33bd5-5181-4879-9266-bb528f145724",
    "https://a.example/a b", "https://a.example/\nHost: evil", "https://a.example/\x00", "https://a.example/<b>", "https://a.example/\"onclick=", "https://\u0430.example/", "https://a.example\u202e/", "https://a..example/", "https://-a.example/", "https://a.example:0/", "https://a.example:99999/", "https://a.example:x/", "https://[::1/", "https://[fe80::1%eth0]/", "https://a.example/" + "a" * 400,
]  # fmt: skip


@pytest.mark.parametrize("url", BAD_URLS, ids=lambda u: str(u)[:40].encode("ascii", "replace").decode())
def test_a_bad_address_is_left_out_and_the_reason_repeats_nothing(tmp_path: Path, url: Any) -> None:
    got = suite_list.read(put(tmp_path, {"apps": [GOOD[0], {"id": "dms", "url": url}, GOOD[2]]}))
    assert [a.id for a in got.apps] == ["crew", "airgpt"], "the others stay"
    assert [(x.line, x.id, x.kept) for x in got.left_out] == [(2, "dms", False)]
    assert SECRET not in got.left_out[0].why and "evil" not in got.left_out[0].why and got.left_out[0].why.endswith(".")


@pytest.mark.parametrize("url", ["http://192.168.1.9:8090", "http://nas:8090/", "https://nas.tailnet-1a2b.ts.net:8806/app", "http://[fd7a:115c:a1e0::5]:8090/", "https://studio.example/deck_studio/v2/", "http://localhost:3000", "https://a.example/a-longer-name-for-a-page/", "https://a.example./"])
def test_a_plain_address_stays_as_it_is(url: str) -> None:
    assert suite_list.clean_url(f"  {url} ") == url


def test_lines_that_are_no_app(tmp_path: Path) -> None:
    lines = [None, 3, "crew", ["crew"], {}, {"id": None}, {"id": ["crew"]}, {"id": {"a": 1}}, {"id": "bank", "url": "https://bank.example"}, {"id": "__class__", "url": "https://x.example"}, {"id": "Crew", "url": "https://x.example"}, GOOD[1], GOOD[1]]
    got = suite_list.read(put(tmp_path, {"apps": lines}))
    assert [a.id for a in got.apps] == ["dms"] and [x.line for x in got.left_out] == [*range(1, 12), 13]
    assert got.left_out[-1].why == "It is in the list twice. The first one is used."


@pytest.mark.parametrize(
    ("text", "state"),
    [("", "broken"), ("{", "broken"), ("[]", "broken"), ("null", "broken"), ("3", "broken"), ('{"apps": {}}', "broken"), ('{"app": []}', "broken"), ("[" * 60_000, "broken"), ('{"apps": [' + "1" * 60_000 + "]}", "broken"), ('{"apps": []}', "ok"), ('\ufeff{"apps": []}', "ok"), ('{"apps": [], "pad": "' + "x" * 5_000_000 + '"}', "big")],
    ids=["empty", "cut", "list", "null", "number", "object", "other key", "deep", "long number", "no apps", "with a mark", "5 MB"],
)
def test_no_file_breaks_it(tmp_path: Path, text: str, state: str) -> None:
    got = suite_list.read(put(tmp_path, text))
    assert (got.state, got.apps) == (state, ())


def test_what_is_not_a_plain_file(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "raw.json").write_bytes(b"\xff\xfe\x00\x01")
    begun = time.monotonic()
    assert suite_list.read(tmp_path / "none.json").state == "none"
    assert suite_list.read(tmp_path).state == "closed"
    assert suite_list.read(tmp_path / "pipe").state == "closed"
    assert suite_list.read("/dev/zero").state == "closed"
    assert suite_list.read(tmp_path / "raw.json").state == "broken"
    assert time.monotonic() - begun < 1, "a pipe that nobody writes to holds nothing up"


def test_a_name_is_words_on_one_line(tmp_path: Path) -> None:
    lines = '{"apps": [{"id": "crew", "url": "https://a.example", "name": "<b>Crew</b>\\u202e\\n\\u0000 x\\ud800", "about": "' + "y" * 500 + '"}, {"id": "dms", "url": "https://b.example", "name": "\\u200b \\u2028"}]}'
    crew, dms = suite_list.read(put(tmp_path, lines)).apps
    assert crew.name == "<b>Crew</b> x" and len(crew.about) == 80 and dms.name == "DMS"


def test_another_app_can_take_the_reader_as_it_is() -> None:
    tree = ast.parse(Path(suite_list.__file__).read_text(encoding="utf-8"))
    from_ = {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module} | {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    import sys

    assert from_ <= set(sys.stdlib_module_names)


# -- who answers -------------------------------------------------------------------------------


def test_up_down_and_a_page_that_is_ill(page: Any) -> None:
    closed = page()
    closed.close()
    for status, up in ((200, True), (204, True), (401, True), (404, True), (500, False), (503, False)):
        assert suite_list.answers(page(status).base) is up, status
    assert suite_list.answers(closed.base) is False
    assert suite_list.answers(page(lambda h: h.wfile.write(b"SSH-2.0-OpenSSH_9.6\r\n")).base) is False, "that is not a web page"


def test_what_is_sent_is_a_plain_question(page: Any) -> None:
    there = page()
    assert suite_list.answers(f"http://localhost:{there.port}/health") is True
    path, headers = there.asked[0]
    assert path == "/health" and headers == {"host": f"localhost:{there.port}", "user-agent": "netie-suite", "accept": "*/*", "connection": "close"}


@pytest.mark.parametrize("to", ["http://169.254.169.254/latest/meta-data/", "trap"])
def test_a_redirect_is_an_answer_and_nobody_goes_there(page: Any, monkeypatch: pytest.MonkeyPatch, to: str) -> None:
    trap, real, went = page(), socket.create_connection, []
    monkeypatch.setattr(socket, "create_connection", lambda at, *a, **k: (went.append(at), real(at, *a, **k))[1])
    there = page(302, location=trap.base if to == "trap" else to)
    assert suite_list.answers(there.base) is True
    assert trap.asked == [] and went == [("127.0.0.1", there.port)]


FAR = ["169.254.169.254", "100.100.100.200", "fd00:ec2::254", "0.0.0.0", "::", "8.8.8.8", "2606:4700::1111", "192.0.2.1", "198.18.0.1", "224.0.0.1", "255.255.255.255", "fe80::1", "::ffff:169.254.169.254", "::ffff:8.8.8.8", "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1", "ff02::1", "172.32.0.1", "100.128.0.1", "11.0.0.1"]
CLOSE = ["127.0.0.1", "127.8.8.8", "10.1.2.3", "172.16.0.1", "172.31.255.254", "192.168.137.65", "100.95.23.108", "::1", "fd7a:115c:a1e0::5", "::ffff:192.168.1.2"]


def test_only_this_machine_and_private_networks_are_near() -> None:
    assert [a for a in FAR if suite_list.is_near(a)] == [] and [a for a in CLOSE if not suite_list.is_near(a)] == []


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every line that would be opened. Nothing is opened."""
    made: list[Any] = []

    def no(at: Any, *a: Any, **k: Any) -> Any:
        made.append(at)
        raise OSError("not in a test")

    monkeypatch.setattr(socket, "create_connection", no)
    return made


@pytest.mark.parametrize("address", [*(f"http://[{a}]/" if ":" in a else f"http://{a}/" for a in FAR), "http://2852039166/", "http://0xa9fea9fe/", "http://0251.0376.0251.0376/"])
def test_a_far_address_is_never_asked(calls: list[Any], tmp_path: Path, address: str) -> None:
    assert suite_list.answers(address) is None and calls == []
    got = suite_list.read(put(tmp_path, {"apps": [{**GOOD[1], "health": address}]}))
    assert [a.id for a in got.apps] == ["dms"], "the app stays in the menu"
    assert suite_list.Health().look(got.apps)["dms"] in {None, False} and not [c for c in calls if ipaddress.ip_address(c[0]) in ipaddress.ip_network("169.254.0.0/16")]


@pytest.mark.parametrize("points_to", [["169.254.169.254"], ["10.0.0.5", "169.254.169.254"], ["93.184.216.34"], ["127.0.0.1", "::ffff:169.254.169.254"]])
def test_a_name_that_points_away_is_not_asked(calls: list[Any], monkeypatch: pytest.MonkeyPatch, points_to: list[str]) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in points_to])
    assert suite_list.answers("http://metadata.google.internal/") is None and calls == []


def test_a_name_is_looked_up_once_and_that_address_is_called(calls: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """A name that says 10.0.0.5 when it is checked and 169.254.169.254 when it is called gets the first."""
    turns = iter([["10.0.0.5"], ["169.254.169.254"], ["169.254.169.254"]])
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in next(turns)])
    assert suite_list.answers("http://turns.example/") is False and calls == [("10.0.0.5", 80)]


def test_a_name_that_nobody_knows(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(*a: Any, **k: Any) -> Any:
        raise socket.gaierror("no such name")

    monkeypatch.setattr(socket, "getaddrinfo", gone)
    assert suite_list.answers("http://openvault:5000/") is False, "a container that is not there does not answer"
    assert suite_list.answers("https://studio.example/") is None, "without the internet nobody can tell"


def _drip(handler: BaseHTTPRequestHandler) -> None:
    try:
        for letter in b"HTTP/1.1 200 OK and it goes on and on and on and on":
            handler.wfile.write(bytes([letter]))
            handler.wfile.flush()
            time.sleep(0.4)
    except OSError:
        pass


@pytest.mark.parametrize("answer", [_drip, lambda h: time.sleep(20), lambda h: h.wfile.write(b"x" * 10_000_000)], ids=["a letter at a time", "never", "without end"])
def test_two_seconds_and_no_more(page: Any, answer: Any) -> None:
    there, begun = page(answer), time.monotonic()
    assert suite_list.answers(there.base) is False
    assert time.monotonic() - begun < 2.6


def test_all_are_asked_side_by_side_and_once_a_minute(page: Any) -> None:
    now = [100.0]
    slow = [page(lambda h: time.sleep(20)) for _ in range(4)]
    quick = page()
    apps = [suite_list.App(i, i, p.base) for i, p in zip(["dms", "airgpt", "deck", "meet"], slow, strict=True)] + [suite_list.App("track", "track", quick.base)]
    health, begun = suite_list.Health(clock=lambda: now[0]), time.monotonic()
    seen: list[Any] = []
    crowd = [threading.Thread(target=lambda: seen.append(health.look(apps))) for _ in range(8)]
    for one in crowd:
        one.start()
    for one in crowd:
        one.join()
    assert time.monotonic() - begun < 3.2 and len(seen) == 8
    assert all(s == {"dms": False, "airgpt": False, "deck": False, "meet": False, "track": True} for s in seen)
    assert [len(p.asked) for p in (*slow, quick)] == [1, 1, 1, 1, 1], "eight people opened the menu, each app was asked once"
    now[0] += 59
    health.look(apps[-1:])
    assert len(quick.asked) == 1
    now[0] += 2
    quick.answer = 503
    assert health.look(apps[-1:]) == {"track": False} and len(quick.asked) == 2


def test_an_app_beside_this_one_is_called_down_only_when_that_is_known(tmp_path: Path) -> None:
    """From inside a container a machine often cannot reach itself by the name people use. On 2026-12-25 three apps that worked
    stood there as "Not answering" for that reason."""
    host = "https://netie.example"
    apps = {a.id: a for a in suite_list.read(put(tmp_path, {"apps": [
        {"id": "crew", "url": f"{host}:8806/app"}, {"id": "meet", "url": f"{host}:8793/"}, {"id": "track", "url": f"{host}:8791/", "health": "http://127.0.0.1:8791/"},
        {"id": "deck", "url": "https://other.example/"}]})).apps}
    others = [apps[i] for i in ("meet", "track", "deck")]
    assert suite_list.Health(lambda a: False).look(others, here=apps["crew"]) == {"meet": None, "track": False, "deck": False}
    assert suite_list.Health(lambda a: True).look(others, here=apps["crew"]) == {"meet": True, "track": True, "deck": True}
    assert suite_list.Health(lambda a: False).look(others) == {"meet": False, "track": False, "deck": False}, "nobody says who looks"


@pytest.mark.parametrize("own", ["http://127.0.0.1:8765/", "http://localhost:8765", "http://[::1]:8765/", "http://air.localhost:8765/"])
def test_an_app_on_the_computer_of_whoever_looks_is_not_called_down(tmp_path: Path, quiet: list[str], own: str) -> None:
    """AirGPT runs on a person's own computer. In the list of a Crew that stands on a server its address means that computer, not the server."""
    apps = {a.id: a for a in suite_list.read(put(tmp_path, {"apps": [GOOD[0], {"id": "airgpt", "url": own}, {"id": "deck", "url": own, "health": "http://127.0.0.1:18450/health"}]})).apps}
    assert suite.health.look([apps["airgpt"], apps["deck"]], here=apps["crew"]) == {"airgpt": None, "deck": True}
    assert quiet == ["http://127.0.0.1:18450/health"], "a health address is always the server's own"
    alone = suite_list.clean_app({"id": "crew", "url": "http://127.0.0.1:8020/app"})
    assert suite.health.look([apps["airgpt"]], here=alone) == {"airgpt": True} and len(quiet) == 2, "all of it on one computer: then it can be asked"
    assert suite.health.look([apps["airgpt"]]) == {"airgpt": True}, "and where nobody says who looks"


def test_a_certificate_that_nobody_knows_is_still_an_answer(tmp_path: Path) -> None:
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=nas"], check=True, capture_output=True, timeout=60)
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.handle_error = lambda *a: None  # type: ignore[method-assign]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert suite_list.answers(f"https://127.0.0.1:{server.server_port}/") is True
        assert suite_list.answers(f"http://127.0.0.1:{server.server_port}/") is False
    finally:
        server.shutdown()
        server.server_close()


# -- what each person gets ----------------------------------------------------------------------


@pytest.fixture
def signed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Whole]:
    whole = Whole(tmp_path, monkeypatch, signed=True)
    yield whole
    whole.close()


@pytest.fixture
def alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Whole]:
    whole = Whole(tmp_path, monkeypatch)
    yield whole
    whole.close()


def test_the_answer_of_the_contract(alone: Whole, quiet: list[str]) -> None:
    put(alone.folder, {"apps": [*GOOD, {"id": "deck", "url": "http://10.0.0.9:8450", "health": "http://127.0.0.1:8450/health"}]})
    got = alone.owner().get("/crew/suite").json()
    assert got == {
        "here": "crew",
        "apps": [
            {"id": "crew", "name": "Crew", "url": "https://nas.example:8806/app", "about": "Helpers, jobs, mail, tasks", "up": True, "needs": 0},
            {"id": "dms", "name": "DMS", "url": "https://nas.example:8090", "about": "Ask your business data", "up": True, "needs": None},
            {"id": "airgpt", "name": "AirGPT", "url": "http://nas.example:8765/", "about": "Chat on your own computer", "up": True, "needs": None},
            {"id": "deck", "name": "Deck Studio", "url": "http://10.0.0.9:8450", "about": "Slides and documents", "up": True, "needs": None},
        ],
        "can": {"change": True},
    }
    assert sorted(quiet) == ["http://127.0.0.1:8450/health", "http://nas.example:8765/", "https://nas.example:8090"], "Crew does not ask itself"


def test_without_a_file_there_is_only_crew(alone: Whole) -> None:
    one = alone.owner()
    got = one.get("/crew/suite").json()
    assert [(a["id"], a["url"], a["up"]) for a in got["apps"]] == [("crew", "http://127.0.0.1/app", True)]


def test_nothing_that_another_app_said_is_passed_on(alone: Whole, page: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    there, sick = page(), page(500)
    put(alone.folder, {"apps": [{"id": "crew", "url": "http://127.0.0.1:8020/app"}, {**GOOD[1], "health": there.base}, {**GOOD[2], "url": sick.base}]})
    one = alone.owner()
    got, setup, tried, line = one.get("/crew/suite"), one.get("/crew/suite/setup"), one.post("/crew/suite/try", json={"url": sick.base}), suite.care_line(alone.folder)
    assert [a["up"] for a in got.json()["apps"]] == [True, True, False] and tried.json() == {"up": False, "say": "It does not answer."}
    assert line == {"state": "warn", "say": "AirGPT does not answer.", "do": "Ask whoever looks after it to start it."}
    said = got.text + str(got.headers) + setup.text + tried.text + str(line) + caplog.text
    assert SECRET not in said and there.base not in got.text, "not a word of the answer, and the health address stays here"


def test_a_password_in_the_file_never_leaves_it(alone: Whole, quiet: list[str], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    put(alone.folder, {"apps": [GOOD[0], {"id": "dms", "name": SECRET, "url": f"https://owner:{SECRET}@nas.example"}, {**GOOD[2], "health": f"http://127.0.0.1/?key={SECRET}"}]})
    one = alone.owner()
    got, setup, checks = one.get("/crew/suite"), one.get("/crew/suite/setup"), one.get("/crew/care")
    assert [a["id"] for a in got.json()["apps"]] == ["crew", "airgpt"]
    assert setup.json()["left_out"] == [
        {"line": 2, "id": "dms", "name": "DMS", "why": "The address has a sign-in in it. Write it without.", "kept": False},
        {"line": 3, "id": "airgpt", "name": "AirGPT", "why": "Its health address is not used. The address has a ? or a # in it. A key could stand there, so write it without.", "kept": True},
    ]
    said = next(c for c in checks.json()["health"]["checks"] if c["id"] == "netie_apps")
    assert said["state"] == "warn" and said["say"] == "DMS: The address has a sign-in in it. Write it without. And 1 more."
    assert SECRET not in got.text + setup.text + checks.text + caplog.text and quiet == ["http://nas.example:8765/"] * len(quiet)


def test_a_viewer_sees_what_the_owner_opened_and_no_trace_of_the_rest(signed: Whole, quiet: list[str]) -> None:
    put(signed.folder, {"apps": [*GOOD, {"id": "vault", "url": "https://keys.example", "viewers": "true"}]})
    owner = signed.owner()
    ben, vic = signed.join(owner, "Ben Member"), signed.join(owner, "Vic Viewer", "viewer")
    assert [a["id"] for a in owner.get("/crew/suite").json()["apps"]] == ["crew", "dms", "airgpt", "vault"]
    member = ben.get("/crew/suite").json()
    assert [a["id"] for a in member["apps"]] == ["crew", "dms", "airgpt", "vault"] and member["can"] == {"change": False}
    seen = vic.get("/crew/suite")
    assert seen.status_code == 200, "a viewer starts without Money, and this is not money"
    assert [(a["id"], a["needs"]) for a in seen.json()["apps"]] == [("crew", None), ("dms", None)]
    assert "airgpt" not in seen.text and "keys.example" not in seen.text, "true is true, not a word"
    assert signed.client().get("/crew/suite").status_code == 401


def test_a_viewers_look_asks_nothing_about_what_they_cannot_see(signed: Whole, quiet: list[str]) -> None:
    put(signed.folder, {"apps": GOOD})
    vic = signed.join(signed.owner(), "Vic Viewer", "viewer")
    assert quiet == []
    assert vic.get("/crew/suite").status_code == 200
    assert quiet == ["https://nas.example:8090"]


def test_a_guest_of_the_public_demo_sees_crew_alone(signed: Whole, quiet: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """A guest comes in with one press and is a viewer. The addresses of this company are not for them."""
    monkeypatch.setenv("CREW_GUEST_DEMO_ENABLED", "1")
    put(signed.folder, {"apps": GOOD})
    signed.owner()
    guest = signed.client()
    assert guest.post("/crew/signin/guest-demo").json()["guest_demo"] is True
    seen = guest.get("/crew/suite", headers={"x-netie-company": "guest-demo"})  # the page of a guest is drawn for the demo company
    assert seen.status_code == 200 and [a["id"] for a in seen.json()["apps"]] == ["crew"]
    assert "nas.example" not in seen.text and quiet == []


def test_the_reader_alone_keeps_back_what_a_viewer_may_not_see(tmp_path: Path) -> None:
    """Other apps take only this file, without the route of Crew in front of it."""
    apps = suite_list.read(put(tmp_path, {"apps": GOOD})).apps
    assert [a["id"] for a in suite_list.public(apps, {}, here="airgpt", viewer=True)] == ["dms", "airgpt"]
    assert [a["id"] for a in suite_list.public(apps, {}, here="airgpt")] == ["crew", "dms", "airgpt"]


@pytest.mark.parametrize("who", ["member", "viewer"])
def test_only_an_owner_sees_the_page_and_changes_the_list(signed: Whole, page: Any, who: str) -> None:
    there, path = page(), put(signed.folder, {"apps": GOOD})
    before = path.read_bytes()
    other = signed.join(signed.owner(), "Ben Other", who)
    assert other.get("/crew/suite/setup").status_code == 403
    assert other.put("/crew/suite/setup", json={"seen": suite_list.read(path).seen, "apps": []}).status_code == 403
    assert other.post("/crew/suite/try", json={"url": there.base}).status_code == 403
    assert path.read_bytes() == before and there.asked == [], "nobody else can make the server ask"


def test_not_on_the_desk_of_the_operator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    whole = Whole(tmp_path, monkeypatch, CREW_AUDIENCE="operator")
    try:
        assert whole.owner().get("/crew/suite").status_code == 404
    finally:
        whole.close()


# -- the owner's page ------------------------------------------------------------------------------


def line(app: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {k: v for k, v in {**app, **more}.items() if k in {"id", "name", "url", "about", "health", "viewers"}}


def test_an_owner_adds_orders_opens_and_takes_out(alone: Whole, quiet: list[str]) -> None:
    one, path = alone.owner(), alone.folder / "suite.json"
    first = one.get("/crew/suite/setup").json()
    assert (first["state"], first["seen"], first["can"], first["left_out"]) == ("none", "", {"change": True}, [])
    assert [(a["id"], a["url"]) for a in first["apps"]] == [("crew", "")], "how Crew is reached is for the browser to say"
    assert [f["id"] for f in first["free"]] == ["dms", "airgpt", "deck", "meet", "track", "vault"]
    crew = line(first["apps"][0], url="https://nas.example:8806/app")
    got = one.put("/crew/suite/setup", json={"seen": "", "apps": [crew, {"id": "dms", "url": "https://nas.example:8090/"}, {"id": "meet", "url": "http://10.0.0.7:8815", "health": "http://127.0.0.1:8815/healthz", "name": "\u4f1a\u8bae"}]})
    assert got.status_code == 200, got.text
    assert [(a["id"], a["name"], a["viewers"], a["health"]) for a in got.json()["apps"]] == [("crew", "Crew", True, ""), ("dms", "DMS", False, ""), ("meet", "\u4f1a\u8bae", False, "http://127.0.0.1:8815/healthz")]
    kept = json.loads(path.read_text())
    assert [a["id"] for a in kept["apps"]] == ["crew", "dms", "meet"] and path.stat().st_mode & 0o777 == 0o600
    rows = {a["id"]: line(a) for a in got.json()["apps"]}
    got = one.put("/crew/suite/setup", json={"seen": got.json()["seen"], "apps": [rows["meet"], rows["crew"], {**rows["dms"], "viewers": True}]}).json()
    assert [(a["id"], a["viewers"]) for a in got["apps"]] == [("meet", False), ("crew", True), ("dms", True)]
    got = one.put("/crew/suite/setup", json={"seen": got["seen"], "apps": [rows["crew"]]}).json()
    assert [a["id"] for a in got["apps"]] == ["crew"] and len(got["free"]) == 6
    said = one.get("/crew/activity").text
    assert said.count("changed the Netie apps") == 3 and "Crew, DMS, Meetings" in said and "nas.example" not in said, "names, never an address"
    assert not list(alone.folder.glob("suite-*")), "nothing is left lying about"


def test_a_change_meanwhile_is_not_written_over(alone: Whole, quiet: list[str]) -> None:
    one, path = alone.owner(), put(alone.folder, {"apps": GOOD})
    seen = one.get("/crew/suite/setup").json()["seen"]
    put(alone.folder, {"apps": GOOD[:2]})
    got = one.put("/crew/suite/setup", json={"seen": seen, "apps": []})
    assert got.status_code == 409 and [a["id"] for a in json.loads(path.read_text())["apps"]] == ["crew", "dms"]


@pytest.mark.parametrize("bad", [{"id": "dms", "url": f"https://a:{SECRET}@b.example"}, {"id": "bank", "url": "https://b.example"}, {"id": "dms", "url": "javascript:1"}, {"id": "dms", "url": "https://b.example", "health": "http://169.254.169.254/"}, {"id": "crew", "url": "https://b.example"}])
def test_a_bad_line_changes_nothing(alone: Whole, quiet: list[str], bad: dict[str, Any]) -> None:
    one, path = alone.owner(), put(alone.folder, {"apps": GOOD})
    before = path.read_bytes()
    got = one.put("/crew/suite/setup", json={"seen": suite_list.read(path).seen, "apps": [GOOD[0], bad]})
    assert got.status_code == 422 and SECRET not in got.text and path.read_bytes() == before


def test_what_this_copy_does_not_know_stays_until_an_owner_takes_it_out(alone: Whole, quiet: list[str]) -> None:
    newer = {"id": "scan", "url": "https://scan.example", "extra": [1]}
    path = put(alone.folder, {"made_by": "installer 9", "apps": [{**GOOD[0], "icon": "x"}, newer, {"id": "dms", "url": "nonsense"}, GOOD[2], "junk"]})
    one = alone.owner()
    page = one.get("/crew/suite/setup").json()
    assert [(x["line"], x["name"]) for x in page["left_out"]] == [(2, "Line 2"), (3, "DMS"), (5, "Line 5")]
    rows = [line(a) for a in page["apps"]]
    page = one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [*rows, {"id": "dms", "url": "https://nas.example:8090"}]}).json()
    kept = json.loads(path.read_text())
    assert kept["made_by"] == "installer 9" and kept["apps"][0]["icon"] == "x"
    assert [a["id"] if isinstance(a, dict) else a for a in kept["apps"]] == ["crew", "airgpt", "dms", "scan", "junk"], "a good line takes the place of the bad one"
    page = one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [line(a) for a in page["apps"]], "drop": [x["line"] for x in page["left_out"]]}).json()
    assert page["left_out"] == [] and [a["id"] for a in json.loads(path.read_text())["apps"]] == ["crew", "airgpt", "dms"]


@pytest.mark.parametrize("wrong", [["x"], {"a": 1}, None, 3], ids=["a list", "an object", "nothing", "a number"])
def test_a_line_whose_id_is_no_word_stops_nobody(alone: Whole, quiet: list[str], wrong: Any) -> None:
    odd = {"id": wrong, "url": "http://a"}
    one, path = alone.owner(), put(alone.folder, {"apps": [odd]})
    page = one.get("/crew/suite/setup").json()
    got = one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [{"id": "dms", "url": "https://nas.example:8090"}]})
    assert got.status_code == 200, got.text
    assert odd in json.loads(path.read_text())["apps"], "what nobody here knows stays until an owner takes it out"


@pytest.mark.parametrize(("text", "state"), [("{oh no", "broken"), ('{"apps": [], "pad": "' + "x" * 70_000 + '"}', "big")])
def test_a_broken_file_is_said_and_can_be_begun_again(alone: Whole, quiet: list[str], text: str, state: str) -> None:
    one, path = alone.owner(), put(alone.folder, text)
    assert [a["id"] for a in one.get("/crew/suite").json()["apps"]] == ["crew"], "the menu stands"
    page = one.get("/crew/suite/setup").json()
    assert page["state"] == state and page["say"].endswith("so only Crew is in the menu.")
    assert suite.care_line(alone.folder)["state"] == "warn"
    got = one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [GOOD[0]]})
    assert got.status_code == 200 and got.json()["state"] == "ok"
    assert (alone.folder / "suite.json.before").read_text() == text, "what was there is not thrown away"
    assert [a["id"] for a in json.loads(path.read_text())["apps"]] == ["crew"]


def test_a_file_that_other_apps_read_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet: list[str]) -> None:
    shared, own = tmp_path / "shared", tmp_path / "crew"
    shared.mkdir()
    own.mkdir()
    (shared / "real.json").write_text(json.dumps({"apps": GOOD}))
    (shared / "real.json").chmod(0o640)
    (shared / "suite.json").symlink_to(shared / "real.json")
    whole = Whole(own, monkeypatch, **{suite.FILE_ENV: str(shared / "suite.json")})
    try:
        one = whole.owner()
        page = one.get("/crew/suite/setup").json()
        assert [a["id"] for a in page["apps"]] == ["crew", "dms", "airgpt"]
        assert one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [line(a) for a in page["apps"][:2]]}).status_code == 200
        assert (shared / "suite.json").is_symlink() and (shared / "real.json").stat().st_mode & 0o777 == 0o640
        assert [a["id"] for a in json.loads((shared / "real.json").read_text())["apps"]] == ["crew", "dms"]
        # A single file that is mounted into a container cannot be replaced, only written.
        monkeypatch.setattr(suite.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(16, "busy")))
        page = one.get("/crew/suite/setup").json()
        got = one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": [line(page["apps"][0])]})
        assert got.status_code == 200 and [a["id"] for a in json.loads((shared / "real.json").read_text())["apps"]] == ["crew"]
        assert sorted(p.name for p in shared.iterdir()) == ["real.json", "suite.json"]
        monkeypatch.setattr(suite, "_may_change", lambda path: False)
        page = one.get("/crew/suite/setup").json()
        assert page["can"] == {"change": False}
        assert one.put("/crew/suite/setup", json={"seen": page["seen"], "apps": []}).status_code == 403
    finally:
        whole.close()


def test_a_press_on_test_asks_now(alone: Whole, page: Any) -> None:
    one, there, sick, away = alone.owner(), page(), page(500), page()
    away.close()

    def tried(**body: str) -> tuple[Any, str]:
        got = one.post("/crew/suite/try", json=body).json()
        return got["up"], got["say"]

    assert tried(url=there.base) == (True, "It answers.")
    assert tried(url=there.base) == (True, "It answers.") and len(there.asked) == 1, "ten presses are not ten questions"
    assert tried(url=away.base) == (False, "It does not answer.") and tried(url=sick.base) == (False, "It does not answer.")
    assert tried(url=away.base, health=there.base + "/health") == (False, "It runs, but nothing answers at its address.")
    assert tried(url="http://203.0.113.9/") == (None, "It is not on this machine or a private network, so it was not asked.")
    assert one.post("/crew/suite/try", json={"url": "http://169.254.169.254/latest"}).json()["up"] is None
    assert one.post("/crew/suite/try", json={"url": there.base, "health": "http://169.254.169.254/"}).status_code == 422
    assert one.post("/crew/suite/try", json={"url": "file:///etc/passwd"}).status_code == 422


def test_airgpt_on_a_laptop_in_the_list_of_a_crew_on_a_server(alone: Whole, quiet: list[str]) -> None:
    """It stands on the laptop, at 127.0.0.1. Nobody but the browser there can tell if it runs, so it is not grey and Care says nothing."""
    apps = [{"id": "crew", "url": "https://nas.example:8806/app"}, {"id": "airgpt", "url": "http://127.0.0.1:8765/"}, {"id": "dms", "url": "https://nas.example:8090"}]
    put(alone.folder, {"apps": apps})
    one = alone.owner()
    assert [(a["id"], a["up"]) for a in one.get("/crew/suite").json()["apps"]] == [("crew", True), ("airgpt", None), ("dms", True)]
    assert [a["up"] for a in one.get("/crew/suite/setup").json()["apps"]] == [True, None, True]
    assert suite.care_line(alone.folder) == {"state": "ok", "say": "2 other Netie apps in the menu.", "do": ""}
    assert one.post("/crew/suite/try", json={"url": "http://127.0.0.1:8765/"}).json() == {"up": None, "say": "It is on the computer of whoever opens it, so it was not asked."}
    assert quiet == ["https://nas.example:8090"], "the server never asked itself in its place"


# -- the number beside Crew ------------------------------------------------------------------------


def test_what_waits_for_this_person_is_counted(signed: Whole, quiet: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    put(signed.folder, {"apps": GOOD})
    owner = signed.owner()
    ben, vic = signed.join(owner, "Ben Member"), signed.join(owner, "Vic Viewer", "viewer")
    me = owner.get("/crew/signin/me").json()["person"]["id"]
    helper = owner.post("/crew/bots", json={"name": "Stock", "job": "Watches"}).json()["id"]
    private = owner.post("/crew/netie/threads", json={}).json()["id"]
    asked = {"question": "Which one?", "options": [{"label": "A"}, {"label": "B"}]}
    kept = questions.store_for(signed.folder)
    kept.ask(helper, "Stock", asked)
    kept.ask(private, "Netie", asked)
    lead = signed.crew.runtime.ensure_manager(helper)
    signed.crew.store.create_confirm(helper, run_id=signed.crew.store.create_run(helper)["id"], agent_id=lead["id"], tool="web_fetch", args={"url": "https://a.example"})

    def crew(who: Any) -> Any:
        return next(a["needs"] for a in who.get("/crew/suite").json()["apps"] if a["id"] == "crew")

    assert me and crew(owner) == 3 and crew(ben) == 2, "a private thread is its owner's"
    room = suite.bots.BotStore(signed.crew.store).make_page_room("A job", "jobs/abc", "")
    kept.ask(room, "Helper", asked)
    assert crew(ben) == 2, "what is asked inside a job is counted with the job"
    monkeypatch.setitem(suite.NEEDS, "jobs", lambda crew, who: 4)
    assert crew(ben) == 6
    vic_id = vic.get("/crew/signin/me").json()["person"]["id"]
    assert crew(vic) is None
    owner.patch(f"/crew/signin/people/{vic_id}", json={"money": True})
    assert crew(vic) is None, "a viewer cannot answer, so nothing waits for them"


def test_a_count_that_breaks_leaves_the_menu(alone: Whole, quiet: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(suite.NEEDS, "jobs", lambda crew, who: 1 // 0)
    put(alone.folder, {"apps": GOOD})
    got = alone.owner().get("/crew/suite")
    assert got.status_code == 200 and [a["needs"] for a in got.json()["apps"]] == [None, None, None]


# -- Care ------------------------------------------------------------------------------------------


def test_care_says_it_in_one_line(tmp_path: Path, quiet: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    store = care.CareStore(tmp_path)

    def said() -> tuple[str, str]:
        got = care.run_check(store, "netie_apps")
        return got["state"], got["say"]

    assert said() == ("off", "No other Netie app is in the menu.")
    put(tmp_path, {"apps": GOOD})
    assert said() == ("ok", "2 other Netie apps in the menu.")
    monkeypatch.setattr(suite, "health", suite_list.Health(lambda a: "8090" not in a))
    assert said() == ("ok", "2 other Netie apps in the menu."), "asked at the name of this machine, which it often cannot reach itself"
    put(tmp_path, {"apps": [a | {"health": "http://127.0.0.1:8090/health"} if a["id"] == "dms" else a for a in GOOD]})
    assert said() == ("warn", "DMS does not answer.")
    put(tmp_path, {"apps": [GOOD[0], {"id": "scan", "url": "https://x.example"}]})
    assert said() == ("warn", "Line 2: This copy does not know this app.")
    put(tmp_path, "no")
    assert said() == ("warn", "The list cannot be read, so only Crew is in the menu.")
