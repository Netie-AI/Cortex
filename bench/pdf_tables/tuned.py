"""Documents the table reader was tuned on. Every company, person and figure is invented."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from datetime import date, timedelta
from xml.sax.saxutils import escape

from bench.pdf_tables.kit import Dice, Doc, Paper, Rows, chrome, html_table, office, rm, truth

GOODS = [
    ("QL-100", "Echo drill bit 6mm"), ("QL-104", "Safety gloves, nitrile, size L, box of 100 pieces, blue"),
    ("QL-117", "Cable tie 300mm"), ("QL-120", "Paint roller set with two spare sleeves and one extension pole for ceilings"),
    ("QL-133", "Wall plug M8"), ("QL-140", "Masking tape 24mm"), ("QL-151", "PVC pipe 20mm"), ("QL-162", "Cement 50kg"),
    ("QL-175", "Water pump 1.5HP single phase with float switch and check valve"), ("QL-188", "Hose clip"),
]
LETTERHEAD = "<h2>Zorbina Trading Sdn Bhd</h2><p>12 Jalan Rekaan 3, 47100 Contoh, Selangor<br>SST No: W10-0000-32000000</p>"


def items(dice: Dice, n: int, code: bool = True) -> tuple[Rows, int]:
    rows, total = [], 0
    for k in range(n):
        sku, name = GOODS[(3 * k + 1) % len(GOODS)]
        qty, price = dice.randrange(1, 60), dice.randrange(150, 90000)
        total += qty * price
        rows.append([str(k + 1), *([sku] if code else []), name, str(qty), rm(price), rm(qty * price)])
    return rows, total


def _tax(total: int) -> list[tuple[str, str]]:
    sst = round(total * 0.08)
    return [("Subtotal", rm(total)), ("SST 8%", rm(sst)), ("Grand Total (RM)", rm(total + sst))]


def invoice_boxed(dice: Dice) -> Doc:
    cols = ["No", "Item Code", "Description", "Qty", "Unit Price (RM)", "Amount (RM)"]
    rows, total = items(dice, 9)
    body = LETTERHEAD + "<h1>TAX INVOICE</h1><p>Invoice No: ZT-2041<br>Date: 14/03/2026<br>Bill To: Binturu Cafe</p>"
    body += html_table(cols, rows, {3, 4, 5}, _tax(total)) + "<p>Payment due within 30 days. Bank: Pretend Bank 000-111</p>"
    return Doc(chrome(body, "table{border-collapse:collapse;width:100%}td,th{border:1px solid #333;padding:4px 6px;vertical-align:top}.r{text-align:right}"), [truth(cols, rows)])


def invoice_plain(dice: Dice) -> Doc:
    cols = ["Description", "Quantity", "Price", "Total"]
    rows, total = items(dice, 8, code=False)
    rows = [r[1:] for r in rows]
    body = LETTERHEAD + "<h1>Invoice</h1><p>Invoice No: ZT-2077</p><p>Bill To: Quillam Hardware<br>Lot 9, Jalan Khayal</p>"
    body += html_table(cols, rows, {1, 2, 3}, _tax(total)) + "<p>Thank you for your business.</p>"
    return Doc(chrome(body, "table{border-collapse:collapse;width:100%}th{text-align:left;border-bottom:1px solid #000}td,th{padding:5px 8px;vertical-align:top}td:first-child{width:45%}.r{text-align:right!important}"), [truth(cols, rows)])


def statement(dice: Dice) -> Doc:
    cols = ["Date", "Reference", "Description", "Debit", "Credit", "Balance"]
    rows, balance, on, debit, credit = [], 0, date(2026, 1, 3), 0, 0
    for k in range(95):
        on += timedelta(days=dice.randrange(0, 4))
        cents = dice.randrange(5000, 900000)
        if k % 3 == 2:
            balance, credit = balance - cents, credit + cents
            rows.append([on.strftime("%d/%m/%Y"), f"RC-{k:04d}", "Payment received", "", rm(cents), rm(balance)])
        else:
            balance, debit = balance + cents, debit + cents
            rows.append([on.strftime("%d/%m/%Y"), f"IV-{k:04d}", "Invoice", rm(cents), "", rm(balance)])
    aging = ["Current", "30 Days", "60 Days", "90 Days", "Total Due"]
    parts = [balance - 60000, 30000, 20000, 10000, balance]
    body = LETTERHEAD + "<h1>STATEMENT OF ACCOUNT</h1><p>Customer: Binturu Cafe</p>"
    table = html_table(cols, rows, {3, 4, 5}).replace("</tbody>", f"<tr><td colspan=3 class=r>Total</td><td class=r>{rm(debit)}</td><td class=r>{rm(credit)}</td><td></td></tr></tbody>")
    body += table + "<br><br>" + html_table(aging, [[rm(p) for p in parts]], set(range(5)))
    css = "table{border-collapse:collapse;width:100%}thead{border-top:1px solid;border-bottom:1px solid}td,th{padding:3px 6px;text-align:left}tr{break-inside:avoid}.r{text-align:right!important}"
    return Doc(chrome(body, css), [truth(cols, rows), truth(aging, [[rm(p) for p in parts]])])


def bank(dice: Dice) -> Doc:
    cols = ["Date", "Transaction Details", "Debit", "Credit", "Balance"]
    p, rows, balance, y = Paper(), [], 1250000, 0.0
    said = [("DUITNOW TRANSFER", "BINTURU CAFE", "INV ZT-2041"), ("CARD PURCHASE",), ("FPX PAYMENT", "PRETEND TELCO"), ("SERVICE CHARGE",), ("CASH DEPOSIT", "CDM CONTOH")]

    def head() -> float:
        p.put(40, 40, "PRETEND BANK BERHAD", "Helvetica-Bold", 13)
        p.put(40, 56, "Account Statement    Account: 0000-1111-22    Statement Date: 31/03/2026", size=8)
        for x, name, al in [(40, cols[0], "l"), (100, cols[1], "l"), (380, cols[2], "r"), (465, cols[3], "r"), (555, cols[4], "r")]:
            p.put(x, 90, name, "Helvetica-Bold", 8.5, al)
        p.line(40, 95, 555, 95)
        return 108

    y = head()
    p.put(100, y, "BALANCE B/F", size=8.5)
    p.put(555, y, rm(balance), size=8.5, align="r")
    rows.append(["", "BALANCE B/F", "", "", rm(balance)])
    on = date(2026, 3, 1)
    for _ in range(62):
        y += 14
        text = said[dice.randrange(len(said))]
        if y + 10 * len(text) > 780:
            p.put(300, 815, "Page", size=7, align="c")
            p.turn()
            y = head()
        cents = dice.randrange(200, 400000)
        out = len(text) != 3 and "DEPOSIT" not in text[0]
        balance += -cents if out else cents
        p.put(40, y, on.strftime("%d %b %Y"), size=8.5)
        p.put(380 if out else 465, y, rm(cents), size=8.5, align="r")
        p.put(555, y, rm(balance), size=8.5, align="r")
        for k, t in enumerate(text):
            p.put(100, y + 10 * k, t, size=8.5)
        y += 10 * (len(text) - 1)
        rows.append([on.strftime("%d %b %Y"), " ".join(text), rm(cents) if out else "", "" if out else rm(cents), rm(balance)])
        on += timedelta(days=dice.randrange(0, 2))
    p.put(40, 800, "This is a computer generated statement. No signature is required.", size=7)
    return Doc(p.done(), [truth(cols, rows)])


def prices_two_up(dice: Dice) -> Doc:
    cols = ["Code", "Item", "Price (RM)"]
    p, rows = Paper(), [[f"PN-{k:03d}", f"{GOODS[k % 10][1].split(',')[0].split(' with')[0]}", rm(dice.randrange(100, 30000))] for k in range(64)]
    p.put(297, 45, "PRICE LIST 2026", "Times-Bold", 16, "c")
    for half in range(2):
        x = 40 + half * 265
        for dx, name, al in [(0, cols[0], "l"), (55, cols[1], "l"), (245, cols[2], "r")]:
            p.put(x + dx, 80, name, "Times-Bold", 10, al)
        for k, row in enumerate(rows[half * 32 : half * 32 + 32]):
            for dx, text, al in [(0, row[0], "l"), (55, row[1], "l"), (245, row[2], "r")]:
                p.put(x + dx, 97 + 17 * k, text, "Times-Roman", 10, al)
    return Doc(p.done(), [truth(cols, rows)])


def stock_sheet(dice: Dice) -> Doc:
    from openpyxl import Workbook
    from openpyxl.styles import Border, Font, Side

    cols, book = ["SKU", "Item", "On hand", "Reorder at", "Unit cost"], Workbook()
    rows = [[f"SK-{k:03d}", GOODS[k % 10][1].split(",")[0].split(" with")[0], str(dice.randrange(0, 900)), str(dice.randrange(10, 90)), rm(dice.randrange(100, 9000))] for k in range(60)]
    sheet, side = book.active, Side(style="thin")
    for r, row in enumerate([cols, *rows], 1):
        for c, text in enumerate(row, 1):
            cell = sheet.cell(r, c, text if c < 3 or r == 1 else float(text.replace(",", "")))
            cell.border = Border(side, side, side, side)
            cell.font = Font(bold=r == 1)
            if c == 5 and r > 1:
                cell.number_format = "#,##0.00"
    for letter, w in zip("ABCDE", (10, 46, 10, 12, 11), strict=True):
        sheet.column_dimensions[letter].width = w
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage, sheet.page_setup.fitToHeight = True, 0
    out = io.BytesIO()
    book.save(out)
    return Doc(office("stock.xlsx", out.getvalue()), [truth(cols, rows)])


def invoice_columns_only(dice: Dice) -> Doc:
    cols = ["No.", "Description", "Qty", "UOM", "U/Price", "Amount"]
    p, (made, total) = Paper(), items(dice, 7, code=False)
    p.put(297, 50, "TAX INVOICE", "Helvetica-Bold", 14, "c")
    p.put(40, 80, "To: Quillam Hardware")
    p.put(400, 80, "Invoice No : ZT-3001")
    p.put(400, 93, "Date       : 02/04/2026")
    xs = [40, 70, 310, 350, 390, 460, 555]
    for x in xs:
        p.line(x, 120, x, 560)
    for y in (120, 138, 560):
        p.line(40, y, 555, y)
    for k, name in enumerate(cols):
        p.put((xs[k] + xs[k + 1]) / 2, 132, name, "Helvetica-Bold", 9, "c")
    y, rows = 152.0, []
    for no, name, qty, price, amount in made:
        lines, line = [], ""
        for word in name.split():
            if len(line) + len(word) > 44:
                lines, line = [*lines, line], ""
            line = f"{line} {word}".strip()
        lines.append(line)
        for x, text, al in [(55, no, "c"), (346, qty, "r"), (370, "PCS", "c"), (456, price, "r"), (551, amount, "r")]:
            p.put(x, y, text, align=al)
        for k, text in enumerate(lines):
            p.put(74, y + 11 * k, text)
        y += 11 * len(lines) + 6
        rows.append([no, name, qty, "PCS", price, amount])
    for k, (a, b) in enumerate(_tax(total)):
        p.put(456, 575 + 14 * k, a, "Helvetica-Bold", 9, "r")
        p.put(551, 575 + 14 * k, b, "Helvetica-Bold", 9, "r")
    p.put(40, 640, "RINGGIT MALAYSIA: AMOUNT AS SHOWN ABOVE ONLY")
    return Doc(p.done(), [truth(cols, rows)])


def two_tables(dice: Dice) -> Doc:
    a, b = ["Invoice", "Invoice Date", "Due Date", "Amount"], ["Receipt", "Paid On", "Method", "Paid"]
    one, two, sums = [], [], [0, 0]
    for k in range(7):
        on, x, y = dice.day(date(2026, 2, 1), 60), dice.randrange(9000, 700000), dice.randrange(9000, 300000)
        one.append([f"ZT-{2100 + k}", on.isoformat(), (on + timedelta(30)).isoformat(), rm(x)])
        two.append([f"RC-{500 + k}", on.isoformat(), ["Cheque", "DuitNow", "Cash"][k % 3], rm(y)])
        sums = [sums[0] + x, sums[1] + y]
    body = LETTERHEAD + "<h3>Unpaid invoices</h3>" + html_table(a, one, {3}, [("Total", rm(sums[0]))])
    body += "<h3>Payments received</h3>" + html_table(b, two, {3}, [("Total", rm(sums[1]))])
    return Doc(chrome(body, "table{border-collapse:collapse;width:80%}th{background:#dde6ee;text-align:left}td,th{padding:4px 8px}.r{text-align:right!important}"), [truth(a, one), truth(b, two)])


def docx(blocks: list[str]) -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f"<w:document {ns}><w:body>{''.join(blocks)}</w:body></w:document>")
    return out.getvalue()


def para(text: str, how: str = "", bold: bool = False) -> str:
    return f"<w:p><w:pPr>{how}</w:pPr><w:r>{'<w:rPr><w:b/></w:rPr>' if bold else ''}<w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>"


def word_table(rows: Rows, widths: list[int], right: set[int], edges: str = "top left bottom right insideH insideV", center: bool = False) -> str:
    marks = "".join(f'<w:{e} w:val="single" w:sz="4" w:color="000000"/>' for e in edges.split())
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    out = f"<w:tbl><w:tblPr><w:tblW w:w=\"{sum(widths)}\" w:type=\"dxa\"/><w:tblBorders>{marks}</w:tblBorders></w:tblPr><w:tblGrid>{grid}</w:tblGrid>"
    for n, row in enumerate(rows):
        out += "<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if n == 0 else "")
        for i, text in enumerate(row):
            how = '<w:jc w:val="right"/>' if i in right else '<w:jc w:val="center"/>' if center else ""
            out += f'<w:tc><w:tcPr><w:tcW w:w="{widths[i]}" w:type="dxa"/></w:tcPr>{para(text, how, n == 0)}</w:tc>'
        out += "</w:tr>"
    return out + "</w:tbl>"


def invoice_word(dice: Dice) -> Doc:
    cols = ["Item", "Description", "Qty", "Rate", "Amount"]
    rows, total = items(dice, 6, code=False)
    end = [["", a, "", "", b] for a, b in _tax(total)]
    made = docx([para("Zorbina Trading Sdn Bhd", bold=True), para("INVOICE ZT-4410"), para("Date: 5 May 2026"), para(""),
                 word_table([cols, *rows, *end], [700, 4200, 900, 1400, 1700], {2, 3, 4}), para("Please pay within 14 days.")])
    return Doc(office("invoice.docx", made), [truth(cols, rows)])


def unclear(dice: Dice) -> Doc:
    """Words run into the next column, so no honest reader can say which cell they are in."""
    p = Paper()
    for x, name in [(40, "Item"), (120, "Remark"), (190, "Qty"), (230, "Amount")]:
        p.put(x, 80, name, "Helvetica-Bold")
    for k in range(8):
        y = 96 + 13 * k
        p.put(40, y, GOODS[k][1][:14 + 3 * k])
        p.put(120 + 9 * (k % 4), y, "please deliver before noon"[: 9 + 3 * k])
        p.put(192 - 5 * (k % 3), y, str(dice.randrange(1, 9999)))
        p.put(214 + 6 * (k % 3), y, rm(dice.randrange(1000, 99999)))
    return Doc(p.done(), [])


def letter(_dice: Dice) -> Doc:
    text = "We write about the delivery planned for 12 April 2026. The lorry carries 40 boxes and the charge is RM 350.00 for each trip. "
    body = LETTERHEAD + "<p>Our ref: ZT/L/88 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp; Date: 1 April 2026 &nbsp;&nbsp;&nbsp;&nbsp; Page: 1</p><p>Dear Sir or Madam,</p>" + f"<p>{text * 4}</p><ol><li>{text}</li><li>{text}</li></ol>" * 2
    body += "<p style='display:flex;justify-content:space-between'><span>Signed by<br>Aina Contoh</span><span>Checked by<br>Bakar Rekaan</span><span>Received by<br>Customer</span></p>"
    return Doc(chrome(body, "p{text-align:justify}"), [])


def one_item(dice: Dice) -> Doc:
    cols = ["Description", "Hours", "Rate (RM)", "Amount (RM)"]
    hours, rate = dice.randrange(4, 40), dice.randrange(8000, 25000)
    rows = [["Site visit and repair of the water pump", str(hours), rm(rate), rm(hours * rate)]]
    body = LETTERHEAD + "<h1>INVOICE</h1><p>Invoice No: ZT-9001</p>" + html_table(cols, rows, {1, 2, 3}, [("Total", rm(hours * rate))])
    return Doc(chrome(body, "table{border-collapse:collapse;width:100%}th{border-bottom:2px solid;text-align:left}td,th{padding:6px}.r{text-align:right!important}"), [truth(cols, rows)])


LAYOUTS: dict[str, Callable[[Dice], Doc]] = {
    f.__name__: f
    for f in (invoice_boxed, invoice_plain, statement, bank, prices_two_up, stock_sheet, invoice_columns_only, two_tables,
              invoice_word, unclear, letter, one_item)
}
