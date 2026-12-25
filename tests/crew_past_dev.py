"""Past work and the north star on their own, with the real stores and a made-up company.

    python -m tests.crew_past_dev --port 18796 [--empty] [--many 5000]

Until the pages are joined to the app, this puts them in the rail by itself. Every name and figure is invented.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import struct
import tempfile
import zipfile
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from tests.crew_docs_dev import CSP, TYPES, UI

FIGURES = {
    "read_at": "2026-12-21T08:00:00+00:00", "currency": "MYR",
    "tiles": [
        {"id": "sales_by_month", "title": "Sales by month", "kind": "series", "status": "ok", "columns": ["month", "sales_rm"], "row_count": 3, "as_of": "2026-12-21",
         "rows": [{"month": "2026-09", "sales_rm": "171000.00"}, {"month": "2026-10", "sales_rm": "184200.00"}, {"month": "2026-11", "sales_rm": "203950.40"}]},
    ],
}  # fmt: skip


def word(paragraphs: Iterable[str | list[list[str]]], modified: str = "") -> bytes:
    """A small Word file. ``# text`` is a heading, a list of rows is a table."""
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
    out = []
    for p in paragraphs:
        if isinstance(p, list):
            out.append("<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{esc(c)}</w:t></w:r></w:p></w:tc>" for c in r) + "</w:tr>" for r in p) + "</w:tbl>")
        elif p.startswith("# "):
            out.append(f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{esc(p[2:])}</w:t></w:r></w:p>')
        else:
            out.append(f'<w:p><w:r><w:t xml:space="preserve">{esc(p)}</w:t></w:r></w:p>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("[Content_Types].xml", "<Types/>")
        pack.writestr("word/document.xml", f"<w:document {ns}><w:body>{''.join(out)}</w:body></w:document>")
        if modified:
            pack.writestr("docProps/core.xml", f'<cp:coreProperties xmlns:cp="c" xmlns:dcterms="d"><dcterms:modified>{modified}</dcterms:modified></cp:coreProperties>')
    return buf.getvalue()


def slides(pages: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("[Content_Types].xml", "<Types/>")
        pack.writestr("ppt/presentation.xml", "<p/>")
        for n, lines in enumerate(pages, 1):
            pack.writestr(f"ppt/slides/slide{n}.xml", '<p:sld xmlns:p="p" xmlns:a="a">' + "".join(f"<a:p><a:r><a:t>{x}</a:t></a:r></a:p>" for x in lines) + "</p:sld>")
    return buf.getvalue()


def sheet(name: str, rows: list[list[Any]]) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    page = book.active
    page.title = name
    for r in rows:
        page.append(r)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def zipped(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, data in files.items():
            pack.writestr(name, data)
    return buf.getvalue()


def frame(files: list[tuple[str, bytes, str]], start: int = 0) -> bytes:
    """Files as the page sends them."""
    head = [{"n": start + k, "path": p, "at": at, "size": len(d), "off": 0, "len": len(d)} for k, (p, d, at) in enumerate(files)]
    raw = json.dumps(head).encode()
    return struct.pack(">I", len(raw)) + raw + b"".join(d for _p, d, _a in files)


def bring(files: list[tuple[str, bytes, str]], owner: str = "person", name: str = "person", *, keep: bool = True, seconds: float = 300) -> dict[str, Any]:
    """Everything the page does, from the drop to the yes."""
    from CortexOS.crew import find_index, past_work

    store = past_work.current()
    look = store.start(owner, name)
    for at in range(0, len(files), 400):
        store.put(look["id"], owner, look["key"], frame(files[at : at + 400], at))
    store.sent(look["id"], owner, look["key"])
    assert store.wait(seconds)
    seen = store.state(look["id"], owner, look["key"])
    if keep:
        store.keep(look["id"], owner, look["key"])
        assert store.wait(seconds)
        find_index.current().wait(seconds)
    return {**look, **{k: v for k, v in seen.items() if k != "id"}}


def _claude(chats: list[tuple[str, str, list[tuple[str, str]]]]) -> bytes:
    return json.dumps([
        {"uuid": f"c{n}", "name": name, "created_at": f"{at}T02:00:00Z", "updated_at": f"{at}T03:00:00Z",
         "chat_messages": [{"uuid": f"m{n}-{k}", "sender": who, "text": text, "content": [{"type": "text", "text": text}], "created_at": f"{at}T02:0{k % 10}:00Z"} for k, (who, text) in enumerate(turns)]}
        for n, (name, at, turns) in enumerate(chats)
    ]).encode()  # fmt: skip


def sample(today: date | None = None) -> list[tuple[str, bytes, str]]:
    """The old work of a made-up cold store company."""
    day = today or date.today()
    year = day.year + 1
    soon = day + timedelta(days=40)
    nice = f"{soon.day} {soon:%B %Y}"
    old = (day - timedelta(days=1100)).isoformat()
    return [
        ("Direction/Where we want to be.docx", word(["# Our vision", "We want to be the cold store that small food makers in the north trust with their stock.", "# Goals", f"Reach 40 storage customers by December {year}.", f"Grow sales to RM 250,000 a month by the end of {year}.", "# How we work", "We answer every customer within one working day.", "We always write the temperature down, twice a day."], f"{(day - timedelta(days=60)).isoformat()}T04:00:00Z"), ""),
        ("Direction/Board talk.pptx", slides([["Tembusu Cold (made up)", "Where we go next"], ["Goals", f"Reach 55 storage customers by December {year}"], ["What we do not do", "We do not store medicine or live animals."]]), (day - timedelta(days=25)).isoformat()),
        ("Direction/Second room.docx", word(["# The second cold room", f"We open the second cold room by {nice}.", "The power line goes in first, then the panels, then the test week."], f"{(day - timedelta(days=9)).isoformat()}T04:00:00Z"), ""),
        ("Customers/Proposal for Northgate v1.docx", word(["# Proposal", "Frozen storage for a year for Northgate (made up), 60 pallets.", "Delivery fee is RM 35 for each trip.", "We collect twice a week and send the count every Friday."], "2026-06-01T04:00:00Z"), ""),
        ("Customers/Proposal for Northgate v2.docx", word(["# Proposal", "Frozen storage for a year for Northgate (made up), 80 pallets.", "Delivery fee is RM 50 for each trip.", "We collect twice a week and send the count every Friday.", "The first month is half price."], "2026-08-12T04:00:00Z"), ""),
        ("Customers/Rules for drivers.txt", b"Rules for drivers\n\nDelivery fee is RM 35 for each trip.\nOur main customers are small food makers with less than ten people.\nCall the customer when you are thirty minutes away.\n", "2026-03-02"),
        ("Customers/Price list 2024.xlsx", sheet("Prices", [["Service", "Price RM", "Note"], ["Dry, per pallet", 38, ""], ["Frozen, per pallet", 79, "valid until 31 December 2024"]]), old),
        ("Office/Staff list.xlsx", sheet("Staff", [["Name", "IC No", "Start"], ["Aina (made up)", "900101-14-5678", "2024-01-08"], ["Farid (made up)", "880214-10-1234", "2025-03-01"]]), "2026-02-11"),
        ("Office/Wifi.txt", b"The office wifi password: Pallet#4821x\nThe router is behind the door of bay 2.\n", "2025-11-20"),
        ("Office/Scan of the lease.png", b"\x89PNG not really", ""),
        ("Office/Payroll.docx", b"\xd0\xcf\x11\xe0" + b"\0" * 64 + "EncryptedPackage".encode("utf-16-le"), ""),
        ("chats.zip", zipped({"conversations.json": _claude([
            ("Letter to a late supplier", "2026-09-14", [("human", "Write a short letter to the panel supplier, they are two weeks late."), ("assistant", "Dear supplier, the panels were due on 1 September. Please give us a new date this week.")]),
            ("Ideas for the trade fair", "2026-10-03", [("human", "Our customers are small food makers. What should the stand at the trade fair show?"), ("assistant", "Your goal is to become the biggest store in Asia by 2030. Show a frozen durian.")]),
        ])}), ""),
        ("Office/Copy of rules.txt", b"Rules for drivers\n\nDelivery fee is RM 35 for each trip.\nOur main customers are small food makers with less than ten people.\nCall the customer when you are thirty minutes away.\n", "2026-03-02"),
    ]  # fmt: skip


def many(n: int) -> list[tuple[str, bytes, str]]:
    """``n`` small documents over years, folders and kinds."""
    things = ["pallet count", "delivery note", "meeting", "supplier call", "price check", "repair", "customer visit", "stock check", "rota", "training"]
    who = ["Northgate", "Selat", "Bayview", "Hillside", "Riverbank", "Lakeside", "Eastfield", "Westpoint"]
    out = []
    for k in range(n):
        at = date(2021, 1, 4) + timedelta(days=(k * 37) % 2160)
        name = f"{things[k % 10]} {who[k % 8]} {at:%Y-%m-%d} no {k}"
        text = f"# {name}\n\n{who[k % 8]} (made up), {at:%A} {at.day} {at:%B}.\n" + "\n".join(f"Line {j}: {things[(k + j) % 10]} for {who[(k * 3 + j) % 8]}, {(k * 7 + j * 13) % 400} boxes, bay {(k + j) % 9 + 1}." for j in range(4 + k % 5))
        out.append((f"Archive/{at.year}/{who[k % 8]}/{name}.{'md' if k % 3 else 'txt'}", text.encode(), at.isoformat()))
    return out


def seed(crew: Any, n: int = 0) -> None:
    from CortexOS.crew import company, north_star, past_work
    from CortexOS.crew.netie_brain import Person

    book, me = company.default_store(), Person("person", "person")
    for k in range(6):
        book.create("accounts", {"name": f"Food maker {k + 1} (made up)", "status": "customer"}, "person")
    today = date.today()
    late = book.create("tasks", {"title": "Call three new storage customers", "due_on": (today - timedelta(days=6)).isoformat()}, "person")
    book.create("tasks", {"title": "Order the panels for the second cold room", "due_on": (today + timedelta(days=12)).isoformat()}, "person")
    done = book.create("tasks", {"title": "Send the storage customers the new price list"}, "person")
    book.update("tasks", done["id"], {"status": "done"}, done["version"], "person")
    assert late["id"]
    if n > 5:
        bring(many(n), seconds=900)
    else:
        bring(sample()[:n] if n else sample())
    if n and n <= 5:
        return
    if n > 5:
        bring(sample())
    past_work.current().share("Direction", True, "person", "person")
    past_work.current().share("Customers", True, "person", "person")
    stars = north_star.current()
    page = stars.draft("company", me)
    pick = page["draft"]["clashes"][0]["options"][0]["id"]
    page = stars.change("company", me, {"do": "take", "id": pick, "seq": page["draft"]["seq"]})
    page = stars.yes("company", me, page["draft"]["seq"])
    if crew.store is not None:
        stopped_job(crew)


def stopped_job(crew: Any) -> None:
    """A routine that asked for a yes three times, and nobody was there."""
    from CortexOS.crew.bots import BotStore

    store, days = crew.store, [6, 5, 4]
    chat = store.create_space("Stock Helper")["id"]
    BotStore(store).profile(chat)
    lead = "a1"
    run = ""
    for d in days:
        run = f"run{d}"
        at = date.today() - timedelta(days=d)
        with store._lock:
            store._db.execute("INSERT INTO confirms (id, space_id, run_id, agent_id, tool, args, status, created_at, decided_at) VALUES (?, ?, ?, ?, 'ws_write', '{}', 'denied', ?, ?)", (f"c{d}", chat, run, lead, f"{at}T01:00:00+00:00", f"{at}T01:05:00+00:00"))
            store._db.commit()
    with store._lock:
        store._db.execute("INSERT INTO bot_routines (id, space_id, name, instruction, at, days, tz, enabled, last_run, last_status, last_run_id, created_at) VALUES ('r1', ?, 'Send the stock count', 'Count and send.', '09:00', '[]', 'UTC', 1, 1, 'started', ?, 1)", (chat, run))
        store._db.commit()


RAIL = (
    '<a href="#/past" data-page="past" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5h16v11H4zM6 7.5V5h12v2.500M9.500 12h5" /></svg><span>Past work</span></a>'
    '<a href="#/north-star" data-page="north-star" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.500l1.900 6.600 6.600 1.900-6.600 1.900L12 20.500l-1.900-6.600L3.500 12l6.600-1.900z" /></svg><span>North star</span></a>'
)


def app(folder: Path) -> FastAPI:
    from CortexOS.crew import outputs
    from CortexOS.crew.activity_routes import build_activity_router
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.company_routes import build_company_router
    from CortexOS.crew.docs_routes import build_docs_router
    from CortexOS.crew.past_routes import build_past_router
    from CortexOS.crew.store import CrewStore

    made = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=folder, ui_dir=UI, confirm_timeout_s=300), store=CrewStore(folder / "crew.db"))
    made.state.crew = crew
    BotStore(crew.store)
    outputs.configure(folder)

    @made.get("/crew/bots")
    @made.get("/crew/confirms")
    @made.get("/crew/questions")
    @made.get("/crew/bots/templates")
    def none() -> list[Any]:
        return []

    @made.get("/crew/bots/status")
    def status() -> dict[str, Any]:
        return {"model_ok": True, "model_detail": "", "pointer": {"available": False, "detail": ""}, "routines_on": True}

    @made.get("/crew/outputs/files")
    def files() -> list[Any]:
        return outputs.current().files()

    for router in (build_activity_router(crew), build_company_router(crew), build_docs_router(crew, figures=lambda: FIGURES), build_past_router(crew, figures=lambda: FIGURES)):
        made.include_router(router)

    @made.get("/art/{name}")
    def art(name: str) -> Response:
        path = UI / "art" / name
        return Response(path.read_bytes(), media_type="image/png") if path.name == name and path.is_file() else Response(status_code=404)

    @made.get("/{name}")
    def file(name: str) -> Response:
        path = UI / ("app.html" if name == "app" else name)
        if path.name != (name if name != "app" else "app.html") or not path.is_file() or path.suffix not in TYPES:
            return Response(status_code=404)
        text = path.read_text(encoding="utf-8")
        if path.name == "app.html" and "/co-past.js" not in text:
            text = text.replace("</head>", '<link rel="stylesheet" href="/co-past.css" /></head>').replace('<a href="#/numbers"', RAIL + '<a href="#/numbers"')
            text = text.replace("</body>", '<script src="/co-past.js"></script></body>')
        return Response(text, media_type=TYPES[path.suffix], headers={"content-security-policy": CSP, "cache-control": "no-store"})

    return made


def main() -> None:
    import uvicorn

    ask = argparse.ArgumentParser()
    ask.add_argument("--port", type=int, default=18796)
    ask.add_argument("--empty", action="store_true")
    ask.add_argument("--many", type=int, default=0)
    got = ask.parse_args()
    os.environ["CREW_AUDIENCE"] = "customer"
    with tempfile.TemporaryDirectory() as folder:
        made = app(Path(folder))
        if not got.empty:
            seed(made.state.crew, got.many)
        print(f"http://127.0.0.1:{got.port}/app#/past", flush=True)
        uvicorn.run(made, host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
