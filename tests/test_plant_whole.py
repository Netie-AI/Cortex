"""The whole way on this computer: the made-up plant, the settings that the sheet makes, a collector, PostgreSQL, the views.

The collector here is ``plant/stand_in.py``. Telegraf itself is proved by ``plant/prove.sh`` on a computer with Docker.
"""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from plant import sheet
from plant.simulator import Modbus, Registers, Simulator, World
from plant.stand_in import Collector, ModbusReader, number_of, settings
from tests.plant_base import free_port, fresh, server

SHEET = Path(sheet.__file__).parent / "made_up.csv"
UTC = timezone.utc


@pytest.fixture(scope="module")
def dsn() -> Iterator[str]:
    with server() as where:
        yield where


def plant_at(modbus: int, opcua: int, every: int = 1) -> sheet.Plant:
    text = SHEET.read_text(encoding="utf-8").replace("simulator:5020", f"127.0.0.1:{modbus}").replace("simulator:4840", f"127.0.0.1:{opcua}")
    plant = sheet.read("made_up.csv", text.encode())
    for m in plant.machines:
        for s in m.signals:
            s.every = every
    return plant


class Whole:
    def __init__(self, dsn: str, world: World | None = None) -> None:
        self.sim, self.opcua = Simulator(world or World()), free_port()
        self.dsn = fresh(dsn, "plant_w")

    async def start(self) -> None:
        import psycopg

        await self.sim.start(opcua=self.opcua)
        plant = plant_at(self.sim.ports["modbus"], self.opcua)
        self.db = psycopg.connect(self.dsn, autocommit=True)
        self.db.execute("SET timezone = 'UTC'")
        self.db.execute(sheet.sql(plant).split("on;", 1)[1])
        self.collector = Collector(settings(sheet.telegraf(plant), {}), self.dsn.replace("user=postgres", "user=plant_collector"), flush=0.3)

    async def turn(self) -> None:
        """Every reader once, and what they read goes to the database."""
        for _, reader in self.collector.readers:
            self.collector.buffer += await reader.gather()
        await self.collector.flush_now()

    def all(self, text: str) -> list[Any]:
        return self.db.execute(text).fetchall()

    async def stop(self) -> None:
        for _, reader in self.collector.readers:
            await reader.close()
        self.db.close()
        await self.sim.stop()


def test_what_the_machine_shows_is_what_the_view_says(dsn: str) -> None:
    pytest.importorskip("asyncua")

    async def go() -> None:
        w = Whole(dsn)
        await w.start()
        try:
            await w.sim.opcua.renew()
            before = w.sim.world.values()
            await w.turn()
            after = w.sim.world.values()
            seen = {(m, k): v for m, k, v in w.all("SELECT machine_id, metric, value FROM plant.machine_signals")}
            assert len(seen) == 18
            for device, metrics in before.items():
                for metric, was in metrics.items():
                    low, high = sorted((float(was), float(after[device][metric])))
                    assert low - 0.6 <= seen[device, metric] <= high + 0.6, (device, metric)
            assert all(s == ("runs",) for s in w.all("SELECT state FROM plant.machines_now WHERE tells_state"))
            look = w.sim.look()
            assert look["write_tries"] == 0 and look["reads"]["modbus"] and look["reads"]["opcua"]
        finally:
            await w.stop()

    asyncio.run(go())


def test_a_dead_machine_and_a_hung_one_never_look_alive(dsn: str) -> None:
    pytest.importorskip("asyncua")

    async def go() -> None:
        w = Whole(dsn)
        await w.start()
        try:
            await w.sim.opcua.renew()
            for _, reader in w.collector.readers:
                if isinstance(reader, ModbusReader):
                    reader.wait = 0.3
            w.sim.world.silent |= {"press-2", "cold-room-1"}
            await w.sim.opcua.renew()
            await w.turn()
            now = dict(w.all("SELECT machine_id, state FROM plant.machines_now"))
            assert now == {"press-1": "runs", "press-2": "unknown", "packer-1": "runs", "compressor-1": "runs", "cold-room-1": "unknown"}  # one that is silent silences nobody else
            assert w.all("SELECT count(*) FROM plant.machine_signals WHERE machine_id IN ('press-2', 'cold-room-1') AND read_at IS NOT NULL") == [(0,)]
        finally:
            await w.stop()

    asyncio.run(go())


def test_a_database_that_is_away_loses_nothing(dsn: str) -> None:
    pytest.importorskip("asyncua")

    async def go() -> None:
        w = Whole(dsn)
        await w.start()
        try:
            good, w.collector.dsn = w.collector.dsn, "host=127.0.0.1 port=1 user=x connect_timeout=1"
            for _ in range(3):
                await w.turn()
            assert len(w.collector.buffer) == 54
            w.collector.dsn = good
            await w.collector.flush_now()
            assert w.all("SELECT count(*) FROM plant.readings") == [(54,)] and w.collector.buffer == []
        finally:
            await w.stop()

    asyncio.run(go())


def test_the_readers_run_side_by_side(dsn: str) -> None:
    """As it runs for real, on its own clocks: no reader writes over what another one just read."""
    pytest.importorskip("asyncua")

    async def go() -> None:
        w = Whole(dsn)
        await w.start()
        try:
            task = asyncio.create_task(w.collector.run())
            await asyncio.sleep(5.2)
            task.cancel()
            counts = dict(w.all("SELECT machine_id || '/' || metric, sum(readings) FROM plant.machine_today GROUP BY 1"))
            assert len(counts) == 18 and min(counts.values()) >= 3 and max(counts.values()) - min(counts.values()) <= 1, counts
        finally:
            await w.stop()

    asyncio.run(go())


def test_every_try_to_write_is_counted_and_refused() -> None:
    pytest.importorskip("asyncua")

    async def go() -> None:
        from asyncua import Client, ua

        port, sim = free_port(), Simulator()
        await sim.start(opcua=port)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", sim.ports["modbus"])
            for code, body in ((5, b"\0\0\xff\0"), (6, b"\0\0\0\1"), (15, b"\0\0\0\1\1\1"), (16, b"\0\0\0\1\2\0\1"), (22, b"\0" * 6), (23, b"\0" * 11), (43, b"\x0e\1\0")):
                writer.write(struct.pack(">HHHBB", 7, 0, len(body) + 2, 1, code) + body)
                head = await reader.readexactly(9)
                assert head[7:] == bytes([code | 0x80, 1])
            writer.close()
            async with Client(f"opc.tcp://127.0.0.1:{port}/plant") as client:
                node = client.get_node(ua.NodeId.from_string("ns=2;s=Compressor.Running"))
                with pytest.raises(ua.UaError):
                    await node.write_value(False)
                with pytest.raises(ua.UaError):
                    await client.nodes.server.call_method(ua.NodeId.from_string("ns=0;i=11492"), 1)
                assert (await node.read_value()) in {True, False}
            tries = sim.look()["tries"]
            assert {k: v for k, v in tries.items() if k.startswith("Modbus")} == {f"Modbus function {c}": 1 for c in (5, 6, 15, 16, 22, 23, 43)}
            assert tries["OPC UA Write"] == 1 and tries["OPC UA Call"] >= 1
            assert sim.look()["write_tries"] == sum(tries.values())
        finally:
            await sim.stop()

    asyncio.run(go())


@pytest.mark.parametrize("order", ["ABCD", "CDAB", "BADC", "DCBA"])
@pytest.mark.parametrize(("kind", "value"), [("uint32", 305419896), ("int32", -7), ("float32", 54.5)])
def test_the_four_orders(order: str, kind: str, value: float) -> None:
    from plant.simulator import words_of

    words = words_of(value, kind, order)
    assert number_of(words, kind.upper(), order) == value
    assert order == "ABCD" or number_of(words, kind.upper(), "ABCD") != value  # the wrong order shows
    if kind == "uint32":
        assert {"ABCD": [0x1234, 0x5678], "CDAB": [0x5678, 0x1234], "BADC": [0x3412, 0x7856], "DCBA": [0x7856, 0x3412]}[order] == words


def test_another_modbus_program_reads_the_same() -> None:
    """Our own reader and our own machine could be wrong together, so a third one looks: pymodbus."""
    tcp = pytest.importorskip("pymodbus.client")

    async def go() -> None:
        world = World()
        machine = Modbus(Registers(world))
        port = await machine.start("127.0.0.1", 0)
        client = tcp.AsyncModbusTcpClient("127.0.0.1", port=port)
        await client.connect()
        try:
            kinds, now = client.DATATYPE, world.values()
            pieces = (await client.read_holding_registers(2, count=2, device_id=1)).registers
            assert abs(client.convert_from_registers(pieces, kinds.UINT32, word_order="little") - now["press-1"]["pieces"]) <= 1
            oil = (await client.read_holding_registers(10, count=2, device_id=2)).registers
            assert client.convert_from_registers(oil, kinds.FLOAT32) == pytest.approx(now["press-2"]["oil"], abs=0.1)
            assert (await client.read_coils(0, count=1, device_id=3)).bits[0] is bool(now["packer-1"]["running"])
            assert (await client.read_holding_registers(500, count=1, device_id=1)).isError()
            assert (await client.write_register(0, 1, device_id=1)).isError() and machine.tries == {"Modbus function 6": 1}
        finally:
            client.close()
            await machine.stop()

    asyncio.run(go())


def test_a_stop_of_the_made_up_plant_is_the_stop_in_the_view(dsn: str) -> None:
    """Thirty made-up hours: the clock is ours, so what was true at each second is known."""
    began = datetime.now(UTC).timestamp() - 30 * 3600
    at = [began]
    world = World(clock=lambda: at[0], began=began)

    import psycopg

    name = fresh(dsn, "plant_day")
    rows, truth = [], {}
    machine = Modbus(Registers(world))
    while at[0] < began + 30 * 3600 - 20:
        when = datetime.fromtimestamp(at[0], UTC)
        for unit, device in ((1, "press-1"), (2, "press-2")):
            words = [int.from_bytes(machine.answer(unit, struct.pack(">BHH", 3, i, 1))[2:], "big") for i in (0, 1)]  # type: ignore[index]
            pieces = machine.answer(unit, struct.pack(">BHH", 3, 2, 2))[2:]  # type: ignore[index]
            rows += [(when, "made-up-plant", device, "running", float(words[0]), None), (when, "made-up-plant", device, "fault", float(words[1]), None)]
            rows.append((when, "made-up-plant", device, "pieces", number_of([int.from_bytes(pieces[i : i + 2], "big") for i in (0, 2)], "UINT32", "CDAB"), None))
            truth.setdefault(device, []).append(world.runs(device))
        at[0] += 10
    with psycopg.connect(name, autocommit=True) as db:
        db.execute("SET timezone = 'UTC'")
        db.execute(sheet.sql(plant_at(1, 1, every=10)).split("on;", 1)[1])
        with db.cursor() as cur, cur.copy('COPY intake.readings (ts, site, device_id, metric, value, "Quality") FROM STDIN') as copy:
            for r in rows:
                copy.write_row(r)
        for device, runs in truth.items():
            stops = sum(1 for a, b in zip([True, *runs], runs, strict=False) if a and not b)
            still = 10 * sum(1 for r in runs[:-1] if not r)
            got = db.execute("SELECT count(*), sum(seconds), min(stop_reason) FROM plant.machine_stops WHERE machine_id = %s", (device,)).fetchone()
            assert got[0] == stops > 5 and got[1] == pytest.approx(still, abs=1) and got[2]
            days = db.execute("SELECT sum(running_s) + sum(stopped_s) + sum(unknown_s), sum(stops), sum(made) FROM plant.machine_days WHERE machine_id = %s", (device,)).fetchone()
            assert days[0] == pytest.approx(10 * (len(runs) - 1), abs=1) and days[1] == stops
            counted = [r[4] for r in rows if r[2] == device and r[3] == "pieces"]
            assert days[2] == counted[-1] - counted[0] > 1000


def test_the_look_says_how_often_it_was_read_and_written(tmp_path: Path) -> None:
    async def go() -> dict[str, Any]:
        sim, port = Simulator(), free_port()
        await sim.start(opcua=None)
        await sim.tell("127.0.0.1", port)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET / HTTP/1.0\r\n\r\n")
        body = (await reader.read()).split(b"\r\n\r\n", 1)[1]
        writer.close()
        await sim.modbus.stop()
        return dict(json.loads(body))

    assert asyncio.run(go())["write_tries"] == 0
