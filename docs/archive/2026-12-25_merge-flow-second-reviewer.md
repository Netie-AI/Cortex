# Archive - merge flow with a second reviewer

Retired by the founder on 2026-12-25. History, not current state.

---

1. **Merge flow, in order, on one exact head SHA:** draft PR from a new unused branch ->
   push CI 5/5 SUCCESS (the five required checks above) -> PR Bot exact-head CLEAR ->
   AGREE from a reviewer of a different model family than the writer -> squash-merge
   with `--match-head-commit <head>` -> Check (R-0003: a different run verifies; the
   writer never verifies itself) -> Lead Formal. CLEAR and AGREE use the comment
   templates below, or the CI `auto-merge` job will not count them.
   Founder ruling 2026-10-29: Claude may review and merge any lane's PR, including
   one whose writer chain includes Claude, once CI is 5/5 on the exact head. It still
   squashes with `--match-head-commit <head>`. Its review names the head and the
   Claude model, so the record stays auditable. `decide()` still auto-merges only
   different-family AGREEs.
2. **Any head move voids CLEAR and AGREE.** A new commit, rebase or force-push means
   CI, CLEAR and AGREE are redone on the new head. The CI `auto-merge` job
   (`scripts/auto_merge_if_perfect.py`, `decide()`) squash-merges only a non-draft
   `tier:fast` PR with 5/5 on its exact head SHA, a CLEAR and a different-family
   AGREE that both name that SHA, and it passes `--match-head-commit`. `tier:full`
   or no tier never auto-merges, so a `tier:full` PR stays draft until the moment of
   squash.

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

AGREE, posted by the reviewer (`cursor[bot]` or `jian-hong`). The first line names
the head; the body declares the reviewer model with `Reviewer-Model:` and says it is
a different family from the writer:

```text agree
AGREE @ <full 40-char head sha>

Reviewer-Model: <reviewer model id>
Different model family from the writer (<writer model id>).
```

Short SHAs never count, in CLEAR, AGREE or a `Head:` line. A later comment from
either login whose first line carries VOID or HOLD (also REVOKED, WITHDRAWN,
DISAGREE, BLOCKED) and that names the head (full SHA or a 7+ char prefix) voids
every CLEAR and AGREE posted before it; post a fresh CLEAR and AGREE after it:

```text void
PR Bot VOID @ <full 40-char head sha>
```

