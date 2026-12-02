"""L0 — DuckLake catalog attach + schema bootstrap, with honest fallback.

The lakehouse is a DuckLake catalog (SQLite catalog DB now, Postgres later —
same data files, no migration) holding bronze/silver/gold schemas of Parquet.
When the ducklake extension can't be installed (air-gapped CI), we fall back
to plain DuckDB schemas in a single file and report `lakehouse_mode="fallback"`
so nothing ever claims time-travel it can't deliver.

Connect, INSTALL, LOAD, and ATTACH run in ``CortexOS.execution.lakehouse_connect``.
"""
from __future__ import annotations

from pathlib import Path

from CortexOS.execution import lakehouse_connect as _lakehouse_connect

LAKE_ALIAS = _lakehouse_connect.LAKE_ALIAS
SCHEMAS = _lakehouse_connect.SCHEMAS
LakehouseMode = _lakehouse_connect.LakehouseMode


def lakehouse_home() -> Path:
    """Root dir for catalog + Parquet data. Overridable for isolation/tests."""
    return _lakehouse_connect.lakehouse_home()


def lakehouse_mode() -> LakehouseMode:
    return _lakehouse_connect.lakehouse_mode()


def connect(*, home: Path | str | None = None, read_only: bool = False):
    """Return a DuckDB connection with the lakehouse attached as ``lake``."""
    return _lakehouse_connect.connect(home=home, read_only=read_only)


def lakehouse_status(*, home: Path | str | None = None) -> dict:
    """Capability + inventory summary for /api/engine/specs and the Studio."""
    return _lakehouse_connect.lakehouse_status(home=home)


def reset_mode_cache() -> None:
    """Test hook: forget the probed capability so env overrides re-apply."""
    _lakehouse_connect.reset_mode_cache()
