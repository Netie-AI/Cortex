"""Work map: with a person's agreement, learn the shape of their work.

No recorder lives here. The person exports ActivityWatch themselves and runs a
small file-listing script themselves; this module filters what they hand over,
stores the little that is left, and finds jobs that repeat.

Order matters: every privacy rule runs in :func:`_clean_activity` or
:func:`_clean_files`, before a single row reaches SQLite. Window titles are
never stored, only a file name found in one. No model is called.

Two lists decide. The block list (passwords, banking, personal chat, the person's
own words) always wins. After it, only known work apps and sites, and those the
person ticked as work, are kept. Everything else is only counted, as "Other app"
or "Other website": a block list can never name every bank and every chat app.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
import unicodedata
import uuid
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

MAX_DAYS = 31
MAX_IMPORT = 50 * 1024 * 1024
AWAY_S = 600  # a break longer than this starts a new sitting
GLANCE_S = 10  # shorter visits are not steps
NEAR_S = 1800  # a step belongs to a job only this close to the job's file
MIN_DAYS = 3
MAP_FILES = 500
DEFAULT_TZ = "Asia/Singapore"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class WorkMapError(ValueError):
    """A refusal, in a sentence the person can read. ``status`` is for HTTP."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


# -- privacy rules ---------------------------------------------------------

# Compared against the app name with everything but letters and digits removed.
# Long names match anywhere in it, names under 6 letters only as the whole name.
PASSWORD_APPS = (
    "1password", "bitwarden", "keepass", "lastpass", "dashlane", "keeperpassword", "enpass", "nordpass",
    "roboform", "protonpass", "passwordsafe", "keychain", "credentialmanager", "authy",
    "authenticator",
)
PERSONAL_CHAT_APPS = (
    "whatsapp", "telegram", "wechat", "weixin", "signal", "messenger", "line", "viber",
    "discord", "instagram", "facebook", "snapchat", "kakaotalk", "imessage", "messages",
    "skype", "qq", "zalo", "phonelink", "yourphone", "phoneexperiencehost",
)
# Work chat and mail: the app and its minutes only.
WORK_CHAT_APPS = (
    "outlook", "olk", "hxoutlook", "thunderbird", "mail", "applemail", "msteams", "teams",
    "microsoftteams", "slack", "zoom", "welink", "lark", "feishu", "dingtalk", "wxwork", "wecom",
    "webex", "foxmail", "mattermost", "rocketchat", "googlechat", "spark", "airmail", "mailspring",
    "emclient", "element",
)
BROWSERS = (
    "chrome", "chromium", "msedge", "edge", "microsoftedge", "firefox", "brave", "opera",
    "vivaldi", "safari", "iexplore", "arc", "waterfox", "librewolf", "torbrowser", "zen",
)
LOCK_APPS = ("lockapp", "logonui", "loginwindow", "screensaver", "screensaverengine")
PERSONAL_CHAT_HOSTS = (
    "whatsapp.com", "telegram.org", "wechat.com", "weixin.qq.com", "messenger.com",
    "facebook.com", "instagram.com", "discord.com", "line.me", "viber.com", "signal.org",
    "snapchat.com", "skype.com",
)
WORK_CHAT_HOSTS = (
    "mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com",
    "outlook.cloud.microsoft", "teams.microsoft.com", "teams.cloud.microsoft", "slack.com",
    "chat.google.com", "mail.yahoo.com", "mail.zoho.com",
)
OTHER_APP = "Other app"
OTHER_SITE = "Other website"
# Kept by name without asking. Whole names only: "mynotepaddiary" is not notepad.
WORK_APPS = frozenset(
    (
        *WORK_CHAT_APPS, *BROWSERS,
        # the names these programs use on Windows and Mac, and the ones we show
        "googlechrome", "bravebrowser", "mozillafirefox", "zoomus", "excel", "microsoftexcel", "powerpnt",
        "powerpoint", "microsoftpowerpoint", "winword", "word", "microsoftword", "microsoftoutlook",
        "msaccess", "mspub", "visio", "winproj", "onenote", "microsoftonenote", "pbidesktop",
        "acrobat", "acrord32", "foxitpdfreader", "foxitreader", "sumatrapdf", "explorer", "fileexplorer",
        "finder", "notepad", "textedit", "wordpad", "calc", "calculator", "calculatorapp",
        "wps", "et", "wpp", "soffice", "sofficebin", "scalc", "swriter", "simpress", "numbers", "pages", "keynote",
        "code", "visualstudiocode", "cursor", "devenv", "pycharm64", "idea64", "sublimetext", "windowsterminal",
        "powershell", "cmd", "terminal", "ssms", "dbeaver", "tableau", "saplogon", "sapgui", "autocount",
        "sqlacc", "ubs", "quickbooks", "qbw32", "acad", "autocad", "sldworks", "sketchup", "revit",
        "photoshop", "illustrator", "indesign", "figma",
    )
)
WORK_HOSTS = (
    "mail.google.com", "outlook.office.com", "outlook.office365.com", "outlook.cloud.microsoft",
    "teams.microsoft.com", "teams.cloud.microsoft", "slack.com", "chat.google.com", "mail.zoho.com",
    "docs.google.com", "drive.google.com", "sheets.google.com", "calendar.google.com", "meet.google.com",
    "office.com", "microsoft365.com", "cloud.microsoft", "sharepoint.com", "powerbi.com", "dynamics.com",
    "zoom.us", "github.com", "gitlab.com", "atlassian.net", "bitbucket.org", "salesforce.com", "force.com",
    "hubspot.com", "zoho.com", "zendesk.com", "freshdesk.com", "xero.com", "quickbooks.intuit.com",
    "odoo.com", "netsuite.com", "monday.com", "asana.com", "trello.com", "clickup.com", "airtable.com",
    "smartsheet.com", "figma.com", "admin.shopify.com", "sellercentral.amazon.com",
)
_WIDE_SITE = re.compile(r"(?:com|co|org|net|gov|edu|ac)\.[a-z]{2}")
PRIVATE_WINDOW = re.compile(
    r"incognito|inprivate|private browsing|private window|private tab"
    "|\u9690\u8eab|\u65e0\u75d5"
)
PASSWORD_WORDS = re.compile(
    r"passw(?:or)?d|passcode|passphrase|recovery code|\.kdbx?\b|\.pem\b|\.pfx\b|\.ppk\b"
    r"|(?<![a-z])(?:otp|2fa|id_rsa)(?![a-z])|\u5bc6\u7801"
)
MONEY_HEALTH_WORDS = re.compile(
    r"bank|paypal|paynow|duitnow|credit.?card|payslip|salary|mortgage|income.?tax"
    r"|medical|medicine|hospital|clinic|health|doctor|therap|psych|cancer|pregnan|diagnos"
    r"|prescription|patient|insurance|nric|mykad|passport"
    r"|cimb|hong.?leong|(?<![a-z])(?:dbs|posb|ocbc|uob|rhb|hsbc|gxs|hiv|mri|loan)(?![a-z])"
    "|\u94f6\u884c|\u533b\u9662|\u75c5\u5386|\u5de5\u8d44|\u4fdd\u9669|\u8bca\u6240"
)

_FRIENDLY = {
    "excel": "Excel", "microsoftexcel": "Excel", "powerpnt": "PowerPoint",
    "microsoftpowerpoint": "PowerPoint", "winword": "Word", "microsoftword": "Word",
    "outlook": "Outlook", "olk": "Outlook", "hxoutlook": "Outlook", "microsoftoutlook": "Outlook",
    "chrome": "Chrome", "googlechrome": "Chrome", "msedge": "Edge", "microsoftedge": "Edge",
    "firefox": "Firefox", "msteams": "Teams", "microsoftteams": "Teams", "acrord32": "Acrobat",
    "acrobat": "Acrobat", "explorer": "File Explorer",
}
# Office hides the extension when Windows does, so it is put back.
_OFFICE_EXT = {"Excel": "xlsx", "PowerPoint": "pptx", "Word": "docx"}
_EXT = (
    "xlsx|xlsm|xlsb|xls|csv|tsv|pptx|pptm|ppt|docx|docm|doc|pdf|txt|md|rtf|odt|ods|odp|json|xml"
    "|html|py|sql|ipynb|js|ts|ps1|r|dwg|dxf|psd|ai|indd|png|jpg|jpeg|svg|zip|mpp|vsdx|one|pbix"
    "|accdb|mdb|log|yaml|yml|key|numbers|pages"
)
_FILE_IN_TITLE = re.compile(
    rf"([^\\/:*?\"<>|\r\n\t]{{1,150}}\.(?:{_EXT}))(?![\w])", re.IGNORECASE
)
_PATH_IN_TITLE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|(?<!\S)/(?=\w))[^*?\"<>|\r\n\t]+")
_OFFICE_TAIL = re.compile(
    r"\s+-\s+(?:Microsoft\s+)?(?:Excel|PowerPoint|Word)\b.*$", re.IGNORECASE
)
_OFFICE_NOISE = re.compile(
    r"\s+-\s+(?:saved|saving|read-only|autorecovered|compatibility mode|protected view"
    r"|last modified|upload pending|repaired)\b.*$|\s*\[[^\]]*\]\s*$"
    r"|\s+-\s+autorecovered.*$",
    re.IGNORECASE,
)


def fold(text: str) -> str:
    """Lower case, one form for look-alike letters, no hidden characters."""
    if text.isascii():
        return text.lower()
    flat = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in flat if unicodedata.category(c) != "Cf")


@lru_cache(maxsize=4096)
def _app_key(app: str) -> str:
    base = re.split(r"[\\/]", fold(app))[-1]
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\.(exe|app)$", "", base))


@lru_cache(maxsize=16384)
def _is(app: str, names: tuple[str, ...]) -> bool:
    key = _app_key(app)
    return any(key == n or (len(n) >= 6 and n in key) for n in names)


def _friendly(app: str) -> str:
    base = re.split(r"[\\/]", unicodedata.normalize("NFKC", app))[-1]
    base = "".join(c for c in base if unicodedata.category(c)[0] != "C").strip()
    return _FRIENDLY.get(_app_key(app)) or re.sub(r"\.(exe|app)$", "", base, flags=re.I)[:80]


def _work_app(app: str, ticked: Iterable[str]) -> bool:
    """A known work app by its whole name, or one the person ticked."""
    name = _friendly(app)
    # A name with other letters around it is another app, and would be stored as it is.
    if name.isascii() and _app_key(name) in WORK_APPS:
        return True
    return fold(name) in {fold(_friendly(t)) for t in ticked}


@lru_cache(maxsize=16384)
def _host_in(host: str, names: tuple[str, ...]) -> bool:
    return any(host == n or host.endswith("." + n) for n in names)


def _own_words(words: Iterable[str]) -> re.Pattern[str] | None:
    """The person's own list. Up to 3 letters must stand alone ("hr" is in "chrome")."""
    parts = []
    for word in sorted({fold(w).strip() for w in words} - {""}):
        safe = re.escape(word)
        short = len(word) <= 3 and word.isascii()
        parts.append(rf"(?<![a-z0-9]){safe}(?![a-z0-9])" if short else safe)
    return re.compile("|".join(parts)) if parts else None


def _word_rule(own: re.Pattern[str] | None, *texts: str) -> str:
    """The rule that forbids this text, or ''. Runs on the raw text."""
    text = fold("\n".join(texts))
    if own and own.search(text):
        return "on your do-not-record list"
    if PASSWORD_WORDS.search(text):
        return "passwords"
    if MONEY_HEALTH_WORDS.search(text):
        return "banking or health"
    return ""


def _app_rule(app: str) -> str:
    if _is(app, LOCK_APPS):
        return "screen locked"
    if _is(app, PASSWORD_APPS):
        return "passwords"
    # Work chat is asked first: "messages" must not swallow a work app.
    if not _is(app, WORK_CHAT_APPS) and _is(app, PERSONAL_CHAT_APPS):
        return "personal chat"
    return ""


def _norm_path(path: str) -> str:
    return re.sub(r"/+", "/", fold(path).replace("\\", "/")).rstrip("/")


def _under(path: str, folders: Iterable[str]) -> str:
    """The agreed folder that holds this path, or ''."""
    flat = _norm_path(path)
    if ".." in flat.split("/"):
        return ""
    best = ""
    for folder in folders:
        root = _norm_path(folder)
        if root and flat.startswith(root + "/") and len(folder) > len(best):
            best = folder
    return best


def file_in_title(app: str, title: str) -> str:
    """The file name in a window title, or ''. The rest of the title is dropped."""
    if hit := _FILE_IN_TITLE.search(title):
        name = hit.group(1)
        name = name.rsplit("[", 1)[-1] if "]" not in name else name
        return re.sub(r"^[^\w(]+", "", name).strip()
    ext = _OFFICE_EXT.get(app)
    if ext and _OFFICE_TAIL.search(title):
        stem = _OFFICE_TAIL.sub("", title)
        stem = re.sub(r"^[^\w(]+", "", _OFFICE_NOISE.sub("", stem)).strip()
        if stem and not re.search(r"[\\/:*?\"<>|@]", stem):
            return f"{stem[:150]}.{ext}"
    return ""


# -- reading what the person hands over ------------------------------------


def _epoch(raw: Any) -> float:
    if not isinstance(raw, str):
        raise ValueError("no time")
    when = datetime.fromisoformat(raw.strip().replace("Z", "+00:00").replace("z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def _load(body: bytes) -> Any:
    if len(body) > MAX_IMPORT:
        raise WorkMapError("This file is too big. The limit is 50 MB.", 413)
    try:
        return json.loads(body.decode(json.detect_encoding(body), "replace").lstrip("\ufeff"))
    except (ValueError, RecursionError) as exc:
        raise WorkMapError("This file is not readable JSON. Nothing was stored.") from exc


def _buckets(data: Any) -> Iterator[tuple[str, list[Any]]]:
    found = data.get("buckets") if isinstance(data, dict) else None
    if isinstance(found, dict):
        items = [(str(k), v) for k, v in found.items()]
    elif isinstance(found, list):
        items = [(str(b.get("id")) if isinstance(b, dict) else "", b) for b in found]
    else:
        raise WorkMapError(
            "This does not look like an ActivityWatch export. In ActivityWatch open Raw Data and "
            "choose 'Export all buckets as JSON'."
        )
    for name, bucket in items:
        if not isinstance(bucket, dict) or not isinstance(bucket.get("events"), list):
            continue
        kind = str(bucket.get("type") or "")
        if kind == "currentwindow" or (not kind and name.startswith("aw-watcher-window")):
            yield "window", bucket["events"]
        elif kind == "afkstatus" or (not kind and name.startswith("aw-watcher-afk")):
            yield "away", bucket["events"]
        elif kind == "web.tab.current" or (not kind and name.startswith("aw-watcher-web")):
            yield "web", bucket["events"]
        else:
            yield "other", bucket["events"]


class Row(NamedTuple):
    kind: str  # window | web | file
    ts: float  # for a file: when it was last changed
    seconds: float
    app: str
    file: str
    path: str
    host: str
    size: int


class _Spans:
    """Merged time spans, for 'does this touch one of those'."""

    def __init__(self, spans: Iterable[tuple[float, float]]) -> None:
        self.spans: list[tuple[float, float]] = []
        for a, b in sorted(spans):
            if self.spans and a <= self.spans[-1][1]:
                self.spans[-1] = (self.spans[-1][0], max(b, self.spans[-1][1]))
            else:
                self.spans.append((a, b))
        self.starts = [a for a, _ in self.spans]

    def touching(self, a: float, b: float) -> list[tuple[float, float]]:
        hi = bisect_right(self.starts, b)
        lo = max(0, bisect_right(self.starts, a) - 1)
        return [s for s in self.spans[lo:hi] if s[1] >= a]

    def left_over(self, a: float, b: float) -> list[tuple[float, float]]:
        out = []
        for s, e in self.touching(a, b):
            if s > a:
                out.append((a, s))
            a = max(a, e)
        if a < b or not out and not self.touching(a, b):
            out.append((a, b))
        return out


def _site(raw: str) -> str:
    """The host of an address the person typed or ticked."""
    text = raw.strip().lower()
    try:
        host = (urlsplit(text if "://" in text else "//" + text).hostname or "").strip(".")
    except ValueError:
        host = ""
    host = host.removeprefix("www.")
    if "." not in host or re.search(r"[\s*]", host) or _WIDE_SITE.fullmatch(host):
        raise WorkMapError(f"'{raw[:60]}' is not one web site. Please give it like orders.example.com.")
    return host


def _work_lists(apps: Any, sites: Any) -> tuple[list[str], list[str]]:
    """What the person ticked as work. The block list cannot be ticked away."""
    names = _words(apps, "Work apps")
    hosts = list(dict.fromkeys(_site(s) for s in _words(sites, "Work web sites")))
    for name in names:
        if not _friendly(name) or _app_rule(name) or _word_rule(None, name):
            raise WorkMapError(f"'{name[:60]}' is on the list of things that are never kept.")
        if _app_key(name) == "applicationframehost":
            raise WorkMapError("Windows gives that name to many different apps, so it cannot be ticked.")
    for host in hosts:
        if _host_in(host, PERSONAL_CHAT_HOSTS) or _word_rule(None, host):
            raise WorkMapError(f"'{host[:60]}' is on the list of things that are never kept.")
    return names, hosts


def _overlap(spans: _Spans, a: float, b: float) -> float:
    return sum(min(b, e) - max(a, s) for s, e in spans.touching(a, b))


def _clean_activity(
    data: Any, person: dict[str, Any], dropped: Counter[str], others: Counter[tuple[str, str]]
) -> list[Row]:
    """``others`` gets the seconds of apps and sites we do not know. It is never stored."""
    sites = (*WORK_HOSTS, *person["work_sites"])
    own = _own_words(person["excluded"])
    first, last = _window(person)
    paused = _Spans((a, b or math.inf) for a, b in person["pauses"])
    events: dict[str, list[tuple[float, float, dict[str, Any]]]] = defaultdict(list)
    for kind, raw_events in _buckets(data):
        if kind == "other":
            dropped["not a kind we use"] += len(raw_events)
            continue
        for ev in raw_events:
            try:
                ts, secs, info = _epoch(ev["timestamp"]), float(ev.get("duration") or 0), ev["data"]
                if not isinstance(info, dict) or not 0 <= secs <= 86400:
                    raise ValueError("bad event")
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                dropped["could not be read"] += 1
                continue
            events[kind].append((ts, secs, info))

    # Away time only decides where a sitting ends. It is used here and forgotten.
    away = _Spans(
        (ts, ts + secs)
        for ts, secs, info in events["away"]
        if info.get("status") == "afk" and secs > AWAY_S
    )
    if events["away"]:
        dropped["used once, not stored"] += len(events["away"])

    def outside(ts: float, secs: float) -> str:
        if ts < first or ts >= last:
            return "outside the agreed dates"
        return "while paused" if paused.touching(ts, ts + secs) else ""

    rows: list[Row] = []
    hidden: dict[str, list[tuple[float, float]]] = defaultdict(list)
    unknown: list[tuple[float, float]] = []

    @lru_cache(maxsize=65536)
    def judge_web(url: str, title: str) -> tuple[str, str]:
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").rstrip(".")
        except ValueError:
            return "could not be read", ""
        if parts.scheme.lower() not in {"http", "https"} or not host:
            return "not a web page", ""
        if _host_in(host, PERSONAL_CHAT_HOSTS):
            return "personal chat", ""
        if PRIVATE_WINDOW.search(fold(title)):
            return "private window", ""
        return _word_rule(own, url, title), host[:200]

    for ts, secs, info in events["web"]:
        # Anything but a plain "false" (or no such field) counts as private.
        if info.get("incognito") not in (False, None):
            why, host = "private window", ""
        else:
            why, host = judge_web(str(info.get("url") or ""), str(info.get("title") or ""))
        if why and why != "not a web page":
            hidden[why].append((ts, ts + secs))
        why = why or outside(ts, secs)
        if not why and not _host_in(host, sites):
            why = OTHER_SITE
            others[(why, host)] += secs
            unknown.append((ts, ts + secs))
        if why:
            dropped[why] += 1
        else:
            rows.append(Row("web", ts, secs, "Web", "", "", host, 0))
    unknown_spans = _Spans(unknown)
    hidden_spans = {why: _Spans(spans) for why, spans in hidden.items()}

    @lru_cache(maxsize=65536)
    def judge_window(app: str, title: str) -> tuple[str, str, str, bool]:
        browser = _is(app, BROWSERS)
        why = _app_rule(app)
        if not why and PRIVATE_WINDOW.search(fold(title)):
            why = "private window"
        why = why or _word_rule(own, app, title)
        if why:
            return why, "", "", browser
        name = _friendly(app)
        if not _work_app(app, ()) and _is_personal_chat(title):
            return "personal chat", "", "", browser  # a shell app that shows another app
        if not _work_app(app, person["work_apps"]):
            return OTHER_APP, name, "", False
        if browser:
            # Not every private window says so in its title, so no browser title is used.
            if _is_personal_chat(title):
                return "personal chat", "", "", True
            return "", name, "", True
        if _is(app, WORK_CHAT_APPS):
            return "", name, "", False
        inside = _PATH_IN_TITLE.search(title)
        if inside and not _under(inside.group(0), person["folders"]):
            return "", name, "", False
        return "", name, file_in_title(name, title)[:200], False

    for ts, secs, info in events["window"]:
        app = info.get("app")
        if not isinstance(app, str) or not app.strip():
            dropped["could not be read"] += 1
            continue
        why, name, file, browser = judge_window(app, str(info.get("title") or ""))
        if why in ("", OTHER_APP):
            why = outside(ts, secs) or why
        if why == OTHER_APP:
            others[(why, name)] += secs
        if not why and browser:
            # The window watcher saw the same private tab the web watcher did.
            why = next((w for w, s in hidden_spans.items() if s.touching(ts, ts + secs)), "")
            if not why and 0 < secs <= 2 * _overlap(unknown_spans, ts, ts + secs):
                why = OTHER_SITE
        if why:
            dropped[why] += 1
            continue
        pieces = away.left_over(ts, ts + secs)
        if not pieces:
            dropped["nobody at the computer"] += 1
        rows.extend(Row("window", a, b - a, name, file, "", "", 0) for a, b in pieces)
    return rows


def _is_personal_chat(text: str) -> bool:
    return bool(re.search(r"whatsapp|telegram|wechat|messenger|instagram|facebook", fold(text)))


def _clean_files(
    data: Any, person: dict[str, Any], dropped: Counter[str], _others: Counter[tuple[str, str]]
) -> list[Row]:
    listed = data.get("files") if isinstance(data, dict) else data
    if isinstance(listed, dict):  # PowerShell writes a list of one as the one
        listed = [listed]
    if not isinstance(listed, list):
        raise WorkMapError(
            "This does not look like a file listing. Please make it with scripts/work_map_files.ps1."
        )
    own = _own_words(person["excluded"])
    paused = _Spans((a, b or math.inf) for a, b in person["pauses"])
    rows = []
    for item in listed:
        try:
            path, ts = str(item["path"]), _epoch(item["modified"])
            size = max(0, min(int(item.get("size") or 0), 1 << 60))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            dropped["could not be read"] += 1
            continue
        if not _under(path, person["folders"]):
            why = "outside the agreed folders"
        else:
            why = _word_rule(own, path) or ("while paused" if paused.touching(ts, ts) else "")
        if not why and _is_personal_chat(path):
            why = "personal chat"
        name = re.split(r"[\\/]", path)[-1]
        if not why and (len(path) > 1000 or not name or not path.isprintable()):
            why = "could not be read"
        if why:
            dropped[why] += 1
        else:
            rows.append(Row("file", ts, 0.0, "", name, path, "", size))
    return rows


# -- storage ---------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    seen_by TEXT NOT NULL,
    purpose TEXT NOT NULL,
    start TEXT NOT NULL,
    "end" TEXT NOT NULL,
    folders TEXT NOT NULL,
    excluded TEXT NOT NULL,
    work_apps TEXT NOT NULL DEFAULT '[]',
    work_sites TEXT NOT NULL DEFAULT '[]',
    tz TEXT NOT NULL,
    share INTEGER NOT NULL DEFAULT 0,
    pauses TEXT NOT NULL DEFAULT '[]',
    agreed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rows (
    id INTEGER PRIMARY KEY,
    person TEXT NOT NULL,
    kind TEXT NOT NULL,
    ts REAL NOT NULL,
    seconds REAL NOT NULL,
    app TEXT NOT NULL,
    file TEXT NOT NULL,
    path TEXT NOT NULL,
    host TEXT NOT NULL,
    size INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS rows_activity
    ON rows (person, kind, ts, app, file, host) WHERE kind != 'file';
CREATE UNIQUE INDEX IF NOT EXISTS rows_files ON rows (person, path) WHERE kind = 'file';
"""
_COLS = "person, kind, ts, seconds, app, file, path, host, size"
_INSERT_ACTIVITY = (
    f"INSERT INTO rows ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?)"
    " ON CONFLICT (person, kind, ts, app, file, host) WHERE kind != 'file'"
    " DO UPDATE SET seconds = excluded.seconds"
)
_INSERT_FILE = (
    f"INSERT INTO rows ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?)"
    " ON CONFLICT (person, path) WHERE kind = 'file'"
    " DO UPDATE SET ts = excluded.ts, size = excluded.size"
)


def zone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError) as exc:
        if name == DEFAULT_TZ:  # Windows without tzdata; Singapore has no clock changes
            return timezone(timedelta(hours=8), DEFAULT_TZ)
        raise WorkMapError(f"'{name[:60]}' is not a time zone we know. Try {DEFAULT_TZ}.") from exc


def _window(person: dict[str, Any]) -> tuple[float, float]:
    """The agreed days as [first, last) in epoch seconds, in the person's zone."""
    tz = zone(person["tz"])
    first = datetime.combine(date.fromisoformat(person["start"]), datetime.min.time(), tz)
    after = date.fromisoformat(person["end"]) + timedelta(days=1)
    return first.timestamp(), datetime.combine(after, datetime.min.time(), tz).timestamp()


def _need(value: Any, what: str, limit: int = 300) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise WorkMapError(f"Please say {what}.")
    return text[:limit]


def _words(value: Any, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise WorkMapError(f"{what} must be a list of words.")
    return list(dict.fromkeys(v.strip()[:300] for v in value if v.strip()))[:200]


class WorkMap:
    def __init__(self, db_path: Path, now: Callable[[], datetime] | None = None) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._now = now or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """One short connection per call, so no log file keeps old text around."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            db = sqlite3.connect(str(self.db_path), isolation_level=None)
            try:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA secure_delete=ON")
                db.execute("PRAGMA temp_store=MEMORY")
                db.executescript(_SCHEMA)
                have = {r["name"] for r in db.execute("PRAGMA table_info(people)")}
                for column in ("work_apps", "work_sites"):  # a file from before these lists
                    if column not in have:
                        db.execute(f"ALTER TABLE people ADD COLUMN {column} TEXT NOT NULL DEFAULT '[]'")
                yield db
            finally:
                db.close()

    @staticmethod
    def _load_person(db: sqlite3.Connection, person_id: str) -> dict[str, Any]:
        row = db.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
        if row is None:
            raise WorkMapError(
                "There is no consent record for this person, so nothing can be stored or shown.",
                404,
            )
        out = dict(row)
        for key in ("folders", "excluded", "work_apps", "work_sites", "pauses"):
            out[key] = json.loads(out[key])
        out["share"] = bool(out["share"])
        out["paused"] = bool(out["pauses"] and out["pauses"][-1][1] is None)
        return out

    @staticmethod
    def _public(person: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in person.items() if k != "pauses"}

    # -- consent --

    def add_person(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("agreed") is not True:
            raise WorkMapError("The person has to agree first. Nothing is stored without that.")
        name = _need(body.get("name"), "whose work this is", 120)
        seen_by = _need(body.get("seen_by"), "who else can see it (write 'nobody' if no one)")
        purpose = _need(body.get("purpose"), "what it is for", 1000)
        tz = str(body.get("tz") or DEFAULT_TZ).strip()
        today = self._now().astimezone(zone(tz)).date()
        try:
            start = date.fromisoformat(str(body.get("start") or ""))
            end = date.fromisoformat(str(body.get("end") or ""))
        except ValueError as exc:
            raise WorkMapError("Please give a start and an end date like 2026-12-01.") from exc
        if end < start:
            raise WorkMapError("The end date is before the start date.")
        if (end - start).days + 1 > MAX_DAYS:
            raise WorkMapError(f"The longest period is {MAX_DAYS} days. Please pick an earlier end.")
        if end < today:
            raise WorkMapError("The end date has already passed.")
        folders = _words(body.get("folders"), "Folders")
        for folder in folders:
            if len([p for p in _norm_path(folder).split("/") if p]) < 2:
                raise WorkMapError(f"'{folder}' is too wide. Please name a work folder inside it.")
        excluded = _words(body.get("excluded"), "The do-not-record list")
        apps, sites = _work_lists(body.get("work_apps"), body.get("work_sites"))
        person_id = uuid.uuid4().hex[:12]
        with self._db() as db:
            db.execute(
                "INSERT INTO people (id, name, seen_by, purpose, start, \"end\", folders, excluded,"
                " work_apps, work_sites, tz, agreed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    person_id, name, seen_by, purpose, start.isoformat(), end.isoformat(),
                    json.dumps(folders), json.dumps(excluded), json.dumps(apps), json.dumps(sites), tz,
                    self._now().isoformat(timespec="seconds"),
                ),
            )
            return self._public(self._load_person(db, person_id))

    def people(self, viewer: str = "self") -> list[dict[str, Any]]:
        with self._db() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM people ORDER BY agreed_at, id")]
            found = [self._public(self._load_person(db, i)) for i in ids]
        return [p for p in found if viewer == "self" or p["share"]]

    def update_person(self, person_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        stamp = self._now().timestamp()
        with self._db() as db:
            person = self._load_person(db, person_id)
            for key in ("paused", "share"):
                if changes.get(key) is not None and not isinstance(changes[key], bool):
                    raise WorkMapError(f"'{key}' must be true or false.")
            excluded = changes.get("excluded")
            if excluded is not None:
                excluded = _words(excluded, "The do-not-record list")
            given = [person[k] if changes.get(k) is None else changes[k] for k in ("work_apps", "work_sites")]
            apps, sites = _work_lists(*given)
            pauses = person["pauses"]
            if changes.get("paused") is True and not person["paused"]:
                pauses.append([stamp, None])
            elif changes.get("paused") is False and person["paused"]:
                pauses[-1][1] = stamp
            share = person["share"] if changes.get("share") is None else changes["share"]
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE people SET pauses = ?, share = ?, excluded = ?, work_apps = ?, work_sites = ?"
                " WHERE id = ?",
                (
                    json.dumps(pauses), int(share),
                    json.dumps(person["excluded"] if excluded is None else excluded),
                    json.dumps(apps), json.dumps(sites), person_id,
                ),
            )
            gone: list[tuple[int]] = []
            own = _own_words(excluded or [])
            unticked = apps != person["work_apps"] or sites != person["work_sites"]
            if own or unticked:  # a new word, or a tick taken away, also removes what is already here
                for row in db.execute(
                    "SELECT id, app, file, path, host, kind FROM rows WHERE person = ?", (person_id,)
                ):
                    if (
                        own and own.search(fold("\n".join(str(v) for v in row[1:5])))
                        or unticked and row["kind"] == "window" and not _work_app(row["app"], apps)
                        or unticked and row["kind"] == "web" and not _host_in(row["host"], (*WORK_HOSTS, *sites))
                    ):
                        gone.append((row[0],))
                db.executemany("DELETE FROM rows WHERE id = ?", gone)
            db.execute("COMMIT")
            if gone:
                db.execute("VACUUM")
            return self._public(self._load_person(db, person_id))

    def delete_person(self, person_id: str) -> dict[str, Any]:
        """Really gone: zeroed pages (secure_delete), then a rebuilt file."""
        with self._db() as db:
            self._load_person(db, person_id)
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("DELETE FROM rows WHERE person = ?", (person_id,)).rowcount
            db.execute("DELETE FROM people WHERE id = ?", (person_id,))
            db.execute("COMMIT")
            db.execute("VACUUM")
        for cache in (_app_key, _is, _host_in, file_pattern, _token):  # memory too
            cache.cache_clear()
        return {"deleted": True, "rows": count}

    # -- import --

    def _check_open(self, person: dict[str, Any]) -> None:
        if person["paused"]:
            raise WorkMapError("This is paused, so nothing was stored. Switch it back on first.", 409)
        first, last = _window(person)
        stamp = self._now().timestamp()
        if stamp >= last:
            raise WorkMapError(f"The agreed period ended on {person['end']}. Nothing was stored.", 409)
        if stamp < first:
            raise WorkMapError(f"The agreed period starts on {person['start']}. Nothing was stored.", 409)

    def check_import(self, person_id: str, kind: str) -> None:
        """Refuse before the body is even read."""
        with self._db() as db:
            self._check_open(self._load_person(db, person_id))
        if kind not in {"activitywatch", "files"}:
            raise WorkMapError("The kind must be 'activitywatch' or 'files'.")

    def import_data(self, person_id: str, kind: str, body: bytes) -> dict[str, Any]:
        self.check_import(person_id, kind)
        with self._db() as db:
            person = self._load_person(db, person_id)
        data = _load(body)
        dropped: Counter[str] = Counter()
        clean = _clean_files if kind == "files" else _clean_activity
        others: Counter[tuple[str, str]] = Counter()
        rows = clean(data, person, dropped, others)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            # The person may have paused, deleted or added a word while this was read.
            latest = self._load_person(db, person_id)
            self._check_open(latest)
            if any(latest[k] != person[k] for k in ("excluded", "pauses", "work_apps", "work_sites")):
                raise WorkMapError("The settings changed during the import. Please try again.", 409)
            count = "SELECT COUNT(*) FROM rows WHERE person = ?"
            before = db.execute(count, (person_id,)).fetchone()[0]
            db.executemany(
                _INSERT_FILE if kind == "files" else _INSERT_ACTIVITY,
                [(person_id, *row) for row in rows],
            )
            kept = db.execute(count, (person_id,)).fetchone()[0] - before
            db.execute("COMMIT")
        out = {
            "kept": kept,
            "already_here": len(rows) - kept,
            "dropped_by_rule": dict(sorted(dropped.items())),
        }
        if others:  # shown once to the person, so they can tick what is work; never stored
            out["to_tick"] = {
                key: [
                    {"name": name, "minutes": _minutes(secs)}
                    for (kind, name), secs in others.most_common()
                    if kind == what
                ][:50]
                for key, what in (("apps", OTHER_APP), ("sites", OTHER_SITE))
            }
        return out

    # -- looking --

    def _visible(self, db: sqlite3.Connection, person_id: str, viewer: str) -> dict[str, Any]:
        person = self._load_person(db, person_id)
        if viewer != "self" and not person["share"]:
            raise WorkMapError("This person has not shared their work map.", 403)
        return person

    def rows(
        self, person_id: str, limit: int = 100, offset: int = 0, viewer: str = "self"
    ) -> dict[str, Any]:
        limit, offset = max(1, min(limit, 1000)), max(0, min(offset, 1 << 60))
        with self._db() as db:
            person = self._visible(db, person_id, viewer)
            if viewer != "self":
                raise WorkMapError("The single rows are only for the person themselves.", 403)
            total = db.execute(
                "SELECT COUNT(*) FROM rows WHERE person = ?", (person_id,)
            ).fetchone()[0]
            found = db.execute(
                "SELECT kind, ts, seconds, app, file, path, host, size FROM rows WHERE person = ?"
                " ORDER BY ts, id LIMIT ? OFFSET ?",
                (person_id, limit, offset),
            ).fetchall()
        tz = zone(person["tz"])
        out = []
        for row in found:
            item = {k: row[k] for k in row.keys() if k != "ts" and row[k] != ""}
            item["when"] = datetime.fromtimestamp(row["ts"], tz).isoformat(timespec="seconds")
            out.append(item)
        return {"total": total, "limit": limit, "offset": offset, "rows": out}

    def _study(self, person_id: str, viewer: str) -> _Study:
        with self._db() as db:
            person = self._visible(db, person_id, viewer)
            found = db.execute(
                "SELECT kind, ts, seconds, app, file, path, host, size FROM rows WHERE person = ?"
                " ORDER BY ts, id",
                (person_id,),
            )
            rows = [Row(*r) for r in found]
        return _Study(person, rows)

    def map(self, person_id: str, viewer: str = "self") -> dict[str, Any]:
        return self._study(person_id, viewer).map()

    def jobs(self, person_id: str, viewer: str = "self") -> dict[str, Any]:
        return self._study(person_id, viewer).jobs()

    def hand_over(self, person_id: str, job_id: str, viewer: str = "self") -> dict[str, Any]:
        """A draft for the caller to look at. This creates nothing."""
        for job in self.jobs(person_id, viewer)["jobs"]:
            if job["id"] == job_id:
                return _draft(job)
        raise WorkMapError("There is no such job in this work map.", 404)


# -- distil ----------------------------------------------------------------

_MONTH = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_DAY = r"mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:rs(?:day)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?"
_VARIES = re.compile(rf"(?<![a-z])(?:{_MONTH}|{_DAY}|final|copy|draft|rev|latest)(?![a-z])|(?<![a-z])[a-z]?\d+|\d+")
_BLANK_NAMES = {"book", "presentation", "document", "untitled", "new", "sheet", "slide", "image", "scan"}


@lru_cache(maxsize=65536)
def file_pattern(name: str) -> tuple[str, bool]:
    """('weekly report *.pptx', True). False: the name says nothing by itself."""
    stem, _, ext = fold(name).rpartition(".")
    if not stem:
        stem, ext = ext, ""
    stem = _VARIES.sub("*", stem)
    stem = re.sub(r"[\s_\-.,()\[\]]*\*[\s_\-.,()\[\]*]*", " * ", stem)
    stem = " ".join(re.sub(r"[_\s]+", " ", stem).split())
    letters = re.sub(r"[^\w]|\d|_", "", stem)
    if stem.isascii():
        named = len(letters) >= 3 and letters not in _BLANK_NAMES
    else:
        named = len(letters) >= 2
    dot = f".{ext}" if ext else ""
    return (stem if named else "*") + dot, named


class Token(NamedTuple):
    app: str
    what: str  # file pattern, or web host, or ''
    kind: str  # file | host | talk | app


class Step(NamedTuple):
    token: Token
    start: float
    seconds: float


def _chance(hits: int, tries: int, rate: float) -> float:
    """How likely this many hits would be if the two had nothing to do with each other."""
    rate = min(max(rate, 1e-9), 1.0)
    return sum(
        math.comb(tries, i) * rate**i * (1 - rate) ** (tries - i) for i in range(hits, tries + 1)
    )


def _minutes(seconds: float) -> float:
    return round(seconds / 60, 1)


@lru_cache(maxsize=65536)
def _token(app: str, file: str, host: str) -> Token:
    if host:
        return Token("Browser", host, "talk" if _host_in(host, WORK_CHAT_HOSTS) else "host")
    if _is(app, WORK_CHAT_APPS):
        return Token(app, "", "talk")
    if file:
        pattern, named = file_pattern(file)
        return Token(app, pattern, "file" if named else "app")
    return Token(app, "", "app")


class _Study:
    """Everything worked out from one person's rows. Built per request, never cached."""

    def __init__(self, person: dict[str, Any], rows: list[Row]) -> None:
        self.person = person
        self.tz = zone(person["tz"])
        self._days: dict[int, date] = {}
        self.files = [r for r in rows if r.kind == "file"]
        self.work = self._join_web(
            [r for r in rows if r.kind == "window"], [r for r in rows if r.kind == "web"]
        )
        self.sittings: list[list[Row]] = []
        end = -math.inf
        for row in self.work:
            if row.ts - end > AWAY_S:
                self.sittings.append([])
            self.sittings[-1].append(row)
            end = max(end, row.ts + row.seconds)
        self.places: dict[str, Counter[str]] = defaultdict(Counter)
        self.workdays = {d for d in {self._day(r.ts) for r in self.work} if d.weekday() < 5}
        self.homes: dict[str, Counter[str]] = defaultdict(Counter)
        for row in self.files:
            folder = row.path[: -len(row.file) - 1]
            self.places[file_pattern(row.file)[0]][folder] += 1
            self.homes[fold(row.file)][folder] += 1

    @staticmethod
    def _join_web(windows: list[Row], web: list[Row]) -> list[Row]:
        """Say which site a browser window was on. A tab left open behind Excel is not work."""
        if not windows:
            return web
        starts = [w.ts for w in web]
        longest = max((w.seconds for w in web), default=0.0)
        out = []
        for row in windows:
            pieces = []
            if web and _is(row.app, BROWSERS):
                end = row.ts + row.seconds
                lo, hi = bisect_left(starts, row.ts - longest), bisect_right(starts, end)
                for tab in web[lo:hi]:
                    a, b = max(row.ts, tab.ts), min(end, tab.ts + tab.seconds)
                    if b > a:
                        pieces.append(row._replace(ts=a, seconds=b - a, host=tab.host))
            out.extend(pieces or [row])
        out.sort(key=lambda r: r.ts)
        return out

    def _day(self, ts: float) -> date:
        quarter = int(ts // 900)  # every clock offset is a whole number of quarter hours
        if quarter not in self._days:
            self._days[quarter] = datetime.fromtimestamp(ts, self.tz).date()
        return self._days[quarter]

    # -- map --

    def _projects(self) -> dict[str, tuple[str, str]]:
        """File name -> (project, how we know)."""
        homes: dict[str, set[str]] = defaultdict(set)
        for row in self.files:
            root = _under(row.path, self.person["folders"])
            rest = [p for p in re.split(r"[\\/]", row.path[len(root) :]) if p]
            name = rest[0] if len(rest) > 1 else re.split(r"[\\/]", root.rstrip("\\/"))[-1]
            homes[fold(row.file)].add(name)
        known = {f: (next(iter(p)), "folder") for f, p in homes.items() if len(p) == 1}
        votes: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for sitting in self.sittings:
            time: dict[str, float] = defaultdict(float)
            for row in sitting:
                if row.file and (hit := known.get(fold(row.file))):
                    time[hit[0]] += row.seconds
            for file in {fold(r.file) for r in sitting if r.file} - known.keys():
                for name, secs in time.items():
                    votes[file][name] += secs
        for file, count in votes.items():
            name, secs = max(count.items(), key=lambda i: (i[1], i[0]))
            if secs > 0 and secs >= 0.6 * sum(count.values()):
                known[file] = (name, "guess: same sitting")
        return known

    def map(self) -> dict[str, Any]:
        projects = self._projects()
        none = ("No folder known", "not in a file listing")
        seconds: dict[tuple[str, str, str], float] = defaultdict(float)
        days: dict[tuple[str, str, str], set[date]] = defaultdict(set)
        examples: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
        node_secs: dict[tuple[str, str], float] = defaultdict(float)
        node_days: dict[tuple[str, str], set[date]] = defaultdict(set)
        names: dict[str, str] = {}
        me = "person:" + self.person["id"]
        for row in self.work:
            day = self._day(row.ts)
            token = _token(row.app, row.file, row.host)
            step = _say(token, exact=False)
            chain = [("app", row.app), ("step", f"{row.app}|{step}")]
            shown = row.file or row.host or row.app
            if row.file:
                key = fold(row.file)
                names.setdefault(key, row.file)
                chain = [("project", projects.get(key, none)[0]), ("file", key), *chain]
            before = me
            for kind, value in chain:
                node = f"{kind}:{value}"
                edge = (before, node, kind)
                seconds[edge] += row.seconds
                days[edge].add(day)
                examples[edge][shown] += 1
                node_secs[(kind, value)] += row.seconds
                node_days[(kind, value)].add(day)
                before = node

        def nodes(kind: str) -> list[dict[str, Any]]:
            return [
                {
                    "id": f"{kind}:{value}",
                    "name": names.get(value, value) if kind != "step" else value.split("|")[-1],
                    "minutes": _minutes(secs),
                    "days_seen": len(node_days[(kind, value)]),
                }
                for (k, value), secs in sorted(node_secs.items(), key=lambda i: (-i[1], i[0]))
                if k == kind
            ]

        files = nodes("file")
        cut = {f["id"] for f in files[MAP_FILES:]}
        files = files[:MAP_FILES]
        for item in files:
            key = item["id"][5:]
            item["project"], item["project_from"] = projects.get(key, none)
            item["places"] = [p for p, _ in self.homes[key].most_common(2)]
        notes = [] if self.work else ["Nothing to show yet. Import an ActivityWatch export first."]
        if cut:
            notes.append(f"Only the {MAP_FILES} most used files are shown; {len(cut)} more are left out.")
        if self.work and not self.files:
            notes.append("No file listing was imported, so projects and places are not known.")
        return {
            "person": {"id": me, "name": self.person["name"]},
            "projects": nodes("project"),
            "files": files,
            "apps": nodes("app"),
            "steps": nodes("step"),
            "edges": [
                {
                    "from": e[0],
                    "to": e[1],
                    "minutes": _minutes(s),
                    "days_seen": len(days[e]),
                    "examples": [x for x, _ in examples[e].most_common(3)],
                }
                for e, s in sorted(seconds.items(), key=lambda i: (-i[1], i[0]))
                if e[0] not in cut and e[1] not in cut
            ],
            "note": " ".join(notes),
        }

    # -- jobs --

    def _steps(self) -> list[list[Step]]:
        def squash(steps: Iterable[Step]) -> list[Step]:
            out: list[Step] = []
            for s in steps:
                if out and out[-1].token == s.token:
                    out[-1] = out[-1]._replace(seconds=out[-1].seconds + s.seconds)
                else:
                    out.append(s)
            return out

        made = []
        for sitting in self.sittings:
            steps = squash(Step(_token(r.app, r.file, r.host), r.ts, r.seconds) for r in sitting)
            made.append(squash(s for s in steps if s.seconds >= GLANCE_S))
        return [m for m in made if m]

    def jobs(self) -> dict[str, Any]:
        sittings = self._steps()
        seen: dict[Token, set[date]] = defaultdict(set)
        inside: dict[Token, set[int]] = defaultdict(set)
        share: Counter[Token] = Counter()
        for i, steps in enumerate(sittings):
            for s in steps:
                seen[s.token].add(self._day(s.start))
                inside[s.token].add(i)
                share[s.token] += 1
        total = sum(share.values())
        found = []
        for anchor in sorted(t for t in seen if t.kind == "file" and len(seen[t]) >= MIN_DAYS):
            job = self._grow(anchor, sittings, seen, inside, share, total)
            if job:
                found.append(job)
        # One chain is found once from each of its files. Keep the fullest telling.
        found.sort(key=lambda j: (-len(j["tokens"]), -len(j["runs"]), j["tokens"]))
        kept: list[dict[str, Any]] = []
        for job in found:
            days = set(job["runs"])
            if not any(
                set(job["tokens"]) & {t for t in k["tokens"] if t.kind == "file"}
                and len(days & set(k["runs"])) >= 0.5 * len(days)
                for k in kept
            ):
                kept.append(job)
        jobs = sorted((self._describe(j) for j in kept), key=lambda j: (-j["total_minutes"], j["id"]))
        thin = sorted(
            {t.what: len(d) for t, d in seen.items() if t.kind == "file" and len(d) == 2}.items()
        )
        observed = len({self._day(r.ts) for r in self.work})
        notes = []
        if observed < 10:
            notes.append(f"Only {observed} days of activity so far. That is too thin to trust.")
        if not jobs:
            notes.append("No job was seen on 3 or more different days, so none is proposed.")
        if thin:
            notes.append(
                f"{len(thin)} kinds of file were worked on just 2 days. That is too thin to call a job."
            )
        return {
            "jobs": jobs,
            "days_observed": observed,
            "too_thin": [{"file": f, "days_seen": n} for f, n in thin[:20]],
            "note": " ".join(notes),
        }

    def _grow(
        self,
        anchor: Token,
        sittings: list[list[Step]],
        seen: dict[Token, set[date]],
        inside: dict[Token, set[int]],
        share: Counter[Token],
        total: int,
    ) -> dict[str, Any] | None:
        """Start from one recurring file and add the steps that keep coming with it."""
        near: dict[int, list[Step]] = {}
        for i in inside[anchor]:
            mine = [s for s in sittings[i] if s.token == anchor]
            lo, hi = mine[0].start - NEAR_S, mine[-1].start + mine[-1].seconds + NEAR_S
            near[i] = [s for s in sittings[i] if lo <= s.start + s.seconds and s.start <= hi]
        tries = len(near)
        together = Counter(t for steps in near.values() for t in {s.token for s in steps})
        others = len(sittings) - tries
        tokens = {anchor}
        for token, hits in together.items():
            if token == anchor or token.kind not in {"file", "host"} or len(seen[token]) < MIN_DAYS:
                continue
            elsewhere = len(inside[token] - inside[anchor])
            rate = (elsewhere + 1) / (others + 2)
            if hits >= 0.7 * tries and _chance(hits, tries, rate) <= 0.0005:
                tokens.add(token)
        core = set(tokens)

        # The step right before the first, or right after the last ("then mail it").
        while len(tokens) < 8:
            beside: dict[bool, Counter[Token]] = {False: Counter(), True: Counter()}
            for steps in near.values():
                spots = [n for n, s in enumerate(steps) if s.token in tokens]
                if spots[0] > 0:
                    beside[False][steps[spots[0] - 1].token] += 1
                if spots[-1] + 1 < len(steps):
                    beside[True][steps[spots[-1] + 1].token] += 1
            limit = 0.01 if len(core) > 1 else 0.0005
            best = None
            for count in beside.values():
                for token, hits in count.items():
                    odds = _chance(hits, tries, share[token] / total)
                    if hits >= 0.75 * tries and odds <= limit and (not best or odds < best[0]):
                        best = (odds, token)
            if not best:
                break
            tokens.add(best[1])
        if len(tokens) < 2:
            return None

        runs: dict[date, dict[str, Any]] = {}
        place: dict[Token, list[float]] = defaultdict(list)
        need = tokens - {anchor}
        for steps in near.values():
            if len({s.token for s in steps} & need) < 0.5 * len(need):
                continue
            # Mail and shared sites count only next to the job's own steps.
            spots = [n for n, s in enumerate(steps) if s.token in core]
            lo, hi = spots[0], spots[-1]
            while lo > 0 and steps[lo - 1].token in tokens:
                lo -= 1
            while hi + 1 < len(steps) and steps[hi + 1].token in tokens:
                hi += 1
            part = [s for s in steps[lo : hi + 1] if s.token in tokens]
            order = {t: k for k, t in enumerate(dict.fromkeys(s.token for s in part))}
            for token, k in order.items():
                # Mail opens and closes many jobs; the last visit is the one that counts.
                late = token.kind == "talk" and part[-1].token == token
                place[token].append(float(len(order)) if late else float(k))
            run = runs.setdefault(self._day(part[0].start), {"seconds": 0.0, "start": part[0].start})
            run["seconds"] += sum(s.seconds for s in part)
        if len(runs) < MIN_DAYS:
            return None
        ordered = sorted((t for t in tokens if place[t]), key=lambda t: (median(place[t]), t))
        return {"tokens": ordered, "runs": runs}

    def _describe(self, job: dict[str, Any]) -> dict[str, Any]:
        tokens: list[Token] = job["tokens"]
        runs: dict[date, dict[str, Any]] = job["runs"]
        cadence, days, why = self._cadence(sorted(runs))
        clock = median(
            when.hour * 60 + when.minute
            for when in (datetime.fromtimestamp(r["start"], self.tz) for r in runs.values())
        )
        clock = int(clock) // 5 * 5
        files = [t for t in tokens if t.kind == "file"]
        output = files[-1]
        blocked = []
        for token in tokens:
            if token.kind == "host":
                blocked.append(f"A sign-in to {token.what} that the helper may use")
            elif token.kind == "talk":
                blocked.append(f"Permission to write drafts in {token.what or token.app}")
            elif token.kind == "file" and not self.places.get(token.what):
                blocked.append(f"Where '{token.what}' is kept (not in a file listing)")
            elif token.kind == "app" and _is(token.app, BROWSERS):
                blocked.append("Which web site is used (no browser add-on data)")
            elif token.kind == "app":
                blocked.append(f"Access to {token.app}")
        key = "\n".join("|".join(t) for t in sorted(tokens))
        times = [r["seconds"] for r in runs.values()]
        stem = output.what.rpartition(".")[0].replace("*", " ")
        return {
            "id": hashlib.sha256((self.person["id"] + key).encode()).hexdigest()[:12],
            "title": f"{' '.join(stem.split()).capitalize()} ({output.app})",
            "steps": [_say(t) for t in tokens],
            "apps": list(dict.fromkeys(t.app for t in tokens)),
            "inputs": [self._where(t) for t in tokens if t.kind in {"file", "host"} and t != output],
            "outputs": [self._where(output)],
            "times_seen": len(runs),
            "minutes_each": _minutes(median(times)),
            "total_minutes": _minutes(sum(times)),
            "cadence": cadence,
            "cadence_why": why,
            "days": days,
            "usual_time": f"{clock // 60:02d}:{clock % 60:02d}",
            "confidence": f"seen {len(runs)} times",
            "blocked_by": list(dict.fromkeys(blocked)),
        }

    def _where(self, token: Token) -> str:
        spots = self.places.get(token.what)
        return f"{token.what} in {spots.most_common(1)[0][0]}" if spots else token.what

    def _cadence(self, days: list[date]) -> tuple[str, list[str], str]:
        weekday = Counter(d.weekday() for d in days)
        names = [DAYS[d] for d in sorted(weekday)]
        weeks = {d.isocalendar()[:2] for d in days}
        spanned = [d for d in self.workdays if days[0] <= d <= days[-1]]

        def edge(d: date) -> bool:
            return (d + timedelta(days=5)).month != d.month or d.day <= 2

        if all(edge(d) for d in days) and not all(edge(d) for d in self.workdays):
            ends = len({(d + timedelta(days=5)).replace(day=1) for d in days})
            return "month end", list(DAYS[:5]), f"All in the last days of a month; {ends} month end seen."
        if len(days) >= 5 and len(days) >= 0.7 * len(spanned):
            return "daily", names, f"{len(days)} of {len(spanned)} working days."
        top = weekday.most_common(2 if len(days) > 1.5 * len(weeks) else 1)
        if len(weeks) >= 3 and sum(n for _, n in top) >= 0.75 * len(days):
            picked = [DAYS[d] for d, _ in sorted(top)]
            return "weekly", picked, f"Mostly {' and '.join(picked)}, in {len(weeks)} weeks."
        return "no clear rhythm", names, "The days do not follow a pattern."


def _say(token: Token, exact: bool = True) -> str:
    """One step in plain words."""
    if token.kind == "host":
        return f"Open {token.what} in the browser"
    if token.kind == "talk":
        return f"Use {token.what or token.app} (mail or chat)"
    if token.what:
        ext = token.what.rpartition(".")[2]
        return f"Work on {token.what if exact else 'a ' + ext + ' file'} in {token.app}"
    return f"Use {token.app}"


def _draft(job: dict[str, Any]) -> dict[str, Any]:
    steps = " ".join(f"{i}. {s}." for i, s in enumerate(job["steps"], 1))
    when = ""
    if job["cadence"] == "month end":
        # A routine has weekdays only, so the date rule has to be in words.
        when = (
            "Only do this in the last 3 working days of the month. On any other day, stop and "
            "do nothing. "
        )
    elif job["cadence"] == "no clear rhythm":
        when = "The days are a guess. Ask first whether this is needed today. "
    text = (
        f"{when}Prepare: {', '.join(job['outputs'])}. Use: {', '.join(job['inputs']) or 'last file'}. "
        f"How it is done today: {steps} Save the result as a new draft and show it. "
        "Do not send, delete or overwrite anything without a yes."
    )
    if job["blocked_by"]:
        text += f" Still needed: {'; '.join(job['blocked_by'])}."
    return {
        "name": f"{job['title'].rpartition(' (')[0]} helper"[:60],
        "job": f"Takes over one job: {job['title']}, {job['cadence']}, {job['confidence']}.",
        "routine": {
            "name": job["title"][:60],
            "instruction": text[:2000],
            "at": job["usual_time"],
            "days": job["days"],
        },
    }
