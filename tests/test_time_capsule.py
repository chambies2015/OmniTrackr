"""Time capsules: sealing one, nothing readable until it opens, notes tucked in with and without an account,
opening day (bell, email, then and now), the share link and its pictures, and the home card."""
import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import auth, models, time_capsule as tc

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 3, 15, 0)


def make_user(db, name, **extra):
    user = models.User(username=name, email=f"{name}@example.test", hashed_password="unused", is_active=True,
                       is_verified=True, **extra)
    db.add(user)
    db.commit()
    return user


def sign_in(client, user):
    client.headers["Authorization"] = "Bearer " + auth.create_access_token({"sub": user.username, "uid": user.id})


def sign_out(client):
    client.headers.pop("Authorization", None)
    client.cookies.clear()


class Clock:
    def __init__(self, monkeypatch, at):
        self.at = at
        monkeypatch.setattr(tc, "_now", lambda: self.at)


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch, NOW)


def movie(db, user, title, watched=False, poster=None):
    row = models.Movie(user_id=user.id, title=title, year=2024, watched=watched, poster_url=poster)
    db.add(row)
    db.commit()
    return row


def seal(client, user, **extra):
    sign_in(client, user)
    body = {"letter": "Dear me,\nYou were deep into Severance.", "answers": {"guess": "Season three gets announced."},
            "length": "month", "tz_minutes": 0, **extra}
    response = client.post("/api/time-capsule", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def capsule_of(db, capsule_id):
    db.expire_all()
    return db.get(models.TimeCapsule, capsule_id)


# ---------------------------------------------------------------- dates

def test_opening_day_is_months_later_at_nine_local():
    assert tc.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert tc.add_months(date(2026, 12, 3), 12) == date(2027, 12, 3)
    day, at = tc.opening("three", 0, NOW)
    assert day == date(2027, 3, 3) and at == datetime(2027, 3, 3, 9, 0)
    # Someone in New York (UTC-5) late on December 3 local is already December 4 in UTC; their day counts.
    day, at = tc.opening("month", -300, datetime(2026, 12, 4, 3, 0))
    assert day == date(2027, 1, 3) and at == datetime(2027, 1, 3, 14, 0)
    with pytest.raises(tc.CapsuleError):
        tc.opening("forever", 0, NOW)


# ---------------------------------------------------------------- sealing

def test_sealing_keeps_the_letter_answers_promises_and_a_snapshot(client, db_session, clock):
    maya = make_user(db_session, "maya")
    dune = movie(db_session, maya, "Dune: Part Two")
    movie(db_session, maya, "Paddington 2", watched=True)
    made = seal(client, maya, promises=[{"category": "movies", "id": dune.id}], name="Maya")
    capsule = capsule_of(db_session, made["id"])
    assert capsule.name == "Maya" and capsule.token and capsule.opens_on == date(2027, 1, 3)
    assert tc.promises_of(capsule) == [{"category": "movies", "id": dune.id, "title": "Dune: Part Two"}]
    assert tc.snapshot_of(capsule)["formats"]["movies"] == [2, 1]
    assert [a["key"] for a in tc.answers_of(capsule)] == ["guess"]
    assert made["path"] == f"/time-capsule/{capsule.id}"


def test_an_empty_capsule_and_someone_elses_titles_are_refused(client, db_session, clock):
    maya = make_user(db_session, "maya")
    sam = make_user(db_session, "sam")
    theirs = movie(db_session, sam, "Not yours")
    sign_in(client, maya)
    empty = client.post("/api/time-capsule", json={"letter": "  ", "answers": {}, "length": "year"})
    assert empty.status_code == 422 and "empty capsule" in empty.json()["detail"]
    made = seal(client, maya, promises=[{"category": "movies", "id": theirs.id}])
    assert tc.promises_of(capsule_of(db_session, made["id"])) == []


def test_three_waiting_at_once_is_the_most(client, db_session, clock):
    maya = make_user(db_session, "maya")
    for _ in range(tc.WAITING_MAX):
        seal(client, maya)
    fourth = client.post("/api/time-capsule", json={"letter": "One more", "length": "year"})
    assert fourth.status_code == 409


def test_nothing_inside_can_be_read_while_sealed(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya, letter="SECRET LETTER WORDS")
    page = client.get(made["path"])
    assert page.status_code == 200
    assert "SECRET LETTER WORDS" not in page.text and "Season three" not in page.text
    assert "Opens January 3, 2027" in page.text
    listing = client.get("/api/time-capsule").json()
    assert "SECRET" not in str(listing) and listing["sealed"][0]["inside"] == "a letter and 1 answer"
    capsule = capsule_of(db_session, made["id"])
    shared = client.get(tc.path_for(capsule))
    assert "SECRET LETTER WORDS" not in shared.text and "Season three" not in shared.text
    # The bell note and the API can't open it early either.
    assert client.post(f"/api/time-capsule/{capsule.id}/read").json() == {"first": False}
    patch = client.patch(f"/api/time-capsule/{capsule.id}", json={"show_inside": True})
    assert patch.status_code == 409


def test_other_members_cannot_see_or_change_your_capsule(client, db_session, clock):
    maya = make_user(db_session, "maya")
    sam = make_user(db_session, "sam")
    made = seal(client, maya)
    sign_in(client, sam)
    assert client.get(made["path"]).status_code == 404
    assert client.delete(f"/api/time-capsule/{made['id']}").status_code == 404
    assert client.post(f"/api/time-capsule/{made['id']}/link").status_code == 404
    assert client.patch(f"/api/time-capsule/{made['id']}", json={"notes_open": False}).status_code == 404


# ---------------------------------------------------------------- notes

def test_guests_and_members_tuck_notes_in_and_the_owner_hears_but_cannot_read(client, db_session, clock):
    maya = make_user(db_session, "maya")
    sam = make_user(db_session, "sam")
    made = seal(client, maya)
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    guest = client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Priya", "note": "You'll have rewatched it"})
    assert guest.status_code == 200 and guest.json() == {"new": True}
    sign_in(client, sam)
    assert client.post(f"/api/time-capsule/s/{token}/notes", json={"note": "First try"}).json() == {"new": True}
    assert client.post(f"/api/time-capsule/s/{token}/notes", json={"note": "Changed"}).json() == {"new": False}
    capsule = capsule_of(db_session, made["id"])
    assert tc.note_count(db_session, capsule) == 2
    assert tc.notes_for_owner(db_session, capsule, NOW) == []
    bell = db_session.query(models.Notification).filter_by(user_id=maya.id, type="capsule_note").all()
    assert len(bell) == 1 and "January 3, 2027" in bell[0].message
    sign_in(client, maya)
    own = client.post(f"/api/time-capsule/s/{token}/notes", json={"note": "Hi me"})
    assert own.status_code == 403


def test_notes_with_links_bots_and_too_many_from_one_address(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    link = client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Spam", "note": "visit www.spam.example"})
    assert link.status_code == 422
    bot = client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Bot", "note": "hello", "website": "x"})
    assert bot.status_code == 200
    for index in range(tc.GUEST_PER_ADDRESS):
        assert client.post(f"/api/time-capsule/s/{token}/notes",
                           json={"name": f"G{index}", "note": "a note"}).status_code == 200
    assert client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "G", "note": "again"}).status_code == 429
    assert tc.note_count(db_session, capsule_of(db_session, made["id"])) == tc.GUEST_PER_ADDRESS


def test_notes_off_and_link_off(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    assert client.patch(f"/api/time-capsule/{made['id']}", json={"notes_open": False}).status_code == 200
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    assert client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "P", "note": "hi there"}).status_code == 409
    sign_in(client, maya)
    assert client.delete(f"/api/time-capsule/{made['id']}/link").status_code == 200
    sign_out(client)
    assert client.get(f"/time-capsule/s/{token}").status_code == 404


# ---------------------------------------------------------------- opening day

def run(now, sender, monkeypatch, db_factory):
    monkeypatch.setattr(tc, "allowance", lambda db, at: 10)
    return asyncio.run(tc.run_once(db_factory, now=now, sender=sender))


def test_opening_day_rings_the_bell_and_sends_one_email(client, db_session, clock, monkeypatch):
    from tests.conftest import TestingSessionLocal
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    sent = []

    async def sender(to, subject, html, unsubscribe_url):
        sent.append((to, subject, html))

    assert run(datetime(2027, 1, 3, 8, 59), sender, monkeypatch, TestingSessionLocal)["opened"] == 0
    result = run(datetime(2027, 1, 3, 9, 5), sender, monkeypatch, TestingSessionLocal)
    assert result["opened"] == 1 and result["sent"] == 1
    assert sent[0][0] == "maya@example.test" and "from December 3, 2026 is open" in sent[0][1]
    assert "utm_campaign=time-capsule" in sent[0][2] and "Unsubscribe" in sent[0][2]
    assert "Severance" not in sent[0][2]  # the letter never goes in an email
    assert run(datetime(2027, 1, 3, 12, 0), sender, monkeypatch, TestingSessionLocal)["sent"] == 0
    bell = db_session.query(models.Notification).filter_by(user_id=maya.id, type="capsule_open").all()
    assert len(bell) == 1 and bell[0].link == made["path"]


def test_a_very_late_opening_skips_the_email_but_not_the_bell(client, db_session, clock, monkeypatch):
    from tests.conftest import TestingSessionLocal
    maya = make_user(db_session, "maya")
    seal(client, maya)
    sent = []

    async def sender(to, subject, html, unsubscribe_url):
        sent.append(subject)

    result = run(datetime(2027, 2, 1), sender, monkeypatch, TestingSessionLocal)
    assert result["opened"] == 1 and result["sent"] == 0 and not sent


def test_opened_capsule_shows_everything_then_and_now(client, db_session, clock):
    maya = make_user(db_session, "maya")
    dune = movie(db_session, maya, "Dune: Part Two")
    arrival = movie(db_session, maya, "Arrival")
    made = seal(client, maya, letter="SECRET LETTER WORDS",
                promises=[{"category": "movies", "id": dune.id}, {"category": "movies", "id": arrival.id}])
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Priya", "note": "Did you finish Dune?"})
    dune.watched = True
    movie(db_session, maya, "Heat", watched=True)
    db_session.commit()
    clock.at = datetime(2027, 1, 3, 10, 0)
    sign_in(client, maya)
    page = client.get(made["path"])
    assert "SECRET LETTER WORDS" in page.text and "Season three gets announced." in page.text
    assert "1 of 2 done." in page.text and "Watched it" in page.text and "Still on your list" in page.text
    assert "2 titles finished since you sealed it" in page.text
    assert "Did you finish Dune?" in page.text and "Priya" in page.text
    assert client.post(f"/api/time-capsule/{made['id']}/read").json() == {"first": True}
    assert client.post(f"/api/time-capsule/{made['id']}/read").json() == {"first": False}


def test_the_link_shows_answers_only_when_asked_and_never_the_letter(client, db_session, clock):
    maya = make_user(db_session, "maya")
    dune = movie(db_session, maya, "Dune: Part Two")
    made = seal(client, maya, letter="SECRET LETTER WORDS", promises=[{"category": "movies", "id": dune.id}])
    token = capsule_of(db_session, made["id"]).token
    clock.at = datetime(2027, 1, 4)
    sign_out(client)
    closed = client.get(f"/time-capsule/s/{token}")
    assert "Opened January 3, 2027" in closed.text and "Season three" not in closed.text
    assert client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Late", "note": "hello"}).status_code == 409
    sign_in(client, maya)
    assert client.patch(f"/api/time-capsule/{made['id']}", json={"show_inside": True}).status_code == 200
    sign_out(client)
    shown = client.get(f"/time-capsule/s/{token}")
    assert "Season three gets announced." in shown.text and "Dune: Part Two" in shown.text
    assert "SECRET LETTER WORDS" not in shown.text
    assert "noindex" in shown.headers["x-robots-tag"]
    # A promise on a shelf the owner later made private drops off the public view.
    maya = db_session.get(models.User, maya.id)
    maya.movies_private = True
    db_session.commit()
    assert "Dune: Part Two" not in client.get(f"/time-capsule/s/{token}").text


def test_owner_can_hide_and_delete_notes_once_open(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    client.post(f"/api/time-capsule/s/{token}/notes", json={"name": "Priya", "note": "A note"})
    note = db_session.query(models.TimeCapsuleNote).first()
    sign_in(client, maya)
    assert client.patch(f"/api/time-capsule/{made['id']}/notes/{note.id}", json={"action": "hide"}).status_code == 409
    clock.at = datetime(2027, 1, 4)
    assert client.patch(f"/api/time-capsule/{made['id']}/notes/{note.id}", json={"action": "hide"}).json() == \
        {"status": "hidden"}
    assert client.delete(f"/api/time-capsule/{made['id']}/notes/{note.id}").status_code == 200
    assert db_session.query(models.TimeCapsuleNote).count() == 0


# ---------------------------------------------------------------- pages, pictures and the home card

def test_guide_page_for_visitors_has_the_draft_form_and_guide(client, db_session):
    sign_out(client)
    page = client.get("/time-capsule")
    assert page.status_code == 200
    assert "Write to the person you" in page.text and 'data-capsule-form data-member="0"' in page.text
    assert "How an OmniTrackr time capsule works" in page.text
    assert "/static/time-capsule.js?v=" in page.text
    assert "style=" not in page.text.split("<main", 1)[-1].split("</main>", 1)[0]


def test_member_page_lists_capsules_and_offers_titles(client, db_session, clock):
    maya = make_user(db_session, "maya")
    movie(db_session, maya, "Dune: Part Two")
    seal(client, maya)
    page = client.get("/time-capsule")
    assert "Your time capsules" in page.text and "Opens in 31 days" in page.text
    assert 'value="movies:' in page.text and "Dune: Part Two" in page.text


def test_share_pictures_render(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    token = capsule_of(db_session, made["id"]).token
    sign_out(client)
    page = client.get(f"/time-capsule/s/{token}")
    assert f"/time-capsule/s/{token}/card.png?v=" in page.text
    for picture in ("card.png", "story.png"):
        response = client.get(f"/time-capsule/s/{token}/{picture}")
        assert response.status_code == 200 and response.headers["content-type"] == "image/png"
        assert response.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_pictures_render_for_every_state():
    from app import time_capsule_card
    sealed = {"name": "A very long name for an envelope", "open": False, "sealed_on": "December 3, 2026",
              "opens_on": "December 3, 2027", "wait": "Opens in 12 months", "notes": 3, "notes_open": True,
              "kept": None, "promised": None}
    opened = {**sealed, "open": True, "wait": "", "notes_open": False, "kept": 2, "promised": 3}
    for facts in (sealed, opened, {**sealed, "notes": 0, "notes_open": False}):
        assert time_capsule_card.render(facts)[:4] == b"\x89PNG"
        assert time_capsule_card.render_story(facts)[:4] == b"\x89PNG"


def test_home_card_offers_counts_down_then_says_it_is_open(client, db_session, clock):
    maya = make_user(db_session, "maya")
    sign_in(client, maya)
    assert client.get("/api/time-capsule/home").json() == {"show": False}  # an empty library
    for title in ("A", "B", "C"):
        movie(db_session, maya, title)
    offer = client.get("/api/time-capsule/home").json()
    assert offer["stage"] == "start" and offer["action"]["path"] == "/time-capsule"
    made = seal(client, maya)
    waiting = client.get("/api/time-capsule/home").json()
    assert waiting["stage"] == "sealed" and waiting["title"] == "Opens in 31 days"
    clock.at = datetime(2027, 1, 3, 9, 30)
    ready = client.get("/api/time-capsule/home").json()
    assert ready["stage"] == "open" and ready["status"] == "new" and ready["action"]["path"] == made["path"]
    client.post(f"/api/time-capsule/{made['id']}/read")
    assert client.get("/api/time-capsule/home").json()["stage"] == "start"


def test_deleting_a_sealed_capsule_throws_it_away(client, db_session, clock):
    maya = make_user(db_session, "maya")
    made = seal(client, maya)
    assert client.delete(f"/api/time-capsule/{made['id']}").status_code == 200
    assert db_session.query(models.TimeCapsule).count() == 0


def test_site_wiring():
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert '<section id="timeCapsuleHome"' in index and "/static/time-capsule-home.js?v=" in index
    auth_js = (ROOT / "app" / "static" / "auth.js").read_text(encoding="utf-8")
    assert "time-capsule" in auth_js
    from app import web_push
    assert web_push.wants(None, "capsule_open") and web_push.wants(None, "capsule_note")
    from app import funnel
    assert {"capsule_shared", "capsule_story_saved", "capsule_signup_clicked"} <= funnel.CLIENT_EVENTS
