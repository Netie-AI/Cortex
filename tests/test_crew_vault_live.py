"""The same calls against the real OpenVault, so the small one in ``crew_fake_vault`` cannot drift from it.

Runs when OpenVault is on this machine: ``OPENVAULT_SRC``, or a checkout beside this one, with its
own ``OpenMW/.venv``. It gets an empty folder and a port of its own on loopback, and no way out: nothing
here reaches a provider, a mailbox or the real vault.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from CortexOS.crew import vault_client as vc

ROOT = Path(__file__).resolve().parents[1]
PLANTED = "plnt-live-9Q-w0rd-zz81"


def _source() -> Path | None:
    named = os.environ.get("OPENVAULT_SRC", "").strip()
    for place in ([Path(named)] if named else [ROOT.parent / "openvault", ROOT.parent / "OpenVault"]):
        if (place / "OpenMW/openmw/openvault/vault/vault_items.py").is_file() and (place / "OpenMW/.venv/bin/python").is_file():
            return place / "OpenMW"
    return None


pytestmark = pytest.mark.skipif(_source() is None, reason="no OpenVault with the simple vault on this machine")


@pytest.fixture(scope="module")
def ov(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    home = tmp_path_factory.mktemp("ovhome")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    dead = {k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENVAULT", "OV_"))} | dead | {"OPENVAULT_HOME": str(home), "NO_PROXY": "127.0.0.1"}
    code = (
        "import uvicorn; from openmw.openvault.app import create_app;"
        f"uvicorn.run(create_app(mock_health=True, enable_precheck_loop=False), host='127.0.0.1', port={port})"
    )
    src = _source()
    assert src is not None
    with (home / "log.txt").open("wb") as log:
        proc = subprocess.Popen([str(src / ".venv/bin/python"), "-c", code], cwd=src, env=env, stdout=log, stderr=log)  # noqa: S603
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(240):
            try:
                _post(url, "/api/local/grants", {}, home)
                break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(0.25)
        yield url, home
    finally:
        proc.terminate()
        proc.wait(timeout=20)


def _post(url: str, path: str, body: dict[str, object], home: Path) -> dict[str, object]:
    token = (home / "admin_token").read_text(encoding="utf-8").strip() if (home / "admin_token").is_file() else ""
    req = urllib.request.Request(url + path, json.dumps(body).encode(), {"content-type": "application/json", "X-OpenVault-Admin": token})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as res:
        return dict(json.load(res))


def test_the_whole_way_with_the_real_openvault(ov: tuple[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    url, home = ov
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.setenv("CREW_OPENVAULT_URL", url)
    monkeypatch.setenv(vc.LINK_FILE_ENV, str(tmp_path / "join.json"))
    assert vc.state()["why"] == "not_joined"
    begun = vc.join_start()
    assert vc.join_check()["status"] == "pending"
    _post(url, f"/api/vault/box/join/{begun['open'].rsplit('/', 1)[1]}", {"approve": True, "user_code": begun["code"]}, home)
    assert vc.join_check()["joined"] and vc.state()["ready"]

    assert {"mail", "stripe", "groq"} <= {s["id"] for s in vc.services()}
    mail = {"user": "office@kedai.example", "password": PLANTED, "host": "mail.invalid", "port": 993, "smtp_host": "mail.invalid", "smtp_port": 465}
    with pytest.raises(vc.VaultProblem, match="did not answer") as no:  # there is no such server
        vc.put("mail", "Office", mail)
    assert no.value.why == "no_answer" and vc.items() == []
    ref = vc.put("mail", "Office", mail, untested=True)
    with vc.use(ref, "mail", why="read mail") as fields:
        assert dict(fields) == mail
    who = vc.helper_name("Inbox \u52a9\u624b", "3f2a1b2c9d4e5f60")
    with pytest.raises(vc.VaultProblem) as no, vc.use(ref, who):
        pass
    assert no.value.why == "not_allowed" and "3f2a" not in str(no.value)
    got = vc.allow(ref, who, "2030-01-31")
    with vc.use(ref, who, service="mail"):
        pass
    vc.disallow(ref, next(h["id"] for h in got["helpers"] if h["helper"] == who))
    vc.replace(ref, {"password": PLANTED + "2"}, untested=True)
    with vc.use(ref, "mail") as fields:
        assert fields["password"] == PLANTED + "2" and fields["smtp_port"] == 465
    said = vc.describe(ref)
    assert said and said["ref"] == ref and said["last4"] == "z812"[-4:] and PLANTED not in json.dumps(said)
    assert [u["result"] for u in vc.uses(ref)] == ["used", "replaced", "stopped", "used", "allowed", "refused", "used", "added"]
    named = vc.Named(tmp_path)
    named.put_service("gather:1", "other", "Something", {"key": PLANTED})
    assert named.get("gather:1") == PLANTED
    named.delete("gather:1")

    _post(url, "/api/vault/passphrase", {"passphrase": "four plain words here"}, home)
    _post(url, "/api/vault/lock", {}, home)
    assert vc.state()["why"] == "sealed"
    with pytest.raises(vc.VaultLocked), vc.use(ref, "mail"):
        pass
    _post(url, "/api/vault/unseal", {"passphrase": "four plain words here"}, home)
    assert vc.remove(ref) and vc.describe(ref) is None and vc.items() == []
    for folder in (home, tmp_path):
        for path in folder.rglob("*"):
            assert not path.is_file() or PLANTED.encode() not in path.read_bytes(), path
