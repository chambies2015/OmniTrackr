"""Winter quests (Dec 2026): three small quests every Monday from December 28 to February 28.

December has the advent calendar and bingo; January had nothing that changed from one week to the
next. Each Monday a member gets three quests in their own time zone: an easy one (one stamp), a
middle one (two) and a stretch (three), plus two more for doing all three. Like bingo, nothing is
ticked by hand: quests fill in from what the member already logs (days with anything logged,
titles added, saved places moved, notes, finishes, ratings, recommendations to friends).

Stamps add up along a trail with five markers, and the season's total feeds the Trailblazer badge.
One quest a week can be swapped for another of the same size. A missed week loses nothing already
earned; next Monday brings three new quests.

Stored: one ``winter_trails`` row per member per season (time zone, Monday reminder switches, the
stamp total) and one ``winter_trail_weeks`` row per member-week (the three keys, what is done, the
stamps). Done quests only ever stay done. A past week the member never opened is counted the next
time they do, so logging without looking still earns stamps. Nothing in the library changes.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from typing import Optional

from sqlalchemy import func, literal, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models

BASE_PATH = "/winter-quests"
# season -> first Monday, number of weeks, first day the home card teases it, last day the card shows.
SEASONS = {
    2027: {"start": date(2026, 12, 28), "weeks": 9, "teaser": date(2026, 12, 18), "card_until": date(2027, 3, 7),
           "page_from": date(2026, 12, 5)},
}
# The week's name and one line about it, in order.
WEEKS = {
    2027: (
        ("The week between", "Nobody knows what day it is. Good week to finish something."),
        ("Back to it", "The first full week of the year. Start small."),
        ("Deep cold", "Mid-January. Blankets out, list open."),
        ("Long nights", "Still dark by five in a lot of places. Use it."),
        ("Last of January", "January's nearly done. So is that thing you started in December, maybe."),
        ("Groundhog week", "February 2. Six more weeks of winter, or a few more episodes."),
        ("Snowed in", "Pretend you're snowed in even if you aren't."),
        ("Thaw", "The days are getting longer. The list isn't getting shorter."),
        ("Last snow", "The final week. Every stamp still counts toward the summit."),
    ),
}
MARKERS = (
    (1, "Trailhead", "Your first stamp."),
    (10, "The frozen lake", "Ten stamps in."),
    (22, "Pine ridge", "Halfway up."),
    (36, "The lookout", "You can see the top from here."),
    (52, "The summit", "The top of the winter trail."),
)
SWEEP_BONUS = 2
TIER_STAMPS = {1: 1, 2: 2, 3: 3}
# A week is counted one last time this long after it ends in the member's time zone (a finish saved just
# before midnight can take a moment to arrive).
SETTLE = timedelta(hours=1)
MIN_TITLES = 1
REMIND_WEEKDAY = 0      # Monday
REMIND_HOUR = 9         # local morning
LATE = timedelta(hours=6)
CHECK_EVERY_SECONDS = 900
FIRST_CHECK_DELAY_SECONDS = 540
PER_RUN_LIMIT = 25
SEND_PREFIX = "winter-quests-"
PUSH_KIND = "winter_quests"
UTM = "utm_source=email&utm_campaign=winter-quests"
WORDS = 50
OLD_BEFORE = 1990

# key -> tier, label, hint, measure, target. Labels are what the card shows; hints say what counts.
QUESTS = {
    "days2": (1, "Log something on two days", "A finish, a rating, an episode, a page count, a new title: anything you log counts for the day.", "days", 2),
    "add2": (1, "Add two titles to your list", "Anything you want to get to this year. Imports count too.", "adds", 2),
    "progress": (1, "Move a saved place forward", "Mark an episode watched or update the page, chapter or hour you're on.", "progress", 1),
    "note": (1, "Leave a note", "A note on an episode, a journal entry, or a line on the finish screen.", "notes", 1),
    "finish1": (2, "Finish one thing", "A film, a season, a book, an album, a game. Anything you mark done this week.", "finishes", 1),
    "days4": (2, "Log something on four days", "Four different days this week with anything logged.", "days", 4),
    "reflect": (2, "Rate something you finish", "Give a finish a score or a few words on the finish screen.", "reflected", 1),
    "waiting": (2, "Finish something from your list", "It has to have been on your list before this week started.", "waiting", 1),
    "recommend": (2, "Recommend something to a friend", "Send a title to a friend from its page or your library.", "recommend", 1),
    "finish2": (3, "Finish two things", "Two different titles marked done this week.", "finishes", 2),
    "formats": (3, "Finish things in two formats", "Say a film and a book, or an album and a show.", "formats", 2),
    "days6": (3, "Log something on six days", "Six of the seven days. One quiet day is allowed.", "days", 6),
    "words": (3, "Write 50 words about a finish", "Your review, finish-screen notes and journal notes for one title are added together.", "words", 1),
    "old": (3, "Finish something from before 1990", "Anything released in 1989 or earlier.", "old", 1),
}
TIERS = {tier: tuple(key for key, value in QUESTS.items() if value[0] == tier) for tier in (1, 2, 3)}
NEEDS_FRIEND = {"recommend"}

COUNTERS = {
    "seen": "Saw their winter quests",
    "swapped": "Swapped a quest",
    "quest_done": "Quests done",
    "sweep": "Weeks with all three quests done",
    "remind_email": "Turned on the Monday email",
    "remind_push": "Turned on the Monday notification",
    "remind_off": "Turned a Monday reminder off",
    "sent": "Monday emails sent",
    "push_sent": "Monday notifications sent",
    "dropped": "Monday reminders dropped (late, or email no longer possible)",
    "hidden": "Hid the card",
}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def count(key: str, amount: int = 1) -> bool:
    """Add to a "winterquests" counter for today. Never raises."""
    if key not in COUNTERS or amount <= 0:
        return False
    try:
        from .site_traffic import RECORDER
        if not RECORDER.enabled:
            return False
        day = datetime.now(timezone.utc).date()
        with RECORDER._lock:
            RECORDER._pending[(day, "winterquests", key)] += amount
            RECORDER._events += 1
        return True
    except Exception:
        return False


def daily_limit() -> int:
    try:
        return max(0, int(os.getenv("WINTER_QUESTS_DAILY_LIMIT", "40")))
    except ValueError:
        return 40


def emails_enabled() -> bool:
    if os.getenv("WINTER_QUESTS_EMAILS", "").strip().lower() in ("off", "0", "false", "no"):
        return False
    return os.getenv("TESTING", "").lower() != "true"


# ---------------------------------------------------------------- the season and its weeks

def clamp_tz(value) -> int:
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return 0
    return max(-14 * 60, min(14 * 60, minutes))


def local_today(now: datetime, tz: int) -> date:
    return (now + timedelta(minutes=tz)).date()


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_bounds(week_start: date, tz: int) -> tuple[datetime, datetime]:
    start = datetime.combine(week_start, time()) - timedelta(minutes=tz)
    return start, start + timedelta(days=7)


def season_weeks(season: int) -> list[date]:
    info = SEASONS[season]
    return [info["start"] + timedelta(days=7 * index) for index in range(info["weeks"])]


def season_end(season: int) -> date:
    """The last Sunday of the season."""
    return season_weeks(season)[-1] + timedelta(days=6)


def season_for(day: date) -> Optional[int]:
    """The season whose card shows on ``day`` (teaser through the look back)."""
    for season, info in SEASONS.items():
        if info["teaser"] <= day <= info["card_until"]:
            return season
    return None


def page_season(day: date) -> Optional[int]:
    """The season the explainer page is about: the newest one announced. It stays up afterwards as a record
    (the changelog links to it)."""
    started = [season for season, info in SEASONS.items() if info.get("page_from", info["teaser"]) <= day]
    return max(started) if started else None


def phase(season: int, day: date) -> str:
    """"soon" before the first Monday, "on" during the weeks, "over" after the last Sunday."""
    if day < SEASONS[season]["start"]:
        return "soon"
    if day > season_end(season):
        return "over"
    return "on"


def week_number(season: int, week_start: date) -> int:
    """1 for the first week; 0 when the date isn't one of the season's Mondays."""
    weeks = season_weeks(season)
    return weeks.index(week_start) + 1 if week_start in weeks else 0


def week_name(season: int, number: int) -> tuple[str, str]:
    names = WEEKS.get(season) or ()
    return names[number - 1] if 0 < number <= len(names) else (f"Week {number}", "")


def max_stamps(season: int) -> int:
    return SEASONS[season]["weeks"] * (sum(TIER_STAMPS.values()) + SWEEP_BONUS)


def marker_for(stamps: int) -> Optional[dict]:
    reached = [marker for marker in MARKERS if stamps >= marker[0]]
    if not reached:
        return None
    at, name, line = reached[-1]
    return {"at": at, "name": name, "line": line}


def next_marker(stamps: int) -> Optional[dict]:
    for at, name, line in MARKERS:
        if stamps < at:
            return {"at": at, "name": name, "line": line, "left": at - stamps}
    return None


# ---------------------------------------------------------------- which quests

def _seed(user_id: int, season: int) -> int:
    digest = hashlib.sha256(f"winter-quests:{season}:{user_id}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _eligible(tier: int, has_friend: bool) -> tuple[str, ...]:
    return tuple(key for key in TIERS[tier] if has_friend or key not in NEEDS_FRIEND)


def pick(user_id: int, season: int, number: int, has_friend: bool) -> list[str]:
    """The week's three quests, one per tier. The same member and week always get the same three, and
    one week's quest is never the next week's (the index steps on by one each week)."""
    seed = _seed(user_id, season)
    chosen = []
    for tier in (1, 2, 3):
        pool = _eligible(tier, has_friend)
        chosen.append(pool[(seed // (tier * 7) + number) % len(pool)])
    return chosen


def swap_choice(keys: list[str], position: int, has_friend: bool) -> Optional[str]:
    """The quest that replaces the one at ``position``: the next of the same size not already on the card."""
    if not 0 <= position < len(keys) or keys[position] not in QUESTS:
        return None
    tier = QUESTS[keys[position]][0]
    pool = _eligible(tier, has_friend)
    if keys[position] not in pool:
        return pool[0] if pool and pool[0] not in keys else None
    start = pool.index(keys[position])
    for step in range(1, len(pool)):
        candidate = pool[(start + step) % len(pool)]
        if candidate not in keys:
            return candidate
    return None


def stamps_for(keys: list[str], mask: int) -> int:
    total = sum(TIER_STAMPS[QUESTS[key][0]] for index, key in enumerate(keys) if key in QUESTS and (mask >> index) & 1)
    if keys and all((mask >> index) & 1 for index in range(len(keys))):
        total += SWEEP_BONUS
    return total


# ---------------------------------------------------------------- what the member logged

def _has_friend(db: Session, user_id: int) -> bool:
    friendship = models.Friendship
    return db.query(friendship.id).filter(
        (friendship.user1_id == user_id) | (friendship.user2_id == user_id)).first() is not None


def _library_size(db: Session, user_id: int) -> int:
    from .your_week import _library
    total = 0
    for model in _library().values():
        total += db.query(func.count(model.id)).filter(model.user_id == user_id).scalar() or 0
        if total >= MIN_TITLES:
            break
    return int(total)


def _adds(db: Session, user_id: int, start: datetime, end: datetime) -> int:
    from .your_week import _library
    parts = [select(literal(1).label("one")).where(model.user_id == user_id, model.added_at >= start, model.added_at < end)
             for model in _library().values()]
    return len(db.execute(union_all(*parts)).all())


def _progress(db: Session, user_id: int, start: datetime, end: datetime) -> int:
    mark, point = models.ProgressMark, models.ProgressCheckpoint
    marks = db.query(func.count(mark.id)).filter(mark.user_id == user_id, mark.at >= start, mark.at < end).scalar() or 0
    points = db.query(func.count(point.id)).filter(point.user_id == user_id, point.unit.isnot(None),
                                                   point.updated_at >= start, point.updated_at < end).scalar() or 0
    return int(marks) + int(points)


def _notes(db: Session, user_id: int, start: datetime, end: datetime) -> int:
    note, entry, moment = models.EpisodeNote, models.ActivityEntry, models.CompletionMoment
    found = db.query(func.count(note.id)).filter(
        note.user_id == user_id, note.updated_at >= start, note.updated_at < end).scalar() or 0
    found += db.query(func.count(entry.id)).filter(
        entry.user_id == user_id, entry.occurred_at >= start, entry.occurred_at < end,
        func.length(func.trim(func.coalesce(entry.note, ""))) > 0).scalar() or 0
    found += db.query(func.count(moment.id)).filter(
        moment.user_id == user_id, moment.completed_at >= start, moment.completed_at < end,
        func.length(func.trim(func.coalesce(moment.takeaway, ""))) > 0).scalar() or 0
    return int(found)


def _waiting(db: Session, user_id: int, start: datetime, finishes: list[dict]) -> int:
    from . import title_pages
    wanted: dict[str, set[int]] = {}
    for finish in finishes:
        kind = title_pages.LIBRARY_TO_KIND.get(finish["category"])
        if kind is not None and finish["item_id"] is not None:
            wanted.setdefault(kind, set()).add(finish["item_id"])
    total = 0
    for kind, ids in wanted.items():
        model = title_pages.KINDS[kind][0]
        total += db.query(func.count(model.id)).filter(
            model.user_id == user_id, model.id.in_(sorted(ids)),
            (model.added_at.is_(None)) | (model.added_at < start)).scalar() or 0
    return int(total)


def measure(db: Session, user_id: int, week_start: date, tz: int, keys: list[str]) -> dict[str, int]:
    """{quest key: count so far} for the week, reading only what those quests need."""
    from . import challenges, title_pages
    from .your_week import _stamps
    start, end = week_bounds(week_start, tz)
    kinds = {QUESTS[key][3] for key in keys if key in QUESTS}
    found: dict[str, int] = {}
    if "days" in kinds:
        shift = timedelta(minutes=tz)
        found["days"] = len({(stamp + shift).date() for stamp in _stamps(db, user_id, start, end)})
    if "adds" in kinds:
        found["adds"] = _adds(db, user_id, start, end)
    if "progress" in kinds:
        found["progress"] = _progress(db, user_id, start, end)
    if "notes" in kinds:
        found["notes"] = _notes(db, user_id, start, end)
    if "recommend" in kinds:
        found["recommend"] = db.query(func.count(models.FriendRecommendation.id)).filter(
            models.FriendRecommendation.sender_id == user_id,
            models.FriendRecommendation.created_at >= start, models.FriendRecommendation.created_at < end).scalar() or 0
    if kinds & {"finishes", "reflected", "formats", "waiting", "words", "old"}:
        finishes = challenges._finishes(db, user_id, f"{week_start.year}-{week_start.month:02d}", window=(start, end))
        found["finishes"] = len(finishes)
        found["reflected"] = sum(1 for finish in finishes if finish["reflected"])
        found["formats"] = len({finish["category"] for finish in finishes})
        if "waiting" in kinds:
            found["waiting"] = _waiting(db, user_id, start, finishes) if finishes else 0
        if "words" in kinds:
            found["words"] = challenges.report_progress(
                finishes, challenges._reviews(db, user_id, finishes), words=WORDS, target=1)["count"] if finishes else 0
        if "old" in kinds:
            years = challenges._release_years(db, finishes) if finishes else {}
            found["old"] = sum(1 for finish in finishes
                               if (year := years.get((title_pages.LIBRARY_TO_KIND.get(finish["category"]), finish["item_id"])))
                               and year < OLD_BEFORE)
    return {key: int(found.get(QUESTS[key][3], 0)) for key in keys if key in QUESTS}


def done_mask(keys: list[str], counts: dict[str, int]) -> int:
    mask = 0
    for index, key in enumerate(keys):
        if key in QUESTS and counts.get(key, 0) >= QUESTS[key][4]:
            mask |= 1 << index
    return mask


# ---------------------------------------------------------------- saved trail

def get_trail(db: Session, user_id: int, season: int) -> Optional[models.WinterTrail]:
    return db.query(models.WinterTrail).filter(models.WinterTrail.user_id == user_id,
                                               models.WinterTrail.season == season).first()


def ensure_trail(db: Session, user_id: int, season: int, tz: Optional[int] = None) -> models.WinterTrail:
    trail = get_trail(db, user_id, season)
    if trail is not None:
        if tz is not None and clamp_tz(tz) != trail.tz_minutes:
            trail.tz_minutes = clamp_tz(tz)
            if trail.next_remind_at is not None:
                trail.next_remind_at = next_remind_at(season, _now(), trail.tz_minutes)
            db.commit()
        return trail
    trail = models.WinterTrail(user_id=user_id, season=season, tz_minutes=clamp_tz(tz or 0))
    db.add(trail)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        trail = get_trail(db, user_id, season)
    return trail


def _weeks(db: Session, user_id: int, season: int) -> dict[date, models.WinterTrailWeek]:
    rows = db.query(models.WinterTrailWeek).filter(models.WinterTrailWeek.user_id == user_id,
                                                   models.WinterTrailWeek.season == season).all()
    return {row.week_start: row for row in rows}


def keys_of(row: models.WinterTrailWeek) -> list[str]:
    return [key for key in (row.quests or "").split(",") if key]


def sync(db: Session, user_id: int, trail: models.WinterTrail, now: datetime,
         measured: Optional[dict] = None) -> dict[date, models.WinterTrailWeek]:
    """Count every season week up to this one that isn't settled yet; make rows for weeks never opened.

    ``measured`` (optional) gets {week_start: counts} for each week counted, so the card can show "1 of 2"
    without reading the same week twice."""
    season = trail.season
    today = local_today(now, trail.tz_minutes)
    rows = _weeks(db, user_id, season)
    friend: Optional[bool] = None
    changed = False
    for week_start in season_weeks(season):
        if week_start > today:
            break
        row = rows.get(week_start)
        if row is not None and row.settled:
            continue
        if row is None:
            if friend is None:
                friend = _has_friend(db, user_id)
            row = models.WinterTrailWeek(user_id=user_id, season=season, week_start=week_start,
                                         quests=",".join(pick(user_id, season, week_number(season, week_start), friend)),
                                         done_mask=0, seen_mask=0, stamps=0)
            db.add(row)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                rows = _weeks(db, user_id, season)
                row = rows.get(week_start)
                if row is None or row.settled:
                    continue
            rows[week_start] = row
        keys = keys_of(row)
        counts = measure(db, user_id, week_start, trail.tz_minutes, keys)
        if measured is not None:
            measured[week_start] = counts
        mask = (row.done_mask or 0) | done_mask(keys, counts)
        if mask != (row.done_mask or 0):
            newly = bin(mask & ~(row.done_mask or 0)).count("1")
            row.done_mask = mask
            row.stamps = stamps_for(keys, mask)
            count("quest_done", newly)
            if mask == (1 << len(keys)) - 1:
                count("sweep")
            changed = True
        _, end = week_bounds(week_start, trail.tz_minutes)
        if now >= end + SETTLE:
            row.settled = True
            changed = True
    total = sum(int(row.stamps or 0) for row in rows.values())
    if total != (trail.stamps or 0):
        trail.stamps = total
        changed = True
    if changed:
        db.commit()
    return rows


def most_stamps(db: Session, user_id: int) -> int:
    """The best season total, for the Trailblazer badge."""
    best = db.query(func.max(models.WinterTrail.stamps)).filter(models.WinterTrail.user_id == user_id).scalar()
    return int(best or 0)


# ---------------------------------------------------------------- what the card and page show

def _quest_rows(row: models.WinterTrailWeek, counts: Optional[dict[str, int]] = None) -> list[dict]:
    keys = keys_of(row)
    items = []
    for index, key in enumerate(keys):
        if key not in QUESTS:
            continue
        tier, label, hint, _kind, target = QUESTS[key]
        done = bool((row.done_mask >> index) & 1)
        have = target if done else min(target, int((counts or {}).get(key, 0)))
        items.append({"key": key, "position": index, "tier": tier, "stamps": TIER_STAMPS[tier], "label": label,
                      "hint": hint, "target": target, "count": have, "done": done,
                      "new": done and not ((row.seen_mask or 0) >> index) & 1})
    return items


def _day_label(day: date) -> str:
    return day.strftime("%A, %B %d").replace(" 0", " ")


def build(db: Session, user: models.User, tz: Optional[int] = None, now: Optional[datetime] = None,
          full: bool = False) -> dict:
    """The member's quests: {"show": False} outside the season or for an empty library."""
    now = now or _now()
    zone = clamp_tz(tz) if tz is not None else None
    day = local_today(now, zone or 0)
    season = season_for(day)
    if season is None:
        return {"show": False}
    if _library_size(db, user.id) < MIN_TITLES:
        return {"show": False}
    trail = ensure_trail(db, user.id, season, zone)
    day = local_today(now, trail.tz_minutes)
    if season_for(day) is None:
        return {"show": False}
    stage = phase(season, day)
    data = {
        "show": trail.hidden_at is None or full, "season": season, "phase": stage, "hidden": trail.hidden_at is not None,
        "starts": _day_label(SEASONS[season]["start"]), "ends": _day_label(season_end(season)),
        "weeks": SEASONS[season]["weeks"], "max_stamps": max_stamps(season),
        "remind": {"email": bool(trail.remind_email), "push": bool(trail.remind_push)},
        "markers": [{"at": at, "name": name, "line": line} for at, name, line in MARKERS],
        "path": BASE_PATH,
    }
    if stage == "soon":
        data.update(stamps=0, status="soon", trail=[], marker=None, next_marker=next_marker(0),
                    line=f"Three small quests every Monday, starting {_day_label(SEASONS[season]['start'])}. "
                         "They fill in from what you log.")
        return data
    measured: dict[date, dict[str, int]] = {}
    rows = sync(db, user.id, trail, now, measured)
    this_monday = monday_of(day)
    trail_rows = []
    for week_start in season_weeks(season):
        number = week_number(season, week_start)
        row = rows.get(week_start)
        trail_rows.append({"number": number, "name": week_name(season, number)[0], "monday": week_start.isoformat(),
                           "stamps": int(row.stamps or 0) if row else 0,
                           "done": bin(row.done_mask or 0).count("1") if row else 0,
                           "current": week_start == this_monday and stage == "on",
                           "future": week_start > this_monday})
    stamps = int(trail.stamps or 0)
    data.update(stamps=stamps, trail=trail_rows, marker=marker_for(stamps), next_marker=next_marker(stamps))
    if stage == "over":
        data["status"] = "over"
        data["line"] = (f"The winter trail is over. You collected {stamps} of {max_stamps(season)} stamps"
                        + (f" and reached {marker_for(stamps)['name'].lower()}." if marker_for(stamps) else "."))
        if full:
            data["history"] = _history(rows, season)
        return data
    row = rows.get(this_monday)
    number = week_number(season, this_monday)
    keys = keys_of(row) if row else []
    counts = measured.get(this_monday)
    if counts is None:
        counts = measure(db, user.id, this_monday, trail.tz_minutes, keys) if row else {}
    quests = _quest_rows(row, counts) if row else []
    done = sum(1 for quest in quests if quest["done"])
    name, blurb = week_name(season, number)
    days_left = (this_monday + timedelta(days=6) - day).days
    data.update({
        "status": "swept" if quests and done == len(quests) else ("new" if any(quest["new"] for quest in quests) else "on"),
        "week": {"number": number, "name": name, "line": blurb, "monday": this_monday.isoformat(),
                 "days_left": days_left, "stamps": int(row.stamps or 0) if row else 0},
        "quests": quests,
        "done": done,
        # A week already settled (a time zone change put the member back in last week) can't take a swap:
        # settled weeks are never counted again, so the new quest could never fill in.
        "can_swap": bool(row) and not row.swapped and not row.settled and any(not quest["done"] for quest in quests),
        "bonus": SWEEP_BONUS,
    })
    if done == len(quests) and quests:
        data["line"] = f"All three done this week, plus {SWEEP_BONUS} bonus stamps. New quests on Monday."
    else:
        left = "today is the last day" if days_left == 0 else (
            "1 day left" if days_left == 1 else f"{days_left} days left")
        data["line"] = f"Week {number} of {SEASONS[season]['weeks']}: {done} of 3 done, {left}."
    if full:
        data["history"] = _history(rows, season, skip=this_monday)
    return data


def _history(rows: dict[date, models.WinterTrailWeek], season: int, skip: Optional[date] = None) -> list[dict]:
    history = []
    for week_start in sorted(rows, reverse=True):
        if week_start == skip:
            continue
        row = rows[week_start]
        number = week_number(season, week_start)
        history.append({"number": number, "name": week_name(season, number)[0], "stamps": int(row.stamps or 0),
                        "quests": [{"label": quest["label"], "done": quest["done"], "stamps": quest["stamps"]}
                                   for quest in _quest_rows(row)]})
    return history


def _current_row(db: Session, user: models.User, season: int, trail: models.WinterTrail,
                 now: datetime) -> Optional[models.WinterTrailWeek]:
    day = local_today(now, trail.tz_minutes)
    if phase(season, day) != "on":
        return None
    rows = sync(db, user.id, trail, now)
    return rows.get(monday_of(day))


def _active_trail(db: Session, user: models.User, now: datetime) -> Optional[models.WinterTrail]:
    for hours in (0, 14, -14):
        season = season_for((now + timedelta(hours=hours)).date())
        if season is not None:
            trail = get_trail(db, user.id, season)
            if trail is not None:
                return trail
    return None


def swap(db: Session, user: models.User, position: int, now: Optional[datetime] = None) -> Optional[str]:
    """Swap one quest that isn't done yet, once a week. Returns the new key, or None when it can't."""
    now = now or _now()
    trail = _active_trail(db, user, now)
    if trail is None:
        return None
    row = _current_row(db, user, trail.season, trail, now)
    if row is None or row.swapped or row.settled:
        return None
    keys = keys_of(row)
    if not 0 <= position < len(keys) or (row.done_mask >> position) & 1:
        return None
    replacement = swap_choice(keys, position, _has_friend(db, user.id))
    if replacement is None:
        return None
    keys[position] = replacement
    claimed = db.query(models.WinterTrailWeek).filter(
        models.WinterTrailWeek.id == row.id, models.WinterTrailWeek.swapped.is_(False),
        models.WinterTrailWeek.settled.is_(False),
    ).update({"quests": ",".join(keys), "swapped": True}, synchronize_session=False)
    db.commit()
    if not claimed:
        return None
    count("swapped")
    db.refresh(row)
    sync(db, user.id, trail, now)
    return replacement


def mark_seen(db: Session, user: models.User, now: Optional[datetime] = None) -> bool:
    now = now or _now()
    trail = _active_trail(db, user, now)
    if trail is None:
        return False
    row = _current_row(db, user, trail.season, trail, now)
    if row is None or (row.seen_mask or 0) == (row.done_mask or 0):
        return False
    row.seen_mask = row.done_mask
    db.commit()
    return True


def set_hidden(db: Session, user: models.User, hidden: bool, now: Optional[datetime] = None) -> bool:
    now = now or _now()
    trail = _active_trail(db, user, now)
    if trail is None:
        return False
    trail.hidden_at = now if hidden else None
    db.commit()
    if hidden:
        count("hidden")
    return True


def next_remind_at(season: int, now: datetime, tz: int) -> Optional[datetime]:
    """The next season Monday at 9 am in the member's time zone, as UTC, strictly after ``now``."""
    for week_start in season_weeks(season):
        when = datetime.combine(week_start, time(REMIND_HOUR)) - timedelta(minutes=tz)
        if when > now:
            return when
    return None


def set_reminder(db: Session, user: models.User, email: Optional[bool], push: Optional[bool],
                 tz: Optional[int] = None, now: Optional[datetime] = None) -> Optional[dict]:
    now = now or _now()
    zone = clamp_tz(tz) if tz is not None else None
    season = season_for(local_today(now, zone or 0))
    if season is None:
        return None
    trail = ensure_trail(db, user.id, season, zone)
    # After the last Sunday there is no Monday left to remind about; turning a reminder off still works.
    if phase(season, local_today(now, trail.tz_minutes)) == "over" and (email or push):
        return None
    if email is not None and bool(email) != trail.remind_email:
        trail.remind_email = bool(email)
        count("remind_email" if email else "remind_off")
    if push is not None and bool(push) != trail.remind_push:
        trail.remind_push = bool(push)
        count("remind_push" if push else "remind_off")
    trail.next_remind_at = next_remind_at(season, now, trail.tz_minutes) \
        if (trail.remind_email or trail.remind_push) else None
    db.commit()
    return {"email": trail.remind_email, "push": trail.remind_push}


# ---------------------------------------------------------------- Monday reminders

def _link(path: str) -> str:
    from .digest import app_url
    joiner = "&" if "?" in path else "?"
    return f"{app_url()}{path}{joiner}{UTM}"


def push_message(number: int, labels: list[str]) -> str:
    return f"Week {number} of winter quests is up: " + ", ".join(label[:1].lower() + label[1:] for label in labels) + "."


def build_email(username: str, season: int, number: int, labels: list[tuple[str, int]], stamps: int,
                unsubscribe_url: str) -> tuple[str, str, str]:
    """Subject, HTML and plain text for one member's Monday email."""
    name, blurb = week_name(season, number)
    subject = f"Week {number} of winter quests: {name}"
    page = _link(BASE_PATH)
    ahead = next_marker(stamps)
    where = (f"You have {stamps} stamps. {ahead['left']} more gets you to {ahead['name'].lower()}."
             if ahead and stamps else ("Your first stamp is one quest away." if ahead else
                                       f"You have {stamps} stamps and you're at the summit."))
    rows = "".join(
        f'<tr><td style="padding:10px 0;border-top:1px solid #dbe7f3;font-size:15px;color:#0f2740">{escape(label)}</td>'
        f'<td style="padding:10px 0;border-top:1px solid #dbe7f3;text-align:right;font-size:13px;color:#3f6587;white-space:nowrap">'
        f'{amount} stamp{"s" if amount != 1 else ""}</td></tr>'
        for label, amount in labels)
    html = (
        '<div style="background:#eef5fb;padding:24px 0;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif">'
        '<div style="max-width:520px;margin:0 auto;background:#ffffff;border-radius:16px;padding:28px;border:1px solid #dbe7f3">'
        f'<p style="margin:0 0 6px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#3f6587">Winter quests · week {number}</p>'
        f'<h1 style="margin:0 0 8px;font-size:24px;color:#0f2740">{escape(name)}</h1>'
        f'<p style="margin:0 0 18px;color:#36506a;font-size:15px">Hi {escape(username)}. {escape(blurb)}</p>'
        f'<table role="presentation" style="width:100%;border-collapse:collapse">{rows}</table>'
        f'<p style="margin:16px 0 20px;color:#36506a;font-size:14px">Do all three and you get {SWEEP_BONUS} more. {escape(where)}</p>'
        f'<a href="{escape(page)}" style="display:inline-block;background:#1d5f99;color:#ffffff;text-decoration:none;'
        'padding:12px 20px;border-radius:999px;font-weight:600">See my quests</a>'
        '<p style="margin:24px 0 0;color:#6b8199;font-size:12px">You turned on this Monday email on your winter quests. '
        f'Turn it off there, or <a href="{escape(unsubscribe_url)}" style="color:#6b8199">unsubscribe from product updates</a>.</p>'
        '</div></div>')
    text = "\n".join([f"Winter quests, week {number}: {name}", "", f"Hi {username}. {blurb}", "",
                      *[f"- {label} ({amount} stamp{'s' if amount != 1 else ''})" for label, amount in labels], "",
                      f"Do all three and you get {SWEEP_BONUS} more. {where}", "", f"See my quests: {page}", "",
                      f"Unsubscribe from product updates: {unsubscribe_url}"])
    return subject, html, text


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


async def _send(to: str, subject: str, html: str, unsubscribe_url: str) -> None:
    from .digest import _send as send_mail
    await send_mail(to, subject, html, unsubscribe_url)


def _push(db: Session, user_id: int, message: str, now: datetime) -> int:
    from . import web_push
    link = f"{BASE_PATH}?utm_source=push&utm_campaign=winter-quests"
    return int(web_push.deliver(db, [(user_id, PUSH_KIND, message, link)], now=now).get("sent") or 0)


async def send_due(session_factory, now: Optional[datetime] = None, sender=_send, pusher=_push) -> dict:
    """Send the Monday reminders that are due. Each trail moves on to next Monday whatever happens."""
    from .digest import mail_configured
    now = now or _now()
    result = {"sent": 0, "pushed": 0, "dropped": 0, "failed": 0, "limited": False}
    mail_ok = mail_configured() or sender is not _send
    db = session_factory()
    try:
        from .email_quota import lock_email_budget
        trails = db.query(models.WinterTrail).filter(models.WinterTrail.next_remind_at.isnot(None),
                                                     models.WinterTrail.next_remind_at <= now) \
            .order_by(models.WinterTrail.next_remind_at).limit(200).all()
        for trail in trails:
            if result["sent"] + result["failed"] >= PER_RUN_LIMIT:
                result["limited"] = True
                break
            scheduled = trail.next_remind_at
            trail.next_remind_at = next_remind_at(trail.season, max(now, scheduled + timedelta(minutes=1)), trail.tz_minutes)
            user = db.get(models.User, trail.user_id)
            if user is None or not user.is_active or now - scheduled > LATE:
                db.commit()
                count("dropped")
                result["dropped"] += 1
                continue
            rows = sync(db, user.id, trail, now)
            this_monday = monday_of(local_today(scheduled, trail.tz_minutes))
            row = rows.get(this_monday)
            if row is None:
                db.commit()
                continue
            claimed = db.query(models.WinterTrailWeek).filter(
                models.WinterTrailWeek.id == row.id, models.WinterTrailWeek.reminded_at.is_(None),
            ).update({"reminded_at": now}, synchronize_session=False)
            db.commit()
            if not claimed:
                continue
            number = week_number(trail.season, this_monday)
            keys = keys_of(row)
            labels = [(QUESTS[key][1], TIER_STAMPS[QUESTS[key][0]]) for key in keys if key in QUESTS]
            if trail.remind_push:
                try:
                    if pusher(db, user.id, push_message(number, [label for label, _ in labels]), now):
                        result["pushed"] += 1
                        count("push_sent")
                except Exception as error:
                    db.rollback()
                    print(f"Winter quests notification for user {user.id} failed: {error}")
            if not trail.remind_email:
                continue
            from .your_week import _opted_out
            opted_out = _opted_out(db, user.id)
            if not mail_ok or not user.is_verified or opted_out:
                if opted_out:
                    trail.remind_email = False
                    db.commit()
                count("dropped")
                result["dropped"] += 1
                continue
            lock_email_budget(db)
            if allowance(db, now) <= 0:
                db.rollback()
                result["limited"] = True
                count("dropped")
                result["dropped"] += 1
                continue
            from .announcements import unsubscribe_token
            from .digest import app_url
            unsubscribe_url = f"{app_url()}/email/updates/unsubscribe?token={unsubscribe_token(user.id)}"
            subject, html, _text = build_email(user.username, trail.season, number, labels, int(trail.stamps or 0),
                                               unsubscribe_url)
            db.add(models.EmailCampaignSend(campaign_key=f"{SEND_PREFIX}{this_monday.isoformat()}",
                                            user_id=user.id, status="sent", sent_at=now))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                continue
            try:
                await sender(user.email, subject, html, unsubscribe_url)
                result["sent"] += 1
                count("sent")
            except Exception as error:
                print(f"Winter quests email to user {user.id} failed: {error}")
                result["failed"] += 1
        return result
    finally:
        db.close()


async def winter_quests_loop(app) -> None:
    """Background task started with the app; never raises."""
    from .database import SessionLocal
    await asyncio.sleep(FIRST_CHECK_DELAY_SECONDS)
    while True:
        try:
            result = await send_due(SessionLocal)
            if result["sent"] or result["pushed"] or result["failed"]:
                print(f"Winter quests reminders: {result}")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Winter quests reminder check failed: {error}")
        await asyncio.sleep(CHECK_EVERY_SECONDS)


# ---------------------------------------------------------------- Site stats

def stats(db: Session, days: int, now: datetime) -> dict:
    table = models.SiteTrafficDaily
    counts = dict(db.query(table.key, func.sum(table.count)).filter(
        table.kind == "winterquests", table.day >= (now - timedelta(days=days - 1)).date(),
    ).group_by(table.key).all())
    trail, week = models.WinterTrail, models.WinterTrailWeek
    return {
        "counts": {key: int(counts.get(key) or 0) for key in COUNTERS},
        "labels": COUNTERS,
        "members": int(db.query(func.count(trail.id)).scalar() or 0),
        "with_stamps": int(db.query(func.count(trail.id)).filter(trail.stamps > 0).scalar() or 0),
        "email_on": int(db.query(func.count(trail.id)).filter(trail.remind_email.is_(True)).scalar() or 0),
        "push_on": int(db.query(func.count(trail.id)).filter(trail.remind_push.is_(True)).scalar() or 0),
        "sweeps": int(db.query(func.count(week.id)).filter(week.done_mask == 7).scalar() or 0),
    }
