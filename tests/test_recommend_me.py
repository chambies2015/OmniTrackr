"""Recommend me something: one standing link per member, built on Recommendation Postcards."""
import struct

import pytest
from fastapi.testclient import TestClient

from app import models, site_traffic
from app.main import app
from app.migrations import add_recommend_me_columns
from app.routers import recommendations as recs

COVER = "https://image.tmdb.org/t/p/w500/abc.jpg"


@pytest.fixture
def guest(client):
    """A second browser with no cookies, sharing the test database."""
    with TestClient(app) as browser:
        yield browser


def make_link(authenticated_client, **changes):
    response = authenticated_client.put("/recommendations/standing", json=changes)
    assert response.status_code == 200
    return response.json()["link"]


def token_of(link):
    return link["share_path"].rsplit("/", 1)[-1]


def pick(title="Arrival", **extra):
    return {"guest_name": "Sam", "category": "movies", "title": title, **extra}


def test_a_member_has_no_link_until_they_make_one_and_then_exactly_one(authenticated_client, db_session):
    empty = authenticated_client.get("/recommendations/standing").json()
    assert empty["link"] is None and empty["default_prompt"]
    first = make_link(authenticated_client)
    again = make_link(authenticated_client, prompt="Something cosy for a long train ride?")
    assert first["id"] == again["id"]
    assert again["prompt"] == "Something cosy for a long train ride?"
    assert again["standing"] is True and again["expires_at"] is None
    assert len(again["categories"]) == 9
    assert db_session.query(models.RecommendationRequest).filter_by(standing=True).count() == 1
    # It isn't one of the five postcards and doesn't show in that list.
    assert authenticated_client.get("/recommendations/requests/").json() == []


def test_a_new_link_retires_the_old_address(authenticated_client, guest):
    old = make_link(authenticated_client)
    new = authenticated_client.post("/recommendations/standing/new-link").json()["link"]
    assert token_of(new) != token_of(old)
    assert guest.get(f"/recommendations/public/{token_of(old)}").status_code == 404
    assert guest.post(f"/recommendations/public/{token_of(old)}", json=pick()).status_code == 404
    assert guest.post(f"/recommendations/public/{token_of(new)}", json=pick()).status_code == 201


def test_guest_page_has_the_form_stays_out_of_search_and_invites_sign_up(authenticated_client, guest):
    link = make_link(authenticated_client)
    page = guest.get(link["share_path"])
    assert page.status_code == 200
    assert "testuser wants a recommendation" in page.text
    assert 'id="rmForm"' in page.text and 'data-rm-signup' in page.text
    assert "/?next=%2F%23recommend-me#signup" in page.text
    assert page.headers["x-robots-tag"] == "noindex, nofollow"
    assert page.headers["cache-control"] == "private, no-store"
    assert f'{link["share_path"]}/card.png' in page.text
    assert "/recommend/" not in guest.get("/sitemap.xml").text

    owner_view = authenticated_client.get(link["share_path"])
    assert "This is your link" in owner_view.text and 'id="rmForm"' not in owner_view.text

    missing = guest.get("/recommend/not-a-real-token-at-all")
    assert missing.status_code == 404 and missing.headers["x-robots-tag"] == "noindex, nofollow"


def test_paused_link_says_so_and_refuses_picks(authenticated_client, guest):
    link = make_link(authenticated_client, open=False)
    assert link["state"] == "closed"
    page = guest.get(link["share_path"]).text
    assert "This link is resting" in page and 'id="rmForm"' not in page
    assert guest.post(f"/recommendations/public/{token_of(link)}", json=pick()).status_code == 409
    assert make_link(authenticated_client, open=True)["state"] == "open"


def test_a_picked_title_brings_its_cover_and_a_note_is_optional(authenticated_client, guest, db_session):
    link = make_link(authenticated_client)
    sent = guest.post(f"/recommendations/public/{token_of(link)}", json=pick(
        "Arrival", year=2016, creator="Denis Villeneuve", image=COVER))
    assert sent.status_code == 201 and sent.json()["state"] == "open"
    bad_host = guest.post(f"/recommendations/public/{token_of(link)}", json=pick(
        "Sicario", image="https://evil.example/x.jpg"))
    assert bad_host.status_code == 201
    rows = {row.title: row for row in db_session.query(models.RecommendationSubmission)}
    assert rows["Arrival"].image == COVER and rows["Arrival"].reason == ""
    assert rows["Sicario"].image is None

    inbox = authenticated_client.get("/recommendations/inbox/").json()
    arrival = next(entry for entry in inbox if entry["title"] == "Arrival")
    assert arrival["standing"] is True and arrival["creator"] == "Denis Villeneuve" and arrival["year"] == 2016

    added = authenticated_client.post(f"/recommendations/submissions/{arrival['id']}/triage", json={"action": "library"})
    assert added.status_code == 200 and added.json()["library_changed"] is True
    movie = db_session.query(models.Movie).filter_by(title="Arrival").one()
    assert (movie.director, movie.year, movie.poster_url, movie.watched) == ("Denis Villeneuve", 2016, COVER, False)

    notice = db_session.query(models.Notification).filter_by(type="recommendation_received").first()
    assert "through your recommend-me link" in notice.message


def test_blank_name_or_title_is_refused(authenticated_client, guest):
    token = token_of(make_link(authenticated_client))
    assert guest.post(f"/recommendations/public/{token}", json=pick("   ")).status_code == 422
    assert guest.post(f"/recommendations/public/{token}", json={**pick(), "guest_name": "  "}).status_code == 422


def test_link_rests_while_forty_picks_wait_and_opens_again_once_answered(authenticated_client, guest, db_session):
    link = make_link(authenticated_client)
    request = db_session.query(models.RecommendationRequest).filter_by(id=link["id"]).one()
    for number in range(recs.STANDING_WAITING_MAX):
        db_session.add(models.RecommendationSubmission(
            request_id=request.id, guest_name="G", category="movies", title=f"Film {number}", reason=""))
    db_session.commit()
    token = token_of(link)
    assert guest.get(f"/recommendations/public/{token}").json()["state"] == "full"
    assert guest.post(f"/recommendations/public/{token}", json=pick()).status_code == 409
    waiting = db_session.query(models.RecommendationSubmission).first()
    assert authenticated_client.post(f"/recommendations/submissions/{waiting.id}/triage",
                                     json={"action": "dismiss"}).status_code == 200
    assert guest.get(f"/recommendations/public/{token}").json()["state"] == "open"
    # A title they passed on can come round again on the standing link.
    again = guest.post(f"/recommendations/public/{token}", json=pick(waiting.title))
    assert again.status_code == 201


def test_one_address_can_only_leave_a_few_picks_a_day(authenticated_client, guest, monkeypatch):
    monkeypatch.setattr(recs, "ADDRESS_GUARD", True)
    recs.clear_addresses()
    token = token_of(make_link(authenticated_client))
    try:
        codes = [guest.post(f"/recommendations/public/{token}", json=pick(f"Film {n}")).status_code
                 for n in range(recs.PICKS_PER_ADDRESS + 1)]
    finally:
        recs.clear_addresses()
    assert codes[:recs.PICKS_PER_ADDRESS] == [201] * recs.PICKS_PER_ADDRESS
    assert codes[-1] == 429


def test_profile_button_only_when_turned_on(authenticated_client, guest, db_session):
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    db_session.add(models.PublicProfile(user_id=owner.id, enabled=True))
    db_session.commit()
    link = make_link(authenticated_client)
    assert "data-profile-recommend" not in guest.get("/u/testuser").text
    make_link(authenticated_client, on_profile=True)
    html = guest.get("/u/testuser").text
    assert "data-profile-recommend" in html and link["share_path"] in html
    make_link(authenticated_client, open=False)
    assert "data-profile-recommend" not in guest.get("/u/testuser").text


def test_link_picture_is_a_png(authenticated_client, guest):
    link = make_link(authenticated_client, prompt="Best thing you played this year?")
    response = guest.get(f"{link['share_path']}/card.png")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    width, height = struct.unpack(">II", response.content[16:24])
    assert (width, height) == (1200, 630)
    assert guest.get("/recommend/nope-nope-nope-nope/card.png").status_code == 404


def test_deactivated_member_link_is_gone(authenticated_client, guest, db_session):
    link = make_link(authenticated_client)
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    owner.is_active = False
    db_session.commit()
    assert guest.get(link["share_path"]).status_code == 404


def test_link_addresses_are_masked_in_traffic_logs():
    assert site_traffic.PRIVATE_LINK.sub("x", "/recommend/abcdefghijklmnop") == "x"


def test_migration_is_additive_and_repeatable(db_session):
    add_recommend_me_columns()
    add_recommend_me_columns()
    columns = {column.name for column in models.RecommendationSubmission.__table__.columns}
    assert {"year", "creator", "image"} <= columns


# ---------------------------------------------------------------- home card and the note back to the sender

def test_home_card_offers_the_link_then_shows_waiting_picks(authenticated_client, guest):
    assert authenticated_client.get("/api/recommend-me/home").json() == {"stage": "none"}
    link = make_link(authenticated_client)
    quiet = authenticated_client.get("/api/recommend-me/home").json()
    assert quiet["stage"] == "quiet" and quiet["waiting"] == 0 and quiet["share_path"] == link["share_path"]
    for title in ("Arrival", "Sicario", "Prisoners", "Enemy"):
        guest.post(f"/recommendations/public/{token_of(link)}", json=pick(title, image=COVER))
    card = authenticated_client.get("/api/recommend-me/home")
    assert card.headers["cache-control"] == "private, no-store"
    body = card.json()
    assert body["stage"] == "waiting" and body["waiting"] == 4
    assert [entry["title"] for entry in body["picks"]] == ["Enemy", "Prisoners", "Sicario"]
    assert body["picks"][0]["image"] == COVER and body["picks"][0]["from"] == "Sam"
    assert guest.get("/api/recommend-me/home").status_code == 401


def test_home_card_is_in_the_start_up_bundle():
    from pathlib import Path
    from app.routers import home_bundle
    prefetch = (Path(__file__).resolve().parents[1] / "app" / "static" / "home-prefetch.js").read_text()
    assert "/api/recommend-me/home" in home_bundle.ALLOWED_PATHS
    assert "'/api/recommend-me/home'" in prefetch


def test_a_member_who_sent_a_pick_hears_when_it_is_added(authenticated_client, db_session):
    from app import crud
    from tests.test_recommendations import create_second_user
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    friend = create_second_user(db_session, "pickfriend")
    stranger = create_second_user(db_session, "pickstranger")
    crud.create_friendship(db_session, owner.id, friend.id)
    link = make_link(authenticated_client)
    owner_auth = authenticated_client.headers["Authorization"]

    for user in (friend, stranger):
        login = authenticated_client.post("/auth/login", data={"username": user.username, "password": "testpassword123"})
        authenticated_client.headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        sent = authenticated_client.post(f"/recommendations/public/{token_of(link)}",
                                         json=pick(f"From {user.username}", guest_name=user.username))
        assert sent.status_code == 201
    authenticated_client.headers = {"Authorization": owner_auth}

    rows = {row.guest_name: row for row in db_session.query(models.RecommendationSubmission)}
    assert rows["pickfriend"].recommender_user_id == friend.id
    for row in rows.values():
        assert authenticated_client.post(f"/recommendations/submissions/{row.id}/triage",
                                         json={"action": "library"}).status_code == 200
    notes = db_session.query(models.Notification).filter_by(type="friend_recommendation_added").all()
    assert [(note.user_id, note.message) for note in notes] == [
        (friend.id, "testuser added From pickfriend to their library from your pick.")]
