"""Talk to one mail server: read a mailbox, hand over one mail.

* Only the host the person typed, and only when every address it has is on the public internet, so the
  connect form cannot be used to reach machines inside the network. The address that was checked is the one dialled.
* A company's own mail server on its own network is refused too, until whoever runs this computer names it in
  ``CREW_MAIL_LAN_HOSTS`` (exact names, with commas). It is a setting of the computer, not of the page.
* Always encrypted and the certificate is always checked. ``CREW_MAIL_CA`` adds one certificate file for a
  company that signs its own. There is no switch that turns the check off.
* ``CREW_MAIL_TEST_HOSTS=1`` lets tests use a server on this machine. Never set it for a real company.

What a server says is not repeated for a sign-in, because it can hold what was sent to it.
"""

from __future__ import annotations

import base64
import imaplib
import ipaddress
import os
import re
import smtplib
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from CortexOS.crew import gather_page
from CortexOS.crew.mail_read import line

TEST_ENV = "CREW_MAIL_TEST_HOSTS"
LAN_ENV = "CREW_MAIL_LAN_HOSTS"
CA_ENV = "CREW_MAIL_CA"
IMAP_PORTS = {993, 143}
SMTP_PORTS = {465, 587}
WAIT_S = 20.0
SEND_WAIT_S = 120.0
CHECK_S = 45.0
READ_S = 900.0
MAX_LITERAL = 80 * 1024 * 1024
BATCH_BYTES = 8 * 1024 * 1024
_HOST = re.compile(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*")


class WireError(ValueError):
    """One plain sentence. ``kind``: host, answer, tls, password, dropped, refused, folder."""

    def __init__(self, text: str, kind: str = "answer") -> None:
        super().__init__(text)
        self.kind = kind


class Unknown(WireError):
    """The mail was handed over and no answer came. Nobody can say from here if it was sent."""

    def __init__(self) -> None:
        super().__init__("Not known if this was sent: the connection broke while the mail server was taking it.", "unknown")


@dataclass(frozen=True)
class Server:
    host: str
    port: int


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def lan_hosts() -> set[str]:
    return {h.strip().lower() for h in os.environ.get(LAN_ENV, "").split(",") if h.strip()}


def clean_host(value: Any) -> str:
    text = str(value or "").strip().rstrip(".").lower()
    try:
        text = str(ipaddress.ip_address(text.strip("[]")))
    except ValueError:
        try:
            text = text.encode("idna").decode("ascii")
        except UnicodeError:
            text = ""
        if not _HOST.fullmatch(text):
            raise WireError("Write only the name of the mail server, such as imap.example.com.", "host") from None
    return text


def check(host: Any, port: Any, ports: set[int], what: str) -> Server:
    """The place the person typed, as far as it can be judged without asking the network."""
    name = clean_host(host)
    try:
        number = int(port)
    except (TypeError, ValueError):
        number = 0
    if number not in ports and not (_on(TEST_ENV) and 1 <= number <= 65535):
        raise WireError(f"Use port {' or '.join(str(p) for p in sorted(ports, reverse=True))} for {what}.", "host")
    return Server(name, number)


def dial(server: Server) -> tuple[str, ...]:
    """The addresses to connect to, in turn. A name with even one inside address is refused."""
    try:
        found = gather_page._resolve(server.host, server.port)
    except (OSError, UnicodeError):
        found = []
    found = sorted(dict.fromkeys(found), key=lambda a: ":" in a)  # many places give out IPv6 names and have no way there
    if not found:
        raise WireError(f"{server.host} could not be found. Check how it is written.", "host")
    if _on(TEST_ENV) and all(ipaddress.ip_address(a.split("%")[0]).is_loopback for a in found):
        return tuple(found)
    try:
        if all(gather_page.is_public(a) for a in found):
            return tuple(found)
        if server.host in lan_hosts() and all(_inside(a) for a in found):
            return tuple(found)
    except ValueError:
        pass
    raise WireError(
        f"{server.host} is not on the public internet, so it was not contacted. If it is your company's own mail server, "
        "ask whoever runs this computer to add its name to CREW_MAIL_LAN_HOSTS.", "host"
    )


def _inside(raw: str) -> bool:
    ip = ipaddress.ip_address(raw.split("%")[0])
    return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved)


def _context() -> ssl.SSLContext:
    made = ssl.create_default_context()
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    extra = os.environ.get(CA_ENV, "").strip()
    if extra:
        try:
            made.load_verify_locations(cafile=extra)
        except (OSError, ssl.SSLError):
            raise WireError("The certificate file in CREW_MAIL_CA could not be read.", "tls") from None
    return made


@contextmanager
def _plain(server: Server) -> Iterator[None]:
    """Every way a connection fails, as one sentence. Never with what the server or the library said."""
    try:
        yield
    except WireError:
        raise
    except ssl.SSLCertVerificationError:
        raise WireError(f"The certificate of {server.host} is not right, so nothing was sent to it. Check the name of the server.", "tls") from None
    except ssl.SSLError:
        raise WireError(f"{server.host} did not agree on a safe connection. Check the port.", "tls") from None
    except TimeoutError:
        raise WireError(f"{server.host} did not answer in time.", "answer") from None
    except (imaplib.IMAP4.abort, smtplib.SMTPServerDisconnected, ConnectionError, EOFError):
        raise WireError(f"{server.host} closed the connection.", "dropped") from None
    except OSError:
        raise WireError(f"{server.host} could not be reached. Check the name, the port and the internet connection.", "answer") from None
    except (imaplib.IMAP4.error, smtplib.SMTPException, ValueError, IndexError, UnicodeError):
        raise WireError(f"{server.host} gave an answer that could not be read.", "answer") from None


class _Deadline:
    """A server that sends one letter a minute keeps every single wait short. This ends the whole visit."""

    def __init__(self, seconds: float, cut: Callable[[], None]) -> None:
        self.timer = threading.Timer(seconds, cut)
        self.timer.daemon = True
        self.timer.start()

    def end(self) -> None:
        self.timer.cancel()


def _cut(live: Sequence[socket.socket | None]) -> None:
    for sock in live:
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _dialled(addresses: Sequence[str], port: int, timeout: float | None, context: ssl.SSLContext | None, name: str, live: list[Any]) -> socket.socket:
    """Connected to an address that was checked: the first that answers. ``live`` has it from the first moment, so the clock can end it."""
    addresses = addresses[:4]
    end = time.monotonic() + (timeout or WAIT_S)
    for left, address in enumerate(addresses, 1 - len(addresses)):
        try:  # all of them together take no longer than one would
            sock = socket.create_connection((address, port), max(0.5, (end - time.monotonic()) / (1 - left)))
            sock.settimeout(timeout)
            break
        except OSError:
            if not left:
                raise
    live.append(sock)
    if context is None:
        return sock
    safe = context.wrap_socket(sock, server_hostname=name, do_handshake_on_connect=False)
    live.append(safe)
    safe.do_handshake()
    return safe


# -- reading ------------------------------------------------------------------------------------


class _Imap(imaplib.IMAP4):
    def __init__(self, server: Server, address: tuple[str, ...], wait: float, live: list[Any]) -> None:
        self._address, self._ctx, self._live = address, _context(), live
        self._first = server.port != 143
        super().__init__(server.host, server.port, wait)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        return _dialled(self._address, self.port, timeout, self._ctx if self._first else None, self.host, self._live)

    def read(self, size: int) -> bytes:
        if size > MAX_LITERAL:
            raise self.abort("too big")
        return super().read(size)


def _hint(host: str) -> str:
    if "gmail" in host or "google" in host:
        return " Gmail needs an app password: Google Account, Security, 2-Step Verification, App passwords."
    if any(h in host for h in ("outlook", "office365", "hotmail", "live.com")):
        return " Microsoft has switched passwords off for most mailboxes. If an app password is refused too, this mailbox cannot be connected yet."
    return " Many services need an app password in place of your normal one."


def _role(flags: str, name: str) -> str:
    low = flags.lower()
    for mark, role in (("\\sent", "sent"), ("\\drafts", "drafts"), ("\\junk", "junk"), ("\\trash", "trash"), ("\\all", "all"), ("\\archive", "archive"), ("\\flagged", "flagged"), ("\\important", "flagged")):
        if mark in low.split():
            return role
    last = re.split(r"[/.]", name)[-1].strip().lower()
    if name.upper() == "INBOX":
        return "inbox"
    names = {
        "sent": {"sent", "sent items", "sent messages", "sent mail", "\u5df2\u53d1\u9001", "\u5df2\u53d1\u9001\u90ae\u4ef6", "\u5df2\u50b3\u9001", "\u5bc4\u4ef6\u5099\u4efd", "terkirim", "dihantar", "item dihantar"},
        "drafts": {"drafts", "draft", "\u8349\u7a3f\u7bb1", "\u8349\u7a3f", "draf"},
        "junk": {"junk", "spam", "junk e-mail", "junk email", "bulk mail", "\u5783\u573e\u90ae\u4ef6", "\u5783\u573e\u90f5\u4ef6"},
        "trash": {"trash", "deleted items", "deleted messages", "bin", "\u5df2\u5220\u9664", "\u5df2\u5220\u9664\u90ae\u4ef6"},
        "archive": {"archive"},
    }
    return next((r for r, many in names.items() if last in many), "other")


def _folder_name(path: str) -> str:
    """IMAP writes folder names in letters of its own (RFC 3501, 5.1.3)."""

    def back(m: re.Match[str]) -> str:
        if not m[1]:
            return "&"
        raw = m[1].replace(",", "/")
        return base64.b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-16-be", "replace")

    try:
        return line(re.sub(r"&([^-]*)-", back, path), 200)
    except ValueError:
        return line(path, 200)


def _quoted(path: str) -> str:
    if any(ord(c) < 32 or ord(c) > 126 for c in path):
        raise WireError("That folder has a name that cannot be used.", "folder")
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


_LIST = re.compile(rb'\((?P<flags>[^)]*)\)\s+(?:"(?:\\.|[^"])*"|NIL)\s+(?P<name>.*)', re.S)


class Box:
    """One visit to one mailbox."""

    def __init__(self, server: Server, client: _Imap) -> None:
        self.server, self.client = server, client

    def folders(self) -> list[dict[str, str]]:
        with _plain(self.server):
            typ, rows = self.client.list()
            out = []
            for row in rows if typ == "OK" else []:
                blob = row[0] + b" " + row[1] if isinstance(row, tuple) else row
                if not isinstance(blob, bytes):
                    continue
                if isinstance(row, tuple):
                    found = _LIST.match(re.sub(rb"\{\d+\}\s*$", b"", row[0]) + b"X")
                    name = row[1]
                else:
                    found = _LIST.match(blob)
                    name = found["name"].strip() if found else b""
                    if name[:1] == b'"':
                        name = re.sub(rb"\\(.)", rb"\1", name[1:-1])
                if not found or not name:
                    continue
                path, flags = name.decode("latin-1"), found["flags"].decode("latin-1")
                if "\\noselect" in flags.lower() or "\\nonexistent" in flags.lower():
                    continue
                shown = _folder_name(path)
                out.append({"path": path, "name": shown, "role": _role(flags, shown)})
            return out[:500]

    def open(self, path: str, *, write: bool = False) -> int:
        """The folder's own number (UIDVALIDITY). When it changes, every number kept for it is void."""
        with _plain(self.server):
            typ, _ = self.client.select(_quoted(path), readonly=not write)
            if typ != "OK":
                raise WireError("That folder could not be opened.", "folder")
            _, data = self.client.response("UIDVALIDITY")
            return int(data[0]) if data and data[0] else 0

    def numbers(self, asked: str = "ALL") -> list[int]:
        with _plain(self.server):
            _, data = self.client.uid("SEARCH", asked)
            return sorted({int(n) for part in data if part for n in part.split() if n.isdigit()})

    def _fetch(self, numbers: Sequence[int], items: str) -> Iterator[tuple[int, bytes, bytes]]:
        """``(number, what was said about it, its bytes)``."""
        if not numbers:
            return
        _, data = self.client.uid("FETCH", _set(numbers), items)
        rows = list(data or [])
        for i, row in enumerate(rows):
            if isinstance(row, tuple):
                tail = rows[i + 1] if i + 1 < len(rows) and isinstance(rows[i + 1], bytes) else b""
                about, blob = row[0] + b" " + tail, row[1]
            elif isinstance(row, bytes) and b"UID " in row:
                about, blob = row, b""
                if i and isinstance(rows[i - 1], tuple):
                    continue
            else:
                continue
            found = re.search(rb"\bUID (\d+)", about)
            if found:
                yield int(found[1]), about, blob

    def about(self, numbers: Sequence[int]) -> dict[int, tuple[int, bool]]:
        """``{number: (size, seen)}``."""
        out = {}
        with _plain(self.server):
            for some in _some(numbers, 500):
                for n, about, _ in self._fetch(some, "(UID FLAGS RFC822.SIZE)"):
                    size = re.search(rb"RFC822\.SIZE (\d+)", about)
                    out[n] = (int(size[1]) if size else 0, b"\\seen" in about.lower())
        return out

    def mails(self, sizes: dict[int, int], most: int) -> Iterator[tuple[int, bytes]]:
        """The mails themselves, ``most`` bytes of each, without marking them read."""
        held: list[int] = []
        weight = 0
        for n in [*sizes, 0]:
            size = min(sizes.get(n, 0), most)
            if held and (n == 0 or weight + size > BATCH_BYTES or len(held) >= 100):
                with _plain(self.server):
                    yield from [(k, blob) for k, _, blob in self._fetch(held, f"(UID BODY.PEEK[]<0.{most}>)")]
                held, weight = [], 0
            if n:
                held.append(n)
                weight += size

    def find(self, mid: str) -> list[int]:
        """Where a mail with this Message-ID is, in the open folder."""
        safe = re.sub(r'[\\"\r\n]', "", mid)
        return self.numbers(f'HEADER Message-ID "<{safe}>"')

    def put(self, path: str, raw: bytes) -> None:
        with _plain(self.server):
            typ, _ = self.client.append(_quoted(path), "\\Seen", imaplib.Time2Internaldate(time.time()), raw)
            if typ != "OK":
                raise WireError("The mail server did not keep a copy in Sent.", "folder")

    def seen(self, numbers: Sequence[int], seen: bool = True) -> None:
        with _plain(self.server):
            self.client.uid("STORE", _set(numbers), "+FLAGS.SILENT" if seen else "-FLAGS.SILENT", "(\\Seen)")


def _some(numbers: Sequence[int], many: int) -> Iterator[Sequence[int]]:
    for i in range(0, len(numbers), many):
        yield numbers[i : i + many]


def _set(numbers: Sequence[int]) -> str:
    """1,2,3,7 as 1:3,7. A list of 5,000 numbers can be longer than a server reads."""
    out: list[str] = []
    todo = sorted(set(numbers))
    start = last = todo[0]
    for n in [*todo[1:], None]:
        if n is not None and n == last + 1:
            last = n
            continue
        out.append(str(start) if start == last else f"{start}:{last}")
        if n is not None:
            start = last = n
    return ",".join(out)


@contextmanager
def mailbox(server: Server, user: str, password: str, *, seconds: float = READ_S) -> Iterator[Box]:
    client: _Imap | None = None
    live: list[Any] = []
    clock = _Deadline(seconds, lambda: _cut(live))
    try:
        with _plain(server):
            client = _Imap(server, dial(server), WAIT_S, live)
            if server.port == 143:
                if "STARTTLS" not in client.capabilities:
                    raise WireError(f"{server.host} offers no safe connection on port 143, so no password was sent. Try 993.", "tls")
                client.starttls(client._ctx)
                live.append(client.sock)
            _login(client, server, user, password)
        yield Box(server, client)
    finally:
        clock.end()
        if client is not None:
            try:
                client.logout()
            except Exception:  # noqa: BLE001 - leaving is best effort
                _cut(live)


def _login(client: _Imap, server: Server, user: str, password: str) -> None:
    try:
        if password.isascii() and user.isascii() and "AUTH=PLAIN" not in client.capabilities:
            client.login(user, password)
        else:
            client.authenticate("PLAIN", lambda _: f"\0{user}\0{password}".encode())
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        raise WireError(f"{server.host} did not accept this address and password.{_hint(server.host)}", "password") from None


# -- sending --------------------------------------------------------------------------------------


class _Smtp(smtplib.SMTP):
    def __init__(self, server: Server, address: tuple[str, ...], wait: float, live: list[Any]) -> None:
        self._address, self._ctx, self._first, self._live = address, _context(), server.port != 587, live
        super().__init__(server.host, server.port, local_hostname="[127.0.0.1]", timeout=wait)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return _dialled(self._address, port, timeout, self._ctx if self._first else None, host, self._live)

    def enter(self, user: str, password: str) -> None:
        """The library signs in with plain letters only. A password may have any."""
        if user.isascii() and password.isascii():
            self.login(user, password)
            return
        code, said = self.docmd("AUTH", "PLAIN " + base64.b64encode(f"\0{user}\0{password}".encode()).decode())
        if code != 235:
            raise smtplib.SMTPAuthenticationError(code, said)


@contextmanager
def _post(server: Server, user: str, password: str, seconds: float) -> Iterator[_Smtp]:
    client: _Smtp | None = None
    live: list[Any] = []
    clock = _Deadline(seconds, lambda: _cut(live))
    try:
        with _plain(server):
            client = _Smtp(server, dial(server), WAIT_S, live)
            client.ehlo()
            if server.port == 587:
                if not client.has_extn("starttls"):
                    raise WireError(f"{server.host} offers no safe connection on port 587, so no password was sent. Try 465.", "tls")
                client.starttls(context=client._ctx)
                live.append(client.sock)
                client.ehlo()
            try:
                client.enter(user, password)
            except smtplib.SMTPAuthenticationError:
                raise WireError(f"{server.host} did not accept this address and password for sending.{_hint(server.host)}", "password") from None
            except smtplib.SMTPNotSupportedError:
                raise WireError(f"{server.host} has no sign-in for sending, so it cannot be used.", "refused") from None
        yield client
    finally:
        clock.end()
        if client is not None:
            try:
                client.close()
            except OSError:
                pass


def can_send(server: Server, user: str, password: str) -> None:
    """Sign in and leave. Nothing is sent."""
    with _post(server, user, password, CHECK_S) as client, _plain(server):
        client.noop()


def _no(server: Server, code: int, said: Any) -> WireError:
    words = said.decode("utf-8", "replace") if isinstance(said, bytes) else str(said or "")
    return WireError(f'Not sent. {server.host} refused it ({code}): "{line(words, 160)}"', "refused")


def send(server: Server, user: str, password: str, raw: bytes, sender: str, to: Sequence[str], handing_over: Callable[[], None]) -> None:
    """Hand over one mail, once. Returns when the server said it has it.

    :class:`WireError` means it was certainly not sent. :class:`Unknown` means nobody can tell from here.
    ``handing_over`` is called, and must have written it down, before the first byte that could lead to a sent mail.
    """
    with _post(server, user, password, SEND_WAIT_S * 3) as client:
        with _plain(server):
            most = client.esmtp_features.get("size", "")
            if most.isdigit() and 0 < int(most) < len(raw):
                raise WireError(f"Not sent. It is {len(raw) / 1048576:.0f} MB and {server.host} takes at most {int(most) // 1048576} MB. Send a link, or smaller files.", "refused")
            code, said = client.mail(sender)
            if code != 250:
                raise _no(server, code, said)
            refused = []
            for one in to:
                code, said = client.rcpt(one)
                if code not in {250, 251}:
                    refused.append(one)
            if refused:  # nobody gets it, so it can be put right and sent whole
                client.rset()
                raise WireError(f"Not sent to anyone. {server.host} does not accept {', '.join(refused[:5])}.", "refused")
            code, said = client.docmd("DATA")
            if code != 354:
                raise _no(server, code, said)
        handing_over()
        try:
            if client.sock is not None:
                client.sock.settimeout(SEND_WAIT_S)
            client.send(re.sub(rb"(?m)^\.", b"..", raw) + (b"" if raw.endswith(b"\r\n") else b"\r\n") + b".\r\n")
            code, said = client.getreply()
        except (OSError, smtplib.SMTPException, ValueError):
            raise Unknown() from None
        if not 200 <= code < 300:
            if code < 0:
                raise Unknown()
            raise _no(server, code, said)
        try:
            client.docmd("QUIT")
        except (OSError, smtplib.SMTPException):
            pass
