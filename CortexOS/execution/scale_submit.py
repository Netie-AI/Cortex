"""CORTEX_SCALE_SUBMIT turns on the submit hot-path changes.

The switch is off unless the variable is the single character ``1``.
``true``, ``yes``, ``on``, and `` 1`` stay off.
"""

from __future__ import annotations

import os

ENV = "CORTEX_SCALE_SUBMIT"


def enabled() -> bool:
    """True only when ``CORTEX_SCALE_SUBMIT`` is the digit 1."""
    return os.environ.get(ENV) == "1"
