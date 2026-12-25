"""Once a held-out set: written after round 1 was fixed and scored once (precision 0.8873, recall 0.7847).

Its misses were then studied and fixed, so from then on it is a tuned set too.
Every company, person and figure is invented.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date

from bench.pdf_tables.kit import Dice, Doc, Paper, chrome, html_table, office, rm, truth
from bench.pdf_tables.tuned import docx, para, word_table

R = ".r{text-align:right!important}"


def utility_bill(dice: Dice) -> Doc:
    cols = ["Meter No", "Previous Reading", "Current Reading", "Usage (kWh)", "Rate (RM)", "Charge (RM)"]
    rows, total = [], 0
    for k in range(3):
        a, use, rate = dice.randrange(1000, 9000), dice.randrange(100, 900), dice.randrange(20, 60)
        total += use * rate
        rows.append([f"M{k}-{dice.randrange(1000, 9999)}", str(a), str(a + use), str(use), rm(rate), rm(use * rate)])
    body = "<div style='background:#063;color:#fff;padding:8px;font-size:20px'>Tenaga Khayal Berhad</div><table class=k><tr><td>Account No</td><td>2200 1188 01</td><td>Bill Date</td><td>18.06.2026</td></tr><tr><td>Tariff</td><td>B - Commercial</td><td>Pay Before</td><td>18.07.2026</td></tr></table><h3>Your usage</h3>"
    body += html_table(cols, rows, {1, 2, 3, 4, 5}, [("Current charge", rm(total)), ("Rounding", "0.00"), ("Total amount due", rm(total))], "u")
    css = R + ".k td{padding:3px 20px 3px 0}.u{border-collapse:collapse;width:100%;font-size:9pt}.u th{background:#eee;padding:6px}.u td{border-bottom:1px dotted #888;padding:6px}"
    return Doc(chrome(body, css), [truth(cols, rows)])


def two_invoices(dice: Dice) -> Doc:
    cols = ["Qty", "Part", "Particulars", "Each", "Extended"]
    p, tables = Paper(), []
    for inv in range(2):
        p.put(555, 50, f"INVOICE  RK{7001 + inv}", "Times-Bold", 14, "r")
        p.put(40, 50, "Rekaan Motors", "Times-Bold", 14)
        for x, name, al in [(65, "Qty", "r"), (80, "Part", "l"), (150, "Particulars", "l"), (480, "Each", "r"), (555, "Extended", "r")]:
            p.put(x, 120, name, "Times-Italic", 10, al)
        p.line(40, 124, 555, 124, 1.5)
        y, total, rows = 140.0, 0, []
        for k in range(5 + inv):
            qty, each = dice.randrange(1, 9), dice.randrange(900, 90000)
            text = [["Service, minor"], ["Tyre 185/60 R15,", "with balancing and valve"], ["Battery NS60"], ["Engine oil 5W-30, 4 litre"]][k % 4]
            for x, t, al in [(65, str(qty), "r"), (80, f"RM-{k}{inv}7", "l"), (480, rm(each), "r"), (555, rm(qty * each), "r")]:
                p.put(x, y, t, "Times-Roman", 10, al)
            for n, t in enumerate(text):
                p.put(150, y + 11 * n, t, "Times-Roman", 10)
            y += 11 * len(text) + 7
            total += qty * each
            rows.append([str(qty), f"RM-{k}{inv}7", " ".join(text), rm(each), rm(qty * each)])
        p.put(480, y + 10, "Total", "Times-Bold", 10, "r")
        p.put(555, y + 10, rm(total), "Times-Bold", 10, "r")
        p.turn()
        tables.append(truth(cols, rows))
    return Doc(p.done(), tables)


def grouped_heads(dice: Dice) -> Doc:
    cols = ["Region", "Branch", "Sales 2025", "Sales 2026", "Growth %"]
    rows, body = [], ""
    for region, names in [("North", ["Contoh Jaya", "Pekan Ilusi"]), ("South", ["Bandar Rekaan", "Taman Khayal", "Kampung Contoh"])]:
        for k, name in enumerate(names):
            a, b = dice.randrange(100000, 900000), dice.randrange(100000, 900000)
            row = [region, name, f"{a:,}", f"{b:,}", f"{(b - a) / a * 100:.1f}"]
            rows.append(row)
            first = f"<td rowspan={len(names)}>{region}</td>" if not k else ""
            body += f"<tr>{first}<td>{name}</td>" + "".join(f"<td class=r>{c}</td>" for c in row[2:]) + "</tr>"
    head = "<tr><th rowspan=2>Region</th><th rowspan=2>Branch</th><th colspan=2>Sales</th><th rowspan=2>Growth %</th></tr><tr><th>2025</th><th>2026</th></tr>"
    return Doc(chrome(f"<h2>Branch review</h2><table>{head}{body}</table>", R + "table{border-collapse:collapse}td,th{border:1px solid;padding:5px 12px}"), [truth(cols, rows)])


def dotted_menu(dice: Dice) -> Doc:
    """No heading and no columns to name: this must stay as text."""
    p = Paper()
    p.put(297, 60, "Kopitiam Ilusi - Menu", "Times-Bold", 16, "c")
    for k, name in enumerate(["Kopi O", "Teh Tarik", "Nasi Lemak Biasa", "Mee Goreng", "Roti Bakar", "Telur Separuh Masak"]):
        price = rm(dice.randrange(180, 1200))
        p.put(100, 100 + 20 * k, f"{name} {'.' * (60 - len(name))}", "Times-Roman", 11)
        p.put(490, 100 + 20 * k, price, "Times-Roman", 11, "r")
    return Doc(p.done(), [])


def order_no_borders(dice: Dice) -> Doc:
    cols = ["Line", "Material", "Description", "Delivery", "Order Qty", "Net Price", "Net Value"]
    rows = []
    for k in range(9):
        qty, price = dice.randrange(5, 500), dice.randrange(100, 20000)
        rows.append([str(10 * (k + 1)), f"100{dice.randrange(1000, 9999)}", ["Steel bracket, galvanised, left hand", "Bolt M10", "Rubber seal for pump housing type B", "Washer"][k % 4],
                     dice.day(date(2026, 8, 1), 60).strftime("%d.%m.%Y") if k % 3 else "", f"{qty} EA", rm(price), rm(qty * price)])
    total = sum(round(float(r[-1].replace(",", "")) * 100) for r in rows)
    made = docx([para("PURCHASE ORDER 45000118", bold=True), para("Supplier: Contoh Steel Works"), word_table([cols, *rows], [700, 1200, 2700, 1300, 1200, 1200, 1500], {4, 5, 6}, ""),
                 para(f"Total net value excluding tax MYR {rm(total)}", '<w:jc w:val="right"/>'), para("Goods must carry this order number. Deliver between 9 am and 4 pm.")])
    return Doc(office("order.docx", made), [truth(cols, rows)])


def till_report(dice: Dice) -> Doc:
    cols = ["Receipt", "Time", "Cashier", "Items", "Gross", "Discount", "Net", "Paid By"]
    rows, sums = [], [0, 0, 0]
    for k in range(130):
        gross = dice.randrange(300, 30000) * (-1 if k % 31 == 30 else 1)
        off = round(gross * 0.1) if k % 5 == 0 else 0
        sums = [sums[0] + gross, sums[1] + off, sums[2] + gross - off]
        rows.append([f"{88000 + k}", f"{9 + k // 14:02}:{dice.randrange(60):02}", ["Aina", "Bakar", "Chong"][k % 3], str(dice.randrange(1, 20)), rm(gross), rm(off), rm(gross - off), ["Cash", "Card", "QR"][dice.randrange(3)]])
    body = "<h3>Daily till report, 14 August 2026, Contoh Mart</h3>" + html_table(cols, rows, {3, 4, 5, 6}).replace("</tbody>", f"<tr><td colspan=4>Total</td>{''.join(f'<td class=r>{rm(s)}</td>' for s in sums)}<td></td></tr></tbody>")
    return Doc(chrome(body, R + "@page{size:A4 landscape;margin:12mm}table{width:100%;border-collapse:collapse;font:8.5pt 'DejaVu Sans'}th{border-bottom:2px solid;text-align:left}td{padding:2px 4px}"), [truth(cols, rows)])


def salary_sheet(dice: Dice) -> Doc:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    cols, book, rows = ["Staff No", "Name", "Basic", "Overtime", "EPF", "SOCSO", "Net Pay"], Workbook(), []
    sheet, sums = book.active, [0] * 5
    sheet["A1"] = "Salary Summary - July 2026"
    for i, c in enumerate(cols, 1):
        cell = sheet.cell(3, i, c)
        cell.font, cell.alignment = Font(bold=True), Alignment(horizontal="center")
    for k in range(18):
        basic, more = dice.randrange(170000, 900000), dice.randrange(0, 60000) * (k % 2)
        epf, soc = round(basic * 0.11), 1975
        nums = [basic, more, epf, soc, basic + more - epf - soc]
        sums = [a + b for a, b in zip(sums, nums, strict=True)]
        name = ["Aina binti Contoh", "Bakar Rekaan", "Chong Khayal", "Devi a/p Ilusi", "Esther Pretend"][k % 5]
        rows.append([f"0{k + 101}", name, *[rm(n) for n in nums]])
        for i, v in enumerate([f"0{k + 101}", name, *[n / 100 for n in nums]], 1):
            cell = sheet.cell(4 + k, i, v)
            cell.number_format = "#,##0.00" if i > 2 else "@"
    for i, v in enumerate(["", "TOTAL", *[n / 100 for n in sums]], 1):
        sheet.cell(22, i, v).number_format = "#,##0.00"
    for letter, w in zip("ABCDEFG", (9, 20, 10, 10, 10, 9, 11), strict=True):
        sheet.column_dimensions[letter].width = w
    out = io.BytesIO()
    book.save(out)
    return Doc(office("salary.xlsx", out.getvalue()), [truth(cols, rows)])


LAYOUTS: dict[str, Callable[[Dice], Doc]] = {
    f.__name__: f for f in (utility_bill, two_invoices, grouped_heads, dotted_menu, order_no_borders, till_report, salary_sheet)
}
