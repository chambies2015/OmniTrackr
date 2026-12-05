"""Dec 5 2026 sweep of Call it (/predictions, PR #388): fixes found on its first day."""
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import predictions
from app.main import app
from tests.test_predictions import CALLS, call, start

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def december(monkeypatch):
    monkeypatch.setattr(predictions, "_now", lambda: datetime(2026, 12, 10, 12))
    predictions._clear_consensus()
    yield
    predictions._clear_consensus()


def test_titles_without_latin_letters_are_separate_calls(client):
    assert predictions.identity("鬼滅の刃") != predictions.identity("進撃の巨人")
    assert predictions.identity("鬼滅の刃") == predictions.identity(" 鬼滅の刃! ")
    assert predictions.identity("The Pitt") == "the-pitt"
    assert predictions.identity("Title") == "title"
    assert predictions.identity("!!!") == ""
    settled = {"anime": {"answers": ["進撃の巨人"], "shown": "進撃の巨人", "note": None, "settled_at": None}}
    assert predictions.is_hit("anime", {"title": "鬼滅の刃"}, settled) is False
    assert predictions.is_hit("anime", {"title": "進撃の巨人"}, settled) is True
    with TestClient(app) as other:
        made = start(client, picks=dict(CALLS, anime=call("鬼滅の刃", "anime")))
        other.post(f"/api/predictions/{made['token']}/ballots",
                   json={"name": "Sam", "picks": dict(CALLS, anime=call("進撃の巨人", "anime"))})
        anime = next(row for row in client.get(f"/api/predictions/{made['token']}").json()["questions"]
                     if row["id"] == "anime")
        assert len(anime["groups"]) == 2
    # A typed title that is only punctuation is still dropped.
    assert predictions._typed_tile({"title": "!!!"}, "movie") is None
    assert predictions._typed_tile({"title": "Секрет"}, "movie")["title"] == "Секрет"


def test_changing_calls_counts_the_locked_ones(client, monkeypatch):
    made = start(client, picks={"anime": call("Frieren", "anime"), "goty": call("Fable", "game"),
                                "drama": call("The Pitt", "tv")})
    monkeypatch.setattr(predictions, "_now", lambda: datetime(2027, 2, 2))
    edit = client.post(f"/api/predictions/{made['token']}/ballots", json={
        "name": "Dana R", "key": made["ballot"]["key"], "ballot_id": made["ballot"]["id"],
        "picks": {"goty": call("Grand Theft Auto VI", "game"), "drama": call("The Pitt", "tv")}})
    assert edit.status_code == 200, edit.text
    mine = client.post(f"/api/predictions/{made['token']}/me", json={
        "key": made["ballot"]["key"], "ballot_id": made["ballot"]["id"]}).json()["mine"]
    assert mine["name"] == "Dana R" and mine["picks"]["anime"]["title"] == "Frieren"
    assert mine["picks"]["goty"]["title"] == "Grand Theft Auto VI"
    # Someone new still needs three open calls.
    with TestClient(app) as other:
        late = other.post(f"/api/predictions/{made['token']}/ballots", json={
            "name": "Late", "picks": {"anime": call("Frieren", "anime"), "goty": call("Fable", "game"),
                                      "drama": call("The Pitt", "tv")}})
        assert late.status_code == 400 and "at least 3" in late.json()["detail"]


def test_locks_at_midnight_in_california_all_year():
    assert predictions.lock_at("anime") == datetime(2027, 2, 1, 8)
    assert predictions.lock_at("goty") == datetime(2027, 5, 1, 7)
    assert predictions.lock_at("drama") == datetime(2027, 7, 1, 7)
    assert predictions.is_open("goty", datetime(2027, 5, 1, 6, 59))
    assert not predictions.is_open("goty", datetime(2027, 5, 1, 7))


def test_typed_words_from_guests_alone_stay_off_the_hub(client, authenticated_client, monkeypatch):
    monkeypatch.setattr(predictions, "CONSENSUS_MIN", 2)
    rude = dict(CALLS, goty=call("Some Words Nobody Should See", "game"))
    for _ in range(3):
        with TestClient(app) as browser:
            start(browser, picks=rude)
    predictions._clear_consensus()
    hub = client.get("/predictions").text
    assert "Some Words Nobody Should See" not in hub
    # The same browser counts once however many leagues it starts.
    with TestClient(app) as browser:
        for _ in range(3):
            start(browser, picks=CALLS)
    predictions._clear_consensus()
    assert "goty" not in predictions.consensus(_db(client))
    # Once a member calls it, it shows. Three rude browsers, the repeat browser once, and the member.
    start(authenticated_client, name="", picks=rude)
    predictions._clear_consensus()
    assert predictions.consensus(_db(client))["goty"]["total"] == 5
    assert "Some Words Nobody Should See" in client.get("/predictions").text


def _db(client):
    from app.dependencies import get_db
    return next(app.dependency_overrides[get_db]())


def test_league_table_stays_a_table_on_phones_and_assets_are_new():
    css = (ROOT / "app/static/predictions.css").read_text(encoding="utf-8")
    assert ".ci-table tr { display: table-row;" in css and ".ci-table td::before { content: none; }" in css
    js = (ROOT / "app/static/predictions.js").read_text(encoding="utf-8")
    assert "keepLocked" in js and "item.open || keepingLocked" in js
    from app.routers import predictions as router
    assert router.CSS_VERSION == router.JS_VERSION == "20261205-predictions-2"


def test_changelog_sections_are_closed():
    html = (ROOT / "app/templates/changelog.html").read_text(encoding="utf-8")
    top = html[html.index('id="sweep-dec5b-2026-heading"'):html.index('id="links-dec5-2026-heading"')]
    assert top.count("</section>") == 2


def test_calls_picture_keeps_the_wild_card_off_the_footer_and_fills_unknown_scripts():
    from io import BytesIO
    from PIL import Image
    from app import predictions_card
    source = (ROOT / "app/predictions_card.py").read_text(encoding="utf-8")
    assert "y = POST_H - 214" in source and "Called. See the league page" in source
    data = {"season": 2027, "name": "Dana", "league": "x", "wildcard": "word " * 40, "hits": [], "settled": [],
            "picks": {"anime": {"title": "鬼滅の刃", "kind": "anime"}, "goty": {"title": "Fable", "kind": "game"}}}
    body = predictions_card.render_post(data, {})
    assert Image.open(BytesIO(body)).size == (predictions_card.POST_W, predictions_card.POST_H)
