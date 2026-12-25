"""Hard cases of Match bills, each a few small invented files with the answer worked out by hand.

An adversary wrote the first 71. The ones after them try the same traps from another side. ``right`` is the money that the papers prove, by
currency: it is the total on the page and what may stand in a letter. ``look`` is what is shown under "To look at" and in no total. The rule
above all others: an honest supplier is never accused, so where ``right`` is empty no letter may be written.
"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Any

import pytest

from CortexOS.crew import bills_make, bills_match
from tests import crew_files_make as make
from tests.crew_bills_make import BILLS, CAME, ORDERS, docs, paper, stake

Files = dict[str, str | bytes]
CREDITS = "Credit note no,Invoice No,PO No,Supplier,Item code,Description,Qty,Unit,Unit price,Amount,Currency\n"
ONE = ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,RM\n"
BOLT = ORDERS + "PO-1,S One,A-1,Bolt,{},pc,{},RM\n"


def invoice(rows: list[str], sums: list[str], facts: tuple[str, ...] = ("Klang Polymer Sdn Bhd", "Invoice No: K-1", "Date: 14/11/2026", "PO No: PO-1"), title: str = "TAX INVOICE") -> bytes:
    return paper(title, list(facts), rows, sums)


#: (number, what it is, files, what is proven, what is to look at)
CASES: list[tuple[Any, ...]] = [
    ('01', 'three partial deliveries, 3 invoices ok', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,300,kg\nD2,PO-1,ABS-W,300,kg\nD3,PO-1,ABS-W,300,kg\n","invoices.csv": BILLS + "".join(f"K-{i},{i}/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,300,kg,6.00,1800.00,RM\n" for i in (1,2,3))}, {}),
    ('02', 'identical delivery rows no DO no (two trucks of 100)', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,200,pc,10.00,RM\n","deliveries.csv": "PO No,Item code,Qty received,Unit\nPO-1,A-1,100,pc\nPO-1,A-1,100,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,200,pc,10.00,2000.00,RM\n"}, {}),
    ('03', 'same DO two pallets of 100, identical rows', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,200,pc,10.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\nD1,PO-1,A-1,100,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,200,pc,10.00,2000.00,RM\n"}, {}),
    ('04', 'same item twice on one invoice, both came', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,200,pc,10.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\nD2,PO-1,A-1,100,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,10.00,1000.00,RM\nK-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,10.00,1000.00,RM\n"}, {}),
    ('05', 'order with the item on two identical schedule lines', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,10.00,RM\nPO-1,S One,A-1,Bolt,100,pc,10.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,200,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,200,pc,10.00,2000.00,RM\n"}, {}),
    ('06', 'split invoice overcharge on second', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,900,kg\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,450,kg,6.00,2700.00,RM\nK-2,2/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,450,kg,6.20,2790.00,RM\n"}, {'MYR': '90.00'}),
    ('07', 'credit note settles overbilling', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,800,kg\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\n","cn.pdf": invoice(["ABS-W ABS resin 100 kg 6.00 600.00"],["Total RM 600.00"],("Klang Polymer Sdn Bhd","Credit Note No: CN-1","Date: 20/12/2026","Invoice No: K-1"),"CREDIT NOTE")}, {}),
    ('08', 'SST line on PDF', {"orders.csv": ONE,"a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"],["Subtotal 5,400.00","SST 8% 432.00","Total RM 5,832.00"])}, {}),
    ('09', 'tax-inclusive amount column with tax col', {"orders.csv": ONE,"invoices.csv": "Invoice No,PO No,Supplier,Item code,Qty,Unit,Unit price,Tax,Amount,Currency\nK-1,PO-1,Klang Polymer,ABS-W,900,kg,6.00,432.00,5832.00,RM\n"}, {}),
    ('10', 'discount column amount', {"orders.csv": ORDERS + "PO-1,S One,A-2,Washer,100,pc,1.80,RM\n","invoices.csv": BILLS.replace("Amount","Discount,Amount") + "K-1,1/12/2026,PO-1,S One,A-2,Washer,100,pc,2.00,20.00,180.00,RM\n"}, {}),
    ('11', 'discount hidden: price raised, discount falsely 5%', {"orders.csv": ORDERS + "PO-1,S One,A-2,Washer,100,pc,1.80,RM\n","invoices.csv": BILLS.replace("Amount","Discount,Amount") + "K-1,1/12/2026,PO-1,S One,A-2,Washer,100,pc,2.00,10%,190.00,RM\n"}, {'MYR': '10.00'}),
    ('12', 'discounted line with a wrong amount, order same list price', {"orders.csv": ORDERS + "PO-1,S One,A-2,Washer,100,pc,2.00,RM\n","invoices.csv": BILLS.replace("Amount","Discount,Amount") + "K-1,1/12/2026,PO-1,S One,A-2,Washer,100,pc,2.00,10%,200.00,RM\n"}, {'MYR': '20.00'}),
    ('13', 'freight line in list, no order for it', {"orders.csv": ONE,"invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\nK-1,1/12/2026,PO-1,Klang Polymer,,Freight charge,1,lot,80.00,80.00,RM\n"}, {'MYR': '80.00'}),
    ('14', 'freight under the table PDF', {"orders.csv": ONE,"a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"],["Freight 80.00","Total RM 5,480.00"])}, {'MYR': '80.00'}),
    ('15', 'rounding to half cent', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,333,pc,0.335,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,333,pc,0.335,111.56,RM\n"}, {}),
    ('16', 'unit change box/pc not compared', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,1000,pc,0.10,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,box,10.00,100.00,RM\n"}, {}),
    ('17', 'kg vs t (0.9 t @6000)', {"orders.csv": ONE,"invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,0.9,t,6000.00,5400.00,RM\n"}, {}),
    ('18', 'decimal comma file', {"orders.csv": "PO No;Supplier;Item code;Description;Qty;Unit;Unit price;Currency\nPO-1;S One;A-1;Bolt;1.500;pc;2,50;EUR\nPO-1;S One;A-2;Nut;100;pc;1,25;EUR\n","invoices.csv": "Invoice No;Invoice date;PO No;Supplier;Item code;Description;Qty;Unit;Unit price;Amount;Currency\nK-1;1/12/2026;PO-1;S One;A-1;Bolt;1.500;pc;2,60;3.900,00;EUR\nK-1;1/12/2026;PO-1;S One;A-2;Nut;100;pc;1,25;125,00;EUR\n"}, {'EUR': '150.00'}),
    ('19', 'thousands commas', {"orders.csv": ORDERS + 'PO-1,S One,A-1,Bolt,"12,500",pc,"1,200.50",RM\n',"invoices.csv": BILLS + 'K-1,1/12/2026,PO-1,S One,A-1,Bolt,"12,500",pc,"1,200.60","15,007,500.00",RM\n'}, {'MYR': '1250.00'}),
    ('20', 'leading zeros 00123 vs 123', {"orders.csv": ORDERS + "PO-1,S One,00123,Bolt,10,pc,1.00,RM\nPO-1,S One,123,Nut,10,pc,5.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,00123,Bolt,10,pc,1.00,10.00,RM\nK-1,1/12/2026,PO-1,S One,123,Nut,10,pc,5.00,50.00,RM\n"}, {}),
    ('21', 'zh headers', {"采购订单.csv": "采购单号,供应商,物料编码,品名,数量,单位,单价,币种\nPO-9,佛山电机,MOT-16,电机,500,个,28.00,CNY\n","发票.csv": "发票号码,采购单号,供应商,物料编码,品名,数量,单位,单价,金额,币种\nF-1,PO-9,佛山电机,MOT-16,电机,500,个,28.50,14250.00,CNY\n"}, {'CNY': '250.00'}),
    ('22', 'ms headers', {"pesanan belian.csv": "No pesanan,Pembekal,Kod barang,Keterangan,Kuantiti,Unit,Harga seunit\nPO-3,Syarikat Besi,B-1,Skru,100,biji,2.00\n","invois.csv": "No invois,Tarikh,No pesanan,Pembekal,Kod barang,Keterangan,Kuantiti,Unit,Harga seunit,Jumlah\nI-1,3/12/2026,PO-3,Syarikat Besi,B-1,Skru,120,biji,2.00,240.00\n"}, {'MYR': '40.00'}),
    ('23', 'blank PO in one row, item on one order', {"orders.csv": ONE+"PO-2,Klang Polymer,PP-1,PP resin,10,kg,5.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\nK-2,1/12/2026,,Klang Polymer,PP-1,PP resin,10,kg,5.50,55.00,RM\n"}, {'MYR': '5.00'}),
    ('24', 'blank PO + blank supplier, not filled down', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S Two,A-1,Bolt,10,pc,2.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-2,2/12/2026,,,A-1,Bolt,10,pc,2.00,20.00,RM\n"}, {}),
    ('25', 'MM/DD dates', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,800,kg\n","invoices.csv": BILLS + "K-2,12/25/2026,PO-1,Klang Polymer,ABS-W,ABS resin,450,kg,6.00,2700.00,RM\nK-1,12/01/2026,PO-1,Klang Polymer,ABS-W,ABS resin,450,kg,6.00,2700.00,RM\n"}, {'MYR': '600.00'}),
    ('26', 'zero price free sample, ordered at 0', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,0.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,0.50,5.00,RM\n"}, {'MYR': '5.00'}),
    ('27', 'huge', {"orders.csv": ORDERS + "PO-1,S One,A-1,Chip,9000000000,pc,0.0001,USD\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Chip,9000000000,pc,0.00011,990000.00,USD\n"}, {'USD': '90000.00'}),
    ('28', 'two suppliers same inv no, separate files', {"orders.csv": ORDERS + "PO-1,First Supplier,A-1,Bolt,1,pc,5.00,RM\nPO-2,Second Supplier,B-1,Nut,1,pc,5.00,RM\n","invoice a.csv": BILLS + "1001,1/12/2026,PO-1,First Supplier,A-1,Bolt,1,pc,5.00,5.00,RM\n","invoice b.csv": BILLS + "1001,1/12/2026,PO-2,Second Supplier,B-1,Nut,1,pc,5.00,5.00,RM\n"}, {}),
    ('29', 'same no, one file does not name its supplier', {"orders.csv": ORDERS + "PO-1,First Supplier,A-1,Bolt,1,pc,5.00,RM\nPO-2,Second Supplier,B-1,Nut,1,pc,7.00,RM\n","invoice a.csv": BILLS + "1001,1/12/2026,PO-1,First Supplier,A-1,Bolt,1,pc,5.00,5.00,RM\n","invoice b.csv": BILLS.replace("Supplier,","") + "1001,1/12/2026,PO-2,B-1,Nut,1,pc,7.00,7.00,RM\n"}, {}),
    ('30', 'currencies mixed with credit', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,USD\nPO-2,S One,B-1,Nut,10,pc,1.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,2.00,20.00,USD\nK-2,1/12/2026,PO-2,S One,B-1,Nut,10,pc,2.00,20.00,RM\n"}, {'USD': '10.00', 'MYR': '10.00'}),
    ('31', 'no currency col on order (home MYR), USD invoice', {"orders.csv": ORDERS.replace(",Currency","") + "PO-1,S One,A-1,Bolt,10,pc,1.00\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,2.00,20.00,USD\n"}, {}),
    ('32', 'returned goods', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": "DO No,PO No,Item code,Qty received,Qty rejected,Unit\nD1,PO-1,A-1,100,10,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\n"}, {'MYR': '10.00'}),
    ('33', 'negative credit line in invoice list', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,90,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\nK-2,2/12/2026,PO-1,S One,A-1,Bolt,-10,pc,1.00,-10.00,RM\n"}, {}),
    ('34', 'credit in list, qty +, negative amount', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,90,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\nCN-2,2/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,-10.00,RM\n"}, {}),
    ('35', 'paid price per 100 on order', {"orders.csv": ORDERS.replace("Unit price","Price per 100") + "PO-1,S One,A-1,Screw,5000,pc,5.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Screw,5000,pc,0.05,250.00,RM\n"}, {}),
    ('36', 'same item on two orders of one invoice file, price swapped', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S One,A-1,Bolt,10,pc,2.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,2.00,20.00,RM\n"}, {'MYR': '10.00'}),
    ('37', 'monthly identical invoices, no orders/deliveries (rent)', {"invoice 1.csv": BILLS + "R-1,1/11/2026,,Landlord Bhd,,Rent,1,lot,5000.00,5000.00,RM\n","invoice 2.csv": BILLS + "R-2,1/12/2026,,Landlord Bhd,,Rent,1,lot,5000.00,5000.00,RM\n"}, {}, [('twice', '5000.00', 'MYR')]),
    ('38', 'order price two tiers', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\nPO-1,S One,A-1,Bolt,50,pc,1.20,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,150,pc,1.20,180.00,RM\n"}, {'MYR': '20.00'}),
    ('39', 'tax-only overcharge, tax col', {"orders.csv": ONE,"invoices.csv": "Invoice No,PO No,Supplier,Item code,Qty,Unit,Unit price,Tax rate,Amount,Currency\nK-1,PO-1,Klang Polymer,ABS-W,900,kg,6.00,8%,5832.00,RM\n"}, {}),
    ('40', 'PO written without prefix 1 / PO1/2026', {"orders.csv": ORDERS + "PO1/2026,S One,A-1,Bolt,10,pc,1.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,1-2026,S One,A-1,Bolt,10,pc,1.10,11.00,RM\n"}, {'MYR': '1.00'}),
    ('41', 'PO-11 vs PO-1/1 collide', {"orders.csv": ORDERS + "PO-11,S One,A-1,Bolt,10,pc,1.00,RM\nPO-1/1,S One,A-1,Bolt,10,pc,2.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1/1,S One,A-1,Bolt,10,pc,2.00,20.00,RM\n"}, {}),
    ('42', 'PO same no. two suppliers (PO numbers per site)', {"orders a.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\n","orders b.csv": ORDERS + "PO-1,S Two,A-1,Bolt,10,pc,2.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S Two,A-1,Bolt,10,pc,2.00,20.00,RM\n"}, {}),
    ('43', 'doc total overcharge equals tax not stated', {"orders.csv": ONE,"a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"],["Total RM 5,900.00"])}, {'MYR': '500.00'}),
    ('44', 'document discount shown but not taken off', {"orders.csv": ONE,"a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"],["Discount 400.00","Total RM 5,400.00"])}, {'MYR': '400.00'}),
    ('45', 'tax shown twice in total', {"orders.csv": ONE,"a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"],["SST 8% 832.00","Total RM 6,232.00"])}, {'MYR': '400.00'}),
    ('46', 'US number vs EU ambiguous single row 1.500', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,1.500,kg,2.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,1.500,kg,2.00,3.00,RM\n"}, {}),
    ('47', 'not billed later credit w/out currency on USD invoice', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,USD\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,12,pc,1.00,12.00,USD\n","credit note.csv": "Credit note no,Invoice No,PO No,Supplier,Item code,Qty,Unit,Unit price,Amount,Currency\nCN-1,K-1,PO-1,S One,A-1,2,pc,1.00,2.00,USD\n"}, {}),
    ('48', 'invoice qty blank amount overcharge', {"orders.csv": ONE,"invoices.csv": "Invoice No,PO No,Supplier,Item code,Amount,Currency\nK-1,PO-1,Klang Polymer,ABS-W,6000.00,RM\n"}, {}, [('over_ordered', '600.00', 'MYR')]),
    ('49', 'two orders, same goods, invoices w/o PO no., both came', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\nPO-2,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\nD2,PO-2,A-1,100,pc\n","invoices.csv": BILLS + "K-1,1/11/2026,,S One,A-1,Bolt,100,pc,1.00,100.00,RM\nK-2,1/12/2026,,S One,A-1,Bolt,100,pc,1.00,100.00,RM\n"}, {}),
    ('50', 'PO blank on one row, currency blank on another', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S Two,B-1,Nut,10,pc,2.00,RM\nPO-3,S Three,C-1,Cap,10,pc,3.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-2,2/12/2026,,S Two,B-1,Nut,10,pc,2.00,20.00,RM\nK-3,3/12/2026,PO-3,S Three,C-1,Cap,10,pc,3.00,30.00,\n"}, {}),
    ('51', 'rent row w/o PO + blank currency', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S One,A-1,Bolt,10,pc,1.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-2,2/12/2026,,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-3,3/12/2026,PO-2,S One,A-1,Bolt,10,pc,1.00,10.00,\n"}, {}),
    ('52', "register with 'Doc No' column, two currencies", {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S Two,B-1,Nut,10,pc,2.00,USD\n","supplier invoices.csv": "Doc No,Date,PO No,Supplier,Item code,Description,Qty,Unit,Unit price,Amount,Currency\nK-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-2,2/12/2026,PO-2,S Two,B-1,Nut,10,pc,2.00,20.00,USD\n"}, {}),
    ('53', 'credit note register, two currencies', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-2,S One,B-1,Nut,10,pc,2.00,USD\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\n","credit notes.csv": CREDITS + "CN-1,K-8,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\nCN-2,K-8,PO-2,S One,B-1,Nut,100,pc,2.00,200.00,USD\n"}, {}),
    ('54', 'one invoice no., lines in two currencies, sent twice', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\nPO-1,S One,B-1,Nut,10,pc,2.00,USD\n","invoice a.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-1,1/12/2026,PO-1,S One,B-1,Nut,10,pc,2.00,20.00,USD\n","invoice b.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\nK-1,1/12/2026,PO-1,S One,B-1,Nut,10,pc,2.00,20.00,USD\n"}, {'MYR': '10.00', 'USD': '20.00'}),
    ('55', 'PDF decimal comma', {"orders.csv": ORDERS + "PO-1,Klang Polymer,A-1,Bolt,1500,pc,2.50,EUR\n","a.pdf": invoice(["A-1 Bolt 1.500 pc 2,60 3.900,00"],["Total EUR 3.900,00"])}, {'EUR': '150.00'}),
    ('56', 'unit price incl. tax silently, order excl.', {"orders.csv": ONE,"invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.48,5832.00,RM\n"}, {'MYR': '432.00'}),
    ('57', 'credit note for returned goods, rejected not billed twice', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,90,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\n","credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\n"}, {}),
    ('58', 'replaced goods after credit: 100 billed,10 credited,10 rebilled', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,90,pc\nD2,PO-1,A-1,10,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.00,100.00,RM\nK-2,9/12/2026,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\n","credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,10,pc,1.00,10.00,RM\n"}, {}),
    ('59', 'credit note price correction', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.10,110.00,RM\n","credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,100,pc,0.10,10.00,RM\n"}, {}),
    ('60', 'Credit note with negative qty only for other item', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\nPO-1,S One,B-1,Nut,100,pc,1.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.10,110.00,RM\nK-1,1/12/2026,PO-1,S One,B-1,Nut,100,pc,1.00,100.00,RM\n","credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,B-1,Nut,10,pc,1.00,10.00,RM\n"}, {'MYR': '10.00'}),
    ('61', 'PDF same item twice, two DOs, identical rows', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,450,kg\nD2,PO-1,ABS-W,450,kg\n","a.pdf": invoice(["ABS-W ABS resin 450 kg 6.00 2,700.00","ABS-W ABS resin 450 kg 6.00 2,700.00"],["Total RM 5,400.00"])}, {}),
    ('62', 'same item twice, different DO col on invoice', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,200,pc,10.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\nD2,PO-1,A-1,100,pc\n","invoices.csv": "Invoice No,DO No,PO No,Supplier,Item code,Qty,Unit,Unit price,Amount\nK-1,D1,PO-1,S One,A-1,100,pc,10.00,1000.00\nK-1,D2,PO-1,S One,A-1,100,pc,10.00,1000.00\n"}, {}),
    ('63', 'PDF USD total with RM equivalent', {"orders.csv": ORDERS + "PO-1,Klang Polymer,A-1,Bolt,100,pc,2.00,USD\n","a.pdf": invoice(["A-1 Bolt 100 pc 2.00 200.00"],["Total USD 200.00","Total payable equivalent RM 900.00"])}, {}),
    ('64', 'item code numeric in xlsx-like 1E05', {"orders.csv": ORDERS + "PO-1,S One,1E05,Bolt,10,pc,1.00,RM\nPO-1,S One,100000,Nut,10,pc,5.00,RM\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,1E05,Bolt,10,pc,1.00,10.00,RM\n"}, {}),
    ('65', 'invoice on RM with $ sign', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1.00,RM\n","invoices.csv": BILLS.replace(",Currency","") + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,$1.00,$10.00\n"}, {}),
    ('66', 'min order: over by zero but delivered > billed later', {"orders.csv": ONE,"deliveries.csv": CAME + "D1,PO-1,ABS-W,900,kg\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.0001,5400.09,RM\n"}, {'MYR': '0.09'}),
    ('67', 'SST on 2nd invoice in register', {"orders.csv": ONE,"invoices.csv": "Invoice No,PO No,Supplier,Item code,Qty,Unit,Unit price,SST 8%,Total,Currency\nK-1,PO-1,Klang Polymer,ABS-W,900,kg,6.00,432.00,5832.00,RM\n"}, {}),
    ('68', 'discount amt col, invoice price list, order net', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,9.00,RM\n","invoices.csv": BILLS.replace("Amount","Discount %,Tax,Amount incl tax") + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,10.00,10,72.00,972.00,RM\n"}, {}),
    ('69', 'price net of disc w/ tax-inclusive Amount', {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,100,pc,9.00,RM\n","invoices.csv": BILLS.replace("Amount","Discount %,Tax,Total") + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,10.00,10,72.00,972.00,RM\n"}, {}),
    ('70', 'same inv no PDF scan supplier unnamed vs other supplier', {"orders.csv": ORDERS + "PO-1,First Supplier,A-1,Bolt,1,pc,5.00,RM\nPO-2,Second Supplier,B-1,Nut,1,pc,7.00,RM\n","a.pdf": paper("INVOICE",["First Supplier Sdn Bhd","Invoice No: 1001","PO No: PO-1"],["A-1 Bolt 1 pc 5.00 5.00"],["Total RM 5.00"]),"b.pdf": paper("INVOICE",["INVOICE","Invoice No: 1001","PO No: PO-2"],["B-1 Nut 1 pc 7.00 7.00"],["Total RM 7.00"])}, {}),
    ("71", "a handling charge under the table that nobody ordered", {"orders.csv": ONE, "a.pdf": invoice(["ABS-W ABS resin 900 kg 6.00 5,400.00"], ["Handling charge 500.00", "Total RM 5,900.00"])}, {"MYR": "500.00"}),
]
RESIN = "ABS-W ABS resin 900 kg 6.00 5,400.00"
AT = ("Klang Polymer Sdn Bhd", "Invoice No: {}", "Date: {}", "PO No: PO-1")


def row(no: str, day: str, po: str, supplier: str, item: str, qty: object, price: str, amount: str, money: str = "RM") -> str:
    return f"{no},{day},{po},{supplier},{item},Part,{qty},pc,{price},{amount},{money}\n"


#: The same traps from another side.
MORE: list[tuple[Any, ...]] = [
    # rows that look the same
    ("a1", "a delivery note as PDF with two pallets on two equal rows: 200 came, 200 billed", {"orders.csv": BOLT.format(200, "10.00"), "do.pdf": paper("DELIVERY ORDER", ["S One Sdn Bhd", "DO No: D-1", "PO No: PO-1"], ["A-1 Bolt 100 pc", "A-1 Bolt 100 pc"], []), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 200, "10.00", "2000.00")}, {}),
    ("a2", "an invoice with an item on two equal rows, its total counts both, and only 100 came: 100 x 10.00", {"orders.csv": ORDERS + "PO-1,Klang Polymer,A-1,Bolt,200,pc,10.00,RM\n", "deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\n", "a.pdf": invoice(["A-1 Bolt 100 pc 10.00 1,000.00", "A-1 Bolt 100 pc 10.00 1,000.00"], ["Total RM 2,000.00"])}, {"MYR": "1000.00"}),
    ("a3", "the same in a list of invoices, where no total says that both rows count: a list may hold a row twice", {"orders.csv": BOLT.format(200, "10.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\n", "invoices.csv": BILLS + 2 * row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "10.00", "1000.00")}, {}, [("over_delivered", "1000.00", "MYR")]),
    ("a4", "merged cells: each invoice has two equal rows, the second with nothing at its head. 4 x 50 billed, 200 ordered and came", {"orders.csv": BOLT.format(200, "1.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,200,pc\n", "invoices.csv": BILLS + "".join(f"K-{n},{n}/12/2026,PO-1,S One,A-1,Bolt,50,pc,1.00,50.00,RM\n,,,,A-1,Bolt,50,pc,1.00,50.00,RM\n" for n in (1, 2))}, {}),
    # the same money twice, or not
    ("b1", "rent for three months beside orders that have nothing to do with it", {"orders.csv": ONE, "invoices.csv": BILLS + "".join(f"R-{n},1/{n}/2026,,Landlord Bhd,,Rent,1,lot,5000.00,5000.00,RM\n" for n in (9, 10, 11))}, {}, [("not_ordered", "5000.00", "MYR")] * 3),
    ("b2", "two part deliveries, each with its invoice, and the paper of the second delivery is missing here", {"orders.csv": BOLT.format(200, "10.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\n", "a.pdf": paper("INVOICE", ["S One Sdn Bhd", "Invoice No: K-1", "PO No: PO-1", "DO No: D1"], ["A-1 Bolt 100 pc 10.00 1,000.00"], ["Total RM 1,000.00"]), "b.pdf": paper("INVOICE", ["S One Sdn Bhd", "Invoice No: K-2", "PO No: PO-1", "DO No: D2"], ["A-1 Bolt 100 pc 10.00 1,000.00"], ["Total RM 1,000.00"])}, {}, [("over_delivered", "1000.00", "MYR")]),
    ("b3", "a supplier who begins at number 1 every year: other day, other order", {"orders.csv": BOLT.format(10, "5.00") + "PO-2,S One,A-1,Bolt,10,pc,5.00,RM\n", "invoice a.csv": BILLS + row("1", "5/1/2025", "PO-1", "S One", "A-1", 10, "5.00", "50.00"), "invoice b.csv": BILLS + row("1", "5/1/2026", "PO-2", "S One", "A-1", 10, "5.00", "50.00")}, {}),
    ("b4", "a wrong invoice and its correction under the same number a week later: the newer one is right", {"orders.csv": ONE, "a.pdf": invoice(["ABS-W ABS resin 900 kg 6.50 5,850.00"], ["Total RM 5,850.00"], tuple(t.format(v) for t, v in zip(AT, ("", "K-1", "14/11/2026", ""), strict=True))), "b.pdf": invoice([RESIN], ["Total RM 5,400.00"], tuple(t.format(v) for t, v in zip(AT, ("", "K-1", "21/11/2026", ""), strict=True)))}, {}, [("twice", "5850.00", "MYR")]),
    ("b5", "one number and the same goods, no order named, and one of the two does not say who sent it", {"orders.csv": BOLT.format(1, "5.00") + "PO-2,S Two,A-1,Bolt,1,pc,5.00,RM\n", "invoice a.csv": BILLS + row("1001", "1/12/2026", "", "S One", "A-1", 1, "5.00", "5.00"), "invoice b.csv": BILLS.replace("Supplier,", "") + "1001,2/12/2026,,A-1,Part,1,pc,5.00,5.00,RM\n"}, {}, [("twice", "5.00", "MYR")]),
    ("b6", "two sheets of one invoice in two files, the total is on the second", {"orders.csv": ONE + "PO-1,Klang Polymer,PP-N,PP resin,10,kg,5.00,RM\n", "sheet 1.pdf": invoice([RESIN], []), "sheet 2.pdf": invoice(["PP-N PP resin 10 kg 5.00 50.00"], ["Total RM 5,450.00"])}, {}, [("sum", "5400.00", "MYR")]),
    ("b7", "really sent twice under two numbers: the order of 10 is used up by the first", {"orders.csv": BOLT.format(10, "5.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "5.00", "50.00") + row("K-7", "9/12/2026", "PO-1", "S One", "A-1", 10, "5.00", "50.00")}, {"MYR": "50.00"}),
    # currencies
    ("c1", "10 ordered, 10 billed in US$ and 5 more in RM: the 5 are RM 45.00", {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,2.00,USD\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "2.00", "20.00", "USD") + row("K-2", "2/12/2026", "PO-1", "S One", "A-1", 5, "9.00", "45.00")}, {"MYR": "45.00"}),
    ("c2", "the total in RM with its worth in US$ behind it on one line", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Total RM 5,400.00 (USD 1,200.00)"])}, {}),
    ("c3", "a list with one credit note in RM and US$: RM 10.00 of the price is given back, and the US$ stay apart", {"orders.csv": BOLT.format(100, "1.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "1.10", "110.00"), "credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,100,pc,0.10,10.00,RM\nCN-1,K-1,PO-1,S One,B-1,Nut,1,pc,7.00,7.00,USD\n"}, {}),
    # numbers, tax and discounts
    ("d1", "decimal comma: 2,500 kg at 1.250,00 is two and a half, and so says the order", {"orders.csv": "PO No;Supplier;Item code;Qty;Unit;Unit price;Currency\nPO-1;S One;A-1;2.5;kg;1250.00;EUR\n", "invoices.csv": "Invoice No;PO No;Supplier;Item code;Qty;Unit;Unit price;Amount;Currency\nK-1;PO-1;S One;A-1;2,500;kg;1.250,00;3.125,00;EUR\n"}, {}),
    ("d2", "a delivery list that only says 1.500: 1500 were billed and nobody knows whether one and a half came", {"orders.csv": BOLT.format(1500, "2.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,1.500,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 1500, "2.00", "3000.00")}, {}, [("over_delivered", "2997.00", "MYR")]),
    ("d3", "the price of the list, and 10% off under the lines: 9.00 as ordered", {"orders.csv": ORDERS + "PO-1,Klang Polymer,A-1,Bolt,100,pc,9.00,RM\n", "a.pdf": invoice(["A-1 Bolt 100 pc 10.00 1,000.00"], ["Discount 10% 100.00", "Total RM 900.00"])}, {}, [("price", "100.00", "MYR")]),
    ("d4", "a discount of 2% that counts only when paid within 14 days", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Discount 2% if paid within 14 days 108.00", "Total RM 5,400.00"])}, {}),
    ("d5", "a total that says it is with tax, and names the rate", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Total incl. SST 8% RM 5,832.00"])}, {}, [("sum", "432.00", "MYR")]),
    ("d6", "an item whose code begins with SST: 8% of 9,000.00 is 720.00", {"orders.csv": ORDERS + "PO-1,Klang Polymer,SST-04,Steel sheet,600,kg,15.00,RM\n", "a.pdf": invoice(["SST-04 Steel sheet 600 kg 15.00 9,000.00"], ["SST 8% 720.00", "Total RM 9,720.00"])}, {}),
    ("d7", "tax on the freight too: 8% of 5,500.00 is 440.00, so only the freight itself was never ordered", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Freight 100.00", "SST 8% 440.00", "Total RM 5,940.00"])}, {"MYR": "100.00"}),
    ("d8", "the amount is lower than quantity times price, which is the price of the list: 900.00 for 100 is 9.00 as ordered", {"orders.csv": BOLT.format(100, "9.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "10.00", "900.00")}, {}),
    ("d9", "a discount in RM that was not taken off: 200.00 less 30.00, charged 200.00", {"orders.csv": BOLT.format(100, "2.00"), "invoices.csv": BILLS.replace("Amount", "Discount (RM),Amount") + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,2.00,30.00,200.00,RM\n"}, {"MYR": "30.00"}),
    ("d10", "the balance of last month stands above the last total", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Previous balance 500.00", "Total due RM 5,900.00"])}, {}),
    ("d11", "ordered with a rounded price: 3000 for 1,000.00 is 0.3333, written 0.33", {"orders.csv": ORDERS.replace("Currency", "Amount,Currency") + "PO-1,S One,A-1,Bolt,3000,pc,0.33,1000.00,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 3000, "0.3333", "999.90")}, {}),
    ("d12", "a list of invoices with the price for 100, and an order for one", {"orders.csv": BOLT.format(5000, "0.05"), "invoices.csv": BILLS.replace("Unit price", "Price per 100").replace("Amount,", "") + "K-1,1/12/2026,PO-1,S One,A-1,Screw,5000,pc,5.00,RM\n"}, {}),
    # credits in a list of invoices
    ("e1", "10.00 of the price given back by a row with a positive quantity: 110.00 less 10.00 is what was ordered", {"orders.csv": BOLT.format(100, "1.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "1.10", "110.00") + row("CN-2", "2/12/2026", "PO-1", "S One", "A-1", 100, "0.10", "-10.00")}, {}),
    ("e2", "a number like a credit note and no minus: 10 of 100 were sent back", {"orders.csv": BOLT.format(100, "1.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,90,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "1.00", "100.00") + row("CN-2", "2/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00")}, {"MYR": "10.00"}, [("over_delivered", "10.00", "MYR")]),
    # orders and deliveries that share a number
    ("f1", "two suppliers have an order PO-1 of the same item, the second bills 2.10 for 2.00: 10 x 0.10", {"orders.csv": BOLT.format(10, "1.00") + "PO-1,S Two,A-1,Bolt,10,pc,2.00,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S Two", "A-1", 10, "2.10", "21.00")}, {"MYR": "1.00"}),
    ("f2", "the same two orders, and deliveries that do not say from whom", {"orders.csv": BOLT.format(10, "1.00") + "PO-1,S Two,A-1,Bolt,10,pc,2.00,RM\n", "deliveries.csv": CAME + "D1,PO-1,A-1,10,pc\nD2,PO-1,A-1,10,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00") + row("X-1", "1/12/2026", "PO-1", "S Two", "A-1", 10, "2.00", "20.00")}, {}),
    ("f3", "two suppliers with a delivery D1 of the same item, each for an order of its own", {"orders.csv": BOLT.format(10, "1.00") + "PO-2,S Two,A-1,Bolt,10,pc,2.00,RM\n", "deliveries a.csv": CAME + "D1,PO-1,A-1,10,pc\n", "deliveries b.csv": CAME + "D1,PO-2,A-1,10,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00") + row("X-1", "1/12/2026", "PO-2", "S Two", "A-1", 10, "2.00", "20.00")}, {}),
    ("f4", "an order that was changed: 6.00 in the list, 6.20 on the newer paper, billed 6.20", {"orders.csv": ONE, "PO-1 rev 2.csv": ONE.replace("6.00", "6.20"), "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.20,5580.00,RM\n"}, {}),
    ("f5", "one delivery in the list as 200 and on its own paper as twice 100", {"orders.csv": BOLT.format(200, "1.00"), "do.pdf": paper("DELIVERY ORDER", ["S One Sdn Bhd", "DO No: D-1", "PO No: PO-1"], ["A-1 Bolt 100 pc", "A-1 Bolt 100 pc"], []), "deliveries.csv": CAME + "D-1,PO-1,A-1,200,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 200, "1.00", "200.00")}, {}),
    ("f6", "the order paper and the list of orders are one order: 120 billed of 100, 20 x 5.00", {"orders.csv": BOLT.format(100, "5.00"), "PO-1.csv": BOLT.format(100, "5.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 120, "5.00", "600.00")}, {"MYR": "100.00"}),
    # an empty order number
    ("g1", "a row without an order between two rows of PO-1, in a list that writes the number on every row", {"orders.csv": BOLT.format(20, "1.00") + "PO-2,S Two,B-1,Nut,5,pc,9.00,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00") + row("K-2", "2/12/2026", "", "S Two", "B-1", 5, "9.00", "45.00") + row("K-3", "3/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00")}, {}),
    ("g2", "freight without an order number under a row of PO-1", {"orders.csv": BOLT.format(10, "1.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "1.00", "10.00") + "K-1,1/12/2026,,S One,,Freight,1,lot,80.00,80.00,RM\n"}, {}, [("not_ordered", "80.00", "MYR")]),
    # prices and charges
    ("h1", "ordered 100 at 1.00 and 50 at 1.20, billed on two invoices just so", {"orders.csv": BOLT.format(100, "1.00") + "PO-1,S One,A-1,Bolt,50,pc,1.20,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "1.00", "100.00") + row("K-2", "2/12/2026", "PO-1", "S One", "A-1", 50, "1.20", "60.00")}, {}),
    ("h2", "the same order, billed 120 at 1.20 and 30 at 1.00: 50 may cost 1.20, so 70 x 0.20", {"orders.csv": BOLT.format(100, "1.00") + "PO-1,S One,A-1,Bolt,50,pc,1.20,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 120, "1.20", "144.00") + row("K-2", "2/12/2026", "PO-1", "S One", "A-1", 30, "1.00", "30.00")}, {"MYR": "14.00"}),
    ("h3", "a handling charge that stands on the order: 500.00 of 600.00 was agreed", {"PO-1.pdf": paper("PURCHASE ORDER", ["PO No: PO-1", "To: Klang Polymer Sdn Bhd"], [RESIN], ["Handling charge 500.00", "Total RM 5,900.00"]), "a.pdf": invoice([RESIN], ["Handling charge 600.00", "Total RM 6,000.00"])}, {"MYR": "100.00"}),
    ("h4", "freight on an invoice that names no order", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Freight 80.00", "Total RM 5,480.00"], ("Klang Polymer Sdn Bhd", "Invoice No: K-1", "Date: 14/11/2026"))}, {}, [("not_ordered", "80.00", "MYR")]),
    ("h5", "billed at 6.10 by somebody who is not the supplier of that order", {"orders.csv": ONE, "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Ipoh Resin,ABS-W,ABS resin,900,kg,6.10,5490.00,RM\n"}, {}, [("price", "90.00", "MYR")]),
    ("h6", "an invoice of one item, and not one delivery of it here while others came", {"orders.csv": ONE + "PO-2,S Two,B-1,Nut,5,pc,9.00,RM\n", "deliveries.csv": CAME + "D9,PO-2,B-1,5,pc\n", "a.pdf": invoice([RESIN], ["Total RM 5,400.00"])}, {}, [("over_delivered", "5400.00", "MYR")]),
    # found when the rules above were tried again
    ("i1", "a list with one row for each invoice, tax in it, beside the invoice itself", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["SST 8% 432.00", "Total RM 5,832.00"]), "supplier invoices.csv": "Invoice No,Date,PO No,Supplier,Description,Amount,Currency\nK-1,14/11/2026,PO-1,Klang Polymer,Resin for November,5832.00,RM\nK-2,15/11/2026,PO-9,Klang Polymer,Resin for December,10.00,RM\n"}, {}),
    ("i2", "that list alone, without a word for what was bought", {"orders.csv": ONE, "supplier invoices.csv": "Invoice No,Date,PO No,Supplier,Amount,Currency\nK-1,14/11/2026,PO-1,Klang Polymer,5832.00,RM\nK-2,15/11/2026,PO-1,Klang Polymer,10.00,RM\n"}, {}),
    ("i3", "a supplier with codes and words of his own for the only thing ordered", {"orders.csv": ONE, "a.pdf": invoice(["KP900 Natural plastic granulate 900 kg 6.00 5,400.00"], ["Total RM 5,400.00"])}, {}, [("not_ordered", "5400.00", "MYR")]),
    ("i4", "one of two deliveries written with other words and no code", {"orders.csv": ONE, "deliveries.csv": "DO No,PO No,Item code,Description,Qty received,Unit\nD1,PO-1,ABS-W,ABS resin,400,kg\nD2,PO-1,,White granulate,500,kg\n", "a.pdf": invoice([RESIN], ["Total RM 5,400.00"])}, {}),
    ("i5", "a delivery whose quantity cannot be read", {"orders.csv": ONE, "deliveries.csv": CAME + "D1,PO-1,ABS-W,400,kg\nD2,PO-1,ABS-W,see list,kg\n", "a.pdf": invoice([RESIN], ["Total RM 5,400.00"])}, {}, [("over_delivered", "3000.00", "MYR")]),
    ("i6", "a list whose amounts are with 8% tax, and nothing says so", {"orders.csv": ONE, "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5832.00,RM\n"}, {}, [("sum", "432.00", "MYR")]),
    ("i7", "prices after a discount that the foot only tells: 5,800.00 less 400.00 is 5,400.00", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Subtotal 5,800.00", "Discount 400.00", "Total RM 5,400.00"])}, {}),
    ("i8", "a table of the tax under the total names what it was worked out on", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["SST 8% 432.00", "Total RM 5,832.00", "SST summary 8% 5,400.00"])}, {}),
    ("i9", "a blanket order, an invoice of November, and deliveries that begin in December", {"orders.csv": BOLT.format(1200, "1.00"), "deliveries.csv": "DO No,Date received,PO No,Item code,Qty received,Unit\nD5,5/12/2026,PO-1,A-1,100,pc\n", "invoices.csv": BILLS + row("K-1", "10/11/2026", "PO-1", "S One", "A-1", 100, "1.00", "100.00") + row("K-2", "10/12/2026", "PO-1", "S One", "A-1", 100, "1.00", "100.00")}, {}, [("over_delivered", "100.00", "MYR")]),
    ("i10", "the unit price printed with two places: 3000 for 1,000.00, as on the order", {"orders.csv": ORDERS.replace("Currency", "Amount,Currency") + "PO-1,S One,A-1,Bolt,3000,pc,0.33,1000.00,RM\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 3000, "0.33", "1000.00")}, {}, [("sum", "10.00", "MYR")]),
    ("i11", "a credit note that only names the invoice and its sum", {"orders.csv": ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,5.50,RM\n", "a.pdf": invoice([RESIN], ["Total RM 5,400.00"]), "cn.pdf": paper("CREDIT NOTE", ["Klang Polymer Sdn Bhd", "Credit Note No: CN-7", "Invoice No: K-1", "Date: 20/11/2026"], ["Price as agreed on the order"], ["Total RM 450.00"])}, {}),
    ("i12", "a credit note for K-1 is not taken off K-12: both are 0.10 too dear for 10", {"orders.csv": BOLT.format(20, "1.00"), "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 10, "1.10", "11.00") + row("K-12", "2/12/2026", "PO-1", "S One", "A-1", 10, "1.10", "11.00"), "credit notes.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,20,pc,0.10,2.00,RM\n"}, {"MYR": "1.00"}),
    ("i13", "goods that go back stand below 0 in the list of deliveries: 100 less 10 came, 100 billed", {"orders.csv": BOLT.format(100, "1.00"), "deliveries.csv": CAME + "D1,PO-1,A-1,100,pc\nR1,PO-1,A-1,-10,pc\n", "invoices.csv": BILLS + row("K-1", "1/12/2026", "PO-1", "S One", "A-1", 100, "1.00", "100.00")}, {"MYR": "10.00"}),
    ("i14", "a bracket for transport is an item and no freight", {"orders.csv": ORDERS + "PO-1,Klang Polymer,TB-1,Transport bracket,5,pc,10.00,RM\n", "a.pdf": invoice(["TB-1 Transport bracket 5 pc 10.00 50.00"], ["Total RM 50.00"])}, {}),
    ("i15", "two orders on one invoice, and the item is on the second", {"orders.csv": ONE + "PO-2,Klang Polymer,PP-N,PP resin,10,kg,5.00,RM\n", "a.pdf": invoice([RESIN, "PP-N PP resin 10 kg 5.00 50.00"], ["Total RM 5,450.00"], ("Klang Polymer Sdn Bhd", "Invoice No: K-1", "Date: 14/11/2026", "PO No: PO-1, PO-2"))}, {}),
    ("i16", "Malay foot: 10% of 5,400.00 is 540.00 and 640.00 is asked", {"orders.csv": ONE, "a.pdf": invoice([RESIN], ["Jumlah kecil 5,400.00", "Cukai jualan 10% 640.00", "Jumlah besar RM 6,040.00"])}, {"MYR": "100.00"}),
    ("i17", "Chinese foot with a discount that was not taken off", {"orders.csv": ORDERS + "PO-1,佛山电机,MOT-16,电机,500,个,28.00,CNY\n", "发票 F-1.xlsx": make.book([["佛山电机有限公司"], ["发票"], ["发票号码:", "F-1"], ["订单号:", "PO-1"], ["币种:", "CNY"], [], ["料号", "品名", "数量", "单位", "单价", "金额"], ["MOT-16", "电机", 500, "个", 28, 14000], [], ["折扣", None, None, None, None, 1000], ["合计", None, None, None, None, 14000]])}, {"CNY": "1000.00"}),
    ("i18", "two suppliers, one invoice number, and one paper that names neither supplier nor order", {"orders.csv": BOLT.format(1, "5.00") + "PO-2,S Two,B-1,Nut,1,pc,7.00,RM\n", "invoice a.csv": BILLS + row("1001", "1/12/2026", "PO-1", "S One", "A-1", 1, "5.00", "5.00"), "b.pdf": paper("INVOICE", ["INVOICE", "Invoice No: 1001"], ["B-1 Nut 1 pc 7.00 7.00"], ["Total RM 7.00"])}, {}),
    ("i19", "the same with a price that is too high: nobody can say from whom, so no letter", {"orders.csv": BOLT.format(1, "5.00") + "PO-2,S Two,B-1,Nut,1,pc,7.00,RM\n", "b.pdf": paper("INVOICE", ["INVOICE", "Invoice No: 1001"], ["B-1 Nut 1 pc 7.50 7.50"], ["Total RM 7.50"])}, {}, [("price", "0.50", "MYR")]),
    ("i20", "two units on one order line and invoice, 1.5 t is no 1500 kg to these rules", {"orders.csv": ORDERS + "PO-1,S One,A-1,Resin,1500,kg,6.00,RM\n", "invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Resin,1.5,t,6000.00,9000.00,RM\n"}, {}),
    # tried when the rules were done, and none of these needed another one
    ("j1", "an Excel invoice with 10% off and 8% tax as rows of its table: 5,400.00 less 540.00 is 4,860.00, with 388.80 it is 5,248.80", {"orders.csv": ONE,"inv K-1.xlsx": make.book([["Klang Polymer Sdn Bhd"],["TAX INVOICE"],["Invoice No:","K-1"],["PO No:","PO-1"],[],["Item code","Description","Qty","Unit","Unit price","Amount"],["ABS-W","ABS resin",900,"kg",6,5400],["Discount 10%",None,None,None,None,-540],["SST 8%",None,None,None,None,388.8],["Total",None,None,None,None,5248.8]])},{}),
    ("j2", "the same with freight as a row, and freight stands on no order", {"orders.csv": ONE,"inv K-1.xlsx": make.book([["Klang Polymer Sdn Bhd"],["TAX INVOICE"],["Invoice No:","K-1"],["PO No:","PO-1"],[],["Item code","Description","Qty","Unit","Unit price","Amount"],["ABS-W","ABS resin",900,"kg",6,5400],[None,"Freight",None,None,None,80],[None,"Total",None,None,None,5480]])},{"MYR": "80.00"}),
    ("j3", "a list of invoices with rows for tax and rounding", {"orders.csv": ONE,"invoices.csv": BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,5400.00,RM\nK-1,1/12/2026,PO-1,Klang Polymer,,SST 8%,,,,432.00,RM\nK-2,1/12/2026,PO-1,Klang Polymer,,Rounding,,,,0.02,RM\n"},{}),
    ("j4", "a delivery note with a total of 200 under two equal rows", {"orders.csv": BOLT.format(200,"1.00"),"do.pdf": paper("DELIVERY ORDER",["S One Sdn Bhd","DO No: D-1","PO No: PO-1"],["A-1 Bolt 100 pc","A-1 Bolt 100 pc"],["Total 200 pc"]),"invoices.csv": BILLS + row("K-1","1/12/2026","PO-1","S One","A-1",200,"1.00","200.00")},{}),
    ("j5", "yen without decimals", {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,pc,1500,JPY\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,pc,1500,15000,JPY\n"},{}),
    ("j6", "a proforma and then its invoice", {"orders.csv": ONE,"p.pdf": invoice([RESIN],["Total RM 5,400.00"],title="PROFORMA INVOICE"),"a.pdf": invoice([RESIN],["Total RM 5,400.00"])},{}),
    ("j7", "a surcharge of 2% and tax on both: 8% of 5,508.00 is 440.64", {"orders.csv": ONE,"a.pdf": invoice([RESIN],["Fuel surcharge 2% 108.00","SST 8% 440.64","Total RM 5,948.64"])},{"MYR": "108.00"}),
    ("j8", "a deposit that is taken off under the total", {"orders.csv": ONE,"a.pdf": invoice([RESIN],["Total RM 5,400.00","Less deposit 1,000.00","Balance due 4,400.00"])},{}),
    ("j9", "a sentence about interest under the total", {"orders.csv": ONE,"a.pdf": invoice([RESIN],["Total RM 5,400.00","Interest of 1.5% per month is charged on late payment"])},{}),
    ("j10", "bank details under the total", {"orders.csv": ONE,"a.pdf": invoice([RESIN],["Total RM 5,400.00","Bank charges for telegraphic transfer are for the buyer","Account 5123.45"])},{}),
    ("j11", "billed by the dozen as ordered, and counted in pieces when it came", {"orders.csv": ORDERS + "PO-1,S One,A-1,Bolt,10,dozen,12.00,RM\n","deliveries.csv": CAME + "D1,PO-1,A-1,120,pc\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,10,dozen,12.00,120.00,RM\n"},{}),
    ("j12", "the supplier's own code, which stands on the order", {"orders.csv": "PO No,Supplier,Item code,Supplier part no,Description,Qty,Unit,Unit price\nPO-1,S One,A-1,ZX9,Bolt,10,pc,1.00\n","invoices.csv": BILLS + "K-1,1/12/2026,PO-1,S One,ZX9,Hex bolt,10,pc,1.00,10.00,RM\n","deliveries.csv": CAME + "D1,PO-1,ZX9,10,pc\n"},{}),
    ("j13", "two pieces more than ordered, free of charge", {"orders.csv": BOLT.format(10,"5.00"),"deliveries.csv": CAME + "D1,PO-1,A-1,12,pc\n","invoices.csv": BILLS + row("K-1","1/12/2026","PO-1","S One","A-1",10,"5.00","50.00")+row("K-1","1/12/2026","PO-1","S One","A-1",2,"0.00","0.00")},{}),
    ("j14", "two credit notes of 10.00 for 20.00 too much, without the number of the invoice", {"orders.csv": BOLT.format(100,"1.00"),"invoices.csv": BILLS + row("K-1","1/12/2026","PO-1","S One","A-1",100,"1.20","120.00"),"credit notes.csv": "Credit note no,PO No,Supplier,Item code,Qty,Unit price,Amount,Currency\nCN-1,PO-1,S One,A-1,100,0.10,10.00,RM\nCN-2,PO-1,S One,A-1,100,0.10,10.00,RM\n"},{}),
    ("j15", "one credit note of 10.00 in two files, for 20.00 too much", {"orders.csv": BOLT.format(100,"1.00"),"invoices.csv": BILLS + row("K-1","1/12/2026","PO-1","S One","A-1",100,"1.20","120.00"),"credit note a.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,100,pc,0.10,10.00,RM\n","credit note b.csv": CREDITS + "CN-1,K-1,PO-1,S One,A-1,Bolt,100,pc,0.10,10.00,RM\n"},{"MYR": "10.00"}),
]


def ran(files: Files) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    read = docs(files)
    return read, bills_match.run(read)


@pytest.mark.parametrize("case", [*CASES, *MORE], ids=lambda c: f"{c[0]} {c[1][:60]}")
def test_the_answer_worked_out_by_hand(case: tuple[Any, ...]) -> None:
    _, _, files, right, *look = case
    read, got = ran(files)
    told = [(f["kind"], f["money"], f["currency"], f["say"], f["why"]) for f in got["findings"]]
    assert stake(got) == right, told
    assert sorted((f["kind"], f["money"], f["currency"]) for f in got["findings"] if f["look"]) == sorted(look[0] if look else []), told
    assert all(f["why"].endswith(".") for f in got["findings"] if f["look"]) and not any(f["risk"] and f["look"] for f in got["findings"])
    letters = bills_make.messages(read, got["findings"], {})
    assert {(m["currency"], m["money"]) for x in letters for m in x["money"]} == {(c, m) for c, m in right.items()} or len(letters) > 1, "a letter holds what is proven and nothing else"
    assert bool(letters) == bool(right)
    assert {t["currency"]: t["money"] for t in bills_make.totals(got["findings"], {})} == right
    taken = {f["id"]: {"state": "agreed"} for f in got["findings"] if f["look"]}
    for x in bills_make.messages(read, got["findings"], taken):  # taken in by a person, it is said in whole sentences too
        assert not any(bad in x["text"] for bad in ("{", "\u2014", "None", ": .", ", ,", "  ")), x["text"]


def money_text(v: Decimal, comma: bool) -> str:
    text = f"{v:,.2f}"
    return text.translate(str.maketrans(",.", ".,")) if comma else text


def honest(seed: int, cheat: bool = False) -> tuple[Files, Decimal]:
    """A small company whose suppliers did nothing wrong, with all that makes a program suspicious: equal rows, equal invoices, shared numbers,
    unnamed suppliers, tax, discounts, decimal commas, merged cells, credit notes and rent. ``cheat``: then one line is 1.00 too dear for each piece."""
    r = random.Random(seed)
    firms = ["Alpha Metal", "Bravo Plastic", "Cantik Box"]
    sep, comma = (";", True) if r.random() < 0.3 else (",", False)
    q = lambda t: f'"{t}"' if sep in str(t) else str(t)  # noqa: E731
    order_rows, came_rows, bill_rows, bills = [], [], [], []
    shared, named = r.random() < 0.4, r.random() < 0.6
    wrong, no, used, grouped = Decimal(0), 0, set[str](), r.random() < 0.3
    for n in range(r.randint(2, 5)):
        firm = firms[n % 3]
        po = "PO-7" if shared and n < 2 else f"PO-{20 + n}"
        lines = []
        for item in r.sample(["A-1", "B-2", "SST-03", "D-4"], r.randint(1, 3)):
            price = Decimal(r.randint(1, 40) * 25) / 100
            parts = [r.choice([5, 10, 25])] * r.randint(1, 3)
            for p in parts:
                order_rows.append([po, firm, item, f"Part {item}", p, "pc", money_text(price, comma), "RM"])
            lines.append((item, price, parts))
        by_part = r.random() < 0.5  # each delivery with an invoice of its own, or one invoice for all
        rounds = max(len(p) for _, _, p in lines)
        whole = []
        for k in range(rounds):
            now = [(i, price, parts[k]) for i, price, parts in lines if k < len(parts)]
            do = f"D{k + 1}" if r.random() < 0.3 else f"D{n}{k + 1}"
            for i, _, p in now:
                came_rows += [[do, po, firm if named or shared else "", i, half, "pc"] for half in ([Decimal(p) / 5] * 5 if r.random() < 0.3 else [p])]
            if by_part:
                bills.append((firm, po, now))
            else:
                whole += now
        if whole:
            bills.append((firm, po, whole))
    r.shuffle(bills)
    files: Files = {}
    for firm, po, now in bills:
        no += 1
        number = "1001" if r.random() < 0.3 and firm not in used else f"{firm[0]}-{no}"
        used |= {firm} if number == "1001" else set()
        if cheat and not wrong:
            i, price, p = now[0]
            now, wrong = [(i, price + 1, p), *now[1:]], Decimal(p)
        if r.random() < 0.5:
            head = [number, f"{r.randint(13, 28)}/12/2026", po, firm]
            for k, (i, price, p) in enumerate(now):
                bill_rows.append([*(["", "", "", ""] if grouped and k else head), i, f"Part {i}", p, "pc", money_text(price, comma), money_text(price * p, comma), "RM"])
            continue
        rows = [f"{i} Part {i} {p} pc {price:,.2f} {price * p:,.2f}" for i, price, p in now]
        total = sum((price * p for _, price, p in now), Decimal(0))
        sums = [f"Subtotal {total:,.2f}"] if r.random() < 0.5 else []
        if r.random() < 0.3:
            tax = (total * 8 / 100).quantize(Decimal("0.01"))
            sums.append(f"SST 8% {tax:,.2f}")
            total += tax
        files[f"bill {no} {number} {firm}.pdf"] = paper("INVOICE", [*([f"{firm} Sdn Bhd"] if r.random() < 0.7 else ["INVOICE"]), f"Invoice No: {number}", f"Date: {r.randint(13, 28)}/12/2026", f"PO No: {po}"], rows, [*sums, f"Total RM {total:,.2f}"])
    if bill_rows and any(row[0] for row in bill_rows):
        heads = ["Invoice No", "Invoice date", "PO No", "Supplier", "Item code", "Description", "Qty", "Unit", "Unit price", "Amount", "Currency"]
        if r.random() < 0.4:
            bill_rows += [[f"R-{m}", f"1/{m}/2026", "", "Landlord Bhd", "", "Rent", 1, "lot", money_text(Decimal(5000), comma), money_text(Decimal(5000), comma), "RM"] for m in (10, 11, 12)]
        files["invoices.csv"] = "\n".join(sep.join(q(c) for c in row) for row in [heads, *bill_rows]) + "\n"
    files["orders.csv"] = "\n".join(sep.join(q(c) for c in row) for row in [["PO No", "Supplier", "Item code", "Description", "Qty", "Unit", "Unit price", "Currency"], *order_rows]) + "\n"
    files["deliveries.csv"] = "\n".join(",".join(str(c) for c in row) for row in [["DO No", "PO No", "Supplier", "Item code", "Qty received", "Unit"], *came_rows]) + "\n"
    return files, wrong


@pytest.mark.parametrize("seed", range(40))
def test_an_honest_supplier_is_never_accused(seed: int) -> None:
    read, got = ran(honest(seed)[0])
    assert stake(got) == {}, [(f["kind"], f["money"], f["say"]) for f in got["findings"] if f["risk"]]
    assert bills_make.messages(read, got["findings"], {}) == []


@pytest.mark.parametrize("seed", range(20))
def test_the_same_company_with_one_price_too_high_is_found_to_the_sen(seed: int) -> None:
    files, wrong = honest(seed, cheat=True)
    _, got = ran(files)
    assert stake(got) == {"MYR": f"{wrong}.00"}, [(f["kind"], f["money"], f["say"]) for f in got["findings"]]
