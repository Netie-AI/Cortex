"""The look at a page before it goes out: a real browser opens it, wide and on a phone, and says what it saw.

The browser is a Chromium that is on this computer anyway. It is started for this one page, with no network at all, in an empty
folder of its own, with little memory and little time, and it is asked through a pipe and not through a port. Every file it
wants comes from this program with the header it will have later, and everything else it asks for is refused and written down.
Where there is no browser, the lines that need one say "not looked at", and nothing claims to have been seen.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from CortexOS.crew import apps_files, apps_spec, film_check, video
from CortexOS.crew.outputs_figures import clean

log = logging.getLogger(__name__)

SECONDS = 25.0
START_S = 40.0  # a browser that starts for the first time, on a computer that has other things to do
MOST_MEMORY = 1000 * 1024 * 1024  # a page with one line takes 215 MB of it
HOME = "https://page.invalid"
VIEWS = {"wide": (1280, 860, 1, False), "phone": (390, 844, 2, True)}
#: What a person may wave through after a look. A key, an address of this house or made-up figures never.
MAY_ACCEPT = frozenset({"opens", "phone", "outside"})
#: get(path) -> (status, headers, body)
Get = Callable[[str], tuple[int, dict[str, str], bytes]]

_START = """
import fcntl, os, resource, sys
r, w = (fcntl.fcntl(int(n), fcntl.F_DUPFD, 20) for n in sys.argv[1:3])
os.dup2(r, 3); os.dup2(w, 4)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); resource.setrlimit(resource.RLIMIT_CPU, (60, 60)); resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 27, 1 << 27))
os.nice(5)
os.execv(sys.argv[3], sys.argv[3:])
"""
_FLAGS = (
    "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-breakpad",
    "--disable-default-apps", "--disable-client-side-phishing-detection", "--disable-dev-shm-usage", "--mute-audio", "--hide-scrollbars", "--renderer-process-limit=1", "--js-flags=--max-old-space-size=256", "--password-store=basic", "--use-mock-keychain",
    "--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--dns-prefetch-disable",
    "--disable-features=Translate,OptimizationHints,MediaRouter,DialMediaRouteProvider,AutofillServerCommunication,Prerender2",
)  # fmt: skip

#: Runs in every page and frame before its own scripts. It only writes down.
_LISTEN = """(() => { const say = globalThis[%(name)s]; delete globalThis[%(name)s]; const put = (k, v) => { try { say(JSON.stringify([k, String(v).slice(0, 300)])); } catch {} };
document.addEventListener("securitypolicyviolation", (e) => put("shut", [e.effectiveDirective, e.blockedURI, e.sourceFile, e.lineNumber].join("|")));
for (const n of ["RTCPeerConnection", "webkitRTCPeerConnection"]) { const was = globalThis[n]; if (was) globalThis[n] = function (...a) { put("line", n); return new was(...a); }; } })()"""
_MEASURE = """(() => {
  const seen = (e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== "hidden" && +c.opacity > .02; };
  const walk = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT), text = [], small = new Map(); let all = 0, tiny = 0, n = 0;
  while (walk.nextNode() && n++ < 60000) { const t = walk.currentNode.nodeValue.trim(), e = walk.currentNode.parentElement; if (!t || !e || e.closest("script,style,noscript,template")) continue; if (!seen(e)) continue; const px = parseFloat(getComputedStyle(e).fontSize); all += t.length; if (px < 12 && !e.closest("sup,sub")) { tiny += t.length; if (small.size < 3) small.set(t.slice(0, 40), px); } text.push((e.closest("[data-own]") ? "\\u0002" : "") + t); }
  const w = innerWidth, wide = document.documentElement.scrollWidth, over = []; if (wide > w + 2) for (const e of document.querySelectorAll("body *")) { const r = e.getBoundingClientRect(); if (r.right > w + 2 && r.width && seen(e) && ![...e.children].some((c) => c.getBoundingClientRect().right > w + 2)) { over.push((e.textContent.trim() || e.tagName.toLowerCase()).slice(0, 50)); if (over.length > 2) break; } }
  return JSON.stringify({ title: document.title, text: text.join("\\n").slice(0, 400000), all, tiny, small: [...small], wide, over, pictures: document.querySelectorAll("img,canvas,svg,video").length, broken: [...document.images].filter((i) => i.complete && !i.naturalWidth && i.currentSrc).length, view: !!document.querySelector("meta[name=viewport]") });
})()"""


def browser() -> str:
    """A Chromium on this computer, or nothing. ``CREW_BROWSER`` names one; ``none`` means: do not look for one."""
    if named := os.environ.get("CREW_BROWSER", "").strip():
        return named if named != "none" and Path(named).is_file() else ""
    if os.name != "posix":  # the pipe is made in another way there, and that was not built
        return ""
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "microsoft-edge"):
        if found := shutil.which(name):
            return found
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""), "/opt/pw-browsers", str(Path.home() / ".cache/ms-playwright"), "/ms-playwright"]
    found_ = [p for r in roots if r for p in sorted(Path(r).glob("chromium-*/chrome-linux*/chrome"))]
    return str(found_[-1]) if found_ else ""


class _Gone(Exception):
    """The browser stopped, ran too long or took too much."""


class _Browser:
    """One Chromium, spoken to through a pipe. Everything happens in the thread that asks."""

    def __init__(self, path: str, get: Get, until: float) -> None:
        self.get, self.until, self.n, self.held, self.answers = get, until, 0, b"", dict[int, dict[str, Any]]()
        self.seen: dict[str, list[Any]] = {"errors": [], "missing": [], "shut": [], "asked": [], "leaves": [], "line": []}
        self.session, self.loaded, self.looked = "", False, 0.0
        self.name = f"n{os.urandom(8).hex()}"
        self.folder = tempfile.mkdtemp(prefix="look-")
        theirs_in, self.out = os.pipe()
        self.into, theirs_out = os.pipe()
        flags = [*_FLAGS, f"--user-data-dir={self.folder}", *(["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []), "about:blank"]
        env = {"PATH": "/usr/bin:/bin", "HOME": self.folder, "TMPDIR": self.folder, "LANG": "en_GB.UTF-8", "XDG_CONFIG_HOME": self.folder, "XDG_CACHE_HOME": self.folder}
        try:
            self.run = subprocess.Popen([sys.executable, "-I", "-c", _START, str(theirs_in), str(theirs_out), path, *flags], pass_fds=(theirs_in, theirs_out), env=env, cwd=self.folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        finally:
            os.close(theirs_in)
            os.close(theirs_out)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            os.killpg(self.run.pid, signal.SIGKILL)
        self.run.wait(10)
        for fd in (self.into, self.out):
            with contextlib.suppress(OSError):
                os.close(fd)
        shutil.rmtree(self.folder, ignore_errors=True)

    def _memory(self) -> int:
        """What all processes of this browser hold for themselves. They have the group of the first one.

        The file of the browser itself does not count: each of its nine processes has it open, and that alone was 630 MB for a page with one line.
        """
        total = 0
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                if int(stat.read_text().rsplit(")", 1)[1].split()[2]) == self.run.pid:
                    held = (line.split() for line in stat.with_name("status").read_text().splitlines() if line.startswith(("RssAnon:", "RssShmem:")))
                    total += sum(int(kb) * 1024 for _name, kb, _unit in held)
            except (OSError, IndexError):
                continue
        return total

    def tell(self, method: str, session: str = "", **params: Any) -> int:
        self.n += 1
        raw = json.dumps({"id": self.n, "method": method, "params": params, **({"sessionId": session} if session else {})}).encode() + b"\0"
        while raw:
            _, ready, _ = select.select([], [self.out], [], max(0.0, self.until - time.monotonic()))
            if not ready:
                raise _Gone("time")
            try:
                raw = raw[os.write(self.out, raw[:65_536]) :]
            except OSError as exc:
                raise _Gone("stopped") from exc
        return self.n

    def ask(self, method: str, most: float = 8.0, *, session: str = "", **params: Any) -> dict[str, Any]:
        number = self.tell(method, session, **params)
        self.wait(lambda: number in self.answers, most)
        if number not in self.answers:
            raise _Gone("stuck")
        got = self.answers.pop(number)
        if "error" in got:
            raise _Gone(str(got["error"].get("message")))
        return dict(got.get("result") or {})

    def wait(self, done: Callable[[], bool], most: float) -> bool:
        end = min(self.until, time.monotonic() + most)
        while not done():
            left = end - time.monotonic()
            if left <= 0:
                if time.monotonic() >= self.until:
                    raise _Gone("time")
                return False
            if time.monotonic() - self.looked > 0.5:
                self.looked = time.monotonic()
                if self._memory() > MOST_MEMORY:
                    raise _Gone("memory")
            ready, _, _ = select.select([self.into], [], [], min(0.25, left))
            if not ready:
                continue
            got = os.read(self.into, 1 << 20)
            if not got:
                raise _Gone("stopped")
            self.held += got
            *whole, self.held = self.held.split(b"\0")
            for one in whole:
                self._heard(json.loads(one))
        return True

    def _heard(self, m: dict[str, Any]) -> None:
        if "id" in m:
            self.answers[m["id"]] = m
            return
        what, p, session = m.get("method"), m.get("params") or {}, m.get("sessionId", "")
        if what == "Fetch.requestPaused":
            self._request(p, session)
        elif what == "Page.loadEventFired":
            self.loaded = True
        elif what == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails") or {}
            text = str((d.get("exception") or {}).get("description") or d.get("text") or "").split("\n")[0]
            self._note("errors", {"what": clean(text, 160), "where": _at(d.get("url"), d.get("lineNumber"))})
        elif what == "Runtime.bindingCalled" and p.get("name") == self.name:
            with contextlib.suppress(ValueError, TypeError):
                kind, text = json.loads(p["payload"])
                if kind == "shut":
                    way, address, file, line = [*str(text).split("|"), "", "", ""][:4]
                    self._note("shut", {"way": way, "what": address, "where": _at(file, int(line) - 1 if line.isdigit() and line != "0" else None)})
                elif kind == "line":
                    self._note("line", {"what": str(text)[:60], "where": ""})
        elif what == "Page.javascriptDialogOpening":
            self.tell("Page.handleJavaScriptDialog", session, accept=False)

    def _note(self, kind: str, what: Any) -> None:
        if what not in self.seen[kind] and len(self.seen[kind]) < 30:
            self.seen[kind].append(what)

    def _request(self, p: Mapping[str, Any], session: str) -> None:
        url = str(p["request"]["url"])
        parts = urlsplit(url)
        if url.startswith(("data:", "blob:", "about:")):
            self.tell("Fetch.continueRequest", session, requestId=p["requestId"])
            return
        if f"{parts.scheme}://{parts.netloc}" != HOME or p["request"].get("method", "GET") not in {"GET", "HEAD"}:
            self._note("leaves" if p.get("resourceType") == "Document" else "asked", apps_files.host(url))
            self.tell("Fetch.failRequest", session, requestId=p["requestId"], errorReason="BlockedByClient")
            return
        status, headers, body = self.get(unquote(parts.path).lstrip("/"))
        if status == 404 and parts.path != "/favicon.ico":
            self._note("missing", clean(unquote(parts.path).lstrip("/"), 100))
        self.tell("Fetch.fulfillRequest", session, requestId=p["requestId"], responseCode=status, responseHeaders=[{"name": k, "value": v} for k, v in headers.items()], body=base64.b64encode(body).decode())


def _at(url: Any, line: Any) -> str:
    name = clean(unquote(urlsplit(str(url or "")).path).lstrip("/"), 80) or "the page"
    return f"{name}, line {int(line) + 1}" if isinstance(line, int) else name


_one = threading.Lock()


def see(get: Get, first: str = "") -> dict[str, Any]:
    """Open the page twice and say what was there. ``ran`` is False when there is no browser or it could not start."""
    path = browser()
    if not path:
        return {"ran": False, "why": "There is no browser on this computer."}
    if not _one.acquire(timeout=90):
        return {"ran": False, "busy": True, "why": "Other pages are being looked at. Try again in a minute."}
    began = time.monotonic()
    tab: _Browser | None = None
    out: dict[str, Any] = {"ran": True, "views": {}, "shots": {}, "stuck": ""}
    try:
        try:
            tab = _Browser(path, get, began + START_S)
            target = tab.ask("Target.createTarget", START_S, url="about:blank")["targetId"]
            tab.until = time.monotonic() + SECONDS  # the time of the page begins now
        except (_Gone, OSError, KeyError) as exc:
            log.warning("apps: the browser did not start in %.0f seconds: %s", time.monotonic() - began, exc)
            return {"ran": False, "why": "The browser on this computer did not start.", "because": f"{exc} after {time.monotonic() - began:.0f} s"}
        try:
            _open(tab, target, first, out)
        except _Gone as exc:
            why = str(exc)
            out["stuck"] = {"memory": "It takes more memory than a page should.", "time": f"It was not ready after {SECONDS:.0f} seconds.", "stuck": "Something in it runs without an end, so it does not answer."}.get(why, "The page made the browser stop.")
        out |= tab.seen
    finally:
        if tab is not None:
            tab.close()
        _one.release()
    out["seconds"] = round(time.monotonic() - began, 1)
    return out


def _open(tab: _Browser, target: str, first: str, out: dict[str, Any]) -> None:
    s = tab.ask("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
    for method, params in (("Page.enable", {}), ("Runtime.enable", {}), ("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}), ("Runtime.addBinding", {"name": tab.name}), ("Page.addScriptToEvaluateOnNewDocument", {"source": _LISTEN % {"name": json.dumps(tab.name)}, "runImmediately": True})):
        tab.ask(method, session=s, **params)
    for view, (w, h, scale, phone) in VIEWS.items():
        tab.ask("Emulation.setDeviceMetricsOverride", session=s, width=w, height=h, deviceScaleFactor=scale if phone else 1, mobile=phone)
        tab.ask("Emulation.setEmulatedMedia", session=s, features=[{"name": "prefers-reduced-motion", "value": "reduce"}, {"name": "prefers-color-scheme", "value": "light"}])
        tab.loaded = False
        tab.ask("Page.navigate", session=s, url=f"{HOME}/{first}")
        ready = tab.wait(lambda: tab.loaded, 9)
        tab.wait(lambda: False, 0.7 if ready else 0.1)  # what it draws after it is there
        got = tab.ask("Runtime.evaluate", 5, session=s, expression=_MEASURE, returnByValue=True)
        value = (got.get("result") or {}).get("value")
        out["views"][view] = json.loads(value) if isinstance(value, str) else {}
        shot = tab.ask("Page.captureScreenshot", 8, session=s, format="jpeg", quality=80)
        out["shots"][view] = base64.b64decode(shot["data"])


# -- what a person is told ---------------------------------------------------------------------------------------------------------------------


def _line(key: str, title: str, ok: bool | None, said: str, where: Sequence[str] = ()) -> dict[str, Any]:
    return {"key": key, "title": title, "ok": ok, "said": said, "where": [w for w in where if w][:4], "may": ok is False and key in MAY_ACCEPT}


def _some(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def told(files: Mapping[str, bytes], seen: Mapping[str, Any], page: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The check, line by line. ``page`` is the frozen page for one that was made here, None for one that was dropped."""
    ran, views = bool(seen.get("ran")), seen.get("views") or {}
    not_seen = f"Not looked at. {seen.get('why') or ''}".strip()
    found = apps_files.look(files.items()) if page is None else {"secret": [], "inside": [], "outside": [], "line": []}
    out = []

    # it opens
    wide = views.get("wide") or {}
    if not ran:
        out.append(_line("opens", "Opens without an error", None, not_seen))
    elif seen.get("stuck"):
        out.append(_line("opens", "Opens without an error", False, str(seen["stuck"])))
    elif seen["errors"]:
        out.append(_line("opens", "Opens without an error", False, f"{_some(len(seen['errors']), 'mistake')} while it opens: {seen['errors'][0]['what']}", [e["where"] for e in seen["errors"]]))
    elif not wide.get("all") and not wide.get("pictures"):
        out.append(_line("opens", "Opens without an error", False, "It opens, and nothing is on it."))
    elif seen["missing"]:
        out.append(_line("opens", "Opens without an error", False, f"{_some(len(seen['missing']), 'file')} it asks for {'is' if len(seen['missing']) == 1 else 'are'} not in what you dropped.", seen["missing"]))
    else:
        out.append(_line("opens", "Opens without an error", True, f"Yes, in {seen.get('seconds', 0)} seconds, wide and on a phone."))

    # on a phone
    phone = views.get("phone") or {}
    if not ran or not (phone.get("all") or phone.get("pictures")) or seen.get("leaves"):
        out.append(_line("phone", "Can be read on a phone", None, not_seen if not ran else "Not looked at, because it did not open there."))
    elif phone["wide"] > 392 + 20 and phone["over"]:
        out.append(_line("phone", "Can be read on a phone", False, f"It is {phone['wide'] - 390} points wider than a phone, so people have to push it sideways." if phone.get("view") else "It is made for a wide screen only, so on a phone everything is very small.", [f'near "{t}"' for t in phone["over"]]))
    elif phone["all"] and phone["tiny"] > max(40, phone["all"] * 0.08):
        out.append(_line("phone", "Can be read on a phone", False, f"{round(100 * phone['tiny'] / phone['all'])} in 100 letters are too small to read there.", [f'"{t}"' for t, _ in phone["small"]]))
    elif not phone.get("view"):
        out.append(_line("phone", "Can be read on a phone", False, "It does not say that it fits a phone, so a phone shows it very small. The line <meta name=\"viewport\" ...> is missing."))
    else:
        out.append(_line("phone", "Can be read on a phone", True, "Yes. Nothing runs out at the side and nothing is too small."))

    # nothing secret
    bad = [(x["what"], x["where"]) for x in [*found["secret"], *found["inside"]]]
    text = str(wide.get("text") or "").replace("\2", "")
    for piece in text.split("\n"):
        what = "" if len(bad) > 5 else film_check.must_not_show(piece)
        if what and what != "a person's email address":
            bad.append((what, f'"{clean(piece, 40)}"' if "key" not in what and "password" not in what else "on the page"))
    if page is not None and not text:
        bad += [(what, "in the words of the page") for piece in _texts(page) if (what := film_check.must_not_show(piece)) and what != "a person's email address"][:4]
    if bad:
        out.append(_line("secret", "No key and no address of this house", False, f"It shows {bad[0][0]}. Take it out first: whoever opens the page can read it.", [w for _, w in bad]))
    else:
        out.append(_line("secret", "No key and no address of this house", True, "None found in the files and on the page." if page is None else "None found."))

    # asks nothing from outside
    hosts = list(dict.fromkeys([*(x["what"] for x in found["outside"]), *seen.get("asked", []), *(apps_files.host(x["what"]) for x in seen.get("shut", []) if "//" in x["what"])]))
    lines = [*found["line"], *seen.get("line", [])]
    if lines:
        out.append({**_line("outside", "Asks nothing from outside", False, "It opens a direct line to other computers. That is the one thing a browser does not shut off for us, so this page is not shipped.", [x["where"] for x in lines]), "may": False})
    elif seen.get("leaves"):
        out.append({**_line("outside", "Asks nothing from outside", False, f"It goes to another address by itself: {seen['leaves'][0]}. A page that does that is not shipped.", seen["leaves"]), "may": False})
    elif hosts:
        out.append(_line("outside", "Asks nothing from outside", False, f"It asks for things from {', '.join(hosts[:3])}{' and more' if len(hosts) > 3 else ''}. That is shut off, so they will be missing. Put the files beside the page instead.", [x["where"] for x in found["outside"]]))
    else:
        out.append(_line("outside", "Asks nothing from outside", True, "It has all it needs with it." if ran or page is not None else "Nothing found in its files. It was not opened, so what its scripts do was not seen."))

    # the figures
    if page is None:
        out.append(_line("figures", "Every figure is one of ours", None, "You made this page somewhere else, so nobody here can say where its figures are from."))
    elif page.get("made_up"):
        out.append(_line("figures", "Every figure is one of ours", False, "It still shows made-up figures, to try. Choose your own table for them first.", [apps_spec.label_of(b) for b in page["parts"] if b.get("made_up")]))
    else:
        known = apps_spec.figures_on(page)
        shown = {n for piece in str(wide.get("text") or "").split("\n") if not piece.startswith("\2") for n in _figures(piece)} if ran else set()
        if odd := sorted(n for n in shown if not _known(n, known)):
            out.append(_line("figures", "Every figure is one of ours", False, f"{', '.join(f'{n:,}' for n in odd[:3])} stands on the page and not in its data."))
        else:
            what = f"{_some(len(shown), 'figure')} read from the page, each one in the data or in your own words." if shown else "Each one comes from the data or from your own words." if ran else "By the way it was made: each one comes from the data or from your own words. The finished page was not opened."
            out.append(_line("figures", "Every figure is one of ours", True, f"{what}{_some_odd(page)}"))
    return out


def _some_odd(page: Mapping[str, Any]) -> str:
    n = int(page.get("odd") or 0)
    return f" {_some(n, 'cell')} of the tables could not be worked out and {'is' if n == 1 else 'are'} empty here." if n else ""


def _texts(value: Any) -> list[str]:
    if isinstance(value, Mapping):
        return [t for k, v in value.items() if k not in {"pictures", "logo", "tree", "id", "file"} for t in _texts(v)]
    if isinstance(value, list | tuple):
        return [t for v in value for t in _texts(v)]
    return [value] if isinstance(value, str) else []


def _figures(piece: str) -> set[Decimal]:
    return video.figures(piece.replace("\u00a0", " "))


def _known(n: Decimal, known: set[Decimal]) -> bool:
    """The same figure, or the same one rounded as a column rounds it."""
    if n in known:
        return True
    places = -n.as_tuple().exponent if isinstance(n.as_tuple().exponent, int) else 0
    step = Decimal(1).scaleb(-places)
    return any(abs(k - n) <= step / 2 for k in known if abs(k - n) < 1)


def passed(lines: Sequence[Mapping[str, Any]], accepted: Sequence[str] = ()) -> bool:
    """Whether it may go out. A line that could not be looked at does not stop it: it is shown."""
    return bool(lines) and all(x["ok"] is not False or (x["may"] and x["key"] in accepted) for x in lines)
