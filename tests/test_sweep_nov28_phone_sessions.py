"""Nov 28 2026 sweep of #352 (sliding sessions), #353 (the homepage on phones) and #354 (session sweep).

Two fixes. On small phones the save bar that opens after the first tap on a cover covered the
row of covers, and on every page with a fixed save bar keyboard focus could land on a link
completely hidden behind it (guest-list.js, tested in the matching _ui.cjs file). And with
two-factor on, "Sign out everywhere else" left remembered browsers able to skip the code, so a
lost phone with a saved password could log straight back in.

Also here: the tampered-signature helper that replaces the "xx" trick behind the known flaky
two-factor test.
"""
import re
import secrets
from datetime import timedelta
from pathlib import Path

from itsdangerous import BadSignature, URLSafeTimedSerializer

from app import models, two_factor
from tests.conftest import tampered
from tests.test_sweep_nov28_sessions import PASSWORD, member, new_session, token_for, use
from tests.test_two_factor import _code, _log_in, _turn_on

ROOT = Path(__file__).resolve().parents[1]
GUEST_LIST = (ROOT / "app/static/guest-list.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the save bar

def test_every_page_loads_the_guest_list_script_that_keeps_clear_of_the_bar():
    versions = set()
    for path in list((ROOT / "app").rglob("*.py")) + list((ROOT / "app/templates").glob("*.html")):
        versions.update(re.findall(r"guest-list\.js\?v=([\w-]+)", path.read_text(encoding="utf-8")))
    assert versions == {"20261128-bar-clear-1"}
    # Focus scrolling leaves the bar's height free, the footer can scroll out from under it, a
    # tapped tile scrolls above it, and the bar is measured again whenever it changes size.
    assert "root.style.scrollPaddingBottom" in GUEST_LIST and "body.style.paddingBottom" in GUEST_LIST
    assert "window.scrollBy(" in GUEST_LIST and "prefers-reduced-motion: reduce" in GUEST_LIST
    assert "new window.ResizeObserver(" in GUEST_LIST


def test_the_changelog_explains_the_sweep():
    changelog = (ROOT / "app/templates/changelog.html").read_text(encoding="utf-8")
    assert 'id="security-nov28-phone-sessions-2026-heading"' in changelog
    assert changelog.index("security-nov28-phone-sessions-2026") < changelog.index("phone-home-nov28-2026")


# ---------------------------------------------------------------- sign out everywhere else

def test_sign_out_everywhere_else_forgets_remembered_two_factor_browsers(authenticated_client, db_session):
    client = authenticated_client
    secret, _ = _turn_on(client)
    _log_in(client)
    signed_in = client.post("/auth/login/two-factor", json={"code": _code(secret, 1), "remember_device": True})
    assert signed_in.status_code == 200
    lost_phone = client.cookies.get(two_factor.DEVICE_COOKIE)
    assert lost_phone
    # The remembered browser skips the code before...
    client.cookies.clear()
    client.cookies.set(two_factor.DEVICE_COOKIE, lost_phone, path="/auth")
    again = client.post("/auth/login", data={"username": "testuser", "password": "testpassword123"})
    assert "access_token" in again.json()

    response = client.post("/account/sessions/sign-out-others", json={"password": "testpassword123"})
    assert response.status_code == 200
    assert "ask for a two-factor code" in response.json()["message"]
    assert new_session(response)  # this browser stays signed in

    # ...and asks for it after.
    client.cookies.clear()
    client.cookies.set(two_factor.DEVICE_COOKIE, lost_phone, path="/auth")
    after = client.post("/auth/login", data={"username": "testuser", "password": "testpassword123"})
    assert after.json() == {"two_factor_required": True}


def test_without_two_factor_the_message_stays_short(client, db_session):
    user = member(db_session)
    use(client, token_for(user))
    message = client.post("/account/sessions/sign-out-others", json={"password": PASSWORD}).json()["message"]
    assert message == "Every other browser and device is signed out. This one stays signed in."
    assert db_session.query(models.UserTwoFactor).count() == 0


def test_google_accounts_are_told_to_sign_the_device_out_of_google_too(client, db_session):
    user = member(db_session, google_sub="google-456", password_set=False)
    use(client, token_for(user))
    message = client.post("/account/sessions/sign-out-others", json={}).json()["message"]
    assert "signed in to your Google account" in message


def test_sign_out_everywhere_else_refuses_other_websites(client, db_session):
    user = member(db_session)
    other = token_for(user, age=timedelta(days=2))
    use(client, token_for(user))
    response = client.post("/account/sessions/sign-out-others", json={"password": PASSWORD},
                           headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    db_session.refresh(user)
    assert user.sessions_valid_from is None
    use(client, other)
    assert client.get("/account/me").status_code == 200


# ---------------------------------------------------------------- the flaky test

def test_a_tampered_signature_never_verifies():
    signer = URLSafeTimedSerializer(secrets.token_hex(32), salt="sweep")
    for n in range(3000):
        value = signer.dumps({"uid": n})
        try:
            signer.loads(tampered(value))
        except BadSignature:
            continue
        raise AssertionError(f"tampered value still verified: {value}")
