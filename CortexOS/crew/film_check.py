"""The check of a finished film. It looks at the file itself, and a film is only called done when this says so.

``look(path, want)`` gives a list, one line for each thing it looked at: ``{key, title, ok, said, at, where}``.
``ok`` is True, False, or None for what could not be looked at here, which is said too and never counted as good.

What is read from the file: whether every picture and all of the sound can be decoded, length and size, loudness and
peak (EBU R128), black and frozen stretches, the first picture, and the pictures at the moments when words must be on
them. The letters of each word are drawn once more and looked for in the finished picture, so a word that is cut off,
covered or missing is found. Words in a person's own clips are read by tesseract when it is installed. Without it the
list says that nobody has read them.
"""

from __future__ import annotations

import ipaddress
import os
import re
import shutil
import socket
import statistics
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat

from CortexOS.crew import film_draw, secret_mask, video

LOUD, PEAK = (-17.0, -13.0), -1.0
MOST_S, MOST_BYTES = 90.0, 200 * 1024 * 1024
BLACK_S, FROZEN_S = 0.2, 2.6
#: Words that come faster than this cannot be read. A voice says about three in a second.
MOST_WORDS_A_SECOND = 6.0
#: How sure the check must be that a word stands in the picture as it was drawn. 1 is exactly so.
SEEN = 0.6
#: A person may say yes to these: a clip may be dark or still on purpose. Nobody can say yes to the others.
MAY_ACCEPT = ("black", "frozen")

Stop = Callable[[], bool]


# -- what may not be on a screen -----------------------------------------------------------------

_LOCAL = re.compile(r"\b(?:localhost|[a-z0-9-]+\.(?:local|lan|internal|home\.arpa|ts\.net))\b(?::\d+)?|\b(?:\d{1,3}\.){3}\d{1,3}\b|\[?\b(?:fe80|fd[0-9a-f]{2}):[0-9a-f:]+|(?:[A-Z]:\\(?:Users|Documents)\\|/(?:home|Users|root|mnt|var)/)\S+", re.I)
_MAIL = re.compile(r"[A-Za-z0-9._%+-]+\s?@\s?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_OPEN_BOX = {"info", "hello", "hi", "sales", "contact", "support", "office", "enquiry", "enquiries", "inquiry", "admin", "service", "team", "order", "orders", "shop", "marketing", "hr", "jobs", "careers"}
_FREE_MAIL = re.compile(r"@(?:gmail|googlemail|yahoo|ymail|hotmail|outlook|live|icloud|me|aol|proton(?:mail)?|gmx|qq|163|126)\.", re.I)
#: A key as a camera or a reader of pictures gives it back: one long run of letters and figures.
_RUN = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}")


def must_not_show(text: str) -> str:
    """What in ``text`` may not be on a screen, named without repeating it. Empty when there is nothing."""
    if found := secret_mask.mask(text).found:
        return f"something that looks like a {found[0]}"
    run = _RUN.search(text)
    if run and len(re.findall(r"\d", run[0])) > 3 and not run[0].isdigit() and not re.fullmatch(r"(?:[a-z]+[-_])*[a-z]+[-_]?\d{0,8}", run[0], re.I):
        return "something that looks like a key"
    host = socket.gethostname().lower()
    for m in _LOCAL.finditer(text):
        word = m[0]
        if re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", word):
            try:
                where = ipaddress.ip_address(word)
            except ValueError:
                continue
            if where.is_private or where.is_loopback or where.is_link_local or where in ipaddress.ip_network("100.64.0.0/10"):
                return "an address of this computer or its network"
            continue
        return "a place on this computer" if word[0] == "/" or "\\" in word else "an address of this computer or its network"
    if len(host) > 5 and re.search(r"\d|-", host) and re.search(rf"\b{re.escape(host)}\b", text, re.I):
        return "the name of this computer"
    for m in _MAIL.finditer(text):
        box = re.sub(r"\s", "", m[0]).lower()
        if _FREE_MAIL.search(box) or box.split("@")[0] not in _OPEN_BOX:
            return "a person's email address"
    return ""


# -- reading the file ---------------------------------------------------------------------------------


def _line(key: str, title: str, ok: bool | None, said: str, at: float | None = None, **more: Any) -> dict[str, Any]:
    return {"key": key, "title": title, "ok": ok, "said": said, "at": None if at is None else round(at, 1), **more}


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def _nice(command: list[str]) -> list[str]:
    return ["nice", "-n", "5", *command] if os.name == "posix" and shutil.which("nice") else command


def measure(path: Path, *, sound: bool = True, stop: Stop = lambda: False) -> dict[str, Any]:
    """Everything one pass through the whole file can tell. A picture or a sound that cannot be decoded is an error in it."""
    filters = ["-vf", f"blackdetect=d={BLACK_S}:pic_th=0.98:pix_th=0.10,freezedetect=n=-68dB:d={FROZEN_S}"]
    if sound:
        filters += ["-af", "ebur128=peak=true"]
    try:
        _, said = video.run(_nice([video.ffmpeg(), "-nostdin", "-hide_banner", "-threads", "1", *video.CLOSED, "-f", "mov", "-i", str(path), *filters, "-f", "null", "-"]), 600, stop=stop)
    except RuntimeError as exc:
        return {"broken": str(exc)[-200:], "errors": 1, "black": [], "frozen": [], "loud": None, "peak": None}
    ends = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", said)]
    frozen: list[tuple[float, float]] = []
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", said)]
    stops = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", said)]
    whole = video.told(said)["seconds"]
    for i, a in enumerate(starts):
        frozen.append((a, stops[i] if i < len(stops) else whole))
    summary = said.rsplit("Summary:", 1)[-1] if "Summary:" in said else ""
    loud = re.search(r"\bI:\s+(-?[\d.]+|-inf) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+|-?inf) dBFS", summary)
    errors = len(re.findall(r"(?:Error while decoding|error while decoding|Invalid data|corrupt|concealing \d+|missing picture)", said))
    return {"broken": "", "errors": errors, "black": ends, "frozen": frozen, "loud": _number(loud), "peak": _number(peak)}


def _number(found: re.Match[str] | None) -> float | None:
    if found is None:
        return None
    return -99.0 if "inf" in found[1] else float(found[1])


def pictures(path: Path, times: Iterable[float], size: tuple[int, int], *, stop: Stop = lambda: False) -> Iterator[tuple[float, Image.Image]]:
    """The finished pictures at these moments, in grey, in one pass."""
    wanted = sorted({max(0, round(t * video.FPS)) for t in times})
    if not wanted:
        return
    choose = "+".join(f"eq(n\\,{n})" for n in wanted)
    work = subprocess.Popen(  # noqa: S603
        [video.ffmpeg(), "-nostdin", "-loglevel", "error", "-threads", "1", *video.CLOSED, "-f", "mov", "-i", str(path), "-map", "0:v:0", "-vf", f"select='{choose}',format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=video.quiet_env(), start_new_session=True,
    )  # fmt: skip
    try:
        assert work.stdout is not None
        for n in wanted:
            if stop():
                raise video.Stopped
            raw = work.stdout.read(size[0] * size[1])
            if len(raw) < size[0] * size[1]:
                return
            yield n / video.FPS, Image.frombytes("L", size, raw)
    finally:
        work.kill()
        work.wait()


def likeness(picture: Image.Image, mask: Image.Image) -> float:
    """How much ``picture`` looks like the white letters of ``mask``: 1 the same, 0 not at all. Dark on light counts as light on dark."""
    a, b = picture.tobytes(), mask.tobytes()
    if len(a) != len(b) or not a:
        return 0.0
    try:
        return abs(statistics.correlation(a, b))
    except statistics.StatisticsError:  # one flat colour
        return 0.0


def _words_there(picture: Image.Image, group: Mapping[str, Any], size: tuple[int, int]) -> list[str]:
    """Words of a group that do not stand in the picture as they were drawn."""
    (x0, y0, x1, y1), mask = film_draw.shows(group, size)
    if x1 <= x0 or y1 <= y0:
        return [w["text"] for w in group["words"]]
    seen, high = picture.crop((x0, y0, x1, y1)), group["size"] * film_draw.LINE
    out = []
    for w in group["words"]:
        a, b = round(w["x"] - x0) - 2, round(w["y"] - y0)
        box = (a, b, round(a + w["w"] + 4), round(b + high))
        whole = w["x"] >= 0 and w["y"] >= 0 and w["x"] + w["w"] <= size[0] and w["y"] + high <= size[1]
        if not whole or likeness(seen.crop(box), mask.crop(box)) < SEEN:
            out.append(w["text"])
    return out


def _cut_edge(picture: Image.Image) -> str:
    """The side where something with strong lines runs out of a drawn picture, which has a plain edge everywhere."""
    w, h = picture.size
    for name, box in (("left", (0, 0, 5, h)), ("right", (w - 5, 0, w, h)), ("upper", (0, 0, w, 5)), ("lower", (0, h - 5, w, h))):
        strip = picture.crop(box)
        low, high = strip.getextrema()
        if high - low > 70:  # type: ignore[operator]
            return name
    return ""


def empty(picture: Image.Image) -> bool:
    """One field of colour, or nearly: nothing that makes a person stop and look."""
    small = picture.resize((160, max(1, 160 * picture.height // picture.width)))
    usual = max(range(256), key=small.histogram().__getitem__)
    off = ImageChops.difference(small, Image.new("L", small.size, usual)).point(lambda v: 255 if v > 30 else 0)
    return ImageStat.Stat(off).mean[0] / 255 < 0.006


def tesseract() -> str:
    said = os.environ.get("CREW_TESSERACT", "").strip()
    return "" if said == "0" else said or shutil.which("tesseract") or ""


def read_words(picture: Image.Image, *, twice: bool = False, stop: Stop = lambda: False) -> str:
    """The words in a picture, as well as tesseract can read them. ``twice`` reads it once more enlarged: a small label
    that is missed at one size is often read at the other. It can still miss one, and the list says so."""
    out = []
    with tempfile.TemporaryDirectory(prefix="film-") as temp:
        path = Path(temp) / "look.png"
        for times in (1, 2) if twice else (1,):
            (picture if times == 1 else picture.resize((picture.width * times, picture.height * times))).save(path)
            try:
                said, _ = video.run(_nice([tesseract(), str(path), "-", "--psm", "11"]), 60, stop=stop, env=video.quiet_env() | {"OMP_THREAD_LIMIT": "1"})
            except RuntimeError:
                continue
            out.append(said.decode("utf-8", "replace"))
    return "\n\n".join(out)


# -- the list ---------------------------------------------------------------------------------------------


def look(path: Path, want: Mapping[str, Any], *, stop: Stop = lambda: False) -> list[dict[str, Any]]:
    """The whole check. ``want`` says what the film should be:

    ``size``, ``seconds``, ``sound`` (it should have some), ``voice`` [(at, until, words)], ``captions`` (as ``film_draw.spread``
    gives them, in seconds of the film), ``scenes`` [{at, until, own, drawn}], ``texts`` [(where, words, at)].
    """
    size = (int(want["size"][0]), int(want["size"][1]))
    facts, out = video.about(path), []
    saw = measure(path, sound=facts["sound"], stop=stop) if facts["video"] else {"broken": "no picture"}
    plays = facts["video"] == "h264" and not saw["broken"] and not saw.get("errors")
    out.append(_line("plays", "It plays from start to end", plays, "Every picture and all of the sound were read." if plays else "The file is broken or not a film that phones and mail programs can play."))
    if not facts["video"] or saw["broken"]:
        return out
    seconds = facts["seconds"]
    right = abs(seconds - want["seconds"]) <= 0.35 and seconds <= MOST_S + 0.5
    out.append(_line("length", "Length", right, f"{seconds:.0f} seconds." if right else f"It lasts {seconds:.1f} seconds and should last {want['seconds']:.1f}." if seconds <= MOST_S + 0.5 else f"It is longer than {MOST_S:.0f} seconds."))
    right = (facts["width"], facts["height"]) == size and facts["bytes"] <= MOST_BYTES
    out.append(_line("size", "Size", right, f"{facts['width']} by {facts['height']}, {facts['bytes'] / 1e6:.1f} MB." if right else f"It is {facts['width']} by {facts['height']} and should be {size[0]} by {size[1]}."))
    out += _sound(path, want, facts, saw, stop)
    for key, name, held in (("black", "No black stretch", saw["black"]), ("frozen", "Nothing stands still too long", saw["frozen"])):
        first = held[0] if held else None
        out.append(_line(key, name, not held, "None found." if not first else f"The picture is {key} from {clock(first[0])} to {clock(first[1])}.", first and first[0], until=first and round(first[1], 2)))
    out += _seen(path, want, size, stop)
    return out


def _sound(path: Path, want: Mapping[str, Any], facts: Mapping[str, Any], saw: Mapping[str, Any], stop: Stop) -> list[dict[str, Any]]:
    if not want.get("sound"):
        ok = not facts["sound"]
        return [_line("sound", "Sound", ok, "None. The words are on the screen." if ok else "It has sound, and it should have none.")]
    if not facts["sound"] or saw["loud"] is None or saw["loud"] < -60:
        return [_line("sound", "Sound", False, "It should have sound and it is silent.", 0.0)]
    loud, peak = saw["loud"], saw["peak"] if saw["peak"] is not None else 0.0
    out = [
        _line("loud", "Loudness", LOUD[0] <= loud <= LOUD[1], f"{loud:.1f} LUFS, where {LOUD[0]:.0f} to {LOUD[1]:.0f} is right for phones and rooms.", value=loud),
        _line("peak", "Loudest moment", peak <= PEAK, f"{peak:.1f} dB, at most {PEAK:.0f}.", value=peak),
    ]
    if want.get("voice"):
        lost = next(((a, words) for a, b, words in want["voice"] if _level(path, a, b, stop) < -40), None)
        out.append(_line("voice", "The voice is there for every line", lost is None, f"{len(want['voice'])} of {len(want['voice'])} lines heard." if lost is None else f"At {clock(lost[0])} the voice is missing: \"{lost[1][:60]}\".", lost and lost[0]))
    return out


def _level(path: Path, start: float, end: float, stop: Stop) -> float:
    """The mean level of a stretch, in dB."""
    _, said = video.run([video.ffmpeg(), "-nostdin", "-hide_banner", "-threads", "1", *video.CLOSED, "-ss", f"{start:.2f}", "-t", f"{max(0.2, end - start):.2f}", "-f", "mov", "-i", str(path), "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"], 60, stop=stop)
    found = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", said)
    return _number(found) if found else -99.0  # type: ignore[return-value]


def _seen(path: Path, want: Mapping[str, Any], size: tuple[int, int], stop: Stop) -> list[dict[str, Any]]:
    """What only the pictures themselves can tell: the first one, the words, the edges, and what is written in them."""
    groups, scenes = list(want.get("captions") or []), list(want.get("scenes") or [])
    words_at = {round(max(g["at"], g["until"] - 0.1) * video.FPS): g for g in groups}
    edge_at = {round((s["until"] - 0.2) * video.FPS): s for s in scenes if s.get("drawn")}
    can_read = bool(tesseract())
    read_at: set[int] = set()
    own_at: set[int] = set()
    for s in scenes:
        if s.get("own"):
            t = s["at"] + 0.4
            while t < s["until"]:
                own_at.add(round(t * video.FPS))
                t += 1.0
        elif s.get("drawn"):
            read_at.add(round((s["until"] - 0.2) * video.FPS))
    read_at |= own_at
    every = {0, *words_at, *edge_at, *(read_at if can_read else ())}
    gone: list[tuple[float, str]] = []
    cut: list[tuple[float, str]] = []
    bad: list[tuple[float, str]] = []
    first_empty, before = True, None
    for t, picture in pictures(path, [n / video.FPS for n in every], size, stop=stop):
        n = round(t * video.FPS)
        if n == 0:
            first_empty = empty(picture)
        if (group := words_at.get(n)) and (lost := _words_there(picture, group, size)):
            gone.append((t, f'"{lost[0]}"' if len(lost) == 1 else f'"{group["text"][:60]}"'))
        if n in edge_at and (side := _cut_edge(picture)):
            cut.append((t, side))
        if can_read and n in read_at:
            small = picture.resize((240, 240))
            if before is None or ImageStat.Stat(ImageChops.difference(small, before)).mean[0] > 1.2:
                if what := must_not_show(read_words(picture, twice=n in own_at, stop=stop)):
                    bad.append((t, what))
            before = small
    out = [_line("first", "The first picture has something on it", not first_empty, "Yes." if not first_empty else "It is one empty field, and that is what people see before they press play.", 0.0 if first_empty else None)]
    fast = next((g for g in groups if not g.get("title") and len(g["words"]) / max(0.01, g["until"] - g["at"]) > MOST_WORDS_A_SECOND), None)
    wrong = gone[0] if gone else None
    if groups or edge_at:
        said = f"{len(groups)} pieces of text found where they belong." if groups else "Nothing runs out of the picture."
        if wrong:
            said = f"At {clock(wrong[0])} {wrong[1]} is cut off, covered or missing."
        elif cut:
            said = f"At {clock(cut[0][0])} something is cut off at the {cut[0][1]} edge."
        elif fast:
            said = f"At {clock(fast['at'])} the words are gone before they can be read: \"{fast['text'][:60]}\"."
        at = wrong[0] if wrong else cut[0][0] if cut else fast["at"] if fast else None
        out.append(_line("words", "Words are whole and long enough on the screen", at is None, said, at))
    for where, text, at in want.get("texts") or []:
        if what := must_not_show(text):
            bad.append((at, f"{what} ({where})"))
    bad.sort()
    own = [s for s in scenes if s.get("own")]
    if bad:
        out.append(_line("private", "No key, inside address or private email", False, f"At {clock(bad[0][0])} there is {bad[0][1]}. The film is held back until it is gone.", bad[0][0]))
    elif own and not can_read:
        out.append(_line("private", "No key, inside address or private email", None, f"Not in the words of the film. What is written inside your own {'clip' if len(own) == 1 else 'clips'} was not read: this computer has no program for it (tesseract). Look yourself, from {clock(own[0]['at'])}.", own[0]["at"]))
    else:
        out.append(_line("private", "No key, inside address or private email", True, "None found in the words, nor in what a program could read in your clips. It can miss small print." if own else "None found in the words and in the pictures." if can_read else "None found in the words."))
    return out


def passed(lines: Sequence[Mapping[str, Any]], accepted: Iterable[str] = ()) -> bool:
    """Whether the film may be called done. A line that could not be looked at does not stop it: it is shown."""
    fine = {k for k in accepted if k in MAY_ACCEPT}
    return bool(lines) and all(x["ok"] is not False or x["key"] in fine for x in lines)
