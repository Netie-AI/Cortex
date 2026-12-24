"""The one Netie app as it is installed: its image, its compose file, its scripts, and what a new owner sees."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "compose.app.yml"
FIGURE_UNITS = [f"scripts/linux/{n}.service" for n in ("netie-figures", "netie-figures-db", "netie-gate")]
SECRET = re.compile(r"(KEY|TOKEN|PASSWORD|SECRET)\w*\s*[:=]\s*\S", re.IGNORECASE)


def _services() -> dict[str, dict]:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def _code(name: str) -> str:
    return "\n".join(x for x in (ROOT / name).read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("#"))


def test_the_image_runs_as_nobody_special_with_sign_in_on() -> None:
    text = _code("Dockerfile.app")
    assert "AS build" in text and "AS runtime" in text and "@sha256:" in text
    assert "ARG APP_UID=1200" in text and "ARG APP_GID=1200" in text and "USER ${APP_UID}:${APP_GID}" in text
    for setting in ("CREW_SIGNIN=1", "CREW_AUDIENCE=customer", "CREW_DATA_DIR=/data/crew", "CREW_PORT=8020"):
        assert setting in text, setting
    assert "chown -R ${APP_UID}:${APP_GID} /data /backup /home/netie" in text, "the code stays root's"
    assert "/healthz" in text and "CortexOS.crew" in text


def test_only_the_app_can_be_reached() -> None:
    services = _services()
    assert {n for n, s in services.items() if s.get("ports")} == {"door"}
    assert services["door"]["ports"] == ["${NETIE_BIND:-127.0.0.1}:${NETIE_PORT:-8020}:${NETIE_INSIDE_PORT:-8020}"]
    for name in ("app", "deck", "figures", "gate"):
        assert services[name]["network_mode"] == "${NETIE_NETWORK:-service:door}", name
    assert services["figures-db"]["network_mode"] == "none", "it asks for no password, so nothing but its socket may lead to it"
    assert [n for n, s in services.items() if any(str(v).startswith("figures-socket:") for v in s.get("volumes", []))] == ["figures", "figures-db"]
    assert services["vault"]["network_mode"] == "service:door", "OpenVault answers only on 127.0.0.1"
    assert services["deck"]["environment"]["DECK_ENGINE_HOST"] == "127.0.0.1"
    assert services["vault"]["profiles"] == ["vault"], "the vault is a choice"


def test_every_container_is_confined_and_comes_back_after_a_restart() -> None:
    for name, service in _services().items():
        assert service["restart"] == "unless-stopped" and service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"] and service["security_opt"] == ["no-new-privileges:true"], name


@pytest.mark.parametrize(
    "name",
    ["compose.app.yml", "Dockerfile.app", "Dockerfile.figures", "scripts/laptop/start-netie-app.ps1", "scripts/linux/netie-deck.service", *FIGURE_UNITS],
)
def test_no_key_and_no_password_in_the_files(name: str) -> None:
    allowed = {"DMS_REFUSE_DEMO_KEYS=1"}
    for line in _code(name).splitlines():
        found = SECRET.search(line)
        assert found is None or any(a in line for a in allowed), line


def test_the_app_finds_the_business_data_and_nobody_sets_an_id_by_hand() -> None:
    services, text = _services(), COMPOSE.read_text(encoding="utf-8")
    app, figures, gate = (services[n] for n in ("app", "figures", "gate"))
    port, door = app["environment"]["CREW_DMS_URL"].rsplit("127.0.0.1:", 1)[1], app["environment"]["CREW_FIGURES_DOOR"]
    said = dict(zip(figures["command"][1::2], figures["command"][2::2], strict=True))
    assert said == {"--port": port, "--door": door, "--engine": gate["command"][-1]}
    assert "CREW_DMS_SPACE" not in text, "Set up makes the space and keeps it"
    for part in (app, figures, gate):
        assert part["environment"]["NETIE_DATA"] == "${NETIE_DATA:-crew}" and "between:/between" in part["volumes"]
    assert "figures" not in app["depends_on"], "the app works without it"
    for name in ("figures", "gate", "figures-db"):
        assert services[name]["healthcheck"]["test"] and services[name]["mem_limit"], name
    kept = {v.split(":")[0] for n in ("figures", "gate", "figures-db") for v in services[n]["volumes"]}
    assert kept == {"figures", "between", "figures-db", "figures-socket"} <= set(yaml.safe_load(text)["volumes"])


def test_the_business_data_is_built_from_exact_versions() -> None:
    assert re.fullmatch(r"postgres:16\.\d+-alpine@sha256:[0-9a-f]{64}", _services()["figures-db"]["image"])
    image = _code("Dockerfile.figures")
    assert "--require-hashes" in image and "@sha256:" in image and "USER ${APP_UID}:${APP_GID}" in image
    assert "COPY CortexOS/crew/app_parts.py" in image and image.count("CortexOS") == 1, "nothing of the engine but the file with the words"
    lock = (ROOT / "requirements" / "figures.lock.txt").read_text(encoding="utf-8")
    pinned = {m[1].lower().replace("_", "-") for m in re.finditer(r"^([A-Za-z0-9_.-]+)==\S+(?: ;.*)? \\$", lock, re.M)}
    asked = [x for x in (ROOT / "requirements" / "figures.in").read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]
    for line in asked:
        assert re.split(r"[\[<>=]", line)[0].lower().replace("_", "-") in pinned, line
    assert lock.count("--hash=sha256:") > len(pinned)


def test_the_files_that_start_a_part_need_nothing_of_cortexos(tmp_path: Path) -> None:
    """They are copied alone into the image of the business data."""
    text = (ROOT / "CortexOS" / "crew" / "app_parts.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) (CortexOS|packs)", text, re.M)
    done = subprocess.run([sys.executable, "-I", str(ROOT / "CortexOS" / "crew" / "app_parts.py"), "--help"], capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "engine" in done.stdout
    for folder in ("scripts/app", "start"):  # from the checkout, and beside the other file as in the image
        there = tmp_path / folder / "figures.py"
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text((ROOT / "scripts" / "app" / "figures.py").read_text(encoding="utf-8"), encoding="utf-8")
        home = there.parent if folder == "start" else tmp_path / "CortexOS" / "crew"
        home.mkdir(parents=True, exist_ok=True)
        (home / "app_parts.py").write_text(text, encoding="utf-8")
        done = subprocess.run([sys.executable, "-I", str(there), "--help"], capture_output=True, text=True, check=False)
        assert done.returncode == 0 and "save" in done.stdout, done.stderr


@pytest.mark.parametrize("name", FIGURE_UNITS)
def test_the_figure_services_are_confined_and_cannot_see_the_apps_data(name: str) -> None:
    lines = _code(name).splitlines()
    for line in ("NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true", "User=cortex-crew",
                 "InaccessiblePaths=-/var/lib/cortex-crew", "StateDirectory=netie-figures netie-between", "StateDirectoryMode=0700"):
        assert line in lines, line
    assert "0.0.0.0" not in "\n".join(lines)


def test_sign_in_cannot_be_switched_off_from_the_compose_file() -> None:
    assert "CREW_SIGNIN" not in COMPOSE.read_text(encoding="utf-8"), "the image has it on; nothing here changes it"


def test_the_windows_script_stays_on_this_computer_and_on_one_version() -> None:
    text = _code("scripts/laptop/start-netie-app.ps1")
    assert "0.0.0.0" not in text and text.count('"--host", "127.0.0.1"') == 2
    assert '$env:CREW_SIGNIN = "1"' in text and "--frozen" in text
    assert "reset" not in text and "Win32_Process" not in text, "it changes no checkout and stops only what it started"
    parts = [x.split() for x in (ROOT / "requirements" / "app-parts.txt").read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]
    assert parts and all(re.fullmatch(r"[0-9a-f]{40}", p[2]) for p in parts)
    steps = (ROOT / "docs" / "INSTALL_ONE_APP.md").read_text(encoding="utf-8")
    assert [p[0] for p in parts] == ["deck-engine", "dms"] and all(p[2] in steps for p in parts), "the steps name the same versions"


def test_the_deck_service_is_loopback_and_confined() -> None:
    text = _code("scripts/linux/netie-deck.service")
    assert "--host 127.0.0.1 --port 8790" in text and "0.0.0.0" not in text
    for line in ("NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true", "User=netie-deck"):
        assert line in text.splitlines(), line


# -- a real start ----------------------------------------------------------------


def _env(data: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CREW_") and not k.endswith("_API_KEY")}
    return env | {
        "CREW_AUDIENCE": "customer", "CREW_SIGNIN": "1", "CREW_DATA_DIR": str(data), "CREW_OPENVAULT": "0",
        "CREW_ALLOW_OLLAMA": "0", "CREW_LIVE_PROBES": "0", "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    }  # fmt: skip


def test_the_first_owner_reads_the_setup_code_in_the_window(tmp_path: Path) -> None:
    """The sign-in page says that the code is in the window. A listener on the logs had once hidden it there."""
    data, said = tmp_path / "data", tmp_path / "said.txt"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with said.open("wb") as out:
        crew = subprocess.Popen(
            [sys.executable, "-m", "CortexOS.crew", "--port", str(port)], cwd=ROOT, env=_env(data), stdout=out, stderr=out
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(240):
                assert crew.poll() is None, said.read_text(encoding="utf-8")
                try:
                    with opener.open(f"http://127.0.0.1:{port}/healthz", timeout=2) as reply:
                        assert reply.status == 200
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                pytest.fail("Crew did not start")
            code = (data / "signin-setup-code.txt").read_text(encoding="utf-8").strip()
            assert len(code) == 17 and said.read_text(encoding="utf-8").count(code) == 1
        finally:
            crew.terminate()
            crew.wait(timeout=30)


def test_a_slide_maker_that_is_off_is_said_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import outputs

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        monkeypatch.setenv("CREW_DECK_URL", f"http://127.0.0.1:{s.getsockname()[1]}")
        with pytest.raises(outputs.OutputError) as said:
            outputs.render_deck({})
    assert str(said.value).startswith("The deck maker does not answer now.") and "Error" not in str(said.value)


def test_a_backup_needs_no_folder_name_where_crew_knows_it(tmp_path: Path) -> None:
    data, copies = tmp_path / "data", tmp_path / "copies"
    (data / "docs_files").mkdir(parents=True)
    (data / "docs_files" / "a.txt").write_text("kept", encoding="utf-8")
    copies.mkdir()

    def run(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "CortexOS.crew.care_backup", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=False
        )

    made = run("make", "--to", str(copies), env=_env(data))
    assert made.returncode == 0, made.stderr
    (copy,) = copies.glob("netie-*.zip")
    assert str(copy) in made.stdout and "docs_files/a.txt" in zipfile.ZipFile(copy).namelist()
    without = {k: v for k, v in _env(data).items() if k != "CREW_DATA_DIR"}
    assert run("make", "--to", str(copies), env=without).returncode == 2, "it does not guess a folder"
    assert run("restore", str(copy), env=_env(data)).returncode == 2, "and a restore always wants its folder said"
