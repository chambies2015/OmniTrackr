"""Nov 29 2026 phone speed pass: lazy homepage poster wall, right-sized title posters on phones."""
import re

from app import guest_picks, image_sizes
from app.routers import titles
from tests.test_homepage_stage import items
from tests.test_title_detail_redesign import page
from tests.test_title_pages import SAMPLE

TVMAZE = "https://static.tvmaze.com/uploads/images/original_untouched/478/1195717.jpg"
WIKI = "https://upload.wikimedia.org/wikipedia/en/0/0d/Avengers_Endgame_poster.jpg?utm_source=en.wikipedia.org&utm_campaign=api"


def test_phone_copies_for_each_poster_host():
    assert image_sizes.phone_copy(TVMAZE) == "https://static.tvmaze.com/uploads/images/medium_portrait/478/1195717.jpg"
    assert image_sizes.phone_copy(WIKI) == ("https://upload.wikimedia.org/wikipedia/en/thumb/0/0d/Avengers_Endgame_poster.jpg/"
                                            "250px-Avengers_Endgame_poster.jpg")
    assert image_sizes.phone_copy("https://image.tmdb.org/t/p/w500/cover.jpg") == "https://image.tmdb.org/t/p/w342/cover.jpg"
    assert image_sizes.phone_copy("https://image.tmdb.org/t/p/original/cover.png") == "https://image.tmdb.org/t/p/w342/cover.png"
    assert (image_sizes.phone_copy("https://media.rawg.io/media/games/4cf/4cfc6b7f1850590a4634b08bfab308ab.jpg")
            == "https://media.rawg.io/media/resize/640/-/games/4cf/4cfc6b7f1850590a4634b08bfab308ab.jpg")  # wide cover, see sweep
    assert (image_sizes.phone_copy("https://is1-ssl.mzstatic.com/image/thumb/Podcasts/ab/cd/600x600bb.jpg")
            == "https://is1-ssl.mzstatic.com/image/thumb/Podcasts/ab/cd/400x400bb.webp")
    assert (image_sizes.phone_copy("https://m.media-amazon.com/images/M/MV5Babc@._V1_.jpg")
            == "https://m.media-amazon.com/images/M/MV5Babc@._V1_QL75_UX320_.jpg")


def test_small_or_unknown_files_have_no_phone_copy():
    for url in ("https://m.media-amazon.com/images/M/MV5Babc@._V1_SX300.jpg",  # already 300 wide
                "https://image.tmdb.org/t/p/w342/cover.jpg",
                "https://static.tvmaze.com/uploads/images/medium_portrait/478/1195717.jpg",
                "https://upload.wikimedia.org/wikipedia/en/thumb/0/0d/A.jpg/250px-A.jpg",
                "https://cdn.myanimelist.net/images/anime/10/47347l.jpg",
                "https://img.example/p.jpg", "http://static.tvmaze.com/uploads/images/original_untouched/1/2.jpg",
                "", None, 42):
        assert image_sizes.phone_copy(url) is None, url


def test_phone_media_matches_the_title_page_breakpoint():
    css = open("app/static/title-detail.css", encoding="utf-8").read()
    phone = css[css.index(f"@media {image_sizes.PHONE_MEDIA}"):]
    assert "grid-template-columns: 104px minmax(0, 1fr)" in phone[:phone.index("\n}")]


def test_title_poster_offers_phones_the_small_copy(client, db_session):
    html = page(client, db_session, data={**SAMPLE, "poster": TVMAZE})
    art = html.split('<div class="title-hero__art">', 1)[1].split("</div>", 1)[0]
    assert art == ('<picture><source media="(max-width: 680px)" '
                   'srcset="https://static.tvmaze.com/uploads/images/medium_portrait/478/1195717.jpg">'
                   f'<img class="title-hero__poster" src="{TVMAZE}" alt="Interstellar poster" width="300" height="450" '
                   'fetchpriority="high"></picture>')
    # The wide TMDB still keeps its own srcset; it is not the poster.
    backdrop = re.search(r'<div class="title-hero__media"[^>]*>(.*?)</div>', html).group(1)
    assert backdrop.startswith('<img class="title-hero__backdrop"') and "medium_portrait" not in backdrop


def test_a_poster_without_a_smaller_copy_stays_a_plain_img(client, db_session):
    html = page(client, db_session)
    art = html.split('<div class="title-hero__art">', 1)[1].split("</div>", 1)[0]
    assert art.startswith('<img class="title-hero__poster" src="https://img.example/p.jpg"') and "<picture>" not in art


def test_the_wash_shares_the_posters_phone_copy(client, db_session):
    html = page(client, db_session, where=None, data={**SAMPLE, "poster": TVMAZE})
    assert 'class="title-hero title-hero--wash"' in html
    small = "https://static.tvmaze.com/uploads/images/medium_portrait/478/1195717.jpg"
    media = re.search(r'<div class="title-hero__media"[^>]*>(.*?)</div>', html).group(1)
    assert media.startswith(f'<picture><source media="(max-width: 680px)" srcset="{small}"><img class="title-hero__backdrop" src="{TVMAZE}"')
    # One small file serves both on a phone.
    assert html.count(f'srcset="{small}"') == 2


def test_a_game_screenshot_backdrop_is_left_alone():
    class Game:
        kind = "game"
    shot = "https://media.rawg.io/media/screenshots/6b3/6b309936c1fe07e9b7fa5e62a372790d.jpg"
    poster = "https://media.rawg.io/media/games/4cf/4cfc6b7f1850590a4634b08bfab308ab.jpg"
    html, wide = titles._hero_backdrop(Game(), {}, {"backdrop": shot}, poster)
    assert wide and "<picture>" not in html and shot in html


def test_stage_covers_are_lazy_and_the_wall_still_renders():
    html = guest_picks.stage_html(items(15))
    tags = re.findall(r"<img [^>]*>", html)
    assert len(tags) == 90 and all('loading="lazy"' in tag and 'fetchpriority="low"' in tag for tag in tags)


def test_homepage_loads_the_new_landing_script(client):
    html = client.get("/").text
    assert '<script src="/static/public-landing.js?v=20261129-phone-speed-1" defer></script>' in html
    script = open("app/static/public-landing.js", encoding="utf-8").read()
    assert "img.loading = 'eager'" in script and "prefers-reduced-motion: reduce" in script


TVMAZE_TILE = '<img src="https://static.tvmaze.com/uploads/images/original_untouched/504/1262352.jpg" alt="" width="{w}" height="{h}" loading="lazy">'
SITE_JS = '<script src="/static/site.js?v=1" defer></script>'


def test_small_tvmaze_tiles_get_the_medium_poster():
    for w, h in ((28, 42), (96, 144), (120, 180)):
        out = image_sizes.shrink_html(SITE_JS + TVMAZE_TILE.format(w=w, h=h))
        assert "/uploads/images/medium_portrait/504/1262352.jpg" in out and "original_untouched" not in out, (w, h)


def test_tvmaze_files_that_are_not_small_poster_tiles_keep_the_original():
    still = '<img src="https://static.tvmaze.com/uploads/images/original_untouched/219/547866.jpg" alt="Dark image 1" loading="lazy">'
    hero = ('<img class="title-hero__poster" src="https://static.tvmaze.com/uploads/images/original_untouched/504/1262352.jpg" '
            'width="300" height="450" fetchpriority="high">')
    for tag in (still, hero, TVMAZE_TILE.format(w=200, h=300), TVMAZE_TILE.format(w=120, h=68)):
        assert image_sizes.shrink_html(SITE_JS + tag) == SITE_JS + tag, tag
    # Without site.js nothing could put the original back, so nothing changes.
    tile = TVMAZE_TILE.format(w=120, h=180)
    assert image_sizes.shrink_html(tile) == tile
