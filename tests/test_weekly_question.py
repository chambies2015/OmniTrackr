"""The weekly question (/weekly-question): weeks and questions, answering from your own library, who sees what,
likes, bells, the home card and the page wiring."""
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import auth, models, web_push, weekly_question as wq

ROOT = Path(__file__).resolve().parents[1]
# Wednesday December 9 2026, 17:00 UTC is noon Eastern. Question 1's week.
WEDNESDAY = datetime(2026, 12, 9, 17, 0)


def make_user(db, name, **extra):
    user = models.User(username=name, email=f"{name}@example.test", hashed_password="unused", is_active=True,
                       is_verified=True, **extra)
    db.add(user)
    db.commit()
    return user


def befriend(db, a, b):
    db.add(models.Friendship(user1_id=min(a.id, b.id), user2_id=max(a.id, b.id)))
    db.commit()


def sign_in(client, user):
    client.headers["Authorization"] = "Bearer " + auth.create_access_token({"sub": user.username, "uid": user.id})


def add(db, user, model, title, **fields):
    row = model(user_id=user.id, title=title, **fields)
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def clock(monkeypatch):
    state = {"now": WEDNESDAY}
    monkeypatch.setattr(wq, "_now", lambda: state["now"])
    return state


def answer(client, row, category="movies", **body):
    response = client.post("/api/weekly-question", json={"category": category, "item_id": row.id, **body})
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------- weeks

def test_weeks_run_monday_to_sunday_eastern_and_questions_follow_the_list():
    assert wq.EPOCH.weekday() == 0
    # Sunday 11:30 pm Eastern is still the old week; Monday 00:30 Eastern is the new one.
    assert wq.week_of(datetime(2026, 12, 14, 4, 30)) == date(2026, 12, 7)
    assert wq.week_of(datetime(2026, 12, 14, 5, 30)) == date(2026, 12, 14)
    start, end = wq.week_bounds(date(2026, 12, 7))
    assert start == datetime(2026, 12, 7, 5, 0) and end == datetime(2026, 12, 14, 5, 0)
    assert wq.question_for(date(2026, 11, 30)) is None
    first = wq.question_for(date(2026, 12, 7))
    assert first["number"] == 1 and first["key"] == wq.QUESTIONS[0][0]
    later = wq.question_for(date(2026, 12, 7) + timedelta(days=7 * len(wq.QUESTIONS)))
    assert later["key"] == wq.QUESTIONS[0][0]
    assert len(wq.KEYS) == len(wq.QUESTIONS)
    assert all(text.endswith("?") or text.endswith(".") for _, text, _ in wq.QUESTIONS)


def test_parse_week_only_takes_past_or_current_mondays(clock):
    assert wq.parse_week("2026-12-07") == date(2026, 12, 7)
    assert wq.parse_week("2026-12-08") is None  # a Tuesday
    assert wq.parse_week("2026-12-14") is None  # next week
    assert wq.parse_week("2026-11-30") is None  # before the first
    assert wq.parse_week("2026-13-01") is None
    assert wq.parse_week("٢٠٢٦-١٢-٠٧") is None


# ---------------------------------------------------------------- answering

def test_answer_hides_others_until_you_answer_then_shows_friends(client, db_session, clock):
    maya, leo, sam = (make_user(db_session, name) for name in ("maya", "leo", "sam"))
    befriend(db_session, maya, leo)
    film = add(db_session, maya, models.Movie, "Past Lives", year=2023, watched=True, rating=9.5)
    leos = add(db_session, leo, models.Book, "Piranesi", read=True)
    sams = add(db_session, sam, models.Movie, "Aftersun", watched=True)

    sign_in(client, leo)
    answer(client, leos, "books", note="Read it in one go.")
    sign_in(client, sam)
    answer(client, sams, visibility="members")

    sign_in(client, maya)
    before = client.get("/api/weekly-question").json()
    assert before["open"] is False and before["answers"] == [] and before["count"] == 2
    assert before["friends_answered"] == ["leo"]
    page = client.get("/weekly-question")
    assert page.status_code == 200 and "Piranesi" not in page.text and "Everyone else" in page.text
    assert "noindex" in page.text

    made = answer(client, film, note="The bar scene.")
    assert made["first"] is True
    after = client.get("/api/weekly-question").json()
    names = [entry["name"] for entry in after["answers"]]
    assert names == ["maya", "leo", "sam"]  # you, friends, then everyone else
    assert after["answers"][1]["note"] == "Read it in one go."
    assert after["answers"][0]["url"] == "/titles/movie/past-lives-2023"
    page = client.get("/weekly-question").text
    assert "Piranesi" in page and "Aftersun" in page and "Read it in one go." in page


def test_friends_only_answers_stay_with_friends_and_tally_has_no_names(client, db_session, clock):
    maya, leo, sam, ivy = (make_user(db_session, name) for name in ("maya", "leo", "zebulon", "ivy"))
    befriend(db_session, maya, leo)
    for user in (maya, leo, sam):
        row = add(db_session, user, models.Movie, "Aftersun", year=2022, watched=True)
        sign_in(client, user)
        answer(client, row)  # friends only by default
    ivys = add(db_session, ivy, models.Book, "Piranesi", read=True)
    sign_in(client, ivy)
    answer(client, ivys, "books")
    data = client.get("/api/weekly-question").json()
    assert [entry["name"] for entry in data["answers"]] == ["ivy"]
    assert data["hidden"] == 3
    assert data["tally"] == [{"title": "Aftersun", "year": 2022, "format": "Film", "count": 3, "image": None}]
    assert "zebulon" not in client.get("/weekly-question").text
    sign_in(client, maya)
    assert [entry["name"] for entry in client.get("/api/weekly-question").json()["answers"]] == ["maya", "leo"]


def test_only_your_own_library_and_clean_notes(client, db_session, clock):
    maya, leo = make_user(db_session, "maya"), make_user(db_session, "leo")
    theirs = add(db_session, leo, models.Movie, "Barbie")
    mine = add(db_session, maya, models.Movie, "Napoleon")
    sign_in(client, maya)
    assert client.post("/api/weekly-question", json={"category": "movies", "item_id": theirs.id}).status_code == 404
    assert client.post("/api/weekly-question", json={"category": "nope", "item_id": mine.id}).status_code == 400
    assert client.post("/api/weekly-question", json={"category": "movies", "item_id": mine.id,
                                                     "visibility": "world"}).status_code == 400
    assert client.post("/api/weekly-question", json={"category": "movies", "item_id": mine.id,
                                                     "note": "see www.spam.example.com"}).status_code == 400
    assert client.post("/api/weekly-question", json={"category": "movies", "item_id": mine.id,
                                                     "note": "x" * 201}).status_code == 400
    assert client.post("/api/weekly-question", json={"category": "movies", "item_id": 0}).status_code == 422
    saved = answer(client, mine, note="  <b>Long</b>\nbut   worth it ")
    row = db_session.query(models.WeeklyQuestionAnswer).one()
    assert row.note == "bLong/b but worth it" and saved["title"] == "Napoleon"


def test_changing_and_taking_back_an_answer(client, db_session, clock):
    maya, leo = make_user(db_session, "maya"), make_user(db_session, "leo")
    befriend(db_session, maya, leo)
    one = add(db_session, maya, models.Movie, "Napoleon")
    two = add(db_session, maya, models.Book, "Intermezzo")
    leos = add(db_session, leo, models.Movie, "Barbie")
    sign_in(client, maya)
    answer(client, one)
    sign_in(client, leo)
    answer(client, leos)
    row = db_session.query(models.WeeklyQuestionAnswer).filter_by(user_id=maya.id).one()
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").json() == {"liked": True, "nods": 1}
    sign_in(client, maya)
    # Same title, new note: the like stays.
    assert answer(client, one, note="Second thoughts")["first"] is False
    db_session.expire_all()
    assert db_session.get(models.WeeklyQuestionAnswer, row.id).nods == 1
    # A different title: the likes were for the old one.
    answer(client, two, "books")
    db_session.expire_all()
    changed = db_session.get(models.WeeklyQuestionAnswer, row.id)
    assert changed.title == "Intermezzo" and changed.nods == 0
    assert db_session.query(models.WeeklyQuestionNod).count() == 0
    # Deleting the library title afterwards doesn't change the answer.
    db_session.delete(two)
    db_session.commit()
    assert client.get("/api/weekly-question").json()["mine"]["title"] == "Intermezzo"
    assert client.delete("/api/weekly-question").status_code == 200
    assert client.delete("/api/weekly-question").status_code == 404
    assert db_session.query(models.WeeklyQuestionAnswer).filter_by(user_id=maya.id).count() == 0


def test_likes_follow_who_can_see_the_answer(client, db_session, clock):
    maya, leo, sam = (make_user(db_session, name) for name in ("maya", "leo", "sam"))
    befriend(db_session, maya, leo)
    mine = add(db_session, maya, models.Movie, "Napoleon")
    sign_in(client, maya)
    answer(client, mine)
    row = db_session.query(models.WeeklyQuestionAnswer).one()
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").status_code == 400  # your own
    sign_in(client, sam)
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").status_code == 404  # not a friend
    sign_in(client, leo)
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").status_code == 403  # answer first
    leos = add(db_session, leo, models.Movie, "Barbie")
    answer(client, leos)
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").json()["nods"] == 1
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").json()["nods"] == 1
    bell = db_session.query(models.Notification).filter_by(user_id=maya.id, type=wq.NOTE_NOD).one()
    assert "leo liked your answer" in bell.message
    assert client.delete(f"/api/weekly-question/answers/{row.id}/like").json() == {"liked": False, "nods": 0}
    assert client.put("/api/weekly-question/answers/999999/like").status_code == 404
    # Past weeks: anyone who can see it can like it without answering that week.
    clock["now"] = WEDNESDAY + timedelta(days=7)
    sign_in(client, leo)
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").json()["nods"] == 1


def test_friend_bell_when_a_friend_answers_after_you(client, db_session, clock):
    maya, leo, sam = (make_user(db_session, name) for name in ("maya", "leo", "sam"))
    befriend(db_session, maya, leo)
    befriend(db_session, maya, sam)
    sign_in(client, maya)
    answer(client, add(db_session, maya, models.Movie, "Napoleon"))
    assert db_session.query(models.Notification).filter_by(type=wq.NOTE_FRIEND).count() == 0
    sign_in(client, leo)
    answer(client, add(db_session, leo, models.Movie, "Barbie"))
    sign_in(client, sam)
    answer(client, add(db_session, sam, models.Movie, "Aftersun"))
    bells = db_session.query(models.Notification).filter_by(user_id=maya.id, type=wq.NOTE_FRIEND).all()
    assert len(bells) == 1 and bells[0].message.startswith("leo answered") and bells[0].link == "/weekly-question"
    assert web_push.topic_of(wq.NOTE_FRIEND) == "weekly_question"


def test_monday_bell_only_for_recent_answerers_once_a_week(client, db_session, clock):
    maya, leo, gone = (make_user(db_session, name) for name in ("maya", "leo", "gone"))
    sign_in(client, maya)
    answer(client, add(db_session, maya, models.Movie, "Napoleon"))
    sign_in(client, gone)
    answer(client, add(db_session, gone, models.Movie, "Barbie"))
    gone.is_active = False
    db_session.commit()
    # Monday December 14, 8 am Eastern: too early.
    assert wq.send_monday_bells(db_session, now=datetime(2026, 12, 14, 13, 0))["sent"] == 0
    assert wq.send_monday_bells(db_session, now=datetime(2026, 12, 14, 14, 30))["sent"] == 1
    assert wq.send_monday_bells(db_session, now=datetime(2026, 12, 14, 15, 30))["sent"] == 0
    bell = db_session.query(models.Notification).filter_by(type=wq.NOTE_NEW).one()
    assert bell.user_id == maya.id and wq.QUESTIONS[1][1] in bell.message
    # Wednesday is too late for a "new question" bell.
    assert wq.send_monday_bells(db_session, now=datetime(2026, 12, 23, 15, 0))["sent"] == 0
    assert leo.id not in {row.user_id for row in db_session.query(models.Notification)}


# ---------------------------------------------------------------- pages and the home card

def test_home_card_new_then_news_then_done(client, db_session, clock):
    maya, leo = make_user(db_session, "maya"), make_user(db_session, "leo")
    befriend(db_session, maya, leo)
    sign_in(client, maya)
    assert client.get("/api/weekly-question/home").json() == {"show": False}  # nothing to answer with
    film = add(db_session, maya, models.Movie, "Napoleon")
    card = client.get("/api/weekly-question/home").json()
    assert card["status"] == "new" and card["question"] == wq.QUESTIONS[0][1] and card["path"] == "/weekly-question"
    answer(client, film)
    assert client.get("/api/weekly-question/home").json()["status"] == "done"
    clock["now"] = WEDNESDAY + timedelta(hours=1)
    sign_in(client, leo)
    answer(client, add(db_session, leo, models.Movie, "Barbie"))
    clock["now"] = WEDNESDAY + timedelta(hours=2)
    sign_in(client, maya)
    news = client.get("/api/weekly-question/home").json()
    assert news["status"] == "news" and "leo" in news["line"]
    client.get("/weekly-question")
    assert client.get("/api/weekly-question/home").json()["status"] == "done"


def test_past_week_pages_and_answer_book(client, db_session, clock):
    maya = make_user(db_session, "maya")
    sign_in(client, maya)
    answer(client, add(db_session, maya, models.Movie, "Napoleon"), note="Big battles")
    clock["now"] = WEDNESDAY + timedelta(days=7)
    page = client.get("/weekly-question").text
    assert "Your answers so far" in page and "/weekly-question/2026-12-07" in page
    past = client.get("/weekly-question/2026-12-07")
    assert past.status_code == 200 and "Big battles" in past.text and "ANSWERS ARE IN" in past.text
    assert client.get("/weekly-question/2026-12-14", follow_redirects=False).status_code == 307
    assert client.get("/weekly-question/2026-12-21").status_code == 404
    assert client.get("/weekly-question/not-a-week").status_code == 404
    client.headers.pop("Authorization", None)
    client.cookies.clear()
    guest = client.get("/weekly-question/2026-12-07")
    assert guest.status_code == 200 and "Big battles" not in guest.text and "Sign in to see the answers" in guest.text
    assert client.get("/api/weekly-question").status_code == 401


def test_guest_page_and_wiring(client, db_session, clock):
    page = client.get("/weekly-question")
    assert page.status_code == 200 and wq.QUESTIONS[0][1].replace("'", "&#x27;") in page.text
    assert "noindex" in page.text and "Sign up free" in page.text
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert '<section id="weeklyQuestionHome"' in index and "/static/weekly-question-home.js?v=" in index
    auth_js = (ROOT / "app" / "static" / "auth.js").read_text(encoding="utf-8")
    assert "weekly-question" in auth_js
    from app import site_chrome
    from app.routers import home_bundle
    assert "/api/weekly-question/home" in home_bundle.ALLOWED_PATHS
    assert any(href == "/weekly-question" for _, _, href in site_chrome.NAV_ITEMS)
    layout = (ROOT / "app" / "static" / "home-layout.js").read_text(encoding="utf-8")
    assert "'#weekly-question': 'weeklyQuestionHome'" in layout
    for name in ("weekly-question.js", "weekly-question-home.js"):
        assert "innerHTML" not in (ROOT / "app" / "static" / name).read_text(encoding="utf-8")


def test_deleting_a_member_takes_their_answers_and_likes(client, db_session, clock):
    maya, leo = make_user(db_session, "maya"), make_user(db_session, "leo")
    befriend(db_session, maya, leo)
    sign_in(client, maya)
    answer(client, add(db_session, maya, models.Movie, "Napoleon"))
    sign_in(client, leo)
    answer(client, add(db_session, leo, models.Movie, "Barbie"))
    row = db_session.query(models.WeeklyQuestionAnswer).filter_by(user_id=maya.id).one()
    client.put(f"/api/weekly-question/answers/{row.id}/like")
    maya.is_active = False
    db_session.commit()
    data = client.get("/api/weekly-question").json()
    assert [entry["name"] for entry in data["answers"]] == ["leo"] and data["count"] == 1
