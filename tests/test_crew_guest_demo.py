"""Guest demo login: off by default, one click when on, confined to the demo company."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import companies, company_app, guest_demo, machines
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


# -- a copy that holds nothing but a made-up company ---------------------------------------------


def _whole(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _on(monkeypatch, tmp_path)
    monkeypatch.setenv(guest_demo.WHOLE, "1")


def test_whole_needs_both_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(guest_demo.WHOLE, "1")
    monkeypatch.delenv(guest_demo.FLAG, raising=False)
    assert guest_demo.whole() is False
    monkeypatch.setenv(guest_demo.FLAG, "1")
    assert guest_demo.whole() is True
    for slip in ("true", "yes", "0", "", "11"):
        monkeypatch.setenv(guest_demo.WHOLE, slip)
        assert guest_demo.whole() is False


def test_a_guest_of_a_made_up_copy_changes_the_number_and_says_yes(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _whole(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        assert owner.post("/crew/factory", json={}).status_code == 201
        guest = visitor(app)
        assert guest.get("/crew/signin/me").json()["made_up"] is True
        assert guest.post("/crew/signin/guest-demo").json()["role"] == "member"
        (waits,) = guest.get("/crew/stock/suggestions").json()["suggestions"]
        assert waits["body"][0]["qty"] == 40
        done = guest.post(f"/crew/stock/suggestions/{waits['id']}", json={"yes": True, "much": [68]})
        assert done.status_code == 200, done.text
        assert guest.get("/crew/stock/moves").json()["moves"][0]["qty"] == 68
        assert guest.get("/crew/billing").status_code == 200  # its figures are made up too


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/crew/vault"), ("GET", "/crew/keys"), ("GET", "/crew/signin/people"), ("GET", "/crew/computers"), ("GET", "/crew/laptop"), ("GET", "/crew/care"), ("GET", "/crew/connectors"),
        ("POST", "/crew/mail/send"), ("POST", "/crew/mail/accounts"), ("POST", "/crew/keys"), ("POST", "/crew/signin/links"), ("POST", "/crew/signin/password"), ("POST", "/crew/docs/files"),
        ("POST", "/crew/bots/x/files"), ("DELETE", "/crew/bots/x"), ("DELETE", "/crew/factory"), ("DELETE", "/crew/company/tasks/x"), ("POST", "/crew/web/research"), ("POST", "/crew/computer"),
        ("POST", "/crew/stock/bring"), ("DELETE", "/crew/stock/try"), ("PUT", "/crew/company/workspace"), ("POST", "/crew/stock/moves/../../keys"),
        ("POST", "/crew/a-route-nobody-thought-of-yet"),
    ],
)  # fmt: skip
def test_a_guest_of_a_made_up_copy_is_refused_the_rest(
    method: str, path: str, env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _whole(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        guest = visitor(app)
        assert guest.post("/crew/signin/guest-demo").status_code == 200
        got = guest.request(method, path, json={} if method != "GET" else None)
        assert got.status_code == 403, (got.status_code, got.text)


def test_the_next_guest_finds_it_fresh_and_two_at_once_share_it(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _whole(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner = owner_of(app)
        assert owner.post("/crew/factory", json={}).status_code == 201

        def waits(who: TestClient) -> list[int]:
            return [s["id"] for s in who.get("/crew/stock/suggestions").json()["suggestions"]]

        one, two, three = visitor(app), visitor(app), visitor(app)
        one.post("/crew/signin/guest-demo")
        assert one.post(f"/crew/stock/suggestions/{waits(one)[0]}", json={"yes": False}).status_code == 200
        two.post("/crew/signin/guest-demo")
        assert waits(two) == []  # the first is still here, so nothing changes under their hands
        now = guest_demo.signin._now()
        monkeypatch.setattr(guest_demo.signin, "_now", lambda: now + guest_demo.QUIET_S + 1)
        three.post("/crew/signin/guest-demo")
        assert len(waits(three)) == 1


def test_a_guest_never_starts_over_a_warehouse_of_your_own(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    from CortexOS.crew import stock

    _whole(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        with stock.current().change():
            stock.current()._insert_item({"name": "Our own bolt", "code": "OB-1", "unit": "pcs"})
        assert visitor(app).post("/crew/signin/guest-demo").status_code == 200
        assert stock.current().made_up is False and stock.current().one("SELECT COUNT(*) AS n FROM items")["n"] == 1


def test_a_guest_asks_netie_alone_and_writes_nothing_every_visitor_reads(
    env: pytest.MonkeyPatch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _whole(monkeypatch, tmp_path)
    app = make(tmp_path)
    with TestClient(app):
        owner_of(app)
        guest, other = visitor(app), visitor(app)
        for who in (guest, other):
            assert who.post("/crew/signin/guest-demo").status_code == 200
        assert guest.get("/crew/signin/me").json()["person"]["guest"] is True, "the page leaves the closed room out"
        room = guest.post("/crew/netie/room", json={"text": "Hello all of you"})
        assert room.status_code == 403 and "Write to Netie" in room.text
        assert [t["function"]["name"] for t in machines.offered()] == ["machines_look"], "nobody has opened Machines yet, and the chat can look all the same"
        thread = guest.get("/crew/netie/room?thread=me").json()["space_id"]
        own = guest.post("/crew/netie/room", json={"text": "Can we deliver order 118?", "thread": thread})
        assert own.status_code == 201, own.text
        assert "order 118" in guest.get(f"/crew/netie/room?thread={thread}").text
        assert other.get(f"/crew/netie/room?thread={thread}").status_code in {403, 404}
