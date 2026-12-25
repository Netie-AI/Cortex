"""A small made-up plant that speaks Modbus TCP and OPC UA, breaks down now and then, and counts every try to write to it.

    python -m plant.simulator [--host 127.0.0.1] [--modbus 5020] [--opcua 4840] [--look 5080] [--quick]

Nothing here is a real machine. It answers to ``made_up.csv``. ``--quick`` lets the machines stop and start within a minute, for a
proof. ``--look`` answers one address with what is true now and how often anybody tried to write: ``curl 127.0.0.1:5080``.

A try to write is refused, as a machine that is set up well would, and counted by what it asked. The count is the proof that the
collector and everything behind it only reads.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import math
import random
import struct
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

log = logging.getLogger("plant.simulator")

READS = {1: "coil", 2: "discrete", 3: "holding", 4: "input"}
#: Everything in OPC UA that changes something on the other side.
CHANGES = ("Write", "Call", "AddNodes", "DeleteNodes", "AddReferences", "DeleteReferences", "HistoryUpdate")


class World:
    """What each machine does at a moment. It follows from the clock alone, so anybody can work out what was true then."""

    MACHINES = ("press-1", "press-2", "packer-1", "compressor-1")
    PER_MINUTE = {"press-1": 14, "press-2": 11, "packer-1": 6}

    def __init__(self, *, quick: bool = False, clock: Callable[[], float] = time.time, began: float | None = None) -> None:
        self.clock, self.quick = clock, quick
        self.began = clock() if began is None else began
        self.made: dict[str, float] = {"press-1": 184_220.0, "press-2": 90_410.0, "packer-1": 65_480.0}  # the packer's small counter is soon full
        self._at = self.began
        self.frozen: set[str] = set()  # machines whose program hangs while the connection still answers
        self.silent: set[str] = set()  # machines that do not answer at all

    def _stretch(self, device: str, at: float) -> tuple[float, float, int]:
        """(seconds into this round, how long it runs before it stops, the fault it stops with)"""
        spin = self.MACHINES.index(device)
        whole = (50.0 + 7 * spin) if self.quick else (3600.0 + 700 * spin)
        n, into = divmod(at - self.began, whole)
        luck = random.Random(f"{device}:{int(n)}:{self.quick}")
        share = luck.uniform(0.55, 0.7) if self.quick else luck.uniform(0.72, 0.97)
        return into, whole * share, luck.choice((1, 2, 3))

    def runs(self, device: str, at: float | None = None) -> bool:
        into, good, _ = self._stretch(device, self.clock() if at is None else at)
        return into < good

    def fault(self, device: str, at: float | None = None) -> int:
        at = self.clock() if at is None else at
        return 0 if self.runs(device, at) else self._stretch(device, at)[2]

    def count(self) -> None:
        now = self.clock()
        while self._at + 1 <= now:
            self._at += 1
            for device, pace in self.PER_MINUTE.items():
                if self.runs(device, self._at):
                    self.made[device] += pace / 60

    def values(self) -> dict[str, dict[str, Any]]:
        """Everything as a person at the machine would read it."""
        self.count()
        now, on = self.clock(), {d: self.runs(d) for d in self.MACHINES}
        wave = lambda every, by=0.0: math.sin((now - self.began) / every + by)  # noqa: E731
        return {
            **{d: {"running": (2 if wave(400, i) > 0.9 else 1) if on[d] else 0, "fault": self.fault(d), "pieces": int(self.made[d]), "oil": round((54 if on[d] else 41) + 6 * wave(500, i) + i, 2), "power": round((38.5 if on[d] else 2.1) + 1.4 * wave(35, i), 1)} for i, d in enumerate(("press-1", "press-2"))},
            "packer-1": {"running": int(on["packer-1"]), "boxes": int(self.made["packer-1"]) % 65536, "guard": int(self.fault("packer-1") == 1)},
            "compressor-1": {"running": int(on["compressor-1"]), "beat": int(now) % 100_000, "pressure": round((7.2 if on["compressor-1"] else 5.1) + 0.3 * wave(60), 3)},
            "cold-room-1": {"temperature": round(4.0 + 1.5 * wave(900) + (5.0 if wave(5000) > 0.97 else 0), 2), "humidity": round(71 + 4 * wave(700, 2), 1)},
        }  # fmt: skip


def words_of(value: float, kind: str, order: str = "ABCD") -> list[int]:
    """The registers a machine would hold for this value."""
    raw = struct.pack({"uint16": ">H", "int16": ">h", "uint32": ">I", "int32": ">i", "float32": ">f"}[kind], value)
    pairs = [raw[i : i + 2] for i in range(0, len(raw), 2)]
    if order in {"CDAB", "DCBA"}:
        pairs.reverse()
    if order in {"BADC", "DCBA"}:
        pairs = [p[::-1] for p in pairs]
    return [int.from_bytes(p, "big") for p in pairs]


class Registers:
    """What a Modbus master finds, by unit. Anything else is an illegal address, as at a real machine."""

    def __init__(self, world: World) -> None:
        self.world = world

    def look(self, unit: int) -> dict[tuple[str, int], int] | None:
        """None: nobody with this unit answers."""
        v = self.world.values()
        if unit in {1, 2}:
            name = f"press-{unit}"
            if name in self.world.silent:
                return None
            m = v[name]
            holding = {0: [m["running"]], 1: [m["fault"]], 2: words_of(m["pieces"] % 2**32, "uint32", "CDAB"), 10: words_of(m["oil"], "float32")}
            out = {("holding", at + i): w for at, ws in holding.items() for i, w in enumerate(ws)}
            return out | {("input", 12): words_of(round(m["power"] * 10), "int16")[0]}
        if unit == 3 and "packer-1" not in self.world.silent:
            m = v["packer-1"]
            return {("coil", 0): m["running"], ("holding", 0): m["boxes"], ("holding", 1): (m["guard"] << 3) | 0b100001}
        return None


class Modbus:
    """A Modbus TCP server that can only be read."""

    def __init__(self, registers: Registers) -> None:
        self.registers, self.reads, self.tries = registers, Counter[int](), Counter[str]()
        self.server: asyncio.Server | None = None

    async def start(self, host: str, port: int) -> int:
        self.server = await asyncio.start_server(self._serve, host, port)
        return int(self.server.sockets[0].getsockname()[1])

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(asyncio.IncompleteReadError, ConnectionError):
            while True:
                head = await reader.readexactly(7)
                deal, protocol, length, unit = struct.unpack(">HHHB", head)
                if protocol != 0 or not 2 <= length <= 254:
                    break
                pdu = await reader.readexactly(length - 1)
                answer = self.answer(unit, pdu)
                if answer is not None:
                    writer.write(struct.pack(">HHHB", deal, 0, len(answer) + 1, unit) + answer)
                    await writer.drain()
        writer.close()

    def answer(self, unit: int, pdu: bytes) -> bytes | None:
        code = pdu[0]
        if code not in READS:
            # Not one of the four that read. Whatever it is, somebody asked for more than reading.
            self.tries[f"Modbus function {code}"] += 1
            log.warning("refused Modbus function %s for unit %s", code, unit)
            return bytes([code | 0x80, 1])
        self.reads[code] += 1
        held = self.registers.look(unit)
        if held is None:
            return None
        if len(pdu) != 5:
            return bytes([code | 0x80, 3])
        at, count = struct.unpack(">HH", pdu[1:])
        kind = READS[code]
        if not 1 <= count <= (2000 if code < 3 else 125):
            return bytes([code | 0x80, 3])
        found = [held.get((kind, at + i)) for i in range(count)]
        if None in found:
            return bytes([code | 0x80, 2])
        if code >= 3:
            return struct.pack(">BB", code, 2 * count) + b"".join(struct.pack(">H", w) for w in found)
        data = bytearray((count + 7) // 8)
        for i, on in enumerate(found):
            data[i // 8] |= (on or 0) << (i % 8)
        return struct.pack(">BB", code, len(data)) + bytes(data)


class OpcUa:
    """The same plant as an OPC UA server. ``asyncua`` is only needed here."""

    def __init__(self, world: World) -> None:
        self.world, self.tries, self.reads = world, Counter[str](), 0
        self.nodes: dict[str, Any] = {}
        self.server: Any = None
        self._task: asyncio.Task[None] | None = None

    async def start(self, host: str, port: int) -> None:
        from asyncua import Server, ua
        from asyncua.server import uaprocessor

        names = {getattr(ua.ObjectIds, f"{n}Request_Encoding_DefaultBinary"): n for n in (*CHANGES, "Read")}
        plain, this = uaprocessor.UaProcessor._process_message, self

        async def counted(processor: Any, typeid: Any, *rest: Any, **more: Any) -> Any:
            """Counted where the message comes in, before anything decides whether it is allowed."""
            name = names.get(typeid.Identifier) if typeid.NamespaceIndex == 0 else None
            if name == "Read":
                this.reads += 1
            elif name:
                this.tries[f"OPC UA {name}"] += 1
                log.warning("refused OPC UA %s", name)
            return await plain(processor, typeid, *rest, **more)

        uaprocessor.UaProcessor._process_message = counted
        self._undo = lambda: setattr(uaprocessor.UaProcessor, "_process_message", plain)
        server = self.server = Server()
        await server.init()
        server.set_endpoint(f"opc.tcp://{host}:{port}/plant")
        server.set_server_name("A made-up plant")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        space = await server.register_namespace("urn:made-up-plant")
        kinds = {"Compressor.Running": (False, ua.VariantType.Boolean), "Compressor.Beat": (0, ua.VariantType.UInt32), "Compressor.Pressure": (0.0, ua.VariantType.Float), "ColdRoom.Temperature": (0.0, ua.VariantType.Float), "ColdRoom.Humidity": (0.0, ua.VariantType.Double)}
        for name, (value, kind) in kinds.items():
            self.nodes[name] = await server.nodes.objects.add_variable_with_id(ua.NodeId(name, space), ua.QualifiedName(name, space), ua.Variant(value, kind))
        self.kinds = {n: k for n, (_, k) in kinds.items()}
        await self.renew()
        await server.start()
        self._task = asyncio.create_task(self._turn())

    async def renew(self) -> None:
        from asyncua import ua

        v = self.world.values()
        said = {"Compressor.Running": bool(v["compressor-1"]["running"]), "Compressor.Beat": v["compressor-1"]["beat"], "Compressor.Pressure": v["compressor-1"]["pressure"], "ColdRoom.Temperature": v["cold-room-1"]["temperature"], "ColdRoom.Humidity": v["cold-room-1"]["humidity"]}
        for name, value in said.items():
            device = "compressor-1" if name.startswith("Compressor") else "cold-room-1"
            if device in self.world.frozen:
                continue  # it answers with what it had, and says that all is well
            status = ua.StatusCodes.BadSensorFailure if device in self.world.silent else ua.StatusCodes.Good
            await self.nodes[name].write_data_value(ua.DataValue(ua.Variant(value, self.kinds[name]), StatusCode=ua.StatusCode(status)))

    async def _turn(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            await self.renew()

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
        if self.server is not None:
            await self.server.stop()
            self._undo()


class Simulator:
    def __init__(self, world: World | None = None) -> None:
        self.world = world or World()
        self.modbus, self.opcua = Modbus(Registers(self.world)), OpcUa(self.world)
        self.ports: dict[str, int] = {}

    def look(self) -> dict[str, Any]:
        tries = self.modbus.tries + self.opcua.tries
        return {"at": self.world.clock(), "write_tries": sum(tries.values()), "tries": dict(tries), "reads": {"modbus": dict(self.modbus.reads), "opcua": self.opcua.reads}, "now": self.world.values()}

    async def start(self, host: str = "127.0.0.1", modbus: int = 0, opcua: int | None = 0) -> None:
        self.ports["modbus"] = await self.modbus.start(host, modbus)
        if opcua is not None:
            await self.opcua.start(host, opcua)
            self.ports["opcua"] = opcua

    async def stop(self) -> None:
        await self.modbus.stop()
        await self.opcua.stop()

    async def tell(self, host: str, port: int) -> None:
        async def one(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(reader.readline(), 5)
                body = json.dumps(self.look()).encode()
                writer.write(b"HTTP/1.0 200 OK\r\ncontent-type: application/json\r\ncontent-length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                await writer.drain()
            writer.close()

        self._teller = await asyncio.start_server(one, host, port)


async def _run(args: argparse.Namespace) -> None:
    sim = Simulator(World(quick=args.quick))
    await sim.start(args.host, args.modbus, args.opcua)
    await sim.tell(args.host, args.look)
    print(f"A made-up plant: Modbus on {args.host}:{args.modbus}, OPC UA on opc.tcp://{args.host}:{args.opcua}/plant, a look at http://{args.host}:{args.look}", flush=True)
    await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="A made-up plant to read from")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--modbus", type=int, default=5020)
    parser.add_argument("--opcua", type=int, default=4840)
    parser.add_argument("--look", type=int, default=5080)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run(args))


if __name__ == "__main__":
    main()
