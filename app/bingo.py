"""December bingo (/holidays/bingo): a 5x5 card whose squares fill in from what a member logs in December.

The writing is in bingo_data.py. Everyone plays the same 24 squares around a free centre; each card
shuffles them from its own seed, so lines differ from friend to friend. Nothing is ticked by hand:
every square is counted from rows the member already has (finishes, journal entries, ratings and
notes, library adds, advent doors, the 2027 pledge, a top nine, an awards ballot, recommendations
sent). Finishes count for the calendar month in UTC, like the monthly challenge; the two squares
about days go by the member's own time zone, which the browser sends.

What is stored is one new row per member per year (``BingoCard``): the seed, the time zone, whether
friends may see the card, an optional share token, and the last answer (filled squares and lines) so
friends' boards and the shared card never recount someone else's library. Nothing else changes.

Before December 1 the page and API are 404s except for site admins, who get a noindex preview.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import unicodedata
from collections import Counter
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import challenges, models, title_pages
from .bingo_data import EDITIONS

BASE_PATH = "/holidays/bingo"
SITE_URL = os.getenv("SITE_URL", "https://omnitrackr.xyz").rstrip("/")
SIZE = 5
CELLS = SIZE * SIZE
FREE = CELLS // 2
FREE_KEY = "free"
FULL_MASK = (1 << CELLS) - 1
# Rows, then columns, then the two diagonals: twelve lines.
LINES: tuple[tuple[int, ...], ...] = (
    *(tuple(row * SIZE + col for col in range(SIZE)) for row in range(SIZE)),
    *(tuple(row * SIZE + col for row in range(SIZE)) for col in range(SIZE)),
    tuple(index * SIZE + index for index in range(SIZE)),
    tuple(index * SIZE + (SIZE - 1 - index) for index in range(SIZE)),
)
# The home card keeps showing a started card into January, as a look back at how December went.
HOME_UNTIL = (1, 7)
# December ends at midnight UTC (finishes count in UTC, like the monthly challenge), but the two day squares
# follow the member's own clock, and the last time zone leaves December 14 hours after UTC does. A card is
# counted one last time after that and then stays as it ended (Nov 29 2026 sweep: a 2027 pledge or a top nine
# made in January used to fill squares, and tell friends about a "first line", long after December).
SETTLE = timedelta(hours=14)
# A square that needs more than its count shows: "double" counts the most finishes inside 24 hours.
NEEDS = {"double": 2}
STRETCH_UNDER = 3
OLD_BEFORE = 1990
# Friends told about a first line or a full house, at most.
NOTIFY_FRIENDS = 25
FRIENDS_SHOWN = 12
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,32}")
FORMAT_WORDS = {
    "movies": "films", "tv-shows": "TV", "anime": "anime", "video-games": "games", "music": "albums",
    "books": "books", "manga": "manga", "podcasts": "podcasts", "audiobooks": "audiobooks",
}
HOLIDAY_WORDS = re.compile(
    r"\b(?:christmas|xmas|x-mas|santa|claus|noel|nutcracker|grinch|scrooge|krampus|mistletoe|reindeer|yule|yuletide|"
    r"hanukkah|hanukah|chanukah|kwanzaa|jingle|sleigh|snowman|holiday|holidays|carol|carols|advent|nativity|"
    r"navidad|elf)\b")


def _now() -> datetime:
    return datetime.utcnow()


def today(now: Optional[datetime] = None) -> date:
    return (now or _now()).date()


# ---------------------------------------------------------------- the edition and its dates

def edition(year: int) -> Optional[dict]:
    return EDITIONS.get(year)


def month(year: int) -> str:
    return f"{year}-12"


def opens(year: int) -> date:
    return date(year, 12, 1)


def is_public(year: int, now: Optional[datetime] = None) -> bool:
    return year in EDITIONS and today(now) >= opens(year)


def current_year(now: Optional[datetime] = None) -> Optional[int]:
    """The newest edition that has opened."""
    public = [year for year in EDITIONS if is_public(year, now)]
    return max(public) if public else None


def is_playing(year: int, now: Optional[datetime] = None) -> bool:
    """December itself: squares can still fill."""
    return opens(year) <= today(now) <= date(year, 12, 31)


def is_over(year: int, now: Optional[datetime] = None) -> bool:
    """December has ended in UTC: no new cards, and the copy talks about the card as it ended."""
    return today(now) > date(year, 12, 31)


def closes(year: int) -> datetime:
    """The end of the edition's December in UTC. Nothing made after it fills a square."""
    return datetime(year + 1, 1, 1)


def is_settled(year: int, when: Optional[datetime]) -> bool:
    """December is over in every time zone at ``when``."""
    return when is not None and when >= closes(year) + SETTLE


def on_home(year: int, now: Optional[datetime] = None) -> bool:
    return opens(year) <= today(now) <= date(year + 1, *HOME_UNTIL)


def days_left(year: int, now: Optional[datetime] = None) -> int:
    return max(0, (date(year, 12, 31) - today(now)).days + 1)


def squares(year: int) -> list[dict]:
    return EDITIONS[year]["squares"]


@lru_cache(maxsize=8)
def _by_key(year: int) -> dict[str, dict]:
    return {item["key"]: item for item in squares(year)}


def square(year: int, key: str) -> Optional[dict]:
    return _by_key(year).get(key)


def need(item: dict) -> int:
    return NEEDS.get(item["key"], item.get("target", 1))


def layout(year: int, seed: int) -> list[str]:
    """The card's 25 keys in reading order, the free square in the middle.

    Sorted by a hash of the seed and key rather than shuffled with ``random``, so a card keeps its
    order across Python versions and server restarts.
    """
    keys = sorted((item["key"] for item in squares(year)),
                  key=lambda key: hashlib.sha256(f"{year}:{seed}:{key}".encode()).hexdigest())
    keys.insert(FREE, FREE_KEY)
    return keys


def sample_layout(year: int) -> list[str]:
    """The card drawn for visitors: the squares in page order around the free centre."""
    keys = [item["key"] for item in squares(year)]
    keys.insert(FREE, FREE_KEY)
    return keys


# ---------------------------------------------------------------- lines

def mask_of(keys: list[str], done: set[str]) -> int:
    mask = 0
    for position, key in enumerate(keys):
        if key == FREE_KEY or key in done:
            mask |= 1 << position
    return mask


def filled(mask: int) -> list[int]:
    return [position for position in range(CELLS) if mask >> position & 1]


def complete_lines(mask: int) -> list[int]:
    return [index for index, line in enumerate(LINES) if all(mask >> position & 1 for position in line)]


def line_gaps(mask: int) -> list[tuple[int, list[int]]]:
    """(line index, empty positions) for every line not yet complete, fewest gaps first."""
    gaps = [(index, [position for position in line if not mask >> position & 1]) for index, line in enumerate(LINES)]
    return sorted(((index, empty) for index, empty in gaps if empty), key=lambda found: (len(found[1]), found[0]))


def line_name(index: int) -> str:
    if index < SIZE:
        return f"row {index + 1}"
    if index < 2 * SIZE:
        return f"column {index - SIZE + 1}"
    return "the diagonal from top left" if index == 2 * SIZE else "the diagonal from top right"


# ---------------------------------------------------------------- counting

def clamp_tz(value) -> int:
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return 0
    return max(-14 * 60, min(14 * 60, minutes))


@lru_cache(maxsize=8)
def holiday_titles(year: int) -> frozenset[str]:
    """Slugs of every pick on the December pages: the holiday hub and its guides, and the advent calendar."""
    from . import seasonal
    from .advent_calendar_data import EDITIONS as ADVENT
    from .holiday_guides import GUIDES
    names: set[str] = set()
    for slug in ("holidays", "christmas", "reading-and-listening"):
        entry = seasonal.season(slug)
        if entry:
            names.update(title_pages.slugify(item["title"]) for item in seasonal.picks(entry))
    for door in ADVENT.get(year, {}).get("doors", ()):
        names.add(title_pages.slugify(door["title"]))
    for shelf in GUIDES.get("christmas", {}).get("shelves", ()):
        calendar = shelf.get("calendar") or {}
        names.update(title_pages.slugify(item["title"]) for item in calendar.get("items", ()))
    return frozenset(names)


def is_holiday_title(title: str, year: int) -> bool:
    plain = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode("ascii").lower()
    if HOLIDAY_WORDS.search(plain):
        return True
    return title_pages.slugify(title) in holiday_titles(year)


def _local_days(db: Session, user_id: int, year: int, tz: int) -> set[date]:
    """The December dates, in the member's time zone, on which they logged anything (your_week counts the same)."""
    from .your_week import _stamps
    shift = timedelta(minutes=tz)
    start = datetime.combine(date(year, 12, 1), time()) - shift
    end = datetime.combine(date(year + 1, 1, 1), time()) - shift
    days = {(stamp + shift).date() for stamp in _stamps(db, user_id, start, end)}
    return {day for day in days if day.year == year and day.month == 12}


def measure(db: Session, user_id: int, year: int, tz: int = 0, now: Optional[datetime] = None) -> dict:
    """{"counts": {square key: number}, "stretch": [formats that count for the stretch square]}. Reads only."""
    key = month(year)
    finishes = challenges._finishes(db, user_id, key)
    by_format = Counter(finish["category"] for finish in finishes)
    counts: dict[str, int] = {
        "film": by_format["movies"],
        "book": by_format["books"] + by_format["audiobooks"],
        "game": by_format["video-games"],
        "series": by_format["tv-shows"] + by_format["anime"],
        "album": by_format["music"],
        "ten": len(finishes),
        "formats": len([category for category, count in by_format.items() if count]),
        "reflect": sum(1 for finish in finishes if finish["reflected"]),
        "holiday": sum(1 for finish in finishes if is_holiday_title(finish["title"], year)),
    }
    stretch = challenges.stretch_formats(db, user_id, key, finishes, under=STRETCH_UNDER)
    counts["stretch"] = sum(by_format[category] for category in stretch)
    if finishes:
        years = challenges._release_years(db, finishes)

        def released(finish):
            return years.get((title_pages.LIBRARY_TO_KIND.get(finish["category"]), finish["item_id"]))

        counts["new"] = sum(1 for finish in finishes if released(finish) == year)
        counts["old"] = sum(1 for finish in finishes if released(finish) and released(finish) < OLD_BEFORE)
        counts["waiting"] = challenges._waiting_count(db, user_id, key, finishes)
        counts["friend"] = challenges._recommended_count(finishes, challenges._origins(db, user_id, finishes))
        counts["double"] = challenges.day_progress(finishes, key, hours=24, target=2, now=now)["best"]
        counts["words"] = challenges.report_progress(finishes, challenges._reviews(db, user_id, finishes),
                                                     words=50, target=1)["count"]
    else:
        counts.update(new=0, old=0, waiting=0, friend=0, double=0, words=0)
    counts["revisit"] = challenges._revisit_count(db, user_id, key)
    days = _local_days(db, user_id, year, tz)
    counts["days"] = len(days)
    counts["eve"] = int(bool(days & {date(year, 12, 24), date(year, 12, 25)}))
    start, end = challenges.month_bounds(key)
    # Everything below was made before December ended; a ballot from an earlier year's awards doesn't count.
    counts["recommend"] = db.query(models.FriendRecommendation.id).filter(
        models.FriendRecommendation.sender_id == user_id,
        models.FriendRecommendation.created_at >= start, models.FriendRecommendation.created_at < end).count()
    counts["advent"] = db.query(models.AdventDoor.id).filter(
        models.AdventDoor.user_id == user_id, models.AdventDoor.year == year, models.AdventDoor.opened_at < end).count()
    counts["pledge"] = int(db.query(models.YearPledge.id).filter(
        models.YearPledge.user_id == user_id, models.YearPledge.year == year + 1,
        models.YearPledge.created_at < end).first() is not None)
    counts["topnine"] = int(db.query(models.TopNine.id).filter(
        models.TopNine.owner_id == user_id, models.TopNine.year == year, models.TopNine.tile_count > 0,
        models.TopNine.created_at < end).first() is not None)
    counts["ballot"] = int(db.query(models.AwardBallot.id).filter(
        models.AwardBallot.user_id == user_id, models.AwardBallot.picks.notin_(("", "{}")),
        models.AwardBallot.created_at >= datetime(year, 1, 1), models.AwardBallot.created_at < end).first() is not None)
    return {"counts": {item["key"]: int(counts.get(item["key"], 0)) for item in squares(year)}, "stretch": stretch}


def done_keys(year: int, counts: dict[str, int]) -> set[str]:
    return {item["key"] for item in squares(year) if counts.get(item["key"], 0) >= need(item)}


# ---------------------------------------------------------------- cards

def get_card(db: Session, user_id: int, year: int) -> Optional[models.BingoCard]:
    return db.query(models.BingoCard).filter(models.BingoCard.user_id == user_id, models.BingoCard.year == year).first()


def start(db: Session, user: models.User, year: int, tz: int = 0) -> models.BingoCard:
    """The member's card for the year, made now if they don't have one. Commits.

    A member who switched off "Share my updates with friends" starts with the card hidden from friends too.
    """
    from .friend_feed import sharing
    card = get_card(db, user.id, year)
    if card is not None:
        return card
    card = models.BingoCard(user_id=user.id, year=year, seed=secrets.randbelow(2 ** 31 - 2) + 1,
                            tz_minutes=clamp_tz(tz), friends_see=sharing(db, user.id), created_at=_now())
    db.add(card)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return get_card(db, user.id, year)
    db.refresh(card)
    return card


def set_zone(db: Session, card: models.BingoCard, tz) -> bool:
    value = clamp_tz(tz)
    if card.tz_minutes == value:
        return False
    card.tz_minutes = value
    db.commit()
    return True


def set_friends_see(db: Session, card: models.BingoCard, on: bool) -> None:
    if bool(card.friends_see) != bool(on):
        card.friends_see = bool(on)
        db.commit()


def share(db: Session, card: models.BingoCard) -> models.BingoCard:
    if not card.share_token:
        card.share_token = secrets.token_urlsafe(16)
        db.commit()
    return card


def unshare(db: Session, card: models.BingoCard) -> models.BingoCard:
    if card.share_token:
        card.share_token = None
        db.commit()
    return card


def share_path(card: models.BingoCard) -> Optional[str]:
    return f"{BASE_PATH}/c/{card.share_token}" if card.share_token else None


def find_shared(db: Session, token) -> Optional[models.BingoCard]:
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        return None
    card = db.query(models.BingoCard).filter(models.BingoCard.share_token == token).first()
    if card is None or edition(card.year) is None:
        return None
    owner = db.get(models.User, card.user_id)
    if owner is None or not owner.is_active or owner.deactivated_at is not None:
        return None
    return card


def mark_seen(db: Session, card: models.BingoCard) -> None:
    """The member has seen every square and line their card shows now."""
    if card.seen_mask != card.filled_mask or card.lines_seen != card.lines:
        card.seen_mask = card.filled_mask
        card.lines_seen = card.lines
        db.commit()


def _notify_friends(db: Session, user: models.User, card: models.BingoCard, full: bool) -> None:
    """Tell friends who are playing too that this member got their first line (or a full house)."""
    from .crud.friends import create_notification
    from .friend_feed import friend_ids
    if not card.friends_see:
        return
    friends = friend_ids(db, user.id)
    if not friends:
        return
    playing = [user_id for (user_id,) in db.query(models.BingoCard.user_id).filter(
        models.BingoCard.year == card.year, models.BingoCard.user_id.in_(sorted(friends))
    ).order_by(models.BingoCard.id).limit(NOTIFY_FRIENDS)]
    name = user.username
    message = (f"{name} filled their whole December bingo card." if full
               else f"{name} got their first line on their December bingo card.")
    for friend_id in playing:
        create_notification(db, friend_id, "bingo_full" if full else "bingo_line", message, link=f"{BASE_PATH}#friends")


def _final_counts(year: int, keys: list[str], mask: int, counts: dict[str, int]) -> dict[str, int]:
    """Counts for a card that has ended, kept in step with its stamps (a title removed in January can't
    leave a stamped square reading "9 of 10")."""
    fixed = dict(counts)
    for position, key in enumerate(keys):
        item = square(year, key)
        if item is None:
            continue
        if mask >> position & 1:
            fixed[key] = max(fixed.get(key, 0), need(item))
        else:
            fixed[key] = min(fixed.get(key, 0), need(item) - 1)
    return fixed


def _claim(db: Session, card: models.BingoCard, column, now: datetime) -> bool:
    """Set a once-only moment (first line, full house) unless another request just did. True if this one did."""
    claimed = db.query(models.BingoCard).filter(models.BingoCard.id == card.id, column.is_(None)).update(
        {column: now}, synchronize_session=False) == 1
    if claimed:
        setattr(card, column.key, now)
    return claimed


def check(db: Session, user: models.User, card: models.BingoCard, now: Optional[datetime] = None) -> dict:
    """Count the card now and keep the answer on the row. Returns {"keys", "counts", "stretch", "mask", "lines"}.

    Once December is over everywhere and the card has been counted after that, it is final: the stored
    squares stand, and nothing is written or sent.
    """
    now = now or _now()
    keys = layout(card.year, card.seed)
    measured = measure(db, user.id, card.year, card.tz_minutes or 0, now=now)
    if is_settled(card.year, card.checked_at):
        mask = int(card.filled_mask or (1 << FREE))
        return {"keys": keys, "counts": _final_counts(card.year, keys, mask, measured["counts"]),
                "stretch": measured["stretch"], "mask": mask, "lines": complete_lines(mask)}
    mask = mask_of(keys, done_keys(card.year, measured["counts"]))
    lines = complete_lines(mask)
    first_line = full = False
    changed = card.filled_mask != mask or card.lines != len(lines)
    if changed:
        card.filled_mask, card.squares, card.lines = mask, len(filled(mask)) - 1, len(lines)
        # Two requests counting the same card at once (the home screen and the page) tell friends only once.
        if lines and card.first_line_at is None:
            first_line = _claim(db, card, models.BingoCard.first_line_at, now)
        if mask == FULL_MASK and card.full_at is None:
            full = _claim(db, card, models.BingoCard.full_at, now)
        if len(lines) > (card.best_lines or 0):
            card.best_lines = len(lines)
    # The first count after December is over everywhere is the last one: checked_at marks the card final.
    if changed or card.checked_at is None or now - card.checked_at > timedelta(hours=1) or is_settled(card.year, now):
        card.checked_at = now
        db.commit()
    if first_line or full:
        try:
            _notify_friends(db, user, card, full)
        except Exception:
            db.rollback()
    if changed:
        try:
            from . import badges
            badges.record(db, user, badges.counts(db, user))
        except Exception:
            db.rollback()
    return {"keys": keys, "counts": measured["counts"], "stretch": measured["stretch"], "mask": mask, "lines": lines}


def best_lines(db: Session, user_id: int) -> int:
    """The most lines the member has had on any one card (what the Bingo badge counts)."""
    values = [value for (value,) in db.query(models.BingoCard.best_lines).filter(models.BingoCard.user_id == user_id)]
    return max((int(value or 0) for value in values), default=0)


# ---------------------------------------------------------------- what the page and the home card show

def _progress_text(item: dict, count: int) -> Optional[str]:
    target = item.get("target")
    if not target or target <= 1:
        return None
    noun = item["unit"][0] if target == 1 else item["unit"][1]
    return f"{min(count, target)} of {target} {noun}"


def _stretch_text(stretch: list[str]) -> str:
    words = [FORMAT_WORDS[category] for category in stretch if category in FORMAT_WORDS]
    if not words:
        return ""
    if len(words) == 1:
        return f"For you: {words[0]}"
    return f"For you: {', '.join(words[:-1])} or {words[-1]}"


def cells(year: int, keys: list[str], counts: dict[str, int], mask: int, seen_mask: int = 0,
          stretch: Optional[list[str]] = None, with_counts: bool = True) -> list[dict]:
    rows = []
    for position, key in enumerate(keys):
        on = bool(mask >> position & 1)
        if key == FREE_KEY:
            rows.append({"position": position, "key": key, "short": "Free", "label": "Free square", "free": True,
                         "done": True, "new": False})
            continue
        item = square(year, key)
        row = {"position": position, "key": key, "short": item["short"], "label": item["label"], "free": False,
               "done": on, "new": on and not seen_mask >> position & 1}
        if with_counts:
            count = counts.get(key, 0)
            row["progress"] = _progress_text(item, count)
            if item.get("target", 1) > 1:
                row["count"], row["target"] = min(count, item["target"]), item["target"]
                row["tally"] = f"{row['count']} of {item['target']}"
            if key == "stretch" and stretch is not None:
                row["hint"] = _stretch_text(stretch)
            if item.get("help"):
                row["help"] = {"path": item["help"][0], "label": item["help"][1]}
        rows.append(row)
    return rows


def closest(year: int, keys: list[str], mask: int, counts: dict[str, int]) -> Optional[dict]:
    """The line nearest to done and what is left in it: {"line", "name", "left": [labels], "away": n}."""
    gaps = line_gaps(mask)
    if not gaps:
        return None
    fewest = len(gaps[0][1])
    tied = [found for found in gaps if len(found[1]) == fewest]

    def headway(found):
        # Among lines equally close, the one whose empty squares are furthest along.
        total = 0.0
        for position in found[1]:
            item = square(year, keys[position])
            total += min(counts.get(item["key"], 0), need(item)) / need(item)
        return (-total, found[0])

    index, empty = min(tied, key=headway)
    return {"line": index, "name": line_name(index), "away": len(empty), "positions": empty,
            "left": [square(year, keys[position])["label"] for position in empty]}


def next_words(near: dict) -> str:
    """'One square from a line: Finish a book.' / 'Two squares from a line: A and B.' / 'Your closest line needs 3.'"""
    left = near["left"]
    if near["away"] == 1:
        return f"One square from a line: {left[0]}."
    if near["away"] == 2:
        return f"Two squares from a line: {left[0]} and {left[1][0].lower() + left[1][1:]}."
    return f"Your closest line needs {near['away']} more squares."


def friends_board(db: Session, user: models.User, year: int) -> list[dict]:
    """Friends playing this year who let friends see their card, most lines first. Counts and shape only."""
    from .friend_feed import friend_ids
    friends = friend_ids(db, user.id)
    if not friends:
        return []
    rows = db.query(models.BingoCard, models.User).join(models.User, models.User.id == models.BingoCard.user_id).filter(
        models.BingoCard.year == year, models.BingoCard.user_id.in_(sorted(friends)),
        models.BingoCard.friends_see.is_(True), models.User.is_active.is_(True), models.User.deactivated_at.is_(None),
    ).all()
    board = [{"name": person.username, "squares": card.squares or 0, "lines": card.lines or 0,
              "mask": int(card.filled_mask or (1 << FREE)), "full": card.full_at is not None,
              "profile": f"/u/{person.username}"} for card, person in rows]
    board.sort(key=lambda row: (-row["lines"], -row["squares"], row["name"].lower()))
    return board[:FRIENDS_SHOWN]


def headline(lines: int, squares_done: int, full: bool) -> str:
    if full:
        return "Full house"
    if lines >= 2:
        return f"{lines} lines"
    if lines == 1:
        return "Bingo!"
    return f"{squares_done} of 24 squares"


def state(db: Session, user: models.User, year: int, now: Optional[datetime] = None) -> dict:
    """Everything the member's page needs: their card (or a preview of it before they start)."""
    now = now or _now()
    card = get_card(db, user.id, year)
    playing = is_playing(year, now)
    base = {"year": year, "playing": playing, "over": is_over(year, now), "days_left": days_left(year, now),
            "total": 24, "lines_total": len(LINES)}
    if card is None:
        measured = measure(db, user.id, year, 0, now=now)
        done = done_keys(year, measured["counts"])
        return {**base, "started": False, "already": len(done),
                "already_labels": [item["label"] for item in squares(year) if item["key"] in done][:4]}
    seen_mask, lines_seen = card.seen_mask or 0, card.lines_seen or 0
    result = check(db, user, card, now=now)
    mask, lines = result["mask"], result["lines"]
    near = closest(year, result["keys"], mask, result["counts"])
    return {
        **base, "started": True, "squares": len(filled(mask)) - 1, "lines": len(lines),
        "line_list": lines, "full": mask == FULL_MASK,
        "cells": cells(year, result["keys"], result["counts"], mask, seen_mask, result["stretch"]),
        "closest": near, "new_lines": max(0, len(lines) - lines_seen),
        "friends_see": bool(card.friends_see), "share_path": share_path(card), "tz": card.tz_minutes or 0,
        "friends": friends_board(db, user, year),
        "headline": headline(len(lines), len(filled(mask)) - 1, mask == FULL_MASK),
    }


def home(db: Session, user: models.User, now: Optional[datetime] = None) -> dict:
    """The home screen card ({"show": false} outside its weeks)."""
    now = now or _now()
    year = next((year for year in sorted(EDITIONS, reverse=True) if on_home(year, now)), None)
    if year is None:
        return {"show": False}
    card = get_card(db, user.id, year)
    playing = is_playing(year, now)
    if card is None:
        if not playing:
            return {"show": False}
        measured = measure(db, user.id, year, 0, now=now)
        already = len(done_keys(year, measured["counts"]))
        if already:
            line = (f"Squares fill in from what you log this month. {already} of yours "
                    f"{'is' if already == 1 else 'are'} done already.")
        else:
            line = "Twenty-four squares that fill in from what you log this month. Five in a row is a bingo."
        return {"show": True, "status": "offer", "year": year, "title": "Your December bingo card",
                "line": line, "already": already, "days_left": days_left(year, now),
                "action": {"label": "Start your card", "path": BASE_PATH + "#card"}}
    seen_mask, lines_seen = card.seen_mask or 0, card.lines_seen or 0
    result = check(db, user, card, now=now)
    mask, lines = result["mask"], result["lines"]
    done_count = len(filled(mask)) - 1
    near = closest(year, result["keys"], mask, result["counts"])
    fresh = [position for position in filled(mask) if not seen_mask >> position & 1 and position != FREE]
    if not playing:
        status = "over"
        line = (f"December is done. You filled {done_count} of 24 squares"
                + (f" and made {len(lines)} {'line' if len(lines) == 1 else 'lines'}." if lines else "."))
    elif mask == FULL_MASK:
        status = "full"
        line = "Every square is filled. That's a full house."
    elif len(lines) > lines_seen:
        status = "line"
        line = (f"That's {'a line' if len(lines) == 1 else f'{len(lines)} lines'}. "
                + (f"Next closest: {near['name']}, {near['away']} to go." if near else ""))
    elif fresh:
        status = "new"
        line = f"{len(fresh)} new {'square' if len(fresh) == 1 else 'squares'} since you last looked."
    else:
        status = "playing"
        line = ""
    if near and status in ("new", "playing"):
        line = (line + " " if line else "") + next_words(near)
    return {
        "show": True, "status": status, "year": year, "title": headline(len(lines), done_count, mask == FULL_MASK),
        "line": line.strip(), "squares": done_count, "lines": len(lines), "mask": mask,
        "fresh": fresh, "closest": near["positions"] if near else [], "days_left": days_left(year, now),
        "action": {"label": "Open your card", "path": BASE_PATH + "#card"},
    }


def public_counts(db: Session, year: int) -> dict:
    """Aggregate numbers for the page, once enough people play that they say nothing about anyone."""
    rows = db.query(models.BingoCard.lines, models.BingoCard.full_at).filter(models.BingoCard.year == year).all()
    players = len(rows)
    if players < challenges.MIN_PUBLIC_COUNT:
        return {}
    with_line = sum(1 for lines, _ in rows if lines)
    return {"players": players, "with_line": with_line if with_line >= challenges.MIN_PUBLIC_COUNT else None}
