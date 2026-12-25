"""An image that writes no bytecode at run time must bring it, or every restart compiles the engine again.

Measured on the NAS: importing the Crew server took 28 to 34 s from source and 13 to 17 s compiled.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ["Dockerfile", "Dockerfile.constructor", "Dockerfile.core", "Dockerfile.full"]


@pytest.mark.parametrize("name", IMAGES)
def test_the_image_brings_its_own_bytecode(name: str) -> None:
    build, _, runtime = (ROOT / name).read_text(encoding="utf-8").partition(" AS runtime")
    assert "PYTHONDONTWRITEBYTECODE=1" in runtime
    assert "python -m compileall -q /app/CortexOS /app/packages /app/packs" in build
