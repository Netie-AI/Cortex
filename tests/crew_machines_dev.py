"""The page Machines inside the whole app, with a made-up company.

    python -m tests.crew_machines_dev [--none] [--many 500] [--dsn "host=... dbname=..."] [--old 22]

``--none``: no machines yet. ``--dsn``: the views of a real plant database (``plant/``). ``--old``: the line has been dead for so many minutes.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from typing import Any


class _Env:
    """What a test's monkeypatch does here, for a program that ends."""

    def setenv(self, name: str, value: str) -> None:
        os.environ[name] = value

    def delenv(self, name: str, raising: bool = True) -> None:
        os.environ.pop(name, None)

    def setattr(self, thing: Any, name: str, value: Any) -> None:
        setattr(thing, name, value)


def many(plant: Any, count: int) -> None:
    """The six machines over and over, on many lines."""

    def change(view: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if view in {"machine_stops", "machine_states", "machine_today"}:
            return rows
        return [{**r, "machine_id": f"{r['machine_id']}-x{n}", "machine": f"{r['machine']} {n}", **({"line": f"Line {n // 12 + 1}"} if "line" in r else {})} for n in range(count // 6 + 1) for r in rows][: count if view == "machines_now" else None]

    plant.change = change


def main() -> None:
    from tests.crew_joined import Joined
    from tests.crew_machines_fake import Plant

    parser = argparse.ArgumentParser()
    parser.add_argument("--none", action="store_true")
    parser.add_argument("--many", type=int, default=0)
    parser.add_argument("--dsn", default="")
    parser.add_argument("--old", type=int, default=0)
    args = parser.parse_args()
    world = Joined(Path(tempfile.mkdtemp(prefix="crew-machines-")), _Env(), people=False)
    plant = Plant(dsn=args.dsn)
    plant.none = args.none
    world.dms.plant = plant.answer
    if args.many:
        many(plant, args.many)
    if args.old:
        plant.older(timedelta(minutes=args.old))
    print(f"{world.base}/app#/machines", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
