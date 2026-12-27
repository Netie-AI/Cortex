# BUGS

Bugs seen while doing something else. One line each, newest last. Not a backlog: a cause with
three open lines, or one that came back, becomes one GitHub issue and one fix at the root.

```
- [open] 2026-12-27 src/export.py:88 | empty-input | empty list exports no header, should export it
- [#412] ...                          one ticket for the whole cause
- [fixed: tests/test_export.py] ...   the test or lint that stops the cause coming back
```

No security holes, keys or customer data here. Keep fixed lines: they show a cause coming back.
What is due: `python D:\Netie\scripts\bug_log.py --repo .`


- [open] 2026-12-27 CortexOS/crew/ui/co-menu.js:32 | lost-on-leaving | a pin set just before the page is loaded again is gone, the save should outlive the page
- [open] 2026-12-27 CortexOS/crew/check_routes.py:114 | answer-to-an-older-state | "said" for a job that breaks off again at once answers 409, it should say what the job is now
- [open] 2026-12-27 CortexOS/crew/activity.py:308 | whole-table-read | Care compares every ledger entry each time it is drawn, several at once; with 65,000 entries a save elsewhere waited 8 seconds
- [open] 2026-12-27 CortexOS/crew/openvault.py:161 | unknown-shown-as-zero | OpenVault sends no cost, so the operator's page (ui/index.html:1417) says "$0.0000" for answers that were paid; it should say "not reported"
