"""Hot takes: the writer and the editors' set (/hot-takes), shared sets (/hot-takes/<token>) and their
pictures (see app/hot_takes.py)."""
from __future__ import annotations

import threading
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import funnel, hot_takes, hot_takes_card
from ..auth import AUTH_COOKIE_NAME
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..visitor_identity import client_address, set_visitor_cookie, visitor_identity
from .discover import page

router = APIRouter(tags=["hot-takes"])
CSS_VERSION = "20261211-hot-takes-sweep-1"
JS_VERSION = "20261211-hot-takes-1"
SITE = "https://omnitrackr.xyz"
PICTURE_NAMES = {"card": "card.png", "story": "story.jpg"}
DESCRIPTION = ("Write three to seven hot takes about films, shows, games, books and music, share the link, and see "
               "who agrees. Friends vote Agree or No way, and the more people disagree, the hotter the take. "
               "Free, no account needed.")


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


def _fail(error: hot_takes.HotTakesError):
    raise HTTPException(error.status, error.message)


def _set_or_404(db: Session, token: str, *, lock: bool = False):
    row = hot_takes.by_token(db, token, lock=lock)
    if row is None:
        raise HTTPException(404, "These hot takes aren't here anymore")
    return row


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _owner(request: Request, user, row) -> bool:
    if hot_takes.is_house(row):
        return False
    if user is not None and row.owner_id == user.id:
        return True
    visitor, _, retained = visitor_identity(request)
    return retained and row.owner_id is None and row.visitor == visitor


# ---------------------------------------------------------------- request bodies

class Take(BaseModel):
    text: str = Field(..., max_length=400)


class SetBody(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    theme: Optional[str] = Field(None, max_length=12)
    takes: list[Take] = Field(default_factory=list, max_length=hot_takes.MAX_TAKES + 3)
    source: Optional[str] = Field(None, max_length=40)
    key: Optional[str] = Field(None, max_length=80)


class KeyBody(BaseModel):
    key: Optional[str] = Field(None, max_length=80)


class ClaimLink(BaseModel):
    token: str = Field(..., max_length=40)
    key: str = Field(..., max_length=80)


class ClaimBody(BaseModel):
    links: list[ClaimLink] = Field(default_factory=list, max_length=hot_takes.CLAIM_MAX)


class VoteBody(BaseModel):
    take: str = Field(..., max_length=12)
    vote: str = Field(..., max_length=10)


def _payload(body: SetBody) -> dict:
    data = body.model_dump()
    data["takes"] = [take["text"] for take in data["takes"]]
    return data


# ---------------------------------------------------------------- shared pieces of HTML

def _take_items(takes: list[dict]) -> str:
    """The takes as a list anyone can read, with the vote buttons the script brings to life."""
    rows = []
    for index, take in enumerate(takes):
        rows.append(
            f'<li class="ht-take" data-ht-take="{_e(take["id"])}">'
            f'<span class="ht-take__num" aria-hidden="true">{index + 1}</span>'
            f'<p class="ht-take__text">{_e(take["text"])}</p>'
            '<div class="ht-take__vote" role="group" aria-label="Your answer" data-ht-buttons>'
            '<button type="button" class="ht-vote ht-vote--agree" data-ht-vote="agree" aria-pressed="false">Agree</button>'
            '<button type="button" class="ht-vote ht-vote--disagree" data-ht-vote="disagree" aria-pressed="false">No way</button>'
            '<button type="button" class="ht-vote ht-vote--unseen" data-ht-vote="unseen" aria-pressed="false">'
            'Haven\'t seen it</button></div>'
            '<div class="ht-take__result" data-ht-result hidden></div></li>')
    return "".join(rows)


def _heat_scale() -> str:
    bands = list(reversed(hot_takes.HEAT_BANDS))
    items = "".join(f'<li class="ht-scale__step ht-heat--{index + 1}"><strong>{_e(label)}</strong>'
                    f'<span>{round(floor * 100)}%+ said No way</span></li>' for index, (floor, label) in enumerate(bands))
    return f'<ol class="ht-scale" aria-label="How hot a take runs">{items}</ol>'


def _starter_chips() -> str:
    return "".join(f'<button type="button" class="ht-chip" data-ht-starter="{_e(text)}">{_e(text)}</button>'
                   for text in hot_takes.STARTERS)


def _guide() -> str:
    return (
        '<section class="editorial ht-guide" aria-labelledby="htGood"><h2 id="htGood">What makes a good hot take</h2>'
        '<p>A hot take is an opinion you actually hold that you expect most people to argue with. The best ones are '
        'short, specific and a little bit defensible. "Marvel films are bad" starts a shrug. "The second Guardians of '
        'the Galaxy is the best one" starts a group chat.</p>'
        '<p>Name the title. A take about a real film, show, game, album or book gives people something to picture, '
        'and anyone who hasn\'t seen it can say so instead of guessing. Keep it to one sentence where you can. The '
        'limit is 160 characters, which is about the length of a text message, and that is on purpose.</p>'
        '<p>Mix the heat. A set of seven takes where everybody disagrees reads as trolling. Put in one or two that '
        'you think most people secretly agree with, and see if they do. A take that comes back "Room temperature" '
        'is still a result: it means you said what everyone was thinking.</p></section>'
        '<section class="editorial ht-guide" aria-labelledby="htHeat"><h2 id="htHeat">How hot is hot</h2>'
        '<p>Every answer of No way turns the heat up. Once three people have answered a take with Agree or No way, '
        'it gets a temperature, which is simply the share of people who disagreed. Haven\'t seen it doesn\'t count '
        'either way, so a take about something obscure isn\'t pushed one way by people who never watched it.</p>'
        f'{_heat_scale()}'
        '<p>The whole set gets a temperature too: the average of the takes that have one. The link preview and the '
        'story picture show the hottest take once there are enough answers, so the picture you post on day one '
        'and the picture a friend sees on day three can be different.</p></section>'
        '<section class="editorial ht-guide" aria-labelledby="htIdeas"><h2 id="htIdeas">Sets worth writing</h2><ul>'
        '<li>Your year, argued: one take about each of the best things you finished this year.</li>'
        '<li>Overrated and underrated: three of each, about titles everybody has heard of.</li>'
        '<li>Book versus film: adaptations where you think the usual answer is wrong.</li>'
        '<li>Series that should have ended sooner, and the exact season where you would stop.</li>'
        '<li>Comfort picks you will defend: the rewatch, the replay, the album you can\'t skip.</li>'
        '<li>Predictions for next year that you think nobody else will make.</li></ul></section>'
        '<section class="editorial ht-guide" aria-labelledby="htFaq"><h2 id="htFaq">Questions</h2><dl class="ht-faq">'
        '<dt>Do I need an account?</dt><dd>No. Anyone can write a set and share it. Without an account the link '
        f'lasts {hot_takes.GUEST_DAYS} days and stays tied to the browser that wrote it. A free account keeps it for '
        'good and tells you when people vote.</dd>'
        '<dt>Can people see how I voted?</dt><dd>No. Votes are counted, not shown. The person who wrote the takes '
        'sees how many people agreed and disagreed with each one, never who.</dd>'
        '<dt>Why can\'t I see the results before I vote?</dt><dd>So your answer is yours. Each take shows how '
        'everyone else voted as soon as you answer it. You can change an answer afterwards.</dd>'
        '<dt>Can I change a take after sharing it?</dt><dd>Yes, from the same browser or while signed in. A take '
        'you reword starts again with no votes, because the old votes were about different words. Takes you leave '
        'alone keep theirs.</dd>'
        '<dt>What can\'t go in a take?</dt><dd>Links, email addresses, phone numbers and anything that reads like '
        'an ad. Takes are about titles, not about people, so keep them to the work.</dd></dl></section>')


# ---------------------------------------------------------------- the writer

@router.get("/hot-takes", include_in_schema=False)
def hot_takes_page(request: Request, source: str = Query("", alias="from", max_length=40),
                   edit: str = Query("", max_length=40), db: Session = Depends(get_db)):
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    source = source if hot_takes.valid_token(source) and source != hot_takes.HOUSE_TOKEN else ""
    edit = edit if hot_takes.valid_token(edit) else ""
    house = hot_takes.ensure_house(db)
    reply_to = ""
    if source:
        found = hot_takes.by_token(db, source)
        if found is not None:
            reply_to = (f'<p class="ht-replying" data-ht-replying>Your answer to <a href="{_e(hot_takes.path_for(found))}">'
                        f'{_e(found.name)}</a>. Write your own and send it back.</p>')
        else:
            source = ""
    themes = "".join(
        f'<label class="ht-theme-pick ht-theme-pick--{theme}"><input type="radio" name="htTheme" value="{theme}"'
        f'{" checked" if theme == hot_takes.THEMES[0] else ""} data-ht-theme><span>{label}</span></label>'
        for theme, label in (("ember", "Ember"), ("night", "Night"), ("paper", "Paper")))
    guest_cta = '' if signed_in else (
        '<aside class="ht-cta" data-ht-cta hidden><p><strong>Keep your takes.</strong> This link lasts '
        f'{hot_takes.GUEST_DAYS} days. With a free account it stays up for good and you hear when people vote.</p>'
        '<a class="button" href="/?next=%2Fhot-takes#signup" data-ht-signup>Keep my takes, free</a></aside>')
    mine = ('<section class="ht-mine" data-ht-mine hidden aria-labelledby="htMineTitle"><h2 id="htMineTitle">Your hot '
            'takes</h2><ul class="ht-mine__list" data-ht-mine-list></ul></section>' if signed_in else '')
    rows = "".join(
        f'<li class="ht-write__row"><label class="sr-only" for="htTake{index}">Take {index + 1}</label>'
        f'<span class="ht-write__num" aria-hidden="true">{index + 1}</span>'
        f'<textarea id="htTake{index}" rows="2" maxlength="{hot_takes.MAX_TEXT}" data-ht-input '
        'placeholder="Say something people will argue with"></textarea>'
        '<span class="ht-write__count" data-ht-count aria-hidden="true"></span></li>' for index in range(hot_takes.MIN_TAKES))
    content = (
        '<header class="hero ht-hero"><p class="eyebrow">HOT TAKES</p>'
        '<h1>Say it out loud. See who agrees.</h1>'
        f'<p>Write {hot_takes.MIN_TAKES} to {hot_takes.MAX_TAKES} opinions about films, shows, games, books or music '
        'and send the link to your group chat. Everyone votes Agree or No way on each one, and the more people '
        'disagree, the hotter the take. Free, and no account needed.</p>'
        '<p class="ht-hero__jump"><a class="button" href="#write">Write mine</a></p></header>'
        f'<section class="ht-set ht-set--house" id="htHouse" data-ht-set data-token="{_e(house.token)}" data-owner="false" '
        f'data-count="{house.take_count}" aria-labelledby="htHouseTitle">'
        '<div class="ht-set__head"><h2 id="htHouseTitle">Warm up on ours</h2>'
        '<p>Nine takes from the people who write the site\'s guides. Vote on any of them to see how everyone else '
        'answered.</p></div>'
        f'<ol class="ht-takes">{_take_items(hot_takes.takes_of(house))}</ol>'
        '<div class="ht-summary" data-ht-summary hidden></div>'
        '<p class="ht-status" data-ht-status role="status" aria-live="polite"></p></section>'
        f'<section class="ht-tool" id="write" data-signed-in="{"true" if signed_in else "false"}" '
        f'data-from="{_e(source)}" data-edit="{_e(edit)}" data-min="{hot_takes.MIN_TAKES}" data-max="{hot_takes.MAX_TAKES}" '
        'aria-labelledby="htWriteTitle">'
        '<div class="ht-write"><h2 id="htWriteTitle">Write yours</h2>'
        f'{reply_to}'
        '<label class="ht-label" for="htName">Name your set</label>'
        f'<input id="htName" class="ht-name" type="text" maxlength="{hot_takes.MAX_NAME}" '
        f'placeholder="{_e(hot_takes.default_name())}" autocomplete="off" data-ht-name>'
        f'<ol class="ht-write__list" data-ht-list>{rows}</ol>'
        '<div class="ht-row"><button type="button" class="button button--ghost" data-ht-add>Add another take</button></div>'
        '<div class="ht-starters"><p class="ht-label">Stuck? Start from one of these</p>'
        f'<div class="ht-chips" role="group" aria-label="Starters">{_starter_chips()}</div></div>'
        f'<fieldset class="ht-themes"><legend>Colours for the picture</legend>{themes}</fieldset>'
        '<div class="ht-row"><button type="button" class="button" data-ht-make disabled>Get my link</button></div>'
        f'<p class="ht-hint muted" data-ht-hint>Write at least {hot_takes.MIN_TAKES} takes.</p>'
        '<noscript><p>Writing a set needs JavaScript. The guide below works without it.</p></noscript>'
        '</div>'
        '<div class="ht-ready" data-ht-ready hidden><h2>Send it to the group chat</h2>'
        '<img class="ht-preview" data-ht-preview alt="The link preview for your hot takes" width="1200" height="630">'
        '<div class="ht-link"><label for="htLink">Your link</label><div class="ht-row">'
        '<input id="htLink" type="text" readonly data-ht-link-url>'
        '<button type="button" class="button" data-ht-copy>Copy link</button>'
        '<button type="button" class="button button--ghost" data-ht-share hidden>Share link</button></div></div>'
        '<div class="ht-row"><a class="button button--ghost" data-ht-save="story" href="#" download>Save story picture</a>'
        '<a class="button button--ghost" data-ht-open href="#">See your page</a></div>'
        '<p class="ht-note muted" data-ht-note></p>'
        f'{guest_cta}'
        '<p class="ht-restart"><button type="button" class="ht-textbtn" data-ht-clear>Write a new set</button></p></div>'
        '<p class="ht-status" data-ht-make-status role="status" aria-live="polite"></p>'
        f'{mine}</section>'
        + _guide()
    )
    head = (f'<link rel="stylesheet" href="/static/hot-takes.css?v={CSS_VERSION}">'
            f'<script src="/static/hot-takes.js?v={JS_VERSION}" defer></script>')
    response = page("Hot takes: write yours and see who agrees", DESCRIPTION, "/hot-takes", content,
                    indexable=not request.query_params, head=head, member=signed_in,
                    share_image=f"{SITE}{hot_takes.path_for(house)}/card.png?v={hot_takes.fingerprint(house)}",
                    structured_data={
                        "@context": "https://schema.org", "@type": "WebApplication",
                        "name": "OmniTrackr hot takes", "description": DESCRIPTION,
                        "url": f"{SITE}/hot-takes", "applicationCategory": "EntertainmentApplication",
                        "operatingSystem": "Any", "inLanguage": "en-US", "isAccessibleForFree": True,
                        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
                        "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": f"{SITE}/"},
                    })
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- making and changing a set

@router.post("/api/hot-takes")
def create_set(body: SetBody, request: Request, response: Response,
               user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Turn the takes into a link. Works without an account (the link then lasts GUEST_DAYS)."""
    _private(response)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    try:
        row, key = hot_takes.create(db, user, visitor, _payload(body))
    except hot_takes.HotTakesError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    funnel.record("hot_takes_made", request)
    if row.source_id:
        funnel.record("hot_takes_remixed", request)
    return hot_takes.owner_reply(row, key)


@router.get("/api/hot-takes/mine")
def my_sets(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return {"sets": hot_takes.mine(db, user)}


@router.post("/api/hot-takes/claim")
def claim_sets(body: ClaimBody, request: Request, response: Response,
               user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Sets this browser wrote before signing up move into the account and stop expiring."""
    _private(response)
    claimed = hot_takes.claim(db, user, [link.model_dump() for link in body.links])
    if claimed:
        funnel.record("hot_takes_claimed", request)
    return {"claimed": claimed}


@router.get("/api/hot-takes/{token}")
def get_set(token: str, request: Request, response: Response, user=Depends(get_optional_current_user),
            db: Session = Depends(get_db)):
    _private(response)
    row = _set_or_404(db, token)
    visitor, _, retained = visitor_identity(request)
    owner = _owner(request, user, row)
    if retained and not owner:
        hot_takes.adopt_guest_votes(db, row, user, visitor)
    state = hot_takes.public_state(db, row, hot_takes.voter_for(user, visitor), owner=owner)
    # "yours" lets the writer open a signed-in member's own set for changes (?edit=) and no one else's.
    return {**state, "owner": owner, "yours": user is not None and row.owner_id == user.id,
            "editable": owner and not hot_takes.is_house(row)}


@router.put("/api/hot-takes/{token}")
def update_set(token: str, body: SetBody, request: Request, response: Response,
               user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    row = _set_or_404(db, token, lock=True)
    try:
        row = hot_takes.update(db, row, user, _payload(body))
    except hot_takes.HotTakesError as error:
        _fail(error)
    return hot_takes.owner_reply(row)


@router.delete("/api/hot-takes/{token}", status_code=204)
def delete_set(token: str, request: Request, body: Optional[KeyBody] = None,
               user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    row = _set_or_404(db, token, lock=True)
    try:
        hot_takes.delete(db, row, user, body.key if body else None)
    except hot_takes.HotTakesError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


@router.post("/api/hot-takes/{token}/vote")
def vote_take(token: str, body: VoteBody, request: Request, response: Response,
              user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Agree, No way or Haven't seen it on one take. The take's split comes back with the answer."""
    _private(response)
    row = _set_or_404(db, token)
    if _owner(request, user, row):
        raise HTTPException(409, "These are your own takes. Share the link and let other people vote.")
    visitor, new_cookie, retained = visitor_identity(request)
    if retained:
        hot_takes.adopt_guest_votes(db, row, user, visitor)
    voter = hot_takes.voter_for(user, visitor)
    first = not hot_takes.my_votes(db, row, voter)
    if first and user is None and not hot_takes.new_guest_allowed(row.id, client_address(request)):
        raise HTTPException(429, "A lot of people on this connection have voted on these takes today. "
                                 "Sign in to vote, or try again tomorrow.")
    try:
        result = hot_takes.vote(db, row, user, voter, body.take, body.vote)
    except hot_takes.HotTakesError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    if result["first"]:
        funnel.record("hot_takes_house_voted" if hot_takes.is_house(row) else (
            "hot_takes_voted" if user is not None else "hot_takes_voted_guest"), request)
    mine = hot_takes.my_votes(db, row, voter)
    takes = hot_takes.takes_of(row)
    done = sum(1 for take in takes if take["id"] in mine)
    # "answered" already means this take's Agree + No way count; how far this voter got is "done".
    reply = {**result, "done": done, "count": len(takes), "voters": hot_takes.voter_count(db, row)}
    if done >= len(takes):
        reply["summary"] = hot_takes.summary(takes, hot_takes.tallies(db, row))
    return reply


# ---------------------------------------------------------------- the shared page

def _not_found():
    from ..csp import strict_html_response
    from ..site_chrome import message_page
    response = strict_html_response(message_page(
        "Hot takes not found", "These hot takes aren't here anymore",
        f"Whoever wrote them may have deleted them, or they were written without an account and their "
        f"{hot_takes.GUEST_DAYS} days ran out. You can write your own in a minute.",
        actions=(("Write my hot takes", "/hot-takes"), ("See what OmniTrackr does", "/about"))), status_code=404)
    _private(response)
    return response


@router.get("/hot-takes/{token}", include_in_schema=False)
def shared_set(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from fastapi.responses import RedirectResponse
    if token == hot_takes.HOUSE_TOKEN:
        return RedirectResponse("/hot-takes#htHouse", status_code=302)
    row = hot_takes.by_token(db, token)
    if row is None:
        return _not_found()
    owner = _owner(request, user, row)
    # Chat apps fetch the page to unfurl it and browsers prefetch it; neither is someone opening the link.
    if not owner and _person(request):
        hot_takes.count_view(db, row)
        if user is None:
            funnel.record("hot_takes_link_opened", request)
    named = hot_takes.credit(db, row)
    by_html = (f'<a href="{_e(named[1])}">{_e(named[0])}</a>' if named else
               ("an OmniTrackr member" if row.owner_id is not None else "someone on OmniTrackr"))
    takes = hot_takes.takes_of(row)
    voters = hot_takes.voter_count(db, row)
    counts = [f"{len(takes)} takes"]
    if voters:
        counts.append(f"{voters:,} {'person has' if voters == 1 else 'people have'} voted")
    signed_in = user is not None
    version = hot_takes.fingerprint(row)
    path = hot_takes.path_for(row)
    guest_cta = '' if signed_in else (
        '<aside class="ht-cta ht-cta--shared"><p><strong>Got opinions? Keep them somewhere.</strong> OmniTrackr is a '
        'free library for films, shows, anime, games, books, albums, manga, podcasts and audiobooks. Rate what you '
        'finish, and your takes have the receipts.</p>'
        f'<a class="button" href="/?next=%2Fhot-takes#signup" data-ht-signup>Create a free account</a> '
        f'<a class="button button--ghost" href="/hot-takes?from={_e(row.token)}#write" data-ht-remix>'
        'Write my takes without one</a></aside>')
    owner_box = (
        '<div class="ht-owner" data-ht-owner' + ('' if owner else ' hidden') + '><p><strong>These are your takes.'
        '</strong> You see every split as it comes in. Nobody sees who voted which way, you included.</p><div class="ht-row">'
        f'<a class="button button--ghost" href="/hot-takes?edit={_e(row.token)}#write">Change them</a>'
        f'<a class="button button--ghost" href="{_e(path)}/story.jpg?download=1&amp;v={_e(version)}-{voters}" '
        'download data-ht-owner-save>Save story picture</a>'
        '<button type="button" class="button button--ghost" data-ht-delete>Delete these takes</button></div></div>')
    first = takes[0]["text"] if takes else ""
    description = (f'{row.name}: {len(takes)} hot takes, starting with "{first}" Agree or disagree? '
                   'Vote on each one and see how everyone else answered.')
    content = (
        f'<article class="ht-shared" data-token="{_e(row.token)}">'
        f'<header class="hero ht-hero ht-shared__head"><p class="eyebrow">HOT TAKES</p>'
        f'<h1>{_e(row.name)}</h1><p class="ht-shared__by">By {by_html} · {_e(" · ".join(counts))}</p>'
        '<p class="ht-shared__ask">Agree or disagree? Answer each one to see how everyone else voted.</p></header>'
        f'<section class="ht-set ht-theme--{_e(row.theme)}" data-ht-set data-token="{_e(row.token)}" '
        f'data-owner="{"true" if owner else "false"}" data-count="{len(takes)}" aria-label="The takes">'
        f'<ol class="ht-takes">{_take_items(takes)}</ol>'
        '<div class="ht-summary" data-ht-summary hidden></div>'
        '<p class="ht-status" data-ht-status role="status" aria-live="polite"></p>'
        '<div class="ht-after" data-ht-after hidden><h2>Your turn</h2>'
        '<p>Think you can run hotter? Write your own set and send it back.</p><div class="ht-row">'
        f'<a class="button" href="/hot-takes?from={_e(row.token)}#write" data-ht-remix>Write my hot takes</a>'
        '<button type="button" class="button button--ghost" data-ht-copy-page>Copy link</button>'
        '<button type="button" class="button button--ghost" data-ht-share-page hidden>Share</button></div></div>'
        f'{owner_box}</section>{guest_cta}'
        '<p class="ht-more muted">More to argue about: <a href="/hot-takes#htHouse">the editors\' hot takes</a>, '
        '<a href="/bracket">brackets</a> and <a href="/top-nine">your top nine of the year</a>.</p></article>'
    )
    head = (f'<link rel="stylesheet" href="/static/hot-takes.css?v={CSS_VERSION}">'
            f'<script src="/static/hot-takes.js?v={JS_VERSION}" defer></script>')
    card = f"{SITE}{path}/card.png?v={version}-{voters}"
    response = page(f"{row.name} · hot takes", description, path, content, indexable=False, head=head,
                    member=signed_in, share_image=card)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- pictures

_PICTURES = None
_pictures_lock = threading.Lock()


def _pictures():
    global _PICTURES
    with _pictures_lock:
        if _PICTURES is None:
            from .profiles import _CardCache
            _PICTURES = _CardCache(size=48)
    return _PICTURES


async def _picture(token: str, which: str, request: Request, db: Session) -> Response:
    def facts():
        row = hot_takes.by_token(db, token)
        if row is None:
            return None
        data = hot_takes.picture_facts(db, row)
        return row.id, data, f"{hot_takes.fingerprint(row)}-{data['voters']}"
    found = await run_in_threadpool(facts)
    if found is None:
        raise HTTPException(404, "These hot takes aren't here anymore")
    set_id, data, version = found
    etag = f'"{version}-{which}"'
    # Short, like the other share pictures: temperatures move as votes come in.
    headers = {"Cache-Control": "public, max-age=600", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.query_params.get("download") == "1":
        headers["Content-Disposition"] = f'attachment; filename="hot-takes-{which}.{PICTURE_NAMES[which].rsplit(".", 1)[1]}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _pictures()
    body = cache.get((set_id, version, which))
    if body is None:
        try:
            body = await run_in_threadpool(hot_takes_card.RENDERERS[which], data)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put((set_id, version, which), body)
    media = "image/png" if which == "card" else "image/jpeg"
    return Response(content=body, media_type=media, headers=headers)


@router.get("/hot-takes/{token}/card.png", include_in_schema=False)
async def card_picture(token: str, request: Request, db: Session = Depends(get_db)):
    """1200x630, what chat apps show for the link."""
    return await _picture(token, "card", request, db)


@router.get("/hot-takes/{token}/story.jpg", include_in_schema=False)
async def story_picture(token: str, request: Request, db: Session = Depends(get_db)):
    """1080x1920, for a story."""
    return await _picture(token, "story", request, db)
