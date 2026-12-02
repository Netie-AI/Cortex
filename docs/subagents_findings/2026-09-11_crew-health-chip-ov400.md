---
keywords: [crew, :8020, engineChip, unread, skill_index, Teach, OpenVault, 400, SEA_LION, sealed]
main_idea: Pytest green is not live Crew. Chip unread while GET /crew/health is ok was the 16-GET socket queue aborting health. Sea Lion missing base_url 400 now disables that hop and retries once. Sealed vault is 403, not a mystery 400. Chat still needs unseal.
date: 2026-09-11
---

# Crew skill brain vs pytest -- 2026-09-11

PREFLIGHT: HIT crew-freeroute-cursor-gap, crew-skill-ingest-search, crew-engine-voice-unread, whole-app-suite.

## Why "check everything" still looked broken

Whole-app suite was tests + peers. Cortex pack 444 passed. Live Crew `:8020` was DOWN. OpenVault `:5000` was up and **sealed**. Engine `:8011` was DOWN. Pytest does not bind Crew.

Cortex skill/brain for `/skillname`, Teach, `skill_index` is Crew `http://127.0.0.1:8020/`. Not Cortex.exe.

## Fixes this tick

- UI: fetch `/crew/health` first, `healthP.then(renderEngine)`, then the rest of boot. Chip must not stay unread because desk/github occupied the 6 sockets.
- Engine probe: `/api/engine/activity` 401/403 counts as alive (engine up, no viewer key). 404 stays Constructor.
- Chat: 403 sealed names unseal URL. 400 with `missing base_url` calls `disable_unusable_custom_keys` and retries once.
- `start_crew.ps1` uses `D:\Cortex\.venv\Scripts\python.exe`, not PATH 3.14.

## Still operator

Unseal OpenVault at `:5000`. Groq HTTP 400 is still OV `non_retryable` (kills the hop walk). Do not start a second OpenVault. Do not kill `:8040`.
