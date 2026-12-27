"""Per-space jailed filesystem. Original Cortex code.

DeepAgents MIT pattern (filesystem tools + permission at the tool boundary),
not a vendor copy and not a second dag_runner. Every path is resolved under
``data/crew/spaces/<id>/ws``. Escape attempts fail closed.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

MAX_BYTES = 256 * 1024
TABLE_BYTES = 5 * 1024 * 1024  # a table that code wrote down: nobody typed it, and table_calc reads it
MAX_LIST = 200
READ_LINES = 200


class WorkspaceError(ValueError):
    """Path or size refused. The agent must report this, not retry blindly."""


def _is_git_dir(part: str) -> bool:
    # Windows and macOS fold case and trailing dots/spaces, so ".GIT" and ".git." are .git.
    return part.rstrip(". ").lower() == ".git"


class SpaceWorkspace:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, rel: str) -> Path:
        raw = (rel or "").strip().replace("\\", "/").lstrip("/")
        if not raw or raw in {".", "./"}:
            return self.root
        if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
            raise WorkspaceError("absolute paths are denied")
        parts = [p for p in raw.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            raise WorkspaceError("path escapes workspace")
        if any(_is_git_dir(p) for p in parts):
            # A space or teammate workspace may be a git worktree (#507); a
            # written hook or config there would run when Crew commits.
            raise WorkspaceError("the .git directory is not part of the workspace")
        candidate = (self.root.joinpath(*parts)).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError("path escapes workspace") from exc
        return candidate

    def ls(self, rel: str = ".") -> str:
        target = self.resolve(rel)
        if not target.exists():
            raise WorkspaceError(f"missing: {rel or '.'}")
        if target.is_file():
            return f"file {rel} ({target.stat().st_size} bytes)"
        rows: list[str] = []
        children = [c for c in sorted(target.iterdir()) if not _is_git_dir(c.name)]
        for child in children[:MAX_LIST]:
            kind = "dir" if child.is_dir() else "file"
            size = child.stat().st_size if child.is_file() else 0
            rows.append(f"{kind}\t{child.name}\t{size}")
        if not rows:
            return "(empty)"
        extra = ""
        if len(children) > MAX_LIST:
            extra = f"\n(truncated at {MAX_LIST})"
        return "\n".join(rows) + extra

    def read(self, rel: str, offset: int = 0, limit: int = READ_LINES) -> str:
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError(f"not a file: {rel}")
        if path.stat().st_size > MAX_BYTES:
            raise WorkspaceError(f"file exceeds {MAX_BYTES} bytes; glob or split it")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(0, int(offset))
        stop = start + max(1, min(int(limit), 2000))
        chunk = lines[start:stop]
        header = f"# {rel} lines {start + 1}-{start + len(chunk)} of {len(lines)}\n"
        return header + "\n".join(chunk)

    def write(self, rel: str, content: str, *, most: int = MAX_BYTES) -> str:
        if not (rel or "").strip() or (rel or "").strip() in {".", "./"}:
            raise WorkspaceError("need a file path")
        path = self.resolve(rel)
        if path.exists() and path.is_dir():
            raise WorkspaceError(f"is a directory: {rel}")
        data = content if isinstance(content, str) else str(content)
        encoded = data.encode("utf-8")
        if len(encoded) > most:
            raise WorkspaceError(f"write exceeds {most} bytes")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f".{path.name}.{os.getpid()}.part")
        try:  # moved into place when it is whole: a full disk leaves the old file as it was
            part.write_text(data, encoding="utf-8")
            if path.exists():
                part.chmod(path.stat().st_mode & 0o777)
            os.replace(part, path)
        except OSError:
            part.unlink(missing_ok=True)
            raise
        return f"wrote {rel} ({len(encoded)} bytes)"

    def edit(self, rel: str, old: str, new: str) -> str:
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError(f"not a file: {rel}")
        body = path.read_text(encoding="utf-8", errors="replace")
        if old not in body:
            raise WorkspaceError("old_string not found")
        if body.count(old) != 1:
            raise WorkspaceError("old_string matches more than once; make it unique")
        return self.write(rel, body.replace(old, new, 1))

    def glob(self, pattern: str) -> str:
        needle = (pattern or "*").replace("\\", "/")
        hits: list[str] = []
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if any(_is_git_dir(p) for p in rel.split("/")):
                continue
            if fnmatch.fnmatch(rel, needle) or fnmatch.fnmatch(path.name, needle):
                hits.append(rel)
            if len(hits) >= MAX_LIST:
                break
        if not hits:
            return "(no matches)"
        return "\n".join(hits)


#: Held from the look at a file until the new one stands in its place. So nobody sends one of that name in between, and nobody stops it.
CHANGING = threading.RLock()


class Made:
    """Which files of a chat its helpers made, and what stood in each of them when they had written it. That is kept beside the folder.

    A file that a person sent, or changed since, is not among them. So it is known which file may make room for a new one
    (``table_calc.Keeper``), whoever wants its name, and after a restart too."""

    def __init__(self, ws: SpaceWorkspace) -> None:
        self.ws, self.record = ws, ws.root.with_name(f"{ws.root.name}.made.json")

    def _all(self) -> dict[str, str]:
        try:
            return {str(k): str(v) for k, v in json.loads(self.record.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            return {}  # then nothing is known to be theirs

    def has(self, path: str) -> bool:
        made = self._all()
        try:
            found = self.ws.resolve(path)
            name = found.relative_to(self.ws.root).as_posix()
            return name in made and hashlib.sha256(found.read_bytes()).hexdigest() == made[name]
        except (OSError, ValueError):
            return False

    def add(self, path: str) -> None:
        """A helper has just written it, and ``CHANGING`` is held since before that."""
        with contextlib.suppress(OSError):  # a full disk: then it is not known to be theirs, and stays
            found = self.ws.resolve(path)
            made = {k: v for k, v in self._all().items() if (self.ws.root / k).is_file()}
            made[found.relative_to(self.ws.root).as_posix()] = hashlib.sha256(found.read_bytes()).hexdigest()
            part = self.record.with_name(f".{self.record.name}.{os.getpid()}.part")
            part.write_text(json.dumps(made, ensure_ascii=False), encoding="utf-8")
            os.replace(part, self.record)


def workspace_for(data_dir: Path, space_id: str) -> SpaceWorkspace:
    return SpaceWorkspace(data_dir / "spaces" / space_id / "ws")


def as_error(exc: BaseException) -> str:
    return f"DENIED: {exc}"


def preview_large(text: str, *, head: int = 5, tail: int = 5) -> dict[str, Any]:
    lines = text.splitlines()
    if len(lines) <= head + tail:
        return {"preview": text, "offloaded": False}
    shown = (
        "\n".join(lines[:head])
        + f"\n... [{len(lines) - head - tail} lines omitted] ...\n"
        + "\n".join(lines[-tail:])
    )
    return {"preview": shown, "offloaded": True, "lines": len(lines)}
