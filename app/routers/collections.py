"""Private-by-default cross-media collections and automated public discovery."""
from datetime import datetime, timedelta
import hashlib
import hmac
from html import escape
import json
import os
import re
import secrets
from pathlib import Path
from typing import Annotated, Dict, List, Tuple, Type
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..integer_bounds import PositiveDatabaseId
from ..admin_access import is_moderator, moderator_usernames
from .. import funnel, models, schemas
from ..collection_quality import SEARCH_MIN_WRITTEN_WORDS, evaluate_public_collection
from ..review_quality import is_public_review_safe
from ..site_chrome import apply_site_chrome, editorial_picks, message_page
from ..csp import strict_html_response
from ..progress import lock_progress_owner
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..visitor_identity import (
    VISITOR_COOKIE,  # noqa: F401 (tests read it from here)
    first_report_from_address as _first_report_from_address,
    set_visitor_cookie as _set_visitor_cookie,
    sign_visitor_token as _sign_visitor_token,  # noqa: F401 (tests read it from here)
    visitor_identity as _visitor_identity,
)

router = APIRouter(prefix="/collections", tags=["collections"])

CategoryDetails = Tuple[Type[models.Movie], str]
CATEGORIES: Dict[str, CategoryDetails] = {
    "movies": (models.Movie, "Movie"),
    "tv-shows": (models.TVShow, "TV show"),
    "anime": (models.Anime, "Anime"),
    "video-games": (models.VideoGame, "Game"),
    "music": (models.Music, "Album"),
    "books": (models.Book, "Book"),
    "manga": (models.Manga, "Manga"),
    "podcasts": (models.Podcast, "Podcast"),
    "audiobooks": (models.Audiobook, "Audiobook"),
}
PUBLIC_COLLECTION_MIN_DESCRIPTION_CHARS = 300
PUBLIC_COLLECTION_MIN_ITEMS = 3
PUBLIC_COLLECTION_MAX_ITEMS = 50
PUBLIC_COLLECTION_GALLERY_MIN = 3
# A link-only list needs this many titles and nothing else (no introduction minimum).
# It is never indexed, listed in the gallery, or linked from title pages or profiles.
LINK_MIN_ITEMS = 3
LINK_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,32}")
PUBLIC_COLLECTION_REPORT_THRESHOLD = max(2, int(os.getenv("PUBLIC_COLLECTION_REPORT_THRESHOLD", "3")))
ARTWORK_FIELDS = {
    "movies": "poster_url",
    "tv-shows": "poster_url",
    "anime": "poster_url",
    "video-games": "cover_art_url",
    "music": "cover_art_url",
    "books": "cover_art_url",
    "manga": "cover_art_url",
    "podcasts": "cover_art_url",
    "audiobooks": "cover_art_url",
}

COPY_FIELDS = {
    "movies": ("title", "director", "year", "poster_url"),
    "tv-shows": ("title", "year", "seasons", "episodes", "poster_url"),
    "anime": ("title", "year", "seasons", "episodes", "poster_url"),
    "video-games": ("title", "release_date", "genres", "cover_art_url", "rawg_link"),
    "music": ("title", "artist", "year", "genre", "cover_art_url"),
    "books": ("title", "author", "year", "genre", "cover_art_url"),
    "manga": ("title", "author", "year", "genre", "volumes", "chapters", "cover_art_url"),
    "podcasts": ("title", "host", "year", "genre", "episodes", "cover_art_url"),
    "audiobooks": ("title", "author", "narrator", "year", "genre", "length_hours", "cover_art_url"),
}


def _moderator_usernames() -> set[str]:
    # ADMIN_USERNAMES / COLLECTION_MODERATOR_USERNAMES, variable name matched case-insensitively.
    return moderator_usernames()


def _require_moderator(current_user: models.User) -> None:
    if not is_moderator(current_user):
        raise HTTPException(status_code=403, detail="Collection moderator access required")


def _count(db: Session, model, *filters) -> int:
    query = db.query(func.count(model.id))
    if filters:
        query = query.filter(*filters)
    return int(query.scalar() or 0)


def _moderator_site_insights(db: Session) -> dict:
    """Return privacy-conscious operational metrics for trusted moderators."""
    now = datetime.utcnow()
    seven_days_ago = now - timedelta(days=7)
    thirty_days_ago = now - timedelta(days=30)

    total_users = _count(db, models.User)
    users = {
        "total": total_users,
        "active": _count(db, models.User, models.User.is_active == True),
        "verified": _count(db, models.User, models.User.is_verified == True),
        "new_7_days": _count(db, models.User, models.User.created_at >= seven_days_ago),
        "new_30_days": _count(db, models.User, models.User.created_at >= thirty_days_ago),
        "deactivated": _count(db, models.User, models.User.is_active == False),
        "unverified_older_than_7_days": _count(
            db,
            models.User,
            models.User.is_verified == False,
            models.User.created_at < seven_days_ago,
        ),
    }

    category_definitions = [
        ("movies", "Movies", models.Movie, models.Movie.watched),
        ("tv_shows", "TV shows", models.TVShow, models.TVShow.watched),
        ("anime", "Anime", models.Anime, models.Anime.watched),
        ("video_games", "Video games", models.VideoGame, models.VideoGame.played),
        ("music", "Music", models.Music, models.Music.listened),
        ("books", "Books", models.Book, models.Book.read),
        ("manga", "Manga", models.Manga, models.Manga.read),
        ("podcasts", "Podcasts", models.Podcast, models.Podcast.listened),
        ("audiobooks", "Audiobooks", models.Audiobook, models.Audiobook.listened),
    ]
    categories = []
    total_items = completed_items = rated_items = reviewed_items = public_reviews = 0
    library_counts_by_user: dict[int, int] = {}
    for key, label, model, completed_field in category_definitions:
        has_review = (model.review.isnot(None)) & (func.length(func.trim(model.review)) > 0)
        total, completed, rated, reviewed, public = db.query(
            func.count(model.id),
            func.sum(case((completed_field == True, 1), else_=0)),
            func.sum(case((model.rating.isnot(None), 1), else_=0)),
            func.sum(case((has_review, 1), else_=0)),
            func.sum(case((has_review & (model.review_public == True), 1), else_=0)),
        ).one()
        total = int(total or 0)
        completed = int(completed or 0)
        rated = int(rated or 0)
        reviewed = int(reviewed or 0)
        public = int(public or 0)
        total_items += total
        completed_items += completed
        rated_items += rated
        reviewed_items += reviewed
        public_reviews += public
        categories.append({
            "key": key,
            "label": label,
            "total": total,
            "completed": completed,
            "rated": rated,
            "reviewed": reviewed,
        })
        for user_id, item_count in db.query(
            model.user_id, func.count(model.id)
        ).group_by(model.user_id).all():
            library_counts_by_user[user_id] = library_counts_by_user.get(user_id, 0) + int(item_count)

    users_with_library = set(library_counts_by_user)
    users["with_library_items"] = len(users_with_library)
    users["without_library_items"] = max(total_users - len(users_with_library), 0)

    verified_user_ids = {
        user_id for user_id, in db.query(models.User.id).filter(models.User.is_verified == True).all()
    }
    started_user_ids = users_with_library & verified_user_ids
    activated_user_ids = {
        user_id for user_id, item_count in library_counts_by_user.items()
        if item_count >= 5 and user_id in verified_user_ids
    }
    returned_user_ids = {
        # Sessions last 30 days, so a second visit day counts as a return as well as a second log-in.
        user_id for user_id, in db.query(models.User.id).filter(
            (models.User.login_count >= 2) | (models.User.visit_days >= 2)).all()
    }
    activation_counts = [
        ("registered", "Accounts created", total_users),
        ("verified", "Email verified", len(verified_user_ids)),
        ("started", "Library started", len(started_user_ids)),
        ("activated", "Five titles saved", len(activated_user_ids)),
        ("returned", "Returned after activation", len(activated_user_ids & returned_user_ids)),
    ]
    activation = []
    for index, (key, label, count) in enumerate(activation_counts):
        previous = activation_counts[index - 1][2] if index else total_users
        activation.append({
            "key": key,
            "label": label,
            "count": count,
            "account_rate": round((count / total_users * 100) if total_users else 0, 1),
            "step_rate": round((count / previous * 100) if previous else 0, 1),
        })
    content = {
        "total_items": total_items,
        "completed_items": completed_items,
        "rated_items": rated_items,
        "reviewed_items": reviewed_items,
        "public_reviews": public_reviews,
        "completion_percentage": round((completed_items / total_items * 100) if total_items else 0, 1),
        "categories": categories,
        "custom_tabs": _count(db, models.CustomTab),
        "custom_items": _count(db, models.CustomTabItem),
    }

    public_collections = db.query(models.Collection).options(
        selectinload(models.Collection.items)
    ).filter(models.Collection.is_public == True).all()
    public_media = _media_lookup_for_collections(db, public_collections)
    rejected_collections = [
        collection for collection in public_collections if collection.moderation_status == "rejected"
    ]
    suspended_collections = [
        collection for collection in public_collections
        if collection.moderation_status != "rejected"
        and _current_report_state_hides_collection(collection, db, public_media)
    ]
    discoverable_collections = [
        collection for collection in public_collections
        if _collection_is_discoverable(collection, db, public_media)
    ]
    collection_totals = db.query(
        func.coalesce(func.sum(models.Collection.view_count), 0),
        func.coalesce(func.sum(models.Collection.helpful_count), 0),
        func.coalesce(func.sum(models.Collection.report_count), 0),
    ).one()
    reports_by_reason = [
        {"reason": reason, "count": int(count)}
        for reason, count in db.query(
            models.CollectionReport.reason,
            func.count(models.CollectionReport.id),
        ).group_by(models.CollectionReport.reason).order_by(func.count(models.CollectionReport.id).desc()).all()
    ]
    moderation = {
        "collections_total": _count(db, models.Collection),
        "public": len(public_collections),
        "pending": max(
            len(public_collections)
            - len(discoverable_collections)
            - len(suspended_collections)
            - len(rejected_collections),
            0,
        ),
        "approved": len(discoverable_collections),
        "stale_approvals": 0,
        "rejected": len(rejected_collections),
        "collection_unlistings": len(suspended_collections),
        "views": int(collection_totals[0] or 0),
        "helpful": int(collection_totals[1] or 0),
        "reports": int(collection_totals[2] or 0),
        "reports_by_reason": reports_by_reason,
        "review_reports": _count(db, models.PublicReviewReport),
        "review_unlistings": _count(
            db, models.PublicReviewState, models.PublicReviewState.suspended_at.isnot(None)
        ),
    }

    return_deck_totals = db.query(
        func.coalesce(func.sum(models.ReturnPromptDailyMetric.shown_count), 0),
        func.coalesce(func.sum(models.ReturnPromptDailyMetric.opened_count), 0),
        func.coalesce(func.sum(models.ReturnPromptDailyMetric.dismissed_count), 0),
    ).one()
    engagement = {
        "activity_entries_7_days": _count(
            db, models.ActivityEntry, models.ActivityEntry.occurred_at >= seven_days_ago
        ),
        "activity_entries_30_days": _count(
            db, models.ActivityEntry, models.ActivityEntry.occurred_at >= thirty_days_ago
        ),
        "active_journal_users_30_days": int(db.query(
            func.count(func.distinct(models.ActivityEntry.user_id))
        ).filter(models.ActivityEntry.occurred_at >= thirty_days_ago).scalar() or 0),
        "completion_moments": _count(db, models.CompletionMoment),
        "next_up_items": _count(db, models.NextUpItem),
        "friendships": _count(db, models.Friendship),
        "recommendation_requests": _count(db, models.RecommendationRequest),
        "recommendation_submissions": _count(db, models.RecommendationSubmission),
        "return_deck_shown": int(return_deck_totals[0] or 0),
        "return_deck_opened": int(return_deck_totals[1] or 0),
        "return_deck_dismissed": int(return_deck_totals[2] or 0),
    }

    signup_dates = [
        created_at for created_at, in db.query(models.User.created_at).filter(
            models.User.created_at >= thirty_days_ago
        ).all() if created_at
    ]
    signup_counts = {}
    for created_at in signup_dates:
        key = created_at.date().isoformat()
        signup_counts[key] = signup_counts.get(key, 0) + 1
    growth = []
    for days_ago in range(29, -1, -1):
        day = (now - timedelta(days=days_ago)).date().isoformat()
        growth.append({"date": day, "signups": signup_counts.get(day, 0)})

    recent_users = db.query(models.User).order_by(
        models.User.created_at.desc(), models.User.id.desc()
    ).limit(50).all()
    recent_ids = [user.id for user in recent_users]
    library_counts = {user_id: 0 for user_id in recent_ids}
    for _, _, model, _ in category_definitions:
        for user_id, count in db.query(model.user_id, func.count(model.id)).filter(
            model.user_id.in_(recent_ids)
        ).group_by(model.user_id).all():
            library_counts[user_id] += int(count)
    activity_by_user = {
        user_id: {"count": int(count), "last": last_activity}
        for user_id, count, last_activity in db.query(
            models.ActivityEntry.user_id,
            func.count(models.ActivityEntry.id),
            func.max(models.ActivityEntry.occurred_at),
        ).filter(models.ActivityEntry.user_id.in_(recent_ids)).group_by(models.ActivityEntry.user_id).all()
    }
    public_by_user = {
        user_id: int(count)
        for user_id, count in db.query(
            models.Collection.user_id, func.count(models.Collection.id)
        ).filter(
            models.Collection.user_id.in_(recent_ids),
            models.Collection.is_public == True,
        ).group_by(models.Collection.user_id).all()
    }
    user_rows = [{
        "username": user.username,
        "joined_at": user.created_at.isoformat() if user.created_at else None,
        "is_active": bool(user.is_active),
        "is_verified": bool(user.is_verified),
        "library_items": library_counts.get(user.id, 0),
        "activity_entries": activity_by_user.get(user.id, {}).get("count", 0),
        "last_activity_at": (
            activity_by_user[user.id]["last"].isoformat()
            if user.id in activity_by_user and activity_by_user[user.id]["last"] else None
        ),
        "public_collections": public_by_user.get(user.id, 0),
    } for user in recent_users]

    return {
        "generated_at": now.isoformat(),
        "users": users,
        "content": content,
        "engagement": engagement,
        "moderation": moderation,
        "growth": growth,
        "activation": activation,
        "recent_users": user_rows,
        "privacy_note": "Operational account and aggregate metrics only. Emails, private notes, reviews, library titles, searches, and page histories are excluded.",
    }


def _return_to_review(collection: models.Collection) -> None:
    if collection.moderation_status in {"approved", "rejected"}:
        collection.moderation_status = "pending"
        collection.approved_at = None
        collection.approved_content_hash = None
    collection.report_count = 0
    collection.report_content_hash = None
    collection.suspended_at = None


def _get_collection(db: Session, user_id: int, collection_id: int) -> models.Collection:
    collection = db.query(models.Collection).filter(
        models.Collection.id == collection_id,
        models.Collection.user_id == user_id,
    ).first()
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    return collection


def _get_media_item(db: Session, user_id: int, category: str, item_id: int):
    model, _ = CATEGORIES[category]
    return db.query(model).filter(model.id == item_id, model.user_id == user_id).first()


def _media_lookup_for_collections(db: Session, collections: list[models.Collection]) -> dict:
    """Resolve polymorphic collection items in at most six media queries."""
    references: dict[str, set[tuple[int, int]]] = {category: set() for category in CATEGORIES}
    for collection in collections:
        for item in collection.items:
            if item.category in references:
                references[item.category].add((collection.user_id, item.item_id))
    lookup = {}
    for category, pairs in references.items():
        if not pairs:
            continue
        model, _ = CATEGORIES[category]
        owner_ids = {owner_id for owner_id, _ in pairs}
        item_ids = {item_id for _, item_id in pairs}
        for media in db.query(model).filter(model.user_id.in_(owner_ids), model.id.in_(item_ids)).all():
            lookup[(media.user_id, category, media.id)] = media
    return lookup


def _serialize_item(
    item: models.CollectionItem,
    db: Session,
    user_id: int,
    media_lookup: dict | None = None,
) -> dict:
    media = (
        media_lookup.get((user_id, item.category, item.item_id))
        if media_lookup is not None
        else _get_media_item(db, user_id, item.category, item.item_id)
    )
    artwork_field = ARTWORK_FIELDS[item.category]
    return {
        "id": item.id,
        "category": item.category,
        "category_label": CATEGORIES[item.category][1],
        "item_id": item.item_id,
        "title": media.title if media else "Deleted library item",
        "position": item.position,
        "available": media is not None,
        "curator_note": item.curator_note,
        "artwork_url": getattr(media, artwork_field, None) if media else None,
        "title_path": _title_path(item.category, media),
    }


def _title_path(category: str, media) -> str | None:
    if media is None or not (media.title or "").strip():
        return None
    from ..title_pages import LIBRARY_TO_KIND, path_for_item
    kind = LIBRARY_TO_KIND.get(category)
    return path_for_item(kind, media) if kind else None


def _serialize_collection(
    collection: models.Collection,
    db: Session,
    user_id: int,
    media_lookup: dict | None = None,
) -> dict:
    if media_lookup is None and user_id == collection.user_id:
        # One query per format instead of one per title for every check below (a 50-title
        # list ran about 100 extra queries on each edit once share links were added).
        media_lookup = _media_lookup_for_collections(db, [collection])
    items = sorted(collection.items, key=lambda item: (item.position, item.id))
    quality = _collection_quality(collection, db, media_lookup)
    suspended = _current_report_state_hides_collection(collection, db, media_lookup)
    if collection.moderation_status == "rejected":
        moderation_status = "rejected"
    elif suspended:
        moderation_status = "suspended"
    elif collection.is_public and quality.discover_ready:
        moderation_status = "approved"
    else:
        moderation_status = "pending"
    current_report_count = 0
    if collection.report_content_hash:
        current_hash = _approval_content_hash(collection, db, media_lookup)
        if hmac.compare_digest(collection.report_content_hash, current_hash):
            current_report_count = collection.report_count or 0
    return {
        "id": collection.id,
        "name": collection.name,
        "description": collection.description,
        "cover_url": collection.cover_url,
        "is_public": collection.is_public,
        "moderation_status": moderation_status,
        "public_url": f"/collections/public/{collection.id}" if collection.is_public else None,
        "ranked": bool(collection.ranked),
        "link_url": f"/collections/link/{collection.link_token}" if collection.link_token else None,
        "view_count": collection.view_count or 0,
        "helpful_count": collection.helpful_count or 0,
        "report_count": current_report_count,
        "readiness": {
            "share_ready": quality.share_ready,
            "link_ready": _link_ready(collection, db, media_lookup),
            "discover_ready": quality.discover_ready and not suspended and collection.moderation_status != "rejected",
            "search_ready": quality.search_ready and not suspended and collection.moderation_status != "rejected",
            "written_words": quality.written_words,
            "search_min_words": SEARCH_MIN_WRITTEN_WORDS,
            "character_count": quality.character_count,
            "word_count": quality.word_count,
            "item_count": quality.item_count,
            "checks": quality.checks,
        },
        "created_at": collection.created_at,
        "items": [_serialize_item(item, db, user_id, media_lookup) for item in items],
    }


def _available_items(
    collection: models.Collection,
    db: Session,
    user_id: int,
    media_lookup: dict | None = None,
) -> list[dict]:
    return [
        serialized for item in sorted(collection.items, key=lambda entry: (entry.position, entry.id))
        if (serialized := _serialize_item(item, db, user_id, media_lookup))["available"]
    ]


def _collection_quality(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
    description: str | None = None,
):
    items = _available_items(collection, db, collection.user_id, media_lookup)
    return evaluate_public_collection(
        collection.name,
        collection.description if description is None else description,
        len(items),
        (item["curator_note"] for item in items),
        PUBLIC_COLLECTION_MIN_DESCRIPTION_CHARS,
        PUBLIC_COLLECTION_MIN_ITEMS,
        PUBLIC_COLLECTION_MAX_ITEMS,
    )


def _current_report_state_hides_collection(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> bool:
    if not collection.suspended_at or not collection.report_content_hash:
        return False
    current_hash = _approval_content_hash(collection, db, media_lookup)
    return hmac.compare_digest(collection.report_content_hash, current_hash)


def _collection_is_discoverable(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> bool:
    return bool(
        collection.is_public
        and collection.moderation_status != "rejected"
        and _collection_quality(collection, db, media_lookup).discover_ready
        and not _current_report_state_hides_collection(collection, db, media_lookup)
    )


def _collection_is_searchable(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> bool:
    """Discoverable, and the owner wrote enough for search engines to get the page (see collection_quality)."""
    return _collection_is_discoverable(collection, db, media_lookup) and _collection_quality(
        collection, db, media_lookup).search_ready


def _link_ready(collection: models.Collection, db: Session, media_lookup: dict | None = None) -> bool:
    """Whether a share link may show this list: three titles and wording that passes the safety check."""
    items = _available_items(collection, db, collection.user_id, media_lookup)
    if len(items) < LINK_MIN_ITEMS:
        return False
    text_to_check = " ".join(
        part for part in (collection.name, collection.description, *(item["curator_note"] for item in items)) if part
    )
    return is_public_review_safe(text_to_check)


def _apply_automated_readiness(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> None:
    """Persist the automatic discovery status after an owner-authored change."""
    if not collection.is_public:
        if collection.moderation_status != "rejected":
            collection.moderation_status = "pending"
        collection.approved_at = None
        collection.approved_content_hash = None
        return
    if collection.moderation_status == "rejected":
        return
    quality = _collection_quality(collection, db, media_lookup)
    if quality.discover_ready:
        content_hash = _approval_content_hash(collection, db, media_lookup)
        if collection.moderation_status != "approved" or collection.approved_content_hash != content_hash:
            collection.approved_at = datetime.utcnow()
        collection.moderation_status = "approved"
        collection.approved_content_hash = content_hash
    else:
        collection.moderation_status = "pending"
        collection.approved_at = None
        collection.approved_content_hash = None


def _media_identity_key(media, category: str) -> tuple:
    """Return the fields that distinguish same-titled editions for reuse/copy."""
    identity_fields = {
        "movies": ("year", "director"),
        "tv-shows": ("year",),
        "anime": ("year",),
        "video-games": ("release_date",),
        "music": ("year", "artist"),
        "books": ("year", "author"),
        "manga": ("year", "author"),
        "podcasts": ("year", "host"),
        "audiobooks": ("year", "author"),
    }[category]
    values = [media.title.strip().casefold()]
    for field in identity_fields:
        value = getattr(media, field, None)
        values.append(value.strip().casefold() if isinstance(value, str) else value)
    return tuple(values)


def _approval_content_hash(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> str:
    items = _available_items(collection, db, collection.user_id, media_lookup)
    payload = {
        "name": collection.name,
        "description": collection.description,
        "cover_url": collection.cover_url,
        "items": [
            {
                "category": item["category"],
                "title": item["title"],
                "position": item["position"],
                "curator_note": item["curator_note"],
                "artwork_url": item["artwork_url"],
            }
            for item in items
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _approval_is_current(
    collection: models.Collection,
    db: Session,
    media_lookup: dict | None = None,
) -> bool:
    """Backward-compatible name for the automatic discovery decision."""
    return _collection_is_discoverable(collection, db, media_lookup)


def _require_public_ready(collection: models.Collection, description: str | None, db: Session) -> None:
    quality = _collection_quality(collection, db, description=description)
    if not quality.checks["description_length"]:
        raise HTTPException(
            status_code=422,
            detail=f"Add at least {PUBLIC_COLLECTION_MIN_DESCRIPTION_CHARS} characters of original context before publishing.",
        )
    if not quality.checks["minimum_items"]:
        raise HTTPException(
            status_code=422,
            detail=f"Add at least {PUBLIC_COLLECTION_MIN_ITEMS} available titles before publishing.",
        )


def _copy_media_for_user(
    db: Session,
    source,
    category: str,
    user_id: int,
    existing_lookup: dict | None = None,
):
    """Reuse a matching title or create a clean, private library record."""
    model, _ = CATEGORIES[category]
    key = (category, _media_identity_key(source, category))
    existing = existing_lookup.get(key) if existing_lookup is not None else None
    if existing_lookup is None:
        # Keep the SQL comparison aligned with the database's LOWER() behavior;
        # the stricter in-memory identity comparison below still uses casefold().
        title = source.title.strip()
        candidates = db.query(model).filter(
            model.user_id == user_id,
            func.lower(func.trim(model.title)) == func.lower(title),
        ).all()
        existing = next(
            (candidate for candidate in candidates if _media_identity_key(candidate, category) == key[1]),
            None,
        )
    if existing:
        return existing
    values = {field: getattr(source, field, None) for field in COPY_FIELDS[category]}
    values.update({"user_id": user_id, "rating": None, "review": None, "review_public": False})
    completion_field = {
        "movies": "watched", "tv-shows": "watched", "anime": "watched",
        "video-games": "played", "music": "listened", "books": "read", "manga": "read", "podcasts": "listened",
        "audiobooks": "listened",
    }[category]
    values[completion_field] = False
    copied = model(**values)
    db.add(copied)
    db.flush()
    if existing_lookup is not None:
        existing_lookup[key] = copied
    return copied


@router.get("/", response_model=List[schemas.Collection])
def list_collections(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collections = db.query(models.Collection).options(selectinload(models.Collection.items)).filter(
        models.Collection.user_id == current_user.id,
    ).order_by(models.Collection.created_at.desc(), models.Collection.id.desc()).all()
    media_lookup = _media_lookup_for_collections(db, collections)
    return [_serialize_collection(collection, db, current_user.id, media_lookup) for collection in collections]


@router.post("/", response_model=schemas.Collection, status_code=status.HTTP_201_CREATED)
def create_collection(
    payload: schemas.CollectionCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = models.Collection(
        user_id=current_user.id,
        name=payload.name,
        description=payload.description,
        cover_url=payload.cover_url,
        ranked=payload.ranked,
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return _serialize_collection(collection, db, current_user.id)


@router.patch("/{collection_id}", response_model=schemas.Collection)
def update_collection(
    collection_id: PositiveDatabaseId,
    payload: schemas.CollectionUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = _get_collection(db, current_user.id, collection_id)
    updates = payload.model_dump(exclude_unset=True)
    proposed_description = updates.get("description", collection.description)
    proposed_public = updates.get("is_public", collection.is_public)
    if proposed_public:
        _require_public_ready(collection, proposed_description, db)
    content_changed = False
    if "name" in updates and updates["name"] is not None:
        normalized = updates["name"].strip()
        if not normalized:
            raise HTTPException(status_code=422, detail="Collection name cannot be blank")
        content_changed = content_changed or normalized != collection.name
        collection.name = normalized
    if "description" in updates:
        normalized_description = (updates["description"] or "").strip() or None
        content_changed = content_changed or normalized_description != collection.description
        collection.description = normalized_description
    if "cover_url" in updates:
        content_changed = content_changed or updates["cover_url"] != collection.cover_url
        collection.cover_url = updates["cover_url"]
    if "ranked" in updates and updates["ranked"] is not None:
        collection.ranked = bool(updates["ranked"])
    if content_changed:
        _return_to_review(collection)
    if "is_public" in updates:
        was_public = collection.is_public
        collection.is_public = updates["is_public"]
        if collection.is_public and not was_public:
            collection.published_at = datetime.utcnow()
        elif not collection.is_public:
            collection.published_at = None
            if collection.moderation_status != "rejected":
                collection.moderation_status = "pending"
            collection.approved_at = None
            collection.approved_content_hash = None
    db.flush()
    _apply_automated_readiness(collection, db)
    db.commit()
    db.refresh(collection)
    return _serialize_collection(collection, db, current_user.id)


@router.get("/moderation/queue")
def collection_moderation_queue(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_moderator(current_user)
    collections = db.query(models.Collection).options(selectinload(models.Collection.items)).filter(
        models.Collection.is_public == True,
    ).order_by(models.Collection.suspended_at.desc(), models.Collection.report_count.desc()).limit(100).all()
    media_lookup = _media_lookup_for_collections(db, collections)
    return [_serialize_collection(collection, db, collection.user_id, media_lookup) for collection in collections]


@router.get("/moderation/insights")
def collection_moderator_insights(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Give trusted moderators a read-only, privacy-conscious site health view."""
    _require_moderator(current_user)
    return _moderator_site_insights(db)


@router.patch("/{collection_id}/moderation", response_model=schemas.Collection)
def moderate_collection(
    collection_id: PositiveDatabaseId,
    payload: schemas.CollectionModerationUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_moderator(current_user)
    collection = db.query(models.Collection).filter(models.Collection.id == collection_id).first()
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    if payload.status != "rejected":
        if not collection.is_public:
            raise HTTPException(status_code=422, detail="Only a published collection can be approved")
        _require_public_ready(collection, collection.description, db)
        collection.moderation_status = "pending"
        collection.suspended_at = None
        collection.report_count = 0
        collection.report_content_hash = None
        _apply_automated_readiness(collection, db)
    else:
        collection.approved_at = None
        collection.approved_content_hash = None
        collection.moderation_status = "rejected"
    db.commit()
    db.refresh(collection)
    return _serialize_collection(collection, db, collection.user_id)


@router.get("/{collection_id}/moderation/reports")
def collection_moderation_reports(
    collection_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_moderator(current_user)
    if not db.query(models.Collection.id).filter(models.Collection.id == collection_id).first():
        raise HTTPException(status_code=404, detail="Collection not found")
    reports = db.query(models.CollectionReport).filter(
        models.CollectionReport.collection_id == collection_id,
    ).order_by(models.CollectionReport.created_at.desc()).all()
    return [
        {"id": report.id, "reason": report.reason, "details": report.details, "created_at": report.created_at}
        for report in reports
    ]


def _collection_save_snapshot(db, source):
    lookup = _media_lookup_for_collections(db, [source])
    items = [
        (item, lookup[(source.user_id, item.category, item.item_id)])
        for item in sorted(source.items, key=lambda item: (item.position, item.id))[:PUBLIC_COLLECTION_MAX_ITEMS]
        if (source.user_id, item.category, item.item_id) in lookup
    ]
    # Bind confirmation to every field we copy, including edition identity.
    payload = {
        "id": source.id, "name": source.name, "description": source.description,
        "cover_url": source.cover_url,
        "items": [
            {"id": item.id, "category": item.category, "position": item.position,
             "curator_note": item.curator_note,
             "metadata": {field: getattr(media, field, None) for field in COPY_FIELDS[item.category]}}
            for item, media in items
        ],
    }
    version = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str, ensure_ascii=True).encode("utf-8")).hexdigest()
    return items, version


def _collection_save_matches(db, user_id, items):
    titles_by_category: dict[str, set[str]] = {category: set() for category in CATEGORIES}
    for item, media in items:
        titles_by_category[item.category].add(media.title.strip())
    existing_lookup = {}
    for category, titles in titles_by_category.items():
        if not titles:
            continue
        model, _ = CATEGORIES[category]
        for media in db.query(model).filter(
            model.user_id == user_id,
            func.lower(func.trim(model.title)).in_([func.lower(title) for title in titles]),
        ).order_by(model.id).all():
            existing_lookup.setdefault((category, _media_identity_key(media, category)), media)
    return existing_lookup


class CollectionSaveSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    item_ids: list[Annotated[int, Field(strict=True, gt=0, le=2147483647)]] = Field(
        min_length=1, max_length=PUBLIC_COLLECTION_MAX_ITEMS,
    )


def _save_public_selection(db, user, collection_id, selection=None):
    # Serialize saves with media deletion, including SQLite write reservation.
    lock_progress_owner(db, user.id)
    try:
        source = _public_collection_or_404(db, collection_id, lock=True)
        items, version = _collection_save_snapshot(db, source)
        ids = [item.id for item, _ in items] if selection is None else selection.item_ids
        if selection is not None and selection.version != version:
            raise HTTPException(409, "This collection changed. Preview it again before saving.")
        if not ids or len(ids) != len(set(ids)) or not set(ids).issubset({item.id for item, _ in items}):
            raise HTTPException(422, "Choose available titles from this collection.")
        selection_key = hashlib.sha256((version + ":" + ",".join(map(str, sorted(ids)))).encode("ascii")).hexdigest()
        receipt = db.query(models.CollectionSaveReceipt).filter_by(
            user_id=user.id, source_collection_id=collection_id, selection_key=selection_key,
        ).first()
        if receipt:
            saved = db.query(models.Collection).filter_by(id=receipt.collection_id, user_id=user.id).first()
            if saved:
                result = {"collection_id": saved.id, "created": 0, "reused": len(ids), "already_saved": True}
                db.commit()
                return saved, result
            # Recover if an external deletion did not run the ORM/database cascade.
            db.delete(receipt)
            db.flush()
        selected = [(item, media) for item, media in items if item.id in set(ids)]
        existing = _collection_save_matches(db, user.id, selected)
        saved = models.Collection(
            user_id=user.id, name=f"{source.name} — saved"[:80], description=source.description,
            cover_url=source.cover_url, is_public=False, moderation_status="pending",
        )
        db.add(saved)
        db.flush()
        created = reused = 0
        # A source may contain two records for the same edition. Keep one membership.
        memberships = set()
        for item, source_media in selected:
            key = (item.category, _media_identity_key(source_media, item.category))
            if key in existing:
                reused += 1
            else:
                created += 1
            media = _copy_media_for_user(db, source_media, item.category, user.id, existing)
            membership = (item.category, media.id)
            if membership in memberships:
                continue
            db.add(models.CollectionItem(
                collection_id=saved.id, category=item.category, item_id=media.id,
                position=len(memberships), curator_note=item.curator_note,
            ))
            memberships.add(membership)
        db.add(models.CollectionSaveReceipt(
            user_id=user.id, source_collection_id=collection_id, selection_key=selection_key, collection_id=saved.id,
        ))
        result = {"collection_id": saved.id, "created": created, "reused": reused, "already_saved": False}
        db.commit()
        return saved, result
    except Exception:
        db.rollback()
        raise


@router.get("/public/{collection_id}/save")
def collection_save_page(collection_id: PositiveDatabaseId, db: Session = Depends(get_db)):
    try:
        source = _public_collection_or_404(db, collection_id)
    except HTTPException:
        page = message_page(
            "Collection unavailable", "This collection is unavailable",
            "It may have been made private, changed, or removed.",
            eyebrow="Collections", actions=(("Explore public collections", "/collections/explore"), ("Go to the homepage", "/")),
        )
        response = strict_html_response(page, status_code=404)
    else:
        path = f"/collections/public/{collection_id}/save"
        page = apply_site_chrome((Path(__file__).parents[1] / "templates" / "collection_save.html").read_text(encoding="utf-8"))
        values = {
            "TITLE": f"Save {source.name} - OmniTrackr", "COLLECTION_NAME": source.name,
            "COLLECTION_ID": collection_id, "BACK_URL": f"/collections/public/{collection_id}",
            "SIGNIN_URL": "/?next=" + quote(path, safe="") + "#landing-auth",
        }
        page = re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: escape(str(values[match[1]]), quote=True) if match[1] in values else match[0], page)
        response = strict_html_response(page)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


@router.get("/public/{collection_id}/save-preview")
def collection_save_preview(
    collection_id: PositiveDatabaseId, response: Response, current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    source = _public_collection_or_404(db, collection_id)
    items, version = _collection_save_snapshot(db, source)
    existing = _collection_save_matches(db, current_user.id, items)
    return {
        "collection_name": source.name, "version": version,
        "items": [{"id": item.id, "title": media.title, "category": item.category,
                   "category_label": CATEGORIES[item.category][1],
                   "existing": (item.category, _media_identity_key(media, item.category)) in existing}
                  for item, media in items],
    }


@router.post("/public/{collection_id}/save")
def save_public_collection(
    collection_id: PositiveDatabaseId, selection: CollectionSaveSelection, response: Response,
    current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    _, result = _save_public_selection(db, current_user, collection_id, selection)
    return result


@router.post("/public/{collection_id}/copy", response_model=schemas.Collection, status_code=status.HTTP_201_CREATED)
def copy_public_collection(
    collection_id: PositiveDatabaseId, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db),
):
    """Keep older clients working, with the same repeated-save protection."""
    saved, _ = _save_public_selection(db, current_user, collection_id)
    return _serialize_collection(saved, db, current_user.id)


def _public_collection_or_404(db: Session, collection_id: int, *, lock=False) -> models.Collection:
    query = db.query(models.Collection).options(selectinload(models.Collection.items)).join(
        models.User, models.Collection.user_id == models.User.id
    ).filter(
        models.Collection.id == collection_id,
        models.Collection.is_public == True,
        models.Collection.moderation_status != "rejected",
        models.User.is_active == True,
    )
    if lock:
        query = query.with_for_update(of=models.Collection)
    collection = query.populate_existing().first()
    if not collection:
        raise HTTPException(status_code=404, detail="Shared collection not found")
    media_lookup = _media_lookup_for_collections(db, [collection])
    if _current_report_state_hides_collection(collection, db, media_lookup):
        raise HTTPException(status_code=404, detail="Shared collection not found")
    items = _available_items(collection, db, collection.user_id, media_lookup)
    if (
        len((collection.description or "").strip()) < PUBLIC_COLLECTION_MIN_DESCRIPTION_CHARS
        or len(items) < PUBLIC_COLLECTION_MIN_ITEMS
    ):
        raise HTTPException(status_code=404, detail="Shared collection not available")
    return collection


GALLERY_SORTS = ("helpful", "newest", "popular")
GALLERY_BATCH = 100  # Gallery candidates read per query (see explore_collections)
RELATED_COLLECTIONS_LIMIT = 4
RELATED_CANDIDATE_LIMIT = 60


def _gallery_order(sort: str) -> tuple:
    published = func.coalesce(models.Collection.published_at, models.Collection.created_at)
    if sort == "newest":
        return (published.desc(), models.Collection.id.desc())
    if sort == "popular":
        return (models.Collection.view_count.desc(), models.Collection.helpful_count.desc(), models.Collection.id.desc())
    return (models.Collection.helpful_count.desc(), published.desc(), models.Collection.id.desc())


def _curator_credits(db: Session, collections: list[models.Collection]) -> dict[int, tuple[str, str]]:
    """{user_id: (name, link)} for curators who already show their collections on a public profile.

    Anyone else stays an anonymous "OmniTrackr member": a credit never reveals more than
    the member's own profile already does.
    """
    from ..editorial_collections import EDITOR_USERNAME
    from ..public_profiles import profile_path
    owner_ids = {collection.user_id for collection in collections}
    if not owner_ids:
        return {}
    rows = db.query(models.User, models.PublicProfile).outerjoin(
        models.PublicProfile, models.PublicProfile.user_id == models.User.id
    ).filter(models.User.id.in_(owner_ids), models.User.is_active == True).all()
    credits = {}
    for user, profile in rows:
        if user.username == EDITOR_USERNAME:
            credits[user.id] = ("OmniTrackr editors", "/about")
        elif profile is not None and profile.enabled and profile.show_collections:
            credits[user.id] = (user.username, profile_path(user))
    return credits


def _follow_credit_html(db: Session, user_id: int, credit: tuple[str, str] | None) -> str:
    """" · Follow <name>" after a member curator's credit, when their profile takes followers."""
    if not credit or not credit[1].startswith("/u/"):
        return ""
    from ..follows import accepting
    if user_id not in accepting(db, [user_id]):
        return ""
    return (f' · <a class="collection-follow-link" href="{escape(credit[1], quote=True)}#follow">'
            f'Follow {escape(credit[0])}</a>')


def _credit_html(credit: tuple[str, str] | None) -> str:
    if not credit:
        return "an OmniTrackr member"
    name, link = credit
    return f'<a href="{escape(link, quote=True)}">{escape(name)}</a>'


# Library category -> (format key used by the --fmt-* colours, one, many).
FORMAT_WORDS = {
    "movies": ("movie", "film", "films"),
    "tv-shows": ("tv", "show", "shows"),
    "anime": ("anime", "anime", "anime"),
    "video-games": ("game", "game", "games"),
    "music": ("album", "album", "albums"),
    "books": ("book", "book", "books"),
    "manga": ("manga", "manga", "manga"),
    "podcasts": ("podcast", "podcast", "podcasts"),
    "audiobooks": ("audiobook", "audiobook", "audiobooks"),
}
GALLERY_CHIPS = (
    ("", "All"), ("movies", "Movies"), ("tv-shows", "TV"), ("anime", "Anime"), ("video-games", "Games"),
    ("music", "Music"), ("books", "Books"), ("manga", "Manga"), ("podcasts", "Podcasts"), ("audiobooks", "Audiobooks"),
)
SORT_LABELS = {"helpful": "Most helpful", "newest": "Newest", "popular": "Most read"}


SQUARE_ART = {"music", "podcasts", "audiobooks"}


def _artwork(collection: models.Collection, items: list[dict], limit: int) -> list[tuple[str, bool]]:
    """(url, square) for the list's cover, then its titles' posters, without repeats.

    Album, podcast and audiobook covers are square; the rest are posters and book covers.
    """
    found: list[tuple[str, bool]] = []
    seen = set()
    candidates = [(collection.cover_url, False)] + [(item["artwork_url"], item["category"] in SQUARE_ART) for item in items]
    for url, square in candidates:
        if url and url not in seen:
            seen.add(url)
            found.append((url, square))
        if len(found) >= limit:
            break
    return found


def _format_tally(items: list[dict]) -> list[tuple[str, str]]:
    """[(format key, "3 films"), ...] in the order the list first uses each format."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    tally = []
    for category, count in counts.items():
        key, one, many = FORMAT_WORDS.get(category, ("", "title", "titles"))
        tally.append((key, f"{count} {one if count == 1 else many}"))
    return tally


def _format_dots(items: list[dict]) -> str:
    return "".join(
        f'<span class="list-format" data-kind="{key}">{escape(label)}</span>'
        for key, label in _format_tally(items)
    )


def _poster_stack(images: list[tuple[str, bool]], class_name: str, placeholder: str) -> str:
    if not images:
        return f'<span class="{class_name} {class_name}--empty" aria-hidden="true">{escape(placeholder)}</span>'
    square_class = ' class="is-square"'
    posters = "".join(
        f'<img src="{escape(url, quote=True)}"{square_class if square else ""} alt="" '
        'loading="lazy" decoding="async" referrerpolicy="no-referrer">'
        for url, square in images
    )
    # The first poster again, blurred, fills the space behind the fan.
    backdrop = (f'<img class="{class_name}__glow" src="{escape(images[0][0], quote=True)}" alt="" loading="lazy" '
                'decoding="async" referrerpolicy="no-referrer">')
    return f'<span class="{class_name}" data-count="{len(images)}">{backdrop}<span class="{class_name}__fan">{posters}</span></span>'


def _gallery_card(collection: models.Collection, items: list[dict], credit: tuple[str, str] | None) -> str:
    stack = _poster_stack(_artwork(collection, items, 3), "collection-tile__stack", "✦")
    ranked = '<span class="collection-tile__ranked">Ranked</span>' if collection.ranked else ""
    return (
        '<article class="collection-tile">'
        f'<a class="collection-tile__art" href="/collections/public/{collection.id}" tabindex="-1" aria-hidden="true">{stack}{ranked}</a>'
        '<div class="collection-tile__copy">'
        f'<p class="collection-tile__formats">{_format_dots(items)}</p><h2><a href="/collections/public/{collection.id}">{escape(collection.name)}</a></h2>'
        f'<span>{len(items)} picks · {collection.helpful_count or 0} helpful</span>'
        f'<span class="collection-tile__curator">By {_credit_html(credit)}</span>'
        f'<p class="collection-tile__intro">{escape((collection.description or "")[:180])}</p>'
        '</div></article>'
    )


def _excerpt(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def _feature_card(collection: models.Collection, items: list[dict], credit: tuple[str, str] | None, sort: str) -> str:
    """The first list in the gallery, shown large: a fan of posters, the start of the introduction and the top three."""
    label = {"helpful": "Most helpful right now", "newest": "Newest list", "popular": "Most read"}[sort]
    stack = _poster_stack(_artwork(collection, items, 5), "list-feature__stack", "✦")
    peek = "".join(
        f'<li><span>{"#" + str(position) if collection.ranked else str(position).zfill(2)}</span>{escape(item["title"])}</li>'
        for position, item in enumerate(items[:3], 1)
    )
    more = len(items) - 3
    return (
        '<article class="list-feature" aria-labelledby="list-feature-title">'
        f'<a class="list-feature__art" href="/collections/public/{collection.id}" tabindex="-1" aria-hidden="true">{stack}</a>'
        '<div class="list-feature__copy">'
        f'<p class="list-feature__eyebrow">{escape(label)}{" · Ranked" if collection.ranked else ""}</p>'
        f'<h2 id="list-feature-title"><a href="/collections/public/{collection.id}">{escape(collection.name)}</a></h2>'
        f'<p class="list-feature__by">By {_credit_html(credit)} · {len(items)} picks</p>'
        f'<p class="list-feature__formats">{_format_dots(items)}</p>'
        f'<p class="list-feature__intro">{escape(_excerpt(collection.description or "", 320))}</p>'
        f'<ol class="list-feature__peek">{peek}</ol>'
        + (f'<p class="list-feature__more">and {more} more</p>' if more > 0 else "")
        + f'<a class="site-btn site-btn--primary site-btn--md" href="/collections/public/{collection.id}">Read the list</a>'
        '</div></article>'
    )


def _hero_wall(shown: list[tuple]) -> str:
    """Posters from the lists on the page for the hero: one from each list first, then the rest."""
    queues = [[url for url, _ in _artwork(collection, items, 6)] for collection, items in shown[:12]]
    picked: list[str] = []
    depth = 0
    while len(picked) < 12 and any(len(queue) > depth for queue in queues):
        for queue in queues:
            if len(queue) > depth and queue[depth] not in picked:
                picked.append(queue[depth])
                if len(picked) >= 12:
                    break
        depth += 1
    if len(picked) < 6:
        return ""
    lazy = ' loading="lazy"'
    posters = "".join(
        f'<img src="{escape(url, quote=True)}" alt="" decoding="async" referrerpolicy="no-referrer"'
        f'{lazy if index >= 6 else ""}>'
        for index, url in enumerate(picked)
    )
    return f'<div class="lists-hero__wall" aria-hidden="true" data-count="{len(picked)}">{posters}</div>'


def _chips_html(normalized_query: str, category: str, sort: str) -> str:
    links = []
    for value, label in GALLERY_CHIPS:
        params = [(key, val) for key, val in (("q", normalized_query), ("category", value),
                                               ("sort", "" if sort == "helpful" else sort)) if val]
        href = "/collections/explore" + ("?" + "&".join(f"{key}={quote(val, safe='')}" for key, val in params) if params else "")
        current = ' aria-current="page"' if value == category else ""
        kind = FORMAT_WORDS[value][0] if value else ""
        links.append(f'<a class="lists-chip" href="{escape(href, quote=True)}" data-kind="{kind}"{current}>{escape(label)}</a>')
    return f'<nav class="lists-chips" aria-label="Lists by format">{"".join(links)}</nav>'


def _title_identities(items: list[dict]) -> set[tuple[str, str]]:
    return {(item["category"], " ".join(item["title"].casefold().split())) for item in items}


def _related_collections(db: Session, collection: models.Collection, items: list[dict]) -> list[tuple]:
    """Other discoverable collections that share titles or media types with this one."""
    candidates = db.query(models.Collection).options(selectinload(models.Collection.items)).join(
        models.User, models.Collection.user_id == models.User.id
    ).filter(
        models.Collection.id != collection.id,
        models.Collection.is_public == True,
        models.Collection.moderation_status != "rejected",
        models.User.is_active == True,
    ).order_by(*_gallery_order("helpful")).limit(RELATED_CANDIDATE_LIMIT).all()
    if not candidates:
        return []
    media_lookup = _media_lookup_for_collections(db, candidates)
    titles = _title_identities(items)
    categories = {item["category"] for item in items}
    scored = []
    for rank, candidate in enumerate(candidates):
        if not _collection_is_discoverable(candidate, db, media_lookup):
            continue
        candidate_items = _available_items(candidate, db, candidate.user_id, media_lookup)
        if len(candidate_items) < PUBLIC_COLLECTION_MIN_ITEMS:
            continue
        shared_titles = len(titles & _title_identities(candidate_items))
        shared_categories = len(categories & {item["category"] for item in candidate_items})
        same_curator = candidate.user_id == collection.user_id
        # Candidates arrive most-helpful first, so rank breaks ties in that order.
        scored.append(((-shared_titles, -int(same_curator), -shared_categories, rank), candidate, candidate_items))
    scored.sort(key=lambda entry: entry[0])
    return [(candidate, candidate_items) for _, candidate, candidate_items in scored[:RELATED_COLLECTIONS_LIMIT]]


@router.get("/explore")
def explore_collections(
    request: Request,
    q: str = "",
    category: str = "",
    sort: str = "helpful",
    db: Session = Depends(get_db),
):
    """Render the automatically quality-gated public collection directory."""
    query = db.query(models.Collection).options(selectinload(models.Collection.items)).join(
        models.User, models.Collection.user_id == models.User.id
    ).filter(
        models.Collection.is_public == True,
        models.Collection.moderation_status != "rejected",
        models.User.is_active == True,
    )
    normalized_query = q.strip()[:80]
    if normalized_query:
        search = f"%{normalized_query}%"
        query = query.filter(
            (models.Collection.name.ilike(search)) | (models.Collection.description.ilike(search))
        )
    # An unknown format (an old link, a typo) shows every list, as if no chip were picked.
    category = category if category in CATEGORIES else ""
    if category:
        query = query.filter(models.Collection.items.any(models.CollectionItem.category == category))
    sort = sort if sort in GALLERY_SORTS else "helpful"
    ordered = query.order_by(*_gallery_order(sort))
    shown = []
    # The first 500 candidates in batches: the gallery usually fills from the first one,
    # so the rest (and every title in them) are never loaded.
    for start in range(0, 500, GALLERY_BATCH):
        collections = ordered.offset(start).limit(GALLERY_BATCH).all()
        media_lookup = _media_lookup_for_collections(db, collections)
        for collection in collections:
            if not _collection_is_discoverable(collection, db, media_lookup):
                continue
            items = _available_items(collection, db, collection.user_id, media_lookup)
            if len(items) < PUBLIC_COLLECTION_MIN_ITEMS:
                continue
            shown.append((collection, items))
            if len(shown) >= 48:
                break
        if len(shown) >= 48 or len(collections) < GALLERY_BATCH:
            break
    credits = _curator_credits(db, [collection for collection, _ in shown])
    filtered = bool(normalized_query or category)
    # Unfiltered, the first list in the chosen order is shown large above the grid.
    featured = shown[0] if shown and not filtered else None
    grid = shown[1:] if featured else shown
    cards = [_gallery_card(collection, items, credits.get(collection.user_id)) for collection, items in grid]
    template = apply_site_chrome((Path(__file__).parents[1] / "templates" / "collection_gallery.html").read_text(encoding="utf-8"))
    total = len(shown)
    if shown:
        gallery_content = "".join(cards)
    elif filtered or sort != "helpful":
        gallery_content = '<div class="collection-gallery__empty"><h2>No collections found</h2><p>Try a different search or media type.</p></div>'
    else:
        gallery_content = editorial_picks(
            "Cross-media trails from OmniTrackr",
            "Member collections join this gallery once they pass the discovery checks. Until then, these "
            "editorial trails connect films, series, anime, games, albums, and books around one idea.",
        )
    if total:
        noun = "list" if total == 1 else "lists"
        where = f" with {dict(GALLERY_CHIPS)[category].lower()}" if category else ""
        matching = f" matching “{normalized_query}”" if normalized_query else ""
        summary = f"{total} {noun}{where}{matching} · {SORT_LABELS[sort].lower()} first"
    elif filtered:
        summary = "Nothing matches yet"
    else:
        summary = "Editorial picks while the gallery fills"
    wall = _hero_wall(shown) if not filtered else ""
    values = {
        "COLLECTIONS": gallery_content,
        "FEATURE": _feature_card(featured[0], featured[1], credits.get(featured[0].user_id), sort) if featured else "",
        "HERO_WALL": wall,
        "HERO_CLASS": "lists-hero site-hero" + (" lists-hero--wall" if wall else ""),
        "CHIPS": _chips_html(normalized_query, category, sort),
        "QUERY": escape(normalized_query, quote=True),
        "CATEGORY": escape(category, quote=True),
        "COUNT": escape(summary),
        "SORT_HELPFUL": "selected" if sort == "helpful" else "",
        "SORT_NEWEST": "selected" if sort == "newest" else "",
        "SORT_POPULAR": "selected" if sort == "popular" else "",
    }
    # One pass, so a name or description containing "{{KEY}}" is never filled in a second time.
    template = re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: values.get(match.group(1), match.group(0)), template)
    if not category:
        # The hidden category field only keeps a chip's format when the search box is used.
        template = template.replace('<input type="hidden" name="category" value="">', "")
    gallery_is_indexable = not normalized_query and not category and sort == "helpful" and total >= PUBLIC_COLLECTION_GALLERY_MIN
    if not gallery_is_indexable:
        template = template.replace(
            '<meta name="robots" content="index, follow">',
            '<meta name="robots" content="noindex, follow">',
        )
    response = strict_html_response(template)
    response.headers["Cache-Control"] = "public, max-age=120"
    if not gallery_is_indexable:
        response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


def _count_view(db: Session, collection: models.Collection, visitor_hash: str, trusted_visitor: bool) -> None:
    if not trusted_visitor:
        return
    existing_view = db.query(models.CollectionView.id).filter(
        models.CollectionView.collection_id == collection.id,
        models.CollectionView.visitor_hash == visitor_hash,
    ).first()
    if existing_view:
        return
    db.add(models.CollectionView(collection_id=collection.id, visitor_hash=visitor_hash))
    try:
        db.flush()
        db.query(models.Collection).filter(models.Collection.id == collection.id).update(
            {models.Collection.view_count: models.Collection.view_count + 1},
            synchronize_session=False,
        )
        db.commit()
        db.refresh(collection)
    except IntegrityError:
        db.rollback()


def _viewer_library_matches(db: Session, viewer, collection: models.Collection, media_lookup: dict) -> set[int]:
    """Collection entry ids whose title the signed-in viewer already has (same edition check as saving)."""
    if viewer is None or viewer.id == collection.user_id:
        return set()
    pairs = [
        (entry, media_lookup[(collection.user_id, entry.category, entry.item_id)])
        for entry in collection.items
        if (collection.user_id, entry.category, entry.item_id) in media_lookup
    ]
    if not pairs:
        return set()
    existing = _collection_save_matches(db, viewer.id, pairs)
    return {
        entry.id for entry, media in pairs
        if (entry.category, _media_identity_key(media, entry.category)) in existing
    }


def _entry_action_html(item: dict, viewer, owner_id: int, have: set[int], signin_url: str) -> str:
    if viewer is not None and viewer.id == owner_id:
        return ""
    if viewer is not None and item["id"] in have:
        return '<span class="collection-entry__have">✓ In your library</span>'
    if viewer is not None:
        return (f'<button type="button" class="collection-entry__add" data-entry-save="{item["id"]}" '
                f'aria-label="Add {escape(item["title"], quote=True)} to my library">+ Add to my library</button>')
    return (f'<a class="collection-entry__add" rel="nofollow" data-entry-signup href="{escape(signin_url, quote=True)}">'
            '+ Add to my library</a>')


def _render_collection_page(
    collection: models.Collection,
    request: Request,
    db: Session,
    viewer,
    *,
    path: str,
    indexable: bool,
    link_only: bool,
):
    """The shared list page, for both the public address and a share link."""
    template = apply_site_chrome((Path(__file__).parents[1] / "templates" / "public_collection.html").read_text(encoding="utf-8"))
    visitor_hash, visitor_token, trusted_visitor = _visitor_identity(request)
    _count_view(db, collection, visitor_hash, trusted_visitor)
    media_lookup = _media_lookup_for_collections(db, [collection])
    items = _available_items(collection, db, collection.user_id, media_lookup)
    have = _viewer_library_matches(db, viewer, collection, media_lookup)
    signin_url = "/?next=" + quote(path, safe="") + "#landing-auth"
    ranked = bool(collection.ranked)

    def number(position: int) -> str:
        if ranked:
            return f'<span class="collection-entry__number collection-entry__number--rank" aria-label="Number {position}">#{position}</span>'
        return f'<span class="collection-entry__number">{position:02d}</span>'

    item_cards = "".join(
        f'<li class="collection-entry{" collection-entry--top" if ranked and position <= 3 else ""}">'
        + number(position)
        + (f'<img src="{escape(item["artwork_url"], quote=True)}" alt="" loading="lazy" referrerpolicy="no-referrer">' if item["artwork_url"] else '<span class="collection-entry__art-gap" aria-hidden="true"></span>')
        + f'<div class="collection-entry__copy"><p>{escape(item["category_label"])}</p><h2>'
        + (f'<a href="{escape(item["title_path"], quote=True)}">{escape(item["title"])}</a>' if item.get("title_path") else escape(item["title"]))
        + '</h2>'
        + (f'<div class="collection-entry__note">{escape(item["curator_note"])}</div>' if item["curator_note"] else '')
        + '</div>'
        + _entry_action_html(item, viewer, collection.user_id, have, signin_url)
        + '</li>'
        for position, item in enumerate(items, 1)
    )
    description = (collection.description or "").strip()
    related = _related_collections(db, collection, items)
    credits = _curator_credits(db, [collection] + [candidate for candidate, _ in related])
    credit = credits.get(collection.user_id)
    updated = collection.approved_at or collection.published_at or collection.created_at
    author = {"@type": "Organization", "name": "OmniTrackr editors"} if credit and credit[1] == "/about" else (
        {"@type": "Person", "name": credit[0], "url": f"https://omnitrackr.xyz{credit[1]}"} if credit else None
    )
    related_html = (
        '<section class="related-collections" aria-labelledby="related-collections-title">'
        '<h2 id="related-collections-title">More collections to explore</h2>'
        '<div class="collection-gallery">'
        + "".join(_gallery_card(candidate, candidate_items, credits.get(candidate.user_id)) for candidate, candidate_items in related)
        + '</div><p class="related-collections__more"><a href="/collections/explore">Browse every collection →</a></p></section>'
    ) if related else ""
    artwork = _artwork(collection, items, 5)
    kind = "Ranked list" if ranked else ("Shared list" if link_only else "Shared collection")
    meta_description = description[:160] if description else (
        f"{len(items)} picks: " + ", ".join(item["title"] for item in items[:5])
    )[:160]
    if link_only:
        actions = (
            '<p class="collection-actions__link-note">Shared by link. It stays out of search and the public gallery.</p>'
            '<button type="button" data-collection-action="show-report">Report</button>'
        )
        report_path = f"{path}/report"
    else:
        actions = (
            '<button type="button" data-collection-action="helpful">Helpful</button>'
            f'<a rel="nofollow" href="/collections/public/{collection.id}/save">Save a private copy</a>'
            '<button type="button" data-collection-action="show-report">Report</button>'
        )
        report_path = f"/collections/public/{collection.id}/report"
    metrics = (
        f'<span>{collection.view_count or 0} readers</span>'
        + ("" if link_only else f'<span id="collectionHelpfulCount">{collection.helpful_count or 0} found this helpful</span>')
    )
    values = {
        "TITLE": escape(collection.name),
        "DESCRIPTION": escape(meta_description, quote=True),
        "PATH": path,
        "KIND": kind,
        "PAGE_SUFFIX": "OmniTrackr list" if link_only else "OmniTrackr Collection",
        "INTRO": escape(description),
        "INTRO_CLASS": "share-intro" if description else "share-intro share-intro--empty",
        "ITEMS": item_cards,
        "LIST_CLASS": "collection-list collection-list--ranked" if ranked else "collection-list",
        "COUNT": str(len(items)),
        "METRICS": metrics,
        "ACTIONS": actions,
        "REPORT_PATH": escape(report_path, quote=True),
        "HELPFUL_PATH": escape(f"/collections/public/{collection.id}/helpful", quote=True),
        "ENTRY_PATH": escape(f"{path}/entries", quote=True),
        "SIGNED_IN": "1" if viewer is not None else "0",
        "COLLECTION_ID": str(collection.id),
        "CURATOR": _credit_html(credit) + ("" if link_only else _follow_credit_html(db, collection.user_id, credit)),
        "AUTHOR": escape(credit[0] if credit else "OmniTrackr member", quote=True),
        "UPDATED_ISO": updated.date().isoformat() if updated else "",
        "UPDATED": f"{updated:%B} {updated.day}, {updated.year}" if updated else "",
        "RELATED": related_html,
        "ROBOTS": "index, follow" if indexable else "noindex, follow",
        "COVER": (
            f'<div class="share-hero__art" aria-hidden="true">{_poster_stack(artwork, "share-stack", "✦")}</div>'
            if artwork else ""
        ),
        "HERO_CLASS": "share-hero" + (" share-hero--art" if artwork else ""),
        "FORMATS": _format_dots(items),
        "OG_IMAGE": (
            f'<meta property="og:image" content="https://omnitrackr.xyz{escape(path, quote=True)}/card.png">'
            '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
            '<meta name="twitter:card" content="summary_large_image">'
        ),
        "STRUCTURED_DATA": json.dumps({
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": collection.name,
            "description": description,
            "numberOfItems": len(items),
            "itemListOrder": "https://schema.org/ItemListOrderAscending" if ranked else "https://schema.org/ItemListUnordered",
            **({"author": author} if author else {}),
            **({"dateModified": updated.date().isoformat()} if updated else {}),
            "itemListElement": [
                {"@type": "ListItem", "position": position, "item": {"@type": "CreativeWork", "name": item["title"]}}
                for position, item in enumerate(items, 1)
            ],
        }, ensure_ascii=True).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e"),
    }
    # One pass, so a name or description containing "{{KEY}}" is never filled in a second time.
    template = re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: values.get(match.group(1), match.group(0)), template)
    response = strict_html_response(template)
    response.headers["X-Robots-Tag"] = "index, follow" if indexable else "noindex, follow"
    response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
    _set_visitor_cookie(response, visitor_token)
    return response


@router.get("/public/{collection_id}")
def public_collection(
    collection_id: PositiveDatabaseId,
    request: Request,
    db: Session = Depends(get_db),
    viewer=Depends(get_optional_current_user),
):
    """Render the deliberately limited public view of an explicitly shared shelf."""
    collection = _public_collection_or_404(db, collection_id)
    media_lookup = _media_lookup_for_collections(db, [collection])
    return _render_collection_page(
        collection, request, db, viewer,
        path=f"/collections/public/{collection.id}",
        indexable=_collection_is_searchable(collection, db, media_lookup),
        link_only=False,
    )


def _linked_collection_or_404(db: Session, token: str, *, lock=False) -> models.Collection:
    """The list behind a share link, if the link is on and the list can be shown."""
    if not isinstance(token, str) or not LINK_TOKEN_RE.fullmatch(token):
        raise HTTPException(status_code=404, detail="Shared list not found")
    query = db.query(models.Collection).options(selectinload(models.Collection.items)).join(
        models.User, models.Collection.user_id == models.User.id
    ).filter(
        models.Collection.link_token == token,
        models.Collection.moderation_status != "rejected",
        models.User.is_active == True,
    )
    if lock:
        query = query.with_for_update(of=models.Collection)
    collection = query.populate_existing().first()
    if not collection or not hmac.compare_digest(collection.link_token or "", token):
        raise HTTPException(status_code=404, detail="Shared list not found")
    media_lookup = _media_lookup_for_collections(db, [collection])
    if _current_report_state_hides_collection(collection, db, media_lookup) or not _link_ready(collection, db, media_lookup):
        raise HTTPException(status_code=404, detail="Shared list not available")
    return collection


def _published_address(db: Session, collection: models.Collection) -> str | None:
    """The public address when the list is also published, so a link and the page never compete."""
    if not collection.is_public:
        return None
    try:
        _public_collection_or_404(db, collection.id)
    except HTTPException:
        return None
    return f"/collections/public/{collection.id}"


def _unavailable_list_page():
    page = message_page(
        "List unavailable", "This list isn't shared anymore",
        "The person who made it may have turned the link off, changed the list, or removed it.",
        eyebrow="Shared lists", actions=(("Explore public collections", "/collections/explore"), ("Go to the homepage", "/")),
    )
    response = strict_html_response(page, status_code=404)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, follow"
    return response


@router.get("/link/{token}", include_in_schema=False)
def linked_collection(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    viewer=Depends(get_optional_current_user),
):
    """A list shared by link: same page as a public collection, never indexed or listed."""
    try:
        collection = _linked_collection_or_404(db, token)
    except HTTPException:
        return _unavailable_list_page()
    published = _published_address(db, collection)
    if published:
        return RedirectResponse(published, status_code=302)
    if viewer is None:
        funnel.record("collection_link_opened", request)
    return _render_collection_page(
        collection, request, db, viewer,
        path=f"/collections/link/{token}",
        indexable=False,
        link_only=True,
    )


@router.post("/public/{collection_id}/helpful")
def mark_collection_helpful(collection_id: PositiveDatabaseId, request: Request, db: Session = Depends(get_db)):
    collection = _public_collection_or_404(db, collection_id)
    visitor_hash, visitor_token, _ = _visitor_identity(request)
    existing = db.query(models.CollectionReaction.id).filter(
        models.CollectionReaction.collection_id == collection.id,
        models.CollectionReaction.visitor_hash == visitor_hash,
    ).first()
    if not existing:
        db.add(models.CollectionReaction(collection_id=collection.id, visitor_hash=visitor_hash))
        try:
            db.flush()
            db.query(models.Collection).filter(models.Collection.id == collection.id).update(
                {models.Collection.helpful_count: models.Collection.helpful_count + 1},
                synchronize_session=False,
            )
            db.commit()
            db.refresh(collection)
        except IntegrityError:
            db.rollback()
            db.refresh(collection)
    response = JSONResponse({"helpful": True, "count": collection.helpful_count or 0})
    response.headers["Cache-Control"] = "no-store"
    _set_visitor_cookie(response, visitor_token)
    return response


@router.post("/public/{collection_id}/report", status_code=status.HTTP_201_CREATED)
def report_collection(
    collection_id: PositiveDatabaseId,
    payload: schemas.CollectionReportCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    collection = _public_collection_or_404(db, collection_id)
    return _record_report(collection, payload, request, db)


@router.post("/link/{token}/report", status_code=status.HTTP_201_CREATED, include_in_schema=False)
def report_linked_collection(
    token: str,
    payload: schemas.CollectionReportCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Reports on a shared link count toward the same automatic unlisting as public pages."""
    collection = _linked_collection_or_404(db, token)
    return _record_report(collection, payload, request, db)


def _record_report(collection: models.Collection, payload, request: Request, db: Session):
    current_hash = _approval_content_hash(collection, db)
    visitor_hash, visitor_token, _ = _visitor_identity(request)
    duplicate = False
    newly_unlisted = False
    try:
        if collection.report_content_hash != current_hash:
            db.query(models.CollectionReport).filter(
                models.CollectionReport.collection_id == collection.id,
            ).delete(synchronize_session=False)
            collection.report_content_hash = current_hash
            collection.report_count = 0
            collection.suspended_at = None
        existing = db.query(models.CollectionReport.id).filter(
            models.CollectionReport.collection_id == collection.id,
            models.CollectionReport.visitor_hash == visitor_hash,
        ).first()
        duplicate = bool(existing)
        if not duplicate and not _first_report_from_address(request, f"collection:{collection.id}:{current_hash}"):
            # Another browser on the same network already reported this version (on its public
            # page or its share link); it counts once.
            duplicate = True
        if not duplicate:
            db.add(models.CollectionReport(
                collection_id=collection.id,
                visitor_hash=visitor_hash,
                reason=payload.reason,
            ))
            db.flush()
            db.query(models.Collection).filter(
                models.Collection.id == collection.id,
                models.Collection.report_content_hash == current_hash,
            ).update(
                {models.Collection.report_count: models.Collection.report_count + 1},
                synchronize_session=False,
            )
            db.flush()
            db.refresh(collection)
            if collection.report_count >= PUBLIC_COLLECTION_REPORT_THRESHOLD and not collection.suspended_at:
                collection.suspended_at = datetime.utcnow()
                newly_unlisted = True
                db.add(models.Notification(
                    user_id=collection.user_id,
                    type="collection_unlisted",
                    message=(
                        f'Your public collection "{collection.name}" was automatically unlisted after '
                        "reports from multiple independent visitors. Edit it to publish a revised version."
                    ) if collection.is_public else (
                        f'The share link for your list "{collection.name}" was turned off automatically after '
                        "reports from several different visitors. Edit the list and it can be shared again."
                    ),
                ))
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = True
        current = db.query(models.Collection).filter(models.Collection.id == collection.id).first()
        newly_unlisted = bool(
            current and current.report_content_hash == current_hash and current.suspended_at
        )
    response = JSONResponse({
        "reported": True,
        "duplicate": duplicate,
        "visibility": "unlisted" if newly_unlisted else "visible",
    }, status_code=201)
    response.headers["Cache-Control"] = "no-store"
    _set_visitor_cookie(response, visitor_token)
    return response


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_collection(
    collection_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = _get_collection(db, current_user.id, collection_id)
    db.delete(collection)
    db.commit()


@router.post("/{collection_id}/items", response_model=schemas.CollectionItem, status_code=status.HTTP_201_CREATED)
def add_collection_item(
    collection_id: PositiveDatabaseId,
    payload: schemas.CollectionItemCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lock_progress_owner(db, current_user.id)
    collection = _get_collection(db, current_user.id, collection_id)
    if len(collection.items) >= PUBLIC_COLLECTION_MAX_ITEMS:
        raise HTTPException(
            status_code=422,
            detail=f"Collections can contain up to {PUBLIC_COLLECTION_MAX_ITEMS} titles",
        )
    if not _get_media_item(db, current_user.id, payload.category, payload.item_id):
        raise HTTPException(status_code=404, detail="Library item not found")
    duplicate = db.query(models.CollectionItem).filter(
        models.CollectionItem.collection_id == collection_id,
        models.CollectionItem.category == payload.category,
        models.CollectionItem.item_id == payload.item_id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That item is already in this collection")
    highest_position = db.query(func.max(models.CollectionItem.position)).filter(
        models.CollectionItem.collection_id == collection_id,
    ).scalar()
    item = models.CollectionItem(
        collection_id=collection_id,
        category=payload.category,
        item_id=payload.item_id,
        position=(highest_position if highest_position is not None else -1) + 1,
    )
    db.add(item)
    _return_to_review(collection)
    try:
        db.flush()
        db.expire(collection, ["items"])
        _apply_automated_readiness(collection, db)
        result = _serialize_item(item, db, current_user.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That item is already in this collection")
    return result


@router.patch("/{collection_id}/items/{item_id}", response_model=schemas.CollectionItem)
def update_collection_item(
    collection_id: PositiveDatabaseId,
    item_id: PositiveDatabaseId,
    payload: schemas.CollectionItemUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = _get_collection(db, current_user.id, collection_id)
    item = db.query(models.CollectionItem).filter(
        models.CollectionItem.id == item_id,
        models.CollectionItem.collection_id == collection_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Collection item not found")
    item.curator_note = payload.curator_note
    _return_to_review(collection)
    db.flush()
    _apply_automated_readiness(collection, db)
    db.commit()
    db.refresh(item)
    return _serialize_item(item, db, current_user.id)


@router.put("/{collection_id}/items/{item_id}/position", response_model=List[schemas.CollectionItem])
def move_collection_item(
    collection_id: PositiveDatabaseId,
    item_id: PositiveDatabaseId,
    payload: schemas.CollectionItemMove,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = _get_collection(db, current_user.id, collection_id)
    items = db.query(models.CollectionItem).filter(
        models.CollectionItem.collection_id == collection_id,
    ).order_by(models.CollectionItem.position, models.CollectionItem.id).all()
    target = next((item for item in items if item.id == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Collection item not found")
    items.remove(target)
    items.insert(min(payload.position, len(items)), target)
    for position, item in enumerate(items):
        item.position = position
    _return_to_review(collection)
    db.flush()
    _apply_automated_readiness(collection, db)
    db.commit()
    return [_serialize_item(item, db, current_user.id) for item in items]


@router.delete("/{collection_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_collection_item(
    collection_id: PositiveDatabaseId,
    item_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    collection = _get_collection(db, current_user.id, collection_id)
    item = db.query(models.CollectionItem).filter(
        models.CollectionItem.id == item_id,
        models.CollectionItem.collection_id == collection_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Collection item not found")
    db.delete(item)
    _return_to_review(collection)
    db.flush()
    db.expire(collection, ["items"])
    _apply_automated_readiness(collection, db)
    db.commit()


# ---------------------------------------------------------------- share links (Nov 2026)

@router.post("/{collection_id}/link")
def create_share_link(
    collection_id: PositiveDatabaseId,
    request: Request,
    response: Response,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Turn on (or return) the list's share link. Works before the list is ready for the gallery."""
    response.headers["Cache-Control"] = "private, no-store"
    collection = _get_collection(db, current_user.id, collection_id)
    if collection.moderation_status == "rejected":
        raise HTTPException(status_code=422, detail="This collection can't be shared.")
    media_lookup = _media_lookup_for_collections(db, [collection])
    if not _link_ready(collection, db, media_lookup):
        items = _available_items(collection, db, collection.user_id, media_lookup)
        if len(items) < LINK_MIN_ITEMS:
            raise HTTPException(status_code=422, detail=f"Add at least {LINK_MIN_ITEMS} titles before sharing a link.")
        raise HTTPException(status_code=422, detail="Reword the title, introduction or notes before sharing this list.")
    created = False
    if not collection.link_token:
        for _ in range(4):
            collection.link_token = secrets.token_urlsafe(16)
            try:
                db.commit()
                created = True
                break
            except IntegrityError:
                db.rollback()
                collection = _get_collection(db, current_user.id, collection_id)
        else:
            raise HTTPException(status_code=503, detail="Could not make a link. Please try again.")
        funnel.record("collection_link_created", request)
    db.refresh(collection)
    return {"link_url": f"/collections/link/{collection.link_token}", "created": created}


@router.delete("/{collection_id}/link", status_code=status.HTTP_204_NO_CONTENT)
def delete_share_link(
    collection_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Turn the share link off. Anyone who has the old address gets a "not shared anymore" page."""
    collection = _get_collection(db, current_user.id, collection_id)
    collection.link_token = None
    db.commit()


def _add_entry_to_library(db: Session, user: models.User, resolve, entry_id: int, request: Request) -> dict:
    """Copy one title from someone's list into the viewer's library, unless they already have it."""
    lock_progress_owner(db, user.id)
    try:
        collection = resolve(lock=True)
        entry = next((item for item in collection.items if item.id == entry_id), None)
        lookup = _media_lookup_for_collections(db, [collection])
        media = lookup.get((collection.user_id, entry.category, entry.item_id)) if entry else None
        if entry is None or media is None:
            raise HTTPException(status_code=404, detail="That title isn't on this list anymore.")
        if user.id == collection.user_id:
            db.commit()
            return {"added": False, "already": True, "title": media.title}
        existing = _collection_save_matches(db, user.id, [(entry, media)])
        if (entry.category, _media_identity_key(media, entry.category)) in existing:
            db.commit()
            return {"added": False, "already": True, "title": media.title}
        _copy_media_for_user(db, media, entry.category, user.id, existing)
        db.commit()
    except Exception:
        db.rollback()
        raise
    funnel.record("collection_title_saved", request)
    return {"added": True, "already": False, "title": media.title}


@router.post("/public/{collection_id}/entries/{entry_id}/library")
def add_public_entry_to_library(
    collection_id: PositiveDatabaseId,
    entry_id: PositiveDatabaseId,
    request: Request,
    response: Response,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    return _add_entry_to_library(
        db, current_user, lambda lock=False: _public_collection_or_404(db, collection_id, lock=lock), entry_id, request,
    )


@router.post("/link/{token}/entries/{entry_id}/library", include_in_schema=False)
def add_linked_entry_to_library(
    token: str,
    entry_id: PositiveDatabaseId,
    request: Request,
    response: Response,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    return _add_entry_to_library(
        db, current_user, lambda lock=False: _linked_collection_or_404(db, token, lock=lock), entry_id, request,
    )


# ---------------------------------------------------------------- share card image

_LIST_CARDS = None


def _card_cache():
    global _LIST_CARDS
    if _LIST_CARDS is None:
        from .profiles import _CardCache
        _LIST_CARDS = _CardCache(size=96)
    return _LIST_CARDS


CARD_SHOWN_TITLES = 5


def render_list_card(name: str, ranked: bool, entries: list[tuple[str, str]], total: int, curator: str) -> bytes:
    """A 1200x630 card for link previews: the list's name and its first few titles."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    from .profiles import _fit, _font
    width, height = 1200, 630
    base = Image.new("RGB", (width, height), (11, 10, 24))
    glow = Image.new("RGB", (width, height), (11, 10, 24))
    glow_draw = ImageDraw.Draw(glow)
    for step in range(18, 0, -1):
        radius, mix = step * 34, (1 - step / 18) * 0.5
        shade = (int(11 + 34 * mix), int(10 + 202 * mix), int(24 + 167 * mix))
        glow_draw.ellipse((width - 120 - radius, height + 60 - radius, width - 120 + radius, height + 60 + radius), fill=shade)
    image = Image.blend(base, glow, 0.7)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((40, 40, width - 40, height - 40), radius=28, outline=(60, 52, 110), width=2)
    eyebrow = f"OmniTrackr · {'ranked list' if ranked else 'list'} · {total} pick{'' if total == 1 else 's'}"
    draw.text((84, 76), eyebrow, font=_font(28, bold=True), fill=(94, 234, 212))
    title_font = _font(60, bold=True)
    words, lines, line = name.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=title_font) <= width - 168 or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > 2:
        lines = [lines[0], _fit(draw, " ".join(lines[1:]), title_font, width - 168)]
    lines = [_fit(draw, text, title_font, width - 168) for text in lines]
    y = 122
    for text in lines:
        draw.text((84, y), text, font=title_font, fill=(245, 243, 255))
        y += 72
    y += 16
    row_font, label_font, number_font = _font(30, bold=True), _font(22), _font(26, bold=True)
    shown = entries[:CARD_SHOWN_TITLES if len(lines) == 1 else CARD_SHOWN_TITLES - 1]
    for position, (label, title) in enumerate(shown, 1):
        marker = f"#{position}" if ranked else "•"
        draw.text((84, y + 2), marker, font=number_font, fill=(196, 181, 253))
        label_width = draw.textlength(label.upper(), font=label_font)
        draw.text((150, y), _fit(draw, title, row_font, width - 300 - label_width), font=row_font, fill=(236, 233, 252))
        draw.text((width - 84 - label_width, y + 6), label.upper(), font=label_font, fill=(148, 140, 190))
        y += 50
    if total > len(shown):
        draw.text((150, y + 2), f"+ {total - len(shown)} more", font=label_font, fill=(148, 140, 190))
    draw.text((84, height - 92), _fit(draw, f"By {curator}", _font(24), 700), font=_font(24), fill=(196, 181, 253))
    brand = "omnitrackr.xyz"
    draw.text((width - 84 - draw.textlength(brand, font=_font(24, bold=True)), height - 92), brand,
              font=_font(24, bold=True), fill=(245, 243, 255))
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _card_response(db: Session, collection: models.Collection, *, public: bool):
    lookup = _media_lookup_for_collections(db, [collection])
    items = _available_items(collection, db, collection.user_id, lookup)
    credit = _curator_credits(db, [collection]).get(collection.user_id)
    entries = [(item["category_label"], item["title"]) for item in items]
    curator = credit[0] if credit else "an OmniTrackr member"
    fingerprint = hashlib.sha256(
        json.dumps([collection.id, collection.name, bool(collection.ranked), entries, curator]).encode("utf-8")
    ).hexdigest()[:16]
    cache = _card_cache()
    key = (collection.id, fingerprint)
    png = cache.get(key)
    if png is None:
        try:
            png = render_list_card(collection.name, bool(collection.ranked), entries, len(entries), curator)
        except Exception:
            raise HTTPException(status_code=404, detail="Card unavailable")
        cache.put(key, png)
    return Response(content=png, media_type="image/png", headers={
        "Cache-Control": "public, max-age=3600" if public else "private, max-age=600",
        "ETag": f'"{fingerprint}"', "X-Content-Type-Options": "nosniff",
        "X-Robots-Tag": "noindex",
    })


@router.get("/public/{collection_id}/card.png", include_in_schema=False)
def public_collection_card(collection_id: PositiveDatabaseId, request: Request, db: Session = Depends(get_db)):
    return _card_response(db, _public_collection_or_404(db, collection_id), public=True)


@router.get("/link/{token}/card.png", include_in_schema=False)
def linked_collection_card(token: str, request: Request, db: Session = Depends(get_db)):
    return _card_response(db, _linked_collection_or_404(db, token), public=False)
