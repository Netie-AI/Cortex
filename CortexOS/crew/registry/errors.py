"""Typed registry failures. Callers never see a raw traceback string."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RegistryIssue:
    code: str
    message: str
    path: str = ""

    def public(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "path": self.path}


class RegistryError(Exception):
    """Base registry error. ``public()`` is the HTTP/test payload."""

    def __init__(self, code: str, message: str, *, path: str = "") -> None:
        super().__init__(message)
        self.issue = RegistryIssue(code=code, message=message, path=path)

    def public(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": self.issue.code,
            "message": self.issue.message,
            "path": self.issue.path,
        }


class RegistryValidationError(RegistryError):
    """One or more record checks failed."""

    def __init__(self, issues: list[RegistryIssue]) -> None:
        first = issues[0] if issues else RegistryIssue("invalid_registry", "invalid registry")
        super().__init__(first.code, first.message, path=first.path)
        self.issues = list(issues)

    def public(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": "invalid_registry",
            "issues": [i.public() for i in self.issues],
        }


class RegistryNotFound(RegistryError):
    """Named agent is not in the loaded catalog."""

    def __init__(self, agent_id: str) -> None:
        super().__init__("unknown_agent", f"unknown agent '{agent_id}'", path=agent_id)
        self.agent_id = agent_id

    def public(self) -> dict[str, Any]:
        return {"ok": False, "error": "unknown_agent", "id": self.agent_id}
