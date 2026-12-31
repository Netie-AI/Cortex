"""Refuse a statement that reaches a macro stored in the lake.

``enforce_manifest`` reads the statement. A macro's body is in the database file:
``SELECT m()`` names no table, and DuckDB then runs whatever ``m`` was defined as,
under no grant and no row predicate. DuckDB also lets a stored macro take a
built-in's name, and operators and special forms call built-ins without writing
the name (``x[1]``, ``EXTRACT``), so a macro that hides one can be reached by a
statement that shows no call at all. Both are refused, before anything runs.

Read from the connection that will run the statement. A verdict is kept only for
a read-only instance, whose file cannot change while it is open.
"""

from __future__ import annotations

from typing import Any

from CortexOS.execution.manifest import SqlNotAnalyzable
from CortexOS.execution.warehouse import connection_instance
from CortexOS.identifier_fold import fold_identifier

_KEEP = 32
_SEEN: dict[tuple[str, int], frozenset[str]] = {}


def stored_macros(con: Any) -> frozenset[str]:
    """Folded names of the macros the database files on ``con`` define."""
    instance = connection_instance(con)
    if instance is not None and instance in _SEEN:
        return _SEEN[instance]
    rows = con.execute(
        "SELECT DISTINCT function_name FROM duckdb_functions() "
        "WHERE NOT internal AND function_type IN ('macro', 'table_macro')"
    ).fetchall()
    names = frozenset(fold_identifier(str(name)) for (name,) in rows)
    if instance is not None:
        if len(_SEEN) >= _KEEP:
            _SEEN.pop(next(iter(_SEEN)), None)
        _SEEN[instance] = names
    return names


def refuse_stored_macros(con: Any, sql: str) -> None:
    """Raise :class:`SqlNotAnalyzable` when ``sql`` can reach a stored macro on ``con``."""
    names = stored_macros(con)
    if not names:
        return
    from sqlglot.dialects.duckdb import DuckDB
    from sqlglot.tokens import TokenType

    from CortexOS.execution.submit import engine_builtin_names

    builtins = engine_builtin_names()
    if not builtins or names & builtins:
        raise SqlNotAnalyzable(
            "a macro stored in this database hides a built-in function; "
            "nothing is run here until it is dropped"
        )
    tokens = DuckDB().tokenize(sql)
    for token, after in zip(tokens, tokens[1:], strict=False):
        if after.token_type is TokenType.L_PAREN and fold_identifier(token.text) in names:
            raise SqlNotAnalyzable(
                "the statement calls a macro stored in this database; "
                "what it reads cannot be checked against the manifest"
            )


__all__ = ["refuse_stored_macros", "stored_macros"]
