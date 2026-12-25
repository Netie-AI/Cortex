"""A face for each helper: which block it is cut from, its colour and its mark.

A face is chosen once, from the helper's id, and then kept: the same id has the same face on every
page and after a restart. Within one company two helpers get the same outline only when every
outline is taken, and then a mark sets them apart, so nobody is told apart by colour alone.
The drawing itself is in ``ui/co-bots.js`` (``Look.who``); its lists must match these.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from CortexOS.crew.store import CrewStore

OUTLINES = ("arch", "roof", "ears", "crown", "steps", "slope", "tab", "scoop", "waves", "chimney", "gate", "sail")
COLOURS = ("brick", "ochre", "moss", "sky", "blue", "violet", "rose", "clay", "slate", "jade")
MARKS = ("", "belt", "pocket", "sash")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_faces (
    id TEXT PRIMARY KEY,
    outline TEXT NOT NULL,
    colour TEXT NOT NULL,
    mark TEXT NOT NULL DEFAULT ''
);
"""


def number(text: str) -> int:
    """FNV-1a, 32 bits: small, the same in Python and in the page."""
    out = 0x811C9DC5
    for byte in text.encode("utf-8"):
        out = ((out ^ byte) * 0x01000193) & 0xFFFFFFFF
    return out


def draw(helper_id: str, taken: Iterable[dict[str, str]] = ()) -> dict[str, str]:
    """The face for an id, beside the faces that are there already."""
    n, rows = number(helper_id), list(taken)

    def free(names: tuple[str, ...], key: str, start: int) -> str:
        used = [r[key] for r in rows]
        around = [names[(start + k) % len(names)] for k in range(len(names))]
        return min(around, key=used.count)  # the first of the least used ones, walking on from the id's own

    outline = free(OUTLINES, "outline", n % len(OUTLINES))
    colour = free(COLOURS, "colour", (n >> 8) % len(COLOURS))
    same = [r["mark"] for r in rows if r["outline"] == outline]
    mark = min(MARKS, key=same.count)
    return {"outline": outline, "colour": colour, "mark": mark}


class Faces:
    """The faces already given, in the crew.db connection ``CrewStore`` owns."""

    def __init__(self, store: CrewStore) -> None:
        self.store = store
        with store._lock:
            store._db.executescript(_SCHEMA)

    def of(self, ids: Iterable[str]) -> dict[str, dict[str, str]]:
        """A face for every id, oldest first. New ones are chosen beside the others and kept."""
        with self.store._lock:
            rows: list[dict[str, Any]] = [dict(r) for r in self.store._db.execute("SELECT * FROM bot_faces")]
            have = {r["id"]: {k: r[k] for k in ("outline", "colour", "mark")} for r in rows}
            wanted = list(dict.fromkeys(ids))
            # Those who left give their outline back, so a small company always has different ones.
            here = [have[i] for i in wanted if i in have]
            new = [i for i in wanted if i not in have]
            for helper_id in new:
                have[helper_id] = draw(helper_id, here)
                here.append(have[helper_id])
                self.store._db.execute(
                    "INSERT INTO bot_faces (id, outline, colour, mark) VALUES (?, ?, ?, ?)",
                    (helper_id, *have[helper_id].values()),
                )
            if new:
                self.store._db.commit()
        return {i: have[i] for i in wanted}
