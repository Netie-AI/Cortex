---
keywords: [cortex-crew, close, delayed, CortexOS/crew, golden, leftover, notify, fleet, r-0015]
main_idea: Cortex-crew is delayed and behind the engine tree. Write-target is D:\Cortex\CortexOS\crew. Folder stays until notify.py and fleet.py are ported or dropped. Do not kill :8020.
---

PREFLIGHT: HIT
reuse: `docs/GOLDEN.md`, `docs/strategy/DIGITAL_CLONE_WHITEPAPER.md` §7.1, `2026-09-04_digital-clone-whitepaper.md`, `2026-09-03_crew-golden-queue-stranded.md`
spawn: skip

# Cortex-crew close + shift to CortexOS/crew

## Verdict

Close `D:\Cortex-crew` as a write-target. Crew work continues in `D:\Cortex\CortexOS\crew`.

Delay: last Cortex-crew crew source write 2026-09-04. Cortex crew still moving 2026-09-06 (`ingest.py`, `analog.py`, `runtime.py`; commit `a076df0`). Cortex-crew git is empty `master` with no commits. File count: engine crew 64 tracked sources vs fork 41. Engine has analog/ingest/wakes/belt/dispatch and 10 extra skill packs.

## Live process

`:8020` is already the Cortex venv (`D:\Cortex\.venv` uvicorn `CortexOS.crew.server`). `:8023` is the extra engine-tree port. Do not kill either (R-0015).

## Unique leftovers in the fork (do not delete the folder yet)

- `CortexOS/crew/notify.py` + `tests/test_crew/test_notify.py` (login/2FA alarm, no secret on WhatsApp)
- `CortexOS/crew/fleet.py` + `tests/test_crew/test_fleet.py` (PRD/Epic/Ticket spine roster)

Port those into `D:\Cortex\CortexOS\crew` or drop them, then the folder may be deleted.

## Do not

- Grow `D:\Cortex-crew`
- Merge the broken empty-git checkout into Cortex
- Treat Cortex-crew GOLDEN 2026-08-24 as current (it called engine crew a stub; that is inverted)
