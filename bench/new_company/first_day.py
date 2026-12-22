"""After run.py: figures, customers, slides, workbook and forecast for the newest company. Prints each step."""

import json
import time
import urllib.error
import urllib.request as u

B = "http://127.0.0.1:8021/crew/"


def c(m, p, b=None, t=600):
    r = u.Request(
        B + p,
        data=None if b is None else json.dumps(b).encode(),
        method=m,
        headers={"content-type": "application/json"},
    )
    try:
        return json.load(u.urlopen(r, timeout=t))
    except urllib.error.HTTPError as e:
        return {"HTTP": e.code, "text": e.read(600).decode()}


s = c("GET", "gather")[0]["space_id"]
t0 = time.time()


def say(*a):
    print(int(time.time() - t0), *a, flush=True)


say("space", c("PUT", "company/space", {"space_id": s}))
say("build", c("POST", "company/numbers/build", {}))
while True:
    time.sleep(10)
    v = c("GET", "company/numbers")
    if not v.get("building", {}).get("running"):
        break
say("built", v.get("building"))
for t in v["tiles"]:
    say(
        t["id"],
        t["status"],
        (t.get("needs") or "")[:70] if t["status"] != "ok" else json.dumps(t["rows"][:2])[:170],
    )
for p in (v.get("insights") or {}).get("points") or []:
    say("POINT", p["headline"], "|", p["because"])
i = c("POST", "company/import", {"space_id": s})
say("import", json.dumps(i)[:500])
if "import_id" in i:
    say(
        "confirm",
        json.dumps(
            c(
                "POST",
                "company/import/%s/confirm" % i["import_id"],
                {"accept": [p["key"] for p in i["proposals"] if p["action"] != "skip"]},
            )
        )[:300],
    )
d = c("POST", "outputs/deck", {"space_id": s, "title": "Business review"})
say("deck", json.dumps(d)[:1500])
w = c("POST", "outputs/workbook", {"space_id": s})
say("workbook", json.dumps(w)[:500])
f = c("POST", "outputs/forecast", {"space_id": s, "tile_id": "sales_by_month", "periods": 2})
say("forecast", json.dumps(f)[:900])
say("activity", [a["action"] for a in c("GET", "activity?limit=30")["items"]])
