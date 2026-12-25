"""Count and measure the bars in an SVG chart. Stdlib only."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict

Box = tuple[float, float]  # width, height

_LENGTH = re.compile(r"^\s*(-?\d*\.?\d+(?:e-?\d+)?)\s*(?:px)?\s*$", re.I)
_PATH = re.compile(r"([MLHVZmlhvz])|(-?\d*\.?\d+(?:e-?\d+)?)")


def parse(body: bytes) -> ET.Element | None:
    """The root element, or None when this is not a well-formed SVG."""
    if b"<!ENTITY" in body:
        return None
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, ValueError, LookupError):
        return None
    return root if root.tag.rsplit("}", 1)[-1] == "svg" else None


def _num(raw: str | None) -> float | None:
    hit = _LENGTH.match(raw or "")
    return float(hit.group(1)) if hit else None


def _path_box(d: str) -> Box | None:
    """Box of a closed straight-line path (how matplotlib draws a bar)."""
    if re.search(r"[^MLHVZmlhvz0-9eE.,\s+-]", d) or "z" not in d.lower():
        return None
    x = y = 0.0
    points: list[Box] = []
    cmd = ""
    nums: list[float] = []
    for letter, number in _PATH.findall(d):
        if letter:
            cmd, nums = letter, []
            continue
        nums.append(float(number))
        rel = cmd.islower()
        if cmd in "Hh" and cmd:
            x = nums[0] + (x if rel else 0)
        elif cmd in "Vv" and cmd:
            y = nums[0] + (y if rel else 0)
        elif len(nums) == 2:
            x, y = nums[0] + (x if rel else 0), nums[1] + (y if rel else 0)
        else:
            continue
        points.append((x, y))
        nums = []
    if len({(round(px, 3), round(py, 3)) for px, py in points}) != 4:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return max(xs) - min(xs), max(ys) - min(ys)


def boxes(root: ET.Element) -> list[Box]:
    out: list[Box] = []
    skip = {id(e) for t in root.iter() if t.tag.endswith(("defs", "clipPath")) for e in t.iter()}
    for el in root.iter():
        if id(el) in skip or not isinstance(el.tag, str):
            continue
        tag = el.tag.rsplit("}", 1)[-1]
        box: Box | None = None
        if tag == "rect":
            w, h = _num(el.get("width")), _num(el.get("height"))
            box = (w, h) if w is not None and h is not None else None
        elif tag == "path":
            box = _path_box(el.get("d") or "")
        if box and box[0] > 0 and box[1] > 0:
            out.append(box)
    return out


def bars_match(shapes: list[Box], values: list[int], tolerance: float = 0.04) -> tuple[bool, str]:
    """One set of equally thick boxes, as many as there are values, with
    lengths in proportion to them. Order is free: the user may get them sorted."""
    want = sorted(v / max(values) for v in values)
    seen: list[int] = []
    for thick in (0, 1):
        groups: dict[int, list[float]] = defaultdict(list)
        for box in shapes:
            groups[round(box[thick] * 10)].append(box[1 - thick])
        for lengths in groups.values():
            seen.append(len(lengths))
            if len(lengths) != len(values):
                continue
            got = sorted(length / max(lengths) for length in lengths)
            if all(abs(a - b) <= tolerance for a, b in zip(got, want, strict=True)):
                return True, f"{len(values)} bars in proportion"
    return False, f"no set of {len(values)} proportional bars; same-width groups: {sorted(seen)[::-1][:6]}"
