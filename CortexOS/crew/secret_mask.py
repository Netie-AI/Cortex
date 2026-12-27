"""Find a password, a key or a card number that somebody pasted, and cover it.

``mask(text)`` gives the text with each one replaced by ``[hidden: a key]`` and the kinds found.
Call it on what a person writes in a chat or a doc before the text is stored or sent to a
model. The person is told to use the Vault page (``TELL``). The value is not kept, counted by
content or logged.

Three rules, from sure to less sure:

1. A known shape: the prefixes that services give their keys, a private key block, a token with
   three parts, a sign-in inside an address (``https://name:password@host``).
2. A word that says so: ``password: ...``, ``kata laluan ...``, ``TAC: ...``, a secret label in Chinese. What
   follows must look like something a person would type into a password box, so "password
   reset", "password: ask Mei" and "the password is wrong" stay as they are.
3. A card: 13 to 19 digits that begin like a card, have the right length for that brand and pass
   the Luhn check, and that no word before them calls an invoice, an account or a phone.

Not caught, on purpose or not yet: a plain word after "password:" (it may be "required"), and a
password with no word near it that says so.

Where it stands. What a person writes is covered in the request (``vault_routes.Covered``). The stores
cover once more what reaches them by another way, such as a form's answer or a row of a file: ``kept``. All
that goes to a model is covered at the one place where a model is called: ``covered_calls``. A file that is
added stays as it is; ``in_file`` only notes what is in it, so that the person is told. Whatever ``kept``
and ``in_file`` find while a request is answered is told to the person who made it.

Business numbers stay: invoice, order, phone, bank account, IC, company number, tracking, IBAN.
Measured in tests/test_crew_secret_mask.py on a set made for it.
"""

from __future__ import annotations

import functools
import hashlib
import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

TELL = (
    "I covered a {what} in your message, so it was not saved or sent to a model. Put it in the Vault page instead: "
    "a helper can then use it without seeing it. If it was real, change it, because it was typed in the open."
)
KEY, PASSWORD, CARD = "key", "password", "card number"
MAX = 400_000

_KEY_SHAPES = re.compile(
    r"""
    -----BEGIN[ ][A-Z ]*PRIVATE[ ]KEY-----.*?(?:-----END[ ][A-Z ]*PRIVATE[ ]KEY-----|\Z)
  | \b(?:sk|rk|pk)[-_](?:ant|proj|or|live|test|svcacct|admin)[-_][A-Za-z0-9_-]{8,}
  | \bsk-[A-Za-z0-9]{20,}
  | \bwhsec_[A-Za-z0-9]{16,}
  | \b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,})
  | \b(?:gsk|hf|nvapi|csk|xai|tvly|pplx|r8|dop_v1|npm|pypi|ovc|ovt|ov|ovlease)[-_][A-Za-z0-9_-]{16,}
  | \bAIza[A-Za-z0-9_-]{30,}
  | \bya29\.[A-Za-z0-9_-]{20,}
  | \bGOCSPX-[A-Za-z0-9_-]{16,}
  | \b(?:AKIA|ASIA)[A-Z0-9]{16}\b
  | \bxox[abeprs]-[A-Za-z0-9-]{10,}
  | \bxapp-[A-Za-z0-9-]{10,}
  | \bshp(?:at|ca|pa|ss)_[a-fA-F0-9]{16,}
  | \bpat-(?:na|eu|ap)\d-[0-9a-f-]{20,}
  | \bpat[A-Za-z0-9]{14}\.[a-f0-9]{32,}
  | \bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}
  | \b\d{8,10}:AA[A-Za-z0-9_-]{30,}
  | \beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}
    """,
    re.X | re.S,
)
_IN_ADDRESS = re.compile(r"(?P<before>\b[a-z][a-z0-9+.-]{1,20}://[^\s/:@]{1,100}:)(?P<it>[^\s/@]{3,200})(?=@[^\s@])", re.I)

# After any of these words, and a mark or "is", comes the secret itself.
_WORDS = (
    r"(?:app[ _-]?|admin[ _-]?|wi-?fi[ _-]?|login[ _-]?|db[ _-]?|email[ _-]?|smtp[ _-]?|new[ _-]?|temp(?:orary)?[ _-]?|my[ _-]?)*"
    r"(?:password|passwort|passwd|passcode|pass[ _-]?phrase|pwd|pw|(?<!boarding )(?<!gate )(?<!day )(?<!month )(?<!visitor )(?<!entry )(?<!season )(?<!bus )pass|kata[ _-]?laluan|katalaluan|kata[ _-]?sandi)"
    r"|(?:api|secret|access|private|client|auth|bearer|signing|webhook|encryption|service)[ _-]?(?:key|token|secret)"
    r"|(?:api|access|refresh|auth|bearer|session)[ _-]?token|client[ _-]?secret|secret|token"
)
_CJK = r"(?:\u5bc6\u7801|\u5bc6\u78bc|\u53e3\u4ee4|\u5bc6\u94a5|\u5bc6\u9470)"
_SAID = re.compile(
    rf"(?P<before>(?:(?<![A-Za-z0-9])(?P<word>{_WORDS})(?:\s*\([^)\n]{{1,30}}\)|[ ](?:for|to|of|on|untuk|bagi)[ ][^\n:=]{{1,30}}?|(?:[ ][^\s:=]{{1,15}}){{1,2}}(?=\s*[:=]))?[\"']?"
    r"(?:\s*(?:[:=]|=>|->|\uff1a)\s*|(?:'s|\s+(?:is|ialah|adalah))\s*:?\s+(?:now\s+)?)"
    rf"|(?P<cjk>{_CJK})\s*(?:\u662f|[:=\uff1a])\s*))"
    r"(?P<quote>[\"'`]?)(?P<it>[^\s\"'`<>,\uff0c\u3002]{4,200})",
    re.I,
)
# The same word with no mark after it. Only letters and digits together count here.
_SAID_PLAIN = re.compile(
    rf"(?:(?<![A-Za-z0-9])(?:password|passwd|passcode|pwd|pw|(?<!boarding )(?<!gate )(?<!bus )pass|kata[ _-]?laluan|katalaluan|kata[ _-]?sandi)(?:\s+(?:-|to|ke|as|now|tukar ke|changed to|baru))?\s+|{_CJK}\s*)"
    r"(?P<it>(?=\S*[A-Za-z])(?=\S*\d)[^\s\"'`<>,/\\\uff0c\u3002]{6,60})(?=[\s,.;!?]|$)",
    re.I,
)
#: A long run of capitals, small letters and digits right after a word for a key.
_LONG_RUN = re.compile(r"(?i:\b(?:key|token|bearer|secret|kunci)\b|\u94a5|\u4ee4\u724c)[\"']?\s*[:=]?\s+[\"']?(?P<it>(?=[A-Za-z0-9_-]*[a-z])(?=[A-Za-z0-9_-]*[A-Z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{24,200})")
_CODE = re.compile(
    r"(?<![A-Za-z0-9])(?:pin|otp|tac|one[ -]time (?:code|password)|verification code|security code|cvv2?|cvc|\u9a8c\u8bc1\u7801)"
    r"(?:\s*[:=\uff1a]\s*|\s+(?:is|ialah|adalah)\s+|\s*\u662f\s*)(?P<it>\d{3,8})(?![\d-])|(?<![A-Za-z0-9])(?:cvv2?|cvc)\s+(?P<cvv>\d{3,4})(?!\d)",
    re.I,
)
_BESIDE_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}\s*[/|:]\s*(?P<it>[^\s\"'`<>/|]{6,60})")
_APP_PASSWORD = re.compile(r"(?<![a-z])[a-z]{4}(?: [a-z]{4}){3}(?![a-z])")
_PLACEHOLDER = re.compile(r"[*\u2022xX.\u2026_-]{3,}|\$\{?[A-Za-z_]+\}?|\{\{?.*|\[.*|<.*|os\.environ.*|process\.env.*", re.S)

_DIGITS = re.compile(r"(?<![\w.+/-])\d(?:[ -]?\d){12,18}(?![\w/-]|\.\d)")
#: A word near before the number that says it is something else.
_NOT_A_CARD = re.compile(
    r"(?:inv(?:oice)?|invois|order|pesanan|po|so|do|quote|quotation|ref(?:erence)?|rujukan|receipt|resit|acc(?:oun)?t|a/c|akaun|bank|iban|swift|"
    r"tel|phone|mobile|hp|fax|whatsapp|ic|nric|mykad|ssm|reg(?:istration)?|brn|sst|gst|tin|vat|uen|tracking|awb|consignment|parcel|"
    r"serial|sn|s/n|imei|batch|lot|sku|barcode|ean|gtin|upc|item|ticket|case|policy|member(?:ship)?|customer|cust|supplier|meter|id|no\.? pekerja|"
    r"transaction|txn|transfer|duitnow|jompay|biller|cheque|cek|loan|\u8ba2\u5355|\u53d1\u7968|\u8d26\u53f7|\u8d26\u6237|\u7535\u8bdd|\u5355\u53f7|\u53c2\u8003)"
    r"[\s.#:/_\-\w\uff1a]{0,24}$",
    re.I,
)
_A_CARD = re.compile(
    r"(?:card|kad|visa|master ?card|amex|american express|jcb|unionpay|debit|credit|cvv|cvc|\u5361\u53f7|\u4fe1\u7528\u5361|\u94f6\u8054)"
    r"[^\n]{0,30}$",
    re.I,
)


@dataclass(frozen=True)
class Masked:
    text: str
    found: tuple[str, ...]

    @property
    def tell(self) -> str:
        """What to say to the person, or nothing."""
        return TELL.format(what=" and a ".join(dict.fromkeys(self.found))) if self.found else ""


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _brand_fits(d: str) -> bool:
    """The first digits and the length that go together. A random long number seldom has both."""
    n, two, four = len(d), int(d[:2]), int(d[:4])
    if d[0] == "4":
        return n in {13, 16, 19}
    if 51 <= two <= 55 or 2221 <= four <= 2720:
        return n == 16
    if two in {34, 37}:
        return n == 15
    if four == 6011 or two == 65 or 3528 <= four <= 3589:
        return n in {16, 19}
    if two == 62:
        return 16 <= n <= 19
    return two in {36, 38, 39} and n == 14


def _is_card(match: re.Match[str], label: str) -> bool:
    raw, before = match.group(), match.string[max(0, match.start() - 48) : match.start()].split("\n")[-1]
    before = f"{label} {before}" if label and match.start() < 24 else before
    digits = re.sub(r"\D", "", raw)
    if len(set(digits)) < 2 or not _brand_fits(digits) or not _luhn(digits):
        return False
    if _A_CARD.search(before):
        return True
    if _NOT_A_CARD.search(before) or re.match(r"\s*(?:IDR|VND|KRW|rupiah|units?|pcs|kWh)\b", match.string[match.end() : match.end() + 12], re.I):
        return False
    groups = re.split(r"[ -]", raw)
    # Nobody said what it is: written in one piece or in the groups that are printed on a card.
    return len(groups) == 1 or all(len(g) == 4 for g in groups[:-1]) or [len(g) for g in groups] in ([4, 6, 5], [4, 6, 4])


def _kinds(value: str) -> int:
    return sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))


#: After "key", "token" or "pass", which are also things one can hold: a price, a size, or the number on a tag.
_THING = re.compile(r"(?:RM|MYR|USD|SGD|US\$|S\$|\$)\d[\d.,]*|\d[\d.,]*(?:mm|cm|m|kg|g|ml|l|pcs|units?|days?|x\d+)|[A-Z]{1,4}-?\d{1,6}[A-Z]?(?:-\d{1,4})?")


def _typed_like_a_password(value: str, word: str, quoted: bool) -> bool:
    """Whether what follows the word is the thing itself and not the rest of a sentence."""
    value = value.rstrip(".;:!?)")
    if not quoted and _THING.fullmatch(value) and re.search(r"(?:^|[ _-])(?:pass|key|token)(?:$|[ _-])", word, re.I) and not re.search(r"wi-?fi|login|admin", word, re.I):
        return False
    if len(value) < 4 or _PLACEHOLDER.fullmatch(value) or "://" in value:
        return False
    if re.fullmatch(r"[A-Za-z]:?[\\/].*|[~.]?/.*|.*\.(?:pdf|docx?|xlsx?|txt|png|jpe?g|csv)", value, re.I):
        return False  # a file about passwords
    kinds = _kinds(value)
    if quoted or kinds >= 3 or (kinds >= 2 and re.search(r"\d", value)):
        return True
    if value.isdigit():
        return bool(re.search(r"pass|pwd|pw|laluan|sandi", word, re.I)) or not word  # "token: 4000" is a count
    return len(value) >= 16 and " " not in value and not re.search(r"[-_/]", value)  # one long run, not a word


def mask(text: str, label: str = "") -> Masked:
    """The text with every secret covered, and what kinds they were, in order.

    ``label`` is the name of the field the text came from, such as "bank account".
    """
    if not isinstance(text, str) or not text:
        return Masked(text, ())
    if len(text) > MAX:  # in pieces, cut where a line ends
        cut = text.rfind("\n", MAX // 2, MAX) + 1 or MAX
        first, rest = mask(text[:cut], label), mask(text[cut:], label)
        return Masked(first.text + rest.text, first.found + rest.found)
    found: list[tuple[int, int, str]] = []
    taken = bytearray(len(text))

    def take(start: int, end: int, what: str) -> None:
        if start < end and not any(taken[start:end]):
            taken[start:end] = b"\1" * (end - start)
            found.append((start, end, what))

    head = text
    for m in _KEY_SHAPES.finditer(head):
        take(m.start(), m.end(), KEY)
    for m in _IN_ADDRESS.finditer(head):
        take(m.start("it"), m.end("it"), PASSWORD)
    for m in _SAID.finditer(head):
        word = m["word"] or ""
        what = PASSWORD if m["cjk"] or re.search(r"pass|pwd|pw|laluan|sandi", word, re.I) else KEY
        spaced = _APP_PASSWORD.match(head, m.start("it"))
        if spaced and what == PASSWORD:
            take(spaced.start(), spaced.end(), what)
        elif _typed_like_a_password(m["it"], word, bool(m["quote"])) or (
            what == PASSWORD and "=" in m["before"][-1:] and re.fullmatch(r"[A-Za-z]{6,40}", m["it"])
        ):
            take(m.start("it"), m.start("it") + len(m["it"].rstrip(".;:!?)")), what)
    for m in _SAID_PLAIN.finditer(head):
        number = re.fullmatch(r"[A-Z]{1,5}[-/]?\d[\d/-]*", m["it"].rstrip(".;:!?)"))  # "pass INV2026001 to accounts"
        if not number and _typed_like_a_password(m["it"], "password", False):
            take(m.start("it"), m.start("it") + len(m["it"].rstrip(".;:!?)")), PASSWORD)
    for m in re.finditer(r"(?i)\bapp[ -]?password\s+", head):
        if groups := _APP_PASSWORD.match(head, m.end()):
            take(groups.start(), groups.end(), PASSWORD)
    for m in _BESIDE_EMAIL.finditer(head):
        if _kinds(m["it"]) >= 3 and re.search(r"\d", m["it"]):
            take(m.start("it"), m.end("it"), PASSWORD)
    for m in _CODE.finditer(head):
        take(*m.span("it" if m["it"] else "cvv"), "code")
    for m in _LONG_RUN.finditer(head):
        take(m.start("it"), m.end("it"), KEY)
    for m in _DIGITS.finditer(head):
        if _is_card(m, label):
            take(m.start(), m.end(), CARD)
    if not found:
        return Masked(text, ())
    found.sort()
    out, at = [], 0
    for start, end, what in found:
        out += [text[at:start], f"[hidden: a {what}]"]
        at = end
    return Masked("".join(out) + text[at:], tuple(what for _, _, what in found))


_BLOB = re.compile(r"(?:data:[^,]{1,100},)?[A-Za-z0-9+/=_-]{2000,}")


def mask_all(value: Any, label: str = "") -> tuple[Any, tuple[str, ...]]:
    """The same for every text inside lists and dicts, such as the blocks of a doc. A packed file stays."""
    if isinstance(value, str):
        if _BLOB.fullmatch(value):
            return value, ()
        done = mask(value, label)
        return done.text, done.found
    if isinstance(value, list):
        pairs = [mask_all(v, label) for v in value]
        return [v for v, _ in pairs], tuple(w for _, f in pairs for w in f)
    if isinstance(value, dict):
        held = {k: mask_all(v, str(k).replace("_", " ")) for k, v in value.items()}
        return {k: v for k, (v, _) in held.items()}, tuple(w for _, f in held.values() for w in f)
    return value, ()


# -- the places where text is kept, and the one where it goes to a model ------------------------

FILE = "in a file"
_NOTED: ContextVar[list[str] | None] = ContextVar("secret_mask_noted", default=None)


def noting() -> list[str]:
    """Start a list for one request. What is found while it is answered is added to it, also in its threads."""
    noted: list[str] = []
    _NOTED.set(noted)
    return noted


def _note(found: tuple[str, ...], where: str = "") -> None:
    noted = _NOTED.get()
    if noted is not None:
        noted += [w for w in dict.fromkeys(f"{what} {where}".strip() for what in found) if w not in noted]


def kept(value: Any, label: str = "") -> Any:
    """``value`` as a store may keep it. The person whose request it is gets told what was covered."""
    done, found = mask_all(value, label)
    _note(found)
    return done


def in_file(text: str) -> None:
    """A file with a secret in it stays as it is. The person who added it is told once, when adding it."""
    _note(mask(text).found, FILE)


_CLEAN: OrderedDict[bytes, None] = OrderedDict()  # digests of long texts that hold nothing: a job sends the same ones again and again


def _for_a_model(value: Any, label: str = "") -> Any:
    if isinstance(value, str):
        if len(value) < 400:
            return mask_all(value, label)[0]
        mark = hashlib.sha256(f"{label}\n{value}".encode("utf-8", "surrogatepass")).digest()
        if mark in _CLEAN:
            return value
        done, found = mask_all(value, label)
        if not found:
            _CLEAN[mark] = None
            while len(_CLEAN) > 4000:
                _CLEAN.popitem(last=False)
        return done
    if isinstance(value, list):
        return [_for_a_model(v, label) for v in value]
    if isinstance(value, dict):
        return {k: v if k in {"id", "tool_call_id", "role", "type", "extra_content"} else _for_a_model(v) for k, v in value.items()}
    return value


def covered_calls(chat: Callable[..., Awaitable[Any]], on: Callable[[], bool]) -> Callable[..., Awaitable[Any]]:
    """The call to a model, with every secret in its messages covered. ``on`` is asked at each call."""

    @functools.wraps(chat, updated=("__dict__",) if hasattr(chat, "__dict__") else ())
    async def call(model: Any, messages: Any, *args: Any, **more: Any) -> Any:
        return await chat(model, _for_a_model(messages) if on() else messages, *args, **more)

    return call
