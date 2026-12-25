"""What a person wrote while the helper works: it waits as "Next" until the helper has read it, and until then it can be
changed, moved or taken back.

Nothing new is kept for this. A message waits for as long as it lies in the lead's mailbox (``a2a.Mailbox``). It is read
in the moment the lead takes it out, or begins a job with a history that has it (``runtime._read_now``). Both happen in
the event loop without a pause in between, and so does everything here: **call it from the loop, never from a thread**.
So a message is either read or taken back, never both, and whoever comes second is told.

After a stop, what waited still waits: a stop means that nothing more happens. ``go`` starts a job for it.
"""

from __future__ import annotations

import dataclasses
import json
import re
from typing import TYPE_CHECKING, Any

from CortexOS.crew import a2a, bots, questions, secret_mask

if TYPE_CHECKING:
    from CortexOS.crew.netie_brain import Person
    from CortexOS.crew.server import CrewApp

TEXT_CHARS = 8000
#: What the page puts under somebody's words: the files that came with them, and what they are about.
_TAIL = re.compile(r"\n\n(?:Files(?: added)?: [^\n]+|\(About [^\n]+\)).*$", re.S)
READ = "It has read this already."
NOT_YOURS = "Only the person who wrote this can change it."


class NextError(ValueError):
    """One plain sentence for the person, with the HTTP code to send."""

    def __init__(self, text: str, code: int = 409) -> None:
        super().__init__(text)
        self.code = code


class Next:
    def __init__(self, crew: CrewApp) -> None:
        self.crew, self.store = crew, crew.store
        self.data, self.asked = bots.BotStore(crew.store), questions.store_for(crew.settings.data_dir)

    def _waiting(self, space_id: str) -> list[tuple[dict[str, Any], list[a2a.Mailbox]]]:
        """Each message nobody has read, oldest first, with the boxes it lies in. One written to a helper of the lead
        lies in two, and is read as soon as one of them has read it."""
        lead = self.store.get_agent_by_name(space_id, "Manager")
        if lead is None:
            return []
        box, hidden = self.crew.runtime.switch.mailbox(lead["id"]), self.asked.answer_messages(space_id)
        out = []
        for env in box.snapshot():
            row = self.store.get_message(env.id) if env.kind == a2a.USER and env.id not in hidden else None
            if row is None or row["space_id"] != space_id:
                continue
            boxes = [box]
            if row["to_agent_id"] not in {None, lead["id"]}:
                boxes.append(self.crew.runtime.switch.mailbox(row["to_agent_id"]))
            if all(b.holds(env.id) for b in boxes):
                out.append((row, boxes))
        return out

    def rows(self, space_id: str) -> list[dict[str, Any]]:
        return [row for row, _boxes in self._waiting(space_id)]

    def _one(self, space_id: str, message_id: str, who: Person, *, own: bool) -> tuple[dict[str, Any], list[a2a.Mailbox]]:
        row, boxes = next(((r, b) for r, b in self._waiting(space_id) if r["id"] == message_id), (None, []))
        if row is None:
            kept = self.store.get_message(message_id)
            raise NextError(READ) if kept and kept["space_id"] == space_id else NextError("There is no message with that id.", 404)
        by = str((row["meta"] or {}).get("by") or "")
        if by and by != who.id and (own or who.role != "owner"):
            raise NextError(NOT_YOURS, 403)
        return row, boxes

    def _write(self, *changes: tuple[str, tuple[Any, ...]]) -> None:
        with self.store._lock:
            for sql, args in changes:
                self.store._db.execute(sql, args)
            self.store._db.commit()

    def _told(self, space_id: str) -> None:
        self.crew.bus.emit(space_id, "resync", {})  # every open window reads the chat again

    # -- what a person can do -----------------------------------------------------------

    def take_back(self, space_id: str, message_id: str, who: Person) -> None:
        """As if it had never been written: no helper reads it, and it is not in the chat."""
        _row, boxes = self._one(space_id, message_id, who, own=False)
        for box in boxes:
            box.remove(message_id)
        self._write(("DELETE FROM messages WHERE id = ?", (message_id,)))
        self._unlearn(space_id, message_id, who)
        self._told(space_id)

    def change(self, space_id: str, message_id: str, text: Any, who: Person) -> dict[str, Any]:
        """Other words in the same place. Files that came with it stay."""
        row, boxes = self._one(space_id, message_id, who, own=True)
        words = secret_mask.mask(bots._clean(text, "a message", TEXT_CHARS)).text  # as every message, before anything keeps it
        tail = _TAIL.search(row["content"] or "")
        whole = words + (tail[0] if tail else "")
        for box in boxes:
            box.put_in_place({env.id: dataclasses.replace(env, text=whole) for env in box.snapshot() if env.id == message_id})
        self._write(("UPDATE messages SET content = ? WHERE id = ?", (whole, message_id)))
        taught = self._unlearn(space_id, message_id, who, now=words)
        self._told(space_id)
        return {"id": message_id, "text": words, **taught}

    def order(self, space_id: str, ids: list[str]) -> None:
        """The same messages, read in another order. In the chat they stand in the order they are read."""
        waiting = self._waiting(space_id)
        if sorted(ids) != sorted(row["id"] for row, _ in waiting):
            raise NextError("One of these was read or taken back just now. This is the order now.")
        rows = {row["id"]: row for row, _ in waiting}
        places = [(row["seq"], row["created_at"]) for row, _ in waiting]  # oldest first, and that stays so
        put = {message_id: place for message_id, place in zip(ids, places, strict=True)}
        # A number may stand only once in a chat, so all of them step aside first.
        self._write(
            *(("UPDATE messages SET seq = -seq WHERE id = ?", (i,)) for i in rows),
            *(("UPDATE messages SET seq = ?, created_at = ? WHERE id = ?", (seq, at, i)) for i, (seq, at) in put.items()),
        )
        for box in {id(b): b for _, boxes in waiting for b in boxes}.values():
            here = {env.id: env for env in box.snapshot() if env.id in put}
            moved = [dataclasses.replace(here[i], seq=put[i][0]) for i in ids if i in here]
            box.put_in_place(dict(zip(here, moved, strict=True)))
        self._told(space_id)

    def go(self, space_id: str) -> str | None:
        """Read it now: after a stop, or when the job before it broke off. With nothing waiting, a job that broke off is
        tried again: it begins with the same words, so nobody has to say them twice."""
        runtime = self.crew.runtime
        run_id = runtime.read_waiting(space_id)
        last = next(iter(self.store.list_runs(space_id, 1)), None)
        if run_id is None and last and last["status"] == "failed" and not runtime._space_run.get(space_id):
            run_id = runtime._start_run(space_id, runtime.ensure_manager(space_id))
            runtime.run_writers[run_id].update(runtime.run_writers.get(last["id"]) or {""})  # the same words: whose they were, or nobody knows any more
        if run_id:
            runtime._note_writer(run_id)
        return run_id

    def ask(self, line: dict[str, Any]) -> str:
        """A line in the room of everyone that Netie stayed out of is given to it after all. It stays where it was said, and
        ``asked`` is the place in the talk where that happened."""
        runtime, space_id = self.crew.runtime, line["space_id"]
        lead = runtime.ensure_manager(space_id)
        meta = {**(line["meta"] or {}), "a2a": {"kind": a2a.USER, "from": "operator", "to": lead["name"]}, "asked": self.store.max_seq(space_id)}
        self._write(("UPDATE messages SET to_agent_id = ?, meta = ? WHERE id = ?", (lead["id"], json.dumps(meta), line["id"])))
        run_id = runtime._space_run.get(space_id)
        if run_id:  # no ``seq``: the job that runs has read past the place where this stands, and it was not told that it is for Netie
            runtime.switch.deliver(a2a.Envelope(id=line["id"], kind=a2a.USER, from_id="operator", from_name="operator", to_id=lead["id"], to_name=lead["name"], text=line["content"]))
        else:
            run_id = runtime._start_run(space_id, lead)
        runtime.note_authors(run_id, [line])
        runtime._note_writer(run_id)
        return str(run_id)

    # -- Netie's rooms: what a message taught goes with it ---------------------------------

    def _unlearn(self, space_id: str, message_id: str, who: Person, *, now: str = "") -> dict[str, Any]:
        room = self.data.room_of(space_id)
        if not room:
            return {}
        from CortexOS.crew import netie_brain, netie_loop

        loop = netie_loop.current()
        loop.brain.unsay(message_id, who)
        if not now:
            return {}
        private = room != netie_brain.COMPANY_ROOM
        loop.brain.heard(message_id, who, now, room=netie_brain.PRIVATE if private else netie_brain.COMPANY_ROOM, space_id=space_id)
        taught = loop.hear(message_id, who, now, private=private)
        return {"refused": taught["refused"]}
