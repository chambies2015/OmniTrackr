"""Public title pages (/titles/<kind>/<slug>) and the /titles directory."""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import affiliate, image_sizes, models, pick, review_spoilers, supporters, text_limits, title_charts, title_metadata, title_pages, title_search, trending, where_to_watch
from ..auth import AUTH_COOKIE_NAME
from ..csp import strict_html_response
from ..dependencies import get_current_user, get_db
from ..progress import lock_progress_owner
from ..site_chrome import apply_site_chrome, editorial_picks, message_page, view_switch

router = APIRouter(tags=["titles"])
SITE_URL = os.getenv("SITE_URL", "https://omnitrackr.xyz").rstrip("/")
CSS_VERSION = "20261130-mine-1"
JS_VERSION = "20261121-text-limits-1"
DETAIL_CSS_VERSION = "20261125-look-1"
SCHEMA_TYPES = {"movie": "Movie", "tv": "TVSeries", "anime": "TVSeries", "game": "VideoGame", "album": "MusicAlbum", "book": "Book",
                "manga": "Book", "podcast": "PodcastSeries", "audiobook": "Audiobook"}
CREATOR_SCHEMA = {"movie": "director", "album": "byArtist", "book": "author", "manga": "author", "podcast": "author", "audiobook": "author"}
CREATOR_LABEL = {"movie": "Director", "album": "Artist", "book": "Author", "manga": "Mangaka", "podcast": "Host", "audiobook": "Author"}
KIND_PLURALS = {"movie": "Movies", "tv": "TV shows", "anime": "Anime", "game": "Games", "album": "Albums", "book": "Books",
                "manga": "Manga", "podcast": "Podcasts", "audiobook": "Audiobooks"}
GUEST_LIST_MAX = 30
TAKE_DAYS = 60
FRIEND_RECS_VERSION = "20261210-library-1"
TAKE_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")
FINISHED_LABEL = {"movie": "watched", "tv": "watched", "anime": "watched", "game": "played", "album": "heard", "book": "read",
                  "manga": "read", "podcast": "heard", "audiobook": "heard"}
VERBS = {"movie": "watched", "tv": "watched", "anime": "watched", "game": "played", "album": "listened to", "book": "read",
         "manga": "read", "podcast": "listened to", "audiobook": "listened to"}


def _singular(kind: str) -> str:
    label = title_pages.KINDS[kind][3]
    return label if kind == "tv" else label.lower()


def _with_article(noun: str, capital: bool = False) -> str:
    """'a movie', 'an anime', 'an album': the singulars here are all plain nouns."""
    article = "an" if noun[:1].lower() in "aeiou" else "a"
    return f"{article.capitalize() if capital else article} {noun}"


def _plural(kind: str) -> str:
    return KIND_PLURALS[kind] if kind == "tv" else KIND_PLURALS[kind].lower()


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _script_json(data) -> str:
    """JSON for an inline <script> block: no "<", ">" or "&" that HTML could read as markup."""
    return (json.dumps(data, ensure_ascii=False)
            .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e"))


def _pretty_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        if len(value) >= 10:
            day = date.fromisoformat(value[:10])
            return f"{day:%B} {day.day}, {day.year}"
        if len(value) == 7:
            day = date.fromisoformat(value + "-01")
            return f"{day:%B} {day.year}"
    except ValueError:
        return value
    return value


def _excerpt(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _lead_sentences(text: str, sentences: int = 2, limit: int = 320) -> str:
    """The first sentence or two of a borrowed description (pages lead with our own content)."""
    text = " ".join((text or "").split())
    end, found = 0, 0
    while found < sentences:
        cut = min((i for i in (text.find(". ", end), text.find("! ", end), text.find("? ", end)) if i != -1), default=-1)
        if cut == -1 or cut + 1 > limit:
            break
        end, found = cut + 1, found + 1
    if found:
        return text[:end]
    return _excerpt(text, limit)


def _paragraphs(text: str) -> str:
    return "".join(f"<p>{_e(part.strip())}</p>" for part in (text or "").split("\n") if part.strip())


def _genres(metadata: dict) -> list[str]:
    cleaned = []
    for genre in metadata.get("genres") or []:
        text = str(genre)
        for suffix in (" film", " video game", " television series", " television program", " novel", " music", " anime"):
            if text.endswith(suffix) and len(text) > len(suffix) + 2:
                text = text[: -len(suffix)]
        text = text[:1].upper() + text[1:]
        if text not in cleaned:
            cleaned.append(text)
    return cleaned[:6]


# Wikidata genre labels name the format too ("Action anime and manga"). The hero chips sit
# under a format pill already, so they keep the genre word and drop the format.
CHIP_SUFFIXES = (" anime and manga", " manga", " anime", " video game", " game")
CHIPS_SHOWN = 4


CHIP_MAX_CHARS = 28


def _genre_chips(metadata: dict) -> list[str]:
    chips: list[str] = []
    for genre in _genres(metadata):
        text = genre
        # Open Library subjects read like shelf marks ("Dune (Imaginary place)", "Fiction, science
        # fiction, general"); they stay in the facts but make poor chips.
        if "(" in text or "," in text or len(text) > CHIP_MAX_CHARS:
            continue
        for suffix in CHIP_SUFFIXES:
            if text.casefold().endswith(suffix) and len(text) > len(suffix) + 2:
                text = text[: -len(suffix)]
                break
        if text.casefold() not in {chip.casefold() for chip in chips}:
            chips.append(text)
    return chips[:CHIPS_SHOWN]


def _metadata_creator(kind: str, summary: dict) -> Optional[str]:
    return summary.get("creator")


def _take_for(db: Session, token: Optional[str], group):
    """A live "what did you think?" request for this title, with its asker (or None)."""
    if not token or not TAKE_TOKEN.fullmatch(token):
        return None
    take = db.query(models.TakeRequest).filter(models.TakeRequest.token == token).first()
    if (take is None or take.expires_at <= datetime.utcnow()
            or take.kind != group.kind or take.slug != group.path.rsplit("/", 1)[1]):
        return None
    asker = db.get(models.User, take.asker_id)
    if asker is None or not asker.is_active:
        return None
    return take, asker


def _find_and_summarize(db: Session, kind: str, slug: str):
    group = title_pages.find(db, kind, slug)
    return (group, title_pages.summarize(db, group)) if group is not None else (None, None)


async def _load(request: Request, db: Session, kind: str, slug: str):
    # Database reads run in the threadpool, never on the event loop (see dependencies.get_current_user).
    group, summary = await run_in_threadpool(_find_and_summarize, db, kind, slug)
    if group is None:
        return None, None, None
    client = getattr(request.app.state, "external_api_client", None)
    metadata = await title_metadata.get_or_fetch(
        db, client, kind, group.normalized, group.title, group.year, _metadata_creator(kind, summary))
    summary["where"] = await where_to_watch.get_or_fetch(
        db, client, kind, group.normalized, group.title, group.year, metadata, wait=4,
        creator=_metadata_creator(kind, summary))
    return group, summary, metadata


def _json_ld(group, summary: dict, metadata: dict, canonical: str, image: Optional[str], faq: Optional[list] = None) -> str:
    item: dict = {"@context": "https://schema.org", "@type": SCHEMA_TYPES[group.kind], "name": group.title, "url": canonical}
    if metadata.get("release_date"):
        item["datePublished"] = metadata["release_date"]
    elif group.year:
        item["datePublished"] = str(group.year)
    if image:
        item["image"] = image
    if metadata.get("short_description") or metadata.get("description"):
        item["description"] = _lead_sentences(metadata.get("description") or metadata.get("short_description"), limit=300)
    if _genres(metadata):
        item["genre"] = _genres(metadata)[:4]
    creator = summary.get("creator")
    if creator and group.kind in CREATOR_SCHEMA:
        item[CREATOR_SCHEMA[group.kind]] = {"@type": "MusicGroup" if group.kind == "album" else "Person", "name": creator}
    if metadata.get("trailer"):
        item["trailer"] = {"@type": "VideoObject", "name": f"{group.title} trailer",
                           "embedUrl": f"https://www.youtube-nocookie.com/embed/{metadata['trailer']}",
                           "thumbnailUrl": f"https://i.ytimg.com/vi/{metadata['trailer']}/hqdefault.jpg",
                           "uploadDate": metadata.get("release_date") or str(group.year or "")}
        if not item["trailer"]["uploadDate"]:
            item.pop("trailer")
    if summary.get("average_rating") is not None:
        item["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": summary["average_rating"],
                                   "ratingCount": summary["rated"], "bestRating": 10, "worstRating": 0}
    reviews = [r for r in summary["reviews"] if r["search_ready"] and not r.get("spoilers")][:3]
    if reviews:
        item["review"] = [{"@type": "Review", "author": {"@type": "Person", "name": r["username"]},
                           "reviewBody": _excerpt(r["review"], 500), "url": SITE_URL + r["url"],
                           **({"reviewRating": {"@type": "Rating", "ratingValue": r["rating"], "bestRating": 10, "worstRating": 0}}
                              if r["rating"] is not None else {})} for r in reviews]
    breadcrumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE_URL}/"},
        {"@type": "ListItem", "position": 2, "name": "Titles", "item": f"{SITE_URL}/titles"},
        {"@type": "ListItem", "position": 3, "name": KIND_PLURALS[group.kind], "item": f"{SITE_URL}/titles/{group.kind}"},
        {"@type": "ListItem", "position": 4, "name": group.title, "item": canonical},
    ]}
    dump = _script_json
    faq_ld = ""
    if faq:
        faq_ld = '\n<script type="application/ld+json">' + dump({
            "@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": question, "acceptedAnswer": {"@type": "Answer", "text": text}}
                for question, text, _ in faq]}) + "</script>"
    return (f'<script type="application/ld+json">{dump(item)}</script>\n'
            f'<script type="application/ld+json">{dump(breadcrumbs)}</script>{faq_ld}')


def _scores_html(summary: dict, metadata: dict) -> str:
    chips = []
    if summary.get("average_rating") is not None:
        chips.append(f'<div class="title-score title-score--ours"><strong>{_e(summary["average_rating"])}<small>/10</small></strong>'
                     f'<span>OmniTrackr members ({_e(summary["rated"])} ratings)</span></div>')
    for score in metadata.get("scores") or []:
        chips.append(f'<div class="title-score"><strong>{_e(score["value"])}</strong><span>{_e(score["source"])}</span></div>')
    return f'<div class="title-scores" aria-label="Scores">{"".join(chips)}</div>' if chips else ""


def _trailer_html(group, metadata: dict) -> str:
    video = metadata.get("trailer")
    if not video:
        return ""
    return (
        '<section class="title-section" aria-labelledby="trailer-title"><h2 id="trailer-title">Trailer</h2>'
        f'<button type="button" class="title-trailer" data-youtube-id="{_e(video)}" aria-label="Play the {_e(group.title)} trailer. Plays from YouTube (privacy-enhanced mode)">'
        f'<img src="https://i.ytimg.com/vi/{_e(video)}/hqdefault.jpg" alt="" loading="lazy" width="480" height="360">'
        '<span class="title-trailer__play" aria-hidden="true">▶</span>'
        '<span class="title-trailer__note">Plays from YouTube (privacy-enhanced mode)</span></button></section>'
    )


def _gallery_html(group, metadata: dict) -> str:
    shots = metadata.get("gallery") or []
    if not shots:
        return ""
    label = "Screenshots" if group.kind == "game" else "Images"
    tiles = "".join(
        f'<a class="title-gallery__item" href="{_e(shot["url"])}" target="_blank" rel="noopener">'
        f'<img src="{_e(shot.get("thumb") or shot["url"])}" alt="{_e(group.title)} image {index + 1}" loading="lazy"></a>'
        for index, shot in enumerate(shots)
    )
    return f'<section class="title-section" aria-labelledby="gallery-title"><h2 id="gallery-title">{label}</h2><div class="title-gallery">{tiles}</div></section>'


def _about_html(group, summary: dict, metadata: dict) -> str:
    rows = []
    release = _pretty_date(metadata.get("release_date")) or (str(group.year) if group.year else None)
    if release:
        rows.append(("First released" if group.kind not in ("tv", "anime") else "Premiered", release))
    if metadata.get("end_date") and group.kind in ("tv", "anime"):
        rows.append(("Ended", _pretty_date(metadata["end_date"])))
    if summary.get("creator") and group.kind in CREATOR_LABEL and not any(f["label"] == CREATOR_LABEL[group.kind] for f in metadata.get("facts") or []):
        rows.append((CREATOR_LABEL[group.kind], summary["creator"]))
    skip = {"Starring"} if summary.get("cast_shown") else set()
    rows += [(fact["label"], fact["value"]) for fact in metadata.get("facts") or [] if fact["label"] not in skip]
    if _genres(metadata):
        rows.append(("Genres", ", ".join(_genres(metadata))))
    description = ""
    if metadata.get("description"):
        source = metadata.get("description_source") or {}
        credit = ""
        if source.get("name"):
            license_part = (f' under <a href="{_e(source.get("license_url"))}" rel="noopener license">{_e(source["license"])}</a>'
                            if source.get("license_url") else "")
            credit = (f'<p class="title-credit">Description from <a href="{_e(source.get("url"))}" rel="noopener">{_e(source["name"])}</a>'
                      f'{license_part}.</p>')
        more = (f' <a class="title-readmore" href="{_e(source.get("url"))}" rel="noopener">Read more on {_e(source["name"])} ↗</a>'
                if source.get("url") and source.get("name") else "")
        description = f'<p>{_e(_lead_sentences(metadata["description"]))}{more}</p>{credit}'
    links = summary.get("credit_links") or {}
    facts = "".join(f"<div><dt>{_e(label)}</dt><dd>{_fact_value_html(group.kind, label, value, links)}</dd></div>"
                    for label, value in rows if value)
    # Wikipedia's first sentence already says what the title is; the overview fills in when there is none.
    overview = "" if description else _overview(group, summary, metadata)[1]
    if not description and not facts and not overview:
        return ""
    overview_html = f'<p class="title-overview">{overview}</p>' if overview else ""
    text = f'<div class="title-description">{overview_html}{description}</div>' if overview or description else ""
    cast = summary.get("cast_nested") or ""
    if cast:
        # The cast fills the space under a short description, beside the facts card.
        text = f'<div class="title-about__main">{text}{cast}</div>'
    facts_html = f'<dl class="title-facts">{facts}</dl>' if facts else ""
    # Without a cast to sit beside it, a long facts card left an empty column under a short
    # description; then the facts go under the text as a grid instead.
    layout = "" if cast else " title-about--flat"
    return (f'<section class="title-section title-about{layout}" aria-labelledby="about-title"><h2 id="about-title">About {_e(group.title)}</h2>'
            f'{text}{facts_html}</section>')


def _fact_value_html(kind: str, label: str, value, links: dict) -> str:
    """A fact's value, with each credited name that has a people or studio page linked to it."""
    from ..people_pages import FACT_ROLES, LIBRARY_ROLES, split_names
    role = (FACT_ROLES.get(kind) or {}).get(label, (None, None))[1]
    if role is None and label == CREATOR_LABEL.get(kind):
        role = LIBRARY_ROLES.get(kind)
    if not links or role is None:
        return _e(value)
    names = split_names(str(value), role)
    if not any(name in links for name in names):
        return _e(value)
    return ", ".join(f'<a href="{_e(links[name])}">{_e(name)}</a>' if name in links else _e(name) for name in names)


def _where_chip(provider: dict, rel: str = "noopener nofollow", offers: tuple = ()) -> str:
    logo = (f'<img src="{_e(provider["logo"])}" alt="" width="28" height="28" loading="lazy">'
            if provider.get("logo") else f'<span class="title-where__mono" aria-hidden="true">{_e(provider["name"][:1].upper())}</span>')
    tags = ('<span class="title-where__offers">' + "".join(f"<small>{_e(offer)}</small>" for offer in offers) + "</span>"
            if offers else "")
    inner = f'{logo}<span class="title-where__label"><span class="title-where__name">{_e(provider["name"])}</span>{tags}</span>'
    if provider.get("url"):
        return f'<li><a class="title-where__provider" href="{_e(provider["url"])}" target="_blank" rel="{rel}">{inner}</a></li>'
    return f'<li><span class="title-where__provider">{inner}</span></li>'


MERGED_OFFERS = ("Rent", "Buy")


def _where_groups(groups: list) -> list[tuple[str, list[tuple[dict, tuple]]]]:
    """The provider groups as the section lists them: (heading, [(provider, offers)]).

    TMDB lists most stores twice, under Rent and again under Buy. Those two groups become
    one "Rent or buy" list with each store once and what it offers beside its name, which
    halves the list for most films without dropping anything.
    """
    labels = [entry["label"] for entry in groups]
    if not all(label in labels for label in MERGED_OFFERS):
        return [(entry["label"], [(provider, ()) for provider in entry["providers"]]) for entry in groups]
    merged: dict[str, tuple[dict, list]] = {}
    for entry in groups:
        if entry["label"] in MERGED_OFFERS:
            for provider in entry["providers"]:
                merged.setdefault(provider["name"].casefold(), (provider, []))[1].append(entry["label"])
    shown, placed = [], False
    for entry in groups:
        if entry["label"] not in MERGED_OFFERS:
            shown.append((entry["label"], [(provider, ()) for provider in entry["providers"]]))
        elif not placed:
            shown.append(("Rent or buy", [(provider, tuple(offers)) for provider, offers in merged.values()]))
            placed = True
    return shown


def _where_html(group, summary: dict) -> str:
    """Services that stream, sell, lend or first aired the title, with the credits the data needs.

    Amazon links (when the Associates tag is set) and search links on other services are
    added here at render time; they are never cached as if we had checked them.
    """
    where = summary.get("where") or {}
    creator = summary.get("creator") or ""
    buy = affiliate.links_for(group.kind, group.title, creator)
    lookups = where_to_watch.searches(group.kind, group.title, creator)
    if not where.get("groups") and not buy and not lookups:
        return ""
    rows = []
    for label, providers in _where_groups(where.get("groups") or []):
        chips = "".join(_where_chip(provider, offers=offers) for provider, offers in providers)
        rows.append(f'<div class="title-where__group"><h3>{_e(label)}</h3><ul>{chips}</ul></div>')
    if buy:
        chips = "".join(_where_chip({"name": link["merchant"], "url": link["url"]}, "sponsored noopener") for link in buy)
        rows.append(f'<div class="title-where__group title-where__group--buy"><h3>Buy a copy</h3><ul>{chips}</ul></div>')
    heading = where_to_watch.heading(group.kind, group.title)
    searches = ""
    if lookups:
        links = "".join(f'<li><a href="{_e(link["url"])}" target="_blank" rel="noopener nofollow">{_e(link["name"])} ↗</a></li>'
                        for link in lookups)
        searches = (f'<div class="title-where__search"><h3>Search other services</h3><ul>{links}</ul>'
                    f'<p class="title-where__note">These open a search on each site, so check the result is the right one.</p></div>')
    notes = []
    if where.get("region"):
        checked = _pretty_date(where.get("fetched")) or where.get("fetched") or ""
        notes.append(f'<p class="title-where__note">Showing {_e(where["region"])} availability, checked {_e(checked)}. Services change their catalogues often.</p>')
    checked = ""
    if not where.get("region") and where.get("groups") and where.get("fetched") and group.kind not in where_to_watch.VIDEO_KINDS:
        checked = f'Checked {_e(_pretty_date(where["fetched"]) or where["fetched"])}. '
    credits = where.get("credits") or []
    if credits:
        named = ", ".join(f'<a href="{_e(c["url"])}" rel="noopener">{_e(c["name"])}</a>' if c.get("url") else _e(c["name"])
                          for c in credits)
        tmdb = " This product uses the TMDB API but is not endorsed or certified by TMDB." if where.get("justwatch") else ""
        notes.append(f'<p class="title-where__note">{checked}Data from {named}.{tmdb}</p>')
    elif checked:
        notes.append(f'<p class="title-where__note">{checked.strip()}</p>')
    if buy:
        notes.append(affiliate.disclosure_html("title-where__note"))
    groups_html = f'<div class="title-where__groups">{"".join(rows)}</div>' if rows else ""
    more = ""
    if group.kind in where_to_watch.VIDEO_KINDS:
        more = (f'<a class="title-where__more" href="{_e(where.get("link") or where_to_watch.justwatch_search(group.title))}" '
                f'target="_blank" rel="noopener nofollow">Compare every service{" on JustWatch" if not where.get("link") else ""} ↗</a>')
    return (f'<section class="title-section title-where" aria-labelledby="where-title"><h2 id="where-title">{_e(heading)}</h2>'
            f'{groups_html}{more}{searches}'
            f'{"".join(notes)}</section>')


def _tracks_html(metadata: dict) -> str:
    tracks = metadata.get("tracks") or []
    if not tracks:
        return ""
    rows = "".join(f'<li><span>{_e(track["name"])}</span><span>{_e(track.get("duration"))}</span></li>' for track in tracks)
    return f'<section class="title-section" aria-labelledby="tracks-title"><h2 id="tracks-title">Track list</h2><ol class="title-tracks">{rows}</ol></section>'

# The first few reviews show open; the rest stay on the page behind "Show more".
REVIEWS_OPEN = 6
REVIEWS_SHOWN = 30


def _review_card_html(review: dict, top: bool = False, viewer_id: Optional[int] = None) -> str:
    rating = f'<span class="title-review__rating">{_e(review["rating"])}/10</span>' if review["rating"] is not None else ""
    author = (f'<a class="title-review__author" href="{_e(review["profile_url"])}">{_e(review["username"])}</a>'
              if review.get("profile_url") else _e(review["username"]))
    helpful = review.get("helpful", 0)
    badge = '<span class="title-review__top">Most helpful</span>' if top and helpful >= 2 else ""
    # Short reviews show in full here; only standalone reviews have a page of their own to link to.
    text = _excerpt(review["review"], 420) if review["search_ready"] else " ".join(review["review"].split())
    read = (f'<a class="title-review__more" href="{_e(review["url"])}">Read the full review <span aria-hidden="true">→</span></a>'
            if review["search_ready"] else "")
    count = _helpful_label(helpful) if helpful else ""
    body = review_spoilers.wrap(review, f'<p>{_e(text)}</p>{read}')
    if viewer_id is not None and review.get("user_id") == viewer_id:
        # The writer's own card: marking it helpful is refused and reporting it makes no sense,
        # so it points at the form further down instead.
        mine = f'<span class="review-helpful__count">{_e(count)}</span>' if count else ""
        footer = (f'<footer class="title-review__actions title-review__actions--mine"><span class="title-review__mine">Your review</span>'
                  f'{mine}<a class="site-btn site-btn--ghost site-btn--sm" href="#write-review">Edit it</a></footer>')
    else:
        footer = (f'<footer class="title-review__actions"><div class="review-helpful" data-review-helpful data-category="{_e(review["category"])}" '
                  f'data-review-id="{_e(review["id"])}"><button type="button" class="site-btn site-btn--ghost site-btn--sm review-helpful__button" '
                  f'aria-pressed="false">👍 Helpful</button><span class="review-helpful__count" aria-live="polite">{_e(count)}</span></div>'
                  f'{_report_html(review)}</footer>')
    return (f'<article class="title-review"><header><strong>{author}{supporters.chip_html(review.get("supporter"))}</strong>{rating}</header>'
            f'{badge}{body}{footer}</article>')


def _helpful_label(count: int) -> str:
    from .reviews import _helpful_label as label
    return label(count)


def _report_html(review: dict) -> str:
    from .reviews import _review_report_html
    return " ".join(_review_report_html(review).split())



def _scorecard_cta(group, signed_in: bool) -> str:
    if signed_in:
        return ('<div class="title-scorecard__cta"><span>Your rating counts toward this score.</span>'
                '<a class="site-btn site-btn--ghost site-btn--sm" href="#write-review">Rate and review it</a></div>')
    return ('<div class="title-scorecard__cta"><span>Rate it in a free library and your score counts here too.</span>'
            '<a class="site-btn site-btn--ghost site-btn--sm" href="/#signup" data-title-signup>Start your free library</a></div>')


def _scorecard_html(group, summary: dict, signed_in: bool) -> str:
    """Everything members think of the title in one card: the score, how the ratings split,
    how many track and finished it, and the verdict in words.

    Until three members rate it there is no score to show (nobody's single rating goes on
    display), so the card says how close it is instead of showing empty numbers.
    """
    verb = VERBS[group.kind]
    members, finished, rated = summary["members"], summary["finished"], summary["rated"]
    average = summary.get("average_rating")
    plural = "s" if members != 1 else ""
    if average is None:
        needed = title_pages.MIN_RATINGS_SHOWN
        tracking = f"{members} member{plural} tracking it so far"
        if finished:
            tracking += f", and {finished} {'has' if finished == 1 else 'have'} {verb} it"
        return (
            f'<div class="title-scorecard title-scorecard--early">'
            f'<div class="title-scorecard__score" style="--score:{round(100 * min(rated, needed) / needed)}">'
            f'<span class="title-scorecard__ring" aria-hidden="true"><strong>{_e(min(rated, needed))}<small>/{needed}</small></strong></span>'
            f'<span class="title-scorecard__label"><b>Member score</b><small>{_e(rated)} of {needed} ratings in</small></span></div>'
            f'<div class="title-scorecard__early"><p><strong>Early days for {_e(group.title)}.</strong> {_e(tracking)}. '
            f'The member score appears once {needed} members rate it, so no one person\'s rating is ever on show.</p>'
            f'{_scorecard_cta(group, signed_in)}</div></div>')
    score = (f'<div class="title-scorecard__score" style="--score:{_e(round(float(average) * 10))}">'
             f'<span class="title-scorecard__ring" aria-hidden="true"><strong>{_e(average)}<small>/10</small></strong></span>'
             f'<span class="title-scorecard__label"><b>Member score</b><small>average member rating, from {_e(rated)} ratings</small>')
    rank = summary.get("chart_rank")
    if rank:
        score += (f'<a class="title-scorecard__rank" href="/titles/{_e(group.kind)}#rank-{_e(rank["rank"])}">'
                  f'#{_e(rank["rank"])} of {_e(rank["of"])} {_e(_plural(group.kind))} <span aria-hidden="true">→</span></a>')
    score += '</span></div>'
    facts = [f'<div><dt>Tracking</dt><dd><b>{_e(members)}</b> member{plural} tracking it</dd></div>']
    if members >= title_pages.INDEX_MIN_MEMBERS:
        share = _percent(finished, members)
        facts.append(f'<div><dt>Finished</dt><dd><b>{share}%</b> of them have {_e(verb)} it'
                     f'<span class="title-scorecard__bar" aria-hidden="true"><span style="--w:{share}%"></span></span></dd></div>')
    if summary.get("recent_members"):
        facts.append(f'<div><dt>Lately</dt><dd><b>{_e(summary["recent_members"])}</b> added it in the last {title_pages.RECENT_DAYS} days</dd></div>')
    spread = _spread_html(group, summary)
    spread_html = f'<div class="title-scorecard__spread">{spread}</div>' if spread else ""
    return (f'<div class="title-scorecard{" title-scorecard--spread" if spread else ""}">{score}{spread_html}'
            f'<dl class="title-scorecard__facts">{"".join(facts)}</dl>'
            f'<div class="title-scorecard__foot">{_verdict_html(group, summary)}{_scorecard_cta(group, signed_in)}</div></div>')


def _community_html(group, summary: dict, signed_in: bool = False, viewer_id: Optional[int] = None) -> str:
    cards = [_review_card_html(review, top=index == 0, viewer_id=viewer_id)
             for index, review in enumerate(summary["reviews"][:REVIEWS_SHOWN])]
    if cards:
        reviews = f'<div class="title-reviews">{"".join(cards[:REVIEWS_OPEN])}</div>'
        more = len(cards) - REVIEWS_OPEN
        if more > 0:
            reviews += (f'<details class="title-reviews-more"><summary>Show {more} more review{"s" if more != 1 else ""}</summary>'
                        f'<div class="title-reviews">{"".join(cards[REVIEWS_OPEN:])}</div></details>')
        reviews = f'<h3 class="title-subhead">Member reviews</h3>{reviews}'
    else:
        # No written reviews yet: the review prompt further down asks for the first one,
        # so this section stays about the numbers instead of opening on an empty state.
        reviews = ""
    return (f'<section class="title-section title-community" aria-labelledby="community-title"><h2 id="community-title">On OmniTrackr</h2>'
            f'{_scorecard_html(group, summary, signed_in)}{reviews}</section>')


def _rank_html(group, summary: dict) -> str:
    badges = ""
    rank = summary.get("chart_rank")
    if rank:
        badges += (f'<a class="title-rank" href="/titles/{_e(group.kind)}#rank-{_e(rank["rank"])}">'
                   f'<strong>#{_e(rank["rank"])}</strong> highest-rated {_e(_singular(group.kind))} on OmniTrackr '
                   f'<span aria-hidden="true">→</span></a>')
    hot = summary.get("trending_rank")
    if hot:
        badges += (f'<a class="title-rank title-rank--trending" href="/trending/{_e(group.kind)}#rank-{_e(hot["rank"])}">'
                   f'<strong>#{_e(hot["rank"])}</strong> trending {_e(_singular(group.kind))} this week '
                   f'<span aria-hidden="true">→</span></a>')
    return badges


def _spread_html(group, summary: dict) -> str:
    """How member ratings split across bands (only once enough members have rated)."""
    spread = summary.get("spread")
    if not spread:
        return ""
    rows = "".join(
        f'<li><span class="title-spread__label">{_e(band["label"])}</span>'
        f'<span class="title-spread__bar"><span style="--w:{max(band["percent"], 1 if band["count"] else 0)}%"></span></span>'
        f'<span class="title-spread__value">{_e(band["percent"])}%</span></li>' for band in spread)
    return (f'<h3 class="title-subhead" id="spread-title">How members rate {_e(group.title)}</h3>'
            f'<ul class="title-spread" aria-labelledby="spread-title">{rows}</ul>'
            f'<p class="title-spread__note">From {_e(summary["rated"])} member ratings out of 10, one per member. '
            f'<a href="/titles/{_e(group.kind)}">See the {_e(_plural(group.kind))} chart</a>.</p>')


def _percent(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def _verdict_html(group, summary: dict) -> str:
    """A few plain sentences drawn from member data: what OmniTrackr members make of this title."""
    title, verb = group.title, VERBS[group.kind]
    sentences = []
    if summary.get("average_rating") is not None:
        line = f"Members rate {title} {summary['average_rating']}/10 on average across {summary['rated']} ratings"
        spread = summary.get("spread")
        if spread:
            high = sum(band["count"] for band in spread if band["label"] in ("9 to 10", "8 to 8.9"))
            line += f", and {_percent(high, summary['rated'])}% of them gave it 8 or more"
        sentences.append(line + ".")
        rank = summary.get("chart_rank")
        if rank:
            sentences.append(f"That makes it the #{rank['rank']} highest-rated {_singular(group.kind)} on OmniTrackr "
                             f"out of {rank['of']} on the chart.")
    members, finished = summary["members"], summary["finished"]
    if members >= title_pages.INDEX_MIN_MEMBERS:
        rest = members - finished
        line = f"{finished} of the {members} members tracking it have {verb} it ({_percent(finished, members)}%)"
        sentences.append(line + (f"; the other {rest} {'has' if rest == 1 else 'have'} it on their list." if rest else "."))
    if summary.get("recent_members"):
        sentences.append(f"{summary['recent_members']} members added it to their library in the last "
                         f"{title_pages.RECENT_DAYS} days.")
    written = len(summary["reviews"])
    if written:
        sentences.append(f"{written} member{'s have' if written != 1 else ' has'} shared a public review below.")
    if len(sentences) < 2:
        return ""
    return (f'<div class="title-verdict"><p class="title-verdict__label">The member verdict</p>'
            f'<p>{_e(" ".join(sentences))}</p></div>')


def _by_creator_html(group, summary: dict) -> str:
    items = summary.get("by_creator") or []
    creator = summary.get("creator")
    if not items or not creator:
        return ""
    link = (summary.get("credit_links") or {}).get(creator)
    more = (f'<a href="{_e(link)}">Every {_e(creator)} title, ranked <span aria-hidden="true">→</span></a>' if link else "")
    return (f'<section class="title-section" aria-labelledby="creator-title"><div class="title-section__head">'
            f'<h2 id="creator-title">More from {_e(creator)}</h2>{more}</div>'
            f'{_rail(_related_cards(items))}</section>')


def _section_nav(sections: list[tuple[str, str, str]]) -> str:
    """Jump links to the sections this page actually has."""
    links = "".join(f'<a href="#{_e(anchor)}">{_e(label)}</a>' for html, anchor, label in sections if html)
    if links.count("<a ") < 3:
        return ""
    return f'<nav class="title-tabs__inner" aria-label="On this page">{links}</nav>'


def _write_review_html(group, summary: dict, signed_in: bool, take=None, viewer_id: Optional[int] = None) -> str:
    """The prompt (and, for members, the form) that turns a visitor into the next reviewer.

    When nobody has started a discussion yet, the empty discussions box folds into this
    panel as a second way in, instead of a second empty section further down.
    """
    verb = VERBS[group.kind]
    first = not summary["reviews"]
    heading = f"Be the first to review {group.title}" if first else f"Add your review of {group.title}"
    if viewer_id is not None and any(review.get("user_id") == viewer_id for review in summary["reviews"]):
        heading = f"Edit your review of {group.title}"
    asked = ""
    if take:
        heading = f"Share your take on {group.title}"
        asked = (f'<p class="title-write__asked"><strong>{_e(take[1].username)}</strong> asked what you thought of '
                 f'{_e(group.title)}. Your review appears on this page, and they get a note when it does.</p>')
    lead = (f"Have you {verb} it? A few honest sentences help the next person decide. "
            "Reviews of a few sentences (about 50 words) get their own page and can show up in search.")
    slug = group.path.rsplit("/", 1)[1]
    if signed_in:
        take_attr = f' data-take="{_e(take[0].token)}"' if take else ""
        action = (
            f'<form class="title-write__form" data-title-review data-title-kind="{_e(group.kind)}" data-title-slug="{_e(slug)}"'
            f'{take_attr} novalidate>'
            '<label class="title-write__label" for="titleReviewText">Your review</label>'
            f'<textarea id="titleReviewText" name="review" rows="6" maxlength="{text_limits.REVIEW_MAX}" required '
            f'placeholder="What stayed with you? Who would you recommend it to?"></textarea>'
            '<p class="title-write__meter" id="titleReviewMeter" aria-live="polite"></p>'
            '<div class="title-write__row">'
            '<label class="title-write__rating" for="titleReviewRating"><span>Rating <small>(optional, out of 10)</small></span>'
            '<input id="titleReviewRating" name="rating" type="number" min="0" max="10" step="0.1" inputmode="decimal"></label>'
            '<label class="title-write__public"><input id="titleReviewPublic" name="public" type="checkbox" checked> Show it on this page</label>'
            '<label class="title-write__public"><input id="titleReviewSpoilers" name="spoilers" type="checkbox"> Contains spoilers</label>'
            '</div>'
            '<p class="title-write__note">Saving adds the title to your library if it isn\'t there yet. You can edit or hide the review any time.</p>'
            '<button type="submit" class="site-btn site-btn--primary">Save review</button>'
            '<p class="title-write__status" role="status" aria-live="polite"></p></form>'
        )
    else:
        from urllib.parse import quote
        query = f"?take={take[0].token}" if take else ""
        signin = "/?next=" + quote(f"{group.path}{query}#write-review", safe="") + "#landing-auth"
        action = (f'<div class="title-write__actions"><a class="site-btn site-btn--primary" rel="nofollow" href="{_e(signin)}">Sign in to write a review</a>'
                  '<a class="site-btn site-btn--ghost" href="/#signup">Create a free account</a></div>'
                  '<p class="title-write__note">Free, and your library stays private unless you choose to share a review.</p>')
    talk = ""
    board = summary.get("empty_board")
    if board:
        from .. import discussion_hub
        starters = "".join(f'<li><a href="{_e(board)}?opener={index}#start">{_e(item["subject"])}</a></li>'
                           for index, item in enumerate(discussion_hub.openers(group.kind, group.title)[:3]))
        talk = (f'<div class="title-write__talk" id="discussions-title"><h3>Or start a discussion</h3>'
                f'<p>Nobody has started a discussion about {_e(group.title)} yet. Ask a question, share a theory, '
                'or pick a scene to talk about. Members who track it hear when you do.</p>'
                f'<ul class="disc-starter-links">{starters}</ul>'
                f'<a class="site-btn site-btn--ghost" href="{_e(board)}#start">Start a discussion</a></div>')
    return (f'<section class="title-section title-write{" title-write--talk" if talk else ""}" id="write-review" '
            f'aria-labelledby="write-review-title"><div class="title-write__review">'
            f'<h2 id="write-review-title">{_e(heading)}</h2>{asked}<p class="title-write__lead">{_e(lead)}</p>{action}</div>'
            f'{talk}</section>')


# ---------------------------------------------------------------- overview and quick answers

KIND_NOUNS = {"movie": "movie", "tv": "TV series", "anime": "anime series", "game": "video game", "album": "album",
              "book": "book", "manga": "manga series", "podcast": "podcast", "audiobook": "audiobook"}
# Book subjects from Open Library read like library shelf marks, not genres.
OVERVIEW_GENRE_KINDS = ("movie", "tv", "anime", "game", "album", "manga", "podcast")


def _facts(metadata: dict) -> dict:
    return {fact["label"]: str(fact["value"]) for fact in metadata.get("facts") or [] if fact.get("value")}


def _join(parts: list[str]) -> str:
    parts = [part for part in parts if part]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _names(kind: str, label: str, value: str, links: dict, limit: int = 3) -> tuple[str, str]:
    """(text, html) for the people or companies in a fact, linked where they have a page."""
    from ..people_pages import FACT_ROLES, LIBRARY_ROLES, split_names
    role = (FACT_ROLES.get(kind) or {}).get(label, (None, None))[1]
    if role is None and label == CREATOR_LABEL.get(kind):
        role = LIBRARY_ROLES.get(kind)
    names = (split_names(value, role) if role else [value])[:limit] or [value]
    html = [f'<a href="{_e(links[name])}">{_e(name)}</a>' if name in (links or {}) else _e(name) for name in names]
    return _join(names), _join(html)


def _genre_word(kind: str, metadata: dict) -> str:
    if kind not in OVERVIEW_GENRE_KINDS:
        return ""
    for genre in _genres(metadata):
        if len(genre) <= 24 and genre.casefold() not in ("anime", "music", "podcasts", "video game"):
            # "Science fiction", but keep "RPG" and "K-pop" as written.
            return genre if any(ch.isupper() for ch in genre[1:]) else genre.lower()
    return ""


def _article(word: str) -> str:
    first = word.split(" ", 1)[0]
    if first[:1] == "8" or first[:2] in ("11", "18"):
        return "an"  # an 1890s, an 8
    if first.isupper() and len(first) > 1:
        return "an" if first[:1] in "AEFHILMNORSX" else "a"  # an RPG, a TV series
    return "an" if first[:1].lower() in "aeiou" else "a"


def _year_of(value) -> Optional[str]:
    text = str(value or "")
    return text[:4] if len(text) >= 4 and text[:4].isdigit() else None


def _overview(group, summary: dict, metadata: dict) -> tuple[str, str]:
    """One or two plain sentences saying what the title is, written from its facts. ("", "") if too little is known."""
    kind, title = group.kind, group.title
    facts, links = _facts(metadata), summary.get("credit_links") or {}
    year = _year_of(metadata.get("release_date")) or (str(group.year) if group.year else "")
    words = " ".join(filter(None, [year, _genre_word(kind, metadata), KIND_NOUNS[kind]]))
    credit_text = credit_html = ""
    creator = summary.get("creator")
    credit_fact = {"movie": ("Director", "directed by"), "tv": ("Created by", "created by"), "anime": ("Studio", "animated by"),
                   "game": ("Developer", "developed by"), "album": ("Artist", "by"), "book": ("Author", "by"),
                   "manga": ("Author", "by"), "podcast": ("Presented by", "hosted by"), "audiobook": ("Author", "by")}[kind]
    value = facts.get(credit_fact[0]) or (facts.get("Host") if kind == "podcast" else None) or (
        creator if kind in CREATOR_LABEL else None)
    if value:
        text, html = _names(kind, credit_fact[0] if credit_fact[0] in facts else CREATOR_LABEL.get(kind, ""), value, links, 2)
        credit_text, credit_html = f" {credit_fact[1]} {text}", f" {credit_fact[1]} {html}"
    cast_text = cast_html = ""
    if facts.get("Starring") and kind in ("movie", "tv"):
        text, html = _names(kind, "Starring", facts["Starring"], links, 3)
        joiner = " and starring " if credit_text else " starring "
        cast_text, cast_html = joiner + text, joiner + html
    if not (year or credit_text or cast_text):
        return "", ""
    lead = f"{title} is {_article(words)} {words}"
    sentences_text, sentences_html = [lead + credit_text + cast_text + "."], [_e(lead) + credit_html + cast_html + "."]
    if kind in ("tv", "anime"):
        network = facts.get("Original network") or facts.get("Network")
        start, end = _year_of(metadata.get("release_date")), _year_of(metadata.get("end_date"))
        on = f" on {network}" if network else ""
        if start and end and end != start:
            line = f"It ran{on} from {start} to {end}."
        elif start and (facts.get("Status") or "").casefold() in ("running", "currently airing", "returning series"):
            line = f"It has been running{on} since {start}."
        else:
            line = ""
        if line:
            sentences_text.append(line)
            sentences_html.append(_e(line))
    elif kind == "game" and facts.get("Publisher") and facts.get("Publisher") != facts.get("Developer"):
        text, html = _names(kind, "Publisher", facts["Publisher"], links, 2)
        sentences_text.append(f"It was published by {text}.")
        sentences_html.append(f"It was published by {html}.")
    return " ".join(sentences_text), " ".join(sentences_html)


def _minutes_phrase(value: str) -> Optional[str]:
    match = re.match(r"^(\d{1,4}) min", value or "")
    if not match:
        return None
    minutes = int(match.group(1))
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{minutes} minutes"
    clock = f"{hours} hour{'s' if hours != 1 else ''}" + (f" {rest} minute{'s' if rest != 1 else ''}" if rest else "")
    return f"{minutes} minutes ({clock})"


def _binge_link(group, guide_only: bool = False) -> str:
    """A link that opens the binge calculator on this title, or its own guide when one is written."""
    from urllib.parse import urlencode
    from .. import binge_calculator
    slug = binge_calculator.for_title(group.kind, group.title, group.year)
    if slug:
        return (f' There is a <a href="{binge_calculator.path(slug)}">part-by-part breakdown and planner</a> '
                'for it in the binge calculator.')
    if guide_only:
        return ""
    query = urlencode({"lookup": group.kind, "title": group.title, **({"year": group.year} if group.year else {})})
    # nofollow: every title page links here with its own query, and each one is just the
    # calculator hub (canonical /binge-calculator) with a different title filled in.
    return (f' <a href="{binge_calculator.BASE_PATH}?{_e(query)}" rel="nofollow">Work out when you would finish</a> '
            'in the binge calculator.')


def _length_answer(group, metadata: dict) -> tuple[str, str, str]:
    """(question, text, html) about how long the title takes, or empty strings."""
    kind, title, facts = group.kind, group.title, _facts(metadata)
    if kind in ("movie", "album") and _minutes_phrase(facts.get("Running time") or facts.get("Length") or ""):
        length = _minutes_phrase(facts.get("Running time") or facts.get("Length"))
        tracks = f" across {facts['Tracks']} tracks" if kind == "album" and facts.get("Tracks") else ""
        text = f"{title} runs {length}{tracks}."
        return f"How long is {title}?", text, _e(text) + (_binge_link(group, guide_only=True) if kind == "movie" else "")
    if kind in ("tv", "anime"):
        parts = []
        if facts.get("Seasons", "").isdigit():
            parts.append(f"{facts['Seasons']} season{'s' if facts['Seasons'] != '1' else ''}")
        if facts.get("Episodes", "").isdigit():
            parts.append(f"{facts['Episodes']} episode{'s' if facts['Episodes'] != '1' else ''}")
        if not parts:
            return "", "", ""
        each = facts.get("Episode length", "")
        each = each.removesuffix(".").removesuffix(" per ep").strip()
        text = f"{title} has {_join(parts)}" + (f", about {each} each" if each else "") + "."
        html = _e(text) + _binge_link(group)
        return f"How many episodes does {title} have?", text, html
    if kind == "game" and facts.get("Average playtime"):
        text = f"Players spend about {facts['Average playtime']} on {title} on average, according to RAWG."
        return f"How long does it take to beat {title}?", text, _e(text)
    if kind in ("book", "audiobook") and facts.get("Pages", "").isdigit():
        text = f"{title} is about {facts['Pages']} pages long in print."
        return f"How long is {title}?", text, _e(text) + (_binge_link(group) if kind == "book" else "")
    if kind == "manga" and (facts.get("Volumes") or facts.get("Chapters")):
        parts = [f"{facts[label]} {label.lower()}" for label in ("Volumes", "Chapters") if facts.get(label)]
        text = f"{title} runs {_join(parts)}" + (f" and is {facts['Status'].lower()}" if facts.get("Status") else "") + "."
        return f"How many volumes does {title} have?", text, _e(text)
    return "", "", ""


def _where_answer(group, summary: dict) -> tuple[str, str, str]:
    where = summary.get("where") or {}
    groups = where.get("groups") or []
    if not groups:
        return "", "", ""
    title = group.title
    lines = []
    for entry in groups[:3]:
        names = [provider["name"] for provider in entry["providers"][:4]]
        label = entry["label"]
        if label in ("Stream", "Official streams", "Made for"):
            lines.append(f"stream it on {_join(names)}")
        elif label in ("Free", "Free with ads"):
            lines.append(f"watch it free{' with ads' if label == 'Free with ads' else ''} on {_join(names)}")
        elif label == "Rent":
            lines.append(f"rent it from {_join(names)}")
        elif label == "Buy":
            lines.append(f"buy it from {_join(names)}")
        elif label == "Buy or play on":
            lines.append(f"get it on {_join(names)}")
        elif label == "Originally aired on":
            lines.append(f"find it on {_join(names)}, where it first aired")
        elif label == "Listen on":
            lines.append(f"listen on {_join(names)}")
        elif label == "Listen free on":
            lines.append(f"listen free on {_join(names)}")
        elif label == "Any podcast app":
            lines.append("add its RSS feed to any podcast app")
        elif label == "Buy or listen on":
            lines.append(f"get it on {_join(names)}")
        elif label == "Read free":
            lines.append(f"read it free on {_join(names)}")
        elif label == "Borrow free":
            lines.append(f"borrow it free from {_join(names)}")
        elif label == "Read officially on":
            lines.append(f"read it officially on {_join(names)}")
    if not lines:
        return "", "", ""
    region = f" in the {where['region']}" if where.get("region") == "US" else (f" in {where['region']}" if where.get("region") else "")
    text = f"You can {_join(lines)}{region}."
    text = text[:1].upper() + text[1:]
    if where.get("fetched"):
        text += f" Checked {_pretty_date(where['fetched'])}."
    verb = where_to_watch.verb(group.kind) + (" to" if group.kind in where_to_watch.LISTEN_KINDS else "")
    return f"Where can I {verb} {title}?", text, _e(text) + ' <a href="#where-title">See every option</a>.'


def _worth_answer(group, summary: dict) -> tuple[str, str, str]:
    average = summary.get("average_rating")
    if average is None:
        return "", "", ""
    title, verb = group.title, VERBS[group.kind]
    text = f"OmniTrackr members rate {title} {average} out of 10 on average, from {summary['rated']} ratings"
    spread = summary.get("spread")
    if spread:
        high = sum(band["count"] for band in spread if band["label"] in ("9 to 10", "8 to 8.9"))
        text += f"; {_percent(high, summary['rated'])}% gave it 8 or more"
    text += "."
    members, finished = summary["members"], summary["finished"]
    if members >= title_pages.INDEX_MIN_MEMBERS:
        text += f" {finished} of the {members} members tracking it have {verb} it."
    html = _e(text)
    if summary["reviews"]:
        count = len(summary["reviews"])
        html += f' <a href="#community-title">Read {count} member review{"s" if count != 1 else ""}</a>.'
    question = {"game": f"Is {title} worth playing?", "album": f"Is {title} worth a listen?", "podcast": f"Is {title} worth a listen?",
                "audiobook": f"Is {title} worth a listen?", "book": f"Is {title} worth reading?",
                "manga": f"Is {title} worth reading?"}.get(group.kind, f"Is {title} worth watching?")
    return question, text, html


def _next_answer(group, summary: dict) -> tuple[str, str, str]:
    from .. import if_you_liked
    title, verb = group.title, {"game": "play", "album": "listen to", "podcast": "listen to", "audiobook": "listen to",
                                "book": "read", "manga": "read"}.get(group.kind, "watch")
    picks = [item for item in (summary.get("related") or [])[:3]] or [item for item in (summary.get("similar") or [])[:3]]
    guide_slug = if_you_liked.for_title(group.kind, group.title)
    if not picks and guide_slug is None:
        return "", "", ""
    text_parts, html_parts = [], []
    if picks:
        lead = ("Members who track it also track " if summary.get("related") else "Titles that share its genres include ")
        text_parts.append(lead + _join([item["title"] for item in picks]) + ".")
        html_parts.append(_e(lead) + _join([f'<a href="{_e(item["url"])}">{_e(item["title"])}</a>' for item in picks]) + ".")
    if guide_slug is not None:
        guide = if_you_liked.guide(guide_slug)
        line = f"Our If you liked {guide['anchor']['title']} guide has {len(guide['picks'])} picks across formats."
        text_parts.append(line)
        html_parts.append(f'Our <a href="{_e(if_you_liked.path(guide_slug))}">If you liked {_e(guide["anchor"]["title"])}</a> '
                          f'guide has {len(guide["picks"])} picks across formats.')
    return f"What should I {verb} after {title}?", " ".join(text_parts), " ".join(html_parts)


def _order_answer(group) -> tuple[str, str, str]:
    from .. import in_order
    found = in_order.for_title(group.kind, group.title, getattr(group, "year", None))
    if not found:
        return "", "", ""
    slug, item = found[0]
    guide = in_order.guide(slug)
    first = guide["orders"][0]
    if item["id"] not in first["ids"]:
        return "", "", ""
    position = first["ids"].index(item["id"]) + 1
    text = f"{group.title} is number {position} of {len(first['ids'])} in the order we recommend for {guide['name']}."
    html = (_e(text) + f' <a href="{_e(in_order.path(slug))}#{_e(in_order.anchor_id(item))}">See the full order</a>.')
    return f"Where does {group.title} fit in the {guide['name']} order?", text, html


def _essential_answer(group) -> tuple[str, str, str]:
    """For a title on one of the Essential 100 lists: where it sits there, and why it made it."""
    from .. import essentials
    try:
        item = essentials.for_title(group.kind, group.title, getattr(group, "year", None))
    except Exception:
        return "", "", ""
    if item is None:
        return "", "", ""
    data = essentials.get(item["format"])
    reason = essentials.first_sentence(item["why"])
    # The lists run in date order, so the number is a place on the list, not a rank.
    text = (f"Yes. {group.title} is on OmniTrackr's list of the essential 100 {data['noun']}, number {item['number']} "
            f"of 100 in date order. {reason}")
    html = (_e(text) + f' <a href="{_e(essentials.anchor_url(item))}">See it on the list</a>.')
    return f"Is {group.title} one of the essential {data['noun']}?", text, html


def _when_answer(group, metadata: dict) -> tuple[str, str, str]:
    release = _pretty_date(metadata.get("release_date"))
    if not release:
        return "", "", ""
    verb = {"tv": "premiere", "anime": "premiere", "book": "come out", "manga": "start"}.get(group.kind, "come out")
    text = f"{group.title} first came out on {release}." if len(metadata["release_date"]) >= 10 else f"{group.title} first came out in {release}."
    if group.kind in ("tv", "anime"):
        text = text.replace("first came out", "premiered")
        if metadata.get("end_date"):
            text += f" Its last episode aired {'on' if len(metadata['end_date']) >= 10 else 'in'} {_pretty_date(metadata['end_date'])}."
    if group.kind == "manga":
        text = text.replace("first came out", "started")
    return f"When did {group.title} {verb}?", text, _e(text)


FAQ_MIN = 3


def _faq(group, summary: dict, metadata: dict) -> list[tuple[str, str, str]]:
    """Questions people search about a title, answered from its facts and member data. Empty unless there are a few."""
    answers = [_where_answer(group, summary), _length_answer(group, metadata), _worth_answer(group, summary),
               _when_answer(group, metadata), _order_answer(group), _essential_answer(group), _next_answer(group, summary)]
    answers = [answer for answer in answers if answer[0] and answer[1]]
    return answers if len(answers) >= FAQ_MIN else []


FAQ_OPEN = 2


def _faq_html(group, faq: list) -> str:
    """Quick answers as a list that folds: the first couple open, the rest a tap away.

    The answers stay in the page either way (and in the FAQPage data), so search engines
    and screen readers get all of them; the fold only keeps the page short on phones.
    """
    if not faq:
        return ""
    items = "".join(f'<details class="title-faq__item"{" open" if index < FAQ_OPEN else ""}><summary><h3>{_e(question)}</h3></summary>'
                    f'<p>{html}</p></details>' for index, (question, _, html) in enumerate(faq))
    return (f'<section class="title-section title-faq" aria-labelledby="faq-title"><h2 id="faq-title">{_e(group.title)}: quick answers</h2>'
            f'<div class="title-faq__list">{items}</div></section>')


def _similar_html(group, summary: dict) -> str:
    items = summary.get("similar") or []
    if not items:
        return ""
    cards = ""
    for item in items:
        art = (f'<img src="{_e(item["image"])}" alt="" loading="lazy">' if item.get("image")
               else _mini_cover(item["title"]))
        year = f' · {item["year"]}' if item.get("year") else ""
        cards += (f'<a class="title-related" href="{_e(item["url"])}" data-kind="{_e(group.kind)}"><span class="title-related__art">{art}</span>'
                  f'<strong>{_e(item["title"])}</strong><small>{_e(", ".join(item["shared"][:3]))}{_e(year)}</small></a>')
    return (f'<section class="title-section" aria-labelledby="similar-title"><div class="title-section__head">'
            f'<h2 id="similar-title">{_e(KIND_PLURALS[group.kind])} like {_e(group.title)}</h2>'
            f'<a href="/titles/{_e(group.kind)}">Top-rated {_e(_plural(group.kind))} <span aria-hidden="true">→</span></a></div>'
            f'<p class="title-section__lead">Matched on shared genres among the {_e(_plural(group.kind))} OmniTrackr members track.</p>'
            f'{_rail(cards)}</section>')


def _collections_html(summary: dict) -> str:
    if not summary["collections"]:
        return ""
    cards = "".join(f'<a class="title-collection" href="{_e(c["url"])}"><strong>{_e(c["name"])}</strong>'
                    f'<span>{_e(_excerpt(c["description"], 140))}</span></a>' for c in summary["collections"])
    return f'<section class="title-section" aria-labelledby="collections-title"><h2 id="collections-title">In public collections</h2><div class="title-collections">{cards}</div></section>'


def _cover_html(group, kind_label: str, creator: Optional[str]) -> str:
    """A stand-in cover for titles with no art: the name set like a cover in the format's colour.

    The hero used to show one big letter in an empty box here, which looked like a broken image.
    """
    by = f'<span class="title-cover__by">{_e(creator)}</span>' if creator else ""
    return (f'<div class="title-hero__poster title-hero__poster--empty title-cover" style="--cover-hue:{_hue(group.title)}" aria-hidden="true">'
            f'<span class="title-cover__kind">{_e(kind_label)}</span><strong class="title-cover__name">{_e(group.title)}</strong>{by}</div>')


def _mini_cover(title: str) -> str:
    return f'<span class="title-cover title-cover--mini" style="--cover-hue:{_hue(title)}"><b>{_e(title)}</b></span>'


def _rail(cards: str) -> str:
    """A row of posters that scrolls sideways; title-page.js adds the arrow buttons on wide screens."""
    return f'<div class="title-rail" data-title-rail><div class="title-related-grid">{cards}</div></div>'


def _related_cards(items: list) -> str:
    cards = ""
    for item in items:
        art = (f'<img src="{_e(item["image"])}" alt="" loading="lazy">' if item.get("image")
               else _mini_cover(item["title"]))
        year = f' · {item["year"]}' if item.get("year") else ""
        cards += (f'<a class="title-related" href="{_e(item["url"])}" data-kind="{_e(item.get("kind") or "")}"><span class="title-related__art">{art}</span>'
                  f'<strong>{_e(item["title"])}</strong><small>{_e(item["label"])}{_e(year)}</small></a>')
    return cards


def _related_html(summary: dict) -> str:
    if not summary["related"]:
        return ""
    cards = _related_cards(summary["related"])
    return f'<section class="title-section" aria-labelledby="related-title"><h2 id="related-title">Members who track this also track</h2>{_rail(cards)}</section>'


def _if_you_liked_html(group) -> str:
    """A link to the hand-written "If you liked" guide about this title, when one exists."""
    from .. import if_you_liked
    slug = if_you_liked.for_title(group.kind, group.title)
    if slug is None:
        return ""
    guide = if_you_liked.guide(slug)
    names = ", ".join(item["title"] for item in guide["picks"][:3])
    return (f'<section class="title-section title-liked" aria-labelledby="liked-title"><h2 id="liked-title">Loved it? Here is what to try next</h2>'
            f'<p>Our guide picks {len(guide["picks"])} titles that share what made {_e(guide["anchor"]["title"])} work, '
            f'across formats, including {_e(names)}.</p>'
            f'<a class="site-btn site-btn--ghost" href="{_e(if_you_liked.path(slug))}">If you liked {_e(guide["anchor"]["title"])} →</a></section>')


def _in_order_html(group) -> str:
    """Where this title sits in the "In order" guides that include it."""
    from .. import in_order
    found = in_order.for_title(group.kind, group.title, getattr(group, "year", None))
    if not found:
        return ""
    cards = []
    for slug, item in found[:2]:
        guide = in_order.guide(slug)
        first = guide["orders"][0]
        where = (f'#{first["ids"].index(item["id"]) + 1} of {len(first["ids"])} in the order we recommend'
                 if item["id"] in first["ids"] else f'one of {len(guide["entries"])} entries')
        also = "the other orders, what you can skip" if len(guide["orders"]) > 1 else "what you can skip"
        cards.append(f'<p>{_e(group.title)} is {_e(where)} in our {_e(guide["name"])} guide, which also covers '
                     f'{also} and where to start.</p>'
                     f'<a class="site-btn site-btn--ghost" href="{_e(in_order.path(slug))}#{_e(in_order.anchor_id(item))}">'
                     f'{_e(guide["name"])} in order →</a>')
    return (f'<section class="title-section title-in-order" aria-labelledby="in-order-title"><h2 id="in-order-title">Part of a series? Here is the order</h2>'
            f'{"".join(cards)}</section>')


def _guides_html(group) -> str:
    """The written guides that mention this title (guide_links.guides_for_title), other than the
    "If you liked" and "In order" guides the two sections above already point at (Nov 25 2026)."""
    from .. import editorial_index, guide_links, if_you_liked, in_order
    try:
        skip = set()
        liked = if_you_liked.for_title(group.kind, group.title)
        if liked:
            skip.add(if_you_liked.path(liked))
        skip.update(in_order.path(slug) for slug, _ in in_order.for_title(group.kind, group.title, getattr(group, "year", None))[:2])
        found = guide_links.guides_for_title(group.kind, group.title, getattr(group, "year", None), skip=skip)
    except Exception:
        return ""
    if not found:
        return ""
    cards = "".join(
        f'<li class="title-guides__item"><p class="title-guides__section">'
        f'{_e(editorial_index.SECTION_LABELS.get(entry["section"], "Guide"))}</p>'
        f'<a class="title-guides__link" href="{_e(entry["href"])}">{_e(entry["name"])}</a>'
        f'<p class="title-guides__summary">{_e(entry["summary"])}</p></li>'
        for entry in found
    )
    return (f'<section class="title-section title-guides" aria-labelledby="guides-title">'
            f'<h2 id="guides-title">{_e(group.title)} in our guides</h2>'
            f'<p class="title-guides__intro">{_e(group.title)} also comes up in {"these guides" if len(found) > 1 else "this guide"}.</p>'
            f'<ul class="title-guides__list">{cards}</ul></section>')


def _links_html(metadata: dict) -> str:
    links = metadata.get("links") or []
    if not links:
        return ""
    items = "".join(f'<a href="{_e(link["url"])}" target="_blank" rel="noopener">{_e(link["label"])} ↗</a>' for link in links)
    return f'<nav class="title-links" aria-label="Elsewhere">{items}</nav>'


def _sources_html(metadata: dict) -> str:
    sources = metadata.get("sources") or []
    if not sources:
        return ""
    parts = ", ".join(
        f'<a href="{_e(s["url"])}" rel="noopener">{_e(s["name"])}</a>' + (f" ({_e(s['license'])})" if s.get("license") else "")
        for s in sources
    )
    return (f'<p class="title-sources">Title information from {parts}. Scores belong to their publishers; '
            'member data is aggregated from OmniTrackr libraries and never identifies who tracks a title.</p>')


# ---------------------------------------------------------------- cast and crew, join band (Nov 15 2026)

CREW_ROLE_LABELS = {"Director": "Director", "Creator": "Created by", "Writer": "Writer", "Cast": "Cast",
                    "Author": "Author", "Mangaka": "Mangaka", "Host": "Host", "Artist": "Artist"}
CAST_HEADINGS = {"movie": "Cast and crew", "tv": "Cast and crew", "anime": "Who made it", "book": "Who wrote it",
                 "manga": "Who made it", "podcast": "Who hosts it", "album": "Who made it", "game": "Who made it",
                 "audiobook": "Who wrote it"}
CAST_MIN = 3
CAST_MAX = 12


def _initials(name: str) -> str:
    words = [word for word in re.split(r"[\s.-]+", name) if word and word[0].isalnum()]
    if not words:
        return "?"
    return (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper()


def _hue(name: str) -> int:
    """A steady colour per name, so the same person looks the same on every page."""
    return sum(ord(ch) * (index + 1) for index, ch in enumerate(name.casefold())) % 360


def _crew(group, summary: dict, metadata: dict) -> list[tuple[str, str]]:
    """(name, roles) for the people credited on the title, crew first, then cast in billing order."""
    from ..people_pages import PERSON, credits_in, split_names
    found: dict[str, list[str]] = {}
    creator = summary.get("creator")
    credits = credits_in(group.kind, metadata)
    if creator and group.kind in CREATOR_LABEL:
        # "Phil Lord, Christopher Miller" is two people, the same way the credits and the people
        # page links split it, so a pair of directors doesn't also get a card for the pair.
        credited = {name for _, _, name in credits}
        for name in split_names(creator, CREATOR_LABEL[group.kind]):
            if name not in credited:
                found.setdefault(name, [CREATOR_LABEL[group.kind]])
    for entity, role, name in credits:
        if entity != PERSON:
            continue
        label = CREW_ROLE_LABELS.get(role, role)
        found.setdefault(name, [])
        if label not in found[name]:
            found[name].append(label)
    crew = [(name, roles) for name, roles in found.items() if roles != ["Cast"]]
    cast = [(name, roles) for name, roles in found.items() if roles == ["Cast"]]
    return (crew + cast)[:CAST_MAX]


def _cast_html(group, summary: dict, metadata: dict, nested: bool = False) -> str:
    people = _crew(group, summary, metadata)
    if len(people) < CAST_MIN:
        return ""
    links = summary.get("credit_links") or {}
    cards = []
    for name, roles in people:
        face = (f'<span class="title-person__face" style="--hue:{_hue(name)}" aria-hidden="true">{_e(_initials(name))}</span>')
        inner = f'{face}<span class="title-person__text"><strong>{_e(name)}</strong><small>{_e(", ".join(roles))}</small></span>'
        cards.append(f'<li><a class="title-person" href="{_e(links[name])}">{inner}</a></li>' if name in links
                     else f'<li><span class="title-person">{inner}</span></li>')
    note = ('<p class="title-section__lead">Names with a page of their own are linked, with everything else they made '
            'that OmniTrackr members track.</p>' if links else "")
    heading = _e(CAST_HEADINGS.get(group.kind, "Cast and crew"))
    if nested:  # inside "About", under the description
        return (f'<div class="title-cast title-cast--nested"><h3 id="cast-title">{heading}</h3>{note}'
                f'<ul class="title-cast__list">{"".join(cards)}</ul></div>')
    return (f'<section class="title-section title-cast" aria-labelledby="cast-title"><h2 id="cast-title">'
            f'{heading}</h2>{note}<ul class="title-cast__list">{"".join(cards)}</ul></section>')


def _join_band_html(group, summary: dict, image: Optional[str]) -> str:
    """For visitors without an account: what an OmniTrackr library is, between the answers and the next picks."""
    covers = [image] if image else []
    for item in (summary.get("related") or []) + (summary.get("by_creator") or []) + (summary.get("similar") or []):
        if item.get("image") and item["image"] not in covers:
            covers.append(item["image"])
        if len(covers) == 4:
            break
    stack = ""
    if len(covers) >= 3:
        stack = ('<div class="title-join__stack" aria-hidden="true">'
                 + "".join(f'<img src="{_e(cover)}" alt="" width="120" height="180" loading="lazy" decoding="async">' for cover in covers)
                 + '</div>')
    verb = {"game": "play", "book": "read", "manga": "read", "album": "hear", "podcast": "listen to",
            "audiobook": "listen to"}.get(group.kind, "watch")
    return (f'<section class="title-join{" title-join--stack" if stack else ""}" aria-labelledby="join-title">{stack}'
            '<div class="title-join__copy"><p class="title-join__kicker">Free account</p>'
            f'<h2 id="join-title">Keep {_e(group.title)} on a list that goes everywhere with you</h2>'
            f'<ul class="title-join__points"><li>Save what you want to {_e(verb)} next, mark what you finished, rate it out of 10.</li>'
            '<li>Movies, shows, anime, games, books, manga, music, podcasts and audiobooks in one library.</li>'
            '<li>Bring your history over from Letterboxd, Goodreads, MyAnimeList, Steam and more.</li></ul>'
            '<div class="title-join__actions"><a class="site-btn site-btn--primary" href="/#signup" data-title-signup>Create a free account</a>'
            f'<button type="button" class="site-btn site-btn--ghost" data-join-save>Save {_e(group.title)} first</button></div>'
            '<p class="title-join__note">Your library stays private unless you choose to share it.</p></div></section>')


# ---------------------------------------------------------------- hero (Nov 2026 redesign)

def _length_fact(kind: str, metadata: dict) -> Optional[str]:
    """The one length people check first: running time, episodes, pages, playtime."""
    facts = _facts(metadata)
    if kind in ("movie", "album") and (facts.get("Running time") or facts.get("Length")):
        return facts.get("Running time") or facts.get("Length")
    if kind in ("tv", "anime"):
        if facts.get("Seasons", "").isdigit() and facts["Seasons"] != "1":
            return f"{facts['Seasons']} seasons"
        if facts.get("Episodes", "").isdigit():
            return f"{facts['Episodes']} episode{'s' if facts['Episodes'] != '1' else ''}"
    if kind == "game" and facts.get("Average playtime"):
        return f"{facts['Average playtime']} to play"
    if kind in ("book", "audiobook") and facts.get("Pages", "").isdigit():
        return f"{facts['Pages']} pages"
    if kind == "manga" and facts.get("Volumes"):
        return f"{facts['Volumes']} volumes"
    return None


LOGO_FILE = re.compile(r"(?:^|[/_%-])(?:logo|wordmark|logotype)(?:[._%-]|$)", re.I)


def _poster_image(metadata: dict, summary: dict) -> Optional[str]:
    """The cover to show. Wikipedia sometimes only has the series logo, and a member's cover beats a cropped logo."""
    poster = metadata.get("poster")
    if poster and summary.get("image") and LOGO_FILE.search(poster.split("?", 1)[0].rsplit("/", 1)[-1]):
        return summary["image"]
    return poster or summary.get("image")


def _lead_repeats_kicker(lead: str, group, summary: dict) -> bool:
    """Wikidata leads like "2001 film by Hayao Miyazaki" only repeat the line above the title."""
    creator, text = (summary.get("creator") or "").casefold(), lead.casefold()
    return bool(creator) and creator in text and (not group.year or str(group.year) in text) and len(lead) <= 80


def _kicker_html(group, summary: dict, metadata: dict, kind_label: str) -> str:
    release = _pretty_date(metadata.get("release_date")) or (str(group.year) if group.year else None)
    rest = [(part, "") for part in (release, _length_fact(group.kind, metadata)) if part]
    if summary.get("creator"):
        rest.append((summary["creator"], ' class="title-hero__credit"'))
    items = "".join(f'<span{attrs}>{_e(part)}</span>' for part, attrs in rest)
    return f'<p class="title-hero__meta"><span class="title-hero__kind">{_e(kind_label)}</span>{items}</p>'


def _where_teaser_html(group, summary: dict) -> str:
    """One line in the hero saying where the title is, linked to the full section below."""
    groups = (summary.get("where") or {}).get("groups") or []
    if not groups:
        return ""
    first = groups[0]
    providers = first["providers"][:3]
    logos = "".join(
        f'<img src="{_e(p["logo"])}" alt="" width="28" height="28" loading="lazy" decoding="async">' if p.get("logo")
        else f'<span class="title-where__mono" aria-hidden="true">{_e(p["name"][:1].upper())}</span>'
        for p in providers)
    names = _join([p["name"] for p in providers])
    # Count each service once: Apple TV under both Rent and Buy is one more place, not two.
    shown = {p["name"].casefold() for p in providers}
    extra = len({p["name"].casefold() for entry in groups for p in entry["providers"]} - shown)
    more = f'<span class="title-hero__where-more">+{extra} more</span>' if extra > 0 else ""
    return (f'<a class="title-hero__where" href="#where-title"><span class="title-hero__where-logos" aria-hidden="true">{logos}</span>'
            f'<span class="title-hero__where-text"><small>{_e(where_to_watch.heading(group.kind))} · {_e(first["label"])}</small>'
            f'<strong>{_e(names)}</strong></span>{more}<span class="title-hero__where-go" aria-hidden="true">→</span></a>')


def _hero_backdrop(group, summary: dict, metadata: dict, image: Optional[str]) -> tuple[str, bool]:
    """(html, wide): a real wide still when we have one, otherwise the poster as a soft colour wash."""
    wide = where_to_watch.backdrop_urls(summary.get("where"))
    if wide:
        return (f'<img class="title-hero__backdrop" src="{_e(wide["w1280"])}" fetchpriority="high" '
                f'srcset="{_e(wide["w780"])} 780w, {_e(wide["w1280"])} 1280w" sizes="100vw" alt="" aria-hidden="true">'), True
    backdrop = metadata.get("backdrop") or image
    if not backdrop:
        return "", False
    # Game backdrops are screenshots, so they are wide too; elsewhere it is usually the poster again.
    shot = group.kind == "game" and bool(metadata.get("backdrop")) and metadata.get("backdrop") != image
    tag = (f'<img class="title-hero__backdrop" src="{_e(backdrop)}" alt="" aria-hidden="true" decoding="async" '
           'fetchpriority="low">')
    # When the wash is the poster again, phones take the poster's small copy too, so one file serves both.
    small = image_sizes.phone_copy(backdrop) if backdrop == image and not shot else None
    return _for_phones(tag, small), shot


def _for_phones(tag: str, small: Optional[str]) -> str:
    """Offer phones a smaller copy of a hero image through <picture>; other screens keep the <img>'s file."""
    if not small:
        return tag
    return f'<picture><source media="{image_sizes.PHONE_MEDIA}" srcset="{_e(small)}">{tag}</picture>'


def _share_actions(share: str, recommend: str, ask: str) -> str:
    """Members get three ways to pass a title on; they share one "Share" menu instead of three
    buttons, which kept the hero's own actions (add, reviews, trailer) on one row."""
    if not recommend and not ask:
        return share
    items = share.replace('class="site-btn site-btn--ghost"', 'class="title-more__item"', 1).replace(">Share<", ">Copy or send the link<", 1)
    items += recommend.replace('class="site-btn site-btn--ghost"', 'class="title-more__item"', 1)
    items += ask.replace('class="site-btn site-btn--ghost"', 'class="title-more__item"', 1)
    return (f'<details class="title-more"><summary class="site-btn site-btn--ghost">Share</summary>'
            f'<div class="title-more__menu">{items}</div></details>')


def _tabs_html(nav: str, group, image: Optional[str], signed_in: bool) -> str:
    """The sticky "on this page" bar, with a save button that appears once the hero scrolls away."""
    if not nav:
        return ""
    thumb = f'<img src="{_e(image)}" alt="" width="28" height="42" loading="lazy" decoding="async">' if image else ""
    label = "Add to my library" if signed_in else "Save to my list"
    join = "" if signed_in else '<a class="site-btn site-btn--primary site-btn--sm" href="/#signup" data-dock-join hidden>Join free</a>'
    return (f'<div class="title-tabs"><div class="site-wrap title-tabs__bar">{nav}'
            f'<div class="title-tabs__cta" data-title-dock hidden>{thumb}<span class="title-tabs__name">{_e(group.title)}</span>'
            f'<button type="button" class="site-btn site-btn--primary site-btn--sm" data-dock-save>{label}</button>'
            f'{join}'
            '</div></div></div>')


def render(group, summary: dict, metadata: Optional[dict], indexable: bool, signed_in: bool, take=None,
           viewer_id: Optional[int] = None) -> str:
    metadata = metadata or {}
    kind_label = title_pages.KINDS[group.kind][3]
    canonical = SITE_URL + group.path
    image = _poster_image(metadata, summary)
    year = f" ({group.year})" if group.year else ""
    page_title = f"{group.title}{year}: reviews, trailer and details | OmniTrackr"
    lead = metadata.get("short_description") or ""
    description_bits = [f"{group.title}{year} — {lead}." if lead else f"{group.title}{year} ({kind_label.lower()})."]
    if summary["reviews"]:
        description_bits.append(f"{len(summary['reviews'])} member review{'s' if len(summary['reviews']) != 1 else ''}")
    if summary["members"]:
        description_bits.append(f"tracked by {summary['members']} OmniTrackr member{'s' if summary['members'] != 1 else ''}")
    streaming = where_to_watch.stream_names(summary.get("where"), limit=2)
    if streaming and group.kind in where_to_watch.VIDEO_KINDS:
        description_bits.append("where to watch it (" + " and ".join(streaming) + ")")
    elif streaming and group.kind in where_to_watch.LISTEN_KINDS + where_to_watch.READ_KINDS:
        description_bits.append(f"where to {where_to_watch.verb(group.kind)} it (" + " and ".join(streaming) + ")")
    if metadata.get("trailer"):
        description_bits.append("trailer")
    meta_description = _excerpt(", ".join(description_bits) + ".", 158)
    robots = "index, follow, max-image-preview:large" if indexable else "noindex, follow"
    poster = (_for_phones(f'<img class="title-hero__poster" src="{_e(image)}" alt="{_e(group.title)} poster" width="300" height="450" '
                          'fetchpriority="high">', image_sizes.phone_copy(image))
              if image else _cover_html(group, kind_label, summary.get("creator")))
    backdrop_html, wide = _hero_backdrop(group, summary, metadata, image)
    hero_lead = "" if _lead_repeats_kicker(lead, group, summary) else lead
    genres = "".join(f'<span class="site-chip">{_e(g)}</span>' for g in _genre_chips(metadata))
    track = ('<button type="button" class="site-btn site-btn--primary" data-title-add '
             f'data-title-kind="{_e(group.kind)}" data-title-slug="{_e(group.path.rsplit("/", 1)[1])}">Add to my library</button>'
             if signed_in else
             ('<button type="button" class="site-btn site-btn--primary" data-guest-save aria-pressed="false" '
              f'data-guest-kind="{_e(group.kind)}" data-guest-slug="{_e(group.path.rsplit("/", 1)[1])}" '
              f'data-guest-title="{_e(group.title)}">Save to my list</button>'))
    ask = (f'<button type="button" class="site-btn site-btn--ghost" id="ask-friend" data-take-ask '
           f'data-title-kind="{_e(group.kind)}" data-title-slug="{_e(group.path.rsplit("/", 1)[1])}" '
           f'data-take-title="{_e(group.title)}">Ask a friend for their take</button>' if signed_in else "")
    recommend = (f'<button type="button" class="site-btn site-btn--ghost" data-friend-rec-open '
                 f'data-rec-kind="{_e(group.kind)}" data-rec-slug="{_e(group.path.rsplit("/", 1)[1])}" '
                 f'data-rec-title="{_e(group.title)}">Recommend to a friend</button>' if signed_in else "")
    share_button = (f'<button type="button" class="site-btn site-btn--ghost" data-share '
                    f'data-share-title="{_e(group.title + year)} on OmniTrackr">Share</button>')
    join = ('' if signed_in else '<p class="title-hero__join">Saving works without an account. '
            '<a href="/#signup">Create free account</a> and your list moves into a library you can rate, review and share.</p>')
    reviews_link = (f'<a class="site-btn site-btn--ghost" href="#community-title">Read {len(summary["reviews"])} member review'
                    f'{"s" if len(summary["reviews"]) != 1 else ""}</a>' if summary["reviews"]
                    else '<a class="site-btn site-btn--ghost" href="#write-review">Write the first review</a>')
    trailer_button = ('<a class="site-btn site-btn--ghost title-hero__trailer" href="#trailer-title" data-trailer-jump>'
                      '<span aria-hidden="true">▶</span> Trailer</a>' if metadata.get("trailer") else "")
    faq = _faq(group, summary, metadata)
    summary["cast_nested"] = _cast_html(group, summary, metadata, nested=True)
    summary["cast_shown"] = bool(summary["cast_nested"])
    about = _about_html(group, summary, metadata)
    # With no About section to sit in, the cast gets a section of its own.
    cast = "" if about else _cast_html(group, summary, metadata)
    # Chapters in the order a visitor decides: what members think, where to get it and what it
    # looks like, what it is and who made it, quick answers, then a way to join in and what to try next.
    # Member reviews and numbers stay first: they are the part of the page nobody else has.
    sections = [
        (_community_html(group, summary, signed_in, viewer_id), "community-title", "Reviews"),
        (_where_html(group, summary), "where-title", where_to_watch.heading(group.kind)),
        (_trailer_html(group, metadata), "trailer-title", "Trailer"),
        (about, "about-title", "About"),
        (cast or (summary["cast_nested"] and "nested"), "cast-title", CAST_HEADINGS.get(group.kind, "Cast and crew")),
        (_faq_html(group, faq), "faq-title", "Quick answers"),
        (_write_review_html(group, summary, signed_in, take, viewer_id), "write-review", "Write a review"),
        (summary.get("discussions_html", ""), "discussions-title", "Discussions"),
        ("" if signed_in else _join_band_html(group, summary, image), "join-title", "Join"),
        (_if_you_liked_html(group), "liked-title", "What to try next"),
        (_in_order_html(group), "in-order-title", "Series order"),
        (_guides_html(group), "guides-title", "In our guides"),
        (_collections_html(summary), "collections-title", "Collections"),
        (_related_html(summary), "related-title", "Members also track"),
        (_by_creator_html(group, summary), "creator-title", f"More from {summary.get('creator') or ''}".strip()),
        (_similar_html(group, summary), "similar-title", f"Similar {_plural(group.kind)}"),
        (_gallery_html(group, metadata), "gallery-title", "Screenshots" if group.kind == "game" else "Images"),
        (_tracks_html(metadata), "tracks-title", "Track list"),
    ]
    html_of = {anchor: html for html, anchor, _ in sections}
    paired = bool(html_of["where-title"] and html_of["trailer-title"])
    # First come the member numbers, plus the review prompt while nobody has written one,
    # so the first thing under the numbers is the invitation to add the first review.
    lead_anchors = ["community-title"] + ([] if summary["reviews"] else ["write-review", "discussions-title"])
    lead = "".join(html_of[anchor] for anchor in lead_anchors)
    body = ""
    for html, anchor, _ in sections:
        if anchor in lead_anchors or (anchor == "trailer-title" and paired) or (anchor == "cast-title" and not cast):
            continue
        if anchor == "where-title" and paired:
            # Where to get it and the trailer sit side by side on wide screens.
            html = f'<div class="title-pair">{html}{html_of["trailer-title"]}</div>'
        body += html
    # Tabs follow the order on the page. An empty board lives inside the review panel, under the same
    # anchor. A paired trailer shares the "where to watch" stop, which keeps the bar short.
    ordered = sorted(sections, key=lambda section: section[1] not in lead_anchors)
    nav_sections = [("talk", anchor, label) if anchor == "discussions-title" and summary.get("empty_board") else (html, anchor, label)
                    for html, anchor, label in ordered
                    if anchor not in ("write-review", "join-title") and not (paired and anchor == "trailer-title")]
    nav = _tabs_html(_section_nav(nav_sections), group, image, signed_in)
    og_image = f'<meta property="og:image" content="{_e(image)}">' if image else ""
    ad_loader = ('<script src="/static/ad-loader.js" defer></script>'
                 if indexable and not signed_in and title_pages.is_ad_eligible(summary, metadata) else "")
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_e(page_title)}</title>
  <meta name="description" content="{_e(meta_description)}">
  <meta name="robots" content="{robots}">
  <link rel="canonical" href="{_e(canonical)}">
  <meta property="og:title" content="{_e(group.title + year)}">
  <meta property="og:description" content="{_e(meta_description)}">
  <meta property="og:type" content="website">
  <meta property="og:url" content="{_e(canonical)}">
  {og_image}
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" type="image/x-icon" href="/omnitrackr_favicon.ico">
  <link rel="preload" href="/static/fonts/poppins-700-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/static/fonts/poppins-800-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/static/fonts.css?v=20261122-cwv-1">
  <link rel="stylesheet" href="/static/title-page.css?v={CSS_VERSION}">
  <link rel="stylesheet" href="/static/title-detail.css?v={DETAIL_CSS_VERSION}">
  <script src="/static/title-page.js?v={JS_VERSION}" defer></script>
  <link rel="stylesheet" href="/static/discussions.css?v=20261123-phone-1">
  <script src="/static/share.js?v=20261120-share-menu-1" defer></script>
  <script src="/static/review_report.js?v=20261020-title-reviews-1" defer></script>
  {'' if signed_in else '<script src="/static/guest-list.js?v=20261128-bar-clear-1" defer></script>'}
  {f'<link rel="stylesheet" href="/static/friend-recs.css?v={FRIEND_RECS_VERSION}"><script src="/static/friend-recs.js?v={FRIEND_RECS_VERSION}" defer></script>' if signed_in else ''}
  {ad_loader}
  {_json_ld(group, summary, metadata, canonical, image, faq)}
</head>
<body class="site title-page title-detail" data-title-kind="{_e(group.kind)}">
  <!--SITE_NAV:-->
  <main>
    <section class="title-hero title-hero--{'wide' if wide else 'wash'}">
      <div class="title-hero__media" aria-hidden="true">{backdrop_html}</div>
      <div class="site-wrap title-hero__inner">
        <div class="title-hero__art">{poster}</div>
        <div class="title-hero__head">
          <nav class="title-crumbs" aria-label="Breadcrumb"><a href="/titles">Titles</a> <span aria-hidden="true">/</span> <a href="/titles/{_e(group.kind)}">{_e(KIND_PLURALS[group.kind])}</a></nav>
          {_kicker_html(group, summary, metadata, kind_label)}
          <h1>{_e(group.title)}{f' <span class="title-hero__year">{_e(group.year)}</span>' if group.year else ''}</h1>
        </div>
        <div class="title-hero__copy">
          {_rank_html(group, summary)}
          {f'<p class="title-hero__lead">{_e(hero_lead[:1].upper() + hero_lead[1:])}</p>' if hero_lead else ''}
          <div class="title-hero__chips"{' role="group" aria-label="Genres" tabindex="0"' if genres else ''}>{genres}</div>
          {_scores_html(summary, metadata)}
          {_where_teaser_html(group, summary)}
          <div class="title-hero__actions">{track}{reviews_link}{trailer_button}{_share_actions(share_button, recommend, ask)}</div>
          <p class="title-hero__status" role="status" aria-live="polite"></p>
          {join}
          {_links_html(metadata)}
        </div>
      </div>
    </section>
    {nav}
    <div class="site-wrap title-body">
      <div class="title-top">
        <div class="title-main title-main--lead">
          {lead}
        </div>
      </div>
      <div class="title-main title-main--rest">
        {body}
      </div>
      {_sources_html(metadata)}
    </div>
  </main>
  <!--SITE_FOOTER-->
</body>
</html>"""
    return apply_site_chrome(page)


@router.get("/titles/{kind}/{slug}", include_in_schema=False)
async def title_page(kind: str, slug: str, request: Request, db: Session = Depends(get_db)):
    if kind not in title_pages.KINDS:
        raise HTTPException(404, "Unknown title type")
    group, summary, metadata = await _load(request, db, kind, slug)
    token = request.query_params.get("take")
    if group is None:
        moved = await run_in_threadpool(title_pages.moved_path, db, kind, slug)
        if moved is None:
            raise HTTPException(404, "Title not found")
        from fastapi.responses import RedirectResponse
        keep = f"?take={token}" if token and TAKE_TOKEN.fullmatch(token) else ""
        return RedirectResponse(moved + keep, status_code=301)
    if slug != group.path.rsplit("/", 1)[1]:
        from fastapi.responses import RedirectResponse
        keep = f"?take={token}" if token and TAKE_TOKEN.fullmatch(token) else ""
        return RedirectResponse(group.path + keep, status_code=301)
    indexable = title_pages.is_indexable(summary, metadata)
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    from .reviews import _signed_in_user_id
    viewer_id = _signed_in_user_id(request) if signed_in else None

    def finish():
        summary["chart_rank"] = title_charts.rank_of(db, kind, group.path)
        summary["trending_rank"] = trending.rank_of(db, kind, group.path)
        from .title_discussions import title_section_html
        summary["discussions_html"] = title_section_html(db, group, when_empty=False)
        if not summary["discussions_html"]:
            from ..title_discussions import board_path
            summary["empty_board"] = board_path(group.kind, group.path.rsplit("/", 1)[1])
        from .. import people_pages
        try:
            summary["credit_links"] = people_pages.title_links(db, kind, metadata, summary.get("creator"),
                                                               bool(summary.get("by_creator")))
        except Exception:
            db.rollback()  # The page still shows the names, just without links.
        shown = {item["url"] for item in (summary.get("related") or []) + (summary.get("by_creator") or [])}
        try:
            summary["similar"] = title_pages.similar_titles(db, group, _genres(metadata or {}), exclude=shown)
        except Exception:
            db.rollback()
            summary["similar"] = []
        return render(group, summary, metadata, indexable, signed_in, _take_for(db, token, group), viewer_id)

    response = strict_html_response(await run_in_threadpool(finish))
    response.headers["Cache-Control"] = "private, no-store" if signed_in or token else "public, max-age=600"
    response.headers["Vary"] = "Cookie"
    if not indexable or token:
        # Personal ?take= links stay out of search; the canonical page carries the content.
        response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


def add_group_to_library(db: Session, user, group) -> tuple[str, object]:
    """Add a title to the member's library with public details only (never anyone's rating or notes).

    Returns ("existing" | "created", record). Does not commit.
    """
    lock_progress_owner(db, user.id)
    model, _, library_category, _, _ = title_pages.KINDS[group.kind]
    normalized = func.lower(func.trim(model.title))
    existing = db.query(model).filter(model.user_id == user.id, normalized == group.normalized).first()
    if existing:
        return "existing", existing
    from ..for_you import LIBRARY
    fields = LIBRARY[library_category][1]
    source = max(group.items, key=lambda item: sum(bool(getattr(item, f, None)) for f in fields))
    payload = {f: getattr(source, f, None) for f in fields}
    payload["title"] = group.title
    for image_field in ("poster_url", "cover_art_url", "rawg_link"):
        if image_field in payload and not title_pages._safe_image(payload[image_field]):
            payload[image_field] = None
    if group.kind == "movie" and payload.get("director") is None:
        payload["director"] = ""
    record = model(user_id=user.id, **payload)
    db.add(record)
    db.flush()
    return "created", record


@router.post("/api/titles/{kind}/{slug}/add")
def add_title(kind: str, slug: str, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Add this title to the member's library with public details only (never anyone's rating or notes)."""
    response.headers["Cache-Control"] = "private, no-store"
    lock_progress_owner(db, user.id)
    group = title_pages.find(db, kind, slug)
    if group is None:
        raise HTTPException(404, "Title not found")
    state, record = add_group_to_library(db, user, group)
    result = {"state": state, "title": record.title, "category": title_pages.KINDS[kind][2]}
    db.commit()
    return result


class TitleReview(BaseModel):
    # The length limit is checked against the saved review (text_limits), so a review
    # written before the limit existed can still be edited from this page.
    review: str = Field(..., min_length=1)
    rating: Optional[float] = Field(None, ge=0, le=10)
    public: bool = True
    # None leaves an existing spoiler flag alone (older pages that predate the checkbox).
    spoilers: Optional[bool] = None
    # The review text the composer loaded; a mismatch means it was edited elsewhere since.
    expected_review: str = ""
    # Present when the member arrived through a friend's "what did you think?" link.
    take: Optional[str] = Field(None, max_length=64)

    @field_validator("review")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write a few words first")
        return value


def _own_item(db: Session, user, group):
    model = title_pages.KINDS[group.kind][0]
    normalized = func.lower(func.trim(model.title))
    return db.query(model).filter(model.user_id == user.id, normalized == group.normalized).first()


@router.post("/api/titles/{kind}/{slug}/ask")
def ask_for_takes(kind: str, slug: str, request: Request, response: Response,
                  user=Depends(get_current_user), db: Session = Depends(get_db)):
    """A link the member can send friends: the title page, asking for their review."""
    response.headers["Cache-Control"] = "private, no-store"
    group = title_pages.find(db, kind, slug)
    if group is None:
        raise HTTPException(404, "Title not found")
    page_slug = group.path.rsplit("/", 1)[1]
    now = datetime.utcnow()
    take = db.query(models.TakeRequest).filter(
        models.TakeRequest.asker_id == user.id, models.TakeRequest.kind == group.kind,
        models.TakeRequest.slug == page_slug, models.TakeRequest.expires_at > now + timedelta(days=7),
    ).order_by(models.TakeRequest.expires_at.desc()).first()
    if take is None:
        take = models.TakeRequest(asker_id=user.id, kind=group.kind, slug=page_slug, title=group.title,
                                  token=secrets.token_urlsafe(18), created_at=now, expires_at=now + timedelta(days=TAKE_DAYS))
        db.add(take)
        db.commit()
    return {
        "url": f"{SITE_URL}{group.path}?take={take.token}#write-review",
        "title": f"{group.title} on OmniTrackr",
        "text": f"What did you think of {group.title}? I'd love your take.",
        "expires_at": take.expires_at.isoformat(),
    }


def _deliver_take(db: Session, token: Optional[str], group, responder) -> Optional[str]:
    """Tell the asker (once per friend) that a friend answered; returns the asker's username."""
    found = _take_for(db, token, group)
    if not found:
        return None
    take, asker = found
    if asker.id == responder.id:
        return None
    if db.query(models.TakeResponse).filter_by(request_id=take.id, responder_id=responder.id).first():
        return asker.username
    db.add(models.TakeResponse(request_id=take.id, responder_id=responder.id))
    db.add(models.Notification(user_id=asker.id, type="take_received", link=f"{group.path}#community-title",
                               message=f"{responder.username} shared their take on {group.title}."))
    try:
        db.commit()
    except Exception:
        db.rollback()  # A double submit raced the unique constraint; the note already went out.
    return asker.username


@router.get("/api/titles/{kind}/{slug}/my-review")
def my_title_review(kind: str, slug: str, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """The member's own entry for this title, so the title page composer can start from it."""
    response.headers["Cache-Control"] = "private, no-store"
    group = title_pages.find(db, kind, slug)
    if group is None:
        raise HTTPException(404, "Title not found")
    item = _own_item(db, user, group)
    if item is None:
        return {"in_library": False, "review": "", "rating": None, "public": True, "spoilers": False}
    return {"in_library": True, "review": item.review or "", "rating": item.rating, "public": bool(item.review_public),
            "spoilers": review_spoilers.is_flagged(db, title_pages.KINDS[kind][1], item)}


@router.put("/api/titles/{kind}/{slug}/review")
def save_title_review(kind: str, slug: str, payload: TitleReview, request: Request, response: Response,
                      user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Write or update the member's review from the title page (adds the title to their library if needed)."""
    from ..review_quality import evaluate_public_review
    from .reviews import PUBLIC_REVIEW_DETAIL_MIN_CHARS, PUBLIC_REVIEW_MIN_CHARS
    response.headers["Cache-Control"] = "private, no-store"
    lock_progress_owner(db, user.id)
    group = title_pages.find(db, kind, slug)
    if group is None:
        raise HTTPException(404, "Title not found")
    item = _own_item(db, user, group)
    if item is not None and (item.review or "").strip() != payload.expected_review.strip():
        raise HTTPException(409, "Your review for this title changed somewhere else. Reload the page to see the latest version.")
    text_limits.check_value("review", payload.review, item.review if item is not None else None)
    state = "existing"
    if item is None:
        state, item = add_group_to_library(db, user, group)
    item.review = payload.review
    item.review_public = payload.public
    if payload.rating is not None:
        item.rating = round(payload.rating, 1)
    if payload.spoilers is not None:
        db.flush()
        review_spoilers.set_flag(db, title_pages.KINDS[kind][1], item, payload.spoilers)
    item_id = item.id
    db.commit()
    quality = evaluate_public_review(payload.review, PUBLIC_REVIEW_MIN_CHARS, PUBLIC_REVIEW_DETAIL_MIN_CHARS)
    review_category = title_pages.KINDS[kind][1]
    standalone = payload.public and quality.search_ready
    listed = payload.public and quality.community_ready
    # Only a review the friend can actually read on the page counts as an answer.
    asked_by = _deliver_take(db, payload.take, group, user) if listed and payload.take else None
    return {
        "asked_by": asked_by,
        "state": state,
        "public": payload.public,
        "word_count": quality.word_count,
        "listed": listed,
        "standalone": standalone,
        "review_url": f"/reviews/{item_id}?category={review_category}" if standalone else None,
    }


class GuestListItem(BaseModel):
    kind: str = Field(..., max_length=10)
    slug: str = Field(..., max_length=130)


class GuestListImport(BaseModel):
    items: list[GuestListItem] = Field(default_factory=list, max_length=GUEST_LIST_MAX)


@router.post("/api/guest-list/import")
def import_guest_list(
    payload: GuestListImport,
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Move titles a visitor saved before signing up (kept in their browser) into their new library."""
    response.headers["Cache-Control"] = "private, no-store"
    lock_progress_owner(db, user.id)
    added, existing, missing = [], [], 0
    seen = set()
    for item in payload.items:
        key = (item.kind, item.slug)
        if key in seen:
            continue
        seen.add(key)
        group = title_pages.find(db, item.kind, item.slug) if item.kind in title_pages.KINDS else None
        curated = pick.find(item.kind, item.slug) if group is None else None
        if group is None and curated is None:
            # An OmniTrackr Daily answer no member tracks yet.
            from .. import daily
            curated = daily.find_answer(item.kind, item.slug)
        browsed = None
        if group is None and curated is None:
            # A manga, podcast or audiobook saved from a browse shelf (or its chart). Checked before the
            # "In order" guides because a shelf entry carries more details (volumes, host) for the same title.
            from .. import browse
            browsed = browse.find(item.kind, item.slug)
        if group is None and curated is None and browsed is None:
            # An entry saved from an "In order" guide that no member tracks yet.
            from .. import in_order
            curated = in_order.find(item.kind, item.slug)
        if group is None and curated is None and browsed is None:
            # A manga, podcast or audiobook saved from one of the guides beside the holiday hub or a best-of list.
            from .. import best_of, seasonal
            browsed = seasonal.find_extra(item.kind, item.slug) or best_of.find_extra(item.kind, item.slug)
        if group is None and curated is None and browsed is None:
            # A series saved from a "how long does it take" guide that no member tracks yet.
            from .. import binge_calculator
            curated = binge_calculator.find(item.kind, item.slug)
        if group is None and curated is None and browsed is None:
            # A pick saved from an opened door of the December advent calendar.
            from .. import advent_calendar
            door = advent_calendar.find(item.kind, item.slug)
            if door is not None and "browse_kind" in door:
                browsed = (door["browse_kind"], door)
            else:
                curated = door
        if group is None and curated is None and browsed is None:
            # A title saved with "Want to" on one of the Essential 100 lists.
            from .. import essentials
            essential = essentials.find(item.kind, item.slug)
            if essential is not None and "browse_kind" in essential:
                browsed = (essential["browse_kind"], essential)
            else:
                curated = essential
        if group is None and curated is None and browsed is None:
            # A pick saved from a Discover trail or monthly edition.
            from ..discover_catalog import find_guest_pick
            curated = find_guest_pick(item.kind, item.slug)
        if group is None and curated is None and browsed is None:
            missing += 1
            continue
        if group is not None:
            state, record = add_group_to_library(db, user, group)
        elif browsed is not None:
            state, record = browse.add_to_library(db, user, browsed[0], browsed[1])
        else:
            # A Pick for me suggestion no member tracks yet: copy the editors' title, year and creator.
            state, record = pick.add_to_library(db, user, curated)
        entry = {"title": record.title, "category": title_pages.KINDS[item.kind][2]}
        (added if state == "created" else existing).append(entry)
    db.commit()
    if added:
        from .. import funnel
        funnel.record("guest_list_imported", request)
    return {"added": added, "existing": existing, "missing": missing}


@router.get("/api/guest-list/suggest")
def suggest_for_guest_list(request: Request, response: Response, kind: str = Query(..., max_length=10),
                           slug: str = Query(..., max_length=130), db: Session = Depends(get_db)):
    """What members who track this title also track, for the homepage's "Your library" panel.

    Public and the same for everyone: the answer is the title page's "Members also track" list.
    """
    response.headers["Cache-Control"] = "public, max-age=600"
    from .. import guest_picks
    return {"results": guest_picks.suggestions(db, kind, slug)}


@router.get("/api/where-to-watch")
async def where_to_watch_lookup(request: Request, response: Response,
                                kind: str = Query(..., max_length=10),
                                title: str = Query(..., min_length=1, max_length=300),
                                year: Optional[int] = Query(None, ge=1800, le=2200),
                                user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Where a library title streams, sells or lends, for the member's own rows (works for private libraries too)."""
    response.headers["Cache-Control"] = "private, no-store"
    if kind not in where_to_watch.KINDS:
        raise HTTPException(404, "Not available for this kind of title")
    display = " ".join(title.split())
    normalized = title_pages.normalize(display)
    if not normalized:
        raise HTTPException(422, "A title is required")
    client = getattr(request.app.state, "external_api_client", None)
    metadata = await title_metadata.get_or_fetch(db, client, kind, normalized, display, year)
    where = await where_to_watch.get_or_fetch(db, client, kind, normalized, display, year, metadata, wait=8) or {}
    # In the threadpool like the cache reads above: waiting on a pooled connection here would stall the event loop.
    mine = await run_in_threadpool(_mine, db, user.id, where)
    return {
        "kind": kind,
        "title": display,
        "groups": where.get("groups") or [],
        "region": where.get("region"),
        "fetched": where.get("fetched"),
        "credits": where.get("credits") or [],
        "tmdb_notice": bool(where.get("justwatch")),
        "more": (where.get("link") or where_to_watch.justwatch_search(display)) if kind in where_to_watch.VIDEO_KINDS else None,
        "heading": where_to_watch.heading(kind),
        "buy": [{"name": link["merchant"], "url": link["url"]} for link in affiliate.links_for(kind, display)],
        "disclosure": affiliate.disclosure_text() if affiliate.affiliate_enabled() else None,
        "searches": where_to_watch.searches(kind, display),
        "mine": mine,
    }


def _mine(db: Session, user_id: int, where: dict) -> list[str]:
    """Services in the answer that the member picked on the "On your services" card."""
    try:
        from .. import streaming_services
        return streaming_services.mine(db, user_id, where)
    except Exception:
        db.rollback()
        return []


@router.get("/api/titles/search")
def search_titles(request: Request, response: Response, q: str = Query("", max_length=200), db: Session = Depends(get_db)):
    """Homepage search over titles members track; anyone can use it, no account needed."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"results": title_search.search(title_search.index(db), q)}


TITLES_INDEX_CACHE_SECONDS = 10 * 60
TITLES_INDEX_PER_KIND = 18
_titles_index_cache: dict = {"at": 0.0, "page": None}
_titles_index_lock = threading.Lock()


@router.get("/titles", include_in_schema=False)
def titles_index(request: Request, db: Session = Depends(get_db)):
    """The /titles directory, rebuilt at most every TITLES_INDEX_CACHE_SECONDS.

    It is the same for every visitor, and counting members per title across all six
    library tables takes most of a second.
    """
    if os.getenv("TESTING", "").lower() == "true":  # Tests change data between requests.
        page, index_directory = _titles_index_page(db)
    else:
        with _titles_index_lock:
            if (_titles_index_cache["page"] is None
                    or time.monotonic() - _titles_index_cache["at"] >= TITLES_INDEX_CACHE_SECONDS):
                _titles_index_cache["page"] = _titles_index_page(db)
                _titles_index_cache["at"] = time.monotonic()
            page, index_directory = _titles_index_cache["page"]
    response = strict_html_response(page)
    response.headers["Cache-Control"] = "public, max-age=900"
    if not index_directory:
        response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


def _titles_index_notes() -> str:
    """What the numbers on /titles mean and what a title page holds. Every figure comes from the code that applies it."""
    return (
        '<section class="title-section title-chart__method" aria-labelledby="titles-count-heading">'
        '<h2 id="titles-count-heading">How this page is counted</h2>'
        '<p>The number under each title is how many members have it in their library. That includes everyone who '
        'added it, whether they have finished it, are partway through or saved it for later, and each member counts '
        'once. A title needs two members before it is listed, so one person\'s shelf can\'t fill the page. Members who '
        'make a shelf private are left out, and so is the editors\' own account.</p>'
        f'<p>Each format shows its {TITLES_INDEX_PER_KIND} most-tracked titles, and the page refreshes about every '
        f'{TITLES_INDEX_CACHE_SECONDS // 60} minutes. Because it counts libraries rather than ratings or recent activity, '
        'a favorite that people added on their first day can sit above something they are watching this week. The '
        '<a href="/trending">trending charts</a> count only the last week or month, and the highest-rated links above rank '
        f'titles by member scores. A title needs {title_charts.CHART_MIN_RATINGS} ratings to join those, and the score is '
        'weighted, so a few perfect tens can\'t carry a title past one that dozens of members rated highly.</p></section>'
        '<section class="title-section title-chart__method" aria-labelledby="titles-page-heading">'
        '<h2 id="titles-page-heading">What a title page holds</h2>'
        '<p>Each card opens a page for that title. The top has the facts: the year, how long it runs or how many '
        'episodes there are, who made it, a trailer where there is one, and where to watch, play, read or listen to it. '
        'The facts come from Wikipedia, Wikidata and other sources, and the page credits each one.</p>'
        '<p>Below that is what members made of it. The average member score appears once '
        f'{title_pages.MIN_RATINGS_SHOWN} members have rated it, and the spread of high and low scores once '
        f'{title_pages.SPREAD_MIN_RATINGS} have, so no single rating can be traced back to the person who gave it. Then '
        'come public reviews, a place to start a discussion, and what to try next: titles the same members also track, '
        'the guides that mention it, the public collections it is in and, for a series, the order to watch or read it.</p>'
        '<p>A new title page is mostly those borrowed facts, and the member writing is what makes it OmniTrackr\'s own. '
        f'So a page is offered to search engines only once its public reviews add up to about {title_pages.AD_MIN_REVIEW_WORDS} '
        'words. Until then it still works for anyone who follows a link to it.</p></section>'
    )


def _titles_index_page(db: Session) -> tuple[str, bool]:
    sections, total, listed = [], 0, []
    for kind in title_pages.KINDS:
        items = title_pages.popular(db, kind, limit=TITLES_INDEX_PER_KIND)
        total += len(items)
        if not items:
            continue
        cards = ""
        for item in items:
            listed.append(item)
            art = (f'<img src="{_e(item["image"])}" alt="" loading="lazy">' if item.get("image")
                   else f'<span>{_e(item["title"][:1].upper())}</span>')
            year = f" · {item['year']}" if item.get("year") else ""
            cards += (f'<a class="title-related" href="{_e(item["url"])}"><span class="title-related__art">{art}</span>'
                      f'<strong>{_e(item["title"])}</strong><small>{_e(item["members"])} members{_e(year)}</small></a>')
        sections.append(f'<section class="title-section" id="{kind}" aria-labelledby="{kind}-heading">'
                        f'<div class="title-section__head"><h2 id="{kind}-heading">{_e(KIND_PLURALS[kind])}</h2>'
                        f'<a href="/titles/{kind}">Highest-rated {_e(_plural(kind))} <span aria-hidden="true">→</span></a></div>'
                        f'<div class="title-related-grid">{cards}</div></section>')
    if not sections:
        sections.append(editorial_picks(
            "Looking for something to start?",
            "Titles appear here as members track them. Meanwhile, these OmniTrackr guides compare picks across "
            "every medium and explain who each one suits.",
        ))
    # Manga, podcasts and audiobooks are new and thinly tracked; their browse shelves fill the gap.
    sections.append('<section class="title-section" aria-labelledby="browse-heading"><div class="title-section__head">'
                    '<h2 id="browse-heading">Starting a new shelf?</h2></div>'
                    '<p class="title-section__lead">Three formats have hand-picked shelves to begin from: '
                    '<a href="/browse/manga">manga worth starting</a>, <a href="/browse/podcasts">podcasts worth subscribing to</a> '
                    'and <a href="/browse/audiobooks">audiobooks worth the listen</a>, each with the current chart from the source the tracker searches.</p></section>')
    if listed:
        sections.append(_titles_index_notes())
    # The directory itself is mostly links; it's only worth indexing once enough titles have member reviews.
    index_directory = len(title_pages.reviewed_titles(db)) >= 8
    robots = "index, follow" if index_directory else "noindex, follow"
    index_description = ("The movies, TV shows, anime, games, books and albums OmniTrackr members track most, "
                         "each with details, trailers, scores and member reviews.")
    item_list = {"@context": "https://schema.org", "@type": "CollectionPage", "name": "Popular titles on OmniTrackr",
                 "url": f"{SITE_URL}/titles", "description": index_description,
                 "mainEntity": {"@type": "ItemList", "itemListElement": [
                     {"@type": "ListItem", "position": position, "name": item["title"], "url": SITE_URL + item["url"]}
                     for position, item in enumerate(listed[:100], start=1)]}}
    item_list_json = _script_json(item_list)
    structured = f'<script type="application/ld+json">{item_list_json}</script>' if listed else ""
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Popular titles on OmniTrackr: movies, shows, anime, games, books and albums</title>
  <meta name="description" content="{_e(index_description)}">
  <meta name="robots" content="{robots}">
  <link rel="canonical" href="{SITE_URL}/titles">
  <meta property="og:title" content="Popular titles on OmniTrackr">
  <meta property="og:description" content="{_e(index_description)}">
  <meta property="og:type" content="website">
  <meta property="og:url" content="{SITE_URL}/titles">
  <meta property="og:site_name" content="OmniTrackr">
  <meta property="og:image" content="{SITE_URL}/omnitrackr_vortex.png">
  <meta name="twitter:card" content="summary">
  <link rel="icon" type="image/x-icon" href="/omnitrackr_favicon.ico">
  <link rel="preload" href="/static/fonts/poppins-700-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/static/fonts/poppins-800-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/static/fonts.css?v=20261122-cwv-1">
  <link rel="stylesheet" href="/static/title-page.css?v={CSS_VERSION}">
  {structured}
</head>
<body class="site title-page">
  <!--SITE_NAV:titles-->
  <main>
    <section class="site-hero"><div class="site-wrap">
      {view_switch("titles", "titles")}
      <p class="site-eyebrow">Titles</p>
      <h1>What OmniTrackr members are tracking</h1>
      <p>The most-tracked movies, shows, anime, games, books and albums on OmniTrackr. Every title has its details, trailer, scores and what members thought of it.</p>
      <nav class="title-chart__pills" aria-label="Browse by credit"><a class="site-chip" href="/people">Directors, actors and authors</a><a class="site-chip" href="/studios">Studios and developers</a></nav>
    </div></section>
    <div class="site-wrap title-body">{"".join(sections)}</div>
  </main>
  <!--SITE_FOOTER-->
</body>
</html>"""
    return apply_site_chrome(page), index_directory


def _chart_entry_html(entry: dict) -> str:
    art = (f'<img src="{_e(entry["image"])}" alt="" loading="lazy" width="72" height="108">' if entry.get("image")
           else f'<span>{_e(entry["title"][:1].upper())}</span>')
    meta = " · ".join(filter(None, [str(entry["year"]) if entry.get("year") else None, entry.get("creator")]))
    counts = (f'{entry["rated"]} member ratings · {entry["members"]} tracking · '
              f'{entry["finished"]} {FINISHED_LABEL[entry["kind"]]} it')
    quote = ""
    if entry.get("quote"):
        q = entry["quote"]
        who = (f'<a href="{_e(q["profile_url"])}">{_e(q["username"])}</a>' if q.get("profile_url") else _e(q["username"]))
        # Short reviews have no page of their own (it would be a 404), so they link to the title's reviews.
        more = (f'<a href="{_e(q["url"])}">full review</a>' if q.get("standalone")
                else f'<a href="{_e(entry["url"])}#community-title">more reviews</a>')
        quote = (f'<blockquote class="title-chart__quote"><p>“{_e(q["text"])}”</p>'
                 f'<footer>{who} · {more}</footer></blockquote>')
    return (f'<li class="title-chart__entry" id="rank-{entry["rank"]}">'
            f'<span class="title-chart__rank" aria-label="Rank {entry["rank"]}">{entry["rank"]}</span>'
            f'<a class="title-chart__art" href="{_e(entry["url"])}" tabindex="-1" aria-hidden="true">{art}</a>'
            f'<div class="title-chart__body"><h3><a href="{_e(entry["url"])}">{_e(entry["title"])}</a></h3>'
            f'{f"<p class=title-chart__meta>{_e(meta)}</p>" if meta else ""}'
            f'<p class="title-chart__counts">{_e(counts)}</p>{quote}</div>'
            f'<span class="title-chart__score"><strong>{_e(entry["average"])}</strong><small>/10</small></span></li>')


@router.get("/titles/{kind}", include_in_schema=False)
def title_chart(kind: str, request: Request, db: Session = Depends(get_db)):
    """Member charts: the highest-rated and most-tracked titles of one kind."""
    if kind not in title_pages.KINDS:
        raise HTTPException(404, "Unknown title type")
    data = title_charts.chart(db, kind)
    plural, singular = _plural(kind), _singular(kind)
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    canonical = f"{SITE_URL}/titles/{kind}"
    heading = f"The highest-rated {plural} on OmniTrackr"
    ranked = data["ranked"]
    description = (f"The {len(ranked)} {plural} OmniTrackr members rate highest, from {data['ratings']} member ratings, "
                   "with what members wrote about them." if ranked else
                   f"The {plural} OmniTrackr members rate highest and track most, updated as members rate what they finish.")
    pills = "".join(
        f'<a class="site-chip{" title-chart__pill--on" if other == kind else ""}" href="/titles/{other}"'
        f'{" aria-current=page" if other == kind else ""}>{_e(KIND_PLURALS[other])}</a>' for other in title_pages.KINDS)
    if ranked:
        chart_html = (f'<section class="title-section" aria-labelledby="chart-heading"><h2 id="chart-heading">Top {len(ranked)} by member rating</h2>'
                      f'<ol class="title-chart">{"".join(_chart_entry_html(entry) for entry in ranked)}</ol></section>')
    else:
        chart_html = (f'<section class="title-section"><h2>Not enough ratings to chart yet</h2>'
                      f'<p class="title-empty">{_e(_with_article(singular, capital=True))} joins this chart once {title_charts.CHART_MIN_RATINGS} members '
                      f'have rated it. Rate the {_e(plural)} you have finished and they will start to appear here.</p></section>')
    tracked = ""
    if data["tracked"]:
        cards = ""
        for entry in data["tracked"]:
            art = (f'<img src="{_e(entry["image"])}" alt="" loading="lazy">' if entry.get("image")
                   else f'<span>{_e(entry["title"][:1].upper())}</span>')
            year = f" · {entry['year']}" if entry.get("year") else ""
            cards += (f'<a class="title-related" href="{_e(entry["url"])}"><span class="title-related__art">{art}</span>'
                      f'<strong>{_e(entry["title"])}</strong><small>{_e(entry["members"])} members{_e(year)}</small></a>')
        tracked = (f'<section class="title-section" aria-labelledby="tracked-heading"><h2 id="tracked-heading">Most tracked {_e(plural)}</h2>'
                   f'<div class="title-related-grid">{cards}</div></section>')
    mean = f" The average member rating across every {_e(singular)} is {_e(data['mean'])} out of 10." if data["mean"] is not None else ""
    method = (
        '<section class="title-section title-chart__method" aria-labelledby="method-heading"><h2 id="method-heading">How this chart works</h2>'
        f'<p>Every rating here comes from an OmniTrackr member who rated {_e(_with_article(singular))} in their own library, out of 10. '
        f'Each member counts once per title, and {_e(_with_article(singular))} needs at least {title_charts.CHART_MIN_RATINGS} member ratings '
        'to chart.</p>'
        '<p>Titles are ranked by a weighted average rather than a plain one. A title with only a few ratings is pulled '
        'toward the typical rating until more members weigh in, so a handful of perfect scores does not automatically '
        f'outrank dozens of high ones.{mean}</p>'
        '<p>Members who keep a category private are never counted, our editors\' account is left out, and the chart never '
        'shows who rated what. Quotes come from reviews members chose to make public. The chart refreshes every few minutes.</p>'
        '</section>')
    if signed_in:
        cta = ('<section class="title-section title-write"><h2>Move a favorite up the chart</h2>'
               '<p class="title-write__lead">Rate the titles you have finished in your library and your ratings count here.</p>'
               '<div class="title-write__actions"><a class="site-btn site-btn--primary" href="/">Open my library</a></div></section>')
    else:
        cta = ('<section class="title-section title-write"><h2>Make your ratings count</h2>'
               f'<p class="title-write__lead">Track the {_e(plural)} you watch, play, read and listen to, rate them out of 10, '
               'and your ratings help decide what tops these charts. Free, and your library stays private unless you share it.</p>'
               '<div class="title-write__actions"><a class="site-btn site-btn--primary" href="/#signup">Create a free account</a>'
               '<a class="site-btn site-btn--ghost" href="/titles">Browse popular titles</a></div></section>')
    indexable = data["indexable"]
    robots = "index, follow" if indexable else "noindex, follow"
    structured = ""
    if ranked:
        item_list = {"@context": "https://schema.org", "@type": "ItemList", "name": heading, "url": canonical,
                     "numberOfItems": len(ranked), "itemListOrder": "https://schema.org/ItemListOrderDescending",
                     "itemListElement": [{"@type": "ListItem", "position": entry["rank"], "name": entry["title"],
                                          "url": SITE_URL + entry["url"]} for entry in ranked]}
        structured = f'<script type="application/ld+json">{_script_json(item_list)}</script>'
    breadcrumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE_URL}/"},
        {"@type": "ListItem", "position": 2, "name": "Titles", "item": f"{SITE_URL}/titles"},
        {"@type": "ListItem", "position": 3, "name": KIND_PLURALS[kind], "item": canonical}]}
    structured += f'<script type="application/ld+json">{_script_json(breadcrumbs)}</script>'
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_e(f"Highest-rated {plural} by OmniTrackr members")}</title>
  <meta name="description" content="{_e(_excerpt(description, 158))}">
  <meta name="robots" content="{robots}">
  <link rel="canonical" href="{_e(canonical)}">
  <meta property="og:title" content="{_e(heading)}">
  <meta property="og:description" content="{_e(_excerpt(description, 200))}">
  <meta property="og:type" content="website">
  <meta property="og:url" content="{_e(canonical)}">
  <meta property="og:site_name" content="OmniTrackr">
  <meta property="og:image" content="{SITE_URL}/omnitrackr_vortex.png">
  <meta name="twitter:card" content="summary">
  <link rel="icon" type="image/x-icon" href="/omnitrackr_favicon.ico">
  <link rel="preload" href="/static/fonts/poppins-700-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/static/fonts/poppins-800-latin.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/static/fonts.css?v=20261122-cwv-1">
  <link rel="stylesheet" href="/static/title-page.css?v={CSS_VERSION}">
  {structured}
</head>
<body class="site title-page">
  <!--SITE_NAV:charts-->
  <main>
    <section class="site-hero"><div class="site-wrap">
      {view_switch("titles", "charts")}
      <nav class="title-crumbs" aria-label="Breadcrumb"><a href="/titles">Titles</a> <span aria-hidden="true">/</span> {_e(KIND_PLURALS[kind])}</nav>
      <p class="site-eyebrow">Member charts</p>
      <h1>{_e(heading)}</h1>
      <p>{_e(description)}</p>
      <nav class="title-chart__pills" aria-label="Charts by type">{pills}</nav>
    </div></section>
    <div class="site-wrap title-body">{chart_html}{cta}{tracked}{method}</div>
  </main>
  <!--SITE_FOOTER-->
</body>
</html>"""
    response = strict_html_response(apply_site_chrome(page))
    response.headers["Cache-Control"] = "private, no-store" if signed_in else "public, max-age=600"
    response.headers["Vary"] = "Cookie"
    if not indexable:
        response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


def sitemap_entries(db: Session, limit: int = 500) -> list[str]:
    """Indexable title pages for the sitemap (metadata must already be cached)."""
    seen, paths = set(), []
    candidates = title_pages.reviewed_titles(db)
    for kind in title_pages.KINDS:
        candidates += [dict(item) for item in title_pages.popular(db, kind, limit=150, min_members=title_pages.INDEX_MIN_MEMBERS)]
    # Only reviewed rows: a title page is indexable only with a search-ready public review.
    groups = {kind: title_pages.find_many(db, kind, [c["url"].rsplit("/", 1)[1] for c in candidates if c["kind"] == kind],
                                          reviewed_only=True)
              for kind in title_pages.KINDS}
    editors = title_pages.editor_id_set(db)
    context = title_pages.review_context(db, [group for found in groups.values() for group in found.values()])
    for candidate in candidates:
        if candidate["url"] in seen or len(paths) >= limit:
            continue
        seen.add(candidate["url"])
        group = groups[candidate["kind"]].get(candidate["url"].rsplit("/", 1)[1])
        if group is None:
            continue
        summary = title_pages.summarize(db, group, page_sections=False, editors=editors, review_context=context)
        metadata, _ = title_metadata.cached(db, title_metadata.cache_key(group.kind, group.normalized, group.year))
        if title_pages.is_indexable(summary, metadata):
            paths.append(group.path)
    return paths


async def warm_metadata(session_factory, client, batch: int = 8) -> int:
    """Fetch facts for titles that are likely to get traffic but aren't cached yet."""
    db = session_factory()
    fetched = 0

    def candidates_of():
        found = title_pages.reviewed_titles(db)
        for kind in title_pages.KINDS:
            found += title_pages.popular(db, kind, limit=60, min_members=2)
        return found

    def stale_group(candidate):
        group = title_pages.find(db, candidate["kind"], candidate["url"].rsplit("/", 1)[1])
        if group is None:
            return None, None
        _, fresh = title_metadata.cached(db, title_metadata.cache_key(group.kind, group.normalized, group.year))
        if fresh and group.kind in where_to_watch.KINDS:
            _, fresh = where_to_watch.cached(db, where_to_watch.cache_key(group.kind, group.normalized, group.year))
        if fresh:
            return None, None
        return group, title_pages.summarize(db, group, page_sections=False).get("creator")

    try:
        # Database reads run in the threadpool so this background task never stalls page requests.
        for candidate in await run_in_threadpool(candidates_of):
            if fetched >= batch:
                break
            group, creator = await run_in_threadpool(stale_group, candidate)
            if group is None:
                continue
            metadata = await title_metadata.get_or_fetch(db, client, group.kind, group.normalized, group.title, group.year,
                                                         creator, wait=20)
            await where_to_watch.get_or_fetch(db, client, group.kind, group.normalized, group.title, group.year, metadata, wait=20)
            fetched += 1
            await asyncio.sleep(2)  # Be gentle with Wikipedia and friends.
    finally:
        db.close()
    return fetched


def _backfill_credits(session_factory) -> None:
    """Credits for facts cached before the people and studio pages existed."""
    from .. import people_pages
    db = session_factory()
    try:
        people_pages.backfill(db)
    finally:
        db.close()


async def warm_loop(app) -> None:
    from ..database import SessionLocal
    await asyncio.sleep(240)
    while True:
        try:
            client = getattr(app.state, "external_api_client", None)
            if client is not None:
                await warm_metadata(SessionLocal, client)
            await run_in_threadpool(_backfill_credits, SessionLocal)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Title metadata warm-up failed: {error}")
        await asyncio.sleep(1200)
