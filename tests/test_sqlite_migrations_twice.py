"""Every SQLite schema and store opener runs twice on one database. A duplicate ADD COLUMN fails this."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from CortexOS.crew import sqlite_columns
from scripts.sqlite_migrations import schemas, store_openers

ROOT = Path(__file__).resolve().parents[1]


def test_a_bare_alter_twice_is_the_old_duplicate_column_failure(tmp_path: Path) -> None:
    """22 Dec main: sqlite3.OperationalError: duplicate column name: private_to."""
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE files (id TEXT)")
    db.execute("ALTER TABLE files ADD COLUMN private_to TEXT NOT NULL DEFAULT ''")
    with pytest.raises(sqlite3.OperationalError, match="duplicate column"):
        db.execute("ALTER TABLE files ADD COLUMN private_to TEXT NOT NULL DEFAULT ''")


def test_sqlite_columns_add_twice_on_one_database_is_quiet(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "new.db")
    db.execute("CREATE TABLE files (id TEXT)")
    assert sqlite_columns.add(db, "files", "private_to", "TEXT NOT NULL DEFAULT ''") is True
    assert sqlite_columns.add(db, "files", "private_to", "TEXT NOT NULL DEFAULT ''") is False


def test_concatenated_company_schema_is_collected() -> None:
    found = dict(schemas(ROOT))
    assert "CortexOS/crew/company.py" in found
    assert "CREATE TABLE IF NOT EXISTS meta" in found["CortexOS/crew/company.py"]
    assert "CREATE TABLE IF NOT EXISTS accounts" in found["CortexOS/crew/company.py"]


def test_every_schema_script_runs_twice_on_one_database() -> None:
    found = schemas(ROOT)
    assert found, "no _SCHEMA constants found"
    failed: list[str] = []
    for rel, script in found:
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(script)
            sqlite_columns.grow(db, script)
            db.executescript(script)
            sqlite_columns.grow(db, script)
        except sqlite3.Error as exc:
            failed.append(f"{rel}: {exc}")
        finally:
            db.close()
    assert failed == [], "schema is not idempotent:\n" + "\n".join(failed)


def test_each_store_opener_runs_twice_on_one_folder(tmp_path: Path) -> None:
    failed: list[str] = []
    for name, open_ in store_openers():
        folder = tmp_path / name.replace(".", "_")
        folder.mkdir()
        first = second = None
        try:
            first = open_(folder)
            second = open_(folder)
        except Exception as exc:
            failed.append(f"{name}: {type(exc).__name__}: {exc}")
        finally:
            for obj in (first, second):
                close = getattr(obj, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
    assert failed == [], "store opener is not idempotent:\n" + "\n".join(failed)
