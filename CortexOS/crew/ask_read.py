"""The files of one chat as the model may use them: a list, words to find, a place to open, and a calculation.

``Book`` is one file that was read, ready to be searched and counted. ``Shelf`` holds the books of a chat for one
question and gives each place it shows a number, ``[1]``, ``[2]``: the sources. Everything a tool says is also given
to ``ask_figures.Known``, with the file it stands in and what its column says of it, so what the answer may state is
exactly what was shown. What a calculation may prove is decided in ``ask_calc``.

Nothing is cut in silence. A list that is longer than its room says how much is left and how to get it, and a sum runs
over every row, through the same strict SELECT that helpers use (``table_calc.select``).
"""

from __future__ import annotations

import math
import re
import threading
import unicodedata
from bisect import bisect_right
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from CortexOS.crew import (
    ask_calc,
    ask_figures,
    ask_private,
    ask_words,
    find_index,
    table_calc,
)
from CortexOS.crew.file_read import FileText

OUT = 6000  # letters in what one tool says
LIST = 9000  # and in the list of the files
HITS = 8  # places one search shows
ROWS_SHOWN = 12  # rows of one table in a search
ROWS_OPEN = 60  # rows of one table in one look
KEPT_ROWS = 200  # rows of a calculation that the page shows behind a source
KEEP_BOOKS = 24
KINDS = {"pdf": "PDF", "xlsx": "Excel", "xls": "Excel", "csv": "table", "docx": "Word", "eml": "mail", "slides": "slides", "picture": "picture", "txt": "text", "zip": "zip"}
_KEYWORDS = frozenset("add all alter and as asc between by case check commit create cross default delete desc distinct drop else end except exists from full group having in index insert intersect into is join left like limit natural not null offset on or order outer primary references right select set table then to transaction union unique update using values view when where with".split())
#: Words that ask and find nothing.
_SMALL = frozenset(
    "a an and any are as at be been but by can compare did do does each for from give had has have how i if in is it its list me my not of on or our please say show tell than that the their them there these they this to "
    "us was we were what when where which who whom whose why will with would you your ada adakah apa apakah bagi berapa boleh dalam dan dari daripada dengan di ini itu kami ke kepada mana mereka oleh pada saya siapa tidak tolong untuk yang".split()
)
_SMALL_ZH = re.compile("[\u7684\u4e86\u662f\u5728\u548c\u4e0e\u6709\u8c01\u4ec0\u4e48\u54ea\u4e9b\u4e2a\u5417\u5462\u8bf7\u5e2e\u6211\u4f60\u4eec\u8fd9\u90a3\u600e\u6837\u591a\u5c11\u8fd8\u6ca1]")
_CJK = find_index._CJK


def fold(text: str) -> str:
    return text.lower() if text.isascii() else find_index._fold(text)


def real(read: FileText) -> list[int]:
    """The tables that are in the file. One that was only made out of the words of its pages says nothing new."""
    return [n for n, t in enumerate(read.tables) if not (t.derived and read.pages)]


def repeated(read: FileText) -> int:
    """Rows that repeat another row of their table exactly. They are counted like any other."""
    return sum(n - 1 for t in real(read) for n in Counter(map(tuple, read.tables[t].rows)).values())


def shown(value: Any) -> str:
    """A cell of a calculation as a person writes it: no 0.30000000000000004."""
    if value is None:
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return format(Decimal(repr(round(value, 6))).normalize(), "f")
    return f"({len(value)} bytes)" if isinstance(value, bytes) else str(value)


# -- one file ---------------------------------------------------------------------------


class Book:
    def __init__(self, file: str, name: str, read: FileText) -> None:
        self.id, self.name, self.read = file, name, read
        self.places: list[tuple[int, int]] = []  # (-1, page) or (table, row)
        texts: list[str] = [" ".join([name, *(label for t in read.tables for label in t.labels)])]
        self.places.append((-2, 0))  # the name and the headings: they say which file it is, and are no place to open
        for n, page in enumerate(read.pages):
            self.places.append((-1, n))
            texts.append(page.text)
        for t in real(read):
            table = read.tables[t]
            self.places += [(t, r) for r in range(len(table.rows))]
            texts += [" | ".join(row) for row in table.rows]
        self.starts, at = [], 0
        lines = []
        for text in texts:
            line = fold(unicodedata.normalize("NFC", text).replace("\n", " "))
            self.starts.append(at)
            lines.append(line)
            at += len(line) + 1
        self.solid = "\n".join(lines)
        self._typed: dict[int, tuple[table_calc._Table, list[list[Any]]]] = {}
        self._vocabulary: set[str] | None = None
        self._private: ask_private.Private | None = None
        self._says: dict[int, list[tuple[str, str, int]]] = {}
        self._lock = threading.Lock()

    def typed(self, n: int) -> tuple[table_calc._Table, list[list[Any]]]:
        with self._lock:
            if n not in self._typed:
                table = self.read.tables[n]
                made = table_calc._Table(table.name, self.name)
                self._typed[n] = (made, table_calc.fill(made, list(table.columns), table.rows))
            return self._typed[n]

    def says(self, n: int) -> list[tuple[str, str, int]]:
        """(money, percent, times) for each column of a table: what its heading says of its cells."""
        if n not in self._says:
            self._says[n] = ask_calc.of_table(self.read.tables[n])
        return self._says[n]

    def private(self) -> ask_private.Private:
        """What of it may not go out in a search. Looked up at the first search only."""
        if self._private is None:
            self._private = ask_private.of(self)
        return self._private

    def find(self, pattern: re.Pattern[str]) -> dict[int, int]:
        """Which places hold it, and how often."""
        out: dict[int, int] = {}
        for m in pattern.finditer(self.solid):
            at = bisect_right(self.starts, m.start()) - 1
            out[at] = out.get(at, 0) + 1
        return out

    def near(self, word: str) -> list[str]:
        """Words of the file that share a Malay root with this one: hantar, penghantaran."""
        if self._vocabulary is None:
            self._vocabulary = set(re.findall(r"(?<![^\W_])[a-z]{5,24}(?![^\W_])", self.solid))
        mine = find_index.roots(word) | {word}
        return sorted(w for w in self._vocabulary if not w.startswith(word) and (w in mine or find_index.roots(w) & mine))[:20]


class Books:
    """The last files that were used, so that a second question does not unpack them again."""

    def __init__(self) -> None:
        self.held: OrderedDict[str, Book] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, file: str, name: str, read: Callable[[], FileText | None]) -> Book | None:
        with self.lock:
            if file in self.held:
                self.held.move_to_end(file)
                return self.held[file]
        got = read()
        if got is None:
            return None
        book = Book(file, name, got)
        with self.lock:
            self.held[file] = book
            while len(self.held) > KEEP_BOOKS:
                self.held.popitem(last=False)
        return book


BOOKS = Books()


def about(read: FileText) -> dict[str, Any]:
    """What the page says beside the name of the file."""
    tables = [read.tables[n] for n in real(read)]
    scans = [p for p in read.pages if p.how == "scan"]
    return {
        "kind": read.kind, "rows": sum(len(t.rows) for t in tables), "repeated": repeated(read), "tables": len(tables), "pages": len(read.pages) if read.kind in {"pdf", "slides", "picture"} else 0, "parts": 0 if read.kind in {"pdf", "slides", "picture"} else len(read.pages),
        "scans": len(scans), "unsure": sum(len(p.unsure) for p in scans), "problems": [p for p in read.problems if not p.startswith("Read from a picture of the page")][:20],
    }  # fmt: skip


# -- what the tools say -------------------------------------------------------------------


@dataclass
class Told:
    """``text`` goes to the model, ``places`` are the numbers of the sources in it, ``step`` is the line on the page."""

    text: str
    places: list[int] = field(default_factory=list)
    step: str = ""


def _bare(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _row_text(row: Sequence[str]) -> str:
    return " | ".join(c.replace("\n", " ") for c in row)


def _number(value: Any) -> int:
    try:
        return max(0, int(str(value).strip() or 0))
    except (TypeError, ValueError):
        return 0


class Shelf:
    def __init__(self, books: Sequence[Book], known: ask_figures.Known) -> None:
        self.books, self.known = list(books), known
        self.sources: list[dict[str, Any]] = []
        self.behind: dict[int, frozenset[str]] = {}  # the files that a source stands on
        self._by_place: dict[str, int] = {}
        self.names: dict[str, tuple[Book, int]] = {}
        self.tables: list[table_calc._Table] = []
        self._calc: dict[str, tuple[Book, int]] = {}
        for book in self.books:
            for n in real(book.read):
                table = book.read.tables[n]
                base = re.sub(r"\W", "_", table.name).lower() or "table"
                base = f"t_{base}" if base[0].isdigit() or base in _KEYWORDS or base.startswith("sqlite_") else base
                name, k = base, 2
                while name in self.names:
                    name, k = f"{base}_{k}", k + 1
                self.names[name] = (book, n)
                self.tables.append(table_calc._Table(name, book.name))

    def _name_of(self, book: Book, n: int) -> str:
        return next(k for k, v in self.names.items() if v == (book, n))

    def _source(self, key: str, files: Iterable[str], **source: Any) -> int:
        if key not in self._by_place:
            self.sources.append({"n": len(self.sources) + 1, **source})
            self._by_place[key] = len(self.sources)
            self.behind[len(self.sources)] = frozenset(files)
        return self._by_place[key]

    def add_web(self, url: str, title: str, words: str, date: str = "") -> int:
        return self._source("web:" + url, [url], kind="web", name=title, label=title, url=url, text=words, date=date)

    def _know(self, book: Book, t: int, rows: Iterable[int]) -> None:
        """These rows may back an answer: each cell with what its heading says of it."""
        table, says = book.read.tables[t], book.says(t)
        self.known.add(" | ".join(table.labels or table.columns), files=[book.id])
        for r in rows:
            row = table.rows[r]
            words = " ".join(" ".join(c for c in row if not _DIGIT.search(c)).split())
            loss = ask_words.a_loss(words)  # "Net loss | 450.00": the words of the row go with its figures
            self.known.say(_row_text(row), [book.id])
            for cell, (money, pct, times) in zip(row, says, strict=False):
                if _DIGIT.search(cell) or ask_words.spoken(cell):
                    self.known.add(f"{words} {cell}" if loss else cell, files=[book.id], money=money, pct=pct, scale=times, words=False)

    # the list of the files

    def summary(self) -> str:
        """Every file with its tables, their columns and how long they are. Given with the question."""
        out = [f"Files: {len(self.books)}"]
        self.known.add(str(len(self.books)), bare=True)
        for i, book in enumerate(self.books, 1):
            read, pages = book.read, book.read.pages
            unit = "page" if read.kind == "pdf" else "slide" if read.kind == "slides" else "piece of text"
            size = [f"{len(pages)} {unit if len(pages) == 1 else unit.replace('piece', 'pieces') if ' ' in unit else unit + 's'}"] if pages else []
            tables = real(read)
            size += [f"{len(tables)} table{'s' if len(tables) != 1 else ''}"] if tables else []
            line = f'F{i} "{book.name}" ({KINDS.get(read.kind, read.kind)}): {", ".join(size) or "nothing readable"}'
            if scans := [p.n for p in pages if p.how == "scan"]:
                unsure = sum(len(p.unsure) for p in pages)
                line += f". Read from a picture{f', {unsure} pieces not certain' if unsure else ''}" if len(scans) == len(pages) else f". Read from a picture: page {', '.join(map(str, scans[:20]))}"
            out.append(line)
            self.known.add(book.name, files=[book.id])
            self.known.add(f"{len(pages)} {len(tables)}", bare=True)
            for n in tables:
                table = read.tables[n]
                kinds, _ = book.typed(n)
                columns = ", ".join(f'"{c}" {"number" if t == "REAL" else "text"}' + (f" ({label})" if label and _bare(label) != _bare(c) else "") for c, t, label in zip(table.columns, kinds.types, table.labels or table.columns, strict=False))
                out.append(f"  table {self._name_of(book, n)}, {len(table.rows)} rows: {columns}")
                self.known.add(f"{len(table.rows)}", bare=True)
                self._know(book, n, range(min(1, len(table.rows))))
                if table.rows:
                    out.append(f"    row 1: {_row_text(table.rows[0])[:300]}")
                gone = [f"{r} {what}{'s' if r != 1 else ''}" for what, r in table.skip_counts.items() if what != "blank row"]
                totals = [f"a total row of the file says: {x['text']}" for x in table.skipped if x["reason"] == "total row"][:2]
                notes = [*([f"left out of the rows: {', '.join(gone)}"] if gone else []), *totals, *table.problems[:4], *(n for n in kinds.notes[:3])]
                out += [f"    note: {n[:240]}" for n in notes]
                self.known.add("\n".join(n[:240] for n in notes), files=[book.id])
            out += [f"  note: {p[:240]}" for p in read.problems[:4] if not p.startswith("Read from a picture of the page")]
        text = "\n".join(out)
        if len(text) > LIST:
            text = text[: text.rfind("\n", 0, LIST)] + "\n(The list is longer. Find words, or name a table, to see the rest.)"
        return text

    # find

    def _words(self, query: str) -> list[tuple[str, float]]:
        """The words to look for, each with its weight. A run of Chinese is also looked for in twos."""
        out: dict[str, float] = {}
        text = fold(unicodedata.normalize("NFKC", query))[:400]
        for quoted, word in re.findall(rf'"([^"]+)"|([{_CJK}]+|[^\W_{_CJK}]+(?:[.,/&-][^\W_{_CJK}]+)*)', text):
            if quoted:
                out[quoted.strip()] = 2.0
            elif re.match(rf"[{_CJK}]", word):
                for run in filter(None, _SMALL_ZH.split(word)):
                    out.setdefault(run, 1.0)
                    for k in range(len(run) - 1) if len(run) > 2 else ():
                        out.setdefault(run[k : k + 2], 0.4)
            elif word not in _SMALL and (len(word) > 1 or word.isdigit()):
                out.setdefault(word, 1.0)
        return list(out.items())[:24]

    def look(self, query: str) -> list[tuple[float, Book, int]]:
        """Every place that holds one of the words, best first: rare words count more, and more words than one."""
        score: dict[tuple[int, int], float] = {}
        met: dict[tuple[int, int], int] = {}
        many = sum(len(b.places) for b in self.books) or 1
        for word, weight in self._words(query):
            solid = re.match(rf"[{_CJK}]", word)
            tries = [(re.compile(re.escape(word) if solid or " " in word else rf"(?<![^\W_]){re.escape(word)}"), 1.0)]
            if not solid and len(word) > 3 and word.endswith("s"):
                tries.append((re.compile(rf"(?<![^\W_]){re.escape(word[:-1])}(?![^\W_])"), 0.9))
            hits: dict[tuple[int, int], float] = {}
            for pattern, sure in tries:
                for b, book in enumerate(self.books):
                    for at in book.find(pattern):
                        hits.setdefault((b, at), sure)
            if len(hits) < 3 and not solid and len(word) >= 4 and word.isascii() and word.isalpha():
                for b, book in enumerate(self.books):
                    if near := book.near(word):
                        for at in book.find(re.compile(rf"(?<![^\W_])(?:{'|'.join(near)})(?![^\W_])")):
                            hits.setdefault((b, at), 0.4)
            rare = math.log(1 + many / (len(hits) or 1))
            for key, sure in hits.items():
                score[key] = score.get(key, 0.0) + weight * rare * sure
                met[key] = met.get(key, 0) + 1
        found = []
        for (b, at), got in score.items():
            if self.books[b].places[at][0] == -2:
                continue
            named = 0.35 * score.get((b, 0), 0.0)  # a word in the name of the file speaks for all of it
            found.append((got * (1 + 0.25 * (met[b, at] - 1)) + named, self.books[b], at))
        if not found:  # only names of files matched: their first places
            found = [(got, self.books[b], 1) for (b, at), got in score.items() if at == 0 and len(self.books[b].places) > 1]
        return sorted(found, key=lambda x: (-x[0], self.books.index(x[1]), x[2]))

    def find(self, words: Any) -> Told:
        query = " ".join(str(words or "").split())[:300]
        if not query or not self._words(query):
            return Told("NOT DONE: say which words to look for.", step="Looking for words")
        step = f"Looking for {query[:80]}"
        found = self.look(query)
        if not found:
            return Told("Nothing in the files holds these words. Try others, or look at the list of the files.", step=step)
        out, places, room = [], [], OUT
        for group in self._grouped(found, query):
            text, n = group
            if len(text) > room and out:
                break
            out.append(text)
            places.append(n)
            room -= len(text)
        head = f"places that hold these words: {len(found)}" + (f". The best {len(out)} are shown; calc counts over all rows, other words find other places." if len(found) > len(out) else "")
        self.known.add(str(len(found)), bare=True)
        return Told("\n\n".join([head, *out]), places, step)

    def _grouped(self, found: list[tuple[float, Book, int]], query: str) -> list[tuple[str, int]]:
        """Rows of one table stand together under its headings."""
        out: list[tuple[str, int]] = []
        done: set[tuple[str, int]] = set()
        for _, book, at in found:
            t, r = book.places[at]
            if t >= 0:
                if (book.id, t) in done:
                    continue
                done.add((book.id, t))
                rows = [book.places[a][1] for _, b, a in found if b is book and book.places[a][0] == t]
                out.append(self._rows(book, t, sorted(rows[:ROWS_SHOWN]), f"{len(rows)} rows hold them, the best {ROWS_SHOWN} are here" if len(rows) > ROWS_SHOWN else ""))
            else:
                out.append(self._page(book, r, around=query))
            if len(out) >= HITS:
                break
        return out

    def passages(self, question: str, most: int = 6) -> list[dict[str, Any]]:
        """The best places as they stand, for when no model answers. The rows of a table come as rows."""
        found = self.look(question)
        self._grouped(found[:400], question)
        out = []
        for source in self.sources[:most]:
            book = next(b for b in self.books if b.id == source["file"])
            if source["kind"] == "page":
                text = book.read.pages[source["page"]].text
                low = fold(text)
                words = [w for w, _ in self._words(question)]
                best = max((m.start() for w in words for m in re.finditer(re.escape(w), low)), key=lambda x: (len({w for w in words if w in low[max(0, x - 60) : x + 440]}), -x), default=0)
                start = max(0, text.rfind("\n", 0, max(0, best - 40)) + 1 if best > 60 and len(text) > 600 else 0)
                out.append({**source, "text": ("... " if start else "") + text[start : start + 600].strip() + (" ..." if start + 600 < len(text) else "")})
            else:
                table = book.read.tables[source["table"]]
                out.append({**source, "columns": table.labels or table.columns, "cells": [table.rows[r] for r in source["rows"][:8]]})
        return out

    # places

    def _page(self, book: Book, at: int, *, around: str = "", start: int = 0) -> tuple[str, int]:
        page = book.read.pages[at]
        text, cut = page.text, ""
        most = 1200 if around else OUT - 400
        if around and len(text) > most:
            words = [w for w, _ in self._words(around)]
            low = fold(text)
            best = max((m.start() for w in words for m in re.finditer(re.escape(w), low)), key=lambda x: (len({w for w in words if w in low[max(0, x - 100) : x + most - 100]}), -x), default=0)
            start = max(0, best - 100)
        if start or len(text) > start + most:
            whole = len(text)
            text = text[start : start + most]
            cut = f" (letters {start + 1} to {start + len(text)} of {whole}; open it from {start + len(text)} for more)"
        label = page.label or ("the picture" if book.read.kind == "picture" else "the text")
        n = self._source(f"{book.id}:p{at}", [book.id], kind="page", file=book.id, name=book.name, label=page.label, page=at, scan=page.how == "scan")
        notes = f"\nRead from a picture. Not certain: {'; '.join(page.unsure[:20])}" if page.unsure else "\nRead from a picture." if page.how == "scan" else ""
        self.known.add(f"{book.name}\n{text}", files=[book.id])
        self.known.places.add(page.n)
        return f'[{n}] "{book.name}", {label}{cut}\n{text}{notes}', n

    def _rows(self, book: Book, t: int, rows: list[int], note: str = "") -> tuple[str, int]:
        table = book.read.tables[t]
        name = self._name_of(book, t)
        lines = [f"row {r + 1}: {_row_text(table.rows[r])[:900]}" for r in rows]
        kept: list[str] = []
        for line in lines:
            if kept and sum(map(len, kept)) + len(line) > OUT - 700:
                break
            kept.append(line)
        rows = rows[: len(kept)]
        span = _span(rows)
        label = f"{'row' if len(rows) == 1 else 'rows'} {span} of {name.replace('_', ' ')}"
        n = self._source(f"{book.id}:t{t}:{span}", [book.id], kind="rows", file=book.id, name=book.name, label=label, table=t, rows=rows)
        heads = " | ".join(table.labels or table.columns)
        body = "\n".join(kept)
        self._know(book, t, rows)
        self.known.add(f"{len(rows)} {len(table.rows)}", bare=True)
        self.known.places.update(r + 1 for r in rows)
        more = f"\n({note})" if note else ""
        return f'[{n}] "{book.name}", table {name}, {len(rows)} of its {len(table.rows)} rows\ncolumns: {heads}\n{body}{more}', n

    def open(self, file: Any, place: Any = "", start: Any = 0) -> Told:
        said = str(file or "").strip().strip('"')
        t = None
        if said.lower() in self.names:
            book, t = self.names[said.lower()]
        else:
            m = re.fullmatch(r"[Ff]?(\d{1,2})", said)
            book = self.books[int(m[1]) - 1] if m and 0 < int(m[1]) <= len(self.books) else next((b for b in self.books if b.name.casefold() == said.casefold()), None)  # type: ignore[assignment]
        if book is None:
            return Told("NOT DONE: there is no such file. The files are " + ", ".join(f"F{i}" for i in range(1, len(self.books) + 1)) + ".", step="Opening a file")
        words = str(place or "").strip().lower()
        for name, (b, n) in self.names.items():
            if b is book and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", words):
                t, words = n, re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", words)
        numbers = [int(x) for x in re.findall(r"\d{1,7}", words)]
        if t is None and (re.search(r"\brows?\b", words) or not book.read.pages) and book.read.tables:
            t = next(iter(real(book.read)), 0)
        if t is not None:
            table = book.read.tables[t]
            a = max(1, numbers[0] if numbers else 1)
            z = min(len(table.rows), max(a, numbers[1]) if len(numbers) > 1 else a + ROWS_OPEN - 1 if not numbers else a, a + ROWS_OPEN - 1)
            step = f"Opening {self._name_of(book, t).replace('_', ' ')} in {book.name}"
            if a > len(table.rows):
                return Told(f"NOT DONE: this table has {len(table.rows)} rows.", step=step)
            text, n = self._rows(book, t, list(range(a - 1, z)))
            shown_to = self.sources[n - 1]["rows"][-1] + 1
            if shown_to < len(table.rows):
                text += f"\n(rows {shown_to + 1} to {len(table.rows)} are not shown. For a total, a count or a ranking use calc: it goes over all of them.)"
            return Told(text, [n], step)
        if not book.read.pages:
            return Told("NOT DONE: nothing could be read from this file.", step=f"Opening {book.name}")
        at = next((i for i, p in enumerate(book.read.pages) if numbers and p.n == numbers[0]), None) if numbers else 0
        if at is None:
            return Told(f"NOT DONE: this file has {len(book.read.pages)} pages.", step=f"Opening {book.name}")
        text, n = self._page(book, at, start=_number(start))
        return Told(text, [n], f"Opening {book.name}" + (f", {book.read.pages[at].label}" if book.read.pages[at].label else ""))

    # calc

    def calc(self, sql: Any) -> Told:
        sql = str(sql or "").strip().rstrip(";").strip()
        step = "Working out figures"
        if not sql:
            return Told("NOT DONE: write one SELECT.", step=step)

        def read(table: table_calc._Table) -> list[list[Any]]:
            book, n = self.names[table.name]
            typed, values = book.typed(n)
            table.columns, table.types, table.notes, table.mixed = typed.columns, typed.types, [x.replace(f" in {typed.name}", f" in {table.name}") for x in typed.notes], typed.mixed
            return values

        def size(table: table_calc._Table) -> int:
            book, n = self.names[table.name]
            return sum(sum(map(len, r)) + len(r) for r in book.read.tables[n].rows)

        tables = [table_calc._Table(t.name, t.path) for t in self.tables]
        try:
            got = table_calc.select(tables, sql, read, size, over="the tables of these files")
        except table_calc.TableCalcError as exc:
            return Told(f"NOT DONE: {exc}"[:2000], step=step)
        columns = [c[:80] for c in got.columns]
        rows = [[shown(v) for v in row] for row in got.rows]
        over = [{"name": t.name, "file": t.path, "rows": len(self.names[t.name][0].read.tables[self.names[t.name][1]].rows)} for t in got.tables]
        # A file that was read before every row was kept says so, until it is added again.
        less = {t.name: n for t in got.tables if (n := (at := self.names[t.name])[0].read.tables[at[1]].skip_counts.get("repeated row", 0))}
        span = " and ".join((f"all {o['rows']:,} rows" if o["rows"] != 1 else "the 1 row") + (f" of {o['name'].replace('_', ' ')}" if len(over) > 1 else "") + (f", without {less[o['name']]} that repeat another" if o["name"] in less else "") for o in over)
        what = ", ".join(c.replace("_", " ") for c in columns if re.fullmatch(r"\w{1,24}", c))[:40]  # so that two calculations over one table have two names
        label = f"{what or 'figures'} worked out over {span}" if over else ""
        lines, room = [], OUT - 900
        for row in rows:
            line = _row_text(row)[:900]
            room -= len(line) + 1
            if room < 0:
                break
            lines.append(line)
        many = f"{len(rows)}{' or more' if got.more else ''}"
        used = [self.names[t.name] for t in got.tables]
        weight = ask_calc.weigh(sql, self.known, ask_calc.headings_of([(book.read.tables[k], book.says(k)) for book, k in used]))
        files = weight.files | {book.id for book, _ in used}
        n = self._source("calc:" + " ".join(sql.split()), files, kind="calc", name=" and ".join(dict.fromkeys(o["file"] for o in over)) or "Calculation", label=label, columns=columns, rows=rows[:KEPT_ROWS], count=len(rows), more=got.more, sql=sql[:2000], over=over)
        notes = [x for t in got.tables for x in t.notes][:6]
        for t in got.tables:
            book, k = self.names[t.name]
            notes += [p for p in book.read.tables[k].problems if "currency" in p.lower()][:2]
        if weight.strange:
            notes.append(f"the calculation uses {', '.join(weight.strange)}, which no tool has shown and which is not in the question, so its result does not count as found. Find such a number in the files first, or ask the person for it")
        else:
            self._count(rows[: len(lines)], weight, files)
            if weight.labels:
                notes.append("figures in words that you wrote into the calculation yourself do not count as found")
        self.known.add(" ".join(str(o["rows"]) for o in over) + ("" if got.more else f" {len(rows)}"), bare=True)
        text = f"[{n}] {label or 'worked out'}\ncolumns: {' | '.join(columns)}\n" + "\n".join(lines) + f"\nrows in the result: {many}" + ("" if len(lines) == len(rows) and not got.more else f", {len(lines)} shown. Ask for fewer, or add them up in the SELECT")
        return Told(text + "".join(f"\nnote: {x}" for x in notes), [n], f"Working it out over {sum(o['rows'] for o in over):,} rows" if over else step)


    def _count(self, rows: Sequence[Sequence[str]], weight: ask_calc.Weight, files: frozenset[str]) -> None:
        """The results of a calculation may back an answer, without what the model wrote into them."""
        for row in rows:
            kinds = weight.columns if weight.columns and len(weight.columns) == len(row) else [ask_calc.Column()] * len(row)
            for value, kind in zip(row, kinds, strict=True):
                if not kind.made and _DIGIT.search(left := weight.cell(value, kind)):
                    where = () if kind.asked else files
                    self.known.add(left, counted=True, asked=kind.asked, files=where, pct=kind.pct, money=kind.money, scale=kind.scale, bare=kind.rows)


_DIGIT = re.compile(r"\d")


def _span(rows: Sequence[int]) -> str:
    """0, 1, 2, 6 as "1 to 3, 7"."""
    out: list[list[int]] = []
    for r in sorted(rows):
        if out and r == out[-1][1] + 1:
            out[-1][1] = r
        else:
            out.append([r, r])
    return ", ".join(str(a + 1) if a == z else f"{a + 1} to {z + 1}" for a, z in out)


# -- a source, opened on the page -------------------------------------------------------------

AROUND = 3


def place(book: Book, source: Mapping[str, Any]) -> dict[str, Any]:
    """What stands behind a number of an answer: the whole page, or the rows with those around them."""
    read = book.read
    if source["kind"] == "page":
        at = int(source["page"])
        if not 0 <= at < len(read.pages):
            raise IndexError
        page = read.pages[at]
        return {"kind": "page", "file": book.id, "name": book.name, "label": page.label, "text": page.text, "scan": page.how == "scan", "unsure": page.unsure, "page": at, "pages": len(read.pages), "type": read.kind, "n": page.n}
    t = int(source["table"])
    if not 0 <= t < len(read.tables):
        raise IndexError
    table = read.tables[t]
    hits = {int(r) for r in source["rows"]}
    wanted = sorted({r for h in hits for r in range(h - AROUND, h + AROUND + 1) if 0 <= r < len(table.rows)})
    numbers = [i for i, kind in enumerate(book.typed(t)[0].types) if kind == "REAL"]
    return {
        "kind": "rows", "file": book.id, "name": book.name, "label": table.name.replace("_", " "), "columns": table.labels or table.columns, "numbers": numbers, "table": t, "total": len(table.rows), "problems": table.problems[:6],
        "rows": [{"n": r + 1, "cells": table.rows[r], "hit": r in hits} for r in wanted],
    }  # fmt: skip


def contents(book: Book) -> dict[str, Any]:
    """The file itself: what is in it, and what could not be read."""
    read = book.read
    return {
        "name": book.name, "type": read.kind, "problems": read.problems,
        "pages": [{"at": i, "n": p.n, "label": p.label, "scan": p.how == "scan", "unsure": len(p.unsure), "start": " ".join(p.text.split())[:140]} for i, p in enumerate(read.pages)],
        "tables": [{"at": i, "name": (t := read.tables[i]).name.replace("_", " "), "rows": len(t.rows), "columns": (t.labels or t.columns)[:40], "left": t.skip_counts, "problems": t.problems[:6]} for i in real(read)],
    }  # fmt: skip
