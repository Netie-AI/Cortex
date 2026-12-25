"""A new sensor from its part number: how to wire it, the program for a small board, and the lines of the plant's sheet that read it.

The board (an ESP32) reads the sensor and answers Modbus TCP, which the collector in ``plant/`` already speaks. So a new sensor is one more
line in the same sheet and there is no second way in. The board keeps input registers only: in Modbus nobody can write to those, and it has
no output to a machine. **Nothing here reaches a board or a machine.** It gives text, and a person puts it on the board.

An unknown part is said to be unknown, with the nearest names. A wiring is never guessed: a wrong one can break a sensor or a board.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
from dataclasses import dataclass
from typing import Any

from CortexOS.crew.machines import MachineError

#: What the board says when the sensor does not answer. Far outside every range below, so the collector marks it doubtful and never uses it.
LOST = -1e9
_NAME = re.compile(r"[^\x00-\x1f\x7f-\x9f\u2028\u2029]{1,60}")
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,120}[A-Za-z0-9])?")


@dataclass(frozen=True)
class Reads:
    signal: str
    label: str
    unit: str
    least: float | None
    most: float | None
    #: C++ that gives the value, or NAN when the sensor did not answer
    code: str
    tells: str = ""


@dataclass(frozen=True)
class Part:
    name: str
    what: str
    other: tuple[str, ...]
    wires: tuple[tuple[str, str], ...]
    reads: tuple[Reads, ...]
    libs: tuple[str, ...] = ()
    top: str = ""
    begin: str = ""
    note: str = ""
    every: int = 10


_I2C = (("VCC", "3V3"), ("GND", "GND"), ("SDA", "GPIO 21"), ("SCL", "GPIO 22"))
_MAINS = "Never connect mains voltage to the board. Anything on 230 V or 415 V is for a licensed electrician."

PARTS: tuple[Part, ...] = (
    Part("DHT22", "Temperature and humidity of a room or a store", ("AM2302", "AM2302B"), (("VCC", "3V3"), ("DATA", "GPIO 4, and 10 kOhm from DATA to 3V3"), ("GND", "GND")),
         (Reads("temperature", "Temperature", "C", -40, 80, "dht.readTemperature()"), Reads("humidity", "Humidity", "%", 0, 100, "dht.readHumidity()")),
         ("DHT sensor library", "Adafruit Unified Sensor"), "#include <DHT.h>\nDHT dht(4, DHT22);", "dht.begin();", "A module on a small board has the 10 kOhm already."),
    Part("DS18B20", "Temperature of a pipe, a tank or a cold room, on a long cable", ("DS18B20+", "DS18B20 waterproof"), (("Red, VDD", "3V3"), ("Yellow, DQ", "GPIO 4, and 4.7 kOhm from DQ to 3V3"), ("Black, GND", "GND")),
         (Reads("temperature", "Temperature", "C", -55, 125, "probe()"),), ("OneWire", "DallasTemperature"),
         "#include <OneWire.h>\n#include <DallasTemperature.h>\nOneWire wire(4);\nDallasTemperature ds(&wire);\nfloat probe() { ds.requestTemperatures(); float c = ds.getTempCByIndex(0); return c == DEVICE_DISCONNECTED_C || c == 85.0 ? NAN : c; }",
         "ds.begin();", "It says exactly 85.0 before its first measurement, so 85.0 is not used. Wire colours differ between makers: check the label."),
    Part("BME280", "Temperature, humidity and air pressure", ("GY-BME280",), _I2C,
         (Reads("temperature", "Temperature", "C", -40, 85, "there ? bme.readTemperature() : NAN"), Reads("humidity", "Humidity", "%", 0, 100, "there ? bme.readHumidity() : NAN"),
          Reads("pressure", "Air pressure", "hPa", 300, 1100, "there ? bme.readPressure() / 100.0F : NAN")),
         ("Adafruit BME280 Library", "Adafruit Unified Sensor"), "#include <Wire.h>\n#include <Adafruit_BME280.h>\nAdafruit_BME280 bme;\nbool there = false;", "there = bme.begin(0x76) || bme.begin(0x77);",
         "Many boards sold as BME280 carry a BMP280, which has no humidity. Then nothing is read, and Netie says so."),
    Part("SHT31", "Exact temperature and humidity, for cold rooms and medicine", ("SHT31-D", "SHT30", "SHT35", "GY-SHT31"), _I2C,
         (Reads("temperature", "Temperature", "C", -40, 125, "sht.readTemperature()"), Reads("humidity", "Humidity", "%", 0, 100, "sht.readHumidity()")),
         ("Adafruit SHT31 Library",), "#include <Wire.h>\n#include <Adafruit_SHT31.h>\nAdafruit_SHT31 sht;", "sht.begin(0x44);"),
    Part("BH1750", "Light, in lux", ("GY-302", "BH1750FVI"), _I2C, (Reads("light", "Light", "lx", 0, 65535, "lux()"),), ("BH1750",),
         "#include <Wire.h>\n#include <BH1750.h>\nBH1750 light;\nfloat lux() { float v = light.readLightLevel(); return v < 0 ? NAN : v; }", "Wire.begin(); light.begin();"),
    Part("VL53L0X", "Distance up to about 2 m: how full a shelf or a bin is", ("GY-530", "VL53L0XV2"), _I2C, (Reads("distance", "Distance", "mm", 0, 2000, "far()"),), ("Adafruit_VL53L0X",),
         "#include <Wire.h>\n#include <Adafruit_VL53L0X.h>\nAdafruit_VL53L0X tof;\nbool there = false;\nfloat far() { if (!there) return NAN; VL53L0X_RangingMeasurementData_t m; tof.rangingTest(&m, false); return m.RangeStatus == 4 ? NAN : m.RangeMilliMeter; }",
         "there = tof.begin();", "Nothing in reach reads as no value and not as empty."),
    Part("HC-SR04", "Distance from 2 cm to 4 m, by sound: the level of a bin", ("HCSR04", "HC SR04"), (("VCC", "5V (VIN)"), ("TRIG", "GPIO 5"), ("ECHO", "1 kOhm to GPIO 18, and 2 kOhm from GPIO 18 to GND"), ("GND", "GND")),
         (Reads("distance", "Distance", "cm", 2, 400, "far()"),), (),
         "float far() { digitalWrite(5, LOW); delayMicroseconds(3); digitalWrite(5, HIGH); delayMicroseconds(10); digitalWrite(5, LOW); unsigned long us = pulseIn(18, HIGH, 30000UL); return us == 0 ? NAN : us * 0.0343F / 2; }",
         "pinMode(5, OUTPUT); pinMode(18, INPUT);", "ECHO gives 5 V and the board takes 3.3 V. Without the two resistors it can break the board."),
    Part("HX711", "Weight, with a load cell: stock on a shelf or a scale", ("HX-711", "load cell amplifier"), (("VCC", "3V3"), ("DT", "GPIO 19"), ("SCK", "GPIO 23"), ("GND", "GND"), ("E+ E- A+ A-", "the four wires of the load cell")),
         (Reads("weight", "Weight, not set yet", "raw", -8388608, 8388607, "scale.wait_ready_timeout(500) ? (float)scale.read_average(5) : NAN"),), ("HX711 Arduino Library",),
         "#include <HX711.h>\nHX711 scale;", "scale.begin(19, 23);",
         "It gives a plain number until it is set. Note the number empty (E) and with a known weight W on it (F). In the sheet: times = W / (F - E), plus = -E x times, unit = kg, and least and most in kg."),
    Part("INA219", "Current and voltage of a small DC supply, up to 26 V and 3.2 A", ("GY-219",), _I2C,
         (Reads("current", "Current", "mA", -3200, 3200, "there ? ina.getCurrent_mA() : NAN"), Reads("voltage", "Voltage", "V", 0, 26, "there ? ina.getBusVoltage_V() : NAN")), ("Adafruit INA219",),
         "#include <Wire.h>\n#include <Adafruit_INA219.h>\nAdafruit_INA219 ina;\nbool there = false;", "there = ina.begin();", "Low DC voltage only. " + _MAINS),
    Part("MPU6050", "Shaking: whether a motor or a pump runs, and whether it runs rough", ("MPU-6050", "GY-521"), _I2C, (Reads("vibration", "Vibration", "g", 0, 4, "shake()"),), ("Adafruit MPU6050", "Adafruit Unified Sensor"),
         "#include <Wire.h>\n#include <Adafruit_MPU6050.h>\nAdafruit_MPU6050 mpu;\nbool there = false;\n"
         "float shake() { if (!there) return NAN; float sum = 0, sq = 0; for (int i = 0; i < 200; i++) { sensors_event_t a, g, t; if (!mpu.getEvent(&a, &g, &t)) return NAN;"
         " float v = sqrtf(a.acceleration.x * a.acceleration.x + a.acceleration.y * a.acceleration.y + a.acceleration.z * a.acceleration.z) / 9.80665F; sum += v; sq += v * v; delay(2); }"
         " float mean = sum / 200, var = sq / 200 - mean * mean; return var > 0 ? sqrtf(var) : 0; }",
         "there = mpu.begin();", "Screw or glue it to the housing. Watch it for a day before you set a limit."),
    Part("4-20 mA", "Any industrial sensor with a 4 to 20 mA output: pressure, level, flow", ("4-20mA", "420ma", "current loop", "transmitter"),
         (("Loop +", "+ of the sensor's own 24 V supply, to + of the sensor"), ("- of the sensor", "150 Ohm 1% to GND, and 1 kOhm from there to GPIO 34"), ("- of the supply", "GND")),
         (Reads("loop", "Loop current", "mA", 3.5, 21, "analogReadMilliVolts(34) / 150.0F"),), (), "", "pinMode(34, INPUT);",
         "Under 3.5 mA the loop is broken, so that is not used. To read bar or litres: times = range / 16, plus = -4 x times. Never put 24 V on a pin of the board."),
    Part("Dry contact", "A door, a limit switch, a relay or a lamp contact: on or off", ("limit switch", "reed switch", "door sensor", "MC-38", "relay contact", "push button"), (("One side", "GPIO 4"), ("Other side", "GND")),
         (Reads("running", "On", "", 0, 1, "digitalRead(4) == LOW ? 1.0F : 0.0F", "running"),), (), "", "pinMode(4, INPUT_PULLUP);", "Closed counts as running. A cut wire looks like open. A contact without voltage only. " + _MAINS),
    Part("Pulse counter", "Counts pieces: a light barrier or a proximity switch on a line", ("E18-D80NK", "proximity switch NPN", "light barrier", "photoelectric", "LJ12A3-4-Z/BX"), (("Brown and blue", "+ and - of its own supply"), ("Black, the output", "the input side of a PC817 optocoupler board"), ("OUT of the optocoupler", "GPIO 4"), ("GND of the optocoupler", "GND")),
         (Reads("pieces", "Pieces", "pcs", None, None, "", "count"),), (),
         "volatile uint32_t pieces = 0;\nvolatile uint32_t lastUs = 0;\nvoid IRAM_ATTR piece() { uint32_t t = micros(); if (t - lastUs > 5000) { pieces = pieces + 1; lastUs = t; } }",
         "pinMode(4, INPUT_PULLUP); attachInterrupt(digitalPinToInterrupt(4), piece, FALLING);", "Most of these have a resistor to their own 5 to 24 V inside, and that breaks a pin of the board. The optocoupler keeps the two apart. Up to 200 pieces a second, and it starts from 0 when the board starts."),
)  # fmt: skip


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _names() -> dict[str, Part]:
    return {_plain(n): p for p in PARTS for n in (p.name, *p.other)}


def offered() -> list[dict[str, Any]]:
    return [{"part": p.name, "what": p.what, "other": list(p.other)} for p in PARTS]


def find(text: Any) -> Part:
    said = str(text or "").strip()[:80]
    if not (key := _plain(said)):
        raise MachineError("Type the part number that is printed on the sensor, such as DHT22.")
    names = _names()
    if key in names:
        return names[key]
    near = list(dict.fromkeys(names[k].name for k in difflib.get_close_matches(key, names, n=3, cutoff=0.6)))
    raise MachineError(
        f"There is no wiring here for {said}, and it is not guessed, because a wrong one can break the sensor. "
        + (f"Did you mean {' or '.join(near)}? " if near else "")
        + "If it has a 4-20 mA output, an on/off contact or pulses, choose that instead.", 404,
    )  # fmt: skip


def _sketch(part: Part, name: str) -> str:
    """The program for the board. Each value stands in two input registers, the high word first (ABCD), as the sheet says."""
    regs, lines = [], []
    for n, r in enumerate(part.reads):
        if r.tells == "count":
            lines.append(f"  put({2 * n}, pieces);")
        elif r.tells == "running":
            lines.append(f"  mb.Ireg({2 * n}, (uint16_t)({r.code}));")
        else:
            lines.append(f"  keep({2 * n}, {r.code});")
        regs.append(f"//   {2 * n}  {r.label}{', ' + r.unit if r.unit else ''}")
    get = "\n".join(f'//   arduino-cli lib install "{x}"' for x in ("modbus-esp8266", *part.libs))
    return f"""// {name}: {part.name}. Made by Netie. For an ESP32 board.
// It reads the sensor and answers Modbus TCP on port 502. It has no output: nobody can switch anything through it.
//
// Input registers, two for each value:
{chr(10).join(regs)}
//
// Libraries:
{get}

#include <WiFi.h>
#include <ModbusIP_ESP8266.h>
#include "secrets.h"   // your Wi-Fi: #define WIFI_NAME "..." and #define WIFI_PASSWORD "..."
{part.top}

ModbusIP mb;

void put(uint16_t at, uint32_t v) {{ mb.Ireg(at, v >> 16); mb.Ireg(at + 1, v & 0xFFFF); }}

// A sensor that does not answer must not look like its last value: it says a number that cannot be, and Netie leaves that out.
void keep(uint16_t at, float v) {{ if (isnan(v)) v = {LOST:.0f}.0F; uint32_t bits; memcpy(&bits, &v, 4); put(at, bits); }}

void setup() {{
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {{ delay(500); Serial.print("."); }}
  Serial.print("\\nAddress: "); Serial.println(WiFi.localIP());
  {part.begin}
  mb.server();
  mb.addIreg(0, 0, {2 * len(part.reads)});
  for (uint16_t at = 0; at < {2 * len(part.reads)}; at += 2) keep(at, NAN);
}}

uint32_t last = 0;
void loop() {{
  mb.task();
  if (last && millis() - last < 2500) {{ delay(5); return; }}
  last = millis() | 1;
{chr(10).join(lines)}
}}
"""


def _number(value: float) -> str:
    return f"{value:g}" if abs(value) < 1e5 else f"{value:.0f}"


def _lines(part: Part, name: str, device: str, address: str) -> str:
    """The lines for ``plant/sheet.py``, with the heading it knows."""
    out = io.StringIO()
    write = csv.writer(out, lineterminator="\n")
    write.writerow(["machine id", "machine name", "kind", "signal", "label", "unit", "tells", "protocol", "address", "slave", "register", "type", "order", "every", "least", "most", "runs when"])
    for n, r in enumerate(part.reads):
        kind = {"count": "uint32", "running": "uint16"}.get(r.tells, "float32")
        write.writerow([
            device, name if n == 0 else "", "sensor" if n == 0 else "", r.signal, r.label, r.unit, r.tells, "modbus", f"{address}:502", 1, f"input {2 * n}", kind, "" if kind == "uint16" else "ABCD", part.every,
            "" if r.least is None else _number(r.least), "" if r.most is None else _number(r.most), "1" if r.tells == "running" else "",
        ])  # fmt: skip
    return out.getvalue()


def kit(part: Any, name: Any, address: Any) -> dict[str, Any]:
    """Everything for one new sensor. Text only: a person wires it and puts the program on the board."""
    found = find(part)
    said = " ".join(str(name or "").split())
    if not _NAME.fullmatch(said) or said[0] in "=+-@":  # the first letter: a sheet program would take it for a formula
        raise MachineError("Give it a name of up to 60 letters, such as Cold room 1.")
    device = re.sub(r"[^a-z0-9]+", "-", said.lower()).strip("-")[:40].strip("-")
    if not device:
        raise MachineError("The name needs at least one letter from a to z or a digit, such as Cold room 1.")
    where = str(address or "").strip()
    if not _HOST.fullmatch(where):
        raise MachineError("Write the address the board will have in your network, such as 192.168.1.50.")
    folder = "netie_" + device.replace("-", "_")
    return {
        "part": found.name, "what": found.what, "name": said, "id": device, "address": where, "note": found.note, "wires": [list(w) for w in found.wires],
        "reads": [{"label": r.label, "unit": r.unit} for r in found.reads], "sketch": _sketch(found, re.sub(r"[^\x20-\x7e]", "?", said).replace("\\", "/")), "file": folder + ".ino", "sheet": _lines(found, said, device, where),
        "send": [f'arduino-cli lib install "{x}"' for x in ("modbus-esp8266", *found.libs)] + [f"arduino-cli compile --fqbn esp32:esp32:esp32 {folder}", f"arduino-cli upload --fqbn esp32:esp32:esp32 -p COM3 {folder}"],
    }  # fmt: skip
