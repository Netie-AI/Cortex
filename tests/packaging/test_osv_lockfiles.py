"""New high/critical OSV ids on lock files fail; the baseline may only shrink."""

from __future__ import annotations

from pathlib import Path

from scripts.check_osv_lockfiles import (
    findings,
    is_high_or_critical,
    load_baseline,
    max_cvss,
    packages_from_uv_lock,
    run,
    vuln_id,
)

ROOT = Path(__file__).resolve().parents[2]


def test_transformers_and_filelock_floors_are_locked() -> None:
    import tomllib
    from packaging.version import Version

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    by_name: dict[str, list[str]] = {}
    for pkg in lock["package"]:
        by_name.setdefault(pkg["name"], []).append(pkg["version"])
    assert by_name["filelock"], "uv.lock resolved no filelock"
    assert all(Version(v) >= Version("4.2.1") for v in by_name["filelock"]), by_name["filelock"]
    assert by_name["transformers"], "uv.lock resolved no transformers"
    assert all(Version(v) >= Version("5.25.0") for v in by_name["transformers"]), by_name[
        "transformers"
    ]


def test_github_high_counts_and_moderate_does_not() -> None:
    assert is_high_or_critical({"database_specific": {"severity": "HIGH"}}) is True
    assert is_high_or_critical({"database_specific": {"severity": "CRITICAL"}}) is True
    assert is_high_or_critical({"database_specific": {"severity": "MODERATE"}}) is False
    assert is_high_or_critical(
        {"severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}]}
    ) is True
    assert max_cvss(
        {"severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}]}
    ) >= 9.0


def test_vuln_id_prefers_ghsa() -> None:
    assert vuln_id({"id": "CVE-2026-1", "aliases": ["GHSA-aaaa-bbbb-cccc"]}) == "GHSA-aaaa-bbbb-cccc"
    assert vuln_id({"id": "GHSA-1111-2222-3333"}) == "GHSA-1111-2222-3333"


def test_new_high_finding_fails(tmp_path: Path) -> None:
    _write_tree(tmp_path, uv_lock=_UV, baseline="# empty\n")
    problems = run(tmp_path, query_fn=_high_batch)
    assert any("new high/critical OSV GHSA-test-xxxx-yyyy" in p for p in problems)


def test_baselined_high_passes_and_stale_id_fails(tmp_path: Path) -> None:
    _write_tree(tmp_path, uv_lock=_UV, baseline="GHSA-test-xxxx-yyyy\n")
    assert run(tmp_path, query_fn=_high_batch) == []
    _write_tree(tmp_path, uv_lock=_UV, baseline="GHSA-test-xxxx-yyyy\nGHSA-gone-gone-gone\n")
    problems = run(tmp_path, query_fn=_high_batch)
    assert any("GHSA-gone-gone-gone" in p and "not found" in p for p in problems)


def test_moderate_is_not_a_finding(tmp_path: Path) -> None:
    _write_tree(tmp_path, uv_lock=_UV, baseline="# empty\n")
    assert run(tmp_path, query_fn=_moderate_batch) == []


def test_osv_unreachable_fails_closed(tmp_path: Path) -> None:
    _write_tree(tmp_path, uv_lock=_UV, baseline="# empty\n")

    def boom(_queries: list[dict]) -> list[dict]:
        raise RuntimeError("OSV querybatch failed: network")

    problems = run(tmp_path, query_fn=boom)
    assert problems and "OSV querybatch failed" in problems[0]


def test_uv_lock_parser_skips_the_project() -> None:
    pkgs = packages_from_uv_lock(ROOT / "uv.lock")
    assert pkgs
    assert all(name != "netie" for name, _ in pkgs)


def test_baseline_ids_are_unique() -> None:
    ids = load_baseline(ROOT / "scripts" / "osv_high_baseline.txt")
    assert len(ids) == len(set(ids))


def test_findings_uses_query_fn(tmp_path: Path) -> None:
    _write_tree(tmp_path, uv_lock=_UV, baseline="# empty\n")
    hits = findings(tmp_path, query_fn=_high_batch)
    assert hits[0][0] == "GHSA-test-xxxx-yyyy"


_UV = """\
version = 1
requires-python = ">=3.11"
[[package]]
name = "netie"
version = "2.5.0"
[[package]]
name = "filelock"
version = "3.32.0"
"""


def _high_batch(queries: list[dict]) -> list[dict]:
    return [
        {
            "vulns": [
                {
                    "id": "GHSA-test-xxxx-yyyy",
                    "summary": "planted high advisory",
                    "database_specific": {"severity": "HIGH"},
                }
            ]
        }
        for _ in queries
    ]


def _moderate_batch(queries: list[dict]) -> list[dict]:
    return [
        {
            "vulns": [
                {
                    "id": "GHSA-test-mod-erate",
                    "summary": "planted moderate advisory",
                    "database_specific": {"severity": "MODERATE"},
                }
            ]
        }
        for _ in queries
    ]


def _write_tree(root: Path, *, uv_lock: str, baseline: str) -> None:
    (root / "scripts").mkdir(exist_ok=True)
    (root / "uv.lock").write_text(uv_lock, encoding="utf-8")
    (root / "scripts" / "osv_high_baseline.txt").write_text(baseline, encoding="utf-8")
