"""``table_calc``: one read-only SELECT over the CSV files in a bot's workspace.

A model adding up a column in its head gets it wrong, so the sum is done here.
The CSVs are loaded into an in-memory stdlib sqlite3 database, never duckdb
(that stays under ``CortexOS/execution/``) and never ``crew.db``. After loading,
an authorizer permits only SELECT, READ and FUNCTION, so ATTACH, PRAGMA and
writes are refused by SQLite itself rather than by matching words in the query.
SQLite also says which tables a query needs: it is asked to prepare the query, and
each table it reports missing is loaded.

A column of numbers with a few blanks or dashes is a number column; those cells are
missing, and the reply says so. A column that really mixes numbers with words or with
units (RM, USD, kg) cannot be ranked, compared or used in arithmetic: that is refused,
never guessed. Amounts of one unit are ranked by their number, and codes by their parts.

``save_as`` writes every row of the result down as a CSV file. A model that typed a table
of 34 customers again had two of them in the wrong place, and paid for each word of it.
"""

from __future__ import annotations

import csv
import io
import math
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from CortexOS.crew.workspace import SpaceWorkspace, WorkspaceError

ROW_CAP = 500
SAVE_ROWS = 100_000
TIME_LIMIT_S = 5.0
MAX_LOAD_BYTES = 25 * 1024 * 1024
MAX_FILES = 200
MAX_VALUE_BYTES = 1_000_000
OUT_CHARS = 7000  # the runtime cuts tool text at 8000; stay under it and say so here
SCHEMA_CHARS = 1500
TABLE_SUFFIXES = {".csv", ".tsv"}
NO_FILES = "there are no CSV files in this workspace"

#: Also a field of ``ask_business``. Only who may write files is offered it (``bots.fit_saving``).
SAVE_AS = {
    "type": "string",
    "description": "Give this when the rows are to be a file, or when you go on working with them: every row is then saved under this name, "
    "which ends in .csv, exactly as it is, also those that are not shown. The columns get the names that you give them. Never type rows again.",
}
SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "table_calc",
        "description": (
            "Calculate over the CSV files in the workspace with one read-only SQL SELECT "
            "(SQLite). Use this for every total, average, count, ranking, filter or join; "
            "never add numbers up yourself, also when there is no file: then write the numbers into the SELECT. The table name is the file name without .csv, "
            'lower case, other characters as _ (Sales 2026.csv is sales_2026). If two files share '
            'a name, the one in a folder has the folder first (old_sales). Put "double '
            'quotes" around column names with spaces. Send an empty sql to list the tables '
            f"and columns. At most {ROW_CAP} rows come back; read the truncated flag."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "one SELECT statement"}, "save_as": SAVE_AS},
            "required": ["sql"],
        },
    },
}

_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
# What people type when there is no number.
_MISSING = re.compile(r"[-\u2010-\u2015\u2212]+|\.+|\?+|#?n\.?/?a\.?|nil|null|none|tbc|tba", re.IGNORECASE)
_SIGNS = "$\u00a3\u00a5\u20ac\u20b9\u20b1\u0e3f\u20ab\u20a9\u20bd"
# An amount somebody wrote with its unit: RM 1,200, S$5, (300), 12%.
_AMOUNT = re.compile(rf"\(?[+-]?\s*[A-Za-z]{{0,3}}[{_SIGNS}]?\s*[+-]?(\d[\d.,]*)\s*%?\)?")
_PARTS = re.compile(rf"(\(?)\s*([+-]?)\s*([A-Za-z]{{0,3}}[{_SIGNS}]?)(\s*[+-]?)(\d[\d.,]*)(.*)", re.DOTALL)
# The currencies of ISO 4217, and how people write some of them. Other letters before a number make a code: Q1, KS-00011.
_MONEY = frozenset(
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE "
    "CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS "
    "KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR "
    "PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD "
    "TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG RM RMB RP RS TK KR FR FT".split()
)
_CODE = re.compile(r"0\d+|\d{16,}")
_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
_BANNED_FUNCTIONS = {"load_extension", "fts3_tokenizer"}


class TableCalcError(ValueError):
    """A refusal or mistake the agent should read and report."""


@dataclass
class _Table:
    name: str
    path: str
    columns: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    mixed: set[str] = field(default_factory=set)

    def schema(self) -> str:
        cols = ", ".join(f'"{c}" {t}' for c, t in zip(self.columns, self.types, strict=True))
        return f"{self.name} [{self.path}] ({cols})"


def number(text: str) -> float | None:
    """A plain number, or None. Codes such as 00123 and 20-digit ids stay text."""
    raw = text.strip()
    if not _NUMBER.fullmatch(raw) or len(re.sub(r"\D", "", raw.split(".")[0])) > 15:
        return None
    return float(raw.replace(",", ""))


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_csv(text: str, suffix: str = ".csv") -> tuple[list[str], list[list[str]]]:
    """Header and rows, all the same width. Extra cells get their own column."""
    first = text.lstrip().split("\n", 1)[0]
    delimiter = "\t" if suffix == ".tsv" else max(",;\t", key=first.count)
    try:
        raw = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if any(c.strip() for c in r)]
    except csv.Error as exc:
        raise TableCalcError(f"this file is not a readable CSV: {exc}") from exc
    if not raw:
        return [], []
    width = max(len(r) for r in raw)
    rows = [r + [""] * (width - len(r)) for r in raw]
    columns: list[str] = []
    seen: set[str] = set()
    for i, cell in enumerate(rows[0], start=1):
        base = " ".join(cell.replace('"', "").replace("\0", "").split()) or f"col_{i}"
        name, n = base, 2
        while name.lower() in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name.lower())
        columns.append(name)
    return columns, rows[1:]


def _table_name(text: str) -> str:
    base = re.sub(r"\W", "_", text).lower()
    return f"t_{base}" if not base or base[0].isdigit() or base.startswith("sqlite_") else base


def _tables(ws: SpaceWorkspace) -> list[_Table]:
    """Every CSV and its table name. A file in a folder never takes a main file's name."""
    found: list[tuple[str, Path]] = []
    for path in ws.root.rglob("*"):
        if path.suffix.lower() not in TABLE_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(ws.root)
        try:
            ws.resolve(rel.as_posix())
        except WorkspaceError:
            continue  # a link that points outside the workspace
        found.append((rel.as_posix(), rel))
    found.sort(key=lambda f: (len(f[1].parts), f[0]))
    shared = Counter(_table_name(rel.stem) for _, rel in found)
    seen: set[str] = set()
    out: list[_Table] = []
    for text, rel in found:
        plain = _table_name(rel.stem)
        if len(rel.parts) == 1 or shared[plain] == 1:
            base = plain
        else:
            base = _table_name("_".join([*rel.parts[:-1], rel.stem]))
        # A made-up name must not be one that another file has by right.
        name, n = base, 2
        while name in seen or (name != plain and name in shared):
            name, n = f"{base}_{n}", n + 1
        seen.add(name)
        out.append(_Table(name=name, path=text))
    return out[:MAX_FILES]


def file_names(tables: list[_Table]) -> dict[str, _Table]:
    """What else a table answers to: the name of its file as it stands, with or without its folder. ``sales_csv`` and "sales.csv" are natural
    guesses for sales.csv. A name that two files could have, or that a table has by right, is nobody's."""
    own, out, twice = {t.name for t in tables}, {}, set()
    for t in tables:
        base = t.path.rsplit("/", 1)[-1]
        for name in {base.lower(), t.path.lower(), _table_name(base), _table_name(t.path)} - own:
            if name in out:
                twice.add(name)
            out[name] = t
    return {name: t for name, t in out.items() if name not in twice}


def _is_mixed(cells: list[str]) -> bool:
    """Do at least half the cells hold an amount? Codes such as 00123 are words."""
    if any(_CODE.fullmatch(c) for c in cells):
        return False
    amounts = sum(1 for c in cells if number(c) is not None or _AMOUNT.fullmatch(c))
    return 0 < amounts and 2 * amounts >= len(cells)


def _read(ws: SpaceWorkspace, table: _Table) -> list[list[Any]]:
    """Fill in the table's columns, types and notes. Returns its values by column."""
    path = ws.resolve(table.path)
    columns, rows = read_csv(decode(path.read_bytes()), path.suffix.lower())
    if not columns:
        raise TableCalcError(f"{table.path} is empty")
    table.columns, table.types, table.notes, table.mixed = columns, [], [], set()
    parsed: list[list[Any]] = []
    blanks: list[str] = []
    for i, column in enumerate(columns):
        cells = [r[i].strip() for r in rows]
        numbers = [number(c) if c else None for c in cells]
        filled = [c for c in cells if c]
        good = sum(1 for v in numbers if v is not None)
        odd = [c for c in filled if number(c) is None]
        if good and 3 * len(odd) <= len(filled) and all(_MISSING.fullmatch(c) for c in odd):
            table.types.append("REAL")
            parsed.append(numbers)
            if missing := len(cells) - good:
                like = f", for example {odd[0][:40]!r}" if odd else ""
                (table.notes if odd else blanks).append(
                    f'"{column}" in {table.name}: {missing} of {len(cells)} cells hold no number{like}. They '
                    f'count as missing, not 0, and sort lowest: add WHERE "{column}" IS NOT NULL to rank from the bottom'
                )
            continue
        table.types.append("TEXT")
        parsed.append([c or None for c in cells])
        words = [c for c in filled if not _MISSING.fullmatch(c)]
        if _is_mixed(words):
            table.mixed.add(column.lower())
        if good:
            table.notes.append(
                f'"{column}" in {table.name} is text: {len(odd)} of {len(filled)} values are '
                f"not plain numbers, for example {odd[0][:40]!r}"
            )
    table.notes += blanks
    return parsed


def _load(conn: sqlite3.Connection, table: _Table, values: list[list[Any]]) -> None:
    ddl = ", ".join(
        f'"{c}" {t}' + (" COLLATE mixed_amounts" if c.lower() in table.mixed else "")
        for c, t in zip(table.columns, table.types, strict=True)
    )
    conn.execute(f'CREATE TABLE "{table.name}" ({ddl})')
    marks = ", ".join("?" * len(table.columns))
    conn.executemany(f'INSERT INTO "{table.name}" VALUES ({marks})', zip(*values, strict=True))
    conn.commit()


def _clean_first(what: str, value: str) -> str:
    return (
        f"{what} met a value that is not a number: {value[:40]!r}. "
        "Clean the column first, for example CAST(REPLACE(x, 'RM', '') AS REAL), "
        "or leave those rows out with WHERE."
    )


@lru_cache(maxsize=100_000)
def _order_key(text: str) -> tuple[str | None, Any]:
    """What a cell of a mixed column is put in order by: (its unit, its number).

    Two units cannot be compared, RM and USD no more than RM and a bare number. An amount that cannot be read is like nothing else, and so is
    "RM-300", which may be less than nothing or a code. A word or a code has no unit and goes by its parts, so that W9 comes before W10.
    """
    if (value := number(text)) is not None:
        return "", value
    hit = _PARTS.fullmatch(text)
    letters = hit is not None and hit[3][-1:].isalpha()
    if hit is None or (letters and hit[3].upper() not in _MONEY):
        return None, tuple(int(p) if i % 2 else p.casefold() for i, p in enumerate(re.split(r"([0-9]{1,18})", text)))
    if (value := number(hit[5])) is None or (letters and hit[4] == "-"):
        return text, 0
    less = (hit[2] == "-") != hit[4].endswith("-") or bool(hit[1])
    return hit[1] + hit[3].upper() + hit[6].strip().casefold(), -value if less else value


def _mixed_order(problems: list[str]) -> Any:
    """Compares two texts of a mixed column: as numbers of one unit, or it is written down as impossible.

    What is impossible still gets its place, always the same one: grouping and DISTINCT sort first and then count what stands side by side.
    """

    def compare(a: str, b: str) -> int:
        if a == b:
            return 0
        (unit, x), (other, y) = _order_key(a), _order_key(b)
        if unit != other:
            if not problems:
                problems.append(_clean_first("Ranking or comparing", a if number(a) is None else b))
            return 1 if (unit is None, unit or "") > (other is None, other or "") else -1
        if x != y:
            return 1 if x > y else -1
        return 1 if a > b else -1

    return compare


_RANKS = (exp.Order, exp.Min, exp.Max, exp.Least, exp.Greatest, exp.LT, exp.LTE, exp.GT, exp.GTE, exp.Between)
_ARITHMETIC = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg)
_NUMBER_FUNCTIONS = (exp.Round, exp.Abs)


def _parse(sql: str) -> exp.Expression | None:
    try:
        return sqlglot.parse_one(sql, read="sqlite")
    except (sqlglot.errors.SqlglotError, RecursionError):
        return None


def _may_rank(tree: exp.Expression | None, mixed: set[str]) -> bool:
    """Is a mixed column put in an order or compared for size? Where the words of the query do not tell, it may be.

    Grouping, DISTINCT and "=" also sort, but they stand on equality, which is right for words too.
    """
    if tree is None or tree.find(exp.SetOperation) or any(t.columns for t in tree.find_all(exp.TableAlias)):
        return True
    names, was = set(mixed), -1
    while len(names) != was:  # the other names it goes by: amount AS a, a AS b
        was = len(names)
        names |= {a.alias.lower() for a in tree.find_all(exp.Alias) if any(c.name.lower() in names for c in a.this.find_all(exp.Column))}
    return any(
        any(c.name.lower() in names for c in node.find_all(exp.Column)) or isinstance(node, exp.Order) and any(isinstance(o.this, exp.Literal) for o in node.expressions)
        for node in tree.find_all(*_RANKS)
    )


def _bad_arithmetic(tree: exp.Expression | None, mixed: set[str]) -> str:
    """The mixed column that is added, multiplied or put beside a number column, or ''.

    SQLite reads 'RM 1,200' as 0 and '1,200' as 1 there, without a word.
    """

    def hit(node: Any) -> str:
        while isinstance(node, (exp.Paren, exp.Neg)):
            node = node.this
        return node.name if isinstance(node, exp.Column) and node.name.lower() in mixed else ""

    for node in tree.walk() if tree is not None and mixed else ():
        if isinstance(node, (*_ARITHMETIC, *_NUMBER_FUNCTIONS)):
            if name := hit(node.this) or hit(node.args.get("expression")):
                return name
        elif isinstance(node, (exp.LT, exp.LTE, exp.GT, exp.GTE)):
            left, right = node.this, node.args.get("expression")
            if hit(left) and isinstance(right, exp.Column) or hit(right) and isinstance(left, exp.Column):
                return hit(left) or hit(right)
        elif isinstance(node, exp.Cast) and node.to.this not in exp.DataType.TEXT_TYPES:
            if name := hit(node.this):
                return name
    return ""


def _strict_aggregate(kind: str, problems: list[str]) -> type:
    """SUM/AVG/TOTAL that refuse text. SQLite would count 'RM 1,200' as 0."""

    class Aggregate:
        def __init__(self) -> None:
            self.total = 0.0
            self.count = 0

        def _value(self, value: Any) -> float | None:
            if value is None:
                return None
            found = number(value) if isinstance(value, str) else value
            if not isinstance(found, (int, float)):
                problems.append(_clean_first(kind.upper(), str(value)))
                raise ValueError(problems[-1])
            return float(found)

        def step(self, value: Any) -> None:
            found = self._value(value)
            if found is not None:
                self.total += found
                self.count += 1

        def inverse(self, value: Any) -> None:
            found = self._value(value)
            if found is not None:
                self.total -= found
                self.count -= 1

        def value(self) -> float | None:
            if kind == "total":
                return self.total
            if not self.count:
                return None
            return self.total / self.count if kind == "avg" else self.total

        finalize = value

    return Aggregate


def _strict_printf(problems: list[str]) -> Any:
    """Some SQLite versions give an empty value, not an error, when the text is too long."""
    side = sqlite3.connect(":memory:")
    side.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)

    def printf(*values: Any) -> Any:
        out = side.execute(f"SELECT printf({', '.join('?' * len(values))})", values).fetchone()[0]
        if out is None and values and values[0] is not None:
            problems.append("a text made by printf is too long")
            raise ValueError(problems[-1])
        return out

    return printf


def _authorize(action: int, _a: str | None, b: str | None, _db: str | None, _t: str | None) -> int:
    if action not in _ALLOWED:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (b or "").lower() in _BANNED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.15g}"
    if isinstance(value, bytes):
        return f"({len(value)} bytes)"
    return str(value)


def _line(values: list[Any]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow([_cell(v) for v in values])
    return buf.getvalue()


def _schema_text(tables: list[_Table]) -> str:
    text = "\n".join(f"table: {t.schema()}" for t in tables)
    return text if len(text) <= SCHEMA_CHARS else text[:SCHEMA_CHARS] + " ...(more columns not shown)"


def run(ws: SpaceWorkspace, sql: str, *, time_limit_s: float = TIME_LIMIT_S, save: Callable[[str], str] | None = None) -> str:
    """Run one SELECT. Always returns text the agent can read; refusals start DENIED. ``save`` gets every row as CSV and says what became of it."""
    try:
        return _run(ws, (sql or "").strip(), time_limit_s, save)
    except (TableCalcError, WorkspaceError) as exc:
        return f"DENIED: {exc}"
    except (OSError, sqlite3.Error, sqlite3.Warning, ValueError) as exc:
        return f"DENIED: {exc}"


def _too_big(tables: list[_Table]) -> TableCalcError:
    return TableCalcError(
        f"these CSV files are over {MAX_LOAD_BYTES // (1024 * 1024)} MB together. "
        "Name fewer tables. Available: " + ", ".join(t.name for t in tables)
    )


def _list(ws: SpaceWorkspace, tables: list[_Table]) -> str:
    if sum(ws.resolve(t.path).stat().st_size for t in tables) > MAX_LOAD_BYTES:
        raise _too_big(tables)
    fine, notes = [], []
    for table in tables:
        try:
            _read(ws, table)
        except (TableCalcError, WorkspaceError, OSError) as exc:
            notes.append(f"note: {table.name} [{table.path}] cannot be used: {exc}")
            continue
        fine.append(table)
        notes += [f"note: {n}" for n in table.notes]
    return "\n".join([_schema_text(fine), *notes[:10]])


def _run(ws: SpaceWorkspace, sql: str, time_limit_s: float, save: Callable[[str], str] | None) -> str:
    tables = _tables(ws)
    if not sql:
        if not tables:
            raise TableCalcError(NO_FILES)
        return _list(ws, tables)
    by_name, also = {t.name: t for t in tables}, file_names(tables)
    wanted: list[_Table] = []
    problems: list[str] = []
    size = 0
    loading, deadline = False, math.inf
    conn = sqlite3.connect(":memory:")

    def authorize(*asked: Any) -> int:
        return sqlite3.SQLITE_OK if loading else _authorize(*asked)

    try:
        room = conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
        for kind in ("sum", "avg", "total"):
            conn.create_window_function(kind, 1, _strict_aggregate(kind, problems))
        for name in ("printf", "format"):
            conn.create_function(name, -1, _strict_printf(problems))
        ranked: list[str] = []
        conn.create_collation("mixed_amounts", _mixed_order(ranked))
        conn.set_authorizer(authorize)
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        try:
            while True:
                deadline = time.monotonic() + time_limit_s
                try:
                    cursor = conn.execute(sql)
                    break
                except sqlite3.OperationalError as exc:
                    # Nothing has run yet: SQLite names the first table it does not have.
                    miss = re.fullmatch(r"no such table: (?:main\.)?(.+)", str(exc), re.DOTALL | re.IGNORECASE)
                    asked = miss.group(1).lower() if miss else ""
                    known = also.pop(asked, None) if asked not in by_name else None
                    table = by_name.pop(known.name if known else asked, None)
                    if table is None and known is None:
                        raise
                loading, deadline = True, math.inf
                if table is not None:
                    size += ws.resolve(table.path).stat().st_size
                    if size > MAX_LOAD_BYTES:
                        raise _too_big(tables)
                    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, room)
                    _load(conn, table, _read(ws, table))
                    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
                    wanted.append(table)
                if known is not None:  # the name of its file: a second name for the same table
                    conn.execute('CREATE VIEW "{}" AS SELECT * FROM "{}"'.format(asked.replace('"', '""'), known.name))
                loading = False
            if cursor.description is None:
                raise TableCalcError("only one SELECT statement is allowed")
            columns = [str(d[0]) for d in cursor.description]
            rows = cursor.fetchmany((SAVE_ROWS if save else ROW_CAP) + 1)
        except (sqlite3.Error, sqlite3.Warning) as exc:
            raise TableCalcError(_explain(exc, problems, tables, wanted, time_limit_s)) from exc
    finally:
        conn.close()

    mixed = set().union(*(t.mixed for t in wanted))
    tree = _parse(sql) if mixed else None
    if ranked and _may_rank(tree, mixed):
        raise TableCalcError(ranked[0])
    if name := _bad_arithmetic(tree, mixed):
        raise TableCalcError(
            f'"{name}" mixes numbers with other text, so it cannot be used in a calculation as it is. '
            "Take the text out first, for example CAST(REPLACE(REPLACE(x, 'RM', ''), ',', '') AS REAL)."
        )
    notes = [f"note: {n}" for t in wanted for n in t.notes][:10]

    top = _schema_text(wanted) + ("\n" + "\n".join(notes)[:SCHEMA_CHARS] if notes else "")
    more = len(rows) > ROW_CAP
    body, shown = _line(columns)[:SCHEMA_CHARS], 0
    for row in rows[:ROW_CAP]:
        line = _line(list(row))
        if len(top) + len(body) + len(line) > OUT_CHARS:
            more = True
            break
        body += line
        shown += 1
    head = f"rows: {shown} truncated: {'true' if more else 'false'}"
    if save:
        if len(rows) > SAVE_ROWS:
            raise TableCalcError(f"these are more than {SAVE_ROWS:,} rows, so nothing was saved")
        done = save("".join(_line(list(r)) for r in (columns, *rows)))
        head += (" (there are more rows than shown; all of them are in the file)" if more else "") + f"\n({done}: all {len(rows)} rows)"
    elif more:
        head += " (there are more rows than shown; add up or filter in the SELECT instead)"
    return "\n".join([head, top, "", body])


def _explain(
    exc: Exception, problems: list[str], tables: list[_Table], wanted: list[_Table], limit_s: float
) -> str:
    text = str(exc)
    if problems:
        return problems[0]
    if text == "interrupted":
        return f"the calculation took longer than {limit_s:g} seconds and was stopped"
    if "not authorized" in text or "authorization denied" in text or "prohibited" in text:
        return "only a read-only SELECT over the workspace CSV files is allowed"
    if "one statement at a time" in text:
        return "send one SELECT statement at a time"
    known = _schema_text(wanted) or ("tables: " + ", ".join(t.name for t in tables) if tables else NO_FILES)
    return f"{text}\n{known}"

