"""The only way out of a box, and the only way in.

The box itself has no network at all (``--network none``). Beside it stands this small program in a container of its
own. The two share a folder with two sockets: ``out.sock`` (the browser's requests go out here) and ``in.sock`` (Crew's
requests come in there). So whatever happens inside the box, the only thing it can reach is this file.

Out: an HTTP proxy that opens public web addresses and nothing else. A name is looked up here, every address it gives
must be public, and the connection goes to the very address that was checked, so a name that changes its answer
between the check and the use gains nothing. Each redirect is a new request and is checked again.

In: bytes are handed on to the box, with TLS when a certificate is given. The box asks for the token.

Nothing in here can be switched off from outside. ``Door(names=...)`` lets a test point a name at a test server; there
is no setting, argument or file that reaches it.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import re
import socket
import ssl
import sys
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HEAD = 64 * 1024
MOST_OPEN = 256
DIAL_S = 8.0
IDLE_S = 300.0
LARGEST_UP = 60 * 1024 * 1024

#: Why an address was not opened, in words for a person.
WHY = {
    "private": "This address is inside a private network, so the computer may not open it.",
    "name": "This is not a name on the public internet, so the computer may not open it.",
    "port": "Only the normal web ports can be opened.",
    "nowhere": "This address could not be found.",
    "silent": "The website did not answer.",
    "live": "A page wanted a live connection. Those are shut on this computer, because nobody could check what is sent over one.",
    "odd": "That was not a request this computer can send.",
    "full": "Too many connections are open at once.",
}

#: Public by their number, but not for us: they answer with keys of the cloud a server runs in.
NEVER = {"168.63.129.16", "169.254.169.254", "100.100.100.200", "192.0.0.192", "fd00:ec2::254"}
#: Names that only mean something inside a house, a company or a cloud.
INSIDE = (
    "localhost", "local", "internal", "intranet", "lan", "home", "corp", "private", "arpa", "ts.net", "test", "invalid", "example", "onion", "alt", "docker", "svc", "cluster",
)  # fmt: skip


def is_public(raw: str) -> bool:
    """Whether a number is an address on the public internet. In doubt it is not."""
    try:
        ip = ipaddress.ip_address(raw.split("%", 1)[0].strip("[]"))
    except ValueError:
        return False
    if str(ip) in NEVER:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and (ip in ipaddress.ip_network("64:ff9b::/96") or int(ip) >> 32 == 0):
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
        if ip not in ipaddress.ip_network("2000::/3"):
            return False
        # An address that carries its own IPv4 in the last part (ISATAP) can be a way round the check.
        if (int(ip) >> 32) & 0xFFFFFFFF in (0x00005EFE, 0x02005EFE):
            return is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_private)


def number_of(host: str) -> str | None:
    """A host written as a number in any way a computer reads it: ``2130706433``, ``0x7f.1``, ``017700000001``."""
    if ":" in host:
        try:
            return str(ipaddress.ip_address(host.split("%", 1)[0]))
        except ValueError:
            return None
    if re.fullmatch(r"(?:0x[0-9a-f]*|\d+)(?:\.(?:0x[0-9a-f]*|\d+)){0,3}\.?", host, re.I):
        try:
            return socket.inet_ntoa(socket.inet_aton(host.rstrip(".")))
        except OSError:
            return "0.0.0.0"  # it looks like a number and is none: never a name
    return None


def clean_host(raw: str) -> str:
    """One spelling: small letters, no brackets, no dot at the end, other alphabets as they are looked up."""
    host = raw.strip().strip("[]").rstrip(".").lower()
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii").lower()  # also turns full-width digits and dots into plain ones
        except UnicodeError:
            return ""
    return host.rstrip(".")


def refuse_host(raw: str, shut: Iterable[Any] = ()) -> str:
    """What can be said about a host before anybody is asked about it. A key of ``WHY``, or nothing."""
    host = clean_host(raw)
    if not host or len(host) > 253 or re.search(r"[^a-z0-9.:_%-]", host):
        return "odd"
    if (number := number_of(host)) is not None:
        return "" if is_public(number) and not _shut(number, shut) else "private"
    if ":" in host:
        return "odd"
    if "." not in host or host.rpartition(".")[2].isdigit() or any(host == n or host.endswith("." + n) for n in INSIDE):
        return "name"
    return ""


def _shut(number: str, shut: Iterable[Any]) -> bool:
    ip = ipaddress.ip_address(number.split("%", 1)[0])
    inner = getattr(ip, "ipv4_mapped", None) or ip
    return any(inner in net for net in shut if net.version == inner.version)


def networks(text: str) -> list[Any]:
    """More addresses this door never opens, such as the server's own: ``CREW_BOX_ALSO_SHUT=203.0.113.9,2001:db8::/32``."""
    return [ipaddress.ip_network(part.strip(), strict=False) for part in re.split(r"[\s,]+", text or "") if part.strip()]


class Refused(Exception):
    def __init__(self, why: str) -> None:
        super().__init__(WHY.get(why, why))
        self.why = why


class Door:
    """``names`` is for tests only: ``{"shop.test:80": ("127.0.0.1", 4001)}``. ``lookup`` too."""

    def __init__(self, *, shut: Iterable[Any] = (), names: Mapping[str, tuple[str, int]] | None = None, lookup: Callable[[str, int], Awaitable[list[str]]] | None = None) -> None:
        self.shut, self.names, self.lookup = list(shut), dict(names or {}), lookup or self._lookup
        self.open = 0
        self.refused: list[tuple[float, str, str]] = []  # when, host, why

    # -- the check

    @staticmethod
    async def _lookup(host: str, port: int) -> list[str]:
        got = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), DIAL_S)
        return [str(i[4][0]) for i in got]

    async def addresses(self, host: str, port: int) -> list[str]:
        """Where ``host`` is, every one of them public. One private answer is enough to refuse all: a mix is how a trap is built."""
        if why := refuse_host(host, self.shut):
            raise Refused(why)
        host = clean_host(host)
        try:
            found = await self.lookup(host, port)
        except (OSError, UnicodeError, asyncio.TimeoutError) as exc:
            raise Refused("nowhere") from exc
        if not found:
            raise Refused("nowhere")
        if not all(is_public(ip) and not _shut(ip, self.shut) for ip in found):
            raise Refused("private")
        return sorted(dict.fromkeys(found), key=lambda ip: ":" in ip)

    async def dial(self, host: str, port: int, scheme_port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        known = self.names.get(f"{clean_host(host)}:{port}")
        if known:
            return await asyncio.open_connection(*known, limit=HEAD)
        if why := refuse_host(host, self.shut):
            raise Refused(why)
        if port != scheme_port:
            raise Refused("port")
        for ip in (await self.addresses(host, port))[:4]:
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port, limit=HEAD), DIAL_S)
            except (OSError, asyncio.TimeoutError):
                continue
            there = str((writer.get_extra_info("peername") or ("",))[0])
            if not is_public(there) or _shut(there, self.shut):
                writer.close()
                raise Refused("private")
            return reader, writer
        raise Refused("silent")

    # -- one connection of the browser

    async def out(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        host = ""
        self.open += 1
        try:
            if self.open > MOST_OPEN:
                raise Refused("full")
            first, head = await _head(reader)
            method, target, _version = first
            if method == "CONNECT":
                host, port = _host_port(target, 443)
                await self._tunnel(host, port, reader, writer)
            else:
                parts = urlsplit(target)
                host = parts.hostname or ""
                if parts.scheme != "http" or not host or parts.username is not None:
                    raise Refused("odd")
                await self._plain(method, parts, head, reader, writer)
        except Refused as exc:
            self.refused = [*self.refused[-200:], (time.time(), host, exc.why)]
            body = WHY.get(exc.why, "").encode()
            with contextlib.suppress(OSError):
                writer.write(b"HTTP/1.1 403 Not opened\r\nX-Netie-Why: " + exc.why.encode() + b"\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                await writer.drain()
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            pass
        finally:
            self.open -= 1
            writer.close()

    async def _tunnel(self, host: str, port: int, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if port == 80:  # a browser asks for a tunnel to port 80 only for ws://
            raise Refused("live")
        up_reader, up = await self.dial(host, port, 443)
        try:
            writer.write(b"HTTP/1.1 200 Go\r\n\r\n")
            await writer.drain()
            hello = await asyncio.wait_for(_client_hello(reader), 30)
            if "h2" not in alpn(hello):  # wss:// is the one thing a browser opens without offering HTTP/2
                self.refused = [*self.refused[-200:], (time.time(), host, "live")]
                return
            up.write(hello)
            await _both(reader, writer, up_reader, up)
        finally:
            up.close()

    async def _plain(self, method: str, parts: Any, head: list[tuple[str, str]], reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One request without TLS, one answer, and the connection ends: the next request is checked anew."""
        said = {k.lower(): v for k, v in head}
        if "upgrade" in said:
            raise Refused("live")
        size = said.get("content-length") or "0"
        if said.get("transfer-encoding") or not size.isdigit() or int(size) > LARGEST_UP:
            raise Refused("odd")  # a browser names the length of what it sends. Said before a word goes out
        up_reader, up = await self.dial(parts.hostname, parts.port or 80, 80)
        try:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            keep = [(k, v) for k, v in head if k.lower() not in {"connection", "proxy-connection", "keep-alive", "proxy-authorization", "te", "trailer"}]
            up.write(f"{method} {path} HTTP/1.1\r\n".encode("latin-1") + b"".join(f"{k}: {v}\r\n".encode("latin-1") for k, v in keep) + b"Connection: close\r\n\r\n")
            left = int(size)
            while left > 0:
                piece = await asyncio.wait_for(reader.read(min(left, 65536)), IDLE_S)
                if not piece:
                    return
                left -= len(piece)
                up.write(piece)
                await up.drain()
            status, answer = await _head(up_reader)
            writer.write(" ".join(status).encode("latin-1") + b"\r\n" + b"".join(f"{k}: {v}\r\n".encode("latin-1") for k, v in answer if k.lower() not in {"connection", "keep-alive", "proxy-connection", "upgrade"}) + b"Connection: close\r\n\r\n")
            await _pump(up_reader, writer)
        finally:
            up.close()

    # -- Crew's way in

    async def into(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, box: str) -> None:
        self.open += 1
        try:
            if self.open > MOST_OPEN:
                return
            box_reader, box_writer = await asyncio.open_unix_connection(box)
            try:
                await _both(reader, writer, box_reader, box_writer)
            finally:
                box_writer.close()
        except (OSError, ssl.SSLError):
            with contextlib.suppress(OSError):
                writer.write(b"HTTP/1.1 503 The computer is starting\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        finally:
            self.open -= 1
            writer.close()


# -- reading


async def _head(reader: asyncio.StreamReader) -> tuple[tuple[str, str, str], list[tuple[str, str]]]:
    raw = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)).decode("latin-1")
    first, *lines = raw[:-4].split("\r\n")
    parts = first.split(" ", 2)
    if len(parts) < 2:
        raise Refused("odd")
    out = []
    for line in lines:
        key, colon, value = line.partition(":")
        if not colon or key != key.strip() or not key:
            raise Refused("odd")
        out.append((key, value.strip()))
    return (parts[0], parts[1], parts[2] if len(parts) > 2 else ""), out


def _host_port(target: str, usual: int) -> tuple[str, int]:
    host, colon, port = target.rpartition(":")
    if not colon or port.endswith("]"):
        return target, usual
    if not port.isdigit():
        raise Refused("odd")
    return host, int(port)


async def _client_hello(reader: asyncio.StreamReader) -> bytes:
    """The first words of TLS, whole. Anything else is not a browser opening a website."""
    raw, body = b"", b""
    while True:
        top = await reader.readexactly(5)
        size = int.from_bytes(top[3:5], "big")
        if top[0] != 22 or size > 16640 or len(raw) > 65536:
            raise Refused("odd")
        piece = await reader.readexactly(size)
        raw, body = raw + top + piece, body + piece
        if len(body) >= 4 and len(body) >= 4 + int.from_bytes(body[1:4], "big"):
            return raw


def alpn(hello: bytes) -> list[str]:
    """The kinds of talk a browser offers when it opens a connection."""
    body, at = b"", 0
    while at + 5 <= len(hello):
        size = int.from_bytes(hello[at + 3 : at + 5], "big")
        body += hello[at + 5 : at + 5 + size]
        at += 5 + size
    try:
        at = 4 + 2 + 32
        at += 1 + body[at]
        at += 2 + int.from_bytes(body[at : at + 2], "big")
        at += 1 + body[at]
        end = at + 2 + int.from_bytes(body[at : at + 2], "big")
        at += 2
        while at + 4 <= end:
            kind, size = int.from_bytes(body[at : at + 2], "big"), int.from_bytes(body[at + 2 : at + 4], "big")
            if kind == 16:
                names, p, out = body[at + 6 : at + 4 + size], 0, []
                while p < len(names):
                    out.append(names[p + 1 : p + 1 + names[p]].decode("latin-1"))
                    p += 1 + names[p]
                return out
            at += 4 + size
    except IndexError:
        pass
    return []


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while piece := await asyncio.wait_for(reader.read(65536), IDLE_S):
        writer.write(piece)
        await writer.drain()
    if writer.can_write_eof():
        with contextlib.suppress(OSError):
            writer.write_eof()


async def _both(a: asyncio.StreamReader, a_out: asyncio.StreamWriter, b: asyncio.StreamReader, b_out: asyncio.StreamWriter) -> None:
    one, two = asyncio.create_task(_pump(a, b_out)), asyncio.create_task(_pump(b, a_out))
    try:
        await two  # when the far side is done the talk is over
    except (OSError, asyncio.TimeoutError, ssl.SSLError):
        pass
    finally:
        one.cancel()
        with contextlib.suppress(asyncio.CancelledError, OSError, asyncio.TimeoutError, ssl.SSLError):
            await one


# -- running it


async def serve(folder: Path, port: int, door: Door, *, host: str = "0.0.0.0", cert: str = "", key: str = "") -> None:
    way_out = folder / "out.sock"
    way_out.unlink(missing_ok=True)
    context = None
    if cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
    old = os.umask(0o077)
    try:
        outside = await asyncio.start_unix_server(door.out, str(way_out), limit=HEAD)
    finally:
        os.umask(old)
    inside = await asyncio.start_server(lambda r, w: door.into(r, w, str(folder / "in.sock")), host, port, ssl=context, limit=HEAD)
    print(f"The door is open on port {port}{' with TLS' if cert else ''}.", flush=True)
    async with outside, inside:
        await asyncio.gather(outside.serve_forever(), inside.serve_forever())


def main() -> int:
    env = os.environ
    folder = Path(env.get("CREW_BOX_WIRE") or "/wire")
    if not folder.is_dir():
        print(f"There is no folder {folder} to share with the box.", file=sys.stderr)
        return 2
    try:
        shut = networks(env.get("CREW_BOX_ALSO_SHUT", ""))
    except ValueError as exc:
        print(f"CREW_BOX_ALSO_SHUT is not a list of addresses: {exc}", file=sys.stderr)
        return 2
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(folder, int(env.get("CREW_BOX_PORT") or 8700), Door(shut=shut), cert=env.get("CREW_BOX_CERT", ""), key=env.get("CREW_BOX_CERT_KEY", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
