"""What counts as sending, and what a person is shown before it goes. Plain functions, no browser."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from email.parser import BytesParser
from email.policy import HTTP
from typing import Any
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from look import clean, is_card, is_secret, no_cards

READS = {"GET", "HEAD", "OPTIONS"}
MOST_FIELDS = 200
VALUE = 4000

#: Words in an address that say it does something, although a browser only "gets" it.
DOES = set(
    "logout signout logoff delete remove destroy unsubscribe optout confirm buy purchase placeorder cancel approve accept activate deactivate revoke vote rsvp terminate withdraw refund reject decline erase wipe".split()
)
#: The same after "action=" and the like, where a word is an order and not the name of a page.
ORDERS = DOES | set("pay payment order send submit publish post verify transfer reset subscribe save update add create enable disable checkout book".split())
_ORDER_KEYS = {"action", "do", "act", "cmd", "op", "operation", "task", "method", "_method", "event", "intent"}
#: What stands after one of these is the title of something to read.
_READING = {"wiki", "tag", "tags", "category", "categories", "article", "articles", "news", "blog", "docs", "doc", "help", "topic", "topics", "faq", "guide", "guides", "define", "dictionary", "search"}
#: Two words that say it together, as in /log-out or /add-to-cart.
PAIRS = {("log", "out"), ("sign", "out"), ("log", "off"), ("opt", "out"), ("place", "order"), ("add", "cart"), ("to", "cart"), ("order", "now"), ("one", "click")}
#: On a button or a link the same, and a few that only mean it there.
_PRESS = re.compile(
    r"\b(log\s?out|sign\s?out|log\s?off|delete|remove|unsubscribe|opt\s?out|confirm|buy|purchase|pay|order now|place (?:the |my |your )?order|cancel (?:my |the |your )?(?:order|subscription|booking|account|plan|membership)|check\s?out|approve|"
    r"transfer|send|publish|post|submit|subscribe|deactivate|activate|revoke|withdraw|vote|book now|reserve|add to (?:cart|basket|bag)|accept (?:offer|quote|order|terms)|"
    r"hapus|padam|buang|beli|bayar|sahkan|log keluar|hantar|batalkan)\b"
    "|\u5220\u9664|\u522a\u9664|\u8d2d\u4e70|\u8cfc\u8cb7|\u652f\u4ed8|\u4ed8\u6b3e|\u786e\u8ba4|\u78ba\u8a8d|\u9000\u51fa|\u63d0\u4ea4|\u53d6\u6d88\u8ba2|\u6ce8\u9500|\u53d1\u9001|\u767c\u9001|\u4e0b\u5355|\u4e0b\u55ae",
    re.I,
)
_STATIC = re.compile(r"\.(?:js|mjs|css|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|otf|eot|map|mp4|webm|mp3|wasm)$", re.I)
_SEARCH = re.compile(r"search|find|query|keyword|\bq\b|\bs\b|look\s?up|filter|sort|from|\bto\b|where|when|date|day|month|year|city|country|zip|post\s?code|location|destination|cari|size|colou?r|price|category|page|lang|currency|\u641c|\u67e5", re.I)

#: Only counting visitors. Such a message is thrown away: nobody is asked, and the page is told that it arrived.
_COUNTS = re.compile(
    r"(?:^|\.)(?:google-analytics\.com|analytics\.google\.com|googletagmanager\.com|doubleclick\.net|googlesyndication\.com|googleadservices\.com|adservice\.google\.\w+|hotjar\.(?:com|io)|segment\.(?:com|io)|mixpanel\.com|amplitude\.com|"
    r"clarity\.ms|bat\.bing\.com|facebook\.net|sentry\.io|nr-data\.net|newrelic\.com|datadoghq\.(?:com|eu)|browser-intake-\S*datadoghq\.com|fullstory\.com|mouseflow\.com|quantserve\.com|scorecardresearch\.com|criteo\.(?:com|net)|taboola\.com|outbrain\.com|"
    r"matomo\.cloud|plausible\.io|heapanalytics\.com|heap\.io|logrocket\.(?:com|io)|lr-ingest\.(?:com|io)|bugsnag\.com|rollbar\.com|go-mpulse\.net|akstat\.io|chartbeat\.net|parsely\.com|adnxs\.com|optimizely\.com|kissmetrics\.io|snowplowanalytics\.com|cloudflareinsights\.com|tiktok\.com/api/v2/pixel)$",
    re.I,
)
_COUNT_PATH = re.compile(r"/(?:cdn-cgi/rum|g/collect|collect|beacon(?:\.php)?|rum|csp[-_]?reports?|_vercel/(?:insights|speed-insights)\S*|telemetry|pixel|web-vitals|matomo\.php|piwik\.php|api/\d+/envelope/?|client-?metrics|log_event|gen_204|intake/v2/rum/events)/?$", re.I)


def _split(piece: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", unquote_plus(piece)).lower()) if w]


def words_of(url: str) -> str:
    """The word in an address that says it does something, or nothing. The title of an article is not such a word."""
    try:
        parts = urlsplit(url)
        query = parse_qsl(parts.query, keep_blank_values=True)[:60]
    except ValueError:
        return ""
    steps = parts.path.split("/")
    pieces = [p for n, p in enumerate(steps) if not (n and steps[n - 1].lower() in _READING)]
    for key, value in query:
        pieces.append(key)
        if key.lower() in _ORDER_KEYS and (hit := next((w for w in _split(value) if w in ORDERS), "")):
            return hit
    if "=" not in parts.query and parts.query:
        pieces.append(parts.query)
    for piece in pieces:
        said = _split(piece)
        if said and said[-1] in {"html", "htm", "php", "aspx", "asp", "jsp", "do", "cgi", "json"} and len(said) > 1:
            said.pop()
        if not said or len(said) > 3:  # four words and more are a title: /how-to-delete-a-file
            continue
        for one, two in zip(said, said[1:], strict=False):
            if (one, two) in PAIRS:
                return f"{one} {two}"
        if hit := next((w for w in said if w in DOES), ""):
            return hit
    return ""


def is_static(url: str) -> bool:
    return bool(_STATIC.search(urlsplit(url).path))


def press_word(name: str) -> str:
    """The word on a button that says it does something."""
    found = _PRESS.search(name or "")
    return clean(found[0], 40).lower() if found else ""


def counts_only(url: str, kind: str) -> bool:
    """Whether a message only counts visitors or reports a fault of the page."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return kind in {"Ping", "CSPViolationReport", "Reporting"} or bool(_COUNTS.search(parts.hostname or "")) or bool(_COUNT_PATH.search(parts.path))


def is_search(form: Mapping[str, Any]) -> bool:
    """Whether a form that only builds an address looks for something, rather than telling somebody something."""
    boxes = [f for f in form.get("fields") or () if f.get("type") not in {"hidden", "submit", "button", "reset", "image", "checkbox", "radio", "select-one", "range", "date", "month", "number", "time", "week"}]
    if any(f.get("type") in {"textarea", "email", "tel", "password", "file"} for f in boxes):
        return False
    if form.get("search"):
        return True
    named = [f for f in boxes if not (f.get("type") == "search" or _SEARCH.search(" ".join(re.sub(r"[_-]+", " ", str(f.get(k) or "")) for k in ("name", "label"))))]
    return not named


def carries(url: str, typed: Iterable[str]) -> str:
    """Words the helper typed that this address takes along."""
    if not typed:
        return ""
    low = unquote_plus(unquote_plus(url)).casefold()
    squeezed = re.sub(r"\s+", " ", low)
    return next((t for t in typed if len(t) >= 4 and re.sub(r"\s+", " ", t.casefold()) in squeezed), "")


# -- every field that would go


def _flat(value: Any, name: str = "", depth: int = 0) -> list[tuple[str, str]]:
    if isinstance(value, Mapping) and depth < 12:
        return [x for k, v in value.items() for x in _flat(v, f"{name}.{k}" if name else str(k), depth + 1)] or [(name, "{}")]
    if isinstance(value, list) and depth < 12:
        if all(not isinstance(v, Mapping | list) for v in value):
            return [(name, ", ".join(_word(v) for v in value))]
        return [x for n, v in enumerate(value, 1) for x in _flat(v, f"{name} {n}".strip(), depth + 1)]
    return [(name, _word(value))]


def _word(value: Any) -> str:
    return "yes" if value is True else "no" if value is False else "" if value is None else str(value)


def fields_of(body: bytes, content_type: str) -> tuple[list[tuple[str, str]], str]:
    """What stands in the body of a request, field by field, and a note when a person could not read all of it."""
    if not body:
        return [], ""
    kind = content_type.split(";", 1)[0].strip().lower()
    text = body.decode("utf-8", "replace")
    if kind == "application/x-www-form-urlencoded" or (not kind and re.fullmatch(r"[\w.%+*\[\]-]+=[^\s]*", text)):
        return parse_qsl(text, keep_blank_values=True, max_num_fields=5000), ""
    if kind == "multipart/form-data":
        out = []
        try:
            message = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode("latin-1", "replace") + b"\r\n\r\n" + body)
            for part in message.iter_parts():
                name = str(part.get_param("name", "", header="content-disposition") or "")
                file = part.get_filename()
                data = part.get_payload(decode=True) or b""
                out.append((name, f"the file {file} ({len(data):,} bytes)" if file is not None else data.decode("utf-8", "replace")))
        except (ValueError, LookupError, KeyError, TypeError):
            out = []
        return (out, "") if out else ([("", text)], "It is written in a way that could not be taken apart.")
    if kind.endswith("json") or text[:1] in "{[":
        try:
            return _flat(json.loads(text)), ""
        except (ValueError, RecursionError):
            pass
    if "\ufffd" in text or sum(c < " " and c not in "\r\n\t" for c in text) > len(text) / 50:
        return [("", f"{len(body):,} bytes that are not text")], "Nobody can read this. Say yes only if you know what this page does."
    return [("", text)], ""


def shown(pairs: Iterable[tuple[str, str]], on_page: Mapping[str, Mapping[str, Any]], hide: Any) -> tuple[list[dict[str, Any]], int]:
    """The fields for the card: a name a person knows, the value, and whether the page added it without showing it. How many did not fit."""
    out, more = [], 0
    for name, value in pairs:
        if len(out) >= MOST_FIELDS:
            more += 1
            continue
        seen = on_page.get(name) or {}
        secret = bool(seen.get("secret")) or is_secret({"name": name}, str(seen.get("label") or "")) or bool(re.fullmatch(r"[\d\s-]+", value) and is_card(value))
        said = "" if secret else clean(no_cards(hide(value)), VALUE)
        chosen = str((seen.get("choices") or {}).get(value) or "")
        if chosen and chosen.casefold() != value.casefold() and not secret:  # the page sends a number for what a person chose by its name
            said = f"{clean(chosen, 80)} ({said})"
        out.append({"name": clean(seen.get("label") or name, 120), "field": clean(name, 120), "value": said, "cut": not secret and len(value) > VALUE, "secret": secret, "unseen": bool(on_page) and not seen.get("visible", False)})
    return out, more


def digest(method: str, url: str, body: bytes) -> str:
    """What a yes is bound to: the very request, letter by letter."""
    return hashlib.sha256(b"\0".join([method.encode(), url.encode("utf-8", "surrogatepass"), body])).hexdigest()
