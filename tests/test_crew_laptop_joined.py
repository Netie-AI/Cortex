"""My laptop inside the whole app: sign-in, the real runtime, a card in the chat, the real link program. It waits for the lines under
"For the joiner" in docs/COMPANY_APP_7.md and is skipped until they are there."""

from __future__ import annotations

import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from CortexOS.crew import laptop, pointer_hands
from CortexOS.crew.config import CrewSettings
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.server import COMPANY_PAGES, create_app
from tests.crew_laptop_dev import Child
from tests.test_crew.conftest import FakeBridge
from tests.test_crew.test_pointer_bridge_attack import _tc
from tests.test_crew_laptop_whole import clear, until
from tests.test_crew_signin import PASSWORD, env  # noqa: F401 - fixture

pytestmark = pytest.mark.skipif("laptop" not in COMPANY_PAGES, reason="the page is not joined to the app yet")


@pytest.fixture()
def crew(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Any]:  # noqa: F811
    env.setattr(laptop, "_current", None)
    env.setenv("CREW_UI_PLAIN", "1")  # this asks which files the page loads; the packed page has its own tests
    env.setattr(pointer_hands, "QUIET_S", 0.0)
    offered: set[str] = set()

    async def think(model: str, messages: list[dict[str, Any]], *, tools: Any = None, **_kw: Any) -> LLMResult:
        """A helper that looks, does one step, and says so."""
        offered.update(t["function"]["name"] for t in tools or [])
        last = max(n for n, m in enumerate(messages) if m["role"] == "user")
        said = [str(m["content"]) for m in messages[last:] if m["role"] == "tool"]
        if not said:
            return LLMResult(tool_calls=[_tc("mcp_pointer_desktop_see", window="excel")])
        look = re.search(r"look (\S+) w2 ", said[0])
        if len(said) == 1 and look:
            return LLMResult(tool_calls=[_tc("mcp_pointer_desktop_do", look=look[1], steps=[{"ref": "r12", "act": "type", "text": "20"}])])
        return LLMResult(text="It is in B3." if look else "The laptop is off.")

    made = create_app(CrewSettings(data_dir=tmp_path / "crew", port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=True), llm_chat=think, bridge=FakeBridge())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    laptop.current().gate = clear
    yield made, offered, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(8)
    laptop._current = None


def test_from_the_chat_to_the_laptop_and_back(crew: Any, tmp_path: Path) -> None:
    made, offered, base = crew
    jia = httpx.Client(base_url=base, headers={"origin": base}, timeout=20)
    code = made.state.signin.setup_path.read_text(encoding="ascii").strip()
    assert jia.post("/crew/signin/setup", json={"code": code, "name": "Jia Oh", "email": "jia@example.test", "password": PASSWORD}).status_code == 200
    assert jia.get("/crew/bots/status").json()["pointer"]["available"] is False
    assert "co-laptop.js" in jia.get("/app").text and jia.get("/co-laptop.js").status_code == 200 and jia.get("/co-laptop.css").status_code == 200
    child = Child(tmp_path / "laptop", base)
    try:
        child.shows("Not paired")
        child.type(jia.post("/crew/laptop/code").json()["code"])
        child.shows("Paired for Jia Oh")
        child.type("allow excel")
        until(lambda: jia.get("/crew/bots/status").json()["pointer"]["available"])
        space = jia.post("/crew/bots", json={"name": "Stock helper"}).json()["id"]
        assert jia.post(f"/crew/spaces/{space}/messages", json={"text": "put 20 in B3"}).status_code < 300
        card = until(lambda: jia.get("/crew/confirms", params={"space_id": space}).json())[0]
        assert card["args"]["plain"] == ['Replace what is in the cell "B3" with "20"'] and child.acts() == []
        assert jia.post(f"/crew/confirms/{card['id']}", json={"approved": True}).status_code == 200
        until(lambda: any(j["kind"] == "do" and j["ok"] for j in jia.get("/crew/laptop").json()["today"]))
        assert child.acts() == ["type B3 20"] and "mcp_pointer_desktop_do" in offered and "mcp_pointer_pointer_act" not in offered
        child.shows("Stock helper, with the yes of Jia Oh")
        until(lambda: any(m["content"].startswith("It is in B3") for m in jia.get(f"/crew/spaces/{space}/messages").json()))
        # The laptop is closed: the helper is told in plain words, and nothing asks for a yes.
        child.end()
        until(lambda: "off, asleep" in jia.get("/crew/bots/status").json()["pointer"]["detail"], 15)
        jia.post(f"/crew/spaces/{space}/messages", json={"text": "and again"})
        until(lambda: any(m["role"] == "tool" and "is off, asleep or without a network" in m["content"] for m in jia.get(f"/crew/spaces/{space}/messages").json()))
    finally:
        child.end()
