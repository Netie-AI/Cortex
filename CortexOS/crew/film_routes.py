"""HTTP routes for films, prefix ``/crew/film``. Customer mode only.

Every route asks first whether the one who asks may know of the film: to anybody else a private film does not exist.
Nothing here sends or posts. ``/draft`` puts a finished film in a mail draft because a person pressed for it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import (
    ask_model,
    film,
    film_clips,
    film_voice,
    film_words,
    film_write,
    outputs,
    signin,
    video,
)
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.outputs_routes import _plain_errors

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
_PLAIN = {"cache-control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"}
#: How often the film of the day is looked for.
LOOK_S = 600.0


def _person() -> Any:
    from CortexOS.crew.netie_routes import person

    return person()


_body = json_with_words("story", "shape", "kind", "voice", "lang", "deck", "room", "day", "title")


def build_film_router(crew: CrewApp, *, daily: bool = False, model: ask_model.Model | None = None) -> APIRouter:
    """Include it after the outputs router: films lie beside the company's files. ``daily`` makes the film of the day by itself. ``model`` is for tests."""
    loop = ask_model.Loop()
    router = APIRouter(prefix="/crew/film", dependencies=[Depends(customer_gate), Depends(loop)])
    here = film.current

    def seen(film_id: str) -> dict[str, Any]:
        return here().view(film_id, _person().id)

    @router.get("")
    @router.get("/", include_in_schema=False)
    def films(limit: int = 60, offset: int = 0) -> dict[str, Any]:
        with _plain_errors():
            return {**here().list(_person().id, limit, offset), "voices": film_voice.state(), "can_draw": _can_draw(), "many": signin.enabled()}

    @router.get("/shapes")
    def shapes() -> dict[str, Any]:
        """What a person may choose from."""
        return {
            "stories": [{"id": k, "name": v["name"], "about": v["about"], "from": v["from"], "beats": [b[0] for b in v["beats"]]} for k, v in film_words.STORIES.items()],
            "shapes": list(video.SHAPES), "languages": film_words.LANGUAGES, "speeds": list(film.SPEEDS), "takes": film_clips.TAKES, "most_seconds": film.MOST_S,
        }  # fmt: skip

    @router.get("/decks")
    def decks() -> dict[str, Any]:
        """Slides made here that a film can be made of, the newest first, with what each slide is good for."""
        with _plain_errors():
            who = _person().id
            out = []
            for file in here().service.files(1000, who):
                if file["kind"] != "pptx" or not file["picture"]:
                    continue
                spec = here().service.spec(file["id"])
                out.append({**file, "slides": film_words.usable(spec), "picks": film_words.suggested(spec)})
                if len(out) == 40:
                    break
            return {"items": out}

    @router.get("/voices/{voice}/sample")
    def sample(voice: str) -> FileResponse:
        """The voice reads one fixed sentence. Made once, then kept."""
        with _plain_errors():
            if voice not in film_voice.OFFERED:
                raise outputs.OutputError("There is no voice with that name.", status=404)
            folder = here().root / "samples"
            folder.mkdir(exist_ok=True)
            try:
                line = film_voice.read(film_voice.SAMPLE, voice)
                with film._voices:
                    made = film_voice.speak([line], voice, folder)
            except film_voice.VoiceError as exc:
                raise outputs.OutputError(str(exc), status=503) from exc
            return FileResponse(folder / made[0]["file"], media_type="audio/wav", headers=_PLAIN)

    @router.get("/series")
    def series() -> dict[str, Any]:
        return {"days": here().series()}

    @router.put("/series")
    def set_series(body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        with _plain_errors():
            days = body.get("days")
            return {"days": here().set_series(days if isinstance(days, list) else [], _person().name)}

    @router.post("")
    def new(body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            made = here().new(body, who.name, who.id, private=body.get("private") is True or _private_room(crew, str(body.get("room") or "")), model=model or ask_model.model_of(crew, loop, film_write.WAIT_S))
            return here().view(made, who.id)

    @router.get("/{film_id}")
    def read(film_id: str) -> dict[str, Any]:
        with _plain_errors():
            return seen(film_id)

    @router.patch("/{film_id}")
    def change(film_id: str, body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        with _plain_errors():
            here().change(film_id, body.get("version"), body, _person().id)
            return seen(film_id)

    @router.delete("/{film_id}")
    def forget(film_id: str) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            here().forget(film_id, who.id, who.name)
            return {"id": film_id}

    @router.post("/{film_id}/clip")
    async def clip(film_id: str, request: Request, filename: str = "") -> dict[str, Any]:
        """One clip or picture as the raw body. It goes to the disk as it comes, never through memory as a whole."""
        with _plain_errors():
            who = _person()
            came = await run_in_threadpool(here().arriving, film_id, who.id)
            try:
                async for piece in request.stream():
                    if piece:
                        await run_in_threadpool(came.write, piece)
            except BaseException:
                came.drop()
                raise
            made = await run_in_threadpool(here().add_clip, film_id, came, filename, who.id)
            return {"clip": made["id"], **await run_in_threadpool(here().view, film_id, who.id)}

    @router.delete("/{film_id}/clips/{clip_id}")
    def drop_clip(film_id: str, clip_id: str) -> dict[str, Any]:
        with _plain_errors():
            here().drop_clip(film_id, clip_id, _person().id)
            return seen(film_id)

    @router.get("/{film_id}/clips/{clip_id}")
    def show_clip(film_id: str, clip_id: str, small: bool = False) -> FileResponse:
        with _plain_errors():
            path = here().clip(film_id, clip_id, _person().id, small=small)
            return FileResponse(path, media_type="video/mp4" if path.suffix == ".mp4" else "image/jpeg", headers=_PLAIN)

    @router.get("/{film_id}/hear/{n}")
    def hear(film_id: str, n: int) -> FileResponse:
        """One line in the voice of this film."""
        with _plain_errors():
            return FileResponse(here().hear(film_id, n, _person().id), media_type="audio/wav", headers=_PLAIN)

    @router.get("/{film_id}/look/{n}")
    def look(film_id: str, n: int) -> FileResponse:
        """One scene as it will be at its end, drawn by the same code as the film."""
        with _plain_errors():
            return FileResponse(here().glance(film_id, n, _person().id), media_type="image/jpeg", headers=_PLAIN)

    @router.post("/{film_id}/make")
    def make(film_id: str) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            here().make(film_id, who.id, who.name)
            return seen(film_id)

    @router.post("/{film_id}/stop")
    def stop(film_id: str) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            here().stop(film_id, who.id, who.name)
            return seen(film_id)

    @router.post("/{film_id}/accept")
    def accept(film_id: str, body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        """The person looked at it and says that a dark or a still stretch is meant."""
        with _plain_errors():
            who = _person()
            here().accept(film_id, str(body.get("key") or ""), who.id, who.name)
            return seen(film_id)

    @router.post("/{film_id}/draft")
    def draft(film_id: str, body: dict[str, Any] = Depends(_body)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            link, _, note = here().in_draft(film_id, who.id, who.name, seen_by_all=body.get("seen_by_all") is True, goes_out=body.get("goes_out") is True).partition("|")
            return {"link": link, "note": note}

    @router.get("/{film_id}/film")
    def held(film_id: str) -> FileResponse:
        """A film that did not pass, to look at on its page. It is no file of the company."""
        with _plain_errors():
            return FileResponse(here().held(film_id, _person().id), media_type="video/mp4", headers=_PLAIN)

    @router.get("/{film_id}/still")
    def still(film_id: str, save: bool = False) -> FileResponse:
        with _plain_errors():
            path = here().still(film_id, _person().id)
            name = {"content-disposition": outputs.disposition(f"{seen(film_id)['title']}.jpg")} if save else {}
            return FileResponse(path, media_type="image/jpeg", headers={**_PLAIN, **name})

    if daily:
        threading.Thread(target=_every_day, args=(threading.Event(),), daemon=True, name="film-of-the-day").start()
    return router


def _can_draw() -> str:
    try:
        video.ffmpeg()
    except outputs.OutputError as exc:
        return str(exc)
    return ""


def _private_room(crew: CrewApp, room: str) -> bool:
    """Asked for in somebody's own thread. Somebody else's thread is no place for a film of mine."""
    from CortexOS.crew import bots
    from CortexOS.crew.netie_brain import COMPANY_ROOM
    from CortexOS.crew.netie_routes import may_know

    if not room or not signin.enabled():
        return False
    if not may_know(crew.store, room):
        raise HTTPException(404, "There is no chat with that id.")
    return bots.BotStore(crew.store).room_of(room) not in {"", COMPANY_ROOM}


def _every_day(end: threading.Event) -> None:
    while not end.wait(LOOK_S):
        with contextlib.suppress(asyncio.CancelledError):
            try:
                film.current().due()
            except Exception:  # noqa: BLE001 - tomorrow is another day; the reason is for whoever runs the server
                log.exception("film: the film of the day was not made")
