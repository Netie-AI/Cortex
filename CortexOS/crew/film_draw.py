"""What a film draws itself: the spoken words over the picture, the cards at its ends, and a person's own pictures.

Slides are drawn by deck-engine. Everything here is drawn by Pillow with a font of this computer, so a film of
somebody's own clips needs no other program. Colours of the company are only taken where they can be read.

The spoken words stand in one place all through the film. A word waits in a lighter tone, takes the company's
colour while it is said, and stays dark after. ``spread`` decides where each word stands and when it shows, before
anything is drawn, so the check (``film_check``) knows what must be in the finished picture, where and when.
"""

from __future__ import annotations

import base64
import io
import os
import re
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from CortexOS.crew import video
from CortexOS.crew.outputs_deck import contrast_on_white, readable
from CortexOS.crew.outputs_figures import OutputError

INK, WHITE, MARK = "#14211E", "#FFFFFF", "#8FE3D0"
#: For each shape: (left, right, top, foot) of the place of the spoken words in the finished picture, and their size.
PLACE: dict[str, tuple[int, int, int, int, int]] = {
    "16:9": (108, 1812, 884, 1024, 48),
    "9:16": (71, 984, 1330, 1512, 62),
    "1:1": (68, 1012, 898, 1034, 50),
}
#: The bar before the words, and the room it takes.
BAR, INDENT = 6, 26
LINE = 1.3
_CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")

_LATIN = ["Inter-SemiBold.otf", "Inter-SemiBold.ttf", "NotoSans-SemiBold.ttf", "seguisb.ttf", "NotoSans-Bold.ttf", "OpenSans-Semibold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
_ASIAN = ["NotoSansCJK-Bold.ttc", "NotoSansCJK-Medium.ttc", "NotoSansCJK-Regular.ttc", "NotoSansSC-Bold.otf", "SourceHanSansSC-Bold.otf", "msyhbd.ttc", "PingFang.ttc", "wqy-zenhei.ttc", "wqy-microhei.ttc"]
_FOLDERS = ("/usr/share/fonts", "/usr/local/share/fonts", "C:/Windows/Fonts", "/System/Library/Fonts", "/Library/Fonts")


# -- fonts --------------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _found(asian: bool, own: str) -> str:
    if own and not asian:
        return own
    held: dict[str, str] = {}
    for root in _FOLDERS:
        for folder, _, names in os.walk(root):
            for name in names:
                held.setdefault(name.lower(), os.path.join(folder, name))
    return next((held[n.lower()] for n in (_ASIAN if asian else _LATIN) if n.lower() in held), "")


@lru_cache(maxsize=64)
def _font(asian: bool, size: int, own: str) -> Any:
    path = _found(asian, own)
    if not path:
        return None if asian else ImageFont.load_default(size)
    return ImageFont.truetype(path, size, index=2 if path.endswith("CJK-Bold.ttc") or path.endswith("CJK-Medium.ttc") or path.endswith("CJK-Regular.ttc") else 0)


def font(text: str, size: int) -> Any:
    """A font that has every letter of ``text``. None on this computer is said in words, never drawn as empty boxes."""
    asian = bool(_CJK.search(text))
    made = _font(asian, size, os.environ.get("CREW_FILM_FONT", "").strip())
    if made is None or not _has(made, text):
        raise OutputError("This computer has no font for these words, so they cannot be put in a film. Whoever runs it can add one (for Chinese: fonts-noto-cjk).", status=503)
    return made


def _has(made: Any, text: str) -> bool:
    empty = bytes(made.getmask("\U0010fffd"))
    return not empty or all(bytes(made.getmask(c)) != empty for c in set(text) if not c.isspace())


def _wide(text: str, size: int) -> float:
    return float(font(text, size).getlength(text))


# -- where the spoken words stand -------------------------------------------------------------


def tokens(text: str) -> list[str]:
    """Words, or single signs where a language writes without spaces. A stop stays with what it follows."""
    out: list[str] = []
    for word in text.split():
        for piece in re.findall(r"[\u2e80-\u2fff\u3040-\u9fff\uf900-\ufaff]|[^\u2e80-\u2fff\u3040-\u9fff\uf900-\ufaff]+", word):
            if out and re.fullmatch(r"[\u3000-\u303f\uff00-\uffef.,!?;:]+", piece) and _CJK.search(out[-1]):
                out[-1] += piece
            else:
                out.append(piece)
    return out


def _gap(before: str, after: str, size: int) -> float:
    return 0.0 if _CJK.search(before[-1]) or _CJK.search(after[0]) else _wide(" ", size) if not _CJK.search(before + after) else size * 0.25


def _rows(words: Sequence[Mapping[str, Any]], size: int, room: float) -> list[tuple[int, int, float]]:
    """Lines of at most ``room``: (first word, word after the last, width)."""
    out, start, used = [], 0, 0.0
    for i, w in enumerate(words):
        need = _wide(w["text"], size)
        gap = _gap(words[i - 1]["text"], w["text"], size) if i > start else 0.0
        if i > start and used + gap + need > room:
            out.append((start, i, used))
            start, used, gap = i, 0.0, 0.0
        used += gap + need
    out.append((start, len(words), used))
    return out


def _parts(words: Sequence[Mapping[str, Any]], size: int, room: float) -> list[tuple[int, int]]:
    """The words in groups of at most two lines, about even, and rather cut where the sentence takes a breath."""
    n = len(words)
    best: list[tuple[float, int]] = [(0.0, 0)] + [(1e9, 0)] * n
    for end in range(1, n + 1):
        for start in range(end - 1, -1, -1):
            rows = _rows(words[start:end], size, room)
            if len(rows) > 2:
                break
            full = sum(r[2] for r in rows) / (2 * room)
            cost = 1.0 + (1 - full) ** 2 + (0.0 if end == n or re.search(r"[,.;:?!\u3001\u3002\uff0c]$", words[end - 1]["text"]) else 0.35) + (0.8 if end - start == 1 and n > 1 else 0)
            if best[start][0] + cost < best[end][0]:
                best[end] = (best[start][0] + cost, start)
    out, end = [], n
    while end > 0:
        out.append((best[end][1], end))
        end = best[end][1]
    return out[::-1]


def spread(words: Sequence[Mapping[str, Any]], shape: str, seconds: float) -> list[dict[str, Any]]:
    """Groups of words with their place and time: ``{text, at, until, box, words: [{text, x, y, w, at, until}]}``."""
    if not words:
        return []
    left, right, top, foot, size = PLACE[shape]
    room = right - left - INDENT
    for w in words:  # one word wider than the picture: smaller, never cut
        while size > 24 and _wide(w["text"], size) > room:
            size -= 2
    high = size * LINE
    out = []
    for start, end in _parts(words, size, room):
        group = words[start:end]
        rows = _rows(group, size, room)
        if len(rows) == 2:  # two lines of about the same length read better than a full one and a rest
            tight = room
            while tight > room * 0.5 and len(_rows(group, size, tight - 20)) == 2:
                tight -= 20
            rows = _rows(group, size, tight)
        y0 = top + (foot - top - high * len(rows)) / 2
        placed, widest = [], 0.0
        for k, (a, b, used) in enumerate(rows):
            x = float(left + INDENT)
            for i in range(a, b):
                w = group[i]
                wide = _wide(w["text"], size)
                placed.append({"text": w["text"], "x": round(x, 1), "y": round(y0 + k * high, 1), "w": round(wide, 1), "at": w["at"], "until": w["until"]})
                x += wide + (_gap(w["text"], group[i + 1]["text"], size) if i + 1 < b else 0)
            widest = max(widest, used)
        text = "".join(w["text"] + (" " if i + 1 < len(group) and _gap(w["text"], group[i + 1]["text"], size) else "") for i, w in enumerate(group))
        out.append({"text": text, "at": group[0]["at"], "until": group[-1]["until"], "size": size, "box": [left, round(y0), round(INDENT + widest), round(high * len(rows))], "words": placed})
    for i, one in enumerate(out):
        after = out[i + 1]["at"] - 0.06 if i + 1 < len(out) else seconds
        one["at"] = round(max(0.0 if i == 0 else out[i - 1]["until"], one["at"] - 0.12), 3)
        # The last words stay, unless much more of the picture comes after them.
        one["until"] = round(one["until"] + 1.6 if i + 1 == len(out) and after - one["until"] > 3.5 else after, 3)
    return out


def heading(text: str, shape: str, seconds: float, at: float = 0.0) -> dict[str, Any]:
    """A title over somebody's own clip or picture, at the top. All of it at once."""
    left, right, _, _, size = PLACE[shape]
    top = {"16:9": 74, "9:16": 200, "1:1": 64}[shape]
    size = round(size * 1.25)
    words: list[dict[str, Any]] = [{"text": t, "at": at, "until": seconds} for t in tokens(text)]
    while size > 28 and len(_rows(words, size, right - left - INDENT)) > 2:
        size -= 2
    rows, high = _rows(words, size, right - left - INDENT), size * LINE
    placed = []
    for k, (a, b, _) in enumerate(rows):
        x = float(left + INDENT)
        for i in range(a, b):
            wide = _wide(words[i]["text"], size)
            placed.append({"text": words[i]["text"], "x": round(x, 1), "y": round(top + k * high, 1), "w": round(wide, 1), "at": -1, "until": -1})
            x += wide + (_gap(words[i]["text"], words[i + 1]["text"], size) if i + 1 < b else 0)
    return {"text": text, "at": at, "until": seconds, "size": size, "title": True, "box": [left, top, round(INDENT + max(r[2] for r in rows)), round(high * len(rows))], "words": placed}


# -- painting them --------------------------------------------------------------------------------


def yuv(colour: str) -> tuple[int, int, int]:
    """A colour as video keeps it (BT.709, limited range)."""
    r, g, b = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return round(16 + 219 * y), round(128 + 224 * (b - y) / 1.8556), round(128 + 224 * (r - y) / 1.5748)


class Words:
    """The spoken words of one scene. ``over(planes, t)`` gives the picture with them on it."""

    def __init__(self, plan: Mapping[str, Any], what: Mapping[str, Any]) -> None:
        self.size = (int(plan["size"][0]), int(plan["size"][1]))
        self.dark = bool(what.get("dark"))
        accent = str(what.get("accent") or video.PLAIN_ACCENT)
        self.full, self.lit = yuv(WHITE if self.dark else INK), yuv(MARK if self.dark else readable(accent))
        self.groups = [self._drawn(g) for g in what["captions"]]
        self.shade = self._shades(what) if what.get("shade") else None

    def _drawn(self, group: Mapping[str, Any]) -> dict[str, Any]:
        x, y, w, h = group["box"]
        x0, y0 = max(0, video._even(x - 8)), max(0, video._even(y - 6))
        x1, y1 = min(self.size[0], video._even(x + w + 14)), min(self.size[1], video._even(y + h + 10))
        size, made = (x1 - x0, y1 - y0), []
        for one in group["words"]:
            mask = Image.new("L", size, 0)
            ImageDraw.Draw(mask).text((one["x"] - x0, one["y"] - y0 + group["size"] * (LINE - 1) / 2), one["text"], fill=255, font=font(one["text"], group["size"]))
            made.append((one["at"], one["until"], mask))
        bar = Image.new("L", size, 0)
        ImageDraw.Draw(bar).rounded_rectangle((x - x0, y - y0 + 6, x - x0 + BAR - 1, y - y0 + h - 7), BAR / 2, fill=255)
        return {"at": group["at"], "until": group["until"], "box": (x0, y0, x1, y1), "words": made, "bar": bar, "title": bool(group.get("title"))}

    def _shades(self, what: Mapping[str, Any]) -> Image.Image:
        """Darker behind the words, so white can be read on any picture."""
        W, H = self.size
        rows = [0.0] * H
        for group in what["captions"]:
            _, y, _, h = group["box"]
            if group.get("title"):
                for i in range(min(H, y + h + 160)):
                    rows[i] = max(rows[i], 0.62 * min(1.0, (y + h + 160 - i) / 160))
            else:
                for i in range(max(0, y - 170), H):
                    rows[i] = max(rows[i], 0.74 * min(1.0, (i - y + 170) / 170))
        line = Image.new("L", (1, H))
        line.putdata([round(255 * r) for r in rows])
        return line.resize((W, H))

    def over(self, planes: video.Planes, t: float) -> video.Planes:
        now = [g for g in self.groups if g["at"] <= t < g["until"]]
        if not now and self.shade is None:
            return planes
        out = [p.copy() for p in planes]
        if self.shade is not None:
            out[0].paste(16, (0, 0), self.shade)
            for p in out[1:]:
                p.paste(128, (0, 0), self.shade.resize(p.size))
        for g in now:
            seen = min(1.0, (t - g["at"]) / 0.14 + 0.25) if g["at"] > 0 else 1.0
            wait, done, lit = (Image.new("L", g["bar"].size, 0) for _ in range(3))
            for at, until, mask in g["words"]:
                onto = done if g["title"] or t >= until else lit if t >= at else wait
                onto.paste(255, (0, 0), mask)
            x0, y0, _, _ = g["box"]
            for mask, colour, share in ((wait, self.full, 0.62), (done, self.full, 1.0), (lit, self.lit, 1.0), (g["bar"], self.lit, 1.0)):
                if mask.getbbox() is None:
                    continue
                mask = mask if share * seen >= 1 else mask.point(lambda v, k=share * seen: int(v * k))
                out[0].paste(colour[0], (x0, y0), mask)
                half = mask.resize((mask.width // 2, mask.height // 2), Image.Resampling.BOX)
                for p, c in zip(out[1:], colour[1:], strict=True):
                    p.paste(c, (x0 // 2, y0 // 2), half)
        return out


def shows(group: Mapping[str, Any], size: tuple[int, int]) -> tuple[tuple[int, int, int, int], Image.Image]:
    """(place, the letters of a group as white on black), to look for them in the finished film."""
    x, y, w, h = group["box"]
    box = (max(0, x), max(0, y), min(size[0], x + w + 8), min(size[1], y + h + 6))
    mask = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
    draw = ImageDraw.Draw(mask)
    for one in group["words"]:
        draw.text((one["x"] - box[0], one["y"] - box[1] + group["size"] * (LINE - 1) / 2), one["text"], fill=255, font=font(one["text"], group["size"]))
    return box, mask


# -- cards and own pictures ---------------------------------------------------------------------------


def _canvas(shape: str) -> tuple[tuple[int, int], tuple[int, int]]:
    W, H = video.SHAPES[shape][0]
    return (W, H), (video._even(W * video.SPARE), video._even(H * video.SPARE))


def _scene(shape: str, parts: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    """A picture that fills the frame, in the units ``video.Scene`` uses."""
    W, H = video.SHAPES[shape][0]
    return {"crop": [0, 0, video.PAGE[0], video.PAGE[0] * H / W], "parts": parts, "zoom": 1.05, "focus": [video.PAGE[0] / 2, video.PAGE[0] * H / W / 2], **more}


def _jpeg(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.convert("RGB").save(out, "JPEG", quality=95, subsampling=0)
    return out.getvalue()


def field(accent: str) -> str:
    """The company's colour as a ground for white words: darker when white could not be read on it."""
    return readable(accent) if contrast_on_white(accent) < 4.5 else accent


def card(shape: str, accent: str, large: str, *, small: str = "", under: str = "", logo: str = "", spoken: bool = True, still: bool = False) -> tuple[bytes, bytes, dict[str, Any]]:
    """The first, a middle or the last card: the company's colour and a few large words. ``still``: all of it is there from the first picture.

    (the card, its ground alone, the scene)."""
    (W, H), (bw, bh) = _canvas(shape)
    k, unit = bw / W, video.PAGE[0] / bw
    left, right, words_top, _, _ = PLACE[shape]
    ground = field(accent)
    picture = Image.new("RGB", (bw, bh), ground)
    # Two wide rings of the same colour, a shade lighter, run out of the picture: depth without a second colour.
    ring = Image.new("L", (bw, bh), 0)
    draw = ImageDraw.Draw(ring)
    cx, cy, far = bw * (0.98 if W >= H else 1.0), bh * (0.12 if W >= H else 0.05), min(bw, bh)
    for radius, width in ((0.62, 0.11), (0.36, 0.08)):
        r = far * radius
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=255, width=round(far * width))
    picture.paste(Image.new("RGB", (bw, bh), video._lighter(ground, 0.5)), (0, 0), ring.filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: v * 22 // 255))
    plain = _jpeg(picture)
    draw = ImageDraw.Draw(picture)
    room = (right - left) * k
    foot = (words_top - 40 if spoken else H - 110) * k
    short = len(large) <= 14 and not _CJK.search(large)
    size = {"16:9": 176 if short else 104, "9:16": 170 if short else 106, "1:1": 150 if short else 88}[shape]
    pieces = [{"text": t} for t in tokens(large)] or [{"text": " "}]
    most = {"16:9": 3, "9:16": 6, "1:1": 4}[shape]
    while size > 34:
        rows = _rows(pieces, round(size * k), room)
        if len(rows) <= (1 if short else most) and max(r[2] for r in rows) <= room:
            break
        size -= 4
    if len(rows) > 1:  # even lines: no single word left over at the end
        tight = room
        while tight > room * 0.45 and len(_rows(pieces, round(size * k), tight - 24)) == len(rows):
            tight -= 24
        rows = _rows(pieces, round(size * k), tight)
    big, high = round(size * k), size * k * 1.14
    little = round({"16:9": 34, "9:16": 40, "1:1": 34}[shape] * k)
    mark = _logo(logo, round(150 * k), round(room * 0.6)) if logo else None
    whole = (mark.height + 54 * k if mark else 0) + (little * 1.9 if small else 0) + high * len(rows) + 46 * k + (little * 1.5 if under else 0)
    y = max(90 * k, (foot - whole) / 2 + 20 * k)
    parts: list[dict[str, Any]] = []
    x0 = left * k

    def came(how: str, x: float, top: float, w: float, h: float) -> None:
        at = -9.0 if still else round(0.35 + 0.22 * len(parts), 2)
        parts.append({"box": [round(v * unit, 1) for v in (x, top, w, h)], "how": how, "at": at, "for": 0.5})

    if mark:
        picture.paste(mark, (round(x0), round(y)))
        came("fade", x0, y, mark.width, mark.height)
        y += mark.height + 54 * k
    if small:
        draw.text((x0, y), small, fill=video._lighter(ground, 0.8), font=font(small, little))
        came("fade", x0, y, room, little * 1.4)
        y += little * 1.9
    for a, b, _ in rows:
        x = x0
        for i in range(a, b):
            draw.text((x, y), pieces[i]["text"], fill=WHITE, font=font(pieces[i]["text"], big))
            x += _wide(pieces[i]["text"], big) + (_gap(pieces[i]["text"], pieces[i + 1]["text"], big) if i + 1 < b else 0)
        y += high
    came("fade", x0, y - high * len(rows), room, high * len(rows) + 6 * k)
    y += 22 * k
    draw.rounded_rectangle((x0, y, x0 + 132 * k, y + 7 * k), 3.5 * k, fill=MARK)
    came("draw", x0, y, 132 * k, 7 * k)
    y += 24 * k
    if under:
        draw.text((x0, y), under, fill=video._lighter(ground, 0.8), font=font(under, little))
        came("fade", x0, y, room, little * 1.4)
    shown = 0.0 if still else max(p["at"] + p["for"] for p in parts)
    return _jpeg(picture), plain, _scene(shape, parts, shown=round(shown, 2), dark=True, text=" ".join(t for t in (small, large, under) if t))


def _logo(value: str, high: int, wide: int) -> Image.Image | None:
    """The logo from the brand page, on white, so that any logo can be seen on any colour."""
    try:
        with Image.open(io.BytesIO(base64.b64decode(value.split(",", 1)[1])), formats=("PNG", "JPEG")) as opened:
            made = opened.convert("RGBA")
    except (OSError, ValueError, IndexError):
        return None
    pad = high // 6
    made.thumbnail((wide - 2 * pad, high - 2 * pad), Image.Resampling.LANCZOS)
    plate = Image.new("RGB", (made.width + 2 * pad, made.height + 2 * pad), WHITE)
    plate.paste(made, (pad, pad), made)
    return plate


def picture(shape: str, path: Path, whole: bool | None = None) -> tuple[bytes, dict[str, Any]]:
    """A person's own picture as a scene. It fills the frame, or stands whole on a soft copy of itself when too much would be lost."""
    (W, H), (bw, bh) = _canvas(shape)
    with Image.open(path, formats=("JPEG",)) as opened:
        own = opened.convert("RGB")
    lost = 1 - min(own.width / own.height, W / H) / max(own.width / own.height, W / H)
    if whole if whole is not None else lost > 0.42:
        made = ImageOps.fit(own, (bw // 4, bh // 4)).filter(ImageFilter.GaussianBlur(14)).resize((bw, bh)).point(lambda v: v * 6 // 10)
        front = ImageOps.contain(own, (round(W * 0.96), round(H * 0.96)), Image.Resampling.LANCZOS)
        made.paste(front, ((bw - front.width) // 2, (bh - front.height) // 2))
    else:
        made = ImageOps.fit(own, (bw, bh), Image.Resampling.LANCZOS)
    return _jpeg(made), _scene(shape, [], shown=0.0, dark=True, shade=True, zoom=1.09)
