"""``computer_do {"do": "fill_secret", ...}`` and ``POST /forget``: section 5 of ``SECURE_BOX_API.md``.

Every website here is made up and lies on this machine (``crew_box_site``). ``safe.test`` and ``shop.test`` both answer
over TLS in these fixtures (``tests/crew_box_site.TestBox``), so a frame on one and a frame on the other give two real,
different https hosts to bind a fill to.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_box_site import SAFE, SHOP, TestBox, chromium

pytestmark = pytest.mark.skipif(not chromium(), reason="there is no Chromium here")

FAKE = "fake-password-for-tests-only"  # an obvious made-up value, never a real secret


@pytest.fixture(scope="module")
def whole(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestBox]:
    made = TestBox(tmp_path_factory.mktemp("box"))
    made.box.browser.start()
    yield made
    made.close()


@pytest.fixture
def box(whole: TestBox) -> TestBox:
    """The same browser for all tests, with nothing left from the one before."""
    b = whole.box.browser
    b.hand_to("helper")
    b.drop_all()
    b.hidden.clear()
    while len(b.order) > 1:
        whole.do("close", n=2)
    whole.do("open", url=SHOP + "/item/9")
    for one in whole.box.files.iterdir():
        one.unlink()
    whole.site.got.clear()
    whole.safe.got.clear()
    b.held.clear()
    b.dropped = 0
    return whole


def fill(box: TestBox, ref: str, *, site: str, value: str = FAKE) -> dict[str, Any]:
    return box.do("fill_secret", ref=ref, site=site, value=value)


# -- filled only when https and the host matches exactly


def test_filled_when_the_scheme_is_https_and_the_host_matches(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    got = fill(box, ref, site="safe.test")
    assert got["did"] == "filled"
    assert not box.safe.sent()  # typed, not sent


def test_refused_when_the_page_is_not_https(box: TestBox) -> None:
    box.open("/login")  # plain http://shop.test
    ref = box.ref("Password")
    got = fill(box, ref, site="shop.test")
    assert got["did"] == "refused, because the field is on shop.test over http, not https"


def test_refused_for_a_lookalike_site(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    got = fill(box, ref, site="safe-test.example")
    assert got["did"] == "refused, because the field is on safe.test, not safe-test.example"


def test_refused_for_an_iframe_of_another_host(box: TestBox) -> None:
    """``/split`` is opened on ``safe.test`` and holds one iframe of ``shop.test``, both https: a clean host mismatch."""
    box.open(SAFE + "/split")
    ref = box.ref("In frame")
    assert fill(box, ref, site="safe.test")["did"] == "refused, because the field is on shop.test, not safe.test"
    assert fill(box, ref, site="shop.test")["did"] == "filled"


def test_checked_again_after_a_redirect(box: TestBox) -> None:
    """Opened on ``safe.test``, but the page sends it on to ``shop.test`` before anything is typed."""
    box.open(SAFE + "/login-redirect")
    ref = box.ref("In frame")
    assert fill(box, ref, site="safe.test")["did"] == "refused, because the field is on shop.test, not safe.test"
    assert fill(box, ref, site="shop.test")["did"] == "filled"


def test_frames_and_shadow_roots_are_both_reached(box: TestBox) -> None:
    """Both an iframe and a closed shadow root hold a ref that ``fill_secret`` can find and bind to its own host."""
    box.open(SAFE + "/frames")
    refs = box.box.browser._tab().refs
    shadow = next(r for r, t in refs.items() if t.name == "Box in the closed shadow")
    assert fill(box, shadow, site="safe.test", value="deep-" + FAKE)["did"] == "filled"
    near = next(r for r, t in refs.items() if t.name == "In frame")  # served on safe.test too, same as the top page
    assert fill(box, near, site="safe.test")["did"] == "filled"


def test_an_unknown_ref_is_refused_not_an_error(box: TestBox) -> None:
    got = box.box.do({"do": "fill_secret", "ref": "r999999", "site": "safe.test", "value": FAKE})
    assert got["did"].startswith("refused, because")


def test_no_site_or_no_value_is_refused(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    assert box.do("fill_secret", ref=ref, site="", value=FAKE)["did"] == "refused, because no site was given"
    assert box.do("fill_secret", ref=ref, site="safe.test", value="")["did"] == "refused, because there is no value to type"


# -- the existing refusal for a plain "type" on a secret field stays


def test_plain_type_still_refuses_a_secret_field(box: TestBox) -> None:
    from browser import Refusal

    box.open(SAFE + "/login")
    ref = box.ref("Password")
    with pytest.raises(Refusal, match="Only the person"):
        box.do("type", ref=ref, text="x")


# -- the value never shows up anywhere, and is not sent


def test_the_value_never_comes_out(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    assert fill(box, ref, site="safe.test")["did"] == "filled"
    out = [box.box.see({"again": True}), box.do("save", **{"as": "page.txt"}), box.box.state(), box.box.browser.waiting()]
    text = json.dumps(out) + (box.box.files / "page.txt").read_text()
    assert FAKE not in text
    assert not box.safe.sent() and not box.site.sent()


def test_nothing_secret_lies_on_the_disk(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    assert fill(box, ref, site="safe.test")["did"] == "filled"
    box.box.see({"again": True})
    ours = [p for p in box.folder.rglob("*") if p.is_file() and "profile" not in p.parts]
    for path in ours:
        assert FAKE.encode() not in path.read_bytes(), path


# -- does not submit; the existing approval gate still applies to a later press


def test_fill_secret_never_submits_the_form(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref = box.ref("Password")
    assert fill(box, ref, site="safe.test")["did"] == "filled"
    assert not box.safe.sent()
    box.press("Sign in")
    assert box.box.browser.waiting()  # held for a person, exactly as an ordinary press would be
    assert not box.safe.sent()


# -- one profile per box; /forget clears only the named site


def test_forget_clears_only_the_named_site(box: TestBox) -> None:
    box.open(SAFE + "/login")
    ref_user, ref_pw = box.ref("User"), box.ref("Password")
    fill(box, ref_user, site="safe.test", value="ali")
    fill(box, ref_pw, site="safe.test", value=FAKE)
    box.press("Sign in")
    box.yes()
    box.box.browser._until(lambda: bool(box.safe.sent()), 5)
    assert "known here" in box.open(SAFE + "/thanks")["text"]
    box.box.browser.forget_site("safe.test")
    assert "known here" not in box.open(SAFE + "/thanks")["text"]


def test_forget_is_a_box_route(box: TestBox, whole: TestBox) -> None:
    import http.client

    box.open(SAFE + "/login")
    ref = box.ref("Password")
    fill(box, ref, site="safe.test")
    box.press("Sign in")
    box.yes()
    box.box.browser._until(lambda: bool(box.safe.sent()), 5)
    assert "known here" in box.open(SAFE + "/thanks")["text"]
    conn = http.client.HTTPConnection("127.0.0.1", whole.port, timeout=10)
    conn.request("POST", "/forget", body=json.dumps({"site": "safe.test"}), headers={"authorization": f"Bearer {TestBox.TOKEN}", "content-type": "application/json"})
    resp = conn.getresponse()
    assert resp.status == 200 and json.loads(resp.read()) == {"ok": True}
    conn.close()
    assert "known here" not in box.open(SAFE + "/thanks")["text"]


# -- the helper side asks which site a box is on; a profile is kept per key


def test_frame_host_names_the_frame_that_holds_the_box(box: TestBox) -> None:
    box.open(SAFE + "/login")
    assert box.do("frame_host", ref=box.ref("Password")) == {"host": "safe.test", "scheme": "https", "kind": ""}
    box.open(SAFE + "/split")
    assert box.do("frame_host", ref=box.ref("In frame"))["host"] == "shop.test"


def _cookies(box: TestBox) -> set[str]:
    b = box.box.browser
    return {c["name"] for c in b._call("Storage.getCookies")["cookies"]}


def test_a_kept_profile_holds_its_sign_in_and_no_other_profile_sees_it(tmp_path: Path) -> None:
    from browser import Refusal

    made = TestBox(tmp_path / "profiles-box")
    try:
        one, two = "a" * 32, "b" * 32
        made.box.profile({"key": one})
        made.box.browser._call("Storage.setCookies", {"cookies": [{"name": "kept", "value": "x", "domain": "safe.test", "path": "/", "secure": True, "expires": time.time() + 3600}]})
        made.box.clean()  # the computer changes hands
        assert "kept" not in _cookies(made)
        made.box.profile({"key": two})
        assert "kept" not in _cookies(made)
        made.box.clean()
        made.box.profile({"key": one})
        assert "kept" in _cookies(made)
        with pytest.raises(Refusal):
            made.box.profile({"key": "../profile"})
    finally:
        made.close()
