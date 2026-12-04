"""Nov 29 2026: the founding note after an unanswered note, the badge preview on the note, and "Keep this look"
(a try-on look saved before paying that goes on by itself with the first perks)."""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, inspect, text

from app import gift_memberships as gifts, migrations, models, support_asks, supporters
from tests.test_founding_supporters import DECEMBER, counted, headers, member, pay, setup  # noqa: F401  (autouse Ko-fi token)
from tests.test_gift_memberships import gift_pay, only_gift

LOOK = {"theme": "sakura", "accent": "gold", "banner": "filmstrip", "frame": "sparkle"}


@pytest.fixture
def december(monkeypatch):
    monkeypatch.setattr(support_asks, "_now", lambda: DECEMBER)
    monkeypatch.setattr(supporters, "_now", lambda: DECEMBER)
    return DECEMBER


def asked(db, user, shown_at, **fields):
    db.add(models.SupportAsk(user_id=user.id, moment="titles", ask_key="titles:100", shown_at=shown_at, shown_count=1,
                             titles_done=100, days_done=0, years_done=0, goal_done=0, **fields))
    db.commit()
    return support_asks.get_row(db, user.id)


def picks(supporter):
    return {"theme": supporter.app_theme, "accent": supporter.accent, "banner": supporter.banner, "frame": supporter.avatar_frame}


# ---------------------------------------------------------------- the founding note after an earlier note

def test_founding_note_comes_three_weeks_after_an_unanswered_note(db_session):
    user = member(db_session, "maya", titles=101)
    row = asked(db_session, user, DECEMBER - timedelta(days=23))
    found = support_asks.candidate(db_session, user, row, DECEMBER)
    assert found["moment"] == "founding" and found["key"] == support_asks.founding_key()
    assert support_asks.mark_shown(db_session, user, found["key"], now=DECEMBER)
    row = support_asks.get_row(db_session, user.id)
    assert row.moment == "founding" and row.shown_count == 2
    assert counted("ask_shown_founding") == 1
    # Shown now, so nothing else for two months, the founding note included.
    assert support_asks.candidate(db_session, user, row, DECEMBER + timedelta(days=22)) is None


def test_founding_note_still_waits_after_a_recent_note_or_an_answer(db_session):
    recent = member(db_session, "recent")
    assert support_asks.candidate(db_session, recent, asked(db_session, recent, DECEMBER - timedelta(days=15)), DECEMBER) is None
    later = member(db_session, "later")
    row = asked(db_session, later, DECEMBER - timedelta(days=30), answer="later", answered_at=DECEMBER - timedelta(days=29),
                snoozed_until=DECEMBER + timedelta(days=90))
    assert support_asks.candidate(db_session, later, row, DECEMBER) is None
    kofi = member(db_session, "kofi")
    row = asked(db_session, kofi, DECEMBER - timedelta(days=30), answer="kofi", answered_at=DECEMBER - timedelta(days=29),
                snoozed_until=DECEMBER + timedelta(days=60))
    assert support_asks.candidate(db_session, kofi, row, DECEMBER) is None
    stopped = member(db_session, "stopped")
    row = asked(db_session, stopped, DECEMBER - timedelta(days=30), stopped_at=DECEMBER - timedelta(days=29))
    assert support_asks.candidate(db_session, stopped, row, DECEMBER) is None


def test_founding_note_inside_the_gap_only_in_december_and_only_for_never_supported(db_session):
    user = member(db_session, "maya")
    row = asked(db_session, user, datetime(2026, 11, 5))
    assert support_asks.candidate(db_session, user, row, datetime(2026, 11, 28)) is None  # not December yet
    assert support_asks.candidate(db_session, user, row, datetime(2027, 1, 2)) is None  # the founding window closed
    past = member(db_session, "past")
    db_session.add(models.Supporter(user_id=past.id, since=datetime(2026, 9, 1), active_until=datetime(2026, 10, 1)))
    row = asked(db_session, past, DECEMBER - timedelta(days=25))
    assert support_asks.candidate(db_session, past, row, DECEMBER) is None


def test_founding_note_never_comes_twice(db_session):
    user = member(db_session, "maya")
    db_session.add(models.SupportAsk(user_id=user.id, moment="founding", ask_key=support_asks.founding_key(),
                                     shown_at=datetime(2026, 12, 1, 9), shown_count=1))
    db_session.commit()
    row = support_asks.get_row(db_session, user.id)
    assert support_asks.candidate(db_session, user, row, datetime(2026, 12, 28)) is None


# ---------------------------------------------------------------- what the note carries

def test_the_note_carries_the_badge_preview_email_and_code(db_session, december):
    user = member(db_session, "maya", titles=3)
    ask = support_asks.current(db_session, user)
    assert ask["moment"] == "founding"
    assert ask["preview"] == {"name": "maya", "initial": "M", "founding": True, "badge": "★ Founding supporter #1"}
    assert ask["email"] == "maya@example.com" and ask["code"] == supporters.supporter_code(user.id)
    assert ask["email_note"] == "Pay on Ko-fi with maya@example.com and your perks switch on by themselves."
    assert ask["code_note"] == f"Paying with another email? Put {ask['code']} in your Ko-fi message."
    assert ask["try_url"] == "/supporters?from=ask#try-heading"


def test_the_preview_names_the_next_number_and_drops_founding_in_2027(db_session, monkeypatch):
    first, user = member(db_session, "ana"), member(db_session, "maya")
    db_session.add(models.Supporter(user_id=first.id, since=datetime(2026, 11, 1), active_until=datetime(2027, 3, 1), number=1))
    db_session.commit()
    monkeypatch.setattr(supporters, "_now", lambda: datetime(2027, 1, 5))
    assert support_asks.badge_preview(db_session, user)["badge"] == "♥ Supporter #2"


def test_a_note_about_ended_perks_has_no_preview(db_session, december):
    user = member(db_session, "maya")
    db_session.add(models.Supporter(user_id=user.id, since=datetime(2026, 10, 1), active_until=DECEMBER - timedelta(days=3)))
    db_session.commit()
    ask = support_asks.current(db_session, user)
    assert ask["moment"] == "ended" and ask["preview"] is None


# ---------------------------------------------------------------- saving the try-on look

def test_members_can_keep_a_look_and_add_to_it(client, db_session):
    user = member(db_session, "maya")
    response = client.post("/api/support/look", headers=headers(user), json={"theme": "sakura", "accent": "gold"})
    assert response.status_code == 200 and response.json() == {"saved": True, "look": {"theme": "sakura", "accent": "gold"}}
    response = client.post("/api/support/look", headers=headers(user), json={"theme": "ocean"})  # Settings sends a theme only
    assert response.json()["look"] == {"theme": "ocean", "accent": "gold"}
    row = support_asks.get_row(db_session, user.id)
    db_session.refresh(row)
    assert json.loads(row.look) == {"accent": "gold", "theme": "ocean"} and row.look_saved_at and row.look_used_at is None
    assert counted("look_saved") == 2
    me = client.get("/api/support/me", headers=headers(user)).json()
    assert me["look"] == {"theme": "ocean", "accent": "gold"} and me["username"] == "maya"
    assert me["email"] == "maya@example.com" and me["code"] == supporters.supporter_code(user.id)


@pytest.mark.parametrize("body", [{}, {"theme": "plaid"}, {"accent": "neon"}, {"frame": "x" * 17}, {"banner": "<b>"}])
def test_unknown_picks_are_refused(client, db_session, body):
    user = member(db_session, "maya")
    assert client.post("/api/support/look", headers=headers(user), json=body).status_code == 422
    assert support_asks.get_row(db_session, user.id) is None or not support_asks.get_row(db_session, user.id).look


def test_keeping_a_look_needs_an_account(client):
    assert client.post("/api/support/look", json={"theme": "sakura"}).status_code == 401


def test_a_broken_saved_look_reads_as_none(db_session):
    user = member(db_session, "maya")
    db_session.add(models.SupportAsk(user_id=user.id, look='{"theme": "plaid"}'))
    db_session.commit()
    assert support_asks.read_look(support_asks.get_row(db_session, user.id)) is None
    support_asks.get_row(db_session, user.id).look = "not json"
    assert support_asks.read_look(support_asks.get_row(db_session, user.id)) is None


# ---------------------------------------------------------------- the look goes on with the first perks

def test_the_first_coffee_puts_the_saved_look_on(client, db_session, december):
    user = member(db_session, "maya")
    support_asks.save_look(db_session, user, LOOK)
    pay(client, "m-1", "maya@example.com")
    db_session.expire_all()
    supporter = supporters.get_supporter(db_session, user.id)
    assert supporters.is_founding(supporter)
    assert picks(supporter) == LOOK  # founding supporters get gold from the first coffee
    assert support_asks.get_row(db_session, user.id).look_used_at == DECEMBER
    assert counted("look_used") == 1
    status = client.get("/api/supporter", headers=headers(user)).json()
    assert status["look_applied"] is True and status["shown_theme"] == "sakura"


def test_a_coffee_skips_member_only_picks_and_a_membership_puts_them_on(client, db_session, december):
    coffee, monthly = member(db_session, "cora"), member(db_session, "mo")
    look = {"theme": "midnight", "accent": "teal", "banner": "neon", "frame": "orbit"}
    support_asks.save_look(db_session, coffee, look)
    support_asks.save_look(db_session, monthly, look)
    pay(client, "m-1", "cora@example.com")
    pay(client, "m-2", "mo@example.com", type="Subscription", is_subscription_payment=True,
        is_first_subscription_payment=True, tier_name="Popcorn")
    db_session.expire_all()
    assert picks(supporters.get_supporter(db_session, coffee.id)) == {"theme": None, "accent": "teal", "banner": None, "frame": None}
    assert picks(supporters.get_supporter(db_session, monthly.id)) == look


def test_the_saved_look_never_replaces_picks_already_made(client, db_session, december):
    user = member(db_session, "maya")
    db_session.add(models.Supporter(user_id=user.id, since=datetime(2026, 6, 1), active_until=datetime(2026, 7, 1), accent="rose"))
    db_session.commit()
    support_asks.save_look(db_session, user, LOOK)
    pay(client, "m-1", "maya@example.com")
    db_session.expire_all()
    supporter = supporters.get_supporter(db_session, user.id)
    assert supporters.is_active(supporter) and picks(supporter) == {"theme": None, "accent": "rose", "banner": None, "frame": None}
    assert support_asks.get_row(db_session, user.id).look_used_at is None
    assert client.get("/api/supporter", headers=headers(user)).json()["look_applied"] is False


def test_the_saved_look_goes_on_only_once(client, db_session, december):
    user = member(db_session, "maya")
    support_asks.save_look(db_session, user, LOOK)
    pay(client, "m-1", "maya@example.com")
    db_session.expire_all()
    supporter = supporters.get_supporter(db_session, user.id)
    supporter.app_theme = supporter.accent = supporter.banner = supporter.avatar_frame = None  # back to plain in Settings
    db_session.commit()
    pay(client, "m-2", "maya@example.com")
    db_session.expire_all()
    assert picks(supporters.get_supporter(db_session, user.id)) == {"theme": None, "accent": None, "banner": None, "frame": None}
    assert counted("look_used") == 1


def test_a_payment_without_a_saved_look_works_as_before(client, db_session, december):
    user = member(db_session, "maya")
    pay(client, "m-1", "maya@example.com")
    db_session.expire_all()
    supporter = supporters.get_supporter(db_session, user.id)
    assert supporters.is_active(supporter) and picks(supporter) == {"theme": None, "accent": None, "banner": None, "frame": None}
    assert client.get("/api/supporter", headers=headers(user)).json()["look_applied"] is False


def test_opening_a_gift_puts_the_saved_look_on(client, db_session):
    gift_pay(client, "g-look", "lee@example.com")
    user = member(db_session, "maya")
    look = {"theme": "lagoon", "accent": "teal", "banner": "stars", "frame": "halo"}
    support_asks.save_look(db_session, user, look)
    gifts.redeem(db_session, user, gifts.code_of(only_gift(db_session)))
    db_session.expire_all()
    assert picks(supporters.get_supporter(db_session, user.id)) == look


def test_a_ko_fi_press_under_the_try_on_counts_toward_a_payment(client, db_session, december):
    user = member(db_session, "maya")
    for place in ("try", "app_try"):
        response = client.post("/api/support/event", headers=headers(user), json={"event": "page_kofi", "place": place})
        assert response.status_code == 204
    assert counted("page_kofi_try") == 1 and counted("page_kofi_app_try") == 1
    pay(client, "m-1", "maya@example.com")
    assert counted("converted_page_app_try") == 1


# ---------------------------------------------------------------- /supporters

def test_the_try_on_shows_the_next_badge_and_one_button(client, db_session, monkeypatch):
    monkeypatch.setattr(supporters, "_now", lambda: DECEMBER)
    page = client.get("/supporters").text
    assert '<span class="support-sample support-try__badge" data-try-badge>★ Founding supporter #1</span>' in page
    assert 'data-try-keep data-founding="1"' in page and 'data-kofi-place="try"' in page
    assert "Keep this look: buy a $3 coffee ↗" in page
    monkeypatch.setattr(supporters, "_now", lambda: datetime(2027, 1, 5))
    page = client.get("/supporters").text
    assert "data-try-badge>♥ Supporter #1</span>" in page and 'data-founding="0"' in page


def test_the_goal_meter_at_the_start_of_a_month(client, db_session, monkeypatch):
    # The 2027 hosting calendar stands in for the monthly meter until 2028 (tests/test_hosting_calendar.py).
    from app import hosting_calendar
    monkeypatch.setattr(hosting_calendar, "_now", lambda: datetime(2028, 1, 2))
    monkeypatch.setattr(supporters, "_now", lambda: DECEMBER)
    monkeypatch.setenv("KOFI_MONTHLY_GOAL", "30")
    monkeypatch.setenv("KOFI_MONTHLY_COSTS", "Web server: 7; Database: 19; Email: 15; Title data: 11.50")
    page = client.get("/supporters").text
    assert "support-goal--start" in page and "Nothing in yet this month. The first $3 coffee starts the meter." in page
    assert 'role="progressbar"' not in page
    assert "Anything past the goal" not in page  # a $30 goal doesn't cover $52.50 of bills
    monkeypatch.setenv("KOFI_MONTHLY_GOAL", "60")
    member(db_session, "maya")
    pay(client, "m-1", "maya@example.com", amount="15.00")
    page = client.get("/supporters").text
    assert "support-goal--start" not in page and "<strong>25%</strong> of $60 covered" in page
    assert "Anything past the goal goes into new features." in page


# ---------------------------------------------------------------- the migration and Site stats

def test_the_look_migration_adds_nullable_columns_once(monkeypatch):
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE support_asks (id INTEGER PRIMARY KEY, user_id INTEGER, moment VARCHAR(16))"))
        conn.execute(text("INSERT INTO support_asks (user_id, moment) VALUES (7, 'titles')"))
        conn.commit()
    monkeypatch.setattr(migrations, "engine", engine)
    migrations.add_support_look_columns()
    migrations.add_support_look_columns()  # a second start changes nothing
    columns = {col["name"] for col in inspect(engine).get_columns("support_asks")}
    assert {"look", "look_saved_at", "look_used_at"} <= columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT user_id, moment, look, look_used_at FROM support_asks")).all() == [(7, "titles", None, None)]


def test_site_stats_count_saved_and_used_looks(db_session):
    data = support_asks.stats(db_session, 30, datetime.utcnow())
    assert data["looks_saved"] == 0 and data["looks_used"] == 0
    assert "try" in support_asks.PAGE_PLACES
