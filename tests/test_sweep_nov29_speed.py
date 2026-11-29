"""Nov 29 2026 sweep of the phone speed pass (#363): game posters on phones, Commons posters."""
import re

from app import image_sizes, site_chrome
from app.routers import titles
from tests.test_title_detail_redesign import page
from tests.test_title_pages import SAMPLE

RAWG = "https://media.rawg.io/media/games/b29/b294fdd866dcdb643e7bab370a552855.jpg"
RAWG_640 = "https://media.rawg.io/media/resize/640/-/games/b29/b294fdd866dcdb643e7bab370a552855.jpg"
COMMONS = ("https://upload.wikimedia.org/wikipedia/commons/b/b3/CasablancaPoster-Gold.jpg"
           "?utm_source=en.wikipedia.org&utm_campaign=api&utm_content=thumbnail_unscaled")


class Game:
    kind = "game"


def test_game_posters_on_phones_keep_the_640_copy():
    # RAWG covers are wide (640x360 for the 640 copy). Cropped to the tall 104x156 phone poster,
    # the 420 copy is 236 pixels tall: 1.5 pixels per CSS pixel on a 3x phone.
    assert image_sizes.phone_copy(RAWG) == RAWG_640
    assert image_sizes.phone_copy(RAWG_640) is None, "already resized"


def test_a_game_poster_and_its_wash_share_one_phone_file():
    html, wide = titles._hero_backdrop(Game(), {}, {"backdrop": None}, RAWG)
    assert not wide
    finished = image_sizes.shrink_html('<script src="/static/site.js"></script>' + html)
    # Computers blur the 1280 copy behind the poster; phones take the poster's own 640 copy.
    assert f'<source media="(max-width: 680px)" srcset="{RAWG_640}">' in finished
    assert 'src="https://media.rawg.io/media/resize/1280/-/games/' in finished


def test_commons_poster_keeps_a_thumbnail_site_js_can_put_back(client, db_session):
    html = page(client, db_session, data={**SAMPLE, "poster": COMMONS})
    art = html.split('<div class="title-hero__art">', 1)[1].split("</div>", 1)[0]
    thumb = "https://upload.wikimedia.org/wikipedia/commons/thumb/b/b3/CasablancaPoster-Gold.jpg/{}px-CasablancaPoster-Gold.jpg"
    assert art.startswith(f'<picture><source media="(max-width: 680px)" srcset="{thumb.format(250)}">')
    assert f'<img class="title-hero__poster" src="{thumb.format(500)}"' in art
    # site.js (with the fixed fallback) is on the page under a new version, so browsers fetch it again.
    assert f"/static/site.js?v={site_chrome.SITE_JS_VERSION}" in html
    assert site_chrome.SITE_JS_VERSION == "20261129-speed-sweep-1"


def test_site_js_falls_back_for_a_thumbnail_inside_picture():
    script = open("app/static/site.js", encoding="utf-8").read()
    block = script[script.index("/* Wikipedia posters arrive as Wikimedia thumbnails"):]
    restore = block[block.index("const restore"):block.index("document.addEventListener('error'")]
    # The <picture> branch only drops a failed <source>; everything else reaches the thumbnail swap.
    assert re.search(r"if \(picture && img\.currentSrc && img\.currentSrc !== img\.src && picture\.querySelectorAll\('source'\)\.length\)", restore)
    assert restore.index("if (img.dataset.thumbFailed) return;") > restore.index("source.remove()")


def test_changelog_names_the_sweep_above_the_update():
    changelog = open("app/templates/changelog.html", encoding="utf-8").read()
    assert changelog.index("security-nov29-speed-2026-heading") < changelog.index("phone-speed-nov29-2026-heading")
