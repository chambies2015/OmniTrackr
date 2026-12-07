"""/roadmap: what shipped lately and the monthly vote on what gets built next (Dec 2026).
The vote itself lives in app/roadmap.py. Every form here is a plain POST that comes back to the page."""
from __future__ import annotations

from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .. import admin_access, models, roadmap as rm, support_asks, supporters
from ..dependencies import get_db, get_optional_current_user

router = APIRouter(tags=["public"])

CSS_VERSION = "20261207-rmsweep-1"
JS_VERSION = "20261207-roadmap-1"

# Messages after a form, by code, so nothing typed ends up in the address bar.
NOTICES = {
    "backed": "Backed. It counts toward this month's vote.",
    "unbacked": "Taken back. That backing is free to use on another idea.",
    "full": f"You've backed {rm.BACK_LIMIT} ideas already. Take one back to back this one.",
    "already": "You've already backed that one.",
    "gone": "That idea isn't on the ballot any more.",
    "notyours": "You hadn't backed that one.",
    "suggested": "Thanks. Your idea is waiting for a read, and it goes on the ballot once it's been checked.",
    "waiting": "You already have an idea waiting for a read. Once that one is looked at you can send another.",
    "many": f"That's {rm.SUGGEST_LIMIT} ideas in 30 days. Send the next one a little later.",
    "short": f"Give the idea a name of at least {rm.TITLE_MIN} characters.",
    "long": f"Keep the name under {rm.TITLE_MAX} characters and the details under {rm.BLURB_MAX}.",
    "owner": "Done.",
    "state": "That idea has moved on since the page loaded.",
    "link": "The link has to be a path on this site, like /changelog.",
}
SUPPORT_LINK = "/supporters?from=roadmap"


def _e(value) -> str:
    return escape(str(value), quote=True)


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _login_link(label: str) -> str:
    return f'<a class="rm-btn rm-btn--ghost" href="/?next={quote(rm.PATH, safe="")}#login">{_e(label)}</a>'


def _kofi_button(label: str = "Support on Ko-fi ↗") -> str:
    return (f'<a class="rm-btn rm-btn--kofi" data-kofi data-kofi-place="roadmap" href="{_e(supporters.KOFI_URL)}" '
            f'target="_blank" rel="noopener noreferrer">{_e(label)}</a>')


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


# ---------------------------------------------------------------- pieces

def _idea_html(row: dict, place: int, top_points: int, user, mine: set, room: bool) -> str:
    idea = row["idea"]
    points, backers = row["points"], row["backers"]
    width = round(100 * points / top_points) if top_points else 0
    leading = place == 1 and points > 0
    if user is None:
        action = _login_link("Log in to back it")
    elif idea.id in mine:
        action = (f'<form method="post" action="{rm.PATH}/unback" class="rm-form">'
                  f'<input type="hidden" name="idea" value="{idea.id}">'
                  '<span class="rm-backed" aria-hidden="true">✓ Backed</span>'
                  '<button type="submit" class="rm-btn rm-btn--quiet">Take it back</button></form>')
    elif room:
        action = (f'<form method="post" action="{rm.PATH}/back" class="rm-form">'
                  f'<input type="hidden" name="idea" value="{idea.id}">'
                  f'<button type="submit" class="rm-btn">Back this</button></form>')
    else:
        action = '<p class="rm-muted">Take back one of yours to back this.</p>'
    who = '<p class="rm-who">Suggested by a member</p>' if idea.key is None else ""
    count = (f'{_plural(backers, "member", "members")} · {_plural(points, "point", "points")}' if backers
             else "No backing yet")
    flag = '<span class="rm-flag">Leading</span>' if leading else ""
    return (f'<li class="rm-idea{" rm-idea--mine" if idea.id in mine else ""}{" rm-idea--leading" if leading else ""}" '
            f'id="idea-{idea.id}">'
            f'<div class="rm-idea__head"><span class="rm-idea__place" aria-hidden="true">{place}</span>'
            f'<h3>{_e(idea.title)}</h3>{flag}</div>'
            f'<p class="rm-idea__blurb">{_e(idea.blurb)}</p>{who}'
            f'<div class="rm-meter rm-meter--{5 * round(width / 5)}" aria-hidden="true"><span></span></div>'
            f'<div class="rm-idea__foot"><p class="rm-count">{_e(count)}</p>{action}</div></li>')


def _support_box(db: Session, user) -> str:
    weight = rm.weight_for(db, user)
    if user is not None and weight > 1:
        return ('<aside class="rm-support rm-support--thanks" aria-label="Your backing">'
                f'<p><strong>Your backing counts {weight} points</strong> while your supporter perks are on. '
                'Thank you for keeping the lights on.</p></aside>')
    return ('<aside class="rm-support" aria-labelledby="rm-support-title">'
            f'<h3 id="rm-support-title">Want a louder vote?</h3>'
            f'<p>Every member gets the same {rm.BACK_LIMIT} backings, and anyone can suggest an idea. The one difference: '
            f'while someone supports OmniTrackr on Ko-fi, their backing counts {rm.SUPPORTER_WEIGHT} points instead of 1. '
            'A $3 coffee does it for a month.</p>'
            f'<p class="rm-support__actions">{_kofi_button()}'
            f'<a class="rm-btn rm-btn--ghost" href="{SUPPORT_LINK}">What else supporters get</a></p>'
            '<p class="rm-muted">Use the same email on Ko-fi as here and it switches on by itself.</p></aside>')


def _suggest_html(db: Session, user) -> str:
    if user is None:
        return ('<details class="rm-suggest"><summary>Suggest an idea</summary>'
                f'<p>Members can send an idea for the ballot. {_login_link("Log in to suggest one")}</p></details>')
    pending = rm.pending_for(db, user)
    if pending is not None:
        return ('<div class="rm-suggest rm-suggest--waiting"><p><strong>Your idea is waiting for a read:</strong> '
                f'{_e(pending.title)}. It goes on the ballot once it has been checked.</p></div>')
    return (
        '<details class="rm-suggest"><summary>Suggest an idea</summary>'
        f'<form method="post" action="{rm.PATH}/suggest" class="rm-suggest__form">'
        f'<label for="rm-title">What should OmniTrackr do?</label>'
        f'<input id="rm-title" name="title" required minlength="{rm.TITLE_MIN}" maxlength="{rm.TITLE_MAX}" '
        'placeholder="Track concerts I went to" autocomplete="off">'
        f'<label for="rm-blurb">Why would you use it? <span class="rm-muted">(optional)</span></label>'
        f'<textarea id="rm-blurb" name="blurb" rows="3" maxlength="{rm.BLURB_MAX}" '
        'placeholder="I go to a lot of gigs and want them next to the albums."></textarea>'
        '<p class="rm-muted">Ideas are read before they go on the ballot, and your username isn\'t shown with it.</p>'
        '<button type="submit" class="rm-btn">Send the idea</button></form></details>')


def _round_html(db: Session) -> str:
    last = rm.latest_round(db)
    if last is None:
        return (f'<p class="rm-round">The first vote runs through December, so the first winner is built in January. '
                f'{_e(_plural(rm.days_left(), "day", "days"))} left.</p>')
    if last.idea_id is None:
        return (f'<p class="rm-round">Nobody backed anything in {_e(rm.month_name(last.month))}, so this month\'s vote '
                f'decides the next build. It closes at the end of {_e(rm.closes_on())}.</p>')
    idea = db.get(models.RoadmapIdea, last.idea_id)
    title = _e(idea.title) if idea else "an idea that has since been taken off"
    return (f'<p class="rm-round">{_e(rm.month_name(last.month))}\'s vote went to <a href="#built">{title}</a> with '
            f'{_e(_plural(last.points, "point", "points"))}. This month\'s vote closes at the end of {_e(rm.closes_on())}.</p>')


def _ballot_html(db: Session, user, notice: str) -> str:
    rows = rm.open_ideas(db)
    mine = rm.my_backing(db, user)
    room = len(mine) < rm.BACK_LIMIT
    top = max((row["points"] for row in rows), default=0)
    ideas = "".join(_idea_html(row, place, top, user, mine, room) for place, row in enumerate(rows, start=1))
    if user is None:
        yours = (f'<p class="rm-yours">Members back up to {rm.BACK_LIMIT} ideas. Backing is free and you can move it '
                 'whenever you like.</p>')
    else:
        weight = rm.weight_for(db, user)
        yours = (f'<p class="rm-yours">You\'ve backed {len(mine)} of {rm.BACK_LIMIT}. Each of your backings is worth '
                 f'{_plural(weight, "point", "points")}.</p>')
    notice_html = f'<p class="rm-notice" role="status">{_e(notice)}</p>' if notice else ""
    return (
        '<section class="public-section rm" id="vote" aria-labelledby="vote-heading">'
        '<h2 id="vote-heading">Vote on what gets built next</h2>'
        '<p>Each month, the idea with the most backing at the end of the month is the next thing built. '
        'Back the ones you would actually use. Nobody sees who backed what.</p>'
        f'{_round_html(db)}{notice_html}{yours}'
        f'<ol class="rm-ideas">{ideas or "<li class=rm-muted>Nothing is on the ballot right now.</li>"}</ol>'
        f'{_suggest_html(db, user)}{_support_box(db, user)}</section>')


def _built_html(db: Session) -> str:
    ideas = rm.built_ideas(db)
    if not ideas:
        body = ('<p>Nothing has won a vote yet. When December\'s vote closes, the winner shows up here while it\'s '
                'being built, and again with a link once it ships.</p>')
    else:
        items = []
        # Only an idea that a month's vote picked says it won one; the owner can also start or ship an idea
        # straight from the ballot.
        voted = {idea_id for (idea_id,) in db.query(models.RoadmapRound.idea_id).filter(
            models.RoadmapRound.idea_id.in_([idea.id for idea in ideas])).all()}
        for idea in ideas:
            when = rm.month_name(idea.round_month) if idea.round_month and idea.id in voted else ""
            if idea.status == "building":
                state = f'<span class="rm-state rm-state--building">Being built</span>'
                more = f'<p class="rm-muted">Won the {_e(when)} vote.</p>' if when else ""
            else:
                state = '<span class="rm-state rm-state--shipped">Shipped</span>'
                link = (f' <a href="{_e(idea.shipped_link)}">See it</a>' if idea.shipped_link else "")
                more = f'<p class="rm-muted">Won the {_e(when)} vote.{link}</p>' if when else (
                    f'<p class="rm-muted">{link}</p>' if link else "")
            items.append(f'<li class="rm-built__item">{state}<h3>{_e(idea.title)}</h3>'
                         f'<p>{_e(idea.blurb)}</p>{more}</li>')
        body = f'<ul class="rm-built">{"".join(items)}</ul>'
    return ('<section class="public-section" id="built" aria-labelledby="built-heading">'
            f'<h2 id="built-heading">Being built and shipped</h2>{body}</section>')


def _shipped_html() -> str:
    entries = support_asks.recent_work(6)
    rows = "".join(
        f'<div class="roadmap-card"><p class="rm-date">{_e(date)}</p><h3><a href="/changelog#{_e(anchor)}">{_e(title)}</a></h3></div>'
        for anchor, date, title in entries)
    return ('<section class="public-section" aria-labelledby="shipped-heading">'
            '<h2 id="shipped-heading">Recently shipped</h2>'
            '<p>The newest changes, straight from the <a href="/changelog">changelog</a>. Security checks and speed '
            'work happen every week too, and they are in the changelog with the rest.</p>'
            f'<div class="roadmap-grid">{rows}</div></section>')


def _owner_html(db: Session, user) -> str:
    if not admin_access.is_site_admin(user):
        return ""

    def form(idea, action: str, label: str, extra: str = "") -> str:
        return (f'<form method="post" action="{rm.PATH}/owner" class="rm-form rm-form--owner">'
                f'<input type="hidden" name="idea" value="{idea.id}"><input type="hidden" name="action" value="{action}">'
                f'{extra}<button type="submit" class="rm-btn rm-btn--quiet">{_e(label)}</button></form>')

    rows = []
    pending = rm.pending_ideas(db)
    # Members never see who suggested an idea; the owner does, to spot one person sending the same thing.
    names = dict(db.query(models.User.id, models.User.username).filter(
        models.User.id.in_({idea.suggested_by for idea in pending if idea.suggested_by})).all()) if pending else {}
    for idea in pending:
        who = names.get(idea.suggested_by)
        by = f' <span class="rm-muted">from {_e(who)}</span>' if who else ""
        rows.append(f'<li><strong>{_e(idea.title)}</strong>{by}<p>{_e(idea.blurb) or "<em>No details.</em>"}</p>'
                    f'<div class="rm-owner__acts">{form(idea, "approve", "Put it on the ballot")}{form(idea, "decline", "Turn it down")}</div></li>')
    for idea in rm.built_ideas(db, limit=50):
        if idea.status == "building":
            link_input = (f'<label class="rm-muted" for="ship-{idea.id}">Link</label>'
                          f'<input id="ship-{idea.id}" name="link" maxlength="{rm.LINK_MAX}" placeholder="/changelog#...">')
            rows.append(f'<li><strong>{_e(idea.title)}</strong> is being built.'
                        f'<div class="rm-owner__acts">{form(idea, "ship", "Mark it shipped", link_input)}</div></li>')
    for row in rm.open_ideas(db):
        rows.append(f'<li><strong>{_e(row["idea"].title)}</strong> is open ({_plural(row["points"], "point", "points")}).'
                    f'<div class="rm-owner__acts">{form(row["idea"], "build", "Build it now")}{form(row["idea"], "decline", "Take it off")}</div></li>')
    return ('<section class="public-section rm-owner" aria-labelledby="owner-heading">'
            '<h2 id="owner-heading">Owner tools</h2><p class="rm-muted">Only you see this. Members are told when an idea '
            f'they backed wins or ships.</p><ul class="rm-owner__list">{"".join(rows)}</ul></section>')


def sections(db: Session, user, notice: str = "") -> dict:
    rm.ensure_seeds(db)
    rm.settle(db)
    return {
        "<!--ROADMAP_VOTE-->": _ballot_html(db, user, notice) + _built_html(db) + _owner_html(db, user),
        "<!--ROADMAP_SHIPPED-->": _shipped_html(),
    }


# ---------------------------------------------------------------- routes

@router.get(rm.PATH, tags=["public"])
def roadmap_page(request: Request, done: str = Query("", max_length=16), user=Depends(get_optional_current_user),
                 db: Session = Depends(get_db)):
    from ..main import strict_template_response
    if _person(request):
        support_asks.count("roadmap_seen")
    response = strict_template_response("roadmap.html", request, replacements=sections(db, user, NOTICES.get(done, "")))
    if response is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Page not found")
    response.headers["Cache-Control"] = "private, no-cache"
    return response


def _back(code: str, anchor: str = "#vote") -> RedirectResponse:
    return RedirectResponse(f"{rm.PATH}?done={code}{anchor}", status_code=303)


def _signed_in(user) -> Optional[RedirectResponse]:
    if user is None:
        return RedirectResponse(f'/?next={quote(rm.PATH, safe="")}#login', status_code=303)
    return None


def _idea_id(value: str) -> Optional[int]:
    return int(value) if value.isascii() and value.isdigit() and len(value) < 10 else None


@router.post(rm.PATH + "/back", include_in_schema=False)
def back_idea(request: Request, idea: str = Form("", max_length=12), user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if (redirect := _signed_in(user)) is not None:
        return redirect
    idea_id = _idea_id(idea)
    if idea_id is None:
        return _back("gone")
    try:
        rm.back(db, user, idea_id)
    except rm.RoadmapError as error:
        return _back(error.code)
    support_asks.count("roadmap_back")
    return _back("backed", f"#idea-{idea_id}")


@router.post(rm.PATH + "/unback", include_in_schema=False)
def unback_idea(request: Request, idea: str = Form("", max_length=12), user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if (redirect := _signed_in(user)) is not None:
        return redirect
    idea_id = _idea_id(idea)
    if idea_id is None:
        return _back("gone")
    try:
        rm.unback(db, user, idea_id)
    except rm.RoadmapError as error:
        return _back(error.code)
    return _back("unbacked", f"#idea-{idea_id}")


@router.post(rm.PATH + "/suggest", include_in_schema=False)
def suggest_idea(request: Request, title: str = Form("", max_length=400), blurb: str = Form("", max_length=2000),
                 user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if (redirect := _signed_in(user)) is not None:
        return redirect
    try:
        rm.suggest(db, user, title, blurb)
    except rm.RoadmapError as error:
        return _back(error.code)
    support_asks.count("roadmap_suggest")
    return _back("suggested")


@router.post(rm.PATH + "/owner", include_in_schema=False)
def owner_idea(request: Request, idea: str = Form("", max_length=12), action: str = Form("", max_length=12),
               link: str = Form("", max_length=400), user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if (redirect := _signed_in(user)) is not None:
        return redirect
    if not admin_access.is_site_admin(user):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Not found")
    idea_id = _idea_id(idea)
    if idea_id is None:
        return _back("gone", "#owner-heading")
    try:
        rm.owner_action(db, idea_id, action, link)
    except rm.RoadmapError as error:
        return _back(error.code, "#owner-heading")
    return _back("owner", "#owner-heading")


@router.get("/api/roadmap/home", include_in_schema=False)
def home_card(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from fastapi.responses import JSONResponse
    data = rm.home(db, user) if user is not None else {"show": False}
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})
