"""Once a held-out set: written before the reader and scored once (precision 1.0000, recall 0.7815).

Its three misses were then studied and fixed, so from then on it is a tuned set too.
Every company, person and figure is invented.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date, timedelta

from bench.pdf_tables.kit import Dice, Doc, Paper, Rows, chrome, html_table, office, rm, truth
from bench.pdf_tables.tuned import docx, para, word_table

THINGS = [
    "Kertas A4 80gsm", "Dakwat pencetak hitam untuk model lama dan baru, isi semula 500ml", "Fail lengkung", "Pen biru",
    "Meja lipat kaki besi dengan permukaan kalis air 6 kaki", "Kerusi pejabat", "Lampu LED 18W", "Kipas dinding 16 inci",
]


def invois_melayu(dice: Dice) -> Doc:
    cols = ["Bil", "Keterangan", "Kuantiti", "Harga Seunit (RM)", "Jumlah (RM)"]
    rows, total = [], 0
    for k in range(11):
        qty, price = dice.randrange(1, 30), dice.randrange(200, 40000)
        total += qty * price
        rows.append([str(k + 1), THINGS[dice.randrange(8)], str(qty), rm(price), rm(qty * price)])
    foot = [("Jumlah Kecil", rm(total)), ("Cukai Perkhidmatan 8%", rm(round(total * 0.08))), ("Jumlah Besar", rm(total + round(total * 0.08)))]
    body = "<h1 style='text-align:center'>INVOIS</h1><p style='float:right'>No. Invois: PK/26/118<br>Tarikh: 9 Mac 2026</p><p>Pejabat Khayal Enterprise<br>Kepada: Sekolah Contoh</p><br><br>"
    body += html_table(cols, rows, {2, 3, 4}, foot)
    css = "body{font:11pt 'DejaVu Serif'}table{border-collapse:collapse;width:100%}th{background:#234;color:#fff}td,th{padding:7px;vertical-align:middle}td:nth-child(2){width:36%}tbody tr:nth-child(odd){background:#eee}.r{text-align:right}"
    return Doc(chrome(body, css), [truth(cols, rows)])


def bank_lines_wide(dice: Dice) -> Doc:
    cols = ["Posting Date", "Value Date", "Description", "Cheque No", "Withdrawal", "Deposit", "Balance"]
    p, rows, balance = Paper(wide=True), [], 880000
    xs = [30, 100, 170, 430, 500, 610, 710, 811]
    y = 0.0

    def head() -> float:
        p.put(30, 40, "BANK KHAYALAN - Penyata Akaun / Statement of Account", "Times-Bold", 12)
        p.box(30, 60, 811, 78, 0.85)
        for k, name in enumerate(cols):
            p.put(xs[k] + 3 if k < 4 else xs[k + 1] - 3, 73, name, "Times-Bold", 9, "l" if k < 4 else "r")
        return 78

    y, on = head(), date(2026, 5, 1)
    for k in range(50):
        if y > 520:
            p.turn()
            y = head()
        cents, out = dice.randrange(1000, 500000), dice.random() < 0.55
        balance += -cents if out else cents
        cheque = str(700100 + k) if out and k % 4 == 0 else ""
        text = f"{balance and rm(abs(balance))} {'DR' if balance < 0 else 'CR'}"
        row = [on.strftime("%d-%m-%Y"), on.strftime("%d-%m-%Y"), ["IBG CREDIT KHAYAL MART", "CHEQUE CLEARING", "ATM WITHDRAWAL CONTOH", "GIRO SALARY"][k % 4], cheque, rm(cents) if out else "", "" if out else rm(cents), text]
        for i, cell in enumerate(row):
            p.put(xs[i] + 3 if i < 4 else xs[i + 1] - 3, y + 12, cell, "Times-Roman", 9, "l" if i < 4 else "r")
        y += 17
        p.line(30, y, 811, y, 0.3)
        rows.append(row)
        on += timedelta(days=dice.randrange(0, 2))
    return Doc(p.done(), [truth(cols, rows)])


def ageing_groups(dice: Dice) -> Doc:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    cols, book, rows = ["Customer", "Invoice", "Date", "Not due", "1-30", "31-60", "Over 60", "Total"], Workbook(), []
    sheet = book.active
    sheet["A1"], sheet["A2"] = "Khayal Mart Sdn Bhd", "Debtor Ageing as at 30/06/2026"
    r, whole = 4, [0] * 5
    for i, c in enumerate(cols, 1):
        sheet.cell(r, i, c).font = Font(bold=True)
    for g, who in enumerate(["Contoh Bakery", "Rekaan Motors", "Ilusi Clinic"]):
        part = [0] * 5
        for k in range(5 + g):
            cents, slot = dice.randrange(10000, 800000), dice.randrange(4)
            on, r = dice.day(date(2026, 3, 1), 120), r + 1
            row = [who, f"KM-{100 * g + k + 100}", on.strftime("%d/%m/%Y"), *[rm(cents) if s == slot else "" for s in range(4)], rm(cents)]
            rows.append(row)
            for i, text in enumerate(row, 1):
                cell = sheet.cell(r, i, text if i < 4 or not text else float(text.replace(",", "")))
                cell.number_format = "#,##0.00" if i > 3 else "General"
            part = [a + (cents if s in (slot, 4) else 0) for s, a in enumerate(part)]
        whole, r = [a + b for a, b in zip(whole, part, strict=True)], r + 1
        for i, text in enumerate(["Subtotal", "", "", *part], 1):
            sheet.cell(r, i, text if i < 4 else text / 100).number_format = "#,##0.00"
    for i, text in enumerate(["Grand Total", "", "", *whole], 1):
        sheet.cell(r + 1, i, text if i < 4 else text / 100).number_format = "#,##0.00"
    for letter, w in zip("ABCDEFGH", (17, 10, 11, 11, 11, 11, 11, 12), strict=True):
        sheet.column_dimensions[letter].width = w
    sheet.page_setup.orientation = "landscape"
    out = io.BytesIO()
    book.save(out)
    return Doc(office("ageing.xlsx", out.getvalue()), [truth(cols, rows)])


def prices_by_group(dice: Dice) -> Doc:
    cols = ["Item Code", "Product Name", "Pack Size", "Dealer Price (RM)", "Retail Price (RM)"]
    rows, body = [], ""
    for g, group in enumerate(["ELECTRICAL", "FURNITURE", "STATIONERY"]):
        body += f"<tr><td colspan=5 class=g>{group}</td></tr>"
        for k in range(6):
            price = dice.randrange(300, 60000)
            row = [f"{group[:2]}{g}{k}-{dice.randrange(10, 99)}", THINGS[(g + k) % 8].split(",")[0], ["1 unit", "box of 12", "5 kg"][k % 3], rm(price), rm(round(price * 1.3))]
            rows.append(row)
            body += "<tr>" + "".join(f"<td{' class=r' if i > 2 else ''}>{c}</td>" for i, c in enumerate(row)) + "</tr>"
    head = "<tr><th>Item<br>Code</th><th>Product Name</th><th>Pack<br>Size</th><th class=r>Dealer Price<br>(RM)</th><th class=r>Retail Price<br>(RM)</th></tr>"
    css = "table{width:100%;border-spacing:0}td,th{padding:4px 10px}th{text-align:left;border-top:1px solid;border-bottom:1px solid;vertical-align:bottom}.r{text-align:right!important}.g{font-weight:bold;padding-top:10px}"
    return Doc(chrome(f"<h1>Senarai Harga 2026</h1><table><thead>{head}</thead><tbody>{body}</tbody></table>", css), [truth(cols, rows)])


def dot_matrix(dice: Dice) -> Doc:
    cols = ["NO", "PART NUMBER", "DESCRIPTION", "QTY", "PRICE", "DISC", "AMOUNT"]
    p, rows, total = Paper(), [], 0
    at = [(40, "l"), (65, "l"), (150, "l"), (340, "r"), (410, "r"), (460, "r"), (550, "r")]
    p.put(40, 50, "KEDAI ALAT GANTI ILUSI", "Courier-Bold", 11)
    p.put(40, 64, "INVOICE : IL-55120    DATE : 21/07/2026    TERM : CASH", "Courier", 9)
    p.put(40, 80, "-" * 94, "Courier", 9)
    for (x, al), name in zip(at, cols, strict=True):
        p.put(x, 92, name, "Courier", 9, al)
    p.put(40, 102, "-" * 94, "Courier", 9)
    y = 114.0
    for k in range(14):
        qty, price = dice.randrange(1, 12), dice.randrange(500, 40000)
        total += qty * price
        row = [str(k + 1), f"{dice.randrange(10000, 99999)}-{dice.randrange(100, 999)}", ["BRAKE PAD FRONT", "OIL FILTER", "SPARK PLUG IRIDIUM", "WIPER BLADE 24"][k % 4], str(qty), rm(price), "0.00", rm(qty * price)]
        for (x, al), text in zip(at, row, strict=True):
            p.put(x, y, text, "Courier", 9, al)
        rows.append(row)
        y += 12
    p.put(40, y, "-" * 94, "Courier", 9)
    p.put(340, y + 12, "TOTAL RM", "Courier-Bold", 9)
    p.put(550, y + 12, rm(total), "Courier-Bold", 9, "r")
    return Doc(p.done(), [truth(cols, rows)])


def side_by_side(dice: Dice) -> Doc:
    a, b = ["Month", "Sales (RM)", "Orders"], ["Branch", "Staff", "Rent (RM)"]
    one = [[f"{m} 2026", rm(dice.randrange(900000, 9000000)), str(dice.randrange(20, 400))] for m in "Jan Feb Mar Apr May Jun Jul Aug".split()]
    two = [[n, str(dice.randrange(2, 20)), rm(dice.randrange(90000, 700000))] for n in ["Contoh Utara", "Contoh Selatan", "Pekan Rekaan", "Bandar Ilusi"]]
    body = "<h2>Half year review</h2><div style='display:flex;gap:40px'>" + html_table(a, one, {1, 2}) + html_table(b, two, {1, 2}) + "</div><p>Figures are for planning only.</p>"
    return Doc(chrome(body, "table{border-collapse:collapse;align-self:flex-start}td,th{border:1px solid #999;padding:4px 9px}.r{text-align:right}"), [truth(a, one), truth(b, two)])


def word_centred(dice: Dice) -> Doc:
    cols = ["Doc No", "Doc Date", "Type", "Your Ref", "Amount", "Running Balance"]
    rows, balance = [], 0
    for k in range(48):
        cents = dice.randrange(3000, 400000) * (-1 if k % 4 == 3 else 1)
        balance += cents
        rows.append([f"D{26000 + k}", dice.day(date(2026, 1, 1), 28).strftime("%d.%m.%Y"), "CN" if cents < 0 else "INV", f"PO {dice.randrange(100, 999)}" if k % 3 else "", rm(cents) if cents > 0 else f"({rm(-cents)})", rm(balance)])
    made = docx([para("Ilusi Clinic", bold=True), para("Statement for the month"), word_table([cols, *rows], [1300, 1400, 900, 1400, 1700, 2000], {4, 5}, "top bottom insideH", center=True), para("E. and O. E.")])
    return Doc(office("statement.docx", made), [truth(cols, rows)])


def quote_accounting(dice: Dice) -> Doc:
    from openpyxl import Workbook
    from openpyxl.styles import Border, Side

    cols, book, rows, total = ["Item", "Scope of Work", "Unit", "Qty", "Rate", "Amount"], Workbook(), [], 0
    sheet, thin = book.active, Side(style="thin")
    sheet["B1"] = "QUOTATION QT-0091"
    work = ["Hacking of existing floor tiles", "Supply and lay cement screed", "Supply and install homogeneous tiles", "Painting works two coats", "Clearing and cart away debris"]
    data: Rows = []
    for k in range(10):
        qty, rate = dice.randrange(1, 300), dice.randrange(200, 9000)
        total += qty * rate
        data.append([str(k + 1), work[k % 5], ["sqm", "lot", "m"][k % 3], str(qty), rm(rate), rm(qty * rate)])
        rows.append([str(k + 1), work[k % 5], ["sqm", "lot", "m"][k % 3], str(qty), f"RM {rm(rate)}", f"RM {rm(qty * rate)}"])
    form = '_("RM"* #,##0.00_);_("RM"* \\(#,##0.00\\)'
    for r, row in enumerate([cols, *data, ["", "TOTAL", "", "", "", rm(total)]], 3):
        for c, text in enumerate(row, 1):
            cell = sheet.cell(r, c, float(text.replace(",", "")) if text and r > 3 and c in (4, 5, 6) else text)
            cell.border = Border(top=thin if r in (3, 14) else None, bottom=thin if r in (3, 14) else None)
            if c > 4 and r > 3:
                cell.number_format = form
    for letter, w in zip("ABCDEF", (6, 38, 7, 7, 14, 17), strict=True):
        sheet.column_dimensions[letter].width = w
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    out = io.BytesIO()
    book.save(out)
    return Doc(office("quote.xlsx", out.getvalue()), [truth(cols, rows)])


LAYOUTS: dict[str, Callable[[Dice], Doc]] = {
    f.__name__: f
    for f in (invois_melayu, bank_lines_wide, ageing_groups, prices_by_group, dot_matrix, side_by_side, word_centred, quote_accounting)
}
