"""December 4 evening sweep: the time capsule list reads note counts in one query, four open routes
got rate limits, and the newer home cards start their requests early."""
import json
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy import event

from app import models, time_capsule as tc

ROOT = Path(__file__).resolve().parents[1]
PREFETCH = (ROOT / "app" / "static" / "home-prefetch.js").read_text(encoding="utf-8")


def _member(db, name):
    user = models.User(username=name, email=f"{name}@example.test", hashed_password="unused", is_active=True,
                       is_verified=True)
    db.add(user)
    db.commit()
    return user


def _capsule(db, user, n, opened):
    when = datetime(2026, 11, 1, 9) if opened else datetime(2027, 6, 1, 9)
    row = models.TimeCapsule(user_id=user.id, token=f"sweepdec4btoken{n:04d}", name=user.username, letter="x",
                             answers="{}", promises="[]", snapshot="{}", length="month", tz_minutes=0,
                             opens_on=when.date(), opens_at=when, created_at=datetime(2026, 10, 1),
                             updated_at=datetime(2026, 10, 1))
    db.add(row)
    db.commit()
    return row


def _queries(db, fn):
    count = [0]

    def seen(*_args, **_kwargs):
        count[0] += 1
    event.listen(db.get_bind(), "before_cursor_execute", seen)
    try:
        result = fn()
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", seen)
    return count[0], result


def test_capsule_list_counts_notes_in_one_query(db_session):
    owner = _member(db_session, "keeper")
    rows = [_capsule(db_session, owner, n, opened=n % 2 == 0) for n in range(2)]
    db_session.add(models.TimeCapsuleNote(capsule_id=rows[1].id, guest_name="Sam", note="See you then",
                                          status="sealed", created_at=datetime(2026, 10, 2),
                                          updated_at=datetime(2026, 10, 2)))
    db_session.commit()
    now = datetime(2026, 12, 4, 12)
    few, data = _queries(db_session, lambda: tc.mine(db_session, owner, now))
    assert [c["notes"] for c in data["sealed"]] == [1]
    assert [c["notes"] for c in data["opened"]] == [0]
    for n in range(2, 12):
        _capsule(db_session, owner, n, opened=True)
    many, data = _queries(db_session, lambda: tc.mine(db_session, owner, now))
    assert many == few
    assert len(data["opened"]) == 11 and data["sealed"][0]["notes"] == 1


def test_open_routes_have_rate_limits():
    from app.main import limiter
    limited = set(limiter._route_limits)
    for name in ("app.routers.export_import.export_data", "app.routers.reviews.get_public_review_feed",
                 "app.routers.supporters.claim_confirm_page", "app.routers.supporters.claim_confirm"):
        assert name in limited, name


def test_export_and_review_feed_still_answer(authenticated_client, client):
    assert authenticated_client.get("/export/").status_code == 200
    assert client.get("/api/public/review-feed").status_code == 200


def test_newer_home_cards_start_early():
    for address in ("/api/time-capsule/home", "/api/know-me/home", "/api/yearbook/home", "/next-up/suggestions",
                    "/api/bingo", "/api/year-in-review-season"):
        assert f"'{address}'" in PREFETCH, address
    seasonal = re.search(r"if \(now\.getMonth\(\) === 11 \|\| now\.getMonth\(\) === 0\) \{(.*?)\}", PREFETCH, re.S)
    assert seasonal and "/api/bingo" in seasonal.group(1) and "/api/year-in-review-season" in seasonal.group(1)
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "/static/home-prefetch.js?v=20261210-recme-home-1" in index
