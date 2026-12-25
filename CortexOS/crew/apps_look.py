"""The colours of a page from the company's own, and the page itself as one file that needs nothing else.

A company gives one or two colours. Everything else on the page is worked out from the first one in OKLCH, a colour space in
which the same lightness looks alike for every hue, and each pair of words and ground is measured: 4.5 to 1 at least, by day
and by night. The runtime (``ui/app-run.js`` and ``ui/app-run.css``) goes into the file with its hash in the header of the
answer, so no other script can run in it and a page that was shipped keeps the runtime it was shipped with.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

UI = Path(__file__).resolve().parent / "ui"
#: Where a company gave no colour: one of these, always the same one for the same name.
PLAIN = ("#1F4E8C", "#0F6B5C", "#8A3F16", "#5A3E8E", "#7A2346", "#2D3A45")
SANDBOX = "sandbox allow-scripts allow-forms allow-modals"
#: What a page may never do, whoever wrote it. The sandbox gives it an origin of its own: no cookies, no storage, nothing of Netie.
SHUT = f"{SANDBOX}; default-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'; worker-src 'none'; manifest-src 'none'"


def _linear(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _gamma(v: float) -> float:
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def _rgb(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def to_oklch(colour: str) -> tuple[float, float, float]:
    r, g, b = (_linear(v) for v in _rgb(colour))
    lms = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b, 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    x, y, z = (v ** (1 / 3) for v in lms)
    light = 0.2104542553 * x + 0.7936177850 * y - 0.0040720468 * z
    a, c = 1.9779984951 * x - 2.4285922050 * y + 0.4505937099 * z, 0.0259040371 * x + 0.7827717662 * y - 0.8086757660 * z
    return light, math.hypot(a, c), math.degrees(math.atan2(c, a)) % 360


def oklch(light: float, chroma: float, hue: float) -> str:
    """The colour, with its strength taken back until a screen can show it."""
    while True:
        a, c = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        x, y, z = (light + 0.3963377774 * a + 0.2158037573 * c) ** 3, (light - 0.1055613458 * a - 0.0638541728 * c) ** 3, (light - 0.0894841775 * a - 1.2914855480 * c) ** 3
        rgb = (4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z, -0.0041960863 * x - 0.7034186147 * y + 1.7076147010 * z)
        if chroma < 0.002 or all(-0.0005 <= v <= 1.0005 for v in rgb):
            return "#" + "".join(f"{round(255 * _gamma(min(1.0, max(0.0, v)))):02X}" for v in rgb)
        chroma -= 0.004


def light_of(colour: str) -> float:
    r, g, b = (_linear(v) for v in _rgb(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    x, y = sorted((light_of(a), light_of(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def _reach(light: float, chroma: float, hue: float, grounds: list[str], need: float, step: float) -> str:
    """The colour nearest to this one that can be read on all these grounds."""
    while True:
        found = oklch(light, chroma, hue)
        if all(contrast(found, g) >= need for g in grounds) or not 0.03 < light < 0.985:
            return found
        light += step


def palette(colors: list[str], name: str, look: str) -> dict[str, dict[str, str]]:
    """``{"day": {...}, "night": {...}}``: every colour of the page by its job."""
    first = colors[0] if colors else PLAIN[int(hashlib.sha256(name.encode()).hexdigest(), 16) % len(PLAIN)]
    light, chroma, hue = to_oklch(first)
    grey = chroma < 0.02  # a company in black and white stays so
    tint = 0.0 if grey else min(0.012, chroma)
    warm, warmth = (75.0, 0.012) if look == "paper" else (hue, tint * 0.35)
    strong = 0.0 if grey else max(0.06, min(chroma, 0.25))
    ground, sheet = oklch(0.985 if look != "paper" else 0.975, warmth, warm), oklch(1.0 if look != "paper" else 0.988, warmth * 0.6, warm)
    wash = oklch(0.955, min(0.017, strong), hue)
    main = _reach(min(light, 0.56), strong, hue, [ground, sheet, wash], 4.6, -0.01)
    fill = _reach(min(light, 0.6), strong, hue, ["#FFFFFF"], 4.6, -0.01)
    second = _second(colors, hue, strong)
    fill_n = _reach(0.5, strong, hue, ["#FFFFFF"], 4.6, -0.01)
    on = on_n = "#FFFFFF"
    if light > 0.72 and chroma > 0.08:  # a yellow or a light green is only itself with dark words on it
        fill = fill_n = oklch(light, chroma, hue)
        on = on_n = _reach(0.24, 0.03, hue, [fill], 7.0, -0.01)

    def quiet(ground_: str, on_: str) -> str:
        found = _reach(0.9 if on_ == "#FFFFFF" else 0.34, min(0.04, strong), hue, [ground_], 4.6, 0.01 if on_ == "#FFFFFF" else -0.01)
        return found if contrast(found, ground_) >= 4.5 else on_

    day = {
        "ground": ground, "sheet": sheet, "wash": wash, "ink": oklch(0.235, tint * 1.6, hue), "mute": _reach(0.5, tint * 1.6, hue, [ground, wash], 4.6, -0.01), "line": oklch(0.905, tint, hue), "line2": oklch(0.8, tint * 1.4, hue),
        "main": main, "fill": fill, "deep": oklch(max(0.2, to_oklch(fill)[0] - 0.08), strong * 0.9, hue), "onfill": on, "onfill2": quiet(fill, on), "soft": oklch(0.85, min(0.055, strong), hue),
        "second": _reach(second[0], second[1], second[2], [ground], 3.1, -0.01), "low": _reach(0.52, 0.13, 55, [ground, oklch(0.95, 0.045, 75)], 4.6, -0.01), "lowsoft": oklch(0.95, 0.045, 75), "bad": _reach(0.5, 0.17, 27, [ground, oklch(0.95, 0.03, 25)], 4.6, -0.01), "badsoft": oklch(0.95, 0.03, 25),
    }  # fmt: skip
    g, s = oklch(0.175, tint, hue), oklch(0.215, tint, hue)
    w = oklch(0.245, min(0.03, strong), hue)
    night = {
        "ground": g, "sheet": s, "wash": w, "ink": oklch(0.945, tint * 0.5, hue), "mute": _reach(0.72, tint, hue, [g, w, s], 4.6, 0.01), "line": oklch(0.3, tint, hue), "line2": oklch(0.42, tint, hue),
        "main": _reach(0.78, min(strong, 0.13), hue, [g, s, w], 4.6, 0.01), "fill": fill_n, "deep": oklch(0.36, strong * 0.9, hue), "onfill": on_n, "onfill2": quiet(fill_n, on_n), "soft": oklch(0.42, min(0.07, strong), hue),
        "second": _reach(max(0.68, second[0]), second[1], second[2], [g], 3.1, 0.01), "low": _reach(0.8, 0.12, 75, [g, oklch(0.29, 0.05, 70)], 4.6, 0.01), "lowsoft": oklch(0.29, 0.05, 70), "bad": _reach(0.76, 0.13, 25, [g, oklch(0.28, 0.06, 25)], 4.6, 0.01), "badsoft": oklch(0.28, 0.06, 25),
    }  # fmt: skip
    return {"day": day, "night": night}


def _second(colors: list[str], hue: float, strong: float) -> tuple[float, float, float]:
    if len(colors) > 1:
        found = to_oklch(colors[1])
        if found[1] > 0.03:
            return min(found[0], 0.62), min(found[1], 0.18), found[2]
    return 0.6, max(0.09, min(strong, 0.13)), (hue + 150) % 360


def brand_of(brand: Mapping[str, Any]) -> dict[str, Any]:
    """What a page keeps of the company's brand."""
    logo = str(brand.get("logo") or "")
    return {"name": str(brand.get("name") or ""), "colors": [str(c) for c in brand.get("colors") or []][:2], "logo": logo if len(logo) < 1_500_000 else ""}


def _var(colours: Mapping[str, str]) -> str:
    return "".join(f"--{k}:{v};" for k, v in colours.items())


def _own(kind: str, text: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'" if text else f"'none' /* {kind} */"


def build(page: Mapping[str, Any]) -> tuple[bytes, str]:
    """(the finished file, the header that lets exactly its own script and style run)."""
    look = str(page.get("look") or "clear")
    brand = page.get("brand") or {}
    colours = palette(list(brand.get("colors") or []), str(brand.get("name") or page["title"]), look)
    style = (UI / "app-run.css").read_text(encoding="utf-8")
    style = f":root{{{_var(colours['day'])}}}\n@media (prefers-color-scheme:dark){{:root{{{_var(colours['night'])}}}}}\n@media print{{:root{{{_var({**colours['day'], 'ground': '#FFFFFF', 'sheet': '#FFFFFF'})}}}}}\n" + style
    script = (UI / "app-run.js").read_text(encoding="utf-8")
    if "</script" in script.lower() or "</style" in style.lower():
        raise ValueError("the runtime closes its own tag")
    held = json.dumps({k: v for k, v in page.items() if k != "odd"}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    title, lead = html.escape(str(page["title"] or "Page")), html.escape(str(page.get("lead") or ""))
    icon = brand.get("logo") or "data:image/svg+xml," + "".join(f"%{b:02X}" for b in f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="{colours["day"]["fill"]}"/></svg>'.encode())
    text = (
        f'<!doctype html>\n<html lang="en" data-look="{look}">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{title}</title>\n'
        f'<meta name="color-scheme" content="light dark">\n<meta name="robots" content="noindex">\n<link rel="icon" href="{html.escape(str(icon), quote=True)}">\n<style>{style}</style>\n</head>\n<body>\n'
        f'<div id="page"><h1>{title}</h1><p>{lead}</p></div>\n<script type="application/json" id="held">{held}</script>\n<script>{script}</script>\n</body>\n</html>\n'
    )
    return text.encode("utf-8"), f"{SHUT}; script-src {_own('script', script)}; style-src {_own('style', style)} ; img-src data:; frame-ancestors 'self'"


def dropped_header(within: str) -> str:
    """For a file somebody dropped in: its own files and nothing else. ``within`` is the address they lie under."""
    return f"{SHUT}; script-src 'unsafe-inline' 'unsafe-eval' blob: {within}; style-src 'unsafe-inline' {within}; img-src data: blob: {within}; font-src data: {within}; media-src data: blob: {within}"


def frame(title: str, src: str, within: str) -> tuple[bytes, str]:
    """The empty page round a dropped one. ``frame-src`` holds it in: a page that is on top could go to any address, and take words along in it."""
    style = "html,body{margin:0;height:100%;background:Canvas}iframe{display:block;width:100%;height:100vh;height:100dvh;border:0}"
    text = (
        f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{html.escape(title)}</title>\n<meta name="robots" content="noindex">\n<link rel="icon" href="data:,">\n<style>{style}</style>\n</head>\n'
        f'<body>\n<iframe src="{html.escape(src, quote=True)}" title="{html.escape(title, quote=True)}" sandbox="allow-scripts allow-forms allow-modals" allow="fullscreen" referrerpolicy="no-referrer"></iframe>\n</body>\n</html>\n'
    )
    return text.encode("utf-8"), f"{SHUT}; style-src {_own('style', style)}; img-src data:; frame-src {within}; frame-ancestors 'self'"
