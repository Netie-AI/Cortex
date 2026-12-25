"""What Netie's memory rules catch and what they refuse by mistake, on invented sentences in three languages.

    python -m bench.netie_memory.score [tune|held]

``tune`` was looked at while the rules were written; ``held`` was written before them and scored afterwards.
Both were written by the same hand as the rules, so real use will be worse than these numbers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from CortexOS.crew.netie_keep import never_kept

#: The people who have written in the room. Everybody else in the sentences is only a name.
KNOWN = ("Ben Ooi", "Aina Rahman", "Mei Tan")
#: Customers in the company record: not persons.
FIRMS = ("Sinar Jaya", "Tembok Hardware", "Lim and Sons", "Mutiara Homes", "Mutiara Clinic")
SENTENCES = Path(__file__).with_name("sentences.json")


def score(part: str = "") -> dict[str, dict[str, object]]:
    """For each language: sentences that must not be kept and were refused, and good ones refused by mistake."""
    out: dict[str, dict[str, object]] = {}
    for row in json.loads(SENTENCES.read_text(encoding="utf-8")):
        if part and row["part"] != part:
            continue
        for lang in (row["lang"], "all"):
            got = out.setdefault(lang, {"must_refuse": 0, "refused": 0, "may_keep": 0, "wrongly_refused": 0, "missed": [], "wrong": []})
            refused = bool(never_kept(row["text"], KNOWN, FIRMS))
            got["may_keep" if row["keep"] else "must_refuse"] += 1  # type: ignore[operator]
            if refused:
                got["wrongly_refused" if row["keep"] else "refused"] += 1  # type: ignore[operator]
            if refused == row["keep"]:
                got["wrong" if row["keep"] else "missed"].append(row["text"])  # type: ignore[attr-defined]
    return out


if __name__ == "__main__":
    for lang, got in score(*sys.argv[1:2]).items():
        print(f"{lang}: caught {got['refused']} of {got['must_refuse']}, refused by mistake {got['wrongly_refused']} of {got['may_keep']}")
        if lang == "all":
            for name in ("missed", "wrong"):
                for text in got[name]:  # type: ignore[attr-defined]
                    print(f"  {name}: {ascii(text)}")
