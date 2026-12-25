"""A made-up plant to look at before there is a real one: the same rows as DMS gives, worked out from the clock.

Every machine, order and number is invented, and everything that shows them says so. Nothing is written down but the moment
somebody pressed the button, and nothing runs in the background.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from typing import Any

UTC = timezone.utc
TZ = "Asia/Kuala_Lumpur"
#: id, name, line, area, kind, seconds between readings, pieces a minute
MACHINES = (
    ("press-1", "Press 1", "Line A", "Hall 1", "press", 14), ("press-2", "Press 2", "Line A", "Hall 1", "press", 11), ("packer-1", "Packing line", "Line B", "Hall 1", "packer", 6),
    ("compressor-1", "Compressor", "Supply", "Plant room", "compressor", 0), ("oven-1", "Curing oven", "Line B", "Hall 2", "oven", 0), ("cold-room-1", "Cold room", "Storage", "Warehouse", "sensor", 0),
)  # fmt: skip
WHY = {1: "Guard open", 2: "Oil too warm", 3: "No material", 7: "Emergency stop"}
#: metric, label, unit, warn below, warn above, middle while it runs, middle while it stands, how far it moves, where it is read
SIGNALS = {
    "press-1": (("oil", "Oil temperature", "C", None, 65.0, 56.0, 41.0, 4.0, "Modbus 192.168.1.10:502, unit 1, holding 10, float32 ABCD"), ("power", "Power", "kW", None, None, 38.5, 2.1, 1.6, "Modbus 192.168.1.10:502, unit 1, input 12, int16 ABCD")),
    "press-2": (("oil", "Oil temperature", "C", None, 65.0, 58.0, 43.0, 4.0, "Modbus 192.168.1.10:502, unit 2, holding 10, float32 ABCD"), ("power", "Power", "kW", None, None, 36.0, 2.0, 1.6, "Modbus 192.168.1.10:502, unit 2, input 12, int16 ABCD")),
    "packer-1": (("speed", "Speed", "boxes/min", None, None, 6.0, 0.0, 0.4, "Modbus 192.168.1.11:502, unit 1, holding 4, uint16 ABCD"),),
    "compressor-1": (("pressure", "Air pressure", "bar", 6.0, None, 7.2, 5.1, 0.3, "OPC UA opc.tcp://192.168.1.20:4840, ns=2;s=Compressor.Pressure"),),
    "oven-1": (("heat", "Temperature", "C", 170.0, 190.0, 181.0, 60.0, 3.0, "OPC UA opc.tcp://192.168.1.21:4840, ns=2;s=Oven.Temperature"),),
    "cold-room-1": (("temperature", "Temperature", "C", None, 8.0, 4.2, 4.2, 1.1, "OPC UA opc.tcp://192.168.1.22:4840, ns=2;s=ColdRoom.Temperature"),),
}  # fmt: skip
#: What the made-up plant is waiting for, so that a stop means something.
WAITS = {"press-2": ("Order 118 for Harbour Fittings (made up)", 1), "packer-1": ("Order 121 for Northgate Stores (made up)", 3)}
COST = {"press-2": ("1200", "MYR"), "press-1": ("1200", "MYR")}
DAYS = 14
EVERY = 10

Stop = tuple[datetime, datetime, int]


class MadeUp:
    """``began``: when somebody pressed the button. Press 2 stopped 40 minutes before that, and is mended 50 minutes later."""

    def __init__(self, began: datetime) -> None:
        self.began = began.astimezone(UTC).replace(microsecond=0)

    def stops(self, machine: str, since: datetime, now: datetime) -> list[Stop]:
        out: list[Stop] = []
        day = (since - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        while day <= now:
            luck = random.Random(f"{machine}:{day:%Y-%m-%d}")
            at = day + timedelta(minutes=luck.randint(20, 300))
            while at < day + timedelta(days=1) and machine != "cold-room-1":
                end = at + timedelta(minutes=luck.choice((3, 4, 6, 9, 14, 22, 48)))
                if end < day + timedelta(days=1):
                    out.append((at, end, luck.choice((1, 2, 3, 3))))
                at = end + timedelta(minutes=luck.randint(150, 700))
            day += timedelta(days=1)
        a, b = self.began - timedelta(minutes=40), self.began + timedelta(minutes=50)
        out = [s for s in out if s[1] < a - timedelta(hours=2) or s[0] > b + timedelta(hours=1)]  # the first look is always the same
        if machine == "press-2":
            out.append((a, b, 1))
        return sorted(s for s in out if s[0] <= now and s[1] > since)

    def value(self, machine: str, signal: tuple[Any, ...], at: datetime, runs: bool) -> float:
        _, _, _, _, _, on, off, swing, _ = signal
        turn = at.timestamp() / (900 if swing > 1 else 300) + len(machine)
        warm = 7.4 if machine == "cold-room-1" and timedelta(minutes=-30) < self.began - at < timedelta(minutes=25) else 0  # a door stood open
        return round((on if runs else off) + swing * 0.7 * math.sin(turn) + swing * 0.3 * math.sin(turn * 3.7) + warm, 2)

    def rows(self, view: str, now: datetime, machine: str = "") -> list[dict[str, Any]]:
        """The rows of one view, as they are at ``now``."""
        now = now.astimezone(UTC)
        read = now - timedelta(seconds=now.timestamp() % EVERY)
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        out: list[dict[str, Any]] = []
        for mid, name, line, area, kind, pace in MACHINES:
            if machine and mid != machine:
                continue
            tells = kind != "sensor"
            since = now - timedelta(days=DAYS)
            stops = self.stops(mid, since, now) if tells else []
            last = stops[-1] if stops else None
            still = last is not None and last[1] > read
            if view == "machines_now":
                began = last[0] if still and last else last[1] if last else since
                out.append({
                    "machine_id": mid, "machine": name, "line": line, "area": area, "kind": kind, "place": "", "site": "Made-up plant", "time_zone": TZ, "last_state": ("stopped" if still else "runs") if tells else None, "last_state_since": iso(began) if tells else None,
                    "stop_code": last[2] if still and last else None, "stop_reason": WHY[last[2]] if still and last else "", "last_reading_at": iso(read), "quiet_after_s": 60, "tells_state": tells, "asked_at": iso(now), "site_reading_at": iso(read), "site_arrived_at": iso(read), "site_behind_s": 0,
                    "site_clock_ahead_s": 0, "unknown_signals": 0, "held_readings": 0, "made_up": True, "called_before": "", "renamed_at": None,
                })  # fmt: skip
            elif view == "machine_signals":
                for s in SIGNALS[mid]:
                    out.append({"machine_id": mid, "machine": name, "metric": s[0], "label": s[1], "role": "", "value": self.value(mid, s, read, not still), "unit": s[2], "quality": "good", "read_at": iso(read), "warn_below": s[3], "warn_above": s[4], "quiet_after_s": 60, "every_s": EVERY, "source": s[8], "scaling": "", "means": "", "asked_at": iso(now)})
            elif view == "machine_states":
                at = since
                for a, b, code in [*stops, (now, now, 0)]:
                    if a > at and tells:
                        out.append({"machine_id": mid, "state": "runs", "from_at": iso(at), "to_at": iso(min(a, read)), "still": a >= now, "stop_code": None})
                    if code:
                        out.append({"machine_id": mid, "state": "stopped", "from_at": iso(a), "to_at": iso(min(b, read)), "still": b > read, "stop_code": code})
                    at = b
            elif view == "machine_stops":
                out += [{"machine_id": mid, "machine": name, "line": line, "stopped_at": iso(a), "ended_at": iso(b) if b <= read else None, "known_until": iso(min(b, read)), "seconds": (min(b, read) - a).total_seconds(), "stop_code": c, "stop_reason": WHY[c], "then_state": "runs" if b <= read else ""} for a, b, c in stops]
            elif view == "machine_days" and tells:
                home = timezone(timedelta(hours=8))
                first = now.astimezone(home).replace(hour=0, minute=0, second=0, microsecond=0)
                for n in range(DAYS):
                    a, b = first - timedelta(days=n), min(first - timedelta(days=n - 1), read.astimezone(home))
                    still_s = sum((min(b, y) - max(a, x)).total_seconds() for x, y, _ in stops if y > a and x < b)
                    whole = (b - a).total_seconds()
                    out.append({"machine_id": mid, "machine": name, "day": a.date().isoformat(), "running_s": whole - still_s, "stopped_s": still_s, "unknown_s": 0, "stops": sum(a <= x < b for x, _, _ in stops), "made": int((whole - still_s) / 60 * pace) if pace else None})
            elif view == "machine_today":
                step = 300
                start = int((now - timedelta(hours=25)).timestamp()) // step * step
                for s in SIGNALS[mid]:
                    for t in range(start, int(read.timestamp()) + 1, step):
                        at = datetime.fromtimestamp(t, UTC)
                        v = self.value(mid, s, at, not any(a <= at < b for a, b, _ in stops))
                        out.append({"machine_id": mid, "metric": s[0], "five_minutes": iso(at), "average": v, "lowest": v - s[7] * 0.1, "highest": v + s[7] * 0.1, "readings": 30})
        return out
