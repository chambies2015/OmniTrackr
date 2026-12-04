"""Taste quiz for friends (/know-me): questions written from a library, the link, playing with and without an
account, the board, the owner's controls, the home card and the share picture."""
import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest

from app import auth, know_me as km, models

ROOT = Path(__file__).resolve().parents[1]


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


LIBRARY = [
    (models.Movie, "Past Lives", 9.5, True), (models.Movie, "Barbie", 6.0, True), (models.Movie, "Napoleon", 3.0, True),
    (models.Movie, "The Holdovers", 9.0, True), (models.Movie, "Oppenheimer", 7.0, True),
    (models.Movie, "Aftersun", None, False),
    (models.Book, "Fourth Wing", 5.0, True), (models.Book, "Project Hail Mary", 8.5, True),
    (models.Book, "Intermezzo", None, False), (models.Book, "Piranesi", 9.0, True),
]


def fill(db, user, rows=LIBRARY):
    for model, title, rating, done in rows:
        flag = "watched" if model is models.Movie else "read"
        db.add(model(user_id=user.id, title=title, rating=rating, **{flag: done}))
    db.commit()


def make_quiz(client, user, **body):
    sign_in(client, user)
    response = client.post("/api/know-me", json={"name": "Maya", "seed": 7, **body})
    assert response.status_code == 200, response.text
    return response.json()


def token_of(path):
    return path.rsplit("/", 1)[1]


def page_data(html):
    raw = re.search(r'<script type="application/json" id="knowMeData"[^>]*>(.*?)</script>', html, re.S).group(1)
    return json.loads(raw)


def test_sample_quiz_has_ten_fair_questions():
    questions = km.sample_questions()
    assert len(questions) == km.QUESTIONS_TARGET
    for question in questions:
        assert 0 <= question["answer"] < len(question["options"])
        assert question["prompt"] and question["reveal"]
    kinds = {question["type"] for question in questions}
    assert {"higher", "feeling", "stranger"} <= kinds


def test_builder_keeps_score_gaps_and_strangers_outside_the_library():
    items = [dict(item, id=index + 1) for index, item in enumerate(km.SAMPLE_ITEMS)]
    by_title = {item["title"]: item for item in items}
    for seed in range(1, 40):
        for question in km.build(items, km.counts_of(items), "M", seed,
                                 decoys=lambda category: km.SAMPLE_DECOYS.get(category, [])):
            labels = [option["label"] for option in question["options"]]
            if question["type"] == "higher":
                a, b = (by_title[label]["rating"] for label in labels)
                assert abs(a - b) >= km.GAP
                assert by_title[labels[question["answer"]]]["rating"] == max(a, b)
            if question["type"] == "stranger":
                outsiders = [label for label in labels if label not in by_title]
                assert outsiders == [labels[question["answer"]]]
            if question["type"] == "highest":
                scores = [by_title[label]["rating"] for label in labels]
                assert scores[question["answer"]] == max(scores)


def test_a_small_library_is_told_to_rate_more(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya, LIBRARY[:2])
    sign_in(client, maya)
    page = client.get("/know-me")
    assert "A few more ratings first" in page.text
    response = client.post("/api/know-me", json={})
    assert response.status_code == 409


def test_making_a_quiz_stores_questions_and_the_owner_sees_answers(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    sign_in(client, maya)
    preview = client.get("/know-me")
    assert "Your questions" in preview.text and 'data-seed="' in preview.text
    made = make_quiz(client, maya)
    assert made["new"] is True and made["path"].startswith("/know-me/q/")
    quiz = db_session.query(models.KnowMeQuiz).one()
    assert quiz.name == "Maya" and len(km.questions_of(quiz)) >= km.QUESTIONS_MIN
    assert km.NAME_MARK in "".join(q["prompt"] for q in km.questions_of(quiz))  # the name is filled in when shown, so renaming works
    mine = client.get("/know-me")
    assert "Your board" in mine.text and "km-answer__mark" in mine.text and made["url"] in mine.text


def test_private_shelves_are_never_read(client, db_session):
    maya = make_user(db_session, "maya", books_private=True)
    fill(db_session, maya)
    items = km.library_items(db_session, maya)
    assert items and {item["category"] for item in items} == {"movies"}


def test_players_never_get_answers_before_answering(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    sign_out(client)
    page = client.get(made["path"])
    assert page.status_code == 200 and "noindex" in page.headers.get("x-robots-tag", "")
    data = page_data(page.text)
    assert data["mode"] == "play" and data["owner"] is False
    for question in data["questions"]:
        assert "answer" not in question and "reveal" not in question
        assert km.NAME_MARK not in question["prompt"] and "Maya" in question["prompt"]
    check = client.post(f"/api/know-me/q/{token_of(made['path'])}/check", json={"index": 0, "choice": 0})
    assert check.status_code == 200 and set(check.json()) == {"correct", "answer", "reveal"}


def test_guests_and_members_put_scores_on_the_board(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    token = token_of(made["path"])
    quiz = db_session.query(models.KnowMeQuiz).one()
    answers = [question["answer"] for question in km.questions_of(quiz)]
    sign_out(client)
    perfect = client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers, "name": "Aunt Rosa"})
    assert perfect.status_code == 200, perfect.text
    body = perfect.json()
    assert body["score"] == body["total"] == len(answers) and body["place"] == 1
    assert body["board"][0]["name"] == "Aunt Rosa"
    # A guest needs a name, and links in names are refused.
    assert client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers}).status_code == 422
    assert client.post(f"/api/know-me/q/{token}/plays",
                       json={"choices": answers, "name": "visit spam.com"}).status_code == 422
    # A form bot is answered like a person and nothing is kept.
    bot = client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers, "name": "x", "website": "y"})
    assert bot.status_code == 200
    leo = make_user(db_session, "leo")
    sign_in(client, leo)
    wrong = [(answer + 1) % 2 for answer in answers]
    played = client.post(f"/api/know-me/q/{token}/plays", json={"choices": wrong})
    assert played.status_code == 200 and played.json()["place"] == 2
    assert client.post(f"/api/know-me/q/{token}/plays", json={"choices": wrong}).status_code == 409
    assert db_session.query(models.KnowMePlay).count() == 2
    # The owner hears about it once, and can't play their own.
    notes = db_session.query(models.Notification).filter_by(user_id=maya.id, type=km.NOTE_TYPE).all()
    assert len(notes) == 1 and "Aunt Rosa" in notes[0].message
    sign_in(client, maya)
    assert client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers}).status_code == 403
    page = client.get(made["path"])
    assert page_data(page.text)["owner"] is True and "This is your quiz" in page.text


def test_guest_plays_are_capped_per_address(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    token = token_of(made["path"])
    count = len(km.questions_of(db_session.query(models.KnowMeQuiz).one()))
    sign_out(client)
    for index in range(km.GUEST_PER_ADDRESS):
        assert client.post(f"/api/know-me/q/{token}/plays",
                           json={"choices": [0] * count, "name": f"Cousin {index}"}).status_code == 200
    capped = client.post(f"/api/know-me/q/{token}/plays", json={"choices": [0] * count, "name": "Cousin 9"})
    assert capped.status_code == 429


def test_a_changed_quiz_refuses_an_old_answer_sheet(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    sign_out(client)
    short = client.post(f"/api/know-me/q/{token_of(made['path'])}/plays", json={"choices": [0], "name": "Sam"})
    assert short.status_code == 409


def test_owner_controls(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    token = token_of(made["path"])
    before = len(km.questions_of(db_session.query(models.KnowMeQuiz).one()))
    assert client.delete("/api/know-me/questions/0").status_code == 200
    db_session.expire_all()
    quiz = db_session.query(models.KnowMeQuiz).one()
    assert len(km.questions_of(quiz)) == before - 1
    assert client.patch("/api/know-me", json={"name": "Mum"}).status_code == 200
    sign_out(client)
    data = page_data(client.get(made["path"]).text)
    assert all("Maya" not in q["prompt"] for q in data["questions"])
    assert any("Mum" in q["prompt"] for q in data["questions"])
    answers = [question["answer"] for question in km.questions_of(quiz)]
    played = client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers, "name": "Sammy Q"}).json()
    sign_in(client, maya)
    # Once someone played, the questions are fixed.
    assert client.delete("/api/know-me/questions/0").status_code == 409
    assert client.patch(f"/api/know-me/plays/{played['id']}", json={"hidden": True}).status_code == 200
    sign_out(client)
    assert "Sammy Q" not in client.get(made["path"]).text
    sign_in(client, maya)
    assert "Sammy Q" in client.get("/know-me").text
    # Someone else's play id is refused.
    leo = make_user(db_session, "leo")
    fill(db_session, leo)
    make_quiz(client, leo)
    assert client.delete(f"/api/know-me/plays/{played['id']}").status_code == 404
    sign_in(client, maya)
    assert client.delete(f"/api/know-me/plays/{played['id']}").status_code == 200
    # A new set clears the board and bumps the version; the link off stops the page.
    client.post(f"/api/know-me/q/{token}/plays", json={"choices": answers, "name": "x"})
    again = client.post("/api/know-me", json={})
    assert again.status_code == 200 and again.json()["new"] is False
    db_session.expire_all()
    assert db_session.query(models.KnowMePlay).count() == 0
    assert db_session.query(models.KnowMeQuiz).filter_by(user_id=maya.id).one().version == 2
    assert client.delete("/api/know-me/link").status_code == 200
    sign_out(client)
    assert client.get(again.json()["path"]).status_code == 404
    sign_in(client, maya)
    assert client.delete("/api/know-me").status_code == 200
    assert db_session.query(models.KnowMeQuiz).filter_by(user_id=maya.id).count() == 0


def test_other_members_cannot_reach_your_quiz_controls(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    make_quiz(client, maya)
    leo = make_user(db_session, "leo")
    sign_in(client, leo)
    assert client.get("/api/know-me").json() == {"quiz": None}
    assert client.delete("/api/know-me").status_code == 404
    assert client.patch("/api/know-me", json={"name": "x"}).status_code == 404
    sign_out(client)
    assert client.get("/api/know-me").status_code == 401


def test_deleting_the_owner_removes_the_quiz_and_link(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    maya.is_active = False
    db_session.commit()
    sign_out(client)
    assert client.get(made["path"]).status_code == 404


def test_home_card_offers_then_reports_new_scores(client, db_session, monkeypatch):
    maya = make_user(db_session, "maya")
    sign_in(client, maya)
    monkeypatch.setattr(km, "_now", lambda: datetime(2026, 12, 20, 12, 0))
    assert client.get("/api/know-me/home").json() == {"show": False}
    fill(db_session, maya)
    offer = client.get("/api/know-me/home").json()
    assert offer["stage"] == "offer" and offer["action"]["path"] == "/know-me"
    monkeypatch.setattr(km, "_now", lambda: datetime(2027, 2, 1, 12, 0))
    assert client.get("/api/know-me/home").json() == {"show": False}
    made = make_quiz(client, maya)
    assert client.get("/api/know-me/home").json()["stage"] == "waiting"
    quiz = db_session.query(models.KnowMeQuiz).one()
    sign_out(client)
    client.post(f"{made['path'].replace('/know-me/q/', '/api/know-me/q/')}/plays",
                json={"choices": [q["answer"] for q in km.questions_of(quiz)], "name": "Rosa"})
    sign_in(client, maya)
    fresh = client.get("/api/know-me/home").json()
    assert fresh["status"] == "new" and "Rosa" in fresh["line"]
    client.get("/know-me")  # looking at the board marks the scores seen
    assert client.get("/api/know-me/home").json()["stage"] == "board"


def test_guest_page_and_share_picture(client, db_session):
    page = client.get("/know-me")
    assert page.status_code == 200 and "How the taste quiz works" in page.text
    assert page_data(page.text)["mode"] == "sample"
    assert "index, follow" in page.text
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    sign_out(client)
    shared = client.get(made["path"])
    assert f"{made['path']}/card.png?v=" in shared.text
    picture = client.get(f"{made['path']}/card.png")
    assert picture.status_code == 200 and picture.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get("/know-me/q/not-a-real-token-at-all/card.png").status_code == 404


def test_card_renders_with_and_without_plays():
    from app import know_me_card
    for facts in ({"name": "Dan", "questions": 10, "plays": 0},
                  {"name": "A very long name for a quiz card", "questions": 8, "plays": 12, "leader": "Rosa",
                   "best": "9/10"}):
        assert know_me_card.render(facts)[:4] == b"\x89PNG"


def test_site_wiring():
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert '<section id="knowMeHome"' in index and "/static/know-me-home.js?v=" in index
    auth_js = (ROOT / "app" / "static" / "auth.js").read_text(encoding="utf-8")
    assert "know-me" in auth_js
    from app import web_push, funnel, site_traffic
    assert web_push.wants(None, km.NOTE_TYPE)
    assert {"know_me_shared", "know_me_started", "know_me_signup_clicked"} <= funnel.CLIENT_EVENTS
    assert site_traffic.PRIVATE_LINK.match("/know-me/q/abcdefghijklmnopqrstu")
    privacy = (ROOT / "app" / "templates" / "privacy.html").read_text(encoding="utf-8")
    assert "Taste quiz:" in privacy


def test_a_shelf_made_private_later_drops_out_of_the_played_quiz(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    token = token_of(made["path"])
    stored = km.questions_of(km.mine(db_session, maya.id))
    about_books = [q for q in stored if q.get("format") == "Books"
                   or (q["type"] == "most" and any(o["label"] == "Books" for o in q["options"]))]
    assert about_books, "the seed should write at least one question about the Books shelf"
    maya.books_private = True
    db_session.commit()
    sign_out(client)
    data = page_data(client.get(made["path"]).text)
    assert len(data["questions"]) == len(stored) - len(about_books)
    shown = json.dumps(data["questions"])
    for title in ("Fourth Wing", "Project Hail Mary", "Intermezzo", "Piranesi"):
        assert title not in shown
    # Answers are checked against the same shorter list, and a full answer sheet of that length scores.
    live = km.live_questions(db_session, km.mine(db_session, maya.id))
    check = client.post(f"/api/know-me/q/{token}/check", json={"index": 0, "choice": live[0]["answer"]})
    assert check.status_code == 200 and check.json()["correct"] is True
    done = client.post(f"/api/know-me/q/{token}/plays",
                       json={"choices": [q["answer"] for q in live], "name": "Sam"})
    assert done.status_code == 200 and done.json()["score"] == done.json()["total"] == len(live)
    # The owner still sees every question, with a note about the left-out ones.
    sign_in(client, maya)
    assert "hidden or made private since" in client.get("/know-me").text


def test_a_quiz_with_every_shelf_closed_is_not_playable(client, db_session):
    maya = make_user(db_session, "maya")
    fill(db_session, maya)
    made = make_quiz(client, maya)
    quiz = km.mine(db_session, maya.id)
    # The library-wide count question names no shelf; keep only shelf questions for this check.
    quiz.questions = json.dumps([q for q in km.questions_of(quiz) if q["type"] != "count"])
    maya.books_private = True
    maya.movies_private = True
    db_session.commit()
    sign_out(client)
    page = client.get(made["path"])
    assert page.status_code == 404 and "closed for now" in page.text
    done = client.post(f"/api/know-me/q/{token_of(made['path'])}/plays", json={"choices": [], "name": "Sam"})
    assert done.status_code == 409
