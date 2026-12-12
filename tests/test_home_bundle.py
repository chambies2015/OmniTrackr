"""Signed-in home start-up answers in one streamed request (/api/home/bundle, Dec 4 2026)."""
import json
import re
from pathlib import Path

from app.routers import home_bundle

ROOT = Path(__file__).resolve().parents[1]
PREFETCH = (ROOT / "app" / "static" / "home-prefetch.js").read_text(encoding="utf-8")
INDEX = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")


def _js_addresses():
    found = re.findall(r"\['[\w-]+', [`']([^`']+)[`']\]", PREFETCH)
    assert len(found) >= 40
    # Fill in the template parts the page fills in.
    return [re.sub(r"\$\{[^}]+\}", "2026-12-04" if "today" in a else "0", a)
            .replace("year=0", "year=2026").replace("tz_offset_minutes=0", "tz_offset_minutes=0")
            for a in found]


import pytest


@pytest.fixture(autouse=True)
def one_at_a_time(monkeypatch):
    # Tests share one database session between every request; the server gives each its own.
    monkeypatch.setattr(home_bundle, "PARALLEL", 1)


def _steady(value):
    """The answer without the moment it was made (two requests a second apart differ there)."""
    if isinstance(value, dict):
        return {k: _steady(v) for k, v in value.items() if k not in ("generated_at", "now", "server_time")}
    if isinstance(value, list):
        return [_steady(v) for v in value]
    return value


def _lines(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_every_prefetch_address_is_allowed_and_nothing_else():
    paths = {re.split(r"[?]", a)[0] for a in _js_addresses()}
    assert paths == set(home_bundle.ALLOWED_PATHS)


def test_unsafe_addresses_are_refused():
    for bad in ("https://evil.test/api/streaming", "//evil.test/api/streaming", "/api/home/bundle",
                "/admin/users", "/api/streaming#x", "/api/stream\ning", "/api/streaming/../../admin",
                "/api/badges", "/" + "a" * 400, "", "/api/supporter\\x"):
        assert not home_bundle.allowed_address(bad), bad
    assert home_bundle.allowed_address("/api/goals?year=2026")
    assert home_bundle.clean_addresses(["/api/streaming", "/api/streaming", "/admin"]) == ["/api/streaming"]
    assert len(home_bundle.clean_addresses(f"/api/goals?year={n}" for n in range(500))) == home_bundle.MAX_ADDRESSES


def test_signed_out_and_empty_requests_are_refused(client):
    assert client.get("/api/home/bundle?a=/api/streaming").status_code == 401
    assert client.get("/api/home/bundle").status_code == 400
    assert client.get("/api/home/bundle?a=/admin/users").status_code == 400


def test_bundle_answers_match_the_separate_requests(authenticated_client):
    client = authenticated_client
    client.post("/movies/", json={"title": "Heat", "director": "Michael Mann", "year": 1995, "rating": 9,
                                  "watched": True})
    addresses = _js_addresses()
    query = "&".join("a=" + __import__("urllib.parse").parse.quote(a, safe="") for a in addresses)
    response = client.get(f"/api/home/bundle?{query}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert response.headers["cache-control"] == "no-store"
    answers = {line["a"]: line for line in _lines(response)}
    assert set(answers) == set(addresses)
    compared = 0
    for address in addresses:
        alone = client.get(address, follow_redirects=False)
        bundled = answers[address]
        assert bundled["s"] == alone.status_code, address
        if alone.status_code == 200:
            assert bundled["t"] == alone.headers.get("content-type", ""), address
            assert _steady(json.loads(bundled["b"])) == _steady(alone.json()), address
            compared += 1
    assert compared >= 30


def test_cookie_sessions_work_too(client, db_session):
    from tests.conftest import member_session_cookie
    client.cookies.set("omnitrackr_session", member_session_cookie(db_session, "cookieonly"))
    response = client.get("/api/home/bundle?a=/api/streaming&a=/next-up/")
    assert response.status_code == 200
    statuses = {line["a"]: line["s"] for line in _lines(response)}
    assert statuses == {"/api/streaming": 200, "/next-up/": 200}


def test_an_inner_request_cannot_open_another_bundle(authenticated_client):
    response = authenticated_client.get("/api/home/bundle?a=/api/streaming",
                                        headers={"X-OmniTrackr-Home-Bundle": "1"})
    assert response.status_code == 404


def test_a_failing_answer_is_reported_not_fatal(authenticated_client, monkeypatch):

    async def broken(app, scope, address):
        if address == "/api/streaming":
            return {"a": address, "s": 0, "t": "", "b": ""}
        return await original(app, scope, address)

    original = home_bundle.run_inner
    monkeypatch.setattr(home_bundle, "run_inner", broken)
    lines = _lines(authenticated_client.get("/api/home/bundle?a=/api/streaming&a=/next-up/"))
    assert {line["a"]: line["s"] for line in lines} == {"/api/streaming": 0, "/next-up/": 200}


def test_page_loads_the_bundling_prefetch():
    assert re.search(r'<script src="/static/home-prefetch\.js\?v=(?:20261205-(?:bundle|winter|wqsweep)|20261207-weekly-q|20261210-recme-home|20261211-reset)-\d"></script>', INDEX)
    assert "/api/home/bundle" in PREFETCH
