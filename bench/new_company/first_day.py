"""After ``run.py``: figures, customers, slides, workbook and forecast for the newest company.

    python bench/new_company/first_day.py [http://127.0.0.1:8021]

Prints each step with the seconds since the start, and exits 1 when a step is refused.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8021") + "/crew/"
START = time.time()
refused = 0


def call(method: str, path: str, body: Any = None) -> Any:
    global refused
    request = urllib.request.Request(  # noqa: S310 - the address is the operator's own
        BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as reply:  # noqa: S310
            return json.load(reply)
    except urllib.error.HTTPError as exc:
        refused += 1
        return {"refused": exc.code, "text": exc.read(600).decode("utf-8", "replace")}


def say(what: str, told: Any, limit: int = 700) -> None:
    print(int(time.time() - START), what, json.dumps(told, ensure_ascii=False)[:limit], flush=True)


def main() -> int:
    space = call("GET", "gather")[0]["space_id"]
    say("space", call("PUT", "company/space", {"space_id": space}))
    call("POST", "company/numbers/build", {})
    view = call("GET", "company/numbers")
    while view.get("building", {}).get("running"):
        time.sleep(5)
        view = call("GET", "company/numbers")
    say("built", view.get("building"))
    for tile in view.get("tiles", []):
        good = tile["status"] == "ok"
        say(f"{tile['id']} {tile['status']}", tile["rows"][:4] if good else tile.get("needs"))
        if tile.get("left_out"):
            say("  left out", tile["left_out"])
    for point in (view.get("insights") or {}).get("points") or []:
        say("advice", [point["headline"], point["because"]])
    found = call("POST", "company/import", {"space_id": space})
    keys = [p["key"] for p in found.get("proposals", []) if p["action"] == "add"]
    added = call("POST", f"company/import/{found.get('import_id')}/confirm", {"accept": keys})
    say("customers", [r.get("name") for r in added.get("added", [])])
    say("slides", call("POST", "outputs/deck", {"space_id": space, "title": "Business review"}), 1500)
    say("workbook", call("POST", "outputs/workbook", {"space_id": space}))
    ahead = {"space_id": space, "tile_id": "sales_by_month", "periods": 2}
    told = call("POST", "outputs/forecast", ahead)
    say("forecast", {k: told.get(k) for k in ("ok", "message", "months", "past_error", "reason")})
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
