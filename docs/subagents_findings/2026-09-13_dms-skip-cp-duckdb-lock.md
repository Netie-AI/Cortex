---
keywords: [dms-pack, skip-cp, duckdb-lock, dms_demo.duckdb, PID-43644, PID-18004, DMS_WAREHOUSE_DB]
main_idea: DMS skip-CP 829 passed then 1 failed + 1 error. Not Postgres. Live Python PIDs 43644 and 18004 lock D:\DMS\data\dms_demo.duckdb. Do not kill. Isolated rerun of the two nodeids with DMS_WAREHOUSE_DB private file.
---

# DMS skip-CP DuckDB lock -- 2026-09-13

PREFLIGHT: HIT `2026-09-11_constructor-duckdb-lock`, `2026-09-10_dms-l1l2-offline`, `2026-09-03_playwright-cream-chrome`.

[DMS skip-CP pytest](c99fe530-313f-4211-9267-a5b2c5718b0d):

- 829 passed, 1 failed, 1 error, 1 skipped (~770s)
- Skip-env worked (no leading Postgres `EEEE`)
- Log `D:\DMS\.tmp\pytest_skip_cp.txt`

ERROR: `tests/test_product_surfaces.py::test_ontology_summary_passes_the_engine_payload_through` setup
FAILED: `tests/test_space_boundary_envelope.py::test_freeform_answers_in_the_space_that_grants_the_table`

Cause: `_duckdb.IOException` opening `D:\DMS\data\dms_demo.duckdb`. Holders: Python 3.13 PIDs **43644**, **18004**.

Do not kill those PIDs. Do not restart `:8010` / `:8090` / `:8020`.

Reuse: set `DMS_WAREHOUSE_DB` before python starts. Isolated file `D:\DMS\.tmp\dms_skip_cp_wh.duckdb`.

## Overlap run (same log overwritten)

[DMS skip-CP pytest](666e0dae-0511-44c6-be9e-dbcfd683f0a3) later wrote the same `D:\DMS\.tmp\pytest_skip_cp.txt`:

- 824 passed, 8 failed (~641s)
- Holder this time: Python 3.13 PID **30568** on `D:\DMS\data\dms_demo.duckdb`
- Two skip-CP packs ran in parallel (this + c99fe530). Do not treat the overwrite as a new product break.

| Nodeid | Class |
|--------|--------|
| 4x `test_bronze_sheet_ask` | lock on live `dms_demo.duckdb` |
| `test_the_ui_count_equals_the_minted_manifest_length` | lock (`bronze.py`) |
| `test_the_refusal_reaches_the_customer_over_http` | 503 vs 403 (likely warehouse/engine down under lock) |
| `test_parallel_library_lists_same_file` | pytest tmp `browse.duckdb` locked by the other pytest |
| `test_live_chat_ask_categoty_hits_oracle_envelope` | live `:8090` rank `FOOD_DRY` vs oracle. HIT `2026-09-11_dms-skip-cp-categoty`. Do not weaken. #38. |

Do not kill PID 30568. Do not recycle `:8010`. Isolated rerun of the lock nodeids only; skip the live VQ-01 node.

## Verify

[DMS private WH rerun](d9d341a3-1410-41b7-b65f-5b5cad40039f): **2 passed** in 4.72s. Log `D:\DMS\.tmp\dms_skip_cp_private_wh.txt`.

[DMS lock nodeids rerun](30cd0edf-a3e9-4d25-95cc-7fabd146dbb4): **7 passed** in 10.92s. Log `D:\DMS\.tmp\dms_skip_cp_private_wh2.txt`. Packed 8-fail was lock + pytest collision, not those tests. Live VQ-01 categoty not rerun (#38). Live stack left up.
