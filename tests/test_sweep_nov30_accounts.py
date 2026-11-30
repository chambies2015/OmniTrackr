"""Nov 30 2026 sweep of the account lifecycle, walked as a member in a browser.

Signing up, confirming, logging in and out, resetting, renaming, moving the email,
two-factor, passkeys, deactivating and the admin's account removal all worked. What
didn't:

- "Reactivate account" looked the name up with exact capitals, so a member who typed
  "dan" for "Dan" was told the account doesn't exist, right after log-in had accepted
  the same name and said the account was deactivated.
- Log-in told deactivated members to "use the reactivate endpoint".
- A reset asked for with capitals or spaces in the address built its link from that
  text and sent it there, instead of to the address on the account.
- The Danger zone asked accounts made with Google for a password they don't have.
"""
from pathlib import Path

from app import auth, crud, models

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT_JS = (ROOT / "app/static/dashboard/account.js").read_text(encoding="utf-8")
PASSWORD = "long enough phrase"


def member(db, name="Reader", **extra):
    user = models.User(username=name, email=f"{name.lower()}@example.com", hashed_password=auth.get_password_hash(PASSWORD),
                       is_verified=True, is_active=True, **extra)
    db.add(user)
    db.commit()
    return user


def deactivate(db, user):
    crud.deactivate_user(db, user.id)
    db.refresh(user)


def test_reactivate_finds_the_name_log_in_accepted(client, db_session):
    user = member(db_session)
    deactivate(db_session, user)
    for typed in ("reader", "READER", "Reader@Example.com"):
        login = client.post("/auth/login", data={"username": typed, "password": PASSWORD})
        assert login.status_code == 403
        assert "endpoint" not in login.json()["detail"]
        assert "Reactivate account" in login.json()["detail"]

    response = client.post("/auth/reactivate", json={"username": "reader", "password": PASSWORD})
    assert response.status_code == 200, response.text
    db_session.refresh(user)
    assert user.is_active and user.deactivated_at is None
    assert client.post("/auth/login", data={"username": "reader", "password": PASSWORD}).status_code == 200


def test_reactivate_by_email_with_other_capitals(client, db_session):
    user = member(db_session, "Casey")
    deactivate(db_session, user)
    response = client.post("/auth/reactivate", json={"username": "CASEY@example.com", "password": PASSWORD})
    assert response.status_code == 200, response.text


def test_reactivate_still_refuses_a_wrong_password_and_unknown_names(client, db_session):
    user = member(db_session)
    deactivate(db_session, user)
    assert client.post("/auth/reactivate", json={"username": "reader", "password": "not the password"}).status_code == 401
    assert client.post("/auth/reactivate", json={"username": "nobody", "password": PASSWORD}).status_code == 401
    db_session.refresh(user)
    assert not user.is_active
    assert user.failed_login_attempts == 1


def test_reactivate_picks_the_exact_username_over_a_capitalised_copy(client, db_session):
    older = member(db_session, "dan")
    copy = models.User(username="Dan", email="other@example.com", hashed_password=auth.get_password_hash("another phrase here"),
                       is_verified=True, is_active=True)
    db_session.add(copy)
    db_session.commit()
    deactivate(db_session, older)
    deactivate(db_session, copy)
    response = client.post("/auth/reactivate", json={"username": "Dan", "password": "another phrase here"})
    assert response.status_code == 200
    db_session.refresh(older)
    db_session.refresh(copy)
    assert copy.is_active and not older.is_active


def test_deactivated_message_counts_the_days_left(client, db_session):
    from datetime import datetime, timedelta
    user = member(db_session)
    deactivate(db_session, user)
    user.deactivated_at = datetime.utcnow() - timedelta(days=89, hours=1)
    db_session.commit()
    detail = client.post("/auth/login", data={"username": "Reader", "password": PASSWORD}).json()["detail"]
    assert detail.endswith("(you have 1 day left).")


def test_reset_link_goes_to_the_address_on_the_account(client, db_session, monkeypatch):
    from app import email as email_utils
    member(db_session)
    sent = {}

    async def capture(address, username, token):
        sent.update(address=address, token=token)

    monkeypatch.setattr(email_utils, "send_password_reset_email", capture)
    client.post("/auth/request-password-reset", params={"email": " READER@example.com "})
    assert sent["address"] == "reader@example.com"
    assert email_utils.verify_reset_token(sent["token"]) == "reader@example.com"
    reset = client.post("/auth/reset-password", json={"token": sent["token"], "new_password": "a brand new phrase"})
    assert reset.status_code == 200
    assert client.post("/auth/login", data={"username": "Reader", "password": "a brand new phrase"}).status_code == 200


def test_danger_zone_tells_google_accounts_to_set_a_password_first():
    assert "applyDeactivatePasswordState(hasPassword);" in ACCOUNT_JS
    assert "You signed up with Google, so set a password under Sign-in first." in ACCOUNT_JS
    assert "permanently deleted" not in ACCOUNT_JS  # Nothing deletes a deactivated account by itself.
