# OpenForge (chat-to-chip) & OpenIDE (chat-to-code)

## Product split

| Surface | Role |
|---------|------|
| **OpenForge** | Netie [chat-to-chip](https://github.com/Netie-AI/OpenForge): NL spec → simulation-gated ngspice → netlist + schematic |
| **OpenIDE** | Cursor-like code workspace: Monaco, path-jailed FS, terminal, optional `cursor-sdk` backend |
| **Cortex** | Agentic brain: tool loop, Thinking modes (Idle / Assist / Deep), audit |

## OpenIDE path jail

- Workspace root set via `POST /api/workspace/open`
- All `fs_*` tools and APIs resolve paths under root only
- Denied: `env.local`, `..` escapes, secrets

## Agent backends

| Backend | When |
|---------|------|
| `local` | Default Cortex tool loop |
| `cursor_local` | `cursor-sdk` against workspace `cwd` |
| `cursor_cloud` | Cursor cloud agent (CI/PR later) |

Set `AGENT_BACKEND` and `CURSOR_API_KEY` in `env.local`.

## OpenForge pipeline

`POST /api/openforge/design` with `{ "spec": "..." }` → parsed targets → template netlist → **optional ngspice smoke** (real subprocess when `ngspice` is on PATH) → SVG schematic.

`simulation_gated` is **true only if ngspice smoke succeeded**. Presence of the binary alone does not count.

Marketplace `mod-openforge` enables the chip pipeline flag under `data/marketplace/`.

Full Netie-AI/OpenForge AC/transient metrics + device models: still to vendor under `third_party/openforge`.

## Naming: OpenForge vs "The Forge"

"The Forge" on netie.ai (Solutions grid) is the enterprise-facing brand name for
this engine. Keep `OpenForge` as the technical/repo/API name everywhere in code
and docs — do not rename this module. See `docs/netie-product-architecture.md`
§7 for the full ontology/naming ruling.
