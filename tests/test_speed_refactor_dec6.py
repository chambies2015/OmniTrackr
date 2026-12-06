"""Dec 6 2026 speed pass: each change must give exactly what the code before it gave."""
from datetime import datetime

from app import csp, database, models, reader_pages, taste_match, year_fill
from app.site_chrome import apply_site_chrome
from tests.test_taste_match import _friends, _me
from tests.test_title_pages import member


# ---------------------------------------------------------------- Taste Match friends list

def _reference_scores(db, viewer, friends):
    """friend_scores() as it was: full library rows, scored with _overlap()."""
    mine = taste_match.library(db, viewer.id, taste_match.LIBRARY)
    theirs = taste_match.libraries(db, {f.id: taste_match.shared_categories(f) for f in friends})
    rows = []
    for friend in friends:
        shared, rated, _ = taste_match._overlap(mine, theirs[friend.id], taste_match.shared_categories(friend))
        score = taste_match._score(rated)
        rows.append({"friend_id": friend.id, "score": score, "tier": taste_match.tier(score), "shared_count": len(shared)})
    return rows


def test_friend_scores_match_the_full_library_scoring(authenticated_client, db_session):
    me, pal, sam, quiet = (_me(db_session), member(db_session, "pal"), member(db_session, "sam"),
                           member(db_session, "quiet"))
    for friend in (pal, sam, quiet):
        _friends(db_session, me, friend)
    sam.books_private = True
    add = db_session.add
    for owner, rating in ((me, 9), (pal, 7), (sam, 3)):
        add(models.Movie(user_id=owner.id, title="The Matrix", year=1999, rating=rating))
        add(models.Movie(user_id=owner.id, title="Dune", year=1984 if owner is me else 2021, rating=rating))
        add(models.Book(user_id=owner.id, title="Piranesi", year=2020, rating=rating))
        add(models.Book(user_id=owner.id, title="  ", year=2020, rating=rating))
        add(models.Anime(user_id=owner.id, title="Mushishi", year=0, rating=rating))
        add(models.Music(user_id=owner.id, title="Blue", year=None, rating=None))
        # Games match on their release date's year.
        add(models.VideoGame(user_id=owner.id, title="Hades", release_date=datetime(2020, 9, 17), rating=rating))
        add(models.VideoGame(user_id=owner.id, title="Prey", rating=rating,
                             release_date=datetime(2006 if owner is pal else 2017, 5, 5)))
    # Duplicates: the first row wins unless it is unrated and a later one is rated.
    add(models.Movie(user_id=pal.id, title="matrix!", year=1999, rating=2))
    add(models.Podcast(user_id=me.id, title="Serial", rating=None))
    add(models.Podcast(user_id=me.id, title="Serial", rating=8))
    add(models.Podcast(user_id=me.id, title="serial", rating=1))
    add(models.Podcast(user_id=pal.id, title="Serial", rating=6))
    db_session.commit()

    friends = [pal, sam, quiet]
    expected = _reference_scores(db_session, me, friends)
    assert taste_match.friend_scores(db_session, me, friends) == expected
    assert [row["score"] is not None for row in expected] == [True, True, False]

    data = authenticated_client.get("/api/taste-match/friends").json()["friends"]
    assert sorted(data, key=lambda row: row["friend_id"]) == sorted(expected, key=lambda row: row["friend_id"])


# ---------------------------------------------------------------- nonce parsing

PAGE = ('<!DOCTYPE html><html lang="en"><head><style>a{}</style><script>var a = 1;</script>'
        '<script src="/static/site.js"></script></head><body><p style="color: red">Hi &amp; bye</p>'
        '<div class="x" style="margin: 0">&#169;<!-- note --></div><script nonce="kept">1</script>'
        '<img src="a.png" alt="A"/></body></html>')


def test_cached_csp_transform_is_the_same_as_parsing_with_the_nonce():
    csp.clear_transform_cache()
    for flags in ((True, True, False), (True, True, True), (True, False, False), (False, True, False)):
        for nonce in ("AbC-123_xyz", "q" * 22, "AbC-123_xyz"):
            assert csp.transform_html_for_csp(PAGE, nonce, *flags) == csp._transform(PAGE, nonce, *flags)
    assert len(csp._cache) == 4


def test_csp_cache_steps_aside_for_odd_input():
    csp.clear_transform_cache()
    with_stand_in = PAGE.replace("Hi", csp._STAND_IN)
    assert csp.transform_html_for_csp(with_stand_in, "abc") == csp._transform(with_stand_in, "abc", True, True, False)
    odd_nonce = 'a"b'
    assert csp.transform_html_for_csp(PAGE, odd_nonce) == csp._transform(PAGE, odd_nonce, True, True, False)
    assert len(csp._cache) == 0


def test_csp_cache_stays_within_its_size():
    csp.clear_transform_cache()
    page = "<p>" + "x" * (csp._CACHE_ENTRY_LIMIT - 10) + "</p>"
    for n in range(6):
        csp.transform_html_for_csp(page + str(n), "abc")
    assert csp._cache_size <= csp._CACHE_CHARS and len(csp._cache) < 6
    csp.clear_transform_cache()


def test_two_requests_get_different_nonces(client):
    first, second = client.get("/about"), client.get("/about")
    nonce_one = first.headers["content-security-policy"].split("'nonce-")[1].split("'")[0]
    nonce_two = second.headers["content-security-policy"].split("'nonce-")[1].split("'")[0]
    assert nonce_one != nonce_two
    assert f'nonce="{nonce_one}"' in first.text and f'nonce="{nonce_two}"' in second.text
    assert csp._STAND_IN not in first.text + second.text
    assert first.text.replace(nonce_one, "N") == second.text.replace(nonce_two, "N")


# ---------------------------------------------------------------- reader layout

def test_reader_layout_is_reused_but_stylesheets_are_read_each_time(monkeypatch):
    reader_pages.clear_layout_cache()
    with open("app/templates/about.html", encoding="utf-8") as handle:
        html = apply_site_chrome(handle.read())
    first = reader_pages.enhance(html, "about.html")
    assert reader_pages.enhance(html, "about.html") == first
    assert len(reader_pages._layouts) == 1
    monkeypatch.setattr(reader_pages, "_stylesheet", lambda name: "/* edited */\n")
    edited = reader_pages.enhance(html, "about.html")
    assert "/* edited */" in edited and "/* edited */" not in first
    # Pages without the reader layout pass through untouched.
    assert reader_pages.enhance("<p>plain</p>", "about.html") == "<p>plain</p>"
    assert reader_pages.enhance(html, "not-a-reader-page.html") == html
    reader_pages.clear_layout_cache()


# ---------------------------------------------------------------- Fill in your year

def test_dated_by_category_matches_the_per_shelf_lookup(db_session):
    me = member(db_session, "filler")
    add = db_session.add
    add(models.ActivityEntry(user_id=me.id, category="movies", item_id=1, title="A", action="completed"))
    add(models.ActivityEntry(user_id=me.id, category="movies", item_id=2, title="B", action="added"))
    add(models.ActivityEntry(user_id=me.id, category="books", item_id=None, title="C", action="completed"))
    add(models.ActivityEntry(user_id=me.id, category="books", item_id=5, title="D", action="completed"))
    add(models.CompletionMoment(user_id=me.id, category="movies", item_id=3, title="E"))
    add(models.CompletionMoment(user_id=me.id, category="anime", item_id=1, title="F"))
    other = member(db_session, "someone")
    add(models.CompletionMoment(user_id=other.id, category="movies", item_id=9, title="G"))
    db_session.commit()
    found = year_fill._dated_by_category(db_session, me.id)
    for category in year_fill.categories():
        assert found.get(category, set()) == year_fill._dated(db_session, me.id, category)
    assert found["movies"] == {1, 3}


# ---------------------------------------------------------------- connection pool

def test_pool_keeps_the_same_total_and_more_connections_open(monkeypatch):
    monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("DB_MAX_OVERFLOW", raising=False)
    assert database._pool_options("sqlite:///./movies.db") == {}
    options = database._pool_options("postgresql://u@h/db")
    # Before: SQLAlchemy's 5 kept open + 10 extra.
    assert options["pool_size"] + options["max_overflow"] == 5 + 10
    assert options["pool_size"] == 12
    monkeypatch.setenv("DB_POOL_SIZE", "8")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "nope")
    assert database._pool_options("postgresql://u@h/db") == {"pool_size": 8, "max_overflow": 3}
