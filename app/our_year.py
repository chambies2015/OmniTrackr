"""Our year (/our-year): one board, the same few questions, everyone in the group chat answers (Dec 2026).

Someone names the board ("The Tuesday crew"), picks three to eight prompts ("Best film I
saw", "The letdown", "What everyone here should start") and sends the link. Whoever opens
it types a name and answers each prompt with one title, with or without an account. The
board then lines the answers up prompt by prompt, groups the ones that match, and says
which title came up most and which two people agree the most. It also turns into a
picture for the group chat and a link preview (app/our_year_card.py).

Answers are stored as plain data, like a top nine (app/top_nine.py), so a board never reads
or changes anyone's library. Boards made without an account have no owner: the browser
that made one holds an edit key, the board stops working after GUEST_DAYS, and signing up
claims it. Answers work the same way: a member's answer is tied to the account, anyone
else's to an edit key in their browser, and signing up moves it into the account, where
the picks can go into the library as finished. Shared pages are never indexed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from . import models, title_pages, top_nine
from .tier_list_shares import text_allowed

BASE_PATH = "/our-year"
MAX_NAME = 60
MAX_PERSON = 30
MIN_PROMPTS = 3
MAX_PROMPTS = 8
MIN_PICKS = 2
MAX_ANSWERS = 30          # people on one board
GUEST_DAYS = 60
GUEST_MAX_LIVE = 4        # live boards per browser without an account
MEMBER_MAX = 12
CLAIM_MAX = 12
ANSWERS_PER_BROWSER = 4   # one phone passed around a family is fine; a script filling the board isn't
NOTE_TYPE = "our_year_answered"

# id, prompt, format it asks for (None = anything), a short hint under it
PROMPTS = (
    ("film", "Best film I saw", "movie", "New or old, as long as you saw it this year."),
    ("show", "The show I wouldn't shut up about", "tv", "The one you told everyone to start."),
    ("game", "Game I lost the most hours to", "game", "Hours count more than scores here."),
    ("album", "Album on repeat", "album", "The one that was on in the car for a month."),
    ("book", "Best book I read", "book", "Finished, or nearly."),
    ("anime", "Anime of my year", "anime", "A season or a whole series."),
    ("surprise", "The one that surprised me", None, "Anything you expected nothing from."),
    ("letdown", "The letdown", None, "Everyone has one. Be honest."),
    ("comfort", "What I went back to on bad days", None, "Comfort picks count twice."),
    ("everyone", "What everyone here should start", None, "Your one recommendation to the group."),
)
PROMPT_IDS = tuple(prompt[0] for prompt in PROMPTS)
PROMPT_BY_ID = {prompt[0]: prompt for prompt in PROMPTS}
DEFAULT_PROMPTS = ("film", "show", "game", "album", "surprise", "everyone")


class OurYearError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.utcnow()


def season_year(today: Optional[date] = None) -> int:
    return top_nine.season_year(today)


def promo_season(today: Optional[date] = None) -> bool:
    """Same window as the top nine: Nov 25 to the end of January. The board itself works all year."""
    return top_nine.promo_season(today)


def tools_tile_html(today: Optional[date] = None) -> str:
    """A small tile in the homepage's free tools, in season."""
    if not promo_season(today):
        return ""
    year = season_year(today)
    return ('<li><a class="lp-try" href="/our-year" data-home-tool="our-year"><span class="lp-try__kicker">For the group '
            f'chat</span><strong>Our {year}</strong><span>Everyone answers the same questions about the year, '
            'then you see who agreed</span></a></li>')


def default_name(year: int) -> str:
    return f"Our {year}"


def path_for(board: models.GroupYear) -> str:
    return f"{BASE_PATH}/{board.token}"


def _hash(kind: str, key: str) -> str:
    return hashlib.sha256(f"our-year-{kind}:{key}".encode("utf-8")).hexdigest()


def _key_ok(stored: str, kind: str, key) -> bool:
    return isinstance(key, str) and 20 <= len(key) <= 80 and hmac.compare_digest(stored, _hash(kind, key))


def _clean(value, limit: int) -> str:
    return " ".join(top_nine.tidy(value).split())[:limit]


def _allowed(texts) -> None:
    texts = [text for text in texts if text]
    if not all(text_allowed(text) for text in texts):
        raise OurYearError("Links, email addresses and phone numbers can't go on a board. Take them out and try again.")
    if any(top_nine._promotional(text) for text in texts):
        raise OurYearError("That reads like an ad, so it can't go on a board. Change it and try again.")


def prompts_of(board: models.GroupYear) -> list[str]:
    try:
        data = json.loads(board.prompts or "[]")
    except ValueError:
        data = []
    return [prompt for prompt in (data if isinstance(data, list) else []) if prompt in PROMPT_BY_ID][:MAX_PROMPTS]


def clean_prompts(raw) -> list[str]:
    chosen = []
    for prompt in (raw if isinstance(raw, list) else [])[:len(PROMPTS)]:
        if prompt in PROMPT_BY_ID and prompt not in chosen:
            chosen.append(prompt)
    if not raw:
        chosen = list(DEFAULT_PROMPTS)
    if len(chosen) < MIN_PROMPTS:
        raise OurYearError(f"Pick at least {MIN_PROMPTS} questions.")
    if len(chosen) > MAX_PROMPTS:
        raise OurYearError(f"Pick at most {MAX_PROMPTS} questions, so it stays quick to answer.")
    # The board shows them in the list's order, whatever order they were ticked in.
    return [prompt for prompt in PROMPT_IDS if prompt in chosen]


def identity(tile: dict) -> tuple[str, str]:
    """Two answers match when they are the same format and the same title, whatever year was typed."""
    return tile["kind"], title_pages.slugify(tile["title"])


# ---------------------------------------------------------------- boards

def valid_token(token) -> bool:
    return top_nine.valid_token(token)


def by_token(db: Session, token, *, lock: bool = False) -> Optional[models.GroupYear]:
    """A live board, or None (unknown, malformed, expired, or its owner's account is closed)."""
    if not valid_token(token):
        return None
    query = db.query(models.GroupYear).filter(models.GroupYear.token == token)
    if lock and db.get_bind().dialect.name != "sqlite":
        query = query.with_for_update()
    board = query.first()
    if board is None or (board.expires_at is not None and board.expires_at <= _now()):
        return None
    if board.owner_id is not None:
        active = db.query(models.User.is_active).filter(models.User.id == board.owner_id).scalar()
        if not active:
            return None
    return board


def _purge_expired(db: Session) -> None:
    expired = [row.id for row in (db.query(models.GroupYear.id)
                                  .filter(models.GroupYear.expires_at.isnot(None), models.GroupYear.expires_at <= _now())
                                  .limit(100).all())]
    if expired:
        db.query(models.GroupYearAnswer).filter(models.GroupYearAnswer.board_id.in_(expired)) \
            .delete(synchronize_session=False)
        db.query(models.GroupYear).filter(models.GroupYear.id.in_(expired)).delete(synchronize_session=False)


def _new_token(db: Session) -> str:
    while True:
        token = secrets.token_urlsafe(12)
        if not db.query(models.GroupYear.id).filter(models.GroupYear.token == token).first():
            return token


def create(db: Session, user, visitor: Optional[str], payload: dict,
           today: Optional[date] = None) -> tuple[models.GroupYear, str]:
    """A new board and its edit key (shown once, to the browser that made it)."""
    year = season_year(today)
    name = _clean(payload.get("name"), MAX_NAME) or default_name(year)
    _allowed([name])
    prompts = clean_prompts(payload.get("prompts"))
    _purge_expired(db)
    if user is not None:
        if db.query(models.GroupYear.id).filter(models.GroupYear.owner_id == user.id).count() >= MEMBER_MAX:
            raise OurYearError(f"You have {MEMBER_MAX} boards. Delete one to start another.", 409)
    else:
        live = (db.query(models.GroupYear.id)
                .filter(models.GroupYear.owner_id.is_(None), models.GroupYear.visitor == visitor).count()
                if visitor else 0)
        if live >= GUEST_MAX_LIVE:
            raise OurYearError("This browser already has a few boards going. Create a free account to start more "
                               "and keep them for good.", 409)
    now = _now()
    key = secrets.token_urlsafe(24)
    board = models.GroupYear(
        token=_new_token(db), owner_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=_hash("board", key), year=year, name=name,
        prompts=json.dumps(prompts), created_at=now, updated_at=now,
        expires_at=None if user is not None else now + timedelta(days=GUEST_DAYS))
    db.add(board)
    db.commit()
    db.refresh(board)
    return board, key


def is_owner(board: models.GroupYear, user, key) -> bool:
    if user is not None and board.owner_id == user.id:
        return True
    return board.owner_id is None and _key_ok(board.key_hash, "board", key)


def update(db: Session, board: models.GroupYear, user, payload: dict) -> models.GroupYear:
    """The maker renames the board, changes the questions, or closes and reopens answering."""
    if not is_owner(board, user, payload.get("key")):
        raise OurYearError("Only the person who started this board can change it.", 403)
    if payload.get("name") is not None:
        name = _clean(payload.get("name"), MAX_NAME) or default_name(board.year)
        _allowed([name])
        board.name = name
    if payload.get("prompts") is not None:
        prompts = clean_prompts(payload.get("prompts"))
        # Questions people already answered stay, so nobody's answer disappears from under them.
        answered = set()
        for answer in board.answers:
            answered.update(picks_of(answer))
        kept = [prompt for prompt in prompts_of(board) if prompt in answered and prompt not in prompts]
        if kept:
            labels = ", ".join(f'"{PROMPT_BY_ID[prompt][1]}"' for prompt in kept)
            raise OurYearError(f"Someone already answered {labels}, so it stays on the board.", 409)
        board.prompts = json.dumps(prompts)
    if payload.get("closed") is not None:
        board.closed = bool(payload.get("closed"))
    board.updated_at = _now()
    db.commit()
    db.refresh(board)
    return board


def delete(db: Session, board: models.GroupYear, user, key) -> None:
    if not is_owner(board, user, key):
        raise OurYearError("Only the person who started this board can delete it.", 403)
    db.delete(board)
    db.commit()


def count_view(db: Session, board: models.GroupYear) -> None:
    db.query(models.GroupYear).filter(models.GroupYear.id == board.id) \
        .update({models.GroupYear.views: models.GroupYear.views + 1}, synchronize_session=False)
    db.commit()


# ---------------------------------------------------------------- answers

def picks_of(answer: models.GroupYearAnswer) -> dict:
    try:
        data = json.loads(answer.picks or "{}")
    except ValueError:
        data = {}
    out = {}
    for prompt, tile in (data if isinstance(data, dict) else {}).items():
        if prompt in PROMPT_BY_ID and isinstance(tile, dict) and tile.get("title") and tile.get("kind") in title_pages.KINDS:
            out[prompt] = tile
    return out


def clean_picks(board: models.GroupYear, raw) -> dict:
    prompts = prompts_of(board)
    picks = {}
    for prompt in prompts:
        tile = top_nine.clean_tile((raw or {}).get(prompt) if isinstance(raw, dict) else None)
        if tile is None:
            continue
        wanted = PROMPT_BY_ID[prompt][2]
        if wanted is not None and tile["kind"] != wanted:
            continue  # "Best film" answered with an album is a slip of the picker, not an answer
        picks[prompt] = tile
    if len(picks) < min(MIN_PICKS, len(prompts)):
        raise OurYearError(f"Answer at least {MIN_PICKS} of the questions. You can skip the rest.")
    _allowed([part for tile in picks.values() for part in (tile["title"], tile.get("creator") or "")])
    return picks


def _name_taken(board: models.GroupYear, name: str, skip_id: Optional[int] = None) -> bool:
    folded = name.casefold()
    return any(answer.name.casefold() == folded and answer.id != skip_id for answer in board.answers)


def _dump(picks: dict) -> str:
    return json.dumps(picks, ensure_ascii=False, separators=(",", ":"))


def answer_for(board: models.GroupYear, user, key=None, answer_id=None) -> Optional[models.GroupYearAnswer]:
    """The viewer's own answer on this board: by account, else by the edit key their browser holds."""
    for answer in board.answers:
        if user is not None and answer.user_id == user.id:
            return answer
    if key is None:
        return None
    for answer in board.answers:
        if (answer_id is None or answer.id == answer_id) and answer.user_id is None and _key_ok(answer.key_hash, "answer", key):
            return answer
    return None


def add_answer(db: Session, board: models.GroupYear, user, visitor: Optional[str], payload: dict
               ) -> tuple[models.GroupYearAnswer, Optional[str]]:
    """A new answer, or the viewer's existing one changed. Returns the answer and, for a new answer
    made without an account, its edit key (shown once)."""
    if board.closed:
        raise OurYearError("The person who started this board closed it, so it isn't taking answers.", 409)
    own = answer_for(board, user, payload.get("key"), payload.get("answer_id"))
    name = _clean(payload.get("name"), MAX_PERSON)
    if user is not None and not name:
        name = user.username[:MAX_PERSON]
    if not name:
        raise OurYearError("Add your name so the group knows whose picks these are.")
    _allowed([name])
    if _name_taken(board, name, own.id if own else None):
        raise OurYearError(f"{name} has already answered. If that's you, open the board on the phone or "
                           "computer you used, or add a last initial.", 409)
    picks = clean_picks(board, payload.get("picks"))
    now = _now()
    if own is not None:
        own.name, own.picks, own.pick_count, own.updated_at = name, _dump(picks), len(picks), now
        board.updated_at = now
        db.commit()
        db.refresh(own)
        return own, None
    if len(board.answers) >= MAX_ANSWERS:
        raise OurYearError(f"This board is full ({MAX_ANSWERS} people). Start one for your own group.", 409)
    if user is None and visitor:
        from_here = sum(1 for answer in board.answers if answer.user_id is None and answer.visitor == visitor)
        if from_here >= ANSWERS_PER_BROWSER:
            raise OurYearError("A few people have already answered from this browser. Open the link on another "
                               "phone to add more.", 429)
    key = secrets.token_urlsafe(24)
    answer = models.GroupYearAnswer(
        board_id=board.id, user_id=user.id if user is not None else None,
        visitor=None if user is not None else visitor, key_hash=_hash("answer", key), name=name,
        picks=_dump(picks), pick_count=len(picks), created_at=now, updated_at=now)
    db.add(answer)
    board.updated_at = now
    db.flush()
    if board.owner_id is not None and (user is None or board.owner_id != user.id):
        _notify(db, board.owner_id, f"{name} answered {board.name}.", path_for(board))
    db.commit()
    db.refresh(answer)
    return answer, None if user is not None else key


def remove_answer(db: Session, board: models.GroupYear, answer_id: int, user, key=None, board_key=None) -> None:
    """The person who answered takes it back, or the board's maker takes it off."""
    answer = next((row for row in board.answers if row.id == answer_id), None)
    if answer is None:
        raise OurYearError("That answer isn't on this board.", 404)
    mine = (user is not None and answer.user_id == user.id) or (
        answer.user_id is None and _key_ok(answer.key_hash, "answer", key))
    if not (mine or is_owner(board, user, board_key)):
        raise OurYearError("Only the person who answered, or whoever started the board, can take an answer off.", 403)
    db.delete(answer)
    db.commit()


def _notify(db: Session, user_id: int, message: str, link: str) -> None:
    unread = db.query(models.Notification.id).filter(
        models.Notification.user_id == user_id, models.Notification.type == NOTE_TYPE,
        models.Notification.read_at.is_(None)).first()
    if unread is not None:
        return  # one waiting note is enough; the board has the rest
    db.add(models.Notification(user_id=user_id, type=NOTE_TYPE, message=message[:250], link=link))


def claim(db: Session, user, boards, answers) -> dict:
    """Boards and answers this browser made before signing up move into the account."""
    moved_boards, moved_answers = [], []
    for link in (boards if isinstance(boards, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        board = by_token(db, link.get("token"), lock=True)
        if board is None or board.owner_id is not None or not _key_ok(board.key_hash, "board", link.get("key")):
            continue
        if db.query(models.GroupYear.id).filter(models.GroupYear.owner_id == user.id).count() >= MEMBER_MAX:
            break
        board.owner_id, board.visitor, board.expires_at = user.id, None, None
        db.flush()
        moved_boards.append(board.token)
    for link in (answers if isinstance(answers, list) else [])[:CLAIM_MAX]:
        if not isinstance(link, dict):
            continue
        board = by_token(db, link.get("token"))
        if board is None:
            continue
        if any(row.user_id == user.id for row in board.answers):
            continue  # already answered with this account; the older guest answer stays as it was
        answer = next((row for row in board.answers if row.id == link.get("id") and row.user_id is None
                       and _key_ok(row.key_hash, "answer", link.get("key"))), None)
        if answer is None:
            continue
        answer.user_id, answer.visitor = user.id, None
        db.flush()
        moved_answers.append({"token": board.token, "id": answer.id})
    if moved_boards or moved_answers:
        db.commit()
    return {"boards": moved_boards, "answers": moved_answers}


def keep(db: Session, user, answer: models.GroupYearAnswer) -> dict:
    """Put the titles from the member's own answer into their library, finished. Titles they have stay as they are."""
    from . import browse, pick
    from .progress import lock_progress_owner
    lock_progress_owner(db, user.id)
    added, existing, seen = [], [], set()
    for tile in picks_of(answer).values():
        if identity(tile) in seen:
            continue
        seen.add(identity(tile))
        entry = {"kind": tile["kind"], "title": tile["title"], "year": tile.get("year"),
                 "creator": tile.get("creator"), "extra": {}}
        if tile["kind"] in browse.TITLE_KIND_TO_KIND:
            state, record = browse.add_to_library(db, user, browse.TITLE_KIND_TO_KIND[tile["kind"]], entry,
                                                  tile.get("image"), finished=True)
        else:
            state, record = pick.add_to_library(db, user, entry, tile.get("image"), finished=True)
        (added if state == "created" else existing).append({"title": record.title, "kind": tile["kind"]})
    db.commit()
    return {"added": added, "existing": existing}


# ---------------------------------------------------------------- what the board says

def summary(board: models.GroupYear, answers: list) -> dict:
    """Prompt by prompt, the answers grouped where they match; the title that came up most; the closest pair.

    Pure: reads the board and its answers, writes nothing.
    """
    prompts = prompts_of(board)
    people = [{"id": answer.id, "name": answer.name, "picks": picks_of(answer)} for answer in answers]
    sections = []
    totals: dict = {}
    for prompt in prompts:
        groups: dict = {}
        order = []
        for person in people:
            tile = person["picks"].get(prompt)
            if not tile:
                continue
            key = identity(tile)
            if key not in groups:
                groups[key] = {"tile": tile, "names": [], "ids": []}
                order.append(key)
            groups[key]["names"].append(person["name"])
            groups[key]["ids"].append(person["id"])
            total = totals.setdefault(key, {"tile": tile, "names": [], "prompts": []})
            if person["name"] not in total["names"]:
                total["names"].append(person["name"])
            if prompt not in total["prompts"]:
                total["prompts"].append(prompt)
        rows = sorted((groups[key] for key in order), key=lambda group: -len(group["names"]))
        _, label, kind, hint = PROMPT_BY_ID[prompt]
        sections.append({"id": prompt, "label": label, "kind": kind, "hint": hint, "groups": rows,
                         "answered": sum(len(group["names"]) for group in rows)})
    top = None
    for key, total in totals.items():
        if len(total["names"]) >= 2 and (top is None or len(total["names"]) > len(top["names"])):
            top = total
    pair = None
    for index, first in enumerate(people):
        mine = {identity(tile) for tile in first["picks"].values()}
        for second in people[index + 1:]:
            shared = mine & {identity(tile) for tile in second["picks"].values()}
            if shared and (pair is None or len(shared) > pair["count"]):
                titles = [totals[key]["tile"]["title"] for key in shared if key in totals]
                pair = {"names": [first["name"], second["name"]], "count": len(shared), "titles": sorted(titles)}
    # A board where nobody agreed still has a story: how many different titles came up.
    return {"prompts": sections, "people": [{"id": person["id"], "name": person["name"],
                                              "count": len(person["picks"])} for person in people],
            "top": top, "pair": pair, "titles": len(totals)}


def credit(db: Session, board: models.GroupYear) -> Optional[tuple[str, str]]:
    if board.owner_id is None:
        return None
    from .public_profiles import profile_path
    row = (db.query(models.User, models.PublicProfile)
           .outerjoin(models.PublicProfile, models.PublicProfile.user_id == models.User.id)
           .filter(models.User.id == board.owner_id, models.User.is_active == True).first())  # noqa: E712
    if row is None:
        return None
    user, profile = row
    if profile is not None and profile.enabled:
        return user.username, profile_path(user)
    return None


def ordered_answers(db: Session, board: models.GroupYear) -> list:
    return (db.query(models.GroupYearAnswer).filter(models.GroupYearAnswer.board_id == board.id)
            .order_by(models.GroupYearAnswer.created_at.asc(), models.GroupYearAnswer.id.asc()).all())


def fingerprint(board: models.GroupYear, answers: list) -> str:
    parts = [board.id, board.name, board.prompts, board.year,
             [(answer.id, answer.name, answer.picks) for answer in answers]]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def public_state(db: Session, board: models.GroupYear, answers: Optional[list] = None) -> dict:
    """What anyone with the link may read: the questions, everyone's answers by the names they typed, the summary."""
    answers = ordered_answers(db, board) if answers is None else answers
    named = credit(db, board)
    return {
        "token": board.token, "path": path_for(board), "year": board.year, "name": board.name,
        "closed": bool(board.closed), "member": board.owner_id is not None,
        "by": named[0] if named else None, "by_url": named[1] if named else None,
        "prompts": [{"id": prompt, "label": PROMPT_BY_ID[prompt][1], "kind": PROMPT_BY_ID[prompt][2],
                     "hint": PROMPT_BY_ID[prompt][3]} for prompt in prompts_of(board)],
        "summary": summary(board, answers), "views": board.views or 0,
        "full": len(answers) >= MAX_ANSWERS, "version": fingerprint(board, answers),
    }


def own_answer_state(answer: Optional[models.GroupYearAnswer]) -> Optional[dict]:
    if answer is None:
        return None
    return {"id": answer.id, "name": answer.name, "picks": picks_of(answer), "member": answer.user_id is not None}


def owner_reply(board: models.GroupYear, key: Optional[str] = None) -> dict:
    reply = {"token": board.token, "path": path_for(board), "url": f"https://omnitrackr.xyz{path_for(board)}",
             "member": board.owner_id is not None, "year": board.year, "name": board.name,
             "prompts": prompts_of(board), "closed": bool(board.closed),
             "expires_at": board.expires_at.isoformat() + "Z" if board.expires_at else None}
    if key:
        reply["key"] = key
    return reply


def mine(db: Session, user) -> list[dict]:
    """Boards the member started and boards they answered, newest first."""
    started = db.query(models.GroupYear).filter(models.GroupYear.owner_id == user.id).all()
    answered_ids = [row.board_id for row in db.query(models.GroupYearAnswer.board_id)
                    .filter(models.GroupYearAnswer.user_id == user.id).all()]
    joined = (db.query(models.GroupYear).filter(models.GroupYear.id.in_(answered_ids)).all() if answered_ids else [])
    boards = {board.id: board for board in started + joined}
    out = []
    for board in sorted(boards.values(), key=lambda row: (row.updated_at or row.created_at), reverse=True):
        if by_token(db, board.token) is None:
            continue
        count = db.query(models.GroupYearAnswer.id).filter(models.GroupYearAnswer.board_id == board.id).count()
        out.append({"token": board.token, "path": path_for(board), "name": board.name, "year": board.year,
                    "answers": count, "started": board.owner_id == user.id, "closed": bool(board.closed)})
    return out[:MEMBER_MAX * 2]
