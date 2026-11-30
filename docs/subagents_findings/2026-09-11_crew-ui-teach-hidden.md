# Crew Teach hidden + chat still 400

keywords: [crew-ui, teach, hidden, duplicate-id, pane__head, setOpen, ov-400, Nimg2, RAM]
main_idea: Teach/live/engine vanished because pane-head children were CSS-hidden and those ids also lived under Settings, so getElementById bound the buried copy. Overlays now use HTML hidden + setOpen. Live ping still OpenVault HTTP 400 (Google Nimg2). Do not restart at 0.5 GB free.

cite: docs/subagents_findings/2026-09-11_crew-ui-chatgpt.md
cite: docs/subagents_findings/2026-09-11_crew-health-chip-ov400.md
cite: docs/subagents_findings/2026-09-11_crew-uacc-any-model.md

## What broke the UI

1. `.pane__head > :not(h1):not(#toggleInsp) { display: none }` (also inlined in index.html) hid Teach, conn, engineChip.
2. Duplicate `id="openTeach"` / `id="conn"` / `id="engineChip"` in Settings. `$("openTeach")` bound the Settings row, not the header button.
3. Teach/Voice/Host/Plugins/Settings had no `hidden` attribute, so a CSS miss stacked those dialogs in document flow and stole clicks.

## What landed

- Unique header ids: live chip, engine chip, Teach, Cancel, Details.
- Overlays `hidden` until `setOpen(id, true)`.
- Tests pin one of each id, `id="teach" hidden`, `function setOpen`, and no `.pane__head > :not(h1)` in CSS.
- Hard-refresh `crew.css?v=42`.

## Live verify (this tick)

- Teach click opens Draft skill. Escape closes it. Send posts `ping`.
- Reply: `OpenVault HTTP 400` Google AI Studio Nimg2. Same class as Sea Lion 400. Disk OV `400 -> continue_chain` is not in the live PID.
- RAM 0.51 GB of 13.67 GB. UACC `uv --from uacc` still pulling torch. Do not restart Crew/OV. Do not spawn suite.

## Next when RAM >= 2 GB

1. Restart OpenVault (one process, R-0015) so 400 continues the chain.
2. Restart Crew via `scripts\start_crew.ps1` so Sea Lion missing `base_url` retries once.
3. Do not start a second :5000 or :8020.
