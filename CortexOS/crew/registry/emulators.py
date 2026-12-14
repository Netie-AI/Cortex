"""Deterministic offline emulators for provider roles, MCP, and connectors.

Test-only contract from Cortex#512: never call a model, never open a
network socket, never touch a live sandbox. Scripted replies are keyed by
OpenVault role or MCP server/tool name. Serve-path code must not call these
except from a dry-run that tests already own.

Re-implemented in Python from that ticket text. Not a copy of any third-party
source. Connector custody stays in OpenVault.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from CortexOS.crew.registry.catalog import OPENVAULT_ROLE_NAMES


class EmulatorError(RuntimeError):
    """Visible emulator refusal. Never a fabricated success."""


@dataclass
class ProviderEmulator:
    """Scripted OpenVault-role replies. No host, no model name, no keys."""

    replies: dict[str, str] = field(default_factory=dict)
    calls: list[dict[str, str]] = field(default_factory=list)

    def complete(self, role: str, prompt: str) -> str:
        named = (role or "").strip()
        if named not in OPENVAULT_ROLE_NAMES:
            raise EmulatorError(
                f"provider emulator refuses role '{named}': not an OpenVault role"
            )
        self.calls.append({"role": named, "prompt": prompt})
        if named in self.replies:
            return self.replies[named]
        return f"emulator:{named}:ok"


@dataclass
class McpEmulator:
    """Scripted MCP tool results. No subprocess and no stdio server."""

    replies: dict[tuple[str, str], Any] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def call(self, server: str, tool: str, args: dict[str, Any] | None = None) -> Any:
        key = (server, tool)
        self.calls.append({"server": server, "tool": tool, "args": dict(args or {})})
        if key in self.replies:
            return self.replies[key]
        return {"ok": True, "server": server, "tool": tool, "emulator": True}


@dataclass
class ConnectorEmulator:
    """Scripted connector probes. No TCP, no HTTP, no env-key echo."""

    status: dict[str, bool] = field(default_factory=dict)
    probes: list[str] = field(default_factory=list)

    def probe(self, slug: str) -> dict[str, Any]:
        self.probes.append(slug)
        ok = self.status.get(slug, True)
        return {
            "slug": slug,
            "ok": ok,
            "detail": "emulator",
            "endpoint": ok,
            "credential": ok,
            "role": ok,
        }


@dataclass
class HttpEmulator:
    """Scripted HTTP grant results. No sockets."""

    replies: dict[tuple[str, str], Any] = field(default_factory=dict)
    calls: list[dict[str, str]] = field(default_factory=list)

    def request(self, method: str, path: str) -> Any:
        key = (method.upper(), path)
        self.calls.append({"method": key[0], "path": path})
        if key in self.replies:
            return self.replies[key]
        return {"ok": True, "method": key[0], "path": path, "emulator": True}
