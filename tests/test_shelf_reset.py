"""Shelf reset (/shelf-reset): which titles count as loose ends, the four answers, picks in Next Up, letting go
(and what else stops suggesting a title), the home card through the month, the page, and the wiring."""
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import auth, backlog_draw, models, shelf_reset as sr

ROOT = Path(__file__).resolve().parents[1]
# Monday December 28 2026, noon UTC: inside the new-year window.
NOW = datetime(2026, 12, 28, 12, 0)
LONG_AGO = NOW - timedelta(days=200)


def make_user(db, name="sorter"):
    user = models.User(username=name, email=f"{name}@example.test", hashed_password="unused", is_active=True,
                       is_verified=True)
    db.add(user)
    db.commit()
    return user


def sign_in(client, user):
    client.headers["Authorization"] = "Bearer " + auth.create_access_token({"sub": user.username, "uid": user.id})


def add(db, user, model, title, added=LONG_AGO, **fields):
    row = model(user_id=user.id, title=title, added_at=added, **fields)
    db.add(row)
    db.commit()
    if added is None:  # an explicit None still gets the column default on insert
        row.added_at = None
        db.commit()
    return row


def place(db, user, category, row, position, unit="episode", season=None, when=NOW - timedelta(days=90)):
    db.add(models.ProgressCheckpoint(user_id=user.id, category=category, item_id=row.id, unit=unit,
                                     position=position, season=season, updated_at=when))
    db.commit()


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(sr, "_now", lambda: state["now"])
    return state


def pile(db, user, count=6):
    """``count`` books saved long ago and never started."""
    return [add(db, user, models.Book, f"Waiting book {n}", author="Someone") for n in range(count)]


# ---------------------------------------------------------------- loose ends

def test_loose_ends_are_stalled_places_then_old_saves(db_session, clock):
    user = make_user(db_session)
    show = add(db_session, user, models.TVShow, "Stopped show")
    place(db_session, user, "tv-shows", show, 6, season=2)
    moving = add(db_session, user, models.TVShow, "Moving show")
    place(db_session, user, "tv-shows", moving, 3, when=NOW - timedelta(days=3))
    old = add(db_session, user, models.Movie, "Old save", director="X")
    add(db_session, user, models.Movie, "New save", added=NOW - timedelta(days=5), director="X")
    add(db_session, user, models.Movie, "Done film", watched=True, director="X")
    add(db_session, user, models.Podcast, "A podcast")
    undated = add(db_session, user, models.Book, "Undated", added=None, author="Y")

    refs = sr._refs(db_session, user, NOW, set())
    keys = [(ref["category"], ref["id"]) for ref in refs]
    assert keys[0] == ("tv-shows", show.id) and refs[0]["kind"] == "stalled"
    assert ("tv-shows", moving.id) not in keys
    assert ("movies", old.id) in keys and ("books", undated.id) in keys
    assert len(keys) == 3
    # Undated saves sort as the oldest.
    assert keys[1] == ("books", undated.id)
    cards = sr._cards(db_session, user.id, refs, NOW)
    assert cards[0]["line"] == "You stopped at season 2, episode 6, 3 months ago."
    assert cards[2]["line"] == "Saved 6 months ago, not started."


def test_started_in_next_up_long_ago_counts_as_stalled(db_session, clock):
    user = make_user(db_session)
    game = add(db_session, user, models.VideoGame, "Half-played")
    db_session.add(models.NextUpItem(user_id=user.id, category="video-games", item_id=game.id, position=0,
                                     started_at=NOW - timedelta(days=45)))
    db_session.commit()
    refs = sr._refs(db_session, user, NOW, set())
    assert refs[0]["kind"] == "stalled" and refs[0]["id"] == game.id
    card = sr._cards(db_session, user.id, refs, NOW)[0]
    assert "started it 6 weeks ago" in card["line"]


def test_ago_words():
    assert sr.ago(NOW - timedelta(days=2), NOW) == "this week"
    assert sr.ago(NOW - timedelta(days=8), NOW) == "last week"
    assert sr.ago(NOW - timedelta(days=40), NOW) == "5 weeks ago"
    assert sr.ago(NOW - timedelta(days=400), NOW) == "over a year ago"
    assert sr.ago(NOW - timedelta(days=1000), NOW) == "2 years ago"
    assert sr.ago(None, NOW) == "a long time ago"
    assert sr.place_line("page", 87, None) == "page 87"
    assert sr.place_line("chapter", 12, None) == "chapter 12"


# ---------------------------------------------------------------- answering

def test_full_reset_through_the_api(client, db_session, clock):
    user = make_user(db_session)
    books = pile(db_session, user, 8)
    sign_in(client, user)

    response = client.post("/api/shelf-reset/start")
    assert response.status_code == 200 and response.json()["total"] == 8
    # Starting again returns the same open reset.
    assert client.post("/api/shelf-reset/start").json()["total"] == 8
    assert db_session.query(models.ShelfReset).count() == 1

    state = client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[0].id,
                                                          "answer": "pick"}).json()
    assert state["sorted"] == 1 and state["counts"]["pick"] == 1
    queued = db_session.query(models.NextUpItem).filter_by(user_id=user.id, item_id=books[0].id).one()
    assert queued.category == "books"

    client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[1].id, "answer": "finished"})
    db_session.expire_all()
    assert db_session.get(models.Book, books[1].id).read is True
    assert db_session.query(models.ActivityEntry).filter_by(user_id=user.id, item_id=books[1].id,
                                                            action="completed").count() == 1

    client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[2].id, "answer": "let_go"})
    client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[3].id, "answer": "keep"})

    # Changing a pick to keep takes it out of Next Up again.
    client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[0].id, "answer": "keep"})
    assert db_session.query(models.NextUpItem).filter_by(user_id=user.id, item_id=books[0].id).count() == 0
    client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[0].id, "answer": "pick"})

    # Undo.
    state = client.post("/api/shelf-reset/take-back", json={"category": "books", "item_id": books[3].id}).json()
    assert state["sorted"] == 3

    page = client.get("/shelf-reset")
    assert page.status_code == 200 and "data-sr-deck" in page.text and "January" in page.text
    deck = client.get("/api/shelf-reset/deck").json()
    assert [card["title"] for card in deck["cards"]][0] == "Waiting book 3"
    assert deck["progress"]["sorted"] == 3

    done = client.post("/api/shelf-reset/done").json()
    assert done["counts"]["pick"] == 1
    reset = db_session.query(models.ShelfReset).one()
    assert reset.due_on == date(2027, 1, 27)

    summary = client.get("/shelf-reset")
    assert "0 of 1 picks finished" in summary.text and "Bring back" in summary.text
    assert "Your next reset opens on" not in summary.text  # picks summary leads; the start card waits

    # Tick the pick off from the summary.
    ticked = client.post("/api/shelf-reset/finished-pick", json={"category": "books", "item_id": books[0].id}).json()
    assert ticked == {"ok": True, "done": 1, "count": 1}
    assert client.post("/api/shelf-reset/finished-pick",
                       json={"category": "books", "item_id": books[4].id}).status_code == 404

    # Answers after Done are refused.
    late = client.post("/api/shelf-reset/answer", json={"category": "books", "item_id": books[5].id, "answer": "keep"})
    assert late.status_code == 409


def test_pick_limit_and_bad_answers(db_session, clock):
    user = make_user(db_session)
    books = pile(db_session, user, sr.MAX_PICKS + 2)
    sr.start(db_session, user)
    for book in books[:sr.MAX_PICKS]:
        sr.answer(db_session, user, "books", book.id, "pick")
    with pytest.raises(sr.ResetError) as error:
        sr.answer(db_session, user, "books", books[-1].id, "pick")
    assert error.value.status == 409
    # Re-picking one already picked is fine.
    sr.answer(db_session, user, "books", books[0].id, "pick")
    with pytest.raises(sr.ResetError):
        sr.answer(db_session, user, "books", books[-1].id, "burn")
    with pytest.raises(sr.ResetError):
        sr.answer(db_session, user, "podcasts", 1, "keep")


def test_someone_elses_title_is_not_found(db_session, clock):
    user = make_user(db_session)
    other = make_user(db_session, "other")
    pile(db_session, user, 3)
    theirs = pile(db_session, other, 1)[0]
    sr.start(db_session, user)
    with pytest.raises(sr.ResetError) as error:
        sr.answer(db_session, user, "books", theirs.id, "finished")
    assert error.value.status == 404
    db_session.expire_all()
    assert not db_session.get(models.Book, theirs.id).read


def test_take_back_leaves_a_started_next_up_entry_alone(db_session, clock):
    user = make_user(db_session)
    book = pile(db_session, user, 1)[0]
    sr.start(db_session, user)
    sr.answer(db_session, user, "books", book.id, "pick")
    entry = db_session.query(models.NextUpItem).filter_by(user_id=user.id).one()
    entry.started_at = NOW
    db_session.commit()
    sr.take_back(db_session, user, "books", book.id)
    db_session.commit()
    assert db_session.query(models.NextUpItem).filter_by(user_id=user.id).count() == 1


def test_already_queued_pick_is_not_removed_on_undo(db_session, clock):
    user = make_user(db_session)
    book = pile(db_session, user, 1)[0]
    db_session.add(models.NextUpItem(user_id=user.id, category="books", item_id=book.id, position=0))
    db_session.commit()
    sr.start(db_session, user)
    sr.answer(db_session, user, "books", book.id, "pick")
    assert db_session.query(models.NextUpItem).filter_by(user_id=user.id).count() == 1
    sr.take_back(db_session, user, "books", book.id)
    db_session.commit()
    assert db_session.query(models.NextUpItem).filter_by(user_id=user.id).count() == 1


# ---------------------------------------------------------------- letting go

def test_let_go_stops_other_suggestions_and_can_be_brought_back(client, db_session, clock):
    user = make_user(db_session)
    books = pile(db_session, user, 4)
    sr.start(db_session, user)
    sr.answer(db_session, user, "books", books[0].id, "let_go")
    sr.finish(db_session, user)
    db_session.commit()

    assert ("books", books[0].id) not in backlog_draw._pool(db_session, user, NOW)
    sign_in(client, user)
    suggested = {entry["item_id"] for entry in client.get("/next-up/suggestions").json()}
    assert books[0].id not in suggested and books[1].id in suggested
    assert all(ref["id"] != books[0].id for ref in sr._refs(db_session, user, NOW, sr.let_go(db_session, user.id)))

    assert client.post("/api/shelf-reset/bring-back", json={"category": "books", "item_id": books[0].id}).json() == {"ok": True}
    db_session.expire_all()
    assert ("books", books[0].id) in backlog_draw._pool(db_session, user, NOW)
    assert client.post("/api/shelf-reset/bring-back",
                       json={"category": "books", "item_id": books[0].id}).status_code == 404


def test_deleting_a_title_removes_its_answers(client, db_session, clock):
    user = make_user(db_session)
    book = pile(db_session, user, 1)[0]
    sr.start(db_session, user)
    sr.answer(db_session, user, "books", book.id, "let_go")
    db_session.commit()
    from app.library_lifecycle import delete_owned_media
    delete_owned_media(db_session, user.id, "books", book.id)
    assert db_session.query(models.ShelfResetAnswer).count() == 0


# ---------------------------------------------------------------- the next reset

def test_next_reset_opens_after_sixty_days(db_session, clock):
    user = make_user(db_session)
    pile(db_session, user, 3)
    sr.start(db_session, user)
    sr.finish(db_session, user)
    db_session.commit()
    clock["now"] = NOW + timedelta(days=10)
    with pytest.raises(sr.ResetError) as error:
        sr.start(db_session, user, clock["now"])
    assert "February 26" in str(error.value)
    clock["now"] = NOW + timedelta(days=sr.AGAIN_DAYS)
    second = sr.start(db_session, user, clock["now"])
    assert second.id != sr.latest(db_session, user.id).id or second.finished_at is None


def test_nothing_to_sort_is_refused(db_session, clock):
    user = make_user(db_session)
    add(db_session, user, models.Book, "Fresh", added=NOW - timedelta(days=2), author="Z")
    with pytest.raises(sr.ResetError):
        sr.start(db_session, user)


# ---------------------------------------------------------------- home card

def test_home_card_through_the_month(db_session, clock):
    user = make_user(db_session)
    books = pile(db_session, user, 6)
    offer = sr.home(db_session, user)
    assert offer["status"] == "offer" and offer["count"] == 6 and "January" in offer["line"]
    assert len(offer["covers"]) == 4

    # Outside the window a small pile isn't offered.
    assert sr.home(db_session, user, datetime(2027, 3, 10, 12)) == {"show": False}
    pile(db_session, user, sr.QUIET_MIN_ENDS)
    assert sr.home(db_session, user, datetime(2027, 3, 10, 12))["status"] == "quiet"

    sr.start(db_session, user)
    sr.answer(db_session, user, "books", books[0].id, "pick")
    sr.answer(db_session, user, "books", books[1].id, "pick")
    going = sr.home(db_session, user)
    assert going["status"] == "going" and going["sorted"] == 2

    sr.finish(db_session, user)
    db_session.commit()
    picks = sr.home(db_session, user)
    assert picks["status"] == "picks" and picks["line"].startswith("0 of 2 finished. 30 days left.")
    assert "Next: Waiting book 0." in picks["line"]

    books[0].read = True
    books[1].read = True
    db_session.commit()
    assert sr.home(db_session, user)["status"] == "all"
    after = sr.home(db_session, user, NOW + timedelta(days=sr.PICK_DAYS + 2))
    assert after["status"] == "over" and "all 2" in after["line"]
    # A week after the month, the card goes until the next reset opens.
    assert sr.home(db_session, user, NOW + timedelta(days=sr.PICK_DAYS + 9)) == {"show": False}


def test_home_card_hides_for_a_tiny_pile(db_session, clock):
    user = make_user(db_session)
    pile(db_session, user, sr.MIN_ENDS - 1)
    assert sr.home(db_session, user) == {"show": False}


# ---------------------------------------------------------------- pages and wiring

def test_guest_page_and_api_need_an_account(client):
    page = client.get("/shelf-reset")
    assert page.status_code == 200 and "Sign up free" in page.text
    assert "noindex" in page.text
    assert client.post("/api/shelf-reset/start").status_code == 401
    assert client.get("/api/shelf-reset/home").status_code == 401


def test_member_start_page_shows_the_pile(client, db_session, clock):
    user = make_user(db_session)
    pile(db_session, user, 5)
    sign_in(client, user)
    page = client.get("/shelf-reset")
    assert "5 titles are waiting on you" in page.text and "data-sr-start" in page.text
    assert page.headers["cache-control"].startswith("private")


def test_wiring():
    index = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    assert '<section id="shelfResetHome"' in index and "/static/shelf-reset-home.js?v=" in index
    assert "/static/shelf-reset-home.css?v=" in index
    bundle = (ROOT / "app/routers/home_bundle.py").read_text(encoding="utf-8")
    assert '"/api/shelf-reset/home"' in bundle
    assert "/api/shelf-reset/home" in (ROOT / "app/static/home-prefetch.js").read_text(encoding="utf-8")
    assert "shelfResetHome" in (ROOT / "app/static/home-layout.js").read_text(encoding="utf-8")
    assert "'/shelf-reset'" in (ROOT / "app/static/auth.js").read_text(encoding="utf-8")
    for name in ("shelf-reset.js", "shelf-reset-home.js"):
        text = (ROOT / "app/static" / name).read_text(encoding="utf-8")
        assert "innerHTML" not in text
    assert "/shelf-reset" in (ROOT / "app/templates/changelog.html").read_text(encoding="utf-8")
    assert "Shelf reset" in (ROOT / "app/templates/privacy.html").read_text(encoding="utf-8")
