"""HTTP routes for links, prefix ``/crew/links``. Customer mode only. Nothing here changes anything.

One page asks once for all its chips: ``POST /page`` takes the refs and the texts that are on it and gives every face and every place
where a text names a thing. It is a POST because a page's words do not belong in an address; ``signin.ASKS`` lets a viewer use it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from CortexOS.crew import links, links_about, links_text
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

_WIDE = re.compile("[\U00010000-\U0010ffff]")


def _own(request: Request) -> list[str]:
    """The names this app is reached by, as this browser knows them. An address with another one is somebody else's."""
    said = [request.headers.get("host", ""), urlsplit(request.headers.get("origin", "")).netloc, request.headers.get("x-forwarded-host", "").split(",")[-1].strip()]
    return [h.lower() for h in said if h]


def _in_page(text: str, found: list[links.Found]) -> list[links.Found]:
    """A page counts two for a sign outside the first 65,536, such as an emoji. The places are given as it counts."""
    if not _WIDE.search(text):
        return found
    wide = [m.start() for m in _WIDE.finditer(text)]

    def at(n: int) -> int:
        return n + sum(1 for w in wide if w < n)

    return [{**f, "a": at(f["a"]), "b": at(f["b"])} for f in found]


def build_links_router(crew: CrewApp, *, figures: Callable[[], Mapping[str, Any] | None] | None = None, gathered: Callable[[], Any] | None = None) -> APIRouter:
    links.configure(crew, figures=figures, gathered=gathered)
    router = APIRouter(prefix="/crew/links", dependencies=[Depends(customer_gate)])

    def me() -> Person:
        return person()

    def ref_of(ref: str) -> str:
        if not links_text.split(ref)[0]:
            raise HTTPException(422, "That does not name a thing of this app.")
        return ref

    @router.post("/page")
    def page(request: Request, body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        refs, given = body.get("refs") or [], body.get("texts") or []
        if not isinstance(refs, list) or not isinstance(given, list) or len(refs) > links.MAX_REFS or len(given) > links.MAX_TEXTS:
            raise HTTPException(422, f"Please send at most {links.MAX_REFS} things and {links.MAX_TEXTS} texts at once.")
        texts, outside = [], []
        for one in given:
            if not isinstance(one, dict) or not isinstance(one.get("t"), str):
                raise HTTPException(422, "Each text is an object with 't'.")
            texts.append(one["t"])
            outside.append(bool(one.get("outside", False)))
        found, faces = links.found_many(texts, who, outside=outside, own=_own(request), more=[r for r in refs if isinstance(r, str)])
        return {"faces": faces, "found": [_in_page(t, f) for t, f in zip(texts, found, strict=True)]}

    @router.get("/about")
    def about(ref: str, who: Person = Depends(me)) -> dict[str, Any]:
        return links_about.about(ref_of(ref), who)

    @router.get("/back")
    def back(ref: str, after: int = 0, lists: int = 1, who: Person = Depends(me)) -> dict[str, Any]:
        """``lists=0``: without the tasks, deals, people and notes that belong to it, for a page that lists them itself."""
        return links.back(ref_of(ref), who, after=min(max(after, 0), 400), lists=bool(lists))

    @router.get("/pick")
    def pick(q: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        """What ``@`` offers in any field."""
        return {"items": links.offered(q, who, figures=True)}

    return router
