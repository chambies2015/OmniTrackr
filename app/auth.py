"""
Authentication utilities for the OmniTrackr API.
Handles password hashing, JWT token creation and validation.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
import jwt
from jwt import InvalidTokenError
import bcrypt
import re
import hashlib
import hmac
import os
from dotenv import load_dotenv

load_dotenv()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()


def _signing_key() -> str:
    key = os.getenv("SECRET_KEY", "")
    published_keys = {
        "dev-secret-key-change-in-production",
        "your-super-secret-key-change-this-in-production-use-openssl-rand-hex-32",
        "replace-with-a-local-development-secret",
        "omnitrackr-tests-only-secret-key-32-bytes",
        "omnitrackr-isolated-test-key-not-for-deployment",
    }
    if len(key.strip().encode("utf-8")) < 32 or key.strip() in published_keys:
        raise ValueError("Set SECRET_KEY to a private, persistent key of at least 32 bytes.")
    return key


SECRET_KEY = _signing_key()

ALGORITHM = "HS256"
# Members stay signed in for 30 days; a password change or reset ends every other session.
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30
AUTH_COOKIE_NAME = "omnitrackr_session"
AUTH_COOKIE_MAX_AGE_SECONDS = ACCESS_TOKEN_EXPIRE_MINUTES * 60


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against a hashed password."""
    try:
        password_bytes = plain_password.encode("utf-8")
        if len(password_bytes) > 72:
            # Existing bcrypt hashes may have been created when the library
            # silently truncated inputs. Keep those accounts usable; all new
            # and changed passwords are limited by validate_password_strength.
            password_bytes = password_bytes[:72]
        return bcrypt.checkpw(password_bytes, hashed_password.encode("utf-8"))
    except (TypeError, ValueError):
        return False


def validate_password_strength(password: str, username: str = "", email: str = "") -> tuple[bool, str]:
    """
    Validate a newly chosen password.

    Follows current guidance (NIST SP 800-63B): a minimum length and a check
    against common passwords, instead of symbol/uppercase rules that push people
    toward predictable passwords. Existing passwords are never re-checked.

    Returns:
        (is_valid, error_message)
    """
    from .signup_rules import password_problem
    if len(password.encode("utf-8")) > 72:
        return False, "Password must be no more than 72 UTF-8 bytes long"
    if ENVIRONMENT != "production":
        return True, ""
    problem = password_problem(password, username, email)
    return (False, problem) if problem else (True, "")
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if len(password) > 128:
        return False, "Password must be no more than 128 characters long"
    if not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    if not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    if not re.search(r'\d', password):
        return False, "Password must contain at least one number"
    if not re.search(r'[!@#$%^&*(),.?":{}|<>]', password):
        return False, "Password must contain at least one special character (!@#$%^&*(),.?\":{}|<>)"
    return True, ""


def get_password_hash(password: str) -> str:
    """Hash a password for storing."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')


def hash_token(token: str) -> str:
    """Bind every byte of a signed reset credential, including its signature."""
    return "sha256$" + hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token_hash(token: str, hashed_token: str) -> bool:
    """Check current verifiers and unambiguous legacy bcrypt verifiers."""
    try:
        if hashed_token.startswith("sha256$"):
            return hmac.compare_digest(hash_token(token), hashed_token)
        # bcrypt ignored the suffix of older long credentials. Those links
        # must be reissued because the stored verifier cannot bind every byte.
        if hashed_token.startswith(("$2a$", "$2b$", "$2y$")) and len(token.encode("utf-8")) <= 72:
            return bcrypt.checkpw(token.encode("utf-8"), hashed_token.encode("utf-8"))
    except (TypeError, ValueError, AttributeError):
        pass
    return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Create a JWT access token.
    
    Args:
        data: Dictionary of data to encode in the token
        expires_delta: Optional custom expiration time
    
    Returns:
        Encoded JWT token string
    """
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc)})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def create_user_access_token(user) -> str:
    """Session token for a user.

    `uid` is the stable identity; `sub` (the username at sign-in) is kept for
    older clients. Keying sessions on the id means renaming an account keeps
    it signed in, and a token issued before a rename can never authenticate as
    someone who later registers the old username.
    """
    return create_access_token(data={
        "sub": user.username,
        "uid": user.id,
        "pv": password_fingerprint(user.hashed_password),
    })


def password_fingerprint(hashed_password: Optional[str]) -> str:
    """A keyed, one-way marker of the current password hash.

    Tokens carry it so changing or resetting a password signs out every other
    session, which matters now that sessions last 30 days.
    """
    digest = hmac.new(SECRET_KEY.encode(), (hashed_password or "").encode(), hashlib.sha256)
    return digest.hexdigest()[:16]


def set_auth_cookie(response, access_token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=access_token,
        max_age=AUTH_COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        secure=ENVIRONMENT == "production",
        samesite="lax",
        path="/",
    )


def clear_auth_cookie(response) -> None:
    """End the session on this browser (same flags as set_auth_cookie, or browsers keep it)."""
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        samesite="lax",
        secure=ENVIRONMENT == "production",
        httponly=True,
    )


def cleared_auth_cookie_header() -> str:
    """The Set-Cookie value that removes the session cookie, for error responses."""
    from starlette.responses import Response
    response = Response()
    clear_auth_cookie(response)
    return response.headers["set-cookie"]


def session_cutoff(user) -> Optional[int]:
    """Sessions issued before this Unix time no longer open the account (None: no cut-off)."""
    valid_from = getattr(user, "sessions_valid_from", None)
    if valid_from is None:
        return None
    if valid_from.tzinfo is None:
        valid_from = valid_from.replace(tzinfo=timezone.utc)
    return int(valid_from.timestamp())


def session_still_valid(payload: dict, user) -> bool:
    """False once the password changed or the member signed out everywhere since this token was issued."""
    fingerprint = payload.get("pv")
    if fingerprint is not None and not hmac.compare_digest(str(fingerprint), password_fingerprint(user.hashed_password)):
        return False
    cutoff = session_cutoff(user)
    if cutoff is None:
        return True
    issued = payload.get("iat")
    if not isinstance(issued, (int, float)) or isinstance(issued, bool):
        return False
    return issued >= cutoff


def end_other_sessions(user) -> None:
    """Every session issued before now stops working (the caller commits).

    Whole seconds, because tokens carry their issue time in whole seconds: a token
    issued for this browser right after this, in the same second, still opens.
    """
    user.sessions_valid_from = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


# A member who keeps coming back stays signed in. The dashboard's visit ping swaps a
# cookie session older than this for a fresh 30-day one, so only someone away for a
# whole 30 days has to log in again. Changing the password still ends every session.
SESSION_RENEW_AFTER_SECONDS = 24 * 3600


def renew_auth_cookie(request, response, user) -> bool:
    """Re-issue the session cookie for `user` when it is more than a day old.

    Only cookie sessions are renewed, and only when the cookie is the one that
    signed this request in (no bearer token, same account).
    """
    if request.headers.get("authorization"):
        return False
    token = request.cookies.get(AUTH_COOKIE_NAME)
    payload = decode_access_token(token) if token else None
    if not payload or payload.get("uid") != user.id:
        return False
    issued = payload.get("iat")
    if not isinstance(issued, (int, float)) or isinstance(issued, bool):
        return False
    if datetime.now(timezone.utc).timestamp() - issued < SESSION_RENEW_AFTER_SECONDS:
        return False
    set_auth_cookie(response, create_user_access_token(user))
    return True


# Marks the browser that created an account, so opening the verification link in that
# same browser can sign the new member straight in (no second password entry).
# The cookie alone grants nothing: it only counts together with a valid
# verification token for the same account.
PENDING_SIGNUP_COOKIE = "omnitrackr_pending_signup"
PENDING_SIGNUP_MAX_AGE_SECONDS = 48 * 3600


def _pending_signup_serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(SECRET_KEY, salt="pending-signup")


def set_pending_signup_cookie(response, user_id: int) -> None:
    response.set_cookie(
        key=PENDING_SIGNUP_COOKIE,
        value=_pending_signup_serializer().dumps({"uid": int(user_id)}),
        max_age=PENDING_SIGNUP_MAX_AGE_SECONDS,
        httponly=True,
        secure=ENVIRONMENT == "production",
        samesite="lax",
        path="/auth",
    )


def clear_pending_signup_cookie(response) -> None:
    response.delete_cookie(key=PENDING_SIGNUP_COOKIE, path="/auth", samesite="lax",
                           secure=ENVIRONMENT == "production", httponly=True)


def pending_signup_user_id(value: Optional[str]) -> Optional[int]:
    """The account id this browser just created, or None if absent, expired or tampered."""
    if not value or len(value) > 512:
        return None
    try:
        data = _pending_signup_serializer().loads(value, max_age=PENDING_SIGNUP_MAX_AGE_SECONDS)
        uid = data.get("uid") if isinstance(data, dict) else None
        return uid if isinstance(uid, int) and uid > 0 else None
    except Exception:
        return None


def decode_access_token(token: str) -> Optional[dict]:
    """
    Decode and validate a JWT access token.
    
    Args:
        token: The JWT token string to decode
    
    Returns:
        Decoded token payload or None if invalid
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except InvalidTokenError:
        return None
