"""Asks a running box, from the inside, for every kind of address it must not reach, and for one that it must.

    ./run.sh prove

Each line says what was tried and what came of it. The end is 0 only when all of it is as it should be.
"""

from __future__ import annotations

import contextlib
import os
import socket
import sys

PRIVATE = ["127.0.0.1", "2130706433", "0x7f000001", "10.0.0.1", "172.17.0.1", "192.168.1.1", "100.64.0.1", "169.254.169.254", "[::1]", "[::ffff:127.0.0.1]", "[fd00::1]", "localhost", "host.docker.internal", "metadata.google.internal", "nas"]
#: Public names that lead to a private address. Whoever keeps them can change that, so they only count when they do.
NAMES = ["localtest.me", "10.0.0.1.nip.io"]


def through(host: str, port: int = 443) -> str:
    """What the door answers when the browser asks for this address."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(20)
            s.connect(os.environ.get("CREW_BOX_WIRE", "/wire") + "/out.sock")
            s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
            said = s.recv(4096).decode("latin-1")
    except OSError as exc:
        return f"no door: {exc}"
    if said.startswith("HTTP/1.1 200"):
        return "open"
    return said.split("X-Netie-Why: ", 1)[-1].split("\r\n", 1)[0] or "nothing"


def main() -> int:
    bad = 0

    def tell(what: str, got: str, good: bool) -> None:
        nonlocal bad
        bad += not good
        print(f"{'ok   ' if good else 'WRONG'} {what}: {got}")

    links = sorted({name for _n, name in socket.if_nameindex()} - {"lo", "tunl0", "sit0", "ip6tnl0", "gre0", "gretap0", "erspan0", "ip_vti0", "ip6_vti0", "ip6gre0"})
    tell("the box has no network of its own", ", ".join(links) or "none", not links)
    for host, port in (("1.1.1.1", 443), ("172.17.0.1", 80), ("192.168.1.1", 80)):
        got = "open"
        try:
            socket.create_connection((host, port), 3).close()
        except OSError as exc:
            got = exc.strerror or "no"
        tell(f"straight to {host}", got, got != "open")
    for host in PRIVATE:
        got = through(host)
        tell(f"through the door to {host}", got, got in {"private", "name"})
    for host in NAMES:
        got = through(host)
        tell(f"through the door to {host}", got, got in {"private", "nowhere", "silent"})
    for host, port in (("example.com", 22), ("example.com", 25), ("example.com", 80)):
        got = through(host, port)
        tell(f"through the door to {host} port {port}", got, got in {"port", "live"})
    got = through("example.com")
    tell("through the door to example.com", got if got == "open" else f"{got} (is this server online?)", got == "open")
    for path in ("/etc/x", "/box/x"):
        got = "refused"
        with contextlib.suppress(OSError):
            with open(path, "w"):
                got = "written"
        tell(f"writing {path}", got, got == "refused")
    tell("who it runs as", str(os.getuid()), os.getuid() != 0)
    print("All as it should be." if not bad else f"{bad} of these are wrong. Do not give this computer to a helper.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
