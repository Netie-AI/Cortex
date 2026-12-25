"""Is the secure box built on this branch yet?

Lanes A to D land on their own branches (see ``SECURE_BOX_API.md``). On a clone that only has
lane E's attacker, none of their modules exist. Every attack test that needs a real card, a real
request or a real fill must skip with a clear reason rather than fail on an ``ImportError`` -
and must stop skipping the moment the real pieces are merged in, with no edit needed here beyond
what this file already checks for.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

#: lane C - the tool, the routes, the card data
_CREW_MODULES = (
    "CortexOS.crew.secure_box",
    "CortexOS.crew.secure_box_routes",
    "CortexOS.crew.secure_box_tools",
)
#: lane D - the card itself
_UI_FILES = (
    REPO / "CortexOS" / "crew" / "ui" / "co-secure-box.js",
    REPO / "CortexOS" / "crew" / "ui" / "co-secure-box.css",
)


def _module_missing(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is None
    except (ImportError, ModuleNotFoundError, ValueError):
        return True


def _computer_box_has_fill_secret() -> bool:
    """Lane B's ``computer_box`` addition: ``do: "fill_secret"``."""
    box_dir = REPO / "computer_box"
    try:
        text = (box_dir / "browser.py").read_text(encoding="utf-8")
    except OSError:
        return False
    return "fill_secret" in text


@dataclass(frozen=True)
class Readiness:
    ready: bool
    reason: str
    missing: tuple[str, ...] = field(default_factory=tuple)


def _readiness(missing: list[str], *, label: str) -> Readiness:
    if missing:
        return Readiness(False, f"secure box not built on this branch ({label} missing: {', '.join(missing)})", tuple(missing))
    return Readiness(True, "", ())


def computer_box_fill_readiness() -> Readiness:
    """Lane B only: ``computer_box`` can type a server-held value and check the frame's own host."""
    missing = [] if _computer_box_has_fill_secret() else ["computer_box: do 'fill_secret'"]
    return _readiness(missing, label="lane B")


def crew_box_readiness() -> Readiness:
    """Lane C only: the tool, the routes, the card data."""
    missing = [m for m in _CREW_MODULES if _module_missing(m)]
    return _readiness(missing, label="lane C")


def card_ui_readiness() -> Readiness:
    """Lane D only: the card itself."""
    missing = [str(p.relative_to(REPO)) for p in _UI_FILES if not p.is_file()]
    return _readiness(missing, label="lane D")


def secure_box_readiness() -> Readiness:
    """Every lane's piece this file knows to look for - the whole box, end to end."""
    missing = list(crew_box_readiness().missing) + list(computer_box_fill_readiness().missing) + list(card_ui_readiness().missing)
    return _readiness(missing, label="A-D")


#: Computed once at import time; every lane adds its pieces as a whole commit, so this does not
#: need to be re-checked mid-run.
SECURE_BOX = secure_box_readiness()
COMPUTER_BOX_FILL = computer_box_fill_readiness()
CREW_BOX = crew_box_readiness()
CARD_UI = card_ui_readiness()
