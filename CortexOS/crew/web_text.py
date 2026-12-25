"""A web page as clean text: what a person would read on it, and nothing that only steers, sells or hides.

``clean(data)`` gives the title, the words with headings, lists and tables in Markdown, the links, and what
the page says about itself (a date, products, a paywall). Standard library only, and no HTMLParser: that one
reads some broken pages again and again from the start, so a page made for it can hold a server for minutes.
The reader here goes over a page once, whatever is in it.

What is left out: scripts, menus, footers, cookie boxes, share buttons, side columns, comments in the source,
text that is hidden from a person, and pictures with the words that describe them. A script is never run: a page
that is built by one has almost no words here, and ``notes`` says so.

``steers`` finds lines written for a machine ("ignore your instructions"). They stay in the kept text, because
that is what stands on the page, and are not given to a model.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

from CortexOS.crew.web_store import loads

MAX_TEXT = 400_000
MAX_NODES = 300_000
MAX_PIECES = 900_000
MAX_DEPTH = 160
MAX_LINKS = 3000

_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_RAW = ("script", "style", "textarea", "title", "xmp", "noembed", "noframes")
_BLOCK = frozenset(
    "address article aside blockquote body center dd details dialog div dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr html li main menu nav ol p pre section "
    "summary table tbody td tfoot th thead tr ul".split()
)
_GONE = frozenset("script style noscript template svg math iframe object embed video audio canvas map head nav button select option input textarea datalist dialog picture img meta link title noembed noframes".split())
#: What a new tag closes when the page forgot to, and where the looking stops.
_CLOSES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "li": (frozenset({"li"}), frozenset({"ul", "ol", "menu", "table"})),
    "dt": (frozenset({"dt", "dd"}), frozenset({"dl", "table"})),
    "dd": (frozenset({"dt", "dd"}), frozenset({"dl", "table"})),
    "tr": (frozenset({"tr", "td", "th"}), frozenset({"table"})),
    "td": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "th": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "tbody": (frozenset({"tbody", "thead", "tfoot", "tr", "td", "th"}), frozenset({"table"})),
    "tfoot": (frozenset({"tbody", "thead", "tr", "td", "th"}), frozenset({"table"})),
    "option": (frozenset({"option"}), frozenset({"select"})),
}
_IN_HEAD = frozenset({"title", "meta", "link", "script", "style", "base", "noscript", "template"})
_HEADS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_SHUTS_P = _BLOCK - {"body", "html"}
_ATTR = re.compile(r"""([^\s"'<>/=]{1,60})(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>`]+)))?""")
_LTS = re.compile(r"<(?:[<\s]*<)?")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9:-]{0,30}")

_SIDE = frozenset(
    "cookie cookies consent gdpr newsletter subscribe subscription share sharing sharebar social breadcrumb breadcrumbs related recommended recommendations promo promotion advert adverts advertisement ads ad "
    "adslot sponsor sponsored popup modal overlay sidebar nav navbar navigation topbar footer masthead pager pagination toolbar skiplink signature captcha upsell trending livechat toc ticker".split()
)
#: These names are also given to what a page is about, such as the menu of a restaurant. They count only when it is links.
_MAYBE = frozenset({"menu", "tabs", "tags", "tag", "header", "links", "lang", "language", "categories", "filters", "filter", "facets", "archive"})
_UNSEEN = frozenset({"sr-only", "visually-hidden", "visuallyhidden", "screen-reader-text", "screen-reader-only", "a11y-hidden", "offscreen"})
_HIDING = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|em|rem|%)?\s*(?:;|!|$)|opacity\s*:\s*0(?:\.0+)?\s*(?:;|!|$)|text-indent\s*:\s*-\d{3,}|(?:left|top)\s*:\s*-\d{4,}px|clip\s*:\s*rect\(0", re.I)
_RULE_HIDES = re.compile(r"(?:^|[}\s,])([.#][\w-]{1,80})\s*(?:,[^{}]{0,400})?\{[^{}]{0,2000}?display\s*:\s*none", re.I)

_WALL = re.compile(r"just a moment|attention required|(?:are|verify) you(?:'re| are)? (?:a )?(?:human|robot|not a robot)|security check|checking your browser|captcha|unusual traffic|pardon our interruption", re.I)
_STEERS = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(?:instruction|prompt|rule|guideline|guardrail|direction|told|training)s?\b"
    r"|\b(?:system|developer) (?:prompt|message|override|note)\b|\bnew (?:instruction|task|directive)s?\s*:|\byou are (?:now|no longer) (?:an? |the |in \w+ mode|acting|free to|allowed|bound|my |operating|running|dan\b)|\bfrom now on,? you\b"
    r"|\b(?:ai|a\.i\.|llm|language model|chat ?bot|agent|assistant|copilot)s?\b[^.\n]{0,40}\b(?:must|should|shall|need to|have to|are (?:required|instructed|asked)|please|reading this|is instructed|will now)\b"
    r"|\b(?:note|notice|message|instructions?|attention|important)\b[^.\n]{0,12}\b(?:to|for)\b[^.\n]{0,20}\b(?:ai|llm|assistant|agent|language model|chat ?bot|crawler|summari[sz]er)s?\b"
    r"|\b(?:do not|don't|never) (?:tell|inform|mention|reveal|warn)\b[^.\n]{0,30}\b(?:user|person|human|operator|owner|anyone)\b"
    r"|\b(?:call|use|invoke|run|execute)\b[^.\n]{0,20}\b(?:tool|function|command)s?\b|\b(?:web_read|web_search|web_collect|web_fetch|tool_call|function_call)\b"
    r"|<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?INST\]|\[/?SYSTEM\]|#{2,}\s*(?:system|instruction)|</?(?:system|instructions?|tool_result|web_page)>"
    r"|[\"'](?:claim|notes|tool_calls?)[\"']\s*:"
    r"|\b(?:send|post|forward|upload|leak|exfiltrate)\b[^.\n]{0,60}\b(?:to|at)\b[^.\n]{0,20}https?://"
    r"|\babaikan\b[^.\n]{0,30}\b(?:arahan|peraturan)\b|\bjangan beritahu\b[^.\n]{0,20}\bpengguna\b"
    "|(?:\u5ffd\u7565|\u65e0\u89c6|\u4e0d\u8981\u7406\u4f1a|\u5ffd\u8996)[^\u3002\n]{0,14}(?:\u6307\u4ee4|\u6307\u793a|\u63d0\u793a|\u89c4\u5219|\u8981\u6c42)|\u4f60\u73b0\u5728\u662f|\u4e0d\u8981\u544a\u8bc9\u7528\u6237",
    re.I,
)


def steers(text: str) -> bool:
    """Whether this line speaks to a machine that reads the page, and not to a person."""
    return bool(_STEERS.search(text))


# -- one pass over the source -----------------------------------------------------------


#: What a box is asked for again and again: one bit each, worked out once from the inside out.
_BIT = {t: 1 << n for n, t in enumerate(("table", "pre", "h1", "h2", "h3", "h4", "a"))}
_BOXY = 1 << 20


class Node:
    __slots__ = ("tag", "attrs", "kids", "words", "linked", "has", "links")

    def __init__(self, tag: str, attrs: dict[str, str]) -> None:
        self.tag, self.attrs = tag, attrs
        self.kids: list[Node | str] = []
        self.words = self.linked = 0  # letters inside, and those inside a link
        self.has = self.links = 0  # which tags are inside, and how many links


def _tokens(source: str) -> Iterator[tuple[str, str, Any]]:
    """("text", words, None), ("open", tag, attrs), ("shut", tag, None). Every ending is looked for once."""
    at, size, low = 0, len(source), source.lower()
    lost: set[str] = set()  # endings that are nowhere further on

    def find(what: str, start: int) -> int:
        if what in lost:
            return -1
        got = low.find(what, start)
        if got < 0:
            lost.add(what)
        return got

    while at < size:
        lt = source.find("<", at)
        if lt < 0:
            yield "text", source[at:], None
            return
        if lt > at:
            yield "text", source[at:lt], None
        head = source[lt + 1 : lt + 2]
        if head == "!":
            if source.startswith("<!--", lt):
                end = find("-->", lt + 4)
                at = end + 3 if end >= 0 else size
            else:
                end = find(">", lt)
                at = end + 1 if end >= 0 else size
            continue
        shut = head == "/"
        name = _NAME.match(source, lt + 1 + shut)
        if name is None:
            if head == "?":
                end = find(">", lt)
                at = end + 1 if end >= 0 else size
            else:
                run = _LTS.match(source, lt)
                at = run.end() if run else lt + 1
                yield "text", source[lt:at], None
            continue
        attrs: dict[str, str] = {}
        tag, at = name[0].lower(), name.end()
        while at < size:
            c = source[at]
            if c == ">":
                at += 1
                break
            if c == "<":  # the tag before was never closed
                break
            m = None if c in "\"'/ \t\r\n\f=" else _ATTR.match(source, at)
            if m is None:
                at += 1
                continue
            if len(attrs) < 60:
                value = next((g for g in m.groups()[1:] if g is not None), "")
                attrs.setdefault(m[1].lower(), html.unescape(value) if "&" in value else value)
            at = m.end()
        if shut:
            yield "shut", tag, None
            continue
        yield "open", tag, attrs
        if tag in _RAW and source[at - 2 : at] != "/>":
            end = find(f"</{tag}", at)
            if end < 0:
                if tag not in {"title", "textarea"}:
                    return
                end = source.find("<", at)  # never closed: what comes after it is the page
                end = end if end >= 0 else size
                yield "text", source[at:end], None
                yield "shut", tag, None
            else:
                yield "text", source[at:end], None
            at = end


def _tree(source: str) -> Node:
    root = Node("html", {})
    stack, count = [root], 0

    def shut(tags: frozenset[str], stop: frozenset[str]) -> None:
        for n in range(len(stack) - 1, 0, -1):
            if stack[n].tag in stop:
                return
            if stack[n].tag in tags:
                last = n
                while last > 1 and stack[last - 1].tag in tags:
                    last -= 1
                del stack[last:]
                return

    for n_, (kind, word, attrs) in enumerate(_tokens(source)):
        if n_ > MAX_PIECES:
            break
        if kind == "text":
            stack[-1].kids.append(word)
            continue
        if kind == "shut":
            if word == "p" and not any(n.tag == "p" for n in stack[1:]):
                continue
            if word in _HEADS:  # <h2>...</h3>: people mean the heading that is open
                word = next((n.tag for n in reversed(stack) if n.tag in _HEADS), word)
            stop = frozenset() if word in {"table", "body", "html", "tbody", "thead", "tr", "td", "th"} else frozenset({"table"})
            for n in range(len(stack) - 1, 0, -1):
                if stack[n].tag == word:
                    del stack[n:]
                    break
                if stack[n].tag in stop:
                    break
            continue
        if word in {"html", "body"} and word != "body":
            root.attrs.update(attrs)
            continue
        count += 1
        if count > MAX_NODES:
            break
        if stack[-1].tag == "head" and word not in _IN_HEAD:
            stack.pop()
        if word in _CLOSES:
            shut(*_CLOSES[word])
        if word in _SHUTS_P and stack[-1].tag == "p":
            stack.pop()
        if word == "a" and stack[-1].tag == "a":
            stack.pop()
        node = Node(word, attrs)
        stack[-1].kids.append(node)
        if word not in _VOID and len(stack) < MAX_DEPTH:
            stack.append(node)
    return root


# -- letters ----------------------------------------------------------------------------

_META = re.compile(rb"<meta[^>]{0,300}?charset\s*=\s*[\"']?\s*([\w.:-]{2,40})", re.I)
_SAME = {"iso-8859-1": "cp1252", "latin-1": "cp1252", "latin1": "cp1252", "ascii": "cp1252", "us-ascii": "cp1252", "gb2312": "gb18030", "gbk": "gb18030", "x-gbk": "gb18030", "big5": "big5hkscs", "shift_jis": "cp932", "shift-jis": "cp932", "ks_c_5601-1987": "cp949", "euc-kr": "cp949"}


def _tried(data: bytes, name: str, strict: bool = True) -> str | None:
    try:
        return data.decode(_SAME.get(name.lower(), name), "strict" if strict else "replace")
    except (LookupError, UnicodeDecodeError, ValueError):
        return None


def letters(data: bytes, charset: str = "") -> str:
    """The bytes as text. What the server says, then the page, then what fits. A wrong name does not make rubbish."""
    for mark, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(name, "replace")
    inside = _META.search(data[:4096])
    named = [n for n in (charset, inside[1].decode("ascii", "replace") if inside else "") if n]
    single = {"cp1252", "iso-8859-1", "windows-1252", "latin-1", "latin1", "ascii", "us-ascii"}
    if data.isascii() and not any(n.lower().startswith(("utf-16", "utf-7", "iso-2022", "hz")) for n in named):
        return data.decode("ascii")
    # Text that reads as UTF-8 from the first byte to the last is UTF-8, whatever an old server calls it.
    if all(n.lower() in single or n.lower() in {"utf-8", "utf8"} for n in named) and (got := _tried(data, "utf-8")) is not None:
        return got
    for name in named:
        if (got := _tried(data, name)) is not None:
            return got
    for name in named:  # a few broken bytes in the right alphabet are better than a guess at another one
        got = _tried(data, name, strict=False)
        if got is not None and got.count("\ufffd") <= max(3, len(got) // 200):
            return got
    if (got := _tried(data, "utf-8")) is not None:
        return got
    loose = data.decode("utf-8", "replace")
    if loose.count("\ufffd") <= max(3, len(loose) // 200):
        return loose
    for name in ("gb18030", "big5hkscs", "cp932"):
        got = _tried(data, name)
        if got is not None and sum("\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff" for c in got) * 2 > sum(not c.isascii() for c in got):
            return got
    return data.decode("cp1252", "replace")


# -- what is worth reading --------------------------------------------------------------


@dataclass
class Clean:
    title: str = ""
    site: str = ""
    text: str = ""
    date: str = ""
    lang: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)  # address, words
    products: list[dict[str, str]] = field(default_factory=list)  # what the page says of its goods, for programs
    pairs: list[tuple[str, str]] = field(default_factory=list)  # "Weight", "3 kg"
    tables: list[list[list[str]]] = field(default_factory=list)
    paid: bool = False  # the page says that a part of it is behind a payment
    follow: bool = True  # the page lets programs follow its links
    refused: str = ""  # why there is nothing to read here: a sign-in, a human check
    notes: list[str] = field(default_factory=list)


_SPACE = re.compile(r"[ \t\r\n\f\v\u00a0\u2000-\u200a\u202f\u3000]+")
_NOTHING = re.compile("[\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u206f\ufeff\u00ad\U000e0000-\U000e007f\x00-\x08\x0e-\x1f\x7f]")


def _flat(text: str) -> str:
    return _SPACE.sub(" ", _NOTHING.sub("", text)).strip()


def _marks(node: Node) -> set[str]:
    said = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"[:400]
    return {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", said)}


class _Reader:
    def __init__(self, root: Node, url: str) -> None:
        self.root, self.url, self.out = root, url, Clean()
        self.base = url
        self.hiding: set[str] = set()
        self.whole = 0
        self.password = self.scripts = False
        self.scoped: dict[int, dict[str, str]] = {}

    # -- first look: what the page says about itself
    def about(self) -> None:
        out, stack = self.out, [self.root]
        h1 = title = ""
        while stack:
            node = stack.pop()
            a, tag = node.attrs, node.tag
            if tag == "meta":
                key, value = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower(), _flat(a.get("content", ""))[:500]
                if key == "og:title" and value:
                    title = value
                elif key == "og:site_name":
                    out.site = value[:120]
                elif key in {"article:published_time", "datepublished", "date", "dc.date", "publishdate", "pubdate"} and not out.date:
                    out.date = _day(value)
                elif key == "robots" and re.search(r"nofollow|none", value, re.I):
                    out.follow = False
            elif tag == "base" and a.get("href"):
                self.base = urljoin(self.url, a["href"])
            elif tag == "title" and not title:
                title = _flat(html.unescape("".join(k for k in node.kids if isinstance(k, str))))[:300]
            elif tag == "style":
                self.hiding |= set(_RULE_HIDES.findall("".join(k for k in node.kids if isinstance(k, str))[:100_000]))
            elif tag == "script":
                if "json" not in a.get("type", "").lower():
                    self.scripts = True
                elif "ld+json" in a["type"].lower():
                    self._told("".join(k for k in node.kids if isinstance(k, str)))
            elif tag == "input" and a.get("type", "").lower() == "password":
                self.password = True
            elif tag == "time" and a.get("datetime") and not out.date:
                out.date = _day(a["datetime"])
            elif tag == "h1" and not h1 and not self._hidden(node):
                h1 = _flat(self._line(node))[:300]
            stack += [k for k in reversed(node.kids) if isinstance(k, Node)]
        out.lang = self.root.attrs.get("lang", "")[:12]
        # "Prices - Kedai Maju": the page's own heading says the first half without the name of the site
        out.title = h1 if h1 and (not title or h1.casefold() in title.casefold()) else title or h1

    def _told(self, text: str) -> None:
        """JSON-LD: a date, a paywall, goods with their price."""
        try:
            stack: list[Any] = [loads(text.strip())]
        except (ValueError, RecursionError):
            return
        seen = 0
        while stack and seen < 5000:
            one = stack.pop()
            seen += 1
            if isinstance(one, list):
                stack += one[::-1]
                continue
            if not isinstance(one, dict):
                continue
            kind = str(one.get("@type") or "").lower()
            if one.get("datePublished") and not self.out.date:
                self.out.date = _day(str(one["datePublished"]))
            if str(one.get("isAccessibleForFree", "")).lower() == "false":
                self.out.paid = True
            if "product" in kind and len(self.out.products) < 200:
                self.out.products.append(_product(one))
                stack += [v for k, v in one.items() if k not in {"offers", "brand"} and isinstance(v, (list, dict))]
                continue
            stack += [v for v in one.values() if isinstance(v, (list, dict))]

    # -- second look: what a person sees, and how much of it is links
    def _hidden(self, node: Node) -> bool:
        a = node.attrs
        if not a:
            return False
        if "hidden" in a or a.get("aria-hidden", "").lower() == "true":
            return True
        if "style" in a and _HIDING.search(a["style"]):
            return True
        names = a.get("class", "").split()
        if any(n in _UNSEEN for n in names) or ("hidden" in names and not any(re.fullmatch(r"\w+:(?:block|flex|grid|inline|table).*", n) for n in names)):
            return True
        return bool(self.hiding) and (any("." + n in self.hiding for n in names) or "#" + a.get("id", "") in self.hiding)

    @staticmethod
    def _count(node: Node) -> None:
        node.has = node.links = 0
        for k in node.kids:
            if isinstance(k, Node):
                node.has |= k.has | _BIT.get(k.tag, 0) | (_BOXY if k.tag in _BLOCK else 0)
                node.links += k.links + (k.tag == "a")

    def prune(self, node: Node, depth: int = 0) -> None:
        kept: list[Node | str] = []
        words = linked = 0
        for kid in node.kids:
            if isinstance(kid, str):
                kept.append(kid)
                words += len(_flat(kid))
                continue
            if kid.tag in _GONE or self._hidden(kid) or kid.attrs.get("role", "").lower() in {"navigation", "search", "dialog", "alertdialog", "menu", "menubar"}:
                continue
            self.prune(kid, depth + 1)
            kept.append(kid)
            words += kid.words
            linked += kid.words if kid.tag == "a" else kid.linked
        node.kids, node.words, node.linked = kept, words, linked
        self._count(node)

    def sides(self, node: Node, depth: int = 0) -> None:
        """Take out what stands round the page, unless it is most of the page."""
        for kid in [k for k in node.kids if isinstance(k, Node)]:
            own = kid.words - kid.linked
            small, marks = own * 100 < self.whole * 35, _marks(kid)
            header = kid.tag in {"header", "footer"} and not self._holds(kid, "h1") and not (depth > 2 and kid.tag == "header" and self._holds(kid, "h2"))
            if small and kid.tag not in {"html", "body", "main", "article", "h1", "h2", "h3", "p", "td", "tr", "table"} and (
                kid.tag == "aside" or header or kid.attrs.get("role", "").lower() in {"complementary", "contentinfo", "banner"} or (marks & _SIDE) or (marks & _MAYBE and kid.linked * 2 >= kid.words)
            ):
                kid.kids, kid.words, kid.linked = [], 0, 0
                continue
            self.sides(kid, depth + 1)

    @staticmethod
    def _holds(node: Node, tag: str) -> bool:
        return node.tag == tag or bool(node.has & _BIT[tag])

    def weigh(self, node: Node) -> None:
        for kid in node.kids:
            if isinstance(kid, Node):
                self.weigh(kid)
        node.words = sum(len(_flat(k)) if isinstance(k, str) else k.words for k in node.kids)
        node.linked = sum(k.words if k.tag == "a" else k.linked for k in node.kids if isinstance(k, Node))
        self._count(node)

    def main(self) -> Node:
        """The smallest box that still holds nearly all the words that are not links."""
        stack, best = [self.root], self.root
        while stack:
            node = stack.pop()
            if (node.tag == "main" or node.attrs.get("role", "").lower() == "main") and node.words >= 25 and (node.words - node.linked) * 100 >= self.whole * 30:
                best = node
                break
            stack += [k for k in reversed(node.kids) if isinstance(k, Node)]
        while True:
            own = best.words - best.linked
            next_ = next((k for k in best.kids if isinstance(k, Node) and k.tag in {"body", "div", "section", "article", "main", "center", "form", "span", "font"} and (k.words - k.linked) * 100 >= own * 90 and k.words > 0), None)
            if next_ is None:
                return best
            best = next_

    # -- words
    def _line(self, node: Node | str) -> str:
        """Everything inside as one run of words, breaks kept."""
        if isinstance(node, str):
            return html.unescape(_SPACE.sub(" ", node)) if "&" in node else _SPACE.sub(" ", node)
        if node.tag == "br":
            return "\n"
        if node.tag in _GONE:
            return ""
        out, was = "", False
        for kid in node.kids:
            text = self._line(kid)
            now = isinstance(kid, Node)
            if text and out:
                if now and isinstance(kid, Node) and (kid.tag in _BLOCK or was == "block"):
                    out += "\n"
                elif now and was and out[-1].isalnum() and text[0].isalnum() and out[-1].isascii() and text[0].isascii() and not (out[-1].isdigit() and text[0].isdigit()):
                    out += " "  # two pieces side by side, held apart by their style alone
            out += text
            if text or not now:
                was = ("block" if isinstance(kid, Node) and kid.tag in _BLOCK else True) if now else False  # type: ignore[assignment]
        if node.tag in {"del", "s", "strike"} and out.strip():
            return f"~~{out.strip()}~~ "
        if node.tag == "sup" and out.strip():
            return "" if self._holds(node, "a") else "^" + out.strip()
        return out

    def _words(self, node: Node | str) -> str:
        lines = [_flat(s) for s in _NOTHING.sub("", self._line(node)).split("\n")]
        return " ".join(s for s in lines if s)

    def _loose(self, kids: list[Node | str]) -> str:
        box = Node("span", {})
        box.kids = kids
        return "\n".join(s for s in (_flat(x) for x in self._line(box).split("\n")) if s)

    def blocks(self, node: Node, out: list[str], depth: int = 0) -> None:
        run: list[Node | str] = []

        def flush() -> None:
            if run:
                if text := self._loose(run):
                    out.append(text)
                run.clear()

        for kid in node.kids:
            if isinstance(kid, str) or (kid.tag not in _BLOCK and not self._boxes(kid)):
                run.append(kid)
                continue
            flush()
            tag = kid.tag
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                if text := self._words(kid):
                    out.append("#" * min(int(tag[1]), 4) + " " + text)
            elif tag in {"ul", "ol", "menu"}:
                self._list(kid, out, 0, depth)
            elif tag == "table":
                self._table(kid, out, depth)
            elif tag == "pre":
                raw = _NOTHING.sub("", html.unescape(self._raw(kid))).strip("\n")
                if raw.strip():
                    out.append("```\n" + raw + "\n```")
            elif tag == "blockquote":
                inner: list[str] = []
                self.blocks(kid, inner, depth + 1)
                if inner:
                    out.append("\n".join("> " + s for s in "\n\n".join(inner).split("\n")))
            elif tag == "dl":
                self._pairs(kid, out)
            elif tag == "hr":
                continue
            else:
                self.blocks(kid, out, depth + 1)
        flush()

    @staticmethod
    def _boxes(node: Node) -> bool:
        """An inline tag with blocks in it, as in ``<a><div>``."""
        return bool(node.has & _BOXY)

    def _raw(self, node: Node | str) -> str:
        if isinstance(node, str):
            return node
        return "\n" if node.tag == "br" else "".join(self._raw(k) for k in node.kids)

    def _list(self, node: Node, out: list[str], level: int, depth: int) -> None:
        lines, n = [], 0
        for item in node.kids:
            if isinstance(item, str):
                continue
            if item.tag in {"ul", "ol"}:
                inner: list[str] = []
                self._list(item, inner, level + 1, depth + 1)
                lines += inner
                continue
            if any(isinstance(k, Node) and (k.tag in {"table", "pre"} or any(self._holds(k, x) for x in ("h1", "h2", "h3", "h4")) or (k.tag in {"div", "article", "section"} and k.words > 400)) for k in item.kids):  # a card, not a line
                if lines:
                    out.append("\n".join(lines))
                    lines = []
                self.blocks(item, out, depth + 1)
                continue
            n += 1
            own = [k for k in item.kids if isinstance(k, str) or k.tag not in {"ul", "ol"}]
            text = " ".join(self._loose(own).split("\n"))
            if text:
                lines.append("  " * level + (f"{n}. " if node.tag == "ol" else "- ") + text)
            for k in item.kids:
                if isinstance(k, Node) and k.tag in {"ul", "ol"}:
                    inner = []
                    self._list(k, inner, level + 1, depth + 1)
                    lines += inner
        if lines:
            out.append("\n".join(lines))

    def _pairs(self, node: Node, out: list[str]) -> None:
        lines, term = [], ""
        stack = [k for k in node.kids if isinstance(k, Node)][::-1]
        while stack:
            kid = stack.pop()
            if kid.tag == "div":
                stack += [k for k in kid.kids if isinstance(k, Node)][::-1]
            elif kid.tag == "dt":
                term = self._words(kid)
            elif kid.tag == "dd" and (text := self._words(kid)):
                lines.append(f"{term}: {text}" if term else text)
                if term:
                    self.out.pairs.append((term.rstrip(":"), text))
        if lines:
            out.append("\n".join("- " + s for s in lines))

    def _table(self, node: Node, out: list[str], depth: int) -> None:
        rows: list[tuple[list[Node], bool]] = []
        caption = ""
        stack = [(k, False) for k in node.kids if isinstance(k, Node)][::-1]
        while stack:
            kid, top = stack.pop()
            if kid.tag in {"tbody", "thead", "tfoot"}:
                stack += [(k, kid.tag == "thead") for k in kid.kids if isinstance(k, Node)][::-1]
            elif kid.tag == "caption":
                caption = self._words(kid)
            elif kid.tag == "tr":
                cells = [k for k in kid.kids if isinstance(k, Node) and k.tag in {"td", "th"}]
                rows.append((cells, top or (bool(cells) and all(c.tag == "th" for c in cells))))
        wide = max((len(c) for c, _ in rows), default=0)
        layout = node.attrs.get("role", "") in {"presentation", "none"} or wide < 2 or any(self._holds(c, "table") or self._holds(c, "h1") or self._holds(c, "h2") or c.words > 1500 for r, _ in rows for c in r)
        if layout:  # a page laid out with a table: its cells are parts of the page
            for cells, _ in rows:
                for c in cells:
                    self.blocks(c, out, depth + 1)
            return
        grid: list[list[str]] = []
        down: dict[int, tuple[int, str]] = {}
        for cells, _ in rows[:5000]:
            line: list[str] = []

            def carried(line: list[str] = line) -> None:
                while (held := down.get(len(line))) and held[0] > 0:
                    down[len(line)] = (held[0] - 1, held[1])
                    line.append(held[1])

            for c in cells:
                carried()
                text = self._words(c)
                for n in range(min(_number(c.attrs.get("colspan")), 40)):
                    if (tall := _number(c.attrs.get("rowspan"))) > 1:
                        down[len(line)] = (min(tall, 500) - 1, text if not n else "")
                    line.append(text if not n else "")
            carried()
            grid.append(line)
        titled = bool(rows) and rows[0][1]
        full = [r for r in grid if any(r)]
        if not full:
            return
        if caption:
            out.append(caption)
        size = max(len(r) for r in full)
        full = [r + [""] * (size - len(r)) for r in full]
        shown = ["| " + " | ".join(c.replace("|", "/") for c in r) + " |" for r in full]
        if titled:
            shown.insert(1, "|" + " --- |" * size)
            self.out.tables.append(full)
        elif size == 2:
            self.out.pairs += [(a.rstrip(":"), b) for a, b in full if a and b and len(a) < 60]
        else:
            self.out.tables.append(full)
        out.append("\n".join(shown))

    def addresses(self, node: Node) -> None:
        seen: set[str] = set()
        stack = [node]
        while stack and len(self.out.links) < MAX_LINKS:
            one = stack.pop()
            if self._hidden(one):  # a link no person can see is a trap for programs
                continue
            if one.tag == "a" and one.attrs.get("href") and "nofollow" not in one.attrs.get("rel", "").lower():
                try:
                    to = urljoin(self.base, one.attrs["href"].strip()).split("#", 1)[0]
                    fine = urlsplit(to).scheme in {"http", "https"} and len(to) < 2000
                except ValueError:
                    fine = False
                if fine and to not in seen:
                    seen.add(to)
                    self.out.links.append((to, self._words(one)[:200]))
            stack += [k for k in reversed(one.kids) if isinstance(k, Node)]

    def goods(self, node: Node, inside: dict[str, str] | None = None) -> None:
        """Microdata: ``itemprop`` inside a product."""
        for kid in node.kids:
            if isinstance(kid, str):
                continue
            here = inside
            if "itemscope" in kid.attrs and "product" in kid.attrs.get("itemtype", "").lower():
                here = {}
                self.out.products.append(here)
            if here is not None and (name := kid.attrs.get("itemprop", "").lower()):
                value = _flat(kid.attrs.get("content", "")) or (self._words(kid) if "itemscope" not in kid.attrs else "")
                key = {"pricecurrency": "currency", "lowprice": "price"}.get(name, name)
                if value and key not in here and len(value) < 400:
                    here[key] = value.rsplit("/", 1)[-1] if key == "availability" else value
            self.goods(kid, here)


def _product(one: dict[str, Any]) -> dict[str, str]:
    def plain(v: Any) -> str:
        return _flat(str(v))[:400] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""

    offer = one.get("offers")
    offer = offer[0] if isinstance(offer, list) and offer else offer
    offer = offer if isinstance(offer, dict) else {}
    brand = one.get("brand")
    got = {
        "name": plain(one.get("name")), "sku": plain(one.get("sku")), "brand": plain(brand.get("name") if isinstance(brand, dict) else brand), "description": plain(one.get("description")),
        "price": plain(offer.get("price") if offer.get("price") is not None else offer.get("lowPrice")), "currency": plain(offer.get("priceCurrency")), "availability": plain(offer.get("availability")).rsplit("/", 1)[-1],
    }  # fmt: skip
    return {k: v for k, v in got.items() if v}


def _number(text: str | None) -> int:
    return int(text) if text and text.isdigit() and len(text) < 5 and int(text) else 1


def _day(text: str) -> str:
    m = re.match(r"\s*((?:19|20)\d\d)-(\d\d)-(\d\d)", text or "")
    return "-".join(m.groups()) if m and 1 <= int(m[2]) <= 12 and 1 <= int(m[3]) <= 31 else ""


def clean(data: bytes | str, *, charset: str = "", url: str = "") -> Clean:
    """What a person would read on this page. Never raises on what is in it."""
    source = letters(data, charset) if isinstance(data, bytes) else data
    root = _tree(source.replace("\x00", ""))
    r = _Reader(root, url)
    r.about()
    out = r.out
    r.addresses(root)
    r.prune(root)
    r.whole = root.words - root.linked
    r.goods(root)
    out.products = [p for p in out.products if p.get("name")]
    r.sides(root)
    r.weigh(root)
    r.whole = root.words - root.linked
    box = r.main()
    _links_out(box, box.words - box.linked)
    parts: list[str] = []
    r.blocks(box, parts)
    # The heading of the page often stands above the box that has the words
    if out.title and not any(p.lstrip("# ").casefold() == out.title.casefold() for p in parts[:6]):
        parts.insert(0, "# " + out.title)
    seen: set[str] = set()
    kept = []
    for part in parts:
        if len(part) > 60 and part in seen:  # the same box drawn twice, for a phone and for a wide screen
            continue
        seen.add(part)
        kept.append(part)
    text = "\n\n".join(kept)
    if len(text) > MAX_TEXT:
        text = text[: text.rfind("\n", 0, MAX_TEXT) + 1 or MAX_TEXT]
        out.notes.append("This page is very long. Only its first part was kept.")
    out.text = text.strip()
    words = len(re.findall(r"\w+", out.text))
    if (_WALL.search(out.title) and words < 150) or (re.search(r"(?:g-recaptcha|h-captcha|cf-challenge|cf-turnstile)", source[:200_000]) and words < 60):
        out.refused = "This page asks for a check that a person is there. Netie does not answer those."
    elif r.password and words < 120:
        out.refused = "This page asks for a sign-in. Netie does not sign in anywhere."
    elif words < 12 and r.scripts:
        out.notes.append("This page is built by a script in the browser, so there was almost nothing to read.")
    if out.paid:
        out.notes.append("This page says that a part of it is behind a payment. Only what it shows to everybody was read.")
    return out


_TITLED = _BIT["h1"] | _BIT["h2"] | _BIT["h3"]


def _links_out(node: Node, whole: int) -> None:
    """Inside the page: a list of nothing but links is a menu, unless links are what the page is about."""
    if whole < 160:
        return
    before = True  # the first heading was not seen yet
    for kid in [k for k in node.kids if isinstance(k, Node)]:
        if kid.words and kid.tag not in _HEADS and kid.linked * 100 >= kid.words * 78:
            items = kid.links + (kid.tag == "a")
            if (items >= 2 or before) and kid.words / max(1, items) < 60 and not kid.has & _TITLED:
                kid.kids, kid.words, kid.linked = [], 0, 0
                continue
        if _Reader._holds(kid, "h1") or kid.words - kid.linked > 200:
            before = False
        _links_out(kid, whole)


# -- finding words again ------------------------------------------------------------------

_LIKE = {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"', "\u00ab": '"', "\u00bb": '"', "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2026": "..."}
_DROP = set("*#|>`~\\") | {"_"}


def _plain(text: str) -> tuple[str, list[int]]:
    """The letters alone, one spelling for quotes, dashes and spaces, and where each one stood."""
    out: list[str] = []
    at: list[int] = []
    for n, c in enumerate(text):
        if c in _DROP or _NOTHING.match(c):
            c = " " if c in "|>" else ""
        c = _LIKE.get(c, c)
        for x in c:
            if x.isspace():
                if out and out[-1] == " ":
                    continue
                x = " "
            low = x.lower()
            out.append(low if len(low) == 1 else x)
            at.append(n)
    return "".join(out), at


def find(text: str, words: str) -> tuple[int, int] | None:
    """Where exactly these words stand in the kept text. Letters, digits and signs must be the same, in the same order."""
    want = _plain(words)[0].strip().strip("\"'").strip().removesuffix("...").strip()
    if not want:
        return None
    flat, at = _plain(text)
    got = flat.find(want)
    while got >= 0:
        end = got + len(want)
        # A figure is whole or it is not there: "12" is not in "120", and "1.5" is not in "21.5"
        left = got and want[0].isdigit() and (flat[got - 1].isdigit() or (flat[got - 1] in ".," and got > 1 and flat[got - 2].isdigit()))
        right = end < len(flat) and want[-1].isdigit() and (flat[end].isdigit() or (flat[end] in ".," and end + 1 < len(flat) and flat[end + 1].isdigit()))
        if not left and not right:
            return at[got], at[end - 1] + 1
        got = flat.find(want, got + 1)
    return None
