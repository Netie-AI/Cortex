"""Saved secrets for this Crew: ``vault.put(name, value)``, ``get``, ``delete``.

AES-GCM, one row a name in ``vault.db``. The key that opens them is a file of its own, mode
600: ``CREW_VAULT_KEY_FILE``, or ``vault.key`` in the data folder. Someone who copies only the
database learns the names, the last four characters and the notes. Someone who copies both
files can read everything, so a backup should leave the key file out, and the key file should
sit outside the data folder when that whole folder is copied.

A value never goes into a log, an error or ``info``.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_FILE_ENV = "CREW_VAULT_KEY_FILE"
MAX_VALUE = 20_000
_NAME = re.compile(r"[a-z0-9][a-z0-9._:-]{0,119}")
_SCHEMA = """CREATE TABLE IF NOT EXISTS secrets (
    name TEXT PRIMARY KEY, box BLOB NOT NULL, last4 TEXT NOT NULL,
    note TEXT NOT NULL, at TEXT NOT NULL)"""


class VaultError(ValueError):
    """One plain sentence, never with a value in it."""


def private_file(path: Path, data: bytes) -> None:
    """A new file only its owner can read, from the first byte. Refuses to replace one."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


class Vault:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "vault.db"
        named = os.environ.get(KEY_FILE_ENV, "").strip()
        self.key_path = Path(named) if named else Path(data_dir) / "vault.key"
        self._lock = threading.RLock()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                private_file(self.path, b"")
            except FileExistsError:
                pass
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute(_SCHEMA)
                yield db
        finally:
            db.close()

    def _box(self, *, make: bool) -> AESGCM:
        try:
            key = self.key_path.read_bytes()
        except FileNotFoundError:
            if not make:
                raise VaultError(
                    "The file that opens the saved keys is gone. Remove the saved key and add it again."
                ) from None
            self.key_path.parent.mkdir(parents=True, exist_ok=True)
            key = AESGCM.generate_key(256)
            try:
                private_file(self.key_path, key)
            except FileExistsError:
                key = self.key_path.read_bytes()
        except OSError as exc:
            raise VaultError(f"The file that opens the saved keys cannot be read ({type(exc).__name__}).") from None
        if len(key) != 32:
            raise VaultError("The file that opens the saved keys is damaged. Put back a good copy of it.")
        if os.name == "posix" and self.key_path.stat().st_mode & 0o077:
            os.chmod(self.key_path, 0o600)
        return AESGCM(key)

    @staticmethod
    def _name(name: str) -> str:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise VaultError("That is not a name for a saved key.")
        return name

    def put(self, name: str, value: str, *, note: str = "") -> dict[str, Any]:
        """Keep ``value`` under ``name``, in place of what was there. ``note`` is not secret."""
        self._name(name)
        if not isinstance(value, str) or not value or len(value) > MAX_VALUE:
            raise VaultError("There is nothing to save, or it is too long.")
        with self._lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            # With other secrets held, a missing key file is a loss to report, not to paper over.
            others = db.execute("SELECT 1 FROM secrets WHERE name != ?", (name,)).fetchone()
            box, nonce = self._box(make=others is None), os.urandom(12)
            sealed = nonce + box.encrypt(nonce, value.encode("utf-8"), name.encode())
            last4 = value[-4:] if len(value) >= 16 else ""
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            db.execute("INSERT OR REPLACE INTO secrets VALUES (?, ?, ?, ?, ?)", (name, sealed, last4, note[:200], now))
        return self.info(name) or {}

    def get(self, name: str) -> str | None:
        """The value, or None when nothing is saved. Raises when it is there but cannot be opened."""
        with self._db() as db:
            row = db.execute("SELECT box FROM secrets WHERE name = ?", (self._name(name),)).fetchone()
        if row is None:
            return None
        sealed = bytes(row["box"])
        try:
            return self._box(make=False).decrypt(sealed[:12], sealed[12:], name.encode()).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            if isinstance(exc, VaultError):
                raise
            raise VaultError("A saved key cannot be opened. Remove it and add it again.") from None

    def delete(self, name: str) -> bool:
        with self._db() as db:
            db.execute("PRAGMA secure_delete = ON")
            return db.execute("DELETE FROM secrets WHERE name = ?", (self._name(name),)).rowcount > 0

    def info(self, name: str) -> dict[str, Any] | None:
        """What a page may show: the last four characters, the note and when it was saved."""
        with self._db() as db:
            row = db.execute("SELECT name, last4, note, at FROM secrets WHERE name = ?", (self._name(name),)).fetchone()
        return dict(row) if row else None


_vault: Vault | None = None


def configure(data_dir: Path) -> Vault:
    global _vault
    _vault = Vault(data_dir)
    return _vault


def default() -> Vault:
    if _vault is not None:
        return _vault
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


def put(name: str, value: str, *, note: str = "") -> dict[str, Any]:
    return default().put(name, value, note=note)


def get(name: str) -> str | None:
    return default().get(name)


def delete(name: str) -> bool:
    return default().delete(name)


def info(name: str) -> dict[str, Any] | None:
    return default().info(name)
