---
keywords: [netie-kb, 8030, skill_server, exclusive-bind, mcp_client, uacc, R-0016, grok-bot, gastown, dms-61]
main_idea: dms#61 DONE. KB was six skill_server copies on :8030 (Windows reuse); exclusive bind + one process. Crew MCP now catalogues HTTP netie-kb as a registry, not a fourth store. UACC stays the computer MCP. Do not clone grok-bot/Gastown. 100% world coverage is not a claim.
---

# Centre MCP + dms#61 progress (2026-09-06)

PREFLIGHT: HIT
reuse: skill-route (no fourth skill MCP), 2026-09-06_dms-61-progress.md, 2026-09-06_cortex-crew-close-shift.md, R-0016

## dms#61

DONE. Merged 2026-08-24 closing #57 (E11 polarity). FLEET hold was stale. Do not reopen.

## Why R-0016 looked broken

Six python ... skill_server.py --port 8030 processes LISTENed at once. Windows SO_REUSEADDR. GET /healthz timed out. Probe path /health was also wrong; the live path is /healthz.

Fix: ExclusiveHTTPServer in D:\Netie-KB\scripts\skill_server.py. Second start now exits 1. Collapsed to one PID. Live /healthz 200, corpus total 86.

## Crew centre (not a new MCP product)

CortexOS/crew/mcp_client.py still the one client. Added HTTP transport for 
etie-kb at http://127.0.0.1:8030/mcp, kind=registry. Computer MCPs (uacc, windows-mcp, computer-control-mcp) stay gated on CORTEX_COMPUTER_CONTROL. Registry tools kb_search / kb_show / kb_list ALLOW when armed, even if computer control is off. Old mcp_servers.json files merge in 
etie-kb by name. HTTP suspend closes the local session and does not kill :8030.

Verify: pytest tests/test_crew/test_engine_mcp.py tests/test_crew/test_roles_mcp.py tests/test_crew/test_config_policy.py tests/test_crew/test_mcp_idle.py -q -> 24 passed.

## Live this tick

- :8011 engine ok
- :5000 OpenVault listening
- :8030 one skill_server, healthz 200
- :8040 Control /v1/plans 200 display-only
- :8020 crew LISTENING, /crew/health still times out (do not kill, R-0015)
- :8090 DMS not serving

## Out of scope

- 100% coverage / 100% accuracy on all world tasks (F46 / CCA independent in-scope=0)
- Clone grok-bot or Gastown
- Fourth skill MCP
- Dual-write seated dms#155 CCA
- Unseal OpenVault (founder)
- Arm windows-mcp next to UACC (S-0002)

## NEEDS-YOU

Arm 
etie-kb in the Crew Computer-control panel (registry, not desktop). Unseal OpenVault if FreeRoute complete must spend. Do not expect :8020 health until that hang is its own ticket.
