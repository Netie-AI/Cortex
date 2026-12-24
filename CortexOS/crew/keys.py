"""Operator settings, stored under data/crew/ (gitignored), and the way of a key into OpenVault.

Env vars always win over the file so a shell-exported value is never overwritten on boot.
Saving a setting writes the file and updates this process. Saving a key or a password puts it in
OpenVault and keeps its reference (``vault-refs.json``). GET never returns secret values.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from CortexOS.crew import vault_client
from CortexOS.integrations.harness import secrets as harness_secrets

KNOWN = (
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "CURSOR_API_KEY",
    "XAI_API_KEY",
    "GROQ_API_KEY",
    "GOOGLE_API_KEY",
    "CEREBRAS_API_KEY",
    "MISTRAL_API_KEY",
    "CREW_MODEL",
    "CREW_PROVIDER",
    "CREW_OPENAI_BASE_URL",
    "CREW_CURSOR_BASE_URL",
    "CREW_ANTHROPIC_BASE_URL",
    "CREW_DEEPSEEK_BASE_URL",
    "CREW_ANTHROPIC_MODEL",
    "CREW_OPENROUTER_MODEL",
    "CREW_DEEPSEEK_MODEL",
    "CREW_OPENAI_MODEL",
    "CREW_CURSOR_MODEL",
    "CREW_XAI_MODEL",
    "CREW_OPENVAULT_MODEL",
    "GMAIL_IMAP_USER",
    "GMAIL_APP_PASSWORD",
    "GMAIL_IMAP_HOST",
)


_kept_in: Path | None = None  # where the last call kept things, for a status without a folder


def _path(data_dir: Path) -> Path:
    return data_dir / "keys.json"


def load_saved(data_dir: Path) -> dict[str, str]:
    path = _path(data_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        if key in KNOWN and isinstance(value, str) and value.strip():
            out[key] = value.strip()
    return out


def apply_saved(data_dir: Path) -> None:
    """Fill empty env slots from the saved file. Does not clobber a live env."""
    global _kept_in
    _kept_in = data_dir
    for key, value in load_saved(data_dir).items():
        if not os.environ.get(key) and key != "CURSOR_API_KEY":  # nothing here may use a Cursor key that lies about
            os.environ[key] = value


def is_secret(key: str) -> bool:
    return key.endswith("_API_KEY") or key == "GMAIL_APP_PASSWORD"


def _refs_path(data_dir: Path) -> Path:
    return data_dir / "vault-refs.json"


def refs(data_dir: Path) -> dict[str, str]:
    """Which key is which reference in OpenVault. No secret is in here."""
    try:
        held = json.loads(_refs_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in held.items() if k in KNOWN} if isinstance(held, dict) else {}


def _ai_key(key: str, value: str) -> dict[str, Any]:
    """Put one AI key into OpenVault through the join. It tests the key and spends it; Crew holds no admin token for this."""
    from CortexOS.crew.openvault import _ENV_TO_PROVIDER, reset_vault_cache

    if os.environ.get("CREW_OPENVAULT", "1") == "0":
        return {"ok": False, "detail": "CREW_OPENVAULT=0"}
    value = value.strip()
    if not value:
        return {"ok": False, "detail": "empty secret"}
    provider = _ENV_TO_PROVIDER.get(key, "custom")
    if provider == "custom":
        return {"ok": False, "detail": f"{key}: add this one on OpenVault's own page, under All details"}
    try:
        made = vault_client.add(provider, "", {"key": value}, helpers=())
    except vault_client.VaultProblem as exc:
        if exc.why == "duplicate":
            return {"ok": True, "label": key, "id": "", "provider": provider, "action": "kept"}
        return {"ok": False, "detail": str(exc), "locked": isinstance(exc, vault_client.VaultLocked)}
    reset_vault_cache()
    return {"ok": True, "label": key, "id": made["ref"], "provider": provider, "action": "created"}


def _to_vault(key: str, value: str, near: dict[str, str]) -> dict[str, Any]:
    if key == "CURSOR_API_KEY":
        from CortexOS.crew.config import CURSOR_IS_NO_MODEL

        return {"ok": False, "detail": CURSOR_IS_NO_MODEL}
    if key != "GMAIL_APP_PASSWORD":
        from CortexOS.crew import bots, openvault

        if bots.customer_mode() or vault_client.joined():
            return _ai_key(key, value)
        return openvault.upsert_env_key(key, value)  # the operator's own desk, not joined: as before
    user = near.get("GMAIL_IMAP_USER") or os.environ.get("GMAIL_IMAP_USER", "")
    host = near.get("GMAIL_IMAP_HOST") or os.environ.get("GMAIL_IMAP_HOST", "") or "imap.gmail.com"
    try:
        return {"ok": True, "id": vault_client.put("mail", user or "Mailbox", {"user": user, "password": value, "host": host})}
    except vault_client.VaultProblem as exc:
        return {"ok": False, "detail": str(exc)}


def _out_of_vault(ref: str) -> bool:
    if not ref:
        return True
    try:
        vault_client.remove(ref)
    except vault_client.VaultProblem:
        return False
    return True


def save(data_dir: Path, updates: dict[str, str | None]) -> dict[str, Any]:
    """Merge settings into the file and this process. Empty string unsets.

    A key or a password is not a setting: it goes to OpenVault and only its reference stays here.
    When OpenVault does not take it, it is not kept at all, and ``refused`` says why. There is
    no second place for it, on disk or in this process.
    """
    current, held, refused = load_saved(data_dir), refs(data_dir), {}
    before = dict(held)
    near = {k: str(v).strip() for k, v in updates.items() if v}
    for key, value in updates.items():
        if key not in KNOWN:
            continue
        given = str(value or "").strip()
        if not is_secret(key):
            if given:
                os.environ[key] = current[key] = given
            else:
                current.pop(key, None)
                os.environ.pop(key, None)
            continue
        if given:
            got = _to_vault(key, given, near)
            if not got.get("ok"):
                said = str(got.get("detail") or "OpenVault did not take it")
                said = harness_secrets.redact_secrets(said.replace(given, harness_secrets.REDACTED))
                refused[key] = os.environ["CREW_VAULT_LAST_ERROR"] = said
                continue
            os.environ.pop("CREW_VAULT_LAST_ERROR", None)
            held[key] = str(got.get("id") or held.get(key) or "")
        elif _out_of_vault(held.get(key, "")):
            held.pop(key, None)
        else:
            refused[key] = "OpenVault could not be reached, so this key is still in it."
            continue
        # An old copy from before the vault goes, now that the new one is safe or was taken away.
        current.pop(key, None)
        os.environ.pop(key, None)
    data_dir.mkdir(parents=True, exist_ok=True)
    _write_private(_path(data_dir), json.dumps(current, indent=2))
    if held != before:
        _write_private(_refs_path(data_dir), json.dumps(held, indent=2))
    out = status(data_dir)
    return {**out, "refused": refused} if refused else out


def left_on_disk(data_dir: Path) -> list[str]:
    """Names of keys that an earlier version wrote into its own file. Never the values."""
    return sorted(k for k in load_saved(data_dir) if is_secret(k))


def move_to_vault(data_dir: Path) -> dict[str, Any]:
    """Those keys go to OpenVault. One that OpenVault does not take stays where it was, with the reason."""
    old = {k: v for k, v in load_saved(data_dir).items() if is_secret(k)}
    said = save(data_dir, dict(old)) if old else {}
    refused = said.get("refused", {})
    return {"moved": sorted(set(old) - set(refused)), "refused": refused}


def _write_private(path: Path, text: str) -> None:
    """Create or replace ``path`` with mode 0600 from the first byte (no 0644 window)."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def status(data_dir: Path | None = None) -> dict[str, Any]:
    """What is set: in this process, or as a reference in the vault."""
    global _kept_in
    _kept_in = data_dir or _kept_in
    held = refs(_kept_in) if _kept_in else {}
    fields: dict[str, dict[str, bool]] = {}
    for key in KNOWN:
        fields[key] = {"configured": bool(os.environ.get(key)) or key in held}
    return {"fields": fields}


def public_fields() -> list[dict[str, str]]:
    """UI form labels; never includes values."""
    return [
        {"key": "ANTHROPIC_API_KEY", "label": "Anthropic", "hint": "sk-ant-..."},
        {"key": "OPENROUTER_API_KEY", "label": "OpenRouter", "hint": "sk-or-..."},
        {"key": "DEEPSEEK_API_KEY", "label": "DeepSeek", "hint": "cheap default"},
        {"key": "OPENAI_API_KEY", "label": "OpenAI / compatible", "hint": "sk-..."},
        {"key": "CREW_OPENAI_BASE_URL", "label": "OpenAI-compatible base URL", "hint": "http://host/v1"},
        {"key": "CREW_ANTHROPIC_BASE_URL", "label": "Anthropic-compatible base URL", "hint": "https://host/anthropic"},
        {"key": "GMAIL_IMAP_USER", "label": "Gmail IMAP user", "hint": "you@gmail.com"},
        {"key": "GMAIL_APP_PASSWORD", "label": "Gmail app password", "hint": "IMAP read; Crew never sends"},
        {"key": "GROQ_API_KEY", "label": "Groq", "hint": "gsk_... (vaulted, used via OpenVault)"},
        {"key": "GOOGLE_API_KEY", "label": "Google AI", "hint": "AIza..."},
        {"key": "CEREBRAS_API_KEY", "label": "Cerebras", "hint": "csk-..."},
        {"key": "MISTRAL_API_KEY", "label": "Mistral", "hint": "vaulted via OpenVault"},
        {"key": "XAI_API_KEY", "label": "xAI / Grok", "hint": "xai-..."},
        {"key": "CREW_PROVIDER", "label": "Pinned provider", "hint": "openvault | anthropic | groq | openrouter | ..."},
        {"key": "CREW_MODEL", "label": "Explicit model override", "hint": "deepseek/deepseek-flash"},
    ]


def pin_provider(
    data_dir: Path, provider: str | None, model: str | None = None
) -> dict[str, Any]:
    """Persist the operator's host pick. Empty unpins. Never stores secrets."""
    updates: dict[str, str | None] = {}
    if (provider or "").strip().lower() == "cursor":  # no model host: what was chosen before stays
        return status(data_dir)
    if provider is not None:
        updates["CREW_PROVIDER"] = (provider or "").strip() or None
    if model is not None:
        updates["CREW_MODEL"] = (model or "").strip() or None
    return save(data_dir, updates)
