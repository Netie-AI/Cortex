"""Words packed so that nobody sees them: base64, base32, hex, numbers for letters, turned round, letters moved by thirteen.

``readings(text)`` gives what such pieces say once they are opened, so that the record can be looked for in it.
``packed(text)`` gives the pieces that look like a packed text even when nobody can open them.
``unseen(text)`` takes out letters that have no shape, which a person could not see in a question.

It cannot see everything: a list of agreed words, or a piece that was locked with a key and looks like an ordinary
name, goes by. The question to a person and the list of what went out stay the last word.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
from urllib.parse import unquote

MOST = 2000
_RUN = re.compile("[^\x00-\x1f\x7f\ufffd]{4,}")
_NUMBERS = re.compile(r"(?<!\d)(?:3[2-9]|[4-9]\d|1[01]\d|12[0-6])(?:[^0-9A-Za-z]{1,3}(?:3[2-9]|[4-9]\d|1[01]\d|12[0-6])(?!\d)){4,}")
_HEX_ID = re.compile(r"(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{16,}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)
#: Two letters that often stand together, in English, Malay, German, French, Spanish and in names written from Chinese and Japanese.
_PAIRS = frozenset(
    "ab ac ad af ag ai ak al am an ap ar as at au av aw ay ba be bi bl bo br bs bu ca cc ce ch ci ck cl co cr cs ct cu cy da dd de dg di do dr ds du dy ea eb ec ed ee ef eg ei ek el em en eo ep er es et eu ev ew ex ey "
    "fa fe ff fi fo fr ft fu ga ge gg gh gi gl gn go gr gs gu ha he hi ho hr ht hu ia ib ic id ie if ig ij ik il im in io ip ir is it iv iz ja je ji jo ju ka ke ki kn ks ku la ld le li ll lm lo ls lt lu ly ma mb me mi mm mo mp ms mu my "
    "na nc nd ne ng ni nj nk nn no ns nt nu ny oa ob oc od of og oh oi ok ol om on oo op or os ot ou ov ow oy pa pe ph pi pl po pp pr ps pt pu qu ra rc rd re rg ri rk rl rm rn ro rr rs rt ru ry sa sc se sh si sk sl sm so sp ss st su sw sy "
    "ta te th ti tl to tr ts tt tu tw ty ua ub uc ud ue ug uh ui uk ul um un up ur us ut va ve vi vo wa we wh wi wo xi ya ye yi yo yu za ze zh zi zo zu".split()
)


def unseen(text: str) -> str:
    """The text without letters that have no shape. What a person says yes to is what goes out."""
    return "".join(" " if unicodedata.category(c) == "Cc" else c for c in text if unicodedata.category(c) != "Cf" and not ("\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef"))


def plain(url: str) -> str:
    """An address with its %41 opened, as often as it was closed."""
    for _ in range(6):
        if (opened := unquote(url)) == url:
            break
        url = opened
    return url


def _decoded(piece: str) -> list[bytes]:
    out: list[bytes] = []
    b64 = piece.rstrip("=").replace("-", "+").replace("_", "/")
    if len(b64) % 4 == 1:
        b64 = b64[:-1]
    b32 = piece.rstrip("=").upper()
    b32 = b32[: len(b32) - (len(b32) % 8 in {1, 3, 6})]
    for make, text in ((base64.b64decode, b64 + "=" * (-len(b64) % 4)), (base64.b32decode, b32 + "=" * (-len(b32) % 8)), (binascii.unhexlify, piece[: len(piece) & ~1])):
        try:
            out.append(make(text))
        except (ValueError, binascii.Error):
            continue
    return out


def _reads(text: str) -> bool:
    """Whether what came out is a text: mostly letters, and words that somebody could write."""
    letters = sum(c.isalpha() or c == " " for c in text)
    return len(text) >= 6 and "\ufffd" not in text and text.isprintable() and letters >= len(text) * 0.7 and (_sounds(text) >= 0.6 or any(ord(c) > 0x3000 for c in text))


def _sounds(text: str) -> float:
    pairs = [w[n : n + 2] for w in re.findall(r"[a-z]+", text.casefold()) for n in range(len(w) - 1)]
    return sum(p in _PAIRS for p in pairs) / len(pairs) if pairs else 0.0


def _pieces(text: str) -> list[str]:
    found = [*re.findall(r"[\w-]{6,}={0,2}", text, re.A), *re.findall(r"[A-Za-z0-9]{6,}", text), *re.findall(r"[A-Za-z0-9+/]{6,}", text)]
    return list(dict.fromkeys(found))[:400]


def readings(text: str, deep: int = 3) -> list[str]:
    """Everything that readable pieces inside ``text`` could say. Most of it is nothing, so look for something known in it."""
    text = text[:MOST]
    out: list[str] = []

    def add(data: bytes) -> None:
        for run in _RUN.findall(data.decode("utf-8", "replace")):
            if run not in out and len(out) < 300:
                out.append(run)

    for piece in _pieces(text):
        for data in _decoded(piece):
            add(data)
    joined = re.sub(r"[^A-Za-z0-9]+", "", text)  # one packed text, cut up by dots, lines or slashes
    for start in range(8):
        for data in _decoded(joined[start:]):
            add(data)
    for numbers in _NUMBERS.findall(text):
        add(bytes(int(n) for n in re.findall(r"\d+", numbers)))
    if deep > 1:
        out += [more for held in out[:40] if len(held) >= 8 for more in readings(held, deep - 1)]
    return out[:600]


def turned(text: str) -> list[str]:
    """The text from its end, and with its letters moved by thirteen."""
    return [text[::-1], codecs.encode(text, "rot13")]


def said(text: str) -> list[str]:
    """What whole pieces say when they open to words: that is no accident, whatever the words are."""
    out = []
    for piece in _pieces(text[:MOST]):
        if len(piece) >= 11:
            out += [t for data in _decoded(piece) if (t := data.decode("utf-8", "replace").strip()) and _reads(t)]
    for numbers in _NUMBERS.findall(text):
        if _reads(t := "".join(chr(int(n)) for n in re.findall(r"\d+", numbers))):
            out.append(t)
    return list(dict.fromkeys(out))


def packed(text: str) -> list[str]:
    """Pieces that no person would write: letters and figures all mixed up, or a long row of letters that no word has."""
    text = text[:MOST]
    ids = [m[0] for m in _HEX_ID.finditer(text)]
    mixed: list[str] = []
    out: list[str] = []
    for piece in dict.fromkeys(re.findall(r"[A-Za-z0-9]{6,}", text)):
        runs = re.findall(r"\d+|[A-Z]?[a-z]+|[A-Z]+", piece)
        letters = re.sub(r"\d+", " ", piece)
        if len(runs) >= 4 and len(piece) / len(runs) <= 2.6:
            mixed.append(piece)
        elif (piece.isdigit() and len(piece) >= 20) or (sum(c != " " for c in letters) >= 14 and _sounds(letters) < 0.6):
            out.append(piece)
    # One short code is the number of a product. More than that can carry a sentence.
    return list(dict.fromkeys(ids + out + (mixed if sum(map(len, mixed)) >= 12 else [])))
