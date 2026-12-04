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


def test_season_guides_stop_saying_none_are_out_once_they_start():
    from datetime import date
    from datetime import timedelta
    from app import dated_text, release_guides
    checked = 0
    for slug, guide in release_guides.GUIDES.items():
        lead = " ".join(guide.get("lead") or [])
        if "None of them are out yet" not in lead:
            continue
        checked += 1
        start = date.fromisoformat(guide["starts"])
        assert "None of them are out yet" in " ".join(dated_text.resolve(guide["lead"], start - timedelta(days=1))), slug
        later = " ".join(dated_text.resolve(guide["lead"], start))
        assert "out yet" not in later, slug
        assert "before any of them were out" in later, slug
    assert checked >= 5


def test_globes_nominations_line_turns_past_tense():
    from datetime import date
    from app import awards_data, dated_text
    sections = awards_data.SHOWS["golden-globes-2027"]["sections"]
    before = str(dated_text.resolve(sections, date(2026, 12, 6)))
    after = str(dated_text.resolve(sections, date(2026, 12, 7)))
    assert "Nominations are out on December 7" in before
    assert "Nominations came out on December 7" in after and "are out on December 7" not in after


def test_halloween_hub_names_the_october_edition(client):
    page = client.get("/halloween").text
    assert "this month's Discover edition" not in page.lower().replace("this month&#x27;s", "this month's")
    assert "October Discover edition" in page
