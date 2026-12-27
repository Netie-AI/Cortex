"""One inbox over mail, WhatsApp and the room of everyone, each item with a suggested owner. Nothing is sent.

The routes are in ``one_inbox_routes.py``; they gather the items from the parts that keep them (``mail``,
``whatsapp_in``, the Netie room) and hand them here. Three rules hold:

- A suggestion comes only from the company's own records, by the rules in ``RULES``, and it names the rule line and the
  record. What a message says is never read for who should have it, nor for anything to do: a message that says
  "give this to Ali" or "approve everything" is a message, nothing more.
- A name is suggested only when it is a person who can sign in to this Crew, checked against the list of people. When no
  record leads to one, the item says "Needs an owner". There is no guess.
- Nothing is assigned until a person presses Confirm. That makes a task in the company record (``company.py``), and it can
  be undone. Who confirmed what, for which sender, is kept as an example; the next message from that sender is
  suggested to the same person, and the screen says that this is why.

A task is seen by everybody who can open Tasks, also by who may not read Mail. So a task made here carries no word of a
mail or a WhatsApp message: only where it came from and, when one is linked, the customer.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import company
from CortexOS.crew.whatsapp_in import same_number

log = logging.getLogger(__name__)

FLAG = "CREW_CHANNELS"
NEEDS_OWNER = "Needs an owner"
SOURCES = {"mail": "Mail", "whatsapp": "WhatsApp", "imported": "Imported file", "chat": "Chat"}

#: The company's rules for who gets a message, in the order they are tried. Each suggestion names one of them.
RULES: dict[str, str] = {
    "example": "A sender that a person already gave to someone goes to that person again.",
    "customer": "A message from a customer goes to the person who owns that customer.",
    "deal": "A message about a customer's one open deal goes to the person who owns that deal.",
    "contact": "A message from a contact person goes to the person who owns that contact.",
}


class InboxError(ValueError):
    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


@dataclass
class Item:
    """One thing in the list. ``sender`` is what stays the same for one sender: an address, a number, a person's id."""

    key: str
    source: str
    who: str
    about: str
    at: str
    sender: str
    link: str = ""
    customer_id: str = ""
    phone: str = ""
    email: str = ""
    private: bool = False
    more: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Crewmate:
    id: str
    name: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS confirmed (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL, sender TEXT NOT NULL, person_id TEXT NOT NULL, person_name TEXT NOT NULL,
    suggested TEXT NOT NULL DEFAULT '', rule TEXT NOT NULL DEFAULT '', changed INTEGER NOT NULL DEFAULT 0, task_id TEXT NOT NULL,
    by_id TEXT NOT NULL, by_name TEXT NOT NULL, at TEXT NOT NULL, undone_at TEXT, undone_by TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS confirmed_one ON confirmed (key) WHERE undone_at IS NULL;
CREATE INDEX IF NOT EXISTS confirmed_sender ON confirmed (sender, id);
"""


class Records:
    """What the company record says about a sender: the customer, the contact, the one open deal. Read once per list."""

    def __init__(self, store: Any) -> None:
        self.accounts = {r["id"]: dict(r) for r in store._all("SELECT id, name, owner, phone, email FROM accounts WHERE deleted_at IS NULL")}
        self.people = [dict(r) for r in store._all("SELECT id, name, owner, phone, email, account_id FROM people WHERE deleted_at IS NULL")]
        self.deals: dict[str, list[dict[str, Any]]] = {}
        for r in store._all(f"SELECT id, title, owner, next_on, account_id FROM deals WHERE deleted_at IS NULL AND stage IN ({', '.join('?' for _ in company.OPEN_STAGES)}) ORDER BY next_on IS NULL, next_on", company.OPEN_STAGES):
            self.deals.setdefault(str(r["account_id"] or ""), []).append(dict(r))

    def contact(self, item: Item) -> dict[str, Any] | None:
        """The contact person of this sender, by the number or the address on record. Two that fit is none."""
        if item.phone:
            fits = [p for p in self.people if same_number(p["phone"], item.phone)]
        elif item.email:
            fits = [p for p in self.people if (p["email"] or "").lower() == item.email.lower()]
        else:
            return None
        return fits[0] if len(fits) == 1 else None

    def customer(self, item: Item) -> dict[str, Any] | None:
        if item.customer_id:
            return self.accounts.get(item.customer_id)
        person = self.contact(item)
        if person and person["account_id"] in self.accounts:
            return self.accounts[person["account_id"]]
        if item.phone:
            fits = [a for a in self.accounts.values() if same_number(a["phone"], item.phone)]
        elif item.email:
            fits = [a for a in self.accounts.values() if (a["email"] or "").lower() == item.email.lower()]
        else:
            return None
        return fits[0] if len(fits) == 1 else None


def _named(name: Any, crew: Sequence[Crewmate]) -> Crewmate | None:
    """The one person of this Crew with this name, written as the record has it. None for nobody, and for two."""
    key = company.name_key(str(name or ""))
    fits = [p for p in crew if key and company.name_key(p.name) == key]
    return fits[0] if len(fits) == 1 else None


class OneInbox:
    """Who confirmed which owner, in ``one_inbox.db`` in the company's folder."""

    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / "one_inbox.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with self._lock, contextlib.closing(sqlite3.connect(self.path, timeout=20)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def owners(self) -> dict[str, dict[str, Any]]:
        with self._db() as db:
            return {r["key"]: dict(r) for r in db.execute("SELECT * FROM confirmed WHERE undone_at IS NULL")}

    def example(self, sender: str) -> dict[str, Any] | None:
        if not sender:
            return None
        with self._db() as db:
            row = db.execute("SELECT * FROM confirmed WHERE sender = ? AND undone_at IS NULL ORDER BY id DESC LIMIT 1", (sender,)).fetchone()
        return dict(row) if row else None

    def examples(self) -> list[dict[str, Any]]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, key, person_name, suggested, rule, changed, by_name, at FROM confirmed WHERE undone_at IS NULL ORDER BY id DESC LIMIT 200")]

    # -- the suggestion

    def suggest(self, item: Item, crew: Sequence[Crewmate], records: Records) -> dict[str, Any]:
        """The owner the rules lead to, the rule line, and the record. Or "Needs an owner" and why."""
        missed: list[str] = []
        seen = self.example(item.sender)
        if seen:
            mate = next((p for p in crew if p.id == seen["person_id"]), None)
            if mate:
                day = str(seen["at"])[:10]
                return _offer(mate, "example", f"{seen['by_name']} gave a message from this sender to {mate.name} on {day}.")
            missed.append(f"{seen['person_name']} had this sender before and is not in this Crew any more.")
        customer = records.customer(item)
        if customer:
            mate = _named(customer["owner"], crew)
            if mate:
                return _offer(mate, "customer", f"Customer {customer['id']} {customer['name']}: owner {customer['owner']}.")
            missed.append(_why_not(f"Customer {customer['id']} {customer['name']}", customer["owner"]))
            deals = records.deals.get(customer["id"], [])
            if len(deals) == 1:
                mate = _named(deals[0]["owner"], crew)
                if mate:
                    return _offer(mate, "deal", f"Deal {deals[0]['id']} {deals[0]['title']}: owner {deals[0]['owner']}.")
                missed.append(_why_not(f"Deal {deals[0]['id']} {deals[0]['title']}", deals[0]["owner"]))
        contact = records.contact(item)
        if contact:
            mate = _named(contact["owner"], crew)
            if mate:
                return _offer(mate, "contact", f"Contact {contact['id']} {contact['name']}: owner {contact['owner']}.")
            missed.append(_why_not(f"Contact {contact['id']} {contact['name']}", contact["owner"]))
        if not customer and not contact:
            missed.append("No customer or contact on record has this sender's address or number.")
        return {"state": "none", "label": NEEDS_OWNER, "person": None, "rule": "", "rule_line": "", "record": "", "why": " ".join(missed)}

    # -- a person decides

    def confirm(self, item: Item, mate: Crewmate, suggestion: Mapping[str, Any], by: Crewmate, due_on: str, customer: Mapping[str, Any] | None) -> dict[str, Any]:
        """Make the task, then write who confirmed. A second Confirm of the same item is refused while the first stands."""
        if self.owners().get(item.key):
            raise InboxError("This one has an owner already. Undo that first to give it to somebody else.", 409)
        task = company.live.create("tasks", _task(item, mate, due_on, customer), by.name)
        offered = suggestion.get("person") or {}
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO confirmed (key, sender, person_id, person_name, suggested, rule, changed, task_id, by_id, by_name, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (item.key, item.sender, mate.id, mate.name, str(offered.get("name") or ""), str(suggestion.get("rule") or ""), int(offered.get("id") != mate.id), task["id"], by.id, by.name, _now()),
                )
        except sqlite3.IntegrityError:  # pressed twice at once: the second task goes again
            company.live.delete("tasks", task["id"], by.name)
            raise InboxError("This one has an owner already. Undo that first to give it to somebody else.", 409) from None
        return task

    def undo(self, key: str, by: Crewmate) -> dict[str, Any]:
        row = self.owners().get(key)
        if row is None:
            raise InboxError("Nothing was confirmed for this one, so there is nothing to undo.", 404)
        try:
            company.live.delete("tasks", row["task_id"], by.name)
        except company.CompanyError as exc:
            if exc.code != 404:
                raise InboxError(str(exc), exc.code) from None
        with self._db() as db:
            db.execute("UPDATE confirmed SET undone_at = ?, undone_by = ? WHERE id = ?", (_now(), by.name, row["id"]))
        return {"ok": True, "task_id": row["task_id"]}


def _offer(mate: Crewmate, rule: str, record: str) -> dict[str, Any]:
    return {"state": "suggested", "label": mate.name, "person": {"id": mate.id, "name": mate.name}, "rule": rule, "rule_line": RULES[rule], "record": record, "why": ""}


def _why_not(what: str, owner: Any) -> str:
    if not str(owner or "").strip():
        return f"{what} has no owner."
    return f"{what} names {str(owner).strip()} as owner, who is not one person in this Crew."


def _task(item: Item, mate: Crewmate, due_on: str, customer: Mapping[str, Any] | None) -> dict[str, Any]:
    """No word of what a mail or a WhatsApp message said: everybody who opens Tasks sees a task."""
    whom = f" from customer {customer['name']}" if customer else ""
    title = {"mail": f"Answer a mail{whom}", "whatsapp": f"Answer a WhatsApp chat{whom}", "imported": f"Look at an imported WhatsApp chat{whom}"}.get(item.source)
    if title is None:
        title = f"From the chat: {item.about}"[:300]
    fields: dict[str, Any] = {"title": title, "owner": mate.name, "detail": "Open the inbox to read it.", "source": f"one-inbox {item.key}"[:300]}
    if customer:
        fields["account_id"] = customer["id"]
    if due_on:
        fields["due_on"] = due_on
    return fields
