# Moving a private method left one caller behind (PR #616)

**Keywords:** crew, gather, tables_of, gather_services, refactor, private method, targeted tests, full run

**Expected:** after `GatherStore._read` became `gather.tables_of`, a connected service still refreshes.
**Actual:** `AttributeError: 'GatherStore' object has no attribute '_read'` in `gather_services`. All the new bill tests
were green. Only the full `tests/test_crew*.py` run showed it, with a rail page list test that did not know the new page.

**Repro:** at `177ff43f`, run `pytest tests/test_crew_company_app.py::test_a_service_lands_in_set_up_and_its_key_is_kept_nowhere`.

**Root-cause class:** a "private" name was used from another module, and callers were not searched before the move.
**Invariant:** fix the root-cause class, not the symptom. Before moving a name, search the whole package for it, and run
the tests of every module that changed, not only the tests of the new feature. Fixed in `0c153e46`.
