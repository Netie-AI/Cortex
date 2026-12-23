"""A stand-in for the collector, for tests on a computer that has no Telegraf. Do not use it at a plant.

It reads the same ``telegraf.conf`` that ``sheet.py`` makes, does with each line what Telegraf's documents say Telegraf does with it,
and stops at any setting it does not know: so a setting that is misspelled fails here too. It proves the settings, the database
and everything behind it. It does not prove Telegraf itself. ``prove.sh`` does that on a computer with Docker.

It has the four reading functions of Modbus and the reading service of OPC UA, and nothing else.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import re
import struct
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tomllib

log = logging.getLogger("plant.stand_in")

CODES = {"coil": 1, "discrete": 2, "holding": 3, "input": 4}
SHAPES = {"UINT16": "H", "INT16": "h", "UINT32": "I", "INT32": "i", "FLOAT32": "f", "UINT64": "Q", "INT64": "q", "FLOAT64": "d"}
Row = tuple[datetime, str, str, str, float | None, str | None]
#: What this file knows how to follow. Anything else in the settings stops it.
_KNOWN = {
    "top": {"agent", "outputs", "processors", "inputs"},
    "modbus": {"name", "controller", "timeout", "interval", "configuration_type", "taginclude", "metric"},
    "metric": {"slave_id", "byte_order", "measurement", "fields", "tags"},
    "field": {"register", "address", "name", "type", "output"},
    "opcua": {"name", "endpoint", "connect_timeout", "request_timeout", "interval", "security_policy", "security_mode", "auth_method", "username", "password", "timestamp", "taginclude", "nodes"},
    "node": {"name", "namespace", "namespace_uri", "identifier_type", "identifier", "default_tags"},
    "postgresql": {"connection", "schema", "timestamp_column_name", "timestamp_column_type", "create_templates", "add_column_templates", "tag_table_create_templates", "tag_table_add_column_templates"},
}  # fmt: skip


def _only(kind: str, given: Mapping[str, Any]) -> None:
    if strange := set(given) - _KNOWN[kind]:
        raise ValueError(f"The settings have {sorted(strange)[0]!r} under {kind}, and nobody knows what that is.")


def settings(text: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The file as Telegraf reads it: first the names of the environment, then TOML."""
    env = os.environ if env is None else env
    conf = tomllib.loads(re.sub(r"\$\{(\w+)\}", lambda m: env.get(m[1], m[0]), text))
    _only("top", conf)
    if set(conf["inputs"]) - {"modbus", "opcua"} or set(conf["outputs"]) != {"postgresql"}:
        raise ValueError("The settings may only read Modbus and OPC UA, and write to PostgreSQL.")
    for out in conf["outputs"]["postgresql"]:
        _only("postgresql", out)
    for one in conf["inputs"].get("modbus", []):
        _only("modbus", one)
        for m in one["metric"]:
            _only("metric", m)
            for f in m["fields"]:
                _only("field", f)
    for one in conf["inputs"].get("opcua", []):
        _only("opcua", one)
        for n in one["nodes"]:
            _only("node", n)
    return conf


def number_of(words: list[int], kind: str, order: str) -> float:
    """The registers as a number, in the four orders of Telegraf."""
    pairs = [w.to_bytes(2, "big") for w in words]
    if order in {"DCBA", "CDAB"}:
        pairs.reverse()
    if order in {"DCBA", "BADC"}:
        pairs = [p[::-1] for p in pairs]
    return float(struct.unpack(">" + SHAPES[kind], b"".join(pairs))[0])


class ModbusReader:
    def __init__(self, conf: Mapping[str, Any]) -> None:
        self.conf = conf
        host, _, port = conf["controller"].removeprefix("tcp://").rpartition(":")
        self.where = (host, int(port))
        self.wait = float(conf["timeout"].removesuffix("s"))
        self.pipe: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None
        self.n = 0

    async def ask(self, unit: int, code: int, at: int, count: int) -> bytes:
        if self.pipe is None:
            self.pipe = await asyncio.wait_for(asyncio.open_connection(*self.where), self.wait)
        reader, writer = self.pipe
        self.n = self.n % 65535 + 1
        writer.write(struct.pack(">HHHBBHH", self.n, 0, 6, unit, code, at, count))
        await writer.drain()

        async def answer() -> bytes:
            while True:
                deal, _, length, _ = struct.unpack(">HHHB", await reader.readexactly(7))
                body = await reader.readexactly(length - 1)
                if deal == self.n:
                    return body

        body = await asyncio.wait_for(answer(), self.wait)
        if body[0] & 0x80:
            raise ValueError(f"unit {unit} refused with {body[1]}")
        return body[2:]

    async def gather(self) -> list[Row]:
        out: list[Row] = []
        at = datetime.now(timezone.utc)
        units = {m["slave_id"] for m in self.conf["metric"]}
        for unit in sorted(units):
            try:
                for m in (m for m in self.conf["metric"] if m["slave_id"] == unit):
                    f = m["fields"][0]
                    size = struct.calcsize(SHAPES[f["type"]]) // 2 if "type" in f else 1
                    raw = await self.ask(unit, CODES[f["register"]], f["address"], size)
                    value = float(raw[0] & 1) if "type" not in f else number_of([int.from_bytes(raw[i : i + 2], "big") for i in range(0, 2 * size, 2)], f["type"], m["byte_order"])
                    out.append((at, m["tags"]["site"], m["tags"]["device_id"], m["tags"]["metric"], value, None))
            except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
                log.warning("%s unit %s: %s", self.conf["controller"], unit, type(exc).__name__)
                await self.close()
        return out

    async def close(self) -> None:
        if self.pipe is not None:
            self.pipe[1].close()
            self.pipe = None


class OpcUaReader:
    def __init__(self, conf: Mapping[str, Any]) -> None:
        self.conf, self.client, self.nodes = conf, None, []  # type: ignore[var-annotated]

    async def gather(self) -> list[Row]:
        from asyncua import Client, ua

        try:
            if self.client is None:
                self.client = Client(self.conf["endpoint"], timeout=5)
                if self.conf["auth_method"] == "UserName":
                    self.client.set_user(self.conf["username"])
                    self.client.set_password(self.conf["password"])
                await self.client.connect()
                for n in self.conf["nodes"]:
                    space = int(n["namespace"]) if "namespace" in n else await self.client.get_namespace_index(n["namespace_uri"])
                    self.nodes.append(self.client.get_node(ua.NodeId.from_string(f"ns={space};{n['identifier_type']}={n['identifier']}")))
            got = await self.client.uaclient.read_attributes([n.nodeid for n in self.nodes], ua.AttributeIds.Value)
            at = datetime.now(timezone.utc)
            out: list[Row] = []
            for n, v in zip(self.conf["nodes"], got, strict=True):
                if v.StatusCode.is_good():  # Telegraf writes nothing for a node that says it is not well
                    t = n["default_tags"]
                    out.append((at, t["site"], t["device_id"], t["metric"], float(v.Value.Value), "OK (0x0)"))
            return out
        except Exception as exc:  # noqa: BLE001 - the next turn connects again
            log.warning("%s: %s", self.conf["endpoint"], type(exc).__name__)
            await self.close()
            return []

    async def close(self) -> None:
        if self.client is not None:
            with contextlib.suppress(Exception):
                await self.client.disconnect()
        self.client, self.nodes = None, []


class Collector:
    """Readers on their own clocks, one buffer, one writer. A database that is away makes the buffer longer."""

    def __init__(self, conf: Mapping[str, Any], dsn: str = "", flush: float | None = None) -> None:
        self.conf, self.dsn = conf, dsn
        self.flush = flush or float(conf["agent"]["flush_interval"].removesuffix("s"))
        self.most = conf["agent"]["metric_buffer_limit"]
        self.buffer: list[Row] = []
        self.written = 0
        self.readers: list[tuple[float, Any]] = [(float(c["interval"].removesuffix("s")), ModbusReader(c)) for c in conf["inputs"].get("modbus", [])]
        self.readers += [(float(c["interval"].removesuffix("s")), OpcUaReader(c)) for c in conf["inputs"].get("opcua", [])]

    def write(self, rows: list[Row]) -> None:
        import psycopg

        out = self.conf["outputs"]["postgresql"][0]
        with psycopg.connect(self.dsn, connect_timeout=5) as db, db.cursor() as cur:
            with cur.copy(f'COPY {out["schema"]}.readings ({out["timestamp_column_name"]}, site, device_id, metric, value, "Quality") FROM STDIN') as copy:
                for r in rows:
                    copy.write_row(r)

    async def _read(self, every: float, reader: Any) -> None:
        while True:
            await asyncio.sleep(every - time.time() % every)  # on the round second, as round_interval says
            got = await reader.gather()  # first, and then the buffer as it is by now: another reader may have written meanwhile
            self.buffer = (self.buffer + got)[-self.most :]

    async def flush_now(self) -> None:
        rows, self.buffer = self.buffer, []
        if rows:
            try:
                await asyncio.to_thread(self.write, rows)
                self.written += len(rows)
            except Exception as exc:  # noqa: BLE001 - kept, and tried again
                log.warning("the database: %s", type(exc).__name__)
                self.buffer = (rows + self.buffer)[-self.most :]

    async def run(self) -> None:
        tasks = [asyncio.create_task(self._read(every, r)) for every, r in self.readers]
        try:
            while True:
                await asyncio.sleep(self.flush)
                await self.flush_now()
        finally:
            for t in tasks:
                t.cancel()
            for _, r in self.readers:
                await r.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="A stand-in for Telegraf, for tests only")
    parser.add_argument("conf", type=Path)
    parser.add_argument("--db", default="", help="where the database is, or the names PGHOST, PGUSER ... in the environment")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(Collector(settings(args.conf.read_text(encoding="utf-8")), args.db).run())


if __name__ == "__main__":
    main()
