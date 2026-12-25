"""How each kind of thing is shown on the page that checks: one function for each, all in the same shape (``check.made``).

A function reads the part the thing belongs to, with that part's own rights, and says the calls that part has for a yes and a
no. ``will`` is what happens on a yes, word for word, and it is worked out from what is stored, never from what a helper wrote.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from CortexOS.crew import (
    apps,
    calendar_store,
    campaign,
    check_job,
    companies,
    company,
    computers,
    day,
    docs_store,
    docs_text,
    flow_make,
    netie_loop,
    netie_work,
    pointer_hands,
    questions,
    signin,
    skills_store,
    stock,
    tables_store,
    team_room,
    trail,
    web_find,
    web_store,
)
from CortexOS.crew import film as film_mod
from CortexOS.crew import mail as mail_mod
from CortexOS.crew import when as when_mod
from CortexOS.crew.check import (
    KINDS,
    At,
    Kind,
    Over,
    Seen,
    call,
    clock,
    ended,
    from_job,
    made,
    name,
    some,
)
from CortexOS.crew.check_proof import (
    behind_table,
    figure,
    may_read,
    name_of,
    place,
    space_of,
    tile,
)
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import BrainError
from CortexOS.crew.outputs_figures import OutputError
from CortexOS.crew.plan_book import PlanBook

log = logging.getLogger(__name__)

BIG = 60_000
OUTSIDE = "It goes outside, so each one is looked at by itself."
CHOICE = "It asks you to choose."


def rows(title: str, columns: Sequence[str], found: Sequence[Sequence[Any]], total: int | None = None, note: str = "") -> dict[str, Any]:
    return {"form": "rows", "title": title, "columns": list(columns), "rows": [["" if v is None else str(v) for v in r] for r in found], "total": len(found) if total is None else total, "note": note}


def fields(title: str, pairs: Sequence[tuple[str, Any, str]] | Sequence[Sequence[Any]], note: str = "") -> dict[str, Any]:
    return {"form": "fields", "title": title, "fields": [{"name": str(p[0]), "text": str(p[1]), "note": str(p[2]) if len(p) > 2 else ""} for p in pairs if p[1] not in (None, "")], "note": note}


def text(words: Any, title: str = "", *, md: bool = False) -> dict[str, Any]:
    said = str(words or "")
    return {"form": "text", "title": title, "text": said[:BIG], "md": md, "cut": len(said) > BIG}


def press(words: str, will: Sequence[str], to: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"text": words, "will": [w for w in will if w], "call": to, **more}


# -- a helper asks -----------------------------------------------------------------------------


def _may_room(at: At, space_id: str) -> str:
    """The name of a chat this person may see. A chat that was put away, or somebody else's thread, is not there."""
    from CortexOS.crew.netie_routes import may_know

    space = at.crew.store.get_space(space_id)
    if not space or space["archived"] or not may_know(at.crew.store, space_id) or not companies.is_open(at.crew.store, space_id):
        raise Over
    return str(space["title"])


def _job_of(go: str, title: str) -> list[dict[str, str]]:
    """What a helper of a job asks is about that job, and the job is one press away."""
    return [{"text": f"The job: {title}", "go": go}] if go.startswith("jobs/") else []


def _question(at: At, rid: str) -> Seen:
    try:
        q = questions.store_for(at.crew.settings.data_dir).get(rid)
    except questions.QuestionError:
        raise Over from None
    title = _may_room(at, q["space_id"])
    if q["company"] not in {"", companies.current()}:
        raise Over
    if q["state"] != "open" and q["told"]:
        raise ended(q["answered_by"], q["answered_at"], "answered this")
    work = at.job(q["space_id"], seq=int(q["after_seq"])) if q["after_seq"] else None
    to = f"/questions/{rid}/answer"
    go = place(at.crew, q["space_id"])
    if q["kind"] == "share":
        look = made(
            q["question"], [fields("What everybody in the company will see", [(s["label"], s["text"], "") for s in q["shows"]])], who=q["who"], at=q["asked_at"], open=go,
            yes=press("Put it there", ["It is put there as it stands here, once, and everybody in the company can see it.", f"{name(q['who'])} is told that it is there and goes on."], call(to, {"picks": [questions.SHARE_YES]})),
            no=press("Keep it here", ["Nobody else sees it.", f"{name(q['who'])} is told no and goes on without it."], call(to, {"picks": [questions.SHARE_NO]})), alone="It leaves your private thread.",
            links=[{"text": s["text"], "go": s["url"].removeprefix("#/")} for s in q["shows"] if s["url"].startswith("#/")],
        )  # fmt: skip
        return from_job(look, work)
    said = str((work or {}).get("said") or "")
    look = made(
        q["question"], [], beside=[text(said, "What it said last")] if said else [], who=q["who"], at=q["asked_at"], open=go, alone=CHOICE,
        choices={"many": q["many"], "other": q["other"], "options": q["options"], "id": rid, "skip": True, "will": [f"Your answer goes to {name(q['who'])} as your next message, and it goes on from there."], "call": call(to)},
        links=_job_of(go, title),
    )  # fmt: skip
    return from_job(look, work)


def _approval(at: At, rid: str) -> Seen:
    from CortexOS.crew.signin_routes import may_answer

    c = at.crew.store.get_confirm(rid)
    if c is None:
        raise Over
    title = _may_room(at, str(c["space_id"]))
    if c["status"] != "pending":
        raise Over("This was answered already, or it waited too long." + (f" That was {clock(c['decided_at'])}." if c.get("decided_at") else ""))
    who = at.crew.store.get_agent(str(c.get("agent_id") or "")) or {}
    helper = team_room.shown_name(title if who.get("name") in {None, team_room.LEAD} else who["name"])
    ask, args, tool = team_room.ask_view(c, helper), c.get("args") or {}, str(c.get("tool") or "")
    hands, go = tool.endswith("." + pointer_hands.DO), place(at.crew, c["space_id"])
    lines = ask["lines"]
    if hands and isinstance(args.get("plain"), list):  # the exact steps, as the card in the chat has them
        ask["title"], lines = f"{helper} wants to do this on your laptop", [str(x) for x in args["plain"]]
    result = {"form": "steps", "title": str(args.get("where") or "") if hands else "", "lines": lines, "numbered": len(lines) > 1 and ask["kind"] == "action"}
    if hands or tool.startswith("pointer."):
        will = ["Exactly these steps are done on the computer, once, in this order. Nothing else.", "You see each step while it runs, and Esc stops it."]
    elif ask["kind"] == "budget":
        will = ["The team goes on with this job up to that amount, and asks again after it."]
    else:
        will = ["This is done once, exactly as it stands here."]
    look = made(
        ask["title"], [result], who=helper, at=c["created_at"], open=go, links=_job_of(go, title), alone="It touches a computer." if hands or tool.startswith("pointer.") else "Each step of a helper is looked at by itself.",
        yes=press(ask["yes"], will, call(f"/confirms/{rid}", {"approved": True})), no=press(ask["no"], [f"It is not done, and {helper} is told so."], call(f"/confirms/{rid}", {"approved": False})), twice=True,
    )  # fmt: skip
    me = signin.current()
    if signin.enabled() and me is not None and me.role != "viewer" and not may_answer(at.crew, c, me):
        look["cannot"] = "Only the person who asked for this, or an owner, can answer it."
    return from_job(look, at.job(str(c["space_id"]), when=str(c["created_at"])) if c.get("run_id") else None) if at.deep else look


# -- what Netie has ready --------------------------------------------------------------------------


def _draft(d: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What a draft of Netie looks like, as large as it needs."""
    form, file = d.get("form"), d.get("file") or None
    note = f"From {d['source']}." if d.get("source") else ""
    if form == "table":
        total, n = int(d["total"]), len(d["rows"])
        more = f"The first {n:,} of {total:,} rows are here. The file holds {'all of them' if d.get('in_file', total) >= total else format(d['in_file'], ',')}." if total > n else ""
        return [{**rows(d["title"], [c["name"][:1].upper() + c["name"][1:] for c in d["columns"]], d["rows"], total, " ".join(x for x in (note, more) if x)), "file": file}]
    if form == "slides":
        return [{"form": "slides", "title": d["title"], "slides": d["slides"], "file": {**file, "picture": f"/crew/outputs/files/{file['id']}/picture"} if file else None, "note": note}]
    if form == "email":
        return [{"form": "letter", "from": "", "to": d.get("to") or "", "cc": "", "subject": d["subject"], "body": d["body"], "files": [], "note": "No address is on record." if not d.get("to") else note, "file": file}]
    if form == "steps":
        return [{"form": "flow", "title": d["title"], "nodes": d["nodes"], "links": d["links"], "when": d["when"]}]
    if form == "page":
        return [{"form": "words", "title": d.get("title", ""), "items": [{"op": "replace", "gone": "\n".join(d["gone"]), "new": "\n".join(d["added"]), "above": "", "below": ""}], "note": f"{d['more']} more lines changed." if d.get("more") else ""}]
    if d.get("parts"):
        return [x for p in d["parts"] for x in _draft(p)]
    return [{**text(d.get("text") or d.get("body") or "", str(d.get("title") or "")), "note": note}]


def _cut(words: str, most: int = 160) -> str:
    """The first words, whole."""
    flat = " ".join(words.split())
    return flat if len(flat) <= most else flat[:most].rsplit(" ", 1)[0] + " ..."


def _short(d: Mapping[str, Any]) -> str:
    """A draft in one line, for the list where several get one yes."""
    if d.get("form") == "table":
        first = "; ".join(", ".join(str(v) for v in r[:4] if v) for r in d["rows"][:3])
        return f"{some(d['total'], 'row')}: {first}{' and more' if d['total'] > 3 else ''}"
    if d.get("form") == "slides":
        return f"{some(len(d['slides']), 'slide')}: " + "; ".join(s["title"] for s in d["slides"][:3])
    return _cut(str(d.get("text") or d.get("body") or d.get("title") or ""))


def _card(at: At, rid: str) -> Seen:
    try:
        loop = netie_loop.current()
        c, kept = loop.card(rid), loop._card(rid)
    except BrainError:
        raise Over from None
    if kept["private_to"] not in {"", at.me.id}:
        raise Over
    if c["state"] != "ready":
        if c["state"] == "good":
            raise ended(c["ended_by"], c["ended_at"], "said yes to this")
        if c["state"] == "refused":
            raise ended(c["ended_by"], c["ended_at"], "said no to this")
        raise Over("Netie is working on this again just now." if c["state"] == "preparing" else "Nobody answered in time, so nothing was kept or learned." if c["state"] == "passed" else NOT_READY)
    d, kind, to = c["draft"] or {}, c["kind"], f"/netie/cards/{rid}/answer"
    seen = {"seen": c["changed"]}
    file = d.get("file")
    if kind == "routine":
        words, will = "Yes, prepare it for me", [f"From now on Netie prepares this by itself: {netie_work.lower_first(d.get('when') or 'when you ask for it')}.", "Each time it is only shown to you. It is never sent, and you can turn it off under Workflows."]
    elif kind == "note":
        words, will = "Yes, keep it", ["Netie keeps this sentence and works by it from now on. You can take it out under What Netie knows."]
    elif kind == "watch":
        words, will = "Seen", ["Nothing happens. This only told you what changed on a page you watch."]
    else:
        words, will = "Good", [f"{file['name']} stays with your files." if file else "The draft stays in the room with Netie.", "Netie prepares the next one like this.", "Nothing is sent to anybody."]
    twice = "" if kind in {"asked", "note", "watch"} else " When you say no to it twice in a row, Netie stops preparing it."
    form = {"table": "a list", "slides": "slides", "email": "a mail draft", "text": "a note"}.get(str(d.get("form")), "") if kind not in {"routine", "note", "watch"} else ""
    look = made(
        f"Netie has {form} ready: {c['title']}" if form else c["title"], _draft(d), who="Netie", at=c["shown_at"] or c["at"], open="messages/netie/me" if c["private"] else "messages/netie",
        yes=press(words, will, call(to, {"answer": "good", **seen})), no=press("Not this", ["The draft is not used and nothing is learned from it." + twice], call(to, {"answer": "no", **seen}), why="words"),
        change=None if kind == "watch" else {"hint": {"table": "Such as: reorder level first", "slides": "Such as: shorter titles", "steps": "Such as: at 7:45, only on Mondays"}.get(str(d.get("form")), "Write what should be different"), "call": call(to, {"answer": "change", **seen}), "key": "words", "will": "Netie makes it again with your change and shows it to you here."},
        alone="It would run by itself from then on." if kind == "routine" else "Netie would keep it." if kind == "note" else "", brief=_short(d),
    )  # fmt: skip
    if not at.deep:
        return look
    body, proof = kept["body"], (kept["done"].get("prepare") or {}).get("proof") or {}
    look["asked"] = {"who": "", "words": c["why"], "at": c["at"], "itself": "" if c["asked_for"] else "Netie"}
    flow = body.get("workflow")
    if isinstance(flow, Mapping):
        titles = loop.titles()
        look["steps"] = [{"text": netie_work.step_words(s, titles), "ok": True, "why": "", "at": "", "read": [], "made": [file["name"]] if file and s["does"] in netie_work.MAKES else []} for s in flow["steps"]] if kind != "routine" else []
    if isinstance(proof.get("table"), Mapping):
        look["numbers"] = [behind_table(at.view(), proof["table"])]
    elif proof.get("figures"):
        look["numbers"] = [figure(at.view(), i) for i in _ids(proof["figures"], at.view())]
    checked = kept["done"].get("check") or {}
    if checked.get("at"):
        look["steps"] = [*look["steps"], {"text": "Read the figures again and compared each one", "ok": True, "why": "", "at": checked["at"], "read": [], "made": []}]
    if c["used"]:
        look["steps"] = [*look["steps"], *[{"text": f"Did it the way you like it: {u['text']}", "ok": True, "why": "", "at": "", "read": [], "made": []} for u in c["used"]]]
    wrote = isinstance(flow, Mapping) and any(s["does"] in {"write_note", "read_room"} for s in flow["steps"])
    look["model"] = {"names": [], "calls": 0, "known": True} if isinstance(flow, Mapping) and not wrote and kind != "routine" else None
    if wrote or not isinstance(flow, Mapping) or kind == "routine":
        look["unknown"] = ["Which AI model worked on it is not written down."]
    look["changed"] = [*c["notes"], *([f"You had it changed: {c['said']}"] if c["changed"] and c["said"] else []), *_since(loop, kept, d)]
    if c["workflow"]:
        look["links"] = [{"text": f"The workflow: {c['workflow']['name']}", "go": "netie/work"}]
    return look


NOT_READY = "This could not be prepared, so there is nothing to answer."


def _ids(said: Any, view: Mapping[str, Any] | None) -> list[str]:
    """The figures of a set of slides, by id. They are kept as ids or as their titles."""
    names = [str(x.get("figure") or x.get("id") or "") if isinstance(x, Mapping) else str(x) for x in (said if isinstance(said, list) else [])]
    by_title = {str(t.get("title")): str(t["id"]) for t in (view or {}).get("tiles") or [] if isinstance(t, Mapping) and t.get("id")}
    return list(dict.fromkeys(i for n in names if (i := n if tile(view, n) else by_title.get(n, ""))))[:20]


def _since(loop: Any, kept: Mapping[str, Any], d: Mapping[str, Any]) -> list[str]:
    """What is different from the last one of the same kind that somebody said yes to."""
    found = loop.brain.rows("SELECT id, ended_at, ended_by FROM cards WHERE key = ? AND id != ? AND state = 'good' AND private_to IN ('', ?) ORDER BY ended_at DESC LIMIT 1", (kept["key"], kept["id"], kept["private_to"]))
    if not found:
        return ["This is the first one of its kind, so there is nothing to compare it with."] if kept["workflow_id"] else []
    old = (loop._card(found[0]["id"])["done"].get("prepare") or {}).get("draft") or {}
    when = f"since the one {name(found[0]['ended_by'])} said yes to {clock(found[0]['ended_at'])}".replace("You said", "you said")
    if d.get("form") != "table" or old.get("form") != "table":
        return [f"What changed {when} is not worked out for this kind."]
    heads = [c["key"] for c in d["columns"]]
    was_heads = [c["key"] for c in old["columns"]]
    if not heads or heads[0] not in was_heads:
        return [f"The columns changed {when}, so the rows are not compared."]
    names_ = {c["key"]: c["name"] for c in d["columns"]}
    words = [h for h in heads if h in was_heads]
    keys = [h for h in words if all(not _num(r[heads.index(h)]) for r in d["rows"])][:2] or words[:1]  # the names in a row say which row it is
    now, was = (_by(d["rows"], heads, keys), _by(old["rows"], was_heads, keys))
    out = []
    for key, row in now.items():
        if key not in was:
            out.append(f"New: {', '.join(key)}")
        else:
            out += [f"{', '.join(key)}: {names_[h]} was {was[key][h] or 'empty'} and is {row[h] or 'empty'}" for h in words if row[h] != was[key][h]]
    cut = d["total"] > len(d["rows"]) or old["total"] > len(old["rows"])
    if not cut:
        out += [f"Not on it any more: {', '.join(k)}" for k in was if k not in now]
    out = [f"Nothing changed {when}."] if not out else [f"{some(len(out), 'thing')} changed {when}."] + out[:12] + ([f"And {len(out) - 12} more."] if len(out) > 12 else [])
    return out + (["Only the rows that are shown were compared."] if cut else [])


def _num(value: Any) -> bool:
    try:
        float(str(value).replace(",", "") or "x")
        return True
    except ValueError:
        return False


def _by(found: list[list[str]], heads: list[str], keys: list[str]) -> dict[tuple[str, ...], dict[str, str]]:
    return {tuple(str(r[heads.index(k)]) for k in keys): {h: str(v) for h, v in zip(heads, r, strict=False)} for r in found}


def _orders(at: At, rid: str) -> Seen:
    """New instructions that Netie proposes for itself."""
    try:
        got = netie_loop.current().brain.instructions()
    except BrainError:
        raise Over from None
    p = got["proposal"]
    if not p or str(p["version"]) != rid:
        done = next((x for x in got["past"] if str(x["version"]) == rid), None)
        raise ended(done["answered_by"], done["answered_at"], "answered this") if done and done.get("answered_at") else Over()
    items = [{"op": "add" if x["what"] == "added" else "remove", "gone": "" if x["what"] == "added" else x["line"], "new": x["line"] if x["what"] == "added" else "", "above": "", "below": ""} for x in p["changed"]]
    return made(
        "Netie wants to change how it works", [{"form": "words", "title": "Its instructions", "items": items, "note": f"{some(len(p['lines']), 'line')} in all after this."}], who="Netie", at=p["at"], open="netie/rules", alone="It changes how Netie works for everybody.",
        yes=press("Yes, work by this", ["Netie works by these instructions from now on, for everybody in the company.", "Its fixed rules stay as they are. You can undo this change."], call(f"/netie/instructions/{rid}", {"yes": True})),
        no=press("No", ["Netie works as before."], call(f"/netie/instructions/{rid}", {"yes": False})), rests=False,
    )  # fmt: skip


# -- what a helper suggests --------------------------------------------------------------------


def _helper(at: At, look: Seen, who: str, tool: str, holds: str = "") -> Seen:
    """The job of a suggestion, and what a change in words does with it: this one is left, and the helper is told."""
    space = space_of(at.crew, who)
    if space and look["change"] is None and at.me.role != "viewer":
        look["change"] = {"hint": "Write what should be different", "call": look["no"]["call"], "key": "", "tell": True, "will": f"This one is left out, and {name(who)} gets your words as your next message and does it again."}
    if at.deep:
        from_job(look, at.job(space, tool=tool, holds=holds, near=str(look["at"])) if space else None)
    return look


def _table(at: At, rid: str) -> Seen:
    table_id, _, first = rid.partition("/")
    store = tables_store.current()
    try:
        kept = store._table(table_id)
    except tables_store.TableError:
        raise Over from None
    head = store.one("SELECT * FROM suggestions WHERE id = ? AND table_id = ?", (int(first) if first.isdigit() and len(first) < 16 else -1, table_id))
    if head is None:
        raise Over
    columns = {c["id"]: c for c in store.columns(table_id)}
    same = store.all("SELECT * FROM suggestions WHERE table_id = ? AND who = ? AND at = ? AND why = ? AND state = 'waiting' ORDER BY id", (table_id, head["who"], head["at"], head["why"]))
    if not same or same[0]["id"] != head["id"]:
        raise ended(head["ended_by"], head["ended_at"], "answered this") if head["state"] != "waiting" else Over
    items, left, gone = [], 0, 0
    for s in same:
        was, sets = json.loads(s["was"]), json.loads(s["sets"])
        row = store.one("SELECT * FROM rows WHERE id = ?", (s["row_id"],)) if s["row_id"] else None
        cells = json.loads(row["cells"]) if row and not row["gone_at"] else {}
        lost = bool(s["row_id"]) and (row is None or bool(row["gone_at"]))
        gone += lost
        changes = []
        for c, value in sets.items():
            if c not in columns:
                continue
            moved = bool(s["row_id"]) and not lost and tables_store._same(cells.get(c)) != tables_store._same(was.get(c))
            left += moved
            changes.append({"name": columns[c]["name"], "before": store._told(columns[c], was.get(c)) if s["row_id"] else "", "after": store._told(columns[c], value), "now": store._told(columns[c], cells.get(c)) if moved else "", "moved": moved})
        items.append({"id": s["id"], "name": store.sheets.title(table_id, s["row_id"]) if s["row_id"] and not lost else "" if not s["row_id"] else "A row that is not here any more", "new": not s["row_id"], "cells": changes, "gone": lost})
    adds, n = sum(i["new"] for i in items), len(items)
    parts = [x for x in (f"change {some(n - adds, 'row')}" if n > adds else "", f"add {some(adds, 'row')}" if adds else "") if x]
    ids = [i["id"] for i in items]
    will = [f"{some(n - adds - gone, 'row')} in {kept['name']} {'is' if n - adds - gone == 1 else 'are'} changed as shown." if n - adds - gone else "", f"{some(adds, 'new row')} {'is' if adds == 1 else 'are'} added to {kept['name']}." if adds else "",
            f"{some(left, 'cell')} that somebody changed since then {'stays' if left == 1 else 'stay'} as {'it is' if left == 1 else 'they are'} now." if left else "", f"{some(gone, 'row')} that is not here any more is left out." if gone else ""]  # fmt: skip
    look = made(
        f"{name(head['who'])} wants to {' and '.join(parts)} in {kept['name']}", [{"form": "changes", "title": kept["name"], "items": items, "pick": True, "note": ""}], who=head["who"], at=head["at"], open=f"tables/{table_id}",
        yes=press("Yes, put it in", will, call(f"/tables/{table_id}/answer", {"ids": ids, "yes": True}), pick="ids"), no=press("No", [f"{kept['name']} stays as it is."], call(f"/tables/{table_id}/answer", {"ids": ids, "yes": False}), why="tell"),
        brief="; ".join(f"{i['name'] or 'New row'}: " + ", ".join(f"{c['name']} {c['before'] or 'empty'} to {c['after'] or 'empty'}" if not i["new"] else f"{c['name']} {c['after']}" for c in i["cells"]) for i in items[:3]) + (f" and {n - 3} more" if n > 3 else ""),
        links=[{"text": kept["name"], "go": f"tables/{table_id}"}],
    )  # fmt: skip
    look["changed"] = [f"{i['name']}, {c['name']}: it was {c['before'] or 'empty'} when this was suggested and is {c['now'] or 'empty'} now." for i in items for c in i["cells"] if c["moved"]][:12]
    look["why"] = str(head["why"])
    return _helper(at, look, str(head["who"]), "table_suggest", table_id)


def _md(blocks: Sequence[Mapping[str, Any] | None]) -> str:
    return docs_text.to_md([b for b in blocks if b]).strip()


def _doc(at: At, rid: str) -> Seen:
    doc_id, _, group = rid.partition("/")
    store = docs_store.current()
    try:
        doc = store.get(doc_id)
    except DocError:
        raise Over from None
    mine = [c for c in doc["suggestions"] if c["group"] == group]
    if not mine:
        with store.db() as db:
            row = db.execute("SELECT ended_by, ended_at FROM changes WHERE doc_id = ? AND group_id = ? ORDER BY ended_at DESC LIMIT 1", (doc_id, group)).fetchone()
        raise ended(row["ended_by"], row["ended_at"], "answered this") if row else Over
    blocks, title = doc["blocks"], doc["title"] or docs_store.UNTITLED
    place = {b["id"]: n for n, b in enumerate(blocks)}
    items, lost, both = [], 0, 0
    for c in mine:
        n = place.get(c["block"], -1)
        gone, wrote = n < 0 and c["op"] != "add", n >= 0 and c["op"] != "add" and blocks[n] != c["before"]
        lost, both = lost + gone, both + wrote
        start = n if n >= 0 else -1 if c["block"] == "start" else len(blocks) - 1
        above, below = (start, start + 1) if c["op"] == "add" else (n - 1, n + 1)
        items.append({
            "id": c["id"], "op": c["op"], "gone": _md([c["before"]]) if c["op"] != "add" else "", "new": _md(c["blocks"]), "lost": gone, "wrote": _md([blocks[n]]) if wrote else "",
            "above": _md([blocks[above]]) if 0 <= above < len(blocks) and not gone else "", "below": _md([blocks[below]]) if 0 <= below < len(blocks) and not gone else "",
        })  # fmt: skip
    takes = any(c["op"] == "remove" for c in mine)
    ids = [c["id"] for c in mine]
    who = mine[0]["who"]
    look = made(
        f"{name(who)} wants to change {title}" if len(mine) == 1 else f"{name(who)} wants to make {len(mine)} changes in {title}", [{"form": "words", "title": title, "items": items, "pick": True, "note": ""}], who=who, at=mine[0]["at"], open=f"docs/{doc_id}",
        yes=press("Yes, put it in", [f"{some(len(mine) - lost, 'change')} {'goes' if len(mine) - lost == 1 else 'go'} into the doc as shown." if len(mine) > lost else "Nothing goes in: the lines are not in the doc any more.", "What somebody wrote in the same line since then stays too." if both else "", "The doc before it is kept, so it can be taken back."], call(f"/docs/{doc_id}/answer", {"changes": ids, "yes": True}), pick="changes"),
        no=press("No", ["The doc stays as it is."], call(f"/docs/{doc_id}/answer", {"changes": ids, "yes": False}), why="tell"), alone="It takes something out of the doc." if takes else "",
        brief="; ".join((f'"{_cut(i["gone"])}" becomes "{_cut(i["new"])}"' if i["op"] == "replace" else f'Adds "{_cut(i["new"])}"' if i["op"] == "add" else f'Takes out "{_cut(i["gone"])}"') for i in items[:3]) + (f" and {len(items) - 3} more" if len(items) > 3 else ""), links=[{"text": title, "go": f"docs/{doc_id}"}],
    )  # fmt: skip
    if lost == len(mine):
        look["stop"] = "These lines are not in the doc any more, so there is nothing to say yes to."
    look["changed"] = [f"Somebody wrote in this line since it was suggested. It says now: {i['wrote'][:300]}" for i in items if i["wrote"]] + ["A line it speaks of is not in the doc any more." for i in items if i["lost"]]
    look["why"] = str(mine[0]["why"])
    return _helper(at, look, str(who), "doc_suggest", doc_id)


def _wall(value: Any) -> str:
    """``2026-12-24T10:00`` as a person writes it."""
    said = str(value or "")
    try:
        return stock.nice(said[:10]) + (f", {said[11:16]}" if len(said) > 10 else "")
    except ValueError:
        return said


def _event(at: At, rid: str) -> Seen:
    store = calendar_store.current()
    s = next((x for x in store.suggestions(at.me.id) if str(x["id"]) == rid), None)
    if s is None:
        with store._open() as db:
            row = db.execute("SELECT state, ended_by, ended_at, event_id FROM suggestions WHERE id = ?", (int(rid) if rid.isdigit() and len(rid) < 16 else -1,)).fetchone()
        raise ended(row["ended_by"], row["ended_at"], "answered this") if row and row["state"] != "waiting" else Over
    b, was = s["body"], s["was"] or {}
    title = str(b.get("title") or was.get("title") or "An event")
    who = ", ".join(str(p.get("name") if isinstance(p, Mapping) else p) for p in b.get("who") or [])
    pairs = [("From", _wall(was.get("start")), "")] if was else []
    pairs += [("To" if was else "When", _wall(b.get("start")) + (f" to {_wall(b['end'])[-5:] if str(b['end'])[:10] == str(b.get('start'))[:10] else _wall(b['end'])}" if b.get("end") else "") + (", all day" if b.get("all_day") else ""), ""), ("Place", b.get("place"), ""), ("Who", who, ""), ("About", s["about_name"], ""), ("Note", b.get("note"), "")]
    look = made(
        f"{name(s['who'])} wants to {'move' if was else 'put'} {title}{'' if was else ' in the calendar'}", [fields(title, pairs)], who=s["who"], at=s["at"], open=f"calendar/{s['event_id']}" if s["event_id"] else "calendar",
        yes=press("Move it" if was else "Put it in", ["It is moved in the calendar of the company." if was else "It is put in the calendar as yours.", "Nobody outside is written to.", "It can be taken back."], call(f"/calendar/suggestions/{rid}", {"yes": True})),
        no=press("No", ["The calendar stays as it is."], call(f"/calendar/suggestions/{rid}", {"yes": False}), why="tell"), brief=f"{_wall(b.get('start'))}" + (f", was {_wall(was.get('start'))}" if was else ""),
    )  # fmt: skip
    if s["event_id"]:
        with store._open() as db:
            now = db.execute("SELECT version FROM events WHERE id = ?", (s["event_id"],)).fetchone()
            then = db.execute("SELECT version FROM suggestions WHERE id = ?", (s["id"],)).fetchone()
        if now and then and now["version"] != then["version"]:
            look["stop"] = "Somebody changed this event after it was suggested, so it cannot be moved from here. Say no, or move it in the calendar."
    look["why"] = str(s["why"])
    return _helper(at, look, str(s["who"]), "calendar_suggest", f"Suggestion {rid} waits")


def _booking(at: At, rid: str) -> Seen:
    b = next((x for x in calendar_store.current().bookings() if str(x["id"]) == rid), None)
    if b is None:
        raise Over("This was answered already, or the time was given up.")
    to = f"/calendar/bookings/{rid}"
    known = b["matches"][0] if len(b["matches"]) == 1 else None
    look = made(
        f"{b['name']} asks for a time: {b['page']}", [fields(b["page"], [("When", f"{_wall(b['start'])} to {b['end'][11:16]}", "This time has passed." if b["past"] else ""), ("Name", b["name"], ""), ("Email", b["email"], ""), ("Phone", b["phone"], ""), ("Place", b["place"], ""), *[(q, a, "") for q, a in b["answers"]]], "Written by a visitor on your booking page.")],
        who=b["name"], at=b["at"], open=f"calendar/{b['event_id']}", alone="Somebody outside waits for this answer.",
        yes=press("Yes, that time", [f"The time is booked with {b['whose'] or 'you'}.", f"It is put with the customer {known['name']}, who has the same address or number." if known else "It is put with no customer. You can choose one in the calendar.", "The visitor sees the yes on the page they booked with. No mail is sent."], call(to, {"yes": True, "customer": known["id"] if known else ""})),
        no=press("No", ["The time is free again, and the visitor sees that it was not taken."], call(to, {"yes": False})), asked={"who": "", "words": "", "at": b["at"], "itself": "", "outside": b["name"]}, rests=False,
    )  # fmt: skip
    if len(b["matches"]) > 1:
        look["changed"] = [f"More than one customer has this address or number: {', '.join(m['name'] for m in b['matches'])}. None is chosen."]
    return look


def _stock(at: At, rid: str) -> Seen:
    store = stock.current()
    row = store.one("SELECT * FROM suggestions WHERE id = ?", (int(rid) if rid.isdigit() and len(rid) < 16 else -1,))
    if row is None:
        raise Over
    if row["state"] != "waiting":
        raise ended(row["ended_by"], row["ended_at"], "answered this")
    body = json.loads(row["body"])

    def item(i: Any) -> tuple[str, str]:
        try:
            got = store.item(i)
            return got["name"], got["unit"]
        except stock.StockError:
            return "An item that is not here any more", ""

    def place(i: Any) -> str:
        try:
            return str(store.place(i)["code"]) if i else ""
        except stock.StockError:
            return "a place that is not here any more"

    def many(q: Any, unit: str) -> str:
        try:
            return stock.many(stock.milli(q, "How many", zero=True), unit)
        except stock.StockError:
            return str(q)

    to = f"/stock/suggestions/{rid}"
    if row["kind"] == "order":
        lines = [(item(x.get("item")), x.get("qty")) for x in body.get("lines") or []]
        coming = body.get("way") == "in"
        table = rows(str(body.get("party") or ""), ["Item", "How many"], [[n, many(q, u)] for (n, u), q in lines], note=f"Due {_wall(body['due'])}." if body.get("due") else "No date is given.")
        say, yes = f"{name(row['who'])} wants to write down {'what is coming from' if coming else 'an order of'} {body.get('party')}", ["The order is written down in the warehouse list.", "Nothing is ordered or paid, and nobody outside is told."]
        alone = "It is an order, so it is looked at by itself."
    else:
        said = []
        for m in body:
            lot = store.one("SELECT item FROM lots WHERE id = ?", (str(m.get("lot") or ""),))
            n, u = item(m.get("item") or (lot["item"] if lot else ""))
            said.append([str(m.get("kind") or "").capitalize(), n, many(m.get("qty"), u), place(m.get("place") if m.get("kind") == stock.COUNTED else m.get("from")), "" if m.get("kind") == stock.COUNTED else place(m.get("to"))])
        table = rows("Moves", ["What", "Item", "How many", "From", "To"], said)
        say, yes = f"{name(row['who'])} wants to write down {some(len(body), 'move')} in the warehouse", ["The moves are written down as yours, after they are checked again against what is there.", "They can be put right by moves that go the other way."]
        alone = ""
    look = made(say, [table], who=row["who"], at=row["at"], open="stock", yes=press("Yes, write it down", yes, call(to, {"yes": True})), no=press("No", ["Nothing is written down."], call(to, {"yes": False}), why="tell"), alone=alone, brief="; ".join(" ".join(x for x in r if x) for r in table["rows"][:3]))
    look["why"] = str(row["why"])
    return _helper(at, look, str(row["who"]), "stock_suggest")


def _skill(at: At, rid: str) -> Seen:
    from CortexOS.crew import skills_text

    skill_id, _, pid = rid.partition("/")
    store = skills_store.current()
    try:
        p, now = store.proposal(skill_id, pid, at.me.id), store.get(skill_id, at.me.id)
    except skills_text.SkillError:
        raise Over from None
    if p["state"] != "waiting":
        raise ended(p["ended_by"], p["ended_at"], "answered this")
    was = store.at_version(skill_id, p["base"]) or {}

    def flat(v: Any) -> str:
        if isinstance(v, Mapping):
            return "\n".join(f"{skills_text.LESSON.get(k, str(k).capitalize())}: {_wall(x) if k == 'on' else x}" for k, x in v.items() if x)
        return "\n".join(flat(x) for x in v) if isinstance(v, list | tuple) else str(v or "")

    items = []
    for key, value in p["parts"].items():
        if value == was.get(key):
            continue
        old, new = was.get(key), value
        if isinstance(value, list) and isinstance(old or [], list):
            old, new = [x for x in old or [] if x not in value], [x for x in value if x not in (old or [])]
        items.append({"op": "replace" if old else "add", "gone": flat(old), "new": flat(new), "above": skills_text.SAID.get(key, key).capitalize(), "below": "", "head": True})
    title, to = str(now["parts"].get("title") or "a skill"), f"/skills/{skill_id}/proposals/{pid}"
    look = made(
        f"{name(p['by'])} wants to change the skill {title}", [{"form": "words", "title": title, "items": items, "note": ""}], who=p["by"], at=p["at"], open=f"skills/{skill_id}", alone="It changes how helpers work.",
        yes=press("Yes, change the skill", [f"{title} gets a new version, and every helper that uses it works by it from now on.", "The case that came with it is kept as an example." if p["example"] else "", "The version before it is kept, so it can be taken back."], call(to, {"yes": True})),
        no=press("No", ["The skill stays as it is."], call(to, {"yes": False}), why="tell"), links=[{"text": title, "go": f"skills/{skill_id}"}],
    )  # fmt: skip
    if now["version"] != p["base"]:
        look["changed"] = [f"The skill was changed after this was proposed. It is version {now['version']} now, and this was written for version {p['base']}."]
    look["why"] = str(p["why"])
    return _helper(at, look, str(p["by"]), "skill_suggest", f"The skill {now['slug']} is")


def _plan(at: At, rid: str) -> Seen:
    try:
        p = PlanBook(company.live).proposal(int(rid) if rid.isdigit() and len(rid) < 16 else -1)
    except company.CompanyError:
        raise Over from None
    if p["status"] != "waiting":
        raise Over("This proposal was answered already.")
    items = [{"id": n, "name": f"{x['name']}{' (' + x['id'] + ')' if x['id'] else ''}", "new": x["new"], "gone": False, "cells": [{"name": f["label"], "before": "" if f["from"] in PLAN_NONE else f["from"], "after": f["to"], "now": ""} for f in x["fields"]]} for n, x in enumerate(p["lines"])]
    diff = p["diff"] or {}
    ends = [f"The plan finishes on {_wall(diff['finish_after'])} instead of {_wall(diff['finish_before'])}."] if diff.get("finish_after") and diff.get("finish_before") and diff["finish_after"] != diff["finish_before"] else ["The day the plan finishes stays the same."] if diff.get("finish_after") else []
    parts = [x for x in (f"{some(p['new'], 'new task')}" if p["new"] else "", f"{some(p['changed'], 'changed task')}" if p["changed"] else "") if x]
    look = made(
        f"{name(p['made_by'])} proposes a change to the plan: {p['title']}" if p["title"] not in ("", PLAN_BARE) else f"{name(p['made_by'])} proposes a change to the plan", [{"form": "changes", "title": "The plan", "items": items, "note": " ".join(str(x) for x in p.get("problems") or [])}], who=p["made_by"], at=p["made_at"], open="plan",
        yes=press("Yes, change the plan", [f"{' and '.join(parts).capitalize()}, all at once or not at all." if parts else "", *ends, "It can be taken back."], call(f"/schedule/proposals/{rid}/accept", {"seen": p["seen"]})), no=press("No", ["The plan stays as it is."], call(f"/schedule/proposals/{rid}/refuse"), why="tell"),
        alone="It moves other work, so it is looked at by itself.", stop=f"This proposal no longer fits. {p['refused']}" if p["refused"] else "",
    )  # fmt: skip
    look["why"] = str(str(p.get("why") or ""))
    look["changed"] = [str(x) for x in p.get("left_out") or []]
    return _helper(at, look, str(p["made_by"]), "plan_propose")


# -- what would leave the house ------------------------------------------------------------------


def _computer(at: At, rid: str) -> Seen:
    store = computers.current()
    a = next((x for x in store.asks() if x["id"] == rid and store.sees(x, at.me)), None)
    if a is None:
        raise Over("This was answered already, or the page it came from is gone.")
    other = a["host"] != a["page_host"]
    pairs = [(f["name"] or "Text", "Typed by a person, not shown" if f["secret"] else (f["value"] or "Empty") + (" and more" if f["cut"] else ""), "Not shown on the page" if f["unseen"] else "") for f in a["fields"]]
    if a["more"]:
        pairs.append(("And", f"{a['more']} more fields that are not listed", ""))
    note = " ".join(x for x in (a["why"], a["note"], "" if pairs else "It takes no fields along.") if x)
    look = made(
        f"{name(a['helper'])} wants to press {a['button']} on {a['page_host'] or 'a page'}" if a["button"] and a["pressed"] else f"A page {name(a['helper'])} has open wants to send something",
        [{**fields(f"What goes to {a['host']}", pairs, note), "to": f"{a['method']} {a['to']}", "screen": f"/crew/computers/{a['box']}/picture"}], who=a["helper"], at=a["at"], open=f"computers/{a['box']}", alone="It sends something from a computer.",
        yes=press("Yes, send it", [f"This one request goes to {a['host']}{', which is another website than the page' if other else ''}, once, exactly as it stands here.", "Whether it buys, books or posts something is up to that website. It cannot be taken back from here."], call(f"/computers/asks/{rid}", {"yes": True})),
        no=press("No", [f"It is not sent, and {name(a['helper'])} is told so."], call(f"/computers/asks/{rid}", {"yes": False})), twice=True,
    )  # fmt: skip
    if at.deep:
        look["steps"] = [{"text": s["words"], "ok": s["ok"], "why": s["note"], "at": s["at"], "read": [{"text": s["host"], "go": ""}] if s["host"] else [], "made": []} for s in store.steps(int(a["job"]), limit=60)]
        from_job(look, at.job(a["space"], when=datetime.fromtimestamp(float(a["at"]), timezone.utc).isoformat()))
    return look


def _web(at: At, rid: str) -> Seen:
    store = web_store.current()
    try:
        a = store.one_ask(rid, at.me.id)
    except web_store.WebError:
        raise Over from None
    if a["state"] != "open":
        raise ended(a.get("ended_by"), a.get("ended_at"), "answered this")
    holds = [f"{h['text']}: {web_find.KINDS.get(h['kind'], 'something of yours')}" if h["kind"] not in {"secret", "long"} else "It is long and nobody typed it, so it could carry something away." if h["kind"] == "long" else f"{h['text']}. It is not sent, whatever you press." for h in a["hits"]]
    what = {"search": "search for this", "page": "open this address", "collect": "go through this website"}.get(a["kind"], "send this out")
    look = made(
        f"{name(a['who'])} wants to {what} on the internet", [{**text(a["text"]), "marks": [h["text"] for h in a["hits"]]}, {"form": "steps", "title": "It holds something of the company's own", "lines": holds, "numbered": False}], who=a["who"], at=a["at"],
        open=(("web/collect/" if a["kind"] == "collect" else "web/") + a["job"]) if a["job"] else "web", alone=OUTSIDE, yes=press("Let it out", ["These words go to a search service or a website, once. Others may see them there."], call(f"/web/asks/{rid}/answer", {"yes": True})),
        no=press("Keep it here", ["Nothing goes out, and the work goes on without it."], call(f"/web/asks/{rid}/answer", {"yes": False})), twice=True,
    )  # fmt: skip
    return from_job(look, at.job(a["room"], when=str(a["at"])) if a["room"] else None) if at.deep else look


def _people(found: Sequence[Sequence[str]]) -> str:
    return ", ".join(f"{n} <{a}>" if n and n != a else a for n, a in found)


def _mail_of(at: At, draft_id: int) -> Seen:
    here = mail_mod.current()
    try:
        kept = here._draft(draft_id)
        if kept["state"] != "ready":
            raise Over("This draft was sent already, or it was put away.")
        held = here._held(draft_id)
        if held is not None:
            raise Over("This mail is on its way already.")
        if at.looks:
            d = here.show(draft_id, at.me.id)
        else:  # only the seal is wanted: no key is made for a look that nobody has
            exact = here.exact(kept)
            d = {**exact, "seal": here.seal(kept, exact), "key": "", "stop": here._stop(kept, exact), "warn": here._warn(exact), "strange": here._strange_on(kept), "version": kept["version"], "by": kept["by_whom"], "used": json.loads(kept["used"]), "unknown": json.loads(kept["unknown"]), "notes": json.loads(kept["notes"]), "at": kept["at"], "asks": [x for x in json.loads(kept["asks"]) if (x["mark"] if x["chosen"] is None else x["options"][x["chosen"]]["text"]) in kept["body"]]}
    except mail_mod.MailError as exc:
        raise Over(str(exc)) from None
    warn = json.loads(here._thread(kept["thread_id"])["warn"] or "[]") if kept["thread_id"] else []
    strange = [f"You never wrote to {s['address'] if isinstance(s, Mapping) and s.get('address') else s} before. Look at the address." for s in d["strange"]]
    letter = {"form": "letter", "from": _people([d["from"]]) if d["from"][1] else "", "to": _people(d["to"]), "cc": _people(d["cc"]), "subject": d["subject"], "body": d["body"], "quote": d["quote"], "files": [{"name": f["name"], "size": f["size"]} for f in d["files"]], "note": "", "warn": [*[str(w.get("text") if isinstance(w, Mapping) else w) for w in warn], *strange, *([d["warn"]] if d["warn"] else [])]}
    asks = [{"question": a.get("question") or a.get("text") or "Your answer", "options": [{"text": o.get("label") or o["text"], "hint": o["text"] if o.get("label") else "", "on": a["chosen"] == n, "call": call(f"/mail/drafts/{draft_id}/choose", {"version": d["version"], "ask": a["id"], "option": n})} for n, o in enumerate(a["options"])]} for a in d["asks"]]
    to, wait = _people(d["to"]) or "nobody yet", int(getattr(here, "undo_s", 0) or 0)
    look = made(
        f"A mail to {to.split(' <')[0]} is ready: {d['subject'] or 'no subject'}", [letter], who=d["by"], at=d["at"], open=f"mail/{kept['thread_id']}" if kept["thread_id"] else f"mail/draft-{draft_id}", alone=OUTSIDE,
        yes=press("Send it", [f"This mail goes to {to}{' and to ' + _people(d['cc']) if d['cc'] else ''}, with exactly these words{' and ' + some(len(d['files']), 'file') if d['files'] else ''}.", f"It leaves after {wait} seconds. Until then you can take it back." if wait else "It leaves at once and cannot be taken back."], call("/mail/send", {"items": [{"key": d["key"], "seal": d["seal"]}]})),
        no=press("Put it away", ["Nothing is sent. The draft is put away and can be brought back."], call(f"/mail/drafts/{draft_id}/away")), change={"hint": "Such as: shorter, and offer Thursday", "call": call(f"/mail/drafts/{draft_id}/rewrite", {"version": d["version"]}), "key": "words", "will": "Netie writes it again with your change and shows it to you here."}, stop=d["stop"], key=d["seal"], twice=True,
    )  # fmt: skip
    look["asks"] = asks
    # The key is new for each look and is not a part of what was shown; the seal of the mail is.
    if at.deep:
        look["numbers"] = [_source(at, u) for u in d["used"]]
        look["unknown"] = [f"Netie could not find: {x}" for x in d["unknown"]]
        look["changed"] = [str(n) for n in d["notes"]]
        if str(d["by"]).startswith("helper:"):
            from_job(look, at.job(space_of(at.crew, d["by"]), tool="mail_draft", near=str(d["at"])))
        elif d["by"] == "Netie":
            look["asked"] = {"who": "", "words": "A mail came in that waits for an answer.", "at": d["at"], "itself": "Netie"} if kept["thread_id"] else None
        if look["model"] is None and kept["made_by"] == "rules":
            look["model"] = {"names": [], "calls": 0, "known": True}
        elif look["model"] is None:
            look["unknown"] = [*look["unknown"], "Which AI model wrote it is not written down."]
    return look


def _source(at: At, used: Mapping[str, Any]) -> dict[str, Any]:
    """What a reply was written from: a figure with its rows and query, or a page of the record by its name."""
    link = str(used.get("link") or "").removeprefix("#/")
    if str(used.get("id") or "").startswith("fig:"):
        got = figure(at.view(), str(used["id"])[4:])
        return {**got, "title": str(used.get("label") or got["title"])}
    return {"title": str(used.get("label") or "A page of your record"), "question": "", "as_of": "", "read_at": "", "sql": "", "columns": [], "rows": [], "total": 0, "go": link, "when": "then", "notes": []}


def _letter(at: At, rid: str) -> Seen:
    return _mail_of(at, int(rid) if rid.isdigit() and len(rid) < 16 else -1)


def _thread(at: At, rid: str) -> Seen:
    """A mail that waits for an answer: its reply when one is ready, else the mail itself."""
    here = mail_mod.current()
    try:
        t = here._thread(int(rid) if rid.isdigit() and len(rid) < 16 else -1)
    except mail_mod.MailError:
        raise Over from None
    if t["done_message"] >= t["last_message"]:
        raise Over("This mail is done already.")
    found = here.store.messages(t["id"])
    last = next((m for m in reversed(found) if not m["mine"]), found[-1])
    who = str(last["from_name"] or last["from_addr"] or "somebody")
    came = {
        "form": "letter", "came": True, "title": "", "from": _people([[last["from_name"], last["from_addr"]]]), "to": "", "cc": "", "subject": t["subject"], "body": str(last["new"] or last["text"] or "")[:BIG], "quote": "",
        "files": [{"name": f["name"], "size": f.get("size")} for f in json.loads(last["files"] or "[]")], "note": clock(last["at"]), "warn": [str(w["text"]) for w in json.loads(t["warn"] or "[]")],
    }  # fmt: skip
    d = here.store.row("SELECT id FROM drafts WHERE thread_id = ? AND state = 'ready'", (t["id"],))
    if d is not None:
        look = _mail_of(at, int(d["id"]))
        look["say"] = f"A reply to {who} is ready: {t['subject']}"
        look["result"] = [*look["result"], {**came, "title": "The mail it answers", "warn": []}]
        return look
    can = here.model is not None
    return made(
        f"{who} waits for an answer: {t['subject']}", [came], who=who, at=last["at"], open=f"mail/{t['id']}", alone=OUTSIDE, rests=False, asked={"who": "", "words": str(t["why"] or ""), "at": last["at"], "itself": "", "outside": who},
        yes=press("Write a reply", ["Netie writes a reply from your own record and shows it to you here.", "Nothing is sent."], call(f"/mail/threads/{t['id']}/draft"), again=True) if can else None,
        no=press("No answer needed", ["The mail is put with the ones that are done. Nothing is sent."], call(f"/mail/threads/{t['id']}/done", {"yes": True})), unknown=[] if can else ["No AI model is connected, so Netie cannot write a reply. Open the mail to write it yourself."],
    )  # fmt: skip


# -- work that runs, pages and films ------------------------------------------------------------------


def _run(at: At, rid: str) -> Seen:
    flows = flow_make.current()
    try:
        r = flows.run(rid, at.me)
        with flows.db() as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (rid,)).fetchone()
    except BrainError:
        raise Over from None
    if r["state"] != flow_make.ASKS or not r["ask"]:
        raise Over("This was answered already, and the work went on." if r["state"] in {flow_make.GOING, flow_make.DONE} else "This work was stopped, so nobody waits for an answer.")
    ask, body, given = r["ask"], json.loads(row["body"]), json.loads(row["given"])
    order = [s["id"] for s in body["steps"]]
    after = [netie_work.lower_first(netie_work.step_words(s)) for s in body["steps"][order.index(ask["step"]) + 1 :]]
    n, total = len(ask["rows"]), int(ask["total"])
    table = {**rows(body["name"], [c["name"][:1].upper() + c["name"][1:] for c in ask["columns"]], ask["rows"], total, f"The first {n:,} of {total:,} are shown. Yes to all takes the rest along." if total > n else ""), "pick": True}
    to = f"/flows/runs/{rid}/answer"
    look = made(
        ask["question"], [table], who="Netie", at=r["at"], open=f"flows/{r['flow']}", alone=CHOICE,
        yes=press(f"Yes, go on with {'these' if total != 1 else 'it'}", ["The work goes on with the rows you leave ticked.", *([f"Then: {'; then '.join(after)}."] if after else []), "It ends in a draft. Nothing is sent."], call(to, {"yes": True, "rows": None, "seen": r["tick"]}), pick="rows", after=(f"It goes on: {'; then '.join(after)}. " if after else "") + "What comes out is under Flows."),
        no=press("No, stop here", ["The work ends here. What was done so far is kept."], call(to, {"yes": False, "seen": r["tick"]})), links=[{"text": body["name"], "go": f"flows/{r['flow']}"}],
    )  # fmt: skip
    if at.deep:
        states = {"done": True, "you": True, "day": True, "waiting": True, "working": True}
        look["steps"] = [{"text": netie_work.step_words(s), "ok": states.get(r["steps"][s["id"]]["state"], False), "why": r["steps"][s["id"]].get("why") or " ".join(r["steps"][s["id"]].get("notes") or []), "at": r["steps"][s["id"]].get("ended") or "", "read": [], "made": [], "soon": r["steps"][s["id"]]["state"] == "waiting"} for s in body["steps"]]
        look["numbers"] = [behind_table(at.view(), t) for t in given.values() if isinstance(t, Mapping) and t.get("figure")]
        look["asked"] = {"who": r["by"], "words": f"Ran the work called {body['name']}.", "at": r["at"], "itself": ""}
        look["unknown"] = ["Whether an AI model worked on the steps so far is not written down."]
    return look


def _app(at: At, rid: str) -> Seen:
    store = apps.current()
    try:
        a = store.view(rid, at.me)
    except apps.AppError:
        raise Over from None
    d = a.get("draft")
    if not d or d["is_live"]:
        raise Over(f"Version {a['live']} of this page is live, and nothing changed since." if a["live"] else "There is no draft of this page.")
    checked, first = d["check"], a["live"] is None
    result = [{"form": "page", "src": f"/crew/apps/{rid}/look/draft/", "title": a["title"]}]  # the draft itself, shut in as the real one is; the yes is bound to its hash
    bad = [x for x in (checked or {}).get("lines", []) if x["ok"] is False]
    for_all = a["audience"] == apps.COMPANY
    look = made(
        f"The page {a['title']} is ready to ship" if first else f"The page {a['title']} was changed and is ready to ship", result, who=d["by"], at=d["at"], open=f"apps/{rid}", alone="It is published.",
        yes=press("Ship it", [f"{'Everybody in the company' if for_all else 'Only you'} can open this version at its link from then on.", "This is its first version. The link can be closed again." if first else f"Version {a['live']} is kept, and going back to it is one press.", "Nobody outside the company can open it."], call(f"/apps/{rid}/ship", {"hash": d["hash"]})), no=None,
        change={"hint": "Such as: put the phone number on top", "call": call(f"/apps/{rid}", {"seen": d["n"]}, "PATCH"), "key": "ask", "will": "The page is made again with your change and shown to you here."}, links=[{"text": a["title"], "go": f"apps/{rid}"}], twice=True,
    )  # fmt: skip
    if bad and not all(x["may"] for x in bad):
        look["stop"] = f"It cannot be shipped yet. {next(x['said'] for x in bad if not x['may'])}"
    elif bad:
        look["stop"] = f"{bad[0]['said']} Open the page to ship it all the same."
    if at.deep:
        look["asked"] = {"who": d["by"], "words": str(d.get("words") or ""), "at": d["at"], "itself": ""}
        look["changed"] = [str(x) for x in d["different"]] or ([] if not first else ["It was never shipped before."])
        look["steps"] = [{"text": x["said"], "ok": x["ok"] is not False, "why": "", "at": (checked or {}).get("at") or "", "read": [], "made": []} for x in (checked or {}).get("lines", [])]
        look["unknown"] = [str(x) for x in d.get("left") or []] + (["Nobody has looked at it in a browser yet. That is done when you ship it, and it stays here when something is wrong."] if not checked or not checked["ran"] else []) + ["Which AI model wrote it is not written down." if d.get("wrote") else "Whether an AI model wrote it is not written down."]
        look["numbers"] = [figure(at.view(), str(x["figure"])) for x in _figures_in(d.get("spec"))]
    return look


def _figures_in(spec: Any) -> list[dict[str, str]]:
    """The figures of DMS a page was filled from, wherever its description names one."""
    found: dict[str, dict[str, str]] = {}

    def walk(v: Any) -> None:
        if isinstance(v, Mapping):
            for k, x in v.items():
                if k in {"figure", "tile"} and isinstance(x, str) and x:
                    found[x] = {"figure": x}
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(spec)
    return list(found.values())[:12]


def _film(at: At, rid: str) -> Seen:
    try:
        f = film_mod.current().view(rid, at.me.id)
    except OutputError:
        raise Over from None
    src = f["file"]["url"] + "?show=1" if f["file"] else f["held"]
    result = [{"form": "film", "src": src, "still": f"/crew/film/{rid}/still" if f["still"] else "", "title": f["title"], "note": f"{round(f['seconds'])} seconds" if f["seconds"] else ""}] if src else []
    said = [str(s.get("say") or s.get("line") or "") for s in f["scene"]]
    result.append({"form": "steps", "title": "What it says", "lines": [x for x in said if x], "numbered": True})
    bad = [str(x.get("said") or x.get("text") or "") if isinstance(x, Mapping) else str(x) for x in f["check"] if not isinstance(x, Mapping) or x.get("ok") is False]
    look = made(f"The film {f['title']} is {'ready to look at' if f['state'] == 'done' else 'written and needs you'}", result, who=f["who"], at=f["changed_at"], open=f"films/{rid}", alone="A film is looked at by itself.", stop="" if f["state"] == "done" else "It is not a finished film yet. Open it to go on.")
    look["unknown"] = ["A film has no yes: you post it yourself, from its own page.", "Which AI model wrote the words is not written down."]
    look["changed"] = [x for x in [*f["problems"], *bad] if x]
    return look


def _trail(at: At, rid: str) -> Seen:
    """A campaign that stands still until somebody chooses its message."""
    from CortexOS.crew.netie_routes import may_know

    found = trail.current().get(rid)
    if found is None:
        raise Over
    t = campaign.shown(found)
    if not t["ask"]:
        raise Over("The message was chosen already.")
    ask, to = t["ask"], f"/trail/{rid}/answer"
    look = made(
        ask["question"], [text(ask["about"])], who=t["who"], at=t["changed_at"], open=f"trail/{rid}", alone=CHOICE,
        choices={"many": False, "other": True, "options": ask["options"], "id": "", "skip": False, "key": "claim", "own": "words", "will": ["The slides, the video and the email draft are made with this message.", "Nothing is sent. You read the email and send it yourself."], "call": call(to)},
    )  # fmt: skip
    if at.deep:
        look["steps"] = [{"text": s["title"], "ok": s["state"] not in {trail.FAILED, trail.UNKNOWN}, "why": s["note"], "at": s["ended_at"] or "", "read": [{"text": s["engine_name"], "go": ""}] if s["engine_name"] else [], "made": [c["file"]["name"] for c in s["came"] if c["kind"] == "file"], "soon": s["state"] == trail.WAITING} for s in t["steps"]]
        look["asked"] = {"who": t["who"], "words": t["title"], "at": t["made_at"], "itself": ""}
        look["links"] = [{"text": "The chat it was asked in", "go": bots.BotStore(at.crew.store).where(t["room"])}] if t["room"] and may_know(at.crew.store, t["room"]) else []
        ids = [str(o.get("figure")) for o in trail.current().body(rid).get("offered") or [] if o.get("figure")]
        look["numbers"] = [figure(at.view(), i) for i in dict.fromkeys(ids)]
        look["model"] = {"names": [], "calls": 0, "known": True}
    return look


def _note(at: At, rid: str) -> Seen:
    store = when_mod.current()
    alone = not signin.enabled()
    n = next((x for x in store.notes(at.me.name, alone=alone, mail=not alone and signin.may(at.me.role, "GET", "/crew/mail/threads")) if str(x["id"]) == rid), None)
    if n is None:
        raise Over("This was answered already.")
    to, asks = f"/when/notes/{rid}", n["kind"] == "ask"
    look = made(
        n["text"], [text(n["text"], n["name"])], who="Netie", at=n["at"], open=n["go"] or "tables/when", alone=CHOICE if asks else "",
        yes=press("Yes", ["Yes is written in the table, as yours."], call(to, {"answer": "yes"})) if asks else press("Seen", ["Nothing else happens. It goes from your list."], call(to, {"answer": "done"})),
        no=press("No", ["No is written in the table, as yours."], call(to, {"answer": "no"})) if asks else None, model={"names": [], "calls": 0, "known": True}, asked={"who": "", "words": "", "at": n["at"], "itself": n["name"]},
    )  # fmt: skip
    look["links"] = [{"text": f"The automation: {n['name']}", "go": f"tables/when/{n['when_id']}"}]
    return look


def _report(at: At, rid: str) -> Seen:
    from CortexOS.crew import web_research

    try:
        r = web_research.view(rid, at.me.id)
    except web_store.WebError:
        raise Over from None
    if r["seen"]:
        raise Over("You looked at this report already.")
    if r["state"] != "done":
        raise Over("This report is not ready.")
    report = r["report"] or {}
    pages = r["pages"]

    def said(xs: Sequence[Mapping[str, Any]]) -> str:
        return "\n".join(f"- {x['text']}" for x in xs)

    words = "\n\n".join(x for x in (said(report.get("answer") or []), *[f"## {s.get('title') or ''}\n{said(s['points'])}" for s in report.get("sections") or []]) if x)
    look = made(
        f"The report you asked for is ready: {r['title']}", [text(words or "Nothing was found that stands.", r["question"], md=True)], who=r["who"], at=r["ended_at"], open=f"web/{rid}",
        yes=press("Seen", ["It goes from your list. The report stays under Online."], call(f"/web/research/{rid}", method="GET")), links=[{"text": "The whole report", "go": f"web/{rid}"}],
    )  # fmt: skip
    look["steps"] = [{"text": f"Looked for: {p['query'] or p['ask']}", "ok": p["state"] == "done", "why": p["why"] or "", "at": "", "read": [], "made": []} for p in r["parts"]]
    look["numbers"] = [{"title": str(p.get("title") or p.get("url") or "A page"), "question": "", "as_of": "", "read_at": str(p.get("at") or ""), "sql": "", "columns": [], "rows": [], "total": 0, "go": "", "url": str(p.get("url") or ""), "when": "then", "notes": []} for p in pages if p.get("state") == "read"][:20]
    look["asked"] = {"who": r["who"], "words": r["question"], "at": r["made_at"], "itself": ""}
    look["unknown"] = ["Which AI model worked on it is not written down."]
    return look


# -- the person's own work ------------------------------------------------------------------------------


def _task(at: At, rid: str) -> Seen:
    try:
        t = company.live.get("tasks", rid)
    except company.CompanyError:
        raise Over from None
    if t["status"] == "done":
        raise Over("This task is done already.")
    customer, helper = name_of(t["account_id"]), str(t.get("owner") or "")
    waits = [company.live.get("tasks", b)["title"] for b in t["blocked_by"] if _there("tasks", b)]
    word = {"todo": "To do", "doing": "Doing", "waiting": "Waiting"}.get(t["status"], t["status"])
    pairs = [("Due", _wall(t["due_on"]) if t["due_on"] else "No date", ""), ("Customer", customer, ""), ("Who", name("me" if helper in {"me", "person"} else helper) if helper else "Nobody yet", ""), ("Where it is", word, ""), ("Waits for", ", ".join(waits), ""), ("Notes", t.get("detail"), "")]
    look = made(
        str(t["title"]), [fields(rid, pairs)], who=helper, at=t.get("updated_at") or t.get("created_at") or "", open=f"customers/{t['account_id']}" if t["account_id"] else "tasks",
        yes=press("Done", ["The task is marked done. It can be put back."], call(f"/company/tasks/{rid}", {"status": "done", "version": t["version"]}, "PATCH")), no=None, brief=f"Due {_wall(t['due_on'])}" if t["due_on"] else "No date",
        links=[{"text": customer, "go": f"customers/{t['account_id']}"}] if customer else [], rests=False,
    )  # fmt: skip
    look["changed"], look["asked"] = _story("tasks", rid)
    return look


def _there(kind: str, rid: str) -> bool:
    try:
        company.live.get(kind, rid)
        return True
    except company.CompanyError:
        return False


def _story(kind: str, rid: str) -> tuple[list[str], dict[str, Any] | None]:
    """What was changed on a record, newest first, and who wrote it down."""
    out, first = [], None
    for x in (company.live.history(kind=kind, record_id=rid, limit=20).get("items") or [])[:20]:
        if x["action"] == "create":
            first = {"who": x["who"], "words": "", "at": x["at"], "itself": ""}
            continue
        said = "; ".join(f"{str(c['field']).replace('_', ' ')} from {c.get('before') or 'nothing'} to {c.get('after') or 'nothing'}" for c in (x.get("changes") or [])[:3])
        out.append(f"{name(x['who'])}, {clock(x['at'])}: {said or x['action']}")
    return out[:8], first


def _deal(at: At, rid: str) -> Seen:
    try:
        d = company.live.get("deals", rid)
    except company.CompanyError:
        raise Over from None
    if d["stage"] in {"won", "lost"}:
        raise Over(f"This deal is {d['stage']} already.")
    if d.get("next_step") and (d.get("next_on") or "9") > day.today().isoformat():
        raise Over(f"The next step is set: {d['next_step']}{', ' + _wall(d['next_on']) if d.get('next_on') else ''}.")
    customer = name_of(d["account_id"])
    worth = f"{d['currency']} {float(d['amount']):,.2f}".removesuffix(".00") if d.get("amount") not in (None, "") else "No amount yet"
    pairs = [("Customer", customer, ""), ("Worth", worth, ""), ("Stage", {"lead": "New", "talking": "Talking", "quoted": "Quoted"}.get(d["stage"], d["stage"]), ""), ("Next step", d.get("next_step") or "None yet", ""), ("When", _wall(d["next_on"]) if d.get("next_on") else "", ""), ("Notes", d.get("about"), "")]
    look = made(
        str(d.get("next_step") or f"What happens next with {d['title']}?"), [fields(d["title"], pairs)], who=str(d.get("owner") or ""), at=d.get("updated_at") or "", open=f"customers/{d['account_id']}" if d["account_id"] else "deals", alone="A deal needs a next step of its own.", rests=False,
        links=[{"text": customer, "go": f"customers/{d['account_id']}"}] if customer else [],
    )  # fmt: skip
    look["step"] = {"id": rid, "text": "Set the next step"}
    look["changed"], look["asked"] = _story("deals", rid)
    return look


def _stopped(at: At, rid: str) -> Seen:
    from CortexOS.crew import past_archive

    x = next((r for r in past_archive.stopped(at.crew, at.me.id) if str(r["id"]) == rid), None)
    if x is None:
        raise Over("This runs again.")
    why = f"{x['helper']} runs this by itself, and it needs a yes to go on. It asked {some(x['times'], 'time')} and nobody answered, so nothing was done since then." if x["why"] == "yes" else f"{x['helper']} runs this by itself. The last try did not get through, and nothing was done since then."
    return made(f"{x['name']} stopped", [text(why, past_archive.say(x))], who=x["helper"], at=x["since"], open=x["go"], alone=CHOICE, stop="It is answered in the chat, where it stopped.", unknown=[] if x["why"] == "yes" else ["Why the last try failed is in the chat."], rests=False)


for word, look_, reads in (
    ("question", _question, "/crew/questions"), ("approval", _approval, "/crew/confirms"), ("card", _card, "/crew/netie/cards"), ("orders", _orders, "/crew/netie/instructions"), ("table", _table, "/crew/tables"), ("doc", _doc, "/crew/docs"),
    ("event", _event, "/crew/calendar/suggestions"), ("booking", _booking, "/crew/calendar/bookings"), ("stock", _stock, "/crew/stock/suggestions"), ("skill", _skill, "/crew/skills/all"), ("plan", _plan, "/crew/schedule/proposals"),
    ("computer", _computer, "/crew/computers/asks"), ("web", _web, "/crew/web/asks"), ("draft", _letter, "/crew/mail/drafts"), ("mail", _thread, "/crew/mail/threads"), ("run", _run, "/crew/flows"), ("app", _app, "/crew/apps"), ("film", _film, "/crew/film"),
    ("trail", _trail, "/crew/trail"), ("note", _note, "/crew/when/notes"), ("report", _report, "/crew/web/research"), ("task", _task, "/crew/company/tasks"), ("deal", _deal, "/crew/company/deals"), ("stopped", _stopped, "/crew/past/stopped"),
    ("job", check_job.look, "/crew/jobs"),
):  # fmt: skip
    KINDS[word] = Kind(look_, reads)


# -- what waited on its own page only ----------------------------------------------------------------------

MOST = 60
PLAN_BARE, PLAN_NONE = "A change to the plan", ("nothing", "not fixed yet")  # the plan's own words for no title and no value


def more(at: At) -> dict[str, Any]:
    """For Home's one list: what no other part puts there. The first ones of each kind, and how many there are in all."""
    out: list[dict[str, Any]] = []
    total = 0

    def add(kind: str, found: Sequence[Mapping[str, Any]], n: int) -> None:
        nonlocal total
        total += n
        out.extend({"order": 2, "kind": kind, **x} for x in found)

    def part(kind: str, read: Any) -> None:
        if not may_read(at.me, KINDS[kind].reads):
            return
        try:
            add(kind, *read())
        except (sqlite3.Error, BrainError, DocError, tables_store.TableError, apps.AppError, company.CompanyError, OutputError) as exc:
            lost.append({"table": "Suggestions in tables", "doc": "Suggestions in docs", "skill": "Changes to skills", "plan": "The plan", "orders": "Netie's instructions", "app": "Pages to ship", "trail": "Jobs"}[kind])
            log.warning("check: %s could not be listed: %s", kind, type(exc).__name__)

    lost: list[str] = []

    def tables() -> tuple[list[dict[str, Any]], int]:
        store = tables_store.current()
        got = store.all("SELECT MIN(s.id) AS id, s.table_id, s.who, s.at, s.why, COUNT(*) AS n, t.name FROM suggestions s JOIN tables t ON t.id = s.table_id WHERE s.state = 'waiting' AND t.gone_at IS NULL GROUP BY s.table_id, s.who, s.at, s.why ORDER BY MIN(s.id)")
        return [{"ref": f"table/{r['table_id']}/{r['id']}", "say": f"{some(r['n'], 'change')} to {r['name']}", "line": f"{name(r['who'])}: {r['why']}", "who": r["who"], "at": r["at"], "open": f"tables/{r['table_id']}"} for r in got[:MOST]], len(got)

    def docs() -> tuple[list[dict[str, Any]], int]:
        with docs_store.current().db() as db:
            got = db.execute("SELECT c.group_id, c.doc_id, c.who, c.at, c.why, COUNT(*) AS n, d.title FROM changes c JOIN docs d ON d.id = c.doc_id WHERE c.state = 'waiting' AND d.gone_at IS NULL GROUP BY c.doc_id, c.group_id ORDER BY MIN(c.id)").fetchall()
        return [{"ref": f"doc/{r['doc_id']}/{r['group_id']}", "say": f"{some(r['n'], 'change')} to {r['title'] or docs_store.UNTITLED}", "line": f"{name(r['who'])}: {r['why']}", "who": r["who"], "at": r["at"], "open": f"docs/{r['doc_id']}"} for r in got[:MOST]], len(got)

    def skills() -> tuple[list[dict[str, Any]], int]:
        got = skills_store.current().rows("SELECT p.id, p.skill_id, p.by, p.why, p.at, s.parts FROM proposals p JOIN skills s ON s.id = p.skill_id WHERE p.state = 'waiting' AND p.only_for IN ('', ?) AND s.owner IN ('', ?) AND s.gone_at IS NULL ORDER BY p.at", (at.me.id, at.me.id))
        return [{"ref": f"skill/{r['skill_id']}/{r['id']}", "say": f"A change to the skill {json.loads(r['parts']).get('title') or ''}".strip(), "line": f"{name(r['by'])}: {r['why']}", "who": r["by"], "at": r["at"], "open": f"skills/{r['skill_id']}"} for r in got[:MOST]], len(got)

    def plan() -> tuple[list[dict[str, Any]], int]:
        got = PlanBook(company.live).proposals()
        return [{"ref": f"plan/{r['id']}", "say": f"{PLAN_BARE}{': ' + r['title'] if r['title'] not in ('', PLAN_BARE) else ''}", "line": f"{name(r['made_by'])}: {r['why'] or 'no reason given'}", "who": r["made_by"], "at": r["made_at"], "open": "plan"} for r in reversed(got)], len(got)

    def orders() -> tuple[list[dict[str, Any]], int]:
        p = netie_loop.current().brain.instructions()["proposal"]
        return ([{"ref": f"orders/{p['version']}", "say": "Netie wants to change how it works", "line": some(len(p["changed"]), "line changes", "lines change"), "who": "Netie", "at": p["at"], "open": "netie/rules"}], 1) if p else ([], 0)

    def pages() -> tuple[list[dict[str, Any]], int]:
        if at.me.role == "viewer":
            return [], 0
        got = [a for a in apps.current().listing(at.me, limit=200)["items"] if (a["changed"] or a["live"] is None) and (a["mine"] or a["audience"] == apps.COMPANY)]
        return [{"ref": f"app/{a['id']}", "say": f"{a['title']} is ready to ship", "line": "Changed since it went live" if a["live"] else "Never shipped yet", "who": a["by"], "at": a["changed_at"], "open": f"apps/{a['id']}"} for a in got[:MOST]], len(got)

    def trails() -> tuple[list[dict[str, Any]], int]:
        got = [t for t in (campaign.shown(v) for v in trail.current().find(only_open=True, kind="campaign", limit=100) if v["state"] == trail.NEEDS_YOU) if t["ask"]]
        return [{"ref": f"trail/{t['id']}", "say": t["ask"]["question"], "line": t["title"], "who": t["who"], "at": t["changed_at"], "open": f"trail/{t['id']}", "order": 1} for t in got[:MOST]], len(got)

    for kind, read in (("table", tables), ("doc", docs), ("skill", skills), ("plan", plan), ("orders", orders), ("app", pages), ("trail", trails)):
        part(kind, read)
    return {"items": out, "total": total, "lost": lost}


# -- taking a yes back ---------------------------------------------------------------------------------------


def back(at: At, said: Mapping[str, Any]) -> dict[str, Any]:
    """The call that takes a yes back, looked up when it is asked for, or why there is none. Each is a route the thing has had."""
    kind, _, rest = str(said["ref"]).partition("/")
    first, _, _second = rest.partition("/")
    came, yes = said["came"], said["answer"] == "yes"
    if said["state"] == "back":
        return {"why": "This was taken back already."}
    if kind == "job":
        return check_job.back(at, rest, came, said["answer"])
    if kind == "task" and yes:
        got = (company.live.history(kind="tasks", record_id=rest, limit=1).get("items") or [None])[0]
        return {"call": call(f"/company/history/{got['id']}/undo")} if got and got.get("can_undo") else {"why": "The task was changed since, so open it to put it back."}
    if kind == "table" and yes and came.get("group"):
        return {"call": call(f"/tables/{first}/undo", {"group": came["group"]})}
    if kind == "doc" and yes and isinstance(came.get("version"), int):
        store = docs_store.current()
        try:
            if store.version(first)[0] != came["version"]:
                return {"why": "Somebody changed the doc since, so it is not put back from here. Its versions are on its own page."}
            old = store.versions(first)
        except DocError as exc:
            return {"why": str(exc)}
        return {"call": call(f"/docs/{first}/versions/{old[1]['id']}/restore")} if len(old) > 1 else {"why": "There is no version before this one."}
    if kind in {"event", "booking"} and came.get("change"):
        return {"call": call("/calendar/undo", {"change": came["change"]})}
    if kind == "plan" and yes and came.get("history_ids"):
        return {"call": call("/schedule/undo", {"history_ids": came["history_ids"]})}
    if kind == "skill" and yes and isinstance(came.get("version"), int):
        return {"call": call(f"/skills/{first}/undo", {"version": came["version"]})}
    if kind in {"mail", "draft"}:
        went = str(came.get("path") or "")
        if yes and came.get("send"):
            return {"call": call(f"/mail/sends/{came['send']}/undo")}
        if re.fullmatch(r"/mail/drafts/\d+/away", went):
            return {"call": call(went.removesuffix("away") + "back")}
        if re.fullmatch(r"/mail/threads/\d+/done", went):
            return {"call": call(went, {"yes": False})}
    if kind == "stock" and yes and came.get("moves"):
        moves = [int(m) for m in came["moves"]]
        return {"call": call(f"/stock/moves/{moves[0]}/right", {"key": f"check-{said['id']}"})} if len(moves) == 1 else {"why": f"These were {len(moves)} moves. Put them right one by one under Moves in the warehouse."}
    if kind == "app" and yes:
        a = apps.current().view(first, at.me)
        before = [v["n"] for v in a["versions"] if v["n"] < (a["live"] or 0)]
        return {"call": call(f"/apps/{first}/back", {"n": before[0]}) if before else call(f"/apps/{first}/close")}
    if kind == "orders" and yes:
        return {"call": call("/netie/instructions/undo/last")}
    if kind == "note" and yes and came.get("group"):
        return {"why": "It is written in the table. Open the table to change it."}
    return {"why": {"question": "Your answer went to the helper already. Write to it if you changed your mind.", "approval": "What was allowed was done already.", "computer": "What was sent cannot be called back.", "web": "What went out cannot be called back."}.get(kind, "A no cannot be taken back. Ask for it again." if not yes else "There is nothing to take back: nothing was sent, and the draft stays with your files.")}
