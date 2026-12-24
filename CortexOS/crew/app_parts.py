"""The hidden parts behind Numbers, slides and workbooks: how they are started, know each other, and are copied.

The app asks DMS for a company's figures. DMS asks Cortex for a yes to each change, and an AI model for
the way to work a figure out. None of them can be reached from another computer, and nobody types a key:

* ``key("engine")`` is what DMS shows to Cortex, ``key("model")`` what it shows to the app (``figures_door``).
  Each is made up at random by whoever needs it first, and kept in a folder that only these parts share.
* ``engine``, ``figures`` and ``db`` start one part each, in the place of this process.
* ``save`` copies the company's figures into that folder while they are in use. ``care_backup`` takes that copy along.
* A start with a new name finds a copy under that name and puts it back first. Nothing that is there is written over.

::

    python -m CortexOS.crew.app_parts engine --port 8021
    python app_parts.py figures --port 8022 --engine 8021 --door 8023        in DMS's own Python, DMS checkout in DMS_HOME
    python app_parts.py save

Without Docker also ``db --bin <the folder with initdb and postgres>``: a Postgres of its own, never the one that a computer may
have already. On Linux it has no port, only a socket in a folder that nobody else can open. Windows gets ``--port``, on this
computer only, and a random password that nobody has to know.

``NETIE_BETWEEN`` is the shared folder, ``NETIE_FIGURES`` the folder for the figures, ``NETIE_DATA`` the name of the company's
folder in it. ``NETIE_DB_PORT`` is the port of ``db`` when it has one. A Postgres that somebody else starts is named in
``NETIE_FIGURES_DB``, as ``postgresql://user@/%s?host=/run/postgresql`` with ``%s`` for the name of the database.

Standard library only at the top: this one file is also copied into DMS's image, where nothing of CortexOS is.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

#: The company's own copy of the figures: files of DMS beside its database.
FILES = "files"
TABLES = "tables"
LIST = "figures.json"
SAVED = "saved"
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}")


class PartError(RuntimeError):
    """One plain sentence."""


def between() -> Path | None:
    said = os.environ.get("NETIE_BETWEEN", "").strip()
    return Path(said) if said else None


def key(name: str) -> str:
    """The random word that two parts know. The first one that asks makes it. It is never shown and never in a log."""
    folder = between()
    if folder is None:
        raise PartError("NETIE_BETWEEN does not name the folder that the parts share.")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.key"
    if not path.exists():
        part = folder / f".{name}.{secrets.token_hex(6)}"
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as out:
            out.write("ov_" + secrets.token_hex(24))  # DMS takes only a word that begins like this
        try:
            os.link(part, path)  # whole or not at all, and never over the one that another part has just made
        except FileExistsError:
            pass
        finally:
            part.unlink()
    word = path.read_text(encoding="ascii").strip()
    if len(word) < 40:
        raise PartError(f"{path} is not whole. Stop the app, delete that file and start again.")
    return word


def name() -> str:
    said = os.environ.get("NETIE_DATA", "").strip() or "crew"
    if not NAME.fullmatch(said) or said in {"postgres", "template0", "template1", SAVED}:
        raise PartError("NETIE_DATA has to be a name of small letters, digits, - and _.")
    return said


def home() -> Path:
    said = os.environ.get("NETIE_FIGURES", "").strip()
    if not said:
        raise PartError("NETIE_FIGURES does not name the folder for the figures.")
    return Path(said) / name()


def database(which: str) -> str:
    said, port = os.environ.get("NETIE_FIGURES_DB", "").strip(), os.environ.get("NETIE_DB_PORT", "").strip()
    if not said and port:
        os.environ["PGPASSWORD"] = key("db")
        said = f"postgresql://dms@127.0.0.1:{int(port)}/%s"
    elif not said:
        said = f"postgresql://dms@/%s?host={quote(str(home().parent / 'socket'), safe='/')}"
    if said.count("%s") != 1:
        raise PartError("NETIE_FIGURES_DB has to hold %s once, for the name of the database.")
    return said.replace("%s", which)


def _become(args: list[str], env: dict[str, str], cwd: str | None = None) -> None:
    if cwd:
        os.chdir(cwd)
    sys.stdout.flush()
    if os.name == "nt":  # Windows has no real exec: the window would lose track of the part
        import subprocess

        raise SystemExit(subprocess.run(args, env=env, check=False).returncode)
    os.execve(args[0], args, env)  # noqa: S606 - our own Python with our own arguments


def _serve(app: str, port: int) -> list[str]:
    return [sys.executable, "-m", "uvicorn", app, "--host", "127.0.0.1", "--port", str(port), "--no-access-log"]


# -- Cortex ----------------------------------------------------------------------


def start_engine(port: int) -> None:
    folder = home() / "engine"
    folder.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")} | {
        "CORTEX_PROFILE": "core", "PACK": "dms", "DMS_REFUSE_DEMO_KEYS": "1",
        "DMS_API_KEYS": "viewer:" + key("engine"),  # DMS may ask for a yes, and nothing else
        "DMS_OPS_DB": str(folder / "ops.db"),
    }  # fmt: skip
    _become(_serve("CortexOS.api.main:app", port), env)


# -- Postgres --------------------------------------------------------------------


def start_db(programs: Path, port: int | None) -> None:
    folder = home().parent
    data, socket, end = folder / "db", folder / "socket", ".exe" if os.name == "nt" else ""
    folder.mkdir(parents=True, exist_ok=True)
    socket.mkdir(exist_ok=True, mode=0o700)
    if not (programs / f"postgres{end}").is_file():
        raise PartError(f"There is no Postgres in {programs}.")
    if not (data / "PG_VERSION").is_file():
        import subprocess

        make = [str(programs / f"initdb{end}"), "-D", str(data), "-U", "dms", "-E", "UTF8", "--locale=C"]
        if port:
            key("db")
            make += ["--auth=scram-sha-256", "--pwfile", str((between() or Path()) / "db.key")]
        else:
            make += ["--auth=trust"]  # who can open the socket's folder is this account alone
        if subprocess.run(make, stdout=subprocess.DEVNULL, check=False).returncode:
            raise PartError("The database for the figures could not be made.")
    listens = ["-c", "listen_addresses=127.0.0.1", "-p", str(port)] if port else ["-c", "listen_addresses="]
    where = "" if os.name == "nt" else str(socket)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    _become([str(programs / f"postgres{end}"), "-D", str(data), *listens, "-c", f"unix_socket_directories={where}", "-c", "shared_buffers=32MB", "-c", "max_connections=40"], env)


# -- DMS -------------------------------------------------------------------------


def start_figures(port: int, engine: int, door: int) -> None:
    folder, base = home(), name()
    code = Path(os.environ.get("DMS_HOME", "").strip() or ".").resolve()
    if not (code / "apps" / "api" / "dms_api").is_dir():
        raise PartError("DMS_HOME does not name the DMS code.")
    folder.mkdir(parents=True, exist_ok=True)
    filling = folder / "filling"
    if filling.exists():  # a start was cut off half way: what it left is not whole, and the copy still is
        _drop(base)
        shutil.rmtree(folder / FILES, ignore_errors=True)
    new = _ready(base)
    copy = (between() or Path()) / base
    if new and (copy / LIST).is_file():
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
        "DATABASE_URL": database(base), "PYTHONPATH": _code(code),
        "CORTEX_URL": f"http://127.0.0.1:{engine}", "CORTEX_API_KEY": key("engine"),
        "OPENVAULT_URL": f"http://127.0.0.1:{door}", "OPENVAULT_API_KEY": key("model"),
        "DMS_BUSINESS_VIEW": "1", "DMS_ASK_MODE": "live", "DMS_DEMO_FALLBACK": "0", "DMS_ASK_ENGINE_LAKE": "1",
        "DMS_WAREHOUSE_DB": str(folder / FILES / "dms.duckdb"), "CORTEX_WAREHOUSE_DB": str(lake),
        # The first word of a good model can take longer than the eight seconds DMS waits by itself.
        "DMS_PLAIN_FIRST_CALL_S": os.environ.get("DMS_PLAIN_FIRST_CALL_S") or "60",
    }  # fmt: skip
    _become(_serve("dms_api.app:app", port), env, str(code))


def _code(code: Path) -> str:
    folders = [code / "apps" / "api", *(code / "packages" / p for p in ("core", "cortex_client", "executor", "ledger", "ao_vendor", "create_docs"))]
    return os.pathsep.join([*map(str, folders), *filter(None, [os.environ.get("PYTHONPATH", "")])])


def _connect(which: str, wait_s: float = 0) -> Any:
    import psycopg

    end = time.monotonic() + wait_s
    while True:
        try:
            return psycopg.connect(database(which), autocommit=True, connect_timeout=5)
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

    folder = between()
    if folder is None:
        raise PartError("NETIE_BETWEEN does not name the folder that the parts share.")
    source, part, done = home() / FILES, folder / f".{SAVED}-{secrets.token_hex(4)}", folder / SAVED
    if not source.is_dir():
        raise PartError("There are no figures to copy yet.")
    (part / TABLES).mkdir(parents=True, mode=0o700)
    try:
        _copy_files(source, part / FILES)
        told: dict[str, Any] = {"made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tables": [], "numbers": []}
        with _connect(name()) as db, db.transaction():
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
        (part / LIST).write_text(json.dumps(told), encoding="utf-8")
        old = folder / f".{SAVED}-old-{secrets.token_hex(4)}"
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
                    raise PartError("The figures are being changed now. Try again in a minute.") from None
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
        raise PartError(f"{files} is not empty, so nothing was put back.")
    told = json.loads((copy / LIST).read_text(encoding="utf-8"))
    os.environ["DATABASE_URL"] = database(base)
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
    parser = argparse.ArgumentParser(prog="app_parts", description=(__doc__ or "").split("\n\n")[0])
    does = parser.add_subparsers(dest="what", required=True)
    one = does.add_parser("engine")
    one.add_argument("--port", type=int, required=True)
    two = does.add_parser("figures")
    for word in ("--port", "--engine", "--door"):
        two.add_argument(word, type=int, required=True)
    three = does.add_parser("db")
    three.add_argument("--bin", type=Path, required=True)
    three.add_argument("--port", type=int)
    does.add_parser("keys", help="make the words the parts show each other, for a set-up where one of them may not write there")
    does.add_parser("save")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.what == "engine":
            start_engine(args.port)
        elif args.what == "figures":
            start_figures(args.port, args.engine, args.door)
        elif args.what == "db":
            start_db(args.bin.resolve(), args.port)
        elif args.what == "keys":
            for word in ("engine", "model"):
                key(word)
        else:
            print(save())
    except PartError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # Started as a file, Python looks for modules beside it first, and Crew's own queue.py is not Python's.
    sys.path[:] = [p for p in sys.path if p != str(Path(__file__).resolve().parent)]
    raise SystemExit(main())
