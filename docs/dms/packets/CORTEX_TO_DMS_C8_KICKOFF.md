# Cortex → DMS — C8 kickoff (durable query_run)

**Status:** C8-min shipped on trunk 2026-11-06 (SQLite `data/engine/query_run.db`; Postgres still open). Test: `tests/test_execution/test_query_run_c8.py`.  
**Slice:** persist submit/ask runs from `CortexOS/execution/telemetry.py` to SQLite/Postgres `query_run` (not ring buffer only). Unblocks C10 plausibility.

Architecture §5.2 / §5.4. No contract major required for engine-local persistence.
