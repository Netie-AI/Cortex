"""Execute a dispatch plan: run waves under a concurrency cap, merge one answer.

``dispatch.py`` plans only. This module is the run path: it asks
``plan_for_run`` for waves up to the teammate seat ceiling, awaits each wave
as a batch (never wider than ``max_parallel``), then joins every item's
output into one answer the Manager can return.

It is not a second DAG. Governed work still goes through ``dag_runner`` +
manifest + ledger. A refusal from the planner is returned as ``DENIED:``.

``web_fetch`` and ``run_tests`` live here so the runtime has one place to
call after the approval gate. Both are off until that gate says ALLOW.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from CortexOS.crew.dispatch import (
    WorkItem,
    plan_for_run,
)
from CortexOS.crew.shell import GATE_METACHARACTERS
from CortexOS.integrations.harness import secrets as harness_secrets

RunWorker = Callable[[WorkItem], Awaitable[str]]
FetchFn = Callable[..., dict[str, Any]]
PytestRunner = Callable[..., subprocess.CompletedProcess[str]]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PYTEST_PATH_MAX = 256


class HarnessRefused(ValueError):
    """A gated tool or a wave run was refused with a named reason."""


@dataclass(frozen=True)
class ItemResult:
    """One item after it actually ran."""

    id: str
    wave: int
    ok: bool
    output: str
    started: float
    ended: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "wave": self.wave,
            "ok": self.ok,
            "output": self.output,
            "started": self.started,
            "ended": self.ended,
        }


@dataclass(frozen=True)
class WaveTiming:
    """Wall clock for one executed wave. Used to prove waves were real."""

    index: int
    started: float
    ended: float
    ids: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "started": self.started,
            "ended": self.ended,
            "ids": list(self.ids),
        }


@dataclass(frozen=True)
class WaveRun:
    """Executed waves plus the one merged answer."""

    max_parallel: int
    waves_run: int
    results: tuple[ItemResult, ...]
    timings: tuple[WaveTiming, ...]
    answer: str

    @property
    def item_count(self) -> int:
        return len(self.results)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "wave_run",
            "max_parallel": self.max_parallel,
            "waves_run": self.waves_run,
            "item_count": self.item_count,
            "answer": self.answer,
            "results": [r.as_dict() for r in self.results],
            "timings": [t.as_dict() for t in self.timings],
        }

    def render(self) -> str:
        head = (
            f"ran {self.item_count} item(s) in {self.waves_run} wave(s),"
            f" cap {self.max_parallel}"
        )
        if not self.answer:
            return head
        return head + "\n" + self.answer


def merge_answer(results: Sequence[ItemResult]) -> str:
    """One answer from every item, in plan order. Empty run is named."""
    if not results:
        return "(no tasks ran)"
    return "\n".join(f"{row.id}: {row.output}" for row in results)


async def run_waves(
    items: Sequence[WorkItem],
    *,
    max_parallel: int,
    worker: RunWorker,
) -> WaveRun:
    """Run ``items`` in waves no wider than ``max_parallel``.

    Each wave is ``asyncio.gather``'d and must finish before the next starts.
    That is a real barrier, not a semaphore that happens to look like waves
    when every task takes the same time.
    """
    built = plan_for_run(tuple(items), max_parallel=max_parallel)
    by_id = {item.id: item for item in items}
    results: list[ItemResult] = []
    timings: list[WaveTiming] = []

    for wave in built.waves:

        async def _one(placement: Any, *, wave_index: int = wave.index) -> ItemResult:
            item = by_id[placement.id]
            started = time.perf_counter()
            try:
                output = await worker(item)
                ok = True
            except Exception as exc:  # noqa: BLE001 - one item must not abort the wave
                output = f"ERROR: {type(exc).__name__}: {exc}"
                ok = False
            return ItemResult(
                id=item.id,
                wave=wave_index,
                ok=ok,
                output=str(output),
                started=started,
                ended=time.perf_counter(),
            )

        started = time.perf_counter()
        batch = await asyncio.gather(*[_one(placement) for placement in wave.placements])
        timings.append(
            WaveTiming(
                index=wave.index,
                started=started,
                ended=time.perf_counter(),
                ids=wave.ids,
            )
        )
        results.extend(batch)

    return WaveRun(
        max_parallel=built.max_parallel,
        waves_run=len(built.waves),
        results=tuple(results),
        timings=tuple(timings),
        answer=merge_answer(results),
    )


def _not_ours(url: str) -> str:
    """In a company's own copy an address goes by the same look as every other one (``web_find.look``). ``web_read`` is the tool that can ask."""
    from CortexOS.crew import bots, web_find

    if not bots.customer_mode():
        return ""
    try:
        _, hits = web_find.look("page", (url or "").strip())
    except web_find.WebError as exc:
        return f"DENIED: {exc}"
    kinds = " and ".join(dict.fromkeys(web_find.KINDS[h["kind"]] for h in hits))
    return f"DENIED: this address holds {kinds}, so it was not opened. Use web_read, which asks the person first." if hits else ""


def web_fetch(
    url: str,
    *,
    fetch_fn: FetchFn | None = None,
    max_chars: int = 12000,
) -> str:
    """Fetch one public http(s) URL. SSRF guard is not a model argument."""
    from CortexOS.execution.web_tools import fetch as default_fetch

    if no := _not_ours(url):
        return no
    fn = fetch_fn or default_fetch
    blob = fn(url=(url or "").strip(), max_chars=max_chars, public_only=True)
    if not isinstance(blob, dict):
        return str(blob)
    if not blob.get("ok"):
        err = str(blob.get("error") or "fetch failed")
        target = str(blob.get("url") or url)
        return f"DENIED: {err} ({target})"
    title = str(blob.get("title") or "").strip()
    text = str(blob.get("text") or "").strip()
    if title and text:
        return f"{title}\n{text}"
    return title or text or "(empty page)"


def pytest_argv(path: str) -> list[str]:
    """Build a pytest argv. Only a relative path under tests/ is accepted."""
    raw = (path or "").strip()
    if not raw:
        raise HarnessRefused("run_tests needs a path under tests/")
    if len(raw) > _PYTEST_PATH_MAX:
        raise HarnessRefused(
            f"run_tests path is {len(raw)} chars; at most {_PYTEST_PATH_MAX}"
        )
    for index, char in enumerate(raw):
        if char in GATE_METACHARACTERS or char == "\\":
            raise HarnessRefused(
                f"run_tests path has a refused character {char!r} at index {index}"
            )
    posix = raw.replace("\\", "/")
    if posix.startswith("/") or posix.startswith("~"):
        raise HarnessRefused("run_tests path must be relative and under tests/")
    parts = Path(posix).parts
    if ".." in parts:
        raise HarnessRefused("run_tests path must not contain '..'")
    if parts[0] != "tests":
        raise HarnessRefused("run_tests path must stay under tests/")
    return [sys.executable, "-m", "pytest", posix, "-q", "--tb=line"]


def run_tests(
    path: str,
    *,
    runner: PytestRunner | None = None,
    timeout: float = 60.0,
    cwd: Path | None = None,
) -> str:
    """Run pytest on one path under tests/. Env is scrubbed of provider secrets."""
    try:
        argv = pytest_argv(path)
    except HarnessRefused as exc:
        return f"DENIED: {exc}"
    root = cwd or _REPO_ROOT
    env = harness_secrets.scrub(os.environ)
    fn = runner or _run_pytest
    try:
        completed = fn(argv, cwd=str(root), env=env, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - named refusal, not a crash
        return f"DENIED: run_tests failed ({type(exc).__name__}: {exc})"
    stdout = str(getattr(completed, "stdout", "") or "")[:8000].strip()
    stderr = str(getattr(completed, "stderr", "") or "")[:2000].strip()
    code = int(getattr(completed, "returncode", 1) or 0)
    bits = [f"exit {code}"]
    if stdout:
        bits.append(stdout)
    if stderr:
        bits.append(stderr)
    return "\n".join(bits)


def _run_pytest(
    argv: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - argv is built by pytest_argv
        argv,
        cwd=cwd,
        env=env,
        timeout=timeout,
        capture_output=True,
        text=True,
    )
