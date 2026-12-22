"""Films that speak: from slides, or from a person's own clips and pictures. Kept, made, stopped, checked.

A film is a list of scenes, each with one spoken line. It is written first, and only made when a person or a helper
says so: voice, pictures, sound, then the check on the finished file. "Done" is said by the check and by nothing else.
What the check finds is mended once by itself where that can be done without changing what the person made. What is
left is shown, with the second it is at, and such a film is in no list of files and in no mail.

A film belongs to the company, or to one person: made in a private thread, from a private file, or because they said
so. A private film is found, seen, heard and named only for that person, and leaves no line in the list of jobs.

Nothing here sends or posts. A film ends as a file, or in a mail draft that a person asked for by a button.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    ask_model,
    film_check,
    film_clips,
    film_draw,
    film_voice,
    film_words,
    film_write,
    outputs,
    secret_mask,
    trail,
    video,
)
from CortexOS.crew.outputs_deck import brand_style
from CortexOS.crew.outputs_figures import OutputError, clean

log = logging.getLogger(__name__)

DRAFT, MAKING, DONE, HELD, FAILED, STOPPED, UNKNOWN = "draft", "making", "done", "held", "failed", "stopped", "unknown"
MOST_SCENES, MOST_S = 16, film_check.MOST_S
#: Quiet before the voice in the first scene, after a move, and after the voice.
FIRST_S, BEFORE_S, AFTER_S = 0.3, video.PUSH_S + 0.05, 0.55
SHORTEST_S, END_S = 2.4, 2.8
VOICE_LUFS, TRUE_PEAK = -15.0, -2.5
KINDS = ("title", "slide", "clip", "picture", "end")
MOVED = "This film was changed somewhere else. This is the newest."
#: What the page says while it is made: (step, words).
STAGES = {"wait": "Waiting for the film before it", "voice": "Making the voice", "pictures": "Drawing the slides", "film": "Making the film", "sound": "Putting the sound under it", "check": "Checking the finished film", "mend": "Mending what the check found"}
SPEEDS = (0.9, 1.0, 1.1)
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_TABLES = """
CREATE TABLE IF NOT EXISTS films (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, who TEXT NOT NULL, private_to TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  body TEXT NOT NULL, run TEXT NOT NULL DEFAULT '{}', owner TEXT NOT NULL DEFAULT '', day TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL, changed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS films_by_time ON films (changed_at);
CREATE TABLE IF NOT EXISTS series (day INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafted (day TEXT PRIMARY KEY);
"""

_guard = threading.Lock()
#: film id -> set when the person pressed stop.
_working: dict[str, threading.Event] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Films:
    """The films of one company, beside its files."""

    def __init__(self, service: outputs.Outputs) -> None:
        self.service = service
        self.root = service.root / "films"
        self.root.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(_TABLES)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.root / "films.db", timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def folder(self, film_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", str(film_id)):
            raise OutputError("There is no film with that id.", status=404)
        return self.root / film_id

    # -- reading ---------------------------------------------------------------------------------
    def row(self, film_id: str, viewer: str) -> dict[str, Any]:
        """The film, for somebody who may know of it. For everybody else there is no film with that id."""
        found = None
        if re.fullmatch(r"[0-9a-f]{32}", str(film_id)):
            with self.db() as db:
                found = db.execute("SELECT * FROM films WHERE id = ? AND private_to IN ('', ?)", (film_id, viewer)).fetchone()
        if found is None:
            raise OutputError("There is no film with that id.", status=404)
        out = {**dict(found), "body": json.loads(found["body"]), "run": json.loads(found["run"])}
        if out["state"] == MAKING and film_id not in _working:
            # The program that made it is gone, so nobody knows how far it got.
            if out["owner"] == trail.ME or time.time() - float(out["run"].get("beat") or 0) > trail.GONE_S:
                self._set(film_id, state=UNKNOWN, run={**out["run"], "error": trail.LOST})
                return self.row(film_id, viewer)
        return out

    def list(self, viewer: str, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        with self.db() as db:
            total = db.execute("SELECT COUNT(*) FROM films WHERE private_to IN ('', ?)", (viewer,)).fetchone()[0]
            rows = db.execute("SELECT id FROM films WHERE private_to IN ('', ?) ORDER BY changed_at DESC, rowid DESC LIMIT ? OFFSET ?", (viewer, max(1, min(limit, 200)), max(0, offset))).fetchall()
        return {"items": [self.short(self.row(r["id"], viewer)) for r in rows], "total": total}

    def short(self, row: Mapping[str, Any]) -> dict[str, Any]:
        body, run = row["body"], row["run"]
        return {
            "id": row["id"], "title": row["title"], "who": row["who"], "private": bool(row["private_to"]), "state": row["state"], "shape": body["shape"], "story": body.get("story") or "", "scenes": len(body["scenes"]), "seconds": run.get("seconds"),
            "changed_at": row["changed_at"], "day": row["day"], "file": self._file(run.get("file_id"), row["private_to"]), "progress": self._progress(row), "error": run.get("error") or "", "still": bool(run.get("still")), "kind": body.get("kind") or "film",
        }  # fmt: skip

    def _file(self, file_id: Any, viewer: str) -> dict[str, Any] | None:
        try:
            return self.service.file(str(file_id)) if file_id and self.service.seen_by(str(file_id), viewer) else None
        except OutputError:
            return None

    @staticmethod
    def _progress(row: Mapping[str, Any]) -> dict[str, Any] | None:
        run = row["run"]
        if row["state"] != MAKING:
            return None
        return {"stage": run.get("stage") or "wait", "said": STAGES[run.get("stage") or "wait"], "done": run.get("done") or 0, "whole": run.get("whole") or 0, "since": run.get("since"), "stopping": row["id"] in _working and _working[row["id"]].is_set()}

    def deck(self, body: Mapping[str, Any], viewer: str) -> dict[str, Any] | None:
        """What the slides were drawn from, for somebody who may see that file."""
        if not body.get("deck"):
            return None
        if not self.service.seen_by(body["deck"], viewer):
            raise OutputError("There is no file with that id.", status=404)
        return self.service.spec(body["deck"])

    def view(self, film_id: str, viewer: str) -> dict[str, Any]:
        """Everything the page needs: the scenes with their times and what stops them, the voice, the check."""
        row = self.row(film_id, viewer)
        body, run = row["body"], row["run"]
        try:
            deck, gone = self.deck(body, viewer), ""
        except OutputError as exc:
            deck, gone = None, f"The slides of this film are not here any more. {exc}"
        voice = film_voice.state()
        lines = self._lines(row, deck)
        problems = [gone] if gone else []
        problems += _whole(body, lines)
        clips = {c["id"]: c for c in body.get("clips") or []}
        secret = any(film_check.must_not_show(t) for t in _texts(body))
        return {
            **self.short(row), "version": row["version"], "better": int(body.get("better") or 0), "deck": self._file(body.get("deck"), viewer), "lang": body["lang"], "voice": body["voice"], "speed": body["speed"], "sound": self._file(body.get("sound"), viewer), "say": body.get("say") or {},
            "sources": body.get("sources") or {}, "clips": [{**c, "url": f"/crew/film/{film_id}/clips/{c['id']}"} for c in clips.values()], "slides": film_words.usable(deck, body["shape"]) if deck else [],
            "scene": [{**s, **line} for s, line in zip(body["scenes"], lines, strict=True)], "words": sum(x["words"] for x in lines), "length": round(sum(x["seconds"] for x in lines), 1), "problems": problems, "for_us": film_words.for_us(body["scenes"], deck),
            "can_make": row["state"] != MAKING and not problems and not any(x["wrong"] for x in lines) and not secret, "speaks": _speaks(body, voice), "voices": voice, "check": run.get("check") or [], "accepted": run.get("accepted") or [],
            "mended": run.get("mended") or [], "notes": run.get("notes") or [], "changed_since": bool(run.get("version") and run["version"] != row["version"]), "held": f"/crew/film/{film_id}/film" if run.get("held") and not _shows_secret(run) else "", "steps": run.get("steps") or [],
        }  # fmt: skip

    def _lines(self, row: Mapping[str, Any], deck: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        """For each scene: how long it will be, what stops its line, and which words the voice has to guess."""
        body = row["body"]
        speaks = _speaks(body, film_voice.state())["on"]
        frames, company = _frames(body, deck), self.service.brand()["name"]
        out, at = [], 0.0
        for i, scene in enumerate(body["scenes"]):
            text, guessed, held = scene["line"], [], 0.0
            bad = [] if body.get("deck") and deck is None else film_words.wrong(text, deck, body.get("sources"))
            if text and speaks:
                try:
                    said = film_voice.read(text, body["voice"], body.get("say"))
                    guessed = said["guessed"]
                    made = self.folder(row["id"]) / f"say-{film_voice.key(said['sounds'], body['voice'], body['speed'])}.json"
                    held = json.loads(made.read_text(encoding="utf-8"))["seconds"] if made.is_file() else film_voice.guess_seconds(said["sounds"], body["speed"])
                except film_voice.VoiceError as exc:
                    bad.append(str(exc))
            elif text:
                held = film_words.silent(text)[1]
            if not (body.get("deck") and deck is None):
                for words in dict.fromkeys(scene[k] for k in ("large", "small", "title") if scene[k] and scene[k] != company):
                    bad += film_words.wrong_on_screen(words, deck, body.get("sources"))
            if what := film_check.must_not_show(" ".join(_scene_texts(scene))):
                bad.append(f"There is {what} in it. It may not be on a screen.")
            seconds = _seconds(scene, i, len(body["scenes"]), held, text, frames.get(i))
            out.append({"seconds": seconds, "starts": round(at, 2), "says": round(held, 2), "words": len(film_draw.tokens(text)), "wrong": bad, "guessed": guessed, "ask": list(dict.fromkeys(n for t in _scene_texts(scene) if t != company for n in film_words.unsourced(t, body.get("sources")))) if not body.get("deck") else []})
            at += seconds
        return out

    # -- writing -----------------------------------------------------------------------------------
    def _set(self, film_id: str, **what: Any) -> None:
        sets = {k: json.dumps(v) if k in {"body", "run"} else v for k, v in what.items()} | {"changed_at": _now()}
        with self.db() as db:
            db.execute(f"UPDATE films SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", (*sets.values(), film_id))  # noqa: S608 - our own column names

    def _run(self, film_id: str, **what: Any) -> None:
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT run FROM films WHERE id = ?", (film_id,)).fetchone()
            if row:
                db.execute("UPDATE films SET run = ? WHERE id = ?", (json.dumps({**json.loads(row["run"]), **what, "beat": time.time()}), film_id))

    def new(self, given: Mapping[str, Any], who: str, viewer: str, *, private: bool = False, day: str = "", model: ask_model.Model | None = None) -> str:
        """A film to write. With slides, its first text comes from them, in better words where ``model`` has some that hold."""
        story = str(given.get("story") or "question")
        if story not in film_words.STORIES:
            raise OutputError("Choose one of the story shapes.")
        shape = str(given.get("shape") or "16:9")
        if shape not in video.SHAPES:
            raise OutputError(f"Choose one shape: {', '.join(video.SHAPES)}.")
        found = re.search(r"[0-9a-f]{32}", str(given.get("deck") or ""))
        deck_id = found[0] if found else ""
        body: dict[str, Any] = {"story": story, "shape": shape, "deck": deck_id, "clips": [], "say": {}, "sources": {}, "sound": "", "speed": 1.0, "lang": "en", "voice": _first_voice(given.get("voice"))}
        deck = self.deck(body, viewer)
        if given.get("deck") and not deck_id:
            raise OutputError("That is not the id of slides made here.", status=404)
        if deck_id and private_of(self.service, deck_id):
            private = True  # a film of somebody's own slides is theirs
        picks = [int(n) for n in given.get("slides") or [] if str(n).isdigit()] if deck else []
        if deck and not picks:
            picks = film_words.suggested(deck, shape)
        good = {u["n"]: u for u in film_words.usable(deck, shape)} if deck else {}
        for n in picks:
            if n not in good or good[n]["why"]:
                raise OutputError(f"The slide '{good[n]['title']}' cannot be in a film. {good[n]['why']}" if n in good else "There is no slide with that number.")
        company = self.service.brand()["name"]
        body["scenes"] = [_tidy(s) for s in film_words.draft(story, deck, picks[:MOST_SCENES - 2], [], company)]
        lines = given.get("lines")
        if isinstance(lines, list):
            for scene, line in zip(body["scenes"], lines, strict=False):
                scene["line"] = secret_mask.kept(clean(line, 400))
        else:
            body["better"] = film_write.better(body["scenes"], deck, story, model)
        title = secret_mask.kept(clean(given.get("title"), 90)) or (clean((deck.get("meta") or {}).get("title"), 90) if deck else "") or film_words.STORIES[story]["name"]
        film_id, now = uuid.uuid4().hex, _now()
        self.folder(film_id).mkdir()
        with self.db() as db:
            db.execute("INSERT INTO films (id, title, who, private_to, state, body, day, made_at, changed_at) VALUES (?,?,?,?,?,?,?,?,?)", (film_id, title, who, viewer if private else "", DRAFT, json.dumps(body), day, now, now))
        self._log(film_id, who, "film.new")
        return film_id

    def _log(self, film_id: str, who: str, action: str, result: str = "ok") -> None:
        with self.db() as db:
            row = db.execute("SELECT private_to FROM films WHERE id = ?", (film_id,)).fetchone()
        with outputs.private(row["private_to"] if row else ""):
            self.service._log(who, action, film_id, result)

    def change(self, film_id: str, version: Any, given: Mapping[str, Any], viewer: str) -> None:
        """A person's edit. It names the version it started from, so nobody writes over somebody else."""
        row = self._free(film_id, viewer)
        if version is not None and version != row["version"]:
            raise OutputError(MOVED, status=409)
        body = copy.deepcopy(row["body"])
        if "shape" in given:
            if given["shape"] not in video.SHAPES:
                raise OutputError(f"Choose one shape: {', '.join(video.SHAPES)}.")
            body["shape"] = given["shape"]
        if "lang" in given:
            if given["lang"] not in film_words.LANGUAGES:
                raise OutputError("Choose English, Malay or Chinese.")
            body["lang"] = given["lang"]
        if "voice" in given:
            if given["voice"] and given["voice"] not in film_voice.OFFERED:
                raise OutputError("There is no voice with that name.")
            body["voice"] = given["voice"] or ""
        if "speed" in given:
            if given["speed"] not in SPEEDS:
                raise OutputError("Choose one of the three speeds.")
            body["speed"] = float(given["speed"])
        if "sound" in given:
            body["sound"] = self._sound(str(given["sound"] or ""), viewer)
            if body["sound"] and private_of(self.service, body["sound"]) and not row["private_to"]:
                raise OutputError("That sound is only yours, and everybody in the company sees this film.")
        for name, most in (("say", 40), ("sources", 40)):
            if isinstance(given.get(name), Mapping):
                body[name] = {clean(k, 40): secret_mask.kept(clean(v, 120)) for k, v in list(given[name].items())[:most] if clean(k, 40) and clean(v, 120)}
        if isinstance(given.get("scenes"), list):
            body["scenes"] = self._scenes(given["scenes"], body, viewer)
        title = secret_mask.kept(clean(given["title"], 90)) or row["title"] if "title" in given else row["title"]
        with self.db() as db:
            done = db.execute("UPDATE films SET body = ?, title = ?, version = version + 1, changed_at = ? WHERE id = ? AND version = ? AND state != ?", (json.dumps(body), title, _now(), film_id, row["version"], MAKING))
            if not done.rowcount:
                raise OutputError(MOVED, status=409)

    def _sound(self, file_id: str, viewer: str) -> str:
        if not file_id:
            return ""
        if not self.service.seen_by(file_id, viewer) or self.service.file(file_id)["kind"] not in outputs.SOUNDS:
            raise OutputError("That file is not a sound file.")
        return file_id

    def _scenes(self, given: list[Any], body: Mapping[str, Any], viewer: str) -> list[dict[str, Any]]:
        if len(given) > MOST_SCENES:
            raise OutputError(f"A film has at most {MOST_SCENES} scenes.")
        clips = {c["id"]: c for c in body.get("clips") or []}
        deck = self.deck(body, viewer)
        good = {u["n"] for u in film_words.usable(deck, body["shape"]) if not u["why"]} if deck else set()
        out = []
        for one in given:
            scene = _tidy(one if isinstance(one, Mapping) else {})
            if scene["kind"] == "slide" and scene["slide"] not in good:
                raise OutputError("That slide cannot be in a film.")
            if scene["kind"] in {"clip", "picture"}:
                clip = clips.get(scene["clip"])
                if clip is None or clip["kind"] != scene["kind"]:
                    raise OutputError("That clip is not in this film.", status=404)
                if scene["kind"] == "clip":
                    scene["start"] = min(max(0.0, scene["start"]), max(0.0, clip["seconds"] - 0.5))
                    scene["end"] = min(clip["seconds"], max(scene["start"] + 0.5, scene["end"] or clip["seconds"]))
            out.append(scene)
        return out

    def _free(self, film_id: str, viewer: str) -> dict[str, Any]:
        row = self.row(film_id, viewer)
        if row["state"] == MAKING:
            raise OutputError("This film is being made now. Stop it first, or wait until it is done.", status=409)
        return row

    def forget(self, film_id: str, viewer: str, who: str) -> None:
        """The draft, the clips brought in for it and what was made on the way. A finished film stays with the files."""
        self._free(film_id, viewer)
        self._log(film_id, who, "film.delete")
        with self.db() as db:
            db.execute("DELETE FROM films WHERE id = ?", (film_id,))
        shutil.rmtree(self.folder(film_id), ignore_errors=True)

    # -- own clips ------------------------------------------------------------------------------------
    def arriving(self, film_id: str, viewer: str) -> film_clips.Arriving:
        row = self._free(film_id, viewer)
        if len(row["body"].get("clips") or []) >= film_clips.MOST_CLIPS:
            raise OutputError(f"A film has at most {film_clips.MOST_CLIPS} clips.")
        if shutil.disk_usage(self.root).free < 2 * film_clips.MOST_BYTES:
            raise OutputError("There is not enough room on this computer for clips. Nothing was added.", status=507)
        return film_clips.Arriving(self.folder(film_id))

    def add_clip(self, film_id: str, came: film_clips.Arriving, name: str, viewer: str) -> dict[str, Any]:
        """Look into it, keep it, and put it in the film as one more scene before the last card."""
        try:
            clip = film_clips.take(came, name)
            clip["name"] = secret_mask.kept(clip["name"])
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT body, state FROM films WHERE id = ? AND private_to IN ('', ?)", (film_id, viewer)).fetchone()
                if row is None or row["state"] == MAKING:
                    raise OutputError("This film cannot be changed now.", status=409)
                body = json.loads(row["body"])
                body["clips"] = [*(body.get("clips") or []), clip]
                blank = next((s for s in body["scenes"] if s["kind"] == "title" and not s["large"] and not s["line"]), None)
                scene = {"kind": clip["kind"], "clip": clip["id"], "start": 0.0, "end": min(6.0, clip["seconds"]), **({"role": blank["role"], "hint": blank["hint"]} if blank else {})}
                if blank:
                    body["scenes"][body["scenes"].index(blank)] = _tidy(scene)
                elif len(body["scenes"]) < MOST_SCENES:
                    last = len(body["scenes"]) - (1 if body["scenes"] and body["scenes"][-1]["kind"] == "end" else 0)
                    body["scenes"].insert(last, _tidy(scene))
                db.execute("UPDATE films SET body = ?, version = version + 1, changed_at = ? WHERE id = ?", (json.dumps(body), _now(), film_id))
        except BaseException:
            came.drop()
            raise
        return clip

    def clip(self, film_id: str, clip_id: str, viewer: str, *, small: bool = False) -> Path:
        body = self.row(film_id, viewer)["body"]
        clip = next((c for c in body.get("clips") or [] if c["id"] == clip_id), None)
        if clip is None:
            raise OutputError("There is no clip with that id.", status=404)
        return film_clips.used(self.folder(film_id), clip, small=small)

    def drop_clip(self, film_id: str, clip_id: str, viewer: str) -> None:
        row = self._free(film_id, viewer)
        body = row["body"]
        if not any(c["id"] == clip_id for c in body.get("clips") or []):
            raise OutputError("There is no clip with that id.", status=404)
        body["clips"] = [c for c in body["clips"] if c["id"] != clip_id]
        body["scenes"] = [s for s in body["scenes"] if s.get("clip") != clip_id]
        self._set(film_id, body=body, version=row["version"] + 1)
        film_clips.forget(self.folder(film_id), clip_id)

    # -- hearing one line -----------------------------------------------------------------------------------
    def hear(self, film_id: str, n: int, viewer: str) -> Path:
        """One line in the chosen voice, before anything is made."""
        row = self.row(film_id, viewer)
        body = row["body"]
        if not 0 <= n < len(body["scenes"]) or not body["scenes"][n]["line"]:
            raise OutputError("There is no line to read there.", status=404)
        speaks = _speaks(body, film_voice.state())
        if not speaks["on"]:
            raise OutputError(speaks["why"], status=409)
        if bad := film_words.wrong(body["scenes"][n]["line"], self.deck(body, viewer), body.get("sources")):
            raise OutputError(bad[0])
        try:
            line = film_voice.read(body["scenes"][n]["line"], body["voice"], body.get("say"))
            with _voices:
                made = film_voice.speak([line], body["voice"], self.folder(film_id), speed=body["speed"])
        except film_voice.VoiceError as exc:
            raise OutputError(str(exc), status=503) from exc
        return self.folder(film_id) / made[0]["file"]

    # -- looking at one scene ---------------------------------------------------------------------------------
    def glance(self, film_id: str, n: int, viewer: str) -> Path:
        """Scene ``n`` as it will be, before the film is made. Drawn once for each thing it can be."""
        row = self.row(film_id, viewer)
        body, folder = row["body"], self.folder(film_id)
        if not 0 <= n < len(body["scenes"]):
            raise OutputError("There is no scene with that number.", status=404)
        if any(film_check.must_not_show(t) for t in _scene_texts(body["scenes"][n])):
            raise OutputError("There is something in it that may not be on a screen.", status=409)
        seen = [{k: v for k, v in body["scenes"][n].items() if k not in {"role", "hint", "id", "keep"}}, body["shape"], body.get("deck"), n == 0, self.service.brand()]
        key = hashlib.sha256(json.dumps(seen, sort_keys=True).encode()).hexdigest()[:24]
        out = folder / f"look-{key}.jpg"
        if out.is_file():
            return film_clips.inside(folder, out.name)
        with _looks:
            if not out.is_file():
                temp = folder / f"glance-{uuid.uuid4().hex[:8]}"
                temp.mkdir()
                try:
                    _Glance(self, row, viewer, temp, n).draw(out)
                except RuntimeError as exc:
                    raise OutputError("This scene could not be drawn.", status=502) from exc
                finally:
                    shutil.rmtree(temp, ignore_errors=True)
                for old in sorted(folder.glob("look-*.jpg"), key=lambda p: p.stat().st_mtime)[:-40]:
                    old.unlink(missing_ok=True)
        return film_clips.inside(folder, out.name)

    # -- making -------------------------------------------------------------------------------------------------
    def make(self, film_id: str, viewer: str, who: str, *, wait: bool = False) -> None:
        """Begin. It goes on by itself, and ``view`` says how far it is."""
        row = self._free(film_id, viewer)
        seen = self.view(film_id, viewer)
        if not seen["can_make"]:
            reasons = [*seen["problems"], *(f"Scene {i + 1}: {w}" for i, s in enumerate(seen["scene"]) for w in s["wrong"])]
            raise OutputError("This film cannot be made yet.", reasons=reasons[:6] or ["There is something in it that may not be on a screen."])
        video.ffmpeg()
        with _guard:
            if film_id in _working:
                raise OutputError("This film is being made now.", status=409)
            _working[film_id] = threading.Event()
        keep = {k: row["run"][k] for k in ("file_id", "still") if row["run"].get(k)}
        self._set(film_id, state=MAKING, owner=trail.ME, run={**keep, "stage": "wait", "since": _now(), "beat": time.time(), "version": row["version"], "accepted": []})
        self._log(film_id, who, "film.make")
        work = threading.Thread(target=self._make, args=(film_id, viewer, who), daemon=True, name="film")
        work.start()
        if wait:
            work.join()

    def stop(self, film_id: str, viewer: str, who: str) -> None:
        self.row(film_id, viewer)
        flag = _working.get(film_id)
        if flag is None:
            raise OutputError("This film is not being made now.", status=409)
        flag.set()
        self._log(film_id, who, "film.stop")

    def _make(self, film_id: str, viewer: str, who: str) -> None:
        flag = _working[film_id]
        row = self.row(film_id, viewer)
        for left in self.folder(film_id).glob("work-*"):  # of a time that was cut off: only one at a time works on a film
            shutil.rmtree(left, ignore_errors=True)
        temp = self.folder(film_id) / f"work-{uuid.uuid4().hex[:8]}"
        beat = threading.Thread(target=self._beat, args=(film_id,), daemon=True, name="film-beat")
        beat.start()
        state, more = FAILED, {"error": trail.BROKE}
        steps = [("film", "Make the film", "video")]
        try:
            with outputs.private(row["private_to"]), trail.job("film", row["title"], who, steps) as job, trail.step("film") as step:
                ended = lambda: flag.is_set() or bool(job.id and job.trails.is_stopped(job.id))  # noqa: E731
                with outputs._One(ended):
                    temp.mkdir()
                    state, more = _Maker(self, row, viewer, temp, ended, step).go()
                if state == HELD:
                    raise OutputError("The film did not pass its check.", reasons=[x["said"] for x in more["check"] if x["ok"] is False])
        except video.Stopped:
            state, more = STOPPED, {"error": ""}
        except (OutputError, film_voice.VoiceError) as exc:
            if state != HELD:
                state, more = FAILED, {"error": " ".join([str(exc), *getattr(exc, "reasons", [])])[:600]}
        except Exception:  # noqa: BLE001 - the page says it broke off; the reason is for whoever runs the server
            log.exception("film: it broke off")
        finally:
            shutil.rmtree(temp, ignore_errors=True)
            with contextlib.suppress(sqlite3.Error):
                self._run(film_id, stage="", **more)
                self._set(film_id, state=state, owner="")
            with _guard:
                _working.pop(film_id, None)

    def _beat(self, film_id: str) -> None:
        while film_id in _working:
            with contextlib.suppress(sqlite3.Error):
                self._run(film_id)
            time.sleep(trail.BEAT_S)

    # -- after it ---------------------------------------------------------------------------------------------------
    def held(self, film_id: str, viewer: str) -> Path:
        """The film that did not pass, to look at on its page."""
        run = self.row(film_id, viewer)["run"]
        if not run.get("held"):
            raise OutputError("There is no film to look at.", status=404)
        if _shows_secret(run):
            raise OutputError("This film shows something that may not leave this computer, so it is not given out.", status=409)
        return film_clips.inside(self.folder(film_id), "held.mp4")

    def still(self, film_id: str, viewer: str) -> Path:
        self.row(film_id, viewer)
        return film_clips.inside(self.folder(film_id), "still.jpg")

    def accept(self, film_id: str, key: str, viewer: str, who: str) -> None:
        """The person looked and says that it is meant to be like this. Only for a dark or a still stretch."""
        row = self._free(film_id, viewer)
        run = row["run"]
        if key not in film_check.MAY_ACCEPT:
            raise OutputError("This must be put right. Nobody can wave it through.", status=409)
        if row["state"] != HELD or not any(x["key"] == key and x["ok"] is False for x in run.get("check") or []):
            raise OutputError("There is nothing to say yes to.", status=409)
        accepted = sorted({*(run.get("accepted") or []), key})
        self._run(film_id, accepted=accepted)
        self._log(film_id, who, "film.accept")
        if film_check.passed(run["check"], accepted):
            with outputs.private(row["private_to"]):
                file = self._keep(row, film_clips.inside(self.folder(film_id), "held.mp4"), who)
            (self.folder(film_id) / "held.mp4").unlink(missing_ok=True)
            self._run(film_id, file_id=file["id"], held=False)
            self._set(film_id, state=DONE)

    def _keep(self, row: Mapping[str, Any], path: Path, who: str) -> dict[str, Any]:
        """Only a film that passed comes here: now it is one of the files."""
        file = self.service._keep("mp4", f"{row['title']} {row['body']['shape'].replace(':', 'x')}", path.read_bytes(), who)
        with contextlib.suppress(OSError):
            self.service._put(self.service.root / f"{file['id']}.jpg", (self.folder(row["id"]) / "still.jpg").read_bytes())
        return self.service.file(file["id"])

    def in_draft(self, film_id: str, viewer: str, who: str, *, seen_by_all: bool = False, goes_out: bool = False) -> str:
        """Put the finished film in a new mail draft, for a person to write and send. Gives the draft's link."""
        from CortexOS.crew import mail

        row = self.row(film_id, viewer)
        file = self._file(row["run"].get("file_id"), viewer)
        if row["state"] != DONE or file is None:
            raise OutputError("Only a film that passed its check can go in a draft.", status=409)
        if row["private_to"] and not seen_by_all:
            raise OutputError("This film is only yours, and everybody who works with the mail sees a draft. Say yes to that first.", status=409)
        if not goes_out and self.view(film_id, viewer)["for_us"]:
            raise OutputError("This film shows figures that are for your own people, such as deals, costs or debts. Say yes to that first.", status=409)
        if mail._root is None:
            raise OutputError("The Mail page is not in this copy. Download the film and add it to a mail yourself.", status=503)
        note = ""
        if file["size"] > mail.MAX_FILES_BYTES:
            temp = self.folder(film_id) / "small.mp4"
            try:
                if not video.smaller(self.service.path(file["id"]), temp, mail.MAX_FILES_BYTES):
                    raise OutputError("This film is too large for a mail. Share it another way.", status=413)
                with outputs.private(row["private_to"]):
                    file = self.service._keep("mp4", f"{row['title']} for mail", temp.read_bytes(), who)
                note = f" It is a smaller copy, {outputs.size_words(file['size'])}, because a mail cannot carry more."
            finally:
                temp.unlink(missing_ok=True)
        try:
            here = mail.current()
            draft = here.new_draft({"subject": row["title"], "body": ""}, who)
            with outputs.given_by(viewer):
                here.attach(draft["id"], draft["version"], who, file_id=file["id"])
        except mail.MailError as exc:
            raise OutputError(str(exc), status=409) from exc
        self._log(film_id, who, "film.draft")
        return f"#/mail/draft-{draft['id']}|{note.strip()}"

    # -- one for each weekday --------------------------------------------------------------------------------------------
    def series(self) -> list[dict[str, Any]]:
        with self.db() as db:
            held = {r["day"]: json.loads(r["body"]) for r in db.execute("SELECT * FROM series")}
        blank = {"theme": "", "story": "number", "shape": "9:16", "voice": "", "kind": "film", "on": False}
        return [{"day": n, "name": name, **blank, **held.get(n, {})} for n, name in enumerate(WEEK)]

    def set_series(self, days: list[Any], who: str) -> list[dict[str, Any]]:
        for one in days[:7]:
            if not isinstance(one, Mapping) or one.get("day") not in range(7):
                raise OutputError("Give a weekday from 0, Monday, to 6, Sunday.")
            if one.get("story") not in film_words.STORIES or one.get("shape") not in video.SHAPES or one.get("kind") not in {"film", "picture"}:
                raise OutputError("Choose a story, a shape, and a film or a picture.")
            if one.get("voice") and one["voice"] not in film_voice.OFFERED:
                raise OutputError("There is no voice with that name.")
            body = {"theme": secret_mask.kept(clean(one.get("theme"), 90)), "story": one["story"], "shape": one["shape"], "voice": one.get("voice") or "", "kind": one["kind"], "on": bool(one.get("on"))}
            with self.db() as db:
                db.execute("INSERT INTO series VALUES (?, ?) ON CONFLICT (day) DO UPDATE SET body = excluded.body", (one["day"], json.dumps(body)))
        self.service._log(who, "film.series", "series")
        return self.series()

    def due(self, now: datetime | None = None) -> str:
        """The draft of today, once, from seven in the morning. It waits for a person: nothing is posted."""
        now = now or datetime.now()
        today = self.series()[now.weekday()]
        if not today["on"] or now.hour < 7:
            return ""
        day = now.date().isoformat()
        with self.db() as db:
            if db.execute("SELECT 1 FROM drafted WHERE day = ?", (day,)).fetchone():  # also when a person threw it away
                return ""
        decks = [f for f in self.service.files(400) if f["kind"] == "pptx" and f["picture"]]
        for deck in decks[:5]:
            spec = self.service.spec(deck["id"])
            outside = [u["n"] for u in film_words.usable(spec, today["shape"]) if not u["why"] and not u["inside"]]
            if not outside:
                continue
            turn = (now.date() - timedelta(days=now.weekday())).isocalendar().week % len(outside)  # another figure each week
            picks = sorted({outside[turn], *outside[:2]})[:3]
            with self.db() as db:
                db.execute("INSERT OR IGNORE INTO drafted VALUES (?)", (day,))
            title = today["theme"] or film_words.STORIES[today["story"]]["name"]
            film_id = self.new({"story": today["story"], "shape": today["shape"], "voice": today["voice"], "deck": deck["id"], "slides": picks, "title": f"{WEEK[now.weekday()]}: {title}"}, "Netie", "", day=day)
            if today["kind"] == "picture":
                if not any(scene["wrong"] for scene in self.view(film_id, "")["scene"]):
                    self._picture(film_id)
            elif self.view(film_id, "")["can_make"]:
                self.make(film_id, "", "Netie")
            return film_id
        return ""

    def _picture(self, film_id: str) -> None:
        """One still picture in place of a film: the large words of its first scene in the company's colour."""
        row = self.row(film_id, "")
        body = row["body"]
        first = next((s for s in body["scenes"] if s["large"] or s["line"]), body["scenes"][0])
        accent, logo = _look(self.service.brand())
        data, _, _ = film_draw.card(body["shape"], accent, first["large"] or first["line"].rstrip("."), small=first["small"], under=self.service.brand()["name"], logo=logo, spoken=False, still=True)
        self.service._put(self.folder(film_id) / "still.jpg", data)
        body["kind"] = "picture"
        self._set(film_id, body=body, state=DONE)
        self._run(film_id, still=True)


_voices = threading.Lock()
_looks = threading.Lock()


# -- the parts of a film ------------------------------------------------------------------------------------------------------


def private_of(service: outputs.Outputs, file_id: str) -> str:
    with service._db() as db:
        row = db.execute("SELECT private_to FROM files WHERE id = ?", (file_id,)).fetchone()
    return str(row["private_to"]) if row else ""


def _first_voice(asked: Any) -> str:
    if asked in film_voice.OFFERED:
        return str(asked)
    return next(iter(film_voice.OFFERED)) if asked is None or asked == "" else ""


def _tidy(given: Mapping[str, Any]) -> dict[str, Any]:
    """A scene with only what a scene has, each in its bounds."""

    def number(value: Any) -> float:
        return round(float(value), 2) if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < 1e5 else 0.0

    kind = given.get("kind")
    if kind not in KINDS:
        raise OutputError("A scene is a title, a slide, a clip, a picture or the last card.")
    words = {k: secret_mask.kept(clean(given.get(k), most)) for k, most in (("line", 400), ("large", 90), ("small", 60), ("title", 60), ("role", 40), ("hint", 160))}
    ident = str(given.get("id") or "")
    out: dict[str, Any] = {"id": ident if re.fullmatch(r"[0-9a-f]{8}", ident) else uuid.uuid4().hex[:8], "kind": kind, **words}
    if kind == "slide":
        out["slide"] = int(str(given["slide"])) if re.fullmatch("[0-9]{1,6}", str(given.get("slide"))[:20]) else -1
    if kind in {"clip", "picture"}:
        out |= {"clip": str(given.get("clip") or ""), "start": number(given.get("start")), "end": number(given.get("end")), "keep": bool(given.get("keep")), "fit": given.get("fit") if given.get("fit") in {"fill", "whole"} else ""}
    return out


def _shows_secret(run: Mapping[str, Any]) -> bool:
    return any(x["key"] == "private" and x["ok"] is False for x in run.get("check") or [])


def _scene_texts(scene: Mapping[str, Any]) -> list[str]:
    return [t for t in (scene["line"], scene["large"], scene["small"], scene["title"]) if t]


def _texts(body: Mapping[str, Any]) -> list[str]:
    return [t for s in body["scenes"] for t in _scene_texts(s)]


def _whole(body: Mapping[str, Any], lines: list[dict[str, Any]]) -> list[str]:
    """What stops the film as a whole."""
    out = []
    if not body["scenes"]:
        return ["There is nothing in it yet. Choose slides or drop clips."]
    if not any(s["line"] for s in body["scenes"]):
        out.append("Write at least one line.")
    for i, s in enumerate(body["scenes"]):
        if s["kind"] in {"title", "end"} and not s["large"]:
            out.append(f"Scene {i + 1} has no words for its card yet.")
    total = sum(x["seconds"] for x in lines)
    if total > MOST_S:
        out.append(f"It would last {total:.0f} seconds. Use at most {MOST_S:.0f}: take a scene out or make lines shorter.")
    return out


def _speaks(body: Mapping[str, Any], voice: Mapping[str, Any]) -> dict[str, Any]:
    """Whether this film gets a voice, and if not, why, in one sentence."""
    silent = " The film has its words on the screen, timed to be read, and no voice."
    if not body["voice"]:
        return {"on": False, "why": "You chose no voice." + silent}
    if not voice["ready"]:
        return {"on": False, "why": f"{voice['why']}{silent}", "how": voice["how"]}
    if body["lang"] not in voice["languages"] or any(film_draw._CJK.search(s["line"]) for s in body["scenes"]):
        name = "Chinese" if body["lang"] == "en" else film_words.LANGUAGES[body["lang"]]
        return {"on": False, "why": f"There is no voice for {name} on this computer.{silent}"}
    return {"on": True, "why": ""}


def _frames(body: Mapping[str, Any], deck: Mapping[str, Any] | None) -> dict[int, dict[str, Any]]:
    """For scenes with a slide: when all of it is there, and how much there is to read."""
    where = [i for i, s in enumerate(body["scenes"]) if s["kind"] == "slide"]
    if not where or deck is None:
        return {}
    try:
        made = _slides(body, deck, where)
    except OutputError:
        return {}
    return dict(zip(where, made["scenes"], strict=True))


def _slides(body: Mapping[str, Any], deck: Mapping[str, Any], where: list[int]) -> dict[str, Any]:
    scenes = body["scenes"]
    return video.slides(deck, body["shape"], [scenes[i]["slide"] for i in where], [k for k, i in enumerate(where) if not scenes[i]["line"]])


def _same(a: str, b: str) -> bool:
    """The same words, whatever the marks. A card that already shows what is said needs no words under it."""
    return re.sub(r"\W+", " ", a.lower()).strip() == re.sub(r"\W+", " ", b.lower()).strip()


def _seconds(scene: Mapping[str, Any], i: int, count: int, says: float, text: str, frame: Mapping[str, Any] | None) -> float:
    """How long a scene lasts: until the line is said, the picture is complete, and what is on it could be read."""
    needs = [SHORTEST_S if scene["kind"] != "end" else END_S]
    if text:
        needs += [(FIRST_S if i == 0 else BEFORE_S) + says + AFTER_S, len(film_draw.tokens(text)) / film_words.WORDS_A_SECOND if not film_draw._CJK.search(text) else 0.0]
    if frame:
        needs.append((0.0 if i == 0 else frame["shown"]) + 0.8 + 0.45 * frame["words"] / video.WORDS_A_SECOND)
    if scene["kind"] == "clip":
        needs.append(scene["end"] - scene["start"])
    return round(max(needs) * video.FPS) / video.FPS


def _look(brand: Mapping[str, Any]) -> tuple[str, str]:
    """(the company's colour, its logo), as they can be used in a picture."""
    style, _ = brand_style(brand)
    return str(style.get("accent") or video.PLAIN_ACCENT), str(brand.get("logo") or "")


class _Maker:
    """Making one film, step by step, in a folder of its own that is removed afterwards."""

    #: Which scene of the film the first one here is. Only a look at one scene begins anywhere else.
    begins = 0

    def __init__(self, films: Films, row: Mapping[str, Any], viewer: str, temp: Path, stop: Callable[[], bool], step: trail.Step) -> None:
        self.films, self.row, self.body, self.temp, self.stop, self.step = films, row, row["body"], temp, stop, step
        self.id, self.shape = row["id"], row["body"]["shape"]
        self.size = video.SHAPES[self.shape][0]
        self.deck = films.deck(self.body, viewer)
        self.viewer, self.times, self.notes = viewer, [], []
        self.gain, self.tries = 0.0, 0

    def stage(self, name: str) -> None:
        if self.stop():
            raise video.Stopped
        now = time.time()
        if self.times:
            self.times[-1]["seconds"] = round(now - self.times[-1].pop("from"), 1)
        self.times.append({"stage": name, "said": STAGES[name], "from": now})
        self.films._run(self.id, stage=name, done=0, whole=0)

    def progress(self, done: int, whole: int) -> None:
        self.step.progress(done, whole)
        if time.time() - getattr(self, "_told", 0) > 0.7 or done == whole:
            self._told = time.time()
            self.films._run(self.id, done=done, whole=whole)

    def go(self) -> tuple[str, dict[str, Any]]:
        self.voice()
        self.pictures()
        self.stage("film")
        video.draw({"size": self.size, "scenes": self.scenes}, self.temp, said=self.progress, stop=self.stop)
        out = self.join()
        self.stage("check")
        self.step.checking("Looking at the finished film")
        found = film_check.look(out, self.want, stop=self.stop)
        mended: list[str] = []
        if not film_check.passed(found) and (mended := self.mend(found)):
            self.stage("check")
            out = self.temp / "film.mp4"
            found = film_check.look(out, self.want, stop=self.stop)
        self._still(out)
        self.times[-1]["seconds"] = round(time.time() - self.times[-1].pop("from"), 1)
        about = {"seconds": round(self.want["seconds"], 1), "check": found, "mended": mended, "notes": self.notes, "still": True, "error": "", "steps": self.times}
        folder = self.films.folder(self.id)
        if film_check.passed(found):
            file = self.films._keep(self.row, out, self.step.job.who if hasattr(self.step, "job") else self.row["who"])
            (folder / "held.mp4").unlink(missing_ok=True)
            self.step.fact(f"{about['seconds']:.0f} seconds, {self.size[0]} by {self.size[1]}, {outputs.size_words(file['size'])}")
            return DONE, {**about, "file_id": file["id"], "held": False}
        os.replace(out, folder / "held.mp4")
        return HELD, {**about, "held": True, "file_id": ""}

    # -- the voice, and when each scene is ---------------------------------------------------------------
    def voice(self) -> None:
        self.stage("voice")
        scenes, folder = self.body["scenes"], self.films.folder(self.id)
        speaks = _speaks(self.body, film_voice.state())
        said: dict[int, dict[str, Any]] = {}
        if speaks["on"]:
            todo = [(i, film_voice.read(s["line"], self.body["voice"], self.body.get("say"))) for i, s in enumerate(scenes) if s["line"]]
            with _voices:
                made = film_voice.speak([line for _, line in todo], self.body["voice"], folder, speed=self.body["speed"], stop=self.stop, said=lambda n: self.progress(n, len(todo)))
            said = {i: m for (i, _), m in zip(todo, made, strict=True)}
        else:
            self.notes.append(speaks["why"])
        frames = _frames(self.body, self.deck)
        at = 0.0
        self.cues: list[dict[str, Any]] = []
        for i, s in enumerate(scenes):
            words, held = (film_words.shown_words(said[i]["words"]), said[i]["seconds"]) if i in said else film_words.silent(s["line"]) if s["line"] else ([], 0.0)
            seconds = _seconds(s, i, len(scenes), held, s["line"], frames.get(i))
            lead = FIRST_S if i == 0 else BEFORE_S
            words = [{**w, "at": round(w["at"] + lead, 3), "until": round(w["until"] + lead, 3)} for w in words]
            self.cues.append({"at": round(at, 4), "seconds": seconds, "lead": lead, "held": held, "words": words, "file": str(folder / said[i]["file"]) if i in said else ""})
            at += seconds
        self.length = at

    # -- what each scene looks like --------------------------------------------------------------------------
    def pictures(self) -> None:
        self.stage("pictures")
        accent, logo = _look(self.films.service.brand())
        folder, scenes = self.films.folder(self.id), self.body["scenes"]
        where = [i for i, s in enumerate(scenes) if s["kind"] == "slide"]
        slides = _slides(self.body, self.deck or {}, where) if where else {"scenes": [], "notes": []}
        self.notes += slides["notes"]
        page = 0
        if where:
            for data in outputs.slide_pictures(slides["pages"], None, 3840):
                (self.temp / f"page{page}.jpg").write_bytes(data)
                page += 1
        drawn = dict(zip(where, slides["scenes"], strict=True))
        clips = {c["id"]: c for c in self.body.get("clips") or []}
        self.scenes: list[dict[str, Any]] = []
        for i, (s, cue) in enumerate(zip(scenes, self.cues, strict=True)):
            made: dict[str, Any]
            under = bool(s["line"]) and not (s["kind"] in {"title", "end"} and _same(s["line"], s["large"]))
            if s["kind"] == "slide":
                made = dict(drawn[i])
                if i + self.begins == 0:  # the first picture is what people see before they press play, so all of it is there
                    made["parts"] = [{**p, "at": -9.0} for p in made["parts"]]
            elif s["kind"] in {"title", "end"}:
                last = s["kind"] == "end"
                data, plain, made = film_draw.card(self.shape, accent, s["large"], small=s["small"], logo=logo if last or i + self.begins == 0 else "", spoken=under, still=i + self.begins == 0)
                (self.temp / f"page{page}.jpg").write_bytes(data)
                (self.temp / f"page{page + 1}.jpg").write_bytes(plain)
                made["page"], made["ground"], page = page, page + 1, page + 2
            else:
                path = film_clips.used(folder, clips[s["clip"]])
                if s["kind"] == "picture":
                    data, made = film_draw.picture(self.shape, path, {"fill": False, "whole": True}.get(s["fit"]))
                    (self.temp / f"page{page}.jpg").write_bytes(data)
                    made["page"], page = page, page + 1
                else:
                    made = self._clip(s, clips[s["clip"]], path)
            groups = film_draw.spread(cue["words"], self.shape, cue["seconds"]) if under else []
            if s["title"] and s["kind"] in {"clip", "picture"}:
                groups.append(film_draw.heading(s["title"], self.shape, cue["seconds"], 0.0 if i == 0 else video.PUSH_S))
            self.scenes.append({**made, "title": s["title"] or s["large"], "seconds": cue["seconds"], "captions": groups, "accent": accent, "shade": bool(made.get("shade")) and bool(groups)})
        self.want = {
            "size": list(self.size), "seconds": self.length, "sound": any(c["file"] for c in self.cues) or bool(self.body.get("sound")) or any(s.get("keep") and clips[s["clip"]]["sound"] for s in scenes if s.get("clip")),
            "voice": [(c["at"] + c["lead"], c["at"] + c["lead"] + c["held"], s["line"]) for c, s in zip(self.cues, scenes, strict=True) if c["file"]],
            "captions": [{**g, "at": g["at"] + c["at"], "until": g["until"] + c["at"]} for m, c in zip(self.scenes, self.cues, strict=True) for g in m["captions"]],
            "scenes": [{"at": c["at"], "until": c["at"] + c["seconds"], "own": s["kind"] in {"clip", "picture"}, "drawn": s["kind"] not in {"clip", "picture"}} for s, c in zip(scenes, self.cues, strict=True)],
            "texts": [(f"scene {i + 1}", " ".join([*_scene_texts(s), film_words._all_text((self.deck or {}).get("slides", [])[s["slide"]]) if s["kind"] == "slide" else ""]), c["at"]) for i, (s, c) in enumerate(zip(scenes, self.cues, strict=True))],
        }  # fmt: skip

    def _clip(self, s: Mapping[str, Any], clip: Mapping[str, Any], path: Path) -> dict[str, Any]:
        W, H = self.size
        lost = 1 - min(clip["width"] / clip["height"], W / H) / max(clip["width"] / clip["height"], W / H)
        return {"clip": str(path), "start": s["start"], "length": round(s["end"] - s["start"], 3), "fit": s["fit"] or ("whole" if lost > 0.42 else "fill"), "dark": True, "shade": True}

    # -- sound, and one file --------------------------------------------------------------------------------------
    def join(self) -> Path:
        self.stage("sound")
        out, sound = self.temp / "film.mp4", self.mix()
        put = ["-i", str(sound), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest"] if sound else ["-an"]
        video.run([video.ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(self.temp / "list.txt"), *put, "-c:v", "copy", "-map_metadata", "-1", "-movflags", "+faststart", str(out)], 180, stop=self.stop)
        return out

    def mix(self) -> Path | None:
        """The voice in its places, a clip's own sound under it, quiet music that steps back for the voice. Even and never too loud."""
        if not self.want["sound"]:
            return None
        clips = {c["id"]: c for c in self.body.get("clips") or []}
        given: list[str] = []
        chain: list[str] = []
        count = 0

        def add(*options: str) -> int:
            nonlocal count
            given.extend(options)
            count += 1
            return count - 1

        voices, others = [], []
        for cue in self.cues:
            if cue["file"]:
                n = add("-f", "wav", "-i", cue["file"])
                chain.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={round((cue['at'] + cue['lead']) * 1000)}:all=1[v{n}]")
                voices.append(f"[v{n}]")
        for s, cue in zip(self.body["scenes"], self.cues, strict=True):
            if s.get("keep") and clips[s["clip"]]["sound"]:
                took = min(cue["seconds"], s["end"] - s["start"])
                n = add(*video.CLOSED, "-ss", f"{s['start']:.2f}", "-t", f"{took:.2f}", "-f", "mov", "-i", str(film_clips.used(self.films.folder(self.id), clips[s["clip"]])))
                chain.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={-30 if s['line'] else -18}:TP=-3,aresample=48000,afade=t=in:d=0.2,afade=t=out:st={max(0.0, took - 0.3):.2f}:d=0.3,adelay={round(cue['at'] * 1000)}:all=1[c{n}]")
                others.append(f"[c{n}]")
        if self.body.get("sound"):
            file = self.films.service.file(self.body["sound"])
            n = add(*video.CLOSED, "-stream_loop", "-1", "-f", {"m4a": "mov"}.get(file["kind"], file["kind"]), "-i", str(self.films.service.path(file["id"])))
            level = -31 if voices else -16
            chain.append(f"[{n}:a]atrim=0:{self.length:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={level}:TP=-3,aresample=48000,afade=t=in:d=0.8,afade=t=out:st={max(0.0, self.length - 1.8):.2f}:d=1.8[music]")
            others.append("[music]")
        if voices:
            chain.append(f"{''.join(voices)}amix=inputs={len(voices)}:normalize=0:dropout_transition=0,apad,atrim=0:{self.length:.3f}[voice]")
        if others:
            chain.append(f"{''.join(others)}amix=inputs={len(others)}:normalize=0:dropout_transition=0,apad,atrim=0:{self.length:.3f}[low]")
        if voices and others:
            chain.append("[voice]asplit[say][key];[low][key]sidechaincompress=threshold=0.02:ratio=4:attack=60:release=500[under];[say][under]amix=inputs=2:normalize=0:dropout_transition=0[all]")
        last = "[all]" if voices and others else "[voice]" if voices else "[low]"
        raw, out = self.temp / "raw.wav", self.temp / "sound.wav"
        tool = [video.ffmpeg(), "-nostdin", "-y", "-hide_banner", "-threads", "1", "-filter_complex_threads", "1"]
        video.run([*tool, "-loglevel", "error", *given, "-filter_complex", ";".join(chain), "-map", last, "-c:a", "pcm_f32le", str(raw)], 300, stop=self.stop)
        _, said = video.run([*tool, "-i", str(raw), "-af", "ebur128=peak=true", "-f", "null", "-"], 120, stop=self.stop)
        found = re.search(r"\bI:\s+(-?[\d.]+) LUFS", said.rsplit("Summary:", 1)[-1])
        loud = float(found[1]) if found else -70.0
        gain = (VOICE_LUFS - loud if loud > -69 else 0.0) + self.gain
        # The limiter looks at four times as many points, so that no player meets a peak between two of them.
        top = 10 ** (TRUE_PEAK / 20)
        video.run([*tool, "-loglevel", "error", "-i", str(raw), "-af", f"volume={gain:.2f}dB,aresample=192000,alimiter=limit={top:.4f}:attack=4:release=60:level=disabled,aresample=48000", "-c:a", "pcm_s16le", str(out)], 120, stop=self.stop)
        return out

    # -- mending, once ------------------------------------------------------------------------------------------------
    def mend(self, found: list[dict[str, Any]]) -> list[str]:
        """Put right what can be put right without changing what the person made. Gives what was done, in words."""
        bad = {x["key"]: x for x in found if x["ok"] is False}
        did: list[str] = []
        again: set[int] = set()

        def scene_at(t: float) -> int:
            return next((i for i, c in enumerate(self.cues) if c["at"] <= t < c["at"] + c["seconds"]), len(self.cues) - 1)

        if {"private", "plays"} & set(bad):
            return []  # nothing we may decide
        if "frozen" in bad:
            i = scene_at(bad["frozen"]["at"] + 0.7)
            if self.scenes[i].get("clip") and not self.scenes[i].get("near"):
                self.scenes[i]["near"] = True
                again.add(i)
                did.append(f"Scene {i + 1} stood still, so the picture now comes slowly nearer.")
            elif not self.scenes[i].get("clip") and self.scenes[i]["zoom"] < 1.1:
                self.scenes[i]["zoom"] = 1.12
                again.add(i)
                did.append(f"Scene {i + 1} hardly moved, so it moves a little more.")
        if "black" in bad:
            i = scene_at(bad["black"]["at"] + 0.02)
            s, cue, until = self.scenes[i], self.cues[i], bad["black"].get("until") or 0
            skip = until - cue["at"]
            if s.get("clip") and bad["black"]["at"] - cue["at"] < 0.7 and 0 < skip < s["length"] - 1.0:
                s["start"], s["length"] = round(s["start"] + skip + 0.05, 3), round(s["length"] - skip - 0.05, 3)
                again.add(i)
                did.append(f"Scene {i + 1} began with {skip:.1f} seconds of black, so it now begins after them.")
        if {"loud", "peak", "sound"} & set(bad) and self.want["sound"]:
            value = bad.get("loud", {}).get("value")
            if value is not None:
                self.gain += VOICE_LUFS - value
            elif "peak" in bad:
                self.gain -= 1.0
            did.append("The sound was made again at the right loudness.")
        if not did:
            return []
        self.stage("mend")
        for i in again:
            (self.temp / f"scene{i}.mp4").unlink(missing_ok=True)
        if again:
            video.draw({"size": self.size, "scenes": self.scenes}, self.temp, said=self.progress, stop=self.stop)
        self.join()
        return did

    def _still(self, out: Path) -> None:
        """The picture for lists and for the player before it plays."""
        with contextlib.suppress(OutputError, RuntimeError, OSError):
            still = video.picture_at(out, min(1.0, self.length / 2))
            still.thumbnail((960, 960))
            still.save(self.films.folder(self.id) / "still.jpg", "JPEG", quality=88)


class _Glance(_Maker):
    """One scene as it will be at its end, for the page. The same code draws it that draws the film."""

    def __init__(self, films: Films, row: Mapping[str, Any], viewer: str, temp: Path, n: int) -> None:
        one = {**row, "body": {**row["body"], "scenes": [row["body"]["scenes"][n]]}}
        super().__init__(films, one, viewer, temp, lambda: False, trail._Nothing())
        self.begins = n

    def stage(self, name: str) -> None: ...

    def draw(self, out: Path) -> None:
        scene = self.body["scenes"][0]
        words, held = film_words.silent(scene["line"]) if scene["line"] else ([], 0.0)
        words = [{**w, "at": w["at"] + BEFORE_S, "until": w["until"] + BEFORE_S} for w in words]
        self.cues = [{"at": 0.0, "seconds": held + BEFORE_S + AFTER_S + 1.0, "lead": BEFORE_S, "held": held, "words": words, "file": ""}]
        self.length = self.cues[0]["seconds"]
        self.pictures()
        what = {"size": self.size, "scenes": self.scenes}
        planes = video._scene(what, 0, self.temp).last()
        if self.scenes[0]["captions"]:
            planes = film_draw.Words(what, self.scenes[0]).over(planes, self.scenes[0]["captions"][0]["until"] - 0.05)
        raw = self.temp / "look.yuv"
        raw.write_bytes(b"".join(p.tobytes() for p in planes))
        video.run([video.ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{self.size[0]}x{self.size[1]}", "-i", str(raw),
                   "-vf", "scale=iw*2/3:-2:in_color_matrix=bt709:in_range=tv:out_color_matrix=bt601:out_range=pc,format=yuvj420p", "-q:v", "4", "-frames:v", "1", "-f", "image2", str(self.temp / "look.jpg")], 60)  # fmt: skip
        os.replace(self.temp / "look.jpg", out)


# -- the films of the open company -----------------------------------------------------------------------------------------------------

_open: dict[str, Films] = {}


def current() -> Films:
    """Beside the files of whichever company is open now."""
    service = outputs.current()
    made = _open.get(str(service.root))
    if made is None or made.service is not service or not (made.root / "films.db").exists():
        made = _open[str(service.root)] = Films(service)
    return made


# -- what a helper may do ------------------------------------------------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = [
    outputs._tool(
        "make_film",
        "Make a short film with a spoken line for each picture, from slides that were made here. It starts and goes on by itself. Every figure in the lines must be on the slides, or it is refused. "
        "Leave lines empty to get true ones from the slides. Nothing is posted or sent.",
        {
            "file_id": {"type": "string", "description": "The slides. Empty is the newest."}, "story": {"type": "string", "enum": list(film_words.STORIES)}, "shape": {"type": "string", "enum": list(video.SHAPES)},
            "lines": {"type": "array", "items": {"type": "string"}, "description": "One short sentence for each scene, in order."}, "title": {"type": "string"},
        },
        [],
    ),
    outputs._tool("film_state", "How far a film is and what its check found, read from the record. Say a film is done only when this says so.", {"film_id": {"type": "string"}}, ["film_id"]),
]  # fmt: skip
TOOL_NAMES = frozenset(t["function"]["name"] for t in TOOLS)


def run_tool(name: str, args: Mapping[str, Any], who: str) -> str:
    """``who`` is the helper. In a private thread (``outputs.PRIVATE_TO``) the film is that person's alone."""
    viewer = outputs.PRIVATE_TO.get() or outputs.giver()
    try:
        films = current()
        if name == "film_state":
            return _told(films.view(re.sub(r"[^0-9a-f]", "", str(args.get("film_id") or ""))[:32], viewer))
        deck = str(args.get("file_id") or "") or next((f["id"] for f in films.service.files(400, viewer) if f["kind"] == "pptx" and f["picture"]), "")
        if not deck:
            return "DENIED: There are no slides yet. Make the slides first."
        film_id = films.new({**args, "deck": deck}, who, viewer, private=bool(outputs.PRIVATE_TO.get()))
        seen = films.view(film_id, viewer)
        link = f"#/films/{film_id}"
        if not seen["can_make"]:
            why = [*seen["problems"], *(f"Scene {i + 1}: {w}" for i, s in enumerate(seen["scene"]) for w in s["wrong"])]
            return f"NOT MADE. It is written and waits at {link} (id {film_id}). What stops it:\n- " + "\n- ".join(why)
        films.make(film_id, viewer, who)
        return f"Started, not finished: a film of about {seen['length']:.0f} seconds, at {link} (id {film_id}). {seen['speaks']['why']}{_ours(seen)} Ask film_state before you say that it is done."
    except OutputError as exc:
        return f"DENIED: {exc}" + "".join(f"\n- {r}" for r in exc.reasons)


def _ours(seen: Mapping[str, Any]) -> str:
    n = seen["for_us"]
    return f" Tell the person: scene {', '.join(map(str, n))} {'shows' if len(n) == 1 else 'show'} figures for their own people, such as deals, costs or debts, so this film is not for customers." if n else ""


def _told(seen: Mapping[str, Any]) -> str:
    state = {DRAFT: "written, not made", MAKING: "being made now", DONE: "done, it passed its check", HELD: "NOT done: it did not pass its check", FAILED: "FAILED", STOPPED: "stopped by the person", UNKNOWN: "NOT KNOWN"}[seen["state"]]
    lines = [f"{seen['title']}: {state}."]
    if seen["progress"]:
        lines.append(f"{seen['progress']['said']}.")
    lines += [f"- {x['title']}: {'yes' if x['ok'] else 'NOT LOOKED AT' if x['ok'] is None else 'NO'}. {x['said']}" for x in seen["check"]]
    if seen["file"]:
        lines.append(f"File: {seen['file']['name']} ({seen['file']['url']})")
    if note := _ours(seen).strip():
        lines.append(note)
    if seen["error"]:
        lines.append(seen["error"])
    return "\n".join(lines)
