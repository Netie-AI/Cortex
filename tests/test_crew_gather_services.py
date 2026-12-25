"""Online services that stay connected: the key only in the vault, and no quiet loss of rows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import connections, gather, gather_services
from tests.test_crew_company_app import client  # noqa: F401 - fixture
from tests.test_crew_gather import FakeDms, dms  # noqa: F401 - fixture

KEY = "made-up-key-for-tests-only"


class FakeVault:
    def __init__(self) -> None:
        self.held: dict[str, str] = {}
        self.broken = False

    def _check(self) -> None:
        if self.broken:
            raise RuntimeError(f"could not open the vault for {KEY}")

    def put(self, name: str, value: str) -> None:
        self._check()
        self.held[name] = value

    def get(self, name: str) -> str | None:
        self._check()
        return self.held.get(name)

    def delete(self, name: str) -> None:
        self._check()
        self.held.pop(name, None)


class Online:
    """What the service would answer. ``used`` holds every key it was asked with."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {"customers": people(10), "invoices": []}
        self.problem = ""
        self.used: list[str] = []

    def pull(self, _service: str, values: dict[str, str]) -> dict[str, Any]:
        self.used.append(values["key"])
        if self.problem:
            raise connections.ConnectionProblem(self.problem)
        return {"tables": self.tables, "notes": []}


def people(n: int, word: str = "Bayu") -> list[dict[str, Any]]:
    return [{"id": f"c{k}", "name": f"{word} {k}"} for k in range(n)]


@pytest.fixture()
def online(monkeypatch: pytest.MonkeyPatch) -> Online:
    got = Online()
    monkeypatch.setattr(connections, "pull", got.pull)
    return got


@pytest.fixture()
def lines() -> list[tuple[str, ...]]:
    return []


@pytest.fixture()
def store(tmp_path: Path, dms: FakeDms, online: Online, lines: list[tuple[str, ...]]) -> gather.GatherStore:  # noqa: F811
    return gather.GatherStore(tmp_path / "crew", lambda *a: lines.append(a), FakeVault())


@pytest.fixture()
def sid(store: gather.GatherStore) -> str:
    setup = store.start("Zorbina")["setup_id"]
    gather_services.connect(store, setup, "stripe", {"key": KEY}, keep=True)
    store.load(setup)
    return setup


def names(store: gather.GatherStore, setup: str) -> dict[str, int]:
    return {t["name"]: t["rows"] for s in store.status(setup)["sources"] for t in s["tables"]}


def test_the_key_is_only_in_the_vault(store: gather.GatherStore, sid: str, tmp_path: Path, lines: list[tuple[str, ...]]) -> None:
    status = store.status(sid)
    assert list(store.vault.held.values()) == [KEY]  # type: ignore[union-attr]
    assert status["can_keep"] and status["services"][0]["service"] == "stripe" and KEY not in str(status)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]
    assert KEY not in str(lines)


def test_read_again_replaces_the_table_and_loads_it(store: gather.GatherStore, sid: str, online: Online, dms: FakeDms) -> None:  # noqa: F811
    online.tables = {"customers": people(14), "invoices": [{"id": "i1", "total": "9.00"}, {"id": "i2", "total": "8.00"}]}
    got = gather_services.refresh(store, sid)
    assert got["status"] == "loaded" and got["receipt"]["ok"] and online.used[-1] == KEY
    assert got["changes"] == [{"service": "Stripe", "table": "stripe_customers", "before": 10, "after": 14},
                              {"service": "Stripe", "table": "stripe_invoices", "before": 0, "after": 2}]
    assert names(store, sid) == {"stripe_customers": 14, "stripe_invoices": 2}
    assert dms.batches[-1][1]["stripe_customers.csv"].count("\n") == 15


def test_nothing_new_is_not_loaded_again(store: gather.GatherStore, sid: str, dms: FakeDms) -> None:  # noqa: F811
    assert gather_services.refresh(store, sid)["status"] == "same" and len(dms.batches) == 1


@pytest.mark.parametrize(("rows", "asks"), [(5, False), (4, True), (0, True)])
def test_losing_more_than_half_changes_nothing_until_the_person_says_yes(
    store: gather.GatherStore, sid: str, online: Online, dms: FakeDms, rows: int, asks: bool  # noqa: F811
) -> None:
    online.tables = {"customers": people(rows, "New"), "invoices": []}
    got = gather_services.refresh(store, sid)
    assert (got["status"] == "ask") is asks
    if not asks:
        return
    assert f"stripe_customers had 10 rows and now has {rows}." in got["ask"]
    assert names(store, sid) == {"stripe_customers": 10} and len(dms.batches) == 1
    got = gather_services.refresh(store, sid, accept_smaller=True)
    assert names(store, sid) == ({"stripe_customers": rows} if rows else {})
    if not rows:
        assert any("stay in the business data" in n for n in got["notes"])
        online.tables = {"customers": people(6), "invoices": []}
        gather_services.refresh(store, sid)
        assert names(store, sid) == {"stripe_customers": 6}, "it must come back when the service has rows again"


def test_a_refused_key_or_a_lost_one_keeps_the_old_rows(store: gather.GatherStore, sid: str, online: Online) -> None:
    online.problem = "Stripe did not accept this key."
    with pytest.raises(gather.GatherError, match="did not accept"):
        gather_services.refresh(store, sid)
    assert store.status(sid)["services"][0]["problem"] == "Stripe did not accept this key."
    store.vault.broken = True  # type: ignore[union-attr]
    with pytest.raises(gather.GatherError, match="not kept any more") as said:
        gather_services.refresh(store, sid)
    assert KEY not in str(said.value) and names(store, sid) == {"stripe_customers": 10}


def test_a_table_the_person_took_out_stays_out(store: gather.GatherStore, sid: str, online: Online) -> None:
    store.remove(sid, store.status(sid)["sources"][0]["id"])
    online.tables = {"customers": people(12), "invoices": [{"id": "i1", "total": "9.00"}, {"id": "i2", "total": "1.00"}]}
    gather_services.refresh(store, sid)
    assert names(store, sid) == {"stripe_invoices": 2}


def test_files_that_were_never_loaded_are_not_loaded_by_the_way(store: gather.GatherStore, sid: str, online: Online, dms: FakeDms) -> None:  # noqa: F811
    store.add_file(sid, "new.csv", b"code,qty\nA1,4\nA2,5\n")
    online.tables = {"customers": people(11), "invoices": []}
    got = gather_services.refresh(store, sid)
    assert got["status"] == "read" and "not loaded" in got["notes"][-1] and len(dms.batches) == 1


def test_an_answer_about_dates_is_remembered(store: gather.GatherStore, online: Online) -> None:
    online.tables = {"invoices": [{"id": f"i{k}", "paid_date": f"0{k}/04/2026"} for k in range(1, 6)]}
    setup = store.start("Quillam")["setup_id"]
    gather_services.connect(store, setup, "stripe", {"key": KEY}, keep=True)
    source = store.status(setup)["sources"][0]
    store.answer(setup, source["id"], "stripe_invoices", "paid_date", False)
    online.tables["invoices"].append({"id": "i6", "paid_date": "06/04/2026"})
    gather_services.refresh(store, setup)
    table = store.status(setup)["sources"][0]["tables"][0]
    assert table["questions"] == [] and table["sample"][0][1] == "2026-01-04"


def test_the_vault_failing_never_shows_the_key_and_the_data_is_still_there(store: gather.GatherStore, caplog: pytest.LogCaptureFixture) -> None:
    store.vault.broken = True  # type: ignore[union-attr]
    setup = store.start("Binturu")["setup_id"]
    with pytest.raises(gather.GatherError, match="could not be kept") as said:
        gather_services.connect(store, setup, "stripe", {"key": KEY}, keep=True)
    assert KEY not in str(said.value) and KEY not in caplog.text
    assert names(store, setup) == {"stripe_customers": 10} and store.status(setup)["services"] == []


def test_two_bases_of_one_service_never_replace_each_other(store: gather.GatherStore, online: Online) -> None:
    setup = store.start("Khayal")["setup_id"]
    for base, rows in (("appAAAAAAAA", 6), ("appBBBBBBBB", 2)):
        online.tables = {"records": people(rows, base)}
        gather_services.connect(store, setup, "airtable", {"base": base, "table": "Stock", "key": KEY}, keep=True)
    assert sorted(names(store, setup).values()) == [2, 6]
    assert len({s["id"] for s in store.status(setup)["services"]}) == 2


def test_forget_takes_the_key_out(store: gather.GatherStore, sid: str) -> None:
    gather_services.forget(store, sid, store.status(sid)["services"][0]["id"])
    assert store.vault.held == {} and store.status(sid)["services"] == []  # type: ignore[union-attr]
    with pytest.raises(gather.GatherError, match="No online service"):
        gather_services.refresh(store, sid)


def test_a_helper_may_read_again_but_never_accept_less_or_ask_too_often(
    store: gather.GatherStore, sid: str, online: Online, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "Wait ten minutes" in gather.run_tool(store, "read_services_again", {})
    monkeypatch.setattr(gather_services, "HELPER_WAIT", gather_services.timedelta(0))
    online.tables = {"customers": people(2), "invoices": []}
    said = gather.run_tool(store, "read_services_again", {"accept_smaller": True})
    assert "NOT CHANGED" in said and names(store, sid) == {"stripe_customers": 10}
    online.tables = {"customers": people(12), "invoices": []}
    assert "10 rows before, 12 now" in gather.run_tool(store, "read_services_again", {})


def test_the_routes(client: TestClient, online: Online) -> None:  # noqa: F811
    setup = client.post("/crew/gather/start", json={"company": "Bayu Trading"}).json()["setup_id"]
    body = {"service": "stripe", "values": {"key": KEY}}
    got = client.post(f"/crew/gather/{setup}/service", json={**body, "keep": True})
    assert got.status_code == 409 and "cannot be kept" in got.json()["detail"] and online.used == []
    got = client.post(f"/crew/gather/{setup}/service", json=body).json()
    assert got["kept"] is False and got["rows"] == {"customers": 10, "invoices": 0}
    assert client.get(f"/crew/gather/{setup}").json()["can_keep"] is False
    assert client.post(f"/crew/gather/{setup}/refresh").status_code == 409
    assert client.delete(f"/crew/gather/{setup}/service/none").status_code == 404
