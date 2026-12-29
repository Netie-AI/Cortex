# STATUS.md

**Last updated:** 2026-12-12 | **Main:** pointer, not a CI result

`expired_items` listings return the complete result set (full rows equal
gold). MAX_LIMIT is a display/preview cap. A listing above COMPUTE_CEILING
asks back instead of truncating. Warehouse tests can pin CURRENT_DATE.
A truncated page is not a correct listing.

## Crew run-waves

The Manager `run_waves` tool plans with `plan_for_run` (seat ceiling 8) and
executes each wave as a real `asyncio.gather` barrier, then returns one merged
answer. `dispatch.plan()` stays Cap-2 and still does not run anything.
`web_fetch` and `run_tests` are gated: CONFIRM until a standing or session
grant, then ALLOW. Off by default, like MCP/shell.
Echo-abstain tests no longer substring-match the digits 500 (vq_ hex ids). This line is a pointer, not a CI result.

## Crew CI shards

Crew-tests and crew-screens flakes from leftover mail/computers workers, a
paused research job, Chromium's log, a sticky foot treating a click as a
scroll, Care drawing before the suite list, a mail letter page left hidden
until `/mail/state` (WebKit `#page:not([hidden])` on crew-iphone), and a
flow whose unsent words were wiped by an online refresh
(`test_when_the_line_is_cut`), are closed in
`tests/test_crew_leftover_workers.py`. This line is a pointer, not a CI result.

## Crew UI

Crew at `/` is one chat column below 720px (Menu / Spaces / Work drawers).
Controls use `--crew-*` sizes in `tokens.css`. Errors show a sentence and
Retry. `#agentProgress` is live while a run is working. Playwright
`tests/ui` clicks every control at 390px and 1280px. First visit to `/app`
shows a walkthrough preview (Chat & Helpers -> Jobs & Runs -> Approvals) then an
in-app spotlight tour; replay from How Crew works. This line is a
pointer, not a CI result. Refs #519 #520 #521 #522 #523.

## Serving image

`ghcr.io/netie-ai/cortex` is built on main after the CI test jobs pass.
Tags are `main` and the full commit SHA. The process uid is 1200.
HEALTHCHECK is `GET /health`. This line is a pointer, not a CI result.
Rules and merge flow: `AGENTS.md`. Live list: `TASK.md`. AI-first law: `CLAUDE.md` section 9.
This file records pointers. It does not certify a gate.

## Crew SSO and guest demo

OIDC (Google, Microsoft Entra, Okta) is off until client id, secret and
issuer are set. Guest demo is off unless `CREW_GUEST_DEMO_ENABLED` is the
digit `1`. A guest is a viewer in an isolated company folder; live billing,
vault, people and keys stay 403/409. This line is a pointer, not a CI result.

## Agent registry

`CREW_AGENT_REGISTRY` is off unless the value is the digit `1`. On, Crew serves
`GET /crew/registry/agents`, `/crew/registry/agents/{id}`, and `/crew/registry/graph`.
Flag off, those paths 404 like any unknown Crew path. Records name an OpenVault
role, never a model or provider. This line is a pointer, not a CI result.

## SCALE-08 submit

`CORTEX_SCALE_SUBMIT` is off unless the value is the digit `1`. On, submit
streams a page instead of counting then fetching, `load_semantic_layer` is
cached by sha256 of the file bytes and each load returns a copy, and the
SQLite ledger inits its schema once, uses WAL, and holds the append lock
only around the chain write.
This line is a pointer, not a CI result.

## SQL-path prompt cache layout

Plan, first reading, second reading and reconfirm share one catalog system
block marked `cache_control`. Stage instructions and the user turn sit after
that breakpoint. Sampling SQL is `ORDER BY 1`. Flag-off OpenVault still strips
the marker until OV_PROMPT_CACHE lands. This line is a pointer, not a CI
result. PLAN-SQL-CACHE-LAYOUT-NL67.

## Space catalog

`CORTEX_SPACE_CATALOG` is off by default (`DMS_SPACE_CATALOG` is the same switch).
On, the chooser reads `Manifest.space_catalog` only when `space_catalog_sig`
verifies under the manifest issuer key. A missing, invalid, or non-canonical
signature keeps the demo catalog. A last character that decodes to the same
bytes is still a refusal. No approved measures returns
`space_catalog_handoff=generative` so DMS runs generative SQL. Flag off, the
demo path is unchanged.
This line is a pointer, not a CI result. FDE-CORTEX-SPACE-CATALOG-01.

## Routine cron

`CORTEX_ROUTINES_CRON` is off by default. On, routines accept a cron expression,
an IANA time zone, exponential retry, and a catch-up or skip policy for missed
fires. Interval, daily, and weekly schedules are unchanged while the flag is off.
This line is a pointer, not a CI result. Tracks AirGPT issue 98.

## FreeRoute role

`CORTEX_FREEROUTE_ROLE` is off by default. On, a chat request sends OpenVault
`role` from the task so the vault can walk its role policy. That body omits
`strict`. Flag off, chat body bytes are unchanged.
This line is a pointer, not a CI result.

## FreeRoute header lock

`complete()` copies Retry-After off a per-call opener. It does not replace
`urllib.request.build_opener`. Chat body bytes are unchanged.
This line is a pointer, not a CI result. CORTEX-FREEROUTE-LOCK-01.

## Call deadline

`CORTEX_CALL_DEADLINE` is off by default. On, `X-Deadline-Ms` caps FreeRoute
timeouts on `/v1/insights` and crew FreeRoute calls, a client disconnect closes
the upstream httpx call, and `/health/features` reports per-task counts. The
OpenVault pick task is unchanged.

## Query run persist

`CORTEX_QUERY_RUN_PERSIST` is off by default. On, submit runs and ask answers
are also written to `data/engine/query_run.db` (SQLite WAL). An ask row is
keyed by `audit_id` and taken from the scrubbed answer. Flag off, no database
file is created, nothing is persisted, and an ask does not enter the in-process
ring. Submit runs still land on that ring, as they do on main.
This line is a pointer, not a CI result.

## Founder direction

AI-first, DB-GPT / Genie style. The model writes SQL from ontology, schema, and
verified-example context. Escalation ladder, in order: plan-then-solve,
self-correct, a stronger OpenVault tier, reconfirm. Direct abstain only for an
ungranted table or destructive SQL. Keyword cascades and word rules stay out.

## Open chain (one merge at a time)

Engine `2.5.0` and contract `1.4.0` are separate lines. #329 is the PR that
introduces contract `1.5.0`. Later PRs in this chain rebase onto it.

| Order | PR | Item |
|---|---|---|
| 1 | #329 | C-LOOP-A. Plan then SQL via OpenVault FreeRoute. Owns contract 1.5.0. |
| 2 | #351 | SCHEMA-CONTEXT. Prove pin `279cbd85` ignores DMS `schema_context`. A pin move needs evidence. Never tip-deploy prove. |
| 3 | #321 | VERIFIED-QUERY. Steward-confirmed examples at ask time. |
| 4 | #313 | C7-06. Retires the `route_to_metric` keyword cascade as the serve chooser. |

## Leftovers

| Item | What |
|---|---|
| #375 | Issue. `lock_images.py` hardcodes `--python-version 3.11` (follow-up to #360). |
| #377 | Issue. `check_supply_chain` should fail on unlisted image-only packages (follow-up to #376). |
| #383 | Issue. Drop unimported diskcache 5.6.3. |
| #412 | OpenVault chooses a declared metric (or none) and a second call checks it. The keyword cascade, synonym equality, the `/dms/query` delayed/late regex, and the noun pre-gates (`undefined_subject`, `_shape_refusal`) do not serve. The ontology lists the subjects that exist; a subject that is not among them reconfirms or abstains because the model said so. Disagreement reconfirms, or the AI SQL path when L2 is on. Unarmed fails closed. No eval synonyms. "not delayed" is not `delayed_count` 1031. "Exclude delayed … how many remain" and "how many outbound shipments" reach the port and are not a delayed listing. |
| trust_remote_code | Named ticket. No issue number was on the repo at this rewrite. `trust_remote_code=True` remains in `CortexOS/nlp/local_inference.py` and `scripts/finetune_dms_tone.py`. |
| #378-#382 | Dependabot draft PRs (portalocker, nvidia-cusparse, nvidia-cufft, mpmath, dbos). |

## PRs on main that this file used to call drafts

The PRs merged. The issues were still open at this rewrite. A merged PR is not a closed issue.

| PR | Merged (MYT) | Issue still open |
|---|---|---|
| #376 LOCK-ALIGN-01 (lock-only; this main) | 2026-10-09 10:32 | -- |
| #352 BRAIN-FREEROUTE-01 | 2026-10-09 05:43 | #350 |
| #366 IMAGE-AUTH-01 | 2026-10-09 07:54 | #363 |
| #370 FREEROUTE-LEARN-SOFT-01 | 2026-10-09 08:44 | #369 |
| #360 LITELLM-SKEW-01 | 2026-10-09 09:04 | #354 |
| #362 RUN-AUTH-01 | 2026-10-09 09:21 | #358 |

## Test baseline

On `f04995bb`, CI job lint-type-test pytest reported `2752/10/4`: 2752 passed, 10 skipped, 4 xfailed. Local RLS skips without a DSN.

## Still open (prior record, not re-audited here)

| Area | Issues | Last recorded state |
|---|---|---|
| C7 L2 serve / cascade | #17 #104 #105 #288 | Retirement is #313 in the chain above. #104 part 2 merged `b6bd559`; G-sh was not met (no real shadow traffic). Phase 1b gate cases are hand-written same-shape stand-ins, unit evidence only. #288 stays open. |
| Contract-ask stamp | #289 | Merged; L2 copies only the actual FreeRoute RouteStamp, refuses `L2_ROUTE_STAMP_MISSING`. Draft evidence only. |
| FreeRoute / router / keys | #211 #212 #267 #272 | #211: no live Studio re-prove, armed live path unproven. #212: INCOMPLETE (fixture 40.00% and pinned-26 exact 0.00% are this-run only). #272: merged `27f79ea8`, local not proven; header/SSE copies of `served_local` PENDING. |
| Governed RAG | #33 #34 | RAG-02 PARTIAL (served path still `query_service.rag_answer` file scan). Do not read the 2026-08-25 close claim. |
| GOLD-01 | #13 #18 | Founder TTY, not an agent. |
| Liberty | #222-#225 | Proxy JEPA (cosine / `action_value`) only; no trained world model. |
| RSF | #151 #154 #155 #156 | A different run still has to verify. |
| Crew export / desktop | #197-#200 | HOLD. |

## Standing constraints

- DMS #180 (gen 57.69% / exact 38.46%, WRONG=0 @ `d2f116a6`) is cited cross-system
  only: an offline `bind_plan` slot binder scored by a badge-only judge, not a model
  score. A fixture result is not like-with-like with the pinned 26 and never replaces it.
- `served_*` come from the served RouteStamp only, never inferred from the requested
  model. Masking-off measurements are never compared with masking-on.
- Never claim trained JEPA, MemPalace, Mem0 or Qdrant memory as shipped.
- Control is display-only (F-0030); Crew never POSTs run/goal/route/secrets to it.
- Cortex's own key is never lent to an HTTP caller; armed generate from a non-loopback
  peer without an `ov_` key is 401 (A-0009). HUMAN_STOP blocks live SSH and Cursor
  cloud spawn.
- App approval stays human. Learning never unlocks autonomy; `transfer_funds`,
  `send_message`, `publish`, `approve_app`, `deploy` never self-authorise. The `/fire`
  untrusted-payload wrap is mandatory. Ledger and telemetry hold identifiers, never prose.
- P16 evals harness (`agent_sdk/evals.py`) is a required gate before O6.
- Do not start G3.0 until P23 is promoted out of `PARKING_LOT.md`. G2.6 waits on
  OpenVault P17a.
- External `netie.bat` calls `START_ENGINE.bat`, never uvicorn directly.

## Handoff

North-star `docs/strategy/CORTEX_FINAL_GOAL.md` | G2 loop
`docs/strategy/ENTERPRISE_GEN_CFSM_LOOP_PLAN.md` (P21) | next prompts
`docs/dms/packets/NEXT_LANES.md` | truth map `docs/dms/TRUTH_GROUND_MAP.md` | research
`docs/research/findings/P0_INDEX.md` | context engineering `docs/CONTEXT_ENGINEERING.md`

History of older waves is in git and `CHANGELOG_DMS.md`. `docs/archive/task.md` does not bind.
