"""Hot takes (/hot-takes, Dec 2026): sets with or without an account, votes that stay hidden until you
answer, temperatures, the editors' house set, claiming after sign-up and the pictures."""
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import funnel, hot_takes, hot_takes_card, models, site_traffic
from app.main import app

TAKES = ["Dune Part Two is better than the first one.", "The Bear should have ended after season two.",
         "Breaking Bad is overrated.", "Audiobooks at normal speed are the only way."]


def body(takes=None, **extra):
    data = {"name": "Sam's takes", "theme": "night", "takes": [{"text": text} for text in (takes or TAKES)]}
    data.update(extra)
    return data


@pytest.fixture
def guests(client):
    """Three more browsers, each with its own cookies, on the same database."""
    with TestClient(app) as one, TestClient(app) as two, TestClient(app) as three:
        yield [one, two, three]


def ids(client, token):
    return [take["id"] for take in client.get(f"/api/hot-takes/{token}").json()["takes"]]


def test_a_guest_writes_a_set_whose_link_expires_and_is_never_indexed(client, db_session):
    made = client.post("/api/hot-takes", json=body())
    assert made.status_code == 200
    data = made.json()
    assert data["key"] and data["count"] == 4 and data["expires_at"]
    row = db_session.query(models.HotTakeSet).filter_by(token=data["token"]).one()
    assert row.owner_id is None and row.visitor and row.expires_at > datetime.utcnow() + timedelta(days=59)
    page = client.get(data["path"])
    assert page.status_code == 200
    assert "noindex" in page.headers["x-robots-tag"]
    assert "Sam&#x27;s takes" in page.text or "Sam's takes" in page.text
    assert f"{data['path']}/card.png" in page.text
    assert site_traffic.PRIVATE_LINK.match(data["path"])


def test_takes_are_cleaned_and_bad_ones_refused(client):
    short = client.post("/api/hot-takes", json=body(TAKES[:2]))
    assert short.status_code == 400
    blanks = client.post("/api/hot-takes", json=body(["___ is overrated.", TAKES[0], TAKES[1]]))
    assert blanks.status_code == 400
    link = client.post("/api/hot-takes", json=body(TAKES[:2] + ["Read more at www.example.com today"]))
    assert link.status_code == 400 and "Links" in link.json()["detail"]
    messy = client.post("/api/hot-takes", json=body(["  Spaced   out  take  ", "Spaced out take", "Second‮ one",
                                                     "Third one " + "x" * 300], name="  "))
    assert messy.status_code == 200
    takes = client.get(f"/api/hot-takes/{messy.json()['token']}").json()
    texts = [take["text"] for take in takes["takes"]]
    assert texts[0] == "Spaced out take" and len(texts) == 3  # the duplicate went
    assert "‮" not in texts[1]
    assert len(texts[2]) == hot_takes.MAX_TEXT
    assert takes["name"] == hot_takes.default_name()


def test_results_stay_hidden_until_you_answer(client, guests):
    made = client.post("/api/hot-takes", json=body()).json()
    token = made["token"]
    viewer = guests[0]
    state = viewer.get(f"/api/hot-takes/{token}").json()
    assert all("split" not in take for take in state["takes"]) and "summary" not in state
    first = state["takes"][0]["id"]
    vote = viewer.post(f"/api/hot-takes/{token}/vote", json={"take": first, "vote": "disagree"})
    assert vote.status_code == 200
    reply = vote.json()
    assert reply["disagree"] == 1 and reply["answered"] == 1 and reply["done"] == 1 and reply["heat"] is None
    state = viewer.get(f"/api/hot-takes/{token}").json()
    assert state["takes"][0]["split"]["disagree"] == 1 and state["takes"][0]["mine"] == "disagree"
    assert "split" not in state["takes"][1]
    # The maker sees every split, and can't vote on their own takes.
    owner = client.get(f"/api/hot-takes/{token}").json()
    assert owner["owner"] and all("split" in take for take in owner["takes"])
    assert client.post(f"/api/hot-takes/{token}/vote", json={"take": first, "vote": "agree"}).status_code == 409


def test_temperature_needs_three_answers_and_counts_no_way(client, guests):
    token = client.post("/api/hot-takes", json=body()).json()["token"]
    take_ids = ids(client, token)
    answers = [("disagree", "agree", "unseen", "agree"), ("disagree", "agree", "agree", "agree"),
               ("agree", "disagree", "unseen", "agree")]
    for viewer, plan in zip(guests, answers):
        for take_id, value in zip(take_ids, plan):
            reply = viewer.post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": value}).json()
    assert reply["summary"]["degrees"] is not None
    state = client.get(f"/api/hot-takes/{token}").json()
    first, _, third, fourth = (take["split"] for take in state["takes"])
    assert first["heat"]["degrees"] == 67 and first["heat"]["label"] == "Very hot"
    assert third["unseen"] == 2 and third["heat"] is None  # one answer with an opinion
    assert fourth["heat"]["label"] == "Room temperature"
    assert state["summary"]["hottest"]["id"] == take_ids[0]
    # Changing an answer moves the count, it doesn't add one.
    again = guests[0].post(f"/api/hot-takes/{token}/vote", json={"take": take_ids[0], "vote": "agree"}).json()
    assert again["agree"] == 2 and again["disagree"] == 1 and not again["first"]
    assert client.get(f"/api/hot-takes/{token}").json()["voters"] == 3


def test_heat_bands():
    assert hot_takes.heat({"agree": 1, "disagree": 1}) is None
    assert hot_takes.heat({"agree": 10, "disagree": 0})["label"] == "Room temperature"
    assert hot_takes.heat({"agree": 3, "disagree": 2})["label"] == "Hot"
    assert hot_takes.heat({"agree": 0, "disagree": 5}) == {"degrees": 100, "label": "Scorching", "level": 5}


def test_bad_votes_are_refused(client, guests):
    token = client.post("/api/hot-takes", json=body()).json()["token"]
    take_id = ids(client, token)[0]
    assert guests[0].post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": "maybe"}).status_code == 400
    assert guests[0].post(f"/api/hot-takes/{token}/vote", json={"take": "nothere1", "vote": "agree"}).status_code == 409
    assert guests[0].post("/api/hot-takes/AAAAAAAAAAAAAAAAAAAA/vote", json={"take": take_id, "vote": "agree"}).status_code == 404


def test_rewording_a_take_clears_only_its_votes(client, guests):
    made = client.post("/api/hot-takes", json=body()).json()
    token = made["token"]
    take_ids = ids(client, token)
    for take_id in take_ids:
        guests[0].post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": "disagree"})
    changed = list(TAKES)
    changed[1] = "The Bear should have ended after season one."
    update = client.put(f"/api/hot-takes/{token}", json=body(changed, key=made["key"]))
    assert update.status_code == 200
    after = client.get(f"/api/hot-takes/{token}").json()["takes"]
    assert after[0]["id"] == take_ids[0] and after[0]["split"]["disagree"] == 1
    assert after[1]["id"] != take_ids[1] and after[1]["split"]["answered"] == 0


def test_only_the_key_or_owner_can_change_or_delete(client, guests):
    made = client.post("/api/hot-takes", json=body()).json()
    token = made["token"]
    other = guests[0]
    assert other.put(f"/api/hot-takes/{token}", json=body()).status_code == 403
    assert other.put(f"/api/hot-takes/{token}", json=body(key="x" * 30)).status_code == 403
    assert other.request("DELETE", f"/api/hot-takes/{token}", json={"key": "nope" * 6}).status_code == 403
    # The key works from any browser, as the writer's own browser keeps it.
    assert other.request("DELETE", f"/api/hot-takes/{token}", json={"key": made["key"]}).status_code == 204
    assert client.get(made["path"]).status_code == 404


def test_expired_sets_and_closed_accounts_stop_working(client, authenticated_client, db_session, guests):
    guest = guests[0].post("/api/hot-takes", json=body()).json()
    row = db_session.query(models.HotTakeSet).filter_by(token=guest["token"]).one()
    row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db_session.commit()
    assert guests[1].get(guest["path"]).status_code == 404
    mine = authenticated_client.post("/api/hot-takes", json=body()).json()
    assert mine["expires_at"] is None
    user = db_session.query(models.User).filter_by(username="testuser").one()
    user.is_active = False
    db_session.commit()
    assert guests[1].get(f"/api/hot-takes/{mine['token']}").status_code == 404


def test_signing_up_claims_sets_and_votes_tell_the_owner_once(authenticated_client, guests, db_session):
    made = guests[0].post("/api/hot-takes", json=body()).json()
    claimed = authenticated_client.post("/api/hot-takes/claim", json={"links": [
        {"token": made["token"], "key": made["key"]}, {"token": made["token"], "key": "wrong-key-wrong-key-1"}]})
    assert claimed.json()["claimed"] == [made["token"]]
    row = db_session.query(models.HotTakeSet).filter_by(token=made["token"]).one()
    db_session.refresh(row)
    assert row.owner_id is not None and row.expires_at is None and row.visitor is None
    take_ids = ids(guests[1], made["token"])
    for viewer in guests[1:]:
        viewer.post(f"/api/hot-takes/{made['token']}/vote", json={"take": take_ids[0], "vote": "agree"})
    notes = db_session.query(models.Notification).filter_by(type=hot_takes.NOTE_TYPE).all()
    assert len(notes) == 1 and notes[0].link == made["path"]
    mine = authenticated_client.get("/api/hot-takes/mine").json()["sets"]
    assert mine[0]["token"] == made["token"] and mine[0]["voters"] == 2


def test_caps_on_sets(client, monkeypatch):
    monkeypatch.setattr(hot_takes, "GUEST_MAX_LIVE", 1)
    assert client.post("/api/hot-takes", json=body()).status_code == 200
    assert client.post("/api/hot-takes", json=body()).status_code == 409


def test_guest_address_guard(client, guests, monkeypatch):
    monkeypatch.setattr(hot_takes, "GUEST_ADDRESS_GUARD", True)
    monkeypatch.setattr(hot_takes, "NEW_GUESTS_PER_ADDRESS", 2)
    hot_takes.clear_guest_addresses()
    token = client.post("/api/hot-takes", json=body()).json()["token"]
    take_id = ids(client, token)[0]
    codes = [viewer.post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": "agree"}).status_code
             for viewer in guests]
    assert codes == [200, 200, 429]
    # A voter already counted can keep answering.
    assert guests[0].post(f"/api/hot-takes/{token}/vote", json={"take": ids(client, token)[1], "vote": "agree"}).status_code == 200
    hot_takes.clear_guest_addresses()


def test_house_set_lives_on_the_landing_page(client, db_session):
    page = client.get("/hot-takes")
    assert page.status_code == 200
    assert "index, follow" in page.text
    for take in hot_takes.HOUSE_TAKES:
        assert take["text"].replace("'", "&#x27;") in page.text or take["text"] in page.text
    house = db_session.query(models.HotTakeSet).filter_by(token=hot_takes.HOUSE_TOKEN).one()
    assert house.take_count == len(hot_takes.HOUSE_TAKES)
    assert client.get("/hot-takes").status_code == 200
    assert db_session.query(models.HotTakeSet).filter_by(token=hot_takes.HOUSE_TOKEN).count() == 1
    vote = client.post(f"/api/hot-takes/{hot_takes.HOUSE_TOKEN}/vote", json={"take": "h26a01", "vote": "agree"})
    assert vote.status_code == 200
    state = client.get(f"/api/hot-takes/{hot_takes.HOUSE_TOKEN}").json()
    assert state["house"] and not state["editable"] and len(state["takes"]) == len(hot_takes.HOUSE_TAKES)
    assert client.put(f"/api/hot-takes/{hot_takes.HOUSE_TOKEN}", json=body()).status_code == 403
    redirect = client.get(f"/hot-takes/{hot_takes.HOUSE_TOKEN}", follow_redirects=False)
    assert redirect.status_code == 302
    # Links with state are not for search engines.
    assert "noindex" in client.get(f"/hot-takes?from={'A' * 20}").text


def test_pictures(client, guests):
    made = client.post("/api/hot-takes", json=body(theme="paper")).json()
    card = client.get(f"{made['path']}/card.png")
    assert card.status_code == 200 and card.headers["content-type"] == "image/png"
    assert Image.open(BytesIO(card.content)).size == (1200, 630)
    story = client.get(f"{made['path']}/story.jpg?download=1")
    assert Image.open(BytesIO(story.content)).size == (1080, 1920)
    assert "attachment" in story.headers["content-disposition"]
    assert client.get(f"{made['path']}/card.png", headers={"if-none-match": card.headers["etag"]}).status_code == 304
    # A vote changes the picture's version, so the temperature isn't stuck in a cache.
    guests[0].post(f"/api/hot-takes/{made['token']}/vote", json={"take": ids(client, made["token"])[0], "vote": "agree"})
    assert client.get(f"{made['path']}/card.png").headers["etag"] != card.headers["etag"]


def test_pictures_draw_long_text_emoji_and_seven_takes():
    takes = [{"text": ("A very long take that goes on " * 6)[:160], "heat": {"degrees": 90, "label": "Scorching", "level": 5}}
             for _ in range(7)]
    takes[0]["text"] = "Emoji 🔥 and العربية text"
    data = {"name": "x" * 40, "theme": "ember", "by": "someone", "takes": takes, "voters": 9,
            "summary": {"degrees": 64, "label": "Very hot", "hottest": {"text": takes[1]["text"], "degrees": 90}}}
    for which in ("card", "story"):
        assert len(hot_takes_card.RENDERERS[which](data)) > 1000
    data["summary"] = {"degrees": None, "label": None, "hottest": None}
    assert hot_takes_card.card(data)


def test_events_nav_and_sitemap(client):
    for event in ("hot_takes_made", "hot_takes_link_opened", "hot_takes_voted_guest", "hot_takes_claimed"):
        assert event in funnel.SERVER_EVENTS
    for event in ("hot_takes_started", "hot_takes_shared", "hot_takes_signup_clicked"):
        assert event in funnel.CLIENT_EVENTS
    page = client.get("/hot-takes").text
    assert 'href="/hot-takes"' in page
    assert "/hot-takes" in client.get("/sitemap.xml").text
