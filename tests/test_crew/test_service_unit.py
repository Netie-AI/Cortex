"""The Crew systemd unit is loopback-only, confined, capped and secret-free.

PLAN.md 2.2: Crew runs as a supervised service in the agent VM. PLAN.md 3.1:
that VM is 8 GB / 4 vCPU and shared, so the unit carries hard caps. The unit
is not installed by the repo; this test pins its shape so a later edit cannot
silently open a public bind, drop the sandbox or inline a secret.
"""

from __future__ import annotations

import configparser
import re
import shlex
from pathlib import Path

import pytest

UNIT = Path(__file__).resolve().parents[2] / "scripts" / "linux" / "cortex-crew.service"

FORBIDDEN_PATHS = ("/mnt/user", "/mnt/disk", "/mnt/disks", "docker.sock", "Personal")
SECRET_ASSIGN = re.compile(r"(KEY|TOKEN|PASSWORD|SECRET)\s*=", re.IGNORECASE)


def _text() -> str:
    assert UNIT.is_file(), f"missing unit file: {UNIT}"
    return UNIT.read_text(encoding="utf-8")


def _unit() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string(_text())
    return parser


ENV_WRAPPER = "/usr/bin/env"
STATE_DIR = "cortex-crew"
DATA_DIR = "/var/lib/" + STATE_DIR


def _environment(svc: configparser.SectionProxy) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in shlex.split(svc.get("Environment", "")):
        name, _, value = item.partition("=")
        out[name] = value
    return out


def _exec_argv() -> tuple[dict[str, str], list[str]]:
    """Split ExecStart into the env-wrapper assignments and the real argv."""
    argv = shlex.split(_unit()["Service"]["ExecStart"])
    assert argv[0] == ENV_WRAPPER, "ExecStart must pin CREW_DATA_DIR through /usr/bin/env"
    pinned: dict[str, str] = {}
    rest = argv[1:]
    while rest and "=" in rest[0] and not rest[0].startswith("/"):
        name, _, value = rest.pop(0).partition("=")
        pinned[name] = value
    return pinned, rest


def test_unit_has_the_three_sections() -> None:
    unit = _unit()
    for section in ("Unit", "Service", "Install"):
        assert unit.has_section(section), section


def test_execstart_runs_crew_on_loopback_8020() -> None:
    exec_start = _unit()["Service"]["ExecStart"]
    _, argv = _exec_argv()
    assert argv[0].startswith("/"), "systemd needs an absolute interpreter path"
    assert argv[1:4] == ["-m", "CortexOS.crew", "--host"]
    assert argv[4] == "127.0.0.1"
    assert argv[5:7] == ["--port", "8020"]
    assert "127.0.0.1" in exec_start
    assert "8020" in exec_start
    assert "0.0.0.0" not in exec_start
    assert "0.0.0.0" not in _text()


def test_runs_as_non_root_user() -> None:
    svc = _unit()["Service"]
    for key in ("User", "Group"):
        value = svc.get(key, "").strip()
        assert value, key
        assert value not in {"root", "0"}, key


def test_restart_on_failure() -> None:
    svc = _unit()["Service"]
    assert svc["Restart"] == "on-failure"
    assert svc.get("RestartSec", "").strip()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("NoNewPrivileges", "true"),
        ("ProtectHome", "true"),
        ("ProtectSystem", "strict"),
        ("PrivateTmp", "true"),
    ],
)
def test_hardening(key: str, value: str) -> None:
    assert _unit()["Service"][key] == value


def test_resource_limits() -> None:
    """PLAN 2.2 / 3.1: the agent VM is 8 GB / 4 vCPU and shared, so cap hard."""
    svc = _unit()["Service"]
    assert svc["MemoryMax"] == "3G"
    assert svc["MemorySwapMax"] == "0"
    assert svc["CPUQuota"] == "300%"
    assert svc["TasksMax"] == "256"
    # 3G of 8G, 3 of 4 vCPUs: headroom stays for netie-crew and AirGPT.
    assert int(svc["MemoryMax"].rstrip("G")) < 8
    assert int(svc["CPUQuota"].rstrip("%")) < 400
    for key in ("MemoryMax", "CPUQuota", "TasksMax"):
        assert svc[key].lower() not in {"infinity", ""}, key


def test_data_dir_is_a_systemd_state_directory() -> None:
    svc = _unit()["Service"]
    assert svc["StateDirectory"].split() == [STATE_DIR]
    assert svc["StateDirectoryMode"] == "0700"
    # StateDirectory is the only writable path; no extra ReadWritePaths.
    assert "ReadWritePaths" not in svc
    pinned, _ = _exec_argv()
    assert pinned.get("CREW_DATA_DIR") == DATA_DIR


def test_env_file_cannot_move_crew_data_dir() -> None:
    """EnvironmentFile= overrides Environment= in systemd whatever the order.

    So CREW_DATA_DIR must not live in Environment= (crew.env would win and
    could point it outside the state directory). It is pinned as an argument
    to /usr/bin/env on ExecStart, which applies after the unit environment.
    """
    svc = _unit()["Service"]
    assert "CREW_DATA_DIR" not in _environment(svc)
    assert "STATE_DIRECTORY" not in svc["ExecStart"], "crew.env can override it too"
    pinned, argv = _exec_argv()
    assert pinned == {"CREW_DATA_DIR": DATA_DIR}
    assert argv[0].endswith("/python")


def test_environment_file_is_a_path_with_no_inline_values() -> None:
    env_file = _unit()["Service"]["EnvironmentFile"].lstrip("-")
    assert env_file.startswith("/")
    assert "=" not in env_file


def test_no_secret_assignments_anywhere() -> None:
    for number, line in enumerate(_text().splitlines(), start=1):
        assert not SECRET_ASSIGN.search(line), f"line {number}: {line!r}"


def test_no_forbidden_host_paths() -> None:
    text = _text()
    for needle in FORBIDDEN_PATHS:
        assert needle not in text, needle
