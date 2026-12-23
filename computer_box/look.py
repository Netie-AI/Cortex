"""What is on a page, as short lines of text with a number for everything that can be pressed or filled.

``r12 button "Search"``, ``[r3 Prices]`` for a link inside a sentence, ``r7 box "Email" = "a@b.example"``.

It comes from two things the browser tells by itself: its accessibility tree (what a screen reader reads, shadow DOM and
frames included) and where each thing stands. Nothing here runs in the page, so a page cannot answer for itself.
What a password, card or code box holds is never put into a line.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

NAME, TEXT = 90, 260
#: What a helper can press or fill, and what it is called here.
KINDS = {
    "button": "button", "link": "link", "textbox": "box", "searchbox": "search box", "combobox": "choice", "listbox": "list", "checkbox": "tick box", "radio": "option", "switch": "switch",
    "menuitem": "menu item", "menuitemcheckbox": "menu item", "menuitemradio": "menu item", "tab": "tab", "option": "option", "slider": "slider", "spinbutton": "number box", "treeitem": "item",
    "ComboBoxSelect": "choice", "ComboBoxMenuButton": "choice", "TextField": "box", "TextFieldWithComboBox": "box", "SearchBox": "search box", "DateTime": "date box", "Date": "date box", "InputTime": "time box", "ColorWell": "colour box",
    "DisclosureTriangle": "button", "PopUpButton": "choice", "ToggleButton": "button",
}  # fmt: skip
FILLS = {"box", "search box", "number box", "date box", "time box", "colour box"}
#: These hold their whole text in their name; what is inside them is not read again.
WHOLE = {"button", "link", "tab", "menu item", "tick box", "option", "switch", "slider", "colour box", "date box", "time box", "choice", "box", "search box", "number box"}
STATIC = {"StaticText", "text"}
SKIP = {"InlineTextBox", "LineBreak", "none", "MenuListPopup", "MenuListOption", "ScrollBar"}
INLINE = {"inline", "inline-block", "inline-flex", "inline-grid", "contents", "ruby", "ruby-text", "inline-table"}

_SECRET_AUTO = re.compile(r"^(?:.*\s)?(?:current-password|new-password|one-time-code|cc-(?!name|type|given|family|additional)\S+)$", re.I)
_SECRET_NAME = re.compile(
    r"pass\s?-?_?(?:word|code|phrase|wd)|passwd|\bpwd\b|kata[\s_-]?laluan|(?:card|cc|kad)[\s_-]?(?:num|no\b|nr)|cardnumber|\bcvv|\bcvc|\bcsc\b|security[\s_-]?code|\botp\b|one[\s_-]?time|\btotp\b|\b2fa\b|\bmfa\b|\btac\b"
    r"|verif\w*[\s_-]?code|auth\w*[\s_-]?code|sms[\s_-]?code|\bpin\b(?!\s?code|\s?kod)|secret|api[\s_-]?key|access[\s_-]?token|recovery[\s_-]?(?:code|key)"
    "|\u5bc6\u7801|\u5bc6\u78bc|\u9a8c\u8bc1\u7801|\u9a57\u8b49\u78bc|\u5361\u53f7|\u5361\u865f",
    re.I,
)
_CODE = re.compile(r"\bcode\b|\bkod\b|\bdigit\b|\u4ee3\u7801", re.I)
_CARD = re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])")


def clean(value: Any, limit: int = 0) -> str:
    """One line of text a person could read: no controls, no marks that hide or turn text round."""
    text = " ".join("".join(c if unicodedata.category(c) not in {"Cc", "Cf", "Co", "Cs", "Zl", "Zp"} else (" " if c in "\n\r\t\u2028\u2029" else "") for c in str(value if value is not None else "")).split())
    return text if not limit or len(text) <= limit else text[: limit - 3].rstrip() + "..."


def words(text: str, limit: int = NAME) -> str:
    """Words of a page. Our own marks are taken out of them, so that a page cannot draw a button or a number that is not there."""
    return clean(text, limit).replace('"', "'").replace("[", "(").replace("]", ")")


def is_card(text: str) -> bool:
    """13 to 19 digits that add up the way the number of a card does."""
    digits = [int(c) for c in text if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) < 2:
        return False
    return sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits))) % 10 == 0


def no_cards(text: str) -> str:
    return _CARD.sub(lambda m: "[a card number]" if is_card(m[0]) else m[0], text)


def is_secret(attrs: Mapping[str, str], name: str = "") -> bool:
    """Whether only a person may fill this and nobody may read it: passwords, cards, codes, keys."""
    kind = attrs.get("type", "").lower()
    if kind == "password" or "text-security" in attrs.get("style", "").lower():
        return True
    if kind in {"checkbox", "radio", "submit", "button", "search", "date", "file", "hidden"}:
        return False
    if _SECRET_AUTO.match(attrs.get("autocomplete", "").strip()):
        return True
    said = " ".join([name, *(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", attrs.get(k, "")).replace("_", " ").replace("-", " ") for k in ("name", "id", "placeholder", "aria-label", "title", "data-testid"))])
    if _SECRET_NAME.search(said):
        return True
    short = attrs.get("maxlength", "")
    digits = attrs.get("inputmode", "").lower() in {"numeric", "tel", "decimal"} or kind in {"number", "tel"} or "\\d" in attrs.get("pattern", "") or "[0-9]" in attrs.get("pattern", "")
    if short == "1" and (digits or kind in {"", "text"}):  # one box for each digit of a code
        return True
    return bool(_CODE.search(said) and (digits or (short.isdigit() and 3 < int(short) <= 8))) and not re.search(r"post|zip|area|country|discount|promo|coupon|voucher|product|item|colou?r", said, re.I)


@dataclass
class Thing:
    """Something with a ref: where it lies in the browser, and what it was called when it was shown."""

    sid: str
    bid: int
    kind: str
    name: str
    frame: str = ""
    secret: bool = False
    off: bool = False
    url: str = ""


@dataclass
class Line:
    key: tuple[Any, ...]
    text: str
    top: float
    bottom: float
    refs: list[str] = field(default_factory=list)


class Doc:
    """One document of a snapshot, by the browser's own number of each node."""

    def __init__(self, raw: Mapping[str, Any], strings: list[str]) -> None:
        self.strings = strings
        nodes, layout = raw["nodes"], raw["layout"]
        self.frame = strings[raw["frameId"]] if raw.get("frameId", -1) >= 0 else ""
        self.ids: list[int] = nodes.get("backendNodeId", [])
        self.at = {bid: i for i, bid in enumerate(self.ids)}
        self._attrs = nodes.get("attributes", [])
        self.parents = nodes.get("parentIndex", [])
        self.scroll = (raw.get("scrollOffsetX") or 0.0, raw.get("scrollOffsetY") or 0.0)
        self.clicks = set((nodes.get("isClickable") or {}).get("index", []))
        self.children = {i: doc for i, doc in zip((nodes.get("contentDocumentIndex") or {}).get("index", []), (nodes.get("contentDocumentIndex") or {}).get("value", []), strict=False)}
        self.box: dict[int, tuple[float, float, float, float]] = {}
        self.display: dict[int, str] = {}
        for n, i in enumerate(layout.get("nodeIndex", [])):
            x, y, w, h = layout["bounds"][n]
            if i in self.box:  # a node in several pieces
                a = self.box[i]
                x2, y2 = max(a[0] + a[2], x + w), max(a[1] + a[3], y + h)
                x, y = min(a[0], x), min(a[1], y)
                w, h = x2 - x, y2 - y
            self.box[i] = (x, y, w, h)
            styles = layout["styles"][n] if n < len(layout.get("styles", [])) else []
            if styles and styles[0] >= 0:
                self.display.setdefault(i, strings[styles[0]])
        self.offset = (0.0, 0.0)

    def attrs(self, bid: int) -> dict[str, str]:
        i = self.at.get(bid)
        if i is None or i >= len(self._attrs):
            return {}
        flat = [self.strings[n] if n >= 0 else "" for n in self._attrs[i]]
        return {k.lower(): v for k, v in zip(flat[::2], flat[1::2], strict=False)}

    def rect(self, bid: int) -> tuple[float, float, float, float] | None:
        """Where it stands in the window."""
        i = self.at.get(bid)
        box = self.box.get(i) if i is not None else None
        if box is None:
            return None
        return box[0] + self.offset[0], box[1] + self.offset[1], box[2], box[3]


def _same(text: str) -> str:
    return re.sub(r"[\s:*]+", " ", text).strip().casefold()


def _prop(node: Mapping[str, Any], name: str) -> Any:
    for p in node.get("properties") or ():
        if p.get("name") == name:
            return (p.get("value") or {}).get("value")
    return None


def _value(node: Mapping[str, Any], key: str) -> str:
    return clean((node.get(key) or {}).get("value"))


class Reader:
    """Turns the trees of one tab into lines. ``ref_of`` gives each thing its lasting number."""

    def __init__(self, ref_of: Callable[[Thing], str], *, page_host: str = "", secret_before: Iterable[tuple[str, int]] = (), hide: Callable[[str], str] = lambda t: t) -> None:
        self.ref_of, self.page_host, self.hide = ref_of, page_host, hide
        self.secret_before = set(secret_before)
        self.secrets: set[tuple[str, int]] = set()
        self.filled = False  # a secret box on this page holds something
        self.lines: list[Line] = []
        self._now: list[str] = []
        self._keys: list[Any] = []
        self._refs: list[str] = []
        self._top, self._bottom = 1e9, -1e9
        self.count = 0
        self._name = ""  # of the box or button that was put last

    # -- building a line

    def brk(self) -> None:
        text = " ".join(self._now).strip()
        if text:
            self.lines.append(Line(tuple(self._keys[:1]), text, self._top, self._bottom, self._refs))
        self._now, self._keys, self._refs, self._top, self._bottom = [], [], [], 1e9, -1e9

    def _put(self, text: str, key: Any, rect: tuple[float, float, float, float] | None, ref: str = "") -> None:
        if not text:
            return
        if not ref and self._name and _same(text) == self._name:  # the label after a tick box says its name once more
            return
        self._name = ""
        long = sum(map(len, self._now)) if len(self._now) > 1 else 0
        if long > 600 or (ref and long > 110 and len(self._refs) > 1):  # a row of buttons in pieces, so that one change does not say all of them again
            self.brk()
        self._now.append(text)
        self._keys.append(key)
        if ref:
            self._refs.append(ref)
        if rect:
            self._top, self._bottom = min(self._top, rect[1]), max(self._bottom, rect[1] + rect[3])

    # -- walking a tree

    def read(self, sid: str, frame: str, nodes: list[Mapping[str, Any]], doc: Doc, inner: Mapping[int, Callable[[], None]]) -> None:
        """``inner``: what stands inside a frame element, by the element's number."""
        by_id = {n["nodeId"]: n for n in nodes}
        inside = {c for n in nodes for c in n.get("childIds") or ()}
        stack: list[Any] = [n["nodeId"] for n in reversed(nodes) if n["nodeId"] not in inside]
        seen: set[str] = set()
        while stack:
            item = stack.pop()
            if item is None:
                self.brk()
                continue
            if callable(item):
                item()
                continue
            node = by_id.get(item)
            if node is None or item in seen:
                continue
            seen.add(item)
            self.count += 1
            after = self._one(sid, frame, node, doc, inner, by_id)
            if after is None:  # nothing below it is read
                continue
            block, closing = after
            if closing:
                stack.append(closing)
            if block:
                self.brk()
                stack.append(None)
            stack.extend(reversed(node.get("childIds") or ()))
        self.brk()

    def _one(self, sid: str, frame: str, node: Mapping[str, Any], doc: Doc, inner: Mapping[int, Callable[[], None]], by_id: Mapping[str, Any]) -> tuple[bool, Any] | None:
        role, bid = _value(node, "role"), int(node.get("backendDOMNodeId") or 0)
        if role in SKIP and not node.get("ignored"):
            return None if role != "none" else (False, None)
        i = doc.at.get(bid, -1)
        rect = doc.rect(bid)
        if bid in inner:
            self.brk()
            inner[bid]()
            return None
        if node.get("ignored"):
            return doc.display.get(i, "inline") not in INLINE, None
        name = _value(node, "name")
        if role in STATIC:
            if rect and (rect[2] <= 1 or rect[3] <= 1):
                return None  # text put there for a machine only
            self._put(words(self.hide(no_cards(name)), TEXT), (sid, bid), rect)
            return None
        kind = KINDS.get(role, "")
        editable = _prop(node, "editable")
        if not kind and editable and _prop(node, "focusable") and role not in {"RootWebArea", "document"}:
            kind = "box"
        if kind == "option" and not _prop(node, "focusable") and not rect:
            return None
        if kind:
            self._thing(sid, frame, kind, name, node, doc, rect, by_id)
            return None if kind in WHOLE else (False, None)
        block = doc.display.get(i, "block") not in INLINE
        if role == "heading":
            self.brk()
            level = _prop(node, "level") or 2
            inside = [n for n in self._below(node, by_id) if KINDS.get(_value(n, "role"))]
            if not inside:
                self._put(f"{'#' * min(3, int(level))} {words(self.hide(no_cards(name)), TEXT)}" if name else "", (sid, bid), rect)
                self.brk()
                return None
            return True, None
        if role in {"image", "img", "graphics-document"}:
            if 3 <= len(name) and rect and rect[2] > 40 and rect[3] > 24:
                self._put(f'picture "{words(name, 60)}"', (sid, bid), rect)
            return None if role != "graphics-document" else (False, None)
        if role in {"row"}:
            return True, None
        if role in {"cell", "gridcell", "columnheader", "rowheader", "LayoutTableCell"}:
            if self._now and self._now[-1] != "|":
                self._now.append("|")
            return False, None
        if role in {"dialog", "alertdialog", "alert", "status", "progressbar", "meter"}:
            self.brk()
            if role in {"progressbar", "meter"}:
                self._put(f"{'progress' if role == 'progressbar' else 'gauge'} {clean(name, 40)} {_value(node, 'value')}".strip(), (sid, bid), rect)
                return None
            if role in {"dialog", "alertdialog"}:
                self._put(f'window "{words(self.hide(name), 60)}"' if name else "window", (sid, bid), rect)
            return True, None
        if i in doc.clicks and role == "generic" and rect and rect[2] > 4 and rect[3] > 4 and rect[3] < 400:
            inside = self._words(node, by_id)
            if 0 < len(inside) <= 160 and not any(KINDS.get(_value(n, "role")) for n in self._below(node, by_id)) and not self._inner_click(node, by_id, doc):
                thing = Thing(sid, bid, "part", clean(inside, NAME), frame)
                ref = self.ref_of(thing)
                self._put(f'{ref} part "{words(self.hide(no_cards(thing.name)))}"', (sid, bid), rect, ref)
                return None
        return block, None

    def _below(self, node: Mapping[str, Any], by_id: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        out, stack = [], list(reversed(node.get("childIds") or ()))
        while stack and len(out) < 400:
            n = by_id.get(stack.pop())
            if n is not None:
                out.append(n)
                stack.extend(reversed(n.get("childIds") or ()))
        return out

    def _words(self, node: Mapping[str, Any], by_id: Mapping[str, Any]) -> str:
        out, stack, n = [], list(reversed(node.get("childIds") or ())), 0
        while stack and n < 400:
            n += 1
            one = by_id.get(stack.pop())
            if one is None:
                continue
            if _value(one, "role") in STATIC:
                out.append(_value(one, "name"))
            else:
                stack.extend(reversed(one.get("childIds") or ()))
        return clean(" ".join(out))

    def _inner_click(self, node: Mapping[str, Any], by_id: Mapping[str, Any], doc: Doc) -> bool:
        return any(doc.at.get(int(n.get("backendDOMNodeId") or 0), -1) in doc.clicks and _value(n, "role") == "generic" for n in self._below(node, by_id))

    def _thing(self, sid: str, frame: str, kind: str, name: str, node: Mapping[str, Any], doc: Doc, rect: Any, by_id: Mapping[str, Any]) -> None:
        bid = int(node.get("backendDOMNodeId") or 0)
        attrs = doc.attrs(bid)
        if attrs.get("type", "").lower() == "file":
            kind = "file box"
        if not name:
            name = clean(attrs.get("title") or attrs.get("placeholder") or attrs.get("aria-label") or attrs.get("alt") or (self._words(node, by_id) if kind not in FILLS else ""))
        secret = kind in FILLS | {"choice"} and (is_secret(attrs, name) or (sid, bid) in self.secret_before)
        value = _value(node, "value")
        off = _prop(node, "disabled") is True
        thing = Thing(sid, bid, kind, clean(name, NAME), frame, secret, off, str(_prop(node, "url") or ""))
        ref = self.ref_of(thing)
        said = words(self.hide(no_cards(name)))
        if self._now and kind != "link" and said and not self._now[-1].startswith("[") and _same(self._now[-1]) == _same(said):  # its label stands before it
            self._now.pop()
            self._keys.pop()
        if kind == "link":
            away = self._away(thing.url)
            self._put(f"[{ref} {said or 'link without a name'}{away}]", (sid, bid), rect, ref)
            return
        out = [f'{ref} {kind} "{said}"' if said else f"{ref} {kind} without a name"]
        if secret:
            self.secrets.add((sid, bid))
            self.filled = self.filled or bool(value)
            out.append("(only the person fills this; it is " + ("filled)" if value else "empty)"))
        elif kind in FILLS:
            out.append(f'= "{words(self.hide(no_cards(value)), 120)}"' if value else "(empty)")
        elif kind == "choice":
            options = [_value(n, "name") for n in self._below(node, by_id) if _value(n, "role") in {"MenuListOption", "option"}]
            out.append(f'= "{words(value, 60)}"' if value else "(nothing chosen)")
            if options:
                shown = ", ".join(words(o, 30) for o in options[:8] if o)
                out.append(f"of: {shown}" + (f" and {len(options) - 8} more" if len(options) > 8 else ""))
        elif kind == "slider":
            out.append(f"= {value}")
        checked = _prop(node, "checked")
        if checked is not None:
            out.append({"true": "(on)", "mixed": "(partly)"}.get(str(checked).lower(), "(off)"))
        if _prop(node, "pressed") in ("true", True):
            out.append("(pressed)")
        if _prop(node, "selected") is True and kind in {"tab", "option", "item"}:
            out.append("(chosen)")
        if (open_ := _prop(node, "expanded")) is not None and kind != "choice":
            out.append("(open)" if open_ else "(closed)")
        if off:
            out.append("(greyed out)")
        if _prop(node, "required") is True and not value and not secret:
            out.append("(needed)")
        if str(_prop(node, "invalid") or "false") not in {"false", "False"}:
            out.append("(marked as wrong)")
        self._put(" ".join(out), (sid, bid), rect, ref)
        self._name = _same(said)
        if kind in FILLS | {"choice", "file box"}:
            self.brk()

    def _away(self, url: str) -> str:
        """Where a link goes when that is another website, so that nobody is surprised by it."""
        try:
            host = (urlsplit(url).hostname or "").removeprefix("www.")
        except ValueError:
            return ""
        here = self.page_host.removeprefix("www.")
        if not host or not here or host == here or host.endswith("." + here) or here.endswith("." + host):
            return ""
        return f" -> {clean(host, 40)}"


def window(lines: list[Line], height: float, budget: int, *, whole: bool = False) -> tuple[list[Line], int, int]:
    """What fits in one look: from the first line on the screen and on, until ``budget`` letters are used. Also how many stand above and below."""
    if sum(len(x.text) + 1 for x in lines) <= budget:
        return lines, 0, 0
    first = 0 if whole else next((n for n, x in enumerate(lines) if x.bottom > 0 and x.top < height), 0)
    used, last = 0, first
    while last < len(lines) and used + len(lines[last].text) + 1 <= budget:
        used += len(lines[last].text) + 1
        last += 1
    return lines[first:max(last, first + 1)], first, len(lines) - max(last, first + 1)
