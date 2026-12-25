"""A column that an older file does not have yet, added once although two may come at the same moment.

The first start of a new build is when a route and a clock in another thread open the same old file together. Both see that
the column is missing, both add it, and the second one used to stop the start.
"""

from __future__ import annotations

import sqlite3


def has(db: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in db.execute(f"PRAGMA table_info({table})"))


def add(db: sqlite3.Connection, table: str, column: str, kind: str) -> bool:
    """Whether it was this call that added it."""
    if has(db, table, column):
        return False
    try:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    except sqlite3.OperationalError:
        if has(db, table, column):  # somebody else did it in between
            return False
        raise
    return True
