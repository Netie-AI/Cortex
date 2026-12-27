# Cortex checks for `SHARED_RULES.md`

Founder 2026-12-27: memory is the codebase. Each shared rule names the check
that enforces it in this repo, or says it is not enforced yet.

1. A bug that comes back is fixed once, with a test or lint that fails if it
   returns. Check: `scripts/bug_log.py` (`check`; `[fixed: path]` or
   `[fixed: path::node]` must exist).
2. Every BUGS.md line uses the format in that file. Check: `scripts/bug_log.py`
   (CI job `lint-type-test`, step BUGS.md format). Three `[open]` lines with
   one cause: warning, exit 0 (`warn_due`). Tests:
   `tests/packaging/test_check_bugs.py`.
3. One source of truth for an answer, figure or status. Not enforced yet
   (answer-path tests assert the customer envelope; no AST).
4. A failure is shown as a failure. Not enforced yet (the Crew home/search
   cases wait on Cortex#622; this PR does not xfail them).
5. Model calls keep provider tool-call signatures; a busy provider is retried.
   Not enforced yet (the production type lives in Cortex#622; this PR does
   not xfail it).
6. Tests do not depend on wall-clock speed of the CI machine. Not enforced
   yet (Jobs `still()` uses `hand = -Infinity` in
   `CortexOS/crew/ui/co-jobs-page.js`; no AST sleep ban).
7. No hand-written word lists decide what a question means. Check:
   `tests/packaging/test_shared_rules_ast.py` and
   `tests/dms/test_metric_exactness_412.py`.
8. Never weaken a gate, skip a test or loosen an assertion to get green. Check:
   `tests/packaging/test_shared_rules_ast.py` (unconditional `pytest.mark.skip`
   allowlist; `xfail` must be `strict=True`).
9. These repos are public. No secrets. Check: `.github/workflows/secrets.yml`
   (`python -m scripts.secrets_scan`).
