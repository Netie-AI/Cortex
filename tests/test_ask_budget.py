"""Free first, then a hard USD stop. No network."""

from CortexOS.integrations import ask_budget
from CortexOS.integrations.ask_budget import budget_block, estimate_usd


def setup_function() -> None:
    ask_budget.reset()


def test_free_catalogue_costs_nothing() -> None:
    messages = [{"role": "user", "content": "count schools"}]
    for model in (
        "auto",
        "ollama/qwen2.5",
        "gemini-3.5-flash",
        "openai/gpt-oss-120b",
        "qwen/qwen3.6-27b",
        "meta-llama/llama-3.3-70b-instruct:free",
        "llama3.1-8b",
    ):
        assert estimate_usd(model, messages, 600) == 0.0
        assert budget_block(model, messages, 600) == ""


def test_premium_stays_off() -> None:
    reason = budget_block("gpt-4o", [{"role": "user", "content": "hi"}], 600)
    assert reason.startswith("budget: premium")
    assert budget_block("claude-opus-4", [{"role": "user", "content": "hi"}], 600).startswith(
        "budget: premium"
    )


def test_deepseek_short_call_is_allowed() -> None:
    messages = [{"role": "user", "content": "select count(*) from schools"}]
    assert budget_block("deepseek-v4-flash", messages, 600) == ""
    assert 0 < estimate_usd("deepseek-v4-flash", messages, 600) <= 0.02


def test_deepseek_monster_prompt_stops() -> None:
    messages = [{"role": "user", "content": "x" * 600_000}]
    reason = budget_block("deepseek-v4-flash", messages, 600)
    assert "over" in reason


def test_run_cap_stops_the_next_paid_call() -> None:
    ask_budget._spent = 5.0
    reason = budget_block("deepseek-v4-flash", [{"role": "user", "content": "select 1"}], 600)
    assert "run estimate" in reason
    assert budget_block("qwen/qwen3.6-27b", [{"role": "user", "content": "select 1"}], 600) == ""


def test_unknown_price_is_refused() -> None:
    assert budget_block("some-new-vendor/mega", [{"role": "user", "content": "hi"}], 600).startswith(
        "budget: unknown"
    )
