"""Dec 11 2026 sweep of #400-#406: small covers on two home cards, long names and titles on phones."""
from datetime import timedelta
from pathlib import Path

from app import home_today
from tests.test_home_today import NOW, _day, _schedule, _show
from tests.test_recommend_me import COVER, guest, make_link, pick, token_of  # noqa: F401 (guest is a fixture)
from tests.test_title_pages import member

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
INDEX = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
TVMAZE = "https://static.tvmaze.com/uploads/images/original_untouched/395/989291.jpg"
MEDIUM = "https://static.tvmaze.com/uploads/images/medium_portrait/395/989291.jpg"


def test_recommend_me_home_card_sends_a_small_cover(authenticated_client, guest):  # noqa: F811
    link = make_link(authenticated_client)
    guest.post(f"/recommendations/public/{token_of(link)}", json=pick("Arrival", image=COVER))
    [entry] = authenticated_client.get("/api/recommend-me/home").json()["picks"]
    assert entry["image"] == COVER
    assert entry["image_small"] == "https://image.tmdb.org/t/p/w185/abc.jpg"


def test_recommend_me_home_card_falls_back_and_wraps_long_names():
    script = (STATIC / "recommend-me-home.js").read_text(encoding="utf-8")
    assert "pick.image_small" in script and "img.src = pick.image; return;" in script
    css = (STATIC / "recommend-me-home.css").read_text(encoding="utf-8")
    assert ".recme-home__copy { min-width: 0; overflow-wrap: anywhere; }" in css
    assert "/static/recommend-me-home.js?v=20261211-sweep-1" in INDEX
    assert "/static/recommend-me-home.css?v=20261211-sweep-1" in INDEX


def test_home_today_shows_get_a_small_cover(db_session):
    me = member(db_session, "maya")
    show = _show(db_session, me)
    show.poster_url = TVMAZE
    _schedule(db_session, "tv-shows", "Severance", 2022, [{"season": 2, "number": 7, "date": _day(-1)}])
    db_session.commit()
    [entry] = home_today.build(db_session, me, since=NOW - timedelta(days=3), now=NOW)["shows"]
    assert entry["image"] == TVMAZE and entry["image_small"] == MEDIUM


def test_home_today_script_prefers_the_small_cover():
    script = (STATIC / "home-today.js").read_text(encoding="utf-8")
    assert "cover(show.image, show.title, show.image_small)" in script
    assert "titles[0]?.image_small" in script
    assert "/static/home-today.js?v=20261211-sweep-1" in INDEX


def test_launchpad_step_wraps_a_long_title():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".library-launchpad__step > span:not(.library-launchpad__step-icon) { min-width: 0; overflow-wrap: anywhere; }" in css
    assert "./styles.css?v=20261211-sweep-1" in INDEX


def test_dead_code_pass_left_no_dangling_names():
    """#406 removed these; nothing in the app, scripts or tests should still reach for them."""
    gone = ("hero_line_html", "save_letterboxd_import", "counts_by_item", "has_passkeys", "delete_progress_for_item",
            "organization_json", "member_events", "_email_matches", "last_active_on", "UserLogin",
            "FriendRequestAction", "TokenData")
    for folder in ("app", "scripts"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in {".py", ".js", ".html"}:
                text = path.read_text(encoding="utf-8", errors="ignore")
                for name in gone:
                    assert name not in text, f"{name} in {path}"
