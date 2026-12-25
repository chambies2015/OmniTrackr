"""
Entry point for the OmniTrackr API.
Provides CRUD endpoints for managing movies and TV shows.
"""
from . import memory

memory.tune_allocator()  # Before anything else here starts a thread.

import asyncio
import hashlib
import os
import re
import httpx
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from slowapi import Limiter
from sqlalchemy.orm import Session, undefer

from .integer_bounds import PositiveDatabaseId, SQL_INTEGER_MAX
from . import crud, schemas, models, dashboard_assets, error_pages
from .database import Base, SessionLocal, engine
from .site_chrome import apply_app_chrome, apply_site_chrome
from .reader_pages import enhance as enhance_reader_page
from .csp import nonce_html_response, strict_html_response
from .auth import AUTH_COOKIE_NAME, clear_auth_cookie, decode_access_token
from .migrations import run_migrations
from .compression import CompressionMiddleware
from .middleware import SecurityHeadersMiddleware, BotFilterMiddleware, CSRFProtectionMiddleware, RequestBodyLimitMiddleware, UploadAuthenticationMiddleware, RateLimitMiddleware
from .site_traffic import RECORDER as TRAFFIC_RECORDER, SiteTrafficMiddleware
from .html_finish import HtmlFinishMiddleware
from .slash_redirects import PermanentSlashRedirectMiddleware
from .head_requests import HeadAsGetMiddleware
from . import digest as digest_emails
from . import funnel, start_flow
from .dependencies import get_db, get_current_user, get_optional_current_user
from .routers import browse as browse_router
from .routers import (
    auth,
    account,
    friends,
    notifications,
    movies,
    tv_shows,
    anime,
    video_games,
    music,
    books,
    manga,
    podcasts,
    audiobooks,
    statistics,
    export_import,
    proxy,
    seo,
    static,
    custom_tabs,
    reviews,
    next_up,
    completion_moments,
    activity,
    progress,
    collections,
    discover,
    release_radar,
    import_studio,
    recommendations,
    site_stats,
    for_you,
    titles,
    profiles,
    pwa,
    supporters,
    year_in_review,
)

Base.metadata.create_all(bind=engine)

run_migrations()

@asynccontextmanager
async def lifespan(application: FastAPI):
    """Own pooled network resources and lightweight startup maintenance."""
    from . import editorial_collections, release_radar as radar_data
    radar_data.bind_event_loop(asyncio.get_running_loop())
    from . import browse as browse_data
    browse_data.bind_event_loop(asyncio.get_running_loop())
    application.state.external_api_client = httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=5.0),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        follow_redirects=False,
    )
    try:
        db = SessionLocal()
        try:
            expired_count = crud.expire_friend_requests(db)
            if expired_count > 0:
                print(f"Expired {expired_count} old friend requests on startup")
        finally:
            db.close()
    except Exception as e:
        print(f"Error expiring friend requests on startup: {e}")
    try:
        db = SessionLocal()
        try:
            refreshed = editorial_collections.refresh_copy(db)
            if refreshed:
                print(f"Updated wording on {len(refreshed)} editor collections on startup")
        finally:
            db.close()
    except Exception as e:
        print(f"Error updating editor collection wording on startup: {e}")

    digest_task = None
    title_task = None
    announcement_task = None
    if digest_emails.enabled_for_process():
        digest_task = asyncio.create_task(digest_emails.digest_loop(application))
    from . import announcements
    if announcements.enabled_for_process():
        announcement_task = asyncio.create_task(announcements.announcement_loop(application))
    from . import comeback
    comeback_task = None
    if comeback.enabled_for_process():
        comeback_task = asyncio.create_task(comeback.comeback_loop(application))
    from . import welcome_emails
    welcome_task = None
    if welcome_emails.enabled_for_process():
        welcome_task = asyncio.create_task(welcome_emails.welcome_loop(application))
    from . import check_in
    check_in_task = None
    if check_in.enabled_for_process():
        check_in_task = asyncio.create_task(check_in.check_in_loop(application))
    from . import week_one
    week_one_task = None
    if week_one.emails_enabled():
        week_one_task = asyncio.create_task(week_one.week_one_loop(application))
    from . import backlog_draw
    backlog_draw_task = None
    if backlog_draw.emails_enabled():
        backlog_draw_task = asyncio.create_task(backlog_draw.backlog_draw_loop(application))
    from . import your_week
    your_week_task = None
    if your_week.emails_enabled():
        your_week_task = asyncio.create_task(your_week.your_week_loop(application))
    from . import winter_quests
    winter_quests_task = None
    if winter_quests.emails_enabled():
        winter_quests_task = asyncio.create_task(winter_quests.winter_quests_loop(application))
    from . import together
    together_task = None
    if together.emails_enabled():
        together_task = asyncio.create_task(together.together_loop(application))
    from . import break_plan
    break_task = None
    if break_plan.emails_enabled():
        break_task = asyncio.create_task(break_plan.break_plan_loop(application))
    from . import pick_swap
    swap_task = None
    if pick_swap.loop_enabled():
        swap_task = asyncio.create_task(pick_swap.swap_loop(application))
    from . import yearbook
    yearbook_task = None
    if yearbook.loop_enabled():
        yearbook_task = asyncio.create_task(yearbook.yearbook_loop(application))
    from . import time_capsule
    time_capsule_task = None
    if time_capsule.loop_enabled():
        time_capsule_task = asyncio.create_task(time_capsule.time_capsule_loop(application))
    from . import year_fill
    year_fill_task = None
    if year_fill.enabled_for_process():
        year_fill_task = asyncio.create_task(year_fill.year_fill_loop(application))
    from . import streaming_services
    streaming_task = None
    if streaming_services.enabled_for_process():
        streaming_task = asyncio.create_task(streaming_services.streaming_loop(application))
    from . import web_push
    push_task = None
    if web_push.dispatch_enabled():
        push_task = asyncio.create_task(web_push.push_loop(application))
    from . import episode_calendar
    episode_task = None
    if episode_calendar.enabled_for_process():
        episode_task = asyncio.create_task(episode_calendar.sweep_loop(application))
    roundup_task = None
    if os.getenv("TESTING", "").lower() != "true":
        title_task = asyncio.create_task(titles.warm_loop(application))
        from .routers import weekly_roundup as weekly_roundup_router
        roundup_task = asyncio.create_task(weekly_roundup_router.roundup_loop(application))
    try:
        yield
    finally:
        for task in (digest_task, title_task, announcement_task, comeback_task, welcome_task, push_task, roundup_task,
                     episode_task, check_in_task, week_one_task, backlog_draw_task, your_week_task, streaming_task,
                     together_task, swap_task, break_task, yearbook_task, year_fill_task, time_capsule_task,
                     winter_quests_task):
            if task is not None:
                task.cancel()
        await application.state.external_api_client.aclose()
        try:
            TRAFFIC_RECORDER.flush()  # Keep the last minute of page-view counts.
        except Exception:
            pass


app = FastAPI(
    title="OmniTrackr API",
    description="Manage your movies, TV shows, anime, video games, music, books, manga, podcasts, and audiobooks",
    version="0.1.0",
    lifespan=lifespan,
)

def client_address(request: Request) -> str:
    """The visitor's address for rate limits (see visitor_identity.client_address).

    On Render every request reaches the app from an internal load balancer, so
    limits keyed on the socket address were shared by all visitors. The header
    rules live in visitor_identity so report counting uses the same address.
    """
    from .visitor_identity import client_address as visitor_address
    return visitor_address(request)


if os.getenv("TESTING", "").lower() == "true":
    limiter = Limiter(key_func=lambda: "test", enabled=False)
else:
    limiter = Limiter(key_func=client_address)
app.state.limiter = limiter
error_pages.install(app)


def bind_rate_limited_endpoint(route, endpoint) -> None:
    """Replace both the visible endpoint and FastAPI's captured request callable."""
    route.endpoint = endpoint
    if hasattr(route, "dependant"):
        route.dependant.call = endpoint


app.add_middleware(memory.PictureGateMiddleware)
app.add_middleware(memory.MemoryLogMiddleware)
app.add_middleware(RequestBodyLimitMiddleware)
app.add_middleware(UploadAuthenticationMiddleware)
app.add_middleware(CSRFProtectionMiddleware)
# Inside compression so it sees plain HTML: poster-sized game covers and breadcrumb data.
app.add_middleware(PermanentSlashRedirectMiddleware)
app.add_middleware(HtmlFinishMiddleware)
app.add_middleware(CompressionMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BotFilterMiddleware)
app.add_middleware(RateLimitMiddleware)
# Between rate limits and traffic counting: HEAD runs as GET inside, and traffic never counts HEAD.
app.add_middleware(HeadAsGetMiddleware)
app.add_middleware(SiteTrafficMiddleware)

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()

# Trust pages (privacy, terms, contact, editorial standards) stay indexable so search and ad
# reviewers see the same site identity a visitor does; they are still left out
# of the sitemap. The source-checked comparison is original reference content.
INDEXABLE_PUBLIC_TEMPLATES = {
    "about.html",
    "compare.html",
    "contact.html",
    "content_quality.html",
    "corrections.html",
    "demo.html",
    "export_import_guide.html",
    "faq.html",
    "guides.html",
    "media_tracking.html",
    "review_guidelines.html",
    "sample_library.html",
    "switch.html",
    # One "Switch from X" guide per service the Import Studio reads (app/switch_guides.py).
    "switch_source.html",
    "privacy.html",
    "reviews.html",
    "terms.html",
    # The category tracker guides and use cases answer the searches people actually
    # type ("anime tracker", "game backlog tracker"). Indexed since October 2026,
    # but still outside AD_ELIGIBLE_TEMPLATES, so ad inventory is unchanged.
    "movie_tracker.html",
    "tv_show_tracker.html",
    "anime_tracker.html",
    "game_tracker.html",
    "book_tracker.html",
    "manga_tracker.html",
    "podcast_tracker.html",
    "audiobook_tracker.html",
    "music_tracker.html",
    "use_cases.html",
}

# Ads are limited to the small set of pages that provide a complete experience
# without an account.  Directory, policy, release-note, and overlapping guide
# pages remain useful and linked, but are not treated as advertising inventory.
AD_ELIGIBLE_TEMPLATES = {
    "export_import_guide.html",
    "media_tracking.html",
    "review_guidelines.html",
    "sample_library.html",
}

NOFOLLOW_PUBLIC_TEMPLATES: set = set()


def inject_adsense_account_meta(html: str) -> str:
    publisher_id = os.getenv("ADSENSE_PUBLISHER_ID", "pub-7271682066779719")
    account = publisher_id if publisher_id.startswith("ca-") else f"ca-{publisher_id}"
    if "google-adsense-account" in html or "</head>" not in html:
        return html
    meta = f'  <meta name="google-adsense-account" content="{account}">\n'
    return html.replace("</head>", f"{meta}</head>", 1)


def inject_public_ad_loader(html: str, template_name: str, request: Request | None = None) -> str:
    if template_name not in AD_ELIGIBLE_TEMPLATES:
        return html
    if request and request.cookies.get(AUTH_COOKIE_NAME):
        return html
    if "/static/ad-loader.js" in html or "</head>" not in html:
        return html
    loader = '  <script src="/static/ad-loader.js" defer></script>\n'
    return html.replace("</head>", f"{loader}</head>", 1)


def apply_public_search_policy(html: str, template_name: str) -> tuple[str, bool]:
    """Keep useful supporting pages accessible without diluting search inventory."""
    indexable = template_name in INDEXABLE_PUBLIC_TEMPLATES
    if indexable:
        return html, True

    directive = "noindex, nofollow" if template_name in NOFOLLOW_PUBLIC_TEMPLATES else "noindex, follow"
    noindex_meta = f'<meta name="robots" content="{directive}">'
    robots_pattern = r'<meta\s+name=["\']robots["\']\s+content=["\'][^"\']*["\']\s*/?>'
    if re.search(robots_pattern, html, flags=re.IGNORECASE):
        html = re.sub(robots_pattern, noindex_meta, html, count=1, flags=re.IGNORECASE)
    elif "</head>" in html:
        html = html.replace("</head>", f"  {noindex_meta}\n</head>", 1)
    return html, False


def strict_template_response(template_name: str, request: Request | None = None, replacements: dict | None = None,
                             reader_page=None):
    html_file = os.path.join(os.path.dirname(__file__), "templates", template_name)
    if os.path.exists(html_file):
        with open(html_file, "r", encoding="utf-8") as file:
            source = file.read()
            for marker, value in (replacements or {}).items():
                source = source.replace(marker, value)
            html, indexable = apply_public_search_policy(
                enhance_reader_page(apply_site_chrome(source), template_name, reader_page), template_name)
            html = inject_adsense_account_meta(html)
            response = strict_html_response(inject_public_ad_loader(html, template_name, request))
            response.headers["Vary"] = "Cookie"
            if not indexable:
                response.headers["X-Robots-Tag"] = (
                    "noindex, nofollow" if template_name in NOFOLLOW_PUBLIC_TEMPLATES else "noindex, follow"
                )
            return response
    return None


GOOGLE_G_SVG = (
    '<svg class="auth-google__logo" viewBox="0 0 18 18" width="18" height="18" aria-hidden="true" focusable="false">'
    '<path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62z"/>'
    '<path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18z"/>'
    '<path fill="#FBBC05" d="M3.97 10.72A5.4 5.4 0 0 1 3.68 9c0-.6.1-1.18.29-1.72V4.95H.96A9 9 0 0 0 0 9c0 1.45.35 2.83.96 4.05l3.01-2.33z"/>'
    '<path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58z"/>'
    '</svg>'
)


def google_signin_html(label: str, signup: bool = False) -> str:
    """The "Sign up / Log in with Google" button shown above the email forms."""
    marker = " data-google-signup" if signup else ""
    return (
        f'<a class="auth-google" href="/auth/google/start" rel="nofollow" data-google-signin{marker}>{GOOGLE_G_SVG}'
        f'<span>{label}</span></a><p class="auth-or"><span>or use your email</span></p>'
    )


def hero_signup_html(google: bool) -> str:
    """The quieter sign-up row under the homepage search.

    Searching for a title and saving it is the hero's main action (the save bar then
    offers sign-up); this row is for visitors who already know they want an account.
    The email button opens the sign-up form in a pop-up (public-landing.js).
    """
    if not google:
        return (
            '<p class="lp-hero__alt">Already sure? '
            '<button type="button" class="lp-linkbtn" data-action="show-register-form" data-hero-signup>Create a free library</button>'
            ' or <a href="/demo">try the demo</a> first.</p>'
        )
    return (
        '<div class="lp-hero__alt"><span class="lp-hero__alt-label">Already sure?</span>'
        f'<a class="lp-btn lp-btn--google lp-btn--compact" href="/auth/google/start" rel="nofollow" data-google-signin data-google-signup data-hero-signup>{GOOGLE_G_SVG}'
        '<span>Continue with Google</span></a>'
        '<button type="button" class="lp-btn lp-btn--ghost lp-btn--compact" data-action="show-register-form" data-hero-signup>Sign up with email</button>'
        '<a class="lp-hero__alt-demo" href="/demo">or try the demo</a></div>'
    )


def savebar_signup_html(google: bool) -> str:
    """Sign-up buttons on the bar that appears once a guest has saved a title."""
    email = ('<button type="button" class="lp-btn lp-btn--primary lp-btn--small" data-action="show-register-form">'
             f'{"Use email" if google else "Keep my list, free"}</button>')
    if not google:
        return email
    return (f'<a class="lp-btn lp-btn--google lp-btn--small" href="/auth/google/start" rel="nofollow" data-google-signin data-google-signup>{GOOGLE_G_SVG}'
            '<span><span class="lp-savebar__wide">Continue with </span>Google</span></a>' + email)


def shelf_signup_html(google: bool) -> str:
    """Sign-up buttons in the homepage's "Your library" panel (guest_picks.shelf_html)."""
    email = ('<button type="button" class="lp-btn lp-btn--small '
             f'{"lp-btn--ghost" if google else "lp-btn--primary"}" data-action="show-register-form" data-shelf-signup>'
             f'{"Use email" if google else "Create a free account"}</button>')
    if not google:
        return email
    return ('<a class="lp-btn lp-btn--google lp-btn--small" href="/auth/google/start" rel="nofollow" data-google-signin data-google-signup data-shelf-signup>'
            f'{GOOGLE_G_SVG}<span>Continue with Google</span></a>' + email)


HOME_CTA_COPY = {
    "tour": ("That could be your library by tonight.", "Free, private until you share it, and you can export everything whenever you like."),
    "tools": ("Keep what you find.", "Your picks, polls and plans save to one library, across all nine formats."),
}


def home_cta_html(google: bool, where: str) -> str:
    """A sign-up row between homepage sections; data-home-cta says which one was pressed."""
    title, note = HOME_CTA_COPY[where]
    google_button = (f'<a class="lp-btn lp-btn--google" href="/auth/google/start" rel="nofollow" data-google-signin data-google-signup data-home-cta="{where}">'
                     f'{GOOGLE_G_SVG}<span>Continue with Google</span></a>') if google else ""
    email_label = "Sign up with email" if google else "Create a free account"
    email_class = "lp-btn--ghost" if google else "lp-btn--primary"
    return (
        f'<div class="lp-cta lp-cta--{where}"><div class="lp-cta__copy"><p class="lp-cta__title">{title}</p><p class="lp-cta__note">{note}</p></div>'
        f'<div class="lp-cta__actions">{google_button}'
        f'<button type="button" class="lp-btn {email_class}" data-action="show-register-form" data-home-cta="{where}">{email_label}</button></div></div>'
    )


def season_link_html() -> str:
    """The seasonal hub tile in the homepage's no-account row: the running season, else the next one."""
    from datetime import datetime
    from . import seasonal
    from .seasonal_guides import SEASONS
    today = datetime.utcnow().date()
    slug = seasonal.current(today)
    if slug is None:
        def next_start(entry):
            start, _ = seasonal._bounds(entry, today.year)
            return start if start >= today else seasonal._bounds(entry, today.year + 1)[0]
        slug = min(SEASONS, key=lambda key: next_start(SEASONS[key]))
    entry = SEASONS[slug]
    return (f'<li><a class="lp-try" href="{entry["path"]}"><span class="lp-try__kicker">Seasonal</span>'
            f'<strong>{entry["name"]} picks</strong><span>Films, shows, games and books for the season</span></a></li>')


def _warm_homepage_sections() -> None:
    """Rebuild the homepage's cached database sections when they are due, off the event loop.

    Each rebuild reads every public review and the most popular titles (seconds on a
    large library). Run inline, it stalled every other request while it ran.
    """
    from . import guest_picks, landing_proof
    for section in (guest_picks.homepage_section, landing_proof.homepage_section, landing_proof.hero_section,
                    landing_proof.pulse_section):
        try:
            section()
        except Exception:
            pass  # public_root_html() leaves the section out, as before.


def public_root_html(html: str, request: Request | None = None) -> str:
    """Return the standalone public landing experience without the private app shell.

    The dashboard and its empty tables used to be sent to every anonymous visitor and
    hidden only with CSS. A dedicated public template is clearer for visitors and
    crawlers, while signed-in visitors still receive the complete dashboard unchanged.
    The previous extraction path remains as a safe fallback for incomplete deployments.
    """
    public_template = os.path.join(os.path.dirname(__file__), "templates", "public_landing.html")
    if os.path.exists(public_template):
        with open(public_template, "r", encoding="utf-8") as file:
            page = file.read()
        if "<!--RELEASE_RADAR_STRIP-->" in page:
            strip = ""
            try:
                client = getattr(request.app.state, "external_api_client", None) if request else None
                strip = release_radar.home_strip_html(client)
            except Exception:
                strip = ""  # The homepage never depends on third-party release data.
            page = page.replace("<!--RELEASE_RADAR_STRIP-->", strip, 1)
        if "<!--GUEST_PICKS-->" in page:
            try:
                from . import guest_picks
                picks_html = guest_picks.homepage_section()
            except Exception:
                picks_html = ""  # The homepage never depends on this section.
            page = page.replace("<!--GUEST_PICKS-->", picks_html, 1)
        if "<!--LATEST_GUIDES-->" in page:
            try:
                from . import editorial_index
                guides_html = editorial_index.homepage_section()
            except Exception:
                guides_html = ""  # The homepage never depends on this section.
            page = page.replace("<!--LATEST_GUIDES-->", guides_html, 1)
        if "<!--COMMUNITY_PROOF-->" in page:
            try:
                from . import landing_proof
                proof_html = landing_proof.homepage_section()
            except Exception:
                proof_html = ""  # The homepage never depends on this section.
            page = page.replace("<!--COMMUNITY_PROOF-->", proof_html, 1)
        if "<!--HERO_PROOF-->" in page:
            try:
                from . import landing_proof
                hero_proof = landing_proof.hero_section()
            except Exception:
                hero_proof = ""  # The homepage never depends on this line.
            page = page.replace("<!--HERO_PROOF-->", hero_proof, 1)
        if "<!--HERO_NEWS-->" in page:
            try:
                from . import friend_tools, top_nine
                pills = [pill for pill in (top_nine.hero_link_html(), friend_tools.hero_link_html()) if pill]
                hero_news = f'<p class="lp-hero__news">{"".join(pills)}</p>' if pills else ""
            except Exception:
                hero_news = ""  # The homepage never depends on this line.
            page = page.replace("<!--HERO_NEWS-->", hero_news, 1)
        if "<!--HOME_PULSE-->" in page:
            try:
                from . import landing_proof
                pulse = landing_proof.pulse_section()
            except Exception:
                pulse = ""  # The homepage never depends on this band.
            page = page.replace("<!--HOME_PULSE-->", pulse, 1)
        for marker, build in (("<!--HOME_IMPORT-->", "import_section"), ("<!--HOME_TOOLS-->", "tools_section")):
            if marker in page:
                try:
                    from . import landing_sections
                    block = (landing_sections.tools_section(season_link_html()) if build == "tools_section"
                             else landing_sections.import_section())
                except Exception:
                    block = ""  # The homepage never depends on these sections.
                page = page.replace(marker, block, 1)
        if "<!--SEASON_LINK-->" in page:
            page = page.replace("<!--SEASON_LINK-->", season_link_html(), 1)
        from . import google_signin
        google = google_signin.configured()
        for where in HOME_CTA_COPY:
            page = page.replace(f"<!--HOME_CTA:{where}-->", home_cta_html(google, where), 1)
        for form, label in (("login", "Log in with Google"), ("register", "Sign up with Google")):
            page = page.replace(f"<!--GOOGLE_SIGNIN:{form}-->", google_signin_html(label, form == "register") if google else "", 1)
        page = page.replace("<!--HERO_SIGNUP-->", hero_signup_html(google), 1)
        page = page.replace("<!--SAVEBAR_SIGNUP-->", savebar_signup_html(google), 1)
        page = page.replace("<!--SHELF_SIGNUP-->", shelf_signup_html(google), 1)
        if "<!--HERO_STAGE-->" in page and "<!--/HERO_STAGE-->" in page:
            try:
                from . import guest_picks
                stage = guest_picks.hero_stage()
            except Exception:
                stage = ""  # Keep the vortex.
            start, end = page.index("<!--HERO_STAGE-->"), page.index("<!--/HERO_STAGE-->")
            fallback = page[start + len("<!--HERO_STAGE-->"):end]
            page = page[:start] + (stage or fallback) + page[end + len("<!--/HERO_STAGE-->"):]
        if "<!--HERO_QUICK_PICKS-->" in page:
            try:
                from . import guest_picks
                quick = guest_picks.hero_quick_picks()
            except Exception:
                quick = ""  # The homepage never depends on this row.
            page = page.replace("<!--HERO_QUICK_PICKS-->", quick, 1)
        return apply_site_chrome(page, login_action=True)

    landing_marker = "  <!-- Landing Page -->"
    scripts_marker = '  <script src="./credentials.js"></script>'
    body_match = re.search(r"<body[^>]*>", html, flags=re.IGNORECASE)
    landing_start = html.find(landing_marker)
    scripts_start = html.rfind(scripts_marker)

    # Keep the original page usable if a future template edit moves a marker.
    if not body_match or landing_start == -1 or scripts_start == -1 or landing_start >= scripts_start:
        return html

    public_head = html[:body_match.end()]
    public_head = public_head.replace(
        '<html lang="en">',
        '<html lang="en" data-public-shell="true">',
        1,
    )
    public_head = public_head.replace('  <script src="./preauth.js?v=20261120-settle-1"></script>\n', "", 1)
    public_tail = html[scripts_start:].replace(
        '  <script src="./app.js"></script>',
        '  <script src="/static/public-landing.js" defer></script>',
        1,
    )
    return f"{public_head}\n{html[landing_start:scripts_start]}{public_tail}"
allowed_origins_str = os.getenv("ALLOWED_ORIGINS", "")
if allowed_origins_str:
    allowed_origins = [origin.strip() for origin in allowed_origins_str.split(",") if origin.strip()]
else:
    allowed_origins = ["*"]

if ENVIRONMENT == "production" and "*" in allowed_origins:
    raise ValueError("CORS allow_origins cannot be '*' in production. Set ALLOWED_ORIGINS environment variable.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Profile pictures live in the database; /profile-pictures/ keeps them clear of the /static/ mount.
@app.get("/profile-pictures/{user_id}")
def serve_profile_picture(
    user_id: PositiveDatabaseId,
    request: Request,
    viewer: models.User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Serve profile pictures from database."""
    user = db.query(models.User).options(undefer(models.User.profile_picture_data)).filter(models.User.id == user_id).first()
    if not user or not user.is_active or not user.profile_picture_data:
        raise HTTPException(status_code=404, detail="Profile picture not found")
    own_or_friend = viewer is not None and (viewer.id == user.id or crud.are_friends(db, viewer.id, user.id))
    public = db.query(models.PublicProfile.id).filter_by(user_id=user.id, enabled=True).first() is not None
    if not own_or_friend and not public:
        raise HTTPException(status_code=404, detail="Profile picture not found")
    
    mime_type = user.profile_picture_mime_type or "image/jpeg"
    # Friends lists show the same pictures on every visit. The browser keeps its copy and
    # asks each time (no-cache), so a new picture or lost access still shows at once,
    # but an unchanged picture costs a 304 instead of the whole image.
    etag = '"' + hashlib.blake2b(user.profile_picture_data, digest_size=16).hexdigest() + '"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Cookie"}
    if etag in [tag.strip() for tag in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(content=user.profile_picture_data, media_type=mime_type, headers=headers)


@app.get("/custom-tab-posters/{item_id}")
def serve_custom_tab_poster(
    item_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Serve a custom-tab poster only to the owner of that private tab."""
    item = (
        db.query(models.CustomTabItem)
        .options(undefer(models.CustomTabItem.poster_data))
        .join(models.CustomTab, models.CustomTabItem.tab_id == models.CustomTab.id)
        .filter(
            models.CustomTabItem.id == item_id,
            models.CustomTab.user_id == current_user.id,
        )
        .first()
    )
    if not item or not item.poster_data:
        raise HTTPException(status_code=404, detail="Poster not found")
    
    mime_type = item.poster_mime_type or "image/jpeg"
    return Response(content=item.poster_data, media_type=mime_type)


# Old filename-based picture URLs redirect to the database route. Registered
# before the static mount so it takes precedence.
@app.get("/static/profile_pictures/{filename}")
async def serve_profile_picture_old(filename: str):
    """Backward compatibility endpoint for old profile picture URLs."""
    match = re.match(r'^([0-9]{1,10})_', filename)
    if match:
        user_id = int(match.group(1))
        if 1 <= user_id <= SQL_INTEGER_MAX:
            return RedirectResponse(url=f"/profile-pictures/{user_id}", status_code=301)
    raise HTTPException(status_code=404, detail="Profile picture not found")


static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


# Apply rate limiting to auth endpoints before including the router. FastAPI
# copies APIRoute objects during include_router(), so changing the source router
# afterward would leave the application's registered handlers unprotected.
for route in auth.router.routes:
    if hasattr(route, 'path') and hasattr(route, 'methods') and hasattr(route, 'endpoint'):
        if route.path == "/auth/register" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("5/minute")(route.endpoint))
        elif route.path == "/auth/login" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("5/minute")(route.endpoint))
        elif route.path == "/auth/request-password-reset" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("3/hour")(route.endpoint))
        elif route.path == "/auth/reset-password" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
        elif route.path == "/auth/resend-verification" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("3/hour")(route.endpoint))
        elif route.path == "/auth/verify-email" and 'GET' in route.methods:
            # The page calls this once for each emailed link that is opened. It was the one
            # step of signing up that anyone could call as often as they liked.
            bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
        elif route.path == "/auth/verify-code" and 'POST' in route.methods:
            # Ten wrong codes stop an account's code for good (routers/auth.py); this keeps
            # one visitor from trying many accounts quickly.
            bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
        elif route.path == "/auth/pending-signup" and 'GET' in route.methods:
            # Asked once per homepage load, and only by a browser that left a sign-up waiting.
            bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
        elif route.path == "/auth/reactivate" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("5/minute")(route.endpoint))
        elif route.path == "/auth/login/two-factor" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
        elif route.path == "/auth/passkey/options" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
        elif route.path == "/auth/passkey/login" and 'POST' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
        elif route.path in ("/auth/google/start", "/auth/google/callback") and 'GET' in route.methods:
            bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))

app.include_router(auth.router)

# Include account router and apply rate limiting to profile picture upload
from .routers.account import upload_profile_picture
rate_limited_profile_picture = limiter.limit("10/minute")(upload_profile_picture)
for route in account.router.routes:
    if hasattr(route, 'path') and route.path == "/account/profile-picture" and hasattr(route, 'methods') and 'POST' in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_profile_picture)
    # Each of these checks the current password, so a stolen session can't use them to guess it.
    elif getattr(route, "path", None) in ("/account/username", "/account/email", "/account/password", "/account/deactivate",
                                          "/account/sessions/sign-out-others"):
        bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))

app.include_router(account.router)
# Two-factor settings check a password or code, so they get the same guessing limit.
from .routers import two_factor as two_factor_router
for route in two_factor_router.router.routes:
    if "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
app.include_router(two_factor_router.router)
# Passkey settings check the password (or take a credential the browser made), so the same limit applies.
from .routers import passkeys as passkeys_router
for route in passkeys_router.router.routes:
    if "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
app.include_router(passkeys_router.router)
# Each request notifies (and can push to) the receiver, so a script can't send one to every member.
for route in friends.router.routes:
    if getattr(route, "path", None) == "/friends/request" and "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("60/hour")(route.endpoint))
app.include_router(friends.router)
app.include_router(notifications.router)
from .routers import library
app.include_router(library.router)
app.include_router(movies.router)
app.include_router(tv_shows.router)
app.include_router(anime.router)
app.include_router(video_games.router)
app.include_router(music.router)
app.include_router(books.router)
app.include_router(manga.router)
app.include_router(podcasts.router)
app.include_router(audiobooks.router)
rate_limited_return_deck = limiter.limit("30/minute")(statistics.get_return_deck)
rate_limited_return_engagement = limiter.limit("10/minute")(statistics.record_return_deck_engagement)
# The welcome strip runs about 20 queries and refreshes after edits and when the tab comes back.
rate_limited_home_summary = limiter.limit("60/minute")(statistics.get_home_summary)
for route in statistics.router.routes:
    if not hasattr(route, "path") or not hasattr(route, "methods"):
        continue
    if route.path == "/statistics/return-deck/" and "GET" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_return_deck)
    elif route.path == "/statistics/return-deck/engagement" and "POST" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_return_engagement)
    elif route.path == "/statistics/home/" and "GET" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_home_summary)
app.include_router(statistics.router)
app.include_router(next_up.router)
app.include_router(completion_moments.router)
app.include_router(activity.router)
for route in progress.router.routes:
    if getattr(route, "path", None) == "/progress/{category}/{item_id}/episodes":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif getattr(route, "path", None) == "/progress/{category}/{item_id}/episode-notes":
        # Rating a run of episodes is many quick taps; this only stops scripts.
        bind_rate_limited_endpoint(route, limiter.limit("120/minute")(route.endpoint))
app.include_router(progress.router)
for route in import_studio.router.routes:
    if getattr(route, "path", None) in ("/import-studio/preview/", "/import-studio/apply/"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    # Each call spends the site's Steam Web API quota (three requests to Steam).
    elif getattr(route, "path", None) == "/import-studio/steam/library/":
        bind_rate_limited_endpoint(route, limiter.limit("6/minute")(route.endpoint))
app.include_router(import_studio.router)
from .routers.recommendations import submit_public_recommendation
rate_limited_recommendation = limiter.limit("5/hour")(submit_public_recommendation)
for route in recommendations.router.routes:
    if (
        hasattr(route, "path")
        and route.path == "/recommendations/public/{token}"
        and hasattr(route, "methods")
        and "POST" in route.methods
    ):
        bind_rate_limited_endpoint(route, rate_limited_recommendation)
# The standing "Recommend me something" link (Dec 2026): changing it is cheap, but a fresh address
# for it is capped so nobody churns through tokens.
RECOMMEND_LIMITS = {
    "/recommendations/standing": {"GET": "60/minute", "PUT": "30/minute"},
    "/recommendations/standing/new-link": {"POST": "5/minute;20/day"},
}
for route in recommendations.router.routes:
    rate = RECOMMEND_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(recommendations.router)
from .routers import recommend_me as recommend_me_router
RECOMMEND_PAGE_LIMITS = {"/recommend/{token}": "60/minute", "/recommend/{token}/card.png": "30/minute",
                         "/api/recommend-me/home": "60/minute"}
for route in recommend_me_router.router.routes:
    rate = RECOMMEND_PAGE_LIMITS.get(getattr(route, "path", None))
    if rate:
        bind_rate_limited_endpoint(route, limiter.limit(rate)(route.endpoint))
app.include_router(recommend_me_router.router)
rate_limited_collection_view = limiter.limit("60/minute")(collections.public_collection)
rate_limited_collection_helpful = limiter.limit("20/hour")(collections.mark_collection_helpful)
rate_limited_collection_report = limiter.limit("2/hour")(collections.report_collection)
for route in collections.router.routes:
    if not hasattr(route, "path") or not hasattr(route, "methods"):
        continue
    if route.path == "/collections/public/{collection_id}" and "GET" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_collection_view)
    elif route.path == "/collections/public/{collection_id}/helpful" and "POST" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_collection_helpful)
    elif route.path == "/collections/public/{collection_id}/report" and "POST" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_collection_report)
    elif route.path == "/collections/link/{token}" and "GET" in route.methods:
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    elif route.path == "/collections/link/{token}/report" and "POST" in route.methods:
        bind_rate_limited_endpoint(route, limiter.limit("2/hour")(route.endpoint))
    elif route.path.endswith("/card.png") and "GET" in route.methods:
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    elif route.path.endswith("/entries/{entry_id}/library") and "POST" in route.methods:
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    elif route.path == "/collections/{collection_id}/link" and "POST" in route.methods:
        bind_rate_limited_endpoint(route, limiter.limit("20/hour")(route.endpoint))
app.include_router(collections.router)
app.include_router(discover.router)
app.include_router(release_radar.router)
app.include_router(browse_router.router)
for route in export_import.router.routes:
    if getattr(route, "path", None) in ("/import/", "/import/file/"):
        bind_rate_limited_endpoint(route, limiter.limit("10/hour")(route.endpoint))
    elif getattr(route, "path", None) in ("/export/{fmt}/", "/export/"):
        # Each export reads the member's whole library.
        bind_rate_limited_endpoint(route, limiter.limit("60/hour")(route.endpoint))
app.include_router(export_import.router)
for route in custom_tabs.router.routes:
    if getattr(route, "path", None) == "/custom-tabs/{tab_id}/items/{item_id}/poster":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(custom_tabs.router)

# Rate-limit the metadata proxy endpoints before including the router.
from .routers.proxy import proxy_omdb_api, proxy_rawg_api, proxy_jikan_api, proxy_itunes_api, proxy_openlibrary_api, proxy_jikan_manga_api, proxy_itunes_podcast_api, proxy_itunes_audiobook_api

rate_limited_omdb = limiter.limit("60/minute")(proxy_omdb_api)
rate_limited_rawg = limiter.limit("60/minute")(proxy_rawg_api)
rate_limited_jikan = limiter.limit("60/minute")(proxy_jikan_api)
rate_limited_itunes = limiter.limit("60/minute")(proxy_itunes_api)
rate_limited_openlibrary = limiter.limit("60/minute")(proxy_openlibrary_api)
rate_limited_jikan_manga = limiter.limit("60/minute")(proxy_jikan_manga_api)
rate_limited_itunes_podcast = limiter.limit("60/minute")(proxy_itunes_podcast_api)
rate_limited_itunes_audiobook = limiter.limit("60/minute")(proxy_itunes_audiobook_api)

for route in proxy.router.routes:
    if hasattr(route, 'path') and route.path == "/api/proxy/omdb":
        bind_rate_limited_endpoint(route, rate_limited_omdb)
    elif hasattr(route, 'path') and route.path == "/api/proxy/rawg":
        bind_rate_limited_endpoint(route, rate_limited_rawg)
    elif hasattr(route, 'path') and route.path == "/api/proxy/jikan":
        bind_rate_limited_endpoint(route, rate_limited_jikan)
    elif hasattr(route, 'path') and route.path == "/api/proxy/itunes":
        bind_rate_limited_endpoint(route, rate_limited_itunes)
    elif hasattr(route, 'path') and route.path == "/api/proxy/openlibrary":
        bind_rate_limited_endpoint(route, rate_limited_openlibrary)
    elif hasattr(route, 'path') and route.path == "/api/proxy/jikan-manga":
        bind_rate_limited_endpoint(route, rate_limited_jikan_manga)
    elif hasattr(route, 'path') and route.path == "/api/proxy/itunes-podcasts":
        bind_rate_limited_endpoint(route, rate_limited_itunes_podcast)
    elif hasattr(route, 'path') and route.path == "/api/proxy/itunes-audiobooks":
        bind_rate_limited_endpoint(route, rate_limited_itunes_audiobook)

app.include_router(proxy.router)

app.include_router(seo.router)
app.include_router(static.router)
rate_limited_review_report = limiter.limit("2/hour")(reviews.report_public_review)
rate_limited_review_helpful = limiter.limit("30/hour")(reviews.mark_review_helpful)
for route in reviews.router.routes:
    if (getattr(route, "path", None) == "/api/public/reviews/{category}/{review_id}/helpful"
            and "POST" in getattr(route, "methods", set())):
        bind_rate_limited_endpoint(route, rate_limited_review_helpful)
for route in reviews.router.routes:
    if (
        hasattr(route, "path")
        and route.path == "/api/public/reviews/{category}/{review_id}/report"
        and hasattr(route, "methods")
        and "POST" in route.methods
    ):
        bind_rate_limited_endpoint(route, rate_limited_review_report)
    elif getattr(route, "path", None) == "/api/public/review-feed":
        # Open to everyone and searches every public review: the same allowance as the other public pages.
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
app.include_router(reviews.router)
rate_limited_funnel_event = limiter.limit("30/minute")(site_stats.record_funnel_event)
rate_limited_page_visit = limiter.limit("60/minute")(site_stats.record_page_visit)
for route in site_stats.router.routes:
    if getattr(route, "path", None) == "/api/funnel":
        bind_rate_limited_endpoint(route, rate_limited_funnel_event)
    elif getattr(route, "path", None) == "/api/visit":
        bind_rate_limited_endpoint(route, rate_limited_page_visit)
app.include_router(site_stats.router)
# The full weekly email preview builds the whole email on every load (nothing cached), so it is limited.
rate_limited_weekly_preview_page = limiter.limit("20/minute")(for_you.weekly_preview)
for route in for_you.router.routes:
    if getattr(route, "path", None) == "/email/weekly/preview":
        bind_rate_limited_endpoint(route, rate_limited_weekly_preview_page)
app.include_router(for_you.router)
rate_limited_guest_import = limiter.limit("10/minute")(titles.import_guest_list)
rate_limited_title_review = limiter.limit("20/minute")(titles.save_title_review)
rate_limited_take_ask = limiter.limit("20/minute")(titles.ask_for_takes)
rate_limited_title_search = limiter.limit("60/minute")(titles.search_titles)
rate_limited_guest_suggest = limiter.limit("60/minute")(titles.suggest_for_guest_list)
rate_limited_where_to_watch = limiter.limit("30/minute")(titles.where_to_watch_lookup)
for route in titles.router.routes:
    if getattr(route, "path", None) == "/api/guest-list/import":
        bind_rate_limited_endpoint(route, rate_limited_guest_import)
    elif getattr(route, "path", None) == "/api/titles/{kind}/{slug}/review":
        bind_rate_limited_endpoint(route, rate_limited_title_review)
    elif getattr(route, "path", None) == "/api/titles/{kind}/{slug}/ask":
        bind_rate_limited_endpoint(route, rate_limited_take_ask)
    elif getattr(route, "path", None) == "/api/titles/search":
        bind_rate_limited_endpoint(route, rate_limited_title_search)
    elif getattr(route, "path", None) == "/api/guest-list/suggest":
        bind_rate_limited_endpoint(route, rate_limited_guest_suggest)
    elif getattr(route, "path", None) == "/api/where-to-watch":
        bind_rate_limited_endpoint(route, rate_limited_where_to_watch)
from .routers import title_discussions
rate_limited_discussion_start = limiter.limit("10/hour")(title_discussions.start_thread)
rate_limited_discussion_reply = limiter.limit("30/minute")(title_discussions.add_reply)
rate_limited_discussion_edit = limiter.limit("30/minute")(title_discussions.edit_post)
rate_limited_discussion_report = limiter.limit("20/hour")(title_discussions.report_post)
# The friends feed rail asks on each Friends tab open; it reads the member's whole recent library.
rate_limited_discussion_summary = limiter.limit("30/minute")(title_discussions.talk_summary)
rate_limited_discussion_list = limiter.limit("60/minute")(title_discussions.list_threads)
rate_limited_discussion_delete = limiter.limit("30/minute")(title_discussions.delete_thread)
rate_limited_discussion_moderate = limiter.limit("60/minute")(title_discussions.moderate_post)
for route in title_discussions.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/titles/{kind}/{slug}/discussions" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_discussion_start)
    elif path == "/api/titles/{kind}/{slug}/discussions" and "GET" in methods:
        bind_rate_limited_endpoint(route, rate_limited_discussion_list)
    elif path == "/api/discussions/{thread_id}" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_discussion_delete)
    elif path == "/api/discussions/{thread_id}/moderate":
        bind_rate_limited_endpoint(route, rate_limited_discussion_moderate)
    elif path == "/api/discussions/{thread_id}/replies":
        bind_rate_limited_endpoint(route, rate_limited_discussion_reply)
    elif path == "/api/discussions/{thread_id}" and "PATCH" in methods:
        bind_rate_limited_endpoint(route, rate_limited_discussion_edit)
    elif path == "/api/discussions/{thread_id}/report":
        bind_rate_limited_endpoint(route, rate_limited_discussion_report)
    elif path == "/api/discussions/summary":
        bind_rate_limited_endpoint(route, rate_limited_discussion_summary)
# Before titles.router: its /titles/{kind}/{slug} route must not shadow the board pages.
app.include_router(title_discussions.router)
app.include_router(titles.router)
from .routers import trending as trending_router
app.include_router(trending_router.router)
from .routers import people as people_router
app.include_router(people_router.router)
from .routers import support_asks as support_asks_router
# The dashboard note and the /supporters counters are a click at a time.
for route in support_asks_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/support/event":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path in ("/api/support-ask/seen", "/api/support-ask/answer", "/api/support-ask/settings"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(support_asks_router.router)
from .routers import stay_posted as stay_posted_router
# The "stay posted" card and the note after saving a show are a click at a time.
for route in stay_posted_router.router.routes:
    path = getattr(route, "path", None)
    if path in ("/api/stay-posted/seen", "/api/stay-posted/answer", "/api/stay-posted/after-save"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
    elif path == "/api/stay-posted":
        # The home screen asks at most once a minute per tab.
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(stay_posted_router.router)
from .routers import week_one as week_one_router
# The first-week card: one read per home refresh, and buttons pressed a click at a time.
for route in week_one_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/week-one":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path and path.startswith("/api/week-one/"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(week_one_router.router)
from .routers import streaming as streaming_router
# On your services: one read per home refresh, and buttons pressed a click at a time.
for route in streaming_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/streaming":
        methods = getattr(route, "methods", set())
        bind_rate_limited_endpoint(route, limiter.limit("20/minute" if "PUT" in methods else "30/minute")(route.endpoint))
    elif path and path.startswith("/api/streaming/"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(streaming_router.router)
from .routers import backlog_draw as backlog_draw_router
# Draw from your backlog: one read per home refresh, and buttons pressed a click at a time.
for route in backlog_draw_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/backlog-draw":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path and path.startswith("/api/backlog-draw/"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(backlog_draw_router.router)
from .routers import rankings as rankings_router
# Rankings: answering "which did you like more?" is a tap every second or two, so it gets more room.
for route in rankings_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/rankings/answer":
        bind_rate_limited_endpoint(route, limiter.limit("120/minute")(route.endpoint))
    elif path in ("/api/rankings", "/api/rankings/card"):
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    elif path in ("/api/rankings/collection", "/api/rankings/take"):
        bind_rate_limited_endpoint(route, limiter.limit("10/minute")(route.endpoint))
    elif path in ("/api/rankings/share", "/api/rankings/share/off"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
    elif path and path.startswith("/api/rankings/"):
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
app.include_router(rankings_router.router)
from .routers import ranked_share as ranked_share_router
# A shared top ten: every open by someone else counts (a write), and the pictures are drawn on demand.
for route in ranked_share_router.router.routes:
    path = getattr(route, "path", None)
    if path and path.endswith(".png"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path:
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
app.include_router(ranked_share_router.router)
from .routers import services_share as services_share_router
# A shared "On your services" list: every open by someone else counts (a write), and the pictures are drawn on demand.
for route in services_share_router.router.routes:
    path = getattr(route, "path", None)
    if path and path.endswith(".png"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path:
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
app.include_router(services_share_router.router)
from .routers import your_week as your_week_router
# Your week: one read per home refresh, and buttons pressed a click at a time.
for route in your_week_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/your-week":
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path and path.startswith("/api/your-week/"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(your_week_router.router)
from .routers import winter_quests as winter_quests_router
# Winter quests: one read per home refresh or page view; swaps and switches are a tap at a time.
for route in winter_quests_router.router.routes:
    path = getattr(route, "path", None)
    if path in ("/api/winter-quests", "/winter-quests"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif path and path.startswith("/api/winter-quests/"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(winter_quests_router.router)
from .routers import together as together_router
# Watch together: the home card and plan page read often; joining, notes and invites are a tap at a time.
# The invite page and its picture are opened by people without an account, so they are limited per address.
TOGETHER_LIMITS = {
    ("/api/together", "GET"): "30/minute",
    ("/api/together/titles", "GET"): "20/minute",
    ("/api/together", "POST"): "10/minute",
    ("/api/together/{plan_id}", "GET"): "60/minute",
    ("/api/together/{plan_id}/position", "PUT"): "40/minute",
    ("/api/together/{plan_id}/notes", "POST"): "15/minute",
    ("/api/together/{plan_id}/notes/{note_id}", "DELETE"): "20/minute",
    ("/api/together/{plan_id}/me", "PATCH"): "20/minute",
    ("/api/together/{plan_id}", "PATCH"): "20/minute",
    ("/api/together/{plan_id}/end", "POST"): "10/minute",
    ("/api/together/{plan_id}/link", "POST"): "5/minute",
    ("/api/together/{plan_id}/friends", "GET"): "20/minute",
    ("/api/together/{plan_id}/invite", "POST"): "10/minute",
    ("/api/together/{plan_id}/leave", "POST"): "10/minute",
    ("/api/together/{plan_id}/members/{member_id}", "DELETE"): "10/minute",
    ("/api/together/{plan_id}/finish", "POST"): "10/minute",
    ("/api/together/join/{token}", "GET"): "30/minute",
    ("/api/together/join/{token}", "POST"): "10/minute",
    ("/together/join/{token}", "GET"): "60/minute",
    ("/together/join/{token}/card.png", "GET"): "30/minute",
}
for route in together_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in TOGETHER_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(TOGETHER_LIMITS[(path, method)])(route.endpoint))
app.include_router(together_router.router)
from .routers import pick_swap as pick_swap_router
# Pick swap: the home card and swap page read often; joining, wrapping and reactions are a tap at a time.
# The invite page and its picture are opened by people without an account, so they are limited per address.
PICK_SWAP_LIMITS = {
    ("/api/swaps", "GET"): "30/minute",
    ("/api/swaps/start", "GET"): "20/minute",
    ("/api/swaps", "POST"): "6/minute",
    ("/api/swaps/join/{token}", "GET"): "30/minute",
    ("/api/swaps/join/{token}", "POST"): "10/minute",
    ("/api/swaps/{swap_id}", "GET"): "60/minute",
    ("/api/swaps/{swap_id}", "PATCH"): "20/minute",
    ("/api/swaps/{swap_id}/me", "PATCH"): "20/minute",
    ("/api/swaps/{swap_id}/draw", "POST"): "6/minute",
    ("/api/swaps/{swap_id}/gift", "PUT"): "20/minute",
    ("/api/swaps/{swap_id}/gift", "DELETE"): "20/minute",
    ("/api/swaps/{swap_id}/unwrap", "POST"): "6/minute",
    ("/api/swaps/{swap_id}/received/open", "POST"): "20/minute",
    ("/api/swaps/{swap_id}/received/add", "POST"): "10/minute",
    ("/api/swaps/{swap_id}/received/thanks", "POST"): "10/minute",
    ("/api/swaps/{swap_id}/friends", "GET"): "20/minute",
    ("/api/swaps/{swap_id}/invite", "POST"): "10/minute",
    ("/api/swaps/{swap_id}/link", "POST"): "5/minute",
    ("/api/swaps/{swap_id}/leave", "POST"): "10/minute",
    ("/api/swaps/{swap_id}/members/{member_id}", "DELETE"): "10/minute",
    ("/api/swaps/{swap_id}/cancel", "POST"): "5/minute",
    ("/swap/join/{token}", "GET"): "60/minute",
    ("/swap/join/{token}/card.png", "GET"): "30/minute",
}
for route in pick_swap_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in PICK_SWAP_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(PICK_SWAP_LIMITS[(path, method)])(route.endpoint))
app.include_router(pick_swap_router.router)
from .routers import break_plan as break_plan_router
# Break planner: the home card and plan page read often; ticks and moves are a tap at a time. The guide's
# sample plan and a shared plan's page and picture are opened without an account, so they are limited per address.
BREAK_PLAN_LIMITS = {
    ("/api/break", "GET"): "40/minute",
    ("/api/break/home", "GET"): "40/minute",
    ("/api/break/seen", "POST"): "20/minute",
    ("/api/break/demo", "POST"): "20/minute",
    ("/api/break", "POST"): "6/minute",
    ("/api/break/{plan_id}", "PATCH"): "20/minute",
    ("/api/break/{plan_id}", "DELETE"): "10/minute",
    ("/api/break/{plan_id}/fill", "POST"): "10/minute",
    ("/api/break/{plan_id}/shuffle", "POST"): "10/minute",
    ("/api/break/{plan_id}/titles", "GET"): "40/minute",
    ("/api/break/{plan_id}/items", "POST"): "20/minute",
    ("/api/break/{plan_id}/items/{item_id}", "PATCH"): "40/minute",
    ("/api/break/{plan_id}/items/{item_id}", "DELETE"): "30/minute",
    ("/api/break/{plan_id}/items/{item_id}/done", "POST"): "60/minute",
    ("/api/break/{plan_id}/items/{item_id}/undo", "POST"): "30/minute",
    ("/api/break/{plan_id}/items/{item_id}/finish", "POST"): "20/minute",
    ("/api/break/{plan_id}/items/{item_id}/rate", "POST"): "30/minute",
    ("/api/break/{plan_id}/share", "POST"): "5/minute",
    ("/api/break/{plan_id}/share", "DELETE"): "10/minute",
    ("/api/break/{plan_id}/hide-wrap", "POST"): "10/minute",
    ("/api/break/{plan_id}/calendar.ics", "GET"): "10/minute",
    ("/break/s/{token}", "GET"): "60/minute",
    ("/break/s/{token}/card.png", "GET"): "30/minute",
    ("/break/s/{token}/story.png", "GET"): "20/minute",
    ("/api/break/from/{token}", "GET"): "20/minute",
}
for route in break_plan_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in BREAK_PLAN_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(BREAK_PLAN_LIMITS[(path, method)])(route.endpoint))
app.include_router(break_plan_router.router)
from .routers import yearbook as yearbook_router
# Yearbook: the owner's page and the home card read often; signing is open to people without an account,
# so the shared page, its picture and the sign endpoint are limited per address.
YEARBOOK_LIMITS = {
    ("/api/yearbook", "GET"): "30/minute",
    ("/api/yearbook", "PUT"): "20/minute",
    ("/api/yearbook/link", "POST"): "5/minute",
    ("/api/yearbook/link", "DELETE"): "10/minute",
    ("/api/yearbook/notes/{note_id}", "PATCH"): "60/minute",
    ("/api/yearbook/notes/{note_id}", "DELETE"): "60/minute",
    ("/api/yearbook/home", "GET"): "30/minute",
    ("/api/yearbook/sign/{token}", "POST"): "6/minute",
    ("/api/yearbook/sign/{token}", "DELETE"): "10/minute",
    ("/yearbook/{token}", "GET"): "60/minute",
    ("/yearbook/{token}/card.png", "GET"): "30/minute",
    ("/yearbook/{token}/story.png", "GET"): "20/minute",
    ("/yearbook/class/{year}", "GET"): "30/minute",
}
for route in yearbook_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in YEARBOOK_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(YEARBOOK_LIMITS[(path, method)])(route.endpoint))
app.include_router(yearbook_router.router)
from .routers import home_bundle as home_bundle_router
# The signed-in home's start-up answers in one request (home-prefetch.js). One visit is one
# call; reloads and a few tabs stay well under this.
for route in home_bundle_router.router.routes:
    if getattr(route, "path", None) == home_bundle_router.BUNDLE_PATH:
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(home_bundle_router.router)
from .routers import time_capsule as time_capsule_router
# Time capsules: the member's pages and the home card read often; tucking a note in is open to people without an
# account, so the shared page, its pictures and the note endpoint are limited per address.
TIME_CAPSULE_LIMITS = {
    ("/api/time-capsule", "GET"): "30/minute",
    ("/api/time-capsule", "POST"): "10/minute",
    ("/api/time-capsule/{capsule_id}", "DELETE"): "10/minute",
    ("/api/time-capsule/{capsule_id}", "PATCH"): "20/minute",
    ("/api/time-capsule/{capsule_id}/link", "POST"): "5/minute",
    ("/api/time-capsule/{capsule_id}/link", "DELETE"): "10/minute",
    ("/api/time-capsule/{capsule_id}/read", "POST"): "20/minute",
    ("/api/time-capsule/{capsule_id}/notes/{note_id}", "PATCH"): "60/minute",
    ("/api/time-capsule/{capsule_id}/notes/{note_id}", "DELETE"): "60/minute",
    ("/api/time-capsule/home", "GET"): "30/minute",
    ("/api/time-capsule/s/{token}/notes", "POST"): "6/minute",
    ("/api/time-capsule/s/{token}/notes", "DELETE"): "10/minute",
    ("/time-capsule", "GET"): "60/minute",
    ("/time-capsule/{capsule_id}", "GET"): "60/minute",
    ("/time-capsule/s/{token}", "GET"): "60/minute",
    ("/time-capsule/s/{token}/card.png", "GET"): "30/minute",
    ("/time-capsule/s/{token}/story.png", "GET"): "20/minute",
}
for route in time_capsule_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in TIME_CAPSULE_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(TIME_CAPSULE_LIMITS[(path, method)])(route.endpoint))
app.include_router(time_capsule_router.router)
from .routers import know_me as know_me_router
# Taste quiz: anyone with a link can play and put a score on the board without an account, so the play page, its
# picture and the answer endpoints are limited per address.
KNOW_ME_LIMITS = {
    ("/api/know-me", "GET"): "30/minute",
    ("/api/know-me", "POST"): "6/minute",
    ("/api/know-me", "PATCH"): "20/minute",
    ("/api/know-me", "DELETE"): "10/minute",
    ("/api/know-me/link", "POST"): "5/minute",
    ("/api/know-me/link", "DELETE"): "10/minute",
    ("/api/know-me/questions/{index}", "DELETE"): "20/minute",
    ("/api/know-me/plays/{play_id}", "PATCH"): "60/minute",
    ("/api/know-me/plays/{play_id}", "DELETE"): "60/minute",
    ("/api/know-me/home", "GET"): "30/minute",
    ("/api/know-me/q/{token}/check", "POST"): "60/minute",
    ("/api/know-me/q/{token}/plays", "POST"): "6/minute",
    ("/know-me", "GET"): "60/minute",
    ("/know-me/q/{token}", "GET"): "60/minute",
    ("/know-me/q/{token}/card.png", "GET"): "30/minute",
}
for route in know_me_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in KNOW_ME_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(KNOW_ME_LIMITS[(path, method)])(route.endpoint))
app.include_router(know_me_router.router)
from .routers import weekly_question as weekly_question_router
# The weekly question: members only; answering and likes are writes, the library search is typed into.
WEEKLY_QUESTION_LIMITS = {
    ("/api/weekly-question", "GET"): "30/minute",
    ("/api/weekly-question", "POST"): "12/minute",
    ("/api/weekly-question", "DELETE"): "10/minute",
    ("/api/weekly-question/library", "GET"): "60/minute",
    ("/api/weekly-question/answers/{answer_id}/like", "PUT"): "60/minute",
    ("/api/weekly-question/answers/{answer_id}/like", "DELETE"): "60/minute",
    ("/api/weekly-question/home", "GET"): "30/minute",
    ("/weekly-question", "GET"): "60/minute",
    ("/weekly-question/{week}", "GET"): "60/minute",
}
for route in weekly_question_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in WEEKLY_QUESTION_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(WEEKLY_QUESTION_LIMITS[(path, method)])(route.endpoint))
app.include_router(weekly_question_router.router)
from .routers import shelf_reset as shelf_reset_router
# Shelf reset: members only; each card answered is one write, so a fast sorter makes a few a second at most.
SHELF_RESET_LIMITS = {
    ("/api/shelf-reset/deck", "GET"): "30/minute",
    ("/api/shelf-reset/start", "POST"): "10/minute",
    ("/api/shelf-reset/answer", "POST"): "90/minute",
    ("/api/shelf-reset/take-back", "POST"): "60/minute",
    ("/api/shelf-reset/done", "POST"): "10/minute",
    ("/api/shelf-reset/bring-back", "POST"): "30/minute",
    ("/api/shelf-reset/finished-pick", "POST"): "30/minute",
    ("/api/shelf-reset/home", "GET"): "30/minute",
    ("/shelf-reset", "GET"): "60/minute",
}
for route in shelf_reset_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in SHELF_RESET_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(SHELF_RESET_LIMITS[(path, method)])(route.endpoint))
app.include_router(shelf_reset_router.router)
from .routers import year_fill as year_fill_router
# Fill in your year: answers come one tap at a time; the emailed page works without signing in, so it is
# limited per address like the check-in page.
YEAR_FILL_LIMITS = {
    ("/api/year-in-review/{year}/fill", "GET"): "30/minute",
    ("/api/year-in-review/{year}/fill", "POST"): "120/minute",
    ("/api/year-in-review/{year}/fill/undo", "POST"): "60/minute",
    ("/api/year-in-review/{year}/fill/rest", "POST"): "10/minute",
    ("/api/year-in-review/{year}/fill/bring-back", "POST"): "10/minute",
    ("/fill-in/{token}", "GET"): "60/minute",
    ("/fill-in/{token}", "POST"): "30/minute",
    # The year's big ones (Nov 27 2026): one tap a poster; a cover lookup can reach Wikidata, so it is
    # bounded too (the page asks for at most one per poster on the list).
    ("/api/year-in-review/{year}/big-ones", "POST"): "120/minute",
    ("/api/year-in-review/{year}/big-ones/undo", "POST"): "60/minute",
    ("/api/year-in-review/{year}/big-ones/art/{kind}/{slug}", "GET"): "60/minute",
}
for route in year_fill_router.router.routes:
    path = getattr(route, "path", None)
    for method in getattr(route, "methods", None) or ():
        if (path, method) in YEAR_FILL_LIMITS:
            bind_rate_limited_endpoint(route, limiter.limit(YEAR_FILL_LIMITS[(path, method)])(route.endpoint))
app.include_router(year_fill_router.router)
from .routers import weekly_preview as weekly_preview_router
# The weekly email preview builds the member's email (cached a few minutes); a copy sends real mail.
for route in weekly_preview_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/weekly-email/preview":
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
    elif path == "/api/weekly-email/copy":
        bind_rate_limited_endpoint(route, limiter.limit("3/hour")(route.endpoint))
app.include_router(weekly_preview_router.router)
from .routers import check_in as check_in_router
# The emailed check-in page works without signing in: the signed link is the key, so it is limited per address.
for route in check_in_router.router.routes:
    if getattr(route, "path", None) == "/check-in/{token}":
        methods = getattr(route, "methods", set())
        bind_rate_limited_endpoint(route, limiter.limit("30/minute" if "POST" in methods else "60/minute")(route.endpoint))
app.include_router(check_in_router.router)
from .routers import site_search as site_search_router
# The header search and Ctrl+K call /api/search as people type, like /api/titles/search.
rate_limited_site_search = {
    "/api/search": limiter.limit("60/minute")(site_search_router.search_api),
    "/search": limiter.limit("60/minute")(site_search_router.search_page),
}
for route in site_search_router.router.routes:
    if getattr(route, "path", None) in rate_limited_site_search:
        bind_rate_limited_endpoint(route, rate_limited_site_search[route.path])
app.include_router(site_search_router.router)
from .routers import page_aliases as page_aliases_router
# Hand-typed addresses like /login or /privacy-policy redirect instead of showing the 404 page.
app.include_router(page_aliases_router.router)

rate_limited_profile_card = limiter.limit("30/minute")(profiles.profile_card)
rate_limited_profile_card_by_id = limiter.limit("30/minute")(profiles.profile_card_by_id)
rate_limited_profile_settings = limiter.limit("20/minute")(profiles.update_profile_settings)
for route in profiles.router.routes:
    if not hasattr(route, "path") or not hasattr(route, "methods"):
        continue
    if route.path == "/u/{handle}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_profile_card)
    elif route.path == "/u/id/{user_id:database_id}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_profile_card_by_id)
    elif route.path == "/api/profile/settings" and "PUT" in route.methods:
        bind_rate_limited_endpoint(route, rate_limited_profile_settings)
app.include_router(profiles.router)

from .routers import profile_widgets as profile_widgets_router
# Widgets are embedded on other sites and fetched through their image proxies, so allow more.
rate_limited_widget = limiter.limit("120/minute")(profile_widgets_router.widget)
rate_limited_widget_by_id = limiter.limit("120/minute")(profile_widgets_router.widget_by_id)
rate_limited_widget_svg = limiter.limit("120/minute")(profile_widgets_router.widget_svg)
rate_limited_widget_svg_by_id = limiter.limit("120/minute")(profile_widgets_router.widget_svg_by_id)
# Copy-button counts and the Settings panel: a person presses these a few times, never hundreds.
rate_limited_widget_event = limiter.limit("30/minute")(profile_widgets_router.widget_event)
rate_limited_my_widgets = limiter.limit("30/minute")(profile_widgets_router.my_widgets)
WIDGET_ROUTE_LIMITS = {
    "/u/{handle}/widget/{kind}.png": rate_limited_widget,
    "/u/id/{user_id:database_id}/widget/{kind}.png": rate_limited_widget_by_id,
    "/u/{handle}/widget/{kind}.svg": rate_limited_widget_svg,
    "/u/id/{user_id:database_id}/widget/{kind}.svg": rate_limited_widget_svg_by_id,
    "/api/widgets/event": rate_limited_widget_event,
    "/api/profile/widgets": rate_limited_my_widgets,
}
for route in profile_widgets_router.router.routes:
    if getattr(route, "path", None) in WIDGET_ROUTE_LIMITS:
        bind_rate_limited_endpoint(route, WIDGET_ROUTE_LIMITS[route.path])
app.include_router(profile_widgets_router.router)
# Each share can ask Spotify, YouTube or OMDb for a title, so it gets the same limit as the metadata search.
for route in pwa.router.routes:
    if getattr(route, "path", None) == "/share" and "GET" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif getattr(route, "path", None) == "/api/app/event" and "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    elif getattr(route, "path", None) == "/api/app/status" and "GET" in getattr(route, "methods", set()):
        # Asked once a day per browser by pwa.js; a database read for signed-in members.
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(pwa.router)
from .routers import continue_page as continue_page_router
# /continue: Google sign-in from inside Instagram, TikTok and other apps' browsers lands here.
for route in continue_page_router.router.routes:
    if getattr(route, "path", None) == "/continue" and "GET" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
app.include_router(continue_page_router.router)
rate_limited_kofi_webhook = limiter.limit("60/minute")(supporters.kofi_webhook)
for route in supporters.router.routes:
    if getattr(route, "path", None) == "/api/kofi/webhook" and "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, rate_limited_kofi_webhook)
    # Each claim can send an email to an address the member typed.
    elif getattr(route, "path", None) == "/api/supporter/claim" and "POST" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("6/hour")(route.endpoint))
    # Saving supporter settings (accent, banner, frame, app theme) is a click at a time.
    elif getattr(route, "path", None) == "/api/supporter" and "PUT" in getattr(route, "methods", set()):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
    # The emailed "link this Ko-fi payment" page and its button need no sign-in.
    elif getattr(route, "path", None) == "/supporter/claim":
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(supporters.router)

rate_limited_recap_card = limiter.limit("30/minute")(year_in_review.shared_card)
rate_limited_own_recap_card = limiter.limit("30/minute")(year_in_review.own_card)
rate_limited_recap_share = limiter.limit("20/minute")(year_in_review.share_recap)
rate_limited_recap_story = limiter.limit("30/minute")(year_in_review.shared_story)
rate_limited_own_recap_story = limiter.limit("30/minute")(year_in_review.own_story)
for route in year_in_review.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/recap/{token}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_recap_card)
    elif path == "/api/year-in-review/{year}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_own_recap_card)
    elif path == "/recap/{token}/story.png":
        bind_rate_limited_endpoint(route, rate_limited_recap_story)
    elif path == "/api/year-in-review/{year}/story.png":
        bind_rate_limited_endpoint(route, rate_limited_own_recap_story)
    elif path == "/api/year-in-review/{year}/share" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_recap_share)
app.include_router(year_in_review.router)

from .routers import invites
rate_limited_invite_link = limiter.limit("20/minute")(invites.invite_link)
rate_limited_invite_accept = limiter.limit("20/minute")(invites.accept_invite)
rate_limited_join_page = limiter.limit("60/minute")(invites.join_page)
for route in invites.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/friends/invite-link":
        bind_rate_limited_endpoint(route, rate_limited_invite_link)
    elif path == "/api/friends/invite/{token}/accept":
        bind_rate_limited_endpoint(route, rate_limited_invite_accept)
    elif path == "/join/{token}":
        bind_rate_limited_endpoint(route, rate_limited_join_page)
    elif path == "/api/friends/invite/{token}/guess":
        # Anyone holding the link can score answers, like /api/taste-match/u/{owner_id}/guess.
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
app.include_router(invites.router)

from .routers import goals as goals_router
rate_limited_goal_save = limiter.limit("30/minute")(goals_router.save_goal)
rate_limited_goal_delete = limiter.limit("30/minute")(goals_router.delete_goal)
rate_limited_goal_share = limiter.limit("20/minute")(goals_router.share_goal)
rate_limited_goal_page = limiter.limit("60/minute")(goals_router.shared_goal_page)
rate_limited_goal_card = limiter.limit("30/minute")(goals_router.shared_goal_card)
for route in goals_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/goals/{year}/{category}" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_goal_save)
    elif path == "/api/goals/{year}/{category}" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_goal_delete)
    elif path == "/api/goals/{year}/{category}/share" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_goal_share)
    elif path == "/goal/{token}":
        bind_rate_limited_endpoint(route, rate_limited_goal_page)
    elif path == "/goal/{token}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_goal_card)
app.include_router(goals_router.router)

from .routers import challenges as challenges_router
rate_limited_challenge_join = limiter.limit("30/minute")(challenges_router.join_challenge)
rate_limited_challenge_leave = limiter.limit("30/minute")(challenges_router.leave_challenge)
rate_limited_challenge_share = limiter.limit("20/minute")(challenges_router.share_challenge)
rate_limited_challenge_page = limiter.limit("60/minute")(challenges_router.shared_challenge_page)
rate_limited_challenge_card = limiter.limit("30/minute")(challenges_router.shared_challenge_card)
# The card loads once per home screen; March 2027's "format you hardly ever finish" step adds up to 20 queries to it.
rate_limited_challenge_state = limiter.limit("60/minute")(challenges_router.current_challenge)
rate_limited_challenge_seen = limiter.limit("30/minute")(challenges_router.challenge_seen)
rate_limited_challenge_unshare = limiter.limit("20/minute")(challenges_router.unshare_challenge)
for route in challenges_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/challenge/join" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_join)
    elif path == "/api/challenge/join" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_leave)
    elif path == "/api/challenge/share" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_share)
    elif path == "/api/challenge/share" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_unshare)
    elif path == "/api/challenge" and "GET" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_state)
    elif path == "/api/challenge/seen" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_challenge_seen)
    elif path == "/challenge/{token}":
        bind_rate_limited_endpoint(route, rate_limited_challenge_page)
    elif path == "/challenge/{token}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_challenge_card)
app.include_router(challenges_router.router)

from .routers import new_year_challenge as new_year_challenge_router
# The card loads with the dashboard; the state call reads two years of finishes.
rate_limited_pledge_home_card = limiter.limit("60/minute")(new_year_challenge_router.challenge_card)
rate_limited_pledge_state = limiter.limit("60/minute")(new_year_challenge_router.challenge_state)
rate_limited_pledge_save = limiter.limit("30/minute")(new_year_challenge_router.make_pledge)
rate_limited_pledge_leave = limiter.limit("30/minute")(new_year_challenge_router.leave_pledge)
rate_limited_pledge_share = limiter.limit("20/minute")(new_year_challenge_router.share_pledge)
rate_limited_pledge_unshare = limiter.limit("20/minute")(new_year_challenge_router.unshare_pledge)
rate_limited_pledge_page = limiter.limit("60/minute")(new_year_challenge_router.shared_pledge_page)
rate_limited_pledge_card = limiter.limit("30/minute")(new_year_challenge_router.shared_pledge_card)
for route in new_year_challenge_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/new-year-challenge" and "GET" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_home_card)
    elif path == "/api/new-year-challenge/{year}" and "GET" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_state)
    elif path == "/api/new-year-challenge/{year}/pledge" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_save)
    elif path == "/api/new-year-challenge/{year}/pledge" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_leave)
    elif path == "/api/new-year-challenge/{year}/share" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_share)
    elif path == "/api/new-year-challenge/{year}/share" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_pledge_unshare)
    elif path == "/pledge/{token}":
        bind_rate_limited_endpoint(route, rate_limited_pledge_page)
    elif path == "/pledge/{token}/card.png":
        bind_rate_limited_endpoint(route, rate_limited_pledge_card)
app.include_router(new_year_challenge_router.router)

from .routers import awards as awards_router
# Awards season ballots. The card loads with the dashboard; a ballot saves one click at a time.
AWARDS_LIMITS = {
    ("/api/awards/card", "GET"): ("60/minute", awards_router.ballot_card),
    ("/api/awards/{slug}", "GET"): ("60/minute", awards_router.ballot_state),
    ("/api/awards/{slug}/ballot", "PUT"): ("120/minute", awards_router.save_ballot),
    ("/api/awards/{slug}/ballot", "DELETE"): ("20/minute", awards_router.clear_ballot),
    ("/api/awards/{slug}/follow", "PUT"): ("20/minute", awards_router.follow_show),
    ("/api/awards/{slug}/share", "PUT"): ("20/minute", awards_router.share_ballot),
    ("/api/awards/{slug}/share", "DELETE"): ("20/minute", awards_router.unshare_ballot),
    ("/api/awards/{slug}/add", "POST"): ("60/minute", awards_router.add_nominee),
    ("/api/awards/{slug}/results", "PUT"): ("120/minute", awards_router.mark_winner),
    ("/ballot/{token}", "GET"): ("60/minute", awards_router.shared_ballot_page),
    ("/ballot/{token}/card.png", "GET"): ("30/minute", awards_router.shared_ballot_card),
}
for route in awards_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    for (limited_path, method), (rate, endpoint) in AWARDS_LIMITS.items():
        if path == limited_path and method in methods:
            bind_rate_limited_endpoint(route, limiter.limit(rate)(endpoint))
app.include_router(awards_router.router)

from .routers import badges as badges_router
rate_limited_badges_list = limiter.limit("120/minute")(badges_router.list_badges)
rate_limited_badges_seen = limiter.limit("30/minute")(badges_router.badges_seen)
for route in badges_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/badges" and "GET" in methods:
        bind_rate_limited_endpoint(route, rate_limited_badges_list)
    elif path == "/api/badges/seen" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_badges_seen)
app.include_router(badges_router.router)

from .routers import pick as pick_router
rate_limited_pick_add = limiter.limit("30/minute")(pick_router.add_pick)
rate_limited_pick_pool = limiter.limit("60/minute")(pick_router.pick_pool)
for route in pick_router.router.routes:
    if getattr(route, "path", None) == "/api/pick/add":
        bind_rate_limited_endpoint(route, rate_limited_pick_add)
    elif getattr(route, "path", None) == "/api/pick/pool":
        bind_rate_limited_endpoint(route, rate_limited_pick_pool)
app.include_router(pick_router.router)

from .routers import taste_quiz as taste_quiz_router
rate_limited_quiz_art = limiter.limit("60/minute")(taste_quiz_router.taste_quiz_art)
rate_limited_quiz_suggestions = limiter.limit("20/minute")(taste_quiz_router.taste_quiz_suggestions)
rate_limited_quiz_save = limiter.limit("10/minute")(taste_quiz_router.taste_quiz_save)
for route in taste_quiz_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/taste-quiz/art/{kind}/{slug}":
        bind_rate_limited_endpoint(route, rate_limited_quiz_art)
    elif path == "/api/taste-quiz/suggestions":
        bind_rate_limited_endpoint(route, rate_limited_quiz_suggestions)
    elif path == "/api/taste-quiz/save":
        bind_rate_limited_endpoint(route, rate_limited_quiz_save)
app.include_router(taste_quiz_router.router)

from .routers import start as start_router
rate_limited_start_save = limiter.limit("90/minute")(start_router.start_save)
rate_limited_start_art = limiter.limit("60/minute")(start_router.start_art)
rate_limited_start_undo = limiter.limit("30/minute")(start_router.start_undo)
# Each format chip on the poster wall reloads the deck.
rate_limited_start_deck = limiter.limit("60/minute")(start_router.start_deck)
for route in start_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/start/save":
        bind_rate_limited_endpoint(route, rate_limited_start_save)
    elif path == "/api/start/art/{kind}/{slug}":
        bind_rate_limited_endpoint(route, rate_limited_start_art)
    elif path == "/api/start/undo":
        bind_rate_limited_endpoint(route, rate_limited_start_undo)
    elif path == "/api/start/deck":
        bind_rate_limited_endpoint(route, rate_limited_start_deck)
    elif path in ("/api/start/state", "/api/start/step"):
        bind_rate_limited_endpoint(route, limiter.limit("30/minute")(route.endpoint))
app.include_router(start_router.router)

from .routers import if_you_liked as if_you_liked_router
app.include_router(if_you_liked_router.router)

from .routers import best_of as best_of_router
# Same limit as /api/pick/add, which saves the other six formats from these lists.
rate_limited_best_of_add = limiter.limit("30/minute")(best_of_router.best_of_add)
for route in best_of_router.router.routes:
    if getattr(route, "path", None) == "/api/best-of/add":
        bind_rate_limited_endpoint(route, rate_limited_best_of_add)
app.include_router(best_of_router.router)

from .routers import essentials as essentials_router
# Ticking through a list of 100 is quick work, so saves get the start wall's limit.
ESSENTIALS_LIMITS = {"/api/essentials/save": "90/minute", "/api/essentials/undo": "30/minute",
                     "/api/essentials/import": "10/minute",
                     # Every count has its own card, drawn on first ask, so a run of new counts costs real CPU.
                     "/essentials/score/{counts}/card.png": "30/minute", "/essentials/{fmt}/score/{done}/card.png": "30/minute"}
for route in essentials_router.router.routes:
    limit = ESSENTIALS_LIMITS.get(getattr(route, "path", None))
    if limit:
        bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(essentials_router.router)
from .routers import new_releases as new_releases_router
app.include_router(new_releases_router.router)

from .routers import tonight as tonight_router
rate_limited_tonight_create = limiter.limit("10/minute")(tonight_router.create_poll)
rate_limited_tonight_vote = limiter.limit("30/minute")(tonight_router.vote_poll)
TONIGHT_OTHER_LIMITS = {
    "/api/tonight": {"GET": "60/minute"},
    "/api/tonight/suggestions": {"GET": "30/minute"},
    "/api/tonight/{token}": {"GET": "120/minute", "DELETE": "20/minute"},
    "/api/tonight/{token}/vote": {"DELETE": "30/minute"},
    "/api/tonight/{token}/close": {"POST": "20/minute"},
}
for route in tonight_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set()) or set()
    if path == "/api/tonight" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_tonight_create)
    elif path == "/api/tonight/{token}/vote" and "PUT" in methods:
        bind_rate_limited_endpoint(route, rate_limited_tonight_vote)
    elif path == "/tonight/{token}/card.png":
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    elif path == "/api/tonight/{token}/where":
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
    elif path in ("/api/tonight/{token}/again", "/api/tonight/{token}/keep"):
        bind_rate_limited_endpoint(route, limiter.limit("20/minute")(route.endpoint))
    elif path == "/api/tonight/starters":
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(route.endpoint))
    else:
        # The October routes. An open poll page reloads its results every 20 seconds, so the
        # read limit leaves room for a few tabs on one connection.
        for method, rate in TONIGHT_OTHER_LIMITS.get(path, {}).items():
            if method in methods:
                bind_rate_limited_endpoint(route, limiter.limit(rate)(route.endpoint))
app.include_router(tonight_router.router)

from .routers import weekly_roundup as weekly_roundup_router
app.include_router(weekly_roundup_router.router)

from .routers import in_order as in_order_router
rate_limited_order_progress = limiter.limit("60/minute")(in_order_router.in_order_progress)
rate_limited_order_add = limiter.limit("30/minute")(in_order_router.in_order_add)
for route in in_order_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/in-order/{slug}/progress":
        bind_rate_limited_endpoint(route, rate_limited_order_progress)
    elif path == "/api/in-order/{slug}/add":
        bind_rate_limited_endpoint(route, rate_limited_order_add)
app.include_router(in_order_router.router)

from .routers import seasonal as seasonal_router
rate_limited_seasonal_progress = limiter.limit("60/minute")(seasonal_router.seasonal_progress)
rate_limited_seasonal_add = limiter.limit("30/minute")(seasonal_router.seasonal_add)
for route in seasonal_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/seasonal/{slug}/progress":
        bind_rate_limited_endpoint(route, rate_limited_seasonal_progress)
    elif path == "/api/seasonal/{slug}/add":
        bind_rate_limited_endpoint(route, rate_limited_seasonal_add)
app.include_router(seasonal_router.router)

from .routers import gift_guide as gift_guide_router
# The claim routes need no account, so they are limited per address. The member routes match the seasonal hub's.
GIFT_GUIDE_LIMITS = {
    ("/api/gift-list/items", "POST"): "60/minute",
    ("/api/gift-list/link", "POST"): "10/hour",
    ("/api/gift-list", "GET"): "60/minute",
    ("/api/gift-list", "PATCH"): "30/minute",
    ("/api/gift-list/items/{item_id}", "PATCH"): "60/minute",
    ("/api/gift-list/items/{item_id}", "DELETE"): "60/minute",
    ("/api/gifts/{token}/items/{item_id}/claim", "POST"): "20/minute",
    ("/api/gifts/{token}/items/{item_id}/unclaim", "POST"): "20/minute",
}
for route in gift_guide_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = GIFT_GUIDE_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(gift_guide_router.router)

from .routers import gift_memberships as gift_memberships_router
# Gift codes have about 59 bits each, so the limits are for politeness more than guessing. "Lost the email?"
# sends mail to a typed address, so it gets the same limit as the Ko-fi claim form.
GIFT_MEMBERSHIP_LIMITS = {
    ("/gift", "GET"): "60/minute",
    ("/gift", "POST"): "20/minute",
    ("/gift/{code}", "GET"): "60/minute",
    ("/gift/{code}/open", "POST"): "10/minute",
    ("/api/gift/redeem", "POST"): "10/minute",
    ("/supporters/gift/manage/{token}", "GET"): "60/minute",
    ("/supporters/gift/manage/{token}", "POST"): "30/minute",
    ("/api/gift/resend", "POST"): "6/hour",
}
for route in gift_memberships_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = GIFT_MEMBERSHIP_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(gift_memberships_router.router)

from .routers import hosting_calendar as hosting_calendar_router
# The 2027 hosting calendar: picking a day is one row per press, so a light limit is enough.
HOSTING_CALENDAR_LIMITS = {
    ("/supporters/2027", "GET"): "60/minute",
    ("/supporters/2027/pick", "POST"): "30/minute",
    ("/supporters/2027/unpick", "POST"): "30/minute",
}
for route in hosting_calendar_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = HOSTING_CALENDAR_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(hosting_calendar_router.router)

from .routers import roadmap as roadmap_router
# The roadmap vote: a backing or a suggestion is one row per press.
ROADMAP_LIMITS = {
    ("/roadmap/back", "POST"): "30/minute",
    ("/roadmap/unback", "POST"): "30/minute",
    ("/roadmap/suggest", "POST"): "5/minute",
    ("/roadmap/owner", "POST"): "60/minute",
    ("/api/roadmap/home", "GET"): "60/minute",
}
for route in roadmap_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = ROADMAP_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(roadmap_router.router)

from .routers import advent_calendar as advent_calendar_router
# The card loads with the dashboard; a door opens with one tap.
ADVENT_LIMITS = {
    ("/api/advent-calendar", "GET"): "60/minute",
    ("/api/advent-calendar/{year}", "GET"): "60/minute",
    ("/api/advent-calendar/{year}/open", "POST"): "60/minute",
    ("/api/advent-calendar/{year}/doors/{day}/add", "POST"): "30/minute",
    ("/api/advent-calendar/{year}/reminder", "PUT"): "20/minute",
    ("/holidays/advent-calendar/{year}/{day}", "GET"): "60/minute",
    ("/holidays/advent-calendar/{year}/{day}/card.png", "GET"): "30/minute",
}
for route in advent_calendar_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = ADVENT_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(advent_calendar_router.router)

from .routers import bingo as bingo_router
# The home card and the page load the member's card; one count of a card reads about forty small queries.
BINGO_LIMITS = {
    ("/api/bingo", "GET"): "60/minute",
    ("/api/bingo/{year}", "GET"): "60/minute",
    ("/api/bingo/{year}/start", "POST"): "10/minute",
    ("/api/bingo/{year}/seen", "POST"): "60/minute",
    ("/api/bingo/{year}/friends", "PUT"): "20/minute",
    ("/api/bingo/{year}/share", "POST"): "10/minute",
    ("/api/bingo/{year}/share", "DELETE"): "10/minute",
    ("/api/bingo/{year}/invite", "POST"): "10/minute",
    ("/holidays/bingo", "GET"): "60/minute",
    ("/holidays/bingo/{year}/card.png", "GET"): "30/minute",
    ("/holidays/bingo/c/{token}", "GET"): "60/minute",
    ("/holidays/bingo/c/{token}/card.png", "GET"): "30/minute",
    ("/holidays/bingo/with/{token}", "GET"): "30/minute",
}
for route in bingo_router.router.routes:
    for method in getattr(route, "methods", set()) or ():
        limit = BINGO_LIMITS.get((getattr(route, "path", None), method))
        if limit:
            bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(bingo_router.router)

from .routers import deals_guide as deals_guide_router
app.include_router(deals_guide_router.router)

from .routers import tier_list as tier_list_router
rate_limited_tier_templates = limiter.limit("60/minute")(tier_list_router.tier_list_templates)
rate_limited_tier_library = limiter.limit("30/minute")(tier_list_router.tier_list_library)
rate_limited_tier_image = limiter.limit("240/minute")(tier_list_router.tier_list_image)
TIER_SHARE_LIMITS = {
    "/api/tier-list/shares": {"POST": "10/minute;60/day"},
    "/api/tier-list/shares/mine": {"GET": "30/minute"},
    "/api/tier-list/shares/claim": {"POST": "10/minute"},
    "/api/tier-list/shares/{token}": {"GET": "60/minute", "PUT": "40/minute", "DELETE": "20/minute"},
    "/tier-list/s/{token}/card.png": {"GET": "30/minute"},
    # Every open of a shared page that isn't the maker's counts a view (a write), so the page has a limit too.
    "/tier-list/s/{token}": {"GET": "60/minute"},
}
for route in tier_list_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/tier-list/templates":
        bind_rate_limited_endpoint(route, rate_limited_tier_templates)
    elif path == "/api/tier-list/library":
        bind_rate_limited_endpoint(route, rate_limited_tier_library)
    elif path == "/api/tier-list/image":
        bind_rate_limited_endpoint(route, rate_limited_tier_image)
    else:
        # Shared tier lists (Nov 2026). Making a link works without an account, so it has a daily cap as well.
        methods = getattr(route, "methods", set()) or set()
        rate = TIER_SHARE_LIMITS.get(path, {})
        for method in methods:
            if method in rate:
                bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
                break
app.include_router(tier_list_router.router)

from .routers import top_nine as top_nine_router
# Top nine (Nov 2026): anyone can make one, so making one has a daily cap, and every open of a
# shared grid that isn't the maker's counts a view (a write).
TOP_NINE_LIMITS = {
    "/api/top-nine/search": {"GET": "90/minute"},
    "/api/top-nine/suggest": {"GET": "30/minute"},
    "/api/top-nine/art": {"GET": "30/minute"},
    "/api/top-nine": {"POST": "10/minute;40/day"},
    "/api/top-nine/mine": {"GET": "30/minute"},
    "/api/top-nine/claim": {"POST": "10/minute"},
    "/api/top-nine/{token}": {"GET": "60/minute", "PUT": "40/minute", "DELETE": "20/minute"},
    "/api/top-nine/{token}/keep": {"POST": "10/minute"},
    "/api/top-nine/{token}/answer": {"POST": "20/minute"},
    "/top-nine/{token}": {"GET": "60/minute"},
    "/top-nine/{token}/post.jpg": {"GET": "30/minute"},
    "/top-nine/{token}/story.jpg": {"GET": "30/minute"},
    "/top-nine/{token}/card.png": {"GET": "30/minute"},
}
for route in top_nine_router.router.routes:
    rate = TOP_NINE_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(top_nine_router.router)

from .routers import hot_takes as hot_takes_router
# Hot takes (Dec 2026): anyone can write a set or vote, so writing one has a daily cap, and every
# open of a shared set that isn't the writer's counts a view (a write).
HOT_TAKES_LIMITS = {
    "/api/hot-takes": {"POST": "10/minute;40/day"},
    "/api/hot-takes/mine": {"GET": "30/minute"},
    "/api/hot-takes/claim": {"POST": "10/minute"},
    "/api/hot-takes/{token}": {"GET": "60/minute", "PUT": "40/minute", "DELETE": "20/minute"},
    "/api/hot-takes/{token}/vote": {"POST": "60/minute;600/day"},
    "/hot-takes/{token}": {"GET": "60/minute"},
    "/hot-takes/{token}/card.png": {"GET": "30/minute"},
    "/hot-takes/{token}/story.jpg": {"GET": "30/minute"},
}
for route in hot_takes_router.router.routes:
    rate = HOT_TAKES_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(hot_takes_router.router)

from .routers import our_year as our_year_router
# Our year (Dec 2026): anyone with a board's link can answer without an account, so starting a board has a
# daily cap and answering is limited per address.
OUR_YEAR_LIMITS = {
    "/api/our-year": {"POST": "10/minute;30/day"},
    "/api/our-year/mine": {"GET": "30/minute"},
    "/api/our-year/claim": {"POST": "10/minute"},
    "/api/our-year/{token}": {"GET": "60/minute", "PATCH": "30/minute", "DELETE": "10/minute"},
    "/api/our-year/{token}/me": {"POST": "30/minute"},
    "/api/our-year/{token}/answers": {"POST": "10/minute;60/day"},
    "/api/our-year/{token}/answers/{answer_id}": {"DELETE": "30/minute"},
    "/api/our-year/{token}/keep": {"POST": "10/minute"},
    "/our-year": {"GET": "60/minute"},
    "/our-year/{token}": {"GET": "60/minute"},
    "/our-year/{token}/post.jpg": {"GET": "30/minute"},
    "/our-year/{token}/card.png": {"GET": "30/minute"},
}
for route in our_year_router.router.routes:
    rate = OUR_YEAR_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(our_year_router.router)

from .routers import predictions as predictions_router
# Call it (Dec 2026): anyone with a league's link can play without an account, so starting a league has a
# daily cap and joining is limited per address. Entering answers is admin-only.
PREDICTIONS_LIMITS = {
    "/api/predictions": {"POST": "10/minute;30/day"},
    "/api/predictions/mine": {"GET": "30/minute"},
    "/api/predictions/claim": {"POST": "10/minute"},
    "/api/predictions/results": {"POST": "30/minute"},
    "/api/predictions/{token}": {"GET": "60/minute", "PATCH": "30/minute", "DELETE": "10/minute"},
    "/api/predictions/{token}/me": {"POST": "30/minute"},
    "/api/predictions/{token}/ballots": {"POST": "10/minute;60/day"},
    "/api/predictions/{token}/ballots/{ballot_id}": {"DELETE": "30/minute"},
    "/api/predictions/{token}/keep": {"POST": "10/minute"},
    "/predictions": {"GET": "60/minute"},
    "/predictions/{token}": {"GET": "60/minute"},
    "/predictions/{token}/card.png": {"GET": "30/minute"},
    "/predictions/{token}/calls/{ballot_id}.jpg": {"GET": "30/minute"},
}
for route in predictions_router.router.routes:
    rate = PREDICTIONS_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(predictions_router.router)

from .routers import brackets as brackets_router
# Brackets (Dec 2026): anyone with a link can vote without an account, so making one has a daily cap and
# voting is limited per address. The site's own brackets take the most votes, hence the higher vote limit.
BRACKET_LIMITS = {
    "/api/bracket": {"POST": "10/minute;30/day"},
    "/api/bracket/mine": {"GET": "30/minute"},
    "/api/bracket/claim": {"POST": "10/minute"},
    "/api/bracket/{ref}": {"GET": "60/minute", "DELETE": "10/minute"},
    "/api/bracket/{ref}/vote": {"POST": "60/minute;600/day"},
    "/api/bracket/{ref}/close": {"POST": "20/minute"},
    "/bracket": {"GET": "60/minute"},
    "/bracket/b/{token}": {"GET": "60/minute"},
    "/bracket/{slug}": {"GET": "60/minute"},
    "/bracket/b/{token}/card.png": {"GET": "30/minute"},
    "/bracket/{slug}/card.png": {"GET": "30/minute"},
}
for route in brackets_router.router.routes:
    rate = BRACKET_LIMITS.get(getattr(route, "path", None), {})
    for method in getattr(route, "methods", set()) or set():
        if method in rate:
            bind_rate_limited_endpoint(route, limiter.limit(rate[method])(route.endpoint))
            break
app.include_router(brackets_router.router)

from .routers import daily as daily_router
rate_limited_daily_guess = limiter.limit("120/minute")(daily_router.daily_guess)
rate_limited_daily_add = limiter.limit("30/minute")(daily_router.daily_add)
for route in daily_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/daily/{number}/guess":
        bind_rate_limited_endpoint(route, rate_limited_daily_guess)
    elif path == "/api/daily/add":
        bind_rate_limited_endpoint(route, rate_limited_daily_add)
app.include_router(daily_router.router)

from .routers import calendar as calendar_router
rate_limited_calendar_all = limiter.limit("60/minute")(calendar_router.release_radar_calendar)
rate_limited_calendar_section = limiter.limit("60/minute")(calendar_router.release_radar_section_calendar)
rate_limited_calendar_member = limiter.limit("30/minute")(calendar_router.member_calendar)
for route in calendar_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/calendar/release-radar.ics":
        bind_rate_limited_endpoint(route, rate_limited_calendar_all)
    elif path == "/calendar/release-radar/{feed}.ics":
        bind_rate_limited_endpoint(route, rate_limited_calendar_section)
    elif path == "/calendar/u/feed-{token}.ics":
        bind_rate_limited_endpoint(route, rate_limited_calendar_member)
app.include_router(calendar_router.router)

from .routers import taste_match as taste_match_router
rate_limited_taste_overview = limiter.limit("30/minute")(taste_match_router.friends_overview)
rate_limited_taste_match = limiter.limit("60/minute")(taste_match_router.friend_match)
rate_limited_taste_add = limiter.limit("30/minute")(taste_match_router.add_friend_pick)
for route in taste_match_router.router.routes:
    path = getattr(route, "path", None)
    if path == "/api/taste-match/friends":
        bind_rate_limited_endpoint(route, rate_limited_taste_overview)
    elif path == "/api/taste-match/friends/{friend_id}":
        bind_rate_limited_endpoint(route, rate_limited_taste_match)
    elif path == "/api/taste-match/friends/{friend_id}/add":
        bind_rate_limited_endpoint(route, rate_limited_taste_add)
app.include_router(taste_match_router.router)

from .routers import taste_compare as taste_compare_router
# The page and card are opened from shared links, so they get the same room as profile pages.
TASTE_COMPARE_LIMITS = {
    "/u/{handle}/match": "60/minute",
    "/u/id/{user_id:database_id}/match": "60/minute",
    "/u/{handle}/match/card.png": "60/minute",
    "/u/id/{user_id:database_id}/match/card.png": "60/minute",
    "/api/taste-match/u/{owner_id}/guess": "20/minute",
    "/api/taste-match/u/{owner_id}": "30/minute",
    "/api/taste-match/u/{owner_id}/answers": "10/minute",
}
for route in taste_compare_router.router.routes:
    limit = TASTE_COMPARE_LIMITS.get(getattr(route, "path", None))
    if limit:
        bind_rate_limited_endpoint(route, limiter.limit(limit)(route.endpoint))
app.include_router(taste_compare_router.router)

from .routers import shared_lists as shared_lists_router
rate_limited_list_create = limiter.limit("20/hour")(shared_lists_router.create_list)
rate_limited_list_join = limiter.limit("30/minute")(shared_lists_router.join_list)
rate_limited_list_item = limiter.limit("60/minute")(shared_lists_router.add_item)
rate_limited_list_member = limiter.limit("30/minute")(shared_lists_router.add_member)
for route in shared_lists_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/lists" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_list_create)
    elif path == "/api/lists/join/{token}":
        bind_rate_limited_endpoint(route, rate_limited_list_join)
    elif path == "/api/lists/{list_id}/items" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_list_item)
    elif path == "/api/lists/{list_id}/members" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_list_member)
app.include_router(shared_lists_router.router)

from .routers import clubs as clubs_router
rate_limited_club_start = limiter.limit("20/hour")(clubs_router.start_pick)
rate_limited_club_post = limiter.limit("30/minute")(clubs_router.add_post)
for route in clubs_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/lists/{list_id}/club" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_club_start)
    elif path == "/api/lists/{list_id}/club/{round_id}/posts" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_club_post)
app.include_router(clubs_router.router)

from .routers import friend_recs as friend_recs_router
rate_limited_rec_send = limiter.limit("30/hour")(friend_recs_router.send_recommendation)
rate_limited_rec_link = limiter.limit("30/hour")(friend_recs_router.share_link)
rate_limited_rec_claim = limiter.limit("30/hour")(friend_recs_router.claim_link)
rate_limited_rec_page = limiter.limit("60/minute")(friend_recs_router.link_page)
for route in friend_recs_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/friend-recs" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_rec_send)
    elif path == "/api/friend-recs/link":
        bind_rate_limited_endpoint(route, rate_limited_rec_link)
    elif path == "/api/friend-recs/claim/{token}":
        bind_rate_limited_endpoint(route, rate_limited_rec_claim)
    elif path == "/r/{token}":
        bind_rate_limited_endpoint(route, rate_limited_rec_page)
app.include_router(friend_recs_router.router)

from .routers import friend_feed as friend_feed_router
rate_limited_feed_cheer = limiter.limit("120/hour")(friend_feed_router.cheer)
rate_limited_feed_save = limiter.limit("60/hour")(friend_feed_router.save)
for route in friend_feed_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/friend-feed/cheer":
        bind_rate_limited_endpoint(route, rate_limited_feed_cheer)
    elif path == "/api/friend-feed/save":
        bind_rate_limited_endpoint(route, rate_limited_feed_save)
app.include_router(friend_feed_router.router)

from .routers import follows as follows_router
rate_limited_follow = limiter.limit("30/minute")(follows_router.follow)
rate_limited_unfollow = limiter.limit("30/minute")(follows_router.unfollow)
rate_limited_remove_follower = limiter.limit("30/minute")(follows_router.remove_follower)
for route in follows_router.router.routes:
    path, methods = getattr(route, "path", None), getattr(route, "methods", set())
    if path == "/api/follows/{user_id:database_id}" and "POST" in methods:
        bind_rate_limited_endpoint(route, rate_limited_follow)
    elif path == "/api/follows/{user_id:database_id}" and "DELETE" in methods:
        bind_rate_limited_endpoint(route, rate_limited_unfollow)
    elif path == "/api/follows/followers/{user_id:database_id}":
        bind_rate_limited_endpoint(route, rate_limited_remove_follower)
app.include_router(follows_router.router)

from .routers import find_people as find_people_router
# Each suggestions request reads the member's whole library and builds a few profiles.
rate_limited_find_people = {
    ("/api/people/suggestions", "GET"): limiter.limit("30/minute")(find_people_router.people_suggestions),
    ("/api/people/rail", "GET"): limiter.limit("30/minute")(find_people_router.people_rail),
    ("/api/people/dismiss/{user_id:database_id}", "POST"): limiter.limit("60/minute")(find_people_router.dismiss),
    ("/api/people/dismiss/{user_id:database_id}", "DELETE"): limiter.limit("60/minute")(find_people_router.undismiss),
    ("/api/people/event", "POST"): limiter.limit("30/minute")(find_people_router.people_event),
}
for route in find_people_router.router.routes:
    for method in getattr(route, "methods", set()):
        limited = rate_limited_find_people.get((getattr(route, "path", None), method))
        if limited is not None:
            bind_rate_limited_endpoint(route, limited)
app.include_router(find_people_router.router)

from .routers import binge_calculator as binge_calculator_router
rate_limited_binge = {
    "/api/binge-calculator/length": limiter.limit("60/minute")(binge_calculator_router.binge_length),
    # These read (or add to) the member's whole library, so they get limits like the other library reads.
    "/api/binge-calculator/mine": limiter.limit("30/minute")(binge_calculator_router.binge_mine),
    "/api/binge-calculator/{slug}/progress": limiter.limit("60/minute")(binge_calculator_router.binge_progress),
    "/api/binge-calculator/{slug}/add": limiter.limit("20/minute")(binge_calculator_router.binge_add),
}
rate_limited_binge_length = rate_limited_binge["/api/binge-calculator/length"]
for route in binge_calculator_router.router.routes:
    if getattr(route, "path", None) in rate_limited_binge:
        bind_rate_limited_endpoint(route, rate_limited_binge[route.path])
app.include_router(binge_calculator_router.router)

from .routers import review_inbox as review_inbox_router
rate_limited_review_inbox = {
    # The list reads every private review a member has, so it gets a limit like the writes.
    "/api/review-inbox": limiter.limit("30/minute")(review_inbox_router.list_reviews),
    "/api/review-inbox/share": limiter.limit("30/minute")(review_inbox_router.share_review),
    "/api/review-inbox/keep": limiter.limit("30/minute")(review_inbox_router.keep_review),
    "/api/review-inbox/undo": limiter.limit("30/minute")(review_inbox_router.undo_answer),
}
for route in review_inbox_router.router.routes:
    if getattr(route, "path", None) in rate_limited_review_inbox:
        bind_rate_limited_endpoint(route, rate_limited_review_inbox[route.path])
app.include_router(review_inbox_router.router)

from .routers import home_today as home_today_router
for route in home_today_router.router.routes:
    if getattr(route, "path", None) == "/api/home/today":
        bind_rate_limited_endpoint(route, limiter.limit("60/minute")(home_today_router.today))
app.include_router(home_today_router.router)


def library_log_in_buttons(html: str) -> str:
    """The library page's own log-in card, shown when a session ends while it is open.

    It lacked the Google button, and most accounts are made with Google, so those
    members had no way back in from it (Nov 28 2026 sweep).
    """
    from . import google_signin
    google = google_signin.configured()
    for form, label in (("login", "Log in with Google"), ("register", "Sign up with Google")):
        html = html.replace(f"<!--GOOGLE_SIGNIN:{form}-->", google_signin_html(label, form == "register") if google else "", 1)
    return html


async def _session_cookie_alive(request: Request) -> bool:
    """Whether the session cookie still signs this browser in.

    A cookie can outlive its session: the password changed on another device, the
    member signed out everywhere, or the account was deactivated. The homepage used
    to send the library to any cookie, so those browsers got an empty library with a
    log-in box that had no Google button, and Google's two-factor return
    (/?two_factor=1) never showed its code box (Nov 28 2026 sweep).
    """
    if decode_access_token(request.cookies.get(AUTH_COOKIE_NAME) or "") is None:
        return False
    from .dependencies import cookie_session_user, session_scope
    try:
        provider = request.app.dependency_overrides.get(get_db, get_db)
        async with session_scope(provider) as db:
            return await run_in_threadpool(cookie_session_user, request, db) is not None
    except Exception as exc:
        # A database hiccup must not sign anyone out: keep the library page.
        print(f"Homepage session check failed: {type(exc).__name__}")
        return True


@app.get("/", tags=["root"])
@app.head("/", tags=["root"])
async def read_root(request: Request):
    html_file = os.path.join(os.path.dirname(__file__), "templates", "index.html")
    if os.path.exists(html_file):
        with open(html_file, "r", encoding="utf-8") as file:
            html = apply_app_chrome(file.read())
            had_cookie = bool(request.cookies.get(AUTH_COOKIE_NAME))
            authenticated_shell = had_cookie and await _session_cookie_alive(request)
            if (authenticated_shell and request.method == "GET" and not request.query_params
                    and request.cookies.get(start_flow.COOKIE) == "1"):
                # A new account's first visit: the start page, once (it clears the cookie).
                return RedirectResponse("/start", status_code=303)
            if not authenticated_shell:
                await run_in_threadpool(_warm_homepage_sections)
                html = public_root_html(html, request)
                if request.method == "GET" and "token" not in request.query_params:
                    funnel.record("landing_viewed", request)
            else:
                _, dashboard_version = dashboard_assets.bundle()
                html = html.replace('src="./app.js"', f'src="./app.js?v={dashboard_version}"', 1)
                html = dashboard_assets.bundle_stylesheets(html)
                # Signed-in pages show the Friends button; drawing it from the start keeps
                # the toolbar from re-wrapping (and the page from shifting) once scripts run.
                html = html.replace('aria-controls="friendsSidebar" hidden>', 'aria-controls="friendsSidebar">', 1)
                html = library_log_in_buttons(html)
            response = nonce_html_response(html)
            response.headers["Cache-Control"] = "private, no-store" if authenticated_shell else "no-cache"
            response.headers["Vary"] = "Cookie"
            if had_cookie and not authenticated_shell:
                clear_auth_cookie(response)  # Ended for good; the log-in card says so.
            return response
    return {"message": "OmniTrackr API is running 🚀"}


# Privacy Policy endpoint
@app.get("/privacy", tags=["public"])
async def privacy_policy(request: Request):
    """Serve the privacy policy page."""
    response = strict_template_response("privacy.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Privacy policy not found")


@app.get("/advertising", tags=["public"])
async def advertising_page(request: Request):
    response = strict_template_response("advertising.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/content-quality", tags=["public"])
async def content_quality_page(request: Request):
    from . import editorial_index
    response = strict_template_response("content_quality.html", request, {
        "<!--EDITOR_SENTENCE-->": editorial_index.editor_label(),
        "<!--GUIDE_LEDGER-->": editorial_index.ledger_html(),
    })
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/corrections", tags=["public"])
async def corrections_page(request: Request):
    from . import corrections_log
    response = strict_template_response("corrections.html", request, {
        "<!--LOG_MODIFIED-->": corrections_log.latest_date(),
        "<!--CORRECTIONS_LOG-->": corrections_log.log_html(),
        "<!--POLICY_LOG-->": corrections_log.policy_html(),
    })
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/site-map", tags=["public"])
async def site_map_page(request: Request):
    from . import editorial_index
    response = strict_template_response("site_map.html", request,
                                        {"<!--GUIDE_DIRECTORY-->": editorial_index.directory_html()})
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/about", tags=["public"])
async def about_page(request: Request):
    from . import editorial_index
    response = strict_template_response("about.html", request,
                                        {"<!--GUIDE_COUNT-->": f"{len(editorial_index.entries()):,}"})
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/faq", tags=["public"])
async def faq_page(request: Request):
    response = strict_template_response("faq.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/guides", tags=["public"])
async def guides_page(request: Request):
    from . import guide_library
    # ?format=anime opens the library filtered to one format; the canonical link stays /guides.
    response = strict_template_response("guides.html", request,
                                        guide_library.replacements(request.query_params.get("format")))
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/compare", tags=["public"])
async def compare_page(request: Request):
    response = strict_template_response("compare.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/use-cases", tags=["public"])
async def use_cases_page(request: Request):
    response = strict_template_response("use_cases.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/changelog", tags=["public"])
async def changelog_page(request: Request):
    response = strict_template_response("changelog.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/tv-show-tracker", tags=["public"])
async def tv_show_tracker_page(request: Request):
    response = strict_template_response("tv_show_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/game-tracker", tags=["public"])
async def game_tracker_page(request: Request):
    response = strict_template_response("game_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/movie-tracker", tags=["public"])
async def movie_tracker_page(request: Request):
    response = strict_template_response("movie_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/anime-tracker", tags=["public"])
async def anime_tracker_page(request: Request):
    response = strict_template_response("anime_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/book-tracker", tags=["public"])
async def book_tracker_page(request: Request):
    response = strict_template_response("book_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/manga-tracker", tags=["public"])
async def manga_tracker_page(request: Request):
    response = strict_template_response("manga_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/podcast-tracker", tags=["public"])
async def podcast_tracker_page(request: Request):
    response = strict_template_response("podcast_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/audiobook-tracker", tags=["public"])
async def audiobook_tracker_page(request: Request):
    response = strict_template_response("audiobook_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/music-tracker", tags=["public"])
async def music_tracker_page(request: Request):
    response = strict_template_response("music_tracker.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/media-statistics", tags=["public"])
async def media_statistics_page(request: Request):
    response = strict_template_response("media_statistics.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/export-import-guide", tags=["public"])
async def export_import_guide_page(request: Request):
    response = strict_template_response("export_import_guide.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/switch", tags=["public"])
async def switch_page(request: Request):
    response = strict_template_response("switch.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/switch/{slug}", tags=["public"])
async def switch_source_page(slug: str, request: Request):
    from .switch_pages import render
    found = render(slug)
    if found is None:
        raise HTTPException(status_code=404, detail="Page not found")
    replacements, reader_page = found
    response = strict_template_response("switch_source.html", request, replacements, reader_page)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/media-tracker-checklist", tags=["public"])
async def media_tracker_checklist_page(request: Request):
    response = strict_template_response("media_tracker_checklist.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/tracking-templates", tags=["public"])
async def tracking_templates_page(request: Request):
    response = strict_template_response("tracking_templates.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/review-guidelines", tags=["public"])
async def review_guidelines_page(request: Request):
    response = strict_template_response("review_guidelines.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/sample-library", tags=["public"])
async def sample_library_page(request: Request):
    response = strict_template_response("sample_library.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/demo", tags=["public"])
async def demo_page(request: Request):
    response = strict_template_response("demo.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/media-tracking", tags=["public"])
async def media_tracking_page(request: Request):
    response = strict_template_response("media_tracking.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/terms", tags=["public"])
async def terms_page(request: Request):
    response = strict_template_response("terms.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/contact", tags=["public"])
async def contact_page(request: Request):
    response = strict_template_response("contact.html", request)
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/supporters", tags=["public"])
def supporters_page(request: Request, db: Session = Depends(get_db)):
    response = strict_template_response("supporters.html", request, replacements=supporters.page_sections(db))
    if response:
        return response
    raise HTTPException(status_code=404, detail="Page not found")


# Public endpoint for user count
@app.get("/api/user-count", response_model=schemas.UserCount, tags=["public"])
@limiter.limit("30/minute")  # Rate limit: 30 requests per minute per IP
def get_user_count(request: Request, db: Session = Depends(get_db)):
    """Get total number of active user accounts. Public endpoint for landing page."""
    try:
        count = db.query(models.User).filter(models.User.is_active == True).count()
        return schemas.UserCount(count=count)
    except Exception:
        # Graceful degradation: return 0 on error rather than exposing errors
        return schemas.UserCount(count=0)


# Auto-browser opening functionality
def open_browser():
    """Open the default web browser to the OmniTrackr UI"""
    import webbrowser
    import time
    import threading

    def delayed_open():
        time.sleep(2)  # Wait 2 seconds for server to start
        webbrowser.open("http://127.0.0.1:8000")

    # Start browser opening in a separate thread
    browser_thread = threading.Thread(target=delayed_open, daemon=True)
    browser_thread.start()


if __name__ == "__main__":
    import uvicorn

    open_browser()
    uvicorn.run(app, host="127.0.0.1", port=8000)
