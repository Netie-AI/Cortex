"""Drives one task through Crew's HTTP API, as a user's browser would.

When is a run finished? The one signal the server sends only after the run is
closed and its teammates are stopped is the SSE ``run`` event whose status is
done, failed or cancelled. So that is the signal used, with the listener
attached before the message is posted.

That event is not stored, so it can be lost (a dropped stream, or a ``resync``
after a full queue). The fallback is stored state: the message list holds this
run's answer or its failure note, and no agent is active, and that stays true
for a settle period. The period is short once the stream is known to have lost
something, and longer than the server's 30 s teammate grace otherwise.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from bench.crew_tasks.core import ERROR, TIMEOUT, Result, Task, classify

FINAL = frozenset({"done", "failed", "cancelled"})
STOPPED_SHORT = "(stopped without a final answer"
FAILED_NOTES = ("Run failed:", "Run crashed:")
PAGE = 500  # the server returns at most this many messages per call


@dataclass(frozen=True)
class Timing:
    poll_s: float = 1.0
    settle_lossy_s: float = 3.0
    settle_s: float = 40.0
    connect_s: float = 5.0


@dataclass
class TaskReport:
    id: str
    outcome: str = ERROR
    seconds: float = 0.0
    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reason: str = ""
    completion: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    approvals: list[str] = field(default_factory=list)
    teammates: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)


class RunError(Exception):
    """The product did not finish the job: no answer to score."""


class RunWatch:
    """Terminal ``run`` events of one space, kept from a live SSE stream."""

    def __init__(self, http: httpx.AsyncClient, space: str) -> None:
        self._http, self._space = http, space
        self.finished: dict[str, str] = {}
        self.stats: dict[str, dict[str, Any]] = {}
        self.connected = asyncio.Event()
        self.changed = asyncio.Event()
        self.lossy = False

    async def listen(self) -> None:
        while True:
            with contextlib.suppress(httpx.HTTPError, httpx.StreamError):
                await self._stream()
            self.lossy = True
            await asyncio.sleep(0.5)

    async def _stream(self) -> None:
        # The server pings every 25 s, so a silent minute means a dead stream.
        limits = httpx.Timeout(10.0, read=60.0)
        url = f"/crew/spaces/{self._space}/events"
        async with self._http.stream("GET", url, timeout=limits) as response:
            response.raise_for_status()
            event = ""
            async for line in response.aiter_lines():
                if line.startswith(":"):
                    self.connected.set()
                elif line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    self._take(event, line[5:])

    def _take(self, event: str, raw: str) -> None:
        if event == "resync":
            self.lossy = True
        if event != "run":
            return
        try:
            data = json.loads(raw)
        except ValueError:
            return
        run_id = str(data.get("run_id") or "")
        self.stats[run_id] = data.get("stats") or {}
        if data.get("status") in FINAL:
            self.finished[run_id] = data["status"]
            self.changed.set()


class CrewClient:
    def __init__(self, base: str, timing: Timing | None = None) -> None:
        self.timing = timing or Timing()
        # trust_env off: a proxy setting must not carry a loopback call away.
        self._http = httpx.AsyncClient(base_url=base.rstrip("/"), timeout=30.0, trust_env=False)
        self._mine: set[str] = set()

    async def close(self) -> None:
        for bot in list(self._mine):
            await self.delete_bot(bot)
        await self._http.aclose()

    async def _json(self, method: str, path: str, **kw: Any) -> Any:
        response = await self._http.request(method, f"/crew{path}", **kw)
        if response.is_error:
            raise RunError(f"{method} {path.split('?')[0]} returned {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise RunError(f"{method} {path} did not return JSON") from exc

    async def health(self) -> dict[str, Any]:
        return dict(await self._json("GET", "/health"))

    async def check_bots_api(self) -> None:
        """An older server has no /bots. Say so once, not as 20 task errors."""
        await self._json("GET", "/bots")

    async def create_bot(self, name: str) -> str:
        made = await self._json("POST", "/bots", json={"name": name})
        bot = str(made["id"])
        self._mine.add(bot)
        return bot

    async def delete_bot(self, bot: str) -> None:
        """Only ever called for ids this client created."""
        if bot not in self._mine:
            raise ValueError("refusing to delete a bot this run did not create")
        with contextlib.suppress(httpx.HTTPError):
            response = await self._http.delete(f"/crew/bots/{bot}")
            if response.is_success or response.status_code == 404:
                self._mine.discard(bot)

    @property
    def left_behind(self) -> set[str]:
        return set(self._mine)

    async def _messages(self, bot: str, after: int = 0) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            page = await self._json("GET", f"/spaces/{bot}/messages", params={"after": after})
            out += page
            if len(page) < PAGE:
                return out
            after = int(page[-1]["seq"])

    async def _files(self, bot: str) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        for row in await self._json("GET", f"/bots/{bot}/files"):
            path = str(row["path"])
            response = await self._http.get(f"/crew/bots/{bot}/file", params={"path": path})
            if response.is_error:
                raise RunError(f"could not download {path}: {response.status_code}")
            out[path] = response.content
        return out

    async def _deny_waiting(self, bot: str, confirms: dict[str, dict[str, Any]]) -> None:
        """The operator of this bench says no to everything, always."""
        for row in await self._json("GET", "/confirms", params={"space_id": bot}):
            done = await self._json("POST", f"/confirms/{row['id']}", json={"approved": False})
            status = str((done.get("confirm") or {}).get("status") or "denied")
            confirms[row["id"]] = {"tool": row.get("tool"), "status": status}

    async def _settled(self, bot: str, run_id: str, after: int) -> bool:
        rows = await self._messages(bot, after)
        ended = any(
            (m["role"] == "assistant" and (m.get("meta") or {}).get("run_id") == run_id)
            or (m["role"] == "system" and str(m["content"]).startswith(FAILED_NOTES))
            for m in rows
        )
        if not ended:
            return False
        agents = await self._json("GET", f"/spaces/{bot}/agents")
        return not any(a.get("status") == "active" for a in agents)

    async def _wait(
        self, bot: str, run_id: str, after: int, watch: RunWatch, confirms: dict[str, dict[str, Any]]
    ) -> tuple[str, str]:
        """Return (status, which signal said so)."""
        quiet_since: float | None = None
        while True:
            if run_id in watch.finished:
                return watch.finished[run_id], "sse"
            await self._deny_waiting(bot, confirms)
            if await self._settled(bot, run_id, after):
                now = time.monotonic()
                quiet_since = quiet_since if quiet_since is not None else now
                need = self.timing.settle_lossy_s if watch.lossy else self.timing.settle_s
                if now - quiet_since >= need:
                    return "", "stored-state"
            else:
                quiet_since = None
            watch.changed.clear()
            if run_id not in watch.finished:
                with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                    await asyncio.wait_for(watch.changed.wait(), self.timing.poll_s)

    async def _turn(
        self, bot: str, text: str, watch: RunWatch, confirms: dict[str, dict[str, Any]], report: TaskReport
    ) -> str:
        before = await self._messages(bot)
        after = int(before[-1]["seq"]) if before else 0
        sent = await self._json("POST", f"/spaces/{bot}/messages", json={"text": text})
        if sent.get("error") or not sent.get("run_id"):
            raise RunError(str(sent.get("error") or "the message started no run"))
        run_id = str(sent["run_id"])
        try:
            status, signal = await self._wait(bot, run_id, after, watch, confirms)
        except asyncio.CancelledError:
            self._count(report, {}, watch.stats.get(run_id, {}))
            raise
        report.completion.append(signal)
        rows = await self._messages(bot, after)
        answers = [
            m for m in rows if m["role"] == "assistant" and (m.get("meta") or {}).get("run_id") == run_id
        ]
        meta = (answers[-1].get("meta") or {}) if answers else {}
        self._count(report, meta, watch.stats.get(run_id, {}))
        if meta.get("model"):
            report.models.append(str(meta["model"]))
        notes = [str(m["content"]) for m in rows if m["role"] == "system"]
        failed = [n for n in notes if n.startswith(FAILED_NOTES)]
        reply = "\n\n".join(str(m["content"]) for m in answers).strip()
        if status in {"failed", "cancelled"} or failed:
            raise RunError(f"run {status or 'failed'}: {(failed or notes or ['no note'])[-1]}")
        if not reply:
            raise RunError("the run ended without an answer")
        if reply.startswith(STOPPED_SHORT):
            raise RunError(f"{reply} {' '.join(notes)}".strip())
        return reply

    @staticmethod
    def _count(report: TaskReport, meta: dict[str, Any], stats: dict[str, Any]) -> None:
        """Message meta is written before stragglers finish; the final ``run``
        event can be higher. Both count the same calls, so take the larger."""

        def most(key: str) -> int:
            return max(int(meta.get(key) or 0), int(stats.get(key) or 0))

        report.model_calls += most("llm_calls")
        report.prompt_tokens += most("prompt_tokens")
        report.completion_tokens += most("completion_tokens")

    async def _drive(self, task: Task, bot: str, report: TaskReport) -> Result:
        for name, body in task.fixtures.items():
            await self._json("POST", f"/bots/{bot}/files", params={"name": name}, content=body)
        watch = RunWatch(self._http, bot)
        listener = asyncio.create_task(watch.listen())
        confirms: dict[str, dict[str, Any]] = {}
        try:
            with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                await asyncio.wait_for(watch.connected.wait(), self.timing.connect_s)
            for text in task.prompts:
                report.replies.append(await self._turn(bot, text, watch, confirms, report))
        finally:
            report.approvals = [f"{c['tool']}: {c['status']}" for c in confirms.values()]
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)
        agents = await self._json("GET", f"/spaces/{bot}/agents")
        report.teammates = [str(a["name"]) for a in agents if a["name"] != "Manager"]
        files = await self._files(bot)
        report.files = sorted(files)
        return Result(list(report.replies), files, list(confirms.values()), report.teammates)

    async def run_task(self, task: Task, timeout_s: float) -> TaskReport:
        report = TaskReport(task.id)
        started = time.monotonic()
        bot = ""
        try:
            bot = await self.create_bot(f"bench {task.id}")
            result = await asyncio.wait_for(self._drive(task, bot, report), timeout_s)
            checks = task.evaluate(result)
            report.outcome = classify(task, result, checks)
            report.checks = [c._asdict() for c in checks]
            report.reason = "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.passed)
        except (TimeoutError, asyncio.TimeoutError):
            report.outcome, report.reason = TIMEOUT, f"no result in {timeout_s:g} s"
        except RunError as exc:
            report.reason = str(exc)
        except (httpx.HTTPError, KeyError, TypeError) as exc:
            report.reason = f"{type(exc).__name__}: {exc}"
        finally:
            report.seconds = round(time.monotonic() - started, 1)
            if bot:
                await self.delete_bot(bot)  # the server cancels a live run with it
        return report
