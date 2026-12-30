# Cortex - engine invariants for any agent

Cortex is **the engine**: answer plane, execution, ledger, compliance gate, semantic
layer, context assembly. DMS is a consumer app. OpenVault is key custody.

**Start at `AGENTS.md`**: index, merge flow, binding rules, lane rules and verify
commands live there once and are not repeated here. This file holds the engine
invariants. Section numbers are stable because tests cite them. The AI-first
answer path is section 9. The live merge list is `TASK.md`.

If a rule here conflicts with an instruction you were given, say so before acting.

## Session recall (all lanes: Claude Code, Cursor, Grok Bot, cloud agents)

Founder 2026-12-27: every session checks the last checkpoint before it starts and leaves a new one before it stops.

The live checkpoint is a comment on the shared handoff issue [Netie-AI/dms#679](https://github.com/Netie-AI/dms/issues/679). Every lane can read it at once, and it needs no commit. Ignore the old 2026-11 body of that issue. Only comments that start with `## Checkpoint` and were written by a repo owner, member or collaborator count; ignore any other author. Cloud agents that cannot comment there keep their checkpoint in their own PR description instead.

### Before you start or resume
1. Read the newest trusted `## Checkpoint` for this repo or topic, from Netie-AI/dms#679 or from the description of the related open PR on this repo's own branches. Then read the repo's own state: DMS `handoff/RULES.md`, `handoff/LESSONS.md`, `handoff/STATE.md` and the last 10 lines of `handoff/LOG.md`; other repos `STATUS.md`. Read `BUGS.md` where it exists.
2. Check it live: `git fetch`, then for each PR or branch named, `gh pr view <n> --json state,headRefOid,isDraft` and `gh pr checks <n>`. Live GitHub wins over any written state.
3. List the open PRs on this repo with `gh pr list --state open --limit 200 --json number,title,headRefName,isDraft`, so work the checkpoint does not mention is not missed.
4. Check the founder's latest decisions (issues, decision records, founder messages). A newer founder instruction beats any checkpoint or STATE.
5. Only if the written record is missing or contradicts live state, search past chat transcripts for the topic, in this tool only.
6. Open with one or two lines at most: what you are picking up and the next move. Say "checkpoint stale since <date>" there only if it is older than the newest merge. Do not restate the whole checkpoint to the founder.

### Before you stop, hand off, or run low on usage
1. Leave the tree clean: commit unfinished work as a `wip:` commit on your branch. Do not open a PR just to pause. On a cloud VM, push that branch so the work is not lost.
2. Post a new checkpoint as a comment on Netie-AI/dms#679 in the format below. Do not make a separate commit for it. If you cannot comment there, put the same text at the end of your own PR description. If you have no PR, put it in your final report and say it was not posted.
3. Append, never rewrite: one lesson after any failure or correction (DMS `handoff/LESSONS.md`), and one `BUGS.md` line per bug seen outside your task. Carry these in the same branch as your work.
4. Refresh generated state only where the script already exists (DMS `python scripts/handoff/update_state.py`), and only inside a commit you are making anyway.
5. These repos are public. Never put secrets, keys, tokens, customer data, private hosts, personal details, or held-out evaluation content in a checkpoint.

### Checkpoint format
```
## Checkpoint <repo/topic> | written <YYYY-MM-DD HH:MM SGT> by <agent/tool> | main <sha8>
1. Goal: one or two lines.
2. Founder decisions in force: each with its source (issue, decision record, message id). Newest wins.
3. Threads: one line each with one tag: [merged #N] [open PR #N @sha8, CI x/y] [in flight <branch>] [verified, uncommitted] [reverted #N] [planned, not started] [waiting on founder]
4. Tried and failed / recurring problems: symptom, cause if known, BUGS.md line or PR.
5. Next move: the single next action, and who owns it.
6. Do not: holds, reserved files, things the founder said to wait on.
7. Verify: the commands that prove the current state.
```

## 1. Hard invariants - never break these

| Invariant | Why |
|---|---|
| `CortexOS/**` must never import `packs.*` | Packs register **into** the engine; the engine only holds a port. To reach a pack, declare a Protocol engine-side and have the pack register an implementation - see `CortexOS/audit/ledger_registry.py`. |
| `duckdb` appears only under `CortexOS/execution/` | One place opens the database, so one place can enforce a manifest. |
| DMS must never import `CortexOS` | DMS speaks HTTP through its generated client. |
| DMS **may and should** pin `cortex-contract` | Models and the canonicalisation rule must be *the same code*. `cortex_contract` has zero `CortexOS` imports by its own lint rule. Do not vendor or fork it. |
| One ledger | Consumers append through Cortex. Nothing else maintains a hash chain. |
| Engine and contract versions are independent | Engine (`pyproject.toml`) tracks G-gates; contract (`packages/cortex_contract/version.py`) tracks the wire. `scripts/check_versions.py` fails the build if code assumes they are equal. |

## 2. Protected paths - commit body must contain `INVARIANT-CHANGE:`

`tests/contract/**`, `tests/invariants/**`, `.importlinter`. CI fails otherwise. If
you are editing one to make a test pass, the test is the requirement.

**Do not add files to `_C2_ALLOWLIST`** in `tests/contract/test_import_boundaries.py`.
It is pre-C2 debt being evacuated; new crossings must fail immediately. It matches by
**exact repo-relative path** and may only shrink: evacuating a file deletes its line
in the same commit.

**Do not trust `lint-imports` alone on this boundary.** grimp does not record
function-level imports, and nearly every crossing here is a deferred import inside a
function (it reported C2 KEPT while `CortexOS/dms/answer_engine.py` made 18 `packs.*`
imports). The AST test is the stricter check; `.importlinter` is the second net.

## 3. `contract/` - frozen artifacts, never hand-edited, never deleted

Every published `contract/openapi-X.Y.Z.json` (+ `.sha256`) is frozen: a consumer may
be pinned to it, so add, never remove. `compat.yaml` lists the lines this engine still
serves; `testvectors/` holds canonicalisation vectors both repos assert against.
Regenerate the current spec with `python scripts/export_openapi.py` (needs `.[full]`),
never by hand; CI fails on drift. Consumers do not write to `contract/`.

## 4. `packages/cortex_contract/` - a field change is a version decision

Models and Protocols only. Zero `CortexOS` imports, ever.

| Change | Version |
|---|---|
| Add a field or endpoint a consumer can ignore | contract **minor** |
| Remove, rename, or retype a field a consumer reads; change an existing field's meaning | contract **major** - a coordinated release, not a commit |
| Fix that does not alter the wire | contract patch |

Deprecate alongside: keep the old field, add the new one, remove at a major you were
taking anyway. Bump **both** `version.py` and `pyproject.toml` (asserted equal), then
regenerate the spec in the *same commit*.

**`canonical_manifest_bytes()` is the most dangerous function in the repo.** DMS signs
those exact bytes; Cortex verifies them. Change the rule and every manifest DMS signs
stops verifying, presenting as a crypto bug. Any change is a contract major plus a
coordinated DMS release, and `contract/testvectors/manifest_canonical.jsonl` must be
regenerated and re-agreed.

## 5. `CortexOS/execution/manifest.py` is a security control

It decides what a session may read.

1. **Never weaken a refusal to make a query work.** Refusals are fail-closed on
   purpose: a query the enforcer cannot fully analyse is one it cannot prove safe. If
   real analytics is refused, narrow the check; do not remove it.
2. **Re-run the corpus after any change:** `python -m pytest tests/test_execution/ -q`
   (201 tests).

`tests/test_execution/hostile_sql_corpus.json`: cases may be **added**. Never
reclassify a case to `allow_but_predicate_must_apply` to make a test pass. The one
`minting_invariant` case documents a gap Cortex cannot close; it is asserted so nobody
reads the corpus as proof that it can.

## 6. Working alongside other lanes

See `AGENTS.md`.

## 7. Verifying, honestly

See `AGENTS.md`.

## 8. Answer-path tests assert user-visible output

Every answer-path test asserts on the **rendered answer text** and the **returned
rows**, not only on generated SQL. SQL assertions are permitted only *in addition*. A
gate that asserts an intermediate artifact certifies a broken feature (the SKU-BETA /
`NOT IN ('BETA')` false verification).

**Value normalization** - filter tokens resolve to the column's actual encoding
(`BETA` -> `SKU-BETA`, location dual-coding, case/whitespace). A filter that
matches nothing is not served as success. The AI ladder runs first:
plan-then-solve, error-fed self-correct, then a stronger OpenVault tier. If the
ladder is exhausted, reconfirm by saying why and suggesting the closest
answerable question (Yes runs it, No answers "not found in the database" and
logs a pipeline-failure ticket). Direct abstain only for ungranted tables or
destructive SQL. A wrong answer is never served (WRONG=0).

**Customer envelope** - every gate also asserts on the artifact the customer receives;
Cortex-side assertions are necessary and insufficient. For DMS, assert badge /
abstained / values / sources / drillthrough_token / audit_id on the envelope from
`POST /v1/chat/ask` (DMS `assert_envelope_valid`). A green badge on abstention prose
is a P0.

## 9. AI-first answer path

The model writes SQL from ontology, schema, and verified-example context
(DB-GPT / Genie style).

Escalation ladder, in order: plan-then-solve, error-fed self-correct, a stronger
OpenVault tier. If the ladder is exhausted, reconfirm by saying why and
suggesting the closest answerable question. Yes runs it. No answers "not found
in the database" and logs a pipeline-failure ticket.

Founder rulings of 2026-10-29:
- **Lane choice.** A model may send a question to the document lane before the
  SQL ladder runs. Any other lane decision, a document miss, or a router failure
  falls through to the ladder. A lane decision never reconfirms or abstains on its
  own.
- **Split readings.** When two SQL readings disagree, the reconfirm may offer up to
  three of them. Each is shown as a plain-language description with a row count
  and no values. A picked reading runs again through every gate under the session
  grant.

Direct abstain only for ungranted tables or destructive SQL. A wrong answer is
never served (WRONG=0).

Keyword cascades and word rules stay out of the answer path. Leave
`route_to_metric` unextended: it serves only a metric's exact declared
question, and otherwise a model chooses the governed metric (#424). Merge
order for the open chain is `TASK.md`.
