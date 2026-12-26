"""The prompts a customer's helpers are sent, one file for each version.

A new wording is a new file beside the old one; a published file is not edited. A prompt that did not change in a version
has no file for it, and the one before counts. ``CREW_PROMPTS=v1`` brings an earlier wording back without a new build.
"""

from __future__ import annotations

import os
from pathlib import Path

VERSION_ENV = "CREW_PROMPTS"
VERSIONS = ("v1", "v2", "v3")
CURRENT = "v3"
_HERE = Path(__file__).resolve().parent


def version() -> str:
    asked = os.environ.get(VERSION_ENV, "").strip().lower()
    return asked if asked in VERSIONS else CURRENT


def read(name: str) -> str:
    """The wording of the version in use, or the newest one before it. One that came later than that is read as it first was."""
    there = [v for v in VERSIONS if (_HERE / f"{name}.{v}.md").is_file()]
    picked = [v for v in there if v <= version()] or there[:1]
    return (_HERE / f"{name}.{picked[-1]}.md").read_text(encoding="utf-8").rstrip("\n")
