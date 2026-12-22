"""The writing half of crew transcript compaction (#508).

``summarize.should_compact`` decides WHEN and WHICH turns, from ids and counts. This
module does the rest, in an order that can never lose a turn:

1. Read the rows above the current compaction floor and ask for a decision.
2. Take the row references ``rows_to_archive`` returns and re-read those exact rows
   from the store by id. If any is missing (the space was cleared mid-way), refuse.
3. Write every archived row, whole, to a JSONL file under
   ``spaces/<id>/archive/`` - temp file, fsync, atomic rename, then read it back and
   check the line count and the ids.
4. Only then record the floor (``CrewStore.add_compaction``). The history builders
   skip rows at or below it.

A crash after step 3 and before step 4 leaves an archive with no floor: the next
compaction writes a second archive of the same turns. A duplicate, never a hole.

Nothing is truncated (founder rule: answers are never cut off, full results are
stored). The workspace ``write`` helper caps files at 256 KB, so the archive path is
resolved through the same jail (:class:`SpaceWorkspace`) but written here, uncapped.
The archive sits beside the agent workspace, not inside it, so an agent's
``ws_write`` cannot rewrite the only durable record of the turns it dropped.

No model is called: compaction archives and points, it does not paraphrase. The
pointer turn the history builders add carries counts and the archive name only.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from CortexOS.crew import summarize
from CortexOS.crew.store import CrewStore
from CortexOS.crew.workspace import SpaceWorkspace

ARCHIVE_DIR = "archive"

#: Transcript token ceiling before old turns are archived. Read from
#: ``CREW_CONTEXT_BUDGET_TOKENS`` (crew/config.py is owned by the FreeRoute lane).
DEFAULT_BUDGET_TOKENS = 60_000
MIN_BUDGET_TOKENS = 1_000


def budget_tokens() -> int:
    """The configured budget; a bad value falls back to the default, never to 0."""
    raw = os.environ.get("CREW_CONTEXT_BUDGET_TOKENS", "").strip()
    try:
        value = int(raw) if raw else DEFAULT_BUDGET_TOKENS
    except ValueError:
        value = DEFAULT_BUDGET_TOKENS
    return max(MIN_BUDGET_TOKENS, value)


class CompactionError(RuntimeError):
    """The archive could not be proven complete; no floor was recorded."""


@dataclass(frozen=True)
class CompactionResult:
    decision: summarize.CompactionDecision
    #: Archive file name under ``spaces/<id>/archive/``; empty when nothing was written.
    archive: str = ""
    #: Floor after this call (unchanged when nothing was archived).
    floor: int = 0
    archived_ids: tuple[str, ...] = ()

    @property
    def wrote(self) -> bool:
        return bool(self.archive)


def archive_root(data_dir: Path, space_id: str) -> Path:
    return data_dir / "spaces" / space_id / ARCHIVE_DIR


def compact_space(
    store: CrewStore,
    data_dir: Path,
    space_id: str,
    *,
    budget: int,
    keep_tail: int = summarize.KEEP_TAIL,
) -> CompactionResult:
    """Archive the oldest droppable turns of a space when it is over ``budget``."""
    floor = store.compaction_floor(space_id)
    rows = _rows_above(store, space_id, floor)
    decision = summarize.should_compact(rows, budget, keep_tail=keep_tail)
    if not decision.should_compact:
        return CompactionResult(decision=decision, floor=floor)

    refs = summarize.rows_to_archive(rows, decision)
    ids = [str(ref["id"]) for ref in refs if ref.get("id")]
    if len(ids) != len(refs):
        raise CompactionError("a row chosen for archiving has no id; nothing archived")
    full = store.messages_by_ids(space_id, ids)
    if [str(r["id"]) for r in full] != ids:
        raise CompactionError(
            f"{len(ids)} rows chosen, {len(full)} still in the store; the transcript"
            " changed underneath compaction, nothing archived"
        )
    through_seq = int(full[-1]["seq"])
    if decision.through_seq is not None and decision.through_seq != through_seq:
        raise CompactionError(
            f"decision ends at seq {decision.through_seq}, store rows end at {through_seq};"
            " nothing archived"
        )

    first_seq = int(full[0]["seq"])
    ws = SpaceWorkspace(archive_root(data_dir, space_id))
    name = f"compaction-{first_seq:08d}-{through_seq:08d}-{os.urandom(3).hex()}.jsonl"
    path = ws.resolve(name)
    _write_jsonl(path, full)
    _verify(path, ids)

    store.add_compaction(
        space_id, through_seq=through_seq, dropped=len(full), archive=name
    )
    return CompactionResult(
        decision=decision, archive=name, floor=through_seq, archived_ids=tuple(ids)
    )


def pointer_turn(store: CrewStore, space_id: str) -> dict[str, Any] | None:
    """The one line a rebuilt history carries in place of archived turns."""
    rows = store.list_compactions(space_id)
    if not rows:
        return None
    dropped = sum(int(r["dropped"]) for r in rows)
    latest = rows[-1]
    return {
        "role": "user",
        "content": (
            f"[compacted] {dropped} earlier turn(s) of this space, through seq"
            f" {latest['through_seq']}, were archived to {ARCHIVE_DIR}/{latest['archive']}"
            f" ({len(rows)} archive file(s)). They are not shown here; ask the operator"
            " if you need something from them."
        ),
    }


def read_archive(data_dir: Path, space_id: str, name: str) -> list[dict[str, Any]]:
    """Archived rows, as written. For operators and tests; jailed like the writer."""
    path = SpaceWorkspace(archive_root(data_dir, space_id)).resolve(name)
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _rows_above(store: CrewStore, space_id: str, floor: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    after = floor
    while True:
        page = store.list_messages(space_id, after=after, limit=5000)
        out.extend(page)
        if len(page) < 5000:
            return out
        after = int(page[-1]["seq"])


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _verify(path: Path, ids: list[str]) -> None:
    with path.open(encoding="utf-8") as fh:
        got = [str(json.loads(line).get("id")) for line in fh if line.strip()]
    if got != ids:
        raise CompactionError(
            f"archive {path.name} holds {len(got)} rows, expected {len(ids)}; no floor set"
        )
