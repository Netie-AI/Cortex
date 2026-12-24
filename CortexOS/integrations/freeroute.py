"""OpenVault FreeRoute - the one Cortex model layer (Cortex #211 follow-up).

Every Cortex model call that thinks, generates, or acts goes through here:
engine generative-ask (NL -> ontology -> SQL -> validate), Crew Insights
generate, and the Crew chat OpenVault connector. One arming rule, one measured
route, one credential. Sync and stdlib only, so the engine answer path can call
it without an event loop and Crew can adapt it on a thread.

Custody. Provider secrets never enter this process. Cortex presents either an
OpenVault-issued ``ov_`` key (``CORTEX_FREEROUTE_TOKEN``, issued by the operator
with OpenVault ``POST /api/apikeys``) or nothing, which OpenVault serves as the
loopback tier. OpenVault verifies the bearer itself; no header Cortex writes
about itself carries authority (KB A-0009).

Armed means ``GET /api/freeroute/status`` says: reachable, ``sealed`` is False,
and either ``pooled_key_count`` > 0 with a spendable hop, or OpenVault reports
a LOCAL spendable hop (Cortex #272 / OpenVault#71). Process-env provider keys,
a process-local Ollama, ``/api/keys`` rows and ``/api/healthz`` never arm
FreeRoute. A hop is local only when OpenVault marks ``served_local`` true;
Cortex never infers that from a model name. Anything else is a named refusal
(R-0011).

Measured route. OpenVault treats the requested model as a preference: it walks
hops in its own order and a hop that does not carry the requested id serves its
own first catalogued model. So every call records requested AND served, and
validity is scored against the served model from validator verdicts (SQL gate,
plausibility, static guardrail). A requested id is ranked only by the calls
where OpenVault actually served it: a substitute's verdict credits the
substitute, never the id that was asked for (FREEROUTE-HONOR-01). An id that
was never honored over ``EXPLORE_REQUESTS`` outcomes is not picked, and an
OpenVault ``pin_unavailable`` refusal is one of those outcomes. Other HTTP
refusals are recorded but never scored.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from CortexOS.integrations import freeroute_ov_local, openvault_client
from CortexOS.integrations.harness import secrets as harness_secrets

IMPL = "openvault-freeroute"
# The stdlib client as imported. A test that replaces request_json is a
# different object, so the deadline flag does not swap that replacement.
_STDLIB_REQUEST = openvault_client.request_json
TOKEN_ENV = "CORTEX_FREEROUTE_TOKEN"
MODELS_ENV = "CORTEX_FREEROUTE_MODELS"
FALLBACK_MAX_TOKENS_ENV = "CORTEX_FREEROUTE_FALLBACK_MAX_TOKENS"
STORE_ENV = "CORTEX_FREEROUTE_SCOREBOARD"
LEARN_ENV = "CORTEX_FREEROUTE_LEARN"
SWITCH_ENV = "CORTEX_FREEROUTE"
LOCAL_ONLY_ENV = "CORTEX_FREEROUTE_LOCAL_ONLY"
# OpenVault #81: JSON ``strict: true`` pins ``model`` to that catalog id.
# Default off. Off, the chat body is the same bytes as before this flag.
STRICT_ENV = "CORTEX_OV_STRICT"
# OpenVault role policy (Claude first). Default off. Off, the chat body
# is the same bytes as before this flag. On, the body carries ``role`` and
# omits ``strict`` (OpenVault returns 422 when both are present).
ROLE_ENV = "CORTEX_FREEROUTE_ROLE"
ROLES = frozenset({"sql", "reason", "summarize", "tool", "grain", "ontology"})
# Task the caller already passes -> OpenVault role. A ``-strong`` suffix is
# stripped first. Callers pass ``role=`` when this map does not name the job.
_ROLE_BY_TASK = {
    "plan-sql-sql": "sql",
    "gen-ask-sql": "sql",
    "gen-ask": "sql",
    "crew-insights-sql": "sql",
    "plan-sql-reconfirm": "reason",
    "crew-think": "reason",
    "crew-think-improve": "reason",
    "crew-brain": "reason",
    "crew-suggest": "reason",
    "crew-prompt": "reason",
    "crew-chat": "reason",
    "lane-route": "reason",
    "lane-answer-check": "reason",
    "dms-metric-check": "reason",
    "doc-answer": "summarize",
    "crew-insights": "summarize",
    "crew-act": "tool",
    "dms-metric-choose": "ontology",
    "ontology": "ontology",
    "grain": "grain",
}

ARMING_TTL_S = 5.0
REJECT_TTL_S = 60.0
INELIGIBLE_S = 60.0
EXPLORE_REQUESTS = 2
SCORE_WINDOW = 200
MAX_CANDIDATES = 6
PER_PROVIDER = 2
# What main 886e119f sends when the caller omits max_tokens. Also the upper
# bound of FALLBACK_MAX_TOKENS_ENV: a fallback must never spend more than a
# healthy call. Healthy calls use this constant and do not read the env.
HEALTHY_MAX_TOKENS = 600
# Candidate bounds used when a scoreboard miss must not widen the walk.
# max_tokens is not in this map. The cap is captured at import.
DEFAULT_FALLBACK_CAPS = {
    "max_candidates": MAX_CANDIDATES,
    "per_provider": PER_PROVIDER,
    "explore_requests": EXPLORE_REQUESTS,
}

_LOOPBACK_IDENTITIES = frozenset({"", "local", "127.0.0.1", "::1", "localhost", "testclient"})

GOOD_VERDICTS = frozenset({"gate_pass", "plausible", "static_valid"})
BAD_VERDICTS = frozenset({"gate_fail", "implausible", "static_fail"})
_FINAL_VERDICTS = frozenset({"plausible", "implausible"})

_STATUS_REASONS: dict[int, str] = {
    0: "OpenVault unreachable",
    400: "OpenVault non-retryable upstream error (HTTP 400)",
    401: "OpenVault rejected the credential (HTTP 401)",
    402: "FreeRoute pack budget exhausted (HTTP 402)",
    403: "OpenVault refused (HTTP 403)",
    429: "FreeRoute token budget exceeded (HTTP 429)",
    502: "FreeRoute fallback exhausted (HTTP 502)",
    503: "FreeRoute has no candidate hop (HTTP 503)",
}

_REDACT = re.compile(
    r"(ov_[A-Za-z0-9_\-]+|sk-[A-Za-z0-9_\-]{8,}|gsk_[A-Za-z0-9_\-]+|[A-Za-z0-9_\-]{32,})"
)

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_response_headers: ContextVar[dict[str, str] | None] = ContextVar(
    "freeroute_ov_response_headers", default=None
)
_learn_failures = 0
_arming_cache: dict[tuple[str, str], tuple[float, Arming]] = {}
_vault_cache: dict[str, tuple[float, _Vault]] = {}
_rejected: dict[tuple[str, str], tuple[float, str]] = {}
_verified: dict[tuple[str, str], str] = {}
_last_arming: dict[tuple[str, str], Arming] = {}
_store_error: dict[str, str] = {}

_journal_var: ContextVar[list[RouteStamp] | None] = ContextVar("freeroute_journal", default=None)
_precall_read_failed: ContextVar[bool] = ContextVar("freeroute_precall_read_failed", default=False)
_shadow_var: ContextVar[bool] = ContextVar("freeroute_shadow", default=False)
_split_var: ContextVar[str] = ContextVar("freeroute_split", default="product")
_transport_var: ContextVar[tuple[Callable[..., Any], str] | None] = ContextVar(
    "freeroute_transport", default=None
)

SPLIT_TRAIN = "train"
SPLIT_HELDOUT = "heldout"
SPLIT_PRODUCT = "product"
SPLIT_BENCHMARK = "benchmark"
SPLITS = frozenset({SPLIT_TRAIN, SPLIT_HELDOUT, SPLIT_PRODUCT, SPLIT_BENCHMARK})
NON_LEARNING_SPLITS = frozenset({SPLIT_HELDOUT, SPLIT_BENCHMARK})
# pick() reads through _stats/_rows. Shadow, held-out, and benchmark rows
# never train. Do not drop this filter to make a query pass.
_LEARNING_FILTER_SQL = (
    "shadow = 0 AND IFNULL(split, 'product') NOT IN ('heldout', 'benchmark')"
)
# Cortex #268 (masking) is not this slice. Record the setup; do not compare.
MASKING_STATE = "off"
SERVED_PENDING_272 = (
    "served_provider/served_model/served_local wait for Cortex #272 LOCAL-1; "
    "not inferred from requested model or OpenVault chat model name"
)


# -- redaction and credential ---------------------------------------------------


def redact(text: object, *, limit: int = 200) -> str:
    """Token shapes out, whitespace collapsed, bounded. For any OpenVault/upstream text."""
    raw = " ".join(str(text or "").split())
    return _REDACT.sub("<redacted>", raw)[:limit]


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12] if value else ""


def _token() -> str:
    """The OpenVault-issued key from ``CORTEX_FREEROUTE_TOKEN`` or a mounted ``..._FILE``."""
    return harness_secrets.read_key((TOKEN_ENV,))[0]


def child_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Copy of ``env`` without the Cortex OpenVault key or any provider secret, for any subprocess."""
    return harness_secrets.scrub(os.environ if env is None else env)


def auth_headers(bearer: str | None = None) -> dict[str, str]:
    """``bearer=None``: Cortex's own key. ``""``: send nothing. Otherwise relay it."""
    value = _token() if bearer is None else bearer.strip()
    return {"Authorization": f"Bearer {value}"} if value else {}


def _credential_fp(bearer: str | None) -> str:
    return fingerprint(_token() if bearer is None else bearer.strip())


def identity() -> dict[str, Any]:
    """Public view of the Cortex credential. Never the token."""
    token = _token()
    url = openvault_client.openvault_base_url()
    fp = fingerprint(token)
    key_id = _verified.get((url, fp), "")
    return {
        "mode": "api_key" if token else "loopback",
        "env": TOKEN_ENV,
        "fingerprint": fp,
        "key_id": key_id,
        "verified_by": "openvault" if key_id else ("" if token else "socket peer (OpenVault decides)"),
        "attributed": bool(key_id),
        "authority": False,
        "issue_with": "OpenVault POST /api/apikeys (not the Cortex key screen)",
    }


# -- arming ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Vault:
    ok: bool
    reason: str
    sealed: bool | None = None
    pooled_keys: int | None = None
    hops: tuple[dict[str, Any], ...] = ()
    catalogue: tuple[tuple[str, tuple[str, ...]], ...] = ()
    local_spendable_hops: int = 0
    local_reason: str = ""
    # Id from OpenVault status ``routes.stronger``. Empty when OV did not configure one.
    stronger_route: str = ""


@dataclass(frozen=True)
class Arming:
    armed: bool
    reason: str
    url: str
    sealed: bool | None = None
    pooled_keys: int | None = None
    spendable_hops: int = 0
    hops_public: tuple[dict[str, Any], ...] = ()
    catalogue: tuple[tuple[str, tuple[str, ...]], ...] = ()
    checked_at: float = 0.0
    probed: bool = True
    local_spendable_hops: int = 0
    local_reason: str = ""
    # Copied from OpenVault status. Cortex does not choose this provider.
    stronger_route: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "armed": self.armed,
            "reason": self.reason,
            "url": self.url,
            "sealed": self.sealed,
            "pooled_keys": self.pooled_keys,
            "spendable_hops": self.spendable_hops,
            "hops": [dict(h) for h in self.hops_public],
            "probed": self.probed,
            "custody": "openvault",
            "local_only": local_only_enabled(),
            "local_reason": self.local_reason,
        }


def unarmed(reason: str, *, url: str | None = None, probed: bool = True) -> Arming:
    return Arming(
        armed=False,
        reason=reason,
        url=url or openvault_client.openvault_base_url(),
        checked_at=time.time(),
        probed=probed,
    )


def local_only_enabled() -> bool:
    """True only for ``CORTEX_FREEROUTE_LOCAL_ONLY=1``. Fail-closed; no cloud fallback."""
    return (os.environ.get(LOCAL_ONLY_ENV) or "").strip() == "1"


def _hop_parked(hop: Mapping[str, Any]) -> bool:
    return str(hop.get("circuit") or "").lower() == "open" or bool(hop.get("park_until"))


def _read_vault(url: str, timeout: float) -> _Vault:
    status, body = openvault_client.request_json(
        "GET", "/api/freeroute/status", timeout=timeout, base=url
    )
    if status == 0:
        return _Vault(False, f"OpenVault unreachable at {url}")
    if status != 200 or not isinstance(body, dict):
        return _Vault(False, f"OpenVault /api/freeroute/status answered HTTP {status}")
    sealed = body.get("sealed")
    if not isinstance(sealed, bool):
        return _Vault(False, "OpenVault did not report seal state; FreeRoute cannot be proven armed")
    if sealed:
        return _Vault(
            False,
            "OpenVault vault is sealed; unseal it in OpenVault (Cortex never holds the passphrase)",
            sealed=True,
        )
    catalogue: dict[str, tuple[str, ...]] = {}
    raw_specs: list[dict[str, Any]] = []
    for spec in body.get("spendable") or []:
        if not isinstance(spec, dict):
            continue
        raw_specs.append(spec)
        pid = str(spec.get("id") or "").strip()
        models = tuple(str(m) for m in (spec.get("chat_models") or []) if str(m).strip())
        if pid and pid != "cortex" and models:
            catalogue[pid] = models
    raw_hops: list[dict[str, Any]] = []
    hops: list[dict[str, Any]] = []
    for hop in body.get("hops") or []:
        if not isinstance(hop, dict):
            continue
        raw_hops.append(hop)
        hops.append(
            {
                "provider": str(hop.get("provider") or ""),
                "priority": hop.get("priority"),
                "circuit": str(hop.get("circuit") or ""),
                "parked": _hop_parked(hop),
            }
        )
    spendable = [h for h in hops if h["provider"] in catalogue]
    local_n = freeroute_ov_local.count_local_spendable(raw_hops, raw_specs, set(catalogue))
    local_reason = freeroute_ov_local.local_arming_reason(body)
    routes = body.get("routes") if isinstance(body.get("routes"), dict) else {}
    stronger = str(routes.get("stronger") or "").strip()
    pooled = body.get("pooled_key_count")
    pooled_keys = pooled if isinstance(pooled, int) and not isinstance(pooled, bool) else None
    pooled_ok = pooled_keys is not None and pooled_keys > 0
    if not pooled_ok and local_n <= 0:
        return _Vault(
            False,
            "OpenVault pools no keys for FreeRoute; add keys in OpenVault",
            sealed=False,
            pooled_keys=pooled_keys,
            local_reason=local_reason,
        )
    if not spendable and local_n <= 0:
        return _Vault(
            False,
            "OpenVault has no spendable FreeRoute hop (pooled rows are not provider keys)",
            sealed=False,
            pooled_keys=pooled_keys,
            hops=tuple(hops),
            local_reason=local_reason,
        )
    return _Vault(
        True,
        "",
        sealed=False,
        pooled_keys=pooled_keys,
        hops=tuple(hops),
        catalogue=tuple(sorted(catalogue.items())),
        local_spendable_hops=local_n,
        local_reason=local_reason,
        stronger_route=stronger,
    )


def _vault(url: str, *, fresh: bool, timeout: float) -> _Vault:
    now = time.monotonic()
    with _lock:
        hit = _vault_cache.get(url)
    if hit and not fresh and now - hit[0] < ARMING_TTL_S:
        return hit[1]
    got = _read_vault(url, timeout)
    with _lock:
        _vault_cache[url] = (now, got)
    return got


def _rejection(url: str, fp: str) -> str:
    with _lock:
        hit = _rejected.get((url, fp))
    if hit and time.monotonic() < hit[0]:
        return hit[1]
    return ""


def note_rejected(credential_fp: str, reason: str, *, url: str | None = None) -> None:
    """Remember a credential OpenVault refused, keyed by the credential actually sent."""
    root = url or openvault_client.openvault_base_url()
    with _lock:
        _rejected[(root, credential_fp)] = (time.monotonic() + REJECT_TTL_S, redact(reason, limit=300))
        _arming_cache.pop((root, credential_fp), None)
        _verified.pop((root, credential_fp), None)


def _precheck(url: str, token: str, *, relay: bool) -> str:
    """Offline refusals in rule order. '' when nothing is wrong yet."""
    if (os.environ.get(SWITCH_ENV) or "1").strip() == "0":
        return f"{SWITCH_ENV}=0: FreeRoute disabled by the operator (no fallback)"
    conflict = openvault_client.openvault_base_url_conflict()
    if conflict:
        return conflict
    name = "the caller bearer" if relay else TOKEN_ENV
    if token and not (token.startswith("ov_") and len(token) >= 12):
        return f"{name} is not an OpenVault ov_ key; provider keys belong in OpenVault"
    if not openvault_client.is_loopback_url(url):
        if not token:
            return f"remote OpenVault at {url} needs an ov_ key ({name})"
        if not url.lower().startswith("https://"):
            return f"remote OpenVault at {url} needs https before an ov_ key is sent"
    return ""


def _verify_token(url: str, token: str, timeout: float) -> str:
    """'' when OpenVault attributes the key; else the named refusal (cached 60s)."""
    fp = fingerprint(token)
    status, body = openvault_client.request_json(
        "GET",
        "/api/freeroute/ratelimit",
        headers={"Authorization": f"Bearer {token}"},
        timeout=timeout,
        base=url,
    )
    if status == 0:
        return f"OpenVault unreachable at {url}"
    who = str((body or {}).get("identity") or "") if isinstance(body, dict) else ""
    if status in (401, 403) or (status == 200 and who in _LOOPBACK_IDENTITIES):
        seen = f"HTTP {status}" if status != 200 else f"identity '{who or 'none'}'"
        reason = (
            f"OpenVault did not accept {TOKEN_ENV} (resolved to {seen}); "
            "issue it with OpenVault POST /api/apikeys"
        )
        note_rejected(fp, reason, url=url)
        return reason
    if status != 200:
        return f"OpenVault did not verify {TOKEN_ENV} (HTTP {status})"
    with _lock:
        _verified[(url, fp)] = who
    return ""


def _armed_from(vault: _Vault, url: str, mode: str) -> Arming:
    spendable = [h for h in vault.hops if h["provider"] in dict(vault.catalogue)]
    live = [h for h in spendable if not h["parked"]]
    reason = (
        f"armed: {vault.pooled_keys} pooled keys, {len(spendable)} spendable hops at {url} as {mode}"
    )
    if not live:
        reason += "; every spendable hop is circuit-open or parked (OpenVault half-opens)"
    return Arming(
        armed=True,
        reason=reason,
        url=url,
        sealed=False,
        pooled_keys=vault.pooled_keys,
        spendable_hops=len(spendable),
        hops_public=vault.hops,
        catalogue=vault.catalogue,
        checked_at=time.time(),
        local_spendable_hops=vault.local_spendable_hops,
        local_reason=vault.local_reason,
        stronger_route=vault.stronger_route,
    )


def _vault_refusal(vault: _Vault, url: str) -> Arming:
    return Arming(
        armed=False,
        reason=vault.reason,
        url=url,
        sealed=vault.sealed,
        pooled_keys=vault.pooled_keys,
        spendable_hops=0,
        hops_public=vault.hops,
        checked_at=time.time(),
        local_spendable_hops=vault.local_spendable_hops,
        local_reason=vault.local_reason,
    )


def arming(*, fresh: bool = False, timeout: float = 1.5, bearer: str | None = None) -> Arming:
    """Is FreeRoute spendable for this credential? First failing rule wins, named."""
    url = openvault_client.openvault_base_url()
    relay = bearer is not None
    token = _token() if bearer is None else bearer.strip()
    fp = fingerprint(token)
    key = (url, fp)
    now = time.monotonic()
    with _lock:
        hit = _arming_cache.get(key)
    if hit and not fresh and now - hit[0] < ARMING_TTL_S:
        return hit[1]

    refused = _precheck(url, token, relay=relay) or _rejection(url, fp)
    if refused:
        result = unarmed(refused, url=url)
    else:
        vault = _vault(url, fresh=fresh, timeout=timeout)
        if not vault.ok:
            result = _vault_refusal(vault, url)
        elif token and not relay:
            bad = _verify_token(url, token, timeout)
            result = _vault_refusal(_Vault(False, bad), url) if bad else _armed_from(
                vault, url, "api_key"
            )
        else:
            result = _armed_from(vault, url, "relayed bearer" if token else "loopback tier")
    with _lock:
        _arming_cache[key] = (now, result)
        _last_arming[key] = result
    return result


def peek() -> Arming:
    """Last arming for the Cortex credential. No network."""
    key = (openvault_client.openvault_base_url(), fingerprint(_token()))
    with _lock:
        got = _last_arming.get(key)
    return got or unarmed("arming not probed yet", url=key[0], probed=False)


def leave_gate() -> tuple[bool, str]:
    """OpenVault leave-machine gate for payloads that carry schema off the box."""
    try:
        from CortexOS.integrations import openvault_gate

        gate = openvault_gate.check_gate(
            action="leave", destination="freeroute", required_providers=[]
        )
    except Exception as exc:  # noqa: BLE001 - a broken gate client is a refusal
        return False, redact(f"gate error: {exc}", limit=240)
    if gate.get("allowed") is True:
        return True, "ok:leave"
    reasons = gate.get("reasons") or ["leave-machine gate denied"]
    return False, redact("; ".join(str(r) for r in reasons), limit=240)


# -- route store ----------------------------------------------------------------


def store_path() -> Path:
    override = (os.environ.get(STORE_ENV) or "").strip()
    if override:
        return Path(override)
    from CortexOS.paths import data_path

    return data_path("engine", "freeroute_routes.db")


def _learning() -> bool:
    # Default stays 1 when unset (founder decision; not this slice).
    return (os.environ.get(LEARN_ENV) or "1").strip() != "0"


def learn_state() -> dict[str, Any]:
    """Effective CORTEX_FREEROUTE_LEARN plus whether it came from env or default."""
    if LEARN_ENV not in os.environ:
        return {"learn_enabled": _learning(), "learn_source": "default"}
    return {"learn_enabled": _learning(), "learn_source": "env"}


def _normalize_split(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    return val if val in SPLITS else SPLIT_PRODUCT


_SCHEMA = """
CREATE TABLE IF NOT EXISTS routes (
    call_id TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    requested TEXT NOT NULL,
    served TEXT NOT NULL,
    status INTEGER NOT NULL,
    usable INTEGER NOT NULL,
    scored INTEGER NOT NULL,
    verdict TEXT,
    latency_ms REAL NOT NULL,
    impl TEXT NOT NULL,
    shadow INTEGER NOT NULL,
    ts REAL NOT NULL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    split TEXT NOT NULL DEFAULT 'product',
    error_type TEXT
);
CREATE INDEX IF NOT EXISTS routes_task_requested ON routes(task, requested, ts);
CREATE INDEX IF NOT EXISTS routes_task_served ON routes(task, served, ts);
"""

_ADDITIVE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("prompt_tokens", "INTEGER"),
    ("completion_tokens", "INTEGER"),
    ("total_tokens", "INTEGER"),
    ("split", "TEXT NOT NULL DEFAULT 'product'"),
    # OpenVault ``error.type`` on a refusal. NULL on 200 and on older rows.
    ("error_type", "TEXT"),
)


def _apply_schema(con: sqlite3.Connection) -> None:
    """Create-if-missing, then ALTER ADD only. Never DROP / rename / retype."""
    con.executescript(_SCHEMA)
    existing = {row[1] for row in con.execute("PRAGMA table_info(routes)")}
    for name, decl in _ADDITIVE_COLUMNS:
        if name not in existing:
            con.execute(f"ALTER TABLE routes ADD COLUMN {name} {decl}")


def _note_store_error(exc: BaseException) -> None:
    with _lock:
        _store_error["error"] = redact(f"route store unavailable: {type(exc).__name__}: {exc}")


def learn_row_failures() -> int:
    """Learning-row writes that failed since process start or ``reset()``."""
    with _lock:
        return _learn_failures


def _record_learn_failure(where: str, exc: BaseException) -> None:
    """One learning-only miss: note it, count it, warn. No prompt text."""
    global _learn_failures
    _note_store_error(exc)
    with _lock:
        _learn_failures += 1
    _log.warning(
        "learn_row_failed where=%s error=%s: %s",
        where,
        type(exc).__name__,
        redact(str(exc)),
    )


def store_error() -> str:
    with _lock:
        return _store_error.get("error", "")


_store_lock = threading.RLock()
_initialized: set[str] = set()


def _init_file(path: Path) -> None:
    """Schema + WAL + additive columns once per path."""
    key = str(path)
    if key in _initialized:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(key, timeout=5.0)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        _apply_schema(con)
        con.commit()
    finally:
        con.close()
    _initialized.add(key)


def _open_for_write(path: Path) -> sqlite3.Connection:
    """Schema and WAL once per path (both need an exclusive lock), then plain inserts."""
    _init_file(path)
    return sqlite3.connect(str(path), timeout=5.0)


@contextmanager
def _connect(*, write: bool) -> Iterator[sqlite3.Connection | None]:
    """Yield the route store once. Cleanup runs in ``finally``.

    An open failure yields ``None`` once. A failure after the yield, including
    ``commit``, is noted and re-raised. A second yield would replace that error
    with ``RuntimeError: generator didn't stop after throw()``.
    """
    path = store_path()
    con: sqlite3.Connection | None = None
    held = False
    try:
        if write:
            _store_lock.acquire()
            held = True
            try:
                con = _open_for_write(path)
            except (sqlite3.Error, OSError) as exc:
                _note_store_error(exc)
        elif path.is_file():
            try:
                with _store_lock:
                    _init_file(path)
                con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5.0)
            except (sqlite3.Error, OSError) as exc:
                _note_store_error(exc)
        try:
            yield con
            if write and con is not None:
                con.commit()
        except (sqlite3.Error, OSError) as exc:
            _note_store_error(exc)
            raise
    finally:
        if con is not None:
            con.close()
        if held:
            _store_lock.release()


def _usage_tokens(
    usage: Mapping[str, Any] | None,
) -> tuple[int | None, int | None, int | None]:
    """Prompt / completion / total from the provider usage object. Not USD."""

    def _int(key: str) -> int | None:
        if not usage:
            return None
        val = usage.get(key)
        if isinstance(val, bool) or not isinstance(val, int | float):
            return None
        return int(val)

    prompt = _int("prompt_tokens")
    completion = _int("completion_tokens")
    total = _int("total_tokens")
    if total is None and (prompt is not None or completion is not None):
        total = int(prompt or 0) + int(completion or 0)
    return prompt, completion, total


def _write_row(
    stamp: RouteStamp,
    *,
    scored: bool,
    usage: Mapping[str, Any] | None = None,
    split: str = SPLIT_PRODUCT,
    error_type: str = "",
) -> bool:
    """Insert one learning row. False when that write fails. Never raises for it.

    Spend, budget, grant, and ledger writes are not this function. A non-store
    error still propagates.
    """
    if not _learning():
        return True
    prompt_tokens, completion_tokens, total_tokens = _usage_tokens(usage)
    missed = False

    def _do() -> None:
        nonlocal missed
        with _connect(write=True) as con:
            if con is None:
                missed = True
                return
            con.execute(
                "INSERT OR REPLACE INTO routes ("
                "call_id, task, requested, served, status, usable, scored, verdict, "
                "latency_ms, impl, shadow, ts, prompt_tokens, completion_tokens, "
                "total_tokens, split, error_type"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    stamp.call_id,
                    stamp.task,
                    stamp.requested,
                    stamp.served,
                    int(stamp.status),
                    1 if stamp.usable else 0,
                    1 if scored else 0,
                    None,
                    float(stamp.latency_ms),
                    stamp.impl,
                    1 if _shadow_var.get() else 0,
                    time.time(),
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    _normalize_split(split),
                    error_type or None,
                ),
            )

    try:
        _do()
    except (sqlite3.Error, OSError) as exc:
        _record_learn_failure("_write_row", exc)
        return False
    if missed:
        _record_learn_failure("_write_row", OSError(store_error() or "route store unavailable"))
        return False
    return True


def _rows(task: str) -> list[sqlite3.Row]:
    """Learning rows only. Shadow / held-out / benchmark never train pick().

    A pre-call read failure sets ``_precall_read_failed`` and returns no rows.
    That signal is not an empty table and not a missing file: both of those
    leave the flag false so ``pick`` still walks the catalogue.
    """
    failed = False
    try:
        path = store_path()
        with _connect(write=False) as con:
            if con is None:
                failed = path.is_file()
                return []
            con.row_factory = sqlite3.Row
            try:
                return list(
                    con.execute(
                        "SELECT * FROM routes WHERE task = ? AND "
                        + _LEARNING_FILTER_SQL
                        + " ORDER BY ts DESC LIMIT ?",
                        (task, SCORE_WINDOW * DEFAULT_FALLBACK_CAPS["max_candidates"]),
                    )
                )
            except (sqlite3.Error, OSError) as exc:
                _note_store_error(exc)
                failed = True
                return []
    except (sqlite3.Error, OSError) as exc:
        _note_store_error(exc)
        failed = True
        return []
    finally:
        _precall_read_failed.set(failed)


def _validity(row: Mapping[str, Any]) -> float:
    verdict = row["verdict"]
    if verdict in GOOD_VERDICTS:
        return 1.0
    if verdict in BAD_VERDICTS or not row["usable"]:
        return 0.0
    return 0.5


def _pin_refused(row: sqlite3.Row | Mapping[str, Any]) -> bool:
    """OpenVault refused to serve the requested id (``error.type`` pin_unavailable).

    Keyed on the error type OpenVault wrote, not on the HTTP status: a 503
    without that type (no hop, circuit) says nothing about the id.
    """
    keys = row.keys() if hasattr(row, "keys") else ()
    return "error_type" in keys and row["error_type"] == _OV_PIN_UNAVAILABLE


def _same_model(requested: str, served: str) -> bool:
    if not requested or not served:
        return False
    return requested == served or requested.rsplit("/", 1)[-1] == served.rsplit("/", 1)[-1]


# Named route refusals. Cortex does not substitute another provider and
# does not keep a list of model ids. ``MODEL_NOT_ALLOWLISTED`` is raised
# only when OpenVault's own response says the pin is outside its catalog.
MODEL_NOT_ALLOWLISTED = "FREEROUTE_MODEL_NOT_ALLOWLISTED"
MODEL_NOT_SERVED = "FREEROUTE_MODEL_NOT_SERVED"
NO_STRONGER_ROUTE = "FREEROUTE_NO_STRONGER_ROUTE"
# OpenVault vault/proxy.py (OpenVault #81): strict pin refusal. The gateway
# returns 503 with this error type and does not swap models. A park puts
# retry_after_s on the error object and Retry-After on the response.
_OV_PIN_UNAVAILABLE = "pin_unavailable"
_OV_NOT_IN_CATALOG = "not_in_catalog"
_OV_RATE_LIMITED = "rate_limited"


def strict_model_pin_enabled() -> bool:
    """True only when ``CORTEX_OV_STRICT`` is 1, true, or yes. Default off."""
    return (os.environ.get(STRICT_ENV) or "").strip().lower() in {"1", "true", "yes"}


def role_policy_enabled() -> bool:
    """True only when ``CORTEX_FREEROUTE_ROLE`` is 1, true, or yes. Default off."""
    return (os.environ.get(ROLE_ENV) or "").strip().lower() in {"1", "true", "yes"}


def chat_role(task: str, role: str = "", *, tools: bool = False) -> str:
    """OpenVault role for this call. Empty when the task names none.

    An explicit ``role`` wins when it is one of ``ROLES``. Otherwise the
    task (the call site's existing name, including a crew purpose already
    mapped onto a task) selects the role. ``-strong`` is ignored.
    """
    named = (role or "").strip().lower()
    if named in ROLES:
        return named
    key = (task or "").strip().lower()
    if key.endswith("-strong"):
        key = key[: -len("-strong")]
    found = _ROLE_BY_TASK.get(key, "")
    if found:
        return found
    if key == "grain" or key.endswith("-grain"):
        return "grain"
    if key == "ontology" or key.endswith("-ontology"):
        return "ontology"
    if key.endswith("-sql"):
        return "sql"
    if tools:
        return "tool"
    return ""


def _as_retry_seconds(value: Any) -> int | None:
    """A non-negative whole number of seconds, or None when OV did not give one."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        if value < 0 or value != value:
            return None
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def note_response_headers(headers: Mapping[str, str] | None) -> None:
    """Remember response headers for this task. Empty clears them.

    The stdlib client copies these off the response it already holds.
    A test double that replaces request_json can call this with the
    Retry-After it wants observed.
    """
    if not headers:
        _response_headers.set({})
        return
    _response_headers.set({str(key): str(value) for key, value in headers.items()})


def take_response_headers() -> dict[str, str]:
    """Return headers noted since the last take, then clear them."""
    found = _response_headers.get()
    _response_headers.set(None)
    return dict(found or {})


def _response_header_map(headers: Any) -> dict[str, str]:
    """Copy headers before the socket closes. Empty when there are none."""
    if headers is None:
        return {}
    try:
        pairs = list(headers.items())
    except (AttributeError, TypeError):
        return {}
    return {str(key): str(value) for key, value in pairs}


def _json_dict(raw: bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _stdlib_request_noting_headers(
    method: str,
    path: str,
    *,
    body: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 5.0,
    base: str | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """One chat HTTP call. Same body bytes as ``request_json``, plus headers.

    ``request_json`` returns ``(status, body)`` and drops Retry-After. This
    call builds an opener for itself and discards it. It does not assign
    ``urllib.request.build_opener``, so other calls are not serialized and
    the stdlib function stays the stdlib function.
    """
    root = base or openvault_client.openvault_base_url()
    url = f"{root}{path}"
    payload = json.dumps(dict(body)).encode("utf-8") if body is not None else None
    sent = {"Accept": "application/json"}
    if payload is not None:
        sent["Content-Type"] = "application/json"
    sent.update(dict(headers or {}))
    try:
        req = urllib.request.Request(url, data=payload, method=method.upper(), headers=sent)
        if openvault_client.is_loopback_url(root):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        else:
            opener = urllib.request.build_opener()
        try:
            with opener.open(req, timeout=timeout) as resp:
                note_response_headers(_response_header_map(getattr(resp, "headers", None)))
                return int(resp.status), _json_dict(resp.read())
        except urllib.error.HTTPError as exc:
            note_response_headers(_response_header_map(getattr(exc, "headers", None)))
            try:
                raw = exc.read()
            except OSError:
                raw = b""
            return int(exc.code), _json_dict(raw)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, None


def _call_noting_headers(send: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Call the chat transport and keep Retry-After from its HTTP response.

    The JSON body is whatever the caller already built. The stdlib client
    is served by a per-call opener in this module. A replacement transport
    notes headers itself. ``urllib.request.build_opener`` is not replaced.
    """
    if send is _STDLIB_REQUEST:
        return _stdlib_request_noting_headers(*args, **kwargs)
    return send(*args, **kwargs)


def _retry_after_s(data: Any, headers: Mapping[str, str]) -> int | None:
    """Body ``error.retry_after_s`` when OV sent the key, else the Retry-After header.

    A present null (circuit open) stays None and does not fall through to a header.
    """
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and "retry_after_s" in err:
            return _as_retry_seconds(err.get("retry_after_s"))
    for key, value in headers.items():
        if str(key).lower() == "retry-after":
            return _as_retry_seconds(value)
    return None


def _strict_stop(status: int, data: Any) -> tuple[bool, str]:
    """(stop, error type) when the flag is on and OV refused the pin or returned 429.

    Anything else, including the flag off, is not a strict stop. The caller
    keeps the existing Completion path.
    """
    if not strict_model_pin_enabled():
        return False, ""
    err_type, _reason = freeroute_ov_local.chat_error_fields(data)
    if int(status) == 429:
        return True, err_type or _OV_RATE_LIMITED
    if err_type == _OV_PIN_UNAVAILABLE:
        return True, err_type
    return False, ""


def openvault_policy_refusal(data: Any) -> str:
    """Copy OpenVault's catalog refusal. Empty when OV did not say that.

    The model id is the one OV put on ``error.model``. Nothing here is
    compared to a list of names Cortex holds.
    """
    if not isinstance(data, dict):
        return ""
    err_type, err_reason = freeroute_ov_local.chat_error_fields(data)
    if err_type != _OV_PIN_UNAVAILABLE or err_reason != _OV_NOT_IN_CATALOG:
        return ""
    err = data.get("error")
    named = ""
    if isinstance(err, dict) and isinstance(err.get("model"), str):
        named = err["model"].strip()
    text = f"{MODEL_NOT_ALLOWLISTED}: OpenVault policy {err_reason}"
    if named:
        text += f": {named}"
    return text


def configured_stronger_route(arm: Arming) -> str:
    """Stronger route from OpenVault status. Empty when OV did not configure one."""
    return (arm.stronger_route or "").strip()


def request_was_served(requested: str, served: str) -> bool:
    """True for ``auto`` and for a served id that matches the request.

    A concrete id OpenVault did not serve is not a match. Callers must not
    treat the substitute as the answer.
    """
    if not (requested or "").strip() or requested.strip() == "auto":
        return True
    return _same_model(requested.strip(), (served or "").strip())


@dataclass
class ModelStats:
    requested: str
    requests: int = 0
    scored: int = 0
    honored_rate: float | None = None
    served_most: str = ""
    score: float | None = None
    scored_n: int = 0
    mean_latency_ms: float = 0.0
    mean_cost: float | None = None
    ineligible: str = ""


def _row_cost(row: Mapping[str, Any]) -> float | None:
    """Token cost from stored provider usage. Not USD; never invented."""
    keys = row.keys() if hasattr(row, "keys") else ()
    total = row["total_tokens"] if "total_tokens" in keys else None
    if total is not None:
        try:
            return float(total)
        except (TypeError, ValueError):
            return None
    prompt = row["prompt_tokens"] if "prompt_tokens" in keys else None
    completion = row["completion_tokens"] if "completion_tokens" in keys else None
    if prompt is None and completion is None:
        return None
    return float(prompt or 0) + float(completion or 0)


def _stats(
    task: str,
    models: list[str],
    rows: list[sqlite3.Row] | None = None,
) -> dict[str, ModelStats]:
    # ``rows`` is the one snapshot for this call. Only a direct pick() that
    # was not given one reads the store.
    if rows is None:
        rows = _rows(task)
    out: dict[str, ModelStats] = {}
    now = time.time()
    for model in models:
        mine = [r for r in rows if r["requested"] == model]
        st = ModelStats(requested=model, requests=len(mine))
        answered = [r for r in mine if r["status"] == 200 and r["served"]]
        # A pin OpenVault refused is an outcome where the id was not honored.
        outcomes = len(answered) + sum(1 for r in mine if _pin_refused(r))
        honored = sum(1 for r in answered if _same_model(model, r["served"]))
        if outcomes:
            st.honored_rate = round(honored / outcomes, 3)
        if answered:
            counts: dict[str, int] = {}
            for r in answered:
                counts[r["served"]] = counts.get(r["served"], 0) + 1
            st.served_most = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
        scored = [r for r in mine if r["scored"]]
        st.scored = len(scored)
        if scored:
            st.mean_latency_ms = round(sum(float(r["latency_ms"]) for r in scored) / len(scored), 1)
            costs = []
            for row in scored:
                cost = _row_cost(row)
                if cost is not None:
                    costs.append(cost)
            if costs:
                st.mean_cost = round(sum(costs) / len(costs), 1)
        # Validity belongs to the model that answered. An id is scored only on
        # calls where OpenVault actually served it, whoever asked for it. A
        # substitute's verdict credits the substitute and never the id that was
        # asked for; otherwise that id is picked on a model it does not get
        # (FREEROUTE-HONOR-01: inkling inherited gpt-oss-120b's validity).
        window: list[Any] = [
            r for r in rows if r["scored"] and r["served"] and _same_model(model, r["served"])
        ][:SCORE_WINDOW]
        if window and st.scored:
            total = sum(_validity(r) for r in window)
            st.score = round((total + 1.0) / (len(window) + 2.0), 4)
            st.scored_n = len(window)
        last3 = mine[:3]
        if (
            len(last3) == 3
            and all(not r["scored"] for r in last3)
            and now - float(last3[0]["ts"]) < INELIGIBLE_S
        ):
            st.ineligible = f"last 3 calls refused (HTTP {last3[0]['status']})"
        elif outcomes >= EXPLORE_REQUESTS and honored == 0:
            # Same n as exploration: once explored, an id OpenVault never served
            # is not picked. It is explored again only after its rows leave the
            # task's read window.
            got = f"served {st.served_most}" if st.served_most else "pin refused"
            st.ineligible = f"never honored (0 of {outcomes}; {got})"
        out[model] = st
    return out


# -- candidates and pick --------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    requested: str
    reason: str
    source: str
    candidates: tuple[str, ...]
    measured_n: int = 0
    measured_score: float | None = None


def candidates(
    arm: Arming,
    *,
    pin: str = "",
    pin_source: str = "",
    rows: list[sqlite3.Row] | None = None,
) -> tuple[tuple[str, ...], str]:
    # The snapshot is accepted so a call cannot score a different read than
    # the one complete() already took. Catalogue selection does not query it.
    del rows
    pinned = (pin or "").strip()
    if pinned:
        return (pinned,), f"operator pin {pin_source or 'pin'}"
    bundle = [m.strip() for m in (os.environ.get(MODELS_ENV) or "").split(",") if m.strip()]
    if bundle:
        return tuple(dict.fromkeys(bundle))[:MAX_CANDIDATES], f"operator bundle {MODELS_ENV}"
    catalogue = dict(arm.catalogue)
    found: list[str] = []
    for hop in arm.hops_public:
        if hop.get("parked"):
            continue
        for model in catalogue.get(str(hop.get("provider") or ""), ())[:PER_PROVIDER]:
            if model not in found:
                found.append(model)
    if found:
        return tuple(found[:MAX_CANDIDATES]), "live hops x OpenVault catalogue"
    return ("auto",), "delegated to OpenVault (not measured by Cortex)"


def pick(
    task: str,
    arm: Arming,
    *,
    pin: str = "",
    pin_source: str = "",
    rows: list[sqlite3.Row] | None = None,
) -> Pick:
    models, source = candidates(arm, pin=pin, pin_source=pin_source, rows=rows)
    if len(models) == 1:
        st = _stats(task, list(models), rows)[models[0]]
        return Pick(models[0], source, source, models, st.scored_n, st.score)
    stats = _stats(task, list(models), rows)
    eligible = [m for m in models if not stats[m].ineligible]
    if not eligible:
        first = models[0]
        return Pick(
            first,
            f"every candidate refused recently ({stats[first].ineligible}); trying {first}",
            source,
            models,
        )
    for model in eligible:
        st = stats[model]
        if st.requests < EXPLORE_REQUESTS:
            skipped = [m for m in models if stats[m].ineligible]
            note = f"; ineligible: {', '.join(skipped)}" if skipped else ""
            return Pick(
                model,
                f"exploring {model} ({st.requests}/{EXPLORE_REQUESTS} requests) among {len(models)}{note}",
                source,
                models,
                st.scored_n,
                st.score,
            )
    ranked = [m for m in eligible if stats[m].score is not None]
    if not ranked:
        return Pick(eligible[0], f"no scored route yet; trying {eligible[0]}", source, models)
    order = {m: i for i, m in enumerate(models)}
    best = min(
        ranked,
        key=lambda m: (-(stats[m].score or 0.0), stats[m].mean_latency_ms, order[m]),
    )
    st = stats[best]
    reason = f"measured best validity {st.score} over n={st.scored_n} among {len(ranked)} scored"
    skipped = [m for m in models if stats[m].ineligible]
    if skipped:
        reason += f"; ineligible: {', '.join(f'{m} ({stats[m].ineligible})' for m in skipped)}"
    if st.served_most and not _same_model(best, st.served_most) and (st.honored_rate or 0.0) < 0.5:
        reason += f"; not honored (served {st.served_most})"
    return Pick(best, reason, source, models, st.scored_n, st.score)


# -- stamps, journal, transport -------------------------------------------------


@dataclass
class RouteStamp:
    call_id: str
    task: str
    requested: str
    served: str = ""
    honored: bool = False
    pick_reason: str = ""
    source: str = ""
    candidates: tuple[str, ...] = ()
    status: int | None = None
    usable: bool = False
    latency_ms: float = 0.0
    error: str = ""
    impl: str = IMPL
    credential: str = ""
    measured_n: int = 0
    measured_score: float | None = None
    served_provider: str | None = None
    served_model: str | None = None
    served_local: bool = False
    served_reason: str = ""
    learn_row_failed: bool = False
    route_source: str = ""
    # Set only when CORTEX_OV_STRICT is on. Empty / None stay out of public()
    # so a flag-off stamp dumps the same keys as before.
    model_requested: str = ""
    model_served: str | None = None

    def line(self) -> str:
        """Customer-safe: what was asked and what served. Never counts or scores."""
        prefix = "" if self.impl == IMPL else f"NOT OpenVault FreeRoute ({self.impl}): "
        if self.status is None:
            text = f"FreeRoute {self.task}: not sent ({self.error})"
        else:
            text = f"FreeRoute {self.task}: asked {self.requested}, served {self.served or 'none'} ({self.source})"
        err = store_error()
        if err:
            text += f" [{err}]"
        return prefix + text

    def public(self) -> dict[str, Any]:
        body = asdict(self)
        body["candidates"] = list(self.candidates)
        body["line"] = self.line()
        if not self.model_requested and self.model_served is None:
            body.pop("model_requested", None)
            body.pop("model_served", None)
        return body


class FreeRouteStrictError(Exception):
    """OpenVault refused a strict pin or returned HTTP 429. No other model is tried.

    ``retry_after_s`` is the wait OV named (body ``error.retry_after_s``, else
    the ``Retry-After`` header). None when OV did not name one (circuit open).
    ``model_served`` is null when the pin was not served.
    """

    status: int
    error_type: str
    retry_after_s: int | None
    model_requested: str
    model_served: str | None
    stamp: RouteStamp | None
    ask_stamps: list[dict[str, Any]]

    def __init__(
        self,
        *,
        status: int,
        error_type: str,
        retry_after_s: int | None,
        model_requested: str,
        model_served: str | None,
        stamp: RouteStamp | None,
    ) -> None:
        self.status = int(status)
        self.error_type = error_type
        self.retry_after_s = retry_after_s
        self.model_requested = model_requested
        self.model_served = model_served
        self.stamp = stamp
        self.ask_stamps = []
        shown = model_served if model_served else "none"
        wait = "none" if retry_after_s is None else str(retry_after_s)
        super().__init__(
            f"FreeRouteStrictError: HTTP {self.status} {error_type} "
            f"model_requested={model_requested or 'none'} model_served={shown} "
            f"retry_after_s={wait}"
        )


def strict_error_detail(exc: FreeRouteStrictError) -> dict[str, Any]:
    """JSON detail for the /ask HTTP error. No secret, no second model."""
    return {
        "code": "FreeRouteStrictError",
        "error_type": exc.error_type,
        "retry_after_s": exc.retry_after_s,
        "model_requested": exc.model_requested,
        "model_served": exc.model_served,
        "stamps": list(exc.ask_stamps),
    }


def strict_error_status(exc: FreeRouteStrictError) -> int:
    """429 stays 429. Every other strict refusal is the OV pin status, 503."""
    return 429 if exc.status == 429 else 503


@dataclass
class Completion:
    ok: bool
    text: str = ""
    message: dict[str, Any] = field(default_factory=dict)
    stamp: RouteStamp | None = None
    reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    # The provider's ``finish_reason`` for the first choice, as sent ("" when
    # absent). ``length`` means the reply was cut off at ``max_tokens``.
    finish_reason: str = ""
    # When every hop failed: OpenVault's own line on each, redacted. And the wait
    # it named, from the body or ``Retry-After``. Both empty on an answer.
    hops: tuple[str, ...] = ()
    retry_after_s: int | None = None


@contextmanager
def journal(*, shadow: bool = False, split: str | None = None) -> Iterator[list[RouteStamp]]:
    """Collect every stamp written inside this block (threads via copy_context)."""
    stamps: list[RouteStamp] = []
    token = _journal_var.set(stamps)
    shadow_token = _shadow_var.set(shadow)
    split_token = _split_var.set(_normalize_split(split))
    try:
        yield stamps
    finally:
        _split_var.reset(split_token)
        _shadow_var.reset(shadow_token)
        _journal_var.reset(token)


@contextmanager
def use_transport(fn: Callable[..., Any], impl: str) -> Iterator[None]:
    """Replace the OpenVault transport (replay cassettes). Stamps say NOT OpenVault."""
    token = _transport_var.set((fn, impl))
    try:
        yield
    finally:
        _transport_var.reset(token)


def _journal_add(stamp: RouteStamp) -> None:
    active = _journal_var.get()
    if active is not None:
        active.append(stamp)


def note_verdict(target: RouteStamp | str | list[RouteStamp] | None, verdict: str) -> None:
    """Credit a validator verdict to a call. No-op for unknown ids or when not learning."""
    if not target or not _learning():
        return
    if verdict not in GOOD_VERDICTS and verdict not in BAD_VERDICTS:
        return
    if isinstance(target, list):
        ids = [s.call_id for s in target if s.status is not None]
    elif isinstance(target, RouteStamp):
        ids = [target.call_id] if target.status is not None else []
    else:
        ids = [str(target)]
    if not ids:
        return
    missed = False

    def _do() -> None:
        nonlocal missed
        with _connect(write=True) as con:
            if con is None:
                missed = True
                return
            for call_id in ids:
                if verdict in _FINAL_VERDICTS:
                    con.execute(
                        "UPDATE routes SET verdict = ? WHERE call_id = ?",
                        (verdict, call_id),
                    )
                else:
                    con.execute(
                        "UPDATE routes SET verdict = ? WHERE call_id = ? "
                        "AND (verdict IS NULL OR verdict NOT IN ('plausible','implausible'))",
                        (verdict, call_id),
                    )

    try:
        _do()
    except (sqlite3.Error, OSError) as exc:
        _record_learn_failure("note_verdict", exc)
        _mark_learn_failed(target)
        return
    if missed:
        _record_learn_failure("note_verdict", OSError(store_error() or "route store unavailable"))
        _mark_learn_failed(target)


def _mark_learn_failed(target: RouteStamp | str | list[RouteStamp] | None) -> None:
    items = target if isinstance(target, list) else [target]
    for item in items:
        if isinstance(item, RouteStamp):
            item.learn_row_failed = True


def last_line(stamps: list[RouteStamp] | None) -> str:
    return stamps[-1].line() if stamps else ""


def _transport() -> tuple[Callable[..., Any], str]:
    override = _transport_var.get()
    if override is not None:
        return override
    return openvault_client.request_json, IMPL


def _error_message(body: Any) -> str:
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return redact(err.get("message") or err.get("type") or "")
        if isinstance(err, str):
            return redact(err)
        if body.get("detail"):
            return redact(body.get("detail"))
    return ""


def _failed_hops(body: Any) -> tuple[str, ...]:
    """``error.details``: one line for each key OpenVault tried. The end of a line says how it ended."""
    err = body.get("error") if isinstance(body, dict) else None
    lines = err.get("details") if isinstance(err, dict) else None
    if not isinstance(lines, list):
        return ()
    said = [redact(line, limit=4000) for line in lines[:12] if isinstance(line, str)]
    return tuple(t if len(t) <= 300 else f"{t[:200]} ... {t[-90:]}" for t in said)


# -- complete -------------------------------------------------------------------


class FreeRouteFallbackCapInvalid(ValueError):
    """``CORTEX_FREEROUTE_FALLBACK_MAX_TOKENS`` is outside 1..600. Not clamped."""


def check_fallback_cap() -> int:
    """Startup read of ``FALLBACK_MAX_TOKENS_ENV``. Import calls this once.

    Unset, ``''``, spaces, and a tab are ``HEALTHY_MAX_TOKENS`` (600). Any
    other value must be an integer in 1..600. Otherwise this raises
    ``FreeRouteFallbackCapInvalid`` (``FREEROUTE_FALLBACK_CAP_INVALID``)
    and does not clamp. ``complete`` does not call this and does not
    re-read the environment.
    """
    raw = os.environ.get(FALLBACK_MAX_TOKENS_ENV)
    if raw is None or not str(raw).strip():
        return HEALTHY_MAX_TOKENS
    text = str(raw).strip()
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or value < 1 or value > HEALTHY_MAX_TOKENS:
        raise FreeRouteFallbackCapInvalid(
            f"FREEROUTE_FALLBACK_CAP_INVALID: {FALLBACK_MAX_TOKENS_ENV}={text!r} "
            f"is not an integer in 1..{HEALTHY_MAX_TOKENS}"
        )
    return value


# One read, at import. A later env change must not raise out of complete().
_FALLBACK_CAP = check_fallback_cap()


def fallback_max_tokens() -> int:
    """Cap captured at import. Does not re-read ``FALLBACK_MAX_TOKENS_ENV``."""
    return _FALLBACK_CAP


def _operator_model(pin: str) -> str:
    """Operator pin, else the first ``MODELS_ENV`` id. Empty means catalogue."""
    pinned = (pin or "").strip()
    if pinned:
        return pinned
    for part in (os.environ.get(MODELS_ENV) or "").split(","):
        model = part.strip()
        if model:
            return model
    return ""


def _is_deepseek_id(model: str) -> bool:
    """An id of DeepSeek's own API. ``vendor/deepseek-x`` is somebody else's host."""
    return (model or "").strip().lower().startswith("deepseek-")


def _thinking_off() -> dict[str, str]:
    """DeepSeek thinks by default, and with ``tools`` answers 400 to a request that leaves out
    the ``reasoning_content`` of an earlier turn (api-docs.deepseek.com/guides/thinking_mode/).
    Cortex keeps no model's private reasoning, so it does not ask for any.
    """
    return {"type": "disabled"}


def complete(
    task: str,
    messages: list[dict[str, Any]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    timeout: float = 45.0,
    accept: Callable[[str], Any] | None = None,
    pin: str = "",
    pin_source: str = "",
    egress: str = "",
    tools: list[dict[str, Any]] | None = None,
    bearer: str | None = None,
    split: str = "",
    role: str = "",
    thinking: bool = True,
) -> Completion:
    """One FreeRoute call. Refusals are named and stamped.

    ``thinking=False`` asks a DeepSeek model not to think before it answers. With
    ``tools`` that is sent either way: see ``_thinking_off``. Any other model, and
    ``auto``, gets no such field.

    A learning-only store write that fails after the answer exists still
    returns that answer and sets ``stamp.learn_row_failed``. Spend, budget,
    grant, and ledger failures are not caught here.

    A failed pre-call read is its own signal. The scoreboard is read once
    and that snapshot is what ``pick`` scores. With no operator pin and no
    ``MODELS_ENV`` bundle the body asks for ``auto`` and ``pick`` is not
    called; a pin or bundle is sent instead. Either way ``max_tokens`` is
    clamped to the cap captured at import (``fallback_max_tokens``) and
    ``route_source`` is set on the stamp only (``default_fallback`` or
    ``operator_pin``). This function does not re-read the fallback env.
    An empty readable store is not that signal. A healthy call that omits
    ``max_tokens`` sends ``HEALTHY_MAX_TOKENS``. The chat body never
    carries ``route_source``.

    ``CORTEX_FREEROUTE_ROLE`` off: ``role`` is not sent and the chat body
    bytes match the body from before this flag. On: the body carries the
    role from ``role`` or from the task, and ``strict`` is left off.
    """
    task = (task or "unnamed").strip()
    arm = arming(bearer=bearer)
    credential = (
        "cortex api_key" if bearer is None and _token()
        else "relayed bearer" if bearer else "loopback tier (unattributed)"
    )
    if not arm.armed:
        return Completion(ok=False, reason=f"FreeRoute not armed: {arm.reason}")
    if local_only_enabled() and arm.local_spendable_hops <= 0:
        named = arm.local_reason
        extra = (
            f" ({freeroute_ov_local.LOCAL_ONLY_UNAVAILABLE_TYPE} {named})"
            if named in freeroute_ov_local.LOCAL_UNAVAILABLE_REASONS
            else ""
        )
        reason = (
            f"{LOCAL_ONLY_ENV}=1: OpenVault reports no local spendable hop "
            f"(no cloud fallback){extra}"
        )
        stamp = RouteStamp(
            call_id=uuid.uuid4().hex,
            task=task,
            requested="",
            error=reason,
            credential=credential,
            served_local=False,
            served_reason=named or "OpenVault reported no local spendable hop",
        )
        _journal_add(stamp)
        return Completion(ok=False, stamp=stamp, reason=reason, text="")
    if egress == "leave":
        allowed, why = leave_gate()
        if not allowed:
            reason = f"OpenVault leave-machine gate denied: {why}"
            stamp = RouteStamp(
                call_id=uuid.uuid4().hex, task=task, requested="", error=reason, credential=credential
            )
            _journal_add(stamp)
            return Completion(ok=False, stamp=stamp, reason=reason)

    snapshot = _rows(task)
    read_failed = _precall_read_failed.get()
    operator = _operator_model(pin)
    if read_failed and operator:
        pin_reason = (
            f"operator pin {pin_source or 'pin'}"
            if (pin or "").strip()
            else f"operator bundle {MODELS_ENV}"
        )
        chosen = Pick(operator, pin_reason, "operator_pin", (operator,))
        route_source = "operator_pin"
    elif read_failed:
        chosen = Pick(
            "auto",
            "scoreboard unreadable; delegated to OpenVault",
            "default_fallback",
            ("auto",),
        )
        route_source = "default_fallback"
    else:
        chosen = pick(task, arm, pin=pin, pin_source=pin_source, rows=snapshot)
        route_source = ""
    # Omitted max_tokens on a healthy call is main's 600. The failed-read
    # clamp uses the cap captured at import and does not re-read the env.
    asked = HEALTHY_MAX_TOKENS if max_tokens is None else int(max_tokens)
    if read_failed:
        token_limit = min(asked, _FALLBACK_CAP)
    else:
        token_limit = asked
    body: dict[str, Any] = {
        "model": chosen.requested,
        "messages": messages,
        "max_tokens": token_limit,
        "stream": False,
    }
    if temperature is not None:
        body["temperature"] = float(temperature)
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if (tools or not thinking) and _is_deepseek_id(chosen.requested):
        body["thinking"] = _thinking_off()
    if local_only_enabled():
        body.update(freeroute_ov_local.local_only_request_fields())
    # OpenVault #81. JSON true only. Omitted when the flag is off so the
    # dumped body matches the bytes this function sent before the flag existed.
    # A role and strict together make OpenVault return 422, so a resolved
    # role leaves strict off. The role flag off never adds ``role``.
    named_role = chat_role(task, role, tools=bool(tools)) if role_policy_enabled() else ""
    if strict_model_pin_enabled() and not named_role:
        body["strict"] = True
    if named_role:
        body["role"] = named_role

    # Clear first so a transport that does not note headers cannot reuse an
    # older response. A real HTTP response replaces this from that call.
    note_response_headers({})
    send, impl = _transport()
    # CORTEX_CALL_DEADLINE off: timeout and the stdlib client are untouched,
    # so the chat body is the same bytes as before this flag. On: min(deadline,
    # the caller's timeout), and a client disconnect closes the httpx call.
    from CortexOS.integrations import call_deadline

    if call_deadline.enabled():
        timeout = call_deadline.cap(timeout)
        # Loaded by name. A static import would put httpx on the plan+SQL
        # graph, which may reach a model only through this module.
        if call_deadline.cancellable() and send is _STDLIB_REQUEST:
            import importlib

            send = importlib.import_module(
                "CortexOS.integrations.call_deadline_http"
            ).request_httpx
    started = time.monotonic()
    try:
        status, data = _call_noting_headers(
            send,
            "POST",
            "/v1/chat/completions",
            body=body,
            headers=auth_headers(bearer),
            timeout=timeout,
            base=arm.url,
        )
    except Exception as exc:  # noqa: BLE001 - a transport must not crash the ask
        status, data = 0, {"error": {"message": f"transport error: {type(exc).__name__}"}}
    if call_deadline.enabled():
        cancel = call_deadline.current_cancel()
        label = call_deadline.active_label() or task
        call_deadline.note(label, abandoned=cancel is not None and cancel.is_set())
    response_headers = take_response_headers()
    latency_ms = round((time.monotonic() - started) * 1000.0, 1)

    stamp = RouteStamp(
        call_id=uuid.uuid4().hex,
        task=task,
        requested=chosen.requested,
        pick_reason=chosen.reason,
        source=chosen.source,
        candidates=chosen.candidates,
        status=int(status),
        latency_ms=latency_ms,
        impl=impl,
        credential=credential,
        measured_n=chosen.measured_n,
        measured_score=chosen.measured_score,
    )
    text = ""
    message: dict[str, Any] = {}
    finish_reason = ""
    usage: dict[str, Any] = {}
    scored = False
    error_type = ""
    reason = ""
    provider, served_model, is_local, served_reason = freeroute_ov_local.served_from_response(
        data if isinstance(data, dict) else None
    )
    stamp.served_provider = provider
    stamp.served_model = served_model
    stamp.served_local = is_local
    stamp.served_reason = served_reason
    if strict_model_pin_enabled():
        stamp.model_requested = chosen.requested
        stamp.model_served = served_model
    if status == 200 and isinstance(data, dict):
        stamp.served = str(data.get("model") or "")
        stamp.honored = _same_model(chosen.requested, stamp.served)
        try:
            choice = (data.get("choices") or [{}])[0] or {}
            message = dict(choice.get("message") or {})
            message.pop("reasoning_content", None)  # private to the model: no caller shows, keeps or logs it
            finish_reason = str(choice.get("finish_reason") or "")
        except (IndexError, TypeError, AttributeError):
            message = {}
        text = str(message.get("content") or "")
        usage = dict(data.get("usage") or {}) if isinstance(data.get("usage"), dict) else {}
        usable = bool(text.strip()) or bool(message.get("tool_calls"))
        if usable and accept is not None:
            try:
                usable = bool(accept(text))
            except Exception:  # noqa: BLE001 - a raising validator means unusable
                usable = False
        stamp.usable = usable
        scored = True
        if not usable:
            reason = f"FreeRoute answer unusable for {task} (served {stamp.served or 'unknown'})"
    else:
        base = _STATUS_REASONS.get(int(status), f"OpenVault answered HTTP {status}")
        detail = _error_message(data)
        reason = f"{base}: {detail}" if detail else base
        # Refusals about custody, budget or the hop pool say nothing about the
        # model asked for; only other failures (500, 504, ...) are scored. A
        # pin_unavailable refusal is not scored either, but its error type is
        # stored and counts against the id's honored rate (_pin_refused).
        scored = int(status) not in _STATUS_REASONS
        error_type, _ = freeroute_ov_local.chat_error_fields(
            data if isinstance(data, dict) else None
        )
        if int(status) in (401, 403):
            if int(status) == 401:
                note_rejected(_credential_fp(bearer), reason, url=arm.url)
            else:
                with _lock:
                    _arming_cache.clear()
                    _vault_cache.clear()
    if local_only_enabled():
        err_type, err_reason = freeroute_ov_local.chat_error_fields(
            data if isinstance(data, dict) else None
        )
        if status == 403 and err_type == freeroute_ov_local.VAULT_SEALED_TYPE:
            reason = f"{LOCAL_ONLY_ENV}=1: {freeroute_ov_local.VAULT_SEALED_TYPE}"
            text = ""
            message = {}
            stamp.usable = False
        elif status == 503 and err_type == freeroute_ov_local.LOCAL_ONLY_UNAVAILABLE_TYPE:
            named = (
                err_reason
                if err_reason in freeroute_ov_local.LOCAL_UNAVAILABLE_REASONS
                else err_reason
            )
            reason = (
                f"{LOCAL_ONLY_ENV}=1: {freeroute_ov_local.LOCAL_ONLY_UNAVAILABLE_TYPE}"
                + (f" ({named})" if named else "")
            )
            text = ""
            message = {}
            stamp.usable = False
        elif status != 200:
            reason = (
                f"{LOCAL_ONLY_ENV}=1: OpenVault could not honour local-only"
                + (f" ({reason})" if reason else "")
            )
            text = ""
            message = {}
            stamp.usable = False
        elif not stamp.served_local:
            reason = (
                f"{LOCAL_ONLY_ENV}=1: OpenVault did not serve locally"
                + (f" ({stamp.served_reason})" if stamp.served_reason else "")
            )
            text = ""
            message = {}
            stamp.usable = False
    if not local_only_enabled():
        policy = openvault_policy_refusal(data if isinstance(data, dict) else None)
        if policy:
            reason = policy
            text = ""
            message = {}
            stamp.usable = False
    stamp.error = reason
    stamp.route_source = route_source
    stop, err_type = _strict_stop(int(status), data)
    strict_exc: FreeRouteStrictError | None = None
    if stop:
        wait = _retry_after_s(data if isinstance(data, dict) else None, response_headers)
        strict_exc = FreeRouteStrictError(
            status=int(status),
            error_type=err_type,
            retry_after_s=wait,
            model_requested=stamp.model_requested or chosen.requested,
            model_served=stamp.model_served,
            stamp=stamp,
        )
        stamp.error = str(strict_exc)
        reason = stamp.error
    if not _write_row(
        stamp,
        scored=scored,
        usage=usage,
        split=split or _split_var.get(),
        error_type=error_type,
    ):
        stamp.learn_row_failed = True
    _journal_add(stamp)
    if strict_exc is not None:
        raise strict_exc
    return Completion(
        ok=status == 200 and stamp.usable,
        text=text,
        message=message,
        stamp=stamp,
        reason=reason,
        finish_reason=finish_reason,
        usage=usage,
        hops=_failed_hops(data) if status != 200 else (),
        retry_after_s=_retry_after_s(data, response_headers) if status != 200 else None,
    )


# -- status ---------------------------------------------------------------------


def scoreboard(task: str | None = None) -> list[dict[str, Any]]:
    with _connect(write=False) as con:
        if con is None:
            return []
        con.row_factory = sqlite3.Row
        try:
            where = "WHERE task = ?" if task else ""
            args: tuple[Any, ...] = (task,) if task else ()
            rows = list(
                con.execute(
                    "SELECT task, requested, served, COUNT(*) AS n, SUM(scored) AS scored, "
                    "SUM(CASE WHEN status = 200 THEN 1 ELSE 0 END) AS answered "
                    f"FROM routes {where} GROUP BY task, requested, served ORDER BY task, n DESC",
                    args,
                )
            )
        except sqlite3.Error as exc:
            _note_store_error(exc)
            return []
    return [dict(r) for r in rows]


def store_state() -> dict[str, Any]:
    """Route-store id at call time: row count plus a hash of call_ids. No secrets."""
    path = store_path()
    empty = {"id": "n=0:empty", "row_count": 0, "sha256": "", "path": str(path)}
    if not path.is_file():
        return empty
    with _connect(write=False) as con:
        if con is None:
            return empty
        rows = list(con.execute("SELECT call_id FROM routes ORDER BY ts, call_id"))
    n = len(rows)
    digest = hashlib.sha256("\n".join(r[0] for r in rows).encode("utf-8")).hexdigest()[:16] if n else ""
    return {
        "id": f"n={n}:{digest}" if n else "n=0:empty",
        "row_count": n,
        "sha256": digest,
        "path": str(path),
    }


def router_fingerprint(stamp: RouteStamp | None = None) -> dict[str, Any]:
    """Insights setup fields. served_* copy a RouteStamp or stay unproven.

    Never inferred from requested / served / route.model. Empty stamp (no
    provider, no model, not local, empty reason) keeps SERVED_PENDING_272.
    """
    learn = learn_state()
    store = store_state()
    if stamp is None:
        served_provider: str | None = None
        served_model: str | None = None
        served_local = False
        served_reason = SERVED_PENDING_272
    else:
        served_provider = stamp.served_provider
        served_model = stamp.served_model
        served_local = bool(stamp.served_local)
        empty = (
            served_provider is None
            and served_model is None
            and served_local is False
            and not (stamp.served_reason or "").strip()
        )
        served_reason = SERVED_PENDING_272 if empty else stamp.served_reason
    return {
        "served_provider": served_provider,
        "served_model": served_model,
        "served_local": served_local,
        "served_reason": served_reason,
        "learn_enabled": learn["learn_enabled"],
        "learn_source": learn["learn_source"],
        "route_store_id": store["id"],
        "route_store": store,
        "masking_state": MASKING_STATE,
    }


def stamp_router_fingerprint(
    envelope: dict[str, Any],
    stamp: RouteStamp | None = None,
) -> dict[str, Any]:
    envelope.update(router_fingerprint(stamp))
    return envelope


def public_status(task: str | None = None) -> dict[str, Any]:
    arm = arming()
    models, source = candidates(arm) if arm.armed else ((), "")
    stats = _stats(task, list(models)) if task and models else {}
    learn = learn_state()
    store = store_state()
    return {
        "layer": "OpenVault FreeRoute (one Cortex model layer)",
        "impl": _transport()[1],
        "arming": arm.public(),
        "identity": identity(),
        "candidates": list(models),
        "candidate_source": source,
        "measured": {m: asdict(s) for m, s in stats.items()},
        "measured_excludes": ["shadow", "heldout", "benchmark"],
        "scoreboard": scoreboard(task),
        "store": str(store_path()),
        "store_error": store_error(),
        "learning": learn["learn_enabled"],
        "learn_source": learn["learn_source"],
        "route_store_id": store["id"],
        "masking_state": MASKING_STATE,
    }


def reset() -> None:
    """Drop in-process caches (arming, rejections, verification). The store stays."""
    global _learn_failures
    from CortexOS.integrations.call_deadline import reset_counts

    reset_counts()
    with _lock:
        _arming_cache.clear()
        _vault_cache.clear()
        _rejected.clear()
        _verified.clear()
        _last_arming.clear()
        _store_error.clear()
        _learn_failures = 0
    with _store_lock:
        _initialized.clear()


__all__ = [
    "Arming",
    "Completion",
    "DEFAULT_FALLBACK_CAPS",
    "FALLBACK_MAX_TOKENS_ENV",
    "FreeRouteFallbackCapInvalid",
    "FreeRouteStrictError",
    "STRICT_ENV",
    "ROLE_ENV",
    "ROLES",
    "HEALTHY_MAX_TOKENS",
    "IMPL",
    "LEARN_ENV",
    "LOCAL_ONLY_ENV",
    "MASKING_STATE",
    "Pick",
    "RouteStamp",
    "SERVED_PENDING_272",
    "SPLIT_BENCHMARK",
    "SPLIT_HELDOUT",
    "SPLIT_PRODUCT",
    "SPLIT_TRAIN",
    "TOKEN_ENV",
    "arming",
    "auth_headers",
    "candidates",
    "check_fallback_cap",
    "child_env",
    "MODEL_NOT_ALLOWLISTED",
    "MODEL_NOT_SERVED",
    "NO_STRONGER_ROUTE",
    "complete",
    "configured_stronger_route",
    "openvault_policy_refusal",
    "fallback_max_tokens",
    "fingerprint",
    "identity",
    "journal",
    "last_line",
    "learn_row_failures",
    "learn_state",
    "leave_gate",
    "local_only_enabled",
    "note_rejected",
    "note_verdict",
    "request_was_served",
    "peek",
    "pick",
    "public_status",
    "chat_role",
    "redact",
    "reset",
    "role_policy_enabled",
    "router_fingerprint",
    "scoreboard",
    "stamp_router_fingerprint",
    "strict_error_detail",
    "strict_error_status",
    "strict_model_pin_enabled",
    "store_error",
    "store_path",
    "store_state",
    "unarmed",
    "use_transport",
]
