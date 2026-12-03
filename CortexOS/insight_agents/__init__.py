"""INSIGHT-AGENTS slice 1 (Cortex #525 / #526, F-TBD-107).

A broad business question in, a report out in which code checked every figure.

The run is a code-driven workflow, not free agents:

  catalog (code) -> plan (lead) -> coverage (code) -> one unit per department
  -> asks (analyst) -> facts (governed single-question ask, code)
  -> claims (analyst) -> claim check (code) -> verify (a different served model)
  -> write (writer, after every verifier) -> final check (code)

Figures come only from the governed single-question ask behind the ``Asker``
port. This package has no SQL executor. Each finished step is saved in the step
journal, so a stopped run resumes from its last finished step. Build and
measure only: no customer route, no DMS file, no ``CortexOS.crew`` import.
"""

from CortexOS.insight_agents.run import MAX_MODEL_CALLS, MAX_UNITS, InsightRun

__all__ = ["InsightRun", "MAX_MODEL_CALLS", "MAX_UNITS"]
