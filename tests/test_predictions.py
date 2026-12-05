"""Call it (/predictions, Dec 2026): leagues with or without an account, locks, results, scoring, pictures."""
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import models, predictions, predictions_card, site_traffic
from app.main import app


def call(title, kind, year=None):
    return {"title": title, "kind": kind, "year": year}


CALLS = {
    "box_office": call("Avengers: Secret Wars", "movie"),
    "goty": call("Fable", "game", 2027),
    "drama": call("The Pitt", "tv"),
    "booker": call("A Book Nobody Has Heard Of", "book"),
}


@pytest.fixture(autouse=True)
def december(monkeypatch):
    monkeypatch.setattr(predictions, "_now", lambda: datetime(2026, 12, 10, 12))
    predictions._clear_consensus()
    yield
    predictions._clear_consensus()


@pytest.fixture
def guest(client):
    with TestClient(app) as other:
        yield other


@pytest.fixture
def third(client):
    with TestClient(app) as other:
        yield other


def start(client, name="Dana", picks=None, **extra):
    payload = {"name": name, "picks": picks or CALLS}
    payload.update(extra)
    made = client.post("/api/predictions", json=payload)
    assert made.status_code == 200, made.text
    return made.json()


def test_a_guest_starts_a_league_with_their_calls(client, db_session):
    data = start(client, league="The group chat")
    assert data["path"] == f"/predictions/{data['token']}" and predictions.valid_token(data["token"])
    assert data["key"] and data["ballot"]["key"] and data["member"] is False
    league = db_session.query(models.PredictionLeague).one()
    assert league.name == "The group chat" and league.owner_id is None and league.visitor
    assert league.expires_at == predictions.SEASON_ENDS
    ballot = db_session.query(models.PredictionBallot).one()
    assert ballot.pick_count == 4 and ballot.name == "Dana" and data["ballot"]["key"] not in ballot.key_hash

    page = client.get(data["path"])
    assert page.status_code == 200 and "noindex" in page.headers["x-robots-tag"]
    assert "The group chat" in page.text and "Avengers: Secret Wars" in page.text
    assert 'data-owner="true"' in page.text and "1 person is playing" in page.text
    assert f'{data["path"]}/card.png?v=' in page.text
    hub = client.get("/predictions")
    assert hub.status_code == 200 and "noindex" in hub.text.split("<body")[0]
    assert "Game of the Year at The Game Awards" in hub.text
    assert site_traffic.PRIVATE_LINK.match(data["path"])
    assert start(client, name="Sam")["name"] == "Sam's 2027 calls"


def test_calls_are_checked(client):
    few = client.post("/api/predictions", json={"name": "Dana", "picks": {"goty": CALLS["goty"]}})
    assert few.status_code == 400 and "at least 3" in few.json()["detail"]
    nameless = client.post("/api/predictions", json={"picks": CALLS})
    assert nameless.status_code == 400 and "name" in nameless.json()["detail"]
    spam = client.post("/api/predictions", json={"name": "Dana", "picks": CALLS, "wildcard": "visit cheap-pills.ru"})
    assert spam.status_code == 400
    # A film answer on a show question is a slip of the picker, not a call; a typed title takes the question's format.
    picks = dict(CALLS, comedy=call("Sinners", "movie"), anime={"title": "Frieren"})
    made = start(client, picks=picks)
    mine = client.post(f"/api/predictions/{made['token']}/me", json={"key": made["ballot"]["key"],
                                                                      "ballot_id": made["ballot"]["id"]}).json()["mine"]
    assert "comedy" not in mine["picks"] and mine["picks"]["anime"]["kind"] == "anime"


def test_friends_join_and_calls_are_hidden_until_they_play(client, guest, third, db_session):
    made = start(client)
    token = made["token"]
    sam = guest.post(f"/api/predictions/{token}/ballots", json={"name": "Sam", "picks": dict(
        CALLS, goty=call("Final Fantasy VII Revelation", "game"))})
    assert sam.status_code == 200 and sam.json()["key"]
    taken = third.post(f"/api/predictions/{token}/ballots", json={"name": "sam", "picks": CALLS})
    assert taken.status_code == 409
    page = third.get(f"/predictions/{token}").text
    assert 'data-answered="false"' in page and "2 people are playing" in page and "data-ci-gate" in page
    # Sam changes a call with the key their browser holds.
    changed = guest.post(f"/api/predictions/{token}/ballots", json={
        "name": "Sam", "picks": CALLS, "key": sam.json()["key"], "ballot_id": sam.json()["id"]})
    assert changed.status_code == 200 and "key" not in changed.json()
    assert db_session.query(models.PredictionBallot).count() == 2
    state = guest.get(f"/api/predictions/{token}").json()
    goty = next(row for row in state["questions"] if row["id"] == "goty")
    assert len(goty["groups"]) == 1 and goty["groups"][0]["names"] == ["Dana", "Sam"]


def test_a_locked_question_keeps_its_call_and_skips_new_ones(client, guest, monkeypatch):
    made = start(client, picks=dict(CALLS, anime=call("Frieren", "anime")))
    token = made["token"]
    monkeypatch.setattr(predictions, "_now", lambda: datetime(2027, 2, 2))
    assert not predictions.is_open("anime") and predictions.is_open("goty")
    edit = client.post(f"/api/predictions/{token}/ballots", json={
        "name": "Dana", "picks": dict(CALLS, anime=call("Dandadan", "anime")),
        "key": made["ballot"]["key"], "ballot_id": made["ballot"]["id"]})
    assert edit.status_code == 200
    mine = client.post(f"/api/predictions/{token}/me", json={"key": made["ballot"]["key"],
                                                              "ballot_id": made["ballot"]["id"]}).json()["mine"]
    assert mine["picks"]["anime"]["title"] == "Frieren"
    late = guest.post(f"/api/predictions/{token}/ballots", json={"name": "Late", "picks": dict(
        CALLS, anime=call("Dandadan", "anime"))}).json()
    assert late["count"] == 4
    monkeypatch.setattr(predictions, "_now", lambda: datetime(2027, 7, 2))
    assert not predictions.season_open()
    shut = guest.post(f"/api/predictions/{token}/ballots", json={"name": "Later", "picks": CALLS})
    assert shut.status_code == 409
    assert "Every 2027 call has locked" in client.get("/predictions").text


def test_results_score_every_league_and_tell_members(client, authenticated_client, guest, db_session, monkeypatch):
    made = start(authenticated_client, name="")
    token = made["token"]
    guest.post(f"/api/predictions/{token}/ballots", json={"name": "Sam", "picks": dict(
        CALLS, goty=call("Final Fantasy VII Revelation", "game"))})
    refused = authenticated_client.post("/api/predictions/results", json={"question": "goty", "answers": ["Fable"]})
    assert refused.status_code == 403
    monkeypatch.setenv("ADMIN_USERNAMES", "testuser")
    saved = authenticated_client.post("/api/predictions/results",
                                      json={"question": "goty", "answers": ["FABLE", "Fable (2027)"]})
    assert saved.status_code == 200 and saved.json()["told"] == 1
    note = db_session.query(models.Notification).filter_by(type=predictions.NOTE_SETTLED).one()
    assert "You called it" in note.message and note.link == f"/predictions/{token}"
    state = guest.get(f"/api/predictions/{token}").json()
    assert state["settled"] == 1
    first, second = state["standings"]
    assert first["points"] == 1 and first["place"] == 1 and second["points"] == 0 and second["place"] == 2
    page = guest.get(f"/predictions/{token}").text
    assert "Called it" in page and "Missed" in page and "1 of 9 answers are in" in page
    # A correction doesn't tell anyone twice; clearing removes the answer.
    authenticated_client.post("/api/predictions/results", json={"question": "goty", "answers": ["Fable"]})
    assert db_session.query(models.Notification).filter_by(type=predictions.NOTE_SETTLED).count() == 1
    authenticated_client.post("/api/predictions/results", json={"question": "goty", "answers": []})
    assert guest.get(f"/api/predictions/{token}").json()["settled"] == 0


def test_signing_up_claims_and_members_keep_their_calls(guest, authenticated_client, db_session):
    made = start(guest)
    moved = authenticated_client.post("/api/predictions/claim", json={
        "leagues": [{"token": made["token"], "key": made["key"]}],
        "ballots": [{"token": made["token"], "key": made["ballot"]["key"], "id": made["ballot"]["id"]}]}).json()
    assert moved["leagues"] == [made["token"]] and moved["ballots"][0]["id"] == made["ballot"]["id"]
    league = db_session.query(models.PredictionLeague).one()
    assert league.owner_id is not None and league.expires_at is None
    mine = authenticated_client.get("/api/predictions/mine").json()
    assert mine["leagues"][0]["started"] and mine["latest"]["picks"]["goty"]["title"] == "Fable"
    kept = authenticated_client.post(f"/api/predictions/{made['token']}/keep").json()
    assert len(kept["added"]) == 4
    again = authenticated_client.post(f"/api/predictions/{made['token']}/keep").json()
    assert again["added"] == [] and len(again["existing"]) == 4


def test_owner_removes_a_ballot_and_deletes_the_league(client, guest):
    made = start(client)
    sam = guest.post(f"/api/predictions/{made['token']}/ballots", json={"name": "Sam", "picks": CALLS}).json()
    nope = guest.request("DELETE", f"/api/predictions/{made['token']}/ballots/{made['ballot']['id']}", json={})
    assert nope.status_code == 403
    gone = client.request("DELETE", f"/api/predictions/{made['token']}/ballots/{sam['id']}",
                          json={"league_key": made["key"]})
    assert gone.status_code == 204
    assert guest.request("DELETE", f"/api/predictions/{made['token']}", json={}).status_code == 403
    assert client.request("DELETE", f"/api/predictions/{made['token']}", json={"key": made["key"]}).status_code == 204
    assert client.get(made["path"]).status_code == 404


def test_consensus_needs_enough_calls(authenticated_client, guest, monkeypatch):
    client = authenticated_client
    monkeypatch.setattr(predictions, "CONSENSUS_MIN", 2)
    made = start(client)
    guest.post(f"/api/predictions/{made['token']}/ballots", json={"name": "Sam", "picks": CALLS})
    predictions._clear_consensus()
    hub = client.get("/predictions").text
    assert "What people are calling" in hub and "100%" in hub


def test_pictures(client, guest):
    made = start(client, wildcard="A video game film wins Best Picture")
    for path, size in ((f"{made['path']}/card.png", (predictions_card.CARD_W, predictions_card.CARD_H)),
                       (f"{made['path']}/calls/{made['ballot']['id']}.jpg",
                        (predictions_card.POST_W, predictions_card.POST_H))):
        picture = guest.get(path)
        assert picture.status_code == 200, path
        assert Image.open(BytesIO(picture.content)).size == size
    assert guest.get(f"{made['path']}/calls/999999.jpg").status_code == 404


def test_lock_days_and_promo_window():
    assert predictions.lock_at("anime") == datetime(2027, 2, 1, 8)
    assert predictions.promo_season(datetime(2026, 12, 5).date())
    assert not predictions.promo_season(datetime(2026, 11, 30).date())
    assert not predictions.promo_season(datetime(2027, 5, 1).date())
    assert 'href="/predictions"' in predictions.tools_tile_html(datetime(2026, 12, 20).date())
    assert predictions.tools_tile_html(datetime(2027, 6, 1).date()) == ""
    assert datetime(2027, 1, 1) + timedelta(days=1) < predictions.SEASON_ENDS
