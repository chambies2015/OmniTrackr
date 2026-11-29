"""Nov 29 2026 sweep of the collections gallery rework (#360) and the AdSense pass (#359)."""
import asyncio
import json
import re
from pathlib import Path

from app import editorial_collections, models, page_breadcrumbs, site_search
from tests.test_public_lists_nov29 import _collection, _user

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"


# ---------------------------------------------------------------- gallery

def test_unknown_format_shows_the_whole_gallery_instead_of_an_error(client, db_session):
    owner = _user(db_session, "chipowner")
    _collection(db_session, owner, "Late night films", ["One", "Two", "Three"])
    page = client.get("/collections/explore?category=not-a-format")
    assert page.status_code == 200
    assert ">Late night films</a>" in page.text
    # Treated like "All": no stray hidden field, the All chip is current, and the page is indexable as usual.
    assert 'name="category" value="not-a-format"' not in page.text
    assert re.search(r'<a class="lists-chip" href="/collections/explore" data-kind="" aria-current="page">All</a>', page.text)


# ---------------------------------------------------------------- site search cache

def _cached_search(monkeypatch):
    """Search the way production does: with the ten-minute list cache switched on."""
    monkeypatch.setenv("TESTING", "false")
    site_search.clear_cache()


def test_search_drops_a_list_as_soon_as_it_is_unpublished(client, db_session, monkeypatch):
    owner = _user(db_session, "cacheowner")
    gone = _collection(db_session, owner, "Snowbound films", ["Fargo", "The Thing", "Insomnia"])
    stays = _collection(db_session, owner, "Snowbound albums", ["Kid A", "Blonde", "Promises"])
    _cached_search(monkeypatch)
    try:
        assert {entry["title"] for entry in site_search.search_lists(db_session, "snowbound")} == {
            "Snowbound films", "Snowbound albums"}
        gone.is_public = False
        db_session.commit()
        assert [entry["title"] for entry in site_search.search_lists(db_session, "snowbound")] == ["Snowbound albums"]
        # The cache is rebuilt on the next search instead of waiting out its ten minutes.
        assert site_search._lists_cache["at"] == 0.0
        assert stays.id != gone.id
    finally:
        site_search.clear_cache()


def test_search_drops_lists_renamed_deleted_or_whose_owner_left(client, db_session, monkeypatch):
    owner = _user(db_session, "cacheowner2")
    renamed = _collection(db_session, owner, "Glacier picks", ["A1", "A2", "A3"])
    deleted = _collection(db_session, owner, "Glacier extras", ["B1", "B2", "B3"])
    other = _user(db_session, "cacheleaver")
    _collection(db_session, other, "Glacier leftovers", ["C1", "C2", "C3"])
    _cached_search(monkeypatch)
    try:
        assert len(site_search.search_lists(db_session, "glacier")) == 3
        renamed.name = "Something private now"
        db_session.delete(deleted)
        other.is_active = False
        db_session.commit()
        assert site_search.search_lists(db_session, "glacier") == []
    finally:
        site_search.clear_cache()


def test_unchanged_lists_stay_in_cached_search(client, db_session, monkeypatch):
    owner = _user(db_session, "cacheowner3")
    _collection(db_session, owner, "Fjord evenings", ["D1", "D2", "D3"])
    _cached_search(monkeypatch)
    try:
        first = site_search.search_lists(db_session, "fjord")
        assert [entry["title"] for entry in first] == ["Fjord evenings"]
        at = site_search._lists_cache["at"]
        assert site_search.search_lists(db_session, "fjord") == first
        assert site_search._lists_cache["at"] == at
    finally:
        site_search.clear_cache()


# ---------------------------------------------------------------- structured data

def test_breadcrumb_data_never_holds_a_raw_angle_bracket():
    steps = [("Home", "https://omnitrackr.xyz/"), ("Lists <!--<script> & </script>", "https://omnitrackr.xyz/x")]
    encoded = page_breadcrumbs.breadcrumb_json(steps)
    assert "<" not in encoded and ">" not in encoded and "&" not in encoded
    assert json.loads(encoded)["itemListElement"][1]["name"] == "Lists <!--<script> & </script>"


def test_a_list_name_cannot_blank_its_own_page(client, db_session):
    owner = _user(db_session, "commentowner")
    listed = _collection(db_session, owner, "Quiet <!--<script> evenings", ["E1", "E2", "E3"], notes=True)
    page = client.get(f"/collections/public/{listed.id}")
    assert page.headers["x-robots-tag"] == "index, follow"
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page.text, re.S)
    assert any("BreadcrumbList" in block for block in blocks)
    for block in blocks:
        assert "<" not in block
        json.loads(block)


# ---------------------------------------------------------------- phone widths

def test_long_unbroken_names_wrap_on_phones():
    public = (STATIC / "collections-public.css").read_text(encoding="utf-8")
    h1 = re.search(r"\.share-card h1 \{[^}]*\}", public).group(0)
    assert "overflow-wrap: anywhere" in h1
    phone = public.split("@media (max-width: 860px) {", 1)[1].split("}", 1)[0]
    assert "grid-template-columns: minmax(0, 1fr)" in phone
    assert ".collection-entry__note" in public.split("long unbroken word", 1)[1]
    search = (STATIC / "search-page.css").read_text(encoding="utf-8")
    assert "overflow-wrap: anywhere" in re.search(r"\.search-guides strong \{[^}]*\}", search).group(0)
    styles = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".collection-card { overflow-wrap: anywhere; }" in styles
    assert ".collection-card__item-main { align-self: stretch; }" in styles
    # The intro helper puts a blank line between answers; the card keeps it.
    assert "white-space: pre-line" in re.search(r"\.collection-card__description \{[^}]*\}", styles).group(0)


# ---------------------------------------------------------------- startup copy refresh

def test_copy_refresh_leaves_a_members_saved_copy_alone(db_session):
    asyncio.run(editorial_collections.publish(db_session, lookup_artwork=False))
    spec = editorial_collections.COLLECTIONS[0]
    retired = editorial_collections.RETIRED_DESCRIPTIONS[spec["name"]][-1]
    reader = _user(db_session, "copykeeper")
    saved = models.Collection(user_id=reader.id, name=spec["name"], description=retired, is_public=False)
    db_session.add(saved)
    db_session.commit()
    editorial_collections.refresh_copy(db_session)
    db_session.refresh(saved)
    assert saved.description == retired
