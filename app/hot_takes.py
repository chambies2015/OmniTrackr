"""Hot takes (/hot-takes): write three to seven opinions, share the link, and see who agrees (Dec 2026).

Anyone can write a set, with or without an account. The set gets a link at
/hot-takes/<token> and two pictures (a link preview and a story, app/hot_takes_card.py).
Whoever opens the link answers each take with Agree, No way or Haven't seen it, and
only then sees how everyone else answered. The more people disagree with a take, the
hotter it is.

Votes are anonymous: a member's vote is keyed by their id, anyone else's by a keyed hash
of a browser cookie, and the maker only ever sees counts. Sets made without an account
work like top nines (app/top_nine.py): an edit key in the browser, GUEST_DAYS to live,
and signing up claims them.

The editors keep a house set on /hot-takes itself (HOUSE_TAKES), so a visitor can try
voting before writing anything. It is a row like any other, found by HOUSE_TOKEN.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from collections import OrderedDict
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models
from .tier_list_shares import text_allowed
from .top_nine import _promotional, tidy

MIN_TAKES = 3
MAX_TAKES = 7
MAX_TEXT = 160
MAX_NAME = 40
GUEST_DAYS = 60
GUEST_MAX_LIVE = 6       # live sets per browser without an account
MEMBER_MAX = 24
CLAIM_MAX = 12
MINE_SHOWN = 24
MIN_VOTES = 3            # answers (agree + disagree) before a take gets a temperature
THEMES = ("ember", "night", "paper")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,32}$")
TAKE_ID = re.compile(r"^[A-Za-z0-9]{4,12}$")
VOTES = {"agree": 1, "disagree": -1, "unseen": 0}
NOTE_TYPE = "hot_takes_voted"
BASE_PATH = "/hot-takes"

# (lowest share of "No way" answers, label). The more people disagree, the hotter the take.
HEAT_BANDS = ((0.8, "Scorching"), (0.6, "Very hot"), (0.4, "Hot"), (0.2, "Warm"), (0.0, "Room temperature"))

# Half-written takes the maker offers. "___" is where the title goes.
STARTERS = (
    "___ is overrated.",
    "___ is better than ___, and it isn't close.",
    "___ should have ended after the first season.",
    "The ending of ___ was fine, actually.",
    "I'd rewatch ___ before starting anything new.",
    "The book of ___ is worse than the film.",
    "___ is the best thing I finished this year.",
    "Nobody will admit it, but ___ is boring.",
)

HOUSE_TOKEN = "omnitrackr-house-takes"
HOUSE_NAME = "The editors' hot takes"
# Stable ids: votes hang off them. Change a take's words and give it a new id; never reuse one.
HOUSE_TAKES = (
    {"id": "h26a01", "text": "Audiobooks count as reading."},
    {"id": "h26a02", "text": "Interstellar is a better film than Inception."},
    {"id": "h26a03", "text": "Most streaming seasons would be better at six episodes instead of ten."},
    {"id": "h26a04", "text": "The ending of Attack on Titan was fine, actually."},
    {"id": "h26a05", "text": "The Last of Us Part II is a better game than Part I."},
    {"id": "h26a06", "text": "A film over two and a half hours needs a very good reason to be that long."},
    {"id": "h26a07", "text": "One Piece is still worth starting now, all thousand-plus episodes of it."},
    {"id": "h26a08", "text": "Podcasts should be heard at normal speed. Nobody needs 1.5x."},
    {"id": "h26a09", "text": "Manga reads better in print than on a phone."},
)


class HotTakesError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.utcnow()


def default_name() -> str:
    return "My hot takes"


def valid_token(token) -> bool:
    return isinstance(token, str) and TOKEN.match(token) is not None


def path_for(row: models.HotTakeSet) -> str:
    return f"{BASE_PATH}/{row.token}"


def is_house(row: models.HotTakeSet) -> bool:
    return row.token == HOUSE_TOKEN


def key_hash(key: str) -> str:
    return hashlib.sha256(f"hot-takes:{key}".encode("utf-8")).hexdigest()


def key_matches(row: models.HotTakeSet, key) -> bool:
    return isinstance(key, str) and 20 <= len(key) <= 80 and hmac.compare_digest(row.key_hash, key_hash(key))


def _clean_text(value, limit: int) -> str:
    text = " ".join(tidy(value).split())[:limit]
    # Zero-width spaces, joiners and the like aren't whitespace to split(), so a take made only of them
    # would show as a blank line people are asked to vote on.
    return text if any(not char.isspace() and unicodedata.category(char) != "Cf" for char in text) else ""


def _new_take_id() -> str:
    return secrets.token_hex(4)


# ---------------------------------------------------------------- the takes

def takes_of(row: models.HotTakeSet) -> list[dict]:
    try:
        data = json.loads(row.takes or "[]")
    except ValueError:
        data = []
    limit = len(HOUSE_TAKES) if is_house(row) else MAX_TAKES
    return [take for take in (data if isinstance(data, list) else [])[:limit]
            if isinstance(take, dict) and isinstance(take.get("text"), str) and isinstance(take.get("id"), str)]


def clean_set(name, theme, takes, previous: Optional[list] = None) -> tuple[str, str, list[dict]]:
    """(name, theme, takes) from what a browser sent, or HotTakesError.

    A take whose words haven't changed keeps its id (and so its votes); changed words get a new one.
    """
    name = _clean_text(name, MAX_NAME) or default_name()
    theme = theme if theme in THEMES else THEMES[0]
    kept = {" ".join(take["text"].casefold().split()): take["id"] for take in (previous or [])}
    out, seen = [], set()
    for raw in (takes if isinstance(takes, list) else [])[:MAX_TAKES]:
        text = _clean_text(raw.get("text") if isinstance(raw, dict) else raw, MAX_TEXT)
        if not text or "___" in text:
            continue
        folded = " ".join(text.casefold().split())
        if folded in seen:
            continue
        seen.add(folded)
        out.append({"id": kept.get(folded) or _new_take_id(), "text": text})
    if len(out) < MIN_TAKES:
        raise HotTakesError(f"Write at least {MIN_TAKES} takes first. Fill in any blanks (___) in the starters.")
    texts = [name] + [take["text"] for take in out]
    if not all(text_allowed(text) for text in texts):
        raise HotTakesError("Links, email addresses and phone numbers can't go in hot takes. "
                            "Take them out and try again.")
    if any(_promotional(text) for text in texts):
        raise HotTakesError("That reads like an ad, so it can't go in hot takes. Change it and try again.")
    return name, theme, out


def _dump(takes: list) -> str:
    return json.dumps(takes, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- storage

def by_token(db: Session, token, *, lock: bool = False) -> Optional[models.HotTakeSet]:
    """A live set, or None (unknown, malformed, expired, or its owner's account is closed)."""
    if not valid_token(token):
        return None
    query = db.query(models.HotTakeSet).filter(models.HotTakeSet.token == token)
    if lock and db.get_bind().dialect.name != "sqlite":
        query = query.with_for_update()
    row = query.first()
    if row is None or (row.expires_at is not None and row.expires_at <= _now()):
        return None
    if row.owner_id is not None:
        active = db.query(models.User.is_active).filter(models.User.id == row.owner_id).scalar()
        if not active:
            return None
    return row


def ensure_house(db: Session) -> models.HotTakeSet:
    """The editors' set, made the first time it's needed and kept in step with HOUSE_TAKES."""
    row = db.query(models.HotTakeSet).filter(models.HotTakeSet.token == HOUSE_TOKEN).first()
    wanted = _dump(list(HOUSE_TAKES))
    if row is not None and row.takes == wanted and row.name == HOUSE_NAME:
        return row
    now = _now()
    if row is None:
        row = models.HotTakeSet(token=HOUSE_TOKEN, owner_id=None, visitor=None,
                                key_hash=key_hash(secrets.token_urlsafe(24)), name=HOUSE_NAME, theme="ember",
                                takes=wanted, take_count=len(HOUSE_TAKES), created_at=now, updated_at=now,
                                expires_at=None)
        db.add(row)
    else:
        row.takes, row.name, row.take_count, row.updated_at = wanted, HOUSE_NAME, len(HOUSE_TAKES), now
    try:
        db.commit()
    except Exception:
        # Two first visits at once: the other one made it.
        db.rollback()
        row = db.query(models.HotTakeSet).filter(models.HotTakeSet.token == HOUSE_TOKEN).first()
    db.refresh(row)
    return row


def _purge_expired(db: Session) -> None:
    expired = (db.query(models.HotTakeSet.id)
               .filter(models.HotTakeSet.expires_at.isnot(None), models.HotTakeSet.expires_at <= _now())
               .limit(200).all())
    if expired:
        ids = [row.id for row in expired]
        db.query(models.HotTakeVote).filter(models.HotTakeVote.set_id.in_(ids)).delete(synchronize_session=False)
        db.query(models.HotTakeSet).filter(models.HotTakeSet.id.in_(ids)).delete(synchronize_session=False)


def _new_token(db: Session) -> str:
    while True:
        token = secrets.token_urlsafe(12)
        if not db.query(models.HotTakeSet.id).filter(models.HotTakeSet.token == token).first():
            return token


def create(db: Session, user, visitor: Optional[str], payload: dict) -> tuple[models.HotTakeSet, str]:
    """A new set and its edit key (the key is shown once, to the browser that made it)."""
    name, theme, takes = clean_set(payload.get("name"), payload.get("theme"), payload.get("takes"))
    _purge_expired(db)
    if user is not None:
        count = db.query(models.HotTakeSet.id).filter(models.HotTakeSet.owner_id == user.id).count()
        if count >= MEMBER_MAX:
            raise HotTakesError(f"You have {MEMBER_MAX} sets of hot takes. Delete one to write another.", 409)
    else:
        live = (db.query(models.HotTakeSet.id)
                .filter(models.HotTakeSet.owner_id.is_(None), models.HotTakeSet.visitor == visitor).count()
                if visitor else 0)
        if live >= GUEST_MAX_LIVE:
            raise HotTakesError("This browser already has a few sets of hot takes. Create a free account to "
                                "write more and keep them for good.", 409)
    source = by_token(db, payload.get("source")) if payload.get("source") else None
    now = _now()
    key = secrets.token_urlsafe(24)
    row = models.HotTakeSet(
        token=_new_token(db), owner_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=key_hash(key), name=name, theme=theme,
        takes=_dump(takes), take_count=len(takes), source_id=source.id if source is not None else None,
        created_at=now, updated_at=now, expires_at=None if user is not None else now + timedelta(days=GUEST_DAYS))
    db.add(row)
    if source is not None:
        db.query(models.HotTakeSet).filter(models.HotTakeSet.id == source.id) \
            .update({models.HotTakeSet.remixes: models.HotTakeSet.remixes + 1}, synchronize_session=False)
    db.commit()
    db.refresh(row)
    return row, key


def can_edit(row: models.HotTakeSet, user, key) -> bool:
    if is_house(row):
        return False
    if user is not None and row.owner_id == user.id:
        return True
    return row.owner_id is None and key_matches(row, key)


def update(db: Session, row: models.HotTakeSet, user, payload: dict) -> models.HotTakeSet:
    if not can_edit(row, user, payload.get("key")):
        raise HotTakesError("Only the person who wrote these hot takes can change them.", 403)
    name, theme, takes = clean_set(payload.get("name"), payload.get("theme"), payload.get("takes"), takes_of(row))
    live_ids = [take["id"] for take in takes]
    # Votes on a take that was removed or reworded no longer mean anything.
    db.query(models.HotTakeVote).filter(models.HotTakeVote.set_id == row.id,
                                        models.HotTakeVote.take_id.notin_(live_ids)) \
        .delete(synchronize_session=False)
    row.name, row.theme, row.takes, row.take_count = name, theme, _dump(takes), len(takes)
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def delete(db: Session, row: models.HotTakeSet, user, key) -> None:
    if not can_edit(row, user, key):
        raise HotTakesError("Only the person who wrote these hot takes can delete them.", 403)
    db.query(models.HotTakeVote).filter(models.HotTakeVote.set_id == row.id).delete(synchronize_session=False)
    db.delete(row)
    db.commit()


def claim(db: Session, user, links) -> list[str]:
    """Move sets this browser made before signing up into the member's account. Returns their tokens."""
    claimed = []
    for link in (links if isinstance(links, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        row = by_token(db, link.get("token"), lock=True)
        if row is None or row.owner_id is not None or is_house(row) or not key_matches(row, link.get("key")):
            continue
        if db.query(models.HotTakeSet.id).filter(models.HotTakeSet.owner_id == user.id).count() >= MEMBER_MAX:
            break
        row.owner_id, row.visitor, row.expires_at = user.id, None, None
        # Their own browser couldn't vote on it, but this account may have, signed in somewhere else.
        # Now that the set is theirs, those answers would be the maker grading their own takes.
        db.query(models.HotTakeVote).filter(models.HotTakeVote.set_id == row.id,
                                            models.HotTakeVote.voter == voter_for(user, None)) \
            .delete(synchronize_session=False)
        db.flush()
        claimed.append(row.token)
    if claimed:
        db.commit()
    return claimed


def count_view(db: Session, row: models.HotTakeSet) -> None:
    db.query(models.HotTakeSet).filter(models.HotTakeSet.id == row.id) \
        .update({models.HotTakeSet.views: models.HotTakeSet.views + 1}, synchronize_session=False)
    db.commit()


# ---------------------------------------------------------------- votes

def voter_for(user, visitor: Optional[str]) -> Optional[str]:
    if user is not None:
        return f"u{user.id}"
    return f"v{visitor}" if visitor else None


def adopt_guest_votes(db: Session, row: models.HotTakeSet, user, visitor: Optional[str]) -> None:
    """Answers this browser gave before signing in become the member's, so they aren't counted twice.

    Someone votes as a guest, presses "Create a free account", comes back signed in and sees the takes
    unanswered; without this their second round would sit beside the first. Where the account already
    answered a take, the account's answer stands and the guest one goes.
    """
    if user is None or not visitor:
        return
    guest, member = voter_for(None, visitor), voter_for(user, None)
    rows = (db.query(models.HotTakeVote)
            .filter(models.HotTakeVote.set_id == row.id, models.HotTakeVote.voter.in_((guest, member))).all())
    if not any(vote.voter == guest for vote in rows):
        return
    answered = {vote.take_id for vote in rows if vote.voter == member}
    for vote in rows:
        if vote.voter != guest:
            continue
        if vote.take_id in answered:
            db.delete(vote)
        else:
            vote.voter, vote.user_id = member, user.id
    try:
        db.commit()
    except Exception:
        db.rollback()  # a vote landing at the same moment; the next request tries again


def tallies(db: Session, row: models.HotTakeSet) -> dict[str, dict]:
    """take id -> {"agree", "disagree", "unseen"} counts."""
    out: dict = {}
    rows = (db.query(models.HotTakeVote.take_id, models.HotTakeVote.vote, func.count(models.HotTakeVote.id))
            .filter(models.HotTakeVote.set_id == row.id)
            .group_by(models.HotTakeVote.take_id, models.HotTakeVote.vote).all())
    names = {1: "agree", -1: "disagree", 0: "unseen"}
    for take_id, vote, count in rows:
        if vote in names:
            out.setdefault(take_id, {"agree": 0, "disagree": 0, "unseen": 0})[names[vote]] = int(count)
    return out


def my_votes(db: Session, row: models.HotTakeSet, voter: Optional[str]) -> dict[str, str]:
    if not voter:
        return {}
    names = {1: "agree", -1: "disagree", 0: "unseen"}
    rows = (db.query(models.HotTakeVote.take_id, models.HotTakeVote.vote)
            .filter(models.HotTakeVote.set_id == row.id, models.HotTakeVote.voter == voter).all())
    return {take_id: names[vote] for take_id, vote in rows if vote in names}


def voter_count(db: Session, row: models.HotTakeSet) -> int:
    return int(db.query(func.count(func.distinct(models.HotTakeVote.voter)))
               .filter(models.HotTakeVote.set_id == row.id).scalar() or 0)


def heat(counts: Optional[dict]) -> Optional[dict]:
    """How hot one take runs: the share of people who said No way, once MIN_VOTES have answered."""
    counts = counts or {}
    agree, disagree = counts.get("agree", 0), counts.get("disagree", 0)
    total = agree + disagree
    if total < MIN_VOTES:
        return None
    share = disagree / total
    label = next(label for floor, label in HEAT_BANDS if share >= floor)
    return {"degrees": round(share * 100), "label": label, "level": 5 - [band[1] for band in HEAT_BANDS].index(label)}


def _split(counts: Optional[dict]) -> dict:
    counts = counts or {}
    agree, disagree, unseen = counts.get("agree", 0), counts.get("disagree", 0), counts.get("unseen", 0)
    total = agree + disagree
    return {"agree": agree, "disagree": disagree, "unseen": unseen, "answered": total,
            "agree_pct": round(agree * 100 / total) if total else 0,
            "disagree_pct": (100 - round(agree * 100 / total)) if total else 0,
            "heat": heat(counts)}


def summary(takes: list[dict], counts: dict) -> dict:
    """The set's temperature (the mean of its takes that have one) and its hottest take."""
    rated = [(take, heat(counts.get(take["id"]))) for take in takes]
    rated = [(take, found) for take, found in rated if found]
    if not rated:
        return {"degrees": None, "label": None, "hottest": None}
    degrees = round(sum(found["degrees"] for _, found in rated) / len(rated))
    label = next(label for floor, label in HEAT_BANDS if degrees / 100 >= floor)
    hottest = max(rated, key=lambda pair: pair[1]["degrees"])
    return {"degrees": degrees, "label": label, "hottest": {"id": hottest[0]["id"], "text": hottest[0]["text"],
                                                             **hottest[1]}}


def vote(db: Session, row: models.HotTakeSet, user, voter: Optional[str], take_id, value) -> dict:
    """Answer (or change an answer to) one take. Returns that take's split. Commits."""
    if voter is None:
        raise HotTakesError("Voting needs cookies switched on for this site.", 400)
    if value not in VOTES:
        raise HotTakesError("Pick Agree, No way or Haven't seen it.", 400)
    if not isinstance(take_id, str) or take_id not in {take["id"] for take in takes_of(row)}:
        raise HotTakesError("That take isn't in this set anymore. Reload to see the latest.", 409)
    if user is not None and row.owner_id == user.id:
        raise HotTakesError("These are your own takes. Share the link and let other people vote.", 409)
    existing = (db.query(models.HotTakeVote)
                .filter(models.HotTakeVote.set_id == row.id, models.HotTakeVote.take_id == take_id,
                        models.HotTakeVote.voter == voter).first())
    first_vote = False
    if existing is not None:
        existing.vote = VOTES[value]
    else:
        first_vote = not db.query(models.HotTakeVote.id).filter(
            models.HotTakeVote.set_id == row.id, models.HotTakeVote.voter == voter).first()
        db.add(models.HotTakeVote(set_id=row.id, take_id=take_id, vote=VOTES[value], voter=voter,
                                  user_id=user.id if user is not None else None, created_at=_now()))
    if first_vote and row.owner_id is not None:
        _notify(db, row)
    try:
        db.commit()
    except Exception:
        # The same browser answering twice at once: the other request's answer stands.
        db.rollback()
    return {"take": take_id, "first": first_vote, **_split(tallies(db, row).get(take_id))}


# Without an account a voter is only a browser cookie, so clearing it would give a fresh vote each time.
# Each network address can bring at most NEW_GUESTS_PER_ADDRESS new guest voters into one set a day:
# plenty for a family or a flat on one connection. Only a keyed hash of (set, address) is kept, in this
# process's memory, for a day. Tests turn this off like the rate limiter; its own test turns it back on.
NEW_GUESTS_PER_ADDRESS = 12
GUEST_ADDRESS_GUARD = os.getenv("TESTING", "").lower() != "true"
_GUEST_ADDRESS_TTL = 24 * 3600
_GUEST_ADDRESS_MAX = 50_000
_guest_addresses: "OrderedDict[str, tuple[float, int]]" = OrderedDict()
_guest_lock = threading.Lock()


def new_guest_allowed(set_id: int, address: str, now: Optional[float] = None) -> bool:
    """True (and counted) while this address has brought fewer than the daily number of new guest voters."""
    if not GUEST_ADDRESS_GUARD:
        return True
    from . import auth
    now = time.time() if now is None else now
    key = hmac.new(auth.SECRET_KEY.encode("utf-8"), f"hot-takes:{set_id}:{address}".encode("utf-8"),
                   hashlib.sha256).hexdigest()
    with _guest_lock:
        while _guest_addresses:
            _, (since, _) = next(iter(_guest_addresses.items()))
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


def _notify(db: Session, row: models.HotTakeSet) -> None:
    waiting = db.query(models.Notification.id).filter(
        models.Notification.user_id == row.owner_id, models.Notification.type == NOTE_TYPE,
        models.Notification.read_at.is_(None)).first()
    if waiting is not None:
        return  # one waiting note is enough; the page has the rest
    db.add(models.Notification(user_id=row.owner_id, type=NOTE_TYPE,
                               message=f"Someone voted on your hot takes, {row.name}."[:250], link=path_for(row)))


# ---------------------------------------------------------------- what pages and the API read

def credit(db: Session, row: models.HotTakeSet) -> Optional[tuple[str, str]]:
    """(name, profile link) when the maker already shows a public profile; otherwise None."""
    if row.owner_id is None:
        return None
    from .public_profiles import profile_path
    found = (db.query(models.User, models.PublicProfile)
             .outerjoin(models.PublicProfile, models.PublicProfile.user_id == models.User.id)
             .filter(models.User.id == row.owner_id, models.User.is_active == True).first())  # noqa: E712
    if found is None:
        return None
    user, profile = found
    if profile is not None and profile.enabled:
        return user.username, profile_path(user)
    return None


def fingerprint(row: models.HotTakeSet) -> str:
    return hashlib.sha256(json.dumps([row.id, row.name, row.theme, row.takes]).encode("utf-8")).hexdigest()[:16]


def public_state(db: Session, row: models.HotTakeSet, voter: Optional[str], *, owner: bool = False) -> dict:
    """What a viewer may read. Each take's split is only included once this viewer has answered it
    (or for the maker), so nobody can peek before voting."""
    named = credit(db, row)
    takes = takes_of(row)
    counts = tallies(db, row)
    mine = my_votes(db, row, voter)
    out_takes = []
    for take in takes:
        item = {"id": take["id"], "text": take["text"], "mine": mine.get(take["id"])}
        if owner or item["mine"]:
            item["split"] = _split(counts.get(take["id"]))
        out_takes.append(item)
    state = {
        "token": row.token, "path": path_for(row), "name": row.name, "theme": row.theme, "takes": out_takes,
        "count": len(takes), "by": named[0] if named else None, "by_url": named[1] if named else None,
        "member": row.owner_id is not None, "house": is_house(row), "views": row.views or 0,
        "remixes": row.remixes or 0, "voters": voter_count(db, row), "version": fingerprint(row),
        "answered": sum(1 for take in takes if take["id"] in mine),
    }
    if owner or state["answered"] >= len(takes):
        state["summary"] = summary(takes, counts)
    return state


def owner_reply(row: models.HotTakeSet, key: Optional[str] = None) -> dict:
    reply = {"token": row.token, "path": path_for(row), "url": f"https://omnitrackr.xyz{path_for(row)}",
             "count": row.take_count, "member": row.owner_id is not None, "version": fingerprint(row),
             "name": row.name, "theme": row.theme, "takes": takes_of(row),
             "expires_at": row.expires_at.isoformat() + "Z" if row.expires_at else None}
    if key:
        reply["key"] = key
    return reply


def mine(db: Session, user) -> list[dict]:
    rows = (db.query(models.HotTakeSet).filter(models.HotTakeSet.owner_id == user.id)
            .order_by(models.HotTakeSet.updated_at.desc(), models.HotTakeSet.id.desc()).limit(MINE_SHOWN).all())
    out = []
    for row in rows:
        takes = takes_of(row)
        counts = tallies(db, row)
        out.append({"token": row.token, "path": path_for(row), "name": row.name, "count": row.take_count,
                    "first": takes[0]["text"] if takes else "", "voters": voter_count(db, row),
                    "views": row.views or 0, "remixes": row.remixes or 0, "summary": summary(takes, counts),
                    "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None})
    return out


def picture_facts(db: Session, row: models.HotTakeSet) -> dict:
    """What the pictures draw: the name, the takes, the maker's public name and the temperatures so far."""
    takes = takes_of(row)
    counts = tallies(db, row)
    return {"name": row.name, "theme": row.theme, "by": (credit(db, row) or (None,))[0],
            "takes": [{"text": take["text"], "heat": heat(counts.get(take["id"]))} for take in takes],
            "summary": summary(takes, counts), "voters": voter_count(db, row)}
