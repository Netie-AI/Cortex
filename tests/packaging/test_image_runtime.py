"""Shipped images run as the NAS uid and do not bake env files."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_SHIPPED = (
    "Dockerfile",
    "Dockerfile.constructor",
    "Dockerfile.core",
    "Dockerfile.full",
)


def test_shipped_images_are_multi_stage_uid_1200() -> None:
    for name in _SHIPPED:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "ARG APP_UID=1200" in text, name
        assert "ARG APP_GID=1200" in text, name
        assert "AS build" in text and "AS runtime" in text, name
        assert "@sha256:" in text, name
        assert "USER ${APP_UID}:${APP_GID}" in text, name
        assert "HEALTHCHECK" in text, name
        assert "chown -R ${APP_UID}:${APP_GID} /app/data/engine /home/cortex" in text, name
        assert "chown -R ${APP_UID}:${APP_GID} /app /home/cortex" not in text, name


def test_healthchecks_keep_existing_routes() -> None:
    core = (ROOT / "Dockerfile.core").read_text(encoding="utf-8")
    full = (ROOT / "Dockerfile.full").read_text(encoding="utf-8")
    ctor = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "8010/health" in core
    assert "8010/health" in full
    assert "/cortex/login" in ctor
    assert (ROOT / "Dockerfile").read_text(encoding="utf-8") == (
        ROOT / "Dockerfile.constructor"
    ).read_text(encoding="utf-8")


def test_dockerignore_excludes_env_files() -> None:
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for needle in (".env", "dev.env", ".git", "**/*.pem", "**/*.key"):
        assert needle in text.splitlines(), needle


def _job(workflow: str, name: str) -> str:
    lines = workflow.splitlines()
    start = next(i for i, line in enumerate(lines) if line == f"  {name}:")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        line = lines[j]
        if (
            line.startswith("  ")
            and not line.startswith("   ")
            and line.endswith(":")
            and not line.startswith("  #")
        ):
            end = j
            break
    return "\n".join(lines[start:end])


def test_ci_smoke_asserts_uid_1200_after_the_test_jobs() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    smoke = _job(workflow, "image-smoke")
    publish = _job(workflow, "publish-image")
    assert "needs: [lint-type-test, crew-tests, base-install, protected-paths]" in smoke
    assert "contents: read" in smoke
    assert "packages: write" not in smoke
    assert "ghcr.io/netie-ai/cortex" in smoke
    assert '!= "1200"' in smoke
    assert "Health.Status" in smoke
    assert "docker push" not in smoke
    assert "needs: [image-smoke]" in publish
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in publish
    assert "contents: read" in publish
    assert "packages: write" in publish
    assert "ghcr.io/netie-ai/cortex:main" in publish
    assert "docker push" in publish
