"""Winter quests: weekly picks, counting from what members log, stamps that only grow, swaps, the page,
the home card, the Monday reminder and the Trailblazer badge."""
import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import auth, badges, digest, models, winter_quests as wq
from app.routers import home_bundle
from app.site_traffic import RECORDER

ROOT = Path(__file__).resolve().parents[1]
CHROME = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"}
NY = -300
WEEK_TWO = date(2027, 1, 4)
# Wednesday of week two, 3 pm UTC: 10 am in New York.
WEDNESDAY = datetime(2027, 1, 6, 15, 0)


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setattr(RECORDER, "enabled", True)
    monkeypatch.setattr(RECORDER, "flush_due", lambda: False)
    monkeypatch.setattr(digest, "mail_configured", lambda: True)
    RECORDER._pending.clear()
    yield
    RECORDER._pending.clear()


@pytest.fixture
def at(monkeypatch):
    def set_now(when):
        monkeypatch.setattr(wq, "_now", lambda: when)
        return when
    set_now(WEDNESDAY)
    return set_now


def member(db, name="iris", titles=3, verified=True):
    user = models.User(username=name, email=f"{name}@example.com", hashed_password=auth.get_password_hash("password123"),
                       is_verified=verified, is_active=True, created_at=datetime(2026, 10, 1))
    db.add(user)
    db.commit()
    for index in range(titles):
        db.add(models.Movie(title=f"Film {index}", year=1980 + index * 20, watched=False, user_id=user.id,
                            added_at=datetime(2026, 11, 1)))
    db.commit()
    return user


def headers(user):
    return {"Authorization": f"Bearer {auth.create_user_access_token(user)}", **CHROME}


def finish(db, user, title, when, note=None):
    movie = db.query(models.Movie).filter(models.Movie.user_id == user.id, models.Movie.title == title).one()
    movie.watched = True
    db.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=movie.id, title=title, action="completed",
                                occurred_at=when, source="manual", note=note))
    db.commit()


def local(day: date, hour: int, tz: int = NY) -> datetime:
    return datetime.combine(day, datetime.min.time()) + timedelta(hours=hour) - timedelta(minutes=tz)


def counted(key):
    return sum(amount for (_, kind, name), amount in RECORDER._pending.items() if kind == "winterquests" and name == key)


def force(db, user, keys, week=WEEK_TWO, tz=NY):
    """Give the member a known set of quests for ``week``."""
    trail = wq.ensure_trail(db, user.id, 2027, tz)
    db.add(models.WinterTrailWeek(user_id=user.id, season=2027, week_start=week, quests=",".join(keys)))
    db.commit()
    return trail


# ---------------------------------------------------------------- the season and the quests

def test_season_dates_and_writing():
    weeks = wq.season_weeks(2027)
    assert weeks[0] == date(2026, 12, 28) and weeks[-1] == date(2027, 2, 22) and len(weeks) == 9
    assert all(week.weekday() == 0 for week in weeks)
    assert wq.season_end(2027) == date(2027, 2, 28)
    assert len(wq.WEEKS[2027]) == 9 and all(name and line for name, line in wq.WEEKS[2027])
    assert wq.season_for(date(2026, 12, 17)) is None and wq.season_for(date(2026, 12, 18)) == 2027
    assert wq.season_for(date(2027, 3, 7)) == 2027 and wq.season_for(date(2027, 3, 8)) is None
    assert wq.phase(2027, date(2026, 12, 27)) == "soon" and wq.phase(2027, date(2026, 12, 28)) == "on"
    assert wq.phase(2027, date(2027, 2, 28)) == "on" and wq.phase(2027, date(2027, 3, 1)) == "over"
    for key, (tier, label, hint, kind, target) in wq.QUESTS.items():
        assert tier in (1, 2, 3) and label and len(hint.split()) >= 4 and target >= 1, key
    assert all(len(wq.TIERS[tier]) >= 4 for tier in (1, 2, 3))
    assert wq.max_stamps(2027) == 72 and wq.MARKERS[-1][0] <= wq.max_stamps(2027)


def test_pick_is_stable_one_per_tier_and_changes_week_to_week():
    for user_id in range(1, 40):
        seen = []
        for number in range(1, 10):
            keys = wq.pick(user_id, 2027, number, has_friend=False)
            assert [wq.QUESTS[key][0] for key in keys] == [1, 2, 3]
            assert "recommend" not in keys
            assert keys == wq.pick(user_id, 2027, number, has_friend=False)
            if seen:
                assert all(a != b for a, b in zip(keys, seen[-1]))
            seen.append(keys)
    assert any("recommend" in wq.pick(user_id, 2027, number, True) for user_id in range(1, 20) for number in range(1, 10))


def test_swap_choice_stays_in_tier_and_off_the_card():
    keys = ["days2", "finish1", "words"]
    for position in range(3):
        replacement = wq.swap_choice(keys, position, has_friend=False)
        assert replacement and replacement not in keys and wq.QUESTS[replacement][0] == wq.QUESTS[keys[position]][0]
        assert replacement != "recommend"
    assert wq.swap_choice(keys, 5, False) is None


def test_stamps_and_bonus():
    keys = ["days2", "finish1", "words"]
    assert wq.stamps_for(keys, 0) == 0
    assert wq.stamps_for(keys, 0b001) == 1 and wq.stamps_for(keys, 0b110) == 5
    assert wq.stamps_for(keys, 0b111) == 6 + wq.SWEEP_BONUS
    assert wq.next_marker(0)["name"] == "Trailhead" and wq.marker_for(0) is None
    assert wq.marker_for(23)["name"] == "Pine ridge" and wq.next_marker(23) == {
        "at": 36, "name": "The lookout", "line": "You can see the top from here.", "left": 13}
    assert wq.next_marker(60) is None


# ---------------------------------------------------------------- counting

def test_quests_fill_from_logging_in_the_members_week(db_session, at):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "old"])
    # Sunday night in New York belongs to the week before: it doesn't count.
    finish(db_session, user, "Film 0", local(date(2027, 1, 3), 23))
    card = wq.build(db_session, user, NY)
    assert card["phase"] == "on" and card["week"]["number"] == 2 and card["week"]["name"] == "Back to it"
    assert [quest["done"] for quest in card["quests"]] == [False, False, False]
    finish(db_session, user, "Film 1", local(WEEK_TWO, 20))
    card = wq.build(db_session, user, NY)
    assert [quest["done"] for quest in card["quests"]] == [False, True, False]
    assert card["quests"][0]["count"] == 1 and card["stamps"] >= 2
    # Film 0 is from 1980: a finish of it on Tuesday does the stretch, and two days does the small one.
    finish(db_session, user, "Film 0", local(date(2027, 1, 5), 9))
    card = wq.build(db_session, user, NY)
    assert all(quest["done"] for quest in card["quests"]) and card["status"] == "swept"
    week = card["week"]
    assert week["stamps"] == 1 + 2 + 3 + wq.SWEEP_BONUS
    assert counted("sweep") == 1 and counted("quest_done") == 3
    assert all(quest["new"] for quest in card["quests"])
    assert wq.mark_seen(db_session, user)
    assert not any(quest["new"] for quest in wq.build(db_session, user, NY)["quests"])


def test_done_quests_stay_done_after_the_title_is_deleted(db_session, at):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "words"])
    finish(db_session, user, "Film 1", local(WEEK_TWO, 20))
    assert wq.build(db_session, user, NY)["quests"][1]["done"]
    db_session.query(models.ActivityEntry).delete()
    db_session.commit()
    assert wq.build(db_session, user, NY)["quests"][1]["done"]


def test_past_weeks_never_opened_are_counted_and_settled(db_session, at):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "finish2"], week=date(2026, 12, 28))
    # Logged in week one without opening anything.
    finish(db_session, user, "Film 1", local(date(2026, 12, 29), 20))
    finish(db_session, user, "Film 2", local(date(2026, 12, 30), 20))
    card = wq.build(db_session, user, NY, full=True)
    rows = {row.week_start: row for row in db_session.query(models.WinterTrailWeek).all()}
    first = rows[date(2026, 12, 28)]
    assert first.settled and first.done_mask and first.stamps > 0
    assert not rows[WEEK_TWO].settled
    assert card["trail"][0]["stamps"] == first.stamps and card["trail"][1]["current"]
    assert card["history"][0]["number"] == 1
    # A settled week never changes again.
    finish(db_session, user, "Film 0", local(date(2026, 12, 31), 20))
    before = first.stamps
    wq.build(db_session, user, NY)
    db_session.refresh(first)
    assert first.stamps == before


def test_other_members_logging_never_counts(db_session, at):
    user = member(db_session)
    other = member(db_session, "otto")
    force(db_session, user, ["days2", "finish1", "old"])
    finish(db_session, other, "Film 1", local(WEEK_TWO, 20))
    assert not any(quest["done"] for quest in wq.build(db_session, user, NY)["quests"])


def test_card_hidden_outside_the_season_and_for_empty_libraries(db_session, at):
    user = member(db_session)
    empty = member(db_session, "empty", titles=0)
    at(datetime(2026, 12, 10, 12))
    assert wq.build(db_session, user, NY) == {"show": False}
    at(datetime(2026, 12, 20, 12))
    soon = wq.build(db_session, user, NY)
    assert soon["show"] and soon["phase"] == "soon" and "December 28" in soon["line"]
    assert wq.build(db_session, empty, NY) == {"show": False}
    at(datetime(2027, 3, 3, 12))
    over = wq.build(db_session, user, NY)
    assert over["phase"] == "over" and over["status"] == "over" and "0 of 72" in over["line"]
    at(datetime(2027, 3, 9, 12))
    assert wq.build(db_session, user, NY) == {"show": False}


# ---------------------------------------------------------------- the API

def test_api_card_swap_hide_and_rules(client, db_session, at):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "words"])
    response = client.get(f"/api/winter-quests?tz={NY}", headers=headers(user))
    assert response.status_code == 200 and response.headers["Cache-Control"] == "private, no-store"
    card = response.json()
    assert card["show"] and card["can_swap"] and len(card["quests"]) == 3
    assert client.get("/api/winter-quests").status_code == 401
    swapped = client.post("/api/winter-quests/swap", json={"position": 2, "tz": NY}, headers=headers(user))
    assert swapped.status_code == 200
    data = swapped.json()
    assert data["quests"][2]["key"] != "words" and data["quests"][2]["tier"] == 3 and not data["can_swap"]
    assert client.post("/api/winter-quests/swap", json={"position": 0, "tz": NY}, headers=headers(user)).status_code == 409
    assert client.post("/api/winter-quests/swap", json={"position": 7}, headers=headers(user)).status_code == 422
    assert client.post("/api/winter-quests/hide", headers=headers(user)).json() == {"hidden": True}
    assert client.get(f"/api/winter-quests?tz={NY}", headers=headers(user)).json()["show"] is False
    shown = client.post("/api/winter-quests/show", json={"tz": NY}, headers=headers(user)).json()
    assert shown["show"] is True
    assert counted("swapped") == 1 and counted("hidden") == 1


def test_done_quest_cannot_be_swapped(db_session, at):
    user = member(db_session)
    force(db_session, user, ["days2", "finish1", "words"])
    finish(db_session, user, "Film 1", local(WEEK_TWO, 20))
    wq.build(db_session, user, NY)
    assert wq.swap(db_session, user, 1) is None
    assert wq.swap(db_session, user, 0) is not None


def test_reminder_switches(client, db_session, at):
    user = member(db_session)
    unverified = member(db_session, "nova", verified=False)
    data = client.post("/api/winter-quests/remind", json={"email": True, "tz": NY}, headers=headers(user)).json()
    assert data["remind"] == {"email": True, "push": False}
    trail = wq.get_trail(db_session, user.id, 2027)
    db_session.refresh(trail)
    # Next Monday (Jan 11), 9 am in New York.
    assert trail.next_remind_at == datetime(2027, 1, 11, 14, 0)
    assert client.post("/api/winter-quests/remind", json={"email": True, "tz": NY},
                       headers=headers(unverified)).status_code == 409
    data = client.post("/api/winter-quests/remind", json={"email": False}, headers=headers(user)).json()
    assert data["remind"]["email"] is False
    db_session.refresh(trail)
    assert trail.next_remind_at is None
    at(datetime(2027, 4, 1))
    assert client.post("/api/winter-quests/remind", json={"email": True}, headers=headers(user)).status_code == 409


def test_monday_email_and_push_go_once(db_session, at, monkeypatch):
    user = member(db_session)
    wq.set_reminder(db_session, user, True, True, NY, now=WEDNESDAY)
    trail = wq.get_trail(db_session, user.id, 2027)
    monday = datetime(2027, 1, 11, 14, 5)
    sent, pushed = [], []

    async def sender(to, subject, html, unsubscribe):
        sent.append((to, subject, html))

    def pusher(db, user_id, message, now):
        pushed.append(message)
        return 1

    factory = lambda: db_session  # noqa: E731
    monkeypatch.setattr(db_session, "close", lambda: None)
    result = asyncio.run(wq.send_due(factory, now=monday, sender=sender, pusher=pusher))
    assert result["sent"] == 1 and result["pushed"] == 1
    assert sent[0][0] == "iris@example.com" and "Week 3 of winter quests: Deep cold" == sent[0][1]
    assert "Week 3 of winter quests is up" in pushed[0]
    db_session.refresh(trail)
    assert trail.next_remind_at == datetime(2027, 1, 18, 14, 0)
    # The same Monday again sends nothing new.
    trail.next_remind_at = datetime(2027, 1, 11, 14, 0)
    db_session.commit()
    again = asyncio.run(wq.send_due(factory, now=monday + timedelta(minutes=15), sender=sender, pusher=pusher))
    assert again["sent"] == 0 and len(sent) == 1
    # A reminder found hours late is dropped, never sent late.
    trail.next_remind_at = datetime(2027, 1, 18, 14, 0)
    db_session.commit()
    late = asyncio.run(wq.send_due(factory, now=datetime(2027, 1, 19, 2, 0), sender=sender, pusher=pusher))
    assert late["dropped"] == 1 and len(sent) == 1
    # After the last Monday there is nothing to schedule.
    assert wq.next_remind_at(2027, datetime(2027, 2, 23), NY) is None


def test_email_copy_escapes_names():
    subject, html, text = wq.build_email("<b>iris</b>", 2027, 1, [("Finish one thing", 2)], 0, "https://x/unsub")
    assert subject == "Week 1 of winter quests: The week between"
    assert "<b>iris</b>" not in html and "&lt;b&gt;iris&lt;/b&gt;" in html
    assert "Finish one thing" in text and "https://x/unsub" in text


# ---------------------------------------------------------------- the page, the badge, the home screen

def test_page_for_guests_and_members(client, db_session, at, monkeypatch):
    from app.routers import winter_quests as router
    monkeypatch.setattr(router.wq, "_now", lambda: WEDNESDAY)
    guest = client.get("/winter-quests", headers=CHROME)
    assert guest.status_code == 200
    body = guest.text
    assert "noindex" in body and "Winter quests" in body and "data-wq-sample" in body
    assert "Start my library, free" in body and "/?next=%2Fwinter-quests#signup" in body
    for key in wq.QUESTS:
        assert wq.QUESTS[key][1] in body.replace("&#x27;", "'")
    user = member(db_session)
    mine = client.get("/winter-quests", headers=headers(user))
    assert "data-wq-mine" in mine.text
    monkeypatch.setattr(router.wq, "_now", lambda: datetime(2026, 12, 6))
    assert client.get("/winter-quests", headers=CHROME).status_code == 200
    monkeypatch.setattr(router.wq, "_now", lambda: datetime(2026, 12, 1))
    assert client.get("/winter-quests", headers=CHROME).status_code == 404
    monkeypatch.setattr(router.wq, "_now", lambda: datetime(2027, 6, 9))
    assert client.get("/winter-quests", headers=CHROME).status_code == 200


def test_trailblazer_badge_counts_best_season(db_session, at):
    user = member(db_session)
    trail = wq.ensure_trail(db_session, user.id, 2027, NY)
    trail.stamps = 31
    db_session.commit()
    assert badges.counts(db_session, user)["winter_stamps"] == 31
    track = badges.BY_KEY["trailblazer"]
    assert badges.tier_for(track, 31) == 2 and badges.LINKS["trailblazer"] == "/winter-quests"


def test_home_wiring():
    index = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    assert 'id="winterQuestsHome"' in index and "/static/winter-quests-home.js?v=" in index
    assert "/api/winter-quests" in home_bundle.ALLOWED_PATHS
    prefetch = (ROOT / "app/static/home-prefetch.js").read_text(encoding="utf-8")
    assert "['winter-quests', `/api/winter-quests?tz=${tz}`]" in prefetch
    home = (ROOT / "app/static/winter-quests-home.js").read_text(encoding="utf-8")
    assert "/api/winter-quests?tz=${tz()}" in home and "innerHTML" not in home
    page = (ROOT / "app/static/winter-quests.js").read_text(encoding="utf-8")
    assert "innerHTML" not in page
    layout = (ROOT / "app/static/home-layout.js").read_text(encoding="utf-8")
    assert "'#winter-quests': 'winterQuestsHome'" in layout
