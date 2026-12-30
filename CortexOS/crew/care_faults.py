"""What went wrong inside the program, without what it went wrong on.

A fault keeps its type, its place in our code, a count, the first and last time, and a trace made
of file, line and function names. The words of an error are never kept: they hold customer names,
paths, questions and keys, and nothing can tell which. No line of source, no variable, no address
that was asked for. A file or a name is only written down when it belongs to a program module that
is really loaded, so a helper's own script or a made-up name does not get in either.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import logging
import re
import shutil
import sqlite3
import sys
import sysconfig
import threading
import urllib.error
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any

from starlette.routing import BaseRoute

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

    from CortexOS.crew.care import CareStore

ROOT = Path(__file__).resolve().parents[2]
CODE_DIRS = ("CortexOS", "packs", "packages", "netie")
MAX_FRAMES = 25
MAX_CAUSES = 4
ELSEWHERE = "a file outside the program"
UNKNOWN = "an error of a kind we do not know"
_PLACE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./+-]{0,160}\.py:[0-9]{1,7} in [A-Za-z0-9_<>]{1,80}")
_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,120}( \([A-Z0-9_ ]{1,60}\))?")
_ROUTE = re.compile(r"/[A-Za-z0-9_/{}:.-]{0,120}")
_STDLIB = str(Path(sysconfig.get_paths()["stdlib"]).resolve())


def _shown(name: str) -> str | None:
    """The short name of a file of the program, or None for any other file."""
    path = Path(name)
    parts = path.parts
    for marker in ("site-packages", "dist-packages"):
        if marker in parts:
            return "/".join(parts[len(parts) - parts[::-1].index(marker):])
    with contextlib.suppress(ValueError):
        inside = path.relative_to(ROOT)
        return inside.as_posix() if inside.parts[0] in CODE_DIRS else None
    with contextlib.suppress(ValueError):
        return "python/" + path.relative_to(_STDLIB).as_posix()
    return None


def _place(file: str, line: int, function: str, module: Any = None) -> str:
    """``file:line in function`` when the file is a loaded module of the program."""
    if module is None:
        module = next((m for m in list(sys.modules.values()) if getattr(m, "__file__", None) == file), None)
    if getattr(module, "__file__", None) != file:
        return ELSEWHERE
    short = _shown(file)
    text = f"{short}:{int(line)} in {function}"
    return text if short and _PLACE.fullmatch(text) else ELSEWHERE


def _frames(trace: TracebackType | None) -> list[str]:
    out: list[str] = []
    while trace is not None:
        frame = trace.tb_frame
        module = sys.modules.get(str(frame.f_globals.get("__name__")))
        said = _place(frame.f_code.co_filename, trace.tb_lineno, frame.f_code.co_name, module or object())
        if not out or out[-1] != said:
            out.append(said)
        trace = trace.tb_next
    return out if len(out) <= MAX_FRAMES else [*out[:5], "(more steps left out)", *out[-(MAX_FRAMES - 6):]]


def _kind(exc: BaseException) -> str:
    """The class name, when it is a class that a loaded module really has, and a fixed reason code."""
    cls = type(exc)
    held: Any = sys.modules.get(cls.__module__)
    for part in cls.__qualname__.split("."):
        held = getattr(held, part, None)
    name = cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"
    if held is not cls or not _TYPE.fullmatch(name):
        return UNKNOWN
    why = ""
    if isinstance(exc, urllib.error.HTTPError):
        why = f"HTTP {exc.code}" if isinstance(exc.code, int) else ""
    elif isinstance(exc, OSError):
        why = errno.errorcode.get(exc.errno, "") if isinstance(exc.errno, int) else ""
    else:
        code = getattr(exc, "sqlite_errorname", None)
        why = code if isinstance(code, str) and re.fullmatch(r"SQLITE_[A-Z_]{2,50}", code) else ""
    return f"{name} ({why})" if why else name


def describe(exc: BaseException) -> dict[str, Any]:
    """Type, place and trace of an error, with nothing it was about."""
    trace: list[str] = []
    seen: set[int] = set()
    link: BaseException | None = exc
    main: list[str] = []
    while link is not None and id(link) not in seen and len(seen) < MAX_CAUSES:
        steps = _frames(link.__traceback__)
        if seen:
            trace.append(f"caused by {_kind(link)}")
        else:
            main = steps
        seen.add(id(link))
        trace += steps
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)
    ours = [s for s in main if s.startswith(CODE_DIRS) and "care_faults.py" not in s]
    place = (ours or [s for s in main if s != ELSEWHERE] or [ELSEWHERE])[-1]
    return {"type": _kind(exc), "place": place, "trace": trace}


def signature(fault: dict[str, Any]) -> str:
    return hashlib.sha256("\n".join([fault["type"], fault["place"], *fault["trace"]]).encode()).hexdigest()[:12]


def clean(fault: dict[str, Any]) -> dict[str, Any]:
    """Checked again on the way out, so a line somebody wrote into the file by hand says nothing."""
    kind, place = str(fault.get("type")), str(fault.get("place"))
    logged = kind == LOGGED
    steps = [str(s) for s in fault.get("trace") or []][: MAX_FRAMES * MAX_CAUSES]
    route = str(fault.get("route") or "")
    return {
        **fault,
        "type": kind if logged or _TYPE.fullmatch(kind) else UNKNOWN,
        "place": place if _PLACE.fullmatch(place) else ELSEWHERE,
        "trace": [s for s in map(_step, steps) if s],
        "route": route if _ROUTE.fullmatch(route) else "",
    }


def _step(step: str) -> str:
    if _PLACE.fullmatch(step) or step == "(more steps left out)":
        return step
    if step.startswith("caused by "):
        kind = step[len("caused by "):]
        return step if _TYPE.fullmatch(kind) else f"caused by {UNKNOWN}"
    return ELSEWHERE


# -- where faults are caught --------------------------------------------------

LOGGED = "an error written to the log"
_store: CareStore | None = None
_busy = threading.local()


@contextlib.contextmanager
def _once() -> Iterator[bool]:
    """False while this thread is already writing a fault, so writing one cannot cause the next."""
    if getattr(_busy, "on", False):
        yield False
        return
    _busy.on = True
    try:
        yield True
    finally:
        _busy.on = False


def note(exc: BaseException, route: BaseRoute | None = None) -> None:
    """Keep one error. Never raises, and counts the same error once however often it is passed on.

    ``route`` is the route itself, not a text: its pattern, such as /crew/company/{kind}, is ours,
    and the address that was asked for can never be given by mistake.
    """
    store = _store
    with _once() as first:
        if store is None or not first or isinstance(exc, (KeyboardInterrupt, SystemExit)):
            return
        if getattr(exc, "_netie_noted", False):
            return
        with contextlib.suppress(Exception):
            exc._netie_noted = True  # type: ignore[attr-defined]
        with contextlib.suppress(Exception):
            pattern = str(getattr(route, "path", "")) if isinstance(route, BaseRoute) else ""
            store.add_fault({**describe(exc), "route": pattern})


class LogFaults(logging.Handler):
    """Takes the place of an error in the log. The words that were logged are not read."""

    def emit(self, record: logging.LogRecord) -> None:
        exc = record.exc_info[1] if record.exc_info else None
        if exc is not None:
            note(exc)
            return
        store = _store
        with _once() as first:
            if store is None or not first or record.levelno < logging.ERROR:
                return
            with contextlib.suppress(Exception):
                place = _place(record.pathname, record.lineno, record.funcName)
                store.add_fault({"type": LOGGED, "place": place, "trace": [place], "route": ""})


class _Window(logging.Handler):
    """Warnings for the person who runs this: the window, the journal, ``docker logs``. Python writes them there by itself
    only while a logger has no handler at all, and Care's own handler is one. Says nothing where another handler does."""

    def emit(self, record: logging.LogRecord) -> None:
        logger: logging.Logger | None = logging.getLogger(record.name)
        while logger is not None:
            if any(not isinstance(h, (LogFaults, _Window, logging.NullHandler)) for h in logger.handlers):
                return
            logger = logger.parent if logger.propagate else None
        last = logging.lastResort
        if last is not None and record.levelno >= last.level:
            last.handle(record)


FULL = "The disk of the computer Netie runs on is full, so nothing was saved. Make room on that disk, then do it again."
#: Below this a change is not begun, so that nothing is ever written half.
ROOM = 2 * 1024 * 1024
#: Signing in or out, stopping a job and the vault need no room here, or next to none.
_NEED_NO_ROOM = ("/crew/signin/", "/crew/runs/", "/crew/vault")


def _free() -> float:
    """Bytes free on the disk that holds the company's work. Where that cannot be asked, there is room."""
    try:
        return shutil.disk_usage(_store.data_dir).free if _store is not None else float("inf")
    except OSError:
        return float("inf")


def disk_full(exc: BaseException | None) -> bool:
    """Whether this error, or one behind it, says that the disk is full."""
    for _ in range(8):
        if exc is None:
            return False
        if isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT}:
            return True
        if isinstance(exc, sqlite3.Error):
            code = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF
            # Without room for the small file beside a database, SQLite says it cannot be opened or read.
            if code == sqlite3.SQLITE_FULL or (code in {sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CANTOPEN} and _free() < 256 * 1024):
                return True
        exc = exc.__cause__ or exc.__context__
    return False


class FaultCatcher:
    """Around the application: an error that no route handled. It is passed on as it was, but for a full disk.

    A full disk is said in one sentence, whatever was asked, and a change is refused before it begins.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._too_little(scope):
            await self._say_full(scope, receive, send)
            return
        begun = False

        async def out(message: Message) -> None:
            nonlocal begun
            begun = True
            await send(message)

        try:
            await self.app(scope, receive, out)
        except Exception as exc:
            note(exc, scope.get("route"))
            if scope["type"] == "http" and not begun and disk_full(exc):
                await self._say_full(scope, receive, send)
                return
            raise

    @staticmethod
    def _too_little(scope: Scope) -> bool:
        if scope["method"] not in {"POST", "PUT", "PATCH"} or not scope["path"].startswith("/crew/") or scope["path"].startswith(_NEED_NO_ROOM):
            return False
        size = next((v for k, v in scope["headers"] if k == b"content-length"), b"0")
        return _free() < ROOM + (2 * int(size) if size.isdigit() else 0)

    @staticmethod
    async def _say_full(scope: Scope, receive: Receive, send: Send) -> None:
        from starlette.responses import JSONResponse

        await JSONResponse({"detail": FULL}, status_code=507)(scope, receive, send)


_LOGS = ("CortexOS", "uvicorn.error", "asyncio")
_first_hook = threading.excepthook


def _thread_died(args: Any) -> None:
    if args.exc_value is not None:
        note(args.exc_value)
    _first_hook(args)


def install(store: CareStore) -> None:
    """Start keeping faults in this store. Calling it again only changes the store."""
    global _store
    _store = store
    for name in _LOGS:
        logger = logging.getLogger(name)
        if not any(isinstance(h, LogFaults) for h in logger.handlers):
            logger.addHandler(LogFaults(level=logging.WARNING))
        if not any(isinstance(h, _Window) for h in logger.handlers):
            logger.addHandler(_Window(level=logging.WARNING))
    threading.excepthook = _thread_died
