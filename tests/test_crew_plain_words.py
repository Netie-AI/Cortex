"""No builder words where a customer reads: names of our programs and of settings stay on the owner's setup screens."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from CortexOS.crew import care, engine_bridge, laptop, trail, vault_client

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
BUILDER = re.compile(r"OpenVault|SearXNG|Cortex(?!OS)|FreeRoute|START_ENGINE|CREW_[A-Z_]+|\(DMS\)|deck-engine\)")
#: Lines of a setup screen that only an owner is shown, or a message to send to whoever installs.
SETUP = {
    "co-vault.js": ("note:", "note: \""),
    "co-computers.js": ("Then tell Netie",),
    "co-web.js": ('Co.access.role !== "owner"',),
}
#: A file name of a program in a command to copy, not words about it.
COMMANDS = ("python -m CortexOS",)


def shown() -> list[tuple[str, str]]:
    found = []
    for path in [*sorted(UI.glob("co-*.js")), UI / "company.js", UI / "shell.js", UI / "signin.js", UI / "app.html", UI / "signin.html"]:
        for line in path.read_text(encoding="utf-8").splitlines():
            code = re.sub(r"/\*.*?\*/|^\s*(?://|\*).*$", "", line)
            if any(mark in code for mark in (*SETUP.get(path.name, ()), *COMMANDS)):
                continue
            for text in re.findall(r'"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`', code):
                # a sentence has a space in it; a setting's name sent in a request has none
                if " " in text and (got := BUILDER.search(text)):
                    found.append((path.name, got[0]))
    return found


def test_no_builder_words_on_a_page() -> None:
    assert shown() == []


def test_no_builder_words_in_what_the_server_says(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("CREW_ENGINE_URL", "CREW_DMS_URL", "CREW_DECK_URL"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    store = care.CareStore(tmp_path)
    said = [f"{x['say']} {x['do']}" for x in (care._engine(store, False), care._business(store, False), care._slides(store, False), care._activity(store, False))]
    said.append(engine_bridge.EngineBridge._unreachable(None, httpx.ConnectError("x")))  # type: ignore[arg-type]
    said += [vault_client.DOWN, vault_client.SEALED, vault_client.NOT_JOINED, vault_client.FAR, vault_client.OLD, *trail.ENGINES.values()]
    said.append(laptop.__file__ and Path(laptop.__file__).read_text(encoding="utf-8").split('return False, "')[1])
    for text in said:
        assert not BUILDER.search(text.split('"')[0]), text[:160]
