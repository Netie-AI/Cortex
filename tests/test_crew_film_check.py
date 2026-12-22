"""The check of a finished film, on films that have each fault and on films that have none.

The good films are drawn and joined by the code that makes real ones. Every fault is then put into the finished file
with ffmpeg, so what is tested is what the check sees in a file, not what it was told. Skipped without ffmpeg.
"""

from __future__ import annotations

import copy
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from CortexOS.crew import film_check, film_draw, film_words, video

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not on this computer")
needs_reader = pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract is not on this computer")

KEY = "sk-" + "live-" + "Zx81Qm44Tr09Lp27Vb63"  # made up here, and in two parts so that no scanner takes it for a real one


def ff(*command: str) -> None:
    subprocess.run([video.ffmpeg(), "-y", "-loglevel", "error", *command], check=True, timeout=120)  # noqa: S603


@pytest.fixture(scope="module")
def good(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A film of two cards with words timed to a tone that stands for the voice. 7.4 seconds, square and small in bytes."""
    folder = tmp_path_factory.mktemp("good")
    shape, scenes, cues, at = "1:1", [], [], 0.0
    for i, (large, line, seconds) in enumerate((("Is it open?", "We open every day at the same time.", 3.8), ("Harbour Lane", "Come in and have a look.", 3.6))):
        data, plain, scene = film_draw.card(shape, "#0F766E", large, still=i == 0)
        (folder / f"page{i}.jpg").write_bytes(data)
        (folder / f"page{i + 2}.jpg").write_bytes(plain)
        words, held = film_words.silent(line)
        lead = 0.3 if i == 0 else 0.55
        words = [{**w, "at": w["at"] * 0.8 + lead, "until": w["until"] * 0.8 + lead} for w in words]
        scenes.append({**scene, "page": i, "ground": i + 2, "seconds": seconds, "accent": "#0F766E", "captions": film_draw.spread(words, shape, seconds)})
        cues.append((at + lead, at + lead + held * 0.8, line))
        at += seconds
    video.draw({"size": video.SHAPES[shape][0], "scenes": scenes}, folder)
    tone = folder / "tone.wav"
    parts = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b, _ in cues)
    ff("-f", "lavfi", "-i", f"aevalsrc='0.24*sin(2*PI*330*t)*({parts})':s=48000:d={at}", str(tone))
    out = folder / "good.mp4"
    ff("-f", "concat", "-safe", "0", "-i", str(folder / "list.txt"), "-i", str(tone), "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", str(out))
    starts = [0.0, scenes[0]["seconds"]]
    want = {
        "size": [1080, 1080], "seconds": at, "sound": True, "voice": cues, "texts": [],
        "captions": [{**g, "at": g["at"] + s, "until": g["until"] + s} for scene, s in zip(scenes, starts, strict=True) for g in scene["captions"]],
        "scenes": [{"at": s, "until": s + scene["seconds"], "own": False, "drawn": True} for scene, s in zip(scenes, starts, strict=True)],
    }  # fmt: skip
    return {"path": out, "want": want, "folder": folder}


def bad(good: dict[str, Any], want: dict[str, Any] | None = None, *command: str) -> dict[str, dict[str, Any]]:
    """The check of the good film after ``command`` changed it: by key, only what is wrong."""
    out = good["folder"] / "bad.mp4"
    ff("-i", str(good["path"]), *command, "-preset", "veryfast", str(out))
    return {x["key"]: x for x in film_check.look(out, want or good["want"]) if x["ok"] is False}


def test_a_good_film_passes_and_every_line_says_what_was_seen(good: dict[str, Any]) -> None:
    found = film_check.look(good["path"], good["want"])
    assert [x for x in found if x["ok"] is not True] == []
    assert {x["key"] for x in found} == {"plays", "length", "size", "loud", "peak", "voice", "black", "frozen", "first", "words", "private"}
    assert film_check.passed(found)
    assert all(x["said"] for x in found)


def test_a_film_without_sound_passes_only_when_none_was_asked_for(good: dict[str, Any]) -> None:
    quiet = good["folder"] / "quiet.mp4"
    ff("-i", str(good["path"]), "-an", "-c:v", "copy", str(quiet))
    want = {**good["want"], "sound": False, "voice": []}
    assert film_check.passed(film_check.look(quiet, want))
    assert film_check.passed(film_check.look(quiet, good["want"])) is False
    assert film_check.passed(film_check.look(good["path"], want)) is False


@pytest.mark.parametrize(
    ("fault", "key", "second", "command"),
    [
        ("black", "black", 2.0, ["-vf", "drawbox=c=black:t=fill:enable='between(t,2,2.7)'", "-c:a", "copy"]),
        ("frozen", "frozen", 3.9, ["-vf", "loop=loop=90:size=1:start=118,trim=end_frame=222", "-c:a", "copy"]),
        ("too loud", "loud", None, ["-c:v", "copy", "-af", "volume=11dB"]),
        ("too quiet", "loud", None, ["-c:v", "copy", "-af", "volume=-14dB"]),
        ("silent", "sound", 0.0, ["-c:v", "copy", "-af", "volume=0"]),
        ("one line lost", "voice", 4.3, ["-c:v", "copy", "-af", "volume=0:enable='gt(t,3.9)',volume=2dB"]),
        ("empty first picture", "first", 0.0, ["-vf", "drawbox=c=0x0F766E:t=fill:enable='lt(n,2)'", "-c:a", "copy"]),
        ("words off the edge", "words", None, ["-vf", "crop=1000:1080:80:0,pad=1080:1080:0:0:0x0F766E", "-c:a", "copy"]),
        ("words covered", "words", 3.7, ["-vf", "drawbox=x=0:y=880:w=1080:h=180:c=0x0F766E:t=fill:enable='between(t,3,3.8)'", "-c:a", "copy"]),
        ("wrong size", "size", None, ["-vf", "scale=720:720", "-c:a", "copy"]),
        ("cut short", "length", None, ["-t", "6", "-c:a", "copy"]),
    ],
)
def test_each_fault_is_found(good: dict[str, Any], fault: str, key: str, second: float | None, command: list[str]) -> None:
    found = bad(good, None, *command)
    assert key in found, (fault, found)
    if second is not None:
        assert found[key]["at"] == pytest.approx(second, abs=0.35), fault
    assert not film_check.passed(list(found.values()))


def test_a_broken_file_is_no_film(good: dict[str, Any], tmp_path: Path) -> None:
    whole = good["path"].read_bytes()
    half, none = tmp_path / "half.mp4", tmp_path / "none.mp4"
    half.write_bytes(whole[: len(whole) // 3])
    none.write_bytes(b"this is not a film" * 200)
    for path in (half, none):
        found = film_check.look(path, good["want"])
        assert found[0]["key"] == "plays" and found[0]["ok"] is False, path.name
    middle = bytearray(whole)
    start = whole.index(b"mdat") + 60_000
    middle[start : start + 9_000] = bytes(9_000)
    torn = tmp_path / "torn.mp4"
    torn.write_bytes(middle)
    assert film_check.look(torn, good["want"])[0]["ok"] is False


def test_words_too_short_to_read(good: dict[str, Any]) -> None:
    want = copy.deepcopy(good["want"])
    first = want["captions"][0]
    first["at"] = first["until"] - 0.4  # nine words in less than half a second
    found = {x["key"]: x for x in film_check.look(good["path"], want)}
    assert found["words"]["ok"] is False and "before they can be read" in found["words"]["said"]


@needs_reader
@pytest.mark.parametrize(
    ("text", "what"),
    [(KEY, "key"), ("http://192.168.1.20:8080/admin", "address of this computer"), ("mei.lin82@gmail.com", "email")],
)
def test_what_is_written_in_somebodys_own_clip_is_read(good: dict[str, Any], tmp_path: Path, text: str, what: str) -> None:
    """The words are only in the pictures: nobody tells the check about them."""
    note = tmp_path / "note.png"
    paper = Image.new("RGB", (1000, 120), "white")
    ImageDraw.Draw(paper).text((20, 34), text, fill="black", font=film_draw.font(text, 40))
    paper.save(note)
    out = tmp_path / "clip.mp4"
    ff("-i", str(good["path"]), "-i", str(note), "-filter_complex", "[0][1]overlay=40:120:enable='between(t,4.6,6.9)'", "-c:a", "copy", str(out))
    want = copy.deepcopy(good["want"])
    want["scenes"][1] |= {"own": True, "drawn": False}
    found = {x["key"]: x for x in film_check.look(out, want)}["private"]
    assert found["ok"] is False and what in found["said"]
    assert 4.5 <= found["at"] <= 7.0
    assert text not in found["said"], "the list does not repeat a secret"


def test_nobody_says_yes_to_what_was_not_read(good: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_TESSERACT", "0")
    want = copy.deepcopy(good["want"])
    want["scenes"][1] |= {"own": True, "drawn": False}
    found = film_check.look(good["path"], want)
    line = next(x for x in found if x["key"] == "private")
    assert line["ok"] is None and "not read" in line["said"]
    assert film_check.passed(found)


def test_a_key_in_the_words_of_the_film_is_found_without_a_reader(good: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_TESSERACT", "0")
    found = film_check.look(good["path"], {**good["want"], "texts": [("scene 2", f"Use {KEY} to enter", 3.8)]})
    line = next(x for x in found if x["key"] == "private")
    assert line["ok"] is False and line["at"] == 3.8


@pytest.mark.parametrize(
    "text",
    [KEY, "Open http://localhost:8020", "10.0.4.17", "100.95.1.2", "http://nas.local/files", r"C:\Users\mei\Desktop\price.xlsx", "/home/mei/prices", "aina.r@brightfern.example", "sales@gmail.com", "password: Tiger-2291!"],
)
def test_what_may_not_be_on_a_screen(text: str) -> None:
    assert film_check.must_not_show(f"See {text} for more")


@pytest.mark.parametrize(
    "text",
    ["RM 465,520 in November 2026", "hello@harbourlane.example", "www.harbourlane.example", "Order INV-2026-00412 today", "Version 2.4.1", "Call 03-1234 5678", "8.8.8.8 is a public address", "Saturday, 9:30 to 17:00", "Free delivery until 15 January"],
)
def test_what_a_company_may_show(text: str) -> None:
    assert film_check.must_not_show(text) == ""


def test_a_person_may_say_yes_only_to_dark_and_still() -> None:
    line = {"title": "", "said": "", "at": 0}
    assert film_check.passed([{**line, "key": "black", "ok": False}], ["black"])
    for key in ("private", "plays", "loud", "words", "first", "size", "length", "sound", "voice", "peak"):
        assert not film_check.passed([{**line, "key": key, "ok": False}], [key, "black", "frozen"]), key
    assert not film_check.passed([])
