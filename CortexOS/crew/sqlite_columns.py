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


def grow(db: sqlite3.Connection, schema: str) -> list[str]:
    """Bring an older file up to ``schema``, the CREATE statements of today: each table that is there gets the columns it lacks. Which, as
    ``table.column``. Whoever calls runs the schema after this, for the tables and indexes that are not there at all.

    So nobody keeps a list of what came later, and nobody can forget it. A column of the key cannot be added. A table without one is
    not an older one of ours, and that is an error.
    """
    today, added = sqlite3.connect(":memory:"), []
    try:
        today.executescript(schema)
        for (table,) in today.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            there = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            for _, column, kind, needed, value, key in today.execute(f"PRAGMA table_info({table})").fetchall() if there else []:
                if column in there:
                    continue
                if key:
                    raise sqlite3.DatabaseError(f"the table {table} has no {column}")
                if needed and value is None:
                    value = "''" if kind.upper() == "TEXT" else "0"
                if add(db, table, column, " ".join([kind, *(["NOT NULL"] if needed else []), *([f"DEFAULT {value}"] if value is not None else [])])):
                    added.append(f"{table}.{column}")
    finally:
        today.close()
    return added
