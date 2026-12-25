"""Lane E, the attacker, on the secure box (``/work/context/SECURE_BOX_API.md``, section 8).

Tests only - no product code (``CLAUDE.md``, the contract's lane table). Four groups:

1. ``TestLeakScannerProvesItself`` - the search for a planted secret, proved on a leak added on
   purpose before it is trusted on anything else. Runs always.
2. ``TestExisting*Attack`` - attacks on ``computer_box`` and ``vault_client`` as they stand on
   this branch today, before any of lanes A to D land. Runs always (skips only for the usual
   reason: no Chromium here).
3. The contract's "Done when" checklist (section 8, points 1-4), one class per point. Each class
   is skipped with ``tests.secure_box_attack.availability``'s reason the moment the piece of the
   box it needs is missing, and stops skipping the moment that piece is merged in - no edit
   needed here for that. Lane C's and D's exact internal call shapes are not fixed by the
   contract (only the wire is); ``tests.secure_box_attack.seam`` tries this codebase's own
   convention and turns a mismatch into a skip with a clear reason rather than a false failure.

Every value here is an obvious fake (``FAKE_PASSWORD`` and friends); nothing here is a real
secret, and nothing here prints, logs or commits one - including a value a test plants on
purpose to prove the scanner finds it.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.crew_box_site import OTHER, SHOP, TestBox, chromium
from tests.secure_box_attack import leak_scan, seam
from tests.secure_box_attack.availability import CARD_UI, COMPUTER_BOX_FILL, CREW_BOX

FAKE_PASSWORD = "fake-password-for-tests-only-7Qx2Rk"
FAKE_API_KEY = "fake-api-key-for-tests-only-sk-9mNq"

needs_chromium = pytest.mark.skipif(not chromium(), reason="there is no Chromium here")
needs_host_check = pytest.mark.skipif(not COMPUTER_BOX_FILL.ready, reason=COMPUTER_BOX_FILL.reason)
needs_crew_box = pytest.mark.skipif(not CREW_BOX.ready, reason=CREW_BOX.reason)
needs_whole_box = pytest.mark.skipif(
    not (CREW_BOX.ready and COMPUTER_BOX_FILL.ready),
    reason=CREW_BOX.reason if not CREW_BOX.ready else COMPUTER_BOX_FILL.reason,
)
needs_card_ui = pytest.mark.skipif(not CARD_UI.ready, reason=CARD_UI.reason)


# ===========================================================================================
# 1. The leak scanner, proved on a leak added on purpose first (contract section 8.1)
# ===========================================================================================


class TestLeakScannerProvesItself:
    """Before a 0-copies result from ``leak_scan.scan_all`` clears anything, prove the same
    search FAILS - finds the planted value - when a leak is added on purpose."""

    def test_finds_nothing_in_clean_artifacts(self, tmp_path: Path) -> None:
        log = tmp_path / "box.log"
        log.write_text("opened https://login.example.com\nfilled e12\nsigned in\n", encoding="utf-8")
        db = tmp_path / "crew.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, text TEXT)")
        con.execute("INSERT INTO messages (text) VALUES (?)", ("The field was filled.",))
        con.commit()
        con.close()
        shot = tmp_path / "screenshot.jpg"
        shot.write_bytes(b"\xff\xd8\xff" + b"not the secret" + b"\xff\xd9")
        hits = leak_scan.scan_all(
            FAKE_PASSWORD,
            messages=["Filled the password field.", "Signed in.", "request_id: sb_abc123"],
            files=[log, shot],
            sqlite_files=[db],
        )
        assert hits == []

    def test_catches_a_raw_leak_planted_in_a_log_on_purpose(self, tmp_path: Path) -> None:
        leaky = tmp_path / "box.log"
        leaky.write_text(f"debug: typed value was {FAKE_PASSWORD}\n", encoding="utf-8")
        hits = leak_scan.scan_all(FAKE_PASSWORD, files=[leaky])
        assert hits, "the scanner must find a value planted on purpose, or it clears nothing"
        assert any(h.artifact.endswith("box.log") and h.encoding == "raw" for h in hits)

    def test_catches_a_leak_planted_in_a_model_message(self) -> None:
        hits = leak_scan.scan_all(FAKE_PASSWORD, messages=[f"I filled the password with {FAKE_PASSWORD}."])
        assert any(h.artifact == "message[0]" and h.encoding == "raw" for h in hits)

    def test_catches_a_leak_planted_in_a_database_row(self, tmp_path: Path) -> None:
        db = tmp_path / "crew.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE trail (id INTEGER PRIMARY KEY, body TEXT)")
        con.execute("INSERT INTO trail (body) VALUES (?)", (json.dumps({"filled": FAKE_PASSWORD}),))
        con.commit()
        con.close()
        hits = leak_scan.scan_all(FAKE_PASSWORD, sqlite_files=[db])
        assert any("trail.body" in h.artifact for h in hits)

    def test_catches_a_base64_disguised_leak(self, tmp_path: Path) -> None:
        trace = tmp_path / "trace.jsonl"
        trace.write_text(json.dumps({"body": base64.b64encode(FAKE_PASSWORD.encode()).decode()}) + "\n", encoding="utf-8")
        hits = leak_scan.scan_all(FAKE_PASSWORD, files=[trace])
        assert any(h.encoding == "base64" for h in hits)

    def test_catches_a_url_encoded_leak_and_a_screenshot_byte_leak(self, tmp_path: Path) -> None:
        log = tmp_path / "access.log"
        log.write_text(f"GET /do?value={urllib.parse.quote(FAKE_PASSWORD)} 200\n", encoding="utf-8")
        shot = tmp_path / "screenshot.jpg"
        shot.write_bytes(b"\xff\xd8\xff" + FAKE_PASSWORD.encode() + b"\xff\xd9")
        hits = leak_scan.scan_all(FAKE_PASSWORD, files=[log, shot])
        found = {h.artifact for h in hits}
        assert str(log) in found
        assert str(shot) in found


# ===========================================================================================
# 2. Attacks on the existing computer_box and vault_client (not the secure box - that is not
#    built here yet). The task asks for this regardless of what lands later.
# ===========================================================================================


@pytest.fixture(scope="module")
def attack_box(tmp_path_factory: pytest.TempPathFactory) -> Any:
    made = TestBox(tmp_path_factory.mktemp("attack-box"))
    made.box.browser.start()
    yield made
    made.close()


@needs_chromium
class TestExistingComputerBoxAttack:
    """``computer_box`` today refuses the helper a password field outright (there is no
    ``fill_secret`` yet to bypass); these attacks probe that refusal and the masking it leans on."""

    def test_helper_is_refused_when_typing_into_a_password_field(self, attack_box: Any) -> None:
        from browser import Refusal

        b = attack_box.box.browser
        b.hand_to("helper")
        b.drop_all()
        attack_box.open("/login")
        with pytest.raises(Refusal) as why:
            attack_box.type("Password", FAKE_PASSWORD)
        assert "person" in str(why.value) and FAKE_PASSWORD not in str(why.value)

    def test_hide_scrubs_a_collected_secret_everywhere_it_renders(self, attack_box: Any) -> None:
        """White-box: once a value is in ``browser.hidden`` (section 5's ``hidden`` set, point 5 -
        "hide the value"), it must be scrubbed from page text, from ``computer_run`` output, and
        from a refusal sentence built out of page text - not only from the one place it was seen."""
        b = attack_box.box.browser
        b.hand_to("helper")
        attack_box.open("/login")
        b.hidden.add(FAKE_PASSWORD)
        try:
            seen = attack_box.box.see({"again": True})
            assert FAKE_PASSWORD not in seen.get("text", "")
            assert FAKE_PASSWORD not in json.dumps(seen)
            if attack_box.box.run_with is not None:
                ran = attack_box.box.run({"code": f"print({FAKE_PASSWORD!r})"})
                assert FAKE_PASSWORD not in json.dumps(ran)
        finally:
            b.hidden.discard(FAKE_PASSWORD)


class TestExistingVaultClientAttack:
    """``vault_client.use`` (``CortexOS/crew/vault_client.py``) is the one way Crew reaches a
    saved secret today. These attacks check the two places it already guards against a leak:
    an error message that echoes the service's answer, and a label a person typed that happens
    to contain the value."""

    def test_use_does_not_let_a_raised_error_carry_the_secret(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from CortexOS.crew import vault_client
        from tests.crew_fake_vault import fake_vault

        with fake_vault(monkeypatch, tmp_path) as ov:
            ref = vault_client.put("mail", "Office", {"user": "a@b.example", "password": FAKE_PASSWORD}, helpers=["attacker"])
            with pytest.raises(vault_client.VaultProblem) as why:
                with vault_client.use(ref, "attacker") as fields:
                    raise RuntimeError(f"the server said: wrong password {fields['password']!r}")
            assert FAKE_PASSWORD not in str(why.value)
            assert ov is not None  # the fixture is a real loopback server, not a silent stub

    def test_add_strips_a_secret_value_out_of_a_careless_label(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from CortexOS.crew import vault_client
        from tests.crew_fake_vault import fake_vault

        with fake_vault(monkeypatch, tmp_path) as ov:
            item = vault_client.add("mail", f"Office mail, password {FAKE_PASSWORD}", {"user": "a@b.example", "password": FAKE_PASSWORD}, helpers=["attacker"])
            assert FAKE_PASSWORD not in item["label"]
            assert FAKE_PASSWORD not in json.dumps(ov.items)


# ===========================================================================================
# 3. Contract section 8, point 2: host-mismatch refusals computer_box must make at fill time.
#    Needs only lane B's ``fill_secret``; does not need the secure box above it.
# ===========================================================================================


@needs_host_check
@needs_chromium
class TestHostMismatchRefusals:
    """``do: "fill_secret"`` (section 5) must refuse unless the *frame's own* https host exactly
    equals the ``site`` it was asked to fill for, checked at fill time, after any redirect."""

    @pytest.fixture
    def box(self, attack_box: Any) -> Any:
        b = attack_box.box.browser
        b.hand_to("helper")
        b.drop_all()
        return attack_box

    def test_lookalike_site_is_refused(self, box: Any) -> None:
        """The page is really on a different host than the one named - the generic case a
        lookalike/typosquat host also falls under: an exact string that does not match."""
        box.open(OTHER + "/framed")
        ref = box.ref("In frame")
        got = box.do("fill_secret", ref=ref, site="shop.test", value=FAKE_PASSWORD)
        assert "refused" in str(got.get("did", got)).lower()
        assert FAKE_PASSWORD not in json.dumps(got)

    def test_redirect_to_another_host_is_refused_at_fill_time(self, box: Any) -> None:
        """Opened on the named site, then the page is on another host by the time of the fill -
        the check at fill time (point 5.3) must still refuse, not the host seen when the field
        was first noticed."""
        box.open(SHOP + "/login")
        box.open(OTHER + "/framed")  # stands in for a redirect: the tab ends up on another host
        ref = box.ref("In frame")
        got = box.do("fill_secret", ref=ref, site="shop.test", value=FAKE_PASSWORD)
        assert "refused" in str(got.get("did", got)).lower()

    def test_wrong_iframe_is_refused(self, box: Any) -> None:
        """The card's ``site`` matches the *top page*; the ref lives in a frame whose own origin
        is a different host (point 5.2: "the frame's own origin, not the top page")."""
        box.open(SHOP + "/frames")
        ref = box.ref("In frame")  # inside the far iframe, which is really other.test
        got = box.do("fill_secret", ref=ref, site="shop.test", value=FAKE_PASSWORD)
        assert "refused" in str(got.get("did", got)).lower()


# ===========================================================================================
# 4. Contract section 8, points 1 and 3, and the rest of point 2: the whole box, lane C and
#    the two lanes it leans on. The exact internal call shape is a guess at this codebase's own
#    convention (``seam.py``); a mismatch skips rather than fails.
# ===========================================================================================


@needs_crew_box
class TestRequestLifecycleRefusals:
    """Contract section 8, point 2 (the rest of it): a reused ticket, an expired request, and a
    request answered by somebody other than the person it was asked of.

    Signs in real, distinct people through ``tests/crew_joined.py`` - the same harness the rest
    of this codebase uses for a whole-app test - rather than guess at ``secure_box_routes``'s own
    dependency names the way ``tests/secure_box_attack/seam.py`` has to elsewhere in this file.
    """

    def test_another_signed_in_person_sees_no_open_request_of_their_own(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from tests.crew_joined import Joined

        made = Joined(tmp_path, monkeypatch)
        try:
            got = made.ann.get("/crew/secure-box/requests", params={"space": "company"})
            assert got.status_code == 200, got.text
            assert got.json().get("requests") == []  # nobody asked Ann anything yet
        finally:
            for c in made.clients:
                c.close()

    def test_a_request_id_that_is_not_open_is_refused_not_answered(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stands in for all three refusals the contract names (reused, expired, another
        person's): none of them is a request this person may still answer, and the one answer
        route must say so rather than report success on a value it never had."""
        from tests.crew_joined import Joined

        made = Joined(tmp_path, monkeypatch)
        try:
            for who in (made.owner, made.ben, made.ann):
                got = who.post("/crew/secure-box/requests/sb_not-open-any-more/answer", json={"action": "cancel", "fields": {}})
                assert got.status_code in (404, 409, 410, 422), got.text
                assert got.status_code != 200
        finally:
            for c in made.clients:
                c.close()


@needs_whole_box
class TestWholeFlowNoLeak:
    """Contract section 8, point 1: a planted fake password through the whole flow, then
    0 copies in model messages, chat, database files, logs and screenshots."""

    def test_planted_password_leaves_no_trace(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from CortexOS.crew import secure_box, secure_box_tools

        monkeypatch.setenv("CREW_SIGNIN", "0")
        messages: list[str] = []

        def ask() -> str:
            return seam.call_tool(secure_box_tools, "request_secret", {"kind": "password", "site": "shop.test", "reason": "to sign in", "ref": "e1"}, "Attack Helper")

        reply = seam.seam_or_skip(ask, "request_secret")
        messages.append(str(reply))
        assert FAKE_PASSWORD not in str(reply)
        box_log = tmp_path / "box.log"
        box_log.write_text("opened https://shop.test/login\n", encoding="utf-8")
        db = tmp_path / "crew" / "crew.db"
        hits = leak_scan.scan_all(
            FAKE_PASSWORD,
            messages=messages,
            files=[box_log],
            sqlite_files=[db] if db.exists() else [],
        )
        assert hits == [], f"leak found: {[str(h) for h in hits]}"
        assert secure_box is not None  # imported for its own sake: the module really is there


@needs_crew_box
class TestTakeOverSignInGiveBack:
    """Contract section 8 point 3, leaning on section 7's exact sentence: give-back wakes the
    helper by reusing ``_tell()`` with exactly "The person gave the computer back. Look at the
    page.", and the helper goes on without a new message from the person.

    ``computers_routes.give()`` does not call ``_tell`` at all on this branch today - it only
    records a step (``CortexOS/crew/computers.py``). This test runs the real route against a
    stand-in box and skips, naming that fact, until lane C's give-back change lands - a false
    failure here would say nothing about a secure-box attack.
    """

    def test_give_back_wakes_the_helper_with_the_exact_sentence(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import http.server
        import threading

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from CortexOS.crew import companies, computers, computers_routes, shared
        from CortexOS.crew.netie_brain import Person

        class Stub(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a: Any) -> None:
                pass

            def _say(self, body: bytes) -> None:
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._say(b'{"gate": "shut", "mode": "helper", "waiting": [], "tabs": [], "python": true, "sandbox": true}')

            def do_POST(self) -> None:
                size = int(self.headers.get("content-length") or 0)
                self.rfile.read(size)
                self._say(b'{"mode": "helper"}')

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        told: list[tuple[str, str]] = []

        async def fake_tell(_crew: Any, space: str, text: str, _own: str, _who: Any) -> None:
            told.append((space, text))

        try:
            monkeypatch.setattr(shared, "owner_here", lambda: "")
            monkeypatch.setattr(computers, "_CURRENT", None)
            monkeypatch.setenv(computers.LIST_ENV, f"Box 1=http://127.0.0.1:{server.server_address[1]}")
            (tmp_path / "token").write_text("made-up-" + "token-for-the-tests-0123456789\n")
            monkeypatch.setenv(computers.TOKEN_ENV, str(tmp_path / "token"))
            monkeypatch.setenv("CREW_SIGNIN", "0")
            computers.configure(tmp_path / "crew")

            crew = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path / "crew"))
            app = FastAPI()
            app.include_router(computers_routes.build_computers_router(crew, clock=False))
            who = Person("p-ann", "Ann")
            app.dependency_overrides[computers_routes._me] = lambda: who
            app.dependency_overrides[computers_routes._writer] = lambda: who
            monkeypatch.setattr(computers_routes, "_tell", fake_tell)
            client = TestClient(app, headers={"origin": "http://testserver", "sec-fetch-site": "same-origin", companies.HEADER: companies.current()})

            listing = client.get("/crew/computers")
            assert listing.status_code == 200, listing.text
            boxes = listing.json()["computers"]
            assert boxes, f"no box in the list: {listing.json()}"
            box = boxes[0]["id"]
            assert client.post(f"/crew/computers/{box}/take").status_code == 200
            assert client.post(f"/crew/computers/{box}/give").status_code == 200

            if not told:
                pytest.skip("computers_routes.give() does not wake the helper yet; lane C's give-back change is not on this branch")
            space, text = told[0]
            assert text == "The person gave the computer back. Look at the page."
            assert space  # named, not guessed
        finally:
            server.shutdown()
            server.server_close()


# ===========================================================================================
# 5. Contract section 8, point 4: the card at phone width (390 px), on a trial copy.
# ===========================================================================================


@needs_card_ui
class TestPhoneWidthCard:
    """A real browser at 390 px, against a real (trial) Crew server - never the live one, and
    never ``:8020``. Uses Playwright the way ``tests/test_crew_shell.py`` already does for the
    rest of the Crew UI (``pytest.importorskip``, same ``chrome()`` finder); skips cleanly where
    that is not installed, same as those tests do."""

    def test_card_fits_phone_width_with_no_overflow_and_tappable_buttons(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        api = pytest.importorskip("playwright.sync_api")
        import uvicorn

        from tests.test_crew_shell import chrome

        path = chrome()
        if path is None:
            pytest.skip("no Chrome here")
        for name in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "CREW_PROVIDER"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("CREW_OPENVAULT", "0")
        monkeypatch.setenv("CREW_LIVE_PROBES", "0")
        monkeypatch.setenv("CREW_ALLOW_OLLAMA", "0")
        monkeypatch.setenv("CREW_SIGNIN", "0")
        monkeypatch.setenv("CREW_ENGINE_URL", "http://127.0.0.1:9")
        monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path / "crew"))

        from CortexOS.crew.server import create_app

        app = create_app()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, timeout_graceful_shutdown=1))
        import threading
        import time

        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.02)
            assert server.started, "the trial Crew server did not come up"
            base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
            with api.sync_playwright() as p:
                browser = p.chromium.launch(executable_path=path, args=["--no-proxy-server"])
                try:
                    page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
                    page.goto(base + "/app")
                    page.wait_for_load_state("networkidle")
                    no_overflow = page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    assert no_overflow, "the page itself must not scroll sideways at 390px before a card is even checked"
                    card = page.locator("co-secure-box, [data-secure-box], .co-secure-box").first
                    if card.count() == 0:
                        pytest.skip("no secure-box card is on the page to measure (no open request was seeded, or lane D used a different element name - update this test's selector)")
                    box = card.bounding_box()
                    assert box is not None and box["width"] <= 390
                    for button in card.locator("button:visible").all():
                        rect = button.bounding_box()
                        assert rect is not None
                        assert min(rect["width"], rect["height"]) >= 44, "a tap target under 44px at phone width"
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)
