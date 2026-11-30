---
keywords: PRD, F47, VPS, grok-bot, FreeBuild, vps_ssh, coolify, Control, night_watch, scale, R-0015
main_idea: Mode B F47. BAN grok-bot host. VPS via OpenVault FreeBuild only. Laptop keeps vault+Crew+UACC. Scale/build-all REFUSE. Two WIP slices after SSH exists.
date: 2026-09-13
kind: prd_intake
product: Cortex
---

# PRD intake - VPS offload, not grok-bot (Mode B F47)

PREFLIGHT: HIT. Reuse `analog-map-plans-hub`, `prd-smart-brain-baseurl` (scale REFUSE), `prd-cortex-app-missing`, `prd-control-apps-layer`, `ov-google-primary-400`, TAS `D:\mybot` SKIP, OpenVault `ship/hosts/vps_ssh.py`.

## Nearness (artifacts, no percent)

Founder seat: laptop RAM too low; want containers/cloud/VPS; grok-bot to host DMS+Cortex+Crew; agents never stopped; Control always update; list what is undone.

Live this tick (2026-09-13):

| Peer | State |
|------|--------|
| RAM free | 1.74 GB of 13.67 GB (restart gate is >= 2 GB) |
| OpenVault `:5000` | LISTEN pid 43940 (stale 2026-09-11 hop policy) |
| Crew `:8020` | LISTEN |
| Constructor `:8010` | LISTEN |
| Engine `:8011` | DOWN |
| Control `:8040` | `/healthz` 200; live PID HTML has no `ops_poll`; `GET /v1/ops` **404** (disk `app.py` has route -- Control reload is Control-writer / founder YOU, R-0015) |
| DMS `:8090` | LISTEN |
| NetieEstate24x7 | schtask **Ready**; last run 2026-09-13 15:15 result 0; next 15:30 |
| `scripts/night_watch.ps1` | present; restarts `:8023` + OV if dead; does not kill hung `:8020` |

Live `GET /api/ship/targets` 200 ids: `spaceship_ftp,cloudflare_pages,coolify,netlify,vps_ssh,aws_guide,local_demo` (no openship_cloud). Constructor image: `D:\Cortex\Dockerfile` + `compose.constructor.yml`. DMS API image: `D:\DMS\apps\api\Dockerfile`.

## Split

| Ask | Route |
|---|---|
| Grok-bot hosts DMS+Cortex+Crew in containers | **REFUSE.** TAS `D:\mybot` SKIP. BAN COPY. Second orchestrator. |
| Host on laptop Docker swarm | **REFUSE.** Makes RAM worse. Cloudflare Containers F23 STOP. |
| Rent VPS + ship Constructor then DMS HTTP | OpenVault FreeBuild `vps_ssh` / Coolify. **MAY** after founder SSH (or Coolify UUID) in vault. |
| Scale / build everything | **REFUSE.** F5 FLEET. AirGPT F77. WIP = two. |
| Agents never stopped | **KEEP** night_watch + NetieEstate24x7. Crew is not a 24/7 daemon. Hung `:8020` is YOU. |
| Control always update | **KEEP** display polls (`/healthz`, desk `/v1/ops` on disk). Do not un-405 `/v1/run`. Writer `netie-controlagent`. |
| Keys / UACC / Crew converse on VPS | **REFUSE.** Vault + laptop tools stay local. No second OpenVault. |

## What a VPS may run vs must stay

**May leave (OpenVault gate, then `vps_ssh` or Coolify):**

1. Constructor container (`Dockerfile`, auth on, `OPENVAULT_BASE_URL` to vault, never bake keys).
2. Later DMS API as HTTP consumer of `cortex-contract` (never imports `CortexOS`).
3. Optional Qdrant only if RAG is needed.

**Must stay on laptop:** sealed OpenVault, Crew `:8020`, UACC, Claude ping, fill-form, Pointer HUD, Control plane-4 board.

**Must not exist:** grok-bot wrap; Control starting Cortex/DMS/OV; Control `POST /v1/run` 200; Rakazo/Activepieces compose as live host.

## Undone catalog (honest)

**Broken now (fix before ship):**

1. Live OV pid still kills hop HTTP 400/404. Disk walks (`hop_rejected`). Restart one `:5000` only when free RAM >= ~2 GB, unseal, no second OV. cite: `2026-09-13_ov-google-primary-400.md`
2. Engine `:8011` DOWN. Crew defaults there. Constructor `:8010` is the live engine window.
3. Crew chat `openvault_non_retryable` until OV + Crew PIDs load current disk.
4. This tick: free RAM 1.74 GB -> **OV/Crew restart DEFERRED**.

**Parked / refuse (do not seat from this intake):**

- Cortex.exe (F3/F34)
- GRANT `#202`-`#205` queued
- Palantir P1
- dms#155 CONFLICTING
- Control retrieve-task / MCP store / `/v1/run` un-405 (F12)
- Cloudflare Containers / auto-host-all
- Classify on published contract (F25)
- Dual-write seated Pointer/C7

**Control NEEDS-YOU (already listed):** bind live `:8020` to `python -m CortexOS.crew`; lift estate gate HOLD; answer F36/F45; point **work.netie.ai** at this box.

**Ship leftover (OpenVault writer):** `/ship` browser HTML; use existing hosts; do not wrap `openship_client.py`.

## WIP = two slices after VPS exists

**Slice 1 -- RAM offload.** Founder rents box + hostname. SSH (or Coolify) into OpenVault. First artifact: Constructor via `vps_ssh` (blue/green + Caddy; success only after public health). Proof: browser public URL login, not pytest.

**Slice 2 -- Keep-alive honesty.** Confirm NetieEstate24x7 Ready + night_watch. Paint peers on Control. Do not un-405 `/v1/run`. Do not teach Control to docker-compose the estate.

## This session actions

1. Wrote this finding + INDEX row.
2. Verified Estate24x7 Ready (last result 0), night_watch present, Control `/healthz` 200, `POST /v1/run` **405**.
3. Live `GET /api/ship/targets` includes `vps_ssh` + `coolify`; no vendor openship_cloud card.
4. OV+Crew restart **blocked** (RAM fell to 0.55 GB this tick; gate is >= 2 GB). No second OV. No kill.
5. VPS Constructor ship **blocked** (no founder SSH/Coolify credentials in vault this tick). Ready host ids exist on disk + live targets.
6. Control live `/v1/ops` 404 = stale Control PID vs disk route. Reload is Control-writer / founder YOU (R-0015). Do not spawn from Control.

## epic-agent / ticket-runner

epic-agent: no until SSH exists. ticket-runner: no READY id from this dump. GRANT stay QUEUED.

## NEEDS-YOU

1. Free RAM to >= 2 GB (or close heavy apps), then allow one OV restart + unseal + one Crew send proof.
2. Provide VPS host + SSH key (or Coolify URL/token/app UUID) into OpenVault FreeBuild. Founder money.

cite: `D:\Netie\TAS\README.md` (mybot SKIP)
cite: `D:\Cortex\PRODUCT_ROLES.md`
cite: `D:\OpenVault\OpenMW\openmw\openvault\ship\hosts\vps_ssh.py`
cite: `docs/subagents_findings/2026-09-11_prd-smart-brain-baseurl.md`
cite: `docs/subagents_findings/2026-09-13_ov-google-primary-400.md`
cite: `D:\NetieControl\STATUS.md`
