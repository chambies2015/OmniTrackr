"""Members whose 30-day session ran out (Nov 28 2026).

The browser kept its signed-in hint, so every public page showed "My library", which
led to the guest homepage, which showed "My library" again with "Log in" hidden. The
guest homepage now checks the hint with the server and opens the log-in card, and the
dashboard's visit ping renews a session over a day old so active members stay signed in.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt

from app import auth, models, site_chrome

ROOT = Path(__file__).resolve().parents[1]
SITE_NAV = (ROOT / "app/static/site-nav.js").read_text(encoding="utf-8")
AUTH_JS = (ROOT / "app/static/auth.js").read_text(encoding="utf-8")


def member(db, name="regular"):
    user = models.User(username=name, email=f"{name}@example.com", hashed_password=auth.get_password_hash("pw-12345678"),
                       is_verified=True, is_active=True)
    db.add(user)
    db.commit()
    return user


def session_token(user, *, age, password_hash=None):
    issued = datetime.now(timezone.utc) - age
    claims = {"sub": user.username, "uid": user.id,
              "pv": auth.password_fingerprint(password_hash or user.hashed_password),
              "iat": issued, "exp": issued + timedelta(minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES)}
    return jwt.encode(claims, auth.SECRET_KEY, algorithm=auth.ALGORITHM)


def session_cookies(response):
    return [value for value in response.headers.get_list("set-cookie") if value.startswith(f"{auth.AUTH_COOKIE_NAME}=")]


def test_a_session_over_a_day_old_is_renewed_on_the_visit_ping(client, db_session):
    user = member(db_session)
    client.cookies.set(auth.AUTH_COOKIE_NAME, session_token(user, age=timedelta(days=20)))
    response = client.post("/account/visit")
    assert response.status_code == 200
    [cookie] = session_cookies(response)
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert f"Max-Age={auth.AUTH_COOKIE_MAX_AGE_SECONDS}" in cookie
    token = cookie.split(";", 1)[0].split("=", 1)[1]
    payload = auth.decode_access_token(token)
    assert payload["uid"] == user.id and payload["sub"] == user.username
    assert payload["pv"] == auth.password_fingerprint(user.hashed_password)
    now = datetime.now(timezone.utc).timestamp()
    assert now - payload["iat"] < 60
    assert payload["exp"] - now > 29 * 24 * 3600
    # The renewed cookie opens the dashboard.
    client.cookies.set(auth.AUTH_COOKIE_NAME, token)
    assert 'data-public-shell="true"' not in client.get("/").text


def test_a_session_from_today_is_left_alone(client, db_session):
    user = member(db_session)
    client.cookies.set(auth.AUTH_COOKIE_NAME, session_token(user, age=timedelta(hours=3)))
    response = client.post("/account/visit")
    assert response.status_code == 200
    assert session_cookies(response) == []


def test_bearer_sessions_are_not_turned_into_cookies(client, db_session):
    user = member(db_session)
    token = session_token(user, age=timedelta(days=20))
    response = client.post("/account/visit", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert session_cookies(response) == []


def test_ended_sessions_are_not_renewed(client, db_session):
    user = member(db_session)
    # Past 30 days.
    # (Since Nov 28 2026 a cookie that can never sign in again is removed, which is not a renewal.)
    cleared = [f'{auth.AUTH_COOKIE_NAME}=""; expires=']
    client.cookies.set(auth.AUTH_COOKIE_NAME, session_token(user, age=timedelta(days=31)))
    response = client.post("/account/visit")
    assert response.status_code == 401 and [c[:len(cleared[0])] for c in session_cookies(response)] == cleared
    # Signed in before a password change.
    client.cookies.set(auth.AUTH_COOKIE_NAME, session_token(user, age=timedelta(days=5), password_hash="old-hash"))
    response = client.post("/account/visit")
    assert response.status_code == 401 and session_cookies(response) == []
    # A closed account.
    user.is_active = False
    db_session.commit()
    client.cookies.set(auth.AUTH_COOKIE_NAME, session_token(user, age=timedelta(days=5)))
    response = client.post("/account/visit")
    assert response.status_code == 401 and [c[:len(cleared[0])] for c in session_cookies(response)] == cleared


def test_renewal_needs_the_cookie_that_signed_the_request_in(db_session):
    user = member(db_session)
    other = member(db_session, "other")

    class Request:
        def __init__(self, cookie, authorization=None):
            self.cookies = {auth.AUTH_COOKIE_NAME: cookie} if cookie else {}
            self.headers = {"authorization": authorization} if authorization else {}

    class Response:
        def __init__(self):
            self.cookies = []

        def set_cookie(self, **kwargs):
            self.cookies.append(kwargs)

    old = session_token(user, age=timedelta(days=3))
    for request in (Request(None), Request("not-a-token"), Request(session_token(other, age=timedelta(days=3))),
                    Request(old, authorization=f"Bearer {old}")):
        response = Response()
        assert auth.renew_auth_cookie(request, response, user) is False
        assert response.cookies == []
    response = Response()
    assert auth.renew_auth_cookie(Request(old), response, user) is True
    assert response.cookies[0]["key"] == auth.AUTH_COOKIE_NAME and response.cookies[0]["httponly"] is True


def test_guest_homepage_loads_the_new_header_and_sign_in_scripts(client):
    page = client.get("/").text
    assert 'data-public-shell="true"' in page
    assert f"/static/site-nav.js?v={site_chrome.SITE_NAV_JS_VERSION}" in page
    assert site_chrome.SITE_NAV_JS_VERSION >= "20261128-signed-out-1"
    assert "/auth.js?v=20261128-sweep-sessions-1" in page


def test_header_leaves_the_guest_homepage_to_auth_js():
    guard = SITE_NAV.index("if (document.documentElement.dataset.publicShell === 'true') return;")
    assert "window.OmniMemberHeader = showMemberHeader;" in SITE_NAV
    assert guard < SITE_NAV.index("  showMemberHeader();\n})();")
    branch = AUTH_JS[AUTH_JS.index("if (document.documentElement.dataset.publicShell === 'true') {\n        showAuthModal();"):]
    assert branch.index("const leftover = checkLeftoverSession();") < branch.index("two_factor")
    check = AUTH_JS[AUTH_JS.index("function checkLeftoverSession()"):AUTH_JS.index("function forgetLeftoverSession()")]
    assert "/account/me" in check and "credentials: 'same-origin'" in check and "cache: 'no-store'" in check
    assert "window.OmniMemberHeader?.()" in check and "response.status !== 401" in check
    forget = AUTH_JS[AUTH_JS.index("function forgetLeftoverSession()"):AUTH_JS.index("function openSignedOutLogin(")]
    assert "removeItem(USER_KEY)" in forget and "removeItem(TOKEN_KEY)" in forget
    assert "setItem(KNOWN_MEMBER_KEY, '1')" in forget
