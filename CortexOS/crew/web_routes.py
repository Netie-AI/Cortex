"""HTTP routes for the Online page: research, collecting, what went out, and the yes that lets something out. Customer mode only.

The yes is a press of a person on this page (``mail_routes.hand``), and no tool reaches it.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from CortexOS.crew import (
    activity,
    bots,
    docs_store,
    netie_loop,
    signin,
    web_collect,
    web_find,
    web_read,
    web_research,
    web_store,
)
from CortexOS.crew import llm as llm_mod
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_routes import person
from CortexOS.crew.web_store import By, Store, WebError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
MODEL_WAIT_S = 150


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except web_find.NeedsYes as exc:
        raise HTTPException(409, str(exc)) from exc
    except (WebError, DocError) as exc:
        raise HTTPException(exc.code, str(exc)) from exc


def _price(tokens_in: int, tokens_out: int) -> dict[str, str] | None:
    """With the price the company set in Activity. None set: tokens are shown and no money."""
    try:
        rows = activity.default_log().prices()["prices"]
        row = next((r for r in rows if r["model"] == "*"), None)
        if row is None:
            return None
        sum_ = (Decimal(row["in_per_million"]) * tokens_in + Decimal(row["out_per_million"]) * tokens_out) / 1_000_000
        return {"amount": f"{sum_:.4f}", "currency": str(row["currency"])}
    except (activity.ActivityError, InvalidOperation, KeyError):
        return None


def prepare(folder: Path) -> Store:
    return web_store.prepare(folder)


def put(store: Store) -> None:
    """Another company is opened: what runs for the old one waits, and what waited for this one goes on."""
    if web_store._CURRENT is not None and web_store._CURRENT is not store:
        web_research.rest()
        web_collect.rest()
    web_store.put(store)
    if bots.customer_mode():
        web_research.wake(store)
        web_collect.wake(store)


def build_web_router(crew: CrewApp, *, model: Callable[[str, str, int], web_research.Reply] | None = None) -> APIRouter:
    """``model`` is for tests. Without it the calls go where every other call of Crew goes."""
    aio: list[asyncio.AbstractEventLoop] = []

    async def ready(_request: Request) -> None:
        aio[:] = [asyncio.get_running_loop()]

    router = APIRouter(prefix="/crew/web", dependencies=[Depends(customer_gate), Depends(ready)])

    def ask_model(system: str, user: str, most: int) -> web_research.Reply:
        loop = next((x for x in (*aio, netie_loop.event_loop()) if x is not None and x.is_running()), None)
        if loop is None:
            raise WebError("No AI model is connected.", 503)
        try:
            route = llm_mod.resolve_route()
            call: Any = crew.runtime._llm(route.model, [{"role": "system", "content": system}, {"role": "user", "content": user}], api_base=route.api_base, max_tokens=most, timeout=crew.settings.llm_timeout_s)
            got: Any = asyncio.run_coroutine_threadsafe(call, loop).result(MODEL_WAIT_S)
        except (llm_mod.LLMError, TimeoutError) as exc:
            raise WebError("The AI model did not answer.", 502) from exc
        llm_mod.record_usage(got)
        return web_research.Reply(got.text, got.prompt_tokens, got.completion_tokens, got.cost_usd)

    def model_ready() -> bool:
        from CortexOS.crew.config import active_provider

        return model is not None or (getattr(crew, "runtime", None) is not None and active_provider() is not None)

    web_research.configure(web_research.Parts(model=model or ask_model, price=_price, model_ready=model_ready))
    put(prepare(crew.settings.data_dir))
    with_store = web_store.current
    threading.Thread(target=lambda: with_store().tidy(), daemon=True, name="web-tidy").start()

    def me() -> Any:
        return person()

    def mine(body: Mapping[str, Any]) -> By:
        """``only_me`` keeps it to the person who asks. With sign-in off there is only one."""
        here = me()
        if str(getattr(here, "role", "")) == "viewer":
            raise HTTPException(403, "You can read here. Ask the owner if you should be able to start something.")
        return By("person" if not signin.enabled() else here.name, here.id if body.get("only_me") is True and signin.enabled() else "")

    def may_change() -> str:
        here = me()
        if str(getattr(here, "role", "")) == "viewer":
            raise HTTPException(403, "You can read here. Ask the owner if you should be able to change something.")
        return str(here.id)

    # Plain functions from here: FastAPI runs them in threads.

    @router.get("/state")
    def state() -> dict[str, Any]:
        here = web_find.service()
        return {
            "search": {"ready": here is not None, "name": here.name if here else ""}, "model": model_ready(), "depths": web_research.DEPTHS, "most": web_collect.MOST, "every_s": web_read.GAP_S,
            "signin": signin.enabled(), "asks": with_store().asks(me().id), "kinds": web_find.KINDS,
        }  # fmt: skip

    @router.post("/look-again")
    def look_again() -> dict[str, Any]:
        """A key was just put in the vault: do not wait for the next minute."""
        web_find.look_again()
        return state()

    # -- research

    @router.get("/research")
    def researches(limit: int = 60, offset: int = 0) -> dict[str, Any]:
        return web_research.listing(me().id, limit, offset)

    @router.post("/research")
    def research(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return web_research.start(str(body.get("question") or ""), str(body.get("depth") or "normal"), mine(body))

    @router.get("/research/{job}")
    def one_research(job: str) -> dict[str, Any]:
        with _plain_errors():
            got = web_research.view(job, me().id)
            with_store().saw(job)
            return got

    @router.get("/research/{job}/words/{note}")
    def words(job: str, note: int) -> dict[str, Any]:
        with _plain_errors():
            return web_research.words_behind(job, note, me().id)

    @router.post("/research/{job}/stop")
    def stop_research(job: str) -> dict[str, Any]:
        with _plain_errors():
            web_research.stop(job, may_change())
            return web_research.view(job, me().id)

    @router.post("/research/{job}/go")
    def go_research(job: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            web_research.go_on(job, may_change(), wrap=body.get("wrap") is True)
            return web_research.view(job, me().id)

    @router.post("/research/{job}/doc")
    def to_docs(job: str) -> dict[str, Any]:
        """The report as a doc of the company. Once: a second press opens the same one."""
        with _plain_errors():
            may_change()
            v = web_research.view(job, me().id)
            if v["doc"]:
                try:
                    return {"doc": docs_store.current().get(v["doc"])["id"]}
                except DocError:
                    pass
            title, text = web_research.markdown(job, me().id)
            made = docs_store.current().new(title, me().name if signin.enabled() else "person", md=text)["id"]
            with_store().change(job, lambda b: b.update(doc=made))
            return {"doc": made}

    @router.delete("/research/{job}")
    def drop_research(job: str) -> dict[str, Any]:
        return _drop(job, "research")

    # -- collecting

    @router.get("/collect")
    def collects(limit: int = 60, offset: int = 0) -> dict[str, Any]:
        return web_collect.listing(me().id, limit, offset)

    @router.post("/collect")
    def collect(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return web_collect.start(str(body.get("start") or ""), str(body.get("what") or ""), web_find._whole(body.get("most")), mine(body))

    @router.get("/collect/{job}")
    def one_collect(job: str) -> dict[str, Any]:
        with _plain_errors():
            got = web_collect.view(job, me().id)
            with_store().saw(job)
            return got

    @router.get("/collect/{job}/csv")
    def table(job: str) -> Response:
        with _plain_errors():
            name, text = web_collect.as_csv(job, me().id)
        return Response(text.encode("utf-8"), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}", "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @router.post("/collect/{job}/stop")
    def stop_collect(job: str) -> dict[str, Any]:
        with _plain_errors():
            web_collect.stop(job, may_change())
            return web_collect.view(job, me().id)

    @router.post("/collect/{job}/go")
    def go_collect(job: str) -> dict[str, Any]:
        with _plain_errors():
            web_collect.go_on(job, may_change())
            return web_collect.view(job, me().id)

    @router.post("/collect/{job}/again")
    def again_collect(job: str) -> dict[str, Any]:
        with _plain_errors():
            web_collect.again(job, may_change())
            return web_collect.view(job, me().id)

    @router.delete("/collect/{job}")
    def drop_collect(job: str) -> dict[str, Any]:
        return _drop(job, "collect")

    def _drop(job: str, kind: str) -> dict[str, Any]:
        """What went out for it stays on the list of what went out."""
        with _plain_errors():
            row = with_store().job(job, may_change(), kind)
            (web_research if kind == "research" else web_collect).stop(job, me().id)
            with_store().drop_job(row["id"])
        return {"gone": True}

    # -- what went out, and what waits

    @router.get("/outs")
    def outs(before: int = 0, q: str = "", kind: str = "", limit: int = 60) -> dict[str, Any]:
        return with_store().outs(me().id, before=before, q=q.strip()[:100], kind=kind if kind in {"search", "page", "collect"} else "", limit=limit)

    @router.get("/pages/{page}")
    def kept(page: str) -> dict[str, Any]:
        with _plain_errors():
            return with_store().page(page, me().id)

    @router.get("/asks")
    def asks() -> list[dict[str, Any]]:
        return with_store().asks(me().id)

    @router.post("/asks/{ask_id}/answer")
    async def answer(ask_id: str, request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        from CortexOS.crew.mail_routes import hand

        yes = body.get("yes") is True
        if yes:
            hand(request)  # like Send: a press of this person on this page, and not while a helper moves the mouse
        with _plain_errors():
            viewer = may_change()
            got = with_store().answer(ask_id, viewer, yes, me().name)
            if got["job"]:
                kind = with_store().job(got["job"])["kind"]
                await asyncio.to_thread(web_research.answered if kind == "research" else web_collect.answered, got)
        if got["room"] and not got["job"]:
            await _tell(got)
        return got

    async def _tell(ask: Mapping[str, Any]) -> None:
        """The helper that asked goes on from there, as after any other answer. The words themselves are not said again."""
        runtime = getattr(crew, "runtime", None)
        if runtime is None or not crew.store.get_space(ask["room"]):
            return
        text = "Yes, that may go out. Do exactly that once more." if ask["state"] == "yes" else "No, that may not go out. Go on without it."
        try:
            await runtime.on_user_message(ask["room"], text, to_agent=runtime.ensure_manager(ask["room"]))
        except Exception:
            log.exception("web: the helper could not be told")

    return router
