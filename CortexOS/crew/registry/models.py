"""Pydantic agent record. System prompt is a versioned file reference."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from CortexOS.crew.registry.catalog import OPENVAULT_ROLE_NAMES, looks_like_model_or_provider

PredicateOp = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in", "exists"]
TriggerKind = Literal["manual", "schedule", "event", "condition"]
StepEndKind = Literal["output_set", "spawn_complete", "approval", "condition_false"]
SpawnWhen = Literal["on_trigger", "on_spawn", "on_handoff", "never"]
Lifetime = Literal["persistent", "one-shot"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HttpApiAllow(_Strict):
    method: HttpMethod
    path: str

    @field_validator("path")
    @classmethod
    def path_is_absolute(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("HTTP path must start with /")
        return value


class McpAllow(_Strict):
    server: str
    tools: list[str] = Field(min_length=1)

    @field_validator("server")
    @classmethod
    def server_nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("MCP server name is empty")
        return value.strip()

    @field_validator("tools")
    @classmethod
    def tools_nonempty_names(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if not all(cleaned):
            raise ValueError("MCP tool name is empty")
        return cleaned


class Tools(_Strict):
    http: list[HttpApiAllow] = Field(default_factory=list)
    mcp: list[McpAllow] = Field(default_factory=list)


class Predicate(_Strict):
    field: str
    op: PredicateOp
    value: Any = None

    @field_validator("field")
    @classmethod
    def field_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("predicate field is empty")
        return value.strip()

    @model_validator(mode="after")
    def value_matches_op(self) -> Predicate:
        if self.op == "exists":
            return self
        if self.op == "in" and not isinstance(self.value, list):
            raise ValueError("predicate op 'in' needs a list value")
        if self.op != "in" and self.value is None:
            raise ValueError(f"predicate op '{self.op}' needs a value")
        return self


class Trigger(_Strict):
    kind: TriggerKind
    interval_minutes: int | None = None
    cron: str | None = None
    event: str | None = None
    declared_fields: list[str] = Field(default_factory=list)
    predicate: Predicate | None = None

    @model_validator(mode="after")
    def kind_fields(self) -> Trigger:
        if self.kind == "schedule":
            if self.interval_minutes is None and not (self.cron or "").strip():
                raise ValueError("schedule trigger needs interval_minutes or cron")
        if self.kind == "event" and not (self.event or "").strip():
            raise ValueError("event trigger needs event")
        if self.kind == "condition":
            if self.predicate is None:
                raise ValueError("condition trigger needs a predicate")
        return self


class StepEnd(_Strict):
    kind: StepEndKind
    field: str = ""

    @model_validator(mode="after")
    def field_when_needed(self) -> StepEnd:
        if self.kind in {"output_set", "spawn_complete"} and not self.field.strip():
            raise ValueError(f"end kind '{self.kind}' needs field")
        return self


class WorkflowStep(_Strict):
    id: str
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    end: StepEnd
    spawn: str | None = None
    handoff: str | None = None

    @field_validator("id")
    @classmethod
    def step_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("workflow step id is empty")
        return value.strip()


class SpawnPolicy(_Strict):
    when: SpawnWhen
    by: list[str] = Field(min_length=1)
    max_concurrent: int = Field(ge=1)
    lifetime: Lifetime

    @field_validator("by")
    @classmethod
    def by_named(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if not all(cleaned):
            raise ValueError("spawn.by entry is empty")
        return cleaned


class AgentRecord(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    name: str
    role: str
    description: str
    system_prompt: str
    openvault_role: str
    tools: Tools
    skills: list[str] = Field(default_factory=list)
    workflow: list[WorkflowStep] = Field(min_length=1)
    triggers: list[Trigger] = Field(min_length=1)
    spawn: SpawnPolicy
    approvals: list[str] = Field(default_factory=list)
    owner: str

    @field_validator("name", "role", "description", "owner", "system_prompt")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("field is empty")
        return value.strip()

    @field_validator("openvault_role")
    @classmethod
    def role_not_model(cls, value: str) -> str:
        named = value.strip()
        if looks_like_model_or_provider(named) or named not in OPENVAULT_ROLE_NAMES:
            raise ValueError(
                f"openvault_role '{named}' is a model or provider name; "
                "use an OpenVault role "
                f"({', '.join(sorted(OPENVAULT_ROLE_NAMES))})"
            )
        return named

    def public_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "description": self.description,
            "openvault_role": self.openvault_role,
            "owner": self.owner,
        }

    def public_detail(self) -> dict[str, Any]:
        return self.model_dump()
