"""Typed shapes. Model replies are validated here; code never trusts free text."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

_ID = r"^[a-z0-9_]{1,32}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- model outputs --------------------------------------------------------


class PlanUnit(_Strict):
    unit_id: str = Field(pattern=_ID)
    department: str = Field(min_length=1, max_length=60)
    focus: str = Field(min_length=1, max_length=400)
    tables: list[str] = Field(min_length=1, max_length=12)


class Plan(_Strict):
    mode: Literal["single", "review"]
    # The schema allows more than the cap so code, not the parser, refuses the
    # excess and states it as a gap.
    units: list[PlanUnit] = Field(min_length=1, max_length=20)


class AskPlan(_Strict):
    questions: list[str] = Field(min_length=1, max_length=4)


class ClaimOut(_Strict):
    claim_id: str = Field(pattern=_ID)
    text: str = Field(min_length=1, max_length=600)
    # Empty is allowed so code drops it as "uncited" and records why.
    fact_ids: list[str] = Field(default_factory=list, max_length=6)
    # "observation" says the rows look normal, so it is never a false alarm.
    kind: Literal["problem", "observation"] = "problem"


class Claims(_Strict):
    claims: list[ClaimOut] = Field(default_factory=list, max_length=8)
    abstain_reason: str | None = None


class VerdictOut(_Strict):
    claim_id: str
    verdict: Literal["pass", "fail", "unsure"]
    reason: str = Field(default="", max_length=400)


class Verdicts(_Strict):
    verdicts: list[VerdictOut] = Field(default_factory=list, max_length=8)


class ReportItem(_Strict):
    text: str = Field(min_length=1, max_length=600)
    claim_ids: list[str] = Field(default_factory=list, max_length=8)


class ReportOut(_Strict):
    headline: ReportItem | None = None
    findings: list[ReportItem] = Field(default_factory=list, max_length=20)
    recommendations: list[ReportItem] = Field(default_factory=list, max_length=10)


# --- code-side records ----------------------------------------------------


def rows_hash(rows: list[dict[str, Any]]) -> str:
    raw = json.dumps(rows, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class Fact:
    """One executed, governed ask. A handle: prompts see a preview, code sees the rows."""

    fact_id: str
    unit_id: str
    question: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    audit_id: str
    sql_used: str = ""
    badge: str = ""
    rows_hash: str = ""

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Fact:
        return cls(**{k: data[k] for k in cls.__slots__ if k in data})


@dataclass(slots=True)
class Stamp:
    """What ran a model step. Served is what OpenVault actually used."""

    role: str
    prompt_version: str
    requested: str = ""
    served: str = ""
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)
