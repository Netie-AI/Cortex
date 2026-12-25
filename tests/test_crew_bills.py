"""Match bills as people use it: the whole app, sign-in, roles and the Money right."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from tests.crew_bills_make import BILLS, ORDERS, paper
from tests.crew_joined import Joined

BILL = BILLS + "K-1,1/12/2026,PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.10,5490.00,RM\n"
ORDER = ORDERS + "PO-1,Klang Polymer,ABS-W,ABS resin,900,kg,6.00,RM\n"


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Joined]:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("bills"), patch)
    yield made
    made.close()
    patch.undo()


def add(who: httpx.Client, name: str, data: str | bytes) -> str:
    got = who.post("/crew/docs/files", params={"filename": name}, content=data)
    assert got.status_code == 201, got.text
    return str(got.json()["id"])


def new(who: httpx.Client, *files: tuple[str, str | bytes], **more: Any) -> dict[str, Any]:
    got = who.post("/crew/bills", json={"files": [add(who, n, d) for n, d in files], **more})
    assert got.status_code == 201, got.text
    return dict(got.json())


def do(who: httpx.Client, check: dict[str, Any], what: str, code: int = 200, **body: Any) -> dict[str, Any]:
    got = who.post(f"/crew/bills/{check['id']}/{what}", json=body)
    assert got.status_code == code, got.text
    return dict(got.json())


def test_a_check_is_kept_opens_again_and_says_what_is_new(app: Joined) -> None:
    c = new(app.ben, ("orders a.csv", ORDER), ("invoices a.csv", BILL), title="November")
    assert c["title"] == "November" and c["totals"] == [{"currency": "MYR", "money": "90.00"}] and not c["again"] and c["open"] == 1
    seen = app.ann.get(f"/crew/bills/{c['id']}").json()
    assert [f["say"] for f in seen["findings"]] == [f["say"] for f in c["findings"]], "everybody in the company sees it"
    again = do(app.ann, c, "files", files=[add(app.ann, "invoices b.csv", BILL.replace("K-1", "K-2").replace("6.10,5490.00", "6.00,5400.00"))])
    assert again["added"] == 1 and again["news"] == 1
    assert [(f["kind"], f["new"], f["money"]) for f in again["findings"]] == [("over_ordered", True, "5400.00"), ("price", False, "90.00")]
    assert do(app.ann, c, "files", files=[again["files"][0]["id"]])["added"] == 0


def test_an_answer_needs_a_reason_and_is_open_again_when_the_money_changes(app: Joined) -> None:
    c = new(app.ben, ("orders c.csv", ORDER), ("invoices c.csv", BILL))
    f = c["findings"][0]
    assert "why this is fine" in do(app.ben, c, "tick", 422, ids=[f["id"]], state="ignore")["detail"]
    done = do(app.ben, c, "tick", ids=[f["id"]], state="ignore", reason="Agreed on the phone")
    assert done["totals"] == [] and done["messages"] == [] and done["findings"][0]["tick"]["who"] == "Ben Member"
    doc = next(d for d in done["docs"] if d["kind"] == "invoice")
    moved = do(app.ben, c, "fix", doc=doc["id"], cells={"2": {"price": "6.20", "amount": "5580"}})
    assert moved["findings"][0]["tick"] == {"was": "ignore", "reason": "Agreed on the phone", "money": "90.00"} and moved["totals"] == [{"currency": "MYR", "money": "180.00"}]
    do(app.ben, c, "tick", 409, ids=["nothing"], state="agreed")
    back = do(app.ben, c, "fix", doc=doc["id"], cells={"2": {"price": "6.10", "amount": "5490"}})
    assert back["findings"][0]["tick"]["state"] == "ignore", "the money is what it was, so the answer counts again"
    assert do(app.ben, c, "tick", ids=[f["id"]], state="")["totals"] == [{"currency": "MYR", "money": "90.00"}]


def test_a_viewer_reads_and_changes_nothing(app: Joined) -> None:
    c = new(app.ben, ("orders d.csv", ORDER), ("invoices d.csv", BILL))
    seen = app.vic.get(f"/crew/bills/{c['id']}").json()
    assert seen["totals"] and not seen["can_change"] and app.vic.get("/crew/bills").json()["checks"]
    assert app.vic.get(f"/crew/bills/{c['id']}/lines", params={"doc": seen["docs"][0]["id"]}).json()["total"] == 1
    for path in ("", "/example", *(f"/{c['id']}/{w}" for w in ("files", "fix", "set", "same", "tick", "excel", "mail", "without", "back"))):
        assert app.vic.post("/crew/bills" + path, json={}).status_code == 403, path
    assert app.vic.delete(f"/crew/bills/{c['id']}").status_code == 403
    out = app.client()
    assert out.get("/crew/bills").status_code == 401 and out.get(f"/crew/bills/{c['id']}").status_code == 401


def test_what_cannot_be_right_is_refused_in_a_sentence(app: Joined) -> None:
    for body, words in (({}, "Choose the files first"), ({"files": []}, "Choose the files first"), ({"files": [1]}, "Choose the files first"), ({"files": ["own-x"] * 1}, "no file with that id"), ({"files": [f"own-{n}" for n in range(61)]}, "60 at most")):
        got = app.ben.post("/crew/bills", json=body)
        assert got.status_code in {404, 422} and words in got.json()["detail"], (body, got.text)
    broken = add(app.ben, "broken.pdf", b"%PDF-1.4 nothing")
    got = app.ben.post("/crew/bills", json={"files": [broken]})
    assert got.status_code == 422 and got.json()["detail"].startswith("broken.pdf: ")
    before = len(app.ben.get("/crew/bills").json()["checks"])
    c = new(app.ben, ("orders f.csv", ORDER), ("invoices f.csv", BILL))
    assert len(app.ben.get("/crew/bills").json()["checks"]) == before + 1, "what was refused left nothing behind"
    doc = c["docs"][0]["id"]
    for what, body in (("fix", {"doc": "x"}), ("fix", {"doc": doc, "kind": "magic"}), ("fix", {"doc": doc, "columns": {"item": 99}}), ("fix", {"doc": doc, "columns": {"item": 1, "what": 1}}), ("fix", {"doc": doc, "cells": {"2": {"id": "x"}}}), ("fix", {"doc": doc, "cells": {"2": {"qty": "many"}}}), ("fix", {"doc": doc, "date": "31/02/2026"}),
                       ("set", {"tolerance": "-1"}), ("set", {"tolerance": "x"}), ("set", {"home": "RINGGITS"}), ("set", {"title": " "}), ("same", {"line": "x", "key": "y"}), ("form", {}), ("approve", {}), ("magic", {})):  # fmt: skip
        got = app.ben.post(f"/crew/bills/{c['id']}/{what}", json=body)
        assert got.status_code in {404, 422} and got.json()["detail"].endswith("."), (what, body, got.text)
    assert app.ben.get(f"/crew/bills/{c['id']}").json()["findings"] == c["findings"]
    assert app.ben.get("/crew/bills/zzzzzzzzzzzz").status_code == 404


def test_deleting_and_bringing_back(app: Joined) -> None:
    c = new(app.ben, ("orders g.csv", ORDER), ("invoices g.csv", BILL))
    assert app.ben.delete(f"/crew/bills/{c['id']}").status_code == 200 and app.ben.get(f"/crew/bills/{c['id']}").status_code == 404
    do(app.ben, c, "back")
    assert app.ben.get(f"/crew/bills/{c['id']}").json()["findings"] == c["findings"]
    first = c["files"][0]["id"]
    assert app.ben.delete(f"/crew/docs/files/{first.removeprefix('own-')}").status_code == 200
    assert app.ben.get(f"/crew/bills/{c['id']}").json()["findings"] == c["findings"], "the check holds what was read, also when the file is gone"


def test_a_pdf_without_an_order_number_is_put_right_by_a_person(app: Joined) -> None:
    orders = ORDER + "PO-7,Klang Polymer,ABS-W,ABS resin,900,kg,5.80,RM\n"
    pdf = paper("TAX INVOICE", ["Klang Polymer Sdn Bhd", "Invoice No: K-88"], ["ABS-W ABS resin 900 kg 6.00 5,400.00"], ["Total RM 5,400.00"])
    c = new(app.ben, ("orders h.csv", orders), ("bill h.pdf", pdf))
    f = c["findings"][0]
    assert f["kind"] == "unmatched" and [m["say"] for m in f["may"]] == ["PO-1: ABS-W (ABS resin)", "PO-7: ABS-W (ABS resin)"]
    told = do(app.ben, c, "same", line=f["line"], key=f["may"][1]["key"])
    assert [(x["kind"], x["money"]) for x in told["findings"]] == [("price", "180.00")]
    doc = next(d for d in c["docs"] if d["kind"] == "invoice")
    assert do(app.ben, c, "same", line=f["line"], key="")["findings"][0]["kind"] == "unmatched"
    assert do(app.ben, c, "fix", doc=doc["id"], po="PO-1")["findings"] == []


def test_the_messages_and_a_draft_that_is_never_sent(app: Joined) -> None:
    c = new(app.ben, ("orders i.csv", ORDER), ("invoices i.csv", BILL))
    m = c["messages"][0]
    assert "the unit price is 6.10 and our order says 6.00" in m["text"] and not c["can_mail"]
    got = do(app.ben, c, "mail", supplier=m["supplier"], subject=m["subject"], text=m["text"])
    assert got["name"].endswith(".eml") and "X-Unsent: 1" in got["mail"]
    do(app.ben, c, "mail", 404, supplier="Nobody", subject="x", text="y")
    app.connect()
    before = len(app.owner.get("/crew/mail/drafts").json()["drafts"])
    assert do(app.ben, c, "mail", supplier=m["supplier"], subject=m["subject"], text=m["text"])["draft"]
    drafts = app.owner.get("/crew/mail/drafts").json()["drafts"]
    assert len(drafts) == before + 1 and app.host.got == []


def test_the_excel_is_a_new_file_in_files(app: Joined) -> None:
    from openpyxl import load_workbook

    c = new(app.ben, ("orders j.csv", ORDER), ("invoices j.csv", BILL), title="Bills / of: November")
    file = do(app.ben, c, "excel")["file"]
    assert file["name"] == "Bills of November.xlsx" and any(f["id"] == file["id"] for f in app.ann.get("/crew/docs/files").json()["files"])
    book = load_workbook(io.BytesIO(app.ann.get(file["url"]).content))
    rows = [[v for v in r if v is not None] for r in book["Answer"].iter_rows(values_only=True)]
    assert book.sheetnames[0] == "Answer" and ["Total", "RM", 90] in rows
    at = next(n for n, r in enumerate(rows) if r[:1] == ["To pay, by supplier"])
    assert rows[at + 1][:4] == ["Klang Polymer", "RM", 5490, 0] and "90.00 in dispute, left to pay RM 5,400.00" in rows[at + 1][4]


def test_the_made_up_example_says_so_and_stays_out_of_the_files(app: Joined) -> None:
    before = app.ben.get("/crew/docs/files").json()["files"]
    got = app.ben.post("/crew/bills/example", json={})
    assert got.status_code == 201, got.text
    c = got.json()
    assert c["example"] and c["title"].startswith("Made-up example") and c["findings"] and c["to_pay"] and not c["newer"]
    assert app.ben.get("/crew/docs/files").json()["files"] == before, "no made-up paper lands among the company's files"
    said = do(app.ben, c, "files", 422, files=[add(app.ben, "invoices m.csv", BILL)])["detail"]
    assert "made-up example" in said
    assert app.ben.delete(f"/crew/bills/{c['id']}").status_code == 200


def test_the_list_says_what_the_page_needs(app: Joined) -> None:
    add(app.ben, "orders n.csv", ORDER.replace("PO-1", "PO-91"))
    add(app.ben, "holiday photo list.txt", "nothing")
    got = app.ben.get("/crew/bills").json()
    looks = {f["name"]: f["looks"] for f in got["files"]}
    assert looks["orders n.csv"] and not looks["holiday photo list.txt"] and got["can_change"]
    assert got["kinds"]["invoice"] and got["fields"] and got["titles"]["price"] and got["do"]["price"]


def test_without_the_money_right_neither_the_checks_nor_the_files_open(app: Joined) -> None:
    c = new(app.ben, ("orders p.csv", ORDER), ("invoices p.csv", BILL))
    ann = app.ann.get("/crew/signin/me").json()["person"]["id"]
    assert app.owner.patch(f"/crew/signin/people/{ann}", json={"money": False}).status_code == 200
    try:
        for path in ("/crew/bills", f"/crew/bills/{c['id']}", f"/crew/bills/{c['id']}/messages", "/crew/docs/files"):
            got = app.ann.get(path)
            assert got.status_code == 403 and "6.10" not in got.text, (path, got.text)
        assert app.ann.post("/crew/bills/example", json={}).status_code == 403
        assert app.ann.post(f"/crew/bills/{c['id']}/excel", json={}).status_code == 403
    finally:
        assert app.owner.patch(f"/crew/signin/people/{ann}", json={"money": True}).status_code == 200
    assert app.ann.get(f"/crew/bills/{c['id']}").status_code == 200


def test_a_new_viewer_gets_no_bill_and_no_amount_from_any_raw_answer(app: Joined) -> None:
    """On the one-app branch every Viewer saw every invoice. A Viewer here starts without the Money right."""
    c = new(app.ben, ("orders v.csv", ORDER.replace("PO-1", "PO-61")), ("invoices v.csv", BILL.replace("PO-1", "PO-61")))
    made = do(app.ben, c, "excel")["file"]
    assert "90.00" in app.ben.get(f"/crew/bills/{c['id']}").text, "the amounts are there to be leaked"
    viewer = app.join("viewer", "Nia Newviewer")
    reads = [
        "/crew/bills", f"/crew/bills/{c['id']}", f"/crew/bills/{c['id']}/findings", f"/crew/bills/{c['id']}/messages",
        f"/crew/bills/{c['id']}/lines?doc={c['docs'][0]['id']}", "/crew/docs/files", made["url"], f"/crew/docs/files/{made['id']}/view",
        *(f"/crew/docs/files/{f['id'].removeprefix('own-')}" for f in c["files"]), *(f"/crew/docs/files/{f['id']}/view" for f in c["files"]),
        "/crew/find?q=Klang", "/crew/outputs", "/crew/activity?limit=500",
    ]  # fmt: skip
    for path in reads:
        got = viewer.get(path)
        assert got.status_code == 403, (path, got.status_code, got.text[:200])
        assert not any(said in got.text for said in ("5490", "5,490", "6.10", "90.00", "Klang")), (path, got.text[:200])
    for path in ("", "/example", f"/{c['id']}/excel", f"/{c['id']}/mail", f"/{c['id']}/tick"):
        assert viewer.post("/crew/bills" + path, json={}).status_code == 403, path
    assert viewer.delete(f"/crew/bills/{c['id']}").status_code == 403
    assert app.ben.get(f"/crew/bills/{c['id']}").status_code == 200
