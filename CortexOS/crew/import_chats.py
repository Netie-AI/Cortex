"""Import Grok/Rakazo/markdown chat dumps into a Crew space. Never reads AppData blobs."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew.store import CrewStore

_HEADING = re.compile(r"^#{1,3}\s+(user|assistant|manager|agent|system|tool)\b[:\s]*", re.I)


def parse_export(raw: str) -> list[dict[str, str]]:
    text = (raw or "").strip()
    if not text:
        return []
    cursor_turns = _cursor_jsonl(text)
    if cursor_turns:
        return cursor_turns
    if text[0] in "{[":
        try:
            blob = json.loads(text)
        except ValueError:
            blob = None
        if isinstance(blob, dict):
            rows = blob.get("messages") or blob.get("thread") or blob.get("items") or []
            return [_norm(r) for r in rows if _norm(r)]
        if isinstance(blob, list):
            return [_norm(r) for r in blob if _norm(r)]
    lines = text.splitlines()
    if any(ln.strip().startswith("{") for ln in lines[:5]) and "\n{" in text:
        out: list[dict[str, str]] = []
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                row = json.loads(ln)
            except ValueError:
                continue
            n = _norm(row)
            if n:
                out.append(n)
        if out:
            return out
    return _markdown_turns(text)


def _cursor_jsonl(text: str, most: int = 8000) -> list[dict[str, str]]:
    """Cursor agent-transcript jsonl (role + message.content text parts)."""
    lines = text.splitlines()
    if not any('"message"' in ln and '"role"' in ln for ln in lines[:8]):
        return []
    turns: list[dict[str, str]] = []
    for ln in lines:
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        role = str(row.get("role") or "").lower()
        if role not in {"user", "assistant"}:
            continue
        msg = row.get("message")
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        parts: list[str] = []
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
        body = "\n".join(p for p in parts if p).strip()
        if body:
            turns.append({"role": role, "content": body[:most]})
    return turns


def _norm(row: Any) -> dict[str, str] | None:
    if isinstance(row, str) and row.strip():
        return {"role": "user", "content": row.strip()}
    if not isinstance(row, dict):
        return None
    role = str(row.get("role") or row.get("type") or row.get("from") or "user").lower()
    if role in {"bot", "manager", "assistant"}:
        role = "assistant"
    if role not in {"user", "assistant", "system", "agent", "tool"}:
        role = "user"
    content = row.get("content") or row.get("text") or row.get("message") or ""
    if isinstance(content, list):
        content = "\n".join(str(p.get("text") if isinstance(p, dict) else p) for p in content)
    content = str(content).strip()
    if not content:
        return None
    return {"role": role, "content": content}


def _markdown_turns(text: str) -> list[dict[str, str]]:
    turns: list[dict[str, str]] = []
    role = "user"
    buf: list[str] = []
    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            turns.append({"role": role, "content": body})
        buf.clear()

    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            role = m.group(1).lower()
            if role == "manager":
                role = "assistant"
            rest = line[m.end() :].strip()
            if rest:
                buf.append(rest)
            continue
        buf.append(line)
    flush()
    return turns


def ingest(store: CrewStore, title: str, raw: str) -> dict[str, Any]:
    messages = parse_export(raw)
    space = store.create_space(title.strip() or "Imported chat")
    for msg in messages:
        store.add_message(space["id"], msg["role"], msg["content"], meta={"imported": True})
    return {"ok": True, "space": space, "count": len(messages)}


def parse_mail(raw: str) -> dict[str, str]:
    text = (raw or "").replace("\r\n", "\n")
    subject = ""
    sender = ""
    body_lines: list[str] = []
    headers = True
    for line in text.splitlines():
        if headers and line.lower().startswith("subject:"):
            subject = line.split(":", 1)[1].strip()
            continue
        if headers and line.lower().startswith("from:"):
            sender = line.split(":", 1)[1].strip()
            continue
        if headers and line == "":
            headers = False
            continue
        if headers and ":" not in line:
            headers = False
        if not headers:
            body_lines.append(line)
    body = "\n".join(body_lines).strip() or text.strip()
    return {"subject": subject or "(no subject)", "from": sender or "(unknown)", "body": body}


def ingest_mail(store: CrewStore, raw: str, filename: str = "mail") -> dict[str, Any]:
    parsed = parse_mail(raw)
    title = f"Mail: {parsed['subject']}"[:80]
    space = store.create_space(title)
    blob = f"From: {parsed['from']}\nSubject: {parsed['subject']}\n\n{parsed['body']}"
    store.add_message(space["id"], "user", blob, meta={"imported": True, "kind": "mail"})
    store.add_message(
        space["id"],
        "system",
        "Email ingest. Spawn Ticket and PR on this thread. Human remains the sender. "
        "Do not invent other inbox mail.",
        meta={"imported": True},
    )
    return {"ok": True, "space": space, "subject": parsed["subject"], "from": parsed["from"], "filename": filename}


_SKIP_PARTS = ("local storage", "leveldb", "indexeddb")
_EXPORT_SUFFIX = {".md", ".json", ".jsonl", ".txt"}


def _blocked(path: Path) -> bool:
    """True for Grok/browser profile blobs. Pytest Temp under AppData is allowed."""
    parts = [p.lower() for p in Path(path).parts]
    joined = "/".join(parts)
    if any(s in joined for s in _SKIP_PARTS):
        return True
    for i, part in enumerate(parts):
        if part in {"appdata", "application data"}:
            rest = parts[i + 1 :]
            if "roaming" in rest or "grok" in rest:
                return True
    return False


def discover_exports(roots: list[Path], *, limit: int = 40) -> list[dict[str, str]]:
    """Readable chat dumps only. Never walks Grok Bot AppData."""
    hits: list[dict[str, str]] = []
    for root in roots:
        if root is None:
            continue
        try:
            root = Path(root)
        except TypeError:
            continue
        if _blocked(root) or not root.is_dir():
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for path in children:
            if len(hits) >= limit:
                return hits
            if path.is_dir() or path.suffix.lower() not in _EXPORT_SUFFIX:
                continue
            if _blocked(path):
                continue
            hits.append({"path": str(path), "name": path.name, "kind": path.suffix.lower()})
    return hits


def ingest_readable(
    store: CrewStore, roots: list[Path], *, skills_dir: Path | None = None
) -> dict[str, Any]:
    files = discover_exports(roots)
    spaces: list[dict[str, Any]] = []
    skills: list[str] = []
    skipped = 0
    for item in files:
        path = Path(item["path"])
        if _blocked(path):
            skipped += 1
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            skipped += 1
            continue
        result = ingest(store, path.stem[:80] or "Imported chat", raw)
        spaces.append({"id": result["space"]["id"], "title": result["space"]["title"], "count": result["count"]})
        if skills_dir is not None and ("Goal:" in raw or "Steps:" in raw):
            skills_dir.mkdir(parents=True, exist_ok=True)
            slug = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in path.stem)[:60]
            skill_path = skills_dir / f"{slug or 'imported'}.md"
            skill_path.write_text(raw[:8000], encoding="utf-8")
            skills.append(skill_path.name)
    return {
        "ok": True,
        "files": len(files),
        "spaces": spaces,
        "skills": skills,
        "skipped": skipped,
        "appdata_blocked": True,
    }


# -- whole exports, one conversation at a time ---------------------------------------------------
#
# One shape for all of them: {"from", "title", "at", "turns": [{"role": "user" | "assistant", "content", "at"}]}.
# Used by past_read.py. Written from the published or commonly seen shape of each export; docs/COMPANY_APP_6.md and
# the tests say which were never tried on a real one.

CLAUDE, CHATGPT, GROK, CURSOR, MARKDOWN = "Claude", "ChatGPT", "Grok", "Cursor", "Markdown"
_ME = {"human", "user", "me", "you"}
_AI = {"assistant", "ai", "bot", "grok", "claude", "chatgpt", "model"}
_ROLE_LINE = re.compile(r"^(?:#{1,4}\s*|\*\*|__)?\s*(user|human|me|you|assistant|claude|chatgpt|grok|ai|cursor)\s*(?:said)?\s*:?\s*(?:\*\*|__)?\s*:?\s*$", re.I)


def when(value: Any) -> str:
    """An export's time as an ISO text, or empty. Seconds, milliseconds, ISO, or Mongo's ``{"$date": ...}``."""
    if isinstance(value, dict):
        value = value.get("$date", value.get("$numberLong"))
        if isinstance(value, dict):
            value = value.get("$numberLong")
    if isinstance(value, str) and re.fullmatch(r"\d{9,16}(?:\.\d+)?", value.strip()):
        value = float(value)
    try:
        if isinstance(value, int | float) and not isinstance(value, bool):
            return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, timezone.utc).isoformat(timespec="seconds")
        if isinstance(value, str) and value.strip():
            at = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        pass
    return ""


def _role(value: Any) -> str:
    said = str(value or "").strip().lower()
    return "user" if said in _ME else "assistant" if said in _AI else ""


def _texts(content: Any) -> str:
    """The words of a message whose content is a text or a list of blocks. Thinking and tool calls are not words said."""
    if isinstance(content, str):
        return content.strip()
    out = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, str):
            out.append(block)
        elif isinstance(block, dict) and block.get("type", "text") == "text" and isinstance(block.get("text"), str):
            out.append(block["text"])
    return "\n".join(x.strip() for x in out if x.strip())


def _turn(role: str, content: str, at: str) -> dict[str, str]:
    return {"role": role, "content": content, "at": at}


def claude_conversation(row: dict[str, Any]) -> dict[str, Any]:
    turns = []
    for m in row.get("chat_messages") or []:
        if not isinstance(m, dict) or not (role := _role(m.get("sender"))):
            continue
        at = when(m.get("created_at"))
        if words := _texts(m.get("content")) or str(m.get("text") or "").strip():
            turns.append(_turn(role, words, at))
        for file in m.get("attachments") or []:  # what was pasted or added as a file, with its words
            if isinstance(file, dict) and str(file.get("extracted_content") or "").strip():
                turns.append({**_turn("file", str(file["extracted_content"]).strip(), at), "name": str(file.get("file_name") or "a file")})
    return {"from": CLAUDE, "title": str(row.get("name") or ""), "at": when(row.get("updated_at") or row.get("created_at")), "turns": turns}


def chatgpt_conversation(row: dict[str, Any]) -> dict[str, Any]:
    """The branch the person had open last. Answers that were asked for again and left are not in it."""
    tree = {str(k): v for k, v in (row.get("mapping") or {}).items() if isinstance(v, dict)}
    leaf = str(row.get("current_node") or "")
    if leaf not in tree:
        ends = [k for k, v in tree.items() if not v.get("children")]
        leaf = max(ends, key=lambda k: float((tree[k].get("message") or {}).get("create_time") or 0), default="")
    line: list[dict[str, Any]] = []
    seen: set[str] = set()
    while leaf in tree and leaf not in seen:  # a broken export can point back at itself
        seen.add(leaf)
        line.append(tree[leaf])
        leaf = str(tree[leaf].get("parent") or "")
    turns = []
    for node in reversed(line):
        m = node.get("message")
        if not isinstance(m, dict) or (m.get("metadata") or {}).get("is_visually_hidden_from_conversation"):
            continue
        role, content = _role((m.get("author") or {}).get("role")), m.get("content") or {}
        if not role or not isinstance(content, dict) or content.get("content_type") not in {"text", "multimodal_text"}:
            continue
        if words := "\n".join(p.strip() for p in content.get("parts") or [] if isinstance(p, str) and p.strip()):
            turns.append(_turn(role, words, when(m.get("create_time"))))
    return {"from": CHATGPT, "title": str(row.get("title") or ""), "at": when(row.get("update_time") or row.get("create_time")), "turns": turns}


def grok_conversation(row: dict[str, Any]) -> dict[str, Any]:
    head = row.get("conversation") if isinstance(row.get("conversation"), dict) else row
    turns = []
    for item in row.get("responses") or row.get("messages") or []:
        m = item.get("response") if isinstance(item, dict) and isinstance(item.get("response"), dict) else item
        if not isinstance(m, dict) or not (role := _role(m.get("sender") or m.get("role"))):
            continue
        if words := str(m.get("message") or "").strip() or _texts(m.get("content") or m.get("text")):
            turns.append(_turn(role, words, when(m.get("create_time") or m.get("created_at"))))
    assert isinstance(head, dict)
    return {"from": GROK, "title": str(head.get("title") or ""), "at": when(head.get("modify_time") or head.get("create_time")), "turns": turns}


def conversation(row: Any) -> dict[str, Any] | None:
    """One conversation of an export, or nothing when it is not one."""
    if not isinstance(row, dict):
        return None
    if isinstance(row.get("chat_messages"), list):
        return claude_conversation(row)
    if isinstance(row.get("mapping"), dict):
        return chatgpt_conversation(row)
    if isinstance(row.get("responses"), list) and (isinstance(row.get("conversation"), dict) or "title" in row):
        return grok_conversation(row)
    return None


def cursor_conversation(text: str) -> dict[str, Any] | None:
    turns = _cursor_jsonl(text, most=10_000_000)
    return {"from": CURSOR, "title": "", "at": "", "turns": [_turn(t["role"], t["content"], "") for t in turns]} if turns else None


def markdown_conversation(text: str) -> dict[str, Any] | None:
    """A chat somebody saved as Markdown: both sides are named on lines of their own. Anything else is a document."""
    turns: list[dict[str, str]] = []
    head: list[str] = []
    lines: list[str] | None = None
    fenced = False
    for line in text.splitlines():
        fenced ^= line.lstrip().startswith("```")
        found = None if fenced else _ROLE_LINE.match(line)
        if found:
            lines = []
            turns.append(_turn(_role(found[1]) or "assistant", "", ""))
        elif lines is None:
            head.append(line)
        else:
            lines.append(line)
            turns[-1]["content"] += line + "\n"
    turns = [{**t, "content": t["content"].strip()} for t in turns if t["content"].strip()]
    if {t["role"] for t in turns} != {"user", "assistant"}:
        return None
    title = next((x.lstrip("# ").strip() for x in head if x.strip()), "")
    return {"from": MARKDOWN, "title": title, "at": "", "turns": turns}
