"""Standing / session / one-off ladder is a server policy floor."""

from __future__ import annotations

import ast
import inspect
import itertools
import textwrap
from pathlib import Path

import pytest

from CortexOS.crew import policy
from CortexOS.crew.approvals import (
    CIRCUIT_TRIPS,
    EMPTY,
    LAYER_AGENT,
    LAYER_POLICY,
    MODE_ONE_OFF,
    MODE_SESSION,
    MODE_STANDING,
    ApprovalBook,
    ApprovalPolicy,
    decide_with_approvals,
)


def _confirm_kwargs() -> dict[str, object]:
    return {"server": "uacc", "armed": True, "master_on": True}


def test_one_off_stays_confirm() -> None:
    book = ApprovalBook()
    book.set_mode(MODE_ONE_OFF)
    book.record_approve("uacc.click")
    decision, _ = policy.decide_with_approvals(
        "click", approvals=book, **_confirm_kwargs()
    )
    assert decision == policy.CONFIRM


def test_session_and_standing_skip_confirm_until_revoked() -> None:
    book = ApprovalBook()
    book.set_mode(MODE_SESSION)
    book.record_approve("uacc.click")
    decision, reason = policy.decide_with_approvals(
        "click", approvals=book, **_confirm_kwargs()
    )
    assert decision == policy.ALLOW and "session" in reason

    book.set_mode(MODE_STANDING)
    book.record_approve("uacc.click")
    decision, reason = policy.decide("click", approvals=book, **_confirm_kwargs())
    assert decision == policy.ALLOW and "standing" in reason

    book.revoke("uacc.click")
    decision, _ = policy.decide_with_approvals(
        "click", approvals=book, **_confirm_kwargs()
    )
    assert decision == policy.CONFIRM


def test_standing_persists_session_does_not(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    book = ApprovalBook(path)
    book.set_mode(MODE_STANDING)
    book.record_approve("uacc.click")
    book.set_mode(MODE_SESSION)
    book.record_approve("uacc.type")

    revived = ApprovalBook(path)
    assert revived.covers("click", "uacc.click") == MODE_STANDING
    assert revived.covers("type", "uacc.type") is None
    snap = revived.snapshot()
    assert snap["mode"] == MODE_SESSION
    assert snap["session"] == {}


def test_repeated_deny_trips_circuit_and_revokes_standing() -> None:
    book = ApprovalBook()
    book.set_mode(MODE_STANDING)
    book.record_approve("uacc.click")
    for _ in range(CIRCUIT_TRIPS - 1):
        book.record_deny("uacc.click")
        assert book.covers("click", "uacc.click") == MODE_STANDING
    snap = book.record_deny("uacc.click")
    assert snap["mode"] == MODE_ONE_OFF
    assert "uacc.click" in snap["circuit"]
    assert "uacc.click" not in snap["allow"]
    assert book.covers("click", "uacc.click") is None
    decision, reason = policy.decide_with_approvals(
        "click", approvals=book, **_confirm_kwargs()
    )
    assert decision == policy.CONFIRM
    assert "circuit-breaker" in reason


def test_agent_grants_only_tighten_crew_floor() -> None:
    book = ApprovalBook()
    book.set_mode(MODE_STANDING)
    book.record_approve("uacc.click")
    denied, reason = policy.decide_with_approvals(
        "click",
        approvals=book,
        denied=frozenset({"click"}),
        **_confirm_kwargs(),
    )
    assert denied == policy.DENY and "grant" in reason

    off, _ = policy.decide_with_approvals(
        "click",
        server="uacc",
        armed=True,
        master_on=False,
        approvals=book,
    )
    assert off == policy.DENY

    allowed, _ = policy.decide_with_approvals(
        "click",
        approvals=book,
        allowed=frozenset({"screenshot"}),
        **_confirm_kwargs(),
    )
    assert allowed == policy.DENY


def test_login_wall_is_never_auto_allowed() -> None:
    book = ApprovalBook()
    book.set_mode(MODE_STANDING)
    book.record_approve("uacc.type_text")
    decision, _ = policy.decide_with_approvals(
        "type_text",
        server="uacc",
        armed=True,
        master_on=True,
        approvals=book,
        args={"password": "x"},
    )
    assert decision == policy.CONFIRM


# ---------------------------------------------------------------------------
# Per-agent approval policy (ported from C2 crew-harness-gap-wave). It sits on
# top of ``policy.decide`` and may only tighten its verdict, never loosen it.
# ---------------------------------------------------------------------------

_RANK = {policy.ALLOW: 0, policy.CONFIRM: 1, policy.TAKEOVER: 2, policy.DENY: 3}


def test_empty_policy_passes_the_base_decision_through() -> None:
    base = policy.decide("Screenshot", server="windows-mcp", armed=True, master_on=True)
    decision, reason = decide_with_approvals(base, "Screenshot", server="windows-mcp")
    assert decision == policy.ALLOW
    assert reason.startswith(LAYER_POLICY)
    assert "read-only capture tool" in reason
    assert EMPTY.is_empty() is True


def test_auto_tools_cannot_upgrade_a_confirm() -> None:
    # The rule the whole module exists for: a mutating tool on an armed server
    # still stops for the operator, no matter what the agent was spawned with.
    base = policy.decide("Type", server="windows-mcp", armed=True, master_on=True)
    assert base[0] == policy.CONFIRM

    loose = ApprovalPolicy(auto_tools=frozenset({"Type", "windows-mcp.Type"}))
    decision, reason = decide_with_approvals(
        base, "Type", server="windows-mcp", approvals=loose
    )
    assert decision == policy.CONFIRM
    assert "cannot loosen" in reason
    assert reason.startswith(LAYER_POLICY)


def test_auto_tools_cannot_upgrade_a_deny() -> None:
    for armed, master_on in ((True, False), (False, True), (False, False)):
        base = policy.decide(
            "Screenshot", server="windows-mcp", armed=armed, master_on=master_on
        )
        assert base[0] == policy.DENY
        loose = ApprovalPolicy(auto_tools=frozenset({"Screenshot"}))
        decision, reason = decide_with_approvals(
            base, "Screenshot", server="windows-mcp", approvals=loose
        )
        assert decision == policy.DENY
        # the refusal still names the fix, not just "denied"
        assert ("CORTEX_COMPUTER_CONTROL" in reason) or ("not armed" in reason)
        assert reason.startswith(LAYER_POLICY)


def test_auto_tools_cannot_upgrade_a_takeover() -> None:
    decision, reason = decide_with_approvals(
        (policy.TAKEOVER, "login wall"),
        "Type",
        server="windows-mcp",
        approvals=ApprovalPolicy(auto_tools=frozenset({"Type"})),
    )
    assert decision == policy.TAKEOVER
    assert "cannot loosen" in reason


def test_auto_tools_only_bites_inside_an_allow() -> None:
    base = policy.decide("Screenshot", server="windows-mcp", armed=True, master_on=True)
    decision, reason = decide_with_approvals(
        base,
        "Screenshot",
        server="windows-mcp",
        approvals=ApprovalPolicy(auto_tools=frozenset({"Screenshot"})),
    )
    assert decision == policy.ALLOW
    assert reason.startswith(LAYER_AGENT)
    assert "within a policy ALLOW" in reason


def test_approve_tools_makes_an_allow_stop_for_the_operator() -> None:
    base = policy.decide("Screenshot", server="windows-mcp", armed=True, master_on=True)
    assert base[0] == policy.ALLOW
    decision, reason = decide_with_approvals(
        base,
        "Screenshot",
        server="windows-mcp",
        approvals=ApprovalPolicy(approve_tools=frozenset({"Screenshot"})),
    )
    assert decision == policy.CONFIRM
    assert reason.startswith(LAYER_AGENT)
    assert "approve list" in reason


def test_approve_beats_auto_when_a_tool_is_on_both_lists() -> None:
    base = (policy.ALLOW, "read-only capture tool on an armed server")
    decision, _ = decide_with_approvals(
        base,
        "Screenshot",
        server="windows-mcp",
        approvals=ApprovalPolicy(
            approve_tools=frozenset({"Screenshot"}),
            auto_tools=frozenset({"Screenshot"}),
        ),
    )
    assert decision == policy.CONFIRM


def test_reject_tools_deny_every_base_decision_with_a_reason() -> None:
    pol = ApprovalPolicy(
        reject_tools=frozenset({"Screenshot"}),
        reject_reason="off-limits for this teammate",
    )
    for base_decision in (policy.ALLOW, policy.CONFIRM, policy.TAKEOVER, policy.DENY):
        decision, reason = decide_with_approvals(
            (base_decision, "base"), "Screenshot", server="windows-mcp", approvals=pol
        )
        assert decision == policy.DENY
        assert reason.startswith(LAYER_AGENT)
        assert "off-limits for this teammate" in reason


def test_reject_beats_approve_and_auto() -> None:
    decision, _ = decide_with_approvals(
        (policy.ALLOW, "base"),
        "Screenshot",
        server="windows-mcp",
        approvals=ApprovalPolicy(
            approve_tools=frozenset({"Screenshot"}),
            auto_tools=frozenset({"Screenshot"}),
            reject_tools=frozenset({"Screenshot"}),
        ),
    )
    assert decision == policy.DENY


@pytest.mark.parametrize(
    "spelling",
    ["Type", "windows-mcp.Type", "mcp_windows-mcp_Type"],
)
def test_every_spelling_of_a_tool_hits_the_reject_list(spelling: str) -> None:
    # The operator writes one form, the model sees another. A reject list that
    # matched only one spelling would be no protection at all.
    decision, _ = decide_with_approvals(
        (policy.CONFIRM, "base"),
        "Type",
        server="windows-mcp",
        approvals=ApprovalPolicy(reject_tools=frozenset({spelling})),
    )
    assert decision == policy.DENY


def test_internal_tools_can_be_rejected_and_watched_per_agent() -> None:
    # C2 used ``write_file``; main's crew-internal write tool is ``ws_write``.
    base = policy.decide("ws_write", server=None, armed=False, master_on=False)
    assert base[0] == policy.ALLOW

    watched = ApprovalPolicy(approve_tools=frozenset({"ws_write"}))
    assert decide_with_approvals(base, "ws_write", approvals=watched)[0] == policy.CONFIRM

    banned = ApprovalPolicy(reject_tools=frozenset({"ws_write"}))
    assert decide_with_approvals(base, "ws_write", approvals=banned)[0] == policy.DENY


def test_layer_is_never_looser_than_policy_across_the_matrix() -> None:
    """The security property, asserted exhaustively rather than by example."""
    tools = ["Screenshot", "Type", "BrandNewTool", "uacc_query"]
    greedy = ApprovalPolicy(
        auto_tools=frozenset(
            {n for t in tools for n in (t, f"windows-mcp.{t}", f"mcp_windows-mcp_{t}")}
        )
    )
    for tool, armed, master_on in itertools.product(tools, (True, False), (True, False)):
        base = policy.decide(tool, server="windows-mcp", armed=armed, master_on=master_on)
        final = decide_with_approvals(base, tool, server="windows-mcp", approvals=greedy)
        assert _RANK[final[0]] >= _RANK[base[0]], (tool, armed, master_on, base, final)


def test_unknown_base_decision_fails_closed() -> None:
    decision, reason = decide_with_approvals(("maybe", "?"), "Screenshot")
    assert decision == policy.DENY
    assert "unknown decision" in reason


def test_from_spawn_args_parses_list_json_and_csv() -> None:
    pol = ApprovalPolicy.from_spawn_args(
        {
            "approve_tools": ["Screenshot"],
            "auto_tools": '["uacc_query", "Wait"]',
            "reject_tools": "Type, Click ,",
        }
    )
    assert pol.approve_tools == frozenset({"Screenshot"})
    assert pol.auto_tools == frozenset({"uacc_query", "Wait"})
    assert pol.reject_tools == frozenset({"Type", "Click"})
    assert pol.as_dict()["reject_tools"] == ["Click", "Type"]

    empty = ApprovalPolicy.from_spawn_args(None)
    assert empty.is_empty() is True
    assert ApprovalPolicy.from_spawn_args({"auto_tools": 17}).is_empty() is True


# Every DENY branch ``policy.decide`` has today, as (id, tool, decide kwargs,
# substring of the reason). If policy.decide grows a new DENY branch, the
# drift test below fails until a case is added here.
_DENY_CASES = [
    (
        "agent-grant-denies",
        "click",
        {"server": "uacc", "armed": True, "master_on": True, "denied": frozenset({"click"})},
        "agent grant denies",
    ),
    (
        "unknown-internal-tool",
        "not_a_crew_tool",
        {"server": None, "armed": True, "master_on": True},
        "unknown internal tool",
    ),
    (
        "agent-grant-does-not-allow",
        "click",
        {
            "server": "uacc",
            "armed": True,
            "master_on": True,
            "allowed": frozenset({"screenshot"}),
        },
        "agent grant does not allow",
    ),
    (
        "master-switch-off",
        "screenshot",
        {"server": "uacc", "armed": True, "master_on": False},
        "CORTEX_COMPUTER_CONTROL",
    ),
    (
        "server-not-armed",
        "screenshot",
        {"server": "uacc", "armed": False, "master_on": True},
        "not armed",
    ),
]


def _every_spelling(tool: str, server: str | None) -> frozenset[str]:
    names = {tool}
    if server:
        names |= {f"{server}.{tool}", f"mcp_{server}_{tool}"}
    return frozenset(names)


@pytest.mark.parametrize(
    ("tool", "kwargs", "needle"),
    [case[1:] for case in _DENY_CASES],
    ids=[case[0] for case in _DENY_CASES],
)
def test_per_agent_grant_never_turns_a_policy_deny_into_allow(
    tool: str, kwargs: dict[str, object], needle: str
) -> None:
    # Even with a standing crew grant for the tool in the book, and every
    # loosening arm of the per-agent policy naming it, a DENY stays a DENY.
    server = kwargs["server"]
    assert server is None or isinstance(server, str)
    book = ApprovalBook()
    book.set_mode(MODE_STANDING)
    book.record_approve(f"{server}.{tool}" if server else tool)
    base = policy.decide(tool, approvals=book, **kwargs)  # type: ignore[arg-type]
    assert base[0] == policy.DENY
    assert needle in base[1]

    spellings = _every_spelling(tool, server)
    greedy = ApprovalPolicy(auto_tools=spellings, approve_tools=spellings)
    for pol in (None, EMPTY, greedy, ApprovalPolicy(auto_tools=spellings)):
        decision, reason = decide_with_approvals(base, tool, server=server, approvals=pol)
        assert decision == policy.DENY, (pol, decision, reason)
        assert reason.startswith(LAYER_POLICY)
        assert needle in reason


def test_deny_cases_cover_every_deny_branch_of_policy_decide() -> None:
    tree = ast.parse(textwrap.dedent(inspect.getsource(policy.decide)))
    deny_returns = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Return)
        and isinstance(node.value, ast.Tuple)
        and node.value.elts
        and isinstance(node.value.elts[0], ast.Name)
        and node.value.elts[0].id == "DENY"
    ]
    assert len(deny_returns) == len(_DENY_CASES), (
        "policy.decide changed its DENY branches; add a case to _DENY_CASES"
    )
