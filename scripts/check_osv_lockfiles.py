#!/usr/bin/env python3
"""Fail on new high/critical OSV advisories in lock files.

Queries api.osv.dev for every package version in ``uv.lock`` and
``requirements/image-*.lock.txt``. GitHub HIGH/CRITICAL, or else a CVSS v3
base score of 7.0 or more, must be listed in ``scripts/osv_high_baseline.txt``.
That file is shrink-only: a listed id that is gone, or a finding that is not
listed, fails. Unreachable OSV is a failure, not a pass.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]
OSV_QUERYBATCH = "https://api.osv.dev/v1/querybatch"
BATCH = 80
TIMEOUT_S = 60
HIGH_CVSS = 7.0
LOCKFILES = (
    "uv.lock",
    "requirements/image-constructor.lock.txt",
    "requirements/image-core.lock.txt",
    "requirements/image-full.lock.txt",
)
BASELINE = ROOT / "scripts" / "osv_high_baseline.txt"
PROJECT_NAME = "netie"


QueryFn = Callable[[list[dict]], list[dict]]
_REQ_LINE = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;\\]+)"
)


def canonicalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def packages_from_uv_lock(path: Path) -> list[tuple[str, str]]:
    lock = tomllib.loads(path.read_text(encoding="utf-8"))
    out: list[tuple[str, str]] = []
    for pkg in lock.get("package", []):
        name = str(pkg.get("name") or "")
        version = str(pkg.get("version") or "")
        if not name or not version:
            continue
        if canonicalize_name(name) == PROJECT_NAME:
            continue
        out.append((name, version))
    return out


def packages_from_pip_lock(path: Path) -> list[tuple[str, str]]:
    logical: list[str] = []
    buf = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1] + " "
            continue
        line = (buf + stripped).strip()
        buf = ""
        logical.append(line)
    if buf.strip():
        logical.append(buf.strip())
    pins = {}
    for line in logical:
        match = _REQ_LINE.match(line)
        if match:
            pins[canonicalize_name(match.group("name"))] = match.group("version")
    return [(name, version) for name, version in sorted(pins.items())]


def lockfile_packages(root: Path) -> dict[str, list[tuple[str, str]]]:
    found: dict[str, list[tuple[str, str]]] = {}
    for rel in LOCKFILES:
        path = root / rel
        if not path.is_file():
            continue
        if rel.endswith("uv.lock"):
            found[rel] = packages_from_uv_lock(path)
        else:
            found[rel] = packages_from_pip_lock(path)
    return found


def _cvss3_base(vector: str) -> float | None:
    if not vector.startswith("CVSS:3"):
        return None
    parts: dict[str, str] = {}
    for item in vector.split("/")[1:]:
        key, _, value = item.partition(":")
        if key and value:
            parts[key] = value
    av = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}.get(parts.get("AV", ""), 0.0)
    ac = {"L": 0.77, "H": 0.44}.get(parts.get("AC", ""), 0.0)
    ui = {"N": 0.85, "R": 0.62}.get(parts.get("UI", ""), 0.0)
    cia = {"H": 0.56, "L": 0.22, "N": 0.0}
    conf = cia.get(parts.get("C", ""), 0.0)
    integ = cia.get(parts.get("I", ""), 0.0)
    avail = cia.get(parts.get("A", ""), 0.0)
    scope = parts.get("S", "U")
    if scope == "C":
        pr = {"N": 0.85, "L": 0.68, "H": 0.50}.get(parts.get("PR", ""), 0.0)
    else:
        pr = {"N": 0.85, "L": 0.62, "H": 0.27}.get(parts.get("PR", ""), 0.0)
    iss = 1 - (1 - conf) * (1 - integ) * (1 - avail)
    if iss == 0:
        impact = 0.0
    elif scope == "C":
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
    else:
        impact = 6.42 * iss
    exploitability = 8.22 * av * ac * pr * ui
    if impact <= 0:
        return 0.0
    if scope == "C":
        score = min(1.08 * (impact + exploitability), 10.0)
    else:
        score = min(impact + exploitability, 10.0)
    return int(score * 10 + 0.5) / 10.0


def max_cvss(vuln: dict) -> float:
    best = 0.0
    for row in vuln.get("severity") or []:
        if not isinstance(row, dict):
            continue
        raw = str(row.get("score") or "")
        parsed = _cvss3_base(raw)
        if parsed is not None:
            best = max(best, parsed)
            continue
        try:
            best = max(best, float(raw))
        except ValueError:
            continue
    return best


def is_high_or_critical(vuln: dict) -> bool:
    spec = vuln.get("database_specific") or {}
    sev = str(spec.get("severity") or "").upper()
    if sev in {"HIGH", "CRITICAL"}:
        return True
    if sev in {"MEDIUM", "MODERATE", "LOW"}:
        return False
    return max_cvss(vuln) >= HIGH_CVSS


def vuln_id(vuln: dict) -> str:
    aliases = [str(a) for a in (vuln.get("aliases") or [])]
    ghsa = [a for a in [str(vuln.get("id") or ""), *aliases] if a.startswith("GHSA-")]
    if ghsa:
        return ghsa[0]
    return str(vuln.get("id") or "")


def _post_querybatch(queries: list[dict]) -> list[dict]:
    body = json.dumps({"queries": queries}).encode("utf-8")
    req = urllib.request.Request(
        OSV_QUERYBATCH,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OSV querybatch failed: {exc}") from exc
    results = payload.get("results")
    if not isinstance(results, list) or len(results) != len(queries):
        raise RuntimeError("OSV querybatch returned a mismatched result set")
    return results


def query_osv(queries: list[dict], query_fn: QueryFn | None = None) -> list[dict]:
    send = query_fn or _post_querybatch
    out: list[dict] = []
    for i in range(0, len(queries), BATCH):
        out.extend(send(queries[i : i + BATCH]))
    return out


def findings(
    root: Path,
    query_fn: QueryFn | None = None,
) -> list[tuple[str, str, str, str]]:
    """Return (vuln_id, lockfile, name==version, summary) for high/critical hits."""
    queries: list[dict] = []
    owners: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for lockfile, packages in lockfile_packages(root).items():
        for name, version in packages:
            key = (lockfile, canonicalize_name(name), version)
            if key in seen:
                continue
            seen.add(key)
            queries.append(
                {"package": {"name": name, "ecosystem": "PyPI"}, "version": version}
            )
            owners.append((lockfile, name, version))
    if not queries:
        return []
    results = query_osv(queries, query_fn)
    hits: list[tuple[str, str, str, str]] = []
    for (lockfile, name, version), result in zip(owners, results, strict=True):
        for vuln in result.get("vulns") or []:
            if not is_high_or_critical(vuln):
                continue
            ident = vuln_id(vuln)
            if not ident:
                continue
            summary = str(vuln.get("summary") or ident).splitlines()[0][:120]
            hits.append((ident, lockfile, f"{name}=={version}", summary))
    hits.sort()
    return hits


def load_baseline(path: Path) -> list[str]:
    if not path.is_file():
        return []
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line)
    return out


def run(root: Path | None = None, query_fn: QueryFn | None = None) -> list[str]:
    root = root or ROOT
    baseline_path = root / "scripts" / "osv_high_baseline.txt"
    listed = load_baseline(baseline_path)
    listed_set = set(listed)
    if len(listed_set) != len(listed):
        return ["osv_high_baseline.txt: duplicate ids"]
    try:
        hits = findings(root, query_fn)
    except (RuntimeError, ValueError) as exc:
        return [str(exc)]
    found_ids = {ident for ident, _, _, _ in hits}
    problems: list[str] = []
    for ident, lockfile, pin, summary in hits:
        if ident not in listed_set:
            problems.append(f"new high/critical OSV {ident} in {lockfile} ({pin}): {summary}")
    for ident in listed:
        if ident not in found_ids:
            problems.append(f"osv_high_baseline.txt: {ident} is not found; remove it")
    return problems


def main() -> int:
    problems = run(ROOT)
    if problems:
        print("OSV LOCKFILE CHECK FAILED:")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("osv lockfile check clean (no new high/critical advisories)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
