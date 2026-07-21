"""Optional Netie Cortex DMS-v2 sidecar client (soft-fail if offline).

See https://github.com/Netie-AI/Cortex/tree/dms-v2 — do NOT embed full Cortex in AirGPT.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from ai_engine import load_env

DEFAULT_URL = "http://127.0.0.1:8000"

# Soft-fail cache so offline sidecar doesn't add latency every chat turn
_avail_cache: dict[str, Any] = {"t": 0.0, "ok": False}


def _cfg() -> tuple[str, str]:
    env = load_env()
    return (env.get("CORTEX_API_URL") or DEFAULT_URL).rstrip("/"), env.get("CORTEX_API_KEY", "")


def available() -> bool:
    import time
    now = time.monotonic()
    if now - float(_avail_cache["t"]) < 12.0:
        return bool(_avail_cache["ok"])
    ok = health().get("ok") is True
    _avail_cache["t"] = now
    _avail_cache["ok"] = ok
    return ok


def health() -> dict[str, Any]:
    base, key = _cfg()
    try:
        req = urllib.request.Request(f"{base}/health", headers=_headers(key))
        with urllib.request.urlopen(req, timeout=0.45) as r:
            data = json.loads(r.read().decode())
        _avail_cache["t"] = __import__("time").monotonic()
        _avail_cache["ok"] = True
        return {"ok": True, "status": "live", "raw": data, "url": base}
    except Exception as e:
        _avail_cache["t"] = __import__("time").monotonic()
        _avail_cache["ok"] = False
        return {"ok": False, "status": "standby", "error": str(e)[:120], "url": base}


def _headers(key: str) -> dict[str, str]:
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        h["X-API-Key"] = key
    return h


def _post(path: str, body: dict, timeout: float = 1.5) -> dict | None:
    base, key = _cfg()
    try:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers=_headers(key),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"[cortex] {path} soft-fail: {e}")
        return None


def _get(path: str, timeout: float = 1.5) -> dict | list | None:
    base, key = _cfg()
    try:
        req = urllib.request.Request(f"{base}{path}", headers=_headers(key))
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"[cortex] GET {path} soft-fail: {e}")
        return None


def secure_message(text: str, block_scam: bool = True) -> str:
    """Pre-LLM gate. Returns sanitized text, or original on failure."""
    result = secure_message_full(text, block_scam=block_scam)
    if result.get("blocked"):
        return "[blocked by Cortex security harness]"
    return str(result.get("text") or text)


def secure_message_full(text: str, block_scam: bool = True) -> dict:
    """Pre-LLM gate returning the full sidecar verdict (text, blocked, scam_risk, pii_redacted)."""
    if not text:
        return {"text": text, "blocked": False, "scam_risk": 0.0}
    data = _post("/dms/secure", {"text": text, "block_scam": block_scam})
    if not data:
        # Try alternate plug-in style path
        data = _post("/dms/security/secure_message", {"text": text, "block_scam": block_scam})
    if isinstance(data, dict):
        return {
            "text": str(data.get("text") or data.get("sanitized") or data.get("safe_text") or text),
            "blocked": bool(data.get("blocked")),
            "scam_risk": float(data.get("scam_risk") or 0.0),
            "pii_redacted": bool(data.get("pii_redacted")),
        }
    return {"text": text, "blocked": False, "scam_risk": 0.0}


def classify_message(text: str) -> dict:
    if not text:
        return {}
    data = _post("/dms/classify", {"text": text}) or _post("/dms/security/classify", {"text": text})
    return data if isinstance(data, dict) else {}


def gate_user_text(text: str, *, business_require: bool = False) -> dict:
    """Run secure_message + classify. Business mode warns/blocks when Cortex is offline."""
    if not text:
        return {"ok": True, "text": text, "classify": {}, "blocked": False}
    live = available()
    if business_require and not live:
        return {
            "ok": False,
            "blocked": True,
            "warning": "Cortex sidecar required for Business safety but is offline.",
            "text": text,
            "classify": {},
        }
    if not live:
        # Personal soft-fail: skip slow connection attempts when sidecar is down
        return {"ok": True, "blocked": False, "text": text, "classify": {}, "cortex": "standby"}
    verdict = secure_message_full(text)
    if verdict.get("blocked"):
        return {
            "ok": False,
            "blocked": True,
            "text": "[blocked by Cortex security harness]",
            "classify": {},
            "scam_risk": verdict.get("scam_risk", 0.0),
        }
    classify = classify_message(text)
    return {
        "ok": True,
        "blocked": False,
        "text": verdict.get("text") or text,
        "classify": classify,
        "scam_risk": verdict.get("scam_risk", 0.0),
        "pii_redacted": verdict.get("pii_redacted", False),
    }


def append_ledger(actor: str, event_type: str, payload: dict | None = None) -> bool:
    body = {"actor": actor, "event_type": event_type, "payload": payload or {}}
    data = _post("/dms/audit/append", body) or _post("/dms/ledger/append", body)
    return bool(data and data.get("ok", True))


def audit_tail(limit: int = 20) -> list[dict]:
    # /dms/audit/tail serves the hash-chained ledger (what append_ledger writes);
    # /dms/audit is the DMS query-audit fallback for older sidecars
    data = _get(f"/dms/audit/tail?limit={limit}") or _get(f"/dms/audit?limit={limit}")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return list(data.get("events") or data.get("items") or [])
    return []


def verify_ledger() -> dict:
    data = _post("/dms/audit/verify", {}) or _get("/dms/audit/verify")
    return data if isinstance(data, dict) else {"ok": False, "error": "unreachable"}
