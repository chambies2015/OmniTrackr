"""HEAD answers like GET without a body (link checkers and crawlers read 405 as broken)."""
from starlette.requests import Request

from app import funnel
from app.head_requests import HEAD_FLAG, is_head


def test_public_pages_answer_head(client):
    for path in ("/about", "/robots.txt", "/sitemap.xml", "/privacy", "/static/site.css"):
        get = client.get(path)
        head = client.head(path)
        assert get.status_code == 200, path
        assert head.status_code == 200, path
        assert head.content == b"", path
        assert head.headers["content-type"] == get.headers["content-type"], path


def test_head_keeps_security_headers_and_missing_pages(client):
    head = client.head("/about")
    assert head.headers.get("x-frame-options") == "DENY"
    assert "content-security-policy" in head.headers
    assert client.head("/no-such-page-at-all").status_code == 404


def test_api_routes_still_refuse_head(client):
    assert client.head("/api/awards/card").status_code == 405


def test_funnel_skips_head(monkeypatch):
    monkeypatch.setattr(funnel.RECORDER, "enabled", True)
    scope = {"type": "http", "method": "GET", "path": "/x", "headers": [(b"user-agent", b"Mozilla/5.0 Chrome/131")],
             "query_string": b"", HEAD_FLAG: True}
    request = Request(scope)
    assert is_head(request)
    assert funnel.record("advent_door_link_opened", request) is False
    plain = Request({**scope, HEAD_FLAG: False})
    assert not is_head(plain)
