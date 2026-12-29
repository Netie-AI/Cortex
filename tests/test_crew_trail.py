"""Trails, videos and campaigns, asserted on what the person and the helper get.

The two services on this computer are played by a small server. ffmpeg is the real one: a test that
needs it is skipped where it is missing. Each rule below was seen to fail when the rule is taken out.
"""

from __future__ import annotations

import base64
import copy
import email
import email.policy
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from CortexOS.crew import campaign, mail, outputs, outputs_deck, trail, video
from CortexOS.crew.events import EventBus
from CortexOS.crew.outputs_figures import OutputError
from CortexOS.crew.outputs_routes import build_outputs_router
from CortexOS.crew.store import CrewStore
from CortexOS.crew.trail_routes import CHANNEL, build_trail_router, team_trail
from tests.crew_trail_dev import company_view
from tests.test_crew_team_room import rooms  # noqa: F401 - the made-up team

pytest_plugins = ["tests.test_crew.conftest"]

TODAY = date(2026, 12, 22)
ROOT = Path(__file__).resolve().parents[1]
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not on this computer")


def _page(size: tuple[int, int], boxes: list[dict[str, Any]]) -> bytes:
    """A stand-in for deck-engine's drawing: each box as a dark block, so there is something to see move."""
    page = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(page)
    for box in boxes:
        x, y, w, h = (box[k] * size[i % 2] for i, k in enumerate("xywh"))
        if "text" in box:
            draw.rectangle((x, y + h * 0.3, x + w * 0.7, y + h * 0.7), fill="#223344")
        elif "block" in box:
            draw.rectangle((x, y, x + w, y + h), fill="#EEF1F4")
            n = len(box["block"]["values"])
            for i in range(n):
                draw.rectangle((x + w * (i + 0.25) / n, y + h * 0.4, x + w * (i + 0.75) / n, y + h * 0.9), fill="#0F766E")
        else:
            draw.rectangle((x, y, x + w, y + h), fill="#0F766E")
    out = io.BytesIO()
    page.save(out, "JPEG", quality=80)
    return out.getvalue()


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    state = SimpleNamespace(view=company_view(TODAY), refuse=None, previews=[], hold=None, dms_code=200, old_engine=False)
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as made:
        made.writestr("ppt/presentation.xml", "<p/>")

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, data: bytes) -> None:
            self.send_response(code)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._send(state.dms_code, json.dumps(state.view).encode())

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if state.hold:
                state.hold.wait(20)
            if state.refuse:
                self._send(422, json.dumps(state.refuse).encode())
            elif self.path == "/render":
                self._send(200, pack.getvalue() + os.urandom(16))  # a file of its own each time
            elif state.old_engine and body["width"] > 1920:
                self._send(422, b'{"detail": "width"}')
            else:
                state.previews.append(body)
                slides = body["spec"]["slides"]
                shots = body.get("shots") if body.get("shots") is not None else range(len(slides))
                size = (min(body["width"], 1920), min(body["width"], 1920) * 9 // 16)
                images = {str(i): "data:image/jpeg;base64," + base64.b64encode(_page(size, slides[i].get("boxes") or [])).decode() for i in shots}
                self._send(200, json.dumps({"images": images, "report": {}}).encode())

        def log_message(self, *_a: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    for key, value in {"CREW_DMS_URL": base, "CREW_DECK_URL": base, "CREW_DMS_SPACE": "s1", "CREW_AUDIENCE": "customer"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("CREW_MAIL_MB", raising=False)
    monkeypatch.setattr(outputs, "_CURRENT", None)
    monkeypatch.setattr(trail, "_heard", [])
    monkeypatch.setattr(mail, "_root", None)  # the chain without a Mail page; with one: test_crew_round_four_mail.py
    app = FastAPI()
    accounts = {"A-1": {"name": "Bright Fern", "contact": "Aina", "email": "aina@brightfern.example"}}
    state.bus = EventBus()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path), bus=state.bus, store=CrewStore(tmp_path / "crew.db"))
    app.include_router(build_outputs_router(crew, account=accounts.get))
    app.include_router(build_trail_router(crew))
    outputs.current().set_brand("Harbour Lane Hardware", ["#0F766E", "#F2A900"])
    state.dir, state.app = tmp_path, app
    with TestClient(app) as state.http:
        yield state
    server.shutdown()
    server.server_close()


@pytest.fixture()
def quick_video(monkeypatch: pytest.MonkeyPatch):
    """A real but tiny film in place of the drawing, for tests that are about the chain."""

    def render(made, pictures, folder, *, sound=None, said=None, stop=lambda: False):
        assert len(pictures) == len(made["pages"]["slides"])
        for i in range(4):
            if stop():
                raise video.Stopped
            if said:
                said(i, 4)
            time.sleep(0.02)
        W, H = video.SHAPES[made["shape"]][0]
        out = folder / "video.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=5:d={made['seconds']}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "40", "-pix_fmt", "yuv420p", str(out)], check=True)
        return out

    monkeypatch.setattr(video, "render", render)


def _until(world: Any, trail_id: str, *states: str, key: str = "", seconds: float = 60) -> dict[str, Any]:
    end = time.time() + seconds
    while time.time() < end:
        got = world.http.get(f"/crew/trail/{trail_id}").json()
        if key:
            if _step(got, key)["state"] in states:
                return got
        elif got["state"] in states:
            return got
        time.sleep(0.05)
    raise AssertionError(f"it never became {states}: {json.dumps(got)[:1500]}")


def _step(view: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in view["steps"] if s["key"] == key)


def _files(view: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [c["file"] for c in _step(view, key)["came"] if c["kind"] == "file"]


# -- the trail is what really ran ----------------------------------------------------


def test_a_deck_leaves_a_trail_that_names_each_engine_and_its_file(world) -> None:
    made = world.http.post("/crew/outputs/deck", json={"space_id": "s1", "title": "Board pack"}).json()
    (got,) = world.http.get("/crew/trail").json()["items"]
    assert got["state"] == "done" and got["title"] == "Board pack" and got["now"] is None
    assert [(s["key"], s["engine"], s["state"], s["who"]) for s in got["steps"]] == [("figures", "DMS", "done", "Netie"), ("slides", "deck-engine", "done", "Netie")]
    assert all(s["reached_at"] and s["started_at"] and s["ended_at"] for s in got["steps"])
    assert _files(got, "slides")[0]["id"] == made["file"]["id"]
    assert [m["state"] for m in got["moves"] if m["key"] == "slides"] == ["working", "checking", "done"]


def test_a_refusal_is_failed_with_its_reason_and_the_step_after_it_never_started(world) -> None:
    world.refuse = {"error": "governance", "report": {"slides": [{"i": 1, "issues": [{"severity": "fail", "msg": "text too small"}]}]}}
    assert world.http.post("/crew/outputs/deck", json={"space_id": "s1"}).status_code == 422
    got = world.http.get("/crew/trail").json()["items"][0]
    assert got["state"] == "failed" and _step(got, "figures")["state"] == "done"
    assert "text too small" in _step(got, "slides")["note"] and _step(got, "slides")["came"] == []
    assert _step(got, "slides")["reached_at"], "it did answer, and it said no"


def test_deck_engine_that_is_off_is_failed_and_not_reached(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_DECK_URL", "http://127.0.0.1:9")
    world.http.post("/crew/outputs/deck", json={"space_id": "s1"})
    got = world.http.get("/crew/trail").json()["items"][0]
    assert _step(got, "slides")["state"] == "failed" and _step(got, "slides")["reached_at"] is None
    assert "Has it reached deck-engine: no" in outputs.run_tool("where_is", {}, "Netie")


def test_while_it_runs_the_trail_says_who_has_it_and_that_nothing_answered_yet(world) -> None:
    world.hold = threading.Event()
    work = threading.Thread(target=lambda: outputs.run_tool("make_deck", {"title": "Slow"}, "Accounts"))
    work.start()
    try:
        end = time.time() + 10
        while not (items := world.http.get("/crew/trail?open=1").json()["items"]) or _step(items[0], "slides")["state"] != "working":
            assert time.time() < end
            time.sleep(0.02)
        assert items[0]["now"] == {"key": "slides", "who": "Accounts", "title": "Make the slides"}
        said = outputs.run_tool("where_is", {}, "Netie")
        assert "Who has it now: Accounts, at the step 'Make the slides'" in said
        assert "Has it reached deck-engine: no. Slides finished: no." in said and "NOT answered yet" in said
    finally:
        world.hold.set()
        work.join()
    assert world.http.get("/crew/trail?open=1").json()["items"] == []


def test_a_program_that_dies_leaves_not_known_and_never_working(world, monkeypatch: pytest.MonkeyPatch) -> None:
    code = (
        "import os, sys\nfrom pathlib import Path\nfrom CortexOS.crew import trail\n"
        "t = trail.Trails(Path(sys.argv[1]))\n"
        "with trail.job('deck', 'Cut off', 'Netie', [('slides', 'Make the slides', 'deck-engine')], trails=t):\n"
        "    with trail.step('slides'):\n        os._exit(9)\n"
    )
    assert subprocess.run([sys.executable, "-c", code, str(world.dir / "outputs")], cwd=ROOT, check=False).returncode == 9
    got = world.http.get("/crew/trail").json()["items"][0]
    assert got["state"] == "working", "for a short while nobody can know"
    monkeypatch.setattr(trail, "GONE_S", 0)
    got = world.http.get("/crew/trail").json()["items"][0]
    assert got["state"] == "unknown" and got["now"] is None and "not known how far it got" in _step(got, "slides")["note"]
    assert "NOT KNOWN" in outputs.run_tool("where_is", {}, "Netie")


def test_a_long_step_leaves_signs_of_life(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trail, "BEAT_S", 0.05)
    trails = trail.current()
    with trail.job("deck", "Long", "Netie", [("slides", "Make the slides", "deck-engine")]) as job, trail.step("slides"):
        with trails.db() as db:
            db.execute("UPDATE steps SET beat = 1 WHERE trail = ?", (job.id,))
        end = time.time() + 5
        while time.time() < end:
            with trails.db() as db:
                if db.execute("SELECT beat FROM steps WHERE trail = ?", (job.id,)).fetchone()["beat"] > 1000:
                    break
            time.sleep(0.02)
        else:
            raise AssertionError("no sign of life")
        assert trails.get(job.id)["state"] == "working"


def test_a_crash_in_a_step_is_failed_and_its_error_is_not_shown(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outputs, "build_workbook", lambda *_a, **_k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        outputs.current().workbook("s1")
    got = trail.current().find()[0]
    assert _step(got, "workbook")["state"] == "failed" and _step(got, "workbook")["note"] == trail.BROKE


def test_every_output_writes_its_trail(world) -> None:
    world.http.post("/crew/outputs/workbook", json={"space_id": "s1"})
    world.http.post("/crew/outputs/forecast", json={"space_id": "s1", "tile_id": "sales_by_month"})
    world.http.post("/crew/outputs/email-draft", json={"purpose": "follow_up", "account_id": "A-1"})
    by = {v["kind"]: v for v in world.http.get("/crew/trail").json()["items"]}
    assert set(by) == {"workbook", "forecast", "email"} and all(v["state"] == "done" for v in by.values())
    assert _files(by["workbook"], "workbook")[0]["kind"] == "xlsx" and _files(by["email"], "email")[0]["kind"] == "eml"


def test_work_in_a_private_thread_is_no_job_of_the_company(world) -> None:
    here = outputs.current()
    with outputs.private("ann"):
        made = [here.deck("s1", "My secretword talk")["file"], here.workbook("s1")["file"], here.email_draft("follow_up", account_id="A-1")["file"]]
        here.forecast("s1", "sales_by_month")
        here._keep("xlsx", "Secretword list", b"x", "Netie", "s1")
    assert trail.current().find() == [] and "secretword" not in world.http.get("/crew/trail").text.lower()
    assert all(f["private"] for f in made)


def test_a_file_kept_outside_a_job_says_only_that_it_was_made(world) -> None:
    outputs.current()._keep("xlsx", "List", b"x", "helper:Netie", "s1")
    (got,) = trail.current().find()
    assert [(s["state"], s["engine"], s["who"]) for s in got["steps"]] == [("done", "workbook", "helper:Netie")]


def test_the_event_stream_rings_for_the_chat_and_for_the_page(world) -> None:
    world.http.get("/crew/trail")  # the page has been read once, so the server knows its loop
    chat, page = world.bus.subscribe("chat-1"), world.bus.subscribe(CHANNEL)
    with trail.in_room("chat-1"):
        outputs.current().workbook("s1")
    world.http.get("/crew/trail")
    event, data = chat.queue.get_nowait()
    assert event == "trail" and set(data) == {"id", "state"} and not page.queue.empty()
    room = world.http.get("/crew/trail/room/chat-1").json()
    assert room["trail"]["id"] == data["id"] and world.http.get("/crew/trail/room/other").json()["trail"] is None


def test_nothing_is_offered_outside_customer_mode(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "operator")
    assert world.http.get("/crew/trail").status_code == 404
    assert outputs.run_tool("where_is", {}, "Netie").startswith("DENIED")


# -- the message ---------------------------------------------------------------------


def test_every_message_on_offer_is_true() -> None:
    offered = campaign.claims(company_view(TODAY), today=TODAY)
    texts = {c["id"]: c["text"] for c in offered}
    assert texts == {
        "sales_year": "Our sales in November 2026 were 25% higher than a year before",  # 465520 against 372450
        "sales_month": "Our sales rose 8.4% in November 2026",  # 465520 against 429450
        "sales_best": "November 2026 was our best month of the last 12",
        "best_kind": "What our customers buy most: Power tools, 34.2% of our sales in 12 months",  # 1612400 of 4712870
    }


def test_bad_news_gives_no_message_and_nothing_is_stretched(world) -> None:
    for tile in world.view["tiles"]:
        if tile["id"] == "sales_by_month":
            tile["rows"][-1]["sales"] = "100.00"
        if tile["id"] == "sales_by_category":
            tile.update(status="missing", rows=[])
    assert campaign.claims(world.view, today=TODAY) == []
    made = world.http.post("/crew/trail/campaign", json={}).json()
    got = _until(world, made["id"], "failed")
    assert "no true message" in _step(got, "figures")["note"] and _step(got, "slides")["state"] == "waiting"


def test_what_goes_outside_names_no_customer_and_no_debt() -> None:
    view = company_view(TODAY)
    inside = json.dumps([t["rows"] for t in view["tiles"] if t["id"] in {"overdue_customers", "top_customers", "owed"}])
    names, amounts = set(re.findall(r'"customer": "([^"]+)"', inside)), {"612480", "214905", "612,48", "214,90"}
    for claim in campaign.claims(view, today=TODAY):
        spec = json.dumps(campaign.campaign_deck(view, claim, {}, today=TODAY))
        assert not [n for n in names if n in spec] and not [a for a in amounts if a in spec]
        assert "margin" not in spec.lower() and "profit" not in spec.lower()


@pytest.mark.parametrize(
    ("words", "ok"),
    [("In November we sold 25% more than last year", True), ("Sales up 8.4% in November 2026", True), ("Sales up 26% in November 2026", False), ("Our sales fell 25%", False),
     ("The best hardware shop in Klang, up 25%", False), ("We are a friendly shop", False), ("25%", False), ("Guaranteed 25% growth", False)],
)  # fmt: skip
def test_own_words_need_a_figure_that_is_ours_and_points_the_same_way(words: str, ok: bool) -> None:
    offered = campaign.claims(company_view(TODAY), today=TODAY)
    if ok:
        assert campaign.check_words(words, offered)["text"] == words
    else:
        with pytest.raises(OutputError):
            campaign.check_words(words, offered)


# -- the video -----------------------------------------------------------------------


def _decks() -> list[dict[str, Any]]:
    view = company_view(TODAY)
    brand = {"name": "Harbour Lane Hardware", "colors": ["#0F766E"]}
    return [outputs_deck.build(view, brand=brand, today=TODAY)[0], *(campaign.campaign_deck(view, c, brand, offer="Free delivery until 15 January", today=TODAY) for c in campaign.claims(view, today=TODAY))]


@pytest.mark.parametrize("shape", list(video.SHAPES))
def test_every_number_in_the_video_is_in_the_deck(shape: str) -> None:
    for deck in _decks():
        made = video.script(deck, shape)
        shown = video.figures(made["pages"]["slides"])
        assert shown and shown <= video.figures({"slides": deck["slides"], "meta": deck["meta"]})
        charts = [b["block"] for p in made["pages"]["slides"] for b in p["boxes"] if "block" in b]
        ours = [b for s in deck["slides"] for b in s.get("blocks") or [] if b["type"] == "chart"]
        assert charts
        for chart in charts:  # each bar keeps its own name, value and decimals
            pairs = set(zip(chart["categories"], chart["values"], strict=True))
            assert any(pairs <= set(zip(o["categories"], o["values"], strict=True)) and chart["decimals"] == o["decimals"] for o in ours)
            assert all(0 <= i < len(chart["values"]) for i in chart["highlight"])


def test_a_number_that_is_not_in_the_deck_stops_the_video(monkeypatch: pytest.MonkeyPatch) -> None:
    deck = _decks()[1]
    real = video._shorter

    def wrong(block, most):
        out = real(block, most)
        out["values"][-1] += 1
        return out

    monkeypatch.setattr(video, "_shorter", wrong)
    with pytest.raises(OutputError, match="not in the slides"):
        video.script(deck, "16:9")


@pytest.mark.parametrize("shape", list(video.SHAPES))
def test_words_stay_inside_the_safe_part_and_do_not_lie_on_each_other(shape: str) -> None:
    (_, (w, h), _) = video.SHAPES[shape]
    for deck in _decks():
        for slide in deck["slides"]:
            frame = video._content(slide, shape, "#0F766E") if slide["layout"] != "cover" else None
            if frame is None:
                continue
            boxes = [b["at"] for b in frame.boxes if "text" in b or "block" in b]
            low = 0.84 if shape == "9:16" else 0.97  # phones cover the lowest part of a tall video
            for x, y, bw, bh in boxes:
                assert x >= 26 and x + bw <= w - 26 and y >= (100 if shape == "9:16" else 26) and y + bh <= h * low, (shape, slide["title"], (x, y, bw, bh))
            for i, a in enumerate(boxes):
                for b in boxes[i + 1 :]:
                    apart = a[0] + a[2] <= b[0] + 1 or b[0] + b[2] <= a[0] + 1 or a[1] + a[3] <= b[1] + 1 or b[1] + b[3] <= a[1] + 1
                    assert apart, (shape, slide["title"], a, b)


def test_each_picture_is_held_long_enough_to_read_and_the_whole_is_under_the_limit() -> None:
    for deck in _decks():
        made = video.script(deck, "16:9")
        for scene in made["scenes"][:-1]:
            shown = max((p["at"] for p in scene["parts"]), default=0)
            assert scene["seconds"] >= min(video.LONGEST_S, scene["words"] / video.WORDS_A_SECOND) and shown < scene["seconds"] - 1
        assert made["seconds"] <= video.MOST_S
    short = video.script(_decks()[0], "16:9", most=30)
    assert short["seconds"] <= 30 and any("longer than 30 seconds" in n for n in short["notes"])


def test_the_end_card_is_the_company_and_a_deck_without_one_still_ends() -> None:
    last = video.script(_decks()[1], "16:9")
    words = [b["text"] for b in last["pages"]["slides"][-1]["boxes"] if "text" in b]
    assert "Harbour Lane Hardware" in words
    nameless = outputs_deck.build(company_view(TODAY), today=TODAY)[0]
    assert video.script(nameless, "1:1")["scenes"][-1]["title"] == "The end"


def test_a_deck_with_nothing_to_show_is_refused() -> None:
    with pytest.raises(OutputError, match="nothing a video can show"):
        video.script({"slides": [{"layout": "cover", "title": "Hi"}, {"layout": "table", "title": "Rows", "blocks": [{"type": "table", "rows": []}]}]}, "16:9")


def test_a_company_with_a_number_in_its_name_gets_a_video() -> None:
    deck = {
        "slides": [
            {"layout": "cover", "title": "Hello"},
            {"title": "One figure", "blocks": [{"type": "kpis", "items": [{"label": "Shops", "value": "12"}]}]},
        ],
        "meta": {},
    }
    for made in (
        video.script(deck, "16:9", company="Studio 54 Bakery"),
        video.script({**deck, "style": {"brand": {"name": "Studio 54 Bakery"}}}, "16:9"),
    ):
        words = [b["text"] for p in made["pages"]["slides"] for b in p["boxes"] if "text" in b]
        assert "Studio 54 Bakery" in words and made["scenes"]


def test_lines_left_out_of_a_list_are_told() -> None:
    deck = {
        "slides": [
            {"layout": "cover", "title": "Hello"},
            {"title": "Seven things", "blocks": [{"type": "bullets", "items": ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf"]}]},
        ],
        "meta": {},
    }
    note = "'Seven things': 3 more lines of its list had no room."
    assert note in video.script(deck, "16:9")["notes"]
    assert note in video.slides(deck, "16:9", [1])["notes"]


@needs_ffmpeg
def test_a_real_small_film_is_drawn_moved_and_read_back(tmp_path: Path) -> None:
    deck = _decks()[1]
    made = video.script(deck, "1:1", most=16)
    pages = [_page((1920, 1080), p["boxes"]) for p in made["pages"]["slides"]]
    seen: list[tuple[int, int]] = []
    out = video.render(made, pages, tmp_path, said=lambda a, b: seen.append((a, b)))
    facts = video.check(out, made)
    assert (facts["width"], facts["height"]) == (1080, 1080) and not facts["sound"]
    assert seen[-1][0] == seen[-1][1] and seen == sorted(seen)

    def green(at: float) -> int:
        picture = video.picture_at(out, at).resize((108, 108))
        return sum(1 for r, g, b in picture.getdata() if g > r + 40 and g > 90)

    start = made["scenes"][0]["seconds"]
    before, during, after = green(start + 0.9), green(start + 1.5), green(start + made["scenes"][1]["seconds"] - 0.3)
    assert before < during < after, "the bars grow in, they are not there at once"


@needs_ffmpeg
def test_a_blank_or_short_film_does_not_pass(tmp_path: Path) -> None:
    made = {"shape": "1:1", "seconds": 3.0}
    blank = tmp_path / "blank.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x0F766E:s=1080x1080:r=5:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(blank)], check=True)
    with pytest.raises(OutputError) as caught:
        video.check(blank, made)
    assert any("blank" in r for r in caught.value.reasons)
    with pytest.raises(OutputError) as caught:
        video.check(blank, {**made, "seconds": 9.0})
    assert any("should last" in r for r in caught.value.reasons)


@needs_ffmpeg
def test_a_stop_ends_the_drawing_and_leaves_no_process(tmp_path: Path) -> None:
    made = video.script(_decks()[1], "1:1")
    pages = [_page((1920, 1080), p["boxes"]) for p in made["pages"]["slides"]]
    began = time.time()
    with pytest.raises(video.Stopped):
        video.render(made, pages, tmp_path, stop=lambda: time.time() - began > 1.5)
    assert time.time() - began < 15
    left = subprocess.run(["pgrep", "-f", str(tmp_path)], capture_output=True, text=True, check=False).stdout
    assert not left.strip()


@needs_ffmpeg
def test_an_older_deck_maker_still_gives_a_video(world, quick_video) -> None:
    world.old_engine = True
    deck = outputs.current().deck("s1")["file"]
    got = outputs.current().video(deck["id"], "9:16")
    assert got["size"] == [1080, 1920] and world.previews[-1]["width"] == 1920


@needs_ffmpeg
def test_make_video_starts_and_does_not_say_it_is_done(world, quick_video) -> None:
    assert "no slides yet" in outputs.run_tool("make_video", {}, "Marketing")
    outputs.current().deck("s1", "Board pack")
    said = outputs.run_tool("make_video", {"shape": "9:16"}, "Marketing")
    assert said.startswith("Started, not finished")
    trail_id = re.search(r"[0-9a-f]{32}", said)[0]
    got = _until(world, trail_id, "done")
    (film,) = _files(got, "video")
    assert film["kind"] == "mp4" and film["picture"] and got["steps"][0]["who"] == "Marketing"
    play = world.http.get(film["url"] + "?show=1", headers={"range": "bytes=0-99"})
    assert play.status_code == 206 and play.headers["content-disposition"].startswith("inline") and play.headers["content-type"] == "video/mp4"
    assert world.http.get(film["url"]).headers["content-disposition"].startswith("attachment")
    assert world.http.get(film["picture"]).content[:2] == b"\xff\xd8"


@needs_ffmpeg
def test_sound_is_only_the_persons_own_file(world, tmp_path: Path) -> None:
    assert world.http.post("/crew/outputs/sound?filename=a.mp3", content=b"not sound").status_code == 422
    tone = tmp_path / "tone.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", str(tone)], check=True)
    kept = world.http.post("/crew/outputs/sound?filename=My tune.wav", content=tone.read_bytes()).json()
    assert kept["kind"] == "wav" and kept["name"] == "My tune.wav"


def test_slides_can_be_looked_at_one_by_one(world) -> None:
    deck = outputs.current().deck("s1")["file"]
    count = world.http.get(f"{deck['url']}/slides").json()["count"]
    assert count == len(outputs.current().spec(deck["id"])["slides"])
    assert world.http.get(deck["picture"]).headers["content-type"] == "image/jpeg"
    assert world.previews[-1]["shots"] == [0]
    assert world.http.get(deck["picture"] + f"?n={count - 1}").status_code == 200 and world.http.get(deck["picture"] + f"?n={count}").status_code == 404
    drawn = len(world.previews)
    world.http.get(deck["picture"] + "?n=1")
    assert len(world.previews) == drawn, "each slide is drawn once"


# -- the chain -----------------------------------------------------------------------


def _start(world: Any, **more: Any) -> dict[str, Any]:
    made = world.http.post("/crew/trail/campaign", json={"offer": "Free delivery until 15 January", "account_id": "A-1", **more})
    assert made.status_code == 200, made.text
    return _until(world, made.json()["id"], "needs_you")


@needs_ffmpeg
def test_the_whole_chain_waits_twice_for_the_person_and_attaches_both_files(world, quick_video) -> None:
    got = _start(world)
    assert got["now"] == {"key": "message", "who": "you", "title": "Agree the message"}
    assert [o["id"] for o in got["ask"]["options"]] == ["sales_year", "sales_month", "sales_best", "best_kind"]
    assert "RM 465,520" in got["ask"]["options"][0]["hint"] and "Free delivery" in got["ask"]["about"]
    assert _step(got, "slides")["state"] == "waiting" and not outputs.current().files()
    world.http.post(f"/crew/trail/{got['id']}/answer", json={"claim": "sales_month"})
    got = _until(world, got["id"], "done", key="email")
    got = _until(world, got["id"], "needs_you")
    assert got["now"]["key"] == "send" and got["title"] == "Campaign: Our sales rose 8.4% in November 2026"
    (deck,), (film,), (draft,) = _files(got, "slides"), _files(got, "video"), _files(got, "email")
    mail = email.message_from_bytes(world.http.get(draft["url"]).content, policy=email.policy.default)
    assert mail["X-Unsent"] == "1" and mail["To"] == "aina@brightfern.example"
    held = {p.get_filename(): p.get_payload(decode=True) for p in mail.iter_attachments()}
    assert held == {deck["name"]: world.http.get(deck["url"]).content, film["name"]: world.http.get(film["url"]).content}
    words = mail.get_body().get_content()
    assert "Our sales rose 8.4% in November 2026." in words and "Free delivery until 15 January." in words and "video and the slides are attached" in words
    said = outputs.run_tool("where_is", {"about": "campaign"}, "Netie")
    assert "Has it reached deck-engine: yes. Slides finished: yes.\nVideo finished: yes.\nAttached to the email draft: slides yes, video yes.\nSent: no." in said
    done = world.http.post(f"/crew/trail/{got['id']}/sent").json()
    assert done["state"] == "done" and "You said that you sent it" in _step(done, "send")["came"][0]["text"]


def test_no_tool_can_say_yes_or_send(world) -> None:
    got = _start(world)
    names = {t["function"]["name"] for t in outputs.TOOLS}
    assert {"start_campaign", "make_video", "where_is"} <= names and not [n for n in names if re.search(r"send|post|answer|approve", n)]
    for tool in outputs.TOOLS:
        for args in ({"claim": "sales_month", "trail": got["id"]}, {"about": got["id"], "yes": True}):
            if tool["function"]["name"] in {"where_is", "make_video"}:
                outputs.run_tool(tool["function"]["name"], args, "Netie")
    assert _until(world, got["id"], "needs_you")["now"]["key"] == "message"
    source = "".join((ROOT / "CortexOS/crew" / f).read_text() for f in ("campaign.py", "trail.py", "trail_routes.py", "video.py", "outputs.py"))
    assert not re.search(r"smtplib|\.press\(|sendmail|/crew/mail", source)


def test_a_step_can_be_tried_again_alone_and_keeps_what_came_before(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outputs.Outputs, "video", lambda *_a, **_k: (_ for _ in ()).throw(OutputError("no")))
    got = _start(world)
    world.refuse = {"error": "spec", "errors": ["busy"]}
    world.http.post(f"/crew/trail/{got['id']}/answer", json={"claim": "sales_year"})
    got = _until(world, got["id"], "failed")
    end = time.time() + 20
    while not got["again"] and time.time() < end:  # offered once the work has let go of the job
        got = world.http.get(f"/crew/trail/{got['id']}").json()
    assert got["again"] == ["figures", "slides"] and "busy" in _step(got, "slides")["note"]
    assert world.http.post(f"/crew/trail/{got['id']}/again", json={"step": "video"}).status_code == 409
    world.refuse = None
    assert world.http.post(f"/crew/trail/{got['id']}/again", json={"step": "slides"}).status_code == 200
    got = _until(world, got["id"], "done", key="slides")
    assert _step(got, "slides")["tries"] == 2 and _step(got, "message")["tries"] == 1 and _step(got, "figures")["tries"] == 1


def test_a_yes_holds_only_while_the_figure_is_the_same(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(campaign, "_slides", lambda *_a: False)
    monkeypatch.setitem(campaign._DO, "slides", lambda *_a: False)
    got = _start(world)
    world.http.post(f"/crew/trail/{got['id']}/answer", json={"claim": "sales_year"})
    time.sleep(0.2)
    world.http.post(f"/crew/trail/{got['id']}/again", json={"step": "figures"})
    assert "still holds" in _step(_until(world, got["id"], "done", key="figures"), "message")["note"] or _until(world, got["id"], "done", key="message")
    time.sleep(0.3)
    world.view = copy.deepcopy(world.view)
    world.view["tiles"][0]["rows"][-1]["sales"] = "480000.00"
    world.http.post(f"/crew/trail/{got['id']}/again", json={"step": "figures"})
    got = _until(world, got["id"], "needs_you")
    assert got["now"]["key"] == "message" and "28.9%" in got["ask"]["options"][0]["label"]


@needs_ffmpeg
def test_stop_keeps_what_is_done_and_the_job_can_go_on(world, monkeypatch: pytest.MonkeyPatch, quick_video) -> None:
    quick, slow = video.render, threading.Event()

    def render(*a, stop=lambda: False, **k):
        while not stop() and not slow.is_set():
            time.sleep(0.02)
        if stop():
            raise video.Stopped
        return quick(*a, stop=stop, **k)

    monkeypatch.setattr(video, "render", render)
    got = _start(world)
    world.http.post(f"/crew/trail/{got['id']}/answer", json={"claim": "sales_year"})
    _until(world, got["id"], "working", key="video")
    assert world.http.post(f"/crew/trail/{got['id']}/stop").status_code == 200
    got = _until(world, got["id"], "stopped")
    assert _files(got, "slides") and _step(got, "video")["state"] == "stopped" and _step(got, "email")["state"] == "waiting" and "video" in got["again"]
    slow.set()
    end = time.time() + 10
    while world.http.post(f"/crew/trail/{got['id']}/again", json={"step": "video"}).status_code != 200:
        assert time.time() < end
        time.sleep(0.05)
    assert _until(world, got["id"], "needs_you")["now"]["key"] == "send"


@needs_ffmpeg
@pytest.mark.parametrize("room", ["smaller", "none"])
def test_a_video_too_big_for_mail_is_made_smaller_or_left_out_and_said(world, monkeypatch: pytest.MonkeyPatch, quick_video, room: str) -> None:
    got = _start(world)
    real = video.script(campaign.campaign_deck(world.view, campaign.claims(world.view)[0], {}, offer="Free delivery until 15 January"), "16:9")
    need = real["seconds"] * 700_000 / 8 / 1024 / 1024
    monkeypatch.setenv("CREW_MAIL_MB", f"{need if room == 'smaller' else 0.2:.3f}")
    monkeypatch.setattr(outputs.Outputs, "video", _heavy(outputs.Outputs.video))
    world.http.post(f"/crew/trail/{got['id']}/answer", json={"claim": "sales_year"})
    got = _until(world, got["id"], "done", key="email")
    facts = " ".join(c.get("text", "") for c in _step(got, "email")["came"])
    draft = next(f for f in _files(got, "email") if f["kind"] == "eml")
    mail = email.message_from_bytes(world.http.get(draft["url"]).content, policy=email.policy.default)
    held, words = [p.get_filename() for p in mail.iter_attachments()], mail.get_body().get_content()
    if room == "smaller":
        assert any(n.endswith("for mail.mp4") for n in held) and "a smaller copy" in facts and "video" in words
        assert sum(len(p.get_payload(decode=True)) for p in mail.iter_attachments()) <= campaign.mail_limit()
    else:
        assert [n.rsplit(".", 1)[-1] for n in held] == ["pptx"] and "video is NOT attached" in facts and "video" not in words
        assert "Attached to the email draft: slides yes, video no." in outputs.run_tool("where_is", {}, "Netie")


def _heavy(real):
    """The same film with weight added at its end, so it is over the limit for mail."""

    def video_(self, *a, **k):
        made = real(self, *a, **k)
        with (self.root / f"{made['file']['id']}.mp4").open("ab") as out:
            out.write(b"\0" * 12_000_000)
        with self._db() as db:
            db.execute("UPDATE files SET size = size + 12000000 WHERE id = ?", (made["file"]["id"],))
        return made

    return video_


def test_the_mail_page_gets_the_draft_and_tells_when_it_is_sent(world, monkeypatch: pytest.MonkeyPatch) -> None:
    given = []
    monkeypatch.setattr(campaign, "_mail", lambda *a: given.append(a) or "The draft is ready on the Mail page (#/mail/draft-7).")
    trails = trail.current()
    deck = outputs.current().deck("s1")["file"]
    film = outputs.current()._keep("mp4", "Film", b"film", "Netie", "s1")
    claim = {**campaign.claims(world.view)[0], "rests_on": ""}
    made = trails.open("campaign", "Campaign", "Netie", campaign.STEPS, body={"space_id": "s1", "account_id": "A-1", "offer": "", "shape": "16:9", "sound_id": "", "deck": deck["id"], "video": film["id"], "claim": claim})
    for key in campaign.ORDER[:4]:
        trails.move(made, key, "done")
    campaign.again(made, "email")
    got = _until(world, made, "needs_you")
    assert given[0][0] == "aina@brightfern.example" and given[0][3] == [deck["id"], film["id"]]
    assert got["draft"]["link"] == "#/mail/draft-7" and not campaign.mail_sent(8)
    assert campaign.mail_sent(7) and world.http.get(f"/crew/trail/{made}").json()["state"] == "done"


def test_a_campaign_cut_off_between_steps_is_not_known(world, monkeypatch: pytest.MonkeyPatch) -> None:
    made = trail.current().open("campaign", "Cut", "Netie", campaign.STEPS, body={})
    monkeypatch.setattr(trail, "GONE_S", 0)
    time.sleep(0.01)
    got = world.http.get(f"/crew/trail/{made}").json()
    assert got["state"] == "unknown" and got["again"] == ["figures"]


def test_text_from_a_job_is_never_read_as_figures_or_orders(world) -> None:
    bad = "**Buy** {{x}} <b>now</b> " + "x" * 300
    assert world.http.post("/crew/trail/campaign", json={"offer": bad}).status_code == 422
    made = campaign.start("s1", offer="**Buy** {{x}} now", who="Netie")
    assert trail.current().body(made)["offer"] == "Buy x now"
    _until(world, made, "needs_you")


def test_a_job_of_several_helpers_has_a_trail_too(rooms) -> None:  # noqa: F811
    """Read from what each helper did, like the team room, so the two cannot differ."""
    room = rooms(slow=0.05)
    room.ask()
    room.until(lambda v: sum(h["state"] in {"working", "waiting"} for h in v["helpers"]) == 3)
    busy = team_trail(room.crew, room.space)
    assert busy["kind"] == "team" and busy["state"] == "working" and len(busy["steps"]) == 3 and busy["now"]["who"]
    seen = room.until(lambda v: v["job"] and not v["job"]["live"], timeout=60)
    after = team_trail(room.crew, room.space)
    assert after["state"] == seen["job"]["state"] and [s["state"] for s in after["steps"]] == [h["state"] for h in seen["helpers"]] and after["now"] is None
    assert {c["file"]["name"] for s in after["steps"] for c in s["came"]} == {f["name"] for h in seen["helpers"] for f in h["files"]}


def test_decimal_reading_of_figures() -> None:
    assert video.figures("RM 1,612,400 in 12 months, up 8.4%") == {Decimal("1612400"), Decimal(12), Decimal("8.4")}
    assert video.figures({"x": 3, "values": [5, 6.5], "size": 9}) == {Decimal(5), Decimal("6.5")}


def test_the_trail_file_belongs_to_the_company(world, tmp_path: Path) -> None:
    outputs.current().workbook("s1")
    outputs.put(outputs.Outputs(tmp_path / "other"))
    assert trail.current().find() == []
    with sqlite3.connect(world.dir / "outputs" / "trail.db") as db:
        assert db.execute("SELECT COUNT(*) FROM trails").fetchone()[0] == 1
