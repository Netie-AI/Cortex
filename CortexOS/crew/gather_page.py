"""Fetch one public web page, and never anything on a private network.

The name is looked up once for each hop, every address it gives must be public,
and the connection goes to the address that was checked, so a name that changes
its answer in between gains nothing. robots.txt is obeyed on every hop.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import threading
import time
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

AGENT = "NetieGather"
MAX_PAGE = 5 * 1024 * 1024
MAX_ROBOTS = 512 * 1024
MAX_HOPS = 5
TIME_LIMIT_S = 20.0
PORTS = {"http": 80, "https": 443}
KINDS = {
    "text/html": ".html", "application/xhtml+xml": ".html", "text/csv": ".csv", "application/json": ".json",
    "text/plain": ".txt", "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}


class PageError(ValueError):
    """One plain sentence for the person: why this page was not read."""


@dataclass
class Page:
    url: str
    name: str
    data: bytes


@dataclass
class _Reply:
    status: int
    location: str
    kind: str
    data: bytes


def is_public(raw: str) -> bool:
    ip = ipaddress.ip_address(raw.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is not None:
            return is_public(str(inner))
        # NAT64 and the old IPv4-compatible form carry an IPv4 address inside.
        if ip in ipaddress.ip_network("64:ff9b::/96") or int(ip) >> 32 == 0:
            return is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
        if ip.is_site_local or ip in ipaddress.ip_network("64:ff9b:1::/48"):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback)


def _resolve(host: str, port: int) -> list[str]:
    return [str(i[4][0]) for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def _dial(ip: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((ip, port), timeout=timeout)


def _split(url: str) -> tuple[str, str, int, str]:
    if len(url) > 2000 or any(ord(c) <= 32 or ord(c) == 127 for c in url) or "\\" in url:
        raise PageError("This is not a valid page address.")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        port = parts.port or PORTS.get(parts.scheme, 0)
        host = host if ":" in host else host.encode("idna").decode("ascii")
    except (ValueError, UnicodeError) as exc:
        raise PageError("This is not a valid page address.") from exc
    if parts.scheme not in PORTS:
        raise PageError("Only addresses that start with http:// or https:// can be read.")
    if not host or parts.username is not None or parts.password is not None:
        raise PageError("This is not a valid page address.")
    if port != PORTS[parts.scheme]:
        raise PageError("Only the normal web ports can be used.")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.scheme, host, port, "".join(c if ord(c) < 127 else _quote(c) for c in path)


def _quote(char: str) -> str:
    return "".join(f"%{b:02X}" for b in char.encode("utf-8"))


def checked_address(host: str, port: int) -> str:
    try:
        found = _resolve(host, port)
        public = bool(found) and all(is_public(ip) for ip in found)
    except (OSError, ValueError, UnicodeError) as exc:
        raise PageError("This address could not be found.") from exc
    if not public:
        # One private answer is enough to refuse: a mix is how a trap is built.
        raise PageError("This address is not on the public internet, so it was not opened.")
    return found[0]


class _Pinned(http.client.HTTPConnection):
    """Talks to the address that was checked. The name is used for TLS and Host only."""

    def __init__(self, scheme: str, host: str, port: int, ip: str, timeout: float) -> None:
        super().__init__(f"[{host}]" if ":" in host else host, port, timeout=timeout)
        self._scheme, self._name, self._ip = scheme, host, ip
        self.late = False
        self._wire: socket.socket | None = None  # http.client forgets the socket before the body is read

    def connect(self) -> None:
        self.sock = self._wire = _dial(self._ip, self.port, self.timeout or TIME_LIMIT_S)
        if self._scheme == "https":
            context = ssl.create_default_context()
            self.sock = context.wrap_socket(self.sock, server_hostname=self._name, do_handshake_on_connect=False)
            self._wire = self.sock
            self.sock.do_handshake()

    def cut(self) -> None:
        self.late = True
        sock = self._wire
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _get(url: str, end: float, limit: int) -> _Reply:
    scheme, host, port, path = _split(url)
    ip = checked_address(host, port)
    left = end - time.monotonic()
    if left <= 0:
        raise PageError("The page took too long to answer.")
    conn = _Pinned(scheme, host, port, ip, left)
    # A server can send one byte now and then for ever; the timer ends that.
    alarm = threading.Timer(left, conn.cut)
    alarm.daemon = True
    alarm.start()
    try:
        conn.request("GET", path, headers={"User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "identity", "Connection": "close"})
        reply = conn.getresponse()
        location = reply.getheader("location") or ""
        kind = (reply.getheader("content-type") or "").split(";")[0].strip().lower()
        if (reply.getheader("content-encoding") or "identity").lower() != "identity":
            raise PageError("The page was sent in a packed form that was not asked for, so it was not read.")
        data = bytearray()
        if reply.status == 200:
            while chunk := reply.read1(65536):
                data += chunk
                if len(data) > limit:
                    raise PageError(f"This page is larger than {limit // 1024} KB, so it was not read.")
                if time.monotonic() > end:
                    raise PageError("The page took too long to answer.")
            if conn.late:  # a cut looks like a normal end of the page
                raise PageError("The page took too long to answer.")
            if reply.length:  # the server promised more than it sent
                raise PageError("The page stopped part way, so it was not read.")
        return _Reply(reply.status, location, kind, bytes(data))
    except ssl.SSLError as exc:
        raise PageError("The page has no valid security certificate, so it was not opened.") from exc
    except (OSError, http.client.HTTPException) as exc:
        late = conn.late or time.monotonic() >= end - 0.05
        raise PageError("The page took too long to answer." if late else "The page could not be opened.") from exc
    finally:
        alarm.cancel()
        conn.close()


def _next(url: str, location: str) -> str:
    target = urljoin(url, location).split("#", 1)[0]
    if urlsplit(url).scheme == "https" and urlsplit(target).scheme != "https":
        raise PageError("The page sends its readers to an address that is not secure, so it was not followed.")
    return target


def _robots_allow(url: str, end: float) -> bool:
    parts = urlsplit(url)
    at = f"{parts.scheme}://{parts.netloc}/robots.txt"
    for _ in range(MAX_HOPS):
        reply = _get(at, end, MAX_ROBOTS)
        if reply.status in {301, 302, 303, 307, 308} and reply.location:
            at = _next(at, reply.location)
            continue
        if reply.status == 200:
            rules = urllib.robotparser.RobotFileParser()
            rules.parse(reply.data.decode("utf-8-sig", "replace").splitlines())
            return rules.can_fetch(AGENT, url)
        # No rules file means no rules. A refusal or a broken server means stay out.
        return 400 <= reply.status < 500 and reply.status not in {401, 403, 429}
    return False


def fetch(url: str, *, time_limit_s: float = TIME_LIMIT_S) -> Page:
    """One page as bytes. Raises ``PageError`` with one plain sentence."""
    end = time.monotonic() + time_limit_s
    at = (url or "").strip().split("#", 1)[0]
    allowed: set[str] = set()
    for _ in range(MAX_HOPS + 1):
        _split(at)
        if at not in allowed and not _robots_allow(at, end):
            raise PageError("This site asks programs not to read this page (robots.txt), so it was not read.")
        allowed.add(at)
        reply = _get(at, end, MAX_PAGE)
        if reply.status in {301, 302, 303, 307, 308} and reply.location:
            at = _next(at, reply.location)
            continue
        if reply.status != 200:
            raise PageError(f"The page answered with code {reply.status}, so there was nothing to read.")
        parts = urlsplit(at)
        last = parts.path.rstrip("/").rsplit("/", 1)[-1][:80]
        suffix = KINDS.get(reply.kind)
        if suffix is None and reply.kind not in {"", "application/octet-stream"}:
            raise PageError(f"This page is of a kind that cannot be read ({reply.kind[:60]}).")
        name = last or parts.hostname or "page"
        if suffix and not name.lower().endswith(suffix):
            name = (name.rsplit(".", 1)[0] if last else name) + suffix
        return Page(at, name, reply.data)
    raise PageError("The page sends its readers on too many times, so it was not read.")
