"""One company's billing check never reads or exposes another company's files.

The made-up trial book stays in that same company's folder. Same-firm checks still run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from CortexOS.crew import billing
from tests.test_crew_billing import ATT, INV, RATES, csv_, days, loaded, run_of

A_MARK = "OnlyFirmA-Ana"
B_MARK = "OnlyFirmB-Ben"


def att(who: str, name: str = "att.csv") -> tuple[str, bytes]:
    return csv_(name, ATT, *days(3, worker=who))


def papers(who: str, site: str = "Hall") -> list[tuple[str, bytes]]:
    return [
        csv_("att.csv", ATT, *days(3, worker=who, site=site)),
        csv_("inv.csv", INV, f"I1,Nov 2026,Acme,{site},Guard,16,0,10,160"),
        csv_("rates.csv", RATES, f"Acme,{site},Guard,10,15,,"),
    ]


@pytest.fixture
def restore_books():
    was = billing._CURRENT
    try:
        yield
    finally:
        billing._CURRENT = was


def test_a_book_never_reads_files_from_another_folder(tmp_path: Path) -> None:
    a = billing.Book(tmp_path / "firm-a")
    b = billing.Book(tmp_path / "firm-b")
    a.add_file(*att(A_MARK, "secret-a.csv"))
    assert [f["name"] for f in a.state()["files"]] == ["secret-a.csv"]
    assert b.state()["files"] == []
    assert not b.any
    raw_a = (tmp_path / "firm-a" / billing.FILE).read_bytes()
    assert A_MARK.encode() in raw_a
    assert not (tmp_path / "firm-b" / billing.FILE).exists() or A_MARK.encode() not in (tmp_path / "firm-b" / billing.FILE).read_bytes()


def test_the_open_company_book_is_the_one_current_returns(tmp_path: Path, restore_books: None) -> None:
    a = billing.configure(tmp_path / "firm-a")
    a[0].add_file(*att(A_MARK, "secret-a.csv"))
    billing.put(billing.prepare(tmp_path / "firm-b"))
    yours, made = billing.current()
    assert yours.root == tmp_path / "firm-b"
    assert yours.state()["files"] == [] and made.state()["files"] == []
    yours.add_file(*att(B_MARK, "secret-b.csv"))
    assert [f["name"] for f in yours.state()["files"]] == ["secret-b.csv"]
    assert A_MARK.encode() not in yours.path.read_bytes()
    billing.put(a)
    back, _ = billing.current()
    assert [f["name"] for f in back.state()["files"]] == ["secret-a.csv"]
    assert B_MARK not in str(back.state()["files"])
    assert B_MARK.encode() not in back.path.read_bytes()


def test_same_firm_still_checks_its_own_files(tmp_path: Path) -> None:
    book = loaded(tmp_path / "firm-a", papers(A_MARK))
    run = run_of(book)
    assert run.findings
    assert {f["name"] for f in book.state()["files"]} == {"att.csv", "inv.csv", "rates.csv"}
    other = billing.Book(tmp_path / "firm-b")
    assert other.state()["files"] == []
    assert other.state()["run"] is None


def test_export_looks_up_billing_in_the_open_company_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import companies, yourdata

    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    monkeypatch.setattr(companies, "current", lambda: "space-new")
    monkeypatch.setattr(companies, "first", lambda _root: "space-old")
    assert yourdata.store_path(tmp_path, "billing.db") == tmp_path / "companies" / "space-new" / "billing.db"
    assert yourdata.store_path(tmp_path, "gather.db") == tmp_path / "companies" / "space-new" / "gather.db"
    assert yourdata.store_path(tmp_path, "activity.db") == tmp_path / "companies" / "space-new" / "activity.db"
    assert yourdata.store_path(tmp_path, "crew.db") == tmp_path / "crew.db"
    assert yourdata.store_path(tmp_path, "jobs.db") == tmp_path / "jobs.db"
    assert yourdata.store_path(tmp_path, "meetings.db") == tmp_path / "companies" / "space-new" / "meetings.db"
    assert yourdata.store_path(tmp_path, "day.db") == tmp_path / "companies" / "space-new" / "day.db"
    assert yourdata.store_path(tmp_path, "laptop.db") == tmp_path / "companies" / "space-new" / "laptop.db"


def test_jobs_export_keep_is_the_open_company() -> None:
    from CortexOS.crew.yourdata import STORES, Who

    keep = STORES["jobs.db"]["jobs"].keep
    assert keep is not None
    a, b = Who("me", frozenset(), company="space-old"), Who("me", frozenset(), company="space-new")
    row_a = {"company": "space-old", "private_to": "", "goal": "OnlyFirmA-JobGoal"}
    row_b = {"company": "space-new", "private_to": "", "goal": "OnlyFirmB-JobGoal"}
    assert keep(row_a, a) and not keep(row_a, b)
    assert keep(row_b, b) and not keep(row_b, a)
    assert keep({"company": "", "private_to": ""}, a)
    one = Who("me", frozenset())
    assert keep(row_a, one) and keep(row_b, one)


def test_a_finding_of_one_firm_is_not_in_the_other(tmp_path: Path) -> None:
    a = loaded(tmp_path / "firm-a", papers(A_MARK))
    ids = [f["id"] for f in run_of(a).findings]
    assert ids
    b = loaded(tmp_path / "firm-b", papers(B_MARK, site="Dock"))
    with pytest.raises(billing.BillingError, match="not here"):
        billing.detail(b.state(), ids[0])
    mine = billing.detail(a.state(), ids[0])
    assert mine["rows"] or mine["lines"]
    assert B_MARK not in str(mine)
