"""Nov 29 2026 sweep of December bingo (PR #355), from a frozen-clock walk of Nov 30 2026 to Dec 1 2027.

Found and fixed:
- After December the card kept counting: a 2027 pledge, a top nine, an advent door or a ballot made in
  January filled squares (and could tell friends about a "first line"), and a title removed in January
  emptied a stamped square, while the card said "Your card stays here as it ended." Counts now stop at
  the end of December and a card is final once December is over in every time zone.
- A ballot from an earlier year's awards filled the ballot square.
- The page, the shared card and the invite page kept offering a card to start ("Get my card, free",
  "race you to a bingo") after December, when starting one is refused.
- Shared cards and bingo invites (the member's friend invite token) were stored in Site stats under
  their full address.
- On 320-360px phones "Recommend", "December", "Christmas" and the top line of "Five advent doors" were
  cut off by the square's edges.
- Two requests counting a card at once could both tell friends about the first line.
- A friend's small card read to screen readers as 25 "filled" and "not yet" items.
- A member who switched off "Share my updates with friends" started a card that friends could see.
- test_bingo's "Rate three" helper rated whichever three rows came first, so a row-filling test failed on
  about one card layout in thirty.
"""
from datetime import datetime
from pathlib import Path

import pytest

from app import bingo, friend_feed, models, site_traffic
from app.bingo_data import EDITIONS
from app.routers import bingo as bingo_router

DEC_10 = datetime(2026, 12, 10, 18, 0)
JAN_3 = datetime(2027, 1, 3, 12, 0)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def at(monkeypatch):
    def set_now(when):
        monkeypatch.setattr(bingo, "_now", lambda: when)
        return when
    set_now(DEC_10)
    return set_now


def _member(db_session, username):
    user = models.User(username=username, email=f"{username}@example.com", hashed_password="x", is_verified=True)
    db_session.add(user)
    db_session.commit()
    return user


def _user(db_session, username="testuser"):
    return db_session.query(models.User).filter(models.User.username == username).one()


def _finish(db_session, user, title, when, year=2001):
    # added_at is set by hand: the column default is the real clock, which a later CI run would put in December.
    row = models.Movie(user_id=user.id, title=title, watched=True, year=year, added_at=when)
    db_session.add(row)
    db_session.flush()
    db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=row.id, title=title,
                                        action="completed", source="automatic", occurred_at=when))
    db_session.commit()
    return row


def _friends(db_session, a, b):
    low, high = sorted((a.id, b.id))
    db_session.add(models.Friendship(user1_id=low, user2_id=high))
    db_session.commit()


def _guest(client):
    client.headers.pop("Authorization", None)
    client.cookies.clear()
    return client


# ---------------------------------------------------------------- after December

def test_things_made_after_december_fill_nothing(db_session, at):
    user = _member(db_session, "late")
    after = datetime(2027, 1, 2, 9, 0)
    db_session.add(models.YearPledge(user_id=user.id, year=2027, created_at=after, updated_at=after))
    db_session.add(models.TopNine(token="late" + "x" * 16, owner_id=user.id, key_hash="k", year=2026, name="Mine",
                                  tiles="[]", tile_count=9, created_at=after, updated_at=after))
    for day in range(1, 6):
        db_session.add(models.AdventDoor(user_id=user.id, year=2026, day=day, opened_at=after))
    db_session.add(models.AwardBallot(user_id=user.id, show="grammys-2027", picks='{"a": "b"}', created_at=after))
    db_session.commit()
    counts = bingo.measure(db_session, user.id, 2026, now=JAN_3)["counts"]
    assert (counts["pledge"], counts["topnine"], counts["advent"], counts["ballot"]) == (0, 0, 0, 0)


def test_a_ballot_from_an_earlier_year_does_not_count(db_session, at):
    user = _member(db_session, "oldballot")
    db_session.add(models.AwardBallot(user_id=user.id, show="oscars-2026", picks='{"a": "b"}',
                                      created_at=datetime(2025, 12, 20)))
    db_session.commit()
    assert bingo.measure(db_session, user.id, 2026)["counts"]["ballot"] == 0
    db_session.add(models.AwardBallot(user_id=user.id, show="grammys-2027", picks='{"a": "b"}',
                                      created_at=datetime(2026, 11, 20)))
    db_session.commit()
    assert bingo.measure(db_session, user.id, 2026)["counts"]["ballot"] == 1


def test_card_is_final_once_december_is_over_everywhere(db_session, at):
    user, friend = _member(db_session, "finale"), _member(db_session, "watcher")
    _friends(db_session, user, friend)
    bingo.start(db_session, friend, 2026)
    card = bingo.start(db_session, user, 2026)
    film = _finish(db_session, user, "December Film", datetime(2026, 12, 5, 20, 0))
    keys = bingo.layout(2026, card.seed)
    film_at = keys.index("film")
    bingo.check(db_session, user, card)
    assert card.filled_mask >> film_at & 1
    # Logged on the evening of December 31 in Honolulu: January 1 in UTC, still December there.
    card.tz_minutes = -600
    db_session.add(models.ActivityEntry(user_id=user.id, category="movies", item_id=None, title="Log", action="noted",
                                        source="manual", occurred_at=datetime(2027, 1, 1, 7, 0)))
    db_session.commit()
    at(datetime(2027, 1, 1, 15, 0))
    result = bingo.check(db_session, user, card)
    assert bingo.measure(db_session, user.id, 2026, -600)["counts"]["days"] == 2
    assert card.checked_at == datetime(2027, 1, 1, 15, 0)
    mask = card.filled_mask
    # In January: the film is removed and a pledge is made. The card stays as it ended.
    at(JAN_3)
    db_session.query(models.ActivityEntry).filter(models.ActivityEntry.item_id == film.id).delete()
    db_session.delete(film)
    db_session.add(models.YearPledge(user_id=user.id, year=2027, created_at=JAN_3, updated_at=JAN_3))
    db_session.commit()
    result = bingo.check(db_session, user, card)
    db_session.refresh(card)
    assert result["mask"] == mask == card.filled_mask and card.checked_at == datetime(2027, 1, 1, 15, 0)
    film_cell = bingo.cells(2026, result["keys"], result["counts"], result["mask"])[film_at]
    assert film_cell["done"]
    assert db_session.query(models.Notification).filter(models.Notification.user_id == friend.id).count() == 0


def test_a_card_counted_twice_at_once_tells_friends_once(db_session, at, monkeypatch):
    alice, bob = _member(db_session, "alice2"), _member(db_session, "bob2")
    _friends(db_session, alice, bob)
    bingo.start(db_session, alice, 2026)
    card = bingo.start(db_session, bob, 2026)
    keys = bingo.layout(2026, card.seed)
    # Pretend every square of one line is done so the count makes a line.
    line = next(line for line in bingo.LINES if bingo.FREE not in line)
    wanted = {keys[position] for position in line}
    original = bingo.done_keys
    monkeypatch.setattr(bingo, "done_keys", lambda year, counts: set(original(year, counts)) | wanted)
    # Another request already stored the first line; this one still holds the card from before.
    db_session.query(models.BingoCard).filter(models.BingoCard.id == card.id).update(
        {models.BingoCard.first_line_at: datetime(2026, 12, 10, 17, 59)}, synchronize_session=False)
    bingo.check(db_session, bob, card)
    assert db_session.query(models.Notification).filter_by(user_id=alice.id, type="bingo_line").count() == 0
    db_session.refresh(card)
    assert card.first_line_at == datetime(2026, 12, 10, 17, 59)


def test_pages_stop_offering_a_card_after_december(authenticated_client, db_session, at):
    user = _user(db_session)
    authenticated_client.post("/api/bingo/2026/start", json={"tz": 0})
    url = authenticated_client.post("/api/bingo/2026/invite").json()["url"]
    token = url.rsplit("/", 1)[1]
    share = authenticated_client.post("/api/bingo/2026/share").json()["path"]
    at(JAN_3)
    mine = authenticated_client.get("/holidays/bingo").text
    assert "December is over. Your card stays here as it ended." in mine
    assert "data-bingo-invite" not in mine and "data-bingo-share" in mine
    owner_view = authenticated_client.get(share).text
    assert "how your card ended in December" in owner_view
    # Someone without a card.
    other = _member(db_session, "nocard")
    assert not bingo.state(db_session, other, 2026)["started"]
    late = bingo_router._member_card(2026, bingo.state(db_session, other, 2026))
    assert "The 2026 cards are closed" in late and "is ready" not in late and "data-bingo-start" not in late
    guest = _guest(authenticated_client)
    page = guest.get("/holidays/bingo").text
    assert "The 2026 cards are closed" in page and "Get my card, free" not in page
    assert "/?next=%2Fholidays%2Fbingo#signup" not in page and 'href="/#signup" data-bingo-signup' in page
    shared = guest.get(share).text
    assert "Get my card, free" not in shared and "Start my free library" in shared
    invite = guest.get(f"/holidays/bingo/with/{token}", follow_redirects=False)
    assert invite.status_code == 307 and invite.headers["location"] == f"/join/{token}"
    assert invite.headers["cache-control"] == "private, no-store"
    assert user.username in guest.get(f"/join/{token}").text


def test_admin_preview_does_not_say_december_is_over(db_session, at, monkeypatch):
    at(datetime(2026, 11, 28, 12, 0))
    admin = _member(db_session, "previewer")
    data = bingo.state(db_session, admin, 2026)
    assert not data["playing"] and not data["over"]
    html = bingo_router._member_card(2026, data)
    assert "December is over" not in html and "Cards can be started from December 1, 2026." in html


# ---------------------------------------------------------------- privacy

def test_bingo_links_are_masked_in_site_stats():
    assert site_traffic.clean_path("/holidays/bingo/c/AbCdEfGhIjKlMnOpQr12") == "/holidays/bingo/c/(private link)"
    assert site_traffic.clean_path("/holidays/bingo/with/ld9p2IOlcKTb_Y7XxV9n7A") == "/holidays/bingo/with/(private link)"
    assert site_traffic.clean_path("/holidays/bingo") == "/holidays/bingo"
    assert site_traffic.clean_path("/holidays/bingo/2026/card.png") == "/holidays/bingo/2026/card.png"


def test_card_starts_hidden_when_feed_sharing_is_off(db_session, at):
    quiet, open_ = _member(db_session, "quiet"), _member(db_session, "chatty")
    friend_feed.set_sharing(db_session, quiet.id, False)
    assert bingo.start(db_session, quiet, 2026).friends_see is False
    assert bingo.start(db_session, open_, 2026).friends_see is True


# ---------------------------------------------------------------- phones and screen readers

def test_friends_cards_are_one_picture_to_screen_readers():
    rows = [{"name": "dana", "squares": 3, "lines": 0, "mask": (1 << bingo.FREE) | 0b111, "full": False,
             "profile": "/u/dana"}]
    html = bingo_router._friends_html(rows)
    assert 'role="img" aria-label="dana&#x27;s card: 3 of 24 squares filled"' in html
    assert "not yet" not in html and 'class="bg-grid" aria-hidden="true"' in html
    script = (ROOT / "app" / "static" / "bingo.js").read_text(encoding="utf-8")
    assert "board.setAttribute('role', 'img')" in script and "item.appendChild(el('span', 'bg-sr'" not in script
    # The member's own card still names every square.
    cells = bingo.cells(2026, bingo.sample_layout(2026), {}, 1 << bingo.FREE)
    own = bingo_router.grid_html(cells, "Your bingo card, row by row")
    assert 'aria-label="Your bingo card, row by row"' in own and "Finish a film, not yet" in own


def test_long_words_on_the_card_can_break_on_small_phones():
    for item in EDITIONS[2026]["squares"]:
        for word in item["short"].split():
            letters = word.replace("­", "")
            if len(letters) >= 9 or letters == "December":
                assert "­" in word, item["key"]
        assert "­" not in item["label"], item["key"]
    css = (ROOT / "app" / "static" / "bingo.css").read_text(encoding="utf-8")
    assert "container-type: inline-size" in css and "min-height: calc((100cqi - 16px) / 5)" in css


def test_page_is_not_counted_twice_on_load(authenticated_client, at):
    authenticated_client.post("/api/bingo/2026/start", json={"tz": -300})
    page = authenticated_client.get("/holidays/bingo").text
    assert 'data-bingo-tz="-300"' in page
    script = (ROOT / "app" / "static" / "bingo.js").read_text(encoding="utf-8")
    assert "drawnZone !== zone()" in script
