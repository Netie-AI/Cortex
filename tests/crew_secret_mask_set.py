"""The set that the masking is measured on. Made up here: no real key, person or company.

Keys are put together while it runs, from a fixed seed, so no file holds one and a secret scanner
has nothing to stop. ``secrets()`` gives ``(text, the secret in it)``. ``ordinary()`` gives texts that
have to stay exactly as they are, many of them with long numbers, some of which pass the card check.
"""

from __future__ import annotations

import random
import string

LOW, UP, NUM = string.ascii_lowercase, string.ascii_uppercase, string.digits
MIX, HEX = LOW + UP + NUM, NUM + "abcdef"


def _luhn_end(body: str) -> str:
    for last in NUM:
        total = 0
        for i, c in enumerate(reversed(body + last)):
            n = int(c) * (1 + i % 2)
            total += n - 9 if n > 9 else n
        if total % 10 == 0:
            return body + last
    raise AssertionError


def secrets(seed: int = 7) -> list[tuple[str, str]]:
    r = random.Random(seed)

    def some(n: int, of: str = MIX) -> str:
        return "".join(r.choice(of) for _ in range(n))

    def card(start: str, n: int) -> str:
        return _luhn_end(start + some(n - 1 - len(start), NUM))

    def four(d: str) -> str:
        return " ".join(d[i : i + 4] for i in range(0, len(d), 4))

    keys = [
        "sk-" + "ant-api03-" + some(40), "sk-" + "proj-" + some(44), "sk-" + some(48), "sk-" + "or-v1-" + some(64, HEX),
        "gsk" + "_" + some(52), "AIza" + some(35), "sk" + "_live_" + some(24), "rk" + "_test_" + some(24), "gh" + "p_" + some(36),
        "github" + "_pat_" + some(60), "xo" + "xb-" + some(11, NUM) + "-" + some(24), "AKIA" + some(16, UP + NUM), "shp" + "at_" + some(32, HEX),
        "pat-" + "na1-" + some(8, HEX) + "-" + some(12, HEX), "pat" + some(14) + "." + some(64, HEX), "SG." + some(22) + "." + some(43),
        some(10, NUM) + ":AA" + some(33), "eyJ" + some(20) + ".eyJ" + some(40) + "." + some(43), "hf" + "_" + some(34), "nvapi-" + some(60),
        "csk-" + some(40), "xai-" + some(60), "glpat-" + some(20), "sk-" + some(32, HEX), "ov" + "_" + some(40), "whsec_" + some(32), "GOCSPX-" + some(28),
    ]
    around = ["use this key {}", "{}", "here is our key: {} thanks", "Boleh guna kunci ini {} untuk Groq?", "\u8fd9\u662f\u6211\u7684key {} \u5e2e\u6211\u8bbe\u7f6e",
              "OPENAI_API_KEY={}", "curl -H 'Authorization: Bearer {}' https://api.example.com", "Key ({}) is in the sheet too."]
    out = [(around[i % len(around)].format(k), k) for i, k in enumerate(keys)]
    out += [(around[(i + 3) % len(around)].format(k), k) for i, k in enumerate(keys)]
    block = "-----BEGIN " + "PRIVATE KEY-----\n" + "\n".join(some(64) for _ in range(6)) + "\n-----END " + "PRIVATE KEY-----"
    out.append((f"the server key\n{block}\nplease install", block.split("\n")[3]))

    chosen = ["Kedai@2026", "teratai88!", "Sunway#1234", "hunter2hunter2", "Mei-Ling_1990", "Passw0rd", "Qwerty123", "ilovedurian99", "888888", "R4mbutan$",
              "correcthorsebatterystaple", "Bukit.Bintang7", "abc12345", "S3lamat!Pagi", "nasi lemak"]
    said = ["password: {}", "Password is {}", "the wifi password is {}", "pw: {}", "pwd={}", "email office@kedai.example password: {}", "kata laluan: {}",
            "Kata laluan ialah {}", "\u5bc6\u7801\uff1a{}", "\u5bc6\u7801\u662f{}", "my new password is {} please log in", "login admin / password: {}", 'PASSWORD="{}"',
            "The password for the POS is: {}", "passcode: {}", "db password -> {}", "username: jia\npassword: {}", "Password:{}, and use port 993"]
    i = 0
    for one in chosen[:-1]:
        for _ in range(3):
            out.append((said[i % len(said)].format(one), one))
            i += 1
    out.append(("app password: abcd efgh ijkl mnop", "abcd efgh ijkl mnop"))
    out.append(('password: "nasi lemak 5am"', "nasi lemak 5am"))
    out += [(t.format(k), k) for t, k in (
        ("api key: {}", some(32)), ("client secret = {}", some(40)), ("access token: {}", some(36, HEX)), ("API_SECRET={}", some(24)),
        ("the api key is {}", some(20)), ("secret: {}", some(30)), ("token: {}", some(40, HEX)), ("private key: {}", some(64, HEX)),
        ("postgres://app:{}@db.kedai.example:5432/sales", "s3cr3t" + some(6)), ("https://jia:{}@files.kedai.example/x", some(12)),
        ("smtp password: {}", some(14)), ("webhook secret: {}", some(28)))]

    cards = [card("4", 16), card("52", 16), card("2221", 16), card("37", 15), card("6011", 16), card("3528", 16), card("62", 16), card("4", 16), card("55", 16), card("4", 19)]
    ways = ["my card is {}", "card number: {} exp 09/27 cvv 123", "Visa {}", "please pay with {}", "{}", "nombor kad {}", "\u5361\u53f7 {}", "charge {} for the printer",
            "Mastercard {} under Mei Tan", "kad kredit {} tamat 01/28"]
    for n, c in enumerate(cards):
        for m in range(3):
            shown = [c, four(c), four(c).replace(" ", "-")][m]
            out.append((ways[(n + m * 3) % len(ways)].format(shown), shown))
    amex = card("34", 15)
    out.append((f"amex {amex[:4]} {amex[4:10]} {amex[10:]}", amex[4:10]))
    return out


def ordinary(seed: int = 11) -> list[str]:
    r = random.Random(seed)

    def num(n: int, start: str = "") -> str:
        return start + "".join(r.choice(NUM) for _ in range(n - len(start)))

    def four(d: str) -> str:
        return " ".join(d[i : i + 4] for i in range(0, len(d), 4))

    out: list[str] = []
    for _ in range(12):  # each numbered text many times, so chance has its say
        out += [
            f"Invoice INV-2026-{num(6)} for RM {r.randint(100, 99999):,}.50 is due on 15/01/2027", f"Invoice no. {num(16, '4')} is still open",
            f"Please pay to Maybank {num(12, '5')} Teratai Trading Sdn Bhd", f"Maybank {four(num(12, '1'))}", f"CIMB account {num(10, '8')}", f"RHB a/c {num(14, '2')}",
            f"Public Bank acc no: {num(10, '3')}, ref INV{num(5)}", f"Account number: {num(16, '5')}", f"Bank account {four(num(16, '4'))} (OCBC)", f"AmBank {num(13, '8')}",
            f"Call Mei at +60 12-{num(3)} {num(4)}", f"012-{num(7)} or 03-{num(4)} {num(4)}", f"+65 {num(4, '9')} {num(4)}", f"WhatsApp 601{num(8)} and 601{num(9)}",
            f"IC {num(6)}-14-{num(4)}", f"SSM 2019{num(8)} (1234567-X)", f"Order {num(13)} left the store", f"Tracking no. {num(16, '6')}", f"DHL waybill {num(10)}",
            f"PO {num(8)} x 20 cartons, SO {num(8)}", f"Barcode {num(13, '955')}", f"IMEI {num(15, '35')}", f"SKU 4{num(15)} qty 12", f"IBAN GB{num(2)} NWBK {four(num(14))}",
            f"DuitNow reference {num(18, '2026')}", f"JomPAY biller code {num(5)} ref-1 {num(16, '4')}", f"\u53d1\u7968 {num(16, '4')} \u8bf7\u4ed8\u6b3e", f"\u94f6\u884c\u8d26\u53f7 {num(16, '6')}", f"Akaun Maybank {num(12, '5')} untuk bayaran",
            f"Timestamp {num(13, '17')} in the log", f"Total 2026: {num(4)} {num(4)} {num(4)} units over three years",
        ]
    out += [
        "I forgot my password, can you help?", "Please reset the password for the POS", "The password is wrong", "password is required", "Password: ask Mei for it",
        "password: see the vault", "Is the password still the same as last year?", "The password is not in this email", "Password must be at least 12 characters", "password is expired",
        "We changed the wifi password yesterday", "Kata laluan salah, cuba lagi", "Kata laluan ialah tanggungjawab anda", "\u5bc6\u7801\u9519\u8bef\uff0c\u8bf7\u91cd\u8bd5", "\u8bf7\u4e0d\u8981\u628a\u5bc6\u7801\u53d1\u7ed9\u522b\u4eba", "\u5bc6\u7801\u662f\u4ec0\u4e48\uff1f",
        "The secret is good stock and early mornings", "Secret: always taste the soup twice", "The secret is consistency", "Our secret recipe: more butter", "token: 4000 per call", "max token: 8192",
        "The token is expired, sign in again", "Token of appreciation: a small gift", "The key is communication", "API key: not set yet", "api key: ask the vendor", "Where do I find the API key?",
        "The access token is missing", "Pass: 34, fail: 2", "pass: yes", "passing rate: 92.5%", "pass is needed at the gate", "Boarding pass: SQ117 seat 23A", "Password policy: rotate every 90 days",
        "password: ********", "password: <your password>", "PASSWORD=${DB_PASSWORD}", "password: [hidden: a password]", "Password file: passwords.xlsx", "password: C:\\Users\\jia\\list.txt",
        "See https://example.com/reset-password?step=2", "https://github.com/netie-ai/cortex/pull/575", "Read docs/passwords.md and tell me", "ssh to 192.168.1.20 port 22", "Meet at 14:30, room 3-12",
        "SKU TT-4411-RED-XL has 12 left", "commit 5217cac8f0e2b1d4a6c7e9f01234567890abcdef broke the build", "sha256 " + "0f" * 32, "uuid 3f2a1b2c-9d4e-4f5a-8b6c-7d8e9f0a1b2c", "Batch SK-2026-0091 is late",
        "sk-learn is a library", "Our order SK-CHOC-250G-X12 is short", "The hf band is noisy", "hf_reports_monthly", "xai is a company", "AIza is not a word", "pat-na is a park", "eyJust a typo",
        "Sales were 1234567890123 rupiah last year", "GPS 3.139003, 101.686852", "Version 2026.12.22.1704", "Dimensions 1200x800x600", "RM 4,111,111.11 in total", "Date range 20260101-20261231",
        "0123456789 0123456789", "1111 1111 1111 1111 is not a number we use", "4000 0000 units and 1000 2000 boxes", "Card stock: 300 gsm, 5000 sheets", "Business card order 2,000 pcs", "Credit note CN-000123 for RM 500",
        "Credit limit 50000 for customer 300123", "Debit advice 2026/12/0043", "The visa takes 14 days to process", "Visa application number 2026123456789", "Loyalty card members: 1,204",
        "Phone list: 0123456789, 0198765432, 0171234567", "Fax 03-7955 1234, tel 03-7955 1235", "Meter reading 4539148803436467 kWh serial", "Customer id 4539578763621486 has no email", "Login with your email and press Next",
        "username: jia.oh", "user: office@kedai.example", "Our WiFi name is KedaiTeratai_5G", "PIN pad is broken", "Please bring your access card", "Key account manager: Mei Tan", "Private: do not share this quote",
    ]
    return out
