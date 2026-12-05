"""Dec 5 2026 sweep of Our year (#382): stale guest answers and full boards on the board page."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import our_year
from app.main import app
from app.routers import our_year as router

JS = Path(__file__).resolve().parents[1] / "app" / "static" / "our-year.js"


def tile(title, kind):
    return {"title": title, "kind": kind, "year": 2025}


@pytest.fixture
def guest(client):
    with TestClient(app) as other:
        yield other


def test_a_full_board_tells_the_page_so_the_form_stays_shut(client, guest, monkeypatch):
    monkeypatch.setattr(our_year, "MAX_ANSWERS", 1)
    token = client.post("/api/our-year", json={"name": "Crew"}).json()["token"]
    assert 'data-full="false"' in guest.get(f"/our-year/{token}").text
    assert guest.post(f"/api/our-year/{token}/answers", json={"name": "A", "picks": {
        "film": tile("Sinners", "movie"), "show": tile("The Pitt", "tv")}}).status_code == 200
    page = client.get(f"/our-year/{token}").text
    assert 'data-full="true"' in page and "This board is full" in page


def test_the_page_checks_a_remembered_guest_answer_is_still_there():
    source = JS.read_text()
    assert "(full && !answered)" in source
    assert "/api/our-year/${token}/me`, { key: answerEntry.key, answer_id: answerEntry.id }" in source
    assert "GUEST_DAYS * 86400000" in source
    assert router.JS_VERSION >= "20261205-our-year-2"


def test_a_removed_guest_answer_is_not_found_by_its_old_key(client, guest):
    made = client.post("/api/our-year", json={"name": "Crew"}).json()
    answer = guest.post(f"/api/our-year/{made['token']}/answers", json={"name": "Gina", "picks": {
        "film": tile("Sinners", "movie"), "show": tile("The Pitt", "tv")}}).json()
    mine = guest.post(f"/api/our-year/{made['token']}/me", json={"key": answer["key"], "answer_id": answer["id"]})
    assert mine.json()["mine"]["name"] == "Gina"
    removed = client.request("DELETE", f"/api/our-year/{made['token']}/answers/{answer['id']}",
                             json={"board_key": made["key"]})
    assert removed.status_code == 204
    gone = guest.post(f"/api/our-year/{made['token']}/me", json={"key": answer["key"], "answer_id": answer["id"]})
    assert gone.json()["mine"] is None
