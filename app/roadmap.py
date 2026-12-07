"""The /roadmap vote (Dec 2026): members back the ideas they want built next, and once a month is over the
idea with the most backing is the next thing built.

* Every signed-in member can back up to ``BACK_LIMIT`` open ideas at a time and take a backing back.
* A backing counts 1 point, or ``SUPPORTER_WEIGHT`` while the member's Ko-fi supporter perks are on. The weight
  is read when points are counted, so it follows the member's supporter status and is never stored.
* A month's vote is settled once, the first time anything asks after the month is over (``settle``). Only
  backings made before the month ended count. The winner moves to "building" and its backers get a
  notification. A month nobody voted in is written down with no winner so it isn't settled again.
* Members can suggest an idea. It waits as "pending" until the site owner puts it on the ballot or turns it
  down, and only then can anyone see it. One pending suggestion per member, ``SUGGEST_LIMIT`` per 30 days.
* The owner marks a building idea shipped (with a same-site link), and its backers get a notification.

Ideas written by the site live in ``SEED_IDEAS`` and are added once by key. Nothing here touches anyone's
library.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, supporters

PATH = "/roadmap"
LAUNCH_MONTH = "2026-12"
BACK_LIMIT = 3
SUPPORTER_WEIGHT = 3
SUGGEST_LIMIT = 3
TITLE_MIN, TITLE_MAX = 4, 80
BLURB_MAX = 500
LINK_MAX = 200
STATUSES = ("pending", "open", "building", "shipped", "declined")

# Written by the site, in the order they first appear. Each was checked against the code on Dec 7 2026:
# none of these exists yet.
SEED_IDEAS = (
    ("didnt-finish", "A \"didn't finish\" status",
     "Right now a title is either done or still waiting, so the book you gave up on in chapter four sits in your "
     "backlog forever. A didn't-finish mark would take it off the pile, keep it out of your completion numbers, "
     "and let you say how far you got."),
    ("rewatch-log", "Rewatches and rereads, counted",
     "Log the second, third and tenth time through, each with its own date and rating, so your favorite comfort "
     "show can say you've seen it six times. Your year in review would count the repeats too."),
    ("where-watched", "Where you watched it",
     "Tag a diary entry with the place: a cinema, a streaming service, a plane, a library copy. Then your stats "
     "can tell you how many films you saw on a big screen this year and which service you actually use."),
    ("board-games", "Board games as a tenth format",
     "Track the board games you own, the ones you want, and every game night you play them, with player counts "
     "and who won. It would sit beside video games without mixing into them."),
    ("comics", "Comics and graphic novels",
     "Manga is in, western comics aren't. Single issues are hard to track as books, so this would follow a run "
     "issue by issue and collect it into volumes the way the manga tracker follows chapters."),
    ("save-button", "A save button for your browser",
     "Drag a button to your bookmarks bar, press it on an IMDb, Steam, Goodreads or MyAnimeList page, and the "
     "title lands in your library without copying anything. Phones already have this through the share sheet."),
    ("spent", "What it cost you",
     "An optional price on each title, for the tickets, games and books you paid for, and a yearly total in "
     "your stats. Private like everything else, and easy to leave blank."),
)

_SPACE = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class RoadmapError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def month_key(moment: datetime) -> str:
    return f"{moment.year:04d}-{moment.month:02d}"


def month_start(key: str) -> datetime:
    year, month = (int(part) for part in key.split("-"))
    return datetime(year, month, 1)


def next_month(key: str) -> str:
    start = month_start(key)
    return month_key((start + timedelta(days=32)).replace(day=1))


def month_name(key: str) -> str:
    return f"{month_start(key):%B}"


def closes_on(now: Optional[datetime] = None) -> str:
    """The last day of the month that's being voted on, as words: "December 31"."""
    now = now or _now()
    last = month_start(next_month(month_key(now))) - timedelta(days=1)
    return f"{last:%B} {last.day}"


def days_left(now: Optional[datetime] = None) -> int:
    now = now or _now()
    end = month_start(next_month(month_key(now)))
    return max(0, (end.date() - now.date()).days)


# ---------------------------------------------------------------- ideas

_seeded = False


def ensure_seeds(db: Session) -> None:
    """Add any site-written idea that isn't in the table yet. Cheap after the first call in a process."""
    global _seeded
    if _seeded:
        return
    have = {key for (key,) in db.query(models.RoadmapIdea.key).filter(models.RoadmapIdea.key.isnot(None)).all()}
    added = False
    base = datetime(2026, 12, 7)
    for index, (key, title, blurb) in enumerate(SEED_IDEAS):
        if key in have:
            continue
        db.add(models.RoadmapIdea(key=key, title=title, blurb=blurb, status="open",
                                  created_at=base + timedelta(minutes=index)))
        added = True
    if added:
        try:
            db.commit()
        except IntegrityError:  # another worker added them first
            db.rollback()
    _seeded = True


def reset_cache() -> None:
    global _seeded
    _seeded = False


def _weights(db: Session, user_ids) -> dict:
    """Points per backing for each member: SUPPORTER_WEIGHT while their perks are on, else 1."""
    ids = set(user_ids)
    if not ids:
        return {}
    now = _now()
    active = {row.user_id for row in db.query(models.Supporter).filter(models.Supporter.user_id.in_(ids)).all()
              if supporters.is_active(row, now)}
    # A deactivated account's backing stops counting, and counts again if the account comes back.
    closed = {user_id for (user_id,) in db.query(models.User.id).filter(
        models.User.id.in_(ids), models.User.is_active.is_(False)).all()}
    return {user_id: (0 if user_id in closed else SUPPORTER_WEIGHT if user_id in active else 1) for user_id in ids}


@dataclass
class Tally:
    points: dict = field(default_factory=dict)   # idea id -> points
    backers: dict = field(default_factory=dict)  # idea id -> members


def tally(db: Session, idea_ids, before: Optional[datetime] = None) -> Tally:
    ids = list(idea_ids)
    result = Tally()
    if not ids:
        return result
    query = db.query(models.RoadmapVote.idea_id, models.RoadmapVote.user_id).filter(models.RoadmapVote.idea_id.in_(ids))
    if before is not None:
        query = query.filter(models.RoadmapVote.created_at < before)
    rows = query.all()
    weights = _weights(db, (user_id for _, user_id in rows))
    for idea_id, user_id in rows:
        weight = weights.get(user_id, 1)
        if not weight:
            continue
        result.points[idea_id] = result.points.get(idea_id, 0) + weight
        result.backers[idea_id] = result.backers.get(idea_id, 0) + 1
    return result


def open_ideas(db: Session) -> list:
    """Open ideas with their points, most backed first; ties go to the older idea."""
    ideas = db.query(models.RoadmapIdea).filter(models.RoadmapIdea.status == "open").all()
    counted = tally(db, (idea.id for idea in ideas))
    rows = [{"idea": idea, "points": counted.points.get(idea.id, 0), "backers": counted.backers.get(idea.id, 0)}
            for idea in ideas]
    rows.sort(key=lambda row: (-row["points"], -row["backers"], row["idea"].created_at, row["idea"].id))
    return rows


def built_ideas(db: Session, limit: int = 12) -> list:
    """Ideas that won a vote: being built first, then shipped, newest first."""
    ideas = (db.query(models.RoadmapIdea).filter(models.RoadmapIdea.status.in_(("building", "shipped")))
             .order_by(models.RoadmapIdea.round_month.desc(), models.RoadmapIdea.id.desc()).limit(limit).all())
    return sorted(ideas, key=lambda idea: 0 if idea.status == "building" else 1)


def my_backing(db: Session, user) -> set:
    if user is None:
        return set()
    return {idea_id for (idea_id,) in db.query(models.RoadmapVote.idea_id).join(
        models.RoadmapIdea, models.RoadmapIdea.id == models.RoadmapVote.idea_id).filter(
        models.RoadmapVote.user_id == user.id, models.RoadmapIdea.status == "open").all()}


def weight_for(db: Session, user) -> int:
    return max(1, _weights(db, [user.id]).get(user.id, 1)) if user is not None else 1


def _open_idea(db: Session, idea_id: int) -> models.RoadmapIdea:
    idea = db.query(models.RoadmapIdea).filter(models.RoadmapIdea.id == idea_id).first()
    if idea is None or idea.status != "open":
        raise RoadmapError("gone")
    return idea


def back(db: Session, user, idea_id: int) -> models.RoadmapIdea:
    settle(db)
    idea = _open_idea(db, idea_id)
    mine = my_backing(db, user)
    if idea.id in mine:
        raise RoadmapError("already")
    if len(mine) >= BACK_LIMIT:
        raise RoadmapError("full")
    vote = models.RoadmapVote(user_id=user.id, idea_id=idea.id, created_at=_now())
    db.add(vote)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise RoadmapError("already")
    # Two presses sent at the same moment both see room for one more. Count again now that this one is
    # written, and keep only the earliest BACK_LIMIT, so the later press is the one that goes.
    kept = [vote_id for (vote_id,) in db.query(models.RoadmapVote.id).join(
        models.RoadmapIdea, models.RoadmapIdea.id == models.RoadmapVote.idea_id).filter(
        models.RoadmapVote.user_id == user.id, models.RoadmapIdea.status == "open")
        .order_by(models.RoadmapVote.id.asc()).limit(BACK_LIMIT).all()]
    if vote.id not in kept:
        db.delete(vote)
        db.commit()
        raise RoadmapError("full")
    return idea


def unback(db: Session, user, idea_id: int) -> None:
    settle(db)
    _open_idea(db, idea_id)
    vote = db.query(models.RoadmapVote).filter(models.RoadmapVote.user_id == user.id,
                                               models.RoadmapVote.idea_id == idea_id).first()
    if vote is None:
        raise RoadmapError("notyours")
    db.delete(vote)
    db.commit()


# ---------------------------------------------------------------- suggestions

def clean_text(value: Optional[str], limit: int) -> str:
    value = _CONTROL.sub("", value or "")
    return _SPACE.sub(" ", value).strip()[:limit + 1]


def pending_for(db: Session, user) -> Optional[models.RoadmapIdea]:
    if user is None:
        return None
    return db.query(models.RoadmapIdea).filter(models.RoadmapIdea.suggested_by == user.id,
                                               models.RoadmapIdea.status == "pending").first()


def suggest(db: Session, user, title: str, blurb: str) -> models.RoadmapIdea:
    title = clean_text(title, TITLE_MAX)
    blurb = clean_text(blurb, BLURB_MAX)
    if not (TITLE_MIN <= len(title) <= TITLE_MAX) or len(blurb) > BLURB_MAX:
        raise RoadmapError("short" if len(title) < TITLE_MIN else "long")
    if pending_for(db, user) is not None:
        raise RoadmapError("waiting")
    since = _now() - timedelta(days=30)
    recent = db.query(func.count(models.RoadmapIdea.id)).filter(models.RoadmapIdea.suggested_by == user.id,
                                                                models.RoadmapIdea.created_at >= since).scalar() or 0
    if recent >= SUGGEST_LIMIT:
        raise RoadmapError("many")
    idea = models.RoadmapIdea(title=title, blurb=blurb or "", status="pending", suggested_by=user.id, created_at=_now())
    db.add(idea)
    db.commit()
    # The same race as back(): two sends at once both find nothing waiting. Keep the first.
    waiting = (db.query(models.RoadmapIdea.id).filter(models.RoadmapIdea.suggested_by == user.id,
                                                      models.RoadmapIdea.status == "pending")
               .order_by(models.RoadmapIdea.id.asc()).all())
    if len(waiting) > 1 and waiting[0][0] != idea.id:
        db.delete(idea)
        db.commit()
        raise RoadmapError("waiting")
    return idea


def pending_ideas(db: Session, limit: int = 50) -> list:
    return (db.query(models.RoadmapIdea).filter(models.RoadmapIdea.status == "pending")
            .order_by(models.RoadmapIdea.created_at.asc()).limit(limit).all())


# ---------------------------------------------------------------- months

def _notify(db: Session, idea: models.RoadmapIdea, message: str, link: str) -> int:
    from .crud.friends import create_notification
    user_ids = [user_id for (user_id,) in db.query(models.RoadmapVote.user_id).filter(
        models.RoadmapVote.idea_id == idea.id).all()]
    if idea.suggested_by and idea.suggested_by not in user_ids:
        user_ids.append(idea.suggested_by)
    for user_id in user_ids:
        try:
            create_notification(db, user_id, "roadmap", message[:250], link=link)
        except Exception:  # a notification must never undo the result
            db.rollback()
    return len(user_ids)


def settle(db: Session, now: Optional[datetime] = None) -> list:
    """Write down every finished month's vote that isn't written down yet. Returns the months settled."""
    now = now or _now()
    current = month_key(now)
    month = LAUNCH_MONTH
    done = {key for (key,) in db.query(models.RoadmapRound.month).all()}
    settled = []
    while month < current:
        if month not in done:
            if _settle_month(db, month):
                settled.append(month)
        month = next_month(month)
    return settled


def _settle_month(db: Session, month: str) -> bool:
    end = month_start(next_month(month))
    ideas = db.query(models.RoadmapIdea).filter(models.RoadmapIdea.status == "open",
                                                models.RoadmapIdea.created_at < end).all()
    counted = tally(db, (idea.id for idea in ideas), before=end)
    ranked = sorted((idea for idea in ideas if counted.points.get(idea.id)),
                    key=lambda idea: (-counted.points[idea.id], -counted.backers[idea.id], idea.created_at, idea.id))
    winner = ranked[0] if ranked else None
    db.add(models.RoadmapRound(month=month, idea_id=winner.id if winner else None,
                               points=counted.points.get(winner.id, 0) if winner else 0,
                               backers=counted.backers.get(winner.id, 0) if winner else 0, created_at=_now()))
    if winner is not None:
        winner.status = "building"
        winner.round_month = month
    try:
        db.commit()
    except IntegrityError:  # someone else settled it at the same moment
        db.rollback()
        return False
    if winner is not None:
        _notify(db, winner, f"\"{winner.title}\" won the {month_name(month)} roadmap vote. "
                            f"It's being built in {month_name(next_month(month))}.", f"{PATH}#built")
    return True


def latest_round(db: Session) -> Optional[models.RoadmapRound]:
    return db.query(models.RoadmapRound).order_by(models.RoadmapRound.month.desc()).first()


# ---------------------------------------------------------------- owner

def safe_link(value: Optional[str]) -> Optional[str]:
    """A same-site path for "see it", or None."""
    value = (value or "").strip()
    if not value:
        return None
    if len(value) > LINK_MAX or not value.startswith("/") or value.startswith("//") or "\\" in value:
        raise RoadmapError("link")
    if any(ord(char) < 33 for char in value):
        raise RoadmapError("link")
    return value


def owner_action(db: Session, idea_id: int, action: str, link: str = "", now: Optional[datetime] = None) -> models.RoadmapIdea:
    now = now or _now()
    idea = db.query(models.RoadmapIdea).filter(models.RoadmapIdea.id == idea_id).first()
    if idea is None:
        raise RoadmapError("gone")
    allowed = {
        "approve": ("pending",),
        "decline": ("pending", "open"),
        "build": ("open",),
        "ship": ("building", "open"),
    }
    if action not in allowed or idea.status not in allowed[action]:
        raise RoadmapError("state")
    if action == "approve":
        idea.status = "open"
        idea.created_at = now  # its first month on the ballot starts today
    elif action == "decline":
        idea.status = "declined"
    elif action == "build":
        idea.status = "building"
        idea.round_month = idea.round_month or month_key(now)
    else:
        idea.shipped_link = safe_link(link)
        idea.status = "shipped"
        idea.shipped_at = now
        idea.round_month = idea.round_month or month_key(now)
    db.commit()
    if action == "ship":
        _notify(db, idea, f"\"{idea.title}\" is out. Thanks for backing it on the roadmap.",
                idea.shipped_link or f"{PATH}#built")
    return idea


# ---------------------------------------------------------------- home card

WON_DAYS = 14
CLOSING_DAYS = 7


def home(db: Session, user, now: Optional[datetime] = None) -> dict:
    """The small "Roadmap vote" card on the member home.

    status "won": an idea the member backed won a vote in the last WON_DAYS days (or shipped then).
    status "closing": the month's vote ends within CLOSING_DAYS days and the member has backings left.
    status "open": any other time the member has backings left. Nothing to show once all are used.
    """
    now = now or _now()
    ensure_seeds(db)
    settle(db, now)
    recent = now - timedelta(days=WON_DAYS)
    won = (db.query(models.RoadmapIdea).join(models.RoadmapVote, models.RoadmapVote.idea_id == models.RoadmapIdea.id)
           .filter(models.RoadmapVote.user_id == user.id, models.RoadmapIdea.status.in_(("building", "shipped")))
           .order_by(models.RoadmapIdea.id.desc()).all())
    for idea in won:
        result = db.query(models.RoadmapRound).filter(models.RoadmapRound.idea_id == idea.id).first()
        when = idea.shipped_at if idea.status == "shipped" else (result.created_at if result else None)
        if when and when >= recent:
            if idea.status == "shipped":
                return {"show": True, "status": "won", "title": f"{idea.title} is out",
                        "line": "You backed it on the roadmap, and now it's here.",
                        "action": {"label": "See it", "path": idea.shipped_link or f"{PATH}#built"}}
            return {"show": True, "status": "won", "title": f"{idea.title} won the vote",
                    "line": f"You backed it. It's being built in {month_name(next_month(idea.round_month or month_key(now)))}, "
                            "and you'll get a notification when it's out.",
                    "action": {"label": "See the roadmap", "path": f"{PATH}#built"}}
    mine = my_backing(db, user)
    left = BACK_LIMIT - len(mine)
    if left <= 0:
        return {"show": False}
    rows = open_ideas(db)
    leading = rows[0]["idea"].title if rows and rows[0]["points"] else ""
    days = days_left(now)
    closing = days <= CLOSING_DAYS
    when = ("It closes today." if days <= 1 else f"It closes in {days} days.") if closing else f"It closes on {closes_on(now)}."
    lead = f" Leading right now: {leading}." if leading else " Nothing has any backing yet, so one vote decides it."
    weight = weight_for(db, user)
    extra = (f" Your backing counts {weight} points as a supporter." if weight > 1 else "")
    return {"show": True, "status": "closing" if closing else "open",
            "eyebrow": f"{month_name(month_key(now))} vote",
            "title": "What should OmniTrackr build next?",
            "line": f"Back up to {BACK_LIMIT} ideas and the winner is built next month. {when}{lead}{extra}",
            "action": {"label": "Vote on the roadmap" if not mine else f"Use your last {_count_words(left)}",
                       "path": f"{PATH}#vote"},
            "month": month_key(now)}


def _count_words(left: int) -> str:
    return "backing" if left == 1 else f"{left} backings"
