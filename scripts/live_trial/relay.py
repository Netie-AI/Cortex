"""The trial app has no network at all. This carries one thing across: the model, over a unix socket.

``out``: beside the exam lane, listens on the socket and connects to 127.0.0.1:8120.
``in``: inside the trial's network, listens on 127.0.0.1:8120, connects to the socket, and answers
as a small made-up DMS on 18972 so that figure pages have something to read.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

SOCK = "/share/model.sock"


def pump(a: socket.socket, b: socket.socket) -> None:
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def serve(listener: socket.socket, dial) -> None:
    listener.listen(64)
    while True:
        here, _ = listener.accept()
        there = dial()
        for pair in ((here, there), (there, here)):
            threading.Thread(target=pump, args=pair, daemon=True).start()


def main() -> None:
    if sys.argv[1] == "out":
        Path(SOCK).unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(SOCK)
        os.chmod(SOCK, 0o666)
        serve(listener, lambda: socket.create_connection(("127.0.0.1", 8120)))
    else:
        sys.path[:0] = ["/sim", "/sim/scripts/crew_eval"]
        import company

        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 18972), company._Dms).serve_forever, daemon=True).start()
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 8120))

        def dial() -> socket.socket:
            s = socket.socket(socket.AF_UNIX)
            s.connect(SOCK)
            return s

        serve(listener, dial)


if __name__ == "__main__":
    main()
