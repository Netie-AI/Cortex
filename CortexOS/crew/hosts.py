"""Which names this copy answers to. Customer mode only.

A web page somewhere else can point its own name at this computer (DNS rebinding). The browser then
takes our pages for that site's own, and the same-origin checks pass. The name it asked for is still in
the ``Host`` header, so a name that is not ours gets 421 and nothing else.

Answered without a setting: this computer, private and tailnet addresses, names under ``ts.net``, and names
without a dot (``netie-core``, a computer name): no public name server can give those out. Any other name
goes in ``CREW_HOSTS``, with commas: ``netie.example.com, *.corp.example``. A proxy in front passes on the
name the person typed (Caddy does by default), so it needs no setting of its own.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from CortexOS.crew import bots

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)

HOSTS_ENV = "CREW_HOSTS"
OURS = ("localhost", "*.localhost", "*.ts.net", "*.trycloudflare.com")
TAILNET = ipaddress.ip_network("100.64.0.0/10")
SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
ELSEWHERE = "Another web page asked for this change, so nothing was done. Do it in Netie itself."
NOT_OURS = "This is not a name Netie answers to. Use the address you were given, or ask whoever set Netie up to allow this name."


def name_of(host: str) -> str:
    """The name in a Host header, without its port."""
    host = host.strip().lower()
    if host.startswith("["):
        name, _, port = host[1:].partition("]")
        return name if not port or (port[0] == ":" and port[1:].isdigit()) else ""
    return (host.rsplit(":", 1)[0] if host.count(":") == 1 else host).removesuffix(".")


def _fits(name: str, pattern: str) -> bool:
    return name.endswith(pattern[1:]) and len(name) > len(pattern) - 1 if pattern.startswith("*.") else name == pattern


def allowed(host: str) -> bool:
    name = name_of(host)
    if not name or any(c in name for c in " /\\@,?#%"):
        return False
    more = [name_of(p) for p in os.environ.get(HOSTS_ENV, "").replace(";", ",").split(",") if p.strip()]
    if any(_fits(name, p) for p in (*OURS, *more)):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return "." not in name and ":" not in name
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_private or address.is_link_local or address in TAILNET


def from_elsewhere(headers: Mapping[bytes, bytes]) -> bool:
    """Whether a page of another site sent this. A program that is not a browser says neither of the two headers."""
    origin = headers.get(b"origin", b"").decode("latin-1")
    if origin == "null":  # a page that hides where it comes from
        return True
    where = headers.get(b"sec-fetch-site", b"").decode("latin-1")
    if where:
        return where not in {"same-origin", "none"}
    return bool(origin) and name_of(urlsplit(origin).netloc) != name_of(headers.get(b"host", b"").decode("latin-1"))


class Hosts:
    """The outermost check, and no change is taken from another site's page: before sign-in, before any route, also for the page files."""

    def __init__(self, app: ASGIApp) -> None:
        self.app, self.told = app, set[str]()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and bots.customer_mode():
            asked = [v.decode("latin-1") for k, v in scope.get("headers") or [] if k == b"host"]
            # No Host at all is an old health check, never a browser.
            if len(asked) > 1 or (asked and not allowed(asked[0])):
                from starlette.responses import JSONResponse

                name = "".join(c if c.isprintable() else "?" for c in asked[0][:120])
                if name not in self.told and len(self.told) < 50:
                    self.told.add(name)
                    log.warning("refused a request for the name %s; if it is yours, add it to %s", name, HOSTS_ENV)
                await JSONResponse({"detail": NOT_OURS}, status_code=421)(scope, receive, send)
                return
            if scope["method"] not in SAFE and from_elsewhere(dict(scope.get("headers") or [])):
                from starlette.responses import JSONResponse

                await JSONResponse({"detail": ELSEWHERE}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
