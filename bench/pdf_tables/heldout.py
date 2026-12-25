"""Layouts the reader was not tuned on. Written after the reader was finished and scored once.

If a miss here is ever studied to change the reader, this stops being a held-out set: move it
to a ``round`` and write a new one. The same author made every set, so the score says how the
reader does on other layouts, not on papers from real companies.
Every company, person and figure is invented.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date

from bench.pdf_tables.kit import Dice, Doc, Paper, chrome, html_table, office, rm, truth
from bench.pdf_tables.tuned import docx, para, word_table

R = ".r{text-align:right!important}"


def delivery_order(dice: Dice) -> Doc:
    """No money in it, only quantities and serial numbers."""
    cols = ["#", "Product", "Serial No.", "Ordered", "Delivered", "Remarks"]
    rows = []
    for k in range(8):
        want = dice.randrange(1, 40)
        got = want - (k % 3 == 2)
        rows.append([str(k + 1), ["Office chair, black", "Monitor 24 inch", "Label printer with stand, spare roll and power cable"][k % 3], f"SN{dice.randrange(10**7, 10**8)}", str(want), str(got), "1 back order" if got < want else ""])
    body = "<table style='width:100%'><tr><td><b>Ilusi Supplies</b><br>8 Jalan Contoh</td><td class=r><b>DELIVERY ORDER</b><br>DO-7781<br>3 Sept 2026</td></tr></table><hr>"
    body += html_table(cols, rows, set(), cls="d") + "<br><br><p>Received in good order: ____________________ &nbsp; Date: __________</p>"
    return Doc(chrome(body, R + ".d{width:100%;border-collapse:collapse;border:2px solid #000}.d th{background:#ccc;border-right:1px solid #000}.d td{border-right:1px solid #000;padding:5px;text-align:center}.d td:nth-child(2){text-align:left;width:30%}"), [truth(cols, rows)])


def cash_book(dice: Dice) -> Doc:
    """The date is printed only on the first entry of a day."""
    cols = ["Date", "Voucher", "Particulars", "Received", "Paid", "Balance"]
    p, rows, balance, y = Paper(), [], 300000, 90.0
    p.put(40, 45, "Persatuan Penduduk Khayal", "Helvetica-Bold", 12)
    p.put(40, 60, "Cash Book for October 2026", size=9)
    at = [(40, "l"), (110, "l"), (165, "l"), (400, "r"), (475, "r"), (555, "r")]
    p.line(40, 78, 555, 78)
    for (x, al), c in zip(at, cols, strict=True):
        p.put(x, y, c, "Helvetica-Bold", 9, al)
    p.line(40, 95, 555, 95)
    day, y = 1, 109.0
    for k in range(34):
        new = k == 0 or dice.random() < 0.6
        day += new and k > 0
        cents, got = dice.randrange(500, 60000), k % 3 == 0
        balance += cents if got else -cents
        row = [f"{day} Oct 2026" if new else "", f"V{300 + k}", ["Members fees", "Grass cutting", "Lamp for guard house"][k % 3], rm(cents) if got else "", "" if got else rm(cents), rm(balance)]
        for (x, al), t in zip(at, row, strict=True):
            p.put(x, y, t, size=9, align=al)
        rows.append(row)
        y += 15
    return Doc(p.done(), [truth(cols, rows)])


def tenancy_schedule(dice: Dice) -> Doc:
    cols = ["Unit", "Tenant", "Area (sq ft)", "Start", "End", "Monthly Rent (RM)", "Deposit Held (RM)"]
    rows = []
    for k in range(12):
        rent, on = dice.randrange(90000, 900000), dice.day(date(2025, 1, 1), 300)
        rows.append([f"{'AB'[k % 2]}-{k // 2 + 1:02}-{dice.randrange(1, 9)}", ["Contoh Dental Surgery", "Vacant", "Rekaan Tuition Centre", "Khayal Mini Market"][k % 4], f"{dice.randrange(400, 3000):,}", on.strftime("%d %b %y"), on.replace(year=on.year + 2).strftime("%d %b %y"), rm(rent), rm(rent * 2)])
    total = [sum(round(float(r[c].replace(",", "")) * 100) for r in rows) for c in (5, 6)]
    end = ["", "Total", "", "", "", rm(total[0]), rm(total[1])]
    made = docx([para("Schedule of Tenancies", bold=True), para("Wisma Khayal, as at 1 November 2026"), word_table([cols, *rows, end], [1000, 1900, 1000, 1200, 1200, 1500, 1500], {2, 5, 6})])
    return Doc(office("tenancy.docx", made), [truth(cols, rows)])


def booking_list(dice: Dice) -> Doc:
    """Every column is words. Shaded heading, no lines."""
    cols = ["Guest", "Room Type", "Booked Through", "Status"]
    rows = [[["Aina Contoh", "Bakar Rekaan", "Chong Khayal", "Devi Ilusi"][k % 4], ["Deluxe twin", "Family", "Single"][k % 3], ["Phone", "Walk in", "Travel agent"][dice.randrange(3)], ["Confirmed", "Waiting list"][dice.randrange(2)]] for k in range(14)]
    return Doc(chrome("<h2>Bookings</h2>" + html_table(cols, rows), "table{border-collapse:collapse;width:100%}th{background:#457;color:#fff;text-align:left}td,th{padding:6px 10px}tr:nth-child(even) td{background:#f3f3f3}"), [truth(cols, rows)])


def credit_note(dice: Dice) -> Doc:
    cols = ["Original Invoice", "Reason", "Qty Returned", "Unit Credit", "Credit Amount"]
    rows, total = [], 0
    for k in range(4):
        qty, unit = dice.randrange(1, 12), dice.randrange(500, 30000)
        total += qty * unit
        rows.append([f"KM-{dice.randrange(1000, 9999)}", ["Damaged in transit; replacement not wanted by the customer", "Wrong size", "Overcharged"][k % 3], str(qty), rm(unit), f"({rm(qty * unit)})"])
    body = "<h1 style='color:#a00'>CREDIT NOTE</h1><p>No: CN-0220 | Issued: 12/10/2026</p><p>Khayal Mart Sdn Bhd</p>"
    body += html_table(cols, rows, {2, 3, 4}, [("Total credit", f"({rm(total)})")])
    return Doc(chrome(body, R + "table{width:100%;border-collapse:separate;border-spacing:0 6px}th{font-weight:normal;color:#666;text-align:left;border-bottom:1px solid #ccc}td{padding:4px;vertical-align:middle}td:nth-child(2){width:34%}"), [truth(cols, rows)])


def month_matrix(dice: Dice) -> Doc:
    from openpyxl import Workbook
    from openpyxl.styles import Border, Font, Side

    cols, book, rows = ["Product Line", *"Jan Feb Mar Apr May Jun".split(), "Half Year"], Workbook(), []
    sheet, thin = book.active, Side(style="hair")
    sheet["A1"] = "Contoh Bakery: sales by product line, RM"
    names = ["Bread", "Cakes and pastries", "Drinks", "Catering", "Gift boxes", "Wholesale to cafes"]
    made = [[n, *(v := [dice.randrange(80000, 4000000) for _ in range(6)]), sum(v)] for n in names]
    made_all = [cols, *made, ["All lines", *[sum(r[c] for r in made) for c in range(1, 8)]]]
    for r, row in enumerate(made_all, 3):
        for c, v in enumerate(row, 1):
            cell = sheet.cell(r, c, v / 100 if isinstance(v, int) else v)
            cell.number_format, cell.font, cell.border = "#,##0", Font(bold=r in (3, 10)), Border(thin, thin, thin, thin)
    rows = [[r[0], *[f"{round(v / 100):,}" for v in r[1:]]] for r in made]
    sheet.column_dimensions["A"].width = 22
    out = io.BytesIO()
    book.save(out)
    return Doc(office("matrix.xlsx", out.getvalue()), [truth(cols, rows)])


def price_and_terms(dice: Dice) -> Doc:
    """A real table between two blocks of small print set in columns."""
    cols = ["Plan", "Users", "Storage", "Monthly (RM)", "Yearly (RM)"]
    rows = [[n, u, s, rm(m := dice.randrange(3000, 90000)), rm(m * 10)] for n, u, s in [("Starter", "1", "10 GB"), ("Team", "5", "100 GB"), ("Business", "25", "1 TB"), ("Group", "100", "5 TB")]]
    text = "All prices are made up for this test and may change without notice. Support is given on working days from 9 am to 6 pm. "
    block = f"<div style='columns:3;font-size:8pt;margin:14px 0'>{text * 7}</div>"
    return Doc(chrome(f"<h1>Pretend Cloud</h1>{block}{html_table(cols, rows, {1, 2, 3, 4})}{block}", R + "table{width:90%;margin:auto;border-collapse:collapse}th{border-bottom:3px double #000;padding:6px}td{border-bottom:1px solid #ddd;padding:6px}"), [truth(cols, rows)])


LAYOUTS: dict[str, Callable[[Dice], Doc]] = {
    f.__name__: f for f in (delivery_order, cash_book, tenancy_schedule, booking_list, credit_note, month_matrix, price_and_terms)
}
