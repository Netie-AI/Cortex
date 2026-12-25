"""The door of a helper's computer: what it opens, and every way round it we know. No browser is needed."""

from __future__ import annotations

import asyncio
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.crew_box_site import BOX, Site

import door  # isort: skip
import gate  # isort: skip
import look  # isort: skip

INSIDE = [
    "127.0.0.1", "127.1", "127.0.0.1.", "2130706433", "0x7f000001", "0x7f.1", "017700000001", "0177.0.0.1", "0", "0.0.0.0", "10.1.2.3", "10.0.0.1:80", "172.16.0.1", "172.31.255.255", "192.168.1.1", "3232235777", "0xc0a80101",
    "100.64.0.1", "100.95.1.2", "100.127.255.254", "169.254.169.254", "2852039166", "168.63.129.16", "100.100.100.200", "192.0.0.192", "192.0.2.1", "198.18.0.1", "203.0.113.9", "224.0.0.1", "240.0.0.1", "255.255.255.255",
    "[::1]", "::1", "::", "[::ffff:127.0.0.1]", "::ffff:7f00:1", "::ffff:0:127.0.0.1", "::7f00:1", "64:ff9b::7f00:1", "64:ff9b:1::1", "2002:7f00:1::", "2002:c0a8:101::1", "2001:0:4136:e378:8000:63bf:807f:fffe", "2606:4700::5efe:7f00:1",
    "fe80::1", "fe80::1%eth0", "fc00::1", "fd12::1", "fd00:ec2::254", "fec0::1", "ff02::1", "2001:db8::1",
    "\uff11\uff12\uff17.0.0.1", "127\u30020\u30020\u30021", "\u2460\u2461\u2466.0.0.1",
    "localhost", "LOCALHOST", "localhost.", "a.localhost", "nas", "nas.local", "router.lan", "x.internal", "metadata.google.internal", "host.docker.internal", "box.ts.net", "a.home.arpa", "a.corp", "x.test", "1.2.3.4.5", "256.256.256.256", "99999999999", "", " ", "a b.com", "a@b.com", "a/b.com",
]  # fmt: skip


@pytest.mark.parametrize("host", INSIDE)
def test_an_address_of_a_house_is_refused_however_it_is_written(host: str) -> None:
    assert door.refuse_host(host), host


@pytest.mark.parametrize("host", ["8.8.8.8", "134744072", "0x08080808", "example.com", "EXAMPLE.com.", "b\u00fccher.de", "2606:4700::1111", "[2606:4700::1111]", "nas.company.com", "local.gov.example.org", "testing.com", "10.example.com"])
def test_a_public_address_is_not(host: str) -> None:
    assert not door.refuse_host(host), host


def answers(*rounds: list[str]) -> Any:
    left = list(rounds)

    async def lookup(_host: str, _port: int) -> list[str]:
        return left.pop(0) if len(left) > 1 else left[0]

    return lookup


@pytest.mark.parametrize("found", [["10.0.0.5"], ["8.8.8.8", "192.168.0.4"], ["::ffff:10.0.0.1"], ["fe80::1%eth0"], ["127.0.0.1"], ["100.100.1.1"], ["2002:a00:1::"], ["not an address"]])
def test_a_name_that_leads_inside_is_refused(found: list[str]) -> None:
    one = door.Door(lookup=answers(found))
    with pytest.raises(door.Refused, match="private network"):
        asyncio.run(one.addresses("nice.example.com", 443))


def test_a_name_that_changes_its_answer_is_dialled_where_it_was_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    dialled = []

    async def connect(host: str, port: int, **_k: Any) -> Any:
        dialled.append(host)
        raise OSError

    monkeypatch.setattr(door.asyncio, "open_connection", connect)
    one = door.Door(lookup=answers(["8.8.8.8"], ["10.0.0.1"], ["10.0.0.1"]))
    with pytest.raises(door.Refused):
        asyncio.run(one.dial("turns.example.com", 443, 443))
    assert dialled == ["8.8.8.8"]  # looked up once, and never by the name
    with pytest.raises(door.Refused, match="private"):  # the next request is checked anew
        asyncio.run(one.dial("turns.example.com", 443, 443))


def test_the_far_end_is_looked_at_once_more(monkeypatch: pytest.MonkeyPatch) -> None:
    class Writer:
        def get_extra_info(self, _n: str) -> tuple[str, int]:
            return ("192.168.1.9", 443)

        def close(self) -> None:
            pass

    async def connect(*_a: Any, **_k: Any) -> Any:
        return None, Writer()

    monkeypatch.setattr(door.asyncio, "open_connection", connect)
    with pytest.raises(door.Refused, match="private"):
        asyncio.run(door.Door(lookup=answers(["8.8.8.8"])).dial("a.example.com", 443, 443))


def test_the_servers_own_public_address_can_be_shut_too() -> None:
    one = door.Door(shut=door.networks("93.184.216.34, 2606:2800::/32"), lookup=answers(["93.184.216.34"]))
    for host in ("a.example.com", "93.184.216.34", "2606:2800::1", "::ffff:93.184.216.34"):
        with pytest.raises(door.Refused):
            asyncio.run(one.addresses(host, 443))


class Running:
    """A door on a socket of its own, spoken to by hand."""

    def __init__(self, folder: Path, one: door.Door) -> None:
        self.path, self.door = folder / "o.sock", one
        ready = threading.Event()

        async def go() -> None:
            self.loop = asyncio.get_running_loop()
            server = await asyncio.start_unix_server(one.out, str(self.path), limit=door.HEAD)
            ready.set()
            async with server:
                await server.serve_forever()

        threading.Thread(target=lambda: asyncio.run(go()), daemon=True).start()
        assert ready.wait(5)

    def say(self, raw: bytes, then: bytes = b"", *, read_all: bool = True) -> bytes:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(str(self.path))
            s.sendall(raw)
            got = b""
            while piece := s.recv(65536):
                got += piece
                if then and b"\r\n\r\n" in got:
                    s.sendall(then)
                    then = b""
                elif not read_all:
                    break
            return got


@pytest.fixture
def site() -> Any:
    made = Site()
    yield made
    made.close()


def test_only_plain_web_requests_go_through_the_door(tmp_path: Path, site: Site) -> None:
    here = ("127.0.0.1", site.port)
    run = Running(tmp_path, door.Door(names={"shop.test:80": here, "shop.test:443": here}))
    assert b"200" in run.say(b"GET http://shop.test/search HTTP/1.1\r\nHost: shop.test\r\nProxy-Connection: keep-alive\r\n\r\n").split(b"\r\n")[0]
    assert site.got[-1][:3] == ("GET", "shop.test", "/search")
    refused = {
        b"GET http://127.0.0.1:%d/ HTTP/1.1\r\n\r\n" % site.port: b"private", b"GET http://192.168.1.1/ HTTP/1.1\r\n\r\n": b"private", b"CONNECT 10.0.0.1:443 HTTP/1.1\r\n\r\n": b"private", b"CONNECT [::1]:443 HTTP/1.1\r\n\r\n": b"private",
        b"CONNECT example.com:22 HTTP/1.1\r\n\r\n": b"port", b"CONNECT example.com:80 HTTP/1.1\r\n\r\n": b"live", b"GET http://example.com:8080/ HTTP/1.1\r\n\r\n": b"port", b"GET ftp://example.com/ HTTP/1.1\r\n\r\n": b"odd",
        b"GET /only/a/path HTTP/1.1\r\nHost: x\r\n\r\n": b"odd", b"GET http://user:pw@example.com/ HTTP/1.1\r\n\r\n": b"odd", b"GET http://shop.test/ HTTP/1.1\r\nUpgrade: websocket\r\n\r\n": b"live", b"CONNECT nas:443 HTTP/1.1\r\n\r\n": b"name",
        b"GET http://shop.test/ HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n": b"odd", b"GET http://shop.test/ HTTP/1.1\r\nbad header\r\n\r\n": b"odd",
    }  # fmt: skip
    before = len(site.got)
    for raw, why in refused.items():
        got = run.say(raw)
        assert got.startswith(b"HTTP/1.1 403") and b"X-Netie-Why: " + why in got, (raw, got[:200])
    assert len(site.got) == before


def test_a_second_request_on_one_line_never_reaches_the_first_website(tmp_path: Path, site: Site) -> None:
    run = Running(tmp_path, door.Door(names={"shop.test:80": ("127.0.0.1", site.port)}))
    got = run.say(b"GET http://shop.test/search HTTP/1.1\r\nHost: shop.test\r\n\r\nGET http://other.test/secret HTTP/1.1\r\nHost: other.test\r\n\r\n")
    assert b"connection: close" in got.lower()
    time.sleep(0.1)
    assert [p for _m, _h, p, _b in site.got] == ["/search"]


def _hello(protocols: list[str]) -> bytes:
    """The first words of TLS as Python says them."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    if protocols:
        context.set_alpn_protocols(protocols)
    coming, going = ssl.MemoryBIO(), ssl.MemoryBIO()
    one = context.wrap_bio(coming, going, server_hostname="shop.test")
    with pytest.raises(ssl.SSLWantReadError):
        one.do_handshake()
    return going.read()


def test_a_live_connection_is_known_by_its_first_words(tmp_path: Path, site: Site) -> None:
    assert door.alpn(_hello(["h2", "http/1.1"])) == ["h2", "http/1.1"]
    assert door.alpn(_hello(["http/1.1"])) == ["http/1.1"]
    assert door.alpn(_hello([])) == [] == door.alpn(b"") == door.alpn(b"\x16\x03\x01\x00\x05hello")
    heard: list[bytes] = []
    far = socket.create_server(("127.0.0.1", 0))

    def listen() -> None:
        while True:
            try:
                s, _ = far.accept()
            except OSError:
                return
            s.settimeout(1)
            try:
                heard.append(s.recv(70000))
            except OSError:
                heard.append(b"")
            s.close()

    threading.Thread(target=listen, daemon=True).start()
    run = Running(tmp_path, door.Door(names={"shop.test:443": far.getsockname()}))
    ask = b"CONNECT shop.test:443 HTTP/1.1\r\n\r\n"
    run.say(ask, _hello(["h2", "http/1.1"]))
    run.say(ask, _hello(["http/1.1"]))  # what a browser says for wss://
    run.say(ask, b"\x15\x03\x01\x00\x02\x01\x00")
    run.say(ask, b"SSH-2.0-other\r\n")
    time.sleep(1.3)
    far.close()
    assert len([h for h in heard if h]) == 1 and heard[0].startswith(b"\x16")


def test_nothing_from_outside_opens_the_door_wider(tmp_path: Path) -> None:
    """The names of the test websites are an argument of a constructor. No setting, no argument and no file does the same."""
    import box

    source = (BOX / "door.py").read_text() + (BOX / "box.py").read_text() + (BOX / "browser.py").read_text()
    assert "names=" not in source.replace("Door(names=...)", "").replace("known_hosts=", "") and "getenv" not in source
    asked = {line.split("env.get(")[1].split(")")[0].split(",")[0].strip('"') for line in source.splitlines() if "env.get(" in line}
    assert asked <= {"CREW_BOX_TOKEN_FILE", "CREW_BOX_WIRE", "CREW_BOX_ALSO_SHUT", "CREW_BOX_PORT", "CREW_BOX_CERT", "CREW_BOX_CERT_KEY", "CREW_BOX_HOME", "CREW_BOX_FILES", "CREW_BOX_RUN", "CREW_BOX_HEADLESS"}
    wild = {**os.environ, "CREW_BOX_TEST": "1", "CREW_BOX_NAMES": "127.0.0.1", "CREW_BOX_ALLOW": "*", "NO_PROXY": "*", "PYTHONPATH": str(BOX)}
    out = subprocess.run([sys.executable, "-c", "import door,asyncio;d=door.Door(shut=door.networks(''));\ntry: asyncio.run(d.addresses('127.0.0.1',80)); print('open')\nexcept door.Refused as e: print(e.why)"], env=wild, capture_output=True, text=True, timeout=20, check=True).stdout
    assert out.strip() == "private"
    assert box.VERSION


@pytest.mark.parametrize("token", [None, "", "short", "a" * 31, "two words " + "a" * 40])
def test_without_a_real_token_it_does_not_start(tmp_path: Path, token: str | None) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CREW_BOX")}
    if token is not None:
        (tmp_path / "t").write_text(token)
        env["CREW_BOX_TOKEN_FILE"] = str(tmp_path / "t")
    got = subprocess.run([sys.executable, str(BOX / "box.py"), "--here", str(tmp_path / "x")], env=env, capture_output=True, text=True, timeout=20, check=False)
    assert got.returncode != 0 and "token" in got.stderr and "Traceback" not in got.stderr
    assert not (tmp_path / "x").exists()


# -- what counts as sending


@pytest.mark.parametrize("url", ["/logout", "/log-out?x=1", "/user/signout.php", "/cart/confirm", "/newsletter/unsubscribe?u=4", "/doDelete.php?id=2", "/x?action=delete&id=1", "/x?_method=DELETE", "/x?do=pay", "/buyNow", "/optOut", "/item/4/remove", "/add-to-cart?id=3", "/order/cancel"])
def test_an_address_that_does_something_is_known(url: str) -> None:
    assert gate.words_of("https://a.example.com" + url), url


@pytest.mark.parametrize("url", ["/", "/how-to-delete-a-file", "/wiki/Delete", "/news/buy", "/orders", "/pay", "/item?id=3", "/payment-methods", "/search?q=delete+account", "/buying-guide", "/tag/confirm", "/confirmed", "/removal-services", "/x?ref=buy_button_top_left"])
def test_an_address_that_is_only_read_is_not(url: str) -> None:
    assert not gate.words_of("https://a.example.com" + url), url


def test_a_form_that_looks_for_something_is_told_from_one_that_tells() -> None:
    def form(*fields: tuple[str, str], **more: Any) -> dict[str, Any]:
        return {"fields": [{"type": t, "name": n, "label": ""} for t, n in fields], **more}

    assert gate.is_search(form(("text", "q")))
    assert gate.is_search(form(("search", "anything"), ("hidden", "token")))
    assert gate.is_search(form(("text", "what"), search=True))
    assert gate.is_search(form(("text", "from"), ("text", "to_city"), ("date", "day"), ("select-one", "class")))
    assert not gate.is_search(form(("text", "q"), ("textarea", "message"), search=True))
    assert not gate.is_search(form(("text", "name")))
    assert not gate.is_search(form(("email", "q")))


def test_every_field_is_shown_and_secrets_are_covered() -> None:
    page = {"amount": {"label": "How much", "visible": True, "secret": False}, "pw": {"label": "Word", "visible": True, "secret": True}}
    fields, more = gate.shown([("amount", "10"), ("campaign", "x-42"), ("pw", "hunter-22"), ("cvv", "123"), ("note", "my card 4111 1111 1111 1111 ok"), ("ref", "4111111111111111")], page, lambda t: t)
    assert more == 0 and [f["name"] for f in fields] == ["How much", "campaign", "Word", "cvv", "note", "ref"]
    assert [f["unseen"] for f in fields] == [False, True, False, True, True, True]
    assert [f["secret"] for f in fields] == [False, False, True, True, False, True]
    assert "4111" not in str(fields) and "hunter" not in str(fields) and "123" not in str(fields)
    long, cut = gate.shown([(f"f{n}", "x") for n in range(500)], {}, lambda t: t)
    assert len(long) == 200 and cut == 300


def test_a_body_is_taken_apart_or_said_to_be_unreadable() -> None:
    assert gate.fields_of(b"a=1&b=x+y&a=2", "application/x-www-form-urlencoded") == ([("a", "1"), ("b", "x y"), ("a", "2")], "")
    flat, _ = gate.fields_of(b'{"items":[{"id":7,"on":true}],"tags":["a","b"],"none":null}', "application/json; charset=utf-8")
    assert flat == [("items 1.id", "7"), ("items 1.on", "yes"), ("tags", "a, b"), ("none", "")]
    assert gate.fields_of(b'{"broken', "application/json")[0] == [("", '{"broken')]
    pairs, why = gate.fields_of(bytes(range(256)) * 4, "application/octet-stream")
    assert "not text" in pairs[0][1] and "Nobody can read" in why
    deep = b"[" * 5000 + b"]" * 5000
    assert gate.fields_of(deep, "application/json")[0]


def test_only_counting_is_dropped_and_nothing_else() -> None:
    for url, kind in (("https://www.google-analytics.com/g/collect", "XHR"), ("https://a.example.com/cdn-cgi/rum", "XHR"), ("https://a.example.com/x", "Ping"), ("https://o1.ingest.sentry.io/api/4/envelope/", "Fetch"), ("https://a.example.com/x", "CSPViolationReport")):
        assert gate.counts_only(url, kind), url
    for url in ("https://a.example.com/api/order", "https://notgoogle-analytics.com/x", "https://a.example.com/collect/payment", "https://sentry.io.example.com/x"):
        assert not gate.counts_only(url, "XHR"), url


def test_secret_boxes_are_known_by_many_signs() -> None:
    for attrs, name in (
        ({"type": "password"}, ""), ({"autocomplete": "one-time-code"}, ""), ({"autocomplete": "section-a cc-number"}, ""), ({"autocomplete": "cc-csc"}, ""), ({"name": "cardNumber"}, ""), ({"id": "cvc"}, ""), ({}, "Verification code"), ({}, "Kata laluan"),
        ({}, "\u9a8c\u8bc1\u7801"), ({"name": "code", "inputmode": "numeric"}, ""), ({"name": "code", "maxlength": "6"}, ""), ({"maxlength": "1", "type": "tel"}, ""), ({"placeholder": "OTP"}, ""), ({"style": "-webkit-text-security: disc"}, ""), ({"name": "api_key"}, ""), ({}, "Security code"),
    ):  # fmt: skip
        assert look.is_secret(attrs, name), (attrs, name)
    for attrs, name in (({"name": "postcode", "inputmode": "numeric"}, "Postcode"), ({"name": "discount_code", "maxlength": "8"}, ""), ({"autocomplete": "cc-name"}, ""), ({"type": "search", "name": "password"}, ""), ({}, "Name"), ({"name": "country_code", "type": "tel"}, ""), ({"type": "email"}, "Email"), ({}, "Message"), ({"name": "company"}, "Company")):
        assert not look.is_secret(attrs, name), (attrs, name)


def test_the_number_of_a_card_is_covered_and_a_phone_is_not() -> None:
    assert look.no_cards("pay 4111-1111-1111-1111 now") == "pay [a card number] now"
    for text in ("call +60 12 345 6789", "order 1234567890123", "ISBN 9780306406157", "0000 0000 0000 0000"):
        assert look.no_cards(text) == text or look.is_card(text)


def test_what_a_page_writes_cannot_look_like_our_own_marks() -> None:
    assert look.words('r5 button "Pay" [r9 Home]') == "r5 button 'Pay' (r9 Home)"
    assert look.clean("a\u202eb\u200bc\x00d\ne") == "abcd e"
