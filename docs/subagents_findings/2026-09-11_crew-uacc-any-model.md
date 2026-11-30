---
keywords: uacc, uv-torch, handshake, execute_actions, openvault, any-model, f40, f24
main_idea: Cortex brain is already model-agnostic (OpenVault tools + skill packs). Live Crew cannot computer-use because uv --from uacc downloads torch and handshake dies. Point UACC at installed uacc-mcp.exe. Not a trained JEPA.
date: 2026-09-11
kind: maintain
product: Cortex
---

# Crew UACC handshake vs any-model computer-use

PREFLIGHT: HIT F40 computer-use playbook + `2026-09-09_uacc-skill-eval`. This is sidecar spawn, not a new mouse.

## Ask

Train Cortex internal brain so any AI model can press Claude / drive a virtual computer. Scale and test.

## What is already true

1. `llm.py` + OpenVault FreeRoute. Same tool list for grok / Claude / auto. `tools` + `tool_choice=auto`. OpenVault `ChatBody` keeps tools (was a silent drop).
2. Manager charter names computer-use + claude-desktop-ping + execute_actions. Detect inlines those packs for any model.
3. MCP tools are attached in `_toolspecs` with no model branch.
4. No trained JEPA / world-model. Parking still says that.

## Live hole (17:18 +08)

`:8020/crew/health` computer_control true. UACC armed, `running` false, tools []. Status:

`failed: handshake: [Downloaded numpy | Downloaded torch | Installed 82 packages in 30.98s]`

Cause: `data/crew/mcp_servers.json` used `uv tool run --from uacc --with mcp<2`. That install exceeds the 45s handshake. Cursor already has `Python312\\Scripts\\uacc-mcp.exe`.

windows-mcp idle-armed with a full tool list. Keep frozen. Do not drive it beside UACC.

RAM 0.41 GB. Did not spawn suite-subagents. Did not re-arm live UACC (would pull torch again). Did not kill :8020.

## Patch

`mcp_client.uacc_command()` prefers UACC_MCP, then installed uacc-mcp.exe, then PATH, then uv fallback. `load_specs` rewrites a uv-from-uacc catalog onto disk. `arm()` reloads command from disk.

## Verify

```
D:\Cortex\.venv\Scripts\python.exe -m pytest tests/test_crew/test_engine_mcp.py tests/test_crew/test_computer_use_eval.py tests/test_crew/test_openvault.py -q --tb=short -p no:cacheprovider
```

Live UACC tools stay empty until Crew rebinds onto this code (YOU step 8). Do not POST `/crew/mcp/uacc/arm` on the old process.

cite: distill: skill_distill/captures/2026-09-11_cursor_claude-desktop-uacc-ping.md
