"""Postgres bootstrap: async engine + DDL from ``node_executions.sql``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

#: Opening or closing delimiter of a dollar-quoted body: ``$$`` or ``$tag$``.
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$")


def migration_sql_paths() -> list[Path]:
    root = Path(__file__).resolve().parent / "sql"
    paths = sorted(root.glob("*.sql"))
    return [p for p in paths if p.is_file()]


def split_sql_migration_script(script: str) -> list[str]:
    """Split a Postgres DDL file into executable statements.

    A ``;`` ends a statement only outside a single-quoted string and outside a
    dollar-quoted body (``$$ ... $$`` or ``$tag$ ... $tag$``), so a ``DO`` block
    stays one statement.
    """
    lines: list[str] = []
    for line in script.splitlines():
        s = line.strip()
        if not s or s.startswith("--"):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    statements: list[str] = []
    buf: list[str] = []
    in_single = False
    dollar_tag: str | None = None
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if dollar_tag is not None:
            if cleaned.startswith(dollar_tag, i):
                buf.append(dollar_tag)
                i += len(dollar_tag)
                dollar_tag = None
            else:
                buf.append(ch)
                i += 1
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and cleaned[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if ch == "'":
            in_single = True
        elif ch == "$":
            m = _DOLLAR_TAG.match(cleaned, i)
            if m:
                dollar_tag = m.group(0)
                buf.append(dollar_tag)
                i = m.end()
                continue
        elif ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt + ";")
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail + ";")
    return statements


async def apply_node_executions_schema(conn: AsyncConnection) -> None:
    from sqlalchemy import text

    for path in migration_sql_paths():
        raw = path.read_text(encoding="utf-8")
        for stmt in split_sql_migration_script(raw):
            await conn.execute(text(stmt))


def create_async_engine_from_url(database_url: str, **kw: Any) -> AsyncEngine:
    """Build a SQLAlchemy async engine; normalizes ``postgres://`` to asyncpg dialect."""
    from sqlalchemy.ext.asyncio import create_async_engine

    url = _normalize_database_url(database_url.strip())
    return create_async_engine(url, pool_pre_ping=True, **kw)


def _normalize_database_url(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return database_url
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+asyncpg://", 1)
    raise ValueError(
        "DATABASE_URL must use postgresql://, postgres://, or postgresql+asyncpg:// "
        "(other drivers are unsupported for Cortex async Postgres)."
    )


async def init_database_engine(database_url: str | None) -> AsyncEngine | None:
    """
    Create engine and apply bundled migrations.

    Returns ``None`` when ``database_url`` is empty so callers can degrade to an
    in-memory ledger without failing startup.
    """
    if not database_url or not database_url.strip():
        return None

    engine = create_async_engine_from_url(database_url)
    async with engine.begin() as conn:
        await apply_node_executions_schema(conn)
    return engine


async def dispose_engine(engine: AsyncEngine | None) -> None:
    if engine is not None:
        await engine.dispose()
