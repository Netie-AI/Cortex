"""OpenResearch library — local arXiv-style drafts, papers, sources.

Lightweight folder control under data/research/. No heavy vector index.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from config import DATA_DIR

RESEARCH = DATA_DIR / "research"
PAPERS = RESEARCH / "papers"
DRAFTS = RESEARCH / "drafts"
FIGURES = RESEARCH / "figures"
SOURCES = RESEARCH / "sources"

DEFAULT_TIMEOUT = 10  # seconds, for all outbound metadata fetches
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB guard against unbounded uploads
_USER_AGENT = "AirGPT-OpenResearch/1.0"

_SLOP = [
    (re.compile(r"[—–―]+"), "-"),
    (re.compile(r"\bdelve into\b", re.I), "examine"),
    (re.compile(r"\blandscape of\b", re.I), "field of"),
    (re.compile(r"\brobust\b", re.I), "solid"),
    (re.compile(r"\bleverage\b", re.I), "use"),
    (re.compile(r"\bcutting-edge\b", re.I), "recent"),
    (re.compile(r"[✨🔥🚀💡⭐️]+"), ""),
]


def ensure() -> None:
    for d in (PAPERS, DRAFTS, FIGURES, SOURCES):
        d.mkdir(parents=True, exist_ok=True)


def _text(v, default: str = "") -> str:
    """Coerce arbitrary input to str without ever raising."""
    if v is None:
        return default
    if isinstance(v, str):
        return v
    try:
        return str(v)
    except Exception:
        return default


def _slug(s) -> str:
    s = _text(s) or "note"
    s = re.sub(r"[^\w\s-]", "", s.lower())
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    return (s[:48] or "note")


def clean_prose(text) -> str:
    out = _text(text)
    for pat, rep in _SLOP:
        out = pat.sub(rep, out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def arxiv_skeleton(title=None, body="", *, abstract: str = "") -> str:
    title = (_text(title) or "Untitled").strip()
    body = _text(body)
    abstract = _text(abstract)
    abs_ = (abstract or body[:400] or "TBD").strip()
    return clean_prose(
        f"""# {title}

**arXiv-style draft** · {datetime.now().strftime("%Y-%m-%d")}

## Abstract
{abs_}

## 1. Introduction
{body[:800] if body else "State the problem and why it matters."}

## 2. Related Work
Cite prior art. Prefer primary sources.

## 3. Method
Describe the approach in clear steps.

## 4. Results
Report findings with numbers where possible.

## 5. Discussion
Limits, risks, and next experiments.

## References
1. Author. Title. Venue/Year. URL.
"""
    )


def save_draft(title=None, markdown=None, *, category: str = "general") -> dict:
    try:
        ensure()
        title_s = _text(title)
        markdown_s = _text(markdown)
        cat = _slug(category)
        folder = DRAFTS / cat
        folder.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = folder / f"{ts}-{_slug(title_s)}.md"
        text = clean_prose(markdown_s or arxiv_skeleton(title_s))
        path.write_text(text, encoding="utf-8")
        try:
            import vault as vault_mod

            vault_mod.write_drawer(
                project="research",
                title=title_s or "Untitled",
                body=text[:2000],
                room=cat,
                source="openresearch",
            )
        except Exception:
            pass
        return {"ok": True, "path": str(path).replace("\\", "/"), "category": cat}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def ingest_upload(filename=None, data: bytes = b"", *, category: str = "papers") -> dict:
    try:
        if not isinstance(data, (bytes, bytearray)):
            return {"ok": False, "error": "file data must be bytes"}
        if len(data) == 0:
            return {"ok": False, "error": "empty file"}
        if len(data) > MAX_UPLOAD_BYTES:
            return {"ok": False, "error": f"file too large (max {MAX_UPLOAD_BYTES} bytes)"}
        ensure()
        cat = _slug(category)
        folder = PAPERS / cat
        folder.mkdir(parents=True, exist_ok=True)
        fname = _text(filename).strip() or "upload"
        suffix = Path(fname).suffix[:8]
        safe = _slug(Path(fname).stem) + suffix
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = folder / f"{ts}-{safe}"
        path.write_bytes(bytes(data))
        meta = {
            "ts": time.time(),
            "name": fname,
            "path": str(path).replace("\\", "/"),
            "category": cat,
            "bytes": len(data),
            "review": "pending",
        }
        meta_path = SOURCES / f"{ts}-{_slug(fname)}.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return {"ok": True, **meta}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def _stat_or_none(p: Path):
    try:
        return p.stat()
    except OSError:
        return None


def list_library(limit: int = 80) -> dict:
    root = str(RESEARCH).replace("\\", "/")
    try:
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 80
        limit = max(0, min(limit, 500))

        ensure()
        drafts, papers, sources = [], [], []

        draft_hits = [(p, st) for p in DRAFTS.rglob("*.md") if (st := _stat_or_none(p)) is not None]
        draft_hits.sort(key=lambda t: t[1].st_mtime, reverse=True)
        for p, st in draft_hits[:limit]:
            drafts.append(
                {
                    "name": p.name,
                    "path": str(p).replace("\\", "/"),
                    "category": p.parent.name,
                    "mtime": st.st_mtime,
                }
            )

        paper_hits = [
            (p, st) for p in PAPERS.rglob("*") if p.is_file() and (st := _stat_or_none(p)) is not None
        ]
        paper_hits.sort(key=lambda t: t[1].st_mtime, reverse=True)
        for p, st in paper_hits[:limit]:
            papers.append(
                {
                    "name": p.name,
                    "path": str(p).replace("\\", "/"),
                    "category": p.parent.name,
                    "mtime": st.st_mtime,
                    "bytes": st.st_size,
                }
            )

        source_hits = [(p, st) for p in SOURCES.glob("*.json") if (st := _stat_or_none(p)) is not None]
        source_hits.sort(key=lambda t: t[1].st_mtime, reverse=True)
        for p, _st in source_hits[:limit]:
            try:
                sources.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                sources.append({"path": str(p).replace("\\", "/")})

        return {"ok": True, "drafts": drafts, "papers": papers, "sources": sources, "root": root}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200], "drafts": [], "papers": [], "sources": [], "root": root}


def certify_source(path_or_name=None, *, note: str = "") -> dict:
    try:
        name = _text(path_or_name).strip()
        if not name:
            return {"ok": False, "error": "path or name required"}
        ensure()
        target = None
        for p in SOURCES.glob("*.json"):
            try:
                if name in p.name or name in p.read_text(encoding="utf-8", errors="ignore"):
                    target = p
                    break
            except OSError:
                continue
        if not target:
            return {"ok": False, "error": "source not found"}
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            return {"ok": False, "error": "source metadata is corrupted"}
        data["review"] = "certified"
        data["certified_at"] = time.time()
        data["note"] = _text(note)[:200]
        target.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return {"ok": True, "source": data}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


# --- URL classification + arXiv/GitHub metadata lookup -----------------
#
# We never fetch an arbitrary user-supplied host: outbound calls only ever
# go to the two fixed, hardcoded endpoints below (export.arxiv.org and
# api.github.com), never to the URL the caller passed in. That keeps this
# safe against SSRF even though the input URL is untrusted.

_ARXIV_NEW_ID_RE = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$")
_ARXIV_OLD_ID_RE = re.compile(r"^[a-z-]+(\.[A-Za-z]{2})?/\d{7}(v\d+)?$", re.I)
_ARXIV_PATH_RE = re.compile(r"/(?:abs|pdf)/([^?#]+)", re.I)
_GITHUB_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _looks_like_arxiv_id(s: str) -> bool:
    return bool(_ARXIV_NEW_ID_RE.match(s) or _ARXIV_OLD_ID_RE.match(s))


def _extract_arxiv_id(url_or_id) -> str | None:
    """Pull an arXiv id out of a bare id or an arxiv.org /abs/ or /pdf/ URL."""
    s = _text(url_or_id).strip()
    if not s:
        return None
    if _looks_like_arxiv_id(s):
        return s
    full = s if "://" in s else f"https://{s}"
    try:
        parsed = urllib.parse.urlparse(full)
    except ValueError:
        return None
    m = _ARXIV_PATH_RE.search(parsed.path)
    if not m:
        return None
    ident = m.group(1)
    if ident.lower().endswith(".pdf"):
        ident = ident[:-4]
    ident = ident.strip("/")
    return ident or None


def _extract_github_repo(url) -> tuple[str, str] | None:
    """Pull (owner, repo) out of a github.com URL."""
    s = _text(url).strip()
    if not s:
        return None
    full = s if "://" in s else f"https://{s}"
    try:
        parsed = urllib.parse.urlparse(full)
    except ValueError:
        return None
    parts = [seg for seg in parsed.path.split("/") if seg]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not _GITHUB_SEGMENT_RE.match(owner) or not _GITHUB_SEGMENT_RE.match(repo):
        return None
    return owner, repo


def classify_url(url=None) -> dict:
    """Classify a URL as arxiv / github / generic. Never raises.

    Returns {"ok": False, "error": ...} for empty/malformed input, else
    {"ok": True, "kind": "arxiv"|"github"|"generic", "url": <normalized>, ...}.
    """
    u = _text(url).strip()
    if not u:
        return {"ok": False, "error": "url required"}
    if any(ch.isspace() for ch in u):
        return {"ok": False, "error": "invalid url"}
    full = u if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u) else f"https://{u}"
    try:
        parsed = urllib.parse.urlparse(full)
    except ValueError:
        return {"ok": False, "error": "invalid url"}
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or "." not in host:
        return {"ok": False, "error": "invalid url"}

    if host == "arxiv.org" or host.endswith(".arxiv.org"):
        return {"ok": True, "kind": "arxiv", "id": _extract_arxiv_id(full), "url": full}
    if host == "github.com" or host.endswith(".github.com"):
        repo_ref = _extract_github_repo(full)
        owner, repo = repo_ref if repo_ref else (None, None)
        return {"ok": True, "kind": "github", "owner": owner, "repo": repo, "url": full}
    return {"ok": True, "kind": "generic", "url": full}


def fetch_arxiv_metadata(url_or_id=None, *, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Fetch arXiv paper metadata (title/authors/summary) via the export API.

    Accepts either a bare id ("2301.12345") or an arxiv.org /abs/ or /pdf/
    URL. Always returns a dict with an "ok" field; never raises.
    """
    arxiv_id = _extract_arxiv_id(url_or_id)
    if not arxiv_id:
        return {"ok": False, "error": "not a recognizable arXiv id or url"}
    api_url = "http://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": arxiv_id})
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"arxiv fetch failed: HTTP {e.code}", "id": arxiv_id}
    except urllib.error.URLError as e:
        return {"ok": False, "error": f"arxiv fetch failed: {str(e.reason)[:160]}", "id": arxiv_id}
    except Exception as e:
        return {"ok": False, "error": str(e)[:160], "id": arxiv_id}

    try:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(raw)
        entry = root.find("atom:entry", ns)
        if entry is None:
            return {"ok": False, "error": "no arxiv entry for id", "id": arxiv_id}
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ]
        published = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
        if not title:
            return {"ok": False, "error": "arxiv id not found", "id": arxiv_id}
        return {
            "ok": True,
            "id": arxiv_id,
            "title": re.sub(r"\s+", " ", title),
            "summary": re.sub(r"\s+", " ", summary),
            "authors": [a for a in authors if a],
            "published": published,
            "abs_url": f"https://arxiv.org/abs/{arxiv_id}",
            "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
        }
    except ET.ParseError as e:
        return {"ok": False, "error": f"could not parse arxiv response: {str(e)[:120]}", "id": arxiv_id}
    except Exception as e:
        return {"ok": False, "error": str(e)[:160], "id": arxiv_id}


def fetch_github_metadata(url=None, *, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Fetch repo metadata from api.github.com for a github.com URL. No auth."""
    repo_ref = _extract_github_repo(url)
    if not repo_ref:
        return {"ok": False, "error": "not a recognizable GitHub repo url"}
    owner, repo = repo_ref
    api_url = f"https://api.github.com/repos/{owner}/{repo}"
    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"ok": False, "error": "repo not found", "owner": owner, "repo": repo}
        if e.code in (403, 429):
            return {"ok": False, "error": "github rate limit or forbidden", "owner": owner, "repo": repo}
        return {"ok": False, "error": f"github fetch failed: HTTP {e.code}", "owner": owner, "repo": repo}
    except urllib.error.URLError as e:
        return {"ok": False, "error": f"github fetch failed: {str(e.reason)[:160]}", "owner": owner, "repo": repo}
    except Exception as e:
        return {"ok": False, "error": str(e)[:160], "owner": owner, "repo": repo}

    try:
        data = json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception as e:
        return {"ok": False, "error": f"could not parse github response: {str(e)[:120]}", "owner": owner, "repo": repo}
    if not isinstance(data, dict):
        return {"ok": False, "error": "unexpected github response shape", "owner": owner, "repo": repo}
    license_info = data.get("license") or {}
    return {
        "ok": True,
        "owner": owner,
        "repo": repo,
        "full_name": data.get("full_name") or f"{owner}/{repo}",
        "description": data.get("description") or "",
        "stars": data.get("stargazers_count") or 0,
        "forks": data.get("forks_count") or 0,
        "language": data.get("language") or "",
        "license": license_info.get("spdx_id") or "" if isinstance(license_info, dict) else "",
        "html_url": data.get("html_url") or f"https://github.com/{owner}/{repo}",
        "homepage": data.get("homepage") or "",
        "default_branch": data.get("default_branch") or "",
        "topics": data.get("topics") or [],
    }


def fetch_url_metadata(url=None, *, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Classify a URL, then fetch structured metadata for arXiv/GitHub links.

    Generic URLs are classified (kind="generic") but not fetched — this repo
    intentionally never does an outbound fetch of an arbitrary caller-supplied
    host. Always returns a dict with an "ok" field; never raises.
    """
    info = classify_url(url)
    if not info.get("ok"):
        return info
    kind = info["kind"]
    if kind == "arxiv":
        if not info.get("id"):
            return {"ok": False, "error": "could not find an arXiv id in the url", "kind": "arxiv", "url": info["url"]}
        result = fetch_arxiv_metadata(info["id"], timeout=timeout)
        result["kind"] = "arxiv"
        return result
    if kind == "github":
        if not info.get("owner") or not info.get("repo"):
            return {"ok": False, "error": "could not find an owner/repo in the url", "kind": "github", "url": info["url"]}
        result = fetch_github_metadata(info["url"], timeout=timeout)
        result["kind"] = "github"
        return result
    return {"ok": True, "kind": "generic", "url": info["url"]}


def seed_agents() -> dict:
    """Ensure OpenResearch and OpenVertex agents exist."""
    try:
        import agent_store

        agent_store.init()
        existing = {a.get("name") for a in agent_store.list_agents(50)}
        created = []
        if "OpenResearch" not in existing:
            a = agent_store.create_agent(
                "OpenResearch",
                kind="research",
                skill_pack="research",
                tools=["web_search", "vault_read", "vault_write", "audit_append", "session_summarize"],
                config={"format": "arxiv", "anti_slop": True, "apa_check": True},
            )
            created.append(a.get("id"))
        if "OpenVertex" not in existing:
            a = agent_store.create_agent(
                "OpenVertex",
                kind="routing",
                skill_pack="research",
                tools=["vault_read", "vault_write", "audit_append"],
                config={"dual_brain": True, "verify": True},
            )
            created.append(a.get("id"))
        return {"ok": True, "created": created}
    except Exception as e:
        return {"ok": False, "error": str(e)[:160]}
