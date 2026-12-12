"""Dec 11 2026 sweep of Hot takes (#409): invisible takes, counting a voter twice after sign-in,
claimed sets graded by their maker, and long text on phones."""
from pathlib import Path

from app import auth, hot_takes, models
from tests.test_hot_takes import body, guests, ids  # noqa: F401 (guests is a fixture)

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def _as_guest(client):
    """Take the sign-in off this client for a moment; returns a function that puts it back."""
    headers, session = dict(client.headers), client.cookies.get(auth.AUTH_COOKIE_NAME)
    client.headers = {}
    client.cookies.delete(auth.AUTH_COOKIE_NAME)

    def back():
        client.headers = headers
        if session:
            client.cookies.set(auth.AUTH_COOKIE_NAME, session)
    return back


def test_takes_made_of_zero_width_characters_are_blank(client):
    invisible = ["​⁠", "​‌‍", "﻿"]
    assert client.post("/api/hot-takes", json=body(invisible)).status_code == 400
    made = client.post("/api/hot-takes", json=body(invisible + ["Dune is long.", "Cats is fine.", "Up is sad."],
                                                    name="​​"))
    assert made.status_code == 200
    data = client.get(f"/api/hot-takes/{made.json()['token']}").json()
    assert data["name"] == hot_takes.default_name()
    assert [take["text"] for take in data["takes"]] == ["Dune is long.", "Cats is fine.", "Up is sad."]


def test_guest_answers_move_to_the_account_instead_of_counting_twice(authenticated_client, guests, db_session):  # noqa: F811
    made = guests[0].post("/api/hot-takes", json=body()).json()
    token = made["token"]
    take_ids = ids(guests[1], token)
    back = _as_guest(authenticated_client)
    for take_id in take_ids[:2]:
        assert authenticated_client.post(f"/api/hot-takes/{token}/vote",
                                         json={"take": take_id, "vote": "disagree"}).status_code == 200
    back()
    seen = authenticated_client.get(f"/api/hot-takes/{token}").json()
    assert [take["mine"] for take in seen["takes"]][:3] == ["disagree", "disagree", None]
    assert seen["voters"] == 1
    authenticated_client.post(f"/api/hot-takes/{token}/vote", json={"take": take_ids[0], "vote": "agree"})
    votes = db_session.query(models.HotTakeVote).filter_by(take_id=take_ids[0]).all()
    assert len(votes) == 1 and votes[0].vote == 1 and votes[0].voter.startswith("u")


def test_account_answer_wins_over_an_older_guest_one(authenticated_client, guests, db_session):  # noqa: F811
    made = guests[0].post("/api/hot-takes", json=body()).json()
    token = made["token"]
    take_id = ids(guests[1], token)[0]
    authenticated_client.post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": "agree"})
    back = _as_guest(authenticated_client)
    authenticated_client.post(f"/api/hot-takes/{token}/vote", json={"take": take_id, "vote": "disagree"})
    back()
    authenticated_client.get(f"/api/hot-takes/{token}")
    votes = db_session.query(models.HotTakeVote).filter_by(take_id=take_id).all()
    assert len(votes) == 1 and votes[0].vote == 1


def test_claiming_a_set_drops_the_makers_own_answers(authenticated_client, guests, db_session):  # noqa: F811
    made = guests[0].post("/api/hot-takes", json=body()).json()
    take_id = ids(guests[1], made["token"])[0]
    authenticated_client.post(f"/api/hot-takes/{made['token']}/vote", json={"take": take_id, "vote": "agree"})
    guests[1].post(f"/api/hot-takes/{made['token']}/vote", json={"take": take_id, "vote": "disagree"})
    claimed = authenticated_client.post("/api/hot-takes/claim",
                                        json={"links": [{"token": made["token"], "key": made["key"]}]})
    assert claimed.json()["claimed"] == [made["token"]]
    votes = db_session.query(models.HotTakeVote).filter_by(take_id=take_id).all()
    assert len(votes) == 1 and votes[0].voter.startswith("v")


def test_long_words_wrap_in_the_summary_on_phones():
    css = (STATIC / "hot-takes.css").read_text(encoding="utf-8")
    assert ".ht-summary, .ht-mine, .ht-replying, .ht-owner { overflow-wrap: anywhere; }" in css
