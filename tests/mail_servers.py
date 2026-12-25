"""A mail server for tests: real IMAP and SMTP over real TLS, on this machine only, in this process.

    with MailHost() as host:
        host.box("ani@tembusu.example", "app-password").put("INBOX", raw)

It speaks the part of RFC 3501 and RFC 5321 that a mail program uses, and it can be told to go wrong at any step.
Nothing here can reach another machine: it only listens.
"""

from __future__ import annotations

import base64
import re
import socket
import socketserver
import ssl
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

NAMES = ("localhost", "mail.tembusu.example", "mail.other.example")


def certificates(folder: Path, names: tuple[str, ...] = NAMES) -> tuple[Path, Path]:
    """``(CA file, server file with its key)``, good for a day."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    def make(name: str, key: Any, by: Any, by_key: Any, *more: Any) -> Any:
        at = datetime.now(timezone.utc)
        b = x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])).issuer_name(by).public_key(key.public_key())
        b = b.serial_number(x509.random_serial_number()).not_valid_before(at - timedelta(hours=1)).not_valid_after(at + timedelta(days=1))
        for ext, critical in more:
            b = b.add_extension(ext, critical)
        return b.sign(by_key, hashes.SHA256())

    root_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA, one day")])
    usage = x509.KeyUsage(True, False, False, False, False, True, True, False, False)
    root = make("Test CA, one day", root_key, root_name, root_key, (x509.BasicConstraints(True, 0), True), (usage, True), (x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), False))
    leaf = make(names[0], key, root_name, root_key, (x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), False), (x509.BasicConstraints(False, None), True),
                (x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), False))  # fmt: skip
    pem = serialization.Encoding.PEM
    ca, server = folder / "ca.pem", folder / "server.pem"
    ca.write_bytes(root.public_bytes(pem))
    server.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + leaf.public_bytes(pem))
    return ca, server


@dataclass
class Folder:
    name: str
    flags: str = ""
    validity: int = 1
    next: int = 1
    mails: dict[int, list[Any]] = field(default_factory=dict)  # uid: [bytes, set of flags]

    def put(self, raw: bytes, seen: bool = False) -> int:
        uid = self.next
        self.next += 1
        self.mails[uid] = [raw, {"\\Seen"} if seen else set()]
        return uid


class Box:
    def __init__(self, user: str, password: str) -> None:
        self.user, self.password = user, password
        self.folders = {n: Folder(n, f) for n, f in (("INBOX", ""), ("Sent", "\\Sent"), ("Drafts", "\\Drafts"), ("Suppliers", ""), ("&XfJT0ZAB-", ""))}

    def put(self, folder: str, raw: bytes, seen: bool = False) -> int:
        return self.folders[folder].put(raw, seen)


class MailHost:
    """Both servers. ``wrong`` holds what is to go wrong now; ``got`` what SMTP took; ``log`` every command."""

    def __init__(self, names: tuple[str, ...] = NAMES) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ca, server = certificates(Path(self.tmp.name), names)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(server)
        self.boxes: dict[str, Box] = {}
        self.got: list[dict[str, Any]] = []
        self.log: list[str] = []
        self.wrong: dict[str, Any] = {}
        self.keeps_sent = False
        self.lock = threading.RLock()
        self.imap, self.smtp = self._serve(_ImapTalk, True), self._serve(_SmtpTalk, True)
        self.imap_plain, self.smtp_plain = self._serve(_ImapTalk, False), self._serve(_SmtpTalk, False)
        self.imap_port, self.smtp_port = self.imap.server_address[1], self.smtp.server_address[1]

    def _serve(self, talk: Any, safe: bool) -> Any:
        host = self

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads, allow_reuse_address = True, True

            def handle_error(self, *_a: Any) -> None:
                return  # a caller that hangs up is part of the tests

        class Handler(talk):  # type: ignore[misc, valid-type]
            def setup(self) -> None:
                self.host, self.safe = host, safe
                if safe:
                    self.request.settimeout(20)
                    self.request = host.context.wrap_socket(self.request, server_side=True)
                super().setup()

        made = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=made.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return made

    def box(self, user: str, password: str = "") -> Box:
        if user not in self.boxes:
            self.boxes[user] = Box(user, password)
        return self.boxes[user]

    def __enter__(self) -> MailHost:
        return self

    def __exit__(self, *_a: Any) -> None:
        ends = [threading.Thread(target=s.shutdown) for s in (self.imap, self.smtp, self.imap_plain, self.smtp_plain)]
        [t.start() for t in ends]
        [t.join() for t in ends]
        for s in (self.imap, self.smtp, self.imap_plain, self.smtp_plain):
            s.server_close()
        self.tmp.cleanup()


class _Talk(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True
    wbufsize = -1
    host: MailHost
    safe: bool

    def say(self, text: str | bytes) -> None:
        self.wfile.write((text.encode("latin-1") if isinstance(text, str) else text) + b"\r\n")
        self.wfile.flush()

    def upgrade(self) -> None:
        self.wfile.flush()
        self.request = self.host.context.wrap_socket(self.request, server_side=True)
        self.connection, self.safe = self.request, True
        self.rfile, self.wfile = self.request.makefile("rb"), self.request.makefile("wb")

    def hang_up(self) -> None:
        try:
            self.request.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\0\0\0\0\0\0\0")
            self.request.close()
        except OSError:
            pass
        raise ConnectionAbortedError


class _ImapTalk(_Talk):
    def handle(self) -> None:
        self.me: Box | None = None
        self.open: Folder | None = None
        if self.host.wrong.get("imap_silent"):
            time.sleep(self.host.wrong["imap_silent"])
            return
        self.say("* OK ready")
        while line := self.rfile.readline():
            tag, _, rest = line.decode("latin-1").rstrip("\r\n").partition(" ")
            word, _, args = rest.partition(" ")
            word = word.upper()
            self.host.log.append(f"IMAP {word} {args if word not in {'LOGIN', 'AUTHENTICATE'} else '...'}"[:200])
            if self.host.wrong.get("imap_drop") == word or self.host.wrong.get("imap_drop") == f"{word} {args.split(' ')[0]}":
                self.hang_up()
            if word == "LOGOUT":
                self.say("* BYE")
                self.say(f"{tag} OK bye")
                return
            with self.host.lock:
                self.command(tag, word, args)

    def command(self, tag: str, word: str, args: str) -> None:
        if word == "CAPABILITY":
            self.say("* CAPABILITY IMAP4rev1" + (" AUTH=PLAIN" if self.host.wrong.get("auth_plain") else "") + (" STARTTLS" if not self.safe and not self.host.wrong.get("no_starttls") else ""))
            self.say(f"{tag} OK done")
        elif word == "STARTTLS":
            self.say(f"{tag} OK go")
            self.upgrade()
        elif word in {"LOGIN", "AUTHENTICATE"}:
            if word == "LOGIN":
                user, password = [re.sub(r"\\(.)", r"\1", x.strip('"')) for x in re.findall(r'"(?:\\.|[^"])*"|\S+', args)]
            else:
                self.say("+ ")
                _, user, password = base64.b64decode(self.rfile.readline()).decode().split("\0")
            assert self.safe, "a password came in the clear"
            box = self.host.boxes.get(user)
            if box is None or box.password != password:
                self.say(f"{tag} NO [AUTHENTICATIONFAILED] bad {user} {password}")  # a careless server repeats it
                return
            self.me = box
            self.say(f"{tag} OK done")
        elif self.me is None:
            self.say(f"{tag} NO sign in first")
        elif word == "LIST":
            for f in self.me.folders.values():
                self.say(f'* LIST (\\HasNoChildren{" " + f.flags if f.flags else ""}) "/" "{f.name}"')
            self.say('* LIST (\\Noselect) "/" "Shared"')
            self.say(f"{tag} OK done")
        elif word in {"SELECT", "EXAMINE"}:
            self.open = self.me.folders.get(args.strip('"'))
            if self.open is None:
                self.say(f"{tag} NO no such folder")
                return
            self.say(f"* {len(self.open.mails)} EXISTS")
            self.say(f"* OK [UIDVALIDITY {self.open.validity}] ok")
            self.say(f"* OK [UIDNEXT {self.open.next}] ok")
            self.say(f"{tag} OK [READ-{'WRITE' if word == 'SELECT' else 'ONLY'}]")
        elif word == "APPEND":
            m = re.match(r'"([^"]+)".*\{(\d+)\}$', args)
            assert m
            self.say("+ go")
            raw = self.rfile.read(int(m[2]))
            self.rfile.readline()
            if self.host.wrong.get("no_append"):
                self.say(f"{tag} NO full")
                return
            self.me.put(m[1], raw, True)
            self.say(f"{tag} OK done")
        elif word == "UID" and self.open is not None:
            self.uid(tag, args)
        else:
            self.say(f"{tag} OK done")

    def uid(self, tag: str, args: str) -> None:
        assert self.open is not None
        what, _, rest = args.partition(" ")
        what = what.upper()
        if what == "SEARCH":
            found = list(self.open.mails)
            if m := re.search(r'HEADER Message-ID "<?([^">]+)>?"', rest, re.I):
                found = [u for u, (raw, _) in self.open.mails.items() if m[1].encode() in raw.split(b"\r\n\r\n")[0]]
            self.say("* SEARCH " + " ".join(map(str, found)))
        else:
            numbers, _, rest = rest.partition(" ")
            wanted: list[int] = []
            for part in numbers.split(","):
                a, _, b = part.partition(":")
                wanted += range(int(a), int(b or a) + 1)
            for n, uid in enumerate([u for u in wanted if u in self.open.mails], 1):
                raw, flags = self.open.mails[uid]
                if what == "STORE":
                    (flags.add if rest.startswith("+") else flags.discard)("\\Seen")
                    continue
                if m := re.search(r"BODY\.PEEK\[\]<0\.(\d+)>", rest):
                    if self.host.wrong.get("fetch_drop") and n >= self.host.wrong["fetch_drop"]:
                        self.hang_up()
                    part_ = raw[: int(m[1])]
                    self.wfile.write(f"* {n} FETCH (UID {uid} BODY[]<0> {{{len(part_)}}}\r\n".encode() + part_ + b")\r\n")
                else:
                    self.wfile.write(f"* {n} FETCH (UID {uid} FLAGS ({' '.join(flags)}) RFC822.SIZE {len(raw)})\r\n".encode())
        self.say(f"{tag} OK done")


class _SmtpTalk(_Talk):
    def handle(self) -> None:
        self.say("220 ready")
        user, sender, to = "", "", []
        while line := self.rfile.readline():
            text = line.decode("latin-1").rstrip("\r\n")
            word = text.split(" ")[0].upper()
            wrong = self.host.wrong
            self.host.log.append(f"SMTP {text if word != 'AUTH' else 'AUTH ...'}"[:200])
            if wrong.get("smtp_drop") == word:
                self.hang_up()
            if word == "EHLO":
                more = ([] if self.safe or wrong.get("no_starttls") else ["STARTTLS"]) + (["AUTH PLAIN"] if self.safe else []) + [f"SIZE {wrong.get('size', 50_000_000)}"]
                self.say("\r\n".join(["250-hello", *(f"250-{m}" for m in more[:-1]), f"250 {more[-1]}"]))
            elif word == "STARTTLS":
                self.say("220 go")
                self.upgrade()
            elif word == "AUTH":
                assert self.safe, "a password came in the clear"
                _, who, password = base64.b64decode(text.split(" ")[2]).decode().split("\0")
                box = self.host.boxes.get(who)
                ok = box is not None and box.password == password and not wrong.get("no_sending")
                user = who if ok else ""
                self.say("235 ok" if ok else f"535 bad {who} {password}")
            elif word == "MAIL":
                sender = text
                self.say("250 ok" if user else "530 sign in")
            elif word == "RCPT":
                bad = wrong.get("rcpt") and wrong["rcpt"] in text
                if not bad:
                    to.append(re.search(r"<([^>]*)>", text)[1])  # type: ignore[index]
                self.say("550 nobody by that name" if bad else "250 ok")
            elif word == "DATA":
                self.say("354 go")
                body = bytearray()
                while (row := self.rfile.readline()) not in {b".\r\n", b""}:
                    body += row[1:] if row.startswith(b".") else row
                    if wrong.get("smtp_drop") == "BODY":
                        self.hang_up()
                if row == b"":
                    return
                if wrong.get("refuse_body"):
                    self.say("554 we do not like it")
                    continue
                with self.host.lock:
                    self.host.got.append({"user": user, "from": sender, "to": to, "raw": bytes(body), "at": time.monotonic()})
                    if self.host.keeps_sent:
                        self.host.boxes[user].put("Sent", bytes(body), True)
                if event := wrong.get("hold_reply"):
                    event.wait(30)
                if wrong.get("smtp_drop") == "REPLY":
                    self.hang_up()
                self.say("250 taken")
                to = []
            elif word == "QUIT":
                self.say("221 bye")
                return
            else:
                self.say("250 ok")
