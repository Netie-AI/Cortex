"""CREW_AGENT_REGISTRY turns on the read-only registry HTTP routes.

The switch is off unless the variable is the single character ``1``.
``true``, ``yes``, ``on``, ``01``, and `` 1`` stay off.
"""

from __future__ import annotations

import os

ENV = "CREW_AGENT_REGISTRY"


def enabled() -> bool:
    """True only when ``CREW_AGENT_REGISTRY`` is the digit 1."""
    return os.environ.get(ENV) == "1"
