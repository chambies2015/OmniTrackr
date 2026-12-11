"""Shelf reset (/shelf-reset): sort the titles you stopped or never started, then pick a few for the month.

The rules live in app/shelf_reset.py. The page is drawn on the server; shelf-reset.js runs the card deck
(one title at a time, four answers, undo) and the buttons on the summary.
"""
from __future__ import annotations

import json
from datetime import timedelta
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import funnel, models, shelf_reset as sr
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from .discover import page

router = APIRouter(tags=["shelf-reset"])
CSS_VERSION = "20261211-reset-1"
JS_VERSION = "20261211-reset-1"
TITLE = "Shelf reset"
DESCRIPTION = ("Go through the shows you stopped, the books you never opened and the games you saved years ago, one "
               "at a time. Let some go, keep some, and pick a few to actually finish this month.")


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def _fail(error: sr.ResetError):
    raise HTTPException(error.status, str(error))


def _json_block(element_id: str, data) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="{element_id}">{payload}</script>'


def _shell(content: str, *, member: bool):
    head = (f'<link rel="stylesheet" href="/static/shelf-reset.css?v={CSS_VERSION}">'
            f'<script src="/static/shelf-reset.js?v={JS_VERSION}" defer></script>')
    response = page(TITLE, DESCRIPTION, sr.BASE_PATH, content, indexable=False, head=head, member=member)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Cookie"
    return response


# ------------------------------------------------------------------ payloads

class Answering(BaseModel):
    category: str = Field(..., max_length=20)
    item_id: PositiveDatabaseId
    answer: str = Field(..., max_length=10)


class Pointing(BaseModel):
    category: str = Field(..., max_length=20)
    item_id: PositiveDatabaseId


# ------------------------------------------------------------------ pieces

def _cover(entry: dict, extra: str = "") -> str:
    image = entry.get("image_small") or entry.get("image")
    fmt = _e(entry.get("category") or "")
    if image:
        return (f'<span class="sr-cover{extra}" data-format="{fmt}"><img src="{_e(image)}" alt="" loading="lazy" '
                f'decoding="async" referrerpolicy="no-referrer"></span>')
    letter = _e((entry.get("title") or "?")[:1].upper())
    return f'<span class="sr-cover sr-cover--letter{extra}" data-format="{fmt}" aria-hidden="true">{letter}</span>'


HOW = ('<section class="sr-card sr-how" aria-labelledby="srHowTitle"><h2 id="srHowTitle">How it works</h2>'
       '<ol class="sr-steps">'
       f'<li><strong>We pull out your loose ends.</strong> Anything with a saved place that hasn\'t moved in '
       f'{sr.STALLED_DAYS} days, and anything you saved over {sr.WAITING_DAYS // 30} months ago and never started. '
       'Oldest first, up to 60.</li>'
       '<li><strong>One card at a time, four answers.</strong> <em>This month</em> puts it at the top of Next Up. '
       '<em>Keep</em> changes nothing. <em>Finished it</em> ticks it off in your library. <em>Let it go</em> leaves it '
       'in your library but stops it being suggested to you.</li>'
       f'<li><strong>Then finish your picks.</strong> You get up to {sr.MAX_PICKS} picks and {sr.PICK_DAYS} days. '
       'Your home screen keeps count.</li></ol>'
       '<p class="sr-hint">Nothing is deleted. Stop whenever you like and carry on later from the same card.</p>'
       '</section>')


def _hero(title: str, line: str) -> str:
    return (f'<header class="hero sr-hero"><p class="eyebrow">SHELF RESET</p><h1>{_e(title)}</h1>'
            f'<p class="sr-hero__line">{_e(line)}</p></header>')


def _start_html(count: int, covers: list[dict], opening, season: bool) -> str:
    if opening is not None:
        return (f'<section class="sr-card sr-start"><h2>Your next reset opens on {_e(sr.nice_day(opening))}</h2>'
                '<p class="sr-hint">One every couple of months is plenty. Your last one is below.</p></section>')
    if count == 0:
        return ('<section class="sr-card sr-start"><h2>Nothing to sort right now</h2>'
                f'<p class="sr-hint">Everything you started has moved in the last {sr.STALLED_DAYS} days, and nothing '
                f'has been waiting more than {sr.WAITING_DAYS // 30} months. Come back when the pile grows.</p></section>')
    strip = "".join(_cover(entry, " sr-cover--strip") for entry in covers)
    month = "January" if season else "this month"
    return (f'<section class="sr-card sr-start"><div class="sr-strip" aria-hidden="true">{strip}</div>'
            f'<h2>{count} {"title is" if count == 1 else "titles are"} waiting on you</h2>'
            f'<p class="sr-hint">Most people get through a pile this size in about {max(2, round(count * 6 / 60))} minutes. '
            f'You can stop part-way.</p>'
            f'<div class="sr-row"><button type="button" class="button" data-sr-start>Start sorting</button></div>'
            f'<p class="sr-status" role="status" aria-live="polite" data-sr-status></p>'
            f'<p class="sr-hint sr-hint--small">At the end you\'ll have up to {sr.MAX_PICKS} picks for {month}.</p>'
            '</section>')


def _pick_html(entry: dict, *, can_tick: bool) -> str:
    state = ('<span class="sr-tick" data-done="true">Finished</span>' if entry["done"] else
             (f'<button type="button" class="sr-quiet-btn" data-sr-tick data-category="{_e(entry["category"])}" '
              f'data-id="{int(entry["id"])}">Finished it</button>' if can_tick else
              '<span class="sr-tick">Not yet</span>'))
    return (f'<li class="sr-pick{" sr-pick--done" if entry["done"] else ""}">{_cover(entry)}'
            f'<div class="sr-pick__body"><p class="sr-pick__title">{_e(entry["title"])}</p>'
            f'<p class="sr-pick__meta">{_e(entry["format"])}</p>{state}</div></li>')


def _summary_html(data: dict, now, *, latest: bool) -> str:
    picks = data["picks"]
    due = data["due_on"]
    can_tick = latest and due is not None and now.date() <= due + timedelta(days=sr.AFTER_DUE_DAYS)
    if picks:
        if due is not None and now.date() <= due:
            days = (due - now.date()).days
            when = "Last day today." if days == 0 else f"{days} {'day' if days == 1 else 'days'} left, until {sr.nice_day(due)}."
        else:
            when = f"That ran until {sr.nice_day(due)}." if due else ""
        head = f'{data["picks_done"]} of {len(picks)} picks finished'
        picks_html = (f'<section class="sr-card sr-picks" aria-labelledby="srPicksTitle"><h2 id="srPicksTitle">{_e(head)}</h2>'
                      f'<div class="sr-meter" aria-hidden="true"><span data-sr-done="{int(data["picks_done"])}" data-sr-all="{len(picks)}"></span></div>'
                      f'<p class="sr-hint">{_e(when)} They\'re at the top of your <a href="/#next-up">Next Up</a>.</p>'
                      f'<ul class="sr-pick-list">{"".join(_pick_html(entry, can_tick=can_tick) for entry in picks)}</ul>'
                      '<p class="sr-status" role="status" aria-live="polite" data-sr-status></p></section>')
    else:
        picks_html = ('<section class="sr-card"><h2>No picks this time</h2><p class="sr-hint">That\'s fine. The pile is '
                      'smaller and everything left is something you chose to keep.</p></section>')
    finished = data["finished"]
    tallies = (f'<ul class="sr-tally"><li><strong>{len(picks)}</strong> picked</li>'
               f'<li><strong>{data["kept"]}</strong> kept</li><li><strong>{len(finished)}</strong> already finished</li>'
               f'<li><strong>{len(data["let_go"])}</strong> let go</li></ul>')
    gone = ""
    if data["let_go"]:
        items = "".join(
            f'<li>{_cover(entry, " sr-cover--small")}<span class="sr-gone__title">{_e(entry["title"])}</span>'
            f'<button type="button" class="sr-quiet-btn" data-sr-bring-back data-category="{_e(entry["category"])}" '
            f'data-id="{int(entry["id"])}">Bring back</button></li>' for entry in data["let_go"])
        gone = ('<details class="sr-card sr-gone"><summary>Titles you let go of</summary>'
                '<p class="sr-hint">They\'re still in your library. Bring one back and it can be suggested to you again.</p>'
                f'<ul class="sr-gone__list">{items}</ul></details>')
    return picks_html + f'<section class="sr-card sr-totals"><h2>How the reset went</h2>{tallies}</section>' + gone


# ------------------------------------------------------------------ page

@router.get("/shelf-reset", include_in_schema=False)
def shelf_reset_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    now = sr._now()
    season = sr.new_year_window(now)
    if user is None:
        back = quote(sr.BASE_PATH, safe="")
        content = (_hero("Clear the pile, then pick a few", "The shows you stopped, the books you never opened, the "
                         "games you saved years ago. Sort them one at a time and pick a few to actually finish.")
                   + '<section class="sr-card sr-guest"><h2>Shelf reset is for members</h2>'
                   '<p>It works on your own OmniTrackr library. Make a free account, bring your list over or add a few '
                   'titles, and the reset finds the ones that have been waiting.</p><div class="sr-row">'
                   f'<a class="button" rel="nofollow" href="/?next={back}#signup">Sign up free</a>'
                   f'<a class="button button--ghost" rel="nofollow" href="/?next={back}#login">Log in</a></div></section>'
                   + HOW)
        return _shell(content, member=False)
    reset = sr.latest(db, user.id)
    if reset is not None and reset.finished_at is None:
        cards = sr.remaining(db, user, reset, now)
        state = sr.progress(db, reset)
        answered = [{"category": row.category, "id": row.item_id, "answer": row.answer, "title": row.title}
                    for row in sr._answers(db, reset.id)]
        data = {"cards": cards, "progress": state, "answered": answered, "season": season}
        deck = ('<section class="sr-deck" id="srDeck" aria-label="Your loose ends" data-sr-deck>'
                '<div class="sr-deck__top"><p class="sr-deck__count" data-sr-count></p>'
                '<div class="sr-meter" aria-hidden="true"><span data-sr-meter></span></div>'
                '<p class="sr-deck__picks" data-sr-picks></p></div>'
                '<div class="sr-deck__stage" data-sr-stage></div>'
                '<div class="sr-deck__answers" role="group" aria-label="What do you want to do with it?">'
                '<button type="button" class="sr-answer sr-answer--pick" data-sr-answer="pick"><span class="sr-key">1</span>'
                f'<strong>{"January" if season else "This month"}</strong><small>Put it at the top of Next Up</small></button>'
                '<button type="button" class="sr-answer sr-answer--keep" data-sr-answer="keep"><span class="sr-key">2</span>'
                '<strong>Keep</strong><small>Still want it, no rush</small></button>'
                '<button type="button" class="sr-answer sr-answer--finished" data-sr-answer="finished"><span class="sr-key">3</span>'
                '<strong>Finished it</strong><small>Tick it off</small></button>'
                '<button type="button" class="sr-answer sr-answer--let_go" data-sr-answer="let_go"><span class="sr-key">4</span>'
                '<strong>Let it go</strong><small>Stop suggesting it</small></button></div>'
                '<div class="sr-deck__foot"><button type="button" class="sr-quiet-btn" data-sr-undo hidden>Undo last</button>'
                '<button type="button" class="sr-quiet-btn" data-sr-done>Done for now, show my summary</button></div>'
                '<p class="sr-status" role="status" aria-live="polite" data-sr-status></p></section>')
        content = (_hero("Sort your loose ends", "One title at a time. Go with your gut; you can undo the last one.")
                   + f'<div class="sr-app" id="srApp">{deck}{_json_block("srData", data)}</div>' + HOW)
        response = _shell(content, member=True)
        _private(response)
        return response
    count, covers = sr.preview(db, user, now)
    opening = sr.opens_on(reset)
    if opening is not None and now.date() >= opening:
        opening = None
    body = ""
    if reset is not None and reset.finished_at is not None:
        data = sr.summary(db, user, reset)
        recent = reset.due_on is not None and now.date() <= reset.due_on + timedelta(days=sr.AFTER_DUE_DAYS)
        if recent or opening is not None:
            body = _summary_html(data, now, latest=True)
            title = "Your picks for the month"
            line = f"From the reset you finished on {sr.nice_day(reset.finished_at.date())}."
            start = _start_html(count, covers, opening, season) if opening is None else ""
            content = _hero(title, line) + f'<div class="sr-app" id="srApp">{body}{start}</div>' + HOW
            response = _shell(content, member=True)
            _private(response)
            return response
        body = '<h2 class="sr-subhead">Your last reset</h2>' + _summary_html(data, now, latest=False)
    title = "A fresh start for your list" if season else "Clear the pile, then pick a few"
    line = ("Back from the holidays to a list that's grown? Sort what's been waiting and choose what January is for."
            if season else "Sort the titles that have been waiting, keep what you still want, and pick a few to finish.")
    content = (_hero(title, line) + f'<div class="sr-app" id="srApp">{_start_html(count, covers, None, season)}{body}</div>'
               + HOW)
    response = _shell(content, member=True)
    _private(response)
    return response


# ------------------------------------------------------------------ API

@router.post("/api/shelf-reset/start")
def start(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    before = sr.latest(db, user.id)
    try:
        reset = sr.start(db, user)
    except sr.ResetError as error:
        db.rollback()
        _fail(error)
    db.commit()
    if before is None or before.id != reset.id:
        funnel.record("shelf_reset_started", request)
    return {"ok": True, "total": int(reset.total or 0)}


@router.post("/api/shelf-reset/answer")
def save_answer(body: Answering, request: Request, response: Response, user=Depends(get_current_user),
                db: Session = Depends(get_db)):
    _private(response)
    try:
        state = sr.answer(db, user, body.category, int(body.item_id), body.answer)
    except sr.ResetError as error:
        db.rollback()
        _fail(error)
    db.commit()
    return state


@router.post("/api/shelf-reset/take-back")
def take_back(body: Pointing, request: Request, response: Response, user=Depends(get_current_user),
              db: Session = Depends(get_db)):
    _private(response)
    try:
        state = sr.take_back(db, user, body.category, int(body.item_id))
    except sr.ResetError as error:
        db.rollback()
        _fail(error)
    db.commit()
    return state


@router.post("/api/shelf-reset/done")
def done(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    try:
        reset = sr.finish(db, user)
    except sr.ResetError as error:
        db.rollback()
        _fail(error)
    state = sr.progress(db, reset)
    db.commit()
    funnel.record("shelf_reset_finished", request)
    if state["counts"]["pick"]:
        funnel.record("shelf_reset_picked", request)
    return {"ok": True, **state}


@router.post("/api/shelf-reset/bring-back")
def bring_back(body: Pointing, request: Request, response: Response, user=Depends(get_current_user),
               db: Session = Depends(get_db)):
    _private(response)
    if not sr.bring_back(db, user.id, body.category, int(body.item_id)):
        raise HTTPException(404, "That title isn't one you let go of.")
    db.commit()
    return {"ok": True}


@router.post("/api/shelf-reset/finished-pick")
def finished_pick(body: Pointing, request: Request, response: Response, user=Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Tick off one of the latest reset's picks from the summary."""
    from .. import check_in
    _private(response)
    reset = sr.latest(db, user.id)
    row: Optional[models.ShelfResetAnswer] = None
    if reset is not None and reset.finished_at is not None:
        row = db.query(models.ShelfResetAnswer).filter(
            models.ShelfResetAnswer.reset_id == reset.id, models.ShelfResetAnswer.answer == "pick",
            models.ShelfResetAnswer.category == body.category,
            models.ShelfResetAnswer.item_id == int(body.item_id)).first()
    if row is None:
        raise HTTPException(404, "That isn't one of your picks.")
    if check_in.answer(db, user, row.category, row.item_id, "finished") is None:
        raise HTTPException(404, "That title isn't in your library any more.")
    funnel.record("shelf_reset_pick_finished", request)
    data = sr.summary(db, user, reset)
    return {"ok": True, "done": data["picks_done"], "count": len(data["picks"])}


@router.get("/api/shelf-reset/home")
def home_card(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return sr.home(db, user)
