"""Public "If you liked..." guides (/if-you-liked and /if-you-liked/<slug>).

Hand-written recommendations for after a well-loved title, across formats. Pages
read completely without scripts or an account. Saving a pick reuses Pick for me:
members add it through POST /api/pick/add, visitors keep it in their browser-only
guest list until they sign up.
"""
from __future__ import annotations

from datetime import date
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import guide_layout, if_you_liked, pick, title_pages, title_search
from ..auth import AUTH_COOKIE_NAME
from ..dependencies import get_db
from ..if_you_liked_guides import GUIDES
from .discover import page

router = APIRouter(tags=["if-you-liked"])
CSS_VERSION = "20261104-liked-2"
JS_VERSION = "20261109-liked-2"
GUEST_LIST_JS = "/static/guest-list.js?v=20261128-bar-clear-1"
SITE = "https://omnitrackr.xyz"
FIRST_PUBLISHED = "2026-10-16"
HUB_TITLE = "If you liked it: what to watch, play and read next"
HUB_DESCRIPTION = ("Finished something you loved? Guides to what to watch, play, read or hear next "
                   "after Interstellar, Stranger Things, Breaking Bad, Jujutsu Kaisen, Frieren and more.")
GROUP_HEADINGS = {"movie": "After a movie", "tv": "After a TV show", "anime": "After an anime",
                  "game": "After a game", "book": "After a book", "album": "After an album"}
FORMAT_PLURALS = {"movie": "movies", "tv": "TV shows", "anime": "anime", "game": "games", "book": "books", "album": "albums"}


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _paragraphs(values) -> str:
    return "".join(f"<p>{_e(value)}</p>" for value in values)


def _long_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%B %d, %Y").replace(" 0", " ")


def _details(db: Session) -> dict:
    """{pool id: {"url", "image"}} for picks with a public title page (never raises)."""
    try:
        return pick.title_details(title_search.index(db))
    except Exception:
        return {}


def _anchor_page(db: Session, anchor: dict):
    """The anchor's own title page (url, image) when members track it."""
    try:
        wanted = (anchor["kind"], title_pages.slugify(anchor["title"]))
        best = None
        for entry in title_search.index(db):
            if (entry["kind"], entry["base"]) == wanted and (best is None or entry["members"] > best["members"]):
                best = entry
        return (f"/titles/{best['kind']}/{best['slug']}", best.get("image")) if best else (None, None)
    except Exception:
        return None, None


def _meta_line(item: dict) -> str:
    parts = [title_pages.KINDS[item["kind"]][3]]
    if item["year"]:
        parts.append(str(item["year"]))
    if item["creator"]:
        parts.append(item["creator"])
    return " · ".join(parts)


def _save_button(entry: dict, signed_in: bool) -> str:
    if signed_in:
        return (f'<button type="button" class="button yl-save" data-liked-add="{_e(entry["id"])}">'
                'Add to my library</button>')
    return (f'<button type="button" class="button yl-save" aria-pressed="false" data-guest-kind="{_e(entry["kind"])}" '
            f'data-guest-slug="{_e(entry["slug"])}" data-guest-title="{_e(entry["title"])}">'
            '<span class="yl-when-off">Save to my list</span><span class="yl-when-on">Saved to your list ✓</span></button>')


def _pick_html(index: int, item: dict, threads: list, details: dict, signed_in: bool) -> str:
    entry = if_you_liked.pool_entry(item)
    detail = details.get(entry["id"], {}) if entry else {}
    image = title_pages._safe_image(detail.get("image"))
    art = (f'<img class="yl-pick__art" src="{_e(image)}" alt="" width="96" height="144" loading="lazy" '
           'decoding="async" referrerpolicy="no-referrer">' if image
           else guide_layout.drawn_cover("yl-pick", item["title"], item.get("kind", "")))
    title_link = (f'<a class="yl-pick__link" href="{_e(detail["url"])}">See the title page</a>'
                  if detail.get("url") else "")
    save = _save_button(entry, signed_in) if entry else ""
    thread = threads[item["match"]][0]
    anchor_id = "pick-" + title_pages.slugify(item["title"])
    return (
        f'<article class="pick yl-pick" id="{_e(anchor_id)}">'
        f'<div class="yl-pick__head">{art}<div><p class="eyebrow">{index:02d} / {_e(_meta_line(item))}</p>'
        f'<h3>{_e(item["title"])}</h3><p class="yl-pick__match">Matches: {_e(thread)}</p></div></div>'
        f'<p class="yl-pick__why">{_e(item["why"])}</p><p>{_e(item["note"])}</p>'
        f'<p class="caveat">{_e(item["caveat"])}</p>'
        f'<div class="yl-pick__actions">{save}{title_link}</div>'
        '<p class="yl-pick__status" data-liked-status role="status" aria-live="polite"></p></article>'
    )


def _guest_bar(signed_in: bool) -> str:
    if signed_in:
        return ""
    return ('<div class="yl-bar" data-guest-bar hidden><p class="yl-bar__count" data-guest-count role="status" aria-live="polite"></p>'
            '<a class="button" href="/#signup" data-liked-signup>Save my list, free →</a></div>')


def _head(signed_in: bool, ads: bool) -> str:
    head = f'<link rel="stylesheet" href="/static/if-you-liked.css?v={CSS_VERSION}">'
    if not signed_in:
        head += f'<script src="{GUEST_LIST_JS}" defer></script>'
    head += f'<script src="/static/if-you-liked.js?v={JS_VERSION}" defer></script>'
    if ads and not signed_in:
        head += '<script src="/static/ad-loader.js" defer></script>'
    return head


def _faq_html(faq) -> str:
    if not faq:
        return ""
    answers = "".join(f'<h3>{_e(question)}</h3><p>{_e(answer)}</p>' for question, answer in faq)
    return (f'<section id="questions" class="editorial yl-faq" aria-labelledby="questions-heading">'
            f'<h2 id="questions-heading">Questions</h2>{answers}</section>')


def guide_content(slug: str, entry: dict, details: dict, anchor_url, signed_in: bool) -> str:
    anchor = entry["anchor"]
    kind_label = title_pages.KINDS[anchor["kind"]][3]
    reviewed = entry["reviewed"]
    threads = entry["threads"]
    anchor_link = (f' · <a href="{_e(anchor_url)}">{_e(anchor["title"])} on OmniTrackr</a>' if anchor_url else "")
    formats = ", ".join(FORMAT_PLURALS[kind] for kind in if_you_liked.formats(entry))
    parts = [
        '<article class="trail-guide yl-guide">',
        f'<header class="hero hero--guide"><a href="{if_you_liked.BASE_PATH}">← Every "If you liked" guide</a>',
        f'<p class="eyebrow">IF YOU LIKED · {_e(kind_label.upper())}</p>',
        f'<h1>If you liked {_e(anchor["title"])}</h1><p class="guide-deck">{_e(entry["summary"])}</p>',
        '<p class="guide-byline">By <a href="/about">OmniTrackr</a> · Updated ',
        f'<time datetime="{_e(reviewed)}">{_e(_long_date(reviewed))}</time>{anchor_link}</p>',
        '<nav class="guide-jump" aria-label="On this page"><a href="#what-it-did">What made it work</a>',
        '<a href="#picks">The picks</a><a href="#where-to-start">Where to start</a>',
        '<a href="#questions">Questions</a>' if entry.get("faq") else '',
        '<a href="#method">How we chose</a></nav></header>',
        f'<div class="guide-intro">{_paragraphs(entry["lead"])}</div>',
        '<section id="what-it-did" class="yl-threads" aria-labelledby="threads-heading">',
        f'<p class="eyebrow">WHAT WE MATCHED ON</p><h2 id="threads-heading">What {_e(anchor["title"])} does well</h2><ol>',
    ]
    for name, text in threads:
        parts.append(f'<li><strong>{_e(name)}</strong><span>{_e(text)}</span></li>')
    parts.extend([
        '</ol></section>',
        '<section id="picks" aria-labelledby="picks-heading"><p class="eyebrow">THE PICKS</p>',
        f'<h2 id="picks-heading">{len(entry["picks"])} things to try next</h2>',
        f'<p class="yl-section-intro">Across {_e(formats)}. Each pick says which of the three it matches, what it does '
        'differently, and one thing to know before you start.'
        + ('' if signed_in else ' Save any of them to a list, no account needed.') + '</p>',
        '<div class="picks yl-picks">',
    ])
    for index, item in enumerate(entry["picks"], 1):
        parts.append(_pick_html(index, item, threads, details, signed_in))
    parts.extend([
        '</div></section>', _guest_bar(signed_in),
        '<section id="where-to-start" class="editorial yl-start"><h2>Where to start</h2>', _paragraphs(entry["start"]),
        '<p>Whatever you pick, give it a fair start: the first half hour of a film, two episodes of a show, the opening '
        'chapters of a book or the first hour of a game. Then decide.</p></section>',
        _faq_html(entry.get("faq") or ()),
        '<section class="guide-related" aria-labelledby="related-heading"><p class="eyebrow">MORE GUIDES</p>',
        '<h2 id="related-heading">If you liked something else</h2><div class="guide-related-grid">',
    ])
    for other in if_you_liked.related(slug):
        target = GUIDES[other]
        parts.append(f'<article><h3><a href="{if_you_liked.path(other)}">If you liked {_e(target["anchor"]["title"])}</a></h3>'
                     f'<p>{_e(target["summary"])}</p></article>')
    parts.extend([
        '</div></section>',
        '<section id="method" class="guide-sources yl-method" aria-labelledby="method-heading">',
        '<h2 id="method-heading">How we chose</h2>',
        f'<p>Prepared by OmniTrackr and reviewed by the site owner before publishing. We started from what makes {_e(anchor["title"])} '
        'work for the people who love it, then looked for titles that share at least one of those qualities, '
        'deliberately across formats, because a game or a book can carry the same feeling in a different way. '
        'Facts were checked against public sources; the comparisons and caveats are editorial opinion.</p>',
        '<p>These picks are not rankings, sponsored placements or anyone\'s private ratings. Running times, episode counts and '
        'availability vary by edition and region. Links go to OmniTrackr title pages, not shops.</p>',
        f'<p class="muted">First published {_e(_long_date(FIRST_PUBLISHED))}. Checked {_e(_long_date(reviewed))}. '
        '<a href="/contact">Suggest a pick or send a correction</a> · <a href="/content-quality">Editorial standards</a> · '
        '<a href="/pick">Pick for me</a></p></section></article>',
    ])
    return "".join(parts)


def _structured(slug: str, entry: dict) -> dict:
    url = SITE + if_you_liked.path(slug)
    return {
        "@context": "https://schema.org", "@type": "Article",
        "headline": f"If you liked {entry['anchor']['title']}", "description": entry["summary"],
        "datePublished": FIRST_PUBLISHED, "dateModified": entry["reviewed"],
        "mainEntityOfPage": url, "url": url, "inLanguage": "en-US",
        "author": {"@type": "Organization", "name": "OmniTrackr", "url": SITE + "/about"},
        "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": SITE + "/"},
        "about": {"@type": "CreativeWork", "name": entry["anchor"]["title"]},
        "mainEntity": {"@type": "ItemList", "numberOfItems": len(entry["picks"]), "itemListElement": [
            {"@type": "ListItem", "position": index, "name": item["title"],
             "url": f"{url}#pick-{title_pages.slugify(item['title'])}"}
            for index, item in enumerate(entry["picks"], 1)
        ]},
    }


# The hub's own reading, below the list of guides: how a guide is put together, and how to work out
# what you liked about something before looking for more of it. Written for the hub, not repeated on
# the guides themselves.
HUB_METHOD = (
    '<section class="editorial hub-notes" id="how-a-guide-is-made" aria-labelledby="yl-method-heading">'
    '<h2 id="yl-method-heading">How a guide is put together</h2>'
    '<p>Each guide starts with a question asked before any titles: what do the people who love this actually love '
    'about it? Fans of Breaking Bad rarely say "chemistry". They talk about watching an ordinary man become someone '
    'else one decision at a time, and about consequences that keep arriving long after the choice that caused them. '
    'Those answers become the two or three threads at the top of every guide, and each pick has to share at least one.</p>'
    '<p>A few rules keep the lists honest:</p>'
    '<ul>'
    '<li><strong>At least three formats.</strong> A game or a novel gets weighed against the obvious shows, because the '
    'feeling you are after does not care what screen or page it arrives on.</li>'
    '<li><strong>A caveat for every pick.</strong> Slow pacing, a weak last season, a long running time, violence you '
    'may want to know about. If the caveat describes exactly what you dislike, skip that pick. That is what it is for.</li>'
    '<li><strong>Old is fine.</strong> Nothing is included for being new or popular this week, and several picks are '
    'decades old.</li>'
    '<li><strong>No endings.</strong> Where a comparison would give away a twist, the guide describes the feeling instead.</li>'
    '<li><strong>One place to start.</strong> Every guide ends with a single suggestion per format, for when you want '
    'one answer rather than seven.</li>'
    '</ul></section>'
)

HUB_FINDING = (
    '<section class="editorial hub-notes" id="what-you-liked" aria-labelledby="yl-liked-heading">'
    '<h2 id="yl-liked-heading">Work out what you liked before you look for more</h2>'
    '<p>Most "if you liked" lists match on genre: another crime drama after Breaking Bad, another space film after '
    'Interstellar. That works when the genre was the point. Often it was not, and a second crime drama with none of '
    'the same patience feels like a cover version. A few questions help separate a story\'s premise from the thing '
    'that kept you watching:</p>'
    '<ol>'
    '<li><strong>Which scene would you rewatch tonight?</strong> The answer usually names a mood, such as dread, '
    'warmth or awe, or a kind of character, more precisely than any genre label.</li>'
    '<li><strong>Was it the pace?</strong> A slow, patient story and a fast one in the same genre have little in common. '
    'If you loved how little happened in an episode, look for "episodic" or "slice of life", not the same setting.</li>'
    '<li><strong>Was it who made it?</strong> Writers, directors, composers and animation studios carry their habits from '
    'one project to the next. Following a showrunner or a studio is one of the more reliable ways to find a next favourite.</li>'
    '<li><strong>Was it how it ended?</strong> If the last act is what stayed with you, look for finished works known for '
    'landing their endings, and be wary of anything still running.</li>'
    '<li><strong>Would the source do it?</strong> Many of the shows in these guides began as manga, novels or games. '
    'The original often gives you more of the same world at a different rhythm, and sometimes a different ending.</li>'
    '</ol>'
    '<h3>Trying a pick without losing an evening</h3>'
    '<p>First episodes carry the most setup, so give a series two or three before deciding, and a novel around fifty '
    'pages. An album is the quickest test: one full listen, start to finish, with shuffle off. For a game, an hour or '
    'two usually shows whether its main loop suits you, and many have a free demo. On Steam, a game bought in the last '
    'fourteen days and played for less than two hours can normally be refunded, which makes an honest try cheaper '
    'than it looks.</p>'
    '<p>If none of the guides here fits, <a href="/pick">Pick for me</a> suggests one title at a time from all of them '
    'and the <a href="/discover">Discover trails</a>, which are organised by mood rather than by a single title. To '
    'suggest a title for a new guide, use the <a href="/contact">contact page</a>.</p>'
    '</section>'
)


def _threads_table() -> str:
    """Every guide's threads in one table, so a reader can choose a guide by what it matches on."""
    rows = "".join(
        f'<tr><th scope="row"><a href="{if_you_liked.path(slug)}">{_e(entry["anchor"]["title"])}</a></th>'
        f'<td>{_e(" · ".join(thread[0] for thread in entry["threads"]))}</td>'
        f'<td>{len({item["kind"] for item in entry["picks"]})}</td></tr>'
        for slug, entry in GUIDES.items()
    )
    return (
        '<section class="editorial hub-notes" id="what-each-guide-follows" aria-labelledby="yl-threads-heading">'
        '<h2 id="yl-threads-heading">What each guide follows</h2>'
        '<p>The threads are what the picks in a guide have in common. Two guides with the same kind of title can follow '
        'quite different threads, so this is the quickest way to choose between them.</p>'
        '<div class="hub-table-wrap"><table class="hub-table"><thead><tr><th scope="col">After</th>'
        '<th scope="col">The picks share</th><th scope="col">Formats</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div></section>'
    )


@router.get(if_you_liked.BASE_PATH, include_in_schema=False)
def if_you_liked_index(request: Request, db: Session = Depends(get_db)):
    groups = []
    for kind in if_you_liked.KIND_ORDER:
        slugs = [slug for slug, entry in GUIDES.items() if entry["anchor"]["kind"] == kind]
        if not slugs:
            continue
        cards = []
        for slug in slugs:
            entry = GUIDES[slug]
            _, image = _anchor_page(db, entry["anchor"])
            image = title_pages._safe_image(image)
            art = (f'<img src="{_e(image)}" alt="" width="72" height="108" loading="lazy" decoding="async" referrerpolicy="no-referrer">'
                   if image else f'<span class="yl-card__initial" aria-hidden="true">{_e(entry["anchor"]["title"][:1])}</span>')
            picks = " · ".join(item["title"] for item in entry["picks"][:4])
            cards.append(
                f'<li><a class="yl-card" href="{if_you_liked.path(slug)}"><span class="yl-card__art">{art}</span>'
                f'<span class="yl-card__text"><strong>If you liked {_e(entry["anchor"]["title"])}</strong>'
                f'<span>{len(entry["picks"])} picks, including {_e(picks)}</span></span></a></li>'
            )
        groups.append(f'<section class="yl-group" aria-labelledby="yl-{kind}"><h2 id="yl-{kind}">{_e(GROUP_HEADINGS[kind])}</h2>'
                      f'<ul class="yl-cards">{"".join(cards)}</ul></section>')
    content = (
        '<header class="hero"><p class="eyebrow">IF YOU LIKED</p><h1>Loved it? Here is what to try next.</h1>'
        '<p>Guides to what to watch, play, read or hear after a title you loved. Each one names what made it '
        'work, then picks things that share it, across movies, shows, anime, games, books and music.</p></header>'
        + "".join(groups)
        + '<section class="editorial yl-why"><h2>Why mix formats?</h2><p>The feeling you are chasing after a great story is rarely tied to '
          'its format. The awe of Interstellar can come back in a puzzle game, and the grief at the heart of Frieren lives '
          'in a novel about an English butler. Every guide includes at least three formats, with a caveat for each pick so '
          'you know what you are getting into.</p></section>'
        + _threads_table() + HUB_METHOD + HUB_FINDING
    )
    structured = {
        "@context": "https://schema.org", "@type": "CollectionPage", "name": HUB_TITLE, "description": HUB_DESCRIPTION,
        "url": SITE + if_you_liked.BASE_PATH, "inLanguage": "en-US",
        "isPartOf": {"@type": "WebSite", "name": "OmniTrackr", "url": SITE + "/"},
        "mainEntity": {"@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "position": index, "name": f"If you liked {entry['anchor']['title']}",
             "url": SITE + if_you_liked.path(slug)}
            for index, (slug, entry) in enumerate(GUIDES.items(), 1)
        ]},
    }
    response = page(HUB_TITLE, HUB_DESCRIPTION, if_you_liked.BASE_PATH, content, structured_data=structured,
                    head=f'<link rel="stylesheet" href="/static/if-you-liked.css?v={CSS_VERSION}">')
    response.headers["Cache-Control"] = "public, max-age=600"
    return response


@router.get(if_you_liked.BASE_PATH + "/{slug}", include_in_schema=False)
def if_you_liked_guide(slug: str, request: Request, db: Session = Depends(get_db)):
    entry = if_you_liked.guide(slug)
    if entry is None:
        raise HTTPException(404, "Guide not found")
    signed_in = bool(request.cookies.get(AUTH_COOKIE_NAME))
    anchor_url, _ = _anchor_page(db, entry["anchor"])
    content = guide_content(slug, entry, _details(db), anchor_url, signed_in)
    response = page(entry["search_title"], entry["summary"], if_you_liked.path(slug), content,
                    structured_data=_structured(slug, entry), head=_head(signed_in, ads=True))
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response
