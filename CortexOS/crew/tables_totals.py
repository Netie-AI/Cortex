"""Totals that go out with a table, and who owes how much and how late.

One rule holds for both: a value that could not be read is named beside the figure ("1 row not counted"). It is never a 0 and it
never just falls out of a sum.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from CortexOS.crew import gather_clean, tables_files
from CortexOS.crew.tables_formula import Money
from CortexOS.crew.tables_store import Store, TableError, unread_beside

HOWS = {"sum": "Sum", "average": "Average", "min": "Smallest", "max": "Largest", "filled": "Filled in", "empty": "Empty"}
BUCKETS = ("Not due", "1 to 30 days", "31 to 60 days", "61 to 90 days", "Over 90 days", "No due date")


def left_out(n: int) -> str:
    return f"{n:,} {'row' if n == 1 else 'rows'} not counted" if n else ""


def _missed(value: Any, beside: Any) -> bool:
    """Whether this cell holds something that a figure cannot take: words where a number belongs, or words kept from a file."""
    return isinstance(value, str) or (value is None and bool(beside))


def _plus(values: Sequence[Any]) -> Any:
    """Sum of amounts or numbers. Two currencies are not added."""
    coins = {v.currency for v in values if isinstance(v, Money)}
    if len(coins) > 1:
        return "Several currencies"
    total = sum((v.amount if isinstance(v, Money) else v for v in values), Decimal(0))
    return Money(total, coins.pop()) if coins else total


def _figure(how: str, column: Mapping[str, Any], values: list[Any], lost: int) -> Any:
    if not values:
        if how != "sum" or lost:
            return None
        return Money(Decimal(0), column["currency"]) if column["type"] == "money" else Decimal(0)
    if how in {"min", "max"}:
        return (min if how == "min" else max)(values, key=lambda v: v.amount if isinstance(v, Money) else v)
    total = _plus(values)
    if how == "sum" or isinstance(total, str):
        return total
    if isinstance(total, Money):
        return Money((total.amount / len(values)).quantize(Decimal("0.01"), ROUND_HALF_UP), total.currency)
    return (total / len(values)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def summary(
    columns: Sequence[Mapping[str, Any]], ids: Sequence[str], lines: Sequence[Sequence[Any]], totals: Any, groups: Any, by: Any, hidden: set[str]
) -> tuple[list[str], list[list[Any]]] | None:
    """(headings, rows) for the totals sheet: one row for each group as the page shows them, and one for all."""
    totals = totals if isinstance(totals, Mapping) else {}
    at = {c["id"]: i for i, c in enumerate(columns)}
    wanted = [(c, totals[c["id"]]) for c in columns if c["id"] not in hidden and totals.get(c["id"]) in HOWS]
    beside = unread_beside(columns)
    line_of = dict(zip(ids, lines, strict=True))
    parts: list[tuple[str, list[Sequence[Any]]]] = []
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, Mapping) and isinstance(g.get("rows"), list):
            parts.append((str(g.get("name") or "Empty")[:200], [line_of[r] for r in map(str, g["rows"]) if r in line_of]))
    if not wanted and not parts:
        return None
    parts.append(("Total", list(lines)))

    def work(column: Mapping[str, Any], how: str, rows: Sequence[Sequence[Any]]) -> tuple[Any, int]:
        i, j = at[column["id"]], at.get(beside.get(column["id"], ""))
        if how in {"filled", "empty"}:
            n = sum(1 for r in rows if r[i] not in (None, "", []))
            return Decimal(n if how == "filled" else len(rows) - n), 0
        values = [r[i] for r in rows if isinstance(r[i], Money | Decimal | date)]
        lost = sum(1 for r in rows if _missed(r[i], r[j] if j is not None else None))
        return _figure(how, column, values, lost), lost

    worked = [[work(c, how, rows) for c, how in wanted] for _, rows in parts]
    missed = [any(row[n][1] for row in worked) for n in range(len(wanted))]
    heads = [str(by or "")[:80] if len(parts) > 1 else "", "Rows"]
    for n, (c, how) in enumerate(wanted):
        heads.append(f"{HOWS[how]} of {tables_files.heading(c)}" if how not in {"filled", "empty"} else f"{HOWS[how]}: {c['name']}")
        if missed[n]:
            heads.append(f"{c['name']} not counted")
    out = []
    for (label, rows), figures in zip(parts, worked, strict=True):
        line: list[Any] = [label, Decimal(len(rows))]
        for n, (figure, lost) in enumerate(figures):
            line.append(figure)
            if missed[n]:
                line.append(left_out(lost))
        out.append(line)
    return heads, out


# -- who owes how much, and how late --------------------------------------------


def _kind(column: Mapping[str, Any]) -> str:
    kind = column.get("gives") if column["type"] == "formula" else column["type"]
    return "number" if kind == "money" else str(kind or "")


def _first(columns: Sequence[Mapping[str, Any]], *tests: Any) -> str:
    for test in tests:
        if hit := next((c for c in columns if test(c, gather_clean._words(c["name"]))), None):
            return str(hit["id"])
    return ""


def _choose(columns: Sequence[Mapping[str, Any]]) -> tuple[dict[str, list[Mapping[str, Any]]], dict[str, str]]:
    """The columns that could be each of the three, and the ones their kind and heading point to. No heading that fits: nothing is picked."""
    choices = {
        "who": [c for c in columns if c["type"] in {"text", "choice", "person", "link"} and not c.get("unread_of")],
        "amount": [c for c in columns if _kind(c) == "number"],
        "due": [c for c in columns if _kind(c) == "date"],
    }
    picked = {
        "who": _first(choices["who"], lambda c, _: gather_clean.is_party(c["name"]), lambda c, w: bool(w & {"debtor", "name", "nama"})),
        "amount": _first(
            choices["amount"], lambda c, w: bool(w & {"balance", "outstanding", "owed", "owing", "baki"}), lambda c, w: bool(w & {"amount", "total", "jumlah"}),
            lambda c, _: len(choices["amount"]) == 1,
        ),
        "due": _first(choices["due"], lambda c, w: "due" in w or {"jatuh", "tempo"} <= w),
    }  # fmt: skip
    return choices, picked


def aged(store: Store, table_id: str, who: str = "", amount: str = "", due: str = "", on: str = "") -> dict[str, Any]:
    """One line for each customer with what is owed in each age, the oldest debt first, and a total that is the plain total."""
    try:
        counted_from = date.fromisoformat(on) if on else store.today()
    except ValueError:
        raise TableError("The date to count from is not a date.") from None
    name, columns, lines = tables_files.lines(store, table_id)
    choices, picked = _choose(columns)
    for key, given in (("who", who), ("amount", amount), ("due", due)):
        if given:
            if given not in {c["id"] for c in choices[key]}:
                raise TableError({"who": "That column does not say who owes.", "amount": "That column does not hold amounts.", "due": "That column does not hold dates."}[key])
            picked[key] = given
    out: dict[str, Any] = {
        "table": name, "on": counted_from.isoformat(), **picked, "rows": None, "total": None, "note": "",
        "choices": {k: [{"id": c["id"], "name": c["name"]} for c in v] for k, v in choices.items()},
    }  # fmt: skip
    if not all(picked.values()):
        return out
    at = {c["id"]: i for i, c in enumerate(columns)}
    beside = unread_beside(columns)
    j = at.get(beside.get(picked["amount"], ""))
    people: dict[str, dict[str, Any]] = {}
    coins: set[str] = set()
    for line in lines:
        value, when = line[at[picked["amount"]]], line[at[picked["due"]]]
        missed = _missed(value, line[j] if j is not None else None)
        if value is None and not missed:
            continue
        said = str(line[at[picked["who"]]] or "").strip() or "No name"
        person = people.setdefault(said.casefold(), {"name": said, "sums": [Decimal(0)] * len(BUCKETS), "lost": 0})
        if missed:
            person["lost"] += 1
            continue
        if isinstance(value, Money):
            coins.add(value.currency)
            value = value.amount
        if isinstance(when, date):
            late = (counted_from - when).days
            bucket = 0 if late <= 0 else 1 if late <= 30 else 2 if late <= 60 else 3 if late <= 90 else 4
        else:
            bucket = 5
        person["sums"][bucket] += value
    if len(coins) > 1:
        raise TableError(f"The amounts are in {' and '.join(sorted(coins))}. Two currencies are not added up.")
    # the oldest debt first: the most over 90 days, then 61 to 90, and so on down
    ordered = sorted(people.values(), key=lambda p: ([-max(p["sums"][n], 0) for n in (4, 3, 2, 1)], -sum(p["sums"]), p["name"].casefold()))  # a credit never sinks a debt
    whole = [sum((p["sums"][n] for p in ordered), Decimal(0)) for n in range(len(BUCKETS))]
    shown = range(len(BUCKETS) if whole[5] or any(p["sums"][5] for p in ordered) else len(BUCKETS) - 1)

    def told(label: str, sums: Sequence[Decimal], lost: int) -> dict[str, Any]:
        return {"name": label, "figures": [f"{sums[n]:.2f}" for n in shown], "total": f"{sum(sums, Decimal(0)):.2f}", "note": left_out(lost)}

    lost = sum(p["lost"] for p in ordered)
    out.update(
        buckets=[BUCKETS[n] for n in shown], rows=[told(p["name"], p["sums"], p["lost"]) for p in ordered], total=told("Total", whole, lost),
        note=left_out(lost), currency=next(iter(coins), ""),
    )  # fmt: skip
    return out


def aged_sheet(got: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]], list[list[Any]]]:
    """The same as a sheet: real numbers, and the date it counts from in the name of the file."""
    if got["rows"] is None:
        raise TableError("Choose who owes, the amount and the due date first.")
    coin = got["currency"]
    money = {"type": "money", "currency": coin} if coin else {"type": "number"}
    notes = bool(got["note"])
    columns = [{"name": "Customer", "type": "text"}, *({"name": b, **money} for b in [*got["buckets"], "Total"])]
    if notes:
        columns.append({"name": "Not counted", "type": "text"})

    def amount(text: str) -> Any:
        return Money(Decimal(text), coin) if coin else Decimal(text)

    lines = [[r["name"], *map(amount, [*r["figures"], r["total"]]), *([r["note"]] if notes else [])] for r in [*got["rows"], got["total"]]]
    return f"{got['table']} aged {got['on']}", columns, lines
