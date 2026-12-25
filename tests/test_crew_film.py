"""Films: the words, the voice, a person's own clips, stop, privacy, and what "done" means.

ffmpeg is the real one. The voice is the real one where its files are (``CREW_VOICE_DIR``), and the tests that need it are
skipped elsewhere: they are not part of the image that runs these tests. Drawing by deck-engine is played by a stand-in.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from CortexOS.crew import (
    film,
    film_check,
    film_clips,
    film_draw,
    film_say,
    film_voice,
    film_words,
    mail,
    outputs,
    signin,
    trail,
    video,
)
from CortexOS.crew.events import EventBus
from CortexOS.crew.film_routes import build_film_router
from CortexOS.crew.outputs_figures import OutputError
from CortexOS.crew.outputs_routes import build_outputs_router
from CortexOS.crew.store import CrewStore
from tests import crew_film_dev as dev

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not on this computer")
VOICE = os.environ.get("CREW_VOICE_DIR", "")
needs_voice = pytest.mark.skipif(not VOICE or bool(film_voice.missing(Path(VOICE))), reason="no voice is installed here")
CHINESE = "\u5468\u516d\u5f00\u95e8\uff0c\u6b22\u8fce\u5149\u4e34\u3002"


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setattr(outputs, "_CURRENT", None)
    monkeypatch.setattr(mail, "_root", None)
    monkeypatch.setattr(trail, "_heard", [])
    monkeypatch.setenv("CREW_VOICE_DIR", str(tmp_path / "no-voice"))
    monkeypatch.setenv("CREW_VIDEO_WORKERS", "1")
    monkeypatch.setenv("CREW_TESSERACT", "0")
    for name in ("CREW_DECK_URL", "CREW_AUDIENCE"):
        monkeypatch.setenv(name, "")
    made = dev.company(tmp_path / "data")
    made.root = tmp_path
    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path / "data"), bus=EventBus(), store=CrewStore(tmp_path / "crew.db"))
    app.include_router(build_outputs_router(crew))
    app.include_router(build_film_router(crew))
    made.films = film.current()
    with TestClient(app) as made.http:
        yield made


def write(world: Any, film_id: str, lines: list[str], viewer: str = "", **more: Any) -> dict[str, Any]:
    seen = world.films.view(film_id, viewer)
    for scene, line in zip(seen["scene"], lines, strict=False):
        scene["line"] = line
        if scene["kind"] in {"title", "end"} and not scene["large"]:
            scene["large"] = line
    world.films.change(film_id, seen["version"], {"scenes": seen["scene"], **more}, viewer)
    return world.films.view(film_id, viewer)


def small(world: Any, viewer: str = "", **more: Any) -> str:
    """A film that is quick to make: one card and the last one."""
    film_id = world.films.new({"story": "object", "shape": "1:1", "title": "Open day", **more}, "person", viewer, private=bool(viewer))
    seen = world.films.view(film_id, viewer)
    keep = [seen["scene"][0], seen["scene"][-1]]
    keep[0] |= {"large": "Open day", "line": "Come and see us."}
    world.films.change(film_id, seen["version"], {"scenes": keep}, viewer)
    return film_id


# -- the words ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    ["Sales were 26% higher.", "We sold for RM 465,521.", "We sold twenty six percent more.", "Three shops are open.", "Sales doubled in a year.", "Half of our customers came back.", "Up 25.01 percent.", "We have served ten thousand people."],
)
def test_a_figure_that_is_not_on_the_slides_stops_the_text(world: Any, line: str) -> None:
    film_id = world.films.new({"deck": world.sales["id"]}, "person", "")
    seen = write(world, film_id, ["What changed?", line])
    assert seen["scene"][1]["wrong"], line
    assert not seen["can_make"]
    with pytest.raises(OutputError) as no:
        world.films.make(film_id, "", "person")
    assert "Scene 2" in " ".join(no.value.reasons)
    assert world.films.view(film_id, "")["state"] == film.DRAFT


@pytest.mark.parametrize("line", ["Sales were 25% higher.", "RM 465,520 in November 2026.", "One more reason to come in.", "We sold twenty five percent more.", "Free delivery until 15 January."])
def test_a_figure_from_the_slides_may_be_said(world: Any, line: str) -> None:
    assert film_words.wrong(line, world.service.spec(world.sales["id"])) == []


def test_a_number_from_the_slides_is_not_a_share_when_the_slides_do_not_say_so(world: Any) -> None:
    said = film_words.wrong("Sales grew 12% this year.", world.service.spec(world.sales["id"]))
    assert said and "not as a percentage" in said[0]


@pytest.mark.parametrize("day", ["26 December 2026", "December 26, 2026", "Dec. 26, 2026", "the 26th of December", "2026-12-26", "26/12/2026"])
def test_the_day_of_a_date_is_no_count_of_anything(day: str) -> None:
    """On the 26th every deck says 26 somewhere, and "twenty six percent more" went through. The test of it failed on that day only."""
    deck = {"slides": [{"title": f"Sales until {day}", "text": "14 shops in 2026, up 9%"}], "meta": {}}
    for line in ("We have 26 shops.", "Twenty six shops are open.", "Twenty six percent more.", "26% more.", "This is our 26th shop."):
        assert "26 is not on your slides" in film_words.wrong(line, deck)[0], line
    for line in ("Fourteen shops in 2026.", "Nine percent more.", "Come by until 26 December.", "Only until the 26th.", "On the 26th of December we close."):
        assert film_words.wrong(line, deck) == [], line
    deck["slides"].append({"title": "26 shops"})  # and when it stands there as a count too, it is one
    assert film_words.wrong("We have 26 shops.", deck) == []


def test_the_month_of_a_chinese_date_is_no_count_either() -> None:
    deck = {"slides": [{"title": "\u622a\u81f3 12\u670826\u65e5", "text": "14 shops"}], "meta": {}}
    assert "12 is not on your slides" in film_words.wrong("We have 12 shops.", deck)[0] and film_words.wrong("Fourteen shops.", deck) == []


def test_a_share_in_words_is_a_share() -> None:
    deck = {"slides": [{"title": "26 shops", "text": "Up 9%, and one shop is new"}], "meta": {}}
    assert film_words.wrong("Twenty six shops.", deck) == [] and film_words.wrong("Nine per cent more.", deck) == []
    assert "26 is on your slides, but not as a percentage" in film_words.wrong("Twenty six percent more.", deck)[0]
    assert "1 is not on your slides" in film_words.wrong("One percent more.", deck)[0] and film_words.wrong("One more shop.", deck) == []


def test_a_film_without_slides_asks_where_a_figure_is_from(world: Any) -> None:
    film_id = small(world)
    seen = write(world, film_id, ["We open at 9 every day."])
    assert "Where is 9 from?" in seen["scene"][0]["wrong"][0]
    world.films.change(film_id, seen["version"], {"sources": {"9": "the sign on our door"}}, "")
    seen = world.films.view(film_id, "")
    assert seen["can_make"] and seen["sources"] == {"9": "the sign on our door"}


def test_the_first_text_of_every_story_is_true(world: Any) -> None:
    """Whatever the code writes from the slides passes the same rule as a person's own words."""
    for deck in (world.sales, world.review):
        spec = world.service.spec(deck["id"])
        for story in film_words.STORIES:
            for scene in film_words.draft(story, spec, film_words.suggested(spec), [], "Harbour Lane"):
                assert film_words.wrong(scene["line"], spec) == [], (story, scene["line"])
                assert scene["line"] or scene["hint"]


def test_slides_with_customers_or_debts_are_not_chosen_by_themselves(world: Any) -> None:
    spec = world.service.spec(world.review["id"])
    marked = {u["n"]: u["inside"] for u in film_words.usable(spec)}
    assert any(marked.values())
    assert not any(marked[n] for n in film_words.suggested(spec))


def test_under_sixty_words_in_half_a_minute(world: Any) -> None:
    film_id = world.films.new({"deck": world.sales["id"], "story": "number"}, "person", "")
    seen = write(world, film_id, ["Sales were 25% higher than in November 2025."] * 5)
    assert seen["words"] <= 2 * seen["length"] + 0.01
    long = write(world, film_id, [" ".join(["word"] * 25) + "."])
    assert "at most 24" in long["scene"][0]["wrong"][0]


def test_a_secret_never_gets_into_a_film(world: Any) -> None:
    key = "sk-" + "live-" + "Zx81Qm44Tr09Lp27Vb63"
    seen = write(world, small(world), [f"Our key is {key}."])
    assert key not in json.dumps(seen) and key not in (world.films.root / "films.db").read_bytes().decode("latin-1")
    seen = write(world, small(world), ["Look at http://192.168.0.7/prices today."])
    assert "may not be on a screen" in seen["scene"][0]["wrong"][-1] and not seen["can_make"]


# -- numbers and names as sounds ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "before", "said"),
    [("RM 465,520", "", "four hundred sixty five thousand five hundred twenty ringgit"), ("2026", "in", "twenty twenty six"), ("2026", "sold", "two thousand twenty six"), ("34.2%", "", "thirty four point two percent"), ("S$12.50", "", "twelve Singapore dollars and fifty cents"),
     ("3rd", "", "third"), ("20th", "", "twentieth"), ("9:30am", "", "nine thirty a m"), ("RM 5.6 million", "", "five point six million ringgit"), ("-8%", "", "minus eight percent"), ("2005", "since", "two thousand five"), ("1907", "in", "nineteen oh seven")],
)  # fmt: skip
def test_figures_are_read_as_people_say_them(token: str, before: str, said: str) -> None:
    assert film_say._spoken(token, before, False) == said


def test_an_unknown_name_is_named_and_a_person_can_say_how() -> None:
    lists = film_say.Words([{"to": "tu", "come": "k^m", "tem": "tem", "boo": "bu"}], False)
    made = film_say.sayable("Come to Tembuu.", lists)
    assert made["guessed"] == ["Tembuu"]
    assert film_say.sayable("Come to Tembuu.", lists, {"Tembuu": "tem boo"})["guessed"] == []
    for one in made["words"]:
        assert made["sounds"][one["from"] : one["to"]]


# -- no voice ----------------------------------------------------------------------------------------------


def test_without_a_voice_it_says_so_in_one_sentence_and_offers_nothing(world: Any) -> None:
    seen = world.films.view(small(world), "")
    assert seen["voices"]["ready"] is False and seen["voices"]["voices"] == []
    assert seen["speaks"]["on"] is False and "No voice is installed" in seen["speaks"]["why"] and "no voice" in seen["speaks"]["why"]
    assert world.http.get("/crew/film/voices/af_heart/sample").status_code == 503
    with pytest.raises(film_voice.VoiceError):
        film_voice.speak([{"sounds": "a", "words": []}], "af_heart", world.root)


@needs_ffmpeg
def test_without_a_voice_the_film_has_timed_words_and_no_sound(world: Any) -> None:
    film_id = small(world)
    world.films.make(film_id, "", "person", wait=True)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.DONE, seen["error"]
    facts = video.about(world.service.path(seen["file"]["id"]))
    assert facts["sound"] is False
    assert any("No voice is installed" in n for n in seen["notes"])
    assert next(x for x in seen["check"] if x["key"] == "sound")["said"].startswith("None.")
    assert next(x for x in seen["check"] if x["key"] == "words")["ok"] is True


def test_a_voice_file_that_was_changed_is_not_used(tmp_path: Path) -> None:
    for name in film_voice.FILES:
        (tmp_path / name).write_bytes(b"something else")
    assert "not the ones they should be" in film_voice.missing(tmp_path)


def test_an_install_keeps_nothing_with_another_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    monkeypatch.setattr(film_voice.urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(b"not the voice"))
    with pytest.raises(film_voice.VoiceError):
        film_voice.install(tmp_path, say=lambda _t: None)
    assert not list(tmp_path.glob("*.onnx*"))


def test_every_file_of_the_voice_has_its_hash() -> None:
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in [*film_voice.FILES.values(), *film_voice.DOWNLOADS.values()])
    assert all(u.startswith("https://") for u in film_voice.DOWNLOADS)


@pytest.mark.parametrize(("lang", "line"), [("zh", CHINESE), ("en", CHINESE), ("ms", "Kedai kami buka setiap hari.")])
def test_chinese_and_malay_have_words_and_no_borrowed_voice(world: Any, monkeypatch: pytest.MonkeyPatch, lang: str, line: str) -> None:
    monkeypatch.setattr(film_voice, "missing", lambda _w=None: "")  # as if the English voice were there
    monkeypatch.setattr(film_voice, "read", lambda *_a, **_k: {"sounds": "a", "words": [], "guessed": []})
    seen = write(world, small(world), [line], lang=lang)
    assert seen["speaks"]["on"] is False and "There is no voice for" in seen["speaks"]["why"]
    words, seconds = film_words.silent(line)
    assert seconds > 1 and words[-1]["until"] == pytest.approx(seconds, abs=0.01)
    assert all(a["until"] <= b["at"] + 0.001 for a, b in zip(words, words[1:], strict=False))


# -- the voice itself ------------------------------------------------------------------------------------------


@needs_voice
def test_the_voice_speaks_and_knows_when_each_word_is(tmp_path: Path) -> None:
    line = film_voice.read("Bread, milk, and cheese.", "af_heart", where=Path(VOICE))
    made = film_voice.speak([line], "af_heart", tmp_path, where=Path(VOICE))[0]
    with wave.open(str(tmp_path / made["file"])) as f:
        assert f.getframerate() == film_voice.RATE and f.getnframes() / film_voice.RATE == pytest.approx(made["seconds"], abs=0.01)
        sound = f.readframes(f.getnframes())
    assert max(abs(int.from_bytes(sound[i : i + 2], "little", signed=True)) for i in range(0, len(sound), 200)) > 2000
    assert [w["text"] for w in made["words"]] == ["Bread,", "milk,", "and", "cheese."]
    assert all(a["until"] <= b["at"] + 0.05 for a, b in zip(made["words"], made["words"][1:], strict=False))
    assert made["words"][-1]["until"] <= made["seconds"]
    before = (tmp_path / made["file"]).stat().st_mtime_ns
    film_voice.speak([line], "af_heart", tmp_path, where=Path(VOICE))
    assert (tmp_path / made["file"]).stat().st_mtime_ns == before, "a line is made once"


@needs_voice
@needs_ffmpeg
def test_a_whole_film_with_a_voice(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_VOICE_DIR", VOICE)
    film_id = world.films.new({"deck": world.sales["id"], "story": "number", "shape": "1:1", "slides": [1]}, "person", "")
    world.films.make(film_id, "", "person", wait=True)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.DONE, (seen["error"], seen["check"])
    assert {x["key"]: x["ok"] for x in seen["check"]}["voice"] is True
    loud = next(x for x in seen["check"] if x["key"] == "loud")
    assert -17 <= loud["value"] <= -13
    assert world.films.view(film_id, "")["file"]["kind"] == "mp4"


# -- somebody's own clips ----------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not on this computer")
    folder = tmp_path_factory.mktemp("clips")
    out = {"van": dev.clip(folder / "van.mp4", dev._van, 2.0, (640, 360), 1.0)}
    out["webm"] = folder / "van.webm"
    subprocess.run([video.ffmpeg(), "-y", "-loglevel", "error", "-i", str(out["van"]), "-an", "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", str(out["webm"])], check=True)  # noqa: S603
    out["png"] = folder / "shop.png"
    Image.new("RGB", (900, 700), "#8A6A45").save(out["png"])
    return out


def drop(world: Any, film_id: str, data: bytes, name: str = "clip.mp4") -> Any:
    return world.http.post(f"/crew/film/{film_id}/clip", params={"filename": name}, content=data)


@needs_ffmpeg
def test_a_clip_and_a_picture_come_in_and_the_given_file_stays_as_it_is(world: Any, clips: dict[str, Path]) -> None:
    film_id = small(world)
    for name, kind in (("van", "clip"), ("webm", "clip"), ("png", "picture")):
        data = clips[name].read_bytes()
        got = drop(world, film_id, data, clips[name].name)
        assert got.status_code == 200, got.text
        clip = next(c for c in got.json()["clips"] if c["id"] == got.json()["clip"])
        assert clip["kind"] == kind and clip["name"] == clips[name].name
        kept = world.films.folder(film_id) / f"clip-{clip['id']}.own"
        assert hashlib.sha256(kept.read_bytes()).digest() == hashlib.sha256(data).digest()
        assert world.http.get(clip["url"], params={"small": True}).headers["content-type"] == "image/jpeg"
    kinds = [s["kind"] for s in world.films.view(film_id, "")["scene"]]
    assert kinds == ["title", "clip", "clip", "picture", "end"]


SECRET = "the salary list of everybody"


@pytest.mark.parametrize("name", ["../../outside.mp4", "/etc/passwd", "..\\..\\outside.mp4", "a\x00b.mp4", "concat:/etc/passwd|x", "file:///etc/passwd", "%2e%2e%2fx.mp4", "clip.mp4/../../x", "-i.mp4", "x" * 900])
@needs_ffmpeg
def test_the_name_of_a_clip_is_only_words(world: Any, clips: dict[str, Path], name: str) -> None:
    film_id = small(world)
    before = {p for p in world.root.rglob("*") if world.films.folder(film_id) not in p.parents}
    came = world.films.arriving(film_id, "")
    came.write(clips["png"].read_bytes())
    clip = world.films.add_clip(film_id, came, name, "")
    after = {p for p in world.root.rglob("*") if world.films.folder(film_id) not in p.parents and p.name not in {"films.db-journal"}}
    assert after == before, "nothing was written anywhere else"
    assert len(clip["name"]) <= 80
    assert all(re.fullmatch(r"clip-[0-9a-f]{32}(\.own|\.jpg|-small\.jpg)", p.name) for p in world.films.folder(film_id).iterdir())


def lists_of(path: Path) -> dict[str, bytes]:
    """Files that name another file, in each way that ffmpeg knows. "beside" and "above" are ones that a plain ffmpeg 6 follows."""

    def dash(name: str) -> bytes:
        return (
            '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT2S" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011"><Period>'
            f'<AdaptationSet mimeType="video/mp4"><Representation id="1" bandwidth="1000" mimeType="video/mp4"><BaseURL>{name}</BaseURL></Representation></AdaptationSet></Period></MPD>'
        ).encode()

    return {
        "hls": f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nfile://{path}\n#EXT-X-ENDLIST\n".encode(),
        "concat, a file beside it": f"ffconcat version 1.0\nfile {path.name}\n".encode(),
        "concat, anywhere": f"ffconcat version 1.0\nfile '{path}'\n".encode(),
        "dash, a file beside it": dash(path.name),
        "dash, a file above it": dash("../" + path.name),
        "dash, anywhere": dash(f"file://{path}"),
        "sdp": b"v=0\no=- 0 0 IN IP4 127.0.0.1\ns=x\nc=IN IP4 127.0.0.1\nt=0 0\nm=video 5004 RTP/AVP 96\n",
        "svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400"><image href="file://{path}"/></svg>'.encode(),
        "a list after a film's first bytes": b"\x00\x00\x00\x18ftypmp42" + f"\nffconcat version 1.0\nfile {path.name}\n".encode(),
        "avi": b"RIFF\x00\x00\x00\x00AVI LIST",
        "text": SECRET.encode() * 20,
    }


@needs_ffmpeg
@pytest.mark.parametrize("kind", sorted(lists_of(Path("/x"))))
def test_a_file_that_names_another_file_brings_nothing_in(world: Any, clips: dict[str, Path], kind: str) -> None:
    """The file it points to is a real film, beside it and above it, so a reader that followed it would find one."""
    film_id = small(world)
    folder = world.films.folder(film_id)
    for other in (folder / "other.mp4", folder.parent / "other.mp4"):
        other.write_bytes(clips["van"].read_bytes())
    got = drop(world, film_id, lists_of(folder / "other.mp4")[kind], "trip.mp4")
    assert got.status_code in {409, 413, 422, 400}, got.text
    assert world.films.view(film_id, "")["clips"] == []
    assert [p.name for p in folder.iterdir()] == ["other.mp4"]


def pointing(data: bytes, other: Path) -> bytes:
    """A QuickTime file that says "my pictures are over there": a Macintosh alias in its ``dref``, and nothing of its own left."""
    here = data.index(b"dref") - 4
    size = int.from_bytes(data[here : here + 4], "big")
    path = str(other).encode()
    path += b"\0" * (len(path) % 2)
    alias = bytes(10) + b"\0" + bytes(27) + bytes(12) + b"\0" + bytes(63) + bytes(16) + bytes(4) + bytes(16) + (2).to_bytes(2, "big") + len(path).to_bytes(2, "big") + path + b"\xff\xff\0\0"
    entry = (12 + len(alias)).to_bytes(4, "big") + b"alis" + bytes(4) + alias
    out = bytearray(data[: here + 12] + (1).to_bytes(4, "big") + entry + data[here + size :])
    grown = 16 + len(entry) - size
    for name in (b"dref", b"dinf", b"minf", b"mdia", b"trak", b"moov"):  # every box around it grows with it
        at = out.rindex(name, 0, here + 8) - 4
        out[at : at + 4] = (int.from_bytes(out[at : at + 4], "big") + grown).to_bytes(4, "big")
    start = out.index(b"mdat")
    long = int.from_bytes(out[start - 4 : start], "big")
    out[start + 4 : start - 4 + long] = bytes(long - 8)
    return bytes(out)


@needs_ffmpeg
def test_a_mov_that_keeps_its_pictures_in_another_file_brings_nothing_in(world: Any, clips: dict[str, Path], tmp_path: Path) -> None:
    subprocess.run([video.ffmpeg(), "-loglevel", "error", "-i", str(clips["van"]), "-an", "-c", "copy", "-y", str(tmp_path / "plain.mov")], check=True)  # noqa: S603
    whole = (tmp_path / "plain.mov").read_bytes()
    other = (world.root / "other.mov").resolve()
    other.write_bytes(whole)
    film_id = small(world)
    got = drop(world, film_id, pointing(whole, other), "pointing.mov")
    assert got.status_code != 200, "pictures of another file came in"
    assert world.films.view(film_id, "")["clips"] == []


@needs_ffmpeg
def test_a_link_in_the_place_of_a_clip_is_not_followed(world: Any, clips: dict[str, Path]) -> None:
    film_id = small(world)
    clip = drop(world, film_id, clips["png"].read_bytes(), "a.png").json()
    secret = world.root / "salaries.txt"
    secret.write_text(SECRET)
    place = world.films.folder(film_id) / f"clip-{clip['clip']}.jpg"
    place.unlink()
    place.symlink_to(secret)
    got = world.http.get(f"/crew/film/{film_id}/clips/{clip['clip']}")
    assert got.status_code == 404 and SECRET not in got.text
    with pytest.raises(OutputError):
        film_clips.inside(world.films.folder(film_id), "../films.db")


@needs_ffmpeg
def test_sound_that_names_another_file_is_no_sound(world: Any, clips: dict[str, Path]) -> None:
    (world.service.root / "other.mp4").write_bytes(clips["van"].read_bytes())  # it has sound, and lies where a given sound is looked at
    for kind, text in lists_of(world.service.root / "other.mp4").items():
        with pytest.raises(OutputError):
            world.service.keep_sound("song.mp3", text)
            pytest.fail(kind)


@needs_ffmpeg
def test_ffmpeg_is_never_left_to_guess_what_a_dropped_file_is(world: Any, clips: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    """Every command that reads something from outside names the reader and allows only files."""
    ran: list[list[str]] = []
    real_run, real_open = video.run, subprocess.Popen
    monkeypatch.setattr(video, "run", lambda command, *a, **k: (ran.append(list(command)), real_run(command, *a, **k))[1])
    drop(world, small(world), clips["van"].read_bytes())
    assert real_open is subprocess.Popen
    first = next(c for c in ran if any(".own" in x for x in c))
    before = first[: first.index("-i")]
    assert before[before.index("-protocol_whitelist") + 1] == "file"
    assert before[before.index("-f") + 1] == "mov"
    assert before[before.index("-enable_drefs") + 1] == "0"


# -- making, stopping, and what "done" means ---------------------------------------------------------------------------------


def running() -> list[str]:
    out = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            line = p.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "work-" in line and ("ffmpeg" in line or "crew.video" in line or "film_voice" in line):
            out.append(line)
    return out


@needs_ffmpeg
@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_stop_ends_ffmpeg_at_once(world: Any) -> None:
    film_id = small(world)
    write(world, film_id, ["Come and see us, because there is a lot to look at here.", "And bring somebody with you, there is room for all."])
    here = str(world.films.folder(film_id))
    assert world.http.post(f"/crew/film/{film_id}/make").status_code == 200
    end = time.monotonic() + 30
    while not any(here in c for c in running()) and time.monotonic() < end:
        time.sleep(0.02)
    assert any(here in c for c in running())
    began = time.monotonic()
    assert world.http.post(f"/crew/film/{film_id}/stop").status_code == 200
    while any(here in c for c in running()) and time.monotonic() - began < 10:
        time.sleep(0.02)
    took = time.monotonic() - began
    assert took < 2.0, f"{took:.1f} s"
    while film_id in film._working and time.monotonic() - began < 10:
        time.sleep(0.02)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.STOPPED and seen["file"] is None
    assert not list(world.films.folder(film_id).glob("work-*"))
    assert world.http.post(f"/crew/film/{film_id}/stop").status_code == 409


def asleep() -> bool:
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if p.read_bytes().startswith(b"sleep\0" + b"47.25"):
                return True
        except OSError:
            continue
    return False


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_a_stop_kills_what_a_program_has_started_too() -> None:
    flag = threading.Event()
    threading.Timer(0.3, flag.set).start()
    began = time.monotonic()
    with pytest.raises(video.Stopped):
        video.run(["sh", "-c", "sleep 47.25 & sleep 47.25"], 60, stop=flag.is_set)
    while asleep() and time.monotonic() - began < 5:
        time.sleep(0.02)
    assert time.monotonic() - began < 2


@needs_ffmpeg
def test_done_is_said_by_the_check_and_by_nothing_else(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    film_id = small(world)
    before = len(world.service.files())
    monkeypatch.setattr(film_check, "look", lambda *_a, **_k: [{"key": "words", "title": "Words", "ok": False, "said": "At 0:01.0 a word is cut off.", "at": 1.0}])
    world.films.make(film_id, "", "person", wait=True)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.HELD and seen["file"] is None
    assert len(world.service.files()) == before, "it is in no list of files"
    assert world.http.get(f"/crew/film/{film_id}/film").status_code == 200, "its page can show it"
    assert world.http.post(f"/crew/film/{film_id}/draft", json={}).status_code == 409
    assert world.http.post(f"/crew/film/{film_id}/accept", json={"key": "words"}).status_code == 409
    assert trail.current().find(kind="film")[0]["state"] == trail.FAILED


@needs_ffmpeg
def test_a_film_with_a_key_in_it_is_not_even_shown(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    film_id = small(world)
    monkeypatch.setattr(film_check, "look", lambda *_a, **_k: [{"key": "private", "title": "", "ok": False, "said": "", "at": 1.0}])
    world.films.make(film_id, "", "person", wait=True)
    assert world.http.get(f"/crew/film/{film_id}/film").status_code == 409


@needs_ffmpeg
def test_a_clip_that_begins_black_is_mended_once_and_said(world: Any, tmp_path: Path) -> None:
    source = dev.clip(tmp_path / "van.mp4", dev._van, 4.0, (640, 640))
    dark = tmp_path / "dark.mp4"
    subprocess.run([video.ffmpeg(), "-y", "-loglevel", "error", "-i", str(source), "-vf", "drawbox=c=black:t=fill:enable='lt(t,0.6)'", str(dark)], check=True)  # noqa: S603
    film_id = small(world)
    dev.add(world.films, film_id, dark)
    seen = world.films.view(film_id, "")
    clip = next(s for s in seen["scene"] if s["kind"] == "clip")
    world.films.change(film_id, seen["version"], {"scenes": [clip, seen["scene"][-1]]}, "")
    write(world, film_id, ["Look who is coming."])
    world.films.make(film_id, "", "person", wait=True)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.DONE, seen["check"]
    assert any("black" in m for m in seen["mended"])


@needs_ffmpeg
def test_a_person_may_say_that_a_still_picture_is_meant(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    film_id = small(world)
    real = film_check.look
    monkeypatch.setattr(film_check, "look", lambda *a, **k: [{**x, "ok": False, "at": 0.5} if x["key"] == "frozen" else x for x in real(*a, **k)])
    world.films.make(film_id, "", "person", wait=True)
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.HELD and seen["mended"], "it was mended once first"
    got = world.http.post(f"/crew/film/{film_id}/accept", json={"key": "frozen"}).json()
    assert got["state"] == film.DONE and got["file"]["kind"] == "mp4" and got["accepted"] == ["frozen"]


def test_a_film_whose_program_is_gone_is_not_known(world: Any) -> None:
    film_id = small(world)
    world.films._set(film_id, state=film.MAKING, owner="another program", run={"stage": "film", "beat": time.time() - 60})
    seen = world.films.view(film_id, "")
    assert seen["state"] == film.UNKNOWN and "not known" in seen["error"]


def test_the_second_of_two_edits_changes_nothing(world: Any) -> None:
    film_id = small(world)
    version = world.films.view(film_id, "")["version"]
    assert world.http.patch(f"/crew/film/{film_id}", json={"version": version, "title": "Mine"}).status_code == 200
    late = world.http.patch(f"/crew/film/{film_id}", json={"version": version, "title": "Yours"})
    assert late.status_code == 409 and world.films.view(film_id, "")["title"] == "Mine"


# -- private stays private ----------------------------------------------------------------------------------------------------------


@needs_ffmpeg
def test_a_private_film_is_seen_heard_and_named_only_for_its_owner(world: Any, monkeypatch: pytest.MonkeyPatch, clips: dict[str, Path]) -> None:
    told: list[Any] = []
    world.service.audit = lambda *a: told.append(a)
    mine = small(world, "mei", title="Raise for Farid")
    dev.add(world.films, mine, clips["png"], "mei")
    write(world, mine, ["A word about Farid.", "A picture.", "The end."], "mei")
    world.films.make(mine, "mei", "Mei", wait=True)
    seen = world.films.view(mine, "mei")
    assert seen["state"] == film.DONE and seen["private"] and seen["file"]["private"]
    clip = seen["clips"][0]["id"]
    who = SimpleNamespace(id="farid", name="Farid", role="owner")
    monkeypatch.setattr("CortexOS.crew.netie_routes.person", lambda: who)
    listed = world.http.get("/crew/film").json()
    assert listed["total"] == 0 and mine not in json.dumps(listed)
    for method, path, body in (
        ("GET", "", None), ("PATCH", "", {"title": "x"}), ("DELETE", "", None), ("GET", "/still", None), ("GET", "/film", None), ("GET", "/hear/0", None), ("POST", "/make", None), ("POST", "/stop", None),
        ("POST", "/draft", {"seen_by_all": True}), ("POST", "/accept", {"key": "black"}), ("GET", f"/clips/{clip}", None), ("DELETE", f"/clips/{clip}", None), ("POST", "/clip", {"a": 1}),
    ):  # fmt: skip
        got = world.http.request(method, f"/crew/film/{mine}{path}", json=body)
        assert got.status_code == 404, (method, path, got.status_code)
        assert "Farid" not in got.text
    assert world.http.get(f"/crew/outputs/files/{seen['file']['id']}").status_code == 404
    assert "Raise" not in json.dumps(world.http.get("/crew/outputs/files").json())
    assert trail.current().find(limit=200) == [t for t in trail.current().find(limit=200) if "Raise" not in t["title"] and t["kind"] != "film"]
    assert "Raise" not in json.dumps(told) and mine not in json.dumps(told) and "Mei" not in json.dumps(told)
    who.id = "mei"
    assert world.http.get(f"/crew/film/{mine}").status_code == 200


def test_a_film_of_private_slides_is_private(world: Any) -> None:
    with outputs.private("mei"):
        deck = dev.keep_deck(world.service, world.service.spec(world.sales["id"]))
    with pytest.raises(OutputError):
        world.films.new({"deck": deck["id"]}, "Farid", "farid")
    made = world.films.new({"deck": deck["id"]}, "Mei", "mei")  # she did not ask for a private film
    assert world.films.view(made, "mei")["private"]
    with pytest.raises(OutputError):
        world.films.view(made, "farid")


def test_private_sound_does_not_get_into_a_film_of_the_company(world: Any) -> None:
    with outputs.private("mei"):
        tune = world.service._keep("wav", "My song", b"RIFF", "Mei")
    made = small(world)
    with pytest.raises(OutputError, match="only yours"):
        world.films.change(made, None, {"sound": tune["id"]}, "mei")
    with pytest.raises(OutputError):
        world.films.change(made, None, {"sound": tune["id"]}, "farid")


def test_a_helper_in_a_private_thread_makes_a_private_film(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(film.Films, "make", lambda *_a, **_k: None)
    with outputs.private("mei"):
        said = film.run_tool("make_film", {"file_id": world.sales["id"], "story": "before_after"}, "helper:Ads")
    assert said.startswith("Started, not finished"), said
    film_id = re.search(r"[0-9a-f]{32}", said)[0]  # type: ignore[index]
    assert world.films.view(film_id, "mei")["private"]
    assert film.run_tool("film_state", {"film_id": film_id}, "helper:Other").startswith("DENIED")


def test_a_helper_cannot_bring_a_figure_in(world: Any) -> None:
    said = film.run_tool("make_film", {"file_id": world.sales["id"], "story": "before_after", "lines": ["Sales tripled to RM 900,000."]}, "helper:Ads")
    assert said.startswith("NOT MADE") and "900,000" in said


def test_a_private_film_goes_in_a_mail_draft_only_after_a_yes(world: Any) -> None:
    mine = small(world, "mei")
    file = world.service._keep("mp4", "x", b"film", "Mei")
    world.films._set(mine, state=film.DONE)
    world.films._run(mine, file_id=file["id"])
    with pytest.raises(OutputError, match="only yours"):
        world.films.in_draft(mine, "mei", "Mei")


def test_somebody_elses_thread_is_no_place_for_a_film(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(signin, "enabled", lambda: True)
    monkeypatch.setattr("CortexOS.crew.netie_routes.may_know", lambda _s, room: room != "theirs")
    monkeypatch.setattr("CortexOS.crew.netie_routes.person", lambda: SimpleNamespace(id="mei", name="Mei", role="member"))
    monkeypatch.setattr("CortexOS.crew.bots.BotStore.room_of", lambda _s, room: {"mine": "mei"}.get(room, ""))
    assert world.http.post("/crew/film", json={"story": "object", "room": "theirs"}).status_code == 404
    assert world.http.post("/crew/film", json={"story": "object", "room": "mine"}).json()["private"] is True
    assert world.http.post("/crew/film", json={"story": "object"}).json()["private"] is False


# -- one for each weekday ------------------------------------------------------------------------------------------------------------------


@needs_ffmpeg
def test_the_day_has_one_draft_and_nobody_posts_it(world: Any) -> None:
    tuesday = datetime(2026, 12, 22, 8, 0)
    assert world.films.due(tuesday) == ""
    days = world.films.set_series([{"day": 1, "theme": "What sells", "story": "number", "shape": "1:1", "kind": "picture", "on": True}], "person")
    assert days[1]["on"] and not days[0]["on"]
    assert world.films.due(datetime(2026, 12, 22, 6, 0)) == "", "not in the night"
    made = world.films.due(tuesday)
    assert made and world.films.due(tuesday) == "", "once a day"
    seen = world.films.view(made, "")
    assert seen["title"] == "Tuesday: What sells" and seen["day"] == "2026-12-22" and seen["kind"] == "picture"
    assert world.http.get(f"/crew/film/{made}/still").content[:2] == b"\xff\xd8"
    assert not any(world.films.view(made, "")["slides"][s["slide"]]["inside"] for s in seen["scene"] if s["kind"] == "slide")


def test_no_route_has_a_word_the_operators_pages_use() -> None:
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=Path("/tmp")), store=None)
    paths = [r.path for r in build_film_router(crew).routes]  # type: ignore[attr-defined]
    assert paths and not any("plan" in p or "workflows" in p for p in paths)
    assert not any("send" in p or "post" in p for p in paths)


def test_many_films_are_listed_in_pages(world: Any) -> None:
    body = json.dumps({"story": "object", "shape": "1:1", "deck": "", "clips": [], "say": {}, "sources": {}, "sound": "", "speed": 1.0, "lang": "en", "voice": "", "scenes": []})
    with world.films.db() as db:
        db.executemany("INSERT INTO films (id, title, who, state, body, made_at, changed_at) VALUES (?,?,?,?,?,?,?)", [(f"{n:032x}", f"Film {n}", "Mei", "draft", body, f"2026-01-01T00:00:{n:05d}", f"2026-01-01T00:00:{n:05d}") for n in range(5000)])
    began = time.monotonic()
    got = world.http.get("/crew/film", params={"limit": 60, "offset": 60}).json()
    assert got["total"] == 5000 and len(got["items"]) == 60 and got["items"][0]["title"] == "Film 4939"
    assert time.monotonic() - began < 3


@needs_ffmpeg
def test_words_stand_inside_the_picture_in_every_shape_and_language() -> None:
    long = "Kemudahan pengangkutan barang-barang keperluan pembinaan dihantar terus ke pintu rumah anda setiap hari Sabtu dan Ahad."
    for shape, (size, _, _) in video.SHAPES.items():
        for text in (long, "Free delivery until 15 January.", CHINESE * 3, "Internationalisierungsunterstuetzungsprogrammbeauftragte"):
            words, seconds = film_words.silent(text)
            for group in film_draw.spread(words, shape, seconds + 1):
                assert len({w["y"] for w in group["words"]}) <= 2
                for w in group["words"]:
                    assert w["x"] >= 24 and w["x"] + w["w"] <= size[0] - 24 and w["y"] + group["size"] <= size[1] - 24, (shape, w)
                assert group["until"] - group["at"] >= 0.5


# -- in the whole app, with people signed in ------------------------------------------------------------------------------------------------


def test_with_sign_in_a_private_film_is_nobody_elses_and_a_draft_is_asked_about(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real app with every layer in front, and the lines the joiner adds."""
    from tests.crew_whole import Whole

    monkeypatch.setattr(signin, "PARTS", (*signin.PARTS, "/crew/film"))
    monkeypatch.setenv("CREW_VOICE_DIR", str(tmp_path / "no-voice"))
    app = Whole(tmp_path, monkeypatch, signed=True)
    app.app.include_router(build_film_router(app.crew))
    app.app.router.routes.insert(0, app.app.router.routes.pop())
    olga = app.owner()
    mei, vic = app.join(olga, "Mei Lin"), app.join(olga, "Vic Tan", "viewer")
    who = vic.get("/crew/signin/me").json()["person"]["id"]
    assert olga.patch(f"/crew/signin/people/{who}", json={"money": True}).status_code == 200  # a viewer starts without it
    try:
        made = mei.post("/crew/film", json={"story": "object", "title": "Raise for Farid", "private": True}).json()
        assert made["private"] and made["who"] == "Mei Lin"
        for other in (olga, vic):
            assert other.get("/crew/film").json()["total"] == 0
            assert other.get(f"/crew/film/{made['id']}").status_code == 404
        assert vic.post("/crew/film", json={"story": "object"}).status_code == 403, "a viewer reads"
        assert "Raise" not in olga.get("/crew/activity").text and "Raise" not in olga.get("/crew/trail").text
        films = film.current()
        me = mei.get("/crew/signin/me").json()
        viewer = (me.get("person") or me)["id"]
        with outputs.private(viewer):
            file = films.service._keep("mp4", "Raise for Farid", b"\0" * 2000, "Mei Lin")
        films._set(made["id"], state=film.DONE)
        films._run(made["id"], file_id=file["id"])
        no = mei.post(f"/crew/film/{made['id']}/draft", json={})
        assert no.status_code == 409 and "only yours" in no.text
        yes = mei.post(f"/crew/film/{made['id']}/draft", json={"seen_by_all": True})
        assert yes.status_code == 200, yes.text
        link = yes.json()["link"]
        assert re.fullmatch(r"#/mail/draft-\d+", link)
        draft = mei.get(f"/crew/mail/drafts/{link.rsplit('-', 1)[1]}").json()
        assert "Raise for Farid.mp4" in json.dumps(draft) and draft.get("state", "ready") != "sent"
    finally:
        app.close()


@needs_ffmpeg
def test_the_pattern_of_a_card_is_whole_before_its_words_come(tmp_path: Path) -> None:
    """The words fade in on the ground as it is. No box of one colour stands in their place first."""
    from PIL import ImageChops

    data, plain, scene = film_draw.card("1:1", "#0F766E", "Harbour Lane Hardware and everything else", small="Open today")
    (tmp_path / "page0.jpg").write_bytes(data)
    (tmp_path / "page1.jpg").write_bytes(plain)
    drawn = video.Scene({"size": (1080, 1080), "scenes": [{**scene, "page": 0, "ground": 1, "seconds": 4.0}]}, 0, tmp_path)
    ground = video._load(tmp_path / "page1.jpg", scene["crop"], drawn.big)
    off = ImageChops.difference(drawn._stage(0.0)[0], ground[0]).point(lambda v: 255 if v > 12 else 0)
    assert off.getbbox() is None
    assert ImageChops.difference(drawn._stage(3.0)[0], ground[0]).point(lambda v: 255 if v > 12 else 0).getbbox() is not None


# -- what the check of round six found


def _deck_film(world: Any) -> tuple[str, dict[str, Any]]:
    made = next(i for i in range(7) if world.films.set_series([{"day": i, "theme": "", "story": "number", "shape": "1:1", "kind": "film", "on": False}], "person"))
    deck = next(f for f in world.films.service.files(400) if f["kind"] == "pptx" and f["picture"])
    film_id = world.films.new({"story": "number", "shape": "1:1", "deck": deck["id"]}, "Mei", "")
    assert made == 0
    return film_id, world.films.view(film_id, "")


@pytest.mark.parametrize("where", ["large", "small", "title"])
def test_a_figure_on_the_picture_must_be_on_the_slides_too(world: Any, where: str) -> None:
    film_id, seen = _deck_film(world)
    scenes = seen["scene"]
    for words, bad in (("We saved RM 9,999,999", True), ("up 870% since May", True), ("77 shops now open", True), ("Come and see us", False)):
        scenes[0] = {**scenes[0], where: words}
        world.films.change(film_id, world.films.view(film_id, "")["version"], {"scenes": scenes}, "")
        now = world.films.view(film_id, "")
        said = " ".join(now["scene"][0]["wrong"])
        assert ("the picture may not show" in said) is bad, (where, words, said)
        assert not (bad and now["can_make"])


@needs_ffmpeg
def test_a_draft_that_was_thrown_away_does_not_come_back(world: Any) -> None:
    tuesday = datetime(2026, 12, 22, 8, 0)
    world.films.set_series([{"day": 1, "theme": "What sells", "story": "number", "shape": "1:1", "kind": "picture", "on": True}], "person")
    made = world.films.due(tuesday)
    world.films.forget(made, "", "Mei")
    assert world.films.due(tuesday) == "" and world.films.due(datetime(2026, 12, 29, 8, 0))


def test_half_an_emoji_is_left_out_and_stops_no_page(world: Any) -> None:
    body = json.dumps({"days": [{"day": 2, "theme": "Hello \ud83d there", "story": "number", "shape": "1:1", "kind": "film", "on": False}]})
    assert world.http.put("/crew/film/series", content=body, headers={"content-type": "application/json"}).status_code == 200
    assert world.http.get("/crew/film/series").json()["days"][2]["theme"] in {"Hello there", "Hello  there"}


def test_what_a_cut_off_film_left_is_cleared_when_it_is_made_again(world: Any) -> None:
    film_id, _ = _deck_film(world)
    left = world.films.folder(film_id) / "work-0badcafe"
    left.mkdir(parents=True)
    (left / "part.mp4").write_bytes(b"x")
    world.films.make(film_id, "", "Mei", wait=True)
    assert not left.exists() and not list(world.films.folder(film_id).glob("work-*"))


def test_a_film_says_when_it_is_only_for_the_companys_own_people(world: Any) -> None:
    """The first real film showed what is open in deals. Nobody wants a customer to see that."""
    ours = {"slides": [{"title": "RM 675,500 is open in 36 deals, most of all in 'Negotiating'", "kicker": "Pipeline"}, {"title": "Power tools sell the most", "kicker": "What people buy"}]}
    assert film_words.inside(ours["slides"][0]) and not film_words.inside(ours["slides"][1])
    for words, only_us in (("Open deals, total value", True), ("Kos sewa bulan ini", True), ("\u5e93\u5b58\u4e0d\u591a\u4e86", True), ("Free delivery until 15 January", False), ("Sales grew 25%", False), ("Come and see us", False)):
        assert film_words.for_us([{"kind": "title", "large": words, "line": ""}], None) == ([1] if only_us else []), words
    film_id, seen = _deck_film(world)
    scenes = [{"kind": "title", "large": "Open deals", "line": "Look at our deals."}, {"kind": "end", "large": "Thank you", "line": "Come and see us."}]
    world.films.change(film_id, seen["version"], {"scenes": scenes}, "")
    assert world.films.view(film_id, "")["for_us"] == [1]
    world.films._set(film_id, state="done", run={"file_id": world.review["id"]})
    with pytest.raises(OutputError, match="your own people"):
        world.films.in_draft(film_id, "", "Mei", seen_by_all=True)
    assert "not for customers" in film.run_tool("film_state", {"film_id": film_id}, "Netie")
