"""One sheet that a person fills in, read into the collector's settings and the list of machines.

    python -m plant.sheet check plant.csv            says what is wrong, with the line, or what will be read
    python -m plant.sheet make plant.csv -o out      writes out/telegraf.conf and out/machines.sql
    python -m plant.sheet new plant.csv              an empty sheet to fill in, with two lines as an example

The settings that come out can only read. The sheet has no way to say anything else: Modbus is asked with the four reading
functions of Telegraf's own input, OPC UA with its reading input, and there is no output but the database.
A wrong sheet makes nothing at all. Every fault is said at once, each with its line.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

#: the heading in the sheet, and other ways people write it
COLUMNS: dict[str, tuple[str, ...]] = {
    "machine id": ("id", "device id", "device_id", "machine_id"), "machine name": ("name", "machine", "device name", "device"), "line": (), "area": ("hall", "zone"), "kind": ("machine kind",), "place": ("warehouse place",),
    "signal": ("metric", "tag name"), "label": ("what it is", "description"), "unit": ("units", "engineering unit"), "tells": ("role", "tells us"), "protocol": ("by",), "address": ("host", "endpoint", "ip"),
    "slave": ("unit id", "slave id", "station"), "register": ("tag", "node", "register or tag", "register / tag", "node id"), "type": ("data type",), "order": ("word order", "byte order"), "times": ("scale", "scaling", "multiply by"), "plus": ("offset", "add"),
    "every": ("every s", "every seconds", "seconds", "sample period"), "least": ("min", "can be least"), "most": ("max", "can be most"), "warn below": ("low",), "warn above": ("high",), "runs when": ("running when",), "words": ("codes", "meaning"), "login": ("sign in",),
}  # fmt: skip
_NAMES = {n: k for k, others in COLUMNS.items() for n in (k, *others)}
_HEAD = {"site": "site", "site name": "site", "time zone": "tz", "timezone": "tz", "made up": "made_up", "site id": "site_id"}
#: what a signal tells: the words in the sheet, and the short name in the database
TELLS = {"": "", "running": "state", "state": "state", "fault": "fault", "count": "count", "counter": "count", "alive": "alive", "heartbeat": "alive"}
TYPES = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "float32": 2, "uint64": 4, "int64": 4, "float64": 4}
#: The number in a manual (40101) and how the collector asks for it (holding register 100, counted from 0).
_MANUAL = {"0": "coil", "1": "discrete", "3": "input", "4": "holding"}
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,250}[A-Za-z0-9])?")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
MOST_LINES = 5000


class SheetError(ValueError):
    """Everything that is wrong with a sheet, each with its line."""

    def __init__(self, faults: Iterable[str]) -> None:
        self.faults = list(faults)
        super().__init__("\n".join(self.faults))


@dataclass
class Signal:
    line: int
    metric: str
    label: str
    unit: str
    role: str
    protocol: str
    address: str
    slave: int = 0
    register: str = ""
    number: int = 0
    type: str = ""
    order: str = "ABCD"
    node: str = ""
    login: str = ""
    times: float = 1.0
    plus: float = 0.0
    bit: int | None = None
    wraps: float | None = None
    every: int = 10
    can_min: float | None = None
    can_max: float | None = None
    warn_below: float | None = None
    warn_above: float | None = None
    runs_op: str = ""
    runs_at: list[float] = field(default_factory=list)
    words: dict[str, str] = field(default_factory=dict)

    @property
    def source(self) -> str:
        if self.protocol == "opcua":
            return f"OPC UA {self.address}, {self.node}"
        kind = f", {self.type} {self.order}" if self.type else ""
        return f"Modbus {self.address}, unit {self.slave}, {self.register} {self.number}{kind}" + ("" if self.bit is None else f", bit {self.bit}")


@dataclass
class Machine:
    device_id: str
    name: str
    line: str = ""
    area: str = ""
    kind: str = "machine"
    place: str = ""
    signals: list[Signal] = field(default_factory=list)


@dataclass
class Plant:
    site: str
    name: str
    tz: str
    made_up: bool
    machines: list[Machine]
    notes: list[str] = field(default_factory=list)


# -- the file as rows ----------------------------------------------------------


def _rows(name: str, data: bytes) -> list[tuple[int, list[str]]]:
    """(line, cells) for each line that says something. A number in Excel reads as it is written there: 3 and not 3.0."""
    if name.lower().endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            page = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as exc:  # noqa: BLE001 - whatever is wrong inside, the person can only save it again
            raise SheetError(["This is not an Excel file that can be read. Save it again as .xlsx or .csv."]) from exc
        raw = [["" if c is None else str(int(c)) if isinstance(c, float) and c.is_integer() else str(c) for c in r] for r in page.iter_rows(values_only=True, max_row=MOST_LINES + 50, max_col=60)]
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise SheetError(["The letters in this file cannot be read. Save it as CSV UTF-8, or as .xlsx."]) from None
        first = next((x for x in text.splitlines() if x.strip()), "")
        cut = max(",;\t", key=first.count) if any(c in first for c in ",;\t") else ","
        raw = list(csv.reader(io.StringIO(text, newline=""), delimiter=cut))
    out = [(n, [" ".join(c.split()) for c in r]) for n, r in enumerate(raw, 1)]
    if len(out) > MOST_LINES + 20:
        raise SheetError([f"This sheet has more than {MOST_LINES} lines. Make one for each part of the plant."])
    return [(n, r) for n, r in out if any(r) and not r[0].startswith("#")]


# -- one line ------------------------------------------------------------------


class _Line:
    """The cells of one line by their heading. ``bad`` keeps a fault and the reading goes on, so all are said at once."""

    def __init__(self, n: int, cells: Mapping[str, str], faults: list[str]) -> None:
        self.n, self.cells, self.faults = n, cells, faults

    def bad(self, text: str) -> None:
        self.faults.append(f"Line {self.n}: {text}")

    def text(self, key: str, most: int = 80) -> str:
        value = self.cells.get(key, "")
        if _CONTROL.search(value):
            self.bad(f"There are letters in {key!r} that cannot be seen. Type it again.")
            return ""
        if len(value) > most:
            self.bad(f"{key!r} is longer than {most} letters.")
            return value[:most]
        return value

    def number(self, key: str) -> float | None:
        said = self.cells.get(key, "")
        if not said:
            return None
        try:
            value = float(said)
        except ValueError:
            self.bad(f"{key!r} is {said[:40]!r}, and that is not a number. Write it like 0.1 or -20." + (" Use a point and not a comma." if "," in said else ""))
            return None
        if not math.isfinite(value):
            self.bad(f"{key!r} is not a number that can be used.")
            return None
        return value

    def whole(self, key: str, least: int, most: int, otherwise: int) -> int:
        value = self.number(key)
        if value is None:
            return otherwise
        if value != int(value) or not least <= value <= most:
            self.bad(f"{key!r} must be a whole number from {least} to {most}.")
            return otherwise
        return int(value)


def _register(line: _Line, sig: Signal, said: str) -> None:
    """holding 100 is counted from 0, 40101 is the number in a manual. A bare 100 could be either, so it is refused."""
    m = re.fullmatch(r"(coil|discrete|input|holding)\s+(\d{1,5})", said.lower())
    if m:
        sig.register, sig.number = m[1], int(m[2])
    elif re.fullmatch(r"[0134](?:\d{4}|\d{5})", said) and int(said[1:]) > 0:
        sig.register, sig.number = _MANUAL[said[0]], int(said[1:]) - 1
    else:
        line.bad(
            f"The register is {said[:40]!r}. Write the number from the manual with all its digits, such as 40101, or the kind and the number counted from 0, such as holding 100."
            if said else "The register is missing, such as 40101 or holding 100."
        )  # fmt: skip
        return
    if sig.number > 65535:
        line.bad("There is no register above 65535.")


def _type(line: _Line, sig: Signal, said: str, order: str) -> None:
    said, order = said.lower().replace(" ", ""), order.upper()
    if sig.register in {"coil", "discrete"}:
        if said not in {"", "bool", "bit"}:
            line.bad(f"A {sig.register} is only on or off, so its type is empty.")
        if order:
            line.bad(f"A {sig.register} has no order.")
        sig.type = ""
        return
    if m := re.fullmatch(r"bit(\d{1,2})(?:of(uint16|uint32))?", said):
        sig.bit, said = int(m[1]), m[2] or "uint16"
        if sig.bit >= 16 * TYPES[said]:
            line.bad(f"A {said} has the bits 0 to {16 * TYPES[said] - 1}, and bit 0 is the smallest.")
            sig.bit = 0
    said = {"float": "float32", "real": "float32", "word": "uint16", "int": "int16", "dword": "uint32", "dint": "int32", "double": "float64"}.get(said, said)
    if said not in TYPES:
        line.bad(f"The type is {said[:20]!r}. It is one of {', '.join(TYPES)}, or bit 3." if said else f"The type is missing: {', '.join(TYPES)}, or bit 3.")
        return
    sig.type, words = said, TYPES[said]
    if words == 1:
        if order not in {"", "AB", "BA"}:
            line.bad(f"{order[:8]} is an order for two registers, and {said} is one register. Leave it empty.")
        sig.order = "DCBA" if order == "BA" else "ABCD"
    elif order not in {"ABCD", "CDAB", "BADC", "DCBA"}:
        # Guessing here is the best known way to show a wrong temperature for a year.
        line.bad(f"{said} takes {words} registers, so say in which order they come: ABCD (the usual one), CDAB (the words the other way round), BADC or DCBA. The manual says it, or compare with the display on the machine.")
    else:
        sig.order = order
    if sig.number + words - 1 > 65535:
        line.bad("This value would end after register 65535.")


def _node(line: _Line, sig: Signal, said: str) -> None:
    m = re.fullmatch(r"(ns=\d{1,5}|nsu=[^;]{1,200});([isgb])=(.{1,300})", said)
    if not m or (m[2] == "i" and not m[3].isdigit()):
        line.bad(f"The node is {said[:40]!r}. Write it as an OPC UA browser shows it, such as ns=2;s=Press1.Temperature or ns=2;i=1004." if said else "The node is missing, such as ns=2;s=Press1.Temperature.")
        return
    sig.node = said


def _signal(line: _Line) -> Signal:
    metric = line.text("signal", 40).lower().replace(" ", "_")
    if not _ID.fullmatch(metric):
        line.bad("The signal needs a short name of small letters, digits, - and _, such as temperature.")
    tells = line.text("tells", 20).lower()
    if tells not in TELLS:
        line.bad(f"{tells!r} is not something a signal tells. Leave it empty, or write running, fault, count or alive.")
    by = line.text("protocol", 20).lower().replace(" ", "").replace("-", "").replace("_", "").replace("modbustcp", "modbus")
    if by not in {"modbus", "opcua"}:
        line.bad("The protocol is modbus or opcua." if by else "The protocol is missing: modbus or opcua.")
    sig = Signal(line.n, metric, line.text("label") or metric.replace("_", " ").capitalize(), line.text("unit", 20), TELLS.get(tells, ""), by, "")
    where, tag = line.text("address", 250), line.text("register", 520)
    if by == "opcua":
        m = re.fullmatch(r"(?:opc\.tcp://)?([^/:\s]+)(?::(\d{1,5}))?(/[A-Za-z0-9._~/-]*)?", where)
        if not m or not _HOST.fullmatch(m[1]) or int(m[2] or 4840) > 65535:
            line.bad(f"The address is {where[:60]!r}. Write it like opc.tcp://192.168.1.20:4840.")
        else:
            sig.address = f"opc.tcp://{m[1]}:{m[2] or 4840}{m[3] or ''}"
        _node(line, sig, tag)
        for key in ("slave", "type", "order"):
            if line.cells.get(key):
                line.bad(f"{key!r} is for Modbus. Leave it empty for OPC UA: the server knows it.")
        sig.login = line.text("login", 20).upper()
        if sig.login and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,19}", sig.login):
            line.bad("The login is one word, such as main. The name and the password themselves go into the file .env and never into this sheet.")
            sig.login = ""
    elif by == "modbus":
        m = re.fullmatch(r"(?:tcp://)?([^/:\s]+)(?::(\d{1,5}))?", where)
        if not m or not _HOST.fullmatch(m[1]) or int(m[2] or 502) > 65535:
            line.bad(f"The address is {where[:60]!r}. Write it like 192.168.1.10 or 192.168.1.10:502.")
        else:
            sig.address = f"{m[1]}:{m[2] or 502}"
        sig.slave = line.whole("slave", 0, 255, 1)
        _register(line, sig, tag)
        _type(line, sig, line.text("type", 20), line.text("order", 10))
        if line.cells.get("login"):
            line.bad("Modbus has no login. Leave it empty.")
    sig.every = line.whole("every", 1, 3600, 10)
    times, plus = line.number("times"), line.number("plus")
    if times == 0:
        line.bad("Times 0 would make every reading the same. Leave it empty when the value is right as it is.")
    sig.times, sig.plus = 1.0 if times is None else times or 1.0, plus or 0.0
    sig.can_min, sig.can_max, sig.warn_below, sig.warn_above = (line.number(k) for k in ("least", "most", "warn below", "warn above"))
    if None not in (sig.can_min, sig.can_max) and sig.can_min >= sig.can_max:  # type: ignore[operator]
        line.bad("The least it can be is not below the most.")
    if None not in (sig.warn_below, sig.warn_above) and sig.warn_below >= sig.warn_above:  # type: ignore[operator]
        line.bad("Warn below is not below warn above, so it would always warn.")
    _tells(line, sig)
    return sig


def _tells(line: _Line, sig: Signal) -> None:
    said = line.text("runs when", 60)
    if sig.role == "state":
        m = re.fullmatch(r"(>=|<=|>|<|=)?\s*(-?\d+(?:\.\d+)?(?:\s*(?:,|or)\s*-?\d+(?:\.\d+)?)*)", said or "1")
        at = [float(x) for x in re.split(r"\s*(?:,|or)\s*", m[2])] if m else []
        if not m or (m[1] not in {None, "="} and len(at) != 1):
            line.bad(f"{said[:40]!r} does not say when it runs. Write 1, or 1, 3, or > 0.5.")
        else:
            sig.runs_op, sig.runs_at = m[1] or "=", at
    elif said:
        line.bad("Only the signal that tells running can say when it runs.")
    if sig.role == "count":
        if sig.times < 0:
            line.bad("A counter cannot be multiplied by less than 0.")
        if sig.type in {"uint16", "uint32"} and sig.bit is None:
            sig.wraps = 2.0 ** (16 * TYPES[sig.type]) * sig.times
        if sig.plus:
            line.bad("A counter has no plus.")
    for part in filter(None, (p.strip() for p in line.text("words", 2000).split(";"))):
        code, _, words = part.partition("=")
        if not re.fullmatch(r"-?\d{1,9}", code.strip()) or not words.strip():
            line.bad(f"{part[:40]!r} should be a number, = and what it means. Several with ; between them: 1=Guard open; 2=Oil low.")
        else:
            sig.words[str(int(code))] = words.strip()[:80]


# -- the whole sheet -----------------------------------------------------------


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")


def read(name: str, data: bytes) -> Plant:
    """The plant as the sheet says it, or ``SheetError`` with every fault and its line."""
    rows, faults, head = _rows(name, data), [], {}
    while rows and (key := _HEAD.get(rows[0][1][0].lower().rstrip(":"))) is not None:
        n, cells = rows.pop(0)
        head[key] = (n, next((c for c in cells[1:] if c), ""))
    if not rows:
        raise SheetError(["The sheet is empty. Make a new one with: python -m plant.sheet new plant.csv"])
    n, titles = rows[0]
    keys = [_NAMES.get(t.lower().replace("_", " ").rstrip("?:").strip(), _NAMES.get(t.lower(), "")) for t in titles]
    for t, k in zip(titles, keys, strict=True):
        if t and not k:
            faults.append(f"Line {n}: There is no column called {t[:40]!r}. The columns are: {', '.join(COLUMNS)}.")
    twice = {k for k in keys if k and keys.count(k) > 1}
    faults += [f"Line {n}: The column {k!r} is there twice." for k in sorted(twice)]
    faults += [f"Line {n}: The column {k!r} is missing." for k in ("machine id", "signal", "protocol", "address", "register") if k not in keys]
    site_line, site_name = head.get("site", (1, ""))
    if not site_name or _CONTROL.search(site_name) or len(site_name) > 80:
        faults.append(f"Line {site_line}: Say which site this is, above the columns: Site, and beside it its name.")
    site = head.get("site_id", (0, ""))[1] or slug(site_name) or "site"
    if not _ID.fullmatch(site):
        faults.append(f"Line {head['site_id'][0]}: The site id is small letters, digits, - and _.")
    tz_line, tz = head.get("tz", (1, ""))
    if tz not in available_timezones():
        faults.append(f"Line {tz_line}: " + (f"There is no time zone {tz[:40]!r}." if tz else "Say the time zone of the site, above the columns.") + " Write it like Asia/Kuala_Lumpur.")
    else:
        ZoneInfo(tz)
    if faults:
        raise SheetError(faults)
    plant = Plant(site, site_name, tz, head.get("made_up", (0, ""))[1].lower() in {"yes", "true", "1"}, [])
    found: dict[str, Machine] = {}
    lines: dict[str, int] = {}
    seen: dict[tuple[str, str], int] = {}
    for n, cells in rows[1:]:
        line = _Line(n, {k: c for k, c in zip(keys, cells, strict=False) if k and c}, faults)
        device = line.text("machine id", 40)
        if not _ID.fullmatch(device):
            line.bad(f"The machine id is {device[:40]!r}. It is small letters, digits, - and _, such as press-2. It stays for life: only the name may change." if device else "The machine id is missing, such as press-2.")
            continue
        here = found.get(device)
        about = {k: line.text(k, 80) for k in ("machine name", "line", "area", "kind", "place")}
        if here is None:
            if not about["machine name"]:
                line.bad(f"What do people call {device}? Write the machine name on its first line.")
            here = found[device] = Machine(device, about["machine name"], about["line"], about["area"], about["kind"] or "machine", about["place"])
            lines[device] = n
        for key, now in (("machine name", here.name), ("line", here.line), ("area", here.area), ("kind", here.kind), ("place", here.place)):
            if about[key] and about[key] != now:
                line.bad(f"{device} has another {key} on line {lines[device]}: {now or 'nothing'!s}. Write it once, or the same.")
        sig = _signal(line)
        if (device, sig.metric) in seen:
            line.bad(f"{device} has the signal {sig.metric} already, on line {seen[device, sig.metric]}.")
        seen[device, sig.metric] = n
        here.signals.append(sig)
    plant.machines = list(found.values())
    if not plant.machines:
        faults.append(f"Line {n}: There is no machine under the columns yet.")
    _together(plant, faults)
    if faults:
        raise SheetError(sorted(faults, key=lambda f: int(f.split(":")[0].removeprefix("Line "))))
    return plant


def _together(plant: Plant, faults: list[str]) -> None:
    """What only shows when the lines are looked at together."""
    taken: dict[tuple[str, int, str], list[Signal]] = {}
    names: dict[str, str] = {}
    for m in plant.machines:
        if m.name.casefold() in names:
            plant.notes.append(f"{names[m.name.casefold()]} and {m.device_id} have the same name, {m.name}. People will not know which one is meant.")
        names[m.name.casefold()] = m.device_id
        for role, what in (("state", "running"), ("fault", "fault"), ("alive", "alive")):
            both = [s for s in m.signals if s.role == role]
            if len(both) > 1:
                faults.append(f"Line {both[1].line}: {m.device_id} has two signals that tell {what}. The other one is on line {both[0].line}.")
        if not any(s.role == "state" for s in m.signals):
            plant.notes.append(f"{m.name} has no signal that tells running, so nobody will hear when it stops. That is right for a sensor.")
        for s in m.signals:
            if s.protocol == "modbus" and s.register:
                taken.setdefault((s.address, s.slave, s.register), []).append(s)
            if s.role in {"", "count"} and s.can_min is None and s.can_max is None and s.role == "":
                plant.notes.append(f"Line {s.line}: Nothing says what {m.name}, {s.label} can be at least and at most, so a broken sensor is not noticed.")
    for sigs in taken.values():
        sigs.sort(key=lambda s: (s.number, s.line))
        for a, b in zip(sigs, sigs[1:], strict=False):
            end = a.number + TYPES.get(a.type, 1)
            if b.number < end and not (a.number == b.number and a.type == b.type):
                faults.append(f"Line {b.line}: {b.register} {b.number} is in the middle of the value on line {a.line}, which is a {a.type} at {a.number}. One of the two addresses or types is wrong.")


# -- what comes out ------------------------------------------------------------


def _toml(text: str) -> str:
    """A TOML string. Telegraf looks for $NAME in the file before it reads it, so a $ is written as its number."""
    out = "".join(f"\\u{ord(c):04X}" if ord(c) < 32 or c in "$\x7f" else "\\" + c if c in '"\\' else c for c in text)
    return f'"{out}"'


_CONF = """# Made by plant/sheet.py from the sheet of the plant. Change the sheet and not this file.
# It only reads: two kinds of input that ask, and one output, the database.

[agent]
  interval = "10s"
  round_interval = true
  precision = "1ms"
  flush_interval = "5s"
  metric_batch_size = 1000
  metric_buffer_limit = 200000
  omit_hostname = true

[[outputs.postgresql]]
  # The address and the password come from PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD and PGSSLMODE.
  connection = ""
  schema = "intake"
  timestamp_column_name = "ts"
  timestamp_column_type = "timestamp with time zone"
  create_templates = []
  add_column_templates = []
  tag_table_create_templates = []
  tag_table_add_column_templates = []

# On and off, whole numbers and numbers with a point all become one kind of number.
[[processors.converter]]
  [processors.converter.fields]
    float = ["value"]
"""


def telegraf(plant: Plant) -> str:
    """The settings for Telegraf. One input for each address, so one that is dead does not silence another."""
    out = [_CONF]
    groups: dict[tuple[str, str, int, str], list[tuple[Machine, Signal]]] = {}
    for m in plant.machines:
        for s in m.signals:
            groups.setdefault((s.protocol, s.address, s.every, s.login), []).append((m, s))
    only = '  taginclude = ["site", "device_id", "metric"]\n'
    for (by, address, every, login), sigs in groups.items():

        def tags(m: Machine, s: Signal) -> str:
            return f"      site = {_toml(plant.site)}\n      device_id = {_toml(m.device_id)}\n      metric = {_toml(s.metric)}\n"

        if by == "modbus":
            out.append(f'\n[[inputs.modbus]]\n  name = {_toml(address)}\n  controller = {_toml("tcp://" + address)}\n  timeout = "3s"\n  interval = "{every}s"\n  configuration_type = "metric"\n{only}')
            for m, s in sigs:
                kind = f', type = "{s.type.upper()}", output = "FLOAT64"' if s.type else ""
                out.append(
                    f'\n  [[inputs.modbus.metric]]\n    slave_id = {s.slave}\n    byte_order = "{s.order}"\n    measurement = "readings"\n'
                    f'    fields = [{{ register = "{s.register}", address = {s.number}, name = "value"{kind} }}]\n    [inputs.modbus.metric.tags]\n{tags(m, s)}'
                )
        else:
            sign = f'  auth_method = "UserName"\n  username = "${{OPC_{login}_USER}}"\n  password = "${{OPC_{login}_PASSWORD}}"\n' if login else '  auth_method = "Anonymous"\n'
            out.append(f'\n[[inputs.opcua]]\n  name = "readings"\n  endpoint = {_toml(address)}\n  connect_timeout = "5s"\n  request_timeout = "5s"\n  interval = "{every}s"\n  security_policy = "auto"\n  security_mode = "auto"\n{sign}  timestamp = "gather"\n{only}')
            for m, s in sigs:
                space, _, rest = s.node.partition(";")
                key, _, value = space.partition("=")
                where = f"    namespace = {_toml(value)}\n" if key == "ns" else f"    namespace_uri = {_toml(value)}\n"
                out.append(f'\n  [[inputs.opcua.nodes]]\n    name = "value"\n{where}    identifier_type = "{rest[0]}"\n    identifier = {_toml(rest[2:])}\n    [inputs.opcua.nodes.default_tags]\n{tags(m, s)}')
    return "".join(out)


def for_database(plant: Plant) -> dict[str, Any]:
    keys = ("metric", "label", "unit", "role", "source", "times", "plus", "bit", "wraps", "can_min", "can_max", "warn_below", "warn_above", "runs_op", "runs_at", "words")
    return {
        "site": {"site": plant.site, "name": plant.name, "tz": plant.tz, "made_up": plant.made_up},
        "devices": [{"device_id": m.device_id, "name": m.name, "line": m.line, "area": m.area, "kind": m.kind, "place": m.place, "signals": [{**{k: getattr(s, k) for k in keys}, "every_s": s.every} for s in m.signals]} for m in plant.machines],
    }


def sql(plant: Plant) -> str:
    """One statement. Everything a person typed goes through as JSON inside one quoted text."""
    body = json.dumps(for_database(plant), ensure_ascii=True).replace("'", "''")
    return f"-- Made by plant/sheet.py. Run it with psql after schema.sql, and again after each change of the sheet.\n\\set ON_ERROR_STOP on\nSET standard_conforming_strings = on;\nSELECT plant.take_sheet('{body}'::jsonb);\n"


def tell(plant: Plant) -> str:
    signals = [s for m in plant.machines for s in m.signals]
    where = sorted({f"{s.address} by {'Modbus' if s.protocol == 'modbus' else 'OPC UA'}" for s in signals})
    out = [f"{plant.name}: {len(plant.machines)} machines and {len(signals)} signals, read from {', '.join(where)}. Times are for {plant.tz}."]
    for m in plant.machines:
        out.append(f"  {m.name} ({m.device_id})")
        out += [f"    {s.label}{f' in {s.unit}' if s.unit else ''}: {s.source}, every {s.every} s" + (f", times {s.times:g}" if s.times != 1 else "") + (f", plus {s.plus:g}" if s.plus else "") for s in m.signals]
    return "\n".join([*out, *(f"Note: {n}" for n in plant.notes)])


EXAMPLE = """Site,My plant
Time zone,Asia/Kuala_Lumpur

machine id,machine name,line,area,signal,label,unit,tells,protocol,address,slave,register,type,order,times,plus,every,least,most,warn below,warn above,runs when,words
press-1,Press 1,Line A,Hall 1,running,Running,,running,modbus,192.168.1.10:502,1,40001,uint16,,,,10,,,,,1,
press-1,,,,temperature,Oil temperature,C,,modbus,192.168.1.10:502,1,40011,float32,ABCD,,,10,-20,200,,80,,
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m plant.sheet", description="Read the sheet of a plant.")
    parser.add_argument("do", choices=("check", "make", "new"))
    parser.add_argument("sheet", type=Path)
    parser.add_argument("-o", "--out", type=Path, default=Path("out"))
    args = parser.parse_args(argv)
    if args.do == "new":
        if args.sheet.exists():
            print(f"{args.sheet} is there already, so nothing was written.")
            return 1
        args.sheet.write_text(EXAMPLE, encoding="utf-8")
        print(f"Fill in {args.sheet}, then: python -m plant.sheet check {args.sheet}")
        return 0
    try:
        plant = read(args.sheet.name, args.sheet.read_bytes())
    except OSError as exc:
        print(f"{args.sheet} cannot be opened: {exc.strerror}.")
        return 1
    except SheetError as exc:
        print("\n".join(exc.faults))
        print(f"{len(exc.faults)} to put right. Nothing was made.")
        return 1
    print(tell(plant))
    if args.do == "make":
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "telegraf.conf").write_text(telegraf(plant), encoding="utf-8")
        (args.out / "machines.sql").write_text(sql(plant), encoding="utf-8")
        print(f"Wrote {args.out / 'telegraf.conf'} and {args.out / 'machines.sql'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
