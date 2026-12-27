"""Guest demo login: off by default, one click when on, confined to the demo company."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import companies, company_app, guest_demo
from tests.test_crew_billing import ATT, csv_, days
from tests.test_crew_signin import PASSWORD, env, make, me, owner_of, visitor  # noqa: F401

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
LIVE_A = "LiveFirmA-Secret"
LIVE_B = "LiveFirmB-Secret"


def _on(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(guest_demo.FLAG, "1")
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    monkeypatch.setenv("CREW_DMS_SPACE", "space-old")
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))


def _billing(who: TestClient, worker: str, name: str) -> None:
    data = csv_(name, ATT, *days(3, worker=worker))[1]
    got = who.post(f"/crew/billing/files?name={name}", content=data, headers={"content-type": "application/octet-stream"})
    assert got.status_code == 201, got.text


def _names(who: TestClient) -> list[str]:
    got = who.get("/crew/company/accounts")
    if got.status_code != 200:
        return []
    return [r["name"] for r in got.json().get("items") or []]


def test_flag_off_hides_the_button_and_closes_the_door(
    env: pytest.MonkeyPatch, tmp_path: Path  # noqa: F811
) -> None:
    app = make(tmp_path)
    with TestClient(app):
        door = visitor(app)
        me_body = door.get("/crew/signin/me").json()
        assert me_body["guest_demo"] is False
        r = door.post("/crew/signin/guest-demo")
        assert r.status_code == 404
        assert door.get("/crew/signin/me").json()["person"] is None
    text = (UI / "signin.js").read_text(encoding="utf-8")
    assert "Try Guest Demo" in text  # the label is in the page; /me hides it when the flag is off


def test_one_click_signs_in_as_a_viewer(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        door = visitor(app)
        assert door.get("/crew/signin/me").json()["guest_demo"] is True
        r = door.post("/crew/signin/guest-demo")
        assert r.status_code == 200, r.text
        assert r.json()["role"] == "viewer" and r.json()["guest_demo"] is True
        cookie = r.headers.get_list("set-cookie")[0]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "crew_session=" in cookie
        person = me(door)
        assert person["role"] == "viewer" and person["money"] is False and person["activity"] is False
        assert person["email"].endswith("@" + guest_demo.GUEST_DOMAIN)
        assert person["email"].startswith("guest-")


def test_guest_cannot_read_or_change_live_company_through_a_b_a(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """HTTP A -> B -> A: live billing, accounts, vault and admin stay out of a guest session."""
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        assert owner.post("/crew/company/accounts", json={"name": LIVE_A}).status_code < 300
        _billing(owner, "OnlyFirmA-Ana", "secret-a.csv")
        live_files = [f["name"] for f in owner.get("/crew/billing").json().get("files") or []]
        assert "secret-a.csv" in live_files

        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        assert LIVE_A not in _names(guest)
        assert guest.get("/crew/billing").status_code == 403
        assert guest.get("/crew/vault").status_code == 403
        assert guest.get("/crew/signin/people").status_code == 403
        assert guest.get("/crew/signin/names").status_code == 403
        assert guest.get("/crew/signin/ai").status_code == 403
        assert guest.put("/crew/company/space", json={"space_id": "space-old"}).status_code in {403, 409}
        assert guest.post("/crew/company/accounts", json={"name": "Taken"}).status_code == 403
        other = guest.get("/crew/company/accounts", headers={"x-netie-company": "space-old"})
        assert other.status_code in {200, 409}
        if other.status_code == 200:
            assert LIVE_A not in [r["name"] for r in other.json().get("items") or []]

        company_app.open_company(app.state.crew, "space-new", chosen=True)
        assert owner.post("/crew/company/accounts", json={"name": LIVE_B}).status_code < 300
        _billing(owner, "OnlyFirmB-Ben", "secret-b.csv")
        assert LIVE_B not in _names(guest)
        assert LIVE_A not in _names(guest)
        assert guest.get("/crew/billing").status_code == 403
        assert guest.get("/crew/vault").status_code == 403

        company_app.open_company(app.state.crew, "space-old", chosen=True)
        assert LIVE_A in _names(owner) and LIVE_B not in _names(owner)
        assert LIVE_A not in _names(guest) and LIVE_B not in _names(guest)
        assert "secret-a.csv" in [f["name"] for f in owner.get("/crew/billing").json().get("files") or []]
        assert guest.get("/crew/billing").status_code == 403
        export = guest.get("/crew/data/export")
        assert export.status_code in {403, 409}
        assert LIVE_A.encode() not in export.content and b"OnlyFirmA-Ana" not in export.content


def test_a_foreign_page_cannot_press_guest_demo(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        r = visitor(app).post(
            "/crew/signin/guest-demo",
            headers={"origin": "https://evil.example", "sec-fetch-site": "cross-site"},
        )
        assert r.status_code == 403
        assert visitor(app).get("/crew/signin/me").json()["person"] is None


def test_guest_demo_cannot_use_the_live_company_id(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    monkeypatch.setenv(guest_demo.COMPANY_ENV, "space-old")
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        r = visitor(app).post("/crew/signin/guest-demo")
        assert r.status_code == 409
        assert visitor(app).get("/crew/signin/me").json()["person"] is None


def test_trycloudflare_host_can_open_guest_demo(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        r = visitor(app, "http://demo.trycloudflare.com").post("/crew/signin/guest-demo")
        assert r.status_code == 200, r.text
        assert r.json()["role"] == "viewer"


def test_flag_off_after_sign_in_closes_the_guest(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        monkeypatch.delenv(guest_demo.FLAG, raising=False)
        assert guest.get("/crew/company/accounts").status_code == 404
        assert guest.post("/crew/signin/out").status_code == 200


def test_isolated_folder_is_never_the_live_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(guest_demo.FLAG, "1")
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    (tmp_path / "companies").mkdir()
    companies.write_json(companies._first_file(tmp_path), {"space_id": "space-old"})
    own = guest_demo.workspace(tmp_path, "guest-demo")
    assert own == tmp_path / "companies" / "guest-demo"
    assert companies.folder(tmp_path, "space-old") == tmp_path
    assert companies.folder(tmp_path, "guest-demo") == own
    monkeypatch.delenv(guest_demo.FLAG, raising=False)
    assert guest_demo.workspace(tmp_path, "guest-demo") is None
    assert companies.folder(tmp_path, "guest-demo") == tmp_path / "companies" / "guest-demo"


def test_guest_names_are_forbidden(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        live_names = owner.get("/crew/signin/names").json()["names"]
        assert "Jia Oh" in live_names
        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        r = guest.get("/crew/signin/names")
        assert r.status_code == 403
        assert "Jia Oh" not in r.text


def test_guest_cookie_survives_a_restart_and_never_sees_live(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """A new app on the same data dir still confines the guest cookie. Memory is not the lock."""
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        assert owner.post("/crew/company/accounts", json={"name": LIVE_A}).status_code < 300
        _billing(owner, "OnlyFirmA-Ana", "secret-a.csv")
        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        kept = dict(guest.cookies)
        assert LIVE_A not in _names(guest)
        assert guest.get("/crew/billing").status_code == 403

    again_app = make(tmp_path)
    with TestClient(again_app):
        guest = visitor(again_app)
        guest.cookies.update(kept)
        person = me(guest)
        assert person is not None and person["email"].endswith("@" + guest_demo.GUEST_DOMAIN)
        assert LIVE_A not in _names(guest)
        assert guest.get("/crew/billing").status_code == 403
        assert guest.get("/crew/vault").status_code == 403
        assert guest.get("/crew/signin/people").status_code == 403
        assert guest.get("/crew/signin/names").status_code == 403
        owner = visitor(again_app)
        assert owner.post("/crew/signin/enter", json={"email": "jia@example.test", "password": PASSWORD}).status_code == 200
        assert LIVE_A in _names(owner)
        assert "secret-a.csv" in [f["name"] for f in owner.get("/crew/billing").json().get("files") or []]


def test_each_guest_is_ephemeral_and_cannot_sign_the_other_out(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        one = visitor(app)
        two = visitor(app)
        assert one.post("/crew/signin/guest-demo").status_code == 200
        assert two.post("/crew/signin/guest-demo").status_code == 200
        a, b = me(one)["email"], me(two)["email"]
        assert a != b and a.endswith("@" + guest_demo.GUEST_DOMAIN) and b.endswith("@" + guest_demo.GUEST_DOMAIN)
        assert one.post("/crew/signin/out-everywhere").status_code == 403
        assert me(one) is not None and me(two) is not None
        assert one.post("/crew/signin/out").status_code == 200
        assert me(one) is None and me(two) is not None
        assert me(two)["email"] == b


def test_money_on_a_guest_still_cannot_read_live_sign_in_names(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """An owner turning Money on for a guest must not open live names through tables or when."""
    _on(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        guest_id = me(guest)["id"]
        assert owner.patch(f"/crew/signin/people/{guest_id}", json={"money": True}).status_code == 200
        tables = guest.get("/crew/tables/people")
        when = guest.get("/crew/when/options")
        assert tables.status_code == 403 and when.status_code == 403
        assert "Jia Oh" not in tables.text and "Jia Oh" not in when.text
        assert "Jia Oh" in owner.get("/crew/tables/people").json()["people"]
