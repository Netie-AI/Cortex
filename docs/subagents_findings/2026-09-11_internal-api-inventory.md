---
keywords: [internal-api, engine-routes, :8010, :8011, :8020, AGENT_TASK, generator_verifier, LOOP-02, F25, classify, RAG, crew-bridge]
main_idea: Cortex "smart brain" is the PACK=dms FastAPI engine (CortexOS.api.main). :8010 LIVE, :8011 DOWN this probe. Quality loop shipped (AGENT_TASK + independent verifier). RAG route-then-doc shipped. F25 classify absent from published contract. Crew :8020 is a client, not the brain.
---

# Cortex internal HTTP API inventory (2026-09-11)

PREFLIGHT: HIT (`2026-09-03_ticket-runner-docs-honesty`, STATUS LOOP-01/02).

Probe (GET `/health` only, no restart):

| Port | Role (convention) | Health |
|------|-------------------|--------|
| `:8010` | Constructor / default `start_cortex_engine.ps1` | **LIVE** HTTP 200 `{"status":"ok","pack":"dms"}` |
| `:8011` | Governed engine / Crew `CREW_ENGINE_URL` default | **DOWN** (curl exit 7, code 000) |
| `:8020` | Crew sidecar (`CortexOS.crew.server`) | not probed (out of scope for engine inventory) |

Same route table on both engine ports when running (`uvicorn CortexOS.api.main:app`). Live availability follows whichever process is up.

## Route inventory

| Route | Method | File:line | :8010 | :8011 | Status |
|-------|--------|-----------|-------|-------|--------|
| `/health` | GET | `CortexOS/api/app.py:143` | LIVE | DOWN | shipped |
| `/health/db` | GET | `CortexOS/api/app.py:147` | LIVE* | DOWN | shipped |
| `/health/features` | GET | `CortexOS/api/app.py:152` | LIVE* | DOWN | shipped |
| `/api/engine/run` | POST | `CortexOS/api/engine_routes.py:203` | LIVE* | DOWN | shipped (LOOP-02 agent preset) |
| `/api/engine/specs` | GET | `CortexOS/api/engine_routes.py:102` | LIVE* | DOWN | shipped |
| `/api/engine/backends` | GET | `CortexOS/api/engine_routes.py:121` | LIVE* | DOWN | shipped (registry; serving OOS) |
| `/api/engine/config` | POST | `CortexOS/api/engine_routes.py:153` | LIVE* | DOWN | shipped |
| `/api/engine/activity` | GET | `CortexOS/api/activity_routes.py:113` | LIVE* | DOWN | shipped (Crew health probe) |
| `/dms/secure` | POST | `CortexOS/api/sidecar_routes.py:44` | LIVE* | DOWN | shipped (DMS pack only) |
| `/dms/classify` | POST | `CortexOS/api/sidecar_routes.py:56` | LIVE* | DOWN | sidecar only; **not** on published contract (F25) |
| `/api/memory/upsert` | POST | `CortexOS/api/memory_routes.py:67` | LIVE* | DOWN | shipped (M0 brute-force store) |
| `/api/memory/query` | POST | `CortexOS/api/memory_routes.py:91` | LIVE* | DOWN | shipped |
| `/api/memory/assemble` | POST | `CortexOS/api/memory_routes.py:114` | LIVE* | DOWN | shipped |
| `/api/memory/stats` | GET | `CortexOS/api/memory_routes.py:158` | LIVE* | DOWN | shipped |
| `/api/routines` | GET | `CortexOS/api/routine_routes.py:63` | LIVE* | DOWN | shipped |
| `/api/routines/draft` | POST | `CortexOS/api/routine_routes.py:72` | LIVE* | DOWN | shipped |
| `/api/routines` | POST | `CortexOS/api/routine_routes.py:83` | LIVE* | DOWN | shipped |
| `/api/routines/tick` | POST | `CortexOS/api/routine_routes.py:103` | LIVE* | DOWN | shipped |
| `/api/connectors` | GET | `CortexOS/api/connector_routes.py:290` | LIVE* | DOWN | shipped (operator desk HTML) |
| `/api/connectors/dispatch` | POST | `CortexOS/api/connector_routes.py:247` | LIVE* | DOWN | shipped |
| `/api/connectors/agents` | GET | `CortexOS/api/connector_routes.py:203` | LIVE* | DOWN | shipped |
| `/cortex/constructor/run` | POST | `packs/dms/constructor_routes.py:440` | LIVE* | DOWN | shipped (DMS pack only) |
| `/cortex/constructor/generate` | POST | `packs/dms/constructor_routes.py:387` | LIVE* | DOWN | shipped |
| `/cortex/constructor/recommend` | POST | `packs/dms/constructor_routes.py:423` | LIVE* | DOWN | shipped |
| `/cortex` (skin) | GET | `packs/dms/constructor_routes.py:254` | LIVE* | DOWN | shipped |

\* inferred from live `:8010` process; not individually re-probed.

`netie.api.*` is an import alias to `CortexOS.*` (`netie/__init__.py`).

## AGENT_TASK / generator_verifier quality stop (file proof)

| Piece | File:line | What it does |
|-------|-----------|--------------|
| HTTP entry `architecture_preset=agent` | `CortexOS/api/engine_routes.py:203-214` | POST `/api/engine/run` -> `execute_run_plan` |
| Agent task runner + quality stop | `CortexOS/execution/run_plan.py:215-298` | Builds `NodeType.AGENT_TASK` with `_agent_verify_fn` (independent `request_type=agent_task.verify`) |
| Quality stop in loop | `CortexOS/execution/agent_task.py:194-220`, `460-476`, `572-577` | `stop_reason=quality` when independent verifier passes |
| Generator-verifier mechanics | `CortexOS/execution/generator_verifier.py:189-220` | `run_generator_verifier`; `normalize_criteria` refuses rubber-stamp |
| Unit tests | `tests/test_execution/test_f20b_quality_loop.py` | F20b quality termination |
| HTTP integration test | `tests/dms/test_run_plan.py:90-132` | `test_engine_agent_loop_http` asserts `stop_reason==quality` |

STATUS: LOOP-01/02 + EPIC-016 closed 2026-08-28.

## Smarter brain: shipped vs leftover

### Shipped (on disk + tests; brain logic)

- **Quality loop (F13 / LOOP-02):** AGENT_TASK stops on independent verifier, not only `max_steps`.
- **RAG (EPIC-015):** `RAG_KEYWORDS` -> `rag_answer` in `CortexOS/dms/query_service.py`; retrieve + route-then-doc closed per STATUS.
- **Memory plane:** `/api/memory/*` dual-brain KNN store.
- **OSR (G2.3):** open-set recognition before acting (`execution/osr.py`; `POST /api/engine/osr`).
- **Governance gate:** `/dms/secure`, ledger, contract `/v1/contract/*`.
- **Constructor compile-run:** `/cortex/constructor/*` + `constructor_graph.py`.
- **Routines + connectors:** scheduled work, operator desk.

### Leftover (not the current brain gap)

- **F25 classify on published contract:** `contract/openapi-1.2.0.json` has no classify route. Sidecar `POST /dms/classify` exists (`sidecar_routes.py:56`) but is AirGPT-sidecar, not contract surface. Per `2026-09-06_prd-ai-semantic-mds.md`.
- **Inference serving (OOS this intake):** backend registry + bakeoff (`engine_routes.py:253-266`) probe ollama/vllm; no hosted inference kernel. `local-inference` extra is optional pip dep only.
- **RAG-01 remainder:** live Qdrant in demo tier (STATUS re-slice); M0 brute-force is what ships on `/api/memory`.
- **Coordination patterns:** decision catalog only; execution stays DAG/workflow/AGENT_TASK (`engine_routes.py:281-283`).
- **DMS ModelProviderPort / CCA proposer:** DMS repo slice; Cortex does not block.
- **Palantir P1, JEPA/trained world model:** parked in findings/PARKING_LOT.

## Crew `:8020` vs engine (Crew is not the brain)

| | Engine `:8010`/`:8011` | Crew `:8020` |
|--|------------------------|--------------|
| Entry | `CortexOS.api.main:app` | `CortexOS.crew.server:create_app` |
| Role | Governed answer + agentic execution | Desktop conveyor UI, spaces, MCP, ship-gate |
| Calls Cortex | N/A (is Cortex) | `EngineBridge` (`CortexOS/crew/engine_bridge.py`) |
| Engine health | `/health` | `GET /crew/health` pings engine `GET /api/engine/activity` |
| Governed ask | `POST /dms/query` | `EngineBridge.ask()` -> same `POST /dms/query` |
| Default URL | `:8010` scripts / `:8011` Crew config | `CREW_ENGINE_URL` default `http://127.0.0.1:8011` (`config.py:20-21`) |

Crew models resolve via OpenVault/provider chain locally; consequential DMS answers go through the engine HTTP envelope.

## Verify commands

```powershell
curl.exe -s http://127.0.0.1:8010/health
curl.exe -s -o NUL -w "%{http_code}" --connect-timeout 3 http://127.0.0.1:8011/health
pytest tests/test_execution/test_f20b_quality_loop.py tests/dms/test_run_plan.py::test_engine_agent_loop_http -q
```
