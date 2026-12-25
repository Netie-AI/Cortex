"""Makes the files behind "Try with an example" in CortexOS/crew/bills_example/. Everything in them is invented.

    PYTHONPATH=.:packages CREW_TEST_CHROME=/path/to/chromium python scripts/make_bills_example.py

The factory and its suppliers are the ones of the origin file example (tests/fixtures/origin_core.json). The bills are made wrong on
purpose, and ANSWERS in tests/test_crew_bills_example.py says how. Chromium draws the PDFs, so the Chinese letters stand inside them.
"""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "CortexOS" / "crew" / "bills_example"
MADE = "Invented example. No real company, price or invoice."
US = "Tanjung Bayu Appliances Sdn Bhd (invented)"
XINHE, KLANG, PERAI, WIRE, RUIDA, STEEL, CABLE = "Foshan Xinhe Motor (invented)", "Klang Polymer (invented)", "Perai Packaging (invented)", "Butterworth Metal Wire (invented)", "Dongguan Ruida Electric (invented)", "Port Klang Steel (invented)", "Ningbo Haoyuan Cable (invented)"

ORDERS = [  # order, date, supplier, item, description, quantity, unit, price, currency
    ("PO-2601", "2026-11-02", XINHE, "MOT-16", "AC motor", 500, "pc", 28.00, "CNY"), ("PO-2601", "2026-11-02", XINHE, "BLD-16", "Fan blade", 500, "pc", 7.50, "CNY"),
    ("PO-2602", "2026-11-03", KLANG, "ABS-W", "ABS resin, white", 900, "kg", 6.00, "RM"), ("PO-2602", "2026-11-03", KLANG, "PVC-B", "PVC compound", 300, "kg", 5.50, "RM"),
    ("PO-2603", "2026-11-04", PERAI, "CTN-F", "Carton, fan", 500, "pc", 3.00, "RM"), ("PO-2603", "2026-11-04", PERAI, "CTN-B", "Carton, blender", 200, "pc", 2.40, "RM"),
    ("PO-2604", "2026-11-04", WIRE, "GRL-16", "Wire guard, pair", 500, "set", 7.60, "RM"),
    ("PO-2605", "2026-11-05", RUIDA, "HTR-18", "Heating plate", 300, "pc", 18.00, "CNY"), ("PO-2605", "2026-11-05", RUIDA, "THM-103", "Thermostat", 300, "pc", 5.00, "CNY"),
    ("PO-2606", "2026-11-06", STEEL, "SST-04", "Stainless steel sheet", 600, "kg", 15.00, "RM"), ("PO-2607", "2026-11-06", CABLE, "CRD-18", "Power cord with plug", 800, "pc", 7.00, "CNY"),
]  # fmt: skip
CAME = [  # day, delivery order, order, supplier, item, what, quantity, unit. The headings are Malay, as the store writes them.
    ("12/11/2026", "DO-8801", "PO-2602", KLANG, "ABS-W", "Resin ABS putih", 900, "kg"), ("12/11/2026", "DO-8801", "PO-2602", KLANG, "PVC-B", "Sebatian PVC", 300, "kg"),
    ("18/11/2026", "DO-8812", "PO-2601", XINHE, "MOT-16", "Motor AC", 300, "pcs"), ("25/11/2026", "DO-8840", "PO-2601", XINHE, "MOT-16", "Motor AC", 180, "pcs"), ("18/11/2026", "DO-8812", "PO-2601", XINHE, "BLD-16", "Bilah kipas", 500, "pcs"),
    ("20/11/2026", "DO-8819", "PO-2603", PERAI, "CTN-F", "Kotak kipas", 500, "keping"), ("20/11/2026", "DO-8819", "PO-2603", PERAI, "CTN-B", "Kotak pengisar", 200, "keping"),
    ("21/11/2026", "DO-8822", "PO-2604", WIRE, "GRL-16", "Pengadang dawai", 500, "set"), ("23/11/2026", "DO-8829", "PO-2605", RUIDA, "HTR-18", "Plat pemanas", 300, "pcs"), ("23/11/2026", "DO-8829", "PO-2605", RUIDA, "THM-103", "Termostat", 300, "pcs"),
    ("28/11/2026", "DO-8851", "PO-2606", STEEL, "SST-04", "Kepingan keluli", 600, "kg"),
]  # fmt: skip

CSS = """@page { size: A4; margin: 16mm } body { font: 12px/1.5 'DejaVu Sans', 'WenQuanYi Zen Hei', sans-serif; color: #1c1f24 } h1 { font-size: 22px; margin: 0 0 4px; letter-spacing: 1px } .by { font-weight: bold; font-size: 14px } .made { color: #8a4b00; font-size: 10px; margin: 0 0 14px }
table { border-collapse: collapse; width: 100%; margin: 14px 0 } th, td { border: 1px solid #8b9099; padding: 5px 8px; text-align: left } .n { text-align: right } dl { display: grid; grid-template-columns: 120px 1fr; margin: 10px 0 } dd { margin: 0 } .sum { margin-left: auto; width: 260px } .sum td { border: 0; padding: 2px 8px }"""


def page(title: str, supplier: str, facts: list[tuple[str, str]], heads: list[str], rows: list[list[str]], sums: list[tuple[str, str]], foot: str = "", said: str = MADE) -> str:
    cells = lambda r, tag: "".join(f"<{tag} class={'n' if i > 1 else 't'}>{c}</{tag}>" for i, c in enumerate(r))  # noqa: E731
    return f"""<meta charset=utf-8><style>{CSS}</style><div class=by>{supplier}</div><p class=made>{said}</p><h1>{title}</h1><dl>{''.join(f'<dt>{k}</dt><dd>{v}</dd>' for k, v in facts)}</dl>
<table><tr>{cells(heads, 'th')}</tr>{''.join(f'<tr>{cells(r, "td")}</tr>' for r in rows)}</table><table class=sum>{''.join(f'<tr><td>{k}</td><td class=n>{v}</td></tr>' for k, v in sums)}</table><p>{foot}</p>"""


EN = ["Item code", "Description", "Qty", "Unit", "Unit price (RM)", "Amount (RM)"]
KP = page("TAX INVOICE", KLANG, [("Invoice No", "KP-3301"), ("Date", "14/11/2026"), ("PO No", "PO-2602"), ("DO No", "DO-8801"), ("Bill to", US)], EN,
          [["ABS-W", "ABS natural white", "900", "kg", "6.00", "5,400.00"], ["PVC-B", "PVC compound black", "300", "kg", "5.50", "1,650.00"]], [("Total", "RM 7,250.00")])  # fmt: skip
XH = page("发票", "佛山新和电机 Foshan Xinhe Motor (虚构)", [("发票号码", "XH-26118"), ("日期", "2026-11-26"), ("订单号", "PO-2601"), ("购买方", US), ("币种", "人民币 CNY")], ["料号", "品名", "数量", "单位", "单价", "金额"],
          [["MOT-16", "交流电机 16寸", "500", "个", "28.00", "14,000.00"], ["BLD-16", "风扇叶片", "500", "个", "7.90", "3,950.00"]], [("合计", "¥17,950.00")], "请于30天内付款", "虚构示例，并非真实公司、价格或发票。")  # fmt: skip
DG = page("COMMERCIAL INVOICE", RUIDA, [("Invoice No", "DG-4388"), ("Date", "24 Nov 2026"), ("PO No", "PO-2605"), ("Bill to", US), ("Currency", "USD")], ["Item code", "Description", "Qty", "Unit", "Unit price", "Amount"],
          [["HTR-18", "Heating plate 1.8L", "300", "pcs", "2.55", "765.00"], ["THM-103", "Thermostat 103C", "300", "pcs", "0.70", "210.00"]], [("Total", "USD 975.00")])  # fmt: skip
CARTONS = [["CTN-F", "Carton fan", "500", "pc", "3.20", "1,600.00"], ["CTN-B", "Carton blender", "200", "pc", "2.40", "480.00"]]
PP = page("INVOICE", PERAI, [("Invoice No", "PP-1198"), ("Date", "02/12/2026"), ("PO No", "PO-2603"), ("Bill to", US)], EN, [*CARTONS, ["", "Printing plate charge", "1", "pc", "180.00", "180.00"]], [("Total", "RM 2,260.00")])
BM = page("INVOICE", WIRE, [("Invoice No", "BM-0912"), ("Date", "23/11/2026"), ("PO No", "PO-2604"), ("Bill to", US)], EN, [["GRL-16", "Wire guard 16in, pair", "520", "set", "7.60", "3,952.00"]], [("Total", "RM 3,952.00")])


def sheet(book: Any, name: str, rows: list[list[Any]], bold: int = 1) -> None:
    made = book.create_sheet(name)
    for row in rows:
        made.append(row)
    for cell in made[bold]:
        cell.font = Font(bold=True)
    for i, column in enumerate(made.columns):
        made.column_dimensions["ABCDEFGHIJKL"[i]].width = min(42, 3 + max(len(str(c.value or "")) for c in column if c.value != MADE))


def book(sheets: dict[str, list[list[Any]]], bold: int = 0) -> bytes:
    """``bold``: the row of the headings. Without it the first row says that the file is invented, and the headings are under it."""
    made, out = Workbook(), io.BytesIO()
    made.remove(made.active)
    made.properties.creator, made.properties.title = "Netie example", MADE
    made.properties.created = made.properties.modified = datetime(2026, 12, 25)
    for name, rows in sheets.items():
        sheet(made, name, rows if bold else [[MADE], *rows], bold or 2)
    made.save(out)
    return out.getvalue()


def photo(png: bytes) -> bytes:
    """As a phone takes it on a desk: a little turned, a shadow on one side, not quite sharp."""
    paper = Image.open(io.BytesIO(png)).convert("RGB")
    desk = Image.new("RGB", (paper.width + 180, paper.height + 180), (112, 96, 82))
    desk.paste(paper, (90, 90))
    desk = desk.rotate(2.4, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(112, 96, 82)).filter(ImageFilter.GaussianBlur(0.8))
    shade = Image.linear_gradient("L").rotate(90).resize(desk.size).point(lambda v: 60 - v // 5 if v < 300 else 0)
    desk = Image.composite(Image.new("RGB", desk.size, (40, 34, 30)), desk, shade)
    out = io.BytesIO()
    desk.save(out, "JPEG", quality=80)
    return out.getvalue()


def main() -> None:
    OUT.mkdir(exist_ok=True)
    kept = json.loads((ROOT / "tests" / "fixtures" / "origin_core.json").read_text(encoding="utf-8"))["tables"]
    files: dict[str, bytes] = {
        "Orders November.xlsx": book({"Orders": [["PO No", "PO date", "Supplier", "Item code", "Description", "Qty ordered", "Unit", "Unit price", "Currency", "Amount"], *([no, datetime.fromisoformat(day), who, item, what, n, unit, price, cur, n * price] for no, day, who, item, what, n, unit, price, cur in ORDERS)]}),
        "Invoice PP-1180.xlsx": book({"Invoice": [[PERAI], [MADE], ["INVOICE"], ["Invoice No:", "PP-1180"], ["Date:", "20/11/2026"], ["PO No:", "PO-2603"], [], EN, *([a, b, int(c), d, float(e), float(f.replace(",", ""))] for a, b, c, d, e, f in CARTONS), ["", "Printing plate charge", 1, "pc", 180.0, 180.0], [], ["Total", "", "", "", "", 2260.0]]}, 8),
        "Parts list.xlsx": book({"BOM": kept["BOM"]}), "Supplier invoices 2026.xlsx": book({"Invoices": kept["Invoices"]}), "Products and costs.xlsx": book({n: kept[n] for n in ("Company", "Products", "Approved")}),
    }  # fmt: skip
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows([["Tarikh terima", "No. DO", "No. pesanan", "Pembekal", "Kod barang", "Keterangan", "Kuantiti diterima", "Unit"], *CAME])
    files["Penerimaan barang November.csv"] = text.getvalue().encode("utf-8")
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=os.environ.get("CREW_TEST_CHROME") or None, args=["--no-sandbox"])
        tab = chrome.new_page(viewport={"width": 800, "height": 620}, device_scale_factor=2)
        for name, html in {"Invoice KP-3301.pdf": KP, "发票 XH-26118.pdf": XH, "Invoice DG-4388.pdf": DG, "Invoice PP-1198.pdf": PP}.items():
            tab.set_content(html)
            files[name] = tab.pdf(prefer_css_page_size=True)
        tab.set_content(BM.replace("</style>", "body { margin: 34px }</style>"))
        files["Photo of invoice BM-0912.jpg"] = photo(tab.screenshot())
        chrome.close()
    for name, data in files.items():
        (OUT / name).write_bytes(data)
        print(f"{len(data):>8} {name}")


if __name__ == "__main__":
    main()
