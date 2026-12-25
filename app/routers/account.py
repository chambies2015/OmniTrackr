"""
Account management endpoints for the OmniTrackr API.
"""
import io
from fastapi.concurrency import run_in_threadpool
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

from .. import crud, schemas, models, auth, email as email_utils
from ..dependencies import get_db, get_current_user
from ..memory import picture_slot

router = APIRouter(prefix="/account", tags=["account"])

MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024
# Only the formats the signature check lets through, so Pillow never runs its TIFF,
# EPS or PDF decoders on an upload.
UPLOAD_FORMATS = ("JPEG", "PNG", "GIF", "WEBP")
MAX_IMAGE_PIXELS = 20_000_000


def _password_confirmed(user: models.User, password: str) -> bool:
    """The current password matches, or the account was made with Google and has none yet."""
    if not user.has_password:
        return True
    return bool(password) and auth.verify_password(password, user.hashed_password)


@router.get("/me", response_model=schemas.User)
async def get_current_account(current_user: models.User = Depends(get_current_user)):
    """Get current user's account information."""
    return current_user


@router.post("/visit", include_in_schema=False)
def record_visit(request: Request, response: Response, current_user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """Count today as a visit day; the first visit after 3+ days away offers the Welcome Back Deck.

    Also keeps a returning member signed in: a session cookie over a day old is renewed.
    """
    from .. import return_prompt, visits
    response.headers["Cache-Control"] = "private, no-store"
    auth.renew_auth_cookie(request, response, current_user)
    days_away = visits.record_visit(db, current_user)
    if days_away is None or days_away < visits.WELCOME_BACK_MIN_DAYS:
        return {"return_prompt": schemas.ReturnPromptContext().model_dump()}
    days_away = min(days_away, 90)
    return {"return_prompt": schemas.ReturnPromptContext(
        eligible=True, days_away=days_away,
        engagement_token=return_prompt.create_return_prompt_token(days_away, current_user.id),
    ).model_dump()}


@router.put("/username", response_model=schemas.User)
def change_username(
    username_change: schemas.UsernameChange,
    request: Request = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Change username (requires password confirmation)."""
    if not _password_confirmed(current_user, username_change.password):
        raise HTTPException(status_code=400, detail="Incorrect password")
    
    from ..signup_rules import username_problem, username_taken
    if username_change.new_username != current_user.username:
        from ..admin_access import is_site_admin
        problem = username_problem(
            username_change.new_username,
            current_privileged_username=current_user.username if is_site_admin(current_user) else "",
        )
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        # Capitals-only changes of your own name are fine; anyone else's name (in any case) is not.
        if username_taken(db, username_change.new_username, exclude_user_id=current_user.id):
            raise HTTPException(status_code=400, detail="Username already taken")
    
    try:
        user_update = schemas.UserUpdate(username=username_change.new_username)
        updated_user = crud.update_user(db, current_user.id, user_update)
        if updated_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        # Refresh the session so the member stays signed in under the new name.
        response = JSONResponse(
            content=jsonable_encoder(schemas.User.model_validate(updated_user)),
            headers={"Cache-Control": "no-store"},
        )
        auth.set_auth_cookie(response, auth.create_user_access_token(updated_user))
        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/email", response_model=dict)
async def change_email(
    email_change: schemas.EmailChange,
    request: Request = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Change email address (requires password + sends verification email to new address)."""
    if not _password_confirmed(current_user, email_change.password):
        raise HTTPException(status_code=400, detail="Incorrect password")
    
    from ..signup_rules import email_problem, email_taken
    problem = email_problem(email_change.new_email)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if email_taken(db, email_change.new_email, exclude_user_id=current_user.id):
        raise HTTPException(status_code=400, detail="Email already registered")
    
    email_change_token = email_utils.generate_email_change_token(current_user.email, email_change.new_email)
    
    current_user.verification_token = f"email_change:{email_change_token}:{email_change.new_email}"
    db.commit()
    
    try:
        await email_utils.send_email_change_verification_email(
            email_change.new_email,
            current_user.username,
            email_change_token
        )
    except Exception:
        print("Failed to send email change verification email.")
    
    return {
        "message": "Verification email sent to new address. Please verify your new email to complete the change."
    }


@router.put("/password", response_model=dict)
def change_password(
    password_change: schemas.PasswordChange,
    background_tasks: BackgroundTasks,
    request: Request = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Change password (requires current password)."""
    if not _password_confirmed(current_user, password_change.current_password):
        raise HTTPException(status_code=400, detail="Incorrect current password")
    
    is_valid, error_msg = auth.validate_password_strength(
        password_change.new_password, current_user.username, current_user.email)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)

    hashed_new_password = auth.get_password_hash(password_change.new_password)
    table = models.User
    changed = db.query(table).filter(
        table.id == current_user.id, table.hashed_password == current_user.hashed_password,
    ).update({
        table.hashed_password: hashed_new_password, table.password_set: True,
        table.reset_token: None, table.reset_token_expires: None,
    }, synchronize_session=False)
    if changed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Your password changed. Sign in again.")
    db.commit()
    db.refresh(current_user)

    # A heads-up to the account's email, in case someone else holds this session.
    background_tasks.add_task(email_utils.send_security_notice_quietly, current_user.email,
                              current_user.username, *email_utils.PASSWORD_CHANGED_NOTICE)
    # Other devices are signed out by the new password; keep this one signed in.
    response = JSONResponse(content={"message": "Password changed successfully"}, headers={"Cache-Control": "no-store"})
    auth.set_auth_cookie(response, auth.create_user_access_token(current_user))
    return response


@router.post("/sessions/sign-out-others", response_model=dict)
def sign_out_other_sessions(
    payload: schemas.SignOutOthers,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sign out every other browser, phone and installed app; this one stays signed in.

    For a lost phone, or a computer that wasn't yours. Changing the password does the
    same, but accounts made with Google have no password to change. It asks for the
    password (when there is one), so someone holding a copied cookie can't use it to
    sign the owner out of every device.
    """
    if not _password_confirmed(current_user, payload.password):
        raise HTTPException(status_code=400, detail="Incorrect password")
    from .. import two_factor
    # With two-factor on, a lost phone that was told to skip the code could sign straight back in
    # with a saved password or its Google session, so remembered browsers are forgotten too (Nov 28
    # 2026 sweep). This one included: the cookie that remembers it is only sent to /auth pages.
    second_step = two_factor.enabled_for(db, current_user)
    if second_step is not None:
        second_step.trusted_epoch = (second_step.trusted_epoch or 0) + 1
    auth.end_other_sessions(current_user)
    db.commit()
    db.refresh(current_user)
    message = "Every other browser and device is signed out. This one stays signed in."
    if second_step is not None:
        message += " Each browser, this one too, will ask for a two-factor code at its next log-in."
    if current_user.google_sub:
        # Continue with Google needs no password here, so a lost phone still signed in to Google can come back.
        message += " If a lost device is still signed in to your Google account, sign it out there as well."
    response = JSONResponse(content={"message": message}, headers={"Cache-Control": "no-store"})
    auth.set_auth_cookie(response, auth.create_user_access_token(current_user))
    return response


@router.put("/privacy", response_model=schemas.PrivacySettings)
def update_privacy_settings(
    privacy_update: schemas.PrivacySettingsUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Update user's privacy settings."""
    updated_user = crud.update_privacy_settings(db, current_user.id, privacy_update)
    
    if updated_user is None:
        raise HTTPException(status_code=404, detail="User not found")

    # Shared recaps are snapshots; rebuild them so a newly private category leaves the public link too.
    from .. import year_in_review
    for share in db.query(models.YearInReviewShare).filter_by(user_id=updated_user.id).all():
        year_in_review.save_share(db, updated_user, share.year)
    
    return crud.get_privacy_settings(db, current_user.id)


@router.get("/privacy", response_model=schemas.PrivacySettings)
def get_privacy_settings(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get user's current privacy settings."""
    privacy_settings = crud.get_privacy_settings(db, current_user.id)
    
    if privacy_settings is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    return privacy_settings


@router.put("/tab-visibility", response_model=schemas.TabVisibility)
def update_tab_visibility(
    tab_visibility_update: schemas.TabVisibilityUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Update user's tab visibility settings."""
    updated_user = crud.update_tab_visibility(db, current_user.id, tab_visibility_update)
    
    if updated_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    return crud.get_tab_visibility(db, current_user.id)


@router.get("/tab-visibility", response_model=schemas.TabVisibility)
def get_tab_visibility(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get user's current tab visibility settings."""
    tab_visibility = crud.get_tab_visibility(db, current_user.id)
    
    if tab_visibility is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    return tab_visibility


@router.post("/profile-picture", response_model=schemas.User)
async def upload_profile_picture(
    request: Request,
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Upload a profile picture with content validation and image processing."""
    allowed_types = ["image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp"]
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Allowed types: JPEG, PNG, GIF, WebP"
        )
    
    # Validate file size (max 5MB)
    file_content = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(file_content) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File size exceeds 5MB limit")
    
    # Content validation: Verify file is actually an image using magic bytes
    try:
        file_signature = file_content[:12]  # Read first 12 bytes
        detected_format = None
        
        if file_signature[:3] == b'\xff\xd8\xff':
            detected_format = 'jpeg'
        elif file_signature[:8] == b'\x89PNG\r\n\x1a\n':
            detected_format = 'png'
        elif file_signature[:6] in [b'GIF87a', b'GIF89a']:
            detected_format = 'gif'
        # Check WebP (RIFF...WEBP)
        elif file_signature[:4] == b'RIFF' and b'WEBP' in file_content[:20]:
            detected_format = 'webp'
        
        if not detected_format:
            raise HTTPException(
                status_code=400,
                detail="File is not a valid image. Content validation failed."
            )
    except Exception as e:
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(
            status_code=400,
            detail="Failed to validate image content. Please ensure the file is a valid image."
        )
    
    if not PIL_AVAILABLE:
        raise HTTPException(
            status_code=500,
            detail="Image processing is not available. Please install Pillow."
        )
    
    try:
        def encode() -> bytes:
            # Decoding and re-encoding take up to a second of CPU; keep it off the event loop.
            image = Image.open(io.BytesIO(file_content), formats=UPLOAD_FORMATS)
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=400, detail="Image dimensions are too large")
            image.verify()
            image = Image.open(io.BytesIO(file_content), formats=UPLOAD_FORMATS)
        
            # WebP supports transparency, so preserve RGBA if present
            if image.mode == 'RGBA':
                pass
            elif image.mode in ('LA', 'P'):
                image = image.convert('RGBA')
            elif image.mode == 'L':
                image = image.convert('RGB')
            elif image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGB')
        
            # Resize if image is too large (max 512x512 for profile pictures - optimized size)
            max_size = (512, 512)
            if image.size[0] > max_size[0] or image.size[1] > max_size[1]:
                image.thumbnail(max_size, Image.Resampling.LANCZOS)
        
        
            # Save optimized image to memory with adaptive quality
            max_target_size = 200 * 1024  # Target: 200KB max
            quality = 80
            image_data = None
        
            for attempt in range(3):  # Try up to 3 quality levels
                output = io.BytesIO()
            
                save_kwargs = {
                    'format': 'WEBP',
                    'quality': quality,
                    'method': 6,  # Best compression method (slower but smaller)
                    'lossless': False
                }
            
                # If image has transparency, ensure we preserve it
                image.save(output, **save_kwargs)
            
                image_data = output.getvalue()
            
                if len(image_data) <= max_target_size or attempt >= 2:
                    break
            
                quality = max(60, quality - 10)  # Don't go below 60
        
            # If still too large after optimization, use more aggressive compression
            if len(image_data) > 300 * 1024:  # Still over 300KB after quality 60
                output = io.BytesIO()
                image.save(output, format='WEBP', quality=40, method=6, lossless=False)
                image_data = output.getvalue()
        
            return image_data

        async with picture_slot():
            image_data = await run_in_threadpool(encode)
        mime_type = "image/webp"

        # Update database with image data, MIME type, and virtual URL
        profile_picture_url = f"/profile-pictures/{current_user.id}"
        updated_user = crud.update_profile_picture(
            db, 
            current_user.id, 
            profile_picture_url=profile_picture_url,
            profile_picture_data=image_data,
            profile_picture_mime_type=mime_type
        )
        
        if updated_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        
        return updated_user
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error processing image: {e}")
        raise HTTPException(
            status_code=400,
            detail="Failed to process image. Please choose a valid JPEG, PNG, GIF, or WebP file."
        )


@router.delete("/profile-picture", response_model=schemas.User)
def reset_profile_picture(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Reset/remove profile picture."""
    updated_user = crud.reset_profile_picture(db, current_user.id)
    
    if updated_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    return updated_user


@router.post("/deactivate", response_model=dict)
def deactivate_account(
    deactivate: schemas.AccountDeactivate,
    request: Request = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Deactivate account (soft delete, requires password confirmation)."""
    if not current_user.has_password:
        # Reactivating later needs a password, so an account made with Google chooses one first.
        raise HTTPException(status_code=400, detail="Set a password under Change Password first. You'll need it to reactivate your account later.")
    if not auth.verify_password(deactivate.password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect password")
    
    deactivated_user = crud.deactivate_user(db, current_user.id)
    if deactivated_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    
    response = JSONResponse(content={
        "message": "Account deactivated. You can reactivate within 90 days. After that, self-service reactivation is unavailable; contact support if you need deletion assistance."
    }, headers={"Cache-Control": "no-store"})
    auth.clear_auth_cookie(response)  # Signed out here too, even if the page never gets to log out.
    return response


@router.post("/reactivate", response_model=schemas.User)
def reactivate_account(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Reactivate a deactivated account (within 90-day window). Requires authentication."""
    if current_user.is_active:
        raise HTTPException(status_code=400, detail="Account is already active")
    
    try:
        reactivated_user = crud.reactivate_user(db, current_user.id)
        if reactivated_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        return reactivated_user
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

