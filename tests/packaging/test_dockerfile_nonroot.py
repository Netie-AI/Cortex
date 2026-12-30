"""Final-stage USER must not be root unless the path is on the shrink-only baseline."""

from __future__ import annotations

from pathlib import Path

from scripts.check_dockerfile_nonroot import (
    BASELINE,
    final_user,
    is_root_user,
    load_baseline,
    run,
)

ROOT = Path(__file__).resolve().parents[2]


def test_real_tree_final_users_are_non_root_or_baselined() -> None:
    assert run(ROOT) == []


def test_night_shift_runs_as_uid_1000_and_owns_data() -> None:
    text = (ROOT / "night_shift" / "Dockerfile").read_text(encoding="utf-8")
    assert final_user(text) == "1000:1000"
    assert is_root_user(final_user(text)) is False
    assert "mkdir -p /app/data" in text
    assert "chown -R 1000:1000 /app/data /home/nightshift" in text
    assert "HOME=/home/nightshift" in text
    assert "chown -R 1000:1000 /app /home/nightshift" not in text
    assert "USER root" not in text.split("CMD")[0]


def test_missing_user_is_root() -> None:
    assert is_root_user(final_user("FROM python:3.12-slim\nCMD true\n")) is True


def test_user_root_is_root() -> None:
    assert is_root_user(final_user("FROM python:3.12-slim\nUSER root\nCMD true\n")) is True
    assert is_root_user(final_user("FROM python:3.12-slim\nUSER 0:0\nCMD true\n")) is True


def test_last_stage_user_wins() -> None:
    text = "FROM python AS build\nUSER root\nFROM python AS runtime\nUSER 1000:1000\n"
    assert final_user(text) == "1000:1000"


def test_commented_user_is_ignored() -> None:
    text = "FROM python:3.12-slim\n# USER root\nUSER 1000\n"
    assert final_user(text) == "1000"


def test_planted_root_dockerfile_fails(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "dockerfile_root_baseline.txt").write_text("# empty\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nCMD true\n", encoding="utf-8")
    _git_init(tmp_path, ["Dockerfile", "scripts/dockerfile_root_baseline.txt"])
    problems = run(tmp_path)
    assert any("Dockerfile" in p and "root" in p for p in problems)


def test_baselined_offender_passes_and_stale_baseline_fails(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "dockerfile_root_baseline.txt").write_text(
        "Dockerfile\n", encoding="utf-8"
    )
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nCMD true\n", encoding="utf-8")
    _git_init(tmp_path, ["Dockerfile", "scripts/dockerfile_root_baseline.txt"])
    assert run(tmp_path) == []
    (tmp_path / "Dockerfile").write_text(
        "FROM python:3.12-slim\nUSER 1000:1000\nCMD true\n", encoding="utf-8"
    )
    problems = run(tmp_path)
    assert any("not an offender" in p for p in problems)


def test_baseline_file_has_no_live_offenders_on_this_tree() -> None:
    assert load_baseline(BASELINE) == []


def _git_init(root: Path, files: list[str]) -> None:
    import subprocess

    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "add", "--", *files], cwd=root, check=True, capture_output=True)
