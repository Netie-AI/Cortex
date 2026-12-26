"""Codes from an authenticator app: TOTP (RFC 6238) with SHA-1, six digits, half a minute each."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

STEP_S = 30
DIGITS = 6
#: One step on each side, for a phone whose clock is a little off.
DRIFT = 1


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def code(key: bytes, step: int, digits: int = DIGITS) -> str:
    made = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    at = made[-1] & 0x0F
    number = struct.unpack(">I", made[at : at + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def step_of(secret: str, given: str, now: float, after: int = -1) -> int | None:
    """The step that ``given`` belongs to, or None. A step up to ``after`` was used already and is refused."""
    given = given.replace(" ", "")
    if len(given) != DIGITS or not given.isascii() or not given.isdigit():
        return None
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    here = int(now // STEP_S)
    found = None
    for step in range(here - DRIFT, here + DRIFT + 1):
        if hmac.compare_digest(code(key, step), given) and step > after and found is None:
            found = step
    return found


def address(secret: str, email: str) -> str:
    """What an authenticator app reads, as a link on the phone itself."""
    return f"otpauth://totp/{quote('Netie:' + email)}?secret={secret}&issuer=Netie&digits={DIGITS}&period={STEP_S}"
