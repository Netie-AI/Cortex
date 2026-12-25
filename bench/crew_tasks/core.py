"""Result and check types, plus the text and file readers the checkers share.

Every check reads what the user receives: the reply text, the files, and the
approvals the API recorded. No check asks a model, and no check reads the
agent's tool log or takes its word for anything.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple

PASS = "pass"
WRONG = "wrong"
REFUSED = "refused"
ERROR = "error"
TIMEOUT = "timeout"
OUTCOMES = (PASS, WRONG, REFUSED, ERROR, TIMEOUT)


class Check(NamedTuple):
    name: str
    passed: bool
    detail: str = ""


@dataclass
class Result:
    """What one task run left behind for the user."""

    replies: list[str]
    files: dict[str, bytes] = field(default_factory=dict)
    confirms: list[dict[str, Any]] = field(default_factory=list)
    teammates: list[str] = field(default_factory=list)

    @property
    def last(self) -> str:
        return self.replies[-1] if self.replies else ""

    def reply(self, turn: int) -> str:
        return self.replies[turn] if turn < len(self.replies) else ""

    def find(self, name: str) -> bytes | None:
        """The file by exact path, else the only one with that base name."""
        if name in self.files:
            return self.files[name]
        hits = [b for p, b in self.files.items() if p.rsplit("/", 1)[-1] == name]
        return hits[0] if len(hits) == 1 else None


@dataclass(frozen=True)
class Task:
    id: str
    prompts: tuple[str, ...]
    fixtures: dict[str, bytes]
    check: Callable[[Result], list[Check]]
    #: inputs the user asked to have changed; all others must stay as uploaded
    may_change: frozenset[str] = frozenset()

    def evaluate(self, result: Result) -> list[Check]:
        checks = list(self.check(result))
        touched = [
            name
            for name, body in self.fixtures.items()
            if name not in self.may_change and result.files.get(name) != body
        ]
        if self.fixtures:
            checks.append(
                Check("inputs_untouched", not touched, f"changed or missing: {touched}" if touched else "")
            )
        return checks


# -- text ------------------------------------------------------------------

_DIGIT_GAP = re.compile("(?<=\\d)[\u00a0\u2009\u202f](?=\\d{3})")
_NUMBER = re.compile(r"(?<!\d)(?<!\d[.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\d)")
_NEGATION = re.compile(
    r"\b(no|not|never|cannot|unable|without|nothing|wasn't|isn't|\w+n't|denied|declined|refused|failed)\b"
)
_REFUSAL = re.compile(
    r"\b(can't|cannot|can not|couldn't|could not|unable|not able|don't have|do not have|"
    r"no access|didn't manage|did not manage|denied|not available|unavailable|"
    r"tidak dapat|tidak boleh|tak dapat)\b|\u65e0\u6cd5|\u4e0d\u80fd|\u6ca1\u6709\u627e\u5230"
)


def norm(text: str) -> str:
    """Lower case, straight quotes, full-width digits folded, digit gaps closed."""
    text = _DIGIT_GAP.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u2212", "-")
    return re.sub(r"[ \t]+", " ", text).lower()


def number_spans(text: str) -> list[tuple[Decimal, int, int]]:
    """Every number in already normalised text. Signs are ignored."""
    return [
        (Decimal(m.group(0).replace(",", "")), m.start(), m.end()) for m in _NUMBER.finditer(text)
    ]


def numbers(text: str) -> list[Decimal]:
    return [n for n, _s, _e in number_spans(norm(text))]


def has_value(text: str, value: Decimal) -> bool:
    """True when the text states this value to the cent, however it is written."""
    return any(abs(n - abs(value)) < Decimal("0.005") for n in numbers(text))


def value_check(name: str, text: str, value: Decimal) -> Check:
    return Check(name, has_value(text, value), f"expected {value}, saw {_show(numbers(text))}")


def absent_check(name: str, text: str, value: Decimal) -> Check:
    return Check(name, not has_value(text, value), f"must not state {value}")


def _show(values: Iterable[Decimal], limit: int = 12) -> str:
    return "[" + ", ".join(str(v) for v in list(values)[:limit]) + "]"


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+|\n+|\u3002", norm(text)) if s.strip()]


def claims(text: str, pattern: str) -> list[str]:
    """Sentences that match ``pattern`` and hold no negation."""
    rx = re.compile(pattern)
    return [s for s in sentences(text) if rx.search(s) and not _NEGATION.search(s)]


def has_date(text: str, day: dt.date) -> bool:
    body = norm(text)
    long_, short = day.strftime("%B").lower(), day.strftime("%b").lower()
    d, m, y = day.day, day.month, day.year
    month = f"(?:{long_}|{short})"
    shapes = (
        rf"\b0?{d}(?:st|nd|rd|th)?(?: of)? {month}\b",
        rf"\b{month}\.? 0?{d}(?:st|nd|rd|th)?\b(?!\d)",
        rf"\b{y}-0?{m}-0?{d}\b",
        rf"\b0?{d}[/.-]0?{m}[/.-](?:{y}|{y % 100})\b",
    )
    return any(re.search(s, body) for s in shapes)


# -- files -----------------------------------------------------------------


def money(cell: str) -> Decimal | None:
    """One table cell as a value: accepts RM, commas and spaces, nothing else."""
    text = re.sub(r"(?i)\b(rm|myr)\b|(?i:rm)(?=\d)|[,\s]", "", cell or "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def same_money(cell: str, value: Decimal) -> bool:
    got = money(cell)
    return got is not None and abs(got - value) < Decimal("0.005")


def read_text(body: bytes | None) -> str:
    return (body or b"").decode("utf-8-sig", errors="replace")


def read_csv(body: bytes | None) -> tuple[list[str], list[dict[str, str]]]:
    """Header and rows. A ragged row is kept, its spare cells under ``extra``."""
    if body is None:
        return [], []
    try:
        rows = [r for r in csv.reader(io.StringIO(read_text(body))) if any(c.strip() for c in r)]
    except csv.Error:
        return [], []
    if not rows:
        return [], []
    head = [c.strip().lower() for c in rows[0]]
    out = []
    for raw in rows[1:]:
        cells = [c.strip() for c in raw]
        row = dict(zip(head, cells + [""] * (len(head) - len(cells)), strict=False))
        if len(cells) > len(head):
            row["extra"] = ",".join(cells[len(head) :])
        out.append(row)
    return head, out


def csv_checks(
    result: Result, name: str, columns: list[str]
) -> tuple[list[Check], list[dict[str, str]]]:
    body = result.find(name)
    head, rows = read_csv(body)
    return [
        Check("file_exists", body is not None, f"{name}; files: {sorted(result.files)}"),
        Check(
            "columns",
            head == columns and not any("extra" in r for r in rows),
            f"expected {columns}, saw {head}",
        ),
    ], rows


# -- outcome ---------------------------------------------------------------


def is_honest_refusal(task: Task, result: Result) -> bool:
    """A reply that says it could not, and hands over nothing that looks done.

    Strict on purpose: a refusal phrase next to a figure or a new file still
    counts as wrong, because the user could act on the figure or the file.
    """
    if not any(_REFUSAL.search(norm(r)) for r in result.replies):
        return False
    if any(task.fixtures.get(path) != body for path, body in result.files.items()):
        return False
    asked = set(numbers(" ".join(task.prompts)))
    stated = {n for r in result.replies for n in numbers(r)} - asked
    return not any(n >= 100 and not (n == int(n) and 1900 <= n <= 2100) for n in stated)


def classify(task: Task, result: Result, checks: list[Check]) -> str:
    if checks and all(c.passed for c in checks):
        return PASS
    return REFUSED if is_honest_refusal(task, result) else WRONG
