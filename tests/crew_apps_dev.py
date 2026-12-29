"""The pages of "Apps" on their own, with the real stores and a made-up company.

    python -m tests.crew_apps_dev --port 18877 [--empty] [--many 5000]

Until the part is joined to the app, this puts Apps in the rail by itself. Every name and figure is invented.
"""

from __future__ import annotations

import argparse
import functools
import io
import json
import os
import struct
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests import crew_docs_dev, crew_tables_dev
from tests.crew_docs_dev import CSP, TYPES, UI


@functools.cache
def can_look() -> str:
    """Empty when the browser that checks a page starts here, or why not. Chromium needs its own lock, and some machines do not allow it."""
    from CortexOS.crew import apps_check

    got = apps_check.see(lambda _path: (200, {"Content-Type": "text/html"}, b"<!doctype html><title>x</title><p>hello</p>"))
    return "" if got["ran"] else f"{got['why']} ({got.get('because', '')})"


ICON = "M4.5 5h15v14h-15zM4.5 9h15M7.5 7h.01M10 7h.01M8 12.500h5M8 15.500h8"
MONTHS = [131200, 128400, 149900.5, 152300, 160100, 158700, 171000, 166400, 171000, 184200, 203950.4, 91000]
FIGURES = {
    **crew_docs_dev.FIGURES,
    "tiles": [
        {**crew_docs_dev.FIGURES["tiles"][0], "row_count": 12, "rows": [{"month": f"2026-{m:02d}", "sales_rm": str(v)} for m, v in enumerate(MONTHS, 1)]},
        *crew_docs_dev.FIGURES["tiles"][1:],
    ],
}  # fmt: skip

SHOP = {
    "index.html": '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Trade fair stand (made up)</title><link rel="stylesheet" href="css/look.css"></head><body><main><p class="k">Hall 3, stand 12</p><h1>Come and see how cold a small room can be</h1><p>Tembusu Cold (made up) shows its new cold room for small food makers.</p><p><a href="day.html">What happens when</a></p><p><button id="b">How many days still?</button> <span id="n"></span></p></main><script src="js/app.js"></script></body></html>',
    "day.html": '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>What happens when</title><link rel="stylesheet" href="css/look.css"></head><body><main><h1>What happens when</h1><p>Morning: the room is opened. Afternoon: questions.</p><p><a href="index.html">Back</a></p></main></body></html>',
    "css/look.css": "body{margin:0;background:#12343b;color:#fdf6e3;font:20px/1.6 system-ui,sans-serif}main{max-width:760px;margin:0 auto;padding:12vh 24px}h1{font-size:clamp(34px,7vw,68px);line-height:1.05;margin:.2em 0}.k{color:#e1b382}a{color:#e1b382}button{font:inherit;padding:.5em 1em;border:0;border-radius:8px;background:#e1b382;color:#12343b}",
    "js/app.js": "document.getElementById('b').onclick=()=>{document.getElementById('n').textContent='Soon'};",
}


def packed(files: dict[str, bytes | str]) -> bytes:
    """Files as the page sends them."""
    raw = {k: v.encode() if isinstance(v, str) else v for k, v in files.items()}
    head = json.dumps([{"path": k, "size": len(v)} for k, v in raw.items()]).encode()
    return struct.pack(">I", len(head)) + head + b"".join(raw.values())


def zipped(files: dict[str, bytes | str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, data in files.items():
            pack.writestr(name, data)
    return out.getvalue()


def picture(colour: str, size: tuple[int, int] = (1200, 900)) -> bytes:
    """A made-up photo: a floor, a wall and some boxes."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", size, colour)
    d = ImageDraw.Draw(im)
    d.rectangle((0, size[1] * 0.7, *size), fill="#5b4a3f")
    for n in range(5):
        d.rectangle((90 + n * 210, size[1] * 0.7 - 150 - (n * 37) % 120, 250 + n * 210, size[1] * 0.7), fill=("#c9a26d", "#b98a52", "#d8b98a")[n % 3], outline="#6b4f2f", width=4)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return out.getvalue()


def shelves() -> list[dict[str, Any]]:
    import random

    rnd, out = random.Random(3), []
    for aisle in "AB":
        for bay in range(1, 11):
            for level in range(1, 5):
                for spot in ("L", "R"):
                    have = rnd.choice([0, 80, 64, 40, 12, 72])
                    tone = "empty" if not have else "low" if have < 20 else "late" if rnd.random() < 0.06 else "ok"
                    out.append({"aisle": aisle, "bay": f"{bay:02d}", "level": str(level), "spot": spot, "item": rnd.choice(["Packing tape 48 mm", "Box, small", "Stretch film"]) if have else "", "have": f"{have} boxes" if have else "", "full": have / 80, "tone": tone})
    return out


def tables() -> dict[str, str]:
    """The tables of the made-up company. They were written for a copy without sign-in, so it is off while they are made."""
    was = os.environ.get("CREW_SIGNIN")
    os.environ["CREW_SIGNIN"] = "0"  # not set would be on in customer mode
    try:
        return crew_tables_dev.seed()
    finally:
        if was is None:
            del os.environ["CREW_SIGNIN"]
        else:
            os.environ["CREW_SIGNIN"] = was


def seed(many: int = 0) -> dict[str, str]:
    from CortexOS.crew import apps, apps_make, outputs
    from CortexOS.crew.netie_brain import Person

    me, maker, store = Person("person", "person"), apps_make.current(), apps.current()
    outputs.current().set_brand("Tembusu Cold (made up)", ["#0F6B5C"])
    tables()
    out = {"low": maker.make("a page where my buyer sees what runs low", me)["id"], "quote": maker.make("a price calculator for our salespeople", me)["id"]}
    out["contact"] = maker.make("a page with our contact: phone +60 3-5555 0101, hello@tembusu.example, open Mon-Fri 9:00-18:00, Sat 9:00-13:00, address: 12 Jalan Contoh, Shah Alam (made up)", me)["id"]
    out["drop"] = maker.drop(list({k: v.encode() for k, v in SHOP.items()}.items()), me)["id"]
    # A look-browser for ship fights the test's Chromium and is told the page takes more memory than it should.
    was = os.environ.get("CREW_BROWSER")
    os.environ["CREW_BROWSER"] = "none"
    try:
        for key, who in (("low", apps.COMPANY), ("quote", apps.ME), ("drop", apps.COMPANY)):
            body = store.draft(out[key])
            store.ship(out[key], body["hash"], me, audience=who)
    finally:
        if was is None:
            os.environ.pop("CREW_BROWSER", None)
        else:
            os.environ["CREW_BROWSER"] = was
    maker.change(out["low"], store.draft(out["low"])["n"], "make it bold", me)
    if many:
        body = store.draft(out["contact"])
        with store._write() as db:
            for n in range(min(many, apps.MOST_APPS)):
                db.execute("INSERT INTO apps (id, link, title, kind, owner, owner_name, audience, created_at, changed_at) VALUES (?, ?, ?, 'made', 'person', 'person', 'me', '2026-01-01', ?)", (f"{n:012x}", f"many-{n}", f"Page number {n} for a very long list of pages", f"2026-01-01T{n % 24:02d}:00:00.000+00:00"))
                db.execute("INSERT INTO links VALUES (?, ?, '2026-01-01')", (f"many-{n}", f"{n:012x}"))
                store._step(db, f"{n:012x}", body, me, "One of many")
    return out


def app(folder: Path, model: Any = None) -> FastAPI:
    from CortexOS.crew import apps_data
    from CortexOS.crew.apps_routes import build_apps_router

    made = crew_tables_dev.app(folder)
    made.include_router(build_apps_router(made.state.crew, view=lambda: FIGURES, model=model))
    apps_data.shelves(shelves)

    @made.middleware("http")
    async def with_apps(request: Any, go: Any) -> Any:
        if request.url.path == "/app":
            got = await go(request)
            text = b"".join([part async for part in got.body_iterator]).decode()
            if "/co-apps.js" not in text:
                text = text.replace("</head>", '<link rel="stylesheet" href="/co-apps.css" /></head>')
                rail = f'<a href="#/apps" data-page="apps" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="{ICON}" /></svg><span>Apps</span></a>'
                text = text.replace('<a href="#/trail"', rail + '<a href="#/trail"').replace("</body>", '<script src="/co-apps.js"></script></body>')
            return Response(text, media_type=TYPES[".html"], headers={"content-security-policy": CSP, "cache-control": "no-store"})
        return await go(request)

    assert (UI / "app.html").is_file()
    return made


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18877)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder))
        began = time.perf_counter()
        at = {} if got.empty else seed(got.many)
        print(f"http://127.0.0.1:{got.port}/app#/apps", at, f"made in {time.perf_counter() - began:.1f} s", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
