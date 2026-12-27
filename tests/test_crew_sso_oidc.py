"""OpenID Connect sign-in: only configured providers, PKCE, state, nonce, host, cookies."""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
from cryptography.hazmat.primitives.hashes import SHA256
from fastapi.testclient import TestClient

from CortexOS.crew import hosts, sso_oidc
from tests.test_crew_signin import PASSWORD, env, make, owner_of, visitor  # noqa: F401

CID = "test-google-client"
SECRET = "sso-secret-value-never-shown"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _int_b64(n: int) -> str:
    length = (n.bit_length() + 7) // 8
    return _b64(n.to_bytes(length, "big"))


@pytest.fixture()
def keys() -> tuple[Any, dict[str, Any]]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = private.public_key().public_numbers()
    jwk = {"kty": "RSA", "kid": "k1", "n": _int_b64(pub.n), "e": _int_b64(pub.e), "alg": "RS256", "use": "sig"}
    return private, {"keys": [jwk]}


def _jwt(private: Any, claims: dict[str, Any]) -> str:
    header = _b64(json.dumps({"alg": "RS256", "kid": "k1", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps(claims, separators=(",", ":")).encode())
    signing = f"{header}.{payload}"
    sig = private.sign(signing.encode(), PKCS1v15(), SHA256())
    return f"{signing}.{_b64(sig)}"


def _google(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_OIDC_GOOGLE_CLIENT_ID", CID)
    monkeypatch.setenv("CREW_OIDC_GOOGLE_CLIENT_SECRET", SECRET)


def _discovery(_issuer: str) -> dict[str, str]:
    return {
        "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_endpoint": "https://oauth2.googleapis.com/token",
        "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
    }


def test_unconfigured_providers_are_not_on_the_door(env: pytest.MonkeyPatch, tmp_path: Any) -> None:  # noqa: F811
    app = make(tmp_path)
    with TestClient(app):
        me = visitor(app).get("/crew/signin/me").json()
        assert me["sso"] == [] and me["guest_demo"] is False
        assert SECRET not in json.dumps(me) and "ov:" not in json.dumps(me)
        gone = visitor(app).get("/crew/signin/sso/google", follow_redirects=False)
        assert gone.status_code == 303 and "sso=missing" in gone.headers["location"]
        assert gone.headers.get("set-cookie") is None or SECRET not in (gone.headers.get("set-cookie") or "")


def test_only_configured_providers_are_listed(env: pytest.MonkeyPatch, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _google(monkeypatch)
    monkeypatch.setenv("CREW_OIDC_OKTA_CLIENT_ID", "okta-id")
    # Okta needs an issuer; without it it stays hidden. Microsoft is unset.
    app = make(tmp_path)
    with TestClient(app):
        me = visitor(app).get("/crew/signin/me").json()
        assert me["sso"] == [{"id": "google", "label": "Google"}]
        assert SECRET not in json.dumps(me) and CID not in json.dumps(me)


def test_start_sends_pkce_state_nonce_and_a_lax_cookie(
    env: pytest.MonkeyPatch, tmp_path: Any, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _google(monkeypatch)
    monkeypatch.setattr(sso_oidc, "discovery", _discovery)
    app = make(tmp_path)
    with TestClient(app):
        r = visitor(app).get("/crew/signin/sso/google", follow_redirects=False)
        assert r.status_code == 302
        to = urlsplit(r.headers["location"])
        assert to.netloc == "accounts.google.com"
        q = parse_qs(to.query)
        assert q["response_type"] == ["code"] and q["code_challenge_method"] == ["S256"]
        assert q["client_id"] == [CID] and "code_challenge" in q and "state" in q and "nonce" in q
        assert SECRET not in r.headers["location"] and "code_verifier" not in r.headers["location"]
        cookie = r.headers.get_list("set-cookie")[0]
        assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower() and "Path=/" in cookie
        assert "crew_oidc=" in cookie or "__Host-crew_oidc=" in cookie
        host = q["redirect_uri"][0]
        assert host.endswith("/crew/signin/sso/google/callback")
        assert SECRET not in cookie


def test_trycloudflare_host_is_a_valid_redirect(
    env: pytest.MonkeyPatch, tmp_path: Any, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _google(monkeypatch)
    monkeypatch.setattr(sso_oidc, "discovery", _discovery)
    app = make(tmp_path)
    with TestClient(app):
        r = visitor(app).get(
            "/crew/signin/sso/google",
            follow_redirects=False,
            headers={"host": "abc.trycloudflare.com"},
        )
        assert r.status_code == 302
        q = parse_qs(urlsplit(r.headers["location"]).query)
        assert q["redirect_uri"] == ["http://abc.trycloudflare.com/crew/signin/sso/google/callback"]


def test_a_foreign_host_is_not_a_redirect_target() -> None:
    with pytest.raises(sso_oidc.SsoError) as caught:
        sso_oidc.redirect_uri("evil.example", "https", "google")
    assert caught.value.code == 421
    assert hosts.allowed("abc.trycloudflare.com")
    assert not hosts.allowed("evil.example")


def test_callback_opens_a_session_and_password_still_works(
    env: pytest.MonkeyPatch, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, keys: tuple[Any, dict[str, Any]]  # noqa: F811
) -> None:
    private, jwks = keys
    _google(monkeypatch)
    monkeypatch.setattr(sso_oidc, "discovery", _discovery)
    monkeypatch.setattr(sso_oidc, "_jwks_of", lambda _url: jwks)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        door = visitor(app)
        start = door.get("/crew/signin/sso/google", follow_redirects=False)
        q = parse_qs(urlsplit(start.headers["location"]).query)
        nonce, state = q["nonce"][0], q["state"][0]

        def exchange(*_a: Any, **_k: Any) -> dict[str, str]:
            return {
                "id_token": _jwt(
                    private,
                    {
                        "iss": "https://accounts.google.com",
                        "aud": CID,
                        "exp": 2e10,
                        "nonce": nonce,
                        "email": "mei@example.test",
                        "email_verified": True,
                        "name": "Mei Tan",
                    },
                )
            }

        monkeypatch.setattr(sso_oidc, "_exchange", exchange)
        back = door.get(
            "/crew/signin/sso/google/callback",
            params={"code": "one-time", "state": state},
            follow_redirects=False,
        )
        assert back.status_code == 303 and back.headers["location"] == "/app"
        session = back.headers.get_list("set-cookie")
        assert any("HttpOnly" in c and "SameSite=strict" in c and "crew_session=" in c for c in session)
        assert SECRET not in "".join(session)
        signed = visitor(app)
        signed.cookies.update(door.cookies)
        me = signed.get("/crew/signin/me").json()["person"]
        assert me["email"] == "mei@example.test" and me["name"] == "Mei Tan" and me["role"] == "member"
        # password sign-in is untouched
        r = visitor(app).post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD})
        assert r.status_code == 200 and r.json()["role"] == "owner"


def test_a_wrong_state_or_nonce_opens_nothing(
    env: pytest.MonkeyPatch, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, keys: tuple[Any, dict[str, Any]]  # noqa: F811
) -> None:
    private, jwks = keys
    _google(monkeypatch)
    monkeypatch.setattr(sso_oidc, "discovery", _discovery)
    monkeypatch.setattr(sso_oidc, "_jwks_of", lambda _url: jwks)
    app = make(tmp_path)

    def token(nonce: str) -> dict[str, str]:
        return {
            "id_token": _jwt(
                private,
                {
                    "iss": "https://accounts.google.com",
                    "aud": CID,
                    "exp": 2e10,
                    "nonce": nonce,
                    "email": "thief@example.test",
                    "email_verified": True,
                    "name": "Thief",
                },
            )
        }

    with TestClient(app):
        door = visitor(app)
        start = door.get("/crew/signin/sso/google", follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        monkeypatch.setattr(sso_oidc, "_exchange", lambda *_a, **_k: token("x"))
        bad_state = door.get(
            "/crew/signin/sso/google/callback",
            params={"code": "x", "state": "forged"},
            follow_redirects=False,
        )
        assert bad_state.status_code == 303 and "sso=refused" in bad_state.headers["location"]

        door = visitor(app)
        start = door.get("/crew/signin/sso/google", follow_redirects=False)
        q = parse_qs(urlsplit(start.headers["location"]).query)
        monkeypatch.setattr(sso_oidc, "_exchange", lambda *_a, **_k: token("not-the-nonce"))
        bad_nonce = door.get(
            "/crew/signin/sso/google/callback",
            params={"code": "x", "state": q["state"][0]},
            follow_redirects=False,
        )
        assert bad_nonce.status_code == 303 and "sso=refused" in bad_nonce.headers["location"]
        assert visitor(app).get("/crew/signin/me").json()["person"] is None
        assert state and q["nonce"][0]


def test_the_sign_in_script_offers_sso_without_builder_words() -> None:
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui" / "signin.js").read_text(encoding="utf-8")
    assert "Continue with " in text and "/crew/signin/sso/" in text
    assert "CREW_OIDC" not in text and "client_secret" not in text
