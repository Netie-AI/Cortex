---
keywords: [suite-subagents, cortex-pack, support, sealed, :8011, :8090, :8040, healthz, RAM]
main_idea: Both pytest packs OK (Cortex 444, DMS 831 skip-CP). Support FAIL is peers down + sealed vault, not a test break. Control health is /healthz. RAM 0.3 GB skips gh/scale.
date: 2026-09-11
---

# Whole-app suite -- 2026-09-11

PREFLIGHT: HIT constructor-duckdb-lock, skill-index-200ms-flake, prd-cortex-app-missing, overnight-watchdog-tickets.

| Lane | Result | Detail |
|------|--------|--------|
| cortex-pack | OK | 444 passed, 1 skipped, 47.14s. Log `D:\Cortex\.tmp\crew_constructor_suite.txt`. No health-ping flake. No skill-index flake. |
| support | FAIL | OV `:5000` 200 sealed. Engine `:8011`/`:8010` DOWN. DMS `:8090` DOWN. Crew `:8020`/`:8023` DOWN. Ask SKIP. |
| Control | UP | `/healthz` 200 `netie-control` plane 4. `/health` 404. Do not treat 404 as Control down. |
| ticket-survey | DOWN | 0.3 GB free of 13.7 GB. Skip gh/gate. Next READY NONE. Do not dual-write dms#155 or GRANT 202-205. |
| dms-pack | OK | 831 passed, 1 skipped, 895s. Log `D:\DMS\.tmp\pytest_skip_cp.txt`. Skip-env confirmed. No Postgres EEEE. 19 `maxsplit` warnings still cite stale `E:\DMS\tests\test_extract_lab_bootstrap.py`. |

Do not start Docker. Do not start a second OpenVault. Do not kill clipdrop.py. Do not unseal from this tick. Start order if operator asks later: RAM >= 2 GB free, then engine `:8011`, then Crew, then DMS. OV `--cortex-url` still points at dead `:8010`.
