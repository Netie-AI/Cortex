"""What the one search reads from parts that know nothing about it: the company record, the files and the chats.

Each is asked for what is new since last time (``FindIndex.follow``), so no other part needs a
change to be found. Who may see a message is asked again when it is about to be shown: a private thread
belongs to one person, and a chat that was cleared or put away is not found at all.
"""

from __future__ import annotations

import html
import io
import json
import re
import zipfile
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from CortexOS.crew import companies, company, find_index, gather_read, outputs
from CortexOS.crew.bots import BotStore, page_of_chat

if TYPE_CHECKING:
    from CortexOS.crew.docs_files import Files
    from CortexOS.crew.store import CrewStore

BATCH = 400
KINDS = {"accounts": "customer", "people": "person", "deals": "deal", "tasks": "task", "projects": "project", "notes": "note"}
PLACES = {"accounts": "Customers", "people": "Person", "deals": "Deals", "tasks": "Tasks", "projects": "Plan", "notes": "Note"}
OPEN_ROOMS = {"", "company"}
BELONGS = (("account_id", "accounts"), ("deal_id", "deals"), ("project_id", "projects"))


def _now(cursor: str, **first: Any) -> dict[str, Any]:
    try:
        return {**first, **json.loads(cursor)} if cursor else first
    except ValueError:
        return first


def records(cursor: str) -> find_index.Batch:
    """Customers, people, deals, tasks, projects and notes, by the record's own history."""
    store = company.default_store()
    at = _now(cursor, store=store.store_id, n=0)
    if at["store"] != store.store_id:
        at = {"store": store.store_id, "n": 0}
    rows = store._all("SELECT id, kind, record_id FROM history WHERE id > ? ORDER BY id LIMIT ?", (at["n"], BATCH))
    fresh, gone = [], []
    names: dict[str, str] = {}

    def customer(rid: str | None) -> str:
        if rid and rid not in names:
            names[rid] = str(store._get("accounts", rid, deleted=True)["name"])
        return names.get(rid or "", "")

    for kind, rid in dict.fromkeys((r["kind"], r["record_id"]) for r in rows):
        row = store._get(kind, rid, deleted=True)
        if row["deleted_at"]:
            gone.append((KINDS[kind], rid))
            continue
        words = [str(row[n]) for n, f in company.KINDS[kind].items() if f.type in {"line", "text", "email", "web", "money", "date"} and row.get(n) and n not in {"name", "title", "source"}]
        phone = re.sub(r"\D", "", str(row.get("phone") or ""))
        whose = customer(row.get("account_id"))
        title = str(row.get("name") or row.get("title") or str(row.get("text") or "").split("\n")[0][:120])
        go = {"accounts": f"customers/{rid}", "projects": f"plan?project={rid}"}.get(kind) or f"thing/{kind}/{rid}"
        fresh.append({
            "kind": KINDS[kind], "id": rid, "title": title, "text": "\n".join([*words, whose, rid, phone]).strip(),
            "where": PLACES[kind] + (f", {whose}" if whose else ""), "go": go, "at": row["updated_at"],
            "of": [f"{to}/{row[k]}" for k, to in BELONGS if row.get(k)], "said": [f"tasks/{t}" for t in row.get("blocked_by") or ()],
        })  # fmt: skip
    at["n"] = rows[-1]["id"] if rows else at["n"]
    return fresh, gone, json.dumps(at), len(rows) == BATCH


def docs_again(files: Files) -> find_index.Source:
    """Docs put themselves in the index when they change. An index that has to be read once more gets them all from here."""

    def source(cursor: str) -> find_index.Batch:
        if cursor == "done":
            return [], [], cursor, False
        from CortexOS.crew import docs_store

        with files.docs.db() as db:
            rows = db.execute("SELECT rowid AS n, * FROM docs WHERE rowid > ? AND gone_at IS NULL ORDER BY rowid LIMIT 50", (int(cursor or 0),)).fetchall()
        return [docs_store.findable(r) for r in rows], [], str(rows[-1]["n"]) if len(rows) == 50 else "done", len(rows) == 50

    return source


def slides_in(data: bytes) -> tuple[list[str], str]:
    """(the words of each slide, why there are none). Each paragraph is a line of its own."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            slides = [i for i in pack.infolist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", i.filename)]
            if sum(i.file_size for i in slides) > 30_000_000:
                return [], "Too large to read the words in it."
            slides.sort(key=lambda i: int(re.sub(r"\D", "", i.filename)))
            raw = [pack.read(i).decode("utf-8", "replace") for i in slides]
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return [], "This file is damaged and could not be read."
    pages = []
    for page in raw:
        lines = ("".join(re.findall(r"<a:t(?:\s[^>]*)?>([^<]*)</a:t>", para)).strip() for para in re.findall(r"<a:p\b.*?</a:p>", page, re.S))
        pages.append(html.unescape("\n".join(x for x in lines if x)))
    return pages, ""


def words_in(name: str, data: bytes) -> tuple[str, str]:
    """(the words in a file, why there are none). The reading itself is ``gather_read``'s, with its limits."""
    if name.lower().endswith((".pptx", ".pptm")):
        pages, why = slides_in(data)
        return "\n".join(pages), why
    try:
        got = gather_read.read(name, data)
    except gather_read.ReadError as exc:
        return "", str(exc)
    lines = [got.text, *(child for child, _ in got.children)]
    left = find_index.MAX_TEXT
    for sheet in got.sheets:
        lines.append(sheet.name)
        for row in sheet.rows:
            line = " ".join(str(c) for c in row if c not in (None, ""))
            left -= len(line)
            if left < 0:
                break
            lines.append(line)
    return "\n".join(filter(None, lines)), ""


def made_files(cursor: str) -> find_index.Batch:
    service = outputs.current()
    at = _now(cursor, root=str(service.root), n=0)
    if at["root"] != str(service.root):
        at = {"root": str(service.root), "n": 0}
    with service._db() as db:
        rows = db.execute("SELECT rowid AS n, * FROM files WHERE rowid > ? ORDER BY rowid LIMIT 20", (at["n"],)).fetchall()
    fresh = []
    for r in rows:
        try:
            words = words_in(r["name"], service.path(r["id"]).read_bytes())[0]
        except (outputs.OutputError, OSError):
            words = ""
        fresh.append({"kind": "file", "id": f"made-{r['id']}", "title": r["name"], "text": words, "where": "Files", "go": "docs/files?q=" + r["name"], "at": r["created_at"], "who_may_see": [r["private_to"]] if r["private_to"] else None})
    at["n"] = rows[-1]["n"] if rows else at["n"]
    return fresh, [], json.dumps(at), len(rows) == 20


def file_still(hit: Mapping[str, Any], person: str) -> bool:
    """A file made in a private thread is its owner's, also when an earlier build put it in the index for everybody."""
    made = str(hit["id"])
    return not made.startswith("made-") or outputs.current().seen_by(made[5:], person)


def gathered_files(gathered: Callable[[], Any]) -> find_index.Source:
    def source(cursor: str) -> find_index.Batch:
        store = gathered()
        at = _now(cursor, n=0)
        if store is None:
            return [], [], cursor, False
        with store._db() as db:
            rows = db.execute("SELECT n, id, name, text, created FROM sources WHERE n > ? ORDER BY n LIMIT 50", (at["n"],)).fetchall()
        fresh = [{"kind": "file", "id": f"set-{r['id']}", "title": r["name"], "text": r["text"], "where": "Files, from Set up", "go": "docs/files?q=" + r["name"], "at": r["created"]} for r in rows]
        at["n"] = rows[-1]["n"] if rows else at["n"]
        return fresh, [], json.dumps(at), len(rows) == 50

    return source


def messages(store: CrewStore) -> tuple[find_index.Source, find_index.Still]:
    chats = BotStore(store)

    def may_see(space_id: str, person: str) -> bool:
        space = store.get_space(space_id)
        room = chats.room_of(space_id)
        return bool(space) and not space["archived"] and (room in OPEN_ROOMS or room == person) and companies.is_open(store, space_id)  # type: ignore[index]

    def source(cursor: str) -> find_index.Batch:
        at = _now(cursor, n=0, id="")
        with store._lock:
            if at["n"] and store._db.execute("SELECT 1 FROM messages WHERE rowid = ? AND id = ?", (at["n"], at["id"])).fetchone() is None:
                at = {"n": 0, "id": ""}  # a chat was cleared and its numbers are used again
            rows = store._db.execute(
                "SELECT m.rowid AS n, m.id, m.space_id, m.role, m.content, m.created_at, s.title, COALESCE(p.room, '') AS room, COALESCE(p.page, '') AS page, COALESCE(p.own, '') AS own FROM messages m"
                " JOIN spaces s ON s.id = m.space_id LEFT JOIN bot_profiles p ON p.space_id = m.space_id WHERE m.rowid > ? ORDER BY m.rowid LIMIT ?",
                (at["n"], BATCH),
            ).fetchall()
        fresh = []
        for r in rows:
            if r["role"] not in {"user", "assistant"} or not str(r["content"]).strip() or r["page"]:  # helpers at work on a job are no chat
                continue
            private = r["room"] not in OPEN_ROOMS
            place = "Private thread with Netie" if private and not r["own"] else "Message to Netie" if r["room"] else f"Message in {r['title']}"
            fresh.append({
                "kind": "message", "id": r["id"], "title": "", "text": r["content"], "where": place, "at": r["created_at"],
                "who_may_see": [r["room"]] if private else None, "go": page_of_chat(r["space_id"], dict(r)) if r["room"] else f"helpers/{r['space_id']}",
            })  # fmt: skip
        if rows:
            at = {"n": rows[-1]["n"], "id": rows[-1]["id"]}
        return fresh, [], json.dumps(at), len(rows) == BATCH

    def still(hit: Mapping[str, Any], person: str) -> bool:
        got = store.get_message(str(hit["id"]))
        return got is not None and may_see(got["space_id"], person)

    return source, still


def connect(index: find_index.FindIndex, store: CrewStore | None, files: Files, gathered: Callable[[], Any] | None = None) -> None:
    """Everything that is found without calling ``find_index.add`` itself."""
    index.follow("records", records)
    index.follow("made", made_files, "file", file_still)
    index.follow("docs", docs_again(files))
    if gathered is not None:
        index.follow("gathered", gathered_files(gathered))
    if store is not None:
        source, still = messages(store)
        index.follow("messages", source, "message", still)
