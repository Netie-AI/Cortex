"""An object the ontology does not know keeps its own name in the Constructor skin. It never becomes ``inventory``."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from CortexOS.paths import constructor_skin_dir
from packs.dms import constructor_fetch

NODE = shutil.which("node")

#: Just enough of a page for the two scripts: every element is one bag of words that remembers what was written into it.
PAGE = r"""
const fs = require("fs"), vm = require("vm"), [, folder, given] = process.argv;
const made = {}, el = (id) => made[id] ||= { id, dataset: {}, style: {}, children: [], innerHTML: "", textContent: "", hidden: false, value: "", clientWidth: 900, clientHeight: 500,
  classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, appendChild(k) { this.children.push(k); }, setAttribute() {}, getAttribute() { return ""; }, querySelector() { return null; }, querySelectorAll() { return []; }, getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; } };
const document = { readyState: "complete", getElementById: el, createElement: () => el("new" + Math.random()), querySelectorAll: () => [], addEventListener() {}, body: el("body") };
const window = { addEventListener() {} }, store = {}, box = { window, document, console, location: { hostname: "sketch.example", pathname: "/" }, localStorage: { getItem: (k) => store[k] || null, setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; } } };
vm.createContext(box);
for (const name of ["app.js", "engine.js"]) vm.runInContext(fs.readFileSync(folder + "/" + name, "utf8"), box);
(async () => {
  const { node, say } = JSON.parse(given);
  window.Constructor.replaceGraph([{ id: "x1", kind: "ontology", x: 0, y: 0, ...node }], []);
  const reply = say ? await vm.runInContext("handleChat(" + JSON.stringify(say) + ")", box) : "";
  console.log(JSON.stringify({ form: el("inspect-form").innerHTML, reply, node: window.Constructor.getState().nodes[0] }));
})();
"""


def skin(node: dict[str, Any], say: str = "") -> dict[str, Any]:
    if NODE is None:
        pytest.skip("no node here")
    got = subprocess.run([NODE, "-e", PAGE, str(constructor_skin_dir()), json.dumps({"node": node, "say": say})], capture_output=True, text=True, timeout=60, check=False)
    assert got.returncode == 0, got.stderr
    out: dict[str, Any] = json.loads(got.stdout.splitlines()[-1])
    return out


def chosen(form: str, field: str) -> str:
    """The words of the option that is selected in one field."""
    part = form.split(f'<select name="{field}">')[1].split("</select>")[0]
    return part.split(" selected>")[1].split("</option>")[0]


def test_an_unknown_object_is_shown_by_its_own_name() -> None:
    got = skin({"object_type": "trucks", "data_point": "plate"})
    assert chosen(got["form"], "object_type") == "trucks (not known here)"
    assert chosen(got["form"], "data_point") == "plate (not known here)"
    assert 'There is no object "trucks" in this ontology' in got["form"]


def test_a_known_object_and_an_empty_one_are_what_they_are() -> None:
    got = skin({"object_type": "suppliers", "data_point": "country"})
    assert chosen(got["form"], "object_type") == "suppliers" and chosen(got["form"], "data_point") == "country"
    assert "There is no object" not in got["form"]
    bare = skin({})
    assert chosen(bare["form"], "object_type") == "(none)" and chosen(bare["form"], "action_type") == "(none)"


@pytest.mark.parametrize("name", ["__proto__", "constructor", "toString", '"><img src=x onerror=alert(1)>'])
def test_a_hostile_name_is_only_a_name(name: str) -> None:
    got = skin({"object_type": name})
    assert "<img" not in got["form"] and "There is no object" in got["form"]


def test_words_about_an_unknown_object_do_not_reach_inventory() -> None:
    got = skin({"object_type": "trucks"}, "set point sku")
    assert got["reply"].startswith("There is no object trucks in this ontology.") and "data_point" not in got["node"]
    assert skin({}, "set point sku")["reply"].startswith("Set an object first")
    assert skin({"object_type": "inventory"}, "set point sku")["node"]["data_point"] == "sku"


def test_the_fetch_refuses_an_unknown_object_even_when_the_place_says_inventory() -> None:
    got = constructor_fetch.fetch_slice(object_type="trucks", fetch_from="warehouse.inventory")
    assert got["table"] is None and got["rows"] == [] and got["row_count"] == 0 and "'trucks'" in got["error"]


def test_the_fetch_still_reads_what_is_known(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constructor_fetch, "preview_table", lambda table, **_: ([{"sku": "A1"}], 1, ["sku"]))
    got = constructor_fetch.fetch_slice(object_type="inventory", fetch_from="warehouse.inventory")
    assert got["table"] == "inventory" and got["rows"] == [{"sku": "A1"}] and got["error"] is None
