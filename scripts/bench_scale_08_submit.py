"""20 concurrent submits, CORTEX_SCALE_SUBMIT off then on.

Each submit is one ``execute_sql`` of an ordered page (semantic layer load
included) plus one SQLite ledger append. Explain is left at the process
default. Value domains are empty because the scratch table has none.

p50 and p95 are nearest-rank: sort the 20 wall times, p50 is the 10th,
p95 is the 19th (1-based ceil(p/100*n)). Times are milliseconds.
"""

from __future__ import annotations

import math
import os
import tempfile
import threading
import time
from pathlib import Path

import duckdb
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from CortexOS.execution.manifest import JwksCache, ManifestVerifier
from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.session_manifests import (
    get_session_registry,
    reset_session_registry_for_tests,
)
from CortexOS.execution.submit import (
    execute_sql,
    set_verifier_for_tests,
    verify_and_check_pool,
)
from CortexOS.execution.telemetry import clear_runs_for_tests
from CortexOS.execution.warehouse import close_cached_connections
from packs.dms.audit import ledger
from tests.test_execution.test_submit_c4 import _jwk, _signed

ROWS = 1_000_000
WORKERS = 20
SQL = "SELECT id, bucket FROM bench_orders ORDER BY bucket, id LIMIT 50"


def _percentile(values: list[float], pct: float) -> float:
    """Nearest rank. p50 of 20 is the 10th sorted value, p95 the 19th."""
    xs = sorted(values)
    rank = math.ceil(pct / 100.0 * len(xs))
    idx = min(len(xs) - 1, max(0, rank - 1))
    return xs[idx]


def _wave(verified, db: Path, ledger_db: Path) -> list[float]:
    times = [0.0] * WORKERS
    barrier = threading.Barrier(WORKERS)
    errors: list[BaseException] = []

    def _one(index: int) -> None:
        barrier.wait()
        started = time.perf_counter()
        try:
            execute_sql(verified, SQL, db_path=db, value_domains=[])
            ledger.append("bench", "scale.submit", {"i": index}, db_path=ledger_db)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        else:
            times[index] = (time.perf_counter() - started) * 1000.0

    threads = [threading.Thread(target=_one, args=(i,)) for i in range(WORKERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        raise errors[0]
    return times


def main() -> None:
    issuer = Ed25519PrivateKey.generate()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / "bench.duckdb"
        con = duckdb.connect(str(db))
        con.execute(
            "CREATE TABLE bench_orders AS "
            "SELECT i AS id, i % 50 AS bucket "
            f"FROM range({ROWS}) t(i)"
        )
        con.close()
        cache = JwksCache(path=root / "jwks.json")
        cache.install({"keys": [_jwk("int-1", issuer)]})
        set_verifier_for_tests(ManifestVerifier(cache))
        reset_session_registry_for_tests()
        clear_runs_for_tests()
        reset_read_pool_for_tests(PoolConfig("default", WORKERS, 60.0, 60.0))
        verified = verify_and_check_pool(
            _signed(issuer, predicates={"bench_orders": "1=1"}), "pool-a"
        )
        get_session_registry().bind(verified)
        try:
            for flag in ("", "1"):
                if flag:
                    os.environ["CORTEX_SCALE_SUBMIT"] = flag
                else:
                    os.environ.pop("CORTEX_SCALE_SUBMIT", None)
                ledger_db = root / f"ledger-{flag or 'off'}.db"
                for _ in range(4):
                    execute_sql(verified, SQL, db_path=db, value_domains=[])
                    ledger.append("bench", "scale.warmup", {"n": 1}, db_path=ledger_db)
                samples = _wave(verified, db, ledger_db)
                ordered = sorted(samples)
                label = "on" if flag == "1" else "off"
                print(
                    f"flag={label} n={len(samples)} "
                    f"p50_ms={_percentile(samples, 50):.6f} "
                    f"p95_ms={_percentile(samples, 95):.6f} "
                    f"min_ms={ordered[0]:.6f} max_ms={ordered[-1]:.6f}"
                )
                print("sorted_ms=" + ",".join(f"{v:.6f}" for v in ordered))
        finally:
            close_cached_connections()
            set_verifier_for_tests(None)
            reset_session_registry_for_tests()
            reset_read_pool_for_tests()
            os.environ.pop("CORTEX_SCALE_SUBMIT", None)


if __name__ == "__main__":
    main()
