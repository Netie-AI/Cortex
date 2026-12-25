"""Pasted secrets: how many are covered, and how many ordinary business texts are left alone.

The numbers in the assertions are what was measured, so a change that makes it worse is seen.
"""

from __future__ import annotations

import time

import pytest

from CortexOS.crew.secret_mask import mask, mask_all
from tests.crew_secret_mask_set import later_ordinary, later_secrets, ordinary, secrets


def _missed(pairs: list[tuple[str, str]]) -> list[str]:
    return [text for text, secret in pairs if secret in mask(text).text]


def _touched(texts: list[str]) -> list[str]:
    return [t for t in texts if mask(t).text != t]


def test_measured_on_the_set() -> None:
    known, plain = secrets(), ordinary()
    assert (len(known), len(plain)) == (142, 460)
    assert _missed(known) == []
    assert _touched(plain) == []


def test_measured_on_lines_written_later() -> None:
    known, plain = later_secrets(), later_ordinary()
    assert (len(known), len(plain)) == (52, 83)
    # A password with no word near it, a plain word that may be a sentence, and a flag of a program.
    assert _missed(known) == [
        "router admin/Admin@123 at the office", "password: teratai", "mysql -u root -pS3cret99 sales", "password : kopi o kosong", next(t for t, _ in known if t.startswith("key baru")),
    ]  # fmt: skip
    # Four totals that happen to be a good card number, and a postcode after the word pin.
    assert _touched(plain) == ["Q1 2026: 4539 1488 0343 6467 are the four branches' totals", "pin: 47810 Petaling Jaya map"]


def test_the_measure_can_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import secret_mask

    monkeypatch.setattr(secret_mask, "_luhn", lambda _d: True)
    assert len(_touched(ordinary())) == 0, "a word before the number still protects it"
    monkeypatch.setattr(secret_mask, "_NOT_A_CARD", secret_mask.re.compile(r"(?!)"))
    assert len(_touched(ordinary())) > 50
    monkeypatch.setattr(secret_mask, "_KEY_SHAPES", secret_mask.re.compile(r"(?!)"))
    assert len(_missed(secrets())) > 20


def test_what_is_around_a_secret_stays() -> None:
    done = mask("Login: jia, password: Teratai#88. Ring 012-3456789 when in.")
    assert done.text == "Login: jia, password: [hidden: a password]. Ring 012-3456789 when in."
    assert done.found == ("password",) and "Vault page" in done.tell
    assert mask("hello").tell == "" and mask("").text == ""
    assert mask(mask("password: Teratai#88").text).found == (), "covering twice changes nothing"


def test_inside_a_doc_a_field_name_counts() -> None:
    doc = {"blocks": [{"text": "wifi password: Kedai@2026"}, {"rows": [["a", 1, None, True]]}], "bank_account": "4539148803436467", "note": "4539148803436467"}
    done, found = mask_all(doc)
    assert done["blocks"][0]["text"] == "wifi password: [hidden: a password]" and done["blocks"][1] == doc["blocks"][1]
    assert done["bank_account"] == "4539148803436467" and done["note"] == "[hidden: a card number]"
    assert found == ("password", "card number")
    blob = "data:image/png;base64," + "sk" + "A1b2" * 900
    assert mask_all({"file": blob}) == ({"file": blob}, ())


@pytest.mark.parametrize("text", ["password " * 40_000, "1" * 200_000, "1 " * 150_000, "a:" * 150_000, "password for " + "a " * 100_000, "https://a:" * 30_000, "key " * 90_000])
def test_a_long_text_does_not_hold_the_server(text: str) -> None:
    begun = time.monotonic()
    mask(text)
    assert time.monotonic() - begun < 8
