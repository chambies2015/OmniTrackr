"""The 2027 hosting calendar (/supporters/2027, Dec 2026): Ko-fi money becomes days of 2027, members pick days."""
from datetime import date, datetime

import pytest

from app import auth, hosting_calendar as hc, models
from tests.test_founding_supporters import CHROME, counted, member, pay, setup  # noqa: F401  (autouse Ko-fi token)

COSTS = "Web server: 7; Database: 19.50; Title data: 26"  # $52.50 a month, $630 a year


@pytest.fixture(autouse=True)
def costs(setup, monkeypatch):
    monkeypatch.setenv("KOFI_MONTHLY_COSTS", COSTS)


def signed_in(client, user):
    client.cookies.set(auth.AUTH_COOKIE_NAME, auth.create_user_access_token(user))
    return client


def test_money_words():
    assert hc.year_cost() == 630
    assert hc.days_for(3) == 1
    assert hc.days_for(6) == 3  # two coffees together make three days, not two
    assert hc.days_for(10) == 5
    assert hc.coffee_words() == "almost two days"
    assert hc.coffee_words(3.5) == "about 21 hours"
    assert hc.coffee_words(1.0) == "three days"


def test_days_fill_from_january_first_in_payment_order(client, db_session):
    ana = member(db_session, "ana")
    pay(client, "c-1", "ana@example.com", amount="6.00")
    pay(client, "c-2", "stranger@example.net", amount="3.00")
    cal = hc.build(db_session)
    assert cal.covered == 4
    assert cal.through == date(2027, 1, 4)
    assert [cal.days[date(2027, 1, n)]["user_id"] for n in range(1, 5)] == [ana.id, ana.id, ana.id, None]


def test_test_payments_set_aside_ones_and_older_money_dont_count(client, db_session):
    pay(client, "c-1", "fan@example.net", amount="30.00", from_name="Ko-fi Team",
        verification_token="kofi-test-token", kofi_transaction_id="00000000-1111-2222-3333-444444444444")
    pay(client, "c-2", "fan@example.net", amount="30.00")
    pay(client, "c-3", "fan@example.net", amount="30.00")
    db_session.query(models.KofiPayment).filter_by(message_id="c-2").update({"dismissed_at": datetime.utcnow()})
    db_session.query(models.KofiPayment).filter_by(message_id="c-3").update({"received_at": datetime(2026, 11, 20)})
    db_session.commit()
    assert hc.build(db_session).covered == 0


def test_member_picks_a_day_and_the_rest_fill_from_the_front(client, db_session):
    ana = member(db_session, "ana")
    pay(client, "c-1", "ana@example.com", amount="6.00")
    signed_in(client, ana)
    response = client.post("/supporters/2027/pick", data={"day": "2027-03-14"}, headers=CHROME, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/supporters/2027?done=picked&day=2027-03-14")
    assert counted("calendar_pick") == 1
    cal = hc.build(db_session)
    assert cal.days[date(2027, 3, 14)] == {"user_id": ana.id, "picked": True}
    assert cal.covered == 3 and cal.through == date(2027, 1, 2)
    page = client.get("/supporters/2027?done=picked&day=2027-03-14", headers=CHROME).text
    assert "Your day is Sunday, March 14" in page
    assert "https://omnitrackr.xyz/supporters/2027#d-2027-03-14" in page
    assert 'id="d-2027-03-14" class="hc-day hc-day--covered hc-day--picked hc-day--mine"' in page
    # Taking it back puts the day back at the front.
    client.post("/supporters/2027/unpick", data={"day": "2027-03-14"}, headers=CHROME, follow_redirects=False)
    cal = hc.build(db_session)
    assert date(2027, 3, 14) not in cal.days and cal.through == date(2027, 1, 3)


def test_picks_are_capped_by_the_money_and_one_member_per_day(client, db_session):
    ana, ben, cat = member(db_session, "ana"), member(db_session, "ben"), member(db_session, "cat")
    pay(client, "c-1", "ana@example.com", amount="3.00")
    pay(client, "c-2", "ben@example.com", amount="3.00")
    hc.pick(db_session, ana, date(2027, 7, 4))
    with pytest.raises(hc.PickError) as full:
        hc.pick(db_session, ana, date(2027, 7, 5))
    assert full.value.code == "full"
    with pytest.raises(hc.PickError) as taken:
        hc.pick(db_session, ben, date(2027, 7, 4))
    assert taken.value.code == "taken"
    with pytest.raises(hc.PickError) as none:
        hc.pick(db_session, cat, date(2027, 7, 6))
    assert none.value.code == "none"
    with pytest.raises(hc.PickError) as bad:
        hc.pick(db_session, ben, date(2026, 12, 25))
    assert bad.value.code == "bad"
    signed_in(client, cat)
    response = client.post("/supporters/2027/pick", data={"day": "2027-07-06"}, headers=CHROME, follow_redirects=False)
    assert response.headers["location"] == "/supporters/2027?done=none#yours"


def test_a_set_aside_payment_drops_picks_it_no_longer_covers(client, db_session):
    ana = member(db_session, "ana")
    pay(client, "c-1", "ana@example.com", amount="3.00")
    hc.pick(db_session, ana, date(2027, 5, 1))
    db_session.query(models.KofiPayment).update({"dismissed_at": datetime.utcnow()})
    db_session.commit()
    assert hc.build(db_session).covered == 0


def test_gifts_fill_the_shared_pot(client, db_session):
    member(db_session, "ana")
    pay(client, "g-1", "ana@example.com", amount="9.00", message="OT-GIFT")
    cal = hc.build(db_session)
    assert cal.covered == 5
    assert all(info["user_id"] is None for info in cal.days.values())


def test_names_only_for_members_on_the_wall(client, db_session):
    ana, ben = member(db_session, "ana"), member(db_session, "ben")
    pay(client, "c-1", "ana@example.com", amount="3.00")
    pay(client, "c-2", "ben@example.com", amount="3.00")
    db_session.query(models.Supporter).filter_by(user_id=ana.id).update({"on_wall": True})
    db_session.commit()
    page = client.get("/supporters/2027", headers=CHROME).text
    assert "January 1: covered by ana (#1)" in page
    assert "January 2: covered by supporter #2" in page
    assert "ben" not in page.split('<div class="hc-months"', 1)[1]


def test_guest_page_and_counters(client, db_session):
    response = client.get("/supporters/2027", headers=CHROME)
    assert response.status_code == 200
    assert "noindex" in response.text
    assert "Nothing is covered yet. The first coffee pays for January 1." in response.text
    assert "Log in</a> to see your days" in response.text
    assert counted("calendar_seen") == 1
    assert 'data-kofi-place="calendar"' in response.text
    assert response.text.count('class="hc-month ') == 12
    assert response.text.count('data-day="2027-') == 365


def test_signed_out_pick_goes_to_login(client, db_session):
    response = client.post("/supporters/2027/pick", data={"day": "2027-01-01"}, headers=CHROME, follow_redirects=False)
    assert response.status_code == 303 and "#login" in response.headers["location"]


def test_page_without_costs_says_so(client, db_session, monkeypatch):
    monkeypatch.delenv("KOFI_MONTHLY_COSTS", raising=False)
    page = client.get("/supporters/2027", headers=CHROME).text
    assert "hosting numbers aren't set up yet" in page


def test_supporters_page_shows_the_calendar_in_place_of_the_month_meter(client, db_session):
    page = client.get("/supporters", headers=CHROME).text
    assert "2027 hosting" in page and "0</strong> of 365 days covered" in page
    assert 'href="/supporters/2027"' in page
    assert "Nothing in yet this month" not in page


def test_picks_close_when_2027_ends(db_session, monkeypatch):
    ana = member(db_session, "ana")
    monkeypatch.setattr(hc, "_now", lambda: datetime(2028, 1, 1, 0, 1))
    with pytest.raises(hc.PickError) as closed:
        hc.pick(db_session, ana, date(2027, 6, 1))
    assert closed.value.code == "closed"


def test_parse_day():
    assert hc.parse_day("2027-02-28") == date(2027, 2, 28)
    assert hc.parse_day("2027-02-29") is None
    assert hc.parse_day("2028-01-01") is None
    assert hc.parse_day("junk") is None


def test_a_pick_the_money_no_longer_covers_does_not_block_the_day(client, db_session):
    ana, ben = member(db_session, "ana"), member(db_session, "ben")
    pay(client, "c-1", "ana@example.com", amount="3.00")
    pay(client, "c-2", "ben@example.com", amount="3.00")
    hc.pick(db_session, ana, date(2027, 5, 1))
    db_session.query(models.KofiPayment).filter_by(message_id="c-1").update({"dismissed_at": datetime.utcnow()})
    db_session.commit()
    hc.pick(db_session, ben, date(2027, 5, 1))
    day = hc.build(db_session).days[date(2027, 5, 1)]
    assert day == {"user_id": ben.id, "picked": True}
