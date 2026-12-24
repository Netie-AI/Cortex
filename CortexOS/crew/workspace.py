"""Per-space jailed filesystem. Original Cortex code.

DeepAgents MIT pattern (filesystem tools + permission at the tool boundary),
not a vendor copy and not a second dag_runner. Every path is resolved under
``data/crew/spaces/<id>/ws``. Escape attempts fail closed.
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any

MAX_BYTES = 256 * 1024
MAX_LIST = 200
READ_LINES = 200


class WorkspaceError(ValueError):
    """Path or size refused. The agent must report this, not retry blindly."""


def _is_git_dir(part: str) -> bool:
    # Windows and macOS fold case and trailing dots/spaces, so ".GIT" and ".git." are .git.
    return part.rstrip(". ").lower() == ".git"


_BINARY = (
    (b"%PDF-", "a PDF"), (b"\x89PNG", "a PNG picture"), (b"\xff\xd8\xff", "a JPG picture"), (b"GIF8", "a GIF picture"), (b"II*\x00", "a TIFF picture"), (b"MM\x00*", "a TIFF picture"),
    (b"\xd0\xcf\x11\xe0", "an old Office file"), (b"SQLite format 3\x00", "a database"), (b"\x1f\x8b", "a packed file"), (b"ID3", "a sound file"),
)  # fmt: skip
_PACKED = {".docx": "a Word file", ".xlsx": "an Excel workbook", ".xlsm": "an Excel workbook", ".pptx": "slides"}


def kind_of_binary(path: Path) -> str:
    """What a file is when it holds no text, from its first bytes. Empty for text."""
    with path.open("rb") as src:
        head = src.read(4096)
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return ""  # text in two bytes for each letter
    if head.startswith(b"PK\x03\x04"):
        return _PACKED.get(path.suffix.lower(), "a zip file")
    if head[:4] == b"RIFF":
        return "a WebP picture" if head[8:12] == b"WEBP" else "a sound or film file"
    if head[4:8] == b"ftyp":
        return "an iPhone picture" if head[8:12] in {b"heic", b"heix", b"mif1", b"hevc"} else "a film or sound file"
    known = next((what for start, what in _BINARY if head.startswith(start)), "")
    return known or ("a file with no text in it" if b"\0" in head else "")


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
        if what := kind_of_binary(path):
            return self._instead(rel, path, what)
        if path.stat().st_size > MAX_BYTES:
            raise WorkspaceError(f"file exceeds {MAX_BYTES} bytes; glob or split it")
        raw = path.read_bytes()
        lines = raw.decode("utf-16" if raw[:2] in {b"\xff\xfe", b"\xfe\xff"} else "utf-8", errors="replace").splitlines()
        start = max(0, int(offset))
        stop = start + max(1, min(int(limit), 2000))
        chunk = lines[start:stop]
        header = f"# {rel} lines {start + 1}-{start + len(chunk)} of {len(lines)}\n"
        return header + "\n".join(chunk)

    def _instead(self, rel: str, path: Path, what: str) -> str:
        """Letters made out of a picture would only be noise. Say what it is and what to read in its place."""
        copies = sorted(
            p.relative_to(self.root).as_posix() for p in path.parent.iterdir()
            if p.is_file() and p != path and p.suffix in {".md", ".csv"} and p.stem.startswith(f"{path.stem}_")
        )[:20]  # fmt: skip
        if copies:
            return f"# {rel} is {what}, not text. Read its copy instead: {', '.join(copies)}"
        return f"# {rel} is {what}, not text, and it has no text copy here, because it could not be read. Tell the person, and ask for a text, CSV or clearer version."

    def write(self, rel: str, content: str) -> str:
        if not (rel or "").strip() or (rel or "").strip() in {".", "./"}:
            raise WorkspaceError("need a file path")
        path = self.resolve(rel)
        if path.exists() and path.is_dir():
            raise WorkspaceError(f"is a directory: {rel}")
        data = content if isinstance(content, str) else str(content)
        encoded = data.encode("utf-8")
        if len(encoded) > MAX_BYTES:
            raise WorkspaceError(f"write exceeds {MAX_BYTES} bytes")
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
        if what := kind_of_binary(path):
            raise WorkspaceError(f"{rel} is {what}, not text, so it cannot be changed this way")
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
