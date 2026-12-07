"""Dec 7 2026 sweep of the /roadmap vote (#393) and the phone polish (#395)."""
from datetime import datetime
from pathlib import Path

from app import models, roadmap as rm, web_push
from tests.test_founding_supporters import CHROME, member, setup  # noqa: F401  (autouse Ko-fi token)
from tests.test_roadmap import idea, post, signed_in

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_unicode_digits_are_refused_not_a_server_error(client, db_session):
    signed_in(client, member(db_session, "ana"))
    # "²".isdigit() is True but int("²") raises, which was a 500.
    for value in ("²", "١٢"):
        response = post(client, "/roadmap/back", idea=value)
        assert response.status_code == 303 and response.headers["location"] == "/roadmap?done=gone#vote"
    page = client.get("/best-of/²", headers={**CHROME, "accept": "text/html"}, follow_redirects=False)
    assert page.status_code == 404


def test_a_fourth_backing_written_in_a_race_is_taken_back(db_session):
    ana = member(db_session, "ana")
    ids = [idea(db_session, key).id for key, _, _ in rm.SEED_IDEAS[:4]]
    for idea_id in ids[:3]:
        rm.back(db_session, ana, idea_id)
    # What two presses at once look like: the check already passed, so the vote is in before the recount.
    original = rm.my_backing
    rm.my_backing = lambda db, user: set()
    try:
        try:
            rm.back(db_session, ana, ids[3])
            raise AssertionError("a fourth backing was kept")
        except rm.RoadmapError as error:
            assert error.code == "full"
    finally:
        rm.my_backing = original
    assert rm.my_backing(db_session, ana) == set(ids[:3])


def test_a_second_suggestion_written_in_a_race_is_dropped(db_session, monkeypatch):
    ana = member(db_session, "ana")
    rm.suggest(db_session, ana, "Track concerts", "")
    monkeypatch.setattr(rm, "pending_for", lambda db, user: None)
    try:
        rm.suggest(db_session, ana, "Track museums", "")
        raise AssertionError("two suggestions were waiting")
    except rm.RoadmapError as error:
        assert error.code == "waiting"
    assert db_session.query(models.RoadmapIdea).filter_by(status="pending").count() == 1


def test_a_deactivated_account_stops_counting(db_session):
    ana, ben = member(db_session, "ana"), member(db_session, "ben")
    target = idea(db_session, "comics")
    rm.back(db_session, ana, target.id)
    rm.back(db_session, ben, target.id)
    ben.is_active = False
    db_session.commit()
    row = next(row for row in rm.open_ideas(db_session) if row["idea"].id == target.id)
    assert (row["points"], row["backers"]) == (1, 1)
    # Nobody's own page says a backing is worth nothing.
    assert rm.weight_for(db_session, ben) == 1


def test_owner_started_idea_does_not_claim_it_won_a_vote(client, db_session, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    boss = member(db_session, "boss")
    target = idea(db_session, "spent")
    rm.owner_action(db_session, target.id, "build", now=datetime(2026, 12, 10))
    page = client.get("/roadmap", headers=CHROME).text
    assert "Being built" in page and "Won the December vote" not in page


def test_owner_sees_who_sent_a_suggestion_and_members_do_not(client, db_session, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    ana, boss = member(db_session, "ana"), member(db_session, "boss")
    rm.suggest(db_session, ana, "Track <b>concerts</b>", "")
    page = signed_in(client, boss).get("/roadmap", headers=CHROME).text
    assert "from ana" in page and "Track &lt;b&gt;concerts&lt;/b&gt;" in page
    rm.owner_action(db_session, db_session.query(models.RoadmapIdea).filter_by(status="pending").one().id, "approve")
    page = signed_in(client, member(db_session, "cat")).get("/roadmap", headers=CHROME).text
    assert "from ana" not in page and "Suggested by a member" in page


def test_roadmap_notifications_have_a_push_switch_and_a_button():
    assert web_push.TITLES["roadmap"] == "Roadmap vote"
    assert web_push.TOPIC_FOR_TYPE["roadmap"] == "roadmap"
    social = (STATIC / "dashboard" / "social.js").read_text(encoding="utf-8")
    assert "notif.type === 'roadmap'" in social


def test_logging_in_from_the_roadmap_comes_back_to_it():
    auth_js = (STATIC / "auth.js").read_text(encoding="utf-8")
    assert "/^\\/roadmap(?:#vote)?$/" in auth_js


def test_roadmap_page_title_describes_the_vote(client):
    page = client.get("/roadmap", headers=CHROME).text
    assert "<title>OmniTrackr Roadmap - Vote on What Gets Built Next</title>" in page
    assert "Recently shipped improvements and planned updates" not in page
