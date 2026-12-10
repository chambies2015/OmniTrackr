"""Dec 10 2026 library pass on phones: lighter covers, progress on rows, title links."""
import re
from pathlib import Path

from app import image_sizes, models
from app.routers.library import CATEGORIES

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
TVMAZE = "https://static.tvmaze.com/uploads/images/original_untouched/1/4600.jpg"


def test_library_cover_asks_for_smaller_copies_and_keeps_unknown_hosts():
    assert image_sizes.library_cover(TVMAZE) == "https://static.tvmaze.com/uploads/images/medium_portrait/1/4600.jpg"
    assert image_sizes.library_cover("https://image.tmdb.org/t/p/original/abc.jpg") == "https://image.tmdb.org/t/p/w342/abc.jpg"
    assert image_sizes.library_cover("https://image.tmdb.org/t/p/w500/abc.jpg", small=True) == "https://image.tmdb.org/t/p/w185/abc.jpg"
    assert image_sizes.library_cover("https://m.media-amazon.com/images/M/MV5B._V1_SX300.jpg", small=True) \
        == "https://m.media-amazon.com/images/M/MV5B._V1_QL75_UX240_.jpg"
    # Already small, or a host without resized copies: the stored URL is used as it is.
    assert image_sizes.library_cover("https://m.media-amazon.com/images/M/MV5B._V1_SX300.jpg") is None
    assert image_sizes.library_cover("https://example.com/poster.jpg") is None
    assert image_sizes.library_cover("http://static.tvmaze.com/uploads/images/original_untouched/1/4600.jpg") is None
    assert image_sizes.library_cover(None) is None
    assert image_sizes.library_cover("https://" + "a" * 1200) is None


def test_library_page_sends_a_cover_copy_and_keeps_the_stored_url(authenticated_client, db_session):
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    db_session.add_all([
        models.TVShow(user_id=owner.id, title="Big poster", poster_url=TVMAZE),
        models.TVShow(user_id=owner.id, title="No poster"),
    ])
    db_session.commit()
    items = {item["title"]: item for item in authenticated_client.get("/library/page/tv-shows").json()["items"]}
    assert items["Big poster"]["poster_url"] == TVMAZE
    assert items["Big poster"]["cover_thumb"].endswith("/medium_portrait/1/4600.jpg")
    assert items["No poster"]["cover_thumb"] is None
    stored = db_session.query(models.TVShow).filter_by(title="Big poster").one()
    db_session.refresh(stored)
    assert stored.poster_url == TVMAZE


def test_book_rows_carry_their_own_checkpoint_only(authenticated_client, db_session):
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    other = models.User(username="other", email="other@example.test", hashed_password="unused")
    db_session.add(other)
    db_session.flush()
    reading = models.Book(user_id=owner.id, title="Reading", read=False)
    waiting = models.Book(user_id=owner.id, title="Waiting", read=False)
    cleared = models.Book(user_id=owner.id, title="Cleared", read=False)
    db_session.add_all([reading, waiting, cleared])
    db_session.flush()
    db_session.add_all([
        models.ProgressCheckpoint(user_id=owner.id, category="books", item_id=reading.id, unit="page", position=87, revision=1),
        # A cleared checkpoint keeps its row with no unit.
        models.ProgressCheckpoint(user_id=owner.id, category="books", item_id=cleared.id, unit=None, revision=2),
        # Same item id, another category and another account: never shown.
        models.ProgressCheckpoint(user_id=owner.id, category="manga", item_id=waiting.id, unit="chapter", position=4, revision=1),
        models.ProgressCheckpoint(user_id=other.id, category="books", item_id=waiting.id, unit="page", position=9, revision=1),
    ])
    db_session.commit()
    items = {item["title"]: item for item in authenticated_client.get("/library/page/books").json()["items"]}
    assert items["Reading"]["progress"]["unit"] == "page"
    assert items["Reading"]["progress"]["position"] == 87
    assert items["Waiting"]["progress"] is None
    assert items["Cleared"]["progress"] is None


def test_only_the_four_checkpoint_libraries_get_progress(authenticated_client, db_session):
    owner = db_session.query(models.User).filter_by(username="testuser").one()
    for category, (model, *_rest) in CATEGORIES.items():
        db_session.add(model(user_id=owner.id, title=f"One {category}"))
    db_session.commit()
    for category in CATEGORIES:
        item = authenticated_client.get(f"/library/page/{category}").json()["items"][0]
        assert ("progress" in item) == (category in {"books", "manga", "podcasts", "audiobooks"}), category


def test_dashboard_uses_the_copy_and_falls_back_to_the_original():
    core = (STATIC / "dashboard" / "core.js").read_text()
    library = (STATIC / "dashboard" / "library.js").read_text()
    assert "rememberLibraryCovers(data.items);" in core
    assert "img.addEventListener('error', () => { if (img.getAttribute('src') !== url) img.src = url; }, { once: true });" in core
    assert "img.src = posterUrl;" not in library
    assert library.count("setLibraryCover(img, posterUrl);") == 9
    # Opening a cover still shows the stored picture.
    assert library.count("img.onclick = () => showImagePopup(posterUrl, altText);") == 9
    for name in ("home-hero.js", "home-layout.js"):
        assert "image_small" in (STATIC / name).read_text(), name
    assert "entry.image_small" in (STATIC / "dashboard" / "home.js").read_text()


def test_progress_rows_are_added_for_the_four_libraries():
    library = (STATIC / "dashboard" / "library.js").read_text()
    for category, field in (("books", "book.read"), ("manga", "manga.read"),
                            ("podcasts", "podcast.listened"), ("audiobooks", "audiobook.listened")):
        assert re.search(rf"appendLibraryProgress\(tr\.cells\[1\], \{{ \.\.\.\w+, category: '{category}' \}}, {re.escape(field)}\);", library), category


def test_title_links_and_recommend_read_only_the_title_text():
    links = (STATIC / "title-links.js").read_text()
    recs = (STATIC / "friend-recs.js").read_text()
    assert "cell.textContent.trim() !== title.trim()" not in links
    assert "words[0].replaceWith(link);" in links
    assert "titleCell.textContent.trim()" not in recs
    assert "node.nodeType === 3" in recs


def test_phone_styles_are_versioned():
    index = (ROOT / "app" / "templates" / "index.html").read_text()
    css = (STATIC / "member-phone.css").read_text()
    assert index.count("/static/member-phone.css?v=20261210-library-1") == 1
    assert "Library on phones (Dec 10 2026)" in css
    assert ".library-progress-row" in css
