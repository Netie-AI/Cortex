"""How many cells come out right: ``python -m bench.pdf_tables.score tuned|round1|round2|heldout [-v]``.

Every cell that comes out counts against precision unless the same row, column and page
of the truth say the same. Every filled cell of the truth counts for recall. A cell that is blank
in both is not counted, a blank read as a value is wrong.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from CortexOS.crew import gather_read

HERE = Path(__file__).parent
Row = tuple[int, dict[str, str]]


def read_rows(pdf: Path) -> tuple[list[list[Row]], list[str]]:
    got = gather_read.read(pdf.name, pdf.read_bytes())
    out = []
    for sheet in got.sheets:
        if not sheet.derived:
            head = [str(c) for c in sheet.rows[0][:-1]]
            out.append([(int(r[-1]), {h: str(c) for h, c in zip(head, r, strict=False) if c}) for r in sheet.rows[1:]])
    return out, got.problems


def same(a: Row, b: Row) -> int:
    return sum(b[1].get(k) == v for k, v in a[1].items()) if a[0] == b[0] else 0


def pair(mine: list[Row], real: list[Row]) -> int:
    """Right cells with the rows in order, by the best way to line them up."""
    best = [0] * (len(real) + 1)
    for a in mine:
        prior = 0
        for k, b in enumerate(real, 1):
            keep = best[k]
            best[k] = max(best[k], best[k - 1], prior + same(a, b))
            prior = keep
    return best[-1]


def score(pdf: Path) -> dict[str, Any]:
    real = [
        [(p, {c: x for c, x in zip(t["columns"], r, strict=True) if x}) for r, p in zip(t["rows"], t["pages"], strict=True)]
        for t in json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
    ]
    mine, problems = read_rows(pdf)
    cells = [sum(len(r) for _, r in t) for t in (*mine, *real)]
    right, free = 0, list(range(len(real)))
    for t in sorted(mine, key=len, reverse=True):
        if free:
            hits = {k: pair(t, real[k]) for k in free}
            k = max(hits, key=lambda n: hits[n])
            if hits[k]:
                right += hits[k]
                free.remove(k)
    return {"name": pdf.stem, "right": right, "read": sum(cells[: len(mine)]), "true": sum(cells[len(mine) :]),
            "tables": len(mine), "true_tables": len(real), "problems": problems, "mine": mine}


def run(which: str) -> list[dict[str, Any]]:
    return [score(p) for p in sorted((HERE / which).glob("*.pdf"))]


def total(scores: list[dict[str, Any]]) -> tuple[float, float]:
    right, read, true = (sum(s[k] for s in scores) for k in ("right", "read", "true"))
    return right / max(read, 1), right / max(true, 1)


def main() -> None:
    which = sys.argv[1]
    scores = run(which)
    for s in scores:
        print(f"{s['name']:22} cells right {s['right']:4} of {s['read']:4} read, {s['true']:4} true. Tables {s['tables']} of {s['true_tables']}")
        if "-v" in sys.argv:
            print("   ", s["problems"])
            for t in s["mine"]:
                print("   ", *t[:4], sep="\n      ")
    p, r = total(scores)
    print(f"{which}: precision {p:.4f}, recall {r:.4f}")


if __name__ == "__main__":
    main()
