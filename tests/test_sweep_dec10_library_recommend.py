"""Dec 10 2026 sweep of the library phone covers and progress rows (PR #401) and Recommend me (PR #402)."""
import re
from pathlib import Path

from app import image_sizes

ROOT = Path(__file__).resolve().parents[1]


def test_card_meta_shrinks_beside_rate_instead_of_wrapping_under_it():
    css = (ROOT / "app/static/member-phone.css").read_text()
    block = re.search(r'td\.library-cell\[data-card-field="rating"\] \.library-card-meta \{([^}]*)\}', css).group(1)
    assert "flex: 1 1 5em" in block and "min-width: 0" in block


def test_lighter_covers_only_come_from_the_known_hosts():
    for url in ("https://evil.example/x.jpg?https://image.tmdb.org/t/p/w500/a.jpg",
                "https://user:pw@image.tmdb.org/t/p/w500/a.jpg", "javascript:alert(1)", "http://image.tmdb.org/t/p/w500/a.jpg",
                "https://image.tmdb.org/t/p/w500/a.jpg" + "a" * 1000, None, 7):
        assert image_sizes.library_cover(url) is None
        assert image_sizes.library_cover(url, small=True) is None
    assert image_sizes.library_cover("https://image.tmdb.org/t/p/original/a.jpg", small=True) == \
        "https://image.tmdb.org/t/p/w185/a.jpg"


def test_recommend_page_and_inbox_wrap_long_unbroken_words():
    rm = (ROOT / "app/static/recommend-me.css").read_text()
    assert ".rm-card h2, .rm-card h3, .rm-card p { overflow-wrap: anywhere; }" in rm
    styles = (ROOT / "app/static/styles.css").read_text()
    assert ".postcard-reply__text { flex: 1 1 auto; min-width: 0; }" in styles
    index = (ROOT / "app/templates/index.html").read_text()
    # styles.css changed with Recommend me, so its tag has to move or returning members keep the old file.
    assert "./styles.css?v=20261210-sweep-1" in index


def test_an_invisible_guest_name_is_blank(authenticated_client, client):
    from fastapi.testclient import TestClient
    from app.main import app
    link = authenticated_client.put("/recommendations/standing", json={}).json()["link"]
    token = link["share_path"].rsplit("/", 1)[-1]
    with TestClient(app) as guest:
        for name in ("​", "​⁠﻿"):
            response = guest.post(f"/recommendations/public/{token}",
                                  json={"guest_name": name, "category": "movies", "title": "Arrival"})
            assert response.status_code == 422
        ok = guest.post(f"/recommendations/public/{token}",
                        json={"guest_name": "👩‍💻", "category": "movies", "title": "Arrival"})
        assert ok.status_code == 201
