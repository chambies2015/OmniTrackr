"""Dec 10 2026: lighter covers on Discover trail picks, Top nine search and the JS feeds."""
from pathlib import Path

from app import explore_art, image_sizes, top_nine
from app.routers import discover

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
TVMAZE = "https://static.tvmaze.com/uploads/images/original_untouched/395/989291.jpg"
MEDIUM = "https://static.tvmaze.com/uploads/images/medium_portrait/395/989291.jpg"


def test_trail_pick_cover_says_its_size_so_the_page_asks_for_a_small_copy():
    tag = explore_art.cover("Some show", "tv", TVMAZE, width=discover.TRAIL_PICK_WIDTH)
    assert 'width="116" height="174"' in tag
    page = image_sizes.shrink_html(tag + '<script src="/static/site.js"></script>')
    assert MEDIUM in page and TVMAZE not in page


def test_discover_trail_picks_pass_the_width():
    source = (Path(discover.__file__)).read_text()
    assert source.count("_pick_cover(i, covers, width=TRAIL_PICK_WIDTH)") == 1
    assert source.count("_pick_cover(item, covers, width=TRAIL_PICK_WIDTH)") == 1


def test_add_small_only_touches_dicts_with_an_image():
    entries = [{"image": TVMAZE}, {"image": None}, {"image": "/titles/tv/x"}, {"title": "no image"}]
    image_sizes.add_small(entries)
    assert entries[0]["image_small"] == MEDIUM
    assert entries[1]["image_small"] is None and entries[2]["image_small"] is None
    assert "image_small" not in entries[3]
    assert entries[0]["image"] == TVMAZE


def test_top_nine_results_get_a_poster_sized_thumb(monkeypatch):
    monkeypatch.setattr(top_nine.tier_list, "image_allowed", lambda url: True)
    rows = top_nine._with_covers(None, [{"kind": "tv", "title": "Show", "year": 2020, "slug": "show-2020", "image": TVMAZE}])
    assert rows[0]["image"] == TVMAZE
    assert rows[0]["thumb"] == MEDIUM


def test_scripts_fall_back_to_the_stored_cover():
    for name in ("friends-feed.js", "follows.js"):
        source = (STATIC / name).read_text()
        assert "item.image_small" in source, name
        assert "img.getAttribute('src') === small" in source, name
    nine = (STATIC / "top-nine.js").read_text()
    assert "img.addEventListener('error', () => { tile.thumb = null; img.src = tile.image; }, { once: true });" in nine
