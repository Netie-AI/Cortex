---
keywords: claude-limit-reset, haiku-ping, routine-scheduler, uacc, unattended-act, night-watch, 0531, mandate, f38, pointer-f32, crew-f9
main_idea: Mode B F38 is a PRD amendment. Daily Hi ping and tonight type-a are two unattended grants. Scheduler exists but does not auto-tick. Engine and Crew were DOWN this probe. Pointer is HUD only.
date: 2026-09-11
kind: prd_intake
product: Cortex
---

# PRD intake - Claude limit-reset ping (Mode B)

PREFLIGHT: PARTIAL (coordinator). Reuse: NIGHT_WAKE.md, routine_scheduler, Crew policy.py, Pointer mandate.js, Cortex F24, Pointer F24-F27 / F29 R5, F32/F33 GRANT.

## Nearness (no percent)

Artifacts checked this run:

1. `D:\Netie\Internal\Agents\RUNTIME.md` (generated 2026-09-11 01:30): engine DOWN, Crew sidecar :8023 DOWN, converse :8020 unread/hung, Pointer DOWN, OpenVault up, `claude.exe` on PATH.
2. Live HTTP this intake (~01:45 +08): `:8010`/`:8011` DOWN, `:8020`/`:8023` DOWN, `:5000/api/healthz` 200, `:8040` DOWN. `:8030/health` 404 (not used as proof the skill server is healthy).
3. `CortexOS/execution/routine_scheduler.py` `start()` -- poll loop exists. Only caller: `tests/dms/test_routine_scheduler.py`. Engine lifespan is `database_lifespan_factory` (DB only). Production ticks = `POST /api/routines/tick`.
4. `CortexOS/execution/scheduled_work.py` `OPERATOR_KINDS` = github / pr_create / review / build / email. Not UACC. Not Claude.
5. `CortexOS/api/routine_routes.py` create/draft/tick/fire/pause live on disk. AirGPT F84 already surfaces this.
6. `CortexOS/crew/policy.py` -- `CORTEX_COMPUTER_CONTROL=1` + arm + per-call Approve on mutating tools.
7. `CortexOS/crew/skill_packs/computer-use.md` -- attach already-open windows; confirm mutating; R-0015 do not launch.
8. `D:\Cortex-crew\scripts\night_watch.ps1` -- starts Crew `:8020`, strips `CORTEX_COMPUTER_CONTROL`, will not start engine (ANS checkout owns :8010).
9. `D:\Netie\Internal\Agents\estate-watchdog.ps1` -- reports engine DOWN (ANS owns it); claims night_watch launches `:8023` (the script starts `:8020`).
10. Pointer `electron/netie/mandate.js` -- in-memory; navigate/open not coverable; payment NEVER_COVERED.
11. Live gh: Pointer open `#4` `#7` `#66` `#29`. Cortex GRANT `#202`-`#205` OPEN QUEUED. No open routines epic.

Buyer cannot today leave the desk at 01:37 and have Cortex type into Claude at 05:31. The scheduler module is on disk. The actor (Crew UACC) is on disk. Both processes were down. Unattended type is out of the Cortex PRD.

No Pointer landing in-repo (Marketing). Crew `:8023` is the operator window and was down.

## Analog

- TAS lane 1 Crew live `D:\Cortex\CortexOS\crew`. Skip Gas Town / LangGraph.
- TAS lane 5 Pointer live. Analog `D:\Cortex\Windows-MCP` ALREADY. UACC is the only OS mouse. Do not rewrite Playwright. Do not load Windows-MCP beside UACC.
- BAN n8n / grok-bot / leaked Claude Code.

## Ownership

Cortex PRD-001 F38 owns the split. Pointer PRD-001 F32 Serves. Crew PRD-002 F9 ack-not-factory. AirGPT F84 already owns the routines UI; do not put a Claude ping there.

Attended leftover (founder at desk, Approve, Claude already open, engine+Crew up): F24 HTTP tick + GRANT-03 named open window + computer-use.md. Not seated this intake.

Unattended clocked type (daily Hi, tonight `a`, launch Claude, skip Approve, always-on computer control, watchdog starts engine): PRD amendment.

## Live path vs amendment

| Ask | Live path | Amendment |
|---|---|---|
| Create a routine and POST `/api/routines/tick` while engine is up | F24 `routine_scheduler` + routes | start() in lifespan is leftover F24, no open epic |
| gh / ship-gate / daily email on a schedule | `scheduled_work.py` | Slack/Linear/cloud-when-laptop-off still F24 NEEDS-YOU |
| Type into an already-open app with per-call Approve | Crew UACC + computer-use.md | -- |
| Skip Approve / type while asleep | none | yes -- section 3 Unattended Act |
| Launch Claude app or CLI | none (R-0015) | yes |
| Keep `CORTEX_COMPUTER_CONTROL=1` overnight via watchdog | night_watch strips it | yes -- section 3 silent always-on |
| Watchdog starts Cortex engine | refused by script | yes -- reverses ANS-owns-engine |
| Pointer clocked SendInput | P-09 parked; no new mouse | refuse |

## NEEDS-YOU F38

Type exactly one token. Daily Hi and tonight `a` stay two grants even under `narrow-ping`.

1. `gated` -- attended prove only. Founder starts engine + Crew `:8023`, arms UACC, Approve each mutating call. Claude already open. Scheduler prove = draft/create + POST `/tick`. No 05:31 unattended. No launch.
2. `narrow-ping` -- amend section 3 for named attach-only pings you list in the same reply: daily `Hi` and/or tonight `a`. Skip Approve only for those exact strings. You arm computer control overnight. Watchdog may start engine `:8011`. Still no buy/send/mail. Still no Pointer mouse. Still no launch.
3. `launch-ping` -- `narrow-ping` plus auto-launch Claude app or `claude.exe` (amends R-0015 / F12).
4. `refuse` -- keep section 3 + Pointer F24-F27 / F29 R5. Scheduler stays gh/mail. UACC stays Approve.

Recommended: `gated` if the goal was prove-now while awake. Do not pick `launch-ping`. If the goal was the 05:31 alarm, pick `narrow-ping` and name A and/or B.

Pointer F27 `1`/`2`/`3`/`queue` is still unanswered. This intake is not that pick.
