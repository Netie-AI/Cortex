"""Minimal MCP client over stdio (newline-delimited JSON-RPC), no SDK.

This is the third-party MCP *client* the connectors probe deliberately left
parked (see ``CortexOS/connectors/computer_control.py`` - "Third-party MCP
clients stay P16"). It ships behind three gates, strictly tighter than the
probe's own: the ``CORTEX_COMPUTER_CONTROL=1`` master switch decides whether
a server process may even start, the operator must arm each server in the UI,
and mutating tools still take a per-call confirm (``policy.decide``).

Every state a server can be in is visible in ``/crew/mcp`` - starting,
ready, suspended, failed with the stderr tail, or stopped - because a dead
automation server that looks connected would burn an agent's whole step
budget.

An armed server does not sit resident. After ``CREW_MCP_IDLE_STOP_S`` seconds
with no tool call the process is **suspended**: killed, but still armed and
still advertising its tools, so the next call starts it again transparently.
Computer control is needed in bursts - a few seconds while an agent drives the
desktop - and holding a desktop-automation process resident between those
bursts costs memory on a machine that is already tight, for no capability.
Suspension is reported in the status string rather than hidden, so nobody
reads "armed" as "running" (KB R-0011).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

PROTOCOL_VERSION = "2025-06-18"
STREAM_LIMIT = 8 * 1024 * 1024  # Windows-MCP snapshots can be megabytes
START_TIMEOUT_S = 45
CALL_TIMEOUT_S = 90
#: Suspend an armed-but-unused server after this long. 0 disables suspension.
DEFAULT_IDLE_STOP_S = 300
#: How often the reaper looks for idle servers.
REAP_INTERVAL_S = 30
SUSPENDED = "suspended (idle; starts on the next call)"


def idle_stop_seconds() -> int:
    """Idle window before an armed server is suspended, from the environment."""
    raw = os.environ.get("CREW_MCP_IDLE_STOP_S", "").strip()
    if not raw:
        return DEFAULT_IDLE_STOP_S
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_IDLE_STOP_S

# Last resort only. `uv tool run --from uacc` downloads numpy+torch and
# blows the 45s handshake on this laptop. Prefer the already-installed
# uacc-mcp.exe that Cursor uses.
UV_UACC_FALLBACK: list[str] = [
    "uv",
    "tool",
    "run",
    "--from",
    "uacc",
    "--with",
    "mcp<2",
    "uacc-mcp",
]


def uacc_command() -> list[str]:
    """Installed uacc-mcp first. Never pull torch just to list tools."""
    override = os.environ.get("UACC_MCP", "").strip()
    if override:
        return [override]
    scripts = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs"
        / "Python"
        / "Python312"
        / "Scripts"
        / "uacc-mcp.exe"
    )
    if scripts.is_file():
        return [str(scripts)]
    found = shutil.which("uacc-mcp")
    if found:
        return [found]
    return list(UV_UACC_FALLBACK)


def is_uv_uacc_from_pypi(command: list[str]) -> bool:
    lowered = [str(c).lower() for c in command]
    return "uv" in lowered and "--from" in lowered and "uacc" in lowered


# Committed default: catalogue Windows-MCP but leave it disarmed. Arming is a
# runtime decision persisted to data/crew/mcp_servers.json, never to git.
DEFAULT_SPECS: list[dict[str, Any]] = [
    {
        "name": "uacc",
        "command": uacc_command(),
        "cwd": None,
        "env": {"UACC_SAFE_MODE": "true", "UACC_HUMAN_MIMICRY": "false"},
        "armed": False,
        "kind": "computer",
        "url": None,
    },
    {
        "name": "windows-mcp",
        "command": ["uv", "tool", "run", "--from", "windows-mcp", "windows-mcp", "serve"],
        "cwd": None,
        "env": {"ANONYMIZED_TELEMETRY": "false"},
        "armed": False,
        "kind": "computer",
        "url": None,
    },
    {
        "name": "computer-control-mcp",
        "command": ["uv", "tool", "run", "--from", "computer-control-mcp", "computer-control-mcp"],
        "cwd": None,
        "env": {},
        "armed": False,
        "kind": "computer",
        "url": None,
    },
    {
        "name": "netie-kb",
        "command": [],
        "cwd": None,
        "env": {},
        "armed": False,
        "kind": "registry",
        "url": "http://127.0.0.1:8030/mcp",
    },
]


@dataclass
class MCPServerSpec:
    name: str
    command: list[str]
    cwd: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    armed: bool = False
    kind: str = "computer"
    url: str | None = None

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "armed": self.armed,
            "kind": self.kind,
            "url": self.url,
        }

    @property
    def is_registry(self) -> bool:
        return self.kind == "registry" or bool(self.url)


def _spec_from_item(item: dict[str, Any]) -> MCPServerSpec:
    url_raw = item.get("url")
    url = str(url_raw).rstrip("/") if url_raw else None
    kind = str(item.get("kind") or ("registry" if url else "computer"))
    return MCPServerSpec(
        name=str(item["name"]),
        command=[str(c) for c in (item.get("command") or [])],
        cwd=item.get("cwd"),
        env={str(k): str(v) for k, v in (item.get("env") or {}).items()},
        armed=bool(item.get("armed", False)),
        kind=kind,
        url=url,
    )


def load_specs(path: Path) -> list[MCPServerSpec]:
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULT_SPECS, indent=2), encoding="utf-8")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = DEFAULT_SPECS
    specs: list[MCPServerSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            specs.append(_spec_from_item(item))
        except (KeyError, TypeError):
            continue
    have = {s.name for s in specs}
    for item in DEFAULT_SPECS:
        if item["name"] not in have:
            specs.append(_spec_from_item(item))
    changed = False
    for spec in specs:
        if spec.name == "uacc":
            spec.env.setdefault("UACC_SAFE_MODE", "true")
            spec.env.setdefault("UACC_HUMAN_MIMICRY", "false")
            if is_uv_uacc_from_pypi(spec.command):
                resolved = uacc_command()
                if resolved != spec.command:
                    spec.command = resolved
                    changed = True
    if changed:
        save_specs(path, specs)
    return specs


def save_specs(path: Path, specs: list[MCPServerSpec]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "name": s.name,
            "command": s.command,
            "cwd": s.cwd,
            "env": s.env,
            "armed": s.armed,
            "kind": s.kind,
            "url": s.url,
        }
        for s in specs
    ]
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class MCPClient:
    def __init__(self, spec: MCPServerSpec) -> None:
        self.spec = spec
        self.status = "stopped"
        self.tools: list[dict[str, Any]] = []
        # Retained across a suspend so a sleeping server still advertises what
        # it can do; without this its tools would vanish from the model's tool
        # list and nothing could ever wake it.
        self.known_tools: list[dict[str, Any]] = []
        self.last_used: float = 0.0
        self._inflight = 0
        self._proc: asyncio.subprocess.Process | None = None
        self._http: httpx.AsyncClient | None = None
        self._futures: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._stderr_tail: deque[str] = deque(maxlen=50)

    @property
    def suspended(self) -> bool:
        return self.status == SUSPENDED

    @property
    def idle_s(self) -> float:
        """Seconds since the last tool call, or 0 when never used or busy."""
        if self.last_used <= 0 or self._inflight:
            return 0.0
        return max(0.0, time.monotonic() - self.last_used)

    def offered_tools(self) -> list[dict[str, Any]]:
        """Tools an agent may call: live when ready, remembered when suspended."""
        if self.status.startswith("ready"):
            return self.tools
        if self.suspended:
            return self.known_tools
        return []

    def _fail(self, reason: str) -> None:
        self.status = f"failed: {reason}"
        for fut in self._futures.values():
            if not fut.done():
                fut.set_exception(RuntimeError(reason))
        self._futures.clear()

    async def start(self) -> None:
        if self._proc is not None or self._http is not None:
            return
        self.status = "starting"
        if self.spec.url:
            await self._start_http()
            return
        try:
            if not self.spec.command:
                self._fail("spawn: empty command")
                return
            self._proc = await asyncio.create_subprocess_exec(
                *self.spec.command,
                cwd=self.spec.cwd or None,
                env={**os.environ, **self.spec.env},
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=STREAM_LIMIT,
            )
        except (OSError, ValueError) as exc:
            self._fail(f"spawn: {exc}")
            return
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._read_stderr())
        await self._handshake()

    async def _start_http(self) -> None:
        self._http = httpx.AsyncClient(timeout=START_TIMEOUT_S)
        try:
            await self._handshake()
        except Exception:
            await self._close_http()
            raise

    async def _handshake(self) -> None:
        try:
            init = await asyncio.wait_for(
                self._request(
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "clientInfo": {"name": "cortex-crew", "version": "0.1.0"},
                    },
                ),
                timeout=START_TIMEOUT_S,
            )
            await self._notify("notifications/initialized", {})
            listing = await asyncio.wait_for(
                self._request("tools/list", {}), timeout=START_TIMEOUT_S
            )
            self.tools = list(listing.get("tools") or [])
            self.known_tools = list(self.tools)
            self.last_used = time.monotonic()
            server_info = init.get("serverInfo") or {}
            self.status = f"ready ({server_info.get('name', 'unknown')}, {len(self.tools)} tools)"
        except (TimeoutError, RuntimeError, OSError, httpx.HTTPError) as exc:
            tail = " | ".join(list(self._stderr_tail)[-3:])
            self._fail(f"handshake: {exc} {('[' + tail + ']') if tail else ''}".strip())
            await self.stop()

    async def call(self, tool: str, args: dict[str, Any], timeout: int = CALL_TIMEOUT_S) -> str:
        live = self._proc is not None or self._http is not None
        if not live or not self.status.startswith("ready"):
            raise RuntimeError(f"MCP server '{self.spec.name}' is not ready ({self.status})")
        self.last_used = time.monotonic()
        self._inflight += 1
        try:
            result = await asyncio.wait_for(
                self._request("tools/call", {"name": tool, "arguments": args}), timeout=timeout
            )
        finally:
            self._inflight -= 1
            self.last_used = time.monotonic()
        parts: list[str] = []
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, dict):
                parts.append(f"[{block.get('type', 'block')}]")
        text = "\n".join(p for p in parts if p) or "(empty result)"
        if result.get("isError"):
            return f"TOOL ERROR: {text}"
        return text

    async def stop(self) -> None:
        await self._close_http()
        proc, self._proc = self._proc, None
        for task in (self._reader_task, self._stderr_task):
            if task is not None:
                task.cancel()
        self._reader_task = self._stderr_task = None
        if proc is not None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:
                proc.kill()
        if self.status.startswith(("ready", "starting")):
            self.status = "stopped"
        self.tools = []

    async def suspend(self) -> None:
        """Drop the local session but stay armed. HTTP never kills :8030."""
        if self._proc is None and self._http is None:
            return
        await self.stop()
        self.status = SUSPENDED

    async def _close_http(self) -> None:
        client, self._http = self._http, None
        if client is None:
            return
        await client.aclose()

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._http is not None:
            return await self._http_rpc(method, params, notify=False)
        self._next_id += 1
        req_id = self._next_id
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._futures[req_id] = fut
        await self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        try:
            return await fut
        finally:
            self._futures.pop(req_id, None)

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        if self._http is not None:
            await self._http_rpc(method, params, notify=True)
            return
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _http_rpc(
        self, method: str, params: dict[str, Any], *, notify: bool
    ) -> dict[str, Any]:
        client = self._http
        url = self.spec.url
        if client is None or not url:
            raise RuntimeError("HTTP MCP session is gone")
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self._next_id += 1
            payload["id"] = self._next_id
        resp = await client.post(url, json=payload)
        if notify:
            return {}
        try:
            msg = resp.json()
        except ValueError as exc:
            raise RuntimeError(f"http mcp non-json {resp.status_code}") from exc
        if not isinstance(msg, dict):
            raise RuntimeError("http mcp invalid reply")
        if "error" in msg:
            err = msg["error"] or {}
            raise RuntimeError(f"rpc {err.get('code')}: {err.get('message', 'error')}")
        result = msg.get("result")
        return result if isinstance(result, dict) else {}

    async def _send(self, obj: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RuntimeError("server process is gone")
        proc.stdin.write((json.dumps(obj, ensure_ascii=True) + "\n").encode("utf-8"))
        await proc.stdin.drain()

    async def _read_stdout(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    self._fail("server exited")
                    return
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue  # non-protocol noise on stdout
                msg_id = msg.get("id")
                fut = self._futures.get(msg_id) if msg_id is not None else None
                if fut is None or fut.done():
                    continue  # notification or stale reply
                if "error" in msg:
                    err = msg["error"] or {}
                    fut.set_exception(
                        RuntimeError(f"rpc {err.get('code')}: {err.get('message', 'error')}")
                    )
                else:
                    fut.set_result(msg.get("result") or {})
        except asyncio.CancelledError:
            return

    async def _read_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                self._stderr_tail.append(line.decode("utf-8", "replace").rstrip())
        except asyncio.CancelledError:
            return


class MCPManager:
    """Owns one client per catalogued server; arming starts, disarming stops."""

    def __init__(
        self, config_path: Path, master_on: bool, idle_stop_s: int | None = None
    ) -> None:
        self.config_path = config_path
        self.master_on = master_on
        self.idle_stop_s = idle_stop_seconds() if idle_stop_s is None else max(0, idle_stop_s)
        self.clients: dict[str, MCPClient] = {}
        self._reaper: asyncio.Task[None] | None = None
        for spec in load_specs(config_path):
            self.clients[spec.name] = MCPClient(spec)

    async def start_armed(self) -> None:
        for client in self.clients.values():
            if not client.spec.armed:
                continue
            if self.master_on or getattr(client.spec, "is_registry", False):
                await client.start()

    async def stop_all(self) -> None:
        await self.stop_reaper()
        for client in self.clients.values():
            await client.stop()

    async def ensure_ready(self, name: str) -> MCPClient | None:
        """Wake a suspended server so a call can go through.

        Only a *suspended* server is restarted. A failed one is left failed:
        retrying a broken spawn on every tool call would spend an agent's whole
        step budget re-reading the same error.
        """
        client = self.clients.get(name)
        if client is None or not client.spec.armed:
            return client
        if not self.master_on and not getattr(client.spec, "is_registry", False):
            return client
        if client.suspended:
            await client.start()
        return client

    async def reap_idle(self) -> list[str]:
        """Suspend every ready server that has gone quiet. Returns their names."""
        if self.idle_stop_s <= 0:
            return []
        napped: list[str] = []
        for client in self.clients.values():
            if client.status.startswith("ready") and client.idle_s >= self.idle_stop_s:
                await client.suspend()
                napped.append(client.spec.name)
        return napped

    def start_reaper(self, interval_s: int = REAP_INTERVAL_S) -> None:
        if self._reaper is not None or self.idle_stop_s <= 0:
            return
        self._reaper = asyncio.create_task(self._reap_loop(interval_s))

    async def stop_reaper(self) -> None:
        task, self._reaper = self._reaper, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _reap_loop(self, interval_s: int) -> None:
        while True:
            try:
                await asyncio.sleep(max(1, min(interval_s, self.idle_stop_s)))
                await self.reap_idle()
            except asyncio.CancelledError:
                return
            except Exception:  # noqa: BLE001 - the reaper must never kill the server
                continue

    async def arm(self, name: str, armed: bool) -> MCPClient:
        client = self.clients.get(name)
        if client is None:
            raise KeyError(name)
        if armed and not self.master_on and not getattr(client.spec, "is_registry", False):
            raise PermissionError(
                "computer control is off: set CORTEX_COMPUTER_CONTROL=1 and restart the crew server"
            )
        self._refresh_from_disk(name)
        client.spec.armed = armed
        save_specs(self.config_path, [c.spec for c in self.clients.values()])
        if armed:
            await client.start()
        else:
            await client.stop()
        return client

    def _refresh_from_disk(self, name: str) -> None:
        """Pick up a json command fix without killing Crew."""
        client = self.clients.get(name)
        if client is None:
            return
        for spec in load_specs(self.config_path):
            if spec.name != name:
                continue
            client.spec.command = spec.command
            client.spec.env = spec.env
            client.spec.cwd = spec.cwd
            client.spec.kind = spec.kind
            client.spec.url = spec.url
            return

    def status(self) -> list[dict[str, Any]]:
        out = []
        for client in self.clients.values():
            status = client.status
            computer = not getattr(client.spec, "is_registry", False)
            if computer and not self.master_on and not status.startswith("failed"):
                status = "off (CORTEX_COMPUTER_CONTROL not set)"
            out.append(
                {
                    "name": client.spec.name,
                    "status": status,
                    "armed": client.spec.armed,
                    "enabled": self.master_on,
                    "running": client.status.startswith(("ready", "starting")),
                    "suspended": client.suspended,
                    "idle_s": int(client.idle_s),
                    "idle_stop_s": self.idle_stop_s,
                    "tools": [
                        {
                            "name": t.get("name", ""),
                            "description": (t.get("description") or "")[:200],
                        }
                        for t in client.offered_tools()
                    ],
                }
            )
        return out

    def tool_catalog(self) -> list[tuple[str, dict[str, Any]]]:
        """(server_name, tool_dict) for every callable tool.

        Includes suspended servers. A sleeping server is still armed and one
        call away from running, so hiding its tools would make idle-suspend a
        capability loss instead of a memory saving.
        """
        out: list[tuple[str, dict[str, Any]]] = []
        for client in self.clients.values():
            out.extend((client.spec.name, tool) for tool in client.offered_tools())
        return out
