"""A person without Money reads amounts covered. Saving what they read never costs the amounts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from CortexOS.crew import access, care_faults
from tests.test_crew_calendar import HOURS
from tests.test_crew_signin import env, join, make, me, owner_of  # noqa: F401 - env is a fixture

H = "[amount hidden]"
ABOUT = "Owes RM 77,431.19. Pay to the office."
TWO = "Rent RM 1,200 a month.\nPower RM 90 a month."


@pytest.fixture()
def both(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[TestClient, TestClient]]:  # noqa: F811
    env.setenv("CREW_DATA_DIR", str(tmp_path / "data"))
    made = make(tmp_path / "data")
    with TestClient(made):
        owner = owner_of(made)
        mei = join(made, owner, "member", "Mei")
        assert owner.patch(f"/crew/signin/people/{me(mei)['id']}", json={"money": False}).status_code == 200
        yield owner, mei
    care_faults._store = None


def customer(owner: TestClient, about: str) -> str:
    got = owner.post("/crew/company/accounts", json={"name": "Teoh", "about": about})
    assert got.status_code == 201, got.text
    return f"/crew/company/accounts/{got.json()['id']}"


def save(who: TestClient, url: str, **fields: Any) -> Any:
    return who.patch(url, json={"version": who.get(url).json()["version"], **fields})


def test_words_are_saved_and_the_amounts_stay(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    url = customer(owner, ABOUT)
    shown = mei.get(url).json()["about"]
    assert shown == f"Owes {H}. Pay to the office."
    assert save(mei, url, about=shown + " Call Monday.").status_code == 200
    assert owner.get(url).json()["about"] == ABOUT + " Call Monday."
    assert save(mei, url, about=f"Still owes about {H}! Ring them.").status_code == 200
    assert owner.get(url).json()["about"] == "Still owes about RM 77,431.19! Ring them."


def test_one_taken_out_on_purpose_is_gone_and_the_other_stays(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    url = customer(owner, TWO)
    assert save(mei, url, about=f"Power {H} a month.").status_code == 200
    assert owner.get(url).json()["about"] == "Power RM 90 a month."
    assert save(mei, url, about="Nothing is owed.").status_code == 200
    assert owner.get(url).json()["about"] == "Nothing is owed."


@pytest.mark.parametrize("sent", [
    f"Rent {H} a month.\nPower {H} a month.\nWater {H}.",  # one more
    f"Rent {H} a month.\nRent {H} a month.",  # one doubled over the other
    f"Gas {H}",  # one gone, and nothing says which
])  # fmt: skip
def test_unclear_is_refused_and_nothing_changes(both: tuple[TestClient, TestClient], sent: str) -> None:
    owner, mei = both
    url = customer(owner, TWO)
    before = owner.get(url).json()
    got = save(mei, url, about=sent)
    assert got.status_code == 422, got.text
    assert not any(c.isdigit() for c in got.json()["detail"])
    assert owner.get(url).json() == before


def test_a_mark_cannot_move_to_another_field_or_a_new_record(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    url = customer(owner, ABOUT)
    assert save(mei, url, address=f"Pay {H} here").status_code == 422
    assert mei.post("/crew/company/notes", json={"text": f"They owe {H}."}).status_code == 422
    assert owner.get("/crew/company/notes").json()["total"] == 0
    task = owner.post("/crew/company/tasks", json={"title": "Chase RM 500", "detail": "Send RM 800 back"}).json()
    at = f"/crew/company/tasks/{task['id']}"
    assert save(mei, at, title=f"Send {H} back", detail=f"Chase {H}").status_code == 422


def test_a_late_save_is_still_a_conflict_and_undo_still_works(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    url = customer(owner, ABOUT)
    shown = mei.get(url).json()
    assert save(owner, url, about="Owes RM 1.00 now.").status_code == 200
    got = mei.patch(url, json={"version": shown["version"], "about": shown["about"] + " x"})
    assert got.status_code == 409 and "77,431" not in got.text
    change = owner.get("/crew/company/history").json()["items"][0]["id"]
    assert owner.post(f"/crew/company/history/{change}/undo").status_code == 200
    assert owner.get(url).json()["about"] == ABOUT


def event(owner: TestClient) -> str:
    got = owner.post("/crew/calendar/events", json={
        "title": "Collect RM 450", "start": "2027-03-01T09:00", "end": "2027-03-01T10:00", "place": "Desk 2",
        "note": "Deposit RM 1,234,567.89", "who": ["Ali (owes RM 20)"], "repeat": {"every": "week"},
    })  # fmt: skip
    assert got.status_code == 201, got.text
    return f"/crew/calendar/events/{got.json()['id']}"


@pytest.mark.parametrize("scope", ["all", "one", "later"])
def test_a_calendar_event_keeps_its_amounts(both: tuple[TestClient, TestClient], scope: str) -> None:
    owner, mei = both
    url = event(owner)
    seen = mei.get(url).json()
    got = mei.patch(url, json={"version": seen["version"], "scope": scope, "on": "2027-03-08", "title": seen["title"] + " early",
                               "note": seen["note"] + " in cash", "who": seen["who"], "place": "Desk 3"})  # fmt: skip
    assert got.status_code == 200, got.text
    after = owner.get(f"/crew/calendar/events/{got.json()['id']}").json()
    assert after["title"] == "Collect RM 450 early" and after["note"] == "Deposit RM 1,234,567.89 in cash"
    assert after["who"] == [{"name": "Ali (owes RM 20)"}]


def test_a_downloaded_calendar_file_brought_back_costs_nothing(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:a@elsewhere\r\nSUMMARY:Collect RM 450\r\n"
           "DTSTART:20270301T090000Z\r\nDTEND:20270301T100000Z\r\nDESCRIPTION:Deposit RM 900\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")  # fmt: skip
    head = {"content-type": "text/calendar"}
    assert owner.post("/crew/calendar/file?look=false", content=ics, headers=head).status_code == 200
    theirs = mei.get("/crew/calendar/all.ics").text
    assert H in theirs.replace("\r\n ", "")
    got = mei.post("/crew/calendar/file?look=false", content=theirs, headers=head)
    assert got.status_code == 200, got.text
    mine = owner.get("/crew/calendar/all.ics").text
    assert "Collect RM 450" in mine and "Deposit RM 900" in mine
    new = ics.replace("a@elsewhere", "b@elsewhere").replace("RM 450", H)
    assert mei.post("/crew/calendar/file?look=false", content=new, headers=head).status_code == 422


def test_a_booking_page_and_the_brand_keep_their_amounts(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    made = owner.post("/crew/calendar/pages", json={"title": "A visit, RM 80", "minutes": 30, "hours": HOURS})
    assert made.status_code == 201, made.text
    url = f"/crew/calendar/pages/{made.json()['id']}"
    page = next(p for p in mei.get("/crew/calendar/pages").json()["pages"])
    send = {k: v for k, v in page.items() if k not in {"link", "on", "asked", "booked"}}
    got = mei.patch(url, json={**send, "title": page["title"] + " each"})
    assert got.status_code == 200, got.text
    assert owner.get("/crew/calendar/pages").json()["pages"][0]["title"] == "A visit, RM 80 each"
    assert owner.put("/crew/outputs/brand", json={"name": "Shop RM 5"}).status_code == 200
    seen = mei.get("/crew/outputs/brand").json()
    got = mei.put("/crew/outputs/brand", json={"name": seen["name"] + " Cafe", "colors": seen["colors"]})
    assert got.status_code in {200, 403}, got.text
    assert owner.get("/crew/outputs/brand").json()["name"] in {"Shop RM 5 Cafe", "Shop RM 5"}


def test_a_way_of_saving_that_does_not_fill_them_in_refuses(both: tuple[TestClient, TestClient]) -> None:
    owner, mei = both
    for method, url in (("POST", "/crew/calendar/events"), ("PUT", "/crew/day"), ("POST", "/crew/calendar/pages")):
        got = mei.request(method, url, json={"title": f"x {H}", "note": H})
        assert got.status_code == 422 and "Nothing was saved" in got.json()["detail"], (url, got.text)


def test_a_person_with_money_writes_what_they_like(both: tuple[TestClient, TestClient]) -> None:
    owner, _ = both
    url = customer(owner, ABOUT)
    assert save(owner, url, about=f"Now {H} {H}").status_code == 200
    assert owner.get(url).json()["about"] == f"Now {H} {H}"



def put_back(sent: str, old: str) -> str:
    return access._text(sent, old, [])


@pytest.mark.parametrize("old", ["Owes 77,431.19 now", "Owes RM 500 now", "Owes RM88k now", "Owes USD 9,000 now", "Fee: RM 1,200.00.", "欠款RM 500元"])
@pytest.mark.parametrize("typed", ["v.", "ref-", "x", "1", "7,", "_", "A/", ".", "9"])
@pytest.mark.parametrize("side", ["before", "after"])
def test_nothing_typed_against_a_cover_shows_the_amount(old: str, typed: str, side: str) -> None:
    """Whatever is accepted reads, for the one who saved it, as what they sent. So the amount behind it is still covered."""
    shown = access._words(old)
    assert H in shown
    sent = shown.replace(H, typed + H if side == "before" else H + typed)
    try:
        kept = put_back(sent, old)
    except HTTPException as no:
        assert no.status_code == 422 and not any(c in no.detail for c in "0123456789")
        return
    assert access._words(kept) == sent


def test_lines_that_change_places_take_their_amounts_with_them() -> None:
    a, b = "2025: RM 111,000.00", "2026: RM 222,000.00"
    assert put_back(f"2026: {H}\n2025: {H}", f"{a}\n{b}") == f"{b}\n{a}"
    assert put_back(f"Balance {H}\nDeposit {H}", "Deposit RM 100.00\nBalance RM 900.00") == "Balance RM 900.00\nDeposit RM 100.00"
    assert put_back(f"尾款 {H}\n定金 {H}", "定金 RM 100.00\n尾款 RM 900.00") == "尾款 RM 900.00\n定金 RM 100.00"
    assert put_back(f"1002: {H}", "1001: RM 5,000.00\n1002: RM 9,000.00") == "1002: RM 9,000.00"


def test_what_cannot_be_told_apart_is_refused_or_stays_in_order() -> None:
    two = "Deposit RM 500.00 paid, balance RM 9,000.00 open"
    for sent in (f"Still to come {H} and received {H}", f"One {H}", f"{H} {H} {H}"):
        with pytest.raises(HTTPException):
            put_back(sent, two)
    assert put_back(f"Total {H}", "Owes RM 500.00") == "Total RM 500.00"
    assert put_back(f"Paid {H}\nPaid {H}\nCall Monday", "Paid RM 1.00\nPaid RM 2.00") == "Paid RM 1.00\nPaid RM 2.00\nCall Monday"


def test_any_mix_of_edits_keeps_or_refuses_and_never_shows_or_swaps() -> None:
    import random

    rnd = random.Random(7)
    labels = ["Deposit", "Balance", "2025", "2026", "Invoice 1001", "Invoice 1002", "定金", "Baki", "Rent for May", "Rent for June"]
    saved = 0
    for _ in range(4000):
        names = rnd.sample(labels, rnd.randrange(1, 5))
        owed = {n: f"RM {rnd.randrange(1, 99_999):,}.{rnd.randrange(100):02d}" for n in names}
        old = "\n".join(f"{n}: {m}" for n, m in owed.items())
        lines = access._words(old).split("\n")
        for _ in range(rnd.randrange(1, 4)):
            at = rnd.randrange(len(lines))
            do = rnd.randrange(6)
            if do == 0:
                rnd.shuffle(lines)
            elif do == 1 and len(lines) > 1:
                lines.pop(at)
            elif do == 2:
                lines.insert(at, "Call Monday 10 am")
            elif do == 3:
                lines[at] += rnd.choice([" (late)", " x", "x", "9", ".5"])
            elif do == 4:
                lines[at] = lines[at].replace(H, rnd.choice(["v.", "1", "about ", "RM"]) + H)
            else:
                lines[at] = lines[at].replace(": ", " ")
        sent = "\n".join(lines)
        try:
            kept = put_back(sent, old)
        except HTTPException:
            continue
        saved += 1
        assert access._words(kept) == sent
        for line in kept.split("\n"):
            for n, m in owed.items():
                if line.startswith((f"{n}:", f"{n} ")) and "RM" in line:
                    assert m in line, (old, sent, kept)
    assert saved > 1000, saved


@pytest.mark.parametrize("sign", ["\u00a0", "\u200b", "\u00ad", "\u2060", "\u202f", "\u200e", "\ufeff", "\t"])
def test_a_calendar_file_covers_what_the_page_covers(both: tuple[TestClient, TestClient], sign: str) -> None:
    owner, mei = both
    text = f"Total{sign}17,013.19{sign}due, v{sign}88,888.88"
    made = owner.post("/crew/calendar/events", json={"title": text, "place": text, "note": text, "start": "2027-03-01T09:00", "end": "2027-03-01T10:00"})
    assert made.status_code == 201, made.text
    event = made.json().get("event", made.json())["id"]
    for url in (f"/crew/calendar/events/{event}/file.ics", "/crew/calendar/all.ics"):
        got = mei.get(url)
        assert got.status_code == 200, (url, got.text)
        plain = got.text.replace("\r\n ", "").replace("\\", "")
        assert "17,013" not in plain and "88,888" not in plain and H in plain, (url, plain)
        assert "17,013.19" in owner.get(url).text.replace("\r\n ", "").replace("\\", "")


@pytest.mark.parametrize("text", ["Total17,013.19", "v.77,431.19", "Balance -5,000.00", "Balance -500.00", "ref-9,000", "共17,013元", "(1,250)"])
def test_an_amount_is_seen_against_a_word_and_after_a_minus(text: str) -> None:
    assert not any(c.isdigit() for c in access._words(text)), access._words(text)


@pytest.mark.parametrize("text", ["version v2.10", "2026-12-31", "Unit 12.5", "10.0.0.12", "tel 03-1234 5678", "A-1002", "12 pcs", "08:30"])
def test_what_is_no_amount_stays(text: str) -> None:
    assert access._words(text) == text
