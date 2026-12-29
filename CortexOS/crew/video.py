"""A short video from a deck: the same blocks, drawn by deck-engine for a moving picture.

``script`` turns a deck's spec into scenes and into a second spec, whose pages deck-engine draws
large enough to read in 16:9, 9:16 or 1:1. It copies blocks and words from the deck and writes no
figure of its own: ``strangers`` compares the two, and a figure that is not in the deck stops the video.

``render`` moves a camera over those pictures and shows each figure in turn. Every frame is three
planes of bytes (brightness and two of colour) cut and scaled by Pillow, and piped to ffmpeg. It
runs in two processes of its own, so a stop ends it at once and the app keeps its memory.

``film.py`` draws with the same parts: a scene there may also be a person's own clip or picture, and words can
stand over it, timed to a voice (``film_draw.Words``). ``run`` is how every ffmpeg of a film is started: it ends
the moment the person presses stop. ``CLOSED`` keeps ffmpeg to the one file it was given.

    python -m CortexOS.crew.video <folder> <part>     one of those processes
"""

from __future__ import annotations

import base64
import copy
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat

from CortexOS.crew.outputs_figures import OutputError, clean, number

FPS = 30
PAGE = (1920, 1080)
#: The picture is prepared this much larger than the frame, so the camera can go closer without blur.
SPARE = 1.12
PUSH_S = 0.5
#: What a person reads from a moving picture in one second.
WORDS_A_SECOND = 2.8
SHORTEST_S, LONGEST_S, MOST_S = 4.0, 11.0, 90.0
#: A slide with more words than this cannot be read in a video. Its blocks are thinned first.
MOST_WORDS = 60
END_S = 4.0
INK, MUTED = "#14211E", "#5B6864"
#: Used when the company has not chosen a colour.
PLAIN_ACCENT = "#1D3A46"

#: shape: (width and height of the video, width and height of a frame on deck-engine's page, frames on one page)
SHAPES: dict[str, tuple[tuple[int, int], tuple[float, float], int]] = {
    "16:9": ((1920, 1080), (1280, 720), 1),
    "9:16": ((1080, 1920), (607.5, 1080), 3),
    "1:1": ((1080, 1080), (640, 640), 3),
}

Box = tuple[float, float, float, float]


# -- the script: what is on each scene -----------------------------------------

_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_KEYS = {"seed", "x", "y", "w", "h", "size", "weight", "src", "variant", "width", "highlight", "decimals", "logo", "color", "backing"}


def figures(value: Any) -> set[Decimal]:
    """Every figure in the words and values of a spec, without the numbers that only place things."""
    out: set[Decimal] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key not in _KEYS:
                out |= figures(item)
    elif isinstance(value, list | tuple):
        for item in value:
            out |= figures(item)
    elif isinstance(value, str):
        out = {Decimal(m.replace(",", "").rstrip(".")) for m in _NUMBER.findall(value)}
    elif (found := number(value)) is not None:
        out = {abs(found)}
    return out


def strangers(pages: Mapping[str, Any], deck: Mapping[str, Any]) -> list[Decimal]:
    """Figures in the video's pages that the deck does not hold. It must be empty."""
    brand = ((deck.get("style") or {}).get("brand") or {})
    known = figures({"slides": deck.get("slides"), "meta": deck.get("meta"), "name": brand.get("name")})
    return sorted(figures(pages["slides"]) - known)


def _letters(text: str) -> float:
    """The width of a bold line, in units of its font size. A little too wide is better than too narrow."""
    wide = 0.0
    for c in text:
        if ord(c) > 0x2E7F:
            wide += 1.0
        elif c in "MW@%":
            wide += 0.92
        elif c in " .,:;'!|ijlIt()":
            wide += 0.33
        else:
            wide += 0.67 if c.isupper() or c.isdigit() else 0.59
    return wide


def lines(text: str, size: float, width: float) -> int:
    """How many lines ``text`` takes when it is wrapped at words."""
    count, used = 1, 0.0
    for word in re.findall(r"[^ \u2e80-\uffef]+|[\u2e80-\uffef]", text):
        need = _letters(word) * size
        if used and used + need > width:
            count, used = count + 1, 0.0
        used += need + (0 if ord(word[0]) > 0x2E7F else 0.3 * size)
    return count


def _fit(text: str, size: float, width: float, most: int) -> tuple[float, float]:
    """(font size, height) so that the text takes at most ``most`` lines."""
    while size > 18 and lines(text, size, width) > most:
        size -= 1
    return size, lines(text, size, width) * size * 1.2 + 4


def _joined(text: str) -> str:
    """A currency sign stays on the line of its amount."""
    return re.sub(r"\b(RM|S\$|US\$|[A-Z]{3}) (?=-?\d)", "\\1\u00a0", text)


#: How far down a slide may go when spoken words stand under it.
FOOT = {"16:9": 548.0, "9:16": 700.0, "1:1": 482.0}


class _Frame:
    """One picture of the video, in units of deck-engine's page, with what is shown when."""

    cut = 0  # lines of a list that had no room

    def __init__(self, shape: str) -> None:
        _, (self.w, self.h), _ = SHAPES[shape]
        self.boxes: list[dict[str, Any]] = []
        self.parts: list[dict[str, Any]] = []
        self.words = 0.0
        self.focus: tuple[float, float] | None = None
        self.zoom = 1.05
        self.fill = ""

    def put(self, at: Box, part: str = "", **what: Any) -> None:
        self.boxes.append({"at": at, **what})
        if part:
            self.parts.append({"box": list(at), "how": part})

    def text(self, text: str, at: Box, size: float, part: str = "", **more: Any) -> None:
        self.put(at, part, text=_joined(text), size=round(size, 1), role="body", **more)


def _count(text: Any) -> int:
    return len(re.findall(r"[^\s\u2e80-\uffef]+", str(text or ""))) + (len(re.findall(r"[\u2e80-\uffef]", str(text or ""))) + 1) // 2


def _bars(block: Mapping[str, Any]) -> list[Any] | None:
    values = block.get("values")
    if block.get("chart") in {"column", "hbar"} and isinstance(values, list) and values and all(isinstance(v, int | float) and v >= 0 for v in values):
        return values
    return None


def _shorter(block: Mapping[str, Any], most: int) -> dict[str, Any]:
    """The chart with fewer bars: the newest columns, or the first rows. It says so in its title."""
    out = {k: copy.deepcopy(v) for k, v in block.items() if k != "weight"}
    count = len(out.get("categories") or [])
    if _bars(block) is None or count <= most:
        return out
    first = count - most if out["chart"] == "column" else 0
    out["categories"], out["values"] = out["categories"][first : first + most], out["values"][first : first + most]
    out["highlight"] = [i - first for i in out.get("highlight") or [] if first <= i < first + most]
    if out.get("title"):
        out["title"] += ", the latest" if out["chart"] == "column" else ", the first ones"
    return out


def _items(slide: Mapping[str, Any], blocks: list[Mapping[str, Any]]) -> list[dict[str, str]]:
    found = list(slide.get("items") or [])
    for block in blocks:
        if block.get("type") in {"bullets", "cards"}:
            found += block.get("items") or []
    out = []
    for item in found:
        if isinstance(item, Mapping) and (item.get("title") or item.get("text")):
            out.append({"title": clean(item.get("title") or item.get("text"), 90), "text": clean(item.get("text"), 120) if item.get("title") else ""})
        elif isinstance(item, str) and item.strip():
            out.append({"title": clean(item, 120), "text": ""})
    return out


def _content(slide: Mapping[str, Any], shape: str, accent: str, spoken: bool = False) -> _Frame | None:
    """A slide as one frame: its title, its key figures, then its chart or its short list. ``spoken`` leaves room under it."""
    blocks = [b for b in slide.get("blocks") or [] if isinstance(b, Mapping)]
    chart = next((b for b in blocks if b.get("type") == "chart"), None)
    kpis = [k for b in blocks if b.get("type") == "kpis" for k in b.get("items") or [] if isinstance(k, Mapping)]
    items = _items(slide, blocks) if chart is None else []
    if chart is None and not kpis and not items:
        return None
    if len(items) == 1 and slide.get("layout") == "closing":
        return _said(shape, accent, clean(slide.get("title"), 90), items[0], FOOT[shape] if spoken else 0.0)
    f = _Frame(shape)
    wide, tall = shape == "16:9", shape == "9:16"
    # Phones lay their own buttons over the top, the right edge and the lowest part of a tall video.
    left, right = (72.0, 72.0) if wide else (40.0, 54.0) if tall else (40.0, 40.0)
    top, foot = (54.0, 652.0) if wide else (104.0, 852.0) if tall else (34.0, 576.0)
    if spoken:
        foot = FOOT[shape]
        # Less room: a key figure that the title says already is not said a second time.
        kpis = [k for k in kpis if not figures(k.get("value")) or not figures(k.get("value")) <= figures(slide.get("title"))] or kpis[:1]
    width = f.w - left - right
    title = clean(slide.get("title"), 160)
    kicker = clean(slide.get("kicker"), 40)
    if kicker:
        f.text(kicker, (left, top, width, 26), 19 if wide else 18, bold=True, color=accent)
        top += 34
    title = _joined(title)
    size, high = _fit(title, 48 if wide else 38 if tall and spoken else 45 if tall else 36, width, 2 if wide else 5 if tall else 3)
    f.text(title, (left, top, width, high), size, bold=True)
    f.words += _count(title)
    top += high + (30 if wide else 26 if tall else 18)
    source = clean(slide.get("source"), 150)
    if source:
        source = f"Source: {source}"
        size = 15 if wide else 14
        need = min(lines(source, size, width), 1 if wide else 2) * size * 1.3 + 2
        f.text(source, (left, foot, width, need), size, "fade", color=MUTED)
        foot -= 18 if wide else 14
    room = foot - top

    def cards(kept: list[Mapping[str, Any]], spots: list[Box], big: float) -> None:
        """Key figures: what it is, the figure, and what it is compared with."""
        for item, (x, y, w, h) in zip(kept, spots, strict=False):
            label, under = clean(item.get("label"), 60), clean(item.get("foot"), 60)
            value = _joined(" ".join(p for p in (clean(item.get("value"), 30), clean(item.get("unit"), 20)) if p))
            change = clean(item.get("delta"), 12)
            small = 17 if wide else 16
            x, w = x + 20, w - 20
            top_line = lines(label, small, w) * small * 1.25
            f.text(label, (x, y, w, top_line), small, bold=True, color=MUTED)
            size = big
            while size > 20 and _letters(value) * size > w:
                size -= 1
            f.text(value, (x, y + top_line + 2, w, size * 1.2), size, bold=True)
            said = ", ".join(p for p in (change, under) if p)
            deep = top_line + size * 1.2 + 5
            if said and deep + 21 <= h:
                f.text(said, (x, y + deep, w, min(lines(said, 15, w), 2) * 19.0), 15, color=MUTED)
                deep += min(lines(said, 15, w), 2) * 19.0
            f.put((x - 20, y, 5, min(h, deep)), image=_flat(accent))
            f.parts.append({"box": [x - 20, y, w + 20, h], "how": "rise"})
            f.words += _count(label) + _count(value) + 0.5 * _count(said)

    if chart is not None:
        x, y, w, h = left, top, width, room
        if kpis and wide:
            kept = kpis[:3]
            each = min(132.0, (room - 26 * (len(kept) - 1)) / len(kept))
            cards(kept, [(left, top + i * (each + 26), 316, each) for i in range(len(kept))], 44)
            x, w = left + 360, width - 360
        elif kpis and tall:
            kept = kpis[:2]
            each = (width - 14 * (len(kept) - 1)) / len(kept)
            cards(kept, [(left + i * (each + 14), top, each, 108) for i in range(len(kept))], 38)
            y, h = top + (118 if spoken else 134), min(room - (118 if spoken else 134), 600)
        made = _shorter(chart, (8 if wide else 5) if chart.get("chart") == "hbar" else 12 if wide and not kpis else 8 if wide else 6)
        bars = _bars(made)
        how = {"column": "grow_up", "hbar": "grow_right"}.get(str(made.get("chart")), "wipe") if bars else "wipe"
        f.put((x, y, w, h), how, block=made)
        f.parts[-1]["bars"] = len(bars or [])
        # Bars are glanced at, not read one by one.
        f.words += _count(made.get("title")) + 0.6 * len(made.get("categories") or [])
        lit = (made.get("highlight") or [None])[0]
        if bars and lit is not None:
            along = (lit + 0.5) / len(bars)
            f.focus = (x + w * along, y + h * 0.35) if how == "grow_up" else (x + w * 0.5, y + h * along)
            f.zoom = 1.09
    elif kpis:
        kept = kpis[: 4 if wide or tall else 3]
        if wide:
            each = (width - 24 * (len(kept) - 1)) / len(kept)
            cards(kept, [(left + i * (each + 24), top + 30, each, 160) for i in range(len(kept))], 76)
        else:
            each = min(150.0, (room - 16 * (len(kept) - 1)) / len(kept))
            cards(kept, [(left, top + i * (each + 16), width, each) for i in range(len(kept))], 64)
    else:
        kept_items = items[: 4 if wide or tall else 3]
        big = (28 if wide else 26 if tall else 22) + (10 if len(kept_items) < 3 else 0)
        top += 20 if len(kept_items) < 3 else 0
        f.cut = len(items) - len(kept_items)
        for i, item in enumerate(kept_items):
            size, high = _fit(item["title"], big, width - 34, 2)
            more = min(lines(item["text"], big * 0.74, width - 34), 2) * big * 0.74 * 1.3 if item["text"] else 0
            if top + high + more > foot + 4:
                f.cut = len(items) - i
                break
            f.put((left, top + 6, 6, high + more - 8), image=_flat(accent))
            f.text(item["title"], (left + 34, top, width - 34, high), size, bold=True)
            if more:
                f.text(item["text"], (left + 34, top + high, width - 34, more), big * 0.74, color=MUTED)
            f.parts.append({"box": [left, top, width, high + more], "how": "rise"})
            f.words += _count(item["title"]) + _count(item["text"])
            top += high + more + (26 if wide else 24)
    return f


def _said(shape: str, accent: str, small: str, item: Mapping[str, str], foot: float = 0.0) -> _Frame:
    """One thing to say gets the whole picture."""
    f = _Frame(shape)
    wide, tall = shape == "16:9", shape == "9:16"
    left, right = (96.0, 180.0) if wide else (40.0, 54.0) if tall else (40.0, 40.0)
    width = f.w - left - right
    size, high = _fit(_joined(item["title"]), 66 if wide else 54 if tall else 48, width, 3 if wide else 6 if tall else 5)
    under = lines(item["text"], 24, width) * 32.0 if item["text"] else 0.0
    top = max(54.0, ((foot or f.h) - 46 - high - 30 - under) / 2 - (40 if tall and not foot else 0))
    f.text(small, (left, top, width, 30), 22, bold=True, color=accent)
    f.text(item["title"], (left, top + 46, width, high), size, "rise", bold=True)
    f.put((left, top + 46 + high + 14, 92, 5), "draw", image=_flat(accent))
    if under:
        f.text(item["text"], (left, top + 46 + high + 34, width, under), 24, "rise", color=MUTED)
    f.words = _count(small) + _count(item["title"]) + _count(item["text"])
    return f


def _flat(colour: str) -> dict[str, Any]:
    """A plain field of colour as the picture a page may hold."""
    out = io.BytesIO()
    Image.new("RGB", (16, 16), colour).save(out, "PNG")
    return {"src": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode(), "licence": "own", "fit": "cover"}


def _card(shape: str, accent: str, mark: str, small: str, large: str, under: str, logo: str = "") -> _Frame:
    """The first or last picture: the company's colour, a few large words and one thin line that draws itself."""
    f = _Frame(shape)
    f.fill = accent
    wide, tall = shape == "16:9", shape == "9:16"
    left, right = (96.0, 200.0) if wide else (48.0, 60.0) if tall else (52.0, 52.0)
    width = f.w - left - right
    f.put((0, 0, f.w, f.h), image=_flat(accent))
    size, high = _fit(large, 74 if wide else 60 if tall else 54, width, 3 if wide else 6 if tall else 4)
    low = lines(under, 24, width) * 32.0 if under else 0.0
    whole = (44 if small else 0) + high + 40 + low + (100 if logo else 0)
    top = max(60.0, (f.h - whole) / 2 - (30 if tall else 0))
    if logo:
        f.put((left, top, 180, 72), "rise", image={"src": logo, "licence": "client", "fit": "contain", "focus": "0% 50%"})
        top += 100
    if small:
        f.text(small, (left, top, width, 30), 22, "rise", bold=True, color="#FFFFFF")
        top += 44
    f.text(large, (left, top, width, high), size, "rise", bold=True, color="#FFFFFF")
    top += high + 16
    f.put((left, top, 92, 5), "draw", image=_flat(mark))
    top += 24
    if under:
        f.text(under, (left, top, width, low), 24, "rise", color="#FFFFFF")
    f.words = _count(small) + _count(large) + _count(under)
    f.focus, f.zoom = (left + width * 0.4, f.h / 2), 1.05
    return f


def _lighter(colour: str, share: float) -> str:
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(v + (255 - v) * share):02X}" for v in rgb)


def script(deck: Mapping[str, Any], shape: str = "16:9", *, company: str = "", most: float = MOST_S) -> dict[str, Any]:
    """``{shape, pages, scenes, notes, seconds}``: what deck-engine draws, and how each picture moves."""
    if shape not in SHAPES:
        raise OutputError(f"Choose one shape: {', '.join(SHAPES)}.")
    slides = [s for s in deck.get("slides") or [] if isinstance(s, Mapping)]
    meta, style = deck.get("meta") or {}, copy.deepcopy(deck.get("style") or {})
    brand = style.get("brand") or {}
    accent, mark = str(brand.get("accent") or PLAIN_ACCENT), str(brand.get("accent2") or "")
    if not mark or mark.lower() == accent.lower():
        mark = _lighter(accent, 0.55)
    company = clean(company or brand.get("name") or meta.get("org"), 60)
    if company:
        brand = {**brand, "name": company}
        style["brand"] = brand
        deck = {**deck, "style": style}
    cover = next((s for s in slides if s.get("layout") == "cover"), {})
    # The deck darkens a second colour so it reads on white. Here it is a line on the first one.
    title = clean(cover.get("title") or meta.get("title"), 120) or "Slides"
    dated = next((clean(m.get("value"), 60) for m in cover.get("meta") or [] if isinstance(m, Mapping) and m.get("label") == "Figures"), "")
    dated = dated or clean(meta.get("date"), 40)

    frames: list[tuple[str, _Frame]] = [(title, _card(shape, accent, _lighter(mark, 0.45), company, title, clean(cover.get("video_line"), 90)))]
    notes: list[str] = []
    for slide in slides:
        name = clean(slide.get("title"), 80)
        if slide.get("layout") == "cover":
            continue
        if slide.get("visual_exempt"):
            notes.append(f"Not in the video: '{name}'. It is a list to look things up in.")
            continue
        repeats = slide.get("kicker") == "The main message" and len(slides) > 4
        frame = None if repeats else _content(slide, shape, accent)
        if frame is None:
            why = "The slides after it say the same with their charts." if repeats else "It has no figure, chart or short list to show."
            notes.append(f"Not in the video: '{name}'. {why}")
        elif frame.words > MOST_WORDS:
            notes.append(f"Not in the video: '{name}'. It has too many words to read in time.")
        else:
            frames.append((name, frame))
            if frame.cut:
                notes.append(f"'{name}': {frame.cut} more line{'s' if frame.cut > 1 else ''} of its list had no room.")
    if len(frames) == 1:
        raise OutputError("These slides hold nothing a video can show.", reasons=notes)
    frames.append(("The end", _card(shape, accent, _lighter(mark, 0.45), "", company or title, dated, str(brand.get("logo") or ""))))

    scenes = []
    for i, (name, frame) in enumerate(frames):
        shown = _timed(frame, lead=0.15 if i == 0 else PUSH_S)
        held = END_S if i == len(frames) - 1 else shown + frame.words / WORDS_A_SECOND
        scenes.append({"title": name, "seconds": round(min(LONGEST_S, max(SHORTEST_S, held)), 2), "words": round(frame.words, 1)})
    while sum(s["seconds"] for s in scenes) > min(most, MOST_S) and len(scenes) > 3:
        gone = len(scenes) - 2  # the last slide before the end card
        notes.append(f"Not in the video: '{scenes[gone]['title']}'. The video would be longer than {min(most, MOST_S):.0f} seconds.")
        del scenes[gone], frames[gone]

    spec = _pages(frames, scenes, deck, shape, title)
    return {"shape": shape, "pages": spec, "scenes": scenes, "notes": notes, "seconds": round(sum(s["seconds"] for s in scenes), 2)}


def _pages(frames: list[tuple[str, _Frame]], scenes: list[dict[str, Any]], deck: Mapping[str, Any], shape: str, title: str) -> dict[str, Any]:
    """The spec that deck-engine draws. Each scene is told where on it its picture is. No figure comes in here."""
    meta, style = deck.get("meta") or {}, copy.deepcopy(deck.get("style") or {})
    _, (fw, fh), each = SHAPES[shape]
    pages: list[dict[str, Any]] = []
    for i, (_, frame) in enumerate(frames):
        page, spot = divmod(i, each)
        if spot == 0:
            pages.append({"layout": "canvas", "title": f"Video {page + 1}", "boxes": []})
        ox = spot * PAGE[0] / each if each > 1 else 0.0  # with room between, so no neighbour shows at the edge
        for box in frame.boxes:
            x, y, w, h = box["at"]
            place = {"x": (ox + x) / PAGE[0], "y": y / PAGE[1], "w": w / PAGE[0], "h": h / PAGE[1]}
            pages[page]["boxes"].append({k: v for k, v in box.items() if k != "at"} | {k: round(v, 5) for k, v in place.items()})
        scenes[i] |= {
            "page": page, "crop": [ox, 0, fw, fh], "parts": frame.parts, **_camera(frame, shape),
        }  # fmt: skip
    # The engine's own logo and page furniture belong to slides. The video's pages carry only our boxes.
    style["brand"] = {k: v for k, v in (style.get("brand") or {}).items() if k not in {"logo", "logo_place"}}
    spec = {"kind": "deck", "meta": {k: meta[k] for k in ("title", "lang") if k in meta}, "style": style, "slides": pages}
    for one in pages:
        one["title"] = title
    odd = strangers(spec, deck)
    if odd:
        raise OutputError("The video would show a figure that is not in the slides, so it was not made.", reasons=[f"{n:,}" for n in odd])
    return spec


def why_not(slide: Mapping[str, Any], shape: str = "16:9") -> str:
    """Why a slide cannot be a scene of a film, in one sentence, or nothing."""
    if slide.get("visual_exempt"):
        return "It is a list to look things up in."
    frame = None if slide.get("layout") == "cover" else _content(slide, shape, PLAIN_ACCENT, True)
    if frame is None:
        return "It has no figure, chart or short list to show."
    return "It has too many words to read in time." if frame.words > MOST_WORDS else ""


def slides(deck: Mapping[str, Any], shape: str, picks: Iterable[int], quiet: Iterable[int] = ()) -> dict[str, Any]:
    """Chosen slides as scenes of a film, in the order given, with room under each for the spoken words.
    ``quiet`` are the places in ``picks`` where nobody speaks.

    ``{pages, scenes, notes}``. A scene says when its last part has come (``shown``) and how much there is to read.
    """
    if shape not in SHAPES:
        raise OutputError(f"Choose one shape: {', '.join(SHAPES)}.")
    held = [s for s in deck.get("slides") or [] if isinstance(s, Mapping)]
    accent = str(((deck.get("style") or {}).get("brand") or {}).get("accent") or PLAIN_ACCENT)
    frames, scenes, notes, quiet = [], [], [], set(quiet)
    for place, n in enumerate(picks):
        if not 0 <= n < len(held):
            raise OutputError("There is no slide with that number.", status=404)
        name = clean(held[n].get("title"), 80)
        if why := why_not(held[n], shape):
            raise OutputError(f"The slide '{name}' cannot be in a film. {why}")
        frame = _content(held[n], shape, accent, place not in quiet)
        assert frame is not None
        if frame.cut:
            notes.append(f"'{name}': {frame.cut} more line{'s' if frame.cut > 1 else ''} of its list had no room.")
        shown = _timed(frame, lead=PUSH_S)
        frames.append((name, frame))
        scenes.append({"slide": n, "title": name, "shown": round(shown, 2), "words": round(frame.words, 1)})
    if not frames:
        return {"pages": None, "scenes": [], "notes": []}
    title = clean((deck.get("meta") or {}).get("title"), 120) or "Slides"
    return {"pages": _pages(frames, scenes, deck, shape, title), "scenes": scenes, "notes": notes}


def _camera(frame: _Frame, shape: str) -> dict[str, Any]:
    """Go towards what matters, but never so far that words come near the edge."""
    x, y = frame.focus or (frame.w / 2, frame.h / 2)
    x = (x + frame.w / 2) / 2  # half the way: the title stays in the picture too
    zoom, least = frame.zoom, 36.0 if shape == "16:9" else 26.0
    for box in () if frame.fill else frame.boxes:
        bx, by, w, h = box["at"]
        for point, near, far, end in ((x, bx, bx + w, frame.w), (y, by, by + h, frame.h)):
            if near < point:
                zoom = min(zoom, (point - least) / (point - near))
            if far > point:
                zoom = min(zoom, (end - least - point) / (far - point))
    return {"zoom": round(max(1.0, zoom), 4), "focus": [round(x, 1), round(y, 1)]}


def _timed(frame: _Frame, lead: float) -> float:
    """Give each part its moment. The answer is when the last one has come."""
    at = lead
    last = at
    for part in frame.parts:
        if part["how"] in {"grow_up", "grow_right"}:
            bars = max(1, part.get("bars") or 1)
            part |= {"at": round(at, 2), "step": round(min(0.16, 1.3 / bars), 3), "for": 0.75}
            last = max(last, at + 0.35 + part["step"] * (bars - 1) + 0.75)
            at += 0.4
        else:
            took = {"rise": 0.5, "fade": 0.5, "draw": 0.6, "wipe": 1.4}[part["how"]]
            part |= {"at": round(at, 2), "for": took}
            last = max(last, at + took)
            at += 0.32 if part["how"] == "rise" else 0.2
    return last


# -- drawing -------------------------------------------------------------------

Planes = list[Image.Image]  # Y at full size, U and V at half


def _ease(x: float) -> float:
    """Quick to start, soft to land."""
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _slow(x: float) -> float:
    """Soft at both ends, for the camera."""
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _even(v: float) -> int:
    return int(round(v / 2)) * 2


def _cut(planes: Planes, box: tuple[int, int, int, int]) -> Planes:
    half = tuple(v // 2 for v in box)
    return [planes[0].crop(box), planes[1].crop(half), planes[2].crop(half)]


def _paste(onto: Planes, what: Any, x: int, y: int, size: tuple[int, int] | None = None) -> None:
    """``what`` is planes, or three flat values with a ``size``."""
    for i, plane in enumerate(onto):
        d = 1 if i == 0 else 2
        if size is None:
            plane.paste(what[i], (x // d, y // d))
        else:
            plane.paste(what[i], (x // d, y // d, (x + size[0]) // d, (y + size[1]) // d))


class Scene:
    """One picture and its moves. ``frame(t)`` is what the camera sees ``t`` seconds in."""

    def __init__(self, plan: Mapping[str, Any], index: int, folder: Path) -> None:
        self.size = tuple(plan["size"])
        what = plan["scenes"][index]
        self.what = what
        self.seconds = float(what["seconds"])
        self.big = (_even(self.size[0] * SPARE), _even(self.size[1] * SPARE))
        self.k = self.big[0] / what["crop"][2]
        self.whole = _load(folder / f"page{what['page']}.jpg", what["crop"], self.big)
        self.zoom, self.focus = float(what["zoom"]), what["focus"]
        self.parts: list[dict[str, Any]] = []
        # A card with a pattern has a picture of its ground alone, so no part leaves a hole in the pattern before it comes.
        self.ground = _load(folder / f"page{what['ground']}.jpg", what["crop"], self.big) if what.get("ground") is not None else None
        self.kept = [p.copy() for p in self.whole]
        for part in what["parts"]:
            self._prepare(part)
        for part in self.parts:
            if part.get("over"):
                continue
            x0, y0, x1, y1 = part["box"]
            if self.ground is None:
                _paste(self.kept, part["bg"], x0, y0, (x1 - x0, y1 - y0))
            else:
                _paste(self.kept, _cut(self.ground, part["box"]), x0, y0)
        self.still: Planes | None = None

    def _prepare(self, raw: Mapping[str, Any]) -> None:
        x, y, w, h = raw["box"]
        pad = 3  # so that no thin line of a part shows before its time
        x0, y0 = max(0, _even((x - pad) * self.k)), max(0, _even((y - pad) * self.k))
        x1, y1 = min(self.big[0], _even((x + w + pad) * self.k)), min(self.big[1], _even((y + h + pad) * self.k))
        near = [p.getpixel((max(0, x0 // d - 2), max(0, y0 // d - 2))) for p, d in zip(self.whole, (1, 2, 2), strict=True)]
        base = {"bg": near, "how": raw["how"], "at": raw["at"], "for": raw["for"]}
        if raw["how"] not in {"grow_up", "grow_right"}:
            self.parts.append({**base, "box": (x0, y0, x1, y1)})
            return
        up = raw["how"] == "grow_up"
        # The panel comes first with the chart's title and names. The bars then grow over its own colour.
        inside = [p.getpixel((min(p.width - 1, (x0 + 24) // d), min(p.height - 1, (y1 - 16) // d))) for p, d in zip(self.whole, (1, 2, 2), strict=True)]
        head, bands, foot = _bands(self.whole[0].crop((x0, y0, x1, y1)), inside[0], int(raw.get("bars") or 1), up)
        plain = _cut(self.whole, (x0, y0, x1, y1))
        if up:
            _paste(plain, inside, 0, head, (x1 - x0, foot - head))
        else:
            _paste(plain, inside, foot, head, (x1 - x0 - foot, y1 - y0 - head))
        edge = _cut(self.whole, (x0, y0, x1, y1))  # the panel's own rim stays as it was drawn
        rim = _even(4 * self.k)
        for i, (p, e) in enumerate(zip(plain, edge, strict=True)):
            r = rim if i == 0 else rim // 2
            for box in ((0, 0, r, p.height), (p.width - r, 0, p.width, p.height), (0, 0, p.width, r), (0, p.height - r, p.width, p.height)):
                p.paste(e.crop(box), box[:2])
        self.parts.append({**base, "how": "fade", "for": 0.45, "box": (x0, y0, x1, y1), "new": plain})
        for i, (a, b) in enumerate(bands):
            a, b = max(a, rim), min(b, (x1 - x0 if up else y1 - y0) - rim)
            box = (x0 + a, y0 + head, x0 + b, y0 + foot) if up else (x0 + foot, y0 + a, x1 - rim, y0 + b)
            self.parts.append({**base, "bg": inside, "box": box, "at": raw["at"] + 0.35 + i * raw["step"], "over": True})

    def _stage(self, t: float) -> Planes:
        """The picture with every part as far as it has come."""
        if self.still is not None:
            return self.still
        moving = []
        for part in list(self.parts):
            if t >= part["at"] + part["for"]:
                box = part["box"]
                _paste(self.kept, part.get("new") or _cut(self.whole, box), box[0], box[1])
                self.parts.remove(part)
            elif t > part["at"]:
                moving.append(part)
        if not self.parts:
            self.still = self.whole
            return self.still
        if not moving:
            return self.kept
        out = [p.copy() for p in self.kept]
        for part in moving:
            self._draw(out, part, _ease((t - part["at"]) / part["for"]))
        return out

    def _draw(self, out: Planes, part: dict[str, Any], done: float) -> None:
        x0, y0, x1, y1 = part["box"]
        how = part["how"]
        if how in {"rise", "fade"}:
            new = part.get("new") or _cut(self.whole, part["box"])
            old = [Image.new("L", p.size, bg) for p, bg in zip(new, part["bg"], strict=True)] if self.ground is None else _cut(self.ground, part["box"])
            seen = [Image.blend(a, b, done) for a, b in zip(old, new, strict=True)]
            drop = _even((1 - done) * 16 * self.k / 2) if how == "rise" else 0
            _paste(out, [p.crop((0, 0, p.width, p.height - drop // (1 if i == 0 else 2))) for i, p in enumerate(seen)], x0, y0 + drop)
        elif how in {"grow_right", "wipe", "draw"}:
            edge = _even(x0 + (x1 - x0) * done)
            if edge > x0:
                _paste(out, _cut(self.whole, (x0, y0, edge, y1)), x0, y0)
        else:
            if "top" not in part:  # grow over what the column really takes, so all bars move at one pace
                seen_box = ImageChops.difference(self.whole[0].crop(part["box"]), Image.new("L", (x1 - x0, y1 - y0), part["bg"][0])).point(lambda v: 255 if v > 14 else 0).getbbox()
                part["top"] = y0 + (seen_box[1] if seen_box else 0)
            edge = _even(y1 - (y1 - part["top"]) * done)
            if edge < y1:
                _paste(out, _cut(self.whole, (x0, edge, x1, y1)), x0, edge)

    def frame(self, t: float) -> Planes:
        stage = self._stage(t)
        z = 1 + (self.zoom - 1) * _slow(t / self.seconds)
        w, h = self.big[0] / z, self.big[1] / z
        fx, fy = self.focus[0] * self.k, self.focus[1] * self.k
        # Zoom towards the point: it stays where it is on the screen and all else moves away from it.
        x, y = fx - fx / z, fy - fy / z
        x, y = min(max(0.0, x), self.big[0] - w), min(max(0.0, y), self.big[1] - h)
        W, H = self.size
        full = stage[0].resize((W, H), Image.Resampling.BILINEAR, box=(x, y, x + w, y + h))
        half = (x / 2, y / 2, (x + w) / 2, (y + h) / 2)
        return [full, *(p.resize((W // 2, H // 2), Image.Resampling.BILINEAR, box=half) for p in stage[1:])]


    def last(self) -> Planes:
        """The picture it ends with, for the move to the next one."""
        self.still = self.whole
        return self.frame(self.seconds)

    def close(self) -> None: ...


class Clip:
    """A piece of a person's own film, read from ffmpeg picture by picture. Its frames are asked for in order."""

    def __init__(self, plan: Mapping[str, Any], index: int, folder: Path) -> None:
        self.size = (int(plan["size"][0]), int(plan["size"][1]))
        self.what = plan["scenes"][index]
        self.seconds = float(self.what["seconds"])
        self.path = Path(self.what["clip"])
        self.start, self.length = float(self.what["start"]), float(self.what["length"])
        self.pipe: subprocess.Popen[bytes] | None = None
        self.now: Planes | None = None

    def _command(self, at: float, count: int) -> list[str]:
        W, H = self.size
        # What it holds is shorter than the scene when the voice needs longer. The last picture then stays, slowly coming nearer.
        if self.what.get("fit") == "whole":
            look = (
                f"split[a][b];[a]scale={W // 8 * 2}:{H // 8 * 2}:force_original_aspect_ratio=increase,crop={W // 8 * 2}:{H // 8 * 2},boxblur=12:2,eq=brightness=-0.12:saturation=0.8,scale={W}:{H}[back];"
                f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2[front];[back][front]overlay=(W-w)/2:(H-h)/2"
            )
        else:
            look = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=bicubic,crop={W}:{H}"
        return [ffmpeg(), "-nostdin", "-loglevel", "error", "-threads", "1", *CLOSED, "-ss", f"{at:.3f}", "-f", "mov", "-i", str(self.path), "-map", "0:v:0", "-filter_complex_threads", "1",
                "-vf", f"{look},fps={FPS},setsar=1,format=yuv420p", "-frames:v", str(count), "-f", "rawvideo", "-"]  # fmt: skip

    def _planes(self, raw: bytes) -> Planes:
        W, H = self.size
        a, b = W * H, W * H // 4
        half = (W // 2, H // 2)
        return [Image.frombytes("L", (W, H), raw[:a]), Image.frombytes("L", half, raw[a : a + b]), Image.frombytes("L", half, raw[a + b : a + 2 * b])]

    def frame(self, t: float) -> Planes:
        need = self.size[0] * self.size[1] * 3 // 2
        if self.pipe is None:
            self.pipe = subprocess.Popen(self._command(self.start, max(1, round(self.length * FPS))), stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)  # noqa: S603
        assert self.pipe.stdout is not None
        raw = self.pipe.stdout.read(need) if t < self.length else b""
        if len(raw) == need:
            self.now = self._planes(raw)
        if self.now is None:
            raise RuntimeError("a clip gave no picture")
        near = self.seconds if self.what.get("near") else max(0.0, self.seconds - self.length)
        gone = t if self.what.get("near") else t - self.length
        return _nearer(self.now, 1 + 0.07 * _slow(gone / near)) if near > 0 and gone > 0 else self.now

    def last(self) -> Planes:
        need, at = self.size[0] * self.size[1] * 3 // 2, max(self.start, self.start + min(self.length, self.seconds) - 0.12)
        raw = subprocess.run(self._command(at, 1), capture_output=True, check=True, timeout=60).stdout  # noqa: S603
        if len(raw) != need:
            raise RuntimeError("a clip gave no last picture")
        planes = self._planes(raw)
        return _nearer(planes, 1.07) if self.what.get("near") or self.seconds > self.length + 1 / FPS else planes

    def close(self) -> None:
        if self.pipe is not None:
            self.pipe.kill()
            self.pipe.wait()


def _nearer(planes: Planes, z: float) -> Planes:
    out = []
    for p in planes:
        w, h = p.width / z, p.height / z
        x, y = (p.width - w) / 2, (p.height - h) / 2
        out.append(p.resize(p.size, Image.Resampling.BILINEAR, box=(x, y, x + w, y + h)))
    return out


def _scene(plan: Mapping[str, Any], index: int, folder: Path) -> Scene | Clip:
    return (Clip if plan["scenes"][index].get("clip") else Scene)(plan, index, folder)


def _bands(chart: Image.Image, bg: int, count: int, up: bool) -> tuple[int, list[tuple[int, int]], int]:
    """(where the chart's title ends, where each bar lives, the line all bars start from).

    Read from the picture. When that is unclear the bars get even shares, and a figure is never cut out.
    """
    ink = ImageChops.difference(chart, Image.new("L", chart.size, bg)).point(lambda v: 255 if v > 14 else 0)
    w, h = ink.size
    edge = max(6, w // 60)  # the rim of the panel is not part of the chart
    for box in ((0, 0, edge, h), (w - edge, 0, w, h), (0, 0, w, edge), (0, h - edge, w, h)):
        ink.paste(0, box)
    rows = list(ink.resize((1, h), Image.Resampling.BOX).tobytes())
    first = next((i for i, v in enumerate(rows) if v), 0)
    gap = next((i for i in range(first, h - 12) if not any(rows[i : i + 12])), 0)
    head = _even(gap + 6) if gap and gap < h * 0.3 else 0
    if up:
        # Bars stand on the line near the bottom: look just above it, where nothing else is.
        low = ink.crop((0, int(h * 0.74), w, int(h * 0.82)))
        runs = _runs(list(low.resize((w, 1), Image.Resampling.BOX).tobytes()), 120, w // 60)
        size, start = w, 0
    else:
        body = ink.crop((0, head, w, h))
        runs = _runs(list(body.resize((1, body.height), Image.Resampling.BOX).tobytes()), 6, 3)
        size, start = body.height, head
    if len(runs) != count:
        runs = [(int(size * i / count), int(size * (i + 1) / count)) for i in range(count)]
    # The line: where the longest stretch of ink through the middle of a bar begins.
    foot, longest = (h if up else 0), 0
    for a, b in runs:
        mid = start + (a + b) // 2
        line = list(ink.crop((mid, head, mid + 1, h) if up else (0, mid, w, mid + 1)).tobytes())
        for c, d in _runs(line, 0, 8):
            if d - c > longest:
                longest, foot = d - c, (head + d if up else c)
    edges = [0, *((a[1] + b[0]) // 2 for a, b in zip(runs, runs[1:], strict=False)), size]
    edges = [min(_even(e), size - size % 2) for e in edges]
    return head, [(start + a, start + b) for a, b in zip(edges, edges[1:], strict=False)], _even(foot)


def _runs(line: list[int], over: int, least: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate([*line, 0]):
        if v > over and start is None:
            start = i
        elif v <= over and start is not None:
            if i - start >= least:
                out.append((start, i))
            start = None
    return out


def _load(path: Path, crop: list[float], size: tuple[int, int]) -> Planes:
    """A part of the picture in the colours of video. ffmpeg does the change, so blues and greens stay true."""
    with Image.open(path) as picture:
        s, across, down = picture.width / PAGE[0], picture.width, picture.height
    x, y, w, h = (round(v * s) for v in crop)
    w, h = min(w, across - x), min(h, down - y)
    raw = subprocess.run(  # noqa: S603 - a fixed program, our own file and numbers
        [ffmpeg(), "-loglevel", "error", "-i", str(path), "-vf",
         f"crop={w}:{h}:{x}:{y},scale={size[0]}:{size[1]}:flags=lanczos+accurate_rnd+full_chroma_int:in_color_matrix=bt601:in_range=pc:out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-frames:v", "1", "-f", "rawvideo", "-"],
        capture_output=True, check=True, timeout=60,
    ).stdout  # fmt: skip
    a, b = size[0] * size[1], size[0] * size[1] // 4
    half = (size[0] // 2, size[1] // 2)
    return [Image.frombytes("L", size, raw[:a]), Image.frombytes("L", half, raw[a : a + b]), Image.frombytes("L", half, raw[a + b : a + 2 * b])]


ENCODE = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-tune", "animation", "-g", "60", "-threads", "1", "-pix_fmt", "yuv420p",
    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
]  # fmt: skip


def draw_scene(plan: Mapping[str, Any], index: int, folder: Path, said: Callable[[int], None]) -> None:
    """One scene as a file of its own. The move from the scene before is at its start."""
    W, H = plan["size"]
    now = _scene(plan, index, folder)
    before = None
    if index:
        before = _scene(plan, index - 1, folder).last()
    words = None
    if now.what.get("captions"):
        from CortexOS.crew import film_draw

        words = film_draw.Words(plan, now.what)
    part = folder / f"scene{index}.part.mp4"
    pipe = subprocess.Popen(  # noqa: S603
        [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *ENCODE, str(part)],
        stdin=subprocess.PIPE,
    )  # fmt: skip
    assert pipe.stdin is not None
    # The whole length in pictures is fixed before, so many scenes in a row never drift from the voice.
    total, turn = round(now.seconds * FPS), round(PUSH_S * FPS)
    tall = H >= W
    for n in range(total):
        planes = now.frame(n / FPS)
        if before is not None and n < turn:
            planes = _push(before, planes, _slow((n + 1) / (turn + 1)), tall)
        if words is not None:
            planes = words.over(planes, n / FPS)
        for plane in planes:
            pipe.stdin.write(plane.tobytes())
        if n % 15 == 14:
            said(15)
    said(total % 15)
    now.close()
    pipe.stdin.close()
    if pipe.wait() != 0:
        raise RuntimeError("ffmpeg could not write a scene")
    os.replace(part, folder / f"scene{index}.mp4")


def _push(old: Planes, new: Planes, done: float, tall: bool) -> Planes:
    """The next picture moves the last one out: sideways when wide, upwards on a phone."""
    out = []
    long = old[0].height if tall else old[0].width
    by = _even(long * done)
    for i, (a, b) in enumerate(zip(old, new, strict=True)):
        d = by if i == 0 else by // 2
        plane = Image.new("L", a.size)
        plane.paste(a, (0, -d) if tall else (-d, 0))
        plane.paste(b, (0, a.height - d) if tall else (a.width - d, 0))
        out.append(plane)
    return out


# -- the whole video -------------------------------------------------------------


def ffmpeg() -> str:
    found = os.environ.get("CREW_FFMPEG", "").strip() or shutil.which("ffmpeg") or ""
    if not found:
        raise OutputError("The video maker (ffmpeg) is not on this computer, so no video was made.", status=503)
    return found


class Stopped(Exception):
    """The person stopped it."""


#: Before an ``-i`` that a person gave: only files on this disk, only the kinds we take, and no file that names another.
KINDS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav"
CLOSED = ["-protocol_whitelist", "file", "-format_whitelist", KINDS]


def quiet_env() -> dict[str, str]:
    """What a process of ours needs from this one: no keys, no addresses."""
    return {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "LD_LIBRARY_PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "CREW_FFMPEG", "CREW_FILM_FONT"}}


def run(command: list[str], timeout: float, *, stop: Callable[[], bool] = lambda: False, env: Mapping[str, str] | None = None, heard: Callable[[str], None] | None = None) -> tuple[bytes, str]:  # fmt: skip
    """Run one program and give back (what it wrote, what it complained of). A stop kills it and all it started, at once."""
    work = subprocess.Popen(command, env=dict(env or quiet_env()), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)  # noqa: S603
    got: list[bytes] = []
    said: list[bytes] = []

    def out() -> None:
        assert work.stdout is not None
        for piece in iter(work.stdout.readline if heard else lambda: work.stdout.read(65536), b""):  # type: ignore[union-attr]
            if heard:
                heard(piece.decode("utf-8", "replace").strip())
            else:
                got.append(piece)

    def err() -> None:
        assert work.stderr is not None
        for piece in iter(lambda: work.stderr.read(65536), b""):  # type: ignore[union-attr]
            said.append(piece)

    ears = [threading.Thread(target=f, daemon=True) for f in (out, err)]
    for ear in ears:
        ear.start()
    end = time.monotonic() + timeout
    try:
        while work.poll() is None:
            if stop():
                raise Stopped
            if time.monotonic() > end:
                raise RuntimeError(f"{Path(command[0]).name} took too long")
            time.sleep(0.04)
    finally:
        if work.poll() is None:
            _kill(work)
        work.wait()
        for ear in ears:
            ear.join(5)
    words = b"".join(said).decode("utf-8", "replace")
    if work.returncode:
        raise RuntimeError(f"{Path(command[0]).name}: {words[-500:]}")
    return b"".join(got), words


def _share(scenes: list[Mapping[str, Any]], workers: int) -> list[list[int]]:
    """Which process draws which scenes, so that they end together."""
    out: list[list[int]] = [[] for _ in range(workers)]
    load = [0.0] * workers
    for i in sorted(range(len(scenes)), key=lambda i: -scenes[i]["seconds"]):
        k = load.index(min(load))
        out[k].append(i)
        load[k] += scenes[i]["seconds"] + 0.7
    return [sorted(x) for x in out if x]


def _kill(worker: subprocess.Popen[Any]) -> None:
    """The worker and the ffmpeg it feeds."""
    if os.name == "posix":
        try:
            os.killpg(worker.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        worker.kill()


def render(
    made: Mapping[str, Any],
    pictures: Iterable[bytes],
    folder: Path,
    *,
    sound: Path | None = None,
    said: Callable[[int, int], None] | None = None,
    stop: Callable[[], bool] = lambda: False,
) -> Path:
    """The finished file in ``folder``, which must be empty and is the caller's to remove."""
    program, folder = ffmpeg(), folder.resolve()
    for i, data in enumerate(pictures):
        (folder / f"page{i}.jpg").write_bytes(data)
    scenes = made["scenes"]
    draw({"size": SHAPES[made["shape"]][0], "scenes": scenes}, folder, said=said, stop=stop)
    out = folder / "video.mp4"
    length = sum(round(s["seconds"] * FPS) for s in scenes) / FPS
    music = [*CLOSED, "-i", str(sound)] if sound else []
    mixed = ["-map", "0:v", "-map", "1:a", "-af", f"apad,atrim=0:{length:.2f},loudnorm=I=-16:TP=-1.5,afade=t=out:st={max(0, length - 1.6):.2f}:d=1.6", "-c:a", "aac", "-b:a", "128k", "-ar", "48000"] if sound else []  # fmt: skip
    run([program, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(folder / "list.txt"), *music, *mixed, "-c:v", "copy", "-movflags", "+faststart", str(out)], 120, stop=stop)
    return out


def _workers() -> int:
    """Two, or what ``CREW_VIDEO_WORKERS`` says on a computer that has other work."""
    said = os.environ.get("CREW_VIDEO_WORKERS", "").strip()
    return int(said) if re.fullmatch(r"[1-4]", said) else max(1, min(2, os.cpu_count() or 1))


def draw(plan: Mapping[str, Any], folder: Path, *, said: Callable[[int, int], None] | None = None, stop: Callable[[], bool] = lambda: False) -> None:
    """Each scene as ``scene<n>.mp4`` in ``folder``, and ``list.txt`` that names them in order."""
    program, folder, scenes = ffmpeg(), folder.resolve(), plan["scenes"]
    todo = [i for i in range(len(scenes)) if not (folder / f"scene{i}.mp4").is_file()]
    shares = [[todo[i] for i in part] for part in _share([scenes[i] for i in todo], _workers())]
    plan = {**plan, "shares": shares}
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    total = sum(round(scenes[i]["seconds"] * FPS) for i in todo)
    done = [0] * len(shares)
    root = str(Path(__file__).resolve().parents[2])
    env = quiet_env() | {"PYTHONPATH": root, "CREW_FFMPEG": program}
    works = [
        subprocess.Popen([sys.executable, "-m", "CortexOS.crew.video", str(folder), str(k)], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)  # noqa: S603
        for k in range(len(shares))
    ]
    wrong: list[str] = []

    def listen(k: int) -> None:
        for line in works[k].stdout or ():
            if line.startswith("f "):
                done[k] += int(line[2:])

    def worry(k: int) -> None:
        wrong.append((works[k].stderr.read() if works[k].stderr else "")[-600:])

    ears = [threading.Thread(target=f, args=(k,), daemon=True) for k in range(len(shares)) for f in (listen, worry)]
    for ear in ears:
        ear.start()
    try:
        while any(w.poll() is None for w in works):
            if stop():
                raise Stopped
            if any(w.poll() not in (None, 0) for w in works):
                break
            if said:
                said(sum(done), total)
            time.sleep(0.1)
    finally:
        for w in works:
            if w.poll() is None:
                _kill(w)
            w.wait()
        for ear in ears:
            ear.join(5)
    if any(w.returncode for w in works):
        raise RuntimeError("a scene could not be drawn: " + " ".join(x for x in wrong if x)[-600:])
    if said:
        said(total, total)
    (folder / "list.txt").write_text("".join(f"file 'scene{i}.mp4'\n" for i in range(len(scenes))), encoding="utf-8")


def _run(command: list[str], timeout: int) -> bytes:
    try:
        got = subprocess.run(command, capture_output=True, timeout=timeout, check=False)  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffmpeg took too long") from exc
    if got.returncode:
        raise RuntimeError("ffmpeg: " + got.stderr.decode("utf-8", "replace")[-500:])
    return got.stdout


def picture_at(path: Path, seconds: float) -> Image.Image:
    data = _run([ffmpeg(), "-loglevel", "error", *CLOSED, "-ss", f"{seconds:.3f}", "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], 60)
    if not data:
        raise OutputError(f"The video has no picture at {seconds:.1f} seconds.", status=502)
    with Image.open(io.BytesIO(data)) as picture:
        return picture.convert("RGB")


def about(path: Path) -> dict[str, Any]:
    """Length, size and kind, read from the file itself. ffmpeg prints them when it is given no output."""
    got = subprocess.run([ffmpeg(), "-hide_banner", *CLOSED, "-i", str(path)], capture_output=True, timeout=60, check=False)  # noqa: S603
    return {**told(got.stderr.decode("utf-8", "replace")), "bytes": path.stat().st_size}


def told(text: str) -> dict[str, Any]:
    """The same from what ffmpeg has printed about a file."""
    length = re.search(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", text)
    size = re.search(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})", text)
    return {
        "seconds": int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3]) if length else 0.0,
        "video": size[1] if size else "",
        "width": int(size[2]) if size else 0,
        "height": int(size[3]) if size else 0,
        "sound": "Audio:" in text,
    }


def check(path: Path, made: Mapping[str, Any]) -> dict[str, Any]:
    """Read the finished file back. It is only called finished when this passes."""
    found = about(path)
    W, H = SHAPES[made["shape"]][0]
    wrong = []
    if found["video"] != "h264" or (found["width"], found["height"]) != (W, H):
        wrong.append(f"It is {found['video'] or 'not a video'}, {found['width']} by {found['height']}.")
    if abs(found["seconds"] - made["seconds"]) > 0.5:
        wrong.append(f"It lasts {found['seconds']:.1f} seconds and should last {made['seconds']:.1f}.")
    if not wrong:
        # The first picture is taken a moment in: a film starts on a plain field of colour.
        for name, at in (("first", 1.5), ("last", found["seconds"] - 0.4)):
            if max(ImageStat.Stat(picture_at(path, at).convert("L")).stddev) < 2:
                wrong.append(f"Its {name} picture is blank.")
    if wrong:
        raise OutputError("The video did not pass its check, so it was not kept.", status=502, reasons=wrong)
    return found


def smaller(path: Path, out: Path, most_bytes: int) -> dict[str, Any] | None:
    """The same video under a size, or None when it could not be read any more at that size."""
    found = about(path)
    if not found["seconds"]:
        return None
    audio = 64_000 if found["sound"] else 0
    rate = int(most_bytes * 8 * 0.92 / found["seconds"]) - audio
    if rate < 260_000:  # under this, small words in a 720 line picture fall apart
        return None
    short = 720 if rate < 1_600_000 else 1080
    scale = f"scale=-2:{short}" if found["width"] >= found["height"] else f"scale={short}:-2"
    sound = ["-c:a", "aac", "-b:a", "64k"] if found["sound"] else ["-an"]
    _run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(path), "-vf", scale + ":flags=lanczos", "-c:v", "libx264", "-preset", "fast", "-crf", "24", "-maxrate", str(rate),
          "-bufsize", str(rate), "-tune", "animation", "-pix_fmt", "yuv420p", *sound, "-movflags", "+faststart", str(out)], 600)  # fmt: skip
    return about(out) if out.stat().st_size <= most_bytes else None


def _part(folder: Path, k: int) -> None:
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    if hasattr(os, "nice"):
        os.nice(5)  # the app answers people first
    for index in plan["shares"][k]:
        draw_scene(plan, index, folder, lambda n: print(f"f {n}", flush=True))


if __name__ == "__main__":
    _part(Path(sys.argv[1]), int(sys.argv[2]))
