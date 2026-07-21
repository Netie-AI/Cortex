# AirGPT / Netie product backlog — founder dump 2026-07-18

Structured from Jian Hong's planning notes. Items here are **not scheduled** until
pulled into `ROADMAP.md` phases (same rule as Cortex `PARKING_LOT.md`).
North star: *Palantir AIP + ontology + ServiceNow + Slack + respond.io + personal
dual brain — with a chat-AI-grade DMS.*

---

## B1 — Settings › API Keys (Support Multiple Agents)  【highest UI priority】

- **[Netie AI — From $5]** button → floating **liquid-glass plans modal**, precise
  high-contrast type. Plans: **$5**, **$30**, **Pay-as-you-go** (daily settlement,
  or immediate settlement once usage passes $50). Feature matrix per plan.
- Netie AI upstream keys stay **hidden** — we wrap DeepSeek (and later others) and
  resell below list: e.g. DeepSeek $5 of credit → we sell $4-equivalent + bonus
  N million tokens. Show an index page of our **API chain + toolchain** (can start
  as illustrative/fake index, swap in live metrics later).
- **Provider select** dropdown: Groq, Ollama/OpenLLaMA, OpenRouter, Gemini,
  SEA-LION, DeepSeek, OpenAI, Anthropic, Mistral, Together, Fireworks — all
  pre-formatted behind the scenes. **Other** → user pastes provider name, base
  URL, key format → registered dynamically.
- Settings asks once: enable **pay-on-the-go**? (opt-in, off by default).

## B2 — Scheduled tasks + Cassandra reports

- Connect Google Calendar (global calendar access) + tasks + observed habits +
  file types the user works with (e.g. holds stocks → daily **Cassandra report**
  from our agents). Ask before enabling; free version exists; inside Cassandra
  user can subscribe for more.

## B3 — BugBot = our CI doctor  【highest priority】

- Enabled automatically for OpenIDE, or on call — must work **without** a GitHub
  sign-in/connection dance (unlike Cursor's BugBot).
- Ship **in-app frequent updates** (auto-update release channel).

## B4 — Agents organization

- Agent folders (e.g. **CICD agents** folder) — store/sort agents by job family.
- Agents ship inside AirGPT for customers to use directly.
- Chat page under Agents must be clearly shown; sections **foldable**.

## B5 — EasySearch (auto-RAG)

- Multi-file upload → auto chunking → benchmark ("best marking") to pick the best
  architecture per datatype → choose + host DB (SQLite / NoSQL by type) → scale
  into a RAG → **each RAG is a chat** (press into chat from the RAG).
- Consider LangChain / LangGraph plumbing; agent logo picker.

## B6 — Research mode (deep research → recreate)

- Perplexity/WANDR-class deep research or better.
- ArXiv paper link or GitHub link → **replicate the research / recreate the app**
  fully functional inside Netie Space env (Space can run anything).
- Auto-takeover setup for users who can't: predownload, connect, locate screen
  coordinates, press buttons, recognize icons, run programs, host MCP, draw,
  auto-print with tight margins. Orchestrate everything; depth gated by paid tier.
- Idea organizer: Idea → 3D project deps view, Code, Research
  (research → publish: materials, setup, report, arXiv format).

## B7 — Netie Space bundling

- Interacted/added-to-chat content links back to AirGPT new chat.
- macOS-style **share button**: share to team, auto-reach, auto-copy, auto-download
  on target phones — AirDrop-like via tunnel wifi / QR.
- Preview-key (Space) + AI + "open AirGPT from window button" integration.

## B8 — Copy-paste gatekeeper (subscription AIs without API)

- If user has other AI subscriptions (no API): open site, generate, we help
  copy/paste both directions (e.g. Cursor ↔ Claude), acting as gatekeeper.
- Everything copied is cached in memory for immediate access — fuzzy /
  transformer logic or API pass, gated by our safety + correctness layers.
- Brain decides which tones/skills to open per content type; **verifier** gates
  (esp. code verifier) identify when an app/answer is going wrong.

## B9 — OpenForge

- Distill knowledge from Kimi. PCB design, netlist generation (full Netie
  ngspice pipeline per ROADMAP Phase 2.5).

## B10 — Orchestration + rankings

- Orchestrate agents by job type — mixture-of-experts, pragmatic.
- **AI ranking + GitHub ranking pages** ("Today hottest") — need GitHub ranking
  page built.

## B11 — One-click hosting (own Vercel)

- Recreate Vercel-level flow: user only configures domain (agents can help).
- One-click AWS: EC2 scaling, serverless, DB connection, all deployment kinds.
- If user can't, take over screen and install/configure via MCP + text + code.

## B12 — Local DB / dual-brain data layer (decided direction)

- Client-hosted local database, security layer, **masking before inference**;
  offline ML where possible — Palantir-level AIP/ontology safety posture.
- Engine choice by scale:
  - **SQLite + sqlite-vec** — <500k vectors, in-process, $0 idle, runs with app.
  - **Qdrant (Rust, mmap)** — on-disk vectors on demand, low-RAM servers.
  - **MongoDB Atlas vector** — when already MERN/JSON-shaped.
  - **pgvector** — only when a managed relational tier is justified (~1.3 GB+, RAM-heavy).
- **Scalar quantization** float32→int8: −75% RAM/disk, ~98% accuracy retained.
- **Matryoshka embeddings**: truncate 1536 → 256 dims when models support it.
- <10k vectors: **brute-force KNN** (dot/cosine) beats loading an index graph.
- Memory-mapped raw sequential embedding files (`embeddings.bin` + chunk DB in
  SQLite/RocksDB), OS-level eviction — Google-style scaled memory mapping.
- **Company dual brain**: persistent hidden memory on the client laptop, always
  learning/embedding; business version aggregates team collaboration, labels
  role/position on access assignment → company skills persistent memory.

## B13 — Business track

- Demo to CEO. Don't waste compute. Shared access between employees,
  collaborative working.
- Bundles: Netie AirGPT Personal · Cortex (DAG) · Netie Space eSuite.

---

# Founder dump 2026-07-18 (2) — DMS suite isolation + ontology-powered agent stack

*Context: DMS v3 standalone app shipped same day at `C:\Users\user\Playground\Apps\DMS`
(powered-by-Cortex bundle model, 8B-first engine chain, Excel ingest with row-level
provenance, orchestrator/scheduler/agents dashboard). Items below are the
**unbuilt** remainder of the dump.*

## B14 — DMS as a suite product (v3 → distributable)

- DMS download bundles the Cortex engine (`Apps\DMS\engine\` clone) — installer,
  not just launcher script. Cortex is the engine; DMS is the first suite app.
- Local 8B for real: ship/download a GGUF into `Playground\Models` +
  `llama-cpp-python` wheel so the chain's `local-gguf` link goes green offline.
- Redis: auto-start container when Docker Desktop is up (today: diskcache
  fallback works). Memory graph → grow from lineage store into recall layer.
- Optuna-style long-running optimization jobs surfaced in the orchestrator UI
  (e.g. retrieval-parameter sweeps), not just ingest/verify jobs.
- Sales/CRM skills: absorb router-skill pattern from github.com/sales-skills/sales
  (Claude Agent SDK skill library — router-before-dispatch; not an ontology).

## B15.5 — OpenIDE Cursor-parity deepening (v1 shipped 2026-07-18)

*Shipped v1: `/ide` + `/forge` standalone windows (`ide.html`, `forge.html`), morph
out/back animation from the main app, Cursor-style layout (activity bar, explorer,
tabs, line-numbered editor with Ctrl+S save, agent panel streaming `/api/agents/run`
with write-approval cards, git panel, status bar). Remainder:*

- Monaco editor embed (vendored, offline) replacing the textarea editor.
- Diff view for agent write previews (side-by-side like Cursor).
- Multi-root workspaces, breadcrumbs, cmd-P quick-open (fs/find is wired for it).
- Deep Cursor UI study pass with Playwright driving real Cursor for reference
  screenshots → flat-copy the agents window + editor window interactions.
- BugBot CI doctor surfaced in the IDE activity bar (stub button ships in v1).

## B16 — Plugin → runtime benchmark loop  【founder priority】

- Our moat: replace the need to hire — as simple as Ollama, but with greater
  integration. Plugins: add a GitHub repo → it straight-plugs as a **skill or
  connector** into the Netie runtime.
- Every plugin gets **benchmarked vs normal Netie**: report "+N% on <job family>"
  after real use. Results are sent back to Netie for improvement and adoption
  ranking (feeds the AI/GitHub ranking pages, B10).
- Telemetry is aggregate/opt-in — respects the local-first posture (B12).

## B15 — Cortex ontology layer (Palantir AIP direction, gated by PARKING_LOT P1)

- Research + phased plan now exist: `docs/ontology/PALANTIR_AIP_RESEARCH.md`
  and `docs/ontology/CORTEX_ONTOLOGY_PLAN.md` (phases O0–O8, ~1–2 days each).
- Key finding: four ontology fragments already live in the repo
  (`semantic_layer.yaml`, `SkillCard` registry, `dms_rules_v1.yaml`, audit
  ledger) — unify into `packs/dms/ontology/*.yaml` registries before adding
  anything new. Actions = the only governed write path (F8 packet ≈ Palantir
  action types; reuse, don't duplicate).
- Codebase knowledge map for coding agents (every folder/module/function as
  ontology objects): `scripts/build_codebase_ontology.py`, pure AST, builds on
  ARCHITECTURE.md / AGENTS.md / CONTEXT.md.
- **Respect the gate:** PARKING_LOT P1 condition (paying client + F1–F7
  hardened) not met — only the internal-plumbing phases start now.

## B16 — Agent stack on top of the ontology

- Layers: orchestrator → agent engine → Agent SDK → agent builder → agent
  manager. Two orchestrators exist today (`cortex_orchestrator.py`,
  `dag_runner.py`) — reconcile before adding a third.
- FDE workflow (the payoff): new customer use case ("CRM like Salesforce") →
  throw Cortex at their files (any type → chunk → digest → memory) →
  `scripts/new_pack.py` generates a precise pack (`packs/crm/` scaffold) with
  correct datatypes per customer. Reference stack: Palantir AIP, ServiceNow
  metadata tables, Salesforce UDD/Agentforce (citations in research doc).
- Leakage/monitoring in the hub: extend DMS v3's status dashboard pattern into
  the AirGPT hub (agents running, memory access, trust/audit view).

## B17 — Laptop migration + resident "double brain" (founder dump 2026-07-18)

- Cortex inhabits a new laptop like a resident layer: memory layer + codebase
  knowledge map migrate as data (Playground\Database pattern already proves
  state-outside-repo works; extend to memory/skills/ontology registries).
- Passive "surveillance-grade" precise understanding of the machine it lives
  on: what projects exist, what changed, which files matter — feeding the
  same memory graph the DMS uses for provenance. Consent-first, local-only.
- Target: **double brain** — the user's brain + Cortex's persistent model of
  the user's world, synchronized across laptops (portable SSD flow in
  PORTABLE_README.md is the v0 of this).
- Guardrails now exist: `docs/ontology/TOUCH_MAP.md` (what agents may touch);
  adopted direction in `docs/ontology/CORTEX_ONTOLOGY_PLAN.md` §8 (F8-first,
  thin action registry → thin Agent SDK; O6–O8 + CRM pack deferred).
