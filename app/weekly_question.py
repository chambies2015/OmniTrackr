"""The weekly question (/weekly-question): one question every Monday, answered with a title from your own library.

Everyone gets the same question for the same week, Monday to Sunday in US Eastern time (like the daily puzzle).
A member answers with one title from their library and a short line on why. Until they answer, the page only says
how many people have and which friends; once they answer they see their friends' picks, the picks of members who
chose to show theirs to everyone, and which titles came up more than once. Past weeks stay readable.

Rules worth knowing before changing anything here:

* An answer is a copy of the library row (title, year, creator, cover) taken when the member answers, so editing or
  deleting the title later doesn't change it. Only the member's own rows can be picked.
* Who sees an answer with a name on it: the member, their friends, and (only if they chose "everyone") any
  signed-in member. The "came up more than once" tally counts every answer but only names titles two or more people
  picked, and never says who.
* This week's answers stay hidden from a member until they answer. Past weeks show to any signed-in member.
* Bells (one unread of each kind at a time): a friend answered after you, someone liked your answer, and on Monday
  morning the new question, only for members who answered in the last four weeks.
* Questions run in list order from EPOCH, one a week, and start over when the list runs out.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models

BASE_PATH = "/weekly-question"
EPOCH = date(2026, 12, 7)            # a Monday: question 1
NOTE_MAX = 200
SEARCH_LIMIT = 20
SUGGEST_LIMIT = 12
SHOWN_LIMIT = 60                     # named answers drawn on one week's page
TALLY_LIMIT = 8
RECENT_WEEKS = 4                     # who gets Monday's bell: answered in this many weeks before
MONDAY_BELL_HOUR = 9                 # Eastern; the bell goes from 9 am Monday until Wednesday starts
MONDAY_BELL_BATCH = 300
MIN_TITLES = 1                       # the home card needs something in the library to answer with
VISIBILITY = ("friends", "members")
NOTE_FRIEND = "weekly_question_friend"
NOTE_NOD = "weekly_question_nod"
NOTE_NEW = "weekly_question_new"

FORMAT_ONE = {"movies": "Film", "tv-shows": "TV show", "anime": "Anime", "video-games": "Game", "music": "Album",
              "books": "Book", "manga": "Manga", "podcasts": "Podcast", "audiobooks": "Audiobook"}
CATEGORIES = tuple(FORMAT_ONE)

# (key, question, hint). The key is stored with each answer, so don't rename one that has run.
QUESTIONS = (
    ("hidden-gem", "What's the best thing you finished this year that nobody you know has heard of?",
     "The one you keep bringing up and getting blank looks for."),
    ("sick-day", "What would you put on for someone stuck in bed with a cold?",
     "Something easy to follow with a blocked nose and a foggy head."),
    ("every-december", "What do you go back to every December?",
     "A film, an album, a game, a book. Whatever the month isn't right without."),
    ("keep-one-2026", "If you could only keep one thing you finished in 2026, which one?",
     "Everything else goes. This one stays."),
    ("starting-the-year", "What are you starting the new year with?",
     "It doesn't have to be finished. What's first up?"),
    ("ending", "Which ending stuck with you the longest?",
     "Good or bad, the one you were still thinking about days later."),
    ("second-try", "What took you more than one try to get into, and was worth it?",
     "The one you bounced off the first time."),
    ("comfort", "What do you reach for after a bad week?",
     "Your comfort pick. No judging."),
    ("villain", "Which villain did you end up rooting for?",
     "Pick the title they're from."),
    ("laughed-out-loud", "What made you laugh out loud somewhere you shouldn't have?",
     "On the bus, in a waiting room, at 2 am."),
    ("convert", "What would you hand someone who says they don't like that kind of thing?",
     "The anime for someone who doesn't watch anime, the game for someone who doesn't game."),
    ("start-again", "What would you happily start again from the very beginning?",
     "Even the long ones."),
    ("best-music", "What has the best music, album or otherwise?",
     "A soundtrack, a score, a record. Whatever you'd put on in the car."),
    ("friend-rec", "What would you never have tried if a friend hadn't pushed you?",
     "Give them some credit in your note."),
    ("best-looking", "What's the best-looking thing you've ever watched, played or read?",
     "Art, sets, colour, the cover. Whatever stopped you."),
    ("overrated", "What's overrated? Pick one from your own library.",
     "Something you finished and didn't see the fuss."),
    ("underrated", "What's underrated? Pick one almost nobody talks about.",
     "Your chance to get someone else to try it."),
    ("long-flight", "What would you take on a ten-hour flight?",
     "No wifi. One title."),
    ("fast-hook", "Which first episode, chapter or level hooked you fastest?",
     "You knew in ten minutes."),
    ("one-sitting", "What's the best thing you got through in one sitting?",
     "You meant to stop. You didn't."),
    ("still-talking-2050", "What should people still be talking about in 2050?",
     "The one that deserves to last."),
    ("roommate", "Which character would you want as a roommate?",
     "Pick the title they're from, and name them in your note."),
    ("scared", "What scared you the most?",
     "Horror counts. So does the boss fight you still think about."),
    ("cried", "What made you cry, or come close?",
     "Nobody's checking."),
    ("putting-off", "What's in your library that you keep putting off?",
     "Name it, and maybe this is the week."),
    ("sequel", "Which sequel or second season beat the first?",
     "They don't happen often. Which one did it?"),
    ("by-accident", "What's the best thing you found by accident?",
     "Late-night channel surfing, a bargain bin, an autoplay you didn't stop."),
    ("for-parents", "What would you recommend to your parents?",
     "Or grandparents, or the aunt who asks every Christmas."),
    ("live-there", "Which world would you live in for a year?",
     "Dangers included."),
    ("coziest", "What's the coziest thing in your library?",
     "Blanket, tea, rain on the window."),
    ("opening", "Which one has the best opening scene, line or level?",
     "The first few minutes that sold you."),
    ("holds-up", "What did you love as a kid that still holds up?",
     "Checked recently, and it's still good."),
    ("short", "What's the best thing you can get through in an afternoon?",
     "A short film, a slim book, a one-evening game."),
    ("ten-out-of-ten", "What's the last thing you'd give a perfect ten?",
     "Not the best ever. Just the most recent one that earned it."),
    ("talk-about-it", "What do you want a friend to start this week so you can talk about it?",
     "Then send it to them."),
    ("changed-mind", "Which title changed how you think about something?",
     "Big or small."),
)
KEYS = {key for key, _, _ in QUESTIONS}

CONTACT = (re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE),
           re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
           re.compile(r"\b[a-z0-9-]+\.(?:com|net|org|io|co|xyz|gg|me|ly|app|link|site|info|biz|ru|cn|tk)\b", re.IGNORECASE))

try:
    from zoneinfo import ZoneInfo
    ZONE = ZoneInfo("America/New_York")
except Exception:  # No tz database: fall back to US Eastern standard time.
    ZONE = timezone(timedelta(hours=-5))


class AnswerError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    """Naive UTC, like the rest of the database."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- weeks

def week_of(now: Optional[datetime] = None) -> date:
    """The Monday (Eastern) of the week ``now`` (naive UTC) falls in."""
    local = (now or _now()).replace(tzinfo=timezone.utc).astimezone(ZONE)
    return local.date() - timedelta(days=local.weekday())


def week_bounds(monday: date) -> tuple[datetime, datetime]:
    """Naive UTC start and end of a week that runs Monday 00:00 to the next Monday 00:00 Eastern."""
    def utc(day: date) -> datetime:
        return datetime.combine(day, time(0, 0), tzinfo=ZONE).astimezone(timezone.utc).replace(tzinfo=None)
    return utc(monday), utc(monday + timedelta(days=7))


def number_of(monday: date) -> int:
    """Question number, 1 for EPOCH's week."""
    return (monday - EPOCH).days // 7 + 1


def question_for(monday: date) -> Optional[dict]:
    number = number_of(monday)
    if number < 1:
        return None
    key, text, hint = QUESTIONS[(number - 1) % len(QUESTIONS)]
    return {"key": key, "text": text, "hint": hint, "number": number, "week": monday.isoformat(),
            "ends": (monday + timedelta(days=6)).isoformat()}


def parse_week(value: str) -> Optional[date]:
    """A past or current Monday from a URL, or None."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    if day.weekday() != 0 or day < EPOCH or day > week_of():
        return None
    return day


def nice_day(day: date) -> str:
    return f"{day.strftime('%B')} {day.day}"


def week_label(monday: date) -> str:
    end = monday + timedelta(days=6)
    if end.month == monday.month:
        return f"{monday.strftime('%B')} {monday.day} to {end.day}"
    return f"{nice_day(monday)} to {nice_day(end)}"


# ---------------------------------------------------------------- library

def _model(category: str):
    from . import check_in
    entry = check_in.CATEGORIES.get(category)
    return entry[0] if entry else None


def _done_field(category: str):
    from . import check_in
    return check_in.CATEGORIES[category][1]


def _card(category: str, row) -> dict:
    from . import rankings
    card = rankings.card(category, row)
    return {"category": category, "id": row.id, "title": card["title"], "year": card["year"],
            "creator": card["creator"], "image": card["image"], "format": FORMAT_ONE[category],
            "url": card["url"]}


def library_count(db: Session, user_id: int) -> int:
    total = 0
    for category in CATEGORIES:
        model = _model(category)
        total += db.query(func.count(model.id)).filter(model.user_id == user_id).scalar() or 0
        if total >= MIN_TITLES:
            return total
    return total


def search_library(db: Session, user_id: int, text: str, limit: int = SEARCH_LIMIT) -> list[dict]:
    """The member's own titles whose name contains ``text`` (any case), finished ones first."""
    needle = " ".join(str(text or "").split())[:80].lower()
    if len(needle) < 1:
        return suggestions(db, user_id)
    escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    found = []
    for category in CATEGORIES:
        model = _model(category)
        done = getattr(model, _done_field(category))
        rows = (db.query(model).filter(model.user_id == user_id,
                                       func.lower(model.title).like(f"%{escaped}%", escape="\\"))
                .order_by(done.desc(), model.id.desc()).limit(limit).all())
        for row in rows:
            if (row.title or "").strip():
                lowered = row.title.lower()
                rank = 0 if lowered == needle else 1 if lowered.startswith(needle) else 2
                found.append((rank, 0 if getattr(row, _done_field(category)) else 1, -row.id, _card(category, row)))
    found.sort(key=lambda entry: entry[:3])
    return [entry[3] for entry in found[:limit]]


def suggestions(db: Session, user_id: int, limit: int = SUGGEST_LIMIT) -> list[dict]:
    """A starting shelf for the picker: the member's best-rated titles, then the ones they saved most recently."""
    rated, recent = [], []
    for category in CATEGORIES:
        model = _model(category)
        rating = getattr(model, "rating", None)
        if rating is not None:
            for row in (db.query(model).filter(model.user_id == user_id, rating.isnot(None))
                        .order_by(rating.desc(), model.id.desc()).limit(limit)):
                if (row.title or "").strip():
                    rated.append((-(float(row.rating or 0)), -row.id, _card(category, row)))
        for row in db.query(model).filter(model.user_id == user_id).order_by(model.id.desc()).limit(4):
            if (row.title or "").strip():
                recent.append((row.added_at or datetime.min, row.id, _card(category, row)))
    rated.sort(key=lambda entry: entry[:2])
    recent.sort(key=lambda entry: entry[:2], reverse=True)
    out, seen = [], set()
    for card in [entry[2] for entry in rated[:limit - 4]] + [entry[2] for entry in recent]:
        key = (card["category"], card["id"])
        if key not in seen:
            seen.add(key)
            out.append(card)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- answering

def clean_note(value) -> str:
    text = " ".join(str(value or "").split())
    text = re.sub(r"[\x00-\x1f\x7f<>]", "", text)
    if len(text) > NOTE_MAX:
        raise AnswerError(f"Keep the note to {NOTE_MAX} characters.")
    if any(pattern.search(text) for pattern in CONTACT):
        raise AnswerError("Notes can't have links or email addresses in them.")
    return text


def mine(db: Session, user_id: int, monday: date, *, lock: bool = False) -> Optional[models.WeeklyQuestionAnswer]:
    query = db.query(models.WeeklyQuestionAnswer).filter(
        models.WeeklyQuestionAnswer.user_id == user_id, models.WeeklyQuestionAnswer.week_start == monday)
    if lock:
        # Changing the title clears its likes; holding the row stops a like landing in between (Postgres only).
        query = query.with_for_update()
    return query.first()


def answer(db: Session, user, category: str, item_id: int, note=None, visibility: str = "friends",
           now: Optional[datetime] = None, week: Optional[str] = None) -> tuple[models.WeeklyQuestionAnswer, bool]:
    """Save this week's answer (or change it). Returns (answer, first time this week).

    ``week`` is the Monday the page was drawn for. If a new question went up while the page sat open, the pick was
    made for last week's question, so it's refused rather than saved as an answer to one the member hasn't read.
    """
    now = now or _now()
    monday = week_of(now)
    question = question_for(monday)
    if question is None:
        raise AnswerError("The first question goes up on " + nice_day(EPOCH) + ".", 409)
    if week is not None and week != monday.isoformat():
        raise AnswerError("A new question went up while this page was open. Reload to see it.", 409)
    if category not in CATEGORIES:
        raise AnswerError("Pick a title from your library.")
    if visibility not in VISIBILITY:
        raise AnswerError("Choose who sees your answer.")
    model = _model(category)
    row = db.query(model).filter(model.user_id == user.id, model.id == item_id).first()
    if row is None or not (row.title or "").strip():
        raise AnswerError("That title isn't in your library anymore.", 404)
    card = _card(category, row)
    text = clean_note(note)
    existing = mine(db, user.id, monday, lock=True)
    first = existing is None
    if existing is None:
        existing = models.WeeklyQuestionAnswer(user_id=user.id, week_start=monday, created_at=now, seen_at=now)
        db.add(existing)
    elif (existing.category, existing.item_id) != (category, item_id):
        # A different title: the likes were for the old one.
        db.query(models.WeeklyQuestionNod).filter(models.WeeklyQuestionNod.answer_id == existing.id).delete(
            synchronize_session=False)
        existing.nods = 0
    existing.question_key = question["key"]
    existing.category = category
    existing.item_id = item_id
    existing.title = card["title"][:200]
    existing.year = card["year"]
    existing.creator = (card["creator"] or None) and card["creator"][:120]
    existing.image = card["image"] if card["image"] and len(card["image"]) <= 500 else None
    existing.note = text
    existing.visibility = visibility
    existing.updated_at = now
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AnswerError("You already answered from another tab. Reload to see it.", 409)
    if first:
        _tell_friends(db, user, existing, monday)
    return existing, first


def remove(db: Session, user_id: int, now: Optional[datetime] = None) -> bool:
    row = mine(db, user_id, week_of(now), lock=True)
    if row is None:
        return False
    # Postgres drops the likes with the answer; SQLite doesn't enforce the cascade, so say it here too.
    db.query(models.WeeklyQuestionNod).filter(models.WeeklyQuestionNod.answer_id == row.id).delete(
        synchronize_session=False)
    db.delete(row)
    db.flush()
    return True


def _friend_ids(db: Session, user_id: int) -> set[int]:
    from .friend_feed import friend_ids
    return friend_ids(db, user_id)


def _one_unread(db: Session, user_id: int, kind: str) -> bool:
    return db.query(models.Notification.id).filter(
        models.Notification.user_id == user_id, models.Notification.type == kind,
        models.Notification.read_at.is_(None)).first() is not None


def _tell_friends(db: Session, user, row: models.WeeklyQuestionAnswer, monday: date) -> None:
    """Friends who already answered this week hear that one more friend did."""
    friends = _friend_ids(db, user.id)
    if not friends:
        return
    waiting = [uid for uid, in db.query(models.WeeklyQuestionAnswer.user_id).filter(
        models.WeeklyQuestionAnswer.week_start == monday,
        models.WeeklyQuestionAnswer.user_id.in_(friends)).limit(200)]
    for uid in waiting:
        if _one_unread(db, uid, NOTE_FRIEND):
            continue
        db.add(models.Notification(user_id=uid, type=NOTE_FRIEND, link=BASE_PATH,
                                   message=f"{user.username} answered this week's question: {row.title}"[:250]))


# ---------------------------------------------------------------- likes

def _visible_to(viewer_id: int, row: models.WeeklyQuestionAnswer, friends: set[int]) -> bool:
    return row.user_id == viewer_id or row.user_id in friends or row.visibility == "members"


def nod(db: Session, user, answer_id: int, on: bool, now: Optional[datetime] = None) -> int:
    """Like or unlike someone else's answer. Returns the new count."""
    now = now or _now()
    # Hold the answer row so two likes at once can't both count before the other lands and store a short count.
    row = db.query(models.WeeklyQuestionAnswer).filter(
        models.WeeklyQuestionAnswer.id == answer_id).with_for_update().first()
    if row is None:
        raise AnswerError("That answer isn't there anymore.", 404)
    owner = db.get(models.User, row.user_id)
    friends = _friend_ids(db, user.id)
    if owner is None or not owner.is_active or not _visible_to(user.id, row, friends):
        raise AnswerError("That answer isn't there anymore.", 404)
    if row.user_id == user.id:
        raise AnswerError("That's your own answer.")
    if row.week_start == week_of(now) and mine(db, user.id, row.week_start) is None:
        raise AnswerError("Answer this week's question first.", 403)
    existing = db.query(models.WeeklyQuestionNod).filter(
        models.WeeklyQuestionNod.answer_id == row.id, models.WeeklyQuestionNod.user_id == user.id).first()
    if on and existing is None:
        db.add(models.WeeklyQuestionNod(answer_id=row.id, user_id=user.id, created_at=now))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            row = db.get(models.WeeklyQuestionAnswer, answer_id)
        else:
            if not _one_unread(db, row.user_id, NOTE_NOD):
                db.add(models.Notification(user_id=row.user_id, type=NOTE_NOD, link=_link(row.week_start, now),
                                           message=f"{user.username} liked your answer, {row.title}"[:250]))
    elif not on and existing is not None:
        db.delete(existing)
        db.flush()
    count = db.query(func.count(models.WeeklyQuestionNod.id)).filter(
        models.WeeklyQuestionNod.answer_id == row.id).scalar() or 0
    row.nods = int(count)
    db.flush()
    return row.nods


def _link(monday: date, now: Optional[datetime] = None) -> str:
    return BASE_PATH if monday == week_of(now) else f"{BASE_PATH}/{monday.isoformat()}"


# ---------------------------------------------------------------- reading a week

def _base(title: str) -> str:
    from . import title_pages
    return title_pages.slugify(title)


def _image(url) -> Optional[str]:
    from .tier_list import image_allowed
    return url if url and image_allowed(url) else None


def _public(row: models.WeeklyQuestionAnswer, name: str, *, friend: bool, me: bool, liked: bool) -> dict:
    from . import title_pages
    kind = title_pages.LIBRARY_TO_KIND.get(row.category)
    return {"id": row.id, "name": name, "friend": friend, "me": me, "title": row.title, "year": row.year,
            "creator": row.creator, "format": FORMAT_ONE.get(row.category, ""), "category": row.category,
            "image": _image(row.image), "note": row.note or "", "nods": int(row.nods or 0), "liked": liked,
            "visibility": row.visibility,
            "url": title_pages.title_path(kind, row.title, row.year) if kind and row.title else None}


def week(db: Session, viewer, monday: date, now: Optional[datetime] = None) -> dict:
    """Everything one week's page shows the viewer. ``answers`` is empty until they can see them."""
    now = now or _now()
    question = question_for(monday)
    current = monday == week_of(now)
    rows = (db.query(models.WeeklyQuestionAnswer, models.User.username)
            .join(models.User, models.User.id == models.WeeklyQuestionAnswer.user_id)
            .filter(models.WeeklyQuestionAnswer.week_start == monday, models.User.is_active == True)  # noqa: E712
            .all())
    viewer_id = viewer.id if viewer is not None else None
    friends = _friend_ids(db, viewer_id) if viewer_id else set()
    own = next((row for row, _ in rows if row.user_id == viewer_id), None)
    open_to_viewer = viewer_id is not None and (own is not None or not current)
    # Who said what, for the viewer.
    answers, visible = [], []
    if open_to_viewer:
        visible = [(row, name) for row, name in rows if _visible_to(viewer_id, row, friends)]
        liked = set()
        ids = [row.id for row, _ in visible]
        if ids:
            liked = {aid for aid, in db.query(models.WeeklyQuestionNod.answer_id).filter(
                models.WeeklyQuestionNod.user_id == viewer_id, models.WeeklyQuestionNod.answer_id.in_(ids))}
        visible.sort(key=lambda pair: (pair[0].user_id != viewer_id, pair[0].user_id not in friends,
                                       -(pair[0].nods or 0), pair[0].created_at or datetime.min))
        answers = [_public(row, name, friend=row.user_id in friends, me=row.user_id == viewer_id,
                           liked=row.id in liked) for row, name in visible[:SHOWN_LIMIT]]
    # Titles two or more people picked, with no names.
    tally: dict[tuple, dict] = {}
    for row, _ in rows:
        key = (row.category, _base(row.title))
        entry = tally.setdefault(key, {"title": row.title, "year": row.year, "format": FORMAT_ONE.get(row.category, ""),
                                       "count": 0, "image": None})
        entry["count"] += 1
        entry["image"] = entry["image"] or _image(row.image)
    shared = sorted((entry for entry in tally.values() if entry["count"] >= 2),
                    key=lambda entry: (-entry["count"], entry["title"].lower()))[:TALLY_LIMIT]
    friend_names = sorted((name for row, name in rows if row.user_id in friends), key=str.lower)
    return {
        "question": question, "current": current, "label": week_label(monday),
        "count": len(rows), "friends_answered": friend_names[:12], "friends_more": max(0, len(friend_names) - 12),
        "open": open_to_viewer, "mine": _public(own, viewer.username, friend=False, me=True, liked=False) if own else None,
        "mine_ref": {"category": own.category, "item_id": own.item_id, "title": own.title} if own else None,
        "answers": answers, "tally": shared if open_to_viewer else [],
        # Only the ones kept from the viewer; answers past SHOWN_LIMIT are open to them, just not drawn.
        "hidden": max(0, len(rows) - len(visible)) if open_to_viewer else 0,
    }


def mark_seen(db: Session, user_id: int, now: Optional[datetime] = None) -> None:
    now = now or _now()
    row = mine(db, user_id, week_of(now))
    if row is not None:
        row.seen_at = now


def history(db: Session, user_id: int, before: date, limit: int = 60) -> list[dict]:
    """The member's own past answers, newest week first."""
    rows = (db.query(models.WeeklyQuestionAnswer).filter(models.WeeklyQuestionAnswer.user_id == user_id,
                                                         models.WeeklyQuestionAnswer.week_start < before)
            .order_by(models.WeeklyQuestionAnswer.week_start.desc()).limit(limit).all())
    out = []
    for row in rows:
        question = question_for(row.week_start)
        out.append({"week": row.week_start.isoformat(), "label": week_label(row.week_start),
                    "question": question["text"] if question else "", "title": row.title,
                    "format": FORMAT_ONE.get(row.category, ""), "note": row.note or "", "nods": int(row.nods or 0),
                    "image": _image(row.image)})
    return out


def past_weeks(now: Optional[datetime] = None, limit: int = 12) -> list[dict]:
    monday = week_of(now) - timedelta(days=7)
    out = []
    while monday >= EPOCH and len(out) < limit:
        question = question_for(monday)
        out.append({"week": monday.isoformat(), "label": week_label(monday), "question": question["text"]})
        monday -= timedelta(days=7)
    return out


# ---------------------------------------------------------------- home card

def home(db: Session, user, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    monday = week_of(now)
    question = question_for(monday)
    if question is None:
        return {"show": False}
    own = mine(db, user.id, monday)
    friends = _friend_ids(db, user.id)
    count = (db.query(func.count(models.WeeklyQuestionAnswer.id))
             .join(models.User, models.User.id == models.WeeklyQuestionAnswer.user_id)
             .filter(models.WeeklyQuestionAnswer.week_start == monday, models.User.is_active == True)  # noqa: E712
             .scalar() or 0)
    friend_rows = []
    if friends:
        friend_rows = (db.query(models.WeeklyQuestionAnswer.created_at, models.User.username)
                       .join(models.User, models.User.id == models.WeeklyQuestionAnswer.user_id)
                       .filter(models.WeeklyQuestionAnswer.week_start == monday,
                               models.WeeklyQuestionAnswer.user_id.in_(friends),
                               models.User.is_active == True)  # noqa: E712
                       .order_by(models.WeeklyQuestionAnswer.created_at.desc()).all())
    base = {"show": True, "question": question["text"], "number": question["number"], "path": BASE_PATH}
    if own is None:
        if library_count(db, user.id) < MIN_TITLES:
            return {"show": False}
        names = [name for _, name in friend_rows]
        if len(names) == 1:
            line = f"{names[0]} has answered. Pick yours to see what they said."
        elif names:
            line = f"{names[0]} and {len(names) - 1} more of your friends have answered. Pick yours to see theirs."
        elif count:
            line = f"{count} {'person has' if count == 1 else 'people have'} answered so far. Answer with something from your library to see what they picked."
        else:
            line = "Answer with something from your library. You'll see everyone else's picks once you do."
        return {**base, "status": "new", "line": line, "action": {"label": "Answer it", "path": BASE_PATH}}
    seen = own.seen_at or own.created_at or now
    fresh = [name for created, name in friend_rows if created and created > seen]
    if fresh:
        who = fresh[0] if len(fresh) == 1 else f"{fresh[0]} and {len(fresh) - 1} more"
        return {**base, "status": "news", "mine": own.title,
                "line": f"{who} answered since you last looked.",
                "action": {"label": "See their picks", "path": BASE_PATH}}
    others = max(0, count - 1)
    line = (f"You said {own.title}. " + (f"{others} other {'person has' if others == 1 else 'people have'} answered so far."
                                         if others else "Nobody else has answered yet."))
    if own.nods:
        line += f" {own.nods} {'like' if own.nods == 1 else 'likes'} on yours."
    return {**base, "status": "done", "mine": own.title, "line": line,
            "action": {"label": "See answers", "path": BASE_PATH}}


# ---------------------------------------------------------------- Monday bell

def send_monday_bells(db: Session, now: Optional[datetime] = None, batch: int = MONDAY_BELL_BATCH) -> dict:
    """From 9 am Eastern on Monday until Wednesday, a bell (and a push, under the member's switch) for members who
    answered one of the last few weeks and haven't answered this one. Once per member per week."""
    now = now or _now()
    monday = week_of(now)
    question = question_for(monday)
    local = now.replace(tzinfo=timezone.utc).astimezone(ZONE)
    if question is None or local.date() > monday + timedelta(days=1) or (
            local.date() == monday and local.hour < MONDAY_BELL_HOUR):
        return {"sent": 0}
    start, _ = week_bounds(monday)
    recent = {uid for uid, in db.query(models.WeeklyQuestionAnswer.user_id).filter(
        models.WeeklyQuestionAnswer.week_start >= monday - timedelta(days=7 * RECENT_WEEKS),
        models.WeeklyQuestionAnswer.week_start < monday).distinct()}
    if not recent:
        return {"sent": 0}
    done = {uid for uid, in db.query(models.WeeklyQuestionAnswer.user_id).filter(
        models.WeeklyQuestionAnswer.week_start == monday)}
    told = {uid for uid, in db.query(models.Notification.user_id).filter(
        models.Notification.type == NOTE_NEW, models.Notification.created_at >= start)}
    active = {uid for uid, in db.query(models.User.id).filter(models.User.id.in_(recent - done - told),
                                                                models.User.is_active == True)}  # noqa: E712
    sent = 0
    for uid in sorted(active)[:batch]:
        db.add(models.Notification(user_id=uid, type=NOTE_NEW, link=BASE_PATH, created_at=now,
                                   message=f"This week's question: {question['text']}"[:250]))
        sent += 1
    if sent:
        db.commit()
    return {"sent": sent}
