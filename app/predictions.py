"""Call it (/predictions): make your calls for the coming year, play against friends, keep score (Dec 2026).

Nine questions about the 2027 media year that have a public, checkable answer: the
biggest film worldwide, Game of the Year at The Game Awards, the Emmys' drama and comedy
series, the Booker Prize, and so on. Someone answers them with one title each (plus a
free-text wild card) and gets a link to a league. Friends who open the link make their own
calls on the same league, with or without an account. Each question locks on its own date,
before the field is obvious. When an answer is announced, a site admin enters it and every
league is scored at once; members with a call on that question get a bell (and a push).

Calls are stored as plain data, like a top nine (app/top_nine.py), so a league never reads
anyone's library. A member can put their calls in their library as not started, which is
also how release-day alerts (app/release_alerts.py) find them. Leagues made without an
account have no owner: the browser that made one holds an edit key, and signing up claims
it. Leagues and ballots last until the season's results are in, then guests' ones go.
Shared pages are never indexed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from . import models, title_pages, top_nine
from .tier_list_shares import text_allowed

BASE_PATH = "/predictions"
SEASON = 2027
MAX_NAME = 60
MAX_PERSON = 30
MAX_WILDCARD = 140
MIN_CALLS = 3
MAX_BALLOTS = 40          # people in one league
GUEST_MAX_LIVE = 4        # live leagues per browser without an account
MEMBER_MAX = 12
CLAIM_MAX = 12
BALLOTS_PER_BROWSER = 4   # a phone passed round the table is fine; a script filling a league isn't
CONSENSUS_MIN = 5         # ballots on a question before the hub shows what people are calling
CONSENSUS_SECONDS = 600
NOTE_JOINED = "prediction_joined"
NOTE_SETTLED = "prediction_settled"

# Picks lock at the end of the day in California: 8 am UTC the next morning in winter, 7 am in summer.
LOCK_ZONE = ZoneInfo("America/Los_Angeles")

# id, question, format, how it is settled, last day to call it
QUESTIONS = (
    ("box_office", "The biggest film of 2027", "movie",
     "Highest worldwide gross among films released in 2027, from Box Office Mojo's yearly chart in mid-January 2028.",
     "2027-04-30"),
    ("animated", "The biggest animated film of 2027", "movie",
     "Highest worldwide gross among animated films released in 2027, from the same chart.",
     "2027-04-30"),
    ("goty", "Game of the Year at The Game Awards", "game",
     "The top prize at The Game Awards in December 2027.",
     "2027-04-30"),
    ("best_seller", "The best-selling game of 2027 in the US", "game",
     "Number one on Circana's 2027 US chart (dollar sales), published in January 2028.",
     "2027-04-30"),
    ("drama", "Best drama series at the Emmys", "tv",
     "Outstanding Drama Series at the Primetime Emmys in September 2027.",
     "2027-06-30"),
    ("comedy", "Best comedy series at the Emmys", "tv",
     "Outstanding Comedy Series at the same ceremony.",
     "2027-06-30"),
    ("anime", "Anime of the Year", "anime",
     "The top prize at the Crunchyroll Anime Awards in 2027.",
     "2027-01-31"),
    ("album", "The most-streamed album on Spotify in 2027", "album",
     "Spotify's most-streamed album worldwide for the year, announced with Wrapped in early December.",
     "2027-04-30"),
    ("booker", "The Booker Prize winner", "book",
     "The 2027 Booker Prize for Fiction, awarded in November.",
     "2027-06-30"),
)
QUESTION_IDS = tuple(question[0] for question in QUESTIONS)
QUESTION_BY_ID = {question[0]: question for question in QUESTIONS}
# Guest leagues stay until the last answer (Box Office Mojo, Circana) has been in for a couple of weeks.
SEASON_ENDS = datetime(SEASON + 1, 2, 15)
PROMO_FROM = date(SEASON - 1, 12, 1)


class PredictionError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------- dates

def lock_at(question_id: str) -> datetime:
    day = date.fromisoformat(QUESTION_BY_ID[question_id][4]) + timedelta(days=1)
    midnight = datetime(day.year, day.month, day.day, tzinfo=LOCK_ZONE)
    return midnight.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def is_open(question_id: str, now: Optional[datetime] = None) -> bool:
    return (now or _now()) < lock_at(question_id)


def open_questions(now: Optional[datetime] = None) -> list[str]:
    return [question for question in QUESTION_IDS if is_open(question, now)]


def season_open(now: Optional[datetime] = None) -> bool:
    return bool(open_questions(now))


def promo_season(today: Optional[date] = None) -> bool:
    """When the homepage and Year in Review point at it: December until the spring locks."""
    today = today or _now().date()
    last = max(date.fromisoformat(question[4]) for question in QUESTIONS if question[4] < f"{SEASON}-05-01")
    return PROMO_FROM <= today <= last


def day_words(question_id: str) -> str:
    day = date.fromisoformat(QUESTION_BY_ID[question_id][4])
    return f"{day.strftime('%B')} {day.day}"


def tools_tile_html(today: Optional[date] = None) -> str:
    """A small tile in the homepage's free tools, in season."""
    if not promo_season(today):
        return ""
    return ('<li><a class="lp-try" href="/predictions" data-home-tool="predictions"><span class="lp-try__kicker">'
            f'Play with friends</span><strong>Call it: {SEASON}</strong><span>Guess the year\'s biggest film, Game of '
            'the Year and seven more. The league keeps score as the answers come in</span></a></li>')


# ---------------------------------------------------------------- small helpers

def default_name(person: str = "") -> str:
    return f"{person}'s {SEASON} calls"[:MAX_NAME] if person else f"Our {SEASON} calls"


def path_for(league: models.PredictionLeague) -> str:
    return f"{BASE_PATH}/{league.token}"


def _hash(kind: str, key: str) -> str:
    return hashlib.sha256(f"predictions-{kind}:{key}".encode("utf-8")).hexdigest()


def _key_ok(stored: str, kind: str, key) -> bool:
    return isinstance(key, str) and 20 <= len(key) <= 80 and hmac.compare_digest(stored, _hash(kind, key))


def _clean(value, limit: int) -> str:
    return " ".join(top_nine.tidy(value).split())[:limit]


def _allowed(texts) -> None:
    texts = [text for text in texts if text]
    if not all(text_allowed(text) for text in texts):
        raise PredictionError("Links, email addresses and phone numbers can't go in a league. Take them out and "
                              "try again.")
    if any(top_nine._promotional(text) for text in texts):
        raise PredictionError("That reads like an ad, so it can't go in a league. Change it and try again.")


def identity(title: str) -> str:
    """Two titles are the same call when their slugs match, so case, accents and punctuation don't count.

    A title with no Latin letters or digits (鬼滅の刃, Секрет) slugs to "title", which made every such call the
    same call: they grouped together on the board and all of them scored if an answer had no Latin name. Those
    compare by their own letters instead."""
    text = title or ""
    slug = title_pages.slugify(text)
    if slug != "title" or "title" in text.casefold():
        return slug
    letters = "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())
    return f"u-{letters}" if letters else ""


def valid_token(token) -> bool:
    return top_nine.valid_token(token)


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- results

def results(db: Session, season: int = SEASON) -> dict:
    """question id -> {"answers": [titles], "shown": first title, "note", "settled_at"} for settled questions."""
    out = {}
    for row in db.query(models.PredictionResult).filter(models.PredictionResult.season == season).all():
        try:
            answers = [str(title) for title in json.loads(row.answers or "[]") if str(title).strip()]
        except ValueError:
            answers = []
        if row.question in QUESTION_BY_ID and answers:
            out[row.question] = {"answers": answers, "shown": answers[0], "note": row.note,
                                 "settled_at": row.settled_at}
    return out


def is_hit(question_id: str, pick: Optional[dict], settled: dict) -> Optional[bool]:
    """True/False once the question is settled and the ballot has a call on it, else None."""
    result = settled.get(question_id)
    if result is None or not pick:
        return None
    wanted = {identity(title) for title in result["answers"]}
    return identity(pick.get("title")) in wanted


def settle(db: Session, question_id: str, titles, note: Optional[str] = None) -> dict:
    """A site admin enters (or corrects, or with no titles clears) a question's answer.

    The first time a question is settled, every member with a call on it gets one bell."""
    if question_id not in QUESTION_BY_ID:
        raise PredictionError("No such question.", 404)
    cleaned = []
    for title in (titles if isinstance(titles, list) else [])[:6]:
        text = _clean(title, top_nine.MAX_TITLE)
        if text and identity(text) not in {identity(seen) for seen in cleaned}:
            cleaned.append(text)
    row = (db.query(models.PredictionResult)
           .filter(models.PredictionResult.season == SEASON, models.PredictionResult.question == question_id).first())
    if not cleaned:
        if row is not None:
            db.delete(row)
            db.commit()
        _clear_consensus()
        return {"question": question_id, "answers": []}
    first_time = row is None
    if row is None:
        row = models.PredictionResult(season=SEASON, question=question_id)
        db.add(row)
    row.answers = _dump(cleaned)
    row.note = _clean(note, 200) or None
    row.settled_at = _now()
    db.flush()
    told = 0
    if first_time:
        told = _tell_settled(db, question_id, cleaned)
    db.commit()
    return {"question": question_id, "answers": cleaned, "told": told}


def _tell_settled(db: Session, question_id: str, answers: list) -> int:
    """One bell per member with a call on the question, pointing at their most recent league."""
    label = QUESTION_BY_ID[question_id][1]
    wanted = {identity(title) for title in answers}
    latest: dict = {}
    rows = (db.query(models.PredictionBallot, models.PredictionLeague.token)
            .join(models.PredictionLeague, models.PredictionLeague.id == models.PredictionBallot.league_id)
            .filter(models.PredictionBallot.season == SEASON, models.PredictionBallot.user_id.isnot(None))
            .order_by(models.PredictionBallot.updated_at.asc()).all())
    for ballot, token in rows:
        pick = picks_of(ballot).get(question_id)
        if not pick:
            continue
        mark = latest.setdefault(ballot.user_id, {"hit": False, "token": token})
        mark["token"] = token
        mark["hit"] = mark["hit"] or identity(pick["title"]) in wanted
    for user_id, mark in latest.items():
        verdict = "You called it." if mark["hit"] else "See how your league did."
        db.add(models.Notification(user_id=user_id, type=NOTE_SETTLED,
                                   message=f"{label}: {answers[0]}. {verdict}"[:250],
                                   link=f"{BASE_PATH}/{mark['token']}"))
    return len(latest)


# ---------------------------------------------------------------- leagues

def by_token(db: Session, token, *, lock: bool = False) -> Optional[models.PredictionLeague]:
    """A live league, or None (unknown, malformed, expired, or its owner's account is closed)."""
    if not valid_token(token):
        return None
    query = db.query(models.PredictionLeague).filter(models.PredictionLeague.token == token)
    if lock and db.get_bind().dialect.name != "sqlite":
        query = query.with_for_update()
    league = query.first()
    if league is None or (league.expires_at is not None and league.expires_at <= _now()):
        return None
    if league.owner_id is not None:
        active = db.query(models.User.is_active).filter(models.User.id == league.owner_id).scalar()
        if not active:
            return None
    return league


def _purge_expired(db: Session) -> None:
    expired = [row.id for row in (db.query(models.PredictionLeague.id)
                                  .filter(models.PredictionLeague.expires_at.isnot(None),
                                          models.PredictionLeague.expires_at <= _now())
                                  .limit(100).all())]
    if expired:
        db.query(models.PredictionBallot).filter(models.PredictionBallot.league_id.in_(expired)) \
            .delete(synchronize_session=False)
        db.query(models.PredictionLeague).filter(models.PredictionLeague.id.in_(expired)) \
            .delete(synchronize_session=False)


def _new_token(db: Session) -> str:
    while True:
        token = secrets.token_urlsafe(12)
        if not db.query(models.PredictionLeague.id).filter(models.PredictionLeague.token == token).first():
            return token


def is_owner(league: models.PredictionLeague, user, key) -> bool:
    if user is not None and league.owner_id == user.id:
        return True
    return league.owner_id is None and _key_ok(league.key_hash, "league", key)


def start(db: Session, user, visitor: Optional[str], payload: dict) -> dict:
    """A new league with the maker's own calls in it. Returns the league, its edit key and the ballot reply."""
    if not season_open():
        raise PredictionError(f"Every {SEASON} call has locked. The league pages stay up to keep score.", 409)
    person = _clean(payload.get("name"), MAX_PERSON) or (user.username[:MAX_PERSON] if user is not None else "")
    league_name = _clean(payload.get("league"), MAX_NAME) or default_name(person)
    _allowed([league_name])
    _purge_expired(db)
    if user is not None:
        if db.query(models.PredictionLeague.id).filter(models.PredictionLeague.owner_id == user.id).count() >= MEMBER_MAX:
            raise PredictionError(f"You have {MEMBER_MAX} leagues. Delete one to start another.", 409)
    else:
        live = (db.query(models.PredictionLeague.id)
                .filter(models.PredictionLeague.owner_id.is_(None), models.PredictionLeague.visitor == visitor).count()
                if visitor else 0)
        if live >= GUEST_MAX_LIVE:
            raise PredictionError("This browser already has a few leagues going. Create a free account to start "
                                  "more.", 409)
    now = _now()
    key = secrets.token_urlsafe(24)
    league = models.PredictionLeague(
        token=_new_token(db), owner_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=_hash("league", key), season=SEASON,
        name=league_name, created_at=now, updated_at=now,
        expires_at=None if user is not None else SEASON_ENDS)
    db.add(league)
    db.flush()
    try:
        ballot, ballot_key = save_ballot(db, league, user, visitor, payload, notify=False, commit=False)
    except PredictionError:
        db.rollback()
        raise
    db.commit()
    db.refresh(league)
    return {"league": league, "key": key, "ballot": ballot, "ballot_key": ballot_key}


def rename(db: Session, league: models.PredictionLeague, user, payload: dict) -> models.PredictionLeague:
    if not is_owner(league, user, payload.get("key")):
        raise PredictionError("Only the person who started this league can rename it.", 403)
    name = _clean(payload.get("name"), MAX_NAME) or league.name
    _allowed([name])
    league.name = name
    league.updated_at = _now()
    db.commit()
    db.refresh(league)
    return league


def delete(db: Session, league: models.PredictionLeague, user, key) -> None:
    if not is_owner(league, user, key):
        raise PredictionError("Only the person who started this league can delete it.", 403)
    db.delete(league)
    db.commit()


def count_view(db: Session, league: models.PredictionLeague) -> None:
    db.query(models.PredictionLeague).filter(models.PredictionLeague.id == league.id) \
        .update({models.PredictionLeague.views: models.PredictionLeague.views + 1}, synchronize_session=False)
    db.commit()


# ---------------------------------------------------------------- ballots

def picks_of(ballot: models.PredictionBallot) -> dict:
    try:
        data = json.loads(ballot.picks or "{}")
    except ValueError:
        data = {}
    out = {}
    for question, tile in (data if isinstance(data, dict) else {}).items():
        if question in QUESTION_BY_ID and isinstance(tile, dict) and tile.get("title") \
                and tile.get("kind") in title_pages.KINDS:
            out[question] = tile
    return out


def _typed_tile(raw, kind: str) -> Optional[dict]:
    """A title the picker didn't know (most of 2027 isn't out yet): just the words, in the question's format."""
    if not isinstance(raw, dict):
        return None
    title = _clean(raw.get("title"), top_nine.MAX_TITLE)
    if not title or not identity(title):
        return None
    return {"title": title, "kind": kind, "year": None, "slug": None, "creator": None, "image": None}


def clean_picks(raw, existing: Optional[dict] = None, now: Optional[datetime] = None) -> dict:
    """Calls from what a browser sent. A locked question keeps whatever the ballot had for it."""
    existing = existing or {}
    picks = {}
    source = raw if isinstance(raw, dict) else {}
    for question in QUESTION_IDS:
        kind = QUESTION_BY_ID[question][2]
        if not is_open(question, now):
            if question in existing:
                picks[question] = existing[question]
            continue
        sent = source.get(question)
        tile = top_nine.clean_tile(sent)
        if tile is None or tile["kind"] != kind:
            # Typed titles come in with the question's format; a film answered with an album is a slip.
            tile = _typed_tile(sent, kind) if isinstance(sent, dict) and sent.get("kind") in (None, kind) else None
        if tile is not None:
            picks[question] = tile
    still_open = len(open_questions(now))
    fresh = sum(1 for question in picks if is_open(question, now))
    # Changing calls counts the locked ones it keeps: someone with three calls, one of them locked, could
    # otherwise never change the other two (or their name) again.
    counted = len(picks) if existing else fresh
    if counted < min(MIN_CALLS, still_open):
        raise PredictionError(f"Make at least {min(MIN_CALLS, still_open)} calls. You can skip the rest.")
    _allowed([part for tile in picks.values() for part in (tile["title"], tile.get("creator") or "")])
    return picks


def _name_taken(league: models.PredictionLeague, name: str, skip_id: Optional[int] = None) -> bool:
    folded = name.casefold()
    return any(ballot.name.casefold() == folded and ballot.id != skip_id for ballot in league.ballots)


def ballot_for(league: models.PredictionLeague, user, key=None, ballot_id=None) -> Optional[models.PredictionBallot]:
    """The viewer's own ballot in this league: by account, else by the edit key their browser holds."""
    for ballot in league.ballots:
        if user is not None and ballot.user_id == user.id:
            return ballot
    if key is None:
        return None
    for ballot in league.ballots:
        if (ballot_id is None or ballot.id == ballot_id) and ballot.user_id is None \
                and _key_ok(ballot.key_hash, "ballot", key):
            return ballot
    return None


def save_ballot(db: Session, league: models.PredictionLeague, user, visitor: Optional[str], payload: dict, *,
                notify: bool = True, commit: bool = True) -> tuple[models.PredictionBallot, Optional[str]]:
    """A new ballot, or the viewer's own one changed. Returns it and, for a new one made without an account,
    its edit key (shown once)."""
    if not season_open():
        raise PredictionError(f"Every {SEASON} call has locked, so the league isn't taking new calls.", 409)
    own = ballot_for(league, user, payload.get("key"), payload.get("ballot_id"))
    name = _clean(payload.get("name"), MAX_PERSON)
    if user is not None and not name:
        name = user.username[:MAX_PERSON]
    if not name:
        raise PredictionError("Add your name so the league knows whose calls these are.")
    wildcard = _clean(payload.get("wildcard"), MAX_WILDCARD) or None
    _allowed([name, wildcard])
    if _name_taken(league, name, own.id if own else None):
        raise PredictionError(f"{name} is already in this league. If that's you, open the link on the phone or "
                              "computer you used, or add a last initial.", 409)
    picks = clean_picks(payload.get("picks"), picks_of(own) if own else None)
    now = _now()
    if own is not None:
        own.name, own.picks, own.pick_count, own.wildcard, own.updated_at = (
            name, _dump(picks), len(picks), wildcard, now)
        league.updated_at = now
        if commit:
            db.commit()
            db.refresh(own)
        return own, None
    if len(league.ballots) >= MAX_BALLOTS:
        raise PredictionError(f"This league is full ({MAX_BALLOTS} people). Start one of your own.", 409)
    if user is None and visitor:
        from_here = sum(1 for ballot in league.ballots if ballot.user_id is None and ballot.visitor == visitor)
        if from_here >= BALLOTS_PER_BROWSER:
            raise PredictionError("A few people have already made calls from this browser. Open the link on "
                                  "another phone to add more.", 429)
    key = secrets.token_urlsafe(24)
    ballot = models.PredictionBallot(
        league_id=league.id, user_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=_hash("ballot", key), season=league.season,
        name=name, picks=_dump(picks), pick_count=len(picks), wildcard=wildcard, created_at=now, updated_at=now)
    db.add(ballot)
    league.ballots.append(ballot)
    league.updated_at = now
    db.flush()
    if notify and league.owner_id is not None and (user is None or league.owner_id != user.id):
        _notify(db, league.owner_id, f"{name} made their calls in {league.name}.", path_for(league))
    if commit:
        db.commit()
        db.refresh(ballot)
    _clear_consensus()
    return ballot, None if user is not None else key


def remove_ballot(db: Session, league: models.PredictionLeague, ballot_id: int, user, key=None,
                  league_key=None) -> None:
    """The person takes their calls back, or the league's maker takes them off."""
    ballot = next((row for row in league.ballots if row.id == ballot_id), None)
    if ballot is None:
        raise PredictionError("Those calls aren't in this league.", 404)
    mine = (user is not None and ballot.user_id == user.id) or (
        ballot.user_id is None and _key_ok(ballot.key_hash, "ballot", key))
    if not (mine or is_owner(league, user, league_key)):
        raise PredictionError("Only the person who made the calls, or whoever started the league, can take them "
                              "off.", 403)
    db.delete(ballot)
    db.commit()
    _clear_consensus()


def _notify(db: Session, user_id: int, message: str, link: str) -> None:
    unread = db.query(models.Notification.id).filter(
        models.Notification.user_id == user_id, models.Notification.type == NOTE_JOINED,
        models.Notification.read_at.is_(None)).first()
    if unread is not None:
        return  # one waiting note is enough; the league page has the rest
    db.add(models.Notification(user_id=user_id, type=NOTE_JOINED, message=message[:250], link=link))


def claim(db: Session, user, leagues, ballots) -> dict:
    """Leagues and ballots this browser made before signing up move into the account."""
    moved_leagues, moved_ballots = [], []
    for link in (leagues if isinstance(leagues, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        league = by_token(db, link.get("token"), lock=True)
        if league is None or league.owner_id is not None or not _key_ok(league.key_hash, "league", link.get("key")):
            continue
        if db.query(models.PredictionLeague.id).filter(models.PredictionLeague.owner_id == user.id).count() >= MEMBER_MAX:
            break
        league.owner_id, league.visitor, league.expires_at = user.id, None, None
        db.flush()
        moved_leagues.append(league.token)
    for link in (ballots if isinstance(ballots, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        league = by_token(db, link.get("token"))
        if league is None:
            continue
        if any(row.user_id == user.id for row in league.ballots):
            continue  # already playing with this account; the older guest ballot stays as it was
        ballot = next((row for row in league.ballots if row.id == link.get("id") and row.user_id is None
                       and _key_ok(row.key_hash, "ballot", link.get("key"))), None)
        if ballot is None:
            continue
        ballot.user_id, ballot.visitor = user.id, None
        db.flush()
        moved_ballots.append({"token": league.token, "id": ballot.id})
    if moved_leagues or moved_ballots:
        db.commit()
    return {"leagues": moved_leagues, "ballots": moved_ballots}


def keep(db: Session, user, ballot: models.PredictionBallot) -> dict:
    """Put the titles from the member's calls in their library, not started. Titles they have stay as they are.

    That is also what lets release-day alerts tell them when a call comes out."""
    from . import browse, pick
    from .progress import lock_progress_owner
    lock_progress_owner(db, user.id)
    added, existing, seen = [], [], set()
    for tile in picks_of(ballot).values():
        mark = (tile["kind"], identity(tile["title"]))
        if mark in seen:
            continue
        seen.add(mark)
        entry = {"kind": tile["kind"], "title": tile["title"], "year": tile.get("year"),
                 "creator": tile.get("creator"), "extra": {}}
        if tile["kind"] in browse.TITLE_KIND_TO_KIND:
            state, record = browse.add_to_library(db, user, browse.TITLE_KIND_TO_KIND[tile["kind"]], entry,
                                                  tile.get("image"))
        else:
            state, record = pick.add_to_library(db, user, entry, tile.get("image"))
        (added if state == "created" else existing).append({"title": record.title, "kind": tile["kind"]})
    db.commit()
    return {"added": added, "existing": existing}


def latest_calls(db: Session, user) -> Optional[dict]:
    """The member's most recent calls in any league, to start a new league's form from."""
    ballot = (db.query(models.PredictionBallot)
              .filter(models.PredictionBallot.user_id == user.id, models.PredictionBallot.season == SEASON)
              .order_by(models.PredictionBallot.updated_at.desc()).first())
    if ballot is None:
        return None
    return {"picks": picks_of(ballot), "wildcard": ballot.wildcard, "name": ballot.name}


# ---------------------------------------------------------------- scoring

def standings(ballots: list, settled: dict) -> list[dict]:
    """Everyone in the league, best score first. Pure."""
    rows = []
    for ballot in ballots:
        picks = picks_of(ballot)
        hits = [question for question in QUESTION_IDS if is_hit(question, picks.get(question), settled)]
        decided = [question for question in QUESTION_IDS if question in settled and question in picks]
        rows.append({"id": ballot.id, "name": ballot.name, "calls": len(picks), "points": len(hits),
                     "decided": len(decided), "hits": hits, "picks": picks, "wildcard": ballot.wildcard,
                     "member": ballot.user_id is not None, "_order": (ballot.created_at or datetime.min, ballot.id)})
    rows.sort(key=lambda row: (-row["points"], -row["calls"], row["_order"]))
    place = 0
    last = None
    for index, row in enumerate(rows, start=1):
        if row["points"] != last:
            place, last = index, row["points"]
        row["place"] = place
        del row["_order"]
    return rows


def question_rows(standing: list, settled: dict, now: Optional[datetime] = None) -> list[dict]:
    """Question by question: the calls grouped where they match, the answer once it's in. Pure."""
    out = []
    for question in QUESTION_IDS:
        _, label, kind, how, _day = QUESTION_BY_ID[question]
        groups: dict = {}
        order = []
        for person in standing:
            tile = person["picks"].get(question)
            if not tile:
                continue
            mark = identity(tile["title"])
            if mark not in groups:
                groups[mark] = {"tile": tile, "names": [], "ids": []}
                order.append(mark)
            groups[mark]["names"].append(person["name"])
            groups[mark]["ids"].append(person["id"])
        result = settled.get(question)
        rows = sorted((groups[mark] for mark in order), key=lambda group: -len(group["names"]))
        for group in rows:
            group["hit"] = is_hit(question, group["tile"], settled)
        out.append({"id": question, "label": label, "kind": kind, "how": how, "locks": day_words(question),
                    "open": is_open(question, now), "answer": result["shown"] if result else None,
                    "note": result["note"] if result else None, "groups": rows})
    return out


def ordered_ballots(db: Session, league: models.PredictionLeague) -> list:
    return (db.query(models.PredictionBallot).filter(models.PredictionBallot.league_id == league.id)
            .order_by(models.PredictionBallot.created_at.asc(), models.PredictionBallot.id.asc()).all())


def fingerprint(league: models.PredictionLeague, ballots: list, settled: dict) -> str:
    parts = [league.id, league.name, [(ballot.id, ballot.name, ballot.picks, ballot.wildcard) for ballot in ballots],
             sorted((question, result["answers"]) for question, result in settled.items())]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def credit(db: Session, league: models.PredictionLeague) -> Optional[tuple[str, str]]:
    if league.owner_id is None:
        return None
    from .public_profiles import profile_path
    row = (db.query(models.User, models.PublicProfile)
           .outerjoin(models.PublicProfile, models.PublicProfile.user_id == models.User.id)
           .filter(models.User.id == league.owner_id, models.User.is_active == True).first())  # noqa: E712
    if row is None:
        return None
    user, profile = row
    if profile is not None and profile.enabled:
        return user.username, profile_path(user)
    return None


def public_state(db: Session, league: models.PredictionLeague, ballots: Optional[list] = None,
                 settled: Optional[dict] = None) -> dict:
    """What anyone with the link may read: everyone's calls by the names they typed, and the score."""
    ballots = ordered_ballots(db, league) if ballots is None else ballots
    settled = results(db, league.season) if settled is None else settled
    named = credit(db, league)
    standing = standings(ballots, settled)
    return {
        "token": league.token, "path": path_for(league), "season": league.season, "name": league.name,
        "member": league.owner_id is not None, "by": named[0] if named else None, "by_url": named[1] if named else None,
        "standings": standing, "questions": question_rows(standing, settled), "settled": len(settled),
        "open": season_open(), "views": league.views or 0, "full": len(ballots) >= MAX_BALLOTS,
        "version": fingerprint(league, ballots, settled),
    }


def own_ballot_state(ballot: Optional[models.PredictionBallot]) -> Optional[dict]:
    if ballot is None:
        return None
    return {"id": ballot.id, "name": ballot.name, "picks": picks_of(ballot), "wildcard": ballot.wildcard,
            "member": ballot.user_id is not None}


def owner_reply(league: models.PredictionLeague, key: Optional[str] = None) -> dict:
    reply = {"token": league.token, "path": path_for(league), "url": f"https://omnitrackr.xyz{path_for(league)}",
             "member": league.owner_id is not None, "season": league.season, "name": league.name,
             "expires_at": league.expires_at.isoformat() + "Z" if league.expires_at else None}
    if key:
        reply["key"] = key
    return reply


def mine(db: Session, user) -> list[dict]:
    """Leagues the member started or plays in, newest first, with their place."""
    started = db.query(models.PredictionLeague).filter(models.PredictionLeague.owner_id == user.id).all()
    played = [row.league_id for row in db.query(models.PredictionBallot.league_id)
              .filter(models.PredictionBallot.user_id == user.id).all()]
    joined = (db.query(models.PredictionLeague).filter(models.PredictionLeague.id.in_(played)).all() if played else [])
    leagues = {league.id: league for league in started + joined}
    settled = results(db)
    out = []
    for league in sorted(leagues.values(), key=lambda row: (row.updated_at or row.created_at), reverse=True):
        if by_token(db, league.token) is None:
            continue
        standing = standings(ordered_ballots(db, league), settled)
        me = next((row for row in standing if row["member"] and row["id"] in
                   {ballot.id for ballot in league.ballots if ballot.user_id == user.id}), None)
        out.append({"token": league.token, "path": path_for(league), "name": league.name,
                    "people": len(standing), "started": league.owner_id == user.id,
                    "place": me["place"] if me else None, "points": me["points"] if me else None})
    return out[:MEMBER_MAX * 2]


# ---------------------------------------------------------------- what everyone is calling

_consensus_lock = threading.Lock()
_consensus: dict = {"at": 0.0, "data": None}


def _clear_consensus() -> None:
    with _consensus_lock:
        _consensus.update(at=0.0, data=None)


def _catalog_marks(db: Session) -> set:
    """(kind, identity) of every title with a page on the site, so the hub can tell a real title from typed words."""
    try:
        from . import title_search
        return {(entry.get("kind"), identity(entry.get("title") or "")) for entry in title_search.index(db)}
    except Exception:
        db.rollback()
        return set()


def consensus(db: Session) -> dict:
    """question id -> {"total", "top": [(tile, count)]} across every league this season, counted once per
    member (their latest ballot) and once per guest browser. Only questions with CONSENSUS_MIN calls.

    The hub is public and guests need no account, so typed words only make the top three once a member has
    called them too (or they are a title the site knows). Otherwise one person with a few fresh browsers could
    put anything they liked at the top of the page."""
    with _consensus_lock:
        if _consensus["data"] is not None and time.monotonic() - _consensus["at"] < CONSENSUS_SECONDS:
            return _consensus["data"]
    rows = (db.query(models.PredictionBallot)
            .filter(models.PredictionBallot.season == SEASON)
            .order_by(models.PredictionBallot.updated_at.desc()).limit(5000).all())
    seen = set()
    tallies: dict = {question: {} for question in QUESTION_IDS}
    for ballot in rows:
        who = ("member", ballot.user_id) if ballot.user_id is not None else (
            ("guest", ballot.visitor) if ballot.visitor else None)
        if who is not None:
            if who in seen:
                continue
            seen.add(who)
        for question, tile in picks_of(ballot).items():
            mark = identity(tile["title"])
            entry = tallies[question].setdefault(mark, {"tile": tile, "count": 0, "member": False})
            entry["count"] += 1
            entry["member"] = entry["member"] or ballot.user_id is not None
            if not entry["tile"].get("image") and tile.get("image"):
                entry["tile"] = tile
    known = None
    data = {}
    for question, marks in tallies.items():
        total = sum(entry["count"] for entry in marks.values())
        if total < CONSENSUS_MIN:
            continue
        if known is None:
            known = _catalog_marks(db)
        kind = QUESTION_BY_ID[question][2]
        shown = [(mark, entry) for mark, entry in marks.items() if entry["member"] or (kind, mark) in known]
        top = sorted(shown, key=lambda pair: (-pair[1]["count"], pair[1]["tile"]["title"].casefold()))[:3]
        if top:
            data[question] = {"total": total, "top": [(entry["tile"], entry["count"]) for _mark, entry in top]}
    with _consensus_lock:
        _consensus.update(at=time.monotonic(), data=data)
    return data
