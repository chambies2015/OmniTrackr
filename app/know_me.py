""""How well do you know my taste?" (/know-me): a ten-question quiz written from a member's own library.

A member makes a quiz once. The questions come from their library ("Which did Maya rate higher?", "Which one isn't
in her library?", "How many has she finished?") and are kept on the quiz, so a later change to the library doesn't
change the answers under someone halfway through. Anyone with the link can play, with or without an account, and
their score goes on the quiz's board under the name they type.

Rules worth knowing before changing anything here:

* Only shelves the member shows and doesn't keep private are read (ranking_shares._shareable), on every build.
* Questions are built by ``build`` from plain dicts, so the guest sample and the tests use the same code path.
* The answer and the reveal line never go to a player before they answer: ``public_questions`` drops them and
  ``check`` answers one question at a time. A finished play is scored again on the server from all its choices.
* People without an account are capped per address and quiz (``GUEST_PER_ADDRESS``) through a keyed hash of the
  address (``guest_mark``), never the address itself. Members play once per quiz.
* "New questions" bumps ``version`` and deletes the old plays, after the member confirms; nothing else deletes plays
  except the owner removing one from the board, or the quiz itself going.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import re
import secrets
from datetime import date, datetime, timezone
from typing import Callable, Iterable, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models

BASE_PATH = "/know-me"
NAME_MAX = 40
QUESTIONS_TARGET = 10
QUESTIONS_MIN = 6
QUESTIONS_KEEP_MIN = 5        # the owner can take questions out down to this many
ROWS_PER_SHELF = 400
PLAYS_MAX = 500               # plays kept on one quiz
GUEST_PER_ADDRESS = 3         # plays one address can put on one quiz's board without an account
BOARD_SIZE = 20
# The holiday offer on the member home, before they've made a quiz (a quiz they made shows any time).
OFFER_FROM = date(2026, 12, 4)
OFFER_UNTIL = date(2027, 1, 10)
NOTE_TYPE = "know_me_played"

FORMAT_LABEL = {"movies": "Films", "tv-shows": "TV shows", "anime": "Anime", "video-games": "Games", "music": "Albums",
                "books": "Books", "manga": "Manga", "podcasts": "Podcasts", "audiobooks": "Audiobooks"}
ONE = {"movies": "film", "tv-shows": "show", "anime": "anime", "video-games": "game", "music": "album",
       "books": "book", "manga": "manga", "podcasts": "podcast", "audiobooks": "audiobook"}
MANY = {"movies": "films", "tv-shows": "shows", "anime": "anime", "video-games": "games", "music": "albums",
        "books": "books", "manga": "manga", "podcasts": "podcasts", "audiobooks": "audiobooks"}
# "Has Maya ___ it?"
DONE_VERB = {"movies": "seen", "tv-shows": "finished", "anime": "finished", "video-games": "finished",
             "music": "listened to", "books": "read", "manga": "read", "audiobooks": "finished"}
ESSENTIALS_FORMAT = {"movies": "movies", "tv-shows": "tv", "anime": "anime", "video-games": "games", "music": "music",
                     "books": "books", "manga": "manga", "podcasts": "podcasts", "audiobooks": "audiobooks"}
FEELINGS = (  # (label, hint, lowest score that counts), best first
    ("Loved it", "8 to 10", 8.0),
    ("Liked it", "6 to 7.5", 6.0),
    ("It was fine", "4 to 5.5", 4.0),
    ("Not for them", "under 4", 0.0),
)
FINISHED_BANDS = ((0, "Fewer than 25"), (25, "25 to 99"), (100, "100 to 299"), (300, "300 or more"))
# Stored questions carry this in place of the quiz's name, so renaming the quiz renames every question.
NAME_MARK = "\x01"
GAP = 1.5                     # how far apart two scores must be before "which did they rate higher" is fair

CONTACT = (re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE),
           re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
           re.compile(r"\b[a-z0-9-]+\.(?:com|net|org|io|co|xyz|gg|me|ly|app|link|site|info|biz|ru|cn|tk)\b", re.IGNORECASE),
           re.compile(r"(?:\+?\d[\s().-]*){9,}"))


class QuizError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def clean_name(value, limit: int = NAME_MAX) -> str:
    text = " ".join(str(value or "").split())
    text = re.sub(r"[\x00-\x1f\x7f<>]", "", text)
    return text[:limit].strip()


def has_contact(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in CONTACT)


def plural(number: int, one: str, many: Optional[str] = None) -> str:
    return f"{number} {one if number == 1 else (many or one + 's')}"


def score_text(value) -> str:
    return f"{float(value):.1f}".rstrip("0").rstrip(".")


def _normal(title) -> str:
    from .for_you import normalize_title
    return normalize_title(title)


# ---------------------------------------------------------------- reading the library

def _categories() -> dict:
    from .check_in import CATEGORIES
    return CATEGORIES


def shelves(user) -> list[str]:
    """Shelves the quiz may read: shown in the library and not kept private."""
    from .ranking_shares import _shareable
    return [category for category in _categories() if _shareable(user, category)]


def library_items(db: Session, user) -> list[dict]:
    """[{category, id, title, year, creator, rating, done, image}] from the shelves the quiz may read."""
    from . import rankings
    items = []
    for category in shelves(user):
        model, done_field, _label, _button = _categories()[category]
        rows = (db.query(model).filter(model.user_id == user.id, model.title.isnot(None), func.trim(model.title) != "")
                .order_by(model.id.desc()).limit(ROWS_PER_SHELF).all())
        for row in rows:
            try:
                card = rankings.card(category, row)
            except Exception:
                continue
            title = (card.get("title") or "").replace(NAME_MARK, "").strip()
            if not title:
                continue
            rating = getattr(row, "rating", None)
            try:
                rating = float(rating) if rating is not None else None
            except (TypeError, ValueError):
                rating = None
            if rating is not None and not (0 < rating <= 10):
                rating = None
            items.append({"category": category, "id": row.id, "title": title, "year": card.get("year"),
                          "creator": card.get("creator"), "rating": rating,
                          "done": bool(getattr(row, done_field, False)), "image": card.get("image")})
    return items


def decoys_for(category: str) -> list[dict]:
    """Well-known titles of one format (the Essential 100 lists), for "which one isn't in their library"."""
    from . import essentials
    fmt = ESSENTIALS_FORMAT.get(category)
    data = essentials._load().get(fmt) if fmt else None
    if not data:
        return []
    return [{"title": item["title"], "year": item.get("year")} for item in data["items"] if item.get("title")]


# ---------------------------------------------------------------- building questions

def _option(item: dict, *, image: bool = True) -> dict:
    option = {"label": item["title"]}
    if item.get("year"):
        option["sub"] = str(item["year"])
    if image and item.get("image"):
        option["image"] = item["image"]
    return option


def _options(items: list[dict]) -> list[dict]:
    """Covers only when every option has one, so a missing picture never gives the answer away."""
    with_art = all(item.get("image") for item in items)
    return [_option(item, image=with_art) for item in items]


def _question(kind: str, prompt: str, options: list[dict], answer: int, reveal: str, *, category: str = "",
              image: Optional[str] = None, fixed: bool = False) -> dict:
    question = {"type": kind, "prompt": prompt, "options": options, "answer": answer, "reveal": reveal}
    if category:
        question["format"] = FORMAT_LABEL.get(category, "")
    if image:
        question["image"] = image
    if fixed:
        question["fixed"] = True
    return question


def _shuffled(rng: random.Random, items: list[dict], answer_item: dict) -> tuple[list[dict], int]:
    order = list(items)
    rng.shuffle(order)
    return order, order.index(answer_item)


class _Builder:
    def __init__(self, items: list[dict], name: str, seed: int, decoys: Callable[[str], list[dict]]):
        self.rng = random.Random(seed)
        self.name = name or "They"
        self.items = items
        self.decoys = decoys
        self.used: set[tuple[str, int]] = set()
        self.by_shelf: dict[str, list[dict]] = {}
        for item in items:
            self.by_shelf.setdefault(item["category"], []).append(item)

    def _free(self, pool: Iterable[dict]) -> list[dict]:
        return [item for item in pool if (item["category"], item["id"]) not in self.used]

    def _use(self, *items: dict) -> None:
        for item in items:
            self.used.add((item["category"], item["id"]))

    def _rated(self, category: Optional[str] = None) -> list[dict]:
        pool = self.by_shelf.get(category, []) if category else self.items
        return [item for item in self._free(pool) if item.get("rating")]

    def _shelves_with(self, minimum: int, rated: bool = True) -> list[str]:
        shelves = [category for category in self.by_shelf
                   if len(self._rated(category) if rated else self._free(self.by_shelf[category])) >= minimum]
        self.rng.shuffle(shelves)
        return shelves

    def higher(self) -> Optional[dict]:
        for category in self._shelves_with(2):
            pool = self._rated(category)
            self.rng.shuffle(pool)
            for first in pool:
                partners = [item for item in pool if item is not first and abs(item["rating"] - first["rating"]) >= GAP]
                if not partners:
                    continue
                second = self.rng.choice(partners)
                winner = first if first["rating"] > second["rating"] else second
                pair, answer = _shuffled(self.rng, [first, second], winner)
                self._use(first, second)
                return _question(
                    "higher", f"Which did {self.name} rate higher?", _options(pair), answer,
                    f"{first['title']}: {score_text(first['rating'])}/10. "
                    f"{second['title']}: {score_text(second['rating'])}/10.", category=category)
        return None

    def extreme(self, highest: bool) -> Optional[dict]:
        for category in self._shelves_with(4):
            pool = sorted(self._rated(category), key=lambda item: item["rating"], reverse=highest)
            # A pick from the top (or bottom) few, then three that are clearly lower (or higher).
            head = pool[:max(1, len(pool) // 4)]
            pick = self.rng.choice(head)
            if highest:
                rest = [item for item in pool if item["rating"] <= pick["rating"] - GAP]
            else:
                rest = [item for item in pool if item["rating"] >= pick["rating"] + GAP]
            if len(rest) < 3:
                continue
            others = self.rng.sample(rest, 3)
            options, answer = _shuffled(self.rng, [pick, *others], pick)
            self._use(pick, *others)
            word = "highest" if highest else "lowest"
            return _question(
                "highest" if highest else "lowest",
                f"Which of these {MANY[category]} did {self.name} rate {word}?", _options(options), answer,
                f"{pick['title']} got {score_text(pick['rating'])}/10. The others: "
                + ", ".join(f"{item['title']} {score_text(item['rating'])}" for item in others) + ".",
                category=category)
        return None

    def feeling(self) -> Optional[dict]:
        pool = self._rated()
        if not pool:
            return None
        # Strong feelings make better questions than a pile of sevens.
        weights = [1 + abs(item["rating"] - 6.5) for item in pool]
        pick = self.rng.choices(pool, weights=weights, k=1)[0]
        answer = next(index for index, (_l, _h, floor) in enumerate(FEELINGS) if pick["rating"] >= floor)
        self._use(pick)
        return _question(
            "feeling", f"What did {self.name} think of {pick['title']}?",
            [{"label": label, "sub": hint} for label, hint, _floor in FEELINGS], answer,
            f"{self.name} gave it {score_text(pick['rating'])}/10.", category=pick["category"],
            image=pick.get("image"), fixed=True)

    def finished(self) -> Optional[dict]:
        pool = [item for item in self._free(self.items) if item["category"] in DONE_VERB]
        done = [item for item in pool if item["done"]]
        waiting = [item for item in pool if not item["done"]]
        if not done and not waiting:
            return None
        side = done if (done and (not waiting or self.rng.random() < 0.5)) else waiting
        pick = self.rng.choice(side)
        self._use(pick)
        verb = DONE_VERB[pick["category"]]
        reveal = (f"Yes, {pick['title']} is marked as done." if pick["done"]
                  else f"Not yet. {pick['title']} is still on the list.")
        return _question(
            "finished", f"Has {self.name} {verb} {pick['title']}?",
            [{"label": "Yes"}, {"label": "Not yet", "sub": "It's on the list"}], 0 if pick["done"] else 1, reveal,
            category=pick["category"], image=pick.get("image"), fixed=True)

    def stranger(self) -> Optional[dict]:
        for category in self._shelves_with(3, rated=False):
            owned = {_normal(item["title"]) for item in self.by_shelf[category]}
            outside = [item for item in self.decoys(category) if _normal(item["title"]) not in owned]
            if not outside:
                continue
            decoy = dict(self.rng.choice(outside), category=category, id=-1)
            mine = self.rng.sample(self._free(self.by_shelf[category]), 3)
            options, answer = _shuffled(self.rng, [*mine, decoy], decoy)
            self._use(*mine)
            return _question(
                "stranger", f"Which of these {MANY[category]} is not in {self.name}'s library?",
                [_option(item, image=False) for item in options], answer,
                f"{decoy['title']} isn't there. The other three are.", category=category)
        return None

    def most(self, counts: dict) -> Optional[dict]:
        shelves = [(category, total) for category, (total, _done) in counts.items() if total]
        if len(shelves) < 2:
            return None
        shelves.sort(key=lambda entry: -entry[1])
        if len(shelves) > 1 and shelves[0][1] == shelves[1][1]:
            return None
        top = shelves[0]
        others = shelves[1:]
        self.rng.shuffle(others)
        chosen = [top, *others[:3]]
        options, answer = _shuffled(self.rng, chosen, top)
        reveal = ", ".join(f"{plural(total, ONE[category], MANY[category])}" for category, total in
                           sorted(chosen, key=lambda entry: -entry[1])) + "."
        return _question("most", f"What does {self.name} have the most of?",
                         [{"label": FORMAT_LABEL[category]} for category, _total in options], answer,
                         reveal[:1].upper() + reveal[1:])

    def finished_count(self, counts: dict) -> Optional[dict]:
        finished = sum(done for _total, done in counts.values())
        if not finished:
            return None
        answer = max(index for index, (floor, _label) in enumerate(FINISHED_BANDS) if finished >= floor)
        return _question("count", f"How many titles has {self.name} finished, counting everything?",
                         [{"label": label} for _floor, label in FINISHED_BANDS], answer,
                         f"{plural(finished, 'title')} so far.", fixed=True)


def build(items: list[dict], counts: dict, name: str, seed: int,
          decoys: Callable[[str], list[dict]] = decoys_for) -> list[dict]:
    """Up to ten questions, in a shuffled order. ``counts`` is {category: (total, finished)}."""
    maker = _Builder(items, name, seed, decoys)
    wanted = [maker.higher, maker.feeling, maker.stranger, lambda: maker.extreme(True), maker.finished,
              lambda: maker.most(counts), maker.higher, lambda: maker.extreme(False), maker.feeling, maker.stranger,
              lambda: maker.finished_count(counts), maker.finished]
    questions = []
    for make in wanted:
        if len(questions) >= QUESTIONS_TARGET:
            break
        question = make()
        if question is not None:
            questions.append(question)
    # Short? Top up with more of the kinds a small rated library can still make.
    for make in (maker.higher, maker.feeling, maker.finished, maker.higher, maker.feeling, maker.finished):
        if len(questions) >= QUESTIONS_TARGET:
            break
        question = make()
        if question is not None:
            questions.append(question)
    maker.rng.shuffle(questions)
    # Open on a question about a title, not on counting the library.
    if questions and questions[0]["type"] in ("count", "most"):
        swap = next((index for index, question in enumerate(questions)
                     if question["type"] not in ("count", "most")), 0)
        questions[0], questions[swap] = questions[swap], questions[0]
    return questions


def counts_of(items: list[dict]) -> dict:
    counts: dict[str, list[int]] = {}
    for item in items:
        entry = counts.setdefault(item["category"], [0, 0])
        entry[0] += 1
        entry[1] += 1 if item["done"] else 0
    return {category: tuple(entry) for category, entry in counts.items()}


def library_counts(db: Session, user) -> dict:
    """{category: (total, finished)} over every row on the shelves the quiz may read (not just the newest few)."""
    from sqlalchemy import case
    counts = {}
    for category in shelves(user):
        model, done_field, _label, _button = _categories()[category]
        total, finished = db.query(
            func.count(model.id), func.sum(case((getattr(model, done_field) == True, 1), else_=0))  # noqa: E712
        ).filter(model.user_id == user.id).one()
        if total:
            counts[category] = (int(total or 0), int(finished or 0))
    return counts


def draft(db: Session, user, seed: Optional[int] = None) -> tuple[list[dict], int]:
    """Questions for this member from their library as it is now (with NAME_MARK for their name), and the seed."""
    seed = seed if isinstance(seed, int) and 0 < seed < 2 ** 31 else secrets.randbelow(2 ** 31 - 1) + 1
    items = library_items(db, user)
    return build(items, library_counts(db, user), NAME_MARK, seed), seed


def named(questions: list[dict], name: str) -> list[dict]:
    """Stored questions with the quiz's name put in."""
    out = []
    for question in questions:
        question = dict(question)
        for key in ("prompt", "reveal"):
            if isinstance(question.get(key), str):
                question[key] = question[key].replace(NAME_MARK, name)
        out.append(question)
    return out


def public_questions(questions: list[dict]) -> list[dict]:
    """What a player's browser gets: no answers, no reveal lines."""
    keep = ("type", "prompt", "options", "format", "image", "fixed")
    return [{key: question[key] for key in keep if key in question} for question in questions]


# ---------------------------------------------------------------- the stored quiz

def questions_of(quiz) -> list[dict]:
    try:
        data = json.loads(quiz.questions or "[]")
    except (TypeError, ValueError):
        return []
    return [entry for entry in data if isinstance(entry, dict) and isinstance(entry.get("options"), list)
            and isinstance(entry.get("answer"), int) and 0 <= entry["answer"] < len(entry["options"])]


def _closed_labels(owner) -> set[str]:
    """Format labels of shelves the owner has since hidden or made private."""
    if owner is None:
        return set(FORMAT_LABEL.values())
    open_now = set(shelves(owner))
    return {label for category, label in FORMAT_LABEL.items() if category not in open_now}


def _touches(question: dict, closed: set[str]) -> bool:
    if question.get("format") in closed:
        return True
    # "What do they have the most of?" names formats in its options and counts them in its reveal.
    return question.get("type") == "most" and any(option.get("label") in closed for option in question["options"])


def live_questions(db: Session, quiz) -> list[dict]:
    """The questions players get: the stored set minus any about a shelf the owner has hidden or made private
    since the quiz was made. Questions are written once, so a shelf closed later has to be left out here."""
    questions = questions_of(quiz)
    closed = _closed_labels(db.get(models.User, quiz.user_id))
    if not closed:
        return questions
    return [question for question in questions if not _touches(question, closed)]


def closed_count(db: Session, quiz) -> int:
    return len(questions_of(quiz)) - len(live_questions(db, quiz))


def mine(db: Session, user_id: int) -> Optional[models.KnowMeQuiz]:
    return db.query(models.KnowMeQuiz).filter(models.KnowMeQuiz.user_id == user_id).first()


def by_token(db: Session, token) -> Optional[models.KnowMeQuiz]:
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,40}", token):
        return None
    quiz = db.query(models.KnowMeQuiz).filter(models.KnowMeQuiz.token == token).first()
    if quiz is None:
        return None
    owner = db.get(models.User, quiz.user_id)
    return quiz if owner is not None and owner.is_active else None


def path_for(quiz) -> Optional[str]:
    return f"{BASE_PATH}/q/{quiz.token}" if quiz is not None and quiz.token else None


def url_for(quiz) -> Optional[str]:
    path = path_for(quiz)
    if not path:
        return None
    from .digest import app_url
    return f"{app_url()}{path}"


def _new_token() -> str:
    return secrets.token_urlsafe(18)


def make(db: Session, user, *, name=None, seed: Optional[int] = None, now: Optional[datetime] = None):
    """Make the member's quiz (or, if they have one, give it fresh questions and an empty board)."""
    now = now or _now()
    display = clean_name(name) or clean_name(user.username)
    if has_contact(display):
        raise QuizError("The name can't have a link, an email address or a phone number.", 422)
    questions, seed = draft(db, user, seed)
    if len(questions) < QUESTIONS_MIN:
        raise QuizError("Your library needs a few more rated titles before there are enough questions. Rate ten or "
                        "so and try again.", 409)
    quiz = mine(db, user.id)
    if quiz is None:
        quiz = models.KnowMeQuiz(user_id=user.id, token=_new_token(), name=display, seed=seed, version=1,
                                 questions=json.dumps(questions), plays_seen=0, opened=0, created_at=now,
                                 updated_at=now)
        db.add(quiz)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise QuizError("You made your quiz in another tab. Reload to see it.", 409)
        return quiz, True
    db.query(models.KnowMePlay).filter(models.KnowMePlay.quiz_id == quiz.id).delete(synchronize_session=False)
    quiz.name = display
    quiz.seed = seed
    quiz.version = int(quiz.version or 1) + 1
    quiz.questions = json.dumps(questions)
    quiz.plays_seen = 0
    quiz.updated_at = now
    if quiz.token is None:
        quiz.token = _new_token()
    db.flush()
    return quiz, False


def rename(db: Session, quiz, name, now: Optional[datetime] = None) -> None:
    display = clean_name(name)
    if not display:
        raise QuizError("Add a name for people to see.", 422)
    if has_contact(display):
        raise QuizError("The name can't have a link, an email address or a phone number.", 422)
    quiz.name = display
    quiz.updated_at = now or _now()
    db.flush()


def drop_question(db: Session, quiz, index: int, now: Optional[datetime] = None) -> None:
    questions = questions_of(quiz)
    if not 0 <= index < len(questions):
        raise QuizError("That question isn't on your quiz.", 404)
    if len(questions) <= QUESTIONS_KEEP_MIN:
        raise QuizError(f"A quiz needs at least {QUESTIONS_KEEP_MIN} questions. Make a new set instead.", 409)
    if db.query(models.KnowMePlay.id).filter(models.KnowMePlay.quiz_id == quiz.id).first() is not None:
        raise QuizError("People have already played, so the questions are fixed now. Make a new set to change them.",
                        409)
    del questions[index]
    quiz.questions = json.dumps(questions)
    quiz.updated_at = now or _now()
    db.flush()


def link(db: Session, quiz, on: bool, now: Optional[datetime] = None) -> None:
    quiz.token = _new_token() if on else None
    quiz.updated_at = now or _now()
    db.flush()


def delete(db: Session, quiz) -> None:
    db.delete(quiz)
    db.flush()


# ---------------------------------------------------------------- playing

def check(quiz, index: int, choice: int, questions: Optional[list[dict]] = None) -> dict:
    """One answer: was it right, which was right, and the line that explains it."""
    questions = questions_of(quiz) if questions is None else questions
    if not 0 <= index < len(questions):
        raise QuizError("That question isn't on this quiz anymore. Reload to start again.", 409)
    question = named([questions[index]], quiz.name)[0]
    if not 0 <= choice < len(question["options"]):
        raise QuizError("Pick one of the answers.", 422)
    return {"correct": choice == question["answer"], "answer": question["answer"], "reveal": question.get("reveal", "")}


def score(quiz, choices: list, questions: Optional[list[dict]] = None) -> tuple[int, int]:
    questions = questions_of(quiz) if questions is None else questions
    if len(choices) != len(questions):
        raise QuizError("The quiz changed while you were playing. Reload to start again.", 409)
    right = sum(1 for question, choice in zip(questions, choices)
                if isinstance(choice, int) and not isinstance(choice, bool) and choice == question["answer"])
    return right, len(questions)


def _mark(address: str, quiz) -> str:
    from .auth import SECRET_KEY
    key = SECRET_KEY.encode() if isinstance(SECRET_KEY, str) else SECRET_KEY
    return hmac.new(key, f"know-me-guest|{quiz.id}|{address}".encode(), hashlib.sha256).hexdigest()[:32]


def play_of(db: Session, quiz, user) -> Optional[models.KnowMePlay]:
    if user is None:
        return None
    return db.query(models.KnowMePlay).filter_by(quiz_id=quiz.id, player_id=user.id).first()


def finish(db: Session, quiz, choices: list, *, user=None, guest_name=None, address: str = "",
           now: Optional[datetime] = None) -> tuple[models.KnowMePlay, int]:
    """Put a finished play on the board. Returns (play, place on the board counting ties as one place)."""
    now = now or _now()
    owner = db.get(models.User, quiz.user_id)
    if owner is None or not owner.is_active or quiz.token is None:
        raise QuizError("This quiz isn't here anymore.", 404)
    right, total = score(quiz, choices, live_questions(db, quiz))
    if total == 0:
        raise QuizError("This quiz has no questions left to play.", 409)
    if user is not None:
        if user.id == owner.id:
            raise QuizError("This is your own quiz. Send the link to people who think they know you.", 403)
        if play_of(db, quiz, user) is not None:
            raise QuizError("You've played this one already. Your first score stays on the board.", 409)
        name, mark = clean_name(user.username), None
    else:
        name = clean_name(guest_name)
        if not name:
            raise QuizError("Add your name for the board.", 422)
        if has_contact(name):
            raise QuizError("Your name can't have a link, an email address or a phone number.", 422)
        mark = _mark(address or "unknown", quiz)
    db.query(models.KnowMeQuiz).filter(models.KnowMeQuiz.id == quiz.id).with_for_update().first()
    if mark is not None:
        mine_so_far = db.query(func.count(models.KnowMePlay.id)).filter(
            models.KnowMePlay.quiz_id == quiz.id, models.KnowMePlay.guest_mark == mark).scalar() or 0
        if mine_so_far >= GUEST_PER_ADDRESS:
            raise QuizError("You've put a few scores on this board already. Make a free account to play again.", 429)
    total_plays = db.query(func.count(models.KnowMePlay.id)).filter(models.KnowMePlay.quiz_id == quiz.id).scalar() or 0
    if total_plays >= PLAYS_MAX:
        raise QuizError("This board is full.", 409)
    play = models.KnowMePlay(quiz_id=quiz.id, version=int(quiz.version or 1), player_id=user.id if user else None,
                             guest_name=None if user is not None else name, guest_mark=mark, score=right, total=total,
                             hidden=False, created_at=now)
    db.add(play)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise QuizError("You finished this quiz in another tab already.", 409)
    better = db.query(func.count(models.KnowMePlay.id)).filter(
        models.KnowMePlay.quiz_id == quiz.id, models.KnowMePlay.hidden == False,  # noqa: E712
        models.KnowMePlay.score > right).scalar() or 0
    _notify(db, owner.id, f"{name} got {right} of {total} on your taste quiz.")
    return play, int(better) + 1


def _notify(db: Session, user_id: int, message: str) -> None:
    unread = db.query(models.Notification.id).filter(
        models.Notification.user_id == user_id, models.Notification.type == NOTE_TYPE,
        models.Notification.read_at.is_(None)).first()
    if unread is not None:
        return  # one waiting note is enough; the board has the rest
    db.add(models.Notification(user_id=user_id, type=NOTE_TYPE, message=message[:250], link=BASE_PATH))


def _names(db: Session, plays) -> dict:
    ids = {play.player_id for play in plays if play.player_id}
    if not ids:
        return {}
    return dict(db.query(models.User.id, models.User.username).filter(models.User.id.in_(ids)).all())


def board(db: Session, quiz, *, limit: int = BOARD_SIZE, include_hidden: bool = False) -> list[dict]:
    query = db.query(models.KnowMePlay).filter(models.KnowMePlay.quiz_id == quiz.id)
    if not include_hidden:
        query = query.filter(models.KnowMePlay.hidden == False)  # noqa: E712
    plays = query.order_by(models.KnowMePlay.score.desc(), models.KnowMePlay.created_at.asc(),
                           models.KnowMePlay.id.asc()).limit(limit).all()
    names = _names(db, plays)
    out, place, last = [], 0, None
    for index, play in enumerate(plays):
        if play.score != last:
            place, last = index + 1, play.score
        out.append({"id": play.id, "name": names.get(play.player_id) if play.player_id else play.guest_name,
                    "member": bool(play.player_id), "score": int(play.score), "total": int(play.total),
                    "place": place, "hidden": bool(play.hidden)})
    return out


def stats(db: Session, quiz) -> dict:
    plays, average, best = db.query(func.count(models.KnowMePlay.id), func.avg(models.KnowMePlay.score),
                                    func.max(models.KnowMePlay.score)).filter(
        models.KnowMePlay.quiz_id == quiz.id, models.KnowMePlay.hidden == False).one()  # noqa: E712
    return {"plays": int(plays or 0), "average": round(float(average), 1) if average is not None else None,
            "best": int(best) if best is not None else None, "total": len(live_questions(db, quiz))}


def beaten_by(db: Session, quiz, right: int) -> dict:
    """How a score compares: how many people on the board it beat, out of how many others."""
    others = db.query(func.count(models.KnowMePlay.id)).filter(
        models.KnowMePlay.quiz_id == quiz.id, models.KnowMePlay.hidden == False).scalar() or 0  # noqa: E712
    below = db.query(func.count(models.KnowMePlay.id)).filter(
        models.KnowMePlay.quiz_id == quiz.id, models.KnowMePlay.hidden == False,  # noqa: E712
        models.KnowMePlay.score < right).scalar() or 0
    return {"others": max(0, int(others) - 1), "beat": int(below)}


def set_hidden(db: Session, quiz, play_id: int, hidden: bool) -> None:
    play = db.query(models.KnowMePlay).filter_by(id=play_id, quiz_id=quiz.id).first()
    if play is None:
        raise QuizError("That score isn't on your board.", 404)
    play.hidden = hidden
    db.flush()


def remove_play(db: Session, quiz, play_id: int) -> None:
    play = db.query(models.KnowMePlay).filter_by(id=play_id, quiz_id=quiz.id).first()
    if play is None:
        raise QuizError("That score isn't on your board.", 404)
    db.delete(play)
    db.flush()


def verdict(right: int, total: int, name: str) -> str:
    """One line for a finished score, a bit kinder at the bottom than at the top."""
    if total <= 0:
        return ""
    share = right / total
    if right == total:
        return f"Every one right. You might know {name}'s taste better than {name} does."
    if share >= 0.8:
        return f"Close to perfect. You and {name} must swap recommendations a lot."
    if share >= 0.6:
        return f"Solid. You know the big things about {name}'s taste."
    if share >= 0.4:
        return f"Not bad. {name} has a few surprises on the shelf."
    return f"{name} kept a few secrets from you. Time to ask what they've been watching."


# ---------------------------------------------------------------- the owner's view and the home card

def owner_view(db: Session, quiz) -> dict:
    return {"name": quiz.name, "path": path_for(quiz), "url": url_for(quiz),
            "questions": named(questions_of(quiz), quiz.name),
            "board": board(db, quiz, limit=PLAYS_MAX, include_hidden=True), "stats": stats(db, quiz),
            "opened": int(quiz.opened or 0), "closed": closed_count(db, quiz)}


def seen(db: Session, quiz) -> None:
    count = db.query(func.count(models.KnowMePlay.id)).filter(models.KnowMePlay.quiz_id == quiz.id).scalar() or 0
    if int(quiz.plays_seen or 0) != int(count):
        quiz.plays_seen = int(count)
        db.flush()


def home(db: Session, user, today: Optional[date] = None) -> dict:
    today = today or _now().date()
    quiz = mine(db, user.id)
    if quiz is not None:
        info = stats(db, quiz)
        everyone = db.query(func.count(models.KnowMePlay.id)).filter(models.KnowMePlay.quiz_id == quiz.id).scalar() or 0
        fresh = max(0, int(everyone) - int(quiz.plays_seen or 0))
        if fresh:
            latest = board(db, quiz, limit=1)
            line = (f"{plural(fresh, 'new score')} on your board. "
                    + (f"{latest[0]['name']} leads with {latest[0]['score']} of {latest[0]['total']}." if latest else ""))
            return {"show": True, "stage": "new", "status": "new", "title": "People played your taste quiz",
                    "line": line.strip(), "action": {"label": "See the board", "path": BASE_PATH}}
        if quiz.token is None:
            return {"show": False}
        if info["plays"]:
            return {"show": True, "stage": "board", "status": "", "title": "Your taste quiz",
                    "line": f"{plural(info['plays'], 'person has', 'people have')} played. The best score is "
                            f"{info['best']} of {info['total']}. Send it to someone who thinks they know you.",
                    "action": {"label": "Share it again", "path": BASE_PATH + "#share"}}
        return {"show": True, "stage": "waiting", "status": "", "title": "Your taste quiz is ready",
                "line": "Nobody has played yet. Drop the link in the family chat and see who knows you best.",
                "action": {"label": "Get the link", "path": BASE_PATH + "#share"}}
    if not (OFFER_FROM <= today <= OFFER_UNTIL):
        return {"show": False}
    rated = 0
    for category in shelves(user):
        model = _categories()[category][0]
        rated += db.query(func.count(model.id)).filter(model.user_id == user.id, model.rating > 0).scalar() or 0
        if rated >= 8:
            break
    if rated < 8:
        return {"show": False}
    return {"show": True, "stage": "offer", "status": "", "title": "How well do they know your taste?",
            "line": "Make a ten-question quiz from your own library and send it to family over the break. Their "
                    "scores land on your board.",
            "action": {"label": "Make my quiz", "path": BASE_PATH}}


def card_facts(db: Session, quiz) -> dict:
    info = stats(db, quiz)
    top = board(db, quiz, limit=1)
    return {"name": quiz.name, "questions": info["total"], "plays": info["plays"],
            "leader": top[0]["name"] if top else None,
            "best": f"{top[0]['score']}/{top[0]['total']}" if top else None}


# ---------------------------------------------------------------- the sample on the guest page

SAMPLE_NAME = "Maya"
SAMPLE_ITEMS = [
    {"category": "movies", "title": "Past Lives", "year": 2023, "rating": 9.5, "done": True},
    {"category": "movies", "title": "Dune: Part Two", "year": 2024, "rating": 8.0, "done": True},
    {"category": "movies", "title": "Barbie", "year": 2023, "rating": 6.0, "done": True},
    {"category": "movies", "title": "Oppenheimer", "year": 2023, "rating": 7.0, "done": True},
    {"category": "movies", "title": "The Holdovers", "year": 2023, "rating": 9.0, "done": True},
    {"category": "movies", "title": "Napoleon", "year": 2023, "rating": 3.5, "done": True},
    {"category": "movies", "title": "Aftersun", "year": 2022, "rating": None, "done": False},
    {"category": "tv-shows", "title": "Severance", "year": 2022, "rating": 9.0, "done": False},
    {"category": "tv-shows", "title": "The Bear", "year": 2022, "rating": 8.5, "done": True},
    {"category": "tv-shows", "title": "Succession", "year": 2018, "rating": 10.0, "done": True},
    {"category": "tv-shows", "title": "Emily in Paris", "year": 2020, "rating": 4.0, "done": False},
    {"category": "tv-shows", "title": "Shogun", "year": 2024, "rating": 8.0, "done": True},
    {"category": "books", "title": "Tomorrow, and Tomorrow, and Tomorrow", "year": 2022, "rating": 9.0, "done": True},
    {"category": "books", "title": "Fourth Wing", "year": 2023, "rating": 5.0, "done": True},
    {"category": "books", "title": "Project Hail Mary", "year": 2021, "rating": 8.5, "done": True},
    {"category": "books", "title": "Intermezzo", "year": 2024, "rating": None, "done": False},
    {"category": "video-games", "title": "Hades", "year": 2020, "rating": 9.0, "done": True},
    {"category": "video-games", "title": "Baldur's Gate 3", "year": 2023, "rating": None, "done": False},
    {"category": "video-games", "title": "Stardew Valley", "year": 2016, "rating": 8.0, "done": True},
    {"category": "music", "title": "Brat", "year": 2024, "rating": 8.5, "done": True},
    {"category": "music", "title": "Short n' Sweet", "year": 2024, "rating": 7.0, "done": True},
]
SAMPLE_SEED = 2026
SAMPLE_DECOYS = {"movies": [{"title": "Casablanca", "year": 1942}], "tv-shows": [{"title": "The Wire", "year": 2002}],
                 "books": [{"title": "Middlemarch", "year": 1871}], "video-games": [{"title": "Tetris", "year": 1984}],
                 "music": [{"title": "Rumours", "year": 1977}]}


def sample_questions() -> list[dict]:
    items = [dict(item, id=index + 1) for index, item in enumerate(SAMPLE_ITEMS)]
    return build(items, counts_of(items), SAMPLE_NAME, SAMPLE_SEED, decoys=lambda category: SAMPLE_DECOYS.get(category, []))
