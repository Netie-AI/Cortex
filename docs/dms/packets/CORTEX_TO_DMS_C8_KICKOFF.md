# Cortex → DMS — C8 kickoff (durable query_run)

**Status:** C8-min built: every submit run and every `/v1/contract/ask` answer is also written to SQLite `data/engine/query_run.db` (WAL); ask rows are keyed by `audit_id` and recorded from the scrubbed answer, with an abstain's reason in `error`. Postgres still open. Test: `tests/test_execution/test_query_run_c8.py`.  
**Slice:** persist submit/ask runs from `CortexOS/execution/telemetry.py` to SQLite/Postgres `query_run` (not ring buffer only). Unblocks C10 plausibility.

Architecture §5.2 / §5.4. No contract major required for engine-local persistence.
