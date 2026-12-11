"""The page behind a recommend link (/recommend/<token>) and its link picture.

Two kinds of link land here: a member's standing "Recommend me something" link and the older
expiring postcards (app/routers/recommendations.py holds both, and the JSON the page posts to).
The page is unlisted: noindex, kept out of the sitemap and masked in traffic logs.
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import funnel, image_sizes, models, title_pages
from ..dependencies import get_current_user, get_db, get_optional_current_user
from . import recommendations as recs
from .discover import page
from .tier_list import _person

router = APIRouter(tags=["recommend-me"])
SITE = "https://omnitrackr.xyz"
CSS_VERSION = "20261210-sweep-1"
JS_VERSION = "20261210-recommend-1"
# Library category -> the title search's kind (the same keys as title_pages.KINDS).
CATEGORY_KIND = dict(title_pages.LIBRARY_TO_KIND)
KIND_COLOUR = {"movie": "movie", "tv": "tv", "anime": "anime", "game": "game", "album": "album",
               "book": "book", "manga": "manga", "podcast": "podcast", "audiobook": "audiobook"}


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _private(response: Response) -> Response:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Vary"] = "Cookie"
    return response


def _head() -> str:
    return (f'<link rel="stylesheet" href="/static/recommend-me.css?v={CSS_VERSION}">'
            f'<script src="/static/recommend-me.js?v={JS_VERSION}" defer></script>')


def _find(db: Session, token: str) -> Optional[models.RecommendationRequest]:
    if not token or len(token) > 64:
        return None
    try:
        return recs._get_by_token(db, token)
    except HTTPException:
        return None


def _closed_html(state: str, name: str) -> str:
    if state == "expired":
        why = f"{name} asked for picks for a set time, and that time is up."
    elif state == "full":
        why = f"{name} has a stack of picks to get through first. Try again in a little while."
    else:
        why = f"{name} isn't taking picks through this link right now."
    return ('<section class="rm-card rm-closed" aria-labelledby="rmClosedTitle">'
            '<h2 id="rmClosedTitle">This link is resting</h2>'
            f'<p>{_e(why)}</p></section>')


def _format_chips(categories: list[dict]) -> str:
    chips = []
    for index, category in enumerate(categories):
        kind = CATEGORY_KIND.get(category["value"], "")
        chips.append(
            f'<label class="rm-chip" data-kind="{_e(KIND_COLOUR.get(kind, ""))}">'
            f'<input type="radio" name="category" value="{_e(category["value"])}" data-kind="{_e(kind)}"'
            f'{" checked" if index == 0 else ""} required><span>{_e(category["label"])}</span></label>')
    return "".join(chips)


def _form_html(public: dict, prefill: str) -> str:
    owner = public["owner_username"]
    return (
        '<form class="rm-card rm-form" id="rmForm" novalidate>'
        '<fieldset class="rm-formats"><legend>What kind of thing?</legend>'
        f'<div class="rm-chips">{_format_chips(public["categories"])}</div></fieldset>'
        '<div class="rm-field rm-search">'
        '<label for="rmTitle">Title</label>'
        '<div class="rm-search__box">'
        '<input id="rmTitle" name="title" type="text" maxlength="200" autocomplete="off" required '
        'role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="rmResults" '
        'placeholder="Start typing a title">'
        '<ul id="rmResults" class="rm-results" role="listbox" aria-label="Matching titles" hidden></ul>'
        '</div>'
        '<p class="rm-hint" id="rmTitleHint">Pick it from the list to send the cover along. '
        'Not there? Type the whole title and that works too.</p>'
        '<div class="rm-picked" id="rmPicked" hidden></div>'
        '</div>'
        '<div class="rm-field"><label for="rmNote">Why this one? <span class="rm-optional">(optional)</span></label>'
        f'<textarea id="rmNote" name="reason" maxlength="500" rows="3" placeholder="A line on why {_e(owner)} '
        'would like it goes a long way."></textarea></div>'
        '<div class="rm-field"><label for="rmName">Your name</label>'
        f'<input id="rmName" name="guest_name" type="text" maxlength="50" autocomplete="given-name" required '
        f'value="{_e(prefill)}" placeholder="So they know who it\'s from"></div>'
        '<label class="rm-trap" aria-hidden="true">Website <input name="website" type="text" tabindex="-1" '
        'autocomplete="off"></label>'
        '<div class="rm-send"><button type="submit" class="button" id="rmSend">Send it</button>'
        '<span class="rm-status" id="rmStatus" role="status" aria-live="polite"></span></div>'
        '</form>')


def _thanks_html(owner: str, signed_in: bool) -> str:
    cta = (
        '<div class="rm-own"><h3>Want a link like this?</h3>'
        '<p>Make a free OmniTrackr library and you get your own. Friends send picks, you decide what goes '
        'in your library, and you can keep track of everything you watch, read, play and listen to.</p>'
        '<a class="button" href="/?next=%2F%23recommend-me#signup" data-rm-signup>Get my own link</a></div>'
        if not signed_in else
        '<div class="rm-own"><h3>Your turn</h3><p>You have a link like this too. Send it round and see '
        'what people come back with.</p><a class="button button--ghost" href="/#recommend-me">Open my link</a></div>')
    return (
        '<section class="rm-card rm-thanks" id="rmThanks" hidden tabindex="-1" aria-labelledby="rmThanksTitle">'
        f'<h2 id="rmThanksTitle">Sent to {_e(owner)}</h2>'
        '<div class="rm-thanks__pick" id="rmThanksPick"></div>'
        f'<p>It waits in {_e(owner)}\'s inbox until they add it or pass on it. Nobody else sees it.'
        + (f' You\'ll get a note if {_e(owner)} adds it, as long as you two are friends on OmniTrackr.' if signed_in else '')
        + '</p>'
        '<p class="rm-row"><button type="button" class="button button--ghost" id="rmAnother">Send another</button></p>'
        f'{cta}</section>')


def _owner_html(path: str) -> str:
    return ('<section class="rm-card rm-owner" aria-labelledby="rmOwnerTitle">'
            '<h2 id="rmOwnerTitle">This is your link</h2>'
            '<p>This is what people see when you send it. Picks land in your inbox under '
            '<a href="/#recommend-me">Recommend me</a>.</p>'
            f'<p class="rm-row"><button type="button" class="button" data-rm-copy="{_e(path)}">Copy link</button>'
            f'<button type="button" class="button button--ghost" data-rm-share="{_e(path)}" hidden>Share</button>'
            '<span class="rm-status" data-rm-copied role="status" aria-live="polite"></span></p></section>')


@router.get("/recommend/{token}", include_in_schema=False)
def recommend_page(token: str, request: Request, user=Depends(get_optional_current_user),
                   db: Session = Depends(get_db)):
    postcard = _find(db, token)
    if postcard is None:
        from ..csp import strict_html_response
        from ..site_chrome import message_page
        response = strict_html_response(message_page(
            "Link not found", "This link isn't here anymore",
            "Whoever sent it may have swapped it for a new one. Ask them for the link again.",
            actions=(("See what OmniTrackr does", "/about"),)), status_code=404)
        return _private(response)
    public = recs._public_postcard(postcard)
    owner_name = public["owner_username"]
    path = f"/recommend/{postcard.public_token}"
    is_owner = user is not None and user.id == postcard.owner_id
    if user is None and _person(request):
        funnel.record("recommend_link_opened", request)
    if len(public["categories"]) == len(recs.CATEGORIES):
        formats = "Any format"
    else:
        formats = ", ".join(category["label"] for category in public["categories"])
    if public["standing"]:
        eyebrow, heading = "Recommend me something", f"{owner_name} wants a recommendation"
    else:
        eyebrow, heading = "Recommendation postcard", f"{owner_name} is asking for picks"
    if public["state"] == "open":
        body = _owner_html(path) if is_owner else (
            _form_html(public, user.username if user is not None else "") + _thanks_html(owner_name, user is not None))
    else:
        body = _closed_html(public["state"], owner_name) + (
            '' if user is not None else
            '<section class="rm-card rm-own"><h3>Make your own link</h3><p>A free OmniTrackr library comes with a '
            'recommend-me link of your own.</p><a class="button" href="/?next=%2F%23recommend-me#signup" '
            'data-rm-signup>Get started</a></section>')
    closes = ""
    if not public["standing"] and public["expires_at"]:
        closes = f'<span>Open until {public["expires_at"]:%b} {public["expires_at"].day}</span>'
    content = (
        f'<article class="rm-page" id="rmPage" data-token="{_e(postcard.public_token)}" '
        f'data-owner="{_e(owner_name)}" data-state="{_e(public["state"])}">'
        f'<header class="hero rm-hero"><p class="eyebrow">{_e(eyebrow)}</p><h1>{_e(heading)}</h1>'
        f'<blockquote class="rm-prompt">{_e(public["prompt"])}</blockquote>'
        f'<p class="rm-meta"><span>{_e(formats)}</span>{closes}'
        '<span>No account needed</span></p></header>'
        f'{body}'
        '<p class="rm-small">Only the person who shared this link sees what you send. '
        'We don\'t ask for an email, and the link stays out of search engines.</p>'
        '</article>')
    description = f"{public['prompt']} Send {owner_name} a film, show, game, album, book or podcast. No account needed."
    card = f"{SITE}{path}/card.png"
    response = page(f"{heading} · OmniTrackr", description, path, content, indexable=False, head=_head(),
                    member=user is not None, share_image=card)
    return _private(response)


# ---------------------------------------------------------------- the home card

HOME_PICKS = 3


@router.get("/api/recommend-me/home")
def home_card(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """What the home card shows: an offer to make the link, picks waiting, or nothing (stage "quiet")."""
    postcard = recs.standing_link(db, user.id)
    if postcard is None:
        body = {"stage": "none"}
    else:
        waiting_query = db.query(models.RecommendationSubmission).join(models.RecommendationRequest).filter(
            models.RecommendationRequest.owner_id == user.id,
            models.RecommendationSubmission.status == "pending",
        )
        waiting = waiting_query.count()
        newest = waiting_query.order_by(models.RecommendationSubmission.created_at.desc(),
                                        models.RecommendationSubmission.id.desc()).limit(HOME_PICKS).all()
        picks = [{
            "title": entry.title,
            "from": entry.guest_name,
            "label": recs.CATEGORIES.get(entry.category, (None, "Title"))[1],
            "kind": CATEGORY_KIND.get(entry.category, ""),
            "image": entry.image if recs._image_ok(entry.image) else None,
            "image_small": image_sizes.library_cover(entry.image, small=True) if recs._image_ok(entry.image) else None,
            "at": entry.created_at.isoformat() + "Z" if entry.created_at else None,
        } for entry in newest]
        body = {"stage": "waiting" if waiting else "quiet", "waiting": waiting, "picks": picks,
                "share_path": f"/recommend/{postcard.public_token}", "state": recs._state(postcard)}
    response = Response(content=json.dumps(body), media_type="application/json")
    response.headers["Cache-Control"] = "private, no-store"
    return response


# ---------------------------------------------------------------- the link picture

_CARDS: "OrderedDict[tuple, bytes]" = OrderedDict()
_CARDS_LOCK = threading.Lock()


def render_card(name: str, prompt: str, kinds: list[str], standing: bool) -> bytes:
    """1200x630: who is asking, their question, and a dot in each format's colour."""
    from PIL import ImageDraw
    from .. import top_nine_card as base
    palette = base.PALETTES["night"]
    image = base._background((base.CARD_W, base.CARD_H), palette)
    draw = ImageDraw.Draw(image)
    font, fit = base._fonts()
    pad = 72
    width = base.CARD_W - pad * 2
    draw.text((pad, 64), "RECOMMEND ME SOMETHING" if standing else "RECOMMENDATION POSTCARD",
              font=font(26, bold=True), fill=palette["accent"])
    who = base._ink(name) or "A friend"
    draw.text((pad, 106), fit(draw, f"{who} wants a pick", font(54, bold=True), width),
              font=font(54, bold=True), fill=palette["text"])
    quote_font = font(40)
    y = 206
    for line in base._wrap(draw, f"“{base._ink(prompt, bold=False)}”", quote_font, width, 4):
        draw.text((pad, y), line, font=quote_font, fill=palette["soft"])
        y += 54
    x = pad
    for kind in kinds:
        colour = base.KIND_RGB.get(kind)
        if colour:
            draw.ellipse((x, base.CARD_H - 112, x + 28, base.CARD_H - 84), fill=colour)
            x += 40
    footer = font(26, bold=True)
    draw.text((pad, base.CARD_H - 70), "Send one, no account needed · omnitrackr.xyz", font=footer,
              fill=palette["text"])
    return base._save(image, "PNG")


@router.get("/recommend/{token}/card.png", include_in_schema=False)
async def recommend_card(token: str, request: Request, db: Session = Depends(get_db)):
    postcard = _find(db, token)
    if postcard is None:
        raise HTTPException(404, "This link isn't here anymore")
    name = postcard.owner.username
    kinds = [CATEGORY_KIND[c] for c in recs._categories(postcard) if c in CATEGORY_KIND]
    key = (postcard.public_token, name, postcard.prompt, tuple(kinds), bool(postcard.standing))
    with _CARDS_LOCK:
        data = _CARDS.get(key)
    if data is None:
        data = await run_in_threadpool(render_card, name, postcard.prompt, kinds, bool(postcard.standing))
        with _CARDS_LOCK:
            _CARDS[key] = data
            while len(_CARDS) > 64:
                _CARDS.popitem(last=False)
    response = Response(content=data, media_type="image/png")
    response.headers["Cache-Control"] = "public, max-age=3600"
    response.headers["X-Robots-Tag"] = "noindex"
    return response
