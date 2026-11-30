---
keywords: [prd-agent, F45, orchestration, skills, impeccable, analog, license, load_skill, OV-400, grok-plan, queue, dispatch]
main_idea: Mode B F45. License KEEP. Scale/copy-every-analog REFUSE. First Grok ticket is links-only Teach for impeccable, not a new orchestrator. Live hop leftover is OpenVault 400.
date: 2026-09-13
kind: prd_intake
product: Cortex
---

# PRD intake - Crew orchestrate / analog / skills (Mode A slice + Mode B F45)

PREFLIGHT: PARTIAL
reuse:
- `docs/subagents_findings/2026-09-13_crew-ui-openworker.md` (UI DISTILL 450 passed / 1 skipped)
- `docs/subagents_findings/2026-08-28_crew-skill-ingest-search.md` (impeccable ingest died OV 400, not missing tools)
- `docs/subagents_findings/2026-09-11_prd-smart-brain-baseurl.md` (Scale REFUSE, F44)
- `D:\Netie\TAS\README.md` analog map (lane 1 SHIPPED skip Mayor/LangGraph; 8 AGPL SKIP; 14 MyBot SKIP; 16 Claude Code BAN)
- `CortexOS/crew/skill_index.py` `ROSTER_MAX_CHARS=2400`; `detect.playbooks` inlines matching packs; `load_skill` on demand
- `CortexOS/crew/skill_packs/analog-surface.md` names MengTo / impeccable / Frontend-Design as ingest-before-draw
spawn: skip (PRD Agent. Do not spawn solvers. Do not kill `:8020` / `:8010` / `:8090`.)

cite: distill: skill_distill/captures/2026-07-25_claude-code_all-lanes.md (lazy tools, compact)
cite: distill: skill_distill/DISTILL.md

## Nearness (no percent)

Checked artifacts, not a score:

| Ask | On disk today |
|---|---|
| Crew chrome | Original `crew.css`. OpenWorker MIT + Rakazo Apache DISTILL. `GET /stolen.css` 410. Pack 450/1 skip. Hard-refresh `crew.css?v=43`. |
| Skills lazy-load | Roster cap 2400 chars. Detect inlines up to 4 playbooks, 1600 chars each, 4800 total. `load_skill` for truncated/missing. |
| Skill ingest | `ingest_named_skill` + `_ingest_fallback` when the model hop dies. Pytest pins `pbakaus/impeccable`. |
| Impeccable Teach | **No `impeccable.md` under `D:\Cortex`.** analog.py writes `No impeccable skill on disk.` with no install URL. |
| Collision | `dispatch.plan` waves. `DurableQueue` now wired in `runtime.py` (the 2026-08-28 "unwired" leftover is stale). `shell.py` still unwired. |
| Context | `compact_conversation` + auto-compact. `context_budget_tokens=60000`. |
| Brain / register URLs | KEEP F13 / OpenVault F37. Crew is EngineBridge client. Scale REFUSE F44. |
| Live hop | OpenVault FreeRoute 400 leftover (Sea Lion / non-retryable). Pytest is not live Crew. |

Lane 1 Crew is SHIPPED as a converse sidecar. The founder dump is not a missing analog product.

## KEEP / REFUSE / PARK

| Class | Item |
|---|---|
| KEEP | DISTILL OpenWorker MIT / Rakazo Apache / DeepAgents MIT into original `CortexOS/crew` files. License files stay. Apache-2.0 impeccable is a **link**, not a vendor tree. |
| KEEP | F13 `agent_task` quality loop. F44 brain KEEP. OpenVault F37 register/`base_url`. |
| KEEP | Lazy skills: roster then inline then `load_skill`. Ticket Runner seats existing writers. One issue per human chat. |
| KEEP | One Cortex pytest pack at a time. Private `DMS_WAREHOUSE_DB` if constructor/DMS warehouse tests run. Do not kill live PIDs. |
| REFUSE | Delete LICENSE / relicense analog trees. Guaca AGPL paste. MyBot reconstruction. Leaked Claude Code (`D:\myclaude-code`). Vendor Tauri/Electron/React analog apps into CortexOS. `CortexOS` import `packs.*`. Weaken manifest refusals. `git add -A`. |
| REFUSE | Build every analog. Cloud swarm. Second `dag_runner`. LangGraph / Mayor / beads SoT. New smart-brain engine. Scale of register URLs as a Cortex epic. |
| PARK | Palantir P1. Analog leftover DNS-rebinding. Shell executor. Cursor Thought UI (F40). GRANT `#202`-`#205` stay QUEUED. P19 persistent agent-teams runtime. Gas Town COPY until a LICENSE is on that clone. |

## Epics ordered by irreversibility

WIP: at most two in flight; at least one human-inspectable. Seat **only epic 3** until it merges. Do not open epic 4 in the same chat.

| # | Layer | Repo | Contract | Depends on | Verdict |
|---|---|---|---|---|---|
| 1 | Foundation / DR | analog clones stay frozen | none | constitution | **REFUSE as epic.** License KEEP is a decision, not a build. If founder still wants copy-all, that is a DR, not a ticket. |
| 2 | Boundary / ops | OpenVault FreeRoute hop | none | OpenVault F37 | **Not a Cortex epic.** Live 400 leftover. Ingest fallback already runs without the LLM. Operator unseal / disable unusable custom keys. Do not start a second vault. Do not kill `:5000`. |
| 3 | Boundary / skill store | `Netie-AI/Cortex` `CortexOS/crew/ingest.py` + `analog.py` | none | epic 1 KEEP | **KEEP. First Grok ticket.** `save_skill` body = short playbook + install links. No GitHub dump. analog missing-skill note must name Apache-2.0 + URL. |
| 4 | Capability / timing | same crew files | none | epic 3 | **KEEP leftover after 3.** analog-surface already says ingest-before-draw. Do not grow `ROSTER_MAX_CHARS` or playbook caps (least tokens). |
| 5 | Capability / collision | `dispatch.py` + `queue.py` (wired) | none | epic 3 | **PARK new work.** Waves + leases exist. Do not COPY Gas Town. Skip Mayor/LangGraph. Collision law stays: one space one run; Ticket Runner seats writers; no cloud swarm. |
| 6 | Surface | `crew/ui` | none | epic 1 | **ALREADY.** OpenWorker/Rakazo DISTILL 450 passed. REFUSE more Guaca CSS. |
| 7 | Demo / scale | FLEET | none | F44 | **REFUSE.** Build-every-analog and subagent-scale stay F44/F5. |

An epic may not mix a wire change with consumer adoption. None of the KEEP rows touch `canonical_manifest_bytes` or `contract/*.json`.

## First Grok ticket (one)

**Title:** Crew Teach: impeccable is Apache-2.0 install links, not a repo dump.

Landed in this chat: `analog.py` missing-skill note names install URLs; `ingest._playbook` is a short file + Source + license, not 80 README lines.

**Prompt for Grok (copy as the only issue):**

```text
Write-target D:\Cortex\CortexOS\crew. Do not kill :8020 :8010 :8090. Do not delete LICENSE files. Do not vendor analog apps. CortexOS must not import packs.*. No git add -A.

Gap: analog-surface names impeccable; no impeccable.md on disk. ingest._playbook still copies 80 README lines. analog.py missing-skill note has no install URL. Live Crew hop leftover is OpenVault 400; pytest ingest_fallback already saves without the LLM.

Do:
1. analog.py: when impeccable.md is absent, ANALOG.md / skill_note must include
   https://github.com/pbakaus/impeccable (Apache-2.0) and say do not dump the repo.
   Optional same-shape lines for MengTo / Frontend-Design as URLs only.
2. ingest._playbook: short original playbook + Source URL + license name. Cap body.
   Refuse storing a cloned GitHub tree. Links-only is enough while FreeRoute is dark.
3. Pin tests/test_crew/test_analog.py (missing skill -> URL present) and
   tests/test_crew/test_ingest.py (body has github URL, not a multi-file dump).

Do not: restart live Crew, fetch Meshy, open paid accounts, spawn cloud agents,
run two DMS skip-CP packs, touch dms_demo.duckdb, weaken manifest refusals.
```

**Human-visible:** Teach file under a pytest tmp (or local `data/crew/skills` after a live hop). ANALOG.md names the GitHub URL. Live `:8020` may stay stale until the operator reloads; pytest is the gate.

**Install links only (do not vendor):**

- impeccable: `https://github.com/pbakaus/impeccable` (Apache-2.0)
- analog-surface already names MengTo / Frontend-Design -- search+link, never paste their trees

## Verify (Grok, after the ticket)

One Cortex pack. Not two DMS skip-CP packs. Private warehouse if any DMS/constructor nodeid needs DuckDB. Do not kill live PIDs.

```powershell
cd D:\Cortex
$env:PYTHONPATH = "D:\Cortex"
python -m pytest tests/test_crew/test_ingest.py tests/test_crew/test_analog.py tests/test_crew/test_detect.py tests/test_crew/test_harness.py -q --tb=line
```

If that is green and RAM allows, **one** crew pack to a **private** log (do not share `D:\DMS\.tmp\pytest_skip_cp.txt`):

```powershell
python -m pytest tests/test_crew tests/dms/test_constructor_skin_seeds.py -q --tb=line
```

Constructor/DMS warehouse tests: set `DMS_WAREHOUSE_DB` to a private file first. Never two skip-CP packs in parallel.

## What would change the recommendation

1. Founder signs a DR to paste Guaca AGPL or strip LICENSE files -- still refuse; constitution beats the dump.
2. `impeccable.md` already on Teach with the Apache URL -- epic 3 becomes a no-op; next leftover is analog-surface ingest-before-draw only.
3. Live FreeRoute hop is green (no 400) -- then a **second** human chat may run ingest on `:8020`; still one issue, still no repo dump.
4. Founder frees GRANT `#202`-`#205` or names a second WIP epic -- still do not seat scale/copy-all.
5. Gas Town clone gains a LICENSE on disk -- still DISTILL into existing `queue.py`, never COPY, never Mayor/beads.

## NEEDS-YOU

None to start Grok ticket 1.

Still unanswered elsewhere (this dump is not those picks): F38 `gated` / `narrow-ping` / `launch-ping` / `refuse`. F12 Crew-clause (third orchestrator) stays refused; this F45 is skills/prompt budget on the live sidecar, not a new engine.

## epic-agent / ticket-runner

epic-agent: no (PRD Agent does not file). ticket-runner: no. READY ids: none. GRANT `#202`-`#205` stay QUEUED.

Serves: Cortex F45, Crew PRD-002 F16, OpenVault F37 leftover hop.
