"""C4 submit seam — verify → bind → enforce → pool → execute.

This is the production caller of ``enforce_manifest``. Contract HTTP and the
answer engine both enter here; nothing opens DuckDB for governed SQL except
through this module.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from cortex_contract.execution import Manifest, QueryResult, SubmitRequest

from CortexOS.execution.manifest import (
    ManifestError,
    ManifestMalformed,
    ManifestVerifier,
    VerifiedManifest,
    enforce_manifest,
)
from CortexOS.execution.pool import PoolSaturated, get_read_pool
from CortexOS.execution.session_manifests import get_session_registry
from CortexOS.execution.telemetry import new_run_id, record_run
from CortexOS.execution.warehouse import (
    DEFAULT_DB,
    bind_clock,
    connection_instance,
    get_connection,
    read_only_queries_enabled,
    warehouse_path,
)

SQL_GATE_ABSTAIN = "sql_gate_abstain"
# The SQL passed EXPLAIN but the engine failed running it (bad cast, overflow).
SQL_RUNTIME_ERROR = "sql_runtime_error"


class PoolMismatch(ManifestError):
    code = "pool_mismatch"


class PoolRequired(ManifestError):
    code = "pool_required"


class SqlRequired(ManifestError):
    code = "sql_required"


_VERIFIER: ManifestVerifier | None = None


def get_verifier() -> ManifestVerifier:
    global _VERIFIER
    if _VERIFIER is None:
        _VERIFIER = ManifestVerifier()
    return _VERIFIER


def set_verifier_for_tests(verifier: ManifestVerifier | None) -> None:
    global _VERIFIER
    _VERIFIER = verifier


def refresh_jwks(*, timeout: float = 2.0) -> dict[str, Any]:
    """Cold-path JWKS refresh — call after DMS mints a new intermediate.

    Hot-path verify() never hits the network; this updates the shared verifier
    cache so newly minted issuer kids are trusted without restarting the engine.
    """
    cache = get_verifier().cache
    ok = cache.refresh(timeout=timeout)
    return {
        "ok": ok,
        "kids": list(cache.known_kids),
        "fetched_at": cache._fetched_at,
    }


def verify_and_check_pool(manifest: Manifest, pool_id: str) -> VerifiedManifest:
    if not (manifest.pool_id or "").strip():
        raise PoolRequired("manifest.pool_id is required")
    if pool_id != manifest.pool_id:
        raise PoolMismatch(
            f"request pool {pool_id!r} does not match manifest.pool_id {manifest.pool_id!r}"
        )
    return get_verifier().verify(manifest)


def _plan_kind(plan: dict[str, Any]) -> str:
    kind = plan.get("kind") if isinstance(plan, dict) else None
    if isinstance(kind, str) and kind.strip():
        return kind.strip().lower()
    # Default: treat as SQL when body carries sql, else bind.
    return "sql"


def submit_request(body: SubmitRequest) -> QueryResult:
    """HTTP/contract entry: bind and/or execute under a signed manifest."""
    import duckdb

    from CortexOS.dms.sql_validate_gate import SqlGateAbstain, redact_db_error

    run_id = new_run_id()
    kind = _plan_kind(dict(body.plan or {}))
    session_id = body.manifest.session_id
    pool_id = body.pool.id
    issuer_kid: str | None = None
    queue_ms: float | None = None
    exec_ms: float | None = None
    row_count: int | None = None

    try:
        verified = verify_and_check_pool(body.manifest, pool_id)
        issuer_kid = verified.issuer_kid
        get_session_registry().bind(verified)

        if kind in {"session_bind", "bind"}:
            record_run(
                run_id=run_id,
                kind="session_bind",
                status="bound",
                session_id=session_id,
                pool_id=pool_id,
                issuer_kid=issuer_kid,
            )
            return QueryResult(ok=True, status="bound", run_id=run_id, output={"session_id": session_id})

        if kind != "sql":
            raise ManifestMalformed(f"unknown plan.kind {kind!r}; expected session_bind or sql")

        sql = (body.body or {}).get("sql") if isinstance(body.body, dict) else None
        if not isinstance(sql, str) or not sql.strip():
            raise SqlRequired("body.sql is required for plan.kind=sql")

        rows, queue_ms, exec_ms = execute_sql(verified, sql, pool_id=pool_id)
        row_count = len(rows)
        record_run(
            run_id=run_id,
            kind="sql",
            status="ok",
            session_id=session_id,
            pool_id=pool_id,
            queue_ms=queue_ms,
            exec_ms=exec_ms,
            row_count=row_count,
            issuer_kid=issuer_kid,
        )
        return QueryResult(
            ok=True,
            status="ok",
            run_id=run_id,
            output={"columns": list(rows[0].keys()) if rows else [], "rows": rows},
        )
    except PoolSaturated as exc:
        record_run(
            run_id=run_id,
            kind=kind,
            status=exc.code,
            session_id=session_id,
            pool_id=pool_id,
            issuer_kid=issuer_kid,
            error=str(exc),
        )
        return QueryResult(ok=False, status=exc.code, run_id=run_id, error=str(exc))
    except ManifestError as exc:
        code = getattr(exc, "code", "manifest_error")
        record_run(
            run_id=run_id,
            kind=kind,
            status=code,
            session_id=session_id,
            pool_id=pool_id,
            queue_ms=queue_ms,
            exec_ms=exec_ms,
            issuer_kid=issuer_kid,
            error=str(exc),
        )
        return QueryResult(ok=False, status=code, run_id=run_id, error=str(exc))
    except (SqlGateAbstain, duckdb.Error) as exc:
        # EXPLAIN refused the SQL (a column the lake does not have), or the
        # engine failed running it (a bad cast, an overflow). Either way it is a
        # named refusal for the caller to abstain on, never an HTTP 500.
        # The raw engine text quotes post-enforce SQL: the run record keeps it,
        # the caller gets only the redacted text.
        status = SQL_GATE_ABSTAIN if isinstance(exc, SqlGateAbstain) else SQL_RUNTIME_ERROR
        raw = getattr(exc, "raw_detail", None)
        redacted_at_source = raw is not None or isinstance(exc, SqlGateAbstain)
        shown = str(exc) if redacted_at_source else redact_db_error(exc)
        record_run(
            run_id=run_id,
            kind=kind,
            status=status,
            session_id=session_id,
            pool_id=pool_id,
            queue_ms=queue_ms,
            exec_ms=exec_ms,
            issuer_kid=issuer_kid,
            error=raw or str(exc),
        )
        return QueryResult(ok=False, status=status, run_id=run_id, error=shown)


def _redacted_db_error(exc: Exception, shown: str) -> Exception:
    """A copy of ``exc`` that carries only ``shown``; the raw text is on ``raw_detail``."""
    import duckdb

    try:
        redacted: Exception = type(exc)(shown)
    except Exception:  # noqa: BLE001 - a class with an unusual constructor
        redacted = duckdb.Error(shown)
    redacted.raw_detail = str(exc)  # type: ignore[attr-defined]
    return redacted


def execute_sql(
    verified: VerifiedManifest,
    sql: str,
    *,
    pool_id: str | None = None,
    db_path: Any = None,
    explain_gate: bool | None = None,
    params: Sequence[Any] | None = None,
    value_domains: Sequence[Any] | None = None,
) -> tuple[list[dict[str, Any]], float, float]:
    """Enforce + execute rewritten SQL. Returns (rows, queue_ms, exec_ms).

    When ``explain_gate`` is True (default: env ``DMS_EXPLAIN_GATE`` unset or
    truthy), run DuckDB EXPLAIN after manifest enforce and before fetch.
    ``params`` are forwarded to both EXPLAIN and the fetch execute so bind
    placeholders in caller SQL survive predicate wrapping.

    The statement, and the text of any error it raises, are noted on the
    request's attempt record (:mod:`CortexOS.sql_attempts`).

    Declared value domains (#402, #410): when the post-enforce SQL reads a
    table with a declared value domain and the lake it runs on stores values
    the declaration does not (a build that predates it, or another loader),
    ``LakeValueDomainStale`` (a ``SqlGateAbstain``) is raised before any row is
    fetched: a filter on the declared values would match nothing there. Every
    declared column of every table read is checked, not only columns written
    as ``exp.Column``.
    ``value_domains`` defaults to the serving warehouse's declaration
    (``warehouse_db.serving_value_domains``); ``()`` checks nothing.
    """
    from CortexOS.sql_attempts import note_error, note_sql

    note_sql(sql)
    try:
        return _execute_sql(
            verified,
            sql,
            pool_id=pool_id,
            db_path=db_path,
            explain_gate=explain_gate,
            params=params,
            value_domains=value_domains,
        )
    except Exception as exc:
        note_error(str(exc))
        raise


#: DuckDB's default schema: what a bare table reference and a bare grant key name.
_DEFAULT_SCHEMA = "main"


def granted_column_names(verified: VerifiedManifest, *, db_path: Any = None) -> frozenset[str]:
    """Column names of the tables this grant names, folded as DuckDB compares them.

    Read from the warehouse catalog that ``execute_sql`` runs on, and resolved
    as the manifest's ``_grant_key`` resolves a reference: a grant key
    ``schema.table`` matches only that schema, and a bare key matches only the
    table in DuckDB's default schema ``main``. A same-named table in any other
    schema, or in another attached catalog, is a different relation and its
    columns are not granted. Empty when the catalog cannot be read: callers
    treat a name they cannot place as not granted.
    """
    from pathlib import Path

    from CortexOS.identifier_fold import fold_identifier

    wanted: set[tuple[str, str]] = set()
    for key in verified.row_predicates:
        parts = str(key).split(".")
        schema = fold_identifier(parts[-2]) if len(parts) > 1 else _DEFAULT_SCHEMA
        wanted.add((schema, fold_identifier(parts[-1])))
    if not wanted:
        return frozenset()
    path = warehouse_path(db_path) if db_path is not None else DEFAULT_DB
    if not Path(path).exists():
        return frozenset()
    try:
        con = get_connection(path, read_only=True)
        try:
            rows = con.execute(
                "SELECT table_schema, table_name, column_name FROM information_schema.columns "
                "WHERE table_catalog = current_database()"
            ).fetchall()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 - an unreadable catalog grants nothing
        return frozenset()
    out: set[str] = set()
    for schema, table, column in rows:
        if (fold_identifier(str(schema)), fold_identifier(str(table))) in wanted:
            out.add(fold_identifier(str(column)))
    return frozenset(out)


_ENGINE_BUILTINS: frozenset[str] | None = None


def engine_builtin_names() -> frozenset[str]:
    """Names of the engine's own functions and types, folded as DuckDB compares them.

    Read from DuckDB's catalog of internal entries on a database with no
    data, so a macro or type defined in a warehouse is never among them. Empty
    when the catalog cannot be read: callers then treat every function name as
    a name they cannot place. A successful read is kept for the process, since
    the built-ins of one engine build do not change.
    """
    global _ENGINE_BUILTINS
    if _ENGINE_BUILTINS is not None:
        return _ENGINE_BUILTINS
    from CortexOS.identifier_fold import fold_identifier

    try:
        con = get_connection(":memory:")
        try:
            rows = con.execute(
                "SELECT function_name FROM duckdb_functions() WHERE internal "
                "UNION SELECT type_name FROM duckdb_types() WHERE internal"
            ).fetchall()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 - an unreadable catalog names no built-in
        return frozenset()
    _ENGINE_BUILTINS = frozenset(fold_identifier(str(name)) for (name,) in rows if name)
    return _ENGINE_BUILTINS


class StatementDeadline:
    """Interrupts a DuckDB cursor once ``timeout_s`` has passed (#440).

    DuckDB 1.x and 2.x have no ``statement_timeout`` setting. A daemon thread
    waits for the deadline and then calls ``interrupt()`` every ``POLL_S``
    until the window is restarted or ``stop()`` is called: one interrupt sent
    between two statements is dropped by DuckDB, so a single one would let
    the next statement run unbounded. ``restart()`` gives the next statement
    its own window (an optional page count that runs out does not use up the
    served statement's time). Interrupts are sent under a lock that
    ``restart()`` also takes, so none lands after a restart. ``interrupt()``
    reaches only this cursor, not its siblings on the shared read-only
    instance. ``stop()`` joins the thread before the cursor is closed, so no
    interrupt outlives the call that armed it.
    """

    POLL_S = 0.05

    def __init__(self, con: Any, timeout_s: float) -> None:
        import threading

        self._con = con
        self._timeout_s = float(timeout_s)
        self._lock = threading.Lock()
        self._until = time.monotonic() + self._timeout_s
        self._done = threading.Event()
        self._wake = threading.Event()
        self.fired = False
        self._thread = threading.Thread(
            target=self._run, name="cortex-statement-deadline", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._done.is_set():
            with self._lock:
                remaining = self._until - time.monotonic()
                if remaining <= 0:
                    self.fired = True
                    try:
                        self._con.interrupt()
                    except Exception:  # noqa: BLE001 - a closed cursor has nothing to stop
                        pass
            self._wake.wait(remaining if remaining > 0 else self.POLL_S)
            self._wake.clear()

    def restart(self) -> None:
        """A fresh window for the next statement; ``fired`` is cleared."""
        with self._lock:
            self._until = time.monotonic() + self._timeout_s
            self.fired = False
        self._wake.set()

    def stop(self) -> None:
        self._done.set()
        self._wake.set()
        self._thread.join()


def statement_timeout(timeout_s: float) -> Exception:
    """The named refusal for a statement that ran past the pool's limit."""
    from CortexOS.dms.sql_validate_gate import SqlGateAbstain

    return SqlGateAbstain(
        f"statement exceeded the {timeout_s:g} s limit and was stopped",
        violations=["STATEMENT_TIMEOUT"],
    )


def _select_limit(sql: str) -> int | None:
    """Integer LIMIT of the outer SELECT, or None when it has no such limit."""
    import sqlglot
    from sqlglot import exp

    try:
        stmt = sqlglot.parse_one(sql, read="duckdb")
    except Exception:  # noqa: BLE001 - an unparsed statement has no page limit
        return None
    if not isinstance(stmt, exp.Select):
        return None
    limit = stmt.args.get("limit")
    if limit is None:
        return None
    try:
        return int(limit.expression.this)
    except (TypeError, ValueError, AttributeError):
        return None


def _bump_limit_suffix(sql: str, n: int) -> str | None:
    """The same SQL text with a trailing ``LIMIT n`` raised by one.

    Only the number changes, so the probe is the page the caller asked for
    plus one row. A limit that is not that trailing token is left alone.
    """
    if n < 0:
        return None
    suffix = f"LIMIT {n}"
    body = sql.rstrip()
    if not body.endswith(suffix):
        return None
    return body[: -len(suffix)] + f"LIMIT {n + 1}" + sql[len(body) :]


def _exec_sql(con: Any, sql: str, params: Sequence[Any] | None) -> Any:
    sql = bind_clock(sql)
    if params is not None:
        return con.execute(sql, params)
    return con.execute(sql)


def _stream_fetch(rel: Any, cap: int | None) -> tuple[list[dict[str, Any]], bool]:
    """Read the cursor. With ``cap``, stop after one extra row and drop it.

    The extra row is how a cut page is told from a page that already fits,
    without a ``COUNT(*)`` of the unlimited statement. ``cap`` is never left
    None on an unlimited listing: callers pass COMPUTE_CEILING so a cartesian
    product cannot fill memory.
    """
    columns = [d[0] for d in rel.description] if rel.description else []
    if cap is None:
        from CortexOS.dms.sql_guardrail import COMPUTE_CEILING

        cap = COMPUTE_CEILING
    rows: list[dict[str, Any]] = []
    while True:
        row = rel.fetchone()
        if row is None:
            return rows, False
        if len(rows) == cap:
            return rows, True
        rows.append(dict(zip(columns, row, strict=False)))


def _ceiling_abstain(n: int | None = None) -> Exception:
    from CortexOS.dms.sql_guardrail import (
        COMPUTE_CEILING,
        COMPUTE_CEILING_VIOLATION,
        ceiling_reconfirm_why,
    )
    from CortexOS.dms.sql_validate_gate import SqlGateAbstain

    token = (
        f"{COMPUTE_CEILING_VIOLATION}:{n}"
        if n is not None
        else f"{COMPUTE_CEILING_VIOLATION}:{COMPUTE_CEILING}+"
    )
    return SqlGateAbstain(ceiling_reconfirm_why(n), violations=[token])


def _probe_page(
    con: Any,
    original_sql: str,
    safe_sql: str,
    params: Sequence[Any] | None,
) -> tuple[bool, list[dict[str, Any]] | None, int | None]:
    """Stream the page.

    Returns ``(ok, rows, total)``. ``ok`` is false when the caller should
    count instead. ``rows`` is the page to serve when tie-break leaves the
    SQL unchanged. ``total`` is the real row count when the page fits, and
    ``limit + 1`` when it was cut (enough to know the limit dropped a row).
    """
    from CortexOS.dms.sql_guardrail import COMPUTE_CEILING, listing_exceeds_ceiling

    original_limit = _select_limit(original_sql)
    safe_limit = _select_limit(safe_sql)
    if original_limit != safe_limit:
        return False, None, None
    hit = listing_exceeds_ceiling(stmt_limit=original_limit, total=None)
    if hit:
        raise _ceiling_abstain(original_limit)
    if original_limit is None:
        rel = _exec_sql(con, safe_sql, params)
        rows, more = _stream_fetch(rel, COMPUTE_CEILING)
        if more:
            raise _ceiling_abstain()
        return True, rows, len(rows)
    if original_limit >= (1 << 62):
        return False, None, None
    probe_sql = _bump_limit_suffix(safe_sql, original_limit)
    if probe_sql is None:
        return False, None, None
    rel = _exec_sql(con, probe_sql, params)
    rows, more = _stream_fetch(rel, original_limit)
    if more:
        return True, rows, original_limit + 1
    return True, rows, len(rows)


def _execute_sql(
    verified: VerifiedManifest,
    sql: str,
    *,
    pool_id: str | None = None,
    db_path: Any = None,
    explain_gate: bool | None = None,
    params: Sequence[Any] | None = None,
    value_domains: Sequence[Any] | None = None,
) -> tuple[list[dict[str, Any]], float, float]:
    import os

    import duckdb

    from CortexOS.dms.sql_validate_gate import (
        SqlGateAbstain,
        explain_dry_run,
        redact_db_error,
    )
    from CortexOS.execution.stored_macros import refuse_stored_macros

    safe_sql = enforce_manifest(sql, verified)
    use_explain = (
        explain_gate
        if explain_gate is not None
        else os.environ.get("DMS_EXPLAIN_GATE", "1").lower() not in ("0", "false", "no")
    )
    pool = get_read_pool()
    pid = pool_id or verified.manifest.pool_id or pool.pool_id
    with pool.acquire(pool_id=pid) as queue_ms:
        started = time.perf_counter()
        path = warehouse_path(db_path) if db_path is not None else DEFAULT_DB
        con = get_connection(path, read_only=read_only_queries_enabled() or True)
        # #440: DuckDB has no statement_timeout setting. A deadline bounds each
        # stage of this call: EXPLAIN and the value-domain scan, the page count,
        # and the served statement each get the pool's limit. Past it the cursor
        # is interrupted until it stops; a timed-out stage that is not optional
        # refuses the call by name.
        timeout_s = pool.config.statement_timeout_s
        deadline = StatementDeadline(con, timeout_s) if timeout_s > 0 else None
        try:
            try:
                # Before EXPLAIN, the page count and the statement: all of them bind it.
                refuse_stored_macros(con, safe_sql)
                if use_explain:
                    ok, detail = explain_dry_run(con, safe_sql, params=params)
                    if not ok:
                        # The raw text quotes post-enforce SQL. It rides on raw_detail for the audit sink.
                        reason = redact_db_error(detail)
                        raise SqlGateAbstain(
                            f"EXPLAIN rejected SQL: {reason}",
                            violations=[f"EXPLAIN_FAILED:{reason}"],
                            raw_detail=detail,
                        )
                if value_domains is None:
                    from CortexOS.dms.warehouse_db import serving_value_domains

                    value_domains = serving_value_domains()
                if value_domains:
                    from CortexOS.dms.sql_validate_gate import LakeValueDomainStale
                    from CortexOS.ontology.value_domain import stale_columns, stale_reason

                    # Kept per read-only instance this cursor reads, never per path:
                    # a file renamed over the path is a later instance's to check.
                    # The scan ignores row predicates; see value_domain._drift_counts.
                    drift = stale_columns(
                        con, safe_sql, value_domains, instance=connection_instance(con)
                    )
                    if drift:
                        raise LakeValueDomainStale(
                            stale_reason(drift), codes=[item.code for item in drift]
                        )
                # Refusals above have returned. Tie a cut page, then fetch that
                # statement. The count stays on this connection: it is not a second
                # served ``execute_sql``. With CORTEX_SCALE_SUBMIT=1 the page is
                # streamed (one extra row) and the count runs only if that probe
                # cannot say whether the limit cut a row.
                from CortexOS.dms.sql_guardrail import (
                    COMPUTE_CEILING,
                    _unlimited,
                    apply_page_tiebreak,
                    ceiling_violation_count,
                    listing_exceeds_ceiling,
                    remember_served_page,
                )
                from CortexOS.dms.warehouse_db import load_semantic_layer
                from CortexOS.execution.scale_submit import enabled as scale_submit_enabled

                page_hit: list[dict[str, Any]] | None = None
                if scale_submit_enabled():
                    if deadline is not None:
                        deadline.restart()
                    try:
                        probed, page_hit, total = _probe_page(con, sql, safe_sql, params)
                    except SqlGateAbstain:
                        raise
                    except Exception:  # noqa: BLE001 - a failed probe falls back to the count
                        if deadline is not None and deadline.fired:
                            raise
                        probed, page_hit, total = False, None, None
                    if probed and deadline is not None and deadline.fired:
                        raise statement_timeout(timeout_s)
                    if not probed:
                        page_hit = None
                        if deadline is not None:
                            deadline.restart()
                        try:
                            counted = _exec_sql(
                                con,
                                "SELECT COUNT(*) FROM (" + _unlimited(safe_sql) + ") _page",
                                None,
                            ).fetchone()
                            total = int(counted[0]) if counted else None
                        except Exception:  # noqa: BLE001
                            total = None
                else:
                    if deadline is not None:
                        # The optional page count has its own window (#440).
                        deadline.restart()
                    try:
                        counted = _exec_sql(
                            con,
                            "SELECT COUNT(*) FROM (" + _unlimited(safe_sql) + ") _page",
                            None,
                        ).fetchone()
                        total = int(counted[0]) if counted else None
                    except Exception:  # noqa: BLE001
                        total = None
                if deadline is not None:
                    # A count that ran out is optional; what follows is not.
                    deadline.restart()
                stmt_limit = _select_limit(safe_sql)
                ceiling_hit = listing_exceeds_ceiling(
                    stmt_limit=stmt_limit,
                    total=total if stmt_limit is None else None,
                )
                if ceiling_hit:
                    raise _ceiling_abstain(ceiling_violation_count([ceiling_hit]))
                tied = apply_page_tiebreak(sql, load_semantic_layer(), total)
                remember_served_page(sql, tied)
                if tied != sql:
                    # The streamed order is not the tie-broken order. Read the page again.
                    page_hit = None
                    safe_sql = enforce_manifest(tied, verified)
                    refuse_stored_macros(con, safe_sql)
                    if use_explain:
                        ok, detail = explain_dry_run(con, safe_sql, params=params)
                        if not ok:
                            reason = redact_db_error(detail)
                            raise SqlGateAbstain(
                                f"EXPLAIN rejected SQL: {reason}",
                                violations=[f"EXPLAIN_FAILED:{reason}"],
                                raw_detail=detail,
                            )
                    if value_domains:
                        drift = stale_columns(
                            con, safe_sql, value_domains, instance=connection_instance(con)
                        )
                        if drift:
                            raise LakeValueDomainStale(
                                stale_reason(drift), codes=[item.code for item in drift]
                            )
                if page_hit is not None:
                    rows = page_hit
                else:
                    if deadline is not None:
                        # The served statement has its own window too.
                        deadline.restart()
                    try:
                        rel = _exec_sql(con, safe_sql, params)
                        cap = stmt_limit if stmt_limit is not None else COMPUTE_CEILING
                        rows, more = _stream_fetch(rel, cap)
                    except duckdb.Error as exc:
                        # Same class, redacted text: a run-time error quotes post-enforce SQL
                        # too. The raw text rides on raw_detail (and __cause__) for the
                        # audit/journal sink only.
                        raise _redacted_db_error(exc, redact_db_error(exc)) from exc
                    if stmt_limit is None and more:
                        raise _ceiling_abstain()
            except Exception as exc:
                if deadline is not None and deadline.fired:
                    raise statement_timeout(timeout_s) from exc
                raise
            if deadline is not None and deadline.fired:
                # Finished between two interrupts: still past the limit, still refused.
                raise statement_timeout(timeout_s)
        finally:
            if deadline is not None:
                deadline.stop()
            con.close()
        exec_ms = (time.perf_counter() - started) * 1000.0
    return rows, float(queue_ms), exec_ms


def execute_count(
    verified: VerifiedManifest,
    sql: str,
    *,
    pool_id: str | None = None,
    db_path: Any = None,
) -> int | None:
    """COUNT(*) over LIMIT/ORDER-stripped SQL, through ``enforce_manifest`` once.

    Pass the same pre-enforce SQL used for the listing query (not already
    rewritten SQL) so predicates are injected exactly once on the count path.
    """
    import sqlglot

    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
        tree.set("limit", None)
        tree.set("order", None)
        inner = tree.sql(dialect="duckdb")
        count_sql = f"SELECT COUNT(*) AS n FROM ({inner}) _t"
        # The private runner, not ``execute_sql``. A page count is not a served
        # statement: the execute-spy must-fails lock the one statement that is.
        # Callers invoke this only after every refusal check, immediately
        # before that statement.
        rows, _, _ = _execute_sql(
            verified, count_sql, pool_id=pool_id, db_path=db_path
        )
        if not rows:
            return None
        return int(next(iter(rows[0].values())))
    except Exception:  # noqa: BLE001
        return None


__all__ = [
    "SQL_GATE_ABSTAIN",
    "SQL_RUNTIME_ERROR",
    "PoolMismatch",
    "PoolRequired",
    "SqlRequired",
    "engine_builtin_names",
    "execute_count",
    "execute_sql",
    "get_verifier",
    "granted_column_names",
    "refresh_jwks",
    "set_verifier_for_tests",
    "submit_request",
    "verify_and_check_pool",
]
