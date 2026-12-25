"""A person's own clips and pictures, taken in so that nothing else on this computer can come in with them.

A film file can name other files: a playlist lists them, a QuickTime file can point to its data, and ffmpeg can
also open addresses, pipes and lists. So:

- the name a person gives is only words on the page. On the disk a file has a name of ours, made with ``O_EXCL``;
- the first bytes decide what it is. MP4, MOV, WebM, JPEG and PNG are taken, everything else is refused;
- ffmpeg is told the one reader for that kind, may use only the ``file`` protocol, and never follows a pointer;
- what is used later is a new copy of only the picture and the sound. The file that was given stays as it is;
- a path is looked at again each time: inside the film's own folder, a plain file, not a link.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from CortexOS.crew import video
from CortexOS.crew.outputs_figures import OutputError, clean

MOST_BYTES = 400 * 1024 * 1024
MOST_S = 600.0
#: How much of a long clip is kept to choose from.
KEPT_S = 180.0
MOST_CLIPS = 30
LONG_EDGE = 1920
TAKES = "Give an MP4, MOV or WebM clip, or a JPEG or PNG picture."
_ID = re.compile(r"[0-9a-f]{32}")
#: The reader for each kind. A mov file may not name another file for its data.
_READ = {"mov": [*video.CLOSED, "-enable_drefs", "0", "-use_absolute_path", "0", "-f", "mov"], "matroska": [*video.CLOSED, "-f", "matroska"]}


def kind_of(head: bytes) -> str:
    """What the first bytes say it is: ``mov``, ``matroska``, ``picture`` or nothing we take."""
    if head[4:8] == b"ftyp" or head[4:8] in {b"moov", b"wide"}:
        return "mov"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "matroska"
    if head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n":
        return "picture"
    return ""


def inside(folder: Path, name: str) -> Path:
    """A file of this film. A link, a folder or anything outside is refused, whoever put it there."""
    root = folder.resolve()
    path = root / name
    try:
        plain = stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        plain = False
    if not plain or path.parent != root or path.resolve() != path:
        raise OutputError("That clip is not here any more. Add it again.", status=404)
    return path


class Arriving:
    """A file while it comes in. Written once, under a name of ours."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder, self.id = folder, uuid.uuid4().hex
        self.path = folder / f"clip-{self.id}.own"
        self.size, self.head = 0, b""
        self._file = os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600), "wb")

    def write(self, piece: bytes) -> None:
        if len(self.head) < 16:
            self.head = (self.head + piece[:16])[:16]
            if len(self.head) == 16 and not kind_of(self.head):
                raise OutputError(f"This is not a clip or a picture. {TAKES}")
        self.size += len(piece)
        if self.size > MOST_BYTES:
            raise OutputError(f"That clip is larger than {MOST_BYTES // 1024 // 1024} MB. Cut it shorter first.", status=413)
        self._file.write(piece)

    def close(self) -> None:
        self._file.close()

    def drop(self) -> None:
        self.close()
        for one in self.folder.glob(f"clip-{self.id}*"):
            one.unlink(missing_ok=True)


def take(came: Arriving, name: str, *, stop: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """Look into the file and make the copy that films use: ``{id, name, kind, seconds, width, height, sound}``."""
    came.close()
    kind = kind_of(came.head)
    if not kind:
        raise OutputError(f"This is not a clip or a picture. {TAKES}")
    given, shown = inside(came.folder, came.path.name), clean(re.sub(r"[/\\]", " ", str(name or "")), 80) or "Clip"
    if kind == "picture":
        facts = _picture(given, came.folder / f"clip-{came.id}.jpg")
    else:
        facts = _clip(given, came.folder, came.id, kind, stop)
    return {"id": came.id, "name": shown, "size": came.size, **facts}


def _picture(given: Path, out: Path) -> dict[str, Any]:
    try:
        with Image.open(given, formats=("JPEG", "PNG")) as opened:
            if opened.width * opened.height > 80_000_000 or min(opened.size) < 200:
                raise OutputError("Use a picture of at least 200 pixels a side and at most 80 million in all.")
            made = ImageOps.exif_transpose(opened)
            if made.mode in {"RGBA", "LA", "P"}:
                made = Image.alpha_composite(Image.new("RGBA", made.size, "white"), made.convert("RGBA"))
            made = made.convert("RGB")
    except OutputError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OutputError("This picture could not be read.") from exc
    made.thumbnail((3840, 3840), Image.Resampling.LANCZOS)
    made.save(out, "JPEG", quality=92)  # a new file: no place where it was taken, no name of a phone
    small = out.with_name(out.stem + "-small.jpg")
    made.thumbnail((640, 640), Image.Resampling.LANCZOS)
    made.save(small, "JPEG", quality=84)
    return {"kind": "picture", "seconds": 0.0, "width": made.width, "height": made.height, "sound": False}


def _clip(given: Path, folder: Path, clip_id: str, kind: str, stop: Callable[[], bool]) -> dict[str, Any]:
    broken = "This clip could not be read. " + TAKES
    look = _about(given, kind)
    if not look["video"] or look["seconds"] <= 0:
        raise OutputError(broken)
    if look["seconds"] > MOST_S or look["width"] * look["height"] > 8192 * 4320:
        raise OutputError(f"This clip is too long or too large. Use at most {MOST_S / 60:.0f} minutes.")
    out = folder / f"clip-{clip_id}.mp4"
    edge = LONG_EDGE
    fit = f"scale=w='if(gte(iw,ih),min({edge},iw),-2)':h='if(gte(iw,ih),-2,min({edge},ih))',scale=trunc(iw/2)*2:trunc(ih/2)*2,fps={video.FPS},setsar=1,format=yuv420p"
    try:
        video.run(
            ["nice", "-n", "5"] * (os.name == "posix") + [video.ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-threads", "1", *_READ[kind], "-i", str(given), "-t", str(KEPT_S), "-map", "0:v:0", "-map", "0:a:0?", "-vf", fit, "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "18", "-g", "30", "-threads", "1", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-map_metadata", "-1", "-map_chapters", "-1", "-dn", "-sn", "-movflags", "+faststart", str(out)],
            900, stop=stop,
        )  # fmt: skip
        found = video.about(out)
        video.picture_at(out, min(0.4, found["seconds"] / 2)).save(folder / f"clip-{clip_id}-small.jpg", "JPEG", quality=84)
    except (RuntimeError, OutputError) as exc:
        out.unlink(missing_ok=True)
        raise OutputError(broken) from exc
    if not found["video"] or found["seconds"] < 0.4:
        out.unlink(missing_ok=True)
        raise OutputError("This clip is shorter than half a second.")
    return {"kind": "clip", "seconds": round(found["seconds"], 2), "width": found["width"], "height": found["height"], "sound": found["sound"], "whole": round(look["seconds"], 1)}


def _about(path: Path, kind: str) -> dict[str, Any]:
    """Like ``video.about``, with the one reader that fits the first bytes."""
    import subprocess

    got = subprocess.run([video.ffmpeg(), "-nostdin", "-hide_banner", *_READ[kind], "-i", str(path)], capture_output=True, timeout=60, check=False, env=video.quiet_env())  # noqa: S603
    return video.told(got.stderr.decode("utf-8", "replace"))


def used(folder: Path, clip: Mapping[str, Any], *, small: bool = False) -> Path:
    """The copy that films use, or its small picture."""
    clip_id = str(clip.get("id") or "")
    if not _ID.fullmatch(clip_id):
        raise OutputError("There is no clip with that id.", status=404)
    return inside(folder, f"clip-{clip_id}-small.jpg" if small else f"clip-{clip_id}.{'jpg' if clip.get('kind') == 'picture' else 'mp4'}")


def forget(folder: Path, clip_id: str) -> None:
    if _ID.fullmatch(clip_id):
        for one in folder.glob(f"clip-{clip_id}*"):
            one.unlink(missing_ok=True)
