"""The Game Awards 2026 winners (Dec 22 2026): every category is decided and saved ballots get their score."""
import json
from datetime import datetime

from app import awards, models

SLUG = "the-game-awards-2026"
AFTER = datetime(2026, 12, 22, 21)


def _ballot(db_session, picks):
    user = db_session.query(models.User).filter_by(username="testuser").one()
    row = models.AwardBallot(user_id=user.id, show=SLUG, picks=json.dumps(picks))
    db_session.add(row)
    db_session.commit()
    return row


def test_every_category_has_a_winner_from_its_own_nominees(db_session):
    show = awards.get(SLUG)
    for category in awards.categories(show):
        assert category["winner"] in {nominee["key"] for nominee in category["nominees"]}, category["name"]
    decided = awards.results(db_session, SLUG)
    assert len(decided) == 30
    assert awards.state(show, len(decided), AFTER) == "results"
    assert list(decided.values()).count("grand-theft-auto-vi") == 6  # and Best Performance, listed by performer
    assert decided["best-performance"] == "manni-l-perez"


def test_the_page_names_the_winners(client, monkeypatch):
    monkeypatch.setattr(awards, "_now", lambda: AFTER)
    html = client.get(f"/awards/{SLUG}").text
    assert "THE WINNERS" in html and "WINNERS COMING IN" not in html
    assert html.count('<span class="aw-nom__won">Winner</span>') == 30
    assert "Who won" in html and "Winners in" in client.get("/awards").text
    # The guide library describes the show as it stands, not as an open ballot.
    assert "The Game Awards 2026 are on December 10" not in client.get("/guides").text


def test_a_saved_ballot_is_scored_and_its_owner_told_once(authenticated_client, db_session, monkeypatch):
    monkeypatch.setattr(awards, "_now", lambda: AFTER)
    _ballot(db_session, {"game-of-the-year": "grand-theft-auto-vi", "best-esports-athlete": "chovy"})
    state = authenticated_client.get(f"/api/awards/{SLUG}").json()
    assert state["state"] == "results"
    assert state["score"] == {"correct": 1, "judged": 2, "decided": 30}
    assert "You called 1 of 2." in authenticated_client.get(f"/awards/{SLUG}").text
    assert awards.send_notices(db_session, AFTER)["results"] == 1
    assert awards.send_notices(db_session, AFTER)["results"] == 0
    note = db_session.query(models.Notification).filter_by(type="awards_results").one()
    assert "You called 1 of 2" in note.message
