"""Films on a made-up company, to look at them without the other parts.

    python -m tests.crew_film_dev --port 18811 [--data DIR]        then open http://127.0.0.1:18811/app#/films
    python -m tests.crew_film_dev --films OUT                      make three films and say what they measure

Every name, figure and picture is invented; the clips are drawn here. ``--deck`` is a real deck-engine. Without one,
``stand_in`` draws the slides from the same blocks: plainer, and good enough to see that a film works.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from PIL import Image, ImageDraw

from CortexOS.crew import campaign, film, film_draw, outputs, outputs_deck, video
from tests.crew_trail_dev import BRAND, company_view

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
OFFER = "Free delivery until 15 January"


# -- slides without deck-engine ----------------------------------------------------------------------


def _text(draw: ImageDraw.ImageDraw, text: str, box: tuple[float, float, float, float], size: float, colour: str) -> None:
    x, y, w, _ = box
    size_, line = max(8, round(size)), ""
    font = film_draw.font(text or " ", size_)
    for word in [*text.split(" "), None]:  # type: ignore[list-item]
        if word is None or (line and font.getlength(f"{line} {word}") > w):
            draw.text((x, y), line, fill=colour, font=font)
            y, line = y + size_ * 1.2, word or ""
        else:
            line = f"{line} {word}" if line else word


def stand_in(spec: dict[str, Any], slide: dict[str, Any], width: int) -> bytes:
    """One page of a deck: titles, key figures, bars, lists, and the free boxes that films use."""
    accent = ((spec.get("style") or {}).get("brand") or {}).get("accent") or video.PLAIN_ACCENT
    k, page = width / 1920, Image.new("RGB", (width, width * 9 // 16), "white")
    draw = ImageDraw.Draw(page)

    def chart(block: dict[str, Any], x: float, y: float, w: float, h: float) -> None:
        draw.rectangle((x, y, x + w, y + h), fill="#F2F4F7")
        _text(draw, block.get("title") or "", (x + 20 * k, y + 14 * k, w, 30), 20 * k, "#14211E")
        names, values, lit = block["categories"], block["values"], block.get("highlight") or []
        top, most = y + 62 * k, max(values) or 1
        for i, (name, value) in enumerate(zip(names, values, strict=True)):
            fill = accent if i in lit else "#C3C8D2"
            if block["chart"] == "hbar":
                step = (h - 80 * k) / len(names)
                _text(draw, str(name), (x + 16 * k, top + i * step + step * 0.2, 150 * k, step), 16 * k, "#14211E")
                draw.rectangle((x + 150 * k, top + i * step + step * 0.14, x + 150 * k + (w - 280 * k) * value / most, top + (i + 1) * step - step * 0.2), fill=fill)
                _text(draw, f"{value:,.0f}", (x + 160 * k + (w - 280 * k) * value / most, top + i * step + step * 0.2, 150 * k, 20), 16 * k, "#14211E")
            else:
                step, foot = (w - 40 * k) / len(names), y + h - 40 * k
                x0 = x + 20 * k + i * step
                draw.rectangle((x0 + step * 0.15, foot - (foot - top - 24 * k) * value / most, x0 + step * 0.85, foot), fill=fill)
                _text(draw, f"{value:,.0f}", (x0 + step * 0.1, foot - (foot - top - 24 * k) * value / most - 22 * k, step, 20), min(16, step / k / 5) * k, "#14211E")
                _text(draw, str(name), (x0 + step * 0.15, foot + 8 * k, step, 20), min(15, step / k / 5) * k, "#5B6864")

    if slide.get("layout") == "canvas":
        for b in slide["boxes"]:
            x, y, w, h = b["x"] * page.width, b["y"] * page.height, b["w"] * page.width, b["h"] * page.height
            if "text" in b:
                _text(draw, b["text"], (x, y, w, h), b["size"] * k, b.get("color") or "#14211E")
            elif "block" in b:
                chart(b["block"], x, y, w, h)
            else:
                draw.rectangle((x, y, x + w, y + h), fill=accent)
    else:
        cover = slide["layout"] == "cover"
        if cover:
            draw.rectangle((0, 0, page.width, page.height), fill=accent)
        ink = "white" if cover else "#14211E"
        _text(draw, slide.get("kicker") or "", (80 * k, 90 * k, 1700 * k, 0), 28 * k, "white" if cover else accent)
        _text(draw, slide.get("title") or "", (80 * k, (300 if cover else 140) * k, 1700 * k, 0), (96 if cover else 60) * k, ink)
        y = 340 * k
        for block in slide.get("blocks") or []:
            if block["type"] == "kpis":
                for i, item in enumerate(block["items"][:4]):
                    _text(draw, item["label"], (80 * k, y + i * 150 * k, 480 * k, 0), 24 * k, "#5B6864")
                    _text(draw, str(item["value"]), (80 * k, y + (34 + i * 150) * k, 480 * k, 0), 56 * k, ink)
            elif block["type"] == "chart":
                chart(block, 620 * k, y, 1220 * k, 640 * k)
        for i, item in enumerate(slide.get("items") or []):
            _text(draw, f"{item['title']}  {item.get('text', '')}", (80 * k, y + i * 110 * k, 1700 * k, 0), 44 * k, ink)
    out = io.BytesIO()
    page.save(out, "JPEG", quality=90)
    return out.getvalue()


def fake_deck_engine() -> str:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            slides = body["spec"]["slides"]
            shots = body["shots"] if body.get("shots") is not None else range(len(slides))
            images = {str(i): "data:image/jpeg;base64," + base64.b64encode(stand_in(body["spec"], slides[i], body["width"])).decode() for i in shots}
            data = json.dumps({"images": images, "report": {}}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_a: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


# -- clips drawn here -----------------------------------------------------------------------------------


def _box(draw: ImageDraw.ImageDraw, x: float, y: float, s: float, tilt: float = 0.0) -> None:
    """The red tool box that the made-up film follows."""
    d = tilt * s
    draw.polygon([(x, y + d), (x + 2.2 * s, y - d), (x + 2.2 * s, y + 1.2 * s - d), (x, y + 1.2 * s + d)], fill="#C8432B")
    draw.polygon([(x, y + d), (x + 2.2 * s, y - d), (x + 2.2 * s, y + 0.32 * s - d), (x, y + 0.32 * s + d)], fill="#A5321E")
    draw.rounded_rectangle((x + 0.7 * s, y - 0.34 * s, x + 1.5 * s, y + 0.04 * s), 0.12 * s, outline="#2B2F33", width=round(0.09 * s))
    draw.rectangle((x + 0.95 * s, y + 0.24 * s, x + 1.25 * s, y + 0.5 * s), fill="#E9C46A")


def _shelf(draw: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
    draw.rectangle((0, 0, w, h), fill="#E9DFCB")
    light = 60 + 260 * min(1.0, t / 3)
    draw.polygon([(w * 0.62, 0), (w * 0.62 + light, 0), (w * 0.3 + light, h), (w * 0.3, h)], fill="#F6EFDF")
    for row in range(3):
        y = h * (0.3 + 0.27 * row)
        draw.rectangle((0, y, w, y + 16), fill="#8A6A45")
        for i in range(7):
            x, tall = i * w / 7 + 18, 50 + (i * 37 + row * 53) % 70
            if (row, i) != (1, 3) and (row, i) != (1, 4):
                draw.rectangle((x, y - tall, x + w / 11, y), fill=("#5B7F95", "#7C9A72", "#B58E4A", "#8D7B9E")[(i + row) % 4])
    lift = max(0.0, t - 2.6)
    _box(draw, w * 0.42 + lift * 60, h * 0.57 - 1.2 * w / 13 - lift * lift * 70, w / 13)


def _van(draw: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
    draw.rectangle((0, 0, w, h), fill="#BFDDE6")
    draw.ellipse((w * 0.75, h * 0.1, w * 0.75 + 110, h * 0.1 + 110), fill="#F7E3A1")
    for i in range(9):
        x = (i * w / 5 - t * 210) % (w * 1.8) - w * 0.4
        draw.rectangle((x, h * (0.34 + 0.05 * (i % 3)), x + w / 7, h * 0.68), fill=("#D9CBB3", "#C9B79B", "#E3D7C4")[i % 3])
        for k in range(4):
            draw.rectangle((x + 24 + 40 * (k % 2), h * 0.44 + 46 * (k // 2), x + 44 + 40 * (k % 2), h * 0.44 + 24 + 46 * (k // 2)), fill="#7E98A3")
    draw.rectangle((0, h * 0.68, w, h), fill="#6D7378")
    for i in range(8):
        x = (i * w / 5 - t * 520) % (w * 1.6) - w * 0.3
        draw.rectangle((x, h * 0.84, x + w / 10, h * 0.855), fill="#EDEDE6")
    y = h * 0.47 + 3 * math.sin(t * 9)
    draw.rounded_rectangle((w * 0.2, y, w * 0.62, y + h * 0.28), 14, fill="#F4F2EC")
    draw.polygon([(w * 0.62, y + h * 0.08), (w * 0.72, y + h * 0.08), (w * 0.79, y + h * 0.18), (w * 0.79, y + h * 0.28), (w * 0.62, y + h * 0.28)], fill="#F4F2EC")
    draw.polygon([(w * 0.64, y + h * 0.1), (w * 0.71, y + h * 0.1), (w * 0.755, y + h * 0.18), (w * 0.64, y + h * 0.18)], fill="#3B4E57")
    draw.rectangle((w * 0.25, y + h * 0.05, w * 0.5, y + h * 0.21), fill="#3B4E57")
    _box(draw, w * 0.29, y + h * 0.21 - 1.2 * w / 15, w / 15)
    for x in (0.31, 0.68):
        draw.ellipse((w * x - 46, y + h * 0.28 - 44, w * x + 46, y + h * 0.28 + 48), fill="#23282B")
        a = t * 11
        draw.line((w * x - 30 * math.cos(a), y + h * 0.28 + 2 - 30 * math.sin(a), w * x + 30 * math.cos(a), y + h * 0.28 + 2 + 30 * math.sin(a)), fill="#9AA3A8", width=9)


def _bench(draw: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
    draw.rectangle((0, 0, w, h), fill="#3A4358")
    draw.rectangle((w * 0.08, h * 0.1, w * 0.4, h * 0.46), fill="#E59A57")
    draw.ellipse((w * 0.2, h * (0.22 + 0.03 * t), w * 0.2 + 90, h * (0.22 + 0.03 * t) + 90), fill="#F6CF7E")
    draw.rectangle((w * 0.23, h * 0.1, w * 0.25, h * 0.46), fill="#2A3040")
    draw.rectangle((0, h * 0.72, w, h), fill="#8C5F38")
    draw.rectangle((0, h * 0.72, w, h * 0.745), fill="#A87548")
    x = w * 0.62 + 90 * math.sin(t * 2.6)
    draw.rectangle((w * 0.5, h * 0.655, w * 0.94, h * 0.72), fill="#C79A63")
    draw.polygon([(x, h * 0.6), (x + 190, h * 0.6), (x + 205, h * 0.655), (x - 12, h * 0.655)], fill="#4E9A8E")
    _box(draw, w * 0.12, h * 0.72 - 1.2 * w / 9, w / 9)


def clip(out: Path, draw_: Any, seconds: float, size: tuple[int, int] = (1280, 720), tone: float = 0.0) -> Path:
    pipe = subprocess.Popen(  # noqa: S603
        [video.ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", "24", "-i", "-", *(["-f", "lavfi", "-i", f"anoisesrc=a=0.02:c=brown:d={seconds}"] if tone else []), "-c:v", "libx264", "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p", *(["-c:a", "aac", "-shortest"] if tone else []), str(out)],
        stdin=subprocess.PIPE,
    )  # fmt: skip
    assert pipe.stdin
    for n in range(round(seconds * 24)):
        frame = Image.new("RGB", size)
        draw_(ImageDraw.Draw(frame), *size, n / 24)
        pipe.stdin.write(frame.tobytes())
    pipe.stdin.close()
    assert pipe.wait() == 0
    return out


def footage(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = {name: folder / f"{name}.mp4" for name in ("shelf", "van", "bench")}
    for name, how, tone in (("shelf", _shelf, 0.0), ("van", _van, 1.0), ("bench", _bench, 0.0)):
        if not out[name].is_file():
            clip(out[name], how, 5.0, tone=tone)
    shop = Image.new("RGB", (1500, 1100))
    _shelf(ImageDraw.Draw(shop), 1500, 1100, 3)
    out["picture"] = folder / "shop.png"
    shop.save(out["picture"])
    return out


def add(films: film.Films, film_id: str, path: Path, viewer: str = "") -> dict[str, Any]:
    came = films.arriving(film_id, viewer)
    came.write(path.read_bytes())
    return films.add_clip(film_id, came, path.name, viewer)


# -- a made-up company -------------------------------------------------------------------------------------


def logo() -> str:
    made = Image.new("RGBA", (420, 150), (255, 255, 255, 0))
    draw = ImageDraw.Draw(made)
    draw.rectangle((0, 20, 110, 130), fill="#0F766E")
    draw.polygon([(26, 104), (55, 46), (84, 104)], fill="#F2A900")
    draw.text((132, 28), "Harbour", fill="#14211E", font=film_draw.font("H", 46))
    draw.text((132, 78), "Lane", fill="#0F766E", font=film_draw.font("H", 46))
    out = io.BytesIO()
    made.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def keep_deck(service: outputs.Outputs, spec: dict[str, Any], who: str = "person") -> dict[str, Any]:
    """Slides as if deck-engine had made them: the same words and figures, without the PowerPoint file."""
    data = b"PK" + os.urandom(12)
    outputs._remember(data, spec)
    return service._keep("pptx", spec["meta"]["title"], data, who)


def company(data: Path, deck: str = "") -> SimpleNamespace:
    os.environ["CREW_DECK_URL"] = deck or fake_deck_engine()
    os.environ["CREW_AUDIENCE"] = "customer"
    service = outputs.configure(data)
    service.set_brand(BRAND["name"], BRAND["colors"], logo())
    view = company_view()
    spec = campaign.campaign_deck(view, campaign.claims(view)[0], service.brand(), offer=OFFER)
    review, _ = outputs_deck.build(view, brand=service.brand())
    held = service.files(100)
    decks = [f for f in held if f["kind"] == "pptx"] or [keep_deck(service, review), keep_deck(service, spec)][::-1]
    return SimpleNamespace(service=service, sales=decks[0], review=decks[1], films=film.current())


LINES = {
    "question": ["Is the corner hardware shop still worth the trip?", "", "", "", "Come in this week, or order from your phone."],
    "object": ["At eight, the red box still waits on our shelf.", "By noon it is on its way across town.", "By evening, it has built somebody a new table.", "Whatever you want to build, start with us."],
}


def three(world: SimpleNamespace, out: Path) -> list[dict[str, Any]]:
    """One film of each shape: a question answered by slides, the number that surprises, and one object through the day."""
    films, made = world.films, []
    first = films.new({"deck": world.sales["id"], "story": "question", "shape": "16:9", "title": "Worth the trip"}, "person", "")
    seen = films.view(first, "")
    for scene, line in zip(seen["scene"], LINES["question"], strict=True):
        scene["line"] = line or scene["line"]
    seen["scene"][0]["large"] = "Is the corner hardware shop still worth the trip?"
    films.change(first, seen["version"], {"scenes": seen["scene"]}, "")
    made.append(first)
    second = films.new({"deck": world.sales["id"], "story": "number", "shape": "9:16", "title": "One figure from November", "voice": "bf_emma"}, "person", "")
    seen = films.view(second, "")
    seen["scene"][-1]["line"] = "Come and see why."
    films.change(second, seen["version"], {"scenes": seen["scene"]}, "")
    made.append(second)
    third = films.new({"story": "object", "shape": "1:1", "title": "The red box", "voice": "am_michael"}, "person", "")
    with tempfile.TemporaryDirectory() as temp:
        clips = footage(Path(temp))
        for name in ("shelf", "van", "bench"):
            add(films, third, clips[name])
    music = world.service.root / "tune.wav"
    subprocess.run([video.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc='0.12*(sin(2*PI*220*t)+sin(2*PI*277.2*t)+sin(2*PI*329.6*t))*(0.6+0.4*sin(2*PI*0.5*t))':d=8", str(music)], check=True)  # noqa: S603
    tune = world.service.keep_sound("Our tune.wav", music.read_bytes())
    seen = films.view(third, "")
    for scene, line, title in zip(seen["scene"], LINES["object"], ("8 in the morning", "Noon", "Evening", ""), strict=True):
        scene |= {"line": line, "title": title, "keep": scene["kind"] == "clip"}
    films.change(third, seen["version"], {"scenes": seen["scene"], "sound": tune["id"], "sources": {"8": "our opening hours"}}, "")
    made.append(third)
    out.mkdir(parents=True, exist_ok=True)
    told = []
    for film_id in made:
        began = time.time()
        films.make(film_id, "", "person", wait=True)
        seen = films.view(film_id, "")
        name = f"{seen['shape'].replace(':', 'x')}-{re.sub(r'[^a-z]+', '-', seen['title'].lower())}.mp4"
        if seen["file"]:
            shutil.copyfile(world.service.path(seen["file"]["id"]), out / name)
        elif seen["held"]:
            shutil.copyfile(films.folder(film_id) / "held.mp4", out / f"held-{name}")
        told.append({"name": name, "state": seen["state"], "error": seen["error"], "took": round(time.time() - began, 1), "steps": seen["steps"], "seconds": seen["seconds"], "bytes": (seen["file"] or {}).get("size"), "check": seen["check"], "mended": seen["mended"], "notes": seen["notes"], "words": seen["words"]})
    return told


# -- the page ---------------------------------------------------------------------------------------------------


def build_app(data: Path, deck: str = "") -> Any:
    from fastapi import FastAPI
    from fastapi.responses import FileResponse, HTMLResponse

    from CortexOS.crew.events import EventBus
    from CortexOS.crew.film_routes import build_film_router
    from CortexOS.crew.outputs_routes import build_outputs_router
    from CortexOS.crew.trail_routes import build_trail_router

    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=data), bus=EventBus(), store=SimpleNamespace(get_space=lambda _i: None))
    app.include_router(build_outputs_router(crew))
    app.include_router(build_trail_router(crew))
    app.include_router(build_film_router(crew))
    app.state.world = company(data, deck)
    csp = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'self'; base-uri 'none'"
    icon = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6.5h16v11H4zM8 6.5v11M16 6.5v11M4 10h4M4 14h4M16 10h4M16 14h4" /></svg>'

    @app.get("/app")
    def page() -> HTMLResponse:
        """The real shell, with the three lines the joiner adds."""
        html = (UI / "app.html").read_text(encoding="utf-8")
        html = html.replace("</head>", '<link rel="stylesheet" href="/co-film.css" /></head>').replace('<script src="/co-trail.js"></script>', '<script src="/co-trail.js"></script><script src="/co-film.js"></script>')
        html = html.replace('<a href="#/numbers"', f'<a href="#/films" data-page="films" class="rail__extra" hidden>{icon}<span>Films</span></a>\n    <a href="#/numbers"', 1)
        return HTMLResponse(html, headers={"content-security-policy": csp})

    @app.get("/crew/{rest:path}")
    def nothing(rest: str) -> Any:
        if rest == "company/workspace":  # the menu asks which edition this is
            return {"space": "", "edition": "business", "ask": False, "pins": None, "others": []}
        return {"ok": True} if rest.endswith("status") else {"items": [], "total": 0} if rest == "company/accounts" else []

    @app.get("/{name:path}")
    def static(name: str) -> FileResponse:
        assert re.fullmatch(r"(art/)?[a-z0-9-]+\.(css|js|png|ico|webmanifest)", name)
        return FileResponse(UI / name)

    return app


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18811)
    ap.add_argument("--data", default="")
    ap.add_argument("--deck", default="", help="a running deck-engine, such as http://127.0.0.1:8790")
    ap.add_argument("--films", default="", help="make three films into this folder and end")
    given = ap.parse_args()
    data = Path(given.data) if given.data else Path(tempfile.mkdtemp(prefix="films-"))
    if given.films:
        for one in three(company(data, given.deck), Path(given.films)):
            print(json.dumps(one, indent=1))
        return
    import uvicorn

    uvicorn.run(build_app(data, given.deck), host="127.0.0.1", port=given.port, log_level="warning")


if __name__ == "__main__":
    main()
