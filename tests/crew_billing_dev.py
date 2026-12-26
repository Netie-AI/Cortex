"""The page "Billing check" inside the whole app, with nothing real in it.

    python -m tests.crew_billing_dev [--sample]

``--sample``: the made-up company is already loaded. Without it the page is empty, as for a new company.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import time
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


def main() -> None:
    from tests.crew_joined import Joined

    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    world = Joined(Path(tempfile.mkdtemp(prefix="crew-billing-")), _Env(), people=False)
    if args.sample:
        assert world.owner.post("/crew/billing/try", json={}).status_code == 201
    print(f"{world.base}/app#/billing", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
