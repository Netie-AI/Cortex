"""The browser of a box: opening, seeing, doing, and holding what would send something.

Three rules are kept here and not asked of anybody:

- What a page wants to send is stopped before it leaves and stays as it is until a person says yes or no. The yes lets
  exactly that request go, once. It was shown letter by letter, and nothing can change it any more.
- A thing is pressed only when it is still there and still called what the helper saw. Nothing is guessed.
- While a person has the computer a helper sees nothing. What a person types into a password, card or code box is
  never given to a helper, never written down, and covered wherever it shows up later.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import gate
import look
from door import WHY, clean_host, refuse_host
from look import Line, Reader, Thing, clean
from pipe import Chromium, Lost, Slow, Wrong

log = logging.getLogger("box")

HELPER, PERSON = "helper", "person"
WIDTH, HEIGHT = 1280, 800
LOOK, LONG = 2400, 9000
MOST_TABS, MOST_HELD = 6, 12
HELD_S = 15 * 60
PRESS_S = 8.0
PERSON_S = 20.0
BIGGEST_PAGE = 40_000
MOST_DOWNLOAD = 60 * 1024 * 1024
KEYS = {
    "Enter": (13, "\r"), "Escape": (27, ""), "Tab": (9, ""), "Backspace": (8, ""), "Delete": (46, ""), "ArrowUp": (38, ""), "ArrowDown": (40, ""), "ArrowLeft": (37, ""), "ArrowRight": (39, ""),
    "PageUp": (33, ""), "PageDown": (34, ""), "Home": (36, ""), "End": (35, ""), "Space": (32, " "),
}  # fmt: skip
PATCH = (Path(__file__).parent / "page.js").read_text(encoding="utf-8")

FLAGS = [
    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-component-extensions-with-background-pages", "--disable-background-networking", "--disable-sync",
    "--disable-domain-reliability", "--disable-breakpad", "--disable-client-side-phishing-detection", "--disable-component-update", "--disable-default-apps", "--metrics-recording-only",
    "--no-pings", "--disable-quic", "--disable-notifications", "--deny-permission-prompts", "--disable-print-preview", "--disable-external-intent-requests", "--mute-audio", "--password-store=basic", "--use-mock-keychain",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-gpu", "--renderer-process-limit=6",
    "--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", f"--window-size={WIDTH},{HEIGHT}", "--window-position=0,0", "--lang=en-GB",
    "--disable-blink-features=FetchLaterAPI,WebTransport",
    "--disable-features=Prerender2,SpeculationRulesPrefetchFuture,NetworkErrorLogging,Reporting,AttributionReporting,PrivateAggregationApi,InterestGroupStorage,Fledge,BrowsingTopics,SharedStorageAPI,FencedFrames,FedCm,DeviceBoundSessions,WebOTP,"
    "Translate,OptimizationHints,MediaRouter,DialMediaRouteProvider,CertificateTransparencyComponentUpdater,AutofillServerCommunication,NetworkTimeServiceQuerying,InterestFeedContentSuggestions,PreconnectToSearch,AimEnabled,WebUIOmniboxPopup,WebUIOmniboxAimPopup,WebUIReloadButton,SessionRestoreInfobar,PasswordManagerOnboarding,GlobalMediaControls",
]  # fmt: skip

# These run in a world of their own inside the page: they see the same page, and nothing of the page can reach them.
_FORM = """function () {
  const get = (p, k, o) => Object.getOwnPropertyDescriptor(p, k).get.call(o), F = HTMLFormElement.prototype, el = this;
  const link = el.closest?.("a[href]"), out = { tag: el.tagName, link: link ? link.href : "", text: (el.innerText || el.value || "").slice(0, 200), form: null };
  const box = el.closest?.("button,input,select,textarea") || el, form = box.form || el.closest?.("form");
  if (form) {
    const submits = box.type === "submit" || box.type === "image";
    const label = (i) => { const c = i.labels?.[0]?.cloneNode(true); c?.querySelectorAll("select,textarea,button,option").forEach((x) => x.remove()); return c?.textContent.trim() || i.getAttribute("aria-label") || i.placeholder || ""; };
    out.form = { submits, method: ((submits && box.getAttribute("formmethod")) || form.getAttribute("method") || "get").toLowerCase(), action: submits && box.hasAttribute("formaction") ? box.formAction : new URL(form.getAttribute("action") || "", document.baseURI).href,
      search: form.getAttribute("role") === "search" || !!form.closest("[role=search],search"),
      fields: [...get(F, "elements", form)].slice(0, 200).filter((i) => i.name !== undefined && i.tagName !== "FIELDSET").map((i) => ({ name: i.name, type: i.type, label: label(i).trim().slice(0, 120) })) };
  }
  return out;
}"""
_FIELDS = """() => {
  const label = (i) => { const c = i.labels?.[0]?.cloneNode(true); c?.querySelectorAll("select,textarea,button,option").forEach((x) => x.remove()); return c?.textContent.trim() || i.getAttribute("aria-label") || i.placeholder || ""; };
  const line = (i) => label(i).replace(/\\s+/g, " ").slice(0, 120), asked = (i) => (i.closest("fieldset")?.querySelector("legend")?.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 120);
  const out = {}, walk = (root) => { for (const i of root.querySelectorAll("*")) { if (i.shadowRoot) walk(i.shadowRoot); if (!i.matches("input,select,textarea") || !i.name) continue;
    const r = i.getBoundingClientRect(), s = getComputedStyle(i), group = i.type === "radio" || i.type === "checkbox";
    if (group && out[i.name]) { out[i.name].label = asked(i); out[i.name].choices = { ...out[i.name].choices, [i.value]: line(i) }; continue; }  // several boxes with one name: each value has words of its own
    out[i.name] = out[i.name] || { label: i.type === "radio" ? asked(i) : line(i), secret: i.type === "password", choices: group ? { [i.value]: i.type === "checkbox" && i.value === "on" ? "yes" : line(i) } : i.tagName === "SELECT" ? Object.fromEntries([...i.options].slice(0, 300).map((o) => [o.value, (o.label || o.text).trim().slice(0, 80)])) : null,
      visible: i.type !== "hidden" && (group || r.width > 2 && r.height > 2) && s.visibility !== "hidden" && s.display !== "none" }; } };
  walk(document); return out; }"""
_CHOOSE = """function (want) {
  const low = (s) => String(s).trim().toLowerCase(), all = [...this.options].filter((o) => !o.disabled);
  let hit = all.filter((o) => low(o.label || o.text) === low(want)); if (!hit.length) hit = all.filter((o) => low(o.value) === low(want)); if (!hit.length) hit = all.filter((o) => low(o.label || o.text).includes(low(want)));
  if (hit.length !== 1) return { ok: false, many: hit.length, options: all.slice(0, 30).map((o) => (o.label || o.text).trim().slice(0, 60)) };
  this.focus(); if (this.multiple) hit[0].selected = true; else this.value = hit[0].value; if (!hit[0].selected) hit[0].selected = true;
  this.dispatchEvent(new Event("input", { bubbles: true, composed: true })); this.dispatchEvent(new Event("change", { bubbles: true })); return { ok: true, now: (hit[0].label || hit[0].text).trim() };
}"""
_SCROLL = """(to) => {
  const can = (e) => e && e.scrollHeight - e.clientHeight > 40, root = document.scrollingElement; let el = can(root) ? root : null;
  if (!el) { let best = 0; for (const e of document.querySelectorAll("*")) { if (!can(e) || !/auto|scroll/.test(getComputedStyle(e).overflowY)) continue; const a = e.clientWidth * e.clientHeight; if (a > best) { best = a; el = e; } } }
  if (!el) return null; const was = el.scrollTop, step = Math.max(120, el.clientHeight * 0.85);
  el.scrollTo({ top: to === "top" ? 0 : to === "bottom" ? el.scrollHeight : to === "up" ? was - step : was + step, behavior: "instant" }); return [was, el.scrollTop, el.scrollHeight - el.clientHeight]; }"""
_HIT = """function (hit) { let a = hit; while (a) { if (a === this) return true; a = a.parentNode || a.host; } a = this; while (a) { if (a === hit) return getComputedStyle(this).pointerEvents === "none" || (hit.tagName === "LABEL") || hit.contains(this) && this.getClientRects().length === 0; a = a.parentNode || a.host; } return !!(hit.closest && hit.closest("label") && hit.closest("label").control === this); }"""
_FOCUSED = """function () { let a = this.getRootNode().activeElement; return a === this || this.contains(a); }"""


class Refusal(Exception):
    """One plain sentence for the helper: why this was not done."""


@dataclass
class Held:
    id: str
    tab: str
    request: str
    network: str
    method: str
    url: str
    kind: str
    body: bytes
    whole: bool
    content_type: str
    page: str
    button: str
    pressed: bool
    why: str
    at: float
    digest: str
    state: str = "open"
    shown: list[dict[str, Any]] | None = None
    more: int = 0
    note: str = ""
    status: int = 0
    told: bool = False
    main: bool = False  # the whole page waits for it
    frame: str = ""
    on_page: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class Tab:
    id: str
    sid: str
    url: str = "about:blank"
    title: str = ""
    kids: dict[str, dict[str, Any]] = field(default_factory=dict)
    frames: set[str] = field(default_factory=set)
    loading: bool = False
    dead: bool = False
    failed: str = ""
    refs: dict[str, Thing] = field(default_factory=dict)
    by_node: dict[tuple[str, int], str] = field(default_factory=dict)
    told: dict[Any, str] = field(default_factory=dict)
    secrets: set[tuple[str, int]] = field(default_factory=set)
    typed: list[str] = field(default_factory=list)
    press: str = ""
    press_at: float = 0.0
    arm: dict[str, Any] | None = None
    said: list[str] = field(default_factory=list)
    flying: dict[str, float] = field(default_factory=dict)
    last_at: float = 0.0
    chooser: bool = False
    loads: int = 0
    loader: str = ""
    fitted: tuple[int, tuple[int, int]] | None = None  # the load and the size it was last seen to have
    on_page: dict[str, dict[str, Any]] = field(default_factory=dict)  # its fields when the last press was made


class Browser:
    """One Chromium with its tabs. Every public method is called by one thread at a time (``box.py`` holds a lock)."""

    def __init__(self, program: str, home: Path, files: Path, proxy: str, *, headless: bool = False, sandbox: bool = True, display: str = "", why_refused: Callable[[str], str] = lambda _host: "", more_flags: tuple[str, ...] = (), known_hosts: tuple[str, ...] = ()) -> None:
        self.program, self.home, self.files, self.proxy = program, home, files, proxy
        self.headless, self.sandbox, self.display = headless, sandbox, display
        self.why_refused, self.more_flags, self.known_hosts = why_refused, more_flags, set(known_hosts)
        self.mode = HELPER
        self.up = False  # its own window stands. Until then nobody asks for a picture, which would open another one
        self.size = (WIDTH, HEIGHT)  # a person on a phone may have it narrow; a helper always gets it wide
        self.chrome: Chromium | None = None
        self.tabs: dict[str, Tab] = {}
        self.order: list[str] = []
        self.active = ""
        self.held: dict[str, Held] = {}
        self.dropped = 0
        self.passed: set[str] = set()
        self.dialog: dict[str, Any] | None = None
        self.answer = False
        self.saved: list[str] = []
        self.coming: dict[str, dict[str, Any]] = {}
        self.hidden: set[str] = set()
        self.profile = ""  # which kept profile; empty is the one that /clean wipes
        self.touched = 0.0  # when the person last pressed something
        self.typed_since = False
        self.fell = False
        self._ref = 0
        self._holds = 0
        self._lock = threading.RLock()

    # -- starting and ending

    def start(self) -> None:
        self.stop()
        self.home.mkdir(parents=True, exist_ok=True)
        self.files.mkdir(parents=True, exist_ok=True)
        (self.home / "coming").mkdir(exist_ok=True)
        for lock in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            (self._profile_dir() / lock).unlink(missing_ok=True)
        self._keeps_nothing_typed()
        command = [self.program, "--remote-debugging-pipe", f"--user-data-dir={self._profile_dir()}", f"--proxy-server={self.proxy}", *FLAGS, *self.more_flags]
        with contextlib.suppress(OSError):
            if shutil.disk_usage("/dev/shm").free < 200 * 1024 * 1024:  # what pages are drawn in; too little of it and they fall over
                command.append("--disable-dev-shm-usage")
        if self.headless:
            command.append("--headless=new")
        if not self.sandbox:
            command.append("--no-sandbox")
        env = {"HOME": str(self.home), "TMPDIR": tempfile.gettempdir(), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_CACHE_HOME": str(self.home / ".cache"), "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
        if self.display:
            env["DISPLAY"] = self.display
        with self._lock:
            self.tabs, self.order, self.active, self.dialog, self.passed = {}, [], "", None, set()
        self.chrome = Chromium([*command, "about:blank"], env, self._event, self.home / "browser.log")
        c = self.chrome
        # For the whole browser and not for each page: so it holds what a page sends while it goes away, too.
        c.call("Fetch.enable", {"patterns": [{"urlPattern": "*"}], "handleAuthRequests": True}, wait=60)
        c.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, wait=60)
        c.call("Browser.setDownloadBehavior", {"behavior": "allowAndName", "downloadPath": str(self.home / "coming"), "eventsEnabled": True})
        for name in ("geolocation", "notifications", "camera", "microphone", "clipboard-read", "midi-sysex", "local-fonts", "window-management", "storage-access"):
            with contextlib.suppress(Wrong):
                c.call("Browser.setPermission", {"permission": {"name": name}, "setting": "denied"})
        # The first window comes up while we are still giving orders, and a page in it can crash. A second one is made whole.
        self._until(lambda: bool(self.active), 15)
        first = self.active
        c.call("Target.createTarget", {"url": "about:blank"})
        self._until(lambda: self.active != first, 15)
        if self.active == first:
            raise Lost("the browser opened no window")
        if first in self.tabs:
            c.call("Target.closeTarget", {"targetId": first})
            self._until(lambda: first not in self.tabs, 5)
        self.up = True

    def stop(self) -> None:
        self.up = False
        if self.chrome is not None:
            self.chrome.kill()
            self.chrome = None
        with self._lock:
            for h in self.held.values():
                if h.state == "open":
                    h.state = "gone"

    def _profile_dir(self) -> Path:
        return self.home / "profiles" / self.profile if self.profile else self.home / "profile"

    def _keeps_nothing_typed(self) -> None:
        """Tell the browser to keep no record of what was typed into forms: a profile keeps a sign-in (cookies), not the words.

        Without this Chromium files a user name in its autofill database when a form is sent.
        """
        path = self._profile_dir() / "Default" / "Preferences"
        try:
            prefs = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        prefs.setdefault("autofill", {}).update({"enabled": False, "profile_enabled": False, "credit_card_enabled": False})
        prefs["credentials_enable_service"] = False
        prefs.setdefault("profile", {})["password_manager_enabled"] = False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(prefs), encoding="utf-8")

    def close(self) -> None:
        """Stop, but let the browser write its cookies first: a kept sign-in must still be there next time."""
        if self.chrome is not None and self.chrome.alive:
            with contextlib.suppress(Wrong, Slow, Lost):
                self._call("Browser.close", wait=10)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.chrome.process.wait(10)
        self.stop()

    @property
    def alive(self) -> bool:
        return self.chrome is not None and self.chrome.alive

    def ready(self) -> None:
        """Started, and started again when it fell over."""
        if not self.alive:
            self.fell = self.chrome is not None
            self.start()

    def _call(self, method: str, params: Mapping[str, Any] | None = None, sid: str = "", wait: float = 15) -> dict[str, Any]:
        if self.chrome is None:
            raise Lost("the browser is not running")
        return self.chrome.call(method, params, sid, wait)

    def _cast(self, method: str, params: Mapping[str, Any] | None = None, sid: str = "") -> None:
        if self.chrome is not None:
            self.chrome.cast(method, params, sid)

    @staticmethod
    def _until(true: Callable[[], Any], seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if true():
                return True
            time.sleep(0.03)
        return bool(true())

    # -- what the browser tells us. All of this runs in one thread and never waits.

    def _event(self, message: dict[str, Any]) -> None:
        method, p, sid = message["method"], message.get("params") or {}, message.get("sessionId", "")
        with self._lock:
            if method == "Target.attachedToTarget":
                self._attached(p, sid)
            elif method == "Target.detachedFromTarget":
                self._detached(p.get("sessionId", ""))
            elif method == "Fetch.requestPaused":
                self._paused(p)
            elif method == "Fetch.authRequired":
                self._cast("Fetch.continueWithAuth", {"requestId": p["requestId"], "authChallengeResponse": {"response": "CancelAuth"}})
            elif method == "Browser.downloadWillBegin":
                self.coming[p["guid"]] = {"name": p.get("suggestedFilename") or "file", "url": p.get("url", "")}
            elif method == "Browser.downloadProgress":
                self._downloading(p)
            elif method == "Browser.gone":
                for h in self.held.values():
                    if h.state == "open":
                        h.state = "gone"
            elif tab := self._tab_of(sid):
                self._page_event(tab, method, p, sid)

    def _tab_of(self, sid: str) -> Tab | None:
        return next((t for t in self.tabs.values() if t.sid == sid or sid in t.kids), None)

    def _tab_with(self, frame: str) -> Tab | None:
        """The tab a request comes from. One that nobody knows yet belongs to the tab that is open."""
        return next((t for t in self.tabs.values() if t.id == frame or frame in t.frames or any(k["frame"] == frame for k in t.kids.values())), None) or self.tabs.get(self.active) or next(iter(self.tabs.values()), None)

    def _attached(self, p: Mapping[str, Any], parent: str) -> None:
        sid, info = p["sessionId"], p["targetInfo"]
        kind, target = info["type"], info["targetId"]
        if kind == "page":
            if target in self.tabs:  # told twice: by the browser and by the page that opened it
                self._cast("Runtime.runIfWaitingForDebugger", {}, sid)
                return
            if len(self.tabs) >= MOST_TABS:
                self._cast("Target.closeTarget", {"targetId": target})
                if here := self.tabs.get(self.active):
                    here.said.append(f"A page wanted one more tab. There are {MOST_TABS} already, so it was not opened.")
                return
            tab = Tab(target, sid, info.get("url") or "about:blank", info.get("title") or "")
            opener = self.tabs.get(info.get("openerId") or "") or self._tab_of(parent)
            if opener is not None:
                tab.press, tab.press_at, tab.arm, tab.typed = opener.press, opener.press_at, opener.arm, list(opener.typed)
                tab.said.append("It opened a new tab, and you are in it now.")
            self.tabs[target] = tab
            self.order.append(target)
            self.active = target
            self._prepare(sid, page=True)
        elif kind in {"iframe", "worker", "shared_worker"} and (tab := self._tab_of(parent)):
            tab.kids[sid] = {"type": kind, "frame": target, "parent": parent}
            self._prepare(sid, page=kind == "iframe", top=False)
        elif kind in {"browser_ui", "tab", "webview", "browser"}:  # the browser's own buttons and frames
            self._cast("Runtime.runIfWaitingForDebugger", {}, sid)
            self._cast("Target.detachFromTarget", {"sessionId": sid})
        else:  # a background worker, or something new: it never starts
            self._cast("Target.closeTarget", {"targetId": target})
            self._cast("Target.detachFromTarget", {"sessionId": sid})

    def _prepare(self, sid: str, *, page: bool, top: bool = True) -> None:
        """Everything that must stand before the first word of a page runs. Orders to one page are followed in order."""
        self._cast("Network.enable", {"maxTotalBufferSize": 1, "maxResourceBufferSize": 1, "maxPostDataSize": 1}, sid)
        if page:
            self._cast("Page.enable", {}, sid)
            self._cast("Page.addScriptToEvaluateOnNewDocument", {"source": PATCH, "runImmediately": True}, sid)
            if top:
                self._cast("Inspector.enable", {}, sid)
                self._cast("Page.setInterceptFileChooserDialog", {"enabled": True}, sid)
                self._shape(sid)
        else:
            self._cast("Runtime.evaluate", {"expression": PATCH}, sid)
        self._cast("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, sid)
        self._cast("Runtime.runIfWaitingForDebugger", {}, sid)

    def _shape(self, sid: str) -> None:
        w, h = self.size  # sharper than 1 left Chromium standing now and then while pictures were taken: 9 of 11 tries on a busy machine, 0 of 14 with 1
        self._cast("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False}, sid)

    def _resize(self, w: int, h: int) -> None:
        if (w, h) == self.size:
            return
        with self._lock:
            self.size = (w, h)
            for tab in self.tabs.values():
                self._shape(tab.sid)
            here = self.tabs.get(self.active)
        if here is not None:
            self._fit(here)

    def _fit(self, tab: Tab) -> None:
        """A page as wide as we say. A tab that goes to its first website can lose the size it was given, for good, so it is looked at after each load."""
        if tab.fitted == (tab.loads, self.size):
            return
        now = (tab.loads, self.size)
        for n in range(4):
            if self._wide(tab) in {self.size[0], 0}:
                tab.fitted = now
                return
            w, h = self.size
            if n:  # the same words twice change nothing
                self._cast("Emulation.setDeviceMetricsOverride", {"width": w, "height": h - n, "deviceScaleFactor": 1, "mobile": False}, tab.sid)
            self._shape(tab.sid)
            time.sleep(0.08)

    def _wide(self, tab: Tab) -> int:
        with contextlib.suppress(Wrong, Slow, Lost, KeyError):
            return int(self._call("Runtime.evaluate", {"expression": "innerWidth", "returnByValue": True}, tab.sid, wait=2)["result"]["value"])
        return 0

    def _detached(self, sid: str) -> None:
        for tab in list(self.tabs.values()):
            tab.kids.pop(sid, None)
            if tab.sid == sid:
                self._gone(lambda h, t=tab.id: h.tab == t)
                del self.tabs[tab.id]
                self.order.remove(tab.id)
                if self.active == tab.id:
                    self.active = self.order[-1] if self.order else ""

    def _gone(self, which: Callable[[Held], bool]) -> None:
        """What wanted to send it is not there any more, so it goes with it, unsent."""
        for h in self.held.values():
            if h.state == "open" and which(h):
                h.state = "gone"
                self._cast("Fetch.failRequest", {"requestId": h.request, "errorReason": "Aborted"})
                for tab in self.tabs.values():
                    tab.flying.pop(h.network, None)

    def _page_event(self, tab: Tab, method: str, p: Mapping[str, Any], sid: str) -> None:
        if method == "Page.frameNavigated" and sid == tab.sid and not p["frame"].get("parentId"):
            frame = p["frame"]
            if tab.loader and tab.loader == frame.get("loaderId"):  # _agree was faster than this word: nothing new
                return
            broken = frame.get("unreachableUrl", "")
            tab.url, tab.failed, tab.dead = frame.get("url", ""), tab.failed if broken and tab.failed in WHY else broken, False
            tab.loads += 1
            tab.refs, tab.by_node, tab.told, tab.secrets, tab.typed, tab.chooser = {}, {}, {}, set(), [], False
            tab.flying.clear()
            tab.frames, tab.loader = set(), frame.get("loaderId", "")
            self._gone(lambda h: h.tab == tab.id)
        elif method == "Page.frameAttached":
            tab.frames.add(p["frameId"])
        elif method == "Page.frameDetached" and p.get("reason") != "swap":
            self._gone(lambda h: h.frame == p["frameId"])
        elif method == "Page.navigatedWithinDocument" and sid == tab.sid and p.get("frameId") == tab.id:
            tab.url = p.get("url", tab.url)
        elif method == "Page.frameStartedLoading" and p.get("frameId") == tab.id:
            tab.loading = True
        elif method == "Page.frameStoppedLoading" and p.get("frameId") == tab.id:
            tab.loading = False
        elif method == "Page.javascriptDialogOpening":
            self._asked(tab, p, sid)
        elif method == "Page.javascriptDialogClosed":
            self.dialog = None
        elif method == "Page.fileChooserOpened":
            tab.chooser = True
            tab.said.append("The page asks for a file. Give it one with the step upload.")
        elif method == "Inspector.targetCrashed":
            tab.dead = True
        elif method == "Network.requestWillBeSent" and p.get("type") in {"XHR", "Fetch"}:
            tab.flying[p["requestId"]] = tab.last_at = time.monotonic()
        elif method == "Network.responseReceived":
            for h in self.held.values():
                if h.network == p["requestId"] and h.state == "yes":
                    h.status = int(p["response"].get("status") or 0)
        elif method in {"Network.loadingFinished", "Network.loadingFailed"}:
            if tab.flying.pop(p["requestId"], None):
                tab.last_at = time.monotonic()
            if method == "Network.loadingFailed":
                for h in self.held.values():
                    if h.network == p["requestId"] and h.state in {"open", "yes"} and not h.status:
                        h.state, h.status = ("gone", 0) if h.state == "open" else ("yes", -1)

    def _asked(self, tab: Tab, p: Mapping[str, Any], sid: str) -> None:
        kind, words = p.get("type"), clean(self.hide(p.get("message", "")), 300)
        if self.mode == PERSON and kind != "beforeunload":
            self.dialog = {"kind": kind, "text": words, "sid": sid, "value": p.get("defaultPrompt", "")}
            return
        yes = kind in {"alert", "beforeunload"} or self.answer
        self._cast("Page.handleJavaScriptDialog", {"accept": yes, **({"promptText": p.get("defaultPrompt", "")} if kind == "prompt" else {})}, sid)
        if kind == "alert":
            tab.said.append(f'The page says: "{words}"')
        elif kind in {"confirm", "prompt"}:
            tab.said.append(f'The page asked: "{words}" It was answered with {"yes" if yes else "no"}.' + ("" if yes else ' To answer yes, press the same thing again with "answer": "yes".'))

    # -- the gate

    def _paused(self, p: Mapping[str, Any]) -> None:
        rid, request = p["requestId"], p["request"]
        url, method, kind, network = request["url"], request["method"].upper(), p.get("resourceType", ""), str(p.get("networkId") or rid)
        tab = self._tab_with(str(p.get("frameId") or ""))

        def fail(reason: str = "Aborted") -> None:
            self._cast("Fetch.failRequest", {"requestId": rid, "errorReason": reason})

        def go() -> None:
            self._cast("Fetch.continueRequest", {"requestId": rid})

        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
        except ValueError:
            return fail()
        if parts.scheme not in {"http", "https"} or tab is None:
            return go() if parts.scheme in {"data", "blob"} else fail()
        if (why := refuse_host(host)) and host not in self.known_hosts:
            if kind == "Document" and p.get("frameId") == tab.id:
                tab.failed = why
            return fail("AddressUnreachable")
        if kind == "Document" and p.get("frameId") == tab.id and not p.get("redirectedRequestId"):
            tab.failed = ""
        now = time.monotonic()
        turned = {k.lower(): v for k, v in (request.get("headers") or {}).items()}
        for name in ("x-http-method-override", "x-http-method", "x-method-override"):
            if turned.get(name, "GET").upper() not in gate.READS:
                method = turned[name].upper()
        if method in gate.READS:
            why = "" if self.mode == PERSON or network in self.passed else self._get_that_sends(tab, p, url, kind, now)
            return self._hold(tab, p, method, url, kind, turned, why, now) if why else go()
        if gate.counts_only(url, kind):
            self.dropped += 1
            origin = turned.get("origin", "*")
            self._cast("Fetch.fulfillRequest", {"requestId": rid, "responseCode": 204, "responseHeaders": [{"name": "Access-Control-Allow-Origin", "value": origin}, {"name": "Access-Control-Allow-Credentials", "value": "true"}]})
            return None
        if self.mode == PERSON and now - self.touched < PERSON_S:  # the person's own press is the person's yes, and so is what it leads to
            self.touched = now
            return go()
        return self._hold(tab, p, method, url, kind, turned, "", now)

    def _get_that_sends(self, tab: Tab, p: Mapping[str, Any], url: str, kind: str, now: float) -> str:
        """Why an address that is only opened would still do something. Nothing when it is a plain read."""
        fresh = now - tab.press_at < PRESS_S
        main = kind == "Document" and p.get("frameId") == tab.id
        if (arm := tab.arm) and fresh and not gate.is_static(url) and (not arm["url"] or url.split("?")[0].split("#")[0] == arm["url"]) and (kind in {"Document", "XHR", "Fetch", "EventSource"} or "?" in url):
            return str(arm["why"])
        if tab.typed and (fresh or _site(url) != _site(tab.url)) and (words := gate.carries(url, tab.typed)):
            return f'The address takes along what was typed: "{clean(words, 60)}".'
        if gate.is_static(url):
            return ""
        if main or fresh:
            word = gate.words_of(url)
            before = p.get("redirectedRequestId")
            if word and not (before and _site(url) == _site(tab.url)):
                return f'It opens an address that says "{word}".'
        return ""

    def _hold(self, tab: Tab, p: Mapping[str, Any], method: str, url: str, kind: str, headers: Mapping[str, str], why: str, now: float) -> None:
        body, whole = _body(p["request"])
        mark = gate.digest(method, url, body)
        waiting = [h for h in self.held.values() if h.state == "open"]
        pressed = now - tab.press_at < PRESS_S
        alike = sum(h.method == method and h.url.split("?")[0] == url.split("?")[0] for h in waiting)
        # A page that never stops must not fill the list and so push out what the helper pressed.
        if alike >= 3 or sum(h.pressed == pressed for h in waiting) >= (MOST_HELD if pressed else MOST_HELD // 2) or any(h.digest == mark and h.tab == tab.id for h in waiting):
            self._cast("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "Aborted"})
            return
        self._hold_id(Held("", tab.id, p["requestId"], str(p.get("networkId") or p["requestId"]), method, url, kind, body, whole, headers.get("content-type", ""), tab.url, tab.press if pressed else "", pressed, why, time.time(), mark, main=kind == "Document", frame=str(p.get("frameId") or ""), on_page=tab.on_page if pressed else {}))
        tab.flying.pop(str(p.get("networkId")), None)

    def _hold_id(self, h: Held) -> None:
        self._holds += 1
        h.id = f"h{self._holds}"
        self.held[h.id] = h
        for old in [k for k, v in self.held.items() if v.state != "open"][:-50]:
            del self.held[old]

    def waiting(self) -> list[dict[str, Any]]:
        """What waits for a person, as it is shown to one. The first look at each works out which fields the page shows."""
        with self._lock:
            old = [h for h in self.held.values() if h.state == "open" and time.time() - h.at > HELD_S]
        for h in old:
            self.drop(h.id)
        out = []
        for h in [h for h in self.held.values() if h.state == "open"]:
            if h.shown is None:
                pairs, h.note = gate.fields_of(h.body, h.content_type) if h.method not in gate.READS else (parse_qsl(urlsplit(h.url).query, keep_blank_values=True, max_num_fields=5000), "")
                if h.method not in gate.READS:
                    pairs = [*pairs, *[(k, v) for k, v in parse_qsl(urlsplit(h.url).query, keep_blank_values=True, max_num_fields=5000)]]
                if not h.whole:
                    h.note = "What is in the file is not shown here."
                    pairs = [(k, self._real_size(v)) for k, v in pairs]
                h.shown, h.more = gate.shown(pairs, h.on_page, self.hide)
            out.append({
                "id": h.id, "digest": h.digest, "method": h.method, "to": clean(self._safe_url(h.url), 2000), "host": clean(urlsplit(h.url).hostname, 253), "page": clean(self._safe_url(h.page), 2000), "page_host": clean(urlsplit(h.page).hostname or "", 253),
                "button": clean(self.hide(h.button), 160), "pressed": h.pressed, "why": h.why, "fields": h.shown, "more": h.more, "note": h.note, "at": h.at, "tab": h.tab,
            })  # fmt: skip
        return out

    def _real_size(self, value: str) -> str:
        if (m := re.fullmatch(r"the file (.+) \(0 bytes\)", value)) and (path := self.files / safe_name(m[1])).is_file():
            return f"the file {m[1]} ({path.stat().st_size:,} bytes)"
        return value

    def _safe_url(self, url: str) -> str:
        """An address without what a person typed in secret, and without keys in it."""
        head, mark, query = self.hide(look.no_cards(url)).partition("?")
        return head + mark + re.sub(r"(?i)((?:^|&)[^=&]*(?:pass|pwd|token|secret|otp|code|key|sig|auth|session)[^=&]*=)[^&#]+", r"\1...", query)

    def _page_fields(self, tab: Tab) -> dict[str, dict[str, Any]]:
        """Each field by its name in the page, with its label and whether it can be seen. Asked before a press: a page that waits cannot answer."""
        out: dict[str, dict[str, Any]] = {}
        for sid, frame in self._frames(tab):
            with contextlib.suppress(Wrong, Slow, Lost):
                out.update(self._inside(sid, frame, _FIELDS, wait=3) or {})
        return out

    def say(self, hold_id: str, yes: bool, digest: str) -> dict[str, Any]:
        """A person's answer to one held request. The yes counts for the letters that were shown and for nothing else."""
        with self._lock:
            h = self.held.get(hold_id)
            if h is None or h.state != "open":
                return {"ok": False, "why": "gone", "text": "That is not waiting any more. Nothing was sent."}
            if yes and h.digest != digest:
                return {"ok": False, "why": "other", "text": "What waits is not what was shown. Nothing was sent."}
            if (tab := self.tabs.get(h.tab)) is None:
                h.state = "gone"
                return {"ok": False, "why": "gone", "text": "The page was closed before the answer. Nothing was sent."}
            h.state = "yes" if yes else "no"
        try:
            if yes:
                with self._lock:
                    self.passed.add(h.network)  # where the website sends it on to by a plain read may be read
                    tab.arm = None
                    tab.last_at = time.monotonic()
                self._call("Fetch.continueRequest", {"requestId": h.request})
            else:
                self._call("Fetch.failRequest", {"requestId": h.request, "errorReason": "Aborted"})
        except (Wrong, Lost, Slow):
            h.state = "gone"
            return {"ok": False, "why": "gone", "text": "The page had given up waiting. Nothing was sent."}
        if not yes:
            return {"ok": True, "why": "no", "text": "It was not sent."}
        self._until(lambda: h.status or h.tab not in self.tabs or self._on_again(h), 12)
        self._settle(tab, 4)
        if (again := self._on_again(h)) is not None:
            return {"ok": True, "why": "yes", "status": 0, "next": again.id, "text": f"It was sent, and the website sends it on to {clean(urlsplit(again.url).hostname, 253)}. That needs a yes of its own."}
        if h.status > 0:
            return {"ok": True, "why": "yes", "status": h.status, "text": f"It was sent. The website answered {'and took it' if h.status < 400 else 'with a fault'} ({h.status}).{self._where(tab)}"}
        return {"ok": True, "why": "yes", "status": 0, "text": f"It was let go, but {'the page got no answer it could read' if h.status else 'the website has not answered yet'}. Look at the page before you say that it worked.{self._where(tab)}"}

    def _on_again(self, h: Held) -> Held | None:
        return next((x for x in self.held.values() if x.network == h.network and x.state == "open" and x.id != h.id), None)

    def drop(self, hold_id: str) -> None:
        """Let one held request go away unsent."""
        self.say(hold_id, False, "")

    def drop_all(self) -> None:
        for h in [h for h in self.held.values() if h.state == "open"]:
            self.drop(h.id)

    # -- secrets

    def hide(self, text: str) -> str:
        """Cover what a person typed in secret, wherever a page shows it again."""
        for word in sorted(self.hidden, key=len, reverse=True):
            if word in text:
                text = text.replace(word, "(hidden)")
        return text

    def _collect(self) -> None:
        """Remember what stands in the secret boxes, only here in memory, so that it can be covered later."""
        for tab in list(self.tabs.values()):
            for sid in [tab.sid, *[s for s, k in tab.kids.items() if k["type"] == "iframe"]]:
                with contextlib.suppress(Wrong, Slow, Lost, KeyError):
                    raw = self._call("DOMSnapshot.captureSnapshot", {"computedStyles": []}, sid, wait=8)
                    strings = raw["strings"]
                    for doc in raw["documents"]:
                        d = look.Doc(doc, strings)
                        rare = doc["nodes"].get("inputValue") or {}
                        for i, v in zip(rare.get("index", []), rare.get("value", []), strict=False):
                            attrs = d.attrs(d.ids[i])
                            if v >= 0 and len(strings[v]) >= 4 and (look.is_secret(attrs) or (sid, d.ids[i]) in tab.secrets):
                                self.hidden.add(strings[v])

    # -- who has the computer

    def hand_to(self, who: str) -> None:
        if who == self.mode:
            return
        if who == PERSON:
            with self._lock:
                self.mode, self.touched = PERSON, 0.0
            return
        self._collect()
        self._resize(WIDTH, HEIGHT)
        if self.dialog is not None:
            self.say_dialog(False)
        with self._lock:
            self.mode = HELPER
            for tab in self.tabs.values():
                tab.told, tab.said, tab.press_at, tab.arm = {}, [], 0.0, None

    def input(self, what: Mapping[str, Any]) -> dict[str, Any]:
        """The person's own mouse and keys, in the live view."""
        if self.mode != PERSON:
            raise Refusal("Take over first.")
        kind = what.get("do")
        if kind == "answer":
            self.say_dialog(what.get("yes") is True, str(what.get("text") or ""))
            return {}
        if self.dialog is not None:
            return {"dialog": True}
        if kind == "shape":  # the page drawn as wide as the screen it is looked at on
            self._resize(int(_number(what.get("w"), WIDTH, 320)), int(_number(what.get("h"), 1000, 400)))
            return {"size": list(self.size)}
        tab = self._tab()
        if kind in {"open", "back", "forward", "reload", "tab", "close", "new"}:
            self.touched = time.monotonic()
            self._navigate(tab, str(kind), what)
            return {}
        self._fit(tab)
        x, y = _number(what.get("x"), WIDTH), _number(what.get("y"), 1000)
        if what.get("w") and what.get("h"):  # measured on a picture of that size, which may be the one from before a change
            x, y = x * self.size[0] / _number(what["w"], WIDTH, 1), y * self.size[1] / _number(what["h"], 1000, 1)
        x, y = min(x, self.size[0]), min(y, self.size[1])
        if kind == "move":
            self._cast("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "buttons": 1 if what.get("held") else 0}, tab.sid)
        elif kind == "wheel":
            self._cast("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": _number(what.get("dx"), 4000, -4000), "deltaY": _number(what.get("dy"), 4000, -4000)}, tab.sid)
        elif kind == "press":
            self._before_send()
            if (options := self._select_at(tab, x, y)) is not None:
                return {"select": options}
            self._click(tab, x, y, int(_number(what.get("times"), 3, 1)), taken=True)
            return {"typing": self._typing(tab) if self.dialog is None else ""}
        elif kind in {"down", "up"}:  # to pull something, or to hold it
            self._before_send()
            self._call("Input.dispatchMouseEvent", {"type": "mousePressed" if kind == "down" else "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 1 if kind == "down" else 0, "clickCount": 1}, tab.sid)
        elif kind == "choose":
            self._before_send()
            self._choose_at(tab, x, y, int(_number(what.get("n"), 5000)))
        elif kind == "text":
            self.typed_since = True
            self._call("Input.insertText", {"text": str(what.get("text") or "")[:4000]}, tab.sid)
        elif kind == "key" and what.get("key") in KEYS:
            if what["key"] == "Enter":
                self._before_send()
            else:
                self.typed_since = True
            self._key(tab, str(what["key"]), shift=what.get("shift") is True, ctrl=what.get("ctrl") is True)
        elif kind == "key" and what.get("ctrl") is True and str(what.get("key", "")).lower() in {"a", "z"}:
            self._combo(tab, str(what["key"]).lower())
        return {}

    def _before_send(self) -> None:
        self.touched = time.monotonic()
        if self.typed_since:
            self._collect()
            self.typed_since = False

    def say_dialog(self, yes: bool, text: str = "") -> None:
        now, self.dialog = self.dialog, None
        if now is not None:
            self.touched = time.monotonic()
            self._cast("Page.handleJavaScriptDialog", {"accept": yes, **({"promptText": text} if now["kind"] == "prompt" else {})}, now["sid"])

    def _select_at(self, tab: Tab, x: float, y: float) -> dict[str, Any] | None:
        """A list that drops down is drawn outside the page, so the live view gets its choices instead."""
        with contextlib.suppress(Wrong, Slow, Lost, KeyError):
            hit = self._call("DOM.getNodeForLocation", {"x": int(x), "y": int(y)}, tab.sid, wait=3)
            node = self._call("DOM.describeNode", {"backendNodeId": hit["backendNodeId"]}, tab.sid, wait=3)["node"]
            if node["nodeName"] == "SELECT":
                got = self._on(tab.sid, hit["frameId"], hit["backendNodeId"], "function () { return this.disabled || this.multiple ? null : { at: this.selectedIndex, options: [...this.options].slice(0, 500).map((o) => o.label || o.text) }; }")
                return got if isinstance(got, dict) else None
        return None

    def _typing(self, tab: Tab) -> str:
        """What the keys would go to now: "text", "secret" or nothing. A phone shows its own field for it."""
        with contextlib.suppress(Wrong, Slow, Lost, KeyError):
            got = self._inside(tab.sid, tab.id, """() => { let e = document.activeElement; while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
                if (!e) return ''; if (e.tagName === 'INPUT') return e.type === 'password' ? 'secret' : /^(button|submit|reset|checkbox|radio|file|image|range|color|hidden)$/.test(e.type) ? '' : 'text';
                return e.tagName === 'TEXTAREA' || e.tagName === 'IFRAME' || e.isContentEditable ? 'text' : ''; }""", wait=3)
            return got if got in {"text", "secret"} else ""
        return ""

    def _choose_at(self, tab: Tab, x: float, y: float, n: int) -> None:
        hit = self._call("DOM.getNodeForLocation", {"x": int(x), "y": int(y)}, tab.sid, wait=3)
        self._on(tab.sid, hit["frameId"], hit["backendNodeId"], "function (n) { if (this.tagName !== 'SELECT' || !this.options[n]) return; this.selectedIndex = n; this.dispatchEvent(new Event('input', { bubbles: true, composed: true })); this.dispatchEvent(new Event('change', { bubbles: true })); }", n)

    # -- running a function of ours beside the page

    def _world(self, sid: str, frame: str) -> int:
        return int(self._call("Page.createIsolatedWorld", {"frameId": frame, "worldName": "netie"}, sid, wait=5)["executionContextId"])

    def _inside(self, sid: str, frame: str, code: str, *args: Any, wait: float = 6) -> Any:
        got = self._call("Runtime.evaluate", {"expression": f"({code})({', '.join(json.dumps(a) for a in args)})", "contextId": self._world(sid, frame), "returnByValue": True}, sid, wait=wait)
        return (got.get("result") or {}).get("value")

    def _on(self, sid: str, frame: str, bid: int, code: str, *args: Any, node: int = 0) -> Any:
        """``code`` is a function, and ``this`` in it is the thing. ``node`` is one more thing as its argument."""
        world = self._world(sid, frame)
        obj = self._call("DOM.resolveNode", {"backendNodeId": bid, "executionContextId": world}, sid, wait=5)["object"]["objectId"]
        given: list[dict[str, Any]] = [{"value": a} for a in args]
        if node:
            given.append({"objectId": self._call("DOM.resolveNode", {"backendNodeId": node, "executionContextId": world}, sid, wait=5)["object"]["objectId"]})
        got = self._call("Runtime.callFunctionOn", {"objectId": obj, "functionDeclaration": code, "arguments": given, "returnByValue": True}, sid, wait=6)
        return (got.get("result") or {}).get("value")

    # -- seeing

    def _tab(self) -> Tab:
        tab = self.tabs.get(self.active)
        if tab is None:
            if not self.alive:
                raise Lost("the browser is not running")
            self._call("Target.createTarget", {"url": "about:blank"})
            self._until(lambda: self.active in self.tabs, 5)
            tab = self.tabs[self.active]
        return tab

    def _frames(self, tab: Tab) -> list[tuple[str, str]]:
        """Each frame of a tab, with the session it is spoken to in."""
        out = []

        def walk(sid: str, tree: Mapping[str, Any]) -> None:
            out.append((sid, tree["frame"]["id"]))
            for child in tree.get("childFrames") or ():
                walk(sid, child)

        for sid in [tab.sid, *[s for s, k in list(tab.kids.items()) if k["type"] == "iframe"]]:
            with contextlib.suppress(Wrong, Lost):
                walk(sid, self._call("Page.getFrameTree", {}, sid, wait=5)["frameTree"])
        return out

    def _ref_of(self, tab: Tab, thing: Thing) -> str:
        """A number is given once and never again, so an old one can never mean something new."""
        key = (thing.sid, thing.bid)
        ref = tab.by_node.get(key)
        if ref is None:
            self._ref += 1
            ref = tab.by_node[key] = f"r{self._ref}"
        tab.refs[ref] = thing
        return ref

    def _read(self, tab: Tab) -> Reader:
        reader = Reader(lambda t: self._ref_of(tab, t), page_host=urlsplit(tab.url).hostname or "", secret_before=tab.secrets, hide=self.hide)
        kids = {k["frame"]: s for s, k in tab.kids.items() if k["type"] == "iframe"}
        budget = [24]  # frames

        def one(sid: str, base: tuple[float, float]) -> None:
            tree = self._call("Page.getFrameTree", {}, sid, wait=5)["frameTree"]
            raw = self._call("DOMSnapshot.captureSnapshot", {"computedStyles": ["display"]}, sid, wait=20)
            docs = [Doc_(d, raw["strings"]) for d in raw["documents"]]
            by_frame = {d.frame: d for d in docs}
            docs[0].offset = (base[0] - docs[0].scroll[0], base[1] - docs[0].scroll[1])
            for d in docs:  # an outer document stands before the ones inside it
                for owner, n in d.children.items():
                    box = d.rect(d.ids[owner]) or (0, 0, 0, 0)
                    if n < len(docs):
                        docs[n].offset = (box[0] - docs[n].scroll[0], box[1] - docs[n].scroll[1])
            owners: dict[str, dict[int, Callable[[], None]]] = {}

            def frames(t: Mapping[str, Any]) -> None:
                for child in t.get("childFrames") or ():
                    fid = child["frame"]["id"]
                    with contextlib.suppress(Wrong):
                        bid = self._call("DOM.getFrameOwner", {"frameId": fid}, sid, wait=5)["backendNodeId"]
                        owners.setdefault(t["frame"]["id"], {})[bid] = (lambda c=child: show(c))
                    frames(child)

            def away() -> None:
                for fid, other in kids.items():
                    if tab.kids.get(other, {}).get("parent") != sid:
                        continue
                    with contextlib.suppress(Wrong):
                        bid = self._call("DOM.getFrameOwner", {"frameId": fid}, sid, wait=5)["backendNodeId"]
                        d = next((d for d in docs if bid in d.at), None)
                        box = (d.rect(bid) if d else None) or (0, 0, 0, 0)
                        if d and box[2] > 8 and box[3] > 8:
                            owners.setdefault(d.frame, {})[bid] = (lambda o=other, b=box: guarded(o, (b[0], b[1])))

            def guarded(other: str, at: tuple[float, float]) -> None:
                budget[0] -= 1
                if budget[0] < 0:
                    return
                try:
                    one(other, at)
                except (Wrong, Slow, Lost, KeyError, IndexError):
                    reader._put("(A frame stands here that cannot be read.)", ("frame", other), (at[0], at[1], 10, 10))
                    reader.brk()

            def show(t: Mapping[str, Any]) -> None:
                fid = t["frame"]["id"]
                d = by_frame.get(fid)
                budget[0] -= 1
                if d is None or budget[0] < 0:
                    return
                try:
                    nodes = self._call("Accessibility.getFullAXTree", {"frameId": fid}, sid, wait=20)["nodes"]
                except Wrong:
                    if t is tree and sid == tab.sid:
                        raise
                    return  # a frame that went away while the page was read
                reader.read(sid, fid, nodes, d, owners.get(fid, {}))

            frames(tree)
            away()
            show(tree)

        one(tab.sid, (0.0, 0.0))
        tab.secrets |= reader.secrets
        return reader

    def _size(self, tab: Tab) -> int:
        with contextlib.suppress(Wrong, Slow):
            return int(self._inside(tab.sid, tab.id, "() => document.getElementsByTagName('*').length", wait=5) or 0)
        return 0

    def see(self, *, again: bool = False, find: str = "", long: bool = False) -> dict[str, Any]:
        """The page as text. Without ``again`` only what the helper has not been told yet."""
        self._no_person()
        tab = self._tab()
        notes = self._notes(tab)
        out: dict[str, Any] = {"url": clean(self._safe_url(tab.url), 300), "title": tab.title, "notes": notes, "text": ""}
        if tab.dead:
            notes.append("This page fell over. Open it again.")
            return out
        if self._stuck(tab):
            notes.append("This tab stands still until the answer. Finish what you can without it, or let it go with the step drop.")
            return out
        if tab.url in {"about:blank", ""} and not self._size(tab) > 6:
            notes.append('No page is open. Begin with {"do": "open", "url": "..."}.')
            return out
        if tab.failed:
            notes.append(self._failure(tab))
            return out
        budget = LONG if long else LOOK
        if (size := self._size(tab)) > BIGGEST_PAGE:
            words = clean(self.hide(look.no_cards(str(self._inside(tab.sid, tab.id, "(w) => { const t = document.body.innerText, at = w ? t.toLowerCase().indexOf(w.toLowerCase()) : 0; return at < 0 ? '' : t.slice(Math.max(0, at - 200), at + 20000); }", find, wait=20) or ""))))
            notes.append(f"This page has {size:,} parts, too many to number. This is its text" + (f', from "{clean(find, 60)}" on.' if find else ", from the beginning."))
            out["text"], out["title"] = self._head(tab) + "\n" + look.words(words, budget), tab.title
            return out
        try:
            reader = self._read(tab)
        except Wrong:  # the page turned into another one while it was read
            self._settle(tab, 3)
            reader = self._read(tab)
        lines = reader.lines
        head = self._head(tab)
        if find:
            low = [w for w in clean(find, 120).casefold().split() if w]
            hits = [x for x in lines if all(w in x.text.casefold() for w in low)]
            shown, _, rest = look.window(hits, 1e9, budget, whole=True)
            body = [x.text for x in shown]
            if not shown:
                notes.append(f'Nothing on this page says "{clean(find, 60)}".')
            if rest:
                notes.append(f"{rest} more lines say it.")
        else:
            if again:
                tab.told = {}
            first = not tab.told
            part, above, below = look.window(lines, HEIGHT, budget)
            body = []
            for x in part:
                if tab.told.get(x.key) != x.text:
                    body.append(x.text)
            now = {x.key: x.text for x in lines}
            gone = [k for k in tab.told if k not in now]
            lost = [r for k in gone for r in re.findall(r"\br\d+\b", tab.told[k])[:6]]
            for k in gone:
                del tab.told[k]
            tab.told.update({x.key: x.text for x in part})
            if above:
                notes.append(f"{above} lines stand above.")
            if below:
                notes.append(f'{below} more lines below: scroll down, or look with "find".')
            if lost and not first:
                notes.append("Not there any more: " + ", ".join(lost[:20]) + (" and more" if len(lost) > 20 else ""))
            if not first:
                notes.append("This is new or different since your last look." if body else "Nothing on the page is new.")
        out["text"], out["title"] = "\n".join([head, *body]), tab.title
        return out

    def _head(self, tab: Tab) -> str:
        title = ""
        with contextlib.suppress(Wrong, Slow):
            title = str(self._inside(tab.sid, tab.id, "() => document.title", wait=3) or "")
        tab.title = look.words(self.hide(title), 100)
        head = f"{tab.title or 'A page without a title'}\n{clean(self._safe_url(tab.url), 200)}"
        if len(self.order) > 1:
            head += "\nTabs: " + ", ".join(f"{n} {clean(self.tabs[t].title or urlsplit(self.tabs[t].url).hostname or 'empty', 30)}{' (you are here)' if t == self.active else ''}" for n, t in enumerate(self.order, 1))
        return head

    def _notes(self, tab: Tab) -> list[str]:
        """What happened that is not on the page."""
        out = []
        if self.fell:
            self.fell = False
            out.append("The browser had fallen over and was started again. The tabs are gone, the files are there.")
        out += tab.said
        tab.said = []
        out += [f"Saved in the folder: {name}" for name in self.saved]
        self.saved = []
        for h in [h for h in self.held.values() if h.state == "gone" and h.told]:
            h.told = False
            if not h.pressed:
                continue
            out.append(f"{h.id} is not waiting any more: the page it came from is gone. It was not sent.")
        still = [h.id for h in self.held.values() if h.state == "open" and h.told]
        if still:
            out.append(f"Still waiting for a person: {', '.join(still)}.")
        said: set[str] = set()
        for h in self.held.values():
            if h.state == "open" and not h.told:
                h.told = True
                if not h.pressed and h.url.split("?")[0] in said:
                    continue
                said.add(h.url.split("?")[0])
                where = clean(self._safe_url(h.url), 160)
                if h.pressed:
                    out.append(f"HELD {h.id}: this press sends something and did not go out: {h.method} {where}. {h.why} A person has to say yes.".replace("  ", " "))
                else:
                    out.append(f"STOPPED {h.id}: the page wants to send something by itself: {h.method} {where}. If the job cannot go on without it, ask the person for it.")
        return out

    def _failure(self, tab: Tab) -> str:
        host = urlsplit(tab.failed).hostname or urlsplit(tab.url).hostname or ""
        why = tab.failed if tab.failed in WHY else self.why_refused(host)
        return "The page did not open. " + (WHY[why] if why in WHY else "The website did not answer, or there is no such page.")

    def _where(self, tab: Tab) -> str:
        return f" The page is now {clean(self._safe_url(tab.url), 200)}." if tab.id in self.tabs else ""

    def _no_person(self) -> None:
        if self.mode == PERSON:
            raise Refusal("A person has this computer now. You see nothing and can do nothing until it is given back.")

    # -- doing

    def do(self, step: Mapping[str, Any]) -> dict[str, Any]:
        """One step. What comes back says what it did and what is different on the page now."""
        self._no_person()
        what = str(step.get("do") or "")
        if what == "frame_host":  # asked by Crew, not by a helper: no look at the page goes back with it
            return self.frame_host(step)
        how = getattr(self, f"_do_{what}", None)
        if how is None or not re.fullmatch(r"[a-z_]+", what):
            raise Refusal(f"There is no step called {clean(what, 40)!r}. There are: open, press, type, fill_secret, choose, key, scroll, hover, back, forward, reload, tab, close, wait, save, upload, drop.")
        tab = self._tab()
        if (h := self._stuck(tab)) and what not in {"drop", "tab", "open", "wait"}:
            raise Refusal(f'This tab stands still: {h.id} waits for a person. Let it go with {{"do": "drop", "hold": "{h.id}"}}, or go to another tab.')
        tab.said, self.answer = [], str(step.get("answer") or "").lower() == "yes"
        tab.arm = None
        try:
            did = how(tab, step)
        finally:
            self.answer = False
        if step.get("quiet") is True and not self._stuck(self._tab()):  # more steps follow, and the last of them looks at the page
            here = self._tab()
            return {"did": did, "holds": [h.id for h in self.held.values() if h.state == "open"], "url": clean(self._safe_url(here.url), 300), "title": here.title, "notes": self._notes(here), "text": ""}
        try:
            seen = self.see()
        except Slow:
            seen = {"url": clean(self._safe_url(tab.url), 300), "title": tab.title, "notes": ["The page is busy and does not answer yet. Wait, then look again."], "text": ""}
        return {"did": did, "holds": [h.id for h in self.held.values() if h.state == "open"], **seen}

    def _stuck(self, tab: Tab) -> Held | None:
        """A page that is about to turn into another one cannot be looked at while that waits."""
        return next((h for h in self.held.values() if h.state == "open" and h.main and h.tab == tab.id), None)

    def _pressing(self, tab: Tab, name: str, arm: dict[str, Any] | None = None) -> None:
        fields = self._page_fields(tab)
        with self._lock:
            tab.on_page = fields
            tab.press, tab.press_at, tab.arm = name, time.monotonic(), arm

    def _thing(self, tab: Tab, step: Mapping[str, Any]) -> tuple[str, Thing]:
        """The thing behind a number, and only when it is still there and still called the same."""
        ref = str(step.get("ref") or "").strip()
        ref = f"r{ref}" if ref.isdigit() else ref
        thing = tab.refs.get(ref)
        if thing is None:
            other = next((n for n, t in enumerate(self.order, 1) if ref in self.tabs[t].refs), 0)
            raise Refusal(f"{clean(ref, 12) or 'That'} is on tab {other}. Go there first." if other else f"{clean(ref, 12) or 'That'} is not on this page. Look again, and use a number from there.")
        try:
            if not self._on(thing.sid, thing.frame, thing.bid, "function () { return this.isConnected; }"):
                raise Wrong("gone")
            node = self._call("Accessibility.getPartialAXTree", {"backendNodeId": thing.bid, "fetchRelatives": False}, thing.sid, wait=6)["nodes"][0]
        except (Wrong, Lost, IndexError, KeyError):
            tab.refs.pop(ref, None)
            raise Refusal(f"{ref} is not there any more. Nothing was done. Look again.") from None
        role, name = look._value(node, "role"), look._value(node, "name")
        if thing.kind != "part" and name and clean(name, look.NAME) != thing.name:
            was, thing.name = thing.name, clean(name, look.NAME)
            raise Refusal(f'{ref} was called "{self.hide(was)}" when you saw it and is called "{self.hide(thing.name)}" now. Nothing was done. If you still want it, do it again.')
        if thing.kind != "part" and not node.get("ignored") and look.KINDS.get(role) not in {thing.kind, None} and thing.kind != "file box":
            tab.refs.pop(ref, None)
            raise Refusal(f"{ref} is something else now. Nothing was done. Look again.")
        if look._prop(node, "disabled") is True:
            raise Refusal(f"{ref} is greyed out, so it cannot be used yet.")
        return ref, thing

    def _offset(self, tab: Tab, sid: str) -> tuple[float, float]:
        """Where a frame of another website stands in the window."""
        x = y = 0.0
        while sid != tab.sid:
            kid = tab.kids.get(sid)
            if kid is None:
                raise Refusal("The frame it was in is gone. Look again.")
            bid = self._call("DOM.getFrameOwner", {"frameId": kid["frame"]}, kid["parent"], wait=5)["backendNodeId"]
            quad = self._call("DOM.getBoxModel", {"backendNodeId": bid}, kid["parent"], wait=5)["model"]["content"]
            x, y, sid = x + quad[0], y + quad[1], kid["parent"]
        return x, y

    def _point(self, tab: Tab, ref: str, thing: Thing) -> tuple[float, float]:
        """A spot where a press lands on this thing and on nothing that lies over it."""
        with contextlib.suppress(Wrong):
            self._call("DOM.scrollIntoViewIfNeeded", {"backendNodeId": thing.bid}, thing.sid, wait=5)
        dx, dy = self._offset(tab, thing.sid)
        try:
            quads = self._call("DOM.getContentQuads", {"backendNodeId": thing.bid}, thing.sid, wait=5)["quads"]
        except Wrong:
            quads = []
        over = 0
        for q in quads[:4]:
            left, right, top, bottom = min(q[::2]), max(q[::2]), min(q[1::2]), max(q[1::2])
            if right - left < 1 or bottom - top < 1:
                continue
            for fx, fy in ((0.5, 0.5), (0.2, 0.5), (0.8, 0.5), (0.5, 0.2), (0.5, 0.8)):
                x, y = left + (right - left) * fx, top + (bottom - top) * fy
                if not (0 <= x + dx < WIDTH and 0 <= y + dy < HEIGHT):
                    continue
                if self._lands(tab, thing, x, y, dx, dy):
                    return x + dx, y + dy
                over = over or self._over(tab, x + dx, y + dy)
        if over:
            raise Refusal(f"Something lies over {ref}, so a press would land on that instead{self._what_is(tab, over)}. Nothing was pressed. Close it first.")
        raise Refusal(f"{ref} cannot be reached on the page as it is now. Nothing was pressed. Look again.")

    def _lands(self, tab: Tab, thing: Thing, x: float, y: float, dx: float, dy: float) -> bool:
        try:
            hit = self._call("DOM.getNodeForLocation", {"x": int(x), "y": int(y), "ignorePointerEventsNone": True}, thing.sid, wait=5)
            if hit["backendNodeId"] != thing.bid and not self._on(thing.sid, thing.frame, thing.bid, _HIT, node=hit["backendNodeId"]):
                return False
            if thing.sid != tab.sid:  # the page around the frame may have put something over it
                top = self._call("DOM.getNodeForLocation", {"x": int(x + dx), "y": int(y + dy), "ignorePointerEventsNone": True}, tab.sid, wait=5)
                name = self._call("DOM.describeNode", {"backendNodeId": top["backendNodeId"]}, tab.sid, wait=5)["node"]["nodeName"]
                return name in {"IFRAME", "FRAME"}
            return True
        except (Wrong, KeyError):
            return False

    def _over(self, tab: Tab, x: float, y: float) -> int:
        with contextlib.suppress(Wrong, KeyError):
            return int(self._call("DOM.getNodeForLocation", {"x": int(x), "y": int(y), "ignorePointerEventsNone": True}, tab.sid, wait=5)["backendNodeId"])
        return 0

    def _what_is(self, tab: Tab, bid: int) -> str:
        with contextlib.suppress(Wrong, Slow, KeyError):
            words = clean(self.hide(str(self._on(tab.sid, tab.id, bid, "function () { return (this.closest('[role=dialog],dialog') || this).innerText || this.getAttribute?.('aria-label') || ''; }") or "")), 80)
            return f' ("{words}")' if words else ""
        return ""

    def _click(self, tab: Tab, x: float, y: float, times: int = 1, *, taken: bool = False) -> None:
        """``taken`` waits until the page has dealt with it. A question the page asks then stands in the way, so not for long."""
        self._call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, tab.sid)
        for n in range(1, times + 1):
            self._cast("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": n}, tab.sid)
            up = {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": n}
            if taken and n == times:
                with contextlib.suppress(Wrong, Slow):
                    self._call("Input.dispatchMouseEvent", up, tab.sid, wait=2)
            else:
                self._cast("Input.dispatchMouseEvent", up, tab.sid)
        time.sleep(0.05)

    def _key(self, tab: Tab, name: str, *, shift: bool = False, ctrl: bool = False) -> None:
        code, text = KEYS[name]
        base = {"key": " " if name == "Space" else name, "code": name, "windowsVirtualKeyCode": code, "modifiers": (8 if shift else 0) | (2 if ctrl else 0)}
        self._cast("Input.dispatchKeyEvent", {"type": "keyDown" if text else "rawKeyDown", **base, **({"text": text} if text else {})}, tab.sid)
        self._cast("Input.dispatchKeyEvent", {"type": "keyUp", **base}, tab.sid)
        time.sleep(0.03)

    def _combo(self, tab: Tab, letter: str) -> None:
        base = {"key": letter, "code": f"Key{letter.upper()}", "windowsVirtualKeyCode": ord(letter.upper()), "modifiers": 2}
        commands = {"a": ["selectAll"], "z": ["undo"]}[letter]
        self._cast("Input.dispatchKeyEvent", {"type": "rawKeyDown", **base, "commands": commands}, tab.sid)
        self._cast("Input.dispatchKeyEvent", {"type": "keyUp", **base}, tab.sid)

    def _busy(self, tab: Tab) -> bool:
        now = time.monotonic()
        held = {h.network for h in self.held.values() if h.state == "open"}
        return tab.loading or any(now - at < 8 for n, at in list(tab.flying.items()) if n not in held)

    def _settle(self, tab: Tab, most: float = 4.0) -> None:
        """Until the page has done what it does after a press: opened, loaded, stood still for a moment."""
        begin = time.monotonic()
        time.sleep(0.12)
        size, still = -1, 0
        while time.monotonic() - begin < (15.0 if tab.loading else most):
            here = self.tabs.get(self.active) or tab
            if here.id != tab.id:
                tab, size = here, -1
            if any(h.state == "open" and h.tab == tab.id and h.kind == "Document" for h in self.held.values()):
                return
            if self.dialog is not None or tab.dead:
                return
            if self._busy(tab):
                still = 0
                time.sleep(0.08)
                continue
            try:
                now = int(self._call("Runtime.evaluate", {"expression": "document.getElementsByTagName('*').length * 7919 + (document.body ? document.body.textContent.length : 0)", "returnByValue": True}, tab.sid, wait=4)["result"].get("value") or 0)
            except (Wrong, Slow, Lost):
                now = -1
            still = still + 1 if now == size else 0
            size = now
            if still >= 2:
                break
            time.sleep(0.1)
        self._agree(tab)

    def _agree(self, tab: Tab) -> None:
        """The address of a tab as the browser has it. Usually we were told already; a word that got lost is made good here."""
        try:
            frame = self._call("Page.getFrameTree", {}, tab.sid, wait=3)["frameTree"]["frame"]
        except (Wrong, Slow, Lost):
            return
        with self._lock:
            if tab.id in self.tabs and frame.get("loaderId") != tab.loader and (tab.loader or frame.get("url") != tab.url):
                self._page_event(tab, "Page.frameNavigated", {"frame": frame}, tab.sid)

    # each step, by its name

    def _do_open(self, tab: Tab, step: Mapping[str, Any]) -> str:
        url = self._address(step.get("url"))
        with self._lock:
            tab.press_at, tab.typed, tab.failed = 0.0, [], ""
            tab.press, tab.arm = "opening an address", None
        if word := gate.words_of(url):
            tab.press_at, tab.arm = time.monotonic(), ({"why": f'It opens an address that says "{word}".', "url": url.split("?")[0].split("#")[0]})
            tab.on_page = {}
        elif own := clean(step.get("own"), 200):  # Crew found something of the company's own in this address
            tab.press_at, tab.arm, tab.on_page = time.monotonic(), {"why": own, "url": url.split("?")[0].split("#")[0]}, {}
        self._go(tab, url)
        if self._stuck(tab):
            return "The page is not open yet."
        return "The page did not open." if tab.failed else f"Opened {clean(self._safe_url(tab.url), 200)}."

    def _do_drop(self, tab: Tab, step: Mapping[str, Any]) -> str:
        h = self.held.get(str(step.get("hold") or ""))
        if h is None or h.state != "open":
            raise Refusal("That is not waiting any more.")
        self.drop(h.id)
        self._settle(tab, 1.5)
        return f"Let go of {h.id}. It was not sent."

    def _address(self, raw: Any) -> str:
        url = clean(raw, 2000)
        if not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) or re.match(r"[^/:]+:\d+(?:/|$)", url):
            url = "https://" + url.lstrip("/")
        try:
            parts = urlsplit(url)
            host, _port = parts.hostname or "", parts.port
        except ValueError:
            raise Refusal("That is not an address of a website.") from None
        if parts.scheme.lower() not in {"http", "https"}:
            raise Refusal("Only addresses that begin with http:// or https:// can be opened.")
        if parts.username is not None or not host:
            raise Refusal("That is not an address of a website.")
        if (why := refuse_host(host)) and host not in self.known_hosts:
            raise Refusal(WHY[why])
        return url

    def _go(self, tab: Tab, url: str) -> None:
        if h := self._stuck(tab):
            self.drop(h.id)
        # A page answers in the order it was asked, so after this it tells where it goes. Without it the first page
        # of a browser that just started opened untold, and a yes was asked for without the name of the website.
        if self.dialog is None and not tab.dead:
            with contextlib.suppress(Wrong, Slow):
                self._call("Page.getFrameTree", {}, tab.sid, wait=10)
        before, tab.loading, tab.failed = tab.loads, True, ""
        self._cast("Page.navigate", {"url": url}, tab.sid)
        if not self._until(lambda: tab.loads != before or not tab.loading or self._stuck(tab) or tab.dead, 25):
            tab.loading = False
            self._cast("Page.stopLoading", {}, tab.sid)
            tab.said.append("It took longer than 25 seconds and was stopped.")
        self._settle(tab)

    def _navigate(self, tab: Tab, what: str, step: Mapping[str, Any]) -> str:
        if what == "open":
            self._go(tab, self._address(step.get("url")))
        elif what == "reload":
            self._go(tab, tab.url)
        elif what in {"back", "forward"}:
            history = self._call("Page.getNavigationHistory", {}, tab.sid)
            at = history["currentIndex"] + (1 if what == "forward" else -1)
            if not 0 <= at < len(history["entries"]) or (at == 0 and history["entries"][0]["url"] == "about:blank"):
                raise Refusal("There is no page there.")
            tab.loading = True
            self._cast("Page.navigateToHistoryEntry", {"entryId": history["entries"][at]["id"]}, tab.sid)
            time.sleep(0.2)
            tab.loading = tab.loading and self._until(lambda: not tab.loading, 1.0) is False
            self._settle(tab)
        elif what == "new":
            self._call("Target.createTarget", {"url": "about:blank"})
            self._settle(self._tab(), 1)
        else:
            n = int(_number(step.get("n"), 99))
            if not 1 <= n <= len(self.order):
                raise Refusal(f"There is no tab {n}. There {'is one' if len(self.order) == 1 else f'are {len(self.order)}'}.")
            target = self.order[n - 1]
            if what == "tab":
                self.active = target
                self._cast("Page.bringToFront", {}, self.tabs[target].sid)
            else:
                self._close(self.tabs[target])
        return ""

    def _close(self, tab: Tab) -> None:
        """First to an empty page, under the eyes of the gate, and then away: a page that is closed gets no last word."""
        for h in [h for h in self.held.values() if h.tab == tab.id and h.state == "open"]:
            self.drop(h.id)
        if len(self.order) == 1:
            self._call("Target.createTarget", {"url": "about:blank"})
        with contextlib.suppress(Wrong, Slow, Lost):
            self._call("Page.navigate", {"url": "about:blank"}, tab.sid, wait=5)
            time.sleep(0.15)
        with contextlib.suppress(Wrong, Lost):
            self._call("Target.closeTarget", {"targetId": tab.id})
        self._until(lambda: tab.id not in self.tabs, 3)

    def _do_back(self, tab: Tab, step: Mapping[str, Any]) -> str:
        self._navigate(tab, "back", step)
        return "Went back."

    def _do_forward(self, tab: Tab, step: Mapping[str, Any]) -> str:
        self._navigate(tab, "forward", step)
        return "Went forward."

    def _do_reload(self, tab: Tab, step: Mapping[str, Any]) -> str:
        self._navigate(tab, "reload", step)
        return "Opened the page again."

    def _do_tab(self, tab: Tab, step: Mapping[str, Any]) -> str:
        self._navigate(tab, "tab", step)
        return f"You are on tab {step.get('n')} now."

    def _do_close(self, tab: Tab, step: Mapping[str, Any]) -> str:
        n = step.get("n") or self.order.index(tab.id) + 1
        self._navigate(tab, "close", {"n": n})
        return f"Closed tab {n}."

    def _arm(self, thing: Thing, name: str, *, enter: bool = False) -> dict[str, Any] | None:
        """Whether a press on this does something although the browser would only open an address. ``enter`` in a box presses the button of its form."""
        about = self._on(thing.sid, thing.frame, thing.bid, _FORM) or {}
        form, word = about.get("form"), gate.press_word(name)
        if enter and thing.kind in look.FILLS | {"choice"}:
            word = ""
        if form and (form["submits"] or (enter and thing.kind in look.FILLS)) and form["method"] not in {"post", "dialog"}:
            to = form["action"].split("?")[0].split("#")[0]
            if hit := gate.words_of(form["action"]) or word:
                return {"why": f'It is a form, and it says "{hit}".', "url": to}
            if not gate.is_search(form):
                return {"why": "It is a form that sends what is written in it as a part of the address.", "url": to}
            return None
        if about.get("link", "").startswith("http"):
            to = about["link"]
            if hit := word or gate.words_of(to):
                return {"why": f'It says "{hit}".', "url": to.split("?")[0].split("#")[0]}
            return None
        return {"why": f'The button says "{word}".', "url": ""} if word else None

    def _do_press(self, tab: Tab, step: Mapping[str, Any]) -> str:
        ref, thing = self._thing(tab, step)
        if thing.kind == "file box":
            raise Refusal('Give it a file with {"do": "upload", "ref": "' + ref + '", "file": "name"}.')
        if thing.kind == "choice" and self._on(thing.sid, thing.frame, thing.bid, "function () { return this.tagName === 'SELECT'; }"):
            raise Refusal('Choose with {"do": "choose", "ref": "' + ref + '", "option": "..."}.')
        if re.match(r"(?!https?:|javascript:|about:|$)[a-z][a-z0-9+.-]*:", thing.url, re.I):
            raise Refusal(f"This link opens {clean(thing.url.split(':')[0], 20)}, which is not a web page.")
        arm = self._arm(thing, thing.name)
        x, y = self._point(tab, ref, thing)
        self._pressing(tab, thing.name or f"{thing.kind} without a name", arm)
        self._click(tab, x, y)
        self._settle(tab)
        return f'Pressed {ref} {thing.kind} "{self.hide(thing.name)}".'

    def _do_hover(self, tab: Tab, step: Mapping[str, Any]) -> str:
        ref, thing = self._thing(tab, step)
        x, y = self._point(tab, ref, thing)
        self._call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, tab.sid)
        self._settle(tab, 1.5)
        return f"The mouse is on {ref}."

    def _do_type(self, tab: Tab, step: Mapping[str, Any]) -> str:
        ref, thing = self._thing(tab, step)
        text = str(step.get("text") if step.get("text") is not None else "")[:20_000]
        if thing.secret or (thing.sid, thing.bid) in tab.secrets:
            raise Refusal(f"{ref} is for a password, a card or a code. Only the person fills that: ask them to take over this computer.")
        if thing.kind not in look.FILLS | {"choice"}:
            raise Refusal(f"{ref} is a {thing.kind}, and nothing can be typed there.")
        if look._CARD.search(text) and look.no_cards(text) != text:
            raise Refusal("That is the number of a card. Only the person types those.")
        about = self._on(thing.sid, thing.frame, thing.bid, _FORM) or {}
        if thing.kind in {"date box", "time box", "colour box"}:
            self._on(thing.sid, thing.frame, thing.bid, "function (v) { this.focus(); this.value = v; this.dispatchEvent(new Event('input', { bubbles: true })); this.dispatchEvent(new Event('change', { bubbles: true })); }", text)
        else:
            self._pressing(tab, f'typing in "{thing.name}"')
            self._call("DOM.focus", {"backendNodeId": thing.bid}, thing.sid, wait=5)
            if not self._on(thing.sid, thing.frame, thing.bid, _FOCUSED):
                raise Refusal(f"The page moved the cursor away from {ref}. Nothing was typed.")
            self._combo(tab, "a")
            self._key(tab, "Backspace")
            if not self._on(thing.sid, thing.frame, thing.bid, _FOCUSED):
                raise Refusal(f"The page moved the cursor away from {ref}. Nothing was typed.")
            if text:
                self._call("Input.insertText", {"text": text}, tab.sid)
        form = about.get("form") or {}
        me = {"name": "", "label": thing.name, "type": "search" if thing.kind == "search box" else "text"}
        if len(text.strip()) >= 4 and (step.get("own") or not (thing.kind == "search box" or gate.is_search({"fields": [me]}) or (form and form["method"] != "post" and gate.is_search(form)))):
            with self._lock:
                tab.typed.append(text.strip())
        now = self._on(thing.sid, thing.frame, thing.bid, "function () { return 'value' in this ? String(this.value) : this.innerText; }")
        did = f'Wrote in {ref} "{self.hide(thing.name)}".'
        if clean(now) != clean(text) and not step.get("enter"):
            did += f' It now says "{clean(self.hide(look.no_cards(str(now))), 120)}", which is not the same.'
        if step.get("enter") is True:
            did += " " + self._enter(tab, thing)
        else:
            self._settle(tab, 1.5)
        return did

    def _frame_origin(self, sid: str, frame_id: str) -> tuple[str, str]:
        """The scheme and host of the document that owns ``frame_id`` right now, read fresh so a redirect since the look is seen."""
        try:
            tree = self._call("Page.getFrameTree", {}, sid, wait=5)["frameTree"]
        except (Wrong, Slow, Lost):
            return "", ""
        stack = [tree]
        while stack:
            node = stack.pop()
            frame = node["frame"]
            if frame["id"] == frame_id:
                parts = urlsplit(frame.get("url") or "")
                return parts.scheme.lower(), clean_host(parts.hostname or "")
            stack.extend(node.get("childFrames") or [])
        return "", ""

    def _do_fill_secret(self, tab: Tab, step: Mapping[str, Any]) -> str:
        """Fill a value Crew already approved, bound to the exact https host of the frame that holds it now.

        Never a Refusal: the helper is told only "filled" or "refused, because ...", the same two words Crew passes on.
        The value is covered the moment it arrives and is never put in a step, a log, an error, a trace or a file.
        """
        secret = str(step.get("value") if step.get("value") is not None else "")
        if secret:
            self.hidden.add(secret)
        try:
            site = clean_host(str(step.get("site") or ""))
            if not site:
                return "refused, because no site was given"
            if not secret:
                return "refused, because there is no value to type"
            ref, thing = self._thing(tab, step)
            if thing.kind not in look.FILLS:
                return f"refused, because {ref} is a {thing.kind}, and a value cannot be typed there"
            scheme, host = self._frame_origin(thing.sid, thing.frame)
            if scheme != "https":
                return f"refused, because the field is on {host or 'a page'} over {scheme or 'an unreadable scheme'}, not https"
            if host != site:
                return f"refused, because the field is on {host or 'a page with no address'}, not {site}"
        except Refusal as exc:
            return f"refused, because {exc}"
        tab.secrets.add((thing.sid, thing.bid))
        self._pressing(tab, f'filling "{thing.name}"')
        self._call("DOM.focus", {"backendNodeId": thing.bid}, thing.sid, wait=5)
        if not self._on(thing.sid, thing.frame, thing.bid, _FOCUSED):
            return "refused, because the page moved the cursor away from the field"
        self._combo(tab, "a")
        self._key(tab, "Backspace")
        if not self._on(thing.sid, thing.frame, thing.bid, _FOCUSED):
            return "refused, because the page moved the cursor away from the field"
        self._call("Input.insertText", {"text": secret}, tab.sid)
        self._settle(tab, 1.5)
        return "filled"

    def frame_host(self, step: Mapping[str, Any]) -> dict[str, Any]:
        """The scheme and host of the frame that holds the ref, and whether only a person can do this sign-in."""
        _ref, thing = self._thing(self._tab(), step)
        scheme, host = self._frame_origin(thing.sid, thing.frame)
        said = ""
        with contextlib.suppress(Wrong, Slow, Lost):
            said = str(self._on(thing.sid, thing.frame, thing.bid, "function () { return [this.name, this.id, this.getAttribute('aria-label'), this.getAttribute('autocomplete')].join(' '); }") or "").lower()
        captcha = "captcha" in said or host in {"challenges.cloudflare.com", "newassets.hcaptcha.com", "www.recaptcha.net"}
        passkey = said.split()[-1:] == ["webauthn"] and "username" not in said
        return {"host": host, "scheme": scheme, "kind": "captcha" if captcha else "passkey" if passkey else ""}

    def forget_site(self, site: str) -> dict[str, Any]:
        """Clear one host's sign-in (cookies and storage) from this profile, and nothing else."""
        host = clean_host(site)
        if not host:
            raise Refusal("Give the site whose sign-in should be forgotten.")
        if self.chrome is None:
            return {"ok": True}
        tab = next(iter(self.tabs.values()), None)
        if tab is not None:
            with contextlib.suppress(Wrong, Slow, Lost, KeyError):
                for cookie in self._call("Network.getCookies", {"urls": [f"https://{host}/", f"http://{host}/"]}, tab.sid, wait=10).get("cookies", []):
                    if cookie.get("domain", "").lstrip(".") == host:
                        with contextlib.suppress(Wrong, Slow, Lost):
                            self._call("Network.deleteCookies", {"name": cookie["name"], "domain": cookie["domain"], "path": cookie.get("path", "/")}, tab.sid, wait=5)
        for scheme in ("https", "http"):
            with contextlib.suppress(Wrong, Slow, Lost):
                self._call("Storage.clearDataForOrigin", {"origin": f"{scheme}://{host}", "storageTypes": "all"}, wait=10)
        return {"ok": True}

    def _enter(self, tab: Tab, thing: Thing) -> str:
        self._pressing(tab, f'Enter in "{thing.name}"', self._arm(thing, thing.name, enter=True))
        self._key(tab, "Enter")
        self._settle(tab)
        return "Pressed Enter."

    def _do_choose(self, tab: Tab, step: Mapping[str, Any]) -> str:
        ref, thing = self._thing(tab, step)
        if not self._on(thing.sid, thing.frame, thing.bid, "function () { return this.tagName === 'SELECT'; }"):
            raise Refusal(f"{ref} is not a plain list. Press it, look, and press the choice.")
        self._pressing(tab, f'choosing in "{thing.name}"')
        got = self._on(thing.sid, thing.frame, thing.bid, _CHOOSE, str(step.get("option") or ""))
        if not got or not got.get("ok"):
            raise Refusal(f"{'More than one choice fits' if got and got.get('many') else 'There is no such choice'}. There are: {', '.join(clean(o, 60) for o in (got or {}).get('options', []))}")
        self._settle(tab)
        return f'Chose "{clean(got["now"], 80)}" in {ref}.'

    def _do_key(self, tab: Tab, step: Mapping[str, Any]) -> str:
        name = str(step.get("key") or "")
        name = next((k for k in KEYS if k.lower() == name.lower()), "")
        if not name:
            raise Refusal(f"There are these keys: {', '.join(KEYS)}. For words use the step type.")
        self._pressing(tab, f"the key {name}")
        if name in {"Enter", "Space"}:
            with contextlib.suppress(Wrong, Slow, KeyError):
                got = self._call("Runtime.evaluate", {"expression": "(() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; })()", "contextId": self._world(tab.sid, tab.id)}, tab.sid, wait=4)["result"]
                if got.get("objectId"):
                    node = self._call("DOM.describeNode", {"objectId": got["objectId"]}, tab.sid, wait=4)["node"]
                    ax = self._call("Accessibility.getPartialAXTree", {"backendNodeId": node["backendNodeId"], "fetchRelatives": False}, tab.sid, wait=4)["nodes"][0]
                    here = Thing(tab.sid, node["backendNodeId"], look.KINDS.get(look._value(ax, "role"), "part"), clean(look._value(ax, "name"), look.NAME), tab.id)
                    self._pressing(tab, f'{name} on "{here.name}"', self._arm(here, here.name, enter=name == "Enter"))
        self._key(tab, name)
        self._settle(tab, 2.5)
        return f"Pressed the key {name}."

    def _do_scroll(self, tab: Tab, step: Mapping[str, Any]) -> str:
        if step.get("ref"):
            ref, thing = self._thing(tab, step)
            self._call("DOM.scrollIntoViewIfNeeded", {"backendNodeId": thing.bid}, thing.sid, wait=5)
            self._settle(tab, 1.5)
            return f"{ref} is on the screen now."
        to = str(step.get("to") or "down").lower()
        if to not in {"down", "up", "top", "bottom"}:
            raise Refusal("Scroll down, up, top or bottom.")
        self._pressing(tab, "scrolling")
        got = self._inside(tab.sid, tab.id, _SCROLL, to)
        self._settle(tab, 2.0)
        if not got or abs(got[0] - got[1]) < 1:
            return "The page does not go further." if got else "This page has nothing to scroll."
        return f"Scrolled. You are at {round(100 * got[1] / max(1, got[2]))}% of the page."

    def _do_wait(self, tab: Tab, step: Mapping[str, Any]) -> str:
        most = _number(step.get("seconds"), 20, 0) or (15 if step.get("text") else 2)
        text = clean(step.get("text"), 200)
        begin = time.monotonic()
        while time.monotonic() - begin < most:
            if self.mode == PERSON:
                break
            if text:
                with contextlib.suppress(Wrong, Slow):
                    if any(text.casefold() in clean(self._inside(sid, frame, "() => document.body ? document.body.innerText : ''", wait=4)).casefold() for sid, frame in self._frames(tab)):
                        return f'"{text}" is there after {time.monotonic() - begin:.0f} seconds.'
            time.sleep(0.25)
        return f'"{text}" did not come in {most:.0f} seconds.' if text else f"Waited {time.monotonic() - begin:.0f} seconds."

    def _do_upload(self, tab: Tab, step: Mapping[str, Any]) -> str:
        ref, thing = self._thing(tab, step)
        name = safe_name(step.get("file"))
        path = self.files / name
        if not name or not path.is_file() or path.is_symlink():
            raise Refusal(f"There is no file called {clean(step.get('file'), 80)!r} in the folder.")
        if thing.kind != "file box":
            raise Refusal(f"{ref} does not take a file.")
        self._pressing(tab, f'a file for "{thing.name}"')
        self._call("DOM.setFileInputFiles", {"files": [str(path)], "backendNodeId": thing.bid}, thing.sid)
        self._settle(tab)
        return f"Put {name} in {ref}. It has not been sent anywhere yet."

    def _do_save(self, tab: Tab, step: Mapping[str, Any]) -> str:
        name = safe_name(step.get("as") or "page.txt")
        ending = Path(name).suffix.lower()
        if ending == ".pdf":
            data = base64.b64decode(self._pdf(tab))
        elif ending in {".jpg", ".jpeg", ".png"}:
            data = self.picture(kind="png" if ending == ".png" else "jpeg", quality=80)
        elif ending in {".txt", ".md", ""}:
            name = name if ending else name + ".txt"
            reader = self._read(tab)
            data = (f"{clean(self._safe_url(tab.url), 2000)}\nread {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC\n\n" + "\n".join(re.sub(r"\[r\d+ ([^\]]*)\]", r"\1", re.sub(r"^r\d+ ", "", x.text)) for x in reader.lines)).encode()
        else:
            raise Refusal("A page can be saved as .txt, .pdf or .png. A file behind a link comes by pressing the link.")
        name = free_name(self.files, name)
        (self.files / name).write_bytes(data)
        return f"Saved the page in the folder as {name}."

    def _pdf(self, tab: Tab) -> str:
        if self._secret_filled(tab):
            raise Refusal("There is something in a password, card or code box on this page, so no copy of the page is made.")
        return str(self._call("Page.printToPDF", {"printBackground": True}, tab.sid, wait=60)["data"])

    # -- pictures and files

    def _secret_filled(self, tab: Tab) -> bool:
        try:
            return self._read(tab).filled
        except (Slow, KeyError, IndexError):
            return True

    def picture(self, *, kind: str = "jpeg", quality: int = 55) -> bytes:
        """The window as it is now. In a helper's hands what a secret box holds is covered first."""
        tab = self._tab()
        self._fit(tab)
        if self.mode == HELPER and tab.secrets:
            for sid, bid in list(tab.secrets):
                with contextlib.suppress(Wrong, Slow, Lost):
                    frame = next((f for s, f in self._frames(tab) if s == sid), tab.id)
                    self._on(sid, frame, bid, "function () { if (this.style) this.style.setProperty('-webkit-text-security', 'disc', 'important'); }")
        if self.mode == HELPER and self.hidden and self._shows_hidden(tab):
            raise Refusal("The page shows something a person typed in secret, so there is no picture of it.")
        args: dict[str, Any] = {"format": kind, "captureBeyondViewport": False, "optimizeForSpeed": True}
        if kind == "jpeg":
            args["quality"] = quality
        return base64.b64decode(self._call("Page.captureScreenshot", args, tab.sid, wait=8)["data"])

    def _shows_hidden(self, tab: Tab) -> bool:
        """Whether a page writes out what was typed into a secret box, as some do under "show"."""
        try:
            for sid, frame in self._frames(tab):
                said = str(self._inside(sid, frame, "() => { const out = [], walk = (r) => { for (const e of r.querySelectorAll('*')) { if (e.shadowRoot) walk(e.shadowRoot); if (e.matches('input,textarea') && e.type !== 'password') out.push(e.value); } }; walk(document); return (document.body ? document.body.innerText : '') + String.fromCharCode(10) + out.join(' '); }") or "")
                if self.hide(said) != said:
                    return True
        except (Wrong, Slow, Lost):
            return True
        return False

    def _downloading(self, p: Mapping[str, Any]) -> None:
        one = self.coming.get(p["guid"])
        if one is None:
            return
        here = self.tabs.get(self.active)
        came = self.home / "coming" / re.sub(r"[^A-Za-z0-9-]", "", p["guid"])
        if p["state"] == "inProgress" and max(p.get("totalBytes") or 0, p.get("receivedBytes") or 0) > MOST_DOWNLOAD:
            self._cast("Browser.cancelDownload", {"guid": p["guid"]})
            if here:
                here.said.append(f"{safe_name(one['name'])} is bigger than {MOST_DOWNLOAD // 1048576} MB, so it was not saved.")
        elif p["state"] == "completed":
            self.coming.pop(p["guid"])
            name = free_name(self.files, safe_name(one["name"]) or "file")
            with contextlib.suppress(OSError):
                data = came.read_bytes()
                (self.files / name).write_bytes(data)
                self.saved.append(f"{name} ({len(data):,} bytes)")
            came.unlink(missing_ok=True)
        elif p["state"] == "canceled":
            self.coming.pop(p["guid"], None)
            came.unlink(missing_ok=True)

    def state(self) -> dict[str, Any]:
        with self._lock:
            tab = self.tabs.get(self.active)
            return {
                "alive": self.alive, "mode": self.mode, "url": clean(self._safe_url(tab.url), 300) if tab else "", "title": tab.title if tab else "",
                "tabs": [{"n": n, "title": clean(self.hide(self.tabs[t].title), 60), "host": urlsplit(self.tabs[t].url).hostname or "", "here": t == self.active} for n, t in enumerate(self.order, 1)],
                "holds": [h.id for h in self.held.values() if h.state == "open"], "dialog": {k: self.dialog[k] for k in ("kind", "text", "value")} if self.dialog else None, "dropped": self.dropped,
                "sandbox": self.sandbox, "secret": bool(tab and tab.secrets), "size": list(self.size),
            }  # fmt: skip


Doc_ = look.Doc


def _site(url: str) -> str:
    """The website of an address, roughly: its last two names, or three where the ending has two parts, such as com.my."""
    host = (urlsplit(url).hostname or "").lower()
    names = host.split(".")
    if len(names) > 2 and len(names[-1]) == 2 and len(names[-2]) <= 3:
        return ".".join(names[-3:])
    return ".".join(names[-2:])


def _body(request: Mapping[str, Any]) -> tuple[bytes, bool]:
    """What a request takes along, and whether that is all of it."""
    entries = request.get("postDataEntries")
    if entries:
        return b"".join(base64.b64decode(e["bytes"]) for e in entries if e.get("bytes")), all(e.get("bytes") for e in entries)
    if request.get("postData") is not None:
        return request["postData"].encode("utf-8", "surrogatepass"), True
    return b"", not request.get("hasPostData")


def _number(value: Any, most: float, least: float = 0) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return least if least > 0 else 0
    return min(max(n, least), most) if n == n else least


def safe_name(raw: Any) -> str:
    """The name of a file and nothing else: no folders, no leading dot, no letters that hide."""
    name = re.sub(r'[\\/:*?"<>|]+', "-", clean(str(raw or "").replace("\\", "/").rsplit("/", 1)[-1])).strip(" .-")
    stem, dot, ending = name.rpartition(".")
    name = f"{stem[:90]}.{ending[:10]}" if dot else name[:100]
    return name.lstrip("._- ")


def free_name(folder: Path, name: str) -> str:
    """``name``, or the same with a number when there is one already."""
    path, n = folder / name, 2
    while path.exists() or path.is_symlink():
        path = folder / f"{Path(name).stem} {n}{Path(name).suffix}"
        n += 1
    return path.name


__all__ = ["Browser", "Held", "Line", "Refusal", "free_name", "safe_name"]
