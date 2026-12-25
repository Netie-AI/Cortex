"""The real link program in a process of its own, with a pretend desk around it.

    python tests/laptop_link_child.py FOLDER SERVER [--pace 0.1] [--lead 0.1] [--none]

Only what Windows would answer is put in its place: the screen is locked while FOLDER/locked is there, Esc is pressed when
FOLDER/esc appears, and the hands are ``laptop_hands_fake.py``. The rest is the program as people download it.
"""

import argparse
import importlib.util
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# By its path: the folder it lies in has a queue.py, and as a download it lies alone.
_spec = importlib.util.spec_from_file_location("laptop_link", HERE.parent / "CortexOS" / "crew" / "laptop_link.py")
link = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(link)


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("folder", type=Path)
    ask.add_argument("server")
    ask.add_argument("--pace", default="0")
    ask.add_argument("--lead", type=float, default=0.05)
    ask.add_argument("--none", action="store_true")
    got = ask.parse_args()
    folder = got.folder

    class Desk(link.Desk):
        def locked(self) -> bool:
            return (folder / "locked").exists()

        def esc(self) -> bool:
            if (folder / "esc").exists():
                (folder / "esc").unlink(missing_ok=True)
                return True
            return False

    def find(_desk, _folder, refuse):
        if got.none:
            return None
        return link.HostHands([sys.executable, "-I", str(HERE / "laptop_hands_fake.py"), str(folder / "acts.txt"), got.pace], refuse)

    def with_the_test() -> None:
        """A test or a dev server that was killed leaves nobody behind."""
        parent = os.getppid()
        while os.getppid() == parent:
            time.sleep(0.5)
        os._exit(0)

    threading.Thread(target=with_the_test, daemon=True).start()
    link.Desk, link.find_hands = Desk, find
    link.PointerHands.here = lambda _self: False
    link.LEAD_S, link.NAP_MOST_S = got.lead, 1.0
    sys.exit(link.go_on(folder, got.server))


if __name__ == "__main__":
    main()
