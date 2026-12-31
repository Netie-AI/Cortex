"""The first visit: every value of the sheet once, without Docker or a database, and never more than reading."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from plant import look, sheet
from plant.simulator import Simulator, World
from tests.plant_base import free_port

TEXT = (Path(sheet.__file__).parent / "made_up.csv").read_text(encoding="utf-8")


def plant_of(sim: Simulator, *changes: tuple[str, str]) -> sheet.Plant:
    text = TEXT
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    text = text.replace("simulator:5020", f"127.0.0.1:{sim.ports['modbus']}").replace("simulator:4840", f"127.0.0.1:{sim.ports.get('opcua', free_port())}")
    return sheet.read("s.csv", text.encode())


def seen(*changes: tuple[str, str], opcua: bool = False, world: World | None = None) -> tuple[dict[tuple[str, str], look.Seen], Simulator, str]:
    if opcua:
        pytest.importorskip("asyncua")

    async def go() -> tuple[dict[tuple[str, str], look.Seen], Simulator, str]:
        sim = Simulator(world or World())
        await sim.start(opcua=free_port() if opcua else None)
        try:
            plant = plant_of(sim, *changes)
            every = await look.look(plant, wait=0.5)
            return {(s.machine, s.signal.metric): s for s in every}, sim, look.tell(plant, every)
        finally:
            await (sim.stop() if opcua else sim.modbus.stop())

    return asyncio.run(go())


def test_every_value_is_what_the_machine_shows_and_nothing_is_written() -> None:
    got, sim, text = seen(opcua=True)
    assert len(got) == 18 and not [s.wrong for s in got.values() if s.wrong]
    now = sim.world.values()
    assert got["Press 1", "oil"].value == pytest.approx(now["press-1"]["oil"], abs=0.5)
    assert got["Press 1", "power"].value == pytest.approx(now["press-1"]["power"], abs=3)  # an int16, times 0.1
    assert got["Cold room", "temperature"].value == pytest.approx(now["cold-room-1"]["temperature"], abs=0.5)
    assert "18 of 18 values came and can be right" in text and "(made up)" in text
    assert sim.look()["write_tries"] == 0 and sum(sim.modbus.reads.values()) == 13


class Warm(World):
    """Press 1 with one oil temperature that stays, because what a wrong word order gives hangs on the digits."""

    def __init__(self, oil: float) -> None:
        super().__init__()
        self.oil = oil

    def values(self) -> dict[str, dict[str, Any]]:
        v = super().values()
        v["press-1"]["oil"] = self.oil
        return v


# 54.2 the wrong way round is -107614912, outside the limits. 54.25 is 2.4e-41, inside them, and as wrong.
@pytest.mark.parametrize(("oil", "said"), [(54.2, "cannot be right, the sheet says least -20 and most 200"), (54.25, "is next to nothing")])
def test_a_wrong_word_order_is_found_and_the_right_one_named(oil: float, said: str) -> None:
    got, _, text = seen(("float32,ABCD", "float32,CDAB"), world=Warm(oil))
    assert got["Press 1", "oil"].wrong.startswith(said) and f"ABCD gives {oil}" in got["Press 1", "oil"].wrong
    assert "WRONG  Oil temperature" in text


def test_a_register_that_is_not_there_does_not_hide_the_others() -> None:
    got, _, _ = seen(("press-1,,,,,fault,Fault,,fault,modbus,simulator:5020,1,40002", "press-1,,,,,fault,Fault,,fault,modbus,simulator:5020,1,40500"))
    assert got["Press 1", "fault"].wrong == "slave 1 refused: it has no such register"
    assert got["Press 1", "fault"].value is None
    assert not got["Press 1", "pieces"].wrong and not got["Press 2", "fault"].wrong


def test_a_silent_machine_is_said_so_and_the_next_one_is_read() -> None:
    world = World()
    world.silent.add("press-1")
    got, _, _ = seen(world=world)
    assert "slave 1 does not answer" in got["Press 1", "running"].wrong
    assert not got["Press 2", "running"].wrong


def test_an_address_with_nobody_there() -> None:
    got, _, text = seen(("simulator:5020", f"127.0.0.1:{free_port()}"))
    assert got["Press 1", "power"].wrong.startswith("nothing answers at")
    assert got["Compressor", "beat"].wrong and "0 of 18 values came" in text


def test_a_login_that_is_not_set_is_asked_for_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("asyncua")
    monkeypatch.delenv("OPC_MAIN_USER", raising=False)
    s = sheet.Signal(1, "t", "T", "", "", "opcua", "opc.tcp://127.0.0.1:1", node="ns=2;s=T", login="MAIN")
    group = [look.Seen("M", s)]
    asyncio.run(look.opcua(s.address, s.login, group, 0.5))
    assert group[0].wrong == "set OPC_MAIN_USER and OPC_MAIN_PASSWORD first"


def test_a_wrong_sheet_asks_no_machine(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "plant.csv"
    bad.write_text(TEXT.replace(",40001,uint16", ",100,uint16", 1), encoding="utf-8")
    assert look.main([str(bad)]) == 1
    assert "No machine was asked." in capsys.readouterr().out
