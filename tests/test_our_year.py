"""Our year (/our-year, Dec 2026): group boards with or without an account, answers, the summary, pictures."""
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import models, our_year, our_year_card, site_traffic
from app.main import app

POSTER = "https://m.media-amazon.com/images/poster.jpg"


def tile(title, kind, year=2025, image=None):
    return {"title": title, "kind": kind, "year": year, "image": image}


def picks(**chosen):
    return {prompt: value for prompt, value in chosen.items()}


@pytest.fixture
def guest(client):
    with TestClient(app) as other:
        yield other


@pytest.fixture
def third(client):
    with TestClient(app) as other:
        yield other


def make(client, **extra):
    payload = {"name": "The Tuesday crew"}
    payload.update(extra)
    made = client.post("/api/our-year", json=payload)
    assert made.status_code == 200, made.text
    return made.json()


def test_a_guest_starts_a_board_that_expires_and_is_never_indexed(client, db_session):
    data = make(client)
    assert data["path"] == f"/our-year/{data['token']}" and our_year.valid_token(data["token"])
    assert data["key"] and data["member"] is False and data["expires_at"]
    assert data["prompts"] == list(our_year.DEFAULT_PROMPTS)
    row = db_session.query(models.GroupYear).one()
    assert row.owner_id is None and row.visitor and data["key"] not in row.key_hash
    assert row.expires_at - datetime.utcnow() > timedelta(days=our_year.GUEST_DAYS - 1)

    page = client.get(data["path"])
    assert page.status_code == 200
    assert "noindex" in page.headers["x-robots-tag"]
    assert "The Tuesday crew" in page.text and "Best film I saw" in page.text
    assert "Nobody has answered yet" in page.text
    assert 'data-owner="true"' in page.text
    assert f'{data["path"]}/card.png?v=' in page.text
    maker = client.get("/our-year")
    assert maker.status_code == 200 and "noindex" in maker.text.split("<body")[0]
    assert site_traffic.PRIVATE_LINK.match(data["path"])


def test_questions_are_checked(client):
    assert make(client, prompts=["film", "book", "letdown"])["prompts"] == ["film", "book", "letdown"]
    few = client.post("/api/our-year", json={"prompts": ["film", "nope"]})
    assert few.status_code == 400 and "at least 3" in few.json()["detail"]
    many = client.post("/api/our-year", json={"prompts": list(our_year.PROMPT_IDS)[:9]})
    assert many.status_code == 400 and "at most" in many.json()["detail"]
    spam = client.post("/api/our-year", json={"name": "Visit cheap-pills.ru"})
    assert spam.status_code == 400
    unnamed = make(client, name="  ")
    assert unnamed["name"] == f"Our {our_year.season_year()}"


def test_friends_answer_and_the_board_finds_matches(client, guest, third, db_session):
    board = make(client)
    token = board["token"]
    sam = guest.post(f"/api/our-year/{token}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie", image=POSTER), show=tile("The Pitt", "tv"), surprise=tile("Hades II", "game"))})
    assert sam.status_code == 200, sam.text
    assert sam.json()["key"] and sam.json()["count"] == 3
    ana = third.post(f"/api/our-year/{token}/answers", json={"name": "Ana", "picks": picks(
        film=tile("sinners", "movie", 2025), show=tile("Severance", "tv"), everyone=tile("Hades II", "game", 2025))})
    assert ana.status_code == 200
    state = client.get(f"/api/our-year/{token}").json()
    summary = state["summary"]
    assert [person["name"] for person in summary["people"]] == ["Sam", "Ana"]
    film = summary["prompts"][0]
    assert film["id"] == "film" and len(film["groups"]) == 1 and film["groups"][0]["names"] == ["Sam", "Ana"]
    assert summary["top"]["names"] == ["Sam", "Ana"]
    assert summary["pair"]["names"] == ["Sam", "Ana"] and summary["pair"]["count"] == 2
    assert summary["titles"] == 4

    page = client.get(f"/our-year/{token}").text
    assert "2 people have answered" in page and "2 picked it" in page and "Most in sync" in page
    # The owner can take an answer off; a stranger can't.
    sam_id = sam.json()["id"]
    assert third.request("DELETE", f"/api/our-year/{token}/answers/{sam_id}", json={}).status_code == 403
    assert client.request("DELETE", f"/api/our-year/{token}/answers/{sam_id}",
                          json={"board_key": board["key"]}).status_code == 204
    assert len(client.get(f"/api/our-year/{token}").json()["summary"]["people"]) == 1


def test_answers_are_cleaned_and_names_stay_unique(client, guest, third):
    token = make(client, prompts=["film", "album", "letdown"])["token"]
    # An album in the film slot is dropped; one answer is not enough.
    thin = guest.post(f"/api/our-year/{token}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Mayhem", "album"), album=tile("Mayhem", "album"))})
    assert thin.status_code == 400 and "at least 2" in thin.json()["detail"]
    no_name = guest.post(f"/api/our-year/{token}/answers", json={"name": " ", "picks": picks(
        album=tile("Mayhem", "album"), letdown=tile("Heat", "movie"))})
    assert no_name.status_code == 400
    ok = guest.post(f"/api/our-year/{token}/answers", json={"name": "<b>Sam</b>", "picks": picks(
        album=tile("Mayhem", "album"), letdown=tile("<script>x</script>", "movie", image="https://evil.example/x.gif"))})
    assert ok.status_code == 200
    html = client.get(f"/our-year/{token}").text
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html and "evil.example" not in html
    assert "&lt;b&gt;Sam&lt;/b&gt;" in html
    taken = third.post(f"/api/our-year/{token}/answers", json={"name": "<B>SAM</B>", "picks": picks(
        album=tile("Mayhem", "album"), letdown=tile("Heat", "movie"))})
    assert taken.status_code == 409 and "already answered" in taken.json()["detail"]
    linky = third.post(f"/api/our-year/{token}/answers", json={"name": "Jo", "picks": picks(
        album=tile("buy at cheap-pills.ru", "album"), letdown=tile("Heat", "movie"))})
    assert linky.status_code == 400


def test_the_same_browser_changes_its_answer_with_its_key(client, guest, third):
    token = make(client)["token"]
    first = guest.post(f"/api/our-year/{token}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))}).json()
    mine = guest.post(f"/api/our-year/{token}/me", json={"key": first["key"], "answer_id": first["id"]}).json()["mine"]
    assert mine["name"] == "Sam" and set(mine["picks"]) == {"film", "show"}
    assert third.post(f"/api/our-year/{token}/me", json={"key": "x" * 32}).json()["mine"] is None
    changed = guest.post(f"/api/our-year/{token}/answers", json={"name": "Sammy", "key": first["key"],
                         "answer_id": first["id"], "picks": picks(film=tile("Heat", "movie"), show=tile("The Pitt", "tv"))})
    assert changed.status_code == 200 and changed.json()["id"] == first["id"] and "key" not in changed.json()
    people = client.get(f"/api/our-year/{token}").json()["summary"]["people"]
    assert [person["name"] for person in people] == ["Sammy"]
    # The person who answered can take it back with the key.
    assert guest.request("DELETE", f"/api/our-year/{token}/answers/{first['id']}",
                         json={"key": first["key"]}).status_code == 204


def test_closed_boards_take_no_answers_and_only_the_owner_closes(client, guest):
    board = make(client)
    token = board["token"]
    assert guest.patch(f"/api/our-year/{token}", json={"closed": True}).status_code == 403
    assert client.patch(f"/api/our-year/{token}", json={"closed": True, "key": board["key"]}).status_code == 200
    refused = guest.post(f"/api/our-year/{token}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))})
    assert refused.status_code == 409
    assert "Answering is closed" in guest.get(f"/our-year/{token}").text
    assert guest.request("DELETE", f"/api/our-year/{token}", json={"key": "y" * 32}).status_code == 403
    assert client.request("DELETE", f"/api/our-year/{token}", json={"key": board["key"]}).status_code == 204
    gone = guest.get(f"/our-year/{token}")
    assert gone.status_code == 404 and "This board isn" in gone.text


def test_questions_with_answers_cannot_be_dropped(client, guest):
    board = make(client)
    token = board["token"]
    guest.post(f"/api/our-year/{token}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))})
    dropped = client.patch(f"/api/our-year/{token}", json={"prompts": ["game", "album", "surprise"], "key": board["key"]})
    assert dropped.status_code == 409 and "Best film I saw" in dropped.json()["detail"]
    kept = client.patch(f"/api/our-year/{token}", json={"prompts": ["film", "show", "book"], "key": board["key"]})
    assert kept.status_code == 200 and kept.json()["prompts"] == ["film", "show", "book"]


def test_expired_boards_stop_working(client, db_session):
    board = make(client)
    row = db_session.query(models.GroupYear).filter_by(token=board["token"]).one()
    row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db_session.commit()
    assert client.get(board["path"]).status_code == 404
    assert client.get(f"{board['path']}/card.png").status_code == 404
    assert client.get(f"/api/our-year/{board['token']}").status_code == 404


def test_signing_up_claims_boards_and_answers_then_picks_go_to_the_library(guest, authenticated_client, db_session):
    board = make(guest)
    answer = guest.post(f"/api/our-year/{board['token']}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), book=tile("Intermezzo", "book"))})
    # "book" isn't on the default board, so only the film counts... which is too few.
    assert answer.status_code == 400
    answer = guest.post(f"/api/our-year/{board['token']}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), game=tile("Hades II", "game"))}).json()
    moved = authenticated_client.post("/api/our-year/claim", json={
        "boards": [{"token": board["token"], "key": board["key"]}],
        "answers": [{"token": board["token"], "key": answer["key"], "id": answer["id"]}]}).json()
    assert moved["boards"] == [board["token"]] and moved["answers"][0]["id"] == answer["id"]
    row = db_session.query(models.GroupYear).filter_by(token=board["token"]).one()
    db_session.refresh(row)
    assert row.owner_id is not None and row.expires_at is None
    state = authenticated_client.get(f"/api/our-year/{board['token']}").json()
    assert state["yours"] is True and state["mine"]["name"] == "Sam"
    page = authenticated_client.get(board["path"]).text
    assert 'data-answered="true"' in page and "Add my picks to my library" in page
    kept = authenticated_client.post(f"/api/our-year/{board['token']}/keep")
    assert kept.status_code == 200
    assert {item["title"] for item in kept.json()["added"]} == {"Sinners", "Hades II"}
    again = authenticated_client.post(f"/api/our-year/{board['token']}/keep").json()
    assert again["added"] == [] and len(again["existing"]) == 2
    mine = authenticated_client.get("/api/our-year/mine").json()["boards"]
    assert mine[0]["token"] == board["token"] and mine[0]["started"] is True and mine[0]["answers"] == 1
    # A second claim with the same keys moves nothing.
    again = authenticated_client.post("/api/our-year/claim", json={
        "boards": [{"token": board["token"], "key": board["key"]}],
        "answers": [{"token": board["token"], "key": answer["key"], "id": answer["id"]}]}).json()
    assert again == {"boards": [], "answers": []}


def test_a_member_owner_hears_once_when_people_answer(authenticated_client, guest, third, db_session):
    board = make(authenticated_client)
    assert board["member"] is True and board["expires_at"] is None
    for client, name in ((guest, "Sam"), (third, "Ana")):
        client.post(f"/api/our-year/{board['token']}/answers", json={"name": name, "picks": picks(
            film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))})
    notes = db_session.query(models.Notification).filter_by(type=our_year.NOTE_TYPE).all()
    assert len(notes) == 1 and notes[0].message == "Sam answered The Tuesday crew." and notes[0].link == board["path"]


def test_pictures_render(client, guest):
    board = make(client)
    guest.post(f"/api/our-year/{board['token']}/answers", json={"name": "Sam", "picks": picks(
        film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"), surprise=tile("Hades II", "game"))})
    for name, size in (("post.jpg", (our_year_card.POST_W, our_year_card.POST_H)),
                       ("card.png", (our_year_card.CARD_W, our_year_card.CARD_H))):
        picture = client.get(f"{board['path']}/{name}")
        assert picture.status_code == 200, name
        assert Image.open(BytesIO(picture.content)).size == size
        assert picture.headers["etag"]
        assert client.get(f"{board['path']}/{name}", headers={"if-none-match": picture.headers["etag"]}).status_code == 304


def test_a_board_holds_a_limited_number_of_people(client, db_session, monkeypatch):
    monkeypatch.setattr(our_year, "MAX_ANSWERS", 2)
    monkeypatch.setattr(our_year, "ANSWERS_PER_BROWSER", 10)
    token = make(client)["token"]
    for name in ("A", "B"):
        assert client.post(f"/api/our-year/{token}/answers", json={"name": name, "picks": picks(
            film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))}).status_code == 200
    full = client.post(f"/api/our-year/{token}/answers", json={"name": "C", "picks": picks(
        film=tile("Sinners", "movie"), show=tile("The Pitt", "tv"))})
    assert full.status_code == 409 and "full" in full.json()["detail"]


def test_summary_is_pure_and_handles_an_empty_board():
    board = models.GroupYear(id=1, token="x" * 16, year=2026, name="Empty", prompts='["film","show","game"]')
    data = our_year.summary(board, [])
    assert data["top"] is None and data["pair"] is None and data["titles"] == 0
    assert [section["answered"] for section in data["prompts"]] == [0, 0, 0]
    picture = our_year_card.render_post({"year": 2026, "name": "Empty", "summary": data}, {})
    assert Image.open(BytesIO(picture)).size == (our_year_card.POST_W, our_year_card.POST_H)
