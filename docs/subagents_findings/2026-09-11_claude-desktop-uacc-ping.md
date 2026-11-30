---
keywords: claude-ping, uacc, execute_actions, dual-monitor, lock-screen, crew-400, f38, cursor-activity
main_idea: Attended Claude Hi ping works with UACC execute_actions after moving Claude onto the primary display. Crew JSON dumps 400. Pointer stays HUD. Cursor-style step log is parked for PRD.
date: 2026-09-11
kind: distill
product: Cortex
---

# Claude desktop UACC ping (attended prove)

PREFLIGHT: HIT. Reuse F38/F39. This is the method, not a new mouse.

## What worked (09:44 +08)

1. Claude was at `left=-1929` (other monitor). UACC `list_monitors` count=1.
2. Win32 moved it onto primary. Minimized WhatsApp.
3. `execute_actions` click Chat and Cowork, + New, paste Hi, click send arrow.
4. Reply visible. Chat titled Hi. Fable 5.1 Medium. No Thanks button.

## What failed (05:31)

Lock wallpaper on primary. Coordinator treated it as a hard stop. Did not move the off-screen Claude window. Crew `/run` LastTaskResult 0 but Google 400 after `list_windows`.

## Broken UACC tools

`click`, `type_text`, `hotkey` -> `NameError: invalidate_tree_cache`. `smart_click` -> `TypeError: bool is not JSON serializable`. Use `execute_actions`.

## Product split

| Ask | Route |
|---|---|
| Playbook for Crew UACC | F24 computer-use.md + new pack. PRD to confirm live vs F38 |
| Cursor-style Thought/step list in Crew UI | park. Unlock: PRD |
| Same list on Pointer HUD | Pointer#66 ticker expand or refuse. PRD |
| Pointer SendInput Claude ping | refuse |
| Unattended 05:31 | still F38 tokens |

cite: distill: skill_distill/captures/2026-09-11_cursor_claude-desktop-uacc-ping.md
