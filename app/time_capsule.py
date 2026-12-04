"""Time capsules (Dec 2026): a letter to your future self that you can't read until the day you pick.

A member writes a letter, answers up to four short prompts about what they're into right now, and picks up
to three titles from their list they mean to get to. They choose when it opens (a month, three months, six
months or a year from now) and seal it. From then on nothing inside can be read, by them or anyone else,
until 9 am on opening day in their time zone.

* The capsule has a share link that shows a sealed envelope: whose it is, when it was sealed and when it
  opens. Never the letter, the answers or the titles.
* Anyone with the link can tuck a short note in. The owner can't read notes until opening day either; the
  bell only says one arrived. A member tucks one note per capsule and can change or take it back while it's
  sealed. Someone without an account types a name; one address leaves at most a few notes in a capsule, and
  notes with links, email addresses or phone numbers are refused.
* On opening day the owner gets a bell note (push under the "Time capsule" switch) and one email. The opened
  capsule compares then and now: titles in the library and finished, and whether each promised title got done.
* Once it's open the owner can let the link show their answers and promises too. The letter is never shown to
  anyone but the owner.

New tables only (time_capsules, time_capsule_notes). The library is only read, never changed.
"""
from __future__ import annotations

import asyncio
import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from typing import Optional

from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models

NAME_MAX = 40
LETTER_MAX = 2000
ANSWER_MAX = 200
NOTE_MAX = 300
NOTE_MIN = 2
GUEST_NAME_MAX = 40
PROMISES_MAX = 3
OPTIONS_PER_FORMAT = 12
OPTIONS_MAX = 60
WAITING_MAX = 3            # sealed capsules one member can have waiting at once
KEPT_MAX = 60              # capsules one member keeps, opened ones included
NOTES_MAX = 100            # notes in one capsule
GUEST_PER_ADDRESS = 3      # notes one address can leave in one capsule
OPEN_HOUR = 9              # capsules open at 9 am, member-local
EMAIL_WITHIN = timedelta(days=14)   # an opening-day email more than this late is dropped (the bell still says)
CHECK_EVERY_SECONDS = 900
FIRST_CHECK_DELAY_SECONDS = 240
PER_RUN_LIMIT = 40
SEND_PREFIX = "time-capsule-"
UTM = "utm_source=email&utm_campaign=time-capsule"
NOTE_TYPES = ("capsule_open", "capsule_note")
OFFER_MIN_TITLES = 3

# (key, label on the picker, months from today)
LENGTHS = (
    ("month", "In a month", 1),
    ("three", "In three months", 3),
    ("six", "In six months", 6),
    ("year", "In a year", 12),
)
LENGTH_MONTHS = {key: months for key, _label, months in LENGTHS}
LENGTH_LABEL = {key: label for key, label, _months in LENGTHS}

# (key, the question, the hint in the box). All optional; the letter or one answer is enough to seal.
PROMPTS = (
    ("now", "What is everyone around you watching, reading or playing right now?",
     "The thing the group chat won't stop talking about"),
    ("push", "What do you keep telling people to try?",
     "The one you bring up every time someone asks"),
    ("stay", "What do you think you'll still love when this opens?",
     "A show, a band, a series you'd bet on"),
    ("guess", "Make a prediction.",
     "A show that gets cancelled, a game that slips, an ending you're sure of"),
)
PROMPT_KEYS = tuple(key for key, _q, _h in PROMPTS)
PROMPT_QUESTION = {key: question for key, question, _h in PROMPTS}

FORMAT_LABEL = {"movies": "Film", "tv-shows": "TV show", "anime": "Anime", "video-games": "Game", "music": "Album",
                "books": "Book", "manga": "Manga", "podcasts": "Podcast", "audiobooks": "Audiobook"}
CATEGORY_MANY = {"movies": "films", "tv-shows": "shows", "anime": "anime", "video-games": "games", "music": "albums",
                 "books": "books", "manga": "manga", "podcasts": "podcasts", "audiobooks": "audiobooks"}
CATEGORY_ONE = {"movies": "film", "tv-shows": "show", "anime": "anime", "video-games": "game", "music": "album",
                "books": "book", "manga": "manga", "podcasts": "podcast", "audiobooks": "audiobook"}
DONE_WORDS = {"movies": "Watched", "tv-shows": "Finished", "anime": "Finished", "video-games": "Finished",
              "music": "Listened", "books": "Read", "manga": "Read", "podcasts": "Listened", "audiobooks": "Finished"}

CONTACT = (re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE),
           re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
           re.compile(r"\b[a-z0-9-]+\.(?:com|net|org|io|co|xyz|gg|me|ly|app|link|site|info|biz|ru|cn|tk)\b", re.IGNORECASE),
           re.compile(r"(?:\+?\d[\s().-]*){9,}"))


class CapsuleError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def emails_enabled() -> bool:
    return os.getenv("TIME_CAPSULE_EMAILS", "").strip().lower() not in ("off", "0", "false", "no")


def loop_enabled() -> bool:
    return os.getenv("TESTING", "").lower() != "true"


def daily_limit() -> int:
    try:
        return max(0, int(os.getenv("TIME_CAPSULE_DAILY_LIMIT", "40")))
    except ValueError:
        return 40


def count(event: str, request=None) -> None:
    from . import funnel
    funnel.record(event, request)


# ---------------------------------------------------------------- words, text and dates

def clean_line(value, limit: int) -> str:
    text = " ".join(str(value or "").split())
    # Control characters and angle brackets never make it in: names show up in emails and bell text.
    text = re.sub(r"[\x00-\x1f\x7f<>]", "", text)
    return text[:limit].strip()


def clean_text(value, limit: int) -> str:
    lines = [" ".join(line.split()) for line in str(value or "").replace("\r", "").split("\n")]
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", text)
    return text[:limit].strip()


def has_contact(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in CONTACT)


def plural(number: int, one: str, many: Optional[str] = None) -> str:
    return f"{number} {one if number == 1 else (many or one + 's')}"


def day_label(value: Optional[date], *, year: bool = True) -> str:
    if value is None:
        return ""
    return f"{value:%B} {value.day}, {value.year}" if year else f"{value:%B} {value.day}"


def clamp_tz(minutes) -> int:
    try:
        value = int(minutes)
    except (TypeError, ValueError):
        return 0
    return max(-840, min(840, value))


def local_today(tz_minutes: int, now: Optional[datetime] = None) -> date:
    return ((now or _now()) + timedelta(minutes=clamp_tz(tz_minutes))).date()


def add_months(day: date, months: int) -> date:
    """The same day ``months`` later, or the month's last day when it's shorter (Jan 31 + 1 -> Feb 28)."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def opening(length: str, tz_minutes: int, now: Optional[datetime] = None) -> tuple[date, datetime]:
    """(opening day, the UTC moment it opens: 9 am that day where the member is)."""
    months = LENGTH_MONTHS.get(length)
    if months is None:
        raise CapsuleError("Pick when it should open.", 422)
    tz = clamp_tz(tz_minutes)
    opens_on = add_months(local_today(tz, now), months)
    return opens_on, datetime.combine(opens_on, time(OPEN_HOUR)) - timedelta(minutes=tz)


def is_open(capsule, now: Optional[datetime] = None) -> bool:
    return (now or _now()) >= capsule.opens_at


def days_left(capsule, now: Optional[datetime] = None) -> int:
    """Whole days from the member's today to opening day (0 on the day itself)."""
    return max(0, (capsule.opens_on - local_today(capsule.tz_minutes, now)).days)


def sealed_on(capsule) -> date:
    return (capsule.created_at + timedelta(minutes=clamp_tz(capsule.tz_minutes))).date()


def wait_words(capsule, now: Optional[datetime] = None) -> str:
    """"Opens tomorrow", "Opens in 12 days", "Opens in 5 months" as people say it."""
    if is_open(capsule, now):
        return "Open"
    left = days_left(capsule, now)
    if left == 0:
        return f"Opens today at {OPEN_HOUR} am"
    if left == 1:
        return "Opens tomorrow"
    if left < 45:
        return f"Opens in {left} days"
    months = round(left / 30.4)
    return f"Opens in {plural(months, 'month')}"


# ---------------------------------------------------------------- reading capsules

def _load(raw, kind):
    try:
        value = json.loads(raw or ("{}" if kind is dict else "[]"))
    except (TypeError, ValueError):
        return kind()
    return value if isinstance(value, kind) else kind()


def answers_of(capsule) -> list[dict]:
    stored = _load(capsule.answers, dict)
    return [{"key": key, "question": PROMPT_QUESTION[key], "answer": str(stored[key])[:ANSWER_MAX]}
            for key in PROMPT_KEYS if isinstance(stored.get(key), str) and stored[key].strip()]


def promises_of(capsule) -> list[dict]:
    out = []
    for entry in _load(capsule.promises, list):
        if isinstance(entry, dict) and isinstance(entry.get("category"), str) and isinstance(entry.get("id"), int):
            out.append({"category": entry["category"], "id": entry["id"], "title": str(entry.get("title") or "")[:200]})
    return out[:PROMISES_MAX]


def snapshot_of(capsule) -> dict:
    return _load(capsule.snapshot, dict)


def path_for(capsule) -> Optional[str]:
    return f"/time-capsule/s/{capsule.token}" if capsule is not None and capsule.token else None


def url_for(capsule) -> Optional[str]:
    from .digest import app_url
    path = path_for(capsule)
    return app_url() + path if path else None


def get_own(db: Session, user_id: int, capsule_id: int) -> Optional[models.TimeCapsule]:
    return db.query(models.TimeCapsule).filter_by(id=capsule_id, user_id=user_id).first()


def by_token(db: Session, token) -> Optional[models.TimeCapsule]:
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,40}", token):
        return None
    capsule = db.query(models.TimeCapsule).filter(models.TimeCapsule.token == token).first()
    if capsule is None:
        return None
    owner = db.get(models.User, capsule.user_id)
    return capsule if owner is not None and owner.is_active else None


def _new_token() -> str:
    return secrets.token_urlsafe(18)


def _categories() -> dict:
    from .check_in import CATEGORIES
    return CATEGORIES


def _visible(user) -> list[str]:
    from .backlog_draw import _visible as visible
    return visible(user)


def shareable(user) -> set[str]:
    """Shelves the owner shows and doesn't keep private: the only ones an opened capsule's link may name."""
    from .ranking_shares import _shareable
    return {category for category in _categories() if _shareable(user, category)}


def _image(category: str, row) -> Optional[str]:
    from . import rankings
    try:
        return rankings.card(category, row).get("image")
    except Exception:
        return None


def promise_options(db: Session, user) -> list[dict]:
    """Titles on the member's list they haven't finished, newest saves first, a few from each format."""
    options = []
    for category in _visible(user):
        if category == "podcasts":
            continue  # a podcast never really gets "done"
        model, done_field, _label, _button = _categories()[category]
        rows = (db.query(model).filter(model.user_id == user.id, getattr(model, done_field) != True,  # noqa: E712
                                       model.title.isnot(None), func.trim(model.title) != "")
                .order_by(model.id.desc()).limit(OPTIONS_PER_FORMAT).all())
        for row in rows:
            options.append({"category": category, "id": row.id, "title": " ".join(row.title.split())[:200],
                            "format": FORMAT_LABEL.get(category, ""), "image": _image(category, row)})
    options.sort(key=lambda option: -option["id"])
    return options[:OPTIONS_MAX]


def library_counts(db: Session, user) -> dict:
    """{"total", "finished", "formats": {category: [total, finished]}} over the shelves the member shows."""
    formats = {}
    for category in _visible(user):
        model, done_field, _label, _button = _categories()[category]
        total, finished = db.query(
            func.count(model.id), func.sum(case((getattr(model, done_field) == True, 1), else_=0))  # noqa: E712
        ).filter(model.user_id == user.id).one()
        total, finished = int(total or 0), int(finished or 0)
        if total:
            formats[category] = [total, finished]
    return {"total": sum(entry[0] for entry in formats.values()),
            "finished": sum(entry[1] for entry in formats.values()), "formats": formats}


def library_size(db: Session, user) -> int:
    return library_counts(db, user)["total"]


# ---------------------------------------------------------------- sealing

def waiting(db: Session, user_id: int, now: Optional[datetime] = None) -> list[models.TimeCapsule]:
    now = now or _now()
    return (db.query(models.TimeCapsule).filter(models.TimeCapsule.user_id == user_id,
                                                models.TimeCapsule.opens_at > now)
            .order_by(models.TimeCapsule.opens_at).all())


def seal(db: Session, user, *, name, letter, answers: dict, promises: list, length: str, tz_minutes,
         now: Optional[datetime] = None) -> models.TimeCapsule:
    now = now or _now()
    cover = clean_line(name, NAME_MAX) or clean_line(user.username, NAME_MAX)
    if has_contact(cover):
        raise CapsuleError("The name on the envelope can't have a link, an email address or a phone number.", 422)
    text = clean_text(letter, LETTER_MAX)
    kept = {}
    for key in PROMPT_KEYS:
        answer = clean_text((answers or {}).get(key), ANSWER_MAX)
        if answer:
            kept[key] = answer
    if not text and not kept:
        raise CapsuleError("Write the letter or answer one of the questions first. An empty capsule is no fun to open.",
                           422)
    open_day, open_at = opening(length, tz_minutes, now)
    visible = set(_visible(user))
    chosen = []
    for entry in promises or []:
        category, item_id = entry.get("category"), entry.get("id")
        if category not in visible or category == "podcasts" or not isinstance(item_id, int) \
                or any(c["category"] == category and c["id"] == item_id for c in chosen):
            continue
        model = _categories()[category][0]
        row = db.query(model).filter(model.id == item_id, model.user_id == user.id).first()
        if row is None or not (row.title or "").strip():
            continue
        chosen.append({"category": category, "id": item_id, "title": " ".join(row.title.split())[:200],
                       "done": bool(getattr(row, _categories()[category][1], False))})
        if len(chosen) >= PROMISES_MAX:
            break
    # One member at a time, so two tabs sealing together can't both slip past the caps.
    db.query(models.User).filter(models.User.id == user.id).with_for_update().first()
    if len(waiting(db, user.id, now)) >= WAITING_MAX:
        raise CapsuleError(f"You already have {WAITING_MAX} capsules waiting to open. Seal another once one opens.", 409)
    kept_total = db.query(func.count(models.TimeCapsule.id)).filter(models.TimeCapsule.user_id == user.id).scalar() or 0
    if kept_total >= KEPT_MAX:
        raise CapsuleError("You've kept a lot of capsules. Delete an old one to seal a new one.", 409)
    capsule = models.TimeCapsule(
        user_id=user.id, token=_new_token(), name=cover, letter=text or None, answers=json.dumps(kept),
        promises=json.dumps(chosen), snapshot=json.dumps(library_counts(db, user)), length=length,
        tz_minutes=clamp_tz(tz_minutes), opens_on=open_day, opens_at=open_at, created_at=now, updated_at=now)
    db.add(capsule)
    db.flush()
    return capsule


def delete(db: Session, capsule) -> None:
    db.delete(capsule)
    db.flush()


def new_link(db: Session, capsule, now: Optional[datetime] = None) -> str:
    capsule.token = _new_token()
    capsule.updated_at = now or _now()
    db.flush()
    return url_for(capsule)


def link_off(db: Session, capsule, now: Optional[datetime] = None) -> None:
    capsule.token = None
    capsule.updated_at = now or _now()
    db.flush()


def settings(db: Session, capsule, *, notes_open: Optional[bool] = None, show_inside: Optional[bool] = None,
             now: Optional[datetime] = None) -> None:
    now = now or _now()
    if notes_open is not None:
        capsule.notes_open = bool(notes_open)
    if show_inside is not None:
        if show_inside and not is_open(capsule, now):
            raise CapsuleError("It's still sealed. You can show what's inside once it opens.", 409)
        capsule.show_inside = bool(show_inside)
    capsule.updated_at = now
    db.flush()


# ---------------------------------------------------------------- notes from other people

def _notify(db: Session, user_id: int, kind: str, message: str, link: str, *, once_unread: bool = False) -> None:
    if once_unread:
        unread = db.query(models.Notification.id).filter(
            models.Notification.user_id == user_id, models.Notification.type == kind,
            models.Notification.read_at.is_(None)).first()
        if unread is not None:
            return
    db.add(models.Notification(user_id=user_id, type=kind, message=message[:250], link=link))


def _mark(address: str, capsule) -> str:
    from .auth import SECRET_KEY
    key = SECRET_KEY.encode() if isinstance(SECRET_KEY, str) else SECRET_KEY
    return hmac.new(key, f"time-capsule-guest|{capsule.id}|{address}".encode(), hashlib.sha256).hexdigest()[:32]


def note_of(db: Session, capsule, user) -> Optional[models.TimeCapsuleNote]:
    if user is None:
        return None
    return db.query(models.TimeCapsuleNote).filter_by(capsule_id=capsule.id, writer_id=user.id).first()


def tuck(db: Session, capsule, *, user=None, guest_name=None, note, address: str = "",
         now: Optional[datetime] = None) -> tuple[models.TimeCapsuleNote, bool]:
    """Tuck a note in (or, for a member, change theirs). Returns (note, new)."""
    now = now or _now()
    if capsule.token is None:
        raise CapsuleError("This capsule's link is off.", 404)
    if is_open(capsule, now):
        raise CapsuleError("This capsule is already open, so nothing more can go in.", 409)
    if not capsule.notes_open:
        raise CapsuleError("The owner isn't taking notes for this capsule.", 409)
    text = clean_text(note, NOTE_MAX)
    if len(text) < NOTE_MIN:
        raise CapsuleError("Write a few words first.", 422)
    if has_contact(text):
        raise CapsuleError("Links, email addresses and phone numbers can't go in a note.", 422)
    owner = db.get(models.User, capsule.user_id)
    if owner is None or not owner.is_active:
        raise CapsuleError("This capsule isn't here anymore.", 404)
    if user is not None:
        if user.id == owner.id:
            raise CapsuleError("This is your own capsule. Send the link to people who should tuck a note in.", 403)
        existing = note_of(db, capsule, user)
        if existing is not None:
            existing.note = text
            existing.updated_at = now
            db.flush()
            return existing, False
        name, mark = user.username, None
    else:
        name = clean_line(guest_name, GUEST_NAME_MAX)
        if not name:
            raise CapsuleError("Add your name so they know who wrote it.", 422)
        if has_contact(name):
            raise CapsuleError("Your name can't have a link, an email address or a phone number.", 422)
        mark = _mark(address or "unknown", capsule)
    db.query(models.TimeCapsule).filter(models.TimeCapsule.id == capsule.id).with_for_update().first()
    if mark is not None:
        left = db.query(func.count(models.TimeCapsuleNote.id)).filter(
            models.TimeCapsuleNote.capsule_id == capsule.id, models.TimeCapsuleNote.guest_mark == mark).scalar() or 0
        if left >= GUEST_PER_ADDRESS:
            raise CapsuleError("You've already tucked a few notes in here. Make a free account to add another.", 429)
    total = db.query(func.count(models.TimeCapsuleNote.id)).filter(
        models.TimeCapsuleNote.capsule_id == capsule.id).scalar() or 0
    if total >= NOTES_MAX:
        raise CapsuleError("This capsule is full of notes already.", 409)
    row = models.TimeCapsuleNote(capsule_id=capsule.id, writer_id=user.id if user is not None else None,
                                 guest_name=None if user is not None else name, note=text, status="sealed",
                                 guest_mark=mark, created_at=now, updated_at=now)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise CapsuleError("You tucked a note in from another tab. Reload to see it.", 409)
    _notify(db, owner.id, "capsule_note",
            f"{name} tucked a note into your time capsule. You can read it on {day_label(capsule.opens_on)}.",
            "/time-capsule", once_unread=True)
    return row, True


def untuck(db: Session, capsule, user, now: Optional[datetime] = None) -> bool:
    if is_open(capsule, now):
        raise CapsuleError("This capsule is already open, so its notes stay.", 409)
    existing = note_of(db, capsule, user)
    if existing is None:
        return False
    db.delete(existing)
    db.flush()
    return True


def _names(db: Session, notes) -> dict:
    ids = {note.writer_id for note in notes if note.writer_id}
    if not ids:
        return {}
    return {uid: (name, active) for uid, name, active in db.query(
        models.User.id, models.User.username, models.User.is_active).filter(models.User.id.in_(ids))}


def note_count(db: Session, capsule) -> int:
    return db.query(func.count(models.TimeCapsuleNote.id)).filter(
        models.TimeCapsuleNote.capsule_id == capsule.id).scalar() or 0


def notes_for_owner(db: Session, capsule, now: Optional[datetime] = None) -> list[dict]:
    """Every note in an opened capsule, oldest first. Nothing while it's sealed."""
    if not is_open(capsule, now):
        return []
    rows = (db.query(models.TimeCapsuleNote).filter(models.TimeCapsuleNote.capsule_id == capsule.id)
            .order_by(models.TimeCapsuleNote.created_at, models.TimeCapsuleNote.id).all())
    people = _names(db, rows)
    out = []
    for row in rows:
        if row.writer_id:
            name, active = people.get(row.writer_id, ("", False))
            if not active:
                continue
        else:
            name = row.guest_name or "Someone"
        out.append({"id": row.id, "name": name, "member": bool(row.writer_id), "note": row.note,
                    "status": row.status, "when": day_label(row.created_at.date(), year=False)})
    return out


def moderate(db: Session, capsule, note_id: int, action: str, now: Optional[datetime] = None) -> Optional[str]:
    if not is_open(capsule, now):
        raise CapsuleError("You can't see the notes until the capsule opens.", 409)
    row = db.query(models.TimeCapsuleNote).filter_by(id=note_id, capsule_id=capsule.id).first()
    if row is None:
        raise CapsuleError("That note isn't in this capsule.", 404)
    if action == "delete":
        db.delete(row)
        db.flush()
        return None
    if action not in ("hide", "show"):
        raise CapsuleError("Unknown action.", 422)
    row.status = "hidden" if action == "hide" else "sealed"
    row.updated_at = now or _now()
    db.flush()
    return row.status


# ---------------------------------------------------------------- opening

def promise_results(db: Session, capsule, owner, *, public: bool = False) -> list[dict]:
    """Each promised title and how it went: "done" (finished now), "done_before" (it was already finished when
    sealed), "waiting" (still on the list, not finished) or "gone" (no longer in the library). On a public view,
    titles on shelves the owner hides or keeps private are left out."""
    allowed = shareable(owner) if public else None
    out = []
    for entry in promises_of(capsule):
        category = entry["category"]
        if category not in _categories() or (allowed is not None and category not in allowed):
            continue
        model, done_field, _label, _button = _categories()[category]
        row = db.query(model).filter(model.id == entry["id"], model.user_id == owner.id).first()
        stored = next((p for p in _load(capsule.promises, list) if isinstance(p, dict) and p.get("id") == entry["id"]
                       and p.get("category") == category), {})
        if row is None:
            if public:
                continue
            out.append({"category": category, "title": entry["title"], "status": "gone", "image": None, "url": None,
                        "format": FORMAT_LABEL.get(category, "")})
            continue
        done = bool(getattr(row, done_field, False))
        status = ("done_before" if stored.get("done") else "done") if done else "waiting"
        from . import rankings
        card = rankings.card(category, row)
        out.append({"category": category, "title": card["title"] or entry["title"], "status": status,
                    "image": card["image"], "url": card["url"], "format": FORMAT_LABEL.get(category, ""),
                    "done_word": DONE_WORDS.get(category, "Finished")})
    return out


def then_and_now(db: Session, capsule, owner) -> dict:
    then = snapshot_of(capsule)
    now_counts = library_counts(db, owner)
    rows = []
    for category in _categories():
        before = (then.get("formats") or {}).get(category) or [0, 0]
        after = now_counts["formats"].get(category) or [0, 0]
        if not (before[0] or after[0]):
            continue
        rows.append({"category": category, "label": CATEGORY_MANY[category], "then": before[0], "now": after[0],
                     "finished_then": before[1], "finished_now": after[1],
                     "finished_since": max(0, after[1] - before[1])})
    rows.sort(key=lambda row: (-row["finished_since"], -row["now"]))
    return {"then_total": int(then.get("total") or 0), "then_finished": int(then.get("finished") or 0),
            "now_total": now_counts["total"], "now_finished": now_counts["finished"],
            "finished_since": max(0, now_counts["finished"] - int(then.get("finished") or 0)), "formats": rows}


def reveal(db: Session, capsule, owner, now: Optional[datetime] = None) -> dict:
    """Everything in an opened capsule, for its owner."""
    now = now or _now()
    if not is_open(capsule, now):
        raise CapsuleError("It's still sealed.", 409)
    promises = promise_results(db, capsule, owner)
    kept = sum(1 for entry in promises if entry["status"] in ("done", "done_before"))
    return {"id": capsule.id, "name": capsule.name, "letter": capsule.letter or "", "answers": answers_of(capsule),
            "promises": promises, "kept": kept, "then": then_and_now(db, capsule, owner),
            "notes": notes_for_owner(db, capsule, now), "sealed_on": day_label(sealed_on(capsule)),
            "opened_on": day_label(capsule.opens_on), "length": LENGTH_LABEL.get(capsule.length, ""),
            "first_read": capsule.read_at is None}


def mark_read(db: Session, capsule, now: Optional[datetime] = None) -> bool:
    now = now or _now()
    if capsule.read_at is not None or not is_open(capsule, now):
        return False
    capsule.read_at = now
    db.flush()
    return True


def inside_counts(capsule) -> dict:
    """What's in it, as counts only: the sealed envelope says this much and no more."""
    return {"letter": bool(capsule.letter), "answers": len(answers_of(capsule)), "promises": len(promises_of(capsule))}


def inside_words(capsule) -> str:
    parts = []
    counts = inside_counts(capsule)
    if counts["letter"]:
        parts.append("a letter")
    if counts["answers"]:
        parts.append(plural(counts["answers"], "answer"))
    if counts["promises"]:
        parts.append(plural(counts["promises"], "title") + " to get to")
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def note_counts(db: Session, capsule_ids) -> dict:
    """{capsule id: notes} for many capsules in one query (the owner's list holds up to KEPT_MAX)."""
    ids = list(capsule_ids)
    if not ids:
        return {}
    return dict(db.query(models.TimeCapsuleNote.capsule_id, func.count(models.TimeCapsuleNote.id))
                .filter(models.TimeCapsuleNote.capsule_id.in_(ids)).group_by(models.TimeCapsuleNote.capsule_id).all())


def summary(db: Session, capsule, now: Optional[datetime] = None, notes: Optional[int] = None) -> dict:
    """One capsule on the owner's list. Sealed ones carry no content at all."""
    now = now or _now()
    opened = is_open(capsule, now)
    out = {"id": capsule.id, "name": capsule.name, "open": opened, "sealed_on": day_label(sealed_on(capsule)),
           "opens_on": day_label(capsule.opens_on), "wait": wait_words(capsule, now),
           "days_left": 0 if opened else days_left(capsule, now), "inside": inside_words(capsule),
           "notes": note_count(db, capsule) if notes is None else notes, "notes_open": bool(capsule.notes_open),
           "show_inside": bool(capsule.show_inside), "url": url_for(capsule), "path": path_for(capsule),
           "opened": int(capsule.opened or 0), "unread": opened and capsule.read_at is None,
           "length": LENGTH_LABEL.get(capsule.length, "")}
    total = (capsule.opens_at - capsule.created_at).total_seconds()
    out["progress"] = 1.0 if opened or total <= 0 else round(min(1.0, max(0.0, (now - capsule.created_at).total_seconds()
                                                                          / total)), 3)
    return out


def mine(db: Session, user, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    rows = (db.query(models.TimeCapsule).filter(models.TimeCapsule.user_id == user.id)
            .order_by(models.TimeCapsule.opens_at).all())
    counts = note_counts(db, (row.id for row in rows))
    sealed = [summary(db, row, now, counts.get(row.id, 0)) for row in rows if not is_open(row, now)]
    opened = [summary(db, row, now, counts.get(row.id, 0)) for row in reversed(rows) if is_open(row, now)]
    return {"sealed": sealed, "opened": opened, "can_seal": len(sealed) < WAITING_MAX,
            "waiting_max": WAITING_MAX}


def public_view(db: Session, capsule, viewer, now: Optional[datetime] = None) -> dict:
    """The share link: the envelope, plus answers and promises only once open and only if the owner says so."""
    now = now or _now()
    owner = db.get(models.User, capsule.user_id)
    opened = is_open(capsule, now)
    out = {"name": capsule.name, "open": opened, "sealed_on": day_label(sealed_on(capsule)),
           "opens_on": day_label(capsule.opens_on), "wait": wait_words(capsule, now),
           "days_left": 0 if opened else days_left(capsule, now), "inside": inside_words(capsule),
           "notes": note_count(db, capsule), "notes_open": bool(capsule.notes_open) and not opened,
           "is_owner": viewer is not None and viewer.id == capsule.user_id, "answers": [], "promises": [],
           "kept": 0, "own": None}
    if opened and capsule.show_inside and owner is not None:
        out["answers"] = answers_of(capsule)
        out["promises"] = promise_results(db, capsule, owner, public=True)
        out["kept"] = sum(1 for entry in out["promises"] if entry["status"] in ("done", "done_before"))
    mine_note = note_of(db, capsule, viewer) if viewer is not None and not out["is_owner"] else None
    if mine_note is not None:
        out["own"] = {"note": mine_note.note}
    return out


def card_facts(db: Session, capsule, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    opened = is_open(capsule, now)
    facts = {"name": capsule.name, "open": opened, "sealed_on": day_label(sealed_on(capsule)),
             "opens_on": day_label(capsule.opens_on), "wait": wait_words(capsule, now) if not opened else "",
             "notes": note_count(db, capsule), "notes_open": bool(capsule.notes_open) and not opened,
             "kept": None, "promised": None}
    if opened and capsule.show_inside:
        owner = db.get(models.User, capsule.user_id)
        if owner is not None:
            results = promise_results(db, capsule, owner, public=True)
            if results:
                facts["promised"] = len(results)
                facts["kept"] = sum(1 for entry in results if entry["status"] in ("done", "done_before"))
    return facts


def home(db: Session, user, now: Optional[datetime] = None) -> dict:
    """The home card: an opened capsule waiting to be read, the next one's countdown, or an offer to seal one."""
    now = now or _now()
    unread = (db.query(models.TimeCapsule).filter(models.TimeCapsule.user_id == user.id,
                                                  models.TimeCapsule.opens_at <= now,
                                                  models.TimeCapsule.read_at.is_(None))
              .order_by(models.TimeCapsule.opens_at).first())
    if unread is not None:
        notes = note_count(db, unread)
        line = f"You sealed it on {day_label(sealed_on(unread))}. Today you get to read it."
        if notes:
            line += f" {plural(notes, 'note')} from other people inside too."
        return {"show": True, "stage": "open", "status": "new", "title": "Your time capsule is open", "line": line,
                "action": {"label": "Open it", "path": f"/time-capsule/{unread.id}"}}
    sealed = waiting(db, user.id, now)
    if sealed:
        nxt = sealed[0]
        notes = note_count(db, nxt)
        line = f"Sealed {day_label(sealed_on(nxt), year=False)}. Opens {day_label(nxt.opens_on)}."
        if notes:
            line += f" {plural(notes, 'note')} tucked in so far."
        elif nxt.token and nxt.notes_open:
            line += " Send the link and friends can tuck a note in."
        extra = f" (+{len(sealed) - 1} more)" if len(sealed) > 1 else ""
        return {"show": True, "stage": "sealed", "status": "", "title": wait_words(nxt, now) + extra, "line": line,
                "days_left": days_left(nxt, now), "progress": summary(db, nxt, now)["progress"],
                "action": {"label": "See your capsules", "path": "/time-capsule"}}
    if library_size(db, user) < OFFER_MIN_TITLES:
        return {"show": False}
    today = now.date()
    if today.month == 12 or (today.month == 1 and today.day <= 15):
        title = "Seal a letter for next year"
        line = "Write to yourself about what you're into right now, pick when it opens, and you can't peek until then."
    else:
        title = "Write to your future self"
        line = "A letter, a prediction and three titles you mean to get to. You can't read it until the day you pick."
    return {"show": True, "stage": "start", "status": "", "title": title, "line": line,
            "action": {"label": "Seal a time capsule", "path": "/time-capsule"}}


# ---------------------------------------------------------------- opening-day email and bell

def _link(path: str) -> str:
    from .digest import app_url
    joiner = "&" if "?" in path else "?"
    return f"{app_url()}{path}{joiner}{UTM}"


def build_email(capsule, user, facts: dict, unsubscribe_url: str) -> tuple[str, str, str]:
    """(subject, html, text) for opening day."""
    sealed = day_label(sealed_on(capsule))
    subject = f"Your time capsule from {sealed} is open"
    lines = [f"On {sealed} you wrote something for today and sealed it. It's open now."]
    if facts.get("promises"):
        lines.append(f"You also picked {plural(facts['promises'], 'title')} you meant to get to before it opened. "
                     "Open it to see how you did.")
    if facts.get("notes"):
        lines.append(f"{plural(facts['notes'], 'person', 'people')} tucked a note in while it was sealed.")
    lines.append("Only you can read the letter.")
    page = _link(f"/time-capsule/{capsule.id}")
    paragraph = "".join(f'<p style="color:#2a2118;font-size:15px;line-height:1.6;margin:12px 0">{escape(line)}</p>'
                        for line in lines)
    html = (
        '<html><body style="margin:0;background:#f6efe3;font-family:Georgia,\'Times New Roman\',serif">'
        '<div style="max-width:560px;margin:0 auto;padding:24px">'
        '<div style="background:#3b2a1a;border-radius:14px 14px 0 0;padding:22px 24px;color:#fff">'
        f'<div style="font-size:12px;letter-spacing:2px;color:#e9b872;text-transform:uppercase;font-family:Arial,'
        f'sans-serif">Sealed {escape(sealed)}</div>'
        f'<div style="font-size:24px;font-weight:700;margin-top:6px">{escape(capsule.name)}\'s time capsule</div>'
        '</div><div style="background:#fffaf2;border-radius:0 0 14px 14px;padding:16px 24px 24px">'
        f'{paragraph}'
        f'<p style="margin:22px 0 8px"><a href="{escape(page, quote=True)}" '
        'style="background:#b4432f;color:#fff;padding:12px 22px;border-radius:999px;text-decoration:none;'
        'font-weight:700;font-family:Arial,sans-serif">Open it</a></p>'
        '<p style="color:#7a6a58;font-size:12px;line-height:1.5;margin-top:24px;font-family:Arial,sans-serif">'
        'You get this because you sealed a time capsule on OmniTrackr. Each capsule sends one email, on the day '
        f'it opens. <a href="{escape(unsubscribe_url, quote=True)}" style="color:#9a3b28">Unsubscribe from product '
        'updates</a>.</p></div></div></body></html>')
    text = "\n".join([f"Hi {user.username},", ""] + lines + ["", f"Open it: {page}", "",
                     f"Unsubscribe from product updates: {unsubscribe_url}"])
    return subject[:150], html, text


def allowance(db: Session, now: datetime) -> int:
    from .announcements import shared_cap
    since = now - timedelta(hours=24)
    sent_mine = db.query(func.count(models.EmailCampaignSend.id)).filter(
        models.EmailCampaignSend.campaign_key.like(f"{SEND_PREFIX}%"),
        models.EmailCampaignSend.sent_at >= since).scalar() or 0
    sent_campaign = db.query(func.count(models.EmailCampaignSend.id)).filter(
        models.EmailCampaignSend.sent_at >= since).scalar() or 0
    sent_digest = db.query(func.count(models.EmailDigestSubscription.id)).filter(
        models.EmailDigestSubscription.last_sent_at >= since).scalar() or 0
    return max(0, min(daily_limit() - sent_mine, shared_cap() - sent_campaign - sent_digest, PER_RUN_LIMIT))


def _opted_out(db: Session, user_id: int) -> bool:
    return db.query(models.EmailOptOut.id).filter(models.EmailOptOut.user_id == user_id).first() is not None


async def _send(to: str, subject: str, html: str, unsubscribe_url: str) -> None:
    from .digest import _send as send_mail
    await send_mail(to, subject, html, unsubscribe_url)


async def run_once(session_factory, now: Optional[datetime] = None, sender=_send) -> dict:
    """Ring the bell for capsules that opened, and send each one's opening-day email once."""
    from .digest import mail_configured
    now = now or _now()
    result = {"opened": 0, "sent": 0, "failed": 0, "limited": False}
    mail_ok = emails_enabled() and (mail_configured() or sender is not _send)
    db = session_factory()
    try:
        due = (db.query(models.TimeCapsule).filter(models.TimeCapsule.opens_at <= now,
                                                   models.TimeCapsule.told_at.is_(None))
               .order_by(models.TimeCapsule.opens_at).limit(500).all())
        to_email = []
        for capsule in due:
            owner = db.get(models.User, capsule.user_id)
            capsule.told_at = now
            if owner is None or not owner.is_active:
                db.commit()
                continue
            if capsule.read_at is None:
                _notify(db, owner.id, "capsule_open",
                        f"Your time capsule from {day_label(sealed_on(capsule))} is open. Go and read it.",
                        f"/time-capsule/{capsule.id}")
            # Saved one at a time so a later failure can't take an earlier bell note back with it.
            db.commit()
            result["opened"] += 1
            if now - capsule.opens_at <= EMAIL_WITHIN and capsule.read_at is None:
                to_email.append(capsule.id)
        if not mail_ok:
            return result
        from .announcements import unsubscribe_token
        from .digest import app_url
        from .email_quota import lock_email_budget
        for capsule_id in to_email:
            if result["sent"] + result["failed"] >= PER_RUN_LIMIT:
                result["limited"] = True
                break
            capsule = db.get(models.TimeCapsule, capsule_id)
            user = db.get(models.User, capsule.user_id) if capsule is not None else None
            if capsule is None or user is None or not user.is_active or not user.is_verified or not user.email \
                    or _opted_out(db, user.id):
                continue
            key = f"{SEND_PREFIX}{capsule.id}-open"
            if db.query(models.EmailCampaignSend.id).filter_by(campaign_key=key, user_id=user.id).first() is not None:
                continue
            lock_email_budget(db)
            if allowance(db, now) <= 0:
                db.rollback()
                result["limited"] = True
                break
            db.add(models.EmailCampaignSend(campaign_key=key, user_id=user.id, status="sent", sent_at=now))
            capsule.emailed_at = now
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                continue
            try:
                unsubscribe_url = f"{app_url()}/email/updates/unsubscribe?token={unsubscribe_token(user.id)}"
                facts = {"promises": len(promises_of(capsule)), "notes": note_count(db, capsule)}
                subject, html, _text = build_email(capsule, user, facts, unsubscribe_url)
                await sender(user.email, subject, html, unsubscribe_url)
                result["sent"] += 1
                count("capsule_email_sent")
            except Exception as error:  # one bad address must not stop the rest
                print(f"Time capsule email to user {user.id} failed: {error}")
                result["failed"] += 1
        return result
    finally:
        db.close()


async def time_capsule_loop(app) -> None:
    """Background task started with the app; never raises."""
    from .database import SessionLocal
    await asyncio.sleep(FIRST_CHECK_DELAY_SECONDS)
    while True:
        try:
            result = await run_once(SessionLocal)
            if result["opened"] or result["sent"] or result["failed"]:
                print(f"Time capsule: {result}")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Time capsule check failed: {error}")
        await asyncio.sleep(CHECK_EVERY_SECONDS)
