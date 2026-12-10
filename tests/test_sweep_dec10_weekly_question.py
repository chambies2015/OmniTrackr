"""Dec 10 2026 sweep of the weekly question (PR #398): Monday rollover, the "kept between friends" count, likes
left behind by a taken-back answer, the home card count, odd ids in URLs."""
import json
import re
from datetime import datetime

from app import models, weekly_question as wq
from tests.test_weekly_question import WEDNESDAY, add, answer, befriend, clock, make_user, sign_in  # noqa: F401

SUNDAY_LATE = datetime(2026, 12, 14, 4, 59)    # Sunday 11:59 pm Eastern, question 1's week
MONDAY_EARLY = datetime(2026, 12, 14, 5, 1)    # Monday 12:01 am Eastern, question 2's week


def _page_week(html):
    block = re.search(r'id="wqChoices"[^>]*>(.*?)</script>', html, re.S).group(1)
    return json.loads(block)["week"]


def test_a_pick_made_on_sunday_night_is_not_saved_as_mondays_answer(client, db_session, clock):
    ann = make_user(db_session, "ann")
    sign_in(client, ann)
    heat = add(db_session, ann, models.Movie, "Heat")
    clock["now"] = SUNDAY_LATE
    week = _page_week(client.get("/weekly-question").text)
    assert week == "2026-12-07"
    clock["now"] = MONDAY_EARLY
    response = client.post("/api/weekly-question", json={"category": "movies", "item_id": heat.id, "week": week})
    assert response.status_code == 409
    assert "new question" in response.json()["detail"]
    assert db_session.query(models.WeeklyQuestionAnswer).count() == 0
    # The reloaded page carries the new week and saves.
    week = _page_week(client.get("/weekly-question").text)
    assert week == "2026-12-14"
    assert answer(client, heat, week=week)["first"] is True


def test_pages_from_before_the_week_field_still_save(client, db_session, clock):
    ann = make_user(db_session, "ann")
    sign_in(client, ann)
    heat = add(db_session, ann, models.Movie, "Heat")
    assert answer(client, heat)["first"] is True
    bad = client.post("/api/weekly-question", json={"category": "movies", "item_id": heat.id, "week": "x" * 11})
    assert bad.status_code == 422


def test_answers_past_the_drawn_limit_are_not_called_friends_only(client, db_session, clock):
    viewer = make_user(db_session, "viewer")
    sign_in(client, viewer)
    heat = add(db_session, viewer, models.Movie, "Heat")
    monday = wq.week_of(WEDNESDAY)
    for number in range(wq.SHOWN_LIMIT + 5):
        other = make_user(db_session, f"open{number}")
        db_session.add(models.WeeklyQuestionAnswer(user_id=other.id, week_start=monday, category="movies",
                                                   title=f"Film {number}", visibility="members", created_at=WEDNESDAY))
    for number in range(3):
        other = make_user(db_session, f"shut{number}")
        db_session.add(models.WeeklyQuestionAnswer(user_id=other.id, week_start=monday, category="movies",
                                                   title=f"Shut {number}", visibility="friends", created_at=WEDNESDAY))
    db_session.commit()
    answer(client, heat)
    data = client.get("/api/weekly-question").json()
    assert data["hidden"] == 3
    assert "3 more people answered and kept it between their friends" in client.get("/weekly-question").text


def test_taking_an_answer_back_takes_its_likes_with_it(client, db_session, clock):
    ann, bob = make_user(db_session, "ann"), make_user(db_session, "bob")
    befriend(db_session, ann, bob)
    heat = add(db_session, ann, models.Movie, "Heat")
    alien = add(db_session, bob, models.Movie, "Alien")
    sign_in(client, bob)
    answer(client, alien)
    sign_in(client, ann)
    mine = answer(client, heat)
    assert mine["first"]
    row = db_session.query(models.WeeklyQuestionAnswer).filter_by(user_id=ann.id).one()
    sign_in(client, bob)
    assert client.put(f"/api/weekly-question/answers/{row.id}/like").json()["nods"] == 1
    sign_in(client, ann)
    assert client.delete("/api/weekly-question").status_code == 200
    db_session.expire_all()
    assert db_session.query(models.WeeklyQuestionNod).count() == 0


def test_home_card_count_leaves_out_deactivated_members(client, db_session, clock):
    ann = make_user(db_session, "ann")
    add(db_session, ann, models.Movie, "Heat")
    gone = make_user(db_session, "gone")
    gone_row = add(db_session, gone, models.Movie, "Alien")
    sign_in(client, gone)
    answer(client, gone_row)
    gone.is_active = False
    db_session.commit()
    sign_in(client, ann)
    card = client.get("/api/weekly-question/home").json()
    assert "answered so far" not in card["line"]


def test_odd_ids_and_weeks_in_urls_never_500(client, db_session, clock):
    ann = make_user(db_session, "ann")
    sign_in(client, ann)
    for path in ("/api/weekly-question/answers/１/like", "/api/weekly-question/answers/٣/like",
                 "/api/weekly-question/answers/99999999999999999999/like"):
        assert client.put(path).status_code in (404, 422)
    for week in ("２０２６-12-07", "9999-12-06", "0001-01-01", "2026-12-08", "2026-02-30"):
        assert client.get(f"/weekly-question/{week}").status_code == 404
    for body in ({"category": "movies", "item_id": "１"}, {"category": "nope", "item_id": 1},
                 {"category": ["movies"], "item_id": 1}, {"category": "movies", "item_id": 1, "week": 7}):
        assert client.post("/api/weekly-question", json=body).status_code in (400, 404, 422)


def test_long_unbroken_titles_and_names_wrap_on_phones():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "app/static/weekly-question.css").read_text()
    assert "grid-template-columns: minmax(0, 1fr)" in css
    rule = re.search(r"([^{}]*)\{\s*overflow-wrap: anywhere;\s*\}", css)
    assert rule and ".wq-answer__title" in rule.group(1) and ".wq-answer__who" in rule.group(1)
    assert re.search(r"\.wq-cover \{[^}]*align-self: flex-start", css)


def test_the_page_script_sends_the_week_it_was_drawn_for():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app/static/weekly-question.js").read_text()
    assert "week: typeof start.week === 'string'" in js
