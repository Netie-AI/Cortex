"""The files of one job: what came with it, a desk for each helper, and the shelf where every try is kept.

    spaces/<room>/ws/given/<file>        what came with the job
    spaces/<room>/ws/<step>/<n>/<file>   what try n of a step made
    spaces/<room>/desks/<helper>/        one helper's own folder

``ws`` is the shelf: the pages look in there, and nobody else writes there. A desk is laid with copies of what the helper needs, and
what it made is copied back after each try. So helpers side by side cannot spoil each other's files, a try that was sent back
stays as it was, and a checker finds on its desk only what we put there. What a helper cannot read as text, such as slides or a
workbook, lies on the desk with its words beside it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from CortexOS.crew import sheets
from CortexOS.crew.workspace import SpaceWorkspace, WorkspaceError, workspace_for

GIVEN = "given"
MOST_FILES, MOST_BYTES = 40, 25 * 1024 * 1024
#: Files that open as text by themselves.
PLAIN = frozenset({"md", "txt", "csv", "tsv", "json", "html", "ics", "log", "xml", "yaml", "yml"})


def ending(name: str) -> str:
    return name.rpartition(".")[2].lower() if "." in name else ""


def readable(path: Path, name: str) -> dict[str, bytes]:
    """The same content as text, for a file that is none: the sheets of a workbook as tables, else the words in it."""
    from CortexOS.crew import docs_find

    end, stem = ending(name), name.rpartition(".")[0] or name
    if end in PLAIN:
        return {}
    if end in {"xlsx", "xlsm"}:
        with contextlib.suppress(sheets.SheetError, OSError):  # a made file is kept under a number, so its sheets are named here
            return {stem + sheet.removeprefix(path.stem): text.encode("utf-8") for sheet, text in sheets.to_csv(path).items()}
    words = docs_find.words_in(name, path.read_bytes())[0]
    return {f"{stem} ({end}).txt": words.encode("utf-8")} if words.strip() else {}


def put(path: Path, data: bytes) -> None:
    """Whole or not at all: nobody ever reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}.part")
    try:
        part.write_bytes(data)
        os.replace(part, path)
    except OSError:
        part.unlink(missing_ok=True)
        raise


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Files:
    """The folders of one job's room."""

    def __init__(self, data_dir: Path, room: str) -> None:
        self.base = Path(data_dir) / "spaces" / room
        self.shelf = workspace_for(Path(data_dir), room)

    # -- the shelf -------------------------------------------------------------------------

    def shown(self, path: str) -> dict[str, Any]:
        """A file as the pages take it: its name, and where it is on the shelf."""
        return {"name": path.rsplit("/", 1)[-1], "kind": ending(path), "size": self.shelf.resolve(path).stat().st_size, "path": path, "picture": ""}

    def give(self, name: str, data: bytes) -> dict[str, Any]:
        """Keep a copy of a file that came with the job. The one it was copied from may change or go."""
        put(self.shelf.resolve(f"{GIVEN}/{name}"), data)
        return self.shown(f"{GIVEN}/{name}")

    def given(self, names: Iterable[str]) -> dict[str, Path]:
        return {n: p for n in names if (p := self.shelf.resolve(f"{GIVEN}/{n}")).is_file()}

    def on_disk(self, file: Mapping[str, Any]) -> Path | None:
        """Where a file of a step really is: on the shelf, or among the files the company makes."""
        from CortexOS.crew import outputs
        from CortexOS.crew.outputs_figures import OutputError

        try:
            found = self.shelf.resolve(str(file["path"])) if file.get("path") else outputs.current().path(str(file.get("url") or "").rsplit("/", 1)[-1])
        except (WorkspaceError, OutputError):
            return None
        return found if found.is_file() else None

    def paths(self, files: Iterable[Mapping[str, Any]]) -> dict[str, Path]:
        """Name and place of each of these files. Two of the same name both stay."""
        out: dict[str, Path] = {}
        for f in files:
            if (path := self.on_disk(f)) is not None:
                out[free(str(f["name"]), out)] = path
        return out

    # -- a desk --------------------------------------------------------------------------------

    def desk(self, helper: str) -> Path:
        return self.base / "desks" / helper

    def lay(self, helper: str, parts: Mapping[str, Path | bytes]) -> dict[str, list[str]]:
        """Copies of these files on the desk, each with its words when it is no text. For each file the names that a helper can read.

        What was laid is written down beside the desk, so that afterwards everything else on it is what the helper made.
        """
        ws, names, was = SpaceWorkspace(self.desk(helper)), {}, self.laid(helper)
        for name, part in parts.items():
            more = readable(part, name) if isinstance(part, Path) else {}
            for one, data in ({name: part.read_bytes() if isinstance(part, Path) else part} | more).items():
                put(ws.resolve(one), data)
                was[one] = _sha(data)
            names[name] = list(more) or [name]
        put(self.base / "desks" / f"{helper}.json", json.dumps(was).encode())
        return names

    def laid(self, helper: str) -> dict[str, str]:
        """What we put on this desk, with the mark of what stood in it."""
        try:
            return dict(json.loads((self.base / "desks" / f"{helper}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def made(self, helper: str) -> dict[str, Path]:
        """What this helper made, where it lies now: every file on its desk that we did not lay there as it is."""
        desk, was, out = self.desk(helper), self.laid(helper), {}
        for path in sorted(desk.rglob("*")) if desk.is_dir() else []:
            if path.is_symlink() or not path.is_file() or path.name.startswith(".") or path.stat().st_size > MOST_BYTES:
                continue
            rel = path.relative_to(desk).as_posix()
            if was.get(rel) != _sha(path.read_bytes()):
                out[rel] = path
        return out

    def keep(self, helper: str, step: str, n: int, first: str) -> list[dict[str, Any]]:
        """What this helper made goes to the shelf, ``first`` at the head."""
        out = []
        for rel, path in sorted(self.made(helper).items(), key=lambda one: (one[0].casefold() != first.casefold(), one[0]))[:MOST_FILES]:
            target = f"{step}/{n}/{rel}"
            with contextlib.suppress(WorkspaceError):  # a name that has no place on the shelf is no result
                put(self.shelf.resolve(target), path.read_bytes())
                out.append(self.shown(target))
        return out

    def clear(self) -> None:
        """The desks go when the job is accepted. What was made is on the shelf."""
        shutil.rmtree(self.base / "desks", ignore_errors=True)


def free(name: str, taken: Iterable[str]) -> str:
    """This name, or the same with a number, so that no file goes over another."""
    there, k = {t.casefold() for t in taken}, 2
    stem, dot, end = name.rpartition(".")
    out = name
    while out.casefold() in there:
        out, k = f"{stem or end} {k}{dot + end if stem else ''}", k + 1
    return out
