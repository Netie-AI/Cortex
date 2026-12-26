"""The data folder is for its owner only. POSIX only; on Windows the folder's own rights already do this."""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def _shut(path: str) -> None:
    """Take every right away from group and others. The owner's own rights, and so a program bit, stay."""
    mode = os.lstat(path).st_mode
    if mode & 0o170000 != 0o120000 and mode & 0o077:  # never through a link
        os.chmod(path, mode & 0o7700)


def close(data_dir: Path, *, whole: bool) -> None:
    """The folder becomes 700. ``whole``: also every file in it, and every file this program makes from now on.

    Without ``whole`` the files keep their rights: the operator's helpers may run in containers as another user.
    The shut folder already keeps the other accounts of the computer out.
    """
    if os.name != "posix":
        return
    folder = Path(data_dir).resolve()
    if folder in (Path("/"), Path.home()) or (folder.exists() and folder.stat().st_mode & 0o1000):
        log.warning("%s is a shared place, so its rights were left alone. Give Netie a folder of its own.", folder)
        return
    if whole:
        os.umask(0o077)  # SQLite's -wal and -shm files, and everything else made from here on
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    failed = 0
    paths = [str(folder)]
    if whole:
        for top, dirs, files in os.walk(folder):  # does not follow links
            paths += [os.path.join(top, name) for name in (*dirs, *files)]
    for path in paths:
        try:
            _shut(path)
        except FileNotFoundError:
            pass
        except OSError:
            failed += 1
    if failed:
        log.warning("%d file(s) in %s could not be closed to other users. Check who owns them.", failed, folder)
