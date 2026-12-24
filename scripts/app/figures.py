"""Start DMS as the hidden business data part of the one app, and copy what it holds.

Runs in DMS's own Python, with the DMS checkout in ``DMS_HOME``::

    python scripts/app/figures.py start --port 8012 --engine 8011 --door 8013
    python scripts/app/figures.py save

``start`` makes the database when there is none. When it finds a copy under the name in ``NETIE_DATA`` it puts that back first.
Nothing that is there is written over. ``save`` copies the figures into the shared folder while they are in use, and
``care_backup`` takes that copy along.

The settings and the words are those of ``CortexOS/crew/app_parts.py``, which stands beside this file in the image. This one is no part
of CortexOS: it opens DMS's DuckDB files, and inside CortexOS only ``execution`` may open such a file.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import secrets
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FILES, TABLES = "files", "tables"


def _load() -> Any:
    here = Path(__file__).resolve().parent
    beside = here / "app_parts.py"
    spec = importlib.util.spec_from_file_location("app_parts", beside if beside.is_file() else here.parents[1] / "CortexOS" / "crew" / "app_parts.py")
    assert spec is not None and spec.loader is not None
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    return made


parts = _load()

def start(port: int, engine: int, door: int) -> None:
    folder, base = parts.home(), parts.name()
    code = Path(os.environ.get("DMS_HOME", "").strip() or ".").resolve()
    if not (code / "apps" / "api" / "dms_api").is_dir():
        raise parts.PartError("DMS_HOME does not name the DMS code.")
    folder.mkdir(parents=True, exist_ok=True)
    filling = folder / "filling"
    if filling.exists():  # a start was cut off half way: what it left is not whole, and the copy still is
        _drop(base)
        shutil.rmtree(folder / FILES, ignore_errors=True)
    new = _ready(base)
    copy = (parts.between() or Path()) / base
    if new and (copy / parts.LIST).is_file():
        filling.touch()
        put_back(copy, folder / FILES, base, code)
        print(f"The figures of {base} were put back from their copy.")
    filling.unlink(missing_ok=True)
    (folder / FILES).mkdir(parents=True, exist_ok=True)
    lake = folder / FILES / "serving.duckdb"
    if not lake.exists():
        import duckdb

        duckdb.connect(str(lake)).close()
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")} | {
        "DATABASE_URL": parts.database(base), "PYTHONPATH": _code(code),
        "CORTEX_URL": f"http://127.0.0.1:{engine}", "CORTEX_API_KEY": parts.key("engine"),
        "OPENVAULT_URL": f"http://127.0.0.1:{door}", "OPENVAULT_API_KEY": parts.key("model"),
        "DMS_BUSINESS_VIEW": "1", "DMS_ASK_MODE": "live", "DMS_DEMO_FALLBACK": "0", "DMS_ASK_ENGINE_LAKE": "1",
        "DMS_WAREHOUSE_DB": str(folder / FILES / "dms.duckdb"), "CORTEX_WAREHOUSE_DB": str(lake),
        # The first word of a good model can take longer than the eight seconds DMS waits by itself.
        "DMS_PLAIN_FIRST_CALL_S": os.environ.get("DMS_PLAIN_FIRST_CALL_S") or "60",
    }  # fmt: skip
    parts.become(parts.serve("dms_api.app:app", port), env, str(code))


def _code(code: Path) -> str:
    folders = [code / "apps" / "api", *(code / "packages" / p for p in ("core", "cortex_client", "executor", "ledger", "ao_vendor", "create_docs"))]
    return os.pathsep.join([*map(str, folders), *filter(None, [os.environ.get("PYTHONPATH", "")])])


def _connect(which: str, wait_s: float = 0) -> Any:
    import psycopg

    end = time.monotonic() + wait_s
    while True:
        try:
            return psycopg.connect(parts.database(which), autocommit=True, connect_timeout=5)
        except psycopg.OperationalError as exc:
            if "does not exist" in str(exc) or time.monotonic() > end:
                raise
            time.sleep(1)


def _ready(base: str) -> bool:
    """Make the database when it is not there. True when it has no tables yet."""
    from psycopg import sql

    with _connect("postgres", 60) as db:
        if db.execute("SELECT 1 FROM pg_database WHERE datname = %s", (base,)).fetchone() is None:
            db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(base)))
    with _connect(base) as db:
        return db.execute("SELECT to_regclass('dms.alembic_version')").fetchone()[0] is None


def _drop(base: str) -> None:
    from psycopg import sql

    with _connect("postgres", 60) as db:
        db.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(base)))


# -- the copy --------------------------------------------------------------------

_TABLES = (
    "SELECT n.nspname, c.relname, array(SELECT attname FROM pg_attribute WHERE attrelid = c.oid AND attnum > 0 AND NOT attisdropped "
    "AND attgenerated = '' ORDER BY attnum) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname !~ '^pg_' ORDER BY 1, 2"
)
_NUMBERS = "SELECT schemaname, sequencename, last_value FROM pg_sequences WHERE last_value IS NOT NULL ORDER BY 1, 2"


def save() -> str:
    """Copy the figures into the shared folder while DMS runs. The last good copy stays until the new one is whole."""
    from psycopg import sql

    folder = parts.between()
    if folder is None:
        raise parts.PartError("NETIE_BETWEEN does not name the folder that the parts share.")
    source, part, done = parts.home() / FILES, folder / f".{parts.SAVED}-{secrets.token_hex(4)}", folder / parts.SAVED
    if not source.is_dir():
        raise parts.PartError("There are no figures to copy yet.")
    (part / TABLES).mkdir(parents=True, mode=0o700)
    try:
        _copy_files(source, part / FILES)
        told: dict[str, Any] = {"made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tables": [], "numbers": []}
        with _connect(parts.name()) as db, db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")  # one moment for all tables
            told["version"] = db.execute("SELECT version_num FROM dms.alembic_version").fetchone()[0]
            for n, (space, table, columns) in enumerate(db.execute(_TABLES).fetchall()):
                if table == "alembic_version":
                    continue
                words = sql.SQL("COPY {} ({}) TO STDOUT").format(sql.Identifier(space, table), sql.SQL(", ").join(map(sql.Identifier, columns)))
                rows = 0
                with (part / TABLES / f"{n}.copy").open("wb") as out, db.cursor().copy(words) as lines:
                    for line in lines:
                        rows += bytes(line).count(b"\n")
                        out.write(line)
                told["tables"].append({"file": f"{n}.copy", "schema": space, "table": table, "columns": columns, "rows": rows})
            told["numbers"] = [list(row) for row in db.execute(_NUMBERS).fetchall()]
        (part / parts.LIST).write_text(json.dumps(told), encoding="utf-8")
        old = folder / f".{parts.SAVED}-old-{secrets.token_hex(4)}"
        if done.exists():
            done.rename(old)
        part.rename(done)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(part, ignore_errors=True)
    return f"The figures were copied: {len(told['tables'])} tables, {sum(t['rows'] for t in told['tables'])} rows."


def _copy_files(source: Path, target: Path) -> None:
    """DMS's own files. A DuckDB file is held open for reading while it is copied, so nobody writes into it meanwhile."""
    import duckdb

    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix in {".lock", ".part", ".wal"}:
            continue
        to = target / path.relative_to(source)
        to.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix != ".duckdb":
            shutil.copyfile(path, to)
            continue
        for wait in (1, 2, 4, 8, 0):
            try:
                held = duckdb.connect(str(path), read_only=True)
                break
            except duckdb.IOException:
                if not wait:
                    raise parts.PartError("The figures are being changed now. Try again in a minute.") from None
                time.sleep(wait)
        try:
            shutil.copyfile(path, to)
            log = path.with_name(path.name + ".wal")
            if log.is_file():
                shutil.copyfile(log, to.with_name(log.name))
        finally:
            held.close()


def put_back(copy: Path, files: Path, base: str, code: Path) -> None:
    """Fill a new, empty place from a copy. DMS's own migrations make the tables, at the version the copy was made with."""
    from psycopg import sql

    if files.exists() and any(files.iterdir()):
        raise parts.PartError(f"{files} is not empty, so nothing was put back.")
    told = json.loads((copy / parts.LIST).read_text(encoding="utf-8"))
    os.environ["DATABASE_URL"] = parts.database(base)
    from alembic import command
    from alembic.config import Config

    here = os.getcwd()
    os.chdir(code)  # its settings name a folder beside them
    try:
        command.upgrade(Config(str(code / "alembic.ini")), told["version"])
    finally:
        os.chdir(here)
    with _connect(base) as db, db.transaction():
        db.execute("SET LOCAL session_replication_role = replica")  # the rows were whole where they come from
        for t in told["tables"]:
            db.execute(sql.SQL("TRUNCATE {} CASCADE").format(sql.Identifier(t["schema"], t["table"])))
        for t in told["tables"]:
            words = sql.SQL("COPY {} ({}) FROM STDIN").format(
                sql.Identifier(t["schema"], t["table"]), sql.SQL(", ").join(map(sql.Identifier, t["columns"]))
            )
            with (copy / TABLES / t["file"]).open("rb") as lines, db.cursor().copy(words) as into:
                while block := lines.read(1 << 20):
                    into.write(block)
        for space, number, last in told["numbers"]:
            db.execute("SELECT setval(%s::regclass, %s)", (f'"{space}"."{number}"', last))
    shutil.copytree(copy / FILES, files, dirs_exist_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="figures", description=(__doc__ or "").split("\n\n")[0])
    does = parser.add_subparsers(dest="what", required=True)
    one = does.add_parser("start")
    for word in ("--port", "--engine", "--door"):
        one.add_argument(word, type=int, required=True)
    does.add_parser("save")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.what == "start":
            start(args.port, args.engine, args.door)
        else:
            print(save())
    except parts.PartError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
