"""The text of a doc: Markdown both ways, and two writers who never lose a word."""

from __future__ import annotations

import random
import re
from typing import Any

import pytest

from CortexOS.crew import docs_text as dt

ZH = "\u5ba2\u6237 \u6625\u8282 \u4ed3\u5e93\u7ba1\u7406 \u53d1\u7968".split()
ODD = ["_a_", "*", "**", "~~x~~", "`", "a_b", "[x](y)", "[ ]", "<br>", "&amp;", "|", "\\", "1.", "#", "-", "+", ">", "---", "==", "~", "a|b", "C:\\new", "<b>", ":-", "```", "-|-", "[", "](", "\\*"]
WORDS = ["cold", "store", "invoice", "RM 1,250.50", "Jumlah", "kami", *ZH]


def _runs(rng: random.Random) -> list[dt.Run]:
    out = []
    for _ in range(rng.randint(1, 5)):
        said = rng.choice(["", " "]) + " ".join(rng.choice(WORDS if rng.random() < 0.6 else ODD) for _ in range(rng.randint(1, 3))) + rng.choice(["", " ", "\n"])
        marks = frozenset(rng.sample("bis", rng.choice([0, 0, 1, 2]))) if rng.random() < 0.85 else frozenset("c")
        out.append((said, marks, rng.choice(["", "", "", "https://example.com/a_b?c=1", "netie:accounts/A-1"])))
    return out


def _block(rng: random.Random, depth: int) -> dt.Block:
    k = rng.choice(dt.KINDS)
    if k == "table":
        wide = rng.randint(1, 4)
        return dt.block(k, rows=[[dt.write_inline(_runs(rng)).strip() for _ in range(wide)] for _ in range(rng.randint(1, 4))])
    text = "\n".join(rng.choice(ODD + WORDS) for _ in range(3)) if k == "code" else dt.write_inline(_runs(rng))
    return dt.block(k, text, d=rng.randint(0, depth), on=rng.random() < 0.5)


def _bare(blocks: list[dt.Block]) -> list[Any]:
    """What must come back. Spaces at the edges of a line are not kept by Markdown."""

    def flat(b: dt.Block, t: str) -> str:
        t = dt.plain(t)
        t = t.replace("\n", " ") if b["k"][0] == "h" else t
        return re.sub(r"[ \n]*\n[ \n]*", "\n", re.sub(r" +", " ", t)).strip()

    out = []
    for b in blocks:
        if b["k"] == "table":
            out.append((b["k"], [[flat(b, c) for c in r] for r in b["rows"]]))
        elif b["k"] == "code":
            out.append((b["k"], b["t"]))
        elif b["k"] != "p" or b["t"].strip():
            out.append((b["k"], flat(b, b.get("t", "")), b.get("d"), b.get("on"), b.get("also")))
    return out


def test_the_inline_words_have_one_way_to_be_written() -> None:
    rng = random.Random(1)
    for _ in range(4000):
        runs = _runs(rng)
        said = dt.write_inline(runs)
        assert dt.plain(said).replace("\n", " ") == "".join(r[0] for r in runs).replace("\n", " "), said
        assert dt.write_inline(dt.parse_inline(said)) == said


def test_a_doc_survives_markdown() -> None:
    rng = random.Random(2)
    for _ in range(1500):
        doc: list[dt.Block] = []
        for _ in range(rng.randint(1, 7)):
            deep = doc[-1]["d"] + 1 if doc and doc[-1]["k"] in dt.LISTS else 0
            doc.append(_block(rng, min(deep, 4)))
        md = dt.to_md(doc)
        assert _bare(dt.from_md(md)) == _bare(doc), md


def test_markdown_from_elsewhere_is_read() -> None:
    got = dt.from_md("Title\n=====\n\nSome __bold__ and _slanted_ text\nthat goes on.  \nNew line\n\n* one\n  * two\n* [x] done\n\n1) first\n2) second\n\n> said\n> more\n\n| a | b |\n|:--|--:|\n| 1 | x \\| y |\n\n```py\n# code\n```\n\n[site](https://example.com \"t\") <https://example.org> [bad](javascript:alert(1))\n\nFoo & bar &amp; 5 * 3 * 2 snake_case_name\n#### deep\n***\n")
    assert [b["k"] for b in got] == ["h1", "p", "ul", "ul", "check", "ol", "ol", "quote", "table", "code", "p", "p", "h3", "hr"]
    assert got[1]["t"] == "Some **bold** and *slanted* text that goes on.\nNew line"
    assert got[3]["d"] == 1 and got[4]["on"] is True
    assert got[8]["rows"] == [["a", "b"], ["1", "x | y"]] and got[9]["t"] == "# code"
    assert got[10]["t"] == "[site](https://example.com) [https://example.org](https://example.org) bad (javascript:alert(1))"
    assert dt.plain(got[11]["t"]) == "Foo & bar & 5 * 3 * 2 snake_case_name"


def _doc(*lines: str) -> list[dt.Block]:
    return [{**dt.block("p", t), "id": f"line{n}"} for n, t in enumerate(lines)]


def test_both_changes_to_one_line_are_kept() -> None:
    base = _doc("The van leaves at nine from the yard")
    mine = _doc("The blue van leaves at nine from the yard")
    theirs = _doc("The van leaves at ten from the yard today")
    got, clash = dt.merge(base, mine, theirs, "Aina")
    assert [b["t"] for b in got] == ["The blue van leaves at ten from the yard today"] and clash == []


def test_the_same_word_changed_twice_shows_both() -> None:
    got, clash = dt.merge(_doc("Pay RM 500 on Friday"), _doc("Pay RM 700 on Friday morning"), _doc("Pay RM 900 on Friday"), "Aina")
    assert [(b["t"], b.get("also")) for b in got] == [("Pay RM 900 on Friday morning", None), ("Pay RM 700 on Friday morning", "Aina")]
    assert clash == [{"id": "line0", "also": got[1]["id"]}]
    assert "<!-- also: Aina -->" in dt.to_md(got) and dt.from_md(dt.to_md(got))[1]["also"] == "Aina"


def test_a_line_one_person_deletes_and_the_other_changes_stays() -> None:
    base = _doc("one", "two", "three")
    got, _ = dt.merge(base, [base[0], base[2]], _doc("one", "two more", "three"))
    assert [b["t"] for b in got] == ["one", "two more", "three"]
    got, _ = dt.merge(base, [base[0], base[2]], _doc("one", "two", "three!"))
    assert [b["t"] for b in got] == ["one", "three!"]


@pytest.mark.parametrize("flip", [False, True])
def test_enter_in_a_line_while_the_other_writes_in_it(flip: bool) -> None:
    base = _doc("alpha beta gamma delta")
    cut = [{**base[0], "t": "alpha beta "}, {**dt.block("p", "gamma delta"), "id": "fresh1"}]
    other = _doc("alpha beta gamma big delta now")
    got, clash = dt.merge(base, other, cut) if flip else dt.merge(base, cut, other)
    assert [b["t"] for b in got] == ["alpha beta ", "gamma big delta now"] and not clash


def test_table_cells_and_rows_from_both() -> None:
    def table(*rows: list[str]) -> list[dt.Block]:
        return [{**dt.block("table", rows=list(rows)), "id": "table1"}]

    base = table(["item", "qty"], ["tape", "5"], ["box", "9"])
    got, clash = dt.merge(base, table(["item", "qty"], ["tape", "6"], ["box", "9"]), table(["item", "qty"], ["tape", "5"], ["big box", "9"]))
    assert got[0]["rows"] == [["item", "qty"], ["tape", "6"], ["big box", "9"]] and not clash
    got, clash = dt.merge(base, table(["item", "qty"], ["tape", "5"], ["box", "9"], ["pen", "1"]), table(["item", "qty"], ["ink", "2"], ["tape", "5"], ["box", "9"]))
    assert got[0]["rows"] == [["item", "qty"], ["ink", "2"], ["tape", "5"], ["box", "9"], ["pen", "1"]] and not clash
    got, clash = dt.merge(base, table(["item", "qty"], ["tape", "7"], ["box", "9"]), table(["item", "qty"], ["tape", "8"], ["box", "9"]), "Farid")
    assert len(got) == 2 and got[1]["also"] == "Farid" and clash


def test_half_a_bold_sign_never_comes_out() -> None:
    rng = random.Random(5)
    for _ in range(3000):
        base = dt.write_inline(_runs(rng))
        sides = []
        for _ in "ab":
            runs = dt.parse_inline(base)
            at = rng.randrange(len(runs)) if runs else 0
            if runs:
                t, m, to = runs[at]
                runs[at] = (t + rng.choice(["", " new"]), m ^ frozenset(rng.choice(["b", "i", "s"])) if "c" not in m else m, to)
            sides.append(dt.write_inline(runs))
        one, two = dt.merge_text(base, *sides)
        for text in filter(None, (one, two)):
            assert dt.write_inline(dt.parse_inline(text)) == text


class Writer:
    """One person's page: what they started from, what they see, and what was sent but not answered."""

    def __init__(self, name: str, doc: list[dt.Block]) -> None:
        self.name, self.base, self.now = name, doc, doc
        self.wrote: set[str] = set()
        self.cut: set[str] = set()

    def edit(self, rng: random.Random, fresh: Any) -> None:
        doc = [dict(b) for b in self.now]
        i = rng.randrange(len(doc)) if doc else 0
        what = rng.choice(["write", "write", "write", "swap", "delete", "enter", "join", "line", "move", "gone", "kind"])
        if what == "line" or not doc:
            w = fresh(self.name)
            doc.insert(i, dt.block("p", w))
            self.wrote.add(w)
        elif what in {"write", "swap", "delete", "enter"}:
            words = doc[i]["t"].split(" ")
            j = rng.randrange(len(words) + 1)
            if what == "enter":
                doc[i]["t"] = " ".join(words[:j])
                doc.insert(i + 1, dt.block("p", " ".join(words[j:])))
            else:
                if what != "write" and j < len(words):
                    self.cut.add(words.pop(j))
                if what != "delete":
                    w = fresh(self.name)
                    words.insert(j, w)
                    self.wrote.add(w)
                doc[i]["t"] = " ".join(words)
        elif what == "join" and i:
            doc[i - 1]["t"] += " " + doc.pop(i)["t"]
        elif what == "move":
            doc.insert(rng.randrange(len(doc)), doc.pop(i))
        elif what == "gone" and len(doc) > 2:
            self.cut |= set(doc.pop(i)["t"].split(" "))
        elif what == "kind":
            doc[i]["k"] = rng.choice(["p", "h2", "quote"])
        self.now = dt.check(doc)


@pytest.mark.parametrize("seed", range(6))
def test_two_writers_at_random_never_lose_a_word(seed: int) -> None:
    """Every word one of them wrote, and neither took out, is there at the end, and both see the same."""
    rng = random.Random(seed)
    clashes = 0
    for _ in range(120):
        count = iter(range(10_000))

        def fresh(name: str, count: Any = count) -> str:
            return f"{name}{next(count)}"

        start = [dt.block("p", " ".join(fresh("o") for _ in range(rng.randint(1, 8)))) for _ in range(rng.randint(1, 5))]
        kept, first = start, {w for b in start for w in b["t"].split()}
        two = [Writer("a", start), Writer("b", start)]
        for _ in range(rng.randint(2, 30)):
            w = rng.choice(two)
            for _ in range(rng.randint(1, 4)):
                w.edit(rng, fresh)
            if rng.random() < 0.5:  # else still offline
                kept, met = dt.merge(w.base, w.now, kept, w.name)
                clashes += len(met)
                w.base = w.now = kept
        for w in [*two, *two]:
            kept, met = dt.merge(w.base, w.now, kept, w.name)
            clashes += len(met)
            w.base = w.now = kept
        assert two[0].now == two[1].now or dt.merge(two[0].base, two[0].now, kept)[0] == kept
        end = {x for b in kept for x in b["t"].split(" ")}
        must = (first | two[0].wrote | two[1].wrote) - two[0].cut - two[1].cut
        assert must <= end, must - end
        assert len({b["id"] for b in kept}) == len(kept)
    assert clashes > 5  # the rule was really tried
