---
keywords: fill-form, agent_task, computer-use, uacc, pointer, playwright, deepseek-harness, api-memory, enquire, cortexos-crew
main_idea: Cortex owns the fill-form skill. Writer may add skill_packs/fill-form.md in CortexOS/crew. Loop is live agent_task. BAN DeepSeek Harness as a second orchestrator. DISTILL plugin-loop. Space ChatPanel consumer waits Space#3. Pointer-on-rail still discloses leave-machine.
date: 2026-09-07
kind: prd_intake
product: Cortex
---

# PRD intake - fill-form skill (Mode B)

PREFLIGHT: HIT from Space `2026-09-07_cortex-fill-skill-prd.md`. Cortex F21-F28 already ack Space fill/memory. Last was F28.

Write-target: `D:\Cortex\CortexOS\crew`. Do not grow `D:\Cortex-crew`. Cortex INDEX is SoT for this finding.

## Verify

- `/api/memory` upsert/query/assemble/stats live (`memory_routes.py`).
- Space `CortexClient` still has no `/api/memory`.
- Crew computer-use + Pointer `reviewPlan` exist. No fill-form skill in `skill_packs`.
- `agent_task.py` is the live quality-terminated tool loop (F13). Not a second orchestrator.
- `computer_control.py`: UACC catalogued; execute sidecar_required; `CORTEX_COMPUTER_CONTROL_EXECUTE` for headless/cloud workers.
- Open Cortex epics this intake: #11, #17, #34. No Crew/fill epic open. Ticket-later for EPIC Agent.

## CALL

Cortex PRD **owns** the fill-skill slice (F29), not ack-only.

WHEN a person says only "Fill in the form for me" THE SYSTEM SHALL pick one computer-use driver, query `/api/memory`, fill related fields only, enquire on unknown, upsert after a human answer, and abstain when memory is empty.

Driver order (do not dual-drive): Playwright if the form is Chrome DOM; UACC if it is an OS window (including Space Fill rail); Pointer HUD + `reviewPlan` for confirm/evidence; remote computer-use only when the laptop cannot see the screen. Cursor cloud sandbox is not the fill product.

DeepSeek Harness: **BAN** product. **DISTILL** plugin-loop/enquire into `agent_task` + fill-form skill. **PARK** any analog checkout.

Space widget API still Depends on Space#3. Pointer-on-rail skips that API and still needs disclose.

Serves: Space PRD-001 rows 39-43.
