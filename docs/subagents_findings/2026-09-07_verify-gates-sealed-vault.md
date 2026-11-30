---
keywords: [verify, cca-eval, ontology-bench, ledger, score_answers, sealed, 8090, 100-percent]
main_idea: Re-ran the accuracy gates this tick: DMS 114 passed (cca eval, ontology bench, invariants, sql-source, oracle), Cortex 26 passed. Live stack up. OpenVault sealed. 100% world coverage is not a claim. Live ask 404 on empty memory store; key fetch 500 is the seal.
---

# Verify gates (2026-09-07 this tick)

PREFLIGHT: HIT
reuse: 2026-09-07_full-suite-green-and-the-one-blocker.md, R-0010, F46

## This run (not the prior 814)

- DMS pytest tests/test_cca_eval.py tests/test_ontology_bench.py tests/invariants tests/test_sql_source_route.py tests/test_answer_oracle.py -> **114 passed**
- Cortex pytest tests/test_api/test_contract_ledger_seam.py tests/dms/test_f1_ledger.py tests/test_crew/test_engine_mcp.py tests/test_crew/test_config_policy.py -> **26 passed, 3 skipped**
- scripts/score_answers.py --docs tests/fixtures/hostile_score --oracle-only -> exit 0 (oracles recomputed; no live score)

## Live

- :8010 and :8011 /health 200 pack=dms
- :5000 healthz 200, **sealed=true**
- :8030 healthz 200 corpus 86
- :8040 /v1/plans 200
- :8090 /health 200 ask_mode=live demo_fallback=false. Startup logged key fetch 500 on /keys/intermediate. POST /v1/chat/ask 404 (memory Space store empty). Did not answer demo numbers.

## Do not

- Do not read 114 or the earlier 814 as world-task 100% accuracy (R-0010).
- Do not flip DMS_CCA_CASCADE.
- Do not dual-write seated dms#155.
- Do not unseal the vault from an agent.

## NEEDS-YOU

Passphrase unseal on :5000. Then live ask can be scored. Until then the customer path refuse is the correct result.
