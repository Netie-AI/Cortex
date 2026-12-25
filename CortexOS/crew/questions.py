"""A question a helper asks the person, answered by pressing a choice.

The helper calls ``ask_person`` with two to four choices. The question is written down here and shown
in the chat and on Home. The tool does not wait: the helper finishes what it can, and the answer comes
back to it as the person's next message. So a question outlives a restart, and nothing hangs on it.

An answer is only an answer. It is not an approval, and nothing here touches the approvals: a tool that
needs a yes still shows its own card, whatever was pressed here.

One kind of question is not a helper's: ``share``. Our own code asks it (``shared.py``) before something from a
private thread goes where the company sees it. It carries the call that waits, and a yes does exactly that call,
once. ``ask_person`` has no way to make one, whatever a helper writes in its question.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import threading
import uuid
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from CortexOS.crew import activity, bots, companies, effects, sqlite_columns
from CortexOS.crew.activity_routes import customer_gate, json_object

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

ASK = "ask_person"
TOOL_NAMES = frozenset({ASK})
QUESTION_CHARS = 300
LABEL_CHARS = 60
HINT_CHARS = 140
OTHER_CHARS = 1000
MOST_OPEN = 3
MOST_SHARES = 10
SHARE_YES, SHARE_NO = "1", "2"

SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": ASK,
        "description": (
            "Ask the person one question with two to four choices they can press. Use it only when the choice "
            "changes the work and you cannot find the answer yourself. Do not use it to ask for permission, and never "
            "for a password, a code or a key. The answer comes back as the person's next message: do what does not "
            "depend on it, then finish with one short line that says what you asked."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "One plain question, without the choices in it."},
                "options": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "description": "A few words, as on a button."},
                            "hint": {"type": "string", "description": "What happens with this choice. May be left out."},
                        },
                        "required": ["label"],
                    },
                },
                "many": {"type": "boolean", "description": "True when more than one choice may be right."},
                "other": {"type": "boolean", "description": "True when the person may write an answer of their own."},
            },
            "required": ["question", "options"],
        },
    },
}
effects.stays(ASK)  # it only asks: crew/effects.py

_SECRET = re.compile(
    r"\b(pass\s?-?(?:word|code|phrase)|passwd|kata\s?laluan|otp|one[\s-]time code|cvv|cvc|pin (?:code|number)|"
    r"api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|private[\s_-]?key|card number)\b",
    re.I,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL,
    question TEXT NOT NULL,
    options TEXT NOT NULL,
    many INTEGER NOT NULL,
    other INTEGER NOT NULL,
    after_seq INTEGER NOT NULL DEFAULT 0,
    asked_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open',
    picks TEXT NOT NULL DEFAULT '[]',
    words TEXT NOT NULL DEFAULT '',
    answered_at TEXT,
    answered_by TEXT NOT NULL DEFAULT '',
    message_id TEXT NOT NULL DEFAULT '',
    shows TEXT NOT NULL DEFAULT '[]',
    act TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_questions_space ON questions (space_id, asked_at);
CREATE INDEX IF NOT EXISTS idx_questions_open ON questions (state);
"""


class QuestionError(ValueError):
    """Bad input, or too late. One plain sentence for whoever asked."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


def _line(value: Any, limit: int) -> str:
    return " ".join(str(value if value is not None else "").split())[: limit + 1]


def _checked(args: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    question = _line(args.get("question"), QUESTION_CHARS)
    if not question:
        raise QuestionError("write the question")
    if len(question) > QUESTION_CHARS:
        raise QuestionError(f"keep the question under {QUESTION_CHARS} characters")
    given = args.get("options")
    if not isinstance(given, list) or not 2 <= len(given) <= 4:
        raise QuestionError("give two to four options")
    out: list[dict[str, str]] = []
    for n, raw in enumerate(given, 1):
        row = raw if isinstance(raw, dict) else {"label": raw}
        label, hint = _line(row.get("label"), LABEL_CHARS), _line(row.get("hint"), HINT_CHARS)
        if not label or len(label) > LABEL_CHARS or len(hint) > HINT_CHARS:
            raise QuestionError(f"each option needs a label of at most {LABEL_CHARS} characters and a hint of at most {HINT_CHARS}")
        out.append({"id": str(n), "label": label, "hint": hint})
    if len({o["label"].lower() for o in out}) != len(out):
        raise QuestionError("two options say the same")
    if _SECRET.search(question + " " + " ".join(o["label"] for o in out)):
        raise QuestionError("never ask for a password, a code or a key in a chat. The person puts those in the Vault")
    return question, out


class QuestionStore:
    """One SQLite file. A row is written once by the helper and answered once by a person."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as db, db:
            db.executescript(_SCHEMA)
            for column, first in (("shows", "'[]'"), ("act", "''"), ("result", "''")):  # a file from an earlier build
                sqlite_columns.add(db, "questions", column, f"TEXT NOT NULL DEFAULT {first}")

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _public(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["options"], out["picks"] = json.loads(out["options"]), json.loads(out["picks"])
        out["many"], out["other"] = bool(out["many"]), bool(out["other"])
        out["told"] = bool(out.pop("message_id"))
        out["shows"], out["result"] = json.loads(out["shows"]), json.loads(out["result"] or "null")
        out["kind"] = "share" if out.pop("act") else "ask"  # the call itself stays here; ``shows`` is all of it in words
        return out

    def rows(self, where: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
        with closing(self._open()) as db:
            return [self._public(r) for r in db.execute(f"SELECT * FROM questions WHERE {where} ORDER BY asked_at, rowid", args)]

    def get(self, question_id: str) -> dict[str, Any]:
        found = self.rows("id = ?", (question_id,))
        if not found:
            raise QuestionError("There is no question with that id.", 404)
        return found[0]

    def of(self, space_id: str) -> list[dict[str, Any]]:
        return self.rows("space_id = ?", (space_id,))

    def waiting(self) -> list[dict[str, Any]]:
        """Open, or answered while the helper could not be told yet."""
        return self.rows("(state = 'open' OR (state != 'open' AND message_id = '')) AND company IN ('', ?)", (companies.current(),))

    def answer_messages(self, space_id: str) -> set[str]:
        """The messages that only repeat an answer the card already shows."""
        with closing(self._open()) as db:
            return {r[0] for r in db.execute("SELECT message_id FROM questions WHERE space_id = ? AND message_id != ''", (space_id,))}

    def ask(self, space_id: str, who: str, args: dict[str, Any], *, after_seq: int = 0) -> dict[str, Any]:
        question, options = _checked(args)
        with self.lock, closing(self._open()) as db, db:
            still = [r["question"] for r in db.execute("SELECT question FROM questions WHERE space_id = ? AND state = 'open' AND act = ''", (space_id,))]
            if question.lower() in {q.lower() for q in still}:
                raise QuestionError("you asked that already and the person has not answered yet")
            if len(still) >= MOST_OPEN:
                raise QuestionError(f"{MOST_OPEN} questions are waiting already. Wait for an answer first")
            question_id = uuid.uuid4().hex[:16]
            db.execute(
                "INSERT INTO questions (id, space_id, company, who, question, options, many, other, after_seq, asked_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (question_id, space_id, companies.current(), who[:80], question, json.dumps(options), int(args.get("many") is True),
                 int(args.get("other") is True), after_seq, activity.now()),
            )
        return self.get(question_id)

    def share(self, space_id: str, who: str, what: str, shows: list[dict[str, str]], act: dict[str, Any], *, after_seq: int = 0) -> dict[str, Any]:
        """Our own question before something private is put where the company sees it. ``act`` is the call that waits for the yes."""
        call = json.dumps(act, ensure_ascii=False, sort_keys=True)
        options = [{"id": SHARE_YES, "label": "Put it there", "hint": "Exactly what is shown here."}, {"id": SHARE_NO, "label": "Keep it here", "hint": "Nobody else sees it."}]
        with self.lock, closing(self._open()) as db, db:
            still = [r["act"] for r in db.execute("SELECT act FROM questions WHERE space_id = ? AND state = 'open' AND act != ''", (space_id,))]
            if call in still:
                raise QuestionError("you asked for that already and the person has not answered yet")
            if len(still) >= MOST_SHARES:
                raise QuestionError(f"{MOST_SHARES} things wait for the person's yes already. Wait for an answer first")
            question_id = uuid.uuid4().hex[:16]
            db.execute(
                "INSERT INTO questions (id, space_id, company, who, question, options, many, other, after_seq, asked_at, shows, act) VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)",
                (question_id, space_id, companies.current(), who[:80], f"Everybody in the company will see this: {what}. Put it there?", json.dumps(options), after_seq, activity.now(), json.dumps(shows, ensure_ascii=False), call),
            )
        return self.get(question_id)

    def call(self, question_id: str) -> dict[str, Any] | None:
        """The call that waits behind a ``share`` question."""
        with closing(self._open()) as db:
            row = db.execute("SELECT act FROM questions WHERE id = ?", (question_id,)).fetchone()
        return json.loads(row["act"]) if row and row["act"] else None

    def did(self, question_id: str, ok: bool, text: str) -> None:
        with self.lock, closing(self._open()) as db, db:
            db.execute("UPDATE questions SET result = ? WHERE id = ?", (json.dumps({"ok": ok, "text": text}, ensure_ascii=False), question_id))

    def answer(self, question_id: str, picks: Any, words: Any, who: str, *, skip: bool = False) -> dict[str, Any]:
        """Once. The second press, from this window or another one, is told that it was answered."""
        row = self.get(question_id)
        chosen = [str(p) for p in picks] if isinstance(picks, list) else []
        text = str(words or "").strip()
        if not skip:
            known = {o["id"] for o in row["options"]}
            if len(set(chosen)) != len(chosen) or not set(chosen) <= known:
                raise QuestionError("That is not one of the choices.")
            if text and not row["other"]:
                raise QuestionError("Please press one of the choices. This question takes no other answer.")
            if len(text) > OTHER_CHARS:
                raise QuestionError(f"Please keep your answer under {OTHER_CHARS:,} characters.")
            if not chosen and not text:
                raise QuestionError("Please press a choice first.")
            if not row["many"] and len(chosen) + bool(text) > 1:
                raise QuestionError("Please press only one choice.")
        with self.lock, closing(self._open()) as db, db:
            taken = db.execute(
                "UPDATE questions SET state = ?, picks = ?, words = ?, answered_at = ?, answered_by = ? WHERE id = ? AND state = 'open'",
                ("skipped" if skip else "answered", json.dumps([] if skip else chosen), "" if skip else text, activity.now(), who[:80], question_id),
            ).rowcount
        if not taken:
            raise QuestionError("This was answered already.", 409)
        return self.get(question_id)

    def told(self, question_id: str, message_id: str) -> None:
        with self.lock, closing(self._open()) as db, db:
            db.execute("UPDATE questions SET message_id = ? WHERE id = ? AND message_id = ''", (message_id, question_id))


def answer_words(row: dict[str, Any]) -> str:
    """What the helper is told. Only the helper's own question, its own labels and the person's words."""
    if row["kind"] == "share":
        if row["state"] == "skipped" or SHARE_YES not in row["picks"]:
            return "No, keep that in this thread. Nobody else sees it."
        if row["result"] is None:
            return "I said yes, but it is not known if it was put there. Look before you ask for it again."
        return "Yes, put it there. " + ("It is there now." if row["result"]["ok"] else "But it did not work: " + row["result"]["text"])
    if row["state"] == "skipped":
        return f'About your question "{row["question"]}": I am skipping it. Go on without an answer, or leave that part out and say so.'
    said = [o["label"] for o in row["options"] if o["id"] in row["picks"]] + ([row["words"]] if row["words"] else [])
    return f'My answer to "{row["question"]}": {", ".join(said)}'


_open: dict[Path, QuestionStore] = {}


def store_for(data_dir: Path) -> QuestionStore:
    path = Path(data_dir) / "questions.db"
    if path not in _open:
        _open[path] = QuestionStore(path)
    return _open[path]


def run_tool(crew: CrewApp, space_id: str, who: str, args: Any) -> str:
    """The helper's side. It learns that the question is on the screen, never an answer."""
    if not bots.customer_mode():
        return "DENIED: there is no tool with that name"
    try:
        row = store_for(crew.settings.data_dir).ask(space_id, who, args if isinstance(args, dict) else {}, after_seq=crew.store.max_seq(space_id))
    except QuestionError as exc:
        return f"DENIED: {exc}."
    crew.bus.emit(space_id, "question", {"id": row["id"]})
    return (
        "ASKED: the question is on the person's screen. Nothing is answered yet, and this is not a permission. "
        "Finish now with one short line. The answer comes as their next message."
    )


def asker(crew: CrewApp, space_id: str, who: str) -> dict[str, Any]:
    """Who gets the answer to what ``who`` asked. In a chat that is the one who leads it. In a job nobody leads but code, so it is the
    helper that asked."""
    from CortexOS.crew.team_room import shown_name

    if bots.BotStore(crew.store).page_of(space_id):
        name = shown_name(who.removeprefix("helper:"))
        if (found := next((a for a in crew.store.list_agents(space_id) if shown_name(a["name"]) == name), None)) is not None:
            return found
    return crew.runtime.ensure_manager(space_id)


# -- routes -----------------------------------------------------------------------


def build_questions_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/questions", dependencies=[Depends(customer_gate)])
    data = bots.BotStore(crew.store)
    kept = store_for(crew.settings.data_dir)

    def me() -> Any:
        from CortexOS.crew.netie_routes import person

        return person()

    def mine(row: dict[str, Any]) -> bool:
        """A private thread is its owner's. A chat that was put away asks nothing."""
        space = crew.store.get_space(row["space_id"])
        return bool(space) and not space["archived"] and data.room_of(row["space_id"]) in {"", "company", me().id}

    def where(space_id: str) -> str:
        """The page that holds this chat: a helper's own, Netie's room, a private thread with Netie, or the job it was asked in."""
        if page := data.page_of(space_id):
            return page
        room = data.room_of(space_id)
        return f"messages/{space_id}" if not room else "netie" if room == "company" else f"netie/t/{space_id}"

    def one(question_id: str) -> dict[str, Any]:
        row = kept.get(question_id)
        if not mine(row) or row["company"] not in {"", companies.current()}:
            raise QuestionError("There is no question with that id.", 404)
        return row

    async def tell(row: dict[str, Any]) -> dict[str, Any]:
        """Give the answer to the helper as the person's own message, so it goes on from there."""
        space, text = row["space_id"], answer_words(row)
        # What a press says is not something the person wrote, so nothing in it teaches Netie anything.
        own = text if row["kind"] == "ask" else "Yes." if SHARE_YES in row["picks"] else "No."
        person, room = me(), data.room_of(row["space_id"])
        before = crew.store.max_seq(space)
        got = await crew.runtime.on_user_message(space, text, to_agent=asker(crew, space, row["who"]))
        message = next((m for m in crew.store.list_messages(space, after=before) if m["role"] == "user"), None)
        if room and message:
            from CortexOS.crew import netie_loop

            netie_loop.current().brain.heard(message["id"], person, own, room="company" if room == "company" else "private", space_id=space)
        problem = "Your answer is kept, but the helper could not be told: no AI model is connected." if got.get("error") else ""
        if message and not problem:
            kept.told(row["id"], message["id"])
        crew.bus.emit(space, "question", {"id": row["id"]})
        return {**kept.get(row["id"]), "problem": problem}

    @router.get("")
    def waiting() -> list[dict[str, Any]]:
        return [{**r, "go": where(r["space_id"])} for r in kept.waiting() if mine(r)]

    async def put_there(row: dict[str, Any]) -> None:
        """The yes to a ``share`` question: do the call that was shown, once, and write down what came of it."""
        from CortexOS.crew import company_app, shared

        call = kept.call(row["id"])
        if call is None:
            return
        lead = crew.runtime.ensure_manager(row["space_id"])
        text = await asyncio.to_thread(shared.act, call, row["space_id"], me().id, company_app._do)
        ok = not text.startswith(("DENIED", "NO ANSWER", "TOOL ERROR"))
        said = crew.store.add_message(row["space_id"], "tool", text[:4000], agent_id=lead["id"], meta={"tool": call["tool"], "args": call["args"]})
        crew.bus.emit(row["space_id"], "message", {"message": said})
        kept.did(row["id"], ok, "" if ok else text.removeprefix("DENIED:").strip().split("\n")[0][:300])

    @router.post("/{question_id}/answer")
    async def answer(question_id: str, request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        try:
            picks = [str(p) for p in body["picks"]] if isinstance(body.get("picks"), list) else body.get("picks")
            if one(question_id)["kind"] == "share" and SHARE_YES in (picks or []) and body.get("skip") is not True:
                from CortexOS.crew.mail_routes import hand

                hand(request)  # like Send: a press of this person on this page, and not while a helper moves the mouse
            row = kept.answer(question_id, picks, body.get("other"), me().name, skip=body.get("skip") is True)
        except QuestionError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        hidden = data.room_of(row["space_id"]) not in {"", "company"}
        activity.record("person", "answered a question", "a private thread" if hidden else row["who"], "ok", {})  # who asked, never what was said
        if row["kind"] == "share" and SHARE_YES in row["picks"]:
            await put_there(row)
            row = kept.get(question_id)
        return await tell(row)

    @router.post("/{question_id}/tell")
    async def tell_again(question_id: str) -> dict[str, Any]:
        try:
            row = one(question_id)
        except QuestionError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        if row["state"] == "open" or row["told"]:
            raise HTTPException(409, "There is nothing left to tell.")
        return await tell(row)

    return router
