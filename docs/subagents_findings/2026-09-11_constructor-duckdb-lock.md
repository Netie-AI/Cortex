---
keywords: [pytest, duckdb-lock, dms_demo, PID-28664, :8011, DMS_WAREHOUSE_DB, constructor, test_c7]
main_idea: Cortex pack resume 432 passed then ERROR on test_schema_retrieval_is_reduced. Holder is live engine PID 28664 boot_8011.py :8011. Do not kill. Constructor tests need DMS_WAREHOUSE_DB private file set before python starts.
---

# Constructor pytest vs live duckdb lock -- 2026-09-11

PREFLIGHT: HIT `2026-09-10_cortex-l1l2-pytest`.

[Cortex pack resume](a8c24f9f-e872-4c21-b225-c52c1092773a) after the skill-index flake:

- 432 passed, 1 skipped, 1 deselected
- ERROR `tests/dms/test_c7_full_generation.py::test_schema_retrieval_is_reduced` setup `ensure_db`
- `_duckdb.IOException` `D:\Cortex\data\dms_demo.duckdb` used by another process

Holder: `C:\Users\OoiJianHong\AppData\Local\Programs\Python\Python312\python.exe` PID **28664**
Command: `D:\Cortex\data\engine\boot_8011.py`
Listen: `127.0.0.1:8011`

Do not kill PID 28664. Do not restart :8011.

Reuse: set `DMS_WAREHOUSE_DB` before the pytest process starts (DEFAULT_DB is import-time). Isolated file, e.g. `D:\DMS\.tmp\cortex_constructor_wh.duckdb`. Prior HIT: 35 passed that way.

[Constructor private warehouse](bf9fa001-9f32-4ce1-8c81-905a0273f9b8) **12 passed / 0 failed** in 9.09s. Log `D:\Cortex\.tmp\constructor_private_wh.txt`. Live `:8011` left up.

`test_control_embed.py` and `test_constructor_skin_seeds.py` do not open DuckDB; they never ran on the live-lock `-x` stop, then passed on this isolated run.
