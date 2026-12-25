"""What to ask a helper first: at most three things that it can really do with what this company has.

Each one stands on something that was looked up this moment (a file in its folder, tasks that are late, a figure with rows
in it) and needs only what this helper may use. What it stands on is said beside it. When there is nothing to work on there
is no idea, and the page asks for a file instead.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from CortexOS.crew import business_ask, company, file_peek
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from collections.abc import Iterable

MOST = 3
_PAPERS = {".pdf": "PDF", ".docx": "document", ".md": "text", ".txt": "text", ".eml": "mail", ".pptx": "slides"}


def _n(count: int, one: str, many: str = "") -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def from_files(files: Iterable[Path]) -> list[dict[str, str]]:
    """The newest first. A table is asked what stands out in it, a paper what it says."""
    out: list[dict[str, str]] = []
    for path in files:
        seen = file_peek.peek(path)
        if seen["kind"] == "table" and seen["rows"]:
            size = _n(seen["total"], "row") if seen["total"] else "A long table"
            out.append({"text": f"What stands out in {path.name}?", "from": f"{size}: {', '.join(seen['columns'])}", "icon": "tables"})
        elif path.suffix.lower() in _PAPERS and seen["kind"] in {"text", "letter", "slides", "other"}:
            out.append({"text": f"Tell me in five lines what {path.name} says.", "from": f"The {_PAPERS[path.suffix.lower()]} you gave it", "icon": "docs"})
        if len(out) == 2:
            break
    return out


def from_records() -> list[dict[str, str]]:
    try:
        now = company.live.today()["counts"]
        customers = company.live.find("accounts", limit=1)["total"]
    except (company.CompanyError, sqlite3.Error):
        return []
    out = []
    if now["overdue"]:
        out.append({"text": "What is late, and who should do what about it?", "from": f"{_n(now['overdue'], 'thing is', 'things are')} late", "icon": "tasks"})
    if now["deals_no_next_step"]:
        out.append({"text": "Suggest a next step for each open deal that has none.", "from": f"{_n(now['deals_no_next_step'], 'deal has', 'deals have')} none", "icon": "deals"})
    if not out and customers > 2:
        out.append({"text": "Which customers did we not speak to for a while?", "from": _n(customers, "customer"), "icon": "customers"})
    return out


def from_figures() -> tuple[list[dict[str, str]], bool]:
    """From the figures that were read last. The second is True while they are being read: ask again in a moment."""
    from CortexOS.crew import company_app

    if not business_ask.configured():
        return [], False
    try:
        view = company_app._views.peek(os.environ.get(company_app.SPACE_ENV, "").strip())
    except OutputError:
        return [], False
    if view is None:
        return [], True
    out = []
    for tile in view.get("tiles") or []:
        rows, title = len(tile.get("rows") or []), str(tile.get("title") or "")
        if tile.get("status") != "ok" or not rows or not title:
            continue
        if tile.get("kind") == "series":
            out.append({"text": f"{title}: what changed, and why?", "from": f"{_n(rows, 'point')} in your figures", "icon": "numbers"})
        elif tile.get("kind") == "table":
            out.append({"text": f'Go through "{title}" with me.', "from": f"{_n(rows, 'row')} in your figures", "icon": "numbers"})
    return out, False


def from_mail() -> list[dict[str, str]]:
    from CortexOS.crew import mail

    try:
        here = mail.current()
        waits = int(here.listed(kind="reply", done=False, limit=1)["total"]) if here.accounts() else 0
    except (mail.MailError, sqlite3.Error, KeyError):
        return []
    return [{"text": "Which mails wait for my answer? Draft the first one.", "from": f"{_n(waits, 'mail waits', 'mails wait')}", "icon": "mail"}] if waits else []


def ideas(uses: set[str], files: Iterable[Path]) -> dict[str, Any]:
    """``uses``: the groups that are on for this helper (``helper_kinds.USES``)."""
    own = from_files(files)
    figures, soon = from_figures() if "figures" in uses else ([], False)
    sources = [own, figures, from_records() if "records" in uses else [], from_mail() if "mail" in uses else []]
    out: list[dict[str, str]] = []
    for turn in range(MOST):  # one from each source, then the next one from each, so three ideas are of three kinds
        out += [s[turn] for s in sources if len(s) > turn]
    return {"ideas": out[:MOST], "soon": soon and len(out) < MOST}
