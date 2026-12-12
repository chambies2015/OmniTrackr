"""Dec 12 2026 sweep of Shelf reset (#410): answers that outgrow their columns, phone wrapping."""
from datetime import datetime, timedelta
from pathlib import Path

from app import models, shelf_reset

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"


def _user(db):
    user = models.User(username="sweeper", email="sweeper@example.com", hashed_password="x", is_verified=True)
    db.add(user)
    db.commit()
    return user


def test_long_titles_and_cover_links_fit_their_columns(db_session):
    """Library titles go to 500 characters and covers to 999; the answer's columns are 200 and 500.
    Postgres refuses an over-long value, so the answer has to cut them, not hand them over."""
    user = _user(db_session)
    old = datetime.utcnow() - timedelta(days=200)
    long_title = "A" * 480
    long_image = "https://image.tmdb.org/t/p/w500/" + "b" * 700 + ".jpg"
    for index in range(6):
        db_session.add(models.Movie(user_id=user.id, title=long_title if index == 0 else f"Film {index}",
                                    year=2000, poster_url=long_image if index == 0 else None, added_at=old))
    db_session.commit()
    shelf_reset.start(db_session, user)
    db_session.commit()
    item = db_session.query(models.Movie).filter_by(user_id=user.id, title=long_title).one()
    shelf_reset.answer(db_session, user, "movies", item.id, "keep")
    row = db_session.query(models.ShelfResetAnswer).filter_by(item_id=item.id).one()
    assert len(row.title) <= shelf_reset.TITLE_KEPT and row.image is None
    for column, width in (("title", shelf_reset.TITLE_KEPT), ("image", shelf_reset.IMAGE_KEPT)):
        assert models.ShelfResetAnswer.__table__.columns[column].type.length == width


def test_pick_list_and_home_card_wrap_on_a_small_phone():
    css = (STATIC / "shelf-reset.css").read_text(encoding="utf-8")
    assert "minmax(min(260px, 100%), 1fr)" in css
    assert ".sr-flip__title, .sr-pick-list, .sr-strip, .sr-hero { overflow-wrap: anywhere; }" in css
    home = (STATIC / "shelf-reset-home.css").read_text(encoding="utf-8")
    assert ".sr-home__copy { min-width: 0; overflow-wrap: anywhere; }" in home
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "/static/shelf-reset-home.css?v=20261212-reset-sweep-1" in index
