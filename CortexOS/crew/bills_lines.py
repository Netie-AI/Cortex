"""What each file is, and its lines: orders, deliveries, supplier invoices, credit notes, parts lists, price lists.

``documents`` takes what ``file_read`` read and gives documents with lines. Fixed rules only, in English, Malay and Chinese, and
every decision says its reason, so a person can put it right (``fixes``). What is not known stays empty. Each line keeps the file,
the page or sheet and the row it came from, and names in ``unsure`` the pieces a scan was not clear about.

Values are text: codes as they stand, days as 2026-12-31, amounts as exact decimals. Nothing is added up here.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any

from CortexOS.crew import file_read, file_tools, gather_clean, gather_read

ORDER, DELIVERY, INVOICE, CREDIT, PARTS, PRICES, PRODUCTS, APPROVED, COMPANY, UNSURE = "order", "delivery", "invoice", "credit", "parts", "prices", "products", "approved", "company", "unsure"
#: What a person can say a file is, in their words. The last three only matter for the origin file.
KINDS = {ORDER: "Orders", DELIVERY: "Deliveries", INVOICE: "Supplier invoice", CREDIT: "Credit note", PARTS: "Parts list", PRICES: "Price list", PRODUCTS: "Products and costs", APPROVED: "Approved before", COMPANY: "About the factory", UNSURE: "Not used"}
Doc = dict[str, Any]
Line = dict[str, Any]

#: What a column can be, with the words it is known by. A longer word wins, a whole heading wins over a part of one.
FIELDS: dict[str, tuple[str, str]] = {
    "item": ("Item code", "item code|item no|item number|item id|part no|part number|part code|component|component code|product code|product no|stock code|stock no|material code|material no|article no|sku|code|kod barang|kod item|kod bahan|kod produk|kod stok|no bahagian|kod|料号|物料编码|物料编号|物料代码|货号|品号|产品编码|产品编号|存货编码|型号|规格型号|编码"),
    "alt": ("Supplier's code", "supplier part no|supplier item code|supplier code|vendor part no|vendor item code|manufacturer part no|mpn|供应商料号|厂商料号|kod pembekal"),
    "what": ("Description", "description|item description|product description|description of goods|particulars|particular|product name|item name|material name|name of goods|wording on invoice|wording|material|product|goods|details|item|keterangan|keterangan barang|perihal|butiran|nama barang|nama item|barang|bahan|item barang|品名|名称|货物名称|物料名称|产品名称|商品名称|品名规格|描述|摘要|货物|物料|项目"),
    "qty": ("Quantity", "qty|quantity|qty ordered|ordered qty|order qty|quantity ordered|ordered|qty billed|billed qty|invoiced qty|qty invoiced|kuantiti|kuantiti dipesan|kuantiti dibil|bilangan|数量|订购数量|采购数量|订单数量|开票数量"),
    "got": ("Quantity that came", "qty received|received qty|quantity received|received|qty delivered|delivered qty|quantity delivered|delivered|qty accepted|accepted qty|qty shipped|shipped qty|kuantiti diterima|kuantiti dihantar|diterima|dihantar|实收数量|收货数量|送货数量|入库数量|合格数量|出货数量|交货数量|实收"),
    "rejected": ("Quantity sent back", "qty rejected|rejected qty|rejected|qty returned|returned qty|kuantiti ditolak|ditolak|不合格数量|退货数量|拒收数量"),
    "per": ("Quantity in one product", "qty per unit|qty per|quantity per unit|quantity per|usage|usage per unit|qty per assembly|kuantiti seunit|kuantiti per unit|单件用量|单位用量|用量"),
    "unit": ("Unit", "unit|units|uom|u m|unit of measure|unit ukuran|ukuran|单位|计量单位"),
    "price": ("Unit price", "unit price|price|unit cost|price per unit|u price|agreed price|contract price|cost price|harga seunit|harga unit|harga sekeping|harga|单价|不含税单价|采购单价|价格"),
    "amount": ("Amount", "amount|line total|line amount|total|total price|total amount|ext price|extended price|extended amount|net amount|value|amaun|jumlah|jumlah harga|jumlah amaun|nilai|金额|总价|总金额|合计|小计|不含税金额"),
    "gross": ("Amount with tax", "amount incl tax|amount including tax|total incl tax|total including tax|gross amount|jumlah termasuk cukai|价税合计|含税金额"),
    "tax": ("Tax", "tax|tax amount|sst|sst amount|service tax|sales tax|gst|gst amount|vat|vat amount|cukai|amaun cukai|税额"),
    "tax_rate": ("Tax rate", "tax rate|sst rate|gst rate|vat rate|tax percent|kadar cukai|税率"),
    "discount": ("Discount", "discount|disc|discount percent|disc percent|diskaun|折扣"),
    "currency": ("Currency", "currency|curr|ccy|currency code|amount currency|unit price currency|price currency|mata wang|matawang|币种|币别|货币"),
    "rate": ("Exchange rate to RM", "exchange rate|ex rate|fx rate|rm rate|rate to rm|kadar tukaran|kadar pertukaran|汇率"),
    "po": ("Order number", "po no|po number|po|p o no|p o|purchase order|purchase order no|purchase order number|order no|order number|our order no|your order no|customer po|customer po no|no pesanan|no pesanan belian|nombor pesanan|no po|采购单号|采购订单号|采购订单|订单号|订单编号|po号|客户订单号|合同号"),
    "do": ("Delivery number", "do no|do number|do|d o no|delivery order no|delivery order|delivery note no|delivery no|delivery note|grn no|grn|goods received no|no do|no penghantaran|no pesanan penghantaran|no nota hantaran|送货单号|交货单号|出货单号|收货单号|入库单号"),
    "invoice": ("Invoice number", "invoice no|invoice number|invoice|inv no|inv|bill no|tax invoice no|supplier invoice no|no invois|nombor invois|no invoice|invois|发票号码|发票号|发票编号"),
    "credit": ("Credit note number", "credit note no|credit note number|credit note|credit memo no|cn no|cn number|no nota kredit|贷记单号|红字发票号码|红字发票号"),
    "date": ("Date", "date|invoice date|order date|po date|delivery date|received date|date received|do date|grn date|tarikh|tarikh invois|tarikh terima|tarikh pesanan|tarikh hantar|日期|开票日期|订单日期|采购日期|送货日期|收货日期|入库日期"),
    "supplier": ("Supplier", "supplier|supplier name|vendor|vendor name|seller|pembekal|nama pembekal|供应商|供应商名称|厂商|厂家|卖方|销售方"),
    "customer": ("Customer", "customer|customer name|client|buyer|sold to|pelanggan|nama pelanggan|客户|客户名称"),
    "country": ("Country of origin", "country|country of origin|origin|coo|made in|negara|negara asal|原产国|原产地|产地"),
    "hs": ("HS code", "hs code|hs|hs no|tariff code|hs tariff code|customs code|kod hs|kod tarif|hs编码|海关编码|税则号|税号"),
    "paper": ("Origin paper", "origin paper|origin document|proof of origin|form d|supplier declaration|dokumen asal|原产地文件|原产地证明"),
    "parent": ("Product it goes into", "parent item|parent code|parent|finished good|finished goods code|fg code|assembly|assembly no|model|kod produk siap|成品编码|成品料号|母件|母件编码"),
    "to": ("Exported to", "export to|exported to|destination|eksport ke|出口到|出口国"),
    "labour": ("Labour", "labour|labour rm|labor|direct labour|buruh|人工"),
    "overhead": ("Overhead", "overhead|overhead rm|factory overhead|overhed|制造费用"),
    "other": ("Other cost", "other cost|other cost rm|other costs|kos lain|其他费用"),
    "profit": ("Profit", "profit|profit rm|untung|利润"),
    "fob": ("FOB price", "fob|fob rm|fob price|harga fob|fob价|离岸价"),
    "rule": ("Product rule checked on", "product rule checked on|rule checked on|产品特定规则核对日期"),
    "approved_on": ("Approved on", "approved on|approval date|批准日期"),
    "until": ("Approval valid until", "approval valid until|valid until|有效期至"),
}  # fmt: skip
#: Headings that hold one of the words above and mean something else.
_NOT = re.compile(r"\b(?:due|required|need|eta|expiry|promised|outstanding|balance|on hand|reorder|min|max|status|remarks?|catatan|akhir|baki)\b|到期|交期|备注|库存|余额")
_LABELS = {f: v[0] for f, v in FIELDS.items()}

UNITS = {
    alias: name
    for name, words in {
        "pc": "pc pcs piece pieces ea each unit units nos no biji keping buah unit(s) pce 个 件 只 支 片 台 颗 粒 PCS", "set": "set sets 套 组", "pair": "pair pairs pr prs pasang 对 双", "kg": "kg kgs kilo kilogram kilograms 公斤 千克", "g": "g gm gms gram grams 克",
        "t": "t mt ton tons tonne tonnes tan 吨", "m": "m mtr mtrs meter metre meters metres 米", "mm": "mm 毫米", "roll": "roll rolls rol gulung 卷", "box": "box boxes ctn ctns carton cartons kotak 箱 盒", "l": "l ltr litre liter litres liters 升", "bag": "bag bags beg 袋 包", "sheet": "sheet sheets sht helai 张", "dozen": "dz dozen dozens dozen(s) 打", "lot": "lot lots 批",
    }.items()
    for alias in words.lower().split()
}  # fmt: skip
_COUNTRY = {
    alias: code
    for code, words in {
        "CN": "cn|chn|china|p r china|prc|made in china|中国", "MY": "my|mys|malaysia|马来西亚", "SG": "sg|sgp|singapore|singapura|新加坡", "TH": "th|tha|thailand|泰国", "VN": "vn|vnm|vietnam|viet nam|越南", "ID": "id|idn|indonesia|印尼|印度尼西亚", "PH": "ph|phl|philippines|filipina|菲律宾", "BN": "bn|brn|brunei", "KH": "kh|khm|cambodia|kemboja|柬埔寨", "LA": "la|lao|laos|老挝", "MM": "mm|mmr|myanmar|缅甸",
        "TL": "tl|tls|timor leste", "JP": "jp|jpn|japan|jepun|日本", "KR": "kr|kor|korea|south korea|韩国", "TW": "tw|twn|taiwan|台湾", "HK": "hk|hkg|hong kong|香港", "IN": "in|ind|india|印度", "US": "us|usa|united states|美国", "DE": "de|deu|germany|jerman|德国", "GB": "gb|uk|gbr|united kingdom|英国", "IT": "it|ita|italy|意大利", "FR": "fr|fra|france|法国", "AU": "au|aus|australia|澳大利亚",
    }.items()
    for alias in words.split("|")
}  # fmt: skip
COUNTRIES: dict[str, str] = {}
for _alias, _code in _COUNTRY.items():
    if len(_alias) > 3 and _code not in COUNTRIES:
        COUNTRIES[_code] = _alias.title()
_CURRENCY = {"RM": "MYR", "MYR": "MYR", "USD": "USD", "US$": "USD", "SGD": "SGD", "S$": "SGD", "CNY": "CNY", "RMB": "CNY", "人民币": "CNY", "元": "CNY", "EUR": "EUR", "€": "EUR", "GBP": "GBP", "£": "GBP", "IDR": "IDR", "THB": "THB", "VND": "VND", "JPY": "JPY", "HKD": "HKD", "AUD": "AUD", "TWD": "TWD", "RINGGIT": "MYR"}
_CUR_WORD = re.compile(r"US\$|S\$|€|£|人民币|元(?![a-z])|(?<![A-Za-z])(?:RM|MYR|USD|SGD|CNY|RMB|EUR|GBP|IDR|THB|VND|JPY|HKD|AUD|TWD|RINGGIT)(?![A-Za-z])", re.I)
_CJK = re.compile(r"[\u4e00-\u9fff]")
_MALAY = re.compile(r"\b(?:tarikh|kuantiti|jumlah|harga|pembekal|pesanan|invois|keterangan|kod|barang|penghantaran|pelanggan|cukai)\b", re.I)


# -- words ------------------------------------------------------------------------------


@lru_cache(maxsize=20_000)
def words(text: str) -> str:
    """A heading as plain words: no brackets, no marks, "No." and "#" as ``no``, and the parts of UnitPrice apart."""
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t).replace("#", " no ").replace("%", " percent ")
    t = _CUR_WORD.sub(" ", t) if re.search(r"[(\[/,]|\b(?:RM|USD|CNY|MYR)$", t) else t
    return " ".join(re.sub(r"[\W_]+", " ", t.lower()).split())


def has(phrase: str, text: str) -> bool:
    return phrase in text if _CJK.search(phrase) else re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def squeeze(text: str) -> str:
    """A number of a document without its spaces and marks: PO-2601, PO 2601 and po2601 are one."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()


@lru_cache(maxsize=100_000)
def code_key(text: str) -> str:
    """An item code to compare: letters without case and all dashes alike. MOT-16 and MOT16 stay two."""
    t = re.sub(r"[\u2010-\u2015\u2212\uff0d]", "-", unicodedata.normalize("NFKC", text))
    return re.sub(r"\s+", "", t).casefold()


@lru_cache(maxsize=100_000)
def what_key(text: str) -> str:
    return " ".join(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()).split())


@lru_cache(maxsize=20_000)
def name_key(name: str) -> str:
    """A company to compare: without what stands in brackets and without Sdn Bhd and the like."""
    return gather_clean._name_key(re.sub(r"[(\[（【][^)\]）】]*[)\]）】]", " ", name))


@lru_cache(maxsize=2_000)
def unit_key(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower().strip(" .")
    return UNITS.get(t, t)


def currency_in(text: str) -> str:
    """The one currency a text names, or nothing when it names none or two. A bare $ or ¥ is not one: it can be several."""
    found = {_CURRENCY[m.upper()] for m in _CUR_WORD.findall(text)}
    return found.pop() if len(found) == 1 else ""


def country(text: str) -> str:
    return _COUNTRY.get(" ".join(re.sub(r"[\W_]+", " ", text.lower()).split()), "")


_CLEAN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def decimal(text: Any) -> Decimal | None:
    """The exact amount, or nothing. Text of a number column is clean already; other text goes through the reader of amounts."""
    return _decimal(str(text)) if text else None


@lru_cache(maxsize=200_000)
def _decimal(text: str) -> Decimal | None:
    t = text.strip()
    try:
        if _CLEAN_NUMBER.fullmatch(t):
            return Decimal(t)
        found = gather_clean.money(t)
        return found.value(False) if found else None
    except InvalidOperation:
        return None


def plain(value: Decimal) -> str:
    t = format(value, "f")
    return t.rstrip("0").rstrip(".") if "." in t else t


# -- columns ----------------------------------------------------------------------------


def _fits(label: str) -> list[tuple[float, str]]:
    text = words(label)
    out = []
    for field, (_, known) in FIELDS.items():
        best = 0.0
        for phrase in known.split("|"):
            if text == phrase:
                best = max(best, 200 + len(phrase))
            elif has(phrase, text) and not _NOT.search(text):
                best = max(best, (12 if _CJK.search(phrase) else 0) + len(phrase) + 20 * len(phrase) / len(text))
        if best:
            out.append((best, field))
    return out


def columns_of(labels: Sequence[str], types: Sequence[str], rows: Sequence[Sequence[str]]) -> dict[str, int]:
    """Which column is what. Each column is one thing at most, and what no word points to is left out."""
    scores = []
    for i, label in enumerate(labels):
        if label == gather_read.PDF_PAGE or words(label) in {"no", "bil", "s n", "sl no", "line", "line no", "序号", "row"}:
            continue
        if re.fullmatch(r"unit", words(label)) and types[i] == "number":  # "Unit (RM)" over amounts is the price
            scores.append((250.0, -i, "price"))
            continue
        scores += [(s, -i, f) for s, f in _fits(label)]
    out: dict[str, int] = {}
    for _, i, field in sorted(scores, reverse=True):
        if field not in out and -i not in out.values():
            out[field] = -i
    if "item" in out and "parent" not in out and ("per" in out or "country" in out or not {"price", "amount"} & set(out)) and words(labels[out["item"]]) in {"product code", "kod produk", "产品编码"}:
        # Product code beside Part no: the first is the product, the second the part in it.
        rest = [(s, -i, "item") for i, label in enumerate(labels) if i not in out.values() for s, f in _fits(label) if f == "item"]
        if rest:
            out["parent"], out["item"] = out["item"], -max(rest)[1]
    if "item" not in out and "what" in out and words(labels[out["what"]]) in {"item", "product", "material", "barang"}:
        cells = [r[out["what"]] for r in rows[:200] if r[out["what"]]]
        if cells and sum(1 for c in cells if " " not in c and re.search(r"\d", c)) > 0.7 * len(cells):
            out["item"] = out.pop("what")  # a column "Item" full of MOT-16 is the code
    if "item" not in out and "what" in out:  # "Item" beside "Description" is the code
        code = next((i for i, label in enumerate(labels) if i not in out.values() and words(label) in {"item", "product", "material", "barang", "产品", "物料"}), None)
        out |= {} if code is None else {"item": code}
    return out


# -- what stands at the head and the foot of a document ----------------------------------------

_ID = r"([A-Za-z]{0,6}[ ]?\d[A-Za-z0-9/_.\-]{0,29}|[A-Za-z][A-Za-z0-9/_.\-]*\d[A-Za-z0-9/_.\-]*)"
_GAP = r"\s*(?:no\b\.?|number\b|num\b|ref\b\.?|#|号码|号|编号)?\s*[:：|#.\s]*"
_NO = {
    "invoice": re.compile(rf"(?:\b(?:tax |commercial |sales )?inv(?:oice)?\b|\bno\.? inv(?:ois|oice)\b|\binvois\b|\bbill no\b|发票)(?! date){_GAP}{_ID}", re.I),
    "credit": re.compile(rf"(?:\bcredit (?:note|memo)\b|\bnota kredit\b|\bCN\b(?= ?(?:no|:|#))|贷记单|红字发票){_GAP}{_ID}", re.I),
    "do": re.compile(rf"(?:\bdelivery (?:order|note)\b|\bd\.?/?o\.?(?= ?(?:no|number|ref|[:#|]|do[- ]?\d|\d))|\bgrn\b|\bno\.? (?:do|penghantaran)\b|送货单|交货单|出货单|收货单|入库单){_GAP}{_ID}", re.I),
    "po": re.compile(rf"(?:\b(?:your |our |customer )?p\.?/?o\.?(?! ?box)(?= ?(?:no|number|ref|[:#|]|po[- ]?\d|\d))|\bpurchase order\b|(?<!delivery )(?<!penghantaran )\border (?=no|number|ref|#|:)|\byour order(?= ?[:#])|\bno\.? pesanan\b|\bpesanan belian\b|采购单|采购订单|订单|合同){_GAP}{_ID}", re.I),
}  # fmt: skip
_MORE_IDS = re.compile(rf"\s*(?:,|&|/|;|、|\band\b|\bdan\b|和)\s*{_ID}")
_DATE = re.compile(r"(?:\b(?:invoice |order |delivery |credit note )?date\b|\btarikh(?: \w+)?\b|日期)\s*[:：|.\s]*([^|\n]{6,24})", re.I)
_DUE = re.compile(r"\b(?:due|expiry|required|payment)\b|akhir|到期", re.I)
_SELLER = re.compile(r"(?:\b(?:supplier|vendor|seller|sold by|pembekal|penjual)(?: name)?\b|供应商|销售方|卖方|销方)\s*(?:名称)?\s*[:：|]\s*([^|\n]{3,80})|^(?:supplier|vendor|seller|pembekal|供应商|销售方|卖方)\s+([^|\n]{3,80})", re.I | re.M)
BESIDE = "it stands beside the word for supplier"
_BUYER = re.compile(r"\b(?:bill(?:ed)? to|sold to|ship to|deliver(?:ed)? to|customer|buyer|attention|attn|kepada|pelanggan)\b|购买方|买方|客户|收货", re.I)
_FORM = re.compile(r"\b(?:sdn\.? ?bhd|berhad|bhd|plt|pte|ltd|limited|enterprise|trading|co\.|corp|inc|gmbh|industries|industrial|manufacturing)\b|公司|厂|商行|集团", re.I)
_TITLES: list[tuple[str, str, re.Pattern[str]]] = [
    (UNSURE, "a proforma, a quotation or a statement, and not a bill", re.compile(r"pro-?\s?forma(?: invoice)?|quotation|sebut ?harga|statement of account|penyata akaun|形式发票|报价单|对账单", re.I)),
    (CREDIT, "a credit note", re.compile(r"credit (?:note|memo)|nota kredit|贷记单|红字", re.I)), (PARTS, "a parts list", re.compile(r"bill of materials?|\bbom\b|parts? list|senarai bahan|物料清单", re.I)), (PRICES, "a price list", re.compile(r"price ?list|senarai harga|价格表|价目表", re.I)),
    (DELIVERY, "a delivery", re.compile(r"delivery (?:order|note)s?|deliver(?:y|ies)\b|goods? (?:received?|receipts?)(?: note)?|\bgrn\b|packing list|\bnota (?:hantaran|serahan)|pe[nr]\w* penghantaran|pesanan penghantaran|penerimaan(?: barang)?|送货单|交货单|出货单|收货单|入库单|收货", re.I)),
    (ORDER, "an order", re.compile(r"purchase orders?|pesanan (?:belian|pembelian)|\borders?\b|\bpo\b(?!-?\d)|pesanan|采购订?单|订购单|订单", re.I)), (INVOICE, "an invoice", re.compile(r"(?:tax |commercial |sales |e-)?invoices?\b|\binvois\b|\bbills?\b|\bbil\b|发票", re.I)),
]  # fmt: skip
_TAX = r"(?:\b(?:sst|gst|vat)\b(?!-?\d)|service tax|sales tax|\btax\b|cukai|税额|增值税|销售税|服务税)"
_WHOLE = r"(?:\btotals?\b|\bjumlah\b|\bamount (?:due|payable)\b|\bbalance due\b|合计|总计|总额|总金额|应付)"
#: What a line under the table is, by its words. The first that fits counts.
_SUMS: list[tuple[str, re.Pattern[str]]] = [
    ("", re.compile(r"\btaxable\b|\bsubject to\b|\bexempt|\bif paid\b|\bwithin \d+ days\b|\bearly (?:payment|settlement)|\bprompt payment|\bsettlement discount|jika dibayar|提前付款", re.I)),  # says something about the sums and is none
    ("subtotal", re.compile(rf"sub[- ]?total|{_WHOLE}[^\d]*\b(?:before|excl\w*|without|sebelum|tidak termasuk)\b|(?:before|excl\w*) (?:tax|sst|gst|vat)|jumlah kecil|小计|不含税", re.I)),
    ("best", re.compile(rf"{_WHOLE}[^\d]*(?:\bincl\w*|\bwith (?:tax|sst|gst)|\bafter (?:tax|sst|gst)|termasuk)|价税合计", re.I)),
    ("total", re.compile(rf"{_WHOLE}[^\d]*\b(?:after|less|selepas)\b", re.I)),
    ("tax", re.compile(_TAX, re.I)),
    ("discount", re.compile(r"discount|\brebate\b|diskaun|折扣|优惠", re.I)), ("rounding", re.compile(r"rounding|pembundaran|舍入", re.I)),
    ("extra", re.compile(r"freight|transport|delivery|handling|insurance|surcharge|\bcharges?\b|\bfees?\b|courier|postage|shipping|packing|packaging|pengangkutan|penghantaran|\bcaj\b|insurans|运费|手续费|包装费|保险费|服务费|附加费", re.I)),
    ("best", re.compile(r"grand total|total (?:amount )?(?:due|payable)|amount (?:due|payable)|invoice total|net total|jumlah (?:besar|keseluruhan|perlu dibayar|bayaran)|应付|总计|总金额|合计金额", re.I)),
    ("total", re.compile(r"\btotal\b|\bjumlah\b|合计|总额", re.I)),
]  # fmt: skip
_AMOUNT = r"-?\(?-?\d[\d,.]*\)?-?"
_SIGNS = r"RM|MYR|USD|US\$|SGD|S\$|CNY|RMB|EUR|GBP|IDR|THB|VND|JPY|HKD|AUD|TWD|[$€£¥￥]"
_LAST = re.compile(rf"((?:{_SIGNS})?\s?{_AMOUNT})\s*(?:RM|MYR|USD|SGD|CNY|RMB|EUR|GBP|IDR|THB|VND|JPY|HKD|AUD|TWD|元)?\s*\)?\s*$", re.I)
_PAIR = re.compile(rf"(?<![A-Za-z])(RM|MYR|USD|US\$|SGD|S\$|CNY|RMB|EUR|GBP|IDR|THB|VND|JPY|HKD|AUD|TWD|€|£)\s?({_AMOUNT})|({_AMOUNT})\s?(RM|MYR|USD|SGD|CNY|RMB|EUR|GBP|IDR|THB|VND|JPY|HKD|AUD|TWD)(?![A-Za-z])", re.I)
#: A total that only says what the sum is worth in other money.
_ASIDE = re.compile(r"equivalent|equiv\b|approx|for (?:your )?(?:reference|information)|exchange rate|setara|bersamaan|约合|折合|相当于|汇率", re.I)
#: Money from before that some suppliers write above the last total.
OLD_DEBT = re.compile(r"previous|brought forward|\bb/?f\b|outstanding|opening balance|last (?:bill|invoice)|baki|tertunggak|上期|前欠|结欠", re.I)
_PLAIN_NUMBER = re.compile(r"(?<![\w.,%-])\d[\d,.]*(?![\w%]|\s*%)")
_RATE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")


def _sum_kind(line: str) -> str:
    """What a line says about the sums, or nothing. A row of an item is none, whatever its words: Transport bracket 5 pc 10.00 50.00."""
    kind = next((k for k, find in _SUMS if find.search(line)), "")
    if not kind or not re.match(r"\W*(?:[A-Za-z\u4e00-\u9fff]|\d{1,2}(?:\.\d+)?\s*%)", line):
        return ""
    numbers = len(_PLAIN_NUMBER.findall(_PAIR.sub(lambda m: " " + (m[2] or m[3]), line)))
    if kind in {"total", "best", "subtotal"}:
        return kind
    if numbers > 1 and not (numbers == 2 and re.search(r"(?:\bon\b|\bof\b|@|\bx\b|\batas\b|%)[^\d%]*\d", line, re.I)):
        return ""
    return "" if kind == "tax" and re.search(r"\b(?:no|reg|id)\b", line, re.I) else kind


def _numbers(kind: str, text: str) -> list[str]:
    out: list[str] = []
    for m in _NO[kind].finditer(text):
        got = [m[1]]
        at = m.end()
        while more := _MORE_IDS.match(text, at):
            got.append(more[1])
            at = more.end()
        for one in got:
            one = " ".join(one.split()).strip(" .-/")
            if len(one) >= 2 and gather_clean.day(one) is None and one.casefold() not in {o.casefold() for o in out}:
                out.append(one)
    return out


def facts(text: str, *, scan: bool, digits: bool = False) -> dict[str, Any]:
    """Numbers, day, supplier, currency and sums from the words around a table. ``digits``: a total may stand without cents, as in a sheet."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    out: dict[str, Any] = {k: _numbers(k, text) for k in _NO}
    for m in _DATE.finditer(text):
        before = text[max(0, m.start() - 14) : m.start(1)]
        parts = m[1].split()
        found = next((d for n in (4, 3, 2, 1) if (d := gather_clean.day(" ".join(parts[:n]).strip(" .,;"))) and d.value(True)), None)
        if found and not _DUE.search(before):
            when = found.value(True)
            assert when is not None
            out["date"] = when.date().isoformat()
            break
    out |= _seller(lines, page=not digits)
    said = re.search(r"(?:\bcurrency\b|\bmata ?wang\b|币种|币别|货币)\s*[:：|]?\s*([^|\n]{1,20})", text, re.I)
    named = currency_in(said[1]) if said else ""
    sums: dict[str, tuple[Decimal, str]] = {}
    several: dict[str, list[list[str]]] = {"extras": [], "taxes": [], "others": []}
    totals: list[list[Any]] = []
    done: set[str] = set()
    for line in lines:
        kind = _sum_kind(line)
        m = _LAST.search(line)
        if not m or not re.match(r"\W*(?:[A-Za-z\u4e00-\u9fff]|\d{1,2}(?:\.\d+)?\s*%)", line) or line in done:
            continue
        if not (digits or re.search(r"[.,]\d\d\b", m[1]) or _CUR_WORD.search(m[1]) or re.search(r"[$¥￥]", m[1])):
            continue
        value = decimal(re.sub(r"[¥￥]", "", m[1]).strip().rstrip(")") if m[1].count(")") > m[1].count("(") else re.sub(r"[¥￥]", "", m[1]))
        if value is None:
            continue
        done.add(line)  # the foot of the first page often stands on the second one too
        label = re.sub(rf"(?:{_SIGNS})\s*$", "", line[: m.start(1)].strip(" :：|"), flags=re.I).strip(" :：|(")
        if not kind:
            if len(_PLAIN_NUMBER.findall(line)) == 1 and label and len(label.split()) <= 7 and not any(find.search(line) for _, find in _SUMS):
                several["others"].append([label, plain(value)])
            continue
        if kind in {"total", "best"}:
            pairs = [(_CURRENCY[(p[1] or p[4]).upper()], v) for p in _PAIR.finditer(line) if (v := decimal(p[2] or p[3])) is not None]
            for n, (c, v) in enumerate(pairs if len({c for c, _ in pairs}) > 1 else [(currency_in(line), value)]):
                totals.append([plain(v), c, bool(n or _ASIDE.search(line)), kind == "best"])
            continue
        if kind in {"tax", "extra"}:
            rate = _RATE.search(line)
            several["taxes" if kind == "tax" else "extras"].append([rate[1] if rate and kind == "tax" else label, plain(value)] if kind == "extra" or rate else ["", plain(value)])
        if kind in {"extra", "discount", "rounding"} and kind in sums:
            value += sums[kind][0]
        sums[kind] = (value, line)
    out |= {k: plain(v) for k, (v, _) in sums.items()} | several
    out["totals"], out["named"] = totals, named
    out |= dict(zip(("total", "total_currency"), _pick_total(totals, named), strict=True))
    out["currency"] = named or out["total_currency"] or currency_in(text)
    out["scan"] = scan
    return out


def _pick_total(totals: Sequence[Sequence[Any]], currency: str) -> tuple[str, str]:
    """The total to hold the lines against, and its currency. One in the currency of the lines goes before one that only says what that is
    worth in other money, a grand total before others, and the last before the first."""
    mine = [t for t in totals if not t[2]] or list(totals)
    mine = [t for t in mine if currency and t[1] == currency] or [t for t in mine if not t[1]] or mine if currency else mine
    if not mine:
        return "", ""
    best = [t for t in mine if t[3]] or mine
    return best[-1][0], best[-1][1]


def _seller(lines: Sequence[str], page: bool) -> dict[str, str]:
    if m := _SELLER.search("\n".join(lines)):
        return {"supplier": (m[1] or m[2]).strip(), "supplier_why": BESIDE}
    for n, line in enumerate(lines[:12]):
        bare = line.split(" | ")[0].strip()
        if buyer := _BUYER.search(bare):  # what comes after it is the one who pays
            bare = bare[: buyer.start()].strip(" .,;")
            if not _FORM.search(bare):
                break
        if any(find.search(bare) and len(bare) < 40 for _, _, find in _TITLES) or len(bare) > 90 or re.match(r"[\d\W]*$", bare):
            continue
        if _FORM.search(bare):
            return {"supplier": re.split(r"\. ", bare)[0].strip(), "supplier_why": "it is the first company named on the page"}
        if page and n == 0 and len(bare.split()) <= 8 and not any(find.search(bare) for _, find in _SUMS[1:]) and not re.search(r"\d{3}", bare) and ":" not in bare:
            return {"supplier": bare, "supplier_why": "it is the first line of the page"}
    return {}


def _kind(name: str, title: str, text: str, columns: Mapping[str, int], labels: Sequence[str]) -> tuple[str, str]:
    """(what it is, why). Not sure is an answer."""
    have, shown = set(columns), lambda *f: " and ".join(f'"{labels[columns[x]]}"' for x in f if x in columns)
    if {"labour", "overhead", "fob"} <= have:
        return PRODUCTS, "It has columns for labour, overhead and FOB."
    if {"parent", "country", "supplier"} <= have and not have & {"qty", "per", "invoice"}:
        return APPROVED, "It names a product, its parts, and where each came from."
    if "parent" in have and ("per" in have or "qty" in have) and not have & {"po", "invoice", "do", "price", "amount"}:
        return PARTS, f"It has the columns {shown('parent', 'per', 'qty')}, so it says what goes into a product."
    if "customer" in have and "supplier" not in have and have & {"po", "price", "amount"}:
        return UNSURE, f"It has a column {shown('customer')}, so these look like sales to your customers and not purchases."
    points: Counter[str] = Counter()
    why: dict[str, str] = {}

    def add(kind: str, n: float, reason: str) -> None:
        if n > points[kind] or kind not in why:
            why[kind] = reason
        points[kind] += n  # type: ignore[assignment]

    for line in [x.strip() for x in text.split("\n")[:14]]:
        for kind, word, find in _TITLES:
            m = find.match(re.sub(r"^[\W_]+", "", line))
            rest = re.sub(r"^[\W_]+", "", line)[m.end() :].strip() if m else ""
            if m and len(line) < 70 and (not rest or not re.match(r"(?:no|number|date|ref|to|address|号|日期|:|：|\|)", rest, re.I)) and (kind != UNSURE or not rest or re.match(r"[\W\d]|no", rest, re.I)):
                if kind == UNSURE:
                    return UNSURE, f'It says "{m[0].strip()}", so it is {word}.'
                add(kind, 4 if not rest else 3, f'It says "{m[0].strip()}" at the top.')
                break
    for where, words_ in (("The name of the file says", PurePosixPath(name).stem), ("The name of the sheet says", title)):
        spoken = re.sub(r"[_\-]+", " ", words_)
        for kind, word, find in _TITLES:
            if m := find.search(spoken):
                if kind == UNSURE and not points:
                    return UNSURE, f'{where} "{m[0].strip()}", so it is {word}.'
                add(kind, 1.5, f'{where} "{m[0].strip()}".')
                break
    if "credit" in have:
        add(CREDIT, 4, f"It has the column {shown('credit')}.")
    if "got" in have or ("do" in have and not have & {"price", "amount", "invoice"}):
        add(DELIVERY, 2.5, f"It has the column {shown('got') or shown('do')}.")
    if "invoice" in have and "got" not in have:
        add(INVOICE, 2.5, f"It has the column {shown('invoice')}.")
    if {"po", "price"} <= have and not have & {"invoice", "do", "got"}:
        add(ORDER, 1.5, f"It has the columns {shown('po', 'price')} and no number of an invoice.")
    if "per" in have:
        add(PARTS, 2, f"It has the column {shown('per')}.")
    if "price" in have and not have & {"qty", "got", "amount", "po", "invoice"}:
        add(PRICES, 1.5, "It has prices and no quantities.")
    if not points:
        return UNSURE, "No word in it says what it is."
    (best, n), *rest = points.most_common(2)
    if rest and rest[0][1] == n:
        return UNSURE, f"It could be {_say(best)} or {_say(rest[0][0])}."
    return best, why[best]


def _say(kind: str) -> str:
    return next(w for k, w, _ in _TITLES if k == kind) if any(k == kind for k, _, _ in _TITLES) else KINDS[kind].lower()


# -- lines --------------------------------------------------------------------------------------

_DOWN = ("po", "do", "invoice", "credit", "date", "supplier", "currency", "parent")  # written once for a group of rows, and empty under it
_HEADS = ("po", "invoice", "do", "credit", "parent", "supplier")  # those of them that say which group a row belongs to
_AMOUNTS = ("qty", "got", "rejected", "per", "price", "amount", "gross", "tax", "rate", "labour", "overhead", "other", "profit", "fob")
_COPY = ("item", "alt", "what", "unit", "po", "do", "invoice", "credit", "date", "supplier", "hs", "paper", "parent", "to", "rule", "approved_on", "until")


def _down(columns: Mapping[str, int], rows: list[list[str]]) -> tuple[list[list[str]], list[str], set[int]]:
    """Fills an order number that is written once for its group, as in merged cells. A row belongs to the group above it only when all that
    names a group is empty on it. A row that names an invoice or a supplier of its own and no order just has none, and is left so.
    (rows, what to say, the rows that were filled)"""
    heads = [f for f in _HEADS if f in columns and rows and rows[0][columns[f]]]
    blank = [f for f in heads if any(not r[columns[f]] for r in rows)]
    if not blank:
        return rows, [], set()
    named = [tuple(r[columns[f]] for f in heads) for r in rows]
    # Two rows under each other with the same names: this list writes them on every row, so an empty one is missing and not grouped.
    grouped = any(not any(n) for n in named) and not any(a == b and any(a) for a, b in zip(named, named[1:], strict=False)) and all(any(r[columns[f]] for f in columns if f not in _DOWN) for r in rows)
    fill = [f for f in _DOWN if f in columns and rows[0][columns[f]] and any(not r[columns[f]] for r in rows)]
    out, filled, last = [], set(), dict.fromkeys(fill, "")
    missing: Counter[str] = Counter()
    for n, (r, names) in enumerate(zip(rows, named, strict=True)):
        r = list(r)
        if any(names) or not grouped:
            last = {f: r[columns[f]] for f in fill}
            missing.update(f for f in blank if not r[columns[f]])
        else:
            for f in fill:
                r[columns[f]] = r[columns[f]] or last[f]
            filled.add(n)
        out.append(r)
    key = next(f for f in _HEADS if f in blank)
    told = [f"{_LABELS[key]} is written once for each group, so it was filled in for the rows under it."] if filled else []
    told += [f"{_LABELS[f]} is empty on {n} {'row' if n == 1 else 'rows'}. It was left empty and not taken from the row above." for f, n in missing.items()]
    return out, told, filled


_DOT3, _DOTTED = re.compile(r"-?[1-9]\d{0,2}\.\d{3}"), re.compile(r"-?\d*\.(?:\d{1,2}|\d{4,})")
_ONE_KIND = re.compile(r"-?[1-9]\d{3,5}")


def _thousands(t: gather_clean.Table, rows: list[list[str]], columns: Mapping[str, int]) -> tuple[list[list[str]], dict[int, re.Pattern[str]], list[str]]:
    """1.500 in a column by itself is one and a half or fifteen hundred, and so is 1,500. The other columns of the table say which: with 2,60
    beside it the comma is the decimal sign, so 1.500 is 1500. When no column says it, the sums of the lines do.
    (rows, the columns that stay open with what is open in them, what to say)"""
    numbers = [i for i, kind in enumerate(t.types) if kind == "number"]
    comma = {i for i in numbers if any(r == f"{t.labels[i]}: 1.234,56 read as 1234.56" for r in t.rules)}
    point = {i for i in numbers if i not in comma and any(_DOTTED.fullmatch(r[i]) for r in rows)}
    mine = [i for f, i in columns.items() if f in {"qty", "got", "rejected", "price", "amount", "gross", "tax"} and i in numbers and i not in comma | point]
    dots = {i for i in mine if any(_DOT3.fullmatch(r[i]) for r in rows)}  # read as a decimal, may be thousands
    commas = {i for i in mine if i not in dots and comma and f"{t.labels[i]}: thousands marks taken off" in t.rules and any(_ONE_KIND.fullmatch(r[i]) for r in rows)}  # read as thousands, may be a decimal
    if not dots | commas:
        return rows, {}, []

    def other(v: str, i: int) -> str:
        if i in dots and _DOT3.fullmatch(v):
            return plain(Decimal(v) * 1000)
        return plain(Decimal(v) / 1000) if i in commas and _ONE_KIND.fullmatch(v) else v

    q, p, a = (columns.get(f, -1) for f in ("qty", "price", "amount"))
    votes: Counter[str] = Counter()
    if min(q, p, a) >= 0:
        for r in rows:
            cells = [(r[i], other(r[i], i)) for i in (q, p, a)]
            if all(v for v, _ in cells) and any(v != w for v, w in cells):
                fits = [abs((decimal(x) or 0) * (decimal(y) or 0) - (decimal(z) or 0)) < Decimal("0.01") for x, y, z in zip(*cells, strict=True)]
                votes.update(["other"] if fits == [False, True] else ["read"] if fits == [True, False] else [])
    names = ", ".join(t.labels[i] for i in sorted(dots | commas))
    said = next(iter(votes)) if len(votes) == 1 else "" if votes else "read" if point and not comma else "other" if comma and not point and not commas else ""
    if said == "read":
        return rows, {}, []
    if said:
        return [[other(v, i) for i, v in enumerate(r)] for r in rows], {}, [f"{names}: the comma is the decimal sign in this file, so a number such as 1.500 was read as 1500 and 1,500 as 1.5."]
    return rows, {i: _DOT3 if i in dots else _ONE_KIND for i in dots | commas}, [f"{names}: a number such as {next(r[i] for i in sorted(dots | commas) for r in rows if other(r[i], i) != r[i])} can be a decimal or a thousand. Check how it was read."]


def _amount_and_unit(cell: str) -> tuple[str, str]:
    """``100 pcs`` is 100 and pcs."""
    if m := re.fullmatch(r"(-?[\d.,]+)\s*([^\d\s].{0,12})", cell):
        if unit_key(m[2]) in UNITS.values() and (v := decimal(m[1])) is not None:
            return plain(v), m[2]
    v = decimal(cell)
    return (plain(v), "") if v is not None else ("", "")


def _line(doc: Doc, row: Sequence[str], columns: Mapping[str, int], n: int, page: str, unsure: set[str]) -> Line | None:
    cell = {f: row[i][1:] if re.match(r"'[=+@-]", row[i]) else row[i] for f, i in columns.items() if i < len(row) and row[i]}
    line: Line = {f: cell[f] for f in _COPY if f in cell}
    for f in _AMOUNTS:
        if f in cell:
            line[f], unit = _amount_and_unit(cell[f])
            if not line[f]:
                del line[f]
                line.setdefault("unread", {})[f] = cell[f][:60]
            elif unit and not line.get("unit"):
                line["unit"] = unit
    if "discount" in cell:
        line["discount"] = cell["discount"] + ("%" if doc.get("percent") and re.fullmatch(r"-?\d+(?:\.\d+)?", cell["discount"]) else "")
    if doc.get("by"):
        line["by"] = doc["by"]
    if "tax_rate" in cell:
        line["tax_rate"] = cell["tax_rate"].replace("%", "").strip()
    if "currency" in cell:
        line["currency"] = _CURRENCY.get(cell["currency"].strip().upper(), "") or currency_in(cell["currency"]) or cell["currency"].strip().upper()[:12]
    if "country" in cell:
        line["country"] = country(cell["country"])
        if not line["country"]:
            del line["country"]
            line.setdefault("unread", {})["country"] = cell["country"][:60]
    if not (line.get("item") or line.get("what")) or not any(f in line for f in ("qty", "got", "per", "price", "amount", "hs", "unread")):
        if not any(f in line for f in ("price", "amount")):
            return None
    if flagged := [f for f in cell if unsure and file_tools._squeezed(cell[f]) in unsure]:
        line["unsure"] = flagged
    line["row"], line["id"] = n, f"{doc['id']}|{n}"
    if page:
        line["page"] = int(page)
    return line


_UNIT_WORD = re.compile("|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)), re.I)


def _three(cells: Sequence[str]) -> tuple[Decimal, Decimal, Decimal] | None:
    """Quantity, price and amount when the first two give the third, with the point as the decimal sign or, when that fails, the comma."""
    found = [gather_clean.money(c) for c in cells]
    for comma in (False, True):
        try:
            q, p, a = (m.value(comma) if m else Decimal(0) for m in found)
        except InvalidOperation:
            continue
        if q and p and abs(q * p - a) < Decimal("0.01"):
            return q, p, a
    return None


def _from_words(doc: Doc, text: str, page: int, unsure: set[str]) -> tuple[list[Line], int]:
    """Lines of a page whose table was not found: ``MOT-16 AC motor 500 pc 28.00 14,000.00``. Only taken when quantity times price
    gives the amount to the cent, or, for a delivery, when a number stands before a word for a unit. (lines, how many were not clear)"""
    out: list[Line] = []
    unclear = 0
    for n, raw in enumerate(text.split("\n"), 1):
        parts = re.sub(r"\s*\|\s*", " ", raw).split()
        said = _sum_kind(raw.replace("|", " ").strip())
        if said in {"total", "best", "subtotal"} or said and doc["kind"] != DELIVERY or len(parts) < 3:
            continue
        got: dict[str, str] = {}
        at = len(parts)
        if doc["kind"] in {DELIVERY}:
            if unit_key(parts[-1]) in UNITS.values() and (q := decimal(parts[-2])) is not None:
                got, at = {"got": plain(q), "unit": parts[-1]}, len(parts) - 2
        elif len(parts) >= 4 and (a := decimal(parts[-1])) is not None and decimal(parts[-2]) is not None:
            unit = parts[-3] if unit_key(parts[-3]) in UNITS.values() else ""
            three = [parts[-4 if unit else -3], parts[-2], parts[-1]]
            if fits := _three(three):
                q, p, a = fits
                got, at = {"qty": plain(q), "price": plain(p), "amount": plain(a), **({"unit": unit} if unit else {})}, len(parts) - (4 if unit else 3)
            elif decimal(three[0]) is not None and re.search(r"[.,]", parts[-1]):
                unclear += 1
        if not got or at < 1:
            continue
        head = parts[:at]
        if len(head) > 1 and re.fullmatch(r"\d{1,3}[.)]?", head[0]):
            head = head[1:]
        if len(head) > 1 and re.search(r"\d", head[0]) and re.search(r"[A-Za-z]", head[0]):
            got["item"], head = head[0], head[1:]
        if head:
            got["what"] = " ".join(head)
        line: Line = {**got, "row": n, "page": page, "id": f"{doc['id']}|w{page}.{n}"}
        if flagged := [f for f, v in got.items() if file_tools._squeezed(v) in unsure]:
            line["unsure"] = flagged
        out.append(line)
    return out, unclear


# -- documents -----------------------------------------------------------------------------------


def _new(file_id: str, name: str, at: str, how: str) -> Doc:
    return {"id": f"{file_id}|{at}", "file": file_id, "name": name, "place": "", "kind": UNSURE, "why": "", "how": how, "lang": "en", "number": "", "po": "", "pos": [], "do": "", "supplier": "", "supplier_why": "", "date": "", "currency": "", "total": "", "subtotal": "", "tax": "", "discount": "", "rounding": "", "extra": "", "total_currency": "", "extras": [], "taxes": [], "others": [], "lost": 0, "list": False, "labels": [], "columns": {}, "sample": [], "pages": [], "problems": [], "lines": []}


def _language(text: str) -> str:
    letters = re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]", text)
    if letters and sum(1 for w in letters if _CJK.match(w)) > 0.25 * len(letters):
        return "zh"
    return "ms" if len(set(m.lower() for m in _MALAY.findall(text))) >= 2 else "en"


def _take_facts(doc: Doc, text: str, scan: bool, digits: bool, unsure: set[str]) -> None:
    got = facts(text, scan=scan, digits=digits)
    kind = doc["kind"]
    doc["said"] = squeeze(text)[:6000]  # to find a supplier of the orders on the page, however it is written there
    numbers = {INVOICE: got["invoice"], CREDIT: got["credit"] or got["invoice"], DELIVERY: got["do"], ORDER: got["po"]}.get(kind, [])
    doc["number"] = numbers[0] if numbers else ""
    if kind != ORDER:
        doc["pos"] = got["po"]
        doc["po"] = got["po"][0] if len(got["po"]) == 1 else ""
        if len(got["po"]) > 1:
            doc["problems"].append(f"It names {len(got['po'])} orders: {', '.join(got['po'][:6])}. Each line is matched by its item.")
    if kind != DELIVERY and got["do"]:
        doc["do"] = got["do"][0] if len(got["do"]) == 1 else ""
    if kind == ORDER and got.get("supplier_why") != BESIDE:  # the head of an order is the name of the one who buys
        to = re.search(r"^(?:to|kepada|致)\b\s*[:：|]?\s*([^|\n]{3,80})", text, re.I | re.M)
        got["supplier"], got["supplier_why"] = (to[1].strip(), BESIDE) if to else ("", "")
    for k in ("supplier", "supplier_why", "date", "currency", "total", "total_currency", "subtotal", "tax", "discount", "rounding", "extra"):
        doc[k] = got.get(k, "")
    for k in ("extras", "taxes", "others"):
        doc[k] = got[k][:20]
    doc["_totals"], doc["_named"] = got["totals"], got["named"]
    if kind == CREDIT and got["invoice"]:
        doc["for_invoice"] = got["invoice"][0]
    doc["unsure"] = [k for k in ("number", "po", "date", "total") if doc[k] and unsure and file_tools._squeezed(str(doc[k])) in unsure]


def _is_items(columns: Mapping[str, int]) -> bool:
    have = set(columns)
    return bool(have & {"item", "what"}) and bool(have & {"qty", "got", "per", "price", "amount"}) or {"parent", "country"} <= have or {"labour", "fob"} <= have


def documents(file_id: str, name: str, read: file_read.FileText, fixes: Mapping[str, Any] | None = None) -> list[Doc]:
    """The documents of one file. ``fixes``: {document id: {kind, columns, number, po, supplier, date, currency, total}} as a person put them right."""
    fixes = fixes or {}
    unsure = file_tools.unsure_in(read)
    tables = [t for t in read.tables if t.columns and not t.derived]
    if read.kind in {"pdf", "picture", "slides"}:
        out = _of_pages(file_id, name, read, tables, fixes, unsure)
    else:
        out = _of_sheets(file_id, name, read, tables, fixes, unsure)
    if not out:
        doc = _new(file_id, name, "whole", "scan" if any(p.how == "scan" for p in read.pages) else "text")
        doc["why"] = "No line with an item and an amount was found in it."
        out = [doc]
    quiet = r"Read from a picture of the page|.* is named in |.*this sheet holds \d+ tables" + ("|Page \\d+: there may be a table" if all(d["lines"] for d in out) else "")
    out[0]["problems"] = [*[p for p in file_tools.problems_of(read) if not re.match(quiet, p)], *out[0]["problems"]]
    return out


def _of_sheets(file_id: str, name: str, read: file_read.FileText, tables: Sequence[gather_clean.Table], fixes: Mapping[str, Any], unsure: set[str]) -> list[Doc]:
    sheets: dict[str, list[tuple[int, gather_clean.Table]]] = {}
    for n, t in enumerate(tables):
        sheets.setdefault(re.sub(r"_part\d+$", "", t.name), []).append((n, t))
    out = []
    for sheet, mine in sheets.items():
        maps = {n: columns_of(t.labels, t.types, t.rows) for n, t in mine}
        items = [(n, t) for n, t in mine if _is_items(maps[n]) or fixes.get(f"{file_id}|t{n}", {}).get("columns")]
        about = not items and len(mine) == 1 and {words(x) for x in mine[0][1].labels} == {"field", "value"}
        if not items and not about:  # nothing fits by its words: a person can still say which column is what
            items = [max(mine, key=lambda x: len(x[1].rows))]
        said = [read.text] if len(sheets) == 1 else []
        for n, t in mine:
            said += [s["text"].replace(" | ", ": ", 1) for s in t.skipped if s.get("text") and s["reason"] in {"title row", "total row", "note"}]
            if (n, t) not in items:
                said += [": ".join(x for x in t.labels if not re.fullmatch(r"col_\d+", x)), *(": ".join(filter(None, r)) for r in t.rows[:60])]
        text = "\n".join(x for x in said if x)
        if about:
            n, t = mine[0]
            doc = {**_new(file_id, name, f"t{n}", "text"), "kind": COMPANY, "why": "It has the columns Field and Value.", "labels": t.labels, "place": f"sheet {sheet.replace('_', ' ')}", "sample": t.rows[:3], "lines": [{"id": f"{file_id}|t{n}|{r}", "row": r, "what": row[0], "value": row[1]} for r, row in zip(t.at, t.rows, strict=False)]}
            out.append(_fixed(doc, fixes))
            continue
        for n, t in items:
            doc = _new(file_id, name, f"t{n}", "text")
            doc["place"] = "" if read.kind == "csv" else f"sheet {re.sub(r'_part[0-9]+$', '', t.name).replace('_', ' ')}"
            out.append(_from_table(doc, t, maps[n], text if len(items) == 1 or n == items[0][0] else "", fixes, unsure, name, sheet, None))
    return out


def _of_pages(file_id: str, name: str, read: file_read.FileText, tables: Sequence[gather_clean.Table], fixes: Mapping[str, Any], unsure: set[str]) -> list[Doc]:
    """One document for each number: a PDF with three invoices in it is three, and an invoice of three pages is one."""
    groups: list[tuple[str, list[file_read.Page]]] = []
    for p in read.pages:
        got = {k: _numbers(k, "\n".join(p.text.split("\n")[:25])) for k in _NO}
        no = squeeze((got["credit"] or got["invoice"] or got["do"] or got["po"] or [""])[0])
        if groups and (not no or no == groups[-1][0]):
            groups[-1][1].append(p)
        else:
            groups.append((no, [p]))
    out = []
    for _, pages in groups:
        numbers, text = {str(p.n) for p in pages}, "\n".join(p.text for p in pages)
        doc = _new(file_id, name, f"p{pages[0].n}", "scan" if any(p.how == "scan" for p in pages) else "text")
        doc["pages"] = [p.n for p in pages]
        doc["place"] = (pages[0].label if len(pages) == 1 else f"pages {pages[0].n} to {pages[-1].n}") if len(read.pages) > 1 else ""
        best: tuple[int, gather_clean.Table, dict[str, int]] | None = None
        more = 0
        for t in tables:
            on = t.columns.index(gather_read.PDF_PAGE) if gather_read.PDF_PAGE in t.columns else -1
            count = sum(1 for r in t.rows if on < 0 or r[on] in numbers)
            columns = columns_of(t.labels, t.types, t.rows)
            if count and _is_items(columns):
                more += 1
                if best is None or count > best[0]:
                    best = (count, t, columns)
        if best:
            made = _from_table(doc, best[1], best[2], text, fixes, unsure, name, "", numbers)
            if more > 1:
                made["lost"] += 1
                made["problems"].append("There is another table of items on these pages that was not used. Look at the page.")
            out.append(made)
            continue
        doc["kind"], doc["why"] = _kind(name, "", text, {}, [])
        doc["lang"] = _language(text)
        doc["kind"] = fixes.get(doc["id"], {}).get("kind") or doc["kind"]
        _take_facts(doc, text, doc["how"] == "scan", False, unsure)
        unclear = 0
        for p in pages:
            got_, n = _from_words(doc, p.text, p.n, unsure)
            doc["lines"] += got_
            unclear += n
        if doc["lines"]:
            doc["problems"].append("Its table was not clear, so its lines were taken from the words of the page. " + ("Each has a number before its unit." if doc["kind"] == DELIVERY else "For each, quantity times price gives the amount."))
        doc["lost"] += unclear
        _settle(doc, "")
        if unclear:
            doc["problems"].append(f"{unclear} lines hold amounts that could not be read as an item, a quantity and a price. They were left out. Look at the page.")
        if not doc["lines"]:
            doc["problems"].append("No line of items could be read. Send the Excel file, or a sharper picture.")
        out.append(_fixed(doc, fixes))
    return out


def _from_table(doc: Doc, t: gather_clean.Table, columns: dict[str, int], text: str, fixes: Mapping[str, Any], unsure: set[str], name: str, sheet: str, pages: set[str] | None) -> Doc:
    fix = fixes.get(doc["id"], {})
    on = t.columns.index(gather_read.PDF_PAGE) if gather_read.PDF_PAGE in t.columns else -1
    if fix.get("columns"):
        columns = {f: i for f, i in columns.items() if f not in fix["columns"] and i not in fix["columns"].values()} | {f: i for f, i in fix["columns"].items() if 0 <= i < len(t.labels)}
    doc["kind"], doc["why"] = _kind(name, sheet, text, columns, t.labels)
    if fix.get("kind"):
        doc["kind"], doc["why"] = fix["kind"], "You said so."
    kind = doc["kind"]
    if kind == PARTS and "per" not in columns and "qty" in columns:
        columns["per"] = columns.pop("qty")
    if kind == DELIVERY and "got" not in columns and "qty" in columns:
        columns["got"] = columns.pop("qty")
    if kind in {ORDER, INVOICE, CREDIT} and "qty" not in columns and "got" in columns:
        columns["qty"] = columns.pop("got")
    doc["lang"] = _language(text + "\n" + "\n".join(t.labels))
    doc["labels"], doc["columns"] = [x if x != gather_read.PDF_PAGE else "Page" for x in t.labels], columns
    whole = gather_clean.with_repeats(t)
    numbered = list(zip(whole.at or range(2, len(whole.rows) + 2), whole.rows, strict=False))
    if pages is not None and on >= 0:
        numbered = [(n, r) for n, r in numbered if r[on] in pages]
    rows, told, filled = _down(columns, [r for _, r in numbered])
    rows, open_, more = _thousands(t, rows, columns)
    told += more
    mine = "credit" if kind == CREDIT and "credit" in columns else "invoice"
    several = kind in {INVOICE, CREDIT} and mine in columns and len({r[columns[mine]] for r in rows}) > 1
    foot = {k: said for k, r in enumerate(rows) if (said := _foot(r, columns))} if kind in {ORDER, INVOICE, CREDIT} else {}
    if foot and not several:  # discount, tax and freight that stand in rows of the table are what stands under the lines
        if pages is None:
            text += "\n" + "\n".join(foot.values())
        keep = [k for k in range(len(rows)) if k not in foot]
        numbered, rows, filled = [numbered[k] for k in keep], [rows[k] for k in keep], {n for n, k in enumerate(keep) if k in filled}
    _take_facts(doc, text, doc["how"] == "scan", pages is None, unsure)
    if "discount" in columns:
        label_ = t.labels[columns["discount"]]
        doc["percent"] = re.search(r"%|percent|peratus|百分|率", label_, re.I) is not None or f"{label_}: 12% kept as 12" in t.rules
    if "price" in columns and (by := re.search(r"(?:\bper|/|每)\s*(1[, ]?000|100|千|百)(?![\d])", t.labels[columns["price"]], re.I)):
        doc["by"] = 100 if by[1] in {"100", "百"} else 1000
    doc["sample"] = [list(r) for r in rows[:4]]
    empty, seen = 0, dict[tuple[str, ...], int]()
    for k, ((n, _), row) in enumerate(zip(numbered, rows, strict=True)):
        line = _line(doc, row, columns, n, row[on] if on >= 0 else "", unsure)
        if line is None:
            empty += 1
            continue
        if k in filled:
            line["filled"] = True
        if open_:
            line["open"] = [f for f, i in columns.items() if i in open_ and open_[i].fullmatch(row[i])]
        if several and k in foot:
            line["foot"] = _sum_kind(foot[k])
        if seen.setdefault(tuple(row), n) != n:
            line["again"] = seen[tuple(row)]
        if line.get("discount") and "amount" in line and (net := _net_beside(line, row, columns, t.types)):
            line["amount"] = net
        doc["lines"].append(line)
    label = currency_in(" ".join(t.labels[columns[f]] for f in ("price", "amount") if f in columns))
    doc["currency"] = label or doc["currency"]
    _settle(doc, label)
    doc["problems"] += [*told, *(p for p in file_tools.notes_of(whole) if not (foot and p.startswith("The total on row")) and not re.search(r"is on more than one row|is blank on|more than one currency|repeat another row|repeated rows were left out|have only one value|was read as a decimal, not as thousands|Read from a picture|The printed ", p))]
    doc["problems"] += [q["ask"] for q in t.questions if "date" in columns and t.columns[columns["date"]] == q["column"]]
    if empty:
        doc["problems"].append(f"{empty} rows name no item with an amount and were left out.")
    if lost := Counter(f for x in doc["lines"] for f in x.get("unread", {})):
        doc["problems"].append("Could not be read, so left empty: " + ", ".join(f"{_LABELS[f].lower()} on {n} {'line' if n == 1 else 'lines'}" for f, n in lost.items()) + ".")
    doc["list"] = kind in {INVOICE, CREDIT} and mine in columns and len({x.get(mine) for x in doc["lines"]}) > 1
    if mine in columns and kind in {INVOICE, CREDIT} and not doc["list"] and doc["lines"]:
        doc["number"] = (doc["lines"][0].get(mine, "") if mine == "credit" else "") or doc["number"] or doc["lines"][0].get(mine, "")
    return _fixed(doc, fixes)


def _foot(row: Sequence[str], columns: Mapping[str, int]) -> str:
    """The words of a row that is no item: a name such as Discount, SST 8% or Freight with an amount, and neither quantity nor price."""
    cell = {f: row[i] for f, i in columns.items() if row[i]}
    much = cell.get("amount") or cell.get("gross")
    if not much or cell.keys() & {"qty", "got", "price", "per"}:
        return ""
    said = f"{cell.get('item', '')} {cell.get('what', '')} {much}".strip()
    return said if _sum_kind(said) or OLD_DEBT.search(said) else ""


def _net_beside(line: Line, row: Sequence[str], columns: Mapping[str, int], types: Sequence[str]) -> str:
    """The amount after the discount when it stands in a column that no word points to, beside the amount before it."""
    q, p, a, d = (decimal(line.get(f)) for f in ("qty", "price", "amount", "discount"))
    if not q or not p or not d or a is None or abs(q * p - a) >= Decimal("0.01"):
        return ""
    after = {q * p - abs(d), q * p * (100 - abs(d)) / 100}
    return next((plain(v) for i, v in ((i, decimal(row[i])) for i, kind in enumerate(types) if kind == "number" and i not in columns.values() and i < len(row)) if v is not None and any(abs(v - x) < Decimal("0.01") for x in after)), "")


def _settle(doc: Doc, label: str) -> None:
    """Which total counts, now that the lines are known: the one in their currency, or without a word for it the one they add up to."""
    totals, named = doc.pop("_totals", []), doc.pop("_named", "")
    if not totals:
        return
    of_lines = {x["currency"] for x in doc["lines"] if x.get("currency")}
    currency = label or named or (of_lines.pop() if len(of_lines) == 1 else "")
    if not currency and len({t[1] for t in totals}) > 1:
        amounts = [decimal(x.get("amount")) for x in doc["lines"]]
        whole = sum((a for a in amounts if a is not None), Decimal(0))
        currency = next((t[1] for t in totals if t[1] and Decimal(t[0]) == whole), "")
    doc["total"], doc["total_currency"] = _pick_total(totals, currency)
    doc["currency"] = currency or doc["total_currency"] or doc["currency"]


def _fixed(doc: Doc, fixes: Mapping[str, Any]) -> Doc:
    """What a person said about this document goes over what was read, and so do the cells they put right."""
    fix = fixes.get(doc["id"], {})
    for k in ("number", "po", "supplier", "date", "currency", "total"):
        if k in fix:
            doc[k] = fix[k]
            if k in {"total", "currency"}:  # they wrote it for this paper, so it is in the currency of this paper
                doc["total_currency"] = ""
            doc.setdefault("unsure", [])
            doc["unsure"] = [u for u in doc["unsure"] if u != k]
            if k == "po":
                doc["pos"] = [fix[k]] if fix[k] else []
            if k == "supplier":
                doc["supplier_why"] = "you wrote it"
    if fix.get("kind"):
        doc["kind"], doc["why"] = fix["kind"], "You said so."
    elif not doc["lines"] and doc["kind"] in {ORDER, DELIVERY, PARTS, PRICES}:  # an invoice without lines is a finding, the others are nothing
        doc["kind"], doc["why"] = UNSURE, "No line with an item and an amount was found in it."
    cells = fix.get("cells") or {}
    for line in doc["lines"]:
        for f, v in (cells.get(str(line["row"])) or {}).items():
            if v == "":
                line.pop(f, None)
            else:
                line[f] = v
            line["unsure"] = [u for u in line.get("unsure", []) if u != f]
            line["open"] = [u for u in line.get("open", []) if u != f]
            line.setdefault("yours", []).append(f)
    return doc


def where(doc: Mapping[str, Any], line: Mapping[str, Any]) -> str:
    """The place of a line, as a person would look for it."""
    parts = [f"page {line['page']}" if line.get("page") and len(doc.get("pages") or []) > 1 else "", doc["place"] if not line.get("page") else ""]
    row = f"line {line['row'] - 1}" if line.get("page") and "|w" not in line["id"] else "" if line.get("page") else f"row {line['row']}"
    return ", ".join(p for p in (*parts, row) if p)


def lines_of(docs: Iterable[Doc], *kinds: str) -> Iterable[tuple[Doc, Line]]:
    return ((d, x) for d in docs if d["kind"] in kinds for x in d["lines"])
