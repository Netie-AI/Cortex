"""Tables from a CSV or an Excel file, and back.

In: ``look`` reads the file and says what it took each column for, what it could not read and what it leaves out. Nothing is
made until a person has seen that and presses the button (``bring``). A value that does not fit its column goes into a text
column beside it, "Price (as in the file)", so it is not lost. Out: every cell that a sheet could take for a formula is text.
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
import zlib
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from time import sleep as pause
from typing import Any

from CortexOS.crew import activity, gather_clean, gather_read, secret_mask
from CortexOS.crew import day as day_of
from CortexOS.crew import tables_formula as formula
from CortexOS.crew.tables_formula import Bad, Blank, Money
from CortexOS.crew.tables_store import (
    MAX_CHOICES,
    MAX_COLUMNS,
    MAX_LONG,
    MAX_ROWS,
    Sheets,
    Store,
    TableError,
    Unread,
    amount_of,
    canonical,
    covered,
    one_name,
    read_day,
    read_number,
    side_of,
    tidy,
)

MAX_FILE = 10 * 1024 * 1024
KEEP_LOOKS = 20
MOSTLY = 0.8
AT_ONCE = 300  # rows of an export while others wait
#: Stands above the totals in a saved CSV. A file brought in again stops there, so a total is never counted as a row.
TOTALS_MARK = "Totals (not rows of the table)"
BRING = ("text", "long", "number", "money", "date", "yes", "choice", "many", "person")
_NOTHING = {"", "-", "--", "n/a", "na", "nil", "null", "none", "tiada"}
_YES_NO = {"yes", "no", "true", "false", "y", "n", "ya", "tidak", "\u662f", "\u5426"}
#: What a sheet takes for the start of a formula, also after a space or a tab.
RISKY = re.compile(r"[\s\u00a0]*[=+\-@\uff1d\uff0b\uff0d\uff20]|[\t\r\n]")
_SCHEMA = "CREATE TABLE IF NOT EXISTS looks (id TEXT PRIMARY KEY, at TEXT NOT NULL, name TEXT NOT NULL, body BLOB NOT NULL)"


def _cell(cell: Any) -> str:
    """A cell of the file as text. Lines inside a cell stay lines."""
    if isinstance(cell, str):
        return "\n".join(gather_clean.plain(x) for x in cell.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    return gather_clean.plain(cell)


def look(store: Store, filename: str, data: bytes) -> dict[str, Any]:
    """What is in the file, sheet by sheet. Kept for a day so the person can take their time."""
    if not data:
        raise TableError("This file is empty.")
    if len(data) > MAX_FILE:
        raise TableError(f"This file is too big. The limit is {MAX_FILE // 1048576} MB.", 413)
    try:
        if gather_read.kind_of(filename, data) not in {"csv", "xlsx"}:
            raise TableError("Choose a CSV or an Excel file (.xlsx).")
        got = gather_read.read(filename, data)
    except gather_read.ReadError as exc:
        raise TableError(str(exc)) from None
    sheets = [_sheet(s.name, [[_cell(c) for c in row] for row in s.rows]) for s in got.sheets]
    sheets = [s for s in sheets if s["columns"]]
    if not sheets:
        raise TableError("There are no rows in this file.")
    look_id = uuid.uuid4().hex
    with store.change() as db:
        db.execute(_SCHEMA)
        db.execute("INSERT INTO looks VALUES (?, ?, ?, ?)", (look_id, activity.now(), filename[:200], zlib.compress(json.dumps(sheets, ensure_ascii=False).encode(), 3)))
        db.execute("DELETE FROM looks WHERE id NOT IN (SELECT id FROM looks ORDER BY at DESC, rowid DESC LIMIT ?)", (KEEP_LOOKS,))
    notes = list(got.problems)
    if got.kind == "xlsx":
        notes.append("Formulas in the file come in as the values they had when it was last saved.")
    return {"look": look_id, "file": filename, "notes": notes, "sheets": [_told(s, s["columns"]) for s in sheets]}


def _sheet(name: str, rows: list[list[str]]) -> dict[str, Any]:
    width = max((n for r in rows for n, c in enumerate(r, 1) if c), default=0)
    rows = [r[:width] + [""] * (width - len(r)) for r in rows]
    if not width:
        return {"name": name, "columns": [], "rows": []}
    head = gather_clean.find_header([[c.replace("\n", " ") for c in r] for r in rows])
    above = [" ".join(c for c in r if c)[:120] for r in rows[: head or 0] if any(r)]
    body = [(n, r) for n, r in enumerate(rows, 1) if n > (head + 1 if head is not None else 0)]
    end = next((k for k, (_, r) in enumerate(body) if r[0] == TOTALS_MARK and not any(r[1:])), len(body))
    body = body[:end]
    blank = sum(1 for _, r in body if not any(r))
    body = [(n, r) for n, r in body if any(r)]
    totals = [n for n, r in body if gather_clean._is_total([c.replace("\n", " ") for c in r], width)]
    names: list[str] = []
    for i in range(width):
        label = (rows[head][i] if head is not None else "").replace("\n", " ").replace("[", "(").replace("]", ")").lstrip("#").strip()[:60] or f"Column {i + 1}"
        base, k = label, 2
        while label.casefold() in {n.casefold() for n in names}:
            label, k = f"{base[:55]} {k}", k + 1
        names.append(label)
    columns = [{"i": i, "name": names[i], **_guess(names[i], [r[i] for _, r in body if _ not in totals])} for i in range(width)]
    columns = [c for c in columns if c.pop("filled") or head is not None and rows[head][c["i"]]]
    return {"name": name, "columns": columns, "rows": body, "above": above, "blank": blank, "totals": totals, "no_head": head is None}


def _guess(name: str, cells: list[str]) -> dict[str, Any]:
    """What a column holds, from what stands in it. The person can say otherwise."""
    filled = [c for c in cells if c.casefold() not in _NOTHING]
    out: dict[str, Any] = {"type": "text", "filled": len(filled), "day_first": True}
    if not filled:
        return out
    if any("\n" in c or len(c) > 160 for c in filled):
        return {**out, "type": "long"}
    enough = MOSTLY * len(filled)
    lone = not gather_clean.is_id(name) and not gather_clean._words(name) & gather_clean._TEXT_WORDS
    if sum(gather_clean.day(c) is not None for c in filled) >= enough:
        by_day, by_month = gather_clean._day_order(filled)
        both = [c for c in filled if (d := gather_clean.day(c)) and d.a and d.a <= 12 and d.b <= 12 and d.a != d.b]
        return {**out, "type": "date", "day_first": not (by_month and not by_day), "unsure": both[0] if both and by_day == by_month else ""}
    money = [m for c in filled if (m := amount_of(c)) is not None]
    if len(money) >= enough and lone and not any(re.fullmatch(r"0\d+", c) for c in filled):
        coins = [m.currency for m in money if m.currency]
        if coins:
            coin = max(set(coins), key=coins.count)
            return {**out, "type": "money", "currency": {"$": "SGD", "\u00a5": "CNY"}.get(coin, coin)}
        if gather_clean._words(name) & {"price", "amount", "cost", "total", "rm", "value", "salary", "rate", "fee", "harga", "jumlah", "paid", "worth", "deposit", "balance"} and not any(m.percent for m in money):
            return {**out, "type": "money", "currency": "MYR"}
        if not any(m.percent for m in money):
            return {**out, "type": "number"}
        return out
    low = {c.casefold() for c in filled}
    if low <= _YES_NO:
        return {**out, "type": "yes"}
    if len(filled) >= 5 and len(low) <= min(12, len(filled) / 2) and all(len(c) <= 40 for c in filled):
        return {**out, "type": "choice"}
    return out


def _read(column: Mapping[str, Any], text: str) -> Any:
    """One cell of the file for its column. A choice stays its words: the list of choices is made from them."""
    kind = column["type"]
    if text.casefold() in _NOTHING and kind not in {"text", "long"}:
        return None
    if not text:
        return None
    if kind in {"number", "money"}:
        return read_number(text, column.get("currency") or "MYR" if kind == "money" else None)
    if kind == "date":
        day, timed = read_day(text, day_of.today(), day_first=column.get("day_first", True))
        if timed:
            raise Unread(f"{text[:40]!r} has a time in it. The date is kept.", [day.isoformat()])
        return day.isoformat()
    if kind == "yes":
        low = text.casefold()
        if low in {"yes", "true", "y", "ya", "1", "x", "\u662f", "\u2713"}:
            return True
        if low in {"no", "false", "n", "tidak", "0", "\u5426"}:
            return None
        raise Unread(f"{text[:40]!r} is not a yes or a no.")
    if kind == "choice":
        return covered(tidy(text, 80, "A choice").replace("[", "(").replace("]", ")"), str(column.get("name") or ""))[:80]
    if kind == "many":
        return [covered(p.strip()[:80].replace("[", "(").replace("]", ")"), str(column.get("name") or ""))[:80] for p in re.split(r"[;,\n\uff0c\u3001]", text) if p.strip()]
    return tidy(text, MAX_LONG if kind == "long" else 80 if kind == "person" else 1000, "This", lines=kind == "long")


def _told(sheet: Mapping[str, Any], columns: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The look, for the page: each column with examples and with what does not fit it."""
    rows = [(n, r) for n, r in sheet["rows"] if n not in sheet["totals"]]
    out = []
    for c in columns:
        filled = [(n, r[c["i"]]) for n, r in rows if r[c["i"]]]
        unread = []
        for n, text in filled:
            try:
                _read(c, text)
            except Unread as exc:
                unread.append({"row": n, "value": text[:60], "why": str(exc)})
        signs = ""
        if c["type"] in {"number", "money"} and (sides := [side for _, t in filled if (side := side_of(t)[1])]):
            signs = "CR is read as minus and DR as plus, as on a list of what customers owe you."
            if 2 * sides.count("CR") > len(filled):
                signs = "Most of these are CR, so this looks like a list of what you owe. CR is still read as minus and DR as plus."
        choices = len({t.casefold() for _, t in filled}) if c["type"] == "choice" else 0
        if choices > MAX_CHOICES:
            unread = [{"row": 0, "value": "", "why": f"There are {choices} different values, and a list holds {MAX_CHOICES}. Keep it as text."}]
        out.append({
            **{k: v for k, v in c.items()}, "examples": list(dict.fromkeys(t.replace("\n", " ")[:40] for _, t in filled))[:3], "filled": len(filled),
            "signs": signs, "unread": unread[:8], "unread_count": len(unread), "too_many": choices > MAX_CHOICES,
        })  # fmt: skip
    return {
        "name": sheet["name"], "columns": out, "rows": len(rows), "above": sheet["above"], "blank": sheet["blank"], "no_head": sheet["no_head"],
        "totals": [{"row": n, "text": "  ".join(c for c in next(r for k, r in sheet["rows"] if k == n) if c)[:120]} for n in sheet["totals"]],
        "sample": [[c.replace("\n", " ")[:80] for c in r] for _, r in rows[:5]], "too_long": max(0, len(rows) - MAX_ROWS), "too_wide": max(0, len(out) - MAX_COLUMNS),
    }  # fmt: skip


def _kept_look(store: Store, look_id: Any, n: Any) -> tuple[str, dict[str, Any]]:
    with store.change() as db:
        db.execute(_SCHEMA)
        row = db.execute("SELECT * FROM looks WHERE id = ?", (str(look_id),)).fetchone()
    if row is None:
        raise TableError("This file was looked at too long ago. Choose it again.", 404)
    sheets = json.loads(zlib.decompress(row["body"]))
    if not isinstance(n, int) or not 0 <= n < len(sheets):
        raise TableError("Say which sheet of the file.")
    return row["name"], sheets[n]


def _asked(sheet: Mapping[str, Any], given: Any) -> list[dict[str, Any]]:
    """The columns as the person left them on the page."""
    known = {c["i"]: c for c in sheet["columns"]}
    out = []
    for g in given if isinstance(given, list) else []:
        c = known.get(g.get("i")) if isinstance(g, Mapping) else None
        if c is None:
            raise TableError("That column is not in the file.")
        if g.get("skip"):
            continue
        kind = g.get("type", c["type"])
        if kind not in BRING:
            raise TableError("Say what each column holds.")
        coin = str(g.get("currency") or c.get("currency") or "MYR").upper()
        if not re.fullmatch(r"[A-Z]{3}", coin):
            raise TableError("The currency is three letters, such as MYR or SGD.")
        out.append({"i": c["i"], "name": one_name(g.get("name", c["name"]), "The name of the column", 60), "type": kind, "currency": coin, "day_first": g.get("day_first", c.get("day_first", True)) is not False, "to": g.get("to")})
    if not out:
        raise TableError("Choose one column at least.")
    names = [c["name"].casefold() for c in out]
    if twin := next((n for n in names if names.count(n) > 1), None):
        raise TableError(f"Two columns are called {twin}. Give one another name.")
    return out


def again(store: Store, look_id: Any, n: Any, given: Any) -> dict[str, Any]:
    """The same look after the person changed what a column holds."""
    _, sheet = _kept_look(store, look_id, n)
    return _told(sheet, _asked(sheet, given))


def bring(store: Store, body: Mapping[str, Any], who: str) -> dict[str, Any]:
    """Make a table from the file, or add its rows to one that is there. All of it or nothing."""
    filename, sheet = _kept_look(store, body.get("look"), body.get("sheet", 0))
    columns = _asked(sheet, body.get("columns"))
    rows = [(n, r) for n, r in sheet["rows"] if body.get("totals") is True or n not in sheet["totals"]]
    if len(rows) > MAX_ROWS:
        raise TableError(f"This has {len(rows):,} rows. A table holds {MAX_ROWS:,}, so nothing was brought in. Split the file and bring in each part.")
    if body.get("into"):
        return _into(store, str(body["into"]), columns, rows, who)
    cells: list[dict[str, Any]] = [{} for _ in rows]
    extra: dict[str, list[tuple[int, str]]] = {}
    lost = 0
    for c in columns:
        for k, (_, r) in enumerate(rows):
            try:
                value = _read(c, r[c["i"]])
            except Unread as exc:
                value = exc.new[0] if c["type"] == "date" and exc.new else None
                extra.setdefault(c["name"], []).append((k, r[c["i"]]))
                lost += 1
            if value not in (None, []):
                cells[k][c["name"]] = secret_mask.kept(value, c["name"]) if c["type"] in {"text", "long", "person"} else value
    made: list[dict[str, Any]] = []
    marked: dict[str, str] = {}  # the column beside -> the column whose unread words it holds
    for c in columns:
        one = {"name": c["name"], "type": c["type"], "currency": c["currency"]}
        if c["type"] in {"choice", "many"}:
            said: dict[str, str] = {}
            for row in cells:
                for v in (row.get(c["name"]) if isinstance(row.get(c["name"]), list) else [row.get(c["name"])]) or []:
                    if v:
                        said.setdefault(v.casefold(), v)
            if len(said) > MAX_CHOICES:
                raise TableError(f"{c['name']} has {len(said)} different values, and a list of choices holds {MAX_CHOICES}. Bring it in as text.")
            one["options"] = [{"name": v} for v in said.values()]
        made.append(one)
        if c["name"] in extra:
            beside = f"{c['name'][:40]} (as in the file)"
            marked[beside] = c["name"]
            made.append({"name": beside, "type": "long"})
            for k, text in extra[c["name"]]:
                cells[k][beside] = secret_mask.kept(tidy(text, MAX_LONG, "This", lines=True), c["name"])
    if len(made) > MAX_COLUMNS:
        raise TableError(f"This has {len(made)} columns, and a table holds {MAX_COLUMNS}. Leave some out.")
    with store.change() as db:
        table_id = store.new(body.get("name") or gather_read.stem(filename), who, made, rows=[], action="table.import", note=f"From {filename}"[:500])
        ids = {c["name"]: c for c in store.columns(table_id)}
        for beside, of in marked.items():
            kept = {k: v for k, v in ids[beside].items() if k != "id"}
            db.execute("UPDATE cols SET body = ? WHERE id = ?", (json.dumps({**kept, "unread_of": ids[of]["id"]}, ensure_ascii=False), ids[beside]["id"]))
        for c in made:
            if "options" in c:
                known = {o["name"].casefold(): o["id"] for o in ids[c["name"]]["options"]}
                for row in cells:
                    if (v := row.get(c["name"])) is not None:
                        row[c["name"]] = list(dict.fromkeys(known[x.casefold()] for x in v)) if isinstance(v, list) else known[v.casefold()]
        gid = store._group("", table_id, who, "table.import")
        store._insert(gid, table_id, [{ids[k]["id"]: v for k, v in row.items()} for row in cells], who, 1024.0)
    store.told(who, "table.import", f"table {table_id}", rows=len(rows), beside=lost)
    return {"table": table_id, "rows": len(rows), "beside": lost}


def _into(store: Store, table_id: str, columns: list[dict[str, Any]], rows: list[tuple[int, list[str]]], who: str) -> dict[str, Any]:
    """More rows for a table that is there. What does not fit is named with its row and stops the whole, so nothing goes in twice."""
    there = {c["id"]: c for c in store.columns(table_id)}
    wrong: list[dict[str, Any]] = []
    adds = []
    with store.change():
        store.sheets.look()
        pairs = [(c, there[c["to"]]) for c in columns if c.get("to") in there]
        if not pairs:
            raise TableError("Say for one column at least where it goes.")
        bodies = {t["id"]: {k: v for k, v in t.items() if k != "id"} for _, t in pairs}
        for n, r in rows:
            sets = {}
            for c, t in pairs:
                text = r[c["i"]]
                if not text or (text.casefold() in _NOTHING and t["type"] not in {"text", "long"}):
                    continue
                try:
                    if t["type"] == "formula":
                        raise Unread("This column is worked out by its formula.")
                    if t["type"] == "date":
                        text = read_day(text, day_of.today(), day_first=c["day_first"])[0].isoformat()
                    sets[t["id"]] = store._fit(t, text, bodies[t["id"]])
                except Unread as exc:
                    wrong.append({"row": n, "name": t["name"], "value": r[c["i"]][:60], "why": str(exc)})
            adds.append({"key": str(n), "set": sets})
        if wrong:
            store.sheets.forget()
            raise TableError(f"{len(wrong)} cells do not fit, so nothing was brought in. Row {wrong[0]['row']}, {wrong[0]['name']}: {wrong[0]['why']}", wrong=wrong[:50], wrong_count=len(wrong))
        done = {"group": ""}
        for at in range(0, len(adds), 5000):
            done = store.edit(table_id, who, adds=adds[at : at + 5000], action="table.import")
    return {"table": table_id, "rows": len(rows), "beside": 0, "group": done["group"] if len(adds) <= 5000 else ""}


# -- out ----------------------------------------------------------------------------


def safe(text: str) -> str:
    """Text for a sheet: with a mark in front when the sheet could take it for a formula."""
    return "'" + text if RISKY.match(text) else text


def lines(store: Store, table_id: str, ids: Sequence[str] | None = None, hidden: Sequence[str] = (), seen: list[str] | None = None) -> tuple[str, list[dict[str, Any]], list[list[Any]]]:
    """(name, columns, rows of values): numbers, amounts and dates as such, the rest as words.

    Taken a few hundred rows at a time, so others can go on. When something changes meanwhile it starts again: a file holds
    one moment. After a few times it takes the whole in one go.
    """
    sheets, tries = store.sheets, 0
    while True:
        sheets.warm(table_id)
        tries += 1
        with store.lock:
            name = store._table(table_id)["name"]
            sheets.look()
            rows, moment = sheets.rows(table_id), (sheets.seq, sheets.outer, sheets.day)
            order = [i for i in ids if i in rows] if ids is not None else sorted(rows, key=lambda r: (rows[r]["place"], r))
            columns = [c for c in store.columns(table_id) if c["id"] not in hidden]
        out: list[list[Any]] = []
        kept: list[str] = []  # the id of each line
        size = AT_ONCE if tries < 4 else max(1, len(order))
        for at in range(0, len(order), size):
            with store.lock:
                sheets.look()
                if moment != (sheets.seq, sheets.outer, sheets.day) and tries < 4:
                    break
                there = [rid for rid in order[at : at + size] if rid in sheets.rows(table_id)]
                out += [_line(sheets, table_id, rid, columns) for rid in there]
                kept += there
            pause(0.001)
        else:
            if seen is not None:
                seen[:] = kept
            return name, columns, out


def _line(sheets: Sheets, table_id: str, rid: str, columns: Sequence[Mapping[str, Any]]) -> list[Any]:
    line: list[Any] = []
    cells = sheets.rows(table_id)[rid]["cells"]
    for c in columns:
        if c["type"] == "formula":
            try:
                line.append(sheets.get(table_id, rid, c["id"]))
            except Bad as exc:
                line.append(f"Cannot be worked out: {exc}")  # never a 0
            except Blank:
                line.append(None)
        elif c["type"] in {"number", "money", "date"}:
            try:
                line.append(sheets.typed(c, cells.get(c["id"])))
            except Bad:  # words from before this was a column of numbers or dates: as they stand there
                line.append(cells.get(c["id"]))
        else:
            line.append(sheets.words(c, cells.get(c["id"])) or None)
    return line


def heading(column: Mapping[str, Any]) -> str:
    return f"{column['name']} ({column['currency']})" if column["type"] == "money" else str(column["name"])


def to_csv(columns: Sequence[Mapping[str, Any]], rows: Sequence[Sequence[Any]], totals: tuple[list[str], list[list[Any]]] | None = None) -> bytes:
    out = io.StringIO()
    write = csv.writer(out, lineterminator="\r\n")
    write.writerow([safe(heading(c)) for c in columns])

    def one(value: Any) -> str:
        if isinstance(value, Money):
            return canonical(value.amount, 2)
        if isinstance(value, Decimal):
            return canonical(value)  # digits only, so a minus in front is a number and no formula
        return "" if value is None else value.isoformat() if isinstance(value, date) else safe(formula.shown(value))

    write.writerows([one(v) for v in r] for r in rows)
    if totals:
        write.writerows([[], [TOTALS_MARK], [safe(h) for h in totals[0]]])
        write.writerows([one(v) for v in r] for r in totals[1])
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


def to_xlsx(name: str, columns: Sequence[Mapping[str, Any]], rows: Sequence[Sequence[Any]], totals: tuple[list[str], list[list[Any]]] | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook(write_only=True)
    sheet = book.create_sheet((re.sub(r"[\\/*?:\[\]']", " ", name).strip() or "Table")[:31])
    sheet.freeze_panes = "A2"
    for i, c in enumerate(columns, 1):
        longest = max([len(heading(c)), *(len(formula.shown(r[i - 1])) for r in rows[:200])])
        sheet.column_dimensions[get_column_letter(i)].width = min(60, max(10, longest + 2))

    def words(text: str, into: Any = None) -> Any:
        cell = WriteOnlyCell(sheet if into is None else into, value=ILLEGAL_CHARACTERS_RE.sub("", text)[:32767])
        cell.data_type = "s"  # openpyxl would read a leading "=" as a formula
        cell.quotePrefix = bool(RISKY.match(text))
        return cell

    def one(value: Any, into: Any = None) -> Any:
        into = sheet if into is None else into
        if value is None:
            return None
        amount = value.amount if isinstance(value, Money) else value
        if isinstance(amount, Decimal):
            cell = WriteOnlyCell(into, value=int(amount) if amount == amount.to_integral_value() and not isinstance(value, Money) else float(amount))
            cell.number_format = "#,##0.00" if isinstance(value, Money) else "General"
            return cell
        if isinstance(value, date):
            cell = WriteOnlyCell(into, value=datetime.combine(value, time()))
            cell.number_format = "yyyy-mm-dd"
            return cell
        return words(formula.shown(value), into)

    top = [words(heading(c)) for c in columns]
    for cell in top:
        cell.font = Font(bold=True)
    sheet.append(top)
    for r in rows:
        sheet.append([one(v) for v in r])
    if totals:
        sums = book.create_sheet("Totals")
        sums.freeze_panes = "A2"
        for i, head in enumerate(totals[0], 1):
            sums.column_dimensions[get_column_letter(i)].width = max(14, len(head) + 4)
        heads = [words(head, sums) for head in totals[0]]
        for cell in heads:
            cell.font = Font(bold=True)
        sums.append(heads)
        for r in totals[1]:
            sums.append([one(v, sums) for v in r])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
