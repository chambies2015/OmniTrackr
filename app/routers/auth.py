"""
Authentication endpoints for the OmniTrackr API.
"""
import asyncio
import hmac
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import crud, schemas, models, auth, email as email_utils, return_prompt as return_prompt_tokens
from ..dependencies import get_db
from .. import app_browsers, continue_page, funnel, google_signin, passkeys, start_flow, two_factor, visits
from ..signup_rules import email_problem, email_taken, username_problem, username_taken

router = APIRouter(prefix="/auth", tags=["auth"])




@router.post("/register", response_model=schemas.User, status_code=status.HTTP_201_CREATED)
async def register(
    user: schemas.UserCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db)
):
    """Register a new user and send verification email."""
    funnel.record("signup_submitted", request)
    user.email = user.email.strip()

    problem = username_problem(user.username)
    if problem:
        funnel.record("signup_rejected_username_invalid", request)
        raise HTTPException(status_code=400, detail=problem)

    problem = email_problem(user.email)
    if problem:
        funnel.record("signup_rejected_email_invalid", request)
        raise HTTPException(status_code=400, detail=problem)

    is_valid, error_msg = auth.validate_password_strength(user.password, user.username, user.email)
    if not is_valid:
        funnel.record("signup_rejected_password", request)
        raise HTTPException(status_code=400, detail=error_msg)
    
    if email_taken(db, user.email):
        waiting = _waiting_for_confirmation(db, user.email)
        if waiting is not None:
            # Someone who signed up earlier and never confirmed: the card offers a new
            # code for that account instead of a dead end ("already registered").
            funnel.record("signup_rejected_email_pending", request)
            return JSONResponse(status_code=400, content={
                "detail": "This email is already registered and waiting to be confirmed. We can send you a new code.",
                "unverified": True, "email": waiting.email,
            })
        funnel.record("signup_rejected_email_taken", request)
        raise HTTPException(status_code=400, detail="Email already registered. Log in, or reset your password if you forgot it.")
    if username_taken(db, user.username):
        funnel.record("signup_rejected_username_taken", request)
        raise HTTPException(status_code=400, detail="Username already taken. Try adding a number or a word.")
    
    verification_token = email_utils.generate_verification_token(user.email)
    
    hashed_password = auth.get_password_hash(user.password)
    db_user = crud.create_user(db, user, hashed_password, verification_token)
    funnel.record("signup_created", request)
    if user.invite:
        try:
            from .. import friend_invites
            friend_invites.record_signup(db, user.invite, db_user)
        except Exception as e:  # An invite never blocks sign-up.
            db.rollback()
            print(f"Failed to record friend invite: {e}")
    if user.weekly_email:
        # The box on the sign-up form. Nothing is sent until the address is verified
        # (the weekly sender skips unverified accounts), so this only records the choice.
        try:
            from .. import digest
            digest.subscribe(db, db_user.id, source="signup")
        except Exception as e:
            db.rollback()
            print(f"Failed to turn on the weekly email at sign-up: {e}")
    
    delivery = await _send_signup_email(user.email, user.username, verification_token, request)

    auth.set_pending_signup_cookie(response, db_user.id)
    # The "check your inbox" step says so when the email didn't go, instead of waiting for nothing.
    # "sending" means the mail server was slow and the email is still on its way.
    response.headers["X-Verification-Email"] = delivery
    return db_user


# How long Create waits for the mail server before the card moves on to the code step.
# The send keeps going after that; it used to hold the button for up to 30 seconds.
SIGNUP_EMAIL_WAIT_SECONDS = 8.0
SIGNUP_EMAIL_QUICK_SECONDS = 3.0
_unfinished_sends: set = set()  # Keeps a reference so a slow send isn't garbage collected.


def _slow_send_finished(task: asyncio.Task) -> None:
    _unfinished_sends.discard(task)
    failed = task.cancelled() or task.exception() is not None or not task.result()
    if failed:
        print("Failed to send verification email.")
        funnel.record("signup_email_failed")


async def _send_signup_email(address: str, username: str, token: str, request: Request) -> str:
    """Send the code email and say how it went: "sent", "failed" or "sending" (still going).

    Each send is counted by how long the mail server took (Site stats, "Sending the
    code email"), so a slow or failing mail setup shows up next to the sign-ups it costs.
    """
    started = time.monotonic()
    send = asyncio.ensure_future(email_utils.send_verification_email(address, username, token))
    try:
        sent = await asyncio.wait_for(asyncio.shield(send), timeout=SIGNUP_EMAIL_WAIT_SECONDS)
    except asyncio.TimeoutError:
        funnel.record("signup_email_slow", request)
        _unfinished_sends.add(send)
        send.add_done_callback(_slow_send_finished)
        return "sending"
    except Exception:
        print("Failed to send verification email.")
        sent = False
    if not sent:
        funnel.record("signup_email_failed", request)
        return "failed"
    quick = time.monotonic() - started < SIGNUP_EMAIL_QUICK_SECONDS
    funnel.record("signup_email_quick" if quick else "signup_email_wait", request)
    return "sent"


@router.post("/login", response_model=schemas.Token)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    request: Request = None,
    db: Session = Depends(get_db)
):
    """Login to get access token. Users can log in using either their username or email."""
    
    user = crud.get_user_by_username_or_email(db, form_data.username)
    # SQLAlchemy DateTime columns are stored without timezone information. Keep
    # lockout comparisons in naive UTC so a value survives a database round trip
    # without causing an aware-vs-naive TypeError on the next login attempt.
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    
    password_valid = bool(user and auth.verify_password(form_data.password, user.hashed_password))

    if user and user.locked_until and user.locked_until > now_utc and not password_valid:
        remaining_minutes = max(1, int((user.locked_until - now_utc).total_seconds() / 60) + 1)
        raise HTTPException(
            status_code=423,
            detail=f"Account is locked due to too many failed login attempts. Try again in {remaining_minutes} minutes.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    if user and user.locked_until and user.locked_until <= now_utc:
        user.locked_until = None
        user.failed_login_attempts = 0
        db.commit()
    
    if not password_valid:
        client_ip = request.client.host if request.client else "unknown"
        if user:
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= 5:
                user.locked_until = now_utc + timedelta(minutes=15)
                print(f"SECURITY: Account locked - Username: {form_data.username}, IP: {client_ip}, Failed attempts: {user.failed_login_attempts}")
            else:
                print(f"SECURITY: Failed login attempt - Username: {form_data.username}, IP: {client_ip}, Attempts: {user.failed_login_attempts}")
            db.commit()
        else:
            print(f"SECURITY: Failed login attempt - Username: {form_data.username} (not found), IP: {client_ip}")
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    needs_code = two_factor.code_needed(db, request, user)
    if needs_code:
        # Wrong codes count toward the same lockout, so a right password must not wipe them.
        if user.locked_until and user.locked_until > now_utc:
            remaining_minutes = max(1, int((user.locked_until - now_utc).total_seconds() / 60) + 1)
            raise HTTPException(status_code=423, detail=f"Too many wrong codes. Try again in {remaining_minutes} minutes.")
    else:
        user.failed_login_attempts = 0
        user.locked_until = None
        db.commit()
    
    if not user.is_active:
        if user.deactivated_at:
            days_since_deactivation = (datetime.now(timezone.utc) - user.deactivated_at.replace(tzinfo=timezone.utc)).days
            if days_since_deactivation > 90:
                raise HTTPException(
                    status_code=403,
                    detail="The 90-day self-service reactivation window has ended. Contact support if you need account assistance.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            else:
                # Account is deactivated but within 90-day window. The card shows a
                # "Reactivate account" button next to this message, so name it (the old
                # text told members to "use the reactivate endpoint").
                days_left = max(1, 90 - days_since_deactivation)
                raise HTTPException(
                    status_code=403,
                    detail=(f"This account is deactivated. Press Reactivate account to bring it back "
                            f"(you have {days_left} {'day' if days_left == 1 else 'days'} left)."),
                    headers={"WWW-Authenticate": "Bearer"},
                )
        else:
            raise HTTPException(
                status_code=403,
                detail="Account is deactivated. Please reactivate your account.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    
    if not user.is_verified:
        funnel.record("login_blocked_unverified", request)
        # The password was right, so this is the account's owner: say which address to
        # look in, let the card take the emailed code, and mark this browser like the one
        # that signed up so the link opened here signs in too.
        blocked = JSONResponse(
            status_code=403,
            content={"detail": "Please verify your email address before logging in. Check your inbox for the verification link.",
                     "unverified": True, "email": user.email},
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        )
        auth.set_pending_signup_cookie(blocked, user.id)
        return blocked

    if needs_code:
        # The password was right; the session waits for the authenticator code.
        response = JSONResponse(
            content={"two_factor_required": True},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"},
        )
        two_factor.set_challenge_cookie(response, two_factor.new_challenge(user, "password"))
        return response

    return _finish_login(user, request, db, now_utc)


def _finish_login(user: models.User, request: Request, db: Session, now_utc: datetime, extra: dict | None = None):
    """Record the sign-in and hand out the session (after the password, and the code when one is needed)."""
    # Derive the optional return moment before replacing the previous successful
    # login timestamp. The context is returned to this browser only and is not
    # stored as a page/session history.
    previous_login_at = user.last_login_at
    if user.last_seen_on is not None:
        # A visit on a still-open session counts as being here too.
        seen_at = datetime.combine(user.last_seen_on, datetime.min.time())
        if previous_login_at is None or seen_at > previous_login_at:
            previous_login_at = seen_at
    funnel.record_first_login(user, request)
    first_visit = start_flow.wants_start(user)
    days_away = None
    if previous_login_at:
        days_away = max(0, (now_utc - previous_login_at).days)
    return_prompt = schemas.ReturnPromptContext(
        eligible=days_away is not None and days_away >= 3,
        days_away=min(days_away, 90) if days_away is not None and days_away >= 3 else None,
        engagement_token=(
            return_prompt_tokens.create_return_prompt_token(min(days_away, 90), user.id)
            if days_away is not None and days_away >= 3
            else None
        ),
    )

    # Keep one minimal first-party return signal for aggregate product health.
    # No page history, media titles, searches, or session-by-session event log is stored.
    user.last_login_at = now_utc
    user.login_count = (user.login_count or 0) + 1
    visits.mark_login(user, now_utc)
    db.commit()
    
    access_token = auth.create_user_access_token(user)
    token_response = schemas.Token(
        access_token=access_token,
        token_type="bearer",
        user=user,
        return_prompt=return_prompt,
    )
    response = JSONResponse(
        content={**jsonable_encoder(token_response), **(extra or {})},
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )
    auth.set_auth_cookie(response, access_token)
    if request is not None and auth.PENDING_SIGNUP_COOKIE in request.cookies:
        auth.clear_pending_signup_cookie(response)  # Signed in: no sign-up waits here any more.
    if first_visit:
        start_flow.set_cookie(response, auth.ENVIRONMENT == "production")
    return response


@router.post("/login/two-factor", response_model=schemas.Token)
def login_two_factor(payload: schemas.TwoFactorLogin, request: Request, db: Session = Depends(get_db)):
    """Second sign-in step: the code from the authenticator app, or a recovery code."""
    challenge = two_factor.read_challenge(request.cookies.get(two_factor.CHALLENGE_COOKIE))
    expired = HTTPException(status_code=401, detail="That sign-in timed out. Log in again to get a new code prompt.")
    if challenge is None:
        raise expired
    user = crud.get_user_by_id_auth(db, challenge["uid"])
    if (user is None or not user.is_active or not user.is_verified
            or not secrets.compare_digest(challenge["pv"], auth.password_fingerprint(user.hashed_password))):
        raise expired
    row = two_factor.enabled_for(db, user)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if row is None:
        # Two-factor was switched off after the password step; the password was already checked.
        return _finish_login(user, request, db, now_utc)

    if user.locked_until and user.locked_until > now_utc:
        remaining_minutes = max(1, int((user.locked_until - now_utc).total_seconds() / 60) + 1)
        raise HTTPException(status_code=423, detail=f"Too many wrong codes. Try again in {remaining_minutes} minutes.")

    used = two_factor.check_code(db, row, payload.code)
    if used is None:
        # Wrong codes share the password lockout: five in a row pauses sign-in for 15 minutes.
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= 5:
            user.locked_until = now_utc + timedelta(minutes=15)
        db.commit()
        client_ip = request.client.host if request.client else "unknown"
        print(f"SECURITY: Wrong two-factor code - User id: {user.id}, IP: {client_ip}, Attempts: {user.failed_login_attempts}")
        raise HTTPException(status_code=401, detail="That code didn't work. Codes change every 30 seconds, so try the newest one.")

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    extra = {"recovery_codes_left": two_factor.recovery_codes_left(row)} if used == "recovery" else None
    response = _finish_login(user, request, db, now_utc, extra)
    if payload.remember_device:
        two_factor.set_device_cookie(response, user, row)
    two_factor.clear_challenge_cookie(response)
    return response


# ---------------------------------------------------------------- passkeys

PASSKEY_NO_STORE = {"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"}


@router.post("/passkey/options")
def passkey_login_options(request: Request):
    """A fresh challenge for navigator.credentials.get(); the browser picks the passkey."""
    challenge = passkeys.new_challenge()
    response = JSONResponse(passkeys.login_options(challenge, passkeys.rp_id(request)), headers=PASSKEY_NO_STORE)
    passkeys.set_challenge_cookie(response, passkeys.challenge_cookie_value("get", challenge), passkeys.LOGIN_COOKIE_PATH)
    return response


@router.post("/passkey/login", response_model=schemas.Token)
def passkey_login(payload: schemas.PasskeyCredential, request: Request, db: Session = Depends(get_db)):
    """Sign in with a passkey. It was made with a fingerprint, face or PIN, so no code step follows."""
    challenge = passkeys.read_challenge(request.cookies.get(passkeys.CHALLENGE_COOKIE), "get")
    if challenge is None:
        raise HTTPException(status_code=401, detail="That passkey prompt timed out. Try again.")
    client_ip = request.client.host if request.client else "unknown"
    credential_id = passkeys.canonical_credential_id(payload.id)
    row = passkeys.find_by_credential_id(db, credential_id) if credential_id else None
    if row is None:
        print(f"SECURITY: Unknown passkey offered - IP: {client_ip}")
        raise HTTPException(status_code=401, detail="We don't know that passkey. It may have been removed from the account. Log in with your password, then add it again in Settings.")
    user = crud.get_user_by_id_auth(db, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="We don't know that passkey. Log in with your password instead.")
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.locked_until and user.locked_until > now_utc:
        remaining_minutes = max(1, int((user.locked_until - now_utc).total_seconds() / 60) + 1)
        raise HTTPException(status_code=423, detail=f"Account is locked due to too many failed login attempts. Try again in {remaining_minutes} minutes.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated. Log in with your password to reactivate it.")
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Please verify your email address before logging in. Check your inbox for the verification link.")
    try:
        result = passkeys.verify_assertion(row, payload.model_dump(), challenge,
                                           passkeys.rp_id(request), passkeys.expected_origins(request))
    except passkeys.PasskeyError as problem:
        print(f"SECURITY: Passkey sign-in refused - User id: {user.id}, IP: {client_ip}, Reason: {problem}")
        raise HTTPException(status_code=401, detail=str(problem))

    if not passkeys.consume_challenge(db, challenge):
        raise HTTPException(status_code=401, detail="That passkey prompt expired. Try again.")
    table = models.UserPasskey
    updated = db.query(table).filter(table.id == row.id, table.sign_count == row.sign_count).update(
        {table.sign_count: result["sign_count"], table.backed_up: result["backed_up"],
         table.backup_eligible: result["backup_eligible"], table.last_used_at: now_utc},
        synchronize_session=False,
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=401, detail="That passkey prompt expired. Try again.")
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    response = _finish_login(user, request, db, now_utc, {"signed_in_with": "passkey"})
    passkeys.clear_challenge_cookie(response, passkeys.LOGIN_COOKIE_PATH)
    return response


@router.post("/logout", response_model=dict)
async def logout():
    """Clear the HttpOnly authentication cookie."""
    response = JSONResponse(
        content={"message": "Logged out successfully"},
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )
    auth.clear_auth_cookie(response)
    return response


def _sign_in_after_verification(request: Request, user: models.User, db: Session, message: str):
    """Open the new account in the browser that created it (see auth.PENDING_SIGNUP_COOKIE)."""
    pending = auth.pending_signup_user_id(request.cookies.get(auth.PENDING_SIGNUP_COOKIE)) if request else None
    if pending != user.id or not user.is_active:
        # A different browser (often the mail app's): log in as usual, with the email filled in.
        funnel.record("email_link_other_browser", request)
        return {"message": message, "signed_in": False, "login_hint": user.email}
    funnel.record("email_confirmed_link", request)
    return _open_new_session(request, user, db, message)


def _open_new_session(request: Request, user: models.User, db: Session, message: str):
    """Sign a just-confirmed account in on this browser (after the link or the code)."""
    funnel.record_first_login(user, request)
    first_visit = start_flow.wants_start(user)
    user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
    user.login_count = (user.login_count or 0) + 1
    visits.mark_login(user, user.last_login_at)
    db.commit()
    db.refresh(user)
    response = JSONResponse(
        content={"message": message, "signed_in": True,
                 "user": jsonable_encoder(schemas.User.model_validate(user))},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"},
    )
    auth.set_auth_cookie(response, auth.create_user_access_token(user))
    auth.clear_pending_signup_cookie(response)
    if first_visit:
        start_flow.set_cookie(response, auth.ENVIRONMENT == "production")
    return response


def _confirm_account(db: Session, user: models.User) -> None:
    """Mark a new account's email as confirmed, by the emailed link or code."""
    funnel.record("email_verified")
    user.is_verified = True
    user.verification_token = None
    db.commit()
    db.refresh(user)
    try:
        from .. import friend_invites
        friend_invites.complete_signup(db, user)
    except Exception as e:  # Friendship from an invite is a bonus; verification already succeeded.
        db.rollback()
        print(f"Failed to complete friend invite: {e}")
    from .. import supporters
    supporters.link_after_verification(db, user)  # Ko-fi payments made before the account existed


def _waiting_for_confirmation(db: Session, email: str) -> models.User | None:
    """The account this address signed up with that still waits for its email to be confirmed."""
    user = crud.get_user_by_email(db, (email or "").strip())
    if (user is None or user.is_verified or not user.is_active or not user.verification_token
            or user.verification_token.startswith("email_change:")):
        return None
    return user


# Wrong codes an account may see before the code stops working (the link in the email
# still does). Ten guesses at a 6-digit code succeed one time in 100,000.
SIGNUP_CODE_MAX_FAILURES = 10
CODE_DIDNT_WORK = "That code didn't work. Check the newest email from us, or send a new one."


def _spend_code_attempt(db: Session, user_id: int) -> bool:
    """Use up one of the account's code tries before the code is compared; False when none are left.

    One conditional UPDATE, so requests sent at the same moment can't all read "9 tries
    used" and each write 10: the database lets exactly SIGNUP_CODE_MAX_FAILURES through
    (Nov 18 2026 sweep). A right code gives its try back.
    """
    table = models.SignupCodeAttempt
    for _ in range(2):
        spent = (db.query(table).filter(table.user_id == user_id, table.failures < SIGNUP_CODE_MAX_FAILURES)
                 .update({table.failures: table.failures + 1}, synchronize_session=False))
        if spent:
            db.commit()
            return True
        if db.query(table.id).filter(table.user_id == user_id).first() is not None:
            db.rollback()
            return False
        try:
            db.add(table(user_id=user_id, failures=1))
            db.commit()
            return True
        except IntegrityError:
            db.rollback()  # Another request made the row first: spend from that one.
    return False


@router.post("/verify-code")
def verify_code(payload: schemas.SignupCode, request: Request, db: Session = Depends(get_db)):
    """Confirm a new account with the 6-digit code from its email, and sign in on this browser.

    The code proves the address the same way the link does, and like the link it only
    opens the account on a browser that showed it owns it: the one that signed up, or
    one where the right password was typed (login marks it). Anywhere else the account
    is confirmed and the card asks to log in. Otherwise someone who signed up with
    another person's address could wait for that person to type the code into "sign up
    again", and then log in with the password they chose (Nov 18 2026 sweep).
    """
    code = "".join(ch for ch in payload.code if ch.isdigit())
    if len(code) != 6:
        raise HTTPException(status_code=400, detail="Enter the 6-digit code from the email.")
    user = _waiting_for_confirmation(db, payload.email)
    if user is None:
        funnel.record("signup_code_wrong", request)
        raise HTTPException(status_code=400, detail=CODE_DIDNT_WORK)
    user_id, token = user.id, user.verification_token
    if not _spend_code_attempt(db, user_id):
        funnel.record("signup_code_wrong", request)
        raise HTTPException(status_code=429, detail="Too many wrong codes. Open the link in the email to confirm instead.")
    table = models.SignupCodeAttempt
    if not hmac.compare_digest(code, email_utils.signup_code(token)):
        funnel.record("signup_code_wrong", request)
        db.query(table).filter(table.user_id == user_id).update(
            {table.last_failed_at: datetime.now(timezone.utc).replace(tzinfo=None)}, synchronize_session=False)
        db.commit()
        raise HTTPException(status_code=400, detail=CODE_DIDNT_WORK)
    # The right code: give the try back, so the count stays the number of wrong ones.
    db.query(table).filter(table.user_id == user_id, table.failures > 0).update(
        {table.failures: table.failures - 1}, synchronize_session=False)
    db.commit()
    user = db.get(models.User, user_id)
    if user is None or user.is_verified or not user.is_active or user.verification_token != token:
        raise HTTPException(status_code=400, detail=CODE_DIDNT_WORK)  # Changed while we checked.
    try:
        email_utils.verify_token(token, max_age=email_utils.VERIFICATION_MAX_AGE)
    except Exception:
        funnel.record("signup_code_wrong", request)
        raise HTTPException(status_code=400, detail="That code has expired. Send a new one and use the newest email.")

    _confirm_account(db, user)
    funnel.record("email_confirmed_code", request)
    message = "Your email is confirmed."
    pending = auth.pending_signup_user_id(request.cookies.get(auth.PENDING_SIGNUP_COOKIE))
    if pending != user.id or two_factor.enabled_for(db, user) is not None:
        # Not the browser that signed up (or logged in): confirmed, and the card asks to log in.
        # Two-factor isn't reachable today (it needs a confirmed account), but never skip that step.
        return {"message": message, "signed_in": False, "login_hint": user.email}
    return _open_new_session(request, user, db, message)


@router.get("/pending-signup")
def pending_signup(request: Request, db: Session = Depends(get_db)):
    """The sign-up this browser started and hasn't confirmed, so the card can ask for the code again.

    People leave the "check your inbox" step to read the email. Coming back, a phone often
    reloads the tab, or they open the site in a new one, and the code box was gone: the
    homepage looked as if they had never signed up (Nov 23 2026). Only the browser holding
    the pending-signup cookie gets an answer (it signed up, or typed the right password),
    and the answer is the address that browser already used.
    """
    headers = {"Cache-Control": "no-store"}
    user_id = auth.pending_signup_user_id(request.cookies.get(auth.PENDING_SIGNUP_COOKIE))
    user = db.get(models.User, user_id) if user_id else None
    if user is not None and user.is_active and not user.is_verified:
        waiting = _waiting_for_confirmation(db, user.email)
        if waiting is not None and waiting.id == user.id:
            return JSONResponse({"waiting": True, "email": user.email}, headers=headers)
    if user is not None and user.is_active and user.is_verified:
        # Confirmed since, usually with the link in the mail app's own browser: log in here.
        answer = JSONResponse({"waiting": False, "confirmed": True, "login_hint": user.email}, headers=headers)
    else:
        answer = JSONResponse({"waiting": False}, headers=headers)
    auth.clear_pending_signup_cookie(answer)
    return answer


@router.get("/verify-email")
def verify_email(token: str, background_tasks: BackgroundTasks, request: Request = None, db: Session = Depends(get_db)):
    """Verify user email with token (handles both initial verification and email change)."""
    # First, try regular email verification (most common case)
    try:
        email = email_utils.verify_token(token, max_age=email_utils.VERIFICATION_MAX_AGE)
        user = crud.get_user_by_email(db, email)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        if user.is_verified:
            return {"message": "Email already verified"}
        
        if not user.verification_token or not secrets.compare_digest(user.verification_token, token):
            raise HTTPException(status_code=400, detail="This verification link was replaced. Request a new verification email.")

        _confirm_account(db, user)
        return _sign_in_after_verification(request, user, db, "Email verified successfully! You can now use all features.")
    except HTTPException:
        raise
    except Exception:
        # Not a regular email verification token, try email change token
        try:
            old_email, new_email = email_utils.verify_email_change_token(token, max_age=3600)
            user = crud.get_user_by_email(db, old_email)
            if not user:
                raise HTTPException(status_code=404, detail="User not found")
            
            # Verify old_email matches the user's current email
            if user.email != old_email:
                raise HTTPException(status_code=400, detail="Email change token does not match current email")
            
            if not user.verification_token or not user.verification_token.startswith("email_change:"):
                raise HTTPException(status_code=400, detail="No pending email change found")
            
            parts = user.verification_token.split(":", 2)
            if len(parts) != 3:
                raise HTTPException(status_code=400, detail="Invalid email change token format")
            
            stored_token = parts[1]
            stored_new_email = parts[2]
            
            if stored_new_email != new_email:
                raise HTTPException(status_code=400, detail="Email mismatch in token")
            
            from urllib.parse import unquote
            if stored_token != token:
                # Try URL-decoded version
                decoded_token = unquote(token)
                if stored_token != decoded_token:
                    raise HTTPException(status_code=400, detail="Invalid email change token")
            
            existing_user = crud.get_user_by_email(db, new_email)
            if existing_user and existing_user.id != user.id:
                raise HTTPException(status_code=400, detail="New email is already registered")
            
            user.email = new_email
            user.verification_token = None
            db.commit()
            db.refresh(user)
            # The old address hears about it, so a hijacked session can't move the account quietly.
            background_tasks.add_task(email_utils.send_security_notice_quietly, old_email, user.username,
                                      *email_utils.email_changed_notice(new_email))
            
            return {"message": "Email changed successfully! Your new email is now verified."}
        except HTTPException:
            raise
        except Exception:
            # Neither token type worked
            funnel.record("verification_link_expired")
            raise HTTPException(status_code=400, detail="This verification link has expired or was already used. Log in with your email to get a new one.")


@router.post("/resend-verification")
async def resend_verification_email(
    email: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """Resend verification email to user."""
    
    user = crud.get_user_by_email(db, email)
    
    reply = {"message": "If that email is registered and unverified, a verification email has been sent."}
    if not user or user.is_verified:
        return reply
    
    funnel.record("verification_resent", request)
    verification_token = email_utils.generate_verification_token(user.email)
    user.verification_token = verification_token
    db.commit()
    
    try:
        await email_utils.send_verification_email(user.email, user.username, verification_token)
    except Exception:
        print("Failed to resend verification email.")

    return reply


@router.post("/request-password-reset")
async def request_password_reset(
    email: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """Request a password reset email."""
    
    user = crud.get_user_by_email(db, email)
    if not user:
        return {"message": "If that email is registered, you will receive a password reset link."}
    
    # The account's own address, not the one as typed (capitals, spaces): the link goes
    # to the mailbox on file and the token names the account exactly.
    reset_token = email_utils.generate_reset_token(user.email)
    
    user.reset_token = auth.hash_token(reset_token)
    user.reset_token_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    db.commit()
    
    try:
        await email_utils.send_password_reset_email(user.email, user.username, reset_token)
    except Exception:
        print("Failed to send password reset email.")
    
    return {"message": "If that email is registered, you will receive a password reset link."}


@router.post("/reset-password")
def reset_password(payload: schemas.PasswordReset, request: Request, background_tasks: BackgroundTasks,
                   db: Session = Depends(get_db)):
    """Reset password with valid token."""
    token = payload.token
    new_password = payload.new_password
    # Only the emailed, signed token is a credential. The bcrypt value persisted
    # in the database is a verifier and must never be accepted as a bearer token.
    try:
        email = email_utils.verify_reset_token(token, max_age=3600)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user = crud.get_user_by_email(db, email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    
    if not user.reset_token_expires or user.reset_token_expires.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Reset token has expired")
    
    if not user.reset_token:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    
    if user.reset_token.startswith(("$2", "sha256$")):
        if not auth.verify_token_hash(token, user.reset_token):
            raise HTTPException(status_code=400, detail="Invalid reset token")
    else:
        if not secrets.compare_digest(user.reset_token, token):
            raise HTTPException(status_code=400, detail="Invalid reset token")
    
    is_valid, error_msg = auth.validate_password_strength(new_password, user.username, user.email)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)
    
    table = models.User
    updated = db.query(table).filter(
        table.id == user.id, table.email == user.email, table.reset_token == user.reset_token,
        table.reset_token_expires >= datetime.now(timezone.utc).replace(tzinfo=None),
    ).update({
        table.hashed_password: auth.get_password_hash(new_password), table.password_set: True,
        table.reset_token: None, table.reset_token_expires: None,
    }, synchronize_session=False)
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    db.commit()
    db.refresh(user)
    background_tasks.add_task(email_utils.send_security_notice_quietly, user.email, user.username,
                              *email_utils.PASSWORD_RESET_NOTICE)
    
    return {"message": "Password reset successfully! You can now login with your new password."}


@router.post("/reactivate", response_model=schemas.User)
def reactivate_account_public(
    reactivate: schemas.AccountReactivate,
    request: Request,
    db: Session = Depends(get_db)
):
    """Reactivate a deactivated account via public endpoint (within 90-day window)."""
    user = None
    if reactivate.username:
        # The same lookup as log-in, so the name that just got "this account is deactivated"
        # (any capitals, or the email) finds the account here too. An exact-case username
        # lookup sent "Dan" typed as "dan" to "Invalid credentials" (Nov 30 2026 sweep).
        user = crud.get_user_by_username_or_email(db, reactivate.username)
    elif reactivate.email:
        user = crud.get_user_by_email(db, reactivate.email)
    else:
        raise HTTPException(status_code=400, detail="Username or email is required")
    
    invalid = HTTPException(status_code=401, detail="Invalid credentials or account not found")
    if not user:
        raise invalid

    # Shares the login lockout, so this endpoint can't be used to keep guessing a password.
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.locked_until and user.locked_until > now_utc:
        raise invalid
    if not auth.verify_password(reactivate.password, user.hashed_password):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= 5:
            user.locked_until = now_utc + timedelta(minutes=15)
        db.commit()
        raise invalid
    # With two-factor on, wrong codes share this counter; only a right code clears it.
    if (user.failed_login_attempts or user.locked_until) and two_factor.enabled_for(db, user) is None:
        user.failed_login_attempts = 0
        user.locked_until = None
        db.commit()
    
    if user.is_active:
        raise HTTPException(status_code=400, detail="Account is already active")
    
    if not user.deactivated_at:
        raise HTTPException(status_code=400, detail="Account was not deactivated")
    
    try:
        reactivated_user = crud.reactivate_user(db, user.id)
        if reactivated_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        return reactivated_user
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))



# ---------------------------------------------------------------- Sign in with Google

def _google_redirect(location: str) -> RedirectResponse:
    response = RedirectResponse(location, status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _google_failure(code: str) -> RedirectResponse:
    response = _google_redirect(f"/?google_error={code}#landing-auth")
    response.delete_cookie(key=google_signin.STATE_COOKIE, path=google_signin.STATE_COOKIE_PATH,
                           samesite="lax", secure=auth.ENVIRONMENT == "production", httponly=True)
    return response


@router.get("/google/start", include_in_schema=False)
async def google_start(request: Request, invite: str | None = None, here: str | None = None):
    """Send the visitor to Google's account chooser (only when the owner configured it)."""
    if not google_signin.configured():
        return _google_failure("unavailable")
    if app_browsers.app_name(request.headers.get("user-agent", "")):
        # Google answers "403 disallowed_useragent" inside Instagram, TikTok and other apps'
        # browsers. /continue explains and hands the sign-up to Safari or Chrome instead.
        # "Try Google here anyway" (here=1) skips this in case the browser was misjudged.
        if here != "1":
            funnel.record("inapp_google_caught", request)
            came_from = continue_page.referer_path(request.headers.get("referer"), request.headers.get("host"))
            return _google_redirect(continue_page.url(google_signin.valid_invite(invite), came_from))
        funnel.record("inapp_google_anyway", request)
    if request.headers.get("sec-fetch-user") == "?1":
        # Only a click in a browser sends this; link checkers and scanners that
        # follow the button's URL don't, and used to make up most of this count.
        funnel.record("google_signin_started", request)
    state, cookie_value = google_signin.new_state(google_signin.valid_invite(invite),
                                                  google_signin.redirect_uri(request))
    response = _google_redirect(google_signin.authorize_url(state))
    response.set_cookie(
        key=google_signin.STATE_COOKIE,
        value=cookie_value,
        max_age=google_signin.STATE_MAX_AGE_SECONDS,
        httponly=True,
        secure=auth.ENVIRONMENT == "production",
        samesite="lax",
        path=google_signin.STATE_COOKIE_PATH,
    )
    return response


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    """Finish Sign in with Google: check the state, read Google's answer, then sign in."""
    if not google_signin.configured():
        return _google_failure("unavailable")
    try:
        saved = google_signin.read_state(request.cookies.get(google_signin.STATE_COOKIE))
        if not state or len(state) > 256 or not secrets.compare_digest(state, saved["state"]):
            raise google_signin.SignInError("expired")
        if error:
            raise google_signin.SignInError("cancelled" if error == "access_denied" else "failed")
        if not code or len(code) > 2048:
            raise google_signin.SignInError("failed")
        client = getattr(request.app.state, "external_api_client", None)
        id_token = await google_signin.exchange_code(code, client, saved["redirect_uri"])
        profile = google_signin.read_id_token(id_token, saved["nonce"])
        user, outcome = google_signin.find_or_create_user(db, profile)
    except google_signin.SignInError as problem:
        if problem.code != "cancelled":
            funnel.record("google_signin_failed", request)
        return _google_failure(problem.code)

    if outcome in ("created", "linked"):
        from .. import supporters
        supporters.link_after_verification(db, user)  # a Google account proves the email, so waiting Ko-fi payments link

    if outcome == "created":
        funnel.record("signup_created", request)
        funnel.record("google_account_created", request)
        if saved.get("invite"):
            try:
                from .. import friend_invites
                if friend_invites.record_signup(db, saved["invite"], user):
                    friend_invites.complete_signup(db, user)
            except Exception as e:  # An invite never blocks sign-up.
                db.rollback()
                print(f"Failed to record friend invite: {e}")
    elif outcome == "linked":
        funnel.record("google_account_linked", request)
        try:
            from .. import friend_invites
            friend_invites.complete_signup(db, user)  # Finishes an invite left waiting on verification.
        except Exception as e:
            db.rollback()
            print(f"Failed to complete friend invite: {e}")
    else:
        funnel.record("google_signin", request)

    if two_factor.code_needed(db, request, user):
        # Google vouched for the email; this account also wants its authenticator code.
        response = _google_redirect("/?two_factor=1#landing-auth")
        two_factor.set_challenge_cookie(response, two_factor.new_challenge(user, "google"))
        response.delete_cookie(key=google_signin.STATE_COOKIE, path=google_signin.STATE_COOKIE_PATH,
                               samesite="lax", secure=auth.ENVIRONMENT == "production", httponly=True)
        return response

    funnel.record_first_login(user, request)
    first_visit = start_flow.wants_start(user)
    user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
    user.login_count = (user.login_count or 0) + 1
    visits.mark_login(user, user.last_login_at)
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    db.refresh(user)

    target = "/?signed_in=google&new=1" if outcome == "created" else "/?signed_in=google"
    response = _google_redirect(target)
    auth.set_auth_cookie(response, auth.create_user_access_token(user))
    if first_visit:
        start_flow.set_cookie(response, auth.ENVIRONMENT == "production")
    response.delete_cookie(key=google_signin.STATE_COOKIE, path=google_signin.STATE_COOKIE_PATH,
                           samesite="lax", secure=auth.ENVIRONMENT == "production", httponly=True)
    return response
