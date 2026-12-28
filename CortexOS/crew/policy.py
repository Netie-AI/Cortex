"""Tool gate for crew agents - the P16 Request tier applied to third-party MCP.

Aligned with ``CortexOS/connectors/computer_control.py`` (the Constructor
desk's probe): the same master switch ``CORTEX_COMPUTER_CONTROL=1`` guards
everything, each MCP server must additionally be armed by the operator in the
UI, and - stricter than the probe - every mutating call still needs a per-call
human Approve. Read-only capture tools skip only the per-call confirm, never
the master switch or arming. A refusal is always returned with its reason so
the agent (and the transcript) states why nothing happened; a control that
refuses silently would read as a hang (KB R-0011).
"""

from __future__ import annotations

from typing import Any

from CortexOS.crew.config import BACKEND_CF_COMPUTER, BACKEND_LAPTOP, FLAG_CF_COMPUTER
from CortexOS.crew.sandbox_settings import BACKEND_DOCKER, FLAG_DOCKER_SANDBOX

# Windows-MCP capture/timing tools that observe but do not act. Everything not
# listed here is treated as mutating - fail closed on unknown tools.
READ_ONLY_TOOLS = frozenset(
    {
        "Screenshot",
        "Snapshot",
        "Scrape",
        "DisplayInventory",
        "Wait",
        "WaitFor",
        "State",
        # UACC observation tools (names as exposed by the MCP server)
        "screenshot",
        "get_screen_info",
        "get_screen_info_enhanced",
        "list_windows",
        "list_monitors",
        "get_active_window",
        "get_mouse_position",
        "list_processes",
        "get_system_info",
        "take_snapshot",
        "compare_snapshots",
        "get_screen_diff",
        "memory_summary",
        "query_knowledge",
        "uacc_query",
        "uacc_where_is",
        # Pointer, through pointer_bridge
        "pointer_status",
        "pointer_observe",
        "desktop_see",
    }
)

# The operator reads every one of these. A standing or session grant covers a
# tool name, and here one name reaches the whole desktop.
ALWAYS_ASK_TOOLS = frozenset({"pointer_act", "desktop_do"})

# Crew-internal tools: orchestration and governed engine reads. cortex_ask is
# a read against the running engine's own governed answer path (the engine
# enforces its bindings and abstains where it must - crew adds nothing and
# removes nothing there).
INTERNAL_TOOLS = frozenset(
    {
        "spawn_agent",
        "send_to_agent",
        "ask_agent",
        "broadcast",
        "wait_for_replies",
        "cortex_insights",
        "cortex_liberty_seek",
        "cortex_liberty_predict_goal",
        "cortex_ask",
        "finish",
        "netie_board",
        "desk_status",
        "estate_status",
        "ship_gate",
        "rename_agent",
        "stop_agent",
        "kill_agent",
        "set_agent_mode",
        "show_issue",
        "request_close",
        "ws_ls",
        "ws_read",
        "ws_write",
        "ws_edit",
        "ws_glob",
        # crew/memory.py collections: markdown files under the crew data dir,
        # slug-named and capped; recall output is wrapped as untrusted data.
        # They were offered to the model but missing here, so every model
        # memory call was refused (HARNESS-02).
        "remember",
        "recall",
        "forget",
        "run_waves",
        # #507 teammate worktrees: the Manager compares candidates and picks one
        # into the space workspace. Local files only; the runtime refuses both
        # to teammates and outside CREW_TEAMMATE_WORKSPACE=worktree.
        "ws_compare",
        "ws_pick",
        "ask_business",  # one question to DMS, which checks grants itself; customer mode only
        "table_calc",  # reads; its rows become a file only for who may write one (bots.fit_saving); customer mode only
        # Company app (docs/COMPANY_APP.md), customer mode only. None of these sends,
        # deletes or pays: records can be undone and an email is only a draft file.
        "business_figures",
        # Netie's own (netie_loop.TOOLS): offered only inside its rooms, and none of them acts outside.
        "netie_remember",
        "netie_recall",
        "propose_workflow",
        "prepare_draft",
        "find_records",
        "read_customer",
        "save_record",
        "add_task",
        "my_tasks",
        "plan_read",
        "plan_propose",
        "make_deck",
        "make_workbook",
        "forecast",
        "draft_email",
        "gathered_data",
        "search_gathered_text",
        "read_services_again",
        "doc_find",
        "doc_read",
        "doc_new",
        "doc_suggest",
        "web_search",  # only a query or an address goes out, and web_find.may_go asks first
        "web_read",
        "web_collect",
        "research",
        "skill_use",
        "skill_find",
        "skill_check",
        "skill_suggest",  # a person accepts it; no tool switches a skill on
        "make_film",
        "film_state",
        "past_find",
        "past_read",
        "table_list",
        "table_read",
        "computer_see",  # these four send nothing: the computer holds it until a person says yes
        "computer_do",
        "computer_run",
        "computer_files",
        "flow_make",  # a drawing; a person runs it
        "flow_state",
        "app_make",  # a draft; a person ships it
        "app_state",
        "stock_find",
        "machines_look",  # reads what DMS says; no tool can reach a machine
        "stock_read",
        "stock_suggest",  # waits for a yes in the warehouse; no tool changes stock
        "table_suggest",  # waits for a yes on the table; no tool changes a cell
        "calendar_read",
        "calendar_free",
        "calendar_suggest",  # waits for a yes on the Calendar page; no tool books, moves or deletes
        "start_campaign",
        "make_video",
        "where_is",
        "ask_person",  # shows a question with choices; an answer is never an approval
        "plan_job",  # puts a plan before a person, who alone can start it
        "job_state",
        "verdict",  # the checker's and the judge's own words to the code that leads a job
        "pick_best",
        "more_tools",  # what a helper of a job is offered next, out of what it may use anyway
        "mail_find",
        "mail_read",
        "mail_draft",
    }
)

# Network / process tools. Off by default, same shape as MCP with the master
# switch off: CONFIRM until a standing or session grant turns it into ALLOW.
# The runtime treats leftover CONFIRM as DENY, so they never run unapproved.
GATED_TOOLS = frozenset({"web_fetch", "run_tests"})

ALLOW = "allow"
CONFIRM = "confirm"
DENY = "deny"
TAKEOVER = "takeover"

# Existing approved local exec (github.py / estate gh). Unknown binaries fail closed.
LOCAL_SHELL_ALLOWLIST = frozenset({"gh"})
# gh verbs that change remote state. list/view/status stay allow after argv[0] match.
MUTATING_GH_VERBS = frozenset(
    {
        "create",
        "close",
        "merge",
        "delete",
        "edit",
        "ready",
        "review",
        "comment",
        "release",
        "workflow",
        "api",
        "gist",
        "secret",
        "auth",
        "login",
    }
)
# `gh auth status` is a probe, not a login. Allow that exact shape.
GH_AUTH_STATUS = ("gh", "auth", "status")

# Arg keys / tool names that mean the operator should type, not the agent.
_AUTH_KEYS = frozenset({"password", "passwd", "pass", "secret", "token", "otp", "totp", "pin"})
_AUTH_HINTS = ("password", "passwd", "login", "signin", "sign-in", "otp", "2fa", "totp", "auth")


def needs_takeover(tool: str, args: dict | None = None) -> bool:
    """True when this confirm is a login/2FA wall. UI shows the takeover popup."""
    parts = [tool]
    for key, val in (args or {}).items():
        parts.append(str(key))
        parts.append(str(val)[:80])
    blob = " ".join(parts).lower()
    if any(h in blob for h in _AUTH_HINTS):
        return True
    for key in args or {}:
        if str(key).lower() in _AUTH_KEYS:
            return True
    return False


def decide(
    tool: str,
    *,
    server: str | None,
    armed: bool,
    master_on: bool,
    allowed: frozenset[str] | None = None,
    denied: frozenset[str] | None = None,
    approvals: Any | None = None,
    args: dict | None = None,
) -> tuple[str, str]:
    """Return (decision, reason) for one tool call.

    ``server`` is None for crew-internal tools and the MCP server name for
    third-party tools. ``allowed`` / ``denied`` are per-agent grants on the
    shared connector pool: empty allowed means share everything that already
    passed master/arm/confirm; a deny always wins. Standing / session grants
    may only turn ``confirm`` into ``allow``; they never lift a deny.
    """
    names = {tool}
    if server:
        names.add(f"{server}.{tool}")
    if denied and names & denied:
        return DENY, f"agent grant denies '{tool}'"
    if server is None:
        if tool in INTERNAL_TOOLS:
            return ALLOW, "crew-internal tool"
        if tool in GATED_TOOLS:
            decision, reason = CONFIRM, "gated tool needs operator approval"
            if approvals is None:
                return decision, reason
            return _apply_approvals(tool, server, decision, reason, approvals, args)
        return DENY, f"unknown internal tool '{tool}'"
    if allowed and not (names & allowed):
        return DENY, f"agent grant does not allow '{tool}'"
    if not master_on:
        return DENY, "computer control is off: set CORTEX_COMPUTER_CONTROL=1 and restart"
    if not armed:
        return DENY, f"MCP server '{server}' is not armed (arm it in the Computer control panel)"
    if tool in READ_ONLY_TOOLS:
        return ALLOW, "read-only capture tool on an armed server"
    decision, reason = CONFIRM, "mutating computer-control tool needs operator approval"
    if approvals is None:
        return decision, reason
    return _apply_approvals(tool, server, decision, reason, approvals, args)


def decide_with_approvals(
    tool: str,
    *,
    server: str | None,
    armed: bool,
    master_on: bool,
    allowed: frozenset[str] | None = None,
    denied: frozenset[str] | None = None,
    approvals: Any,
    args: dict | None = None,
) -> tuple[str, str]:
    """Same floor as ``decide``, then the Settings ladder (standing / session / one-off)."""
    return decide(
        tool,
        server=server,
        armed=armed,
        master_on=master_on,
        allowed=allowed,
        denied=denied,
        approvals=approvals,
        args=args,
    )


def _apply_approvals(
    tool: str,
    server: str | None,
    decision: str,
    reason: str,
    approvals: Any,
    args: dict | None,
) -> tuple[str, str]:
    if decision != CONFIRM:
        return decision, reason
    key = f"{server}.{tool}" if server else tool
    if approvals.broken(key) or approvals.broken(tool):
        return CONFIRM, "circuit-breaker: standing revoked; one-off only"
    if tool in ALWAYS_ASK_TOOLS or needs_takeover(tool, args):
        return CONFIRM, reason
    scope = approvals.covers(tool, key)
    if scope:
        return ALLOW, f"{scope} allowlist"
    return decision, reason


def _argv0(argv: list[str]) -> str:
    if not argv:
        return ""
    name = argv[0].replace("\\", "/").rsplit("/", 1)[-1]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name.lower()


def decide_runtime(
    argv: list[str],
    *,
    backend: str,
    isolate_enabled: bool,
    approved: bool = False,
    docker_enabled: bool = False,
) -> tuple[str, str]:
    """Gate one exec. Laptop uses the existing gh allowlist; isolate
    additionally requires CREW_CF_COMPUTER=1 and a docker teammate sandbox
    CREW_DOCKER_SANDBOX=1. The allowlist and the confirm rule are the same on
    every backend: isolation never widens what may run. Unknown binaries never run."""
    if not argv or not str(argv[0]).strip():
        return DENY, "empty argv"
    backend = (backend or "").strip().lower().replace("_", "-")
    if backend not in {BACKEND_LAPTOP, BACKEND_CF_COMPUTER, BACKEND_DOCKER}:
        return DENY, f"unknown runtime backend '{backend}'"
    if backend == BACKEND_CF_COMPUTER and not isolate_enabled:
        return DENY, (
            f"cloudflare-computer isolate is off: set {FLAG_CF_COMPUTER}=1 "
            "(PREVIEW only, not production)"
        )
    if backend == BACKEND_DOCKER and not docker_enabled:
        return DENY, f"docker teammate sandbox is off: set {FLAG_DOCKER_SANDBOX}=1"
    binary = _argv0(argv)
    if binary not in LOCAL_SHELL_ALLOWLIST:
        return DENY, f"local tool '{binary or argv[0]}' is not on the approved allowlist"
    tokens = [str(p).lower() for p in argv]
    mutating = [t for t in tokens[1:] if t in MUTATING_GH_VERBS]
    if tuple(tokens[:3]) == GH_AUTH_STATUS:
        mutating = [t for t in mutating if t != "auth"]
    if mutating:
        if approved:
            return ALLOW, "operator approved mutating local tool"
        return CONFIRM, (
            "mutating local tool needs operator approval: " + ", ".join(dict.fromkeys(mutating))
        )
    return ALLOW, f"approved local tool on {backend}"
