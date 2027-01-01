# BUGS

Bugs seen while doing something else. One line each, newest last. Not a backlog: a cause with
three open lines, or one that came back, becomes one GitHub issue and one fix at the root.

```
- [open] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it
- [#412] ...                          one ticket for the whole cause
- [fixed: tests/test_export.py] ...   the test or lint that stops the cause coming back
```

- [fixed: #656 tests/test_crew_flow_words.py::test_keep_columns_that_are_not_names_do_not_break_look] 2026-12-28 CortexOS/crew/flow_words.py:231 | int-not-iterable | columns() iterates w["columns"] when a fuzz body set it to an int; test_a_thousand_strange_answers_never_break_it failed after test_crew_netie.py, passed alone

No security holes, keys or customer data here. Keep fixed lines: they show a cause coming back.
What is due: `python D:\Netie\scripts\bug_log.py --repo .`

- [fixed: tests/test_crew_outputs.py::test_reorder_step_names_an_item_that_is_really_low] 2026-12-28 CortexOS/crew/outputs_deck.py | b0110 | reorder advice took the first raw low_stock row even when it was above its reorder level
- [fixed: #656 tests/test_crew_chat_ui.py::test_what_you_write_meanwhile_waits_and_can_be_changed_moved_and_taken_back] 2026-12-29 tests/test_crew_chat_ui.py:341 | next-alt-arrow | crew-screens (1) timed out on Alt+ArrowUp of a waiting Next line (it did not come)

