# BUGS

Bugs seen while doing something else. One line each, newest last. Not a backlog: a cause with
three open lines, or one that came back, becomes one GitHub issue and one fix at the root.

```
- [open] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it
- [#412] ...                          one ticket for the whole cause
- [fixed: tests/test_export.py] ...   the test or lint that stops the cause coming back
```

- [open] 2026-12-28 CortexOS/crew/flow_words.py:231 | int-not-iterable | columns() iterates w["columns"] when a fuzz body set it to an int; test_a_thousand_strange_answers_never_break_it failed after test_crew_netie.py, passed alone

No security holes, keys or customer data here. Keep fixed lines: they show a cause coming back.
What is due: `python D:\Netie\scripts\bug_log.py --repo .`

- [fixed: tests/test_crew_outputs.py::test_reorder_step_names_an_item_that_is_really_low] 2026-12-28 CortexOS/crew/outputs_deck.py | b0110 | reorder advice took the first raw low_stock row even when it was above its reorder level
- [open] 2026-12-29 tests/test_crew_chat_ui.py:341 | next-alt-arrow | crew-screens (1) timed out on Alt+ArrowUp of a waiting Next line (it did not come)
- [fixed: tests/test_crew_stock.py::test_a_person_changes_how_many_before_the_yes] 2026-12-31 CortexOS/crew/stock.py | said-not-built | the demo script and a clip said a person can change the number of a helper's move; the app had only Yes and No
- [open] 2026-12-31 tests/test_crew_bots_ui.py | load-timeout | test_the_number_beside_home_is_the_same_on_every_page timed out once with 4 workers on 2 cores, passed 3 times alone, on old and new code
- [fixed: tests/test_crew_machines_joined.py::test_a_chat_that_keeps_looking_answers_on_its_last_turn] 2026-12-31 CortexOS/crew/runtime.py | out-of-turns | a chat that used its twelve turns on look-ups ended with "I reached my work limit" and none of what it had read
- [fixed: tests/test_crew_own_chat_ui.py::test_an_address_of_my_own_chat_means_it_before_the_page_knows_who_is_here] 2026-12-31 CortexOS/crew/ui/company.js | own-chat-race | #/messages/netie/me often opened the room of everyone on a cold load, because "me" was rewritten before the page knew whether others are here
- [fixed: tests/test_crew_guest_demo.py::test_the_next_guest_finds_it_fresh_and_two_at_once_share_it] 2026-12-31 CortexOS/crew/machines.py | machines-unseen | in a made-up factory the chat could not look at the machines until somebody had opened the Machines page
- [open] 2026-12-31 tests/test_crew_users_ui.py | webkit-early-file | test_a_message_sent_before_the_chat_was_read_goes_out timed out once in crew-iphone (1) on f876666, passed on 069d104; 12 of 12 in Chromium on both, cause not found
- [open] 2026-12-31 tests/test_crew_frame_ui.py:361 | load-timeout | test_a_press_answers_at_once took 91 ms of 50 once in crew-screens (2) on 909fcee; 1.3 ms here and 1.4 ms on main
- [open] 2026-12-31 tests/test_crew_skills_app.py:279 | late-activity-line | test_a_try_changes_nothing_whatever_the_tool[make_workbook] saw a line written to activity.db once in crew-tests (3) on 069d104, passed on the re-run and 6 of 6 here; who writes it late is not known
- [fixed: tests/test_crew_asks_first.py::test_a_card_from_before_a_restart_does_not_stand_twice] 2026-12-31 tests/test_crew_asks_first.py | stale-fake | a fake run without `led` crashed in a task nobody waited for, and the error failed test_crew_care in crew-tests (2) on fb02091
