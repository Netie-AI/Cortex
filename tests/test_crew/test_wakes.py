from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from CortexOS.crew.server import create_app
from CortexOS.crew.wakes import KIND_EVENT, KIND_TIMER, STATE_FIRED, WakeStore


def test_timer_wake_becomes_due(tmp_path: Path) -> None:
    store = WakeStore(tmp_path / 'wakes.json')
    past = datetime.now(timezone.utc) - timedelta(seconds=2)
    w = store.add_timer('space-a', past, note='call me')
    due = store.due()
    assert due[0].id == w.id
    assert due[0].kind == KIND_TIMER
    fired = store.mark_fired(w.id)
    assert fired is not None
    assert fired.state == STATE_FIRED
    assert store.due() == []
    again = WakeStore(tmp_path / 'wakes.json')
    assert again.list(include_fired=True)[0].state == STATE_FIRED


def test_completion_wake_marks_due(tmp_path: Path) -> None:
    store = WakeStore(tmp_path / 'wakes.json')
    w = store.add_completion('space-a', 'job-9', note='when PR lands')
    assert store.due() == []
    due = store.complete_job('job-9')
    assert due[0].id == w.id
    assert [x.id for x in store.due()] == [w.id]


def test_event_wake_fires_on_key(tmp_path: Path) -> None:
    store = WakeStore(tmp_path / "wakes.json")
    w = store.add_event("space-a", "pr-landed", note="ship it")
    assert store.due() == []
    due = store.fire_event("pr-landed")
    assert due[0].id == w.id
    assert due[0].kind == KIND_EVENT
    assert store.due()[0].id == w.id
    store.mark_fired(w.id)
    assert store.due() == []


def test_belt_and_timer_wake_http(settings, crew_env) -> None:
    app = create_app(settings)
    with TestClient(app) as tc:
        space = tc.post('/crew/spaces', json={'title': 'Belt'}).json()
        future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        created = tc.post(
            '/crew/wakes',
            json={'space_id': space['id'], 'fire_at': future, 'note': 'morning brief'},
        )
        assert created.status_code == 200, created.text
        belt = tc.get('/crew/belt').json()
        assert belt['ok'] is True
        assert belt['converse'] == 'crew'
        assert space['id'] in {s['id'] for s in belt['spaces']}
        assert any(w['note'] == 'morning brief' for w in belt['wakes'])
        listed = tc.get('/crew/wakes').json()
        assert listed['ok'] is True
        assert any(w['space_id'] == space['id'] for w in listed['wakes'])
        ev = tc.post(
            '/crew/wakes/event',
            json={'space_id': space['id'], 'event_key': 'hitl', 'note': 'after confirm'},
        )
        assert ev.status_code == 200, ev.text
        fired = tc.post('/crew/wakes/fire', json={'event_key': 'hitl'})
        assert fired.status_code == 200, fired.text
        assert fired.json()['ok'] is True


def test_event_wake_marks_due(tmp_path: Path) -> None:
    store = WakeStore(tmp_path / 'wakes.json')
    w = store.add_event('space-a', 'hitl', note='when confirm lands')
    assert store.due() == []
    due = store.fire_event('hitl')
    assert due[0].id == w.id
    assert due[0].kind == KIND_EVENT
    assert [x.id for x in store.due()] == [w.id]
