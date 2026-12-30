"""When a person is removed or may do less, every long-lived key that they made stops.

``signin.py`` calls this after the change. Care doors and linked laptops are also checked again each time they are
used, and booking and form links each time they are opened, so a file put back from a backup does not revive them.
Sessions, known browsers and invitation links live in ``signin.db`` and are ended there.

Standard library only. A file that is not there, or that is from before these columns, is left alone.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import closing
from pathlib import Path

log = logging.getLogger(__name__)


def _change(path: Path, sql: str, args: tuple[object, ...]) -> None:
    if not path.is_file():
        return
    try:
        with closing(sqlite3.connect(path, timeout=20)) as db, db:
            db.execute(sql, args)
    except sqlite3.OperationalError as exc:
        if "no such" not in str(exc):
            log.warning("%s: a key of a removed person could not be closed now (%s)", path.name, exc)


def shut(data_dir: Path, person_id: str, name: str, *, role: str | None = None) -> None:
    """``role`` is the new one, or None when the person is removed."""
    data_dir = Path(data_dir)
    if role != "owner" and (data_dir / "care.db").is_file():
        from CortexOS.crew import care

        care.CareStore(data_dir).shut_of(person_id, f"Netie shut this door: {name}, who opened it, is no longer an owner here.")
    from CortexOS.crew import signin  # it imports this module

    if role in (None, "viewer"):
        _change(data_dir / "laptop.db", "UPDATE laptops SET gone = ?, gone_by = ? WHERE owner = ? AND gone IS NULL",
                (time.time(), signin.named("person"), person_id))
        _change(data_dir / "laptop.db", "DELETE FROM codes WHERE owner = ?", (person_id,))
    if role is None:
        # A link made before Netie kept who switched it on is matched by who made the form or page.
        # Each further company keeps its forms and pages in a folder of its own.
        for folder in (data_dir, *(p for p in (data_dir / "companies").glob("*") if p.is_dir())):
            _change(folder / "docs.db", "UPDATE forms SET link = '' WHERE link_by = ? OR (link_by = '' AND made_by = ?)", (person_id, name))
            _change(folder / "calendar.db", "UPDATE pages SET link = '' WHERE host = ? OR link_by = ? OR (link_by = '' AND made_by = ?)",
                    (person_id, person_id, name))
