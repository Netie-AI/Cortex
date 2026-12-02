"""Load YAML agent records and run catalog checks with typed errors."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from CortexOS.crew.registry.catalog import (
    FORBIDDEN_RECORD_KEYS,
    HTTP_APIS,
    MCP_SERVERS,
    MCP_TOOLS,
    PROMPTS_DIR,
    RECORDS_DIR,
    SKILL_PACKS_DIR,
    known_skills,
    looks_like_model_or_provider,
)
from CortexOS.crew.registry.errors import RegistryIssue, RegistryNotFound, RegistryValidationError
from CortexOS.crew.registry.models import AgentRecord
from CortexOS.crew.roles import registry_ids


def parse_record(data: dict[str, Any], *, source: str = "") -> AgentRecord:
    """Parse one mapping. Raises RegistryValidationError."""
    issues = _forbidden_keys(data, source)
    if issues:
        raise RegistryValidationError(issues)
    try:
        return AgentRecord.model_validate(data)
    except ValidationError as exc:
        raise RegistryValidationError(_from_pydantic(exc, source)) from exc


def validate_record(
    record: AgentRecord,
    *,
    skills: frozenset[str] | None = None,
    prompts_dir: Path | None = None,
    known_ids: frozenset[str] | None = None,
) -> list[RegistryIssue]:
    """Catalog checks that pydantic shape cannot see."""
    issues: list[RegistryIssue] = []
    skill_names = skills if skills is not None else known_skills()
    prompt_root = prompts_dir or PROMPTS_DIR
    prefix = record.id

    if looks_like_model_or_provider(record.openvault_role):
        issues.append(
            RegistryIssue(
                "model_not_role",
                (
                    f"openvault_role '{record.openvault_role}' on agent '{record.id}' "
                    "is a model or provider name; use an OpenVault role"
                ),
                path=f"{prefix}.openvault_role",
            )
        )

    prompt_path = _resolve_prompt(record.system_prompt, prompt_root)
    if prompt_path is None:
        issues.append(
            RegistryIssue(
                "missing_prompt",
                f"system_prompt '{record.system_prompt}' on agent '{record.id}' was not found",
                path=f"{prefix}.system_prompt",
            )
        )

    for skill in record.skills:
        if skill not in skill_names:
            issues.append(
                RegistryIssue(
                    "unknown_skill",
                    f"unknown skill '{skill}' on agent '{record.id}'",
                    path=f"{prefix}.skills",
                )
            )

    for api in record.tools.http:
        if (api.method, api.path) not in HTTP_APIS:
            issues.append(
                RegistryIssue(
                    "unknown_tool",
                    f"unknown tool {api.method} {api.path} on agent '{record.id}'",
                    path=f"{prefix}.tools.http",
                )
            )

    for grant in record.tools.mcp:
        if grant.server not in MCP_SERVERS:
            issues.append(
                RegistryIssue(
                    "unknown_tool",
                    f"unknown tool MCP server '{grant.server}' on agent '{record.id}'",
                    path=f"{prefix}.tools.mcp",
                )
            )
        for tool in grant.tools:
            if tool not in MCP_TOOLS:
                issues.append(
                    RegistryIssue(
                        "unknown_tool",
                        f"unknown tool '{tool}' on MCP server '{grant.server}' "
                        f"on agent '{record.id}'",
                        path=f"{prefix}.tools.mcp",
                    )
                )

    for index, trigger in enumerate(record.triggers):
        if trigger.kind != "condition" or trigger.predicate is None:
            continue
        declared = set(trigger.declared_fields)
        field_name = trigger.predicate.field
        if field_name not in declared:
            issues.append(
                RegistryIssue(
                    "undeclared_predicate_field",
                    (
                        f"predicate field '{field_name}' is not in declared_fields "
                        f"of trigger on agent '{record.id}'"
                    ),
                    path=f"{prefix}.triggers.{index}",
                )
            )

    for step in record.workflow:
        if step.end is None:  # pragma: no cover - pydantic requires end
            issues.append(
                RegistryIssue(
                    "missing_end",
                    f"workflow step '{step.id}' on agent '{record.id}' has no end condition",
                    path=f"{prefix}.workflow.{step.id}",
                )
            )
        for target in (step.spawn, step.handoff):
            if not target or known_ids is None or target in known_ids:
                continue
            issues.append(
                RegistryIssue(
                    "unknown_agent",
                    f"workflow step '{step.id}' on agent '{record.id}' "
                    f"names unknown agent '{target}'",
                    path=f"{prefix}.workflow.{step.id}",
                )
            )

    return issues


def load_registry(
    records_dir: Path | None = None,
    *,
    prompts_dir: Path | None = None,
    skill_packs_dir: Path | None = None,
    require_roles: bool = True,
) -> list[AgentRecord]:
    """Load every YAML record. Raises RegistryValidationError on the first batch of issues."""
    folder = records_dir or RECORDS_DIR
    prompt_root = prompts_dir or PROMPTS_DIR
    skills = known_skills(skill_packs_dir or SKILL_PACKS_DIR)
    issues: list[RegistryIssue] = []
    records: list[AgentRecord] = []
    seen: dict[str, str] = {}

    if not folder.is_dir():
        raise RegistryValidationError(
            [
                RegistryIssue(
                    "missing_records",
                    f"records directory '{folder}' does not exist",
                    path=str(folder),
                )
            ]
        )

    paths = sorted(folder.glob("*.yaml")) + sorted(folder.glob("*.yml")) + sorted(
        folder.glob("*.json")
    )
    for path in paths:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            issues.append(
                RegistryIssue("invalid_yaml", f"{path.name}: {type(exc).__name__}", path=str(path))
            )
            continue
        if not isinstance(raw, dict):
            issues.append(
                RegistryIssue("invalid_yaml", f"{path.name} is not a mapping", path=str(path))
            )
            continue
        try:
            record = parse_record(raw, source=str(path))
        except RegistryValidationError as exc:
            issues.extend(exc.issues)
            continue
        if record.id in seen:
            issues.append(
                RegistryIssue(
                    "duplicate_id",
                    f"duplicate agent id '{record.id}' in {path.name} and {seen[record.id]}",
                    path=record.id,
                )
            )
            continue
        seen[record.id] = path.name
        records.append(record)

    known = frozenset(seen)
    for record in records:
        issues.extend(
            validate_record(
                record, skills=skills, prompts_dir=prompt_root, known_ids=known
            )
        )

    if require_roles:
        missing = [rid for rid in registry_ids() if rid not in known]
        for rid in missing:
            issues.append(
                RegistryIssue(
                    "missing_role",
                    f"capability template '{rid}' has no registry record",
                    path=rid,
                )
            )

    if issues:
        raise RegistryValidationError(issues)
    return records


def get_agent(agent_id: str, records: list[AgentRecord] | None = None) -> AgentRecord:
    catalog = records if records is not None else load_registry()
    for record in catalog:
        if record.id == agent_id:
            return record
    raise RegistryNotFound(agent_id)


def _resolve_prompt(ref: str, prompts_dir: Path) -> Path | None:
    candidate = Path(ref)
    if candidate.is_absolute() and candidate.is_file():
        return candidate
    nested = prompts_dir / Path(ref).name
    if nested.is_file():
        return nested
    under_package = prompts_dir.parent / ref
    if under_package.is_file():
        return under_package
    return None


def _forbidden_keys(data: dict[str, Any], source: str) -> list[RegistryIssue]:
    issues: list[RegistryIssue] = []
    stack: list[tuple[str, Any]] = [("", data)]
    while stack:
        prefix, node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                if key in FORBIDDEN_RECORD_KEYS:
                    issues.append(
                        RegistryIssue(
                            "model_not_role",
                            f"record key '{key}' names a model or provider ({source})",
                            path=path,
                        )
                    )
                stack.append((path, value))
        elif isinstance(node, list):
            for index, item in enumerate(node):
                stack.append((f"{prefix}[{index}]", item))
    return issues


def _from_pydantic(exc: ValidationError, source: str) -> list[RegistryIssue]:
    issues: list[RegistryIssue] = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        err_type = str(error.get("type") or "")
        msg = str(error.get("msg") or "invalid")
        code = "invalid_record"
        if "end" in {str(part) for part in error.get("loc", ())} and err_type in {
            "missing",
            "none_required",
        }:
            code = "missing_end"
            msg = f"workflow step has no end condition ({source})"
        elif "openvault_role" in loc:
            code = "model_not_role"
        elif "model or provider" in msg.lower():
            code = "model_not_role"
        issues.append(RegistryIssue(code, f"{msg} ({source})" if source else msg, path=loc))
    return issues or [RegistryIssue("invalid_record", str(exc), path=source)]
