"""Our year: the board maker (/our-year), shared boards (/our-year/<token>), answers and pictures (see app/our_year.py)."""
from __future__ import annotations

import asyncio
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import funnel, image_sizes, our_year, our_year_card, tier_list, title_pages, top_nine
from ..auth import AUTH_COOKIE_NAME
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from ..visitor_identity import set_visitor_cookie, visitor_identity
from .discover import page

router = APIRouter(tags=["our-year"])
SHORT = top_nine.KIND_SHORT
SEARCH_WORDS = {"movie": "a film", "tv": "a show", "game": "a game", "album": "an album", "book": "a book",
                "anime": "an anime"}
CSS_VERSION = "20261205-our-year-1"
JS_VERSION = "20261205-our-year-2"
SITE = "https://omnitrackr.xyz"
POSTER_SECONDS = 8.0
DESCRIPTION = ("Start a board for your group chat: everyone answers the same questions about their year with one film, "
               "show, game, album or book each, and the board shows where you all agreed. Free, no account needed.")


def _e(value) -> str:
    # Braces too, so a name someone typed can never look like a page template placeholder.
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


def _fail(error: our_year.OurYearError):
    raise HTTPException(error.status, error.message)


def _board_or_404(db: Session, token: str, *, lock: bool = False):
    board = our_year.by_token(db, token, lock=lock)
    if board is None:
        raise HTTPException(404, "This board isn't here anymore")
    return board


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


# ---------------------------------------------------------------- request bodies

class Pick(BaseModel):
    title: str = Field(..., max_length=300)
    kind: str = Field(..., max_length=10)
    year: Optional[int] = None
    slug: Optional[str] = Field(None, max_length=140)
    creator: Optional[str] = Field(None, max_length=200)
    image: Optional[str] = Field(None, max_length=1000)


class BoardBody(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    prompts: Optional[list[str]] = Field(None, max_length=len(our_year.PROMPTS))
    closed: Optional[bool] = None
    key: Optional[str] = Field(None, max_length=80)


class BoardKey(BaseModel):
    key: Optional[str] = Field(None, max_length=80)


class AnswerBody(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    picks: dict[str, Optional[Pick]] = Field(default_factory=dict, max_length=len(our_year.PROMPTS))
    key: Optional[str] = Field(None, max_length=80)
    answer_id: Optional[PositiveDatabaseId] = None


class AnswerKeys(BaseModel):
    key: Optional[str] = Field(None, max_length=80)
    board_key: Optional[str] = Field(None, max_length=80)


class MeBody(BaseModel):
    key: Optional[str] = Field(None, max_length=80)
    answer_id: Optional[PositiveDatabaseId] = None


class ClaimLink(BaseModel):
    token: str = Field(..., max_length=40)
    key: str = Field(..., max_length=80)
    id: Optional[PositiveDatabaseId] = None


class ClaimBody(BaseModel):
    boards: list[ClaimLink] = Field(default_factory=list, max_length=our_year.CLAIM_MAX)
    answers: list[ClaimLink] = Field(default_factory=list, max_length=our_year.CLAIM_MAX)


# ---------------------------------------------------------------- the maker

def _prompt_choices() -> str:
    rows = []
    for prompt, label, kind, hint in our_year.PROMPTS:
        checked = " checked" if prompt in our_year.DEFAULT_PROMPTS else ""
        tag = SHORT[kind] if kind else "Anything"
        rows.append(f'<li><label class="oy-q"><input type="checkbox" name="oyPrompt" value="{prompt}"{checked} '
                    f'data-oy-prompt><span class="oy-q__text"><strong>{_e(label)}</strong>'
                    f'<span>{_e(hint)}</span></span><span class="oy-tag">{_e(tag)}</span></label></li>')
    return "".join(rows)


def _how() -> str:
    return (
        '<section class="editorial oy-how" aria-labelledby="oyHow"><h2 id="oyHow">How it works</h2><ol class="oy-steps">'
        '<li><strong>Pick the questions.</strong> Six are ticked to start. Three is enough for a quick one; eight '
        'covers a whole year.</li>'
        '<li><strong>Send the link to the group chat.</strong> Everyone types a name and answers each question with '
        'one title. Nobody needs an account, and anyone can skip a question.</li>'
        '<li><strong>See where you agreed.</strong> The board lines the answers up, puts matching ones together and '
        'names the title that came up most. Save the picture and post it back to the chat.</li></ol>'
        '<p>Answers are hidden until you add yours, so the first person to answer doesn\'t set the tone for everyone '
        'else. You can still peek.</p></section>')


@router.get("/our-year", include_in_schema=False)
def maker_page(request: Request, db: Session = Depends(get_db)):
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    year = our_year.season_year()
    content = (
        f'<header class="hero oy-hero"><p class="eyebrow">OUR YEAR · {_e(year)}</p>'
        f'<h1>Your group chat\'s {_e(year)}, on one board</h1>'
        '<p>Everyone answers the same questions with one title each: the best film they saw, the show they wouldn\'t '
        'shut up about, the letdown. Then you all find out who agreed. Free, and nobody needs an account.</p></header>'
        f'<section class="oy-maker" id="ourYear" data-year="{_e(year)}" data-signed-in="{"true" if signed_in else "false"}" '
        'aria-label="Start a board">'
        '<form class="oy-card oy-form" data-oy-create>'
        f'<label for="oyName">Board name</label><input id="oyName" type="text" maxlength="{our_year.MAX_NAME}" '
        f'autocomplete="off" placeholder="The Tuesday crew" data-oy-name>'
        f'<fieldset class="oy-qs"><legend>Questions <span class="muted">(pick {our_year.MIN_PROMPTS} to '
        f'{our_year.MAX_PROMPTS})</span></legend><ul class="oy-qlist">{_prompt_choices()}</ul></fieldset>'
        '<div class="oy-row"><button type="submit" class="button" data-oy-start>Start the board</button>'
        '<span class="oy-count muted" data-oy-count aria-live="polite"></span></div>'
        '<p class="oy-status" data-oy-status role="status" aria-live="polite"></p>'
        '<noscript><p class="oy-status">Starting a board needs JavaScript.</p></noscript></form>'
        '<section class="oy-card oy-mine" data-oy-mine hidden aria-labelledby="oyMineTitle">'
        '<h2 id="oyMineTitle">Your boards</h2><ul class="oy-mine__list" data-oy-mine-list></ul></section>'
        '</section>' + _how()
    )
    head = (f'<link rel="stylesheet" href="/static/our-year.css?v={CSS_VERSION}">'
            f'<script src="/static/our-year.js?v={JS_VERSION}" defer></script>')
    # Not indexed: it is a tool page with little to read, and the site is under AdSense review.
    response = page(f"Our {year}: a year-end board for your group chat", DESCRIPTION, "/our-year", content,
                    indexable=False, head=head, member=signed_in)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- APIs

@router.post("/api/our-year")
def create_board(body: BoardBody, request: Request, response: Response,
                 user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Start a board. Works without an account (it then lasts GUEST_DAYS and the browser holds its key)."""
    _private(response)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    try:
        board, key = our_year.create(db, user, visitor, body.model_dump())
    except our_year.OurYearError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    funnel.record("our_year_made", request)
    return our_year.owner_reply(board, key)


@router.get("/api/our-year/mine")
def my_boards(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return {"boards": our_year.mine(db, user)}


@router.post("/api/our-year/claim")
def claim(body: ClaimBody, request: Request, response: Response, user=Depends(get_current_user),
          db: Session = Depends(get_db)):
    """Boards and answers this browser made before signing up move into the account."""
    _private(response)
    moved = our_year.claim(db, user, [link.model_dump() for link in body.boards],
                           [link.model_dump() for link in body.answers])
    if moved["boards"] or moved["answers"]:
        funnel.record("our_year_claimed", request)
    return moved


@router.get("/api/our-year/{token}")
def get_board(token: str, request: Request, response: Response, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    board = _board_or_404(db, token)
    state = our_year.public_state(db, board)
    state["yours"] = user is not None and board.owner_id == user.id
    state["mine"] = our_year.own_answer_state(our_year.answer_for(board, user))
    return state


@router.post("/api/our-year/{token}/me")
def my_answer(token: str, body: MeBody, request: Request, response: Response, user=Depends(get_optional_current_user),
              db: Session = Depends(get_db)):
    """The viewer's own answer, so they can change it: by account, or by the key their browser holds."""
    _private(response)
    board = _board_or_404(db, token)
    return {"mine": our_year.own_answer_state(our_year.answer_for(board, user, body.key, body.answer_id))}


@router.patch("/api/our-year/{token}")
def change_board(token: str, body: BoardBody, request: Request, response: Response, user=Depends(get_optional_current_user),
                 db: Session = Depends(get_db)):
    _private(response)
    board = _board_or_404(db, token, lock=True)
    try:
        board = our_year.update(db, board, user, body.model_dump())
    except our_year.OurYearError as error:
        _fail(error)
    return our_year.owner_reply(board)


@router.delete("/api/our-year/{token}", status_code=204)
def delete_board(token: str, request: Request, body: Optional[BoardKey] = None, user=Depends(get_optional_current_user),
                 db: Session = Depends(get_db)):
    board = _board_or_404(db, token, lock=True)
    try:
        our_year.delete(db, board, user, body.key if body else None)
    except our_year.OurYearError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


@router.post("/api/our-year/{token}/answers")
def answer(token: str, body: AnswerBody, request: Request, response: Response,
           user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    """Add your answers, or change them (same account, or the key from the browser that added them)."""
    _private(response)
    board = _board_or_404(db, token, lock=True)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    payload = body.model_dump()
    payload["picks"] = {prompt: pick for prompt, pick in payload["picks"].items() if pick}
    existing = our_year.answer_for(board, user, body.key, body.answer_id)
    try:
        row, key = our_year.add_answer(db, board, user, visitor, payload)
    except our_year.OurYearError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    if existing is None:
        funnel.record("our_year_answered" if user is not None else "our_year_answered_guest", request)
    reply = {"id": row.id, "name": row.name, "count": row.pick_count, "member": row.user_id is not None,
             "token": board.token}
    if key:
        reply["key"] = key
    return reply


@router.delete("/api/our-year/{token}/answers/{answer_id}", status_code=204)
def remove_answer(token: str, answer_id: PositiveDatabaseId, request: Request, body: Optional[AnswerKeys] = None,
                  user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    board = _board_or_404(db, token, lock=True)
    try:
        our_year.remove_answer(db, board, answer_id, user, body.key if body else None,
                               body.board_key if body else None)
    except our_year.OurYearError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


@router.post("/api/our-year/{token}/keep")
def keep(token: str, request: Request, response: Response, user=Depends(get_current_user),
         db: Session = Depends(get_db)):
    """A member puts the titles from their own answer into their library, finished."""
    _private(response)
    board = _board_or_404(db, token)
    mine = our_year.answer_for(board, user)
    if mine is None:
        raise HTTPException(404, "You haven't answered this board with this account yet.")
    result = our_year.keep(db, user, mine)
    if result["added"]:
        funnel.record("our_year_kept", request)
    return result


# ---------------------------------------------------------------- the shared page

def _call_it_season() -> bool:
    from .. import predictions
    return predictions.promo_season()


def _not_found():
    from ..csp import strict_html_response
    from ..site_chrome import message_page
    response = strict_html_response(message_page(
        "Board not found", "This board isn't here anymore",
        f"Whoever started it may have deleted it, or it was started without an account and its {our_year.GUEST_DAYS} "
        "days ran out. Starting a new one takes a minute.",
        actions=(("Start a board", "/our-year"), ("See what OmniTrackr does", "/about"))), status_code=404)
    _private(response)
    return response


def _thumb(tile: dict, size: int = 200) -> str:
    if tile.get("image"):
        return (f'<img class="oy-poster" src="{_e(image_sizes.sized(tile["image"], size))}" alt="" loading="lazy" '
                'decoding="async" referrerpolicy="no-referrer" width="60" height="80">')
    label = SHORT.get(tile["kind"], "?")
    return f'<span class="oy-poster oy-poster--text oy-kind--{_e(tile["kind"])}" aria-hidden="true">{_e(label[:1])}</span>'


def _tile_meta(tile: dict) -> str:
    label = SHORT.get(tile["kind"], "")
    return " · ".join(str(part) for part in (label, tile.get("creator"), tile.get("year")) if part)


def _highlights(summary: dict) -> str:
    people = len(summary["people"])
    items = []
    top = summary["top"]
    if top:
        items.append(f'<li class="oy-hl"><span class="oy-hl__label">Came up most</span>{_thumb(top["tile"])}'
                     f'<strong>{_e(top["tile"]["title"])}</strong><span>{len(top["names"])} of you: '
                     f'{_e(", ".join(top["names"][:6]))}</span></li>')
    pair = summary["pair"]
    if pair:
        what = "the same title" if pair["count"] == 1 else f'{pair["count"]} of the same titles'
        items.append(f'<li class="oy-hl"><span class="oy-hl__label">Most in sync</span><strong>{_e(pair["names"][0])} '
                     f'and {_e(pair["names"][1])}</strong><span>picked {what}: {_e(", ".join(pair["titles"][:3]))}'
                     '</span></li>')
    if people >= 2:
        items.append(f'<li class="oy-hl"><span class="oy-hl__label">Range</span><strong>{summary["titles"]} different '
                     f'titles</strong><span>from {people} people</span></li>')
    return f'<ul class="oy-hls">{"".join(items)}</ul>' if items else ""


def _sections(summary: dict, owner: bool) -> str:
    out = []
    for section in summary["prompts"]:
        rows = []
        for group in section["groups"]:
            tile = group["tile"]
            names = "".join(
                f'<li class="oy-name">{_e(name)}'
                + (f'<button type="button" class="oy-x" data-oy-remove="{answer_id}" '
                   f'aria-label="Take {_e(name)}\'s answers off the board">×</button>' if owner else '')
                + '</li>' for name, answer_id in zip(group["names"], group["ids"]))
            many = len(group["names"]) > 1
            link = f'/titles/{tile["kind"]}/{tile["slug"]}' if tile.get("slug") else None
            title = (f'<a href="{_e(link)}">{_e(tile["title"])}</a>' if link and tile.get("linked") else _e(tile["title"]))
            rows.append(f'<li class="oy-answer{" oy-answer--match" if many else ""}">{_thumb(tile)}'
                        f'<div class="oy-answer__text"><strong>{title}</strong><span class="muted">{_e(_tile_meta(tile))}'
                        f'</span><ul class="oy-names">{names}</ul></div>'
                        + (f'<span class="oy-badge">{len(group["names"])} picked it</span>' if many else '') + '</li>')
        body = (f'<ol class="oy-answers">{"".join(rows)}</ol>' if rows
                else '<p class="muted oy-empty">Nobody has answered this one yet.</p>')
        out.append(f'<section class="oy-card oy-prompt" aria-labelledby="oyP-{section["id"]}">'
                   f'<h3 id="oyP-{section["id"]}">{_e(section["label"])}</h3>{body}</section>')
    return "".join(out)


def _answer_fields(prompts: list) -> str:
    rows = []
    for prompt in prompts:
        kind = prompt["kind"] or ""
        what = SEARCH_WORDS.get(kind, "a film, show, game, album, book or anything else")
        rows.append(
            f'<li class="oy-field" data-oy-field="{prompt["id"]}" data-kind="{kind}">'
            f'<label for="oyF-{prompt["id"]}"><strong>{_e(prompt["label"])}</strong>'
            f'<span class="muted">{_e(prompt["hint"])}</span></label>'
            '<div class="oy-chosen" data-oy-chosen hidden></div>'
            f'<div class="oy-search" data-oy-search><input id="oyF-{prompt["id"]}" type="search" maxlength="80" '
            f'autocomplete="off" spellcheck="false" placeholder="Search for {_e(what)}" data-oy-input>'
            '<div class="oy-results" data-oy-results hidden></div></div></li>')
    return "".join(rows)


def _linked(db: Session, summary: dict) -> None:
    """Mark the answers that have a title page, so only those become links."""
    from .. import title_search
    pages = {(entry["kind"], entry["slug"]) for entry in title_search.index(db)}
    for section in summary["prompts"]:
        for group in section["groups"]:
            tile = group["tile"]
            slug = tile.get("slug") or title_pages.title_slug(tile["title"], tile.get("year"))
            tile["slug"] = slug
            tile["linked"] = (tile["kind"], slug) in pages


@router.get("/our-year/{token}", include_in_schema=False)
def shared_board(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    board = our_year.by_token(db, token)
    if board is None:
        return _not_found()
    visitor, _, retained = visitor_identity(request)
    made_here = retained and board.owner_id is None and board.visitor == visitor
    owner = (user is not None and board.owner_id == user.id) or made_here
    if not owner and _person(request):
        our_year.count_view(db, board)
        if user is None:
            funnel.record("our_year_link_opened", request)
    answers = our_year.ordered_answers(db, board)
    state = our_year.public_state(db, board, answers)
    summary = state["summary"]
    try:
        _linked(db, summary)
    except Exception:
        db.rollback()
    mine = our_year.answer_for(board, user)
    people = len(summary["people"])
    by = (f'<a href="{_e(state["by_url"])}">{_e(state["by"])}</a>' if state["by"]
          else ("an OmniTrackr member" if state["member"] else "someone in your group"))
    count_line = (f'{people} {"person has" if people == 1 else "people have"} answered' if people
                  else "Nobody has answered yet")
    signed_in = user is not None
    closed_note = ('<p class="oy-closed">Answering is closed. The board stays up so everyone can see it.</p>'
                   if board.closed else '')
    full_note = ('<p class="oy-closed">This board is full. Start one for your own group.</p>'
                 if state["full"] and mine is None else '')
    prefill = (f' value="{_e(user.username[:our_year.MAX_PERSON])}"' if signed_in and mine is None else "")
    can_answer = not board.closed and not (state["full"] and mine is None)
    form = (
        f'<form class="oy-card oy-answer-form" data-oy-answer{"" if can_answer else " hidden"}>'
        '<h2 data-oy-form-title>Add your answers</h2>'
        f'<label for="oyPerson">Your name</label><input id="oyPerson" type="text" maxlength="{our_year.MAX_PERSON}" '
        f'autocomplete="nickname" placeholder="What the group calls you" data-oy-person{prefill}>'
        f'<ol class="oy-fields">{_answer_fields(state["prompts"])}</ol>'
        f'<p class="muted oy-skip">Skip any you can\'t answer. At least {our_year.MIN_PICKS} please.</p>'
        '<div class="oy-row"><button type="submit" class="button" data-oy-submit>Add my answers</button>'
        '<button type="button" class="button button--ghost" data-oy-cancel hidden>Cancel</button></div>'
        '<p class="oy-status" data-oy-form-status role="status" aria-live="polite"></p></form>')
    mine_box = (
        '<div class="oy-card oy-you" data-oy-you' + ('' if mine is not None else ' hidden') + '>'
        f'<p><strong>You answered as <span data-oy-you-name>{_e(mine.name if mine else "")}</span>.</strong> '
        'Changed your mind? You can change your answers any time the board is open.</p><div class="oy-row">'
        + '<button type="button" class="button" data-oy-copy>Copy link for the group</button>'
        + ('<button type="button" class="button button--ghost" data-oy-edit>Change my answers</button>' if not board.closed else '')
        + ('<button type="button" class="button button--ghost" data-oy-keep>Add my picks to my library</button>'
           if signed_in else '')
        + '<button type="button" class="oy-textbtn" data-oy-takeback>Take my answers off</button></div></div>')
    guest_cta = '' if signed_in else (
        '<aside class="oy-card oy-cta" data-oy-cta hidden><p><strong>Keep your picks.</strong> OmniTrackr is a free '
        'library for films, shows, anime, games, books, albums and more. Make an account and the titles you just named '
        'go in as finished, so next year\'s board writes itself.</p>'
        f'<a class="button" href="/?next={quote(state["path"], safe="")}#signup" data-oy-signup>Keep my picks, free</a>'
        '</aside>')
    owner_box = (
        '<div class="oy-card oy-owner" data-oy-owner' + ('' if owner else ' hidden') + '>'
        '<p><strong>You started this board.</strong> Tap × next to a name to take an answer off.</p><div class="oy-row">'
        f'<button type="button" class="button button--ghost" data-oy-close="{"false" if board.closed else "true"}">'
        f'{"Open answering again" if board.closed else "Close answering"}</button>'
        '<button type="button" class="button button--ghost" data-oy-delete>Delete the board</button></div></div>')
    picture = f'{state["path"]}/post.jpg?v={state["version"]}'
    share = (
        '<section class="oy-card oy-share" aria-labelledby="oyShareTitle"><h2 id="oyShareTitle">Send it to the group</h2>'
        '<p class="muted">Anyone with the link can answer. The more people answer, the better the board.</p>'
        '<div class="oy-row"><button type="button" class="button" data-oy-copy>Copy link</button>'
        '<button type="button" class="button button--ghost" data-oy-share hidden>Share</button>'
        f'<a class="button button--ghost" href="{_e(picture)}&amp;download=1" download data-oy-save>Save picture</a></div>'
        '<p class="oy-status" data-oy-share-status role="status" aria-live="polite"></p></section>')
    results = (
        f'<section class="oy-board" id="board" data-oy-board aria-labelledby="oyBoardTitle">'
        f'<h2 id="oyBoardTitle">The board</h2>'
        '<div class="oy-card oy-gate" data-oy-gate hidden><p><strong>Answer first?</strong> The answers stay hidden '
        'until you add yours, so nobody copies. You can peek if you can\'t wait.</p>'
        '<button type="button" class="button button--ghost" data-oy-peek>Peek at the board</button></div>'
        f'<div class="oy-board__body" data-oy-board-body>{_highlights(summary)}'
        f'<div class="oy-prompts">{_sections(summary, owner)}</div></div></section>')
    content = (
        f'<article class="oy-page" id="ourYearBoard" data-token="{_e(board.token)}" data-owner="{"true" if owner else "false"}" '
        f'data-signed-in="{"true" if signed_in else "false"}" data-answered="{"true" if mine is not None else "false"}" '
        f'data-people="{people}" data-closed="{"true" if board.closed else "false"}" '
        f'data-full="{"true" if state["full"] else "false"}">'
        f'<header class="hero oy-hero"><p class="eyebrow">OUR YEAR · {_e(board.year)}</p><h1>{_e(board.name)}</h1>'
        f'<p class="oy-by">Started by {by} · <span data-oy-count-line>{_e(count_line)}</span></p>'
        f'{closed_note}{full_note}</header>'
        f'<div class="oy-layout"><div class="oy-main">{form}{mine_box}{guest_cta}{results}</div>'
        f'<aside class="oy-side">{share}{owner_box}'
        '<p class="oy-own"><a href="/our-year">Start a board for another group</a></p>'
        + ('<p class="oy-own">Done with this year? <a href="/predictions">Call the next one</a> with the same group.'
           '</p>' if _call_it_season() else '') + '</aside></div></article>')
    head = (f'<link rel="stylesheet" href="/static/our-year.css?v={CSS_VERSION}">'
            f'<script src="/static/our-year.js?v={JS_VERSION}" defer></script>')
    labels = ", ".join(prompt["label"].lower() for prompt in state["prompts"][:3])
    description = (f'{board.name}: {count_line.lower()}. Answer with one title each: {labels} and more. '
                   'No account needed.')
    response = page(f"{board.name} · our {board.year}", description, state["path"], content, indexable=False,
                    head=head, member=signed_in, share_image=f"{SITE}{state['path']}/card.png?v={state['version']}")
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


async def _posters(request: Request, tiles: list) -> dict:
    from .tier_list import _poster_bytes
    client = getattr(request.app.state, "external_api_client", None)
    wanted = {index: image_sizes.sized(tile["image"], 420) for index, tile in enumerate(tiles)
              if tile and tile.get("image") and tier_list.image_allowed(tile["image"])}
    if client is None or not wanted:
        return {}
    urls = list(dict.fromkeys(wanted.values()))
    tasks = {url: asyncio.ensure_future(_poster_bytes(client, url)) for url in urls}
    done, pending = await asyncio.wait(tasks.values(), timeout=POSTER_SECONDS)
    for task in pending:
        task.cancel()
    bodies = {url: task.result() for url, task in tasks.items()
              if task in done and not task.cancelled() and task.exception() is None}
    return {index: bodies[url] for index, url in wanted.items() if url in bodies}


async def _picture(token: str, which: str, request: Request, db: Session) -> Response:
    def facts():
        board = our_year.by_token(db, token)
        if board is None:
            return None
        answers = our_year.ordered_answers(db, board)
        return board.id, {"year": board.year, "name": board.name,
                          "summary": our_year.summary(board, answers)}, our_year.fingerprint(board, answers)
    found = await run_in_threadpool(facts)
    if found is None:
        raise HTTPException(404, "This board isn't here anymore")
    board_id, data, version = found
    etag = f'"{version}-{which}"'
    headers = {"Cache-Control": "public, max-age=300", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.query_params.get("download") == "1":
        extension = our_year_card.PICTURE_NAMES[which].rsplit(".", 1)[1]
        headers["Content-Disposition"] = f'attachment; filename="our-year-{data["year"]}.{extension}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _pictures()
    body = cache.get((board_id, version, which))
    if body is None:
        tops = [(section["groups"][0]["tile"] if section["groups"] else None) for section in data["summary"]["prompts"]]
        posters = await _posters(request, tops[:8])
        try:
            body = await run_in_threadpool(our_year_card.RENDERERS[which], data, posters)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put((board_id, version, which), body)
    media = "image/png" if which == "card" else "image/jpeg"
    return Response(content=body, media_type=media, headers=headers)


@router.get("/our-year/{token}/post.jpg", include_in_schema=False)
async def post_picture(token: str, request: Request, db: Session = Depends(get_db)):
    """1080x1350, for the group chat or a feed post."""
    return await _picture(token, "post", request, db)


@router.get("/our-year/{token}/card.png", include_in_schema=False)
async def card_picture(token: str, request: Request, db: Session = Depends(get_db)):
    """1200x630, what chat apps show for the link."""
    return await _picture(token, "card", request, db)
