"""C4 — DuckDB may only be imported under CortexOS/execution/.

The enforcer lives there; every other CortexOS module must go through the
execution warehouse / submit ports. C4.follow now covers the lakehouse catalog.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORTEX_OS = ROOT / "CortexOS"
ALLOWED_ROOT = CORTEX_OS / "execution"
# C4.follow now covers the lakehouse catalog.
LAKEHOUSE_CATALOG = ROOT / "packs" / "dms" / "lakehouse" / "catalog.py"


def _imports_duckdb(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == "duckdb" or alias.name.startswith("duckdb.") for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.module == "duckdb" or node.module.startswith("duckdb.")):
                return True
    return False


def test_no_duckdb_import_outside_execution() -> None:
    offenders: list[str] = []
    for py in CORTEX_OS.rglob("*.py"):
        if ALLOWED_ROOT in py.parents or py.parent == ALLOWED_ROOT:
            continue
        if _imports_duckdb(py):
            offenders.append(str(py.relative_to(ROOT)).replace("\\", "/"))
    assert offenders == [], (
        "duckdb import outside CortexOS/execution/ (C4):\n  " + "\n  ".join(offenders)
    )


def test_lakehouse_catalog_does_not_import_duckdb() -> None:
    assert LAKEHOUSE_CATALOG.is_file()
    assert not _imports_duckdb(LAKEHOUSE_CATALOG), (
        "packs/dms/lakehouse/catalog.py imports duckdb (C4.follow)"
    )


def test_execution_warehouse_is_the_open_site() -> None:
    """Smoke: designated modules still import duckdb (so the invariant is meaningful)."""
    warehouse = ALLOWED_ROOT / "warehouse.py"
    assert warehouse.is_file()
    assert _imports_duckdb(warehouse)
    lakehouse = ALLOWED_ROOT / "lakehouse_connect.py"
    assert lakehouse.is_file()
    assert _imports_duckdb(lakehouse)
