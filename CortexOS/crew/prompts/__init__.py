"""The prompts a customer's helpers are sent, one file for each version.

A new wording is a new file beside the old one; a published file is not edited. ``CREW_PROMPTS=v1``
brings the earlier wording back without a new build.
"""

from __future__ import annotations

import os
from pathlib import Path

VERSION_ENV = "CREW_PROMPTS"
CURRENT = "v2"
_HERE = Path(__file__).resolve().parent


def version() -> str:
    asked = os.environ.get(VERSION_ENV, "").strip().lower()
    return asked if asked in {"v1", "v2"} else CURRENT


def read(name: str) -> str:
    return (_HERE / f"{name}.{version()}.md").read_text(encoding="utf-8").rstrip("\n")
