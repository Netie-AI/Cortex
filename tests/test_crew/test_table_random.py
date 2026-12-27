"""Random tables, once as people type them and once as if nobody had typed them.

Each SELECT gives the same over both, or it is refused, or a note names the column. What was once wrong is in ``test_table_check.py``
and ``test_table_text.py``. This is for what nobody thought of: on 27 Dec 2026 such a test found 2,413 wrong answers in 53,812.
"""

from __future__ import annotations

import csv
import io
import random
import sqlite3
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import table_calc
from CortexOS.crew.workspace import SpaceWorkspace

NAMES = ["Seri Melur Sdn Bhd", "Tembusu Pte Ltd", "Ah Seng", "Lim & Sons", "\u5409\u9686\u8d38\u6613", "O'Brien Cafe"]
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
# What may stand in a column, how SQLite reads it best, and how people write it. The first way of each needs no advice.
KINDS: dict[str, tuple[list[Any], Callable[[Any], Any], Callable[[Any], list[str]]]] = {
    "names": (NAMES, str, lambda v: [v, v.upper(), v.replace("Sdn Bhd", "Sdn. Bhd."), v.replace(" ", "\u00a0"), v.lower() + "\u200b"]),
    "codes": ([7, 12, 85, 900, 1200], "{:05}".format, lambda v: [f"KS-{v}", f"KS {v}", f"ks-{v}", f"KS{v}", f"KS-{v:05}"]),
    "items": ([(1, 1), (1, 2), (1, 9), (1, 10), (2, 1), (2, 10)], lambda v: "{:03}.{:03}".format(*v), lambda v: ["{}.{}".format(*v)]),
    "amounts": ([-80, 5, 85, 900, 1200, 1250.5, 12000], float, lambda v: [f"{v:g}", f"{v:,.2f}", f"RM {v:,.2f}".replace("RM -", "-RM "), f"RM{v:g}", f"({-v:,.2f})" if v < 0 else f"{v:,.2f}"]),
    "days": ([date(2026, m, d) for m in (1, 5, 12) for d in (3, 5, 13)], str, lambda v: [str(v), f"{v:%d/%m/%Y}", f"{v.day}/{v.month}/{v.year}", f"{v:%d %b %Y}", f"{v:%d-%m-%y}"]),
    "months": ([(2025, 11), (2025, 12), (2026, 1), (2026, 2)], lambda v: "{}-{:02}".format(*v), lambda v: ["{}-{:02}".format(*v), f"{MONTHS[v[1] - 1]}-{v[0] % 100}", f"{MONTHS[v[1] - 1]} {v[0]}", "{1:02}/{0}".format(*v), "{1}/{0}".format(*v)]),
    "times": ([5, 545, 600, 725, 840], lambda v: f"{v // 60:02}:{v % 60:02}", lambda v: [f"{v // 60:02}:{v % 60:02}", f"{v // 60}:{v % 60:02}", f"{(v // 60 - 1) % 12 + 1}:{v % 60:02} {'AM' if v < 720 else 'PM'}"]),
}  # fmt: skip
SAME = """SELECT COUNT(*) FROM t WHERE x = {a}
SELECT COUNT(*) FROM t WHERE x IN ({a}, {b})
SELECT COUNT(*) FROM t WHERE x <> {a}
SELECT COUNT(*) FROM t WHERE NOT x = {b}
SELECT COUNT(*) FROM t WHERE x NOT IN ({b})
SELECT COUNT(*) FROM t WHERE NULLIF(x, 'soon') = {a}
SELECT SUM(CASE WHEN x = {b} THEN n ELSE 0 END) FROM t
SELECT SUM(CASE x WHEN {b} THEN n END) FROM t
SELECT COUNT(DISTINCT x) FROM t
SELECT COUNT(*) FROM (SELECT DISTINCT x FROM t)
SELECT MAX(s) FROM (SELECT SUM(n) s FROM t GROUP BY x)
SELECT COUNT(*) FROM (SELECT ROW_NUMBER() OVER (PARTITION BY x ORDER BY n) r FROM t) WHERE r = 1
SELECT SUM(t.n * u.n) FROM t JOIN u ON t.x = u.x
SELECT SUM(t.n * u.n) FROM t JOIN u USING (x)
SELECT SUM(t.n * u.n) FROM t, u WHERE u.x = t.x
SELECT COUNT(*) FROM t LEFT JOIN u ON t.x = u.x WHERE u.n IS NULL
SELECT COUNT(*) FROM t WHERE x IN (SELECT x FROM u)
SELECT COUNT(*) FROM t WHERE x NOT IN (SELECT x FROM u)
SELECT COUNT(*) FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.x = t.x)
SELECT SUM((SELECT SUM(n) FROM u WHERE u.x = t.x)) FROM t
SELECT COUNT(*) FROM (SELECT x FROM t EXCEPT SELECT x FROM u)
SELECT COUNT(*) FROM (SELECT x FROM t INTERSECT SELECT x FROM u)
SELECT COUNT(*) FROM (SELECT x FROM t UNION SELECT x FROM u)
SELECT COUNT(DISTINCT x) FROM (SELECT x FROM t UNION ALL SELECT x FROM u)
SELECT COUNT(*) FROM (SELECT x FROM (SELECT x FROM t UNION ALL SELECT x FROM u) GROUP BY x)
WITH a AS (SELECT x k, SUM(n) s FROM t GROUP BY x) SELECT SUM(a.s) FROM a JOIN u ON u.x = a.k
SELECT COUNT(*) FROM t WHERE COALESCE(x, {b}) = {b}
SELECT COUNT(*) FROM t WHERE x IN (VALUES ({a}), ({b}))
SELECT COUNT(*) FROM t WHERE x IS {a}
SELECT COUNT(*) FROM t WHERE x IS NOT {a}
SELECT COUNT(*) FROM t WHERE (x = {a} OR x = {b}) AND n > 0
SELECT COUNT(*) FROM t WHERE x = (SELECT x FROM u WHERE x = {b} LIMIT 1)
SELECT COUNT(*) FILTER (WHERE x = {a}) FROM t
SELECT SUM(n) FROM (SELECT x, n FROM t WHERE x <> {b})
SELECT COUNT(*) FROM (SELECT x FROM t GROUP BY 1 HAVING COUNT(*) > 1)
SELECT COUNT(*) FROM (SELECT x, COUNT(*) c FROM t GROUP BY x) g JOIN (SELECT x, SUM(n) s FROM u GROUP BY x) h ON g.x = h.x
SELECT COUNT(*) FROM t a WHERE EXISTS (SELECT 1 FROM t b WHERE b.x = a.x AND b.rowid <> a.rowid)
WITH a AS (SELECT DISTINCT x FROM t), b AS (SELECT DISTINCT x FROM u) SELECT COUNT(*) FROM a LEFT JOIN b USING (x) WHERE b.x IS NULL
SELECT SUM(a.n - COALESCE(b.n, 0)) FROM t a LEFT JOIN (SELECT x, SUM(n) n FROM u GROUP BY x) b ON a.x = b.x
SELECT COUNT(DISTINCT CASE WHEN n > 2 THEN x END) FROM t
SELECT COUNT(DISTINCT COALESCE(t.x, u.x)) FROM t LEFT JOIN u ON u.x = t.x
SELECT COUNT(*) FROM (SELECT ROW_NUMBER() OVER (PARTITION BY x ORDER BY n DESC) r FROM (SELECT x, n FROM t UNION ALL SELECT x, n FROM u)) WHERE r = 1
SELECT COUNT(*) FROM t FULL JOIN u ON t.x = u.x
SELECT MAX(c) FROM (SELECT COUNT(*) OVER (PARTITION BY x) c FROM t)
SELECT COUNT(*) FROM t WHERE NOT (x = {a} OR x IS NULL)
SELECT COUNT(*) FROM (SELECT x FROM t WHERE x IS NOT NULL EXCEPT SELECT x FROM u WHERE x IS NOT NULL)""".splitlines()
# Whoever cleans a name does it with both sides. For an amount that makes a text of a number, and nobody does it.
CLEANED = """SELECT COUNT(*) FROM t WHERE LOWER(x) = LOWER({a})
SELECT COUNT(*) FROM t WHERE TRIM(x) IN (TRIM({a}), TRIM({b}))""".splitlines()
ORDER = """SELECT COUNT(*) FROM t WHERE x = (SELECT MAX(x) FROM t)
SELECT n FROM t WHERE x IS NOT NULL ORDER BY x, n LIMIT 1
SELECT n FROM t ORDER BY x DESC, n LIMIT 1
SELECT n FROM (SELECT n, RANK() OVER (ORDER BY x DESC, n) r FROM t) WHERE r = 1
SELECT COUNT(*) FROM t WHERE x >= {a}
SELECT COUNT(*) FROM t WHERE x < {b}
SELECT COUNT(*) FROM t WHERE x BETWEEN {a} AND {b}
SELECT COUNT(*) FROM t a JOIN t b ON a.x < b.x
SELECT SUM(n) FROM t WHERE x >= {a} AND x < {b}
SELECT COUNT(*) FROM t WHERE NOT x < {a}
SELECT COUNT(*) FROM t WHERE x BETWEEN (SELECT MIN(x) FROM t) AND {b}
SELECT SUM(s) FROM (SELECT SUM(n) OVER (ORDER BY x) s FROM t WHERE x IS NOT NULL)
SELECT n FROM t WHERE x = (SELECT MIN(x) FROM t WHERE x > {a}) ORDER BY n LIMIT 1
WITH m AS (SELECT MAX(x) AS top FROM t) SELECT COUNT(*) FROM t, m WHERE t.x = m.top""".splitlines()
# What is made of a code goes by its letters, and so does KS-7 when it is alone in its table. These may be refused also where all is typed in one way.
MADE = """SELECT COUNT(*) FROM t WHERE x > (SELECT MIN(x) FROM u)
SELECT COUNT(*) FROM t JOIN u ON t.x <= u.x
SELECT COUNT(*) FROM (SELECT MAX(x) m FROM t UNION ALL SELECT MAX(x) FROM u) WHERE m >= {a}
SELECT SUM(n) FROM (SELECT x, n, LAG(x) OVER (ORDER BY x, n) p FROM t WHERE x IS NOT NULL) WHERE p < x
SELECT COUNT(*) FROM t WHERE MAX(x, {a}) = {a}""".splitlines()
HEARD = ("look like one", "leave", "does not stand in", "come more than once", "holds the numbers of items")


def _table(r: random.Random, kind: str, way: int, odd: float, blank: float) -> list[tuple[Any, str, int]]:
    """Each row: what is meant, what is typed for it, and a number."""
    values, _, typed = KINDS[kind]
    out = []
    for v in [*([(1, 1), (1, 10)] if kind == "items" else []), *(r.choice(values) for _ in range(r.randint(2, 7)))]:
        ways = typed(v)
        text = ways[(r.randrange(len(ways)) if r.random() < odd else way) % len(ways)]
        out.append((None, r.choice(["", "-", "N/A"]), r.randint(1, 9)) if r.random() < blank else (v, text, r.randint(1, 9)))
    return out


def _quoted(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else "'" + value.replace("'", "''") + "'"


@pytest.mark.parametrize("seed", range(6))
def test_no_figure_is_wrong_without_a_word(tmp_path: Path, seed: int) -> None:
    r, ws, seen = random.Random(seed), SpaceWorkspace(tmp_path), Counter[str]()
    wrong, needless = [], []
    for _ in range(12):
        kind = r.choice(list(KINDS))
        _, clean, typed = KINDS[kind]
        way, other = r.randrange(5), r.randrange(5)
        plain = way == 0 and r.random() < 0.7
        tables = {"t": _table(r, kind, way, 0 if plain else r.choice([0, 0.3]), 0 if plain else 0.1), "u": _table(r, kind, way if plain or r.random() < 0.5 else other, 0 if plain else r.choice([0, 0.3]), 0 if plain else 0.1)}
        right = sqlite3.connect(":memory:")
        for name, some in tables.items():
            out = io.StringIO()
            csv.writer(out).writerows([["x", "n"], *([text, n] for _, text, n in some)])
            (tmp_path / f"{name}.csv").write_text(out.getvalue(), encoding="utf-8")
            right.execute(f"CREATE TABLE {name} (x {'REAL' if kind == 'amounts' else 'TEXT'}, n REAL)")
            right.executemany(f"INSERT INTO {name} VALUES (?, ?)", [(None if v is None else clean(v), n) for v, _, n in some])
        there = [(v, text) for v, text, _ in tables["t"] + tables["u"] if v is not None] or [(v := KINDS[kind][0][0], typed(v)[0])]
        a, b = r.choice(there), r.choice(there)
        for sql in SAME + (CLEANED if kind != "amounts" else []) + (ORDER + MADE if kind != "names" else []):
            should = right.execute(sql.format(a=_quoted(clean(a[0])), b=_quoted(clean(b[0])))).fetchone()
            asked = sql.format(**{k: text if plain and kind == "amounts" else _quoted(text) for k, (_, text) in (("a", a), ("b", b))})
            said = table_calc.run(ws, asked)
            if said.startswith("DENIED: "):
                seen["refused"] += 1
                needless += [(asked, tables, said[:300])] if plain and sql not in MADE else []
                continue
            head, body = said.split("\n\n", 1)
            got = next(iter(list(csv.reader(io.StringIO(body)))[1:]), [""])[0]
            if float(got or 0) == float((should or [0])[0] or 0):
                seen["right"] += 1
            elif any(word in head for word in HEARD):
                seen["heard"] += 1
            else:
                wrong.append((asked, tables, f"{got} and not {should}", head[-300:]))
        right.close()
    assert not wrong, f"{len(wrong)}, for example {min(map(str, wrong), key=len)}"
    assert not needless, f"{len(needless)}, for example {min(map(str, needless), key=len)}"
    assert seen["right"] > 300 and seen["refused"], seen
