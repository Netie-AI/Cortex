"""Crew stays plane 4: an app over the engine, never a second Cortex.

NETIE.md forbids "a second Cortex under any name" and PRODUCT_ROLES says Crew is
not a third orchestrator (no LangGraph). CLAUDE.md section 1 keeps ``packs.*`` out of
``CortexOS/**`` and ``duckdb`` under ``CortexOS/execution/`` only. These tests pin
that for ``CortexOS/crew/`` so a later change cannot quietly turn Crew into an engine:

1. the Crew FastAPI app exposes no run, goal, DAG, plan-execution or ledger-write route;
2. no Crew module imports ``packs``, ``langgraph`` or the engine DAG runner;
3. no Crew module imports ``duckdb``;
4. each checker is proven to bite on a planted route or module.

The import scan parses source with ``ast`` and walks every node, so imports inside
functions count. It is not a text regex: Crew source mentions ``langgraph`` and
``packs/`` in strings and docstrings, and those are not imports.

Scope is direct imports. A transitive check is not asserted here because it fails on
``main`` today (crew.insights -> crew.cot_climb -> execution.gen_cfsm ->
execution.dag_runner); that is reported as a finding on the PR, not hidden.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI

from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeLLM

REPO_ROOT = Path(__file__).resolve().parents[2]
CREW_DIR = REPO_ROOT / "CortexOS" / "crew"
CREW_PACKAGE = "CortexOS.crew"

# Engine-only modules Crew must not import. Prefix match on a dotted boundary.
FORBIDDEN_ENGINE_IMPORTS: tuple[str, ...] = (
    "packs",  # CLAUDE.md section 1: CortexOS/** never imports packs.*
    "langgraph",  # PRODUCT_ROLES: no LangGraph, not a third orchestrator
    "CortexOS.execution.dag_runner",  # the engine DAG runner
    "CortexOS.execution.workflow_runner",  # templates -> DAG phases on top of it
    "CortexOS.api.dag_run",  # the engine's POST /run DAG route
)
FORBIDDEN_DB_IMPORTS: tuple[str, ...] = ("duckdb",)  # CLAUDE.md: only CortexOS/execution/

# Engine entry points by leading path segments: POST /run is the engine DAG route.
FORBIDDEN_ROUTE_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("run",),
    ("v1", "run"),
    ("v1", "runs"),
    ("v1", "goal"),
    ("v1", "goals"),
)
# Any path token here means DAG or plan execution.
PLAN_EXEC_TOKENS = frozenset(
    {"dag", "dags", "plan", "plans", "execute", "execution", "executions", "workflow", "workflows"}
)
LEDGER_TOKENS = frozenset({"ledger", "ledgers"})
AUDIT_TOKENS = frozenset({"audit", "audits"})
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


# --- import checker -------------------------------------------------------------


def _module_name(path: Path, root: Path, package: str) -> str:
    rel = path.relative_to(root).with_suffix("")
    parts = [p for p in rel.parts if p != "__init__"]
    return ".".join([package, *parts])


def _resolve_relative(module: str | None, level: int, current: str, is_pkg: bool) -> str:
    base = current.split(".")
    if not is_pkg:
        base = base[:-1]
    if level > 1:
        base = base[: len(base) - (level - 1)]
    return ".".join([*base, module] if module else base)


def imported_modules(source: str, current: str = "", is_pkg: bool = False) -> set[str]:
    """Every module a source file imports, anywhere in the file.

    ``from X import y`` yields both ``X`` and ``X.y`` because ``y`` may be a
    submodule (``from CortexOS.execution import dag_runner``). Literal-string
    ``importlib.import_module`` / ``__import__`` calls count as imports too.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = _resolve_relative(node.module, node.level, current, is_pkg)
            else:
                base = node.module or ""
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names if alias.name != "*")
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in {"import_module", "__import__"} and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.add(arg.value)
    return found


def _matches(name: str, prefixes: Iterable[str]) -> str | None:
    for prefix in prefixes:
        if name == prefix or name.startswith(prefix + "."):
            return prefix
    return None


def scan_package(root: Path, package: str, forbidden: Iterable[str]) -> list[str]:
    """``file: module`` for every forbidden import under ``root``."""
    forbidden = tuple(forbidden)
    hits: list[str] = []
    for path in sorted(root.rglob("*.py")):
        current = _module_name(path, root, package)
        names = imported_modules(
            path.read_text(encoding="utf-8"), current, path.name == "__init__.py"
        )
        for name in sorted(names):
            if _matches(name, forbidden):
                hits.append(f"{path.relative_to(root).as_posix()}: {name}")
    return hits


# --- route checker --------------------------------------------------------------


def _norm(path: str) -> str:
    """``/{ticket_id:path}`` -> ``/{ticket_id}`` so walked and OpenAPI paths agree."""
    return "/".join(
        seg.split(":", 1)[0] + "}" if seg.startswith("{") and ":" in seg else seg
        for seg in path.split("/")
    )


def walk_routes(routes: Iterable[Any], prefix: str = "") -> Iterator[tuple[frozenset[str], str]]:
    """Every (methods, path) the app serves, descending into included routers and mounts.

    FastAPI keeps ``include_router`` children behind an internal wrapper with
    ``original_router`` / ``include_context``; mounts expose ``routes``. A route with
    no methods (a websocket) is reported as ``WS`` so it is still checked.
    """
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            ctx = getattr(route, "include_context", None)
            yield from walk_routes(original.routes, prefix + getattr(ctx, "prefix", ""))
            continue
        path = getattr(route, "path", None)
        if path is None:
            continue
        children = getattr(route, "routes", None)
        if children is not None and not getattr(route, "methods", None):
            yield frozenset({"MOUNT"}), _norm(prefix + path)
            yield from walk_routes(children, prefix + path)
            continue
        methods = getattr(route, "methods", None) or {"WS"}
        yield frozenset(m.upper() for m in methods), _norm(prefix + path)


def _tokens(segment: str) -> set[str]:
    out = {segment.lower()}
    for sep in ("-", "_", "."):
        out = {piece for tok in out for piece in tok.split(sep)}
    return {t for t in out if t}


def forbidden_route(methods: frozenset[str], path: str) -> str | None:
    """Why this route would make Crew an engine, or None."""
    segments = [s for s in path.split("/") if s]
    for entry in FORBIDDEN_ROUTE_PREFIXES:
        if tuple(segments[: len(entry)]) == entry:
            return "engine entry point /" + "/".join(entry)
    for seg in segments:
        if seg.startswith("{"):
            continue
        toks = _tokens(seg)
        if toks & PLAN_EXEC_TOKENS:
            return f"DAG or plan-execution segment {seg!r}"
        if toks & LEDGER_TOKENS:
            return f"ledger segment {seg!r}"
        if toks & AUDIT_TOKENS and methods & WRITE_METHODS:
            return f"write to audit segment {seg!r}"
    return None


def scan_routes(app: Any) -> list[str]:
    return [
        f"{','.join(sorted(m))} {p}: {why}"
        for m, p in walk_routes(app.routes)
        if (why := forbidden_route(m, p))
    ]


# --- the real Crew app ----------------------------------------------------------


@pytest.fixture()
def crew_app(settings: Any, crew_env: None) -> FastAPI:
    return create_app(settings, llm_chat=FakeLLM())


def test_route_walk_sees_every_crew_route(crew_app: FastAPI) -> None:
    """Guard against a vacuous pass: the walk must see what the app serves."""
    walked = {p for _, p in walk_routes(crew_app.routes)}
    schema_paths = {_norm(p) for p in crew_app.openapi()["paths"]}
    assert schema_paths, "Crew OpenAPI lists no paths"
    assert schema_paths <= walked, sorted(schema_paths - walked)
    # Routes from the /crew router and from the app itself, both reached.
    assert {"/crew/health", "/crew/spaces", "/v1/belt"} <= walked
    assert len(walked) >= 50, len(walked)


def test_crew_app_exposes_no_engine_route(crew_app: FastAPI) -> None:
    hits = scan_routes(crew_app)
    assert hits == [], "Crew serves engine routes:\n" + "\n".join(hits)
    walked = {p for _, p in walk_routes(crew_app.routes)}
    for path in ("/run", "/v1/run", "/v1/goal"):
        assert path not in walked


def test_crew_imports_no_packs_langgraph_or_dag_runner() -> None:
    assert sorted(CREW_DIR.rglob("*.py")), "no Crew modules found to scan"
    hits = scan_package(CREW_DIR, CREW_PACKAGE, FORBIDDEN_ENGINE_IMPORTS)
    assert hits == [], "Crew imports engine-only modules:\n" + "\n".join(hits)


def test_crew_imports_no_duckdb() -> None:
    hits = scan_package(CREW_DIR, CREW_PACKAGE, FORBIDDEN_DB_IMPORTS)
    assert hits == [], "duckdb outside CortexOS/execution/:\n" + "\n".join(hits)


def test_import_scan_reads_the_real_crew_source() -> None:
    """The scan is live: it sees a known function-level engine import in server.py."""
    server = CREW_DIR / "server.py"
    names = imported_modules(server.read_text(encoding="utf-8"), "CortexOS.crew.server")
    assert "fastapi" in names
    assert "CortexOS.integrations.freeroute" in names


# --- the checkers bite ------------------------------------------------------------


def _noop() -> dict[str, bool]:
    return {"ok": True}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/run"),
        ("POST", "/v1/run"),
        ("POST", "/v1/runs/{run_id}"),
        ("POST", "/v1/goal"),
        ("GET", "/v1/goals"),
        ("POST", "/crew/dag"),
        ("POST", "/crew/dags/{dag_id}/start"),
        ("POST", "/crew/plan-execute"),
        ("POST", "/crew/execute_plan"),
        ("POST", "/crew/workflows"),
        ("POST", "/crew/ledger/append"),
        ("GET", "/crew/ledger"),
        ("POST", "/crew/audit"),
        ("PUT", "/crew/appshell/audit"),
    ],
)
def test_route_check_flags_planted_route(method: str, path: str) -> None:
    app = FastAPI()
    app.add_api_route("/crew/health", _noop, methods=["GET"])
    if path.startswith("/crew/"):
        # Plant it behind a nested include_router, the way Crew wires /crew.
        inner = APIRouter(prefix="/inner")
        inner.add_api_route(path[len("/crew") :], _noop, methods=[method])
        outer = APIRouter(prefix="/crew")
        outer.include_router(inner)
        app.include_router(outer)
        planted = "/crew/inner" + path[len("/crew") :]
    else:
        app.add_api_route(path, _noop, methods=[method])
        planted = path
    hits = scan_routes(app)
    assert len(hits) == 1, hits
    assert hits[0].startswith(f"{method} {planted}:"), hits


def test_route_check_passes_clean_app_and_crew_lookalikes() -> None:
    """Crew's own names that look close must not trip the check."""
    app = FastAPI()
    router = APIRouter(prefix="/crew")
    for method, path in [
        ("GET", "/health"),
        ("POST", "/runs/{run_id}/cancel"),
        ("GET", "/runtime"),
        ("POST", "/liberty/predict-goal"),
        ("GET", "/appshell/audit"),
    ]:
        router.add_api_route(path, _noop, methods=[method])
    app.include_router(router)
    app.add_api_route("/v1/belt", _noop, methods=["GET"])
    assert scan_routes(app) == []


_PLANTED_MODULES: dict[str, tuple[str, str]] = {
    "packs_plain.py": ("import packs.dms.audit\n", "packs.dms.audit"),
    "packs_from.py": ("from packs import dms\n", "packs"),
    "langgraph_deferred.py": (
        "def build():\n    from langgraph.graph import StateGraph\n    return StateGraph\n",
        "langgraph.graph",
    ),
    "dag_from_pkg.py": (
        "from CortexOS.execution import dag_runner\n",
        "CortexOS.execution.dag_runner",
    ),
    "dag_symbol.py": (
        "from CortexOS.execution.dag_runner import run_dag\n",
        "CortexOS.execution.dag_runner",
    ),
    "workflow.py": (
        "import CortexOS.execution.workflow_runner as wr\n",
        "CortexOS.execution.workflow_runner",
    ),
    "api_dag.py": ("from CortexOS.api.dag_run import RunDAGRequest\n", "CortexOS.api.dag_run"),
    "dynamic.py": (
        "import importlib\n\ndef f():\n    return importlib.import_module('langgraph')\n",
        "langgraph",
    ),
    "sub/relative.py": ("from ...execution import dag_runner\n", "CortexOS.execution.dag_runner"),
}


def _plant(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "CortexOS" / "crew"
    for rel, body in {"__init__.py": "", **files}.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.parent != root and not (target.parent / "__init__.py").exists():
            (target.parent / "__init__.py").write_text("", encoding="utf-8")
        target.write_text(body, encoding="utf-8")
    return root


@pytest.mark.parametrize("filename", sorted(_PLANTED_MODULES))
def test_import_check_flags_planted_module(tmp_path: Path, filename: str) -> None:
    body, expected = _PLANTED_MODULES[filename]
    root = _plant(tmp_path, {filename: body})
    hits = scan_package(root, CREW_PACKAGE, FORBIDDEN_ENGINE_IMPORTS)
    assert f"{filename}: {expected}" in hits, hits


@pytest.mark.parametrize(
    "body",
    [
        "import duckdb\n",
        "def f():\n    import duckdb\n    return duckdb\n",
        "from duckdb import connect\n",
        "def f():\n    return __import__('duckdb')\n",
    ],
)
def test_duckdb_check_flags_planted_module(tmp_path: Path, body: str) -> None:
    root = _plant(tmp_path, {"db.py": body})
    hits = scan_package(root, CREW_PACKAGE, FORBIDDEN_DB_IMPORTS)
    assert hits and all(h.startswith("db.py: duckdb") for h in hits), hits


def test_import_check_ignores_mentions_that_are_not_imports(tmp_path: Path) -> None:
    """Strings, comments and lookalike names are not imports; a regex would flag them."""
    root = _plant(
        tmp_path,
        {
            "clean.py": (
                '"""See packs/dms/semantic and langgraph; import duckdb is engine-only."""\n'
                "# import duckdb\n"
                "import packaging\n"
                "from CortexOS.execution import seeker\n"
                "from CortexOS.crew.board import ensure_skill_packs\n"
                "CHOICES = {'langgraph': False}\n"
            )
        },
    )
    assert scan_package(root, CREW_PACKAGE, FORBIDDEN_ENGINE_IMPORTS) == []
    assert scan_package(root, CREW_PACKAGE, FORBIDDEN_DB_IMPORTS) == []
