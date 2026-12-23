"""The plant database against a real PostgreSQL: what is taken in, what is marked, and how the stretches, hours and days come out."""

from __future__ import annotations

import os
import random
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from plant import sheet
from tests.plant_base import fresh, server

UTC = timezone.utc
Row = tuple[datetime, str, str, str, float | None, str | None]


@pytest.fixture(scope="module")
def dsn() -> Iterator[str]:
    with server() as where:
        yield where


class Base:
    """One database with a plant of its own."""

    def __init__(self, dsn: str, lines: str, tz: str = "Asia/Kuala_Lumpur") -> None:
        import psycopg

        self.dsn = fresh(dsn, "plant_t")
        self.db = psycopg.connect(self.dsn, autocommit=True)
        self.db.execute("SET timezone = 'UTC'")
        self.take(lines, tz)
        self.now = datetime.now(UTC).replace(microsecond=0)

    def take(self, lines: str, tz: str = "Asia/Kuala_Lumpur", site: str = "Mill") -> list[str]:
        head = "machine id,machine name,signal,tells,protocol,address,slave,register,type,order,times,plus,every,least,most,runs when,words\n"
        self.plant = sheet.read("s.csv", f"Site,{site}\nTime zone,{tz}\n{head}{lines}".encode())
        return [r[0] for r in self.db.execute(sheet.sql(self.plant).split("on;", 1)[1])]

    def put(self, rows: list[Row], who: str = "") -> None:
        with self.db.cursor() as cur, cur.copy('COPY intake.readings (ts, site, device_id, metric, value, "Quality") FROM STDIN') as copy:
            for r in rows:
                copy.write_row(r)

    def one(self, text: str, *args: Any) -> Any:
        got = self.db.execute(text, args).fetchone()
        return got[0] if got and len(got) == 1 else got

    def all(self, text: str, *args: Any) -> list[Any]:
        return self.db.execute(text, args).fetchall()

    def states(self) -> list[tuple[Any, ...]]:
        return self.all("SELECT device_id, began, ended, state, code FROM plant.states ORDER BY 1, 2")


PRESS = 'p,Press,running,running,modbus,h,1,40001,uint16,,,,10,0,9,1,\np,,fault,fault,modbus,h,1,40002,uint16,,,,10,,,,1=Guard open\np,,pieces,count,modbus,h,1,40003,uint16,,,,10,,,,\np,,oil,,modbus,h,1,40010,float32,ABCD,,,10,-20,200,,\n'


def told(base: Base, seconds_ago: float, value: float | None, metric: str = "running", device: str = "p", quality: str | None = None, site: str = "mill") -> Row:
    return (base.now - timedelta(seconds=seconds_ago), site, device, metric, value, quality)


def test_a_stop_is_a_stretch_with_its_reason(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 600 - 10 * i, 1 if i < 20 or i > 40 else 0) for i in range(60)] + [told(b, 600 - 10 * i, 1 if 21 <= i <= 40 else 0, "fault") for i in range(60)])
    assert [(s[3], s[4]) for s in b.states()] == [("runs", None), ("stopped", 1), ("runs", None)]
    stop = b.one("SELECT seconds, stop_reason, then_state FROM plant.machine_stops")
    assert stop == (210, "Guard open", "runs")  # the reason came one reading after the stop
    assert b.one("SELECT state, tells_state FROM plant.machines_now") == ("runs", True)


def test_silence_is_never_running(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 4000 - 10 * i, 1) for i in range(100)])  # ends 50 minutes ago
    state, last, seen = b.one("SELECT state, last_state, last_reading_at FROM plant.machines_now")
    assert (state, last) == ("unknown", "runs") and seen == b.now - timedelta(seconds=3010)
    b.put([told(b, 5, 1)])
    assert [s[3] for s in b.states()] == ["runs", "unknown", "runs"]
    run, stop, none = b.one("SELECT sum(running_s), sum(stopped_s), sum(unknown_s) FROM plant.machine_days")
    assert (run, stop, none) == (990, 0, 3005)


@pytest.mark.parametrize("seed", range(int(os.environ.get("PLANT_SEEDS", "12"))))
def test_any_order_and_any_batches_give_the_same_history(dsn: str, seed: int) -> None:
    """A backlog, two collectors, a batch sent twice: what comes out is what in one straight line comes out."""
    luck = random.Random(seed)
    rows: list[Row] = []
    b = Base(dsn, PRESS + "p,,beat,alive,modbus,h,1,40020,uint16,,,,10,,,,\n")
    state, count, beat, t = 1, 65000, 0, 7200
    while t > 10:
        if luck.random() < 0.05:
            state = 1 - state
        if luck.random() < 0.02:
            t -= luck.choice((40, 65, 300, 900))  # nothing came
        frozen = luck.random() < 0.3
        beat += not frozen
        count = (count + state * luck.randint(0, 9)) % 65536
        for metric, value in (("running", state), ("fault", 0 if state else luck.choice((0, 1, 2))), ("pieces", count), ("beat", beat % 65536)):
            if luck.random() < 0.97:
                rows.append(told(b, t, value, metric, quality=luck.choice((None, "OK (0x0)")) if luck.random() < 0.98 else "BadNoCommunication (0x80310000)"))
        t -= 10
    b.put(rows)
    straight = (b.states(), b.all("SELECT * FROM plant.hours ORDER BY 1, 2, 3"), b.all("SELECT * FROM plant.latest ORDER BY 1, 2"), b.one("SELECT seen, state, began, code FROM plant.cursors"))
    assert len(straight[0]) > 6
    b.db.execute("TRUNCATE plant.readings, plant.hours, plant.latest, plant.states, plant.cursors")
    mixed = rows + luck.sample(rows, 40)
    if seed % 3 == 0:
        mixed = rows[:]  # in order, in small pieces: how it is on a good day
    elif seed % 3 == 1:
        luck.shuffle(mixed)
    else:  # an hour of backlog comes after the news
        cut = len(rows) // 2
        mixed = rows[cut:] + rows[:cut]
    while mixed:
        n = luck.choice((1, 7, 40, 200))
        b.put(mixed[:n])
        mixed = mixed[n:]
    assert b.one("SELECT count(*) FROM intake.held") == 0
    assert b.states() == straight[0]
    hours = b.all("SELECT * FROM plant.hours ORDER BY 1, 2, 3")
    assert [(h[:4], h[5:]) for h in hours] == [(h[:4], h[5:]) for h in straight[1]]
    assert b.all("SELECT * FROM plant.latest ORDER BY 1, 2") == straight[2]
    assert b.one("SELECT seen, state, began, code FROM plant.cursors") == straight[3]


def test_a_life_sign_that_stands_still_makes_the_rest_old(dsn: str) -> None:
    """The connection answers and says running, and the machine's program has hung an hour ago."""
    b = Base(dsn, PRESS + "p,,beat,alive,modbus,h,1,40020,uint16,,,,10,,,,\n")
    rows = [told(b, 3600 - 10 * i, 1) for i in range(360)] + [told(b, 3600 - 10 * i, min(i, 60), "beat") for i in range(360)]
    b.put(rows)
    state, last, seen = b.one("SELECT state, last_state, last_reading_at FROM plant.machines_now")
    assert (state, last) == ("unknown", "runs") and seen == b.now - timedelta(seconds=2940)  # one minute more is believed: it may only have been slow
    assert b.one("SELECT sum(running_s) FROM plant.machine_days") <= 660


def test_a_clock_that_runs_ahead_is_said_and_not_believed(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 4000, 1)])
    b.put([told(b, -8 * 3600, 1), told(b, -8 * 3600, 40.0, "oil")])
    assert b.one("SELECT state FROM plant.machines_now") == "unknown"
    assert b.one("SELECT site_clock_ahead_s FROM plant.machines_now") == pytest.approx(8 * 3600, abs=5)
    assert b.one("SELECT quality FROM plant.readings WHERE metric = 'oil'") == "clock"
    assert b.one("SELECT read_at FROM plant.machine_signals WHERE metric = 'oil'") is None
    assert b.one("SELECT count(*) FROM plant.machine_hours WHERE metric = 'oil'") == 0


def test_a_clock_that_runs_behind_shows(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 8 * 3600, 1)])
    assert b.one("SELECT state, now() - site_arrived_at < interval '10 seconds' FROM plant.machines_now") == ("unknown", True)
    assert b.one("SELECT site_behind_s FROM plant.machines_now") == pytest.approx(8 * 3600, abs=5)


def test_what_is_wrong_is_marked_and_left_out(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 50, 40.0, "oil"), told(b, 40, float("nan"), "oil"), told(b, 30, 3.2e9, "oil"), told(b, 20, 41.0, "oil", quality="Bad (0x80000000)"), told(b, 15, None, "oil"), told(b, 10, 42.0, "oil", quality="OK (0x0)")])
    assert b.all("SELECT quality, value FROM plant.readings ORDER BY ts") == [("good", 40), ("bad", None), ("doubtful", 3.2e9), ("bad", None), ("bad", None), ("good", 42)]
    assert b.one("SELECT average, readings FROM plant.machine_hours") in {(41, 2), (40, 1), (42, 1)}  # an hour may end in between


def test_scaling_a_bit_and_a_counter_that_is_full(dsn: str) -> None:
    b = Base(dsn, "p,Press,n,count,modbus,h,1,40001,uint16,,0.5,,10,,,,\np,,b3,,modbus,h,1,40002,bit 3,,,,10,,,,\np,,t,,modbus,h,1,40003,int16,,0.1,-40,10,,,,\n")
    at = b.now.replace(minute=0, second=0) - timedelta(hours=2)
    b.put([(at + timedelta(seconds=10 * i), "mill", "p", "n", float(v), None) for i, v in enumerate((65530, 65534, 2, 6, 0, 3))])
    assert b.one("SELECT made FROM plant.machine_hours WHERE metric = 'n'") == (4 + 4 + 4 + 0 + 3) / 2  # full once, set to zero once
    b.put([(at + timedelta(hours=1, seconds=10 * i), "mill", "p", "n", float(v), None) for i, v in enumerate((3, 50_000, 49_000, 49_004))])
    assert sum(r[0] for r in b.all("SELECT made FROM plant.machine_hours WHERE metric = 'n'")) == (15 + 49_997 + 0 + 4) / 2, "a counter that went back a little did not make 49,000 pieces"
    b.put([told(b, 5, 0b1000, "b3"), told(b, 5, 615, "t")])
    assert b.one("SELECT value FROM plant.machine_signals WHERE metric = 'b3'") == 1
    assert b.one("SELECT value, scaling FROM plant.machine_signals WHERE metric = 't'") == (pytest.approx(21.5), "times 0.1, plus -40")


def test_a_day_is_a_day_at_the_site(dsn: str) -> None:
    """Kathmandu is 5 hours 45 minutes ahead: its day and its hours begin at a quarter past in UTC."""
    b = Base(dsn, PRESS, "Asia/Kathmandu")
    midnight = datetime(b.now.year, b.now.month, b.now.day, 18, 15, tzinfo=UTC) - timedelta(days=2)
    b.put([(midnight + timedelta(seconds=10 * i), "mill", "p", "running", 1.0, None) for i in range(-360, 361)] + [(midnight + timedelta(seconds=10 * i), "mill", "p", "pieces", 1000.0 + i, None) for i in range(-360, 361)])
    days = b.all("SELECT day, running_s, made FROM plant.machine_days ORDER BY day")
    assert [d[0] for d in days] == [(midnight + timedelta(hours=1)).date(), (midnight + timedelta(hours=8)).date()]
    assert [d[1] for d in days] == [3600, 3600] and [d[2] for d in days] == [359, 361]
    assert {h.minute for (h,) in b.all("SELECT hour FROM plant.machine_hours")} == {15}


def test_the_hour_that_comes_twice_in_autumn(dsn: str) -> None:
    b = Base(dsn, PRESS, "Europe/Berlin")
    b.put([(datetime(2026, 10, 25, 0, 30, tzinfo=UTC) + timedelta(minutes=10 * i), "mill", "p", "oil", 20.0, None) for i in range(12)])
    assert [r[0] for r in b.all("SELECT hour FROM plant.machine_hours ORDER BY hour")] == [datetime(2026, 10, 25, h, tzinfo=UTC) for h in (0, 1, 2)]


def test_a_new_name_keeps_the_history(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 100 - 10 * i, 1) for i in range(10)])
    assert b.take(PRESS.replace("p,Press,", "p,Press 4 (new motor),")) == []
    assert b.one("SELECT machine, called_before, renamed_at IS NOT NULL, state FROM plant.machines_now") == ("Press 4 (new motor)", "Press", True, "runs")
    said = b.take(PRESS.replace("p,Press,", "q,Press,").replace("\np,", "\nq,"))
    assert said == ["Press 4 (new motor) (p) is not in the sheet any more. It is put away, and its history stays."]
    assert b.one("SELECT count(*) FROM plant.readings") == 10
    b.put([told(b, 5, 1)])  # the collector still has the old settings
    assert b.one("SELECT device_id, metric, n FROM plant.strangers") == ("p", "running", 1)
    assert b.one("SELECT unknown_signals FROM plant.machines_now") == 1


def test_another_site_cannot_take_a_machine(dsn: str) -> None:
    import psycopg

    b = Base(dsn, PRESS)
    with pytest.raises(psycopg.errors.RaiseException, match="already at another site"):
        b.take(PRESS, site="Other")
    b.put([told(b, 5, 1, site="other")])
    assert b.one("SELECT count(*) FROM plant.readings") == 0 and b.one("SELECT site FROM plant.strangers") == "other"


def test_a_mistake_in_the_sheet_can_be_put_right(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.put([told(b, 600 - 10 * i, 1 if i < 30 else 2) for i in range(60)] + [told(b, 600 - 10 * i, 250.0, "oil") for i in range(60)] + [told(b, 600 - 10 * i, 10.0 * i, "pieces") for i in range(60)])
    assert b.one("SELECT quality FROM plant.machine_signals WHERE metric = 'oil'") == "doubtful"
    before = b.one("SELECT sum(made) FROM plant.machine_hours")
    said = b.take(PRESS.replace("0,9,1,", '0,9,"1, 2",').replace("float32,ABCD,,", "float32,ABCD,0.1,"))
    assert len(said) == 2 and "work_out_again('p')" in said[0]
    assert [s[3] for s in b.states()] == ["runs", "stopped"]
    assert b.one("SELECT plant.work_out_again('p')") == "180 readings worked out again"
    assert [s[3] for s in b.states()] == ["runs"]
    assert b.one("SELECT value, quality FROM plant.machine_signals WHERE metric = 'oil'") == (25, "good")
    assert b.one("SELECT sum(made) FROM plant.machine_hours") == before


def test_nothing_is_lost_when_taking_in_fails(dsn: str) -> None:
    b = Base(dsn, PRESS)
    b.db.execute("ALTER TABLE plant.latest RENAME TO latest_")
    b.put([told(b, 5, 1)])  # the collector hears nothing of it, or it would throw the batch away
    assert b.one("SELECT count(*) FROM intake.held") == 1 and b.one("SELECT count(*) FROM intake.readings") == 0
    b.db.execute("ALTER TABLE plant.latest_ RENAME TO latest")
    assert b.one("SELECT held_readings FROM plant.machines_now") == 1
    assert b.one("SELECT intake.try_again()") == 1
    assert b.one("SELECT state, held_readings FROM plant.machines_now") == ("runs", 0)


def test_the_two_logins_can_do_what_they_are_for(dsn: str) -> None:
    import psycopg

    b = Base(dsn, PRESS)
    b.put([told(b, 5, 1)])
    collector, reader = (psycopg.connect(b.dsn.replace("user=postgres", f"user={u}"), autocommit=True) for u in ("plant_collector", "plant_reader"))
    collector.execute("INSERT INTO intake.readings VALUES (now(), 'mill', 'p', 'running', 0, NULL)")
    assert b.one("SELECT last_state FROM plant.machines_now") == "stopped"
    for text in ("SELECT * FROM intake.readings", "SELECT * FROM plant.readings", "DELETE FROM intake.readings", "CREATE TEMP TABLE batch_ (x int)", "SELECT plant.work_out_again('p')", "SELECT plant.take_sheet('{}')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            collector.execute(text)
    for view in ("machines_now", "machine_signals", "machine_stops", "machine_states", "machine_days", "machine_hours", "machine_today"):
        reader.execute(f"SELECT * FROM plant.{view}")
    for text in ("SELECT * FROM plant.readings", "INSERT INTO intake.readings VALUES (now())", "UPDATE plant.devices SET name = 'x'"):
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
            reader.execute(text)


def test_a_hostile_name_is_only_a_name(dsn: str) -> None:
    b = Base(dsn, PRESS.replace("p,Press,", "p,\"'); DROP TABLE plant.readings; -- <img src=x> $$ {}\",").replace("Guard open", "it's open"))
    assert b.one("SELECT machine FROM plant.machines_now") == "'); DROP TABLE plant.readings; -- <img src=x> $$ {}"
    b.put([told(b, 5, 1, device="'; DROP TABLE plant.devices; --" * 9, metric="x" * 500)])
    assert b.one("SELECT length(device_id), length(metric) FROM plant.strangers") == (80, 80)
    b.put([told(b, 5, 1, device=f"d{i}") for i in range(3000)])
    assert b.one("SELECT count(*) FROM plant.strangers") == 500  # a list that cannot be filled up


@pytest.mark.skipif(not os.environ.get("PLANT_FLOOD"), reason="takes a minute: PLANT_FLOOD=1")
def test_a_million_readings_at_once(dsn: str) -> None:
    """The line was down for days and the buffer comes in one go, or one device gone mad."""
    b = Base(dsn, "".join(f"m{d},Machine {d},running,running,modbus,h{d},1,40001,uint16,,,,1,0,9,1,\nm{d},,pieces,count,modbus,h{d},1,40002,uint16,,,,1,,,,\nm{d},,oil,,modbus,h{d},1,40010,float32,ABCD,,,1,-20,200,,\nm{d},,power,,modbus,h{d},1,40020,int16,,0.1,,1,,,,\n" for d in range(10)))
    began = time.monotonic()
    for part in range(4):
        with b.db.cursor() as cur, cur.copy('COPY intake.readings (ts, site, device_id, metric, value, "Quality") FROM STDIN') as copy:
            for i in range(part * 6250, (part + 1) * 6250):
                at = (b.now - timedelta(seconds=25_000 - i)).isoformat()
                for d in range(10):
                    on = (i // 700 + d) % 5 != 0
                    copy.write("".join(f"{at}\tmill\tm{d}\t{m}\t{v}\t\\N\n" for m, v in (("running", int(on)), ("pieces", i % 65536), ("oil", 40 + i % 7), ("power", 385))))
    took = time.monotonic() - began
    assert b.one("SELECT count(*) FROM plant.readings") == 1_000_000 and b.one("SELECT count(*) FROM intake.held") == 0
    began = time.monotonic()
    b.put([told(b, 0, 1, device="m3")])
    one = time.monotonic() - began
    looks = {}
    for view in ("machines_now", "machine_signals", "machine_stops", "machine_days", "machine_hours", "machine_today WHERE machine_id = 'm3' AND metric = 'oil'"):
        began = time.monotonic()
        b.all(f"SELECT * FROM plant.{view}")
        looks[view[:15]] = round(time.monotonic() - began, 3)
    print(f"\n1,000,000 readings in {took:.0f} s; one more in {one * 1000:.0f} ms; views {looks}")
    assert took < 240 and one < 0.5 and all(v < 2 for v in looks.values())
