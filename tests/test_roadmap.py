"""The /roadmap vote (Dec 2026): members back ideas, supporters' backing counts three, a finished month
is settled once and its winner's backers hear about it."""
from datetime import datetime, timedelta

import pytest

from app import auth, models, roadmap as rm
from tests.test_founding_supporters import CHROME, counted, member, pay, setup  # noqa: F401  (autouse Ko-fi token)


def signed_in(client, user):
    client.cookies.set(auth.AUTH_COOKIE_NAME, auth.create_user_access_token(user))
    return client


def idea(db, key):
    rm.ensure_seeds(db)
    return db.query(models.RoadmapIdea).filter_by(key=key).one()


def post(client, path, **data):
    return client.post(path, data=data, headers=CHROME, follow_redirects=False)


def test_guest_sees_the_ballot_and_static_sections(client, db_session):
    page = client.get("/roadmap", headers=CHROME)
    assert page.status_code == 200
    text = page.text
    assert "Vote on what gets built next" in text
    for _, title, _ in rm.SEED_IDEAS:
        assert title.replace('"', "&quot;").replace("'", "&#x27;") in text
    assert "Log in to back it" in text
    assert "Recently shipped" in text and "Stability and release guardrails" in text
    assert "Want a louder vote?" in text and 'data-kofi-place="roadmap"' in text
    assert "/supporters?from=roadmap" in text
    assert page.headers["Cache-Control"] == "private, no-cache"
    assert counted("roadmap_seen") == 1
    # Seeds are added once.
    client.get("/roadmap", headers=CHROME)
    assert db_session.query(models.RoadmapIdea).count() == len(rm.SEED_IDEAS)


def test_member_backs_up_to_three_and_takes_one_back(client, db_session):
    ana = member(db_session, "ana")
    signed_in(client, ana)
    keys = [key for key, _, _ in rm.SEED_IDEAS]
    ids = [idea(db_session, key).id for key in keys]
    for idea_id in ids[:3]:
        response = post(client, "/roadmap/back", idea=str(idea_id))
        assert response.status_code == 303
        assert response.headers["location"] == f"/roadmap?done=backed#idea-{idea_id}"
    assert counted("roadmap_back") == 3
    assert post(client, "/roadmap/back", idea=str(ids[3])).headers["location"] == "/roadmap?done=full#vote"
    assert post(client, "/roadmap/back", idea=str(ids[0])).headers["location"] == "/roadmap?done=already#vote"
    page = client.get("/roadmap?done=full", headers=CHROME).text
    assert "backed 3 of 3" in page and "Take back one of yours" in page
    assert post(client, "/roadmap/unback", idea=str(ids[0])).headers["location"] == f"/roadmap?done=unbacked#idea-{ids[0]}"
    assert post(client, "/roadmap/back", idea=str(ids[3])).status_code == 303
    assert rm.my_backing(db_session, ana) == set(ids[1:4])
    assert post(client, "/roadmap/unback", idea=str(ids[0])).headers["location"] == "/roadmap?done=notyours#vote"
    assert post(client, "/roadmap/back", idea="abc").headers["location"] == "/roadmap?done=gone#vote"


def test_guest_forms_go_to_log_in(client, db_session):
    target = idea(db_session, "rewatch-log")
    response = post(client, "/roadmap/back", idea=str(target.id))
    assert response.status_code == 303 and response.headers["location"] == "/?next=%2Froadmap#login"
    assert db_session.query(models.RoadmapVote).count() == 0


def test_supporter_backing_counts_three(client, db_session):
    ana, ben = member(db_session, "ana"), member(db_session, "ben")
    pay(client, "c-1", "ana@example.com")
    first, second = idea(db_session, "board-games"), idea(db_session, "comics")
    rm.back(db_session, ana, first.id)
    rm.back(db_session, ben, second.id)
    rows = {row["idea"].key: row for row in rm.open_ideas(db_session)}
    assert rows["board-games"]["points"] == 3 and rows["comics"]["points"] == 1
    assert rm.open_ideas(db_session)[0]["idea"].key == "board-games"
    page = signed_in(client, ana).get("/roadmap", headers=CHROME).text
    assert "Your backing counts 3 points" in page and "Want a louder vote?" not in page
    page = signed_in(client, ben).get("/roadmap", headers=CHROME).text
    assert "Want a louder vote?" in page and "worth 1 point." in page


def test_month_settles_once_with_votes_from_before_the_end(client, db_session):
    ana, ben, cat = member(db_session, "ana"), member(db_session, "ben"), member(db_session, "cat")
    spent, rewatch = idea(db_session, "spent"), idea(db_session, "rewatch-log")
    december = datetime(2026, 12, 20)
    db_session.add_all([
        models.RoadmapVote(user_id=ana.id, idea_id=spent.id, created_at=december),
        models.RoadmapVote(user_id=ben.id, idea_id=rewatch.id, created_at=december),
        models.RoadmapVote(user_id=cat.id, idea_id=rewatch.id, created_at=december),
        # Too late for December: it counts toward January.
        models.RoadmapVote(user_id=member(db_session, "dot").id, idea_id=spent.id, created_at=datetime(2027, 1, 1, 0, 5)),
        models.RoadmapVote(user_id=member(db_session, "eve").id, idea_id=spent.id, created_at=datetime(2027, 1, 1, 0, 6)),
    ])
    db_session.commit()
    assert rm.settle(db_session, now=datetime(2026, 12, 31, 23)) == []
    assert rm.settle(db_session, now=datetime(2027, 1, 2)) == ["2026-12"]
    assert rm.settle(db_session, now=datetime(2027, 1, 3)) == []
    db_session.expire_all()
    assert rewatch.status == "building" and rewatch.round_month == "2026-12"
    assert spent.status == "open"
    result = db_session.query(models.RoadmapRound).one()
    assert (result.month, result.idea_id, result.points, result.backers) == ("2026-12", rewatch.id, 2, 2)
    told = db_session.query(models.Notification).filter_by(type="roadmap").all()
    assert sorted(note.user_id for note in told) == sorted([ben.id, cat.id])
    assert "won the December roadmap vote" in told[0].message and "built in January" in told[0].message
    # Backing a winner frees that slot.
    assert rm.my_backing(db_session, ben) == set()


def test_quiet_month_is_written_down_without_a_winner(db_session):
    assert rm.settle(db_session, now=datetime(2027, 3, 5)) == ["2026-12", "2027-01", "2027-02"]
    assert db_session.query(models.RoadmapRound).filter(models.RoadmapRound.idea_id.isnot(None)).count() == 0


def test_suggestion_waits_for_the_owner(client, db_session, monkeypatch):
    ana = member(db_session, "ana")
    signed_in(client, ana)
    response = post(client, "/roadmap/suggest", title="  Log   museum\x07 visits too ", blurb="Gigs next to albums.")
    assert response.headers["location"] == "/roadmap?done=suggested#vote"
    pending = db_session.query(models.RoadmapIdea).filter_by(status="pending").one()
    assert pending.title == "Log museum visits too" and pending.suggested_by == ana.id
    assert post(client, "/roadmap/suggest", title="Another one").headers["location"] == "/roadmap?done=waiting#vote"
    assert post(client, "/roadmap/suggest", title="ab").headers["location"] == "/roadmap?done=short#vote"
    page = client.get("/roadmap", headers=CHROME).text
    assert "Your idea is waiting for a read" in page
    # Nobody else sees it yet, and a member can't act as the owner.
    assert "Log museum" not in signed_in(client, member(db_session, "ben")).get("/roadmap", headers=CHROME).text
    assert post(client, "/roadmap/owner", idea=str(pending.id), action="approve").status_code == 404
    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    boss = member(db_session, "boss")
    signed_in(client, boss)
    page = client.get("/roadmap", headers=CHROME).text
    assert "Owner tools" in page and "Log museum visits too" in page
    assert post(client, "/roadmap/owner", idea=str(pending.id), action="approve").headers["location"] == "/roadmap?done=owner#owner-heading"
    db_session.expire_all()
    assert pending.status == "open"
    page = client.get("/roadmap", headers=CHROME).text
    assert "Suggested by a member" in page


def test_owner_ships_with_a_same_site_link_and_backers_hear(client, db_session, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    boss, ana = member(db_session, "boss"), member(db_session, "ana")
    target = idea(db_session, "didnt-finish")
    rm.back(db_session, ana, target.id)
    signed_in(client, boss)
    assert post(client, "/roadmap/owner", idea=str(target.id), action="build").status_code == 303
    bad = post(client, "/roadmap/owner", idea=str(target.id), action="ship", link="https://evil.example/")
    assert bad.headers["location"] == "/roadmap?done=link#owner-heading"
    assert post(client, "/roadmap/owner", idea=str(target.id), action="ship", link="//evil.example").headers["location"].endswith("done=link#owner-heading")
    post(client, "/roadmap/owner", idea=str(target.id), action="ship", link="/changelog#didnt-finish")
    db_session.expire_all()
    assert target.status == "shipped" and target.shipped_link == "/changelog#didnt-finish"
    note = db_session.query(models.Notification).filter_by(user_id=ana.id, type="roadmap").one()
    assert note.link == "/changelog#didnt-finish" and "is out" in note.message
    page = client.get("/roadmap", headers=CHROME).text
    assert "Shipped" in page and 'href="/changelog#didnt-finish"' in page
    assert post(client, "/roadmap/owner", idea=str(target.id), action="ship").headers["location"].endswith("done=state#owner-heading")


def test_home_card_offers_the_vote_then_hides_once_backings_are_used(client, db_session):
    ana = member(db_session, "ana")
    now = datetime(2026, 12, 10, 12)
    card = rm.home(db_session, ana, now=now)
    assert card["show"] and card["status"] == "open" and card["action"]["path"] == "/roadmap#vote"
    assert "It closes on December 31." in card["line"] and "Nothing has any backing yet" in card["line"]
    for key in ("comics", "spent", "board-games"):
        rm.back(db_session, ana, idea(db_session, key).id)
    assert rm.home(db_session, ana, now=now) == {"show": False}
    # The API answers members only.
    assert client.get("/api/roadmap/home").json() == {"show": False}
    assert signed_in(client, ana).get("/api/roadmap/home").json() == {"show": False}


def test_home_card_says_closing_and_then_won(db_session):
    ana = member(db_session, "ana")
    target = idea(db_session, "where-watched")
    late = datetime(2026, 12, 27, 9)
    card = rm.home(db_session, ana, now=late)
    assert card["status"] == "closing" and "It closes in 5 days." in card["line"]
    db_session.add(models.RoadmapVote(user_id=ana.id, idea_id=target.id, created_at=late))
    db_session.commit()
    rm.settle(db_session, now=datetime(2027, 1, 1, 1))
    db_session.query(models.RoadmapRound).update({"created_at": datetime(2027, 1, 1, 1)})
    db_session.commit()
    card = rm.home(db_session, ana, now=datetime(2027, 1, 3))
    assert card["status"] == "won" and card["title"] == "Where you watched it won the vote"
    assert "built in January" in card["line"]
    assert rm.home(db_session, ana, now=datetime(2027, 1, 20))["status"] == "open"
