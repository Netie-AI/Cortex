"""``table_calc``: one read-only SELECT over the CSV files in a bot's workspace.

A model adding up a column in its head gets it wrong, so the sum is done here.
The CSVs are loaded into an in-memory stdlib sqlite3 database, never duckdb
(that stays under ``CortexOS/execution/``) and never ``crew.db``. After loading,
an authorizer permits only SELECT, READ and FUNCTION, so ATTACH, PRAGMA and
writes are refused by SQLite itself rather than by matching words in the query.
SQLite also says which tables a query needs: it is asked to prepare the query, and
each table it reports missing is loaded.

A column of numbers with a few blanks or dashes is a number column; those cells are
missing, and the reply says so. Every other column is text, and what SQLite makes of text
without a word is refused: ``table_text`` says how.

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
from pathlib import Path
from typing import Any

from CortexOS.crew import table_text
from CortexOS.crew.table_text import MISSING, NUMBER, Kind, number
from CortexOS.crew.workspace import CHANGING, TABLE_BYTES, Made, SpaceWorkspace, WorkspaceError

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
    notes: list[str] = field(default_factory=list)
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


def _read(ws: SpaceWorkspace, table: _Table) -> list[list[Any]]:
    """Fill in the table's columns, types and notes. Returns its values by column."""
    path = ws.resolve(table.path)
    columns, rows = read_csv(decode(path.read_bytes()), path.suffix.lower())
    if not columns:
        raise TableCalcError(f"{table.path} is empty")
    table.columns, table.types, table.notes, table.kinds = columns, [], [], []
    parsed: list[list[Any]] = []
    blanks: list[str] = []
    for i, column in enumerate(columns):
        cells = [r[i].strip() for r in rows]
        numbers = [number(c) if c else None for c in cells]
        filled = [c for c in cells if c]
        good = sum(1 for v in numbers if v is not None)
        odd = [c for c in filled if number(c) is None]
        if good and 3 * len(odd) <= len(filled) and all(MISSING.fullmatch(c) for c in odd):
            table.types.append("REAL")
            table.kinds.append(replace(NUMBER, where=f'"{column}" in {table.name}', texts=[c for c, v in zip(cells, numbers, strict=True) if v is not None] if good <= table_text.MANY else ()))
            parsed.append(numbers)
            if missing := len(cells) - good:
                like = f", for example {odd[0][:40]!r}" if odd else ""
                (table.notes if odd else blanks).append(
                    f'"{column}" in {table.name}: {missing} of {len(cells)} cells hold no number{like}. They '
                    f'count as missing, not 0, and sort lowest: add WHERE "{column}" IS NOT NULL to rank from the bottom'
                )
            continue
        words = [c for c in filled if not MISSING.fullmatch(c)]
        kind = table_text.kind_of(column, table.name, words)
        table.types.append("TEXT")
        table.kinds.append(kind)
        # A dash among amounts or days is a cell without one. Among words it is a word.
        none = len(words) < len(filled) and (kind is None or kind.what in {"amounts", "days"} or all(map(table_text.ISO.fullmatch, words)))
        parsed.append([c if c and not (none and MISSING.fullmatch(c)) else None for c in cells])
        if good:
            table.notes.append(
                f'"{column}" in {table.name} is text: {len(odd)} of {len(filled)} values are '
                f"not plain numbers, for example {odd[0][:40]!r}"
            )
        elif none and words:
            table.notes.append(f'"{column}" in {table.name}: {len(filled) - len(words)} of {len(cells)} cells hold none of it, for example {next(c for c in filled if MISSING.fullmatch(c))!r}. They count as missing')
        if kind and kind.what in {"amounts", "days"}:
            table.notes.append(kind.say)
        if kind and not kind.sure and kind.what != "days" and (two := table_text.alike(kind)):
            table.notes.append(two)
    table.notes += blanks
    return parsed


def _load(conn: sqlite3.Connection, table: _Table, values: list[list[Any]]) -> None:
    ddl = ", ".join(
        f'"{c}" {t}' + (" COLLATE by_steps" if k and k.what == "codes" else "")
        for c, t, k in zip(table.columns, table.types, table.kinds, strict=True)
    )
    conn.execute(f'CREATE TABLE "{table.name}" ({ddl})')
    marks = ", ".join("?" * len(table.columns))
    conn.executemany(f'INSERT INTO "{table.name}" VALUES ({marks})', zip(*values, strict=True))
    conn.commit()


def _strict_aggregate(kind: str, problems: list[str]) -> type:
    """SUM/AVG/TOTAL that refuse text. SQLite would count 'RM 1,200' as 0."""

    class Aggregate:
        def __init__(self) -> None:
            self.total = 0.0
            self.count = 0

        def _value(self, value: Any) -> float | None:
            if value is None or isinstance(value, str) and not value.strip():
                return None
            found = number(value) if isinstance(value, str) else value
            if not isinstance(found, (int, float)):
                problems.append(table_text.clean_first(kind.upper(), str(value)))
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
        return _run(ws, (sql or "").strip(), time_limit_s, save)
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
    named: dict[str, table_text.Named] = {}
    problems: list[str] = []
    told: list[str] = []
    size = 0
    loading, deadline = False, math.inf
    strict = table_text.casts(sql)
    conn = sqlite3.connect(":memory:")

    def authorize(*asked: Any) -> int:
        return sqlite3.SQLITE_OK if loading else _authorize(*asked)

    try:
        room = conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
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
                    cursor = conn.execute(strict)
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
                    named[table.name] = list(zip((c.lower() for c in table.columns), table.kinds, strict=True))
                if known is not None:  # the name of its file: a second name for the same table
                    conn.execute('CREATE VIEW "{}" AS SELECT * FROM "{}"'.format(asked.replace('"', '""'), known.name))
                    named[asked] = list(zip((c.lower() for c in known.columns), known.kinds, strict=True))
                loading = False
            if cursor.description is None:
                raise TableCalcError("only one SELECT statement is allowed")
            if why := table_text.refused(sql, named, told):
                raise TableCalcError(why)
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

    notes = [f"note: {n}" for n in (*told[:4], *(n for t in wanted for n in t.notes))][:10]

    top = _schema_text(wanted) + ("\n" + "\n".join(notes)[:SCHEMA_CHARS] if notes else "")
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

