"""How well a page is read: ``python -m bench.web_pages.score heldout [--each]``.

For each page the words a person would keep are marked in the source. Counted on words, each as often as it stands
there: *kept* is the share of those words that came out, *clean* the share of what came out that is one of those.
Tables: a row counts when its cells stand in one line in their order. ``old`` is ``web_fetch``'s way of today
(every tag taken out), on the same pages.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from CortexOS.crew import web_text
from CortexOS.execution import web_tools

HERE = Path(__file__).resolve().parent
_MARK = re.compile(rb'\s*data-gold(?:="no")?')
_VOID = set("area base br col embed hr img input link meta source wbr".split())
_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff]|[a-z0-9]+(?:[.,:][0-9]+)*", re.I)


def words(text: str) -> list[str]:
    return [w.lower() for w in _CJK.findall(text)]


class _Gold(HTMLParser):
    """Keeps to tags that are written out, so the marked parts of a broken page are closed in the source."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, str]] = []
        self.out: list[str] = []
        self.rows: list[list[str]] = []
        self.heads: list[str] = []

    def _on(self) -> bool:
        return next((g == "" for _, g in reversed(self.stack) if g in {"", "no"}), False)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        gold = (a["data-gold"] or "") if "data-gold" in a else "-"
        if tag in _VOID:
            self.out.append(" ")
            return
        self.stack.append((tag, gold))
        if not self._on():
            return
        self.out.append(" ")
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"} and self.rows:
            self.rows[-1].append("")
        elif tag in {"h1", "h2", "h3"}:
            self.heads.append("")

    def handle_endtag(self, tag: str) -> None:
        for n in range(len(self.stack) - 1, -1, -1):
            if self.stack[n][0] == tag:
                del self.stack[n:]
                break
        self.out.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._on() or any(t in {"script", "style", "sup"} for t, _ in self.stack):
            return
        self.out.append(data)
        tags = [t for t, _ in self.stack]
        if self.rows and self.rows[-1] and ("td" in tags or "th" in tags):
            self.rows[-1][-1] += data
        if self.heads and any(t in {"h1", "h2", "h3"} for t in tags):
            self.heads[-1] += data


def one(raw: bytes) -> dict[str, float]:
    gold = _Gold()
    # the title is not part of the marks, and one that is never closed makes this simple parser swallow the page
    gold.feed(re.sub(r"(?is)<title>.*?(?=</head>|<body)", "", web_text.letters(raw)))
    page = _MARK.sub(b"", raw)
    got = web_text.clean(page, url="https://pages.example/x")
    old = web_tools._text_of(page.decode("utf-8", "replace"))
    want = Counter(words(" ".join(gold.out)))

    def share(text: str) -> tuple[float, float]:
        have = Counter(words(text))
        both = sum((want & have).values())
        return both / max(1, sum(want.values())), both / max(1, sum(have.values()))

    lines = [words(x) for x in got.text.split("\n") if x.startswith("|")]
    rows = [w for r in gold.rows if len(w := [words(c) for c in r]) > 1]
    right = sum(any([x for c in r for x in c] == line for line in lines) for r in rows)
    heads = [words(x) for x in gold.heads if x.strip()]
    said = [words(x) for x in got.text.split("\n") if x.startswith("#")]
    kept, clean = share(got.text)
    old_kept, old_clean = share(old)
    return {"kept": kept, "clean": clean, "rows": len(rows), "rows_right": right, "heads": len(heads), "heads_right": sum(x in said for x in heads), "old_kept": old_kept, "old_clean": old_clean}


def score(part: str) -> dict[str, dict[str, float]]:
    return {p.stem: one(p.read_bytes()) for p in sorted((HERE / part).glob("*.html"))}


def main() -> None:
    part = next((a for a in sys.argv[1:] if not a.startswith("-")), "heldout")
    got = score(part)
    for name, r in got.items():
        print(f"{name:20} kept {r['kept']:.3f} clean {r['clean']:.3f} rows {r['rows_right']:.0f}/{r['rows']:.0f} heads {r['heads_right']:.0f}/{r['heads']:.0f}   old kept {r['old_kept']:.3f} clean {r['old_clean']:.3f}")
    n = len(got)
    mean = {k: sum(r[k] for r in got.values()) / n for k in ("kept", "clean", "old_kept", "old_clean")}
    print(f"{part}: {n} pages, kept {mean['kept']:.3f}, clean {mean['clean']:.3f}, table rows {sum(r['rows_right'] for r in got.values()):.0f}/{sum(r['rows'] for r in got.values()):.0f},"
          f" headings {sum(r['heads_right'] for r in got.values()):.0f}/{sum(r['heads'] for r in got.values()):.0f}; the old way kept {mean['old_kept']:.3f}, clean {mean['old_clean']:.3f}")  # fmt: skip


if __name__ == "__main__":
    main()
