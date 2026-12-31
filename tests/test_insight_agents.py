"""INSIGHT-AGENTS-01 (#526): slice-1 engine, offline.

Fake asker and fake models only. No model API is called (founder ruling
2026-12-02: no paid Claude API for DMS or Cortex testing). These tests prove
the plumbing and the code checks (D2-D5). Whether a real verifier catches a
real wrong claim is measured in D6 (#527), not here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from CortexOS.insight_agents import MAX_UNITS, InsightRun
from CortexOS.insight_agents.asker import DmsAsker, fact_from_envelope
from CortexOS.insight_agents.checks import check_claim, unsupported_figures
from CortexOS.insight_agents.models import FreeRouteModels, PaidModelRefused, Reply
from CortexOS.insight_agents.store import RunStore
from CortexOS.insight_agents.types import Fact

# --- a synthetic company --------------------------------------------------

CATALOG = [
    {"name": "orders", "row_count": 1200, "columns": ["region", "month", "revenue", "discount"]},
    {"name": "stock", "row_count": 300, "columns": ["warehouse", "sku", "on_hand"]},
    {"name": "staff", "row_count": 80, "columns": ["team", "month", "leavers"]},
    {"name": "payments", "row_count": 500, "columns": ["vendor", "amount", "paid_on"]},
    {"name": "tickets", "row_count": 0, "columns": ["opened", "status"]},
]

ROWS = {
    "sales": (["region", "discount_rate"], [{"region": "North", "discount_rate": 0.183},
                                            {"region": "South", "discount_rate": 0.052}]),
    "ops": (["warehouse", "stockout_days"], [{"warehouse": "Shah Alam", "stockout_days": 17},
                                             {"warehouse": "Penang", "stockout_days": 1}]),
    "hr": (["team", "quarter", "leavers"], [{"team": "Picking", "quarter": "2026-Q3",
                                             "leavers": 9}]),
    "finance": (["vendor", "duplicate_payments"], [{"vendor": "Acme Supply",
                                                    "duplicate_payments": 1250400.5}]),
}

UNITS = [
    {"unit_id": "sales", "department": "Sales", "focus": "discount leakage", "tables": ["orders"]},
    {"unit_id": "ops", "department": "Operations", "focus": "stockouts", "tables": ["stock"]},
    {"unit_id": "hr", "department": "HR", "focus": "attrition", "tables": ["staff"]},
    {"unit_id": "finance", "department": "Finance", "focus": "duplicate payments",
     "tables": ["payments"]},
    {"unit_id": "support", "department": "Support", "focus": "ticket backlog",
     "tables": ["tickets"]},
]

GOOD_CLAIM = {
    "sales": "North's discount rate is 18.3%, against 5.2% in South.",
    "ops": "Shah Alam had 17 stockout days, Penang had 1.",
    "hr": "Picking lost 9 people in 2026-Q3.",
    "finance": "Acme Supply has RM1.25M in duplicate payments.",
}


class FakeAsker:
    def __init__(self) -> None:
        self.asks: list[str] = []

    def tables(self, space_id: str) -> list[dict[str, Any]]:
        return CATALOG

    def ask(self, question: str, space_id: str, tables: list[str]) -> dict[str, Any]:
        self.asks.append(question)
        unit = question.split(":")[0]
        if unit not in ROWS:
            return {"abstained": True, "answer": "no such measure", "rows": []}
        cols, rows = ROWS[unit]
        return {
            "abstained": False,
            "badge": "verified",
            "columns": cols,
            "rows": rows,
            "audit_id": f"audit-{abs(hash(question)) % 10**8}",
            "sql_used": f"SELECT * FROM {tables[0]}",
        }


def _payload(messages: list[dict[str, str]]) -> dict[str, Any]:
    first_user = next(m for m in messages if m["role"] == "user")
    return json.loads(first_user["content"].split("\n", 1)[1])


class FakeModels:
    """Scripted replies per role. ``served`` names the model that 'answered'."""

    def __init__(
        self,
        *,
        units: list[dict[str, Any]] | None = None,
        mode: str = "review",
        verifier_served: str = "free/model-b",
        extra_claims: dict[str, list[dict[str, Any]]] | None = None,
        writer_extra: list[dict[str, Any]] | None = None,
        kill_on: str = "",
    ) -> None:
        self.units = units if units is not None else UNITS
        self.mode = mode
        self.verifier_served = verifier_served
        self.extra_claims = extra_claims or {}
        self.writer_extra = writer_extra or []
        self.kill_on = kill_on
        self.calls: list[str] = []

    def call(self, role: str, messages: list[dict[str, str]], *, max_tokens: int) -> Reply:
        self.calls.append(role)
        if role == self.kill_on:
            raise RuntimeError("killed mid-run")
        data = _payload(messages)
        system = messages[0]["content"]
        served = self.verifier_served if role == "verifier" else "free/model-a"
        if role == "lead":
            units = self.units[:1] if self.mode == "single" else self.units
            body: dict[str, Any] = {"mode": self.mode, "units": units}
        elif role == "analyst" and "Write up to 4 questions" in system:
            uid = next(u["unit_id"] for u in self.units if u["department"] == data["department"])
            body = {"questions": [f"{uid}: worst segment", f"{uid}: trend"]}
        elif role == "analyst":
            uid = data["facts"][0]["fact_id"].rsplit("_f", 1)[0]
            claims = [{"claim_id": "c1", "text": GOOD_CLAIM[uid], "fact_ids": [f"{uid}_f0"]}]
            body = {"claims": claims + self.extra_claims.get(uid, []), "abstain_reason": None}
        elif role == "verifier":
            body = {
                "verdicts": [
                    {
                        "claim_id": c["claim_id"],
                        "verdict": "fail" if "rose" in c["text"] else "pass",
                        "reason": "direction" if "rose" in c["text"] else "matches rows",
                    }
                    for c in data["claims"]
                ]
            }
        else:  # writer
            claims = [c for u in data["units"] for c in u["claims"]]
            body = {
                "headline": {"text": claims[0]["text"], "claim_ids": [claims[0]["claim_id"]]},
                "findings": [{"text": c["text"], "claim_ids": [c["claim_id"]]} for c in claims]
                + self.writer_extra,
                "recommendations": [
                    {"text": "Cap regional discounts and audit vendor payments.",
                     "claim_ids": [claims[0]["claim_id"]]}
                ],
            }
        return Reply(ok=True, text=json.dumps(body), requested=served, served=served)


def _run(tmp_path: Path, models: FakeModels, asker: FakeAsker | None = None, **kw: Any):
    runner = InsightRun(asker or FakeAsker(), models, db_path=tmp_path / "ia.db", **kw)
    return runner, runner.run("Which department has a problem?", "space-1")


def _report_text(record: dict[str, Any]) -> str:
    rep = record["report"] or {}
    parts = [rep.get("headline") or {}] + rep.get("findings", []) + rep.get("recommendations", [])
    return " ".join(p.get("text", "") for p in parts)


# --- D3: spawn policy ------------------------------------------------------


def test_review_spawns_one_agent_per_department_with_data(tmp_path: Path) -> None:
    runner, record = _run(tmp_path, FakeModels())
    assert record["spawned_units"] == ["sales", "ops", "hr", "finance"]
    saved = RunStore(tmp_path / "ia.db").get(record["run_id"])
    assert saved["spawned_units"] == ["sales", "ops", "hr", "finance"]
    assert saved["status"] == "done"
    # The department with no rows got no agent and a stated gap.
    assert any(g["where"] == "unit:support" and "data missing" in g["why"] for g in record["gaps"])
    assert "support" not in record["units"]


def test_single_question_spawns_one_agent(tmp_path: Path) -> None:
    _, record = _run(tmp_path, FakeModels(mode="single"))
    assert record["mode"] == "single"
    assert record["spawned_units"] == ["sales"]


def test_company_review_never_exceeds_the_cap(tmp_path: Path) -> None:
    catalog = [{"name": f"t{i}", "row_count": 10, "columns": ["x"]} for i in range(12)]
    units = [
        {"unit_id": f"d{i}", "department": f"Dept {i}", "focus": "anything", "tables": [f"t{i}"]}
        for i in range(12)
    ]

    class WideAsker(FakeAsker):
        def tables(self, space_id: str) -> list[dict[str, Any]]:
            return catalog

    class WideModels(FakeModels):
        def call(self, role: str, messages: list[dict[str, str]], *, max_tokens: int) -> Reply:
            if role == "lead":
                self.calls.append(role)
                body = {"mode": "review", "units": units}
                return Reply(ok=True, text=json.dumps(body), served="free/model-a")
            # Every unit abstains past the plan; only the spawn count matters here.
            self.calls.append(role)
            return Reply(ok=True, text=json.dumps({"questions": ["nothing: x"]}),
                         served="free/model-a")

    _, record = _run(tmp_path, WideModels(units=units), asker=WideAsker())
    assert len(record["spawned_units"]) == MAX_UNITS == 10
    assert sum("cap of 10" in g["why"] for g in record["gaps"]) == 2


# --- D4: claims must cite executed facts, and figures must be in the rows ---


def test_uncited_and_wrong_figure_claims_are_dropped(tmp_path: Path) -> None:
    extra = {
        "sales": [
            {"claim_id": "c2", "text": "Discounts cost the company dearly.", "fact_ids": []},
            {"claim_id": "c3", "text": "North's discount rate is 23.0%.", "fact_ids": ["sales_f0"]},
            {"claim_id": "c4", "text": "South gave 5.2% off.", "fact_ids": ["sales_f9"]},
        ]
    }
    _, record = _run(tmp_path, FakeModels(extra_claims=extra))
    dropped = {c["claim_id"]: c["why"] for c in record["units"]["sales"]["claims_dropped"]}
    assert dropped["c2"].startswith("uncited")
    assert dropped["c3"] == "figure not in cited rows: 23.0"
    assert dropped["c4"].startswith("cites a fact that did not execute")
    text = _report_text(record)
    assert "23.0" not in text and "dearly" not in text
    # The good claim still reached the owner.
    assert "18.3%" in text


def test_writer_cannot_add_a_figure(tmp_path: Path) -> None:
    extra = [{"text": "Fixing this saves RM 400,000 a year.", "claim_ids": ["sales:c1"]},
             {"text": "Payroll is fine.", "claim_ids": ["hr:c9"]}]
    _, record = _run(tmp_path, FakeModels(writer_extra=extra))
    why = {d["text"]: d["why"] for d in record["report"]["dropped"]}
    assert why["Fixing this saves RM 400,000 a year."].startswith("figure not in cited claims")
    assert why["Payroll is fine."] == "cites no verified claim"
    assert "400,000" not in _report_text(record)
    for item in record["report"]["findings"]:
        assert item["fact_ids"], "every served finding names the executed facts behind it"


# --- D5: different-model verifier, stamped, blocking -----------------------


def test_verifier_fail_keeps_a_planted_claim_out(tmp_path: Path) -> None:
    # Figures are all in the rows, so code passes it; the direction is wrong.
    planted = {"ops": [{"claim_id": "c2", "text": "Stockout days rose to 17 at Shah Alam.",
                        "fact_ids": ["ops_f0"]}]}
    _, record = _run(tmp_path, FakeModels(extra_claims=planted))
    ops = record["units"]["ops"]
    assert [c["claim_id"] for c in ops["claims_kept"]] == ["c1", "c2"]
    assert {v["claim_id"]: v["verdict"] for v in ops["verdicts"]} == {"c1": "pass", "c2": "fail"}
    assert [c["claim_id"] for c in ops["verified"]] == ["ops:c1"]
    assert "rose" not in _report_text(record)


def test_models_are_stamped_and_the_verifier_differs(tmp_path: Path) -> None:
    _, record = _run(tmp_path, FakeModels())
    for unit in record["units"].values():
        claims, verify = unit["stamps"]["claims"], unit["stamps"]["verify"]
        assert claims["served"] == "free/model-a" and verify["served"] == "free/model-b"
        assert claims["prompt_version"].startswith("analyst_claims.v1+")
        assert verify["prompt_version"].startswith("verifier.v1+")
    assert record["report"]["stamp"]["prompt_version"].startswith("writer.v1+")


def test_same_served_model_verifier_fails_closed(tmp_path: Path) -> None:
    _, record = _run(tmp_path, FakeModels(verifier_served="free/model-a"))
    for unit in record["units"].values():
        assert unit["verified"] == []
        assert all(v["verdict"] == "unsure" for v in unit["verdicts"])
    assert record["report"] is None
    assert any("no verified claims" in g["why"] for g in record["gaps"])


def test_the_same_model_from_another_provider_is_not_independent(tmp_path: Path) -> None:
    # The analyst is served free/model-a; the same model through another hop and a
    # :free tag is still model-a, so no claim passes and nothing is reported.
    _, record = _run(tmp_path, FakeModels(verifier_served="openrouter/free/model-a:free"))
    for unit in record["units"].values():
        assert unit["verified"] == []
        assert {v["reason"] for v in unit["verdicts"]} == {
            "verifier served model is not independent of the analyst's"
        }
    assert record["report"] is None and _report_text(record) == ""


def test_parallel_one_sends_one_ask_at_a_time(tmp_path: Path) -> None:
    import threading
    import time

    class CountingAsker(FakeAsker):
        def __init__(self) -> None:
            super().__init__()
            self._lock = threading.Lock()
            self.live = self.peak = 0

        def ask(self, question: str, space_id: str, tables: list[str]) -> dict[str, Any]:
            with self._lock:
                self.live += 1
                self.peak = max(self.peak, self.live)
            try:
                time.sleep(0.02)
                return super().ask(question, space_id, tables)
            finally:
                with self._lock:
                    self.live -= 1

    asker = CountingAsker()
    _, record = _run(tmp_path, FakeModels(), asker=asker, max_parallel=1)
    assert asker.peak == 1 and len(asker.asks) == 8
    assert "18.3%" in _report_text(record)


# --- D2: kill and resume -----------------------------------------------------


def _fact_set(record: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (f["fact_id"], f["rows_hash"]) for u in record["units"].values() for f in u["facts"]
    }


def test_killed_run_resumes_without_redoing_finished_steps(tmp_path: Path) -> None:
    asker = FakeAsker()
    killer = FakeModels(kill_on="verifier")
    runner = InsightRun(asker, killer, db_path=tmp_path / "ia.db")
    with pytest.raises(RuntimeError, match="killed"):
        runner.run("Which department has a problem?", "space-1", run_id="r1")
    assert RunStore(tmp_path / "ia.db").get("r1")["status"] == "stopped"
    asks_before = len(asker.asks)

    healthy = FakeModels()
    resumed = InsightRun(asker, healthy, db_path=tmp_path / "ia.db").resume("r1")
    assert resumed["run_id"] == "r1"
    # Plan, asks, facts and claims were finished before the kill: none re-ran.
    assert "lead" not in healthy.calls and "analyst" not in healthy.calls
    assert len(asker.asks) == asks_before
    assert healthy.calls.count("verifier") == 4 and healthy.calls.count("writer") == 1
    assert any(k.startswith("unit:ops:fact:") for k in resumed["steps_replayed"])

    fresh_asker = FakeAsker()
    fresh = InsightRun(fresh_asker, FakeModels(), db_path=tmp_path / "other.db").run(
        "Which department has a problem?", "space-1"
    )
    assert _fact_set(resumed) == _fact_set(fresh)
    assert _report_text(resumed) == _report_text(fresh)


# --- code checks -----------------------------------------------------------


def _fact(rows: list[dict[str, Any]]) -> Fact:
    return Fact("u_f0", "u", "q", list(rows[0]), rows, len(rows), "audit-1")


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Revenue was 1,234,567.", True),
        ("Revenue was about 1.23M.", True),
        ("Revenue was 1.3M.", False),
        ("Margin was 18.3%.", True),  # ratio cell 0.183
        ("Margin was 18%.", True),
        ("Margin was 19%.", False),
        ("Returns fell 4.2%.", True),  # sign is prose; the verifier checks direction
        ("In 2026-03 there were 3 rows.", True),  # year from a date cell, row count
        ("There were 7 rows.", False),
        # Grok review @ d69242bb: digits in a date are not a quantity at another scale,
        ("In 2026-03 revenue was 2026 million.", False),
        # and only a ratio cell (at most 1) reads as a percent: change 4.2 is not 420%.
        ("Returns grew 420%.", False),
        ("Change was 100%.", True),  # ratio cell 1.0
    ],
)
def test_figure_support(text: str, ok: bool) -> None:
    fact = _fact([
        {"month": "2026-03", "revenue": 1234567, "margin": 0.183, "change": -4.2},
        {"month": "2026-04", "revenue": "1100000.00", "margin": 0.2, "change": 1.0},
        {"month": "2026-05", "revenue": 900000, "margin": 0.25, "change": 0.5},
    ])
    assert (unsupported_figures(text, [fact]) == []) is ok


def test_figure_from_the_question_is_allowed() -> None:
    fact = _fact([{"region": "North", "revenue": 10}])
    assert check_claim("Top 5 regions: North leads with 10.", ["u_f0"], {"u_f0": fact},
                       context="Show the top 5 regions") == ""
    # The question's 5 is a count; it does not allow 5 million.
    assert check_claim("Losses were 5 million.", ["u_f0"], {"u_f0": fact},
                       context="Show the top 5 regions") == "figure not in cited rows: 5"


def test_writer_cannot_rescale_a_date_into_an_amount(tmp_path: Path) -> None:
    # hr's verified claim cites a row with quarter "2026-Q3"; the writer turns the year
    # into money. Code drops it before the owner sees it.
    extra = [{"text": "Picking lost 2026 million in 2026-Q3.", "claim_ids": ["hr:c1"]}]
    _, record = _run(tmp_path, FakeModels(writer_extra=extra))
    why = {d["text"]: d["why"] for d in record["report"]["dropped"]}
    assert why["Picking lost 2026 million in 2026-Q3."].startswith("figure not in cited claims")
    assert "2026 million" not in _report_text(record)
    assert "Picking lost 9 people in 2026-Q3." in _report_text(record)


def test_envelope_without_execution_is_not_a_fact() -> None:
    fact, why = fact_from_envelope(
        {"abstained": True, "abstain_reason": "ungranted"}, fact_id="f", unit_id="u", question="q"
    )
    assert fact is None and why == "abstained: ungranted"
    fact, why = fact_from_envelope(
        {"rows": [{"a": 1}], "columns": ["a"]}, fact_id="f", unit_id="u", question="q"
    )
    assert fact is None and why.startswith("no audit id")
    fact, why = fact_from_envelope(
        {"rows": [[1, "x"]], "columns": ["n", "s"], "audit_id": "a1", "total_count": 7},
        fact_id="f", unit_id="u", question="q",
    )
    assert fact is not None and fact.rows == [{"n": 1, "s": "x"}] and fact.row_count == 7


# --- adapters ---------------------------------------------------------------


def test_dms_asker_speaks_the_dms_routes() -> None:
    seen: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.url.path == "/v1/library/data-map":
            # The Space's uploads, beside the shared demo lake it must not plan on.
            return httpx.Response(200, json={
                "bronze_tables": [{"table": "bronze.orders", "row_count": 3}],
                "warehouse_tables": [{"table": "inventory", "row_count": 7}],
            })
        if request.url.path == "/v1/library/bronze/bronze.orders/preview":
            return httpx.Response(200, json={"columns": ["region", "revenue"], "rows": []})
        if request.url.path == "/v1/chat/ask":
            return httpx.Response(200, json={"rows": [{"region": "N", "revenue": 1}],
                                             "audit_id": "a1", "abstained": False})
        return httpx.Response(404, json={"detail": "not a route this adapter should call"})

    asker = DmsAsker("http://dms.test", api_key="k", transport=httpx.MockTransport(handler))
    assert asker.tables("s1") == [
        {"name": "bronze.orders", "row_count": 3, "columns": ["region", "revenue"]}
    ]
    assert all("warehouse" not in path for _, path, _ in seen)
    env = asker.ask("revenue by region", "s1", ["bronze.orders"])
    assert env["audit_id"] == "a1"
    assert seen[-1] == (
        "POST", "/v1/chat/ask",
        {"question": "revenue by region", "space_id": "s1", "grounded_tables": ["bronze.orders"]},
    )


def test_offline_dms_is_a_named_refusal_and_not_journaled(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    env = DmsAsker("http://dms.test", transport=httpx.MockTransport(handler)).ask("q", "s", [])
    assert env["abstained"] is True and env["badge"] == "engine_offline"
    fact, why = fact_from_envelope(env, fact_id="f", unit_id="u", question="q")
    assert fact is None and "unreachable" in why


def test_paid_models_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    for role in ("LEAD", "ANALYST", "VERIFIER", "WRITER"):
        monkeypatch.delenv(f"INSIGHT_PIN_{role}", raising=False)
    with pytest.raises(PaidModelRefused):
        FreeRouteModels(pins={"writer": "claude-sonnet-5-5"})
    with pytest.raises(PaidModelRefused):
        FreeRouteModels(pins={"verifier": "anthropic/claude-opus-5-5"})
    reply = FreeRouteModels().call("lead", [], max_tokens=10)
    assert not reply.ok and "INSIGHT_PIN_LEAD" in reply.reason


def test_package_does_not_import_crew_or_execute_sql() -> None:
    pkg = Path(__file__).resolve().parents[1] / "CortexOS" / "insight_agents"
    for src in pkg.glob("*.py"):
        text = src.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+CortexOS\.crew", text, re.M), src.name
        assert not re.search(r"duckdb|warehouse_db|guard_and_execute|sql_guardrail", text), (
            src.name
        )


# --- A2 scorer export (dms#849) --------------------------------------------


def test_export_has_the_scorer_shape_and_only_served_claims(tmp_path: Path) -> None:
    from CortexOS.insight_agents.__main__ import main
    from CortexOS.insight_agents.export import scorer_report

    observation = {"hr": [{"claim_id": "c2", "text": "Picking is the only team with leavers.",
                           "fact_ids": ["hr_f0"], "kind": "observation"}]}
    runner, record = _run(tmp_path, FakeModels(extra_claims=observation))
    report = scorer_report(record, company="kestrel", dms_sha="d" * 8)
    assert set(report) == {"company", "run_id", "cortex_sha", "dms_sha", "models", "claims",
                           "facts"}
    assert report["company"] == "kestrel" and report["dms_sha"] == "d" * 8
    assert report["cortex_sha"] == record["cortex_sha"] != ""
    assert report["models"]["writer"] == "free/model-a"
    assert report["models"]["verifier"] == "free/model-b"
    served = {c["text"]: c for c in report["claims"]}
    assert "Picking is the only team with leavers." in served
    assert served["Picking is the only team with leavers."]["kind"] == "observation"
    assert served["Shah Alam had 17 stockout days, Penang had 1."]["kind"] == "problem"
    fact_ids = {f["fact_id"] for f in report["facts"]}
    for claim in report["claims"]:
        assert claim["fact_ids"] and set(claim["fact_ids"]) <= fact_ids
    assert all(f["sql"].startswith("SELECT") for f in report["facts"])

    out = tmp_path / "kestrel.json"
    assert main(["export", "--run-id", record["run_id"], "--company", "kestrel",
                 "--db", str(tmp_path / "ia.db"), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["claims"] == report["claims"]


def test_forced_single_mode_survives_resume_and_exports_one_claim(tmp_path: Path) -> None:
    from CortexOS.insight_agents.export import scorer_report

    models = FakeModels(mode="review")  # the lead would fan out; the caller forces single
    runner = InsightRun(FakeAsker(), models, db_path=tmp_path / "ia.db")
    record = runner.run("What is North's discount rate?", "space-1", run_id="s1", mode="single")
    assert record["mode"] == "single" and record["spawned_units"] == ["sales"]
    lead_payload = models.calls.count("lead")
    assert lead_payload == 1

    again = InsightRun(FakeAsker(), FakeModels(), db_path=tmp_path / "ia.db").resume("s1")
    assert again["mode"] == "single" and again["spawned_units"] == ["sales"]

    report = scorer_report(record, company="kestrel", claim_id="kestrel-sales-q1")
    assert [c["claim_id"] for c in report["claims"]] == ["kestrel-sales-q1"]
    assert {f["fact_id"] for f in report["facts"]} == set(report["claims"][0]["fact_ids"])


def test_a_fallback_hop_does_not_stand_in_for_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.integrations import freeroute

    monkeypatch.delenv("CORTEX_FREEROUTE_ROLE", raising=False)
    served = {"model": "openai/gpt-oss-120b"}

    def fake_complete(task: str, messages: Any, **kw: Any) -> Any:
        stamp = freeroute.RouteStamp(call_id="c", task=task, requested=kw["pin"],
                                     served_model=served["model"])
        return freeroute.Completion(ok=True, text="{}", stamp=stamp, finish_reason="stop")

    monkeypatch.setattr(freeroute, "complete", fake_complete)
    models = FreeRouteModels(pins={"verifier": "google/gemini-3.1-flash-lite",
                                   "writer": "groq/openai/gpt-oss-120b"})
    assert models.call("writer", [], max_tokens=10).ok
    reply = models.call("verifier", [], max_tokens=10)
    assert not reply.ok and reply.reason.startswith("served openai/gpt-oss-120b, pinned")
    served["model"] = "anthropic/claude-sonnet-5-5"
    with pytest.raises(PaidModelRefused):
        models.call("writer", [], max_tokens=10)

    monkeypatch.setenv("CORTEX_FREEROUTE_ROLE", "1")
    with pytest.raises(ValueError, match="CORTEX_FREEROUTE_ROLE"):
        FreeRouteModels(pins={"writer": "groq/openai/gpt-oss-120b"})


def _strict_refusal(pin: str, wait: int | None) -> Exception:
    from CortexOS.integrations import freeroute

    return freeroute.FreeRouteStrictError(
        status=503, error_type="pin_unavailable", retry_after_s=wait,
        model_requested=pin, model_served=None, stamp=None,
    )


def test_a_short_strict_park_waits_and_resends_the_same_pin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VM 2026-12-03: four parallel verifies parked nemotron for 5 s and killed the run."""
    from CortexOS.integrations import freeroute

    monkeypatch.delenv("CORTEX_FREEROUTE_ROLE", raising=False)
    pin = "nvidia/nemotron-3-ultra-550b-a55b"
    sent: list[str] = []

    def fake_complete(task: str, messages: Any, **kw: Any) -> Any:
        sent.append(kw["pin"])
        if len(sent) < 3:
            raise _strict_refusal(kw["pin"], 5)
        stamp = freeroute.RouteStamp(call_id="c", task=task, requested=kw["pin"],
                                     served_model=pin)
        return freeroute.Completion(ok=True, text='{"verdicts": []}', stamp=stamp,
                                    finish_reason="stop")

    monkeypatch.setattr(freeroute, "complete", fake_complete)
    slept: list[float] = []
    models = FreeRouteModels(pins={"verifier": pin}, sleep=slept.append)
    reply = models.call("verifier", [], max_tokens=10)
    assert reply.ok and reply.served == pin and reply.text == '{"verdicts": []}'
    assert sent == [pin, pin, pin]  # never another model
    assert slept == [5.0, 5.0]


@pytest.mark.parametrize("wait", [23975, None])
def test_a_long_or_unnamed_strict_park_still_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, wait: int | None
) -> None:
    """A daily quota (gemini parked 6.7 h) or an open circuit raises; resume picks it up."""
    from CortexOS.integrations import freeroute

    monkeypatch.delenv("CORTEX_FREEROUTE_ROLE", raising=False)
    sent: list[str] = []

    def fake_complete(task: str, messages: Any, **kw: Any) -> Any:
        sent.append(kw["pin"])
        raise _strict_refusal(kw["pin"], wait)

    monkeypatch.setattr(freeroute, "complete", fake_complete)
    slept: list[float] = []
    models = FreeRouteModels(pins={"verifier": "gemini-3.1-flash-lite"}, sleep=slept.append)
    with pytest.raises(freeroute.FreeRouteStrictError):
        models.call("verifier", [], max_tokens=10)
    assert sent == ["gemini-3.1-flash-lite"] and slept == []


def test_short_parks_are_retried_a_bounded_number_of_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from CortexOS.insight_agents import models as models_mod
    from CortexOS.integrations import freeroute

    monkeypatch.delenv("CORTEX_FREEROUTE_ROLE", raising=False)
    sent: list[str] = []

    def fake_complete(task: str, messages: Any, **kw: Any) -> Any:
        sent.append(kw["pin"])
        raise _strict_refusal(kw["pin"], 2)

    monkeypatch.setattr(freeroute, "complete", fake_complete)
    slept: list[float] = []
    models = FreeRouteModels(pins={"writer": "openai/gpt-oss-120b"}, sleep=slept.append)
    with pytest.raises(freeroute.FreeRouteStrictError):
        models.call("writer", [], max_tokens=10)
    assert len(sent) == models_mod.STRICT_RETRIES + 1
    assert slept == [2.0] * models_mod.STRICT_RETRIES


def test_the_cli_names_a_long_park_and_how_to_resume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from CortexOS.insight_agents import __main__ as cli

    class _Stops:
        run_id = "r-park"

        def __init__(self, *a: Any, **kw: Any) -> None:
            pass

        def run(self, *a: Any, **kw: Any) -> Any:
            raise _strict_refusal("gemini-3.1-flash-lite", 23975)

    monkeypatch.delenv("CORTEX_FREEROUTE_ROLE", raising=False)
    monkeypatch.setattr(cli, "InsightRun", _Stops)
    rc = cli.main(["run", "--space", "s", "--question", "q", "--db", str(tmp_path / "r.db"),
                   "--dms-url", "http://dms.test"])
    err = capsys.readouterr().err
    assert rc == 3
    assert "gemini-3.1-flash-lite" in err and "23975 s" in err
    assert "resume --run-id r-park" in err and "Traceback" not in err


# --- D1: one command runs a company review ---------------------------------


def test_the_run_command_does_a_company_review_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``python -m CortexOS.insight_agents run`` end to end, fake asker and models."""
    from CortexOS.insight_agents import __main__ as cli

    monkeypatch.setattr(cli, "DmsAsker", lambda url=None: FakeAsker())
    monkeypatch.setattr(cli, "FreeRouteModels", FakeModels)
    out = tmp_path / "record.json"
    rc = cli.main(["run", "--space", "kestrel", "--question", "Which department has a problem?",
                   "--mode", "review", "--db", str(tmp_path / "r.db"), "--out", str(out)])
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["mode"] == "review"
    assert summary["spawned_units"] == ["sales", "ops", "hr", "finance"]
    saved = RunStore(tmp_path / "r.db").get(summary["run_id"])
    assert saved["status"] == "done"
    assert saved["spawned_units"] == summary["spawned_units"]
    record = json.loads(out.read_text(encoding="utf-8"))
    text = _report_text(record)
    for figure in ("18.3%", "17 stockout", "lost 9", "RM1.25M"):
        assert figure in text
    for item in record["report"]["findings"]:
        assert item["fact_ids"]
