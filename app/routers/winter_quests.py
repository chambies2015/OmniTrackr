"""Winter quests: the page, the home card's API and its buttons (see app/winter_quests.py).

The page explains the quests without scripts or an account (noindex: it is a member tool, not a
guide). Members' trails, this week's quests and the buttons are drawn by winter-quests.js from
GET /api/winter-quests?full=1, which also sends the browser's time zone.
"""
from __future__ import annotations

from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models, winter_quests as wq
from ..admin_access import is_site_admin
from ..dependencies import get_current_user, get_db, get_optional_current_user

router = APIRouter(tags=["winter quests"])
CSS_VERSION = "20261205-wqsweep-1"
JS_VERSION = "20261205-wqsweep-1"
SIGNUP_NEXT = quote(wq.BASE_PATH, safe="")


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


class Local(BaseModel):
    tz: Optional[int] = Field(default=None, ge=-14 * 60, le=14 * 60)  # minutes east of UTC, from the browser


class Swap(Local):
    position: int = Field(ge=0, le=2)


class Remind(Local):
    email: Optional[bool] = None
    push: Optional[bool] = None


def _card(db: Session, user: models.User, tz: Optional[int], full: bool = False) -> dict:
    try:
        return wq.build(db, user, tz, full=full)
    except Exception:
        db.rollback()
        return {"show": False}  # optional card; the home screen never waits on it


@router.get("/api/winter-quests")
def winter_quests_card(request: Request, response: Response, tz: Optional[int] = Query(None, ge=-14 * 60, le=14 * 60),
                       full: bool = False, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    data = _card(db, user, tz, full)
    if data.get("show") and not full:
        wq.count("seen")
    return data


@router.post("/api/winter-quests/swap")
def winter_quests_swap(payload: Swap, request: Request, response: Response,
                       user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    try:
        swapped = wq.swap(db, user, payload.position)
    except IntegrityError:
        db.rollback()
        swapped = None
    if swapped is None:
        raise HTTPException(409, "That quest can't be swapped. You get one swap a week, for a quest that isn't done.")
    return _card(db, user, payload.tz, full=True)


@router.post("/api/winter-quests/seen")
def winter_quests_seen(payload: Local, request: Request, response: Response,
                       user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    try:
        wq.mark_seen(db, user)
    except IntegrityError:
        db.rollback()
    return {"ok": True}


@router.post("/api/winter-quests/remind")
def winter_quests_remind(payload: Remind, request: Request, response: Response,
                         user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    if payload.email and not user.is_verified:
        raise HTTPException(409, "Confirm your email address first, then turn this on.")
    if wq.set_reminder(db, user, payload.email, payload.push, payload.tz) is None:
        raise HTTPException(409, "Winter quests aren't running right now.")
    return _card(db, user, payload.tz, full=True)


@router.post("/api/winter-quests/hide")
def winter_quests_hide(request: Request, response: Response, user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _no_store(response)
    wq.set_hidden(db, user, True)
    return {"hidden": True}


@router.post("/api/winter-quests/show")
def winter_quests_show(payload: Local, request: Request, response: Response,
                       user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    wq.set_hidden(db, user, False)
    return _card(db, user, payload.tz, full=True)


# ---------------------------------------------------------------- the page

def _quest_list() -> str:
    sizes = {1: ("Small", "1 stamp"), 2: ("Middle", "2 stamps"), 3: ("Stretch", "3 stamps")}
    groups = []
    for tier in (1, 2, 3):
        name, worth = sizes[tier]
        items = "".join(f'<li><strong>{_e(wq.QUESTS[key][1])}</strong><span>{_e(wq.QUESTS[key][2])}</span></li>'
                        for key in wq.TIERS[tier])
        groups.append(f'<div class="wq-pool__group wq-pool__group--t{tier}"><h3>{name} <small>{worth}</small></h3>'
                      f'<ul>{items}</ul></div>')
    return "".join(groups)


def _weeks_list(season: int) -> str:
    rows = []
    for number, monday in enumerate(wq.season_weeks(season), start=1):
        name, line = wq.week_name(season, number)
        rows.append(f'<li><span class="wq-weeks__date">{_e(monday.strftime("%b %d").replace(" 0", " "))}</span>'
                    f'<strong>{_e(name)}</strong><span>{_e(line)}</span></li>')
    return "".join(rows)


FAQ = (
    ("Do I have to tick anything?", "No. Quests fill in from what you already log: finishes, ratings, episodes, page "
     "counts, notes, new titles. Open the page or your home screen and they're counted."),
    ("What if I miss a week?", "Nothing you earned goes away. Each Monday brings three new quests whatever happened "
     "the week before. If you log things in a week but never open OmniTrackr, those quests still count next time you do."),
    ("When does a week start?", "Monday at midnight where you are, going by your browser's clock. The trail runs from "
     "December 28 to the end of February 28."),
    ("Can I change a quest?", "Once a week you can swap one quest you haven't done for another of the same size. "
     "Recommending to a friend only comes up if you have friends on OmniTrackr."),
    ("Does anyone else see my stamps?", "No. The trail is yours. The Trailblazer badge shows on your badge shelf, "
     "the same as the other badges."),
)


def page_content(season: int, signed_in: bool, preview: bool = False) -> str:
    info = wq.SEASONS[season]
    start = info["start"].strftime("%B %d").replace(" 0", " ")
    end = wq.season_end(season).strftime("%B %d").replace(" 0", " ")
    notice = ('<p class="wq-preview" role="note">Preview for site admins: members see this from '
              f'{_e(info["teaser"].isoformat())}.</p>') if preview else ""
    if signed_in:
        mine = ('<section id="mine" class="wq-mine" data-wq-mine aria-live="polite">'
                '<p class="wq-loading">Loading your trail…</p>'
                '<noscript><p>Your trail needs JavaScript to draw. The quests below are the full list.</p></noscript>'
                '</section>')
    else:
        mine = ('<section id="mine" class="wq-mine wq-mine--guest">'
                '<div class="wq-guest"><h2>Your own trail starts with a free library</h2>'
                '<p>Sign up, add a few things you\'re watching, reading or playing, and your quests show up on your '
                'home screen every Monday.</p>'
                f'<a class="wq-btn" href="/?next={SIGNUP_NEXT}#signup">Start my library, free</a></div>'
                '<div class="wq-map" data-wq-sample aria-hidden="true"></div></section>')
    faq = "".join(f'<details class="wq-faq__item"><summary>{_e(q)}</summary><p>{_e(a)}</p></details>' for q, a in FAQ)
    markers = "".join(f'<li><strong>{_e(name)}</strong><span>{at} stamp{"s" if at != 1 else ""}</span></li>'
                      for at, name, _line in wq.MARKERS)
    return "".join([
        f'<article class="wq-page" data-wq-season="{season}" data-wq-member="{"1" if signed_in else "0"}">',
        notice,
        '<header class="wq-hero"><div class="wq-hero__snow" aria-hidden="true"></div>',
        f'<p class="wq-eyebrow">Winter {season - 1}–{str(season)[2:]} · {start} to {end}</p>',
        '<h1>Winter quests</h1>',
        '<p class="wq-deck">Three small quests every Monday for nine weeks. They fill in from what you log, '
        'and every stamp moves you up the trail.</p></header>',
        mine,
        '<section class="wq-section" aria-labelledby="wq-how"><h2 id="wq-how">How it works</h2>'
        '<ol class="wq-how"><li><strong>Monday</strong><span>You get three quests: a small one worth 1 stamp, a middle '
        'one worth 2 and a stretch worth 3.</span></li>'
        f'<li><strong>All week</strong><span>Log what you watch, read, play and listen to. Do all three quests and you get '
        f'{wq.SWEEP_BONUS} bonus stamps.</span></li>'
        '<li><strong>Up the trail</strong><span>Stamps add up past five markers to the summit. One swap a week if a '
        'quest doesn\'t suit you.</span></li></ol>'
        f'<ul class="wq-markers">{markers}</ul></section>',
        f'<section class="wq-section" aria-labelledby="wq-weeks-h"><h2 id="wq-weeks-h">The nine weeks</h2>'
        f'<ol class="wq-weeks">{_weeks_list(season)}</ol></section>',
        f'<section class="wq-section" aria-labelledby="wq-pool-h"><h2 id="wq-pool-h">Every quest you might get</h2>'
        f'<div class="wq-pool">{_quest_list()}</div></section>',
        f'<section class="wq-section wq-faq" aria-labelledby="wq-faq-h"><h2 id="wq-faq-h">Questions</h2>{faq}</section>',
        '</article>',
    ])


def _head() -> str:
    return (f'<link rel="stylesheet" href="/static/winter-quests.css?v={CSS_VERSION}">'
            f'<script src="/static/winter-quests.js?v={JS_VERSION}" defer></script>')


@router.get(wq.BASE_PATH, include_in_schema=False)
def winter_quests_page(request: Request, user=Depends(get_optional_current_user)):
    from datetime import timedelta
    from .discover import page
    now = wq._now()
    season = wq.page_season((now + timedelta(hours=14)).date()) or wq.page_season(now.date())
    preview = False
    if season is None and user is not None and is_site_admin(user):
        season, preview = max(wq.SEASONS), True
    if season is None:
        raise HTTPException(status_code=404, detail="Winter quests aren't running right now.")
    content = page_content(season, user is not None, preview=preview)
    response = page("Winter quests", "Three small quests every Monday through January and February, filled in from "
                    "what you log on OmniTrackr.", wq.BASE_PATH, content, head=_head(), member=user is not None,
                    indexable=False)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response
