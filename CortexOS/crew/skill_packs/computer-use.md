Computer-use: search a skill, then drive this laptop. Not a second mouse.

When: type, capture, click, scroll, Excel/Word/PDF files, already-open apps, "use the xlsx/docx skill", Cowork-like laptop work, Claude desktop Chat ping.

Search first (this turn):
1. load_skill the named pack if it is already in Teach or skill_packs.
2. Else skill-ingest: web_search / github_search `anthropics/skills` + the name. Fetch SKILL.md frontmatter only.
3. kb_search the same name. Do not paste leaked Fable / CL4R1T4S bodies.

Route the hit (one driver):
- .xlsx .csv .docx .pptx .pdf as the deliverable -> file/API (open the file). Do not copy anthropics `docx`/`pdf`/`pptx`/`xlsx` skill bodies (proprietary). Do not click Excel/Word UI as v1.
- Local web app / Chrome DOM -> Playwright. Matches public `webapp-testing`.
- OS window already open (OneNote, Explorer, EasyEDA, Claude, desktop) -> UACC: `list_windows` (do not paste that JSON into a second model hop), screenshot JPEG `save_path`, then `execute_actions` (`click` x/y, `wait`, clipboard write, ctrl+v). Do not call standalone `click` / `type_text` / `hotkey` / `smart_click` (crash). If the window `left < 0`, move it onto the primary display first. Lock wallpaper: one click + wait; never type a PIN. Confirm mutating. Master `CORTEX_COMPUTER_CONTROL` plus arm. R-0015: do not launch apps. If RAM is above 90 percent: JPEG region + save_path only, never a full PNG.
- Claude Chat Hi / a / Thanks -> also load skill claude-desktop-ping. One verb line per step.
- Named Apache-2 example from github.com/anthropics/skills (frontend-design, mcp-builder, skill-creator, ...) -> skill-ingest a short playbook, then the driver above. Do not vendor the repo into Cortex.

Stop and say the reason if: skill is proprietary document pack, computer control is off, window is not open, still locked after one wait, or the grant/confirm was denied.

cite: distill: skill_distill/captures/2026-09-09_cowork_skill-files.md
cite: distill: skill_distill/captures/2026-09-11_cursor_claude-desktop-uacc-ping.md
