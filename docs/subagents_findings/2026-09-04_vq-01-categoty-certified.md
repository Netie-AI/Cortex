# 2026-09-04 VQ-01 categoty certified match

Keywords: VQ-01, categoty, match_certified, undefined_subject, cq_top3_category_sales, dms#39, EPIC-019

Main idea: `undefined_subject()` ran before `match_certified()`, so `show top 3 categoty sales` abstained as an unknown noun even after the synonym existed on `cq_top3_category_sales`. Fix: catalog -> shape refusal -> match_certified -> then unknown-noun -> then `route_to_metric`. SQL is warehouse `transactions` OUT JOIN `inventory` GROUP BY category LIMIT 3, not Excel Wide_Fill. Rebased onto github/main after C7-03 (#123 / 3b99995) so plausibility still runs only for `layer == generated`.

## Commands

| Command | Result |
|---------|--------|
| `pytest tests/dms/test_certified_synonyms.py tests/dms/test_unknown_subject_abstain.py -q` | 17 passed (pre-rebase); re-run after rebase onto C7-03 |

Does not prove: DMS `POST /v1/chat/ask` envelope (separate DMS PR), live Sales-sheet oracles, C7-05.
