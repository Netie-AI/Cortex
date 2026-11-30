---
keywords: [claude-code, workflow, suite-subagents, W-0007, test-and-build, RAM, synergy, F-0026]
main_idea: Do not invent a fourth orchestrator. Claude test+build is a thin adapter over the Cursor suite packs + existing prd/ticket/verify agents. RAM 0.39 GB skipped pytest this tick.
date: 2026-09-13
---

# Claude test+build synergy (proposal, not shipped)

PREFLIGHT: PARTIAL. HIT suite-subagents, whole-app-suite, host-full-rerun, orchestrate-subagents, BUILD_AND_VERIFY, F-0026.

## Build this tick (support only)

RAM 0.39 / 13.67 GB. Full skip-CP and crew pack SKIP (same class as host-full-rerun at 0.55 GB).

| Peer | Result |
|------|--------|
| OV :5000 healthz | 200 unsealed |
| Cortex :8010 /health | 200 pack=dms |
| Cortex :8011 | DOWN (expected) |
| DMS :8090 /health | TIMEOUT |
| Crew :8020 | 200 |
| Control :8040 /healthz | 200; /health 404 is not down |

Last pytest on disk: Cortex pack 444 passed (47s, `D:\Cortex\.tmp\crew_constructor_suite.txt`). DMS skip-CP 831 passed (2026-09-11). Host live 32/32 (2026-09-13).

Do not kill :8010/:8020. Do not start Docker. Do not spawn pytest until FreeGB >= 2.

## Gap

KB has W-0001..W-0006. Cursor has `suite-subagents`. Claude Code has `orchestrate-subagents` + prd/epic/ticket/verify/solver agents. Cortex engine has `build_and_verify` (ticket fan, not pytest). No W-0007 that makes Claude Code run the SAME packs without a third copy of the commands (F-0026).

## Recommendation

One KB workflow W-0007. Thin pointers in `~/.claude/skills/suite-subagents` and keep Cursor skill as the command SoT until W-0007 lands. Do not duplicate pytest argv.
