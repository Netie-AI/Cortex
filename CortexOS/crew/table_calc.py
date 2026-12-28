"""``table_calc``: one read-only SELECT over the CSV files in a bot's workspace.

A model adding up a column in its head gets it wrong, so the sum is done here.
The CSVs are loaded into an in-memory stdlib sqlite3 database, never duckdb
(that stays under ``CortexOS/execution/``) and never ``crew.db``. After loading,
an authorizer permits only SELECT, READ and FUNCTION, so ATTACH, PRAGMA and
writes are refused by SQLite itself rather than by matching words in the query.
SQLite also says which tables a query needs: it is asked to prepare the query, and
each table it reports missing is loaded.

A column of numbers with a few blanks or dashes is a number column; those cells are
missing, and the reply says so. Every other column is text. ``table_text`` says what it
holds, and ``table_check`` refuses what SQLite would make of it without a word.

``save_as`` writes every row of the result down as a CSV file. A model that typed a table
of 34 customers again had two of them in the wrong place, and paid for each word of it.
"""

from __future__ import annotations

import asyncio
import csv
import io
import math
import os
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from CortexOS.crew import table_check, table_text
from CortexOS.crew.table_text import MISSING, NOTHING, NUMBER, Kind, number
from CortexOS.crew.workspace import CHANGING, TABLE_BYTES, Made, SpaceWorkspace, WorkspaceError

ROW_CAP = 500
SAVE_ROWS = 100_000
TIME_LIMIT_S = 5.0
MAX_LOAD_BYTES = 25 * 1024 * 1024
MAX_FILES = 200
MAX_VALUE_BYTES = 1_000_000
OUT_CHARS = 7000  # the runtime cuts tool text at 8000; stay under it and say so here
SCHEMA_CHARS = 1500
NOTE_CHARS = 2200
TABLE_SUFFIXES = {".csv", ".tsv"}
NO_FILES = "there are no CSV files in this workspace"

#: Also a field of ``ask_business``. Only who may write files is offered it (``bots.fit_saving``).
SAVE_AS = {
    "type": "string",
    "description": "Give this when the rows are to be a file, or when you go on working with them: every row is then saved under this new name, "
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

# What a spreadsheet would run when the file is opened there. "- 5" and +60123456789 are no formula. +65-6123-4567 is one: -10625.
_FORMULA = re.compile(r"[=@\t\r]|[+-](?:(?![\d\s.,()%-]*$)|[\d.,()%]*\d[)%]*-\(?\d)")
# No file has such a name: the pages do not open it, and Windows cannot.
_ODD_NAME = re.compile(r'[\x00-\x1f:*?"<>|]|(?:^|/)\.')
LONGEST_NAME = 200  # bytes of one part. A disk takes 255, and what is written first has a longer name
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
    notes: list[tuple[str, str]] = field(default_factory=list)  # about which column, and what
    kinds: list[Kind | None] = field(default_factory=list)  # what each column holds; None: nothing

    def schema(self) -> str:
        cols = ", ".join(f'"{c}" {t}' for c, t in zip(self.columns, self.types, strict=True))
        return f"{self.name} [{self.path}] ({cols})"


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_csv(text: str, suffix: str = ".csv") -> tuple[list[str], list[list[str]]]:
    """Header and rows, all the same width. Extra cells get their own column. The mark of ``safe_cell`` is taken off."""
    text = table_text.as_seen(text)
    first = text.lstrip().split("\n", 1)[0]
    delimiter = "\t" if suffix == ".tsv" else max(",;\t", key=first.count)
    try:
        # A line with "" alone is a row of a table with one column. An empty line is none, and neither are the commas under many tables.
        raw = [[_without_mark(c) for c in r] for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if any(c.strip() for c in r) or r == [""]]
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


def _files(ws: SpaceWorkspace) -> list[Path]:
    """Every CSV in this folder."""
    found = []
    for path in ws.root.rglob("*"):
        if path.suffix.lower() not in TABLE_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(ws.root)
        try:
            ws.resolve(rel.as_posix())
        except WorkspaceError:
            continue  # a link that points outside the workspace
        found.append(rel)
    return found


def _tables(ws: SpaceWorkspace) -> list[_Table]:
    return _named(_files(ws))[:MAX_FILES]


def _named(files: Iterable[Path]) -> list[_Table]:
    """The table name of each file. A file in a folder never takes a main file's name."""
    found = sorted(((rel.as_posix(), rel) for rel in files), key=lambda f: (len(f[1].parts), f[0]))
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
    return out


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


def _read(ws: SpaceWorkspace, table: _Table, codes: Iterable[str] = ()) -> list[list[Any]]:
    """Fill in the table's columns, types and notes. Returns its values by column. ``codes``: columns that are held beside codes, and are no numbers then."""
    path = ws.resolve(table.path)
    columns, rows = read_csv(decode(path.read_bytes()), path.suffix.lower())
    if not columns:
        raise TableCalcError(f"{table.path} is empty")
    table.columns, table.types, table.notes, table.kinds = columns, [], [], []
    parsed: list[list[Any]] = []
    last: list[tuple[str, str]] = []

    def nothing(cell: str, signs: re.Pattern[str]) -> bool:
        return (len(cell) < 6 or not cell[0].isalnum()) and signs.fullmatch(cell) is not None

    for i, column in enumerate(columns):
        cells = [r[i].strip() for r in rows]
        if not all(map(str.isascii, cells)):
            cells = [table_text.with_minus(c) for c in cells]
        name, where = f'"{column}"', f'"{column}" in {table.name}'
        filled = [c for c in cells if c]
        numbers = [number(c) if c and not c[0].isalpha() else None for c in cells]
        good = [c for c, v in zip(cells, numbers, strict=True) if v is not None]
        odd = [c for c, v in zip(cells, numbers, strict=True) if c and v is None]
        texts = list(dict.fromkeys(good))
        points = table_text.thousands(texts)
        if good and name not in codes and 3 * len(odd) <= len(filled) and all(nothing(c, MISSING) for c in odd) and points != "some" and not table_text.numbered(texts):
            table.types.append("REAL")
            table.kinds.append(replace(NUMBER, sql=name, table=table.name, blank=len(cells) - len(good), filled=len(good), texts=texts if len(texts) <= table_text.MANY else ()))
            parsed.append(numbers)
            if missing := len(cells) - len(good):
                like = f", for example {odd[0][:40]!r}" if odd else ""
                (table.notes if odd else last).append((column, f"{where}: {missing} of {len(cells)} cells hold no number{like}. They count as missing, not 0, and sort lowest: add WHERE {name} IS NOT NULL to rank from the bottom"))
            if points:
                eg = max(good, key=len)
                table.notes.append((column, f"{where}: each has three digits behind its point. {eg!r} is read as {number(eg):.15g}, not as {eg.replace('.', ',')}"))
            continue
        words = [c for c in filled if not nothing(c, MISSING)]
        kind, none = table_text.kind_of(name, table.name, words, codes=name in codes), MISSING
        if (kind is None or kind.wordy) and len(more := [c for c in filled if not nothing(c, NOTHING)]) > len(words):
            kind, none = table_text.kind_of(name, table.name, more), NOTHING
        values = [None if not c or nothing(c, none) else c for c in cells]
        blank = values.count(None)
        kind = replace(kind or replace(NUMBER, sql=name, table=table.name), blank=blank, filled=len(cells) - blank)  # an empty column may be one of numbers
        table.types.append("TEXT")
        table.kinds.append(kind)
        parsed.append(values)
        if not kind.sure and (two := table_text.alike(kind)):
            table.notes.append((column, two))
        if good and odd:
            table.notes.append((column, f"{where} is text: {len(odd)} of {len(filled)} values are not plain numbers, for example {odd[0][:40]!r}"))
        elif good and kind.what == "codes":
            table.notes += [(column, f"{where} holds the numbers of items, where 1.10 is not 1.1. If they are amounts, use CAST({name} AS REAL)")] if kind.items and (name in codes or any(table_text.written(number(t)) != t for t in texts)) else []
        if blank > len(cells) - len(filled):
            table.notes.append((column, f"{where}: {blank} of {len(cells)} cells hold none of it, for example {next(c for c in filled if nothing(c, none))!r}. They count as missing"))
        if kind.what in {"amounts", "days"}:
            table.notes.append((column, kind.say))
    table.notes += last
    return parsed


def _load(conn: sqlite3.Connection, table: _Table, values: list[list[Any]]) -> None:
    ddl = ", ".join(
        f'"{c}" {t}' + (" COLLATE by_steps" if k and (k.what == "codes" or k.steps) else "")
        for c, t, k in zip(table.columns, table.types, table.kinds, strict=True)
    )
    conn.execute(f'CREATE TABLE "{table.name}" ({ddl})')
    marks = ", ".join("?" * len(table.columns))
    conn.executemany(f'INSERT INTO "{table.name}" VALUES ({marks})', zip(*values, strict=True))
    conn.commit()


def _strict_aggregate(kind: str, problems: list[str]) -> type:
    """SUM/AVG/TOTAL that refuse text, where SQLite would count 'RM 1,200' as 0. And they add as people do: 0.7 and 0.1 are 0.8, so what is paid is paid."""

    class Aggregate:
        def __init__(self) -> None:
            self.total = Decimal(0)
            self.count = 0

        def _value(self, value: Any) -> Decimal | None:
            if value is None or isinstance(value, str) and not value.strip():
                return None
            found = number(value) if isinstance(value, str) else value
            if not isinstance(found, (int, float)) or not math.isfinite(found):
                problems.append(table_text.clean_first(kind.upper(), str(value)))
                raise ValueError(problems[-1])
            return Decimal(found if isinstance(found, int) else f"{found:.15g}")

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
                return float(self.total)
            if not self.count:
                return None
            return float(self.total / self.count if kind == "avg" else self.total)

        finalize = value

    return Aggregate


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


def _line(values: Iterable[Any], show: Callable[[Any], str] = _cell) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow([show(v) for v in values])
    return buf.getvalue()


def safe_cell(value: Any) -> str:
    """As it goes into a file that somebody may open in a spreadsheet: what would run as a formula there gets a mark in front."""
    text = _cell(value)
    return f"'{text}" if _FORMULA.match(text) else text


def _without_mark(text: str) -> str:
    return text[1:] if text[:1] == "'" and _FORMULA.match(text[1:]) else text


@dataclass(frozen=True)
class Given:
    """What was put into a folder of its own for a helper. Everything else in there it made itself."""

    names: Iterable[str]

    def has(self, path: str) -> bool:
        return path.casefold() not in {name.casefold() for name in self.names}

    def add(self, path: str) -> None:
        """Nothing to write down."""


class Keeper:
    """Writes the rows of an answer into a file, for a helper that may write files (``save_as``).

    The model gives a name and nothing else, so one word of it could take the place of a list that somebody made. The file is
    therefore a new one, or one that a helper made and nobody changed since (``own``). It is never one out of which the rows come,
    and with it no table gets another meaning. When the work is stopped the thread goes on, and writes nothing any more."""

    def __init__(self, ws: SpaceWorkspace, name: str, own: Made | Given | None = None) -> None:
        self.ws, self.name, self.own = ws, name, own
        self.reads: set[str] = set()  # the files out of which the rows come
        self.refused = ""

    def _path(self) -> Path:
        """Where it goes, inside the folder."""
        try:
            rel = self.ws.resolve(self.name).relative_to(self.ws.root)
            good = rel.suffix.lower() == ".csv" and not _ODD_NAME.search(rel.as_posix()) and max(len(part.encode()) for part in rel.parts) <= LONGEST_NAME
        except WorkspaceError:
            raise
        except ValueError:  # half an emoji
            good = False
        if not good:
            raise WorkspaceError("save_as is a file name that ends in .csv. Take a short one of letters and digits")
        for folder in rel.parents[:-1]:
            if (self.ws.root / folder).is_file():
                raise WorkspaceError(f"{folder.as_posix()} is a file and no folder. Save under another name")
        return rel

    def _taken(self, name: Path) -> str:
        there = os.path.lexists(self.ws.root / name)
        if there and (name.as_posix() in self.reads or self.own is None or not self.own.has(name.as_posix())):
            return f"{name.as_posix()} is there already and stays as it is. Save under another name"
        return ""

    def why_not(self) -> str:
        if self.refused:
            return self.refused
        try:
            name = self._path()
        except WorkspaceError as exc:
            return str(exc)
        if why := self._taken(name):
            return why
        files, table = _files(self.ws), _table_name(name.stem)
        before, after = ({t.name: t.path for t in _named(some)} for some in (files, {*files, name}))
        if after.get(table, name.as_posix()) != name.as_posix():  # who asks for its table would get the other file
            return f"{after[table]} is the table {table} already. Save under another name"
        for table, path in before.items():
            if after.get(table, path) != path:
                return f"{path} is the table {table} already. Save under another name"
        return ""

    def __call__(self, table: str) -> str:
        why = self.why_not()  # it looks at every table, and nobody has to wait for that
        with CHANGING:
            if why := why or self.refused or self._taken(self._path()):
                raise WorkspaceError(why)
            name = self._path().as_posix()
            done = self.ws.write(name, table, most=TABLE_BYTES)
            if self.own is not None:
                self.own.add(name)
        return done


async def in_thread(save: Keeper | None, do: Callable[..., str], *args: Any) -> str:
    """``do(*args, save)`` beside everything else."""
    try:
        return await asyncio.to_thread(do, *args, save)
    except asyncio.CancelledError:
        if save is not None:
            with CHANGING:  # what is just being written is finished, and nothing comes after it
                save.refused = "this work was stopped"
        raise


def no_path(exc: Exception) -> str:
    """What went wrong, without the place on this server that the system names with it."""
    return (exc.strerror or "that file cannot be used") if isinstance(exc, OSError) else str(exc)


def _schema_text(tables: list[_Table]) -> str:
    text = "\n".join(f"table: {t.schema()}" for t in tables)
    return text if len(text) <= SCHEMA_CHARS else text[:SCHEMA_CHARS] + " ...(more columns not shown)"


def run(ws: SpaceWorkspace, sql: str, save: Callable[[str], str] | None = None, *, time_limit_s: float = TIME_LIMIT_S) -> str:
    """Run one SELECT. Always returns text the agent can read; refusals start DENIED. ``save`` gets every row as CSV and says what became of it."""
    try:
        return _run(ws, table_text.as_seen(sql or "").strip(), time_limit_s, save)
    except OSError as exc:
        return f"DENIED: {no_path(exc)}"
    except (sqlite3.Error, sqlite3.Warning, ValueError) as exc:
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
        notes += [f"note: {n}" for _, n in table.notes]
    return "\n".join([_schema_text(fine), *notes[:10]])


def _run(ws: SpaceWorkspace, sql: str, time_limit_s: float, save: Callable[[str], str] | None) -> str:
    tables = _tables(ws)
    if not sql:
        if not tables:
            raise TableCalcError(NO_FILES)
        return _list(ws, tables)
    by_name, also = {t.name: t for t in tables}, file_names(tables)
    wanted: list[_Table] = []
    called: dict[str, _Table] = {}
    problems: list[str] = []
    told: list[str] = []
    shown: list[set[str] | None] = []
    size = 0
    loading, deadline = False, math.inf
    strict = table_text.casts(sql)
    conn = sqlite3.connect(":memory:")

    def authorize(*asked: Any) -> int:
        if asked[0] == sqlite3.SQLITE_RECURSIVE:
            problems.append("WITH RECURSIVE is not allowed. Write the months, days or numbers that you need: WITH m(month) AS (VALUES ('2026-01'), ('2026-02')) SELECT ...")
        return sqlite3.SQLITE_OK if loading else _authorize(*asked)

    def ask(query: str) -> list[Any] | None:
        """What the check wants to know from the tables themselves. It may not take long, and nobody hears of it when it does."""
        nonlocal deadline
        before, began = deadline, time.monotonic()
        deadline = began + time_limit_s / 5
        try:
            return conn.execute(table_text.casts(query)).fetchmany(SAVE_ROWS)
        except (sqlite3.Error, sqlite3.Warning):
            problems.clear()
            return None
        finally:
            deadline = before + time.monotonic() - began

    def load(table: _Table, codes: Iterable[str] = ()) -> None:
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, room)
        _load(conn, table, _read(ws, table, codes))
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)

    room = conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
    try:
        for kind in ("sum", "avg", "total"):
            conn.create_window_function(kind, 1, _strict_aggregate(kind, problems))
        for name, does in table_text.functions(problems, MAX_VALUE_BYTES).items():
            conn.create_function(name, -1, does)
        conn.create_collation("by_steps", table_text.by_steps)
        conn.set_authorizer(authorize)
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        try:
            while True:
                deadline = time.monotonic() + time_limit_s
                try:
                    conn.execute(f"EXPLAIN {strict}").close()
                    break
                except sqlite3.OperationalError as exc:
                    # Nothing runs yet: SQLite names the first table it does not have.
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
                    load(table)
                    wanted.append(table)
                    called[table.name] = table
                if known is not None:  # the name of its file: a second name for the same table
                    conn.execute('CREATE VIEW "{}" AS SELECT * FROM "{}"'.format(asked.replace('"', '""'), known.name))
                    called[asked] = known
                loading = False
            codes: set[tuple[str, str]] = set()
            while True:
                named = {name: list(zip((c.lower() for c in t.columns), t.kinds, strict=True)) for name, t in called.items()}
                try:
                    if why := table_check.refused(sql, named, told, ask, shown):
                        raise TableCalcError(why)
                    break
                except table_check.AsText as beside:
                    found = (beside.kind.table, beside.kind.sql)
                    if found in codes:
                        raise TableCalcError(f"{beside} is held beside codes, and holds numbers") from None
                    codes.add(found)
                    loading, deadline = True, math.inf
                    conn.execute(f'DROP TABLE "{found[0]}"')
                    load(called[found[0]], [column for name, column in codes if name == found[0]])
                    loading = False
            deadline = time.monotonic() + time_limit_s
            cursor = conn.execute(strict)
            if cursor.description is None:
                raise TableCalcError("only one SELECT statement is allowed")
            if isinstance(save, Keeper):
                save.reads = {t.path for t in wanted}
                if why := save.why_not():
                    raise TableCalcError(why)
            columns = [table_text.as_written(str(d[0])) for d in cursor.description]
            rows = cursor.fetchmany(ROW_CAP + 1)
            whole, count = [_line(columns, safe_cell)] if save else [], len(rows)
            whole += [_line(r, safe_cell) for r in rows] if save else []
            size = sum(map(len, whole))
            for row in cursor if save else ():  # one by one: a join without its condition is stopped long before the memory is full
                count += 1
                whole.append(_line(row, safe_cell))
                size += len(whole[-1])
                if count > SAVE_ROWS or size > TABLE_BYTES:
                    break
        except (sqlite3.Error, sqlite3.Warning) as exc:
            raise TableCalcError(_explain(exc, problems, tables, wanted, time_limit_s)) from exc
    finally:
        conn.close()

    used = shown[0] if shown else None
    notes = [f"note: {n}" for n in dict.fromkeys((*told[:6], *(n for t in wanted for c, n in t.notes if used is None or c.lower() in used)))][:10]
    top = _schema_text(wanted) + ("\n" + "\n".join(notes)[:NOTE_CHARS] if notes else "")
    more = len(rows) > ROW_CAP
    body, shown = _line(columns)[:SCHEMA_CHARS], 0
    for row in rows[:ROW_CAP]:
        line = _line(row)
        if len(top) + len(body) + len(line) > OUT_CHARS:
            more = True
            break
        body += line
        shown += 1
    head = f"rows: {shown} truncated: {'true' if more else 'false'}"
    if save:
        if count > SAVE_ROWS or size > TABLE_BYTES:
            raise TableCalcError(f"these are more than {SAVE_ROWS:,} rows or {TABLE_BYTES // 1024**2} MB, so nothing was saved. Add up or filter first, and look at the conditions of each JOIN")
        done = save("".join(whole))
        head += (" (there are more rows than shown; all of them are in the file)" if more else "") + f"\n({done}: all {count} rows)"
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

