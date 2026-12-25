"""Online services a company keeps connected: read them again, and load what changed.

The key never touches ``gather.db``. It goes into a ``Vault`` that another part owns, under a
name made here, and is taken out only for one reading. What is kept here is which service, the
fields that are not secret, when it was read and how many rows each table had.

A service that suddenly gives far fewer rows is more often a changed permission than a real
change, so nothing is replaced until the person says so.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from CortexOS.crew import connections, gather, gather_read, vault_client
from CortexOS.crew.gather import GatherError, GatherStore

log = logging.getLogger(__name__)

HELPER_WAIT = timedelta(minutes=10)  # a helper that loops must not keep calling an outside service


class Vault(Protocol):
    """Keeps a secret under a name. ``get`` gives None when it is not there."""

    def put(self, name: str, value: str) -> object: ...

    def get(self, name: str) -> str | None: ...

    def delete(self, name: str) -> object: ...


@dataclass
class _New:
    """One table of a service as it was just read, not saved yet."""

    name: str
    origin: str
    data: bytes
    old: sqlite3.Row | None
    read: gather_read.Read | None
    tables: list[Any]
    problems: list[str]


def _vault_name(service_id: str) -> str:
    return f"gather:{service_id}"


def _split(service: str, values: dict[str, str]) -> tuple[connections.Service, dict[str, str], str]:
    """The service, its fields that are not secret, and the key."""
    known = connections.SERVICES.get(service)
    if known is None:
        raise connections.ConnectionProblem("This service is not one we can read yet.")
    given = {f["id"]: str(values.get(f["id"]) or "").strip() for f in known.fields}
    return known, {f["id"]: given[f["id"]] for f in known.fields if not f["secret"]}, given["key"]


def _origin(service: str, public: dict[str, str]) -> str:
    """Two bases of one service are two origins, so one never replaces the other."""
    return " ".join([f"online service {service}", *public.values()])


def connect(store: GatherStore, setup_id: str, service: str, values: dict[str, str], keep: bool = False) -> dict[str, Any]:
    """Read a service now. With ``keep`` its key goes to the vault, after the reading worked."""
    store._setup(setup_id)  # an unknown setup is refused before the key is used
    if keep and store.vault is None:
        raise GatherError("Keys cannot be kept on this computer yet. Untick it to read once.", 409)
    if keep and (shut := getattr(store.vault, "shut", str)()):  # said before the key is used, not after
        raise GatherError(f"The key cannot be kept now. {shut} Or untick it to read once.", 409)
    got = connections.pull(service, values)
    known, public, key = _split(service, values)
    origin = _origin(service, public)
    with store._lock:
        new = _prepare(store, setup_id, service, origin, got["tables"], set())
        changes = _changes(store, known.title, new)
        if _asks(changes):
            raise GatherError(f"{_ask_text(changes)} Nothing was changed. If this is right, take out the old one first, then bring it in again.", 409)
        made = _apply(store, setup_id, new)
        service_id = _remember(store, setup_id, service, public, key, got["tables"]) if keep else ""
    counts = {t: len(r) for t, r in got["tables"].items()}
    shown = [s for s in store.status(setup_id)["sources"] if s["id"] in made]
    return {"sources": [{"sources": [s], "note": ""} for s in shown], "rows": counts, "notes": got["notes"], "kept": keep, "service_id": service_id}


def _remember(store: GatherStore, setup_id: str, service: str, public: dict[str, str], key: str, tables: dict[str, Any]) -> str:
    fields = json.dumps(public, sort_keys=True)
    with store._db() as db:
        row = db.execute("SELECT id FROM services WHERE setup_id = ? AND service = ? AND fields = ?", (setup_id, service, fields)).fetchone()
    service_id = row["id"] if row else secrets.token_hex(8)
    assert store.vault is not None
    try:
        by_service = getattr(store.vault, "put_service", None)  # OpenVault wants to know which service it is
        if by_service:
            by_service(_vault_name(service_id), service, connections.SERVICES[service].title, {**public, "key": key})
        else:
            store.vault.put(_vault_name(service_id), key)
    except vault_client.VaultProblem as exc:
        raise GatherError(f"The data was read, but the key could not be kept. {exc}", exc.code) from None
    except Exception as exc:
        log.warning("gather: the vault did not take a key (%s)", type(exc).__name__)  # never the text: it may hold the key
        raise GatherError("The data was read, but the key could not be kept. You can still load it.", 503) from None
    with store._db() as db:
        db.execute(
            "INSERT INTO services (id, setup_id, service, fields, counts, last_read) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET counts = excluded.counts, last_read = excluded.last_read, problem = ''",
            (service_id, setup_id, service, fields, json.dumps({t: len(r) for t, r in tables.items()}), gather._now()),
        )
    store._log("gather.keep", setup_id, "ok", service)
    return service_id


def forget(store: GatherStore, setup_id: str, service_id: str) -> dict[str, Any]:
    """Take the key out of the vault. The rows that were read stay."""
    store._setup(setup_id)
    with store._db() as db:
        row = db.execute("SELECT service FROM services WHERE id = ? AND setup_id = ?", (service_id, setup_id)).fetchone()
    if row is None:
        raise GatherError("There is no connected service with that id.", 404)
    if store.vault is None:
        raise GatherError("The key store cannot be reached now, so the key was not removed. Try again.", 503)
    try:
        store.vault.delete(_vault_name(service_id))
    except vault_client.VaultProblem as exc:
        raise GatherError(f"The key was not removed. {exc}", exc.code) from None
    except Exception as exc:
        log.warning("gather: the vault did not delete a key (%s)", type(exc).__name__)
        raise GatherError("The key could not be removed. Try again.", 503) from None
    with store._db() as db:
        db.execute("DELETE FROM services WHERE id = ?", (service_id,))
    store._log("gather.forget", setup_id, "ok", row["service"])
    return {"forgotten": service_id}


def refresh(store: GatherStore, setup_id: str, accept_smaller: bool = False, who: str = "person") -> dict[str, Any]:
    """Read every kept service again, replace its tables, and load them when the old ones were loaded.

    ``status``: ``ask`` (nothing was changed, the person must say yes), ``same``, ``loaded``,
    ``partly_loaded``, ``read`` (replaced here, not loaded) or ``not_loaded`` (loading failed).
    """
    store._setup(setup_id)
    with store._db() as db:
        saved = db.execute("SELECT * FROM services WHERE setup_id = ? ORDER BY rowid", (setup_id,)).fetchall()
    if not saved:
        raise GatherError("No online service is kept connected here.", 409)
    if store.vault is None:
        raise GatherError("The key store cannot be reached now. Try again.", 503)
    problems: list[str] = []
    notes: list[str] = []
    pulled: list[tuple[sqlite3.Row, dict[str, Any]]] = []
    for row in saved:
        title = connections.SERVICES[row["service"]].title if row["service"] in connections.SERVICES else row["service"]
        said = ""
        try:
            key = store.vault.get(_vault_name(row["id"]))
        except vault_client.VaultProblem as exc:  # locked, or this helper was not allowed: its own sentence
            key, said = None, str(exc)
        except Exception as exc:  # noqa: BLE001 - whatever the vault does, the old rows stay
            log.warning("gather: the vault did not answer (%s)", type(exc).__name__)
            key = None
        if said:
            pass
        elif not key:
            said = f"The key for {title} is not kept any more. Bring it in again."
        else:
            try:
                got = connections.pull(row["service"], {**json.loads(row["fields"]), "key": key})
                pulled.append((row, got))
                notes += [f"{title}, {n}" for n in got["notes"]]
            except connections.ConnectionProblem as exc:
                said = str(exc)
        if said:
            problems.append(said)
        with store._db() as db:
            db.execute("UPDATE services SET problem = ? WHERE id = ?", (said, row["id"]))
    if not pulled:
        store._log("gather.refresh", setup_id, "failed", "; ".join(problems), who)
        raise GatherError(" ".join(problems))
    with store._lock:
        before = store.status(setup_id)
        was_loaded = before["status"] in {"loaded", "partly_loaded"}
        new: list[_New] = []
        changes: list[dict[str, Any]] = []
        for row, got in pulled:
            title = connections.SERVICES[row["service"]].title
            origin = _origin(row["service"], json.loads(row["fields"]))
            seen = {t for t, n in json.loads(row["counts"]).items() if n}
            part = _prepare(store, setup_id, row["service"], origin, got["tables"], seen)
            unread = [n for n in part if n.old is not None and n.data and n.read is None]
            problems += [f"{title}: {n.name} could not be read this time, so the old rows are kept." for n in unread]
            part = [n for n in part if n not in unread]
            new += part
            changes += _changes(store, title, part)
        if _asks(changes) and not accept_smaller:
            store._log("gather.refresh", setup_id, "asked", _ask_text(changes), who)
            return {"status": "ask", "ask": f"{_ask_text(changes)} Use the new, smaller data?", "changes": changes, "problems": problems, "notes": notes, "receipt": before["receipt"]}
        made = _apply(store, setup_id, new)
        gone = [c["table"] for c in changes if c["before"] and not c["after"]]
        if gone and before["receipt"]:
            notes.append(f"{', '.join(gone)}: empty in the service now. The rows loaded before stay in the business data, because loading only replaces tables that have rows.")
        with store._db() as db:
            for row, got in pulled:
                counts = {t: len(r) for t, r in got["tables"].items()}
                db.execute("UPDATE services SET counts = ?, last_read = ? WHERE id = ?", (json.dumps(counts), gather._now(), row["id"]))
        out: dict[str, Any] = {"status": "same", "ask": "", "changes": changes, "problems": problems, "notes": notes, "receipt": before["receipt"]}
        if made or gone:
            out["status"] = "read"
            if was_loaded:
                try:
                    receipt = store.load(setup_id)
                    out |= {"status": "loaded" if receipt["ok"] else "partly_loaded", "receipt": {k: v for k, v in receipt.items() if k not in {"setup_id", "space_id"}}}
                except GatherError as exc:
                    out |= {"status": "not_loaded"}
                    problems.append(str(exc))
            else:
                notes.append("The new rows are here but not loaded, because this setup has other things that were not loaded yet.")
    moved = "; ".join(f"{c['table']} {c['before']} to {c['after']}" for c in changes if c["before"] != c["after"])
    store._log("gather.refresh", setup_id, out["status"], moved or "same row counts", who)
    return out


def _prepare(
    store: GatherStore, setup_id: str, service: str, origin: str, tables: dict[str, list[dict[str, Any]]], seen: set[str]
) -> list[_New]:
    """Read the new rows without saving. Tables that did not change, or that the person took out, are left alone."""
    out = []
    for table, rows in tables.items():
        name = f"{service}_{table}.json"
        with store._db() as db:
            old = db.execute(
                "SELECT * FROM sources WHERE setup_id = ? AND parent_id = '' AND name = ? AND origin = ?", (setup_id, name, origin)
            ).fetchone()
        if old is None and (not rows or table in seen):
            continue
        data = json.dumps(rows, ensure_ascii=False).encode() if rows else b""
        if len(data) > gather.MAX_UPLOAD:
            raise GatherError(f"{table} is too big to read in one go. The limit is {gather.MAX_UPLOAD // (1024 * 1024)} MB.", 413)
        if old is not None and data == old["raw"]:
            continue
        answers = {(k.split("\n")[0], k.split("\n")[1]): v for k, v in json.loads(old["answers"]).items()} if old is not None else {}
        read, made, problems = gather.tables_of(name, data, gather_read.Budget(), answers) if data else (None, [], [])
        out.append(_New(name, origin, data, old, read, made, problems))
    return out


def _changes(store: GatherStore, title: str, new: list[_New]) -> list[dict[str, Any]]:
    out = []
    for n in new:
        old = {t["inner"]: t for t in json.loads(n.old["report"])["tables"]} if n.old is not None else {}
        now = {t.name: len(t.rows) for t in n.tables}
        for inner in [*old, *(i for i in now if i not in old)]:
            was = old[inner]["rows_kept"] if inner in old else 0
            out.append({"service": title, "table": old[inner]["name"] if inner in old else inner, "before": was, "after": now.get(inner, 0)})
    return out


def _asks(changes: list[dict[str, Any]]) -> bool:
    return any(2 * c["after"] < c["before"] for c in changes)


def _ask_text(changes: list[dict[str, Any]]) -> str:
    few = [c for c in changes if 2 * c["after"] < c["before"]]
    return " ".join(f"{c['service']}: {c['table']} had {c['before']} rows and now has {c['after']}." for c in few[:5])


def _apply(store: GatherStore, setup_id: str, new: list[_New]) -> list[str]:
    made = []
    for n in new:
        if not n.data:
            store.remove(setup_id, n.old["id"])  # type: ignore[index]
            continue
        source_id = n.old["id"] if n.old is not None else secrets.token_hex(8)
        kept = json.loads(n.old["answers"]) if n.old is not None else None
        store._save(setup_id, source_id, n.name, n.data, "", n.origin, n.read, n.tables, n.problems, kept)
        made.append(source_id)
    return made


def for_helper(store: GatherStore, setup_id: str) -> str:
    """The same reading for a helper or a routine. A helper can never accept a smaller table."""
    listed = store.saved_services(setup_id)
    if not listed:
        return "DENIED: no online service is kept connected. The person can do that in Set up."
    newest = max(datetime.fromisoformat(s["last_read"]) for s in listed)
    if datetime.now(timezone.utc) - newest < HELPER_WAIT:
        return f"The online services were read at {newest.isoformat()}. Wait ten minutes before reading them again."
    got = refresh(store, setup_id, who="helper")
    lines = [f"{c['service']} {c['table']}: {c['before']} rows before, {c['after']} now" for c in got["changes"]]
    if got["status"] == "ask":
        lines.append(f"NOT CHANGED, the person must decide in Set up: {got['ask']}")
    else:
        lines.append({"same": "Nothing changed.", "loaded": "The new rows are loaded.", "partly_loaded": "Some tables were not loaded.",
                      "read": "The new rows are read but not loaded yet.", "not_loaded": "The new rows are read, but loading failed."}[got["status"]])
    return "\n".join([*lines, *(f"problem: {p}" for p in got["problems"]), *(f"note: {n}" for n in got["notes"])])
