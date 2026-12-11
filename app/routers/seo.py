"""
SEO endpoints for the OmniTrackr API.
"""
import os
import json
import threading
import time
from datetime import datetime
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import and_, func

from .. import models, release_radar
from ..dependencies import get_db
from ..discover_guides import GUIDES
from ..page_hints import SPECULATION_RULES, SPECULATION_RULES_PATH
from .. import review_quality
from ..review_quality import AD_MIN_REVIEW_WORDS, MIN_INDEXED_LISTING_REVIEWS, evaluate_public_review, word_count
from .collections import _approval_is_current, _collection_is_searchable, _media_lookup_for_collections
from .reviews import _current_state_hides_review

router = APIRouter(tags=["seo"])
SITEMAP_CACHE_SECONDS = 15 * 60
_sitemap_cache = {"at": 0.0, "parts": None, "refreshing": False}
_sitemap_lock = threading.Lock()


def _sitemap_cache_enabled() -> bool:
    # Tests change data between requests and expect the sitemap to follow at once.
    return os.getenv("TESTING", "").lower() != "true"


PUBLIC_REVIEW_MIN_CHARS = int(os.getenv("PUBLIC_REVIEW_MIN_CHARS", "80"))
PUBLIC_REVIEW_DETAIL_MIN_CHARS = int(os.getenv("PUBLIC_REVIEW_DETAIL_MIN_CHARS", "240"))
REVIEW_CATEGORY_MODELS = (
    ("movie", models.Movie),
    ("tv_show", models.TVShow),
    ("anime", models.Anime),
    ("video_game", models.VideoGame),
    ("music", models.Music),
    ("book", models.Book),
    ("manga", models.Manga),
    ("podcast", models.Podcast),
    ("audiobook", models.Audiobook),
)
# A sitemap is a recommendation, not an inventory dump. Supporting pages remain
# reachable through navigation, while this list concentrates crawling on the
# public experiences with a distinct purpose and a complete answer of their own.
CORE_SITEMAP_PATHS = (
    ("/", "weekly", "1.0"),
    ("/about", "monthly", "0.7"),
    ("/faq", "monthly", "0.7"),
    ("/guides", "monthly", "0.75"),
    ("/compare", "monthly", "0.7"),
    ("/demo", "monthly", "0.8"),
    ("/media-tracking", "monthly", "0.85"),
    ("/export-import-guide", "monthly", "0.75"),
    ("/switch", "monthly", "0.75"),
    ("/review-guidelines", "monthly", "0.75"),
    ("/sample-library", "monthly", "0.8"),
    ("/pick", "weekly", "0.7"),
    ("/tonight", "monthly", "0.6"),
    ("/together", "monthly", "0.6"),
    ("/break", "monthly", "0.6"),
    ("/swap", "monthly", "0.6"),
    ("/yearbook", "monthly", "0.6"),
    ("/time-capsule", "monthly", "0.6"),
    ("/know-me", "monthly", "0.6"),
    ("/tier-list", "monthly", "0.7"),
    ("/top-nine", "monthly", "0.7"),
    ("/hot-takes", "monthly", "0.7"),
    ("/bracket", "monthly", "0.7"),
    ("/binge-calculator", "monthly", "0.7"),
    ("/if-you-liked", "monthly", "0.75"),
    ("/best-of", "weekly", "0.75"),
    ("/essentials", "monthly", "0.8"),
    ("/in-order", "monthly", "0.75"),
    ("/halloween", "weekly", "0.75"),
    ("/holidays", "weekly", "0.75"),
    ("/holidays/gifts", "weekly", "0.75"),
    ("/holidays/black-friday", "weekly", "0.75"),
    ("/holidays/christmas", "weekly", "0.75"),
    ("/holidays/thanksgiving", "weekly", "0.75"),
    ("/holidays/reading-and-listening", "weekly", "0.75"),
    ("/valentines-day", "weekly", "0.75"),
    ("/daily", "daily", "0.8"),
    ("/movie-tracker", "monthly", "0.75"),
    ("/tv-show-tracker", "monthly", "0.75"),
    ("/anime-tracker", "monthly", "0.75"),
    ("/game-tracker", "monthly", "0.75"),
    ("/book-tracker", "monthly", "0.75"),
    ("/manga-tracker", "monthly", "0.75"),
    ("/podcast-tracker", "monthly", "0.75"),
    ("/audiobook-tracker", "monthly", "0.75"),
    ("/music-tracker", "monthly", "0.75"),
    ("/use-cases", "monthly", "0.7"),
)


def _database_parts(db: Session) -> list[str]:
    """Sitemap entries that come from member data: reviews, collections, guides, title pages, profiles."""
    base_url = os.getenv("SITE_URL", "https://omnitrackr.xyz")
    sitemap_parts = []
    try:
        user_query = db.query(models.User.id).filter(models.User.is_active == True)
        public_detail_review_filter = lambda model_cls: and_(
            model_cls.review.isnot(None),
            model_cls.review != "",
            model_cls.review_public == True,
            func.length(func.trim(model_cls.review)) >= PUBLIC_REVIEW_DETAIL_MIN_CHARS,
            model_cls.user_id.in_(user_query)
        )

        review_changed = {}

        def visible_search_ready(category, candidates):
            item_ids = [item.id for item in candidates]
            state_map = {
                state.item_id: state
                for state in db.query(models.PublicReviewState).filter(
                    models.PublicReviewState.category == category,
                    models.PublicReviewState.item_id.in_(item_ids),
                ).all()
            } if item_ids else {}
            for item_id, state in state_map.items():
                if state.updated_at:
                    review_changed[(category, item_id)] = state.updated_at
            return [
                item for item in candidates
                if (item.title or "").strip() and evaluate_public_review(
                    item.review, PUBLIC_REVIEW_MIN_CHARS, PUBLIC_REVIEW_DETAIL_MIN_CHARS
                ).search_ready
                and not _current_state_hides_review(state_map.get(item.id), category, item)
            ]

        def page_worthy(items):
            # Review pages are listed only when the review carries the page alone (see reviews._review_is_indexable).
            return [item for item in items if word_count(item.review) >= AD_MIN_REVIEW_WORDS]

        search_ready_total = 0
        for category, model_cls in REVIEW_CATEGORY_MODELS:
            category_candidates = db.query(model_cls).filter(
                public_detail_review_filter(model_cls)
            ).limit(200).all()
            ready = visible_search_ready(category, category_candidates)
            ready_count = len(ready)
            search_ready_total += ready_count
            if ready_count >= review_quality.MIN_INDEXED_CATEGORY_REVIEWS:
                # The listing changes when one of its reviews does.
                newest = max((review_changed[(category, item.id)] for item in ready
                              if (category, item.id) in review_changed), default=None)
                lastmod = f"\n    <lastmod>{newest.date().isoformat()}</lastmod>" if newest else ""
                sitemap_parts.append(f"""  <url>
    <loc>{base_url}/reviews?category={category}</loc>{lastmod}
    <changefreq>daily</changefreq>
    <priority>0.72</priority>
  </url>""")
        
        # One loop per media type; lastmod is when the public review last changed
        # (PublicReviewState.updated_at). With no record of that the entry has no
        # lastmod at all, since a date that always says "today" teaches Google to
        # ignore every lastmod in the file.
        review_limit = 600
        for category, model_cls in REVIEW_CATEGORY_MODELS:
            candidates = db.query(model_cls).filter(
                public_detail_review_filter(model_cls)
            ).limit(review_limit // 6).all()
            for review in page_worthy(visible_search_ready(category, candidates)):
                changed = review_changed.get((category, review.id))
                lastmod = f"\n    <lastmod>{changed.date().isoformat()}</lastmod>" if changed else ""
                sitemap_parts.append(f"""  <url>
    <loc>{base_url}/reviews/{review.id}?category={category}</loc>{lastmod}
    <changefreq>monthly</changefreq>
    <priority>0.6</priority>
  </url>""")

        if search_ready_total >= MIN_INDEXED_LISTING_REVIEWS:
            sitemap_parts.append(
                f"  <url><loc>{base_url}/reviews</loc><changefreq>daily</changefreq>"
                "<priority>0.8</priority></url>"
            )

        approved_collections = db.query(models.Collection).options(selectinload(models.Collection.items)).join(
            models.User, models.Collection.user_id == models.User.id
        ).filter(
            models.Collection.is_public == True,
            models.Collection.moderation_status != "rejected",
            models.User.is_active == True,
            func.length(func.trim(models.Collection.description)) >= 300,
        ).order_by(models.Collection.published_at.desc()).limit(500).all()
        collection_media = _media_lookup_for_collections(db, approved_collections)
        eligible_collection_count = 0
        for collection in approved_collections:
            if not _approval_is_current(collection, db, collection_media):
                continue
            available_count = sum(
                1 for item in collection.items
                if (collection.user_id, item.category, item.item_id) in collection_media
            )
            if available_count >= 3:
                eligible_collection_count += 1
                # In the gallery, but too little of the owner's own writing for search (see collection_quality).
                if not _collection_is_searchable(collection, db, collection_media):
                    continue
                # The list's own dates; it is re-approved whenever its content changes.
                changed = max((moment for moment in (collection.approved_at, collection.published_at, collection.created_at)
                               if moment), default=None)
                lastmod = f"<lastmod>{changed.date().isoformat()}</lastmod>" if changed else ""
                sitemap_parts.append(
                    f"  <url><loc>{base_url}/collections/public/{collection.id}</loc>"
                    f"{lastmod}<changefreq>monthly</changefreq><priority>0.65</priority></url>"
                )
        if eligible_collection_count >= 3:
            sitemap_parts.append(
                f"  <url><loc>{base_url}/collections/explore</loc><changefreq>daily</changefreq><priority>0.8</priority></url>"
            )
    except Exception:
        pass
    
    from ..discover_catalog import published_editions
    sitemap_parts.append(f"<url><loc>{base_url}/discover</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>")
    # Browse shelves: written pages with a live chart on top (see app/browse.py).
    from .. import browse
    sitemap_parts.append(f"<url><loc>{base_url}{browse.path()}</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>")
    for browse_kind in browse.KINDS:
        sitemap_parts.append(f"<url><loc>{base_url}{browse.path(browse_kind)}</loc><changefreq>daily</changefreq><priority>0.8</priority></url>")
    for slug, edition in published_editions().items():
        sitemap_parts.append(
            f"<url><loc>{base_url}/discover/monthly/{slug}</loc>"
            f"<lastmod>{edition.get('reviewed', edition['published_date'])}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.75</priority></url>"
        )
    # Monthly challenge guides that have started; future months stay unpublished.
    from .. import challenges
    challenge_months = challenges.public_months()
    if challenge_months:
        sitemap_parts.append(f"<url><loc>{base_url}/challenges</loc><changefreq>monthly</changefreq><priority>0.7</priority></url>")
    for month in challenge_months:
        sitemap_parts.append(
            f"<url><loc>{base_url}/challenges/{challenges.slug_for(month)}</loc>"
            f"<lastmod>{challenges.CHALLENGES[month]['published']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.7</priority></url>"
        )
    # New Year challenge guides from their opening day (December 1 of the year before).
    from .. import new_year_challenge
    for year, edition in new_year_challenge.EDITIONS.items():
        if new_year_challenge.is_public(year):
            sitemap_parts.append(
                f"<url><loc>{base_url}{new_year_challenge.path(year)}</loc>"
                f"<lastmod>{edition['published']}</lastmod>"
                "<changefreq>weekly</changefreq><priority>0.75</priority></url>"
            )
    # The December advent calendar from opening day; the one-door share pages are never listed.
    from .. import advent_calendar
    advent_year = advent_calendar.current_year()
    if advent_year is not None:
        sitemap_parts.append(
            f"<url><loc>{base_url}{advent_calendar.BASE_PATH}</loc>"
            f"<lastmod>{max(advent_calendar.edition(advent_year)['published'], advent_calendar.edition(advent_year)['reviewed'])}</lastmod>"
            "<changefreq>daily</changefreq><priority>0.8</priority></url>"
        )
    # December bingo from opening day; shared cards and invite pages are never listed.
    from .. import bingo
    bingo_year = bingo.current_year()
    if bingo_year is not None:
        bingo_edition = bingo.edition(bingo_year)
        sitemap_parts.append(
            f"<url><loc>{base_url}{bingo.BASE_PATH}</loc>"
            f"<lastmod>{max(bingo_edition['published'], bingo_edition['reviewed'])}</lastmod>"
            "<changefreq>weekly</changefreq><priority>0.7</priority></url>"
        )
    # Awards season: the calendar and one written page per show. Shared ballots are never listed.
    from .. import awards, awards_data
    sitemap_parts.append(
        f"<url><loc>{base_url}{awards.BASE_PATH}</loc><lastmod>{awards_data.SEASON['reviewed']}</lastmod>"
        "<changefreq>weekly</changefreq><priority>0.8</priority></url>"
    )
    for awards_slug, awards_show in awards.ordered():
        sitemap_parts.append(
            f"<url><loc>{base_url}{awards.path(awards_slug)}</loc><lastmod>{awards_show['reviewed']}</lastmod>"
            "<changefreq>weekly</changefreq><priority>0.75</priority></url>"
        )
    # OmniTrackr Daily: the archive and each finished puzzle, only if past puzzles are indexed
    # (daily.INDEX_PAST_PUZZLES). Today's answer always stays off the sitemap.
    from .. import daily
    daily_numbers = daily.archive_numbers()
    if daily_numbers and daily.archive_indexable():
        sitemap_parts.append(f"<url><loc>{base_url}/daily/archive</loc><changefreq>daily</changefreq><priority>0.6</priority></url>")
    for number in (daily_numbers if daily.INDEX_PAST_PUZZLES else []):
        sitemap_parts.append(
            f"<url><loc>{base_url}/daily/{number}</loc><lastmod>{daily.date_for(number).isoformat()}</lastmod>"
            "<changefreq>yearly</changefreq><priority>0.5</priority></url>"
        )
    # Only the completed editorial guides join the search inventory. Shorter
    # trails remain available to readers without being submitted for indexing.
    for slug, guide in GUIDES.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}/discover/{slug}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.75</priority></url>"
        )
    # "If you liked" guides: hand-written, complete pages.
    from .. import if_you_liked
    from ..if_you_liked_guides import GUIDES as LIKED_GUIDES
    for slug, guide in LIKED_GUIDES.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{if_you_liked.path(slug)}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.75</priority></url>"
        )
    # Best-of-the-year lists: hand-written, complete pages, updated through the year.
    from .. import best_of
    from ..best_of_guides import GUIDES as BEST_OF_GUIDES
    for slug, guide in BEST_OF_GUIDES.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{best_of.path(slug)}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>weekly</changefreq><priority>0.75</priority></url>"
        )
    # The Essential 100: one hand-written canon list per format (shared counts under it are noindex).
    from .. import essentials
    for fmt, data in essentials.lists().items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{essentials.path(fmt)}</loc>"
            f"<lastmod>{data['reviewed']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.8</priority></url>"
        )
    # Release guides: hand-written picks from a month's (or a season's) new releases, live from their publish date.
    from .. import new_releases
    release_guides = new_releases.published()
    if release_guides:
        sitemap_parts.append(f"<url><loc>{base_url}{new_releases.BASE_PATH}</loc><changefreq>weekly</changefreq><priority>0.75</priority></url>")
    for slug, guide in release_guides.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{new_releases.path(slug)}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>weekly</changefreq><priority>0.75</priority></url>"
        )
    # "Switch from X" guides: one hand-written page per service the Import Studio reads.
    from .. import switch_guides
    for slug, guide in switch_guides.GUIDES.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{switch_guides.path(slug)}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.7</priority></url>"
        )
    # The site's own brackets: written pages anyone can vote in.
    from ..bracket_house import HOUSE as HOUSE_BRACKETS
    for slug in HOUSE_BRACKETS:
        sitemap_parts.append(f"<url><loc>{base_url}/bracket/{slug}</loc><changefreq>daily</changefreq>"
                             "<priority>0.7</priority></url>")
    # "In order" guides: hand-written, complete pages.
    from .. import in_order
    from ..in_order_guides import GUIDES as ORDER_GUIDES
    for slug, guide in ORDER_GUIDES.items():
        sitemap_parts.append(
            f"<url><loc>{base_url}{in_order.path(slug)}</loc>"
            f"<lastmod>{guide['reviewed']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.75</priority></url>"
        )
    # "How long does it take" guides: hand-written, with a checked part-by-part breakdown.
    from .. import binge_calculator
    from ..binge_guides import GUIDES as BINGE_GUIDES
    for slug, guide in BINGE_GUIDES.items():
        if binge_calculator.is_indexable(guide):
            sitemap_parts.append(
                f"<url><loc>{base_url}{binge_calculator.path(slug)}</loc>"
                f"<lastmod>{guide['reviewed']}</lastmod>"
                "<changefreq>monthly</changefreq><priority>0.7</priority></url>"
            )
    # Title pages join only when they have real substance (see title_pages.is_indexable).
    try:
        from .titles import sitemap_entries
        from .. import title_pages
        title_paths = sitemap_entries(db)
        if len(title_pages.reviewed_titles(db)) >= 8:
            sitemap_parts.append(f"<url><loc>{base_url}/titles</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>")
        for path in title_paths:
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><changefreq>weekly</changefreq><priority>0.65</priority></url>")
        # Member charts join once enough titles have member ratings to rank (see title_charts).
        from .. import title_charts
        for path in title_charts.indexable_paths(db):
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><changefreq>daily</changefreq><priority>0.7</priority></url>")
    except Exception:
        pass
    # Trending pages join once enough titles are named for the period (see trending.indexable_paths).
    try:
        from .. import trending
        for path in trending.indexable_paths(db):
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><changefreq>daily</changefreq><priority>0.7</priority></url>")
    except Exception:
        db.rollback()
    # People and studio pages join once members have rated and reviewed enough of the work (people_pages.is_indexable).
    try:
        from .. import people_pages
        from .people import directory_is_indexable
        for entity, directory_path in (("person", "/people"), ("studio", "/studios")):
            if directory_is_indexable(db, entity):
                sitemap_parts.append(f"<url><loc>{base_url}{directory_path}</loc><changefreq>weekly</changefreq><priority>0.6</priority></url>")
        for path in people_pages.sitemap_paths(db):
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><changefreq>weekly</changefreq><priority>0.6</priority></url>")
    except Exception:
        db.rollback()
    # Title discussions join once a thread carries as much member writing as an indexed review.
    try:
        from .. import title_discussions
        for path, active in title_discussions.sitemap_paths(db):
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><lastmod>{active.date().isoformat()}</lastmod>"
                                 "<changefreq>weekly</changefreq><priority>0.5</priority></url>")
    except Exception:
        db.rollback()
    # Weekly roundups join once a week has enough releases and write-up (see weekly_roundup.is_indexable).
    try:
        from .. import weekly_roundup
        roundup_weeks = [(monday, payload, final) for monday, payload, final in weekly_roundup.weeks(db)
                         if weekly_roundup.is_indexable(payload, monday)]
        if roundup_weeks:
            sitemap_parts.append(f"<url><loc>{base_url}{weekly_roundup.ARCHIVE_PATH}</loc><lastmod>{roundup_weeks[0][0].isoformat()}</lastmod>"
                                 "<changefreq>weekly</changefreq><priority>0.7</priority></url>")
        for monday, payload, final in roundup_weeks:
            lastmod = max((payload.get("built_at") or "")[:10], monday.isoformat())
            sitemap_parts.append(f"<url><loc>{base_url}{weekly_roundup.path(monday)}</loc><lastmod>{lastmod}</lastmod>"
                                 f"<changefreq>{'yearly' if final else 'daily'}</changefreq><priority>{'0.55' if final else '0.75'}</priority></url>")
    except Exception:
        db.rollback()
    # Public profiles join only when the member opted in and the page has original content.
    try:
        from .. import public_profiles
        for path in public_profiles.sitemap_paths(db):
            sitemap_parts.append(f"<url><loc>{base_url}{path}</loc><changefreq>weekly</changefreq><priority>0.4</priority></url>")
    except Exception:
        pass
    return sitemap_parts


def _refresh_database_parts() -> None:
    """Rebuild the member-data entries on a worker thread with its own session."""
    from ..database import SessionLocal

    def run():
        db = SessionLocal()
        try:
            parts = _database_parts(db)
            with _sitemap_lock:
                _sitemap_cache["parts"] = parts
                _sitemap_cache["at"] = time.monotonic()
        except Exception as error:
            print(f"Sitemap refresh failed: {error}")
        finally:
            db.close()
            with _sitemap_lock:
                _sitemap_cache["refreshing"] = False

    threading.Thread(target=run, name="sitemap-refresh", daemon=True).start()


def _cached_database_parts(db: Session) -> list[str]:
    """The member-data entries, rebuilt at most every SITEMAP_CACHE_SECONDS.

    Building them reads every public review and checks hundreds of title pages (half a
    minute on a large library), and crawlers fetch the sitemap often. Only the first
    request after a restart waits for a build. After that an expired copy is still
    served while one rebuild runs on a worker thread, so a crawler never sits through it.
    """
    if not _sitemap_cache_enabled():
        return _database_parts(db)
    with _sitemap_lock:
        if _sitemap_cache["parts"] is None:
            _sitemap_cache["parts"] = _database_parts(db)
            _sitemap_cache["at"] = time.monotonic()
        elif (time.monotonic() - _sitemap_cache["at"] >= SITEMAP_CACHE_SECONDS
              and not _sitemap_cache["refreshing"]):
            _sitemap_cache["refreshing"] = True
            _refresh_database_parts()
        return _sitemap_cache["parts"]


@router.get("/sitemap.xml")
async def get_sitemap(request: Request = None, db: Session = Depends(get_db)):
    """Generate and serve sitemap.xml for SEO."""
    base_url = os.getenv("SITE_URL", "https://omnitrackr.xyz")
    today = datetime.now().strftime('%Y-%m-%d')
    sitemap_parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, changefreq, priority in CORE_SITEMAP_PATHS:
        sitemap_parts.append(
            f"  <url><loc>{base_url}{path}</loc><changefreq>{changefreq}</changefreq>"
            f"<priority>{priority}</priority></url>"
        )
    
    # Release Radar pages are listed only when their cached data makes them
    # indexable (a cold cache is warmed in the background for the next crawl).
    radar_client = getattr(request.app.state, "external_api_client", None) if request else None
    featured_total = 0
    radar_parts = []
    for radar_category in release_radar.CATEGORY_ORDER:
        featured = release_radar.featured_window(radar_category)
        for window in release_radar.allowed_windows(radar_category):
            if window.start < featured.start:
                continue
            cached = release_radar.CACHE.peek(window)
            count = len(cached.get("items", [])) if cached else 0
            if window == featured:
                featured_total += count
                if cached is None and radar_client is not None:
                    release_radar.CACHE.warm(radar_client, window)
            if count >= release_radar.MIN_INDEXABLE_ITEMS and release_radar.INDEX_CATEGORY_PAGES:
                path = f"/release-radar/{radar_category}" if window == featured else f"/release-radar/{radar_category}/{window.slug}"
                changefreq, priority = ("daily", "0.8") if window == featured else ("weekly", "0.6")
                radar_parts.append(
                    f"  <url><loc>{base_url}{path}</loc><lastmod>{today}</lastmod>"
                    f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
                )
    if release_radar.INDEX_OVERVIEW and featured_total >= release_radar.MIN_INDEXABLE_ITEMS:
        sitemap_parts.append(f"  <url><loc>{base_url}/release-radar</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq><priority>0.85</priority></url>")
    sitemap_parts.extend(radar_parts)

    # Off the event loop: building these entries reads the database for seconds on a cold cache.
    sitemap_parts.extend(await run_in_threadpool(_cached_database_parts, db))
    sitemap_parts.append("</urlset>")
    sitemap = "\n".join(sitemap_parts)
    
    return Response(content=sitemap, media_type="application/xml")


@router.get(SPECULATION_RULES_PATH, include_in_schema=False)
async def speculation_rules():
    """The prefetch rules public pages point to in their Speculation-Rules header (page_hints.py)."""
    return Response(content=json.dumps(SPECULATION_RULES, separators=(",", ":")),
                     media_type="application/speculationrules+json",
                     headers={"Cache-Control": "public, max-age=86400"})


@router.get("/robots.txt")
async def get_robots():
    site_url = os.getenv("SITE_URL", "https://omnitrackr.xyz")
    
    robots = f"""User-agent: Mediapartners-Google
Allow: /

User-agent: AdsBot-Google
Allow: /

User-agent: AdsBot-Google-Mobile
Allow: /

User-agent: *
Allow: /
Allow: /ads.txt
Allow: /sellers.json
Disallow: /auth/
Disallow: /api/
Disallow: /share
Disallow: /account/
Disallow: /friends
Disallow: /movies/
Disallow: /tv-shows/
Disallow: /anime/
Disallow: /video-games/
Disallow: /music/
Disallow: /books/
Disallow: /manga/
Disallow: /podcasts/
Disallow: /audiobooks/
Disallow: /statistics/
Disallow: /custom-tabs/
Disallow: /export/
Disallow: /import/
Disallow: /notifications/
Disallow: /profile-pictures/
Disallow: /custom-tab-posters/
Disallow: /static/profile_pictures/
Disallow: /docs
Disallow: /redoc
Disallow: /openapi.json
Disallow: /credentials.js
Disallow: /static/credentials.js

Sitemap: {site_url}/sitemap.xml
"""
    
    return Response(content=robots, media_type="text/plain")


@router.get("/ads.txt")
@router.head("/ads.txt")
async def get_ads_txt():
    publisher_id = os.getenv("ADSENSE_PUBLISHER_ID", "pub-7271682066779719")
    ads_txt = f"google.com, {publisher_id}, DIRECT, f08c47fec0942fa0\n"
    return Response(
        content=ads_txt,
        media_type="text/plain",
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Robots-Tag": "noindex",
        },
    )


@router.get("/sellers.json")
async def get_sellers_json():
    """Serve sellers.json for ad transparency and verification."""
    publisher_id = os.getenv("ADSENSE_PUBLISHER_ID", "pub-7271682066779719")
    site_domain = os.getenv("SITE_DOMAIN", "omnitrackr.xyz")
    
    sellers_data = {
        "sellers": [
            {
                "seller_id": publisher_id,
                "name": "OmniTrackr",
                "domain": site_domain,
                "seller_type": "PUBLISHER"
            }
        ],
        "version": 1
    }
    
    return Response(
        content=json.dumps(sellers_data, indent=2),
        media_type="application/json",
        headers={"X-Robots-Tag": "noindex"},
    )


@router.get("/llms.txt")
@router.get("/.well-known/ai.txt")
async def get_llms_txt():
    """Serve llms.txt/ai.txt for AI model discovery and site understanding."""
    base_url = os.getenv("SITE_URL", "https://omnitrackr.xyz")
    
    from .. import new_year_challenge
    new_year = new_year_challenge.current_year()
    new_year_line = (
        f"The New Year challenge at {base_url}{new_year_challenge.path(new_year)} lets members pledge how many titles in "
        "each format they want to finish that year, with advice on picking a number and a table of what each format "
        "typically costs in hours a week.\n" if new_year else ""
    )
    from .. import advent_calendar
    advent_line = (
        f"The December advent calendar at {base_url}{advent_calendar.BASE_PATH} opens one door a day from December 1 "
        "to 24, each with one written pick across the nine formats, how long it takes and a caveat.\n"
        if advent_calendar.current_year() else ""
    )
    from .. import bingo
    bingo_line = (
        f"December bingo at {base_url}{bingo.BASE_PATH} is a 5x5 card of 24 things to do in December, such as finish "
        "a film, finish something from before 1990 or log something on Christmas Eve. A member's squares fill in from "
        "their own library and journal.\n"
        if bingo.current_year() else ""
    )
    from .. import new_releases
    release_examples = [f"{base_url}{new_releases.path(slug)}" for slug in list(new_releases.published())[:2]]
    release_line = (
        f"Release guides at {base_url}{new_releases.BASE_PATH} pick the new movies, TV, games, anime and books worth "
        f"your time each month or season (for example {' and '.join(release_examples)}), with when and where each one "
        "comes out, why it made the list, what to catch up on first and one thing to know before committing.\n"
        if release_examples else ""
    )
    llms_content = f"""# OmniTrackr - Media Collection Tracker

## About
OmniTrackr is a free web application for tracking and organizing movies, TV shows, anime, video games, music, books, manga, podcasts, and audiobooks. Users can rate, review, and analyze their media collection with comprehensive statistics, beautiful posters and cover art, and social features.

## Key Pages
- Home: {base_url}/
- About: {base_url}/about
- FAQ: {base_url}/faq
- Guides: {base_url}/guides
- Compare media trackers: {base_url}/compare
- Media tracking use cases: {base_url}/use-cases
- Changelog: {base_url}/changelog
- TV show tracker guide: {base_url}/tv-show-tracker
- Game tracker guide: {base_url}/game-tracker
- Movie tracker guide: {base_url}/movie-tracker
- Anime tracker guide: {base_url}/anime-tracker
- Book tracker guide: {base_url}/book-tracker
- Manga tracker guide: {base_url}/manga-tracker
- Podcast tracker guide: {base_url}/podcast-tracker
- Audiobook tracker guide: {base_url}/audiobook-tracker
- Music tracker guide: {base_url}/music-tracker
- Media statistics guide: {base_url}/media-statistics
- Export and import guide: {base_url}/export-import-guide
- Switching guide (Letterboxd, IMDb, Goodreads, StoryGraph, MyAnimeList, Kitsu, AniList, Trakt, Steam, Spotify, podcast apps, Rate Your Music, Libib): {base_url}/switch, with one page per service such as {base_url}/switch/letterboxd and {base_url}/switch/spotify
- Media tracker setup checklist: {base_url}/media-tracker-checklist
- Media tracking templates: {base_url}/tracking-templates
- Media review guidelines: {base_url}/review-guidelines
- Sample library: {base_url}/sample-library
- Demo library: {base_url}/demo
- Media tracking hub: {base_url}/media-tracking
- Roadmap: {base_url}/roadmap
- Terms: {base_url}/terms
- Contact: {base_url}/contact
- Privacy Policy: {base_url}/privacy
- Advertising Policy: {base_url}/advertising
- Editorial Standards: {base_url}/content-quality
- Corrections and Updates: {base_url}/corrections
- HTML Site Map: {base_url}/site-map
- Public Reviews: {base_url}/reviews
- Community Collections: {base_url}/collections/explore

## Features
- Track movies, TV shows, anime, video games, music, books, manga, podcasts, and audiobooks
- Rate and review media with detailed reviews
- Statistics dashboard with comprehensive analytics
- Export/import data in JSON format
- Automatic poster fetching from OMDB, Jikan, and RAWG APIs
- Friends and social features
- Real-time notifications
- Account management with privacy controls

## Content Types
- Movies: User reviews and ratings for films
- TV Shows: Reviews and ratings for television series
- Anime: Reviews and ratings for anime series
- Video Games: Reviews and ratings for video games
- Music: Reviews and ratings for albums and artists
- Books: Reviews and ratings for books
- Manga: Reviews and ratings for manga, manhwa and manhua
- Podcasts: Reviews and ratings for podcast shows
- Audiobooks: Reviews and ratings for audiobooks, including the narrator

## Public Content
Public reviews are available at {base_url}/reviews and individual review pages at {base_url}/reviews/[id]?category=[category]. OmniTrackr also publishes evergreen guidance at {base_url}/faq, {base_url}/guides, {base_url}/media-tracking, {base_url}/compare, {base_url}/use-cases, {base_url}/movie-tracker, {base_url}/tv-show-tracker, {base_url}/anime-tracker, {base_url}/game-tracker, {base_url}/music-tracker, {base_url}/book-tracker, {base_url}/media-statistics, {base_url}/export-import-guide, {base_url}/media-tracker-checklist, {base_url}/tracking-templates, and {base_url}/review-guidelines, a demo library at {base_url}/demo, a sample media library at {base_url}/sample-library, a human-readable site map at {base_url}/site-map, product updates at {base_url}/changelog and {base_url}/roadmap, ad transparency at {base_url}/advertising, editorial standards at {base_url}/content-quality, and a log of corrections to the guides at {base_url}/corrections.
Release Radar at {base_url}/release-radar lists upcoming movies (Wikidata), TV premieres (TVmaze), the current anime season (AniList), and new video games (RAWG), refreshed every few hours, with one-click tracking for members.
"If you liked" guides at {base_url}/if-you-liked recommend what to watch, play, read or hear after a well-loved title (for example {base_url}/if-you-liked/interstellar), across formats, with why each pick fits and a caveat.
Seasonal picks at {base_url}/halloween sort horror and spooky movies, shows, anime, games, books and music by fright level, from family-friendly to properly frightening, with a caveat for each. Holiday picks at {base_url}/holidays cover Thanksgiving, Christmas and winter in the same six formats, sorted by festive level, from snowy stories with no holiday at all to full tinsel. The Christmas 2026 guide at {base_url}/holidays/christmas lists every new Christmas film, TV special and album of 2026 with its date and where to find it, then has twenty picks: five of the new films, five Christmas episodes of long-running shows (The Simpsons, Seinfeld, The Office, Community and The Bear), and ten older picks for Christmas Eve and the week after in films, books, an audiobook, albums and games. The Thanksgiving weekend guide at {base_url}/holidays/thanksgiving has twenty picks across all nine formats for the four days of the long weekend, from audiobooks for the drive to party games for after dinner. The December reading and listening guide at {base_url}/holidays/reading-and-listening has twenty books, audiobooks, podcasts, manga and albums for wrapping, travelling, the week after Christmas and late at night. The holiday gift guide at {base_url}/holidays/gifts has four gift ideas for each kind of fan (movies, TV, anime, games, music, books, manga, podcasts and audiobooks), each with what to check before buying, and members can turn their library into a gift list to share with family. The Valentine's Day picks at {base_url}/valentines-day have thirty-six picks for four kinds of Valentine's night (a night in as a couple, Galentine's with friends, a night on your own and a long-distance night apart), one in each of the nine formats on every shelf, each with a romance level from one to five and a caveat, plus a dated calendar of the new love stories around Valentine's Day 2027. The Black Friday guide at {base_url}/holidays/black-friday says, format by format, which box sets, games, manga, records, books and audiobooks tend to get cheaper on Black Friday and Cyber Monday and which rarely do, with the 2026 dates and five checks to make before buying.
"In order" guides at {base_url}/in-order give the best order to watch, read and play a franchise (for example {base_url}/in-order/star-wars), with release order, story order, what each entry adds and what is optional.
Weekly release roundups at {base_url}/new-this-week (archive at {base_url}/new-this-week/archive) list each week's new movies, TV premieres, anime and games from Release Radar, with a short write-up calculated from that data and anonymous totals of what OmniTrackr members finished that week. Past weeks are kept unchanged.
{release_line}Trending charts at {base_url}/trending (and {base_url}/trending/month, plus one per format such as {base_url}/trending/movie) rank the titles OmniTrackr members added, started and finished most in the last 7 or 30 days, compared with the period before. They use anonymous totals only and name a title once at least two members picked it up.

The Essential 100 at {base_url}/essentials has nine hand-written lists of 100 all-time essential titles each (films, TV shows, anime, games, books, albums, manga, podcasts and audiobooks, for example {base_url}/essentials/movies or {base_url}/essentials/anime), in date order, with why each title matters, where to start and how long it takes. Each list is also a checklist: visitors can tick what they have finished and share the count.
Best-of-the-year lists at {base_url}/best-of pick the best new movies, TV shows, anime, games, books, albums, manga, podcasts and audiobooks of each year (for example {base_url}/best-of/2026/movies or {base_url}/best-of/2026/audiobooks), with release details, why each pick made the list, a caveat and the sources checked.
{new_year_line}{advent_line}{bingo_line}Pick for me at {base_url}/pick suggests one editorially chosen movie, TV show, anime, game, book or album at a time, with the reason it was chosen and a caveat.
OmniTrackr Daily at {base_url}/daily is a free daily guessing game: one movie, TV show, anime, game, book or album a day, guessed from six clues, with past puzzles, answers and editors' notes at {base_url}/daily/archive.
The tier list maker at {base_url}/tier-list ranks movies, TV shows, anime, games, books or albums from S to D in the browser and saves the board as an image; boards are never stored on the server.
The top nine maker at {base_url}/top-nine turns the nine films, shows, games, albums, books and other titles someone loved most in a year into a 3x3 grid, with a 1080x1440 picture for a feed post, a 1080x1920 story picture and a link where friends tap the squares they have seen too. It works without an account.
Hot takes at {base_url}/hot-takes lets anyone write three to seven opinions about films, shows, games, books or music and share the link; friends answer each take with Agree, No way or Haven't seen it and only then see how everyone else voted, and each take gets a temperature from the share of people who disagreed. It works without an account.
The bracket maker at {base_url}/bracket lets anyone put 4, 8 or 16 films, shows, games, albums or books head to head and send the link to a group; everyone votes on each matchup, round by round, until one title is left. The site runs its own brackets with written notes on every entrant, such as {base_url}/bracket/christmas-movies.
The binge calculator at {base_url}/binge-calculator works out how many hours a TV show, anime, film series, book series, audiobook or game takes, and either the finish date at a chosen pace or the daily time needed to finish by a chosen date. "How long does it take" guides (for example {base_url}/binge-calculator/breaking-bad and {base_url}/binge-calculator/harry-potter) give hand-checked lengths season by season, book by book or film by film, with what the total leaves out. The break planner at {base_url}/break fills days off (Thanksgiving weekend, Christmas to New Year's, the US long weekends or any dates up to sixteen days) from a member's own library, day by day, with how much time each day has; its guide explains how to plan a long weekend of shows, films, books and games, and visitors can try it on a sample list.

Automatically qualified member collections are browsable at {base_url}/collections/explore. Share-ready collections that miss the stricter discovery checks remain available only by direct link and stay outside the search index. Gallery collections are only listed in the sitemap and open to search engines once their owner has written about 150 words across the introduction and the notes. Version-bound reports can temporarily unlist a collection without deleting it.

## Quality and Advertising Boundaries
- Public ad-eligible pages are intended to be original, useful, and readable before signup.
- The private authenticated app shell, account settings, editing forms, import/export controls, password flows, and private user libraries are not ad placement surfaces.
- Public review directory pages default to substantial opt-in reviews; standalone review detail pages require longer review text before they are indexed, added to the sitemap, or treated as ad-eligible.
- Empty API documentation, private account routes, generated docs, and utility endpoints are kept out of public search inventory.
- Advertising, content quality, privacy, and site-map pages explain how OmniTrackr separates public informational content from private account data.

## Contact
Email: omnitrackr@gmail.com
Website: {base_url}
"""
    
    return Response(
        content=llms_content,
        media_type="text/plain",
        headers={"X-Robots-Tag": "noindex"},
    )

