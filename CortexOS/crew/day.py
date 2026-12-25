"""Which day it is for the company. The clock of the machine is often set to UTC, where it is still yesterday until 08:00."""

from __future__ import annotations

from datetime import date, datetime


def today() -> date:
    from CortexOS.crew import bots

    return datetime.now(bots.zone(bots.DEFAULT_TZ)).date()
