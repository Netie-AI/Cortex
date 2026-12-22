"""``table_calc``: one read-only SELECT over the CSV files in a bot's workspace.

A model adding up a column in its head gets it wrong, so the sum is done here.
The CSVs are loaded into an in-memory stdlib sqlite3 database, never duckdb
(that stays under ``CortexOS/execution/``) and never ``crew.db``. After loading,
an authorizer permits only SELECT, READ and FUNCTION, so ATTACH, PRAGMA and
writes are refused by SQLite itself rather than by matching words in the query.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from CortexOS.crew.workspace import SpaceWorkspace, WorkspaceError

ROW_CAP = 500
TIME_LIMIT_S = 5.0
MAX_LOAD_BYTES = 25 * 1024 * 1024
MAX_FILES = 200
MAX_VALUE_BYTES = 1_000_000
OUT_CHARS = 7000  # the runtime cuts tool text at 8000; stay under it and say so here
SCHEMA_CHARS = 1500
TABLE_SUFFIXES = {".csv", ".tsv"}

SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "table_calc",
        "description": (
            "Calculate over the CSV files in the workspace with one read-only SQL SELECT "
            "(SQLite). Use this for every total, average, count, ranking, filter or join; "
            "never add numbers up yourself. The table name is the file name without .csv, "
            'lower case, other characters as _ (Sales 2026.csv is sales_2026). Put "double '
            'quotes" around column names with spaces. Send an empty sql to list the tables '
            f"and columns. At most {ROW_CAP} rows come back; read the truncated flag."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "one SELECT statement"}},
            "required": ["sql"],
        },
    },
}

_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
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


def _tables(ws: SpaceWorkspace) -> list[_Table]:
    out: list[_Table] = []
    seen: set[str] = set()
    for path in sorted(ws.root.rglob("*")):
        if path.suffix.lower() not in TABLE_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(ws.root).as_posix()
        try:
            ws.resolve(rel)
        except WorkspaceError:
            continue  # a link that points outside the workspace
        base = re.sub(r"\W", "_", path.stem).lower()
        if not base or base[0].isdigit() or base.startswith("sqlite_"):
            base = f"t_{base}"
        name, n = base, 2
        while name in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name)
        out.append(_Table(name=name, path=rel))
        if len(out) >= MAX_FILES:
            break
    return out


def _load(conn: sqlite3.Connection, ws: SpaceWorkspace, table: _Table) -> None:
    path = ws.resolve(table.path)
    columns, rows = read_csv(decode(path.read_bytes()), path.suffix.lower())
    if not columns:
        raise TableCalcError(f"{table.path} is empty")
    table.columns = columns
    parsed: list[list[Any]] = []
    for i, column in enumerate(columns):
        cells = [r[i].strip() for r in rows]
        numbers = [number(c) if c else None for c in cells]
        filled = sum(1 for c in cells if c)
        good = sum(1 for v in numbers if v is not None)
        if filled and good == filled:
            table.types.append("REAL")
            parsed.append(numbers)
            continue
        table.types.append("TEXT")
        parsed.append([c or None for c in cells])
        if good:
            bad = next(c for c, v in zip(cells, numbers, strict=True) if c and v is None)
            table.notes.append(
                f'"{column}" in {table.name} is text: {filled - good} of {filled} values are '
                f"not plain numbers, for example {bad[:40]!r}"
            )
    ddl = ", ".join(f'"{c}" {t}' for c, t in zip(columns, table.types, strict=True))
    conn.execute(f'CREATE TABLE "{table.name}" ({ddl})')
    marks = ", ".join("?" * len(columns))
    conn.executemany(f'INSERT INTO "{table.name}" VALUES ({marks})', zip(*parsed, strict=True))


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
                problems.append(
                    f"{kind.upper()} met a value that is not a number: {str(value)[:40]!r}. "
                    "Clean the column first, for example CAST(REPLACE(x, 'RM', '') AS REAL), "
                    "or leave those rows out with WHERE."
                )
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


def _line(values: list[Any]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow([_cell(v) for v in values])
    return buf.getvalue()


def _schema_text(tables: list[_Table]) -> str:
    text = "\n".join(f"table: {t.schema()}" for t in tables)
    return text if len(text) <= SCHEMA_CHARS else text[:SCHEMA_CHARS] + " ...(more columns not shown)"


def run(ws: SpaceWorkspace, sql: str, *, time_limit_s: float = TIME_LIMIT_S) -> str:
    """Run one SELECT. Always returns text the agent can read; refusals start DENIED."""
    try:
        return _run(ws, (sql or "").strip(), time_limit_s)
    except (TableCalcError, WorkspaceError) as exc:
        return f"DENIED: {exc}"
    except (OSError, sqlite3.Error, sqlite3.Warning, ValueError) as exc:
        return f"DENIED: {exc}"


def _run(ws: SpaceWorkspace, sql: str, time_limit_s: float) -> str:
    tables = _tables(ws)
    if not tables:
        raise TableCalcError("there are no CSV files in this workspace")
    # Only the files the query names are loaded.
    wanted = [t for t in tables if t.name in sql.lower()] if sql else tables
    if sum(ws.resolve(t.path).stat().st_size for t in wanted) > MAX_LOAD_BYTES:
        raise TableCalcError(
            f"these CSV files are over {MAX_LOAD_BYTES // (1024 * 1024)} MB together. "
            "Name fewer tables. Available: " + ", ".join(t.name for t in tables)
        )
    problems: list[str] = []
    conn = sqlite3.connect(":memory:")
    try:
        for table in wanted:
            _load(conn, ws, table)
        conn.commit()
        notes = [f"note: {n}" for t in wanted for n in t.notes][:10]
        if not sql:
            return "\n".join([_schema_text(wanted), *notes])
        for kind in ("sum", "avg", "total"):
            conn.create_window_function(kind, 1, _strict_aggregate(kind, problems))
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        conn.set_authorizer(_authorize)
        deadline = time.monotonic() + time_limit_s
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            cursor = conn.execute(sql)
            if cursor.description is None:
                raise TableCalcError("only one SELECT statement is allowed")
            columns = [str(d[0]) for d in cursor.description]
            rows = cursor.fetchmany(ROW_CAP + 1)
        except (sqlite3.Error, sqlite3.Warning) as exc:
            raise TableCalcError(_explain(exc, problems, tables, wanted, time_limit_s)) from exc
    finally:
        conn.close()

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
    if more:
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
    known = _schema_text(wanted) or "tables: " + ", ".join(t.name for t in tables)
    return f"{text}\n{known}"

