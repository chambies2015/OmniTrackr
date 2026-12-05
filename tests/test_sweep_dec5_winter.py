"""Dec 5 2026 sweep of winter quests (#390): settled weeks can't be swapped, no reminders switched on after the
season, the current week is measured once per card, the page can turn the Monday notification off, phones label
fewer markers, and the home prefetch only asks while the card can show."""
from datetime import date, datetime
from pathlib import Path

from app import models, winter_quests as wq
from tests.test_winter_quests import NY, at, force, headers, member, setup  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"


def test_settled_week_after_a_time_zone_change_cannot_be_swapped(client, db_session, at):
    user = member(db_session)
    h = headers(user)
    at(datetime(2027, 1, 4, 2, 0))  # Monday 02:00 UTC: noon in Sydney, Sunday evening in Hawaii
    assert client.get("/api/winter-quests?tz=600", headers=h).json()["week"]["number"] == 2
    back = client.get("/api/winter-quests?tz=-600", headers=h).json()
    assert back["week"]["number"] == 1
    assert back["can_swap"] is False
    assert client.post("/api/winter-quests/swap", json={"position": 0, "tz": -600}, headers=h).status_code == 409
    first = db_session.query(models.WinterTrailWeek).filter_by(user_id=user.id, week_start=date(2026, 12, 28)).one()
    assert first.settled and not first.swapped


def test_reminders_only_switch_off_once_the_season_is_over(client, db_session, at):
    user = member(db_session)
    h = headers(user)
    at(datetime(2027, 2, 20, 15))
    assert client.post("/api/winter-quests/remind", json={"email": True, "tz": 0}, headers=h).status_code == 200
    at(datetime(2027, 3, 2, 15))
    assert client.post("/api/winter-quests/remind", json={"push": True, "tz": 0}, headers=h).status_code == 409
    off = client.post("/api/winter-quests/remind", json={"email": False, "tz": 0}, headers=h)
    assert off.status_code == 200 and off.json()["remind"] == {"email": False, "push": False}
    assert wq.get_trail(db_session, user.id, 2027).next_remind_at is None


def test_card_measures_this_week_once(db_session, at, monkeypatch):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "old"])
    calls = []
    real = wq.measure
    monkeypatch.setattr(wq, "measure", lambda db, uid, week, tz, keys: calls.append(week) or real(db, uid, week, tz, keys))
    card = wq.build(db_session, user, NY)
    assert card["status"] in ("on", "new", "swept")
    assert calls.count(date(2027, 1, 4)) == 1
    assert [quest["count"] for quest in card["quests"]] == [0, 0, 0]


def test_page_can_turn_the_monday_notification_off():
    script = (STATIC / "winter-quests.js").read_text()
    assert "Stop the Monday notification" in script
    assert "onChange({ push: false }, stop)" in script
    assert "The Monday notification is off." in script


def test_phone_trail_labels_only_next_marker_and_summit():
    script = (STATIC / "winter-quests.js").read_text()
    css = (STATIC / "winter-quests.css").read_text()
    assert "wq-marker--next" in script and "wq-marker--summit" in script
    assert ".wq-marker:not(.wq-marker--next):not(.wq-marker--summit) .wq-marker__label { display: none; }" in css


def test_home_prefetch_asks_only_while_the_card_can_show():
    prefetch = (STATIC / "home-prefetch.js").read_text()
    assert "(month === 11 && day >= 17) || month <= 1 || (month === 2 && day <= 8)" in prefetch
    # The card's own dates, which the window above covers with a day either side.
    assert wq.SEASONS[2027]["teaser"] == date(2026, 12, 18)
    assert wq.SEASONS[2027]["card_until"] == date(2027, 3, 7)


def test_changelog_lists_the_sweep():
    html = (ROOT / "app" / "templates" / "changelog.html").read_text()
    assert html.index('id="sweep-dec5c-2026-heading"') < html.index('id="winter-quests-dec5-2026-heading"')
