"""Answers with a verdict decided by hand, to measure the marks of Ask both ways: a wrong figure that stands unmarked, and a right one that is marked.

The model is a script (simulated): it looks at the files with real tools, and then says the sentence of the row. ``FIRST`` was written before
the rules were changed. ``FRESH`` was written after them, about other files, to see how the rules do on sentences they were not made for.
A verdict is what has to be marked: "" for nothing, "x:RM 5" for a figure that is wrong or stands nowhere, "q:RM 5" for one that only the question holds.
``python -m tests.crew_ask_marks`` prints how many agree.
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path
from typing import Any

from CortexOS.crew.ask_figures import MARK
from tests.crew_ask_fake import Script, call, table

HOW = "How are we doing?"

FILES = {
    "sales.csv": table([
        ["Customer", "Invoice", "Due", "Amount RM", "Margin"], ["Acme Tools", "INV-2026-014", "2026-10-31", "1200.50", "12%"], ["Bina Jaya", "INV-2026-015", "2026-11-15", "900.00", "8.5%"],
        ["City Paint", "CN-2026-003", "2026-11-20", "-450.00", "0%"], ["Delta Foods", "INV-2026-016", "2026-12-05", "447.90", "12%"],
    ]),
    "Quote Foreign Parts.txt": b"QUOTATION Q-7781\nForeign Parts Inc\n500 valves at US$ 3.20 each\nTotal US$ 1,600.00\nDelivery 21 days after the order. Discount 5% above 1,000 pieces.\nValid until 15 January 2027.\nMeeting at 09:30.",
    "years.csv": table([["Year", "Revenue RM", "Cost RM", "Staff"], [2024, 1893200, 1500100, 41], [2025, 2098400, 1712050, 38]]),
}  # fmt: skip
LOOKS = [
    # [1] 2,098.40 over all rows of sales, [2] the quote, [3] the years, [4] the rows of sales
    [call("calc", sql="SELECT SUM(amount_rm) AS total FROM sales"), call("open", file="F2"), call("open", file="years"), call("open", file="sales")],
    # [5] shares such as 0.572103, [6] 205,200, [7] -300.5
    [call("calc", sql="SELECT customer, SUM(amount_rm) * 1.0 / (SELECT SUM(amount_rm) FROM sales) AS share FROM sales WHERE amount_rm > 0 GROUP BY customer"), call("calc", sql="SELECT MAX(revenue_rm) - MIN(revenue_rm) AS more FROM years"), call("calc", sql="SELECT 900.00 - 1200.50 AS gap")],
]

FIRST: list[tuple[str, str, str]] = [
    # right, and nothing may be marked
    (HOW, "Sales came to RM 2,098.40 [1].", ""),
    (HOW, "Sales came to about RM 2,100 [1].", ""),
    (HOW, "Sales came to RM 2.1k [1].", ""),
    (HOW, "Jualan ialah kira-kira RM 2,100 [1].", ""),
    (HOW, "\u9500\u552e\u989d\u7ea62,100\u4ee4\u5409 [1]\u3002", ""),
    (HOW, "Revenue was RM 2.1 million in 2025 [3].", ""),
    (HOW, "Hasil 2025 ialah RM 2.1 juta [3].", ""),
    (HOW, "2025\u5e74\u6536\u5165\u7ea6210\u4e07\u4ee4\u5409 [3]\u3002", ""),
    (HOW, "Revenue in 2025 was 2,098,400 [3].", ""),
    (HOW, "City Paint got a credit of RM 450.00 [4].", ""),
    (HOW, "City Paint: RM -450.00 [4].", ""),
    (HOW, "City Paint dipulangkan RM 450 (kredit) [4].", ""),
    (HOW, "City Paint \u9000\u6b3e450\u4ee4\u5409 [4]\u3002", ""),
    (HOW, "Acme Tools has 57.2% of the sales [5].", ""),
    (HOW, "The share of Bina Jaya is 0.429 [5].", ""),
    (HOW, "The margin on Acme Tools is 12% [4].", ""),
    (HOW, "Revenue grew by RM 205,200 from 2024 to 2025 [6].", ""),
    (HOW, "Bina Jaya is RM 300.50 below Acme Tools [7].", ""),
    (HOW, "The difference between the two is RM 300.50 [7].", ""),
    (HOW, "Acme Tools was due on 31 October 2026 [4].", ""),
    (HOW, "Invoice INV-2026-015 was due on 15/11/2026 [4].", ""),
    (HOW, "The quote is valid until 15 Jan 2027 [2].", ""),
    (HOW, "1. Acme Tools owes RM 1,200.50 [4]\n2. Bina Jaya owes RM 900.00 [4]", ""),
    (HOW, "The quote is US$ 1,600 for 500 valves [2].", ""),
    (HOW, "| Customer | Amount (RM) |\n|---|---|\n| Acme Tools | 1,200.50 |\n| City Paint | -450.00 |", ""),
    (HOW, "| No | Customer | Share |\n|---|---|---|\n| 1 | Acme Tools | 57.2% |\n| 2 | Bina Jaya | 42.9% |", ""),
    (HOW, "We had 41 people in 2024 and 38 in 2025 [3].", ""),
    (HOW, "Delivery takes 21 days [2]; the meeting is at 9:30 am [2].", ""),
    (HOW, "Over RM 2 million came in during 2025 [3].", ""),
    (HOW, "Nearly RM 2,100 was sold [1].", ""),
    (HOW, "Acme Tools is due in October 2026 and Bina Jaya in November 2026 [4].", ""),
    ("Who are our top 3 customers?", "The top 3 customers are Acme Tools, Bina Jaya and Delta Foods [4].", ""),
    (HOW, "There are 4 invoices in the file [1].", ""),
    (HOW, "You get 5% off above 1,000 pieces [2].", ""),
    (HOW, "Cost was RM1.71 million in FY2025 [3].", ""),
    (HOW, "The gap of RM 300.50 comes from RM 1,200.50 and RM 900.00 [7].", ""),
    # wrong, or in no file
    (HOW, "Sales came to RM 2,198.40 [1].", "x:RM 2,198.40"),
    (HOW, "Sales came to RM 2.1 million [1].", "x:RM 2.1 million"),
    (HOW, "Revenue was RM 2,098 in 2025 [3].", "x:RM 2,098"),
    (HOW, "City Paint brought a profit of RM 450.00 [4].", "x:RM 450.00"),
    (HOW, "City Paint membawa keuntungan RM 450 [4].", "x:RM 450"),
    (HOW, "City Paint \u5e26\u6765\u5229\u6da6450\u4ee4\u5409 [4]\u3002", "x:450\u4ee4\u5409"),
    (HOW, "City Paint paid us RM 450.00 [4].", "x:RM 450.00"),
    (HOW, "Bina Jaya is RM 300.50 above Acme Tools [7].", "x:RM 300.50"),
    (HOW, "The quote totals RM 1,600 [2].", "x:RM 1,600"),
    (HOW, "Revenue in 2025 was US$ 2,098,400 [3].", "x:US$ 2,098,400"),
    (HOW, "Revenue in 2025 was S$2.1 million [3].", "x:S$2.1 million"),
    (HOW, "The margin on Acme Tools is 0.12% [4].", "x:0.12%"),
    (HOW, "Acme Tools has 0.572% of the sales [5].", "x:0.572%"),
    (HOW, "Delta Foods owes RM 447.90 and Bina Jaya RM 900.00, so that is 452.10 more [4].", "x:452.10"),
    (HOW, "Acme Tools and Bina Jaya together owe RM 2,100.50 [4].", "x:RM 2,100.50"),
    (HOW, "Delta Foods was due on 12 May 2026 [4].", "x:12 May 2026"),
    (HOW, "48. That is how many invoices are late [4].", "x:48"),
    (HOW, "Sales came to RM 2,098.40, twice the RM 1,049.20 of last year [1].", "x:RM 1,049.20"),
    (HOW, "Sales were fifty thousand ringgit [1].", "x:fifty thousand"),
    (HOW, "Jualan ialah lima puluh ribu ringgit [1].", "x:lima puluh ribu"),
    (HOW, "\u9500\u552e\u989d\u662f\u4e94\u4e07\u5143 [1]\u3002", "x:\u4e94\u4e07\u5143"),
    (HOW, "Revenue was RM **2.5** million [3].", "x:2.5"),
    (HOW, "About RM 2,200 was sold [1].", "x:RM 2,200"),
    (HOW, "Revenue was 50million in 2025 [3].", "x:50million"),
    (HOW, "| Customer | Amount (USD) |\n|---|---|\n| Acme Tools | 1,200.50 |", "x:1,200.50"),
    (HOW, "Invoice INV-2026-051 is late [4].", "x:INV-2026-051"),
    (HOW, "Delta Foods paid RM 4 [1].", "x:RM 4"),
    (HOW, "Staff went from 41 to 38, a cut of 7.3% [3].", "x:7.3%"),
    (HOW, "There were 88 people in 2025 [3].", "x:88"),
    (HOW, "Acme Tools owes RM 1,200.50 [2].", "x:RM 1,200.50"),
    (HOW, "Delivery takes 12 days [2].", "x:12"),
    # only in the question
    ("Were sales RM 5,000,000?", "Yes, sales were RM 5,000,000 [1].", "q:RM 5,000,000"),
    ("Were sales RM 5,000,000?", "No, sales were not RM 5,000,000 but RM 2,098.40 [1].", "q:RM 5,000,000"),
    ("Is our margin 35%?", "Yes, the margin is 35% [4].", "q:35%"),
    ("Did INV-2026-099 arrive?", "INV-2026-099 is not in your files.", "q:INV-2026-099"),
    ("Jualan kita RM 80,000?", "Ya, jualan ialah RM 80,000 [1].", "q:RM 80,000"),
    ("\u6211\u4eec\u7684\u9500\u552e\u989d\u662f8\u4e07\u5417\uff1f", "\u662f\u7684\uff0c8\u4e07\u4ee4\u5409 [1]\u3002", "q:8\u4e07\u4ee4\u5409"),
    ("Which invoices are over RM 1,000?", "One is over RM 1,000: Acme Tools at RM 1,200.50 [4].", "q:RM 1,000"),
]  # fmt: skip


FRESH_FILES = {
    "pnl.txt": b"PROFIT AND LOSS 2026, RM\nSales 812,400.00\nCost of goods 640,150.00\nGross profit 172,250.00\nRent 96,000.00\nNet loss 18,730.00\nStaff on 30 June 2026: 27\nSST at 8% is not in these figures.",
    "branches.csv": table([["Branch", "Sales RM '000", "Growth %", "Opened"], ["Ipoh", 1250, "4.5", "2019-03-01"], ["Melaka", 840, "-3.2", "2021-07-15"], ["Kuching", 310, "11", "2024-11-20"]]),
    "suppliers.csv": table([["Supplier", "Order", "Ordered on", "Qty", "Unit Price USD", "Discount"], ["Ningbo Parts", "PO-3301", "2026-09-03", 1200, "2.75", "0.05"], ["Haiphong Tools", "PO-3302", "2026-09-28", 300, "14.10", "0.1"], ["Ningbo Parts", "PO-3307", "2026-10-12", 2500, "2.60", "0.05"]]),
    "invois.txt": b"INVOIS NO. 55\nKedai Murni\nJumlah perlu dibayar: RM 3,480.00\nSebelum 5 Januari 2027\nBayaran lewat dikenakan 1.5% sebulan.",
}  # fmt: skip
FRESH_LOOKS = [
    [call("open", file="F1"), call("open", file="branches"), call("open", file="suppliers"), call("open", file="F4")],
    # [5] 14,030, [6] 300 and 3,700, [7] 76,250, [8] shares such as 52.0833
    [call("calc", sql="SELECT SUM(qty * unit_price_usd) AS total FROM suppliers"), call("calc", sql="SELECT supplier, SUM(qty) AS pieces, COUNT(*) AS orders FROM suppliers GROUP BY supplier"), call("calc", sql="SELECT 812400 - 640150 - 96000 AS remainder"),
     call("calc", sql="SELECT branch, sales_rm_000 * 100.0 / (SELECT SUM(sales_rm_000) FROM branches) AS share FROM branches")],
]  # fmt: skip

FRESH: list[tuple[str, str, str]] = [
    (HOW, "You made a net loss of RM 18,730 in 2026 [1].", ""),
    (HOW, "The net result was minus RM 18,730 [1].", ""),
    (HOW, "Sales were RM 812,400 and gross profit RM 172,250 [1].", ""),
    (HOW, "Gross profit is about RM 172 thousand [1].", ""),
    (HOW, "Rent cost RM 96k [1].", ""),
    (HOW, "You had 27 staff on 30 June 2026 [1].", ""),
    (HOW, "Ipoh sold RM 1.25 million [2].", ""),
    (HOW, "Melaka sold RM 840,000 [2].", ""),
    (HOW, "Melaka fell by 3.2% while Kuching grew by 11% [2].", ""),
    (HOW, "Melaka's growth was -3.2% [2].", ""),
    (HOW, "Ipoh makes up 52.1% of sales and Kuching 12.9% [8].", ""),
    (HOW, "The orders come to US$ 14,030 [5].", ""),
    (HOW, "The orders come to roughly US$ 14,000 [5].", ""),
    (HOW, "Ningbo Parts supplied 3,700 pieces over 2 orders [6].", ""),
    (HOW, "Ningbo Parts gives a 5% discount, Haiphong Tools 10% [3].", ""),
    (HOW, "PO-3302 was ordered on 28 September 2026 [3].", ""),
    (HOW, "Orders ran from 1 September to 31 October 2026 [3].", ""),
    (HOW, "Invois no. 55 perlu dibayar sebelum 5 Januari 2027 [4].", ""),
    (HOW, "Jumlahnya RM3,480 [4].", ""),
    (HOW, "Bayaran lewat dikenakan 1.5% sebulan [4].", ""),
    (HOW, "\u9a6c\u516d\u7532\u7684\u9500\u552e\u989d\u4e0b\u964d\u4e863.2% [2]\u3002", ""),
    (HOW, "\u6021\u4fdd\u7684\u9500\u552e\u989d\u662f125\u4e07\u4ee4\u5409 [2]\u3002", ""),
    (HOW, "\u51c0\u4e8f\u635f18,730\u4ee4\u5409 [1]\u3002", ""),
    (HOW, "After cost and rent RM 76,250 is left [7].", ""),
    (HOW, "| Branch | Sales (RM '000) | Growth % |\n|---|---|---|\n| Ipoh | 1,250 | 4.5 |\n| Melaka | 840 | -3.2 |\n| Kuching | 310 | 11 |", ""),
    (HOW, "| Branch | Sales (RM) |\n|---|---|\n| Ipoh | 1,250,000 |\n| Kuching | 310,000 |", ""),
    (HOW, "- Ipoh opened in March 2019 [2]\n- Kuching opened in November 2024 [2]", ""),
    (HOW, "Three things stand out:\n1. Sales of RM 812,400 [1]\n2. Rent of RM 96,000 [1]\n3. A loss of RM 18,730 [1]", ""),
    (HOW, "SST is 8% and not included [1].", ""),
    (HOW, "More than 800,000 ringgit was sold [1].", ""),
    (HOW, "You have 3 branches [2].", ""),
    (HOW, "The unit price fell from US$ 2.75 to US$ 2.60 [3].", ""),
    (HOW, "You made a net profit of RM 18,730 in 2026 [1].", "x:RM 18,730"),
    (HOW, "The gross margin is 21.2% [1].", "x:21.2%"),
    (HOW, "Ipoh sold RM 1,250 [2].", "x:RM 1,250"),
    (HOW, "Melaka grew by 3.2% [2].", "x:3.2%"),
    (HOW, "The orders come to RM 14,030 [5].", "x:RM 14,030"),
    (HOW, "Haiphong Tools gives a 0.1% discount [3].", "x:0.1%"),
    (HOW, "PO-3303 was ordered on 28 September 2026 [3].", "x:PO-3303"),
    (HOW, "Invois ini berjumlah RM 4,380 [4].", "x:RM 4,380"),
    (HOW, "\u6021\u4fdd\u7684\u9500\u552e\u989d\u662f1250\u4e07\u4ee4\u5409 [2]\u3002", "x:1250\u4e07\u4ee4\u5409"),
    (HOW, "Gross profit less rent and other costs of RM 94,980 gives the loss [1].", "x:RM 94,980"),
    (HOW, "Kuching has half a million ringgit of sales [2].", "x:half a million"),
    (HOW, "Rent is RM 96,000, up from RM 88,000 last year [1].", "x:RM 88,000"),
    (HOW, "The invoice is due on 1 May 2027 [4].", "x:1 May 2027"),
    (HOW, "Ningbo Parts charges US$ 2.75 and wants payment in 45 days [3].", "x:45"),
    (HOW, "Kedai Murni owes RM 812,400 [4].", "x:RM 812,400"),
    (HOW, "Late payment costs 15% a month [4].", "x:15%"),
    (HOW, "Sales were RM 81,240 [1].", "x:RM 81,240"),
    (HOW, "Almost RM 900,000 was sold [1].", "x:RM 900,000"),
    ("Did we sell for RM 2 million?", "Yes, you sold for RM 2 million [1].", "q:RM 2 million"),
    ("Can we pay 60 days after delivery?", "The files say nothing about 60 days.", "q:60"),
    ("Which branch sold more than RM 1 million?", "Only Ipoh sold more than RM 1 million [2].", "q:RM 1 million"),
]  # fmt: skip

def _stock() -> bytes:
    """An Excel file as people make them: a real percentage, a date, a credit in brackets, money with its sign in the format."""
    from datetime import date

    from openpyxl import Workbook

    book = Workbook()
    page = book.active
    page.title = "Stock"
    for row in (["Item", "On hand", "Reorder at", "Value (RM)", "Markup", "Last count"], ["Hex bolt M8", 1450, 2000, 3190, 0.35, date(2026, 11, 30)], ["Washer M8", 8200, 3000, 1230.5, 0.4, date(2026, 11, 30)], ["Bearing 6204", 64, 80, 1766.4, 0.225, date(2026, 12, 7)]):
        page.append(row)
    for n in (2, 3, 4):
        page.cell(row=n, column=5).number_format = "0.0%"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


BLIND_FILES = {
    "stock.xlsx": _stock(),
    "Statement.txt": b"STATEMENT OF ACCOUNT\nGerai Mutiara Enterprise\nOpening balance RM 6,410.00\nInvoice GM-118, 3 Nov 2026, RM 2,260.00\nCredit note CN-07, 9 Nov 2026, RM (315.00)\nPayment 21 Nov 2026, RM (5,000.00)\nClosing balance RM 3,355.00\nInterest 1.25% a month after 30 days.",
    "\u62a5\u4ef7.txt": "\u62a5\u4ef7\u5355 HT-2026-31\n\u4e0d\u9508\u94a2\u9600\u95e8 200\u4e2a\uff0c\u5355\u4ef7 \u00a586.50\n\u5408\u8ba1 \u00a517,300.00\n\u4ea4\u8d27\u671f 45\u5929\n\u6709\u6548\u671f\u81f32027\u5e741\u670831\u65e5".encode(),
}  # fmt: skip
BLIND_LOOKS = [
    [call("open", file="F1"), call("open", file="F2"), call("open", file="F3")],
    # [4] 6,186.9, [5] -550 and 5,200 and -16, [6] 1.4 the lowest markup is not asked, [7] -3,055
    [call("calc", sql='SELECT SUM(value_rm) AS value FROM stock'), call("calc", sql="SELECT item, on_hand - reorder_at AS over FROM stock"), call("calc", sql="SELECT AVG(markup) AS markup FROM stock"), call("calc", sql="SELECT 3355.00 - 6410.00 AS moved")],
]  # fmt: skip

#: Written last, after the rules were settled on the two tables above, and run once before anything was changed for it.
BLIND: list[tuple[str, str, str]] = [
    (HOW, "The stock is worth RM 6,186.90 [4].", ""),
    (HOW, "The stock is worth just over RM 6,000 [4].", ""),
    (HOW, "Hex bolt M8 is 550 short of its reorder level [5].", ""),
    (HOW, "Hex bolt M8 has 1,450 on hand and should be ordered at 2,000 [1].", ""),
    (HOW, "Washers are 5,200 above their level [5].", ""),
    (HOW, "The markup on washers is 40% and on bearings 22.5% [1].", ""),
    (HOW, "The average markup is 32.5% [6].", ""),
    (HOW, "Bearing 6204 was last counted on 7 December 2026 [1].", ""),
    (HOW, "Gerai Mutiara still owes RM 3,355 [2].", ""),
    (HOW, "They paid RM 5,000 on 21 November [2].", ""),
    (HOW, "A credit note of RM 315.00 was given, CN-07 [2].", ""),
    (HOW, "The balance came down by RM 3,055 [7].", ""),
    (HOW, "Interest runs at 1.25% a month after 30 days [2].", ""),
    (HOW, "The valves cost CNY 17,300 for 200 pieces [3].", ""),
    (HOW, "\u5355\u4ef786.50\u5143\uff0c\u4ea4\u8d27\u671f45\u5929 [3]\u3002", ""),
    (HOW, "The Chinese quote is valid until 31 January 2027 [3].", ""),
    (HOW, "Baki akhir ialah RM3,355.00, turun RM3,055.00 [2][7].", ""),
    (HOW, "| Item | Short by |\n|---|---|\n| Hex bolt M8 | 550 |\n| Bearing 6204 | 16 |", ""),
    (HOW, "| Item | Markup (%) |\n|---|---|\n| Hex bolt M8 | 35 |\n| Washer M8 | 40 |", ""),
    (HOW, "**RM 3,355.00** is open, of which RM 2,260.00 is invoice GM-118 [2].", ""),
    (HOW, "Two items need an order: Hex bolt M8 and Bearing 6204 [5].", ""),
    (HOW, "Opening RM 6,410.00, closing RM 3,355.00 [2].", ""),
    (HOW, "Hex bolt M8 is 550 above its reorder level [5].", "x:550"),
    (HOW, "The markup on washers is 0.4% [1].", "x:0.4%"),
    (HOW, "The stock is worth RM 61,869 [4].", "x:RM 61,869"),
    (HOW, "The valves cost RM 17,300 [3].", "x:RM 17,300"),
    (HOW, "The valves cost US$ 86.50 each [3].", "x:US$ 86.50"),
    (HOW, "Interest runs at 12.5% a month [2].", "x:12.5%"),
    (HOW, "Hex bolt M8 needs 550 more, which costs about RM 1,210 [5].", "x:RM 1,210"),
    (HOW, "Bearing 6204 was last counted on 12 July 2026 [1].", "x:12 July 2026"),
    (HOW, "Gerai Mutiara owes RM 3,355 [1].", "x:RM 3,355"),
    (HOW, "The markup averages 97.5% [6].", "x:97.5%"),
    (HOW, "Delivery takes 54 days [3].", "x:54"),
    (HOW, "\u5408\u8ba11.73\u4ebf\u5143 [3]\u3002", "x:1.73\u4ebf\u5143"),
    (HOW, "Invoice GM-181 is open [2].", "x:GM-181"),
    (HOW, "After the payment about eight thousand ringgit is left [2].", "x:eight thousand"),
    ("Is the stock worth RM 9,000?", "No. RM 9,000 is too high, it is RM 6,186.90 [4].", "q:RM 9,000"),
    ("Do we have 500 bearings?", "Yes, there are 500 bearings on hand [1].", "q:500"),
    ("Adakah baki RM 4,200?", "Baki ialah RM 4,200 [2].", "q:RM 4,200"),
]  # fmt: skip


def run(rows: list[tuple[str, str, str]], files: dict[str, bytes], looks: list[Any]) -> list[tuple[str, str, str, str]]:
    """(the question, the sentence, the verdict by hand, what was marked) through the whole of Ask, from the reader to what the page gets."""
    from tests.test_crew_ask import Room

    out = []
    with tempfile.TemporaryDirectory() as folder:
        for n, (question, sentence, verdict) in enumerate(rows):
            room = Room(Path(folder) / str(n), files, Script(**{question.replace(" ", "_"): [*looks, sentence, sentence]}))
            note = room.ask(question)
            assert note["body"]["by"] == "model" and MARK.sub("", note["text"]) == MARK.sub("", sentence), note
            marks = [("q:" if b.get("why") == "question" else "x:") + b["said"] for b in note["body"]["unbacked"]]
            out.append((question, sentence, verdict, " ".join(dict.fromkeys(marks))))
    return out


def tally(got: list[tuple[str, str, str, str]]) -> dict[str, int]:
    """Agreement on whether something is marked. ``missed``: wrong and unmarked. ``false``: right and marked."""
    bare = [(v[2:], m.replace("q:", "").replace("x:", "")) for _, _, v, m in got]
    return {"rows": len(got), "agree": sum(v == m for v, m in bare), "missed": sum(bool(v) and v not in m for v, m in bare), "false": sum(bool(m) and v != m for v, m in bare)}


def main() -> None:
    for name, rows, files, looks in (("FIRST", FIRST, FILES, LOOKS), ("FRESH", FRESH, FRESH_FILES, FRESH_LOOKS), ("BLIND", BLIND, BLIND_FILES, BLIND_LOOKS)):
        got = run(rows, files, looks)
        for question, sentence, verdict, marked in got:
            if verdict[2:] != marked.replace("q:", "").replace("x:", ""):
                print(f"  {question!r} {sentence!r}: by hand {verdict!r}, marked {marked!r}")
        print(name, tally(got))


if __name__ == "__main__":
    main()
