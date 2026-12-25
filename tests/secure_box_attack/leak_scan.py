"""A search for copies of a secret, in several disguises a sloppy log line or trace might use.

``scan_all`` is point 1 of the contract's "Done when" (``SECURE_BOX_API.md`` section 8): a planted
fake password goes through the whole flow, and a search of model messages, chat, database files,
logs and screenshots finds 0 copies. This module is the search. Its own tests
(``test_leak_scanner_*`` in ``tests/test_secure_box_attack.py``) prove it first on a leak added on
purpose, before it is trusted to clear anything - a scanner that always says "found nothing" is
worse than no scanner.

Every encoding checked is one a real leak could take: the raw text, base64 (both alphabets), hex,
URL percent-encoding, and JSON string-escaping. A screenshot is a JPEG and will not usually hold
any of these by chance; a database, a log line or a trace built by string-formatting a dict often
will.
"""

from __future__ import annotations

import base64
import json
import shutil
import sqlite3
import tempfile
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Hit:
    """One place the secret, or a disguised copy of it, was found."""

    artifact: str
    encoding: str

    def __str__(self) -> str:  # never carries the value itself
        return f"{self.artifact} ({self.encoding})"


def _encodings(secret: str) -> dict[str, bytes]:
    raw = secret.encode("utf-8")
    out = {
        "raw": raw,
        "base64": base64.b64encode(raw),
        "base64-urlsafe": base64.urlsafe_b64encode(raw),
        "hex": raw.hex().encode("ascii"),
        "url-encoded": urllib.parse.quote(secret, safe="").encode("ascii"),
        "json-escaped": json.dumps(secret)[1:-1].encode("utf-8"),
    }
    return {name: needle for name, needle in out.items() if needle}


def _in_bytes(data: bytes, secret: str) -> list[str]:
    return [name for name, needle in _encodings(secret).items() if needle in data]


def scan_text(artifact: str, text: str, secret: str) -> list[Hit]:
    """One piece of text: a model message, a chat line, a rendered card."""
    return [Hit(artifact, enc) for enc in _in_bytes(text.encode("utf-8", "replace"), secret)]


def scan_bytes(artifact: str, data: bytes, secret: str) -> list[Hit]:
    """One blob: a log file's bytes, a screenshot's bytes."""
    return [Hit(artifact, enc) for enc in _in_bytes(data, secret)]


def scan_path(path: Path, secret: str) -> list[Hit]:
    """A file, or every file under a folder (logs, screenshots, database files)."""
    path = Path(path)
    if path.is_dir():
        hits: list[Hit] = []
        for child in sorted(path.rglob("*")):
            if child.is_file() and not child.is_symlink():
                hits += scan_path(child, secret)
        return hits
    try:
        data = path.read_bytes()
    except OSError:
        return []
    return scan_bytes(str(path), data, secret)


def scan_sqlite(path: Path, secret: str) -> list[Hit]:
    path = Path(path)
    try:
        return _scan_tables(path, path, secret)
    except sqlite3.OperationalError:  # a running browser holds its own files: read a copy, never skip one
        with tempfile.TemporaryDirectory() as folder:
            for part in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-journal")):
                if part.exists():
                    shutil.copyfile(part, Path(folder) / part.name)
            return _scan_tables(Path(folder) / path.name, path, secret)


def _scan_tables(path: Path, named: Path, secret: str) -> list[Hit]:
    """Every column of every row of every table - not only the file's raw bytes, which a page or an
    index can split the value across."""
    path = Path(path)
    if not path.exists():
        return []
    hits: list[Hit] = []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()]
        for table in tables:
            cur = con.execute(f'SELECT * FROM "{table}"')  # noqa: S608 - table names come from sqlite_master, not a caller
            cols = [d[0] for d in cur.description or []]
            for row in cur.fetchall():
                for col, value in zip(cols, row, strict=False):
                    if value is None:
                        continue
                    text = value if isinstance(value, str) else str(value)
                    for enc in _in_bytes(text.encode("utf-8", "replace"), secret):
                        hits.append(Hit(f"{named}:{table}.{col}", enc))
    finally:
        con.close()
    return hits


def scan_all(
    secret: str,
    *,
    messages: Iterable[str] = (),
    texts: Mapping[str, str] | None = None,
    files: Iterable[Path | str] = (),
    sqlite_files: Iterable[Path | str] = (),
) -> list[Hit]:
    """Every artifact named in the contract's "Done when" line 1, in one call.

    ``messages``: what the model said (its turns, including tool calls and their arguments and
    results, rendered as the model would have seen or sent them).
    ``texts``: named blobs of text - the chat transcript rendered for a person, the rendered card.
    ``files``: logs, screenshots, trace files - scanned whole, and recursively if a path is a folder.
    ``sqlite_files``: database files - scanned by table and row, not only by raw bytes.
    """
    hits: list[Hit] = []
    for i, m in enumerate(messages):
        hits += scan_text(f"message[{i}]", m, secret)
    for name, text in (texts or {}).items():
        hits += scan_text(name, text, secret)
    for f in files:
        hits += scan_path(Path(f), secret)
    for f in sqlite_files:
        hits += scan_sqlite(Path(f), secret)
    return hits


def render_messages(messages: Iterable[Mapping[str, Any]]) -> list[str]:
    """Flatten chat-style messages (``{"role":..., "content":...}`` plus any tool-call args/results)
    to the plain text a leak would show up in, so ``scan_all(messages=...)`` can search them."""
    out: list[str] = []
    for m in messages:
        content = m.get("content")
        if content:
            out.append(str(content))
        for call in m.get("tool_calls") or []:
            out.append(json.dumps(call, default=str))
        if "name" in m and "content" in m:  # a tool result message
            out.append(f"{m.get('name')}: {m.get('content')}")
    return out
