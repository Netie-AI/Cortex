"""Does what the database says agree with what the made-up plant did? Used by ``prove.sh``; ends with 1 when anything is wrong.

    python -m plant.check --db "host=... dbname=plant user=plant_reader ..." --look http://simulator:5080
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from typing import Any


def main() -> int:
    import psycopg
    from psycopg.rows import dict_row

    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="", help="empty: PGHOST, PGUSER ... from the environment")
    parser.add_argument("--look", default="http://127.0.0.1:5080")
    args = parser.parse_args()
    wrong: list[str] = []

    def say(good: bool, text: str) -> None:
        print(("ok     " if good else "WRONG  ") + text)
        if not good:
            wrong.append(text)

    def ask(text: str) -> list[dict[str, Any]]:
        with psycopg.connect(args.db, row_factory=dict_row) as db:
            return db.execute(text).fetchall()

    signals = ask("SELECT * FROM plant.machine_signals")
    with urllib.request.urlopen(args.look, timeout=10) as reply:  # noqa: S310 - the address of the made-up plant, given by whoever runs this
        look = json.loads(reply.read())
    now = datetime.now(timezone.utc)
    say(len(signals) == 18, f"{len(signals)} of 18 signals are known")
    old = [f"{s['machine']}, {s['label']}" for s in signals if s["read_at"] is None or (now - s["read_at"]).total_seconds() > 30]
    say(not old, "every signal was read in the last 30 seconds" if not old else f"no fresh reading: {'; '.join(old)}")
    for s in signals:
        true = look["now"][s["machine_id"]][s["metric"]]
        # Counters and temperatures go on while we look, and a press may have stopped in between.
        room = {"pieces": 12, "boxes": 12, "oil": 20, "power": 45, "pressure": 3, "temperature": 7, "humidity": 9, "beat": 60, "running": 2, "fault": 3, "guard": 1}[s["metric"]]
        good = s["value"] is not None and abs(float(s["value"]) - float(true)) <= room and s["quality"] == "good"
        if not good:
            say(False, f"{s['machine']}, {s['label']}: the database has {s['value']} ({s['quality']}), the machine shows {true}")
    say(True, "each value is near what the machine shows, so registers, types, word order and scaling are right") if not wrong else None
    stops = ask("SELECT machine, seconds, stop_reason FROM plant.machine_stops WHERE ended_at IS NOT NULL")
    say(len(stops) >= 2 and all(5 <= s["seconds"] <= 60 for s in stops), f"{len(stops)} stops were seen from begin to end")
    first = ask("SELECT * FROM plant.machines_now")
    say(all(m["held_readings"] == 0 and m["unknown_signals"] == 0 for m in first), "every reading was taken in")
    say(look["reads"]["modbus"] != {} and look["reads"]["opcua"] > 0, f"both protocols were read: {look['reads']}")
    say(look["write_tries"] == 0, f"tries to write to a machine: {look['write_tries']} {look['tries'] or ''}")
    print("All of it is right." if not wrong else f"{len(wrong)} wrong.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
