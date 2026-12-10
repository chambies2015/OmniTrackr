"""Recommendation Postcards: expiring, owner-controlled recommendation prompts.

Since Dec 2026 each member can also keep one standing postcard, the "Recommend me something"
link: it never expires, takes all nine formats unless they narrow it, and stops taking new picks
only while STANDING_WAITING_MAX of them are still waiting for an answer. Guests can pick the
title from the site's title search, which brings a cover, year and creator along.
"""
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple, Type

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from ..integer_bounds import PositiveDatabaseId
from .. import crud, funnel, models, schemas, title_pages
from ..progress import lock_progress_owner
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..visitor_identity import client_address

router = APIRouter(prefix="/recommendations", tags=["recommendations"])

CategoryDetails = Tuple[Type, str, str]
CATEGORIES: Dict[str, CategoryDetails] = {
    "movies": (models.Movie, "Movie", "watched"),
    "tv-shows": (models.TVShow, "TV show", "watched"),
    "anime": (models.Anime, "Anime", "watched"),
    "video-games": (models.VideoGame, "Game", "played"),
    "music": (models.Music, "Album", "listened"),
    "books": (models.Book, "Book", "read"),
    "manga": (models.Manga, "Manga", "read"),
    "podcasts": (models.Podcast, "Podcast", "listened"),
    "audiobooks": (models.Audiobook, "Audiobook", "listened"),
}
MAX_OPEN_POSTCARDS = 5
# The standing link stops taking picks while this many wait for the member to answer them.
STANDING_WAITING_MAX = 40
STANDING_PROMPT = "What should I watch, read, play or listen to next?"
STANDING_EXPIRES = datetime(2999, 1, 1)  # The column can't be empty; the standing link never runs out.
# One address can leave this many picks on one link a day (on top of the 5 an hour per address
# on the endpoint), so a single phone can't fill someone's inbox. Off in tests, like the bracket guard.
PICKS_PER_ADDRESS = 6
ADDRESS_GUARD = os.getenv("TESTING", "").lower() != "true"
_ADDRESS_TTL = 24 * 3600
_ADDRESS_MAX = 20000
_addresses: "OrderedDict[str, tuple[float, int]]" = OrderedDict()
_address_lock = threading.Lock()


def address_allowed(request_id: int, address: str, now: Optional[float] = None) -> bool:
    """True (and counted) while this address has left fewer than PICKS_PER_ADDRESS picks on this link today."""
    if not ADDRESS_GUARD:
        return True
    from .. import auth
    now = time.time() if now is None else now
    key = hmac.new(auth.SECRET_KEY.encode("utf-8"), f"recommend:{request_id}:{address}".encode("utf-8"),
                   hashlib.sha256).hexdigest()
    with _address_lock:
        while _addresses:
            _, (since, _) = next(iter(_addresses.items()))
            if now - since < _ADDRESS_TTL:
                break
            _addresses.popitem(last=False)
        since, count = _addresses.get(key, (now, 0))
        if count >= PICKS_PER_ADDRESS:
            return False
        _addresses[key] = (since, count + 1)
        while len(_addresses) > _ADDRESS_MAX:
            _addresses.popitem(last=False)
    return True


def clear_addresses() -> None:
    with _address_lock:
        _addresses.clear()


def _categories(postcard: models.RecommendationRequest) -> list[str]:
    return [value for value in postcard.allowed_categories.split(",") if value in CATEGORIES]


def _waiting_count(postcard: models.RecommendationRequest) -> int:
    session = object_session(postcard)
    if session is None:
        return sum(1 for entry in postcard.submissions if entry.status == "pending")
    return session.query(func.count(models.RecommendationSubmission.id)).filter(
        models.RecommendationSubmission.request_id == postcard.id,
        models.RecommendationSubmission.status == "pending",
    ).scalar() or 0


def _submission_count(postcard: models.RecommendationRequest) -> int:
    if postcard.standing:
        return _waiting_count(postcard)
    return len(postcard.submissions)


def _limit(postcard: models.RecommendationRequest) -> int:
    return STANDING_WAITING_MAX if postcard.standing else postcard.max_responses


def _state(postcard: models.RecommendationRequest) -> str:
    if postcard.status != "open":
        return "closed"
    if not postcard.standing and postcard.expires_at <= datetime.utcnow():
        return "expired"
    if _submission_count(postcard) >= _limit(postcard):
        return "full"
    return "open"


def _public_postcard(postcard: models.RecommendationRequest) -> dict:
    count = _submission_count(postcard)
    categories = _categories(postcard)
    limit = _limit(postcard)
    return {
        "owner_username": postcard.owner.username,
        "prompt": postcard.prompt,
        "categories": [
            {"value": category, "label": CATEGORIES[category][1]}
            for category in categories
        ],
        "max_responses": limit,
        "response_count": count,
        "remaining": max(0, limit - count),
        "state": _state(postcard),
        "expires_at": None if postcard.standing else postcard.expires_at,
        "standing": bool(postcard.standing),
    }


def _owner_postcard(postcard: models.RecommendationRequest) -> dict:
    result = _public_postcard(postcard)
    result.update({
        "id": postcard.id,
        "share_path": f"/recommend/{postcard.public_token}",
        "created_at": postcard.created_at,
        "invitation_count": len(postcard.invitations),
        "on_profile": bool(postcard.on_profile),
    })
    return result


def _serialize_submission(entry: models.RecommendationSubmission) -> dict:
    return {
        "id": entry.id,
        "request_id": entry.request_id,
        "prompt": entry.request.prompt,
        "guest_name": entry.guest_name,
        "category": entry.category,
        "category_label": CATEGORIES[entry.category][1],
        "title": entry.title,
        "reason": entry.reason,
        "status": entry.status,
        "accepted_item_id": entry.accepted_item_id,
        "created_at": entry.created_at,
        "year": entry.year,
        "creator": entry.creator,
        "image": entry.image,
        "standing": bool(entry.request.standing),
    }


def _get_by_token(db: Session, token: str, lock: bool = False) -> models.RecommendationRequest:
    query = db.query(models.RecommendationRequest).join(
        models.User, models.User.id == models.RecommendationRequest.owner_id,
    ).filter(
        models.RecommendationRequest.public_token == token,
        models.User.is_active.is_(True),  # A deactivated member's postcards go quiet.
    )
    if lock:
        query = query.with_for_update(of=models.RecommendationRequest)
    postcard = query.first()
    if not postcard:
        raise HTTPException(status_code=404, detail="Recommendation Postcard not found")
    return postcard


def _get_owned(db: Session, owner_id: int, request_id: int) -> models.RecommendationRequest:
    postcard = db.query(models.RecommendationRequest).filter(
        models.RecommendationRequest.id == request_id,
        models.RecommendationRequest.owner_id == owner_id,
    ).first()
    if not postcard:
        raise HTTPException(status_code=404, detail="Recommendation Postcard not found")
    return postcard


def _require_open(postcard: models.RecommendationRequest) -> None:
    current_state = _state(postcard)
    if current_state == "expired":
        raise HTTPException(status_code=410, detail="This Recommendation Postcard has expired")
    if current_state == "closed":
        raise HTTPException(status_code=409, detail="This Recommendation Postcard is closed")
    if current_state == "full":
        raise HTTPException(status_code=409, detail="This Recommendation Postcard is full")


def _validate_suggestion(postcard: models.RecommendationRequest, category: str, title: str, db: Session) -> None:
    if category not in _categories(postcard):
        raise HTTPException(status_code=400, detail="That media type is not invited on this postcard")
    query = db.query(models.RecommendationSubmission).filter(
        models.RecommendationSubmission.request_id == postcard.id,
        models.RecommendationSubmission.category == category,
        func.lower(func.trim(models.RecommendationSubmission.title)) == title.strip().lower(),
    )
    if postcard.standing:
        # The standing link lasts for years: a title they dismissed or added long ago can come round again.
        query = query.filter(models.RecommendationSubmission.status.in_(("pending", "saved")))
    duplicate = query.first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That title was already recommended on this postcard")


def _add_submission(
    db: Session,
    postcard: models.RecommendationRequest,
    guest_name: str,
    category: str,
    title: str,
    reason: str,
    recommender_user_id: int | None = None,
    picked: Optional[dict] = None,
) -> models.RecommendationSubmission:
    _require_open(postcard)
    _validate_suggestion(postcard, category, title, db)
    picked = picked or {}
    entry = models.RecommendationSubmission(
        request_id=postcard.id,
        recommender_user_id=recommender_user_id,
        guest_name=guest_name,
        category=category,
        title=title,
        reason=reason,
        year=picked.get("year"),
        creator=picked.get("creator"),
        image=picked.get("image"),
    )
    db.add(entry)
    where = "through your recommend-me link" if postcard.standing else "for your postcard"
    db.add(models.Notification(
        user_id=postcard.owner_id,
        type="recommendation_received",
        message=f"{guest_name} recommended {title} {where}.",
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That recommendation could not be added twice")
    db.refresh(entry)
    return entry


@router.post("/requests/", status_code=status.HTTP_201_CREATED)
def create_request(
    payload: schemas.RecommendationRequestCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    open_count = db.query(func.count(models.RecommendationRequest.id)).filter(
        models.RecommendationRequest.owner_id == current_user.id,
        models.RecommendationRequest.standing.is_(False),
        models.RecommendationRequest.status == "open",
        models.RecommendationRequest.expires_at > datetime.utcnow(),
    ).scalar() or 0
    if open_count >= MAX_OPEN_POSTCARDS:
        raise HTTPException(
            status_code=409,
            detail="Close an open postcard before creating another (maximum 5)",
        )
    postcard = models.RecommendationRequest(
        owner_id=current_user.id,
        public_token=secrets.token_urlsafe(24),
        prompt=payload.prompt,
        allowed_categories=",".join(payload.categories),
        max_responses=payload.max_responses,
        expires_at=datetime.utcnow() + timedelta(days=payload.expires_in_days),
    )
    db.add(postcard)
    db.commit()
    db.refresh(postcard)
    return _owner_postcard(postcard)


@router.get("/requests/")
def list_requests(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    postcards = db.query(models.RecommendationRequest).filter(
        models.RecommendationRequest.owner_id == current_user.id,
        models.RecommendationRequest.standing.is_(False),
    ).order_by(models.RecommendationRequest.created_at.desc(), models.RecommendationRequest.id.desc()).all()
    return [_owner_postcard(postcard) for postcard in postcards]


def standing_link(db: Session, owner_id: int) -> Optional[models.RecommendationRequest]:
    """The member's "Recommend me something" link, or None. The oldest wins if two were ever made."""
    return db.query(models.RecommendationRequest).filter(
        models.RecommendationRequest.owner_id == owner_id,
        models.RecommendationRequest.standing.is_(True),
    ).order_by(models.RecommendationRequest.id).first()


def profile_link(db: Session, owner_id: int) -> Optional[str]:
    """The path for the public profile's "Recommend me something" button, when the member turned it on."""
    try:
        postcard = standing_link(db, owner_id)
    except Exception:
        db.rollback()
        return None
    if postcard is None or not postcard.on_profile or postcard.status != "open":
        return None
    return f"/recommend/{postcard.public_token}"


def _standing_payload(postcard: Optional[models.RecommendationRequest]) -> dict:
    if postcard is None:
        return {"link": None, "default_prompt": STANDING_PROMPT}
    return {"link": _owner_postcard(postcard), "default_prompt": STANDING_PROMPT}


@router.get("/standing")
def get_standing(
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _standing_payload(standing_link(db, current_user.id))


@router.put("/standing")
def update_standing(
    payload: schemas.RecommendMeUpdate,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Make the link the first time, then change its question, formats, profile button or pause it."""
    lock_progress_owner(db, current_user.id)  # Two quick presses make one link, not two.
    postcard = standing_link(db, current_user.id)
    if postcard is None:
        postcard = models.RecommendationRequest(
            owner_id=current_user.id,
            public_token=secrets.token_urlsafe(24),
            prompt=STANDING_PROMPT,
            allowed_categories=",".join(CATEGORIES),
            max_responses=STANDING_WAITING_MAX,
            expires_at=STANDING_EXPIRES,
            standing=True,
            on_profile=False,
        )
        db.add(postcard)
        funnel.record("recommend_link_made", request)
    if payload.prompt is not None:
        postcard.prompt = payload.prompt
    if payload.categories is not None:
        postcard.allowed_categories = ",".join(payload.categories)
    if payload.on_profile is not None:
        postcard.on_profile = payload.on_profile
    if payload.open is not None:
        postcard.status = "open" if payload.open else "closed"
    db.commit()
    db.refresh(postcard)
    return _standing_payload(postcard)


@router.post("/standing/new-link")
def renew_standing(
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A fresh address for the link; the old one stops working. Picks already sent stay in the inbox."""
    postcard = standing_link(db, current_user.id)
    if postcard is None:
        raise HTTPException(status_code=404, detail="Make your link first")
    postcard.public_token = secrets.token_urlsafe(24)
    db.commit()
    db.refresh(postcard)
    return _standing_payload(postcard)


@router.post("/requests/{request_id}/close")
def close_request(
    request_id: PositiveDatabaseId,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    postcard = _get_owned(db, current_user.id, request_id)
    postcard.status = "closed"
    db.commit()
    return _owner_postcard(postcard)


@router.post("/requests/{request_id}/invite", status_code=status.HTTP_201_CREATED)
def invite_friend(
    request_id: PositiveDatabaseId,
    payload: schemas.RecommendationInviteCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    postcard = _get_owned(db, current_user.id, request_id)
    _require_open(postcard)
    if not crud.are_friends(db, current_user.id, payload.friend_id):
        raise HTTPException(status_code=403, detail="You can only invite an existing friend")
    invitation = models.RecommendationInvitation(request_id=postcard.id, recipient_id=payload.friend_id)
    db.add(invitation)
    db.add(models.Notification(
        user_id=payload.friend_id,
        type="recommendation_invitation",
        message=f"{current_user.username} sent you a Recommendation Postcard.",
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That friend is already invited")
    return {"message": "Invitation sent", "friend_id": payload.friend_id}


@router.get("/invitations/")
def list_invitations(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitations = db.query(models.RecommendationInvitation).filter(
        models.RecommendationInvitation.recipient_id == current_user.id,
    ).order_by(models.RecommendationInvitation.created_at.desc()).all()
    result = []
    for invitation in invitations:
        postcard = invitation.request
        if _state(postcard) != "open":
            continue
        if not crud.are_friends(db, current_user.id, postcard.owner_id):
            # Answering is refused once the friendship ends, so don't list it.
            continue
        responded = db.query(models.RecommendationSubmission.id).filter(
            models.RecommendationSubmission.request_id == postcard.id,
            models.RecommendationSubmission.recommender_user_id == current_user.id,
        ).first() is not None
        result.append({
            "request_id": postcard.id,
            "sender_username": postcard.owner.username,
            "prompt": postcard.prompt,
            "categories": _public_postcard(postcard)["categories"],
            "expires_at": postcard.expires_at,
            "responded": responded,
        })
    return result


@router.post("/requests/{request_id}/respond", status_code=status.HTTP_201_CREATED)
def respond_as_friend(
    request_id: PositiveDatabaseId,
    payload: schemas.RecommendationFriendSubmissionCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitation = db.query(models.RecommendationInvitation).filter(
        models.RecommendationInvitation.request_id == request_id,
        models.RecommendationInvitation.recipient_id == current_user.id,
    ).first()
    if not invitation:
        raise HTTPException(status_code=403, detail="This postcard was not sent to you")
    if not crud.are_friends(db, current_user.id, invitation.request.owner_id):
        raise HTTPException(status_code=403, detail="This postcard invitation is no longer available")
    existing_response = db.query(models.RecommendationSubmission.id).filter(
        models.RecommendationSubmission.request_id == request_id,
        models.RecommendationSubmission.recommender_user_id == current_user.id,
    ).first()
    if existing_response:
        raise HTTPException(status_code=409, detail="You already answered this postcard")
    postcard = db.query(models.RecommendationRequest).filter(
        models.RecommendationRequest.id == request_id,
    ).with_for_update().first()
    entry = _add_submission(
        db, postcard, current_user.username, payload.category,
        payload.title, payload.reason, current_user.id,
    )
    return {"message": "Recommendation delivered", "id": entry.id}


@router.get("/inbox/")
def list_inbox(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entries = db.query(models.RecommendationSubmission).join(models.RecommendationRequest).filter(
        models.RecommendationRequest.owner_id == current_user.id,
    ).order_by(
        models.RecommendationSubmission.status.desc(),
        models.RecommendationSubmission.created_at.desc(),
    ).all()
    return [_serialize_submission(entry) for entry in entries]


def _library_item(db: Session, user_id: int, category: str, title: str):
    model, _, _ = CATEGORIES[category]
    return db.query(model).filter(
        model.user_id == user_id,
        func.lower(func.trim(model.title)) == title.strip().lower(),
    ).first()


def _new_library_item(user_id: int, category: str, title: str, entry: Optional[models.RecommendationSubmission] = None):
    common = {"user_id": user_id, "title": title, "review_public": False}
    creator = (entry.creator if entry is not None else None) or None
    year = entry.year if entry is not None else None
    image = entry.image if entry is not None and _image_ok(entry.image) else None
    if category == "movies":
        item = models.Movie(**common, director=creator or "Unknown director", watched=False)
    elif category == "tv-shows":
        item = models.TVShow(**common, watched=False)
    elif category == "anime":
        item = models.Anime(**common, watched=False)
    elif category == "video-games":
        item = models.VideoGame(**common, played=False)
        if year:
            item.release_date = datetime(year, 1, 1)
    elif category == "music":
        item = models.Music(**common, artist=creator or "Unknown artist", listened=False)
    elif category == "manga":
        item = models.Manga(**common, author=creator, read=False)
    elif category == "podcasts":
        item = models.Podcast(**common, host=creator, listened=False)
    elif category == "audiobooks":
        item = models.Audiobook(**common, author=creator, listened=False)
    else:
        item = models.Book(**common, author=creator or "Unknown author", read=False)
    if year and hasattr(item, "year"):
        item.year = year
    if image:
        kind = title_pages.LIBRARY_TO_KIND[category]
        setattr(item, title_pages.IMAGE_FIELD[kind], image)
    return item


def _image_ok(image: Optional[str]) -> bool:
    from .. import tier_list
    return bool(image) and str(image).startswith("https://") and tier_list.image_allowed(image)


def _tell_recommender(db: Session, owner: models.User, entry: models.RecommendationSubmission,
                      *, created: bool, queued: bool) -> None:
    """A member who sent the pick hears that it was taken, the same note friend recommendations send.
    Guests have no account to tell; nobody hears about a pick that was dismissed or saved for later."""
    if not entry.recommender_user_id or entry.recommender_user_id == owner.id:
        return
    sender = db.get(models.User, entry.recommender_user_id)
    if sender is None or not sender.is_active or not crud.are_friends(db, owner.id, sender.id):
        return
    if queued:
        message = f"{owner.username} added {entry.title} to their Next Up from your pick."
    elif created:
        message = f"{owner.username} added {entry.title} to their library from your pick."
    else:
        message = f"{owner.username} already had {entry.title} in their library. Thanks for the pick!"
    db.add(models.Notification(user_id=sender.id, type="friend_recommendation_added", message=message))


@router.post("/submissions/{submission_id}/triage")
def triage_submission(
    submission_id: PositiveDatabaseId,
    payload: schemas.RecommendationTriage,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lock_progress_owner(db, current_user.id)
    entry = db.query(models.RecommendationSubmission).join(models.RecommendationRequest).filter(
        models.RecommendationSubmission.id == submission_id,
        models.RecommendationRequest.owner_id == current_user.id,
    ).with_for_update().first()
    if not entry:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    if entry.status == "accepted":
        raise HTTPException(status_code=409, detail="That recommendation is already in your library")

    if payload.action in {"save", "dismiss"}:
        entry.status = "saved" if payload.action == "save" else "dismissed"
        db.commit()
        return {"status": entry.status, "library_changed": False}

    item = _library_item(db, current_user.id, entry.category, entry.title)
    created = item is None
    if item is None:
        item = _new_library_item(current_user.id, entry.category, entry.title, entry)
        db.add(item)
        db.flush()

    queued = False
    if payload.action == "next-up":
        _, _, completion_field = CATEGORIES[entry.category]
        if not bool(getattr(item, completion_field)):
            existing_queue = db.query(models.NextUpItem).filter(
                models.NextUpItem.user_id == current_user.id,
                models.NextUpItem.category == entry.category,
                models.NextUpItem.item_id == item.id,
            ).first()
            if not existing_queue:
                highest = db.query(func.max(models.NextUpItem.position)).filter(
                    models.NextUpItem.user_id == current_user.id,
                ).scalar()
                db.add(models.NextUpItem(
                    user_id=current_user.id,
                    category=entry.category,
                    item_id=item.id,
                    position=(highest if highest is not None else -1) + 1,
                ))
                queued = True

    entry.status = "accepted"
    entry.accepted_item_id = item.id
    _tell_recommender(db, current_user, entry, created=created, queued=queued)
    result = {
        "status": entry.status,
        "library_changed": created,
        "item_id": item.id,
        "queued": queued,
    }
    db.commit()
    return result


@router.get("/public/{token}")
def get_public_request(token: str, db: Session = Depends(get_db)):
    return _public_postcard(_get_by_token(db, token))


@router.post("/public/{token}", status_code=status.HTTP_201_CREATED)
def submit_public_recommendation(
    token: str,
    payload: schemas.RecommendationSubmissionCreate,
    request: Request,
    db: Session = Depends(get_db),
    sender: Optional[models.User] = Depends(get_optional_current_user),
):
    # A filled invisible field indicates a basic form bot. Respond generically so
    # the trap cannot be tuned, while storing nothing and notifying nobody.
    if payload.website:
        return {"message": "Thanks — your recommendation was received."}
    postcard = _get_by_token(db, token, lock=True)
    _require_open(postcard)
    if not address_allowed(postcard.id, client_address(request)):
        raise HTTPException(status_code=429, detail="That's plenty of picks from here for today. Thank you!")
    picked = {
        "year": payload.year,
        "creator": payload.creator,
        "image": payload.image if _image_ok(payload.image) else None,
    }
    # A member sending a pick through someone's link hears later if it was taken (see _tell_recommender).
    sender_id = sender.id if sender is not None and sender.id != postcard.owner_id else None
    entry = _add_submission(
        db, postcard, payload.guest_name, payload.category, payload.title, payload.reason,
        recommender_user_id=sender_id, picked=picked,
    )
    if postcard.standing:
        funnel.record("recommend_sent_guest", request)
    remaining = _public_postcard(postcard)
    return {"message": "Thanks — your recommendation was delivered.", "id": entry.id,
            "remaining": remaining["remaining"], "state": remaining["state"]}
