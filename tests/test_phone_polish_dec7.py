"""Dec 7 2026 phone polish on public pages: byline dots, bad addresses, release guide covers, phone CSS."""
from pathlib import Path

from app import page_hints, site_chrome
from app.routers import new_releases as new_releases_router

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_byline_dots_never_start_a_line():
    row = ('<p class="guide-byline">By <a href="/about">OmniTrackr</a> · Updated <time datetime="2026-10-17">'
           'October 17, 2026</time> <span class="guide-readtime">· 10 min read</span></p>')
    out = page_hints.keep_meta_dots(row)
    assert out == ('<p class="guide-byline">By <a href="/about">OmniTrackr</a>&nbsp;· Updated <time datetime="2026-10-17">'
                   'October 17, 2026</time>&nbsp;<span class="guide-readtime">· 10 min read</span></p>')
    # Other paragraphs keep their spaces.
    other = "<p>Movies · TV · Anime</p>"
    assert page_hints.keep_meta_dots(other) == other


def test_reader_byline_on_a_real_page(client):
    html = client.get("/compare").text
    assert 'OmniTrackr</a>&nbsp;· ' in html and "min read&nbsp;· Updated" in html


def test_best_of_format_address_goes_to_the_list(client):
    response = client.get("/best-of/movies", follow_redirects=False)
    assert response.status_code == 301
    assert response.headers["location"].startswith("/best-of/20") and response.headers["location"].endswith("/movies")
    assert client.get("/best-of/nothing-here", follow_redirects=False).status_code == 404


def test_malformed_address_gets_the_404_page_in_a_browser(client):
    page = client.get("/daily/not-a-number", headers={"Accept": "text/html"})
    assert page.status_code == 404
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers.get("x-robots-tag") == "noindex"
    # Scripts and API clients keep the validator's answer.
    assert client.get("/daily/not-a-number").status_code == 422


def test_release_guide_cards_use_covers_or_format_colour():
    entry = next(iter(new_releases_router.GUIDES.values()))
    drawn = new_releases_router._hub_art(entry, {})
    assert "nr-hub-art__drawn" in drawn and 'data-kind="' in drawn
    first = new_releases_router.new_releases.pool_entry(new_releases_router.new_releases.picks(entry)[0])
    if first:
        art = new_releases_router._hub_art(entry, {first["id"]: {"image": "https://image.tmdb.org/t/p/w500/x.jpg"}})
        assert "nr-hub-art--covers" in art and 'src="https://image.tmdb.org/t/p/w500/x.jpg"' in art


def test_release_guide_hub_renders(client):
    html = client.get("/new-releases").text
    assert "nr-hub-art" in html
    assert "/static/new-releases.css?v=20261207-phone-1" in html


def test_phone_css_and_versions():
    site = (STATIC / "site.css").read_text(encoding="utf-8")
    assert "/* Phone polish (Dec 7 2026). */" in site
    assert "body.site.public-reader .reader-theme__label" in site
    assert ".comparison-table :is(thead th:first-child, tbody th)" in site
    assert "body.site .title-section > .title-related-grid" in site
    assert site_chrome.SITE_CSS_VERSION >= "20261207-phone-1"
