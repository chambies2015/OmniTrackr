"""Brackets (/bracket): pick 4, 8 or 16 titles, send the link, let the group chat vote it down to one (Dec 2026).

Anyone can make a bracket, with or without an account. The titles are seeded in the order
the maker lists them (1 plays the last seed, 2 the second-to-last, and so on). Everyone who
opens the link votes on each matchup of the open round. A round closes when the maker
closes it, or on its own after a day or two if the maker chose a timer; the title with
more votes moves on, and a tie goes to the higher seed. The last title standing wins.

The site runs its own brackets too (HOUSE, app/bracket_house.py): same rules, rounds that
close on fixed dates, and a written page that search engines may index.

Titles are stored as plain data, like a top nine (app/top_nine.py), so a bracket never reads
or changes anyone's library. Votes keep only who voted as "u<member id>" or a keyed hash of
a browser cookie. Brackets made without an account have no owner: the browser that made one
holds an edit key, the bracket stops working after GUEST_DAYS, and signing up claims it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, tier_list, title_pages, top_nine
from .tier_list_shares import text_allowed

BASE_PATH = "/bracket"
SIZES = (4, 8, 16)
ROUND_HOURS = (24, 48)
MAX_NAME = 60
GUEST_DAYS = 60
GUEST_MAX_LIVE = 6       # live brackets per browser without an account
MEMBER_MAX = 24
CLAIM_MAX = 12
MINE_SHOWN = 24
NOTE_VOTED = "bracket_voted"
NOTE_WON = "bracket_won"
TOKEN_SIZE = 12
LOCAL_ZONE = ZoneInfo("America/Los_Angeles")


class BracketError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------- shape of a bracket

def round_count(size: int) -> int:
    return {4: 2, 8: 3, 16: 4}[size]


def seed_order(size: int) -> list[int]:
    """Entrant indexes (0 = top seed) in bracket order, so 1 and 2 can only meet in the final."""
    order = [0]
    while len(order) < size:
        total = len(order) * 2
        order = [seed for pair in ((seed, total - 1 - seed) for seed in order) for seed in pair]
    return order


def round_name(size: int, index: int) -> str:
    left = size >> index
    if left == 2:
        return "Final"
    if left == 4:
        return "Semi-finals"
    if left == 8:
        return "Quarter-finals"
    return "First round"


def winners_of(bracket: models.Bracket) -> list[list[int]]:
    try:
        data = json.loads(bracket.winners or "[]")
    except ValueError:
        data = []
    return [list(row) for row in data if isinstance(row, list)] if isinstance(data, list) else []


def entrants_of(bracket: models.Bracket) -> list[dict]:
    try:
        data = json.loads(bracket.entrants or "[]")
    except ValueError:
        data = []
    return [row for row in (data if isinstance(data, list) else []) if isinstance(row, dict)]


def pairings(size: int, winners: list[list[int]]) -> list[list[tuple[Optional[int], Optional[int]]]]:
    """Every round's matchups as (entrant index, entrant index); None where the earlier round isn't decided."""
    order = seed_order(size)
    rounds = [[(order[i], order[i + 1]) for i in range(0, size, 2)]]
    for index in range(1, round_count(size)):
        before = winners[index - 1] if index - 1 < len(winners) else None
        matches = []
        for match in range(size >> (index + 1)):
            if before is None:
                matches.append((None, None))
            else:
                matches.append((before[match * 2], before[match * 2 + 1]))
        rounds.append(matches)
    return rounds


def done(bracket: models.Bracket) -> bool:
    return bracket.round_index >= round_count(bracket.size)


def champion(bracket: models.Bracket) -> Optional[int]:
    winners = winners_of(bracket)
    return winners[-1][0] if done(bracket) and winners and winners[-1] else None


# ---------------------------------------------------------------- small helpers

def valid_token(token) -> bool:
    return top_nine.valid_token(token)


def path_for(bracket: models.Bracket) -> str:
    if bracket.slug:
        return f"{BASE_PATH}/{bracket.slug}"
    return f"{BASE_PATH}/b/{bracket.token}"


def key_hash(key: str) -> str:
    return hashlib.sha256(f"bracket:{key}".encode("utf-8")).hexdigest()


def key_matches(bracket: models.Bracket, key) -> bool:
    return (isinstance(key, str) and 20 <= len(key) <= 80 and bracket.slug is None
            and hmac.compare_digest(bracket.key_hash, key_hash(key)))


def _clean(value, limit: int) -> str:
    return " ".join(top_nine.tidy(value).split())[:limit]


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def default_name(entrants: list[dict]) -> str:
    kinds = {entry["kind"] for entry in entrants}
    if len(kinds) == 1:
        return f"Which {top_nine.KIND_SHORT[next(iter(kinds))].lower()} wins?"
    return "Which one wins?"


def clean_bracket(payload: dict) -> tuple[str, list[dict], Optional[int]]:
    """(name, entrants in seed order, round hours) from what a browser sent, or BracketError."""
    source = payload.get("entrants") if isinstance(payload.get("entrants"), list) else []
    entrants, seen = [], set()
    for raw in source[:max(SIZES) + 1]:
        tile = top_nine.clean_tile(raw)
        if tile is None:
            continue
        identity = (tile["title"].casefold(), tile["kind"], tile["year"] or 0)
        if identity in seen:
            continue
        seen.add(identity)
        entrants.append(tile)
    if len(entrants) not in SIZES:
        raise BracketError("A bracket needs exactly 4, 8 or 16 different titles. "
                           f"This one has {len(entrants)}.")
    name = _clean(payload.get("name"), MAX_NAME) or default_name(entrants)
    texts = [name] + [part for tile in entrants for part in (tile["title"], tile["creator"] or "")]
    if not all(text_allowed(text) for text in texts if text):
        raise BracketError("Links, email addresses and phone numbers can't go in a bracket. "
                           "Take them out of the name or the titles and try again.")
    if any(top_nine._promotional(text) for text in texts if text):
        raise BracketError("That reads like an ad, so it can't go in a bracket. Change the name or the titles "
                           "and try again.")
    hours = payload.get("round_hours")
    hours = hours if hours in ROUND_HOURS else None
    return name, entrants, hours


# ---------------------------------------------------------------- storage

def _live(db: Session, bracket: Optional[models.Bracket]) -> Optional[models.Bracket]:
    if bracket is None or (bracket.expires_at is not None and bracket.expires_at <= _now()):
        return None
    if bracket.owner_id is not None:
        active = db.query(models.User.is_active).filter(models.User.id == bracket.owner_id).scalar()
        if not active:
            return None
    return bracket


def by_token(db: Session, token, *, lock: bool = False) -> Optional[models.Bracket]:
    """A live bracket made by someone (never one of the site's own), or None."""
    if not valid_token(token):
        return None
    query = db.query(models.Bracket).filter(models.Bracket.token == token, models.Bracket.slug.is_(None))
    if lock and db.get_bind().dialect.name != "sqlite":
        query = query.with_for_update()
    return _live(db, query.first())


def _purge_expired(db: Session) -> None:
    expired = (db.query(models.Bracket.id)
               .filter(models.Bracket.expires_at.isnot(None), models.Bracket.expires_at <= _now())
               .limit(200).all())
    if expired:
        ids = [row.id for row in expired]
        db.query(models.BracketVote).filter(models.BracketVote.bracket_id.in_(ids)).delete(synchronize_session=False)
        db.query(models.Bracket).filter(models.Bracket.id.in_(ids)).delete(synchronize_session=False)


def _new_token(db: Session) -> str:
    while True:
        token = secrets.token_urlsafe(TOKEN_SIZE)
        if not db.query(models.Bracket.id).filter(models.Bracket.token == token).first():
            return token


def create(db: Session, user, visitor: Optional[str], payload: dict) -> tuple[models.Bracket, str]:
    """A new bracket and its edit key (shown once, to the browser that made it)."""
    name, entrants, hours = clean_bracket(payload)
    _purge_expired(db)
    now = _now()
    if user is not None:
        count = db.query(models.Bracket.id).filter(models.Bracket.owner_id == user.id).count()
        if count >= MEMBER_MAX:
            raise BracketError(f"You have {MEMBER_MAX} brackets. Delete one to make another.", 409)
    else:
        live = (db.query(models.Bracket.id)
                .filter(models.Bracket.owner_id.is_(None), models.Bracket.slug.is_(None),
                        models.Bracket.visitor == visitor).count() if visitor else 0)
        if live >= GUEST_MAX_LIVE:
            raise BracketError("This browser already has a few brackets going. Create a free account to make more "
                               "and keep them for good.", 409)
    source = None
    if payload.get("source"):
        source = by_token(db, payload.get("source")) or house_by_slug(db, payload.get("source"))
    key = secrets.token_urlsafe(24)
    bracket = models.Bracket(
        token=_new_token(db), owner_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=key_hash(key), name=name, size=len(entrants),
        entrants=_dump(entrants), winners="[]", round_index=0, round_hours=hours,
        round_ends_at=now + timedelta(hours=hours) if hours else None,
        source_id=source.id if source is not None else None, created_at=now, updated_at=now,
        expires_at=None if user is not None else now + timedelta(days=GUEST_DAYS))
    db.add(bracket)
    db.commit()
    db.refresh(bracket)
    return bracket, key


def can_edit(bracket: models.Bracket, user, key) -> bool:
    if bracket.slug is not None:
        return False
    if user is not None and bracket.owner_id == user.id:
        return True
    return bracket.owner_id is None and key_matches(bracket, key)


def delete(db: Session, bracket: models.Bracket, user, key) -> None:
    if not can_edit(bracket, user, key):
        raise BracketError("Only the person who made this bracket can delete it.", 403)
    db.query(models.BracketVote).filter(models.BracketVote.bracket_id == bracket.id).delete(synchronize_session=False)
    db.delete(bracket)
    db.commit()


def claim(db: Session, user, links) -> list[str]:
    """Brackets this browser made before signing up move into the member's account. Returns their tokens."""
    claimed = []
    for link in (links if isinstance(links, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        bracket = by_token(db, link.get("token"), lock=True)
        if bracket is None or bracket.owner_id is not None or not key_matches(bracket, link.get("key")):
            continue
        if db.query(models.Bracket.id).filter(models.Bracket.owner_id == user.id).count() >= MEMBER_MAX:
            break
        bracket.owner_id = user.id
        bracket.visitor = None
        bracket.expires_at = None
        db.flush()
        claimed.append(bracket.token)
    if claimed:
        db.commit()
    return claimed


def count_view(db: Session, bracket: models.Bracket) -> None:
    db.query(models.Bracket).filter(models.Bracket.id == bracket.id) \
        .update({models.Bracket.views: models.Bracket.views + 1}, synchronize_session=False)
    db.commit()


# ---------------------------------------------------------------- the site's own brackets

def house_closes(slug: str) -> list[datetime]:
    """When each round of a site bracket closes (UTC, naive): the end of the written day in California."""
    from .bracket_house import HOUSE
    out = []
    for day in HOUSE[slug]["closes"]:
        local = datetime.fromisoformat(day).replace(tzinfo=LOCAL_ZONE) + timedelta(days=1)
        out.append(local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None))
    return out


def house_by_slug(db: Session, slug, *, lock: bool = False) -> Optional[models.Bracket]:
    """The stored row for one of the site's brackets, made the first time anyone opens it."""
    from .bracket_house import HOUSE
    if not isinstance(slug, str) or slug not in HOUSE:
        return None
    row = db.query(models.Bracket).filter(models.Bracket.slug == slug).first()
    if row is not None:
        if lock and db.get_bind().dialect.name != "sqlite":
            db.refresh(row, with_for_update=True)
        return row
    house = HOUSE[slug]
    entrants = [{"title": entry["title"], "kind": entry["kind"], "year": entry.get("year"), "slug": None,
                 "creator": entry.get("creator"), "image": None} for entry in house["entrants"]]
    now = _now()
    row = models.Bracket(token=_new_token(db), slug=slug, owner_id=None, visitor=None,
                         key_hash=secrets.token_hex(32), name=house["name"], size=len(entrants),
                         entrants=_dump(entrants), winners="[]", round_index=0, round_hours=None,
                         round_ends_at=house_closes(slug)[0], created_at=now, updated_at=now)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return db.query(models.Bracket).filter(models.Bracket.slug == slug).first()
    db.refresh(row)
    return row


# ---------------------------------------------------------------- votes and rounds

def voter_for(user, visitor: Optional[str]) -> Optional[str]:
    if user is not None:
        return f"u{user.id}"
    return f"v{visitor}" if visitor else None


def tallies(db: Session, bracket: models.Bracket) -> dict[tuple[int, int], list[int]]:
    """(round, match) -> [votes for the first title, votes for the second]."""
    out: dict = {}
    rows = (db.query(models.BracketVote.round_index, models.BracketVote.match, models.BracketVote.pick,
                     func.count(models.BracketVote.id))
            .filter(models.BracketVote.bracket_id == bracket.id)
            .group_by(models.BracketVote.round_index, models.BracketVote.match, models.BracketVote.pick).all())
    for round_index, match, pick, count in rows:
        if pick in (0, 1):
            out.setdefault((round_index, match), [0, 0])[pick] = int(count)
    return out


def my_votes(db: Session, bracket: models.Bracket, voter: Optional[str]) -> dict[tuple[int, int], int]:
    if not voter:
        return {}
    rows = (db.query(models.BracketVote.round_index, models.BracketVote.match, models.BracketVote.pick)
            .filter(models.BracketVote.bracket_id == bracket.id, models.BracketVote.voter == voter).all())
    return {(row[0], row[1]): row[2] for row in rows}


def voter_count(db: Session, bracket: models.Bracket) -> int:
    return int(db.query(func.count(func.distinct(models.BracketVote.voter)))
               .filter(models.BracketVote.bracket_id == bracket.id).scalar() or 0)


def _close_round(db: Session, bracket: models.Bracket, now: datetime) -> None:
    """Winners of the open round move on: more votes wins, a tie goes to the higher seed (lower index)."""
    if done(bracket):
        return
    index = bracket.round_index
    matches = pairings(bracket.size, winners_of(bracket))[index]
    counts = tallies(db, bracket)
    picked = []
    for match, (first, second) in enumerate(matches):
        votes = counts.get((index, match), [0, 0])
        if votes[0] > votes[1]:
            picked.append(first)
        elif votes[1] > votes[0]:
            picked.append(second)
        else:
            picked.append(min(first, second))
    winners = winners_of(bracket)[:index] + [picked]
    bracket.winners = _dump(winners)
    bracket.round_index = index + 1
    bracket.updated_at = now
    if done(bracket):
        bracket.round_ends_at = None
        bracket.finished_at = now
        _tell_finished(db, bracket)
    elif bracket.slug:
        closes = house_closes(bracket.slug)
        bracket.round_ends_at = closes[bracket.round_index] if bracket.round_index < len(closes) else now
    elif bracket.round_hours:
        # A round that ran out while nobody looked starts its clock from when it closed, not from now.
        # A round the maker closed early starts the next one now, so it gets its full day and no more.
        start = min(bracket.round_ends_at, now) if bracket.round_ends_at else now
        bracket.round_ends_at = max(start, now - timedelta(hours=bracket.round_hours)) + timedelta(
            hours=bracket.round_hours)
    else:
        bracket.round_ends_at = None


def settle(db: Session, bracket: models.Bracket, now: Optional[datetime] = None) -> models.Bracket:
    """Close every round whose time ran out. Cheap when nothing is due; commits when something closed."""
    now = now or _now()
    if done(bracket) or bracket.round_ends_at is None or bracket.round_ends_at > now:
        return bracket
    if db.get_bind().dialect.name != "sqlite":
        db.refresh(bracket, with_for_update=True)
    changed = False
    while not done(bracket) and bracket.round_ends_at is not None and bracket.round_ends_at <= now:
        _close_round(db, bracket, now)
        changed = True
    if changed:
        db.commit()
        db.refresh(bracket)
    else:
        db.rollback()
    return bracket


def close_round(db: Session, bracket: models.Bracket, user, key, round_index) -> models.Bracket:
    """The maker closes the open round by hand. ``round_index`` must be the open one, so a double tap
    (or two tabs) can't close two rounds."""
    if not can_edit(bracket, user, key):
        raise BracketError("Only the person who made this bracket can close a round.", 403)
    if done(bracket):
        raise BracketError("This bracket is already decided.", 409)
    if round_index != bracket.round_index:
        raise BracketError("That round is already closed. Reload to see where the bracket is now.", 409)
    _close_round(db, bracket, _now())
    db.commit()
    db.refresh(bracket)
    return bracket


def vote(db: Session, bracket: models.Bracket, user, voter: Optional[str], round_index, match, pick) -> list[int]:
    """Vote (or change a vote) on a matchup of the open round. Returns that matchup's counts."""
    if voter is None:
        raise BracketError("Voting needs cookies switched on for this site.", 400)
    if done(bracket):
        raise BracketError("This bracket is already decided.", 409)
    if round_index != bracket.round_index:
        raise BracketError("That round has closed. Reload to vote in the next one.", 409)
    matches = pairings(bracket.size, winners_of(bracket))[bracket.round_index]
    if not isinstance(match, int) or not 0 <= match < len(matches) or pick not in (0, 1):
        raise BracketError("That matchup isn't in this round.", 400)
    existing = (db.query(models.BracketVote)
                .filter(models.BracketVote.bracket_id == bracket.id, models.BracketVote.round_index == round_index,
                        models.BracketVote.match == match, models.BracketVote.voter == voter).first())
    first_vote = False
    if existing is not None:
        existing.pick = pick
    else:
        first_vote = not db.query(models.BracketVote.id).filter(
            models.BracketVote.bracket_id == bracket.id, models.BracketVote.voter == voter).first()
        db.add(models.BracketVote(bracket_id=bracket.id, round_index=round_index, match=match, pick=pick,
                                  voter=voter, user_id=user.id if user is not None else None, created_at=_now()))
    if first_vote and bracket.owner_id is not None and (user is None or user.id != bracket.owner_id):
        _notify(db, bracket.owner_id, NOTE_VOTED, f"Someone voted in your bracket {bracket.name}.",
                path_for(bracket), one_unread=True)
    try:
        db.commit()
    except IntegrityError:
        # Two taps at once from the same voter: the other request already stored the vote.
        db.rollback()
    return tallies(db, bracket).get((round_index, match), [0, 0])


# Without an account a voter is only a browser cookie, so clearing it would give a fresh vote each time.
# Each network address can therefore bring at most NEW_GUESTS_PER_ADDRESS new guest voters into one
# bracket a day. That is plenty for a family or a flat on one connection. Only a keyed hash of
# (bracket, address) is kept, in this process's memory, for a day. Tests turn this off like the rate
# limiter; the test of this guard turns it back on.
NEW_GUESTS_PER_ADDRESS = 12
GUEST_ADDRESS_GUARD = os.getenv("TESTING", "").lower() != "true"
_GUEST_ADDRESS_TTL = 24 * 3600
_GUEST_ADDRESS_MAX = 50_000
_guest_addresses: "OrderedDict[str, tuple[float, int]]" = OrderedDict()
_guest_lock = threading.Lock()


def new_guest_allowed(bracket_id: int, address: str, now: Optional[float] = None) -> bool:
    """True (and counted) while this address has brought fewer than the daily number of new guest voters."""
    if not GUEST_ADDRESS_GUARD:
        return True
    from . import auth
    now = time.time() if now is None else now
    key = hmac.new(auth.SECRET_KEY.encode("utf-8"), f"bracket:{bracket_id}:{address}".encode("utf-8"),
                   hashlib.sha256).hexdigest()
    with _guest_lock:
        while _guest_addresses:
            oldest, (since, _) = next(iter(_guest_addresses.items()))
            if now - since < _GUEST_ADDRESS_TTL:
                break
            _guest_addresses.popitem(last=False)
        since, count = _guest_addresses.get(key, (now, 0))
        if count >= NEW_GUESTS_PER_ADDRESS:
            return False
        _guest_addresses[key] = (since, count + 1)
        while len(_guest_addresses) > _GUEST_ADDRESS_MAX:
            _guest_addresses.popitem(last=False)
    return True


def clear_guest_addresses() -> None:
    with _guest_lock:
        _guest_addresses.clear()


def _notify(db: Session, user_id: int, kind: str, message: str, link: str, *, one_unread: bool) -> None:
    if one_unread:
        waiting = db.query(models.Notification.id).filter(
            models.Notification.user_id == user_id, models.Notification.type == kind,
            models.Notification.read_at.is_(None)).first()
        if waiting is not None:
            return
    db.add(models.Notification(user_id=user_id, type=kind, message=message[:250], link=link))


def _tell_finished(db: Session, bracket: models.Bracket) -> None:
    """Members who voted (and the maker) hear who won. Added to the session; the caller commits."""
    entrants = entrants_of(bracket)
    winners = winners_of(bracket)
    if not winners or not winners[-1] or winners[-1][0] >= len(entrants):
        return
    title = entrants[winners[-1][0]]["title"]
    people = {row[0] for row in db.query(models.BracketVote.user_id).filter(
        models.BracketVote.bracket_id == bracket.id, models.BracketVote.user_id.isnot(None)).distinct()}
    if bracket.owner_id is not None:
        people.add(bracket.owner_id)
    for user_id in list(people)[:200]:
        _notify(db, user_id, NOTE_WON, f"{title} won {bracket.name}.", path_for(bracket), one_unread=False)


# ---------------------------------------------------------------- what a page shows

def credit(db: Session, bracket: models.Bracket) -> Optional[tuple[str, str]]:
    if bracket.owner_id is None:
        return None
    from .public_profiles import profile_path
    row = (db.query(models.User, models.PublicProfile)
           .outerjoin(models.PublicProfile, models.PublicProfile.user_id == models.User.id)
           .filter(models.User.id == bracket.owner_id, models.User.is_active == True).first())  # noqa: E712
    if row is None:
        return None
    user, profile = row
    if profile is not None and profile.enabled:
        return user.username, profile_path(user)
    return None


def _with_covers(db: Session, entrants: list[dict]) -> list[dict]:
    """Entrants with a cover from the site's cache where they have none, and a title page link where one
    exists. Never fetches."""
    from . import explore_art, title_search
    missing = [(row["kind"], row["title"], row.get("year")) for row in entrants if not row.get("image")]
    covers = {}
    if missing:
        try:
            covers = explore_art.cached_posters(db, missing)
        except Exception:
            db.rollback()
    try:
        pages = {(entry["kind"], entry["slug"]) for entry in title_search.index(db)}
    except Exception:
        pages = set()
    out = []
    for index, row in enumerate(entrants):
        image = row.get("image") or covers.get((row["kind"], row["title"], row.get("year")))
        image = image if tier_list.image_allowed(image) and str(image).startswith("https://") else None
        slug = row.get("slug") or title_pages.title_slug(row["title"], row.get("year"))
        out.append({**row, "image": image, "seed": index + 1, "label": top_nine.KIND_SHORT.get(row["kind"], ""),
                    "url": f"/titles/{row['kind']}/{slug}" if (row["kind"], slug) in pages else None})
    return out


def ends_words(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    """ "in 5 hours", "in 2 days", "in a few minutes" for a round's timer."""
    if when is None:
        return ""
    seconds = (when - (now or _now())).total_seconds()
    if seconds <= 0:
        return "any moment now"
    hours = seconds / 3600
    if hours < 1:
        return "in under an hour"
    if hours < 36:
        whole = int(hours + 0.5)
        return f"in {whole} hour{'s' if whole != 1 else ''}"
    days = int(hours / 24 + 0.5)
    return f"in {days} days"


def public_state(db: Session, bracket: models.Bracket, voter: Optional[str] = None,
                 now: Optional[datetime] = None) -> dict:
    """Everything a page or the API shows. Vote counts on the open round only for matchups this voter has
    voted on (so the first votes don't sway the rest); closed rounds show all their counts."""
    now = now or _now()
    entrants = _with_covers(db, entrants_of(bracket))
    winners = winners_of(bracket)
    counts = tallies(db, bracket)
    mine = my_votes(db, bracket, voter)
    rounds = []
    for index, matches in enumerate(pairings(bracket.size, winners)):
        rows = []
        for match, (first, second) in enumerate(matches):
            closed = index < bracket.round_index
            winner = winners[index][match] if closed else None
            my_pick = mine.get((index, match))
            shown = closed or my_pick is not None
            rows.append({"match": match, "a": first, "b": second, "winner": winner, "mine": my_pick,
                         "votes": counts.get((index, match), [0, 0]) if shown else None})
        rounds.append({"index": index, "name": round_name(bracket.size, index), "matches": rows,
                       "state": "closed" if index < bracket.round_index else
                       ("open" if index == bracket.round_index else "later")})
    named = credit(db, bracket)
    open_matches = rounds[bracket.round_index]["matches"] if not done(bracket) else []
    return {
        "token": bracket.token, "slug": bracket.slug, "path": path_for(bracket), "name": bracket.name,
        "size": bracket.size, "entrants": entrants, "rounds": rounds, "round": bracket.round_index,
        "round_name": round_name(bracket.size, bracket.round_index) if not done(bracket) else None,
        "done": done(bracket), "champion": champion(bracket),
        "ends_at": bracket.round_ends_at.isoformat() + "Z" if bracket.round_ends_at and not done(bracket) else None,
        "ends_words": ends_words(bracket.round_ends_at, now) if not done(bracket) else "",
        "timer": bracket.round_hours, "house": bracket.slug is not None,
        "voted": sum(1 for row in open_matches if row["mine"] is not None), "to_vote": len(open_matches),
        "voters": voter_count(db, bracket), "views": bracket.views or 0,
        "by": named[0] if named else None, "by_url": named[1] if named else None,
        "member": bracket.owner_id is not None, "version": fingerprint(bracket),
    }


def fingerprint(bracket: models.Bracket) -> str:
    return hashlib.sha256(json.dumps([bracket.id, bracket.name, bracket.entrants, bracket.winners,
                                      bracket.round_index]).encode("utf-8")).hexdigest()[:16]


def owner_reply(bracket: models.Bracket, key: Optional[str] = None) -> dict:
    reply = {"token": bracket.token, "path": path_for(bracket), "url": f"https://omnitrackr.xyz{path_for(bracket)}",
             "size": bracket.size, "member": bracket.owner_id is not None,
             "expires_at": bracket.expires_at.isoformat() + "Z" if bracket.expires_at else None}
    if key:
        reply["key"] = key
    return reply


def mine(db: Session, user) -> list[dict]:
    rows = (db.query(models.Bracket).filter(models.Bracket.owner_id == user.id)
            .order_by(models.Bracket.updated_at.desc(), models.Bracket.id.desc()).limit(MINE_SHOWN).all())
    out = []
    for row in rows:
        entrants = entrants_of(row)
        won = champion(row)
        out.append({"token": row.token, "path": path_for(row), "name": row.name, "size": row.size,
                    "done": done(row), "round_name": None if done(row) else round_name(row.size, row.round_index),
                    "champion": entrants[won]["title"] if won is not None and won < len(entrants) else None,
                    "views": row.views or 0})
    return out


def card_facts(db: Session, bracket: models.Bracket) -> dict:
    """What the link picture draws: the champion, or the open round's matchups."""
    state = public_state(db, bracket)
    entrants = state["entrants"]
    if state["done"] and state["champion"] is not None:
        final = state["rounds"][-1]["matches"][0]
        loser = final["b"] if final["winner"] == final["a"] else final["a"]
        votes = final["votes"] or [0, 0]
        return {"name": state["name"], "done": True, "champion": entrants[state["champion"]],
                "runner_up": entrants[loser] if loser is not None else None,
                "score": sorted(votes, reverse=True), "voters": state["voters"]}
    open_round = state["rounds"][state["round"]]
    pairs = [(entrants[row["a"]], entrants[row["b"]]) for row in open_round["matches"]
             if row["a"] is not None and row["b"] is not None]
    return {"name": state["name"], "done": False, "round_name": open_round["name"], "pairs": pairs,
            "size": state["size"], "voters": state["voters"]}
