"""Dec 5 2026 public polish: typed addresses, sample library masthead, policy meta row."""
import re
from pathlib import Path

from app import reader_pages, site_chrome
from app.routers import page_aliases

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_typed_sign_in_addresses_open_the_card(client):
    for path, target in (("/login", "/#login"), ("/sign-in", "/#login"), ("/signup", "/#signup"), ("/register", "/#signup")):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302, path
        assert response.headers["location"] == target


def test_typed_page_addresses_redirect_for_good(client):
    for path, target in (("/privacy-policy", "/privacy"), ("/tos", "/terms"), ("/contact-us", "/contact"), ("/help", "/faq")):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 301, path
        assert response.headers["location"] == target


def test_aliases_never_shadow_a_real_page():
    for path, target in page_aliases.ALIASES.items():
        assert path != target.split("#")[0]
    assert "/join" in page_aliases.SIGN_UP  # /join/<token> invites are a different route


def test_sample_library_uses_the_reader_masthead(client):
    html = client.get("/sample-library").text
    assert "data-reader" in html.split("<head>")[0]
    assert 'aria-label="Breadcrumb"' in html and "Guides · Example library" in html
    assert re.search(r'<p class="reader-meta reader-meta--byline">By <a href="/about">OmniTrackr</a>', html)
    assert reader_pages.PAGES["sample_library.html"].path == "/sample-library"


def test_terms_meta_row_keeps_its_date(client):
    html = client.get("/terms").text
    assert re.search(r'<p class="reader-meta reader-meta--policy">Last Updated: [A-Z][a-z]+ \d{1,2}, \d{4}&nbsp;· \d+ min read</p>', html)  # no-break space: keep_meta_dots


def test_polish_css_and_versions():
    reader = (STATIC / "public-reader.css").read_text(encoding="utf-8")
    assert "/* Public polish (Dec 5 2026) */" in reader
    assert ".public-reader .contact-info p + p" in reader
    site = (STATIC / "site.css").read_text(encoding="utf-8")
    assert "body.site h1 { hyphens: auto; overflow-wrap: break-word; }" in site
    assert site_chrome.SITE_CSS_VERSION >= "20261205-polish-1"
