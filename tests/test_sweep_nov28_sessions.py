"""Nov 28 2026 sweep of every sign-in and session path, after PR #352 (sliding sessions).

A cookie can outlive its session: the password changed on another device, the account
was deactivated or removed, or (new here) the member pressed "Sign out everywhere else".
The homepage used to send the library to any cookie at all, so those browsers got an
empty library whose log-in card had no Google button, and Google's two-factor return
lost its code box. The homepage now checks the cookie, a cookie that can never sign in
again is removed, deactivating ends every session, and Settings can sign out every other
browser.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest

from app import auth, models

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
MAIN = (ROOT / "app/main.py").read_text(encoding="utf-8")
PASSWORD = "pw-12345678"


def member(db, name="reader", **extra):
    user = models.User(username=name, email=f"{name}@example.com", hashed_password=auth.get_password_hash(PASSWORD),
                       is_verified=True, is_active=True, **extra)
    db.add(user)
    db.commit()
    return user


def token_for(user, *, age=timedelta(hours=2), password_hash=None):
    issued = datetime.now(timezone.utc) - age
    claims = {"sub": user.username, "uid": user.id,
              "pv": auth.password_fingerprint(password_hash or user.hashed_password),
              "iat": issued, "exp": issued + timedelta(minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES)}
    return jwt.encode(claims, auth.SECRET_KEY, algorithm=auth.ALGORITHM)


def use(client, token):
    """Send this session only (a cookie the server set sits beside one set by hand otherwise)."""
    client.cookies.clear()
    client.cookies.set(auth.AUTH_COOKIE_NAME, token)


def session_cookies(response):
    return [value for value in response.headers.get_list("set-cookie") if value.startswith(f"{auth.AUTH_COOKIE_NAME}=")]


def cleared(response):
    return any(value.startswith(f'{auth.AUTH_COOKIE_NAME}="";') and "Max-Age=0" in value
               for value in session_cookies(response))


def new_session(response):
    [value] = [value for value in session_cookies(response) if "Max-Age=0" not in value]
    return value.split(";", 1)[0].split("=", 1)[1]


def is_guest_homepage(response):
    return response.status_code == 200 and 'data-public-shell="true"' in response.text


# ---------------------------------------------------------------- the homepage checks the cookie

def test_a_live_cookie_still_opens_the_library(client, db_session):
    user = member(db_session)
    use(client, token_for(user))
    response = client.get("/")
    assert response.status_code == 200 and 'data-public-shell="true"' not in response.text
    assert response.headers["cache-control"] == "private, no-store"
    assert session_cookies(response) == []


@pytest.mark.parametrize("ending", ["password", "signed_out_everywhere", "deactivated", "removed", "garbage", "expired"])
def test_a_cookie_whose_session_ended_gets_the_homepage_and_is_removed(client, db_session, ending):
    user = member(db_session)
    token = token_for(user, age=timedelta(days=31) if ending == "expired" else timedelta(hours=2))
    if ending == "password":
        user.hashed_password = auth.get_password_hash("changed-on-another-device")
    elif ending == "signed_out_everywhere":
        auth.end_other_sessions(user)
    elif ending == "deactivated":
        user.is_active = False
    elif ending == "removed":
        db_session.delete(user)
    elif ending == "garbage":
        token = "not-a-session"
    db_session.commit()
    use(client, token)
    response = client.get("/")
    assert is_guest_homepage(response)
    assert cleared(response)
    # The guest page asks /account/me and opens the log-in card with "You were signed out".
    assert "/auth.js?v=" in response.text


def test_googles_two_factor_return_shows_the_code_box_despite_an_old_cookie(client, db_session):
    user = member(db_session)
    token = token_for(user)
    user.hashed_password = auth.get_password_hash("changed")
    db_session.commit()
    use(client, token)
    # The code box and Google's error notes only exist on the guest homepage's card.
    assert is_guest_homepage(client.get("/?two_factor=1"))
    use(client, token)
    assert is_guest_homepage(client.get("/?google_error=cancelled"))


def test_an_ended_cookie_is_not_sent_to_the_start_page(client, db_session):
    from app import start_flow
    user = member(db_session)
    token = token_for(user)
    auth.end_other_sessions(user)
    db_session.commit()
    use(client, token)
    client.cookies.set(start_flow.COOKIE, "1")
    response = client.get("/", follow_redirects=False)
    assert is_guest_homepage(response)


def test_a_database_hiccup_keeps_the_library(client, db_session, monkeypatch):
    from app import dependencies
    user = member(db_session)
    use(client, token_for(user))

    def broken(request, db):
        raise RuntimeError("database went away")

    monkeypatch.setattr(dependencies, "cookie_session_user", broken)
    response = client.get("/")
    assert response.status_code == 200 and 'data-public-shell="true"' not in response.text
    assert session_cookies(response) == []


def test_the_librarys_own_log_in_card_offers_google(client, db_session, monkeypatch):
    user = member(db_session)
    use(client, token_for(user))
    page = client.get("/").text
    assert "GOOGLE_SIGNIN" not in page and "data-google-signin" not in page
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    page = client.get("/").text
    card = page[page.index('<div id="loginForm"'):page.index('<div id="registerForm"')]
    assert 'href="/auth/google/start" rel="nofollow" data-google-signin>' in card and "Log in with Google" in card
    assert "Sign up with Google" in page and "GOOGLE_SIGNIN" not in page


# ---------------------------------------------------------------- signed-in requests

@pytest.mark.parametrize("ending", ["expired", "deactivated", "removed", "garbage"])
def test_a_request_with_a_dead_cookie_removes_it(client, db_session, ending):
    user = member(db_session)
    token = "garbage" if ending == "garbage" else token_for(
        user, age=timedelta(days=31) if ending == "expired" else timedelta(hours=1))
    if ending == "deactivated":
        user.is_active = False
    elif ending == "removed":
        db_session.delete(user)
    db_session.commit()
    use(client, token)
    response = client.get("/account/me")
    assert response.status_code == 401 and cleared(response)


def test_a_replaced_cookie_is_refused_but_left_for_the_homepage(client, db_session):
    # A request sent just before this browser changed its own password carries the old
    # cookie; removing it in that answer could remove the new cookie the change set.
    user = member(db_session)
    use(client, token_for(user, password_hash="before-the-change"))
    response = client.get("/account/me")
    assert response.status_code == 401 and session_cookies(response) == []


def test_a_bearer_token_never_removes_the_cookie(client, db_session):
    member(db_session)
    response = client.get("/account/me", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 401 and session_cookies(response) == []


# ---------------------------------------------------------------- sign out everywhere else

def test_sign_out_everywhere_else_ends_the_other_sessions_and_keeps_this_one(client, db_session):
    user = member(db_session)
    laptop, phone = token_for(user, age=timedelta(days=3)), token_for(user, age=timedelta(minutes=5))
    use(client, phone)
    response = client.post("/account/sessions/sign-out-others", json={"password": PASSWORD})
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert "Every other browser" in response.json()["message"]
    fresh = new_session(response)
    db_session.refresh(user)
    assert user.sessions_valid_from is not None

    for old in (laptop, phone):
        use(client, old)
        assert client.get("/account/me").status_code == 401
        # Renewal can't bring one back either.
        assert client.post("/account/visit").status_code == 401
    use(client, fresh)
    assert client.get("/account/me").json()["id"] == user.id
    # A new log-in on another device works as before.
    client.cookies.clear()
    login = client.post("/auth/login", data={"username": user.username, "password": PASSWORD})
    assert login.status_code == 200
    use(client, login.json()["access_token"])
    assert client.get("/account/me").status_code == 200


def test_sign_out_everywhere_else_needs_the_password(client, db_session):
    user = member(db_session)
    other = token_for(user, age=timedelta(days=2))
    use(client, token_for(user))
    for password in ("", "wrong-password"):
        response = client.post("/account/sessions/sign-out-others", json={"password": password})
        assert response.status_code == 400 and response.json()["detail"] == "Incorrect password"
    db_session.refresh(user)
    assert user.sessions_valid_from is None
    use(client, other)
    assert client.get("/account/me").status_code == 200


def test_google_accounts_without_a_password_can_sign_out_everywhere_else(client, db_session):
    user = member(db_session, google_sub="google-123", password_set=False)
    other = token_for(user, age=timedelta(days=2))
    use(client, token_for(user))
    response = client.post("/account/sessions/sign-out-others", json={})
    assert response.status_code == 200
    use(client, other)
    assert client.get("/account/me").status_code == 401


def test_the_cut_off_is_in_whole_seconds_like_the_tokens():
    class Member:
        hashed_password = "hash"
        sessions_valid_from = datetime(2026, 11, 28, 12, 0, 5)

    pv = auth.password_fingerprint("hash")
    at = datetime(2026, 11, 28, 12, 0, 5, tzinfo=timezone.utc).timestamp()
    assert auth.session_still_valid({"pv": pv, "iat": int(at)}, Member())
    assert not auth.session_still_valid({"pv": pv, "iat": int(at) - 1}, Member())
    assert not auth.session_still_valid({"pv": pv}, Member())
    assert not auth.session_still_valid({"pv": "0" * 16, "iat": int(at) + 60}, Member())
    Member.sessions_valid_from = None
    assert auth.session_still_valid({"pv": pv}, Member())


def test_the_changelog_explains_the_sweep():
    changelog = (ROOT / "app/templates/changelog.html").read_text(encoding="utf-8")
    assert 'id="security-nov28-sessions-2026-heading"' in changelog
    assert changelog.index("security-nov28-sessions-2026") < changelog.index("signed-out-nov28-2026")


def test_sign_out_everywhere_else_is_rate_limited_and_in_settings():
    start = MAIN.index('"/account/sessions/sign-out-others"')
    assert 'limiter.limit("10/minute")(route.endpoint)' in MAIN[start:start + 200]
    section = INDEX[INDEX.index('id="signOutOthersSection"'):]
    section = section[:section.index("</form>")]
    assert 'data-submit-action="sign-out-others"' in section and 'autocomplete="current-password"' in section
    assert "Sign out everywhere else" in section
    core = (ROOT / "app/static/dashboard/core.js").read_text(encoding="utf-8")
    account = (ROOT / "app/static/dashboard/account.js").read_text(encoding="utf-8")
    assert "'sign-out-others': signOutOthers" in core
    assert "/account/sessions/sign-out-others" in account and "'signOutOthersPassword'" in account


# ---------------------------------------------------------------- deactivating

def test_deactivating_signs_out_this_browser_and_every_other_one(client, db_session):
    user = member(db_session)
    elsewhere = token_for(user, age=timedelta(days=4))
    use(client, token_for(user))
    response = client.post("/account/deactivate", json={"password": PASSWORD})
    assert response.status_code == 200 and cleared(response)
    # Reactivating used to bring every old session back, a copied cookie included.
    client.cookies.clear()
    assert client.post("/auth/reactivate", json={"username": user.username, "password": PASSWORD}).status_code == 200
    use(client, elsewhere)
    assert client.get("/account/me").status_code == 401
    client.cookies.clear()
    assert client.post("/auth/login", data={"username": user.username, "password": PASSWORD}).status_code == 200


def test_the_library_page_signs_out_after_deactivating_without_asking_again():
    account = (ROOT / "app/static/dashboard/account.js").read_text(encoding="utf-8")
    start = account.index("window.deactivateAccount")
    assert "logout({ ask: false });" in account[start:account.index("\n}\n", start)]


# ---------------------------------------------------------------- pages that read the cookie themselves

def test_the_recap_page_follows_the_same_session_rules(client, db_session):
    user = member(db_session)
    token = token_for(user)
    use(client, token)
    year = datetime.now(timezone.utc).year
    assert client.get(f"/year-in-review/{year}", follow_redirects=False).status_code == 200
    auth.end_other_sessions(user)
    db_session.commit()
    use(client, token)
    response = client.get(f"/year-in-review/{year}", follow_redirects=False)
    assert response.status_code == 302 and response.headers["location"] == "/#login"


# ---------------------------------------------------------------- cookie flags

def test_session_cookies_are_secure_on_the_live_site(monkeypatch):
    from starlette.responses import Response
    monkeypatch.setattr(auth, "ENVIRONMENT", "production")
    response = Response()
    auth.set_auth_cookie(response, "token")
    [set_cookie] = response.headers.getlist("set-cookie")
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", f"Max-Age={auth.AUTH_COOKIE_MAX_AGE_SECONDS}"):
        assert flag in set_cookie
    removal = auth.cleared_auth_cookie_header()
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=0"):
        assert flag in removal


def test_logging_out_removes_the_cookie_with_the_same_flags(client):
    response = client.post("/auth/logout")
    assert response.status_code == 200 and cleared(response)
    [value] = session_cookies(response)
    assert "HttpOnly" in value and "Path=/" in value and "SameSite=lax" in value


# ---------------------------------------------------------------- the column

def test_the_sessions_column_migration_is_additive(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect, text
    from app import migrations
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR, email VARCHAR, hashed_password VARCHAR)"))
        conn.execute(text("INSERT INTO users (id, username, email, hashed_password) VALUES (1, 'old', 'old@example.com', 'x')"))
    monkeypatch.setattr(migrations, "engine", engine)
    migrations.add_sessions_valid_from_column()
    migrations.add_sessions_valid_from_column()  # every start runs it; the second pass changes nothing
    assert "sessions_valid_from" in {column["name"] for column in inspect(engine).get_columns("users")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT username, sessions_valid_from FROM users")).fetchall() == [("old", None)]
