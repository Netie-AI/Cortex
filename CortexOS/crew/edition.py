"""How one workspace looks: its edition, and what each person pinned to the menu.

A workspace is a company of this install (see ``companies``). Its edition is "business" or
"personal" and changes only what the menu shows and how words read. It is not a permission: every
page and route stays as it was. A workspace made before editions has no file and stays business.
``CREW_EDITION`` sets what a new one starts as.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from CortexOS.crew import companies, company, outputs
from CortexOS.crew.netie_routes import person, several

EDITIONS = ("business", "personal")
_PAGE = re.compile(r"[a-z0-9-]{1,40}")


def _file(data_dir: Path, space_id: str) -> Path:
    return companies.folder(data_dir, space_id) / "workspace.json"


def _read(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def of(data_dir: Path, space_id: str) -> str:
    said = _read(_file(data_dir, space_id)).get("edition")
    return said if said in EDITIONS else "business"


def born(folder: Path, new: bool) -> None:
    """A workspace that did not exist before takes the edition this install starts with."""
    first = os.environ.get("CREW_EDITION", "").strip().lower()
    if new and first in EDITIONS and not (folder / "workspace.json").exists():
        folder.mkdir(parents=True, exist_ok=True)
        companies.write_json(folder / "workspace.json", {"edition": first})


class EditionIn(BaseModel):
    edition: Literal["business", "personal"]


class PinsIn(BaseModel):
    pins: list[str] = Field(max_length=40)


def in_use() -> bool:
    """Something is here already: a record, a file or a figure. A copy in use is not asked what it is for."""
    return any(company.live.find(k, limit=1)["items"] for k in ("accounts", "tasks", "notes")) or bool(outputs.current().files(1))


def build_edition_router(data_dir: Path) -> APIRouter:
    api = APIRouter(prefix="/crew/company")

    def keep(change: dict[str, Any]) -> None:
        with companies.SWITCH:
            path = _file(data_dir, companies.current())
            companies.write_json(path, _read(path) | change)

    @api.get("/workspace")
    def workspace() -> dict[str, Any]:
        with companies.SWITCH:
            here = companies.current()
            pins = _read(_file(data_dir, here)).get("pins")
            others: list[str] = []
            if companies.many_allowed():
                owner = companies.first(data_dir)
                home = data_dir / "companies"
                made = sorted(p.name for p in home.iterdir() if p.is_dir()) if home.is_dir() else []
                others = [s for s in dict.fromkeys([owner, *made]) if s and s != here]
            return {
                "space": here,
                "ask": "edition" not in _read(_file(data_dir, here)) and person().role in {"owner", ""} and not in_use(),
                "edition": of(data_dir, here),
                "pins": pins.get(person().id) if isinstance(pins, dict) else None,
                "several": several(data_dir),
                "others": [{"space": s, "edition": of(data_dir, s)} for s in others],
            }

    @api.put("/workspace")
    def choose(body: EditionIn) -> dict[str, str]:
        keep({"edition": body.edition})
        return {"edition": body.edition}

    @api.put("/pins")
    def pin(body: PinsIn) -> dict[str, list[str]]:
        mine = [p for p in dict.fromkeys(body.pins) if _PAGE.fullmatch(p)]
        with companies.SWITCH:
            had = _read(_file(data_dir, companies.current())).get("pins")
            keep({"pins": (had if isinstance(had, dict) else {}) | {person().id: mine}})
        return {"pins": mine}

    return api
