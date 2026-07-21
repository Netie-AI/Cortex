"""Cortex in-app agent runtime — multi-step tool loop, Thinking modes."""
from __future__ import annotations

import json
import re
from typing import Iterator

import agent_store
import agent_tools
import audit

try:
    import ai_engine
except ImportError:
    ai_engine = None  # type: ignore

WRITE_TOOLS = frozenset({"fs_write", "fs_patch", "vault_write"})
FILE_MENTION_RE = re.compile(r"@([\w.\-/\\]+(?:\.\w+)?)")


def _load_skill(skill_pack: str) -> str:
    if not skill_pack:
        return ""
    from config import DATA_DIR

    p = DATA_DIR / "skills" / f"{skill_pack}.md"
    if p.is_file():
        try:
            return p.read_text(encoding="utf-8")[:6000]
        except OSError:
            pass
    return ""


def _memory_context() -> str:
    try:
        import memory_index

        pack = memory_index.carry_pack(max_chars=2000) or ""
        nxt = memory_index.list_memories(kind="next_action", limit=1)
        na = (nxt[0].get("body") or "") if nxt else ""
        parts = [x for x in (pack, f"Next action: {na}" if na else "") if x]
        return "\n".join(parts)[:4000]
    except Exception:
        return ""


def _extract_balanced_json(text: str) -> str | None:
    """Find first brace-balanced JSON object that looks like a tool call."""
    start = text.find("{")
    while start >= 0:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    if '"tool"' in candidate:
                        return candidate
                    break
        start = text.find("{", start + 1)
    return None


def _parse_tool_call(text: str) -> dict | None:
    """Parse TOOL_CALL JSON from model output (supports nested params)."""
    raw = _extract_balanced_json(text or "")
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        if obj.get("tool"):
            params = obj.get("params") if isinstance(obj.get("params"), dict) else {}
            return {"tool": str(obj["tool"]), "params": params}
    except json.JSONDecodeError:
        pass
    return None


def _inject_file_mentions(prompt: str, *, active_file: str = "") -> tuple[str, list[str]]:
    blocks: list[str] = []
    seen: set[str] = set()
    try:
        import workspace_api
    except ImportError:
        return prompt, blocks

    def _attach(path: str, label: str) -> None:
        path = (path or "").replace("\\", "/").lstrip("/")
        if not path or path in seen:
            return
        seen.add(path)
        rf = workspace_api.read_file(path)
        if rf.get("ok"):
            blocks.append(f"{label} `{path}`:\n{(rf.get('content') or '')[:8000]}")

    if active_file:
        _attach(active_file, "Active editor file")
    for m in FILE_MENTION_RE.finditer(prompt or ""):
        _attach(m.group(1), "Attached")
    return prompt, blocks


def _write_preview_event(tname: str, params: dict, result: dict, *, run_id: int) -> dict:
    path = str(params.get("path") or result.get("path") or "")
    if tname == "fs_patch":
        return {
            "type": "write_preview",
            "gate": "approve_write",
            "run_id": run_id,
            "tool": tname,
            "path": path,
            "mode": "patch",
            "old": str(params.get("old") or ""),
            "new": str(params.get("new") or ""),
            "content": None,
            "preview": True,
        }
    return {
        "type": "write_preview",
        "gate": "approve_write",
        "run_id": run_id,
        "tool": tname,
        "path": path,
        "mode": "write",
        "old": None,
        "new": None,
        "content": str(params.get("content") or params.get("body") or "")[:120000],
        "preview": True,
    }


def ensure_default_agent() -> dict:
    agents = agent_store.list_agents(limit=5)
    for a in agents:
        if a.get("name") == "Vault Summarizer":
            return a
    return agent_store.create_agent(
        "Vault Summarizer",
        kind="special",
        skill_pack="general",
        tools=["vault_read", "session_summarize", "vault_write", "audit_append", "web_search", "memory_search"],
        memory_scope="project",
        config={"description": "Reads vault notes and summarizes the active chat with audited tool calls."},
    )


def create_agent(payload: dict) -> dict:
    return agent_store.create_agent(
        str(payload.get("name") or "Agent"),
        kind=str(payload.get("kind") or "special"),
        skill_pack=str(payload.get("skill_pack") or ""),
        tools=payload.get("tools"),
        memory_scope=str(payload.get("memory_scope") or "project"),
        project_id=int(payload.get("project_id") or 0),
        config=payload.get("config") if isinstance(payload.get("config"), dict) else {},
    )


def run_agent_events(
    agent_id: int,
    prompt: str,
    *,
    session_id: int = 0,
    thinking_mode: str = "assist",
    max_steps: int = 8,
    token_budget: int = 1200,
    backend: str = "local",
    run_id: int | None = None,
    require_approval: bool = False,
    file_context: bool = False,
    active_file: str = "",
) -> Iterator[dict]:
    """Yield SSE-style events for an agent run with multi-step tool loop."""
    agent = agent_store.get_agent(agent_id)
    if not agent:
        yield {"type": "error", "text": "agent not found"}
        return

    if thinking_mode == "idle":
        yield {"type": "status", "text": "Idle mode — deterministic tick only"}
        try:
            import cortex_orchestrator

            tick = cortex_orchestrator.deterministic_tick()
            yield {"type": "tool", "name": "deterministic_tick", "result": tick}
        except Exception:
            pass
        if run_id:
            agent_store.finish_run(int(run_id), status="done", result="Idle maintenance complete")
        yield {"type": "done", "analysis": "Idle maintenance complete", "steps": []}
        return

    if backend in ("cursor_local", "cursor_cloud"):
        try:
            import cursor_bridge
            import workspace_api

            ws = workspace_api.get_workspace()
            cwd = ws.get("root") or ""
            for ev in cursor_bridge.run_cursor_events(prompt, cwd=cwd, backend=backend):
                yield ev
            if run_id:
                agent_store.finish_run(int(run_id), status="done", result="Cursor run complete")
            return
        except Exception as e:
            if run_id:
                agent_store.finish_run(int(run_id), status="error", error=str(e)[:500])
            yield {"type": "error", "text": f"Cursor bridge failed: {e}"}
            return

    if run_id:
        agent_store.claim_run(int(run_id))
        run_id = int(run_id)
    else:
        run = agent_store.create_run(agent_id, prompt)
        run_id = int(run["id"])

    audit.log("agent.run.start", detail=f"agent={agent_id} run={run_id} mode={thinking_mode}", ok=True)
    yield {"type": "status", "text": f"Running {agent['name']} ({thinking_mode})…", "run_id": run_id, "agent_id": agent_id}

    tools = [t for t in (agent.get("tools") or []) if t in agent_tools.TOOLS]
    if not tools:
        tools = list(agent_tools.TOOLS.keys())[:6]

    steps: list[dict] = []
    context_blocks: list[str] = []
    tokens_used = 0

    try:
        skill = _load_skill(str(agent.get("skill_pack") or ""))
        mem = _memory_context()
        if mem:
            context_blocks.append(f"Memory:\n{mem}")

        if file_context or active_file:
            prompt, mention_blocks = _inject_file_mentions(prompt, active_file=active_file)
            context_blocks.extend(mention_blocks)

        if "session_summarize" in tools and session_id:
            yield {"type": "thinking", "text": "Summarizing session…\n"}
            sm = agent_tools.run_tool("session_summarize", {"session_id": session_id}, run_id=run_id, agent_id=agent_id)
            steps.append({"tool": "session_summarize", "ok": sm.get("ok")})
            if sm.get("summary"):
                context_blocks.append(sm["summary"][:3000])
            yield _safe_tool_event("session_summarize", sm)

        if "vault_read" in tools:
            yield {"type": "thinking", "text": "Searching vault…\n"}
            vr = agent_tools.run_tool("vault_read", {"query": (prompt or "")[:200]}, run_id=run_id, agent_id=agent_id)
            steps.append({"tool": "vault_read", "ok": vr.get("ok")})
            if vr.get("snippets"):
                context_blocks.append(json.dumps(vr["snippets"])[:2000])
            yield _safe_tool_event("vault_read", vr)

        if thinking_mode == "deep" and "web_search" in tools and len(prompt or "") > 20:
            yield {"type": "thinking", "text": "Web search…\n"}
            ws = agent_tools.run_tool("web_search", {"query": prompt[:120]}, run_id=run_id, agent_id=agent_id)
            steps.append({"tool": "web_search", "ok": ws.get("ok")})
            if ws.get("snippets"):
                context_blocks.append(json.dumps(ws["snippets"])[:2000])
            yield _safe_tool_event("web_search", ws)

        analysis = ""
        model = "agent-local"
        step = 0
        while step < max_steps and tokens_used < token_budget:
            step += 1
            if not ai_engine:
                analysis = f"Completed {len(steps)} tool step(s). LLM unavailable."
                break

            yield {"type": "thinking", "text": f"Step {step}…\n"}
            tool_hint = agent_tools.tool_schemas(tools)
            sys = (
                f"You are {agent['name']}, a Cortex agent. Use tools when needed.\n"
                f'To call a tool respond with ONLY JSON: {{"tool":"NAME","params":{{...}}}}\n'
                f"Prefer fs_patch over fs_write for edits. Available tools: {json.dumps(tool_hint)}\n"
                f"Skill:\n{skill[:2000]}\n"
                "When done, respond with plain text (no JSON)."
            )
            ctx = "\n\n".join(context_blocks)[:6000]
            try:
                from cortex_runtime import redact_text

                user = (
                    f"Request:\n{redact_text(prompt or '')}\n\n"
                    f"Context:\n{redact_text(ctx) or '(none)'}\n\n"
                    f"Prior steps: {len(steps)}"
                )
                text, model = ai_engine._standard_llm(user, sys, max_tokens=min(600, token_budget - tokens_used))
                tokens_used += min(600, len(text or ""))
                text = redact_text(text or "")
            except Exception as e:
                analysis = f"LLM error: {e}"
                yield {"type": "error", "text": analysis}
                break

            call = _parse_tool_call(text)
            if call and call["tool"] in tools:
                tname = call["tool"]
                params = dict(call["params"] or {})
                if require_approval and tname in WRITE_TOOLS:
                    params["apply"] = False
                yield {"type": "tool_call", "name": tname, "params": {k: v for k, v in params.items() if k != "content" or len(str(v)) < 200}}
                tres = agent_tools.run_tool(tname, params, run_id=run_id, agent_id=agent_id)
                steps.append({"tool": tname, "ok": tres.get("ok")})
                # Keep context lean — never dump full file bodies back into the loop
                lean = {"ok": tres.get("ok"), "path": tres.get("path") or params.get("path"), "preview": tres.get("preview"), "error": tres.get("error")}
                context_blocks.append(f"Tool {tname}: {json.dumps(lean)[:800]}")
                yield _safe_tool_event(tname, tres)
                if require_approval and tname in ("fs_patch", "fs_write") and tres.get("ok"):
                    yield _write_preview_event(tname, params, tres, run_id=run_id)
                elif tname == "fs_patch" and tres.get("content") and not params.get("apply", True):
                    yield _write_preview_event(tname, params, tres, run_id=run_id)
                continue

            analysis = text
            yield {"type": "token", "text": analysis}
            break

        if not analysis and steps:
            analysis = f"Finished {len(steps)} tool steps."

        if "vault_write" in tools and analysis and thinking_mode == "deep" and not require_approval:
            vw = agent_tools.run_tool(
                "vault_write",
                {"title": f"Agent {agent['name']} run {run_id}", "body": analysis[:4000], "category": "general"},
                run_id=run_id,
                agent_id=agent_id,
            )
            steps.append({"tool": "vault_write", "ok": vw.get("ok")})
            yield _safe_tool_event("vault_write", vw)

        agent_tools.run_tool(
            "audit_append",
            {"action": "agent.run.done", "detail": f"run={run_id} steps={len(steps)}"},
            run_id=run_id,
            agent_id=agent_id,
        )
        agent_store.finish_run(run_id, status="done", result=analysis, audit_ref=f"run:{run_id}")
        yield {"type": "done", "run_id": run_id, "agent_id": agent_id, "analysis": analysis, "model": model, "steps": steps}
        audit.log("agent.run.done", detail=f"agent={agent_id} run={run_id}", ok=True)
    except Exception as e:
        agent_store.finish_run(run_id, status="error", error=str(e)[:500])
        audit.log("agent.run.error", detail=str(e)[:300], ok=False)
        yield {"type": "error", "text": str(e)[:500], "run_id": run_id}


def _safe_tool_event(name: str, result: dict) -> dict:
    try:
        from cortex_runtime import safe_tool_result

        ev = {"type": "tool", "name": name, "result": safe_tool_result(result)}
    except Exception:
        ev = {"type": "tool", "name": name, "result": {"ok": result.get("ok")}}
    return ev
