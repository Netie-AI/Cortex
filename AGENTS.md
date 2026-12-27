# Cortex - agent index

Read this first. Engine invariants live in `CLAUDE.md` (AI-first answer path:
section 9). Current state is `STATUS.md`. The live PR list is `TASK.md`.
Parked work is `PARKING_LOT.md` (do not build from it). Live work is GitHub issues.
Session start and stop: `CLAUDE.md` "Session recall".

## Where things are

| What | Where |
|---|---|
| Tests | `tests/` - `tests/contract/` and `tests/invariants/` are protected (see `CLAUDE.md` section 2); hostile SQL corpus is `tests/test_execution/` |
| Verify scripts | `scripts/verify/` - not on `main` yet; until it lands, `scripts/verify_all.ps1` plus the commands below |
| Contract | `contract/` (frozen specs, `compat.yaml`, `testvectors/`); compat check `scripts/check_contract_compat.py`; spec export `scripts/export_openapi.py --check`; versions `scripts/check_versions.py` |
| Import boundaries | `.importlinter` (module-level net) + `tests/contract/test_import_boundaries.py` (AST, the stricter check) |
| CI | `.github/workflows/` - required: `lint-type-test`, `base-install`, `protected-paths`, `rls-proof`, `secrets-scan` |
| Subagents / DMS sequence | `.cursor/AGENTS.md`; sequence F1 -> F7 -> V0 -> V3, gate between milestones `docs/dms/SUPERVISOR_GATE.md`; distill trace `skill_distill/DISTILL.md` |
| Live tasks | `TASK.md`. `docs/archive/task.md` is an old phase list and does not bind. |
| Runtime state (gitignored, never commit) | `data/engine/`, `data/bench/`, `data/lakehouse/`, `CortexOS/data/` (per-device key), `packs/data/dms_ops.db` (rebuild: `python -m scripts.seed_ops_db`) |

## Binding rules

1. **Merge flow, in order, on one exact head SHA:** draft PR from a new unused branch ->
   push CI 5/5 SUCCESS (the five required checks above) -> squash-merge with
   `--match-head-commit <head>` -> CI again on the merge commit, and revert if it fails.
   No merge waits for a second reviewer, a second model or an AGREE (founder,
   2026-12-25). Any writer may merge its own PR. The PR body names the writer's model
   and says what was run and what was not. The earlier text is
   `docs/archive/2026-12-25_merge-flow-second-reviewer.md`.
2. **Any head move means CI runs again** on the new head. The CI `auto-merge` job
   (`scripts/auto_merge_if_perfect.py`, `decide()`) squash-merges only a non-draft
   `tier:fast` PR with 5/5 on its exact head SHA and a CLEAR from the owner's login that
   names that SHA. The CLEAR stays for this job only: the repo is public, and without it a
   stranger's green PR could merge itself. `tier:full` or no tier never auto-merges; it
   stays draft until the moment of squash.
3. **Prove is pinned to `279cbd85`** (`279cbd85087464b3eac7c7faec4b0858de3cb5e8`).
   Never tip-deploy prove.
4. **Nothing is PASS without evidence:** the command and its output on the exact SHA.
   STATUS.md, docstrings, a local pytest count and an agent's own claim are not
   evidence and are not a GitHub CI claim.
5. **OpenVault FreeRoute is the only model path** (`CortexOS/integrations/freeroute.py`).
   No provider keys from env or files, no direct provider calls; unarmed fails closed.
   Remaining env/file key paths are debt tracked in #267.
   Founder ruling 2026-10-29: the document lane may run a local embedding model and
   a local cross-encoder reranker in-process, outside FreeRoute, under these limits:
   - weights already installed on the host; nothing is downloaded while serving;
   - behind a default-off flag;
   - missing weights keep the BM25 order, and the response says so.
   Any text an answer is made of is still generated only through FreeRoute.
6. **Keep handoff files out of PR diffs** (`CLAUDE_HANDOFF.md`, `CURSOR_HANDOFF.md`,
   output of `scripts/handoff.py --write`).
7. **AI-first answer path** is `CLAUDE.md` section 9. The text lives there once.
   Keyword cascades and word rules stay out. Merge order is `TASK.md`.
8. **Log it, then fix the cause** (founder, 2026-12-27; Netie `DR-0005`). A bug outside
   your task is one line in `BUGS.md`, then you carry on. Third open line with one cause,
   or a cause that came back: one ticket, one fix at the root, with a test or lint that
   fails without it. Fix at once instead: a bug in your own change, one that blocks you,
   lost data, or a wrong figure a customer sees. Security holes and customer data never
   go in the file (this repo is public): tell the founder. Say "pre-existing" only after
   running the old code and seeing it fail there.

### Merge-flow comment templates

`decide()` reads these exact shapes. `tests/packaging/test_auto_merge_templates.py`
parses the blocks below and runs them through `decide()`, so editing a block here
without the code (or the code without the block) fails CI. Replace each `<...>`;
the head SHA is always the full 40-char SHA.

PR body. `tier:fast` sits in the first five non-empty lines (or is a label);
`tier:full` anywhere means never auto-merge. `Writer-Model:` starts its own line (or
is a commit trailer) and names the writer's model:

```text pr-body
tier:fast

Refs #<issue>.

Writer-Model: <writer model id>
```

CLEAR, posted by `jian-hong` (PR Bot). The first line is exactly:

```text clear
PR Bot CLEAR @ <full 40-char head sha>

CI 5/5 on this exact head.
```

Short SHAs never count, in CLEAR or a `Head:` line. A later comment from
either login whose first line carries VOID or HOLD (also REVOKED, WITHDRAWN,
DISAGREE, BLOCKED) and that names the head (full SHA or a 7+ char prefix) voids
every CLEAR posted before it; post a fresh CLEAR after it:

```text void
PR Bot VOID @ <full 40-char head sha>
```

## Working alongside other lanes

- Run `git log --oneline -3` before `git commit --amend` or any rebase. Never rewrite a
  commit you did not author.
- Stage explicit paths; never `git add -A`. `.cursor/` needs `git add --sparse` in a
  sparse checkout.
- Off freeze #4/#41-#44; do not mint #42. Agents never start or kill `:8020` (R-0015)
  or `:5000`.

## Verify (each command must be able to fail)

```bash
python -m pytest tests/ -q
ruff check CortexOS packages/cortex_contract scripts tests/packaging tests/contract
mypy
lint-imports                                # NOT `python -m importlinter.cli`
python scripts/check_versions.py
python scripts/export_openapi.py --check    # needs .[full]
python scripts/check_contract_compat.py
```

`python -m importlinter.cli lint` exits 0 without running any contract (seen on
Windows) and looks like a pass. Use the `lint-imports` console script; if it is not on
PATH it is at `%APPDATA%\Python\Python3xx\Scripts\lint-imports.exe`. A gate that
cannot fail is not a gate: confirm a command can report failure before trusting its
exit code.
