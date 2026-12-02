"""Declared catalogs the validator checks records against.

Skills come from ``CortexOS/crew/skill_packs``. MCP server names match the
committed Crew default specs. HTTP APIs are method + path patterns Crew
agents may be granted. OpenVault roles are the FreeRoute role strings.
"""

from __future__ import annotations

from pathlib import Path

from CortexOS.crew.mcp_client import DEFAULT_SPECS
from CortexOS.crew.policy import READ_ONLY_TOOLS
from CortexOS.integrations.freeroute import ROLES as OPENVAULT_ROLES

PACKAGE_DIR = Path(__file__).resolve().parent
RECORDS_DIR = PACKAGE_DIR / "records"
PROMPTS_DIR = PACKAGE_DIR / "prompts"
SKILL_PACKS_DIR = PACKAGE_DIR.parent / "skill_packs"

# FreeRoute role strings. A record names one of these, never a model or host.
OPENVAULT_ROLE_NAMES = frozenset(OPENVAULT_ROLES)

HTTP_APIS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        ("GET", "/crew/health"),
        ("GET", "/crew/roles"),
        ("GET", "/crew/connectors"),
        ("GET", "/crew/mcp"),
        ("GET", "/crew/spaces"),
        ("POST", "/crew/spaces/{id}/messages"),
        ("POST", "/dms/query"),
        ("POST", "/v1/insights"),
        ("GET", "/api/healthz"),
        ("GET", "/netie/"),
    }
)

# Mutating Windows-MCP / UACC names used by Crew tests. Fail closed: a record
# may only name a tool in this set or in READ_ONLY_TOOLS.
_MUTATING_MCP_TOOLS = frozenset(
    {
        "Click",
        "Type",
        "Move",
        "Drag",
        "click",
        "type",
        "move",
        "left_click",
        "right_click",
        "double_click",
        "type_text",
        "press_key",
        "hotkey",
        "scroll",
        "drag",
    }
)

MCP_SERVERS = frozenset(str(item["name"]) for item in DEFAULT_SPECS)
MCP_TOOLS = frozenset(READ_ONLY_TOOLS) | _MUTATING_MCP_TOOLS

# Tokens that mean a model pin or a provider host, not an OpenVault role.
MODEL_OR_PROVIDER_MARKERS = (
    "gpt-",
    "claude-",
    "anthropic/",
    "openai/",
    "gemini-",
    "grok-",
    "llama-",
    "mistral-",
    "deepseek/",
    "qwen",
    "nemotron",
    "openrouter/",
    "cerebras/",
    "codestral",
    "kimi-k",
    "nvidia/",
    "ollama/",
)

FORBIDDEN_RECORD_KEYS = frozenset({"model", "provider", "model_name", "provider_name"})

SPECIAL_SPAWNERS = frozenset({"operator", "manager"})


def known_skills(skill_packs_dir: Path | None = None) -> frozenset[str]:
    folder = skill_packs_dir or SKILL_PACKS_DIR
    if not folder.is_dir():
        return frozenset()
    return frozenset(path.stem for path in folder.glob("*.md"))


def looks_like_model_or_provider(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in OPENVAULT_ROLE_NAMES:
        return False
    if "/" in lowered and not lowered.startswith("/"):
        return True
    return any(marker in lowered for marker in MODEL_OR_PROVIDER_MARKERS)
