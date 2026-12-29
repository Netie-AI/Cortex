"""The company deck, written by code from DMS figures. No model takes part.

A title is made from the same values its chart is given, so the two cannot disagree. A figure
that is missing is named on the last slide; it is never drawn as 0.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from CortexOS.crew import day as company_day
from CortexOS.crew.outputs_figures import (
    Figure,
    OutputError,
    Scale,
    clean,
    day,
    day_name,
    month_name,
    number,
    read,
    series,
    step,
    unfinished,
    why_missing,
    words,
)

PACK = "consult"
MAX_BARS = 10
MAX_STEPS = 5
#: More lines than this and a side table shrinks below a readable size.
MAX_LINES = 8
#: DMS lists stop at ten rows, so ten can mean more.
LIST_LIMIT = 10
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_MARKUP = re.compile(r"\*\*|==|\{\{|\}\}")
_IN_TEXT = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def _say(value: Any, limit: int = 120) -> str:
    """Text from the data, with nothing the deck engine reads as markup."""
    return clean(_MARKUP.sub(" ", clean(value, 2000)), limit)


# -- brand colours ---------------------------------------------------------


def _light(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_on_white(colour: str) -> float:
    return 1.05 / (_light(colour) + 0.05)


def readable(colour: str, need: float = 4.5) -> str:
    """The same hue, darkened only until it can be read on white."""
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    for part in range(100, -1, -1):
        out = "#" + "".join(f"{v * part // 100:02X}" for v in rgb)
        if contrast_on_white(out) >= need:
            return out
    return "#000000"


def brand_style(brand: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """(the deck engine's ``style.brand``, what was changed and why)."""
    out: dict[str, Any] = {}
    notes = []
    name = re.sub(r"[<>{};\"\\]", "", clean(brand.get("name"), 80))
    if name:
        out["name"] = name
    colours = [c for c in brand.get("colors") or [] if isinstance(c, str) and _HEX.fullmatch(c)][:2]
    used = []
    for colour in colours:
        fixed = readable(colour)
        if fixed.lower() != colour.lower():
            notes.append(
                f"Brand colour {colour.upper()} is too light to read on white "
                f"({contrast_on_white(colour):.1f} to 1, 4.5 is needed), so {fixed} was used."
            )
        used.append(fixed)
    if used:
        # One brand colour leads; without a second one the charts take it too.
        out["accent"], out["accent2"] = used[0], used[-1]
    if brand.get("logo"):
        out["logo"], out["logo_place"] = brand["logo"], "top-right"
    return out, notes


#: (name, amount, the row it came from)
Row = tuple[str, Decimal, dict[str, Any]]

# -- slides ----------------------------------------------------------------


class _Deck:
    def __init__(self, view: Mapping[str, Any], today: date) -> None:
        self.figures = read(view)
        self.view_tiles = [t for t in view.get("tiles") or [] if isinstance(t, Mapping)]
        self.today = today
        self.used: set[str] = set()
        self.skipped: dict[str, str] = {}
        self.notes: list[str] = []
        self.claims: list[dict[str, str]] = []
        self.kpis: list[dict[str, Any]] = []

    def take(self, tile_id: str) -> Figure | None:
        found = self.figures.get(tile_id)
        if found is None or not found.ok:
            return None
        if found.mixed:
            self.skipped[tile_id] = "It mixes currencies, so it was not added up."
            return None
        return found

    def dated(self, *figures: Figure | None) -> str:
        known = {f.as_of for f in figures if f is not None}
        if len(known) == 1 and None not in known:
            return f"data as of {day_name(next(iter(known)))}"  # type: ignore[arg-type]
        return f"read on {day_name(self.today)}"

    def source(self, *figures: Figure | None) -> str:
        kept = [f for f in figures if f is not None]
        self.used |= {f.id for f in kept}
        return f"company data, {', '.join(f.title for f in kept)}; {self.dated(*kept)}."

    def ranked(self, figure: Figure) -> tuple[list[Row], Scale] | None:
        """(name, amount, row), the largest first."""
        (amount, currency), names = figure.main(), figure.names()
        if amount is None or not names:
            self.skipped[figure.id] = "It does not hold one amount for each name."
            return None
        rows = [
            (_say(r.get(names[0]), 32) or "(no name)", value, r)
            for r in figure.rows
            if (value := number(r.get(amount))) is not None
        ]
        rows.sort(key=lambda r: r[1], reverse=True)
        return (rows[:MAX_BARS], Scale.of([r[1] for r in rows], currency)) if rows else None


def _bars(rows: list[Row], scale: Scale, title: str) -> dict[str, Any]:
    return {
        "type": "chart",
        "chart": "hbar",
        "title": title + (f" ({scale.unit})" if scale.unit else ""),
        "categories": [r[0] for r in rows],
        "values": [scale.plot(r[1]) for r in rows],
        "decimals": scale.places,
        "highlight": [0],
    }


def _side(title: str, columns: list[dict[str, Any]], rows: list[dict[str, Any]], icon: str) -> dict[str, Any]:
    """A table; or cards when there are so few rows that a table would leave the panel empty."""
    if len(rows) > MAX_LINES:
        title += f" (first {MAX_LINES} of {len(rows)})"
        rows = rows[:MAX_LINES]
    if len(rows) > 4:
        first = columns[0]["key"]
        kept = [{**r, first: clean(r[first], 26)} for r in rows]
        rest = 0.54 / (len(columns) - 1)
        columns = [{**c, "width": rest if i else 0.46} for i, c in enumerate(columns)]
        return {"type": "table", "title": title, "columns": columns, "rows": kept}
    items = []
    for row in rows:
        said = [f"{c['label']}: {row[c['key']]}" for c in columns[1:] if row.get(c["key"]) not in (None, "")]
        items.append({"icon": icon, "title": row[columns[0]["key"]], "text": "; ".join(said)})
    return {"type": "bullets", "title": title, "items": items, "cards": True}


def _percent(part: Decimal, whole: Decimal) -> str | None:
    return f"{100 * part / whole:.1f}" if whole > 0 and part >= 0 else None


def _sales(deck: _Deck) -> dict[str, Any] | None:
    figure = deck.take("sales_by_month")
    if figure is None:
        return None
    try:
        points, _ = series(figure)
    except OutputError as exc:
        deck.skipped[figure.id] = str(exc)
        return None
    while points and unfinished(points[-1][0], figure.as_of, deck.today):
        deck.notes.append(f"{month_name(points[-1][0])} is not finished, so it is not in the sales chart.")
        points.pop()
    if len(points) < 2:
        deck.skipped[figure.id] = "It needs two finished months."
        return None
    held = dict(points)
    last, value = points[-1]
    shown = points[-12:]
    scale = Scale.of([v for _, v in points], figure.currency)
    at = month_name(last)
    before = held.get(step(last, -1))
    change = 100 * (value - before) / before if before is not None and before > 0 else None
    kpi: dict[str, Any] = {"label": f"Sales, {at}", **scale.tile(value), "icon": "trend-up"}
    if change is None:
        title = f"Sales were {scale.text(value)} in {at}"
        short = title
    elif abs(change) < Decimal("0.05"):
        title = f"Sales held at {scale.text(value)} in {at}"
        short = f"Sales held steady in {at}"
        kpi["foot"] = "the same as the month before"
    else:
        up = change > 0
        size = f"{abs(change):.1f}%"
        title = f"Sales {'rose' if up else 'fell'} {size} in {at}, to {scale.text(value)}"
        short = f"Sales {'rose' if up else 'fell'} {size} in {at}"
        kpi |= {"delta": f"{'+' if up else '-'}{size}", "good": up, "foot": f"against {month_name(step(last, -1))}"}
        kpi["icon"] = "trend-up" if up else "trend-down"
    kpis = [kpi]
    old = held.get(step(last, -12))
    if old is not None and old > 0:
        year = 100 * (value - old) / old
        kpis.append(
            {
                "label": f"Against {month_name(step(last, -12))}",
                "value": f"{year:+.1f}%",
                "foot": f"it was {scale.text(old)}",
                "icon": "calendar",
            }
        )
    whole = [held.get(step(last, -i)) for i in range(12)]
    if all(v is not None for v in whole):
        total = sum((v for v in whole if v is not None), Decimal(0))
        kpis.append(
            {
                "label": "Last 12 months",
                **Scale.of([total], figure.currency).tile(total),
                "foot": f"{month_name(step(last, -11))} to {at}",
                "icon": "chart-bar",
            }
        )
    profit = deck.take("profit_by_month")
    if profit is not None:
        try:
            earned = dict(series(profit)[0]).get(last)
        except OutputError as exc:
            deck.skipped[profit.id], profit = str(exc), None
        else:
            share = _percent(earned, value) if earned is not None else None
            if share is None or profit.currency != figure.currency:
                profit = None
            else:
                kpis.append(
                    {
                        "label": f"Gross margin, {at}",
                        "value": f"{share}%",
                        "foot": f"{scale.text(earned)} gross profit",  # type: ignore[arg-type]
                        "icon": "chart-pie",
                    }
                )
    blocks: list[dict[str, Any]] = [
        {"type": "kpis", "style": "card", "items": kpis},
        {
            "type": "chart",
            "chart": "column",
            "title": "Sales by month" + (f" ({scale.unit})" if scale.unit else ""),
            "categories": [m for m, _ in shown],
            "values": [scale.plot(v) for _, v in shown],
            "decimals": scale.places,
            "highlight": [len(shown) - 1],
            "weight": 1.6,
        },
    ]
    kinds = deck.take("sales_by_category")
    ranked = deck.ranked(kinds) if kinds else None
    if kinds and ranked and len(ranked[0]) > 1:
        blocks.append(_bars(ranked[0][:6], ranked[1], kinds.title))
    else:
        kinds = None
    deck.kpis.append(dict(kpi))
    deck.claims.append({"icon": "chart-bar", "title": "Sales", "text": f"{title}.", "short": short})
    return {
        "layout": "dashboard",
        "kicker": "Sales",
        "title": title,
        "subtitle": "Finished months only",
        "source": deck.source(figure, profit, kinds),
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.62},
    }


def _owed(deck: _Deck) -> dict[str, Any] | None:
    totals, chase = deck.take("owed"), deck.take("overdue_customers")
    late = total = None
    if totals is not None:
        figures = totals.figures()
        late_in = totals.column("overdue", "late", "past", among=figures)
        total_in = totals.column("outstanding", "owed", "balance", "total", "receivable", among=[c for c in figures if c != late_in])
        row = totals.rows[0]
        late = number(row.get(late_in)) if late_in else None
        total = number(row.get(total_in)) if total_in else None
        if total is None and late is None:
            deck.skipped["owed"], totals = "Its columns do not say which amount is owed.", None
    ranked = deck.ranked(chase) if chase else None
    if ranked and ranked[0][0][1] <= 0:
        ranked = None
    if not ranked:
        chase = None
    if totals is None and chase is None:
        return None
    if totals and chase and totals.currency != chase.currency:
        deck.skipped["owed"], totals, late, total = "Its currency is not the one in the customer list.", None, None, None
    code = (totals or chase).currency  # type: ignore[union-attr]
    scale = Scale.of([v for v in (total, late, ranked[0][0][1] if ranked else None) if v is not None], code)
    if total is not None and total > 0:
        deck.kpis.append({"label": "Owed to you", **scale.tile(total), "icon": "money"})
    share = _percent(late, total) if late is not None and total is not None and late <= total else None
    if late is not None:
        item = {"label": "Past its due date", **scale.tile(late), "icon": "alert"}
        deck.kpis.append(item | ({"foot": f"{share}% of all that is owed"} if share else {}))
    kpis = []
    if total is not None:
        kpis.append({"label": "Owed in total", **scale.tile(total), "icon": "money"})
    if late is not None:
        kpis.append({"label": "Past its due date", **scale.tile(late), "icon": "alert"})
    if share:
        kpis.append({"label": "Past due, of all owed", "value": f"{share}%", "icon": "chart-pie"})
    blocks: list[dict[str, Any]] = [{"type": "kpis", "style": "card", "items": kpis}] if kpis else []
    if ranked and chase:
        rows = ranked[0]
        name, most, _ = rows[0]
        part = _percent(most, late) if late is not None and most <= late else None
        title = f"{name} owes {ranked[1].text(most)} past due"
        if part and kpis:
            title += f", {part}% of all late money"
            kpis.append({"label": "Largest late customer", "value": f"{part}%", "icon": "users", "foot": f"of all late money, {_say(name, 30)}"})
        elif len(rows) > 1 and most > rows[1][1]:
            title += ", more than any other customer"
        blocks.append({**_bars(rows, ranked[1], "Past due, by customer"), "weight": 1.2})
        count = chase.column("invoices", "count", "number", among=chase.figures())
        since = chase.column("due", "earliest", "oldest", among=chase.names()[1:])
        columns: list[dict[str, Any]] = [{"key": "who", "label": "Customer"}]
        if count:
            columns.append({"key": "count", "label": "Late invoices", "format": "num", "decimals": 0, "align": "right"})
        if since:
            columns.append({"key": "since", "label": "Oldest due date", "align": "right"})
        if len(columns) > 1:
            blocks.append(
                _side(
                    "Who to call first",
                    columns,
                    [
                        {
                            "who": who,
                            "count": int(number(r.get(count)) or 0) if count and number(r.get(count)) is not None else "",
                            "since": day_name(d) if since and (d := day(r.get(since))) else "",
                        }
                        for who, _, r in rows
                    ],
                    "phone",
                )
            )
        short = f"{name} owes the most past due"
    else:
        if late is None or total is None or late > total:
            title = f"Customers owe {scale.text(total if total is not None else late)}"  # type: ignore[arg-type]
        else:
            title = f"Customers owe {scale.text(total)}, and {scale.text(late)} of it is past due"
            parts: list[Row] = [("Past due", late, {}), ("Not due yet", total - late, {})]
            blocks.append({**_bars(parts, scale, "Money owed"), "highlight": [0]})
        short = title
    if late:
        short = f"{scale.text(late)} is past its due date"
    deck.claims.append({"icon": "money", "title": "Money owed", "text": f"{title}.", "short": short})
    return {
        "layout": "dashboard" if len(blocks) > 1 else "stack",
        "kicker": "Money owed",
        "title": title,
        "subtitle": "Unpaid invoices past their due date",
        "source": deck.source(totals, chase),
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.54},
    }


def _customers(deck: _Deck) -> dict[str, Any] | None:
    figure = deck.take("top_customers")
    ranked = deck.ranked(figure) if figure else None
    if figure is None or not ranked:
        return None
    rows, scale = ranked
    name, most, _ = rows[0]
    title = f"{name} is the largest customer, with {scale.text(most)} in 12 months"
    listed = sum((r[1] for r in rows), Decimal(0))
    kpis = []
    if len(rows) > 3 and rows[-1][1] >= 0 and listed > 0:
        top = sum((r[1] for r in rows[:3]), Decimal(0))
        kpis = [
            {"label": f"Bought by the {len(rows)} listed", **scale.tile(listed), "icon": "users"},
            {"label": "Bought by the top 3 of them", **scale.tile(top), "icon": "star"},
            {"label": "Top 3, of those listed", "value": f"{_percent(top, listed)}%", "icon": "chart-pie"},
        ]
    blocks: list[dict[str, Any]] = [{"type": "kpis", "style": "card", "items": kpis}] if kpis else []
    blocks.append({**_bars(rows, scale, figure.title), "weight": 1.4})
    quiet = deck.take("quiet_customers")
    if quiet is not None:
        names, amount = quiet.names(), quiet.money()
        seen = quiet.column("last", "date", "purchase", among=names[1:])
        size = quiet.scale()
        items = []
        for row in quiet.rows[:4] if names else []:
            said = []
            if seen and (when := day(row.get(seen))):
                said.append(f"last bought {day_name(when, short=True)}")
            if amount and (spent := number(row.get(amount))) is not None:
                said.append(f"{size.text(spent)} in all")
            items.append({"icon": "clock", "title": _say(row.get(names[0]), 38), "text": _capital(", ".join(said))})
        if items:
            blocks.append({"type": "bullets", "title": "Gone quiet: worth a call", "items": items, "cards": True})
        else:
            quiet = None
    deck.claims.append({"icon": "users", "title": "Customers", "text": f"{title}.", "short": title})
    return {
        "layout": "dashboard" if kpis else "auto",
        "kicker": "Customers",
        "title": title,
        "subtitle": "The largest customers by sales, and any that have stopped buying",
        "source": deck.source(figure, quiet),
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.62},
    }


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _pipeline(deck: _Deck) -> dict[str, Any] | None:
    figure = deck.take("pipeline")
    ranked = deck.ranked(figure) if figure else None
    if figure is None or not ranked or ranked[0][-1][1] < 0:
        return None
    rows, scale = ranked
    total = sum((r[1] for r in rows), Decimal(0))
    if total <= 0 or figure.row_count > len(rows):
        deck.skipped[figure.id] = "Its stages do not add up to one open total."
        return None
    count = figure.column("deals", "count", "number", "quotations", among=figure.figures())
    counts = [number(r[2].get(count)) for r in rows] if count else []
    kpis = [{"label": "Open deals, total value", **scale.tile(total), "icon": "money"}]
    title = f"{scale.text(total)} is open in deals"
    if counts and all(c is not None for c in counts):
        deals = int(sum(c for c in counts if c is not None))
        title = f"{scale.text(total)} is open in {deals} {'deal' if deals == 1 else 'deals'}"
        kpis.append({"label": "Open deals", "value": f"{deals:,}", "icon": "handshake"})
    if len(rows) > 1:
        title += f", most of all in '{rows[0][0]}'"
        kpis.append(
            {"label": f"In '{_say(rows[0][0], 24)}'", "value": f"{_percent(rows[0][1], total)}%", "icon": "chart-pie", "foot": "of the open value"}
        )
    deck.kpis.append({"label": "Open deals", **scale.tile(total), "icon": "handshake"})
    blocks: list[dict[str, Any]] = [
        {"type": "kpis", "style": "card", "items": kpis},
        {**_bars(rows, scale, figure.title), "weight": 1},
    ]
    closing = deck.take("deals_to_close")
    if closing is not None:
        when = next((c for c in closing.columns if words(c) & {"close", "date", "closing"} and any(day(r.get(c)) for r in closing.rows)), None)
        amount = closing.money()
        who = closing.names()
        size = closing.scale()
        if who and when and amount:
            buyer = closing.column("customer", "client", "account", "company", among=who) or who[0]
            lines = [
                {
                    "who": _say(r.get(buyer), 34),
                    "value": size.text(v) if (v := number(r.get(amount))) is not None else "",
                    "when": day_name(d) if (d := day(r.get(when))) else "",
                }
                for r in closing.rows
            ]
            blocks.append(
                _side(
                    "Nearest to closing",
                    [
                        {"key": "who", "label": _capital(buyer.replace("_", " "))},
                        {"key": "value", "label": "Value", "align": "right"},
                        {"key": "when", "label": "Expected", "align": "right"},
                    ],
                    lines,
                    "calendar",
                )
            )
        else:
            closing = None
    deck.claims.append({"icon": "handshake", "title": "Open deals", "text": f"{title}.", "short": title})
    return {
        "layout": "dashboard",
        "kicker": "Pipeline",
        "title": title,
        "subtitle": "Deals that are not won or lost yet",
        "source": deck.source(figure, closing),
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.5},
    }


def _below_level(figure: Figure) -> list[tuple[dict[str, Any], Decimal, Decimal]] | None:
    """Rows at or below the reorder level, most short first. None if stock and level are missing."""
    figures = figure.figures()
    level = figure.column("reorder", "minimum", "min", "level", among=figures)
    held = figure.column("hand", "stock", "quantity", "qty", "available", among=[c for c in figures if c != level])
    if not level or not held or not figure.names():
        return None
    rows = []
    for row in figure.rows:
        have, want = number(row.get(held)), number(row.get(level))
        if have is not None and want is not None and have <= want:
            rows.append((row, have, want))
    rows.sort(key=lambda r: r[1] - r[2])
    return rows


def _stock(deck: _Deck) -> dict[str, Any] | None:
    figure = deck.take("low_stock")
    if figure is None:
        return None
    raw = _below_level(figure)
    if raw is None:
        deck.skipped[figure.id] = "It does not hold a stock count and a reorder level."
        return None
    if not raw:
        deck.skipped[figure.id] = "No row is at or below its reorder level."
        return None
    names = figure.names()
    place = names[1] if len(names) > 1 else None
    rows = [
        (_say(row.get(names[0]), 38), _say(row.get(place), 24) if place else "", have, want)
        for row, have, want in raw
    ]
    more = "or more " if figure.row_count >= LIST_LIMIT else ""
    few = len(rows) == 1 and not more
    title = f"{len(rows)} {more}{'item is' if few else 'items are'} at or below the reorder level"
    name, _, have, want = rows[0]
    if want > have:
        title += f"; {name} is short by {want - have:,}"
    scale = Scale.of([w - h for _, _, h, w in rows], "")
    many = len({r[0] for r in rows}) < len(rows)
    label = [f"{clean(r[0], 20)}, {clean(r[1], 10)}" if many and r[1] else clean(r[0], 32) for r in rows]
    bars: list[Row] = [(label[i], w - h, {}) for i, (_, _, h, w) in enumerate(rows)]
    columns = [{"key": "item", "label": "Item"}]
    if place:
        columns.append({"key": "place", "label": _capital(place.replace("_", " "))})
    columns += [
        {"key": "have", "label": "In stock", "align": "right"},
        {"key": "want", "label": "Reorder at", "align": "right"},
    ]
    blocks: list[dict[str, Any]] = [
        _side(
            "Reorder now",
            columns,
            [{"item": a, "place": b, "have": f"{c:,}", "want": f"{d:,}"} for a, b, c, d in rows],
            "box",
        ),
    ]
    short = [b for b in bars if b[1] > 0]
    if short:
        blocks.insert(0, _bars(short, scale, "Short by (units)"))
    out = sum(1 for r in rows if r[2] <= 0)
    blocks.insert(
        0,
        {
            "type": "kpis",
            "style": "card",
            "items": [
                {"label": "Items to reorder", "value": f"{len(rows)}{'+' if more else ''}", "icon": "box"},
                {"label": "Of those listed, none left", "value": f"{out}", "icon": "alert"},
                {"label": "Of those listed, below the level", "value": f"{len(short)}", "icon": "gauge"},
            ],
        },
    )
    deck.claims.append({"icon": "box", "title": "Stock", "text": f"{title}.", "short": title})
    return {
        "layout": "dashboard",
        "kicker": "Stock",
        "title": title,
        "subtitle": "Stock on hand against the reorder level",
        "source": deck.source(figure),
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.5},
    }


# -- a service or software company -----------------------------------------


def _finished(deck: _Deck, tile_id: str) -> tuple[Figure, list[tuple[str, Decimal]], Scale] | None:
    """A series without the week or month that is still running."""
    figure = deck.take(tile_id)
    if figure is None:
        return None
    try:
        points, _ = series(figure)
    except OutputError as exc:
        deck.skipped[figure.id] = str(exc)
        return None
    while points and unfinished(points[-1][0], figure.as_of, deck.today):
        deck.notes.append(f"{_capital(month_name(points[-1][0]))} is not finished, so it is not in '{figure.title}'.")
        points.pop()
    if not points:
        deck.skipped[figure.id] = f"It needs one finished {figure.every}."
        return None
    return figure, points, Scale.of([v for _, v in points], figure.main()[1])


def _columns(points: list[tuple[str, Decimal]], scale: Scale, title: str) -> dict[str, Any]:
    shown = points[-12:]
    return {
        "type": "chart",
        "chart": "column",
        "title": title + (f" ({scale.unit})" if scale.unit else ""),
        "categories": [day_name(date.fromisoformat(m), short=True)[:-5] if len(m) == 10 else m for m, _ in shown],
        "values": [scale.plot(v) for _, v in shown],
        "decimals": scale.places,
        "highlight": [len(shown) - 1],
        "weight": 1.6,
    }


def _slide(kicker: str, title: str, subtitle: str, source: str, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "layout": "dashboard" if len(blocks) > 1 else "stack",
        "kicker": kicker,
        "title": title,
        "subtitle": subtitle,
        "source": source,
        "blocks": blocks,
        "variant": {"dash_side": True, "dash_ratio": 0.58},
    }


def _work(deck: _Deck) -> dict[str, Any] | None:
    got = _finished(deck, "work_by_week")
    if got is None:
        return None
    figure, points, scale = got
    (last, value), held = points[-1], dict(points)
    before = held.get(step(last, -1))
    n = f"{value:,.0f} {'piece' if value == 1 else 'pieces'} of work"
    short = f"{n} finished in {month_name(last)}"
    title, kpi = short, {"label": _capital(month_name(last)).replace("The week", "Week"), "value": f"{value:,.0f}", "icon": "checklist"}
    if before is not None:
        way = "the same as" if value == before else "up from" if value > before else "down from"
        title += f", {way} the week before" if value == before else f", {way} {before:,.0f}"
        kpi["foot"] = f"{before:,.0f} the week before"
    kpis: list[dict[str, Any]] = [kpi]
    month_of = [held.get(step(last, -i)) for i in range(4)]
    if all(v is not None for v in month_of):
        kpis.append({"label": "Last 4 weeks", "value": f"{sum(v for v in month_of if v is not None):,.0f}", "icon": "calendar"})
    opened = deck.take("open_work")
    if opened is not None:
        # The question fixes the order: how many, average age, oldest age.
        found = [number(opened.rows[0].get(c)) for c in opened.figures()]
        if not found or found[0] is None:
            deck.skipped[opened.id], opened = "It does not hold a count of open work.", None
        else:
            item = {"label": "Open now", "value": f"{found[0]:,.0f}", "icon": "box"}
            if len(found) > 2 and found[2] is not None and found[0] > 0:
                item["foot"] = f"the oldest is {found[2]:,.0f} days old"
            kpis.append(item)
            deck.kpis.append(dict(item, label="Open work"))
    deck.kpis.append(dict(kpi, label="Finished in the week"))
    blocks: list[dict[str, Any]] = [{"type": "kpis", "style": "card", "items": kpis}, _columns(points, scale, "Finished by week, week starting")]
    people = deck.take("work_by_person")
    ranked = deck.ranked(people) if people else None
    if people and ranked and len(ranked[0]) > 1:
        blocks.append(_bars(ranked[0][:6], ranked[1], people.title))
    else:
        people = None
    deck.claims.append({"icon": "checklist", "title": "Work", "text": f"{title}.", "short": short})
    return _slide("Work", title, "Finished weeks only", deck.source(figure, opened, people), blocks)


def _failing(checks: Figure) -> list[str]:
    failed, names = checks.column("failed", "failing", among=checks.figures()), checks.names()
    state = checks.column("state", "status", "result", among=names[1:])
    return [
        str(r.get(names[0]))
        for r in checks.rows
        if (failed and (number(r.get(failed)) or 0) > 0) or (state and words(str(r.get(state))) & {"failing", "failed", "failure"})
    ] if names else []


def _reviews(deck: _Deck) -> dict[str, Any] | None:
    stuck, checks = deck.take("stuck_reviews"), deck.take("checks_now")
    ranked = deck.ranked(stuck) if stuck else None
    kpis, said, blocks = [], [], []
    if stuck and ranked:
        rows, scale = ranked
        more = " or more" if stuck.row_count >= LIST_LIMIT else ""
        n, oldest = len(stuck.rows), rows[0][1]
        one = n == 1 and not more
        said.append(f"{n}{more} {'review has' if one else 'reviews have'} waited more than 7 days")
        kpis = [
            {"label": "Stuck reviews", "value": f"{n}{'+' if more else ''}", "icon": "clock"},
            {"label": "Longest wait", "value": f"{oldest:,.0f}", "unit": "days", "icon": "alert"},
        ]
        deck.kpis.append(dict(kpis[0], foot=f"the longest for {oldest:,.0f} days"))
        blocks.append({**_bars(rows, scale, "Days open"), "weight": 1.2})
    else:
        stuck = None
    if checks and checks.names():
        failing, names = _failing(checks), checks.names()
        total = len(checks.rows)
        if failing:
            said.append(f"checks fail in {len(failing)} of {total} {'repository' if total == 1 else 'repositories'}")
        else:
            said.append("no checks fail now")
        kpis.append({"label": "Repositories with failing checks", "value": f"{len(failing)}", "icon": "gauge", "foot": f"of {total}"})
        state = checks.column("state", "status", "result", among=names[1:])
        counts = [c for c in checks.figures() if words(c) & {"passed", "failed"}][:2]
        columns: list[dict[str, Any]] = [{"key": "who", "label": "Repository"}]
        columns += [{"key": "state", "label": "Checks"}] if state else []
        columns += [{"key": c, "label": _capital(c.replace("_", " ")), "align": "right"} for c in counts]
        if len(columns) > 1:
            lines = [
                {"who": _say(r.get(names[0]), 38), "state": _say(r.get(state), 20) if state else "", **{c: f"{v:,.0f}" if (v := number(r.get(c))) is not None else "" for c in counts}}
                for r in checks.rows
            ]
            blocks.append(_side("Checks on the main branch", columns, lines, "gauge"))
    else:
        checks = None
    if not said or not blocks:
        return None
    title = _capital(", and ".join(said))
    deck.claims.append({"icon": "clock", "title": "Reviews and checks", "text": f"{title}.", "short": title})
    blocks.insert(0, {"type": "kpis", "style": "card", "items": kpis})
    return _slide("Reviews and checks", title, "Drafts are not counted as waiting", deck.source(stuck, checks), blocks)


def _leads(deck: _Deck) -> dict[str, Any] | None:
    figure = deck.take("leads_by_stage")
    ranked = deck.ranked(figure) if figure else None
    if figure is None or not ranked:
        return None
    rows, scale = ranked
    if figure.row_count > len(rows) or rows[-1][1] < 0:
        deck.skipped[figure.id] = "Its stages do not add up to one count of open leads."
        return None
    total = sum((r[1] for r in rows), Decimal(0))
    title = f"{total:,.0f} {'lead is' if total == 1 else 'leads are'} open"
    if len(rows) > 1 and rows[0][1] > rows[1][1]:
        title += f", the most in '{rows[0][0]}'"
    kpis: list[dict[str, Any]] = [{"label": "Open leads", "value": f"{total:,.0f}", "icon": "handshake"}]
    worth = figure.money()
    if worth and not figure.mixed:
        values = [number(r.get(worth)) for r in figure.rows]
        if all(v is not None for v in values):
            whole = sum((v for v in values if v is not None), Decimal(0))
            kpis.append({"label": "Their total value", **Scale.of([whole], figure.currency).tile(whole), "icon": "money"})
    blocks: list[dict[str, Any]] = [_bars(rows, scale, "Open leads by stage")]
    idle = deck.take("leads_no_next_step")
    if idle and idle.names():
        names = idle.names()
        more = "+" if idle.row_count >= LIST_LIMIT else ""
        kpis.append({"label": "With no next step", "value": f"{len(idle.rows)}{more}", "icon": "alert"})
        title += f"; {len(idle.rows)}{' or more' if more else ''} {'has' if len(idle.rows) == 1 and not more else 'have'} no next step"
        stage = idle.column("stage", "status", among=names[1:])
        seen = next((c for c in idle.columns[1:] if any(day(r.get(c)) for r in idle.rows)), None)
        columns: list[dict[str, Any]] = [{"key": "who", "label": "Lead"}]
        columns += [{"key": "stage", "label": "Stage"}] if stage else []
        columns += [{"key": "seen", "label": "Last contact", "align": "right"}] if seen else []
        if len(columns) > 1:
            lines = [
                {"who": _say(r.get(names[0]), 38), "stage": _say(r.get(stage), 20) if stage else "", "seen": day_name(d, short=True) if seen and (d := day(r.get(seen))) else ""}
                for r in idle.rows
            ]
            blocks.append(_side("No next step", columns, lines, "phone"))
    else:
        idle = None
    deck.kpis.append(dict(kpis[0]))
    deck.claims.append({"icon": "handshake", "title": "Leads", "text": f"{title}.", "short": title})
    blocks.insert(0, {"type": "kpis", "style": "card", "items": kpis})
    return _slide("Leads", title, "Leads that are not won or lost yet", deck.source(figure, idle), blocks)


def _cash(deck: _Deck) -> dict[str, Any] | None:
    earned, spent = _finished(deck, "money_in_by_month"), _finished(deck, "spending_by_month")
    shown = [g for g in (earned, spent) if g]
    if not shown:
        return None
    said, kpis, short = [], [], ""
    for got, verb, label, icon in ((earned, "came in", "Money in", "money"), (spent, "went out", "Spending", "chart-bar")):
        if got:
            (at, value), scale = got[1][-1], got[2]
            said.append((at, f"{scale.text(value)} {verb}"))
            kpis.append({"label": f"{label}, {month_name(at)}", **scale.tile(value), "icon": icon})
    if len(said) == 2 and said[0][0] == said[1][0]:
        title = f"{said[0][1]} and {said[1][1]} in {month_name(said[0][0])}"
        if earned and spent and earned[2].currency == spent[2].currency:
            left = earned[1][-1][1] - spent[1][-1][1]
            short = "as much came in as went out" if not left else f"more money {'came in than went out' if left > 0 else 'went out than came in'}"
            short += f" in {month_name(said[0][0])}"
            kpis.append({"label": "In, less spending", **Scale.of([left], earned[2].currency).tile(left), "icon": "chart-pie"})
    else:
        title = ", and ".join(f"{text} in {month_name(at)}" for at, text in said)
    short = short or title
    deck.kpis += kpis[:2]
    blocks: list[dict[str, Any]] = [{"type": "kpis", "style": "card", "items": kpis}]
    blocks.append(_columns(shown[0][1], shown[0][2], shown[0][0].title))
    whom = deck.take("spending_by_supplier")
    ranked = deck.ranked(whom) if whom else None
    if whom and ranked and len(ranked[0]) > 1:
        blocks.append(_bars(ranked[0][:6], ranked[1], whom.title))
    else:
        whom = None
    deck.claims.append({"icon": "money", "title": "Money", "text": f"{title}.", "short": short})
    return _slide("Money", title, "Finished months only", deck.source(*(g[0] for g in shown), whom), blocks)


SERVICE = (_work, _reviews, _leads, _cash)


def _message(deck: _Deck, steps: int) -> dict[str, Any]:
    by = {c["title"]: c["short"] for c in deck.claims}
    first = [by[k] for k in ("Sales", "Money owed", "Work", "Money") if k in by] or [deck.claims[0]["short"]]
    title = _capital(" and ".join(first))
    blocks: list[dict[str, Any]] = []
    if deck.kpis:
        blocks.append({"type": "kpis", "style": "card", "items": deck.kpis[:4]})
    cards = [{"icon": c["icon"], "title": c["title"], "text": c["text"]} for c in deck.claims]
    if steps and len(cards) in {1, 2, 5}:  # fills the row
        text = f"{steps} {'step is' if steps == 1 else 'steps are'} waiting for a name. See the slide 'What to do next'."
        cards.append({"icon": "checklist", "title": "What to do next", "text": text})
    if len(cards) < 4:
        blocks.append({"type": "bullets", "items": cards, "cards": True})
    else:
        blocks.append({"type": "cards", "items": cards, "cols": 2 if len(cards) == 4 else 3})
    used = [deck.figures[i] for i in deck.figures if i in deck.used]
    return {
        "layout": "stack",
        "kicker": "The main message",
        "title": title,
        "subtitle": "Each point has its own slide with the detail",
        "source": f"company data, the slides that follow; {deck.dated(*used)}.",
        "blocks": blocks,
    }


# -- what to do next -------------------------------------------------------


def _backed(text: str, figure: Figure) -> bool:
    """Whether every number in ``text`` is in the figure's rows as they are now."""
    pool: list[Decimal] = []
    for row in figure.rows:
        for value in row.values():
            whole = number(value)
            pool += [whole] if whole is not None else [_plain(m) for m in _IN_TEXT.findall(str(value or ""))]
            pool += [Decimal(p) for p in re.findall(r"\d+", str(value or "")) if len(p) < 16]
    for said in _IN_TEXT.findall(text):
        value = _plain(said)
        if not any(abs(value) == abs(p) or abs(value) == abs(round(p)) for p in pool):
            return False
    return True


def _dates(text: str) -> str:
    return re.sub(r"\b\d{4}-\d\d-\d\d\b", lambda m: day_name(d) if (d := day(m[0])) else m[0], text)


def _plain(text: str) -> Decimal:
    return Decimal(text.replace(",", "").rstrip("."))


def _next(deck: _Deck, insights: Any) -> dict[str, Any] | None:
    """The kept advice, or fixed rules over the figures when there is none that still holds."""
    said = insights if isinstance(insights, Mapping) else {}
    items = []
    old = 0
    for point in said.get("points") or []:
        if not isinstance(point, Mapping):
            continue
        figure = deck.figures.get(str(point.get("tile") or ""))
        head, why, do = (_say(point.get(k), 240) for k in ("headline", "because", "do_next"))
        if figure is None or not figure.ok or not do:
            continue
        if not _backed(f"{head} {why}", figure):
            old += 1
            continue
        items.append({"title": _dates(do), "text": _dates(why or head)})
    if old:
        deck.notes.append(
            f"{old} {'piece' if old == 1 else 'pieces'} of advice left out: the figures changed since. Make new advice on the business page."
        )
    made = said.get("made_at")
    if items:
        when = ""
        if isinstance(made, int | float) and not isinstance(made, bool) and made > 0:
            when = f" on {day_name(datetime.fromtimestamp(made, timezone.utc).date())}"
        subtitle = f"Suggested by the AI adviser{when} and checked against these figures. You decide."
    else:
        items, subtitle = _by_rule(deck), "Set by fixed rules from the figures in this deck. You decide."
    items = list({i["title"]: i for i in reversed(items)}.values())[::-1][:MAX_STEPS]
    if not items:
        return None
    n = len(items)
    title = "Decide who takes this step this week" if n == 1 else f"Decide who takes each of these {n} steps this week"
    return {"layout": "closing", "kicker": "What to do next", "title": title, "subtitle": subtitle, "items": items}


def _by_rule(deck: _Deck) -> list[dict[str, str]]:
    out = []
    owed = deck.figures.get("overdue_customers")
    if owed and "overdue_customers" in deck.used and (ranked := deck.ranked(owed)):
        for name, amount, _ in ranked[0][:2]:
            out.append({"title": f"Ask {name} for payment", "text": f"{ranked[1].text(amount)} is past its due date."})
    stock = deck.figures.get("low_stock")
    if stock and "low_stock" in deck.used and (low := _below_level(stock)):
        out.append({"title": f"Reorder {_say(low[0][0].get(stock.names()[0]), 60)}", "text": "It is at or below its reorder level."})
    quiet = deck.figures.get("quiet_customers")
    if quiet and "quiet_customers" in deck.used and quiet.names():
        out.append({"title": f"Call {_say(quiet.rows[0].get(quiet.names()[0]), 60)}", "text": "They have not bought in the last 90 days."})
    for tile_id, do, why in (
        ("stuck_reviews", "Finish the review of", "It has been open the longest, for more than 7 days."),
        ("leads_no_next_step", "Agree the next step with", "This lead has none written down."),
    ):
        listed = deck.figures.get(tile_id)
        if listed and tile_id in deck.used and listed.names():
            out.append({"title": f"{do} {_say(listed.rows[0].get(listed.names()[0]), 60)}", "text": why})
    checks = deck.figures.get("checks_now")
    if checks and "checks_now" in deck.used and (failing := _failing(checks)):
        out.append({"title": f"Repair the checks of {_say(failing[0], 60)}", "text": "Its automatic checks fail now."})
    return out


def _asked(question: str) -> str:
    """The question itself, without the notes to the query writer that follow it."""
    return _say(question.split("?")[0] + "?" if "?" in question else question, 170)


def _sources(deck: _Deck) -> dict[str, Any]:
    rows, missing = [], []
    for figure in deck.figures.values():
        if figure.id in deck.used:
            dated = day_name(figure.as_of) if figure.as_of else f"Read {day_name(deck.today)}"
            rows.append({"what": figure.title, "asked": _asked(figure.question) or "Not given", "state": dated})
        else:
            why = deck.skipped.get(figure.id) or ("Ready, not needed here." if figure.ok else why_missing(figure))
            missing.append({"what": figure.title, "asked": _asked(figure.question), "state": f"Not in this deck. {_say(why, 110)}"})
    title = f"{len(rows)} {'figure comes' if len(rows) == 1 else 'figures come'} from the company's own data"
    title += f"; {len(missing)} {'is' if len(missing) == 1 else 'are'} not in this deck" if missing else ""
    said = {str(w) for t in deck.view_tiles if t.get("id") in deck.used for w in t.get("left_out") or []}
    deck.notes += sorted(said)  # rows a join dropped: DMS counts them, the reader must see them
    note = " ".join(deck.notes)
    counts = {"low_stock", "late_suppliers"}  # units and days, never money
    if any(not f.currency and f.money() for f in deck.figures.values() if f.id in deck.used - counts):
        note = (note + " Amounts with no currency sign: the data does not name the currency.").strip()
    blocks: list[dict[str, Any]] = [
        {
            "type": "table",
            "columns": [
                {"key": "what", "label": "Figure", "width": 0.2},
                {"key": "asked", "label": "Question asked of the data", "width": 0.45},
                {"key": "state", "label": "Date of the data, or why it is missing", "width": 0.35},
            ],
            "rows": rows + missing,
        }
    ]
    if note:
        blocks.append({"type": "callout", "label": "Note", "text": note, "tone": "soft"})
    return {
        "layout": "table",
        "kicker": "Where the figures come from",
        "title": title,
        "source": f"company data; {deck.dated(*[deck.figures[r] for r in deck.used])}.",
        "blocks": blocks,
        "visual_exempt": "a list of sources",
    }


def build(
    view: Mapping[str, Any],
    *,
    title: str = "",
    theme: str | None = None,
    brand: Mapping[str, Any] | None = None,
    today: date | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(spec for the deck engine, what to tell the person)."""
    today = today or company_day.today()
    deck = _Deck(view, today)
    body = [s for s in (_sales(deck), _owed(deck), _customers(deck), _pipeline(deck), _stock(deck), *(s(deck) for s in SERVICE)) if s]
    if not body:
        reasons = [f"{f.title}: {deck.skipped.get(f.id) or why_missing(f)}" for f in deck.figures.values()]
        raise OutputError("There are no figures to put in a deck yet.", reasons=reasons)
    style, changed = brand_style(brand or {})
    company = style.get("name", "")
    name = _say(title, 90) or "How the business is doing"
    used = [deck.figures[i] for i in deck.figures if i in deck.used]
    dated = deck.dated(*used)
    topics = ", ".join(s["kicker"].lower() for s in body)
    meta = [{"value": day_name(today), "label": "Made on"}, {"value": _capital(dated), "label": "Figures"}]
    if company:
        meta.insert(0, {"value": _say(company, 40), "label": "Company"})
    cover = {
        "layout": "cover",
        "kicker": "Business review",
        "title": name,
        "subtitle": f"From the company's own data: {topics}.",
        "meta": meta,
    }
    todo = _next(deck, view.get("insights"))
    if len(body) == 1:  # one finding is itself the main message; a second slide would only repeat it
        body[0]["kicker"] = "The main message"
        first = []
    else:
        first = [_message(deck, len(todo["items"]) if todo else 0)]
    slides = [cover, *first, *body, *([todo] if todo else [])]
    slides.append(_sources(deck))
    spec = {
        "kind": "deck",
        "meta": {"title": name, "org": company, "date": day_name(today), "lang": "en"},
        "style": {"pack": theme or PACK, "seed": 3, **({"brand": style} if style else {})},
        "slides": slides,
    }
    left = [
        {"figure": f.title, "why": deck.skipped.get(f.id) or why_missing(f)}
        for f in deck.figures.values()
        if f.id not in deck.used and (f.id in deck.skipped or not f.ok)
    ]
    return spec, {
        "slides": [{"title": s["title"]} for s in slides],
        "left_out": left,
        "changed": changed,
        "notes": deck.notes,
        "figures": sorted(deck.used),
    }
