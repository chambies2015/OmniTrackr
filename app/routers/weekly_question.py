"""The weekly question (/weekly-question): one question every Monday, answered from your own library.

The rules live in app/weekly_question.py. Pages are drawn on the server and read without scripts;
weekly-question.js adds the title picker, likes and the change/remove buttons.
"""
from __future__ import annotations

import json
from datetime import timedelta
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import funnel, weekly_question as wq
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from .discover import page

router = APIRouter(tags=["weekly-question"])
CSS_VERSION = "20261210-wq-2"
JS_VERSION = "20261210-wq-2"
TITLE = "The weekly question"
DESCRIPTION = ("A new question every Monday about the films, shows, books and games you love. Answer with something "
               "from your OmniTrackr library, then see what your friends picked.")


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def _fail(error: wq.AnswerError):
    raise HTTPException(error.status, str(error))


def _json_block(element_id: str, data) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="{element_id}">{payload}</script>'


def _shell(title: str, path: str, content: str, *, member: bool):
    head = (f'<link rel="stylesheet" href="/static/weekly-question.css?v={CSS_VERSION}">'
            f'<script src="/static/weekly-question.js?v={JS_VERSION}" defer></script>')
    response = page(title.replace("{", "(").replace("}", ")"), DESCRIPTION, path, content, indexable=False,
                    head=head, member=member)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ------------------------------------------------------------------ payloads

class Answering(BaseModel):
    category: str = Field(..., max_length=20)
    item_id: PositiveDatabaseId
    note: Optional[str] = Field(None, max_length=wq.NOTE_MAX * 3)
    visibility: str = Field("friends", max_length=10)
    week: Optional[str] = Field(None, max_length=10)   # the Monday the page was drawn for; older pages leave it out


# ------------------------------------------------------------------ pieces

def _cover(entry: dict, size: str = "") -> str:
    image = entry.get("image")
    letter = _e((entry.get("title") or "?")[:1].upper())
    fmt = _e(entry.get("category") or "")
    if image:
        return (f'<span class="wq-cover{size}" data-format="{fmt}"><img src="{_e(image)}" alt="" loading="lazy" '
                f'decoding="async" referrerpolicy="no-referrer"></span>')
    return f'<span class="wq-cover{size} wq-cover--letter" data-format="{fmt}" aria-hidden="true">{letter}</span>'


def _title_line(entry: dict) -> str:
    title = _e(entry["title"])
    if entry.get("url"):
        title = f'<a href="{_e(entry["url"])}">{title}</a>'
    bits = [entry.get("format") or ""]
    if entry.get("year"):
        bits.append(str(entry["year"]))
    if entry.get("creator"):
        bits.append(entry["creator"])
    meta = " · ".join(_e(bit) for bit in bits if bit)
    return f'<p class="wq-answer__title">{title}</p><p class="wq-answer__meta">{meta}</p>'


def _answer_html(entry: dict, *, can_like: bool) -> str:
    who = "You" if entry["me"] else _e(entry["name"])
    tag = ""
    if entry["me"]:
        tag = ('<span class="wq-tag">Friends see this</span>' if entry["visibility"] == "friends"
               else '<span class="wq-tag">Everyone signed in sees this</span>')
    elif entry["friend"]:
        tag = '<span class="wq-tag wq-tag--friend">Friend</span>'
    note = f'<p class="wq-answer__note">{_e(entry["note"])}</p>' if entry["note"] else ""
    nods = int(entry["nods"])
    if entry["me"] or not can_like:
        likes = (f'<span class="wq-likes">{nods} {"like" if nods == 1 else "likes"}</span>' if nods else "")
    else:
        pressed = "true" if entry["liked"] else "false"
        likes = (f'<button type="button" class="wq-like" data-wq-like="{int(entry["id"])}" aria-pressed="{pressed}">'
                 f'<span aria-hidden="true">♥</span> <span data-wq-like-label>{"Liked" if entry["liked"] else "Good one"}</span>'
                 f'<span class="wq-like__count" data-wq-like-count>{nods if nods else ""}</span></button>')
    profile = "" if entry["me"] else f' href="/u/{quote(entry["name"], safe="")}"'
    name = f'<a class="wq-answer__who"{profile}>{who}</a>' if profile else f'<span class="wq-answer__who">{who}</span>'
    return (f'<li class="wq-answer{" wq-answer--me" if entry["me"] else ""}">{_cover(entry)}'
            f'<div class="wq-answer__body"><p class="wq-answer__by">{name}{tag}</p>{_title_line(entry)}{note}'
            f'<div class="wq-answer__foot">{likes}</div></div></li>')


def _tally_html(tally: list[dict]) -> str:
    if not tally:
        return ""
    items = "".join(
        f'<li>{_cover(entry, " wq-cover--small")}<span class="wq-tally__title">{_e(entry["title"])}</span>'
        f'<span class="wq-tally__count">{int(entry["count"])} people</span></li>' for entry in tally)
    return ('<section class="wq-card wq-tally" aria-labelledby="wqTallyTitle"><h2 id="wqTallyTitle">Came up more than once</h2>'
            '<p class="wq-hint">Counted across every answer this week, names left off.</p>'
            f'<ul class="wq-tally__list">{items}</ul></section>')


def _answers_html(data: dict) -> str:
    can_like = True
    rows = [entry for entry in data["answers"] if not entry["me"]]
    if not rows:
        empty = ("None of your friends have answered yet, and nobody else has chosen to show theirs to everyone. "
                 "Check back later in the week, or send a friend the question.")
        body = f'<p class="wq-hint">{empty}</p>'
    else:
        body = f'<ul class="wq-answers">{"".join(_answer_html(entry, can_like=can_like) for entry in rows)}</ul>'
    hidden = data.get("hidden", 0)
    more = (f'<p class="wq-hint">{hidden} more {"person" if hidden == 1 else "people"} answered and kept it between '
            'their friends.</p>' if hidden else "")
    return ('<section class="wq-card" aria-labelledby="wqAnswersTitle"><h2 id="wqAnswersTitle">What everyone else said</h2>'
            f'{body}{more}</section>')


def _friends_line(data: dict) -> str:
    names = data["friends_answered"]
    if not names:
        return ""
    shown = ", ".join(_e(name) for name in names[:3])
    extra = len(names) - 3 + data.get("friends_more", 0)
    if extra > 0:
        shown += f" and {extra} more"
    verb = "has" if len(names) == 1 else "have"
    return f'<p class="wq-friends"><span aria-hidden="true" class="wq-dot"></span>{shown} {verb} answered.</p>'


def _hero(data: dict, *, current: bool) -> str:
    question = data["question"]
    eyebrow = (f'QUESTION {question["number"]} · {_e(data["label"]).upper()}' if current else
               f'QUESTION {question["number"]} · {_e(data["label"]).upper()} · ANSWERS ARE IN')
    count = data["count"]
    counted = f'{count} {"answer" if count == 1 else "answers"} so far' if current else f'{count} {"answer" if count == 1 else "answers"}'
    return (f'<header class="hero wq-hero"><p class="eyebrow">{eyebrow}</p>'
            f'<h1>{_e(question["text"])}</h1><p class="wq-hero__hint">{_e(question["hint"])}</p>'
            f'<p class="wq-hero__count">{counted}</p>{_friends_line(data)}</header>')


def _picker(data: dict, choices: list[dict], *, editing: bool) -> str:
    mine = data.get("mine")
    visibility = mine["visibility"] if mine else "friends"
    note = mine["note"] if mine else ""
    title = "Change your answer" if editing else "Your answer"
    hidden = " hidden" if editing else ""
    checked_friends = " checked" if visibility == "friends" else ""
    checked_members = " checked" if visibility == "members" else ""
    return (
        f'<section class="wq-card wq-pick" id="wqPick" aria-labelledby="wqPickTitle"{hidden}>'
        f'<h2 id="wqPickTitle">{title}</h2>'
        '<p class="wq-hint">Pick one title from your library. Not in there yet? '
        '<a href="/app">Add it to your library</a> first, then come back.</p>'
        + _json_block("wqChoices", {"choices": choices, "current": data.get("mine_ref") if editing else None,
                                       "week": data["question"]["week"]})
        + '<form class="wq-form" data-wq-form novalidate>'
        '<label class="wq-label" for="wqSearch">Search your library</label>'
        '<input id="wqSearch" class="wq-input" type="search" maxlength="80" autocomplete="off" '
        'placeholder="Start typing a title" data-wq-search>'
        '<ul class="wq-choices" data-wq-choices aria-label="Titles from your library"></ul>'
        '<noscript><p class="wq-hint">Answering needs JavaScript turned on.</p></noscript>'
        '<div class="wq-chosen" data-wq-chosen hidden></div>'
        f'<label class="wq-label" for="wqNote">Why this one? <span class="wq-optional">(optional)</span></label>'
        f'<textarea id="wqNote" class="wq-input wq-note" maxlength="{wq.NOTE_MAX}" rows="2" '
        f'placeholder="One line is plenty" data-wq-note>{_e(note)}</textarea>'
        '<fieldset class="wq-who"><legend>Who sees your name with it</legend>'
        f'<label><input type="radio" name="visibility" value="friends"{checked_friends}> Just my friends</label>'
        f'<label><input type="radio" name="visibility" value="members"{checked_members}> Anyone signed in to OmniTrackr</label>'
        '</fieldset>'
        '<div class="wq-row"><button class="button" type="submit" data-wq-submit disabled>'
        + ("Save my answer" if editing else "Answer and see everyone's") + '</button>'
        + ('<button type="button" class="button button--ghost" data-wq-cancel>Keep it as it is</button>' if editing else "")
        + '</div><p class="wq-status" data-wq-status role="status" aria-live="polite"></p></form></section>')


def _mine_html(data: dict) -> str:
    mine = data["mine"]
    return ('<section class="wq-card wq-mine" aria-labelledby="wqMineTitle"><h2 id="wqMineTitle">Your answer</h2>'
            f'<ul class="wq-answers">{_answer_html(mine, can_like=False)}</ul>'
            '<div class="wq-row"><button type="button" class="button button--ghost" data-wq-edit>Change it</button>'
            '<button type="button" class="wq-link-button" data-wq-remove>Take my answer back</button></div>'
            '<p class="wq-status" data-wq-mine-status role="status" aria-live="polite"></p></section>')


def _archive_html(past: list[dict], history: list[dict]) -> str:
    parts = []
    if history:
        items = "".join(
            f'<li><a href="{wq.BASE_PATH}/{_e(entry["week"])}"><span class="wq-past__q">{_e(entry["question"])}</span>'
            f'<span class="wq-past__a">You said {_e(entry["title"])}'
            + (f' · {int(entry["nods"])} {"like" if entry["nods"] == 1 else "likes"}' if entry["nods"] else "")
            + '</span></a></li>' for entry in history)
        parts.append('<section class="wq-card" aria-labelledby="wqBookTitle"><h2 id="wqBookTitle">Your answers so far</h2>'
                     f'<ul class="wq-past">{items}</ul></section>')
    answered = {entry["week"] for entry in history}
    others = [entry for entry in past if entry["week"] not in answered]
    if others:
        items = "".join(
            f'<li><a href="{wq.BASE_PATH}/{_e(entry["week"])}"><span class="wq-past__q">{_e(entry["question"])}</span>'
            f'<span class="wq-past__a">{_e(entry["label"])}</span></a></li>' for entry in others)
        parts.append('<section class="wq-card" aria-labelledby="wqPastTitle"><h2 id="wqPastTitle">Earlier weeks</h2>'
                     f'<ul class="wq-past">{items}</ul></section>')
    return "".join(parts)


HOW = ('<section class="wq-card wq-how" aria-labelledby="wqHowTitle"><h2 id="wqHowTitle">How it works</h2><ol class="wq-steps">'
       '<li><strong>A new question every Monday.</strong> The same one for everyone, about what you watch, read, play and '
       'listen to.</li>'
       '<li><strong>Answer from your library.</strong> One title you track, plus a line on why if you like.</li>'
       '<li><strong>Then see everyone else\'s.</strong> Answers stay hidden until you give yours, so nobody copies. Your '
       'friends see your name; you choose whether other members do.</li></ol></section>')


# ------------------------------------------------------------------ pages

@router.get("/weekly-question", include_in_schema=False)
def weekly_question_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    now = wq._now()
    monday = wq.week_of(now)
    question = wq.question_for(monday)
    if question is None:
        content = ('<header class="hero wq-hero"><p class="eyebrow">THE WEEKLY QUESTION</p>'
                   f'<h1>The first question goes up on {wq.nice_day(wq.EPOCH)}</h1></header>' + HOW)
        return _shell(TITLE, wq.BASE_PATH, content, member=user is not None)
    if user is None:
        data = wq.week(db, None, monday, now)
        back = quote(wq.BASE_PATH, safe="")
        content = (_hero(data, current=True)
                   + '<section class="wq-card wq-guest"><h2>Answer with something you love</h2>'
                   '<p>The weekly question is for OmniTrackr members. Make a free account, add a few titles you love, '
                   'and answer. Then you\'ll see what everyone else picked.</p><div class="wq-row">'
                   f'<a class="button" rel="nofollow" href="/?next={back}#signup">Sign up free</a>'
                   f'<a class="button button--ghost" rel="nofollow" href="/?next={back}#login">Log in</a></div></section>'
                   + HOW)
        return _shell(TITLE, wq.BASE_PATH, content, member=False)
    data = wq.week(db, user, monday, now)
    if data["mine"] is not None:
        wq.mark_seen(db, user.id, now)
        db.commit()
    choices = wq.suggestions(db, user.id)
    if data["mine"] is None:
        body = (_picker(data, choices, editing=False)
                + '<section class="wq-card wq-locked" aria-label="Everyone else\'s answers">'
                '<p class="wq-locked__icon" aria-hidden="true">?</p><h2>Everyone else\'s answers are hidden</h2>'
                '<p class="wq-hint">They show up the moment you answer, so you pick without seeing theirs first.</p>'
                '</section>')
    else:
        body = (_mine_html(data) + _picker(data, choices, editing=True) + _answers_html(data)
                + _tally_html(data["tally"]))
    content = (_hero(data, current=True) + f'<div class="wq-app" id="wqApp">{body}'
               + _archive_html(wq.past_weeks(now), wq.history(db, user.id, monday)) + HOW + '</div>')
    response = _shell(TITLE, wq.BASE_PATH, content, member=True)
    _private(response)
    return response


@router.get("/weekly-question/{week}", include_in_schema=False)
def weekly_question_week(week: str, request: Request, user=Depends(get_optional_current_user),
                         db: Session = Depends(get_db)):
    monday = wq.parse_week(week)
    if monday is None:
        raise HTTPException(404, "There's no question for that week.")
    now = wq._now()
    if monday == wq.week_of(now):
        from fastapi.responses import RedirectResponse
        return RedirectResponse(wq.BASE_PATH, status_code=307)
    if user is None:
        back = quote(f"{wq.BASE_PATH}/{monday.isoformat()}", safe="")
        data = wq.week(db, None, monday, now)
        content = (_hero(data, current=False)
                   + '<section class="wq-card wq-guest"><h2>Sign in to see the answers</h2>'
                   '<p>Answers to the weekly question are for OmniTrackr members.</p><div class="wq-row">'
                   f'<a class="button" rel="nofollow" href="/?next={back}#login">Log in</a>'
                   f'<a class="button button--ghost" rel="nofollow" href="/?next={back}#signup">Sign up free</a></div>'
                   '</section>')
        return _shell(TITLE, f"{wq.BASE_PATH}/{monday.isoformat()}", content, member=False)
    data = wq.week(db, user, monday, now)
    mine = (f'<section class="wq-card wq-mine"><h2>Your answer</h2>'
            f'<ul class="wq-answers">{_answer_html(data["mine"], can_like=False)}</ul></section>' if data["mine"] else
            '<section class="wq-card"><p class="wq-hint">You didn\'t answer this one. Past weeks are closed, but '
            f'<a href="{wq.BASE_PATH}">this week\'s question</a> is open.</p></section>')
    content = (_hero(data, current=False)
               + f'<div class="wq-app" id="wqApp"><p class="wq-back"><a href="{wq.BASE_PATH}">This week\'s question</a></p>'
               + mine + _answers_html(data) + _tally_html(data["tally"]) + '</div>')
    response = _shell(f"{TITLE}: {data['question']['text']}", f"{wq.BASE_PATH}/{monday.isoformat()}", content,
                      member=True)
    _private(response)
    return response


# ------------------------------------------------------------------ API

@router.get("/api/weekly-question")
def current(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    now = wq._now()
    monday = wq.week_of(now)
    if wq.question_for(monday) is None:
        return {"question": None}
    return wq.week(db, user, monday, now)


@router.get("/api/weekly-question/library")
def library(request: Request, response: Response, q: str = Query("", max_length=200), user=Depends(get_current_user),
            db: Session = Depends(get_db)):
    _private(response)
    return {"results": wq.search_library(db, user.id, q)}


@router.post("/api/weekly-question")
def save_answer(body: Answering, request: Request, response: Response, user=Depends(get_current_user),
                db: Session = Depends(get_db)):
    _private(response)
    try:
        row, first = wq.answer(db, user, body.category, int(body.item_id), body.note, body.visibility,
                               week=body.week)
    except wq.AnswerError as error:
        _fail(error)
    earlier = db.query(wq.models.WeeklyQuestionAnswer.id).filter(
        wq.models.WeeklyQuestionAnswer.user_id == user.id,
        wq.models.WeeklyQuestionAnswer.week_start < row.week_start).first()
    db.commit()
    if first:
        funnel.record("weekly_question_answered", request)
        if earlier is not None:
            funnel.record("weekly_question_came_back", request)
    else:
        funnel.record("weekly_question_changed", request)
    return {"ok": True, "first": first, "title": row.title}


@router.delete("/api/weekly-question")
def take_back(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    if not wq.remove(db, user.id):
        raise HTTPException(404, "You haven't answered this week.")
    db.commit()
    return {"ok": True}


@router.put("/api/weekly-question/answers/{answer_id}/like")
def like(answer_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
         db: Session = Depends(get_db)):
    _private(response)
    try:
        count = wq.nod(db, user, int(answer_id), True)
    except wq.AnswerError as error:
        _fail(error)
    db.commit()
    funnel.record("weekly_question_liked", request)
    return {"liked": True, "nods": count}


@router.delete("/api/weekly-question/answers/{answer_id}/like")
def unlike(answer_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
           db: Session = Depends(get_db)):
    _private(response)
    try:
        count = wq.nod(db, user, int(answer_id), False)
    except wq.AnswerError as error:
        _fail(error)
    db.commit()
    return {"liked": False, "nods": count}


@router.get("/api/weekly-question/home")
def home_card(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return wq.home(db, user)
