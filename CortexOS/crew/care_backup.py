"""Copy one Crew data folder to a file, and put it back.

    python -m CortexOS.crew.care_backup make    --data FOLDER --to FILE.zip
    python -m CortexOS.crew.care_backup check   FILE.zip
    python -m CortexOS.crew.care_backup restore FILE.zip --data EMPTY_FOLDER

``make`` is safe while Crew runs: each database is copied with SQLite's own backup, never as a
file that is being written. The copy holds everything, the saved keys too, so keep it like the
folder itself. ``restore`` writes only into a folder that is empty or not there, and checks every
file against the list made with the copy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

LIST = "netie-backup.json"
LEAVE_OUT = ("-wal", "-shm", "-journal")
SQLITE = b"SQLite format 3\x00"


DAMAGED = "This backup is damaged. Use an earlier one."


class BackupError(RuntimeError):
    """One plain sentence."""


@contextmanager
def _pack(source: Path) -> Iterator[zipfile.ZipFile]:
    """The backup, open for reading. Whatever a damaged file makes the readers raise becomes one plain sentence.

    A flipped bit reaches zipfile, zlib, json or a date, and each fails in its own way: a bad zip, a bad stream, an
    unknown compression, a file that looks locked, a place before the start of the file. So the list is not spelled out.
    """
    if not source.is_file():
        raise BackupError("There is no backup file there.")
    try:
        with zipfile.ZipFile(source) as pack:
            yield pack
    except BackupError:
        raise
    except Exception as exc:
        raise BackupError(DAMAGED) from exc


def _digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _is_db(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(16) == SQLITE


def make(data_dir: Path, target: Path) -> dict[str, Any]:
    data_dir, target = data_dir.resolve(), target.resolve()
    if not data_dir.is_dir():
        raise BackupError("There is no data folder there.")
    if target.exists():
        raise BackupError("That file is there already. Choose a new name.")
    if target.is_relative_to(data_dir):
        raise BackupError("Keep the copy outside the data folder, best on another disk.")
    target.parent.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, Any]] = {}
    links = 0
    part = target.with_name(target.name + ".part")
    try:
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as raw:
                with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as out:
                    for path in sorted(data_dir.rglob("*")):
                        if path.is_symlink():
                            links += 1
                            continue
                        if not path.is_file() or path.name.endswith(LEAVE_OUT):
                            continue
                        name, source = path.relative_to(data_dir).as_posix(), path
                        if _is_db(path):
                            source = Path(temp) / "copy.db"
                            source.unlink(missing_ok=True)
                            try:
                                with closing(sqlite3.connect(path, timeout=30)) as live, closing(sqlite3.connect(source)) as copy:
                                    live.backup(copy)
                                    whole = copy.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
                            except sqlite3.OperationalError:
                                raise BackupError(f"{name} is in use and could not be copied. Try again.") from None
                            except sqlite3.DatabaseError:
                                whole = False
                            if not whole:
                                raise BackupError(f"{name} in the data folder is damaged, so no copy was made. Put back the last good backup.")
                        else:  # a copy first, so what is counted is what is packed
                            source = Path(temp) / "copy.bin"
                            source.write_bytes(path.read_bytes())
                        files[name] = {"sha256": _digest(source), "size": source.stat().st_size}
                        out.write(source, name)
                    told = {"made_at": _now(), "files": files, "links_left_out": links}
                    out.writestr(LIST, json.dumps(told))
        check(part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return {"made_at": told["made_at"], "files": len(files), "links_left_out": links, "size": target.stat().st_size}


def _listed(pack: zipfile.ZipFile) -> dict[str, Any]:
    try:
        told = json.loads(pack.read(LIST))
        files, _made = told["files"], told["made_at"]
    except (KeyError, TypeError, ValueError):
        raise BackupError("This is not a Netie backup, or it is damaged. Use an earlier one.") from None
    for name in files:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise BackupError("This backup holds a file with a place outside the folder, so it was refused.")
    if sorted(files) != sorted(n for n in pack.namelist() if n != LIST):
        raise BackupError("This backup is damaged: the files in it are not the files on its list. Use an earlier one.")
    return told


def check(source: Path) -> dict[str, Any]:
    """Read every byte and compare it with the list. Changes nothing."""
    with _pack(source) as pack:
        told = _listed(pack)
        for name, wanted in told["files"].items():
            digest = hashlib.sha256()
            with pack.open(name) as f:
                while chunk := f.read(1 << 20):
                    digest.update(chunk)
            if digest.hexdigest() != wanted["sha256"]:
                raise BackupError(DAMAGED)
    return {"made_at": told["made_at"], "files": len(told["files"])}


def restore(source: Path, data_dir: Path) -> dict[str, Any]:
    if data_dir.exists() and any(data_dir.iterdir()):
        raise BackupError("That folder is not empty. Restore into a new folder, then point Crew at it.")
    told = check(source)
    data_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        data_dir.chmod(0o700)
    with _pack(source) as pack:
        for name, wanted in _listed(pack)["files"].items():
            path = data_dir / name
            data = pack.read(name)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            except OSError:
                raise BackupError("A file could not be written. Is the disk full, or the folder closed to you?") from None
            if os.name == "posix":
                path.chmod(0o600)
            if _digest(path) != wanted["sha256"]:
                raise BackupError("A file did not arrive whole. Is the disk full?")
    _shut_doors(data_dir / "care.db")
    return told


def _shut_doors(path: Path) -> None:
    """A door that was open when the copy was made does not open again with it: its owner opens a new one."""
    if not path.is_file():
        return
    try:
        with closing(sqlite3.connect(path, timeout=30)) as db, db:
            db.execute("UPDATE doors SET ends_at = 0")
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise BackupError("The doors in the restored copy could not be shut. Do not start it.") from None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="care_backup", description=(__doc__ or "").split("\n\n")[0])
    does = parser.add_subparsers(dest="what", required=True)
    one = does.add_parser("make")
    one.add_argument("--data", type=Path, required=True)
    one.add_argument("--to", type=Path, required=True)
    two = does.add_parser("check")
    two.add_argument("file", type=Path)
    three = does.add_parser("restore")
    three.add_argument("file", type=Path)
    three.add_argument("--data", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.what == "make":
            told = make(args.data, args.to)
            from CortexOS.crew.care import CareStore

            CareStore(args.data).keep("last_backup", told["made_at"])
            print(f"Copied {told['files']} files, {told['size']} bytes. The copy was read back and is whole.")
            if told["links_left_out"]:
                print(f"{told['links_left_out']} links were left out.")
        elif args.what == "check":
            told = check(args.file)
            print(f"Whole. {told['files']} files, made {told['made_at']}.")
        else:
            told = restore(args.file, args.data)
            print(f"Put back {told['files']} files from {told['made_at']}.")
    except (BackupError, OSError, sqlite3.Error) as exc:
        print(exc if isinstance(exc, BackupError) else f"Stopped ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
