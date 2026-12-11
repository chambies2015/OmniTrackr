"""Ask image CDNs for a poster-sized copy instead of the original upload.

RAWG serves its game covers and screenshots at the size the publisher uploaded,
often 1920 or 3840 pixels wide and up to 4 MB, and the public pages show them at
about 120 to 200 CSS pixels. RAWG also serves resized copies of the same file
under /media/resize/<width>/-/, so asking for that instead is a URL change with
no proxy, no cache and no change to what is stored in anyone's library. MyAnimeList
covers ending in "l.jpg" are the large version; small thumbnails can use the
regular one.

Apple's artwork server (podcasts, audiobooks, albums) builds each copy from the
size and format in the file name, so "600x600bb.png" becomes "400x400bb.webp":
a podcast cover drops from about 450 KB to under 20 KB. IMDb posters on Amazon
take the width from the "_V1_" part of the name, and Open Library has a medium
cover next to the large one; both are only shrunk for small thumbnails.

Wikipedia posters come from upload.wikimedia.org at full size: a 250 by 370
poster can be a 180 KB JPEG, and the Discover and Essential 100 pages show them
at about 80 to 120 CSS pixels. Wikimedia makes thumbnails at any width under
/thumb/, so a tile asks for the 250-pixel one (about 30 KB). Those pages load
site.js, which puts the original back if a thumbnail ever fails to load, so a
page without site.js keeps the full-size file.

TVmaze's show posters are stored as "original_untouched" uploads, often 2000 by
3000 pixels and over a megabyte. Small poster tiles ask for TVmaze's 210-pixel
"medium_portrait" copy instead, and site.js puts the original back if it fails.

Only <img> src and srcset values in HTML responses are rewritten (see
html_finish.py). Links, share tags and structured data keep the original URL.
"""
from __future__ import annotations

import re
from typing import Optional

# RAWG only serves a few widths; anything else is a 307 back to the original.
RAWG_WIDTHS = (200, 420, 640, 1280)
_RAWG = re.compile(r"^https://media\.rawg\.io/media/(games|screenshots)/(?P<rest>[0-9a-f]{3}/[0-9a-f]{32}\.(?:jpe?g|png|webp))$", re.I)
_MAL_LARGE = re.compile(r"^(https://cdn\.myanimelist\.net/images/(?:anime|manga)/\d+/\d+)l(\.(?:jpe?g|webp))$", re.I)
_APPLE = re.compile(r"^(https://is\d-ssl\.mzstatic\.com/image/thumb/[^?#]+/)(\d{2,4})x(\d{2,4})(bb|cc)\.(?:png|jpe?g|webp)$", re.I)
_AMAZON = re.compile(r"^(https://m\.media-amazon\.com/images/M/[^/?#]+?\._V1_)[A-Za-z0-9_,]*\.(jpe?g)$", re.I)
_OPEN_LIBRARY_LARGE = re.compile(r"^(https://covers\.openlibrary\.org/b/(?:id|isbn|olid)/[A-Za-z0-9-]+?)-L\.jpg$", re.I)
# Original uploads only: /thumb/ URLs are already resized, and the query string is
# Wikipedia's own utm tagging. MediaWiki shortens long thumbnail names to
# "thumbnail.jpg", so names past WIKIMEDIA_MAX_NAME keep their original.
_WIKIMEDIA = re.compile(r"^https://upload\.wikimedia\.org/wikipedia/(?P<wiki>[a-z]{2,12})/(?P<dirs>[0-9a-f]/[0-9a-f]{2})/"
                        r"(?P<name>[A-Za-z0-9%_.,()'!~-]+\.(?:jpe?g|png))(?:\?[^\s\"#]*)?$", re.I)
WIKIMEDIA_MAX_NAME = 120
# Wikimedia's standard thumbnail steps; other widths may be refused.
WIKIMEDIA_WIDTHS = (120, 250, 500, 960)

POSTER_WIDTH = 420
HERO_WIDTH = 640
BACKDROP_WIDTH = 1280
# A MyAnimeList thumbnail drawn at this many CSS pixels or fewer looks the same
# from the 225-pixel regular cover on a 2x screen.
MAL_SMALL_MAX = 112
# Apple artwork is square; these sizes cover a 150-pixel tile on a 2.6x phone.
APPLE_WIDTHS = (200, 400, 600)
SMALL_THUMB_WIDTH = 240

_HOSTS = ("media.rawg.io/media/", "myanimelist.net/images/", ".mzstatic.com/image/thumb/",
          "m.media-amazon.com/images/M/", "covers.openlibrary.org/b/", "upload.wikimedia.org/wikipedia/",
          "static.tvmaze.com/uploads/images/original_untouched/")
_WIKIMEDIA_HOST = "upload.wikimedia.org/wikipedia/"
_TVMAZE_HOST = "static.tvmaze.com/uploads/images/original_untouched/"
# TVmaze's medium poster is 210 pixels wide, enough for tiles up to this many CSS pixels on a 2x screen.
TVMAZE_TILE_MAX = 120
_HEIGHT = re.compile(r'\sheight="(\d{1,4})"', re.I)
# site.js swaps a failed Wikimedia thumbnail back to the original upload.
_FALLBACK_SCRIPT = "/static/site.js"
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_SRC = re.compile(r'(\ssrc=")([^"]+)(")', re.I)
_SRCSET = re.compile(r'(\ssrcset=")([^"]+)(")', re.I)
_WIDTH = re.compile(r'\swidth="(\d{1,4})"', re.I)
_CLASS = re.compile(r'\sclass="([^"]*)"', re.I)


def sized(url: Optional[str], width: int = POSTER_WIDTH, *, display_width: Optional[int] = None) -> Optional[str]:
    """Return a smaller copy of a known CDN image, or the URL unchanged."""
    if not isinstance(url, str) or not url.startswith("https://"):
        return url
    match = _RAWG.match(url)
    if match:
        target = next((w for w in RAWG_WIDTHS if w >= width), RAWG_WIDTHS[-1])
        return f"https://media.rawg.io/media/resize/{target}/-/{match.group(1)}/{match.group('rest')}"
    match = _APPLE.match(url)
    if match:
        small = display_width is not None and display_width <= MAL_SMALL_MAX
        target = APPLE_WIDTHS[0] if small else APPLE_WIDTHS[2] if width >= HERO_WIDTH else APPLE_WIDTHS[1]
        target = min(target, int(match.group(2)), int(match.group(3)))  # Never larger than the stored copy.
        return f"{match.group(1)}{target}x{target}{match.group(4)}.webp"
    if display_width is not None and display_width <= MAL_SMALL_MAX:
        match = _MAL_LARGE.match(url)
        if match:
            return match.group(1) + match.group(2)
        match = _AMAZON.match(url)
        if match:
            return f"{match.group(1)}QL75_UX{SMALL_THUMB_WIDTH}_.{match.group(2)}"
        match = _OPEN_LIBRARY_LARGE.match(url)
        if match:
            return match.group(1) + "-M.jpg"
    return url


def wikimedia_thumb(url: Optional[str], width: int = POSTER_WIDTH, *, display_width: Optional[int] = None) -> Optional[str]:
    """Return a Wikimedia thumbnail URL for an original upload, or the URL unchanged.

    Small tiles get the 120 or 250 pixel step. The large posters at the top of a
    title page keep their original: English Wikipedia's poster uploads are already
    about 250 pixels wide, so a bigger thumbnail would only be an upscaled copy.
    Commons files can be photos thousands of pixels wide, so those get 500 or 960.
    """
    if not isinstance(url, str):
        return url
    match = _WIKIMEDIA.match(url.replace("&amp;", "&"))
    if not match or len(match.group("name")) > WIKIMEDIA_MAX_NAME:
        return url
    if display_width is not None and display_width <= 56:
        target = WIKIMEDIA_WIDTHS[0]
    elif width <= POSTER_WIDTH:
        target = WIKIMEDIA_WIDTHS[1]
    elif match.group("wiki") != "commons":
        return url
    else:
        target = WIKIMEDIA_WIDTHS[3] if width >= BACKDROP_WIDTH else WIKIMEDIA_WIDTHS[2]
    wiki, dirs, name = match.group("wiki"), match.group("dirs"), match.group("name")
    return f"https://upload.wikimedia.org/wikipedia/{wiki}/thumb/{dirs}/{name}/{target}px-{name}"


# A title page's poster is 104 CSS pixels wide on a phone (title-detail.css, max-width 680px),
# about 270 to 310 device pixels, while the file behind it is sized for the 280-pixel desktop
# poster or not sized at all: TVmaze's "original_untouched" covers are often 2000 by 3000 pixels
# and 700 KB or more. phone_copy() names a copy that still fills the phone's poster, and the
# title page offers it to phones through <picture>. PHONE_MEDIA must match that breakpoint.
PHONE_MEDIA = "(max-width: 680px)"
PHONE_POSTER_WIDTH = 320
_TVMAZE_ORIGINAL = re.compile(r"^(https://static\.tvmaze\.com/uploads/images/)original_untouched(/\d+/\d+\.(?:jpe?g|png))$", re.I)
_TMDB_POSTER = re.compile(r"^(https://image\.tmdb\.org/t/p/)(?:w500|w780|original)(/[A-Za-z0-9]+\.(?:jpe?g|png))$", re.I)
_AMAZON_FULL = re.compile(r"^(https://m\.media-amazon\.com/images/M/[^/?#]+?\._V1_)\.(jpe?g)$", re.I)


def phone_copy(url: Optional[str]) -> Optional[str]:
    """A smaller copy of a hero poster for a phone, or None when the file is already small enough.

    TVmaze only has one smaller size, 210 pixels wide, which is still twice the phone's poster.
    """
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    match = _TVMAZE_ORIGINAL.match(url)
    if match:
        return f"{match.group(1)}medium_portrait{match.group(2)}"
    match = _TMDB_POSTER.match(url)
    if match:
        return f"{match.group(1)}w342{match.group(2)}"
    match = _AMAZON_FULL.match(url)
    if match:
        return f"{match.group(1)}QL75_UX{PHONE_POSTER_WIDTH}_.{match.group(2)}"
    if _WIKIMEDIA_HOST in url:
        thumb = wikimedia_thumb(url, POSTER_WIDTH)
        return thumb if thumb != url else None
    if _RAWG.match(url):
        # RAWG covers are wide screenshots cropped to the tall poster, so the crop's height is
        # what has to fill the phone: the 420 copy is 236 pixels tall for a 156-pixel box,
        # soft on a 2x or 3x screen. The 640 copy (360 tall) is the poster's own file, and a
        # wash backdrop that is the poster again shares it instead of taking the 1280 copy.
        return sized(url, HERO_WIDTH)
    if _APPLE.match(url):
        small = sized(url, POSTER_WIDTH)
        return small if small != url else None
    return None


_TMDB_ANY_POSTER = re.compile(r"^(https://image\.tmdb\.org/t/p/)(?:w342|w500|w780|original)(/[A-Za-z0-9]+\.(?:jpe?g|png))$", re.I)
# Covers in the signed-in library and home cards are drawn at this many CSS pixels or fewer.
LIBRARY_SMALL_MAX = 64


def library_cover(url: Optional[str], *, small: bool = False) -> Optional[str]:
    """A lighter copy of a member's own cover for their library, or None to keep the stored URL.

    The library on a phone draws covers about 170 CSS pixels wide on the Shelf and 60 in the
    List, but rows store whatever the lookup returned: a TVmaze original is 2000 by 3000 pixels
    and about 320 KB, so one 50-title shelf pulled 5 MB of posters. The stored URL never
    changes; the dashboard puts the original back if a copy fails to load. `small` is for
    covers drawn at LIBRARY_SMALL_MAX pixels or less (home Continue rows, Do this next).
    """
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 1000:
        return None
    if small:
        match = _TMDB_ANY_POSTER.match(url)
        if match:
            return f"{match.group(1)}w185{match.group(2)}"
        shrunk = sized(url, SMALL_THUMB_WIDTH, display_width=MAL_SMALL_MAX)
        if shrunk != url:
            return shrunk
    copy = phone_copy(url)
    return copy if copy and copy != url else None


def add_small(entries) -> None:
    """Give each dict with an "image" an "image_small" for a cover drawn 64 CSS pixels or less.

    Feeds rendered by JavaScript (friend feed, Following) never pass through shrink_html, so
    they showed members' stored covers at full size. The script tries image_small first and
    puts "image" back if the copy fails.
    """
    for entry in entries:
        if isinstance(entry, dict) and "image" in entry:
            entry["image_small"] = library_cover(entry.get("image"), small=True)


def _tag_width(tag: str) -> int:
    classes = (_CLASS.search(tag).group(1) if _CLASS.search(tag) else "").lower()
    if "backdrop" in classes:
        return BACKDROP_WIDTH
    if "hero" in classes or 'fetchpriority="high"' in tag:
        return HERO_WIDTH
    return POSTER_WIDTH


def _rewrite_wikimedia(tag: str, width: int, display: Optional[int]) -> str:
    # Only a plain src: site.js can put the original back for one URL, not a srcset.
    if _SRCSET.search(tag):
        return tag
    return _SRC.sub(lambda m: m.group(1) + (wikimedia_thumb(m.group(2), width, display_width=display) or m.group(2)) + m.group(3),
                    tag, count=1)


def _rewrite_tvmaze(tag: str) -> str:
    """Small poster tiles (the title page's join stack, the save bar, Essential 100 rows) get
    TVmaze's medium poster instead of the original upload, which can be 2000 by 3000 pixels.
    Only tags that say they are a small portrait tile: TVmaze stills have no medium copy."""
    width, height = _WIDTH.search(tag), _HEIGHT.search(tag)
    if not width or not height or _SRCSET.search(tag) or _tag_width(tag) != POSTER_WIDTH:
        return tag
    if int(width.group(1)) > TVMAZE_TILE_MAX or int(height.group(1)) <= int(width.group(1)):
        return tag
    return _SRC.sub(lambda m: m.group(1) + (phone_copy(m.group(2)) or m.group(2)) + m.group(3), tag, count=1)


def _rewrite_tag(match: re.Match, fallback: bool = False) -> str:
    tag = match.group(0)
    if not any(host in tag for host in _HOSTS):
        return tag
    if _TVMAZE_HOST in tag:
        # site.js puts the original back if a medium copy is missing; the same switch as Wikimedia's.
        return _rewrite_tvmaze(tag) if fallback else tag
    width = _tag_width(tag)
    declared = _WIDTH.search(tag)
    # width="200" height="300" on the release lists is an aspect-ratio hint, so
    # only the small review thumbnails (64 px) count as a display width.
    display = int(declared.group(1)) if declared and int(declared.group(1)) <= MAL_SMALL_MAX else None
    if display is not None:
        width = RAWG_WIDTHS[0]  # a 200-pixel copy still covers a 112-pixel tile on a 2x screen
    if _WIKIMEDIA_HOST in tag:
        return _rewrite_wikimedia(tag, width, display) if fallback else tag
    tag = _SRC.sub(lambda m: m.group(1) + (sized(m.group(2), width, display_width=display) or m.group(2)) + m.group(3), tag, count=1)

    def srcset(m: re.Match) -> str:
        parts = []
        for candidate in m.group(2).split(","):
            bits = candidate.strip().split()
            if bits:
                bits[0] = sized(bits[0], width, display_width=display) or bits[0]
            parts.append(" ".join(bits))
        return m.group(1) + ", ".join(parts) + m.group(3)

    return _SRCSET.sub(srcset, tag, count=1)


def shrink_html(html: str) -> str:
    """Rewrite oversized CDN images in every <img> tag of a page."""
    if not any(host in html for host in _HOSTS):
        return html
    fallback = _FALLBACK_SCRIPT in html
    return _IMG_TAG.sub(lambda m: _rewrite_tag(m, fallback), html)
