"""Brackets (/bracket, Dec 2026): making, voting, closing rounds, the site's own brackets, pictures."""
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import bracket_card, brackets, models, site_traffic
from app.bracket_house import HOUSE
from app.main import app

KINDS = ("movie", "tv", "game", "album")


def titles(count, kind=None):
    return [{"title": f"Title number {index + 1}", "kind": kind or KINDS[index % len(KINDS)], "year": 2000 + index}
            for index in range(count)]


@pytest.fixture
def guest(client):
    with TestClient(app) as other:
        yield other


@pytest.fixture
def third(client):
    with TestClient(app) as other:
        yield other


def make(client, count=8, **extra):
    payload = {"name": "Best of the decade", "entrants": titles(count)}
    payload.update(extra)
    made = client.post("/api/bracket", json=payload)
    assert made.status_code == 200, made.text
    return made.json()


def vote(client, ref, round_index, match, pick):
    return client.post(f"/api/bracket/{ref}/vote", json={"round": round_index, "match": match, "pick": pick})


def test_seeding_keeps_the_top_two_apart():
    assert brackets.seed_order(4) == [0, 3, 1, 2]
    assert brackets.seed_order(8) == [0, 7, 3, 4, 1, 6, 2, 5]
    order = brackets.seed_order(16)
    assert sorted(order) == list(range(16)) and order[:2] == [0, 15]
    assert order.index(1) >= 8  # seed 2 is in the other half
    assert [brackets.round_name(16, index) for index in range(4)] == [
        "First round", "Quarter-finals", "Semi-finals", "Final"]


def test_a_guest_makes_a_bracket_and_friends_vote(client, guest, third, db_session):
    data = make(client)
    assert data["path"] == f"/bracket/b/{data['token']}" and data["key"] and data["member"] is False
    row = db_session.query(models.Bracket).one()
    assert row.owner_id is None and row.visitor and row.size == 8 and row.expires_at is not None
    assert data["key"] not in row.key_hash

    page = guest.get(data["path"])
    assert page.status_code == 200 and "noindex" in page.headers["x-robots-tag"]
    assert "Best of the decade" in page.text and "Quarter-finals" in page.text and "Title number 1" in page.text
    assert f'{data["path"]}/card.png?v=' in page.text and 'data-bk-pick="0"' in page.text
    assert site_traffic.PRIVATE_LINK.match(data["path"])

    # Counts stay hidden on a matchup until you vote on it.
    state = guest.get(f"/api/bracket/{data['token']}").json()
    assert state["rounds"][0]["matches"][0]["votes"] is None and state["voted"] == 0 and state["to_vote"] == 4
    first = vote(guest, data["token"], 0, 0, 1)
    assert first.status_code == 200 and first.json()["votes"] == [0, 1] and first.json()["voted"] == 1
    changed = vote(guest, data["token"], 0, 0, 0)
    assert changed.json()["votes"] == [1, 0]
    vote(third, data["token"], 0, 0, 1)
    vote(client, data["token"], 0, 0, 1)
    state = guest.get(f"/api/bracket/{data['token']}").json()
    assert state["rounds"][0]["matches"][0]["votes"] == [1, 2] and state["voters"] == 3
    assert db_session.query(models.BracketVote).count() == 3

    assert vote(guest, data["token"], 1, 0, 0).status_code == 409
    assert vote(guest, data["token"], 0, 4, 0).status_code == 400


def test_closing_rounds_moves_winners_on_and_ties_go_to_the_higher_seed(client, guest, db_session):
    data = make(client, count=4)
    token, key = data["token"], data["key"]
    # Match 0 is seed 1 v seed 4, match 1 is seed 2 v seed 3.
    vote(guest, token, 0, 0, 1)   # seed 4 beats seed 1, 1-0
    # match 1: nobody votes, so the higher seed (2) goes through.
    assert guest.post(f"/api/bracket/{token}/close", json={"round": 0, "key": "x" * 30}).status_code == 403
    closed = client.post(f"/api/bracket/{token}/close", json={"round": 0, "key": key})
    assert closed.status_code == 200 and closed.json() == {"round": 1, "done": False}
    # A second tap on the same round doesn't close the final too.
    assert client.post(f"/api/bracket/{token}/close", json={"round": 0, "key": key}).status_code == 409
    state = guest.get(f"/api/bracket/{token}").json()
    final = state["rounds"][1]["matches"][0]
    assert (final["a"], final["b"]) == (3, 1)
    vote(guest, token, 1, 0, 1)
    finished = client.post(f"/api/bracket/{token}/close", json={"round": 1, "key": key})
    assert finished.json()["done"] is True
    state = guest.get(f"/api/bracket/{token}").json()
    assert state["done"] and state["champion"] == 1
    page = guest.get(data["path"])
    assert "Winner" in page.text and "Beat Title number 4 in the final, 1 votes to 0" in page.text
    assert vote(guest, token, 2, 0, 0).status_code == 409


def test_timed_rounds_close_on_their_own(client, guest, db_session, monkeypatch):
    data = make(client, count=4, round_hours=24)
    row = db_session.query(models.Bracket).one()
    assert row.round_hours == 24 and row.round_ends_at is not None
    later = datetime.utcnow() + timedelta(hours=25)
    monkeypatch.setattr(brackets, "_now", lambda: later)
    state = guest.get(f"/api/bracket/{data['token']}").json()
    assert state["round"] == 1 and state["round_name"] == "Final"
    # Two days without anyone looking closes both rounds.
    monkeypatch.setattr(brackets, "_now", lambda: later + timedelta(days=3))
    assert guest.get(f"/api/bracket/{data['token']}").json()["done"] is True


def test_what_a_bracket_refuses(client):
    few = client.post("/api/bracket", json={"entrants": titles(5)})
    assert few.status_code == 400 and "4, 8 or 16" in few.json()["detail"]
    same = titles(3) + [titles(1)[0]]
    assert client.post("/api/bracket", json={"entrants": same}).status_code == 400
    spam = client.post("/api/bracket", json={"name": "go to cheap-pills.ru", "entrants": titles(4)})
    assert spam.status_code == 400 and "Links" in spam.json()["detail"]
    named = make(client, count=4, name="", entrants=titles(4, "movie"))
    assert client.get(f"/api/bracket/{named['token']}").json()["name"] == "Which film wins?"
    tracker = make(client, count=4, entrants=[{**entry, "image": "https://evil.example/pixel.gif"}
                                               for entry in titles(4)])
    assert all(entry["image"] is None for entry in client.get(f"/api/bracket/{tracker['token']}").json()["entrants"])


def test_guests_have_a_cap_and_members_claim_theirs(client, authenticated_client, db_session):
    with TestClient(app) as stranger:
        links = [make(stranger, count=4) for _ in range(brackets.GUEST_MAX_LIVE)]
        over = stranger.post("/api/bracket", json={"entrants": titles(4)})
        assert over.status_code == 409
    claimed = authenticated_client.post("/api/bracket/claim", json={"links": [
        {"token": links[0]["token"], "key": links[0]["key"]}, {"token": links[1]["token"], "key": "wrong" * 6}]})
    assert claimed.json()["claimed"] == [links[0]["token"]]
    row = db_session.query(models.Bracket).filter(models.Bracket.token == links[0]["token"]).one()
    assert row.owner_id is not None and row.expires_at is None
    mine = authenticated_client.get("/api/bracket/mine").json()["brackets"]
    assert [entry["token"] for entry in mine] == [links[0]["token"]]


def test_members_hear_about_votes_and_winners(authenticated_client, guest, db_session):
    data = make(authenticated_client, count=4)
    assert data["member"] is True and "key" in data
    vote(guest, data["token"], 0, 0, 0)
    vote(guest, data["token"], 0, 1, 0)
    notes = db_session.query(models.Notification).filter(models.Notification.type == brackets.NOTE_VOTED).all()
    assert len(notes) == 1 and data["path"] == notes[0].link
    for index in range(2):
        assert authenticated_client.post(f"/api/bracket/{data['token']}/close", json={"round": index}).status_code == 200
    won = db_session.query(models.Notification).filter(models.Notification.type == brackets.NOTE_WON).all()
    assert len(won) == 1 and "won Best of the decade" in won[0].message
    gone = guest.request("DELETE", f"/api/bracket/{data['token']}", json={})
    assert gone.status_code == 403
    assert authenticated_client.request("DELETE", f"/api/bracket/{data['token']}", json={}).status_code == 204
    assert db_session.query(models.BracketVote).count() == 0
    assert guest.get(data["path"]).status_code == 404


def test_guest_brackets_expire(client, db_session, monkeypatch):
    data = make(client, count=4)
    monkeypatch.setattr(brackets, "_now", lambda: datetime.utcnow() + timedelta(days=brackets.GUEST_DAYS + 1))
    assert client.get(data["path"]).status_code == 404
    make(client, count=4)
    assert db_session.query(models.Bracket).filter(models.Bracket.token == data["token"]).first() is None


def test_the_christmas_bracket_is_a_written_page_anyone_can_vote_in(client, guest, monkeypatch):
    monkeypatch.setattr(brackets, "_now", lambda: datetime(2026, 12, 9, 12))
    house = HOUSE["christmas-movies"]
    assert len(house["entrants"]) == 16 and len(house["matches"]) == 8 and len(house["closes"]) == 4
    page = guest.get("/bracket/christmas-movies")
    assert page.status_code == 200 and "x-robots-tag" not in page.headers
    assert "index, follow" in page.text.split("<body")[0]
    assert "The Christmas movie bracket" in page.text and "Home Alone" in page.text
    assert "1 Home Alone v 16 The Polar Express" in page.text and "until December 11" in page.text
    assert not site_traffic.PRIVATE_LINK.match("/bracket/christmas-movies")
    assert vote(guest, "christmas-movies", 0, 0, 0).status_code == 200
    # Only the site closes its own brackets, on its dates.
    assert client.post("/api/bracket/christmas-movies/close", json={"round": 0, "key": "x" * 30}).status_code == 403
    assert guest.request("DELETE", "/api/bracket/christmas-movies", json={"key": "x" * 30}).status_code == 403
    monkeypatch.setattr(brackets, "_now", lambda: datetime(2026, 12, 12, 12))
    state = guest.get("/api/bracket/christmas-movies").json()
    assert state["round"] == 1 and state["rounds"][0]["matches"][0]["winner"] == 0
    monkeypatch.setattr(brackets, "_now", lambda: datetime(2026, 12, 25, 12))
    state = guest.get("/api/bracket/christmas-movies").json()
    assert state["done"] and state["champion"] == 0
    sitemap = guest.get("/sitemap.xml").text
    assert "/bracket/christmas-movies</loc>" in sitemap and "/bracket</loc>" in sitemap
    remix = guest.get("/bracket?from=christmas-movies")
    assert remix.status_code == 200 and 'data-from="christmas-movies"' in remix.text


def test_the_maker_page(client):
    page = client.get("/bracket")
    assert page.status_code == 200 and "Settle it in the group chat" in page.text
    assert "index, follow" in page.text.split("<body")[0]
    assert "The Christmas movie bracket" in page.text and "How a bracket works here" in page.text
    assert client.get("/bracket/not-a-bracket").status_code == 404
    assert client.get("/bracket/b/" + "A" * 16).status_code == 404


def test_the_link_picture(client, guest, monkeypatch):
    data = make(client, count=8)
    picture = guest.get(f"{data['path']}/card.png")
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"
    assert Image.open(BytesIO(picture.content)).size == (1200, 630)
    for index in range(3):
        client.post(f"/api/bracket/{data['token']}/close", json={"round": index, "key": data["key"]})
    done = guest.get(f"{data['path']}/card.png")
    assert done.status_code == 200 and done.content != picture.content
    assert guest.get(f"{data['path']}/card.png", headers={"if-none-match": done.headers["etag"]}).status_code == 304
    house = guest.get("/bracket/christmas-movies/card.png")
    assert house.status_code == 200
    facts = {"name": "x", "done": False, "round_name": "Final", "pairs": [], "size": 4, "voters": 0}
    assert bracket_card.render_card(facts, {})
