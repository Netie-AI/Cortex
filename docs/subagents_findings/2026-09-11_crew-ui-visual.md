# Crew UI visual pass (landed)

keywords: [crew-ui, charcoal, composer-dock, 2x2-tabs, :8020, constructor_skin]
main_idea: Live Crew :8020 now uses Constructor charcoal surfaces, quiet rail tools, docked composer, readable bubbles, and 2x2 inspector tabs. First-paint unread strings and JS class names unchanged.

cite: docs/subagents_findings/2026-09-11_crew-ui-design-audit.md
cite: workflow: 2026-09-11_crew-ui-visual
cite: CortexOS/constructor_skin/index.html

## What changed

- Chrome is a DISTILL of Constructor (header More, left spaces, chat-form, node-page-tabs). Not invented charcoal chrome.
- `crew.css?v=35` -- Constructor tokens `#070707` / `#0d0d0d` / `rgba(255,255,255,0.1)`
- Tools live under header **More**. Composer is Constructor textarea + Send.

## Verify

- `tests/test_crew` -- 432 passed, 1 skipped (~48s). Log `.tmp/crew_ui_visual_pack.txt`
- `test_ui_index_is_served` -- 1 passed. Log `.tmp/crew_ui_tokens.txt`

Live `:8020` FileResponse; hard-refresh for `?v=35`. Do not kill the sidecar.

## Skipped

- Replacing `[` / `]` collapse glyphs (tests pin Hide rail / Hide inspector titles)
- Rewriting detect prose out of the role row (string is pinned)
- DMS pytest pack (CSS-only Crew chrome)
