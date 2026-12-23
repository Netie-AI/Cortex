"""A PostgreSQL of our own for the tests: started in a new folder, gone afterwards. Skips where there is none."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

PLANT = Path(__file__).parents[1] / "plant"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def programs() -> Path | None:
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    homes = sorted(Path("/usr/lib/postgresql").glob("*/bin"), key=lambda p: int(p.parent.name)) if Path("/usr/lib/postgresql").is_dir() else []
    return homes[-1] if homes else None


@contextmanager
def server() -> Iterator[str]:
    """The start of a DSN, without the database."""
    pytest.importorskip("psycopg", reason="psycopg is not installed")
    if ready := os.environ.get("PLANT_TEST_DB", ""):
        yield ready
        return
    bin_ = programs()
    if bin_ is None:
        pytest.skip("there is no PostgreSQL here")
    folder = Path(tempfile.mkdtemp(prefix="plant-pg-"))
    as_ = ["runuser", "-u", "postgres", "--"] if os.geteuid() == 0 else []  # it does not start for root
    if as_:
        shutil.chown(folder, "postgres")
    port = free_port()
    run = lambda *a: subprocess.run([*as_, *a], check=True, capture_output=True, timeout=120, cwd="/")  # noqa: E731, S603
    run(str(bin_ / "initdb"), "-D", str(folder / "d"), "-A", "trust", "-U", "postgres", "-E", "UTF8", "--locale=C.UTF-8")
    run(str(bin_ / "pg_ctl"), "-D", str(folder / "d"), "-l", str(folder / "log"), "-w", "-o", f"-p {port} -k {folder} -c fsync=off -c timezone=America/New_York", "start")
    try:
        yield f"host=127.0.0.1 port={port} user=postgres"
    finally:
        run(str(bin_ / "pg_ctl"), "-D", str(folder / "d"), "-m", "immediate", "stop")
        shutil.rmtree(folder, ignore_errors=True)


def sql_of(path: Path) -> str:
    """A file for psql without the lines that are only for psql."""
    return "\n".join(x for x in path.read_text(encoding="utf-8").splitlines() if not x.startswith("\\"))


def fresh(dsn: str, name: str) -> str:
    import psycopg

    with psycopg.connect(f"{dsn} dbname=postgres", autocommit=True) as db:
        db.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {name}")
    with psycopg.connect(f"{dsn} dbname={name}", autocommit=True) as db:
        db.execute(sql_of(PLANT / "schema.sql"))
    return f"{dsn} dbname={name}"
