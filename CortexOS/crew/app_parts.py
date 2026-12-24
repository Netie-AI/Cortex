"""The hidden parts behind Numbers, slides and workbooks: how they are started, know each other, and are copied.

The app asks DMS for a company's figures. DMS asks Cortex for a yes to each change, and an AI model for
the way to work a figure out. None of them can be reached from another computer, and nobody types a key:

* ``key("engine")`` is what DMS shows to Cortex, ``key("model")`` what it shows to the app (``figures_door``).
  Each is made up at random by whoever needs it first, and kept in a folder that only these parts share.
* ``engine`` and ``db`` start one part each, in the place of this process. The third part, DMS itself, is started by
  ``scripts/app/figures.py`` in DMS's own Python. That file also makes the copy of the figures that ``care_backup`` takes along.

::

    python -m CortexOS.crew.app_parts engine --port 8021

Without Docker also ``db --bin <the folder with initdb and postgres>``: a Postgres of its own, never the one that a computer may
have already. On Linux it has no port, only a socket in a folder that nobody else can open. Windows gets ``--port``, on this
computer only, and a random password that nobody has to know.

``NETIE_BETWEEN`` is the shared folder, ``NETIE_FIGURES`` the folder for the figures, ``NETIE_DATA`` the name of the company's
folder in it. ``NETIE_DB_PORT`` is the port of ``db`` when it has one. A Postgres that somebody else starts is named in
``NETIE_FIGURES_DB``, as ``postgresql://user@/%s?host=/run/postgresql`` with ``%s`` for the name of the database.

Standard library only: this one file is also copied into DMS's image, where nothing of CortexOS is.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import quote

#: A copy of the figures: its list, and the name of the newest one.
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


def become(args: list[str], env: dict[str, str], cwd: str | None = None) -> None:
    if cwd:
        os.chdir(cwd)
    sys.stdout.flush()
    if os.name == "nt":  # Windows has no real exec: the window would lose track of the part
        import subprocess

        raise SystemExit(subprocess.run(args, env=env, check=False).returncode)
    os.execve(args[0], args, env)  # noqa: S606 - our own Python with our own arguments


def serve(app: str, port: int) -> list[str]:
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
    become(serve("CortexOS.api.main:app", port), env)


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
    become([str(programs / f"postgres{end}"), "-D", str(data), *listens, "-c", f"unix_socket_directories={where}", "-c", "shared_buffers=32MB", "-c", "max_connections=40"], env)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app_parts", description=(__doc__ or "").split("\n\n")[0])
    does = parser.add_subparsers(dest="what", required=True)
    one = does.add_parser("engine")
    one.add_argument("--port", type=int, required=True)
    two = does.add_parser("db")
    two.add_argument("--bin", type=Path, required=True)
    two.add_argument("--port", type=int)
    does.add_parser("keys", help="make the words the parts show each other, for a set-up where one of them may not write there")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.what == "engine":
            start_engine(args.port)
        elif args.what == "db":
            start_db(args.bin.resolve(), args.port)
        else:
            for word in ("engine", "model"):
                key(word)
    except PartError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
