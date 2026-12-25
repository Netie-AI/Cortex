"""Print the test PDFs again: ``python -m bench.pdf_tables.make [tuned|round1|round2|heldout] [layout ...]``."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

from bench.pdf_tables import heldout, round1, round2, tuned
from bench.pdf_tables.kit import Dice, Doc

HERE = Path(__file__).parent
SETS = {"tuned": tuned.LAYOUTS, "round1": round1.LAYOUTS, "round2": round2.LAYOUTS, "heldout": heldout.LAYOUTS}
# Each set keeps the dice it was first made with.
DICE = {"round1": "heldout", "round2": "fresh"}


def pages(doc: Doc) -> list[dict[str, Any]]:
    """Each true row with the page it was printed on: rows are in order, so the first cells are enough."""
    from pypdf import PdfReader

    texts = ["".join((p.extract_text() or "").split()) for p in PdfReader(io.BytesIO(doc.pdf)).pages]
    out = []
    for table in doc.tables:
        at = []
        for row in table["rows"]:
            cells = ["".join(c.split()) for c in row if c]
            best = max(range(len(texts)), key=lambda n: (sum(c in texts[n] for c in cells), -n))
            at.append(max(best, at[-1] - 1 if at else 0) + 1)
        out.append({**table, "pages": at})
    return out


def main(args: list[str]) -> None:
    for name, layouts in SETS.items():
        if args and name != args[0]:
            continue
        folder = HERE / name
        folder.mkdir(exist_ok=True)
        for k, (layout, build) in enumerate(layouts.items()):
            if args[1:] and layout not in args[1:]:
                continue
            doc = build(Dice(f"{DICE.get(name, name)}-{k}"))
            (folder / f"{layout}.pdf").write_bytes(doc.pdf)
            (folder / f"{layout}.json").write_text(json.dumps(pages(doc), separators=(",", ":")) + "\n", encoding="utf-8")
            print(name, layout, len(doc.pdf), "bytes")


if __name__ == "__main__":
    main(sys.argv[1:])
