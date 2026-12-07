"""Brackets: the maker (/bracket), someone's bracket (/bracket/b/<token>), the site's own brackets
(/bracket/<slug>) and their link pictures. Rules and storage live in app/brackets.py."""
from __future__ import annotations

import asyncio
from datetime import date
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import bracket_card, brackets, funnel, image_sizes, tier_list
from ..auth import AUTH_COOKIE_NAME
from ..bracket_house import HOUSE
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..visitor_identity import client_address, set_visitor_cookie, visitor_identity
from .discover import page

router = APIRouter(tags=["brackets"])
CSS_VERSION = "20261207-bracket-1"
JS_VERSION = "20261207-bracket-1"
SITE = "https://omnitrackr.xyz"
POSTER_SECONDS = 8.0
DESCRIPTION = ("Make a bracket of 4, 8 or 16 films, shows, games, albums or books, send the link to the group chat, "
               "and let everyone vote round by round until one is left. Free, no account needed.")
# Starting sets from the tier list maker's (app/tier_list.py), shown first, in this order, when they exist.
STARTERS = ("franchise-star-wars", "franchise-marvel-cinematic-universe", "franchise-harry-potter",
            "franchise-zelda", "franchise-james-bond", "franchise-pixar", "popular-movie", "popular-tv",
            "popular-anime", "popular-game", "franchise-final-fantasy", "franchise-mario")
STARTERS_SHOWN = 8


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


def _fail(error: brackets.BracketError):
    raise HTTPException(error.status, error.message)


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _find(db: Session, ref: str, *, lock: bool = False):
    """A bracket by its link token, or one of the site's own by its slug."""
    if ref in HOUSE:
        return brackets.house_by_slug(db, ref, lock=lock)
    return brackets.by_token(db, ref, lock=lock)


def _found(db: Session, ref: str, *, lock: bool = False):
    bracket = _find(db, ref, lock=lock)
    if bracket is None:
        raise HTTPException(404, "This bracket isn't here anymore")
    return brackets.settle(db, bracket)


def _head() -> str:
    return (f'<link rel="stylesheet" href="/static/bracket.css?v={CSS_VERSION}">'
            f'<script src="/static/bracket.js?v={JS_VERSION}" defer></script>')


# ---------------------------------------------------------------- request bodies

class Entrant(BaseModel):
    title: str = Field(..., max_length=300)
    kind: str = Field(..., max_length=10)
    year: Optional[int] = None
    slug: Optional[str] = Field(None, max_length=140)
    creator: Optional[str] = Field(None, max_length=200)
    image: Optional[str] = Field(None, max_length=1000)


class BracketBody(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    entrants: list[Entrant] = Field(default_factory=list, max_length=max(brackets.SIZES))
    round_hours: Optional[int] = None
    source: Optional[str] = Field(None, max_length=60)


class KeyBody(BaseModel):
    key: Optional[str] = Field(None, max_length=80)


class CloseBody(BaseModel):
    key: Optional[str] = Field(None, max_length=80)
    round: int = Field(..., ge=0, le=8)


class VoteBody(BaseModel):
    round: int = Field(..., ge=0, le=8)
    match: int = Field(..., ge=0, le=15)
    pick: int = Field(..., ge=0, le=1)


class ClaimLink(BaseModel):
    token: str = Field(..., max_length=40)
    key: str = Field(..., max_length=80)


class ClaimBody(BaseModel):
    links: list[ClaimLink] = Field(default_factory=list, max_length=brackets.CLAIM_MAX)


# ---------------------------------------------------------------- pieces of the bracket page

def _art(entrant: dict, width: int = 300) -> str:
    if entrant.get("image"):
        return (f'<img src="{_e(image_sizes.sized(entrant["image"], 420))}" alt="" decoding="async" loading="lazy" '
                f'referrerpolicy="no-referrer" width="{width}" height="{width * 4 // 3}">')
    # The page asks for a cover once it has loaded (bracket.js, through the top nine's cover lookup).
    year = f' data-year="{entrant["year"]}"' if entrant.get("year") else ""
    return (f'<span class="bk-art__text bk-kind--{_e(entrant["kind"])}" data-bk-look data-kind="{_e(entrant["kind"])}" '
            f'data-title="{_e(entrant["title"])}"{year}><span>{_e(entrant["label"])}</span>'
            f'<strong>{_e(entrant["title"])}</strong></span>')


def _meta(entrant: dict) -> str:
    return " · ".join(str(part) for part in (entrant.get("label"), entrant.get("year")) if part)


def _side(entrant: dict, pick: int, row: dict, state: str) -> str:
    votes = row["votes"]
    chosen = row["mine"] == pick
    won = row["winner"] is not None and row["winner"] == (row["a"] if pick == 0 else row["b"])
    total = sum(votes) if votes else 0
    share = round(100 * votes[pick] / total) if votes and total else None
    classes = ["bk-side"]
    if chosen:
        classes.append("is-mine")
    if won:
        classes.append("is-winner")
    if row["winner"] is not None and not won:
        classes.append("is-out")
    tally = ""
    if votes is not None:
        count = votes[pick]
        tally = (f'<span class="bk-side__tally" data-bk-tally><span class="bk-side__bar"><i data-bk-bar '
                 f'data-share="{share or 0}"></i></span><span data-bk-count>{share if share is not None else 0}% · '
                 f'{count} vote{"s" if count != 1 else ""}</span></span>')
    inner = (f'<span class="bk-art">{_art(entrant)}<span class="bk-seed">{entrant["seed"]}</span></span>'
             f'<span class="bk-side__name">{_e(entrant["title"])}</span>'
             f'<span class="bk-side__meta">{_e(_meta(entrant))}</span>{tally}'
             '<span class="bk-side__check" aria-hidden="true">✓</span>')
    label = f'{entrant["title"]}, seed {entrant["seed"]}'
    if state == "open":
        return (f'<button type="button" class="{" ".join(classes)}" data-bk-pick="{pick}" '
                f'aria-pressed="{"true" if chosen else "false"}" aria-label="Vote for {_e(label)}">{inner}</button>')
    return f'<div class="{" ".join(classes)}">{inner}</div>'


def _matches(state: dict, round_row: dict) -> str:
    entrants = state["entrants"]
    items = []
    for row in round_row["matches"]:
        if row["a"] is None or row["b"] is None:
            continue
        voted = "" if row["mine"] is None else f' data-voted="{row["mine"]}"'
        items.append(
            f'<li class="bk-match" data-bk-match="{row["match"]}"{voted}>'
            f'{_side(entrants[row["a"]], 0, row, round_row["state"])}<span class="bk-vs" aria-hidden="true">vs</span>'
            f'{_side(entrants[row["b"]], 1, row, round_row["state"])}</li>')
    return f'<ol class="bk-matches" data-bk-round="{round_row["index"]}">{"".join(items)}</ol>'


def _tree(state: dict) -> str:
    """Every round as a column: who played whom, who went through."""
    entrants = state["entrants"]
    columns = []
    for round_row in state["rounds"]:
        nodes = []
        for row in round_row["matches"]:
            teams = []
            for side in ("a", "b"):
                index = row[side]
                if index is None:
                    teams.append('<span class="bk-team bk-team--tbd">To be decided</span>')
                    continue
                entrant = entrants[index]
                cls = "bk-team"
                if row["winner"] is not None:
                    cls += " is-winner" if row["winner"] == index else " is-out"
                votes = row["votes"]
                score = (f'<span class="bk-team__score">{votes[0 if side == "a" else 1]}</span>'
                         if votes is not None and round_row["state"] == "closed" else "")
                teams.append(f'<span class="{cls}"><span class="bk-team__seed">{entrant["seed"]}</span>'
                             f'<span class="bk-team__name">{_e(entrant["title"])}</span>{score}</span>')
            nodes.append(f'<li class="bk-node">{"".join(teams)}</li>')
        columns.append(f'<section class="bk-col bk-col--{round_row["state"]}"><h3>{_e(round_row["name"])}</h3>'
                       f'<ol>{"".join(nodes)}</ol></section>')
    won = state["champion"]
    crown = ""
    if won is not None:
        crown = (f'<section class="bk-col bk-col--crown"><h3>Winner</h3><p class="bk-crown">'
                 f'<span class="bk-team is-winner"><span class="bk-team__seed">{entrants[won]["seed"]}</span>'
                 f'<span class="bk-team__name">{_e(entrants[won]["title"])}</span></span></p></section>')
    return (f'<div class="bk-tree" tabindex="0" role="region" aria-label="The whole bracket">'
            f'{"".join(columns)}{crown}</div>')


def _status(state: dict, maker: str) -> str:
    if state["done"]:
        return "Decided"
    parts = [state["round_name"]]
    if state["ends_at"]:
        parts.append(f"closes {state['ends_words']}")
    else:
        verb = "close" if maker in ("you", "we") else "closes"
        parts.append(f"{maker} {verb} it when everyone's in")
    if state["voters"]:
        parts.append(f'{state["voters"]} {"person has" if state["voters"] == 1 else "people have"} voted')
    return " · ".join(parts)


def _champion_box(state: dict) -> str:
    won = state["champion"]
    if won is None:
        return ""
    entrant = state["entrants"][won]
    final = state["rounds"][-1]["matches"][0]
    loser = final["b"] if final["winner"] == final["a"] else final["a"]
    votes = sorted(final["votes"] or [0, 0], reverse=True)
    line = f'Beat {_e(state["entrants"][loser]["title"])} in the final'
    if sum(votes):
        line += f", {votes[0]} votes to {votes[1]}"
    link = (f'<a href="{_e(entrant["url"])}">{_e(entrant["title"])}</a>' if entrant.get("url")
            else _e(entrant["title"]))
    return (f'<section class="bk-champion" aria-labelledby="bkChampion"><div class="bk-champion__art">'
            f'{_art(entrant, 360)}</div><div><p class="eyebrow">Winner</p><h2 id="bkChampion">{link}</h2>'
            f'<p>{line}.</p><p class="muted">{_e(_meta(entrant))}'
            f'{" · " + _e(entrant["creator"]) if entrant.get("creator") else ""}</p></div></section>')


def _vote_block(state: dict) -> str:
    if state["done"]:
        return _champion_box(state)
    round_row = state["rounds"][state["round"]]
    left = state["to_vote"] - state["voted"]
    hint = ("Tap the one you'd keep. You can change your mind until the round closes."
            if left else "You've voted on every matchup in this round. Send the link to whoever hasn't.")
    return (f'<section class="bk-vote" aria-labelledby="bkVoteTitle"><div class="bk-vote__head">'
            f'<h2 id="bkVoteTitle">{_e(round_row["name"])}: pick a winner in each</h2>'
            f'<p class="bk-progress" data-bk-progress aria-live="polite">{state["voted"]} of {state["to_vote"]} '
            f'voted</p></div><p class="muted bk-vote__hint" data-bk-hint>{hint}</p>'
            f'{_matches(state, round_row)}'
            '<p class="bk-status" data-bk-status role="status" aria-live="polite"></p></section>')


def _earlier(state: dict) -> str:
    """Closed rounds, newest first, folded away."""
    rows = []
    for round_row in reversed(state["rounds"][:state["round"]]):
        if state["done"] and round_row is state["rounds"][-1]:
            continue
        rows.append(f'<details class="bk-earlier"><summary>{_e(round_row["name"])} results</summary>'
                    f'{_matches(state, round_row)}</details>')
    return "".join(rows)


def _share_box(state: dict, path: str) -> str:
    picture = f'{path}/card.png?v={state["version"]}'
    return ('<section class="bk-share" aria-labelledby="bkShareTitle"><h2 id="bkShareTitle">Get more votes in</h2>'
            '<p>Send the link to the group chat. Nobody needs an account to vote.</p><div class="bk-row">'
            '<button type="button" class="button" data-bk-copy>Copy link</button>'
            '<button type="button" class="button button--ghost" data-bk-share hidden>Share</button>'
            f'<a class="button button--ghost" href="{_e(picture)}&amp;download=1" download data-bk-save>Save picture</a>'
            '</div></section>')


def _not_found():
    from ..csp import strict_html_response
    from ..site_chrome import message_page
    response = strict_html_response(message_page(
        "Bracket not found", "This bracket isn't here anymore",
        f"Whoever made it may have deleted it, or it was made without an account and its {brackets.GUEST_DAYS} days "
        "ran out. You can make your own in a couple of minutes.",
        actions=(("Make a bracket", "/bracket"), ("See what OmniTrackr does", "/about"))), status_code=404)
    _private(response)
    return response


def _viewer(request: Request, user):
    visitor, _, retained = visitor_identity(request)
    voter = brackets.voter_for(user, visitor if retained else None)
    return visitor, retained, voter


# ---------------------------------------------------------------- someone's bracket

@router.get("/bracket/b/{token}", include_in_schema=False)
def shared_bracket(token: str, request: Request, user=Depends(get_optional_current_user),
                   db: Session = Depends(get_db)):
    bracket = brackets.by_token(db, token)
    if bracket is None:
        return _not_found()
    bracket = brackets.settle(db, bracket)
    visitor, retained, voter = _viewer(request, user)
    owner = (user is not None and bracket.owner_id == user.id) or (
        retained and bracket.owner_id is None and bracket.visitor == visitor)
    if not owner and _person(request):
        brackets.count_view(db, bracket)
        if user is None:
            funnel.record("bracket_link_opened", request)
    state = brackets.public_state(db, bracket, voter)
    maker = state["by"] or ("whoever made it" if not owner else "you")
    by_html = (f'<a href="{_e(state["by_url"])}">{_e(state["by"])}</a>' if state["by"] else
               ("an OmniTrackr member" if state["member"] else "someone on OmniTrackr"))
    names = [entrant["title"] for entrant in state["entrants"]]
    if state["done"]:
        description = (f'{state["entrants"][state["champion"]]["title"]} won {bracket.name}, a bracket of '
                       f'{bracket.size}. Make your own and let the group chat vote.')
    else:
        description = (f'{bracket.name}: {", ".join(names[:3])} and {len(names) - 3} more, head to head. '
                       f'{state["round_name"]} is open. Vote, no account needed.')
    owner_box = (
        f'<section class="bk-owner" data-bk-owner{"" if owner else " hidden"} aria-labelledby="bkOwnerTitle">'
        '<h2 id="bkOwnerTitle">Your bracket</h2>'
        + ('' if state["done"] else
           ('<p>When everyone has voted, close the round and the winners move on. A tie goes to the higher seed.'
            + (f' The round also closes on its own {state["ends_words"]}.' if state["ends_at"] else '') + '</p>'
            f'<div class="bk-row"><button type="button" class="button" data-bk-close="{state["round"]}">'
            f'Close the {_e(state["round_name"].lower())} now</button></div>'))
        + '<p class="bk-row"><button type="button" class="bk-textbtn" data-bk-delete>Delete this bracket</button></p>'
        '</section>')
    guest_cta = '' if user is not None else (
        '<aside class="bk-cta"><p><strong>Find out who wins.</strong> With a free OmniTrackr account you get a note '
        'when this bracket is decided, and a library for every film, show, game, album and book you get through.</p>'
        f'<a class="button" href="/?next={_e(state["path"]).replace("/", "%2F")}#signup" data-bk-signup>Create a free '
        'account</a></aside>')
    content = (
        f'<article class="bk-page" id="bracketPage" data-ref="{_e(bracket.token)}" data-path="{_e(state["path"])}" '
        f'data-owner="{"true" if owner else "false"}" data-round="{state["round"]}" '
        f'data-done="{"true" if state["done"] else "false"}">'
        f'<header class="hero bk-hero"><p class="eyebrow">Bracket of {bracket.size}</p><h1>{_e(bracket.name)}</h1>'
        f'<p class="bk-by">By {by_html} · <span data-bk-state>{_e(_status(state, maker))}</span></p></header>'
        f'{_vote_block(state)}{owner_box}'
        f'<section class="bk-whole" aria-labelledby="bkTreeTitle"><h2 id="bkTreeTitle">The whole bracket</h2>'
        f'{_tree(state)}</section>{_earlier(state)}'
        f'{_share_box(state, state["path"])}'
        '<section class="bk-own"><h2>Make your own</h2><p>Same titles, your own seeding, or sixteen different ones. '
        'It takes a couple of minutes.</p><div class="bk-row">'
        f'<a class="button button--ghost" href="/bracket?from={_e(bracket.token)}" data-bk-remix>Start from these '
        'titles</a><a class="button button--ghost" href="/bracket">Start from scratch</a></div></section>'
        f'{guest_cta}</article>')
    card = f"{SITE}{state['path']}/card.png?v={state['version']}"
    response = page(f"{bracket.name} · bracket", description, state["path"], content, indexable=False,
                    head=_head(), member=user is not None, share_image=card)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- the maker

def _starters(db: Session) -> list[dict]:
    try:
        sets = tier_list.templates(db)
    except Exception:
        db.rollback()
        return []
    by_key = {entry["key"]: entry for entry in sets if len(entry.get("items") or []) >= 4}
    chosen = [by_key[key] for key in STARTERS if key in by_key]
    for entry in sets:
        if len(chosen) >= STARTERS_SHOWN:
            break
        if entry["group"] == "franchise" and entry not in chosen and len(entry.get("items") or []) >= 8:
            chosen.append(entry)
    return chosen[:STARTERS_SHOWN]


def _house_card(db: Session) -> str:
    cards = []
    for slug, house in HOUSE.items():
        row = brackets.house_by_slug(db, slug)
        if row is None:
            continue
        row = brackets.settle(db, row)
        if brackets.done(row):
            entrants = brackets.entrants_of(row)
            line = f'Decided: {_e(entrants[brackets.champion(row)]["title"])} won.'
        else:
            line = (f'{_e(brackets.round_name(row.size, row.round_index))} is open and closes '
                    f'{_e(brackets.ends_words(row.round_ends_at))}.')
        cards.append(f'<a class="bk-house" href="/bracket/{_e(slug)}"><span class="eyebrow">{_e(house["kicker"])}'
                     f'</span><strong>{_e(house["name"])}</strong><span>{line} Anyone can vote.</span></a>')
    return f'<div class="bk-houses">{"".join(cards)}</div>' if cards else ""


def _guide() -> str:
    return (
        '<section class="editorial bk-guide" aria-labelledby="bkHow"><h2 id="bkHow">How a bracket works here</h2>'
        '<p>You list the titles in seed order: the one you think is strongest first. Seed 1 plays the lowest seed in '
        'the first round, seed 2 the second-lowest, and so on, so the two favourites can only meet in the final. If '
        'you would rather leave it to chance, press Shuffle before you make it.</p>'
        '<p>Everyone who opens the link sees the open round and taps a winner in each matchup. They see how the vote '
        'is going on a matchup once they have voted on it, which stops the first few votes from steering the rest. '
        'When the round closes, the title with more votes goes through. A tie goes to the higher seed.</p>'
        '<p>You decide when rounds close. Close each one yourself once the group has voted, or give every round a day '
        'or two and let the clock do it. Either way you can close a round early from the bracket page.</p></section>'
        '<section class="editorial bk-guide" aria-labelledby="bkIdeas"><h2 id="bkIdeas">Brackets that start '
        'arguments</h2><ul>'
        '<li>Every film in a series you all grew up with. Star Wars and the Harry Potter films are in the starting '
        'sets above.</li>'
        '<li>The best album of the year, with each person in the group nominating two.</li>'
        '<li>Comfort shows: the ones you put on when you are ill or tired.</li>'
        '<li>Sixteen games your group has played together, to pick the next one to go back to.</li>'
        '<li>Book club: every book you have read as a group so far.</li>'
        '<li>Mixed formats: a film against a game against an album. It shouldn\'t work, and people still argue '
        'about it for days.</li></ul>'
        '<p>Four titles take two rounds, eight take three and sixteen take four. For a group chat that votes over an '
        'evening, eight is usually right. Sixteen works best with a day per round.</p></section>'
        '<section class="editorial bk-guide" aria-labelledby="bkFaq"><h2 id="bkFaq">Questions</h2><dl class="bk-faq">'
        '<dt>Do I need an account?</dt><dd>No, to make one or to vote. Without an account a bracket lasts '
        f'{brackets.GUEST_DAYS} days and only the browser that made it can close rounds. A free account keeps it '
        'for good, and members get a note when a bracket they voted in is decided.</dd>'
        '<dt>Can people vote more than once?</dt><dd>One vote per matchup from each browser or account. You can '
        'change your vote until the round closes.</dd>'
        '<dt>Who can see how I voted?</dt><dd>Nobody. The page shows totals only, and we keep no names for votes.</dd>'
        '<dt>Can I change the titles after sending it?</dt><dd>No, because people may have voted already. Delete it '
        'and make another, or start a new one from the same titles with the button on the bracket page.</dd>'
        '</dl></section>')


@router.get("/bracket", include_in_schema=False)
def bracket_maker(request: Request, source: str = Query("", alias="from", max_length=60),
                  db: Session = Depends(get_db)):
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    source = source if (source in HOUSE or brackets.valid_token(source)) else ""
    starters = "".join(
        f'<button type="button" class="bk-chip" data-bk-starter="{_e(entry["key"])}">{_e(entry["name"])}</button>'
        for entry in _starters(db))
    mine_chips = ''
    if signed_in:
        mine_chips = ('<p class="bk-from__label">From your library, highest rated first</p><div class="bk-chips">'
                      + "".join(f'<button type="button" class="bk-chip" data-bk-library="{kind}">{label}</button>'
                                for kind, label in (("movie", "Your films"), ("tv", "Your shows"),
                                                    ("anime", "Your anime"), ("game", "Your games"),
                                                    ("album", "Your albums"), ("book", "Your books")))
                      + '</div>')
    sizes = "".join(
        f'<label class="bk-size"><input type="radio" name="bkSize" value="{size}" data-bk-size'
        f'{" checked" if size == 8 else ""}><span><strong>{size}</strong> titles<small>{brackets.round_count(size)} '
        'rounds</small></span></label>' for size in brackets.SIZES)
    timers = "".join(
        f'<label class="bk-timer"><input type="radio" name="bkTimer" value="{value}" data-bk-timer'
        f'{" checked" if not value else ""}><span>{label}</span></label>'
        for value, label in (("", "I'll close each round"), ("24", "A day per round"), ("48", "Two days per round")))
    mine = ('<section class="bk-mine" data-bk-mine hidden aria-labelledby="bkMineTitle"><h2 id="bkMineTitle">Your '
            'brackets</h2><ul class="bk-mine__list" data-bk-mine-list></ul></section>')
    content = (
        '<header class="hero bk-hero"><p class="eyebrow">Brackets</p><h1>Settle it in the group chat</h1>'
        '<p>Pick 4, 8 or 16 films, shows, games, albums or books. Send the link, everyone votes on each matchup, and '
        'the winners move on until one is left. Free, and nobody needs an account.</p></header>'
        f'{_house_card(db)}'
        f'<section class="bk-maker" id="bracketMaker" data-signed-in="{"true" if signed_in else "false"}" '
        f'data-from="{_e(source)}" aria-label="Bracket maker">'
        '<div class="bk-maker__main">'
        '<div class="bk-step"><label for="bkName" class="bk-step__label">Name it</label>'
        f'<input id="bkName" type="text" maxlength="{brackets.MAX_NAME}" autocomplete="off" '
        'placeholder="Best Pixar film, ever" data-bk-name></div>'
        f'<fieldset class="bk-step"><legend class="bk-step__label">How many titles?</legend><div class="bk-sizes">'
        f'{sizes}</div></fieldset>'
        '<div class="bk-step"><h2 class="bk-step__label">Fill it</h2>'
        '<form class="bk-search" role="search" data-bk-search><label for="bkSearch" class="sr-only">Search films, '
        'shows, games, albums, books and more</label><input id="bkSearch" type="search" maxlength="80" '
        'autocomplete="off" spellcheck="false" placeholder="Search a title to add it"></form>'
        '<div class="bk-results" data-bk-results aria-live="polite"></div>'
        '<form class="bk-custom" data-bk-custom hidden><p data-bk-custom-lead></p><div class="bk-row">'
        '<label class="sr-only" for="bkCustomKind">Format</label><select id="bkCustomKind" data-bk-custom-kind>'
        + "".join(f'<option value="{kind}">{label}</option>' for kind, label in (
            ("movie", "Film"), ("tv", "Show"), ("anime", "Anime"), ("game", "Game"), ("album", "Album"),
            ("book", "Book"), ("manga", "Manga"), ("podcast", "Podcast"), ("audiobook", "Audiobook")))
        + '</select><button type="submit" class="button button--ghost">Add it</button></div></form>'
        '<div class="bk-from"><p class="bk-from__label">Or start from a set</p>'
        f'<div class="bk-chips">{starters}</div>{mine_chips}</div></div>'
        '</div>'
        '<div class="bk-maker__side">'
        '<div class="bk-step"><div class="bk-seeds__head"><h2 class="bk-step__label">Seeds</h2>'
        '<button type="button" class="bk-textbtn" data-bk-shuffle>Shuffle</button>'
        '<button type="button" class="bk-textbtn" data-bk-clear>Clear</button></div>'
        '<p class="muted bk-seeds__hint">Strongest first. Seed 1 plays the last seed in the first round.</p>'
        '<ol class="bk-seeds" data-bk-seeds></ol></div>'
        f'<fieldset class="bk-step"><legend class="bk-step__label">Rounds</legend><div class="bk-timers">{timers}'
        '</div></fieldset>'
        '<div class="bk-row"><button type="button" class="button" data-bk-make disabled>Make the bracket</button></div>'
        '<p class="bk-status" data-bk-status role="status" aria-live="polite"></p>'
        '<noscript><p>The bracket maker needs JavaScript.</p></noscript>'
        '</div></section>'
        f'{mine}{_guide()}')
    response = page("Bracket maker: let the group chat vote films, shows and games head to head", DESCRIPTION,
                    "/bracket", content, indexable=not source, head=_head(), member=signed_in,
                    structured_data={
                        "@context": "https://schema.org", "@type": "WebApplication",
                        "name": "OmniTrackr bracket maker", "description": DESCRIPTION,
                        "url": f"{SITE}/bracket", "applicationCategory": "EntertainmentApplication",
                        "operatingSystem": "Any", "inLanguage": "en-US", "isAccessibleForFree": True,
                        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
                        "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": f"{SITE}/"},
                    })
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- the site's own brackets

def _schedule(slug: str, row) -> str:
    closes = brackets.house_closes(slug)
    items = []
    for index, when in enumerate(closes):
        day = date.fromisoformat(HOUSE[slug]["closes"][index])
        state = ("done" if index < row.round_index else "open" if index == row.round_index else "later")
        word = {"done": "closed", "open": "open now", "later": "coming"}[state]
        items.append(f'<li class="bk-when bk-when--{state}"><strong>{_e(brackets.round_name(row.size, index))}'
                     f'</strong><span>until {day.strftime("%B")} {day.day} · {word}</span></li>')
    return (f'<ol class="bk-schedule">{"".join(items)}</ol>'
            f'<p class="muted">Rounds close at the end of the day, Pacific time. {_e(HOUSE[slug]["finale"])}</p>')


def _house_writeup(slug: str, state: dict) -> str:
    house = HOUSE[slug]
    entrants = state["entrants"]
    first = state["rounds"][0]["matches"]
    rows = []
    for row, note in zip(first, house["matches"]):
        pair = []
        for index in (row["a"], row["b"]):
            entrant = entrants[index]
            blurb = house["entrants"][index]["blurb"]
            name = (f'<a href="{_e(entrant["url"])}">{_e(entrant["title"])}</a>' if entrant.get("url")
                    else _e(entrant["title"]))
            pair.append(f'<div class="bk-entry"><h4><span class="bk-team__seed">{entrant["seed"]}</span>{name} '
                        f'<small>({entrant.get("year")}, {_e(entrant.get("creator") or "")})</small></h4>'
                        f'<p>{_e(blurb)}</p></div>')
        a, b = entrants[row["a"]], entrants[row["b"]]
        rows.append(f'<section class="bk-pair"><h3>{a["seed"]} {_e(a["title"])} v {b["seed"]} {_e(b["title"])}</h3>'
                    f'<p class="bk-pair__note">{_e(note)}</p>{"".join(pair)}</section>')
    return (f'<section class="editorial bk-writeup" aria-labelledby="bkField"><h2 id="bkField">The sixteen, match by '
            f'match</h2>{"".join(rows)}</section>')


@router.get("/bracket/{slug}", include_in_schema=False)
def house_bracket(slug: str, request: Request, user=Depends(get_optional_current_user),
                  db: Session = Depends(get_db)):
    if slug not in HOUSE:
        return _not_found()
    house = HOUSE[slug]
    row = brackets.settle(db, brackets.house_by_slug(db, slug))
    _, _, voter = _viewer(request, user)
    if _person(request):
        brackets.count_view(db, row)
    state = brackets.public_state(db, row, voter)
    intro = "".join(f"<p>{_e(text)}</p>" for text in house["intro"])
    status = _status(state, "we")
    content = (
        f'<article class="bk-page bk-page--house" id="bracketPage" data-ref="{_e(slug)}" data-path="{_e(state["path"])}" '
        f'data-owner="false" data-round="{state["round"]}" data-done="{"true" if state["done"] else "false"}">'
        f'<header class="hero bk-hero"><p class="eyebrow">{_e(house["kicker"])} · Bracket of {row.size}</p>'
        f'<h1>{_e(house["name"])}</h1><p class="bk-by"><span data-bk-state>{_e(status)}</span></p>'
        f'<div class="bk-intro">{intro}</div></header>'
        f'{_vote_block(state)}'
        f'<section class="bk-whole" aria-labelledby="bkTreeTitle"><h2 id="bkTreeTitle">The whole bracket</h2>'
        f'{_tree(state)}<h3 class="bk-schedule__title">When each round closes</h3>{_schedule(slug, row)}</section>'
        f'{_earlier(state)}{_share_box(state, state["path"])}{_house_writeup(slug, state)}'
        '<section class="bk-own"><h2>Run one for your own group</h2><p>Make a bracket from the same sixteen films, '
        'or your own, and send it to the group chat.</p><div class="bk-row">'
        f'<a class="button" href="/bracket?from={_e(slug)}" data-bk-remix>Start from these films</a>'
        '<a class="button button--ghost" href="/bracket">Make a bracket</a></div></section>'
        + ('' if user is not None else
           '<aside class="bk-cta"><p><strong>Keep a list of what you watch this December.</strong> OmniTrackr is a '
           'free library for films, shows, anime, games, books and albums, and members get a note when a bracket '
           'they voted in is decided.</p>'
           f'<a class="button" href="/?next=%2Fbracket%2F{_e(slug)}#signup" data-bk-signup>Create a free account</a>'
           '</aside>')
        + '</article>')
    card = f"{SITE}{state['path']}/card.png?v={state['version']}"
    structured = {
        "@context": "https://schema.org", "@type": "ItemList", "name": house["name"],
        "description": house["description"], "url": f"{SITE}{state['path']}", "numberOfItems": row.size,
        "itemListElement": [{"@type": "ListItem", "position": entrant["seed"],
                             "item": {"@type": "Movie" if entrant["kind"] == "movie" else "CreativeWork",
                                      "name": entrant["title"],
                                      **({"dateCreated": str(entrant["year"])} if entrant.get("year") else {})}}
                            for entrant in state["entrants"]],
    }
    response = page(house["title"], house["description"], state["path"], content, indexable=True, head=_head(),
                    member=user is not None, share_image=card, structured_data=structured)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- API

@router.post("/api/bracket")
def create_bracket(body: BracketBody, request: Request, response: Response,
                   user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    visitor, new_cookie = None, None
    if user is None:
        visitor, new_cookie, _ = visitor_identity(request)
    try:
        bracket, key = brackets.create(db, user, visitor, body.model_dump())
    except brackets.BracketError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    funnel.record("bracket_made", request)
    if bracket.source_id:
        funnel.record("bracket_remixed", request)
    return brackets.owner_reply(bracket, key)


@router.get("/api/bracket/mine")
def my_brackets(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return {"brackets": brackets.mine(db, user)}


@router.post("/api/bracket/claim")
def claim_brackets(body: ClaimBody, request: Request, response: Response, user=Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _private(response)
    claimed = brackets.claim(db, user, [link.model_dump() for link in body.links])
    if claimed:
        funnel.record("bracket_claimed", request)
    return {"claimed": claimed}


@router.get("/api/bracket/{ref}")
def get_bracket(ref: str, request: Request, response: Response, user=Depends(get_optional_current_user),
                db: Session = Depends(get_db)):
    _private(response)
    bracket = _found(db, ref)
    _, _, voter = _viewer(request, user)
    state = brackets.public_state(db, bracket, voter)
    return {**state, "yours": user is not None and bracket.owner_id == user.id}


@router.post("/api/bracket/{ref}/vote")
def vote_bracket(ref: str, body: VoteBody, request: Request, response: Response,
                 user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    # Locked like a close, so a vote can't land in a round that closes underneath it.
    bracket = _found(db, ref, lock=True)
    visitor, new_cookie, _ = visitor_identity(request)
    voter = brackets.voter_for(user, visitor)
    first = not brackets.my_votes(db, bracket, voter)
    if first and user is None and not brackets.done(bracket) and not brackets.new_guest_allowed(
            bracket.id, client_address(request)):
        db.rollback()
        raise HTTPException(429, "A lot of people on this connection have voted in this bracket today. "
                                 "Sign in to vote, or try again tomorrow.")
    try:
        votes = brackets.vote(db, bracket, user, voter, body.round, body.match, body.pick)
    except brackets.BracketError as error:
        _fail(error)
    set_visitor_cookie(response, new_cookie)
    if first:
        event = "bracket_house_voted" if bracket.slug else (
            "bracket_voted" if user is not None else "bracket_voted_guest")
        funnel.record(event, request)
    return {"votes": votes, "voted": len([1 for key in brackets.my_votes(db, bracket, voter)
                                          if key[0] == bracket.round_index]),
            "voters": brackets.voter_count(db, bracket)}


@router.post("/api/bracket/{ref}/close")
def close_bracket_round(ref: str, body: CloseBody, request: Request, response: Response,
                        user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    bracket = _found(db, ref, lock=True)
    try:
        bracket = brackets.close_round(db, bracket, user, body.key, body.round)
    except brackets.BracketError as error:
        _fail(error)
    funnel.record("bracket_finished" if brackets.done(bracket) else "bracket_round_closed", request)
    return {"round": bracket.round_index, "done": brackets.done(bracket)}


@router.delete("/api/bracket/{ref}", status_code=204)
def delete_bracket(ref: str, request: Request, body: Optional[KeyBody] = None,
                   user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    bracket = _find(db, ref, lock=True)
    if bracket is None:
        raise HTTPException(404, "This bracket isn't here anymore")
    try:
        brackets.delete(db, bracket, user, body.key if body else None)
    except brackets.BracketError as error:
        _fail(error)
    response = Response(status_code=204)
    _private(response)
    return response


# ---------------------------------------------------------------- the link picture

_PICTURES = None


def _pictures():
    global _PICTURES
    if _PICTURES is None:
        from .profiles import _CardCache
        _PICTURES = _CardCache(size=48)
    return _PICTURES


async def _posters(request: Request, wants: dict) -> dict:
    from .tier_list import _poster_bytes
    client = getattr(request.app.state, "external_api_client", None)
    wanted = {spot: image_sizes.sized(url, 640) for spot, url in wants.items() if tier_list.image_allowed(url)}
    if client is None or not wanted:
        return {}
    urls = list(dict.fromkeys(wanted.values()))
    tasks = {url: asyncio.ensure_future(_poster_bytes(client, url)) for url in urls}
    done, pending = await asyncio.wait(tasks.values(), timeout=POSTER_SECONDS)
    for task in pending:
        task.cancel()
    bodies = {}
    for url, task in tasks.items():
        if task in done and not task.cancelled() and task.exception() is None:
            bodies[url] = task.result()
    return {spot: bodies[url] for spot, url in wanted.items() if url in bodies}


async def _card(ref: str, request: Request, db: Session) -> Response:
    def facts():
        bracket = _find(db, ref)
        if bracket is None:
            return None
        bracket = brackets.settle(db, bracket)
        return bracket.id, brackets.card_facts(db, bracket), brackets.fingerprint(bracket), bracket.name
    found = await run_in_threadpool(facts)
    if found is None:
        raise HTTPException(404, "This bracket isn't here anymore")
    bracket_id, data, version, _ = found
    etag = f'"{version}-card"'
    headers = {"Cache-Control": "public, max-age=600", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.query_params.get("download") == "1":
        headers["Content-Disposition"] = 'attachment; filename="bracket.png"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _pictures()
    body = cache.get((bracket_id, version, "bracket"))
    if body is None:
        posters = await _posters(request, bracket_card.poster_wants(data))
        try:
            body = await run_in_threadpool(bracket_card.render_card, data, posters)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put((bracket_id, version, "bracket"), body)
    return Response(content=body, media_type="image/png", headers=headers)


@router.get("/bracket/b/{token}/card.png", include_in_schema=False)
async def shared_card(token: str, request: Request, db: Session = Depends(get_db)):
    if token in HOUSE:
        raise HTTPException(404, "This bracket isn't here anymore")
    return await _card(token, request, db)


@router.get("/bracket/{slug}/card.png", include_in_schema=False)
async def house_card(slug: str, request: Request, db: Session = Depends(get_db)):
    if slug not in HOUSE:
        raise HTTPException(404, "This bracket isn't here anymore")
    return await _card(slug, request, db)
