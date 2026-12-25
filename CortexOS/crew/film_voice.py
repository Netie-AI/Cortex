"""A voice made on this computer, for a film. English only.

The voice is Kokoro 82M: the weights and the voices are Apache-2.0. ``kokoro-onnx`` (MIT) publishes them as an
ONNX file, and that file is what is used here. Its Python package is not: it needs espeak-ng and phonemizer,
which are GPL-3.0. In their place stand onnxruntime (MIT), numpy (BSD) and ``film_say.py``.

    python -m CortexOS.crew.film_voice install [folder]    whoever runs the computer does this once
    python -m CortexOS.crew.film_voice state   [folder]

Nothing is downloaded while the app runs. Each file is compared with its SHA-256 below, at the download and
again before it is used. Without them the app says so and films have timed words and no sound.

Where each word is comes from the voice itself: before it makes the sound it decides how long every sound
lasts. The published file keeps that to itself, so ``_with_times`` asks for it as a second answer. No speech
recogniser is needed. The model runs in a process of its own, so a stop ends it at once and its memory goes.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import urllib.request
import wave
import zipfile
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from CortexOS.crew import film_say

RATE = 24000
#: Samples for one step of the lengths that the model gives.
STEP = 600
_KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_MISAKI = "https://files.pythonhosted.org/packages/82/ec/0ee4110ddb54278b8f21c40a140370ae8f687036c4edf578316602697c56/misaki-0.9.4-py3-none-any.whl"
#: The lengths run a little behind what is heard. Measured two ways on four voices: 45 ms against the first loud
#: moment after a pause, 77 ms against a separate forced aligner. This lies between them.
BEHIND_S = 0.06
MODEL, VOICES = "kokoro-v1.0.int8.onnx", "voices-v1.0.bin"
LISTS = ("us_gold.json", "us_silver.json", "gb_gold.json", "gb_silver.json")
#: What is fetched, and the SHA-256 it must have.
DOWNLOADS = {
    _KOKORO + MODEL: "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    _KOKORO + VOICES: "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    _MISAKI: "90e2eeb169786c014c429e5058d2ea6bcd02d651f2a24450ba6c9ffc0f8da15a",
}
#: What lies in the folder afterwards.
FILES = {
    MODEL: DOWNLOADS[_KOKORO + MODEL],
    VOICES: DOWNLOADS[_KOKORO + VOICES],
    "us_gold.json": "dc414872a49a28ae6c141463d502fd945f3b2fde040484fdc47d00cc4612686f",
    "us_silver.json": "de8f67be911bb6c659187b4a65fd966b6a30e56350e0f790d763210b053ac475",
    "gb_gold.json": "29e62f4b60261c88f7f3c2c7811ca3825978948090b72d2b27d565b729282f71",
    "gb_silver.json": "48131e2d92ccc41655f4543e87e0f938e71463eb5a54be7f0693bb712ebb6bce",
}
NOTICE = """Files for the voice of Netie's films.
kokoro-v1.0.int8.onnx, voices-v1.0.bin: Kokoro-82M by hexgrad, Apache License 2.0. ONNX files published by kokoro-onnx (MIT).
us_gold.json, us_silver.json, gb_gold.json, gb_silver.json: word lists of misaki 0.9.4 by hexgrad, Apache License 2.0. Unchanged.
The licence: https://www.apache.org/licenses/LICENSE-2.0
"""
#: The ones offered, with a plain line about each. The first is used when nobody chose.
OFFERED = {
    "af_heart": ("Heart", "a woman, American, warm"),
    "bf_emma": ("Emma", "a woman, British, calm"),
    "am_michael": ("Michael", "a man, American, steady"),
    "bm_george": ("George", "a man, British, deep"),
    "af_bella": ("Bella", "a woman, American, bright"),
    "am_fenrir": ("Fenrir", "a man, American, lively"),
}
SAMPLE = "Hello. This is how I read a short film about your company."
#: The letters the model knows, with their numbers. From the published configuration of Kokoro-82M.
_PHONES = {
    ";": 1, ":": 2, ",": 3, ".": 4, "!": 5, "?": 6, " ": 16, "A": 24, "I": 25, "O": 31, "Q": 33, "W": 39, "Y": 41, "\u1d4a": 42, "a": 43, "b": 44, "d": 46, "f": 48, "h": 50, "i": 51, "j": 52, "k": 53, "l": 54, "m": 55, "n": 56,
    "p": 58, "s": 61, "t": 62, "u": 63, "v": 64, "w": 65, "z": 68, "\u0251": 69, "\u0252": 71, "\u00e6": 72, "\u0254": 76, "\u00f0": 81, "\u02a4": 82, "\u0259": 83, "\u025b": 86, "\u025c": 87, "\u0261": 92, "\u026a": 102, "\u014b": 112, "\u03b8": 119, "\u0279": 123, "\u027e": 125, "\u0283": 131, "\u02a7": 133,
    "\u028a": 135, "\u028c": 138, "\u0292": 147, "\u0294": 148, "\u02c8": 156, "\u02cc": 157, "\u02d0": 158, "\u1d7b": 177,
}  # fmt: skip
#: The model reads at most this many sounds at once.
MOST_SOUNDS = 480
#: Seconds for one sound at normal speed, over many sentences. Only for the time shown before the voice is made.
A_SOUND_S = 0.066


class VoiceError(Exception):
    """In plain words, for the page."""


# -- the files ------------------------------------------------------------------------


def folder() -> Path:
    from CortexOS.crew.config import load_settings

    said = os.environ.get("CREW_VOICE_DIR", "").strip()
    return Path(said) if said else load_settings().data_dir / "voice"


@lru_cache(maxsize=32)
def _hash(path: str, _size: int, _changed: int) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def _right(path: Path, want: str) -> bool:
    if not path.is_file():
        return False
    about = path.stat()
    return _hash(str(path), about.st_size, about.st_mtime_ns) == want


def missing(where: Path | None = None) -> str:
    """Why there is no voice, in one sentence, or nothing when there is one."""
    here = where or folder()
    gone = [name for name in FILES if not (here / name).is_file()]
    if gone:
        return "No voice is installed on this computer."
    if wrong := [name for name, want in FILES.items() if not _right(here / name, want)]:
        return f"The voice files on this computer are not the ones they should be ({', '.join(wrong)}), so they are not used."
    if importlib.util.find_spec("onnxruntime") is None:
        return "The program that runs the voice (onnxruntime) is not installed on this computer."
    return ""


def state(where: Path | None = None) -> dict[str, Any]:
    why = missing(where)
    return {
        "ready": not why, "why": why, "how": "" if not why else "Whoever runs this computer can add one: python -m CortexOS.crew.film_voice install",
        "voices": [] if why else [{"id": k, "name": n, "about": a} for k, (n, a) in OFFERED.items()], "languages": [] if why else ["en"],
    }  # fmt: skip


def install(where: Path, say: Callable[[str], None] = print) -> None:
    """Fetch the files and keep them only when each is exactly the one that was looked at."""
    where.mkdir(parents=True, exist_ok=True)
    for url, want in DOWNLOADS.items():
        name = url.rsplit("/", 1)[-1]
        if name in FILES and _right(where / name, want):
            say(f"{name}: here already")
            continue
        say(f"{name}: downloading")
        with urllib.request.urlopen(url, timeout=120) as reply:  # noqa: S310 - the three fixed https addresses above
            data = reply.read(300_000_000)
        if hashlib.sha256(data).hexdigest() != want:
            raise VoiceError(f"{name} is not the file that was expected, so it was not kept.")
        if name in FILES:
            _put(where / name, data)
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            for one in LISTS:
                _put(where / one, pack.read(f"misaki/data/{one}"))
    (where / "NOTICE.txt").write_text(NOTICE, encoding="utf-8")
    if why := missing(where):
        raise VoiceError(why)
    say(f"The voice is ready in {where}")


def _put(path: Path, data: bytes) -> None:
    part = path.with_suffix(path.suffix + ".part")
    part.write_bytes(data)
    os.replace(part, path)


# -- what a line needs ----------------------------------------------------------------------


def british(voice: str) -> bool:
    return voice.startswith("b")


def read(text: str, voice: str, say: Mapping[str, str] | None = None, where: Path | None = None) -> dict[str, Any]:
    """The sounds of a line. It names the words whose sound is a guess."""
    if voice not in OFFERED:
        raise VoiceError("There is no voice with that name.")
    if why := missing(where):
        raise VoiceError(why)
    made = film_say.sayable(text, film_say.words(where or folder(), british(voice)), say)
    if len(made["sounds"]) > MOST_SOUNDS:
        raise VoiceError("This line is too long to read in one breath. Make two lines of it.")
    return made


def guess_seconds(sounds: str, speed: float = 1.0) -> float:
    return round(len(sounds) * A_SOUND_S / speed, 2)


# -- making it ---------------------------------------------------------------------------


def key(sounds: str, voice: str, speed: float) -> str:
    return hashlib.sha256(json.dumps([sounds, voice, round(speed, 3), FILES[MODEL], 3]).encode()).hexdigest()[:24]


def speak(lines: list[Mapping[str, Any]], voice: str, out: Path, *, speed: float = 1.0, where: Path | None = None, stop: Callable[[], bool] = lambda: False, said: Callable[[int], None] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """Each line (from ``read``) as a WAV in ``out``: ``{file, seconds, words: [{text, at, until}]}``.

    A line that was made before is not made again.
    """
    from CortexOS.crew import video

    here = (where or folder()).resolve()
    if why := missing(here):
        raise VoiceError(why)
    names = [key(line["sounds"], voice, speed) for line in lines]
    todo = {n: line["sounds"] for n, line in zip(names, lines, strict=True) if not (out / f"say-{n}.json").is_file()}
    if todo:
        job = out / "say-job.json"
        job.write_text(json.dumps({"folder": str(here), "voice": voice, "speed": speed, "lines": todo}), encoding="utf-8")
        env = video.quiet_env() | {"PYTHONPATH": os.pathsep.join([str(Path(__file__).resolve().parents[2]), *filter(None, [os.environ.get("PYTHONPATH", "")])])}
        try:
            video.run([sys.executable, "-m", "CortexOS.crew.film_voice", "speak", str(job.resolve())], 600, stop=stop, env=env, heard=said and (lambda line: said(int(line[2:])) if line.startswith("n ") else None))
        except RuntimeError as exc:
            raise VoiceError("The voice could not be made.") from exc
        finally:
            job.unlink(missing_ok=True)
    made = []
    for n, line in zip(names, lines, strict=True):
        got = json.loads((out / f"say-{n}.json").read_text(encoding="utf-8"))
        made.append({"file": f"say-{n}.wav", "seconds": got["seconds"], "words": _placed(line["words"], got["at"], got["seconds"])})
    return made


def _placed(words: list[Mapping[str, Any]], at: list[float], seconds: float) -> list[dict[str, Any]]:
    """When each word on the screen is said. ``at`` holds where each sound begins, and where the last one ends."""
    out: list[dict[str, Any]] = []
    for w in words:
        begin = min(at[w["from"]], seconds) if w["to"] > w["from"] else out[-1]["until"] if out else 0.0
        end = min(at[w["to"]], seconds) if w["to"] > w["from"] else begin
        out.append({"text": w["text"], "at": round(max(0.0, begin), 3), "until": round(max(begin, end), 3)})
    return out


# -- in its own process ------------------------------------------------------------------------


def _with_times(model: bytes) -> bytes:
    """The model with its own lengths as a second output.

    An ONNX file is a protobuf message. A field of a message that comes twice is read as one, so naming one more
    output at the end of the file is enough, and nothing in the file itself is changed.
    """

    def field(number: int, body: bytes) -> bytes:
        size, head = len(body), bytes([number << 3 | 2])
        while size > 127:
            head, size = head + bytes([size & 127 | 128]), size >> 7
        return head + bytes([size]) + body

    return model + field(7, field(12, field(1, b"/encoder/Clip_output_0")))


def _speak(job: Path) -> None:
    import numpy as np
    import onnxruntime as ort

    told = json.loads(job.read_text(encoding="utf-8"))
    if hasattr(os, "nice"):
        os.nice(5)
    here, out = Path(told["folder"]), job.parent
    how = ort.SessionOptions()
    how.intra_op_num_threads = 1
    how.log_severity_level = 3
    model = ort.InferenceSession(_with_times((here / MODEL).read_bytes()), how, providers=["CPUExecutionProvider"])
    with np.load(here / VOICES, allow_pickle=False) as held:
        style = held[told["voice"]]
    for n, (name, sounds) in enumerate(told["lines"].items(), 1):
        kept = [(i, _PHONES[c]) for i, c in enumerate(sounds) if c in _PHONES]
        sound, lasts = model.run(None, {"tokens": [[0, *(p for _, p in kept), 0]], "style": style[len(kept)], "speed": np.array([told["speed"]], dtype=np.float32)})
        sound, starts = np.asarray(sound).ravel(), np.concatenate([[0], np.cumsum(np.asarray(lasts).ravel())]) * STEP
        loud = np.flatnonzero(np.abs(sound) > 0.012)
        first = max(0, int(loud[0]) - int(0.04 * RATE)) if len(loud) else 0
        last = min(len(sound), int(loud[-1]) + int(0.10 * RATE)) if len(loud) else len(sound)
        # Where each letter of ``sounds`` begins. One the model does not know begins with the next one.
        at, k = [0.0] * (len(sounds) + 1), len(kept)
        at[len(sounds)] = max(0.0, float(starts[len(kept) + 1] - first) / RATE - BEHIND_S)
        for i in range(len(sounds) - 1, -1, -1):
            if k and kept[k - 1][0] == i:
                k -= 1
            at[i] = max(0.0, float(starts[k + 1] - first) / RATE - BEHIND_S)
        cut = (np.clip(sound[first:last], -1, 1) * 32767).astype("<i2")
        with wave.open(str(out / f"say-{name}.wav"), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes(cut.tobytes())
        (out / f"say-{name}.json").write_text(json.dumps({"seconds": round(len(cut) / RATE, 3), "at": [round(a, 4) for a in at]}), encoding="utf-8")
        print(f"n {n}", flush=True)


def main(argv: list[str]) -> int:
    what, where = (argv + [""])[0], Path(argv[1]) if len(argv) > 1 else None
    if what == "speak" and where:
        _speak(where)
        return 0
    try:
        if what == "install":
            install(where or folder())
            return 0
        if what == "state":
            why = missing(where)
            print(why or "The voice is ready.")
            return 1 if why else 0
    except (VoiceError, OSError) as exc:
        print(re.sub(r"\s+", " ", str(exc)))
        return 1
    print("Say install or state.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
