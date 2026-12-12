"""Shelf reset (/shelf-reset): sort your loose ends, then pick a few for the month (Dec 2026).

After the holidays most libraries carry two kinds of dead weight: things the member started and
stopped (a saved place that hasn't moved in a month or more) and things saved long ago and never
started. Every suggestion on the home screen keeps offering them, so the list starts to feel like
homework and people stop opening it. This walks through those titles one card at a time:

* "This month" picks one of a few (MAX_PICKS) to actually get to. It goes into Next Up if it isn't
  there already, and the home card counts how many get finished in the next PICK_DAYS days.
* "Keep" means still want it, no rush. Nothing changes.
* "Finished it" ticks it off in the library, the same tick the library and check-in emails use.
* "Let it go" leaves the title in the library but stops the backlog draw, Next Up suggestions and
  later resets from offering it. It can be brought back from the summary.

The library is only ever changed by "Finished it". A reset can be stopped part-way and picked up
again; once it's done a new one opens after AGAIN_DAYS. The home card offers a reset to everyone with
enough loose ends from Dec 26 to the end of January (when people come back from the holidays to a
pile), and the rest of the year only when the pile is big.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models

BASE_PATH = "/shelf-reset"
STALLED_DAYS = 30          # a saved place that hasn't moved in this long is a loose end
WAITING_DAYS = 60          # saved and never started for this long is a loose end
MAX_ENDS = 60              # cards in one reset; the oldest come first
POOL_PER_CATEGORY = 400
MAX_PICKS = 5
PICK_DAYS = 30
AGAIN_DAYS = 60            # a finished reset holds this long before the next one opens
MIN_ENDS = 5               # fewer than this and there's nothing worth sorting
QUIET_MIN_ENDS = 15        # outside the new-year window the card only offers itself for a big pile
AFTER_DUE_DAYS = 7         # the home card shows the month's result this long after it ends
ANSWERS = ("pick", "keep", "finished", "let_go")
TITLE_KEPT = 200           # ShelfResetAnswer.title width
IMAGE_KEPT = 500           # ShelfResetAnswer.image width
SKIPPED = ("podcasts",)    # a podcast never really ends, so it's never a loose end

FORMAT_ONE = {"movies": "Film", "tv-shows": "TV show", "anime": "Anime", "video-games": "Game", "music": "Album",
              "books": "Book", "manga": "Manga", "podcasts": "Podcast", "audiobooks": "Audiobook"}


class ResetError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_year_window(now: datetime) -> bool:
    """Dec 26 to Jan 31: back from the holidays, the new year's list."""
    return (now.month == 12 and now.day >= 26) or now.month == 1


# ---------------------------------------------------------------- words

def ago(then: Optional[datetime], now: datetime) -> str:
    if then is None:
        return "a long time ago"
    days = max(0, (now - then).days)
    if days < 14:
        return "last week" if days >= 7 else "this week"
    if days < 60:
        return f"{days // 7} weeks ago"
    if days < 365:
        return f"{days // 30} months ago"
    if days < 730:
        return "over a year ago"
    return f"{days // 365} years ago"


def place_line(unit: Optional[str], position: Optional[int], season: Optional[int]) -> str:
    if not position:
        return ""
    if unit == "episode":
        return f"season {season}, episode {position}" if season else f"episode {position}"
    if unit == "page":
        return f"page {position}"
    if unit == "chapter":
        return f"chapter {position}"
    return ""


def nice_day(day: date) -> str:
    return f"{day.strftime('%B')} {day.day}"


# ---------------------------------------------------------------- the member's loose ends

def _categories():
    from .check_in import CATEGORIES
    return CATEGORIES


def _visible(user: models.User) -> list[str]:
    from .backlog_draw import _visible as visible
    return [category for category in visible(user) if category not in SKIPPED]


def let_go(db: Session, user_id: int) -> set[tuple[str, int]]:
    """Titles the member let go of in any reset. Other suggestions skip them too."""
    return {(category, item_id) for category, item_id in db.query(
        models.ShelfResetAnswer.category, models.ShelfResetAnswer.item_id).filter(
        models.ShelfResetAnswer.user_id == user_id, models.ShelfResetAnswer.answer == "let_go").all()}


def _refs(db: Session, user: models.User, now: datetime, skip: set[tuple[str, int]]) -> list[dict]:
    """Every loose end as a small dict, oldest first: stalled ones, then long-waiting ones. No library rows read
    beyond id, added date and the done flag."""
    stalled_before = now - timedelta(days=STALLED_DAYS)
    waiting_before = now - timedelta(days=WAITING_DAYS)
    places = {(category, item_id): (unit, position, season, updated)
              for category, item_id, unit, position, season, updated in db.query(
                  models.ProgressCheckpoint.category, models.ProgressCheckpoint.item_id,
                  models.ProgressCheckpoint.unit, models.ProgressCheckpoint.position,
                  models.ProgressCheckpoint.season, models.ProgressCheckpoint.updated_at).filter(
                  models.ProgressCheckpoint.user_id == user.id, models.ProgressCheckpoint.position > 0).all()}
    going = {(category, item_id): started for category, item_id, started in db.query(
        models.NextUpItem.category, models.NextUpItem.item_id, models.NextUpItem.started_at).filter(
        models.NextUpItem.user_id == user.id, models.NextUpItem.started_at.isnot(None)).all()}
    stalled, waiting = [], []
    for category in _visible(user):
        model, done_field, _label, _button = _categories()[category]
        done = getattr(model, done_field)
        rows = db.query(model.id, model.added_at).filter(
            model.user_id == user.id, (done.is_(None)) | (done == False),  # noqa: E712
            model.title.isnot(None), func.trim(model.title) != "",
        ).order_by(model.id).limit(POOL_PER_CATEGORY).all()
        for item_id, added in rows:
            key = (category, item_id)
            if key in skip:
                continue
            place = places.get(key)
            started = going.get(key)
            if place is not None:
                unit, position, season, updated = place
                if updated and updated < stalled_before:
                    stalled.append({"category": category, "id": item_id, "kind": "stalled", "since": updated,
                                    "place": place_line(unit, position, season)})
                continue
            if started is not None:
                if started < stalled_before:
                    stalled.append({"category": category, "id": item_id, "kind": "stalled", "since": started,
                                    "place": ""})
                continue
            if added is None or added < waiting_before:
                waiting.append({"category": category, "id": item_id, "kind": "waiting", "since": added, "place": ""})
    stalled.sort(key=lambda ref: (ref["since"], ref["category"], ref["id"]))
    waiting.sort(key=lambda ref: (ref["since"] or datetime.min, ref["category"], ref["id"]))
    return stalled + waiting


def _card(category: str, row, ref: dict, now: datetime) -> dict:
    from . import image_sizes, rankings
    card = rankings.card(category, row)
    if ref["kind"] == "stalled":
        when = ago(ref["since"], now)
        line = f"You stopped at {ref['place']}, {when}." if ref["place"] else f"You started it {when} and it hasn't moved since."
    else:
        line = (f"Saved {ago(ref['since'], now)}, not started." if ref["since"] else
                "Saved a long time ago, not started.")
    return {"category": category, "id": row.id, "title": card["title"], "year": card["year"],
            "creator": card["creator"], "image": card["image"],
            "image_small": image_sizes.library_cover(card["image"], small=True) if card["image"] else None,
            "format": FORMAT_ONE[category], "url": card["url"], "kind": ref["kind"], "line": line}


def _cards(db: Session, user_id: int, refs: list[dict], now: datetime) -> list[dict]:
    wanted: dict[str, list[int]] = {}
    for ref in refs:
        wanted.setdefault(ref["category"], []).append(ref["id"])
    found = {}
    for category, ids in wanted.items():
        model = _categories()[category][0]
        for row in db.query(model).filter(model.user_id == user_id, model.id.in_(ids)).all():
            found[(category, row.id)] = row
    return [_card(ref["category"], found[(ref["category"], ref["id"])], ref, now)
            for ref in refs if (ref["category"], ref["id"]) in found]


def loose_end_count(db: Session, user: models.User, now: Optional[datetime] = None) -> int:
    now = now or _now()
    return min(len(_refs(db, user, now, let_go(db, user.id))), MAX_ENDS)


# ---------------------------------------------------------------- the reset

def latest(db: Session, user_id: int) -> Optional[models.ShelfReset]:
    return (db.query(models.ShelfReset).filter(models.ShelfReset.user_id == user_id)
            .order_by(models.ShelfReset.id.desc()).first())


def opens_on(reset: Optional[models.ShelfReset]) -> Optional[date]:
    """When the next reset can start, or None if one can start now."""
    if reset is None or reset.finished_at is None:
        return None
    return (reset.finished_at + timedelta(days=AGAIN_DAYS)).date()


def _answers(db: Session, reset_id: int) -> list[models.ShelfResetAnswer]:
    return (db.query(models.ShelfResetAnswer).filter(models.ShelfResetAnswer.reset_id == reset_id)
            .order_by(models.ShelfResetAnswer.id).all())


def remaining(db: Session, user: models.User, reset: models.ShelfReset, now: Optional[datetime] = None) -> list[dict]:
    """The cards still to sort in an open reset, as display dicts."""
    now = now or _now()
    answered = {(row.category, row.item_id) for row in _answers(db, reset.id)}
    budget = max(0, (reset.total or 0) - len(answered))
    refs = _refs(db, user, now, let_go(db, user.id) | answered)[:budget]
    return _cards(db, user.id, refs, now)


def preview(db: Session, user: models.User, now: Optional[datetime] = None, limit: int = 8) -> tuple[int, list[dict]]:
    """How many loose ends there are and the first few, for the page before a reset starts."""
    now = now or _now()
    refs = _refs(db, user, now, let_go(db, user.id))
    return min(len(refs), MAX_ENDS), _cards(db, user.id, refs[:limit], now)


def start(db: Session, user: models.User, now: Optional[datetime] = None) -> models.ShelfReset:
    now = now or _now()
    from .progress import lock_progress_owner
    lock_progress_owner(db, user.id)
    current = latest(db, user.id)
    if current is not None and current.finished_at is None:
        return current
    opening = opens_on(current)
    if opening is not None and now.date() < opening:
        raise ResetError(f"Your next shelf reset opens on {nice_day(opening)}.", 409)
    total = loose_end_count(db, user, now)
    if total < 1:
        raise ResetError("There's nothing to sort right now. Everything you started has moved this month.", 409)
    reset = models.ShelfReset(user_id=user.id, total=total, started_at=now)
    db.add(reset)
    db.flush()
    return reset


def _open(db: Session, user_id: int) -> models.ShelfReset:
    reset = latest(db, user_id)
    if reset is None or reset.finished_at is not None:
        raise ResetError("Start a shelf reset first.", 409)
    return reset


def _queue(db: Session, user_id: int, category: str, item_id: int) -> bool:
    """Put a pick into Next Up, at the top. False if it was already there."""
    exists = db.query(models.NextUpItem.id).filter(
        models.NextUpItem.user_id == user_id, models.NextUpItem.category == category,
        models.NextUpItem.item_id == item_id).first()
    if exists is not None:
        return False
    lowest = db.query(func.min(models.NextUpItem.position)).filter(models.NextUpItem.user_id == user_id).scalar()
    db.add(models.NextUpItem(user_id=user_id, category=category, item_id=item_id,
                             position=(lowest if lowest is not None else 1) - 1))
    return True


def _unqueue(db: Session, user_id: int, row: models.ShelfResetAnswer) -> None:
    if row.queued:
        db.query(models.NextUpItem).filter(
            models.NextUpItem.user_id == user_id, models.NextUpItem.category == row.category,
            models.NextUpItem.item_id == row.item_id, models.NextUpItem.started_at.is_(None),
        ).delete(synchronize_session=False)
        row.queued = False


def answer(db: Session, user: models.User, category: str, item_id: int, choice: str,
           now: Optional[datetime] = None) -> dict:
    """Save one answer in the open reset. Changing an earlier answer is allowed until the reset is done."""
    from . import check_in
    from .progress import lock_progress_owner
    now = now or _now()
    if choice not in ANSWERS:
        raise ResetError("Pick one of the four answers.")
    if category not in _categories() or category in SKIPPED:
        raise ResetError("That isn't a title this can sort.")
    lock_progress_owner(db, user.id)
    reset = _open(db, user.id)
    model, done_field, _label, _button = _categories()[category]
    item = db.query(model).filter(model.user_id == user.id, model.id == item_id).first()
    if item is None:
        raise ResetError("That title isn't in your library any more.", 404)
    row = db.query(models.ShelfResetAnswer).filter(
        models.ShelfResetAnswer.reset_id == reset.id, models.ShelfResetAnswer.category == category,
        models.ShelfResetAnswer.item_id == item_id).first()
    if row is None:
        answered = db.query(func.count(models.ShelfResetAnswer.id)).filter(
            models.ShelfResetAnswer.reset_id == reset.id).scalar() or 0
        if answered >= (reset.total or 0) + MAX_PICKS:
            raise ResetError("This reset is full. Press Done to see your summary.", 409)
    if choice == "pick" and (row is None or row.answer != "pick"):
        picks = db.query(func.count(models.ShelfResetAnswer.id)).filter(
            models.ShelfResetAnswer.reset_id == reset.id, models.ShelfResetAnswer.answer == "pick").scalar() or 0
        if picks >= MAX_PICKS:
            raise ResetError(f"You already have {MAX_PICKS} for this month. Keep this one, or take back a pick first.",
                             409)
    from . import rankings
    card = rankings.card(category, item)
    if row is None:
        row = models.ShelfResetAnswer(reset_id=reset.id, user_id=user.id, category=category, item_id=item_id,
                                      answer=choice, created_at=now)
        db.add(row)
    elif row.answer == "pick" and choice != "pick":
        _unqueue(db, user.id, row)
    row.answer = choice
    # The columns are 200 and 500 wide; library titles go to 500 and stored covers to 999, and Postgres
    # refuses an over-long value outright, which turned the answer into a server error.
    row.title = (card["title"] or "Untitled")[:TITLE_KEPT]
    row.image = card["image"] if card["image"] and len(card["image"]) <= IMAGE_KEPT else None
    if choice == "pick" and not row.queued:
        row.queued = _queue(db, user.id, category, item_id)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ResetError("That one was just answered in another tab. Reload to carry on.", 409)
    if choice == "finished" and not getattr(item, done_field):
        db.commit()
        check_in.answer(db, user, category, item_id, "finished")
    return progress(db, reset)


def take_back(db: Session, user: models.User, category: str, item_id: int) -> dict:
    """Undo one answer in the open reset. A title ticked "Finished it" stays finished in the library."""
    from .progress import lock_progress_owner
    lock_progress_owner(db, user.id)
    reset = _open(db, user.id)
    row = db.query(models.ShelfResetAnswer).filter(
        models.ShelfResetAnswer.reset_id == reset.id, models.ShelfResetAnswer.category == category,
        models.ShelfResetAnswer.item_id == item_id).first()
    if row is None:
        raise ResetError("There's no answer to take back.", 404)
    _unqueue(db, user.id, row)
    db.delete(row)
    db.flush()
    return progress(db, reset)


def bring_back(db: Session, user_id: int, category: str, item_id: int) -> bool:
    """Undo "Let it go" from any reset: the title can be suggested again."""
    rows = db.query(models.ShelfResetAnswer).filter(
        models.ShelfResetAnswer.user_id == user_id, models.ShelfResetAnswer.category == category,
        models.ShelfResetAnswer.item_id == item_id, models.ShelfResetAnswer.answer == "let_go").all()
    for row in rows:
        row.answer = "keep"
    db.flush()
    return bool(rows)


def finish(db: Session, user: models.User, now: Optional[datetime] = None) -> models.ShelfReset:
    now = now or _now()
    from .progress import lock_progress_owner
    lock_progress_owner(db, user.id)
    reset = _open(db, user.id)
    reset.finished_at = now
    reset.due_on = (now + timedelta(days=PICK_DAYS)).date()
    db.flush()
    return reset


def progress(db: Session, reset: models.ShelfReset) -> dict:
    counts = dict(db.query(models.ShelfResetAnswer.answer, func.count(models.ShelfResetAnswer.id)).filter(
        models.ShelfResetAnswer.reset_id == reset.id).group_by(models.ShelfResetAnswer.answer).all())
    sorted_count = sum(counts.values())
    return {"total": int(reset.total or 0), "sorted": int(sorted_count),
            "counts": {key: int(counts.get(key, 0)) for key in ANSWERS}, "max_picks": MAX_PICKS}


# ---------------------------------------------------------------- summary

def _done(db: Session, user_id: int, row: models.ShelfResetAnswer) -> Optional[bool]:
    """True/False for the title's done flag now, None if it's gone from the library."""
    model, done_field, _label, _button = _categories()[row.category]
    item = db.query(getattr(model, done_field)).filter(model.user_id == user_id, model.id == row.item_id).first()
    return None if item is None else bool(item[0])


def _entry(row: models.ShelfResetAnswer, done: Optional[bool]) -> dict:
    from . import image_sizes
    from .tier_list import image_allowed
    image = row.image if row.image and image_allowed(row.image) else None
    return {"category": row.category, "id": row.item_id, "title": row.title, "answer": row.answer,
            "format": FORMAT_ONE.get(row.category, ""), "image": image,
            "image_small": image_sizes.library_cover(image, small=True) if image else None,
            "done": bool(done), "gone": done is None}


def summary(db: Session, user: models.User, reset: models.ShelfReset) -> dict:
    rows = _answers(db, reset.id)
    entries = {key: [] for key in ANSWERS}
    for row in rows:
        done = _done(db, user.id, row) if row.answer in ("pick", "let_go") else True
        entries[row.answer].append(_entry(row, done))
    picks = [entry for entry in entries["pick"] if not entry["gone"]]
    return {"total": int(reset.total or 0), "picks": picks, "picks_done": sum(1 for entry in picks if entry["done"]),
            "kept": len(entries["keep"]), "finished": entries["finished"],
            "let_go": [entry for entry in entries["let_go"] if not entry["gone"]],
            "due_on": reset.due_on, "opens_on": opens_on(reset), "finished_at": reset.finished_at}


# ---------------------------------------------------------------- home card

def home(db: Session, user: models.User, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    reset = latest(db, user.id)
    base = {"show": True, "path": BASE_PATH}
    if reset is not None and reset.finished_at is None:
        state = progress(db, reset)
        left = max(0, state["total"] - state["sorted"])
        if left == 0:
            line = "You've sorted every card. Press Done to see what you picked."
        else:
            line = f"{state['sorted']} of {state['total']} sorted. {left} to go."
        return {**base, "status": "going", "line": line, "sorted": state["sorted"], "total": state["total"],
                "action": {"label": "Carry on", "path": BASE_PATH}}
    if reset is not None and reset.due_on is not None and now.date() <= reset.due_on + timedelta(days=AFTER_DUE_DAYS):
        data = summary(db, user, reset)
        picks = data["picks"]
        if picks:
            done = data["picks_done"]
            waiting = [entry for entry in picks if not entry["done"]]
            if now.date() > reset.due_on:
                status = "over"
                line = (f"You finished all {len(picks)} of your picks. That's the month done properly."
                        if not waiting else f"You finished {done} of your {len(picks)} picks this month.")
            elif not waiting:
                status = "all"
                line = f"All {len(picks)} picks finished, with {(reset.due_on - now.date()).days} days to spare."
            else:
                status = "picks"
                days = (reset.due_on - now.date()).days
                left = "Last day today" if days == 0 else f"{days} {'day' if days == 1 else 'days'} left"
                line = f"{done} of {len(picks)} finished. {left}. Next: {waiting[0]['title']}."
            return {**base, "status": status, "line": line, "done": done, "count": len(picks),
                    "covers": [{"image": entry["image_small"] or entry["image"], "done": entry["done"],
                                "title": entry["title"], "category": entry["category"]} for entry in picks],
                    "action": {"label": "See your picks", "path": BASE_PATH}}
    if opens_on(reset) is not None and now.date() < opens_on(reset):
        return {"show": False}
    refs = _refs(db, user, now, let_go(db, user.id))
    count = min(len(refs), MAX_ENDS)
    season = new_year_window(now)
    if count < MIN_ENDS or (not season and count < QUIET_MIN_ENDS):
        return {"show": False}
    if season:
        line = (f"{count} titles in your library have been waiting a while. Sort them in a few minutes and pick "
                f"up to {MAX_PICKS} for January.")
    else:
        line = f"{count} titles in your library have been waiting a while. Sort them and pick a few for this month."
    covers = [{"image": card["image_small"] or card["image"], "done": False, "title": card["title"],
               "category": card["category"]} for card in _cards(db, user.id, refs[:4], now)]
    return {**base, "status": "offer" if season else "quiet", "line": line, "count": count, "covers": covers,
            "action": {"label": "Start sorting", "path": BASE_PATH}}
