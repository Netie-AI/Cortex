"""The Constructor on its own, with the real stores, a made-up company and a stand-in for DMS.

    python -m tests.crew_constructor_dev --port 18871 [--things 400] [--state told|untold|down|off|nothing] [--empty] [--dms http://127.0.0.1:8001 --space ID]

``--dms`` asks a real DMS. Every name is invented.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path
from typing import Any

from tests import crew_flow_dev as dev
from tests.crew_constructor_fake import Company, Knows, many, trading
from tests.crew_netie_fake import SPACE


def app(folder: Path, company: Company | None = None, state: str = "told") -> tuple[Any, Knows]:
    from CortexOS.crew import constructor

    constructor.maps.forget()
    made = dev.app(folder)
    knows = Knows({SPACE: Company() if state == "nothing" else company or trading()}, ("names",) if state == "untold" else ("review", "names"))
    made.state.dms.more = knows
    made.state.dms.down = state == "down"
    if state == "off":
        os.environ.pop("CREW_DMS_SPACE", None)
    return made, knows


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18871)
    ask.add_argument("--things", type=int, default=0)
    ask.add_argument("--state", default="told")
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--dms", default="")
    ask.add_argument("--space", default="")
    got = ask.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        made, _ = app(Path(folder), many(got.things) if got.things else None, got.state)
        if got.dms:
            os.environ |= {"CREW_DMS_URL": got.dms, "CREW_DMS_SPACE": got.space}
        if not got.empty:
            dev.seed()
        print("ready", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
