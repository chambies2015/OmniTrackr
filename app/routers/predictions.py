"""Call it: the hub (/predictions), league pages (/predictions/<token>), calls, results and pictures (see app/predictions.py)."""
from __future__ import annotations

from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import funnel, image_sizes, predictions, predictions_card, title_pages, top_nine
from ..admin_access import is_site_admin
from ..auth import AUTH_COOKIE_NAME
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from ..visitor_identity import set_visitor_cookie, visitor_identity
from .discover import page

router = APIRouter(tags=["predictions"])
SHORT = top_nine.KIND_SHORT
SEARCH_WORDS = {"movie": "a film", "tv": "a show", "game": "a game", "album": "an album", "book": "a book",
                "anime": "an anime"}
CSS_VERSION = "20261205-predictions-2"
JS_VERSION = "20261205-predictions-2"
SITE = "https://omnitrackr.xyz"
SEASON = predictions.SEASON
DESCRIPTION = (f"Call the {SEASON} media year before it happens: the biggest film, Game of the Year, the Emmys, the "
               "Booker and more. Send the link to friends and the league keeps score as the answers come in. Free, "
               "no account needed.")


def _e(value) -> str:
    # Braces too, so a name someone typed can never look like a page template placeholder.
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


def _fail(error: predictions.PredictionError):
    raise HTTPException(error.status, error.message)


def _league_or_404(db: Session, token: str, *, lock: bool = False):
    league = predictions.by_token(db, token, lock=lock)
    if league is None:
        raise HTTPException(404, "This league isn't here anymore")
    return league


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _head() -> str:
    return (f'<link rel="stylesheet" href="/static/predictions.css?v={CSS_VERSION}">'
            f'<script src="/static/predictions.js?v={JS_VERSION}" defer></script>')


# ---------------------------------------------------------------- request bodies

class Pick(BaseModel):
    title: str = Field(..., max_length=300)
    kind: Optional[str] = Field(None, max_length=10)
    year: Optional[int] = None
    slug: Optional[str] = Field(None, max_length=140)
    creator: Optional[str] = Field(None, max_length=200)
    image: Optional[str] = Field(None, max_length=1000)


class BallotBody(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    picks: dict[str, Optional[Pick]] = Field(default_factory=dict, max_length=len(predictions.QUESTIONS))
    wildcard: Optional[str] = Field(None, max_length=300)
    key: Optional[str] = Field(None, max_length=80)
    ballot_id: Optional[PositiveDatabaseId] = None


class StartBody(BallotBody):
    league: Optional[str] = Field(None, max_length=120)


class LeagueBody(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    key: Optional[str] = Field(None, max_length=80)


class LeagueKey(BaseModel):
    key: Optional[str] = Field(None, max_length=80)


class BallotKeys(BaseModel):
    key: Optional[str] = Field(None, max_length=80)
    league_key: Optional[str] = Field(None, max_length=80)


class MeBody(BaseModel):
    key: Optional[str] = Field(None, max_length=80)
    ballot_id: Optional[PositiveDatabaseId] = None


class ClaimLink(BaseModel):
    token: str = Field(..., max_length=40)
    key: str = Field(..., max_length=80)
    id: Optional[PositiveDatabaseId] = None


class ClaimBody(BaseModel):
    leagues: list[ClaimLink] = Field(default_factory=list, max_length=predictions.CLAIM_MAX)
    ballots: list[ClaimLink] = Field(default_factory=list, max_length=predictions.CLAIM_MAX)


class ResultBody(BaseModel):
    question: str = Field(..., max_length=20)
    answers: list[str] = Field(default_factory=list, max_length=6)
    note: Optional[str] = Field(None, max_length=300)


def _payload(body: BallotBody) -> dict:
    payload = body.model_dump()
    payload["picks"] = {question: pick for question, pick in payload["picks"].items() if pick}
    return payload


# ---------------------------------------------------------------- shared bits of HTML

def _poster(tile: dict, size: int = 200) -> str:
    if tile.get("image"):
        return (f'<img class="ci-poster" src="{_e(image_sizes.sized(tile["image"], size))}" alt="" loading="lazy" '
                'decoding="async" referrerpolicy="no-referrer" width="48" height="64">')
    label = SHORT.get(tile.get("kind"), "?")
    return (f'<span class="ci-poster ci-poster--text ci-kind--{_e(tile.get("kind"))}" aria-hidden="true">'
            f'{_e(label[:1])}</span>')


def _fields() -> str:
    rows = []
    for index, (question, label, kind, how, _day) in enumerate(predictions.QUESTIONS, start=1):
        open_now = predictions.is_open(question)
        lock = (f'<span class="ci-lock">Locks {_e(predictions.day_words(question))}</span>' if open_now
                else '<span class="ci-lock ci-lock--shut">Locked</span>')
        search = (
            '<div class="ci-chosen" data-ci-chosen hidden></div>'
            f'<div class="ci-search" data-ci-search><input id="ciF-{question}" type="search" maxlength="80" '
            f'autocomplete="off" spellcheck="false" placeholder="Search for {_e(SEARCH_WORDS[kind])}, or type it" '
            'data-ci-input><div class="ci-results" data-ci-results hidden></div></div>'
            if open_now else '<div class="ci-chosen" data-ci-chosen hidden></div>')
        rows.append(
            f'<li class="ci-field{"" if open_now else " ci-field--locked"}" data-ci-field="{question}" '
            f'data-kind="{kind}" data-open="{"true" if open_now else "false"}">'
            f'<div class="ci-field__head"><span class="ci-num" aria-hidden="true">{index:02d}</span>'
            f'<label for="ciF-{question}"><strong>{_e(label)}</strong><span class="ci-how">{_e(how)}</span></label>'
            f'{lock}</div>{search}</li>')
    return "".join(rows)


def _ballot_form(*, title: str, submit: str, signed_in_name: str = "", league_field: bool = False,
                 hidden: bool = False) -> str:
    league = (f'<label for="ciLeague">League name <span class="muted">(optional)</span></label>'
              f'<input id="ciLeague" type="text" maxlength="{predictions.MAX_NAME}" autocomplete="off" '
              'placeholder="The group chat, the office, the family" data-ci-league>' if league_field else "")
    prefill = f' value="{_e(signed_in_name)}"' if signed_in_name else ""
    minimum = min(predictions.MIN_CALLS, len(predictions.open_questions()))
    return (
        f'<form class="ci-card ci-form" data-ci-form{" hidden" if hidden else ""}>'
        f'<h2 data-ci-form-title>{_e(title)}</h2>'
        f'<label for="ciPerson">Your name</label><input id="ciPerson" type="text" maxlength="{predictions.MAX_PERSON}" '
        f'autocomplete="nickname" placeholder="What your friends call you" data-ci-person{prefill}>'
        f'<ol class="ci-fields">{_fields()}</ol>'
        '<div class="ci-wild"><label for="ciWild"><strong>Your wild card</strong> <span class="muted">(optional)</span>'
        '<span class="ci-how">One thing you think will happen in the year that nobody else will call. It isn\'t '
        'scored, but everyone in the league will see it in December.</span></label>'
        f'<textarea id="ciWild" rows="2" maxlength="{predictions.MAX_WILDCARD}" '
        'placeholder="A video game film wins Best Picture" data-ci-wild></textarea></div>'
        f'{league}'
        f'<p class="muted ci-skip">Skip any you can\'t call. At least {minimum}, please.</p>'
        f'<div class="ci-row"><button type="submit" class="button" data-ci-submit>{_e(submit)}</button>'
        '<button type="button" class="button button--ghost" data-ci-cancel hidden>Cancel</button></div>'
        '<p class="ci-status" data-ci-form-status role="status" aria-live="polite"></p>'
        '<noscript><p class="ci-status">Making calls needs JavaScript.</p></noscript></form>')


def _rules() -> str:
    rows = "".join(
        f'<li><strong>{_e(label)}</strong>: {_e(how)} Locks at the end of {_e(predictions.day_words(question))}.</li>'
        for question, label, _kind, how, _day in predictions.QUESTIONS)
    return (
        '<section class="editorial ci-rules" aria-labelledby="ciRules"><h2 id="ciRules">How the scoring works</h2>'
        '<p>Every question has one answer that somebody official announces during the year. A right call is worth a '
        'point. There are no points for coming close, and nothing is taken off for a miss or a skip.</p>'
        '<p>Each question locks on its own date, before the field gets obvious. The Emmy and Booker questions stay '
        'open until the end of June because nobody knows the nominees before July. After a question locks, the '
        'calls on it can\'t be changed, and anyone who joins later skips it.</p>'
        f'<ul class="ci-rulelist">{rows}</ul>'
        '<p>A call counts if it names the winner, whatever the capitals or punctuation. When a winner goes by two '
        'names, both count. Ties share a place.</p></section>')


# ---------------------------------------------------------------- the hub

def _consensus_html(data: dict) -> str:
    if not data:
        return ""
    blocks = []
    for question, label, _kind, _how, _day in predictions.QUESTIONS:
        entry = data.get(question)
        if not entry:
            continue
        rows = "".join(
            f'<li>{_poster(tile)}<span class="ci-cons__title">{_e(tile["title"])}</span>'
            f'<span class="ci-cons__pct">{round(100 * count / entry["total"])}%</span></li>'
            for tile, count in entry["top"])
        blocks.append(f'<li class="ci-cons__q"><h3>{_e(label)}</h3><ol>{rows}</ol></li>')
    if not blocks:
        return ""
    return ('<section class="ci-card ci-cons" aria-labelledby="ciConsTitle"><h2 id="ciConsTitle">What people are '
            f'calling</h2><p class="muted">Across every league on OmniTrackr.</p><ul class="ci-cons__list">'
            f'{"".join(blocks)}</ul></section>')


def _admin_html(db: Session) -> str:
    settled = predictions.results(db)
    rows = []
    for question, label, _kind, _how, _day in predictions.QUESTIONS:
        now = "; ".join(settled[question]["answers"]) if question in settled else ""
        rows.append(f'<li><label for="ciA-{question}">{_e(label)}</label>'
                    f'<input id="ciA-{question}" type="text" maxlength="400" value="{_e(now)}" '
                    f'placeholder="Winner; other name it goes by" data-ci-admin="{question}">'
                    f'<button type="button" class="button button--ghost" data-ci-admin-save="{question}">Save</button>'
                    '</li>')
    return ('<section class="ci-card ci-admin" aria-labelledby="ciAdminTitle"><h2 id="ciAdminTitle">Enter answers '
            '(site admin)</h2><p class="muted">Separate other names with a semicolon. Saving the first time tells '
            'every member with a call on it. Empty the box and save to clear a mistake.</p>'
            f'<ul class="ci-admin__list">{"".join(rows)}</ul>'
            '<p class="ci-status" data-ci-admin-status role="status" aria-live="polite"></p></section>')


@router.get("/predictions", include_in_schema=False)
def hub_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    signed_in = user is not None
    is_open = predictions.season_open()
    try:
        consensus = predictions.consensus(db)
    except Exception:
        db.rollback()
        consensus = {}
    form = (_ballot_form(title="Make your calls", submit="Lock in my calls",
                         signed_in_name=user.username[:predictions.MAX_PERSON] if signed_in else "",
                         league_field=True)
            if is_open else
            f'<section class="ci-card"><h2>Every {SEASON} call has locked</h2><p>The leagues stay up and keep score '
            'until the last answer is in.</p></section>')
    content = (
        f'<header class="hero ci-hero"><p class="eyebrow">CALL IT · {SEASON}</p>'
        f'<h1>Call the {SEASON} media year before it happens</h1>'
        '<p>Nine questions that get a real answer during the year: the biggest film, Game of the Year, the Emmys, the '
        'Booker and more. Make your calls, send the link to friends, and the league keeps score as the answers come '
        'in. Free, and nobody needs an account.</p></header>'
        f'<div class="ci-layout" id="callIt" data-season="{SEASON}" data-signed-in="{"true" if signed_in else "false"}">'
        f'<div class="ci-main">{form}</div>'
        '<aside class="ci-side">'
        '<section class="ci-card ci-steps" aria-labelledby="ciStepsTitle"><h2 id="ciStepsTitle">How a league works</h2>'
        '<ol><li><strong>Make your calls.</strong> One title per question. Skip the ones you have no idea about.</li>'
        '<li><strong>Send the link.</strong> Friends make their calls on the same league, with or without an account.'
        '</li><li><strong>Wait for the year.</strong> Answers land from January to December, and the league table '
        'updates each time.</li></ol></section>'
        '<section class="ci-card ci-mine" data-ci-mine hidden aria-labelledby="ciMineTitle">'
        '<h2 id="ciMineTitle">Your leagues</h2><ul class="ci-mine__list" data-ci-mine-list></ul></section>'
        f'{_consensus_html(consensus)}'
        f'{_admin_html(db) if signed_in and is_site_admin(user) else ""}'
        '</aside></div>' + _rules())
    # Not indexed: it is a game page with little to read, and the site is under AdSense review.
    response = page(f"Call it: your {SEASON} predictions", DESCRIPTION, "/predictions", content, indexable=False,
                    head=_head(), member=signed_in)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- APIs

def _ballot_reply(league, ballot, key: Optional[str]) -> dict:
    reply = {"id": ballot.id, "name": ballot.name, "count": ballot.pick_count, "member": ballot.user_id is not None,
             "token": league.token, "path": predictions.path_for(league)}
    if key:
        reply["key"] = key
    return reply


@router.post("/api/predictions")
def start_league(body: StartBody, request: Request, response: Response,
                 user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Make your calls and start a league with them. Works without an account."""
    _private(response)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    payload = _payload(body)
    payload["league"] = body.league
    try:
        made = predictions.start(db, user, visitor, payload)
    except predictions.PredictionError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    funnel.record("predictions_made", request)
    reply = predictions.owner_reply(made["league"], made["key"])
    reply["ballot"] = _ballot_reply(made["league"], made["ballot"], made["ballot_key"])
    return reply


@router.get("/api/predictions/mine")
def my_leagues(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return {"leagues": predictions.mine(db, user), "latest": predictions.latest_calls(db, user)}


@router.post("/api/predictions/claim")
def claim(body: ClaimBody, request: Request, response: Response, user=Depends(get_current_user),
          db: Session = Depends(get_db)):
    """Leagues and calls this browser made before signing up move into the account."""
    _private(response)
    moved = predictions.claim(db, user, [link.model_dump() for link in body.leagues],
                              [link.model_dump() for link in body.ballots])
    if moved["leagues"] or moved["ballots"]:
        funnel.record("predictions_claimed", request)
    return moved


@router.post("/api/predictions/results")
def enter_result(body: ResultBody, request: Request, response: Response, user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Site admins enter a question's answer as it is announced (no answers clears a mistake)."""
    _private(response)
    if not is_site_admin(user):
        raise HTTPException(403, "Only the site owner can enter answers.")
    try:
        return predictions.settle(db, body.question, body.answers, body.note)
    except predictions.PredictionError as error:
        _fail(error)


@router.get("/api/predictions/{token}")
def get_league(token: str, request: Request, response: Response, user=Depends(get_optional_current_user),
               db: Session = Depends(get_db)):
    _private(response)
    league = _league_or_404(db, token)
    state = predictions.public_state(db, league)
    state["yours"] = user is not None and league.owner_id == user.id
    state["mine"] = predictions.own_ballot_state(predictions.ballot_for(league, user))
    return state


@router.post("/api/predictions/{token}/me")
def my_ballot(token: str, body: MeBody, request: Request, response: Response,
              user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """The viewer's own calls, so they can change them: by account, or by the key their browser holds."""
    _private(response)
    league = _league_or_404(db, token)
    return {"mine": predictions.own_ballot_state(predictions.ballot_for(league, user, body.key, body.ballot_id))}


@router.patch("/api/predictions/{token}")
def rename_league(token: str, body: LeagueBody, request: Request, response: Response,
                  user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    league = _league_or_404(db, token, lock=True)
    try:
        league = predictions.rename(db, league, user, body.model_dump())
    except predictions.PredictionError as error:
        _fail(error)
    return predictions.owner_reply(league)


@router.delete("/api/predictions/{token}", status_code=204)
def delete_league(token: str, request: Request, body: Optional[LeagueKey] = None,
                  user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    league = _league_or_404(db, token, lock=True)
    try:
        predictions.delete(db, league, user, body.key if body else None)
    except predictions.PredictionError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


@router.post("/api/predictions/{token}/ballots")
def save_ballot(token: str, body: BallotBody, request: Request, response: Response,
                user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Join the league with your calls, or change them (same account, or the key from the browser that made them)."""
    _private(response)
    league = _league_or_404(db, token, lock=True)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    existing = predictions.ballot_for(league, user, body.key, body.ballot_id)
    try:
        ballot, key = predictions.save_ballot(db, league, user, visitor, _payload(body))
    except predictions.PredictionError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    if existing is None:
        funnel.record("predictions_joined" if user is not None else "predictions_joined_guest", request)
    return _ballot_reply(league, ballot, key)


@router.delete("/api/predictions/{token}/ballots/{ballot_id}", status_code=204)
def remove_ballot(token: str, ballot_id: PositiveDatabaseId, request: Request, body: Optional[BallotKeys] = None,
                  user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    league = _league_or_404(db, token, lock=True)
    try:
        predictions.remove_ballot(db, league, ballot_id, user, body.key if body else None,
                                  body.league_key if body else None)
    except predictions.PredictionError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


@router.post("/api/predictions/{token}/keep")
def keep(token: str, request: Request, response: Response, user=Depends(get_current_user),
         db: Session = Depends(get_db)):
    """A member puts the titles they called in their library, not started."""
    _private(response)
    league = _league_or_404(db, token)
    mine = predictions.ballot_for(league, user)
    if mine is None:
        raise HTTPException(404, "You haven't made calls in this league with this account yet.")
    result = predictions.keep(db, user, mine)
    if result["added"]:
        funnel.record("predictions_kept", request)
    return result


# ---------------------------------------------------------------- the league page

def _not_found():
    from ..csp import strict_html_response
    from ..site_chrome import message_page
    response = strict_html_response(message_page(
        "League not found", "This league isn't here anymore",
        "Whoever started it may have deleted it. Starting a new one takes a couple of minutes.",
        actions=(("Make your calls", "/predictions"), ("See what OmniTrackr does", "/about"))), status_code=404)
    _private(response)
    return response


def _title_html(tile: dict) -> str:
    if tile.get("linked"):
        return f'<a href="/titles/{_e(tile["kind"])}/{_e(tile["slug"])}">{_e(tile["title"])}</a>'
    return _e(tile["title"])


def _linked(db: Session, questions: list) -> None:
    """Mark the calls that have a title page, so only those become links."""
    from .. import title_search
    pages = {(entry["kind"], entry["slug"]) for entry in title_search.index(db)}
    for question in questions:
        for group in question["groups"]:
            tile = group["tile"]
            slug = tile.get("slug") or title_pages.title_slug(tile["title"], tile.get("year"))
            tile["slug"] = slug
            tile["linked"] = (tile["kind"], slug) in pages


def _table(state: dict, owner: bool) -> str:
    standing = state["standings"]
    if not standing:
        return '<p class="muted">Nobody has made calls yet.</p>'
    scored = state["settled"] > 0
    rows = []
    for row in standing:
        remove = (f'<button type="button" class="ci-x" data-ci-remove="{row["id"]}" '
                  f'aria-label="Take {_e(row["name"])}\'s calls out of the league" hidden>×</button>')
        rows.append(f'<tr><td class="ci-place">{row["place"] if scored else "·"}</td>'
                    f'<th scope="row">{_e(row["name"])}{remove}</th>'
                    f'<td>{row["calls"]}</td><td class="ci-pts">{row["points"] if scored else "–"}</td></tr>')
    caption = (f'{state["settled"]} of {len(predictions.QUESTIONS)} answers are in' if scored
               else 'Points start when the first answer is in')
    return (f'<table class="ci-table"><caption>{_e(caption)}</caption><thead><tr><th scope="col">#</th>'
            '<th scope="col">Name</th><th scope="col">Calls</th><th scope="col">Points</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def _questions_html(questions: list) -> str:
    out = []
    for index, question in enumerate(questions, start=1):
        rows = []
        for group in question["groups"]:
            tile = group["tile"]
            names = ", ".join(group["names"])
            mark = ""
            if group["hit"] is True:
                mark = '<span class="ci-mark ci-mark--hit">Called it</span>'
            elif group["hit"] is False:
                mark = '<span class="ci-mark ci-mark--miss">Missed</span>'
            many = len(group["names"]) > 1
            rows.append(f'<li class="ci-call{" ci-call--hit" if group["hit"] else ""}">{_poster(tile)}'
                        f'<div class="ci-call__text"><strong>{_title_html(tile)}</strong>'
                        f'<span class="muted">{_e(names)}</span></div>'
                        + (f'<span class="ci-count">×{len(group["names"])}</span>' if many else '') + mark + '</li>')
        if question["answer"]:
            status = f'<p class="ci-answer"><span>Answer</span> <strong>{_e(question["answer"])}</strong></p>'
        elif question["open"]:
            status = f'<p class="ci-pending">Open until the end of {_e(question["locks"])}</p>'
        else:
            status = '<p class="ci-pending">Locked. Waiting for the answer</p>'
        body = (f'<ul class="ci-calls">{"".join(rows)}</ul>' if rows
                else '<p class="muted ci-empty">No calls on this one.</p>')
        out.append(f'<section class="ci-card ci-q" aria-labelledby="ciQ-{question["id"]}">'
                   f'<p class="ci-q__num">{index:02d}</p><h3 id="ciQ-{question["id"]}">{_e(question["label"])}</h3>'
                   f'{status}{body}</section>')
    return "".join(out)


def _wildcards(standing: list) -> str:
    rows = "".join(f'<li><q>{_e(row["wildcard"])}</q><span class="muted">{_e(row["name"])}</span></li>'
                   for row in standing if row.get("wildcard"))
    if not rows:
        return ""
    return ('<section class="ci-card ci-wilds" aria-labelledby="ciWildTitle"><h3 id="ciWildTitle">Wild cards</h3>'
            f'<ul>{rows}</ul></section>')


@router.get("/predictions/{token}", include_in_schema=False)
def league_page(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    league = predictions.by_token(db, token)
    if league is None:
        return _not_found()
    visitor, _, retained = visitor_identity(request)
    made_here = retained and league.owner_id is None and league.visitor == visitor
    owner = (user is not None and league.owner_id == user.id) or made_here
    if not owner and _person(request):
        predictions.count_view(db, league)
        if user is None:
            funnel.record("predictions_link_opened", request)
    ballots = predictions.ordered_ballots(db, league)
    state = predictions.public_state(db, league, ballots)
    try:
        _linked(db, state["questions"])
    except Exception:
        db.rollback()
    mine = predictions.ballot_for(league, user)
    people = len(state["standings"])
    signed_in = user is not None
    by = (f'<a href="{_e(state["by_url"])}">{_e(state["by"])}</a>' if state["by"]
          else ("an OmniTrackr member" if state["member"] else "a friend"))
    count_line = f'{people} {"person is" if people == 1 else "people are"} playing'
    can_play = state["open"] and not (state["full"] and mine is None)
    notes = ""
    if not state["open"]:
        notes = f'<p class="ci-closed">Every {SEASON} call has locked. The league keeps score until the last answer.</p>'
    elif state["full"] and mine is None:
        notes = '<p class="ci-closed">This league is full. Start one of your own.</p>'
    form = _ballot_form(title="Make your calls to play", submit="Join with my calls",
                        signed_in_name=user.username[:predictions.MAX_PERSON] if signed_in and mine is None else "",
                        hidden=not can_play)
    picture = f'{state["path"]}/calls/{mine.id}.jpg?v={state["version"]}' if mine is not None else ""
    you = (
        '<div class="ci-card ci-you" data-ci-you' + ('' if mine is not None else ' hidden') + '>'
        f'<p><strong>You\'re in as <span data-ci-you-name>{_e(mine.name if mine else "")}</span>.</strong> '
        'You can change a call until its question locks.</p><div class="ci-row">'
        '<button type="button" class="button" data-ci-copy>Copy the league link</button>'
        f'<a class="button button--ghost" href="{_e(picture)}&amp;download=1" download data-ci-picture'
        + ('' if picture else ' hidden') + '>Save my calls as a picture</a>'
        + ('<button type="button" class="button button--ghost" data-ci-edit>Change my calls</button>'
           if state["open"] else '')
        + ('<button type="button" class="button button--ghost" data-ci-keep>Add my calls to my library</button>'
           if signed_in else '')
        + '<button type="button" class="ci-textbtn" data-ci-takeback>Leave the league</button></div></div>')
    guest_cta = '' if signed_in else (
        '<aside class="ci-card ci-cta" data-ci-cta hidden><p><strong>Want to know when you\'re right?</strong> '
        'Answers come in from January to December. Make a free OmniTrackr account and we\'ll tell you each time '
        'one lands, and your calls go on your list so you hear when they come out.</p>'
        f'<a class="button" href="/?next={quote(state["path"], safe="")}#signup" data-ci-signup>Keep my calls, free</a>'
        '</aside>')
    owner_box = (
        '<div class="ci-card ci-owner" data-ci-owner' + ('' if owner else ' hidden') + '>'
        '<p><strong>You started this league.</strong> Tap × next to a name to take someone\'s calls out.</p>'
        '<div class="ci-row"><button type="button" class="button button--ghost" data-ci-delete>Delete the league'
        '</button></div></div>')
    share = (
        '<section class="ci-card ci-share" aria-labelledby="ciShareTitle"><h2 id="ciShareTitle">Get people in</h2>'
        '<p class="muted">Anyone with the link can play. Calls lock question by question, so sooner is better.</p>'
        '<div class="ci-row"><button type="button" class="button" data-ci-copy>Copy link</button>'
        '<button type="button" class="button button--ghost" data-ci-share hidden>Share</button></div>'
        '<p class="ci-status" data-ci-share-status role="status" aria-live="polite"></p></section>')
    board = (
        '<section class="ci-board" id="board" data-ci-board aria-labelledby="ciBoardTitle">'
        '<h2 id="ciBoardTitle">The league</h2>'
        f'<div class="ci-card ci-standings">{_table(state, owner)}</div>'
        '<div class="ci-card ci-gate" data-ci-gate hidden><p><strong>Make yours first?</strong> Everyone\'s calls '
        'stay hidden until you add yours, so nobody copies. You can peek if you can\'t wait.</p>'
        '<button type="button" class="button button--ghost" data-ci-peek>Peek at their calls</button></div>'
        f'<div class="ci-board__body" data-ci-board-body><div class="ci-qs">{_questions_html(state["questions"])}</div>'
        f'{_wildcards(state["standings"])}</div></section>')
    content = (
        f'<article class="ci-page" id="callItLeague" data-token="{_e(league.token)}" '
        f'data-owner="{"true" if owner else "false"}" data-signed-in="{"true" if signed_in else "false"}" '
        f'data-answered="{"true" if mine is not None else "false"}" data-people="{people}" '
        f'data-open="{"true" if state["open"] else "false"}" data-full="{"true" if state["full"] else "false"}">'
        f'<header class="hero ci-hero"><p class="eyebrow">CALL IT · {SEASON}</p><h1>{_e(league.name)}</h1>'
        f'<p class="ci-by">Started by {by} · <span>{_e(count_line)}</span></p>{notes}</header>'
        f'<div class="ci-layout"><div class="ci-main">{form}{you}{guest_cta}{board}</div>'
        f'<aside class="ci-side">{share}{owner_box}'
        '<p class="ci-own"><a href="/predictions">Start a league for another group</a></p></aside></div>'
        + _rules() + '</article>')
    description = (f'{league.name}: {count_line.lower()}. Call the biggest film of {SEASON}, Game of the Year, the '
                   'Emmys and more, and see who was right. No account needed.')
    response = page(f"{league.name} · Call it {SEASON}", description, state["path"], content, indexable=False,
                    head=_head(), member=signed_in, share_image=f"{SITE}{state['path']}/card.png?v={state['version']}")
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- pictures

_PICTURES = None


def _pictures():
    global _PICTURES
    if _PICTURES is None:
        from .profiles import _CardCache
        _PICTURES = _CardCache(size=48)
    return _PICTURES


async def _send_picture(request: Request, key: tuple, version: str, which: str, data: dict, tiles: list,
                        filename: str) -> Response:
    from .our_year import _posters
    etag = f'"{version}-{which}"'
    headers = {"Cache-Control": "public, max-age=300", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.query_params.get("download") == "1":
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _pictures()
    body = cache.get(key)
    if body is None:
        posters = await _posters(request, tiles)
        try:
            body = await run_in_threadpool(predictions_card.RENDERERS[which], data, posters)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put(key, body)
    media = "image/png" if which == "card" else "image/jpeg"
    return Response(content=body, media_type=media, headers=headers)


@router.get("/predictions/{token}/card.png", include_in_schema=False)
async def card_picture(token: str, request: Request, db: Session = Depends(get_db)):
    """1200x630, what chat apps show for the league link."""
    def facts():
        league = predictions.by_token(db, token)
        if league is None:
            return None
        ballots = predictions.ordered_ballots(db, league)
        settled = predictions.results(db, league.season)
        state = {"season": league.season, "name": league.name,
                 "standings": predictions.standings(ballots, settled), "settled": len(settled)}
        return league.id, state, predictions.fingerprint(league, ballots, settled)
    found = await run_in_threadpool(facts)
    if found is None:
        raise HTTPException(404, "This league isn't here anymore")
    league_id, data, version = found
    tiles = predictions_card.card_tiles(data)
    return await _send_picture(request, (league_id, version, "card"), version, "card", data, tiles,
                               f"call-it-{data['season']}.png")


@router.get("/predictions/{token}/calls/{ballot_id}.jpg", include_in_schema=False)
async def calls_picture(token: str, ballot_id: PositiveDatabaseId, request: Request, db: Session = Depends(get_db)):
    """1080x1350: one person's calls, to post."""
    def facts():
        league = predictions.by_token(db, token)
        if league is None:
            return None
        ballot = next((row for row in league.ballots if row.id == ballot_id), None)
        if ballot is None:
            return None
        settled = predictions.results(db, league.season)
        data = {"season": league.season, "name": ballot.name, "league": league.name,
                "picks": predictions.picks_of(ballot), "wildcard": ballot.wildcard,
                "hits": [question for question in predictions.QUESTION_IDS
                         if predictions.is_hit(question, predictions.picks_of(ballot).get(question), settled)],
                "settled": sorted(settled)}
        return league.id, data, predictions.fingerprint(league, [ballot], settled)
    found = await run_in_threadpool(facts)
    if found is None:
        raise HTTPException(404, "Those calls aren't here anymore")
    league_id, data, version = found
    tiles = [data["picks"].get(question) for question in predictions.QUESTION_IDS]
    return await _send_picture(request, (league_id, ballot_id, version, "post"), version, "post", data, tiles,
                               f"my-{data['season']}-calls.jpg")
