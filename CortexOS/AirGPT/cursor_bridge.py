"""Optional Cursor SDK bridge for OpenIDE agent backends."""
from __future__ import annotations

import os
from typing import Iterator


def backends() -> list[str]:
    return ["local", "cursor_local", "cursor_cloud"]


def get_backend() -> str:
    from config import ENV_FILE

    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("AGENT_BACKEND="):
                v = line.split("=", 1)[1].strip().lower()
                if v in backends():
                    return v
    return "local"


def set_backend(name: str) -> dict:
    name = (name or "local").lower()
    if name not in backends():
        return {"ok": False, "error": "invalid backend"}
    from config import ENV_FILE

    lines: list[str] = []
    found = False
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("AGENT_BACKEND="):
                lines.append(f"AGENT_BACKEND={name}")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"AGENT_BACKEND={name}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"ok": True, "backend": name}


def _load_api_key() -> str:
    api_key = os.environ.get("CURSOR_API_KEY", "")
    if api_key:
        return api_key
    try:
        from config import ENV_FILE

        if ENV_FILE.is_file():
            for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.strip().startswith("CURSOR_API_KEY="):
                    return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return ""


def _git_remote_url(cwd: str) -> str:
    if not cwd:
        return ""
    try:
        import subprocess

        r = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def run_cursor_events(prompt: str, *, cwd: str = "", backend: str = "") -> Iterator[dict]:
    """Stream agent events via cursor-sdk when available."""
    api_key = _load_api_key()
    if not api_key:
        yield {"type": "error", "text": "CURSOR_API_KEY not set in env.local"}
        return
    try:
        from cursor_sdk import Agent, CloudAgentOptions, CursorAgentError, LocalAgentOptions
    except ImportError:
        yield {"type": "error", "text": "cursor-sdk not installed (pip install cursor-sdk)"}
        return

    backend = (backend or get_backend()).lower()
    if backend == "local":
        backend = "cursor_local"

    kwargs: dict = {"model": "composer-2.5", "api_key": api_key}
    if backend == "cursor_cloud":
        remote = _git_remote_url(cwd)
        if not remote:
            yield {"type": "error", "text": "cursor_cloud needs a git remote origin URL in the workspace"}
            return
        kwargs["cloud"] = CloudAgentOptions(repos=[{"url": remote}])
    else:
        kwargs["local"] = LocalAgentOptions(cwd=cwd or os.getcwd())

    try:
        with Agent.create(**kwargs) as agent:
            run = agent.send(prompt)
            for message in run.messages():
                if getattr(message, "type", None) == "assistant":
                    msg = getattr(message, "message", None)
                    content = getattr(msg, "content", None) if msg is not None else None
                    if content is None:
                        content = getattr(message, "content", None) or []
                    for block in content or []:
                        btype = getattr(block, "type", None) or (block.get("type") if isinstance(block, dict) else None)
                        text = getattr(block, "text", None) or (block.get("text") if isinstance(block, dict) else None)
                        if (btype == "text" or text) and text:
                            yield {"type": "token", "text": text}
            result = run.wait()
            status = getattr(result, "status", None) or (result.get("status") if isinstance(result, dict) else None)
            if status == "error":
                rid = getattr(result, "id", "") or ""
                yield {"type": "error", "text": f"Cursor run failed: {rid}"}
            else:
                yield {"type": "done", "analysis": "Cursor run complete"}
    except Exception as e:
        name = type(e).__name__
        if "CursorAgentError" in name or name == "CursorAgentError":
            yield {"type": "error", "text": f"Cursor startup failed: {getattr(e, 'message', str(e))[:500]}"}
        else:
            yield {"type": "error", "text": str(e)[:500]}


def open_in_cursor_uri(folder: str) -> str:
    from urllib.parse import quote

    p = (folder or "").replace("\\", "/")
    return f"cursor://file/{quote(p, safe='/:.')}"
