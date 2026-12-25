"""December bingo: the squares, the card's layout and lines, counting from the library, the page, sharing,
inviting, friends' boards, the home card and the badge."""
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from app import badges, bingo, challenges, models, web_push
from app.bingo_data import EDITIONS
from app.routers import bingo as bingo_router

NOVEMBER = datetime(2026, 11, 28, 12, 0)
DEC_10 = datetime(2026, 12, 10, 18, 0)
JANUARY = datetime(2027, 1, 3, 12, 0)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def at(monkeypatch):
    def set_now(when):
        monkeypatch.setattr(bingo, "_now", lambda: when)
        return when
    set_now(DEC_10)
    return set_now


def _user(db_session, username="testuser"):
    return db_session.query(models.User).filter(models.User.username == username).one()


def _member(db_session, username):
    user = models.User(username=username, email=f"{username}@example.com", hashed_password="x", is_verified=True)
    db_session.add(user)
    db_session.commit()
    return user


def _finish(db_session, user, model, category, title, when, year=None, **fields):
    flag = {"movies": "watched", "tv-shows": "watched", "anime": "watched", "video-games": "played", "music": "listened",
            "books": "read", "manga": "read", "podcasts": "listened", "audiobooks": "listened"}[category]
    # Saving a title marks its day too, so the row can't keep the real clock's "added just now" (Dec 24 and 25 count).
    values = {"user_id": user.id, "title": title, flag: True, "added_at": when, **fields}
    if year is not None:
        values["release_date" if category == "video-games" else "year"] = (
            datetime(year, 6, 1) if category == "video-games" else year)
    row = model(**values)
    db_session.add(row)
    db_session.flush()
    db_session.add(models.ActivityEntry(user_id=user.id, category=category, item_id=row.id, title=title,
                                        action="completed", source="automatic", occurred_at=when))
    db_session.commit()
    return row


def _friends(db_session, a, b):
    low, high = sorted((a.id, b.id))
    db_session.add(models.Friendship(user1_id=low, user2_id=high))
    db_session.commit()


# ---------------------------------------------------------------- the writing

def test_edition_has_24_squares_each_with_a_counter(db_session):
    data = EDITIONS[2026]
    keys = [item["key"] for item in data["squares"]]
    assert len(keys) == 24 and len(set(keys)) == 24 and bingo.FREE_KEY not in keys
    assert sum(count for _, count in data["groups"]) == 24
    for item in data["squares"]:
        assert item["short"] and len(item["short"]) <= 24, item["key"]
        assert item["label"] and len(item["label"]) <= 48, item["key"]
        assert len(item["detail"].split()) >= 12, item["key"]
        if item.get("target", 1) > 1:
            assert item["unit"][0] and item["unit"][1], item["key"]
        if item.get("help"):
            assert item["help"][0].startswith("/"), item["key"]
    user = _member(db_session, "counter")
    counts = bingo.measure(db_session, user.id, 2026)["counts"]
    assert set(counts) == set(keys) and not any(counts.values())


def test_page_writing_avoids_stock_phrases():
    data = EDITIONS[2026]
    text = " ".join([data["deck"], data["summary"], *data["intro"], *(t for _, t in data["how"]),
                     *(a for _, a in data["faq"]), *data["method"], *(item["detail"] for item in data["squares"])]).lower()
    for phrase in ("delve", "seamless", "vibrant", "elevate", "unlock", "journey", "game-changer", "—"):
        assert phrase not in text, phrase


# ---------------------------------------------------------------- the card

def test_layout_is_stable_per_seed_and_keeps_the_free_centre():
    first = bingo.layout(2026, 12345)
    assert first == bingo.layout(2026, 12345)
    assert first[bingo.FREE] == bingo.FREE_KEY and len(first) == 25
    assert sorted(key for key in first if key != bingo.FREE_KEY) == sorted(item["key"] for item in EDITIONS[2026]["squares"])
    assert first != bingo.layout(2026, 54321)
    assert bingo.sample_layout(2026)[bingo.FREE] == bingo.FREE_KEY


def test_twelve_lines_and_gaps():
    assert len(bingo.LINES) == 12 and all(len(line) == 5 for line in bingo.LINES)
    assert bingo.complete_lines(1 << bingo.FREE) == []
    assert len(bingo.complete_lines(bingo.FULL_MASK)) == 12
    row = sum(1 << position for position in range(5))
    assert bingo.complete_lines(row) == [0]
    diagonal = sum(1 << position for position in (0, 6, 12, 18, 24))
    assert bingo.complete_lines(diagonal) == [10]
    gaps = bingo.line_gaps(diagonal | (1 << 1) | (1 << 2) | (1 << 3))
    assert gaps[0] == (0, [4])
    assert bingo.line_name(0) == "row 1" and bingo.line_name(7) == "column 3"


def test_dates():
    assert not bingo.is_public(2026, NOVEMBER) and bingo.current_year(NOVEMBER) is None
    assert bingo.is_public(2026, datetime(2026, 12, 1, 0, 0)) and bingo.current_year(DEC_10) == 2026
    assert bingo.is_playing(2026, DEC_10) and not bingo.is_playing(2026, JANUARY)
    assert bingo.on_home(2026, JANUARY) and not bingo.on_home(2026, datetime(2027, 1, 8, 12, 0))
    assert bingo.days_left(2026, DEC_10) == 22


# ---------------------------------------------------------------- counting

def test_squares_fill_from_the_library(db_session, at):
    user = _member(db_session, "dasher")
    _finish(db_session, user, models.Movie, "movies", "Home Alone", datetime(2026, 12, 2, 20, 0), year=1990)
    _finish(db_session, user, models.Movie, "movies", "The Apartment", datetime(2026, 12, 3, 21, 0), year=1960)
    _finish(db_session, user, models.Book, "books", "A Month in the Country", datetime(2026, 12, 3, 23, 0), year=1980)
    _finish(db_session, user, models.VideoGame, "video-games", "Some New Game", datetime(2026, 12, 4, 12, 0), year=2026)
    _finish(db_session, user, models.Music, "music", "A Christmas Gift for You", datetime(2026, 12, 6, 12, 0), year=1963)
    # A November finish and a finish dated afterwards on Fill in your year don't count.
    _finish(db_session, user, models.Movie, "movies", "Old News", datetime(2026, 11, 29, 12, 0), year=2026)
    row = models.Movie(user_id=user.id, title="Filled In", watched=True, year=2026, added_at=datetime(2026, 12, 15, 12, 0))
    db_session.add(row)
    db_session.flush()
    db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=row.id, title="Filled In",
                                        action="completed", source=challenges.FILLED_SOURCE,
                                        occurred_at=datetime(2026, 12, 15, 12, 0)))
    for day in range(1, 7):
        db_session.add(models.AdventDoor(user_id=user.id, year=2026, day=day))
    db_session.add(models.YearPledge(user_id=user.id, year=2027))
    db_session.add(models.TopNine(token="t" * 20, owner_id=user.id, key_hash="k", year=2026, name="Mine",
                                  tiles="[]", tile_count=4))
    db_session.add(models.AwardBallot(user_id=user.id, show="game-awards-2026", picks=json.dumps({"goty": "x"})))
    db_session.add(models.FriendRecommendation(sender_id=user.id, category="movies", title="Klaus",
                                               created_at=datetime(2026, 12, 5, 12, 0)))
    db_session.commit()
    counts = bingo.measure(db_session, user.id, 2026, tz=0, now=DEC_10)["counts"]
    assert counts["film"] == 2 and counts["book"] == 1 and counts["game"] == 1 and counts["album"] == 1
    assert counts["series"] == 0 and counts["ten"] == 5 and counts["formats"] == 4
    assert counts["old"] == 3 and counts["new"] == 1
    # Home Alone is in the Christmas guide; "A Christmas Gift for You" has a holiday word.
    assert counts["holiday"] == 2
    assert counts["double"] >= 2
    assert counts["advent"] == 6 and counts["pledge"] == 1 and counts["topnine"] == 1 and counts["ballot"] == 1
    assert counts["recommend"] == 1 and counts["eve"] == 0
    done = bingo.done_keys(2026, counts)
    assert {"film", "book", "game", "album", "old", "new", "holiday", "double", "formats", "advent", "pledge",
            "topnine", "ballot", "recommend"} <= done
    assert "ten" not in done and "series" not in done


def test_day_squares_use_the_members_time_zone(db_session, at):
    user = _member(db_session, "vixen")
    # 03:30 UTC on Dec 25 is still Christmas Eve evening in New York (UTC-5).
    _finish(db_session, user, models.Movie, "movies", "Late Film", datetime(2026, 12, 25, 3, 30), year=2000)
    assert bingo.measure(db_session, user.id, 2026, tz=-300)["counts"]["eve"] == 1
    assert bingo.measure(db_session, user.id, 2026, tz=0)["counts"]["eve"] == 1
    # 04:30 UTC on Dec 26 is Dec 26 in London but Christmas Day evening in Los Angeles (UTC-8).
    other = _member(db_session, "prancer")
    _finish(db_session, other, models.Movie, "movies", "Later Film", datetime(2026, 12, 26, 4, 30), year=2000)
    assert bingo.measure(db_session, other.id, 2026, tz=0)["counts"]["eve"] == 0
    assert bingo.measure(db_session, other.id, 2026, tz=-480)["counts"]["eve"] == 1


def test_holiday_titles():
    assert bingo.is_holiday_title("Arthur Christmas", 2026)
    assert bingo.is_holiday_title("Noël au balcon", 2026)
    assert bingo.is_holiday_title("Elf", 2026)
    assert bingo.is_holiday_title("Stardew Valley", 2026)  # a Christmas guide pick
    assert not bingo.is_holiday_title("Elden Ring", 2026)
    assert not bingo.is_holiday_title("The Matrix", 2026)


# ---------------------------------------------------------------- the API

def test_api_and_page_are_hidden_before_december(client, authenticated_client, at):
    at(NOVEMBER)
    assert authenticated_client.get("/api/bingo").json() == {"show": False}
    assert authenticated_client.get("/api/bingo/2026").status_code == 404
    assert authenticated_client.post("/api/bingo/2026/start", json={"tz": 0}).status_code == 404


def test_start_count_and_celebrate(authenticated_client, db_session, at):
    user = _user(db_session)
    offer = authenticated_client.get("/api/bingo").json()
    assert offer["show"] and offer["status"] == "offer" and offer["action"]["path"] == "/holidays/bingo#card"
    state = authenticated_client.get("/api/bingo/2026").json()
    assert state["started"] is False and state["already"] == 0
    started = authenticated_client.post("/api/bingo/2026/start", json={"tz": -300}).json()
    assert started["started"] and started["squares"] == 0 and started["lines"] == 0 and len(started["cells"]) == 25
    card = bingo.get_card(db_session, user.id, 2026)
    assert card.tz_minutes == -300 and card.filled_mask == 1 << bingo.FREE
    # Starting twice keeps the same card.
    seed = card.seed
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    db_session.refresh(card)
    assert card.seed == seed
    # Fill one whole line by hand-picking what the layout put in row 1.
    keys = bingo.layout(2026, seed)
    db_session.refresh(card)
    row = keys[0:5]
    for key in row:
        _fill(db_session, user, key)
    home = authenticated_client.get("/api/bingo").json()
    assert home["status"] == "line" and home["lines"] >= 1
    state = authenticated_client.get("/api/bingo/2026").json()
    assert state["lines"] >= 1 and state["new_lines"] >= 1 and state["headline"] in ("Bingo!", f"{state['lines']} lines")
    assert [cell["new"] for cell in state["cells"][0:5]] == [True] * 5
    assert authenticated_client.post("/api/bingo/2026/seen").json() == {"ok": True}
    after = authenticated_client.get("/api/bingo/2026").json()
    assert after["new_lines"] == 0 and not any(cell["new"] for cell in after["cells"])
    assert authenticated_client.get("/api/bingo").json()["status"] == "playing"
    # The badge reads the best line count.
    db_session.refresh(card)
    assert card.best_lines >= 1 and card.first_line_at is not None
    assert badges.counts(db_session, user)["bingo_lines"] >= 1
    assert db_session.query(models.UserBadge).filter_by(user_id=user.id, badge="bingo").one().tier >= 1


def _fill(db_session, user, key):
    """Make the library satisfy one square (only the ones a row-filling test needs)."""
    when = datetime(2026, 12, 9, 12, 0)
    titles = {"film": (models.Movie, "movies", 2001), "book": (models.Book, "books", 2001),
              "game": (models.VideoGame, "video-games", 2001), "series": (models.TVShow, "tv-shows", 2001),
              "album": (models.Music, "music", 2001), "new": (models.Movie, "movies", 2026),
              "old": (models.Movie, "movies", 1970)}
    if key in titles:
        model, category, year = titles[key]
        _finish(db_session, user, model, category, f"{key} title", when, year=year)
    elif key == "holiday":
        _finish(db_session, user, models.Movie, "movies", "Arthur Christmas", when, year=2011)
    elif key == "advent":
        for day in range(1, 6):
            db_session.merge(models.AdventDoor(user_id=user.id, year=2026, day=day))
    elif key == "pledge":
        db_session.add(models.YearPledge(user_id=user.id, year=2027))
    elif key == "topnine":
        db_session.add(models.TopNine(token=f"tn{user.id}" + "x" * 16, owner_id=user.id, key_hash="k", year=2026,
                                      name="Mine", tiles="[]", tile_count=9))
    elif key == "ballot":
        db_session.add(models.AwardBallot(user_id=user.id, show="grammys-2027", picks='{"a": "b"}'))
    elif key == "recommend":
        db_session.add(models.FriendRecommendation(sender_id=user.id, category="movies", title="Klaus", created_at=when))
    elif key in ("ten", "formats", "reflect", "double", "stretch", "waiting"):
        for index, (model, category) in enumerate(((models.Movie, "movies"), (models.Book, "books"),
                                                   (models.Music, "music"), (models.Anime, "anime"))):
            for copy in range(3):
                _finish(db_session, user, model, category, f"{key} {index} {copy}", when, year=2001,
                        rating=8 if copy == 0 else None)
        if key == "reflect":
            # Rate three of the December finishes just logged (other squares' rows, like a March finish or a
            # journal note with no title, would not count, which made this test fail on some layouts).
            for entry in db_session.query(models.ActivityEntry).filter(
                    models.ActivityEntry.user_id == user.id, models.ActivityEntry.action == "completed",
                    models.ActivityEntry.title.like("reflect %")).order_by(models.ActivityEntry.id).limit(3):
                entry.rating = 8
        if key == "waiting":
            model = models.Movie
            row = model(user_id=user.id, title="Waited", watched=True, year=2001, added_at=datetime(2026, 1, 1))
            db_session.add(row)
            db_session.flush()
            db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=row.id, title="Waited",
                                                action="completed", source="automatic", occurred_at=when))
    elif key in ("days", "eve"):
        days = range(1, 13) if key == "days" else (24,)
        at_day = [datetime(2026, 12, day, 15, 0) for day in days]
        for moment in at_day:
            db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=None, title="Log",
                                                action="noted", source="manual", occurred_at=moment))
    elif key == "friend":
        row = _finish(db_session, user, models.Movie, "movies", "From a friend", when, year=2001)
        db_session.add(models.TitleOrigin(user_id=user.id, category="movies", item_id=row.id, source="friend"))
    elif key == "revisit":
        row = _finish(db_session, user, models.Movie, "movies", "Again", datetime(2026, 3, 1), year=2001)
        db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=row.id, title="Again",
                                            action="revisited", source="manual", occurred_at=when))
    elif key == "words":
        _finish(db_session, user, models.Movie, "movies", "Wordy", when, year=2001, review="word " * 60)
    db_session.commit()


def test_every_square_can_be_filled(db_session, at, monkeypatch):
    # "eve" is the one square that can't be filled before Christmas Eve.
    at(datetime(2026, 12, 28, 12, 0))
    for item in EDITIONS[2026]["squares"]:
        user = _member(db_session, f"m-{item['key']}")
        _fill(db_session, user, item["key"])
        counts = bingo.measure(db_session, user.id, 2026, tz=0, now=datetime(2026, 12, 28, 12, 0))["counts"]
        assert item["key"] in bingo.done_keys(2026, counts), (item["key"], counts[item["key"]])


def test_switches_share_and_unshare(authenticated_client, client, db_session, at):
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    assert authenticated_client.put("/api/bingo/2026/friends", json={"on": False}).json() == {"friends_see": False}
    shared = authenticated_client.post("/api/bingo/2026/share").json()
    assert shared["path"].startswith("/holidays/bingo/c/")
    page = authenticated_client.get(shared["path"])
    assert page.status_code == 200 and "noindex" in page.headers.get("x-robots-tag", "")
    assert "testuser" in page.text and "This is your shared card" in page.text
    picture = authenticated_client.get(shared["path"] + "/card.png")
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"
    assert authenticated_client.delete("/api/bingo/2026/share").json() == {"url": None, "path": None}
    assert authenticated_client.get(shared["path"]).status_code == 404
    assert authenticated_client.get("/holidays/bingo/c/not-a-token").status_code == 404


def test_shared_card_never_names_a_title(authenticated_client, db_session, at):
    user = _user(db_session)
    _finish(db_session, user, models.Movie, "movies", "Secret Film Title", datetime(2026, 12, 3, 12, 0), year=2001)
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    authenticated_client.get("/api/bingo/2026")
    path = authenticated_client.post("/api/bingo/2026/share").json()["path"]
    authenticated_client.headers.pop("Authorization", None)
    authenticated_client.cookies.clear()
    page = authenticated_client.get(path)
    assert page.status_code == 200 and "Secret Film Title" not in page.text
    # The film fills "A film", and "A format you rarely use" too (no films finished before December).
    assert "squares of 24 · 0 lines" in page.text and "Get my card, free" in page.text


def test_friends_board_and_first_line_notice(db_session, at):
    alice, bob, carol = (_member(db_session, name) for name in ("alice", "bob", "carol"))
    _friends(db_session, alice, bob)
    _friends(db_session, alice, carol)
    for person in (alice, bob):
        bingo.start(db_session, person, 2026)
    carol_card = bingo.start(db_session, carol, 2026)
    bingo.set_friends_see(db_session, carol_card, False)
    card = bingo.get_card(db_session, bob.id, 2026)
    keys = bingo.layout(2026, card.seed)
    # The card is shuffled, so pick a line without "eve" (it can't fill before December 24).
    line = next(line for line in bingo.LINES if "eve" not in [keys[position] for position in line])
    for position in line:
        if position != bingo.FREE:
            _fill(db_session, bob, keys[position])
    state = bingo.state(db_session, bob, 2026)
    assert state["lines"] >= 1
    notes = db_session.query(models.Notification).filter_by(user_id=alice.id, type="bingo_line").all()
    assert len(notes) == 1 and "bob" in notes[0].message and notes[0].link == "/holidays/bingo#friends"
    # A second look doesn't send it again.
    bingo.state(db_session, bob, 2026)
    assert db_session.query(models.Notification).filter_by(user_id=alice.id, type="bingo_line").count() == 1
    board = bingo.friends_board(db_session, alice, 2026)
    assert [row["name"] for row in board] == ["bob"]
    assert board[0]["lines"] >= 1 and set(board[0]) == {"name", "squares", "lines", "mask", "full", "profile"}
    assert web_push.topic_of("bingo_line") == "bingo"


def test_invite_page(client, authenticated_client, db_session, at):
    url = authenticated_client.post("/api/bingo/2026/invite").json()["url"]
    path = url.replace(bingo.SITE_URL, "")
    token = path.rsplit("/", 1)[1]
    own = authenticated_client.get(path)
    assert own.status_code == 200 and "This is your own invite link" in own.text
    authenticated_client.headers.pop("Authorization", None)
    authenticated_client.cookies.clear()
    guest = authenticated_client.get(path)
    assert guest.status_code == 200 and "testuser wants to race you to a bingo" in guest.text
    assert f"/?invite={token}&amp;next=%2Fholidays%2Fbingo#signup" in guest.text
    assert "noindex" in guest.headers.get("x-robots-tag", "")
    assert authenticated_client.get("/holidays/bingo/with/" + "x" * 20).status_code == 404


def test_page_for_guests_and_members(client, authenticated_client, db_session, at):
    authenticated_client.headers.pop("Authorization", None)
    authenticated_client.cookies.clear()
    guest = client.get("/holidays/bingo")
    assert guest.status_code == 200
    html = guest.text
    assert "December bingo" in html and "Get my card, free" in html and 'id="square-film"' in html
    assert "index, follow" in html and "/static/bingo.js?v=" in html
    assert "/holidays/bingo" in client.get("/sitemap.xml").text
    assert "December bingo" in client.get("/llms.txt").text


def test_member_page_draws_the_card(authenticated_client, db_session, at):
    page = authenticated_client.get("/holidays/bingo")
    assert page.status_code == 200 and "Your 2026 card is ready" in page.text and "data-bingo-start" in page.text
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    page = authenticated_client.get("/holidays/bingo")
    assert "data-bingo-mine" in page.text and "Friends' cards" in page.text and "0 of 24 squares" in page.text and "0 lines of 12 · " in page.text


def test_hidden_before_december_except_for_admins(client, at):
    at(NOVEMBER)
    assert client.get("/holidays/bingo").status_code == 404
    assert client.get("/holidays/bingo/2026/card.png").status_code == 404
    assert "/holidays/bingo" not in client.get("/sitemap.xml").text
    # Shared cards and invite pages count opens, so hover prefetch must skip them.
    from app import page_hints
    assert {"/holidays/bingo/c/*", "/holidays/bingo/with/*"} <= set(page_hints.NO_PREFETCH_PATHS)
    # Site search only lists the page once it opens.
    from app import site_search
    assert site_search.HUB_GATES["/holidays/bingo"]() is False
    at(DEC_10)
    assert site_search.HUB_GATES["/holidays/bingo"]() is True


def test_january_card_looks_back(authenticated_client, db_session, at):
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    at(JANUARY)
    home = authenticated_client.get("/api/bingo").json()
    assert home["status"] == "over" and home["line"].startswith("December is done.")
    assert authenticated_client.post("/api/bingo/2026/start", json={"tz": 0}).status_code == 200  # existing card
    at(datetime(2027, 1, 9, 12, 0))
    assert authenticated_client.get("/api/bingo").json() == {"show": False}


def test_new_starts_close_after_december(authenticated_client, at):
    at(JANUARY)
    assert authenticated_client.post("/api/bingo/2026/start", json={"tz": 0}).status_code == 409
    assert authenticated_client.get("/api/bingo").json() == {"show": False}


# ---------------------------------------------------------------- wiring

def test_home_card_sits_in_keep_going():
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    going = index.index('data-home-group="going"')
    friends = index.index('data-home-group="friends"')
    assert going < index.index('id="bingoHome"') < friends
    assert index.index('class="daily-dashboard"') < index.index('id="bingoHome"') < index.index('id="breakHome"')
    assert "/static/bingo-home.js?v=20261128-bingo-1" in index and "/static/bingo-home.css?v=20261128-bingo-1" in index
    layout = (ROOT / "app" / "static" / "home-layout.js").read_text(encoding="utf-8")
    assert "'#bingo': 'bingoHome'" in layout and "case 'bingoHome'" in layout
    auth = (ROOT / "app" / "static" / "auth.js").read_text(encoding="utf-8")
    assert "holidays\\/bingo(?:\\/with\\/[A-Za-z0-9_-]{16,32})?$" in auth


def test_badge_track():
    track = badges.BY_KEY["bingo"]
    assert track["metric"] == "bingo_lines" and track["targets"] == (1, 4, 12)
    assert badges.LINKS["bingo"] == "/holidays/bingo"


def test_holiday_hub_links_to_bingo_in_december(at):
    from app.routers import seasonal as seasonal_router
    links = seasonal_router.extra_links("holidays", date(2026, 12, 10))
    paths = [link["path"] for link in links]
    assert "/holidays/bingo" in paths
    assert paths.index("/holidays/bingo") <= 1
