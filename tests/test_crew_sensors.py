"""A sensor from its part number. The program is compiled and run here against pretend sensors, and its registers are read back as the plant's sheet says.

Not tried here: a real board, real sensors, and the real ESP32 compiler with the real libraries.
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from CortexOS.crew import sensors
from CortexOS.crew.machines import MachineError
from plant import sheet

# Enough of Arduino and of each library to run the program. GIVES says what every sensor reads; `dead` makes it silent.
STUB = r"""
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
using std::isnan; typedef uint8_t byte;
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define FALLING 3
#define IRAM_ATTR
#define WL_CONNECTED 3
#define WIFI_STA 1
#define WIFI_NAME "n"
#define WIFI_PASSWORD "p"
#define DHT22 22
#define DEVICE_DISCONNECTED_C -127
inline bool dead = false; inline uint32_t now = 1; inline void (*onPulse)() = nullptr;
inline uint32_t millis() { return now; } inline uint32_t micros() { return now * 1000; } inline void delay(int d) { now += d; } inline void delayMicroseconds(int) {}
inline void pinMode(int, int) {} inline void digitalWrite(int, int) {} inline int digitalRead(int) { return LOW; } inline int digitalPinToInterrupt(int p) { return p; }
inline void attachInterrupt(int, void (*f)(), int) { onPulse = f; } inline unsigned long pulseIn(int, int, unsigned long) { return dead ? 0 : 5831; } inline uint32_t analogReadMilliVolts(int) { return dead ? 0 : 1800; }
struct S_ { template <class T> void print(T) {} template <class T> void println(T) {} void begin(int) {} }; inline S_ Serial;
struct W_ { void mode(int) {} void setAutoReconnect(bool) {} void begin(const char*, const char*) {} int status() { return 3; } int localIP() { return 0; } }; inline W_ WiFi;
struct T_ { void begin() {} }; inline T_ Wire;
struct ModbusIP { std::map<int, uint16_t> r; void server() {} void task() {} void addIreg(int a, uint16_t v, int n) { for (int i = 0; i < n; i++) r[a + i] = v; } void Ireg(int a, uint16_t v) { if (!r.count(a)) throw 1; r[a] = v; } };
struct DHT { DHT(int, int) {} void begin() {} float readTemperature() { return dead ? NAN : 23.5F; } float readHumidity() { return dead ? NAN : 61.0F; } };
struct OneWire { OneWire(int) {} };
struct DallasTemperature { DallasTemperature(OneWire*) {} void begin() {} void requestTemperatures() {} float getTempCByIndex(int) { return dead ? -127 : -18.5F; } };
struct Adafruit_BME280 { bool begin(int a) { return !dead && a == 0x77; } float readTemperature() { return 24; } float readHumidity() { return 55; } float readPressure() { return 100900; } };
struct Adafruit_SHT31 { bool begin(int) { return true; } float readTemperature() { return dead ? NAN : 4.5F; } float readHumidity() { return dead ? NAN : 70; } };
struct BH1750 { bool begin() { return true; } float readLightLevel() { return dead ? -1 : 320; } };
struct VL53L0X_RangingMeasurementData_t { int RangeStatus, RangeMilliMeter; };
struct Adafruit_VL53L0X { bool begin() { return true; } void rangingTest(VL53L0X_RangingMeasurementData_t* m, bool) { m->RangeStatus = dead ? 4 : 0; m->RangeMilliMeter = 812; } };
struct HX711 { void begin(int, int) {} bool wait_ready_timeout(int) { return !dead; } long read_average(int) { return 84213; } };
struct Adafruit_INA219 { bool begin() { return !dead; } float getCurrent_mA() { return 412; } float getBusVoltage_V() { return 12; } };
struct sensors_event_t { struct { float x, y, z; } acceleration; };
struct Adafruit_MPU6050 { int n = 0; bool begin() { return !dead; } bool getEvent(sensors_event_t* a, sensors_event_t*, sensors_event_t*) { a->acceleration = {0, 0, (n++ % 2 ? 1.5F : .5F) * 9.80665F}; return true; } };
"""
MAIN = r"""
#include "stub.h"
#include "SKETCH"
int main(int c, char**) { dead = c > 1; setup(); if (onPulse) { now += 100; onPulse(); now += 1; onPulse(); now += 100; onPulse(); } loop(); printf("{"); bool f = true; for (auto& p : mb.r) { printf("%s\"%d\":%d", f ? "" : ",", p.first, p.second); f = false; } printf("}"); }
"""
GIVES = {
    "DHT22": [23.5, 61], "DS18B20": [-18.5], "BME280": [24, 55, 1009], "SHT31": [4.5, 70], "BH1750": [320], "VL53L0X": [812], "HC-SR04": [100.0], "HX711": [84213], "INA219": [412, 12],
    "MPU6050": [0.5], "4-20 mA": [12], "Dry contact": [1], "Pulse counter": [2],
}  # fmt: skip


def _plant(kit: dict) -> sheet.Plant:
    return sheet.read("plant.csv", ("Site,Test\nTime zone,Asia/Kuala_Lumpur\nMade up,yes\n" + kit["sheet"]).encode())


def _run(kit: dict, folder: Path, *silent: str) -> dict[int, int]:
    if not (folder / "a").exists():
        for name in re.findall(r"#include [<\"]([\w.]+)[>\"]", kit["sketch"]):
            (folder / name).write_text('#include "stub.h"\n')
        (folder / "stub.h").write_text(STUB)
        (folder / kit["file"]).write_text(kit["sketch"])
        (folder / "main.cpp").write_text(MAIN.replace("SKETCH", kit["file"]))
        subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror=return-type", "-I.", "main.cpp", "-o", "a"], cwd=folder, check=True)
    return {int(k): v for k, v in json.loads(subprocess.run(["./a", *silent], cwd=folder, check=True, capture_output=True, text=True).stdout).items()}


def _value(sig: sheet.Signal, regs: dict[int, int]) -> float:
    assert sig.register == "input"  # the one kind of register nobody can write to
    if sig.type == "uint16":
        return regs[sig.number]
    raw = struct.pack(">HH", regs[sig.number], regs[sig.number + 1])
    return struct.unpack(">f" if sig.type == "float32" else ">I", raw)[0]


@pytest.mark.skipif(not shutil.which("g++"), reason="no C++ compiler here")
@pytest.mark.parametrize("part", [p.name for p in sensors.PARTS])
def test_what_the_sensor_says_arrives_and_a_silent_one_is_not_believed(part: str, tmp_path: Path) -> None:
    kit = sensors.kit(part, "Cold room 1", "192.168.1.50")
    signals = _plant(kit).machines[0].signals
    regs = _run(kit, tmp_path)
    assert [round(_value(s, regs), 1) for s in signals] == GIVES[part]
    assert all(s.can_min is None or s.can_min <= _value(s, regs) <= s.can_max for s in signals)
    if part not in {"Dry contact", "Pulse counter"}:  # those two cannot say that they are silent
        quiet = _run(kit, tmp_path, "dead")
        assert all(not s.can_min <= _value(s, quiet) <= s.can_max for s in signals)


def test_nothing_in_a_program_can_be_written_to() -> None:
    for p in sensors.PARTS:
        text = sensors.kit(p.name, "Room", "10.0.0.9")["sketch"]
        assert not re.search(r"add(Hreg|Coil)|onSet|WIFI_PASSWORD \"[^.]", text) and "addIreg" in text


def test_the_ways_people_write_a_part_number() -> None:
    assert [sensors.find(x).name for x in ("dht-22", "am2302", "GY-521", "4-20mA", "hc sr04", "Limit Switch")] == ["DHT22", "DHT22", "MPU6050", "4-20 mA", "HC-SR04", "Dry contact"]


def test_an_unknown_part_is_said_and_never_guessed() -> None:
    with pytest.raises(MachineError, match="no wiring here for DHT21.*Did you mean DHT22") as got:
        sensors.find("DHT21")
    assert got.value.code == 404
    with pytest.raises(MachineError, match="no wiring here for XJ-900"):
        sensors.find("XJ-900")


@pytest.mark.parametrize(("name", "address"), [("", "10.0.0.1"), ("=1+1", "10.0.0.1"), ("a\nb\x00", "10.0.0.1"), ("???", "10.0.0.1"), ("Room", ""), ("Room", "10.0.0.1; rm -rf /"), ("Room", 'x"\nvoid')])
def test_a_name_or_an_address_that_would_break_the_sheet_is_refused(name: str, address: str) -> None:
    with pytest.raises(MachineError):
        sensors.kit("DHT22", name, address)


def test_a_name_cannot_step_out_of_its_line() -> None:
    kit = sensors.kit("DHT22", 'Room \\ "A", 1', "10.0.0.1")
    assert kit["sketch"].splitlines()[0].startswith("//") and "\\" not in kit["sketch"].splitlines()[0]
    assert _plant(kit).machines[0].name == 'Room \\ "A", 1'
