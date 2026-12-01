"""December bingo: the page, a shared card and its picture, the invite page, and the member API (see app/bingo.py).

The page reads without scripts or an account: the squares, how they're counted and the questions
are all on it, with a sample card. Members get their own card drawn by the server; bingo.js then
sends the browser's time zone, celebrates new squares and lines, and handles starting, sharing and
inviting. Shared cards and invite pages are noindex and never name a title.
"""
from __future__ import annotations

import io
from datetime import date
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import badges, bingo, friend_invites, funnel, models
from ..admin_access import is_site_admin
from ..dependencies import get_current_user, get_db, get_optional_current_user
from .profiles import _CardCache

router = APIRouter(tags=["bingo"])
_CARDS = _CardCache(size=128)
CSS_VERSION = "20261129-bingo-sweep-1"
JS_VERSION = "20261129-bingo-sweep-1"
SEASONAL_CSS = "/static/seasonal.css?v=20261106-holiday-guides-1"
LIKED_CSS = "/static/if-you-liked.css?v=20261106-holiday-guides-1"
SIGNUP_NEXT = quote(bingo.BASE_PATH, safe="")
LETTERS = "BINGO"


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _paragraphs(values) -> str:
    return "".join(f"<p>{_e(value)}</p>" for value in values)


def _long_date(value: date) -> str:
    return value.strftime("%B %d, %Y").replace(" 0", " ")


def _preview(user) -> bool:
    return user is not None and is_site_admin(user)


def _year_or_404(year: int, user=None) -> int:
    if bingo.edition(year) is None or (not bingo.is_public(year) and not _preview(user)):
        raise HTTPException(status_code=404, detail="No bingo card for that year.")
    return year


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


# ---------------------------------------------------------------- the card

def grid_html(rows: list[dict], label: str, mini: bool = False, highlight: tuple = (), link_base: str = "") -> str:
    """The 5x5 card. ``rows`` come from bingo.cells (or mask_cells for a card seen from outside).

    A card drawn without square names (a friend's, or the one on an invite) is one picture to a screen
    reader, "dana's card: 9 of 24 squares filled", not a list of 25 "filled" and "not yet" items.
    """
    named = any(row.get("label") for row in rows if not row["free"])
    cells = []
    for row in rows:
        classes = ["bg-cell"]
        if row["free"]:
            classes.append("bg-cell--free")
        if row["done"]:
            classes.append("bg-cell--done")
        if row.get("new"):
            classes.append("bg-cell--new")
        if row["position"] in highlight:
            classes.append("bg-cell--next")
        if not named:
            cells.append(f'<li class="{" ".join(classes)}"></li>')
            continue
        state = "free" if row["free"] else ("filled" if row["done"] else "not yet")
        said = ", ".join(part for part in (row.get("label"), row.get("progress"), state) if part)
        inner = ""
        if row.get("short"):
            inner += f'<span class="bg-cell__label" aria-hidden="true">{_e(row["short"])}</span>'
        if row.get("tally"):
            inner += f'<span class="bg-cell__count" aria-hidden="true">{_e(row["tally"])}</span>'
        inner += f'<span class="bg-sr">{_e(said)}</span>'
        if row.get("key") and not row["free"]:
            body = (f'<a class="bg-cell__link" href="{_e(link_base)}#square-{_e(row["key"])}" '
                    f'title="{_e(row["label"])}">{inner}</a>')
        else:
            body = f'<span class="bg-cell__link">{inner}</span>'
        cells.append(
            f'<li class="{" ".join(classes)}" data-bingo-pos="{row["position"]}" data-bingo-key="{_e(row.get("key", ""))}">'
            f'{body}<span class="bg-cell__stamp" aria-hidden="true"></span></li>')
    letters = "" if mini else ('<div class="bg-letters" aria-hidden="true">'
                               + "".join(f"<span>{letter}</span>" for letter in LETTERS) + "</div>")
    size = " bg-board--mini" if mini else ""
    if not named:
        done = sum(1 for row in rows if row["done"] and not row["free"])
        said = f"{label}: {done} of 24 squares filled"
        return (f'<div class="bg-board{size}" role="img" aria-label="{_e(said)}">'
                f'{letters}<ol class="bg-grid" aria-hidden="true">{"".join(cells)}</ol></div>')
    return (f'<div class="bg-board{size}">{letters}<ol class="bg-grid" aria-label="{_e(label)}">{"".join(cells)}</ol></div>')


def mask_cells(year: int, keys: Optional[list[str]], mask: int, labels: bool) -> list[dict]:
    """Cells for a card seen from outside: which spots are filled, with the square names only when ``labels``."""
    rows = []
    for position in range(bingo.CELLS):
        key = keys[position] if keys else ""
        free = position == bingo.FREE
        item = bingo.square(year, key) if labels and key and not free else None
        rows.append({"position": position, "key": key if item else "", "free": free,
                     "short": "Free" if free else (item["short"] if item else ""),
                     "label": "Free square" if free else (item["label"] if item else ""),
                     "done": bool(mask >> position & 1)})
    return rows


def _sample_cells(year: int) -> list[dict]:
    keys = bingo.sample_layout(year)
    return bingo.cells(year, keys, {}, 1 << bingo.FREE, seen_mask=1 << bingo.FREE, with_counts=False)


def _friends_html(rows: list[dict]) -> str:
    if not rows:
        return ('<p class="bg-friends__empty">None of your friends has a card yet. Send someone the invite link and '
                'you\'ll see their card here as it fills in.</p>')
    items = []
    for row in rows:
        counts = (f'{_plural(row["squares"], "square", "squares")}, '
                  f'{"full house" if row["full"] else _plural(row["lines"], "line", "lines")}')
        board = grid_html(mask_cells(0, None, row["mask"], False), row["name"] + "'s card", mini=True)
        items.append(f'<li class="bg-friend">{board}'
                     f'<div><a class="bg-friend__name" href="{_e(row["profile"])}">{_e(row["name"])}</a>'
                     f'<p class="bg-friend__counts">{_e(counts)}</p></div></li>')
    return f'<ul class="bg-friends__list">{"".join(items)}</ul>'


def _member_card(year: int, data: dict) -> str:
    if not data["started"]:
        already = data.get("already", 0)
        if already:
            labels = data.get("already_labels") or []
            named = f' ({", ".join(label.lower() for label in labels)}{", and more" if already > len(labels) else ""})' if labels else ""
            lead = (f"{_plural(already, 'square is', 'squares are')} already done from what you've logged{_e(named)}. "
                    "They fill in the moment you start.")
        else:
            lead = "Your squares are shuffled when you start, and they fill in from what you log this month."
        heading, closed = f"Your {year} card is ready", ""
        if data.get("over"):
            heading = f"The {year} cards are closed"
            lead = ("Cards could be started from December 1 to 31, and this one wasn't. The squares and how each one "
                    "was counted are still below.")
        elif not data["playing"]:
            # A site admin's preview before December 1.
            closed = f'<p class="bg-note">Cards can be started from {_e(_long_date(bingo.opens(year)))}.</p>'
        button = ('<button type="button" class="button bg-start" data-bingo-start>Start my card</button>'
                  if data["playing"] else "")
        return (f'<div class="bg-mine bg-mine--offer"><div class="bg-mine__head"><p class="eyebrow">YOUR CARD</p>'
                f'<h2 id="card-heading">{_e(heading)}</h2><p class="bg-lead">{lead}</p>{closed}'
                f'<div class="bg-actions">{button}</div>'
                '<p class="bg-status" data-bingo-status role="status" aria-live="polite"></p></div>'
                f'{grid_html(_sample_cells(year), "A sample card: yours is shuffled differently")}</div>')
    near = data.get("closest")
    lines = data["lines"]
    summary = f'{_plural(lines, "line", "lines")} of {len(bingo.LINES)}'
    if lines or data["full"]:
        # With no line yet the heading already gives the square count.
        summary = f'{_plural(data["squares"], "square", "squares")} of 24 · {summary}'
    if data["playing"]:
        summary += f' · {_plural(data["days_left"], "day", "days")} left'
    next_line = bingo.next_words(near) if near and data["playing"] else ""
    if data["full"]:
        next_line = "Every square is filled. That's a full house, and the gold Bingo badge."
    elif not data["playing"]:
        next_line = "December is over. Your card stays here as it ended."
    toggle = ("on" if data["friends_see"] else "off")
    share = data.get("share_path")
    celebrate = ""
    news = news_words(data)
    if news:
        celebrate = f'<p class="bg-celebrate" data-bingo-celebrate role="status">{_e(news)}</p>'
    return (
        f'<div class="bg-mine" data-bingo-mine><div class="bg-mine__head"><p class="eyebrow">YOUR CARD</p>'
        f'<h2 id="card-heading" data-bingo-headline>{_e(data["headline"])}</h2>'
        f'<p class="bg-summary" data-bingo-summary>{_e(summary)}</p>{celebrate}'
        f'<p class="bg-lead" data-bingo-next>{_e(next_line)}</p>'
        '<div class="bg-actions">'
        '<button type="button" class="button" data-bingo-share>Share my card</button>'
        + ('<button type="button" class="button button--ghost" data-bingo-invite>Invite a friend to play</button>'
           if data["playing"] else "")
        + '</div>'
        '<p class="bg-status" data-bingo-status role="status" aria-live="polite"></p>'
        f'<label class="bg-toggle"><input type="checkbox" data-bingo-friends-see{" checked" if toggle == "on" else ""}> '
        'Friends who play can see my card (counts and filled spots only)</label>'
        + (f'<p class="bg-shared">Your card has a share link. <button type="button" class="bg-link" '
           f'data-bingo-unshare>Turn the link off</button></p>' if share else "")
        + '</div>'
        f'<div data-bingo-grid>{grid_html(data["cells"], "Your bingo card, row by row", highlight=tuple(near["positions"]) if near and data["playing"] else ())}</div>'
        f'<p class="bg-note" data-bingo-stretch>{_e(_stretch_note(data["cells"]))}</p>'
        '</div>'
    )


def news_words(data: dict) -> str:
    """'New since you last looked: 1 line and 4 squares.' ('' when nothing is new)."""
    fresh = sum(1 for cell in data.get("cells") or () if cell.get("new"))
    parts = []
    if data.get("new_lines"):
        parts.append("a full house" if data.get("full") else _plural(data["new_lines"], "line", "lines"))
    if fresh:
        parts.append(_plural(fresh, "square", "squares"))
    return f"New since you last looked: {' and '.join(parts)}." if parts else ""


def _stretch_note(cells: list[dict]) -> str:
    hint = next((cell.get("hint") for cell in cells if cell.get("key") == "stretch" and cell.get("hint")), "")
    if not hint.startswith("For you: "):
        return ""
    if hint.count(",") >= 7:
        return ("For \"A format you rarely use\", any format counts for now: you had finished fewer than three titles "
                "in each before December.")
    return f"For \"A format you rarely use\": {hint[len('For you: '):]}."


def _squares_html(year: int) -> str:
    data = bingo.edition(year)
    parts, at = [], 0
    for heading, count in data["groups"]:
        items = []
        for item in bingo.squares(year)[at:at + count]:
            help_link = (f' <a href="{_e(item["help"][0])}">{_e(item["help"][1])} →</a>' if item.get("help") else "")
            items.append(f'<li id="square-{_e(item["key"])}"><h4>{_e(item["label"])}</h4>'
                         f'<p>{_e(item["detail"])}{help_link}</p></li>')
        at += count
        parts.append(f'<div class="bg-group"><h3>{_e(heading)}</h3><ul class="bg-squares">{"".join(items)}</ul></div>')
    return "".join(parts)


def _related(year: int) -> str:
    from .. import advent_calendar, new_year_challenge
    links = []
    if advent_calendar.current_year() == year:
        links.append((advent_calendar.BASE_PATH, "The advent calendar",
                      "One pick behind each door from December 1 to Christmas Eve. Five doors fill a square."))
    pledge = year + 1
    if new_year_challenge.is_open(pledge):
        links.append((new_year_challenge.path(pledge), f"The {pledge} New Year challenge",
                      f"Say how many books, films, games and albums you'll finish in {pledge}."))
    links.extend([
        ("/top-nine", f"Your top nine of {year}", "Nine favourites in a grid you can post."),
        ("/holidays/christmas", "Christmas guide", "New Christmas films and specials with dates, and older picks."),
        ("/challenges", "Monthly challenges", "One small challenge a month. December's shares two squares with this card."),
    ])
    cards = "".join(f'<article><h3><a href="{_e(href)}">{_e(name)}</a></h3><p>{_e(text)}</p></article>'
                    for href, name, text in links)
    return ('<section class="guide-related" aria-labelledby="related-heading"><p class="eyebrow">MORE TO READ</p>'
            f'<h2 id="related-heading">More for December</h2><div class="guide-related-grid">{cards}</div></section>')


def page_content(year: int, member: Optional[dict], signed_in: bool, preview: bool = False,
                 counts: Optional[dict] = None, over: bool = False) -> str:
    data = bingo.edition(year)
    how = "".join(f'<li><h3>{_e(name)}</h3><p>{_e(text)}</p></li>' for name, text in data["how"])
    faq = "".join(f'<details class="sn-faq__item"><summary>{_e(question)}</summary><p>{_e(answer)}</p></details>'
                  for question, answer in data["faq"])
    notice = ('<p class="advent-preview bg-preview" role="note">Preview for site admins: the page is hidden from search '
              f'until {_e(_long_date(bingo.opens(year)))}.</p>') if preview else ""
    played = ""
    if counts:
        played = f' · {_plural(counts["players"], "person is", "people are")} playing'
    if member is not None:
        card = _member_card(year, member)
    elif over:
        # After December nobody can start a card, so the sign-up button stops promising one.
        card = ('<div class="bg-mine bg-mine--guest"><div class="bg-mine__head"><p class="eyebrow">DECEMBER IS OVER</p>'
                f'<h2 id="card-heading">The {year} cards are closed</h2>'
                f'<p class="bg-lead">December bingo ran from December 1 to 31, {year}. This is a sample card, and the '
                'squares and how each one was counted are below. OmniTrackr itself is a free library for films, shows, '
                'books, games and albums all year.</p>'
                '<div class="bg-actions"><a class="button" href="/#signup" data-bingo-signup>Start my free library</a>'
                '<a class="button button--ghost" href="#squares">See the squares</a></div></div>'
                f'{grid_html(_sample_cells(year), "A sample bingo card")}</div>')
    else:
        card = ('<div class="bg-mine bg-mine--guest"><div class="bg-mine__head"><p class="eyebrow">GET YOUR CARD</p>'
                '<h2 id="card-heading">A card that fills itself in</h2>'
                '<p class="bg-lead">This is a sample. Sign up free and your own card fills in as you log films, shows, '
                'books, games and albums this December. Friends can play their own cards and race you to a line.</p>'
                f'<div class="bg-actions"><a class="button" href="/?next={SIGNUP_NEXT}#signup" data-bingo-signup>'
                'Get my card, free</a><a class="button button--ghost" href="#squares">See the squares</a></div></div>'
                f'{grid_html(_sample_cells(year), "A sample bingo card")}</div>')
    friends = ""
    if member is not None and member.get("started"):
        friends = ('<section id="friends" class="bg-friends" aria-labelledby="friends-heading"><p class="eyebrow">FRIENDS PLAYING</p>'
                   '<h2 id="friends-heading">Friends\' cards</h2>'
                   '<p class="bg-friends__note">Each card is shuffled, so the same spots don\'t mean the same squares.</p>'
                   f'<div data-bingo-friends>{_friends_html(member.get("friends") or [])}</div></section>')
    jump = ('<nav class="guide-jump" aria-label="On this page"><a href="#card">Your card</a>'
            + ('<a href="#friends">Friends</a>' if friends else "")
            + '<a href="#squares">The squares</a><a href="#how">How it works</a><a href="#faq">Questions</a></nav>')
    return "".join([
        f'<article class="trail-guide sn-hub bg-page" data-season-theme="holiday" data-bingo-year="{year}" '
        f'data-bingo-member="{"1" if signed_in else "0"}" data-bingo-started="{"1" if member and member.get("started") else "0"}"'
        + (f' data-bingo-tz="{int(member.get("tz") or 0)}"' if member and member.get("started") else "") + '>',
        notice,
        '<header class="hero hero--guide sn-hero bg-hero"><span class="sn-hero__moon" aria-hidden="true"></span>',
        f'<p class="eyebrow">SEASONAL · DECEMBER {year}</p>',
        f'<h1>{_e(data["headline"])}</h1><p class="guide-deck">{_e(data["deck"])}</p>',
        '<p class="guide-byline">By <a href="/about">OmniTrackr</a> · Updated ',
        f'<time datetime="{_e(data["reviewed"])}">{_e(_long_date(date.fromisoformat(data["reviewed"])))}</time>'
        f' · 24 squares, 12 lines{_e(played)}</p>',
        jump,
        '<p class="sn-companion__parent">Part of the <a href="/holidays">holiday picks</a>.</p></header>',
        f'<section id="card" class="bg-section" aria-labelledby="card-heading">{card}</section>',
        friends,
        f'<div class="guide-intro">{_paragraphs(data["intro"])}</div>',
        '<section id="squares" class="editorial bg-all" aria-labelledby="squares-heading"><p class="eyebrow">THE SQUARES</p>'
        '<h2 id="squares-heading">What fills each square</h2>'
        f'{_squares_html(year)}</section>',
        f'<section id="how" class="editorial sn-plan" aria-labelledby="how-heading"><p class="eyebrow">HOW IT WORKS</p>'
        f'<h2 id="how-heading">Five in a row</h2><ul class="sn-nights">{how}</ul></section>',
        f'<section id="faq" class="editorial sn-faq" aria-labelledby="faq-heading"><h2 id="faq-heading">Questions</h2>{faq}</section>',
        _related(year),
        '<section class="guide-sources yl-method" aria-labelledby="method-heading"><h2 id="method-heading">How we chose the squares</h2>',
        _paragraphs(data["method"]),
        f'<p class="muted">First published {_e(_long_date(date.fromisoformat(data["published"])))}. '
        '<a href="/contact">Suggest a square or send a correction</a> · <a href="/content-quality">Editorial standards</a></p>'
        '</section></article>',
    ])


def _structured(year: int) -> dict:
    data = bingo.edition(year)
    url = bingo.SITE_URL + bingo.BASE_PATH
    return {"@context": "https://schema.org", "@graph": [
        {
            "@type": "Article", "headline": data["headline"], "description": data["summary"],
            "datePublished": data["published"], "dateModified": max(data["published"], data["reviewed"]),
            "mainEntityOfPage": url, "url": url, "inLanguage": "en-US",
            "author": {"@type": "Organization", "name": "OmniTrackr", "url": bingo.SITE_URL + "/about"},
            "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": bingo.SITE_URL + "/"},
            "mainEntity": {"@type": "ItemList", "numberOfItems": len(bingo.squares(year)), "itemListElement": [
                {"@type": "ListItem", "position": index, "name": item["label"], "url": f"{url}#square-{item['key']}"}
                for index, item in enumerate(bingo.squares(year), start=1)
            ]},
        },
        {
            "@type": "FAQPage", "url": url + "#faq", "mainEntity": [
                {"@type": "Question", "name": question, "acceptedAnswer": {"@type": "Answer", "text": answer}}
                for question, answer in data["faq"]
            ],
        },
    ]}


def _head(indexable: bool, signed_in: bool) -> str:
    head = (f'<link rel="stylesheet" href="{LIKED_CSS}"><link rel="stylesheet" href="{SEASONAL_CSS}">'
            f'<link rel="stylesheet" href="/static/bingo.css?v={CSS_VERSION}">')
    if indexable and not signed_in:
        head += '<script src="/static/ad-loader.js" defer></script>'
    head += f'<script src="/static/bingo.js?v={JS_VERSION}" defer></script>'
    return head


@router.get(bingo.BASE_PATH, include_in_schema=False)
def bingo_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from .discover import page
    year = bingo.current_year()
    preview = False
    if year is None and _preview(user):
        year, preview = min(bingo.EDITIONS), True
    if year is None:
        raise HTTPException(status_code=404, detail="December bingo starts on December 1.")
    member = bingo.state(db, user, year) if user is not None else None
    data = bingo.edition(year)
    indexable = not preview
    content = page_content(year, member, user is not None, preview=preview, counts=bingo.public_counts(db, year),
                           over=bingo.is_over(year))
    response = page(data["search_title"], data["summary"], bingo.BASE_PATH, content,
                    structured_data=_structured(year), head=_head(indexable, user is not None),
                    member=user is not None, indexable=indexable,
                    share_image=f"{bingo.SITE_URL}{bingo.BASE_PATH}/{year}/card.png")
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


# ---------------------------------------------------------------- pictures

def render_card(year: int, mask: int, title: str, line: str) -> bytes:
    """A 1200x630 picture of a card: which spots are filled, never what filled them."""
    from PIL import Image, ImageDraw
    from .profiles import _fit, _font
    width, height = 1200, 630
    image = Image.new("RGB", (width, height), (12, 16, 34))
    draw = ImageDraw.Draw(image)
    size, gap = 86, 10
    grid = bingo.SIZE * size + (bingo.SIZE - 1) * gap
    left = width - 80 - grid
    top = (height - grid) // 2 + 22
    letter_font = _font(34, bold=True)
    for col, letter in enumerate(LETTERS):
        x = left + col * (size + gap) + (size - draw.textlength(letter, font=letter_font)) / 2
        draw.text((x, top - 52), letter, font=letter_font, fill=(251, 191, 36))
    free_font = _font(20, bold=True)
    for position in range(bingo.CELLS):
        row, col = divmod(position, bingo.SIZE)
        x, y = left + col * (size + gap), top + row * (size + gap)
        on = bool(mask >> position & 1)
        draw.rounded_rectangle((x, y, x + size, y + size), radius=12,
                               fill=(30, 34, 66) if not on else (44, 30, 52), outline=(70, 64, 120), width=2)
        if on:
            pad = 12
            draw.ellipse((x + pad, y + pad, x + size - pad, y + size - pad), fill=(239, 68, 68))
            if position == bingo.FREE:
                label = "FREE"
                draw.text((x + (size - draw.textlength(label, font=free_font)) / 2, y + size / 2 - 12), label,
                          font=free_font, fill=(255, 241, 242))
    for index in bingo.complete_lines(mask):
        line_cells = bingo.LINES[index]
        first, last = line_cells[0], line_cells[-1]
        (r1, c1), (r2, c2) = divmod(first, bingo.SIZE), divmod(last, bingo.SIZE)
        half = size / 2
        draw.line((left + c1 * (size + gap) + half, top + r1 * (size + gap) + half,
                   left + c2 * (size + gap) + half, top + r2 * (size + gap) + half), fill=(251, 191, 36), width=8)
    text_width = left - 80 - 40
    draw.text((80, 92), "OmniTrackr · December bingo", font=_font(28, bold=True), fill=(251, 191, 36))
    title_font = _font(58, bold=True)
    words, lines, current = title.split(), [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=title_font) <= text_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    y = 160
    for text in lines[:3]:
        draw.text((80, y), _fit(draw, text, title_font, text_width), font=title_font, fill=(245, 243, 255))
        y += 70
    draw.text((80, y + 14), _fit(draw, line, _font(30), text_width), font=_font(30), fill=(196, 181, 253))
    host = bingo.SITE_URL.replace("https://", "").replace("http://", "")
    draw.text((80, height - 96), f"{host}{bingo.BASE_PATH}", font=_font(24), fill=(167, 160, 199))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _png(key, make) -> bytes:
    png = _CARDS.get(key)
    if png is None:
        try:
            png = make()
        except Exception:
            raise HTTPException(status_code=404, detail="Card unavailable")
        _CARDS.put(key, png)
    return png


def _counts_line(squares: int, lines: int, full: bool) -> str:
    if full:
        return "All 24 squares. A full house."
    return f"{_plural(squares, 'square', 'squares')} of 24 · {_plural(lines, 'line', 'lines')}"


@router.get(bingo.BASE_PATH + "/{year}/card.png", include_in_schema=False)
def sample_picture(year: int, request: Request, user=Depends(get_optional_current_user)):
    _year_or_404(year, user)
    sample = (1 << bingo.FREE) | sum(1 << position for position in (0, 6, 18, 24, 3, 9, 15))
    png = _png((0, f"bingo:sample:{year}"),
               lambda: render_card(year, sample, f"December bingo {year}", "24 squares that fill in as you log"))
    cache = "public, max-age=3600" if bingo.is_public(year) else "private, no-store"
    return Response(content=png, media_type="image/png", headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- a shared card

def _shared_or_404(db: Session, token: str) -> tuple[models.BingoCard, models.User]:
    card = bingo.find_shared(db, token)
    if card is None or not bingo.is_public(card.year):
        raise HTTPException(status_code=404, detail="This bingo card isn't shared anymore.")
    return card, db.get(models.User, card.user_id)


@router.get(bingo.BASE_PATH + "/c/{token}", include_in_schema=False)
def shared_page(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from .discover import page
    card, owner = _shared_or_404(db, token)
    year = card.year
    mine = user is not None and user.id == owner.id
    if user is None:
        funnel.record("bingo_link_opened", request)
    mask = int(card.filled_mask or (1 << bingo.FREE))
    rows = mask_cells(year, bingo.layout(year, card.seed), mask, labels=True)
    full = mask == bingo.FULL_MASK
    counts = _counts_line(card.squares or 0, card.lines or 0, full)
    owner_label = f"{owner.username}'s card"
    over = bingo.is_over(year)
    if mine:
        when = "how your card ended in December" if over else "as of the last time you opened your card"
        cta = ('<section class="bg-cta"><div><h2>This is your shared card</h2><p>Anyone with the link sees which squares '
               f'you filled, {when}. No titles are shown.</p></div>'
               f'<a class="button" href="{bingo.BASE_PATH}#card">Back to my card</a></section>')
    elif over:
        # December is over: nobody can start a card now, so don't offer one.
        cta = ('<section class="bg-cta"><div><h2>Keep a library of your own</h2><p>December bingo ran through December '
               f'{year}. OmniTrackr is a free place to log the films, shows, books, games and albums you finish, '
               'all year.</p></div>'
               + (f'<a class="button" href="{bingo.BASE_PATH}">See how bingo worked</a></section>' if user is not None else
                  '<a class="button" href="/#signup" data-bingo-signup>Start my free library</a></section>'))
    elif user is not None:
        cta = ('<section class="bg-cta"><div><h2>Play your own card</h2><p>Your squares fill in from what you log this '
               'December. Same 24 squares, shuffled differently.</p></div>'
               f'<a class="button" href="{bingo.BASE_PATH}#card">Open my card</a></section>')
    else:
        cta = ('<section class="bg-cta"><div><h2>Get a card of your own</h2><p>Twenty-four squares for December that fill '
               'in as you log films, shows, books, games and albums. Free, and the squares are the same for everyone.</p></div>'
               f'<a class="button" href="/?next={SIGNUP_NEXT}#signup" data-bingo-signup>Get my card, free</a></section>')
    content = (
        f'<article class="trail-guide sn-hub bg-page bg-page--shared" data-season-theme="holiday" data-bingo-year="{year}">'
        '<header class="hero hero--guide sn-hero bg-hero"><span class="sn-hero__moon" aria-hidden="true"></span>'
        f'<p class="eyebrow">DECEMBER BINGO · {year}</p>'
        f'<h1>{_e(owner.username)}\'s card</h1><p class="guide-deck">{_e(counts)}.</p>'
        f'<p class="sn-companion__parent">From <a href="{bingo.BASE_PATH}">December bingo</a>.</p></header>'
        f'<section class="bg-section">{grid_html(rows, owner_label, link_base=bingo.BASE_PATH)}</section>{cta}</article>'
    )
    title = f"{owner.username}'s December bingo card · OmniTrackr"
    description = f"{owner.username}'s December bingo card on OmniTrackr: {counts}."
    response = page(title, description, f"{bingo.BASE_PATH}/c/{token}", content, head=_head(False, user is not None),
                    member=user is not None, indexable=False,
                    share_image=f"{bingo.SITE_URL}{bingo.BASE_PATH}/c/{token}/card.png?v={mask}")
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


@router.get(bingo.BASE_PATH + "/c/{token}/card.png", include_in_schema=False)
def shared_picture(token: str, request: Request, db: Session = Depends(get_db)):
    card, owner = _shared_or_404(db, token)
    mask = int(card.filled_mask or (1 << bingo.FREE))
    full = mask == bingo.FULL_MASK
    png = _png((card.user_id, f"bingo:{card.id}:{token}:{mask}:{owner.username}"),
               lambda: render_card(card.year, mask, f"{owner.username}'s December bingo",
                                   _counts_line(card.squares or 0, card.lines or 0, full)))
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=600", "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- an invite to play

@router.get(bingo.BASE_PATH + "/with/{token}", include_in_schema=False)
def invite_page(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from .discover import page
    year = bingo.current_year()
    inviter = friend_invites.inviter_for(db, token) if friend_invites.valid_token(token) else None
    if year is None or inviter is None:
        raise HTTPException(status_code=404, detail="This invite link has expired or was replaced.")
    if bingo.is_over(year):
        # Nobody can start a card after December, but the link is still a friend invite: send it to the
        # ordinary invite page rather than a race that can't happen. The address is built from the stored
        # invite (one per member, unique user_id), never from the path the visitor sent.
        stored = db.query(models.FriendInvite.token).filter(models.FriendInvite.user_id == inviter.id).scalar()
        if not friend_invites.valid_token(stored):
            raise HTTPException(status_code=404, detail="This invite link has expired or was replaced.")
        return RedirectResponse(f"/join/{stored}", status_code=307,
                                headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})
    card = bingo.get_card(db, inviter.id, year)
    name = inviter.username
    inviter_label = f"{name}'s card"
    if user is None:
        funnel.record("bingo_invite_opened", request)
    shown = ""
    if card is not None and card.friends_see:
        mask = int(card.filled_mask or (1 << bingo.FREE))
        shown = (f'<div class="bg-invite__card">{grid_html(mask_cells(year, None, mask, False), inviter_label)}'
                 f'<p class="bg-invite__counts">{_e(_counts_line(card.squares or 0, card.lines or 0, mask == bingo.FULL_MASK))}</p></div>')
    if user is not None and user.id == inviter.id:
        action = ('<p>This is your own invite link. Send it to a friend: when they sign up from it, you become friends '
                  'and see each other\'s cards.</p>'
                  f'<a class="button" href="{bingo.BASE_PATH}#card">Back to my card</a>')
    elif user is not None:
        from ..crud.friends import are_friends
        if are_friends(db, user.id, inviter.id):
            action = (f'<p>You and {_e(name)} are already friends, so you\'ll see each other\'s cards.</p>'
                      f'<a class="button" href="{bingo.BASE_PATH}#friends">Open my card</a>')
        else:
            action = (f'<p>Add {_e(name)} as a friend and you\'ll see each other\'s cards fill in. Only counts and '
                      'filled spots are shared, never titles.</p>'
                      f'<button type="button" class="button" data-bingo-accept="{_e(token)}">Add {_e(name)} and play</button>'
                      '<p class="bg-status" data-bingo-status role="status" aria-live="polite"></p>')
    else:
        signup = f"/?invite={quote(token, safe='')}&next={SIGNUP_NEXT}#signup"
        login = f"/?next={quote(f'{bingo.BASE_PATH}/with/{token}', safe='')}#login"
        action = (f'<p>Sign up free and you and {_e(name)} become friends, so you can watch each other\'s cards fill in. '
                  'Your squares fill in from what you log this December.</p>'
                  f'<a class="button" href="{_e(signup)}" data-bingo-signup>Sign up and play</a> '
                  f'<a class="button button--ghost" href="{_e(login)}">I have an account</a>')
    content = (
        f'<article class="trail-guide sn-hub bg-page bg-page--invite" data-season-theme="holiday" data-bingo-year="{year}">'
        '<header class="hero hero--guide sn-hero bg-hero"><span class="sn-hero__moon" aria-hidden="true"></span>'
        f'<p class="eyebrow">DECEMBER BINGO · {year}</p>'
        f'<h1>{_e(name)} wants to race you to a bingo</h1>'
        '<p class="guide-deck">Twenty-four squares for December, the same for everyone and shuffled on each card. They '
        'fill in from what you watch, read, play and listen to. Five in a row wins.</p>'
        f'<p class="sn-companion__parent">From <a href="{bingo.BASE_PATH}">December bingo</a>.</p></header>'
        f'<section class="bg-section bg-invite">{shown}<div class="bg-invite__go">{action}</div></section></article>'
    )
    response = page(f"{name} invited you to December bingo · OmniTrackr",
                    f"{name} is playing December bingo on OmniTrackr and invited you to play too.",
                    f"{bingo.BASE_PATH}/with/{token}", content, head=_head(False, user is not None),
                    member=user is not None, indexable=False,
                    share_image=f"{bingo.SITE_URL}{bingo.BASE_PATH}/{year}/card.png")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Cookie"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# ---------------------------------------------------------------- member API

def _api_state(db: Session, user: models.User, year: int) -> dict:
    data = bingo.state(db, user, year)
    data["badge"] = badges.badge_row(badges.BY_KEY["bingo"], bingo.best_lines(db, user.id))
    if data.get("closest"):
        data["next"] = bingo.next_words(data["closest"])
    return data


def _card_or_409(db: Session, user: models.User, year: int) -> models.BingoCard:
    card = bingo.get_card(db, user.id, year)
    if card is None:
        raise HTTPException(status_code=409, detail="Start your card first.")
    return card


@router.get("/api/bingo")
def bingo_home(request: Request, response: Response, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The home screen card ({"show": false} outside December and the first week of January)."""
    _no_store(response)
    return bingo.home(db, user)


@router.get("/api/bingo/{year}")
def bingo_state(year: int, request: Request, response: Response, tz: Optional[int] = Query(None, ge=-840, le=840),
                user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The member's card. ``tz`` (minutes east of UTC) updates the card's time zone when it changed."""
    _no_store(response)
    _year_or_404(year, user)
    card = bingo.get_card(db, user.id, year)
    if card is not None and tz is not None:
        bingo.set_zone(db, card, tz)
    return _api_state(db, user, year)


class StartBody(BaseModel):
    tz: int = 0


@router.post("/api/bingo/{year}/start")
def bingo_start(year: int, request: Request, response: Response, body: Optional[StartBody] = None,
                user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    _year_or_404(year, user)
    fresh = bingo.get_card(db, user.id, year) is None
    if fresh and not bingo.is_playing(year) and not _preview(user):
        raise HTTPException(status_code=409, detail="December is over, so new cards can't be started.")
    bingo.start(db, user, year, (body or StartBody()).tz)
    if fresh:
        funnel.record("bingo_started", request)
    return _api_state(db, user, year)


@router.post("/api/bingo/{year}/seen")
def bingo_seen(year: int, request: Request, response: Response, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    _year_or_404(year, user)
    bingo.mark_seen(db, _card_or_409(db, user, year))
    return {"ok": True}


class FriendsBody(BaseModel):
    on: bool


@router.put("/api/bingo/{year}/friends")
def bingo_friends(year: int, body: FriendsBody, request: Request, response: Response,
                  user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    _year_or_404(year, user)
    card = _card_or_409(db, user, year)
    bingo.set_friends_see(db, card, body.on)
    return {"friends_see": bool(card.friends_see)}


@router.post("/api/bingo/{year}/share")
def bingo_share(year: int, request: Request, response: Response,
                user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    _year_or_404(year, user)
    card = _card_or_409(db, user, year)
    fresh = not card.share_token
    bingo.share(db, card)
    if fresh:
        funnel.record("bingo_shared", request)
    return {"url": bingo.SITE_URL + bingo.share_path(card), "path": bingo.share_path(card),
            "image": f"{bingo.SITE_URL}{bingo.share_path(card)}/card.png?v={card.filled_mask}"}


@router.delete("/api/bingo/{year}/share")
def bingo_unshare(year: int, request: Request, response: Response, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    _year_or_404(year, user)
    bingo.unshare(db, _card_or_409(db, user, year))
    return {"url": None, "path": None}


@router.post("/api/bingo/{year}/invite")
def bingo_invite(year: int, request: Request, response: Response,
                 user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The member's own friend invite link, pointed at this page instead of the general /join page."""
    _no_store(response)
    _year_or_404(year, user)
    invite = friend_invites.link_for(db, user)
    funnel.record("bingo_invite_made", request)
    return {"url": f"{bingo.SITE_URL}{bingo.BASE_PATH}/with/{invite.token}",
            "text": f"I'm playing December bingo on OmniTrackr. Make a card and race me to a line."}
