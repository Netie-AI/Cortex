# The plant side

A small program that stands at the plant, reads the machines, and keeps the readings in a PostgreSQL there. DMS reads that database, and the page Machines in Netie shows what it means. **It only reads.** There is no way in here to write to a machine: no setting, no function, no output but the database.

```
machines  --Modbus TCP, OPC UA-->  Telegraf  -->  PostgreSQL (plant)  <--read only, live--  DMS  <--  Netie
```

Telegraf (MIT) is its own image and is not in this repository. `HARDWARE_SENSORS.md` in the DMS repository says how to choose and wire the devices, and which part a licensed electrician does.

## In an afternoon

1. `python -m plant.sheet new plant.csv`, and fill it in with whoever looks after the machines. One line for each value.
2. `python -m plant.sheet check plant.csv`. Every fault is said with its line, and nothing is made until there is none.
3. Copy `env.example` to `.env` and set three passwords.
4. `python -m plant.sheet make plant.csv -o plant/out`, then `docker compose -f plant/compose.yml --env-file plant/.env up -d`.
5. Stand at each machine and compare three values with its display. Wrong by far: the word order or the type. Wrong by ten: `times`.
6. In DMS, for the company's Space: **Connected sources**, PostgreSQL, login `plant_reader`, tick the seven tables that begin with `plant.machine`, and choose **live**. A daily copy is always hours old, and Netie then says so and shows no machine as running.
7. Open Machines in Netie. Say there what an hour costs, when a machine is meant to run, and what waits for it.

After a change of the sheet: step 4 again, with `run --rm settings` and `restart collector` in place of `up -d`.

## On the first visit, before anything is installed

`python -m plant.look plant.csv` on a laptop in the machine network reads every value of the sheet once and shows it, or says why it did not come: nobody at that address, a slave that is silent, a register that is not there. A float with its words the wrong way round is noticed in most cases, and with `least` and `most` filled in it names the order that fits. No Docker and no database, and nothing is kept. Modbus needs Python 3.11 or newer (on Windows also `pip install tzdata`), OPC UA needs `asyncua`. It only reads.

A value that looks right can still be the wrong register, so compare it with the display. **Not tried** on a real machine. For OPC UA it connects without encryption, so a server that insists on encryption refuses it; the collector itself chooses what the server offers.

## The sheet

Above the columns: `Site`, `Time zone` (such as Asia/Kuala_Lumpur), and `Made up` for a plant that is not real. A CSV or an Excel file.

| Column | What it is |
|---|---|
| machine id | Small letters and digits, for life: `press-2`. The history hangs on it |
| machine name, line, area, kind, place | What people call it. A new name keeps the history. `kind`: press, packer, compressor, oven, sensor or your own word |
| signal, label, unit | A short name, what people read, and the unit after scaling |
| tells | Empty for a plain value. `running`, `fault`, `count`, or `alive`: a value that always moves while the machine's program runs |
| protocol, address | `modbus` with `192.168.1.10:502`, or `opcua` with `opc.tcp://192.168.1.20:4840` |
| slave, register, type, order | Modbus. `40101` is the number in a manual, `holding 100` is counted from 0. A bare `100` is refused, because it could be either |
| | Types: uint16, int16, uint32, int32, float32, uint64, int64, float64, or `bit 3`. Two registers and more need their order: ABCD, CDAB, BADC, DCBA |
| register | For OPC UA the node: `ns=2;s=Press1.Temperature` |
| times, plus | The reading is multiplied, and then added to |
| every | Seconds between two readings |
| least, most | What it can be. A reading outside is kept, marked doubtful and not used |
| warn below, warn above | What it should be. Outside it the page says so |
| runs when | For `running`: `1`, or `1, 2`, or `> 0.5` (a power meter also tells whether a machine runs) |
| words | What a code means: `1=Guard open; 2=Oil too warm` |
| login | For OPC UA: one word, such as `main`. The name and password are `OPC_MAIN_USER` and `OPC_MAIN_PASSWORD` in `.env` |

Ask for a login on the OPC UA server that may only read. Modbus has no logins: keep it inside the machine network.

## A new sensor from its part number

On the page Machines in Netie: **Add a sensor**. Type the part number, a name and the address the board will have. It gives the wiring, a program for an ESP32 and the lines for this sheet (`CortexOS/crew/sensors.py` holds the parts). The board answers Modbus TCP with input registers only, so nobody can write to it, and it joins the sheet like any other machine. A part that is not known is said so and never guessed. A sensor that falls silent gives -1000000000, which is outside `least` and `most`, so it is marked doubtful and not used.

The programs are compiled and run in the tests against pretend sensors. **Not tried:** a real board, real sensors, the ESP32 compiler with the real libraries. Compare the first reading with something you trust.

## What the database does

- Times are UTC. A day and an hour are those of the site.
- Good, doubtful, bad, clock: each reading is marked, and only good ones are averaged or say how a machine stands. A reading from the future is `clock`: the collector's clock is wrong, and Netie says so.
- Nothing usable for three intervals, and at least a minute: nobody knows how the machine stands. That time is `unknown`, never running and never stopped.
- A backlog is worked into the history where it belongs. A batch that comes twice counts once.
- Raw readings stay 90 days (`UPDATE plant.sites SET keep_days = 365;`), the hours and the stops stay.
- A mistake in the sheet that made old values wrong: put it right, then `SELECT plant.work_out_again('press-2');`.
- Readings that could not be taken in lie in `intake.held` with the reason. `SELECT intake.try_again();` when it is gone.

## Proof

`sh plant/prove.sh` runs the real Telegraf against a made-up plant and compares. The made-up plant counts every try to write to it, and the proof fails when that is not 0.
Without Docker: `python -m pytest tests/test_plant_sheet.py tests/test_plant_database.py tests/test_plant_whole.py tests/test_plant_look.py`, with a stand-in for Telegraf that follows the same settings file.
