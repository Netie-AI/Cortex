"""Contact details in a collected table: what is taken out, and as many ordinary values that must stay as they are."""

from __future__ import annotations

import time

import pytest

from CortexOS.crew import web_collect, web_text
from CortexOS.crew.web_contact import HIDDEN, cover, personal
from CortexOS.crew.web_store import WebError

#: (what stands in a cell, the name of its column). All of these numbers and names are made up.
OUT = [
    ('9123 4567', ''), ('9123-4567', 'h/p'), ('+65 9123 4568', ''), ('6591234567', 'name'), ('65 9123 4567', ''), ('91234567', ''), ('6123 4567', 'x'), ('Singapore 608526 9123 4567', 'about'),
    ('Siti 91234567', 'name'), ('6012-345 6789', ''), ('60123456789', ''), ('60 12-345 6789', ''), ('012-345 6789', ''), ('0123456789', ''), ('012 345 6789', ''), ('011-1234 5678', ''), ('01112345678', ''),
    ('+60123456789', ''), ('0060 12 345 6789', ''), ('03-1234 5678', ''), ('(03) 1234 5678', ''), ('603-7955 1234', ''), ('082-123 456', ''), ('05-123 4567', ''), ('212-555-0147', ''), ('(212) 555-0147', ''),
    ('+1 212 555 0147', ''), ('1-212-555-0147', ''), ('212.555.0147', ''), ('+44 7700 900123', ''), ('07700 900123', ''), ('020 7946 0958', ''), ('44 7700 900123', ''), ('+86 138 1234 5678', ''),
    ('13812345678', ''), ('138 1234 5678', ''), ('010-12345678', ''), ('0812-3456-7890', ''), ('081234567890', ''), ('+62 812 3456 7890', ''), ('+91 98765 43210', ''), ('98765 43210', ''), ('06 12 34 56 78', ''),
    ('+33 6 12 34 56 78', ''), ('+852 9123 4567', ''), ('852 9123 4567', ''), ('1300-88-2525', ''), ('1-800-555-0199', ''), ('1800 22 3344', ''), ('Tel: 12345678', 'about'), ('call 555-0147', 'about'),
    ('hp 9123 4567', ''), ('HP: 91234567 (Siti)', 'about'), ('Tel/Fax: 7955 1234', 'about'), ('\u7535\u8bdd\uff1a12345678', 'about'), ('\u624b\u673a 139 1234 5678', 'x'), ('WhatsApp 6012-3456789', 'x'),
    ('\uff19\uff11\uff12\uff13 \uff14\uff15\uff16\uff17', ''), ('TAN AH KOW 9123 4567', 'name'), ('9123 4567 8123 4567', ''), ('9123 4567 / 8123 4567', ''), ('Siti,012-3456789', 'x'), ('hp-9123 4567', 'x'),
    ('Contact Siti at 9123\u20114567.', 'x'), ('91\u200b23 4567', ''), ('+60 12\u2013345\u20136789', ''), ('a.b@c.example', ''), ('a.b [at] c.example', ''), ('a.b (at) c (dot) example', ''),
    ('siti at shop dot com', ''), ('mailto:a@b.com', ''), ('linkedin.com/in/siti', ''), ('https://www.linkedin.com/in/siti-x/', ''), ('fb.com/siti', ''), ('t.me/siti', ''), ('wa.me/60123456789', ''),
    ('instagram.com/siti.a', ''), ('@siti_ahmad', 'x'), ('WeChat: siti88', 'x'), ('IG: @siti', 'x'), ('\u5fae\u4fe1\uff1asiti_88', 'x'), ('Telegram: siti_a', 'x'), ('https://m.facebook.com/profile.php?id=1', 'x'),
    ('900101-14-5678', ''), ('IC: 900101145678', 'x'), ('900101145678', 'name'), ('S1234567D', 'x'), ('Passport A12345678', 'x'), ('110101199003071233', 'x'), ('012-345 6789', 'price'),
    ('+65 9123 4567', 'order no'), ('6012-345 6789', 'sku'), ('012-555 0133', 'stock'),
    # written after the rules and before their last change
    ('8765-4321', 'about'), ('+65-8765-4321', 'x'), ('(65) 8765 4321', 'x'), ('+6587654321', 'x'), ('6-012 345 6789', 'x'), ('019-876 5432', 'x'), ('0198765432', 'x'), ('+6 019-876 5432', 'x'),
    ('+6019-8765432', 'x'), ('60 19 876 5432', 'x'), ('04-226 1234', 'x'), ('(04)226 1234', 'x'), ('07-3331234', 'x'), ('088 123456', 'x'), ('+603 2161 1234', 'x'), ('60-3-2161-1234', 'x'), ('1-800-88-1234', 'x'),
    ('1300 80 5050', 'x'), ('415 555 2671', 'x'), ('415.555.2671', 'x'), ('+14155552671', 'x'), ('14155552671', 'x'), ('(415)555-2671', 'x'), ('+44 20 7946 0958', 'x'), ('0044 20 7946 0958', 'x'),
    ('+61 412 345 678', 'x'), ('0412 345 678', 'x'), ('+49 151 23456789', 'x'), ('+81 90 1234 5678', 'x'), ('090-1234-5678', 'x'), ('+66 81 234 5678', 'x'), ('081-234-5678', 'x'), ('+84 90 123 45 67', 'x'),
    ('+63 917 123 4567', 'x'), ('0917 123 4567', 'x'), ('86-13912345678', 'x'), ('139-1234-5678', 'x'), ('+886 912 345 678', 'x'), ('0912-345-678', 'x'), ('6123-4567', 'x'), ('Office: 6123 4567 ext 12', 'x'),
    ('M: +65 9876 5432 / O: 6876 5432', 'x'), ('Farah - 0137654321', 'name'), ('Ali 013.765.4321', 'name'), ('DID 03 7955 4321', 'x'), ('HP/WhatsApp: 8765 4321', 'x'), ('whatsapp me at 87654321', 'x'),
    ('sms 87654321 now', 'x'), ('tel:+6587654321', 'x'), ('farah_m@shop.example', 'x'), ('farah AT shop DOT com', 'x'), ('linkedin.com/pub/farah', 'x'), ('LinkedIn: farah-m', 'x'), ('facebook.com/farah.m', 'x'),
    ('www.instagram.com/farah.m/', 'x'), ('twitter.com/farahm', 'x'), ('tiktok.com/@farahm', 'x'), ('telegram @farahm', 'x'), ('Wechat ID farahm88', 'x'), ('wechat farahm88', 'x'), ('870212-10-5544', 'x'),
    ('870212105544', 'ic'), ('NRIC S7654321F', 'x'),
]
STAYS = [
    ('RM 9,123.45', 'price'), ('RM 8500-9500', 'x'), ('RM 9123', 'x'), ('S$ 6500 8500', 'x'), ('8000-9500', 'x'), ('6000-8000 BTU', 'x'), ('8000 x 6000 mm', 'size'), ('250 500 1000', 'x'), ('1998-2004', 'years'),
    ('2019-2024', 'x'), ('2026-12-23', 'x'), ('2026-12-23 14:30', 'x'), ('23/12/2026', 'x'), ('01-02-2026', 'x'), ('23.12.2026', 'x'), ('08:30-17:30', 'hours'), ('0900-1730', 'hours'), ('10:00 - 22:00', 'x'),
    ('ISO 9001-2015', 'x'), ('ISO 9001:2015', 'x'), ('9123 4567', 'order no'), ('91234567', 'order'), ('Order 91234567', 'x'), ('Order no. 9123 4567', 'x'), ('INV-2026-00123', 'x'), ('SO-91234567', 'x'),
    ('PO 60123456789', 'x'), ('60123456789', 'order number'), ('212-555-0147', 'part no'), ('SKU 212-555-0147', 'x'), ('AB-9123-4567', 'x'), ('LC1D09M7', 'x'), ('WH-1000XM5', 'x'), ('SM-S928BZTGXME', 'x'),
    ('9556001288561', 'barcode'), ('9556001288561', 'x'), ('885909950805', 'x'), ('0885909950805', 'x'), ('978-0-306-40615-7', 'x'), ('978 967 415 123 4', 'x'), ('9400 1000 0000 0000 0000 00', 'x'),
    ('8123 4567 1901 2345', 'x'), ('1Z999AA10123456784', 'x'), ('1 234 567', 'x'), ('1 234 567 890', 'x'), ('12,345,678', 'x'), ('9 123 456', 'x'), ('412,000 visitors', 'x'), ('91234567', 'visitors'),
    ('91234567', 'downloads'), ('91234567 views', 'x'), ('3.1390, 101.6869', 'x'), ('1.3521 103.8198', 'x'), ('6.8.9', 'x'), ('192.168.100.200', 'x'), ('0.5 kg', 'x'), ('0.12345678', 'x'), ('9123.4567', 'x'),
    ('6204-2RS', 'x'), ('HP 8000 printer', 'x'), ('HP 1234567 toner', 'x'), ('HP LaserJet 4102', 'x'), ('5 @ RM2', 'x'), ('@SUM(A1)', 'x'), ('=HYPERLINK(1)', 'x'), ('+1', 'x'), ('+10%', 'x'), ('+10 000 000', 'x'),
    ('+500', 'x'), ('Level 3 @Pavilion KL', 'x'), ('50450 Kuala Lumpur', 'address'), ('Lot 14, Jalan Contoh 7, 40000 Shah Alam', 'address'), ('Singapore 608526', 'address'), ('Blk 123 #08-1234', 'address'),
    ('B2-08-1234', 'x'), ('12 x 34 x 56', 'x'), ('M8 x 1.25 x 60', 'x'), ('220-240V 50/60Hz', 'x'), ('1200 1800 2400', 'x'), ('100-200-3000', 'x'), ('24-36 months', 'x'), ('2 4 6 8 10 12', 'x'),
    ('Model 6800-2345', 'x'), ('Part no: 415-555-2671', 'x'), ('6800 mAh', 'x'), ('16/32/64/128 GB', 'x'), ('ages 3-12', 'x'), ('room 12, joined 2019-04-01', 'x'), ('200 l/min', 'x'),
    ('https://shop.example/p/9123-4567', 'x'), ('https://shop.example/60123456789', 'x'), ('linkedin.com/company/acme', 'x'), ('S1234567A', 'x'), ('T5 8W 6500K', 'x'), ('6500K-4000K', 'x'), ('8765.43', 'x'),
    ('8765 4321 kg', 'x'), ('16800 RM', 'x'), ('A4 80gsm 500 sheets', 'x'), ('03-14', 'x'), ('007', 'x'), ('0012345678', 'x'), ('2024 2025', 'x'), ('Facebook: yes', 'x'), ('CAS 7732-18-5', 'x'), ('70-100-150', 'x'),
    ('RM 60 123 456 789', 'x'), ('4823716', 'x'), ('10345678', 'x'), ('3 for RM10', 'x'), ('6012 x 3456', 'x'), ('Batch 8123-4567', 'x'), ('9123 4567', '\u8ba2\u5355\u53f7'), ('91234567', '\u8d27\u53f7'),
    # the same
    ('RM 1,234,567.89', 'x'), ('SGD 8765 4321', 'x'), ('USD 6500-7500', 'x'), ('8,765 to 9,876', 'x'), ('6 to 8 weeks', 'x'), ('600 x 600 x 1200', 'x'), ('600x600x1200mm', 'x'), ('300-400-5000', 'x'),
    ('1200-1500 kg', 'x'), ('9000-12000 BTU/h', 'x'), ('2025/2026', 'x'), ('Q3 2026', 'x'), ('31 Dec 2026 23:59', 'x'), ('2026-12-23T10:15:00+08:00', 'x'), ('20261223', 'x'), ('Mon-Fri 0830-1730', 'x'),
    ('MS 1525:2014', 'x'), ('IP65 / IK08', 'x'), ('6ES7 214-1AG40-0XB0', 'x'), ('6205-2RS1', 'x'), ('NSK 6205', 'x'), ('CR2032', 'x'), ('DN150 PN16', 'x'), ('WD40EFRX-68N32N0', 'x'), ('8904109450235', 'x'),
    ('4 006381 333931', 'x'), ('ISBN 0-306-40615-2', 'x'), ('GTIN 09556001288561', 'x'), ('EP112233445MY', 'x'), ('6991234567890', 'tracking no'), ('JT 630002864925', 'x'), ('Lot 8765-4321', 'x'),
    ('REF: 8765 4321', 'x'), ('order #87654321', 'x'), ('PO-2026-8765', 'x'), ('A-1023-4455-B', 'x'), ('67 890 123', 'x'), ('8 765 432', 'x'), ('98,765,432 followers', 'x'), ('87654321', 'followers'),
    ('65,000 km', 'x'), ('65 000', 'x'), ('1.290270, 103.851959', 'x'), ('N 3 08 20 E 101 41 12', 'x'), ('12 V 7.2 Ah', 'x'), ('3 x 1.5 mm2', 'x'), ('100-240 V, 50-60 Hz', 'x'), ('Pack of 12, 24 or 48', 'x'),
    ('4.8 (1,234 reviews)', 'x'), ('99.9%', 'x'), ('-18 C to +5 C', 'x'), ('+5%', 'x'), ('No. 88, Jalan 1/2A', 'x'), ('10250 Penang', 'x'), ('#12-345', 'x'), ('Unit 6-1-23', 'x'), ('Level 12, Suite 1203', 'x'),
    ('201901012345', 'ssm no'), ('201901012345 (1312345-X)', 'registration'), ('T08FC1234A', 'x'), ('53012345X', 'uen'), ('v2.10.4', 'x'), ('RFC 9110', 'x'), ('64-bit', 'x'), ('802.11ax', 'x'), ('8765 pcs', 'x'),
    ('Windows 11 23H2', 'x'), ('5G 3500 MHz', 'x'), ('Price from 8765', 'x'), ('6500 7000 7500', 'x'), ('9001 14001 45001', 'x'), ('LED 8000 6500', 'x'), ('Contact time 30 min', 'x'), ('call 24 hours', 'x'),
    ('2 @ RM5', 'x'), ('by 5pm @ KL Sentral', 'x'), ('HP Envy 6420e', 'x'), ('HP 305 / 305XL', 'x'), ('T10 6000K 1200mm', 'x'),
]
REFUSED = [
    'phone', 'Phone No.', 'phoneNumber', 'hp', 'H/P', 'h.p.', 'HP no', 'no hp', 'nohp', 'handphone', 'hand phone', 'handphoneNo', 'mobile', 'manager mobile', 'tel', 'Tel.', 'tel_no', 'tel no 2', 'telephone', 'cell',
    'cell number', 'cellphone', 'fax', 'faks', 'nombor telefon', 'no. tel', 'notel', 'telefon bimbit', 'whatsapp', 'WhatsApp no', 'WA', 'wasap', 'wechat', 'we chat', 'telegram', 'email', 'e-mail', 'emel', 'e mel',
    'mail', 'linkedin', 'LinkedIn URL', 'facebook', 'fb', 'instagram', 'ig', 'twitter', 'tiktok', 'social media', 'socials', 'media sosial', 'contact', 'contact no', 'contacts', 'kontak', 'hubungi', 'home address',
    'residential address', 'alamat rumah', 'alamat kediaman', 'ic', 'IC no', 'i/c', 'nric', 'mykad', 'no kad pengenalan', 'no. k/p', 'passport', 'date of birth', 'dob', 'tarikh lahir', 'umur', 'gaji',
    '\u7535\u8bdd', '\u624b\u673a\u53f7', '\u8054\u7cfb\u65b9\u5f0f', '\u5fae\u4fe1\u53f7', '\u90ae\u7bb1', '\u4f20\u771f', '\u8eab\u4efd\u8bc1\u53f7', '\u4f4f\u5740', 'QQ', 'p h o n e', 'e m a i l', 'pho\u200bne',
    '\uff48\uff50', 'LINE ID', 'skype', 'age', 'salary', 'personal details', 'X handle', 'username', 'PIC contact', 'sales hotline', 'T/F', 'telefon pejabat', 'e-mel rasmi', 'wechat id', 'home addr', 'place of residence', 'tempat tinggal',
]
ALLOWED = [
    'name', 'product', 'price', 'in stock', 'colour', 'size', 'weight', 'address', 'alamat', 'branch', 'hours', 'opening hours', 'hotel', 'smartphone', 'headphones', 'microphone', 'model', 'sku', 'barcode',
    'order no', 'number', 'description', 'brand', 'width', 'flow', 'covers', 'dries in', 'stall', 'cost per day', 'about', 'agent', 'manager', 'title', 'date', 'venue', 'website', 'url', 'contact lens', 'package',
    'storage', 'average', 'page', 'language', 'image', 'engine', 'horsepower', 'power', 'voltage', 'battery cell type', 'line', 'lines', 'online', 'profile', 'steel profile', 'door handle', 'finish', 'final price',
    'wall', 'watt', 'water', 'fabric', 'magic', 'topic', 'dates', 'rating', 'reviews', 'speed', 'telescopic length', 'cellulose', 'mailbox size', 'facade', 'fbm', '\u540d\u79f0', '\u4ef7\u683c', '\u5730\u5740',
    '\u5e93\u5b58', '\u54c1\u724c', '\u578b\u53f7', 'harga', 'saiz', 'warna', 'nama', 'tempat', 'jenama', 'xbox', 'fan', 'signal', 'threadsize', 'seat', 'stage', 'ticket', 'ice', 'mobility', 'social enterprise', 'pressure hPa', 'telescope', 'agency', 'packaging', 'branch address', 'telemetry',
]


@pytest.mark.parametrize(("value", "column"), OUT)
def test_a_way_to_reach_a_person_is_taken_out(value: str, column: str) -> None:
    got = cover(value, column)
    assert HIDDEN in got and sum(c.isdigit() for c in got.replace("608526", "")) <= 2 and "siti" not in got.replace("Siti", "").lower() and "farah" not in got.replace("Farah", "").lower(), got


@pytest.mark.parametrize(("value", "column"), STAYS)
def test_a_price_a_size_a_date_or_a_code_stays(value: str, column: str) -> None:
    assert cover(value, column) == value


@pytest.mark.parametrize("name", REFUSED)
def test_a_column_about_reaching_a_person_is_refused(name: str) -> None:
    assert personal(name)
    with pytest.raises(WebError, match="does not collect contact details"):
        web_collect.columns_of("product, " + name)


@pytest.mark.parametrize("name", ALLOWED)
def test_an_ordinary_column_is_not_refused(name: str) -> None:
    assert not personal(name) and web_collect.columns_of(name)


def test_only_the_number_goes_and_the_words_round_it_stay() -> None:
    assert cover("Siti (sales), 9123 4567, room 12", "about") == f"Siti (sales), {HIDDEN}, room 12"
    assert cover("Call (03) 1234 5678 or +60 12-345 6789.", "about") == f"Call {HIDDEN} or {HIDDEN}."
    assert cover("WeChat: siti88, open 9 to 5", "about") == f"WeChat: {HIDDEN}, open 9 to 5"


def test_a_heading_about_people_fills_no_other_column() -> None:
    """"Phone number" has the word number in it, and so had the column for the code of a product."""
    page = web_text.clean("<h1>Agents</h1><table><tr><th>Name</th><th>Phone number</th></tr><tr><td>Siti</td><td>91234567</td></tr></table><p>Mobile number: 91234567</p>")
    assert "91234567" not in str(web_collect.by_rule(page, ["name", "code"])) + str(web_collect.by_rule(page, ["name", "number"]))


@pytest.mark.parametrize("value", ["1 " * 1000 + "a", "9123 " * 400, "a@" * 1000, "(1" * 1000, "tel " * 500, "x at " * 400, "1" * 2000 + "a"])
def test_no_value_can_hold_it_up(value: str) -> None:
    start = time.monotonic()
    cover(value, "about")
    assert time.monotonic() - start < 1
