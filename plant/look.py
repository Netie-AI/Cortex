"""Read every value of a sheet once and show it, before anything is installed. For the first visit, with a laptop at the machines.

    python -m plant.look plant.csv

No Docker, no database and nothing is kept. It asks with the same four reading functions of Modbus and the reading service of
OPC UA as the rest, so it cannot write to a machine. Modbus needs Python only (on Windows also ``tzdata``); OPC UA needs ``asyncua``.
Ends with 1 when a value did not come or cannot be right. A value that looks right can still be the wrong one: compare it with the display.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import math
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from plant import sheet
from plant.stand_in import CODES, ModbusReader, number_of

#: what a machine means when it refuses to answer, by the number it gives
REFUSED = {1: "it does not have this kind of register", 2: "it has no such register", 3: "it does not take this question", 4: "it has a fault of its own", 6: "it is busy", 10: "the gateway has no way to this slave", 11: "the slave behind the gateway does not answer"}


@dataclass
class Seen:
    machine: str
    signal: sheet.Signal
    value: float | None = None
    wrong: str = ""


def scaled(s: sheet.Signal, raw: float) -> float:
    """As schema.sql does it: first the bit, then times, then plus."""
    return (int(raw) >> s.bit & 1 if s.bit is not None else raw) * s.times + s.plus


def outside(s: sheet.Signal, value: float) -> bool:
    return not math.isfinite(value) or (s.can_min is not None and value < s.can_min) or (s.can_max is not None and value > s.can_max)


def next_to_nothing(s: sheet.Signal, raw: float) -> bool:
    """A float whose words are the wrong way round often comes as 2e-41: inside every limit, and never a reading."""
    return s.type.startswith("float") and 0 < abs(raw) < 1e-6


def judge(seen: Seen, raw: float, others: Mapping[str, float] | None = None) -> None:
    """Keep the value, and say so when it is outside least and most. ``others``: the same registers in the other word orders."""
    s = seen.signal
    seen.value = scaled(s, raw)
    if next_to_nothing(s, raw):
        seen.wrong = "is next to nothing, which is how a wrong word order or type looks"
    elif outside(s, seen.value):
        limits = " and ".join(f"{w} {v:g}" for w, v in (("least", s.can_min), ("most", s.can_max)) if v is not None)
        seen.wrong = f"cannot be right, the sheet says {limits}" if limits else "is not a number"
    if seen.wrong and None not in (s.can_min, s.can_max):  # with one limit only, nearly any order would seem to fit
        fits = [f"{order} gives {scaled(s, v):g}" for order, v in (others or {}).items() if not outside(s, scaled(s, v)) and not next_to_nothing(s, v)]
        if fits:
            seen.wrong += f". Another word order fits: {', '.join(fits)}. Check it against the display"


async def modbus(address: str, group: list[Seen], wait: float) -> None:
    reader = ModbusReader({"controller": f"tcp://{address}", "timeout": f"{wait}s"})
    try:
        for seen in group:
            s = seen.signal
            size = sheet.TYPES.get(s.type, 1)
            try:
                raw = await reader.ask(s.slave, CODES[s.register], s.number, size)
            except ValueError as exc:
                code = int(str(exc).rsplit(" ", 1)[-1])
                seen.wrong = f"slave {s.slave} refused: {REFUSED.get(code, f'reason {code}')}"
                continue
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
                if reader.pipe is None:  # not even a connection, so the others there need not wait for theirs
                    for left in group[group.index(seen) :]:
                        left.wrong = f"nothing answers at {address}"
                    return
                seen.wrong = f"{address} is there, but slave {s.slave} does not answer for this register"
                await reader.close()
                continue
            if len(raw) != (2 * size if s.type else 1):
                seen.wrong = f"slave {s.slave} sent an answer of the wrong length"
                continue
            if not s.type:
                judge(seen, float(raw[0] & 1))
                continue
            words = [int.from_bytes(raw[i : i + 2], "big") for i in range(0, 2 * size, 2)]
            kind = s.type.upper()
            judge(seen, number_of(words, kind, s.order), {o: number_of(words, kind, o) for o in ("ABCD", "CDAB", "BADC", "DCBA") if size > 1 and o != s.order})
    finally:
        await reader.close()


async def opcua(address: str, login: str, group: list[Seen], wait: float) -> None:
    def all_of(text: str) -> None:
        for seen in group:
            seen.wrong = text

    try:
        from asyncua import Client, ua
    except ImportError:
        return all_of("OPC UA needs one more program: pip install -r plant/requirements.txt")
    client = Client(address, timeout=wait)
    if login:
        user, password = os.environ.get(f"OPC_{login}_USER", ""), os.environ.get(f"OPC_{login}_PASSWORD", "")
        if not user or not password:
            return all_of(f"set OPC_{login}_USER and OPC_{login}_PASSWORD first")
        client.set_user(user)
        client.set_password(password)
    try:
        await client.connect()
    except Exception as exc:  # noqa: BLE001 - whatever it is, a person at the machine needs one line and not a trace
        return all_of(f"no connection to {address} ({type(exc).__name__})")
    try:
        for seen in group:
            try:
                space, _, rest = seen.signal.node.partition(";")
                key, _, name = space.partition("=")
                n = int(name) if key == "ns" else await client.get_namespace_index(name)
                got = (await client.uaclient.read_attributes([ua.NodeId.from_string(f"ns={n};{rest}")], ua.AttributeIds.Value))[0]
                if not got.StatusCode.is_good():
                    seen.wrong = f"the server says {got.StatusCode.name}"
                else:
                    judge(seen, float(got.Value.Value))
            except (TypeError, ValueError):
                seen.wrong = "the server has no number there"
            except Exception as exc:  # noqa: BLE001 - the same, and the next value may still come
                seen.wrong = f"could not be read ({type(exc).__name__})"
    finally:
        with contextlib.suppress(Exception):
            await client.disconnect()


async def look(plant: sheet.Plant, wait: float = 3.0) -> list[Seen]:
    """Each address by itself and at the same time, so one that is dead does not hold up the others."""
    every = [Seen(m.name, s) for m in plant.machines for s in m.signals]
    groups: dict[tuple[str, str, str], list[Seen]] = {}
    for seen in every:
        groups.setdefault((seen.signal.protocol, seen.signal.address, seen.signal.login), []).append(seen)
    await asyncio.gather(*(modbus(at, g, wait) if by == "modbus" else opcua(at, login, g, wait) for (by, at, login), g in groups.items()))
    return every


def tell(plant: sheet.Plant, every: list[Seen]) -> str:
    out = [f"{plant.name}{' (made up)' if plant.made_up else ''}: each value once, as Netie would read it."]
    before = ""
    for seen in every:
        s = seen.signal
        if seen.machine != before:
            before = seen.machine
            out.append(f"  {before}")
        said = "" if seen.value is None else f"{seen.value:.10g}{f' {s.unit}' if s.unit else ''}"
        if seen.value is not None and not seen.wrong and (word := s.words.get(f"{seen.value:g}")):
            said += f" ({word})"
        out.append(f"    {'WRONG ' if seen.wrong else 'read  '} {s.label}: {'  '.join(x for x in (said, seen.wrong) if x)}" + (f"  [{s.source}]" if seen.wrong else ""))
    bad = sum(bool(seen.wrong) for seen in every)
    out.append(f"{len(every) - bad} of {len(every)} values came and can be right. Now compare them with the display of each machine: a wrong register can look right.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m plant.look", description="Read every value of a sheet once. It only reads.")
    parser.add_argument("sheet", type=Path)
    parser.add_argument("--wait", type=float, default=3.0, help="seconds to wait for each answer")
    args = parser.parse_args(argv)
    try:
        plant = sheet.read(args.sheet.name, args.sheet.read_bytes())
    except OSError as exc:
        print(f"{args.sheet} cannot be opened: {exc.strerror}.")
        return 1
    except sheet.SheetError as exc:
        print("\n".join(exc.faults))
        print(f"{len(exc.faults)} to put right. No machine was asked.")
        return 1
    every = asyncio.run(look(plant, args.wait))
    print(tell(plant, every))
    return 1 if any(seen.wrong for seen in every) else 0


if __name__ == "__main__":
    sys.exit(main())
