"""The small program on your laptop that lets Netie's helpers use it while you watch.

It calls out to your Netie over https and asks "is there anything to do?". It opens no port, needs no administrator
rights and nothing but Python itself. Everything it keeps is in one folder of yours (``home()``).

What it holds to, whatever Netie sends:

- Helpers see and use only the programs you ticked HERE. The page can take a tick away, it can never add one.
- Pause and Stop work without the network. Esc stops the steps. Nothing happens while the screen is locked.
- A list of steps runs once, only when Netie says that a person pressed yes to exactly these steps less than two minutes
  ago, and only if the words on the card are the words this program makes from the steps itself.
- While something happens you see it, in the note of this program. When no note can be shown, nothing is done.
- It never loads a new version of itself, never sends a picture of the screen and never sends a file.

The looking and the pressing is done by Netie Pointer (which asks its own gate first), or by the hands host that lies
beside this file. Their refusals (passwords, banks, Windows security, command windows) stay as they are.

    python laptop_link.py                 pair, or go on
    python laptop_link.py pause | go | stop | status | selftest | unpair
    python laptop_link.py allow excel     let helpers see a program;  forbid excel  takes it back
    python laptop_link.py ask on          ask here too before every list of steps
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import platform
import queue
import random
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

VERSION = 1
SERVER = ""  # the page fills this in when you download the program

VALID_S = 120.0  # how long a yes counts, from the press to the first step
LEAD_S = 2.0  # the steps are shown this long before the first one runs
HERE_S = 60.0  # how long a question on the laptop waits
POLL_WAIT_S = 40.0  # Netie holds a question open for 25 seconds
NAP_MOST_S = 60.0
FACE_S = 3.0  # no note drawn for this long: nothing is done
JOBS_AN_HOUR = 20
LOOKS_AN_HOUR = 300
REPLY_MAX = 1_000_000
TEXT_MAX = 4000
STEPS_MAX = 12
POINTER = "http://127.0.0.1:18010"

#: What a person ticks: the word, how it is called, and the processes its windows belong to.
PROGRAMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "excel": ("Excel", ("excel",)),
    "word": ("Word", ("winword",)),
    "powerpoint": ("PowerPoint", ("powerpnt",)),
    "outlook": ("Outlook", ("outlook", "olk")),
    "edge": ("Edge", ("msedge",)),
    "chrome": ("Chrome", ("chrome",)),
    "firefox": ("Firefox", ("firefox",)),
    "explorer": ("File Explorer", ("explorer",)),
    "notepad": ("Notepad", ("notepad",)),
    "calculator": ("Calculator", ("calculatorapp", "calculator", "win32calc")),
    "paint": ("Paint", ("mspaint",)),
}
BROWSERS = frozenset({"edge", "chrome", "firefox"})
SIGNED_IN = "Every page you are signed in to there is open to them too."
#: Never, also when somebody ticks it: what guards the computer, runs commands, controls it, or is us.
NEVER = frozenset(
    """consent credentialuibroker logonui lockapp sechealthui securityhealthui securityhealthsystray securityhealthhost regedit secpol gpedit
    certmgr mmc taskmgr msiexec 1password keepass keepassxc bitwarden dashlane lastpass nordpass roboform protonpass enpass
    keeperpasswordmanager authy winauth claude pointer netie-pointer netiepointer electron python pythonw py pyw windowsterminal wt cmd
    powershell powershell_ise pwsh conhost openconsole wezterm-gui alacritty mintty putty bash wsl ubuntu wscript cscript mshta mstsc
    anydesk teamviewer rustdesk""".split()
)
_PROGRAM = re.compile(r"[a-z0-9][a-z0-9 ._+-]{0,39}")
_CODE = re.compile(r"[A-HJ-NP-Z2-9]{9}")


class Refused(RuntimeError):
    """Something this laptop does not do, in words for the person and the helper."""


class Away(RuntimeError):
    """Netie did not answer, or somebody else did."""


class Unknown(RuntimeError):
    """Netie answered that it does not know this laptop."""


# -- words that both sides work out -------------------------------------------


def canon(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def fingerprint(args: dict[str, Any]) -> str:
    """One hash over all that a yes is for: the steps, their words, the window and the look."""
    return hashlib.sha256(b"netie laptop job\n" + canon(args)).hexdigest()


def seal(key: str, body: str) -> str:
    return hmac.new(key.encode("utf-8"), b"netie laptop answer\n" + body.encode("utf-8"), hashlib.sha256).hexdigest()


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def goodbye(key: str) -> str:
    """A word that can do one thing only: take this laptop off the list."""
    return hmac.new(key.encode("utf-8"), b"netie laptop goodbye", hashlib.sha256).hexdigest()


def tidy_code(text: str) -> str:
    return re.sub(r"[\s-]", "", str(text)).upper()


def program(word: str) -> str:
    """The word for a program as it is kept, or a refusal. ``Excel``, ``excel.exe`` and ``EXCEL`` are one."""
    name = re.sub(r"\.exe$", "", " ".join(str(word).lower().split()))
    for key, (label, procs) in PROGRAMS.items():
        if name in (key, label.lower(), *procs):
            return key
    if name in NEVER:
        raise Refused(f"{name} is never open to helpers")
    if not _PROGRAM.fullmatch(name):
        raise Refused("that is not the name of a program")
    return name


def label(word: str) -> str:
    return PROGRAMS[word][0] if word in PROGRAMS else word


APPS = {"notepad": "Notepad", "calculator": "Calculator", "paint": "Paint", "excel": "Excel", "word": "Word", "powerpoint": "PowerPoint", "explorer": "File Explorer"}
_ROLES = {"edit": "box", "check": "tick box", "radio": "choice", "combo": "list", "menu": "menu item", "item": "list item", "tree": "list item", "document": "page", "spinner": "number box"}
_FIELDS = frozenset({"ref", "window", "app", "act", "text", "name", "role"})
_ACTS = {"press": "Press", "type": "Replace what is in", "add": "Add to the end of", "check": "Tick", "uncheck": "Untick", "select": "Select", "open": "Open", "close": "Close", "scroll": "Scroll", "key": "Press a key in"}
_WITH_TEXT = frozenset({"type", "add", "scroll", "key"})
_SCROLL = {"up": "Scroll up in", "down": "Scroll down in", "show": "Bring into view:"}


def _quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _hidden(text: str) -> bool:
    return any(unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp", "Co", "Cs"} and c not in "\n\t" for c in text)


def in_words(step: Any) -> str:
    """One step as a person reads it. Written here again on purpose: the note shows what this side makes of a step."""
    if not isinstance(step, dict) or not set(step) <= _FIELDS or not all(isinstance(v, str) and len(v) <= TEXT_MAX and not _hidden(v) for v in step.values()):
        raise Refused("a step holds something that cannot be shown")
    act, text = step.get("act"), step.get("text")
    if sum(k in step for k in ("ref", "window", "app")) != 1:
        raise Refused("a step must name one thing")
    if "app" in step:
        if act != "start" or step["app"] not in APPS:
            raise Refused("that program cannot be started")
        return f"Open {APPS[step['app']]}" + (f" and type {_quote(text)}" if text else "")
    if "window" in step:
        if act == "front" and text is None:
            return "Bring this window to the front"
        if act == "key" and text:
            return f"Press the {_quote(text)} key in this window"
        raise Refused("that cannot be done to a window")
    name, role = step.get("name"), step.get("role")
    if act not in _ACTS or (act in _WITH_TEXT) != (text is not None) or not role or (not name and role not in {"edit", "document", "combo", "spinner"}):
        raise Refused("that is not a step for a control")
    kind = _ROLES.get(role, role)
    thing = f"the {kind} {_quote(name)}" if name else f"the {kind} that has no name"
    if act == "type":
        return f"{_ACTS[act]} {thing} with {_quote(text or '')}" if text else f"Empty {thing}"
    if act == "add":
        return f"{_ACTS[act]} {thing}: {_quote(text or '')}"
    if act == "scroll":
        if text not in _SCROLL:
            raise Refused("scroll needs up, down or show")
        return f"{_SCROLL[text]} {thing}"
    if act == "key":
        return f"Press the {_quote(text or '')} key in {thing}"
    return f"{_ACTS[act]} {thing}"


def in_window(where: Any) -> str:
    if not isinstance(where, dict) or set(where) != {"window", "title", "proc"} or not all(isinstance(v, str) and v and not _hidden(v) for v in where.values()):
        raise Refused("the steps do not name their window")
    return f"In {where['title']} ({where['proc']}):"


# -- what the hands say, cut down to what was ticked --------------------------

_TITLE = r'"(?:[^"\\]|\\.)*"'
_WINDOW = re.compile(rf"^(w[0-9]{{1,9}}) ({_TITLE}) (.*?)( \[front\])?$")
_HEAD = re.compile(rf"^look ([a-z0-9]{{1,12}}\.[0-9]{{1,9}}) (w[0-9]{{1,9}}) ({_TITLE}) (.*?)(?: \(changes only\))?$")
_BOX = re.compile(rf"^(?:[+~] )?r[0-9]+ (?:edit|combo|document) ({_TITLE})(.*)$")
_MENTION = re.compile(rf"\bw[0-9]{{1,9}} {_TITLE} [A-Za-z0-9_.+-]+")
_NAMED = re.compile(r"(?:netie(?: crew)?|cortex crew)(?:\s+\D{1,14}\s\d+\s.*)?")


def _flat(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf").lower()


def _said(quoted: str) -> str:
    return str(json.loads(quoted, strict=False))


def our_address(text: str, host: str) -> bool:
    flat = _flat(text)
    if re.search(r"(?:^|[\s\"'(/@])(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/app(?:$|[#?/\s\"')])", flat):
        return True
    return bool(host) and re.search(rf"(?<![\w.-]){re.escape(host.lower())}(?![\w.-]*\w)", flat) is not None


def ours(text: str, host: str) -> bool:
    """Netie's own window, by its title or by its address. A helper that could press there could say yes to itself."""
    parts = re.split(r"\s+[-|\u2010-\u2015\u00b7]\s+|[\r\n]", _flat(text))
    return any(_NAMED.fullmatch(re.sub(r"^\(\d+\+?\)\s*", "", p).strip(" *\u25cf")) for p in parts) or our_address(text, host)


# -- the folder ---------------------------------------------------------------


def home() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "Netie" / "laptop"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "netie-laptop"


def make_home(folder: Path) -> None:
    """A folder that only this user can read. No administrator is needed for that."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        folder.chmod(0o700)
        return
    who = "\\".join(p for p in (os.environ.get("USERDOMAIN"), os.environ.get("USERNAME")) if p)
    tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "icacls.exe"
    with contextlib.suppress(OSError, subprocess.SubprocessError):  # Windows keeps other users out of this place already
        quiet: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 20, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        if who and subprocess.run([str(tool), str(folder), "/grant:r", f"{who}:(OI)(CI)F"], check=False, **quiet).returncode == 0:
            subprocess.run([str(tool), str(folder), "/inheritance:r"], check=False, **quiet)


def keep(path: Path, what: dict[str, Any]) -> None:
    """Written beside it first and then put in its place, so a power cut leaves the old one or the new one."""
    new = path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(what, out, indent=1)
        for turn in range(20):
            try:
                os.replace(new, path)
                return
            except PermissionError:  # Windows: somebody is reading it just now
                if turn == 19:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            new.unlink()


def read(path: Path) -> dict[str, Any]:
    for _ in range(5):
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            return got if isinstance(got, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


class Rules:
    """What this laptop allows. It lives in a file here, so a word on the command line counts at once and without a network."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "rules.json"
        self._lock = threading.RLock()
        self._mark: Any = None
        self.programs: list[str] = []
        self.paused = self.ask_here = False
        self.stopped_at = 0.0
        self.fresh()

    def fresh(self) -> bool:
        """Read it again when it changed. A file that cannot be read means paused, never open."""
        with self._lock:
            try:
                seen = self.path.stat()
                mark: Any = (seen.st_mtime_ns, seen.st_size, seen.st_ino)
            except FileNotFoundError:
                mark = "none"
            except OSError:
                mark = "bad"
            if mark == self._mark:
                return False
            got = read(self.path)
            if mark != "none" and not got:
                self.paused = True
                return True
            self._mark = mark
            names = got.get("programs")
            self.programs = []
            for name in names if isinstance(names, list) else []:
                with contextlib.suppress(Refused):
                    self.programs.append(program(name if isinstance(name, str) else ""))
            self.paused, self.ask_here = got.get("paused") is True, got.get("ask_here") is True
            at = got.get("stopped_at")
            self.stopped_at = float(at) if isinstance(at, int | float) else 0.0
            return True

    def set(self, **change: Any) -> None:
        with self._lock:
            self.fresh()
            for name, value in change.items():
                setattr(self, name, value)
            keep(self.path, {"programs": sorted(set(self.programs)), "paused": self.paused, "ask_here": self.ask_here, "stopped_at": self.stopped_at})
            self._mark = None
            self.fresh()

    def allow(self, word: str) -> str:
        name = program(word)
        self.set(programs=[*self.programs, name])
        return name

    def forbid(self, word: str) -> str:
        name = program(word)
        self.set(programs=[p for p in self.programs if p != name])
        return name

    def open(self, proc: str) -> bool:
        """Whether a window of this process is ticked."""
        name = proc.lower()
        return bool(name) and name not in NEVER and any(name == p or name in PROGRAMS.get(p, ("", ()))[1] for p in self.programs)


# -- this computer ------------------------------------------------------------


class Desk:
    """The three things asked of Windows itself. Elsewhere there are no hands, so there is nothing to ask."""

    def __init__(self) -> None:
        self._user: Any = None
        if os.name == "nt":
            import ctypes

            self._ct = ctypes
            self._user = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
            self._user.OpenInputDesktop.restype = ctypes.c_void_p
            self._user.OpenInputDesktop.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            self._user.CloseDesktop.argtypes = [ctypes.c_void_p]
            self._user.GetUserObjectInformationW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
            self._user.GetAsyncKeyState.restype = ctypes.c_short

    def locked(self) -> bool:
        """The lock screen and the screen for permissions are another desktop. When it cannot be told, it counts as locked."""
        if self._user is None:
            return False
        desk = self._user.OpenInputDesktop(0, 0, 1)
        if not desk:
            return True
        try:
            name, need = self._ct.create_unicode_buffer(256), self._ct.c_uint32()
            good = self._user.GetUserObjectInformationW(desk, 2, name, 512, self._ct.byref(need))
            return not good or name.value.lower() != "default"
        finally:
            self._user.CloseDesktop(desk)

    def esc(self) -> bool:
        return self._user is not None and bool(self._user.GetAsyncKeyState(0x1B) & 0x8001)

    def press_esc(self) -> None:
        """Pointer listens to Esc while it works, and to nothing else that this program could say."""
        if self._user is not None:
            self._user.keybd_event(0x1B, 0, 0, 0)
            self._user.keybd_event(0x1B, 0, 2, 0)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


class PointerHands:
    """Netie Pointer on this laptop. It asks its own gate (Cortex) before every list of steps, and it stops on Esc."""

    kind = "pointer"

    def __init__(self, desk: Desk, url: str = POINTER) -> None:
        self.desk, self.url = desk, url
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def _call(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
        ask = urllib.request.Request(self.url + "/mcp", data=body, headers={"content-type": "application/json"})
        try:
            with self._open.open(ask, timeout=timeout) as answer:
                got = json.loads(answer.read(REPLY_MAX))
        except (OSError, ValueError) as exc:
            raise Refused("Pointer on this laptop did not answer") from exc
        error = got.get("error") if isinstance(got, dict) else {"message": "an answer that is not one"}
        if error:
            raise Refused(f"Pointer refused: {str(error.get('message') if isinstance(error, dict) else error)[:300]}")
        result = got.get("result")
        return result if isinstance(result, dict) else {}

    def here(self) -> bool:
        try:
            self._call("lanes.list", {}, 2)
            return True
        except Refused:
            return False

    def windows(self) -> dict[str, Any]:
        return self.see({})

    def see(self, ask: dict[str, Any]) -> dict[str, Any]:
        got = self._call("computer.observe", {"hands": ask}, 20)
        hands = got.get("hands")
        return hands if got.get("ok") is True and isinstance(hands, dict) else {"ok": False, "error": got.get("reason") or "the look failed"}

    def do(self, ask: dict[str, Any]) -> dict[str, Any]:
        got = self._call("computer.act", {"hands": ask, "approved": True}, 80)
        hands = got.get("hands")
        if got.get("ran") is True and isinstance(hands, dict):
            return hands
        return {"ok": False, "ran": False, "error": got.get("reason") or "nothing was done"}

    def stop(self) -> None:
        self.desk.press_esc()

    def close(self) -> None:
        return


class HostHands:
    """The hands host itself: one process, JSON lines on its stdin and stdout, no port. Nothing is ever sent to it twice."""

    kind = "host"
    LIMIT = {"hello": 30.0, "windows": 8.0, "see": 13.0, "do": 48.0, "stop": 5.0}  # a little over the host's own

    def __init__(self, command: list[str], refuse: list[str]) -> None:
        self.command, self.refuse = command, refuse
        self._proc: Any = None
        self._wait: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._n = 0
        self._turn, self._pipe = threading.Lock(), threading.Lock()
        self._starts: deque[float] = deque(maxlen=5)

    def here(self) -> bool:
        return True

    def _start(self) -> None:
        if len(self._starts) == 5 and time.monotonic() - self._starts[0] < 60:
            raise Refused("the hands host keeps stopping; wait a minute")
        self._starts.append(time.monotonic())
        try:
            proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise Refused(f"the hands host could not start: {exc.strerror or type(exc).__name__}") from exc
        self._proc = proc
        threading.Thread(target=self._listen, args=(proc,), daemon=True).start()
        hello = self._send("hello", {"refuse": self.refuse} if self.refuse else {})
        if hello.get("ok") is not True:
            self._drop(proc, str(hello.get("error") or "the hands host could not start"))
            raise Refused(str(hello.get("error") or "the hands host could not start")[:300])

    def _listen(self, proc: Any) -> None:
        for raw in iter(lambda: proc.stdout.readline(REPLY_MAX), b""):
            try:
                got = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if not isinstance(got, dict):
                continue
            if got.get("fatal"):
                return self._drop(proc, str(got.get("error") or "the hands host could not start"))
            box = self._wait.pop(got.get("id"), None)  # type: ignore[arg-type]
            if box:
                box.put(got)
            if got.get("timeout"):
                return self._drop(proc, "the hands host ran out of time; look again")
        return self._drop(proc, "the hands host stopped; look again before doing anything")

    def _drop(self, proc: Any, why: str) -> None:
        if self._proc is not proc:
            return
        self._proc = None
        for number in list(self._wait):
            box = self._wait.pop(number, None)
            if box:
                box.put({"ok": False, "error": why})
        with contextlib.suppress(OSError):
            proc.kill()

    def _send(self, cmd: str, fields: dict[str, Any]) -> dict[str, Any]:
        proc = self._proc
        if proc is None:
            return {"ok": False, "error": "the hands host stopped; look again"}
        box: queue.Queue[dict[str, Any]] = queue.Queue(1)
        with self._pipe:
            self._n += 1
            number = self._n
            self._wait[number] = box
            try:
                proc.stdin.write(json.dumps({**fields, "id": number, "cmd": cmd}).encode("ascii") + b"\n")
                proc.stdin.flush()
            except (OSError, ValueError):
                self._wait.pop(number, None)
                self._drop(proc, "the hands host stopped; look again")
                return {"ok": False, "error": "the hands host stopped; look again before doing anything"}
        try:
            return box.get(timeout=self.LIMIT[cmd])
        except queue.Empty:
            self._wait.pop(number, None)
            self._drop(proc, "the hands host stopped answering; look again")
            return {"ok": False, "error": "no answer in time; the step may have happened, so look again" if cmd == "do" else "no answer in time"}

    def _call(self, cmd: str, fields: dict[str, Any]) -> dict[str, Any]:
        with self._turn:
            if self._proc is None:
                self._start()
            return self._send(cmd, fields)

    def windows(self) -> dict[str, Any]:
        return self._call("windows", {})

    def see(self, ask: dict[str, Any]) -> dict[str, Any]:
        return self._call("see", ask)

    def do(self, ask: dict[str, Any]) -> dict[str, Any]:
        return self._call("do", ask)

    def stop(self) -> None:
        if self._proc is not None:
            self._send("stop", {})  # it does not wait for its turn

    def close(self) -> None:
        proc = self._proc
        if proc is not None:
            self._drop(proc, "the hands are put away")


def host_command(folder: Path) -> list[str] | None:
    """The hands host that lies beside this program, on Windows."""
    if os.name != "nt":
        return None
    for place in (os.environ.get("NETIE_HANDS_DIR"), folder / "hands"):
        script = Path(place) / "host.ps1" if place else None
        if script and script.is_file():
            shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            return [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-InputFormat", "None", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    return None


def find_hands(desk: Desk, folder: Path, refuse: list[str]) -> Any:
    """Pointer where it runs, so that its own gate stays in the way. Else the host beside us. Else nothing."""
    pointer = PointerHands(desk)
    if pointer.here():
        return pointer
    command = host_command(folder)
    return HostHands(command, refuse) if command else None


# -- the link -----------------------------------------------------------------


class Moment:
    """How long ago something was, by the clock that goes back least. A laptop that slept knows that it slept."""

    def __init__(self) -> None:
        self.steady, self.wall = time.monotonic(), time.time()

    def ago(self) -> float:
        return max(time.monotonic() - self.steady, time.time() - self.wall, 0.0)


class Question:
    """Something only the person at this laptop can answer. No answer is a no."""

    def __init__(self, text: str, lines: list[str], then: Callable[[bool], None] | None = None) -> None:
        self.text, self.lines, self.then = text, lines, then
        self.asked, self.done, self.yes = Moment(), threading.Event(), False

    def answer(self, yes: bool) -> None:
        if not self.done.is_set():
            self.yes = yes and self.asked.ago() < HERE_S
            self.done.set()
            if self.then:
                self.then(self.yes)


def good_server(address: str) -> str:
    """https only. A plain http address is taken for this very computer and nothing else."""
    parts = urlsplit(address.strip().rstrip("/"))
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.path or parts.query or parts.fragment or not re.fullmatch(r"[A-Za-z0-9.\[\]:-]+", parts.netloc):
        raise Refused("That is not the address of a Netie. It looks like https://netie.example")
    if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise Refused("This address starts with http://, so anybody on the way could read along. Use the https:// address of your Netie.")
    return f"{parts.scheme}://{parts.netloc}".lower()


class Link:
    def __init__(self, folder: Path, server: str = "", *, desk: Desk | None = None, hands: Callable[[], Any] | None = None) -> None:
        make_home(folder)
        self.folder = folder
        self.rules = Rules(folder)
        self.desk = desk or Desk()
        self.run_id = secrets.token_hex(8)
        self.running = False
        self.over = threading.Event()  # the program ends
        self.halt = threading.Event()  # the steps end
        self.wake = threading.Event()  # there is a key now
        self.halted_by = ""
        self.off = False  # switched off on the page
        self.back = False  # Netie answers
        self.trouble = ""
        self.faced = 0.0  # when the note was last drawn
        self.job: dict[str, Any] | None = None
        self.said: list[str] = []  # what the note shows while a job is there
        self.drawn: list[str] = []  # and what of it was really drawn
        self.last = ""
        self.question: Question | None = None
        self.looks: dict[str, dict[str, str]] = {}
        self.outbox: deque[dict[str, Any]] = deque(maxlen=50)
        self.used: deque[str] = deque(maxlen=500)
        self.many: dict[str, deque[float]] = {"do": deque(maxlen=JOBS_AN_HOUR), "see": deque(maxlen=LOOKS_AN_HOUR)}
        self.todo: queue.Queue[tuple[dict[str, Any], Moment]] = queue.Queue(1)
        self._lock = threading.RLock()
        self._hands: Any = None
        self._hands_lock = threading.Lock()
        self.answers: dict[str, bool] = {}  # what the person here said to the page's questions, until Netie has heard it
        self._noted = ""
        self._told: Any = None
        self._find = hands or (lambda: find_hands(self.desk, self.folder, [self.host] if len(self.host) >= 3 else []))
        self._stopped_at = self.rules.stopped_at
        self.server = ""
        self.host = ""
        self.key: dict[str, Any] = {}
        self.load()
        if not self.key and server:
            self._at(server)

    def _at(self, server: str) -> None:
        self.server = good_server(server)
        parts = urlsplit(self.server)
        self.host = parts.netloc if parts.port not in {None, 80, 443} else str(parts.hostname)
        handlers: list[Any] = [_NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context())]
        if parts.scheme == "http":
            handlers.append(urllib.request.ProxyHandler({}))
        self._open = urllib.request.build_opener(*handlers)

    # -- the key

    @property
    def key_path(self) -> Path:
        return self.folder / "key.json"

    def load(self) -> None:
        got = read(self.key_path)
        if all(isinstance(got.get(k), str) and got[k] for k in ("server", "laptop", "key")):
            self._at(got["server"])
            self.key = got

    def pair(self, code: str) -> str:
        """Trade the short code for a key of our own. The key is made here and written down before it is sent."""
        code = tidy_code(code)
        if not _CODE.fullmatch(code):
            raise Refused("A code has 9 letters and numbers, such as K7Q-M2X-R4T.")
        if not self.server:
            raise Refused("Download Connect-Netie from the page of your Netie. It knows the address.")
        half = self.folder / "pairing.json"
        was = read(half)
        mine = was if was.get("code") == digest(code) and was.get("server") == self.server and isinstance(was.get("key"), str) else {"code": digest(code), "server": self.server, "key": secrets.token_urlsafe(32)}
        keep(half, mine)
        key = str(mine["key"])
        got = self._post("pair", {"code": code, "key": key, "bye": goodbye(key), "name": platform.node()[:60] or "Laptop", "os": f"{platform.system()} {platform.release()}"[:60], "v": VERSION}, key, "", 20)
        if not isinstance(got.get("laptop"), str):
            raise Refused(str(got.get("why") or "That did not work. Make a new code and try again.")[:300])
        keep(self.key_path, {"server": self.server, "laptop": got["laptop"], "key": key, "for": str(got.get("for") or "")[:120]})
        with contextlib.suppress(OSError):
            half.unlink()
        self.load()
        self.wake.set()
        self.note(f"Paired with {self.server}")
        return str(got.get("for") or "")

    def forget(self, why: str, *, tell: bool = False) -> None:
        """Un-pair. The key goes first, so that nothing works from here on whether Netie hears it or not."""
        self.stop(why)
        key, self.key = self.key, {}
        with contextlib.suppress(OSError):
            self.key_path.unlink()
        self.looks.clear()
        self.outbox.clear()
        start_with_windows(False, self.folder)
        self.note(why)
        if tell and key:
            keep(self.folder / "goodbye.json", {"server": key["server"], "laptop": key["laptop"], "bye": goodbye(key["key"])})
            if self.running:  # the note must not stand still while the network is slow
                threading.Thread(target=self.say_goodbye, daemon=True).start()
            else:
                self.say_goodbye()

    def say_goodbye(self) -> bool:
        """Tell Netie, now or when it can be reached again. What is kept for it can un-pair and nothing else."""
        path = self.folder / "goodbye.json"
        got = read(path)
        if not got.get("bye"):
            return True
        try:
            self._at(str(got["server"]))
            self._post("bye", {"bye": got["bye"]}, str(got["bye"]), str(got["laptop"]), 15)
        except (Away, Refused):
            return False
        except Unknown:
            pass
        with contextlib.suppress(OSError):
            path.unlink()
        return True

    # -- talking to Netie

    def _post(self, what: str, body: dict[str, Any], key: str, laptop: str, timeout: float) -> dict[str, Any]:
        """One question. The answer counts only when it is sealed with our key and names this very question."""
        nonce = secrets.token_urlsafe(18)
        ask = urllib.request.Request(
            f"{self.server}/crew/laptop/link/{what}",
            data=json.dumps({**body, "nonce": nonce}).encode("ascii"),
            headers={"content-type": "application/json", "origin": self.server, "user-agent": f"netie-laptop/{VERSION}", "x-netie-laptop": laptop, "authorization": f"Bearer {key}"},
        )
        try:
            with self._open.open(ask, timeout=timeout) as answer:
                raw = answer.read(REPLY_MAX + 1)
        except urllib.error.HTTPError as exc:
            said = ""
            with contextlib.suppress(OSError, ValueError, AttributeError):
                said = str(json.loads(exc.read(20_000)).get("detail") or "")[:300]
            if exc.code == 401 and what != "pair":
                raise Unknown(said or "Netie does not know this laptop") from exc
            if what in {"pair", "done"} and exc.code in {400, 403, 409, 413, 422, 429} and said:
                raise Refused(said) from exc
            raise Away(f"Netie answered: {said or f'code {exc.code}'}") from exc
        except ssl.SSLError as exc:
            raise Away("the certificate of this address is not good, so nothing was sent") from exc
        except (OSError, ValueError) as exc:  # URLError is one of them
            reason = getattr(exc, "reason", None)
            if isinstance(reason, ssl.SSLError):
                raise Away("the certificate of this address is not good, so nothing was sent") from exc
            raise Away("Netie does not answer") from exc
        try:
            got = json.loads(raw)
            text = got["body"]
            if not hmac.compare_digest(seal(key, text), str(got["mac"])):
                raise ValueError
            inner = json.loads(text)
            if inner["nonce"] != nonce:
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Away("something else answered in the place of Netie") from exc
        return dict(inner)

    def ask(self, what: str, body: dict[str, Any], timeout: float = 15) -> dict[str, Any]:
        key = self.key
        if not key:
            raise Unknown("not paired")
        return self._post(what, body, key["key"], key["laptop"], timeout)

    # -- the two threads

    def start(self) -> None:
        self.running = True
        threading.Thread(target=self._listen, name="listen", daemon=True).start()
        threading.Thread(target=self._work, name="work", daemon=True).start()

    def report(self) -> dict[str, Any]:
        busy = self.job
        hands = self._hands if busy else self.hands(quiet=True)
        return {
            "v": VERSION, "run": self.run_id, "busy": busy["id"] if busy else "", "programs": list(self.rules.programs), "paused": self.rules.paused, "off": self.off,
            "ask_here": self.rules.ask_here, "locked": self.desk.locked(), "hands": hands.kind if hands else "", "faced": self.shown(), "asking": bool(self.question and not self.question.done.is_set()), "answers": dict(self.answers),
        }  # fmt: skip

    def _listen(self) -> None:
        nap = 1.0
        while not self.over.is_set():
            if not self.key:
                self.back = False
                self.say_goodbye()
                self.wake.wait(1)
                self.wake.clear()
                continue
            self.rules.fresh()
            key = self.key
            self._told = self._state()  # what this question says is told too: a change back must not look like no change
            began, report = Moment(), {**self.report(), "first": not self.back}  # the first question is answered at once
            try:
                got = self.ask("poll", report, POLL_WAIT_S)
            except Unknown as exc:
                if self.key is not key:
                    continue
                self.back, self.trouble = False, "Netie does not know this laptop any more. Un-pair here, then pair it again."
                self.note(str(exc), once=True)
                nap = self.nap(NAP_MOST_S)
                continue
            except Away as exc:
                self.back, self.trouble = False, f"No connection: {exc}. Trying again."
                nap = self.nap(nap)
                continue
            if self.key is not key:  # un-paired, or paired anew, while this question was open
                continue
            if not self.back:
                self.note("Connected")
            self.back, self.trouble, nap = True, "", 1.0
            for name in report["answers"]:
                self.answers.pop(name, None)
            try:
                self.take_in(got, began)
            except Exception as exc:  # noqa: BLE001 - a strange answer must not end the link
                self.trouble = f"An answer could not be read ({type(exc).__name__})."
                self.over.wait(1)
            self.flush()

    def nap(self, seconds: float) -> float:
        """Wait a little longer each time. A laptop that wakes up tries at once."""
        end, before = time.monotonic() + seconds * random.uniform(0.7, 1.2), time.time()
        while time.monotonic() < end and not self.over.wait(0.25) and self.key:
            now = time.time()
            if now - before > 5:
                return 1.0
            before = now
        return min(seconds * 2, NAP_MOST_S)

    def take_in(self, got: dict[str, Any], began: Moment) -> None:
        if got.get("gone") is True:
            self.forget("This laptop was un-paired on the page.")
            return
        if "off" in got:
            if got["off"] is True and not self.off:
                self.stop("It was switched off on the page.")
            self.off = got["off"] is True
        for name in got.get("drop") or []:
            with contextlib.suppress(Refused):
                self.rules.forbid(str(name))
                self.note(f"{label(program(str(name)))} was taken away on the page")
        if got.get("stop"):
            self.stop("Somebody pressed Stop on the page.")
        want = got.get("ask")
        if want and not (self.question and not self.question.done.is_set()):
            with contextlib.suppress(Refused):
                self.want(program(str(want)))
        job = got.get("job")
        if isinstance(job, dict) and self.job is None:
            self.job = {"id": str(job.get("id")), "kind": str(job.get("kind"))}
            self.todo.put((job, began))

    def want(self, name: str) -> None:
        """The page asked for one more program. Only a person here can say yes to that."""

        def then(yes: bool) -> None:
            if yes:
                self.rules.allow(name)
            self.note(f"{label(name)}: {'helpers may see it now' if yes else 'not allowed'}")
            self.answers[name] = yes

        self.question = Question(f"May helpers see and use {label(name)}?", ["This was asked on the page of Netie.", *([SIGNED_IN] if name in BROWSERS else []), "Every list of steps still needs its own yes."], then)

    def _work(self) -> None:
        while not self.over.is_set():
            try:
                job, began = self.todo.get(timeout=0.5)
            except queue.Empty:
                self.tell()
                continue
            try:
                out = self.handle(job, began)
            except Refused as exc:
                out = {"ok": False, "ran": False, "reason": str(exc)[:600]}
                self.last = f"Not done: {exc}"[:200]
            except (Away, Unknown):
                out = {"ok": False, "ran": False, "reason": "the connection broke before the first step, so nothing was done"}
            except Exception as exc:  # noqa: BLE001 - one bad job must not end the link
                out = {"ok": False, "ran": False, "reason": f"the program on the laptop stumbled ({type(exc).__name__})"}
            finally:
                self.said, self.job = [], None
            self.outbox.append({"job": str(job.get("id")), "out": out})
            self.flush()

    def _state(self) -> tuple[Any, ...]:
        return (list(self.rules.programs), self.rules.paused, self.rules.ask_here, dict(self.answers), self.desk.locked(), self.shown())

    def tell(self, *, always: bool = False) -> None:
        """What changed here since Netie last heard it, while a question is still open over there."""
        now = self._state()
        if not self.back or not self.key or (now == self._told and not always):
            return
        self._told = now
        with contextlib.suppress(Away, Unknown):
            self.ask("tell", self.report())

    def flush(self) -> None:
        """Results that could not be handed over wait here and go with the next connection."""
        while self.outbox:
            first = self.outbox[0]
            try:
                self.ask("done", first)
            except (Away, Unknown):
                return
            except Refused:  # it will not take this one, now or later
                pass
            with contextlib.suppress(ValueError, IndexError):
                self.outbox.remove(first)

    # -- the rules, held here

    def stop(self, why: str) -> None:
        with self._lock:
            if not self.halt.is_set():
                self.halted_by = why
            self.halt.set()
        asked = self.question
        if asked and asked.then is None:
            asked.answer(False)

    def shown(self) -> bool:
        return time.monotonic() - self.faced < FACE_S

    def why_not(self) -> str:
        """Why nothing may be seen or done this moment, or nothing."""
        self.rules.fresh()
        if self.rules.stopped_at != self._stopped_at:
            self._stopped_at = self.rules.stopped_at
            self.stop("Stop was pressed on the laptop.")
        if not self.key or not read(self.key_path):
            return "this laptop is not paired any more"
        if self.off:
            return "this laptop is switched off on the page"
        if self.rules.paused:
            return "the person at the laptop pressed Pause"
        if not self.shown():
            return "the laptop cannot show its note, so nothing is done there"
        if self.desk.locked():
            return "the screen of the laptop is locked"
        return ""

    def _ready(self, kind: str) -> None:
        why = self.why_not()
        if why:
            raise Refused(why)
        if not self.rules.programs:
            raise Refused("no program is ticked on the laptop yet, so there is nothing a helper may see")
        times = self.many[kind]
        now = time.monotonic()
        while times and now - times[0] > 3600:
            times.popleft()
        if len(times) == times.maxlen:
            raise Refused(f"this laptop does at most {times.maxlen} {'lists of steps' if kind == 'do' else 'looks'} in an hour")
        times.append(now)

    def hands(self, *, quiet: bool = False) -> Any:
        """Who looks and presses. Pointer may start or end while we run, so it is asked again each time."""
        with self._hands_lock:
            now = self._hands
            if now is None or not now.here() or (now.kind == "host" and PointerHands(self.desk).here()):
                if now is not None:
                    now.close()
                now = self._hands = self._find()
        if now is None and not quiet:
            raise Refused("there is nothing on this laptop that can look at a window. Netie Pointer has to run on it (Windows only)")
        return now

    def handle(self, job: dict[str, Any], began: Moment) -> dict[str, Any]:
        ident, kind, args = str(job.get("id") or ""), job.get("kind"), job.get("args")
        if not ident or ident in self.used:
            raise Refused("this was done before, and nothing is done twice")
        if not isinstance(args, dict) or kind not in {"see", "do"}:
            raise Refused("this laptop does not know that kind of job")
        self.used.append(ident)
        self.halt.clear()
        self._ready(str(kind))
        return self.see(args) if kind == "see" else self.do(job, args, began)

    # -- looking

    def _windows(self, hands: Any) -> tuple[list[tuple[str, str, str, bool]], int]:
        """The open windows of ticked programs, and how many more there are."""
        got = hands.windows()
        if got.get("ok") is not True:
            raise Refused(str(got.get("error") or "the look failed")[:300])
        mine, others = [], 0
        for line in str(got.get("text") or "").split("\n"):
            hit = _WINDOW.match(line)
            if not hit:
                continue
            title = _said(hit[2])
            if self.rules.open(hit[3]) and not ours(title, self.host):
                mine.append((hit[1], title, hit[3], bool(hit[4])))
            else:
                others += 1
        return mine, others

    def see(self, args: dict[str, Any]) -> dict[str, Any]:
        if not set(args) <= {"window", "find", "since"} or not all(isinstance(v, str) and len(v) <= 200 for v in args.values()):
            raise Refused("a look names a window, words to find, or an older look")
        hands = self.hands()
        mine, others = self._windows(hands)
        want = args.get("window", "").strip()
        if not want and not args.get("find") and not args.get("since"):
            lines = [f"{ref} {_quote(title)} {proc}{' [front]' if front else ''}" for ref, title, proc, front in mine[:40]]
            if others:
                lines.append(f"({others} more open that helpers may not see)")
            self.did(f"Looked at the list of windows ({len(mine)})")
            return {"ok": True, "hands": {"text": "\n".join(lines) or "(no window that helpers may see is open)"}}
        if re.fullmatch(r"w[0-9]{1,9}", want):
            hits = [w for w in mine if w[0] == want]
        elif want:
            hits = [w for w in mine if want.lower() in w[1].lower() or want.lower() in (w[2].lower(), label(self._program_of(w[2])).lower())]
        else:
            hits = [w for w in mine if w[3]]
        if len(hits) != 1:
            names = "; ".join(f"{w[0]} {_quote(w[1])} {w[2]}" for w in (hits or mine)[:6])
            raise Refused(("more than one window matches: " if hits else "no window that helpers may see matches that. Open now: ") + (names or "none"))
        ask = {"window": hits[0][0], **{k: args[k] for k in ("find", "since") if args.get(k)}}
        got = hands.see(ask)
        if got.get("ok") is not True:
            raise Refused(self.scrub(str(got.get("error") or "the look failed"))[:300])
        text = self.let_out(str(got.get("text") or ""))
        self.did(f"Looked at {hits[0][1]}"[:160])
        return {"ok": True, "hands": {"text": text}}

    def _program_of(self, proc: str) -> str:
        return next((k for k, (_n, procs) in PROGRAMS.items() if proc.lower() in procs), proc)

    def let_out(self, text: str) -> str:
        """A look as it may leave the laptop. It must be of a ticked program and not of Netie's own page, or none of it goes."""
        lines = text.split("\n")
        head = _HEAD.match(lines[0])
        if not head:
            raise Refused("the look could not be read, so it was not sent")
        title = _said(head[3])
        if not self.rules.open(head[4]) or ours(title, self.host):
            raise Refused("that window is not one that helpers may see")
        for line in lines[1:]:
            box = _BOX.match(line)
            if box and (ours(box[2], self.host) or our_address(box[1], self.host)):
                raise Refused("that is Netie's own page. Only the person works in it")
        self.looks[head[1]] = {"window": head[2], "title": title, "proc": head[4]}
        while len(self.looks) > 500:
            self.looks.pop(next(iter(self.looks)))
        return text[:20_000]

    def scrub(self, text: str) -> str:
        """The notes of the hands can name another window. Its title stays here."""

        def one(hit: Any) -> str:
            proc = hit[0].rsplit(" ", 1)[1]
            return hit[0] if self.rules.open(proc) and not ours(hit[0], self.host) else "another window"

        return _MENTION.sub(one, text)

    # -- doing

    def fit(self, job: dict[str, Any], args: dict[str, Any], began: Moment) -> tuple[str, list[str], dict[str, Any]]:
        """Everything that must hold before the first step, worked out here from the steps themselves."""
        if not hmac.compare_digest(str(job.get("hash")), fingerprint(args)):
            raise Refused("these are not the steps that were approved")
        self.timely(job, began)
        steps = args.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= STEPS_MAX:
            raise Refused(f"one approval is for 1 to {STEPS_MAX} steps")
        said = [in_words(s) for s in steps]
        if args.get("plain") != said:
            raise Refused("the words on the card were not these steps. If Netie was updated, download Connect-Netie again")
        for step in steps:
            if ours(step.get("name", ""), self.host) or our_address(step.get("text", ""), self.host):
                raise Refused("that is Netie's own page. Only the person works in it")
        if all("app" in s for s in steps):
            if set(args) != {"steps", "plain"}:
                raise Refused("the approval holds something that is not known here")
            closed = [APPS[s["app"]] for s in steps if not self.rules.open(PROGRAMS[s["app"]][1][0])]
            if closed:
                raise Refused(f"{closed[0]} is not ticked on the laptop")
            return "", said, {"steps": steps}
        if any("app" in s for s in steps) or set(args) != {"look", "in", "where", "steps", "plain"}:
            raise Refused("the approval holds something that is not known here")
        where, heading = args["in"], in_window(args["in"])
        if args["where"] != heading:
            raise Refused("the window on the card was not this window")
        if not self.rules.open(where["proc"]) or ours(where["title"], self.host):
            raise Refused(f"{where['proc'][:40]} is not ticked on the laptop")
        if self.looks.get(str(args["look"])) != where:
            raise Refused("that look is not one of this laptop, or it is too old; look again")
        if any("window" in s and s["window"] != where["window"] for s in steps):
            raise Refused("a step is for another window than the one on the card")
        return heading, said, {"look": args["look"], "in": where, "steps": steps}

    def timely(self, job: dict[str, Any], began: Moment) -> None:
        age = job.get("age")
        if isinstance(age, bool) or not isinstance(age, int | float) or not 0 <= age <= VALID_S or age + began.ago() > VALID_S:
            raise Refused("the yes is older than two minutes, so nothing was done")

    def do(self, job: dict[str, Any], args: dict[str, Any], began: Moment) -> dict[str, Any]:
        heading, said, request = self.fit(job, args, began)
        hands = self.hands()
        if hands.kind == "host" and job.get("gate") != "cortex":
            raise Refused("The safety check did not clear these steps, so nothing was done")
        self.desk.esc()  # an Esc from before does not count
        who = str(job.get("who") or "")[:80]
        self.said = [f"{str(job.get('helper') or 'A helper')[:60]}, with the yes of {who or 'the person'}", *([heading] if heading else []), *(f"{n}. {s}" for n, s in enumerate(said, 1))]
        if self.rules.ask_here:
            asked = self.question = Question("Do this on this laptop?", self.said)
            self.tell(always=True)
            while not asked.done.wait(0.1) and asked.asked.ago() < HERE_S and not self.halt.is_set():
                self._still()
            asked.answer(False)
            self.question = None
            if not asked.yes:
                raise Refused(self.halted_by if self.halt.is_set() else "the person at the laptop did not say yes")
        else:
            end = time.monotonic() + LEAD_S
            while time.monotonic() < end and not self.halt.wait(0.05):
                self._still()
            waited = Moment()
            while self.drawn != self.said and not self.halt.wait(0.02):
                if waited.ago() > FACE_S:
                    raise Refused("the laptop could not show these steps, so nothing was done")
        if self.halt.is_set():
            raise Refused(self.halted_by)
        self._still()
        got = self.ask("take", {"job": job["id"], "hash": job["hash"]})
        if got.get("go") is not True:
            raise Refused(str(got.get("why") or "Netie took it back")[:300])
        self.timely(job, began)
        end_watch = threading.Event()
        watch = threading.Thread(target=self._watch, args=(hands, end_watch), daemon=True)
        watch.start()
        try:
            if self.halt.is_set():
                raise Refused(self.halted_by)
            out = hands.do(request)
        finally:
            end_watch.set()
            watch.join(6)
        return self.result(out, heading, said)

    def _still(self) -> None:
        why = self.why_not()
        if why:
            raise Refused(why)
        if self.desk.esc():
            self.stop("Esc was pressed on the laptop.")

    def _watch(self, hands: Any, done: threading.Event) -> None:
        """While the steps run: Esc, Stop, Pause, the lock and the page end them before the next one."""
        self.desk.esc()  # what was pressed before does not count
        while not done.wait(0.04):
            if not self.halt.is_set():
                why = self.why_not()
                if why:
                    self.stop(why[0].upper() + why[1:] + ".")
                elif self.desk.esc():
                    self.stop("Esc was pressed on the laptop.")
            if self.halt.is_set():
                hands.stop()
                done.wait(1)

    def result(self, out: dict[str, Any], heading: str, said: list[str]) -> dict[str, Any]:
        steps = [{"ok": s.get("ok") is True, "note": self.scrub(str(s.get("note") or ""))[:300]} for s in out.get("steps") or [] if isinstance(s, dict)][:STEPS_MAX]
        text = str(out.get("text") or "")
        if text and not text.startswith("("):
            try:
                text = self.let_out(text)
            except Refused as exc:
                text = f"({exc})"
        good, ran = out.get("ok") is True, out.get("ran") is not False
        done = out.get("done")
        count = done if isinstance(done, int | float) else sum(s["ok"] for s in steps)
        reason = "" if good else self.scrub(str(out.get("stopped") or out.get("error") or "it stopped"))[:600]
        if self.halt.is_set() and not good:
            reason = f"{self.halted_by} {reason}".strip()
        self.did(f"{int(count)} of {len(said)} steps. {heading or said[0]}"[:200])
        return {"ok": good, "ran": ran, "reason": reason, "hands": {"text": self.scrub(text) if text.startswith("(") else text, "done": int(count), "of": len(said), "steps": steps}}

    # -- what was done, for the person here

    def did(self, what: str) -> None:
        self.last = f"{time.strftime('%H:%M')}  {what}"
        self.note(what)

    def note(self, what: str, *, once: bool = False) -> None:
        path = self.folder / "history.txt"
        if once and self._noted == what:
            return
        self._noted = what
        with contextlib.suppress(OSError):
            if path.is_file() and path.stat().st_size > 500_000:
                os.replace(path, path.with_suffix(".old.txt"))
            with open(path, "a", encoding="utf-8") as out:
                out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {' '.join(what.split())}\n")

    def showed(self, view: dict[str, Any]) -> None:
        """Called after a view was drawn, never before: only then may work begin."""
        self.faced, self.drawn = time.monotonic(), view["said"]

    def view(self) -> dict[str, Any]:
        """All that the note shows."""
        self.rules.fresh()
        if self.key and not self.key_path.exists():  # un-paired from the command line
            self.stop("Un-paired on the laptop.")
            self.key = {}
        asked = self.question
        if asked and (asked.done.is_set() or asked.asked.ago() >= HERE_S):
            asked.answer(False)
            asked = None
        said = list(self.said)
        if not self.key:
            head = "Not paired"
        elif said:
            head = "Stopping" if self.halt.is_set() else "Netie is working here"
        elif self.rules.paused:
            head = "Paused. Nobody sees or does anything here"
        elif not self.back:
            head = "No connection"
        elif self.off:
            head = "Switched off on the page"
        elif not self.rules.programs:
            head = "Connected. Tick what helpers may see"
        else:
            head = "On. Nothing is happening"
        return {
            "head": head, "said": said, "code": not self.key, "server": self.server, "for": str(self.key.get("for") or ""), "trouble": self.trouble if self.key else "", "paused": self.rules.paused,
            "programs": [label(p) for p in self.rules.programs], "ask_here": self.rules.ask_here, "last": self.last, "question": (asked.text, asked.lines) if asked else None,
        }  # fmt: skip

    def end(self) -> None:
        self.stop("The program on the laptop was closed.")
        self.over.set()
        if self._hands is not None:
            self._hands.close()


# -- the note, as text --------------------------------------------------------


class ConsoleFace:
    """For a Python without tkinter: the black window is the note. It takes the same words as the command line."""

    WORDS = "Type: stop, pause, go, allow excel, forbid excel, ask on, ask off, yes, no, unpair, quit"

    def __init__(self, link: Link) -> None:
        self.link = link
        with contextlib.suppress(AttributeError, ValueError):  # a letter that this window does not have must not end it
            sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]

    def say(self, text: str) -> None:
        with contextlib.suppress(ValueError):
            print(text, flush=True)

    def run(self) -> None:
        self.say("Netie on this laptop. Close this window to end it.")
        self.say(self.WORDS)
        threading.Thread(target=self._read, daemon=True).start()
        shown = ""
        while not self.link.over.wait(0.2):
            v = self.link.view()
            lines = [v["head"] + (f" (with {v['server']})" if v["server"] else "")]
            lines += [f"  {s}" for s in v["said"]]
            lines += ["  Type stop or press Esc to end it."] if v["said"] else []
            lines += ["  Type the code from the page and press Enter."] if v["code"] else []
            lines += [f"  Helpers may see: {', '.join(v['programs'])}"] if v["programs"] else []
            lines += [f"  {v['trouble']}"] if v["trouble"] else []
            lines += [f"  {v['last']}"] if v["last"] else []
            lines += [f"QUESTION: {v['question'][0]} Type yes or no.", *(f"  {s}" for s in v["question"][1])] if v["question"] else []
            now = "\n".join(lines)
            if now != shown:
                shown = now
                self.say(now)
            self.link.showed(v)

    def _read(self) -> None:
        for line in iter(sys.stdin.readline, ""):
            try:
                said = self.word(line)
            except (Refused, Away, Unknown, OSError) as exc:
                said = f"Not done: {exc}"
            if said:
                self.say(said)

    def word(self, line: str) -> str:
        first, _, rest = line.strip().partition(" ")
        first, link = first.lower(), self.link
        if not first:
            return ""
        if not link.key and first not in {"quit"}:
            who = link.pair(line)
            return f"Paired{' for ' + who if who else ''}. Now say what helpers may see, such as: allow excel"
        if first in {"yes", "no"}:
            asked = link.question
            if asked and not asked.done.is_set():
                asked.answer(first == "yes")
                return "Yes" if asked.yes else "No"
            return "There is no question."
        if first == "quit":
            link.end()
            return "Ended."
        return change(link, first, rest)


def change(link: Link, word: str, rest: str = "") -> str:
    """The words that both the black window and the command line know."""
    if word == "stop":
        link.stop("Stop was pressed on the laptop.")
        link.rules.set(stopped_at=time.time())
        return "Stopped."
    if word == "pause":
        link.rules.set(paused=True)
        link.stop("Pause was pressed on the laptop.")
        return "Paused. Nobody sees or does anything here until you say go."
    if word == "go":
        link.rules.set(paused=False)
        return "Going on."
    if word == "allow":
        return f"Helpers may see {label(link.rules.allow(rest))}."
    if word == "forbid":
        name = link.rules.forbid(rest)
        link.stop("A program was taken away on the laptop.")
        return f"Helpers may not see {label(name)} any more."
    if word == "ask":
        link.rules.set(ask_here=rest.strip().lower() == "on")
        return "This laptop asks here too, before every list of steps." if link.rules.ask_here else "This laptop does not ask here. The yes on the page is enough."
    if word == "unpair":
        link.forget("Un-paired on the laptop.", tell=True)
        return "Un-paired. The key is deleted."
    return f"That word is not known. {ConsoleFace.WORDS}"


# -- the note, as a small window ----------------------------------------------


class TkFace:
    """A small window that stays on top. Its title is one that the hands host refuses, so no helper can press in it."""

    TITLE = "Netie Crew on this laptop"
    WIDE = 340

    def __init__(self, link: Link) -> None:
        import tkinter

        self.tk, self.link = tkinter, link
        self.choosing = False
        self.shown: Any = None  # the last view that was really drawn
        self.wrong = ""
        if os.name == "nt":
            with contextlib.suppress(OSError, AttributeError):
                import ctypes

                ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
        self.root = tkinter.Tk()
        self.root.title(self.TITLE)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#f6f8f7", padx=14, pady=12)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.frame: Any = None

    def close(self) -> None:
        self.link.end()
        self.root.destroy()

    def run(self) -> None:
        self.tick()
        self.root.mainloop()

    def tick(self) -> None:
        if self.link.over.is_set():
            self.root.destroy()
            return
        view = {**self.link.view(), "choosing": self.choosing, "wrong": self.wrong}
        self.root.after(250, self.tick)
        if view != self.shown:
            loud = bool((view["said"] or view["question"]) and not (self.shown and (self.shown["said"] or self.shown["question"])))
            self.draw(view)
            self.shown = view
            if loud:
                self.root.deiconify()
                self.root.lift()
        self.link.showed(view)

    def text(self, into: Any, words: str, *, bold: bool = False, soft: bool = False) -> None:
        self.tk.Label(into, text=words, justify="left", anchor="w", wraplength=self.WIDE - 20, bg="#f6f8f7", fg="#545c5a" if soft else "#131716", font=("Segoe UI", 11 if bold else 9, "bold" if bold else "normal")).pack(fill="x", pady=(0, 4))

    def button(self, into: Any, words: str, run: Callable[[], Any], *, red: bool = False, main: bool = False) -> Any:
        made = self.tk.Button(into, text=words, command=run, relief="flat", bd=0, padx=12, pady=5, font=("Segoe UI", 9, "bold"), bg="#a02a2a" if red else "#0d6b5c" if main else "#dfe6e3", fg="#ffffff" if red or main else "#131716")
        made.pack(side="left", padx=(0, 6), pady=(4, 0))
        return made

    def act(self, run: Callable[[], Any]) -> Callable[[], None]:
        def pressed() -> None:
            try:
                run()
                self.wrong = ""
            except (Refused, Away, Unknown, OSError) as exc:
                self.wrong = str(exc)

        return pressed

    def draw(self, v: dict[str, Any]) -> None:
        tk, link = self.tk, self.link
        corner = None if self.frame is None else (self.root.winfo_x() + self.root.winfo_width(), self.root.winfo_y() + self.root.winfo_height())
        if self.frame is not None:
            self.frame.destroy()
        box = self.frame = tk.Frame(self.root, bg="#f6f8f7", width=self.WIDE)
        box.pack(fill="both")
        self.text(box, v["head"], bold=True)
        if v["question"]:
            self.text(box, v["question"][0], bold=True)
            for line in v["question"][1]:
                self.text(box, line, soft=True)
            asked, row = link.question, self.row(box)
            if asked:
                self.button(row, "Yes", lambda: asked.answer(True), main=True)
                self.button(row, "No", lambda: asked.answer(False))
        elif v["said"]:
            for line in v["said"]:
                self.text(box, line)
            self.button(self.row(box), "Stop", lambda: link.stop("Stop was pressed on the laptop."), red=True)
            self.text(box, "Esc stops it too.", soft=True)
        elif v["code"]:
            self.pairing(box, v)
        elif v["choosing"]:
            self.ticks(box)
        else:
            self.resting(box, v)
        if v["wrong"]:
            self.text(box, v["wrong"])
        self.root.update_idletasks()
        wide, high = max(self.root.winfo_reqwidth(), self.WIDE), self.root.winfo_reqheight()
        right, bottom = corner or (self.root.winfo_screenwidth() - 16, self.root.winfo_screenheight() - 88)
        self.root.geometry(f"{wide}x{high}+{max(right - wide, 0)}+{max(bottom - high, 0)}")

    def row(self, into: Any) -> Any:
        made = self.tk.Frame(into, bg="#f6f8f7")
        made.pack(fill="x")
        return made

    def pairing(self, box: Any, v: dict[str, Any]) -> None:
        self.text(box, f"This links your laptop with {v['server']}" if v["server"] else "Download Connect-Netie from the page of your Netie.")
        self.text(box, "Type the code from the page. Go on only if you opened that page yourself.", soft=True)
        field = self.tk.Entry(box, font=("Segoe UI", 14), width=16)
        field.pack(fill="x", pady=(0, 6))
        field.focus_set()

        def go() -> None:
            self.act(lambda: link_up(field.get()))()

        def link_up(code: str) -> None:
            self.link.pair(code)
            self.choosing = True

        field.bind("<Return>", lambda _e: go())
        self.button(self.row(box), "Link this laptop", go, main=True)

    def ticks(self, box: Any) -> None:
        self.text(box, "Helpers may see and use only what you tick. Every list of steps still needs a yes.", soft=True)
        names = [*PROGRAMS, *(p for p in self.link.rules.programs if p not in PROGRAMS)]
        for name in names:
            on = self.tk.BooleanVar(self.root, value=name in self.link.rules.programs)
            flip = self.act(lambda n=name, o=on: self.link.rules.allow(n) if o.get() else self.link.rules.forbid(n))
            self.tk.Checkbutton(box, text=label(name), variable=on, command=flip, anchor="w", bg="#f6f8f7", font=("Segoe UI", 9)).pack(fill="x")
        self.text(box, f"Of a browser: {SIGNED_IN[0].lower()}{SIGNED_IN[1:]}", soft=True)
        self.button(self.row(box), "Done", lambda: setattr(self, "choosing", False), main=True)

    def resting(self, box: Any, v: dict[str, Any]) -> None:
        if v["trouble"]:
            self.text(box, v["trouble"], soft=True)
        self.text(box, f"Helpers may see: {', '.join(v['programs'])}" if v["programs"] else "No program is ticked, so helpers see nothing.", soft=True)
        if v["last"]:
            self.text(box, v["last"], soft=True)
        row = self.row(box)
        self.button(row, "Go on" if v["paused"] else "Pause", self.act(lambda: change(self.link, "go" if v["paused"] else "pause")), main=v["paused"])
        self.button(row, "Programs", lambda: setattr(self, "choosing", True))
        more = self.button(row, "More", lambda: self.menu(more, v))

    def menu(self, at: Any, v: dict[str, Any]) -> None:
        m, link = self.tk.Menu(self.root, tearoff=0), self.link
        m.add_command(label=("Do not ask here any more" if v["ask_here"] else "Ask here too before every list of steps"), command=self.act(lambda: change(link, "ask", "off" if v["ask_here"] else "on")))
        on = startup_file().is_file() if os.name == "nt" else False
        m.add_command(label="Do not start with Windows" if on else "Start with Windows", command=self.act(lambda: start_with_windows(not on, link.folder)))
        m.add_command(label="What it did", command=self.act(lambda: show_file(link.folder / "history.txt")))
        m.add_separator()
        m.add_command(label="Un-pair this laptop", command=self.act(lambda: change(link, "unpair")))
        m.add_command(label="End", command=self.close)
        m.tk_popup(at.winfo_rootx(), at.winfo_rooty())


def show_file(path: Path) -> None:
    opener = getattr(os, "startfile", None)
    if opener and path.is_file():
        opener(str(path))


# -- starting -----------------------------------------------------------------


def startup_file() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Netie laptop.cmd"


def _from_env(path: str) -> str:
    """A path as cmd can read it in every language: the part that holds the user's name stays a variable."""
    for name in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "ProgramFiles", "SystemRoot"):
        base = os.environ.get(name)
        if base and path.lower().startswith(base.lower().rstrip("\\") + "\\"):
            path = f"%{name}%" + path[len(base.rstrip("\\")) :]
            break
    if not path.isascii() or '"' in path or "%" in re.sub(r"^%\w+%", "", path):
        raise Refused("Windows cannot start it by itself from this folder")
    return path


def start_with_windows(on: bool, folder: Path) -> None:
    if os.name != "nt":
        return
    path = startup_file()
    if not on:
        with contextlib.suppress(OSError):
            path.unlink()
        return
    quiet = Path(sys.executable).with_name("pythonw.exe")
    path.write_text(f'@start "" "{_from_env(str(quiet if quiet.is_file() else sys.executable))}" -I "{_from_env(str(folder / "laptop_link.py"))}"\r\n', encoding="ascii")


def alone(folder: Path) -> Any:
    """A file that one running program holds. Windows and Linux let go of it when the program ends, however it ends."""
    held = open(folder / "running.lock", "a+b")  # noqa: SIM115 - it stays open as long as the program runs
    try:
        if os.name == "nt":
            import msvcrt

            held.seek(0)
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        return None
    return held


def has_window() -> bool:
    try:
        import tkinter

        tkinter.Tk().destroy()
        return True
    except Exception:  # noqa: BLE001 - no tkinter, no display, or a broken one: the same to us
        return False


HEAD_END = "\nrem  The program starts below this line."


def install(folder: Path, source: str) -> Path:
    """Put this program, and the hands when they came with it, in its folder. This is the only time that code is written here."""
    make_home(folder)
    head, cut, rest = source.partition(HEAD_END)
    if cut and head.startswith("@echo off"):
        source = rest.split('"""', 1)[1].lstrip("\r\n")
    path = folder / "laptop_link.py"
    files: dict[str, list[str]] = {}
    now: list[str] | None = None
    for line in source.splitlines():
        if line.startswith("#: file "):
            name = line[8:].strip()
            now = files.setdefault(name, []) if name in {"host.ps1", "core.cs", "uia.cs"} else None
        elif line.startswith("#|") and now is not None:
            now.append(line[3:])
    path.write_text(source.replace("\r\n", "\n"), encoding="ascii", newline="\n")
    if len(files) == 3:
        (folder / "hands").mkdir(exist_ok=True)
        for name, lines in files.items():
            (folder / "hands" / name).write_text("\n".join(lines) + "\n", encoding="ascii", newline="\r\n")
    return path


def begin(folder: Path, server: str) -> int:
    """What a double-click does: install, then go on in a small window without the black one, or stay in it."""
    make_home(folder)
    held = alone(folder)
    if held is None:
        print("It runs already, in the small window at the lower right. For this copy to take its place, press More and End there, then double-click again.")
        return 1
    held.close()
    path = install(folder, Path(__file__).read_text(encoding="ascii"))
    print(f"Installed in {folder}")
    quiet = Path(sys.executable).with_name("pythonw.exe")
    if os.name == "nt" and quiet.is_file() and has_window():
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(quiet), "-I", str(path)], cwd=str(folder), creationflags=flags, close_fds=True)
        print("Netie is in the small window at the lower right. You can close this one.")
        return 0
    return go_on(folder, server)


def go_on(folder: Path, server: str) -> int:
    make_home(folder)
    held = alone(folder)
    if held is None:
        print("It runs already. Look for the small window at the lower right.")
        return 0
    with contextlib.closing(held):
        link = Link(folder, server)
        link.start()
        try:
            if has_window():
                TkFace(link).run()
            elif sys.stdout is not None and sys.stdin is not None:
                ConsoleFace(link).run()
        except KeyboardInterrupt:
            pass
        finally:
            link.end()
    return 0


def selftest(folder: Path) -> int:
    """Looks at everything and changes nothing."""
    link = Link(folder, SERVER)
    rows: list[tuple[bool, str]] = [(sys.version_info >= (3, 10), f"Python {platform.python_version()}")]
    rows.append((has_window(), "a small window can be shown (else the black window is the note)"))
    rows.append((bool(link.key), f"paired with {link.server}" if link.key else "paired"))
    rows.append((not link.desk.locked(), "the screen is not locked"))
    rows.append((bool(link.rules.programs), "ticked: " + (", ".join(label(p) for p in link.rules.programs) or "nothing")))
    hands = link.hands(quiet=True)
    rows.append((hands is not None, {"pointer": "Pointer runs and does the work", "host": "the hands host is here"}.get(getattr(hands, "kind", ""), "Pointer or the hands host")))
    if hands is not None:
        try:
            mine, others = link._windows(hands)
            rows.append((True, f"helpers would see {len(mine)} open windows, and {others} stay hidden"))
        except Refused as exc:
            rows.append((False, f"the list of windows: {exc}"))
        hands.close()
    if link.key:
        try:
            link.ask("poll", {**link.report(), "quick": True, "run": ""}, 20)
            rows.append((True, "Netie answers"))
        except (Away, Unknown) as exc:
            rows.append((False, f"Netie: {exc}"))
    for good, words in rows:
        print(f"{'OK ' if good else 'NO '} {words}")
    return 0 if all(good for good, _ in rows) else 1


def main(argv: list[str] | None = None) -> int:
    ask = argparse.ArgumentParser(prog="laptop_link", description="Netie on this laptop.")
    ask.add_argument("word", nargs="?", default="run", choices=["run", "start", "pause", "go", "stop", "allow", "forbid", "ask", "unpair", "status", "selftest"])
    ask.add_argument("rest", nargs="*")
    ask.add_argument("--server", default=SERVER, help="the https address of your Netie, for the first time")
    ask.add_argument("--folder", type=Path, default=None, help="where the key and the rules are kept")
    got = ask.parse_args(argv)
    folder = got.folder or home()
    try:
        if got.word == "start":
            return begin(folder, got.server)
        if got.word == "run":
            return go_on(folder, got.server)
        if got.word == "selftest":
            return selftest(folder)
        link = Link(folder, got.server)
        if got.word == "status":
            v = link.view()
            print(f"{'Paired with ' + v['server'] if link.key else 'Not paired'}. {'Paused. ' if v['paused'] else ''}Helpers may see: {', '.join(v['programs']) or 'nothing'}.")
        else:
            print(change(link, got.word, " ".join(got.rest)))
        return 0
    except (Refused, Away, Unknown) as exc:
        print(f"Not done: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
