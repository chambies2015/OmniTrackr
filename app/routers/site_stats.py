"""Owner-only Site stats: growth, traffic, engagement and system health.

The page shell at /site-stats contains no data; the numbers come from
/api/site-stats/overview, which requires a signed-in admin (see admin_access).
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import account_removal, editorial_collections, funnel, google_signin, models, release_radar, search_journey, supporters
from ..admin_access import is_site_admin
from ..csp import strict_html_response
from ..dependencies import get_current_user, get_db
from ..site_traffic import RECORDER
from .collections import _moderator_site_insights

router = APIRouter(tags=["site-stats"])

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "site_stats.html"
LIBRARY_MODELS = (
    ("movies", "Movies", models.Movie),
    ("tv_shows", "TV shows", models.TVShow),
    ("anime", "Anime", models.Anime),
    ("video_games", "Video games", models.VideoGame),
    ("music", "Music", models.Music),
    ("books", "Books", models.Book),
    ("manga", "Manga", models.Manga),
    ("podcasts", "Podcasts", models.Podcast),
    ("audiobooks", "Audiobooks", models.Audiobook),
)
RADAR_LABELS = {"movies": "Movies", "tv": "TV", "anime": "Anime", "games": "Games"}


def _require_admin(user: models.User) -> None:
    if not is_site_admin(user):
        raise HTTPException(status_code=403, detail="Site stats are only available to the site owner")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


@router.get("/site-stats", include_in_schema=False)
async def site_stats_page():
    response = strict_html_response(TEMPLATE.read_text(encoding="utf-8"))
    _no_store(response)
    return response


@router.get("/api/site-stats/access")
async def site_stats_access(response: Response, current_user: models.User = Depends(get_current_user)):
    """Lets the dashboard decide whether to show the Site stats link."""
    _no_store(response)
    return {"admin": is_site_admin(current_user)}


def _counts_between(db: Session, column, start: datetime, end: datetime | None = None) -> int:
    query = db.query(func.count()).filter(column >= start)
    if end is not None:
        query = query.filter(column < end)
    return int(query.scalar() or 0)


def _active_since(db: Session, start: datetime) -> int:
    """Members who logged in or opened OmniTrackr on a still-open session since `start`."""
    return int(db.query(func.count(models.User.id)).filter(or_(
        models.User.last_login_at >= start, models.User.last_seen_on >= start.date())).scalar() or 0)


TRAFFIC_KINDS = {
    # set: (totals kind, {breakdown name: kind})
    "all": ("total", {"page": "page", "source": "source", "device": "device", "audience": "audience"}),
    "human": ("human_total", {"page": "human_page", "source": "human_source",
                              "device": "human_device", "audience": "human_audience"}),
}


def _traffic(db: Session, days: int, today: date) -> dict:
    """Page views and visitors twice over: every request ("all") and likely people ("human").

    The top-level keys stay the "all" numbers, as before; "human" holds the same shape.
    """
    table = models.SiteTrafficDaily
    start = today - timedelta(days=days - 1)
    previous_start = start - timedelta(days=days)
    rows = db.query(table.day, table.kind, table.key, table.count).filter(table.day >= previous_start).all()
    first_day = db.query(func.min(table.day)).filter(table.kind == "total").scalar()
    first_human_day = db.query(func.min(table.day)).filter(table.kind == "human_total").scalar()

    sets = {}
    for name, (total_kind, breakdown_kinds) in TRAFFIC_KINDS.items():
        sets[name] = {
            "total_kind": total_kind,
            "kinds": {kind: label for label, kind in breakdown_kinds.items()},
            "series": {start + timedelta(days=offset): {"views": 0, "visitors": 0} for offset in range(days)},
            "current": {"views": 0, "visitors": 0},
            "previous": {"views": 0, "visitors": 0},
            "breakdowns": {label: {} for label in breakdown_kinds},
        }
    for day, kind, key, count in rows:
        in_current = day >= start
        for data in sets.values():
            if kind == data["total_kind"] and key in data["current"]:
                if in_current:
                    data["current"][key] += count
                    if day in data["series"]:
                        data["series"][day][key] += count
                else:
                    data["previous"][key] += count
            elif kind in data["kinds"] and in_current:
                bucket = data["breakdowns"][data["kinds"][kind]]
                bucket[key] = bucket.get(key, 0) + count

    def shaped(data: dict, since) -> dict:
        def top(name: str, limit: int) -> list[dict]:
            ordered = sorted(data["breakdowns"][name].items(), key=lambda pair: (-pair[1], pair[0]))
            return [{"key": key, "count": count} for key, count in ordered[:limit]]

        return {
            "tracking_since": since.isoformat() if since else None,
            "today": data["series"].get(today, {"views": 0, "visitors": 0}),
            "totals": data["current"],
            "previous_totals": data["previous"],
            "series": [{"date": day.isoformat(), **values} for day, values in sorted(data["series"].items())],
            "top_pages": top("page", 15),
            "sources": top("source", 12),
            "devices": top("device", 5),
            "audience": top("audience", 3),
        }

    return {**shaped(sets["all"], first_day), "enabled": RECORDER.enabled,
            "human": shaped(sets["human"], first_human_day)}


def _popular_titles(db: Session, limit: int = 12) -> list[dict]:
    """Titles saved by the most distinct members (only titles in 2+ libraries)."""
    rows = []
    editors = db.query(models.User.id).filter(models.User.username == editorial_collections.EDITOR_USERNAME)
    for key, label, model in LIBRARY_MODELS:
        title = func.lower(func.trim(model.title))
        for normalized, display, members in db.query(
            title, func.min(model.title), func.count(func.distinct(model.user_id))
        ).filter(~model.user_id.in_(editors)).group_by(title).having(func.count(func.distinct(model.user_id)) >= 2).order_by(
            func.count(func.distinct(model.user_id)).desc()
        ).limit(limit).all():
            rows.append({"category": label, "title": display, "members": int(members)})
    rows.sort(key=lambda row: (-row["members"], row["title"].lower()))
    return rows[:limit]


def _signups(db: Session, days: int, today: date) -> list[dict]:
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
    counts: dict[str, int] = {}
    for created_at, in db.query(models.User.created_at).filter(models.User.created_at >= start).all():
        if created_at:
            counts[created_at.date().isoformat()] = counts.get(created_at.date().isoformat(), 0) + 1
    return [
        {"date": (today - timedelta(days=offset)).isoformat(),
         "signups": counts.get((today - timedelta(days=offset)).isoformat(), 0)}
        for offset in range(days - 1, -1, -1)
    ]


def _library_additions(db: Session, days: int, today: date) -> list[dict]:
    """Journal entries logged per day (library items themselves carry no created date)."""
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
    counts: dict[str, int] = {}
    for occurred_at, in db.query(models.ActivityEntry.created_at).filter(models.ActivityEntry.created_at >= start).all():
        if occurred_at:
            counts[occurred_at.date().isoformat()] = counts.get(occurred_at.date().isoformat(), 0) + 1
    return [
        {"date": (today - timedelta(days=offset)).isoformat(),
         "entries": counts.get((today - timedelta(days=offset)).isoformat(), 0)}
        for offset in range(days - 1, -1, -1)
    ]


def _funnel(db: Session, days: int, today: date) -> dict:
    """Sign-up funnel counters for the range (see app/funnel.py), with phones counted on their own.

    Phones, people by device and people inside other apps' browsers are counted from Nov 26 2026.
    """
    table = models.SiteTrafficDaily
    start = today - timedelta(days=days - 1)
    kinds = ("funnel", funnel.PHONE_KIND, "human_people_device", "human_app")
    grouped: dict[str, dict[str, int]] = {kind: {} for kind in kinds}
    for kind, key, value in db.query(table.kind, table.key, func.sum(table.count)).filter(
            table.kind.in_(kinds), table.day >= start).group_by(table.kind, table.key).all():
        grouped[kind][key] = int(value or 0)
    result = funnel.summary(grouped["funnel"], grouped[funnel.PHONE_KIND])
    ordered = lambda counts: [{"key": key, "count": count}  # noqa: E731
                              for key, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))]
    result["people_devices"] = ordered(grouped["human_people_device"])
    result["app_browser_people"] = ordered(grouped["human_app"])
    since = db.query(func.min(table.day)).filter(table.kind == "human_people_device").scalar()
    result["phones_since"] = since.isoformat() if since else None
    return result


def _search_journey(db: Session, days: int, today: date) -> dict:
    """Search visitors by landing section: landed, saved, started signing up, made an account."""
    table = models.SiteTrafficDaily
    start = today - timedelta(days=days - 1)
    counts = dict(db.query(table.key, func.sum(table.count)).filter(
        table.kind == search_journey.KIND, table.day >= start).group_by(table.key).all())
    return search_journey.summary({key: int(value or 0) for key, value in counts.items()})


def _retention(db: Session) -> dict:
    """Opt-in counts for features that bring members back."""
    return {
        "weekly_email_subscribers": int(db.query(func.count(models.EmailDigestSubscription.id)).scalar() or 0),
        "public_profiles": int(db.query(func.count(models.PublicProfile.id)).filter(models.PublicProfile.enabled == True).scalar() or 0),
    }


def _count(query) -> int:
    return int(query.scalar() or 0)


def _gifts(db: Session, start: datetime, days: int, now: datetime) -> dict:
    """Supporter gifts (Nov 23 2026): bought, opened and still waiting, plus page counters."""
    from .. import gift_memberships
    table = models.SiteTrafficDaily
    keys = ("gift_page_seen", "gift_link_opened", "gift_opened", "page_kofi_gift")
    counts = dict(db.query(table.key, func.sum(table.count)).filter(
        table.kind == "support", table.key.in_(keys), table.day >= (now - timedelta(days=days - 1)).date(),
    ).group_by(table.key).all())
    return {**gift_memberships.stats(db, start), **{key: int(counts.get(key) or 0) for key in keys}}


def _growth(db: Session, days: int, now: datetime) -> dict:
    """Growth features: invite links, Ko-fi supporters, weekly email, release calendars, "ask a friend", notifications and shared reviews."""
    start = now - timedelta(days=days)
    signup = models.FriendInviteSignup
    supporter = models.Supporter
    payment = models.KofiPayment
    return {
        "invites": {
            "links": _count(db.query(func.count(models.FriendInvite.id))),
            "new_links": _counts_between(db, models.FriendInvite.created_at, start),
            "signups": _counts_between(db, signup.created_at, start),
            "friends_made": _counts_between(db, signup.completed_at, start),
            "awaiting_verification": _count(db.query(func.count(signup.id)).filter(signup.completed_at.is_(None))),
            "taste_tests": _count(db.query(func.count(models.FriendInvite.id)).filter(models.FriendInvite.taste_test.is_(True))),
        },
        "supporters": {
            "active": _count(db.query(func.count(supporter.id)).filter(supporter.active_until > now)),
            "monthly": _count(db.query(func.count(supporter.id)).filter(supporter.active_until > now, supporter.monthly == True)),
            "all_time": _count(db.query(func.count(supporter.id))),
            "new": _counts_between(db, supporter.since, start),
            "payments": _count(db.query(func.count(payment.id)).filter(payment.received_at >= start, ~supporters.is_test_payment())),
            # Ko-fi test pings and payments the owner set aside don't need linking.
            "unlinked_payments": supporters.waiting_count(db),
            "gifts": _gifts(db, start, days, now),
        },
        "weekly_email": _weekly_email(db, days, now, start),
        "calendar": {
            "feeds": _count(db.query(func.count(models.CalendarFeed.id))),
            "new": _counts_between(db, models.CalendarFeed.created_at, start),
            "refreshed_7d": _count(db.query(func.count(models.CalendarFeed.id))
                                   .filter(models.CalendarFeed.last_fetched_at >= now - timedelta(days=7))),
        },
        "takes": {
            "asked": _counts_between(db, models.TakeRequest.created_at, start),
            "answered": _counts_between(db, models.TakeResponse.created_at, start),
        },
        "people": _people_to_follow(db, days, now),
        "push": _push(db, days, now, start),
        "reviews": _review_inbox(db, days, now),
        "support": _support_asks(db, days, now),
        "stay": _stay_posted(db, days, now),
        "week_one": _week_one(db, days, now),
        "app": _installed_app(db, days, now),
        "backlog_draw": _backlog_draw(db, days, now),
        "your_week": _your_week(db, days, now),
        "winter_quests": _winter_quests(db, days, now),
        "streaming": _streaming(db, days, now),
        "rankings": _rankings(db, days, now),
        "widgets": _profile_widgets(db, days, now),
    }


def _people_to_follow(db: Session, days: int, now: datetime) -> dict:
    """Find people: follows made, where they came from, follow-backs and opt-outs."""
    try:
        from .. import people_to_follow
        return people_to_follow.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _winter_quests(db: Session, days: int, now: datetime) -> dict:
    try:
        from .. import winter_quests
        return winter_quests.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _your_week(db: Session, days: int, now: datetime) -> dict:
    """Your week: paces picked, weeks kept, Sunday nudges and who came back after one."""
    try:
        from .. import your_week
        return your_week.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _streaming(db: Session, days: int, now: datetime) -> dict:
    """On your services: members who picked services, which ones, arrivals found and the notes that went out."""
    try:
        from .. import streaming_services
        return streaming_services.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _rankings(db: Session, days: int, now: datetime) -> dict:
    """Rankings: members putting their finished titles in order, answers given and top tens shared."""
    try:
        from .. import rankings
        return rankings.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _profile_widgets(db: Session, days: int, now: datetime) -> dict:
    """Profile widgets: how often they loaded on other sites, which sites, and the visits they sent back."""
    try:
        from .. import profile_widgets
        return profile_widgets.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _backlog_draw(db: Session, days: int, now: datetime) -> dict:
    """Draw from your backlog: dealt, kept, nights picked, evening emails, and who came back after their night."""
    try:
        from .. import backlog_draw
        return backlog_draw.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _week_one(db: Session, days: int, now: datetime) -> dict:
    """The first-week home card: seen, came back on a later day, reminder emails asked for and sent."""
    try:
        from .. import week_one
        return week_one.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _installed_app(db: Session, days: int, now: datetime) -> dict:
    """The installed app: offers, presses, Add to Home Screen steps, and members who open it from its icon."""
    try:
        from .. import app_install
        return app_install.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _stay_posted(db: Session, days: int, now: datetime) -> dict:
    """The "stay posted" card and the note after saving a show: shown, and which channel members picked."""
    try:
        from .. import stay_posted
        return stay_posted.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _support_asks(db: Session, days: int, now: datetime) -> dict:
    """Support notes on the dashboard, /supporters visits and Ko-fi presses, and payments that followed a press."""
    try:
        from .. import support_asks
        return support_asks.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _review_inbox(db: Session, days: int, now: datetime) -> dict:
    """The "Share your reviews" card: answers in the range and private reviews still waiting."""
    try:
        from .. import review_inbox
        return review_inbox.stats(db, days, now)
    except Exception:
        db.rollback()
        return {}


def _push(db: Session, days: int, now: datetime, start: datetime) -> dict:
    """Phone and browser notifications: devices turned on, members reached lately, pushes sent by kind."""
    from .. import web_push
    device = models.PushSubscription
    table = models.SiteTrafficDaily
    counts = db.query(table.key, func.sum(table.count)).filter(
        table.kind == "push", table.key.like("sent_%"), table.day >= (now - timedelta(days=days - 1)).date(),
    ).group_by(table.key).all()
    titles = {**web_push.TITLES, "held": "Catch-up after quiet hours"}
    places = dict(db.query(table.key, func.sum(table.count)).filter(
        table.kind == "push", table.key.like("on_%"), table.day >= (now - timedelta(days=days - 1)).date(),
    ).group_by(table.key).all())
    by_kind = sorted(({"kind": titles.get(key[5:], key[5:].replace("_", " ")), "count": int(total or 0)}
                      for key, total in counts if total), key=lambda row: -row["count"])
    return {
        "members": _count(db.query(func.count(func.distinct(device.user_id)))),
        "devices": _count(db.query(func.count(device.id))),
        "new_devices": _counts_between(db, device.created_at, start),
        "reached_7d": _count(db.query(func.count(func.distinct(device.user_id)))
                             .filter(device.last_success_at >= now - timedelta(days=7))),
        "sent": sum(row["count"] for row in by_kind),
        "sent_by_kind": by_kind[:8],
        "away_reminders": _counts_between(db, models.PushNudge.sent_at, start),
        "on_by_place": [{"place": label, "count": int(places.get(f"on_{key}") or 0)}
                        for key, label in web_push.SOURCES.items()],
    }


def _weekly_email(db: Session, days: int, now: datetime, start: datetime) -> dict:
    """Weekly email in the range: subscribers, where members switched it on and off, how many were emailed."""
    from .. import digest
    table = models.SiteTrafficDaily
    counts = dict(db.query(table.key, func.sum(table.count)).filter(
        table.kind == "email", table.key.like("weekly_%"), table.day >= (now - timedelta(days=days - 1)).date(),
    ).group_by(table.key).all())
    by_place = lambda prefix: {source: int(counts.get(f"{prefix}{source}") or 0) for source in digest.SOURCES}
    opted_in = by_place("weekly_on_")
    opted_out = by_place("weekly_off_")
    return {
        "subscribers": _count(db.query(func.count(models.EmailDigestSubscription.id))),
        "new": _counts_between(db, models.EmailDigestSubscription.created_at, start),
        "opted_in_by_place": [{"place": digest.SOURCES[source], "count": opted_in[source]} for source in digest.SOURCES],
        "opted_out": sum(opted_out.values()),
        "opted_out_by_place": [{"place": digest.SOURCES[source], "count": opted_out[source]}
                               for source in digest.SOURCES if source in digest.OFF_SOURCES],
        "emailed": _counts_between(db, models.EmailDigestSubscription.last_sent_at, start),
        "emailed_7d": _counts_between(db, models.EmailDigestSubscription.last_sent_at, now - timedelta(days=7)),
        "preview": _weekly_preview_stats(db, days, now),
    }


def _weekly_preview_stats(db: Session, days: int, now: datetime) -> dict | None:
    try:
        from .. import weekly_preview
        return weekly_preview.stats(db, days, now)
    except Exception:
        db.rollback()
        return None


def _announcement_status(db: Session) -> dict | None:
    try:
        from .. import announcements
        return announcements.status(db)
    except Exception:
        db.rollback()
        return None


def _comeback_status(db: Session) -> dict | None:
    try:
        from .. import comeback
        return comeback.status(db)
    except Exception:
        db.rollback()
        return None


def _welcome_status(db: Session) -> dict | None:
    try:
        from .. import welcome_emails
        return welcome_emails.status(db)
    except Exception:
        db.rollback()
        return None


def _check_in_status(db: Session, days: int, now: datetime) -> dict | None:
    try:
        from .. import check_in
        return check_in.status(db, now, days)
    except Exception:
        db.rollback()
        return None


def _year_fill_status(db: Session, days: int, now: datetime) -> dict | None:
    try:
        from .. import year_fill
        return year_fill.status(db, now, days)
    except Exception:
        db.rollback()
        return None


# Other lookups share the title_metadata table under their own key prefixes. They used to be
# counted as title pages, so a show that isn't airing, or AniList being busy for a release
# calendar refresh, showed up as a title page "not found" or "error".
OTHER_LOOKUPS = (("episodes:", "episode_guides"), ("airing:", "release_schedules"))
PROBLEMS_SHOWN = 10


def _title_details(db: Session) -> dict:
    """How many title pages have their public facts cached (filled in by a background job).

    Where-to-watch lookups ("where:" keys) are left out: a film that streams nowhere is a
    normal answer. Episode guides and release schedules are counted on their own lines.
    """
    def counts(*conditions) -> dict:
        rows = dict(db.query(models.TitleMetadata.status, func.count(models.TitleMetadata.id))
                    .filter(*conditions).group_by(models.TitleMetadata.status).all())
        return {"found": int(rows.get("ok", 0)) + int(rows.get("ended", 0)),
                "not_found": int(rows.get("miss", 0)), "errors": int(rows.get("error", 0))}

    others = [prefix for prefix, _ in OTHER_LOOKUPS] + ["where:"]
    page_rows = [~models.TitleMetadata.key.startswith(prefix) for prefix in others]
    result = counts(*page_rows)
    for prefix, name in OTHER_LOOKUPS:
        result[name] = counts(models.TitleMetadata.key.startswith(prefix))
    problems = []
    rows = (db.query(models.TitleMetadata.key, models.TitleMetadata.status, models.TitleMetadata.data,
                     models.TitleMetadata.fetched_at)
            .filter(*page_rows, models.TitleMetadata.status.in_(("miss", "error")))
            .order_by(models.TitleMetadata.fetched_at.desc()).limit(PROBLEMS_SHOWN).all())
    for key, status, data, fetched_at in rows:
        try:
            reason = (json.loads(data) or {}).get("reason") if data else None
        except (ValueError, AttributeError):
            reason = None
        kind, _, rest = key.partition(":")
        title, _, year = rest.rpartition(":")
        problems.append({"kind": kind, "title": title, "year": year or None, "status": status,
                         "reason": reason or ("Saved before reasons were kept" if status == "error" else "No source had this title"),
                         "checked": fetched_at.strftime("%Y-%m-%d %H:%M") if fetched_at else None})
    result["problems"] = problems
    return result


def _system() -> dict:
    database_url = os.getenv("DATABASE_URL", "")
    radar = []
    now = time.time()
    for category in release_radar.CATEGORY_ORDER:
        try:
            window = release_radar.current_window(category)
            entry = release_radar.CACHE.entries.get(window.cache_key) or release_radar.CACHE.peek(window)
        except Exception:
            entry, window = None, None
        fetched = (entry or {}).get("fetched_at") or 0
        radar.append({
            "category": RADAR_LABELS.get(category, category),
            "window": window.slug if window else None,
            "items": len((entry or {}).get("items") or []),
            "age_hours": round((now - fetched) / 3600, 1) if fetched else None,
            "error": (entry or {}).get("error"),
        })
    return {
        "database": "PostgreSQL" if database_url.startswith(("postgres", "postgresql")) else "SQLite",
        "environment": os.getenv("ENVIRONMENT", "development"),
        "integrations": [
            {"name": "OMDb (movie/TV posters)", "configured": bool(os.getenv("OMDB_API_KEY"))},
            {"name": "RAWG (games + Release Radar games)", "configured": bool(os.getenv("RAWG_API_KEY"))},
            {"name": "Email (verification + resets)", "configured": bool(os.getenv("MAIL_USERNAME") and os.getenv("MAIL_PASSWORD"))},
            {"name": "Google sign-in", "configured": google_signin.configured()},
            {"name": "Amazon Associates tag", "configured": bool(os.getenv("AMAZON_ASSOCIATES_TAG"))},
            {"name": "AdSense publisher id", "configured": bool(os.getenv("ADSENSE_PUBLISHER_ID", "pub-7271682066779719"))},
            {"name": "Traffic counting", "configured": RECORDER.enabled},
        ],
        "release_radar": radar,
    }


@router.get("/api/site-stats/overview")
def site_stats_overview(
    response: Response,
    days: int = Query(30, ge=7, le=90),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)
    _no_store(response)
    # Include the counts still waiting in memory so the page is current.
    try:
        RECORDER.flush()
    except Exception:
        pass
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = now.date()
    insights = _moderator_site_insights(db)
    members = {
        "active_24_hours": _active_since(db, now - timedelta(hours=24)),
        "active_7_days": _active_since(db, now - timedelta(days=7)),
        "active_30_days": _active_since(db, now - timedelta(days=30)),
        "new_today": _counts_between(db, models.User.created_at, datetime.combine(today, datetime.min.time())),
        "new_in_range": _counts_between(db, models.User.created_at, now - timedelta(days=days)),
        "new_previous_range": _counts_between(
            db, models.User.created_at, now - timedelta(days=days * 2), now - timedelta(days=days)
        ),
    }
    return {
        "generated_at": now.isoformat() + "Z",
        "days": days,
        "viewer": current_user.username,
        "members": members,
        "signups": _signups(db, days, today),
        "journal_activity": _library_additions(db, days, today),
        "traffic": _traffic(db, days, today),
        "funnel": _funnel(db, days, today),
        "search_journey": _search_journey(db, days, today),
        "retention": _retention(db),
        "growth": _growth(db, days, now),
        "popular_titles": _popular_titles(db),
        "insights": insights,
        "system": {**_system(), "title_details": _title_details(db)},
        "editor_collections": editorial_collections.status(db),
        "announcement": _announcement_status(db),
        "comeback": _comeback_status(db),
        "welcome": _welcome_status(db),
        "check_in": _check_in_status(db, days, now),
        "year_fill": _year_fill_status(db, days, now),
    }


@router.post("/api/site-stats/editor-collections")
async def publish_editor_collections(
    request: Request,
    response: Response,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Publish the starter public collections (idempotent; existing ones are left alone)."""
    _require_admin(current_user)
    _no_store(response)
    client = getattr(request.app.state, "external_api_client", None)
    try:
        return await editorial_collections.publish(db, client)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error))


class FunnelEvent(BaseModel):
    event: str = Field(..., max_length=40)


class PageVisit(BaseModel):
    path: str = Field(..., max_length=300)
    referrer: str = Field("", max_length=500)
    utm: str = Field("", max_length=120)


@router.post("/api/visit", status_code=204, include_in_schema=False)
async def record_page_visit(payload: PageVisit, request: Request):
    """A page reporting that a person opened it (static/visit.js); feeds the "likely people" counts."""
    try:
        if RECORDER.record_person(request, payload.path, payload.referrer, payload.utm) and RECORDER.flush_due():
            asyncio.get_running_loop().create_task(asyncio.to_thread(RECORDER.flush))
    except Exception:
        pass  # Analytics must never fail a page.
    return Response(status_code=204)


@router.post("/api/funnel", status_code=204, include_in_schema=False)
async def record_funnel_event(payload: FunnelEvent, request: Request):
    """Browser-side sign-up moments (whitelisted names only; nothing about the visitor is stored)."""
    if payload.event in funnel.CLIENT_EVENTS:
        funnel.record(payload.event, request)
    return Response(status_code=204)


# ---------------------------------------------------------------- "What's new" email

class AnnouncementAction(BaseModel):
    action: str = Field(..., pattern="^(start|pause|test)$")


@router.get("/site-stats/announcement-preview", include_in_schema=False)
def announcement_preview(request: Request, current_user: models.User = Depends(get_current_user),
                               db: Session = Depends(get_db)):
    """The update email exactly as the owner would receive it (nothing is sent)."""
    from fastapi.responses import HTMLResponse
    from .. import announcements
    from ..for_you import radar_pool
    _require_admin(current_user)
    try:
        pool = radar_pool(None, getattr(request.app.state, "external_api_client", None))
    except Exception:
        pool = None
    subject, html, _text, _url = announcements.email_for(db, current_user, pool)
    banner = (f'<div style="font:14px Arial,sans-serif;background:#fef3c7;color:#78350f;padding:10px 16px">'
              f'Preview only. Subject: <strong>{subject.replace("<", "&lt;")}</strong></div>')
    response = HTMLResponse(html.replace(
        '<div style="max-width:560px', banner + '<div style="max-width:560px', 1))
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'"
    _no_store(response)
    return response


@router.post("/api/site-stats/announcement")
async def announcement_action(payload: AnnouncementAction, request: Request, response: Response,
                              current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .. import announcements
    _require_admin(current_user)
    _no_store(response)
    if payload.action == "test":
        if not announcements.mail_configured():
            raise HTTPException(status_code=409, detail="Email isn't configured on this server.")
        try:
            await announcements.send_test(db, current_user, getattr(request.app.state, "external_api_client", None))
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"The test email couldn't be sent: {error}")
        return {**announcements.status(db), "message": f"Test sent to {current_user.email}."}
    announcements.set_status(db, "sending" if payload.action == "start" else "paused")
    return announcements.status(db)


# ---------------------------------------------------------------- come-back email

class ComebackAction(BaseModel):
    action: str = Field(..., pattern="^(start|pause|test)$")


@router.get("/site-stats/comeback-preview", include_in_schema=False)
def comeback_preview(request: Request, current_user: models.User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    """The come-back email as the owner would receive it (nothing is sent)."""
    from fastapi.responses import HTMLResponse
    from .. import comeback
    from ..for_you import radar_pool
    _require_admin(current_user)
    try:
        pool = radar_pool(None, getattr(request.app.state, "external_api_client", None))
    except Exception:
        pool = None
    subject, html, _text, _url = comeback.email_for(db, current_user, pool)
    banner = (f'<div style="font:14px Arial,sans-serif;background:#fef3c7;color:#78350f;padding:10px 16px">'
              f'Preview only, filled in from your own library. Subject: <strong>{subject.replace("&", "&amp;").replace("<", "&lt;")}</strong></div>')
    response = HTMLResponse(html.replace(
        '<div style="max-width:560px', banner + '<div style="max-width:560px', 1))
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'"
    _no_store(response)
    return response


@router.post("/api/site-stats/comeback")
async def comeback_action(payload: ComebackAction, request: Request, response: Response,
                          current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .. import comeback
    _require_admin(current_user)
    _no_store(response)
    if payload.action == "test":
        if not comeback.mail_configured():
            raise HTTPException(status_code=409, detail="Email isn't configured on this server.")
        try:
            await comeback.send_test(db, current_user, getattr(request.app.state, "external_api_client", None))
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"The test email couldn't be sent: {error}")
        return {**comeback.status(db), "message": f"Test sent to {current_user.email}."}
    comeback.set_status(db, "sending" if payload.action == "start" else "paused")
    return comeback.status(db)


# ---------------------------------------------------------------- welcome emails

class WelcomeAction(BaseModel):
    action: str = Field(..., pattern="^(start|pause|test)$")


@router.get("/site-stats/welcome-preview", include_in_schema=False)
def welcome_preview(step: int = Query(1, ge=1, le=3), current_user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """One welcome email as the owner would receive it (nothing is sent)."""
    from fastapi.responses import HTMLResponse
    from .. import welcome_emails
    _require_admin(current_user)
    chosen = welcome_emails.step_for(step)
    subject, html, _text, _url = welcome_emails.email_for(db, current_user, chosen)
    others = " · ".join(
        f'<a href="/site-stats/welcome-preview?step={other.number}" style="color:#78350f">{other.label}</a>'
        if other.number != step else f"<strong>{other.label}</strong>" for other in welcome_emails.STEPS)
    banner = (f'<div style="font:14px Arial,sans-serif;background:#fef3c7;color:#78350f;padding:10px 16px">'
              f'Preview only, filled in from your own library. Subject: <strong>{subject.replace("&", "&amp;").replace("<", "&lt;")}</strong>'
              f'<div style="margin-top:6px">{others}</div></div>')
    response = HTMLResponse(html.replace(
        '<div style="max-width:560px', banner + '<div style="max-width:560px', 1))
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'"
    _no_store(response)
    return response


@router.post("/api/site-stats/welcome")
async def welcome_action(payload: WelcomeAction, response: Response,
                         current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .. import welcome_emails
    _require_admin(current_user)
    _no_store(response)
    if payload.action == "test":
        if not welcome_emails.mail_configured():
            raise HTTPException(status_code=409, detail="Email isn't configured on this server.")
        try:
            await welcome_emails.send_test(db, current_user)
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"The test emails couldn't be sent: {error}")
        return {**welcome_emails.status(db), "message": f"All three sent to {current_user.email}."}
    welcome_emails.set_status(db, "sending" if payload.action == "start" else "paused")
    return welcome_emails.status(db)


# ---------------------------------------------------------------- check-in email

class CheckInAction(BaseModel):
    action: str = Field(..., pattern="^(start|pause|test)$")


@router.get("/site-stats/check-in-preview", include_in_schema=False)
def check_in_preview(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The check-in email as the owner would receive it, buttons and all (nothing is sent)."""
    from fastapi.responses import HTMLResponse
    from .. import check_in
    _require_admin(current_user)
    built = check_in.email_for(db, current_user)
    if built is None:
        response = HTMLResponse('<p style="font:15px Arial,sans-serif;padding:24px">Your library has nothing to check in on: '
                                'every title is finished and has a score. Save a title without ticking it off to see a preview.</p>')
    else:
        subject, html, _text, _url = built
        banner = (f'<div style="font:14px Arial,sans-serif;background:#fef3c7;color:#78350f;padding:10px 16px">'
                  f'Preview only, filled in from your own library. The buttons work and change your own titles. '
                  f'Subject: <strong>{subject.replace("&", "&amp;").replace("<", "&lt;")}</strong></div>')
        response = HTMLResponse(html.replace('<div style="max-width:560px', banner + '<div style="max-width:560px', 1))
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'"
    _no_store(response)
    return response


@router.post("/api/site-stats/check-in")
async def check_in_action(payload: CheckInAction, response: Response,
                          current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .. import check_in
    _require_admin(current_user)
    _no_store(response)
    if payload.action == "test":
        if not check_in.mail_configured():
            raise HTTPException(status_code=409, detail="Email isn't configured on this server.")
        try:
            sent = await check_in.send_test(db, current_user)
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"The test email couldn't be sent: {error}")
        if not sent:
            raise HTTPException(status_code=409, detail="Your library has nothing to check in on, so there's no email to send.")
        return {**check_in.status(db), "message": f"Test sent to {current_user.email}."}
    check_in.set_status(db, "sending" if payload.action == "start" else "paused")
    return check_in.status(db)


# ---------------------------------------------------------------- Year in Review fill-in email

class YearFillAction(BaseModel):
    action: str = Field(..., pattern="^(start|pause|test|test_big)$")


@router.get("/site-stats/year-fill-preview", include_in_schema=False)
def year_fill_preview(variant: str = Query("", max_length=10), current_user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """The December Year in Review email as the owner would receive it (nothing is sent). ``variant=big`` shows the
    "big ones" email that members with an empty or thin recap get, built from the owner's own library."""
    from fastapi.responses import HTMLResponse
    from .. import year_fill
    _require_admin(current_user)
    now = datetime.utcnow()
    big = variant == "big"
    built = year_fill.email_for(db, current_user, now, force_big=big)
    if built is None:
        response = HTMLResponse('<p style="font:15px Arial,sans-serif;padding:24px">Your library has nothing to fill in '
                                'and nothing finished this year, so you would get no email. Tick a title off in the '
                                'library to see a preview.</p>')
    else:
        subject, html, _text, _url = built
        note = ("Preview only. Members with an empty or thin recap get this one; the posters skip anything already in "
                "your library, and the buttons save to your own library." if big else
                "Preview only, filled in from your own library. The month buttons work and date your own titles.")
        banner = (f'<div style="font:14px Arial,sans-serif;background:#fef3c7;color:#78350f;padding:10px 16px">'
                  f'{note} '
                  f'Subject: <strong>{subject.replace("&", "&amp;").replace("<", "&lt;")}</strong></div>')
        response = HTMLResponse(html.replace('<div style="max-width:560px', banner + '<div style="max-width:560px', 1))
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'"
    _no_store(response)
    return response


@router.get("/api/site-stats/year-fill")
def year_fill_card(response: Response, days: int = Query(30, ge=1, le=366),
                   current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The card's own read, so its script (site-stats-year-fill.js) doesn't wait on the whole overview."""
    from .. import year_fill
    _require_admin(current_user)
    _no_store(response)
    return year_fill.status(db, datetime.utcnow(), days)


@router.post("/api/site-stats/year-fill")
async def year_fill_action(payload: YearFillAction, response: Response,
                           current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .. import year_fill
    _require_admin(current_user)
    _no_store(response)
    if payload.action in ("test", "test_big"):
        if not year_fill.mail_configured():
            raise HTTPException(status_code=409, detail="Email isn't configured on this server.")
        try:
            sent = await year_fill.send_test(db, current_user, force_big=payload.action == "test_big")
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"The test email couldn't be sent: {error}")
        if not sent:
            raise HTTPException(status_code=409, detail="Your library has nothing to fill in and nothing finished this year, "
                                                        "so there's no email to send.")
        return {**year_fill.status(db), "message": f"Test sent to {current_user.email}."}
    year_fill.set_status(db, "sending" if payload.action == "start" else "paused")
    return year_fill.status(db)


# ---------------------------------------------------------------- remove an account

class AccountRemoval(BaseModel):
    user_id: int = Field(..., ge=1)
    username: str = Field(..., min_length=1, max_length=100)
    confirm: str = Field(..., max_length=100)


def _account_for(db: Session, username: str) -> models.User:
    member = db.query(models.User).filter(models.User.username == username.strip().lstrip("@")).first()
    if member is None:
        raise HTTPException(status_code=404, detail="No member has that username (capitals count).")
    return member


def _account_card(member: models.User, plan: dict) -> dict:
    library = {"movies", "tv_shows", "anime", "video_games", "music", "books", "manga", "podcasts", "audiobooks"}
    domain = (member.email or "").rpartition("@")[2]
    return {
        **plan,
        "joined_at": member.created_at.isoformat() if member.created_at else None,
        "verified": bool(member.is_verified),
        "active": bool(member.is_active),
        "deactivated_at": member.deactivated_at.isoformat() if member.deactivated_at else None,
        "last_seen_on": member.last_seen_on.isoformat() if member.last_seen_on else None,
        "google": bool(member.google_sub),
        "email_domain": domain or None,
        "titles": sum(row["count"] for row in plan["rows"] if row["table"] in library),
    }


@router.get("/api/site-stats/accounts")
def account_removal_preview(response: Response, username: str = Query(..., min_length=1, max_length=100),
                            current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """What removing one account would delete. Nothing changes."""
    _require_admin(current_user)
    _no_store(response)
    member = _account_for(db, username)
    return _account_card(member, account_removal.plan_for(db, member, current_user).summary())


@router.post("/api/site-stats/accounts/remove")
def account_removal_action(payload: AccountRemoval, response: Response,
                           current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Delete one account for good. The owner types the username again to confirm."""
    _require_admin(current_user)
    _no_store(response)
    member = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if member is None or member.username != payload.username:
        raise HTTPException(status_code=404, detail="That account changed or is already gone. Look it up again.")
    if payload.confirm != member.username:
        raise HTTPException(status_code=422, detail="Type the username exactly as shown to confirm.")
    try:
        summary = account_removal.remove(db, member, current_user)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {"removed": True, **summary}
