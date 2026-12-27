"""OpenID Connect sign-in for Google, Microsoft Entra, and Okta.

Password and 2-step sign-in stay as they are. A provider is offered only when its
client id, secret, and issuer are set (env, or an ``ov:`` reference for the secret).
Nothing here returns a secret, and a missing or locked vault skips that provider.

Each start uses PKCE (S256), a fresh ``state`` and ``nonce``, and a redirect URI whose
host has already passed ``CREW_HOSTS``. The pending proof sits in memory; the browser
only holds a random HttpOnly cookie (SameSite=Lax, so the identity provider's return
navigation can send it).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from cryptography.hazmat.primitives.hashes import SHA256
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from CortexOS.crew import hosts, signin, vault_client
from CortexOS.crew.activity_routes import json_object

log = logging.getLogger(__name__)

OIDC_COOKIE = "crew_oidc"
CODE_COOKIE = "crew_oidc_code"
PENDING_S = 600
TIMEOUT_S = 8.0
PROVIDERS = ("google", "microsoft", "okta")
LABELS = {"google": "Google", "microsoft": "Microsoft", "okta": "Okta"}
DEFAULT_ROLE_ENV = "CREW_OIDC_DEFAULT_ROLE"
AUTO_PROVISION = "CREW_OIDC_AUTO_PROVISION"
ALLOWED_DOMAINS = "CREW_OIDC_ALLOWED_DOMAINS"
PROVISION_ROLES = (signin.VIEWER, signin.MEMBER)

_ENV = {
    "google": {
        "id": "CREW_OIDC_GOOGLE_CLIENT_ID",
        "secret": "CREW_OIDC_GOOGLE_CLIENT_SECRET",
        "issuer": "CREW_OIDC_GOOGLE_ISSUER",
        "default_issuer": "https://accounts.google.com",
    },
    "microsoft": {
        "id": "CREW_OIDC_MICROSOFT_CLIENT_ID",
        "secret": "CREW_OIDC_MICROSOFT_CLIENT_SECRET",
        "issuer": "CREW_OIDC_MICROSOFT_ISSUER",
        "tenant": "CREW_OIDC_MICROSOFT_TENANT",
        "default_issuer": "https://login.microsoftonline.com/{tenant}/v2.0",
    },
    "okta": {
        "id": "CREW_OIDC_OKTA_CLIENT_ID",
        "secret": "CREW_OIDC_OKTA_CLIENT_SECRET",
        "issuer": "CREW_OIDC_OKTA_ISSUER",
        "default_issuer": "",
    },
}

SSO_PATH = re.compile(r"/crew/signin/sso/(google|microsoft|okta)(?:/callback)?$")


class SsoError(signin.SigninError):
    """One plain sentence. Never the identity provider's words."""


@dataclass
class Pending:
    provider: str
    state: str
    nonce: str
    verifier: str
    redirect: str
    until: float


_lock = threading.Lock()
_pending: dict[str, Pending] = {}
_discovery: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks: dict[str, tuple[float, dict[str, Any]]] = {}
DISCOVERY_S = 3600


def _b64url(raw: bytes | str) -> bytes:
    if isinstance(raw, str):
        raw = raw.encode()
    pad = b"=" * ((4 - len(raw) % 4) % 4)
    return base64.urlsafe_b64decode(raw + pad)


def _b64url_text(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def issuer_of(provider: str) -> str:
    spec = _ENV[provider]
    said = _env(spec["issuer"])
    if said:
        return said.rstrip("/")
    if provider == "microsoft":
        tenant = _env(spec["tenant"]) or "common"
        if not re.fullmatch(r"[A-Za-z0-9._-]+", tenant):
            return ""
        return spec["default_issuer"].format(tenant=tenant)
    return spec["default_issuer"].rstrip("/")


def configured(provider: str) -> bool:
    """Whether this provider may be offered. Never reads a secret value."""
    if provider not in _ENV:
        return False
    spec = _ENV[provider]
    return bool(_env(spec["id"]) and _env(spec["secret"]) and issuer_of(provider))


def listed() -> list[dict[str, str]]:
    """What the sign-in page may render. Ids and labels only."""
    return [{"id": p, "label": LABELS[p]} for p in PROVIDERS if configured(p)]


def _secret(name: str) -> str:
    raw = _env(name)
    if not raw:
        return ""
    if raw.startswith(vault_client.PREFIX):
        try:
            with vault_client.use(raw, "signin") as fields:
                for key in ("secret", "client_secret", "value", "password"):
                    got = fields.get(key)
                    if isinstance(got, str) and got.strip():
                        return got.strip()
        except vault_client.VaultProblem:
            log.warning("an OpenID secret named %s could not be read from the vault", name)
            return ""
        return ""
    return raw


def _ids(provider: str) -> tuple[str, str]:
    """Client id and issuer. Does not read the secret, so a start does not spend a vault ticket."""
    spec = _ENV[provider]
    issuer = issuer_of(provider)
    cid = _env(spec["id"])
    if cid.startswith(vault_client.PREFIX):
        cid = _secret(spec["id"])
    if not (cid and issuer and configured(provider)):
        raise SsoError("That sign-in is not set up.", 404)
    return cid, issuer


def _client(provider: str) -> tuple[str, str, str]:
    cid, issuer = _ids(provider)
    secret = _secret(_ENV[provider]["secret"])
    if not secret:
        raise SsoError("That sign-in is not set up.", 404)
    return cid, secret, issuer


def redirect_uri(host: str, scheme: str, provider: str) -> str:
    """The return address for this visit. The host must already be one Crew answers to."""
    if not hosts.allowed(host):
        raise SsoError(hosts.NOT_OURS, 421)
    if provider not in PROVIDERS:
        raise SsoError("That sign-in is not set up.", 404)
    kind = "https" if scheme in {"https", "wss"} else "http"
    return f"{kind}://{host}/crew/signin/sso/{provider}/callback"


def _keep(pending: Pending) -> str:
    token, now = secrets.token_urlsafe(32), time.time()
    with _lock:
        stale = [k for k, p in _pending.items() if p.until < now]
        for k in stale:
            _pending.pop(k, None)
        if len(_pending) > 2000:
            oldest = sorted(_pending, key=lambda k: _pending[k].until)[:500]
            for k in oldest:
                _pending.pop(k, None)
        _pending[token] = pending
    return token


def _take(token: str) -> Pending | None:
    with _lock:
        return _pending.pop(token, None)


def _http() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False)


def _get_json(url: str) -> dict[str, Any]:
    if not url.startswith("https://") and not url.startswith("http://127.0.0.1"):
        raise SsoError("That sign-in is not set up.", 502)
    try:
        with _http() as client:
            res = client.get(url, headers={"accept": "application/json"})
    except httpx.HTTPError:
        raise SsoError("That sign-in is not set up.", 502) from None
    if res.status_code != 200:
        raise SsoError("That sign-in is not set up.", 502)
    try:
        data = res.json()
    except ValueError:
        raise SsoError("That sign-in is not set up.", 502) from None
    return data if isinstance(data, dict) else {}


def discovery(issuer: str) -> dict[str, Any]:
    now = time.time()
    with _lock:
        kept = _discovery.get(issuer)
        if kept and kept[0] > now:
            return kept[1]
    data = _get_json(issuer.rstrip("/") + "/.well-known/openid-configuration")
    if not data.get("authorization_endpoint") or not data.get("token_endpoint"):
        raise SsoError("That sign-in is not set up.", 502)
    with _lock:
        _discovery[issuer] = (now + DISCOVERY_S, data)
    return data


def _jwks_of(url: str) -> dict[str, Any]:
    now = time.time()
    with _lock:
        kept = _jwks.get(url)
        if kept and kept[0] > now:
            return kept[1]
    data = _get_json(url)
    with _lock:
        _jwks[url] = (now + DISCOVERY_S, data)
    return data


def _rsa_key(jwk: dict[str, Any]) -> Any:
    if jwk.get("kty") != "RSA" or not jwk.get("n") or not jwk.get("e"):
        raise SsoError("That sign-in did not work. Try again.", 401)
    n = int.from_bytes(_b64url(str(jwk["n"])), "big")
    e = int.from_bytes(_b64url(str(jwk["e"])), "big")
    return RSAPublicNumbers(e, n).public_key()


def _claims(id_token: str, *, issuer: str, audience: str, nonce: str, jwks_url: str) -> dict[str, Any]:
    parts = id_token.split(".")
    if len(parts) != 3:
        raise SsoError("That sign-in did not work. Try again.", 401)
    try:
        header = json.loads(_b64url(parts[0]))
        payload = json.loads(_b64url(parts[1]))
        sig = _b64url(parts[2])
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
        raise SsoError("That sign-in did not work. Try again.", 401) from None
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise SsoError("That sign-in did not work. Try again.", 401)
    if header.get("alg") != "RS256" or header.get("typ") not in {None, "JWT"}:
        raise SsoError("That sign-in did not work. Try again.", 401)
    keys = _jwks_of(jwks_url).get("keys") or []
    kid = header.get("kid")
    jwk = next((k for k in keys if isinstance(k, dict) and k.get("kid") == kid), None) if kid else None
    if jwk is None and len(keys) == 1 and isinstance(keys[0], dict):
        jwk = keys[0]
    if jwk is None:
        raise SsoError("That sign-in did not work. Try again.", 401)
    try:
        _rsa_key(jwk).verify(sig, f"{parts[0]}.{parts[1]}".encode(), padding.PKCS1v15(), SHA256())
    except Exception:
        raise SsoError("That sign-in did not work. Try again.", 401) from None
    now = time.time()
    try:
        exp = float(payload["exp"])
        iss = str(payload.get("iss") or "")
        aud = payload.get("aud")
    except (TypeError, ValueError, KeyError):
        raise SsoError("That sign-in did not work. Try again.", 401) from None
    audiences = [aud] if isinstance(aud, str) else [a for a in aud if isinstance(a, str)] if isinstance(aud, list) else []
    if iss.rstrip("/") != issuer.rstrip("/") or audience not in audiences or exp + 60 < now:
        raise SsoError("That sign-in did not work. Try again.", 401)
    if not nonce or payload.get("nonce") != nonce:
        raise SsoError("That sign-in did not work. Try again.", 401)
    return payload


def _email(claims: dict[str, Any]) -> str:
    """Fail closed: a missing or unverified address is not a sign-in."""
    if claims.get("email_verified") is not True:
        raise SsoError("That sign-in did not work. Try again.", 401)
    value = claims.get("email")
    if not isinstance(value, str) or "@" not in value:
        raise SsoError("That sign-in did not work. Try again.", 401)
    return signin.clean_email(value)


def _name(claims: dict[str, Any], email: str) -> str:
    for key in ("name", "given_name"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            try:
                return signin.clean_name(value)
            except signin.SigninError:
                pass
    local = email.split("@")[0].replace(".", " ").replace("_", " ")
    try:
        return signin.clean_name(local or "Signed in")
    except signin.SigninError:
        return signin.clean_name("Signed in person")


def _role() -> str:
    """Auto-provisioned people are a viewer or a member. Never an owner."""
    said = _env(DEFAULT_ROLE_ENV).strip().lower()
    if said == signin.OWNER:
        return signin.VIEWER
    return said if said in PROVISION_ROLES else signin.VIEWER


def _may_provision(email: str) -> None:
    if _env(AUTO_PROVISION) != "1":
        raise SsoError("That sign-in did not work. Try again.", 401)
    raw = _env(ALLOWED_DOMAINS)
    if not raw:
        return
    domain = email.rsplit("@", 1)[-1]
    allowed = {part.strip().lower().lstrip("@") for part in raw.split(",") if part.strip()}
    if domain not in allowed:
        raise SsoError("That sign-in did not work. Try again.", 401)


def _set_cookie(request: Request, response: Response, name: str, value: str, age: int, samesite: str) -> None:
    response.set_cookie(
        signin.cookie_name(request.scope, name),
        value,
        max_age=age,
        path="/",
        httponly=True,
        samesite=samesite,  # type: ignore[arg-type]
        secure=request.scope.get("scheme") == "https",
    )


def _fail() -> RedirectResponse:
    return RedirectResponse("/signin?sso=refused", 303, {"Cache-Control": "no-store"})


def start(request: Request, provider: str) -> Response:
    if provider not in PROVIDERS or not configured(provider):
        raise SsoError("That sign-in is not set up.", 404)
    cid, issuer = _ids(provider)
    host = request.headers.get("host", "")
    redirect = redirect_uri(host, str(request.scope.get("scheme") or "http"), provider)
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url_text(hashlib.sha256(verifier.encode()).digest())
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    doc = discovery(issuer)
    token = _keep(Pending(provider, state, nonce, verifier, redirect, time.time() + PENDING_S))
    query = urlencode(
        {
            "client_id": cid,
            "response_type": "code",
            "scope": "openid email profile",
            "redirect_uri": redirect,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = RedirectResponse(str(doc["authorization_endpoint"]) + "?" + query, 302, {"Cache-Control": "no-store"})
    _set_cookie(request, response, OIDC_COOKIE, token, PENDING_S, "lax")
    return response


def _exchange(doc: dict[str, Any], *, code: str, pending: Pending, cid: str, secret: str) -> dict[str, Any]:
    try:
        with _http() as client:
            res = client.post(
                str(doc["token_endpoint"]),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": pending.redirect,
                    "client_id": cid,
                    "client_secret": secret,
                    "code_verifier": pending.verifier,
                },
                headers={"accept": "application/json"},
            )
    except httpx.HTTPError:
        raise SsoError("That sign-in did not work. Try again.", 401) from None
    if res.status_code != 200:
        raise SsoError("That sign-in did not work. Try again.", 401)
    try:
        data = res.json()
    except ValueError:
        raise SsoError("That sign-in did not work. Try again.", 401) from None
    return data if isinstance(data, dict) else {}


def finish(request: Request, provider: str, store: signin.SigninStore) -> Response:
    if provider not in PROVIDERS:
        return _fail()
    if request.query_params.get("error"):
        return _fail()
    code = request.query_params.get("code") or ""
    state = request.query_params.get("state") or ""
    token = signin.cookie(request.scope, OIDC_COOKIE)
    pending = _take(token) if token else None
    if pending is None or pending.until < time.time() or pending.provider != provider:
        return _fail()
    if not code or not state or not secrets.compare_digest(pending.state, state):
        return _fail()
    host = request.headers.get("host", "")
    try:
        expected = redirect_uri(host, str(request.scope.get("scheme") or "http"), provider)
    except SsoError:
        return _fail()
    if pending.redirect != expected:
        return _fail()
    try:
        cid, secret, issuer = _client(provider)
        doc = discovery(issuer)
        tokens = _exchange(doc, code=code, pending=pending, cid=cid, secret=secret)
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise SsoError("That sign-in did not work. Try again.", 401)
        jwks_url = str(doc.get("jwks_uri") or "")
        if not jwks_url:
            raise SsoError("That sign-in did not work. Try again.", 401)
        claims = _claims(id_token, issuer=issuer, audience=cid, nonce=pending.nonce, jwks_url=jwks_url)
        email = _email(claims)
        role = _role()
        try:
            person = store.federated(_name(claims, email), email, role, create=False)
        except signin.SigninError:
            _may_provision(email)
            person = store.federated(_name(claims, email), email, role, create=True)
    except (SsoError, signin.SigninError):
        return _fail()
    if person.two_step:
        held = store.hold_oidc(person.id)
        response = RedirectResponse("/signin?sso=code", 303, {"Cache-Control": "no-store"})
        _set_cookie(request, response, OIDC_COOKIE, "", 0, "lax")
        _set_cookie(request, response, CODE_COOKIE, held, PENDING_S, "strict")
        return response
    session, browser = store.open_session(person, signin.cookie(request.scope))
    signin._record(person.name, "signed in with", LABELS.get(provider, "SSO"))
    to = "/signin#two-step" if person.must_enrol else "/app"
    response = RedirectResponse(to, 303, {"Cache-Control": "no-store"})
    _set_cookie(request, response, OIDC_COOKIE, "", 0, "lax")
    _set_cookie(request, response, signin.COOKIE, session, signin.SESSION_S, "strict")
    _set_cookie(request, response, signin.BROWSER_COOKIE, browser, 365 * 86400, "strict")
    return response


def build_router(store: signin.SigninStore) -> APIRouter:
    router = APIRouter(prefix="/crew/signin/sso")

    @router.get("/{provider}")
    def begin(request: Request, provider: str) -> Response:
        try:
            return start(request, provider)
        except SsoError as exc:
            if exc.code == 404:
                return RedirectResponse("/signin?sso=missing", 303, {"Cache-Control": "no-store"})
            if exc.code == 421:
                return RedirectResponse("/signin?sso=host", 303, {"Cache-Control": "no-store"})
            return _fail()

    @router.get("/{provider}/callback")
    def callback(request: Request, provider: str) -> Response:
        return finish(request, provider, store)

    @router.post("/code")
    def code(request: Request, body: dict[str, Any] = Depends(json_object)) -> JSONResponse:
        token = signin.cookie(request.scope, CODE_COOKIE)
        try:
            person = store.finish_oidc(token, body.get("code"))
        except signin.SigninError as exc:
            headers = {"Retry-After": str(exc.wait)} if exc.wait else {}
            if exc.need:
                headers["X-Crew-Need"] = exc.need
            raise HTTPException(exc.code, str(exc), headers or None) from None
        session, browser = store.open_session(person, signin.cookie(request.scope))
        signin._record(person.name, "signed in with", "SSO")
        response = JSONResponse({"name": person.name, "role": person.role})
        _set_cookie(request, response, CODE_COOKIE, "", 0, "strict")
        _set_cookie(request, response, signin.COOKIE, session, signin.SESSION_S, "strict")
        if browser:
            _set_cookie(request, response, signin.BROWSER_COOKIE, browser, 365 * 86400, "strict")
        return response

    return router
