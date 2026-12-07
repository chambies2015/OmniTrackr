"""Dec 7 2026 sweep of brackets (#394): guest vote stuffing and the round timer after an early close."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import brackets, models
from app.main import app
from tests.test_brackets import make, vote


@pytest.fixture
def guest(client):
    with TestClient(app) as other:
        yield other


@pytest.fixture
def guarded(monkeypatch):
    brackets.clear_guest_addresses()
    monkeypatch.setattr(brackets, "GUEST_ADDRESS_GUARD", True)
    yield
    brackets.clear_guest_addresses()


def test_clearing_cookies_does_not_buy_more_votes(client, guarded):
    data = make(client, count=4)
    codes = []
    for _ in range(brackets.NEW_GUESTS_PER_ADDRESS + 3):
        client.cookies.clear()
        codes.append(vote(client, data["token"], 0, 0, 1).status_code)
    assert codes.count(200) == brackets.NEW_GUESTS_PER_ADDRESS and codes[-1] == 429
    assert client.get(f"/api/bracket/{data['token']}").json()["voters"] == brackets.NEW_GUESTS_PER_ADDRESS


def test_a_voter_who_kept_their_cookie_can_still_vote_and_change_it(client, guest, guarded):
    # Someone who voted before the address filled up keeps voting and changing their mind.
    other = make(client, count=4)
    assert vote(guest, other["token"], 0, 0, 0).status_code == 200
    for _ in range(brackets.NEW_GUESTS_PER_ADDRESS):
        client.cookies.clear()
        vote(client, other["token"], 0, 0, 1)
    assert vote(guest, other["token"], 0, 1, 1).status_code == 200
    assert vote(guest, other["token"], 0, 0, 1).status_code == 200


def test_the_guard_forgets_after_a_day():
    brackets.clear_guest_addresses()
    old = brackets.GUEST_ADDRESS_GUARD
    brackets.GUEST_ADDRESS_GUARD = True
    try:
        start = 1_000_000.0
        for _ in range(brackets.NEW_GUESTS_PER_ADDRESS):
            assert brackets.new_guest_allowed(7, "1.2.3.4", start)
        assert not brackets.new_guest_allowed(7, "1.2.3.4", start + 60)
        assert brackets.new_guest_allowed(8, "1.2.3.4", start + 60)
        assert brackets.new_guest_allowed(7, "5.6.7.8", start + 60)
        assert brackets.new_guest_allowed(7, "1.2.3.4", start + 24 * 3600 + 1)
    finally:
        brackets.GUEST_ADDRESS_GUARD = old
        brackets.clear_guest_addresses()


def test_closing_a_timed_round_early_gives_the_next_one_its_own_day(client, db_session):
    data = make(client, count=8, round_hours=24)
    closed = client.post(f"/api/bracket/{data['token']}/close", json={"round": 0, "key": data["key"]})
    assert closed.status_code == 200
    row = db_session.query(models.Bracket).one()
    db_session.refresh(row)
    left = row.round_ends_at - datetime.utcnow()
    assert timedelta(hours=23) < left <= timedelta(hours=24)


def test_a_timed_round_that_ran_out_still_keeps_its_schedule(client, db_session, monkeypatch):
    data = make(client, count=8, round_hours=24)
    row = db_session.query(models.Bracket).one()
    first_end = row.round_ends_at
    monkeypatch.setattr(brackets, "_now", lambda: first_end + timedelta(hours=2))
    assert client.get(f"/api/bracket/{data['token']}").json()["round"] == 1
    db_session.refresh(row)
    assert row.round_ends_at == first_end + timedelta(hours=24)
