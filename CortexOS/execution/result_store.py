"""Materialize a complete listing to CSV and Parquet under data/engine/results/.

The chat UI previews MAX_LIMIT rows. The artifact is the full set the scorer
and download path compare against. Runtime state; never commit this directory.
"""

from __future__ import annotations

import csv
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = Path(
    os.environ.get("CORTEX_RESULT_DIR") or ROOT / "data" / "engine" / "results"
)
_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


def write_listing(
    audit_id: str,
    rows: list[dict[str, Any]],
) -> str | None:
    """Write the full result set. Returns the Parquet path, else the CSV path."""
    if not rows:
        return None
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = _SAFE_ID.sub("_", (audit_id or "listing").strip())[:80] or "listing"
    csv_path = RESULTS_DIR / f"{safe_id}.csv"
    parquet_path = RESULTS_DIR / f"{safe_id}.parquet"
    columns = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    parquet = _write_parquet(csv_path, parquet_path)
    _prune_listings()
    return str(parquet or csv_path)


_KEEP_LISTINGS = 32


def _prune_listings(keep: int = _KEEP_LISTINGS) -> None:
    """Bound result artifacts. Newest ``keep`` files stay; the rest go."""
    try:
        files = sorted(
            (p for p in RESULTS_DIR.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for stale in files[keep:]:
        try:
            stale.unlink()
        except OSError:
            continue


def _write_parquet(csv_path: Path, parquet_path: Path) -> Path | None:
    import duckdb

    csv_lit = str(csv_path).replace("'", "''")
    parquet_lit = str(parquet_path).replace("'", "''")
    try:
        con = duckdb.connect()
        try:
            con.execute(
                f"COPY (SELECT * FROM read_csv_auto('{csv_lit}')) "
                f"TO '{parquet_lit}' (FORMAT PARQUET)"
            )
        finally:
            con.close()
    except Exception:  # noqa: BLE001 - CSV is enough when Parquet cannot write
        return None
    return parquet_path if parquet_path.is_file() else None
