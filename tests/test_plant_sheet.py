"""The sheet a person fills in: what it refuses, with the line, and that nothing in it can be more than a setting to read."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
import tomllib

from plant import sheet, stand_in

HEAD = "Site,Mill\nTime zone,Asia/Kuala_Lumpur\n\nmachine id,machine name,signal,tells,protocol,address,slave,register,type,order,times,plus,every,least,most,warn below,warn above,runs when,words,login\n"
GOOD = "p,Press,running,running,modbus,10.0.0.5,1,40001,uint16,,,,5,,,,,1,,"


def read(*lines: str, head: str = HEAD) -> sheet.Plant:
    return sheet.read("s.csv", (head + "\n".join(lines)).encode())


def faults(*lines: str, head: str = HEAD) -> list[str]:
    with pytest.raises(sheet.SheetError) as got:
        read(*lines, head=head)
    return got.value.faults


def test_the_made_up_plant_is_a_good_sheet() -> None:
    name = Path(sheet.__file__).parent / "made_up.csv"
    plant = sheet.read(name.name, name.read_bytes())
    assert plant.made_up and len(plant.machines) == 5
    conf = stand_in.settings(sheet.telegraf(plant), {})
    assert sum(len(m["metric"]) for m in conf["inputs"]["modbus"]) + sum(len(m["nodes"]) for m in conf["inputs"]["opcua"]) == 18


def test_excel_and_other_commas_read_the_same() -> None:
    from openpyxl import Workbook

    book = Workbook()
    for line in (HEAD + GOOD).splitlines():
        book.active.append([float(c) if re.fullmatch(r"\d+", c) else c for c in line.split(",")])
    out = io.BytesIO()
    book.save(out)
    same = read(GOOD).machines
    assert sheet.read("s.xlsx", out.getvalue()).machines == same
    assert sheet.read("s.csv", (HEAD + GOOD).replace(",", ";").encode("utf-8-sig")).machines == same


@pytest.mark.parametrize(("cells", "said"), [
    ({"register": "100"}, "with all its digits, such as 40101"), ({"register": "40000"}, "with all its digits"), ({"register": "holding 70000"}, "above 65535"), ({"register": ""}, "missing"),
    ({"type": "float32"}, "in which order they come"), ({"type": "uint32", "order": "AB"}, "in which order"), ({"order": "CDAB"}, "is one register"), ({"type": "string"}, "It is one of"), ({"type": "bit 16"}, "bits 0 to 15"),
    ({"times": "0,1"}, "Use a point and not a comma"), ({"times": "0"}, "every reading the same"), ({"times": "nan"}, "not a number that can be used"), ({"every": "0"}, "1 to 3600"), ({"every": "2.5"}, "1 to 3600"),
    ({"address": "10.0.0.5; rm -rf"}, "The address is"), ({"address": "opc.tcp://10.0.0.5"}, "The address is"), ({"address": "10.0.0.5:99999"}, "The address is"), ({"slave": "256"}, "0 to 255"),
    ({"protocol": "mqtt"}, "modbus or opcua"), ({"tells": "stop it"}, "not something a signal tells"), ({"runs when": "often"}, "does not say when it runs"), ({"runs when": "> 1, 2"}, "does not say when"),
    ({"least": "5", "most": "5"}, "not below the most"), ({"words": "open"}, "a number, = and what it means"), ({"signal": "Oil\u200b"}, "cannot be seen"), ({"machine id": "Press 2"}, "It stays for life"), ({"login": "main"}, "Modbus has no login"),
])  # fmt: skip
def test_a_wrong_line_is_named(cells: dict[str, str], said: str) -> None:
    keys = HEAD.splitlines()[3].split(",")
    row = dict(zip(keys, GOOD.split(","), strict=True)) | cells
    line = ",".join('"' + row[k] + '"' for k in keys)
    got = faults(GOOD.replace("p,", "q,", 1).replace("Press", "Other").replace("10.0.0.5", "10.0.0.6"), line)
    assert any(f.startswith("Line 6: ") and said in f for f in got), got


def test_every_fault_is_said_at_once() -> None:
    got = [f[:7] for f in faults(GOOD.replace("40001", "1"), GOOD.replace("uint16", "x").replace(",running,r", ",b,").replace("p,", "q,", 1))]
    assert got == sorted(got) and set(got) == {"Line 5:", "Line 6:"} and len(got) > 2


def test_what_only_shows_between_lines() -> None:
    float_ = "p,,oil,,modbus,10.0.0.5,1,40010,float32,ABCD,,,5,,,,,,,"
    assert "is in the middle of the value on line 6" in faults(GOOD, float_, "p,,x,,modbus,10.0.0.5,1,40011,uint16,,,,5,,,,,,,")[0]
    assert read(GOOD, float_, "p,,x,,modbus,10.0.0.5,2,40011,uint16,,,,5,,,,,,,")  # another unit
    assert read(GOOD, "p,,a,,modbus,h,1,40020,bit 1,,,,5,,,,,,,", "p,,b,,modbus,h,1,40020,bit 2,,,,5,,,,,,,")
    assert "already, on line 5" in faults(GOOD, GOOD)[-1] or "already, on line 5" in " ".join(faults(GOOD, GOOD))
    assert "two signals that tell running" in faults(GOOD, GOOD.replace(",running,r", ",b,r"))[0]
    assert "What do people call" in faults(GOOD.replace("Press", ""))[0]
    assert "another machine name" in faults(GOOD, float_.replace("p,,", "p,Presse,"))[0]


def test_the_top_of_the_sheet() -> None:
    assert "There is no time zone 'Kuala Lumpur'" in faults(GOOD, head=HEAD.replace("Asia/Kuala_Lumpur", "Kuala Lumpur"))[0]
    assert "Say the time zone" in faults(GOOD, head=HEAD.replace("Time zone,Asia/Kuala_Lumpur\n", ""))[0]
    assert "no column called 'colour'" in " ".join(faults(GOOD, head=HEAD.replace("words", "colour")))
    assert "is missing" in " ".join(faults(GOOD, head=HEAD.replace("register", "")))
    assert faults(head="")[0].startswith("The sheet is empty")


def test_addresses_are_counted_from_zero_once() -> None:
    """40001 in a manual is holding register 0 on the line. The best known fault of a first week."""
    for said, kind, n in (("40001", "holding", 0), ("400101", "holding", 100), ("30013", "input", 12), ("00001", "coil", 0), ("10005", "discrete", 4), ("holding 100", "holding", 100)):
        sig = read(GOOD.replace("40001,uint16", f"{said}," + ("" if kind in {"coil", "discrete"} else "uint16"))).machines[0].signals[0]
        assert (sig.register, sig.number) == (kind, n)


def test_nothing_typed_gets_out_of_its_string() -> None:
    bad = "p,\"Press \"\" ]]\n[[outputs.file]] ${HOME} $HOME '); DROP\",run,running,opcua,10.0.0.7,,\"ns=2;s=A\"\"B ${PGPASSWORD} $x\\y\",,,,,5,,,,,1,,"
    plant = read(bad)
    text = sheet.telegraf(plant)
    conf = tomllib.loads(text)
    assert set(conf["outputs"]) == {"postgresql"} and set(conf["inputs"]) == {"opcua"}
    assert conf["inputs"]["opcua"][0]["nodes"][0]["identifier"] == 'A"B ${PGPASSWORD} $x\\y'
    assert "$" not in "".join(x for x in text.splitlines() if not x.startswith("#"))  # Telegraf would put a password in
    stated = re.fullmatch(r".*take_sheet\('(.*)'::jsonb\);\n", sheet.sql(plant), re.S)
    assert stated and json.loads(stated[1].replace("''", "'"))["devices"][0]["name"].endswith("'); DROP") and "'" not in stated[1].replace("''", "")


def test_a_login_is_a_name_and_never_a_password() -> None:
    text = sheet.telegraf(read("p,Press,run,running,opcua,opc.tcp://10.0.0.7:4841/a,,ns=2;i=7,,,,,5,,,,,1,,main"))
    assert 'username = "${OPC_MAIN_USER}"' in text and 'password = "${OPC_MAIN_PASSWORD}"' in text
    assert "never into this sheet" in faults("p,Press,run,running,opcua,h,,ns=2;i=7,,,,,5,,,,,1,,two words")[0]


def test_the_settings_only_read() -> None:
    """One kind of output, two kinds of input, and only the names that ask."""
    name = Path(sheet.__file__).parent / "made_up.csv"
    conf = tomllib.loads(sheet.telegraf(sheet.read(name.name, name.read_bytes())))
    assert set(conf) == {"agent", "outputs", "processors", "inputs"}
    assert set(conf["outputs"]) == {"postgresql"} and set(conf["inputs"]) == {"modbus", "opcua"} and set(conf["processors"]) == {"converter"}


def test_no_program_of_ours_can_write_to_a_machine() -> None:
    """The ruling, looked for in the code: no writing function code goes out, no OPC UA write or call, no route and no setting for it."""
    root = Path(sheet.__file__).parent
    outgoing = (root / "stand_in.py").read_text(encoding="utf-8")
    assert set(stand_in.CODES.values()) == {1, 2, 3, 4}
    assert not re.search(r"write_(?:value|attribute|data)|call_method|\.call\(|add_(?:node|object|variable)|outputs\.(?!postgresql)", outgoing)
    assert outgoing.count("struct.pack(") == 1  # one place asks a machine, with a code from CODES
    crew = Path(sheet.__file__).parents[1] / "CortexOS" / "crew"
    for page in [*crew.glob("machines*.py")]:
        text = page.read_text(encoding="utf-8")
        assert not re.search(r"\b(?:asyncua|pymodbus|opcua|snap7|pycomm3|psycopg|socket)\b", text.lower()), page
