"""A file looked at in place and read into clean text, through the Files routes. DropConvert is a small stand-in."""

from __future__ import annotations

import io
import json
import threading
import time
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import (
    activity,
    company,
    docs_find,
    docs_read,
    docs_routes,
    docs_store,
    find_index,
    outputs,
)
from tests.crew_docs_dev import app

TOKEN = "stand-in-key"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc000000301010018dd8db00000000049454e44ae426082")


class Stand(ThreadingHTTPServer):
    """Answers like DropConvert 0.7.4: /api/health, and /api/convert with wait=1."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.asked: list[tuple[str, str, str]] = []  # (name, host header, key)
        self.answer: dict[str, Any] = {"ok": True, "warnings": [], "markdown": "# NAME\n\nReceipt 7781 from Kedai Maju\n\n| Item | RM |\n| --- | --- |\n| =1+1 | 152.30 |\n"}
        self.hold = threading.Event()
        self.hold.set()


class Handler(BaseHTTPRequestHandler):
    server: Stand

    def log_message(self, *_a: Any) -> None:
        pass

    def _send(self, code: int, body: Any) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self._send(200 if self.path == "/api/health" else 404, {"ok": True})

    def do_POST(self) -> None:
        url = urlsplit(self.path)
        name = parse_qs(url.query)["name"][0]
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.asked.append((name, self.headers["Host"], self.headers.get("X-DropConvert-Token", "")))
        self.server.hold.wait(20)
        if self.headers.get("X-DropConvert-Token") != TOKEN:
            return self._send(401, {"error": "no"})
        self._send(200, {**self.server.answer, "markdown": self.server.answer["markdown"].replace("NAME", name)})


@pytest.fixture()
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_CONVERT_URL", "CREW_CONVERT_TOKEN_FILE"):
        monkeypatch.delenv(name, raising=False)
    for module, attr in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT"), (docs_routes, "_KIT")):
        monkeypatch.setattr(module, attr, None)
    monkeypatch.setattr(docs_read, "_health", (0.0, "", ""))
    yield app(tmp_path)
    find_index.current().close()
    company.default_store().close()


@pytest.fixture()
def http(made: Any) -> TestClient:
    return TestClient(made, client=("127.0.0.1", 5000))


@pytest.fixture()
def stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Stand]:
    server = Stand()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    key = tmp_path / "convert-key"
    key.write_text(TOKEN + "\n", encoding="utf-8")
    monkeypatch.setenv("CREW_CONVERT_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("CREW_CONVERT_TOKEN_FILE", str(key))
    yield server
    server.hold.set()
    server.shutdown()
    server.server_close()


def _add(http: TestClient, name: str, data: bytes) -> str:
    got = http.post("/crew/docs/files", params={"filename": name}, content=data)
    assert got.status_code == 201, got.text
    return got.json()["id"]


def _view(http: TestClient, key: str) -> dict[str, Any]:
    got = http.get(f"/crew/docs/files/{key}/view")
    assert got.status_code == 200, got.text
    return got.json()


def _read(http: TestClient, key: str) -> dict[str, Any]:
    assert http.post(f"/crew/docs/files/{key}/text").status_code == 202
    end = time.monotonic() + 20
    while (now := http.get(f"/crew/docs/files/{key}/text").json())["state"] == "working":
        assert time.monotonic() < end
        time.sleep(0.02)
    return now


def _packed(parts: dict[str, str]) -> bytes:
    """A Word or PowerPoint file made by hand: the tests need no library that makes them."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as pack:
        for name, xml in parts.items():
            pack.writestr(name, xml)
    return out.getvalue()


def _docx() -> bytes:
    def p(text: str, style: str = "") -> str:
        kind = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f"<w:p>{kind}<w:r><w:t>{escape(text)}</w:t></w:r></w:p>"

    rows = "".join(f"<w:tr><w:tc>{p(a)}</w:tc><w:tc>{p(b)}</w:tc></w:tr>" for a, b in [("Item", "Price"), ("Pallet rack", "RM 900")])
    body = p("Quotation", "Heading1") + p("Write to aina@northgate.example about invoice 00123456. <script>alert(1)</script>")
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return _packed({"word/document.xml": f"<w:document {w}><w:body>{body}<w:tbl>{rows}</w:tbl>{p('After the table')}</w:body></w:document>"})


def _xlsx() -> bytes:
    from openpyxl import Workbook

    w = Workbook()
    w.active.append(["Month", "RM"])
    w.active.append(["2026-10", 18420])
    out = io.BytesIO()
    w.save(out)
    return out.getvalue()


def _pptx() -> bytes:
    ns = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    shapes = "".join(f"<p:sp><p:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:txBody></p:sp>" for t in ("Cold store plan", "Open in January"))
    return _packed({"ppt/presentation.xml": f"<p:presentation {ns}/>", "ppt/slides/slide1.xml": f"<p:sld {ns}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>"})


def _pdf(text: str = "Delivery order DO-1042") -> bytes:
    stream = f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET".encode()
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]  # fmt: skip
    out, at = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, body)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return bytes(out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref)


# -- never a page of ours ----------------------------------------------------


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("evil.html", b"<html><script>alert(1)</script><p>hello</p></html>"),
        ("evil.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"),
        ("evil.png", b"<html><script>alert(1)</script></html>"),  # a page called a picture
        ("evil.pdf", _pdf()),
    ],
)
def test_a_file_is_never_given_back_as_a_page(http: TestClient, name: str, data: bytes) -> None:
    key = _add(http, name, data)
    assert http.get(f"/crew/docs/files/{key}/raw").status_code == 415
    got = http.get(f"/crew/docs/files/{key[4:]}")
    assert got.headers["content-type"] == "application/octet-stream" and got.headers["content-disposition"].startswith("attachment")
    view = _view(http, key)
    assert "<script>alert" not in json.dumps(view.get("blocks", [])) or name != "evil.html"  # a page is read for its words only


def test_a_picture_comes_by_what_it_is_with_nothing_allowed_to_run(http: TestClient) -> None:
    key = _add(http, "photo.html", PNG)  # the name says a page, the bytes say a picture
    assert _view(http, key)["kind"] == "image"
    got = http.get(f"/crew/docs/files/{key}/raw")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-security-policy"] == "default-src 'none'; sandbox"


def test_a_pdf_page_is_drawn_here_into_a_picture(http: TestClient) -> None:
    pytest.importorskip("pypdfium2")
    key = _add(http, "order.pdf", _pdf())
    assert _view(http, key)["pages"] == 1
    got = http.get(f"/crew/docs/files/{key}/page/1")
    assert got.status_code == 200 and got.content.startswith(b"\x89PNG") and got.headers["content-security-policy"].endswith("sandbox")
    assert http.get(f"/crew/docs/files/{key}/page/2").status_code == 422


def test_a_pdf_that_cannot_be_drawn_is_shown_as_its_words(http: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docs_read, "pdf_pages", lambda _p: 0)
    view = _view(http, _add(http, "order.pdf", _pdf()))
    assert "DO-1042" in json.dumps(view["blocks"]) and "cannot be drawn" in view["why"]


# -- reading -----------------------------------------------------------------


def test_office_files_are_read_here_as_they_are(http: TestClient, stand: Stand) -> None:
    """DropConvert covers up addresses and numbers in Office files, so they are not sent to it."""
    key = _add(http, "quote.docx", _docx())
    said = json.dumps(_view(http, key)["blocks"])
    assert "aina@northgate.example" in said and "00123456" in said
    assert [b["k"] for b in _view(http, key)["blocks"]] == ["h1", "p", "table", "p"]  # the table stands where it was
    assert _read(http, key)["state"] == "done" and _read(http, key)["tables"] == 1
    assert "Cold store plan" in json.dumps(_view(http, _add(http, "plan.pptx", _pptx()))["blocks"])
    assert _view(http, _add(http, "sales.xlsx", _xlsx()))["sheets"][0]["rows"][1] == ["2026-10", "18420"]
    assert stand.asked == []


def test_the_converter_is_asked_the_right_way_and_the_words_are_found(http: TestClient, stand: Stand) -> None:
    key = _add(http, "receipt.png", PNG)
    got = _read(http, key)
    assert got["state"] == "done" and got["how"] == "converter" and got["tables"] == 1
    assert stand.asked == [("receipt.png", "127.0.0.1", TOKEN)]
    view = _view(http, key)
    assert view["clean"][0]["t"] == "Receipt 7781 from Kedai Maju"  # its own name line is left out
    assert [h["id"] for h in http.get("/crew/docs/find", params={"q": "Kedai Maju"}).json()["items"]] == [key]


def test_a_table_goes_through_the_same_look_first_step_and_no_cell_is_a_formula(http: TestClient, stand: Stand) -> None:
    from openpyxl import load_workbook

    key = _add(http, "receipt.png", PNG)
    assert http.get(f"/crew/docs/files/{key}/rows").status_code == 422
    _read(http, key)
    got = http.get(f"/crew/docs/files/{key}/rows")
    cell = load_workbook(io.BytesIO(got.content)).active["A2"]
    assert cell.value == "=1+1" and cell.data_type == "s"
    sheet = _add(http, "sales.xlsx", _xlsx())
    assert load_workbook(io.BytesIO(http.get(f"/crew/docs/files/{sheet}/rows").content)).active["B2"].value == 18420


def test_a_doc_is_made_from_the_clean_text_only_after_reading(http: TestClient) -> None:
    key = _add(http, "quote.docx", _docx())
    assert http.post(f"/crew/docs/files/{key}/doc").json()["detail"] == "Make it readable first."
    _read(http, key)
    doc = http.post(f"/crew/docs/files/{key}/doc").json()
    assert doc["title"] == "quote" and any(b["k"] == "table" for b in doc["blocks"])


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ({"ok": False, "warnings": ["Transcription failed: No module named 'torch'"], "markdown": "# NAME\n\n_No text could be extracted from this file._\n"}, "No words"),
        ({"ok": False, "warnings": ["OCR failed: cannot identify image"], "markdown": "# NAME\n\nrubbish that looks like text\n"}, "No words"),
        ({"ok": True, "warnings": [], "markdown": '<!-- dropconvert:pending file="x" -->\n'}, "No words"),
    ],
)
def test_a_failed_reading_never_looks_finished(http: TestClient, stand: Stand, answer: dict[str, Any], why: str) -> None:
    stand.answer = answer
    key = _add(http, "tone.png", PNG)
    got = _read(http, key)
    assert got["state"] == "failed" and why in got["why"]
    assert "clean" not in _view(http, key)
    assert http.post(f"/crew/docs/files/{key}/doc").status_code == 422
    stand.answer = {"ok": True, "warnings": [], "markdown": "# NAME\n\nnow it works\n"}
    assert _read(http, key)["state"] == "done"  # and it can be tried again


def test_without_the_converter_the_page_says_so_and_the_rest_works(http: TestClient) -> None:
    assert http.get("/crew/docs/files").json()["converter"] == "off"
    got = _read(http, _add(http, "receipt.png", PNG))
    assert got["state"] == "failed" and got["why"] == "A picture can only be read by the converter. The converter is not set up in this copy."
    pdf = _read(http, _add(http, "order.pdf", _pdf()))
    assert pdf["state"] == "done" and pdf["how"] == "netie" and "not set up" in pdf["notes"][0]


def test_a_converter_that_is_down_or_elsewhere(http: TestClient, stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    port = stand.server_address[1]
    monkeypatch.setenv("CREW_CONVERT_URL", "http://files.example.com:80")  # files never leave this computer
    assert docs_read.converter() == "off"
    stand.shutdown()
    stand.server_close()
    monkeypatch.setenv("CREW_CONVERT_URL", f"http://127.0.0.1:{port}")
    assert docs_read.converter() == "down"
    got = _read(http, _add(http, "receipt.png", PNG))
    assert got["state"] == "failed" and "not answering" in got["why"]
    assert _read(http, _add(http, "quote.docx", _docx()))["state"] == "done"


def test_a_long_reading_can_be_stopped_and_a_restart_does_not_leave_it_turning(http: TestClient, stand: Stand) -> None:
    stand.hold.clear()
    key = _add(http, "receipt.png", PNG)
    assert http.post(f"/crew/docs/files/{key}/text").json()["state"] == "working"
    assert http.delete(f"/crew/docs/files/{key}/text").status_code == 200
    stand.hold.set()
    time.sleep(0.3)
    assert http.get(f"/crew/docs/files/{key}/text").json()["state"] == ""  # the late answer was not kept
    stand.hold.clear()
    http.post(f"/crew/docs/files/{key}/text")
    held, docs_read._RUNNING = docs_read._RUNNING, set()  # as after a restart
    try:
        got = http.get(f"/crew/docs/files/{key}/text").json()
        assert got["state"] == "failed" and got["why"] == docs_read.STOPPED
    finally:
        docs_read._RUNNING = held


def test_a_file_deleted_while_it_is_read_stays_out_of_the_search(http: TestClient, stand: Stand) -> None:
    stand.hold.clear()
    key = _add(http, "receipt.png", PNG)
    http.post(f"/crew/docs/files/{key}/text")
    assert http.delete(f"/crew/docs/files/{key[4:]}").status_code == 200
    stand.hold.set()
    time.sleep(0.4)
    assert http.get("/crew/docs/find", params={"q": "Kedai Maju"}).json()["items"] == []
    for path in ("view", "raw", "text", "rows", "page/1"):
        assert http.get(f"/crew/docs/files/{key}/{path}").status_code == 404, path


def test_lines_that_mean_something_stay_lines(http: TestClient, stand: Stand) -> None:
    stand.answer = {"ok": True, "warnings": [], "markdown": "# NAME\n\n## Text found in images (OCR)\n\nRECEIPT 7781\nKedai Maju\nTotal RM 152.30\n"}
    key = _add(http, "receipt.png", PNG)
    _read(http, key)
    assert [b["t"] for b in _view(http, key)["clean"]] == ["Words found in pictures", "RECEIPT 7781", "Kedai Maju", "Total RM 152.30"]
    assert _view(http, _add(http, "list.txt", b"one\ntwo\n\nthree"))["blocks"] == [{"k": "p", "t": "one\ntwo"}, {"k": "p", "t": "three"}]


# -- bad files ---------------------------------------------------------------


def _bomb(part: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(part, b"<a>" + b" " * (40 * 1024 * 1024) + b"</a>")
    return out.getvalue()


def test_a_zip_bomb_of_another_kind_is_not_sent_to_the_converter(http: TestClient, stand: Stand) -> None:
    got = _read(http, _add(http, "letter.odt", _bomb("content.xml")))
    assert got["state"] == "failed" and "far larger" in got["why"] and stand.asked == []


@pytest.mark.parametrize(("name", "part"), [("big.docx", "word/document.xml"), ("big.pptx", "ppt/presentation.xml"), ("big.xlsx", "xl/workbook.xml")])
def test_a_zip_bomb_is_not_opened(http: TestClient, stand: Stand, name: str, part: str) -> None:
    key = _add(http, name, _bomb(part))
    assert "far larger" in _view(http, key)["why"]
    got = _read(http, key)
    assert got["state"] == "failed" and "far larger" in got["why"] and stand.asked == []


def test_a_picture_of_absurd_size_is_not_sent_to_the_converter(http: TestClient, stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docs_read, "MAX_PIXELS", 0)
    got = _read(http, _add(http, "huge.png", PNG))
    assert got["state"] == "failed" and "too large" in got["why"] and stand.asked == []


def test_odd_names_are_only_names(http: TestClient, tmp_path: Path) -> None:
    got = http.post("/crew/docs/files", params={"filename": "../../etc/\u202egnp.exe"}, content=b"x y z").json()
    assert got["name"] == "gnp.exe"
    odd = _add(http, "..\\\\a \"b\" <c>.txt", b"words here")
    assert _view(http, odd)["name"] == 'a "b" <c>.txt'
    assert http.get("/crew/docs/files/made-..%2F..%2Fx/view").status_code == 404
    assert http.get("/crew/docs/files/own-nothing/view").status_code == 404


def test_the_same_file_twice_is_said_and_kept_once(http: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    words = docs_find.words_in
    monkeypatch.setattr(docs_find, "words_in", lambda *a: (time.sleep(0.1), words(*a))[1])  # two sends overlap for sure
    first = http.post("/crew/docs/files", params={"filename": "photo.png"}, content=PNG).json()
    again = http.post("/crew/docs/files", params={"filename": "photo (1).png"}, content=PNG).json()
    assert again["again"] is True and again["id"] == first["id"] and again["name"] == "photo.png"
    with ThreadPoolExecutor(8) as pool:
        ids = set(pool.map(lambda n: http.post("/crew/docs/files", params={"filename": f"{n}.txt"}, content=b"same words").json()["id"], range(16)))
    assert len(ids) == 1
    assert len([f for f in http.get("/crew/docs/files").json()["files"] if f["origin"] == "added"]) == 2


def test_too_big_is_refused(http: TestClient) -> None:
    got = http.post("/crew/docs/files", params={"filename": "big.bin"}, content=b"0" * (30 * 1024 * 1024 + 1))
    assert got.status_code == 413 and "30 MB" in got.json()["detail"]


def test_the_mark_changes_when_a_file_arrives_or_is_read(http: TestClient) -> None:
    mark = lambda: http.get("/crew/docs/files/mark").json()["mark"]  # noqa: E731
    a = mark()
    key = _add(http, "note.txt", b"hello there")
    b = mark()
    _read(http, key)
    c = mark()
    http.delete(f"/crew/docs/files/{key[4:]}")
    assert len({a, b, c, mark()}) == 4


def test_a_made_file_can_be_looked_at_and_a_private_one_cannot(http: TestClient) -> None:
    service = outputs.current()
    shared = service._keep("csv", "Shared", b"a,b\n1,2\n", "person")["id"]
    token = outputs.PRIVATE_TO.set("farid")
    try:
        private = service._keep("csv", "Salaries", b"name,pay\nA,1\n", "person")["id"]
    finally:
        outputs.PRIVATE_TO.reset(token)
    assert _view(http, f"made-{shared}")["sheets"][0]["rows"] == [["a", "b"], ["1", "2"]]
    for path in ("view", "raw", "rows", "text"):
        assert http.get(f"/crew/docs/files/made-{private}/{path}").status_code == 404, path
    assert http.post(f"/crew/docs/files/made-{private}/text").status_code == 404


# -- who may -----------------------------------------------------------------

from tests.test_crew_signin import app as signed_app  # noqa: E402, F401
from tests.test_crew_signin import env, join, owner_of, visitor  # noqa: E402, F401


def test_signed_out_sees_nothing_and_a_viewer_only_looks(signed_app: Any) -> None:  # noqa: F811
    owner = owner_of(signed_app)
    key = owner.post("/crew/docs/files", params={"filename": "note.txt"}, content=b"private words").json()["id"]
    paths = [f"/crew/docs/files/{key}/{p}" for p in ("view", "raw", "text", "rows", "page/1")] + ["/crew/docs/files/mark", "/crew/docs/files"]
    stranger = visitor(signed_app)
    for path in paths:
        assert stranger.get(path).status_code == 401, path
    assert stranger.post(f"/crew/docs/files/{key}/text").status_code == 401
    viewer = join(signed_app, owner, "viewer", "Vee")
    assert viewer.get(f"/crew/docs/files/{key}/view").status_code == 403  # no files without the right to see money
    me = viewer.get("/crew/signin/me").json()["person"]["id"]
    assert owner.patch(f"/crew/signin/people/{me}", json={"money": True}).status_code == 200
    got = viewer.get(f"/crew/docs/files/{key}/view")
    assert got.status_code == 200 and got.json()["can_change"] is False
    for method, path in (("post", "text"), ("delete", "text"), ("post", "doc")):
        assert getattr(viewer, method)(f"/crew/docs/files/{key}/{path}").status_code == 403, path
