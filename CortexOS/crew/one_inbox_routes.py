"""HTTP routes for the one inbox, prefix ``/crew/one-inbox``. Customer mode only, and only with ``CREW_CHANNELS=1``.

``inbox.py`` is the operator's desk and has nothing to do with this.

Who sees what is decided by the same rule that guards each part: an item of Mail or WhatsApp is in the list only for who
may open Mail or WhatsApp (``signin.may``), and the chat lines are those of the room of everyone, never a private thread.
Confirm and Undo want the hand of a person on this app's own page (``mail_routes.hand``): no helper, no other site.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from CortexOS.crew import bots, companies, company, mail, signin, whatsapp_in, whatsapp_routes
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.one_inbox import RULES, SOURCES, Crewmate, InboxError, Item, OneInbox, Records

if TYPE_CHECKING:
    from fastapi import FastAPI

    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
MOST = 150
NO_SIGNIN = "Sign-in is off in this copy, so there is nobody to give a message to. Turn sign-in on, then try again."


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except InboxError as exc:
        raise HTTPException(exc.code, str(exc)) from None
    except company.CompanyError as exc:
        raise HTTPException(exc.code, str(exc)) from None


def _person() -> Any:
    from CortexOS.crew.netie_routes import person

    return person()


def _crew(data_dir: Path) -> list[Crewmate]:
    """Every person who can sign in here. Only one of them can own a message."""
    from CortexOS.crew.netie_routes import people

    return [Crewmate(str(p["id"]), str(p["name"])) for p in people(data_dir)]


def _may(role: str, path: str) -> bool:
    return not signin.enabled() or signin.may(role, "GET", path)


def _mail_items() -> tuple[list[Item], str]:
    try:
        here = mail.current()
        listed = here.listed(done=False, limit=MOST)["items"]
    except mail.MailError as exc:
        return [], str(exc)
    out = []
    for r in listed:
        got = here.store.row("SELECT from_addr FROM messages WHERE thread_id = ? AND mine = 0 ORDER BY at DESC LIMIT 1", (r["id"],))
        address = str(got["from_addr"]).lower() if got else ""
        if not address:
            continue  # only what we sent: nobody waits for an answer
        out.append(Item(f"mail:{r['id']}", "mail", str(r["who"] or address), str(r["subject"] or "(no subject)"), str(r["last_at"]), "mail:" + address,
                        link=f"#/mail/{r['id']}", customer_id=str(r["customer_id"] or ""), email=address))
    return out, ""


def _whatsapp_items() -> tuple[list[Item], str]:
    try:
        chats = whatsapp_in.current().chats()
    except whatsapp_in.WhatsAppError as exc:
        return [], str(exc)
    out = []
    for c in chats:
        imported = c["source"] == "imported"
        number = "" if imported else str(c["chat"])
        if imported and len(whatsapp_in.digits(c["name"])) >= 7 and len(whatsapp_in.digits(c["name"])) >= len(c["name"].replace(" ", "")) - 4:
            number = whatsapp_in.digits(c["name"])  # an unsaved contact is exported under the number
        more = {"count": c["count"]}
        if imported and c.get("imported"):
            more["imported"] = c["imported"]
        out.append(Item(f"whatsapp:{c['chat']}", "imported" if imported else "whatsapp", str(c["name"]), " ".join(str(c["last"]).split())[:300], str(c["last_at"]),
                        ("wa:" + number) if number else "wa:" + str(c["chat"]), link=f"#/inbox/whatsapp/{c['chat']}", phone=number, more=more))
    return out, ""


def _chat_items(crew: CrewApp) -> list[Item]:
    """What people wrote to each other in the room of everyone. A private thread is nobody else's, so it is not here."""
    from CortexOS.crew.netie_brain import COMPANY_ROOM
    from CortexOS.crew.netie_routes import aside

    out = []
    for room in bots.BotStore(crew.store).rooms(COMPANY_ROOM):
        lines = [m for m in crew.store.list_messages(str(room["id"]), limit=5000) if aside(m)]
        for m in lines[-MOST:]:
            meta = m.get("meta") or {}
            text = str(m["content"] or "").strip()
            out.append(Item(f"chat:{m['id']}", "chat", str(meta.get("by_name") or "Someone"), text.splitlines()[0][:300] if text else "", str(m["created_at"]),
                            "chat:" + str(meta.get("by") or ""), link="#/messages/netie"))
    return out


def build_one_inbox_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/one-inbox", dependencies=[Depends(customer_gate), Depends(whatsapp_routes._switched_on)])
    data_dir = crew.settings.data_dir

    def store() -> OneInbox:
        return OneInbox(companies.folder(data_dir, companies.current()))

    def gather(role: str) -> tuple[list[Item], list[str], list[str]]:
        items: list[Item] = []
        notes, hidden = [], []
        for name, path, read in (("mail", "/crew/mail/state", _mail_items), ("whatsapp", "/crew/whatsapp/chats", _whatsapp_items)):
            if not _may(role, path):
                hidden.append(SOURCES[name])
                continue
            got, problem = read()
            items += got
            if problem:
                notes.append(f"{SOURCES[name]}: {problem}")
        items += _chat_items(crew)
        items.sort(key=lambda i: i.at, reverse=True)
        return items, notes, hidden

    def view(item: Item, owners: dict[str, dict[str, Any]], mates: list[Crewmate], records: Records, here: OneInbox) -> dict[str, Any]:
        customer = records.customer(item)
        deals = records.deals.get(customer["id"], []) if customer else []
        deal = deals[0] if len(deals) == 1 else None
        out: dict[str, Any] = {
            "key": item.key, "source": item.source, "source_label": SOURCES[item.source], "who": item.who, "about": item.about, "at": item.at, "link": item.link,
            "customer": {"id": customer["id"], "name": customer["name"]} if customer else None,
            "deal": {"id": deal["id"], "title": deal["title"]} if deal else None, "open_deals": len(deals),
            "deadline": {"on": deal["next_on"], "from": f"Next step of deal {deal['id']}"} if deal and deal["next_on"] else None,
            **item.more,
        }
        mine = owners.get(item.key)
        if mine:
            out["owner"] = {"name": mine["person_name"], "person_id": mine["person_id"], "task_id": mine["task_id"], "by": mine["by_name"], "at": mine["at"], "changed": bool(mine["changed"])}
        out["suggestion"] = here.suggest(item, mates, records)
        return out

    @router.get("/on")
    def switched_on() -> dict[str, bool]:
        """For the menu: whether to show Inbox. Off, the router answers 404 before this."""
        return {"on": True}

    @router.get("")
    def listed() -> dict[str, Any]:
        with _plain():
            who = _person()
            items, notes, hidden = gather(str(getattr(who, "role", "")))
            here, mates = store(), _crew(data_dir)
            records, owners = Records(company.live), here.owners()
            return {
                "items": [view(i, owners, mates, records, here) for i in items], "people": [{"id": p.id, "name": p.name} for p in mates],
                "notes": notes, "hidden": hidden, "signin": signin.enabled(), "rules": [{"id": k, "line": v} for k, v in RULES.items()], "sends": False,
            }

    def find(key: str, role: str) -> Item:
        items, _, _ = gather(role)
        found = next((i for i in items if i.key == key), None)
        if found is None:
            raise HTTPException(404, "That message is not in your inbox any more. Reload the list.")
        return found

    @router.post("/confirm")
    def confirm(request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        from CortexOS.crew.mail_routes import hand

        by = hand(request)  # a person's press on this page, never a helper's or another site's
        if not signin.enabled():
            raise HTTPException(409, NO_SIGNIN)
        with _plain():
            who = _person()
            item = find(str(body.get("key") or "")[:300], str(getattr(who, "role", "")))
            mates = _crew(data_dir)
            mate = next((p for p in mates if p.id == str(body.get("person_id") or "")), None)
            if mate is None:
                raise HTTPException(422, "Choose a person who can sign in to this Crew.")
            here, records = store(), Records(company.live)
            suggestion = here.suggest(item, mates, records)
            due = str(body.get("due_on") or "").strip()
            task = here.confirm(item, mate, suggestion, Crewmate(by.id, by.name), due, records.customer(item))
            return {"ok": True, "task": {"id": task["id"], "title": task["title"], "owner": task["owner"], "due_on": task.get("due_on")}, "owner": mate.name}

    @router.post("/undo")
    def undo(request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        from CortexOS.crew.mail_routes import hand_to_stop

        by = hand_to_stop(request)
        with _plain():
            return store().undo(str(body.get("key") or "")[:300], Crewmate(by.id, by.name))

    return router


def mount(whole: FastAPI | APIRouter, crew: CrewApp) -> None:
    """The one line in ``company_app.py``: WhatsApp in and the one inbox."""
    whole.include_router(whatsapp_routes.build_whatsapp_router(crew))
    whole.include_router(build_one_inbox_router(crew))
