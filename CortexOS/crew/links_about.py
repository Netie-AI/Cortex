"""What the small card and the page of a thing say about it: the three facts that matter first, its words, and what can be done.

Only ``about`` is for others. It asks ``links.resolve`` first, so what a person may not see is never read here. What can be done
is named, not done: each name is a form or a route that the page has already (``ui/co-links.js``), with the guards it has.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote

from CortexOS.crew import (
    apps,
    bots,
    calendar_store,
    company,
    connections,
    day,
    docs_store,
    film,
    flow_make,
    gather_services,
    links,
    links_text,
    machines,
    mail,
    meetings,
    netie_work,
    outputs,
    past_work,
    questions,
    secret_mask,
    signin,
    skills_store,
    stock,
    tables_store,
    trail,
    web_store,
)
from CortexOS.crew.links import _fact, _many, nice
from CortexOS.crew.netie_brain import Person

log = logging.getLogger(__name__)
Facts = list[dict[str, Any] | None]
#: (facts with the three that matter first, the words of the thing, what can be done, more for the page)
Told = tuple[Facts, str, tuple[str, ...], dict[str, Any]]


def _record(kind: str, rid: str) -> dict[str, Any]:
    return company.default_store().get(kind, rid)


def _belongs(r: Mapping[str, Any]) -> Facts:
    return [_fact("Customer", "", ref=f"accounts/{r['account_id']}") if r.get("account_id") else None, _fact("Deal", "", ref=f"deals/{r['deal_id']}") if r.get("deal_id") else None, _fact("Project", "", ref=f"projects/{r['project_id']}") if r.get("project_id") else None]


def _account(rid: str, _me: Person) -> Told:
    r, store = _record("accounts", rid), company.default_store()
    deals = store._all("SELECT stage, next_on FROM deals WHERE account_id = ? AND deleted_at IS NULL AND stage IN ('lead', 'talking', 'quoted')", (rid,))
    tasks = store._all("SELECT due_on FROM tasks WHERE account_id = ? AND deleted_at IS NULL AND status != 'done'", (rid,))
    late = sum(1 for t in tasks if t["due_on"] and t["due_on"] < day.today().isoformat())
    return [
        _fact("Open deals", _many(len(deals), "deal") if deals else "none"), _fact("To do", (_many(len(tasks), "task") + (f", {late} late" if late else "")) if tasks else "nothing", tone="late" if late else ""), _fact("Phone", r["phone"]) or _fact("Email", r["email"]),
        _fact("Email", r["email"]) if r["phone"] else None, _fact("Address", r["address"]), _fact("Looked after by", "", who=r["owner"]) if r["owner"] else None,
    ], r["about"] or "", ("new_task", "new_deal", "ask"), {}  # fmt: skip


def _person(rid: str, _me: Person) -> Told:
    r = _record("people", rid)
    return [*_belongs(r)[:1], _fact("Role", r["role"]), _fact("Phone", r["phone"]), _fact("Email", r["email"])], r["about"] or "", ("ask",), {}


def _deal(rid: str, _me: Person) -> Told:
    r = _record("deals", rid)
    step = r["next_step"] or ""
    return [
        _fact("Worth", "", money=[r["amount"], r["currency"] or ""]) if r["amount"] else _fact("Worth", "no amount yet"), _fact("Next step", (step + (f", {nice(links._day(r['next_on']))}" if r["next_on"] else "")) if step else "none yet", tone="" if step else "wait"),
        *_belongs(r)[:1], _fact("Looked after by", "", who=r["owner"]) if r["owner"] else None, _fact("From", r["source"]),
    ], r["about"] or "", ("next_step", "edit_deal", "ask"), {}  # fmt: skip


def _task(rid: str, _me: Person) -> Told:
    r = _record("tasks", rid)
    due = links._day(r["due_on"])
    late = bool(due and due < day.today() and r["status"] != "done")
    whose = _belongs(r)
    return [
        _fact("Due", nice(due) if due else "no date", tone="late" if late else ""), _fact("Who", "", who=r["owner"]) if r["owner"] else _fact("Who", "nobody yet"), next(filter(None, whose), None), *list(filter(None, whose))[1:],
        *(_fact("Waits for", "", ref=f"tasks/{t}") for t in r.get("blocked_by") or ()), _fact("Number", rid), _fact("From", r["source"]),
    ], r["detail"] or "", ("undone" if r["status"] == "done" else "done", "due", "edit_task", "ask"), {}  # fmt: skip


def _project(rid: str, _me: Person) -> Told:
    r = _record("projects", rid)
    tasks = company.default_store()._all("SELECT status FROM tasks WHERE project_id = ? AND deleted_at IS NULL", (rid,))
    done = sum(1 for t in tasks if t["status"] == "done")
    return [_fact("Tasks", f"{done} of {len(tasks)} done" if tasks else "none yet"), _fact("Must be done", nice(links._day(r["due_on"]))), *_belongs(r)[:1], _fact("Looked after by", "", who=r["owner"]) if r["owner"] else None], r["about"] or "", ("ask",), {}


def _note(rid: str, _me: Person) -> Told:
    r = _record("notes", rid)
    return [*_belongs(r), _fact("Written by", "", who=r["created_by"]), _fact("On", links._at(r["created_at"]))], r["text"], ("ask",), {}


def _doc(rid: str, _me: Person) -> Told:
    d = docs_store.current().get(rid)
    waits = len(d["suggestions"])
    words = " ".join(docs_store.docs_text.text_of(b).replace("\n", " ") for b in d["blocks"][:12] if b["k"] not in {"hr", "table", "code"})
    return [_fact("Changed", links._at(d["changed_at"])), _fact("By", "", who=d["changed_by"]), _fact("To look at", _many(waits, "suggestion"), tone="wait") if waits else _fact("Starts with", words)], "", ("ask",), {}


def _table(rid: str, _me: Person) -> Told:
    t = next(t for t in tables_store.current().listing() if t["id"] == rid)
    return [_fact("Rows", f"{t['rows']:,}"), _fact("Changed", links._at(t["changed_at"])), _fact("By", "", who=t["changed_by"]), _fact("Note", t["note"])], "", ("ask",), {}


def _row(rid: str, _me: Person) -> Told:
    store = tables_store.current()
    table, _, row = rid.partition(".")
    facts: Facts = []
    with store.lock:
        shown = store.sheets.shown(table, row)["c"]
        for c in [c for c in store.columns(table) if c["type"] not in {"file", "long"}][1:9]:
            raw = shown.get(c["id"])
            words = next((str(raw[k]) for k in ("n", "d", "t") if k in raw), "") if isinstance(raw, dict) else store.sheets.words(c, raw) if raw is not None else ""
            facts.append(_fact(c["name"], words))
    return [*[f for f in facts if f], _fact("Table", "", ref=f"tables/{table}")], "", ("ask",), {}


def _letter(rid: str, _me: Person) -> Told:
    here = mail.current()
    t = here._thread(rid)
    return [_fact("From", t["who"]), _fact("Last", links._at(t["last_at"])), _fact("Customer", "", ref=f"accounts/{t['account']}") if t["account"] else _fact("Letters", str(t["count"]))], "", ("ask",), {"outside": t["preview"]}


def _draft(rid: str, _me: Person) -> Told:
    d = mail.current()._draft(rid)
    to = ", ".join(n or a for n, a in json.loads(d["to_people"]))
    return [_fact("To", to or "nobody yet"), _fact("Written by", "", who=d["by_whom"]), _fact("On", links._at(d["at"]))], d["body"], (), {}


def _event(rid: str, me: Person) -> Told:
    e = calendar_store.current().get(rid, me.id)
    about = e.get("about") or ""
    people = ", ".join(p["name"] for p in e.get("who") or [])
    when = nice(links._day(e["start"])) + ("" if e["all_day"] else f", {str(e['start'])[11:16]} to {str(e['end'])[11:16]}")
    return [_fact("When", when), _fact("Where", e.get("place")), _fact("About", "", ref=about) if about else _fact("With", people), _fact("With", people) if about else None], e.get("note") or "", ("ask",), {}


def _item(rid: str, _me: Person) -> Told:
    now = stock.current().read()
    it, runs, there, wanted = now.items[rid], now.runs[rid], now.on_hand.get(rid, 0), now.waiting.get(rid, 0)
    ends = f"about {nice(runs.on)}" if runs.on else runs.why or "not enough to say"
    needs = [n for n in now.needs if n.item == rid]
    orders = list(dict.fromkeys(n.order for n in needs))
    return [
        _fact("There now", stock.many(there, it["unit"]) if there else "none left", tone="" if there else "late"), _fact("Runs out", ends), _fact("Waited for", stock.many(wanted, it["unit"])) if wanted else None,
        _fact("Still to come", stock.many(now.coming.get(rid, 0), it["unit"])) if now.coming.get(rid) else None, *(_fact("For", "", ref=f"orders/{o}") for o in orders[:6]), _fact("Supplier", it["supplier"]), _fact("Code", it["code"]),
    ], "", ("see_moves", "ask"), {}  # fmt: skip


def _place(rid: str, _me: Person) -> Told:
    now = stock.current().read()
    lots = [(i, q) for p, _lot, i, q in now.held if p == rid and q]
    return [_fact(stock.many(q, now.items[i]["unit"]), "", ref=f"items/{i}") for i, q in lots[:8]], "", (), {}


def _machine(rid: str, _me: Person) -> Told:
    c = machines.current().card_for_link(rid)
    assert c is not None  # resolve just found it
    return [_fact("Made up" if c["made_up"] else "Now", line) if n == 0 else _fact("", line) for n, line in enumerate(c["lines"])], "", ("ask",), {}


def _order(rid: str, _me: Person) -> Told:
    now = stock.current().read()
    row = stock.current().one("SELECT * FROM orders WHERE id = ?", (rid,))
    o = now.orders.get(rid)
    lines = o["lines"] if o else []
    full = sum(1 for x in lines if not x["left"])
    assert row is not None  # resolve just found it
    return [
        _fact("For" if row["way"] == "out" else "From", row["party"], ref=f"accounts/{row['account']}" if row["account"] else ""), _fact("Due", nice(links._day(row["due"]))), _fact("Lines", f"{full} of {len(lines)} done" if lines else "all done"),
        _fact("Deal", "", ref=f"deals/{row['deal']}") if row["deal"] else None, *(_fact(stock.many(x["left"], now.items[x["item"]]["unit"]) if x["left"] else "Done", "", ref=f"items/{x['item']}") for x in lines[:12] if x["item"] in now.items),
    ], row["note"], ("ask",), {}  # fmt: skip


def _flow(rid: str, me: Person) -> Told:
    store = flow_make.current()
    with store.db() as db:
        row = store._flow(db, rid, me)
        body = store._body(db, rid, row["version"])
        run = db.execute("SELECT state, at FROM runs WHERE flow_id = ? AND owner IN ('', ?) ORDER BY at DESC, rowid DESC LIMIT 1", (rid, me.id)).fetchone()
    return [_fact("Steps", _many(len(body["steps"]), "step")), _fact("When", netie_work.when_words(body)), _fact("Last run", links._at(run["at"]) if run else "not yet"), _fact("Made by", "", who=row["made_by"])], row["say"], (), {}


def _job(rid: str, _me: Person) -> Told:
    v = trail.current().get(rid) or {}
    now = v.get("now")
    done = sum(1 for s in v.get("steps", ()) if s["state"] == trail.DONE)
    return [_fact("Now", now["title"] if now else ""), _fact("Steps", f"{done} of {len(v.get('steps', ()))} done"), _fact("Asked by", "", who=v.get("who") or "person"), _fact("Started", links._at(v.get("made_at")))], "", (), {}


def _online(rid: str, me: Person) -> Told:
    v = web_store.current().job(rid.partition(".")[0], me.id)
    return [_fact("What", "A list from websites" if v["kind"] == "collect" else "Research"), _fact("Asked by", "", who=v["who"]), _fact("Started", links._at(v["made_at"]))], "", (), {}


def _app(rid: str, me: Person) -> Told:
    r = apps.current().row(rid, me)
    return [_fact("Open to", "everybody here" if r["audience"] == apps.COMPANY else "only you"), _fact("Shipped", f"version {r['live']}" if r["live"] is not None else "not yet"), _fact("Changed", links._at(r["changed_at"])), _fact("Made by", "", who=r["owner_name"])], "", ("ask",), {}


def _film(rid: str, me: Person) -> Told:
    f = film.current().row(rid, me.id)
    seconds = f["run"].get("seconds")
    return [_fact("Length", f"{int(seconds)} seconds" if seconds else ""), _fact("Pictures", str(len(f["body"]["scenes"]))), _fact("Made by", "", who=f["who"]), _fact("Changed", links._at(f["changed_at"]))], "", (), {}


def _file(rid: str, _me: Person) -> Told:
    where, _, fid = rid.partition("-")
    if where == "made":
        f = outputs.current().file(fid)
        who, at, size = f["who"], f["created_at"], f["size"]
    elif where == "own":
        with docs_store.current().db() as db:
            f = db.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
        who, at, size = f["who"], f["at"], f["size"]
    else:
        with links._gathered()._db() as db:
            f = db.execute("SELECT created, LENGTH(raw) AS size FROM sources WHERE id = ?", (fid,)).fetchone()
        who, at, size = "person", f["created"], f["size"]
    room = f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{max(1, round(size / 1024))} KB"
    return [_fact("Made by" if where == "made" else "Brought in by", "", who=who), _fact("On", links._at(at)), _fact("Size", room)], "", ("download",) if where != "set" else (), {}


def _figure(rid: str, _me: Person) -> Told:
    tile, head = (links.headlines() or {}).get(rid, ({}, None))
    as_of = (head or {}).get("when") or nice(links._day((head or {}).get("as_of")))
    return [_fact("Now", (head or {}).get("text")), _fact("Of", as_of), _fact("Counts", tile.get("question"))], "", ("ask",), {}


def _helper(rid: str, _me: Person) -> Told:
    assert links._crew is not None
    b = next((b for b in bots.BotStore(links._crew.store).bots() if b["id"] == rid), None) or {"job": "", "last_at": "", "routines": 0}
    return [_fact("Work", b["job"]), _fact("Now", "working" if links._busy(rid) else "free"), _fact("Last", links._at(b["last_at"])), _fact("Comes back", _many(b["routines"], "time") if b["routines"] else "")], "", (), {"helper": rid}


def _chat(rid: str, _me: Person) -> Told:
    return [], "", (), {}


def _skill(rid: str, me: Person) -> Told:
    s = skills_store.current().get(rid, me.id)
    return [_fact("For", s["parts"]["what"]), _fact("Changed", links._at(s["changed_at"])), _fact("By", "", who=s["changed_by"])], "", (), {}


def _past(rid: str, me: Person) -> Told:
    book = past_work.current()
    with book.view() as db:
        d = book.shown(book._doc(db, rid, me.id), me.id)
    return [_fact("Folder", d["folder"] or "none"), _fact("From", nice(links._day(d["at"]))), _fact("Brought in by", d["from"] or "you")], "", (), {}


def _question(rid: str, _me: Person) -> Told:
    assert links._crew is not None
    q = questions.store_for(links._crew.settings.data_dir).get(rid)
    said = ", ".join(o["label"] for o in q["options"])
    return [_fact("Asked by", "", who=f"helper:{q['who']}"), _fact("Asked", links._at(q["asked_at"])), _fact("Choices", said)], "", (), {}


def _meeting(rid: str, me: Person) -> Told:
    m = meetings.current().get(rid, me.id)
    return [_fact("Day", nice(links._day(m["day"]))), _fact("By", m["owner_name"])], (m["minutes"] or {}).get("summary", ""), (), {}


# -- a place in code -------------------------------------------------------------------------------------------

MAX_LINES, KEEP_S, MOST_KEPT = 60, 300, 100
_code_lock = threading.Lock()
_code_kept: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
NO_CONNECTION = "GitHub is not connected here, so the lines are not shown. The link opens them there."
NO_READ = "The key that is kept for GitHub cannot read this. It needs read-only access to Contents."


def _github(owner: str) -> tuple[Any, str] | None:
    """The kept connection for this owner: the store and the name of its key. The key itself is taken out for one reading only."""
    store = links._gathered()
    if store is None or store.vault is None:
        return None
    with store._db() as db:
        rows = db.execute("SELECT id, fields FROM services WHERE service = 'github' ORDER BY rowid DESC").fetchall()
    return next(((store, r["id"]) for r in rows if str(json.loads(r["fields"]).get("owner", "")).casefold() == owner.casefold()), None)


def _lines(rid: str, opener: Callable[..., Any] = connections._open) -> dict[str, Any]:
    at = links_text.code_of("code/" + rid)
    if at is None:
        return {"note": NO_READ}
    kept = _github(str(at["owner"]))
    if kept is None:
        return {"note": NO_CONNECTION}
    store, service = kept
    first, last = int(at["from"]) or 1, int(at["to"]) or MAX_LINES
    place = (service, f"{at['owner']}/{at['repo']}/{at['path']}", str(at["at"]))
    with _code_lock:
        had = _code_kept.get(place)
    if had and time.monotonic() - had[0] < (KEEP_S if "text" in had[1] else 20):
        got = had[1]
    else:
        got = _ask(store, service, at, opener)
        with _code_lock:
            _code_kept[place] = (time.monotonic(), got)
            while len(_code_kept) > MOST_KEPT:
                _code_kept.pop(next(iter(_code_kept)))
    if "text" not in got:
        return got
    lines = got["text"].split("\n")
    if first > len(lines):
        return {"note": f"This file has {_many(len(lines), 'line')} now, so line {first} is not there."}
    some = lines[first - 1 : min(last, first + MAX_LINES - 1)]
    return {"first": first, "lines": [secret_mask.mask(x[:400]).text for x in some], "left": max(0, min(last, len(lines)) - first + 1 - len(some)) if at["from"] else 0}


def _ask(store: Any, service: str, at: Mapping[str, Any], opener: Callable[..., Any]) -> dict[str, Any]:
    try:
        key = store.vault.get(gather_services._vault_name(service))
    except Exception as exc:  # noqa: BLE001 - whatever the vault does, the link stays a link
        log.warning("links: the vault did not answer (%s)", type(exc).__name__)
        key = None
    if not key or not re.fullmatch(r"[\x21-\x7e]{8,500}", key):
        return {"note": "The key for GitHub cannot be reached now, so the lines are not shown."}
    known = connections.SERVICES["github"]
    url = f"https://{known.host}/repos/{at['owner']}/{at['repo']}/contents/{quote(str(at['path']), safe='/')}" + (f"?ref={quote(str(at['at']), safe='')}" if at["at"] not in {"", "HEAD"} else "")
    try:
        _, got = connections._ask(known, "code", url, {"Authorization": f"Bearer {key}", "Accept": "application/vnd.github+json", "User-Agent": "company-data-reader"}, opener)
    except connections.ConnectionProblem as exc:
        return {"note": NO_READ if exc.code in {403, 404} else str(exc)}
    if not isinstance(got, Mapping) or got.get("encoding") != "base64" or not isinstance(got.get("content"), str):
        return {"note": "This is not a file of text that can be shown here."}
    try:
        raw = base64.b64decode(got["content"])
        return {"text": raw.decode("utf-8")} if b"\0" not in raw else {"note": "This is not a file of text that can be shown here."}
    except (ValueError, UnicodeDecodeError):
        return {"note": "This is not a file of text that can be shown here."}


def _code(rid: str, me: Person) -> Told:
    at = links_text.code_of("code/" + rid) or {}
    more = _lines(rid) if me.role != signin.VIEWER else {"note": NO_CONNECTION}
    where = "the newest" if at.get("at") in {"", "HEAD"} else str(at.get("at"))
    return [_fact("Repository", f"{at.get('owner')}/{at.get('repo')}"), _fact("File", at.get("path")), _fact("Branch", where)], "", ("away",), {"code": more}


_ABOUT: dict[str, Callable[[str, Person], Told]] = {
    "accounts": _account, "people": _person, "deals": _deal, "tasks": _task, "projects": _project, "notes": _note, "docs": _doc, "tables": _table, "rows": _row, "mail": _letter, "drafts": _draft, "events": _event,
    "items": _item, "places": _place, "orders": _order, "machines": _machine, "flows": _flow, "jobs": _job, "web": _online, "apps": _app, "films": _film, "files": _file, "figures": _figure, "helpers": _helper, "chats": _chat, "skills": _skill,
    "past": _past, "questions": _question, "meetings": _meeting, "code": _code,
}  # fmt: skip
#: These change something. Somebody who only reads is not offered them.
_WRITES = frozenset({"new_task", "new_deal", "next_step", "edit_deal", "edit_task", "done", "undone", "due"})


def about(ref: str, person: Person) -> dict[str, Any]:
    """The face, the facts, the words and what can be done. For what a person may not see, only that."""
    face = links.resolve([ref], person)[ref]
    if face.get("hidden") or face.get("lost"):
        return dict(face)
    kind, rid = links_text.split(ref)
    if face.get("gone"):
        return {**face, "facts": [], "acts": [], "text": "", "faces": {}}
    try:
        facts, text, acts, more = _ABOUT[kind](rid, person)
    except (*links._BROKEN, StopIteration, AssertionError):
        log.exception("links: more about a %s could not be read", kind)
        facts, text, acts, more = [], "", (), {}
    told = [f for f in facts if f and (f["text"] or f.get("ref") or f.get("who") or f.get("money"))]
    faces = links.resolve([f["ref"] for f in told if f.get("ref")], person)
    told = [f for f in told if not f.get("ref") or not faces[f["ref"]].get("hidden") or f["text"]]
    out = {**face, "facts": told, "text": str(text or "")[:4000], "acts": [a for a in acts if person.role != signin.VIEWER or a not in _WRITES], "faces": faces, **{k: v for k, v in more.items() if v}}
    if "outside" in out:
        out["outside"] = links._one(out["outside"], 300)
    return out
