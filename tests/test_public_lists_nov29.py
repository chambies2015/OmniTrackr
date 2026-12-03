"""Nov 29 2026: the collections gallery as a poster-led hub, list pages, the search gate on how much
the owner wrote, longer editor collections, collections in site search and the editor's helpers."""
import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path

from app import editorial_collections, models, schemas, site_chrome, site_search
from app.collection_quality import SEARCH_MIN_WRITTEN_WORDS, evaluate_public_collection, written_word_count
from app.routers import collections as collections_router

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"

INTRO = (
    "These are the titles I return to when I need a little room to think. Each one rewards attention in a "
    "different way, but together they remind me that a memorable experience can be quiet, curious, and kind. "
    "I keep them close because they make a strong case for taking art at its own pace instead of treating every "
    "watch, read, or play session as something to optimize. They are companions for a reflective weekend."
)
NOTE = ("Slow for the first hour and worth every minute of it. The last scene is the one I think about when I "
        "can't sleep, and it plays differently on a second watch.")


def _user(db, username, profile=True):
    user = models.User(username=username, email=f"{username}@example.com", hashed_password="x",
                       is_verified=True, is_active=True)
    db.add(user)
    db.flush()
    if profile:
        db.add(models.PublicProfile(user_id=user.id, enabled=True, show_collections=True))
    return user


def _collection(db, user, name, titles, *, notes=False, category="movies", poster=True, helpful=0,
                published=None, public=True, ranked=False):
    collection = models.Collection(user_id=user.id, name=name, description=INTRO, is_public=public,
                                   helpful_count=helpful, ranked=ranked,
                                   published_at=published or datetime.utcnow())
    db.add(collection)
    db.flush()
    for position, title in enumerate(titles):
        if category == "music":
            media = models.Music(user_id=user.id, title=title, artist="Someone", year=2000 + position,
                                 cover_art_url=f"https://img.example.test/{name[:4]}{position}.jpg" if poster else None)
        else:
            media = models.Movie(user_id=user.id, title=title, director="Someone", year=2000 + position,
                                 poster_url=f"https://img.example.test/{name[:4]}{position}.jpg" if poster else None)
        db.add(media)
        db.flush()
        db.add(models.CollectionItem(collection_id=collection.id, category=category, item_id=media.id,
                                     position=position, curator_note=NOTE if notes else None))
    db.flush()
    db.refresh(collection)
    collections_router._apply_automated_readiness(collection, db)
    db.commit()
    return collection


# ---------------------------------------------------------------- what search engines get

def test_written_words_count_the_introduction_and_every_note():
    assert written_word_count("One two three.", ["four five", None, ""]) == 5
    short = evaluate_public_collection("Quiet evenings", INTRO, 3, [])
    assert short.discover_ready is True and short.search_ready is False
    assert short.written_words < SEARCH_MIN_WRITTEN_WORDS == 150
    long = evaluate_public_collection("Quiet evenings", INTRO, 3, [NOTE] * 3)
    assert long.search_ready is True and long.written_words >= 150
    # The words only count once the gallery checks pass.
    assert evaluate_public_collection("Quiet evenings", "Too short.", 3, [NOTE] * 9).search_ready is False


def test_a_short_list_is_in_the_gallery_but_out_of_search(client, db_session):
    owner = _user(db_session, "shortwriter")
    short = _collection(db_session, owner, "Quiet evenings", ["Alpha", "Beta", "Gamma"])
    long = _collection(db_session, owner, "Long nights", ["Delta", "Epsilon", "Zeta"], notes=True)

    short_page = client.get(f"/collections/public/{short.id}")
    assert short_page.headers["x-robots-tag"] == "noindex, follow"
    assert '<meta name="robots" content="noindex, follow">' in short_page.text
    long_page = client.get(f"/collections/public/{long.id}")
    assert long_page.headers["x-robots-tag"] == "index, follow"

    sitemap = client.get("/sitemap.xml").text
    assert f"/collections/public/{long.id}</loc>" in sitemap
    assert f"/collections/public/{short.id}</loc>" not in sitemap
    gallery = client.get("/collections/explore").text
    assert ">Quiet evenings</a>" in gallery and ">Long nights</a>" in gallery


def test_owner_sees_how_far_the_list_is_from_search(authenticated_client, db_session):
    user = db_session.query(models.User).first()
    _collection(db_session, user, "Quiet evenings", ["Alpha", "Beta", "Gamma"])
    readiness = authenticated_client.get("/collections/").json()[0]["readiness"]
    assert readiness["discover_ready"] is True
    assert readiness["search_ready"] is False
    assert readiness["search_min_words"] == 150
    assert readiness["written_words"] == written_word_count(INTRO)


def test_introductions_can_be_longer_now():
    assert schemas.COLLECTION_INTRO_MAX == 1200
    assert schemas.CollectionUpdate(description="x" * 1200).description == "x" * 1200
    try:
        schemas.CollectionUpdate(description="x" * 1201)
    except Exception:
        pass
    else:
        raise AssertionError("1201 characters should be refused")
    index = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    assert 'id="collectionStudioDescription" maxlength="1200"' in index
    assert 'id="collectionDescription" maxlength="1200"' in index


# ---------------------------------------------------------------- gallery

def test_gallery_features_the_first_list_and_lists_the_rest(client, db_session):
    owner = _user(db_session, "galleryowner")
    now = datetime.utcnow()
    _collection(db_session, owner, "Most helpful shelf", ["A1", "A2", "A3", "A4", "A5"], helpful=9, ranked=True,
                published=now - timedelta(days=3))
    _collection(db_session, owner, "Second shelf", ["B1", "B2", "B3"], helpful=2)
    _collection(db_session, owner, "Albums shelf", ["C1", "C2", "C3"], category="music", helpful=1)

    page = client.get("/collections/explore").text
    feature = page.split('<article class="list-feature"', 1)[1].split("</article>", 1)[0]
    assert ">Most helpful shelf</a>" in feature
    assert "Most helpful right now · Ranked" in feature
    assert feature.count("<li>") == 3 and "and 2 more" in feature
    assert page.count('class="collection-tile"') == 2
    assert page.index("Most helpful shelf") < page.index("Second shelf") < page.index("Albums shelf")
    assert "3 lists · most helpful first" in page
    # Album covers are square, so the fan draws them square.
    albums = page.split(">Albums shelf</a>", 1)[0].rsplit('<article class="collection-tile">', 1)[1]
    assert 'class="is-square"' in albums
    assert '<span class="list-format" data-kind="album">3 albums</span>' in page
    # Nine posters from the lists make the hero wall.
    assert 'class="lists-hero__wall"' in page and "lists-hero--wall" in page
    assert '<nav class="lists-chips"' in page
    assert '<a class="lists-chip" href="/collections/explore" data-kind="" aria-current="page">All</a>' in page
    assert 'name="category"' not in page  # Only kept when a format chip is on.
    # The written section explains publishing and the search rule in the page's own words.
    assert 'id="lists-how-title"' in page and "about 150 words" in page
    assert '<a class="site-btn site-btn--ghost site-btn--sm" href="/?collections=new" data-member-only hidden>' in page


def test_filtered_gallery_has_no_feature_and_keeps_the_format(client, db_session):
    owner = _user(db_session, "filterowner")
    _collection(db_session, owner, "Film shelf", ["A1", "A2", "A3"])
    _collection(db_session, owner, "Album shelf", ["C1", "C2", "C3"], category="music")

    response = client.get("/collections/explore?category=music&sort=newest")
    page = response.text
    assert 'class="list-feature"' not in page and "lists-hero__wall" not in page
    assert ">Album shelf</a>" in page and ">Film shelf</a>" not in page
    assert '<input type="hidden" name="category" value="music">' in page
    assert 'href="/collections/explore?category=music&amp;sort=newest" data-kind="album" aria-current="page">Music</a>' in page
    assert "1 list with music · newest first" in page
    assert response.headers["x-robots-tag"] == "noindex, follow"


def test_hero_wall_needs_six_posters(client, db_session):
    owner = _user(db_session, "fewposters")
    _collection(db_session, owner, "No art one", ["A1", "A2", "A3"], poster=False)
    _collection(db_session, owner, "No art two", ["B1", "B2", "B3"], poster=False)
    page = client.get("/collections/explore").text
    assert "lists-hero__wall" not in page
    assert 'collection-tile__stack--empty' in page or "list-feature__stack--empty" in page


def test_gallery_text_is_escaped(client, db_session):
    owner = _user(db_session, "escaper")
    _collection(db_session, owner, "Shelf <b>bold</b> {{COUNT}}", ["<i>A</i>", "B2", "B3"])
    page = client.get("/collections/explore").text
    assert "<b>bold</b>" not in page and "&lt;b&gt;bold&lt;/b&gt;" in page
    assert "{{COUNT}}" in page  # A name is never filled in as a template key.
    assert "<i>A</i>" not in page


# ---------------------------------------------------------------- list page

def test_list_page_fans_posters_and_counts_formats(client, db_session):
    owner = _user(db_session, "fanowner")
    shelf = _collection(db_session, owner, "Fan shelf", [f"T{i}" for i in range(7)])
    page = client.get(f"/collections/public/{shelf.id}").text
    assert '<header class="share-hero share-hero--art">' in page
    fan = page.split('class="share-stack__fan">', 1)[1].split("</span>", 1)[0]
    assert fan.count("<img") == 5
    assert '<span class="list-format" data-kind="movie">7 films</span>' in page
    make = page.split('<section class="share-make"', 1)[1].split("</section>", 1)[0]
    assert 'href="/?collections=new" data-member-only hidden' in make
    assert 'href="/#signup" data-entry-signup data-guest-only' in make
    assert "collections-public.css?v=20261129-lists-sweep-1" in page


def test_list_page_without_art_has_no_empty_fan(client, db_session):
    owner = _user(db_session, "noartowner")
    shelf = _collection(db_session, owner, "Plain shelf", ["A1", "A2", "A3"], poster=False)
    page = client.get(f"/collections/public/{shelf.id}").text
    assert '<header class="share-hero">' in page and "share-stack" not in page


# ---------------------------------------------------------------- site search

def test_search_finds_published_collections_by_name_and_by_title(client, db_session):
    site_search.clear_cache()
    owner = _user(db_session, "searchowner")
    _collection(db_session, owner, "Winter comfort films", ["Paddington", "Little Women", "Carol"])
    _collection(db_session, owner, "Private winter list", ["Fargo", "Frozen", "Insomnia"], public=False)

    by_name = client.get("/api/search?q=winter").json()["lists"]
    assert [entry["title"] for entry in by_name] == ["Winter comfort films"]
    assert by_name[0]["picks"] == 3 and by_name[0]["formats"] == "films"
    assert by_name[0]["url"].startswith("/collections/public/")
    by_title = client.get("/api/search?q=paddington").json()["lists"]
    assert [entry["title"] for entry in by_title] == ["Winter comfort films"]
    assert client.get("/api/search?q=fargo").json()["lists"] == []

    page = client.get("/search?q=winter").text
    section = page.split('aria-labelledby="search-lists"', 1)[1].split("</section>", 1)[0]
    assert "Winter comfort films" in section and "Collection · 3 picks" in section


def test_search_leaves_out_lists_the_gallery_would_hide(client, db_session):
    site_search.clear_cache()
    owner = _user(db_session, "hiddenowner")
    rejected = _collection(db_session, owner, "Rejected winter shelf", ["A1", "A2", "A3"])
    rejected.moderation_status = "rejected"
    thin = _collection(db_session, owner, "Thin winter shelf", ["B1", "B2", "B3"])
    thin.description = "Too short to list."
    inactive_owner = _user(db_session, "goneowner")
    _collection(db_session, inactive_owner, "Departed winter shelf", ["C1", "C2", "C3"])
    inactive_owner.is_active = False
    db_session.commit()
    assert client.get("/api/search?q=winter").json()["lists"] == []


def test_header_search_and_member_links_in_site_nav():
    js = (STATIC / "site-nav.js").read_text(encoding="utf-8")
    assert "const lists = data.lists || [];" in js
    assert "group('Collections', lists.map(" in js
    assert "!titles.length && !guides.length && !people.length && !lists.length" in js
    assert "document.querySelectorAll('[data-member-only]')" in js
    assert "shownForMember.forEach(function (el) { el.hidden = true; });" in js
    assert site_chrome.SITE_NAV_JS_VERSION >= "20261129-lists"


# ---------------------------------------------------------------- editor collections

def test_editor_collections_are_long_enough_for_search():
    for spec in editorial_collections.COLLECTIONS:
        notes = [note for *_, note in spec["items"]]
        quality = evaluate_public_collection(spec["name"], spec["description"], len(spec["items"]), notes)
        assert quality.search_ready, spec["name"]
        assert quality.written_words >= 400, (spec["name"], quality.written_words)
        assert len(spec["description"]) <= schemas.COLLECTION_INTRO_MAX, spec["name"]
        assert all(len(note) <= 500 for note in notes), spec["name"]


def test_live_editor_collections_pick_up_the_longer_copy(db_session):
    asyncio.run(editorial_collections.publish(db_session, lookup_artwork=False))
    editor = db_session.query(models.User).filter_by(username=editorial_collections.EDITOR_USERNAME).one()
    spec = editorial_collections.COLLECTIONS[0]
    live = db_session.query(models.Collection).filter_by(user_id=editor.id, name=spec["name"]).one()
    # Put back the wording the previous release published, as production has it.
    live.description = editorial_collections.RETIRED_DESCRIPTIONS[spec["name"]][-1]
    first = sorted(live.items, key=lambda item: item.position)[0]
    _, title, *_ = spec["items"][0]
    first.curator_note = editorial_collections.RETIRED_NOTES[(spec["name"], "movies", title)][-1]
    db_session.commit()

    assert spec["name"] in editorial_collections.refresh_copy(db_session)
    db_session.refresh(live)
    assert live.description == spec["description"]
    assert first.curator_note == spec["items"][0][4]
    assert "\n\n" in live.description


def test_hand_edited_editor_text_is_left_alone(db_session):
    asyncio.run(editorial_collections.publish(db_session, lookup_artwork=False))
    editor = db_session.query(models.User).filter_by(username=editorial_collections.EDITOR_USERNAME).one()
    live = db_session.query(models.Collection).filter_by(user_id=editor.id).first()
    live.description = "Rewritten by hand. " * 20
    db_session.commit()
    editorial_collections.refresh_copy(db_session)
    db_session.refresh(live)
    assert live.description == "Rewritten by hand. " * 20


# ---------------------------------------------------------------- dashboard helpers

def _dashboard_source():
    from app import dashboard_assets
    return dashboard_assets.full_source()


def test_intro_helper_and_note_editor_are_wired():
    source = _dashboard_source()
    index = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    assert 'id="collectionIntroHelper"' in index and 'data-action="compose-collection-intro"' in index
    for field in ("collectionIntroWho", "collectionIntroWhy", "collectionIntroStart"):
        assert f'id="{field}"' in index
    assert "'compose-collection-intro': () => composeCollectionIntro()," in source
    assert "function composeCollectionIntro()" in source
    studio = (STATIC / "dashboard/lazy/collection-studio.js").read_text(encoding="utf-8")
    note_editor = studio.split("function editCollectionItemNote(", 1)[1].split("\nasync function removeCollectionItem(", 1)[0]
    assert "prompt(" not in note_editor
    assert "field.maxLength = 500;" in note_editor
    assert "words in your introduction and notes" in studio
    assert "./styles.css?v=20261129-lists-sweep-1" in index


def test_gallery_links_members_to_a_new_collection():
    home = (STATIC / "dashboard/home.js").read_text(encoding="utf-8")
    assert "if (params.has('collections')) return openNewCollectionFromLocation();" in home
    body = home.split("async function openNewCollectionFromLocation()", 1)[1].split("\n}\n", 1)[0]
    assert "url.searchParams.delete('collections');" in body
    assert "document.getElementById('collectionName')" in body


def test_collection_cards_say_what_to_do_next():
    cards = (STATIC / "dashboard/lazy/collections.js").read_text(encoding="utf-8")
    assert "function collectionNextStep(collection)" in cards
    assert "Search engines get the page once you've written about ${goal} words" in cards
    assert "thumb.referrerPolicy = 'no-referrer';" in cards


def test_new_copy_avoids_template_markers():
    for name in ("collection_gallery.html", "public_collection.html"):
        html = (ROOT / "app/templates" / name).read_text(encoding="utf-8")
        assert not re.search(r"\b(TODO|lorem)\b", html, re.IGNORECASE), name
