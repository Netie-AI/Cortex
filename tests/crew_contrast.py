"""How readable every text colour is on every ground it is used on, glass included.

    python -m tests.crew_contrast

Reads the colours from CortexOS/crew/ui/look.css, so it needs no browser. Glass is mixed with
what may lie behind it: the page, a pressed row, a green button, the light of the field.
"""

from __future__ import annotations

import re
from pathlib import Path

LOOK = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui" / "look.css"
Colour = tuple[float, float, float, float]
SOLID = ("sheet", "lift", "raise", "sink", "ground")
BEHIND = ("sheet", "lift", "raise", "sink", "soft", "ask-soft", "fill", "series", "lit-1", "lit-2", "lit-3", "ground")
RAIL_SHARE = 0.58  # app.css: the rail lets more of the light through


def parse(text: str) -> Colour:
    if text.startswith("#"):
        raw = text[1:]
        raw = "".join(c * 2 for c in raw) if len(raw) == 3 else raw
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 1.0)
    got = re.fullmatch(r"rgb\((\d+) (\d+) (\d+) / ([\d.]+)\)", text)
    assert got is not None, text
    return (float(got[1]), float(got[2]), float(got[3]), float(got[4]))


def over(top: Colour, under: Colour, share: float = 1.0) -> Colour:
    a = top[3] * share
    return (*(top[i] * a + under[i] * (1 - a) for i in range(3)), 1.0)  # type: ignore[return-value]


def ratio(a: Colour, b: Colour) -> float:
    def light(c: Colour) -> float:
        parts = [v / 255 for v in c[:3]]
        lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def themes(css: str | None = None) -> dict[str, dict[str, Colour]]:
    text = css if css is not None else LOOK.read_text(encoding="utf-8")
    found: dict[str, dict[str, str]] = {}
    for name, start in (("light", ":root {"), ("dark", "@media (prefers-color-scheme: dark) {")):
        at = text.index(start)
        block = text[at : text.index("\n}" if name == "light" else "\n  }", at)]
        found[name] = dict(re.findall(r"--([a-z0-9-]+): (#[0-9a-f]{3,6}|rgb\([^)]*\));", block))
    dark = {**found["light"], **found["dark"]}
    return {k: {n: parse(v) for n, v in d.items()} for k, d in (("light", found["light"]), ("dark", dark))}


def pairs() -> list[tuple[str, str, str, float]]:
    """(theme, words, ground, contrast) for each pair the pages use."""
    out = []
    for theme, c in themes().items():
        for words in ("ink", "mute", "main", "ask", "bad", "good"):
            out += [(theme, words, g, ratio(c[words], c[g])) for g in SOLID]
        out += [(theme, w, g, ratio(c[w], c[g])) for w, g in (("ink", "soft"), ("main", "soft"), ("ink", "mine"), ("ink", "ask-soft"), ("ask", "ask-soft"), ("bad", "bad-soft"), ("good", "good-soft"), ("on-fill", "fill"), ("on-fill", "fill-2"), ("glass-mute", "soft"))]
        out.append((theme, "sheet", "ink", ratio(c["sheet"], c["ink"])))  # the line after something was done
        for g in BEHIND:
            glass = over(c["glass"], c[g])
            out += [(theme, w, f"glass over {g}", ratio(c[w], glass)) for w in ("ink", "glass-mute")]
        for g in ("lit-1", "lit-2", "lit-3", "ground"):
            rail = over(c["glass"], c[g], RAIL_SHARE)
            out += [(theme, w, f"rail over {g}", ratio(c[w], rail)) for w in ("ink", "mute")]
    return out


def main() -> None:
    rows = sorted(pairs(), key=lambda r: r[3])
    print(f"{len(rows)} pairs, lowest {rows[0][3]:.2f}")
    for theme, words, ground, got in rows[:16]:
        print(f"{got:6.2f}  {theme:5}  {words} on {ground}")


if __name__ == "__main__":
    main()
